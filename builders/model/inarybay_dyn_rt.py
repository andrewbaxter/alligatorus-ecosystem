"""inarybay-dynamic.atz, part one: what generated code calls at run time: the reader and writer objects and the byte,
integer, bit field, float, text and varint helpers (the crate's runtime crate). See inarybay_dynamic.py."""

from ..eco_mb import p
from ..target_mb import body, ret_m

# Runtime functions of the set, declared ahead.
FUNCTIONS = [
    "zeros",
    "sublist",
    "copy_into",
    "concat",
    "bytes_eq",
    "int_from_bytes",
    "int_to_bytes",
    "bits_get",
    "bits_set",
    "sign_extend",
    "fits",
    "utf8",
    "text",
    "double_from_bits",
    "double_to_bits",
    "float_from_bits",
    "float_to_bits",
    "varint_read",
    "varint_bytes",
    "zigzag_encode",
    "zigzag_decode",
    "apply_fixups",
    "find_back",
    "kind_name",
    "error_text",
    "custom_error",
]


def _l(e, n):
    return e.mb.as_(e.n(n), e.mb.types_long())


def _wl(e, x):
    """An int as a long."""
    return e.call_m(x, "wrap", e.mb.types_long())


# The error kinds: tag -> payload fields (name, int/long/str). Reading: `eof` (the input ended before `needed`
# bytes), `unterminated` (it ended before a delimiter), `before_start` (a region `distance` bytes before the end of
# a shorter stream), `varint` (a varint overflowing 64 bits), `magic` (a const that did not match), `tag` (an enum tag
# no variant takes), `utf8`, `mismatch` (an `assert_eq`), `unconsumed` (a sized or scanned region read `consumed` of
# its `len` bytes), `not_found` (no signature found by a scan). Writing: `range` (`value` doesn't fit in `bits` bits),
# `length` (a fixed byte field given `len` bytes, not `expected`), `count` (a fixed array of `len` elements, not
# `expected`), `inconsistent` (two derived values differ), `region` (a region of `len` bytes with `room` for fewer).
# `custom`: a custom node's function failed (`detail` its own text).
ERROR_KINDS = {
    "eof": [("needed", "int")],
    "unterminated": [],
    "before_start": [("distance", "int")],
    "varint": [],
    "magic": [],
    "tag": [],
    "utf8": [],
    "mismatch": [],
    "unconsumed": [("consumed", "int"), ("len", "int")],
    "not_found": [],
    "range": [("value", "long"), ("bits", "int")],
    "length": [("len", "int"), ("expected", "int")],
    "count": [("len", "int"), ("expected", "int")],
    "inconsistent": [],
    "region": [("len", "int"), ("room", "int")],
    "custom": [("detail", "str")],
}


def records(e, L, top):
    """The error, the context a custom function is given, a varint read's outcome and a positioned region."""
    for name in ["err", "ctx", "varint", "fixup"]:
        L.record(top, name)
    # the error's kind: a union over the failures a codec reports, each variant's payload what that failure knows
    L.union(top, "ekind")
    for kind, fields in ERROR_KINDS.items():
        L.record(top, "ek_" + kind)
        L.impl(
            top,
            "ek_" + kind,
            *[p(name, {"int": L.int_t(), "long": L.long_t(), "str": L.str_t()}[t_]) for name, t_ in fields]
        )
        L.variant(top, "ekind", kind, "ek_" + kind)
    L.impl(top, "err", p("kind", L.UT("ekind")), p("node", L.str_t()), p("offset", L.opt_t(L.int_t())))
    L.impl(top, "ctx", p("node", L.str_t()), p("offset", L.int_t()), p("writing", L.bool_t()))
    # status: 0 read, 1 the input ended, 2 the value overflows 64 bits
    L.impl(top, "varint", p("status", L.int_t()), p("value", L.long_t()), p("len", L.int_t()))
    # a region written out of sequence: at `pos` from the start, or `pos` before the end (`end`)
    L.impl(top, "fixup", p("end", L.bool_t()), p("pos", L.int_t()), p("bytes", L.ubytes_t()))


def objects(e, L, top):
    """The reader and the writer: objects (a record passed to a function is a copy, so a position kept in one would
    not advance for the caller; a method mutates the object itself)."""
    obytes = L.opt_t(L.ubytes_t())
    top.append(e.let("reader", e.def_object(e.v("d"), "inarybay reader")))
    top.append(
        e.object_impl(e.v("reader"), e.rec(p("bytes", L.ubytes_t()), p("pos", L.int_t()), p("end_tail", L.int_t())))
    )
    top.append(e.let("writer", e.def_object(e.v("d"), "inarybay writer")))
    top.append(e.object_impl(e.v("writer"), e.rec(p("out", L.ubytes_t()))))
    inner = lambda *xs: e.fld(e.v("inner"), *xs)  # noqa: E731
    pos, data = inner("pos"), inner("bytes")

    def method(obj, name, arg_t, ret, body_):
        ret_t = e.option_type_some(ret) if ret is not None else e.option_type_none()
        top.append(e.method_impl(e.v(obj), name, arg_t, ret_t, e.mb.opt_none_type(), e.stage(body_)))

    # read(n): the next n bytes, none when fewer remain (nothing is consumed then)
    method(
        "reader",
        "read",
        L.int_t(),
        obytes,
        body(
            e,
            e.if_only(
                e.mb.operator_gt(e.mb.operator_add(pos, e.v("arg")), L.length(data)), ret_m(e, L.none(L.ubytes_t()))
            ),
            e.let("__out", L.call("sublist", data, pos, e.v("arg"))),
            e.mb.set(pos, e.mb.operator_add(pos, e.v("arg"))),
            ret_m(e, L.some(L.ubytes_t(), e.v("__out"))),
        ),
    )
    method(
        "reader",
        "read_all",
        e.tup(),
        L.ubytes_t(),
        e.seq(
            e.let("__out", L.call("sublist", data, pos, e.mb.operator_sub(L.length(data), pos))),
            e.mb.set(pos, L.length(data)),
            e.ret(e.v("__out")),
        ),
    )
    # read_delimited(delim): the bytes before the delimiter (both consumed), none at the end of input without it
    method(
        "reader",
        "read_delimited",
        L.ubytes_t(),
        obytes,
        body(
            e,
            e.let("__n", L.length(e.v("arg"))),
            e.let("__i", pos),
            L.while_(
                "__l",
                e.mb.operator_le(e.mb.operator_add(e.v("__i"), e.v("__n")), L.length(data)),
                e.if_only(
                    L.call("bytes_eq", L.call("sublist", data, e.v("__i"), e.v("__n")), e.v("arg")),
                    e.seq(
                        e.let("__out", L.call("sublist", data, pos, e.mb.operator_sub(e.v("__i"), pos))),
                        e.mb.set(pos, e.mb.operator_add(e.v("__i"), e.v("__n"))),
                        ret_m(e, L.some(L.ubytes_t(), e.v("__out"))),
                    ),
                ),
                e.incr(e.v("__i")),
            ),
            ret_m(e, L.none(L.ubytes_t())),
        ),
    )
    method("reader", "at_eof", e.tup(), L.bool_t(), e.seq(e.ret(e.mb.operator_ge(pos, L.length(data)))))
    method("reader", "pos", e.tup(), L.int_t(), e.seq(e.ret(pos)))
    method("reader", "seek", L.int_t(), None, e.mb.set(pos, e.v("arg")))
    method("reader", "len", e.tup(), L.int_t(), e.seq(e.ret(L.length(data))))
    method("reader", "data", e.tup(), L.ubytes_t(), e.seq(e.ret(data)))
    # the largest distance from the end of any end-relative region read so far (a sized region must end its
    # sequential contents where that tail starts)
    method("reader", "end_tail", e.tup(), L.int_t(), e.seq(e.ret(inner("end_tail"))))
    method(
        "reader",
        "tail_at_least",
        L.int_t(),
        None,
        e.if_only(e.mb.operator_gt(e.v("arg"), inner("end_tail")), e.mb.set(inner("end_tail"), e.v("arg"))),
    )
    out = inner("out")
    method("writer", "write", L.ubytes_t(), None, e.foreach(e.v("arg"), "__b", e.push(out, e.v("__b"))))
    method("writer", "bytes", e.tup(), L.ubytes_t(), e.seq(e.ret(out)))
    method("writer", "len", e.tup(), L.int_t(), e.seq(e.ret(L.length(out))))


def functions(e, L, top):
    ub = L.ubyte_t()
    a = L.argn
    L.func(
        top,
        "zeros",
        L.int_t(),
        L.ubytes_t(),
        e.seq(
            e.let("__out", L.new_list(ub)),
            L.for_range("__l", "__i", e.v("arg"), e.push(e.v("__out"), e.mb.as_(e.n(0), ub))),
            e.ret(e.v("__out")),
        ),
    )
    L.func(
        top,
        "sublist",
        e.tup(L.ubytes_t(), L.int_t(), L.int_t()),
        L.ubytes_t(),
        e.seq(
            e.let("__out", L.new_list(ub)),
            L.for_range("__l", "__i", a(2), e.push(e.v("__out"), L.get(a(0), e.mb.operator_add(a(1), e.v("__i"))))),
            e.ret(e.v("__out")),
        ),
    )
    L.func(
        top,
        "copy_into",
        e.tup(L.ubytes_t(), L.int_t(), L.ubytes_t()),
        None,
        L.for_range(
            "__l", "__i", L.length(a(2)), L.set_at(a(0), e.mb.operator_add(a(1), e.v("__i")), L.get(a(2), e.v("__i")))
        ),
    )
    L.func(
        top,
        "concat",
        e.tup(L.ubytes_t(), L.ubytes_t()),
        L.ubytes_t(),
        e.seq(
            e.let("__out", L.new_list(ub)),
            e.foreach(a(0), "__b", e.push(e.v("__out"), e.v("__b"))),
            e.foreach(a(1), "__b", e.push(e.v("__out"), e.v("__b"))),
            e.ret(e.v("__out")),
        ),
    )
    L.func(
        top,
        "bytes_eq",
        e.tup(L.ubytes_t(), L.ubytes_t()),
        L.bool_t(),
        body(
            e,
            e.if_only(e.not_(e.eq(L.length(a(0)), L.length(a(1)))), ret_m(e, L.false())),
            L.for_range(
                "__l",
                "__i",
                L.length(a(0)),
                e.if_only(e.not_(e.eq(L.get(a(0), e.v("__i")), L.get(a(1), e.v("__i")))), ret_m(e, L.false())),
            ),
            ret_m(e, L.true()),
        ),
    )
    # int_from_bytes((bytes, start, len, big, signed)) -> long: the integer of `len` whole bytes from `start`,
    # sign-extended when signed and narrower than 64 bits
    L.func(
        top,
        "int_from_bytes",
        e.tup(L.ubytes_t(), L.int_t(), L.int_t(), L.bool_t(), L.bool_t()),
        L.long_t(),
        e.seq(
            e.let("__v", _l(e, 0)),
            L.for_range(
                "__l",
                "__i",
                a(2),
                # the byte at position i in significance order: big-endian the first byte is the most significant
                e.let(
                    "__at",
                    e.if_else(
                        a(3),
                        e.mb.operator_add(a(1), e.v("__i")),
                        e.mb.operator_sub(e.mb.operator_add(a(1), a(2)), e.mb.operator_add(e.v("__i"), e.int_of(1))),
                    ),
                ),
                e.mb.set(
                    e.v("__v"),
                    e.mb.operator_or(e.mb.operator_shl(e.v("__v"), _l(e, 8)), _wl(e, L.get(a(0), e.v("__at")))),
                ),
            ),
            e.ret(
                e.if_else(
                    a(4),
                    L.call("sign_extend", e.v("__v"), e.mb.operator_mul(a(2), e.int_of(8))),
                    e.v("__v"),
                )
            ),
        ),
    )
    # int_to_bytes((dest, start, len, big, value)): the low `len` bytes of `value` into dest
    L.func(
        top,
        "int_to_bytes",
        e.tup(L.ubytes_t(), L.int_t(), L.int_t(), L.bool_t(), L.long_t()),
        None,
        e.seq(
            e.let("__v", a(4)),
            L.for_range(
                "__l",
                "__i",
                a(2),
                e.let(
                    "__at",
                    e.if_else(
                        a(3),
                        e.mb.operator_sub(e.mb.operator_add(a(1), a(2)), e.mb.operator_add(e.v("__i"), e.int_of(1))),
                        e.mb.operator_add(a(1), e.v("__i")),
                    ),
                ),
                L.set_at(a(0), e.v("__at"), e.call_m(e.mb.operator_and(e.v("__v"), _l(e, 255)), "wrap", ub)),
                e.mb.set(e.v("__v"), e.mb.operator_ushr(e.v("__v"), _l(e, 8))),
            ),
        ),
    )
    # bits_get((seg, start, len, msb)) -> long: `len` bits from bit `start`; msb-first, bit 0 is the most
    # significant bit of byte 0 and the value is assembled most significant bit first (network order); otherwise
    # bit 0 is the least significant bit of byte 0 and bit i of the value is bit start + i
    bit_at = lambda i: e.mb.operator_and(  # noqa: E731
        e.mb.operator_ushr(
            _wl(e, L.get(a(0), e.mb.operator_div(i, e.int_of(8)))),
            _wl(
                e,
                e.if_else(
                    a(3),
                    e.mb.operator_sub(e.int_of(7), e.mb.operator_mod(i, e.int_of(8))),
                    e.mb.operator_mod(i, e.int_of(8)),
                ),
            ),
        ),
        _l(e, 1),
    )
    L.func(
        top,
        "bits_get",
        e.tup(L.ubytes_t(), L.int_t(), L.int_t(), L.bool_t()),
        L.long_t(),
        e.seq(
            e.let("__v", _l(e, 0)),
            L.for_range(
                "__l",
                "__i",
                a(2),
                e.let("__bit", bit_at(e.mb.operator_add(a(1), e.v("__i")))),
                e.mb.set(
                    e.v("__v"),
                    e.if_else(
                        a(3),
                        e.mb.operator_or(e.mb.operator_shl(e.v("__v"), _l(e, 1)), e.v("__bit")),
                        e.mb.operator_or(e.v("__v"), e.mb.operator_shl(e.v("__bit"), _wl(e, e.v("__i")))),
                    ),
                ),
            ),
            e.ret(e.v("__v")),
        ),
    )
    # bits_set((seg, start, len, msb, value)): the low `len` bits of `value` into the field (bits outside it kept)
    L.func(
        top,
        "bits_set",
        e.tup(L.ubytes_t(), L.int_t(), L.int_t(), L.bool_t(), L.long_t()),
        None,
        L.for_range(
            "__l",
            "__i",
            a(2),
            e.let(
                "__bit",
                e.mb.operator_and(
                    e.mb.operator_ushr(
                        a(4),
                        _wl(
                            e,
                            e.if_else(
                                a(3), e.mb.operator_sub(e.mb.operator_sub(a(2), e.int_of(1)), e.v("__i")), e.v("__i")
                            ),
                        ),
                    ),
                    _l(e, 1),
                ),
            ),
            e.let("__pos", e.mb.operator_add(a(1), e.v("__i"))),
            e.let(
                "__shift",
                _wl(
                    e,
                    e.if_else(
                        a(3),
                        e.mb.operator_sub(e.int_of(7), e.mb.operator_mod(e.v("__pos"), e.int_of(8))),
                        e.mb.operator_mod(e.v("__pos"), e.int_of(8)),
                    ),
                ),
            ),
            e.let("__at", e.mb.operator_div(e.v("__pos"), e.int_of(8))),
            e.let("__old", _wl(e, L.get(a(0), e.v("__at")))),
            e.let(
                "__new",
                e.mb.operator_or(
                    e.mb.operator_and(e.v("__old"), e.mb.operator_bit_not(e.mb.operator_shl(_l(e, 1), e.v("__shift")))),
                    e.mb.operator_shl(e.v("__bit"), e.v("__shift")),
                ),
            ),
            L.set_at(a(0), e.v("__at"), e.call_m(e.mb.operator_and(e.v("__new"), _l(e, 255)), "wrap", ub)),
        ),
    )
    # sign_extend((v, bits)): the low `bits` bits of v as a signed value
    L.func(
        top,
        "sign_extend",
        e.tup(L.long_t(), L.int_t()),
        L.long_t(),
        body(
            e,
            e.if_only(e.mb.operator_ge(a(1), e.int_of(64)), ret_m(e, a(0))),
            e.let("__sign", e.mb.operator_shl(_l(e, 1), _wl(e, e.mb.operator_sub(a(1), e.int_of(1))))),
            e.let("__mask", e.mb.operator_sub(e.mb.operator_shl(_l(e, 1), _wl(e, a(1))), _l(e, 1))),
            e.let("__v", e.mb.operator_and(a(0), e.v("__mask"))),
            ret_m(
                e,
                e.if_else(
                    e.eq(e.mb.operator_and(e.v("__v"), e.v("__sign")), _l(e, 0)),
                    e.v("__v"),
                    e.mb.operator_or(e.v("__v"), e.mb.operator_bit_not(e.v("__mask"))),
                ),
            ),
        ),
    )
    # fits((v, bits, signed)): v is representable in `bits` bits
    L.func(
        top,
        "fits",
        e.tup(L.long_t(), L.int_t(), L.bool_t()),
        L.bool_t(),
        body(
            e,
            e.if_only(e.mb.operator_ge(a(1), e.int_of(64)), ret_m(e, L.true())),
            e.if_only(
                a(2),
                e.seq(
                    e.let("__lim", e.mb.operator_shl(_l(e, 1), _wl(e, e.mb.operator_sub(a(1), e.int_of(1))))),
                    ret_m(
                        e,
                        L.and_(
                            e.mb.operator_ge(a(0), e.mb.operator_neg(e.v("__lim"))),
                            e.mb.operator_lt(a(0), e.v("__lim")),
                        ),
                    ),
                ),
            ),
            ret_m(e, e.eq(e.mb.operator_ushr(a(0), _wl(e, a(1))), _l(e, 0))),
        ),
    )
    L.func(
        top,
        "utf8",
        L.str_t(),
        L.ubytes_t(),
        e.seq(
            e.let("__out", L.new_list(ub)),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), e.v("arg")),
                "__sb",
                e.push(e.v("__out"), e.call_m(e.v("__sb"), "wrap", ub)),
            ),
            e.ret(e.v("__out")),
        ),
    )
    # text(bytes): the UTF-8 text, none when it is not UTF-8
    L.func(
        top,
        "text",
        L.ubytes_t(),
        L.opt_t(L.str_t()),
        e.seq(
            e.let("__signed", L.new_list(e.mb.types_byte())),
            e.foreach(e.v("arg"), "__b", e.push(e.v("__signed"), e.call_m(e.v("__b"), "wrap", e.mb.types_byte()))),
            e.ret(e.call(e.eval_builtin("str_from_utf8"), e.v("__signed"))),
        ),
    )
    for name, builtin, in_t, out_t in [
        ("double_from_bits", "double_from_bits", L.long_t(), e.types_double()),
        ("double_to_bits", "double_to_bits", e.types_double(), L.long_t()),
        ("float_from_bits", "float_from_bits", L.int_t(), e.types_float()),
        ("float_to_bits", "float_to_bits", e.types_float(), L.int_t()),
    ]:
        L.func(top, name, in_t, out_t, e.seq(e.ret(e.call(e.eval_builtin(builtin), e.v("arg")))))
    # varint_read(reader) -> varint: an unsigned LEB128 integer (up to 10 bytes)
    vt = L.rt("varint")
    L.func(
        top,
        "varint_read",
        e.fld(e.v("reader"), "type"),
        L.T("varint"),
        body(
            e,
            e.let("__v", _l(e, 0)),
            e.let("__n", e.int_of(0)),
            L.while_(
                "__l",
                L.true(),
                e.let(
                    "__b",
                    e.match_of(
                        e.call_m(e.v("arg"), "read", e.int_of(1)),
                        "__rb",
                        None,
                        p("some", _wl(e, L.first(e.v("__rb")))),
                        p(
                            "none",
                            ret_m(
                                e,
                                e.mb.as_(
                                    e.rec(p("status", e.int_of(1)), p("value", _l(e, 0)), p("len", e.v("__n"))), vt
                                ),
                            ),
                        ),
                    ),
                ),
                e.if_only(
                    L.and_(e.eq(e.v("__n"), e.int_of(9)), e.mb.operator_gt(e.v("__b"), _l(e, 1))),
                    ret_m(e, e.mb.as_(e.rec(p("status", e.int_of(2)), p("value", _l(e, 0)), p("len", e.v("__n"))), vt)),
                ),
                e.mb.set(
                    e.v("__v"),
                    e.mb.operator_or(
                        e.v("__v"),
                        e.mb.operator_shl(
                            e.mb.operator_and(e.v("__b"), _l(e, 0x7F)),
                            _wl(e, e.mb.operator_mul(e.int_of(7), e.v("__n"))),
                        ),
                    ),
                ),
                e.incr(e.v("__n")),
                e.if_only(
                    e.eq(e.mb.operator_and(e.v("__b"), _l(e, 0x80)), _l(e, 0)),
                    ret_m(
                        e, e.mb.as_(e.rec(p("status", e.int_of(0)), p("value", e.v("__v")), p("len", e.v("__n"))), vt)
                    ),
                ),
                e.if_only(
                    e.eq(e.v("__n"), e.int_of(10)),
                    ret_m(e, e.mb.as_(e.rec(p("status", e.int_of(2)), p("value", _l(e, 0)), p("len", e.v("__n"))), vt)),
                ),
            ),
            ret_m(e, e.mb.as_(e.rec(p("status", e.int_of(2)), p("value", _l(e, 0)), p("len", e.v("__n"))), vt)),
        ),
    )
    L.func(
        top,
        "varint_bytes",
        L.long_t(),
        L.ubytes_t(),
        body(
            e,
            e.let("__out", L.new_list(ub)),
            e.let("__v", e.v("arg")),
            L.while_(
                "__l",
                L.true(),
                e.let("__b", e.mb.operator_and(e.v("__v"), _l(e, 0x7F))),
                e.mb.set(e.v("__v"), e.mb.operator_ushr(e.v("__v"), _l(e, 7))),
                e.if_only(
                    e.eq(e.v("__v"), _l(e, 0)),
                    e.seq(e.push(e.v("__out"), e.call_m(e.v("__b"), "wrap", ub)), ret_m(e, e.v("__out"))),
                ),
                e.push(e.v("__out"), e.call_m(e.mb.operator_or(e.v("__b"), _l(e, 0x80)), "wrap", ub)),
            ),
            ret_m(e, e.v("__out")),
        ),
    )
    L.func(
        top,
        "zigzag_encode",
        L.long_t(),
        L.long_t(),
        e.seq(
            e.ret(e.mb.operator_xor(e.mb.operator_shl(e.v("arg"), _l(e, 1)), e.mb.operator_shr(e.v("arg"), _l(e, 63))))
        ),
    )
    L.func(
        top,
        "zigzag_decode",
        L.long_t(),
        L.long_t(),
        e.seq(
            e.ret(
                e.mb.operator_xor(
                    e.mb.operator_ushr(e.v("arg"), _l(e, 1)),
                    e.mb.operator_neg(e.mb.operator_and(e.v("arg"), _l(e, 1))),
                )
            )
        ),
    )
    # apply_fixups((writer, fixups)): each region placed at its position in the written bytes (extended with zeros
    # where a region lands past the end): start-relative ones first, then the stream is extended by the largest end
    # distance and each end-relative one placed that far from the new end
    w_out = e.call_m0(a(0), "bytes")
    place = lambda pos_, bytes_: e.seq(  # noqa: E731
        e.let("__end", e.mb.operator_add(pos_, L.length(bytes_))),
        L.while_(
            "__grow",
            e.mb.operator_lt(L.length(e.v("__out")), e.v("__end")),
            e.push(e.v("__out"), e.mb.as_(e.n(0), ub)),
        ),
        L.call("copy_into", e.v("__out"), pos_, bytes_),
    )
    L.func(
        top,
        "apply_fixups",
        e.tup(e.fld(e.v("writer"), "type"), e.list_type(L.T("fixup"))),
        None,
        e.mb.labeled(
            "m",
            e.seq(
                e.let("__out", w_out),
                e.let("__tail", e.rec(p("v", e.int_of(0)))),
                e.foreach(
                    a(1),
                    "__f",
                    e.if_else(
                        e.fld(e.v("__f"), "end"),
                        e.if_only(
                            e.mb.operator_gt(e.fld(e.v("__f"), "pos"), e.fld(e.v("__tail"), "v")),
                            e.mb.set(e.fld(e.v("__tail"), "v"), e.fld(e.v("__f"), "pos")),
                        ),
                        place(e.fld(e.v("__f"), "pos"), e.fld(e.v("__f"), "bytes")),
                    ),
                ),
                e.if_only(e.eq(e.fld(e.v("__tail"), "v"), e.int_of(0)), e.mb.return_label("m")),
                e.let("__len", e.mb.operator_add(L.length(e.v("__out")), e.fld(e.v("__tail"), "v"))),
                L.while_(
                    "__ext",
                    e.mb.operator_lt(L.length(e.v("__out")), e.v("__len")),
                    e.push(e.v("__out"), e.mb.as_(e.n(0), ub)),
                ),
                e.foreach(
                    a(1),
                    "__f",
                    e.if_only(
                        e.fld(e.v("__f"), "end"),
                        place(e.mb.operator_sub(e.v("__len"), e.fld(e.v("__f"), "pos")), e.fld(e.v("__f"), "bytes")),
                    ),
                ),
            ),
        ),
    )
    # kind_name(kind): the error kind's tag
    L.func(
        top,
        "kind_name",
        L.UT("ekind"),
        L.str_t(),
        e.seq(e.ret(e.match_of(e.v("arg"), "__k", None, *[p(kind, e.dstr(kind)) for kind in ERROR_KINDS]))),
    )
    # error_text(err): a description of the error, for people
    k = e.v("__k")
    texts = {
        "eof": [e.s("the input ended before "), e.to_str(e.fld(k, "needed")), e.s(" bytes")],
        "unterminated": [e.s("the input ended before the delimiter")],
        "before_start": [
            e.s("a region starts "),
            e.to_str(e.fld(k, "distance")),
            e.s(" bytes before the end of a shorter stream"),
        ],
        "varint": [e.s("a varint overflows 64 bits")],
        "magic": [e.s("magic value mismatch")],
        "tag": [e.s("unknown variant tag")],
        "utf8": [e.s("invalid utf8")],
        "mismatch": [e.s("the two values differ")],
        "unconsumed": [
            e.s("region not fully consumed: "),
            e.to_str(e.fld(k, "consumed")),
            e.s(" of "),
            e.to_str(e.fld(k, "len")),
            e.s(" bytes read"),
        ],
        "not_found": [e.s("no valid match for the signature near the end")],
        "range": [
            e.s("value "),
            e.to_str(e.fld(k, "value")),
            e.s(" doesn't fit in "),
            e.to_str(e.fld(k, "bits")),
            e.s(" bits"),
        ],
        "length": [
            e.s("a fixed byte field given "),
            e.to_str(e.fld(k, "len")),
            e.s(" bytes, not "),
            e.to_str(e.fld(k, "expected")),
        ],
        "count": [
            e.s("the array has "),
            e.to_str(e.fld(k, "len")),
            e.s(" elements but the format requires exactly "),
            e.to_str(e.fld(k, "expected")),
        ],
        "inconsistent": [e.s("a derived value is inconsistent with the one produced first")],
        "region": [
            e.s("the region is "),
            e.to_str(e.fld(k, "len")),
            e.s(" bytes but has room for "),
            e.to_str(e.fld(k, "room")),
        ],
        "custom": [e.fld(k, "detail")],
    }
    assert set(texts) == set(ERROR_KINDS)
    at = e.match_of(
        e.fld(e.v("arg"), "offset"),
        "__o",
        None,
        p("some", e.cat(e.s(" at offset "), e.to_str(e.v("__o")))),
        p("none", e.dstr("")),
    )
    L.func(
        top,
        "error_text",
        L.T("err"),
        L.str_t(),
        e.seq(
            e.let(
                "__t",
                e.match_of(
                    e.fld(e.v("arg"), "kind"), "__k", None, *[p(kind, e.cat(*parts)) for kind, parts in texts.items()]
                ),
            ),
            e.ret(e.cat(e.v("__t"), e.s(" (node "), e.fld(e.v("arg"), "node"), at, e.s(")"))),
        ),
    )
    # custom_error({node, offset, detail}): the error a custom node's function throws
    L.func(
        top,
        "custom_error",
        e.rec(p("node", L.str_t()), p("offset", L.opt_t(L.int_t())), p("detail", L.str_t())),
        L.T("err"),
        e.seq(
            e.ret(
                L.mk(
                    "err",
                    p("kind", L.uv("ekind", "custom", L.mk("ek_custom", p("detail", L.arg("detail"))))),
                    p("node", L.arg("node")),
                    p("offset", L.arg("offset")),
                )
            )
        ),
    )
    # find_back((window, signature, before)): the last index below `before` (and at least 0) where `signature`
    # starts in `window`, -1 when there is none
    L.func(
        top,
        "find_back",
        e.tup(L.ubytes_t(), L.ubytes_t(), L.int_t()),
        L.int_t(),
        body(
            e,
            e.let("__i", e.mb.operator_sub(a(2), e.int_of(1))),
            e.let("__last", e.mb.operator_sub(L.length(a(0)), L.length(a(1)))),
            e.if_only(e.mb.operator_gt(e.v("__i"), e.v("__last")), e.mb.set(e.v("__i"), e.v("__last"))),
            L.while_(
                "__l",
                e.mb.operator_ge(e.v("__i"), e.int_of(0)),
                e.if_only(
                    L.call("bytes_eq", L.call("sublist", a(0), e.v("__i"), L.length(a(1))), a(1)), ret_m(e, e.v("__i"))
                ),
                e.mb.set(e.v("__i"), e.mb.operator_sub(e.v("__i"), e.int_of(1))),
            ),
            ret_m(e, e.int_of(-1)),
        ),
    )
