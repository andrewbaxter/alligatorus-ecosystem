"""inarybay-dynamic.atz, part one: what generated code calls at run time: the reader and writer objects and the byte,
integer, bit field, float, text and varint helpers (the crate's runtime crate). See inarybay_dynamic.py."""

from ..eco_mb import entry
from ..target_mb import body, return_method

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


def _l(builder, n):
    return builder.module_builder.as_(builder.number(n), builder.module_builder.types_long())


def _wl(builder, x):
    """An int as a long."""
    return builder.call_method(x, "wrap", builder.module_builder.types_long())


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


def records(builder, L, top):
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
            *[entry(name, {"int": L.int_t(), "long": L.long_t(), "str": L.str_t()}[t_]) for name, t_ in fields]
        )
        L.variant(top, "ekind", kind, "ek_" + kind)
    L.impl(top, "err", entry("kind", L.UT("ekind")), entry("node", L.str_t()), entry("offset", L.opt_t(L.int_t())))
    L.impl(top, "ctx", entry("node", L.str_t()), entry("offset", L.int_t()), entry("writing", L.bool_t()))
    # status: 0 read, 1 the input ended, 2 the value overflows 64 bits
    L.impl(top, "varint", entry("status", L.int_t()), entry("value", L.long_t()), entry("len", L.int_t()))
    # a region written out of sequence: at `pos` from the start, or `pos` before the end (`end`)
    L.impl(top, "fixup", entry("end", L.bool_t()), entry("pos", L.int_t()), entry("bytes", L.ubytes_t()))


def objects(builder, L, top):
    """The reader and the writer: objects (a record passed to a function is a copy, so a position kept in one would
    not advance for the caller; a method mutates the object itself)."""
    obytes = L.opt_t(L.ubytes_t())
    top.append(builder.let("reader", builder.define_object(builder.use("d"), "inarybay reader")))
    top.append(
        builder.object_implementation(
            builder.use("reader"),
            builder.record(entry("bytes", L.ubytes_t()), entry("pos", L.int_t()), entry("end_tail", L.int_t())),
        )
    )
    top.append(builder.let("writer", builder.define_object(builder.use("d"), "inarybay writer")))
    top.append(builder.object_implementation(builder.use("writer"), builder.record(entry("out", L.ubytes_t()))))
    inner = lambda *xs: builder.field(builder.use("inner"), *xs)  # noqa: E731
    pos, data = inner("pos"), inner("bytes")

    def method(obj, name, arg_t, ret, body_):
        ret_t = builder.option_type_some(ret) if ret is not None else builder.option_type_none()
        top.append(
            builder.method_implementation(
                builder.use(obj), name, arg_t, ret_t, builder.module_builder.option_none_type(), builder.stage(body_)
            )
        )

    # read(n): the next n bytes, none when fewer remain (nothing is consumed then)
    method(
        "reader",
        "read",
        L.int_t(),
        obytes,
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_gt(
                    builder.module_builder.operator_add(pos, builder.use("arg")), L.length(data)
                ),
                return_method(builder, L.none(L.ubytes_t())),
            ),
            builder.let("__out", L.call("sublist", data, pos, builder.use("arg"))),
            builder.module_builder.set(pos, builder.module_builder.operator_add(pos, builder.use("arg"))),
            return_method(builder, L.some(L.ubytes_t(), builder.use("__out"))),
        ),
    )
    method(
        "reader",
        "read_all",
        builder.tuple(),
        L.ubytes_t(),
        builder.sequence(
            builder.let(
                "__out", L.call("sublist", data, pos, builder.module_builder.operator_sub(L.length(data), pos))
            ),
            builder.module_builder.set(pos, L.length(data)),
            builder.return_(builder.use("__out")),
        ),
    )
    # read_delimited(delim): the bytes before the delimiter (both consumed), none at the end of input without it
    method(
        "reader",
        "read_delimited",
        L.ubytes_t(),
        obytes,
        body(
            builder,
            builder.let("__n", L.length(builder.use("arg"))),
            builder.let("__i", pos),
            L.while_(
                "__l",
                builder.module_builder.operator_le(
                    builder.module_builder.operator_add(builder.use("__i"), builder.use("__n")), L.length(data)
                ),
                builder.if_only(
                    L.call(
                        "bytes_eq", L.call("sublist", data, builder.use("__i"), builder.use("__n")), builder.use("arg")
                    ),
                    builder.sequence(
                        builder.let(
                            "__out",
                            L.call("sublist", data, pos, builder.module_builder.operator_sub(builder.use("__i"), pos)),
                        ),
                        builder.module_builder.set(
                            pos, builder.module_builder.operator_add(builder.use("__i"), builder.use("__n"))
                        ),
                        return_method(builder, L.some(L.ubytes_t(), builder.use("__out"))),
                    ),
                ),
                builder.increment(builder.use("__i")),
            ),
            return_method(builder, L.none(L.ubytes_t())),
        ),
    )
    method(
        "reader",
        "at_eof",
        builder.tuple(),
        L.bool_t(),
        builder.sequence(builder.return_(builder.module_builder.operator_ge(pos, L.length(data)))),
    )
    method("reader", "pos", builder.tuple(), L.int_t(), builder.sequence(builder.return_(pos)))
    method("reader", "seek", L.int_t(), None, builder.module_builder.set(pos, builder.use("arg")))
    method("reader", "len", builder.tuple(), L.int_t(), builder.sequence(builder.return_(L.length(data))))
    method("reader", "data", builder.tuple(), L.ubytes_t(), builder.sequence(builder.return_(data)))
    # the largest distance from the end of any end-relative region read so far (a sized region must end its
    # sequential contents where that tail starts)
    method("reader", "end_tail", builder.tuple(), L.int_t(), builder.sequence(builder.return_(inner("end_tail"))))
    method(
        "reader",
        "tail_at_least",
        L.int_t(),
        None,
        builder.if_only(
            builder.module_builder.operator_gt(builder.use("arg"), inner("end_tail")),
            builder.module_builder.set(inner("end_tail"), builder.use("arg")),
        ),
    )
    out = inner("out")
    method(
        "writer",
        "write",
        L.ubytes_t(),
        None,
        builder.foreach(builder.use("arg"), "__b", builder.push(out, builder.use("__b"))),
    )
    method("writer", "bytes", builder.tuple(), L.ubytes_t(), builder.sequence(builder.return_(out)))
    method("writer", "len", builder.tuple(), L.int_t(), builder.sequence(builder.return_(L.length(out))))


def functions(builder, L, top):
    ub = L.ubyte_t()
    a = L.argn
    L.func(
        top,
        "zeros",
        L.int_t(),
        L.ubytes_t(),
        builder.sequence(
            builder.let("__out", L.new_list(ub)),
            L.for_range(
                "__l",
                "__i",
                builder.use("arg"),
                builder.push(builder.use("__out"), builder.module_builder.as_(builder.number(0), ub)),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    L.func(
        top,
        "sublist",
        builder.tuple(L.ubytes_t(), L.int_t(), L.int_t()),
        L.ubytes_t(),
        builder.sequence(
            builder.let("__out", L.new_list(ub)),
            L.for_range(
                "__l",
                "__i",
                a(2),
                builder.push(
                    builder.use("__out"), L.get(a(0), builder.module_builder.operator_add(a(1), builder.use("__i")))
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    L.func(
        top,
        "copy_into",
        builder.tuple(L.ubytes_t(), L.int_t(), L.ubytes_t()),
        None,
        L.for_range(
            "__l",
            "__i",
            L.length(a(2)),
            L.set_at(
                a(0), builder.module_builder.operator_add(a(1), builder.use("__i")), L.get(a(2), builder.use("__i"))
            ),
        ),
    )
    L.func(
        top,
        "concat",
        builder.tuple(L.ubytes_t(), L.ubytes_t()),
        L.ubytes_t(),
        builder.sequence(
            builder.let("__out", L.new_list(ub)),
            builder.foreach(a(0), "__b", builder.push(builder.use("__out"), builder.use("__b"))),
            builder.foreach(a(1), "__b", builder.push(builder.use("__out"), builder.use("__b"))),
            builder.return_(builder.use("__out")),
        ),
    )
    L.func(
        top,
        "bytes_eq",
        builder.tuple(L.ubytes_t(), L.ubytes_t()),
        L.bool_t(),
        body(
            builder,
            builder.if_only(
                builder.not_(builder.equal(L.length(a(0)), L.length(a(1)))), return_method(builder, L.false())
            ),
            L.for_range(
                "__l",
                "__i",
                L.length(a(0)),
                builder.if_only(
                    builder.not_(builder.equal(L.get(a(0), builder.use("__i")), L.get(a(1), builder.use("__i")))),
                    return_method(builder, L.false()),
                ),
            ),
            return_method(builder, L.true()),
        ),
    )
    # int_from_bytes((bytes, start, len, big, signed)) -> long: the integer of `len` whole bytes from `start`,
    # sign-extended when signed and narrower than 64 bits
    L.func(
        top,
        "int_from_bytes",
        builder.tuple(L.ubytes_t(), L.int_t(), L.int_t(), L.bool_t(), L.bool_t()),
        L.long_t(),
        builder.sequence(
            builder.let("__v", _l(builder, 0)),
            L.for_range(
                "__l",
                "__i",
                a(2),
                # the byte at position i in significance order: big-endian the first byte is the most significant
                builder.let(
                    "__at",
                    builder.if_else(
                        a(3),
                        builder.module_builder.operator_add(a(1), builder.use("__i")),
                        builder.module_builder.operator_sub(
                            builder.module_builder.operator_add(a(1), a(2)),
                            builder.module_builder.operator_add(builder.use("__i"), builder.int_of(1)),
                        ),
                    ),
                ),
                builder.module_builder.set(
                    builder.use("__v"),
                    builder.module_builder.operator_or(
                        builder.module_builder.operator_shl(builder.use("__v"), _l(builder, 8)),
                        _wl(builder, L.get(a(0), builder.use("__at"))),
                    ),
                ),
            ),
            builder.return_(
                builder.if_else(
                    a(4),
                    L.call(
                        "sign_extend", builder.use("__v"), builder.module_builder.operator_mul(a(2), builder.int_of(8))
                    ),
                    builder.use("__v"),
                )
            ),
        ),
    )
    # int_to_bytes((dest, start, len, big, value)): the low `len` bytes of `value` into dest
    L.func(
        top,
        "int_to_bytes",
        builder.tuple(L.ubytes_t(), L.int_t(), L.int_t(), L.bool_t(), L.long_t()),
        None,
        builder.sequence(
            builder.let("__v", a(4)),
            L.for_range(
                "__l",
                "__i",
                a(2),
                builder.let(
                    "__at",
                    builder.if_else(
                        a(3),
                        builder.module_builder.operator_sub(
                            builder.module_builder.operator_add(a(1), a(2)),
                            builder.module_builder.operator_add(builder.use("__i"), builder.int_of(1)),
                        ),
                        builder.module_builder.operator_add(a(1), builder.use("__i")),
                    ),
                ),
                L.set_at(
                    a(0),
                    builder.use("__at"),
                    builder.call_method(
                        builder.module_builder.operator_and(builder.use("__v"), _l(builder, 255)), "wrap", ub
                    ),
                ),
                builder.module_builder.set(
                    builder.use("__v"), builder.module_builder.operator_ushr(builder.use("__v"), _l(builder, 8))
                ),
            ),
        ),
    )
    # bits_get((seg, start, len, msb)) -> long: `len` bits from bit `start`; msb-first, bit 0 is the most
    # significant bit of byte 0 and the value is assembled most significant bit first (network order); otherwise
    # bit 0 is the least significant bit of byte 0 and bit i of the value is bit start + i
    bit_at = lambda i: builder.module_builder.operator_and(  # noqa: E731
        builder.module_builder.operator_ushr(
            _wl(builder, L.get(a(0), builder.module_builder.operator_div(i, builder.int_of(8)))),
            _wl(
                builder,
                builder.if_else(
                    a(3),
                    builder.module_builder.operator_sub(
                        builder.int_of(7), builder.module_builder.operator_mod(i, builder.int_of(8))
                    ),
                    builder.module_builder.operator_mod(i, builder.int_of(8)),
                ),
            ),
        ),
        _l(builder, 1),
    )
    L.func(
        top,
        "bits_get",
        builder.tuple(L.ubytes_t(), L.int_t(), L.int_t(), L.bool_t()),
        L.long_t(),
        builder.sequence(
            builder.let("__v", _l(builder, 0)),
            L.for_range(
                "__l",
                "__i",
                a(2),
                builder.let("__bit", bit_at(builder.module_builder.operator_add(a(1), builder.use("__i")))),
                builder.module_builder.set(
                    builder.use("__v"),
                    builder.if_else(
                        a(3),
                        builder.module_builder.operator_or(
                            builder.module_builder.operator_shl(builder.use("__v"), _l(builder, 1)),
                            builder.use("__bit"),
                        ),
                        builder.module_builder.operator_or(
                            builder.use("__v"),
                            builder.module_builder.operator_shl(builder.use("__bit"), _wl(builder, builder.use("__i"))),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("__v")),
        ),
    )
    # bits_set((seg, start, len, msb, value)): the low `len` bits of `value` into the field (bits outside it kept)
    L.func(
        top,
        "bits_set",
        builder.tuple(L.ubytes_t(), L.int_t(), L.int_t(), L.bool_t(), L.long_t()),
        None,
        L.for_range(
            "__l",
            "__i",
            a(2),
            builder.let(
                "__bit",
                builder.module_builder.operator_and(
                    builder.module_builder.operator_ushr(
                        a(4),
                        _wl(
                            builder,
                            builder.if_else(
                                a(3),
                                builder.module_builder.operator_sub(
                                    builder.module_builder.operator_sub(a(2), builder.int_of(1)), builder.use("__i")
                                ),
                                builder.use("__i"),
                            ),
                        ),
                    ),
                    _l(builder, 1),
                ),
            ),
            builder.let("__pos", builder.module_builder.operator_add(a(1), builder.use("__i"))),
            builder.let(
                "__shift",
                _wl(
                    builder,
                    builder.if_else(
                        a(3),
                        builder.module_builder.operator_sub(
                            builder.int_of(7),
                            builder.module_builder.operator_mod(builder.use("__pos"), builder.int_of(8)),
                        ),
                        builder.module_builder.operator_mod(builder.use("__pos"), builder.int_of(8)),
                    ),
                ),
            ),
            builder.let("__at", builder.module_builder.operator_div(builder.use("__pos"), builder.int_of(8))),
            builder.let("__old", _wl(builder, L.get(a(0), builder.use("__at")))),
            builder.let(
                "__new",
                builder.module_builder.operator_or(
                    builder.module_builder.operator_and(
                        builder.use("__old"),
                        builder.module_builder.operator_bit_not(
                            builder.module_builder.operator_shl(_l(builder, 1), builder.use("__shift"))
                        ),
                    ),
                    builder.module_builder.operator_shl(builder.use("__bit"), builder.use("__shift")),
                ),
            ),
            L.set_at(
                a(0),
                builder.use("__at"),
                builder.call_method(
                    builder.module_builder.operator_and(builder.use("__new"), _l(builder, 255)), "wrap", ub
                ),
            ),
        ),
    )
    # sign_extend((v, bits)): the low `bits` bits of v as a signed value
    L.func(
        top,
        "sign_extend",
        builder.tuple(L.long_t(), L.int_t()),
        L.long_t(),
        body(
            builder,
            builder.if_only(builder.module_builder.operator_ge(a(1), builder.int_of(64)), return_method(builder, a(0))),
            builder.let(
                "__sign",
                builder.module_builder.operator_shl(
                    _l(builder, 1), _wl(builder, builder.module_builder.operator_sub(a(1), builder.int_of(1)))
                ),
            ),
            builder.let(
                "__mask",
                builder.module_builder.operator_sub(
                    builder.module_builder.operator_shl(_l(builder, 1), _wl(builder, a(1))), _l(builder, 1)
                ),
            ),
            builder.let("__v", builder.module_builder.operator_and(a(0), builder.use("__mask"))),
            return_method(
                builder,
                builder.if_else(
                    builder.equal(
                        builder.module_builder.operator_and(builder.use("__v"), builder.use("__sign")), _l(builder, 0)
                    ),
                    builder.use("__v"),
                    builder.module_builder.operator_or(
                        builder.use("__v"), builder.module_builder.operator_bit_not(builder.use("__mask"))
                    ),
                ),
            ),
        ),
    )
    # fits((v, bits, signed)): v is representable in `bits` bits
    L.func(
        top,
        "fits",
        builder.tuple(L.long_t(), L.int_t(), L.bool_t()),
        L.bool_t(),
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_ge(a(1), builder.int_of(64)), return_method(builder, L.true())
            ),
            builder.if_only(
                a(2),
                builder.sequence(
                    builder.let(
                        "__lim",
                        builder.module_builder.operator_shl(
                            _l(builder, 1), _wl(builder, builder.module_builder.operator_sub(a(1), builder.int_of(1)))
                        ),
                    ),
                    return_method(
                        builder,
                        L.and_(
                            builder.module_builder.operator_ge(
                                a(0), builder.module_builder.operator_neg(builder.use("__lim"))
                            ),
                            builder.module_builder.operator_lt(a(0), builder.use("__lim")),
                        ),
                    ),
                ),
            ),
            return_method(
                builder, builder.equal(builder.module_builder.operator_ushr(a(0), _wl(builder, a(1))), _l(builder, 0))
            ),
        ),
    )
    L.func(
        top,
        "utf8",
        L.str_t(),
        L.ubytes_t(),
        builder.sequence(
            builder.let("__out", L.new_list(ub)),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "__sb",
                builder.push(builder.use("__out"), builder.call_method(builder.use("__sb"), "wrap", ub)),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    # text(bytes): the UTF-8 text, none when it is not UTF-8
    L.func(
        top,
        "text",
        L.ubytes_t(),
        L.opt_t(L.str_t()),
        builder.sequence(
            builder.let("__signed", L.new_list(builder.module_builder.types_byte())),
            builder.foreach(
                builder.use("arg"),
                "__b",
                builder.push(
                    builder.use("__signed"),
                    builder.call_method(builder.use("__b"), "wrap", builder.module_builder.types_byte()),
                ),
            ),
            builder.return_(builder.call(builder.eval_builtin("str_from_utf8"), builder.use("__signed"))),
        ),
    )
    for name, builtin, in_t, out_t in [
        ("double_from_bits", "double_from_bits", L.long_t(), builder.types_double()),
        ("double_to_bits", "double_to_bits", builder.types_double(), L.long_t()),
        ("float_from_bits", "float_from_bits", L.int_t(), builder.types_float()),
        ("float_to_bits", "float_to_bits", builder.types_float(), L.int_t()),
    ]:
        L.func(
            top,
            name,
            in_t,
            out_t,
            builder.sequence(builder.return_(builder.call(builder.eval_builtin(builtin), builder.use("arg")))),
        )
    # varint_read(reader) -> varint: an unsigned LEB128 integer (up to 10 bytes)
    vt = L.rt("varint")
    L.func(
        top,
        "varint_read",
        builder.field(builder.use("reader"), "type"),
        L.T("varint"),
        body(
            builder,
            builder.let("__v", _l(builder, 0)),
            builder.let("__n", builder.int_of(0)),
            L.while_(
                "__l",
                L.true(),
                builder.let(
                    "__b",
                    builder.match_of(
                        builder.call_method(builder.use("arg"), "read", builder.int_of(1)),
                        "__rb",
                        None,
                        entry("some", _wl(builder, L.first(builder.use("__rb")))),
                        entry(
                            "none",
                            return_method(
                                builder,
                                builder.module_builder.as_(
                                    builder.record(
                                        entry("status", builder.int_of(1)),
                                        entry("value", _l(builder, 0)),
                                        entry("len", builder.use("__n")),
                                    ),
                                    vt,
                                ),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    L.and_(
                        builder.equal(builder.use("__n"), builder.int_of(9)),
                        builder.module_builder.operator_gt(builder.use("__b"), _l(builder, 1)),
                    ),
                    return_method(
                        builder,
                        builder.module_builder.as_(
                            builder.record(
                                entry("status", builder.int_of(2)),
                                entry("value", _l(builder, 0)),
                                entry("len", builder.use("__n")),
                            ),
                            vt,
                        ),
                    ),
                ),
                builder.module_builder.set(
                    builder.use("__v"),
                    builder.module_builder.operator_or(
                        builder.use("__v"),
                        builder.module_builder.operator_shl(
                            builder.module_builder.operator_and(builder.use("__b"), _l(builder, 0x7F)),
                            _wl(builder, builder.module_builder.operator_mul(builder.int_of(7), builder.use("__n"))),
                        ),
                    ),
                ),
                builder.increment(builder.use("__n")),
                builder.if_only(
                    builder.equal(
                        builder.module_builder.operator_and(builder.use("__b"), _l(builder, 0x80)), _l(builder, 0)
                    ),
                    return_method(
                        builder,
                        builder.module_builder.as_(
                            builder.record(
                                entry("status", builder.int_of(0)),
                                entry("value", builder.use("__v")),
                                entry("len", builder.use("__n")),
                            ),
                            vt,
                        ),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.use("__n"), builder.int_of(10)),
                    return_method(
                        builder,
                        builder.module_builder.as_(
                            builder.record(
                                entry("status", builder.int_of(2)),
                                entry("value", _l(builder, 0)),
                                entry("len", builder.use("__n")),
                            ),
                            vt,
                        ),
                    ),
                ),
            ),
            return_method(
                builder,
                builder.module_builder.as_(
                    builder.record(
                        entry("status", builder.int_of(2)),
                        entry("value", _l(builder, 0)),
                        entry("len", builder.use("__n")),
                    ),
                    vt,
                ),
            ),
        ),
    )
    L.func(
        top,
        "varint_bytes",
        L.long_t(),
        L.ubytes_t(),
        body(
            builder,
            builder.let("__out", L.new_list(ub)),
            builder.let("__v", builder.use("arg")),
            L.while_(
                "__l",
                L.true(),
                builder.let("__b", builder.module_builder.operator_and(builder.use("__v"), _l(builder, 0x7F))),
                builder.module_builder.set(
                    builder.use("__v"), builder.module_builder.operator_ushr(builder.use("__v"), _l(builder, 7))
                ),
                builder.if_only(
                    builder.equal(builder.use("__v"), _l(builder, 0)),
                    builder.sequence(
                        builder.push(builder.use("__out"), builder.call_method(builder.use("__b"), "wrap", ub)),
                        return_method(builder, builder.use("__out")),
                    ),
                ),
                builder.push(
                    builder.use("__out"),
                    builder.call_method(
                        builder.module_builder.operator_or(builder.use("__b"), _l(builder, 0x80)), "wrap", ub
                    ),
                ),
            ),
            return_method(builder, builder.use("__out")),
        ),
    )
    L.func(
        top,
        "zigzag_encode",
        L.long_t(),
        L.long_t(),
        builder.sequence(
            builder.return_(
                builder.module_builder.operator_xor(
                    builder.module_builder.operator_shl(builder.use("arg"), _l(builder, 1)),
                    builder.module_builder.operator_shr(builder.use("arg"), _l(builder, 63)),
                )
            )
        ),
    )
    L.func(
        top,
        "zigzag_decode",
        L.long_t(),
        L.long_t(),
        builder.sequence(
            builder.return_(
                builder.module_builder.operator_xor(
                    builder.module_builder.operator_ushr(builder.use("arg"), _l(builder, 1)),
                    builder.module_builder.operator_neg(
                        builder.module_builder.operator_and(builder.use("arg"), _l(builder, 1))
                    ),
                )
            )
        ),
    )
    # apply_fixups((writer, fixups)): each region placed at its position in the written bytes (extended with zeros
    # where a region lands past the end): start-relative ones first, then the stream is extended by the largest end
    # distance and each end-relative one placed that far from the new end
    w_out = builder.call_method_no_argument(a(0), "bytes")
    place = lambda pos_, bytes_: builder.sequence(  # noqa: E731
        builder.let("__end", builder.module_builder.operator_add(pos_, L.length(bytes_))),
        L.while_(
            "__grow",
            builder.module_builder.operator_lt(L.length(builder.use("__out")), builder.use("__end")),
            builder.push(builder.use("__out"), builder.module_builder.as_(builder.number(0), ub)),
        ),
        L.call("copy_into", builder.use("__out"), pos_, bytes_),
    )
    L.func(
        top,
        "apply_fixups",
        builder.tuple(builder.field(builder.use("writer"), "type"), builder.list_type(L.T("fixup"))),
        None,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.let("__out", w_out),
                builder.let("__tail", builder.record(entry("v", builder.int_of(0)))),
                builder.foreach(
                    a(1),
                    "__f",
                    builder.if_else(
                        builder.field(builder.use("__f"), "end"),
                        builder.if_only(
                            builder.module_builder.operator_gt(
                                builder.field(builder.use("__f"), "pos"), builder.field(builder.use("__tail"), "v")
                            ),
                            builder.module_builder.set(
                                builder.field(builder.use("__tail"), "v"), builder.field(builder.use("__f"), "pos")
                            ),
                        ),
                        place(builder.field(builder.use("__f"), "pos"), builder.field(builder.use("__f"), "bytes")),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.field(builder.use("__tail"), "v"), builder.int_of(0)),
                    builder.module_builder.return_label("m"),
                ),
                builder.let(
                    "__len",
                    builder.module_builder.operator_add(
                        L.length(builder.use("__out")), builder.field(builder.use("__tail"), "v")
                    ),
                ),
                L.while_(
                    "__ext",
                    builder.module_builder.operator_lt(L.length(builder.use("__out")), builder.use("__len")),
                    builder.push(builder.use("__out"), builder.module_builder.as_(builder.number(0), ub)),
                ),
                builder.foreach(
                    a(1),
                    "__f",
                    builder.if_only(
                        builder.field(builder.use("__f"), "end"),
                        place(
                            builder.module_builder.operator_sub(
                                builder.use("__len"), builder.field(builder.use("__f"), "pos")
                            ),
                            builder.field(builder.use("__f"), "bytes"),
                        ),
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
        builder.sequence(
            builder.return_(
                builder.match_of(
                    builder.use("arg"),
                    "__k",
                    None,
                    *[entry(kind, builder.string_constant(kind)) for kind in ERROR_KINDS]
                )
            )
        ),
    )
    # error_text(err): a description of the error, for people
    k = builder.use("__k")
    texts = {
        "eof": [
            builder.string("the input ended before "),
            builder.to_string(builder.field(k, "needed")),
            builder.string(" bytes"),
        ],
        "unterminated": [builder.string("the input ended before the delimiter")],
        "before_start": [
            builder.string("a region starts "),
            builder.to_string(builder.field(k, "distance")),
            builder.string(" bytes before the end of a shorter stream"),
        ],
        "varint": [builder.string("a varint overflows 64 bits")],
        "magic": [builder.string("magic value mismatch")],
        "tag": [builder.string("unknown variant tag")],
        "utf8": [builder.string("invalid utf8")],
        "mismatch": [builder.string("the two values differ")],
        "unconsumed": [
            builder.string("region not fully consumed: "),
            builder.to_string(builder.field(k, "consumed")),
            builder.string(" of "),
            builder.to_string(builder.field(k, "len")),
            builder.string(" bytes read"),
        ],
        "not_found": [builder.string("no valid match for the signature near the end")],
        "range": [
            builder.string("value "),
            builder.to_string(builder.field(k, "value")),
            builder.string(" doesn't fit in "),
            builder.to_string(builder.field(k, "bits")),
            builder.string(" bits"),
        ],
        "length": [
            builder.string("a fixed byte field given "),
            builder.to_string(builder.field(k, "len")),
            builder.string(" bytes, not "),
            builder.to_string(builder.field(k, "expected")),
        ],
        "count": [
            builder.string("the array has "),
            builder.to_string(builder.field(k, "len")),
            builder.string(" elements but the format requires exactly "),
            builder.to_string(builder.field(k, "expected")),
        ],
        "inconsistent": [builder.string("a derived value is inconsistent with the one produced first")],
        "region": [
            builder.string("the region is "),
            builder.to_string(builder.field(k, "len")),
            builder.string(" bytes but has room for "),
            builder.to_string(builder.field(k, "room")),
        ],
        "custom": [builder.field(k, "detail")],
    }
    assert set(texts) == set(ERROR_KINDS)
    at = builder.match_of(
        builder.field(builder.use("arg"), "offset"),
        "__o",
        None,
        entry("some", builder.concatenate(builder.string(" at offset "), builder.to_string(builder.use("__o")))),
        entry("none", builder.string_constant("")),
    )
    L.func(
        top,
        "error_text",
        L.T("err"),
        L.str_t(),
        builder.sequence(
            builder.let(
                "__t",
                builder.match_of(
                    builder.field(builder.use("arg"), "kind"),
                    "__k",
                    None,
                    *[entry(kind, builder.concatenate(*parts)) for kind, parts in texts.items()]
                ),
            ),
            builder.return_(
                builder.concatenate(
                    builder.use("__t"),
                    builder.string(" (node "),
                    builder.field(builder.use("arg"), "node"),
                    at,
                    builder.string(")"),
                )
            ),
        ),
    )
    # custom_error({node, offset, detail}): the error a custom node's function throws
    L.func(
        top,
        "custom_error",
        builder.record(entry("node", L.str_t()), entry("offset", L.opt_t(L.int_t())), entry("detail", L.str_t())),
        L.T("err"),
        builder.sequence(
            builder.return_(
                L.mk(
                    "err",
                    entry("kind", L.uv("ekind", "custom", L.mk("ek_custom", entry("detail", L.arg("detail"))))),
                    entry("node", L.arg("node")),
                    entry("offset", L.arg("offset")),
                )
            )
        ),
    )
    # find_back((window, signature, before)): the last index below `before` (and at least 0) where `signature`
    # starts in `window`, -1 when there is none
    L.func(
        top,
        "find_back",
        builder.tuple(L.ubytes_t(), L.ubytes_t(), L.int_t()),
        L.int_t(),
        body(
            builder,
            builder.let("__i", builder.module_builder.operator_sub(a(2), builder.int_of(1))),
            builder.let("__last", builder.module_builder.operator_sub(L.length(a(0)), L.length(a(1)))),
            builder.if_only(
                builder.module_builder.operator_gt(builder.use("__i"), builder.use("__last")),
                builder.module_builder.set(builder.use("__i"), builder.use("__last")),
            ),
            L.while_(
                "__l",
                builder.module_builder.operator_ge(builder.use("__i"), builder.int_of(0)),
                builder.if_only(
                    L.call("bytes_eq", L.call("sublist", a(0), builder.use("__i"), L.length(a(1))), a(1)),
                    return_method(builder, builder.use("__i")),
                ),
                builder.module_builder.set(
                    builder.use("__i"), builder.module_builder.operator_sub(builder.use("__i"), builder.int_of(1))
                ),
            ),
            return_method(builder, builder.int_of(-1)),
        ),
    )
