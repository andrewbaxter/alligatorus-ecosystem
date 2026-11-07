"""map-wasm.atz / map-llvm.atz / set-wasm.atz / set-llvm.atz: open-addressing hash tables, from one builder.

`map.type((key, value))` and `set.type(key)` yield `{type, own, raw, new}` for constant key (and value) types
(`new() as own` is an owned table, destructor.atz). The key type
must have values.atz's `size`, `hash` and `eq` aspects; the value type its `size`.

A table is a pointer to a header: keys pointer, values pointer (maps), states pointer (one byte per slot: 0 empty,
1 full, 2 removed), then `len`, `cap` and `tombs` as i32. Capacity is a power of two; probing is linear; the table
rehashes to twice its capacity when full plus removed slots reach three quarters.

On a table value: `len` and `cap` are read-only places (readonly.atz); `has(k)` → i1, `remove(k)` → i1 (whether it was
present), `clear()`; values with a destructor (destructor.atz owned types) are taken by `put` (an owned
temporary or a `move()`), handed out by `get` as mutable borrows (lifetimes.mut) and destroyed by `remove`, by an
overwriting `put`, by `clear` and by the owned table's drop; keys are plain values (a key type with a destructor is
refused);
maps also have `get(k)` → option(ptr(value)) (option.atz; `some` of the value's place) and `put(k, v)`; sets have
`add(k)`. Each method is a call of its own function (`<name>_has`, `_get`, `_put`, `_add`, `_remove_key`, `_clear`)
over the `<name>_find`, `_insert`, `_remove`, `_rehash`, `_free` and `_new` functions; all are dependencies
(`func_dep`): a module gets each when its code first uses it. Memory comes from wasm-alloc.atz (wasm) or libc (llvm);
an allocation that fails traps, as does a capacity whose array byte size no longer fits the 32-bit size arithmetic.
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
    tuple_elements,
    owned_result,
    fn_type_of,
    func_dep,
    a,
    bim0,
    body,
    const_fn,
    conv,
    cve_has,
    cve_t,
    err_cve,
    fail_ret,
    graft,
    handle_methods,
    handle_type,
    has_b,
    ident_of,
    in_,
    int_t,
    loc,
    lookup,
    ret_m,
    self_v,
    ty,
    ty_desc,
    up,
    xx,
)
from .vec import const_type_arg, size_of

WASM = "wasm"
LLVM = "llvm"

FILES = {
    (WASM, True): "map-wasm.atz",
    (LLVM, True): "map-llvm.atz",
    (WASM, False): "set-wasm.atz",
    (LLVM, False): "set-llvm.atz",
}

HEADER = 40
MIN_CAP = 8
EMPTY = 0
FULL = 1
REMOVED = 2

# The internal dependencies a table type carries (callable types), then the methods' dependencies by method name.
DEPS = ["find", "insert", "remove", "clear"]


def _method_deps(with_values):
    return ["m_" + m for m in _methods(with_values) if m != "clear"]


# Stage depths, as in vec.py: dependency bodies are staged in the const function's host body (host locals one
# lower up, module-level values two up); inline method bodies are staged in a method's host body (same depths).
BODY_MOD = 2
BODY_HOST = 1


# How each method borrows the table (values.atz's `mkind_i`): `get` inherits the reference's kind and yields a borrow.
KINDS = {
    "get": ("inherit", "borrow"),
    "put": ("mut", "value"),
    "add": ("mut", "value"),
    "has": ("shared", "value"),
    "remove": ("mut", "value"),
    "clear": ("mut", "value"),
}


def _methods(with_values):
    return (["get", "put"] if with_values else ["add"]) + ["has", "remove", "clear"]


class _Target(TargetKind):
    """hashmap's module kinds: the header's pointer cells, llvm's null reference as a module let, byte offsets, a
    free through `pv`."""

    def __init__(self, kind):
        super().__init__(kind)
        # i32 cells per pointer cell: the header's pointer cells precede its i32 cells.
        self.ptr_cells = 1 if kind == WASM else 2

    def imports(self, e, out):
        super().imports(e, out, heap=True, libs=("option",))

    def null(self, e, depth):
        """The null pointer, in a dependency body."""
        return super().null(e, depth, "null_pv")

    def free(self, e, ptr, depth):
        """Frees the block at `ptr` (a pointer of any type)."""
        return e.call(
            up(e, e.fld(e.v("heap"), "free"), depth),
            conv(e, up(e, e.v("ptr_cast"), depth), ptr, up(e, e.v("pv"), depth)),
        )

    def byte_ptr(self, e, base, offset, ptr_type):
        """`base` plus `offset` bytes, as `ptr_type` (the byte-pointer type is a host local)."""
        return conv(
            e,
            e.lower(e.v("ptr_cast")),
            e.mb.operator_add(
                conv(e, e.lower(e.v("ptr_cast")), base, e.lower(e.v("pu8"))),
                e.n(offset),
            ),
            ptr_type,
        )


class _Layout:
    """Header cell indices for a target."""

    def __init__(self, tg):
        pc = tg.ptr_cells
        self.keys = 0
        self.vals = 1
        self.states = 2
        self.len = 3 * pc
        self.cap = 3 * pc + 1
        self.tombs = 3 * pc + 2


# Types are always bound one stage above a body: as host locals of the const function for the dependency bodies,
# and as host locals of the method for the inline methods.


def _ptr_cell(e, h, index):
    return e.mb.field(
        conv(
            e,
            e.lower(e.v("ptr_cast")),
            e.mb.as_(h, e.lower(e.v("pv"))),
            e.lower(e.v("ppv")),
        ),
        e.n(index),
    )


def _i32_cell(e, h, index):
    return e.mb.field(
        conv(
            e,
            e.lower(e.v("ptr_cast")),
            e.mb.as_(h, e.lower(e.v("pv"))),
            e.lower(e.v("pi32")),
        ),
        e.n(index),
    )


def _typed(e, ptr_expr, type_name):
    return conv(e, e.lower(e.v("ptr_cast")), ptr_expr, e.lower(e.v(type_name)))


def _i32(e, n):
    return e.mb.as_(e.n(n), e.lower(e.v("i32")))


def _hash(e, key, depth):
    """The key's 32-bit hash through values.atz (the key type's hash aspect)."""
    return e.call(up(e, e.fld(e.v("values"), "hash"), depth), key)


def _eq(e, k1, k2, depth):
    """Whether two keys are equal (the target's native comparison), through values.atz."""
    return e.call(up(e, e.fld(e.v("values"), "eq"), depth), e.tup(k1, k2))


def _probe(e, tg, lay, h, key, depth, on_found, on_empty, label=None):
    """Linear probing from the key's hash. `on_found(idx)` and `on_empty(idx)` are the bodies run (inside the loop,
    so they must leave it with a return) when a full slot with an equal key, or an empty slot, is reached. With
    `label`, the loop sits in a block of that name."""
    loop = e.foreach(
        tg.loop(e, depth),
        "_",
        e.seq(
            e.let("st", e.mb.field(e.v("states"), e.v("idx"))),
            e.if_only(e.eq(e.v("st"), e.n(EMPTY)), on_empty(e.v("idx"))),
            e.if_only(
                e.eq(e.v("st"), e.n(FULL)),
                e.if_only(
                    _eq(e, e.mb.field(e.v("keys"), e.v("idx")), key, depth),
                    on_found(e.v("idx")),
                ),
            ),
            e.mb.set(
                e.v("idx"),
                e.mb.operator_and(e.mb.operator_add(e.v("idx"), e.n(1)), e.v("mask")),
            ),
        ),
    )
    return e.seq(
        e.let("mask", e.mb.operator_sub(_i32_cell(e, h, lay.cap), e.n(1))),
        e.let("idx", e.mb.operator_and(_hash(e, key, depth), e.v("mask"))),
        e.let("keys", _typed(e, _ptr_cell(e, h, lay.keys), "pkey")),
        e.let("states", _typed(e, _ptr_cell(e, h, lay.states), "pu8")),
        e.mb.labeled(label, loop) if label else loop,
    )


def _insert_body(e, tg, lay, h, key, depth):
    """Inserts `key` (fresh in the table) at the first empty or removed slot; yields its index."""
    return e.mb.labeled(
        "ins",
        e.seq(
            e.let("mask", e.mb.operator_sub(_i32_cell(e, h, lay.cap), e.n(1))),
            e.let("idx", e.mb.operator_and(_hash(e, key, depth), e.v("mask"))),
            e.let("keys", _typed(e, _ptr_cell(e, h, lay.keys), "pkey")),
            e.let("states", _typed(e, _ptr_cell(e, h, lay.states), "pu8")),
            e.foreach(
                tg.loop(e, depth),
                "_",
                e.seq(
                    e.let("st", e.mb.field(e.v("states"), e.v("idx"))),
                    e.if_only(
                        e.not_(e.eq(e.v("st"), e.n(FULL))),
                        e.seq(
                            e.if_only(
                                e.eq(e.v("st"), e.n(REMOVED)),
                                e.mb.set(
                                    _i32_cell(e, h, lay.tombs),
                                    e.mb.operator_sub(
                                        _i32_cell(e, h, lay.tombs), e.n(1)
                                    ),
                                ),
                            ),
                            e.mb.set(e.mb.field(e.v("states"), e.v("idx")), e.n(FULL)),
                            e.mb.set(e.mb.field(e.v("keys"), e.v("idx")), key),
                            e.mb.set(
                                _i32_cell(e, h, lay.len),
                                e.mb.operator_add(_i32_cell(e, h, lay.len), e.n(1)),
                            ),
                            e.mb.return_to("ins", e.v("idx")),
                        ),
                    ),
                    e.mb.set(
                        e.v("idx"),
                        e.mb.operator_and(
                            e.mb.operator_add(e.v("idx"), e.n(1)), e.v("mask")
                        ),
                    ),
                ),
            ),
            e.mb.return_to("ins", _i32(e, 0)),
        ),
    )


def _alloc_arrays(e, tg, lay, with_values, h, cap):
    """Allocates zeroed arrays for `cap` slots into the header `h` and sets cap, len and tombs."""
    d = BODY_MOD
    out = [
        # The array byte sizes must fit the (signed 32-bit) size arithmetic: a capacity past that traps.
        e.if_only(
            e.mb.operator_gt(cap, up(e, e.v("max_cap_k"), BODY_HOST)), tg.trap(e, d)
        ),
        e.mb.set(
            _ptr_cell(e, h, lay.keys),
            tg.malloc(e, e.mb.operator_mul(cap, up(e, e.v("key_size"), BODY_HOST)), d),
        ),
        e.mb.set(_ptr_cell(e, h, lay.states), tg.malloc(e, cap, d)),
        tg.mem_fill(e, _ptr_cell(e, h, lay.states), cap, d),
        e.mb.set(_i32_cell(e, h, lay.cap), cap),
        e.mb.set(_i32_cell(e, h, lay.len), e.n(0)),
        e.mb.set(_i32_cell(e, h, lay.tombs), e.n(0)),
    ]
    if with_values:
        out.insert(
            2,
            e.mb.set(
                _ptr_cell(e, h, lay.vals),
                tg.malloc(
                    e, e.mb.operator_mul(cap, up(e, e.v("value_size"), BODY_HOST)), d
                ),
            ),
        )
        out.insert(
            1,
            e.if_only(
                e.mb.operator_gt(cap, up(e, e.v("max_cap_v"), BODY_HOST)), tg.trap(e, d)
            ),
        )
    return e.seq(*out)


def _free_arrays(e, tg, lay, with_values, h):
    d = BODY_MOD
    out = [
        tg.free(e, _ptr_cell(e, h, lay.keys), d),
        tg.free(e, _ptr_cell(e, h, lay.states), d),
    ]
    if with_values:
        out.append(tg.free(e, _ptr_cell(e, h, lay.vals), d))
    return e.seq(*out)


def _rehash_body(e, tg, lay, with_values):
    """rehash(t): moves every full slot into arrays of twice the capacity."""
    d = BODY_MOD
    h = e.v("t")
    copy_value = []
    if with_values:
        copy_value = [
            e.mb.set(
                e.mb.field(_typed(e, _ptr_cell(e, h, lay.vals), "pvalue"), e.v("ni")),
                e.mb.field(e.v("ovals"), e.v("i")),
            )
        ]
    return e.seq(
        e.let("ocap", _i32_cell(e, h, lay.cap)),
        e.let("okeys", _typed(e, _ptr_cell(e, h, lay.keys), "pkey")),
        e.let("ostates", _typed(e, _ptr_cell(e, h, lay.states), "pu8")),
        *(
            [e.let("ovals", _typed(e, _ptr_cell(e, h, lay.vals), "pvalue"))]
            if with_values
            else []
        ),
        e.let(
            "ncap",
            e.if_else(
                e.eq(e.v("ocap"), e.n(0)),
                _i32(e, MIN_CAP),
                e.mb.operator_mul(e.v("ocap"), e.n(2)),
            ),
        ),
        _alloc_arrays(e, tg, lay, with_values, h, e.v("ncap")),
        e.let("i", _i32(e, 0)),
        e.mb.labeled(
            "move",
            e.foreach(
                tg.loop(e, d),
                "_",
                e.seq(
                    e.if_only(e.eq(e.v("i"), e.v("ocap")), e.mb.return_label("move")),
                    e.if_only(
                        e.eq(e.mb.field(e.v("ostates"), e.v("i")), e.n(FULL)),
                        e.seq(
                            e.let(
                                "ni",
                                _insert_body(
                                    e, tg, lay, h, e.mb.field(e.v("okeys"), e.v("i")), d
                                ),
                            ),
                            *copy_value,
                        ),
                    ),
                    e.mb.set(e.v("i"), e.mb.operator_add(e.v("i"), e.n(1))),
                ),
            ),
        ),
        e.if_only(
            e.not_(e.eq(e.v("ocap"), e.n(0))),
            e.seq(
                tg.free(e, e.v("okeys"), d),
                tg.free(e, e.v("ostates"), d),
                *([tg.free(e, e.v("ovals"), d)] if with_values else []),
            ),
        ),
    )


def _i1(e, b, depth=BODY_HOST):
    """The boolean constant `b` in a dependency body."""
    return e.mb.as_(e.b(b), up(e, e.v("i1"), depth))


def _found(e, fx, depth=BODY_HOST):
    """Whether the index option `fx` (`find`'s result) is some."""
    return e.match_of(
        fx,
        "_",
        None,
        e.p("some", _i1(e, True, depth)),
        e.p("none", _i1(e, False, depth)),
    )


def _find_body(e, tg, lay):
    """find(t, key) -> option(i32): the index of `key` when present."""
    h = e.v("t")
    none = e.mb.return_to("f", _dep_call(e, "idx_none", BODY_HOST))
    return e.mb.labeled(
        "f",
        e.seq(
            e.if_only(e.eq(_i32_cell(e, h, lay.cap), e.n(0)), none),
            _probe(
                e,
                tg,
                lay,
                h,
                e.v("key"),
                BODY_MOD,
                lambda idx: e.mb.return_to(
                    "f", _dep_call(e, "idx_some", BODY_HOST, idx)
                ),
                lambda idx: none,
            ),
            none,
        ),
    )


def _insert_fn_body(e, tg, lay):
    """insert(t, key): inserts `key` (known absent), growing first when needed; yields its index."""
    h = e.v("t")

    def rehash():
        return e.call(up(e, e.v("rehash"), BODY_HOST), h)

    return e.mb.labeled(
        "i",
        e.seq(
            e.if_only(e.eq(_i32_cell(e, h, lay.cap), e.n(0)), rehash()),
            e.if_only(
                e.mb.operator_gt(
                    e.mb.operator_mul(
                        e.mb.operator_add(
                            e.mb.operator_add(
                                _i32_cell(e, h, lay.len), _i32_cell(e, h, lay.tombs)
                            ),
                            e.n(1),
                        ),
                        e.n(4),
                    ),
                    e.mb.operator_mul(_i32_cell(e, h, lay.cap), e.n(3)),
                ),
                rehash(),
            ),
            e.mb.return_to("i", _insert_body(e, tg, lay, h, e.v("key"), BODY_MOD)),
        ),
    )


def _remove_body(e, tg, lay, with_values):
    """remove(t, key) -> i1: removes `key` (destroying its value when values have a destructor); whether it was
    present."""
    h = e.v("t")

    def body(drops):
        return e.mb.labeled(
            "r",
            e.seq(
                e.if_only(
                    e.eq(_i32_cell(e, h, lay.cap), e.n(0)),
                    e.mb.return_to("r", _i1(e, False)),
                ),
                _probe(
                    e,
                    tg,
                    lay,
                    h,
                    e.v("key"),
                    BODY_MOD,
                    lambda idx: e.seq(
                        _drop_value_at(e, lay, h, idx) if drops else e.seq(),
                        e.mb.set(
                            e.mb.field(
                                _typed(e, _ptr_cell(e, h, lay.states), "pu8"), idx
                            ),
                            e.n(REMOVED),
                        ),
                        e.mb.set(
                            _i32_cell(e, h, lay.len),
                            e.mb.operator_sub(_i32_cell(e, h, lay.len), e.n(1)),
                        ),
                        e.mb.set(
                            _i32_cell(e, h, lay.tombs),
                            e.mb.operator_add(_i32_cell(e, h, lay.tombs), e.n(1)),
                        ),
                        e.mb.return_to("r", _i1(e, True)),
                    ),
                    lambda idx: e.mb.return_to("r", _i1(e, False)),
                ),
                e.mb.return_to("r", _i1(e, False)),
            ),
        )

    if not with_values:
        return e.stage(body(False))
    return e.stage(
        e.if_else(up(e, e.v("value_drops"), BODY_HOST), body(True), body(False))
    )


def _clear_body(e, tg, lay, with_values):
    """clear(t): empties the table, destroying the values when they have a destructor."""
    h = e.v("t")

    def drop_all():
        return e.seq(
            e.let("__i", _i32(e, 0)),
            e.let("states", _typed(e, _ptr_cell(e, h, lay.states), "pu8")),
            e.mb.labeled(
                "dr",
                e.foreach(
                    tg.loop(e, BODY_MOD),
                    "_",
                    e.seq(
                        e.if_only(
                            e.not_(
                                e.mb.operator_lt(e.v("__i"), _i32_cell(e, h, lay.cap))
                            ),
                            e.mb.return_label("dr"),
                        ),
                        e.if_only(
                            e.eq(e.mb.field(e.v("states"), e.v("__i")), e.n(FULL)),
                            _drop_value_at(e, lay, h, e.v("__i")),
                        ),
                        e.mb.set(e.v("__i"), e.mb.operator_add(e.v("__i"), e.n(1))),
                    ),
                ),
            ),
        )

    def body(drops):
        return e.if_only(
            e.not_(e.eq(_i32_cell(e, h, lay.cap), e.n(0))),
            e.seq(
                drop_all() if drops else e.seq(),
                tg.mem_fill(
                    e, _ptr_cell(e, h, lay.states), _i32_cell(e, h, lay.cap), BODY_MOD
                ),
                e.mb.set(_i32_cell(e, h, lay.len), e.n(0)),
                e.mb.set(_i32_cell(e, h, lay.tombs), e.n(0)),
            ),
        )

    if not with_values:
        return e.stage(body(False))
    return e.stage(
        e.if_else(up(e, e.v("value_drops"), BODY_HOST), body(True), body(False))
    )


def _free_body(e, tg, lay, with_values):
    """free(t): destroys the values (through `clear`), frees the arrays and the header."""
    h = e.v("t")
    return e.seq(
        _dep_call(e, "clear", BODY_HOST, h),
        e.if_only(
            e.not_(e.eq(_i32_cell(e, h, lay.cap), e.n(0))),
            _free_arrays(e, tg, lay, with_values, h),
        ),
        tg.free(e, h, BODY_MOD),
    )


def _new_body(e, tg, lay):
    return e.seq(
        e.let("h", tg.malloc(e, e.n(HEADER), BODY_MOD)),
        e.mb.set(_i32_cell(e, e.v("h"), lay.len), e.n(0)),
        e.mb.set(_i32_cell(e, e.v("h"), lay.cap), e.n(0)),
        e.mb.set(_i32_cell(e, e.v("h"), lay.tombs), e.n(0)),
        e.ret(e.v("h")),
    )


def _dep_call(e, name, dh, *args):
    """A call of the dependency `name` (a local `dh` stages up) in a dependency body."""
    return e.call(up(e, e.v(name), dh), args[0] if len(args) == 1 else e.tup(*args))


def _has_body(e, tg, lay):
    """has(t, key) -> i1: whether `key` is present."""
    return e.seq(
        e.ret(_found(e, _dep_call(e, "find", BODY_HOST, e.v("t"), e.v("key"))))
    )


def _put_body(e, tg, lay):
    """put(t, key, value): stores `value` under `key`, inserting it when absent. A value with a destructor is taken
    out of its parameter (`forget` marks the binding moved: the table owns it now) and the value it replaces is
    destroyed."""

    def body(drops):
        return e.seq(
            e.let("fx", _dep_call(e, "find", BODY_HOST, e.v("t"), e.v("key"))),
            e.let(
                "idx",
                e.match_of(
                    e.v("fx"),
                    "p",
                    None,
                    e.p("some", e.v("p")),
                    e.p(
                        "none", _dep_call(e, "insert", BODY_HOST, e.v("t"), e.v("key"))
                    ),
                ),
            ),
            (
                e.if_only(
                    _found(e, e.v("fx")), _drop_value_at(e, lay, e.v("t"), e.v("idx"))
                )
                if drops
                else e.seq()
            ),
            e.mb.set(
                e.mb.field(
                    _typed(e, _ptr_cell(e, e.v("t"), lay.vals), "pvalue"), e.v("idx")
                ),
                (
                    e.call(e.fld(e.v("value"), "forget"), e.tup())
                    if drops
                    else e.v("value")
                ),
            ),
        )

    # The variant is chosen inside the staged body by the constant condition (one staged body).
    return e.stage(
        e.if_else(up(e, e.v("value_drops"), BODY_HOST), body(True), body(False))
    )


def _drop_value_at(e, lay, h, idx):
    """A statement destroying the value in slot `idx` (values with a destructor): taken as an owned value into a
    binding whose drop destroys it."""
    return e.seq(
        e.let(
            "__o",
            e.mb.as_(
                e.mb.field(_typed(e, _ptr_cell(e, h, lay.vals), "pvalue"), idx),
                up(e, e.v("value_own"), BODY_HOST),
            ),
        )
    )


def _add_body(e, tg, lay):
    """add(t, key): inserts `key` when absent."""
    return e.if_only(
        e.not_(_found(e, _dep_call(e, "find", BODY_HOST, e.v("t"), e.v("key")))),
        e.seq(e.let("__i", _dep_call(e, "insert", BODY_HOST, e.v("t"), e.v("key")))),
    )


def _remove_key_body(e, tg, lay):
    """remove_key(t, key) -> i1: the method's function over `remove`."""
    return e.seq(e.ret(_dep_call(e, "remove", BODY_HOST, e.v("t"), e.v("key"))))


def _get_body(e, tg, lay, dm, dh):
    """get(t, key) -> option: `some` of the value's place (a borrow when values have a destructor), or `none`.
    Staged `dm` below the module and `dh` below the setup's locals, where the option type and constructor exist.
    """

    def opt(tag, ptr):
        return _dep_call(
            e, "opt_of", dh, e.mb.as_(e.n(tag), up(e, e.v("i32"), dh)), ptr
        )

    return e.seq(
        e.ret(
            e.match_of(
                _dep_call(e, "find", dh, e.v("t"), e.v("key")),
                "p",
                None,
                e.p(
                    "some",
                    opt(
                        1,
                        conv(
                            e,
                            up(e, e.v("ptr_cast"), dh),
                            tg.elem_ptr(
                                e,
                                _ptr_cell(e, e.v("t"), lay.vals),
                                e.v("p"),
                                up(e, e.v("pvalue"), dh),
                            ),
                            up(e, e.v("pvref"), dh),
                        ),
                    ),
                ),
                e.p(
                    "none",
                    opt(
                        0,
                        conv(
                            e,
                            up(e, e.v("ptr_cast"), dh),
                            tg.null(e, dm),
                            up(e, e.v("pvref"), dh),
                        ),
                    ),
                ),
            )
        ),
    )


# The dependencies whose body maker makes the staged body itself (choosing between variants on the host).
STAGED = {"remove", "clear", "m_put"}


# The function types made in the const function's host body (over the key and value types); the others are module
# values.
HOST_FN_TYPES = ["find_t", "index_t", "has_t", "put_t", "add_t"]


def _deps(e, tg, lay, with_values, out):
    """In the const function's host body: the table's dependencies (constants from here on), the internal ones and
    the methods' but `get`, which the setup defines over the option type."""
    deps = [
        ("rehash", "rehash", "rehash_t", ("t",), _rehash_body(e, tg, lay, with_values)),
        ("find", "find", "find_t", ("t", "key"), _find_body(e, tg, lay)),
        ("insert", "insert", "index_t", ("t", "key"), _insert_fn_body(e, tg, lay)),
        (
            "remove",
            "remove",
            "has_t",
            ("t", "key"),
            _remove_body(e, tg, lay, with_values),
        ),
        ("clear", "clear", "rehash_t", ("t",), _clear_body(e, tg, lay, with_values)),
        ("free_table", "free", "free_t", ("t",), _free_body(e, tg, lay, with_values)),
        ("new", "new", "new_t", (), _new_body(e, tg, lay)),
        ("m_has", "has", "has_t", ("t", "key"), _has_body(e, tg, lay)),
        ("m_remove", "remove_key", "has_t", ("t", "key"), _remove_key_body(e, tg, lay)),
    ]
    if with_values:
        deps.append(
            ("m_put", "put", "put_t", ("t", "key", "value"), _put_body(e, tg, lay))
        )
    else:
        deps.append(("m_add", "add", "add_t", ("t", "key"), _add_body(e, tg, lay)))
    for fn, suffix, fn_t, params, fbody in deps:
        ty_ = e.v(fn_t) if fn_t in HOST_FN_TYPES else e.lower(e.v(fn_t))
        out.append(
            e.let(
                fn,
                func_dep(
                    e,
                    e.lower(e.fld(e.v("lib"), "h_func_dep")),
                    e.cat(e.v("name"), e.s("_" + suffix)),
                    params,
                    ty_,
                    fbody if fn in STAGED else e.stage(fbody),
                ),
            )
        )


# The largest byte size the 32-bit size arithmetic handles.
MAX_BYTES = 2147483647


def _fields(with_values):
    return (
        [
            "floor",
            "key",
            "pv",
            "pi32",
            "ppv",
            "pu8",
            "pkey",
            "pvalue",
            "value_size",
            "ro_i32",
        ]
        + DEPS
        + _method_deps(with_values)
    )


def _setup(e, tg, lay, with_values, out):
    """In the const function's host body: the table types over the dependencies, for maps the `get` dependency over
    the option type of the value places (option.type run in the caller's context); the result constant.
    """
    label = "map.type" if with_values else "set.type"
    # The places' type: read-only, so a user cannot desynchronize the length and capacity.
    out += tm.macro_type(
        e, label, e.fld(e.v("readonly"), "type"), e.lower(e.v("i32")), "ro_i32"
    )
    if with_values:
        out += tm.macro_types(
            e,
            label,
            e.fld(e.v("option"), "type"),
            e.lower(e.v("pvref")),
            "opt",
            ["type"],
            ["of"],
        )
        out.append(e.let("opt_t", e.v("opt_type")))
        out.append(
            e.let(
                "m_get",
                func_dep(
                    e,
                    e.lower(e.fld(e.v("lib"), "h_func_dep")),
                    e.cat(e.v("name"), e.s("_get")),
                    ("t", "key"),
                    fn_type_of(
                        e, e.lower(e.v("lib")), [e.v("pv"), e.v("key")], e.v("opt_t")
                    ),
                    e.stage(_get_body(e, tg, lay, BODY_MOD, BODY_HOST)),
                ),
            )
        )
    fields = [p(k, e.v(k)) for k in _fields(with_values)]
    out.append(
        e.let(
            "raw",
            e.mb.as_(
                e.call(e.lower(e.fld(e.v("ht"), "new")), e.rec(*fields)),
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
                        e.stage(e.call(e.lower(e.v("free_table")), e.v("self"))),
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


def _ht(e, x, tg, lay, with_values):
    """The unowned table handle type: a pointer carrying the key (and value) types, its places and its method
    dependencies."""
    # The dependencies (`DEPS`, the method dependencies `m_*`) are lowering wrappers.
    fields = [
        p(
            k,
            (
                int_t(e)
                if k == "value_size"
                else (
                    e.fld(e.v("destructor"), "floor_t")
                    if k == "floor"
                    else e.mb.eval_value() if k in DEPS or k.startswith("m_") else ty(e)
                )
            ),
        )
        for k in _fields(with_values)
    ]
    methods = _methods(with_values)
    label = "map" if with_values else "set"
    places = {
        "len": lambda self_as: e.mb.as_(
            e.mb.field(self_as("pi32"), e.n(lay.len)), e.lower(in_(e, "ro_i32"))
        ),
        "cap": lambda self_as: e.mb.as_(
            e.mb.field(self_as("pi32"), e.n(lay.cap)), e.lower(in_(e, "ro_i32"))
        ),
    }
    handle_type(
        e,
        x,
        "ht",
        "ht_m",
        label,
        fields,
        places,
        methods,
        under="pv",
        desc_expr=e.cat(e.s(label + "("), ty_desc(e, in_(e, "key")), e.s(")")),
        identity="key",
        ptr_cast=e.lower(e.v("ptr_cast")),
        kinds={m: KINDS[m] for m in methods},
        extra_dispatch=[levels_dispatch(e)],
    )
    levels_impl(e, x, "ht")

    def dep(kind):
        return e.lower(e.v("clear" if kind == "clear" else "m_" + kind))

    def part(i):
        return graft(e, e.call_m(e.v("parts"), "get", e.int_of(i)))

    def method_body(kind):
        if kind == "clear":
            return e.call(dep(kind), self_v(e))
        if kind == "put":
            return e.call(dep(kind), e.tup(self_v(e), part(0), part(1)))
        return e.call(dep(kind), e.tup(self_v(e), graft(e, a(e, "argument"))))

    method_prelude = (
        {
            "put": tuple_elements(
                e,
                label + ".put: argument must be a tuple of 2",
                a(e, "argument"),
                "parts",
                2,
            )
        }
        if with_values
        else {}
    )
    handle_methods(
        e, x, "ht", "ht_m", fields, methods, method_body, method_prelude=method_prelude
    )


def module(e, kind, with_values):
    tg = _Target(kind)
    lay = _Layout(tg)
    label = "map" if with_values else "set"
    x = []
    tg.imports(e, x)
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    x.append(e.let("lifetimes", e.import_local("lifetimes", lifetimes.FILE)))
    x.append(e.let("readonly", e.import_local("readonly", readonly.FILE)))
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    x.append(e.let("i32", e.fld(e.v("lib"), "i32")))
    x.append(e.let("i1", e.fld(e.v("lib"), "i1")))
    x.append(e.let("i64", e.fld(e.v("lib"), "i64")))
    x.append(e.let("void", e.fld(e.v("lib"), "void")))
    x.append(e.let("pv", e.call(e.fld(e.v("lib"), "ptr"), e.v("void"))))
    if kind != WASM:
        # The null pointer declaration (lowered into dependency bodies).
        x.append(
            e.let(
                "null_pv",
                e.call(
                    e.fld(e.v("lib"), "ref_fn"),
                    e.rec(p("ref", e.s("null")), p("ty", e.v("pv"))),
                ),
            )
        )
    x.append(e.let("pi32", e.call(e.fld(e.v("lib"), "ptr"), e.v("i32"))))
    x.append(e.let("ppv", e.call(e.fld(e.v("lib"), "ptr"), e.v("pv"))))
    x.append(e.let("pu8", e.call(e.fld(e.v("lib"), "ptr"), e.fld(e.v("lib"), "u8"))))
    for name in ["ptr_cast", "ptr_to_int"]:
        x.append(e.let(name, e.fld(e.v("lib"), name)))
    for name, params, ret in [
        ("rehash_t", ["pv"], "void"),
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
    _ht(e, x, tg, lay, with_values)
    full = label + ".type"
    parts = [
        e.let("argv", a(e, "argument")),
        e.if_only(
            e.not_(cve_has(e, e.v("argv"))),
            ret_m(e, err_cve(e, loc(e), full + ": argument has no value")),
        ),
    ]
    if with_values:
        parts.extend(
            tuple_elements(
                e, full + ": argument must be a tuple of 2", e.v("argv"), "parts", 2
            )
        )
        parts.extend(
            const_type_arg(e, full, e.call_m(e.v("parts"), "get", e.int_of(0)), "key")
        )
        parts.extend(
            const_type_arg(e, full, e.call_m(e.v("parts"), "get", e.int_of(1)), "value")
        )
        parts.append(
            refuse_borrow_part(
                e, full, e.s("the value type"), e.v("value"), fail_ret(e)
            )
        )
        parts.append(
            e.let(
                "floor",
                floor_join(
                    e,
                    floor_join(e, floor_none(e), e.v("key"), cve_t(e)),
                    e.v("value"),
                    cve_t(e),
                ),
            )
        )
        # Values with a destructor are stored as their under type (`value_raw`); `get` hands out borrows
        # (`value_ref`); `remove`, `put` and `clear` destroy them through the adopting type (`value_own`).
        parts.append(
            e.let(
                "value_drops",
                has_b(e, xx(e), e.v("value"), e.mb.eval_aspect_drop_dynamic()),
            )
        )
        parts.append(e.let("owned_m", e.lower(e.fld(e.v("destructor"), "owned_m"))))
        parts.append(
            e.let(
                "value_raw",
                e.if_else(
                    e.v("value_drops"),
                    bim0(
                        e,
                        e.v("owned_m"),
                        "under",
                        e.fld(lookup(e, xx(e), e.v("value"), e.v("owned_m")), "value"),
                    ),
                    e.v("value"),
                ),
            )
        )
        parts.append(
            e.let(
                "value_ref",
                e.if_else(
                    e.v("value_drops"),
                    e.call(
                        e.lower(e.fld(e.v("lifetimes"), "mut")),
                        e.rec(
                            p("xx", xx(e)), p("loc", loc(e)), p("type", e.v("value"))
                        ),
                    ),
                    e.v("value"),
                ),
            )
        )
        parts.append(
            e.let(
                "value_own",
                e.if_else(
                    e.v("value_drops"),
                    e.call(e.lower(e.fld(e.v("destructor"), "adopt")), e.v("value")),
                    e.v("value"),
                ),
            )
        )
        parts.extend(size_of(e, full, e.v("value"), "value_size"))
        parts.append(
            e.let(
                "max_cap_v", e.mb.operator_div(e.int_of(MAX_BYTES), e.v("value_size"))
            )
        )
    else:
        parts.extend(const_type_arg(e, full, e.v("argv"), "key"))
        parts.append(e.let("floor", floor_join(e, floor_none(e), e.v("key"), cve_t(e))))
        parts.append(e.let("value_size", e.int_of(0)))
    parts.append(
        refuse_borrow_part(e, full, e.s("the key type"), e.v("key"), fail_ret(e))
    )
    parts.extend(size_of(e, full, e.v("key"), "key_size"))
    parts.append(
        e.if_only(
            has_b(e, xx(e), e.v("key"), e.mb.eval_aspect_drop_dynamic()),
            ret_m(
                e,
                err_cve(
                    e,
                    loc(e),
                    e.cat(
                        e.s(full + ": key type "),
                        ty_desc(e, e.v("key")),
                        e.s(" has a destructor; keys are plain"),
                    ),
                ),
            ),
        )
    )
    # The largest capacities whose array byte sizes the 32-bit size arithmetic handles.
    parts.append(
        e.let("max_cap_k", e.mb.operator_div(e.int_of(MAX_BYTES), e.v("key_size")))
    )
    for iface, what in [("hash_i", "hash"), ("eq_i", "eq")]:
        parts.append(
            e.if_only(
                e.not_(
                    has_b(e, xx(e), e.v("key"), e.lower(e.fld(e.v("values"), iface)))
                ),
                ret_m(
                    e,
                    err_cve(
                        e,
                        loc(e),
                        e.cat(
                            e.s(full + ": key type "),
                            ty_desc(e, e.v("key")),
                            e.s(" has no " + what + " aspect"),
                        ),
                    ),
                ),
            )
        )
    name_parts = [e.s(label + "_"), ident_of(e, ty_desc(e, e.v("key")))]
    if with_values:
        name_parts += [e.s("_"), ident_of(e, ty_desc(e, e.v("value")))]
    parts.append(e.let("name", e.cat(*name_parts)))
    # Host copies of the module types: the dependency bodies find every type one lower up.
    for tname in [
        "i32",
        "i1",
        "pv",
        "pi32",
        "ppv",
        "pu8",
        "void",
        "ptr_cast",
        "ptr_to_int",
    ]:
        parts.append(e.let(tname, e.lower(e.v(tname))))
    parts.append(e.let("pkey", e.call(e.lower(e.fld(e.v("lib"), "h_ptr")), e.v("key"))))
    if with_values:
        parts.append(
            e.let(
                "pvalue", e.call(e.lower(e.fld(e.v("lib"), "h_ptr")), e.v("value_raw"))
            )
        )
        parts.append(
            e.let(
                "pvref", e.call(e.lower(e.fld(e.v("lib"), "h_ptr")), e.v("value_ref"))
            )
        )
    else:
        parts.append(e.let("pvalue", e.v("pv")))

    def fn_t(params, ret):
        return e.call(
            e.lower(e.fld(e.v("lib"), "h_fn")),
            e.rec(p("params", e.list_new(e.mb.eval_type(), *params)), p("ret", ret)),
        )

    # find's result: the index when the key is present
    parts += tm.macro_types(
        e,
        full,
        e.fld(e.v("option"), "type"),
        e.lower(e.v("i32")),
        "idx",
        ["type"],
        ["some", "none"],
    )
    parts.append(e.let("find_t", fn_t([e.v("pv"), e.v("key")], e.v("idx_type"))))
    parts.append(e.let("index_t", fn_t([e.v("pv"), e.v("key")], e.v("i32"))))
    parts.append(e.let("has_t", fn_t([e.v("pv"), e.v("key")], e.v("i1"))))
    if with_values:
        parts.append(
            e.let("put_t", fn_t([e.v("pv"), e.v("key"), e.v("value")], e.v("void")))
        )
    else:
        parts.append(e.let("add_t", fn_t([e.v("pv"), e.v("key")], e.v("void"))))
    _deps(e, tg, lay, with_values, parts)
    _setup(e, tg, lay, with_values, parts)
    const_fn(
        e,
        x,
        "ht_b",
        full,
        body(e, *parts),
        result=owned_result(("raw", "type"), ("new", "wrapper")),
        arg=("tuple", "type", ty(e)) if with_values else "type",
    )
    x.append(e.finish(e.v("d")))
    x.append(e.ret(e.rec(p("type", e.fld(e.v("ht_b"), "func")))))

    return x
