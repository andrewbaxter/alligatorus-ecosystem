"""vec-wasm.atz / vec-llvm.atz: growable arrays on a heap, one module per target from this builder.

`vec.type(elem)` yields `{type, own, raw, new}` for a constant element type `elem` (which must have values.atz's
`size` aspect):
- a vec is a pointer to a 16-byte header: data pointer at 0, length (i32) at 8, capacity (i32) at 12;
- `new()` yields an empty vec; `new() as own` makes it an owned value (destructor.atz, `own` its adopting type)
  whose drop frees the data and the header; `raw` is the unowned handle type (what `type` wraps);
- on a vec value: `len`, `cap`, `data` (ptr(elem)) are read-only places (readonly.atz: assigning one is a compile
  error, so the header cannot be desynchronized from the heap); `at(i)` is the element place (bounds-checked through
  slice.atz's `slice_idx`: an index out of range traps); `push(x)`, `clear()` are methods; `pop()` is `some` of the
  last element taken off the vec, or `none` when the vec is empty (option.atz); `slice()` is the slice (slice.atz)
  of the current elements; `insert(i, x)` puts `x` at `i` (0 to the length; the elements from `i` shift up) and
  `remove(i)` takes element `i` out (the elements after it shift down) and yields it; `extend(s)` pushes the
  elements of the slice `s` in order (elements without a destructor only: a slice's elements are not taken).
- elements with a destructor (destructor.atz owned types): `push(x)` takes the value (an owned temporary or a
  `move()`), `at(i)` and the slice's elements are borrows (lifetimes.mut: usable as the under type, assignable
  with an owned value, which destroys the old one, never bindable), `pop()` yields an owned option owning the
  element (option.atz: matching a temporary moves it out), and `clear()` and the owned vec's drop destroy every
  element. `data` is the raw under
  pointer: reading an element through it is the unsafe path.
`zeroed(n)` grows the vec to `n` elements, the new ones all bits zero (elements without a destructor).
The methods and the helpers (`vec_<elem>_at`, `_push`, `_pop`, `_clear`, `_slice`, `_grow`, `_free`, `_new`) are
dependencies (`func_dep`): a module gets each when its code first uses it, once. A method call is a call of its
dependency. Memory comes from wasm-alloc.atz (wasm) or libc (llvm); an allocation that fails traps, as does growing
past the capacity whose byte size fits the 32-bit size arithmetic. A byte vec plus the target's string conversion
stands in for a growable string.
"""

from ..memory import destructor, lifetimes, readonly
from ..core import values
from ..eco_mb import p
from ..memory.destructor import (
    refuse_borrow_part,
    floor_none,
    floor_join,
    levels_dispatch,
    levels_impl,
)
from .. import target_mb as tm
from ..target_mb import (
    TargetKind,
    layout_of,
    owned_result,
    a,
    bim0,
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
    lookup,
    ret_m,
    self_v,
    tuple_elements,
    ty,
    ty_desc,
    up,
    xx,
)

WASM = "wasm"
LLVM = "llvm"

FILES = {WASM: "vec-wasm.atz", LLVM: "vec-llvm.atz"}

HEADER = 16
LEN_CELL = 2
CAP_CELL = 3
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
}
PLACES = ["len", "cap", "data"]
# The largest byte size the 32-bit size arithmetic handles.
MAX_BYTES = 2147483647

# Stage depths. The dependencies are made in the const function's host body (so they are constants wherever they are
# lowered); their bodies are staged there, so a body sees the host locals one lower up and module-level values two
# up. The setup staged in the caller's context also sits one below the host body.
BODY_MOD = 2
BODY_HOST = 1


def size_of(e, label, type_expr, bind):
    """Binds `bind` to the byte size of `type_expr` from values.atz's size aspect, else errors out."""
    return layout_of(e, label, type_expr, bind, "size_i", "size", "size")


def align_of(e, label, type_expr, bind):
    """Binds `bind` to the alignment of `type_expr` from values.atz's align aspect, else errors out."""
    return layout_of(e, label, type_expr, bind, "align_i", "align", "alignment")


class _Target(TargetKind):
    """vec's module kinds: the sibling libraries, llvm's null reference as a host local, element addresses computed
    at a staging depth."""

    def imports(self, e, out):
        super().imports(e, out, heap=True, libs=("slice", "option"))

    def host_lets(self, e, out):
        """In the const function's host body: llvm's null pointer reference (its type must be a constant there)."""
        if self.kind == LLVM:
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
        """The null pointer (in target code): llvm's reference is the host local, one up from a body."""
        if self.kind == WASM:
            return e.mb.as_(e.n(0), up(e, e.v("pv"), depth))
        return up(e, e.v("null_v"), BODY_HOST)

    def elem_ptr_at(self, e, base, idx):
        """The address of element `idx` of the array at `base` (a `ptr(elem)`): `idx` elements on."""
        return e.mb.operator_add(base, idx)


def _cell(e, h, index, depth):
    """Header cell `index` (i32) of the vec whose header is `h`."""
    return header_cell(e, h, index, "pi32", depth)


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
            e.if_else(
                e.mb.operator_gt(e.v("cap1"), e.n(MIN_CAP)), e.v("cap1"), e.n(MIN_CAP)
            ),
        ),
        # The byte size must fit the (signed 32-bit) size arithmetic: a capacity past that traps.
        e.if_only(
            e.mb.operator_gt(e.v("cap"), up(e, e.v("max_cap"), BODY_HOST)),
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
        e.let("h", tg.malloc(e, e.n(HEADER), d)),
        e.mb.set(_data_cell(e, e.v("h"), d), tg.null(e, d)),
        e.mb.set(_cell(e, e.v("h"), LEN_CELL, d), e.n(0)),
        e.mb.set(_cell(e, e.v("h"), CAP_CELL, d), e.n(0)),
        e.ret(e.v("h")),
    )


def _data(e, v, dm=BODY_MOD, dh=BODY_HOST):
    """The data pointer of the vec `v`, as `ptr(elem)` (in a dependency body staged `dm` below the module and `dh`
    below its host locals)."""
    return conv(
        e, up(e, e.v("ptr_cast"), dh), _data_cell(e, v, dm), up(e, e.v("pelem"), dh)
    )


def _dep_fn(e, name, *args, dh=BODY_HOST):
    """A call of the dependency `name` (a host local, a callable type) in a dependency body."""
    return e.call(up(e, e.v(name), dh), args[0] if len(args) == 1 else e.tup(*args))


def _at_body(e, tg, dm, dh):
    """at(v, i) -> ptr(elem_ref): the address of element `i` (its place is a borrow when the elements have a
    destructor); slice_idx traps when it is out of range."""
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
                up(e, e.v("pref"), dh),
            )
        )
    )


def _push_body(e, tg):
    """push(v, x): grow when full, store at the length, count it. An element with a destructor is taken out of its
    parameter (`forget` marks the binding moved: the vec owns it now) and stored as its under value.
    """
    d = BODY_MOD

    def body(stored):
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
            e.mb.set(
                e.mb.field(_data(e, e.v("v")), _cell(e, e.v("v"), LEN_CELL, d)), stored
            ),
            e.mb.set(
                _cell(e, e.v("v"), LEN_CELL, d),
                e.mb.operator_add(_cell(e, e.v("v"), LEN_CELL, d), e.n(1)),
            ),
        )

    # The variant is chosen inside the staged body by the constant condition (one staged body).
    return e.stage(
        e.if_else(
            up(e, e.v("elem_drops"), BODY_HOST),
            body(e.call(e.fld(e.v("x"), "forget"), e.tup())),
            body(e.v("x")),
        )
    )


def _pop_body(e, tg, dm, dh):
    """pop(v) -> option: `some` of the last element (taken off the vec; an element with a destructor is adopted
    back into an owned value, which the option then owns), or `none` of an empty vec. A block yields a value only
    through a return."""
    last = e.mb.labeled(
        "pop",
        e.seq(
            e.mb.set(
                _cell(e, e.v("v"), LEN_CELL, dm),
                e.mb.operator_sub(_cell(e, e.v("v"), LEN_CELL, dm), e.n(1)),
            ),
            e.mb.return_to(
                "pop",
                e.mb.field(
                    _data(e, e.v("v"), dm, dh), _cell(e, e.v("v"), LEN_CELL, dm)
                ),
            ),
        ),
    )
    return e.seq(
        e.ret(
            e.if_else(
                e.eq(_cell(e, e.v("v"), LEN_CELL, dm), e.n(0)),
                _dep_fn(e, "opt_none", e.tup(), dh=dh),
                _dep_fn(
                    e, "opt_some", e.mb.as_(last, up(e, e.v("elem_own"), dh)), dh=dh
                ),
            )
        )
    )


def _stored(e, x):
    """The value stored for the parameter `x`: an element with a destructor is taken out of its parameter (`forget`
    marks the binding moved: the vec owns it now) and stored as its under value."""
    return e.if_else(
        up(e, e.v("elem_drops"), BODY_HOST), e.call(e.fld(x, "forget"), e.tup()), x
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
    """insert(v, i, x): `i` past the length traps; grow when full, shift the elements from `i` up, store at `i`."""
    d = BODY_MOD
    len_ = _cell(e, e.v("v"), LEN_CELL, d)

    def at(j):
        return e.mb.field(_data(e, e.v("v")), j)

    return e.seq(
        e.if_only(e.mb.operator_lt(e.v("i"), e.n(0)), tg.trap(e, d)),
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
                e.mb.set(at(j), at(e.mb.operator_sub(j, e.n(1)))),
                e.mb.set(j, e.mb.operator_sub(j, e.n(1))),
            ),
        ),
        e.mb.set(at(e.v("i")), _stored(e, e.v("x"))),
        e.mb.set(len_, e.mb.operator_add(len_, e.n(1))),
    )


def _remove_body(e, tg):
    """remove(v, i) -> elem: `i` out of range traps; the element taken out (an element with a destructor adopted
    back into an owned value), the elements after it shifted down."""
    d = BODY_MOD
    len_ = _cell(e, e.v("v"), LEN_CELL, d)

    def at(j):
        return e.mb.field(_data(e, e.v("v")), j)

    return e.seq(
        e.if_only(e.mb.operator_lt(e.v("i"), e.n(0)), tg.trap(e, d)),
        e.if_only(e.not_(e.mb.operator_lt(e.v("i"), len_)), tg.trap(e, d)),
        e.let("__t", at(e.v("i"))),
        _shift(
            e,
            tg,
            d,
            "down",
            e.v("i"),
            lambda j: e.not_(e.mb.operator_lt(j, e.mb.operator_sub(len_, e.n(1)))),
            lambda j: e.seq(
                e.mb.set(at(j), at(e.mb.operator_add(j, e.n(1)))),
                e.mb.set(j, e.mb.operator_add(j, e.n(1))),
            ),
        ),
        e.mb.set(len_, e.mb.operator_sub(len_, e.n(1))),
        e.ret(
            e.if_else(
                up(e, e.v("elem_drops"), BODY_HOST),
                e.mb.as_(e.v("__t"), up(e, e.v("elem_own"), BODY_HOST)),
                e.v("__t"),
            )
        ),
    )


def _extend_body(e, tg, dm, dh):
    """extend(v, s): pushes the slice's elements in order."""
    return _shift(
        e,
        tg,
        dm,
        "ext",
        e.mb.as_(e.n(0), up(e, e.v("i32"), dh)),
        lambda j: e.not_(e.mb.operator_lt(j, e.fld(e.v("s"), "len"))),
        lambda j: e.seq(
            _dep_fn(e, "m_push", e.v("v"), e.call(e.fld(e.v("s"), "at"), j), dh=dh),
            e.mb.set(j, e.mb.operator_add(j, e.n(1))),
        ),
    )


def _drop_elems(e, tg, d, dh):
    """A statement dropping every element (elements with a destructor): each is taken as an owned value into a
    binding whose drop destroys it."""
    return e.seq(
        e.let("__i", e.mb.as_(e.n(0), up(e, e.v("i32"), dh))),
        e.mb.labeled(
            "dr",
            e.foreach(
                tg.loop(e, d),
                "_",
                e.seq(
                    e.if_only(
                        e.not_(
                            e.mb.operator_lt(
                                e.v("__i"), _cell(e, e.v("v"), LEN_CELL, d)
                            )
                        ),
                        e.mb.return_label("dr"),
                    ),
                    e.seq(
                        e.let(
                            "__o",
                            e.mb.as_(
                                e.mb.field(_data(e, e.v("v"), d, dh), e.v("__i")),
                                up(e, e.v("elem_own"), dh),
                            ),
                        )
                    ),
                    e.mb.set(e.v("__i"), e.mb.operator_add(e.v("__i"), e.n(1))),
                ),
            ),
        ),
    )


def _clear_body(e, tg):
    """clear(v): drops the elements (when they have a destructor) and empties the vec."""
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
    """slice(v) -> slice: the (data, len) tuple as the slice type (over the reference element type)."""
    return e.seq(
        e.ret(
            e.mb.as_(
                e.tup(
                    conv(
                        e,
                        up(e, e.v("ptr_cast"), dh),
                        _data(e, e.v("v"), dm, dh),
                        up(e, e.v("pref"), dh),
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
STAGED = {"m_push", "m_clear"}
# The dependencies defined in the setup (staged in the caller's context), whose bodies or types need the slice and
# option types of the elements (constants only there): (setup local, suffix, parameter names, body maker, type maker).
SETUP_DEPS = [
    (
        "m_at",
        "at",
        ("v", "i"),
        _at_body,
        lambda e, fn_t: fn_t([e.v("pv"), e.v("i32")], e.v("pref")),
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
]
HOST_FN_TYPES = ["push_t", "insert_t", "remove_t"]
# What the vec type carries: the element and pointer types, the slice and option types of its elements, and its
# method dependencies.
FIELDS = [
    "floor",
    "elem",
    "pv",
    "pi32",
    "ppv",
    "pelem",
    "slice_t",
    "slice_of",
    "opt_t",
    "ro_i32",
    "ro_pelem",
    "elem_drops",
    "elem_own",
    "m_at",
    "m_push",
    "m_pop",
    "m_clear",
    "m_slice",
    "m_insert",
    "m_remove",
    "m_extend",
    "m_zeroed",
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
    out.append(e.let("i32", e.lower(e.v("i32"))))
    for name in ["ptr_cast", "ptr_to_int"]:
        out.append(e.let(name, e.lower(e.v(name))))
    # The largest capacity whose byte size the 32-bit size arithmetic handles.
    out.append(
        e.let("max_cap", e.mb.operator_div(e.int_of(MAX_BYTES), e.v("elem_size")))
    )
    # Elements with a destructor are stored as their under type (`elem_raw`); `at` and `slice` hand out borrows
    # (`elem_ref`), and `pop` adopts a stored value back into an owned one (`elem_own`) that its option owns.
    out.append(
        e.let(
            "elem_drops", has_b(e, xx(e), e.v("elem"), e.mb.eval_aspect_drop_dynamic())
        )
    )
    out.append(e.let("owned_m", e.lower(e.fld(e.v("destructor"), "owned_m"))))
    out.append(
        e.let(
            "elem_raw",
            e.if_else(
                e.v("elem_drops"),
                bim0(
                    e,
                    e.v("owned_m"),
                    "under",
                    e.fld(lookup(e, xx(e), e.v("elem"), e.v("owned_m")), "value"),
                ),
                e.v("elem"),
            ),
        )
    )
    out.append(
        e.let(
            "elem_ref",
            e.if_else(
                e.v("elem_drops"),
                e.call(
                    e.lower(e.fld(e.v("lifetimes"), "mut")),
                    e.rec(p("xx", xx(e)), p("loc", loc(e)), p("type", e.v("elem"))),
                ),
                e.v("elem"),
            ),
        )
    )
    out.append(
        e.let(
            "elem_own",
            e.if_else(
                e.v("elem_drops"),
                e.call(e.lower(e.fld(e.v("destructor"), "adopt")), e.v("elem")),
                e.v("elem"),
            ),
        )
    )
    out.append(
        e.let("pelem", e.call(e.lower(e.fld(e.v("lib"), "h_ptr")), e.v("elem_raw")))
    )
    out.append(
        e.let("pref", e.call(e.lower(e.fld(e.v("lib"), "h_ptr")), e.v("elem_ref")))
    )
    for name, params, ret in [
        ("push_t", [e.lower(e.v("pv")), e.v("elem")], e.lower(e.v("void"))),
        (
            "insert_t",
            [e.lower(e.v("pv")), e.v("i32"), e.v("elem")],
            e.lower(e.v("void")),
        ),
        ("remove_t", [e.lower(e.v("pv")), e.v("i32")], e.v("elem")),
    ]:
        out.append(e.let(name, fn_type_of(e, e.lower(e.v("lib")), params, ret)))


def _setup(e, tg, out):
    """In the const function's host body: the slice and option types of the elements (their const functions, run in
    the caller's context), the dependencies that need them, and the vec types over all of it; the result constant.
    """
    label = "vec.type"
    for name in ["pv", "pi32", "ppv", "void"]:
        out.append(e.let(name, e.lower(e.v(name))))
    out += tm.macro_types(
        e,
        label,
        e.fld(e.v("slice"), "type"),
        e.lower(e.v("elem_ref")),
        "sl",
        ["type", "of"],
        ["idx"],
    )
    for name, f in [("slice_t", "type"), ("slice_of", "of"), ("slice_idx", "idx")]:
        out.append(e.let(name, e.v("sl_" + f)))
    # The option `pop` yields: an owned option (owning the popped element) when the elements have a destructor.
    out += tm.macro_types(
        e,
        label,
        e.fld(e.v("option"), "type"),
        e.lower(e.v("elem")),
        "opt",
        ["type"],
        ["some", "none"],
    )
    out.append(e.let("opt_t", e.v("opt_type")))
    # The places' types: read-only, so a user cannot desynchronize the length, capacity and data.
    for name, under in [
        ("ro_i32", "i32"),
        ("ro_pelem", "pelem"),
    ]:  # pelem: the raw (under) element pointer
        out += tm.macro_type(
            e, label, e.fld(e.v("readonly"), "type"), e.lower(e.v(under)), name
        )

    def fn_t(params, ret):
        return fn_type_of(e, e.lower(e.v("lib")), params, ret)

    for fn, suffix, params, fbody, make_t in SETUP_DEPS:
        out.append(
            e.let(
                fn,
                func_dep(
                    e,
                    e.lower(e.fld(e.v("lib"), "h_func_dep")),
                    e.cat(e.v("name"), e.s("_" + suffix)),
                    params,
                    make_t(e, fn_t),
                    e.stage(fbody(e, tg, BODY_MOD, BODY_HOST)),
                ),
            )
        )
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
                e.lower(e.fld(e.v("destructor"), "h_owning")),
                e.rec(
                    p("under", e.v("raw")),
                    p(
                        "destroy",
                        e.stage(e.call(e.lower(e.v("free_vec")), e.v("self"))),
                    ),
                    p("new", e.v("new")),
                ),
            ),
        )
    )
    out.append(
        tm.const_result(
            e,
            *[(f, e.fld(e.v("owned_r"), f)) for f in ["type", "own", "ref", "mut"]],
            ("raw", e.v("raw")),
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
                    else e.mb.eval_value() if f.startswith("m_") else ty(e)
                )
            ),
        )
        for f in FIELDS
    ]
    places = {
        "len": lambda self_as: e.mb.as_(
            e.mb.field(self_as("pi32"), e.n(LEN_CELL)), e.lower(in_(e, "ro_i32"))
        ),
        "cap": lambda self_as: e.mb.as_(
            e.mb.field(self_as("pi32"), e.n(CAP_CELL)), e.lower(in_(e, "ro_i32"))
        ),
        "data": lambda self_as: e.mb.as_(
            conv(
                e,
                e.lower(e.v("ptr_cast")),
                e.mb.field(self_as("ppv"), e.n(0)),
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
    )
    levels_impl(e, x, "vt")

    def dep(kind):
        return e.lower(e.v("m_" + kind))

    def method_body(kind):
        if kind == "at":
            return e.mb.field(
                e.call(dep(kind), e.tup(self_v(e), graft(e, a(e, "argument")))), e.n(0)
            )
        if kind in ("push", "extend", "zeroed"):
            return e.call(dep(kind), e.tup(self_v(e), graft(e, a(e, "argument"))))
        if kind == "insert":
            return e.call(
                dep(kind),
                e.tup(
                    self_v(e),
                    graft(e, e.call_m(e.v("__ins"), "get", e.int_of(0))),
                    graft(e, e.call_m(e.v("__ins"), "get", e.int_of(1))),
                ),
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
        method_prelude={
            "insert": tuple_elements(
                e, "vec: insert takes (index, value)", a(e, "argument"), "__ins", 2
            ),
            "extend": [
                e.if_only(
                    e.v("elem_drops"),
                    ret_m(
                        e,
                        err_cve(
                            e,
                            loc(e),
                            "vec: extend copies a slice's elements: not for elements with a destructor",
                        ),
                    ),
                )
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


def module(e, kind):
    tg = _Target(kind)
    x = []
    tg.imports(e, x)
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    x.append(e.let("lifetimes", e.import_local("lifetimes", lifetimes.FILE)))
    x.append(e.let("readonly", e.import_local("readonly", readonly.FILE)))
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    x.append(e.let("i32", e.fld(e.v("lib"), "i32")))
    x.append(e.let("i64", e.fld(e.v("lib"), "i64")))
    x.append(e.let("void", e.fld(e.v("lib"), "void")))
    x.append(e.let("pv", e.call(e.fld(e.v("lib"), "ptr"), e.v("void"))))
    x.append(e.let("pi32", e.call(e.fld(e.v("lib"), "ptr"), e.v("i32"))))
    for name in ["ptr_cast", "ptr_to_int"]:
        x.append(e.let(name, e.fld(e.v("lib"), name)))
    x.append(e.let("ppv", e.call(e.fld(e.v("lib"), "ptr"), e.v("pv"))))
    for name, params, ret in [
        ("grow_t", ["pv", "i32"], "void"),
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
        refuse_borrow_part(
            e, "vec.type", e.s("the element type"), e.v("elem"), fail_ret(e)
        ),
        e.let("floor", floor_join(e, floor_none(e), e.v("elem"), cve_t(e))),
        *size_of(e, "vec.type", e.v("elem"), "elem_size"),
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
        result=owned_result(("raw", "type"), ("new", "wrapper")),
        arg="type",
    )
    x.append(e.finish(e.v("d")))
    x.append(e.ret(e.rec(p("type", e.fld(e.v("vec_b"), "func")))))

    return x
