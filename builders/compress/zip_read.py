"""zip_read.atz: zip archives (jars) read on the dynamic target from their central directory.

`entries(bytes)` -> map(str, entry) (`list(ubyte)` in; the map in central directory order) finds the end of central
directory record from the end of the archive (scanning back over a comment of any length the record admits), reads
the central directory and yields each entry by its name: `entry {name, method, flags, crc: uint, csize, usize,
local_offset, extra_len, comment_len}` (the sizes and the offset of its local header as the directory states
them). `entry_raw((bytes, entry))` -> bytes is an entry's data as stored in the archive (its local header's own
name and extra lengths locate the data; a writer re-emits it with the entry's `method`, `crc`, `csize` and `usize`
without inflating). `entry_bytes((bytes, entry))` -> bytes is its data decoded: method 0 as it is, method 8 through
inflate.atz, checked against `usize` and the CRC-32 (crc32.atz).

All throw `error.type` (`{kind, offset}`, `error.text`, `error.kind_name`, `error.kind_type` as inflate.atz has
them): `truncated` (the archive ends before a structure or an offset points past it), `no_end_record`, `zip64`
(a ZIP64 marker, locator or sentinel size: not supported), `split` (a multi-disk archive), `signature` (a header
without its signature), `encrypted` (general purpose flag bit 0), `method {method}` (not 0 or 8), `size` (the
decoded data is not `usize` long, or a size beyond 2^31 - 1), `crc {expected, found}`, `name` (an entry name that
is not UTF-8, or one the directory holds twice) and `inflate {error}` (inflate.atz's error for a deflated entry).
No data descriptors are read: the central directory holds every size and CRC."""

from . import crc32, errors, inflate
from ..source_builder import entry
from ..model.inarybay_shorthands import Library
from ..target_builder import body, integer_constant, return_method

FILE = "zip_read.atz"
QUAL = "zip_read"

EOCD_SIG = 0x06054B50
ZIP64_LOCATOR_SIG = 0x07064B50
CENTRAL_SIG = 0x02014B50
LOCAL_SIG = 0x04034B50
EOCD = 22
CENTRAL_HEADER = 46
LOCAL_HEADER = 30
MAX_COMMENT = 0xFFFF
METHOD_STORED = 0
METHOD_DEFLATE = 8
FUNCTIONS = ["kind_name", "error_text", "u16", "u32", "size", "name_at", "entries", "entry_raw", "entry_bytes"]
ENTRY_FIELDS = ["method", "flags", "csize", "usize", "local_offset", "extra_len", "comment_len"]


def module(builder):
    top = [
        builder.let("inf", builder.import_local("inf", inflate.FILE)),
        builder.let("crc", builder.import_local("crc", crc32.FILE)),
        builder.let("definer", builder.define()),
        builder.option_type_let(),
    ]
    L = Library(builder, QUAL, "zip_read")
    ui = lambda: builder.module_builder.builtin("types", "uint")  # noqa: E731
    kinds = {
        "truncated": [],
        "no_end_record": [],
        "zip64": [],
        "split": [],
        "signature": [],
        "encrypted": [],
        "method": [("method", L.int_type())],
        "size": [],
        "crc": [("expected", ui()), ("found", ui())],
        "name": [],
        "inflate": [("error", builder.field(builder.use("inf"), "error", "type"))],
    }
    errors.declare(builder, L, top, kinds)
    L.record(top, "entry")
    L.implement(
        top,
        "entry",
        entry("name", L.string_type()),
        entry("crc", ui()),
        *[entry(name, L.int_type()) for name in ENTRY_FIELDS],
    )
    for name in FUNCTIONS:
        L.declare(top, name)
    _functions(builder, L, top, ui)
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(
                entry("entry_type", L.record_type("entry")),
                entry("entries", builder.use("entries")),
                entry("entry_raw", builder.use("entry_raw")),
                entry("entry_bytes", builder.use("entry_bytes")),
                entry("error", errors.export(builder, L)),
            )
        )
    )
    return top


def _functions(builder, L, top, ui):
    I = builder.int_of  # noqa: E741
    o = builder.module_builder
    int_t, long_t = L.int_type(), L.long_type()
    bytes_t = L.ubytes_type()
    a = L.argument_element
    n = lambda x: integer_constant(builder, x, L.long_type)  # noqa: E731
    k = builder.use("__k")
    texts = {
        "truncated": [builder.string("the archive ends before a structure, or an offset points past its end")],
        "no_end_record": [builder.string("no end of central directory record")],
        "zip64": [builder.string("a ZIP64 archive (not supported)")],
        "split": [builder.string("a multi-disk archive (not supported)")],
        "signature": [builder.string("a header has no signature")],
        "encrypted": [builder.string("an encrypted entry (not supported)")],
        "method": [
            builder.string("compression method "),
            builder.to_string(builder.field(k, "method")),
            builder.string(" (not supported)"),
        ],
        "size": [builder.string("an entry's data is not the size the directory states, or a size beyond 2^31 - 1")],
        "crc": [
            builder.string("CRC-32 mismatch: the directory states "),
            builder.to_string(builder.field(k, "expected")),
            builder.string(", the data has "),
            builder.to_string(builder.field(k, "found")),
        ],
        "name": [builder.string("an entry name that is not UTF-8, or one the directory holds twice")],
        "inflate": [
            builder.string("inflate: "),
            builder.call(builder.lower(builder.field(builder.use("inf"), "error", "text")), builder.field(k, "error")),
        ],
    }
    errors.functions(builder, L, top, texts)
    fail = lambda kind, offset, **fields: errors.throw(builder, L, kind, offset, **fields)  # noqa: E731
    err_t = L.record_type("err")
    byte = lambda bytes_, i: builder.call_method(L.get(bytes_, i), "wrap", int_t)  # noqa: E731
    at = lambda bytes_, off, i: byte(bytes_, o.operator_add(off, I(i)))  # noqa: E731
    # u16((bytes, offset)), u32((bytes, offset)): little-endian fields (the latter a long: the fields are unsigned)
    L.define_function(
        top,
        "u16",
        builder.tuple(bytes_t, int_t),
        int_t,
        builder.sequence(
            builder.if_only(o.operator_gt(o.operator_add(a(1), I(2)), L.length(a(0))), fail("truncated", a(1))),
            builder.return_(o.operator_or(at(a(0), a(1), 0), o.operator_shl(at(a(0), a(1), 1), I(8)))),
        ),
        err_t,
    )
    L.define_function(
        top,
        "u32",
        builder.tuple(bytes_t, int_t),
        long_t,
        builder.sequence(
            builder.if_only(o.operator_gt(o.operator_add(a(1), I(4)), L.length(a(0))), fail("truncated", a(1))),
            builder.let("__v", n(0)),
            *[
                o.set(
                    builder.use("__v"),
                    o.operator_or(
                        builder.use("__v"),
                        o.operator_shl(builder.call_method(at(a(0), a(1), i), "wrap", long_t), n(8 * i)),
                    ),
                )
                for i in range(4)
            ],
            builder.return_(builder.use("__v")),
        ),
        err_t,
    )
    u16 = lambda bytes_, off: L.call("u16", bytes_, off)  # noqa: E731
    u32 = lambda bytes_, off: L.call("u32", bytes_, off)  # noqa: E731
    # size((value, offset)): a 32-bit size or offset field as an int: the ZIP64 sentinel and anything 2^31 or more
    # (which no list here holds) are errors
    L.define_function(
        top,
        "size",
        builder.tuple(long_t, int_t),
        int_t,
        builder.sequence(
            builder.if_only(builder.equal(a(0), n(0xFFFFFFFF)), fail("zip64", a(1))),
            builder.if_only(o.operator_ge(a(0), n(2**31)), fail("size", a(1))),
            builder.return_(builder.call_method(a(0), "wrap", int_t)),
        ),
        err_t,
    )
    size = lambda value, off: L.call("size", value, off)  # noqa: E731
    # name_at((bytes, offset, len)): the UTF-8 name of `len` bytes at `offset`
    L.define_function(
        top,
        "name_at",
        builder.tuple(bytes_t, int_t, int_t),
        L.string_type(),
        builder.sequence(
            builder.if_only(o.operator_gt(o.operator_add(a(1), a(2)), L.length(a(0))), fail("truncated", a(1))),
            builder.let("__raw", L.new_list(builder.module_builder.types_byte())),
            L.for_range(
                "__nm",
                "__i",
                a(2),
                builder.push(
                    builder.use("__raw"),
                    builder.call_method(
                        L.get(a(0), o.operator_add(a(1), builder.use("__i"))),
                        "wrap",
                        builder.module_builder.types_byte(),
                    ),
                ),
            ),
            builder.return_(
                builder.match_of(
                    builder.call(builder.eval_builtin("str_from_utf8"), builder.use("__raw")),
                    "__s",
                    None,
                    entry("some", builder.use("__s")),
                    entry("none", fail("name", a(1))),
                )
            ),
        ),
        err_t,
    )
    # entries(bytes): the end record (scanning back over a comment), then the central directory
    z = builder.use("arg")
    eocd = builder.use("__eocd")
    L.define_function(
        top,
        "entries",
        bytes_t,
        builder.map_type(L.string_type(), L.record_type("entry")),
        body(
            builder,
            builder.let("__len", L.length(z)),
            builder.if_only(o.operator_lt(builder.use("__len"), I(EOCD)), fail("no_end_record", I(0))),
            builder.let("__eocd", I(-1)),
            builder.let("__i", o.operator_sub(builder.use("__len"), I(EOCD))),
            builder.let("__low", o.operator_sub(builder.use("__i"), I(MAX_COMMENT))),
            builder.if_only(o.operator_lt(builder.use("__low"), I(0)), o.set(builder.use("__low"), I(0))),
            L.while_(
                "__scan",
                L.and_(o.operator_lt(eocd, I(0)), o.operator_ge(builder.use("__i"), builder.use("__low"))),
                builder.if_only(
                    L.and_(
                        builder.equal(u32(z, builder.use("__i")), n(EOCD_SIG)),
                        builder.equal(
                            u16(z, o.operator_add(builder.use("__i"), I(20))),
                            o.operator_sub(o.operator_sub(builder.use("__len"), builder.use("__i")), I(EOCD)),
                        ),
                    ),
                    o.set(eocd, builder.use("__i")),
                ),
                o.set(builder.use("__i"), o.operator_sub(builder.use("__i"), I(1))),
            ),
            builder.if_only(o.operator_lt(eocd, I(0)), fail("no_end_record", I(0))),
            builder.if_only(
                L.and_(
                    o.operator_ge(eocd, I(20)), builder.equal(u32(z, o.operator_sub(eocd, I(20))), n(ZIP64_LOCATOR_SIG))
                ),
                fail("zip64", o.operator_sub(eocd, I(20))),
            ),
            builder.if_only(
                L.or_(
                    builder.not_(builder.equal(u16(z, o.operator_add(eocd, I(4))), I(0))),
                    builder.not_(builder.equal(u16(z, o.operator_add(eocd, I(6))), I(0))),
                ),
                fail("split", eocd),
            ),
            builder.let("__count", u16(z, o.operator_add(eocd, I(8)))),
            builder.if_only(
                L.or_(
                    builder.equal(builder.use("__count"), I(0xFFFF)),
                    builder.not_(builder.equal(builder.use("__count"), u16(z, o.operator_add(eocd, I(10))))),
                ),
                fail("zip64", eocd),
            ),
            builder.let("__cd_size", size(u32(z, o.operator_add(eocd, I(12))), eocd)),
            builder.let("__position", size(u32(z, o.operator_add(eocd, I(16))), eocd)),
            builder.let("__out", builder.map_new(L.string_type(), L.body_record_type("entry"))),
            L.for_range(
                "__cd",
                "__n",
                builder.use("__count"),
                builder.let("__h", builder.use("__position")),
                builder.if_only(
                    o.operator_gt(o.operator_add(builder.use("__h"), I(CENTRAL_HEADER)), builder.use("__len")),
                    fail("truncated", builder.use("__h")),
                ),
                builder.if_only(
                    builder.not_(builder.equal(u32(z, builder.use("__h")), n(CENTRAL_SIG))),
                    fail("signature", builder.use("__h")),
                ),
                builder.let("__name_len", u16(z, o.operator_add(builder.use("__h"), I(28)))),
                builder.let("__extra_len", u16(z, o.operator_add(builder.use("__h"), I(30)))),
                builder.let("__comment_len", u16(z, o.operator_add(builder.use("__h"), I(32)))),
                builder.let(
                    "__name",
                    L.call(
                        "name_at", z, o.operator_add(builder.use("__h"), I(CENTRAL_HEADER)), builder.use("__name_len")
                    ),
                ),
                builder.if_only(
                    builder.call_method(builder.use("__out"), "has", builder.use("__name")),
                    fail("name", builder.use("__h")),
                ),
                builder.call_method(
                    builder.use("__out"),
                    "put",
                    builder.tuple(
                        builder.use("__name"),
                        L.make(
                            "entry",
                            entry("name", builder.use("__name")),
                            entry("method", u16(z, o.operator_add(builder.use("__h"), I(10)))),
                            entry("flags", u16(z, o.operator_add(builder.use("__h"), I(8)))),
                            entry(
                                "crc",
                                builder.call_method(u32(z, o.operator_add(builder.use("__h"), I(16))), "wrap", ui()),
                            ),
                            entry("csize", size(u32(z, o.operator_add(builder.use("__h"), I(20))), builder.use("__h"))),
                            entry("usize", size(u32(z, o.operator_add(builder.use("__h"), I(24))), builder.use("__h"))),
                            entry(
                                "local_offset",
                                size(u32(z, o.operator_add(builder.use("__h"), I(42))), builder.use("__h")),
                            ),
                            entry("extra_len", builder.use("__extra_len")),
                            entry("comment_len", builder.use("__comment_len")),
                        ),
                    ),
                ),
                o.set(
                    builder.use("__position"),
                    o.operator_add(
                        o.operator_add(builder.use("__h"), I(CENTRAL_HEADER)),
                        o.operator_add(
                            builder.use("__name_len"),
                            o.operator_add(builder.use("__extra_len"), builder.use("__comment_len")),
                        ),
                    ),
                ),
            ),
            return_method(builder, builder.use("__out")),
        ),
        err_t,
    )
    # entry_raw((bytes, entry)): the data as stored, after the local header's own name and extra fields
    z, en = a(0), a(1)
    lo = builder.use("__lo")
    L.define_function(
        top,
        "entry_raw",
        builder.tuple(bytes_t, L.record_type("entry")),
        bytes_t,
        builder.sequence(
            builder.let("__lo", builder.field(en, "local_offset")),
            builder.if_only(
                builder.not_(builder.equal(o.operator_and(builder.field(en, "flags"), I(1)), I(0))),
                fail("encrypted", lo),
            ),
            builder.if_only(o.operator_gt(o.operator_add(lo, I(LOCAL_HEADER)), L.length(z)), fail("truncated", lo)),
            builder.if_only(builder.not_(builder.equal(u32(z, lo), n(LOCAL_SIG))), fail("signature", lo)),
            builder.let(
                "__data",
                o.operator_add(
                    o.operator_add(lo, I(LOCAL_HEADER)),
                    o.operator_add(u16(z, o.operator_add(lo, I(26))), u16(z, o.operator_add(lo, I(28)))),
                ),
            ),
            builder.if_only(
                o.operator_gt(o.operator_add(builder.use("__data"), builder.field(en, "csize")), L.length(z)),
                fail("truncated", builder.use("__data")),
            ),
            builder.let("__out", L.new_list(L.ubyte_type())),
            L.for_range(
                "__raw",
                "__i",
                builder.field(en, "csize"),
                builder.push(builder.use("__out"), L.get(z, o.operator_add(builder.use("__data"), builder.use("__i")))),
            ),
            builder.return_(builder.use("__out")),
        ),
        err_t,
    )
    # entry_bytes((bytes, entry)): the data decoded by its method, its size and CRC-32 checked
    L.define_function(
        top,
        "entry_bytes",
        builder.tuple(bytes_t, L.record_type("entry")),
        bytes_t,
        builder.sequence(
            builder.let("__raw", L.call("entry_raw", z, en)),
            builder.let(
                "__data",
                builder.if_else(
                    builder.equal(builder.field(en, "method"), I(METHOD_STORED)),
                    builder.use("__raw"),
                    builder.if_else(
                        builder.equal(builder.field(en, "method"), I(METHOD_DEFLATE)),
                        builder.module_builder.try_catch_finally(
                            builder.call(
                                builder.lower(builder.field(builder.use("inf"), "inflate")), builder.use("__raw")
                            ),
                            (
                                "__ie",
                                builder.lower(builder.field(builder.use("inf"), "error", "type")),
                                fail("inflate", builder.field(en, "local_offset"), error=builder.use("__ie")),
                            ),
                            None,
                        ),
                        fail("method", builder.field(en, "local_offset"), method=builder.field(en, "method")),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.equal(L.length(builder.use("__data")), builder.field(en, "usize"))),
                fail("size", builder.field(en, "local_offset")),
            ),
            builder.let(
                "__found",
                builder.call(builder.lower(builder.field(builder.use("crc"), "crc32")), builder.use("__data")),
            ),
            builder.if_only(
                builder.not_(builder.equal(builder.use("__found"), builder.field(en, "crc"))),
                fail(
                    "crc",
                    builder.field(en, "local_offset"),
                    expected=builder.field(en, "crc"),
                    found=builder.use("__found"),
                ),
            ),
            builder.return_(builder.use("__data")),
        ),
        err_t,
    )
