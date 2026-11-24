"""inarybay-dynamic.atz, part one: what generated code calls dynamically: the reader and writer objects and the byte,
integer, bit field, float, text and varint helpers (the crate's runtime crate). See inarybay_dynamic.py."""

from ..source_builder import entry
from ..target_builder import body, return_method

# Dynamic helper functions of the set, declared ahead.
FUNCTIONS = [
    "zeros",
    "sublist",
    "copy_into",
    "concatenate",
    "bytes_equal",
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
# its `length` bytes), `not_found` (no signature found by a scan). Writing: `range` (`value` doesn't fit in `bits`
# bits), `length` (a fixed byte field given `length` bytes, not `expected`), `count` (a fixed array of `length`
# elements, not `expected`), `inconsistent` (two derived values differ), `region` (a region of `length` bytes with
# `room` for fewer).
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
    "unconsumed": [("consumed", "int"), ("length", "int")],
    "not_found": [],
    "range": [("value", "long"), ("bits", "int")],
    "length": [("length", "int"), ("expected", "int")],
    "count": [("length", "int"), ("expected", "int")],
    "inconsistent": [],
    "region": [("length", "int"), ("room", "int")],
    "custom": [("detail", "str")],
}


def records(builder, library, top):
    """The error, the context a custom function is given, a varint read's outcome and a positioned region."""
    for name in ["error", "context", "varint", "fixup"]:
        library.record(top, name)
    # the error's kind: a union over the failures a codec reports, each variant's payload what that failure knows
    library.union(top, "error_kind")
    for kind, fields in ERROR_KINDS.items():
        library.record(top, "error_kind_" + kind)
        library.implement(
            top,
            "error_kind_" + kind,
            *[
                entry(
                    name,
                    {"int": library.int_type(), "long": library.long_type(), "str": library.string_type()}[type_name],
                )
                for name, type_name in fields
            ]
        )
        library.variant(top, "error_kind", kind, "error_kind_" + kind)
    library.implement(
        top,
        "error",
        entry("kind", library.union_type("error_kind")),
        entry("node", library.string_type()),
        entry("offset", library.option_type(library.int_type())),
    )
    library.implement(
        top,
        "context",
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
        entry("length", library.int_type()),
    )
    # a region written out of sequence: at `position` from the start, or `position` before the end (`end`)
    library.implement(
        top,
        "fixup",
        entry("end", library.bool_type()),
        entry("position", library.int_type()),
        entry("bytes", library.ubytes_type()),
    )


def objects(builder, library, top):
    """The reader and the writer: objects (a record passed to a function is a copy, so a position kept in one would
    not advance for the caller; a method mutates the object itself)."""
    optional_bytes = library.option_type(library.ubytes_type())
    top.append(builder.let("reader", builder.define_object(builder.use("definer"), "inarybay reader")))
    top.append(
        builder.object_implementation(
            builder.use("reader"),
            builder.record(
                entry("bytes", library.ubytes_type()),
                entry("position", library.int_type()),
                entry("end_tail", library.int_type()),
            ),
        )
    )
    top.append(builder.let("writer", builder.define_object(builder.use("definer"), "inarybay writer")))
    top.append(
        builder.object_implementation(builder.use("writer"), builder.record(entry("out", library.ubytes_type())))
    )

    def inner(*keys):
        return builder.field(builder.use("inner"), *keys)

    position, data = inner("position"), inner("bytes")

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
            builder.let("__delimiter_length", library.length(builder.use("arg"))),
            builder.let("__index", position),
            library.while_(
                "__loop",
                builder.module_builder.operator_le(
                    builder.module_builder.operator_add(builder.use("__index"), builder.use("__delimiter_length")),
                    library.length(data),
                ),
                builder.if_only(
                    library.call(
                        "bytes_equal",
                        library.call("sublist", data, builder.use("__index"), builder.use("__delimiter_length")),
                        builder.use("arg"),
                    ),
                    builder.sequence(
                        builder.let(
                            "__out",
                            library.call(
                                "sublist",
                                data,
                                position,
                                builder.module_builder.operator_sub(builder.use("__index"), position),
                            ),
                        ),
                        builder.module_builder.set(
                            position,
                            builder.module_builder.operator_add(
                                builder.use("__index"), builder.use("__delimiter_length")
                            ),
                        ),
                        return_method(builder, library.some(library.ubytes_type(), builder.use("__out"))),
                    ),
                ),
                builder.increment(builder.use("__index")),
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
    method("reader", "position", builder.tuple(), library.int_type(), builder.sequence(builder.return_(position)))
    method("reader", "seek", library.int_type(), None, builder.module_builder.set(position, builder.use("arg")))
    method(
        "reader", "length", builder.tuple(), library.int_type(), builder.sequence(builder.return_(library.length(data)))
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
        builder.foreach(builder.use("arg"), "__byte", builder.push(out, builder.use("__byte"))),
    )
    method("writer", "bytes", builder.tuple(), library.ubytes_type(), builder.sequence(builder.return_(out)))
    method(
        "writer", "length", builder.tuple(), library.int_type(), builder.sequence(builder.return_(library.length(out)))
    )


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
                "__loop",
                "__index",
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
                "__loop",
                "__index",
                argument_element(2),
                builder.push(
                    builder.use("__out"),
                    library.get(
                        argument_element(0),
                        builder.module_builder.operator_add(argument_element(1), builder.use("__index")),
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
            "__loop",
            "__index",
            library.length(argument_element(2)),
            library.set_at(
                argument_element(0),
                builder.module_builder.operator_add(argument_element(1), builder.use("__index")),
                library.get(argument_element(2), builder.use("__index")),
            ),
        ),
    )
    library.define_function(
        top,
        "concatenate",
        builder.tuple(library.ubytes_type(), library.ubytes_type()),
        library.ubytes_type(),
        builder.sequence(
            builder.let("__out", library.new_list(ubyte)),
            builder.foreach(argument_element(0), "__byte", builder.push(builder.use("__out"), builder.use("__byte"))),
            builder.foreach(argument_element(1), "__byte", builder.push(builder.use("__out"), builder.use("__byte"))),
            builder.return_(builder.use("__out")),
        ),
    )
    library.define_function(
        top,
        "bytes_equal",
        builder.tuple(library.ubytes_type(), library.ubytes_type()),
        library.bool_type(),
        body(
            builder,
            builder.if_only(
                builder.not_(builder.equal(library.length(argument_element(0)), library.length(argument_element(1)))),
                return_method(builder, library.false()),
            ),
            library.for_range(
                "__loop",
                "__index",
                library.length(argument_element(0)),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            library.get(argument_element(0), builder.use("__index")),
                            library.get(argument_element(1), builder.use("__index")),
                        )
                    ),
                    return_method(builder, library.false()),
                ),
            ),
            return_method(builder, library.true()),
        ),
    )
    # int_from_bytes((bytes, start, length, big, signed)) -> long: the integer of `length` whole bytes from `start`,
    # sign-extended when signed and narrower than 64 bits
    library.define_function(
        top,
        "int_from_bytes",
        builder.tuple(
            library.ubytes_type(), library.int_type(), library.int_type(), library.bool_type(), library.bool_type()
        ),
        library.long_type(),
        builder.sequence(
            builder.let("__value", _long(builder, 0)),
            library.for_range(
                "__loop",
                "__index",
                argument_element(2),
                # the byte at position i in significance order: big-endian the first byte is the most significant
                builder.let(
                    "__at",
                    builder.if_else(
                        argument_element(3),
                        builder.module_builder.operator_add(argument_element(1), builder.use("__index")),
                        builder.module_builder.operator_sub(
                            builder.module_builder.operator_add(argument_element(1), argument_element(2)),
                            builder.module_builder.operator_add(builder.use("__index"), builder.int_of(1)),
                        ),
                    ),
                ),
                builder.module_builder.set(
                    builder.use("__value"),
                    builder.module_builder.operator_or(
                        builder.module_builder.operator_shl(builder.use("__value"), _long(builder, 8)),
                        _wrap_long(builder, library.get(argument_element(0), builder.use("__at"))),
                    ),
                ),
            ),
            builder.return_(
                builder.if_else(
                    argument_element(4),
                    library.call(
                        "sign_extend",
                        builder.use("__value"),
                        builder.module_builder.operator_mul(argument_element(2), builder.int_of(8)),
                    ),
                    builder.use("__value"),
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
            builder.let("__value", argument_element(4)),
            library.for_range(
                "__loop",
                "__index",
                argument_element(2),
                builder.let(
                    "__at",
                    builder.if_else(
                        argument_element(3),
                        builder.module_builder.operator_sub(
                            builder.module_builder.operator_add(argument_element(1), argument_element(2)),
                            builder.module_builder.operator_add(builder.use("__index"), builder.int_of(1)),
                        ),
                        builder.module_builder.operator_add(argument_element(1), builder.use("__index")),
                    ),
                ),
                library.set_at(
                    argument_element(0),
                    builder.use("__at"),
                    builder.call_method(
                        builder.module_builder.operator_and(builder.use("__value"), _long(builder, 255)), "wrap", ubyte
                    ),
                ),
                builder.module_builder.set(
                    builder.use("__value"),
                    builder.module_builder.operator_ushr(builder.use("__value"), _long(builder, 8)),
                ),
            ),
        ),
    )

    # bits_get((segment, start, length, most_significant_bit_first)) -> long: `length` bits from bit `start`; most
    # significant bit first, bit 0 is the most significant bit of byte 0 and the value is assembled most significant
    # bit first (network order); otherwise bit 0 is the least significant bit of byte 0 and bit i of the value is bit
    # start + i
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
            builder.let("__value", _long(builder, 0)),
            library.for_range(
                "__loop",
                "__index",
                argument_element(2),
                builder.let(
                    "__bit", bit_at(builder.module_builder.operator_add(argument_element(1), builder.use("__index")))
                ),
                builder.module_builder.set(
                    builder.use("__value"),
                    builder.if_else(
                        argument_element(3),
                        builder.module_builder.operator_or(
                            builder.module_builder.operator_shl(builder.use("__value"), _long(builder, 1)),
                            builder.use("__bit"),
                        ),
                        builder.module_builder.operator_or(
                            builder.use("__value"),
                            builder.module_builder.operator_shl(
                                builder.use("__bit"), _wrap_long(builder, builder.use("__index"))
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("__value")),
        ),
    )
    # bits_set((segment, start, length, most_significant_bit_first, value)): the low `length` bits of `value` into
    # the field (bits outside it kept)
    library.define_function(
        top,
        "bits_set",
        builder.tuple(
            library.ubytes_type(), library.int_type(), library.int_type(), library.bool_type(), library.long_type()
        ),
        None,
        library.for_range(
            "__loop",
            "__index",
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
                                    builder.use("__index"),
                                ),
                                builder.use("__index"),
                            ),
                        ),
                    ),
                    _long(builder, 1),
                ),
            ),
            builder.let("__position", builder.module_builder.operator_add(argument_element(1), builder.use("__index"))),
            builder.let(
                "__shift",
                _wrap_long(
                    builder,
                    builder.if_else(
                        argument_element(3),
                        builder.module_builder.operator_sub(
                            builder.int_of(7),
                            builder.module_builder.operator_mod(builder.use("__position"), builder.int_of(8)),
                        ),
                        builder.module_builder.operator_mod(builder.use("__position"), builder.int_of(8)),
                    ),
                ),
            ),
            builder.let("__at", builder.module_builder.operator_div(builder.use("__position"), builder.int_of(8))),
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
            builder.let("__value", builder.module_builder.operator_and(argument_element(0), builder.use("__mask"))),
            return_method(
                builder,
                builder.if_else(
                    builder.equal(
                        builder.module_builder.operator_and(builder.use("__value"), builder.use("__sign")),
                        _long(builder, 0),
                    ),
                    builder.use("__value"),
                    builder.module_builder.operator_or(
                        builder.use("__value"), builder.module_builder.operator_bit_not(builder.use("__mask"))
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
                        "__limit",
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
                                argument_element(0), builder.module_builder.operator_neg(builder.use("__limit"))
                            ),
                            builder.module_builder.operator_lt(argument_element(0), builder.use("__limit")),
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
                "__string_byte",
                builder.push(builder.use("__out"), builder.call_method(builder.use("__string_byte"), "wrap", ubyte)),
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
                "__byte",
                builder.push(
                    builder.use("__signed"),
                    builder.call_method(builder.use("__byte"), "wrap", builder.module_builder.types_byte()),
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
            builder.let("__value", _long(builder, 0)),
            builder.let("__length", builder.int_of(0)),
            library.while_(
                "__loop",
                library.true(),
                builder.let(
                    "__byte",
                    builder.match_of(
                        builder.call_method(builder.use("arg"), "read", builder.int_of(1)),
                        "__read_bytes",
                        None,
                        entry("some", _wrap_long(builder, library.first(builder.use("__read_bytes")))),
                        entry(
                            "none",
                            return_method(
                                builder,
                                builder.module_builder.as_(
                                    builder.record(
                                        entry("status", builder.int_of(1)),
                                        entry("value", _long(builder, 0)),
                                        entry("length", builder.use("__length")),
                                    ),
                                    varint_type,
                                ),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    library.and_(
                        builder.equal(builder.use("__length"), builder.int_of(9)),
                        builder.module_builder.operator_gt(builder.use("__byte"), _long(builder, 1)),
                    ),
                    return_method(
                        builder,
                        builder.module_builder.as_(
                            builder.record(
                                entry("status", builder.int_of(2)),
                                entry("value", _long(builder, 0)),
                                entry("length", builder.use("__length")),
                            ),
                            varint_type,
                        ),
                    ),
                ),
                builder.module_builder.set(
                    builder.use("__value"),
                    builder.module_builder.operator_or(
                        builder.use("__value"),
                        builder.module_builder.operator_shl(
                            builder.module_builder.operator_and(builder.use("__byte"), _long(builder, 0x7F)),
                            _wrap_long(
                                builder, builder.module_builder.operator_mul(builder.int_of(7), builder.use("__length"))
                            ),
                        ),
                    ),
                ),
                builder.increment(builder.use("__length")),
                builder.if_only(
                    builder.equal(
                        builder.module_builder.operator_and(builder.use("__byte"), _long(builder, 0x80)),
                        _long(builder, 0),
                    ),
                    return_method(
                        builder,
                        builder.module_builder.as_(
                            builder.record(
                                entry("status", builder.int_of(0)),
                                entry("value", builder.use("__value")),
                                entry("length", builder.use("__length")),
                            ),
                            varint_type,
                        ),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.use("__length"), builder.int_of(10)),
                    return_method(
                        builder,
                        builder.module_builder.as_(
                            builder.record(
                                entry("status", builder.int_of(2)),
                                entry("value", _long(builder, 0)),
                                entry("length", builder.use("__length")),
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
                        entry("length", builder.use("__length")),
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
            builder.let("__value", builder.use("arg")),
            library.while_(
                "__loop",
                library.true(),
                builder.let(
                    "__byte", builder.module_builder.operator_and(builder.use("__value"), _long(builder, 0x7F))
                ),
                builder.module_builder.set(
                    builder.use("__value"),
                    builder.module_builder.operator_ushr(builder.use("__value"), _long(builder, 7)),
                ),
                builder.if_only(
                    builder.equal(builder.use("__value"), _long(builder, 0)),
                    builder.sequence(
                        builder.push(builder.use("__out"), builder.call_method(builder.use("__byte"), "wrap", ubyte)),
                        return_method(builder, builder.use("__out")),
                    ),
                ),
                builder.push(
                    builder.use("__out"),
                    builder.call_method(
                        builder.module_builder.operator_or(builder.use("__byte"), _long(builder, 0x80)), "wrap", ubyte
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
            "__apply",
            builder.sequence(
                builder.let("__out", written_bytes),
                builder.let("__tail", builder.record(entry("value", builder.int_of(0)))),
                builder.foreach(
                    argument_element(1),
                    "__fixup",
                    builder.if_else(
                        builder.field(builder.use("__fixup"), "end"),
                        builder.if_only(
                            builder.module_builder.operator_gt(
                                builder.field(builder.use("__fixup"), "position"),
                                builder.field(builder.use("__tail"), "value"),
                            ),
                            builder.module_builder.set(
                                builder.field(builder.use("__tail"), "value"),
                                builder.field(builder.use("__fixup"), "position"),
                            ),
                        ),
                        place(
                            builder.field(builder.use("__fixup"), "position"),
                            builder.field(builder.use("__fixup"), "bytes"),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.field(builder.use("__tail"), "value"), builder.int_of(0)),
                    builder.module_builder.return_label("__apply"),
                ),
                builder.let(
                    "__extended_length",
                    builder.module_builder.operator_add(
                        library.length(builder.use("__out")), builder.field(builder.use("__tail"), "value")
                    ),
                ),
                library.while_(
                    "__extend",
                    builder.module_builder.operator_lt(
                        library.length(builder.use("__out")), builder.use("__extended_length")
                    ),
                    builder.push(builder.use("__out"), builder.module_builder.as_(builder.number(0), ubyte)),
                ),
                builder.foreach(
                    argument_element(1),
                    "__fixup",
                    builder.if_only(
                        builder.field(builder.use("__fixup"), "end"),
                        place(
                            builder.module_builder.operator_sub(
                                builder.use("__extended_length"), builder.field(builder.use("__fixup"), "position")
                            ),
                            builder.field(builder.use("__fixup"), "bytes"),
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
        library.union_type("error_kind"),
        library.string_type(),
        builder.sequence(
            builder.return_(
                builder.match_of(
                    builder.use("arg"),
                    "__kind_payload",
                    None,
                    *[entry(kind, builder.string_constant(kind)) for kind in ERROR_KINDS]
                )
            )
        ),
    )
    # error_text(err): a description of the error, for people
    kind_payload = builder.use("__kind_payload")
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
            builder.to_string(builder.field(kind_payload, "length")),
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
            builder.to_string(builder.field(kind_payload, "length")),
            builder.string(" bytes, not "),
            builder.to_string(builder.field(kind_payload, "expected")),
        ],
        "count": [
            builder.string("the array has "),
            builder.to_string(builder.field(kind_payload, "length")),
            builder.string(" elements but the format requires exactly "),
            builder.to_string(builder.field(kind_payload, "expected")),
        ],
        "inconsistent": [builder.string("a derived value is inconsistent with the one produced first")],
        "region": [
            builder.string("the region is "),
            builder.to_string(builder.field(kind_payload, "length")),
            builder.string(" bytes but has room for "),
            builder.to_string(builder.field(kind_payload, "room")),
        ],
        "custom": [builder.field(kind_payload, "detail")],
    }
    assert set(texts) == set(ERROR_KINDS)
    offset_text = builder.match_of(
        builder.field(builder.use("arg"), "offset"),
        "__offset",
        None,
        entry("some", builder.concatenate(builder.string(" at offset "), builder.to_string(builder.use("__offset")))),
        entry("none", builder.string_constant("")),
    )
    library.define_function(
        top,
        "error_text",
        library.record_type("error"),
        library.string_type(),
        builder.sequence(
            builder.let(
                "__kind_text",
                builder.match_of(
                    builder.field(builder.use("arg"), "kind"),
                    "__kind_payload",
                    None,
                    *[entry(kind, builder.concatenate(*parts)) for kind, parts in texts.items()]
                ),
            ),
            builder.return_(
                builder.concatenate(
                    builder.use("__kind_text"),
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
        library.record_type("error"),
        builder.sequence(
            builder.return_(
                library.make(
                    "error",
                    entry(
                        "kind",
                        library.union_value(
                            "error_kind",
                            "custom",
                            library.make("error_kind_custom", entry("detail", library.argument("detail"))),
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
            builder.let("__index", builder.module_builder.operator_sub(argument_element(2), builder.int_of(1))),
            builder.let(
                "__last",
                builder.module_builder.operator_sub(
                    library.length(argument_element(0)), library.length(argument_element(1))
                ),
            ),
            builder.if_only(
                builder.module_builder.operator_gt(builder.use("__index"), builder.use("__last")),
                builder.module_builder.set(builder.use("__index"), builder.use("__last")),
            ),
            library.while_(
                "__loop",
                builder.module_builder.operator_ge(builder.use("__index"), builder.int_of(0)),
                builder.if_only(
                    library.call(
                        "bytes_equal",
                        library.call(
                            "sublist", argument_element(0), builder.use("__index"), library.length(argument_element(1))
                        ),
                        argument_element(1),
                    ),
                    return_method(builder, builder.use("__index")),
                ),
                builder.module_builder.set(
                    builder.use("__index"),
                    builder.module_builder.operator_sub(builder.use("__index"), builder.int_of(1)),
                ),
            ),
            return_method(builder, builder.int_of(-1)),
        ),
    )
