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
not define) and `distance {distance, available}` (a copy from before the start of the output). `error.text(err)`
describes one for people, `error.kind_name(kind)` names its kind.

The decoder is zlib's puff: canonical Huffman tables as a count per code length and the symbols in code order,
decoded a bit at a time (`state.decode`); the bit buffer, the input position and the output live in one object
(`state`) whose methods read bits and write output, the block decoders being functions over it."""

from . import errors
from ..source_builder import entry
from ..model.inarybay_shorthands import Library
from ..target_builder import body, return_method

FILE = "inflate.atz"
QUAL = "inflate"

MAXBITS = 15
MAXLCODES = 286
MAXDCODES = 30
FIXLCODES = 288
# the base length and extra bits of the length symbols 257 to 285, the base distance and extra bits of the distance
# symbols 0 to 29
LENS = [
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
LEXT = [0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0]
DISTS = [
    1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537, 2049, 3073, 4097,
    6145, 8193, 12289, 16385, 24577,
]  # fmt: skip
DEXT = [0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13, 13]
# the order the code length code lengths are sent in
ORDER = [16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15]
# the fixed Huffman code: literal/length code lengths, then the 30 distance code lengths
FIXED_LENGTHS = [8] * 144 + [9] * 112 + [7] * 24 + [8] * 8 + [5] * MAXDCODES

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


def _records(builder, L, top):
    errors.declare(
        builder, L, top, {kind: [(name, L.int_type()) for name in fields] for kind, fields in ERROR_KINDS.items()}
    )
    # a canonical Huffman code: `count[len]` codes of each length (index 0: symbols with no code), `symbol` the coded
    # symbols in code order, `left` the unused codes (0: complete)
    L.record(top, "huff")
    L.implement(
        top,
        "huff",
        entry("count", L.list_type(L.int_type())),
        entry("symbol", L.list_type(L.int_type())),
        entry("left", L.int_type()),
    )


def _tables(builder, L, top):
    def ints(name, values):
        top.append(builder.let(name, builder.list_new(L.int_type(), *[builder.int_of(v) for v in values])))

    ints("lens", LENS)
    ints("lext", LEXT)
    ints("dists", DISTS)
    ints("dext", DEXT)
    ints("order", ORDER)
    ints("fixed_lengths", FIXED_LENGTHS)


def _state(builder, L, top):
    """The object `state`: the input and the position of the next byte to load into the bit buffer, the buffer and
    how many bits it holds, and the output so far."""
    I = builder.int_of  # noqa: E741
    o = builder.module_builder
    inner = lambda *xs: builder.field(builder.use("inner"), *xs)  # noqa: E731
    input_, pos, bitbuf, bitcnt, out = inner("input"), inner("pos"), inner("bitbuf"), inner("bitcnt"), inner("out")
    fail = lambda kind, **fields: errors.throw(builder, L, kind, pos, **fields)  # noqa: E731
    top.append(builder.let("state", builder.define_object(builder.use("definer"), QUAL + ".state")))
    top.append(
        builder.object_implementation(
            builder.use("state"),
            builder.record(
                entry("input", L.ubytes_type()),
                entry("pos", L.int_type()),
                entry("bitbuf", L.int_type()),
                entry("bitcnt", L.int_type()),
                entry("out", L.ubytes_type()),
            ),
        )
    )

    def method(name, arg_t, ret, body_, throws):
        ret_t = builder.option_type_some(ret) if ret is not None else builder.option_type_none()
        exc_t = (
            builder.module_builder.option_some_type(L.record_type("err"))
            if throws
            else builder.module_builder.option_none_type()
        )
        top.append(builder.method_implementation(builder.use("state"), name, arg_t, ret_t, exc_t, builder.stage(body_)))

    # the next input byte into the bit buffer (above the bits it holds); the input ending here is a truncated stream
    def load(target, count):
        return builder.sequence(
            builder.if_only(o.operator_ge(pos, L.length(input_)), fail("truncated")),
            o.set(
                target,
                o.operator_or(
                    target, o.operator_shl(builder.call_method(L.get(input_, pos), "wrap", L.int_type()), count)
                ),
            ),
            o.set(pos, o.operator_add(pos, I(1))),
            o.set(count, o.operator_add(count, I(8))),
        )

    # bits(n): the next n bits (n at most 16; 0 gives 0), least significant first as deflate packs them
    method(
        "bits",
        L.int_type(),
        L.int_type(),
        builder.sequence(
            L.while_("__fill", o.operator_lt(bitcnt, builder.use("arg")), load(bitbuf, bitcnt)),
            builder.let("__v", o.operator_and(bitbuf, o.operator_sub(o.operator_shl(I(1), builder.use("arg")), I(1)))),
            o.set(bitbuf, o.operator_ushr(bitbuf, builder.use("arg"))),
            o.set(bitcnt, o.operator_sub(bitcnt, builder.use("arg"))),
            builder.return_(builder.use("__v")),
        ),
        True,
    )
    # decode(huff): the next symbol: codes are read a bit at a time, most significant bit first, against the count
    # of codes of each length (puff's decode); bits matching no code of any length is a bad code
    huff = builder.use("arg")
    method(
        "decode",
        L.record_type("huff"),
        L.int_type(),
        body(
            builder,
            builder.let("arg", builder.module_builder.as_(builder.use("arg"), L.body_record_type("huff"))),
            builder.let("__code", I(0)),
            builder.let("__first", I(0)),
            builder.let("__index", I(0)),
            builder.let("__len", I(1)),
            L.while_(
                "__lens",
                o.operator_le(builder.use("__len"), I(MAXBITS)),
                builder.if_only(builder.equal(bitcnt, I(0)), load(bitbuf, bitcnt)),
                o.set(builder.use("__code"), o.operator_or(builder.use("__code"), o.operator_and(bitbuf, I(1)))),
                o.set(bitbuf, o.operator_ushr(bitbuf, I(1))),
                o.set(bitcnt, o.operator_sub(bitcnt, I(1))),
                builder.let("__count", L.get(builder.field(huff, "count"), builder.use("__len"))),
                builder.if_only(
                    o.operator_lt(
                        o.operator_sub(builder.use("__code"), builder.use("__count")), builder.use("__first")
                    ),
                    return_method(
                        builder,
                        L.get(
                            builder.field(huff, "symbol"),
                            o.operator_add(
                                builder.use("__index"), o.operator_sub(builder.use("__code"), builder.use("__first"))
                            ),
                        ),
                    ),
                ),
                o.set(builder.use("__index"), o.operator_add(builder.use("__index"), builder.use("__count"))),
                o.set(
                    builder.use("__first"),
                    o.operator_shl(o.operator_add(builder.use("__first"), builder.use("__count")), I(1)),
                ),
                o.set(builder.use("__code"), o.operator_shl(builder.use("__code"), I(1))),
                builder.increment(builder.use("__len")),
            ),
            fail("bad_code"),
        ),
        True,
    )
    # stored(): a stored block after its 3 header bits: the rest of that byte is dropped, then LEN, NLEN (its
    # complement) and LEN bytes copied to the output
    byte_at = lambda off: builder.call_method(
        L.get(input_, o.operator_add(pos, I(off))), "wrap", L.int_type()
    )  # noqa: E731
    method(
        "stored",
        builder.tuple(),
        None,
        builder.sequence(
            o.set(bitbuf, I(0)),
            o.set(bitcnt, I(0)),
            builder.if_only(o.operator_gt(o.operator_add(pos, I(4)), L.length(input_)), fail("truncated")),
            builder.let("__len", o.operator_or(byte_at(0), o.operator_shl(byte_at(1), I(8)))),
            builder.let("__nlen", o.operator_or(byte_at(2), o.operator_shl(byte_at(3), I(8)))),
            builder.if_only(
                builder.not_(builder.equal(o.operator_xor(builder.use("__len"), builder.use("__nlen")), I(0xFFFF))),
                fail("stored_length"),
            ),
            o.set(pos, o.operator_add(pos, I(4))),
            builder.if_only(
                o.operator_gt(o.operator_add(pos, builder.use("__len")), L.length(input_)), fail("truncated")
            ),
            L.for_range(
                "__copy",
                "__i",
                builder.use("__len"),
                builder.push(out, L.get(input_, o.operator_add(pos, builder.use("__i")))),
            ),
            o.set(pos, o.operator_add(pos, builder.use("__len"))),
        ),
        True,
    )
    # put(symbol): a literal byte
    method(
        "put",
        L.int_type(),
        None,
        builder.push(out, builder.call_method(builder.use("arg"), "wrap", L.ubyte_type())),
        False,
    )
    # copy((length, distance)): `length` bytes repeated from `distance` back in the output, one at a time (a
    # distance below the length repeats what the copy itself wrote)
    method(
        "copy",
        builder.tuple(L.int_type(), L.int_type()),
        None,
        builder.sequence(
            builder.if_only(
                o.operator_gt(L.argument_element(1), L.length(out)),
                fail("distance", distance=L.argument_element(1), available=L.length(out)),
            ),
            L.for_range(
                "__copy",
                "__i",
                L.argument_element(0),
                builder.push(out, L.get(out, o.operator_sub(L.length(out), L.argument_element(1)))),
            ),
        ),
        True,
    )
    # err(kind): the error `kind` at the current offset (for the block decoders, which are functions)
    method(
        "err",
        L.union_type("error_kind"),
        L.record_type("err"),
        builder.sequence(builder.return_(L.make("err", entry("kind", builder.use("arg")), entry("offset", pos)))),
        False,
    )
    method("output", builder.tuple(), L.ubytes_type(), builder.sequence(builder.return_(out)), False)


def _functions(builder, L, top):
    I = builder.int_of  # noqa: E741
    o = builder.module_builder
    int_t = L.int_type()
    ints_t = L.list_type(int_t)
    state_t = builder.field(builder.use("state"), "type")
    err_t = L.record_type("err")
    table = lambda name, i: L.get(builder.lower(builder.use(name)), i)  # noqa: E731

    def fail(st, kind, **fields):
        """Throws the error `kind` at the state `st`'s offset."""
        return builder.module_builder.throw_(builder.call_method(st, "err", errors.kind(builder, L, kind, **fields)))

    def zeros(name, n):
        """Statements (spliced: a binding is local to its sequence) binding `name` to a list of `n` zeros."""
        return [
            builder.let(name, L.new_list(int_t)),
            L.for_range("__z" + name, "__i", n, builder.push(builder.use(name), I(0))),
        ]

    k = builder.use("__k")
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
            builder.to_string(builder.field(k, "distance")),
            builder.string(" bytes back with "),
            builder.to_string(builder.field(k, "available")),
            builder.string(" bytes written"),
        ],
    }
    assert set(texts) == set(ERROR_KINDS)
    errors.functions(builder, L, top, texts)
    # construct((st, lengths, start, n)): the canonical Huffman code of the `n` code lengths at `start` in `lengths`
    # (puff's construct): over-subscribed lengths are an error; `left` tells the caller whether it is complete
    a = L.argument_element
    length_at = lambda i: L.get(a(1), o.operator_add(a(2), i))  # noqa: E731
    L.define_function(
        top,
        "construct",
        builder.tuple(state_t, ints_t, int_t, int_t),
        L.record_type("huff"),
        body(
            builder,
            *zeros("__count", I(MAXBITS + 1)),
            L.for_range(
                "__cnt",
                "__s",
                a(3),
                builder.let("__l", length_at(builder.use("__s"))),
                L.set_at(
                    builder.use("__count"),
                    builder.use("__l"),
                    o.operator_add(L.get(builder.use("__count"), builder.use("__l")), I(1)),
                ),
            ),
            builder.let("__symbol", L.new_list(int_t)),
            builder.if_only(
                builder.equal(L.get(builder.use("__count"), I(0)), a(3)),
                return_method(
                    builder,
                    L.make(
                        "huff",
                        entry("count", builder.use("__count")),
                        entry("symbol", builder.use("__symbol")),
                        entry("left", I(0)),
                    ),
                ),
            ),
            builder.let("__left", I(1)),
            builder.let("__len", I(1)),
            L.while_(
                "__sub",
                o.operator_le(builder.use("__len"), I(MAXBITS)),
                o.set(
                    builder.use("__left"),
                    o.operator_sub(
                        o.operator_shl(builder.use("__left"), I(1)), L.get(builder.use("__count"), builder.use("__len"))
                    ),
                ),
                builder.if_only(o.operator_lt(builder.use("__left"), I(0)), fail(a(0), "oversubscribed")),
                builder.increment(builder.use("__len")),
            ),
            *zeros("__offs", I(MAXBITS + 1)),
            L.for_range(
                "__off",
                "__i",
                I(MAXBITS - 1),
                builder.let("__l", o.operator_add(builder.use("__i"), I(1))),
                L.set_at(
                    builder.use("__offs"),
                    o.operator_add(builder.use("__l"), I(1)),
                    o.operator_add(
                        L.get(builder.use("__offs"), builder.use("__l")),
                        L.get(builder.use("__count"), builder.use("__l")),
                    ),
                ),
            ),
            L.for_range("__fill", "__i", a(3), builder.push(builder.use("__symbol"), I(0))),
            L.for_range(
                "__place",
                "__s",
                a(3),
                builder.let("__l", length_at(builder.use("__s"))),
                builder.if_only(
                    builder.not_(builder.equal(builder.use("__l"), I(0))),
                    builder.sequence(
                        L.set_at(
                            builder.use("__symbol"),
                            L.get(builder.use("__offs"), builder.use("__l")),
                            builder.use("__s"),
                        ),
                        L.set_at(
                            builder.use("__offs"),
                            builder.use("__l"),
                            o.operator_add(L.get(builder.use("__offs"), builder.use("__l")), I(1)),
                        ),
                    ),
                ),
            ),
            return_method(
                builder,
                L.make(
                    "huff",
                    entry("count", builder.use("__count")),
                    entry("symbol", builder.use("__symbol")),
                    entry("left", builder.use("__left")),
                ),
            ),
        ),
        err_t,
    )
    # codes((st, lencode, distcode)): the compressed data of a block up to its end-of-block code
    st = a(0)
    bits = lambda n: builder.call_method(st, "bits", n)  # noqa: E731
    L.define_function(
        top,
        "codes",
        builder.tuple(state_t, L.record_type("huff"), L.record_type("huff")),
        None,
        builder.sequence(
            builder.let("__done", L.false()),
            L.while_(
                "__block",
                builder.not_(builder.use("__done")),
                builder.let("__sym", builder.call_method(st, "decode", a(1))),
                builder.if_else(
                    o.operator_lt(builder.use("__sym"), I(256)),
                    builder.call_method(st, "put", builder.use("__sym")),
                    builder.if_else(
                        builder.equal(builder.use("__sym"), I(256)),
                        o.set(builder.use("__done"), L.true()),
                        builder.sequence(
                            builder.let("__ls", o.operator_sub(builder.use("__sym"), I(257))),
                            builder.if_only(o.operator_ge(builder.use("__ls"), I(len(LENS))), fail(st, "bad_code")),
                            builder.let(
                                "__len",
                                o.operator_add(
                                    table("lens", builder.use("__ls")), bits(table("lext", builder.use("__ls")))
                                ),
                            ),
                            builder.let("__ds", builder.call_method(st, "decode", a(2))),
                            builder.if_only(o.operator_ge(builder.use("__ds"), I(MAXDCODES)), fail(st, "bad_code")),
                            builder.let(
                                "__dist",
                                o.operator_add(
                                    table("dists", builder.use("__ds")), bits(table("dext", builder.use("__ds")))
                                ),
                            ),
                            builder.call_method(st, "copy", builder.tuple(builder.use("__len"), builder.use("__dist"))),
                        ),
                    ),
                ),
            ),
        ),
        err_t,
    )
    # fixed(st): a block of the fixed Huffman code (complete codes: construct cannot fail on them)
    st = builder.use("arg")
    L.define_function(
        top,
        "fixed",
        state_t,
        None,
        builder.sequence(
            builder.let(
                "__lencode", L.call("construct", st, builder.lower(builder.use("fixed_lengths")), I(0), I(FIXLCODES))
            ),
            builder.let(
                "__distcode",
                L.call("construct", st, builder.lower(builder.use("fixed_lengths")), I(FIXLCODES), I(MAXDCODES)),
            ),
            L.call("codes", st, builder.use("__lencode"), builder.use("__distcode")),
        ),
        err_t,
    )
    # dynamic(st): a block of its own codes: the counts, the code length code (which must be complete), the
    # literal/length and distance code lengths through it (16: repeat the last length 3 to 6 times, 17: 3 to 10
    # zeros, 18: 11 to 138 zeros), then the two codes, each complete or a single code of length one
    bits = lambda n: builder.call_method(st, "bits", n)  # noqa: E731
    bitsn = lambda n: bits(I(n))  # noqa: E731
    lengths = builder.use("__lengths")
    total = o.operator_add(builder.use("__nlen"), builder.use("__ndist"))

    def incomplete(code, n):
        counts = o.operator_add(L.get(builder.field(code, "count"), I(0)), L.get(builder.field(code, "count"), I(1)))
        return L.and_(o.operator_gt(builder.field(code, "left"), I(0)), builder.not_(builder.equal(n, counts)))

    def repeat(label, symbol, length):
        """`symbol` code lengths of `length` appended at `__index`, which must stay within the counts."""
        return builder.sequence(
            builder.let("__rep", symbol),
            builder.if_only(
                o.operator_gt(o.operator_add(builder.use("__index"), builder.use("__rep")), total),
                fail(st, "code_lengths"),
            ),
            L.for_range(
                label,
                "__i",
                builder.use("__rep"),
                L.set_at(lengths, builder.use("__index"), length),
                builder.increment(builder.use("__index")),
            ),
        )

    L.define_function(
        top,
        "dynamic",
        state_t,
        None,
        builder.sequence(
            builder.let("__nlen", o.operator_add(bitsn(5), I(257))),
            builder.let("__ndist", o.operator_add(bitsn(5), I(1))),
            builder.let("__ncode", o.operator_add(bitsn(4), I(4))),
            builder.if_only(
                L.or_(
                    o.operator_gt(builder.use("__nlen"), I(MAXLCODES)),
                    o.operator_gt(builder.use("__ndist"), I(MAXDCODES)),
                ),
                fail(st, "code_counts"),
            ),
            *zeros("__clens", I(len(ORDER))),
            L.for_range(
                "__cl",
                "__i",
                builder.use("__ncode"),
                L.set_at(builder.use("__clens"), table("order", builder.use("__i")), bitsn(3)),
            ),
            builder.let("__clcode", L.call("construct", st, builder.use("__clens"), I(0), I(len(ORDER)))),
            builder.if_only(
                o.operator_gt(builder.field(builder.use("__clcode"), "left"), I(0)), fail(st, "incomplete")
            ),
            *zeros("__lengths", total),
            builder.let("__index", I(0)),
            L.while_(
                "__read",
                o.operator_lt(builder.use("__index"), total),
                builder.let("__sym", builder.call_method(st, "decode", builder.use("__clcode"))),
                builder.if_else(
                    o.operator_lt(builder.use("__sym"), I(16)),
                    builder.sequence(
                        L.set_at(lengths, builder.use("__index"), builder.use("__sym")),
                        builder.increment(builder.use("__index")),
                    ),
                    builder.if_else(
                        builder.equal(builder.use("__sym"), I(16)),
                        builder.sequence(
                            builder.if_only(builder.equal(builder.use("__index"), I(0)), fail(st, "code_lengths")),
                            builder.let("__last", L.get(lengths, o.operator_sub(builder.use("__index"), I(1)))),
                            repeat("__run16", o.operator_add(I(3), bitsn(2)), builder.use("__last")),
                        ),
                        builder.if_else(
                            builder.equal(builder.use("__sym"), I(17)),
                            repeat("__run17", o.operator_add(I(3), bitsn(3)), I(0)),
                            repeat("__run18", o.operator_add(I(11), bitsn(7)), I(0)),
                        ),
                    ),
                ),
            ),
            builder.if_only(builder.equal(L.get(lengths, I(256)), I(0)), fail(st, "code_lengths")),
            builder.let("__lencode", L.call("construct", st, lengths, I(0), builder.use("__nlen"))),
            builder.if_only(incomplete(builder.use("__lencode"), builder.use("__nlen")), fail(st, "incomplete")),
            builder.let("__distcode", L.call("construct", st, lengths, builder.use("__nlen"), builder.use("__ndist"))),
            builder.if_only(incomplete(builder.use("__distcode"), builder.use("__ndist")), fail(st, "incomplete")),
            L.call("codes", st, builder.use("__lencode"), builder.use("__distcode")),
        ),
        err_t,
    )
    # inflate(bytes): every block through the final one
    L.define_function(
        top,
        "inflate",
        L.ubytes_type(),
        L.ubytes_type(),
        builder.sequence(
            builder.let(
                "__st",
                builder.call(
                    builder.lower(builder.field(builder.use("state"), "new")),
                    builder.record(
                        entry("input", builder.use("arg")),
                        entry("pos", I(0)),
                        entry("bitbuf", I(0)),
                        entry("bitcnt", I(0)),
                        entry("out", L.new_list(L.ubyte_type())),
                    ),
                ),
            ),
            builder.let("__last", L.false()),
            L.while_(
                "__blocks",
                builder.not_(builder.use("__last")),
                o.set(
                    builder.use("__last"), builder.equal(builder.call_method(builder.use("__st"), "bits", I(1)), I(1))
                ),
                builder.let("__type", builder.call_method(builder.use("__st"), "bits", I(2))),
                builder.if_else(
                    builder.equal(builder.use("__type"), I(0)),
                    builder.call_method_no_argument(builder.use("__st"), "stored"),
                    builder.if_else(
                        builder.equal(builder.use("__type"), I(1)),
                        L.call("fixed", builder.use("__st")),
                        builder.if_else(
                            builder.equal(builder.use("__type"), I(2)),
                            L.call("dynamic", builder.use("__st")),
                            fail(builder.use("__st"), "block_type"),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.call_method_no_argument(builder.use("__st"), "output")),
        ),
        err_t,
    )


def module(builder):
    top = [builder.let("definer", builder.define()), builder.option_type_let()]
    L = Library(builder, QUAL, "inflate")
    _records(builder, L, top)
    _tables(builder, L, top)
    _state(builder, L, top)
    for name in FUNCTIONS:
        L.declare(top, name)
    _functions(builder, L, top)
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(
                entry("inflate", builder.use("inflate")),
                entry("error", errors.export(builder, L)),
            )
        )
    )
    return top
