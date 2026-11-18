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
"""

from .. import target_mb as tm

from . import destructor
from ..core import values
from ..eco_mb import p
from ..collections.vec import size_of
from .destructor import floor_join, floor_none, levels_dispatch, levels_impl, refuse_borrow_part
from ..target_mb import (
    TargetLlvm,
    a,
    bind_value_aspects,
    body,
    const_fn,
    const_type_arg,
    conv,
    cve_has,
    cve_t,
    cve_value,
    drop_i,
    err_cve,
    fail_ret,
    fn_type_of,
    func_dep,
    handle_methods,
    handle_type,
    has_b,
    header_cell,
    ident_of,
    loc,
    ret_m,
    self_v,
    staged_in,
    ty,
    ty_desc,
    unwrap_cve_m,
    up,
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


def _dep(e, name, arg, dh=BODY_HOST):
    """A call of the dependency bound as the host local `name`, in a dependency body."""
    return e.call(up(e, e.v(name), dh), arg)


def _count(e, blk):
    """The count cell of the shared block `blk` (a `pv`)."""
    return header_cell(e, blk, 0, "pi32", BODY_MOD)


def _elem_place(e, blk):
    """The element's place in the block `blk` (through the element dependency)."""
    return tm.ptr_at(e, _dep(e, "m_elem", blk), e.n(0))


def _elem_body(e, variant):
    """elem(b) -> ptr(elem): the element's address, `off` bytes into the block (a count before it in a shared one)."""
    cast = up(e, e.v("ptr_cast"), BODY_HOST)
    pelem = up(e, e.v("pelem"), BODY_HOST)
    if variant == BOX:
        return e.seq(e.ret(conv(e, cast, e.v("b"), pelem)))
    at = e.mb.operator_add(conv(e, cast, e.v("b"), up(e, e.v("pu8"), BODY_MOD)), up(e, e.v("off"), BODY_HOST))
    return e.seq(e.ret(conv(e, cast, at, pelem)))


def _new_body(e, tg, variant):
    """new(x) -> pv: a block (the allocation traps when it fails), the count one (shared) or no borrows (cell), `x`
    put in it."""
    count_one = [e.mb.set(_count(e, e.v("b")), e.n({SHARED: 1, CELL: 0}[variant]))] if variant != BOX else []
    return e.seq(
        e.let("b", tg.malloc(e, up(e, e.v("bsize"), BODY_HOST), BODY_MOD)),
        *count_one,
        e.call(up(e, e.fld(e.v("values"), "elem_put"), BODY_MOD), e.tup(_elem_place(e, e.v("b")), e.v("x"))),
        e.ret(e.v("b")),
    )


def _free_body(e, tg, variant):
    """free(b) (a box's drop) / release(b) (a shared owner's drop: one less, the last one frees): the element taken
    out into a binding whose drop drops it (when its type drops), then the block freed."""
    taken = e.seq(e.let("__o", e.call(up(e, e.fld(e.v("values"), "elem_take"), BODY_MOD), _elem_place(e, e.v("b")))))
    freed = tg.free(e, e.v("b"), BODY_MOD)
    last = e.if_else(up(e, e.v("elem_drops"), BODY_HOST), e.seq(taken, freed), e.seq(freed))
    if variant != SHARED:
        return e.stage(last)
    return e.stage(
        e.seq(
            e.let("n", e.mb.operator_sub(_count(e, e.v("b")), e.n(1))),
            e.if_else(e.eq(e.v("n"), e.n(0)), last, e.mb.set(_count(e, e.v("b")), e.v("n"))),
        )
    )


def _clone_body(e):
    """clone(r) -> pv: over a borrow of a shared value, one more count and the block (the owning constructor over
    this dependency adopts it as another owner)."""
    return e.seq(
        e.let("b", tm.sys_raw(e, e.v("r"), up(e, e.fld(e.v("destructor"), "raw_key"), BODY_MOD))),
        e.mb.set(_count(e, e.v("b")), e.mb.operator_add(_count(e, e.v("b")), e.n(1))),
        e.ret(e.v("b")),
    )


def _count_body(e):
    """count(r) -> i32: over a borrow of a shared value, its owners (rusqlite's `Rc::strong_count`)."""
    return e.seq(e.ret(_count(e, tm.sys_raw(e, e.v("r"), up(e, e.fld(e.v("destructor"), "raw_key"), BODY_MOD)))))


def _guard_body(e, kind):
    """read(c) / write(c): over a borrow of a cell, the borrow state checked (a writer present, or any guard for a
    writer, traps: the element is borrowed against the guard's kind) and taken, and the block as the guard (an owner
    holding a loan on `c`, so it cannot outlive the cell)."""
    state = _count(e, e.v("b"))
    if kind == "read":
        conflict = e.eq(state, e.n(WRITTEN))
        taken = e.mb.operator_add(state, e.n(1))
    else:
        conflict = e.not_(e.eq(state, e.n(0)))
        taken = e.n(WRITTEN)
    g = "rg" if kind == "read" else "wg"
    return e.seq(
        e.let("b", tm.sys_raw(e, e.v("c"), up(e, e.fld(e.v("destructor"), "raw_key"), BODY_MOD))),
        e.if_only(conflict, e.call(up(e, e.fld(e.v("lib"), "trap"), BODY_MOD), e.tup())),
        e.mb.set(state, taken),
        e.let("p", conv(e, up(e, e.v("ptr_cast"), BODY_HOST), e.v("b"), up(e, e.v("pv"), BODY_MOD))),
        e.ret(e.mb.as_(e.mb.as_(e.v("p"), up(e, e.v(g + "_raw"), BODY_HOST)), up(e, e.v(g + "_own"), BODY_HOST))),
    )


def _release_body(e, kind):
    """A guard's drop: one reader less, or no writer."""
    state = _count(e, e.v("b"))
    return e.seq(e.mb.set(state, e.mb.operator_sub(state, e.n(1)) if kind == "read" else e.n(0)))


def _handle(e, x, obj, desc, kinds):
    """The unowned handle type `obj` (a box, shared or cell block's, or a cell guard's): a pointer to the block
    carrying the element type and the element dependency; `get` when `kinds` has it."""
    fields = [
        p(
            f,
            (
                e.fld(e.v("destructor"), "floor_t")
                if f == "floor"
                else e.mb.eval_value() if f.startswith("m_") else ty(e)
            ),
        )
        for f in FIELDS
    ]
    methods = list(kinds)
    handle_type(
        e,
        x,
        obj,
        obj + "_m",
        desc,
        fields,
        {},
        methods,
        under="pv",
        desc_expr=e.cat(e.s(desc + "("), ty_desc(e, tm.in_(e, "elem")), e.s(")")),
        identity="elem",
        ptr_cast=e.lower(e.v("ptr_cast")),
        kinds=kinds,
        extra_dispatch=[levels_dispatch(e)],
    )
    levels_impl(e, x, obj)

    def method_body(kind):
        # the element's place, used through its type's element aspect (host: the code value itself)
        return unwrap_cve_m(
            e,
            e.call(
                e.lower(e.fld(e.v("values"), "elem_use_fn")),
                e.rec(
                    p("xx", xx(e)),
                    p("loc", loc(e)),
                    p("cv", staged_in(e, tm.ptr_at(e, e.call(e.lower(e.v("m_elem")), self_v(e)), e.n(0)))),
                ),
            ),
        )

    handle_methods(e, x, obj, obj + "_m", fields, methods, method_body, host=tuple(methods))


def _host(e, tg, variant, label, out):
    """In the const function's host body, after the element checks: the layout, the dependencies, the handle and the
    owned types; the result constant."""
    for name in ["pv", "pi32", "void", "i32", "ptr_cast", "ptr_to_int"]:
        out.append(e.let(name, e.lower(e.v(name))))
    out.append(e.let("elem_drops", has_b(e, xx(e), e.v("elem"), drop_i(e))))
    out.append(e.let("pelem", e.call(e.lower(e.fld(e.v("lib"), "h_ptr")), e.v("elem"))))
    # the element at its alignment after the header (shared, cell); a block of at least one byte
    if variant != BOX:
        out.append(e.let("off", tm.round_up(e, e.int_of(COUNT_BYTES), e.v("elem_align"))))
    else:
        out.append(e.let("off", e.int_of(0)))
    out.append(e.let("bsum", e.mb.operator_add(e.v("off"), e.v("elem_size"))))
    out.append(e.let("bsize", e.if_else(e.eq(e.v("bsum"), e.int_of(0)), e.int_of(1), e.v("bsum"))))

    def fn_t(params, ret):
        return fn_type_of(e, e.lower(e.v("lib")), params, ret)

    release = "release" if variant == SHARED else "free"
    for local, suffix, params, fn_type, fbody in [
        ("m_elem", "elem", ("b",), fn_t([e.v("pv")], e.v("pelem")), e.stage(_elem_body(e, variant))),
        ("new_dep", "new", ("x",), fn_t([e.v("elem")], e.v("pv")), e.stage(_new_body(e, tg, variant))),
        ("free_dep", release, ("b",), fn_t([e.v("pv")], e.v("void")), _free_body(e, tg, variant)),
    ]:
        out.append(
            e.let(
                local,
                func_dep(
                    e,
                    e.lower(e.fld(e.v("lib"), "h_func_dep")),
                    e.cat(e.v("name"), e.s("_" + suffix)),
                    params,
                    fn_type,
                    fbody,
                ),
            )
        )
    out.append(
        e.let(
            "raw",
            _raw_of(e, "bt"),
        )
    )
    out.append(
        e.let(
            "owned_r",
            e.call(
                e.lower(e.fld(e.v("destructor"), "h_owning")),
                e.rec(
                    p("under", e.v("raw")),
                    p("destroy", e.stage(e.call(e.lower(e.v("free_dep")), e.v("self")))),
                    p("new", e.v("new_dep")),
                ),
            ),
        )
    )
    # no adopting type and no raw handle: `new` (and `clone`) are the only ways to an owner
    results = [*[(f, e.fld(e.v("owned_r"), f)) for f in ["type", "ref", "mut"]], ("new", e.fld(e.v("owned_r"), "new"))]
    if variant == SHARED:
        # over the owned type's borrow: made after it, a constant the module's own dependencies may lower
        out.append(
            e.let(
                "clone_dep",
                func_dep(
                    e,
                    e.lower(e.fld(e.v("lib"), "h_func_dep")),
                    e.cat(e.v("name"), e.s("_clone")),
                    ("r",),
                    fn_t([e.fld(e.v("owned_r"), "ref")], e.v("pv")),
                    e.stage(_clone_body(e)),
                ),
            )
        )
        out.append(
            e.let(
                "clone",
                e.call(
                    e.lower(e.fld(e.v("destructor"), "owning_of")),
                    e.rec(p("own", e.fld(e.v("owned_r"), "own")), p("new", e.v("clone_dep"))),
                ),
            )
        )
        results.append(("clone", e.v("clone")))
        out.append(
            e.let(
                "count",
                func_dep(
                    e,
                    e.lower(e.fld(e.v("lib"), "h_func_dep")),
                    e.cat(e.v("name"), e.s("_count")),
                    ("r",),
                    fn_t([e.fld(e.v("owned_r"), "ref")], e.v("i32")),
                    e.stage(_count_body(e)),
                ),
            )
        )
        results.append(("count", e.v("count")))
    if variant == CELL:
        out += _guards(e, label, fn_t)
        results += [("read", e.v("read")), ("write", e.v("write"))]
        results += [
            (role + suffix, e.fld(e.v(g + "_r"), part))
            for g, role in [("rg", "reader"), ("wg", "writer")]
            for suffix, part in [("", "type"), ("_ref", "ref"), ("_mut", "mut")]
            if not (g == "rg" and part == "mut")
        ]
    out.append(tm.const_result(e, *results))


def _raw_of(e, obj):
    """Host expression: the handle type `obj` over the host locals of its fields."""
    return e.mb.as_(e.call(e.lower(e.fld(e.v(obj), "new")), e.rec(*[p(f, e.v(f)) for f in FIELDS])), e.mb.eval_type())


def _guards(e, label, fn_t):
    """Host statements after the cell's owned type (`owned_r`): per guard, its handle and owned types (`<g>_raw`,
    `<g>_type`, `<g>_own`; dropping one releases its borrow), and `read`/`write`, the lifetime functions
    (lifetimes.call_of) over a shared borrow of the cell yielding one."""
    out = [
        *tm.macro_type(
            e,
            label,
            e.fld(e.v("lifetimes"), "input"),
            e.rec(p("level", e.n(0)), p("type", e.lower(e.fld(e.v("owned_r"), "ref")))),
            "cin",
        )
    ]
    for g, _, _, kind, release in GUARDS:
        out.append(e.let(g + "_raw", _raw_of(e, g)))
        out.append(
            e.let(
                g + "_rel",
                func_dep(
                    e,
                    e.lower(e.fld(e.v("lib"), "h_func_dep")),
                    e.cat(e.v("name"), e.s("_" + release)),
                    ("b",),
                    fn_t([e.v("pv")], e.v("void")),
                    e.stage(_release_body(e, kind)),
                ),
            )
        )
        out.append(
            e.let(
                g + "_r",
                e.call(
                    e.lower(e.fld(e.v("destructor"), "owned_of")),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p("under", e.v(g + "_raw")),
                        p("destroy", e.stage(e.call(e.lower(e.v(g + "_rel")), e.v("self")))),
                    ),
                ),
            )
        )
        out.append(e.let(g + "_type", e.fld(e.v(g + "_r"), "type")))
        out.append(e.let(g + "_own", e.fld(e.v(g + "_r"), "own")))
        out.append(
            e.let(
                g + "_dep",
                func_dep(
                    e,
                    e.lower(e.fld(e.v("lib"), "h_func_dep")),
                    e.cat(e.v("name"), e.s("_" + kind)),
                    ("c",),
                    fn_t([e.v("cin")], e.v(g + "_type")),
                    e.stage(_guard_body(e, kind)),
                ),
            )
        )
        out.append(
            e.let(
                kind,
                cve_value(
                    e,
                    tm.macro_call(
                        e,
                        e.fld(e.v("lifetimes"), "call_of"),
                        e.rec(
                            p("dep", e.lower(e.v(g + "_dep"))),
                            p("params", e.tup(e.lower(e.v("cin")))),
                            p("ret", e.lower(e.v(g + "_type"))),
                        ),
                    ),
                ),
            )
        )
    return out


def module(e, variant=BOX):
    tg = TargetLlvm()
    label = variant + ".type"
    x = []
    tg.imports(e, x, heap=True)
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE_SYS)))
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("lifetimes", e.import_local("lifetimes", "lifetimes-sys.atz")))
    bind_value_aspects(e, x)
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    for name in ["i32", "u8", "void"]:
        x.append(e.let(name, e.fld(e.v("lib"), name)))
    for name, to in [("pv", "void"), ("pi32", "i32"), ("pu8", "u8")]:
        x.append(e.let(name, e.call(e.fld(e.v("lib"), "ptr"), e.v(to))))
    for name in ["ptr_cast", "ptr_to_int"]:
        x.append(e.let(name, e.fld(e.v("lib"), name)))
    _handle(e, x, "bt", variant, KINDS[variant])
    if variant == CELL:
        for g, desc, kinds, _, _ in GUARDS:
            _handle(e, x, g, desc, kinds)
    parts = [
        e.let("argv", a(e, "argument")),
        e.if_only(e.not_(cve_has(e, e.v("argv"))), ret_m(e, err_cve(e, loc(e), label + ": argument has no value"))),
        *const_type_arg(e, label, e.v("argv"), "elem"),
        # the element type's borrow, size and alignment checks: all errors together
        tm.gather_let(e, "__tc"),
        refuse_borrow_part(e, label, e.s("the element type"), e.v("elem"), tm.fail_collect(e, "__tc", e.seq())),
        tm.part_opt(
            e, "__tc", "elem_size", tm.int_t(e), lambda fail: size_of(e, label, e.v("elem"), "elem_size", fail)
        ),
        tm.part_opt(
            e,
            "__tc",
            "elem_align",
            tm.int_t(e),
            lambda fail: tm.layout_of(e, label, e.v("elem"), "elem_align", "align_i", "align", "alignment", fail),
        ),
        tm.fail_gathered(e, "__tc", fail_ret(e)),
        tm.part_value(e, "elem_size"),
        tm.part_value(e, "elem_align"),
        e.let("floor", floor_join(e, floor_none(e), e.v("elem"), cve_t(e))),
        e.let("name", e.cat(e.s(variant + "_"), ident_of(e, ty_desc(e, e.v("elem"))))),
    ]
    _host(e, tg, variant, label, parts)
    spec = [("type", "type"), ("ref", "type"), ("mut", "type"), ("new", "wrapper")]
    spec += [("clone", "wrapper"), ("count", "wrapper")] if variant == SHARED else []
    if variant == CELL:
        spec += [("read", "wrapper"), ("write", "wrapper")]
        spec += [(n, "type") for n in ["reader", "reader_ref", "writer", "writer_ref", "writer_mut"]]
    const_fn(
        e,
        x,
        "box_b",
        label,
        body(e, *parts),
        result=("rec", spec),
        arg="type",
    )
    x.append(e.finish(e.v("d")))
    x.append(e.ret(e.rec(p("type", e.fld(e.v("box_b"), "func")))))
    return x
