"""inarybay-llvm.atz, part one: what generated code calls at run time (the crate's runtime crate) and the error the
codecs throw. See inarybay_llvm.py for the module's description.

The helpers are module-level function dependencies (a module gets each when its code first uses one) over raw
memory: a byte pointer and lengths, so they serve any byte vec a graph makes. Integers travel as `u64` (the bits) and
`i64` (a signed value); positions, lengths and byte counts are the triple's `usize`, as vec lengths are; a bit
width is an `i32`.
"""

from ..source_builder import entry
from ..target_builder import (
    body,
    convert,
    library_function_type,
    library_function_dependency,
    pointer_at,
    return_method,
)

# The error kinds: tag -> payload fields (name, llvm type binding). Reading: `eof` (the input ended before `needed`
# bytes), `unterminated` (it ended before a delimiter), `before_start` (a region `distance` bytes before the end of a
# shorter stream), `varint` (a varint overflowing 64 bits), `magic` (a const that did not match), `tag` (an enum tag
# no variant takes), `utf8`, `mismatch` (an `assert_eq`), `unconsumed` (a sized or scanned region read `consumed` of
# its `length` bytes), `not_found` (no signature found by a scan), `range` (a length or position `value` read that is
# negative or doesn't fit a usize: `bits` usize's width). Writing: `range` (`value` doesn't fit in `bits` bits),
# `length` (a fixed byte field given `length` bytes, not `expected`), `count` (a fixed array of `length` elements, not
# `expected`), `inconsistent` (two derived values differ), `region` (a region of `length` bytes with `room` for fewer).
# `custom`: a custom node's function failed (`detail` its own text, a C string). As inarybay-dynamic.atz's.
ERROR_KINDS = {
    "eof": [("needed", "type_usize")],
    "unterminated": [],
    "before_start": [("distance", "type_usize")],
    "varint": [],
    "magic": [],
    "tag": [],
    "utf8": [],
    "mismatch": [],
    "unconsumed": [("consumed", "type_usize"), ("length", "type_usize")],
    "not_found": [],
    "range": [("value", "type_i64"), ("bits", "type_i32")],
    "length": [("length", "type_usize"), ("expected", "type_usize")],
    "count": [("length", "type_usize"), ("expected", "type_usize")],
    "inconsistent": [],
    "region": [("length", "type_usize"), ("room", "type_usize")],
    "custom": [("detail", "type_pointer_u8")],
}

# The bytes of a fixup record's header (`end`, the position, the region's length: inarybay_fixups_length).
FIXUP_HEADER_SIZE = 17

PRIMITIVES = ["i1", "i8", "i32", "i64", "u8", "u32", "u64", "usize", "f32", "f64", "void"]

# The runtime functions: name -> (parameter names and type bindings, result type binding).
SIGNATURES = {
    "inarybay_get_uint": ([("pointer", "type_pointer_u8"), ("length", "type_usize"), ("big", "type_i1")], "type_u64"),
    "inarybay_put_uint": (
        [("pointer", "type_pointer_u8"), ("length", "type_usize"), ("big", "type_i1"), ("value", "type_u64")],
        "type_void",
    ),
    "inarybay_bits_get": (
        [
            ("pointer", "type_pointer_u8"),
            ("start", "type_usize"),
            ("length", "type_usize"),
            ("most_significant_bit_first", "type_i1"),
        ],
        "type_u64",
    ),
    "inarybay_bits_set": (
        [
            ("pointer", "type_pointer_u8"),
            ("start", "type_usize"),
            ("length", "type_usize"),
            ("most_significant_bit_first", "type_i1"),
            ("value", "type_u64"),
        ],
        "type_void",
    ),
    "inarybay_sign_extend": ([("value", "type_u64"), ("bits", "type_i32")], "type_i64"),
    "inarybay_fits": ([("value", "type_i64"), ("bits", "type_i32"), ("signed", "type_i1")], "type_i1"),
    "inarybay_fits_unsigned": ([("value", "type_u64"), ("bits", "type_i32")], "type_i1"),
    "inarybay_bytes_equal": (
        [
            ("left", "type_pointer_u8"),
            ("left_length", "type_usize"),
            ("right", "type_pointer_u8"),
            ("right_length", "type_usize"),
        ],
        "type_i1",
    ),
    "inarybay_find": (
        [
            ("pointer", "type_pointer_u8"),
            ("length", "type_usize"),
            ("needle", "type_pointer_u8"),
            ("needle_length", "type_usize"),
        ],
        "type_option_usize",
    ),
    "inarybay_utf8_valid": ([("pointer", "type_pointer_u8"), ("length", "type_usize")], "type_i1"),
    "inarybay_copy": (
        [("destination", "type_pointer_u8"), ("origin", "type_pointer_u8"), ("length", "type_usize")],
        "type_void",
    ),
    "inarybay_varint_length": ([("value", "type_u64")], "type_usize"),
    "inarybay_varint_put": ([("pointer", "type_pointer_u8"), ("value", "type_u64")], "type_void"),
    "inarybay_varint_size": ([("pointer", "type_pointer_u8"), ("length", "type_usize")], "type_usize"),
    "inarybay_varint_fits": ([("pointer", "type_pointer_u8"), ("count", "type_usize")], "type_i1"),
    "inarybay_varint_get": ([("pointer", "type_pointer_u8"), ("length", "type_usize")], "type_u64"),
    "inarybay_find_back": (
        [
            ("pointer", "type_pointer_u8"),
            ("length", "type_usize"),
            ("needle", "type_pointer_u8"),
            ("needle_length", "type_usize"),
            ("before", "type_usize"),
        ],
        "type_option_usize",
    ),
    "inarybay_fixups_length": (
        [("fixups", "type_pointer_u8"), ("fixups_length", "type_usize"), ("length", "type_usize")],
        "type_usize",
    ),
    "inarybay_fixups_apply": (
        [
            ("out", "type_pointer_u8"),
            ("length", "type_usize"),
            ("fixups", "type_pointer_u8"),
            ("fixups_length", "type_usize"),
        ],
        "type_void",
    ),
    "inarybay_get_f64": ([("pointer", "type_pointer_u8"), ("big", "type_i1")], "type_f64"),
    "inarybay_put_f64": ([("pointer", "type_pointer_u8"), ("big", "type_i1"), ("value", "type_f64")], "type_void"),
    "inarybay_get_f32": ([("pointer", "type_pointer_u8"), ("big", "type_i1")], "type_f32"),
    "inarybay_put_f32": ([("pointer", "type_pointer_u8"), ("big", "type_i1"), ("value", "type_f32")], "type_void"),
}


def lower_use(builder, name):
    return builder.lower(builder.use(name))


def _constant(builder, number, type_name):
    """The constant `number` of the type bound as `type_name`, in a dependency body."""
    return builder.module_builder.as_(builder.number(number), lower_use(builder, type_name))


def _while(builder, label, condition, *statements):
    """In a dependency body: `statements` while `condition` holds, in a block labeled `label` (a `return_label` leaves
    it)."""
    return builder.module_builder.labeled(
        label,
        builder.foreach(
            builder.lower(builder.field(builder.use("lib"), "loop")),
            "_",
            builder.sequence(
                builder.if_only(builder.not_(condition), builder.module_builder.return_label(label)), *statements
            ),
        ),
    )


def _increment(builder, var):
    return builder.module_builder.set(
        builder.use(var), builder.module_builder.operator_add(builder.use(var), builder.number(1))
    )


def _some(builder, value):
    """In a dependency body: `some` of the usize `value` (`type_option_usize`)."""
    return builder.call(lower_use(builder, "option_usize_some"), value)


def _none(builder):
    return builder.call(lower_use(builder, "option_usize_none"), builder.tuple())


def _wrap(builder, value, type_name):
    return builder.call(builder.field(value, "wrap"), lower_use(builder, type_name))


def _element_at(builder, pointer, index):
    return pointer_at(builder, builder.use(pointer), index)


def types(builder, top):
    """Module-level type bindings: the llvm primitives as `type_<name>`, `type_pointer_u8`, `type_pointer_f32`,
    `type_pointer_f64`, `type_pointer_void`; `usize_bits`, the bit width of the triple's `usize` (a host number); the
    conversions `pointer_cast` and `pointer_to_integer`; `type_scratch`, the stack block a float's bytes go through (a
    struct of one i64: 8 bytes, 8-byte aligned); `type_input`, the input a reader reads (slice-llvm.atz's slice of u8: a
    borrowed view, never copied); `type_option_usize`, an option of a usize (option-llvm.atz: a position that may be
    absent), `option_usize_some`/`option_usize_none` its constructors.
    """
    for name in PRIMITIVES:
        top.append(builder.let("type_" + name, builder.field(builder.use("lib"), name)))
    top.append(
        builder.let(
            "type_input",
            builder.field(builder.call(builder.field(builder.use("slice"), "type"), builder.use("type_u8")), "type"),
        )
    )
    top.append(
        builder.let(
            "option_usize", builder.call(builder.field(builder.use("option"), "type"), builder.use("type_usize"))
        )
    )
    top.append(builder.let("type_option_usize", builder.field(builder.use("option_usize"), "type")))
    top.append(builder.let("option_usize_some", builder.field(builder.use("option_usize"), "some")))
    top.append(builder.let("option_usize_none", builder.field(builder.use("option_usize"), "none")))
    top.append(builder.let("usize_bits", builder.field(builder.use("lib"), "arch", "usize", "bits")))
    for name, element in [
        ("type_pointer_u8", "type_u8"),
        ("type_pointer_f32", "type_f32"),
        ("type_pointer_f64", "type_f64"),
        ("type_pointer_void", "type_void"),
    ]:
        top.append(builder.let(name, builder.call(builder.field(builder.use("lib"), "pointer"), builder.use(element))))
    top.append(builder.let("pointer_cast", builder.field(builder.use("lib"), "pointer_cast")))
    top.append(builder.let("pointer_to_integer", builder.field(builder.use("lib"), "pointer_to_integer")))
    top.append(
        builder.let(
            "type_scratch",
            builder.call(
                builder.field(builder.use("lib"), "struct"),
                builder.record(
                    entry("name", builder.string("inarybay.scratch")),
                    entry(
                        "fields",
                        builder.tuple(
                            builder.call(
                                builder.field(builder.use("lib"), "field"),
                                builder.record(
                                    entry("key", builder.string("word")), entry("type", builder.use("type_i64"))
                                ),
                            )
                        ),
                    ),
                ),
            ),
        )
    )


def errors(builder, top):
    """The error: `error_kind_declaration` (a union of the failure kinds, each a record of what it knows) and
    `type_error`, the record `{kind, node, offset}` (`node` the failing node's id, a C string; `offset`
    (`type_option_usize`) `some` of the byte offset in the input where the node started reading, `none` for a write
    error: a writer has no input position); `error_kind_<kind>` each kind's constructor; `type_context`, the record a
    node's function is given as its `node_context`: `{node, offset}` (`offset` `some` input position reading, `none`
    writing).
    """
    top.append(
        builder.let(
            "error_kind_declaration",
            builder.call(
                builder.field(builder.use("union"), "declare"),
                builder.tuple(*[builder.string(kind) for kind in ERROR_KINDS]),
            ),
        )
    )
    payloads = []
    for kind, fields in ERROR_KINDS.items():
        if fields:
            top.append(
                builder.let(
                    "error_kind_payload_" + kind,
                    builder.call(
                        builder.field(builder.use("lib"), "record"),
                        builder.record(*[entry(name, builder.use(type_name)) for name, type_name in fields]),
                    ),
                )
            )
            payloads.append(entry(kind, builder.use("error_kind_payload_" + kind)))
        else:
            payloads.append(entry(kind, builder.field(builder.use("lib"), "unit")))
    top.append(
        builder.let(
            "error_kind_implementation",
            builder.call(
                builder.field(builder.use("union"), "implement"),
                builder.record(
                    entry("union", builder.field(builder.use("error_kind_declaration"), "raw")),
                    entry("payloads", builder.record(*payloads)),
                ),
            ),
        )
    )
    top.append(builder.let("type_error_kind", builder.field(builder.use("error_kind_implementation"), "type")))
    for kind in ERROR_KINDS:
        top.append(
            builder.let(
                "error_kind_" + kind,
                builder.call(
                    builder.field(builder.field(builder.use("error_kind_implementation"), "make"), "get"),
                    builder.string(kind),
                ),
            )
        )
    top.append(
        builder.let(
            "type_error",
            builder.call(
                builder.field(builder.use("lib"), "record"),
                builder.record(
                    entry("kind", builder.use("type_error_kind")),
                    entry("node", builder.use("type_pointer_u8")),
                    entry("offset", builder.use("type_option_usize")),
                ),
            ),
        )
    )
    # what a node's function is told: the node's id and where it reads (none writing)
    top.append(
        builder.let(
            "type_context",
            builder.call(
                builder.field(builder.use("lib"), "record"),
                builder.record(
                    entry("node", builder.use("type_pointer_u8")), entry("offset", builder.use("type_option_usize"))
                ),
            ),
        )
    )


def dynamic_functions(builder, top):
    """The runtime dependencies (`SIGNATURES`), each bound by its name."""
    bodies = _bodies(builder)
    for name, (parameters, result_type) in SIGNATURES.items():
        library_function_dependency(
            builder,
            top,
            "lib",
            name,
            [name for name, _ in parameters],
            library_function_type(builder, "lib", [type_name for _, type_name in parameters], result_type),
            bodies[name],
        )


def _bodies(builder):
    module_builder = builder.module_builder
    add, subtract, multiply = module_builder.operator_add, module_builder.operator_sub, module_builder.operator_mul
    shift_left, shift_right_unsigned, or_, and_ = (
        module_builder.operator_shl,
        module_builder.operator_ushr,
        module_builder.operator_or,
        module_builder.operator_and,
    )
    less_than = module_builder.operator_lt
    value, index = builder.use("value"), builder.use("i")

    def as_u64(operand):
        return builder.module_builder.as_(operand, lower_use(builder, "type_u64"))

    def let_zero(name):
        return builder.let(name, _constant(builder, 0, "type_usize"))

    def byte_at(pointer, offset):
        return module_builder.as_(_element_at(builder, pointer, offset), lower_use(builder, "type_u64"))

    def significance_index(count, rank):
        """The memory index of the `rank`-th byte in significance order (most significant first big-endian)."""
        return builder.if_else(builder.use("big"), rank, subtract(subtract(count, rank), builder.number(1)))

    def bit_shift(position):
        """The shift of bit `position` within its byte: from the top (most significant bit first) or the bottom."""
        return builder.if_else(
            builder.use("most_significant_bit_first"),
            subtract(builder.number(7), module_builder.operator_mod(position, builder.number(8))),
            module_builder.operator_mod(position, builder.number(8)),
        )

    def scratch():
        """Statements binding `scratch_block`, a zeroed stack block a float fits (a value in a register has no address,
        so the bytes go through memory), and `scratch_pointer`, its address as a byte pointer."""
        return [
            builder.let(
                "scratch_block",
                builder.call(
                    builder.lower(builder.field(builder.use("values"), "zero")), lower_use(builder, "type_scratch")
                ),
            ),
            builder.let(
                "scratch_pointer",
                builder.call(
                    builder.lower(builder.field(builder.use("lib"), "address_of")),
                    builder.record(
                        entry("value", builder.use("scratch_block")), entry("to", lower_use(builder, "type_pointer_u8"))
                    ),
                ),
            ),
        ]

    def float_get(float_type, pointer_type, size):
        """A float of `size` bytes read through an aligned scratch block (reversed when big-endian)."""
        return body(
            builder,
            *scratch(),
            let_zero("i"),
            _while(
                builder,
                "copy",
                less_than(index, builder.number(size)),
                module_builder.set(
                    _element_at(
                        builder,
                        "scratch_pointer",
                        builder.if_else(builder.use("big"), subtract(builder.number(size - 1), index), index),
                    ),
                    _element_at(builder, "pointer", index),
                ),
                _increment(builder, "i"),
            ),
            builder.let(
                "read",
                pointer_at(
                    builder,
                    convert(
                        builder,
                        lower_use(builder, "pointer_cast"),
                        builder.use("scratch_pointer"),
                        lower_use(builder, pointer_type),
                    ),
                    builder.number(0),
                ),
            ),
            builder.let("result", module_builder.as_(builder.use("read"), lower_use(builder, float_type))),
            return_method(builder, builder.use("result")),
        )

    def float_put(float_type, pointer_type, size):
        """A float of `size` bytes written through a scratch block (reversed when big-endian)."""
        return body(
            builder,
            *scratch(),
            module_builder.set(
                pointer_at(
                    builder,
                    convert(
                        builder,
                        lower_use(builder, "pointer_cast"),
                        builder.use("scratch_pointer"),
                        lower_use(builder, pointer_type),
                    ),
                    builder.number(0),
                ),
                builder.use("value"),
            ),
            let_zero("i"),
            _while(
                builder,
                "copy",
                less_than(index, builder.number(size)),
                module_builder.set(
                    _element_at(builder, "pointer", index),
                    _element_at(
                        builder,
                        "scratch_pointer",
                        builder.if_else(builder.use("big"), subtract(builder.number(size - 1), index), index),
                    ),
                ),
                _increment(builder, "i"),
            ),
        )

    return {
        # the n bytes at p as an unsigned value, by endianness
        "inarybay_get_uint": body(
            builder,
            builder.let("value", _constant(builder, 0, "type_u64")),
            let_zero("i"),
            _while(
                builder,
                "loop",
                less_than(index, builder.use("length")),
                module_builder.set(
                    value,
                    or_(
                        shift_left(value, builder.number(8)),
                        byte_at("pointer", significance_index(builder.use("length"), index)),
                    ),
                ),
                _increment(builder, "i"),
            ),
            return_method(builder, value),
        ),
        # the low n bytes of v into p, by endianness
        "inarybay_put_uint": body(
            builder,
            builder.let("word", builder.use("value")),
            let_zero("i"),
            _while(
                builder,
                "loop",
                less_than(index, builder.use("length")),
                module_builder.set(
                    _element_at(
                        builder,
                        "pointer",
                        significance_index(
                            builder.use("length"), subtract(subtract(builder.use("length"), index), builder.number(1))
                        ),
                    ),
                    _wrap(builder, and_(builder.use("word"), builder.number(255)), "type_u8"),
                ),
                module_builder.set(builder.use("word"), shift_right_unsigned(builder.use("word"), builder.number(8))),
                _increment(builder, "i"),
            ),
        ),
        # n bits from bit `start`: most significant bit first, bit 0 is the most significant bit of byte 0 and the
        # value is assembled most significant bit first (network order); otherwise bit 0 is the least significant bit
        # of byte 0 and bit i of the value is bit start + i
        "inarybay_bits_get": body(
            builder,
            builder.let("value", _constant(builder, 0, "type_u64")),
            let_zero("i"),
            _while(
                builder,
                "loop",
                less_than(index, builder.use("length")),
                builder.let("position", add(builder.use("start"), index)),
                builder.let(
                    "bit",
                    and_(
                        shift_right_unsigned(
                            byte_at("pointer", module_builder.operator_div(builder.use("position"), builder.number(8))),
                            _wrap(builder, bit_shift(builder.use("position")), "type_u64"),
                        ),
                        builder.number(1),
                    ),
                ),
                module_builder.set(
                    value,
                    builder.if_else(
                        builder.use("most_significant_bit_first"),
                        or_(shift_left(value, builder.number(1)), builder.use("bit")),
                        or_(value, shift_left(builder.use("bit"), _wrap(builder, index, "type_u64"))),
                    ),
                ),
                _increment(builder, "i"),
            ),
            return_method(builder, value),
        ),
        # the low n bits of v into the field (bits outside it kept)
        "inarybay_bits_set": body(
            builder,
            let_zero("i"),
            _while(
                builder,
                "loop",
                less_than(index, builder.use("length")),
                builder.let(
                    "bit",
                    and_(
                        shift_right_unsigned(
                            value,
                            _wrap(
                                builder,
                                builder.if_else(
                                    builder.use("most_significant_bit_first"),
                                    subtract(subtract(builder.use("length"), builder.number(1)), index),
                                    index,
                                ),
                                "type_u64",
                            ),
                        ),
                        builder.number(1),
                    ),
                ),
                builder.let("position", add(builder.use("start"), index)),
                builder.let("shift", _wrap(builder, bit_shift(builder.use("position")), "type_u64")),
                builder.let("byte_index", module_builder.operator_div(builder.use("position"), builder.number(8))),
                builder.let("old", byte_at("pointer", builder.use("byte_index"))),
                builder.let(
                    "new",
                    or_(
                        and_(
                            builder.use("old"),
                            module_builder.operator_bit_not(
                                shift_left(as_u64(builder.number(1)), builder.use("shift"))
                            ),
                        ),
                        shift_left(builder.use("bit"), builder.use("shift")),
                    ),
                ),
                module_builder.set(
                    _element_at(builder, "pointer", builder.use("byte_index")),
                    _wrap(builder, and_(builder.use("new"), builder.number(255)), "type_u8"),
                ),
                _increment(builder, "i"),
            ),
        ),
        # the low `bits` bits of v as a signed value
        "inarybay_sign_extend": body(
            builder,
            builder.if_only(
                module_builder.operator_ge(builder.use("bits"), builder.number(64)),
                return_method(builder, _wrap(builder, value, "type_i64")),
            ),
            builder.let(
                "sign",
                shift_left(
                    as_u64(builder.number(1)),
                    _wrap(builder, subtract(builder.use("bits"), builder.number(1)), "type_u64"),
                ),
            ),
            builder.let(
                "mask",
                subtract(
                    shift_left(as_u64(builder.number(1)), _wrap(builder, builder.use("bits"), "type_u64")),
                    builder.number(1),
                ),
            ),
            builder.let("word", and_(value, builder.use("mask"))),
            return_method(
                builder,
                _wrap(
                    builder,
                    builder.if_else(
                        builder.equal(and_(builder.use("word"), builder.use("sign")), builder.number(0)),
                        builder.use("word"),
                        or_(builder.use("word"), module_builder.operator_bit_not(builder.use("mask"))),
                    ),
                    "type_i64",
                ),
            ),
        ),
        # v is representable in `bits` bits (signed: two's complement)
        "inarybay_fits": body(
            builder,
            builder.if_only(
                module_builder.operator_ge(builder.use("bits"), builder.number(64)),
                return_method(builder, module_builder.as_(builder.boolean(True), lower_use(builder, "type_i1"))),
            ),
            builder.if_only(
                builder.use("signed"),
                builder.sequence(
                    builder.let(
                        "limit",
                        shift_left(
                            module_builder.as_(builder.number(1), lower_use(builder, "type_i64")),
                            _wrap(builder, subtract(builder.use("bits"), builder.number(1)), "type_i64"),
                        ),
                    ),
                    return_method(
                        builder,
                        builder.if_else(
                            module_builder.operator_ge(value, module_builder.operator_neg(builder.use("limit"))),
                            less_than(value, builder.use("limit")),
                            module_builder.as_(builder.boolean(False), lower_use(builder, "type_i1")),
                        ),
                    ),
                ),
            ),
            return_method(
                builder,
                builder.equal(
                    shift_right_unsigned(
                        _wrap(builder, value, "type_u64"), _wrap(builder, builder.use("bits"), "type_u64")
                    ),
                    builder.number(0),
                ),
            ),
        ),
        # the unsigned v is representable in `bits` bits
        "inarybay_fits_unsigned": body(
            builder,
            builder.if_only(
                module_builder.operator_ge(builder.use("bits"), builder.number(64)),
                return_method(builder, module_builder.as_(builder.boolean(True), lower_use(builder, "type_i1"))),
            ),
            return_method(
                builder,
                builder.equal(
                    shift_right_unsigned(value, _wrap(builder, builder.use("bits"), "type_u64")), builder.number(0)
                ),
            ),
        ),
        "inarybay_bytes_equal": body(
            builder,
            builder.if_only(
                builder.not_(builder.equal(builder.use("left_length"), builder.use("right_length"))),
                return_method(builder, module_builder.as_(builder.boolean(False), lower_use(builder, "type_i1"))),
            ),
            let_zero("i"),
            _while(
                builder,
                "loop",
                less_than(index, builder.use("left_length")),
                builder.if_only(
                    builder.not_(
                        builder.equal(_element_at(builder, "left", index), _element_at(builder, "right", index))
                    ),
                    return_method(builder, module_builder.as_(builder.boolean(False), lower_use(builder, "type_i1"))),
                ),
                _increment(builder, "i"),
            ),
            return_method(builder, module_builder.as_(builder.boolean(True), lower_use(builder, "type_i1"))),
        ),
        # `some` index of the first occurrence of the dn (1 or more) bytes at d in the n bytes at p, `none` when there
        # is none (an occurrence starts before n - dn + 1)
        "inarybay_find": body(
            builder,
            let_zero("i"),
            _while(
                builder,
                "loop",
                module_builder.operator_le(add(index, builder.use("needle_length")), builder.use("length")),
                builder.if_only(
                    builder.call(
                        lower_use(builder, "inarybay_bytes_equal"),
                        builder.tuple(
                            module_builder.operator_add(builder.use("pointer"), index),
                            builder.use("needle_length"),
                            builder.use("needle"),
                            builder.use("needle_length"),
                        ),
                    ),
                    return_method(builder, _some(builder, index)),
                ),
                _increment(builder, "i"),
            ),
            return_method(builder, _none(builder)),
        ),
        # well-formed UTF-8 (no overlong forms, surrogates or values past U+10FFFF)
        "inarybay_utf8_valid": _utf8_body(builder),
        "inarybay_copy": body(
            builder,
            let_zero("i"),
            _while(
                builder,
                "loop",
                less_than(index, builder.use("length")),
                module_builder.set(_element_at(builder, "destination", index), _element_at(builder, "origin", index)),
                _increment(builder, "i"),
            ),
        ),
        # LEB128: the byte count of v, its bytes into p, and reading: the count of bytes of the varint at p within
        # n bytes (up to its last byte, at most 10: a tenth byte is the last a 64-bit value has, whatever its
        # continuation bit says; 0: the input ends first), whether the k-byte varint at p fits 64 bits (a tenth byte
        # holds bit 63 alone: 0 or 1), its value
        "inarybay_varint_length": body(
            builder,
            builder.let("word", shift_right_unsigned(value, builder.number(7))),
            builder.let("count", _constant(builder, 1, "type_usize")),
            _while(
                builder,
                "loop",
                builder.not_(builder.equal(builder.use("word"), builder.number(0))),
                module_builder.set(builder.use("word"), shift_right_unsigned(builder.use("word"), builder.number(7))),
                _increment(builder, "count"),
            ),
            return_method(builder, builder.use("count")),
        ),
        "inarybay_varint_put": body(
            builder,
            builder.let("word", value),
            let_zero("i"),
            _while(
                builder,
                "loop",
                module_builder.as_(builder.boolean(True), lower_use(builder, "type_i1")),
                builder.let("byte", and_(builder.use("word"), builder.number(127))),
                module_builder.set(builder.use("word"), shift_right_unsigned(builder.use("word"), builder.number(7))),
                builder.if_only(
                    builder.equal(builder.use("word"), builder.number(0)),
                    builder.sequence(
                        module_builder.set(
                            _element_at(builder, "pointer", index), _wrap(builder, builder.use("byte"), "type_u8")
                        ),
                        builder.module_builder.return_label("loop"),
                    ),
                ),
                module_builder.set(
                    _element_at(builder, "pointer", index),
                    _wrap(builder, or_(builder.use("byte"), builder.number(128)), "type_u8"),
                ),
                _increment(builder, "i"),
            ),
        ),
        "inarybay_varint_size": body(
            builder,
            let_zero("i"),
            _while(
                builder,
                "loop",
                less_than(index, builder.use("length")),
                builder.let(
                    "byte", module_builder.as_(_element_at(builder, "pointer", index), lower_use(builder, "type_u64"))
                ),
                builder.if_only(
                    builder.if_else(
                        builder.equal(index, builder.number(9)),
                        module_builder.as_(builder.boolean(True), lower_use(builder, "type_i1")),
                        builder.equal(and_(builder.use("byte"), builder.number(128)), builder.number(0)),
                    ),
                    return_method(builder, add(index, builder.number(1))),
                ),
                _increment(builder, "i"),
            ),
            return_method(builder, _constant(builder, 0, "type_usize")),
        ),
        "inarybay_varint_fits": body(
            builder,
            builder.if_only(
                less_than(builder.use("count"), builder.number(10)),
                return_method(builder, module_builder.as_(builder.boolean(True), lower_use(builder, "type_i1"))),
            ),
            return_method(
                builder,
                module_builder.operator_le(_element_at(builder, "pointer", builder.number(9)), builder.number(1)),
            ),
        ),
        "inarybay_varint_get": body(
            builder,
            builder.let("value", _constant(builder, 0, "type_u64")),
            let_zero("i"),
            _while(
                builder,
                "loop",
                less_than(index, builder.use("length")),
                builder.let(
                    "byte", module_builder.as_(_element_at(builder, "pointer", index), lower_use(builder, "type_u64"))
                ),
                module_builder.set(
                    value,
                    or_(
                        value,
                        shift_left(
                            and_(builder.use("byte"), builder.number(127)),
                            _wrap(builder, multiply(index, builder.number(7)), "type_u64"),
                        ),
                    ),
                ),
                _increment(builder, "i"),
            ),
            return_method(builder, value),
        ),
        # `some` last index below `before` where the dn (1 or more) bytes at d start within the n bytes at p, `none`
        # when there is none (an occurrence starts before n - dn + 1)
        "inarybay_find_back": body(
            builder,
            builder.if_only(
                module_builder.operator_gt(builder.use("needle_length"), builder.use("length")),
                return_method(builder, _none(builder)),
            ),
            builder.let("i", add(subtract(builder.use("length"), builder.use("needle_length")), builder.number(1))),
            builder.if_only(less_than(builder.use("before"), index), module_builder.set(index, builder.use("before"))),
            _while(
                builder,
                "loop",
                module_builder.operator_gt(index, builder.number(0)),
                module_builder.set(index, subtract(index, builder.number(1))),
                builder.if_only(
                    builder.call(
                        lower_use(builder, "inarybay_bytes_equal"),
                        builder.tuple(
                            add(builder.use("pointer"), index),
                            builder.use("needle_length"),
                            builder.use("needle"),
                            builder.use("needle_length"),
                        ),
                    ),
                    return_method(builder, _some(builder, index)),
                ),
            ),
            return_method(builder, _none(builder)),
        ),
        # Fixups (regions a stream root places after the rest of it is written) are records in a byte buffer:
        # `end` (1 byte), the position and the region's length (usizes, as 8 bytes each, little-endian:
        # FIXUP_HEADER_SIZE bytes of header), then the region's bytes. The length of the stream once they are placed:
        # start-relative ones extend it to their end, then it grows by the largest end distance.
        "inarybay_fixups_length": body(
            builder,
            builder.let("out", builder.use("length")),
            builder.let("tail", _constant(builder, 0, "type_usize")),
            let_zero("i"),
            _while(
                builder,
                "loop",
                less_than(index, builder.use("fixups_length")),
                *_fixup_fields(builder),
                builder.if_else(
                    builder.equal(builder.use("fixup_end"), builder.number(0)),
                    builder.if_only(
                        module_builder.operator_gt(
                            add(builder.use("fixup_position"), builder.use("fixup_length")), builder.use("out")
                        ),
                        module_builder.set(
                            builder.use("out"), add(builder.use("fixup_position"), builder.use("fixup_length"))
                        ),
                    ),
                    builder.if_only(
                        module_builder.operator_gt(builder.use("fixup_position"), builder.use("tail")),
                        module_builder.set(builder.use("tail"), builder.use("fixup_position")),
                    ),
                ),
                module_builder.set(
                    index, add(add(index, builder.number(FIXUP_HEADER_SIZE)), builder.use("fixup_length"))
                ),
            ),
            return_method(builder, add(builder.use("out"), builder.use("tail"))),
        ),
        # each region copied to its place in the `length` bytes at out (already that long, zero past what was
        # written): a start-relative one at its position, an end-relative one its position before the end
        "inarybay_fixups_apply": body(
            builder,
            let_zero("i"),
            _while(
                builder,
                "loop",
                less_than(index, builder.use("fixups_length")),
                *_fixup_fields(builder),
                builder.let(
                    "byte_index",
                    builder.if_else(
                        builder.equal(builder.use("fixup_end"), builder.number(0)),
                        builder.use("fixup_position"),
                        subtract(builder.use("length"), builder.use("fixup_position")),
                    ),
                ),
                builder.call(
                    lower_use(builder, "inarybay_copy"),
                    builder.tuple(
                        add(builder.use("out"), builder.use("byte_index")),
                        add(add(builder.use("fixups"), index), builder.number(FIXUP_HEADER_SIZE)),
                        builder.use("fixup_length"),
                    ),
                ),
                module_builder.set(
                    index, add(add(index, builder.number(FIXUP_HEADER_SIZE)), builder.use("fixup_length"))
                ),
            ),
        ),
        "inarybay_get_f64": float_get("type_f64", "type_pointer_f64", 8),
        "inarybay_put_f64": float_put("type_f64", "type_pointer_f64", 8),
        "inarybay_get_f32": float_get("type_f32", "type_pointer_f32", 4),
        "inarybay_put_f32": float_put("type_f32", "type_pointer_f32", 4),
    }


def _fixup_fields(builder):
    """In a fixup function's loop: the fixup at `i` of the buffer `fixups`: `fixup_end` its end flag, `fixup_position`
    its position, `fixup_length` its region's length (usizes: the u64 fields hold what a usize was, so the wrap is
    exact)."""
    add = builder.module_builder.operator_add

    def get(offset, count):
        return builder.call(
            lower_use(builder, "inarybay_get_uint"),
            builder.tuple(
                add(add(builder.use("fixups"), builder.use("i")), builder.number(offset)),
                builder.number(count),
                builder.module_builder.as_(builder.boolean(False), lower_use(builder, "type_i1")),
            ),
        )

    return [
        builder.let("fixup_end", get(0, 1)),
        builder.let("fixup_position", _wrap(builder, get(1, 8), "type_usize")),
        builder.let("fixup_length", _wrap(builder, get(9, 8), "type_usize")),
    ]


def _utf8_body(builder):
    """`inarybay_utf8_valid(p, n)`: each sequence a lead byte and its continuation bytes, the code point in range for
    its length (no overlong forms), not a surrogate, at most U+10FFFF."""
    module_builder = builder.module_builder
    add, less_than = module_builder.operator_add, module_builder.operator_lt
    and_, or_, shift_left = module_builder.operator_and, module_builder.operator_or, module_builder.operator_shl
    reject = return_method(builder, module_builder.as_(builder.boolean(False), lower_use(builder, "type_i1")))

    def byte(offset):
        return module_builder.as_(
            _element_at(builder, "pointer", add(builder.use("i"), builder.number(offset))),
            lower_use(builder, "type_i32"),
        )

    def continuation(offset):
        return builder.if_only(
            builder.not_(builder.equal(and_(byte(offset), builder.number(192)), builder.number(128))), reject
        )

    return body(
        builder,
        builder.let("i", _constant(builder, 0, "type_usize")),
        _while(
            builder,
            "loop",
            less_than(builder.use("i"), builder.use("length")),
            builder.let("byte", byte(0)),
            builder.if_else(
                less_than(builder.use("byte"), builder.number(128)),
                module_builder.set(builder.use("i"), add(builder.use("i"), builder.number(1))),
                builder.sequence(
                    builder.let(
                        "length",
                        builder.if_else(
                            builder.equal(and_(builder.use("byte"), builder.number(224)), builder.number(192)),
                            _constant(builder, 2, "type_usize"),
                            builder.if_else(
                                builder.equal(and_(builder.use("byte"), builder.number(240)), builder.number(224)),
                                _constant(builder, 3, "type_usize"),
                                builder.if_else(
                                    builder.equal(and_(builder.use("byte"), builder.number(248)), builder.number(240)),
                                    _constant(builder, 4, "type_usize"),
                                    _constant(builder, 0, "type_usize"),
                                ),
                            ),
                        ),
                    ),
                    builder.if_only(builder.equal(builder.use("length"), builder.number(0)), reject),
                    builder.if_only(
                        module_builder.operator_gt(add(builder.use("i"), builder.use("length")), builder.use("length")),
                        reject,
                    ),
                    continuation(1),
                    builder.if_only(
                        module_builder.operator_ge(builder.use("length"), builder.number(3)), continuation(2)
                    ),
                    builder.if_only(builder.equal(builder.use("length"), builder.number(4)), continuation(3)),
                    builder.let(
                        "copy",
                        builder.if_else(
                            builder.equal(builder.use("length"), builder.number(2)),
                            or_(
                                shift_left(and_(builder.use("byte"), builder.number(31)), builder.number(6)),
                                and_(byte(1), builder.number(63)),
                            ),
                            builder.if_else(
                                builder.equal(builder.use("length"), builder.number(3)),
                                or_(
                                    or_(
                                        shift_left(and_(builder.use("byte"), builder.number(15)), builder.number(12)),
                                        shift_left(and_(byte(1), builder.number(63)), builder.number(6)),
                                    ),
                                    and_(byte(2), builder.number(63)),
                                ),
                                or_(
                                    or_(
                                        or_(
                                            shift_left(
                                                and_(builder.use("byte"), builder.number(7)), builder.number(18)
                                            ),
                                            shift_left(and_(byte(1), builder.number(63)), builder.number(12)),
                                        ),
                                        shift_left(and_(byte(2), builder.number(63)), builder.number(6)),
                                    ),
                                    and_(byte(3), builder.number(63)),
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "min",
                        builder.if_else(
                            builder.equal(builder.use("length"), builder.number(2)),
                            _constant(builder, 128, "type_i32"),
                            builder.if_else(
                                builder.equal(builder.use("length"), builder.number(3)),
                                _constant(builder, 2048, "type_i32"),
                                _constant(builder, 65536, "type_i32"),
                            ),
                        ),
                    ),
                    builder.if_only(less_than(builder.use("copy"), builder.use("min")), reject),
                    builder.if_only(module_builder.operator_gt(builder.use("copy"), builder.number(0x10FFFF)), reject),
                    builder.if_only(
                        builder.if_else(
                            module_builder.operator_ge(builder.use("copy"), builder.number(0xD800)),
                            module_builder.operator_le(builder.use("copy"), builder.number(0xDFFF)),
                            module_builder.as_(builder.boolean(False), lower_use(builder, "type_i1")),
                        ),
                        reject,
                    ),
                    module_builder.set(builder.use("i"), add(builder.use("i"), builder.use("length"))),
                ),
            ),
        ),
        return_method(builder, module_builder.as_(builder.boolean(True), lower_use(builder, "type_i1"))),
    )
