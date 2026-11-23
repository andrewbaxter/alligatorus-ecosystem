"""inarybay-dynamic.atz, part one: what generated code calls dynamically: the reader and writer objects and the byte,
integer, bit field, float, text and varint helpers (the crate's runtime crate). See inarybay_dynamic.py."""

from ..eco_mb import entry
from ..target_mb import body, return_method

# Dynamic helper functions of the set, declared ahead.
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


def _long(builder, number):
    return builder.module_builder.as_(builder.number(number), builder.module_builder.types_long())


def _wrap_long(builder, value):
    """An int as a long."""
    return builder.call_method(value, "wrap", builder.module_builder.types_long())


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


def records(builder, library, top):
    """The error, the context a custom function is given, a varint read's outcome and a positioned region."""
    for name in ["err", "ctx", "varint", "fixup"]:
        library.record(top, name)
    # the error's kind: a union over the failures a codec reports, each variant's payload what that failure knows
    library.union(top, "ekind")
    for kind, fields in ERROR_KINDS.items():
        library.record(top, "ek_" + kind)
        library.implement(
            top,
            "ek_" + kind,
            *[
                entry(
                    name,
                    {"int": library.int_type(), "long": library.long_type(), "str": library.string_type()}[type_name],
                )
                for name, type_name in fields
            ]
        )
        library.variant(top, "ekind", kind, "ek_" + kind)
    library.implement(
        top,
        "err",
        entry("kind", library.union_type("ekind")),
        entry("node", library.string_type()),
        entry("offset", library.option_type(library.int_type())),
    )
    library.implement(
        top,
        "ctx",
        entry("node", library.string_type()),
        entry("offset", library.int_type()),
        entry("writing", library.bool_type()),
    )
    # status: 0 read, 1 the input ended, 2 the value overflows 64 bits
    library.implement(
        top,
        "varint",
        entry("status", library.int_type()),
        entry("value", library.long_type()),
        entry("len", library.int_type()),
    )
    # a region written out of sequence: at `pos` from the start, or `pos` before the end (`end`)
    library.implement(
        top,
        "fixup",
        entry("end", library.bool_type()),
        entry("pos", library.int_type()),
        entry("bytes", library.ubytes_type()),
    )


def objects(builder, library, top):
    """The reader and the writer: objects (a record passed to a function is a copy, so a position kept in one would
    not advance for the caller; a method mutates the object itself)."""
    optional_bytes = library.option_type(library.ubytes_type())
    top.append(builder.let("reader", builder.define_object(builder.use("d"), "inarybay reader")))
    top.append(
        builder.object_implementation(
            builder.use("reader"),
            builder.record(
                entry("bytes", library.ubytes_type()),
                entry("pos", library.int_type()),
                entry("end_tail", library.int_type()),
            ),
        )
    )
    top.append(builder.let("writer", builder.define_object(builder.use("d"), "inarybay writer")))
    top.append(
        builder.object_implementation(builder.use("writer"), builder.record(entry("out", library.ubytes_type())))
    )

    def inner(*keys):
        return builder.field(builder.use("inner"), *keys)

    position, data = inner("pos"), inner("bytes")

    def method(object_name, name, argument_type, result_type, body_):
        return_option = builder.option_type_some(result_type) if result_type is not None else builder.option_type_none()
        top.append(
            builder.method_implementation(
                builder.use(object_name),
                name,
                argument_type,
                return_option,
                builder.module_builder.option_none_type(),
                builder.stage(body_),
            )
        )

    # read(n): the next n bytes, none when fewer remain (nothing is consumed then)
    method(
        "reader",
        "read",
        library.int_type(),
        optional_bytes,
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_gt(
                    builder.module_builder.operator_add(position, builder.use("arg")), library.length(data)
                ),
                return_method(builder, library.none(library.ubytes_type())),
            ),
            builder.let("__out", library.call("sublist", data, position, builder.use("arg"))),
            builder.module_builder.set(position, builder.module_builder.operator_add(position, builder.use("arg"))),
            return_method(builder, library.some(library.ubytes_type(), builder.use("__out"))),
        ),
    )
    method(
        "reader",
        "read_all",
        builder.tuple(),
        library.ubytes_type(),
        builder.sequence(
            builder.let(
                "__out",
                library.call(
                    "sublist", data, position, builder.module_builder.operator_sub(library.length(data), position)
                ),
            ),
            builder.module_builder.set(position, library.length(data)),
            builder.return_(builder.use("__out")),
        ),
    )
    # read_delimited(delim): the bytes before the delimiter (both consumed), none at the end of input without it
    method(
        "reader",
        "read_delimited",
        library.ubytes_type(),
        optional_bytes,
        body(
            builder,
            builder.let("__n", library.length(builder.use("arg"))),
            builder.let("__i", position),
            library.while_(
                "__l",
                builder.module_builder.operator_le(
                    builder.module_builder.operator_add(builder.use("__i"), builder.use("__n")), library.length(data)
                ),
                builder.if_only(
                    library.call(
                        "bytes_eq",
                        library.call("sublist", data, builder.use("__i"), builder.use("__n")),
                        builder.use("arg"),
                    ),
                    builder.sequence(
                        builder.let(
                            "__out",
                            library.call(
                                "sublist",
                                data,
                                position,
                                builder.module_builder.operator_sub(builder.use("__i"), position),
                            ),
                        ),
                        builder.module_builder.set(
                            position, builder.module_builder.operator_add(builder.use("__i"), builder.use("__n"))
                        ),
                        return_method(builder, library.some(library.ubytes_type(), builder.use("__out"))),
                    ),
                ),
                builder.increment(builder.use("__i")),
            ),
            return_method(builder, library.none(library.ubytes_type())),
        ),
    )
    method(
        "reader",
        "at_eof",
        builder.tuple(),
        library.bool_type(),
        builder.sequence(builder.return_(builder.module_builder.operator_ge(position, library.length(data)))),
    )
    method("reader", "pos", builder.tuple(), library.int_type(), builder.sequence(builder.return_(position)))
    method("reader", "seek", library.int_type(), None, builder.module_builder.set(position, builder.use("arg")))
    method(
        "reader", "len", builder.tuple(), library.int_type(), builder.sequence(builder.return_(library.length(data)))
    )
    method("reader", "data", builder.tuple(), library.ubytes_type(), builder.sequence(builder.return_(data)))
    # the largest distance from the end of any end-relative region read so far (a sized region must end its
    # sequential contents where that tail starts)
    method(
        "reader", "end_tail", builder.tuple(), library.int_type(), builder.sequence(builder.return_(inner("end_tail")))
    )
    method(
        "reader",
        "tail_at_least",
        library.int_type(),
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
        library.ubytes_type(),
        None,
        builder.foreach(builder.use("arg"), "__b", builder.push(out, builder.use("__b"))),
    )
    method("writer", "bytes", builder.tuple(), library.ubytes_type(), builder.sequence(builder.return_(out)))
    method("writer", "len", builder.tuple(), library.int_type(), builder.sequence(builder.return_(library.length(out))))


def functions(builder, library, top):
    ubyte = library.ubyte_type()
    argument_element = library.argument_element
    library.define_function(
        top,
        "zeros",
        library.int_type(),
        library.ubytes_type(),
        builder.sequence(
            builder.let("__out", library.new_list(ubyte)),
            library.for_range(
                "__l",
                "__i",
                builder.use("arg"),
                builder.push(builder.use("__out"), builder.module_builder.as_(builder.number(0), ubyte)),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    library.define_function(
        top,
        "sublist",
        builder.tuple(library.ubytes_type(), library.int_type(), library.int_type()),
        library.ubytes_type(),
        builder.sequence(
            builder.let("__out", library.new_list(ubyte)),
            library.for_range(
                "__l",
                "__i",
                argument_element(2),
                builder.push(
                    builder.use("__out"),
                    library.get(
                        argument_element(0),
                        builder.module_builder.operator_add(argument_element(1), builder.use("__i")),
                    ),
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    library.define_function(
        top,
        "copy_into",
        builder.tuple(library.ubytes_type(), library.int_type(), library.ubytes_type()),
        None,
        library.for_range(
            "__l",
            "__i",
            library.length(argument_element(2)),
            library.set_at(
                argument_element(0),
                builder.module_builder.operator_add(argument_element(1), builder.use("__i")),
                library.get(argument_element(2), builder.use("__i")),
            ),
        ),
    )
    library.define_function(
        top,
        "concat",
        builder.tuple(library.ubytes_type(), library.ubytes_type()),
        library.ubytes_type(),
        builder.sequence(
            builder.let("__out", library.new_list(ubyte)),
            builder.foreach(argument_element(0), "__b", builder.push(builder.use("__out"), builder.use("__b"))),
            builder.foreach(argument_element(1), "__b", builder.push(builder.use("__out"), builder.use("__b"))),
            builder.return_(builder.use("__out")),
        ),
    )
    library.define_function(
        top,
        "bytes_eq",
        builder.tuple(library.ubytes_type(), library.ubytes_type()),
        library.bool_type(),
        body(
            builder,
            builder.if_only(
                builder.not_(builder.equal(library.length(argument_element(0)), library.length(argument_element(1)))),
                return_method(builder, library.false()),
            ),
            library.for_range(
                "__l",
                "__i",
                library.length(argument_element(0)),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            library.get(argument_element(0), builder.use("__i")),
                            library.get(argument_element(1), builder.use("__i")),
                        )
                    ),
                    return_method(builder, library.false()),
                ),
            ),
            return_method(builder, library.true()),
        ),
    )
    # int_from_bytes((bytes, start, len, big, signed)) -> long: the integer of `len` whole bytes from `start`,
    # sign-extended when signed and narrower than 64 bits
    library.define_function(
        top,
        "int_from_bytes",
        builder.tuple(
            library.ubytes_type(), library.int_type(), library.int_type(), library.bool_type(), library.bool_type()
        ),
        library.long_type(),
        builder.sequence(
            builder.let("__v", _long(builder, 0)),
            library.for_range(
                "__l",
                "__i",
                argument_element(2),
                # the byte at position i in significance order: big-endian the first byte is the most significant
                builder.let(
                    "__at",
                    builder.if_else(
                        argument_element(3),
                        builder.module_builder.operator_add(argument_element(1), builder.use("__i")),
                        builder.module_builder.operator_sub(
                            builder.module_builder.operator_add(argument_element(1), argument_element(2)),
                            builder.module_builder.operator_add(builder.use("__i"), builder.int_of(1)),
                        ),
                    ),
                ),
                builder.module_builder.set(
                    builder.use("__v"),
                    builder.module_builder.operator_or(
                        builder.module_builder.operator_shl(builder.use("__v"), _long(builder, 8)),
                        _wrap_long(builder, library.get(argument_element(0), builder.use("__at"))),
                    ),
                ),
            ),
            builder.return_(
                builder.if_else(
                    argument_element(4),
                    library.call(
                        "sign_extend",
                        builder.use("__v"),
                        builder.module_builder.operator_mul(argument_element(2), builder.int_of(8)),
                    ),
                    builder.use("__v"),
                )
            ),
        ),
    )
    # int_to_bytes((dest, start, len, big, value)): the low `len` bytes of `value` into dest
    library.define_function(
        top,
        "int_to_bytes",
        builder.tuple(
            library.ubytes_type(), library.int_type(), library.int_type(), library.bool_type(), library.long_type()
        ),
        None,
        builder.sequence(
            builder.let("__v", argument_element(4)),
            library.for_range(
                "__l",
                "__i",
                argument_element(2),
                builder.let(
                    "__at",
                    builder.if_else(
                        argument_element(3),
                        builder.module_builder.operator_sub(
                            builder.module_builder.operator_add(argument_element(1), argument_element(2)),
                            builder.module_builder.operator_add(builder.use("__i"), builder.int_of(1)),
                        ),
                        builder.module_builder.operator_add(argument_element(1), builder.use("__i")),
                    ),
                ),
                library.set_at(
                    argument_element(0),
                    builder.use("__at"),
                    builder.call_method(
                        builder.module_builder.operator_and(builder.use("__v"), _long(builder, 255)), "wrap", ubyte
                    ),
                ),
                builder.module_builder.set(
                    builder.use("__v"), builder.module_builder.operator_ushr(builder.use("__v"), _long(builder, 8))
                ),
            ),
        ),
    )

    # bits_get((seg, start, len, msb)) -> long: `len` bits from bit `start`; msb-first, bit 0 is the most
    # significant bit of byte 0 and the value is assembled most significant bit first (network order); otherwise
    # bit 0 is the least significant bit of byte 0 and bit i of the value is bit start + i
    def bit_at(i):
        return builder.module_builder.operator_and(
            builder.module_builder.operator_ushr(
                _wrap_long(
                    builder, library.get(argument_element(0), builder.module_builder.operator_div(i, builder.int_of(8)))
                ),
                _wrap_long(
                    builder,
                    builder.if_else(
                        argument_element(3),
                        builder.module_builder.operator_sub(
                            builder.int_of(7), builder.module_builder.operator_mod(i, builder.int_of(8))
                        ),
                        builder.module_builder.operator_mod(i, builder.int_of(8)),
                    ),
                ),
            ),
            _long(builder, 1),
        )

    library.define_function(
        top,
        "bits_get",
        builder.tuple(library.ubytes_type(), library.int_type(), library.int_type(), library.bool_type()),
        library.long_type(),
        builder.sequence(
            builder.let("__v", _long(builder, 0)),
            library.for_range(
                "__l",
                "__i",
                argument_element(2),
                builder.let(
                    "__bit", bit_at(builder.module_builder.operator_add(argument_element(1), builder.use("__i")))
                ),
                builder.module_builder.set(
                    builder.use("__v"),
                    builder.if_else(
                        argument_element(3),
                        builder.module_builder.operator_or(
                            builder.module_builder.operator_shl(builder.use("__v"), _long(builder, 1)),
                            builder.use("__bit"),
                        ),
                        builder.module_builder.operator_or(
                            builder.use("__v"),
                            builder.module_builder.operator_shl(
                                builder.use("__bit"), _wrap_long(builder, builder.use("__i"))
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("__v")),
        ),
    )
    # bits_set((seg, start, len, msb, value)): the low `len` bits of `value` into the field (bits outside it kept)
    library.define_function(
        top,
        "bits_set",
        builder.tuple(
            library.ubytes_type(), library.int_type(), library.int_type(), library.bool_type(), library.long_type()
        ),
        None,
        library.for_range(
            "__l",
            "__i",
            argument_element(2),
            builder.let(
                "__bit",
                builder.module_builder.operator_and(
                    builder.module_builder.operator_ushr(
                        argument_element(4),
                        _wrap_long(
                            builder,
                            builder.if_else(
                                argument_element(3),
                                builder.module_builder.operator_sub(
                                    builder.module_builder.operator_sub(argument_element(2), builder.int_of(1)),
                                    builder.use("__i"),
                                ),
                                builder.use("__i"),
                            ),
                        ),
                    ),
                    _long(builder, 1),
                ),
            ),
            builder.let("__pos", builder.module_builder.operator_add(argument_element(1), builder.use("__i"))),
            builder.let(
                "__shift",
                _wrap_long(
                    builder,
                    builder.if_else(
                        argument_element(3),
                        builder.module_builder.operator_sub(
                            builder.int_of(7),
                            builder.module_builder.operator_mod(builder.use("__pos"), builder.int_of(8)),
                        ),
                        builder.module_builder.operator_mod(builder.use("__pos"), builder.int_of(8)),
                    ),
                ),
            ),
            builder.let("__at", builder.module_builder.operator_div(builder.use("__pos"), builder.int_of(8))),
            builder.let("__old", _wrap_long(builder, library.get(argument_element(0), builder.use("__at")))),
            builder.let(
                "__new",
                builder.module_builder.operator_or(
                    builder.module_builder.operator_and(
                        builder.use("__old"),
                        builder.module_builder.operator_bit_not(
                            builder.module_builder.operator_shl(_long(builder, 1), builder.use("__shift"))
                        ),
                    ),
                    builder.module_builder.operator_shl(builder.use("__bit"), builder.use("__shift")),
                ),
            ),
            library.set_at(
                argument_element(0),
                builder.use("__at"),
                builder.call_method(
                    builder.module_builder.operator_and(builder.use("__new"), _long(builder, 255)), "wrap", ubyte
                ),
            ),
        ),
    )
    # sign_extend((v, bits)): the low `bits` bits of v as a signed value
    library.define_function(
        top,
        "sign_extend",
        builder.tuple(library.long_type(), library.int_type()),
        library.long_type(),
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_ge(argument_element(1), builder.int_of(64)),
                return_method(builder, argument_element(0)),
            ),
            builder.let(
                "__sign",
                builder.module_builder.operator_shl(
                    _long(builder, 1),
                    _wrap_long(builder, builder.module_builder.operator_sub(argument_element(1), builder.int_of(1))),
                ),
            ),
            builder.let(
                "__mask",
                builder.module_builder.operator_sub(
                    builder.module_builder.operator_shl(_long(builder, 1), _wrap_long(builder, argument_element(1))),
                    _long(builder, 1),
                ),
            ),
            builder.let("__v", builder.module_builder.operator_and(argument_element(0), builder.use("__mask"))),
            return_method(
                builder,
                builder.if_else(
                    builder.equal(
                        builder.module_builder.operator_and(builder.use("__v"), builder.use("__sign")),
                        _long(builder, 0),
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
    library.define_function(
        top,
        "fits",
        builder.tuple(library.long_type(), library.int_type(), library.bool_type()),
        library.bool_type(),
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_ge(argument_element(1), builder.int_of(64)),
                return_method(builder, library.true()),
            ),
            builder.if_only(
                argument_element(2),
                builder.sequence(
                    builder.let(
                        "__lim",
                        builder.module_builder.operator_shl(
                            _long(builder, 1),
                            _wrap_long(
                                builder, builder.module_builder.operator_sub(argument_element(1), builder.int_of(1))
                            ),
                        ),
                    ),
                    return_method(
                        builder,
                        library.and_(
                            builder.module_builder.operator_ge(
                                argument_element(0), builder.module_builder.operator_neg(builder.use("__lim"))
                            ),
                            builder.module_builder.operator_lt(argument_element(0), builder.use("__lim")),
                        ),
                    ),
                ),
            ),
            return_method(
                builder,
                builder.equal(
                    builder.module_builder.operator_ushr(argument_element(0), _wrap_long(builder, argument_element(1))),
                    _long(builder, 0),
                ),
            ),
        ),
    )
    library.define_function(
        top,
        "utf8",
        library.string_type(),
        library.ubytes_type(),
        builder.sequence(
            builder.let("__out", library.new_list(ubyte)),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "__sb",
                builder.push(builder.use("__out"), builder.call_method(builder.use("__sb"), "wrap", ubyte)),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    # text(bytes): the UTF-8 text, none when it is not UTF-8
    library.define_function(
        top,
        "text",
        library.ubytes_type(),
        library.option_type(library.string_type()),
        builder.sequence(
            builder.let("__signed", library.new_list(builder.module_builder.types_byte())),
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
    for name, builtin, input_type, output_type in [
        ("double_from_bits", "double_from_bits", library.long_type(), builder.types_double()),
        ("double_to_bits", "double_to_bits", builder.types_double(), library.long_type()),
        ("float_from_bits", "float_from_bits", library.int_type(), builder.types_float()),
        ("float_to_bits", "float_to_bits", builder.types_float(), library.int_type()),
    ]:
        library.define_function(
            top,
            name,
            input_type,
            output_type,
            builder.sequence(builder.return_(builder.call(builder.eval_builtin(builtin), builder.use("arg")))),
        )
    # varint_read(reader) -> varint: an unsigned LEB128 integer (up to 10 bytes)
    varint_type = library.body_record_type("varint")
    library.define_function(
        top,
        "varint_read",
        builder.field(builder.use("reader"), "type"),
        library.record_type("varint"),
        body(
            builder,
            builder.let("__v", _long(builder, 0)),
            builder.let("__n", builder.int_of(0)),
            library.while_(
                "__l",
                library.true(),
                builder.let(
                    "__b",
                    builder.match_of(
                        builder.call_method(builder.use("arg"), "read", builder.int_of(1)),
                        "__rb",
                        None,
                        entry("some", _wrap_long(builder, library.first(builder.use("__rb")))),
                        entry(
                            "none",
                            return_method(
                                builder,
                                builder.module_builder.as_(
                                    builder.record(
                                        entry("status", builder.int_of(1)),
                                        entry("value", _long(builder, 0)),
                                        entry("len", builder.use("__n")),
                                    ),
                                    varint_type,
                                ),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    library.and_(
                        builder.equal(builder.use("__n"), builder.int_of(9)),
                        builder.module_builder.operator_gt(builder.use("__b"), _long(builder, 1)),
                    ),
                    return_method(
                        builder,
                        builder.module_builder.as_(
                            builder.record(
                                entry("status", builder.int_of(2)),
                                entry("value", _long(builder, 0)),
                                entry("len", builder.use("__n")),
                            ),
                            varint_type,
                        ),
                    ),
                ),
                builder.module_builder.set(
                    builder.use("__v"),
                    builder.module_builder.operator_or(
                        builder.use("__v"),
                        builder.module_builder.operator_shl(
                            builder.module_builder.operator_and(builder.use("__b"), _long(builder, 0x7F)),
                            _wrap_long(
                                builder, builder.module_builder.operator_mul(builder.int_of(7), builder.use("__n"))
                            ),
                        ),
                    ),
                ),
                builder.increment(builder.use("__n")),
                builder.if_only(
                    builder.equal(
                        builder.module_builder.operator_and(builder.use("__b"), _long(builder, 0x80)), _long(builder, 0)
                    ),
                    return_method(
                        builder,
                        builder.module_builder.as_(
                            builder.record(
                                entry("status", builder.int_of(0)),
                                entry("value", builder.use("__v")),
                                entry("len", builder.use("__n")),
                            ),
                            varint_type,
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
                                entry("value", _long(builder, 0)),
                                entry("len", builder.use("__n")),
                            ),
                            varint_type,
                        ),
                    ),
                ),
            ),
            return_method(
                builder,
                builder.module_builder.as_(
                    builder.record(
                        entry("status", builder.int_of(2)),
                        entry("value", _long(builder, 0)),
                        entry("len", builder.use("__n")),
                    ),
                    varint_type,
                ),
            ),
        ),
    )
    library.define_function(
        top,
        "varint_bytes",
        library.long_type(),
        library.ubytes_type(),
        body(
            builder,
            builder.let("__out", library.new_list(ubyte)),
            builder.let("__v", builder.use("arg")),
            library.while_(
                "__l",
                library.true(),
                builder.let("__b", builder.module_builder.operator_and(builder.use("__v"), _long(builder, 0x7F))),
                builder.module_builder.set(
                    builder.use("__v"), builder.module_builder.operator_ushr(builder.use("__v"), _long(builder, 7))
                ),
                builder.if_only(
                    builder.equal(builder.use("__v"), _long(builder, 0)),
                    builder.sequence(
                        builder.push(builder.use("__out"), builder.call_method(builder.use("__b"), "wrap", ubyte)),
                        return_method(builder, builder.use("__out")),
                    ),
                ),
                builder.push(
                    builder.use("__out"),
                    builder.call_method(
                        builder.module_builder.operator_or(builder.use("__b"), _long(builder, 0x80)), "wrap", ubyte
                    ),
                ),
            ),
            return_method(builder, builder.use("__out")),
        ),
    )
    library.define_function(
        top,
        "zigzag_encode",
        library.long_type(),
        library.long_type(),
        builder.sequence(
            builder.return_(
                builder.module_builder.operator_xor(
                    builder.module_builder.operator_shl(builder.use("arg"), _long(builder, 1)),
                    builder.module_builder.operator_shr(builder.use("arg"), _long(builder, 63)),
                )
            )
        ),
    )
    library.define_function(
        top,
        "zigzag_decode",
        library.long_type(),
        library.long_type(),
        builder.sequence(
            builder.return_(
                builder.module_builder.operator_xor(
                    builder.module_builder.operator_ushr(builder.use("arg"), _long(builder, 1)),
                    builder.module_builder.operator_neg(
                        builder.module_builder.operator_and(builder.use("arg"), _long(builder, 1))
                    ),
                )
            )
        ),
    )
    # apply_fixups((writer, fixups)): each region placed at its position in the written bytes (extended with zeros
    # where a region lands past the end): start-relative ones first, then the stream is extended by the largest end
    # distance and each end-relative one placed that far from the new end
    written_bytes = builder.call_method_no_argument(argument_element(0), "bytes")

    def place(position, bytes_):
        return builder.sequence(
            builder.let("__end", builder.module_builder.operator_add(position, library.length(bytes_))),
            library.while_(
                "__grow",
                builder.module_builder.operator_lt(library.length(builder.use("__out")), builder.use("__end")),
                builder.push(builder.use("__out"), builder.module_builder.as_(builder.number(0), ubyte)),
            ),
            library.call("copy_into", builder.use("__out"), position, bytes_),
        )

    library.define_function(
        top,
        "apply_fixups",
        builder.tuple(builder.field(builder.use("writer"), "type"), builder.list_type(library.record_type("fixup"))),
        None,
        builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.let("__out", written_bytes),
                builder.let("__tail", builder.record(entry("v", builder.int_of(0)))),
                builder.foreach(
                    argument_element(1),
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
                        library.length(builder.use("__out")), builder.field(builder.use("__tail"), "v")
                    ),
                ),
                library.while_(
                    "__ext",
                    builder.module_builder.operator_lt(library.length(builder.use("__out")), builder.use("__len")),
                    builder.push(builder.use("__out"), builder.module_builder.as_(builder.number(0), ubyte)),
                ),
                builder.foreach(
                    argument_element(1),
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
    library.define_function(
        top,
        "kind_name",
        library.union_type("ekind"),
        library.string_type(),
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
    kind_payload = builder.use("__k")
    texts = {
        "eof": [
            builder.string("the input ended before "),
            builder.to_string(builder.field(kind_payload, "needed")),
            builder.string(" bytes"),
        ],
        "unterminated": [builder.string("the input ended before the delimiter")],
        "before_start": [
            builder.string("a region starts "),
            builder.to_string(builder.field(kind_payload, "distance")),
            builder.string(" bytes before the end of a shorter stream"),
        ],
        "varint": [builder.string("a varint overflows 64 bits")],
        "magic": [builder.string("magic value mismatch")],
        "tag": [builder.string("unknown variant tag")],
        "utf8": [builder.string("invalid utf8")],
        "mismatch": [builder.string("the two values differ")],
        "unconsumed": [
            builder.string("region not fully consumed: "),
            builder.to_string(builder.field(kind_payload, "consumed")),
            builder.string(" of "),
            builder.to_string(builder.field(kind_payload, "len")),
            builder.string(" bytes read"),
        ],
        "not_found": [builder.string("no valid match for the signature near the end")],
        "range": [
            builder.string("value "),
            builder.to_string(builder.field(kind_payload, "value")),
            builder.string(" doesn't fit in "),
            builder.to_string(builder.field(kind_payload, "bits")),
            builder.string(" bits"),
        ],
        "length": [
            builder.string("a fixed byte field given "),
            builder.to_string(builder.field(kind_payload, "len")),
            builder.string(" bytes, not "),
            builder.to_string(builder.field(kind_payload, "expected")),
        ],
        "count": [
            builder.string("the array has "),
            builder.to_string(builder.field(kind_payload, "len")),
            builder.string(" elements but the format requires exactly "),
            builder.to_string(builder.field(kind_payload, "expected")),
        ],
        "inconsistent": [builder.string("a derived value is inconsistent with the one produced first")],
        "region": [
            builder.string("the region is "),
            builder.to_string(builder.field(kind_payload, "len")),
            builder.string(" bytes but has room for "),
            builder.to_string(builder.field(kind_payload, "room")),
        ],
        "custom": [builder.field(kind_payload, "detail")],
    }
    assert set(texts) == set(ERROR_KINDS)
    offset_text = builder.match_of(
        builder.field(builder.use("arg"), "offset"),
        "__o",
        None,
        entry("some", builder.concatenate(builder.string(" at offset "), builder.to_string(builder.use("__o")))),
        entry("none", builder.string_constant("")),
    )
    library.define_function(
        top,
        "error_text",
        library.record_type("err"),
        library.string_type(),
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
                    offset_text,
                    builder.string(")"),
                )
            ),
        ),
    )
    # custom_error({node, offset, detail}): the error a custom node's function throws
    library.define_function(
        top,
        "custom_error",
        builder.record(
            entry("node", library.string_type()),
            entry("offset", library.option_type(library.int_type())),
            entry("detail", library.string_type()),
        ),
        library.record_type("err"),
        builder.sequence(
            builder.return_(
                library.make(
                    "err",
                    entry(
                        "kind",
                        library.union_value(
                            "ekind", "custom", library.make("ek_custom", entry("detail", library.argument("detail")))
                        ),
                    ),
                    entry("node", library.argument("node")),
                    entry("offset", library.argument("offset")),
                )
            )
        ),
    )
    # find_back((window, signature, before)): the last index below `before` (and at least 0) where `signature`
    # starts in `window`, -1 when there is none
    library.define_function(
        top,
        "find_back",
        builder.tuple(library.ubytes_type(), library.ubytes_type(), library.int_type()),
        library.int_type(),
        body(
            builder,
            builder.let("__i", builder.module_builder.operator_sub(argument_element(2), builder.int_of(1))),
            builder.let(
                "__last",
                builder.module_builder.operator_sub(
                    library.length(argument_element(0)), library.length(argument_element(1))
                ),
            ),
            builder.if_only(
                builder.module_builder.operator_gt(builder.use("__i"), builder.use("__last")),
                builder.module_builder.set(builder.use("__i"), builder.use("__last")),
            ),
            library.while_(
                "__l",
                builder.module_builder.operator_ge(builder.use("__i"), builder.int_of(0)),
                builder.if_only(
                    library.call(
                        "bytes_eq",
                        library.call(
                            "sublist", argument_element(0), builder.use("__i"), library.length(argument_element(1))
                        ),
                        argument_element(1),
                    ),
                    return_method(builder, builder.use("__i")),
                ),
                builder.module_builder.set(
                    builder.use("__i"), builder.module_builder.operator_sub(builder.use("__i"), builder.int_of(1))
                ),
            ),
            return_method(builder, builder.int_of(-1)),
        ),
    )
