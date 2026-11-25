"""inflate.atz: RFC 1951 (raw deflate, as zip entries and zlib/gzip payloads hold it) decoded on the dynamic target.

`inflate(bytes)` -> bytes (`list(ubyte)` both ways, the jvm class file decoder's input representation) decodes
every block up to and including the final one: stored blocks, fixed Huffman blocks and dynamic Huffman blocks (code
length codes with the repeat codes 16, 17 and 18, the 29 length and 30 distance codes with their extra bits, copies
overlapping their own output). No zlib or gzip wrapper. It throws `error.type` (`{kind, offset}`, `offset` the input
byte the decoder had reached) for a malformed stream, `kind` a union (`error.kind_type`) of what was wrong:
`truncated` (the input ended inside a block), `block_type` (the reserved type 3), `stored_length` (a stored block's
length and its complement disagree), `code_counts` (more literal/length or distance codes than the format has),
`code_lengths` (a repeat code with nothing to repeat or running past the last code, or no end-of-block code),
`oversubscribed` and `incomplete` (a code set that is not a prefix code; a single code of length one is accepted
as incomplete, as zlib does), `bad_code` (bits matching no code, or a length or distance symbol the format does
not define) and `distance {distance, available}` (a copy from before the start of the output). `error.text(error)`
describes one for people, `error.kind_name(kind)` names its kind.

The decoder is zlib's puff: canonical Huffman tables as a count per code length and the symbols in code order,
decoded a bit at a time (`state.decode`); the bit buffer, the input position and the output live in one object
(`state`) whose methods read bits and write output, the block decoders being functions over it."""

from . import errors
from ..source_builder import entry
from ..model.inarybay_shorthands import Library
from ..target_builder import body, return_method

FILE = "inflate.atz"
QUALIFIER = "inflate"

MAXIMUM_BITS = 15
MAXIMUM_LITERAL_LENGTH_CODES = 286
MAXIMUM_DISTANCE_CODES = 30
FIXED_LITERAL_LENGTH_CODES = 288
# the base length and extra bits of the length symbols 257 to 285, the base distance and extra bits of the distance
# symbols 0 to 29
LENGTH_BASES = [
    3,
    4,
    5,
    6,
    7,
    8,
    9,
    10,
    11,
    13,
    15,
    17,
    19,
    23,
    27,
    31,
    35,
    43,
    51,
    59,
    67,
    83,
    99,
    115,
    131,
    163,
    195,
    227,
    258,
]
LENGTH_EXTRA_BITS = [0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0]
DISTANCE_BASES = [
    1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537, 2049, 3073, 4097,
    6145, 8193, 12289, 16385, 24577,
]  # fmt: skip
DISTANCE_EXTRA_BITS = [0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13, 13]
# the order the code length code lengths are sent in
ORDER = [16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15]
# the fixed Huffman code: literal/length code lengths, then the 30 distance code lengths
FIXED_LENGTHS = [8] * 144 + [9] * 112 + [7] * 24 + [8] * 8 + [5] * MAXIMUM_DISTANCE_CODES

ERROR_KINDS = {
    "truncated": [],
    "block_type": [],
    "stored_length": [],
    "code_counts": [],
    "code_lengths": [],
    "oversubscribed": [],
    "incomplete": [],
    "bad_code": [],
    "distance": ["distance", "available"],
}
FUNCTIONS = ["kind_name", "error_text", "construct", "codes", "fixed", "dynamic", "inflate"]


def _records(builder, library, top):
    errors.declare(
        builder,
        library,
        top,
        {kind: [(name, library.int_type()) for name in fields] for kind, fields in ERROR_KINDS.items()},
    )
    # a canonical Huffman code: `count[length]` codes of each length (index 0: symbols with no code), `symbol` the coded
    # symbols in code order, `left` the unused codes (0: complete)
    library.record(top, "huffman")
    library.implement(
        top,
        "huffman",
        entry("count", library.list_type(library.int_type())),
        entry("symbol", library.list_type(library.int_type())),
        entry("left", library.int_type()),
    )


def _tables(builder, library, top):
    def integers(name, values):
        top.append(
            builder.let(name, builder.list_new(library.int_type(), *[builder.int_of(value) for value in values]))
        )

    integers("length_bases", LENGTH_BASES)
    integers("length_extra_bits", LENGTH_EXTRA_BITS)
    integers("distance_bases", DISTANCE_BASES)
    integers("distance_extra_bits", DISTANCE_EXTRA_BITS)
    integers("order", ORDER)
    integers("fixed_lengths", FIXED_LENGTHS)


def _state(builder, library, top):
    """The object `state`: the input and the position of the next byte to load into the bit buffer, the buffer and
    how many bits it holds, and the output so far."""
    integer = builder.int_of  # noqa: E741
    module_builder = builder.module_builder
    inner = lambda *fields: builder.field(builder.use("inner"), *fields)  # noqa: E731
    input_, position, bit_buffer, bit_count, out = (
        inner("input"),
        inner("position"),
        inner("bit_buffer"),
        inner("bit_count"),
        inner("out"),
    )
    fail = lambda kind, **fields: errors.throw(builder, library, kind, position, **fields)  # noqa: E731
    top.append(builder.let("state", builder.define_object(builder.use("definer"), QUALIFIER + ".state")))
    top.append(
        builder.object_implementation(
            builder.use("state"),
            builder.record(
                entry("input", library.ubytes_type()),
                entry("position", library.int_type()),
                entry("bit_buffer", library.int_type()),
                entry("bit_count", library.int_type()),
                entry("out", library.ubytes_type()),
            ),
        )
    )

    def method(name, argument_type, result_type, body_expression, throws):
        result_option = builder.option_type_some(result_type) if result_type is not None else builder.option_type_none()
        exception_option = (
            builder.module_builder.option_some_type(library.record_type("error"))
            if throws
            else builder.module_builder.option_none_type()
        )
        top.append(
            builder.method_implementation(
                builder.use("state"),
                name,
                argument_type,
                result_option,
                exception_option,
                builder.stage(body_expression),
            )
        )

    # the next input byte into the bit buffer (above the bits it holds); the input ending here is a truncated stream
    def load(target, count):
        return builder.sequence(
            builder.if_only(module_builder.operator_ge(position, library.length(input_)), fail("truncated")),
            module_builder.set(
                target,
                module_builder.operator_or(
                    target,
                    module_builder.operator_shl(
                        builder.call_method(library.get(input_, position), "wrap", library.int_type()), count
                    ),
                ),
            ),
            module_builder.set(position, module_builder.operator_add(position, integer(1))),
            module_builder.set(count, module_builder.operator_add(count, integer(8))),
        )

    # bits(count): the next `count` bits (at most 16; 0 gives 0), least significant first as deflate packs them
    method(
        "bits",
        library.int_type(),
        library.int_type(),
        builder.sequence(
            library.while_(
                "__fill", module_builder.operator_lt(bit_count, builder.use("arg")), load(bit_buffer, bit_count)
            ),
            builder.let(
                "__value",
                module_builder.operator_and(
                    bit_buffer,
                    module_builder.operator_sub(
                        module_builder.operator_shl(integer(1), builder.use("arg")), integer(1)
                    ),
                ),
            ),
            module_builder.set(bit_buffer, module_builder.operator_ushr(bit_buffer, builder.use("arg"))),
            module_builder.set(bit_count, module_builder.operator_sub(bit_count, builder.use("arg"))),
            builder.return_(builder.use("__value")),
        ),
        True,
    )
    # decode(huffman): the next symbol: codes are read a bit at a time, most significant bit first, against the count
    # of codes of each length (puff's decode); bits matching no code of any length is a bad code
    huffman = builder.use("arg")
    method(
        "decode",
        library.record_type("huffman"),
        library.int_type(),
        body(
            builder,
            builder.let("arg", builder.module_builder.as_(builder.use("arg"), library.body_record_type("huffman"))),
            builder.let("__code", integer(0)),
            builder.let("__first", integer(0)),
            builder.let("__index", integer(0)),
            builder.let("__length", integer(1)),
            library.while_(
                "__code_lengths",
                module_builder.operator_le(builder.use("__length"), integer(MAXIMUM_BITS)),
                builder.if_only(builder.equal(bit_count, integer(0)), load(bit_buffer, bit_count)),
                module_builder.set(
                    builder.use("__code"),
                    module_builder.operator_or(
                        builder.use("__code"), module_builder.operator_and(bit_buffer, integer(1))
                    ),
                ),
                module_builder.set(bit_buffer, module_builder.operator_ushr(bit_buffer, integer(1))),
                module_builder.set(bit_count, module_builder.operator_sub(bit_count, integer(1))),
                builder.let("__count", library.get(builder.field(huffman, "count"), builder.use("__length"))),
                builder.if_only(
                    module_builder.operator_lt(
                        module_builder.operator_sub(builder.use("__code"), builder.use("__count")),
                        builder.use("__first"),
                    ),
                    return_method(
                        builder,
                        library.get(
                            builder.field(huffman, "symbol"),
                            module_builder.operator_add(
                                builder.use("__index"),
                                module_builder.operator_sub(builder.use("__code"), builder.use("__first")),
                            ),
                        ),
                    ),
                ),
                module_builder.set(
                    builder.use("__index"), module_builder.operator_add(builder.use("__index"), builder.use("__count"))
                ),
                module_builder.set(
                    builder.use("__first"),
                    module_builder.operator_shl(
                        module_builder.operator_add(builder.use("__first"), builder.use("__count")), integer(1)
                    ),
                ),
                module_builder.set(
                    builder.use("__code"), module_builder.operator_shl(builder.use("__code"), integer(1))
                ),
                builder.increment(builder.use("__length")),
            ),
            fail("bad_code"),
        ),
        True,
    )

    # stored(): a stored block after its 3 header bits: the rest of that byte is dropped, then LEN, NLEN (its
    # complement) and LEN bytes copied to the output
    def byte_at(offset):
        return builder.call_method(
            library.get(input_, module_builder.operator_add(position, integer(offset))), "wrap", library.int_type()
        )

    method(
        "stored",
        builder.tuple(),
        None,
        builder.sequence(
            module_builder.set(bit_buffer, integer(0)),
            module_builder.set(bit_count, integer(0)),
            builder.if_only(
                module_builder.operator_gt(module_builder.operator_add(position, integer(4)), library.length(input_)),
                fail("truncated"),
            ),
            builder.let(
                "__length", module_builder.operator_or(byte_at(0), module_builder.operator_shl(byte_at(1), integer(8)))
            ),
            builder.let(
                "__length_complement",
                module_builder.operator_or(byte_at(2), module_builder.operator_shl(byte_at(3), integer(8))),
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        module_builder.operator_xor(builder.use("__length"), builder.use("__length_complement")),
                        integer(0xFFFF),
                    )
                ),
                fail("stored_length"),
            ),
            module_builder.set(position, module_builder.operator_add(position, integer(4))),
            builder.if_only(
                module_builder.operator_gt(
                    module_builder.operator_add(position, builder.use("__length")), library.length(input_)
                ),
                fail("truncated"),
            ),
            library.for_range(
                "__copy",
                "__i",
                builder.use("__length"),
                builder.push(out, library.get(input_, module_builder.operator_add(position, builder.use("__i")))),
            ),
            module_builder.set(position, module_builder.operator_add(position, builder.use("__length"))),
        ),
        True,
    )
    # put(symbol): a literal byte
    method(
        "put",
        library.int_type(),
        None,
        builder.push(out, builder.call_method(builder.use("arg"), "wrap", library.ubyte_type())),
        False,
    )
    # copy((length, distance)): `length` bytes repeated from `distance` back in the output, one at a time (a
    # distance below the length repeats what the copy itself wrote)
    method(
        "copy",
        builder.tuple(library.int_type(), library.int_type()),
        None,
        builder.sequence(
            builder.if_only(
                module_builder.operator_gt(library.argument_element(1), library.length(out)),
                fail("distance", distance=library.argument_element(1), available=library.length(out)),
            ),
            library.for_range(
                "__copy",
                "__i",
                library.argument_element(0),
                builder.push(
                    out, library.get(out, module_builder.operator_sub(library.length(out), library.argument_element(1)))
                ),
            ),
        ),
        True,
    )
    # error(kind): the error `kind` at the current offset (for the block decoders, which are functions)
    method(
        "error",
        library.union_type("error_kind"),
        library.record_type("error"),
        builder.sequence(
            builder.return_(library.make("error", entry("kind", builder.use("arg")), entry("offset", position)))
        ),
        False,
    )
    method("output", builder.tuple(), library.ubytes_type(), builder.sequence(builder.return_(out)), False)


def _functions(builder, library, top):
    integer = builder.int_of  # noqa: E741
    module_builder = builder.module_builder
    int_type = library.int_type()
    int_list_type = library.list_type(int_type)
    state_type = builder.field(builder.use("state"), "type")
    error_type = library.record_type("error")
    table = lambda name, i: library.get(builder.lower(builder.use(name)), i)  # noqa: E731

    def fail(state, kind, **fields):
        """Throws the error `kind` at the state `state`'s offset."""
        return builder.module_builder.throw_(
            builder.call_method(state, "error", errors.kind(builder, library, kind, **fields))
        )

    def zeros(name, count):
        """Statements (spliced: a binding is local to its sequence) binding `name` to a list of `n` zeros."""
        return [
            builder.let(name, library.new_list(int_type)),
            library.for_range("__zeros" + name, "__i", count, builder.push(builder.use(name), integer(0))),
        ]

    payload = builder.use("__payload")
    texts = {
        "truncated": [builder.string("the input ends inside a block")],
        "block_type": [builder.string("a block has the reserved type 3")],
        "stored_length": [builder.string("a stored block's length and its complement disagree")],
        "code_counts": [builder.string("a dynamic block declares more codes than the format has")],
        "code_lengths": [
            builder.string("a dynamic block's code lengths are malformed (a bad repeat, or no end-of-block code)")
        ],
        "oversubscribed": [builder.string("a code set is over-subscribed")],
        "incomplete": [builder.string("a code set is incomplete")],
        "bad_code": [builder.string("bits matching no code, or a symbol the format does not define")],
        "distance": [
            builder.string("a copy from "),
            builder.to_string(builder.field(payload, "distance")),
            builder.string(" bytes back with "),
            builder.to_string(builder.field(payload, "available")),
            builder.string(" bytes written"),
        ],
    }
    assert set(texts) == set(ERROR_KINDS)
    errors.functions(builder, library, top, texts)
    # construct((state, lengths, start, count)): the canonical Huffman code of the `count` code lengths at `start` in
    # `lengths` (puff's construct): over-subscribed lengths are an error; `left` tells the caller whether it is complete
    argument_element = library.argument_element

    def length_at(i):
        return library.get(argument_element(1), module_builder.operator_add(argument_element(2), i))

    library.define_function(
        top,
        "construct",
        builder.tuple(state_type, int_list_type, int_type, int_type),
        library.record_type("huffman"),
        body(
            builder,
            *zeros("__count", integer(MAXIMUM_BITS + 1)),
            library.for_range(
                "__count_lengths",
                "__current_symbol",
                argument_element(3),
                builder.let("__code_length", length_at(builder.use("__current_symbol"))),
                library.set_at(
                    builder.use("__count"),
                    builder.use("__code_length"),
                    module_builder.operator_add(
                        library.get(builder.use("__count"), builder.use("__code_length")), integer(1)
                    ),
                ),
            ),
            builder.let("__symbol", library.new_list(int_type)),
            builder.if_only(
                builder.equal(library.get(builder.use("__count"), integer(0)), argument_element(3)),
                return_method(
                    builder,
                    library.make(
                        "huffman",
                        entry("count", builder.use("__count")),
                        entry("symbol", builder.use("__symbol")),
                        entry("left", integer(0)),
                    ),
                ),
            ),
            builder.let("__left", integer(1)),
            builder.let("__length", integer(1)),
            library.while_(
                "__subscription",
                module_builder.operator_le(builder.use("__length"), integer(MAXIMUM_BITS)),
                module_builder.set(
                    builder.use("__left"),
                    module_builder.operator_sub(
                        module_builder.operator_shl(builder.use("__left"), integer(1)),
                        library.get(builder.use("__count"), builder.use("__length")),
                    ),
                ),
                builder.if_only(
                    module_builder.operator_lt(builder.use("__left"), integer(0)),
                    fail(argument_element(0), "oversubscribed"),
                ),
                builder.increment(builder.use("__length")),
            ),
            *zeros("__offsets", integer(MAXIMUM_BITS + 1)),
            library.for_range(
                "__offset_sums",
                "__i",
                integer(MAXIMUM_BITS - 1),
                builder.let("__code_length", module_builder.operator_add(builder.use("__i"), integer(1))),
                library.set_at(
                    builder.use("__offsets"),
                    module_builder.operator_add(builder.use("__code_length"), integer(1)),
                    module_builder.operator_add(
                        library.get(builder.use("__offsets"), builder.use("__code_length")),
                        library.get(builder.use("__count"), builder.use("__code_length")),
                    ),
                ),
            ),
            library.for_range("__fill", "__i", argument_element(3), builder.push(builder.use("__symbol"), integer(0))),
            library.for_range(
                "__place",
                "__current_symbol",
                argument_element(3),
                builder.let("__code_length", length_at(builder.use("__current_symbol"))),
                builder.if_only(
                    builder.not_(builder.equal(builder.use("__code_length"), integer(0))),
                    builder.sequence(
                        library.set_at(
                            builder.use("__symbol"),
                            library.get(builder.use("__offsets"), builder.use("__code_length")),
                            builder.use("__current_symbol"),
                        ),
                        library.set_at(
                            builder.use("__offsets"),
                            builder.use("__code_length"),
                            module_builder.operator_add(
                                library.get(builder.use("__offsets"), builder.use("__code_length")), integer(1)
                            ),
                        ),
                    ),
                ),
            ),
            return_method(
                builder,
                library.make(
                    "huffman",
                    entry("count", builder.use("__count")),
                    entry("symbol", builder.use("__symbol")),
                    entry("left", builder.use("__left")),
                ),
            ),
        ),
        error_type,
    )
    # codes((state, literal_length_code, distance_code)): the compressed data of a block up to its end-of-block code
    state = argument_element(0)
    bits = lambda count: builder.call_method(state, "bits", count)  # noqa: E731
    library.define_function(
        top,
        "codes",
        builder.tuple(state_type, library.record_type("huffman"), library.record_type("huffman")),
        None,
        builder.sequence(
            builder.let("__done", library.false()),
            library.while_(
                "__block",
                builder.not_(builder.use("__done")),
                builder.let("__symbol_read", builder.call_method(state, "decode", argument_element(1))),
                builder.if_else(
                    module_builder.operator_lt(builder.use("__symbol_read"), integer(256)),
                    builder.call_method(state, "put", builder.use("__symbol_read")),
                    builder.if_else(
                        builder.equal(builder.use("__symbol_read"), integer(256)),
                        module_builder.set(builder.use("__done"), library.true()),
                        builder.sequence(
                            builder.let(
                                "__length_symbol",
                                module_builder.operator_sub(builder.use("__symbol_read"), integer(257)),
                            ),
                            builder.if_only(
                                module_builder.operator_ge(builder.use("__length_symbol"), integer(len(LENGTH_BASES))),
                                fail(state, "bad_code"),
                            ),
                            builder.let(
                                "__length",
                                module_builder.operator_add(
                                    table("length_bases", builder.use("__length_symbol")),
                                    bits(table("length_extra_bits", builder.use("__length_symbol"))),
                                ),
                            ),
                            builder.let("__distance_symbol", builder.call_method(state, "decode", argument_element(2))),
                            builder.if_only(
                                module_builder.operator_ge(
                                    builder.use("__distance_symbol"), integer(MAXIMUM_DISTANCE_CODES)
                                ),
                                fail(state, "bad_code"),
                            ),
                            builder.let(
                                "__distance",
                                module_builder.operator_add(
                                    table("distance_bases", builder.use("__distance_symbol")),
                                    bits(table("distance_extra_bits", builder.use("__distance_symbol"))),
                                ),
                            ),
                            builder.call_method(
                                state, "copy", builder.tuple(builder.use("__length"), builder.use("__distance"))
                            ),
                        ),
                    ),
                ),
            ),
        ),
        error_type,
    )
    # fixed(state): a block of the fixed Huffman code (complete codes: construct cannot fail on them)
    state = builder.use("arg")
    library.define_function(
        top,
        "fixed",
        state_type,
        None,
        builder.sequence(
            builder.let(
                "__literal_length_code",
                library.call(
                    "construct",
                    state,
                    builder.lower(builder.use("fixed_lengths")),
                    integer(0),
                    integer(FIXED_LITERAL_LENGTH_CODES),
                ),
            ),
            builder.let(
                "__distance_code",
                library.call(
                    "construct",
                    state,
                    builder.lower(builder.use("fixed_lengths")),
                    integer(FIXED_LITERAL_LENGTH_CODES),
                    integer(MAXIMUM_DISTANCE_CODES),
                ),
            ),
            library.call("codes", state, builder.use("__literal_length_code"), builder.use("__distance_code")),
        ),
        error_type,
    )
    # dynamic(state): a block of its own codes: the counts, the code length code (which must be complete), the
    # literal/length and distance code lengths through it (16: repeat the last length 3 to 6 times, 17: 3 to 10
    # zeros, 18: 11 to 138 zeros), then the two codes, each complete or a single code of length one
    bits = lambda count: builder.call_method(state, "bits", count)  # noqa: E731
    bits_constant = lambda count: bits(integer(count))  # noqa: E731
    lengths = builder.use("__lengths")
    total = module_builder.operator_add(builder.use("__literal_length_count"), builder.use("__distance_count"))

    def incomplete(code, count):
        counts = module_builder.operator_add(
            library.get(builder.field(code, "count"), integer(0)), library.get(builder.field(code, "count"), integer(1))
        )
        return library.and_(
            module_builder.operator_gt(builder.field(code, "left"), integer(0)),
            builder.not_(builder.equal(count, counts)),
        )

    def repeat(label, symbol, length):
        """`symbol` code lengths of `length` appended at `__index`, which must stay within the counts."""
        return builder.sequence(
            builder.let("__repeat", symbol),
            builder.if_only(
                module_builder.operator_gt(
                    module_builder.operator_add(builder.use("__index"), builder.use("__repeat")), total
                ),
                fail(state, "code_lengths"),
            ),
            library.for_range(
                label,
                "__i",
                builder.use("__repeat"),
                library.set_at(lengths, builder.use("__index"), length),
                builder.increment(builder.use("__index")),
            ),
        )

    library.define_function(
        top,
        "dynamic",
        state_type,
        None,
        builder.sequence(
            builder.let("__literal_length_count", module_builder.operator_add(bits_constant(5), integer(257))),
            builder.let("__distance_count", module_builder.operator_add(bits_constant(5), integer(1))),
            builder.let("__code_length_count", module_builder.operator_add(bits_constant(4), integer(4))),
            builder.if_only(
                library.or_(
                    module_builder.operator_gt(
                        builder.use("__literal_length_count"), integer(MAXIMUM_LITERAL_LENGTH_CODES)
                    ),
                    module_builder.operator_gt(builder.use("__distance_count"), integer(MAXIMUM_DISTANCE_CODES)),
                ),
                fail(state, "code_counts"),
            ),
            *zeros("__code_length_lengths", integer(len(ORDER))),
            library.for_range(
                "__code_length_read",
                "__i",
                builder.use("__code_length_count"),
                library.set_at(
                    builder.use("__code_length_lengths"), table("order", builder.use("__i")), bits_constant(3)
                ),
            ),
            builder.let(
                "__code_length_code",
                library.call("construct", state, builder.use("__code_length_lengths"), integer(0), integer(len(ORDER))),
            ),
            builder.if_only(
                module_builder.operator_gt(builder.field(builder.use("__code_length_code"), "left"), integer(0)),
                fail(state, "incomplete"),
            ),
            *zeros("__lengths", total),
            builder.let("__index", integer(0)),
            library.while_(
                "__read",
                module_builder.operator_lt(builder.use("__index"), total),
                builder.let("__symbol_read", builder.call_method(state, "decode", builder.use("__code_length_code"))),
                builder.if_else(
                    module_builder.operator_lt(builder.use("__symbol_read"), integer(16)),
                    builder.sequence(
                        library.set_at(lengths, builder.use("__index"), builder.use("__symbol_read")),
                        builder.increment(builder.use("__index")),
                    ),
                    builder.if_else(
                        builder.equal(builder.use("__symbol_read"), integer(16)),
                        builder.sequence(
                            builder.if_only(
                                builder.equal(builder.use("__index"), integer(0)), fail(state, "code_lengths")
                            ),
                            builder.let(
                                "__last",
                                library.get(lengths, module_builder.operator_sub(builder.use("__index"), integer(1))),
                            ),
                            repeat(
                                "__run16",
                                module_builder.operator_add(integer(3), bits_constant(2)),
                                builder.use("__last"),
                            ),
                        ),
                        builder.if_else(
                            builder.equal(builder.use("__symbol_read"), integer(17)),
                            repeat("__run17", module_builder.operator_add(integer(3), bits_constant(3)), integer(0)),
                            repeat("__run18", module_builder.operator_add(integer(11), bits_constant(7)), integer(0)),
                        ),
                    ),
                ),
            ),
            builder.if_only(builder.equal(library.get(lengths, integer(256)), integer(0)), fail(state, "code_lengths")),
            builder.let(
                "__literal_length_code",
                library.call("construct", state, lengths, integer(0), builder.use("__literal_length_count")),
            ),
            builder.if_only(
                incomplete(builder.use("__literal_length_code"), builder.use("__literal_length_count")),
                fail(state, "incomplete"),
            ),
            builder.let(
                "__distance_code",
                library.call(
                    "construct", state, lengths, builder.use("__literal_length_count"), builder.use("__distance_count")
                ),
            ),
            builder.if_only(
                incomplete(builder.use("__distance_code"), builder.use("__distance_count")), fail(state, "incomplete")
            ),
            library.call("codes", state, builder.use("__literal_length_code"), builder.use("__distance_code")),
        ),
        error_type,
    )
    # inflate(bytes): every block through the final one
    library.define_function(
        top,
        "inflate",
        library.ubytes_type(),
        library.ubytes_type(),
        builder.sequence(
            builder.let(
                "__state",
                builder.call(
                    builder.lower(builder.field(builder.use("state"), "new")),
                    builder.record(
                        entry("input", builder.use("arg")),
                        entry("position", integer(0)),
                        entry("bit_buffer", integer(0)),
                        entry("bit_count", integer(0)),
                        entry("out", library.new_list(library.ubyte_type())),
                    ),
                ),
            ),
            builder.let("__last", library.false()),
            library.while_(
                "__blocks",
                builder.not_(builder.use("__last")),
                module_builder.set(
                    builder.use("__last"),
                    builder.equal(builder.call_method(builder.use("__state"), "bits", integer(1)), integer(1)),
                ),
                builder.let("__type", builder.call_method(builder.use("__state"), "bits", integer(2))),
                builder.if_else(
                    builder.equal(builder.use("__type"), integer(0)),
                    builder.call_method_no_argument(builder.use("__state"), "stored"),
                    builder.if_else(
                        builder.equal(builder.use("__type"), integer(1)),
                        library.call("fixed", builder.use("__state")),
                        builder.if_else(
                            builder.equal(builder.use("__type"), integer(2)),
                            library.call("dynamic", builder.use("__state")),
                            fail(builder.use("__state"), "block_type"),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.call_method_no_argument(builder.use("__state"), "output")),
        ),
        error_type,
    )


def module(builder):
    top = [builder.let("definer", builder.define()), builder.option_type_let()]
    library = Library(builder, QUALIFIER, "inflate")
    _records(builder, library, top)
    _tables(builder, library, top)
    _state(builder, library, top)
    for name in FUNCTIONS:
        library.declare(top, name)
    _functions(builder, library, top)
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(
                entry("inflate", builder.use("inflate")),
                entry("error", errors.export(builder, library)),
            )
        )
    )
    return top
