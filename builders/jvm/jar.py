"""jvm-jar.atz: jar files (zip archives) on the dynamic target, and the executable form an app takes.

`jar_bytes({main_class, entries})` -> list(ubyte): a jar holding `META-INF/MANIFEST.MF` (naming `main_class`, a
binary class name: dots between packages; `manifest_line(text)` is one header line as bytes, continued over
`\r\n` and a space every 72 bytes as the JAR specification requires) and each entry `{name, method, crc, csize,
usize, data}`: `name` the path in the archive, `data` the bytes written as they are (the entry's data as stored in an
archive: stored (`method` 0) or deflated (`method` 8), `crc` the CRC-32 of the decoded data, `csize` the stored
length (`data`'s, a caller passing another panics) and `usize` the decoded length). Entries are written verbatim, so
an entry read from another archive (zip-read.atz's `entry_raw` with its entry's method, crc and sizes) is re-emitted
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
from ..eco_mb import p
from ..model import iby_mirror, inarybay, inarybay_dynamic, themodel, themodel_dynamic
from ..model.iby import Lib
from ..model.iby_mirror import Mirror
from ..target_mb import body, int_const, ret_m, set_func, ubytes

FILE = "jvm-jar.atz"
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


def _functions(e, top, L, m):
    ub, us, ui = L.ubyte_t(), e.mb.builtin("types", "ushort"), e.mb.builtin("types", "uint")
    bytes_t = L.ubytes_t()
    ty = lambda name: e.call_m(e.v("g"), "type", m.h(name))  # noqa: E731
    # text as bytes (archive names and the manifest are ASCII; UTF-8 for anything else is what zip readers assume)
    set_func(
        e,
        top,
        QUAL,
        "text_bytes",
        L.str_t(),
        bytes_t,
        e.seq(e.ret(ubytes(e, e.call(e.eval_builtin("bytes_to_list"), e.call(e.mb.eval_str_utf8(), e.v("arg")))))),
    )
    ubn = lambda x: int_const(e, x, L.ubyte_t)  # noqa: E731
    crlf = lambda: e.seq(e.push(e.v("__out"), ubn(0x0D)), e.push(e.v("__out"), ubn(0x0A)))  # noqa: E731
    # a manifest header line: its bytes, the terminator, and every MANIFEST_LINE bytes a continuation (the
    # terminator and a space, which counts in the next line's length)
    set_func(
        e,
        top,
        QUAL,
        "manifest_line",
        L.str_t(),
        bytes_t,
        e.seq(
            e.let("__out", e.list_new(ub)),
            e.let("__col", e.int_of(0)),
            e.foreach(
                L.call("text_bytes", e.v("arg")),
                "__b",
                e.seq(
                    e.if_only(
                        e.eq(e.v("__col"), e.int_of(MANIFEST_LINE)),
                        e.seq(crlf(), e.push(e.v("__out"), ubn(0x20)), e.mb.set(e.v("__col"), e.int_of(1))),
                    ),
                    e.push(e.v("__out"), e.v("__b")),
                    e.incr(e.v("__col")),
                ),
            ),
            crlf(),
            e.ret(e.v("__out")),
        ),
    )
    set_func(e, top, QUAL, "class_path", L.str_t(), L.str_t(), e.seq(e.ret(e.cat(e.v("arg"), e.s(".class")))))
    entry_t = L.T("entry")
    local_t, central_t, eocd_t, zip_t = ty("Local"), ty("Central"), ty("Eocd"), ty("Zip")
    u16 = lambda x: int_const(e, x, lambda: us)  # noqa: E731
    u32 = lambda x: int_const(e, x, lambda: ui)  # noqa: E731
    wrap_ui = lambda x: e.call_m(x, "wrap", ui)  # noqa: E731
    wrap_us = lambda x: e.call_m(x, "wrap", us)  # noqa: E731
    # stored_entry((name, data)): method 0, the CRC-32 of the data, both sizes its length
    set_func(
        e,
        top,
        QUAL,
        "stored_entry",
        e.tup(L.str_t(), bytes_t),
        entry_t,
        e.seq(
            e.ret(
                L.mk(
                    "entry",
                    p("name", L.argn(0)),
                    p("method", e.int_of(0)),
                    p("crc", e.call(e.lower(e.fld(e.v("crc"), "crc32")), L.argn(1))),
                    p("csize", e.fld(L.argn(1), "len")),
                    p("usize", e.fld(L.argn(1), "len")),
                    p("data", L.argn(1)),
                )
            )
        ),
    )
    set_func(
        e,
        top,
        QUAL,
        "class_entry",
        e.tup(L.str_t(), bytes_t),
        entry_t,
        e.seq(e.ret(L.call("stored_entry", L.call("class_path", L.argn(0)), L.argn(1)))),
    )
    args_t = L.T("jar_args")
    for name in ["jar_bytes", "app_bytes", "app"]:
        L.declare(top, name)
    L.func(
        top,
        "jar_bytes",
        args_t,
        bytes_t,
        e.seq(
            e.let(
                "__all",
                e.list_new(e.lower(entry_t)),
            ),
            e.let("__manifest", L.call("manifest_line", e.s("Manifest-Version: 1.0"))),
            *[
                e.foreach(line, "__b", e.push(e.v("__manifest"), e.v("__b")))
                for line in [
                    L.call("manifest_line", e.cat(e.s("Main-Class: "), e.fld(e.v("arg"), "main_class"))),
                    L.call("manifest_line", e.s("Created-By: alligatorus jvm-jar")),
                    L.call("text_bytes", e.s("\r\n")),
                ]
            ],
            e.push(e.v("__all"), L.call("stored_entry", e.s("META-INF/MANIFEST.MF"), e.v("__manifest"))),
            e.foreach(e.fld(e.v("arg"), "entries"), "__en", e.push(e.v("__all"), e.v("__en"))),
            e.let("__locals", e.list_new(e.lower(local_t))),
            e.let("__centrals", e.list_new(e.lower(central_t))),
            e.let("__offset", e.int_of(0)),
            e.let("__cd_size", e.int_of(0)),
            e.foreach(
                e.v("__all"),
                "__en",
                e.seq(
                    e.let("__name", L.call("text_bytes", e.fld(e.v("__en"), "name"))),
                    e.let("__data", e.fld(e.v("__en"), "data")),
                    e.if_only(
                        e.not_(e.eq(e.fld(e.v("__en"), "csize"), e.fld(e.v("__data"), "len"))),
                        L.panic(e.s("the entry "), e.fld(e.v("__en"), "name"), e.s(" has csize unlike its data")),
                    ),
                    e.let("__method", wrap_us(e.fld(e.v("__en"), "method"))),
                    e.let("__crc", e.fld(e.v("__en"), "crc")),
                    e.let("__usize", wrap_ui(e.fld(e.v("__en"), "usize"))),
                    e.push(
                        e.v("__locals"),
                        e.mb.as_(
                            e.rec(
                                p("version", u16(VERSION)),
                                p("flags", u16(0)),
                                p("method", e.v("__method")),
                                p("time", u16(DOS_TIME)),
                                p("date", u16(DOS_DATE)),
                                p("crc", e.v("__crc")),
                                p("usize", e.v("__usize")),
                                p("name", e.v("__name")),
                                p("extra", e.list_new(ub)),
                                p("data", e.v("__data")),
                            ),
                            e.lower(local_t),
                        ),
                    ),
                    e.push(
                        e.v("__centrals"),
                        e.mb.as_(
                            e.rec(
                                p("version_made", u16(VERSION_MADE)),
                                p("version", u16(VERSION)),
                                p("flags", u16(0)),
                                p("method", e.v("__method")),
                                p("time", u16(DOS_TIME)),
                                p("date", u16(DOS_DATE)),
                                p("crc", e.v("__crc")),
                                p("csize", wrap_ui(e.fld(e.v("__data"), "len"))),
                                p("usize", e.v("__usize")),
                                p("disk", u16(0)),
                                p("internal_attrs", u16(0)),
                                p("external_attrs", u32(0o100644 << 16)),
                                p("local_offset", wrap_ui(e.v("__offset"))),
                                p("name", e.v("__name")),
                                p("extra", e.list_new(ub)),
                                p("comment", e.list_new(ub)),
                            ),
                            e.lower(central_t),
                        ),
                    ),
                    e.mb.set(
                        e.v("__offset"),
                        e.mb.operator_add(
                            e.v("__offset"),
                            e.mb.operator_add(
                                e.int_of(LOCAL_HEADER),
                                e.mb.operator_add(e.fld(e.v("__name"), "len"), e.fld(e.v("__data"), "len")),
                            ),
                        ),
                    ),
                    e.mb.set(
                        e.v("__cd_size"),
                        e.mb.operator_add(
                            e.v("__cd_size"), e.mb.operator_add(e.int_of(CENTRAL_HEADER), e.fld(e.v("__name"), "len"))
                        ),
                    ),
                ),
            ),
            e.let(
                "__zip",
                e.mb.as_(
                    e.rec(
                        p("locals", e.v("__locals")),
                        p("centrals", e.v("__centrals")),
                        p(
                            "eocd",
                            e.mb.as_(
                                e.rec(
                                    p("disk", u16(0)),
                                    p("cd_disk", u16(0)),
                                    p("entries", wrap_us(e.fld(e.v("__all"), "len"))),
                                    p("total_entries", wrap_us(e.fld(e.v("__all"), "len"))),
                                    p("cd_size", wrap_ui(e.v("__cd_size"))),
                                    p("cd_offset", wrap_ui(e.v("__offset"))),
                                    p("comment", e.list_new(ub)),
                                ),
                                e.lower(eocd_t),
                            ),
                        ),
                    ),
                    e.lower(zip_t),
                ),
            ),
            e.ret(e.call(e.lower(e.fld(e.v("ibd"), "write")), e.tup(e.lower(e.v("codec")), e.s("jar"), e.v("__zip")))),
        ),
        e.fld(e.v("ibd"), "error", "type"),
    )
    L.func(
        top,
        "app_bytes",
        args_t,
        bytes_t,
        e.seq(
            e.let("__out", L.call("text_bytes", e.s(SHEBANG))),
            e.foreach(L.call("jar_bytes", e.v("arg")), "__b", e.push(e.v("__out"), e.v("__b"))),
            e.ret(e.v("__out")),
        ),
        e.fld(e.v("ibd"), "error", "type"),
    )
    L.func(
        top,
        "app",
        args_t,
        e.mb.builtin("types", "app"),
        body(
            e,
            e.let("__bytes", e.list_new(e.mb.types_byte())),
            e.foreach(
                L.call("app_bytes", e.v("arg")),
                "__b",
                e.push(e.v("__bytes"), e.call_m(e.v("__b"), "wrap", e.mb.types_byte())),
            ),
            ret_m(
                e,
                e.call(
                    e.mb.builtin("app"),
                    e.rec(
                        p("executor", L.none(L.str_t())),
                        p("bytes", e.call(e.eval_builtin("bytes_from_list"), e.v("__bytes"))),
                    ),
                ),
            ),
        ),
        e.fld(e.v("ibd"), "error", "type"),
    )


def module(e):
    top = [
        e.let("tm", e.import_local("tm", themodel.FILE)),
        e.let("tmd", e.import_local("tmd", themodel_dynamic.FILE)),
        e.let("ib", e.import_local("ib", inarybay.FILE)),
        e.let("ibd", e.import_local("ibd", inarybay_dynamic.FILE)),
        e.let("crc", e.import_local("crc", crc32.FILE)),
        e.let("d", e.define()),
        e.option_type_let(),
    ]
    L = Lib(e, QUAL, "jvm-jar")
    m = Mirror(e, "zip", big=False)
    head, schemas = iby_mirror.run_multi(m, [("jar", zip_schema)])
    top += head
    top.append(e.let("g", e.call(e.fld(e.v("tmd"), "build"), e.v("zip_m"))))
    top += schemas["jar"]
    top.append(
        e.let("codec", e.call(e.fld(e.v("ibd"), "build"), e.rec(p("schema", e.v("zip_jar_s")), p("graph", e.v("g")))))
    )
    L.record(top, "entry")
    ui = e.mb.builtin("types", "uint")
    L.impl(
        top,
        "entry",
        p("name", L.str_t()),
        p("method", L.int_t()),
        p("crc", ui),
        p("csize", L.int_t()),
        p("usize", L.int_t()),
        p("data", L.ubytes_t()),
    )
    L.record(top, "jar_args")
    L.impl(top, "jar_args", p("main_class", L.str_t()), p("entries", e.list_type(L.T("entry"))))
    _functions(e, top, L, m)
    top.append(e.finish(e.v("d")))
    top.append(
        e.ret(
            e.rec(
                p("entry_type", L.T("entry")),
                p("args_type", L.T("jar_args")),
                p("crc32", e.fld(e.v("crc"), "crc32")),
                *[
                    p(name, e.v(name))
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
