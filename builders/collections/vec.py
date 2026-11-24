"""vec-llvm.atz: growable arrays on a heap.

`vec.type(elem)` yields `{type, ref, mut, new}` for a constant element type `elem` (which must have values.atz's
`size` aspect):
- a vec is a pointer to a header of three pointer-sized cells: the data pointer, the length and the capacity (both
  `usize`, the triple's: llvm-arch.atz);
- `new()` yields an empty owned vec (destructor.atz) whose drop frees the data and the header: the only way a vec
  is made (the adopting type and the unowned handle type are not exported, so no pointer becomes a vec);
- on a vec value: `len`, `cap` are read-only places (readonly.atz: assigning one is a compile error, so the header
  cannot be desynchronized from the heap), and so is the raw storage (ptr(elem), whose places are plain places of
  the element type), reached by the sys-only key `data_key` the implementation module vec-llvm-sys.atz exports
  (`v.[data_key]`: the sys layers alone, registry.py `SYS_IMPORTERS`; a plain `.data` is no field); `at(i)` is the element's
  in-place use (bounds-checked through slice.atz's `slice_idx`: an index out of range traps); `push(x)`, `clear()` are
  methods; `pop()` is `some` of the last element taken off the vec, or `none` when the vec is empty (option.atz);
  `slice()` is the slice (slice.atz) of the current elements; `insert(i, x)` puts `x` at `i` (0 to the length; the
  elements from `i` shift up) and `remove(i)` takes element `i` out (the elements after it shift down) and yields it;
  `extend(s)` pushes the elements of the slice `s` in order (elements without a destructor only: a slice's elements are
not taken). - the elements are stored as themselves and handled through their type's element aspect (values.atz's
  `elem_i`: a type without it is a plain place): `at(i)` and the slice's elements are the element's in-place use (an
  owned type's is a mutable borrow: usable as the under type, assignable with an owned value, which destroys the old
  one, never bindable), `push`/`insert` put the value (moving it: an owned temporary or binding), `pop`/`remove` take
  the element out (`pop` as an option owning it), shifting moves elements by take and put, and `clear()` and the
  owned vec's drop drop every element that drops (each taken out, then dropped).
`zeroed(n)` grows the vec to `n` elements, the new ones all bits zero (elements without a destructor).
`copy_within((dst, src, n))` copies the `n` elements from `src` over those from `dst` (the ranges may overlap) and
`copy_from((at, s))` the slice `s`'s elements over those from `at`: both length-checked (a range past the length
traps, as `at` does) and for elements without a destructor only (they duplicate elements).
The methods and the helpers (`vec_<elem>_at`, `_push`, `_pop`, `_clear`, `_slice`, `_grow`, `_free`, `_new`) are
dependencies (`func_dep`): a module gets each when its code first uses it, once. A method call is a call of its
dependency. Memory comes from libc; an allocation that fails traps, as does growing
past the capacity whose byte size fits `usize`. A byte vec plus the target's string conversion
stands in for a growable string.
"""

from .. import target_mb as tm

from ..memory import destructor, readonly
from ..core import errs, values
from ..eco_mb import p
from ..memory.destructor import (
    refuse_borrow_part,
    floor_none,
    floor_join,
    levels_dispatch,
    levels_impl,
)
from ..target_mb import (
    bind_value_aspects,
    fresh_unique,
    drop_i,
    TargetLlvm,
    layout_of,
    owner_result,
    a,
    body,
    bool_t,
    const_fn,
    const_type_arg,
    conv,
    cve_has,
    cve_t,
    err_cve,
    fail_ret,
    fn_type_of,
    func_dep,
    header_cell,
    graft,
    handle_methods,
    handle_type,
    has_b,
    ident_of,
    in_,
    loc,
    ret_m,
    self_v,
    tuple_elements,
    ty,
    ty_desc,
    staged_in,
    unwrap_cve_m,
    up,
    xx,
)

FILE = "vec-llvm.atz"
# The implementation, whose record adds the sys-only `data_key` to the public one (`type` alone): imported only by the
# sys layers (registry.py `SYS_IMPORTERS`).
FILE_SYS = "vec-llvm-sys.atz"

# The header's cells (each as wide as a pointer: the data pointer, then `usize` cells).
HEADER_CELLS = 3
LEN_CELL = 1
CAP_CELL = 2
MIN_CAP = 4

METHODS = [
    "at",
    "push",
    "pop",
    "clear",
    "slice",
    "insert",
    "remove",
    "extend",
    "zeroed",
    "copy_within",
    "copy_from",
]
# How each method borrows the vec (values.atz's `mkind_i`): accessors inherit the reference's kind and yield borrows.
KINDS = {
    "at": ("inherit", "borrow"),
    "push": ("mut", "value"),
    "pop": ("mut", "value"),
    "clear": ("mut", "value"),
    "slice": ("shared", "value"),
    "insert": ("mut", "value"),
    "remove": ("mut", "value"),
    "extend": ("mut", "value"),
    "zeroed": ("mut", "value"),
    "copy_within": ("mut", "value"),
    "copy_from": ("mut", "value"),
}
# the methods whose argument is a tuple: the host local its elements bind to, and their count
TUPLE_ARGS = {"insert": ("__ins", 2), "copy_within": ("__cw", 3), "copy_from": ("__cf", 2)}
# Stage depths. The dependencies are made in the const function's host body (so they are constants wherever they are
# lowered); their bodies are staged there, so a body sees the host locals one lower up and module-level values two
# up. The setup staged in the caller's context also sits one below the host body.
BODY_MOD = 2
BODY_HOST = 1


def size_of(e, label, type_expr, bind, fail=None):
    """Binds `bind` to the byte size of `type_expr` from values.atz's size aspect, else leaves by `fail(message)`
    (the error result by default)."""
    return layout_of(e, label, type_expr, bind, "size_i", "size", "size", fail)


class _Target(TargetLlvm):
    """vec's target: the sibling libraries, the null reference as a host local, element addresses computed at a
    staging depth."""

    def imports(self, e, out):
        super().imports(e, out, heap=True, libs=("slice", "option"))

    def host_lets(self, e, out):
        """In the const function's host body: the null pointer reference (its type must be a constant there)."""
        out.append(
            e.let(
                "null_v",
                e.call(
                    e.lower(e.fld(e.v("lib"), "ref_fn")),
                    e.rec(p("ref", e.s("null")), p("ty", e.lower(e.v("pv")))),
                ),
            )
        )

    def null(self, e, depth):
        """The null pointer (in target code): the reference is the host local, one up from a body."""
        return up(e, e.v("null_v"), BODY_HOST)

    def elem_ptr_at(self, e, base, idx):
        """The address of element `idx` of the array at `base` (a `ptr(elem)`): `idx` elements on."""
        return e.mb.operator_add(base, idx)


def _cell(e, h, index, depth):
    """Header cell `index` (usize) of the vec whose header is `h`."""
    return header_cell(e, h, index, "pusize", depth)


def _data_cell(e, h, depth):
    return header_cell(e, h, 0, "ppv", depth)


def _grow_body(e, tg):
    """grow(v, min_cap): reallocate the data to hold at least min_cap elements (doubling)."""
    d = BODY_MOD
    size = up(e, e.v("elem_size"), BODY_HOST)
    return e.seq(
        e.let("old_cap", _cell(e, e.v("v"), CAP_CELL, d)),
        e.let("doubled", e.mb.operator_mul(e.v("old_cap"), e.n(2))),
        e.let(
            "cap1",
            e.if_else(
                e.mb.operator_gt(e.v("doubled"), e.v("min_cap")),
                e.v("doubled"),
                e.v("min_cap"),
            ),
        ),
        e.let(
            "cap",
            e.if_else(e.mb.operator_gt(e.v("cap1"), e.n(MIN_CAP)), e.v("cap1"), e.n(MIN_CAP)),
        ),
        # The byte size must fit `usize`: a capacity past the largest size over the element size traps.
        e.if_only(
            e.mb.operator_gt(e.v("cap"), e.mb.operator_div(tg.size_max(e, d), tg.size(e, size, d))),
            tg.trap(e, d),
        ),
        e.let("fresh", tg.malloc(e, e.mb.operator_mul(e.v("cap"), size), d)),
        e.let("old", _data_cell(e, e.v("v"), d)),
        e.if_only(
            e.not_(e.eq(e.v("old"), tg.null(e, d))),
            e.seq(
                tg.mem_copy(
                    e,
                    e.v("fresh"),
                    e.v("old"),
                    e.mb.operator_mul(_cell(e, e.v("v"), LEN_CELL, d), size),
                    d,
                ),
                tg.free(e, e.v("old"), d),
            ),
        ),
        e.mb.set(_data_cell(e, e.v("v"), d), e.v("fresh")),
        e.mb.set(_cell(e, e.v("v"), CAP_CELL, d), e.v("cap")),
    )


def _zeroed_body(e, tg):
    """zeroed(v, n): the vec holds `n` elements, those past its length all bits zero (the element type's zero value,
    filled in one memory operation); `n` below the length traps (elements leave through `pop` and `clear`).
    """
    d = BODY_MOD
    dh = BODY_HOST
    size = up(e, e.v("elem_size"), dh)
    len_ = _cell(e, e.v("v"), LEN_CELL, d)
    return e.seq(
        e.if_only(e.mb.operator_lt(e.v("n"), len_), tg.trap(e, d)),
        e.if_only(
            e.mb.operator_gt(e.v("n"), _cell(e, e.v("v"), CAP_CELL, d)),
            _dep_fn(e, "grow", e.v("v"), e.v("n")),
        ),
        tg.mem_fill(
            e,
            conv(
                e,
                up(e, e.v("ptr_cast"), dh),
                tg.elem_ptr_at(e, _data(e, e.v("v")), len_),
                up(e, e.v("pv"), d),
            ),
            e.mb.operator_mul(e.mb.operator_sub(e.v("n"), len_), size),
            d,
        ),
        e.mb.set(len_, e.v("n")),
    )


def _free_body(e, tg):
    """free(v): drops the elements (through `clear`), frees the data and the header."""
    d = BODY_MOD
    return e.seq(
        _dep_fn(e, "m_clear", e.v("v")),
        e.let("old", _data_cell(e, e.v("v"), d)),
        e.if_only(e.not_(e.eq(e.v("old"), tg.null(e, d))), tg.free(e, e.v("old"), d)),
        tg.free(e, e.v("v"), d),
    )


def _new_body(e, tg):
    d = BODY_MOD
    return e.seq(
        e.let("h", tg.malloc(e, up(e, e.v("header_size"), d), d)),
        e.mb.set(_data_cell(e, e.v("h"), d), tg.null(e, d)),
        e.mb.set(_cell(e, e.v("h"), LEN_CELL, d), e.n(0)),
        e.mb.set(_cell(e, e.v("h"), CAP_CELL, d), e.n(0)),
        e.ret(e.v("h")),
    )


def _data(e, v, dm=BODY_MOD, dh=BODY_HOST):
    """The data pointer of the vec `v`, as `ptr(elem)` (in a dependency body staged `dm` below the module and `dh`
    below its host locals)."""
    return conv(e, up(e, e.v("ptr_cast"), dh), _data_cell(e, v, dm), up(e, e.v("pelem"), dh))


def _dep_fn(e, name, *args, dh=BODY_HOST):
    """A call of the dependency `name` (a host local, a callable type) in a dependency body."""
    return e.call(up(e, e.v(name), dh), args[0] if len(args) == 1 else e.tup(*args))


def _at_body(e, tg, dm, dh):
    """at(v, i) -> ptr(elem): the address of element `i` (the `at` method uses its place through the element
    aspect); slice_idx traps when it is out of range."""
    return e.seq(
        e.ret(
            conv(
                e,
                up(e, e.v("ptr_cast"), dh),
                tg.elem_ptr_at(
                    e,
                    _data(e, e.v("v"), dm, dh),
                    _dep_fn(
                        e,
                        "slice_idx",
                        e.v("i"),
                        _cell(e, e.v("v"), LEN_CELL, dm),
                        dh=dh,
                    ),
                ),
                up(e, e.v("pelem"), dh),
            )
        )
    )


def _elem_op(e, op, arg, d):
    """In a dependency body staged `d` below the module: values.atz's element operation `op` (`elem_put`,
    `elem_take`) on `arg`."""
    return e.call(up(e, e.fld(e.v("values"), op), d), arg)


def _put(e, place, x, d=BODY_MOD):
    return _elem_op(e, "elem_put", e.tup(place, x), d)


def _take(e, place, d=BODY_MOD):
    return _elem_op(e, "elem_take", place, d)


def _push_body(e, tg):
    """push(v, x): grow when full, put `x` at the length (moving it into the vec), count it."""
    d = BODY_MOD
    return e.seq(
        e.if_only(
            e.eq(_cell(e, e.v("v"), LEN_CELL, d), _cell(e, e.v("v"), CAP_CELL, d)),
            _dep_fn(
                e,
                "grow",
                e.v("v"),
                e.mb.operator_add(_cell(e, e.v("v"), LEN_CELL, d), e.n(1)),
            ),
        ),
        _put(e, tm.ptr_at(e, _data(e, e.v("v")), _cell(e, e.v("v"), LEN_CELL, d)), e.v("x")),
        e.mb.set(
            _cell(e, e.v("v"), LEN_CELL, d),
            e.mb.operator_add(_cell(e, e.v("v"), LEN_CELL, d), e.n(1)),
        ),
    )


def _pop_body(e, tg, dm, dh):
    """pop(v) -> option: `some` of the last element (taken off the vec: the option owns it), or `none` of an empty
    vec. A block yields a value only through a return."""
    last = e.mb.labeled(
        "pop",
        e.seq(
            e.mb.set(
                _cell(e, e.v("v"), LEN_CELL, dm),
                e.mb.operator_sub(_cell(e, e.v("v"), LEN_CELL, dm), e.n(1)),
            ),
            e.mb.return_to(
                "pop",
                tm.ptr_at(e, _data(e, e.v("v"), dm, dh), _cell(e, e.v("v"), LEN_CELL, dm)),
            ),
        ),
    )
    return e.seq(
        e.ret(
            e.if_else(
                e.eq(_cell(e, e.v("v"), LEN_CELL, dm), e.n(0)),
                _dep_fn(e, "opt_none", e.tup(), dh=dh),
                _dep_fn(e, "opt_some", _take(e, last, dm), dh=dh),
            )
        )
    )


def _shift(e, tg, d, label, start, stop, step):
    """A loop over `__j` from `start` while `stop(__j)` is false, running `step(__j)`."""
    return e.seq(
        e.let("__j", start),
        e.mb.labeled(
            label,
            e.foreach(
                tg.loop(e, d),
                "_",
                e.seq(
                    e.if_only(stop(e.v("__j")), e.mb.return_label(label)),
                    step(e.v("__j")),
                ),
            ),
        ),
    )


def _insert_body(e, tg):
    """insert(v, i, x): `i` past the length traps; grow when full, move the elements from `i` up, put `x` at `i`."""
    d = BODY_MOD
    len_ = _cell(e, e.v("v"), LEN_CELL, d)

    def at(j):
        return tm.ptr_at(e, _data(e, e.v("v")), j)

    return e.seq(
        e.if_only(e.mb.operator_gt(e.v("i"), len_), tg.trap(e, d)),
        e.if_only(
            e.eq(len_, _cell(e, e.v("v"), CAP_CELL, d)),
            _dep_fn(e, "grow", e.v("v"), e.mb.operator_add(len_, e.n(1))),
        ),
        _shift(
            e,
            tg,
            d,
            "up",
            len_,
            lambda j: e.not_(e.mb.operator_gt(j, e.v("i"))),
            lambda j: e.seq(
                _put(e, at(j), _take(e, at(e.mb.operator_sub(j, e.n(1))))),
                e.mb.set(j, e.mb.operator_sub(j, e.n(1))),
            ),
        ),
        _put(e, at(e.v("i")), e.v("x")),
        e.mb.set(len_, e.mb.operator_add(len_, e.n(1))),
    )


def _remove_body(e, tg):
    """remove(v, i) -> elem: `i` out of range traps; the element taken out, the elements after it moved down. The
    taken element is put back into the last slot (the one the move down vacated) and returned taken from there: a
    taken value, not a binding of one (a function returns an owned binding only through `move()`)."""
    d = BODY_MOD
    len_ = _cell(e, e.v("v"), LEN_CELL, d)

    def at(j):
        return tm.ptr_at(e, _data(e, e.v("v")), j)

    return e.seq(
        e.if_only(e.not_(e.mb.operator_lt(e.v("i"), len_)), tg.trap(e, d)),
        e.let("__t", _take(e, at(e.v("i")))),
        _shift(
            e,
            tg,
            d,
            "down",
            e.v("i"),
            lambda j: e.not_(e.mb.operator_lt(j, e.mb.operator_sub(len_, e.n(1)))),
            lambda j: e.seq(
                _put(e, at(j), _take(e, at(e.mb.operator_add(j, e.n(1))))),
                e.mb.set(j, e.mb.operator_add(j, e.n(1))),
            ),
        ),
        e.mb.set(len_, e.mb.operator_sub(len_, e.n(1))),
        _put(e, at(len_), e.v("__t")),
        e.ret(_take(e, at(len_))),
    )


def _extend_body(e, tg, dm, dh):
    """extend(v, s): pushes the slice's elements in order."""
    return _shift(
        e,
        tg,
        dm,
        "ext",
        e.mb.as_(e.n(0), up(e, e.v("usize"), dh)),
        lambda j: e.not_(e.mb.operator_lt(j, e.fld(e.v("s"), "len"))),
        lambda j: e.seq(
            _dep_fn(e, "m_push", e.v("v"), e.call(e.fld(e.v("s"), "at"), j), dh=dh),
            e.mb.set(j, e.mb.operator_add(j, e.n(1))),
        ),
    )


def _range_checked(e, tg, d, at, n):
    """Statement: the range of `n` elements from `at` lies within the vec `v`'s length, else a trap (as `at` and a
    slice's `sub` do)."""
    len_ = _cell(e, e.v("v"), LEN_CELL, d)
    return e.seq(
        e.if_only(e.mb.operator_gt(at, len_), tg.trap(e, d)),
        e.if_only(e.mb.operator_gt(n, e.mb.operator_sub(len_, at)), tg.trap(e, d)),
    )


def _elem_pv(e, tg, base, idx, d, dh):
    """The address of element `idx` after `base` (a ptr(elem)) as the plain pointer."""
    return conv(e, up(e, e.v("ptr_cast"), dh), tg.elem_ptr_at(e, base, idx), up(e, e.v("pv"), d))


def _copy_within_body(e, tg, dm, dh):
    """copy_within(v, dst, src, n): the `n` elements from `src` copied over the `n` from `dst` (the ranges may
    overlap: one memory move), both within the length, else a trap."""
    size = up(e, e.v("elem_size"), dh)
    data = _data(e, e.v("v"), dm, dh)
    return e.seq(
        _range_checked(e, tg, dm, e.v("dst"), e.v("n")),
        _range_checked(e, tg, dm, e.v("src"), e.v("n")),
        tg.mem_move(
            e,
            _elem_pv(e, tg, data, e.v("dst"), dm, dh),
            _elem_pv(e, tg, data, e.v("src"), dm, dh),
            e.mb.operator_mul(e.v("n"), size),
            dm,
        ),
    )


def _copy_from_body(e, tg, dm, dh):
    """copy_from(v, at, s): the slice `s`'s elements copied over the elements from `at` (within the length, else a
    trap); the slice views other memory (one of this vec's own ranges would be `copy_within`)."""
    size = up(e, e.v("elem_size"), dh)
    return e.seq(
        e.let("n", e.fld(e.v("s"), "len")),
        _range_checked(e, tg, dm, e.v("at"), e.v("n")),
        tg.mem_copy(
            e,
            _elem_pv(e, tg, _data(e, e.v("v"), dm, dh), e.v("at"), dm, dh),
            conv(e, up(e, e.v("ptr_cast"), dh), e.fld(e.v("s"), "data"), up(e, e.v("pv"), dm)),
            e.mb.operator_mul(e.v("n"), size),
            dm,
        ),
    )


def _drop_elems(e, tg, d, dh):
    """A statement dropping every element (elements that drop): each is taken out into a binding whose drop drops
    it."""
    return e.seq(
        e.let("__i", e.mb.as_(e.n(0), up(e, e.v("usize"), dh))),
        e.mb.labeled(
            "dr",
            e.foreach(
                tg.loop(e, d),
                "_",
                e.seq(
                    e.if_only(
                        e.not_(e.mb.operator_lt(e.v("__i"), _cell(e, e.v("v"), LEN_CELL, d))),
                        e.mb.return_label("dr"),
                    ),
                    e.seq(e.let("__o", _take(e, tm.ptr_at(e, _data(e, e.v("v"), d, dh), e.v("__i")), d))),
                    e.mb.set(e.v("__i"), e.mb.operator_add(e.v("__i"), e.n(1))),
                ),
            ),
        ),
    )


def _clear_body(e, tg):
    """clear(v): drops the elements (when they drop) and empties the vec."""
    d = BODY_MOD
    emptied = e.mb.set(_cell(e, e.v("v"), LEN_CELL, d), e.n(0))
    return e.stage(
        e.if_else(
            up(e, e.v("elem_drops"), BODY_HOST),
            e.seq(_drop_elems(e, tg, d, BODY_HOST), emptied),
            e.seq(emptied),
        )
    )


def _slice_body(e, tg, dm, dh):
    """slice(v) -> slice: the (data, len) tuple as the slice type over the elements."""
    return e.seq(
        e.ret(
            e.mb.as_(
                e.tup(
                    conv(
                        e,
                        up(e, e.v("ptr_cast"), dh),
                        _data(e, e.v("v"), dm, dh),
                        up(e, e.v("pelem"), dh),
                    ),
                    _cell(e, e.v("v"), LEN_CELL, dm),
                ),
                up(e, e.v("slice_of"), dh),
            )
        )
    )


# The dependencies defined in the const function's host body: (host local, name suffix, function type host local,
# parameter names, body maker).
# A body maker in STAGED makes the staged body itself (choosing between variants on the host).
HOST_DEPS = [
    ("grow", "grow", "grow_t", ("v", "min_cap"), _grow_body),
    ("new", "new", "new_t", (), _new_body),
    ("m_push", "push", "push_t", ("v", "x"), _push_body),
    ("m_insert", "insert", "insert_t", ("v", "i", "x"), _insert_body),
    ("m_remove", "remove", "remove_t", ("v", "i"), _remove_body),
    ("m_clear", "clear", "free_t", ("v",), _clear_body),
    ("m_zeroed", "zeroed", "grow_t", ("v", "n"), _zeroed_body),
    ("free_vec", "free", "free_t", ("v",), _free_body),
]
STAGED = {"m_clear"}
# The dependencies defined in the setup (staged in the caller's context), whose bodies or types need the slice and
# option types of the elements (constants only there): (setup local, suffix, parameter names, body maker, type maker).
SETUP_DEPS = [
    (
        "m_at",
        "at",
        ("v", "i"),
        _at_body,
        lambda e, fn_t: fn_t([e.v("pv"), e.v("usize")], e.v("pelem")),
    ),
    (
        "m_pop",
        "pop",
        ("v",),
        _pop_body,
        lambda e, fn_t: fn_t([e.v("pv")], e.v("opt_t")),
    ),
    (
        "m_slice",
        "slice",
        ("v",),
        _slice_body,
        lambda e, fn_t: fn_t([e.v("pv")], e.v("slice_t")),
    ),
    (
        "m_extend",
        "extend",
        ("v", "s"),
        _extend_body,
        lambda e, fn_t: fn_t([e.v("pv"), e.v("slice_t")], e.v("void")),
    ),
    (
        "m_copy_within",
        "copy_within",
        ("v", "dst", "src", "n"),
        _copy_within_body,
        lambda e, fn_t: fn_t([e.v("pv"), e.v("usize"), e.v("usize"), e.v("usize")], e.v("void")),
    ),
    (
        "m_copy_from",
        "copy_from",
        ("v", "at", "s"),
        _copy_from_body,
        lambda e, fn_t: fn_t([e.v("pv"), e.v("usize"), e.v("slice_t")], e.v("void")),
    ),
]
HOST_FN_TYPES = ["push_t", "insert_t", "remove_t"]
# The setup dependencies that copy elements out of a slice: present (an option's value) only for elements without a
# destructor, the methods using them refused for the others.
COPYING_DEPS = {"m_extend", "m_copy_within", "m_copy_from"}
# What the vec type carries: the element and pointer types, the slice and option types of its elements, and its
# method dependencies.
FIELDS = [
    "floor",
    "elem",
    "pv",
    "pusize",
    "ppv",
    "pelem",
    "slice_t",
    "slice_of",
    "opt_t",
    "ro_usize",
    "ro_pelem",
    "elem_drops",
    "m_at",
    "m_push",
    "m_pop",
    "m_clear",
    "m_slice",
    "m_insert",
    "m_remove",
    "m_extend",
    "m_zeroed",
    "m_copy_within",
    "m_copy_from",
]


def _deps(e, tg, out):
    """In the const function's host body: the dependencies for `elem` (constants from here on)."""
    for fn, suffix, fn_t, params, fbody in HOST_DEPS:
        ty_ = e.v(fn_t) if fn_t in HOST_FN_TYPES else e.lower(e.v(fn_t))
        b = fbody(e, tg)
        out.append(
            e.let(
                fn,
                func_dep(
                    e,
                    e.lower(e.fld(e.v("lib"), "h_func_dep")),
                    e.cat(e.v("name"), e.s("_" + suffix)),
                    params,
                    ty_,
                    b if fn in STAGED else e.stage(b),
                ),
            )
        )


def _host_types(e, out):
    """In the const function's host body: the element-dependent types and function types."""
    out.append(e.let("usize", e.lower(e.v("usize"))))
    for name in ["ptr_cast", "ptr_to_int"]:
        out.append(e.let(name, e.lower(e.v(name))))
    # Elements are stored as themselves; their type's element aspect does what a plain place would not
    # (values.atz's elem_i).
    out.append(e.let("elem_drops", has_b(e, xx(e), e.v("elem"), drop_i(e))))
    out.append(e.let("pelem", e.call(e.lower(e.fld(e.v("lib"), "h_ptr")), e.v("elem"))))
    for name, params, ret in [
        ("push_t", [e.lower(e.v("pv")), e.v("elem")], e.lower(e.v("void"))),
        (
            "insert_t",
            [e.lower(e.v("pv")), e.v("usize"), e.v("elem")],
            e.lower(e.v("void")),
        ),
        ("remove_t", [e.lower(e.v("pv")), e.v("usize")], e.v("elem")),
    ]:
        out.append(e.let(name, fn_type_of(e, e.lower(e.v("lib")), params, ret)))


def _setup(e, tg, out):
    """In the const function's host body: the slice and option types of the elements (their const functions, run in
    the caller's context), the dependencies that need them, and the vec types over all of it; the result constant.
    """
    label = "vec.type"
    for name in ["pv", "pusize", "ppv", "void"]:
        out.append(e.let(name, e.lower(e.v(name))))
    out += tm.macros_deferred(
        e,
        label,
        (e.fld(e.v("slice"), "type"), e.lower(e.v("elem")), "sl", ["type", "of"], ["idx"]),
        # The option `pop` yields (owning the popped element).
        (e.fld(e.v("option"), "type"), e.lower(e.v("elem")), "opt", ["type"], ["some", "none"]),
        # The places' types: read-only, so a user cannot desynchronize the length, capacity and data.
        *[
            (e.fld(e.v("readonly"), "type"), e.lower(e.v(under)), name, None, ())
            for name, under in [("ro_usize", "usize"), ("ro_pelem", "pelem")]
        ],
    )
    for name, f in [("slice_t", "type"), ("slice_of", "of"), ("slice_idx", "idx")]:
        out.append(e.let(name, e.v("sl_" + f)))
    out.append(e.let("opt_t", e.v("opt_type")))

    def fn_t(params, ret):
        return fn_type_of(e, e.lower(e.v("lib")), params, ret)

    for fn, suffix, params, fbody, make_t in SETUP_DEPS:
        dep = func_dep(
            e,
            e.lower(e.fld(e.v("lib"), "h_func_dep")),
            e.cat(e.v("name"), e.s("_" + suffix)),
            params,
            make_t(e, fn_t),
            e.stage(fbody(e, tg, BODY_MOD, BODY_HOST)),
        )
        if fn in COPYING_DEPS:
            # copies elements: only for elements without a destructor (absent otherwise, never built)
            dep = e.if_else(e.v("elem_drops"), e.opt_none(e.mb.eval_value()), e.opt_some(e.mb.eval_value(), dep))
        out.append(e.let(fn, dep))
    out.append(
        e.let(
            "raw",
            e.mb.as_(
                e.call(
                    e.lower(e.fld(e.v("vt"), "new")),
                    e.rec(*[p(f, e.v(f)) for f in FIELDS]),
                ),
                e.mb.eval_type(),
            ),
        )
    )
    out.append(
        e.let(
            "owned_r",
            e.call(
                e.lower(e.fld(e.v("destructor"), "h_owning_elems")),
                e.rec(
                    p("under", e.v("raw")),
                    p(
                        "destroy",
                        e.stage(e.call(e.lower(e.v("free_vec")), e.v("self"))),
                    ),
                    p("new", e.v("new")),
                    # the vec moves to another thread (is shared between threads) when its elements do
                    p("elems", e.list_new(ty(e), e.v("elem"))),
                ),
            ),
        )
    )
    out.append(
        tm.const_result(
            e,
            *[(f, e.fld(e.v("owned_r"), f)) for f in ["type", "ref", "mut"]],
            ("new", e.fld(e.v("owned_r"), "new")),
        )
    )


def _vt(e, x):
    """The unowned vec handle type: a pointer carrying the element type, the vec's places and its method
    dependencies."""
    # The method dependencies (`m_*`) are lowering wrappers.
    fields = [
        p(
            f,
            (
                bool_t(e)
                if f == "elem_drops"
                else (
                    e.fld(e.v("destructor"), "floor_t")
                    if f == "floor"
                    else (
                        e.call(e.mb.types_option(), e.mb.eval_value())
                        if f in COPYING_DEPS
                        else e.mb.eval_value() if f.startswith("m_") else ty(e)
                    )
                )
            ),
        )
        for f in FIELDS
    ]
    places = {
        "len": lambda self_as: e.mb.as_(tm.ptr_at(e, self_as("pusize"), e.n(LEN_CELL)), e.lower(in_(e, "ro_usize"))),
        "cap": lambda self_as: e.mb.as_(tm.ptr_at(e, self_as("pusize"), e.n(CAP_CELL)), e.lower(in_(e, "ro_usize"))),
        "data": lambda self_as: e.mb.as_(
            conv(
                e,
                e.lower(e.v("ptr_cast")),
                tm.ptr_at(e, self_as("ppv"), e.n(0)),
                e.lower(in_(e, "pelem")),
            ),
            e.lower(in_(e, "ro_pelem")),
        ),
    }
    handle_type(
        e,
        x,
        "vt",
        "vt_m",
        "vec",
        fields,
        places,
        METHODS,
        under="pv",
        desc_expr=e.cat(e.s("vec("), ty_desc(e, in_(e, "elem")), e.s(")")),
        identity="elem",
        ptr_cast=e.lower(e.v("ptr_cast")),
        kinds=KINDS,
        extra_dispatch=[levels_dispatch(e)],
        place_keys={"data": e.lower(e.v("data_key"))},
    )
    levels_impl(e, x, "vt")

    def dep(kind):
        f = "m_" + kind
        # a copying dependency is present whenever its method passed the prelude (elements without a destructor)
        return e.lower(e.fld(e.v(f), "value") if f in COPYING_DEPS else e.v(f))

    def copying_refused(what):
        """Host statements: the method (`what` it does) refused for elements with a destructor."""
        return [
            e.if_only(
                e.v("elem_drops"),
                ret_m(e, err_cve(e, loc(e), "vec: " + what + ": not for elements with a destructor")),
            )
        ]

    def method_body(kind):
        if kind == "at":
            # the element's place, used through its type's element aspect (host: the code value itself)
            return unwrap_cve_m(
                e,
                e.call(
                    e.lower(e.fld(e.v("values"), "elem_use_fn")),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p(
                            "cv",
                            staged_in(
                                e,
                                tm.ptr_at(e, e.call(dep(kind), e.tup(self_v(e), graft(e, a(e, "argument")))), e.n(0)),
                            ),
                        ),
                    ),
                ),
            )
        if kind in ("push", "extend", "zeroed"):
            return e.call(dep(kind), e.tup(self_v(e), graft(e, a(e, "argument"))))
        if kind in TUPLE_ARGS:
            bind, count = TUPLE_ARGS[kind]
            return e.call(
                dep(kind),
                e.tup(self_v(e), *[graft(e, e.call_m(e.v(bind), "get", e.int_of(i))) for i in range(count)]),
            )
        if kind == "remove":
            return e.call(dep(kind), e.tup(self_v(e), graft(e, a(e, "argument"))))
        return e.call(dep(kind), self_v(e))

    handle_methods(
        e,
        x,
        "vt",
        "vt_m",
        fields,
        METHODS,
        method_body,
        host=("at",),
        method_prelude={
            "insert": tuple_elements(e, "vec: insert takes (index, value)", a(e, "argument"), "__ins", 2),
            "extend": copying_refused("extend copies a slice's elements"),
            "copy_within": [
                *tuple_elements(e, "vec: copy_within takes (dst, src, n)", a(e, "argument"), "__cw", 3),
                *copying_refused("copy_within duplicates elements"),
            ],
            "copy_from": [
                *tuple_elements(e, "vec: copy_from takes (at, slice)", a(e, "argument"), "__cf", 2),
                *copying_refused("copy_from copies a slice's elements"),
            ],
            "zeroed": [
                e.if_only(
                    e.v("elem_drops"),
                    ret_m(
                        e,
                        err_cve(
                            e,
                            loc(e),
                            "vec: zeroed fills with the element's zero: not for elements with a destructor",
                        ),
                    ),
                )
            ],
        },
    )


def module(e, variant="public"):
    if variant == "public":
        return [
            e.let("sys", e.import_local("vec_sys", FILE_SYS)),
            e.ret(e.rec(p("type", e.fld(e.v("sys"), "type")))),
        ]
    tg = _Target()
    x = []
    tg.imports(e, x)
    # the key of the sys-only `data` place (a unique the sys surface exports: no other key is it)
    x.append(e.let("data_key", fresh_unique(e)))
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE_SYS)))
    x.append(e.let("readonly", e.import_local("readonly", readonly.FILE)))
    x.append(e.let("values", e.import_local("values", values.FILE)))
    bind_value_aspects(e, x)
    x.append(e.let("errs", e.import_local("errs", errs.FILE)))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    x.append(e.let("usize", e.fld(e.v("lib"), "usize")))
    x.append(e.let("void", e.fld(e.v("lib"), "void")))
    x.append(e.let("pv", e.call(e.fld(e.v("lib"), "ptr"), e.v("void"))))
    x.append(e.let("pusize", e.call(e.fld(e.v("lib"), "ptr"), e.v("usize"))))
    x.append(e.let("header_size", e.mb.operator_mul(tm.ptr_bytes(e), e.int_of(HEADER_CELLS))))
    for name in ["ptr_cast", "ptr_to_int"]:
        x.append(e.let(name, e.fld(e.v("lib"), name)))
    x.append(e.let("ppv", e.call(e.fld(e.v("lib"), "ptr"), e.v("pv"))))
    for name, params, ret in [
        ("grow_t", ["pv", "usize"], "void"),
        ("free_t", ["pv"], "void"),
        ("new_t", [], "pv"),
    ]:
        x.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("lib"), "fn"),
                    e.rec(
                        p("params", e.tup(*[e.v(pn) for pn in params])),
                        p("ret", e.v(ret)),
                    ),
                ),
            )
        )
    _vt(e, x)
    parts = [
        e.let("argv", a(e, "argument")),
        e.if_only(
            e.not_(cve_has(e, e.v("argv"))),
            ret_m(e, err_cve(e, loc(e), "vec.type: argument has no value")),
        ),
        *const_type_arg(e, "vec.type", e.v("argv"), "elem"),
        # the element type's borrow and size checks: both errors together
        tm.gather_let(e, "__tc"),
        refuse_borrow_part(e, "vec.type", e.s("the element type"), e.v("elem"), tm.fail_collect(e, "__tc", e.seq())),
        tm.part_opt(
            e,
            "__tc",
            "elem_size",
            tm.int_t(e),
            lambda fail: size_of(e, "vec.type", e.v("elem"), "elem_size", fail),
        ),
        tm.fail_gathered(e, "__tc", fail_ret(e)),
        tm.part_value(e, "elem_size"),
        e.let("floor", floor_join(e, floor_none(e), e.v("elem"), cve_t(e))),
        e.let("name", e.cat(e.s("vec_"), ident_of(e, ty_desc(e, e.v("elem"))))),
    ]
    tg.host_lets(e, parts)
    _host_types(e, parts)
    _deps(e, tg, parts)
    _setup(e, tg, parts)
    const_fn(
        e,
        x,
        "vec_b",
        "vec.type",
        body(e, *parts),
        result=owner_result(("new", "wrapper")),
        arg="type",
    )
    x.append(e.finish(e.v("d")))
    x.append(e.ret(e.rec(p("type", e.fld(e.v("vec_b"), "func")), p("data_key", e.v("data_key")))))

    return x
