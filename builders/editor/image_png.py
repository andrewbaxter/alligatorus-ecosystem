"""image-png.atz: PNG files of RGB8 images (llvm target; dependencies, typed with the ecosystem's libraries), written
row by row.

`png_begin(out, w, h, dpi)` starts a PNG of `w` x `h` (i32, the format's fields; negative traps) RGB8 pixels appended to
the `bytes` `out` (editor-types.atz): the signature, `IHDR` (8-bit truecolor) and `pHYs` (the resolution: `dpi` as
pixels per meter), and yields the writer (owned: `pw_t`; it holds no reference to `out`: every call takes the buffer
again). `png_row(pw, out, row)` adds the next row (a `str` of 3 `w` bytes, top row first): the rows go through a zlib
stream of stored deflate blocks (each row after its filter byte 0, uncompressed), each block of up to 65535 bytes
written as its own `IDAT` chunk once full, so the writer holds one block, never the image. `png_end(pw, out)` (taking
the writer) writes the last block, the Adler-32 and `IEND`; a row of the wrong length, one too many or too few trap.
"""

from .component import imports, record, trap, use
from ..eco_mb import entry
from . import component, editor_types
from ..llvm.kit import Kit, library

FILE = "image-png.atz"
STORED_MAX = 65535
SIGNATURE = [137, 80, 78, 71, 13, 10, 26, 10]

TYPE_EXPORTS = []
EXPORTS = ["png_begin", "png_row", "png_end"]
# The writer: a row's byte count, the image's height, the rows written, the block being filled, the Adler-32 state,
# whether the zlib header is still to come.
WRITER_FIELDS = [
    ("h", "t_i32"),
    ("row_len", "t_usize"),
    ("rows", "t_i32"),
    ("block", "bytes_t"),
    ("ad_a", "t_i32"),
    ("ad_b", "t_i32"),
    ("first", "t_bool"),
]


def _crc_table():
    out = []
    for n in range(256):
        c = n
        for _ in range(8):
            c = (0xEDB88320 ^ (c >> 1)) if c & 1 else (c >> 1)
        out.append(c)
    return out


def module(builder):
    k = Kit(builder)
    x = []
    k.bind(x)
    imports(builder, x, ("types", editor_types.FILE), ("record", component.RECORD_FILE), ("libc", "libc-core.atz"))
    use(builder, x, "types", editor_types.EXPORTS)
    record(builder, x, "pw", WRITER_FIELDS)
    x.append(
        builder.let(
            "crc_table",
            builder.call(
                builder.field(builder.use("llvm"), "data_dep"),
                builder.record(
                    entry("name", builder.string("png_crc_table")),
                    entry("elem", builder.use("t_i32")),
                    entry(
                        "values",
                        builder.tuple(*[builder.number(c - (1 << 32) if c >= 1 << 31 else c) for c in _crc_table()]),
                    ),
                ),
            ),
        )
    )
    v = builder.use

    def setv(name, val):
        return builder.module_builder.set(v(name), val)

    def put(a, val):
        """One byte: the low 8 bits of the integer `val` (a python int: a constant byte)."""
        if isinstance(val, int):
            return k.m(a, "push", builder.module_builder.as_(builder.number(val & 0xFF), k.lo("t_u8")))
        return k.m(a, "push", k.m(k.and_(val, builder.number(0xFF)), "wrap", k.lo("t_u8")))

    def be32(a, val):
        """A big-endian 32-bit value, the low 32 bits of an integer (an expression read four times: a binding or a
        constant)."""
        return builder.sequence(*[put(a, k.ushr(val, builder.number(sh))) for sh in [24, 16, 8, 0]])

    def text(a, s):
        return builder.sequence(*[put(a, ord(ch)) for ch in s])

    def byte_at(a, i):
        return builder.module_builder.as_(k.m(a, "at", i), k.lo("t_i32"))

    k.dep(
        x,
        "png_crc",
        ["s"],
        ["str_t"],
        "t_i32",
        builder.sequence(
            builder.let("table", builder.call(k.lo("crc_table"), builder.tuple())),
            builder.let("c", k.i32(-1)),
            k.for_(
                "i",
                k.num(0, "t_usize"),
                builder.field(v("s"), "len"),
                "bytes",
                builder.let(
                    "ix",
                    k.and_(builder.module_builder.operator_xor(v("c"), byte_at(v("s"), v("i"))), builder.number(0xFF)),
                ),
                setv(
                    "c",
                    builder.module_builder.operator_xor(k.at(v("table"), v("ix")), k.ushr(v("c"), builder.number(8))),
                ),
            ),
            builder.return_(builder.module_builder.operator_xor(v("c"), builder.number(-1))),
        ),
    )

    def chunk(a, kind, *data):
        """A chunk: the length (patched in once the data is written: the format's 32-bit field, the low 32 bits of the
        `usize` byte count, which a chunk's data never exceeds), the type, the data, the CRC of type and data."""
        return builder.sequence(
            builder.let("len_at", k.num(builder.field(a, "len"), "t_usize")),
            be32(a, k.i32(0)),
            builder.let("type_at", k.num(builder.field(a, "len"), "t_usize")),
            text(a, kind),
            *data,
            builder.let("dlen", k.sub(k.sub(builder.field(a, "len"), v("type_at")), builder.number(4))),
            *[
                k.set(
                    k.m(a, "at", k.add(v("len_at"), builder.number(i))),
                    k.m(
                        k.and_(k.ushr(v("dlen"), builder.number(sh)), builder.number(0xFF)),
                        "wrap",
                        k.lo("t_u8"),
                    ),
                )
                for i, sh in enumerate([24, 16, 8, 0])
            ],
            # bound first: `be32` reads its value four times, and the buffer grows as it writes
            builder.let(
                "crc",
                k.call(
                    "png_crc",
                    k.m(k.m(a, "slice"), "sub", builder.tuple(v("type_at"), builder.field(a, "len"))),
                ),
            ),
            be32(a, v("crc")),
        )

    def pw(name):
        return builder.field(v("pw"), name)

    k.dep(
        x,
        "png_begin",
        ["out", "w", "h", "dpi"],
        ["bytes_mut", "t_i32", "t_i32", "t_f64"],
        "pw_t",
        builder.sequence(
            # the dimensions are the format's (signed 32-bit) fields; a row is 3 w bytes, its byte count a `usize`
            # (`wrap`: lossless for the non-negative w checked here)
            k.if_(k.or_(k.lt(v("w"), builder.number(0)), k.lt(v("h"), builder.number(0))), trap(builder)),
            *[put(v("out"), b_) for b_ in SIGNATURE],
            chunk(
                v("out"),
                "IHDR",
                be32(v("out"), v("w")),
                be32(v("out"), v("h")),
                put(v("out"), 8),
                put(v("out"), 2),
                put(v("out"), 0),
                put(v("out"), 0),
                put(v("out"), 0),
            ),
            builder.let("ppm", k.trunc(k.floor(k.add(k.div(v("dpi"), builder.number(0.0254)), builder.number(0.5))))),
            chunk(
                v("out"),
                "pHYs",
                be32(v("out"), v("ppm")),
                be32(v("out"), v("ppm")),
                put(v("out"), 1),
            ),
            builder.return_(
                k.call(
                    "pw_make",
                    builder.record(
                        entry("h", v("h")),
                        entry("row_len", k.mul(k.wrap(v("w"), "t_usize"), builder.number(3))),
                        entry("rows", k.i32(0)),
                        entry("block", k.call("bytes_new", builder.tuple())),
                        entry("ad_a", k.i32(1)),
                        entry("ad_b", k.i32(0)),
                        entry("first", k.b(True)),
                    ),
                )
            ),
        ),
    )
    # The block so far as an IDAT chunk (the zlib header before the first; the Adler-32 after the last).
    k.dep(
        x,
        "png_flush",
        ["pw", "o", "last"],
        ["pw_mut", "bytes_mut", "t_bool"],
        "t_void",
        builder.sequence(
            builder.let("blk", k.mut(pw("block"), "bytes")),
            builder.let("n", k.num(builder.field(v("blk"), "len"), "t_usize")),
            chunk(
                v("o"),
                "IDAT",
                k.if_(
                    pw("first"),
                    put(v("o"), 0x78),
                    put(v("o"), 0x01),
                    k.set(pw("first"), k.b(False)),
                ),
                put(v("o"), k.if_else(v("last"), k.i32(1), k.i32(0))),
                put(v("o"), v("n")),
                put(v("o"), k.ushr(v("n"), builder.number(8))),
                put(v("o"), builder.module_builder.operator_xor(v("n"), builder.number(0xFFFF))),
                put(
                    v("o"),
                    k.ushr(builder.module_builder.operator_xor(v("n"), builder.number(0xFFFF)), builder.number(8)),
                ),
                k.for_(
                    "i",
                    k.num(0, "t_usize"),
                    v("n"),
                    "copy",
                    k.m(v("o"), "push", k.m(v("blk"), "at", v("i"))),
                ),
                k.if_(
                    v("last"),
                    be32(v("o"), k.or_(k.shl(pw("ad_b"), builder.number(16)), pw("ad_a"))),
                ),
            ),
            k.m(v("blk"), "clear", builder.tuple()),
        ),
    )

    def take(b):
        """One byte of the filtered stream (an i32 expression) into the block and the Adler-32; a full block goes
        out."""
        return builder.sequence(
            builder.let("b", b),
            k.m(pw("block"), "push", k.m(v("b"), "wrap", k.lo("t_u8"))),
            k.set(pw("ad_a"), k.rem(k.add(pw("ad_a"), v("b")), builder.number(65521))),
            k.set(pw("ad_b"), k.rem(k.add(pw("ad_b"), pw("ad_a")), builder.number(65521))),
            k.if_(
                k.eq(builder.field(pw("block"), "len"), builder.number(STORED_MAX)),
                k.call("png_flush", v("pw"), v("out"), k.b(False)),
            ),
        )

    k.dep(
        x,
        "png_row",
        ["pw", "out", "row"],
        ["pw_mut", "bytes_mut", "str_t"],
        "t_void",
        builder.sequence(
            k.if_(k.ne(builder.field(v("row"), "len"), pw("row_len")), trap(builder)),
            k.if_(k.ge(pw("rows"), pw("h")), trap(builder)),
            take(k.i32(0)),
            k.for_("i", k.num(0, "t_usize"), builder.field(v("row"), "len"), "row", take(byte_at(v("row"), v("i")))),
            k.set(pw("rows"), k.add(pw("rows"), builder.number(1))),
        ),
    )
    k.dep(
        x,
        "png_end",
        ["pw", "out"],
        ["pw_t", "bytes_mut"],
        "t_void",
        builder.sequence(
            k.if_(k.ne(pw("rows"), pw("h")), trap(builder)),
            k.call("png_flush", v("pw"), v("out"), k.b(True)),
            chunk(v("out"), "IEND"),
        ),
    )
    return library(builder, x, TYPE_EXPORTS, EXPORTS)
