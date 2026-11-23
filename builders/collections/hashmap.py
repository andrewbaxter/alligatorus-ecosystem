"""map-llvm.atz / set-llvm.atz: open-addressing hash tables, from one builder.

`map.type((key, value))` and `set.type(key)` yield `{type, ref, mut, new}` for constant key (and value) types
(`new()` is an owned empty table, destructor.atz: the only way a table is made). The key type
must have values.atz's `size`, `hash` and `eq` aspects; the value type its `size`.

A table is a pointer to a header: keys pointer, values pointer (maps), states pointer (one byte per slot: 0 empty,
1 full, 2 removed), then `len`, `cap` and `tombs` as `usize` (the triple's; every header cell is pointer-sized).
Capacity is a power of two; probing is linear; the table rehashes to twice its capacity when full plus removed slots
reach three quarters.

On a table value: `len` and `cap` are read-only places (readonly.atz); `has(k)` → i1, `remove(k)` → i1 (whether it was
present), `clear()`; values are stored as themselves and handled through their type's element aspect (values.atz's
`elem_i`: a type without it is a plain place): `put` puts the value (moving it: an owned temporary or binding),
`get`'s pointer gives the value's in-place use (an owned type's is a mutable borrow), and `remove`, an overwriting
`put`, `clear` and the owned table's drop take a value that drops out and drop it. A key that drops is stored as itself
the same way: `add` and `put` move it in (`put` over a present key drops the key passed), the lookups (`has`, `get`,
`remove`) take a shared borrow of the key type (`ref(key)`, destructor.atz; a plain key is taken as itself), the
hash and equality read the stored keys through borrows (values.atz's `plain_i`), and `remove`, `clear`, a rehash's
moves and the owned table's drop take the key out and drop it;
maps also have `get(k)` → option of the value's pointer (option.atz; `some` when present: a pointer handle whose
`at(0)` is the value's in-place use) and `put(k, v)`; sets have `add(k)`. Each method is a call of its own function
(`<name>_has`, `_get`, `_put`, `_add`, `_remove_key`, `_clear`) over the `<name>_find`, `_insert`, `_remove`, `_rehash`,
`_free` and `_new` functions; all are dependencies (`func_dep`): a module gets each when its code first uses it. Memory
comes from libc; an allocation that fails traps, as does a capacity whose array byte size no longer fits `usize`.
"""

from .. import target_mb as tm

from ..memory import destructor, readonly
from ..core import errs, values
from ..eco_mb import entry
from ..memory.destructor import (
    refuse_borrow_part,
    floor_none,
    floor_join,
    levels_dispatch,
    levels_impl,
)
from ..target_mb import (
    bool_type,
    bind_value_aspects,
    construct,
    staged_in,
    unwrap_code_value_method,
    drop_aspect,
    TargetLlvm,
    tuple_elements,
    owner_result,
    function_type_of,
    function_dependency,
    argument,
    body,
    const_function,
    convert,
    code_value_has_value,
    code_value_type,
    error_code_value,
    fail_return,
    graft,
    handle_methods,
    handle_type,
    has_aspect_type,
    identifier_of,
    inner_field,
    int_type,
    loc,
    return_method,
    self_value,
    eval_type,
    type_description,
    lower_times,
    xx,
)
from .vec import const_type_argument, size_of

FILES = {True: "map-llvm.atz", False: "set-llvm.atz"}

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


class _Target(TargetLlvm):
    """hashmap's target: the null reference as a module let, byte offsets."""

    def imports(self, builder, out):
        super().imports(builder, out, heap=True, libs=("option",))

    def null(self, builder, depth):
        """The null pointer, in a dependency body."""
        return super().null(builder, depth, "null_pv")

    def byte_ptr(self, builder, base, offset, ptr_type):
        """`base` plus `offset` bytes, as `ptr_type` (the byte-pointer type is a host local)."""
        return convert(
            builder,
            builder.lower(builder.use("ptr_cast")),
            builder.module_builder.operator_add(
                convert(builder, builder.lower(builder.use("ptr_cast")), base, builder.lower(builder.use("pu8"))),
                builder.number(offset),
            ),
            ptr_type,
        )


class _Layout:
    """Header cell indices: every cell is pointer-sized; the pointer cells precede the `usize` cells."""

    def __init__(self):
        self.keys = 0
        self.vals = 1
        self.states = 2
        self.len = 3
        self.cap = 4
        self.tombs = 5
        self.count = 6


# Types are always bound one stage above a body: as host locals of the const function for the dependency bodies,
# and as host locals of the method for the inline methods.


def _as_pv(builder, ptr, depth):
    """A typed array pointer (`pkey`, `pu8`, `pvalue`) as `pv`, what the heap frees."""
    return convert(
        builder,
        lower_times(builder, builder.use("ptr_cast"), depth),
        ptr,
        lower_times(builder, builder.use("pv"), depth),
    )


def _ptr_cell(builder, h, index):
    return tm.pointer_at(
        builder,
        convert(
            builder,
            builder.lower(builder.use("ptr_cast")),
            builder.module_builder.as_(h, builder.lower(builder.use("pv"))),
            builder.lower(builder.use("ppv")),
        ),
        builder.number(index),
    )


def _size_cell(builder, h, index):
    return tm.pointer_at(
        builder,
        convert(
            builder,
            builder.lower(builder.use("ptr_cast")),
            builder.module_builder.as_(h, builder.lower(builder.use("pv"))),
            builder.lower(builder.use("pusize")),
        ),
        builder.number(index),
    )


def _typed(builder, ptr_expr, type_name):
    return convert(builder, builder.lower(builder.use("ptr_cast")), ptr_expr, builder.lower(builder.use(type_name)))


def _usize(builder, n):
    return builder.module_builder.as_(builder.number(n), builder.lower(builder.use("usize")))


def _hash(builder, key, depth):
    """The key's 32-bit hash through values.atz (the key type's hash aspect)."""
    return builder.call(lower_times(builder, builder.field(builder.use("values"), "hash"), depth), key)


def _slot_of(builder, key, depth):
    """The key's hash as a slot index (`usize`, to mask with the capacity): the 32-bit hash wrapped."""
    return builder.call(builder.field(_hash(builder, key, depth), "wrap"), builder.lower(builder.use("usize")))


def _eq(builder, k1, k2, depth):
    """Whether two keys are equal (the target's native comparison), through values.atz."""
    return builder.call(lower_times(builder, builder.field(builder.use("values"), "eq"), depth), builder.tuple(k1, k2))


def _probe(builder, tg, lay, h, key, depth, on_found, on_empty, label=None):
    """Linear probing from the key's hash. `on_found(idx)` and `on_empty(idx)` are the bodies run (inside the loop,
    so they must leave it with a return) when a full slot with an equal key, or an empty slot, is reached. With
    `label`, the loop sits in a block of that name."""
    loop = builder.foreach(
        tg.loop(builder, depth),
        "_",
        builder.sequence(
            builder.let("st", tm.pointer_at(builder, builder.use("states"), builder.use("idx"))),
            builder.if_only(builder.equal(builder.use("st"), builder.number(EMPTY)), on_empty(builder.use("idx"))),
            builder.if_only(
                builder.equal(builder.use("st"), builder.number(FULL)),
                builder.if_only(
                    _eq(builder, tm.pointer_at(builder, builder.use("keys"), builder.use("idx")), key, depth),
                    on_found(builder.use("idx")),
                ),
            ),
            builder.module_builder.set(
                builder.use("idx"),
                builder.module_builder.operator_and(
                    builder.module_builder.operator_add(builder.use("idx"), builder.number(1)), builder.use("mask")
                ),
            ),
        ),
    )
    return builder.sequence(
        builder.let("mask", builder.module_builder.operator_sub(_size_cell(builder, h, lay.cap), builder.number(1))),
        builder.let("idx", builder.module_builder.operator_and(_slot_of(builder, key, depth), builder.use("mask"))),
        builder.let("keys", _typed(builder, _ptr_cell(builder, h, lay.keys), "pkey")),
        builder.let("states", _typed(builder, _ptr_cell(builder, h, lay.states), "pu8")),
        builder.module_builder.labeled(label, loop) if label else loop,
    )


def _insert_body(builder, tg, lay, h, key, depth, key_drops):
    """Inserts `key` (fresh in the table; a key that drops moves in) at the first empty or removed slot; yields its
    index. The slot is found first (the probe loop yields it), then the key is stored once: a key that drops moves
    on every path."""
    return builder.module_builder.labeled(
        "ins",
        builder.sequence(
            builder.let(
                "mask", builder.module_builder.operator_sub(_size_cell(builder, h, lay.cap), builder.number(1))
            ),
            builder.let("idx", builder.module_builder.operator_and(_slot_of(builder, key, depth), builder.use("mask"))),
            builder.let("keys", _typed(builder, _ptr_cell(builder, h, lay.keys), "pkey")),
            builder.let("states", _typed(builder, _ptr_cell(builder, h, lay.states), "pu8")),
            builder.let(
                "slot",
                builder.module_builder.labeled(
                    "slot",
                    builder.sequence(
                        builder.foreach(
                            tg.loop(builder, depth),
                            "_",
                            builder.sequence(
                                builder.let("st", tm.pointer_at(builder, builder.use("states"), builder.use("idx"))),
                                builder.if_only(
                                    builder.not_(builder.equal(builder.use("st"), builder.number(FULL))),
                                    builder.sequence(
                                        builder.if_only(
                                            builder.equal(builder.use("st"), builder.number(REMOVED)),
                                            builder.module_builder.set(
                                                _size_cell(builder, h, lay.tombs),
                                                builder.module_builder.operator_sub(
                                                    _size_cell(builder, h, lay.tombs), builder.number(1)
                                                ),
                                            ),
                                        ),
                                        builder.module_builder.return_to("slot", builder.use("idx")),
                                    ),
                                ),
                                builder.module_builder.set(
                                    builder.use("idx"),
                                    builder.module_builder.operator_and(
                                        builder.module_builder.operator_add(builder.use("idx"), builder.number(1)),
                                        builder.use("mask"),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            builder.module_builder.set(
                tm.pointer_at(builder, builder.use("states"), builder.use("slot")), builder.number(FULL)
            ),
            (
                _put(builder, tm.pointer_at(builder, builder.use("keys"), builder.use("slot")), key)
                if key_drops
                else builder.module_builder.set(tm.pointer_at(builder, builder.use("keys"), builder.use("slot")), key)
            ),
            builder.module_builder.set(
                _size_cell(builder, h, lay.len),
                builder.module_builder.operator_add(_size_cell(builder, h, lay.len), builder.number(1)),
            ),
            builder.module_builder.return_to("ins", builder.use("slot")),
        ),
    )


def _cap_check(builder, tg, cap, size_name):
    """A trap when `cap` slots of the host local `size_name` bytes each pass the largest size (`usize`'s)."""
    d = BODY_MOD
    limit = builder.module_builder.operator_div(
        tg.size_max(builder, d), tg.size(builder, lower_times(builder, builder.use(size_name), BODY_HOST), d)
    )
    return builder.if_only(builder.module_builder.operator_gt(cap, limit), tg.trap(builder, d))


def _alloc_arrays(builder, tg, lay, with_values, h, cap):
    """Allocates zeroed arrays for `cap` slots into the header `h` and sets cap, len and tombs."""
    d = BODY_MOD
    out = [
        # The array byte sizes must fit `usize`: a capacity past the largest size over the element size traps.
        _cap_check(builder, tg, cap, "key_size"),
        builder.module_builder.set(
            _ptr_cell(builder, h, lay.keys),
            tg.malloc(
                builder,
                builder.module_builder.operator_mul(cap, lower_times(builder, builder.use("key_size"), BODY_HOST)),
                d,
            ),
        ),
        builder.module_builder.set(_ptr_cell(builder, h, lay.states), tg.malloc(builder, cap, d)),
        tg.mem_fill(builder, _ptr_cell(builder, h, lay.states), cap, d),
        builder.module_builder.set(_size_cell(builder, h, lay.cap), cap),
        builder.module_builder.set(_size_cell(builder, h, lay.len), builder.number(0)),
        builder.module_builder.set(_size_cell(builder, h, lay.tombs), builder.number(0)),
    ]
    if with_values:
        out.insert(
            2,
            builder.module_builder.set(
                _ptr_cell(builder, h, lay.vals),
                tg.malloc(
                    builder,
                    builder.module_builder.operator_mul(
                        cap, lower_times(builder, builder.use("value_size"), BODY_HOST)
                    ),
                    d,
                ),
            ),
        )
        out.insert(
            1,
            _cap_check(builder, tg, cap, "value_size"),
        )
    return builder.sequence(*out)


def _free_arrays(builder, tg, lay, with_values, h):
    d = BODY_MOD
    out = [
        tg.free(builder, _ptr_cell(builder, h, lay.keys), d),
        tg.free(builder, _ptr_cell(builder, h, lay.states), d),
    ]
    if with_values:
        out.append(tg.free(builder, _ptr_cell(builder, h, lay.vals), d))
    return builder.sequence(*out)


def _put(builder, place, value):
    """In a dependency body: values.atz's `elem_put((place, value))`, the value moved into the empty `place`."""
    return builder.call(
        lower_times(builder, builder.field(builder.use("values"), "elem_put"), BODY_MOD), builder.tuple(place, value)
    )


def _take(builder, place):
    """In a dependency body: values.atz's `elem_take(place)`, the value moved out of `place`."""
    return builder.call(lower_times(builder, builder.field(builder.use("values"), "elem_take"), BODY_MOD), place)


def _rehash_body(builder, tg, lay, with_values):
    """rehash(t): moves every full slot into arrays of twice the capacity (the staged body chosen by whether the
    keys drop: a key that drops is taken out of the old array into a binding and moved into its new slot)."""
    return builder.stage(
        builder.if_else(
            lower_times(builder, builder.use("key_drops"), BODY_HOST),
            _rehash_variant(builder, tg, lay, with_values, True),
            _rehash_variant(builder, tg, lay, with_values, False),
        )
    )


def _rehash_variant(builder, tg, lay, with_values, key_drops):
    d = BODY_MOD
    h = builder.use("t")
    copy_value = []
    if with_values:
        # the value moves to its new slot (taken out of the old array, put into the new one's empty slot)
        copy_value = [
            _put(
                builder,
                tm.pointer_at(builder, _typed(builder, _ptr_cell(builder, h, lay.vals), "pvalue"), builder.use("ni")),
                _take(builder, tm.pointer_at(builder, builder.use("ovals"), builder.use("i"))),
            )
        ]
    return builder.sequence(
        builder.let("ocap", _size_cell(builder, h, lay.cap)),
        builder.let("okeys", _typed(builder, _ptr_cell(builder, h, lay.keys), "pkey")),
        builder.let("ostates", _typed(builder, _ptr_cell(builder, h, lay.states), "pu8")),
        *([builder.let("ovals", _typed(builder, _ptr_cell(builder, h, lay.vals), "pvalue"))] if with_values else []),
        builder.let(
            "ncap",
            builder.if_else(
                builder.equal(builder.use("ocap"), builder.number(0)),
                _usize(builder, MIN_CAP),
                builder.module_builder.operator_mul(builder.use("ocap"), builder.number(2)),
            ),
        ),
        _alloc_arrays(builder, tg, lay, with_values, h, builder.use("ncap")),
        builder.let("i", _usize(builder, 0)),
        builder.module_builder.labeled(
            "move",
            builder.foreach(
                tg.loop(builder, d),
                "_",
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.use("i"), builder.use("ocap")),
                        builder.module_builder.return_label("move"),
                    ),
                    builder.if_only(
                        builder.equal(
                            tm.pointer_at(builder, builder.use("ostates"), builder.use("i")), builder.number(FULL)
                        ),
                        builder.sequence(
                            *(
                                [
                                    builder.let(
                                        "mk",
                                        _take(builder, tm.pointer_at(builder, builder.use("okeys"), builder.use("i"))),
                                    )
                                ]
                                if key_drops
                                else []
                            ),
                            builder.let(
                                "ni",
                                _insert_body(
                                    builder,
                                    tg,
                                    lay,
                                    h,
                                    (
                                        builder.use("mk")
                                        if key_drops
                                        else tm.pointer_at(builder, builder.use("okeys"), builder.use("i"))
                                    ),
                                    d,
                                    key_drops,
                                ),
                            ),
                            *copy_value,
                        ),
                    ),
                    builder.module_builder.set(
                        builder.use("i"), builder.module_builder.operator_add(builder.use("i"), builder.number(1))
                    ),
                ),
            ),
        ),
        builder.if_only(
            builder.not_(builder.equal(builder.use("ocap"), builder.number(0))),
            builder.sequence(
                tg.free(builder, _as_pv(builder, builder.use("okeys"), d), d),
                tg.free(builder, _as_pv(builder, builder.use("ostates"), d), d),
                *([tg.free(builder, _as_pv(builder, builder.use("ovals"), d), d)] if with_values else []),
            ),
        ),
    )


def _i1(builder, b, depth=BODY_HOST):
    """The boolean constant `b` in a dependency body."""
    return builder.module_builder.as_(builder.boolean(b), lower_times(builder, builder.use("i1"), depth))


def _found(builder, fx, depth=BODY_HOST):
    """Whether the index option `fx` (`find`'s result) is some."""
    return builder.match_of(
        fx,
        "_",
        None,
        builder.entry("some", _i1(builder, True, depth)),
        builder.entry("none", _i1(builder, False, depth)),
    )


def _find_body(builder, tg, lay):
    """find(t, key) -> option(usize): the index of `key` when present."""
    h = builder.use("t")
    none = builder.module_builder.return_to("f", _dep_call(builder, "idx_none", BODY_HOST))
    return builder.module_builder.labeled(
        "f",
        builder.sequence(
            builder.if_only(builder.equal(_size_cell(builder, h, lay.cap), builder.number(0)), none),
            _probe(
                builder,
                tg,
                lay,
                h,
                builder.use("key"),
                BODY_MOD,
                lambda idx: builder.module_builder.return_to("f", _dep_call(builder, "idx_some", BODY_HOST, idx)),
                lambda idx: none,
            ),
        ),
    )


def _insert_fn_body(builder, tg, lay):
    """insert(t, key): inserts `key` (known absent), growing first when needed; yields its index."""
    return builder.stage(
        builder.if_else(
            lower_times(builder, builder.use("key_drops"), BODY_HOST),
            _insert_fn_variant(builder, tg, lay, True),
            _insert_fn_variant(builder, tg, lay, False),
        )
    )


def _insert_fn_variant(builder, tg, lay, key_drops):
    h = builder.use("t")

    def rehash():
        return builder.call(lower_times(builder, builder.use("rehash"), BODY_HOST), h)

    return builder.module_builder.labeled(
        "i",
        builder.sequence(
            builder.if_only(builder.equal(_size_cell(builder, h, lay.cap), builder.number(0)), rehash()),
            builder.if_only(
                builder.module_builder.operator_gt(
                    builder.module_builder.operator_mul(
                        builder.module_builder.operator_add(
                            builder.module_builder.operator_add(
                                _size_cell(builder, h, lay.len), _size_cell(builder, h, lay.tombs)
                            ),
                            builder.number(1),
                        ),
                        builder.number(4),
                    ),
                    builder.module_builder.operator_mul(_size_cell(builder, h, lay.cap), builder.number(3)),
                ),
                rehash(),
            ),
            builder.module_builder.return_to(
                "i", _insert_body(builder, tg, lay, h, builder.use("key"), BODY_MOD, key_drops)
            ),
        ),
    )


def _variants(builder, body):
    """The staged body chosen by whether the values and the keys drop: `body(value_drops, key_drops)`."""
    return builder.stage(
        builder.if_else(
            lower_times(builder, builder.use("value_drops"), BODY_HOST),
            builder.if_else(
                lower_times(builder, builder.use("key_drops"), BODY_HOST), body(True, True), body(True, False)
            ),
            builder.if_else(
                lower_times(builder, builder.use("key_drops"), BODY_HOST), body(False, True), body(False, False)
            ),
        )
    )


def _remove_body(builder, tg, lay, with_values):
    """remove(t, key) -> i1: removes `key` (dropping its value when values drop, and the stored key when keys do);
    whether it was present."""
    h = builder.use("t")

    def body(drops, key_drops):
        return builder.module_builder.labeled(
            "r",
            builder.sequence(
                builder.if_only(
                    builder.equal(_size_cell(builder, h, lay.cap), builder.number(0)),
                    builder.module_builder.return_to("r", _i1(builder, False)),
                ),
                _probe(
                    builder,
                    tg,
                    lay,
                    h,
                    builder.use("key"),
                    BODY_MOD,
                    lambda idx: builder.sequence(
                        _drop_value_at(builder, lay, h, idx) if drops else builder.sequence(),
                        _drop_key_at(builder, lay, h, idx) if key_drops else builder.sequence(),
                        builder.module_builder.set(
                            tm.pointer_at(builder, _typed(builder, _ptr_cell(builder, h, lay.states), "pu8"), idx),
                            builder.number(REMOVED),
                        ),
                        builder.module_builder.set(
                            _size_cell(builder, h, lay.len),
                            builder.module_builder.operator_sub(_size_cell(builder, h, lay.len), builder.number(1)),
                        ),
                        builder.module_builder.set(
                            _size_cell(builder, h, lay.tombs),
                            builder.module_builder.operator_add(_size_cell(builder, h, lay.tombs), builder.number(1)),
                        ),
                        builder.module_builder.return_to("r", _i1(builder, True)),
                    ),
                    lambda idx: builder.module_builder.return_to("r", _i1(builder, False)),
                ),
            ),
        )

    return _variants(builder, body)


def _clear_body(builder, tg, lay, with_values):
    """clear(t): empties the table, dropping the values and the keys when they drop."""
    h = builder.use("t")

    def drop_all(drops, key_drops):
        return builder.sequence(
            builder.let("__i", _usize(builder, 0)),
            builder.let("states", _typed(builder, _ptr_cell(builder, h, lay.states), "pu8")),
            builder.module_builder.labeled(
                "dr",
                builder.foreach(
                    tg.loop(builder, BODY_MOD),
                    "_",
                    builder.sequence(
                        builder.if_only(
                            builder.not_(
                                builder.module_builder.operator_lt(builder.use("__i"), _size_cell(builder, h, lay.cap))
                            ),
                            builder.module_builder.return_label("dr"),
                        ),
                        builder.if_only(
                            builder.equal(
                                tm.pointer_at(builder, builder.use("states"), builder.use("__i")), builder.number(FULL)
                            ),
                            builder.sequence(
                                _drop_value_at(builder, lay, h, builder.use("__i")) if drops else builder.sequence(),
                                _drop_key_at(builder, lay, h, builder.use("__i")) if key_drops else builder.sequence(),
                            ),
                        ),
                        builder.module_builder.set(
                            builder.use("__i"),
                            builder.module_builder.operator_add(builder.use("__i"), builder.number(1)),
                        ),
                    ),
                ),
            ),
        )

    def body(drops, key_drops):
        return builder.if_only(
            builder.not_(builder.equal(_size_cell(builder, h, lay.cap), builder.number(0))),
            builder.sequence(
                drop_all(drops, key_drops) if drops or key_drops else builder.sequence(),
                tg.mem_fill(builder, _ptr_cell(builder, h, lay.states), _size_cell(builder, h, lay.cap), BODY_MOD),
                builder.module_builder.set(_size_cell(builder, h, lay.len), builder.number(0)),
                builder.module_builder.set(_size_cell(builder, h, lay.tombs), builder.number(0)),
            ),
        )

    return _variants(builder, body)


def _free_body(builder, tg, lay, with_values):
    """free(t): destroys the values (through `clear`), frees the arrays and the header."""
    h = builder.use("t")
    return builder.sequence(
        _dep_call(builder, "clear", BODY_HOST, h),
        builder.if_only(
            builder.not_(builder.equal(_size_cell(builder, h, lay.cap), builder.number(0))),
            _free_arrays(builder, tg, lay, with_values, h),
        ),
        tg.free(builder, h, BODY_MOD),
    )


def _new_body(builder, tg, lay):
    return builder.sequence(
        builder.let("h", tg.malloc(builder, lower_times(builder, builder.use("header_size"), BODY_MOD), BODY_MOD)),
        builder.module_builder.set(_size_cell(builder, builder.use("h"), lay.len), builder.number(0)),
        builder.module_builder.set(_size_cell(builder, builder.use("h"), lay.cap), builder.number(0)),
        builder.module_builder.set(_size_cell(builder, builder.use("h"), lay.tombs), builder.number(0)),
        builder.return_(builder.use("h")),
    )


def _dep_call(builder, name, dh, *args):
    """A call of the dependency `name` (a local `dh` stages up) in a dependency body."""
    return builder.call(
        lower_times(builder, builder.use(name), dh), args[0] if len(args) == 1 else builder.tuple(*args)
    )


def _has_body(builder, tg, lay):
    """has(t, key) -> i1: whether `key` is present."""
    return builder.sequence(
        builder.return_(_found(builder, _dep_call(builder, "find", BODY_HOST, builder.use("t"), builder.use("key"))))
    )


def _put_body(builder, tg, lay):
    """put(t, key, value): puts `value` under `key` (moving it: the table owns it now), inserting the key when absent;
    a value that drops it replaces is dropped first."""

    def body(drops, key_drops):
        # a present key keeps the stored one: a key that drops is dropped (moved into a binding that is left); an
        # absent one moves in
        present = builder.use("p")
        if key_drops:
            present = builder.module_builder.labeled(
                "pk",
                builder.sequence(
                    builder.let("__k", builder.call(builder.field(builder.use("key"), "move"), builder.tuple())),
                    builder.module_builder.return_to("pk", builder.use("p")),
                ),
            )
        return builder.sequence(
            builder.let("fx", _dep_call(builder, "find", BODY_HOST, builder.use("t"), _key_ref(builder))),
            builder.let(
                "idx",
                builder.match_of(
                    builder.use("fx"),
                    "p",
                    None,
                    builder.entry("some", present),
                    builder.entry(
                        "none", _dep_call(builder, "insert", BODY_HOST, builder.use("t"), builder.use("key"))
                    ),
                ),
            ),
            (
                builder.if_only(
                    _found(builder, builder.use("fx")),
                    _drop_value_at(builder, lay, builder.use("t"), builder.use("idx")),
                )
                if drops
                else builder.sequence()
            ),
            _put(
                builder,
                tm.pointer_at(
                    builder,
                    _typed(builder, _ptr_cell(builder, builder.use("t"), lay.vals), "pvalue"),
                    builder.use("idx"),
                ),
                builder.use("value"),
            ),
        )

    return _variants(builder, body)


def _drop_value_at(builder, lay, h, idx):
    """A statement dropping the value in slot `idx` (values that drop): taken out into a binding whose drop drops
    it."""
    return builder.sequence(
        builder.let(
            "__o",
            _take(builder, tm.pointer_at(builder, _typed(builder, _ptr_cell(builder, h, lay.vals), "pvalue"), idx)),
        )
    )


def _drop_key_at(builder, lay, h, idx):
    """A statement dropping the key in slot `idx` (keys that drop), as `_drop_value_at`."""
    return builder.sequence(
        builder.let(
            "__k", _take(builder, tm.pointer_at(builder, _typed(builder, _ptr_cell(builder, h, lay.keys), "pkey"), idx))
        )
    )


def _key_ref(builder):
    """In a method body taking the key by value: the key as the lookups take it (its borrow type when it drops,
    itself otherwise: `kref`)."""
    return builder.module_builder.as_(builder.use("key"), lower_times(builder, builder.use("kref"), BODY_HOST))


def _add_body(builder, tg, lay):
    """add(t, key): inserts `key` when absent; a present one keeps the stored key, and a key passed that drops is
    dropped (moved into a binding that is left)."""

    def body(key_drops):
        absent = builder.not_(
            _found(builder, _dep_call(builder, "find", BODY_HOST, builder.use("t"), _key_ref(builder)))
        )
        insert = builder.sequence(
            builder.let("__i", _dep_call(builder, "insert", BODY_HOST, builder.use("t"), builder.use("key")))
        )
        if not key_drops:
            return builder.if_only(absent, insert)
        return builder.if_else(
            absent,
            insert,
            builder.sequence(
                builder.let("__k", builder.call(builder.field(builder.use("key"), "move"), builder.tuple()))
            ),
        )

    return builder.stage(
        builder.if_else(lower_times(builder, builder.use("key_drops"), BODY_HOST), body(True), body(False))
    )


def _remove_key_body(builder, tg, lay):
    """remove_key(t, key) -> i1: the method's function over `remove`."""
    return builder.sequence(
        builder.return_(_dep_call(builder, "remove", BODY_HOST, builder.use("t"), builder.use("key")))
    )


def _get_body(builder, tg, lay, dm, dh):
    """get(t, key) -> option: `some` of the value's pointer (its handle `vp`: `at(0)` is the value's in-place use), or
    `none`.
    Staged `dm` below the module and `dh` below the setup's locals, where the option type and constructor exist.
    """

    def opt(tag, ptr):
        return _dep_call(
            builder,
            "opt_of",
            dh,
            builder.module_builder.as_(builder.number(tag), lower_times(builder, builder.use("i32"), dh)),
            ptr,
        )

    return builder.sequence(
        builder.return_(
            builder.match_of(
                _dep_call(builder, "find", dh, builder.use("t"), builder.use("key")),
                "p",
                None,
                builder.entry(
                    "some",
                    opt(
                        1,
                        builder.module_builder.as_(
                            convert(
                                builder,
                                lower_times(builder, builder.use("ptr_cast"), dh),
                                tg.elem_ptr(
                                    builder,
                                    _ptr_cell(builder, builder.use("t"), lay.vals),
                                    builder.use("p"),
                                    lower_times(builder, builder.use("pvalue"), dh),
                                ),
                                lower_times(builder, builder.use("pv"), dh),
                            ),
                            lower_times(builder, builder.use("vptr_t"), dh),
                        ),
                    ),
                ),
                builder.entry(
                    "none",
                    opt(
                        0,
                        builder.module_builder.as_(
                            tg.null(builder, dm), lower_times(builder, builder.use("vptr_t"), dh)
                        ),
                    ),
                ),
            )
        ),
    )


# The dependencies whose body maker makes the staged body itself (choosing between variants on the host).
STAGED = {"rehash", "insert", "remove", "clear", "m_put", "m_add"}


# The function types made in the const function's host body (over the key and value types); the others are module
# values.
HOST_FN_TYPES = ["find_t", "index_t", "has_t", "put_t", "add_t"]


def _deps(builder, tg, lay, with_values, out):
    """In the const function's host body: the table's dependencies (constants from here on), the internal ones and
    the methods' but `get`, which the setup defines over the option type."""
    deps = [
        ("rehash", "rehash", "rehash_t", ("t",), _rehash_body(builder, tg, lay, with_values)),
        ("find", "find", "find_t", ("t", "key"), _find_body(builder, tg, lay)),
        ("insert", "insert", "index_t", ("t", "key"), _insert_fn_body(builder, tg, lay)),
        (
            "remove",
            "remove",
            "has_t",
            ("t", "key"),
            _remove_body(builder, tg, lay, with_values),
        ),
        ("clear", "clear", "rehash_t", ("t",), _clear_body(builder, tg, lay, with_values)),
        ("free_table", "free", "free_t", ("t",), _free_body(builder, tg, lay, with_values)),
        ("new", "new", "new_t", (), _new_body(builder, tg, lay)),
        ("m_has", "has", "has_t", ("t", "key"), _has_body(builder, tg, lay)),
        ("m_remove", "remove_key", "has_t", ("t", "key"), _remove_key_body(builder, tg, lay)),
    ]
    if with_values:
        deps.append(("m_put", "put", "put_t", ("t", "key", "value"), _put_body(builder, tg, lay)))
    else:
        deps.append(("m_add", "add", "add_t", ("t", "key"), _add_body(builder, tg, lay)))
    for fn, suffix, fn_t, params, fbody in deps:
        ty_ = builder.use(fn_t) if fn_t in HOST_FN_TYPES else builder.lower(builder.use(fn_t))
        out.append(
            builder.let(
                fn,
                function_dependency(
                    builder,
                    builder.lower(builder.field(builder.use("lib"), "h_func_dep")),
                    builder.concatenate(builder.use("name"), builder.string("_" + suffix)),
                    params,
                    ty_,
                    fbody if fn in STAGED else builder.stage(fbody),
                ),
            )
        )


def _fields(with_values):
    return (
        [
            "floor",
            "key",
            "pv",
            "pusize",
            "ppv",
            "pu8",
            "pkey",
            "pvalue",
            "value_size",
            "ro_usize",
        ]
        + DEPS
        + _method_deps(with_values)
    )


def _setup(builder, tg, lay, with_values, out):
    """In the const function's host body: the table types over the dependencies, for maps the `get` dependency over
    the option type of the value places (option.type run in the caller's context); the result constant.
    """
    label = "map.type" if with_values else "set.type"
    # The places' type: read-only, so a user cannot desynchronize the length and capacity.
    out += tm.macros_deferred(
        builder,
        label,
        (builder.field(builder.use("readonly"), "type"), builder.lower(builder.use("usize")), "ro_usize", None, ()),
        *(
            [
                (
                    builder.field(builder.use("option"), "type"),
                    builder.lower(builder.use("vptr_t")),
                    "opt",
                    ["type"],
                    ["of"],
                )
            ]
            if with_values
            else []
        ),
    )
    if with_values:
        out.append(builder.let("opt_t", builder.use("opt_type")))
        out.append(
            builder.let(
                "m_get",
                function_dependency(
                    builder,
                    builder.lower(builder.field(builder.use("lib"), "h_func_dep")),
                    builder.concatenate(builder.use("name"), builder.string("_get")),
                    ("t", "key"),
                    function_type_of(
                        builder,
                        builder.lower(builder.use("lib")),
                        [builder.use("pv"), builder.use("kref")],
                        builder.use("opt_t"),
                    ),
                    builder.stage(_get_body(builder, tg, lay, BODY_MOD, BODY_HOST)),
                ),
            )
        )
    fields = [entry(k, builder.use(k)) for k in _fields(with_values)]
    out.append(
        builder.let(
            "raw",
            builder.module_builder.as_(
                builder.call(builder.lower(builder.field(builder.use("ht"), "new")), builder.record(*fields)),
                builder.module_builder.eval_type(),
            ),
        )
    )
    out.append(
        builder.let(
            "owned_r",
            builder.call(
                builder.lower(builder.field(builder.use("destructor"), "h_owning")),
                builder.record(
                    entry("under", builder.use("raw")),
                    entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("free_table")), builder.use("self"))),
                    ),
                    entry("new", builder.use("new")),
                ),
            ),
        )
    )
    out.append(
        tm.const_result(
            builder,
            *[(f, builder.field(builder.use("owned_r"), f)) for f in ["type", "ref", "mut"]],
            ("new", builder.field(builder.use("owned_r"), "new")),
        )
    )


def _ht(builder, x, tg, lay, with_values):
    """The unowned table handle type: a pointer carrying the key (and value) types, its places and its method
    dependencies."""
    # The dependencies (`DEPS`, the method dependencies `m_*`) are lowering wrappers.
    fields = [
        entry(
            k,
            (
                int_type(builder)
                if k == "value_size"
                else (
                    builder.field(builder.use("destructor"), "floor_t")
                    if k == "floor"
                    else builder.module_builder.eval_value() if k in DEPS or k.startswith("m_") else eval_type(builder)
                )
            ),
        )
        for k in _fields(with_values)
    ]
    methods = _methods(with_values)
    label = "map" if with_values else "set"
    places = {
        "len": lambda self_as: builder.module_builder.as_(
            tm.pointer_at(builder, self_as("pusize"), builder.number(lay.len)),
            builder.lower(inner_field(builder, "ro_usize")),
        ),
        "cap": lambda self_as: builder.module_builder.as_(
            tm.pointer_at(builder, self_as("pusize"), builder.number(lay.cap)),
            builder.lower(inner_field(builder, "ro_usize")),
        ),
    }
    handle_type(
        builder,
        x,
        "ht",
        "ht_m",
        label,
        fields,
        places,
        methods,
        under="pv",
        description_expression=builder.concatenate(
            builder.string(label + "("), type_description(builder, inner_field(builder, "key")), builder.string(")")
        ),
        identity="key",
        ptr_cast=builder.lower(builder.use("ptr_cast")),
        kinds={m: KINDS[m] for m in methods},
        extra_dispatch=[levels_dispatch(builder)],
    )
    levels_impl(builder, x, "ht")

    def dep(kind):
        return builder.lower(builder.use("clear" if kind == "clear" else "m_" + kind))

    def part(i):
        return graft(builder, builder.call_method(builder.use("parts"), "get", builder.int_of(i)))

    def method_body(kind):
        if kind == "clear":
            return builder.call(dep(kind), self_value(builder))
        if kind == "put":
            return builder.call(dep(kind), builder.tuple(self_value(builder), part(0), part(1)))
        return builder.call(
            dep(kind), builder.tuple(self_value(builder), graft(builder, argument(builder, "argument")))
        )

    method_prelude = (
        {
            "put": tuple_elements(
                builder,
                label + ".put: argument must be a tuple of 2",
                argument(builder, "argument"),
                "parts",
                2,
            )
        }
        if with_values
        else {}
    )
    handle_methods(builder, x, "ht", "ht_m", fields, methods, method_body, method_prelude=method_prelude)


def _vp(builder, x):
    """The value pointer handle type `vp` (`get`'s): the pointer to a stored value (`pvalue`; by representation the
    void pointer `pv`) whose one member `at(i)` is the value's in-place use (values.atz's `elem_use_fn` of the
    place)."""
    fields = [entry("value", eval_type(builder)), entry("pvalue", eval_type(builder)), entry("pv", eval_type(builder))]
    handle_type(
        builder,
        x,
        "vp",
        "vp_m",
        "map value pointer",
        fields,
        {},
        ["at"],
        under="pv",
        description_expression=builder.concatenate(
            builder.string("ptr("), type_description(builder, inner_field(builder, "value")), builder.string(")")
        ),
        identity="value",
        ptr_cast=builder.lower(builder.use("ptr_cast")),
        kinds={"at": ("inherit", "borrow")},
    )

    def method_body(kind):
        place = tm.pointer_at(
            builder,
            convert(
                builder,
                builder.lower(builder.use("ptr_cast")),
                self_value(builder),
                builder.lower(builder.use("pvalue")),
            ),
            graft(builder, argument(builder, "argument")),
        )
        return unwrap_code_value_method(
            builder,
            builder.call(
                builder.lower(builder.field(builder.use("values"), "elem_use_fn")),
                builder.record(
                    entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", staged_in(builder, place))
                ),
            ),
        )

    handle_methods(
        builder,
        x,
        "vp",
        "vp_m",
        fields,
        ["at"],
        method_body,
        host=("at",),
        prelude=lambda: [builder.let("ptr_cast", builder.lower(builder.field(builder.use("lib"), "ptr_cast")))],
    )


def module(builder, with_values):
    tg = _Target()
    lay = _Layout()
    label = "map" if with_values else "set"
    x = []
    tg.imports(builder, x)
    x.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    x.append(builder.let("readonly", builder.import_local("readonly", readonly.FILE)))
    x.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, x)
    x.append(builder.let("errs", builder.import_local("errs", errs.FILE)))
    x.append(builder.let("d", builder.define()))
    x.append(builder.option_type_let())
    x.append(builder.let("i32", builder.field(builder.use("lib"), "i32")))
    x.append(builder.let("usize", builder.field(builder.use("lib"), "usize")))
    x.append(builder.let("i1", builder.field(builder.use("lib"), "i1")))
    x.append(builder.let("void", builder.field(builder.use("lib"), "void")))
    x.append(builder.let("pv", builder.call(builder.field(builder.use("lib"), "ptr"), builder.use("void"))))
    # The null pointer declaration (lowered into dependency bodies).
    x.append(
        builder.let(
            "null_pv",
            builder.call(
                builder.field(builder.use("lib"), "ref_fn"),
                builder.record(entry("ref", builder.string("null")), entry("ty", builder.use("pv"))),
            ),
        )
    )
    x.append(builder.let("pusize", builder.call(builder.field(builder.use("lib"), "ptr"), builder.use("usize"))))
    x.append(
        builder.let(
            "header_size", builder.module_builder.operator_mul(tm.pointer_bytes(builder), builder.int_of(lay.count))
        )
    )
    x.append(builder.let("ppv", builder.call(builder.field(builder.use("lib"), "ptr"), builder.use("pv"))))
    x.append(
        builder.let(
            "pu8", builder.call(builder.field(builder.use("lib"), "ptr"), builder.field(builder.use("lib"), "u8"))
        )
    )
    for name in ["ptr_cast", "ptr_to_int"]:
        x.append(builder.let(name, builder.field(builder.use("lib"), name)))
    for name, params, ret in [
        ("rehash_t", ["pv"], "void"),
        ("free_t", ["pv"], "void"),
        ("new_t", [], "pv"),
    ]:
        x.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("lib"), "fn"),
                    builder.record(
                        entry("params", builder.tuple(*[builder.use(pn) for pn in params])),
                        entry("ret", builder.use(ret)),
                    ),
                ),
            )
        )
    _ht(builder, x, tg, lay, with_values)
    if with_values:
        _vp(builder, x)
    full = label + ".type"
    parts = [
        builder.let("argv", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argv"))),
            return_method(builder, error_code_value(builder, loc(builder), full + ": argument has no value")),
        ),
    ]
    if with_values:
        parts.extend(tuple_elements(builder, full + ": argument must be a tuple of 2", builder.use("argv"), "parts", 2))
        # the key and value types, each with its checks: the errors of both together
        parts.append(tm.gather_let(builder, "__kvc"))
        parts.append(
            tm.part_option(
                builder,
                "__kvc",
                "key",
                eval_type(builder),
                lambda fail: const_type_argument(
                    builder, full, builder.call_method(builder.use("parts"), "get", builder.int_of(0)), "key", fail
                ),
            )
        )
        parts.append(
            tm.part_option(
                builder,
                "__kvc",
                "value",
                eval_type(builder),
                lambda fail: [
                    *const_type_argument(
                        builder,
                        full,
                        builder.call_method(builder.use("parts"), "get", builder.int_of(1)),
                        "value",
                        fail,
                    ),
                    refuse_borrow_part(builder, full, builder.string("the value type"), builder.use("value"), fail),
                ],
            )
        )
        parts.append(tm.fail_gathered(builder, "__kvc", fail_return(builder)))
        parts.append(tm.part_value(builder, "key"))
        parts.append(tm.part_value(builder, "value"))
        parts.append(
            builder.let(
                "floor",
                floor_join(
                    builder,
                    floor_join(builder, floor_none(builder), builder.use("key"), code_value_type(builder)),
                    builder.use("value"),
                    code_value_type(builder),
                ),
            )
        )
        # Values are stored as themselves (their type's element aspect does what a plain place would not).
        parts.append(
            builder.let(
                "value_drops", has_aspect_type(builder, xx(builder), builder.use("value"), drop_aspect(builder))
            )
        )
        parts.extend(size_of(builder, full, builder.use("value"), "value_size"))
    else:
        parts.extend(const_type_argument(builder, full, builder.use("argv"), "key"))
        parts.append(
            builder.let("floor", floor_join(builder, floor_none(builder), builder.use("key"), code_value_type(builder)))
        )
        parts.append(builder.let("value_size", builder.int_of(0)))
        parts.append(builder.let("value_drops", builder.module_builder.as_(builder.boolean(False), bool_type(builder))))
    # the key type's checks: all their errors together
    key_fail = tm.fail_collect(builder, "__kc", builder.sequence())
    parts.append(tm.gather_let(builder, "__kc"))
    parts.append(refuse_borrow_part(builder, full, builder.string("the key type"), builder.use("key"), key_fail))
    parts.append(
        tm.part_option(
            builder,
            "__kc",
            "key_size",
            tm.int_type(builder),
            lambda fail: size_of(builder, full, builder.use("key"), "key_size", fail),
        )
    )
    # A key that drops is stored as itself and borrowed for the lookups (`kref`, its shared borrow type).
    parts.append(
        builder.let("key_drops", has_aspect_type(builder, xx(builder), builder.use("key"), drop_aspect(builder)))
    )
    parts.append(
        builder.let(
            "kref",
            builder.if_else(
                builder.use("key_drops"),
                builder.call(
                    builder.lower(builder.field(builder.use("destructor"), "ref")),
                    builder.record(
                        entry("xx", xx(builder)), entry("loc", loc(builder)), entry("type", builder.use("key"))
                    ),
                ),
                builder.use("key"),
            ),
        )
    )
    for iface, what in [("hash_i", "hash"), ("eq_i", "eq")]:
        parts.append(
            builder.if_only(
                builder.not_(
                    has_aspect_type(
                        builder,
                        xx(builder),
                        builder.use("key"),
                        builder.lower(builder.field(builder.use("values"), iface)),
                    )
                ),
                key_fail(
                    builder.concatenate(
                        builder.string(full + ": key type "),
                        type_description(builder, builder.use("key")),
                        builder.string(" has no " + what + " aspect"),
                    )
                ),
            )
        )
    parts.append(tm.fail_gathered(builder, "__kc", fail_return(builder)))
    parts.append(tm.part_value(builder, "key_size"))
    name_parts = [builder.string(label + "_"), identifier_of(builder, type_description(builder, builder.use("key")))]
    if with_values:
        name_parts += [builder.string("_"), identifier_of(builder, type_description(builder, builder.use("value")))]
    parts.append(builder.let("name", builder.concatenate(*name_parts)))
    # Host copies of the module types: the dependency bodies find every type one lower up.
    for tname in [
        "i32",
        "usize",
        "i1",
        "pv",
        "pusize",
        "ppv",
        "pu8",
        "void",
        "ptr_cast",
        "ptr_to_int",
    ]:
        parts.append(builder.let(tname, builder.lower(builder.use(tname))))
    parts.append(
        builder.let("pkey", builder.call(builder.lower(builder.field(builder.use("lib"), "h_ptr")), builder.use("key")))
    )
    if with_values:
        parts.append(
            builder.let(
                "pvalue", builder.call(builder.lower(builder.field(builder.use("lib"), "h_ptr")), builder.use("value"))
            )
        )
        parts.append(
            builder.let(
                "vptr_t",
                builder.module_builder.as_(
                    construct(
                        builder,
                        "vp",
                        entry("value", builder.use("value")),
                        entry("pvalue", builder.use("pvalue")),
                        entry("pv", builder.use("pv")),
                    ),
                    builder.module_builder.eval_type(),
                ),
            )
        )
    else:
        parts.append(builder.let("pvalue", builder.use("pv")))

    def fn_t(params, ret):
        return builder.call(
            builder.lower(builder.field(builder.use("lib"), "h_fn")),
            builder.record(
                entry("params", builder.list_new(builder.module_builder.eval_type(), *params)), entry("ret", ret)
            ),
        )

    # find's result: the index when the key is present
    parts += tm.macro_types(
        builder,
        full,
        builder.field(builder.use("option"), "type"),
        builder.lower(builder.use("usize")),
        "idx",
        ["type"],
        ["some", "none"],
    )
    parts.append(builder.let("find_t", fn_t([builder.use("pv"), builder.use("kref")], builder.use("idx_type"))))
    parts.append(builder.let("index_t", fn_t([builder.use("pv"), builder.use("key")], builder.use("usize"))))
    parts.append(builder.let("has_t", fn_t([builder.use("pv"), builder.use("kref")], builder.use("i1"))))
    if with_values:
        parts.append(
            builder.let(
                "put_t", fn_t([builder.use("pv"), builder.use("key"), builder.use("value")], builder.use("void"))
            )
        )
    else:
        parts.append(builder.let("add_t", fn_t([builder.use("pv"), builder.use("key")], builder.use("void"))))
    _deps(builder, tg, lay, with_values, parts)
    _setup(builder, tg, lay, with_values, parts)
    const_function(
        builder,
        x,
        "ht_b",
        full,
        body(builder, *parts),
        result=owner_result(("new", "wrapper")),
        arg=("tuple", "type", eval_type(builder)) if with_values else "type",
    )
    x.append(builder.finish(builder.use("d")))
    x.append(builder.return_(builder.record(entry("type", builder.field(builder.use("ht_b"), "func")))))

    return x
