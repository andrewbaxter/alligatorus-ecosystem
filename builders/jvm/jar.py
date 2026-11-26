"""jvm_jar.atz: jar files (zip archives) on the dynamic target, and the executable form an app takes.

`jar_bytes({main_class, entries})` -> list(ubyte): a jar holding `META-INF/MANIFEST.MF` (naming `main_class`, a
binary class name: dots between packages; `manifest_line(text)` is one header line as bytes, continued over
`\r\n` and a space every 72 bytes as the JAR specification requires) and each entry `{name, method, crc,
compressed_size, uncompressed_size, data}`: `name` the path in the archive, `data` the bytes written as they are (the
entry's data as stored in an archive: stored (`method` 0) or deflated (`method` 8), `crc` the CRC-32 of the decoded
data, `compressed_size` the stored length (`data`'s, a caller passing another panics) and `uncompressed_size` the
decoded length). Entries are written verbatim, so an entry read from another archive (zip_reader.atz's `entry_raw` with
its entry's method, crc and sizes) is re-emitted without inflating; `stored_entry((name, data))` is the entry storing
`data` uncompressed (method 0, both sizes its length, its CRC computed). The archive is an inarybay schema with one
write-only scope: every local header and its data in order, then the central directory, then the end record; the offsets
and sizes it holds are computed here from the entries' lengths (an archive is read from its end, which a sequential
writer knows only once everything is measured). CRC-32 is crc32.atz's `crc32(bytes)` (the compress project), re-exported
as `crc32`.

`class_path(internal_name)` is the archive path of a class (`a/b/C` -> `a/b/C.class`); `class_entry((internal_name,
bytes))` its stored entry. `app_bytes({main_class, entries})` -> list(ubyte) is the jar behind a shell line, `#!/bin/sh`
and `exec java -jar "$0" "$@"`: zip readers find the central directory from the end of the file, so the archive is
still a jar, and the file runs as an executable with no separate launcher; `app({main_class, entries})` is the
`builtins.app` of those bytes (no executor)."""

from ..compress import crc32
from ..source_builder import entry
from ..model import inarybay_mirror, inarybay, inarybay_dynamic, themodel, themodel_dynamic
from ..model.inarybay_shorthands import Library
from ..model.inarybay_mirror import Mirror
from ..target_builder import body, integer_constant, return_method, set_function, unsigned_bytes

FILE = "jvm_jar.atz"
QUALIFIER = "jvm_jar"

SHEBANG = '#!/bin/sh\nexec java -jar "$0" "$@"\n'
LOCAL_HEADER = 30
CENTRAL_HEADER = 46
END_RECORD = 22
# version needed to extract 2.0 (deflate), made by: unix (3) 2.0
VERSION = 20
VERSION_MADE = 0x0314
# 1980-01-01 00:00 in MS-DOS time and date
DOS_TIME = 0
DOS_DATE = 0x21
# a manifest line holds at most this many bytes; the rest continues on lines starting with a space
MANIFEST_LINE = 72


def sized_bytes(mirror, scope, identifier, length_bytes):
    """Bytes directly preceded by their length (derived from the bytes when writing): the bytes port."""
    length = mirror.unsigned_integer(scope, f"{identifier}_length", length_bytes)
    bytes_node = scope.serial().dynamic_bytes(identifier)
    mirror.connect(length, bytes_node.len())
    return bytes_node.output()


def zip_schema(mirror):
    """The write-only `jar` scope: `Zip {locals: list(Local), centrals: list(Central), end_record: EndRecord}`."""
    scope = mirror.scope("jar", prefix="jar", read=False, write=True)
    zip_object = scope.object("zip_object", "Zip")
    scope.rust_root(zip_object.output())
    # local headers with their data, in order
    locals_array, local_element = scope.serial().remaining_array("locals")
    local_object = local_element.object("local_object", "Local")
    local_element.rust_root(local_object.output())
    local_element.const_(
        "local_signature", local_element.serial().fixed_range("local_signature_bytes", 4).port(), b"PK\x03\x04"
    )
    mirror.integer_fields(
        local_element,
        local_object,
        [("version", 2), ("flags", 2), ("method", 2), ("time", 2), ("date", 2), ("crc", 4)],
        "local",
    )
    compressed_size = mirror.unsigned_integer(local_element, "local_compressed_size", 4)
    mirror.integer_fields(local_element, local_object, [("uncompressed_size", 4)], "local")
    name_length = mirror.unsigned_integer(local_element, "local_name_length", 2)
    extra_length = mirror.unsigned_integer(local_element, "local_extra_length", 2)
    name = local_element.serial().dynamic_bytes("local_name")
    mirror.connect(name_length, name.len())
    mirror.connect(name.output(), local_object.field("name"))
    extra = local_element.serial().dynamic_bytes("local_extra")
    mirror.connect(extra_length, extra.len())
    mirror.connect(extra.output(), local_object.field("extra"))
    data = local_element.serial().dynamic_bytes("local_data")
    # the stored size is the data's length, derived when writing; the decoded size is the entry's
    mirror.connect(compressed_size, data.len())
    mirror.connect(data.output(), local_object.field("data"))
    mirror.connect(locals_array.output(), zip_object.field("locals"))
    # the central directory; its length is the entry count the end record writes (derived from the list)
    centrals, central_element = scope.serial().dynamic_array("centrals")
    central_object = central_element.object("central_object", "Central")
    central_element.rust_root(central_object.output())
    central_element.const_(
        "central_signature", central_element.serial().fixed_range("central_signature_bytes", 4).port(), b"PK\x01\x02"
    )
    mirror.integer_fields(
        central_element,
        central_object,
        [
            ("version_made_by", 2),
            ("version", 2),
            ("flags", 2),
            ("method", 2),
            ("time", 2),
            ("date", 2),
            ("crc", 4),
            ("compressed_size", 4),
            ("uncompressed_size", 4),
        ],
        "central",
    )
    central_name_length = mirror.unsigned_integer(central_element, "central_name_length", 2)
    central_extra_length = mirror.unsigned_integer(central_element, "central_extra_length", 2)
    central_comment_length = mirror.unsigned_integer(central_element, "central_comment_length", 2)
    mirror.integer_fields(
        central_element,
        central_object,
        [("disk", 2), ("internal_attributes", 2), ("external_attributes", 4), ("local_offset", 4)],
        "central",
    )
    for identifier, port, field in [
        ("central_name", central_name_length, "name"),
        ("central_extra", central_extra_length, "extra"),
        ("central_comment", central_comment_length, "comment"),
    ]:
        bytes_node = central_element.serial().dynamic_bytes(identifier)
        mirror.connect(port, bytes_node.len())
        mirror.connect(bytes_node.output(), central_object.field(field))
    mirror.connect(centrals.output(), zip_object.field("centrals"))
    # the end record
    end_object = scope.object("end_record_object", "EndRecord")
    scope.const_(
        "end_record_signature", scope.serial().fixed_range("end_record_signature_bytes", 4).port(), b"PK\x05\x06"
    )
    mirror.integer_fields(scope, end_object, [("disk", 2), ("central_directory_disk", 2)], "end_record")
    # the entry count on this disk: the central directory's length, and the record's field (both derived from the
    # list when writing)
    entries = mirror.unsigned_integer(scope, "end_record_entries", 2)
    mirror.connect(entries, centrals.len())
    mirror.connect(entries, end_object.field("entries"))
    mirror.integer_fields(
        scope,
        end_object,
        [("total_entries", 2), ("central_directory_size", 4), ("central_directory_offset", 4)],
        "end_record",
    )
    mirror.connect(sized_bytes(mirror, scope, "end_record_comment", 2), end_object.field("comment"))
    mirror.connect(end_object.output(), zip_object.field("end_record"))


def _functions(builder, top, library, mirror):
    ubyte, ushort, uint = (
        library.ubyte_type(),
        builder.module_builder.builtin("types", "ushort"),
        builder.module_builder.builtin("types", "uint"),
    )
    bytes_type = library.ubytes_type()
    type_of = lambda name: builder.call_method(builder.use("graph"), "type", mirror.handle(name))  # noqa: E731
    # text as bytes (archive names and the manifest are ASCII; UTF-8 for anything else is what zip readers assume)
    set_function(
        builder,
        top,
        QUALIFIER,
        "text_bytes",
        library.string_type(),
        bytes_type,
        builder.sequence(
            builder.return_(
                unsigned_bytes(
                    builder,
                    builder.call(
                        builder.eval_builtin("bytes_to_list"),
                        builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                    ),
                )
            )
        ),
    )
    ubyte_constant = lambda value: integer_constant(builder, value, library.ubyte_type)  # noqa: E731

    def push_line_end():
        return builder.sequence(
            builder.push(builder.use("__out"), ubyte_constant(0x0D)),
            builder.push(builder.use("__out"), ubyte_constant(0x0A)),
        )

    # a manifest header line: its bytes, the terminator, and every MANIFEST_LINE bytes a continuation (the
    # terminator and a space, which counts in the next line's length)
    set_function(
        builder,
        top,
        QUALIFIER,
        "manifest_line",
        library.string_type(),
        bytes_type,
        builder.sequence(
            builder.let("__out", builder.list_new(ubyte)),
            builder.let("__column", builder.int_of(0)),
            builder.foreach(
                library.call("text_bytes", builder.use("arg")),
                "__byte",
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.use("__column"), builder.int_of(MANIFEST_LINE)),
                        builder.sequence(
                            push_line_end(),
                            builder.push(builder.use("__out"), ubyte_constant(0x20)),
                            builder.module_builder.set(builder.use("__column"), builder.int_of(1)),
                        ),
                    ),
                    builder.push(builder.use("__out"), builder.use("__byte")),
                    builder.increment(builder.use("__column")),
                ),
            ),
            push_line_end(),
            builder.return_(builder.use("__out")),
        ),
    )
    set_function(
        builder,
        top,
        QUALIFIER,
        "class_path",
        library.string_type(),
        library.string_type(),
        builder.sequence(builder.return_(builder.concatenate(builder.use("arg"), builder.string(".class")))),
    )
    entry_type = library.record_type("entry")
    local_type, central_type, end_record_type, zip_type = (
        type_of("Local"),
        type_of("Central"),
        type_of("EndRecord"),
        type_of("Zip"),
    )
    ushort_of = lambda value: integer_constant(builder, value, lambda: ushort)  # noqa: E731
    uint_of = lambda value: integer_constant(builder, value, lambda: uint)  # noqa: E731
    wrap_uint = lambda value: builder.call_method(value, "wrap", uint)  # noqa: E731
    wrap_ushort = lambda value: builder.call_method(value, "wrap", ushort)  # noqa: E731
    # stored_entry((name, data)): method 0, the CRC-32 of the data, both sizes its length
    set_function(
        builder,
        top,
        QUALIFIER,
        "stored_entry",
        builder.tuple(library.string_type(), bytes_type),
        entry_type,
        builder.sequence(
            builder.return_(
                library.make(
                    "entry",
                    entry("name", library.argument_element(0)),
                    entry("method", builder.int_of(0)),
                    entry(
                        "crc",
                        builder.call(
                            builder.lower(builder.field(builder.use("crc32"), "crc32")), library.argument_element(1)
                        ),
                    ),
                    entry("compressed_size", builder.field(library.argument_element(1), "len")),
                    entry("uncompressed_size", builder.field(library.argument_element(1), "len")),
                    entry("data", library.argument_element(1)),
                )
            )
        ),
    )
    set_function(
        builder,
        top,
        QUALIFIER,
        "class_entry",
        builder.tuple(library.string_type(), bytes_type),
        entry_type,
        builder.sequence(
            builder.return_(
                library.call(
                    "stored_entry", library.call("class_path", library.argument_element(0)), library.argument_element(1)
                )
            )
        ),
    )
    arguments_type = library.record_type("jar_arguments")
    for name in ["jar_bytes", "app_bytes", "app"]:
        library.declare(top, name)
    library.define_function(
        top,
        "jar_bytes",
        arguments_type,
        bytes_type,
        builder.sequence(
            builder.let(
                "__all_entries",
                builder.list_new(builder.lower(entry_type)),
            ),
            builder.let("__manifest", library.call("manifest_line", builder.string("Manifest-Version: 1.0"))),
            *[
                builder.foreach(line, "__byte", builder.push(builder.use("__manifest"), builder.use("__byte")))
                for line in [
                    library.call(
                        "manifest_line",
                        builder.concatenate(
                            builder.string("Main-Class: "), builder.field(builder.use("arg"), "main_class")
                        ),
                    ),
                    library.call("manifest_line", builder.string("Created-By: alligatorus jvm_jar")),
                    library.call("text_bytes", builder.string("\r\n")),
                ]
            ],
            builder.push(
                builder.use("__all_entries"),
                library.call("stored_entry", builder.string("META-INF/MANIFEST.MF"), builder.use("__manifest")),
            ),
            builder.foreach(
                builder.field(builder.use("arg"), "entries"),
                "__entry",
                builder.push(builder.use("__all_entries"), builder.use("__entry")),
            ),
            builder.let("__locals", builder.list_new(builder.lower(local_type))),
            builder.let("__centrals", builder.list_new(builder.lower(central_type))),
            builder.let("__offset", builder.int_of(0)),
            builder.let("__central_directory_size", builder.int_of(0)),
            builder.foreach(
                builder.use("__all_entries"),
                "__entry",
                builder.sequence(
                    builder.let("__name", library.call("text_bytes", builder.field(builder.use("__entry"), "name"))),
                    builder.let("__data", builder.field(builder.use("__entry"), "data")),
                    builder.if_only(
                        builder.not_(
                            builder.equal(
                                builder.field(builder.use("__entry"), "compressed_size"),
                                builder.field(builder.use("__data"), "len"),
                            )
                        ),
                        library.panic(
                            builder.string("the entry "),
                            builder.field(builder.use("__entry"), "name"),
                            builder.string(" has a compressed size unlike its data"),
                        ),
                    ),
                    builder.let("__method", wrap_ushort(builder.field(builder.use("__entry"), "method"))),
                    builder.let("__crc", builder.field(builder.use("__entry"), "crc")),
                    builder.let(
                        "__uncompressed_size", wrap_uint(builder.field(builder.use("__entry"), "uncompressed_size"))
                    ),
                    builder.push(
                        builder.use("__locals"),
                        builder.module_builder.as_(
                            builder.record(
                                entry("version", ushort_of(VERSION)),
                                entry("flags", ushort_of(0)),
                                entry("method", builder.use("__method")),
                                entry("time", ushort_of(DOS_TIME)),
                                entry("date", ushort_of(DOS_DATE)),
                                entry("crc", builder.use("__crc")),
                                entry("uncompressed_size", builder.use("__uncompressed_size")),
                                entry("name", builder.use("__name")),
                                entry("extra", builder.list_new(ubyte)),
                                entry("data", builder.use("__data")),
                            ),
                            builder.lower(local_type),
                        ),
                    ),
                    builder.push(
                        builder.use("__centrals"),
                        builder.module_builder.as_(
                            builder.record(
                                entry("version_made_by", ushort_of(VERSION_MADE)),
                                entry("version", ushort_of(VERSION)),
                                entry("flags", ushort_of(0)),
                                entry("method", builder.use("__method")),
                                entry("time", ushort_of(DOS_TIME)),
                                entry("date", ushort_of(DOS_DATE)),
                                entry("crc", builder.use("__crc")),
                                entry("compressed_size", wrap_uint(builder.field(builder.use("__data"), "len"))),
                                entry("uncompressed_size", builder.use("__uncompressed_size")),
                                entry("disk", ushort_of(0)),
                                entry("internal_attributes", ushort_of(0)),
                                entry("external_attributes", uint_of(0o100644 << 16)),
                                entry("local_offset", wrap_uint(builder.use("__offset"))),
                                entry("name", builder.use("__name")),
                                entry("extra", builder.list_new(ubyte)),
                                entry("comment", builder.list_new(ubyte)),
                            ),
                            builder.lower(central_type),
                        ),
                    ),
                    builder.module_builder.set(
                        builder.use("__offset"),
                        builder.module_builder.operator_add(
                            builder.use("__offset"),
                            builder.module_builder.operator_add(
                                builder.int_of(LOCAL_HEADER),
                                builder.module_builder.operator_add(
                                    builder.field(builder.use("__name"), "len"),
                                    builder.field(builder.use("__data"), "len"),
                                ),
                            ),
                        ),
                    ),
                    builder.module_builder.set(
                        builder.use("__central_directory_size"),
                        builder.module_builder.operator_add(
                            builder.use("__central_directory_size"),
                            builder.module_builder.operator_add(
                                builder.int_of(CENTRAL_HEADER), builder.field(builder.use("__name"), "len")
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "__zip",
                builder.module_builder.as_(
                    builder.record(
                        entry("locals", builder.use("__locals")),
                        entry("centrals", builder.use("__centrals")),
                        entry(
                            "end_record",
                            builder.module_builder.as_(
                                builder.record(
                                    entry("disk", ushort_of(0)),
                                    entry("central_directory_disk", ushort_of(0)),
                                    entry("entries", wrap_ushort(builder.field(builder.use("__all_entries"), "len"))),
                                    entry(
                                        "total_entries", wrap_ushort(builder.field(builder.use("__all_entries"), "len"))
                                    ),
                                    entry("central_directory_size", wrap_uint(builder.use("__central_directory_size"))),
                                    entry("central_directory_offset", wrap_uint(builder.use("__offset"))),
                                    entry("comment", builder.list_new(ubyte)),
                                ),
                                builder.lower(end_record_type),
                            ),
                        ),
                    ),
                    builder.lower(zip_type),
                ),
            ),
            builder.return_(
                builder.call(
                    builder.lower(builder.field(builder.use("inarybay_dynamic"), "write")),
                    builder.tuple(builder.lower(builder.use("codec")), builder.string("jar"), builder.use("__zip")),
                )
            ),
        ),
        builder.field(builder.use("inarybay_dynamic"), "error", "type"),
    )
    library.define_function(
        top,
        "app_bytes",
        arguments_type,
        bytes_type,
        builder.sequence(
            builder.let("__out", library.call("text_bytes", builder.string(SHEBANG))),
            builder.foreach(
                library.call("jar_bytes", builder.use("arg")),
                "__byte",
                builder.push(builder.use("__out"), builder.use("__byte")),
            ),
            builder.return_(builder.use("__out")),
        ),
        builder.field(builder.use("inarybay_dynamic"), "error", "type"),
    )
    library.define_function(
        top,
        "app",
        arguments_type,
        builder.module_builder.builtin("types", "app"),
        body(
            builder,
            builder.let("__bytes", builder.list_new(builder.module_builder.types_byte())),
            builder.foreach(
                library.call("app_bytes", builder.use("arg")),
                "__byte",
                builder.push(
                    builder.use("__bytes"),
                    builder.call_method(builder.use("__byte"), "wrap", builder.module_builder.types_byte()),
                ),
            ),
            return_method(
                builder,
                builder.call(
                    builder.module_builder.builtin("app"),
                    builder.record(
                        entry("executor", library.none(library.string_type())),
                        entry("bytes", builder.call(builder.eval_builtin("bytes_from_list"), builder.use("__bytes"))),
                    ),
                ),
            ),
        ),
        builder.field(builder.use("inarybay_dynamic"), "error", "type"),
    )


def module(builder):
    top = [
        builder.let("themodel", builder.import_local("themodel", themodel.FILE)),
        builder.let("themodel_dynamic", builder.import_local("themodel_dynamic", themodel_dynamic.FILE)),
        builder.let("inarybay", builder.import_local("inarybay", inarybay.FILE)),
        builder.let("inarybay_dynamic", builder.import_local("inarybay_dynamic", inarybay_dynamic.FILE)),
        builder.let("crc32", builder.import_local("crc32", crc32.FILE)),
        builder.let("definer", builder.define()),
        builder.option_type_let(),
    ]
    library = Library(builder, QUALIFIER, "jvm_jar")
    mirror = Mirror(builder, "zip", big_endian=False)
    head, schemas = inarybay_mirror.run_multi(mirror, [("jar", zip_schema)])
    top += head
    top.append(
        builder.let(
            "graph", builder.call(builder.field(builder.use("themodel_dynamic"), "build"), builder.use("zip_model"))
        )
    )
    top += schemas["jar"]
    top.append(
        builder.let(
            "codec",
            builder.call(
                builder.field(builder.use("inarybay_dynamic"), "build"),
                builder.record(entry("schema", builder.use("zip_jar_schema")), entry("graph", builder.use("graph"))),
            ),
        )
    )
    library.record(top, "entry")
    uint = builder.module_builder.builtin("types", "uint")
    library.implement(
        top,
        "entry",
        entry("name", library.string_type()),
        entry("method", library.int_type()),
        entry("crc", uint),
        entry("compressed_size", library.int_type()),
        entry("uncompressed_size", library.int_type()),
        entry("data", library.ubytes_type()),
    )
    library.record(top, "jar_arguments")
    library.implement(
        top,
        "jar_arguments",
        entry("main_class", library.string_type()),
        entry("entries", builder.list_type(library.record_type("entry"))),
    )
    _functions(builder, top, library, mirror)
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(
                entry("entry_type", library.record_type("entry")),
                entry("arguments_type", library.record_type("jar_arguments")),
                entry("crc32", builder.field(builder.use("crc32"), "crc32")),
                *[
                    entry(name, builder.use(name))
                    for name in [
                        "text_bytes",
                        "manifest_line",
                        "class_path",
                        "stored_entry",
                        "class_entry",
                        "jar_bytes",
                        "app_bytes",
                        "app",
                    ]
                ],
            )
        )
    )
    return top
