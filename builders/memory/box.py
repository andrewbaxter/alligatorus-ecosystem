"""box-llvm.atz / shared-llvm.atz / cell-llvm.atz: one value of any type on the heap, owned (`box`), counted
(`shared`) or borrow-checked dynamically (`cell`), from this builder.

`box.type(elem)` yields `{type, ref, mut, new}` for a constant element type `elem` (which must have
values.atz's `size` and `align` aspects and may not be a borrow type):
- `new(x)` allocates a block for one `elem` (an allocation that fails traps), puts `x` in it (moving it: an owned
  temporary or binding) and yields the owner (destructor.atz's owning constructor: nothing adopts at the call site,
  and nothing else makes a box);
- `get()` is the element's in-place use (values.atz's element aspect, as a vec's `at(i)`): through a mutable borrow
  or the owner a mutable borrow (its fields read and assigned in place, an owned element assigned whole: the old one
  destroyed first), through a shared borrow a shared one;
- dropping the owner drops the element (when its type drops) and frees the block.
Neither the adopting type nor the unowned handle type is exported: no pointer becomes a box (or a shared owner) but
through `new` (or `clone`), so the block is always one this module allocated and initialized.
`shared.type(elem)` yields `{type, ref, mut, new, clone, count}`: the block holds a count (i32, single-threaded)
before the element, at the element's alignment; `new(x)` is as a box's with the count one; `clone(r)`, over a borrow
of a shared value, counts one more and yields another owner; `count(r)` is the number of owners (an i32, rusqlite's
`Rc::strong_count`); `get()` is the element's shared in-place use whatever the receiver (owners share it); dropping an
owner counts one less and, at zero, drops the element and frees the block. A sys layer handing an owner to C gives it
up with destructor-sys.atz's `forget` (the block pointer, one count with it) and takes it back by adopting the pointer
as `destructor.owner_parts(type).own` (its drop releases that count).
The functions (`box_<elem>_new`, `_elem`, `_free`; shared's `shared_<elem>_new`, `_elem`, `_release`, `_clone`,
`_count`) are dependencies (`func_dep`): a module gets each when its code first uses it, once. Memory comes from libc.

A type held through its own box (themodel-llvm's recursive types) is boxed before it is complete: the failing host
functions `h_declare({xx, loc, elem})` and `h_define({xx, loc, decl, elem})` split `type(elem)` in two.
`h_declare` needs only the element type (a declared record or union, its fields or payloads not given yet): it yields
a `bdecl` (exported as `bdecl.type`) whose `type()`, `ref()`, `mut()` (and shared's `clone()`/`count()`, a cell's
guards) are `type(elem)`'s, the dependencies whose bodies read the layout (`_elem`, `_free`/`_release`) declared
only, with no level floor. `h_define` once the element is complete (`elem` the declared element or the type over it
the element is in the end: an owned union over its declared view, whose drop the box's drop runs; `get()` reads the
declared element) checks it (no borrow part, a size and an alignment, no lifetime levels), gives those dependencies
their bodies and yields `new`, the owning constructor (a lowering wrapper) taking the complete element. `type(elem)`
is `h_declare` with the element's floor followed by `h_define` over the same type.
"""

from .. import target_mb

from . import destructor
from ..core import values
from ..eco_mb import entry
from ..collections.vec import size_of
from .destructor import floor_join, floor_none, levels_dispatch, levels_impl, refuse_borrow_part
from ..target_mb import (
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
    type_description,
    unwrap_code_value_method,
    unwrap_method,
    lower_times,
    xx,
)

BOX = "box"
SHARED = "shared"
CELL = "cell"
VARIANTS = [BOX, SHARED, CELL]

FILES = {variant: f"{variant}-llvm.atz" for variant in VARIANTS}

# Stage depths, as in vec.py: the dependencies' bodies are staged in the const function's host body.
BODY_MODULE = 2
BODY_HOST = 1
# The header (i32) at the start of a shared block (the count) and a cell's (the borrow state: the readers, -1 while
# written).
COUNT_BYTES = 4
WRITTEN = -1

# How `get` borrows the receiver (values.atz's `mkind_i`): a box's element and a cell writer's follow the reference
# they are reached through; owners of a shared value and cell readers only ever share it. A cell itself has no `get`:
# its element is reached through a guard.
INHERIT = {"get": ("inherit", "borrow")}
SHARE = {"get": ("shared", "borrow")}
KINDS = {BOX: INHERIT, SHARED: SHARE, CELL: {}}
# a cell's guards: the handle object, the description, the kinds, the function making one, its release
GUARDS = [("rg", "cell reader", SHARE, "read", "unread"), ("wg", "cell writer", INHERIT, "write", "unwrite")]
# What the handle type carries: the level floor, the element, the block and element pointer types, the element
# dependency.
FIELDS = ["floor", "elem", "pv", "pelem", "m_elem"]


def _dependency_call(builder, name, argument_value, depth=BODY_HOST):
    """A call of the dependency bound as the host local `name`, in a dependency body."""
    return builder.call(lower_times(builder, builder.use(name), depth), argument_value)


def _count(builder, block):
    """The count cell of the shared block `block` (a `pv`)."""
    return header_cell(builder, block, 0, "pi32", BODY_MODULE)


def _element_place(builder, block):
    """The element's place in the block `block` (through the element dependency), as the defined element type (`pfin`:
    the declared element's pointer cast to it)."""
    cast = lower_times(builder, builder.use("ptr_cast"), BODY_HOST)
    return target_mb.pointer_at(
        builder,
        convert(
            builder,
            cast,
            _dependency_call(builder, "m_elem", block),
            lower_times(builder, builder.use("pfin"), BODY_HOST),
        ),
        builder.number(0),
    )


def _element_body(builder, variant):
    """elem(b) -> ptr(elem): the element's address, `off` bytes into the block (a count before it in a shared one)."""
    cast = lower_times(builder, builder.use("ptr_cast"), BODY_HOST)
    element_pointer = lower_times(builder, builder.use("pelem"), BODY_HOST)
    if variant == BOX:
        return builder.sequence(builder.return_(convert(builder, cast, builder.use("b"), element_pointer)))
    at = builder.module_builder.operator_add(
        convert(builder, cast, builder.use("b"), lower_times(builder, builder.use("pu8"), BODY_MODULE)),
        lower_times(builder, builder.use("off"), BODY_HOST),
    )
    return builder.sequence(builder.return_(convert(builder, cast, at, element_pointer)))


def _new_body(builder, target, variant):
    """new(x) -> pv: a block (the allocation traps when it fails), the count one (shared) or no borrows (cell), `x`
    put in it."""
    count_one = (
        [builder.module_builder.set(_count(builder, builder.use("b")), builder.number({SHARED: 1, CELL: 0}[variant]))]
        if variant != BOX
        else []
    )
    return builder.sequence(
        builder.let("b", target.malloc(builder, lower_times(builder, builder.use("bsize"), BODY_HOST), BODY_MODULE)),
        *count_one,
        builder.call(
            lower_times(builder, builder.field(builder.use("values"), "elem_put"), BODY_MODULE),
            builder.tuple(_element_place(builder, builder.use("b")), builder.use("x")),
        ),
        builder.return_(builder.use("b")),
    )


def _free_body(builder, target, variant):
    """free(b) (a box's drop) / release(b) (a shared owner's drop: one less, the last one frees): the element taken
    out into a binding whose drop drops it (when its type drops), then the block freed."""
    taken = builder.sequence(
        builder.let(
            "__o",
            builder.call(
                lower_times(builder, builder.field(builder.use("values"), "elem_take"), BODY_MODULE),
                _element_place(builder, builder.use("b")),
            ),
        )
    )
    freed = target.free(builder, builder.use("b"), BODY_MODULE)
    last = builder.if_else(
        lower_times(builder, builder.use("elem_drops"), BODY_HOST),
        builder.sequence(taken, freed),
        builder.sequence(freed),
    )
    if variant != SHARED:
        return builder.stage(last)
    return builder.stage(
        builder.sequence(
            builder.let("n", builder.module_builder.operator_sub(_count(builder, builder.use("b")), builder.number(1))),
            builder.if_else(
                builder.equal(builder.use("n"), builder.number(0)),
                last,
                builder.module_builder.set(_count(builder, builder.use("b")), builder.use("n")),
            ),
        )
    )


def _clone_body(builder):
    """clone(r) -> pv: over a borrow of a shared value, one more count and the block (the owning constructor over
    this dependency adopts it as another owner)."""
    return builder.sequence(
        builder.let(
            "b",
            target_mb.sys_raw(
                builder,
                builder.use("r"),
                lower_times(builder, builder.field(builder.use("destructor"), "raw_key"), BODY_MODULE),
            ),
        ),
        builder.module_builder.set(
            _count(builder, builder.use("b")),
            builder.module_builder.operator_add(_count(builder, builder.use("b")), builder.number(1)),
        ),
        builder.return_(builder.use("b")),
    )


def _count_body(builder):
    """count(r) -> i32: over a borrow of a shared value, its owners (rusqlite's `Rc::strong_count`)."""
    return builder.sequence(
        builder.return_(
            _count(
                builder,
                target_mb.sys_raw(
                    builder,
                    builder.use("r"),
                    lower_times(builder, builder.field(builder.use("destructor"), "raw_key"), BODY_MODULE),
                ),
            )
        )
    )


def _guard_body(builder, kind):
    """read(c) / write(c): over a borrow of a cell, the borrow state checked (a writer present, or any guard for a
    writer, traps: the element is borrowed against the guard's kind) and taken, and the block as the guard (an owner
    holding a loan on `c`, so it cannot outlive the cell)."""
    state = _count(builder, builder.use("b"))
    if kind == "read":
        conflict = builder.equal(state, builder.number(WRITTEN))
        taken = builder.module_builder.operator_add(state, builder.number(1))
    else:
        conflict = builder.not_(builder.equal(state, builder.number(0)))
        taken = builder.number(WRITTEN)
    guard = "rg" if kind == "read" else "wg"
    return builder.sequence(
        builder.let(
            "b",
            target_mb.sys_raw(
                builder,
                builder.use("c"),
                lower_times(builder, builder.field(builder.use("destructor"), "raw_key"), BODY_MODULE),
            ),
        ),
        builder.if_only(
            conflict,
            builder.call(lower_times(builder, builder.field(builder.use("lib"), "trap"), BODY_MODULE), builder.tuple()),
        ),
        builder.module_builder.set(state, taken),
        builder.let(
            "p",
            convert(
                builder,
                lower_times(builder, builder.use("ptr_cast"), BODY_HOST),
                builder.use("b"),
                lower_times(builder, builder.use("pv"), BODY_MODULE),
            ),
        ),
        builder.return_(
            builder.module_builder.as_(
                builder.module_builder.as_(
                    builder.use("p"), lower_times(builder, builder.use(guard + "_raw"), BODY_HOST)
                ),
                lower_times(builder, builder.use(guard + "_own"), BODY_HOST),
            )
        ),
    )


def _release_body(builder, kind):
    """A guard's drop: one reader less, or no writer."""
    state = _count(builder, builder.use("b"))
    return builder.sequence(
        builder.module_builder.set(
            state,
            builder.module_builder.operator_sub(state, builder.number(1)) if kind == "read" else builder.number(0),
        )
    )


def _handle(builder, out, object_name, description, kinds):
    """The unowned handle type `object_name` (a box, shared or cell block's, or a cell guard's): a pointer to the block
    carrying the element type and the element dependency; `get` when `kinds` has it."""
    fields = [
        entry(
            field,
            (
                builder.field(builder.use("destructor"), "floor_t")
                if field == "floor"
                else builder.module_builder.eval_value() if field.startswith("m_") else eval_type(builder)
            ),
        )
        for field in FIELDS
    ]
    methods = list(kinds)
    handle_type(
        builder,
        out,
        object_name,
        object_name + "_m",
        description,
        fields,
        {},
        methods,
        under="pv",
        description_expression=builder.concatenate(
            builder.string(description + "("),
            type_description(builder, target_mb.inner_field(builder, "elem")),
            builder.string(")"),
        ),
        identity="elem",
        ptr_cast=builder.lower(builder.use("ptr_cast")),
        kinds=kinds,
        extra_dispatch=[levels_dispatch(builder)],
    )
    levels_impl(builder, out, object_name)

    def method_body(kind):
        # the element's place, used through its type's element aspect (host: the code value itself)
        return unwrap_code_value_method(
            builder,
            builder.call(
                builder.lower(builder.field(builder.use("values"), "elem_use_fn")),
                builder.record(
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry(
                        "cv",
                        staged_in(
                            builder,
                            target_mb.pointer_at(
                                builder,
                                builder.call(builder.lower(builder.use("m_elem")), self_value(builder)),
                                builder.number(0),
                            ),
                        ),
                    ),
                ),
            ),
        )

    handle_methods(builder, out, object_name, object_name + "_m", fields, methods, method_body, host=tuple(methods))


def _failing(builder):
    """The `Fail` of a failing host function's body: its messages and errors leave it as its error result."""
    return Fail(
        lambda message: fail_error(builder, loc(builder), message), lambda errors: fail_errors(builder, errors), True
    )


def _lowered(builder):
    """Host statements: the module's llvm bindings a dependency body uses, as host locals."""
    return [
        builder.let(name, builder.lower(builder.use(name)))
        for name in ["pv", "pi32", "void", "i32", "ptr_cast", "ptr_to_int"]
    ]


def _function_type(builder, parameters, result_type):
    return function_type_of(builder, builder.lower(builder.use("lib")), parameters, result_type)


def _declared(builder, name, suffix, parameters, function_type):
    """Host expression: the dependency `<name>_<suffix>` declared (its body given by `h_define`)."""
    return builder.call(
        builder.lower(builder.field(builder.use("lib"), "h_func_declare")),
        builder.record(
            entry("name", builder.concatenate(builder.use(name), builder.string("_" + suffix))),
            entry(
                "params",
                builder.list_new(
                    builder.module_builder.types_string(),
                    *[builder.string(parameter_name) for parameter_name in parameters],
                ),
            ),
            entry("ty", function_type),
        ),
    )


def _declaration_parts(builder, variant):
    """The `bdecl` object's parts (name, type): what `type(elem)` yields but `new`, and what `h_define` reads (the
    owned type's adopting type `own`, the declared element `elem` and its pointer `pelem`, the floor it was declared
    with, the dependency name prefix and the two declared dependencies)."""
    value_type = builder.module_builder.eval_value()
    parts = [(field, eval_type(builder)) for field in ["type", "ref", "mut", "own", "elem", "pelem"]]
    parts += [
        ("floor", builder.field(builder.use("destructor"), "floor_t")),
        ("name", builder.module_builder.types_string()),
    ]
    parts += [("m_elem", value_type), ("free_dep", value_type)]
    if variant == SHARED:
        parts += [("clone", value_type), ("count", value_type)]
    if variant == CELL:
        parts += [("read", value_type), ("write", value_type)]
        parts += [(name, eval_type(builder)) for name, _, _ in _cell_types()]
    return parts


def _declare(builder, variant, label):
    """The body of `declare_h({xx, loc, elem, floor})`: what needs only the element type and the level floor (the
    handle and owned types, the dependencies declared, shared's `clone`/`count` and the cell's guards, whose bodies do
    not depend on the layout), as a `bdecl`."""
    fail = _failing(builder)
    out = [
        builder.let("elem", argument(builder, "elem")),
        builder.let("floor", argument(builder, "floor")),
        *_lowered(builder),
    ]
    out.append(
        builder.let(
            "name",
            builder.concatenate(
                builder.string(variant + "_"), identifier_of(builder, type_description(builder, builder.use("elem")))
            ),
        )
    )
    out.append(
        builder.let(
            "pelem", builder.call(builder.lower(builder.field(builder.use("lib"), "h_ptr")), builder.use("elem"))
        )
    )
    release = "release" if variant == SHARED else "free"
    out.append(
        builder.let(
            "m_elem",
            _declared(
                builder, "name", "elem", ("b",), _function_type(builder, [builder.use("pv")], builder.use("pelem"))
            ),
        )
    )
    out.append(
        builder.let(
            "free_dep",
            _declared(
                builder, "name", release, ("b",), _function_type(builder, [builder.use("pv")], builder.use("void"))
            ),
        )
    )
    out.append(builder.let("raw", _raw_of(builder, "bt")))
    out.append(
        builder.let(
            "owned_r",
            builder.call(
                builder.lower(builder.field(builder.use("destructor"), "h_type")),
                builder.record(
                    entry("under", builder.use("raw")),
                    entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("free_dep")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    parts = [(field, builder.field(builder.use("owned_r"), field)) for field in ["type", "ref", "mut", "own"]]
    parts += [(field, builder.use(field)) for field in ["elem", "pelem", "floor", "name", "m_elem", "free_dep"]]
    if variant == SHARED:
        # over the owned type's borrow: made after it, a constant the module's own dependencies may lower
        out.append(
            builder.let(
                "clone_dep",
                function_dependency(
                    builder,
                    builder.lower(builder.field(builder.use("lib"), "h_func_dep")),
                    builder.concatenate(builder.use("name"), builder.string("_clone")),
                    ("r",),
                    _function_type(builder, [builder.field(builder.use("owned_r"), "ref")], builder.use("pv")),
                    builder.stage(_clone_body(builder)),
                ),
            )
        )
        out.append(
            builder.let(
                "clone",
                builder.call(
                    builder.lower(builder.field(builder.use("destructor"), "owning_of")),
                    builder.record(
                        entry("own", builder.field(builder.use("owned_r"), "own")),
                        entry("new", builder.use("clone_dep")),
                    ),
                ),
            )
        )
        out.append(
            builder.let(
                "count",
                function_dependency(
                    builder,
                    builder.lower(builder.field(builder.use("lib"), "h_func_dep")),
                    builder.concatenate(builder.use("name"), builder.string("_count")),
                    ("r",),
                    _function_type(builder, [builder.field(builder.use("owned_r"), "ref")], builder.use("i32")),
                    builder.stage(_count_body(builder)),
                ),
            )
        )
        parts += [(field, builder.use(field)) for field in ["clone", "count"]]
    if variant == CELL:
        out += _guards(builder, label, fail)
        parts += [(field, builder.use(field)) for field in ["read", "write"]]
        parts += [(name, builder.field(builder.use(guard + "_r"), part)) for name, guard, part in _cell_types()]
    out.append(builder.return_(construct(builder, "bdecl", *[entry(field, value) for field, value in parts])))
    return body(builder, *out)


def _define(builder, target, variant, label):
    """The body of `h_define({xx, loc, decl, elem})`: the element checks (no borrow part, a size and an alignment, no
    level floor when declared without one), the layout, the declared dependencies' bodies and `new`'s dependency;
    yields `new`, the owning constructor."""
    fail = _failing(builder)
    declaration = builder.use("decl")
    out = [
        builder.let("decl", argument(builder, "decl")),
        builder.let("elem", argument(builder, "elem")),
        *_lowered(builder),
    ]
    # the element type's borrow, size, alignment and floor checks: all errors together
    out += [
        target_mb.gather_let(builder, "__tc"),
        refuse_borrow_part(
            builder,
            label,
            builder.string("the element type"),
            builder.use("elem"),
            target_mb.fail_collect(builder, "__tc", builder.sequence()),
        ),
        target_mb.part_option(
            builder,
            "__tc",
            "elem_size",
            target_mb.int_type(builder),
            lambda part_fail: size_of(builder, label, builder.use("elem"), "elem_size", part_fail),
        ),
        target_mb.part_option(
            builder,
            "__tc",
            "elem_align",
            target_mb.int_type(builder),
            lambda part_fail: target_mb.layout_of(
                builder, label, builder.use("elem"), "elem_align", "align_i", "align", "alignment", part_fail
            ),
        ),
        builder.if_only(
            and_bool(
                builder,
                builder.not_(builder.field(builder.call_method_no_argument(declaration, "floor"), "is_some")),
                builder.field(floor_join(builder, floor_none(builder), builder.use("elem"), None), "is_some"),
            ),
            target_mb.fail_collect(builder, "__tc", builder.sequence())(
                builder.string(
                    label + ": the element type holds lifetime levels, but the box was declared without (h_declare)"
                )
            ),
        ),
        target_mb.fail_gathered(builder, "__tc", fail),
        target_mb.part_value(builder, "elem_size"),
        target_mb.part_value(builder, "elem_align"),
    ]
    out += [
        builder.let(field, builder.call_method_no_argument(declaration, field))
        for field in ["name", "pelem", "m_elem", "free_dep"]
    ]
    out.append(
        builder.let(
            "pfin", builder.call(builder.lower(builder.field(builder.use("lib"), "h_ptr")), builder.use("elem"))
        )
    )
    out.append(
        builder.let("elem_drops", has_aspect_type(builder, xx(builder), builder.use("elem"), drop_aspect(builder)))
    )
    # the element at its alignment after the header (shared, cell); a block of at least one byte
    if variant != BOX:
        out.append(
            builder.let("off", target_mb.round_up(builder, builder.int_of(COUNT_BYTES), builder.use("elem_align")))
        )
    else:
        out.append(builder.let("off", builder.int_of(0)))
    out.append(builder.let("bsum", builder.module_builder.operator_add(builder.use("off"), builder.use("elem_size"))))
    out.append(
        builder.let(
            "bsize",
            builder.if_else(
                builder.equal(builder.use("bsum"), builder.int_of(0)), builder.int_of(1), builder.use("bsum")
            ),
        )
    )

    # `h_func_impl` throws its misuse (a body given twice) to module-level code: caught, it leaves as the error result
    def implement(dependency, body_):
        return builder.call(
            builder.lower(builder.field(builder.use("lib"), "h_func_impl")),
            builder.record(entry("dep", builder.use(dependency)), entry("body", body_)),
        )

    out.append(
        builder.module_builder.try_catch_finally(
            builder.sequence(
                builder.let("__di", implement("m_elem", builder.stage(_element_body(builder, variant)))),
                builder.let("__dj", implement("free_dep", _free_body(builder, target, variant))),
            ),
            ("__fe", errors_type(builder), fail_errors(builder, builder.use("__fe"))),
            None,
        )
    )
    out.append(
        builder.let(
            "new_dep",
            function_dependency(
                builder,
                builder.lower(builder.field(builder.use("lib"), "h_func_dep")),
                builder.concatenate(builder.use("name"), builder.string("_new")),
                ("x",),
                _function_type(builder, [builder.use("elem")], builder.use("pv")),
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
                    entry("new", builder.use("new_dep")),
                ),
            )
        )
    )
    return body(builder, *out)


def _cell_types():
    """The cell's guard types: (result name, guard, owned-type part)."""
    return [
        (role + suffix, guard, part)
        for guard, role in [("rg", "reader"), ("wg", "writer")]
        for suffix, part in [("", "type"), ("_ref", "ref"), ("_mut", "mut")]
        if not (guard == "rg" and part == "mut")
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


def _guards(builder, label, fail):
    """Host statements (in `declare_h`, leaving by `fail`) after the cell's owned type (`owned_r`): per guard, its
    handle and owned types (`<g>_raw`, `<g>_type`, `<g>_own`; dropping one releases its borrow), and `read`/`write`,
    the lifetime functions (lifetimes.call_of) over a shared borrow of the cell yielding one."""
    out = [
        builder.let(
            "cin_cv",
            must_ok(
                builder,
                target_mb.macro_result(
                    builder,
                    builder.field(builder.use("lifetimes"), "input"),
                    builder.record(
                        entry("level", builder.number(0)),
                        entry("type", builder.lower(builder.field(builder.use("owned_r"), "ref"))),
                    ),
                ),
            ),
        ),
        *const_type_argument(builder, label, builder.use("cin_cv"), "cin", fail),
    ]
    for guard, _, _, kind, release in GUARDS:
        out.append(builder.let(guard + "_raw", _raw_of(builder, guard)))
        out.append(
            builder.let(
                guard + "_rel",
                function_dependency(
                    builder,
                    builder.lower(builder.field(builder.use("lib"), "h_func_dep")),
                    builder.concatenate(builder.use("name"), builder.string("_" + release)),
                    ("b",),
                    _function_type(builder, [builder.use("pv")], builder.use("void")),
                    builder.stage(_release_body(builder, kind)),
                ),
            )
        )
        out.append(
            builder.let(
                guard + "_r",
                builder.call(
                    builder.lower(builder.field(builder.use("destructor"), "owned_of")),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("under", builder.use(guard + "_raw")),
                        entry(
                            "destroy",
                            builder.stage(
                                builder.call(builder.lower(builder.use(guard + "_rel")), builder.use("self"))
                            ),
                        ),
                    ),
                ),
            )
        )
        out.append(builder.let(guard + "_type", builder.field(builder.use(guard + "_r"), "type")))
        out.append(builder.let(guard + "_own", builder.field(builder.use(guard + "_r"), "own")))
        out.append(
            builder.let(
                guard + "_dep",
                function_dependency(
                    builder,
                    builder.lower(builder.field(builder.use("lib"), "h_func_dep")),
                    builder.concatenate(builder.use("name"), builder.string("_" + kind)),
                    ("c",),
                    _function_type(builder, [builder.use("cin")], builder.use(guard + "_type")),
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
                        target_mb.macro_result(
                            builder,
                            builder.field(builder.use("lifetimes"), "call_of"),
                            builder.record(
                                entry("dep", builder.lower(builder.use(guard + "_dep"))),
                                entry("params", builder.tuple(builder.lower(builder.use("cin")))),
                                entry("ret", builder.lower(builder.use(guard + "_type"))),
                            ),
                        ),
                    ),
                ),
            )
        )
    return out


def module(builder, variant=BOX):
    target = TargetLlvm()
    label = variant + ".type"
    out = []
    target.imports(builder, out, heap=True)
    out.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    out.append(builder.let("values", builder.import_local("values", values.FILE)))
    out.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes-sys.atz")))
    bind_value_aspects(builder, out)
    out.append(builder.let("d", builder.define()))
    out.append(builder.option_type_let())
    for name in ["i32", "u8", "void"]:
        out.append(builder.let(name, builder.field(builder.use("lib"), name)))
    for name, to in [("pv", "void"), ("pi32", "i32"), ("pu8", "u8")]:
        out.append(builder.let(name, builder.call(builder.field(builder.use("lib"), "ptr"), builder.use(to))))
    for name in ["ptr_cast", "ptr_to_int"]:
        out.append(builder.let(name, builder.field(builder.use("lib"), name)))
    _handle(builder, out, "bt", variant, KINDS[variant])
    if variant == CELL:
        for guard, description, kinds, _, _ in GUARDS:
            _handle(builder, out, guard, description, kinds)
    define_object(
        builder,
        out,
        "bdecl",
        label + " declaration",
        builder.record(*[entry(field, field_type) for field, field_type in _declaration_parts(builder, variant)]),
    )
    for field, field_type in _declaration_parts(builder, variant):
        accessor(builder, out, "bdecl", field, field_type)
    xx_loc_fields = [entry("xx", target_mb.xx_type(builder)), entry("loc", target_mb.loc_type(builder))]
    floor_type = builder.field(builder.use("destructor"), "floor_t")
    set_function(
        builder,
        out,
        variant,
        "declare_h",
        builder.record(*xx_loc_fields, entry("elem", eval_type(builder)), entry("floor", floor_type)),
        object_type(builder, "bdecl"),
        _declare(builder, variant, label),
        fails=True,
    )
    set_function(
        builder,
        out,
        variant,
        "h_declare",
        builder.record(*xx_loc_fields, entry("elem", eval_type(builder))),
        object_type(builder, "bdecl"),
        builder.sequence(
            builder.return_(
                host_call_record(
                    builder,
                    "declare_h",
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("elem", argument(builder, "elem")),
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
        "h_define",
        builder.record(*xx_loc_fields, entry("decl", object_type(builder, "bdecl")), entry("elem", eval_type(builder))),
        builder.module_builder.eval_value(),
        _define(builder, target, variant, label),
        fails=True,
    )
    results = [
        (field, builder.call_method_no_argument(builder.use("__bd"), field)) for field in ["type", "ref", "mut"]
    ] + [("new", builder.use("__bn"))]
    if variant == SHARED:
        results += [
            (field, builder.call_method_no_argument(builder.use("__bd"), field)) for field in ["clone", "count"]
        ]
    if variant == CELL:
        results += [(field, builder.call_method_no_argument(builder.use("__bd"), field)) for field in ["read", "write"]]
        results += [(name, builder.call_method_no_argument(builder.use("__bd"), name)) for name, _, _ in _cell_types()]
    parts = [
        builder.let("argv", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argv"))),
            return_method(builder, error_code_value(builder, loc(builder), label + ": argument has no value")),
        ),
        *const_type_argument(builder, label, builder.use("argv"), "elem"),
        builder.let("floor", floor_join(builder, floor_none(builder), builder.use("elem"), code_value_type(builder))),
        builder.let(
            "__bd",
            unwrap_method(
                builder,
                host_call_record(
                    builder,
                    "declare_h",
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("elem", builder.use("elem")),
                    entry("floor", builder.use("floor")),
                ),
                code_value_type(builder),
            ),
        ),
        builder.let(
            "__bn",
            unwrap_method(
                builder,
                host_call_record(
                    builder,
                    "h_define",
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("decl", builder.use("__bd")),
                    entry("elem", builder.use("elem")),
                ),
                code_value_type(builder),
            ),
        ),
        target_mb.const_result(builder, *results),
    ]
    spec = [("type", "type"), ("ref", "type"), ("mut", "type"), ("new", "wrapper")]
    spec += [("clone", "wrapper"), ("count", "wrapper")] if variant == SHARED else []
    if variant == CELL:
        spec += [("read", "wrapper"), ("write", "wrapper")]
        spec += [(name, "type") for name, _, _ in _cell_types()]
    const_function(
        builder,
        out,
        "box_b",
        label,
        body(builder, *parts),
        result=("rec", spec),
        arg="type",
    )
    out.append(builder.finish(builder.use("d")))
    out.append(
        builder.return_(
            builder.record(
                entry("type", builder.field(builder.use("box_b"), "func")),
                entry("h_declare", builder.use("h_declare")),
                entry("h_define", builder.use("h_define")),
                entry("bdecl", builder.record(entry("type", object_type(builder, "bdecl")))),
            )
        )
    )
    return out
