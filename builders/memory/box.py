"""box-llvm.atz / shared-llvm.atz / cell-llvm.atz: one value of any type on the heap, owned (`box`), counted
(`shared`) or borrow-checked at run time (`cell`), from this builder.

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

from .. import target_mb as tm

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
BODY_MOD = 2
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


def _dep(builder, name, arg, dh=BODY_HOST):
    """A call of the dependency bound as the host local `name`, in a dependency body."""
    return builder.call(lower_times(builder, builder.use(name), dh), arg)


def _count(builder, blk):
    """The count cell of the shared block `blk` (a `pv`)."""
    return header_cell(builder, blk, 0, "pi32", BODY_MOD)


def _elem_place(builder, blk):
    """The element's place in the block `blk` (through the element dependency), as the defined element type (`pfin`:
    the declared element's pointer cast to it)."""
    cast = lower_times(builder, builder.use("ptr_cast"), BODY_HOST)
    return tm.pointer_at(
        builder,
        convert(builder, cast, _dep(builder, "m_elem", blk), lower_times(builder, builder.use("pfin"), BODY_HOST)),
        builder.number(0),
    )


def _elem_body(builder, variant):
    """elem(b) -> ptr(elem): the element's address, `off` bytes into the block (a count before it in a shared one)."""
    cast = lower_times(builder, builder.use("ptr_cast"), BODY_HOST)
    pelem = lower_times(builder, builder.use("pelem"), BODY_HOST)
    if variant == BOX:
        return builder.sequence(builder.return_(convert(builder, cast, builder.use("b"), pelem)))
    at = builder.module_builder.operator_add(
        convert(builder, cast, builder.use("b"), lower_times(builder, builder.use("pu8"), BODY_MOD)),
        lower_times(builder, builder.use("off"), BODY_HOST),
    )
    return builder.sequence(builder.return_(convert(builder, cast, at, pelem)))


def _new_body(builder, tg, variant):
    """new(x) -> pv: a block (the allocation traps when it fails), the count one (shared) or no borrows (cell), `x`
    put in it."""
    count_one = (
        [builder.module_builder.set(_count(builder, builder.use("b")), builder.number({SHARED: 1, CELL: 0}[variant]))]
        if variant != BOX
        else []
    )
    return builder.sequence(
        builder.let("b", tg.malloc(builder, lower_times(builder, builder.use("bsize"), BODY_HOST), BODY_MOD)),
        *count_one,
        builder.call(
            lower_times(builder, builder.field(builder.use("values"), "elem_put"), BODY_MOD),
            builder.tuple(_elem_place(builder, builder.use("b")), builder.use("x")),
        ),
        builder.return_(builder.use("b")),
    )


def _free_body(builder, tg, variant):
    """free(b) (a box's drop) / release(b) (a shared owner's drop: one less, the last one frees): the element taken
    out into a binding whose drop drops it (when its type drops), then the block freed."""
    taken = builder.sequence(
        builder.let(
            "__o",
            builder.call(
                lower_times(builder, builder.field(builder.use("values"), "elem_take"), BODY_MOD),
                _elem_place(builder, builder.use("b")),
            ),
        )
    )
    freed = tg.free(builder, builder.use("b"), BODY_MOD)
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
            tm.sys_raw(
                builder,
                builder.use("r"),
                lower_times(builder, builder.field(builder.use("destructor"), "raw_key"), BODY_MOD),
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
                tm.sys_raw(
                    builder,
                    builder.use("r"),
                    lower_times(builder, builder.field(builder.use("destructor"), "raw_key"), BODY_MOD),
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
    g = "rg" if kind == "read" else "wg"
    return builder.sequence(
        builder.let(
            "b",
            tm.sys_raw(
                builder,
                builder.use("c"),
                lower_times(builder, builder.field(builder.use("destructor"), "raw_key"), BODY_MOD),
            ),
        ),
        builder.if_only(
            conflict,
            builder.call(lower_times(builder, builder.field(builder.use("lib"), "trap"), BODY_MOD), builder.tuple()),
        ),
        builder.module_builder.set(state, taken),
        builder.let(
            "p",
            convert(
                builder,
                lower_times(builder, builder.use("ptr_cast"), BODY_HOST),
                builder.use("b"),
                lower_times(builder, builder.use("pv"), BODY_MOD),
            ),
        ),
        builder.return_(
            builder.module_builder.as_(
                builder.module_builder.as_(builder.use("p"), lower_times(builder, builder.use(g + "_raw"), BODY_HOST)),
                lower_times(builder, builder.use(g + "_own"), BODY_HOST),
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


def _handle(builder, x, obj, desc, kinds):
    """The unowned handle type `obj` (a box, shared or cell block's, or a cell guard's): a pointer to the block
    carrying the element type and the element dependency; `get` when `kinds` has it."""
    fields = [
        entry(
            f,
            (
                builder.field(builder.use("destructor"), "floor_t")
                if f == "floor"
                else builder.module_builder.eval_value() if f.startswith("m_") else eval_type(builder)
            ),
        )
        for f in FIELDS
    ]
    methods = list(kinds)
    handle_type(
        builder,
        x,
        obj,
        obj + "_m",
        desc,
        fields,
        {},
        methods,
        under="pv",
        description_expression=builder.concatenate(
            builder.string(desc + "("), type_description(builder, tm.inner_field(builder, "elem")), builder.string(")")
        ),
        identity="elem",
        ptr_cast=builder.lower(builder.use("ptr_cast")),
        kinds=kinds,
        extra_dispatch=[levels_dispatch(builder)],
    )
    levels_impl(builder, x, obj)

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
                            tm.pointer_at(
                                builder,
                                builder.call(builder.lower(builder.use("m_elem")), self_value(builder)),
                                builder.number(0),
                            ),
                        ),
                    ),
                ),
            ),
        )

    handle_methods(builder, x, obj, obj + "_m", fields, methods, method_body, host=tuple(methods))


def _failing(builder):
    """The `Fail` of a failing host function's body: its messages and errors leave it as its error result."""
    return Fail(lambda msg: fail_error(builder, loc(builder), msg), lambda errs: fail_errors(builder, errs), True)


def _lowered(builder):
    """Host statements: the module's llvm bindings a dependency body uses, as host locals."""
    return [
        builder.let(name, builder.lower(builder.use(name)))
        for name in ["pv", "pi32", "void", "i32", "ptr_cast", "ptr_to_int"]
    ]


def _fn_t(builder, params, ret):
    return function_type_of(builder, builder.lower(builder.use("lib")), params, ret)


def _declared(builder, name, suffix, params, fn_type):
    """Host expression: the dependency `<name>_<suffix>` declared (its body given by `h_define`)."""
    return builder.call(
        builder.lower(builder.field(builder.use("lib"), "h_func_declare")),
        builder.record(
            entry("name", builder.concatenate(builder.use(name), builder.string("_" + suffix))),
            entry(
                "params",
                builder.list_new(builder.module_builder.types_string(), *[builder.string(pn) for pn in params]),
            ),
            entry("ty", fn_type),
        ),
    )


def _decl_parts(builder, variant):
    """The `bdecl` object's parts (name, type): what `type(elem)` yields but `new`, and what `h_define` reads (the
    owned type's adopting type `own`, the declared element `elem` and its pointer `pelem`, the floor it was declared
    with, the dependency name prefix and the two declared dependencies)."""
    vt = builder.module_builder.eval_value()
    parts = [(f, eval_type(builder)) for f in ["type", "ref", "mut", "own", "elem", "pelem"]]
    parts += [
        ("floor", builder.field(builder.use("destructor"), "floor_t")),
        ("name", builder.module_builder.types_string()),
    ]
    parts += [("m_elem", vt), ("free_dep", vt)]
    if variant == SHARED:
        parts += [("clone", vt), ("count", vt)]
    if variant == CELL:
        parts += [("read", vt), ("write", vt)]
        parts += [(n, eval_type(builder)) for n, _, _ in _cell_types()]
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
            _declared(builder, "name", "elem", ("b",), _fn_t(builder, [builder.use("pv")], builder.use("pelem"))),
        )
    )
    out.append(
        builder.let(
            "free_dep",
            _declared(builder, "name", release, ("b",), _fn_t(builder, [builder.use("pv")], builder.use("void"))),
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
    parts = [(f, builder.field(builder.use("owned_r"), f)) for f in ["type", "ref", "mut", "own"]]
    parts += [(f, builder.use(f)) for f in ["elem", "pelem", "floor", "name", "m_elem", "free_dep"]]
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
                    _fn_t(builder, [builder.field(builder.use("owned_r"), "ref")], builder.use("pv")),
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
                    _fn_t(builder, [builder.field(builder.use("owned_r"), "ref")], builder.use("i32")),
                    builder.stage(_count_body(builder)),
                ),
            )
        )
        parts += [(f, builder.use(f)) for f in ["clone", "count"]]
    if variant == CELL:
        out += _guards(builder, label, fail)
        parts += [(f, builder.use(f)) for f in ["read", "write"]]
        parts += [(n, builder.field(builder.use(g + "_r"), part)) for n, g, part in _cell_types()]
    out.append(builder.return_(construct(builder, "bdecl", *[entry(f, v) for f, v in parts])))
    return body(builder, *out)


def _define(builder, tg, variant, label):
    """The body of `h_define({xx, loc, decl, elem})`: the element checks (no borrow part, a size and an alignment, no
    level floor when declared without one), the layout, the declared dependencies' bodies and `new`'s dependency;
    yields `new`, the owning constructor."""
    fail = _failing(builder)
    d = builder.use("decl")
    out = [
        builder.let("decl", argument(builder, "decl")),
        builder.let("elem", argument(builder, "elem")),
        *_lowered(builder),
    ]
    # the element type's borrow, size, alignment and floor checks: all errors together
    out += [
        tm.gather_let(builder, "__tc"),
        refuse_borrow_part(
            builder,
            label,
            builder.string("the element type"),
            builder.use("elem"),
            tm.fail_collect(builder, "__tc", builder.sequence()),
        ),
        tm.part_option(
            builder,
            "__tc",
            "elem_size",
            tm.int_type(builder),
            lambda pf: size_of(builder, label, builder.use("elem"), "elem_size", pf),
        ),
        tm.part_option(
            builder,
            "__tc",
            "elem_align",
            tm.int_type(builder),
            lambda pf: tm.layout_of(
                builder, label, builder.use("elem"), "elem_align", "align_i", "align", "alignment", pf
            ),
        ),
        builder.if_only(
            and_bool(
                builder,
                builder.not_(builder.field(builder.call_method_no_argument(d, "floor"), "is_some")),
                builder.field(floor_join(builder, floor_none(builder), builder.use("elem"), None), "is_some"),
            ),
            tm.fail_collect(builder, "__tc", builder.sequence())(
                builder.string(
                    label + ": the element type holds lifetime levels, but the box was declared without (h_declare)"
                )
            ),
        ),
        tm.fail_gathered(builder, "__tc", fail),
        tm.part_value(builder, "elem_size"),
        tm.part_value(builder, "elem_align"),
    ]
    out += [builder.let(f, builder.call_method_no_argument(d, f)) for f in ["name", "pelem", "m_elem", "free_dep"]]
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
        out.append(builder.let("off", tm.round_up(builder, builder.int_of(COUNT_BYTES), builder.use("elem_align"))))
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
    def impl(dep, body_):
        return builder.call(
            builder.lower(builder.field(builder.use("lib"), "h_func_impl")),
            builder.record(entry("dep", builder.use(dep)), entry("body", body_)),
        )

    out.append(
        builder.module_builder.try_catch_finally(
            builder.sequence(
                builder.let("__di", impl("m_elem", builder.stage(_elem_body(builder, variant)))),
                builder.let("__dj", impl("free_dep", _free_body(builder, tg, variant))),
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
                _fn_t(builder, [builder.use("elem")], builder.use("pv")),
                builder.stage(_new_body(builder, tg, variant)),
            ),
        )
    )
    out.append(
        builder.return_(
            builder.call(
                builder.lower(builder.field(builder.use("destructor"), "owning_of")),
                builder.record(
                    entry("own", builder.call_method_no_argument(d, "own")), entry("new", builder.use("new_dep"))
                ),
            )
        )
    )
    return body(builder, *out)


def _cell_types():
    """The cell's guard types: (result name, guard, owned-type part)."""
    return [
        (role + suffix, g, part)
        for g, role in [("rg", "reader"), ("wg", "writer")]
        for suffix, part in [("", "type"), ("_ref", "ref"), ("_mut", "mut")]
        if not (g == "rg" and part == "mut")
    ]


def _raw_of(builder, obj):
    """Host expression: the handle type `obj` over the host locals of its fields."""
    return builder.module_builder.as_(
        builder.call(
            builder.lower(builder.field(builder.use(obj), "new")),
            builder.record(*[entry(f, builder.use(f)) for f in FIELDS]),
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
                tm.macro_result(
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
    for g, _, _, kind, release in GUARDS:
        out.append(builder.let(g + "_raw", _raw_of(builder, g)))
        out.append(
            builder.let(
                g + "_rel",
                function_dependency(
                    builder,
                    builder.lower(builder.field(builder.use("lib"), "h_func_dep")),
                    builder.concatenate(builder.use("name"), builder.string("_" + release)),
                    ("b",),
                    _fn_t(builder, [builder.use("pv")], builder.use("void")),
                    builder.stage(_release_body(builder, kind)),
                ),
            )
        )
        out.append(
            builder.let(
                g + "_r",
                builder.call(
                    builder.lower(builder.field(builder.use("destructor"), "owned_of")),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("under", builder.use(g + "_raw")),
                        entry(
                            "destroy",
                            builder.stage(builder.call(builder.lower(builder.use(g + "_rel")), builder.use("self"))),
                        ),
                    ),
                ),
            )
        )
        out.append(builder.let(g + "_type", builder.field(builder.use(g + "_r"), "type")))
        out.append(builder.let(g + "_own", builder.field(builder.use(g + "_r"), "own")))
        out.append(
            builder.let(
                g + "_dep",
                function_dependency(
                    builder,
                    builder.lower(builder.field(builder.use("lib"), "h_func_dep")),
                    builder.concatenate(builder.use("name"), builder.string("_" + kind)),
                    ("c",),
                    _fn_t(builder, [builder.use("cin")], builder.use(g + "_type")),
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
                        tm.macro_result(
                            builder,
                            builder.field(builder.use("lifetimes"), "call_of"),
                            builder.record(
                                entry("dep", builder.lower(builder.use(g + "_dep"))),
                                entry("params", builder.tuple(builder.lower(builder.use("cin")))),
                                entry("ret", builder.lower(builder.use(g + "_type"))),
                            ),
                        ),
                    ),
                ),
            )
        )
    return out


def module(builder, variant=BOX):
    tg = TargetLlvm()
    label = variant + ".type"
    x = []
    tg.imports(builder, x, heap=True)
    x.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    x.append(builder.let("values", builder.import_local("values", values.FILE)))
    x.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes-sys.atz")))
    bind_value_aspects(builder, x)
    x.append(builder.let("d", builder.define()))
    x.append(builder.option_type_let())
    for name in ["i32", "u8", "void"]:
        x.append(builder.let(name, builder.field(builder.use("lib"), name)))
    for name, to in [("pv", "void"), ("pi32", "i32"), ("pu8", "u8")]:
        x.append(builder.let(name, builder.call(builder.field(builder.use("lib"), "ptr"), builder.use(to))))
    for name in ["ptr_cast", "ptr_to_int"]:
        x.append(builder.let(name, builder.field(builder.use("lib"), name)))
    _handle(builder, x, "bt", variant, KINDS[variant])
    if variant == CELL:
        for g, desc, kinds, _, _ in GUARDS:
            _handle(builder, x, g, desc, kinds)
    define_object(
        builder,
        x,
        "bdecl",
        label + " declaration",
        builder.record(*[entry(f, ft) for f, ft in _decl_parts(builder, variant)]),
    )
    for f, ft in _decl_parts(builder, variant):
        accessor(builder, x, "bdecl", f, ft)
    xl = [entry("xx", tm.xx_type(builder)), entry("loc", tm.loc_type(builder))]
    floor_t = builder.field(builder.use("destructor"), "floor_t")
    set_function(
        builder,
        x,
        variant,
        "declare_h",
        builder.record(*xl, entry("elem", eval_type(builder)), entry("floor", floor_t)),
        object_type(builder, "bdecl"),
        _declare(builder, variant, label),
        fails=True,
    )
    set_function(
        builder,
        x,
        variant,
        "h_declare",
        builder.record(*xl, entry("elem", eval_type(builder))),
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
        x,
        variant,
        "h_define",
        builder.record(*xl, entry("decl", object_type(builder, "bdecl")), entry("elem", eval_type(builder))),
        builder.module_builder.eval_value(),
        _define(builder, tg, variant, label),
        fails=True,
    )
    results = [(f, builder.call_method_no_argument(builder.use("__bd"), f)) for f in ["type", "ref", "mut"]] + [
        ("new", builder.use("__bn"))
    ]
    if variant == SHARED:
        results += [(f, builder.call_method_no_argument(builder.use("__bd"), f)) for f in ["clone", "count"]]
    if variant == CELL:
        results += [(f, builder.call_method_no_argument(builder.use("__bd"), f)) for f in ["read", "write"]]
        results += [(n, builder.call_method_no_argument(builder.use("__bd"), n)) for n, _, _ in _cell_types()]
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
        tm.const_result(builder, *results),
    ]
    spec = [("type", "type"), ("ref", "type"), ("mut", "type"), ("new", "wrapper")]
    spec += [("clone", "wrapper"), ("count", "wrapper")] if variant == SHARED else []
    if variant == CELL:
        spec += [("read", "wrapper"), ("write", "wrapper")]
        spec += [(n, "type") for n, _, _ in _cell_types()]
    const_function(
        builder,
        x,
        "box_b",
        label,
        body(builder, *parts),
        result=("rec", spec),
        arg="type",
    )
    x.append(builder.finish(builder.use("d")))
    x.append(
        builder.return_(
            builder.record(
                entry("type", builder.field(builder.use("box_b"), "func")),
                entry("h_declare", builder.use("h_declare")),
                entry("h_define", builder.use("h_define")),
                entry("bdecl", builder.record(entry("type", object_type(builder, "bdecl")))),
            )
        )
    )
    return x
