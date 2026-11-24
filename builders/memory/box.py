"""box-llvm.atz / shared-llvm.atz / cell-llvm.atz / shared-atomic-llvm.atz / mutex-uv.atz: one value of any type on
the heap, owned (`box`), counted (`shared`; `shared_atomic` with an atomic count, for owners on several threads) or
borrow-checked at run time (`cell`; `mutex` with the lock an OS mutex, for borrowers on several threads), from this
builder.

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

`shared_atomic.type(elem)` (shared-atomic-llvm.atz) is `shared.type` with the count changed by llvm's atomic
instructions (`llvm.atomic_fn`), so owners on several threads clone and drop it freely: `elem` must pass values.atz's
`send` and `sync` walks (an element of one thread's own refuses), and the owner then answers `send` and `sync` itself
(destructor-sys's `type_thread`); `get()` is the element's shared in-place use, as a shared owner's. `mutex.type(elem)`
(mutex-uv.atz, over libuv's `uv_mutex_t`) yields `{type, ref, mut, new, lock, guard, guard_ref, guard_mut}`: the block
holds the mutex before the element; `lock(c)`, a lifetime function over a shared borrow of the mutex, blocks until
the mutex is free and yields the owned `guard` holding it (a loan on the mutex): `guard.get()` is the element's
in-place use through the guard (mutable through a mutable borrow of the guard or the guard itself), and dropping the
guard unlocks. A mutex answers `send` and `sync` when its element passes the `send` walk (one thread at a time
reaches the element), so a `shared_atomic` of a mutex of a sendable element is what threads share. A guard live across a
coroutine suspension is refused at compile time (values.atz's `suspend_i`: it would block the thread's other tasks on
the lock). A box moves to another thread (is shared between threads) when its element does; the shared and cell
blocks, with their single-threaded counts, never do.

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
from ..eco_mb import p
from ..collections.vec import size_of
from .destructor import floor_join, floor_none, levels_dispatch, levels_impl, refuse_borrow_part
from ..target_mb import (
    Fail,
    TargetLlvm,
    a,
    accessor,
    and_b,
    bind_value_aspects,
    body,
    const_fn,
    const_type_arg,
    conv,
    cve_has,
    cve_t,
    cve_value,
    def_obj,
    drop_i,
    err_cve,
    errs_t,
    fail_err,
    fail_errs,
    fn_type_of,
    func_dep,
    handle_methods,
    handle_type,
    has_b,
    header_cell,
    hf_rec,
    ident_of,
    loc,
    mk,
    must_ok,
    ret_m,
    self_v,
    set_func,
    staged_in,
    t,
    ty,
    outer,
    ty_desc,
    unwrap_cve_m,
    unwrap_m,
    up,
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

FILES = {variant: f"{variant}-llvm.atz".replace("_", "-") for variant in VARIANTS}
FILES[MUTEX] = "mutex-uv.atz"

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
KINDS = {BOX: INHERIT, SHARED: SHARE, CELL: {}, ARC: SHARE, MUTEX: {}}
# a cell's guards: the handle object, the description, the kinds, the function making one, its release; a mutex's
# one guard
GUARDS = [("rg", "cell reader", SHARE, "read", "unread"), ("wg", "cell writer", INHERIT, "write", "unwrite")]
GUARDS_OF = {CELL: GUARDS, MUTEX: [("lg", "mutex guard", INHERIT, "lock", "unlock")]}
# What the handle type carries: the level floor, the element, the block and element pointer types, the element
# dependency.
FIELDS = ["floor", "elem", "pv", "pelem", "m_elem"]


def _dep(e, name, arg, dh=BODY_HOST):
    """A call of the dependency bound as the host local `name`, in a dependency body."""
    return e.call(up(e, e.v(name), dh), arg)


def _count(e, blk):
    """The count cell of the shared block `blk` (a `pv`)."""
    return header_cell(e, blk, 0, "pi32", BODY_MOD)


def _count_ptr(e, blk):
    """The address of the count of the block `blk`, a `pi32` (the atomic operations' operand)."""
    return conv(
        e, up(e, e.v("ptr_cast"), BODY_MOD), e.mb.as_(blk, up(e, e.v("pv"), BODY_MOD)), up(e, e.v("pi32"), BODY_MOD)
    )


def _atomic(e, name, *args):
    """A call of the module's atomic callable `name` (`shared_atomic`'s `at_add`, `at_sub`, `at_load`) in a body."""
    return e.call(up(e, e.v(name), BODY_MOD), args[0] if len(args) == 1 else e.tup(*args))


def _uv(e, name, *args):
    """A call of libuv's `name` (the mutex variant binds libuv as `uv`) in a body."""
    return e.call(up(e, e.fld(e.v("uv"), name), BODY_MOD), args[0] if len(args) == 1 else e.tup(*args))


def _header(variant, mutex_size):
    """The bytes before the element: none in a box, the count (i32) in a counted variant and a cell, the OS mutex
    (`mutex_size` bytes, the caller's platform fact) in a mutex."""
    if variant == BOX:
        return 0
    if variant == MUTEX:
        return mutex_size
    return COUNT_BYTES


def _elem_place(e, blk):
    """The element's place in the block `blk` (through the element dependency), as the defined element type (`pfin`:
    the declared element's pointer cast to it)."""
    cast = up(e, e.v("ptr_cast"), BODY_HOST)
    return tm.ptr_at(e, conv(e, cast, _dep(e, "m_elem", blk), up(e, e.v("pfin"), BODY_HOST)), e.n(0))


def _elem_body(e, variant):
    """elem(b) -> ptr(elem): the element's address, `off` bytes into the block (a count before it in a shared one)."""
    cast = up(e, e.v("ptr_cast"), BODY_HOST)
    pelem = up(e, e.v("pelem"), BODY_HOST)
    if variant == BOX:
        return e.seq(e.ret(conv(e, cast, e.v("b"), pelem)))
    at = e.mb.operator_add(conv(e, cast, e.v("b"), up(e, e.v("pu8"), BODY_MOD)), up(e, e.v("off"), BODY_HOST))
    return e.seq(e.ret(conv(e, cast, at, pelem)))


def _new_body(e, tg, variant):
    """new(x) -> pv: a block (the allocation traps when it fails), the count one (shared) or no borrows (cell) or the
    mutex initialized (a failure to initialize one is a bug: it traps), `x` put in it."""
    if variant == BOX:
        count_one = []
    elif variant == MUTEX:
        count_one = [
            e.if_only(
                e.not_(e.eq(_uv(e, "uv_mutex_init", e.v("b")), e.n(0))),
                e.call(up(e, e.fld(e.v("lib"), "trap"), BODY_MOD), e.tup()),
            )
        ]
    else:
        count_one = [e.mb.set(_count(e, e.v("b")), e.n({SHARED: 1, CELL: 0, ARC: 1}[variant]))]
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
    if variant == MUTEX:
        return e.stage(e.seq(_uv(e, "uv_mutex_destroy", e.v("b")), last))
    if variant == ARC:
        # the old count: the last owner (one) frees; the sequentially consistent exchange orders the element's
        # last use before another thread's free
        return e.stage(
            e.seq(
                e.let(
                    "n", _atomic(e, "at_sub", _count_ptr(e, e.v("b")), e.mb.as_(e.n(1), up(e, e.v("i32"), BODY_MOD)))
                ),
                e.if_only(e.eq(e.v("n"), e.n(1)), last),
            )
        )
    if variant != SHARED:
        return e.stage(last)
    return e.stage(
        e.seq(
            e.let("n", e.mb.operator_sub(_count(e, e.v("b")), e.n(1))),
            e.if_else(e.eq(e.v("n"), e.n(0)), last, e.mb.set(_count(e, e.v("b")), e.v("n"))),
        )
    )


def _clone_body(e, variant):
    """clone(r) -> pv: over a borrow of a shared value, one more count (atomically in `shared_atomic`) and the block
    (the owning constructor over this dependency adopts it as another owner)."""
    if variant == ARC:
        count = _atomic(e, "at_add", _count_ptr(e, e.v("b")), e.mb.as_(e.n(1), up(e, e.v("i32"), BODY_MOD)))
    else:
        count = e.mb.set(_count(e, e.v("b")), e.mb.operator_add(_count(e, e.v("b")), e.n(1)))
    return e.seq(
        e.let("b", tm.sys_raw(e, e.v("r"), up(e, e.fld(e.v("destructor"), "raw_key"), BODY_MOD))),
        count,
        e.ret(e.v("b")),
    )


def _count_body(e, variant):
    """count(r) -> i32: over a borrow of a shared value, its owners (rusqlite's `Rc::strong_count`; a moment's
    value in `shared_atomic`)."""
    blk = tm.sys_raw(e, e.v("r"), up(e, e.fld(e.v("destructor"), "raw_key"), BODY_MOD))
    if variant == ARC:
        return e.seq(e.ret(_atomic(e, "at_load", _count_ptr(e, blk))))
    return e.seq(e.ret(_count(e, blk)))


def _guard_body(e, kind):
    """read(c) / write(c): over a borrow of a cell, the borrow state checked (a writer present, or any guard for a
    writer, traps: the element is borrowed against the guard's kind) and taken, and the block as the guard (an owner
    holding a loan on `c`, so it cannot outlive the cell). lock(c): over a borrow of a mutex, the OS mutex taken
    (blocking until it is free), and the block as the guard."""
    state = _count(e, e.v("b"))
    if kind == "lock":
        take = [_uv(e, "uv_mutex_lock", e.v("b"))]
        g = "lg"
    else:
        if kind == "read":
            conflict = e.eq(state, e.n(WRITTEN))
            taken = e.mb.operator_add(state, e.n(1))
        else:
            conflict = e.not_(e.eq(state, e.n(0)))
            taken = e.n(WRITTEN)
        take = [
            e.if_only(conflict, e.call(up(e, e.fld(e.v("lib"), "trap"), BODY_MOD), e.tup())),
            e.mb.set(state, taken),
        ]
        g = "rg" if kind == "read" else "wg"
    return e.seq(
        e.let("b", tm.sys_raw(e, e.v("c"), up(e, e.fld(e.v("destructor"), "raw_key"), BODY_MOD))),
        *take,
        e.let("p", conv(e, up(e, e.v("ptr_cast"), BODY_HOST), e.v("b"), up(e, e.v("pv"), BODY_MOD))),
        e.ret(e.mb.as_(e.mb.as_(e.v("p"), up(e, e.v(g + "_raw"), BODY_HOST)), up(e, e.v(g + "_own"), BODY_HOST))),
    )


def _release_body(e, kind):
    """A guard's drop: one reader less, no writer, or the OS mutex unlocked."""
    if kind == "lock":
        return e.seq(_uv(e, "uv_mutex_unlock", e.v("b")))
    state = _count(e, e.v("b"))
    return e.seq(e.mb.set(state, e.mb.operator_sub(state, e.n(1)) if kind == "read" else e.n(0)))


def _handle(e, x, obj, desc, kinds, suspend_refused=None, threads=False):
    """The unowned handle type `obj` (a box, shared or cell block's, a cell guard's, a static's): a pointer to the
    block carrying the element type and the element dependency; `get` when `kinds` has it. `suspend_refused` (a
    text): the handle refuses to stay live across a coroutine suspension (values.atz's `suspend_i`), with that reason.
    `threads`: the handle answers values.atz's thread aspects yes (a static's: its element was checked `sync`, the
    handle itself is an address)."""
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
        extra_dispatch=[levels_dispatch(e)]
        + ([(e.lower(e.fld(e.v("values"), "suspend_id")), outer(e))] if suspend_refused else [])
        + ([(tid, outer(e)) for tid in tm.thread_ids(e)] if threads else []),
    )
    levels_impl(e, x, obj)
    if threads:
        tm.thread_aspects(e, x, obj)
    if suspend_refused:
        x.append(
            e.impl_interface(
                e.v(obj),
                e.fld(e.v("values"), "suspend_i"),
                p("suspend", tm.thread_no(e, outer(e), e.s(suspend_refused))),
            )
        )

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


def _failing(e):
    """The `Fail` of a failing host function's body: its messages and errors leave it as its error result."""
    return Fail(lambda msg: fail_err(e, loc(e), msg), lambda errs: fail_errs(e, errs), True)


def _lowered(e):
    """Host statements: the module's llvm bindings a dependency body uses, as host locals."""
    return [e.let(name, e.lower(e.v(name))) for name in ["pv", "pi32", "void", "i32", "ptr_cast", "ptr_to_int"]]


def _fn_t(e, params, ret):
    return fn_type_of(e, e.lower(e.v("lib")), params, ret)


def _declared(e, name, suffix, params, fn_type):
    """Host expression: the dependency `<name>_<suffix>` declared (its body given by `h_define`)."""
    return e.call(
        e.lower(e.fld(e.v("lib"), "h_func_declare")),
        e.rec(
            p("name", e.cat(e.v(name), e.s("_" + suffix))),
            p("params", e.list_new(e.mb.types_string(), *[e.s(pn) for pn in params])),
            p("ty", fn_type),
        ),
    )


def _decl_parts(e, variant):
    """The `bdecl` object's parts (name, type): what `type(elem)` yields but `new`, and what `h_define` reads (the
    owned type's adopting type `own`, the declared element `elem` and its pointer `pelem`, the floor it was declared
    with, the dependency name prefix and the two declared dependencies)."""
    vt = e.mb.eval_value()
    parts = [(f, ty(e)) for f in ["type", "ref", "mut", "own", "elem", "pelem"]]
    parts += [("floor", e.fld(e.v("destructor"), "floor_t")), ("name", e.mb.types_string())]
    parts += [("m_elem", vt), ("free_dep", vt)]
    if variant in COUNTED:
        parts += [("clone", vt), ("count", vt)]
    if variant in GUARDED:
        parts += [(kind, vt) for _, _, _, kind, _ in GUARDS_OF[variant]]
        parts += [(n, ty(e)) for n, _, _ in _guard_types(variant)]
    return parts


def _declare(e, variant, label):
    """The body of `declare_h({xx, loc, elem, floor})`: what needs only the element type and the level floor (the
    handle and owned types, the dependencies declared, shared's `clone`/`count` and the cell's guards, whose bodies do
    not depend on the layout), as a `bdecl`."""
    fail = _failing(e)
    out = [e.let("elem", a(e, "elem")), e.let("floor", a(e, "floor")), *_lowered(e)]
    out.append(e.let("name", e.cat(e.s(variant + "_"), ident_of(e, ty_desc(e, e.v("elem"))))))
    out.append(e.let("pelem", e.call(e.lower(e.fld(e.v("lib"), "h_ptr")), e.v("elem"))))
    release = "release" if variant in COUNTED else "free"
    out.append(e.let("m_elem", _declared(e, "name", "elem", ("b",), _fn_t(e, [e.v("pv")], e.v("pelem")))))
    out.append(e.let("free_dep", _declared(e, "name", release, ("b",), _fn_t(e, [e.v("pv")], e.v("void")))))
    out.append(e.let("raw", _raw_of(e, "bt")))
    destroy = p("destroy", e.stage(e.call(e.lower(e.v("free_dep")), e.v("self"))))
    thread_check = lambda name: e.call(
        e.lower(e.v(name + "_check")), e.rec(p("xx", xx(e)), p("loc", loc(e)), p("type", e.v("elem")))
    )
    if variant == ARC:
        # owners on several threads reach the element at once: it must move to and be shared between threads
        out += [thread_check("send"), thread_check("sync")]
        out.append(e.let("elem_send", e.mb.as_(e.b(True), e.mb.types_bool())))
    if variant == MUTEX:
        # one thread at a time reaches the element: the mutex goes anywhere its element may move (the walk's result
        # read as it is: called through the module, not the failing-call binding)
        out.append(
            e.let(
                "elem_send",
                e.match_er(
                    e.call(
                        e.lower(e.fld(e.v("values"), "send_check")),
                        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("type", e.v("elem"))),
                    ),
                    "__s",
                    e.mb.as_(e.b(True), e.mb.types_bool()),
                    e.mb.as_(e.b(False), e.mb.types_bool()),
                ),
            )
        )
    if variant in (ARC, MUTEX):
        owned = e.call(
            e.lower(e.fld(e.v("destructor"), "h_type_thread")),
            e.rec(p("under", e.v("raw")), destroy, p("send", e.v("elem_send")), p("sync", e.v("elem_send"))),
        )
    elif variant == BOX:
        # a box moves (is shared) when its element does
        owned = e.call(
            e.lower(e.fld(e.v("destructor"), "h_type_elems")),
            e.rec(p("under", e.v("raw")), destroy, p("elems", e.list_new(ty(e), e.v("elem")))),
        )
    else:
        # a non-atomic count: of one thread
        owned = e.call(e.lower(e.fld(e.v("destructor"), "h_type")), e.rec(p("under", e.v("raw")), destroy))
    out.append(e.let("owned_r", owned))
    parts = [(f, e.fld(e.v("owned_r"), f)) for f in ["type", "ref", "mut", "own"]]
    parts += [(f, e.v(f)) for f in ["elem", "pelem", "floor", "name", "m_elem", "free_dep"]]
    if variant in COUNTED:
        # over the owned type's borrow: made after it, a constant the module's own dependencies may lower
        out.append(
            e.let(
                "clone_dep",
                func_dep(
                    e,
                    e.lower(e.fld(e.v("lib"), "h_func_dep")),
                    e.cat(e.v("name"), e.s("_clone")),
                    ("r",),
                    _fn_t(e, [e.fld(e.v("owned_r"), "ref")], e.v("pv")),
                    e.stage(_clone_body(e, variant)),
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
        out.append(
            e.let(
                "count",
                func_dep(
                    e,
                    e.lower(e.fld(e.v("lib"), "h_func_dep")),
                    e.cat(e.v("name"), e.s("_count")),
                    ("r",),
                    _fn_t(e, [e.fld(e.v("owned_r"), "ref")], e.v("i32")),
                    e.stage(_count_body(e, variant)),
                ),
            )
        )
        parts += [(f, e.v(f)) for f in ["clone", "count"]]
    if variant in GUARDED:
        out += _guards(e, label, fail, variant)
        parts += [(kind, e.v(kind)) for _, _, _, kind, _ in GUARDS_OF[variant]]
        parts += [(n, e.fld(e.v(g + "_r"), part)) for n, g, part in _guard_types(variant)]
    out.append(e.ret(mk(e, "bdecl", *[p(f, v) for f, v in parts])))
    return body(e, *out)


def _define(e, tg, variant, label, header):
    """The body of `h_define({xx, loc, decl, elem})`: the element checks (no borrow part, a size and an alignment, no
    level floor when declared without one), the layout, the declared dependencies' bodies and `new`'s dependency;
    yields `new`, the owning constructor."""
    fail = _failing(e)
    d = e.v("decl")
    out = [e.let("decl", a(e, "decl")), e.let("elem", a(e, "elem")), *_lowered(e)]
    # the element type's borrow, size, alignment and floor checks: all errors together
    out += [
        tm.gather_let(e, "__tc"),
        refuse_borrow_part(e, label, e.s("the element type"), e.v("elem"), tm.fail_collect(e, "__tc", e.seq())),
        tm.part_opt(e, "__tc", "elem_size", tm.int_t(e), lambda pf: size_of(e, label, e.v("elem"), "elem_size", pf)),
        tm.part_opt(
            e,
            "__tc",
            "elem_align",
            tm.int_t(e),
            lambda pf: tm.layout_of(e, label, e.v("elem"), "elem_align", "align_i", "align", "alignment", pf),
        ),
        e.if_only(
            and_b(
                e,
                e.not_(e.fld(e.call_m0(d, "floor"), "is_some")),
                e.fld(floor_join(e, floor_none(e), e.v("elem"), None), "is_some"),
            ),
            tm.fail_collect(e, "__tc", e.seq())(
                e.s(label + ": the element type holds lifetime levels, but the box was declared without (h_declare)")
            ),
        ),
        tm.fail_gathered(e, "__tc", fail),
        tm.part_value(e, "elem_size"),
        tm.part_value(e, "elem_align"),
    ]
    out += [e.let(f, e.call_m0(d, f)) for f in ["name", "pelem", "m_elem", "free_dep"]]
    out.append(e.let("pfin", e.call(e.lower(e.fld(e.v("lib"), "h_ptr")), e.v("elem"))))
    out.append(e.let("elem_drops", has_b(e, xx(e), e.v("elem"), drop_i(e))))
    # the element at its alignment after the header (a count, a mutex); a block of at least one byte
    out.append(e.let("off", tm.round_up(e, e.int_of(header), e.v("elem_align"))))
    out.append(e.let("bsum", e.mb.operator_add(e.v("off"), e.v("elem_size"))))
    out.append(e.let("bsize", e.if_else(e.eq(e.v("bsum"), e.int_of(0)), e.int_of(1), e.v("bsum"))))

    # `h_func_impl` throws its misuse (a body given twice) to module-level code: caught, it leaves as the error result
    def impl(dep, body_):
        return e.call(e.lower(e.fld(e.v("lib"), "h_func_impl")), e.rec(p("dep", e.v(dep)), p("body", body_)))

    out.append(
        e.mb.try_catch_finally(
            e.seq(
                e.let("__di", impl("m_elem", e.stage(_elem_body(e, variant)))),
                e.let("__dj", impl("free_dep", _free_body(e, tg, variant))),
            ),
            ("__fe", errs_t(e), fail_errs(e, e.v("__fe"))),
            None,
        )
    )
    out.append(
        e.let(
            "new_dep",
            func_dep(
                e,
                e.lower(e.fld(e.v("lib"), "h_func_dep")),
                e.cat(e.v("name"), e.s("_new")),
                ("x",),
                _fn_t(e, [e.v("elem")], e.v("pv")),
                e.stage(_new_body(e, tg, variant)),
            ),
        )
    )
    out.append(
        e.ret(
            e.call(
                e.lower(e.fld(e.v("destructor"), "owning_of")),
                e.rec(p("own", e.call_m0(d, "own")), p("new", e.v("new_dep"))),
            )
        )
    )
    return body(e, *out)


def _guard_types(variant):
    """The guard types of a guarded variant: (result name, guard, owned-type part): a cell's `reader`/`writer`
    (a reader has no `mut`: it shares), a mutex's `guard`."""
    roles = [("rg", "reader"), ("wg", "writer")] if variant == CELL else [("lg", "guard")]
    return [
        (role + suffix, g, part)
        for g, role in roles
        for suffix, part in [("", "type"), ("_ref", "ref"), ("_mut", "mut")]
        if not (g == "rg" and part == "mut")
    ]


def _raw_of(e, obj):
    """Host expression: the handle type `obj` over the host locals of its fields."""
    return e.mb.as_(e.call(e.lower(e.fld(e.v(obj), "new")), e.rec(*[p(f, e.v(f)) for f in FIELDS])), e.mb.eval_type())


def _guards(e, label, fail, variant):
    """Host statements (in `declare_h`, leaving by `fail`) after the cell's or mutex's owned type (`owned_r`): per
    guard, its handle and owned types (`<g>_raw`, `<g>_type`, `<g>_own`; dropping one releases its borrow or unlocks),
    and `read`/`write` (`lock`), the lifetime functions (lifetimes.call_of) over a shared borrow of the cell (mutex)
    yielding one."""
    out = [
        e.let(
            "cin_cv",
            must_ok(
                e,
                tm.macro_result(
                    e,
                    e.fld(e.v("lifetimes"), "input"),
                    e.rec(p("level", e.n(0)), p("type", e.lower(e.fld(e.v("owned_r"), "ref")))),
                ),
            ),
        ),
        *const_type_arg(e, label, e.v("cin_cv"), "cin", fail),
    ]
    for g, _, _, kind, release in GUARDS_OF[variant]:
        out.append(e.let(g + "_raw", _raw_of(e, g)))
        out.append(
            e.let(
                g + "_rel",
                func_dep(
                    e,
                    e.lower(e.fld(e.v("lib"), "h_func_dep")),
                    e.cat(e.v("name"), e.s("_" + release)),
                    ("b",),
                    _fn_t(e, [e.v("pv")], e.v("void")),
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
                        p("elems", e.list_new(ty(e))),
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
                    _fn_t(e, [e.v("cin")], e.v(g + "_type")),
                    e.stage(_guard_body(e, kind)),
                ),
            )
        )
        out.append(
            e.let(
                kind,
                cve_value(
                    e,
                    must_ok(
                        e,
                        tm.macro_result(
                            e,
                            e.fld(e.v("lifetimes"), "call_of"),
                            e.rec(
                                p("dep", e.lower(e.v(g + "_dep"))),
                                p("params", e.tup(e.lower(e.v("cin")))),
                                p("ret", e.lower(e.v(g + "_type"))),
                            ),
                        ),
                    ),
                ),
            )
        )
    return out


def module(e, variant=BOX, mutex_size=0):
    """The module of the box `variant`; `mutex_size` the bytes of the OS mutex a mutex block starts with (the uv
    project's fact, given by uv/mutex.py)."""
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
    # the thread walks (values.atz), failing host functions this module's failing bodies call
    for name in ["send", "sync"]:
        x.append(e.let(name + "_check", e.fld(e.v("values"), name + "_check")))
        tm.fails_imported(e, name + "_check", e.tup())
    if variant == ARC:
        # the count's atomic operations (`llvm.atomic_fn`): add and sub yield the old count
        for name, kind, op, params, ordering in [
            ("at_add", "rmw", "add", ["pi32", "i32"], "seq_cst"),
            ("at_sub", "rmw", "sub", ["pi32", "i32"], "seq_cst"),
            ("at_load", "load", "", ["pi32"], "acquire"),
        ]:
            x.append(
                e.let(
                    name,
                    e.call(
                        e.fld(e.v("lib"), "atomic_fn"),
                        e.rec(
                            p("kind", e.s(kind)),
                            p("op", e.s(op)),
                            p("ordering", e.s(ordering)),
                            p("failure", e.s("")),
                            p("ty", fn_type_of(e, e.v("lib"), [e.v(n) for n in params], e.v("i32"))),
                        ),
                    ),
                )
            )
    if variant == MUTEX:
        x.append(e.let("uv", e.import_local("uv", "libuv-1.52.atz")))
    _handle(e, x, "bt", variant, KINDS[variant])
    if variant in GUARDED:
        for g, desc, kinds, _, _ in GUARDS_OF[variant]:
            _handle(
                e,
                x,
                g,
                desc,
                kinds,
                suspend_refused=(
                    "a mutex guard held across a suspension would block the loop's other tasks on the lock: drop it"
                    " before awaiting"
                    if variant == MUTEX
                    else None
                ),
            )
    def_obj(e, x, "bdecl", label + " declaration", e.rec(*[p(f, ft) for f, ft in _decl_parts(e, variant)]))
    for f, ft in _decl_parts(e, variant):
        accessor(e, x, "bdecl", f, ft)
    xl = [p("xx", tm.xx_t(e)), p("loc", tm.loc_t(e))]
    floor_t = e.fld(e.v("destructor"), "floor_t")
    set_func(
        e,
        x,
        variant,
        "declare_h",
        e.rec(*xl, p("elem", ty(e)), p("floor", floor_t)),
        t(e, "bdecl"),
        _declare(e, variant, label),
        fails=True,
    )
    set_func(
        e,
        x,
        variant,
        "h_declare",
        e.rec(*xl, p("elem", ty(e))),
        t(e, "bdecl"),
        e.seq(
            e.ret(
                hf_rec(
                    e, "declare_h", p("xx", xx(e)), p("loc", loc(e)), p("elem", a(e, "elem")), p("floor", floor_none(e))
                )
            )
        ),
        fails=True,
    )
    set_func(
        e,
        x,
        variant,
        "h_define",
        e.rec(*xl, p("decl", t(e, "bdecl")), p("elem", ty(e))),
        e.mb.eval_value(),
        _define(e, tg, variant, label, _header(variant, mutex_size)),
        fails=True,
    )
    results = [(f, e.call_m0(e.v("__bd"), f)) for f in ["type", "ref", "mut"]] + [("new", e.v("__bn"))]
    if variant in COUNTED:
        results += [(f, e.call_m0(e.v("__bd"), f)) for f in ["clone", "count"]]
    if variant in GUARDED:
        results += [(kind, e.call_m0(e.v("__bd"), kind)) for _, _, _, kind, _ in GUARDS_OF[variant]]
        results += [(n, e.call_m0(e.v("__bd"), n)) for n, _, _ in _guard_types(variant)]
    parts = [
        e.let("argv", a(e, "argument")),
        e.if_only(e.not_(cve_has(e, e.v("argv"))), ret_m(e, err_cve(e, loc(e), label + ": argument has no value"))),
        *const_type_arg(e, label, e.v("argv"), "elem"),
        e.let("floor", floor_join(e, floor_none(e), e.v("elem"), cve_t(e))),
        e.let(
            "__bd",
            unwrap_m(
                e,
                hf_rec(
                    e, "declare_h", p("xx", xx(e)), p("loc", loc(e)), p("elem", e.v("elem")), p("floor", e.v("floor"))
                ),
                cve_t(e),
            ),
        ),
        e.let(
            "__bn",
            unwrap_m(
                e,
                hf_rec(e, "h_define", p("xx", xx(e)), p("loc", loc(e)), p("decl", e.v("__bd")), p("elem", e.v("elem"))),
                cve_t(e),
            ),
        ),
        tm.const_result(e, *results),
    ]
    spec = [("type", "type"), ("ref", "type"), ("mut", "type"), ("new", "wrapper")]
    spec += [("clone", "wrapper"), ("count", "wrapper")] if variant in COUNTED else []
    if variant in GUARDED:
        spec += [(kind, "wrapper") for _, _, _, kind, _ in GUARDS_OF[variant]]
        spec += [(n, "type") for n, _, _ in _guard_types(variant)]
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
    x.append(
        e.ret(
            e.rec(
                p("type", e.fld(e.v("box_b"), "func")),
                p("h_declare", e.v("h_declare")),
                p("h_define", e.v("h_define")),
                p("bdecl", e.rec(p("type", t(e, "bdecl")))),
            )
        )
    )
    return x
