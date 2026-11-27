"""inflate_test.atz: raw deflate streams made by Python's zlib as the module is built (a stored stream, a fixed
Huffman stream, a dynamic Huffman stream over a few KB of text with repeats near and far, runs overlapping their own
copy, a stream of several blocks with a sync flush between them, the empty input) decoded by inflate.atz as the
module compiles and compared with the text they came from (length, bytes and crc32.atz's CRC-32 of the output), and
malformed streams (a reserved block type, a truncated stream, a stored block with a bad length complement, an
over-subscribed and an incomplete code set, a copy from before the output's start) each failing with the kind of
error the test expects, matched structurally. tests/compress/inflate_test.att compares the log."""

import random
import zlib

from . import crc32, inflate
from ..source_builder import entry
from .test_utilities import Bits, hex_text_bytes, log, same_bytes

WORDS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india", "juliet", "kilo", "lima"]


def _text(seed, words, run):
    """Deterministic text: `words` words, a run of one byte `run` long (copies overlapping their own output), the
    first third repeated at the end (distances past 1024 use the long distance codes)."""
    generator = random.Random(seed)
    parts = [generator.choice(WORDS) for _ in range(words)]
    text = " ".join(parts).encode() + b"a" * run
    return text + text[: len(text) // 3]


def _raw(data, level=9, strategy=zlib.Z_DEFAULT_STRATEGY):
    compressor = zlib.compressobj(level, zlib.DEFLATED, -15, 8, strategy)
    return compressor.compress(data) + compressor.flush()


def _multi():
    """Two blocks with a sync flush between them (an empty stored block), the second copying from the first."""
    first, second = _text(3, 300, 0), _text(3, 300, 0)
    compressor = zlib.compressobj(6, zlib.DEFLATED, -15)
    return (
        first + second,
        compressor.compress(first)
        + compressor.flush(zlib.Z_SYNC_FLUSH)
        + compressor.compress(second)
        + compressor.flush(),
    )


def _distance():
    """A fixed Huffman block: the literal `a`, then a length 3 copy from 2 bytes back with 1 byte written."""
    stream = Bits()
    stream.put(1, 1)
    stream.put(1, 2)
    stream.huffman(0x30 + 0x61, 8)
    stream.huffman(1, 7)
    stream.huffman(1, 5)
    stream.huffman(0, 7)
    return stream.bytes()


def _code_length_code(lengths):
    """A dynamic block header declaring 257 + 1 codes whose 19 code length code lengths are `lengths` (in the order
    they are sent)."""
    stream = Bits()
    stream.put(1, 1)
    stream.put(2, 2)
    stream.put(0, 5)
    stream.put(0, 5)
    stream.put(15, 4)
    for length in lengths:
        stream.put(length, 3)
    return stream.bytes()


def vectors():
    """(name, deflate stream, expected output) of the well-formed streams."""
    stored_text = _text(1, 400, 0)
    fixed_text = _text(2, 250, 40)
    dynamic_text = _text(4, 1200, 300)
    multi_text, multi_stream = _multi()
    return [
        ("empty", _raw(b""), b""),
        ("stored", _raw(stored_text, 0), stored_text),
        ("fixed", _raw(fixed_text, 9, zlib.Z_FIXED), fixed_text),
        ("dynamic", _raw(dynamic_text), dynamic_text),
        ("multi", multi_stream, multi_text),
    ]


def malformed():
    """(name, deflate stream, the error kind expected) of the malformed streams."""
    dynamic = _raw(_text(4, 1200, 300))
    return [
        ("block_type", bytes([0x07]), "block_type"),
        ("truncated", dynamic[: len(dynamic) // 2], "truncated"),
        ("stored_length", bytes([0x01, 0x05, 0x00, 0x00, 0x00]), "stored_length"),
        ("oversubscribed", _code_length_code([1] * 19), "oversubscribed"),
        ("incomplete", _code_length_code([0, 0, 0, 2] + [0] * 15), "incomplete"),
        ("distance", _distance(), "distance"),
    ]


def module(builder):
    inflate_field = lambda *fields: builder.field(builder.use("inflate_module"), *fields)  # noqa: E731
    string_type = builder.module_builder.types_string()
    ubyte = builder.module_builder.builtin("types", "ubyte")
    case = builder.use("__case")
    fields = ["name", "stream", "expected", "kind"]
    # the cases as data: a well-formed stream with its expected output (kind ""), a malformed one with the error kind
    rows = [(name, stream.hex(), expected.hex(), "") for name, stream, expected in vectors()]
    rows += [(name, stream.hex(), "", kind) for name, stream, kind in malformed()]
    case_list = builder.list_new(
        builder.record(*[entry(field, string_type) for field in fields]),
        *[builder.record(*[entry(field, builder.string(value)) for field, value in zip(fields, row)]) for row in rows],
    )
    stream = builder.call_method(builder.use("__decoded"), "get", builder.int_of(0))
    expected = builder.call_method(builder.use("__decoded"), "get", builder.int_of(1))
    inflated = builder.call(inflate_field("inflate"), stream)
    well_formed = builder.sequence(
        builder.let("__out", inflated),
        log(
            builder,
            builder.field(case, "name"),
            builder.string(": "),
            builder.to_string(builder.field(builder.use("__out"), "len")),
            builder.string(" bytes "),
            same_bytes(builder, builder.use("__out"), expected),
            builder.string(" crc "),
            builder.to_string(builder.call(builder.field(builder.use("crc"), "crc32"), builder.use("__out"))),
        ),
    )
    malformed_check = builder.module_builder.try_catch_finally(
        builder.sequence(
            builder.let("__out", builder.call(inflate_field("inflate"), stream)),
            log(
                builder,
                builder.field(case, "name"),
                builder.string(": decoded "),
                builder.to_string(builder.field(builder.use("__out"), "len")),
                builder.string(" bytes"),
            ),
        ),
        (
            "__error",
            inflate_field("error", "type"),
            log(
                builder,
                builder.field(case, "name"),
                builder.string(": "),
                builder.if_else(
                    builder.match_of(
                        builder.field(builder.use("__error"), "kind"),
                        "__payload",
                        builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()),
                        *[
                            (kind, builder.equal(builder.field(case, "kind"), builder.string(kind)))
                            for _, _, kind in malformed()
                        ],
                    ),
                    builder.string_constant("fails as expected"),
                    builder.string_constant("fails with another kind"),
                ),
            ),
        ),
        None,
    )
    checks = [
        builder.foreach(
            case_list,
            "__case",
            builder.sequence(
                # the case's stream and expected output as bytes
                builder.let("__decoded", builder.list_new(builder.list_type(ubyte))),
                builder.foreach(
                    builder.list_new(string_type, builder.field(case, "stream"), builder.field(case, "expected")),
                    "__hex",
                    builder.push(builder.use("__decoded"), hex_text_bytes(builder, builder.use("__hex"))),
                ),
                builder.if_else(
                    builder.equal(builder.field(case, "kind"), builder.string("")), well_formed, malformed_check
                ),
            ),
        )
    ]
    # a well-formed stream's failure leaves the block, which panics with its text
    body = [
        builder.let("inflate_module", builder.import_local("inflate_module", inflate.FILE)),
        builder.let("crc", builder.import_local("crc", crc32.FILE)),
        builder.module_builder.try_catch_finally(
            builder.sequence(*checks),
            (
                "__error",
                inflate_field("error", "type"),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("inflate error: "),
                        builder.call(inflate_field("error", "text"), builder.use("__error")),
                    )
                ),
            ),
            None,
        ),
        builder.return_(builder.int_of(0)),
    ]
    return [builder.let("constant", builder.lower(builder.sequence(*body)))]
