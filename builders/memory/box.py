"""box_llvm.atz / shared_llvm.atz / cell_llvm.atz / shared_atomic_llvm.atz / mutex_uv.atz: one value of any type on
the heap, owned (`box`), counted (`shared`; `shared_atomic` with an atomic count, for owners on several threads) or
borrow-checked at run time (`cell`; `mutex` with the lock an OS mutex, for borrowers on several threads), from this
builder.

`box.type(element)` yields `{type, ref, mut, new}` for a constant element type `element` (which must have
values.atz's `size` and `alignment` aspects and may not be a borrow type):
- `new(value)` allocates a block for one `element` (an allocation that fails traps), puts `value` in it (moving it: an
  owned temporary or binding) and yields the owner (destructor.atz's owning constructor: nothing adopts at the call
  site, and nothing else makes a box);
- `get()` is the element's in-place use (values.atz's element aspect, as a vec's `at(i)`): through a mutable borrow
  or the owner a mutable borrow (its fields read and assigned in place, an owned element assigned whole: the old one
  destroyed first), through a shared borrow a shared one;
- dropping the owner drops the element (when its type drops) and frees the block.
Neither the adopting type nor the unowned handle type is exported: no pointer becomes a box (or a shared owner) but
through `new` (or `clone`), so the block is always one this module allocated and initialized. `shared.type(element)`
yields `{type, ref, mut, new, clone, count}`: the block holds a count (i32, single-threaded) before the element, at the
element's alignment; `new(value)` is as a box's with the count one; `clone(reference)`, over a borrow of a shared value,
counts one more and yields another owner; `count(reference)` is the number of owners (an i32, rusqlite's
`Rc::strong_count`); `get()` is the element's shared in-place use whatever the receiver (owners share it); dropping an
owner counts one less and, at zero, drops the element and frees the block. A sys layer handing an owner to C gives it up
with destructor_sys.atz's `forget` (the block pointer, one count with it) and takes it back by adopting the pointer as
`destructor.owner_parts(type).own` (its drop releases that count). The functions (`box_<element>_new`, `_element`,
`_free`; shared's `shared_<element>_new`, `_element`, `_release`, `_clone`, `_count`) are dependencies
(`function_dependency`): a module gets each when its code first uses it, once. Memory comes from libc.

`shared_atomic.type(element)` (shared_atomic_llvm.atz) is `shared.type` with the count changed by llvm's atomic
instructions (`llvm.atomic_function`), so owners on several threads clone and drop it freely: `element` must pass
values.atz's `send` and `sync` walks (an element of one thread's own refuses), and the owner then answers `send` and
`sync` itself (destructor_sys's `type_thread`); `get()` is the element's shared in-place use, as a shared owner's.
`mutex.type(element)` (mutex_uv.atz, over libuv's `uv_mutex_t`) yields `{type, ref, mut, new, lock, guard, guard_ref,
guard_mut}`: the block holds the mutex before the element; `lock(c)`, a lifetime function over a shared borrow of the
mutex, blocks until the mutex is free and yields the owned `guard` holding it (a loan on the mutex): `guard.get()` is
the element's in-place use through the guard (mutable through a mutable borrow of the guard or the guard itself), and
dropping the guard unlocks. A mutex answers `send` and `sync` when its element passes the `send` walk (one thread at a
time reaches the element), so a `shared_atomic` of a mutex of a sendable element is what threads share. A guard live
across a coroutine suspension is refused at compile time (values.atz's `suspend_interface`: it would block the thread's
other tasks on the lock). A box moves to another thread (is shared between threads) when its element does; the shared
and cell blocks, with their single-threaded counts, never do.

A type held through its own box (themodel_llvm's recursive types) is boxed before it is complete: the failing host
functions `host_declare({xx, loc, element})` and `host_define({xx, loc, declaration, element})` split `type(element)` in
two. `host_declare` needs only the element type (a declared record or union, its fields or payloads not given yet): it
yields a `box_declaration` (exported as `box_declaration.type`) whose `type()`, `ref()`, `mut()` (and shared's
`clone()`/`count()`, a cell's guards) are `type(element)`'s, the dependencies whose bodies read the layout (`_element`,
`_free`/`_release`) declared only, with no level floor. `host_define` once the element is complete (`element` the
declared element or the type over it the element is in the end: an owned union over its declared view, whose drop the
box's drop runs; `get()` reads the declared element) checks it (no borrow part, a size and an alignment, no lifetime
levels), gives those dependencies their bodies and yields `new`, the owning constructor (a lowering wrapper) taking the
complete element. `type(element)` is `host_declare` with the element's floor followed by `host_define` over the same
type.
"""

from .. import target_builder

from . import destructor
from ..core import values
from ..source_builder import entry
from ..collections.vec import size_of
from .destructor import floor_join, floor_none, levels_dispatch, levels_implementation, refuse_borrow_part
from ..target_builder import (
    Fail,
    TargetLlvm,
    argument,
    accessor,
    and_bool,
    bind_value_aspects,
    body,
    const_function,
    const_type_argument,
    convert,
    code_value_has_value,
    code_value_type,
    code_value_value,
    define_object,
    drop_aspect,
    error_code_value,
    errors_type,
    fail_error,
    fail_errors,
    function_type_of,
    function_dependency,
    handle_methods,
    handle_type,
    has_aspect_type,
    header_cell,
    host_call_record,
    identifier_of,
    loc,
    construct,
    must_ok,
    return_method,
    self_value,
    set_function,
    staged_in,
    object_type,
    eval_type,
    outer,
    type_description,
    unwrap_code_value_method,
    unwrap_method,
    lower_times,
    xx,
)

BOX = "box"
SHARED = "shared"
CELL = "cell"
ARC = "shared_atomic"
MUTEX = "mutex"
VARIANTS = [BOX, SHARED, CELL, ARC, MUTEX]
# the counted variants (a count before the element) and the variants reaching the element through a guard
COUNTED = (SHARED, ARC)
GUARDED = (CELL, MUTEX)

FILES = {variant: f"{variant}_llvm.atz" for variant in VARIANTS}
FILES[MUTEX] = "mutex_uv.atz"

# Stage depths, as in vec.py: the dependencies' bodies are staged in the const function's host body.
BODY_MODULE = 2
BODY_HOST = 1
# The header (i32) at the start of a shared block (the count) and a cell's (the borrow state: the readers, -1 while
# written).
COUNT_BYTES = 4
WRITTEN = -1

# How `get` borrows the receiver (values.atz's `method_kind_aspect`): a box's element and a cell writer's follow the
# reference they are reached through; owners of a shared value and cell readers only ever share it. A cell itself has no
# `get`: its element is reached through a guard.
INHERIT = {"get": ("inherit", "borrow")}
SHARE = {"get": ("shared", "borrow")}
KINDS = {BOX: INHERIT, SHARED: SHARE, CELL: {}, ARC: SHARE, MUTEX: {}}
# a cell's guards: the handle object, the description, the kinds, the function making one, its release; a mutex's
# one guard
GUARDS = [
    ("reader_guard", "cell reader", SHARE, "read", "release_read"),
    ("writer_guard", "cell writer", INHERIT, "write", "release_write"),
]
GUARDS_OF = {CELL: GUARDS, MUTEX: [("mutex_guard", "mutex guard", INHERIT, "lock", "unlock")]}
# What the handle type carries: the level floor, the element, the block and element pointer types, the element
# dependency.
FIELDS = ["floor", "element", "pointer_void", "element_pointer", "dependency_element"]


def _dependency_call(builder, name, argument_value, depth=BODY_HOST):
    """A call of the dependency bound as the host local `name`, in a dependency body."""
    return builder.call(lower_times(builder, builder.use(name), depth), argument_value)


def _count(builder, block):
    """The count cell of the shared block `block` (a `pointer_void`)."""
    return header_cell(builder, block, 0, "pointer_i32", BODY_MODULE)


def _count_bound(builder):
    """Staged statement binding `count_pointer` to the address of the count of the block bound as `block`: a body
    reading and writing the count binds it once (`_counted`)."""
    return builder.let("count_pointer", _count_pointer(builder, builder.use("block")))


def _counted(builder):
    """The count cell at `count_pointer` (`_count_bound`)."""
    return target_builder.pointer_at(builder, builder.use("count_pointer"), builder.number(0))


def _count_pointer(builder, block):
    """The address of the count of the block `block`, a `pointer_i32` (the atomic operations' operand)."""
    return convert(
        builder,
        lower_times(builder, builder.use("pointer_cast"), BODY_MODULE),
        builder.module_builder.as_(block, lower_times(builder, builder.use("pointer_void"), BODY_MODULE)),
        lower_times(builder, builder.use("pointer_i32"), BODY_MODULE),
    )


def _atomic(builder, name, *arguments):
    """A call of the module's atomic callable `name` (`shared_atomic`'s `at_add`, `at_sub`, `at_load`) in a body."""
    return builder.call(
        lower_times(builder, builder.use(name), BODY_MODULE),
        arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
    )


def _uv(builder, name, *arguments):
    """A call of libuv's `name` (the mutex variant binds libuv as `uv`) in a body."""
    return builder.call(
        lower_times(builder, builder.field(builder.use("uv"), name), BODY_MODULE),
        arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
    )


def _header(variant, mutex_size):
    """The bytes before the element: none in a box, the count (i32) in a counted variant and a cell, the OS mutex
    (`mutex_size` bytes, the caller's platform fact) in a mutex."""
    if variant == BOX:
        return 0
    if variant == MUTEX:
        return mutex_size
    return COUNT_BYTES


def _element_place(builder, block):
    """The element's place in the block `block` (through the element dependency), as the defined element type
    (`defined_element_pointer`: the declared element's pointer cast to it)."""
    cast = lower_times(builder, builder.use("pointer_cast"), BODY_HOST)
    return target_builder.pointer_at(
        builder,
        convert(
            builder,
            cast,
            _dependency_call(builder, "dependency_element", block),
            lower_times(builder, builder.use("defined_element_pointer"), BODY_HOST),
        ),
        builder.number(0),
    )


def _element_body(builder, variant):
    """element(block) -> ptr(element): the element's address, `offset` bytes into the block (a count before it in a
    shared one)."""
    cast = lower_times(builder, builder.use("pointer_cast"), BODY_HOST)
    element_pointer = lower_times(builder, builder.use("element_pointer"), BODY_HOST)
    if variant == BOX:
        return builder.sequence(builder.return_(convert(builder, cast, builder.use("block"), element_pointer)))
    at = builder.module_builder.operator_add(
        convert(builder, cast, builder.use("block"), lower_times(builder, builder.use("pointer_u8"), BODY_MODULE)),
        lower_times(builder, builder.use("offset"), BODY_HOST),
    )
    return builder.sequence(builder.return_(convert(builder, cast, at, element_pointer)))


def _new_body(builder, target, variant):
    """new(value) -> pointer_void: a block (the allocation traps when it fails), the count one (shared) or no borrows
    (cell) or the mutex initialized (a failure to initialize one is a bug: it traps), `value` put in it."""
    if variant == BOX:
        count_one = []
    elif variant == MUTEX:
        count_one = [
            builder.if_only(
                builder.not_(builder.equal(_uv(builder, "uv_mutex_init", builder.use("block")), builder.number(0))),
                builder.call(
                    lower_times(builder, builder.field(builder.use("lib"), "trap"), BODY_MODULE), builder.tuple()
                ),
            )
        ]
    else:
        count_one = [
            builder.module_builder.set(
                _count(builder, builder.use("block")), builder.number({SHARED: 1, CELL: 0, ARC: 1}[variant])
            )
        ]
    return builder.sequence(
        builder.let(
            "block", target.malloc(builder, lower_times(builder, builder.use("block_size"), BODY_HOST), BODY_MODULE)
        ),
        *count_one,
        builder.call(
            lower_times(builder, builder.field(builder.use("values"), "element_put"), BODY_MODULE),
            builder.tuple(_element_place(builder, builder.use("block")), builder.use("value")),
        ),
        builder.return_(builder.use("block")),
    )


def _free_body(builder, target, variant):
    """free(block) (a box's drop) / release(block) (a shared owner's drop: one less, the last one frees): the element
    taken out into a binding whose drop drops it (when its type drops), then the block freed."""
    taken = builder.sequence(
        builder.let(
            "__taken",
            builder.call(
                lower_times(builder, builder.field(builder.use("values"), "element_take"), BODY_MODULE),
                _element_place(builder, builder.use("block")),
            ),
        )
    )
    freed = target.free(builder, builder.use("block"), BODY_MODULE)
    last = builder.if_else(
        lower_times(builder, builder.use("element_drops"), BODY_HOST),
        builder.sequence(taken, freed),
        builder.sequence(freed),
    )
    if variant == MUTEX:
        return builder.stage(builder.sequence(_uv(builder, "uv_mutex_destroy", builder.use("block")), last))
    if variant == ARC:
        # the old count: the last owner (one) frees; the sequentially consistent exchange orders the element's
        # last use before another thread's free
        return builder.stage(
            builder.sequence(
                builder.let(
                    "remaining",
                    _atomic(
                        builder,
                        "atomic_subtract",
                        _count_pointer(builder, builder.use("block")),
                        builder.module_builder.as_(
                            builder.number(1), lower_times(builder, builder.use("i32"), BODY_MODULE)
                        ),
                    ),
                ),
                builder.if_only(builder.equal(builder.use("remaining"), builder.number(1)), last),
            )
        )
    if variant != SHARED:
        return builder.stage(last)
    return builder.stage(
        builder.sequence(
            _count_bound(builder),
            builder.let("remaining", builder.module_builder.operator_sub(_counted(builder), builder.number(1))),
            builder.if_else(
                builder.equal(builder.use("remaining"), builder.number(0)),
                last,
                builder.module_builder.set(_counted(builder), builder.use("remaining")),
            ),
        )
    )


def _clone_body(builder, variant):
    """clone(reference) -> pointer_void: over a borrow of a shared value, one more count (atomically in `shared_atomic`)
    and the block (the owning constructor over this dependency adopts it as another owner)."""
    if variant == ARC:
        count = _atomic(
            builder,
            "atomic_add",
            _count_pointer(builder, builder.use("block")),
            builder.module_builder.as_(builder.number(1), lower_times(builder, builder.use("i32"), BODY_MODULE)),
        )
    else:
        count = builder.sequence(
            _count_bound(builder),
            builder.module_builder.set(
                _counted(builder), builder.module_builder.operator_add(_counted(builder), builder.number(1))
            ),
        )
    return builder.sequence(
        builder.let(
            "block",
            target_builder.sys_raw(
                builder,
                builder.use("reference"),
                lower_times(builder, builder.field(builder.use("destructor"), "raw_key"), BODY_MODULE),
            ),
        ),
        count,
        builder.return_(builder.use("block")),
    )


def _count_body(builder, variant):
    """count(reference) -> i32: over a borrow of a shared value, its owners (rusqlite's `Rc::strong_count`; a moment's
    value in `shared_atomic`)."""
    block = target_builder.sys_raw(
        builder,
        builder.use("reference"),
        lower_times(builder, builder.field(builder.use("destructor"), "raw_key"), BODY_MODULE),
    )
    if variant == ARC:
        return builder.sequence(builder.return_(_atomic(builder, "atomic_load", _count_pointer(builder, block))))
    return builder.sequence(builder.return_(_count(builder, block)))


def _guard_body(builder, kind):
    """read(cell) / write(cell): over a borrow of a cell, the borrow state checked (a writer present, or any guard for a
    writer, traps: the element is borrowed against the guard's kind) and taken, and the block as the guard (an owner
    holding a loan on `cell`, so it cannot outlive the cell). lock(cell): over a borrow of a mutex, the OS mutex taken
    (blocking until it is free), and the block as the guard."""
    if kind == "lock":
        take = [_uv(builder, "uv_mutex_lock", builder.use("block"))]
        guard = "mutex_guard"
    else:
        if kind == "read":
            conflict = builder.equal(_counted(builder), builder.number(WRITTEN))
            taken = builder.module_builder.operator_add(_counted(builder), builder.number(1))
        else:
            conflict = builder.not_(builder.equal(_counted(builder), builder.number(0)))
            taken = builder.number(WRITTEN)
        take = [
            _count_bound(builder),
            builder.if_only(
                conflict,
                builder.call(
                    lower_times(builder, builder.field(builder.use("lib"), "trap"), BODY_MODULE), builder.tuple()
                ),
            ),
            builder.module_builder.set(_counted(builder), taken),
        ]
        guard = "reader_guard" if kind == "read" else "writer_guard"
    return builder.sequence(
        builder.let(
            "block",
            target_builder.sys_raw(
                builder,
                builder.use("cell"),
                lower_times(builder, builder.field(builder.use("destructor"), "raw_key"), BODY_MODULE),
            ),
        ),
        *take,
        builder.let(
            "pointer",
            convert(
                builder,
                lower_times(builder, builder.use("pointer_cast"), BODY_HOST),
                builder.use("block"),
                lower_times(builder, builder.use("pointer_void"), BODY_MODULE),
            ),
        ),
        builder.return_(
            builder.module_builder.as_(
                builder.module_builder.as_(
                    builder.use("pointer"), lower_times(builder, builder.use(guard + "_raw"), BODY_HOST)
                ),
                lower_times(builder, builder.use(guard + "_own"), BODY_HOST),
            )
        ),
    )


def _release_body(builder, kind):
    """A guard's drop: one reader less, no writer, or the OS mutex unlocked."""
    if kind == "lock":
        return builder.sequence(_uv(builder, "uv_mutex_unlock", builder.use("block")))
    if kind == "write":
        return builder.sequence(builder.module_builder.set(_count(builder, builder.use("block")), builder.number(0)))
    return builder.sequence(
        _count_bound(builder),
        builder.module_builder.set(
            _counted(builder), builder.module_builder.operator_sub(_counted(builder), builder.number(1))
        ),
    )


def _handle(builder, out, object_name, description, kinds, suspend_refused=None, threads=False):
    """The unowned handle type `object_name` (a box, shared or cell block's, a cell guard's, a static's): a pointer to
    the block carrying the element type and the element dependency; `get` when `kinds` has it. `suspend_refused` (a
    text): the handle refuses to stay live across a coroutine suspension (values.atz's `suspend_interface`), with that
    reason. `threads`: the handle answers values.atz's thread aspects yes (a static's: its element was checked `sync`,
    the handle itself is an address)."""
    fields = [
        entry(
            field,
            (
                builder.field(builder.use("destructor"), "floor_type")
                if field == "floor"
                else builder.module_builder.eval_value() if field.startswith("dependency_") else eval_type(builder)
            ),
        )
        for field in FIELDS
    ]
    methods = list(kinds)
    handle_type(
        builder,
        out,
        object_name,
        object_name + "_interface",
        description,
        fields,
        {},
        methods,
        under="pointer_void",
        description_expression=builder.concatenate(
            builder.string(description + "("),
            type_description(builder, target_builder.inner_field(builder, "element")),
            builder.string(")"),
        ),
        identity="element",
        ptr_cast=builder.lower(builder.use("pointer_cast")),
        kinds=kinds,
        extra_dispatch=[levels_dispatch(builder)]
        + (
            [(builder.lower(builder.field(builder.use("values"), "suspend_id")), outer(builder))]
            if suspend_refused
            else []
        )
        + (
            [(thread_aspect_id, outer(builder)) for thread_aspect_id in target_builder.thread_ids(builder)]
            if threads
            else []
        ),
    )
    levels_implementation(builder, out, object_name)
    if threads:
        target_builder.thread_aspects(builder, out, object_name)
    if suspend_refused:
        out.append(
            builder.implement_interface(
                builder.use(object_name),
                builder.field(builder.use("values"), "suspend_interface"),
                entry("suspend", target_builder.thread_no(builder, outer(builder), builder.string(suspend_refused))),
            )
        )

    def element_get():
        # the element's place, used through its type's element aspect (host: the code value itself)
        return body(
            builder,
            *[
                builder.let(name, argument(builder, name))
                for name in ["receiver", "pointer_void", "dependency_element"]
            ],
            builder.return_(
                builder.call(
                    builder.lower(builder.field(builder.use("values"), "element_use_function")),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry(
                            "cv",
                            staged_in(
                                builder,
                                target_builder.pointer_at(
                                    builder,
                                    builder.call(builder.lower(builder.use("dependency_element")), self_value(builder)),
                                    builder.number(0),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        )

    element_get_function = target_builder.module_function(
        builder,
        "box_element_get",
        [
            ("xx", lambda: target_builder.xx_type(builder)),
            ("loc", lambda: target_builder.loc_type(builder)),
            ("receiver", lambda: code_value_type(builder)),
            ("pointer_void", lambda: eval_type(builder)),
            ("dependency_element", builder.module_builder.eval_value),
        ],
        lambda: builder.module_builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
        element_get,
    )

    def method_body(kind):
        return unwrap_code_value_method(
            builder,
            target_builder.module_function_call(
                builder,
                element_get_function,
                *[entry(name, builder.use(name)) for name in ["receiver", "pointer_void", "dependency_element"]],
                entry("xx", xx(builder)),
                entry("loc", loc(builder)),
            ),
        )

    handle_methods(
        builder, out, object_name, object_name + "_interface", fields, methods, method_body, host=tuple(methods)
    )


def _failing(builder):
    """The `Fail` of a failing host function's body: its messages and errors leave it as its error result."""
    return Fail(
        lambda message: fail_error(builder, loc(builder), message), lambda errors: fail_errors(builder, errors), True
    )


def _lowered(builder):
    """Host statements: the module's llvm bindings a dependency body uses, as host locals."""
    return [
        builder.let(name, builder.lower(builder.use(name)))
        for name in ["pointer_void", "pointer_i32", "void", "i32", "pointer_cast", "pointer_to_integer"]
    ]


def _function_type(builder, parameters, result_type):
    return function_type_of(builder, builder.lower(builder.use("lib")), parameters, result_type)


def _declared(builder, name, suffix, parameters, function_type):
    """Host expression: the dependency `<name>_<suffix>` declared (its body given by `host_define`)."""
    return builder.call(
        builder.lower(builder.field(builder.use("lib"), "host_function_declare")),
        builder.record(
            entry("name", builder.concatenate(builder.use(name), builder.string("_" + suffix))),
            entry(
                "parameters",
                builder.list_new(
                    builder.module_builder.types_string(),
                    *[builder.string(parameter_name) for parameter_name in parameters],
                ),
            ),
            entry("type", function_type),
        ),
    )


def _declaration_parts(builder, variant):
    """The `box_declaration` object's parts (name, type): what `type(element)` yields but `new`, and what `host_define`
    reads (the owned type's adopting type `own`, the declared element `element` and its pointer `element_pointer`, the
    floor it was declared with, the dependency name prefix and the two declared dependencies)."""
    value_type = builder.module_builder.eval_value()
    parts = [(field, eval_type(builder)) for field in ["type", "ref", "mut", "own", "element", "element_pointer"]]
    parts += [
        ("floor", builder.field(builder.use("destructor"), "floor_type")),
        ("name", builder.module_builder.types_string()),
    ]
    parts += [("dependency_element", value_type), ("dependency_free", value_type)]
    if variant in COUNTED:
        parts += [("clone", value_type), ("count", value_type)]
    if variant in GUARDED:
        parts += [(kind, value_type) for _, _, _, kind, _ in GUARDS_OF[variant]]
        parts += [(name, eval_type(builder)) for name, _, _ in _guard_types(variant)]
    return parts


def _declare(builder, variant, label):
    """The body of `host_declare_with_floor({xx, loc, element, floor})`: what needs only the element type and the level
    floor (the handle and owned types, the dependencies declared, shared's `clone`/`count` and the cell's guards, whose
    bodies do not depend on the layout), as a `box_declaration`."""
    fail = _failing(builder)
    out = [
        builder.let("element", argument(builder, "element")),
        builder.let("floor", argument(builder, "floor")),
        *_lowered(builder),
    ]
    out.append(
        builder.let(
            "name",
            builder.concatenate(
                builder.string(variant + "_"), identifier_of(builder, type_description(builder, builder.use("element")))
            ),
        )
    )
    out.append(
        builder.let(
            "element_pointer",
            builder.call(builder.lower(builder.field(builder.use("lib"), "host_pointer")), builder.use("element")),
        )
    )
    release = "release" if variant in COUNTED else "free"
    out.append(
        builder.let(
            "dependency_element",
            _declared(
                builder,
                "name",
                "element",
                ("block",),
                _function_type(builder, [builder.use("pointer_void")], builder.use("element_pointer")),
            ),
        )
    )
    out.append(
        builder.let(
            "dependency_free",
            _declared(
                builder,
                "name",
                release,
                ("block",),
                _function_type(builder, [builder.use("pointer_void")], builder.use("void")),
            ),
        )
    )
    out.append(builder.let("block", _raw_of(builder, "block_handle")))
    destroy = entry(
        "destroy", builder.stage(builder.call(builder.lower(builder.use("dependency_free")), builder.use("self")))
    )

    def thread_check(name):
        return builder.call(
            builder.lower(builder.use(name + "_check")),
            builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), entry("type", builder.use("element"))),
        )

    if variant == ARC:
        # owners on several threads reach the element at once: it must move to and be shared between threads
        out += [thread_check("send"), thread_check("sync")]
        out.append(
            builder.let(
                "element_send", builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool())
            )
        )
    if variant == MUTEX:
        # one thread at a time reaches the element: the mutex goes anywhere its element may move (the walk's result
        # read as it is: called through the module, not the failing-call binding)
        out.append(
            builder.let(
                "element_send",
                builder.match_eresult(
                    builder.call(
                        builder.lower(builder.field(builder.use("values"), "send_check")),
                        builder.record(
                            entry("xx", xx(builder)), entry("loc", loc(builder)), entry("type", builder.use("element"))
                        ),
                    ),
                    "__send_ok",
                    builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()),
                    builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()),
                ),
            )
        )
    if variant in (ARC, MUTEX):
        owned = builder.call(
            builder.lower(builder.field(builder.use("destructor"), "host_type_thread")),
            builder.record(
                entry("under", builder.use("block")),
                destroy,
                entry("send", builder.use("element_send")),
                entry("sync", builder.use("element_send")),
            ),
        )
    elif variant == BOX:
        # a box moves (is shared) when its element does
        owned = builder.call(
            builder.lower(builder.field(builder.use("destructor"), "host_type_elements")),
            builder.record(
                entry("under", builder.use("block")),
                destroy,
                entry("elements", builder.list_new(eval_type(builder), builder.use("element"))),
            ),
        )
    else:
        # a non-atomic count: of one thread
        owned = builder.call(
            builder.lower(builder.field(builder.use("destructor"), "host_type")),
            builder.record(entry("under", builder.use("block")), destroy),
        )
    out.append(builder.let("owned_parts", owned))
    parts = [(field, builder.field(builder.use("owned_parts"), field)) for field in ["type", "ref", "mut", "own"]]
    parts += [
        (field, builder.use(field))
        for field in ["element", "element_pointer", "floor", "name", "dependency_element", "dependency_free"]
    ]
    if variant in COUNTED:
        # over the owned type's borrow: made after it, a constant the module's own dependencies may lower
        out.append(
            builder.let(
                "dependency_clone",
                function_dependency(
                    builder,
                    builder.lower(builder.field(builder.use("lib"), "host_function_dependency")),
                    builder.concatenate(builder.use("name"), builder.string("_clone")),
                    ("reference",),
                    _function_type(
                        builder, [builder.field(builder.use("owned_parts"), "ref")], builder.use("pointer_void")
                    ),
                    builder.stage(_clone_body(builder, variant)),
                ),
            )
        )
        out.append(
            builder.let(
                "clone",
                builder.call(
                    builder.lower(builder.field(builder.use("destructor"), "owning_of")),
                    builder.record(
                        entry("own", builder.field(builder.use("owned_parts"), "own")),
                        entry("new", builder.use("dependency_clone")),
                    ),
                ),
            )
        )
        out.append(
            builder.let(
                "count",
                function_dependency(
                    builder,
                    builder.lower(builder.field(builder.use("lib"), "host_function_dependency")),
                    builder.concatenate(builder.use("name"), builder.string("_count")),
                    ("reference",),
                    _function_type(builder, [builder.field(builder.use("owned_parts"), "ref")], builder.use("i32")),
                    builder.stage(_count_body(builder, variant)),
                ),
            )
        )
        parts += [(field, builder.use(field)) for field in ["clone", "count"]]
    if variant in GUARDED:
        out += _guards(builder, label, fail, variant)
        parts += [(kind, builder.use(kind)) for _, _, _, kind, _ in GUARDS_OF[variant]]
        parts += [
            (name, builder.field(builder.use(guard + "_parts"), part)) for name, guard, part in _guard_types(variant)
        ]
    out.append(builder.return_(construct(builder, "box_declaration", *[entry(field, value) for field, value in parts])))
    return body(builder, *out)


def _define(builder, target, variant, label, header):
    """The body of `host_define({xx, loc, declaration, element})`: the element checks (no borrow part, a size and an
    alignment, no level floor when declared without one), the layout, the declared dependencies' bodies and `new`'s
    dependency; yields `new`, the owning constructor."""
    fail = _failing(builder)
    declaration = builder.use("declaration")
    out = [
        builder.let("declaration", argument(builder, "declaration")),
        builder.let("element", argument(builder, "element")),
        *_lowered(builder),
    ]
    # the element type's borrow, size, alignment and floor checks: all errors together
    out += [
        target_builder.gather_let(builder, "__type_checks"),
        refuse_borrow_part(
            builder,
            label,
            builder.string("the element type"),
            builder.use("element"),
            target_builder.fail_collect(builder, "__type_checks", builder.sequence()),
        ),
        target_builder.part_option(
            builder,
            "__type_checks",
            "element_size",
            target_builder.int_type(builder),
            lambda part_fail: size_of(builder, label, builder.use("element"), "element_size", part_fail),
        ),
        target_builder.part_option(
            builder,
            "__type_checks",
            "element_alignment",
            target_builder.int_type(builder),
            lambda part_fail: target_builder.layout_of(
                builder,
                label,
                builder.use("element"),
                "element_alignment",
                "alignment_aspect",
                "alignment",
                "alignment",
                part_fail,
            ),
        ),
        builder.if_only(
            and_bool(
                builder,
                builder.not_(builder.field(builder.call_method_no_argument(declaration, "floor"), "is_some")),
                builder.field(floor_join(builder, floor_none(builder), builder.use("element"), None), "is_some"),
            ),
            target_builder.fail_collect(builder, "__type_checks", builder.sequence())(
                builder.string(
                    label + ": the element type holds lifetime levels, but the box was declared without (h_declare)"
                )
            ),
        ),
        target_builder.fail_gathered(builder, "__type_checks", fail),
        target_builder.part_value(builder, "element_size"),
        target_builder.part_value(builder, "element_alignment"),
    ]
    out += [
        builder.let(field, builder.call_method_no_argument(declaration, field))
        for field in ["name", "element_pointer", "dependency_element", "dependency_free"]
    ]
    out.append(
        builder.let(
            "defined_element_pointer",
            builder.call(builder.lower(builder.field(builder.use("lib"), "host_pointer")), builder.use("element")),
        )
    )
    out.append(
        builder.let(
            "element_drops", has_aspect_type(builder, xx(builder), builder.use("element"), drop_aspect(builder))
        )
    )
    # the element at its alignment after the header (a count, a mutex); a block of at least one byte
    out.append(
        builder.let(
            "offset", target_builder.round_up(builder, builder.int_of(header), builder.use("element_alignment"))
        )
    )
    out.append(
        builder.let(
            "block_content_size",
            builder.module_builder.operator_add(builder.use("offset"), builder.use("element_size")),
        )
    )
    out.append(
        builder.let(
            "block_size",
            builder.if_else(
                builder.equal(builder.use("block_content_size"), builder.int_of(0)),
                builder.int_of(1),
                builder.use("block_content_size"),
            ),
        )
    )

    # `host_function_implementation` throws its misuse (a body given twice) to module-level code: caught, it leaves as
    # the error result
    def implement(dependency, body_):
        return builder.call(
            builder.lower(builder.field(builder.use("lib"), "host_function_implementation")),
            builder.record(entry("dependency", builder.use(dependency)), entry("body", body_)),
        )

    out.append(
        builder.module_builder.try_catch_finally(
            builder.sequence(
                builder.let(
                    "__element_implemented",
                    implement("dependency_element", builder.stage(_element_body(builder, variant))),
                ),
                builder.let("__free_implemented", implement("dependency_free", _free_body(builder, target, variant))),
            ),
            ("__errors", errors_type(builder), fail_errors(builder, builder.use("__errors"))),
            None,
        )
    )
    out.append(
        builder.let(
            "dependency_new",
            function_dependency(
                builder,
                builder.lower(builder.field(builder.use("lib"), "host_function_dependency")),
                builder.concatenate(builder.use("name"), builder.string("_new")),
                ("value",),
                _function_type(builder, [builder.use("element")], builder.use("pointer_void")),
                builder.stage(_new_body(builder, target, variant)),
            ),
        )
    )
    out.append(
        builder.return_(
            builder.call(
                builder.lower(builder.field(builder.use("destructor"), "owning_of")),
                builder.record(
                    entry("own", builder.call_method_no_argument(declaration, "own")),
                    entry("new", builder.use("dependency_new")),
                ),
            )
        )
    )
    return body(builder, *out)


def _guard_types(variant):
    """The guard types of a guarded variant: (result name, guard, owned-type part): a cell's `reader`/`writer`
    (a reader has no `mut`: it shares), a mutex's `guard`."""
    roles = [("reader_guard", "reader"), ("writer_guard", "writer")] if variant == CELL else [("mutex_guard", "guard")]
    return [
        (role + suffix, guard, part)
        for guard, role in roles
        for suffix, part in [("", "type"), ("_ref", "ref"), ("_mut", "mut")]
        if not (guard == "reader_guard" and part == "mut")
    ]


def _raw_of(builder, object_name):
    """Host expression: the handle type `object_name` over the host locals of its fields."""
    return builder.module_builder.as_(
        builder.call(
            builder.lower(builder.field(builder.use(object_name), "new")),
            builder.record(*[entry(field, builder.use(field)) for field in FIELDS]),
        ),
        builder.module_builder.eval_type(),
    )


def _guards(builder, label, fail, variant):
    """Host statements (in `host_define`'s body, leaving by `fail`) after the cell's or mutex's owned type
    (`owned_parts`): per guard, its handle and owned types (`<guard>_raw`, `<guard>_type`, `<guard>_own`; dropping one
    releases its borrow or unlocks), and `read`/`write` (`lock`), the lifetime functions (lifetimes.call_of) over a
    shared borrow of the cell (mutex) yielding one."""
    out = [
        builder.let(
            "cell_input_code_value",
            must_ok(
                builder,
                target_builder.macro_result(
                    builder,
                    builder.field(builder.use("lifetimes"), "input"),
                    builder.record(
                        entry("level", builder.number(0)),
                        entry("type", builder.lower(builder.field(builder.use("owned_parts"), "ref"))),
                    ),
                ),
            ),
        ),
        *const_type_argument(builder, label, builder.use("cell_input_code_value"), "cell_input", fail),
    ]
    for guard, _, _, kind, release in GUARDS_OF[variant]:
        out.append(builder.let(guard + "_raw", _raw_of(builder, guard)))
        out.append(
            builder.let(
                guard + "_release",
                function_dependency(
                    builder,
                    builder.lower(builder.field(builder.use("lib"), "host_function_dependency")),
                    builder.concatenate(builder.use("name"), builder.string("_" + release)),
                    ("block",),
                    _function_type(builder, [builder.use("pointer_void")], builder.use("void")),
                    builder.stage(_release_body(builder, kind)),
                ),
            )
        )
        out.append(
            builder.let(
                guard + "_parts",
                builder.call(
                    builder.lower(builder.field(builder.use("destructor"), "owned_of")),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("under", builder.use(guard + "_raw")),
                        entry(
                            "destroy",
                            builder.stage(
                                builder.call(builder.lower(builder.use(guard + "_release")), builder.use("self"))
                            ),
                        ),
                        entry("elements", builder.list_new(eval_type(builder))),
                    ),
                ),
            )
        )
        out.append(builder.let(guard + "_type", builder.field(builder.use(guard + "_parts"), "type")))
        out.append(builder.let(guard + "_own", builder.field(builder.use(guard + "_parts"), "own")))
        out.append(
            builder.let(
                guard + "_dependency",
                function_dependency(
                    builder,
                    builder.lower(builder.field(builder.use("lib"), "host_function_dependency")),
                    builder.concatenate(builder.use("name"), builder.string("_" + kind)),
                    ("cell",),
                    _function_type(builder, [builder.use("cell_input")], builder.use(guard + "_type")),
                    builder.stage(_guard_body(builder, kind)),
                ),
            )
        )
        out.append(
            builder.let(
                kind,
                code_value_value(
                    builder,
                    must_ok(
                        builder,
                        target_builder.macro_result(
                            builder,
                            builder.field(builder.use("lifetimes"), "call_of"),
                            builder.record(
                                entry("dependency", builder.lower(builder.use(guard + "_dependency"))),
                                entry("parameters", builder.tuple(builder.lower(builder.use("cell_input")))),
                                entry("return_type", builder.lower(builder.use(guard + "_type"))),
                            ),
                        ),
                    ),
                ),
            )
        )
    return out


def module(builder, variant=BOX, mutex_size=0):
    """The module of the box `variant`; `mutex_size` the bytes of the OS mutex a mutex block starts with (the uv
    project's fact, given by uv/mutex.py)."""
    target = TargetLlvm()
    label = variant + ".type"
    out = []
    target.imports(builder, out, heap=True)
    out.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    out.append(builder.let("values", builder.import_local("values", values.FILE)))
    out.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes_sys.atz")))
    bind_value_aspects(builder, out)
    out.append(builder.let("definer", builder.define()))
    out.append(builder.option_type_let())
    for name in ["i32", "u8", "void"]:
        out.append(builder.let(name, builder.field(builder.use("lib"), name)))
    for name, to in [("pointer_void", "void"), ("pointer_i32", "i32"), ("pointer_u8", "u8")]:
        out.append(builder.let(name, builder.call(builder.field(builder.use("lib"), "pointer"), builder.use(to))))
    for name in ["pointer_cast", "pointer_to_integer"]:
        out.append(builder.let(name, builder.field(builder.use("lib"), name)))
    # the thread walks (values.atz), failing host functions this module's failing bodies call
    for name in ["send", "sync"]:
        out.append(builder.let(name + "_check", builder.field(builder.use("values"), name + "_check")))
        target_builder.fails_imported(builder, name + "_check", builder.tuple())
    if variant == ARC:
        # the count's atomic operations (`llvm.atomic_function`): add and sub yield the old count
        for name, kind, operation, parameters, ordering in [
            ("atomic_add", "rmw", "add", ["pointer_i32", "i32"], "seq_cst"),
            ("atomic_subtract", "rmw", "sub", ["pointer_i32", "i32"], "seq_cst"),
            ("atomic_load", "load", "", ["pointer_i32"], "acquire"),
        ]:
            out.append(
                builder.let(
                    name,
                    builder.call(
                        builder.field(builder.use("lib"), "atomic_function"),
                        builder.record(
                            entry("kind", builder.string(kind)),
                            entry("op", builder.string(operation)),
                            entry("ordering", builder.string(ordering)),
                            entry("failure", builder.string("")),
                            entry(
                                "type",
                                function_type_of(
                                    builder,
                                    builder.use("lib"),
                                    [builder.use(name) for name in parameters],
                                    builder.use("i32"),
                                ),
                            ),
                        ),
                    ),
                )
            )
    if variant == MUTEX:
        out.append(builder.let("uv", builder.import_local("uv", "libuv_1_52.atz")))
    _handle(builder, out, "block_handle", variant, KINDS[variant])
    if variant in GUARDED:
        for guard, description, kinds, _, _ in GUARDS_OF[variant]:
            _handle(
                builder,
                out,
                guard,
                description,
                kinds,
                suspend_refused=(
                    "a mutex guard held across a suspension would block the loop's other tasks on the lock: drop it"
                    " before awaiting"
                    if variant == MUTEX
                    else None
                ),
            )
    define_object(
        builder,
        out,
        "box_declaration",
        label + " declaration",
        builder.record(*[entry(field, field_type) for field, field_type in _declaration_parts(builder, variant)]),
    )
    for field, field_type in _declaration_parts(builder, variant):
        accessor(builder, out, "box_declaration", field, field_type)
    xx_loc_fields = [entry("xx", target_builder.xx_type(builder)), entry("loc", target_builder.loc_type(builder))]
    floor_type = builder.field(builder.use("destructor"), "floor_type")
    set_function(
        builder,
        out,
        variant,
        "host_declare_with_floor",
        builder.record(*xx_loc_fields, entry("element", eval_type(builder)), entry("floor", floor_type)),
        object_type(builder, "box_declaration"),
        _declare(builder, variant, label),
        fails=True,
    )
    set_function(
        builder,
        out,
        variant,
        "host_declare",
        builder.record(*xx_loc_fields, entry("element", eval_type(builder))),
        object_type(builder, "box_declaration"),
        builder.sequence(
            builder.return_(
                host_call_record(
                    builder,
                    "host_declare_with_floor",
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("element", argument(builder, "element")),
                    entry("floor", floor_none(builder)),
                )
            )
        ),
        fails=True,
    )
    set_function(
        builder,
        out,
        variant,
        "host_define",
        builder.record(
            *xx_loc_fields,
            entry("declaration", object_type(builder, "box_declaration")),
            entry("element", eval_type(builder)),
        ),
        builder.module_builder.eval_value(),
        _define(builder, target, variant, label, _header(variant, mutex_size)),
        fails=True,
    )
    results = [
        (field, builder.call_method_no_argument(builder.use("__declaration"), field))
        for field in ["type", "ref", "mut"]
    ] + [("new", builder.use("__new"))]
    if variant in COUNTED:
        results += [
            (field, builder.call_method_no_argument(builder.use("__declaration"), field))
            for field in ["clone", "count"]
        ]
    if variant in GUARDED:
        results += [
            (kind, builder.call_method_no_argument(builder.use("__declaration"), kind))
            for _, _, _, kind, _ in GUARDS_OF[variant]
        ]
        results += [
            (name, builder.call_method_no_argument(builder.use("__declaration"), name))
            for name, _, _ in _guard_types(variant)
        ]
    parts = [
        builder.let("argument_value", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argument_value"))),
            return_method(builder, error_code_value(builder, loc(builder), label + ": argument has no value")),
        ),
        *const_type_argument(builder, label, builder.use("argument_value"), "element"),
        builder.let(
            "floor", floor_join(builder, floor_none(builder), builder.use("element"), code_value_type(builder))
        ),
        builder.let(
            "__declaration",
            unwrap_method(
                builder,
                host_call_record(
                    builder,
                    "host_declare_with_floor",
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("element", builder.use("element")),
                    entry("floor", builder.use("floor")),
                ),
                code_value_type(builder),
            ),
        ),
        builder.let(
            "__new",
            unwrap_method(
                builder,
                host_call_record(
                    builder,
                    "host_define",
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("declaration", builder.use("__declaration")),
                    entry("element", builder.use("element")),
                ),
                code_value_type(builder),
            ),
        ),
        target_builder.const_result(builder, *results),
    ]
    spec = [("type", "type"), ("ref", "type"), ("mut", "type"), ("new", "wrapper")]
    spec += [("clone", "wrapper"), ("count", "wrapper")] if variant in COUNTED else []
    if variant in GUARDED:
        spec += [(kind, "wrapper") for _, _, _, kind, _ in GUARDS_OF[variant]]
        spec += [(name, "type") for name, _, _ in _guard_types(variant)]
    const_function(
        builder,
        out,
        "box_definition",
        label,
        body(builder, *parts),
        result=("record", spec),
        argument_spec="type",
    )
    out.append(builder.finish(builder.use("definer")))
    out.append(
        builder.return_(
            builder.record(
                entry("type", builder.field(builder.use("box_definition"), "func")),
                entry("host_declare", builder.use("host_declare")),
                entry("host_define", builder.use("host_define")),
                entry("box_declaration", builder.record(entry("type", object_type(builder, "box_declaration")))),
            )
        )
    )
    return out
