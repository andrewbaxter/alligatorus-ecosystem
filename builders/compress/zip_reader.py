"""zip_reader.atz: zip archives (jars) read on the dynamic target from their central directory.

`entries(bytes)` -> map(str, entry) (`list(ubyte)` in; the map in central directory order) finds the end of central
directory record from the end of the archive (scanning back over a comment of any length the record admits), reads
the central directory and yields each entry by its name: `entry {name, method, flags, crc: uint, compressed_size,
uncompressed_size, local_offset, extra_length, comment_length}` (the sizes and the offset of its local header as the
directory states them). `entry_raw((bytes, entry))` -> bytes is an entry's data as stored in the archive (its local
header's own name and extra lengths locate the data; a writer re-emits it with the entry's `method`, `crc`,
`compressed_size` and `uncompressed_size` without inflating). `entry_bytes((bytes, entry))` -> bytes is its data
decoded: method 0 as it is, method 8 through inflate.atz, checked against `uncompressed_size` and the CRC-32
(crc32.atz).

All throw `error.type` (`{kind, offset}`, `error.text`, `error.kind_name`, `error.kind_type` as inflate.atz has
them): `truncated` (the archive ends before a structure or an offset points past it), `no_end_record`, `zip64`
(a ZIP64 marker, locator or sentinel size: not supported), `split` (a multi-disk archive), `signature` (a header
without its signature), `encrypted` (general purpose flag bit 0), `method {method}` (not 0 or 8), `size` (the
decoded data is not `uncompressed_size` long, or a size beyond 2^31 - 1), `crc {expected, found}`, `name` (an entry name
that is not UTF-8, or one the directory holds twice) and `inflate {error}` (inflate.atz's error for a deflated entry).
No data descriptors are read: the central directory holds every size and CRC."""

from . import crc32, errors, inflate
from ..source_builder import entry
from ..model.inarybay_shorthands import Library
from ..target_builder import body, integer_constant, return_method

FILE = "zip_reader.atz"
QUALIFIER = "zip_reader"

END_RECORD_SIGNATURE = 0x06054B50
ZIP64_LOCATOR_SIGNATURE = 0x07064B50
CENTRAL_SIGNATURE = 0x02014B50
LOCAL_SIGNATURE = 0x04034B50
END_RECORD = 22
CENTRAL_HEADER = 46
LOCAL_HEADER = 30
MAXIMUM_COMMENT = 0xFFFF
METHOD_STORED = 0
METHOD_DEFLATE = 8
FUNCTIONS = ["kind_name", "error_text", "u16", "u32", "size", "name_at", "entries", "entry_raw", "entry_bytes"]
ENTRY_FIELDS = [
    "method",
    "flags",
    "compressed_size",
    "uncompressed_size",
    "local_offset",
    "extra_length",
    "comment_length",
]


def module(builder):
    top = [
        builder.let("inflate_module", builder.import_local("inflate_module", inflate.FILE)),
        builder.let("crc", builder.import_local("crc", crc32.FILE)),
        builder.let("definer", builder.define()),
        builder.option_type_let(),
    ]
    library = Library(builder, QUALIFIER, "zip_reader")
    uint_type = lambda: builder.module_builder.builtin("types", "uint")  # noqa: E731
    kinds = {
        "truncated": [],
        "no_end_record": [],
        "zip64": [],
        "split": [],
        "signature": [],
        "encrypted": [],
        "method": [("method", library.int_type())],
        "size": [],
        "crc": [("expected", uint_type()), ("found", uint_type())],
        "name": [],
        "inflate": [("error", builder.field(builder.use("inflate_module"), "error", "type"))],
    }
    errors.declare(builder, library, top, kinds)
    library.record(top, "entry")
    library.implement(
        top,
        "entry",
        entry("name", library.string_type()),
        entry("crc", uint_type()),
        *[entry(name, library.int_type()) for name in ENTRY_FIELDS],
    )
    for name in FUNCTIONS:
        library.declare(top, name)
    _functions(builder, library, top, uint_type)
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(
                entry("entry_type", library.record_type("entry")),
                entry("entries", builder.use("entries")),
                entry("entry_raw", builder.use("entry_raw")),
                entry("entry_bytes", builder.use("entry_bytes")),
                entry("error", errors.export(builder, library)),
            )
        )
    )
    return top


def _functions(builder, library, top, uint_type):
    integer = builder.int_of  # noqa: E741
    module_builder = builder.module_builder
    int_type, long_type = library.int_type(), library.long_type()
    bytes_type = library.ubytes_type()
    argument_element = library.argument_element

    def long_constant(value):
        return integer_constant(builder, value, library.long_type)

    payload = builder.use("__payload")
    texts = {
        "truncated": [builder.string("the archive ends before a structure, or an offset points past its end")],
        "no_end_record": [builder.string("no end of central directory record")],
        "zip64": [builder.string("a ZIP64 archive (not supported)")],
        "split": [builder.string("a multi-disk archive (not supported)")],
        "signature": [builder.string("a header has no signature")],
        "encrypted": [builder.string("an encrypted entry (not supported)")],
        "method": [
            builder.string("compression method "),
            builder.to_string(builder.field(payload, "method")),
            builder.string(" (not supported)"),
        ],
        "size": [builder.string("an entry's data is not the size the directory states, or a size beyond 2^31 - 1")],
        "crc": [
            builder.string("CRC-32 mismatch: the directory states "),
            builder.to_string(builder.field(payload, "expected")),
            builder.string(", the data has "),
            builder.to_string(builder.field(payload, "found")),
        ],
        "name": [builder.string("an entry name that is not UTF-8, or one the directory holds twice")],
        "inflate": [
            builder.string("inflate: "),
            builder.call(
                builder.lower(builder.field(builder.use("inflate_module"), "error", "text")),
                builder.field(payload, "error"),
            ),
        ],
    }
    errors.functions(builder, library, top, texts)
    fail = lambda kind, offset, **fields: errors.throw(builder, library, kind, offset, **fields)  # noqa: E731
    error_type = library.record_type("error")
    byte = lambda bytes_, i: builder.call_method(library.get(bytes_, i), "wrap", int_type)  # noqa: E731
    at = lambda bytes_, offset, i: byte(bytes_, module_builder.operator_add(offset, integer(i)))  # noqa: E731
    # u16((bytes, offset)), u32((bytes, offset)): little-endian fields (the latter a long: the fields are unsigned)
    library.define_function(
        top,
        "u16",
        builder.tuple(bytes_type, int_type),
        int_type,
        builder.sequence(
            builder.if_only(
                module_builder.operator_gt(
                    module_builder.operator_add(argument_element(1), integer(2)), library.length(argument_element(0))
                ),
                fail("truncated", argument_element(1)),
            ),
            builder.return_(
                module_builder.operator_or(
                    at(argument_element(0), argument_element(1), 0),
                    module_builder.operator_shl(at(argument_element(0), argument_element(1), 1), integer(8)),
                )
            ),
        ),
        error_type,
    )
    library.define_function(
        top,
        "u32",
        builder.tuple(bytes_type, int_type),
        long_type,
        builder.sequence(
            builder.if_only(
                module_builder.operator_gt(
                    module_builder.operator_add(argument_element(1), integer(4)), library.length(argument_element(0))
                ),
                fail("truncated", argument_element(1)),
            ),
            builder.let("__value", long_constant(0)),
            *[
                module_builder.set(
                    builder.use("__value"),
                    module_builder.operator_or(
                        builder.use("__value"),
                        module_builder.operator_shl(
                            builder.call_method(at(argument_element(0), argument_element(1), i), "wrap", long_type),
                            long_constant(8 * i),
                        ),
                    ),
                )
                for i in range(4)
            ],
            builder.return_(builder.use("__value")),
        ),
        error_type,
    )
    u16 = lambda bytes_, offset: library.call("u16", bytes_, offset)  # noqa: E731
    u32 = lambda bytes_, offset: library.call("u32", bytes_, offset)  # noqa: E731
    # size((value, offset)): a 32-bit size or offset field as an int: the ZIP64 sentinel and anything 2^31 or more
    # (which no list here holds) are errors
    library.define_function(
        top,
        "size",
        builder.tuple(long_type, int_type),
        int_type,
        builder.sequence(
            builder.if_only(
                builder.equal(argument_element(0), long_constant(0xFFFFFFFF)), fail("zip64", argument_element(1))
            ),
            builder.if_only(
                module_builder.operator_ge(argument_element(0), long_constant(2**31)), fail("size", argument_element(1))
            ),
            builder.return_(builder.call_method(argument_element(0), "wrap", int_type)),
        ),
        error_type,
    )
    size = lambda value, offset: library.call("size", value, offset)  # noqa: E731
    # name_at((bytes, offset, len)): the UTF-8 name of `len` bytes at `offset`
    library.define_function(
        top,
        "name_at",
        builder.tuple(bytes_type, int_type, int_type),
        library.string_type(),
        builder.sequence(
            builder.if_only(
                module_builder.operator_gt(
                    module_builder.operator_add(argument_element(1), argument_element(2)),
                    library.length(argument_element(0)),
                ),
                fail("truncated", argument_element(1)),
            ),
            builder.let("__raw", library.new_list(builder.module_builder.types_byte())),
            library.for_range(
                "__name_bytes",
                "__i",
                argument_element(2),
                builder.push(
                    builder.use("__raw"),
                    builder.call_method(
                        library.get(
                            argument_element(0), module_builder.operator_add(argument_element(1), builder.use("__i"))
                        ),
                        "wrap",
                        builder.module_builder.types_byte(),
                    ),
                ),
            ),
            builder.return_(
                builder.match_of(
                    builder.call(builder.eval_builtin("str_from_utf8"), builder.use("__raw")),
                    "__string",
                    None,
                    entry("some", builder.use("__string")),
                    entry("none", fail("name", argument_element(1))),
                )
            ),
        ),
        error_type,
    )
    # entries(bytes): the end record (scanning back over a comment), then the central directory
    archive = builder.use("arg")
    end_record = builder.use("__end_record")
    library.define_function(
        top,
        "entries",
        bytes_type,
        builder.map_type(library.string_type(), library.record_type("entry")),
        body(
            builder,
            builder.let("__length", library.length(archive)),
            builder.if_only(
                module_builder.operator_lt(builder.use("__length"), integer(END_RECORD)),
                fail("no_end_record", integer(0)),
            ),
            builder.let("__end_record", integer(-1)),
            builder.let("__i", module_builder.operator_sub(builder.use("__length"), integer(END_RECORD))),
            builder.let("__low", module_builder.operator_sub(builder.use("__i"), integer(MAXIMUM_COMMENT))),
            builder.if_only(
                module_builder.operator_lt(builder.use("__low"), integer(0)),
                module_builder.set(builder.use("__low"), integer(0)),
            ),
            library.while_(
                "__scan",
                library.and_(
                    module_builder.operator_lt(end_record, integer(0)),
                    module_builder.operator_ge(builder.use("__i"), builder.use("__low")),
                ),
                builder.if_only(
                    library.and_(
                        builder.equal(u32(archive, builder.use("__i")), long_constant(END_RECORD_SIGNATURE)),
                        builder.equal(
                            u16(archive, module_builder.operator_add(builder.use("__i"), integer(20))),
                            module_builder.operator_sub(
                                module_builder.operator_sub(builder.use("__length"), builder.use("__i")),
                                integer(END_RECORD),
                            ),
                        ),
                    ),
                    module_builder.set(end_record, builder.use("__i")),
                ),
                module_builder.set(builder.use("__i"), module_builder.operator_sub(builder.use("__i"), integer(1))),
            ),
            builder.if_only(module_builder.operator_lt(end_record, integer(0)), fail("no_end_record", integer(0))),
            builder.if_only(
                library.and_(
                    module_builder.operator_ge(end_record, integer(20)),
                    builder.equal(
                        u32(archive, module_builder.operator_sub(end_record, integer(20))),
                        long_constant(ZIP64_LOCATOR_SIGNATURE),
                    ),
                ),
                fail("zip64", module_builder.operator_sub(end_record, integer(20))),
            ),
            builder.if_only(
                library.or_(
                    builder.not_(
                        builder.equal(u16(archive, module_builder.operator_add(end_record, integer(4))), integer(0))
                    ),
                    builder.not_(
                        builder.equal(u16(archive, module_builder.operator_add(end_record, integer(6))), integer(0))
                    ),
                ),
                fail("split", end_record),
            ),
            builder.let("__count", u16(archive, module_builder.operator_add(end_record, integer(8)))),
            builder.if_only(
                library.or_(
                    builder.equal(builder.use("__count"), integer(0xFFFF)),
                    builder.not_(
                        builder.equal(
                            builder.use("__count"), u16(archive, module_builder.operator_add(end_record, integer(10)))
                        )
                    ),
                ),
                fail("zip64", end_record),
            ),
            builder.let(
                "__directory_size", size(u32(archive, module_builder.operator_add(end_record, integer(12))), end_record)
            ),
            builder.let(
                "__position", size(u32(archive, module_builder.operator_add(end_record, integer(16))), end_record)
            ),
            builder.let("__out", builder.map_new(library.string_type(), library.body_record_type("entry"))),
            library.for_range(
                "__directory",
                "__entry_index",
                builder.use("__count"),
                builder.let("__header", builder.use("__position")),
                builder.if_only(
                    module_builder.operator_gt(
                        module_builder.operator_add(builder.use("__header"), integer(CENTRAL_HEADER)),
                        builder.use("__length"),
                    ),
                    fail("truncated", builder.use("__header")),
                ),
                builder.if_only(
                    builder.not_(
                        builder.equal(u32(archive, builder.use("__header")), long_constant(CENTRAL_SIGNATURE))
                    ),
                    fail("signature", builder.use("__header")),
                ),
                builder.let(
                    "__name_length", u16(archive, module_builder.operator_add(builder.use("__header"), integer(28)))
                ),
                builder.let(
                    "__extra_length", u16(archive, module_builder.operator_add(builder.use("__header"), integer(30)))
                ),
                builder.let(
                    "__comment_length", u16(archive, module_builder.operator_add(builder.use("__header"), integer(32)))
                ),
                builder.let(
                    "__name",
                    library.call(
                        "name_at",
                        archive,
                        module_builder.operator_add(builder.use("__header"), integer(CENTRAL_HEADER)),
                        builder.use("__name_length"),
                    ),
                ),
                builder.if_only(
                    builder.call_method(builder.use("__out"), "has", builder.use("__name")),
                    fail("name", builder.use("__header")),
                ),
                builder.call_method(
                    builder.use("__out"),
                    "put",
                    builder.tuple(
                        builder.use("__name"),
                        library.make(
                            "entry",
                            entry("name", builder.use("__name")),
                            entry(
                                "method",
                                u16(archive, module_builder.operator_add(builder.use("__header"), integer(10))),
                            ),
                            entry(
                                "flags", u16(archive, module_builder.operator_add(builder.use("__header"), integer(8)))
                            ),
                            entry(
                                "crc",
                                builder.call_method(
                                    u32(archive, module_builder.operator_add(builder.use("__header"), integer(16))),
                                    "wrap",
                                    uint_type(),
                                ),
                            ),
                            entry(
                                "compressed_size",
                                size(
                                    u32(archive, module_builder.operator_add(builder.use("__header"), integer(20))),
                                    builder.use("__header"),
                                ),
                            ),
                            entry(
                                "uncompressed_size",
                                size(
                                    u32(archive, module_builder.operator_add(builder.use("__header"), integer(24))),
                                    builder.use("__header"),
                                ),
                            ),
                            entry(
                                "local_offset",
                                size(
                                    u32(archive, module_builder.operator_add(builder.use("__header"), integer(42))),
                                    builder.use("__header"),
                                ),
                            ),
                            entry("extra_length", builder.use("__extra_length")),
                            entry("comment_length", builder.use("__comment_length")),
                        ),
                    ),
                ),
                module_builder.set(
                    builder.use("__position"),
                    module_builder.operator_add(
                        module_builder.operator_add(builder.use("__header"), integer(CENTRAL_HEADER)),
                        module_builder.operator_add(
                            builder.use("__name_length"),
                            module_builder.operator_add(builder.use("__extra_length"), builder.use("__comment_length")),
                        ),
                    ),
                ),
            ),
            return_method(builder, builder.use("__out")),
        ),
        error_type,
    )
    # entry_raw((bytes, entry)): the data as stored, after the local header's own name and extra fields
    archive, entry_record = argument_element(0), argument_element(1)
    local_offset = builder.use("__local_offset")
    library.define_function(
        top,
        "entry_raw",
        builder.tuple(bytes_type, library.record_type("entry")),
        bytes_type,
        builder.sequence(
            builder.let("__local_offset", builder.field(entry_record, "local_offset")),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        module_builder.operator_and(builder.field(entry_record, "flags"), integer(1)), integer(0)
                    )
                ),
                fail("encrypted", local_offset),
            ),
            builder.if_only(
                module_builder.operator_gt(
                    module_builder.operator_add(local_offset, integer(LOCAL_HEADER)), library.length(archive)
                ),
                fail("truncated", local_offset),
            ),
            builder.if_only(
                builder.not_(builder.equal(u32(archive, local_offset), long_constant(LOCAL_SIGNATURE))),
                fail("signature", local_offset),
            ),
            builder.let(
                "__data",
                module_builder.operator_add(
                    module_builder.operator_add(local_offset, integer(LOCAL_HEADER)),
                    module_builder.operator_add(
                        u16(archive, module_builder.operator_add(local_offset, integer(26))),
                        u16(archive, module_builder.operator_add(local_offset, integer(28))),
                    ),
                ),
            ),
            builder.if_only(
                module_builder.operator_gt(
                    module_builder.operator_add(builder.use("__data"), builder.field(entry_record, "compressed_size")),
                    library.length(archive),
                ),
                fail("truncated", builder.use("__data")),
            ),
            builder.let("__out", library.new_list(library.ubyte_type())),
            library.for_range(
                "__raw",
                "__i",
                builder.field(entry_record, "compressed_size"),
                builder.push(
                    builder.use("__out"),
                    library.get(archive, module_builder.operator_add(builder.use("__data"), builder.use("__i"))),
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
        error_type,
    )
    # entry_bytes((bytes, entry)): the data decoded by its method, its size and CRC-32 checked
    library.define_function(
        top,
        "entry_bytes",
        builder.tuple(bytes_type, library.record_type("entry")),
        bytes_type,
        builder.sequence(
            builder.let("__raw", library.call("entry_raw", archive, entry_record)),
            builder.let(
                "__data",
                builder.if_else(
                    builder.equal(builder.field(entry_record, "method"), integer(METHOD_STORED)),
                    builder.use("__raw"),
                    builder.if_else(
                        builder.equal(builder.field(entry_record, "method"), integer(METHOD_DEFLATE)),
                        builder.module_builder.try_catch_finally(
                            builder.call(
                                builder.lower(builder.field(builder.use("inflate_module"), "inflate")),
                                builder.use("__raw"),
                            ),
                            (
                                "__inflate_error",
                                builder.lower(builder.field(builder.use("inflate_module"), "error", "type")),
                                fail(
                                    "inflate",
                                    builder.field(entry_record, "local_offset"),
                                    error=builder.use("__inflate_error"),
                                ),
                            ),
                            None,
                        ),
                        fail(
                            "method",
                            builder.field(entry_record, "local_offset"),
                            method=builder.field(entry_record, "method"),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        library.length(builder.use("__data")), builder.field(entry_record, "uncompressed_size")
                    )
                ),
                fail("size", builder.field(entry_record, "local_offset")),
            ),
            builder.let(
                "__found",
                builder.call(builder.lower(builder.field(builder.use("crc"), "crc32")), builder.use("__data")),
            ),
            builder.if_only(
                builder.not_(builder.equal(builder.use("__found"), builder.field(entry_record, "crc"))),
                fail(
                    "crc",
                    builder.field(entry_record, "local_offset"),
                    expected=builder.field(entry_record, "crc"),
                    found=builder.use("__found"),
                ),
            ),
            builder.return_(builder.use("__data")),
        ),
        error_type,
    )
