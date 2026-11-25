"""inflate-test.atz: raw deflate streams made by Python's zlib as the module is built (a stored stream, a fixed
Huffman stream, a dynamic Huffman stream over a few KB of text with repeats near and far, runs overlapping their own
copy, a stream of several blocks with a sync flush between them, the empty input) decoded by inflate.atz as the
module compiles and compared with the text they came from (length, bytes and crc32.atz's CRC-32 of the output), and
malformed streams (a reserved block type, a truncated stream, a stored block with a bad length complement, an
over-subscribed and an incomplete code set, a copy from before the output's start) each failing with the kind of
error the test expects, matched structurally. tests/compress/inflate-test.att compares the log."""

import random
import zlib

from . import crc32, inflate
from .test_util import Bits, hex_bytes, log, same_bytes

WORDS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india", "juliet", "kilo", "lima"]


def _text(seed, words, run):
    """Deterministic text: `words` words, a run of one byte `run` long (copies overlapping their own output), the
    first third repeated at the end (distances past 1024 use the long distance codes)."""
    r = random.Random(seed)
    parts = [r.choice(WORDS) for _ in range(words)]
    text = " ".join(parts).encode() + b"a" * run
    return text + text[: len(text) // 3]


def _raw(data, level=9, strategy=zlib.Z_DEFAULT_STRATEGY):
    c = zlib.compressobj(level, zlib.DEFLATED, -15, 8, strategy)
    return c.compress(data) + c.flush()


def _multi():
    """Two blocks with a sync flush between them (an empty stored block), the second copying from the first."""
    a, b = _text(3, 300, 0), _text(3, 300, 0)
    c = zlib.compressobj(6, zlib.DEFLATED, -15)
    return a + b, c.compress(a) + c.flush(zlib.Z_SYNC_FLUSH) + c.compress(b) + c.flush()


def _distance():
    """A fixed Huffman block: the literal `a`, then a length 3 copy from 2 bytes back with 1 byte written."""
    w = Bits()
    w.put(1, 1)
    w.put(1, 2)
    w.huff(0x30 + 0x61, 8)
    w.huff(1, 7)
    w.huff(1, 5)
    w.huff(0, 7)
    return w.bytes()


def _code_length_code(lengths):
    """A dynamic block header declaring 257 + 1 codes whose 19 code length code lengths are `lengths` (in the order
    they are sent)."""
    w = Bits()
    w.put(1, 1)
    w.put(2, 2)
    w.put(0, 5)
    w.put(0, 5)
    w.put(15, 4)
    for length in lengths:
        w.put(length, 3)
    return w.bytes()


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


def module(e):
    inf = lambda *fs: e.fld(e.v("inf"), *fs)  # noqa: E731
    checks = []
    for name, stream, expected in vectors():
        checks.append(
            e.seq(
                e.let("__out", e.call(inf("inflate"), hex_bytes(e, stream))),
                log(
                    e,
                    e.s(name + ": "),
                    e.to_str(e.fld(e.v("__out"), "len")),
                    e.s(" bytes "),
                    same_bytes(e, e.v("__out"), hex_bytes(e, expected)),
                    e.s(" crc "),
                    e.to_str(e.call(e.fld(e.v("crc"), "crc32"), e.v("__out"))),
                ),
            )
        )
    for name, stream, kind in malformed():
        checks.append(
            e.mb.try_catch_finally(
                e.seq(
                    e.let("__out", e.call(inf("inflate"), hex_bytes(e, stream))),
                    log(e, e.s(name + ": decoded "), e.to_str(e.fld(e.v("__out"), "len")), e.s(" bytes")),
                ),
                (
                    "__err",
                    inf("error", "type"),
                    log(
                        e,
                        e.s(name + ": "),
                        e.match_of(
                            e.fld(e.v("__err"), "kind"),
                            "__k",
                            e.dstr("fails with another kind"),
                            (kind, e.dstr("fails as expected")),
                        ),
                    ),
                ),
                None,
            )
        )
    # a well-formed stream's failure leaves the block, which panics with its text
    body = [
        e.let("inf", e.import_local("inf", inflate.FILE)),
        e.let("crc", e.import_local("crc", crc32.FILE)),
        e.mb.try_catch_finally(
            e.seq(*checks),
            (
                "__err",
                inf("error", "type"),
                e.mb.panic(e.cat(e.s("inflate error: "), e.call(inf("error", "text"), e.v("__err")))),
            ),
            None,
        ),
        e.ret(e.int_of(0)),
    ]
    return [e.let("k", e.lower(e.seq(*body)))]
