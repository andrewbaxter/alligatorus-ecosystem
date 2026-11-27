"""Helpers of the compress project's tests: byte fixtures made by the builder (Python's zlib and zipfile, a hand-made
bit stream) embedded as hex string constants and decoded as the module compiles, and byte list comparison."""

from ..target_builder import push


class Bits:
    """A deflate bit stream written by hand: `put` packs a value least significant bit first (header fields and
    extra bits), `huffman` a Huffman code most significant bit first, as RFC 1951 lays them out."""

    def __init__(self):
        self.bits = []

    def put(self, value, count):
        for i in range(count):
            self.bits.append((value >> i) & 1)

    def huffman(self, code, count):
        for i in reversed(range(count)):
            self.bits.append((code >> i) & 1)

    def bytes(self):
        out = bytearray()
        for i in range(0, len(self.bits), 8):
            chunk = self.bits[i : i + 8]
            out.append(sum(bit << j for j, bit in enumerate(chunk)))
        return bytes(out)


def hex_bytes(builder, data):
    """The bytes `data` (a Python bytes, embedded as its hex text) as a `list(ubyte)` built as the module
    compiles (`hex_text_bytes`)."""
    return hex_text_bytes(builder, builder.string(data.hex()))


def hex_text_bytes(builder, text):
    """The bytes of the lowercase hex text `text` (a string expression) as a `list(ubyte)` built as the module
    compiles: each pair of hex digits (the UTF-8 bytes of the text) one byte."""
    ubyte = builder.module_builder.builtin("types", "ubyte")
    int_type = builder.module_builder.types_int()
    return builder.module_builder.labeled(
        "__hex_digits",
        builder.sequence(
            builder.let("__out", builder.list_new(ubyte)),
            builder.let("__high", builder.int_of(-1)),
            builder.foreach(
                builder.call(
                    builder.eval_builtin("bytes_to_list"),
                    builder.call(builder.module_builder.eval_str_utf8(), text),
                ),
                "__character",
                builder.sequence(
                    builder.let("__code", builder.call_method(builder.use("__character"), "wrap", int_type)),
                    builder.let(
                        "__digit",
                        builder.if_else(
                            builder.module_builder.operator_ge(builder.use("__code"), builder.int_of(97)),
                            builder.module_builder.operator_sub(builder.use("__code"), builder.int_of(87)),
                            builder.module_builder.operator_sub(builder.use("__code"), builder.int_of(48)),
                        ),
                    ),
                    builder.if_else(
                        builder.module_builder.operator_lt(builder.use("__high"), builder.int_of(0)),
                        builder.module_builder.set(builder.use("__high"), builder.use("__digit")),
                        builder.sequence(
                            push(
                                builder,
                                builder.use("__out"),
                                builder.call_method(
                                    builder.module_builder.operator_add(
                                        builder.module_builder.operator_mul(builder.use("__high"), builder.int_of(16)),
                                        builder.use("__digit"),
                                    ),
                                    "wrap",
                                    ubyte,
                                ),
                            ),
                            builder.module_builder.set(builder.use("__high"), builder.int_of(-1)),
                        ),
                    ),
                ),
            ),
            builder.module_builder.return_to("__hex_digits", builder.use("__out")),
        ),
    )


def same_bytes(builder, left, right):
    """Whether the `list(ubyte)` values `a` and `b` hold the same bytes, as the text `same` or `differs`."""
    boolean_type = builder.module_builder.types_bool()
    return builder.module_builder.labeled(
        "__same_bytes",
        builder.sequence(
            builder.let("__left", left),
            builder.let("__right", right),
            builder.let("__same", builder.module_builder.as_(builder.boolean(True), boolean_type)),
            builder.if_else(
                builder.not_(
                    builder.equal(
                        builder.field(builder.use("__left"), "len"), builder.field(builder.use("__right"), "len")
                    )
                ),
                builder.module_builder.set(
                    builder.use("__same"), builder.module_builder.as_(builder.boolean(False), boolean_type)
                ),
                builder.sequence(
                    builder.let("__i", builder.int_of(0)),
                    builder.foreach(
                        builder.use("__left"),
                        "__byte",
                        builder.sequence(
                            builder.if_only(
                                builder.not_(
                                    builder.equal(
                                        builder.use("__byte"),
                                        builder.call_method(builder.use("__right"), "get", builder.use("__i")),
                                    )
                                ),
                                builder.module_builder.set(
                                    builder.use("__same"),
                                    builder.module_builder.as_(builder.boolean(False), boolean_type),
                                ),
                            ),
                            builder.increment(builder.use("__i")),
                        ),
                    ),
                ),
            ),
            builder.module_builder.return_to(
                "__same_bytes",
                builder.if_else(
                    builder.use("__same"), builder.string_constant("same"), builder.string_constant("differs")
                ),
            ),
        ),
    )


def log(builder, *parts):
    """Logs the concatenation of `parts` (string expressions)."""
    return builder.call(builder.module_builder.log(), builder.concatenate(*parts) if len(parts) > 1 else parts[0])
