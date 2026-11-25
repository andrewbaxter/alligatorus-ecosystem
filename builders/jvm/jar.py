"""jvm_jar.atz: jar files (zip archives) on the dynamic target, and the executable form an app takes.

`jar_bytes({main_class, entries})` -> list(ubyte): a jar holding `META-INF/MANIFEST.MF` (naming `main_class`, a
binary class name: dots between packages; `manifest_line(text)` is one header line as bytes, continued over
`\r\n` and a space every 72 bytes as the JAR specification requires) and each entry `{name, method, crc, csize,
usize, data}`: `name` the path in the archive, `data` the bytes written as they are (the entry's data as stored in an
archive: stored (`method` 0) or deflated (`method` 8), `crc` the CRC-32 of the decoded data, `csize` the stored
length (`data`'s, a caller passing another panics) and `usize` the decoded length). Entries are written verbatim, so
an entry read from another archive (zip_read.atz's `entry_raw` with its entry's method, crc and sizes) is re-emitted
without inflating; `stored_entry((name, data))` is the entry storing `data` uncompressed (method 0, both sizes its
length, its CRC computed). The archive is an inarybay schema with one write-only scope: every local header and its
data in order, then the central directory, then the end record; the offsets and sizes it holds are computed here
from the entries' lengths (an archive is read from its end, which a sequential writer knows only once everything is
measured). CRC-32 is crc32.atz's `crc32(bytes)` (the compress project), re-exported as `crc32`.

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
QUAL = "jvm_jar"

SHEBANG = '#!/bin/sh\nexec java -jar "$0" "$@"\n'
LOCAL_HEADER = 30
CENTRAL_HEADER = 46
EOCD = 22
# version needed to extract 2.0 (deflate), made by: unix (3) 2.0
VERSION = 20
VERSION_MADE = 0x0314
# 1980-01-01 00:00 in MS-DOS time and date
DOS_TIME = 0
DOS_DATE = 0x21
# a manifest line holds at most this many bytes; the rest continues on lines starting with a space
MANIFEST_LINE = 72


def sized_bytes(m, scope, id_, len_bytes):
    """Bytes directly preceded by their length (derived from the bytes when writing): the bytes port."""
    ln = m.uint(scope, f"{id_}_len", len_bytes)
    b = scope.serial().dynamic_bytes(id_)
    m.connect(ln, b.len())
    return b.output()


def zip_schema(m):
    """The write-only `jar` scope: `Zip {locals: list(Local), centrals: list(Central), eocd: Eocd}`."""
    scope = m.scope("jar", prefix="jar", read=False, write=True)
    obj = scope.object("zip_obj", "Zip")
    scope.rust_root(obj.output())
    # local headers with their data, in order
    locals_, lel = scope.serial().remaining_array("locals")
    lo = lel.object("local_obj", "Local")
    lel.rust_root(lo.output())
    lel.const_("local_sig", lel.serial().fixed_range("local_sig_bytes", 4).port(), b"PK\x03\x04")
    m.int_fields(lel, lo, [("version", 2), ("flags", 2), ("method", 2), ("time", 2), ("date", 2), ("crc", 4)], "local")
    csize = m.uint(lel, "local_csize", 4)
    m.int_fields(lel, lo, [("usize", 4)], "local")
    name_len = m.uint(lel, "local_name_len", 2)
    extra_len = m.uint(lel, "local_extra_len", 2)
    name = lel.serial().dynamic_bytes("local_name")
    m.connect(name_len, name.len())
    m.connect(name.output(), lo.field("name"))
    extra = lel.serial().dynamic_bytes("local_extra")
    m.connect(extra_len, extra.len())
    m.connect(extra.output(), lo.field("extra"))
    data = lel.serial().dynamic_bytes("local_data")
    # the stored size is the data's length, derived when writing; the decoded size is the entry's
    m.connect(csize, data.len())
    m.connect(data.output(), lo.field("data"))
    m.connect(locals_.output(), obj.field("locals"))
    # the central directory; its length is the entry count the end record writes (derived from the list)
    centrals, cel = scope.serial().dynamic_array("centrals")
    co = cel.object("central_obj", "Central")
    cel.rust_root(co.output())
    cel.const_("central_sig", cel.serial().fixed_range("central_sig_bytes", 4).port(), b"PK\x01\x02")
    m.int_fields(
        cel,
        co,
        [
            ("version_made", 2),
            ("version", 2),
            ("flags", 2),
            ("method", 2),
            ("time", 2),
            ("date", 2),
            ("crc", 4),
            ("csize", 4),
            ("usize", 4),
        ],
        "central",
    )
    c_name_len = m.uint(cel, "central_name_len", 2)
    c_extra_len = m.uint(cel, "central_extra_len", 2)
    c_comment_len = m.uint(cel, "central_comment_len", 2)
    m.int_fields(cel, co, [("disk", 2), ("internal_attrs", 2), ("external_attrs", 4), ("local_offset", 4)], "central")
    for id_, port, field in [
        ("central_name", c_name_len, "name"),
        ("central_extra", c_extra_len, "extra"),
        ("central_comment", c_comment_len, "comment"),
    ]:
        b = cel.serial().dynamic_bytes(id_)
        m.connect(port, b.len())
        m.connect(b.output(), co.field(field))
    m.connect(centrals.output(), obj.field("centrals"))
    # the end record
    eo = scope.object("eocd_obj", "Eocd")
    scope.const_("eocd_sig", scope.serial().fixed_range("eocd_sig_bytes", 4).port(), b"PK\x05\x06")
    m.int_fields(scope, eo, [("disk", 2), ("cd_disk", 2)], "eocd")
    # the entry count on this disk: the central directory's length, and the record's field (both derived from the
    # list when writing)
    entries = m.uint(scope, "eocd_entries", 2)
    m.connect(entries, centrals.len())
    m.connect(entries, eo.field("entries"))
    m.int_fields(scope, eo, [("total_entries", 2), ("cd_size", 4), ("cd_offset", 4)], "eocd")
    m.connect(sized_bytes(m, scope, "eocd_comment", 2), eo.field("comment"))
    m.connect(eo.output(), obj.field("eocd"))


def _functions(builder, top, L, m):
    ub, us, ui = (
        L.ubyte_type(),
        builder.module_builder.builtin("types", "ushort"),
        builder.module_builder.builtin("types", "uint"),
    )
    bytes_t = L.ubytes_type()
    ty = lambda name: builder.call_method(builder.use("g"), "type", m.handle(name))  # noqa: E731
    # text as bytes (archive names and the manifest are ASCII; UTF-8 for anything else is what zip readers assume)
    set_function(
        builder,
        top,
        QUAL,
        "text_bytes",
        L.string_type(),
        bytes_t,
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
    ubn = lambda x: integer_constant(builder, x, L.ubyte_type)  # noqa: E731
    crlf = lambda: builder.sequence(
        builder.push(builder.use("__out"), ubn(0x0D)), builder.push(builder.use("__out"), ubn(0x0A))
    )  # noqa: E731
    # a manifest header line: its bytes, the terminator, and every MANIFEST_LINE bytes a continuation (the
    # terminator and a space, which counts in the next line's length)
    set_function(
        builder,
        top,
        QUAL,
        "manifest_line",
        L.string_type(),
        bytes_t,
        builder.sequence(
            builder.let("__out", builder.list_new(ub)),
            builder.let("__col", builder.int_of(0)),
            builder.foreach(
                L.call("text_bytes", builder.use("arg")),
                "__b",
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.use("__col"), builder.int_of(MANIFEST_LINE)),
                        builder.sequence(
                            crlf(),
                            builder.push(builder.use("__out"), ubn(0x20)),
                            builder.module_builder.set(builder.use("__col"), builder.int_of(1)),
                        ),
                    ),
                    builder.push(builder.use("__out"), builder.use("__b")),
                    builder.increment(builder.use("__col")),
                ),
            ),
            crlf(),
            builder.return_(builder.use("__out")),
        ),
    )
    set_function(
        builder,
        top,
        QUAL,
        "class_path",
        L.string_type(),
        L.string_type(),
        builder.sequence(builder.return_(builder.concatenate(builder.use("arg"), builder.string(".class")))),
    )
    entry_t = L.record_type("entry")
    local_t, central_t, eocd_t, zip_t = ty("Local"), ty("Central"), ty("Eocd"), ty("Zip")
    u16 = lambda x: integer_constant(builder, x, lambda: us)  # noqa: E731
    u32 = lambda x: integer_constant(builder, x, lambda: ui)  # noqa: E731
    wrap_ui = lambda x: builder.call_method(x, "wrap", ui)  # noqa: E731
    wrap_us = lambda x: builder.call_method(x, "wrap", us)  # noqa: E731
    # stored_entry((name, data)): method 0, the CRC-32 of the data, both sizes its length
    set_function(
        builder,
        top,
        QUAL,
        "stored_entry",
        builder.tuple(L.string_type(), bytes_t),
        entry_t,
        builder.sequence(
            builder.return_(
                L.make(
                    "entry",
                    entry("name", L.argument_element(0)),
                    entry("method", builder.int_of(0)),
                    entry(
                        "crc",
                        builder.call(builder.lower(builder.field(builder.use("crc"), "crc32")), L.argument_element(1)),
                    ),
                    entry("csize", builder.field(L.argument_element(1), "len")),
                    entry("usize", builder.field(L.argument_element(1), "len")),
                    entry("data", L.argument_element(1)),
                )
            )
        ),
    )
    set_function(
        builder,
        top,
        QUAL,
        "class_entry",
        builder.tuple(L.string_type(), bytes_t),
        entry_t,
        builder.sequence(
            builder.return_(L.call("stored_entry", L.call("class_path", L.argument_element(0)), L.argument_element(1)))
        ),
    )
    args_t = L.record_type("jar_args")
    for name in ["jar_bytes", "app_bytes", "app"]:
        L.declare(top, name)
    L.define_function(
        top,
        "jar_bytes",
        args_t,
        bytes_t,
        builder.sequence(
            builder.let(
                "__all",
                builder.list_new(builder.lower(entry_t)),
            ),
            builder.let("__manifest", L.call("manifest_line", builder.string("Manifest-Version: 1.0"))),
            *[
                builder.foreach(line, "__b", builder.push(builder.use("__manifest"), builder.use("__b")))
                for line in [
                    L.call(
                        "manifest_line",
                        builder.concatenate(
                            builder.string("Main-Class: "), builder.field(builder.use("arg"), "main_class")
                        ),
                    ),
                    L.call("manifest_line", builder.string("Created-By: alligatorus jvm_jar")),
                    L.call("text_bytes", builder.string("\r\n")),
                ]
            ],
            builder.push(
                builder.use("__all"),
                L.call("stored_entry", builder.string("META-INF/MANIFEST.MF"), builder.use("__manifest")),
            ),
            builder.foreach(
                builder.field(builder.use("arg"), "entries"),
                "__entry",
                builder.push(builder.use("__all"), builder.use("__entry")),
            ),
            builder.let("__locals", builder.list_new(builder.lower(local_t))),
            builder.let("__centrals", builder.list_new(builder.lower(central_t))),
            builder.let("__offset", builder.int_of(0)),
            builder.let("__cd_size", builder.int_of(0)),
            builder.foreach(
                builder.use("__all"),
                "__entry",
                builder.sequence(
                    builder.let("__name", L.call("text_bytes", builder.field(builder.use("__entry"), "name"))),
                    builder.let("__data", builder.field(builder.use("__entry"), "data")),
                    builder.if_only(
                        builder.not_(
                            builder.equal(
                                builder.field(builder.use("__entry"), "csize"),
                                builder.field(builder.use("__data"), "len"),
                            )
                        ),
                        L.panic(
                            builder.string("the entry "),
                            builder.field(builder.use("__entry"), "name"),
                            builder.string(" has csize unlike its data"),
                        ),
                    ),
                    builder.let("__method", wrap_us(builder.field(builder.use("__entry"), "method"))),
                    builder.let("__crc", builder.field(builder.use("__entry"), "crc")),
                    builder.let("__usize", wrap_ui(builder.field(builder.use("__entry"), "usize"))),
                    builder.push(
                        builder.use("__locals"),
                        builder.module_builder.as_(
                            builder.record(
                                entry("version", u16(VERSION)),
                                entry("flags", u16(0)),
                                entry("method", builder.use("__method")),
                                entry("time", u16(DOS_TIME)),
                                entry("date", u16(DOS_DATE)),
                                entry("crc", builder.use("__crc")),
                                entry("usize", builder.use("__usize")),
                                entry("name", builder.use("__name")),
                                entry("extra", builder.list_new(ub)),
                                entry("data", builder.use("__data")),
                            ),
                            builder.lower(local_t),
                        ),
                    ),
                    builder.push(
                        builder.use("__centrals"),
                        builder.module_builder.as_(
                            builder.record(
                                entry("version_made", u16(VERSION_MADE)),
                                entry("version", u16(VERSION)),
                                entry("flags", u16(0)),
                                entry("method", builder.use("__method")),
                                entry("time", u16(DOS_TIME)),
                                entry("date", u16(DOS_DATE)),
                                entry("crc", builder.use("__crc")),
                                entry("csize", wrap_ui(builder.field(builder.use("__data"), "len"))),
                                entry("usize", builder.use("__usize")),
                                entry("disk", u16(0)),
                                entry("internal_attrs", u16(0)),
                                entry("external_attrs", u32(0o100644 << 16)),
                                entry("local_offset", wrap_ui(builder.use("__offset"))),
                                entry("name", builder.use("__name")),
                                entry("extra", builder.list_new(ub)),
                                entry("comment", builder.list_new(ub)),
                            ),
                            builder.lower(central_t),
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
                        builder.use("__cd_size"),
                        builder.module_builder.operator_add(
                            builder.use("__cd_size"),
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
                            "eocd",
                            builder.module_builder.as_(
                                builder.record(
                                    entry("disk", u16(0)),
                                    entry("cd_disk", u16(0)),
                                    entry("entries", wrap_us(builder.field(builder.use("__all"), "len"))),
                                    entry("total_entries", wrap_us(builder.field(builder.use("__all"), "len"))),
                                    entry("cd_size", wrap_ui(builder.use("__cd_size"))),
                                    entry("cd_offset", wrap_ui(builder.use("__offset"))),
                                    entry("comment", builder.list_new(ub)),
                                ),
                                builder.lower(eocd_t),
                            ),
                        ),
                    ),
                    builder.lower(zip_t),
                ),
            ),
            builder.return_(
                builder.call(
                    builder.lower(builder.field(builder.use("ibd"), "write")),
                    builder.tuple(builder.lower(builder.use("codec")), builder.string("jar"), builder.use("__zip")),
                )
            ),
        ),
        builder.field(builder.use("ibd"), "error", "type"),
    )
    L.define_function(
        top,
        "app_bytes",
        args_t,
        bytes_t,
        builder.sequence(
            builder.let("__out", L.call("text_bytes", builder.string(SHEBANG))),
            builder.foreach(
                L.call("jar_bytes", builder.use("arg")), "__b", builder.push(builder.use("__out"), builder.use("__b"))
            ),
            builder.return_(builder.use("__out")),
        ),
        builder.field(builder.use("ibd"), "error", "type"),
    )
    L.define_function(
        top,
        "app",
        args_t,
        builder.module_builder.builtin("types", "app"),
        body(
            builder,
            builder.let("__bytes", builder.list_new(builder.module_builder.types_byte())),
            builder.foreach(
                L.call("app_bytes", builder.use("arg")),
                "__b",
                builder.push(
                    builder.use("__bytes"),
                    builder.call_method(builder.use("__b"), "wrap", builder.module_builder.types_byte()),
                ),
            ),
            return_method(
                builder,
                builder.call(
                    builder.module_builder.builtin("app"),
                    builder.record(
                        entry("executor", L.none(L.string_type())),
                        entry("bytes", builder.call(builder.eval_builtin("bytes_from_list"), builder.use("__bytes"))),
                    ),
                ),
            ),
        ),
        builder.field(builder.use("ibd"), "error", "type"),
    )


def module(builder):
    top = [
        builder.let("tm", builder.import_local("tm", themodel.FILE)),
        builder.let("tmd", builder.import_local("tmd", themodel_dynamic.FILE)),
        builder.let("ib", builder.import_local("ib", inarybay.FILE)),
        builder.let("ibd", builder.import_local("ibd", inarybay_dynamic.FILE)),
        builder.let("crc", builder.import_local("crc", crc32.FILE)),
        builder.let("d", builder.define()),
        builder.option_type_let(),
    ]
    L = Library(builder, QUAL, "jvm_jar")
    m = Mirror(builder, "zip", big=False)
    head, schemas = inarybay_mirror.run_multi(m, [("jar", zip_schema)])
    top += head
    top.append(builder.let("g", builder.call(builder.field(builder.use("tmd"), "build"), builder.use("zip_m"))))
    top += schemas["jar"]
    top.append(
        builder.let(
            "codec",
            builder.call(
                builder.field(builder.use("ibd"), "build"),
                builder.record(entry("schema", builder.use("zip_jar_s")), entry("graph", builder.use("g"))),
            ),
        )
    )
    L.record(top, "entry")
    ui = builder.module_builder.builtin("types", "uint")
    L.implement(
        top,
        "entry",
        entry("name", L.string_type()),
        entry("method", L.int_type()),
        entry("crc", ui),
        entry("csize", L.int_type()),
        entry("usize", L.int_type()),
        entry("data", L.ubytes_type()),
    )
    L.record(top, "jar_args")
    L.implement(
        top,
        "jar_args",
        entry("main_class", L.string_type()),
        entry("entries", builder.list_type(L.record_type("entry"))),
    )
    _functions(builder, top, L, m)
    top.append(builder.finish(builder.use("d")))
    top.append(
        builder.return_(
            builder.record(
                entry("entry_type", L.record_type("entry")),
                entry("args_type", L.record_type("jar_args")),
                entry("crc32", builder.field(builder.use("crc"), "crc32")),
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
