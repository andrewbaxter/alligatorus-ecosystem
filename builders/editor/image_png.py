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

from .component import imports, record, trap, import_names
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
    for byte in range(256):
        crc = byte
        for _ in range(8):
            crc = (0xEDB88320 ^ (crc >> 1)) if crc & 1 else (crc >> 1)
        out.append(crc)
    return out


def module(builder):
    kit = Kit(builder)
    statements = []
    kit.bind(statements)
    imports(
        builder, statements, ("types", editor_types.FILE), ("record", component.RECORD_FILE), ("libc", "libc-core.atz")
    )
    import_names(builder, statements, "types", editor_types.EXPORTS)
    record(builder, statements, "pw", WRITER_FIELDS)
    statements.append(
        builder.let(
            "crc_table",
            builder.call(
                builder.field(builder.use("llvm"), "data_dep"),
                builder.record(
                    entry("name", builder.string("png_crc_table")),
                    entry("elem", builder.use("t_i32")),
                    entry(
                        "values",
                        builder.tuple(
                            *[builder.number(crc - (1 << 32) if crc >= 1 << 31 else crc) for crc in _crc_table()]
                        ),
                    ),
                ),
            ),
        )
    )
    use = builder.use

    def assign(name, value):
        return builder.module_builder.set(use(name), value)

    def put(buffer, value):
        """One byte: the low 8 bits of the integer `val` (a python int: a constant byte)."""
        if isinstance(value, int):
            return kit.m(buffer, "push", builder.module_builder.as_(builder.number(value & 0xFF), kit.lo("t_u8")))
        return kit.m(buffer, "push", kit.m(kit.and_(value, builder.number(0xFF)), "wrap", kit.lo("t_u8")))

    def big_endian_32(buffer, value):
        """A big-endian 32-bit value, the low 32 bits of an integer (an expression read four times: a binding or a
        constant)."""
        return builder.sequence(*[put(buffer, kit.ushr(value, builder.number(shift))) for shift in [24, 16, 8, 0]])

    def text(buffer, letters):
        return builder.sequence(*[put(buffer, ord(letter)) for letter in letters])

    def byte_at(buffer, i):
        return builder.module_builder.as_(kit.m(buffer, "at", i), kit.lo("t_i32"))

    kit.dep(
        statements,
        "png_crc",
        ["s"],
        ["str_t"],
        "t_i32",
        builder.sequence(
            builder.let("table", builder.call(kit.lo("crc_table"), builder.tuple())),
            builder.let("c", kit.i32(-1)),
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                builder.field(use("s"), "len"),
                "bytes",
                builder.let(
                    "ix",
                    kit.and_(
                        builder.module_builder.operator_xor(use("c"), byte_at(use("s"), use("i"))), builder.number(0xFF)
                    ),
                ),
                assign(
                    "c",
                    builder.module_builder.operator_xor(
                        kit.at(use("table"), use("ix")), kit.ushr(use("c"), builder.number(8))
                    ),
                ),
            ),
            builder.return_(builder.module_builder.operator_xor(use("c"), builder.number(-1))),
        ),
    )

    def chunk(buffer, kind, *data):
        """A chunk: the length (patched in once the data is written: the format's 32-bit field, the low 32 bits of the
        `usize` byte count, which a chunk's data never exceeds), the type, the data, the CRC of type and data."""
        return builder.sequence(
            builder.let("len_at", kit.num(builder.field(buffer, "len"), "t_usize")),
            big_endian_32(buffer, kit.i32(0)),
            builder.let("type_at", kit.num(builder.field(buffer, "len"), "t_usize")),
            text(buffer, kind),
            *data,
            builder.let("dlen", kit.sub(kit.sub(builder.field(buffer, "len"), use("type_at")), builder.number(4))),
            *[
                kit.set(
                    kit.m(buffer, "at", kit.add(use("len_at"), builder.number(i))),
                    kit.m(
                        kit.and_(kit.ushr(use("dlen"), builder.number(shift)), builder.number(0xFF)),
                        "wrap",
                        kit.lo("t_u8"),
                    ),
                )
                for i, shift in enumerate([24, 16, 8, 0])
            ],
            # bound first: `be32` reads its value four times, and the buffer grows as it writes
            builder.let(
                "crc",
                kit.call(
                    "png_crc",
                    kit.m(kit.m(buffer, "slice"), "sub", builder.tuple(use("type_at"), builder.field(buffer, "len"))),
                ),
            ),
            big_endian_32(buffer, use("crc")),
        )

    def writer_field(name):
        return builder.field(use("pw"), name)

    kit.dep(
        statements,
        "png_begin",
        ["out", "w", "h", "dpi"],
        ["bytes_mut", "t_i32", "t_i32", "t_f64"],
        "pw_t",
        builder.sequence(
            # the dimensions are the format's (signed 32-bit) fields; a row is 3 w bytes, its byte count a `usize`
            # (`wrap`: lossless for the non-negative w checked here)
            kit.if_(kit.or_(kit.lt(use("w"), builder.number(0)), kit.lt(use("h"), builder.number(0))), trap(builder)),
            *[put(use("out"), byte) for byte in SIGNATURE],
            chunk(
                use("out"),
                "IHDR",
                big_endian_32(use("out"), use("w")),
                big_endian_32(use("out"), use("h")),
                put(use("out"), 8),
                put(use("out"), 2),
                put(use("out"), 0),
                put(use("out"), 0),
                put(use("out"), 0),
            ),
            builder.let(
                "ppm", kit.trunc(kit.floor(kit.add(kit.div(use("dpi"), builder.number(0.0254)), builder.number(0.5))))
            ),
            chunk(
                use("out"),
                "pHYs",
                big_endian_32(use("out"), use("ppm")),
                big_endian_32(use("out"), use("ppm")),
                put(use("out"), 1),
            ),
            builder.return_(
                kit.call(
                    "pw_make",
                    builder.record(
                        entry("h", use("h")),
                        entry("row_len", kit.mul(kit.wrap(use("w"), "t_usize"), builder.number(3))),
                        entry("rows", kit.i32(0)),
                        entry("block", kit.call("bytes_new", builder.tuple())),
                        entry("ad_a", kit.i32(1)),
                        entry("ad_b", kit.i32(0)),
                        entry("first", kit.b(True)),
                    ),
                )
            ),
        ),
    )
    # The block so far as an IDAT chunk (the zlib header before the first; the Adler-32 after the last).
    kit.dep(
        statements,
        "png_flush",
        ["pw", "o", "last"],
        ["pw_mut", "bytes_mut", "t_bool"],
        "t_void",
        builder.sequence(
            builder.let("blk", kit.mut(writer_field("block"), "bytes")),
            builder.let("n", kit.num(builder.field(use("blk"), "len"), "t_usize")),
            chunk(
                use("o"),
                "IDAT",
                kit.if_(
                    writer_field("first"),
                    put(use("o"), 0x78),
                    put(use("o"), 0x01),
                    kit.set(writer_field("first"), kit.b(False)),
                ),
                put(use("o"), kit.if_else(use("last"), kit.i32(1), kit.i32(0))),
                put(use("o"), use("n")),
                put(use("o"), kit.ushr(use("n"), builder.number(8))),
                put(use("o"), builder.module_builder.operator_xor(use("n"), builder.number(0xFFFF))),
                put(
                    use("o"),
                    kit.ushr(builder.module_builder.operator_xor(use("n"), builder.number(0xFFFF)), builder.number(8)),
                ),
                kit.for_(
                    "i",
                    kit.num(0, "t_usize"),
                    use("n"),
                    "copy",
                    kit.m(use("o"), "push", kit.m(use("blk"), "at", use("i"))),
                ),
                kit.if_(
                    use("last"),
                    big_endian_32(
                        use("o"), kit.or_(kit.shl(writer_field("ad_b"), builder.number(16)), writer_field("ad_a"))
                    ),
                ),
            ),
            kit.m(use("blk"), "clear", builder.tuple()),
        ),
    )

    def take(byte):
        """One byte of the filtered stream (an i32 expression) into the block and the Adler-32; a full block goes
        out."""
        return builder.sequence(
            builder.let("b", byte),
            kit.m(writer_field("block"), "push", kit.m(use("b"), "wrap", kit.lo("t_u8"))),
            kit.set(writer_field("ad_a"), kit.rem(kit.add(writer_field("ad_a"), use("b")), builder.number(65521))),
            kit.set(
                writer_field("ad_b"),
                kit.rem(kit.add(writer_field("ad_b"), writer_field("ad_a")), builder.number(65521)),
            ),
            kit.if_(
                kit.eq(builder.field(writer_field("block"), "len"), builder.number(STORED_MAX)),
                kit.call("png_flush", use("pw"), use("out"), kit.b(False)),
            ),
        )

    kit.dep(
        statements,
        "png_row",
        ["pw", "out", "row"],
        ["pw_mut", "bytes_mut", "str_t"],
        "t_void",
        builder.sequence(
            kit.if_(kit.ne(builder.field(use("row"), "len"), writer_field("row_len")), trap(builder)),
            kit.if_(kit.ge(writer_field("rows"), writer_field("h")), trap(builder)),
            take(kit.i32(0)),
            kit.for_(
                "i", kit.num(0, "t_usize"), builder.field(use("row"), "len"), "row", take(byte_at(use("row"), use("i")))
            ),
            kit.set(writer_field("rows"), kit.add(writer_field("rows"), builder.number(1))),
        ),
    )
    kit.dep(
        statements,
        "png_end",
        ["pw", "out"],
        ["pw_t", "bytes_mut"],
        "t_void",
        builder.sequence(
            kit.if_(kit.ne(writer_field("rows"), writer_field("h")), trap(builder)),
            kit.call("png_flush", use("pw"), use("out"), kit.b(True)),
            chunk(use("out"), "IEND"),
        ),
    )
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
