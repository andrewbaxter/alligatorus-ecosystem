"""image_png.atz: PNG files of RGB8 images (llvm target; dependencies, typed with the ecosystem's libraries), written
row by row.

`png_begin(out, width, height, dpi)` starts a PNG of `width` x `height` (i32, the format's fields; negative traps) RGB8
pixels appended to the `bytes` `out` (editor_types.atz): the signature, `IHDR` (8-bit truecolor) and `pHYs` (the
resolution: `dpi` as pixels per meter), and yields the writer (owned: `writer_type`; it holds no reference to `out`:
every call takes the buffer again). `png_row(writer, out, row)` adds the next row (a `str` of 3 `width` bytes, top row
first): the rows go through a zlib stream of stored deflate blocks (each row after its filter byte 0, uncompressed),
each block of up to 65535 bytes written as its own `IDAT` chunk once full, so the writer holds one block, never the
image. `png_end(writer, out)` (taking the writer) writes the last block, the Adler-32 and `IEND`; a row of the wrong
length, one too many or too few trap.
"""

from .component import imports, record, trap, import_names
from ..source_builder import entry
from . import component, editor_types
from ..llvm.kit import Kit, library

FILE = "image_png.atz"
STORED_MAX = 65535
SIGNATURE = [137, 80, 78, 71, 13, 10, 26, 10]

TYPE_EXPORTS = []
EXPORTS = ["png_begin", "png_row", "png_end"]
# The writer: a row's byte count, the image's height, the rows written, the block being filled, the Adler-32 state,
# whether the zlib header is still to come.
WRITER_FIELDS = [
    ("height", "type_i32"),
    ("row_length", "type_usize"),
    ("rows", "type_i32"),
    ("block", "bytes_type"),
    ("adler_a", "type_i32"),
    ("adler_b", "type_i32"),
    ("first", "type_bool"),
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
        builder, statements, ("types", editor_types.FILE), ("record", component.RECORD_FILE), ("libc", "libc_core.atz")
    )
    import_names(builder, statements, "types", editor_types.EXPORTS)
    record(builder, statements, "writer", WRITER_FIELDS)
    statements.append(
        builder.let(
            "crc_table",
            builder.call(
                builder.field(builder.use("llvm"), "data_dependency"),
                builder.record(
                    entry("name", builder.string("png_crc_table")),
                    entry("element", builder.use("type_i32")),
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
        """One byte: the low 8 bits of the integer `value` (a python int: a constant byte)."""
        if isinstance(value, int):
            return kit.call_method(
                buffer, "push", builder.module_builder.as_(builder.number(value & 0xFF), kit.lower_use("type_u8"))
            )
        return kit.call_method(
            buffer, "push", kit.call_method(kit.and_(value, builder.number(0xFF)), "wrap", kit.lower_use("type_u8"))
        )

    def big_endian_32(buffer, value):
        """A big-endian 32-bit value, the low 32 bits of an i32 (`png_u32`)."""
        return kit.call("png_u32", buffer, value)

    def text(buffer, letters):
        return builder.sequence(*[put(buffer, ord(letter)) for letter in letters])

    def byte_at(buffer, i):
        return builder.module_builder.as_(kit.call_method(buffer, "at", i), kit.lower_use("type_i32"))

    kit.dependency(
        statements,
        "png_crc",
        ["checked_bytes"],
        ["string_type"],
        "type_i32",
        builder.sequence(
            builder.let("table", builder.call(kit.lower_use("crc_table"), builder.tuple())),
            builder.let("crc_state", kit.i32(-1)),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                builder.field(use("checked_bytes"), "len"),
                "bytes",
                builder.let(
                    "table_index",
                    kit.and_(
                        builder.module_builder.operator_xor(use("crc_state"), byte_at(use("checked_bytes"), use("i"))),
                        builder.number(0xFF),
                    ),
                ),
                assign(
                    "crc_state",
                    builder.module_builder.operator_xor(
                        kit.at(use("table"), use("table_index")),
                        kit.shift_right_unsigned(use("crc_state"), builder.number(8)),
                    ),
                ),
            ),
            builder.return_(builder.module_builder.operator_xor(use("crc_state"), builder.number(-1))),
        ),
    )

    # `png_u32(out, value)`: the big-endian 32-bit `value`.
    kit.dependency(
        statements,
        "png_u32",
        ["out", "value"],
        ["bytes_mut", "type_i32"],
        "type_void",
        builder.sequence(
            *[
                put(use("out"), kit.shift_right_unsigned(use("value"), builder.number(shift)))
                for shift in [24, 16, 8, 0]
            ]
        ),
    )
    # `png_chunk_end(out, length_at, type_at)`: a chunk's end once its data is written: the length (the format's
    # 32-bit field at `length_at`, the low 32 bits of the `usize` byte count, which a chunk's data never exceeds)
    # patched in, the CRC of the type (at `type_at`) and the data.
    kit.dependency(
        statements,
        "png_chunk_end",
        ["out", "length_at", "type_at"],
        ["bytes_mut", "type_usize", "type_usize"],
        "type_void",
        builder.sequence(
            builder.let(
                "data_length",
                kit.subtract(kit.subtract(builder.field(use("out"), "len"), use("type_at")), builder.number(4)),
            ),
            *[
                kit.set(
                    kit.call_method(use("out"), "at", kit.add(use("length_at"), builder.number(i))),
                    kit.call_method(
                        kit.and_(
                            kit.shift_right_unsigned(use("data_length"), builder.number(shift)), builder.number(0xFF)
                        ),
                        "wrap",
                        kit.lower_use("type_u8"),
                    ),
                )
                for i, shift in enumerate([24, 16, 8, 0])
            ],
            # bound first: the buffer grows as `png_u32` writes
            builder.let(
                "crc",
                kit.call(
                    "png_crc",
                    kit.call_method(
                        kit.call_method(use("out"), "slice"),
                        "sub",
                        builder.tuple(use("type_at"), builder.field(use("out"), "len")),
                    ),
                ),
            ),
            kit.call("png_u32", use("out"), use("crc")),
        ),
    )

    def chunk(buffer, kind, *data):
        """A chunk: the length (zero until `png_chunk_end` patches it), the type, the data, the CRC."""
        return builder.sequence(
            builder.let("length_at", kit.number(builder.field(buffer, "len"), "type_usize")),
            big_endian_32(buffer, kit.i32(0)),
            builder.let("type_at", kit.number(builder.field(buffer, "len"), "type_usize")),
            text(buffer, kind),
            *data,
            kit.call("png_chunk_end", buffer, use("length_at"), use("type_at")),
        )

    def writer_field(name):
        return builder.field(use("writer"), name)

    kit.dependency(
        statements,
        "png_begin",
        ["out", "width", "height", "dpi"],
        ["bytes_mut", "type_i32", "type_i32", "type_f64"],
        "writer_type",
        builder.sequence(
            # the dimensions are the format's (signed 32-bit) fields; a row is 3 width bytes, its byte count a `usize`
            # (`wrap`: lossless for the non-negative width checked here)
            kit.if_(
                kit.or_(kit.less(use("width"), builder.number(0)), kit.less(use("height"), builder.number(0))),
                trap(builder),
            ),
            *[put(use("out"), byte) for byte in SIGNATURE],
            chunk(
                use("out"),
                "IHDR",
                big_endian_32(use("out"), use("width")),
                big_endian_32(use("out"), use("height")),
                put(use("out"), 8),
                put(use("out"), 2),
                put(use("out"), 0),
                put(use("out"), 0),
                put(use("out"), 0),
            ),
            builder.let(
                "pixels_per_meter",
                kit.truncate(kit.floor(kit.add(kit.divide(use("dpi"), builder.number(0.0254)), builder.number(0.5)))),
            ),
            chunk(
                use("out"),
                "pHYs",
                big_endian_32(use("out"), use("pixels_per_meter")),
                big_endian_32(use("out"), use("pixels_per_meter")),
                put(use("out"), 1),
            ),
            builder.return_(
                kit.call(
                    "writer_make",
                    builder.record(
                        entry("height", use("height")),
                        entry("row_length", kit.multiply(kit.wrap(use("width"), "type_usize"), builder.number(3))),
                        entry("rows", kit.i32(0)),
                        entry("block", kit.call("bytes_new", builder.tuple())),
                        entry("adler_a", kit.i32(1)),
                        entry("adler_b", kit.i32(0)),
                        entry("first", kit.boolean(True)),
                    ),
                )
            ),
        ),
    )
    # The block so far as an IDAT chunk (the zlib header before the first; the Adler-32 after the last).
    kit.dependency(
        statements,
        "png_flush",
        ["writer", "output", "last"],
        ["writer_mut", "bytes_mut", "type_bool"],
        "type_void",
        builder.sequence(
            builder.let("block_buffer", kit.mut(writer_field("block"), "bytes")),
            builder.let("block_length", kit.number(builder.field(use("block_buffer"), "len"), "type_usize")),
            chunk(
                use("output"),
                "IDAT",
                kit.if_(
                    writer_field("first"),
                    put(use("output"), 0x78),
                    put(use("output"), 0x01),
                    kit.set(writer_field("first"), kit.boolean(False)),
                ),
                put(use("output"), kit.if_else(use("last"), kit.i32(1), kit.i32(0))),
                put(use("output"), use("block_length")),
                put(use("output"), kit.shift_right_unsigned(use("block_length"), builder.number(8))),
                put(use("output"), builder.module_builder.operator_xor(use("block_length"), builder.number(0xFFFF))),
                put(
                    use("output"),
                    kit.shift_right_unsigned(
                        builder.module_builder.operator_xor(use("block_length"), builder.number(0xFFFF)),
                        builder.number(8),
                    ),
                ),
                kit.for_(
                    "i",
                    kit.number(0, "type_usize"),
                    use("block_length"),
                    "copy",
                    kit.call_method(use("output"), "push", kit.call_method(use("block_buffer"), "at", use("i"))),
                ),
                kit.if_(
                    use("last"),
                    big_endian_32(
                        use("output"),
                        kit.or_(kit.shift_left(writer_field("adler_b"), builder.number(16)), writer_field("adler_a")),
                    ),
                ),
            ),
            kit.call_method(use("block_buffer"), "clear", builder.tuple()),
        ),
    )

    def take(byte):
        """One byte of the filtered stream (an i32 expression) into the block and the Adler-32; a full block goes
        out."""
        return builder.sequence(
            builder.let("byte", byte),
            kit.call_method(
                writer_field("block"), "push", kit.call_method(use("byte"), "wrap", kit.lower_use("type_u8"))
            ),
            kit.set(
                writer_field("adler_a"),
                kit.remainder(kit.add(writer_field("adler_a"), use("byte")), builder.number(65521)),
            ),
            kit.set(
                writer_field("adler_b"),
                kit.remainder(kit.add(writer_field("adler_b"), writer_field("adler_a")), builder.number(65521)),
            ),
            kit.if_(
                kit.equal(builder.field(writer_field("block"), "len"), builder.number(STORED_MAX)),
                kit.call("png_flush", use("writer"), use("out"), kit.boolean(False)),
            ),
        )

    kit.dependency(
        statements,
        "png_row",
        ["writer", "out", "row"],
        ["writer_mut", "bytes_mut", "string_type"],
        "type_void",
        builder.sequence(
            kit.if_(kit.not_equal(builder.field(use("row"), "len"), writer_field("row_length")), trap(builder)),
            kit.if_(kit.greater_equal(writer_field("rows"), writer_field("height")), trap(builder)),
            take(kit.i32(0)),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                builder.field(use("row"), "len"),
                "row",
                take(byte_at(use("row"), use("i"))),
            ),
            kit.set(writer_field("rows"), kit.add(writer_field("rows"), builder.number(1))),
        ),
    )
    kit.dependency(
        statements,
        "png_end",
        ["writer", "out"],
        ["writer_type", "bytes_mut"],
        "type_void",
        builder.sequence(
            kit.if_(kit.not_equal(writer_field("rows"), writer_field("height")), trap(builder)),
            kit.call("png_flush", use("writer"), use("out"), kit.boolean(True)),
            chunk(use("out"), "IEND"),
        ),
    )
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
