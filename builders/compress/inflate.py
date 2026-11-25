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
from ..eco_mb import p
from ..model.iby import Lib
from ..target_mb import body, ret_m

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


def _records(e, L, top):
    errors.declare(e, L, top, {kind: [(name, L.int_t()) for name in fields] for kind, fields in ERROR_KINDS.items()})
    # a canonical Huffman code: `count[len]` codes of each length (index 0: symbols with no code), `symbol` the coded
    # symbols in code order, `left` the unused codes (0: complete)
    L.record(top, "huff")
    L.impl(top, "huff", p("count", L.list_t(L.int_t())), p("symbol", L.list_t(L.int_t())), p("left", L.int_t()))


def _tables(e, L, top):
    def ints(name, values):
        top.append(e.let(name, e.list_new(L.int_t(), *[e.int_of(v) for v in values])))

    ints("lens", LENS)
    ints("lext", LEXT)
    ints("dists", DISTS)
    ints("dext", DEXT)
    ints("order", ORDER)
    ints("fixed_lengths", FIXED_LENGTHS)


def _state(e, L, top):
    """The object `state`: the input and the position of the next byte to load into the bit buffer, the buffer and
    how many bits it holds, and the output so far."""
    I = e.int_of  # noqa: E741
    o = e.mb
    inner = lambda *xs: e.fld(e.v("inner"), *xs)  # noqa: E731
    input_, pos, bitbuf, bitcnt, out = inner("input"), inner("pos"), inner("bitbuf"), inner("bitcnt"), inner("out")
    fail = lambda kind, **fields: errors.throw(e, L, kind, pos, **fields)  # noqa: E731
    top.append(e.let("state", e.def_object(e.v("d"), QUAL + ".state")))
    top.append(
        e.object_impl(
            e.v("state"),
            e.rec(
                p("input", L.ubytes_t()),
                p("pos", L.int_t()),
                p("bitbuf", L.int_t()),
                p("bitcnt", L.int_t()),
                p("out", L.ubytes_t()),
            ),
        )
    )

    def method(name, arg_t, ret, body_, throws):
        ret_t = e.option_type_some(ret) if ret is not None else e.option_type_none()
        exc_t = e.mb.opt_some_type(L.T("err")) if throws else e.mb.opt_none_type()
        top.append(e.method_impl(e.v("state"), name, arg_t, ret_t, exc_t, e.stage(body_)))

    # the next input byte into the bit buffer (above the bits it holds); the input ending here is a truncated stream
    def load(target, count):
        return e.seq(
            e.if_only(o.operator_ge(pos, L.length(input_)), fail("truncated")),
            o.set(
                target, o.operator_or(target, o.operator_shl(e.call_m(L.get(input_, pos), "wrap", L.int_t()), count))
            ),
            o.set(pos, o.operator_add(pos, I(1))),
            o.set(count, o.operator_add(count, I(8))),
        )

    # bits(n): the next n bits (n at most 16; 0 gives 0), least significant first as deflate packs them
    method(
        "bits",
        L.int_t(),
        L.int_t(),
        e.seq(
            L.while_("__fill", o.operator_lt(bitcnt, e.v("arg")), load(bitbuf, bitcnt)),
            e.let("__v", o.operator_and(bitbuf, o.operator_sub(o.operator_shl(I(1), e.v("arg")), I(1)))),
            o.set(bitbuf, o.operator_ushr(bitbuf, e.v("arg"))),
            o.set(bitcnt, o.operator_sub(bitcnt, e.v("arg"))),
            e.ret(e.v("__v")),
        ),
        True,
    )
    # decode(huff): the next symbol: codes are read a bit at a time, most significant bit first, against the count
    # of codes of each length (puff's decode); bits matching no code of any length is a bad code
    huff = e.v("arg")
    method(
        "decode",
        L.T("huff"),
        L.int_t(),
        body(
            e,
            e.let("arg", e.mb.as_(e.v("arg"), L.rt("huff"))),
            e.let("__code", I(0)),
            e.let("__first", I(0)),
            e.let("__index", I(0)),
            e.let("__len", I(1)),
            L.while_(
                "__lens",
                o.operator_le(e.v("__len"), I(MAXBITS)),
                e.if_only(e.eq(bitcnt, I(0)), load(bitbuf, bitcnt)),
                o.set(e.v("__code"), o.operator_or(e.v("__code"), o.operator_and(bitbuf, I(1)))),
                o.set(bitbuf, o.operator_ushr(bitbuf, I(1))),
                o.set(bitcnt, o.operator_sub(bitcnt, I(1))),
                e.let("__count", L.get(e.fld(huff, "count"), e.v("__len"))),
                e.if_only(
                    o.operator_lt(o.operator_sub(e.v("__code"), e.v("__count")), e.v("__first")),
                    ret_m(
                        e,
                        L.get(
                            e.fld(huff, "symbol"),
                            o.operator_add(e.v("__index"), o.operator_sub(e.v("__code"), e.v("__first"))),
                        ),
                    ),
                ),
                o.set(e.v("__index"), o.operator_add(e.v("__index"), e.v("__count"))),
                o.set(e.v("__first"), o.operator_shl(o.operator_add(e.v("__first"), e.v("__count")), I(1))),
                o.set(e.v("__code"), o.operator_shl(e.v("__code"), I(1))),
                e.incr(e.v("__len")),
            ),
            fail("bad_code"),
        ),
        True,
    )
    # stored(): a stored block after its 3 header bits: the rest of that byte is dropped, then LEN, NLEN (its
    # complement) and LEN bytes copied to the output
    byte_at = lambda off: e.call_m(L.get(input_, o.operator_add(pos, I(off))), "wrap", L.int_t())  # noqa: E731
    method(
        "stored",
        e.tup(),
        None,
        e.seq(
            o.set(bitbuf, I(0)),
            o.set(bitcnt, I(0)),
            e.if_only(o.operator_gt(o.operator_add(pos, I(4)), L.length(input_)), fail("truncated")),
            e.let("__len", o.operator_or(byte_at(0), o.operator_shl(byte_at(1), I(8)))),
            e.let("__nlen", o.operator_or(byte_at(2), o.operator_shl(byte_at(3), I(8)))),
            e.if_only(e.not_(e.eq(o.operator_xor(e.v("__len"), e.v("__nlen")), I(0xFFFF))), fail("stored_length")),
            o.set(pos, o.operator_add(pos, I(4))),
            e.if_only(o.operator_gt(o.operator_add(pos, e.v("__len")), L.length(input_)), fail("truncated")),
            L.for_range("__copy", "__i", e.v("__len"), e.push(out, L.get(input_, o.operator_add(pos, e.v("__i"))))),
            o.set(pos, o.operator_add(pos, e.v("__len"))),
        ),
        True,
    )
    # put(symbol): a literal byte
    method("put", L.int_t(), None, e.push(out, e.call_m(e.v("arg"), "wrap", L.ubyte_t())), False)
    # copy((length, distance)): `length` bytes repeated from `distance` back in the output, one at a time (a
    # distance below the length repeats what the copy itself wrote)
    method(
        "copy",
        e.tup(L.int_t(), L.int_t()),
        None,
        e.seq(
            e.if_only(
                o.operator_gt(L.argn(1), L.length(out)),
                fail("distance", distance=L.argn(1), available=L.length(out)),
            ),
            L.for_range("__copy", "__i", L.argn(0), e.push(out, L.get(out, o.operator_sub(L.length(out), L.argn(1))))),
        ),
        True,
    )
    # err(kind): the error `kind` at the current offset (for the block decoders, which are functions)
    method("err", L.UT("ekind"), L.T("err"), e.seq(e.ret(L.mk("err", p("kind", e.v("arg")), p("offset", pos)))), False)
    method("output", e.tup(), L.ubytes_t(), e.seq(e.ret(out)), False)


def _functions(e, L, top):
    I = e.int_of  # noqa: E741
    o = e.mb
    int_t = L.int_t()
    ints_t = L.list_t(int_t)
    state_t = e.fld(e.v("state"), "type")
    err_t = L.T("err")
    table = lambda name, i: L.get(e.lower(e.v(name)), i)  # noqa: E731

    def fail(st, kind, **fields):
        """Throws the error `kind` at the state `st`'s offset."""
        return e.mb.throw_(e.call_m(st, "err", errors.kind(e, L, kind, **fields)))

    def zeros(name, n):
        """Statements (spliced: a binding is local to its sequence) binding `name` to a list of `n` zeros."""
        return [e.let(name, L.new_list(int_t)), L.for_range("__z" + name, "__i", n, e.push(e.v(name), I(0)))]

    k = e.v("__k")
    texts = {
        "truncated": [e.s("the input ends inside a block")],
        "block_type": [e.s("a block has the reserved type 3")],
        "stored_length": [e.s("a stored block's length and its complement disagree")],
        "code_counts": [e.s("a dynamic block declares more codes than the format has")],
        "code_lengths": [e.s("a dynamic block's code lengths are malformed (a bad repeat, or no end-of-block code)")],
        "oversubscribed": [e.s("a code set is over-subscribed")],
        "incomplete": [e.s("a code set is incomplete")],
        "bad_code": [e.s("bits matching no code, or a symbol the format does not define")],
        "distance": [
            e.s("a copy from "),
            e.to_str(e.fld(k, "distance")),
            e.s(" bytes back with "),
            e.to_str(e.fld(k, "available")),
            e.s(" bytes written"),
        ],
    }
    assert set(texts) == set(ERROR_KINDS)
    errors.functions(e, L, top, texts)
    # construct((st, lengths, start, n)): the canonical Huffman code of the `n` code lengths at `start` in `lengths`
    # (puff's construct): over-subscribed lengths are an error; `left` tells the caller whether it is complete
    a = L.argn
    length_at = lambda i: L.get(a(1), o.operator_add(a(2), i))  # noqa: E731
    L.func(
        top,
        "construct",
        e.tup(state_t, ints_t, int_t, int_t),
        L.T("huff"),
        body(
            e,
            *zeros("__count", I(MAXBITS + 1)),
            L.for_range(
                "__cnt",
                "__s",
                a(3),
                e.let("__l", length_at(e.v("__s"))),
                L.set_at(e.v("__count"), e.v("__l"), o.operator_add(L.get(e.v("__count"), e.v("__l")), I(1))),
            ),
            e.let("__symbol", L.new_list(int_t)),
            e.if_only(
                e.eq(L.get(e.v("__count"), I(0)), a(3)),
                ret_m(e, L.mk("huff", p("count", e.v("__count")), p("symbol", e.v("__symbol")), p("left", I(0)))),
            ),
            e.let("__left", I(1)),
            e.let("__len", I(1)),
            L.while_(
                "__sub",
                o.operator_le(e.v("__len"), I(MAXBITS)),
                o.set(
                    e.v("__left"),
                    o.operator_sub(o.operator_shl(e.v("__left"), I(1)), L.get(e.v("__count"), e.v("__len"))),
                ),
                e.if_only(o.operator_lt(e.v("__left"), I(0)), fail(a(0), "oversubscribed")),
                e.incr(e.v("__len")),
            ),
            *zeros("__offs", I(MAXBITS + 1)),
            L.for_range(
                "__off",
                "__i",
                I(MAXBITS - 1),
                e.let("__l", o.operator_add(e.v("__i"), I(1))),
                L.set_at(
                    e.v("__offs"),
                    o.operator_add(e.v("__l"), I(1)),
                    o.operator_add(L.get(e.v("__offs"), e.v("__l")), L.get(e.v("__count"), e.v("__l"))),
                ),
            ),
            L.for_range("__fill", "__i", a(3), e.push(e.v("__symbol"), I(0))),
            L.for_range(
                "__place",
                "__s",
                a(3),
                e.let("__l", length_at(e.v("__s"))),
                e.if_only(
                    e.not_(e.eq(e.v("__l"), I(0))),
                    e.seq(
                        L.set_at(e.v("__symbol"), L.get(e.v("__offs"), e.v("__l")), e.v("__s")),
                        L.set_at(e.v("__offs"), e.v("__l"), o.operator_add(L.get(e.v("__offs"), e.v("__l")), I(1))),
                    ),
                ),
            ),
            ret_m(e, L.mk("huff", p("count", e.v("__count")), p("symbol", e.v("__symbol")), p("left", e.v("__left")))),
        ),
        err_t,
    )
    # codes((st, lencode, distcode)): the compressed data of a block up to its end-of-block code
    st = a(0)
    bits = lambda n: e.call_m(st, "bits", n)  # noqa: E731
    L.func(
        top,
        "codes",
        e.tup(state_t, L.T("huff"), L.T("huff")),
        None,
        e.seq(
            e.let("__done", L.false()),
            L.while_(
                "__block",
                e.not_(e.v("__done")),
                e.let("__sym", e.call_m(st, "decode", a(1))),
                e.if_else(
                    o.operator_lt(e.v("__sym"), I(256)),
                    e.call_m(st, "put", e.v("__sym")),
                    e.if_else(
                        e.eq(e.v("__sym"), I(256)),
                        o.set(e.v("__done"), L.true()),
                        e.seq(
                            e.let("__ls", o.operator_sub(e.v("__sym"), I(257))),
                            e.if_only(o.operator_ge(e.v("__ls"), I(len(LENS))), fail(st, "bad_code")),
                            e.let(
                                "__len", o.operator_add(table("lens", e.v("__ls")), bits(table("lext", e.v("__ls"))))
                            ),
                            e.let("__ds", e.call_m(st, "decode", a(2))),
                            e.if_only(o.operator_ge(e.v("__ds"), I(MAXDCODES)), fail(st, "bad_code")),
                            e.let(
                                "__dist", o.operator_add(table("dists", e.v("__ds")), bits(table("dext", e.v("__ds"))))
                            ),
                            e.call_m(st, "copy", e.tup(e.v("__len"), e.v("__dist"))),
                        ),
                    ),
                ),
            ),
        ),
        err_t,
    )
    # fixed(st): a block of the fixed Huffman code (complete codes: construct cannot fail on them)
    st = e.v("arg")
    L.func(
        top,
        "fixed",
        state_t,
        None,
        e.seq(
            e.let("__lencode", L.call("construct", st, e.lower(e.v("fixed_lengths")), I(0), I(FIXLCODES))),
            e.let("__distcode", L.call("construct", st, e.lower(e.v("fixed_lengths")), I(FIXLCODES), I(MAXDCODES))),
            L.call("codes", st, e.v("__lencode"), e.v("__distcode")),
        ),
        err_t,
    )
    # dynamic(st): a block of its own codes: the counts, the code length code (which must be complete), the
    # literal/length and distance code lengths through it (16: repeat the last length 3 to 6 times, 17: 3 to 10
    # zeros, 18: 11 to 138 zeros), then the two codes, each complete or a single code of length one
    bits = lambda n: e.call_m(st, "bits", n)  # noqa: E731
    bitsn = lambda n: bits(I(n))  # noqa: E731
    lengths = e.v("__lengths")
    total = o.operator_add(e.v("__nlen"), e.v("__ndist"))

    def incomplete(code, n):
        counts = o.operator_add(L.get(e.fld(code, "count"), I(0)), L.get(e.fld(code, "count"), I(1)))
        return L.and_(o.operator_gt(e.fld(code, "left"), I(0)), e.not_(e.eq(n, counts)))

    def repeat(label, symbol, length):
        """`symbol` code lengths of `length` appended at `__index`, which must stay within the counts."""
        return e.seq(
            e.let("__rep", symbol),
            e.if_only(o.operator_gt(o.operator_add(e.v("__index"), e.v("__rep")), total), fail(st, "code_lengths")),
            L.for_range(
                label,
                "__i",
                e.v("__rep"),
                L.set_at(lengths, e.v("__index"), length),
                e.incr(e.v("__index")),
            ),
        )

    L.func(
        top,
        "dynamic",
        state_t,
        None,
        e.seq(
            e.let("__nlen", o.operator_add(bitsn(5), I(257))),
            e.let("__ndist", o.operator_add(bitsn(5), I(1))),
            e.let("__ncode", o.operator_add(bitsn(4), I(4))),
            e.if_only(
                L.or_(o.operator_gt(e.v("__nlen"), I(MAXLCODES)), o.operator_gt(e.v("__ndist"), I(MAXDCODES))),
                fail(st, "code_counts"),
            ),
            *zeros("__clens", I(len(ORDER))),
            L.for_range("__cl", "__i", e.v("__ncode"), L.set_at(e.v("__clens"), table("order", e.v("__i")), bitsn(3))),
            e.let("__clcode", L.call("construct", st, e.v("__clens"), I(0), I(len(ORDER)))),
            e.if_only(o.operator_gt(e.fld(e.v("__clcode"), "left"), I(0)), fail(st, "incomplete")),
            *zeros("__lengths", total),
            e.let("__index", I(0)),
            L.while_(
                "__read",
                o.operator_lt(e.v("__index"), total),
                e.let("__sym", e.call_m(st, "decode", e.v("__clcode"))),
                e.if_else(
                    o.operator_lt(e.v("__sym"), I(16)),
                    e.seq(L.set_at(lengths, e.v("__index"), e.v("__sym")), e.incr(e.v("__index"))),
                    e.if_else(
                        e.eq(e.v("__sym"), I(16)),
                        e.seq(
                            e.if_only(e.eq(e.v("__index"), I(0)), fail(st, "code_lengths")),
                            e.let("__last", L.get(lengths, o.operator_sub(e.v("__index"), I(1)))),
                            repeat("__run16", o.operator_add(I(3), bitsn(2)), e.v("__last")),
                        ),
                        e.if_else(
                            e.eq(e.v("__sym"), I(17)),
                            repeat("__run17", o.operator_add(I(3), bitsn(3)), I(0)),
                            repeat("__run18", o.operator_add(I(11), bitsn(7)), I(0)),
                        ),
                    ),
                ),
            ),
            e.if_only(e.eq(L.get(lengths, I(256)), I(0)), fail(st, "code_lengths")),
            e.let("__lencode", L.call("construct", st, lengths, I(0), e.v("__nlen"))),
            e.if_only(incomplete(e.v("__lencode"), e.v("__nlen")), fail(st, "incomplete")),
            e.let("__distcode", L.call("construct", st, lengths, e.v("__nlen"), e.v("__ndist"))),
            e.if_only(incomplete(e.v("__distcode"), e.v("__ndist")), fail(st, "incomplete")),
            L.call("codes", st, e.v("__lencode"), e.v("__distcode")),
        ),
        err_t,
    )
    # inflate(bytes): every block through the final one
    L.func(
        top,
        "inflate",
        L.ubytes_t(),
        L.ubytes_t(),
        e.seq(
            e.let(
                "__st",
                e.call(
                    e.lower(e.fld(e.v("state"), "new")),
                    e.rec(
                        p("input", e.v("arg")),
                        p("pos", I(0)),
                        p("bitbuf", I(0)),
                        p("bitcnt", I(0)),
                        p("out", L.new_list(L.ubyte_t())),
                    ),
                ),
            ),
            e.let("__last", L.false()),
            L.while_(
                "__blocks",
                e.not_(e.v("__last")),
                o.set(e.v("__last"), e.eq(e.call_m(e.v("__st"), "bits", I(1)), I(1))),
                e.let("__type", e.call_m(e.v("__st"), "bits", I(2))),
                e.if_else(
                    e.eq(e.v("__type"), I(0)),
                    e.call_m0(e.v("__st"), "stored"),
                    e.if_else(
                        e.eq(e.v("__type"), I(1)),
                        L.call("fixed", e.v("__st")),
                        e.if_else(
                            e.eq(e.v("__type"), I(2)), L.call("dynamic", e.v("__st")), fail(e.v("__st"), "block_type")
                        ),
                    ),
                ),
            ),
            e.ret(e.call_m0(e.v("__st"), "output")),
        ),
        err_t,
    )


def module(e):
    top = [e.let("d", e.define()), e.option_type_let()]
    L = Lib(e, QUAL, "inflate")
    _records(e, L, top)
    _tables(e, L, top)
    _state(e, L, top)
    for name in FUNCTIONS:
        L.declare(top, name)
    _functions(e, L, top)
    top.append(e.finish(e.v("d")))
    top.append(
        e.ret(
            e.rec(
                p("inflate", e.v("inflate")),
                p("error", errors.export(e, L)),
            )
        )
    )
    return top
