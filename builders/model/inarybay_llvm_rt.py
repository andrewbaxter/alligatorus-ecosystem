"""inarybay-llvm.atz, part one: what generated code calls at run time (the crate's runtime crate) and the error the
codecs throw. See inarybay_llvm.py for the module's description.

The helpers are module-level function dependencies (a module gets each when its code first uses one) over raw
memory: a byte pointer and lengths, so they serve any byte vec a graph makes. Integers travel as `u64` (the bits) and
`i64` (a signed value); positions, lengths and byte counts are the triple's `usize`, as vec lengths are; a bit
width is an `i32`.
"""

from ..eco_mb import p
from ..target_mb import body, conv, lib_fn_t, lib_func_dep, ptr_at, ret_m

# The error kinds: tag -> payload fields (name, llvm type binding). Reading: `eof` (the input ended before `needed`
# bytes), `unterminated` (it ended before a delimiter), `before_start` (a region `distance` bytes before the end of a
# shorter stream), `varint` (a varint overflowing 64 bits), `magic` (a const that did not match), `tag` (an enum tag
# no variant takes), `utf8`, `mismatch` (an `assert_eq`), `unconsumed` (a sized or scanned region read `consumed` of
# its `len` bytes), `not_found` (no signature found by a scan), `range` (a length or position `value` read that is
# negative or doesn't fit a usize: `bits` usize's width). Writing: `range` (`value` doesn't fit in `bits` bits),
# `length` (a fixed byte field given `len` bytes, not `expected`), `count` (a fixed array of `len` elements, not
# `expected`), `inconsistent` (two derived values differ), `region` (a region of `len` bytes with `room` for fewer).
# `custom`: a custom node's function failed (`detail` its own text, a C string). As inarybay-dynamic.atz's.
ERROR_KINDS = {
    "eof": [("needed", "t_usize")],
    "unterminated": [],
    "before_start": [("distance", "t_usize")],
    "varint": [],
    "magic": [],
    "tag": [],
    "utf8": [],
    "mismatch": [],
    "unconsumed": [("consumed", "t_usize"), ("len", "t_usize")],
    "not_found": [],
    "range": [("value", "t_i64"), ("bits", "t_i32")],
    "length": [("len", "t_usize"), ("expected", "t_usize")],
    "count": [("len", "t_usize"), ("expected", "t_usize")],
    "inconsistent": [],
    "region": [("len", "t_usize"), ("room", "t_usize")],
    "custom": [("detail", "t_pu8")],
}

# The bytes of a fixup record's header (`end`, `pos`, the region's length: iby_fixups_len).
FIXUP_HEAD = 17

PRIMS = ["i1", "i8", "i32", "i64", "u8", "u32", "u64", "usize", "f32", "f64", "void"]

# The runtime functions: name -> (parameter names and type bindings, result type binding).
SIGS = {
    "iby_get_uint": ([("p", "t_pu8"), ("n", "t_usize"), ("big", "t_i1")], "t_u64"),
    "iby_put_uint": ([("p", "t_pu8"), ("n", "t_usize"), ("big", "t_i1"), ("v", "t_u64")], "t_void"),
    "iby_bits_get": ([("p", "t_pu8"), ("start", "t_usize"), ("n", "t_usize"), ("msb", "t_i1")], "t_u64"),
    "iby_bits_set": (
        [("p", "t_pu8"), ("start", "t_usize"), ("n", "t_usize"), ("msb", "t_i1"), ("v", "t_u64")],
        "t_void",
    ),
    "iby_sign_extend": ([("v", "t_u64"), ("bits", "t_i32")], "t_i64"),
    "iby_fits": ([("v", "t_i64"), ("bits", "t_i32"), ("signed", "t_i1")], "t_i1"),
    "iby_fits_u": ([("v", "t_u64"), ("bits", "t_i32")], "t_i1"),
    "iby_bytes_eq": ([("a", "t_pu8"), ("an", "t_usize"), ("b", "t_pu8"), ("bn", "t_usize")], "t_i1"),
    "iby_find": ([("p", "t_pu8"), ("n", "t_usize"), ("d", "t_pu8"), ("dn", "t_usize")], "t_ousize"),
    "iby_utf8_ok": ([("p", "t_pu8"), ("n", "t_usize")], "t_i1"),
    "iby_copy": ([("dst", "t_pu8"), ("src", "t_pu8"), ("n", "t_usize")], "t_void"),
    "iby_varint_len": ([("v", "t_u64")], "t_usize"),
    "iby_varint_put": ([("p", "t_pu8"), ("v", "t_u64")], "t_void"),
    "iby_varint_size": ([("p", "t_pu8"), ("n", "t_usize")], "t_usize"),
    "iby_varint_fits": ([("p", "t_pu8"), ("k", "t_usize")], "t_i1"),
    "iby_varint_get": ([("p", "t_pu8"), ("n", "t_usize")], "t_u64"),
    "iby_find_back": (
        [("p", "t_pu8"), ("n", "t_usize"), ("d", "t_pu8"), ("dn", "t_usize"), ("before", "t_usize")],
        "t_ousize",
    ),
    "iby_fixups_len": ([("fx", "t_pu8"), ("fn", "t_usize"), ("len", "t_usize")], "t_usize"),
    "iby_fixups_apply": ([("out", "t_pu8"), ("len", "t_usize"), ("fx", "t_pu8"), ("fn", "t_usize")], "t_void"),
    "iby_get_f64": ([("p", "t_pu8"), ("big", "t_i1")], "t_f64"),
    "iby_put_f64": ([("p", "t_pu8"), ("big", "t_i1"), ("v", "t_f64")], "t_void"),
    "iby_get_f32": ([("p", "t_pu8"), ("big", "t_i1")], "t_f32"),
    "iby_put_f32": ([("p", "t_pu8"), ("big", "t_i1"), ("v", "t_f32")], "t_void"),
}


def lo(e, name):
    return e.lower(e.v(name))


def _c(e, n, ty):
    """The constant `n` of the type bound as `ty`, in a dependency body."""
    return e.mb.as_(e.n(n), lo(e, ty))


def _while(e, label, cond, *stmts):
    """In a dependency body: `stmts` while `cond` holds, in a block labeled `label` (a `return_label` leaves it)."""
    return e.mb.labeled(
        label,
        e.foreach(
            e.lower(e.fld(e.v("lib"), "loop")),
            "_",
            e.seq(e.if_only(e.not_(cond), e.mb.return_label(label)), *stmts),
        ),
    )


def _inc(e, var):
    return e.mb.set(e.v(var), e.mb.operator_add(e.v(var), e.n(1)))


def _some(e, x):
    """In a dependency body: `some` of the usize `x` (`t_ousize`)."""
    return e.call(lo(e, "ou_some"), x)


def _none(e):
    return e.call(lo(e, "ou_none"), e.tup())


def _wrap(e, x, ty):
    return e.call(e.fld(x, "wrap"), lo(e, ty))


def _at(e, ptr, i):
    return ptr_at(e, e.v(ptr), i)


def types(e, x):
    """Module-level type bindings: the llvm primitives as `t_<name>`, `t_pu8`, `t_pf32`, `t_pf64`, `t_pv`;
    `usize_bits`, the bit width of the triple's `usize` (a host number); the conversions `ptr_cast` and `ptr_to_int`;
    `t_scratch`, the stack block a float's bytes go through (a struct of one i64: 8 bytes, 8-byte aligned); `src_t`,
    the input a reader reads (slice-llvm.atz's slice of u8: a borrowed view, never copied); `t_ousize`, an option of
    a usize (option-llvm.atz: a position that may be absent), `ou_some`/`ou_none` its constructors."""
    for name in PRIMS:
        x.append(e.let("t_" + name, e.fld(e.v("lib"), name)))
    x.append(e.let("src_t", e.fld(e.call(e.fld(e.v("slice"), "type"), e.v("t_u8")), "type")))
    x.append(e.let("ousize", e.call(e.fld(e.v("option"), "type"), e.v("t_usize"))))
    x.append(e.let("t_ousize", e.fld(e.v("ousize"), "type")))
    x.append(e.let("ou_some", e.fld(e.v("ousize"), "some")))
    x.append(e.let("ou_none", e.fld(e.v("ousize"), "none")))
    x.append(e.let("usize_bits", e.fld(e.v("lib"), "arch", "usize", "bits")))
    for name, elem in [("t_pu8", "t_u8"), ("t_pf32", "t_f32"), ("t_pf64", "t_f64"), ("t_pv", "t_void")]:
        x.append(e.let(name, e.call(e.fld(e.v("lib"), "ptr"), e.v(elem))))
    x.append(e.let("ptr_cast", e.fld(e.v("lib"), "ptr_cast")))
    x.append(e.let("ptr_to_int", e.fld(e.v("lib"), "ptr_to_int")))
    x.append(
        e.let(
            "t_scratch",
            e.call(
                e.fld(e.v("lib"), "struct"),
                e.rec(
                    p("name", e.s("iby.scratch")),
                    p(
                        "fields",
                        e.tup(e.call(e.fld(e.v("lib"), "field"), e.rec(p("key", e.s("w")), p("ty", e.v("t_i64"))))),
                    ),
                ),
            ),
        )
    )


def errors(e, x):
    """The error: `ekind` (a union of the failure kinds, each a record of what it knows) and `err_t`, the record
    `{kind, node, offset}` (`node` the failing node's id, a C string; `offset` (`t_ousize`) `some` of the byte offset
    in the input where the node started reading, `none` for a write error: a writer has no input position);
    `ek_<kind>` each kind's constructor; `ctx_t`, the record a node's function is given as its `ctx`: `{node,
    offset}` (`offset` `some` input position reading, `none` writing)."""
    x.append(e.let("ek_d", e.call(e.fld(e.v("union"), "declare"), e.tup(*[e.s(k) for k in ERROR_KINDS]))))
    payloads = []
    for kind, fields in ERROR_KINDS.items():
        if fields:
            x.append(
                e.let(
                    "ekp_" + kind,
                    e.call(e.fld(e.v("lib"), "record"), e.rec(*[p(n, e.v(t_)) for n, t_ in fields])),
                )
            )
            payloads.append(p(kind, e.v("ekp_" + kind)))
        else:
            payloads.append(p(kind, e.fld(e.v("lib"), "unit")))
    x.append(
        e.let(
            "ek_i",
            e.call(
                e.fld(e.v("union"), "impl"),
                e.rec(p("union", e.fld(e.v("ek_d"), "raw")), p("payloads", e.rec(*payloads))),
            ),
        )
    )
    x.append(e.let("ekind_t", e.fld(e.v("ek_i"), "type")))
    for kind in ERROR_KINDS:
        x.append(e.let("ek_" + kind, e.call(e.fld(e.fld(e.v("ek_i"), "make"), "get"), e.s(kind))))
    x.append(
        e.let(
            "err_t",
            e.call(
                e.fld(e.v("lib"), "record"),
                e.rec(
                    p("kind", e.v("ekind_t")),
                    p("node", e.v("t_pu8")),
                    p("offset", e.v("t_ousize")),
                ),
            ),
        )
    )
    # what a node's function is told: the node's id and where it reads (none writing)
    x.append(
        e.let(
            "ctx_t",
            e.call(
                e.fld(e.v("lib"), "record"),
                e.rec(p("node", e.v("t_pu8")), p("offset", e.v("t_ousize"))),
            ),
        )
    )


def runtime(e, x):
    """The runtime dependencies (`SIGS`), each bound by its name."""
    bodies = _bodies(e)
    for name, (params, ret) in SIGS.items():
        lib_func_dep(
            e, x, "lib", name, [n for n, _ in params], lib_fn_t(e, "lib", [t_ for _, t_ in params], ret), bodies[name]
        )


def _bodies(e):
    mb = e.mb
    add, sub, mul = mb.operator_add, mb.operator_sub, mb.operator_mul
    shl, ushr, or_, and_ = mb.operator_shl, mb.operator_ushr, mb.operator_or, mb.operator_and
    lt = mb.operator_lt
    v, i = e.v("v"), e.v("i")
    u64 = lambda x: e.mb.as_(x, lo(e, "t_u64"))  # noqa: E731
    i0 = lambda name: e.let(name, _c(e, 0, "t_usize"))  # noqa: E731

    def byte_at(ptr, idx):
        return mb.as_(_at(e, ptr, idx), lo(e, "t_u64"))

    def sig_index(n, k):
        """The memory index of the k-th byte in significance order (most significant first big-endian)."""
        return e.if_else(e.v("big"), k, sub(sub(n, k), e.n(1)))

    def bit_shift(pos):
        """The shift of bit `pos` within its byte: from the top (msb-first) or the bottom."""
        return e.if_else(
            e.v("msb"),
            sub(e.n(7), mb.operator_mod(pos, e.n(8))),
            mb.operator_mod(pos, e.n(8)),
        )

    def scratch():
        """Statements binding `tm`, a zeroed stack block a float fits (a value in a register has no address, so the
        bytes go through memory), and `t`, its address as a byte pointer."""
        return [
            e.let("tm", e.call(e.lower(e.fld(e.v("values"), "zero")), lo(e, "t_scratch"))),
            e.let(
                "t",
                e.call(e.lower(e.fld(e.v("lib"), "addr_of")), e.rec(p("value", e.v("tm")), p("to", lo(e, "t_pu8")))),
            ),
        ]

    def f_get(fty, pty, size):
        """A float of `size` bytes read through an aligned scratch block (reversed when big-endian)."""
        return body(
            e,
            *scratch(),
            i0("i"),
            _while(
                e,
                "cp",
                lt(i, e.n(size)),
                mb.set(
                    _at(e, "t", e.if_else(e.v("big"), sub(e.n(size - 1), i), i)),
                    _at(e, "p", i),
                ),
                _inc(e, "i"),
            ),
            e.let("r", ptr_at(e, conv(e, lo(e, "ptr_cast"), e.v("t"), lo(e, pty)), e.n(0))),
            e.let("rv", mb.as_(e.v("r"), lo(e, fty))),
            ret_m(e, e.v("rv")),
        )

    def f_put(fty, pty, size):
        """A float of `size` bytes written through a scratch block (reversed when big-endian)."""
        return body(
            e,
            *scratch(),
            mb.set(ptr_at(e, conv(e, lo(e, "ptr_cast"), e.v("t"), lo(e, pty)), e.n(0)), e.v("v")),
            i0("i"),
            _while(
                e,
                "cp",
                lt(i, e.n(size)),
                mb.set(
                    _at(e, "p", i),
                    _at(e, "t", e.if_else(e.v("big"), sub(e.n(size - 1), i), i)),
                ),
                _inc(e, "i"),
            ),
        )

    return {
        # the n bytes at p as an unsigned value, by endianness
        "iby_get_uint": body(
            e,
            e.let("v", _c(e, 0, "t_u64")),
            i0("i"),
            _while(
                e,
                "l",
                lt(i, e.v("n")),
                mb.set(v, or_(shl(v, e.n(8)), byte_at("p", sig_index(e.v("n"), i)))),
                _inc(e, "i"),
            ),
            ret_m(e, v),
        ),
        # the low n bytes of v into p, by endianness
        "iby_put_uint": body(
            e,
            e.let("w", e.v("v")),
            i0("i"),
            _while(
                e,
                "l",
                lt(i, e.v("n")),
                mb.set(
                    _at(e, "p", sig_index(e.v("n"), sub(sub(e.v("n"), i), e.n(1)))),
                    _wrap(e, and_(e.v("w"), e.n(255)), "t_u8"),
                ),
                mb.set(e.v("w"), ushr(e.v("w"), e.n(8))),
                _inc(e, "i"),
            ),
        ),
        # n bits from bit `start`: msb-first, bit 0 is the most significant bit of byte 0 and the value is
        # assembled most significant bit first (network order); otherwise bit 0 is the least significant bit of
        # byte 0 and bit i of the value is bit start + i
        "iby_bits_get": body(
            e,
            e.let("v", _c(e, 0, "t_u64")),
            i0("i"),
            _while(
                e,
                "l",
                lt(i, e.v("n")),
                e.let("pos", add(e.v("start"), i)),
                e.let(
                    "bit",
                    and_(
                        ushr(
                            byte_at("p", mb.operator_div(e.v("pos"), e.n(8))), _wrap(e, bit_shift(e.v("pos")), "t_u64")
                        ),
                        e.n(1),
                    ),
                ),
                mb.set(
                    v,
                    e.if_else(
                        e.v("msb"),
                        or_(shl(v, e.n(1)), e.v("bit")),
                        or_(v, shl(e.v("bit"), _wrap(e, i, "t_u64"))),
                    ),
                ),
                _inc(e, "i"),
            ),
            ret_m(e, v),
        ),
        # the low n bits of v into the field (bits outside it kept)
        "iby_bits_set": body(
            e,
            i0("i"),
            _while(
                e,
                "l",
                lt(i, e.v("n")),
                e.let(
                    "bit",
                    and_(
                        ushr(v, _wrap(e, e.if_else(e.v("msb"), sub(sub(e.v("n"), e.n(1)), i), i), "t_u64")),
                        e.n(1),
                    ),
                ),
                e.let("pos", add(e.v("start"), i)),
                e.let("sh", _wrap(e, bit_shift(e.v("pos")), "t_u64")),
                e.let("at", mb.operator_div(e.v("pos"), e.n(8))),
                e.let("old", byte_at("p", e.v("at"))),
                e.let(
                    "new",
                    or_(and_(e.v("old"), mb.operator_bit_not(shl(u64(e.n(1)), e.v("sh")))), shl(e.v("bit"), e.v("sh"))),
                ),
                mb.set(_at(e, "p", e.v("at")), _wrap(e, and_(e.v("new"), e.n(255)), "t_u8")),
                _inc(e, "i"),
            ),
        ),
        # the low `bits` bits of v as a signed value
        "iby_sign_extend": body(
            e,
            e.if_only(mb.operator_ge(e.v("bits"), e.n(64)), ret_m(e, _wrap(e, v, "t_i64"))),
            e.let("sign", shl(u64(e.n(1)), _wrap(e, sub(e.v("bits"), e.n(1)), "t_u64"))),
            e.let("mask", sub(shl(u64(e.n(1)), _wrap(e, e.v("bits"), "t_u64")), e.n(1))),
            e.let("w", and_(v, e.v("mask"))),
            ret_m(
                e,
                _wrap(
                    e,
                    e.if_else(
                        e.eq(and_(e.v("w"), e.v("sign")), e.n(0)),
                        e.v("w"),
                        or_(e.v("w"), mb.operator_bit_not(e.v("mask"))),
                    ),
                    "t_i64",
                ),
            ),
        ),
        # v is representable in `bits` bits (signed: two's complement)
        "iby_fits": body(
            e,
            e.if_only(mb.operator_ge(e.v("bits"), e.n(64)), ret_m(e, mb.as_(e.b(True), lo(e, "t_i1")))),
            e.if_only(
                e.v("signed"),
                e.seq(
                    e.let("lim", shl(mb.as_(e.n(1), lo(e, "t_i64")), _wrap(e, sub(e.v("bits"), e.n(1)), "t_i64"))),
                    ret_m(
                        e,
                        e.if_else(
                            mb.operator_ge(v, mb.operator_neg(e.v("lim"))),
                            lt(v, e.v("lim")),
                            mb.as_(e.b(False), lo(e, "t_i1")),
                        ),
                    ),
                ),
            ),
            ret_m(e, e.eq(ushr(_wrap(e, v, "t_u64"), _wrap(e, e.v("bits"), "t_u64")), e.n(0))),
        ),
        # the unsigned v is representable in `bits` bits
        "iby_fits_u": body(
            e,
            e.if_only(mb.operator_ge(e.v("bits"), e.n(64)), ret_m(e, mb.as_(e.b(True), lo(e, "t_i1")))),
            ret_m(e, e.eq(ushr(v, _wrap(e, e.v("bits"), "t_u64")), e.n(0))),
        ),
        "iby_bytes_eq": body(
            e,
            e.if_only(e.not_(e.eq(e.v("an"), e.v("bn"))), ret_m(e, mb.as_(e.b(False), lo(e, "t_i1")))),
            i0("i"),
            _while(
                e,
                "l",
                lt(i, e.v("an")),
                e.if_only(e.not_(e.eq(_at(e, "a", i), _at(e, "b", i))), ret_m(e, mb.as_(e.b(False), lo(e, "t_i1")))),
                _inc(e, "i"),
            ),
            ret_m(e, mb.as_(e.b(True), lo(e, "t_i1"))),
        ),
        # `some` index of the first occurrence of the dn (1 or more) bytes at d in the n bytes at p, `none` when there
        # is none (an occurrence starts before n - dn + 1)
        "iby_find": body(
            e,
            i0("i"),
            _while(
                e,
                "l",
                mb.operator_le(add(i, e.v("dn")), e.v("n")),
                e.if_only(
                    e.call(lo(e, "iby_bytes_eq"), e.tup(mb.operator_add(e.v("p"), i), e.v("dn"), e.v("d"), e.v("dn"))),
                    ret_m(e, _some(e, i)),
                ),
                _inc(e, "i"),
            ),
            ret_m(e, _none(e)),
        ),
        # well-formed UTF-8 (no overlong forms, surrogates or values past U+10FFFF)
        "iby_utf8_ok": _utf8_body(e),
        "iby_copy": body(
            e,
            i0("i"),
            _while(e, "l", lt(i, e.v("n")), mb.set(_at(e, "dst", i), _at(e, "src", i)), _inc(e, "i")),
        ),
        # LEB128: the byte count of v, its bytes into p, and reading: the count of bytes of the varint at p within
        # n bytes (up to its last byte, at most 10: a tenth byte is the last a 64-bit value has, whatever its
        # continuation bit says; 0: the input ends first), whether the k-byte varint at p fits 64 bits (a tenth byte
        # holds bit 63 alone: 0 or 1), its value
        "iby_varint_len": body(
            e,
            e.let("w", ushr(v, e.n(7))),
            e.let("k", _c(e, 1, "t_usize")),
            _while(e, "l", e.not_(e.eq(e.v("w"), e.n(0))), mb.set(e.v("w"), ushr(e.v("w"), e.n(7))), _inc(e, "k")),
            ret_m(e, e.v("k")),
        ),
        "iby_varint_put": body(
            e,
            e.let("w", v),
            i0("i"),
            _while(
                e,
                "l",
                mb.as_(e.b(True), lo(e, "t_i1")),
                e.let("b", and_(e.v("w"), e.n(127))),
                mb.set(e.v("w"), ushr(e.v("w"), e.n(7))),
                e.if_only(
                    e.eq(e.v("w"), e.n(0)),
                    e.seq(mb.set(_at(e, "p", i), _wrap(e, e.v("b"), "t_u8")), e.mb.return_label("l")),
                ),
                mb.set(_at(e, "p", i), _wrap(e, or_(e.v("b"), e.n(128)), "t_u8")),
                _inc(e, "i"),
            ),
        ),
        "iby_varint_size": body(
            e,
            i0("i"),
            _while(
                e,
                "l",
                lt(i, e.v("n")),
                e.let("b", mb.as_(_at(e, "p", i), lo(e, "t_u64"))),
                e.if_only(
                    e.if_else(
                        e.eq(i, e.n(9)), mb.as_(e.b(True), lo(e, "t_i1")), e.eq(and_(e.v("b"), e.n(128)), e.n(0))
                    ),
                    ret_m(e, add(i, e.n(1))),
                ),
                _inc(e, "i"),
            ),
            ret_m(e, _c(e, 0, "t_usize")),
        ),
        "iby_varint_fits": body(
            e,
            e.if_only(lt(e.v("k"), e.n(10)), ret_m(e, mb.as_(e.b(True), lo(e, "t_i1")))),
            ret_m(e, mb.operator_le(_at(e, "p", e.n(9)), e.n(1))),
        ),
        "iby_varint_get": body(
            e,
            e.let("v", _c(e, 0, "t_u64")),
            i0("i"),
            _while(
                e,
                "l",
                lt(i, e.v("n")),
                e.let("b", mb.as_(_at(e, "p", i), lo(e, "t_u64"))),
                mb.set(v, or_(v, shl(and_(e.v("b"), e.n(127)), _wrap(e, mul(i, e.n(7)), "t_u64")))),
                _inc(e, "i"),
            ),
            ret_m(e, v),
        ),
        # `some` last index below `before` where the dn (1 or more) bytes at d start within the n bytes at p, `none`
        # when there is none (an occurrence starts before n - dn + 1)
        "iby_find_back": body(
            e,
            e.if_only(mb.operator_gt(e.v("dn"), e.v("n")), ret_m(e, _none(e))),
            e.let("i", add(sub(e.v("n"), e.v("dn")), e.n(1))),
            e.if_only(lt(e.v("before"), i), mb.set(i, e.v("before"))),
            _while(
                e,
                "l",
                mb.operator_gt(i, e.n(0)),
                mb.set(i, sub(i, e.n(1))),
                e.if_only(
                    e.call(lo(e, "iby_bytes_eq"), e.tup(add(e.v("p"), i), e.v("dn"), e.v("d"), e.v("dn"))),
                    ret_m(e, _some(e, i)),
                ),
            ),
            ret_m(e, _none(e)),
        ),
        # Fixups (regions a stream root places after the rest of it is written) are records in a byte buffer:
        # `end` (1 byte), `pos` and the region's length (usizes, as 8 bytes each, little-endian: FIXUP_HEAD bytes
        # of header), then the region's bytes. The length of the stream once they are placed: start-relative ones
        # extend it to their end, then it grows by the largest end distance.
        "iby_fixups_len": body(
            e,
            e.let("out", e.v("len")),
            e.let("tail", _c(e, 0, "t_usize")),
            i0("i"),
            _while(
                e,
                "l",
                lt(i, e.v("fn")),
                *_fixup_fields(e),
                e.if_else(
                    e.eq(e.v("fe"), e.n(0)),
                    e.if_only(
                        mb.operator_gt(add(e.v("fp"), e.v("fl")), e.v("out")),
                        mb.set(e.v("out"), add(e.v("fp"), e.v("fl"))),
                    ),
                    e.if_only(mb.operator_gt(e.v("fp"), e.v("tail")), mb.set(e.v("tail"), e.v("fp"))),
                ),
                mb.set(i, add(add(i, e.n(FIXUP_HEAD)), e.v("fl"))),
            ),
            ret_m(e, add(e.v("out"), e.v("tail"))),
        ),
        # each region copied to its place in the `len` bytes at out (already that long, zero past what was written):
        # a start-relative one at `pos`, an end-relative one `pos` before the end
        "iby_fixups_apply": body(
            e,
            i0("i"),
            _while(
                e,
                "l",
                lt(i, e.v("fn")),
                *_fixup_fields(e),
                e.let("at", e.if_else(e.eq(e.v("fe"), e.n(0)), e.v("fp"), sub(e.v("len"), e.v("fp")))),
                e.call(
                    lo(e, "iby_copy"),
                    e.tup(add(e.v("out"), e.v("at")), add(add(e.v("fx"), i), e.n(FIXUP_HEAD)), e.v("fl")),
                ),
                mb.set(i, add(add(i, e.n(FIXUP_HEAD)), e.v("fl"))),
            ),
        ),
        "iby_get_f64": f_get("t_f64", "t_pf64", 8),
        "iby_put_f64": f_put("t_f64", "t_pf64", 8),
        "iby_get_f32": f_get("t_f32", "t_pf32", 4),
        "iby_put_f32": f_put("t_f32", "t_pf32", 4),
    }


def _fixup_fields(e):
    """In a fixup function's loop: the fixup at `i` of the buffer `fx`: `fe` its end flag, `fp` its position, `fl`
    its region's length (usizes: the u64 fields hold what a usize was, so the wrap is exact)."""
    add = e.mb.operator_add

    def get(off, n):
        return e.call(
            lo(e, "iby_get_uint"),
            e.tup(add(add(e.v("fx"), e.v("i")), e.n(off)), e.n(n), e.mb.as_(e.b(False), lo(e, "t_i1"))),
        )

    return [
        e.let("fe", get(0, 1)),
        e.let("fp", _wrap(e, get(1, 8), "t_usize")),
        e.let("fl", _wrap(e, get(9, 8), "t_usize")),
    ]


def _utf8_body(e):
    """`iby_utf8_ok(p, n)`: each sequence a lead byte and its continuation bytes, the code point in range for its
    length (no overlong forms), not a surrogate, at most U+10FFFF."""
    mb = e.mb
    add, lt = mb.operator_add, mb.operator_lt
    and_, or_, shl = mb.operator_and, mb.operator_or, mb.operator_shl
    no = ret_m(e, mb.as_(e.b(False), lo(e, "t_i1")))

    def b(k):
        return mb.as_(_at(e, "p", add(e.v("i"), e.n(k))), lo(e, "t_i32"))

    def cont(k):
        return e.if_only(e.not_(e.eq(and_(b(k), e.n(192)), e.n(128))), no)

    return body(
        e,
        e.let("i", _c(e, 0, "t_usize")),
        _while(
            e,
            "l",
            lt(e.v("i"), e.v("n")),
            e.let("c", b(0)),
            e.if_else(
                lt(e.v("c"), e.n(128)),
                mb.set(e.v("i"), add(e.v("i"), e.n(1))),
                e.seq(
                    e.let(
                        "len",
                        e.if_else(
                            e.eq(and_(e.v("c"), e.n(224)), e.n(192)),
                            _c(e, 2, "t_usize"),
                            e.if_else(
                                e.eq(and_(e.v("c"), e.n(240)), e.n(224)),
                                _c(e, 3, "t_usize"),
                                e.if_else(
                                    e.eq(and_(e.v("c"), e.n(248)), e.n(240)), _c(e, 4, "t_usize"), _c(e, 0, "t_usize")
                                ),
                            ),
                        ),
                    ),
                    e.if_only(e.eq(e.v("len"), e.n(0)), no),
                    e.if_only(mb.operator_gt(add(e.v("i"), e.v("len")), e.v("n")), no),
                    cont(1),
                    e.if_only(mb.operator_ge(e.v("len"), e.n(3)), cont(2)),
                    e.if_only(e.eq(e.v("len"), e.n(4)), cont(3)),
                    e.let(
                        "cp",
                        e.if_else(
                            e.eq(e.v("len"), e.n(2)),
                            or_(shl(and_(e.v("c"), e.n(31)), e.n(6)), and_(b(1), e.n(63))),
                            e.if_else(
                                e.eq(e.v("len"), e.n(3)),
                                or_(
                                    or_(shl(and_(e.v("c"), e.n(15)), e.n(12)), shl(and_(b(1), e.n(63)), e.n(6))),
                                    and_(b(2), e.n(63)),
                                ),
                                or_(
                                    or_(
                                        or_(shl(and_(e.v("c"), e.n(7)), e.n(18)), shl(and_(b(1), e.n(63)), e.n(12))),
                                        shl(and_(b(2), e.n(63)), e.n(6)),
                                    ),
                                    and_(b(3), e.n(63)),
                                ),
                            ),
                        ),
                    ),
                    e.let(
                        "min",
                        e.if_else(
                            e.eq(e.v("len"), e.n(2)),
                            _c(e, 128, "t_i32"),
                            e.if_else(e.eq(e.v("len"), e.n(3)), _c(e, 2048, "t_i32"), _c(e, 65536, "t_i32")),
                        ),
                    ),
                    e.if_only(lt(e.v("cp"), e.v("min")), no),
                    e.if_only(mb.operator_gt(e.v("cp"), e.n(0x10FFFF)), no),
                    e.if_only(
                        e.if_else(
                            mb.operator_ge(e.v("cp"), e.n(0xD800)),
                            mb.operator_le(e.v("cp"), e.n(0xDFFF)),
                            mb.as_(e.b(False), lo(e, "t_i1")),
                        ),
                        no,
                    ),
                    mb.set(e.v("i"), add(e.v("i"), e.v("len"))),
                ),
            ),
        ),
        ret_m(e, mb.as_(e.b(True), lo(e, "t_i1"))),
    )
