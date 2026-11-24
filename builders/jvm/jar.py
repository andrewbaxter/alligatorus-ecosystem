"""jvm-jar.atz: jar files (zip archives of stored entries) on the dynamic target, and the executable form an app takes.

`jar_bytes({main_class, entries})` -> list(ubyte): a jar holding `META-INF/MANIFEST.MF` (naming `main_class`, a
binary class name: dots between packages) and each entry `{name, data}` (`name` the path in the archive, `data` its
bytes) stored uncompressed. The archive is an inarybay schema with one write-only scope: every local header and its
data in order, then the central directory, then the end record; the offsets and sizes it holds are computed here
from the entries' lengths (an archive is read from its end, which a sequential writer knows only once everything is
measured). CRC-32 (`crc32(bytes)`) is the zip polynomial over a 256-entry table.

`class_path(internal_name)` is the archive path of a class (`a/b/C` -> `a/b/C.class`); `class_entry((internal_name,
bytes))` its entry. `app_bytes({main_class, entries})` -> list(ubyte) is the jar behind a shell line, `#!/bin/sh`
and `exec java -jar "$0" "$@"`: zip readers find the central directory from the end of the file, so the archive is
still a jar, and the file runs as an executable with no separate launcher; `app({main_class, entries})` is the
`builtins.app` of those bytes (no executor)."""

from ..eco_mb import p
from ..model import iby_mirror, inarybay, inarybay_dynamic, themodel, themodel_dynamic
from ..model.iby import Lib
from ..model.iby_mirror import Mirror
from ..target_mb import body, ret_m, set_func

FILE = "jvm-jar.atz"
QUAL = "jvm_jar"
LITTLE = "little"

SHEBANG = '#!/bin/sh\nexec java -jar "$0" "$@"\n'
LOCAL_HEADER = 30
CENTRAL_HEADER = 46
EOCD = 22
# version needed to extract 2.0 (deflate not used, but what every writer says), made by: unix (3) 2.0
VERSION = 20
VERSION_MADE = 0x0314
# 1980-01-01 00:00 in MS-DOS time and date
DOS_TIME = 0
DOS_DATE = 0x21


def u(m, scope, id_, n):
    """A little endian unsigned int of `n` bytes."""
    i = scope.int(id_, LITTLE, False)
    m.connect(scope.serial().fixed_range(f"{id_}_bytes", n).port(), i.input())
    return i.output()


def fields(m, scope, obj, specs, prefix):
    for name, n in specs:
        m.connect(u(m, scope, f"{prefix}_{name}", n), obj.field(name))


def sized_bytes(m, scope, id_, len_bytes):
    """Bytes preceded (not directly: the header's fields are fixed) by a length field: the length port is derived
    from the bytes when writing; yields (length port, bytes port)."""
    ln = u(m, scope, f"{id_}_len", len_bytes)
    b = scope.serial().dynamic_bytes(id_)
    m.connect(ln, b.len())
    return ln, b.output()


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
    fields(m, lel, lo, [("version", 2), ("flags", 2), ("method", 2), ("time", 2), ("date", 2), ("crc", 4)], "local")
    csize = lel.int("local_csize", LITTLE, False)
    m.connect(lel.serial().fixed_range("local_csize_bytes", 4).port(), csize.input())
    usize = lel.int("local_usize", LITTLE, False)
    m.connect(lel.serial().fixed_range("local_usize_bytes", 4).port(), usize.input())
    name_len = u(m, lel, "local_name_len", 2)
    extra_len = u(m, lel, "local_extra_len", 2)
    name = lel.serial().dynamic_bytes("local_name")
    m.connect(name_len, name.len())
    m.connect(name.output(), lo.field("name"))
    extra = lel.serial().dynamic_bytes("local_extra")
    m.connect(extra_len, extra.len())
    m.connect(extra.output(), lo.field("extra"))
    data = lel.serial().dynamic_bytes("local_data")
    # both sizes are the data's length (stored entries), derived when writing
    m.connect(csize.output(), data.len())
    m.connect(usize.output(), data.len())
    m.connect(data.output(), lo.field("data"))
    m.connect(locals_.output(), obj.field("locals"))
    # the central directory, counted by the end record's entry count (derived from the list when writing)
    centrals, cel = scope.serial().dynamic_array("centrals")
    co = cel.object("central_obj", "Central")
    cel.rust_root(co.output())
    cel.const_("central_sig", cel.serial().fixed_range("central_sig_bytes", 4).port(), b"PK\x01\x02")
    fields(
        m,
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
    c_name_len = u(m, cel, "central_name_len", 2)
    c_extra_len = u(m, cel, "central_extra_len", 2)
    c_comment_len = u(m, cel, "central_comment_len", 2)
    fields(m, cel, co, [("disk", 2), ("internal_attrs", 2), ("external_attrs", 4), ("local_offset", 4)], "central")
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
    fields(m, scope, eo, [("disk", 2), ("cd_disk", 2)], "eocd")
    entries = u(m, scope, "eocd_entries", 2)
    m.connect(entries, centrals.len())
    m.connect(entries, eo.field("entries"))
    fields(m, scope, eo, [("total_entries", 2), ("cd_size", 4), ("cd_offset", 4)], "eocd")
    _, comment = sized_bytes(m, scope, "eocd_comment", 2)
    m.connect(comment, eo.field("comment"))
    m.connect(eo.output(), obj.field("eocd"))


def _n(e, x, t_):
    return e.mb.as_(e.n(x), t_)


def _functions(e, top, L, m):
    ub, us, ui, int_t, long_t = (
        L.ubyte_t(),
        e.mb.builtin("types", "ushort"),
        e.mb.builtin("types", "uint"),
        L.int_t(),
        L.long_t(),
    )
    bytes_t = L.ubytes_t()
    ty = lambda name: e.call_m(e.v("g"), "type", m.h(name))  # noqa: E731
    n = lambda x: _n(e, x, long_t)  # noqa: E731
    # the CRC-32 table, 256 longs, made once (module level)
    top.append(e.let("crc_table", e.list_new(long_t)))
    top.append(
        L.for_range(
            "__ct",
            "__i",
            e.int_of(256),
            e.let("__c", e.call_m(e.v("__i"), "wrap", long_t)),
            L.for_range(
                "__cb",
                "__k",
                e.int_of(8),
                e.mb.set(
                    e.v("__c"),
                    e.if_else(
                        e.eq(e.mb.operator_and(e.v("__c"), n(1)), n(0)),
                        e.mb.operator_ushr(e.v("__c"), n(1)),
                        e.mb.operator_xor(e.mb.operator_ushr(e.v("__c"), n(1)), n(0xEDB88320)),
                    ),
                ),
            ),
            e.push(e.v("crc_table"), e.v("__c")),
        )
    )
    set_func(
        e,
        top,
        QUAL,
        "crc32",
        bytes_t,
        ui,
        e.seq(
            e.let("__c", n(0xFFFFFFFF)),
            e.foreach(
                e.v("arg"),
                "__b",
                e.mb.set(
                    e.v("__c"),
                    e.mb.operator_xor(
                        e.mb.operator_ushr(e.v("__c"), n(8)),
                        e.call_m(
                            e.lower(e.v("crc_table")),
                            "get",
                            e.call_m(
                                e.mb.operator_and(
                                    e.mb.operator_xor(e.v("__c"), e.call_m(e.v("__b"), "wrap", long_t)), n(0xFF)
                                ),
                                "wrap",
                                int_t,
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(e.call_m(e.mb.operator_xor(e.v("__c"), n(0xFFFFFFFF)), "wrap", ui)),
        ),
    )
    # text as bytes (archive names and the manifest are ASCII; UTF-8 for anything else is what zip readers assume)
    set_func(
        e,
        top,
        QUAL,
        "text_bytes",
        L.str_t(),
        bytes_t,
        e.seq(
            e.let("__out", e.list_new(ub)),
            e.foreach(
                e.call(e.eval_builtin("bytes_to_list"), e.call(e.mb.eval_str_utf8(), e.v("arg"))),
                "__b",
                e.push(e.v("__out"), e.call_m(e.v("__b"), "wrap", ub)),
            ),
            e.ret(e.v("__out")),
        ),
    )
    set_func(e, top, QUAL, "class_path", L.str_t(), L.str_t(), e.seq(e.ret(e.cat(e.v("arg"), e.s(".class")))))
    entry_t = L.T("entry")
    set_func(
        e,
        top,
        QUAL,
        "class_entry",
        e.tup(L.str_t(), bytes_t),
        entry_t,
        e.seq(e.ret(L.mk("entry", p("name", L.call("class_path", L.argn(0))), p("data", L.argn(1))))),
    )
    local_t, central_t, eocd_t, zip_t = ty("Local"), ty("Central"), ty("Eocd"), ty("Zip")
    u16 = lambda x: _n(e, x, us)  # noqa: E731
    u32 = lambda x: _n(e, x, ui)  # noqa: E731
    wrap_ui = lambda x: e.call_m(x, "wrap", ui)  # noqa: E731
    wrap_us = lambda x: e.call_m(x, "wrap", us)  # noqa: E731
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
            e.push(
                e.v("__all"),
                L.mk(
                    "entry",
                    p("name", e.s("META-INF/MANIFEST.MF")),
                    p(
                        "data",
                        L.call(
                            "text_bytes",
                            e.cat(
                                e.s("Manifest-Version: 1.0\r\nMain-Class: "),
                                e.fld(e.v("arg"), "main_class"),
                                e.s("\r\nCreated-By: alligatorus jvm-jar\r\n\r\n"),
                            ),
                        ),
                    ),
                ),
            ),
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
                    e.let("__crc", L.call("crc32", e.v("__data"))),
                    e.push(
                        e.v("__locals"),
                        e.mb.as_(
                            e.rec(
                                p("version", u16(VERSION)),
                                p("flags", u16(0)),
                                p("method", u16(0)),
                                p("time", u16(DOS_TIME)),
                                p("date", u16(DOS_DATE)),
                                p("crc", e.v("__crc")),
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
                                p("method", u16(0)),
                                p("time", u16(DOS_TIME)),
                                p("date", u16(DOS_DATE)),
                                p("crc", e.v("__crc")),
                                p("csize", wrap_ui(e.fld(e.v("__data"), "len"))),
                                p("usize", wrap_ui(e.fld(e.v("__data"), "len"))),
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
        e.let("d", e.define()),
        e.option_type_let(),
    ]
    L = Lib(e, QUAL, "jvm-jar")
    m = Mirror(e, "zip")
    head, schemas = iby_mirror.run_multi(m, [("jar", zip_schema)])
    top += head
    top.append(e.let("g", e.call(e.fld(e.v("tmd"), "build"), e.v("zip_m"))))
    top += schemas["jar"]
    top.append(
        e.let("codec", e.call(e.fld(e.v("ibd"), "build"), e.rec(p("schema", e.v("zip_jar_s")), p("graph", e.v("g")))))
    )
    L.record(top, "entry")
    L.impl(top, "entry", p("name", L.str_t()), p("data", L.ubytes_t()))
    L.record(top, "jar_args")
    L.impl(top, "jar_args", p("main_class", L.str_t()), p("entries", e.list_type(L.T("entry"))))
    _functions(e, top, L, m)
    top.append(e.finish(e.v("d")))
    top.append(
        e.ret(
            e.rec(
                p("entry_type", L.T("entry")),
                p("args_type", L.T("jar_args")),
                *[
                    p(name, e.v(name))
                    for name in ["crc32", "text_bytes", "class_path", "class_entry", "jar_bytes", "app_bytes", "app"]
                ],
            )
        )
    )
    return top
