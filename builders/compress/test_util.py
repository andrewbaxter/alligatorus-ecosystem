"""Helpers of the compress project's tests: byte fixtures made by the builder (Python's zlib and zipfile, a hand-made
bit stream) embedded as hex string constants and decoded as the module compiles, and byte list comparison."""

from ..target_mb import push


class Bits:
    """A deflate bit stream written by hand: `put` packs a value least significant bit first (header fields and
    extra bits), `huff` a Huffman code most significant bit first, as RFC 1951 lays them out."""

    def __init__(self):
        self.bits = []

    def put(self, value, n):
        for i in range(n):
            self.bits.append((value >> i) & 1)

    def huff(self, code, n):
        for i in reversed(range(n)):
            self.bits.append((code >> i) & 1)

    def bytes(self):
        out = bytearray()
        for i in range(0, len(self.bits), 8):
            chunk = self.bits[i : i + 8]
            out.append(sum(b << j for j, b in enumerate(chunk)))
        return bytes(out)


def hex_bytes(e, data):
    """The bytes `data` (a Python bytes, embedded as its hex text) as a `list(ubyte)` built as the module
    compiles: each pair of hex digits (the UTF-8 bytes of the text) one byte."""
    ubyte = e.mb.builtin("types", "ubyte")
    int_t = e.mb.types_int()
    return e.mb.labeled(
        "__hd",
        e.seq(
            e.let("__out", e.list_new(ubyte)),
            e.let("__hi", e.int_of(-1)),
            e.foreach(
                e.call(e.eval_builtin("bytes_to_list"), e.call(e.mb.eval_str_utf8(), e.s(data.hex()))),
                "__c",
                e.seq(
                    e.let("__n", e.call_m(e.v("__c"), "wrap", int_t)),
                    e.let(
                        "__d",
                        e.if_else(
                            e.mb.operator_ge(e.v("__n"), e.int_of(97)),
                            e.mb.operator_sub(e.v("__n"), e.int_of(87)),
                            e.mb.operator_sub(e.v("__n"), e.int_of(48)),
                        ),
                    ),
                    e.if_else(
                        e.mb.operator_lt(e.v("__hi"), e.int_of(0)),
                        e.mb.set(e.v("__hi"), e.v("__d")),
                        e.seq(
                            push(
                                e,
                                e.v("__out"),
                                e.call_m(
                                    e.mb.operator_add(e.mb.operator_mul(e.v("__hi"), e.int_of(16)), e.v("__d")),
                                    "wrap",
                                    ubyte,
                                ),
                            ),
                            e.mb.set(e.v("__hi"), e.int_of(-1)),
                        ),
                    ),
                ),
            ),
            e.mb.return_to("__hd", e.v("__out")),
        ),
    )


def same_bytes(e, a, b):
    """Whether the `list(ubyte)` values `a` and `b` hold the same bytes, as the text `same` or `differs`."""
    bool_t = e.mb.types_bool()
    return e.mb.labeled(
        "__sb",
        e.seq(
            e.let("__a", a),
            e.let("__b", b),
            e.let("__ok", e.mb.as_(e.b(True), bool_t)),
            e.if_else(
                e.not_(e.eq(e.fld(e.v("__a"), "len"), e.fld(e.v("__b"), "len"))),
                e.mb.set(e.v("__ok"), e.mb.as_(e.b(False), bool_t)),
                e.seq(
                    e.let("__i", e.int_of(0)),
                    e.foreach(
                        e.v("__a"),
                        "__x",
                        e.seq(
                            e.if_only(
                                e.not_(e.eq(e.v("__x"), e.call_m(e.v("__b"), "get", e.v("__i")))),
                                e.mb.set(e.v("__ok"), e.mb.as_(e.b(False), bool_t)),
                            ),
                            e.incr(e.v("__i")),
                        ),
                    ),
                ),
            ),
            e.mb.return_to("__sb", e.if_else(e.v("__ok"), e.dstr("same"), e.dstr("differs"))),
        ),
    )


def log(e, *parts):
    """Logs the concatenation of `parts` (string expressions)."""
    return e.call(e.mb.log(), e.cat(*parts) if len(parts) > 1 else parts[0])
