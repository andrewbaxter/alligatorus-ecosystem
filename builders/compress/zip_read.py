"""zip-read.atz: zip archives (jars) read on the dynamic target from their central directory.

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
from ..eco_mb import p
from ..model.iby import Lib
from ..target_mb import body, int_const, ret_m

FILE = "zip-read.atz"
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


def module(e):
    top = [
        e.let("inf", e.import_local("inf", inflate.FILE)),
        e.let("crc", e.import_local("crc", crc32.FILE)),
        e.let("d", e.define()),
        e.option_type_let(),
    ]
    L = Lib(e, QUAL, "zip-read")
    ui = lambda: e.mb.builtin("types", "uint")  # noqa: E731
    kinds = {
        "truncated": [],
        "no_end_record": [],
        "zip64": [],
        "split": [],
        "signature": [],
        "encrypted": [],
        "method": [("method", L.int_t())],
        "size": [],
        "crc": [("expected", ui()), ("found", ui())],
        "name": [],
        "inflate": [("error", e.fld(e.v("inf"), "error", "type"))],
    }
    errors.declare(e, L, top, kinds)
    L.record(top, "entry")
    L.impl(top, "entry", p("name", L.str_t()), p("crc", ui()), *[p(name, L.int_t()) for name in ENTRY_FIELDS])
    for name in FUNCTIONS:
        L.declare(top, name)
    _functions(e, L, top, ui)
    top.append(e.finish(e.v("d")))
    top.append(
        e.ret(
            e.rec(
                p("entry_type", L.T("entry")),
                p("entries", e.v("entries")),
                p("entry_raw", e.v("entry_raw")),
                p("entry_bytes", e.v("entry_bytes")),
                p("error", errors.export(e, L)),
            )
        )
    )
    return top


def _functions(e, L, top, ui):
    I = e.int_of  # noqa: E741
    o = e.mb
    int_t, long_t = L.int_t(), L.long_t()
    bytes_t = L.ubytes_t()
    a = L.argn
    n = lambda x: int_const(e, x, L.long_t)  # noqa: E731
    k = e.v("__k")
    texts = {
        "truncated": [e.s("the archive ends before a structure, or an offset points past its end")],
        "no_end_record": [e.s("no end of central directory record")],
        "zip64": [e.s("a ZIP64 archive (not supported)")],
        "split": [e.s("a multi-disk archive (not supported)")],
        "signature": [e.s("a header has no signature")],
        "encrypted": [e.s("an encrypted entry (not supported)")],
        "method": [e.s("compression method "), e.to_str(e.fld(k, "method")), e.s(" (not supported)")],
        "size": [e.s("an entry's data is not the size the directory states, or a size beyond 2^31 - 1")],
        "crc": [
            e.s("CRC-32 mismatch: the directory states "),
            e.to_str(e.fld(k, "expected")),
            e.s(", the data has "),
            e.to_str(e.fld(k, "found")),
        ],
        "name": [e.s("an entry name that is not UTF-8, or one the directory holds twice")],
        "inflate": [e.s("inflate: "), e.call(e.lower(e.fld(e.v("inf"), "error", "text")), e.fld(k, "error"))],
    }
    errors.functions(e, L, top, texts)
    fail = lambda kind, offset, **fields: errors.throw(e, L, kind, offset, **fields)  # noqa: E731
    err_t = L.T("err")
    byte = lambda bytes_, i: e.call_m(L.get(bytes_, i), "wrap", int_t)  # noqa: E731
    at = lambda bytes_, off, i: byte(bytes_, o.operator_add(off, I(i)))  # noqa: E731
    # u16((bytes, offset)), u32((bytes, offset)): little-endian fields (the latter a long: the fields are unsigned)
    L.func(
        top,
        "u16",
        e.tup(bytes_t, int_t),
        int_t,
        e.seq(
            e.if_only(o.operator_gt(o.operator_add(a(1), I(2)), L.length(a(0))), fail("truncated", a(1))),
            e.ret(o.operator_or(at(a(0), a(1), 0), o.operator_shl(at(a(0), a(1), 1), I(8)))),
        ),
        err_t,
    )
    L.func(
        top,
        "u32",
        e.tup(bytes_t, int_t),
        long_t,
        e.seq(
            e.if_only(o.operator_gt(o.operator_add(a(1), I(4)), L.length(a(0))), fail("truncated", a(1))),
            e.let("__v", n(0)),
            *[
                o.set(
                    e.v("__v"),
                    o.operator_or(e.v("__v"), o.operator_shl(e.call_m(at(a(0), a(1), i), "wrap", long_t), n(8 * i))),
                )
                for i in range(4)
            ],
            e.ret(e.v("__v")),
        ),
        err_t,
    )
    u16 = lambda bytes_, off: L.call("u16", bytes_, off)  # noqa: E731
    u32 = lambda bytes_, off: L.call("u32", bytes_, off)  # noqa: E731
    # size((value, offset)): a 32-bit size or offset field as an int: the ZIP64 sentinel and anything 2^31 or more
    # (which no list here holds) are errors
    L.func(
        top,
        "size",
        e.tup(long_t, int_t),
        int_t,
        e.seq(
            e.if_only(e.eq(a(0), n(0xFFFFFFFF)), fail("zip64", a(1))),
            e.if_only(o.operator_ge(a(0), n(2**31)), fail("size", a(1))),
            e.ret(e.call_m(a(0), "wrap", int_t)),
        ),
        err_t,
    )
    size = lambda value, off: L.call("size", value, off)  # noqa: E731
    # name_at((bytes, offset, len)): the UTF-8 name of `len` bytes at `offset`
    L.func(
        top,
        "name_at",
        e.tup(bytes_t, int_t, int_t),
        L.str_t(),
        e.seq(
            e.if_only(o.operator_gt(o.operator_add(a(1), a(2)), L.length(a(0))), fail("truncated", a(1))),
            e.let("__raw", L.new_list(e.mb.types_byte())),
            L.for_range(
                "__nm",
                "__i",
                a(2),
                e.push(
                    e.v("__raw"), e.call_m(L.get(a(0), o.operator_add(a(1), e.v("__i"))), "wrap", e.mb.types_byte())
                ),
            ),
            e.ret(
                e.match_of(
                    e.call(e.eval_builtin("str_from_utf8"), e.v("__raw")),
                    "__s",
                    None,
                    p("some", e.v("__s")),
                    p("none", fail("name", a(1))),
                )
            ),
        ),
        err_t,
    )
    # entries(bytes): the end record (scanning back over a comment), then the central directory
    z = e.v("arg")
    eocd = e.v("__eocd")
    L.func(
        top,
        "entries",
        bytes_t,
        e.map_type(L.str_t(), L.T("entry")),
        body(
            e,
            e.let("__len", L.length(z)),
            e.if_only(o.operator_lt(e.v("__len"), I(EOCD)), fail("no_end_record", I(0))),
            e.let("__eocd", I(-1)),
            e.let("__i", o.operator_sub(e.v("__len"), I(EOCD))),
            e.let("__low", o.operator_sub(e.v("__i"), I(MAX_COMMENT))),
            e.if_only(o.operator_lt(e.v("__low"), I(0)), o.set(e.v("__low"), I(0))),
            L.while_(
                "__scan",
                L.and_(o.operator_lt(eocd, I(0)), o.operator_ge(e.v("__i"), e.v("__low"))),
                e.if_only(
                    L.and_(
                        e.eq(u32(z, e.v("__i")), n(EOCD_SIG)),
                        e.eq(
                            u16(z, o.operator_add(e.v("__i"), I(20))),
                            o.operator_sub(o.operator_sub(e.v("__len"), e.v("__i")), I(EOCD)),
                        ),
                    ),
                    o.set(eocd, e.v("__i")),
                ),
                o.set(e.v("__i"), o.operator_sub(e.v("__i"), I(1))),
            ),
            e.if_only(o.operator_lt(eocd, I(0)), fail("no_end_record", I(0))),
            e.if_only(
                L.and_(o.operator_ge(eocd, I(20)), e.eq(u32(z, o.operator_sub(eocd, I(20))), n(ZIP64_LOCATOR_SIG))),
                fail("zip64", o.operator_sub(eocd, I(20))),
            ),
            e.if_only(
                L.or_(
                    e.not_(e.eq(u16(z, o.operator_add(eocd, I(4))), I(0))),
                    e.not_(e.eq(u16(z, o.operator_add(eocd, I(6))), I(0))),
                ),
                fail("split", eocd),
            ),
            e.let("__count", u16(z, o.operator_add(eocd, I(8)))),
            e.if_only(
                L.or_(
                    e.eq(e.v("__count"), I(0xFFFF)),
                    e.not_(e.eq(e.v("__count"), u16(z, o.operator_add(eocd, I(10))))),
                ),
                fail("zip64", eocd),
            ),
            e.let("__cd_size", size(u32(z, o.operator_add(eocd, I(12))), eocd)),
            e.let("__pos", size(u32(z, o.operator_add(eocd, I(16))), eocd)),
            e.let("__out", e.map_new(L.str_t(), L.rt("entry"))),
            L.for_range(
                "__cd",
                "__n",
                e.v("__count"),
                e.let("__h", e.v("__pos")),
                e.if_only(
                    o.operator_gt(o.operator_add(e.v("__h"), I(CENTRAL_HEADER)), e.v("__len")),
                    fail("truncated", e.v("__h")),
                ),
                e.if_only(e.not_(e.eq(u32(z, e.v("__h")), n(CENTRAL_SIG))), fail("signature", e.v("__h"))),
                e.let("__name_len", u16(z, o.operator_add(e.v("__h"), I(28)))),
                e.let("__extra_len", u16(z, o.operator_add(e.v("__h"), I(30)))),
                e.let("__comment_len", u16(z, o.operator_add(e.v("__h"), I(32)))),
                e.let("__name", L.call("name_at", z, o.operator_add(e.v("__h"), I(CENTRAL_HEADER)), e.v("__name_len"))),
                e.if_only(e.call_m(e.v("__out"), "has", e.v("__name")), fail("name", e.v("__h"))),
                e.call_m(
                    e.v("__out"),
                    "put",
                    e.tup(
                        e.v("__name"),
                        L.mk(
                            "entry",
                            p("name", e.v("__name")),
                            p("method", u16(z, o.operator_add(e.v("__h"), I(10)))),
                            p("flags", u16(z, o.operator_add(e.v("__h"), I(8)))),
                            p("crc", e.call_m(u32(z, o.operator_add(e.v("__h"), I(16))), "wrap", ui())),
                            p("csize", size(u32(z, o.operator_add(e.v("__h"), I(20))), e.v("__h"))),
                            p("usize", size(u32(z, o.operator_add(e.v("__h"), I(24))), e.v("__h"))),
                            p("local_offset", size(u32(z, o.operator_add(e.v("__h"), I(42))), e.v("__h"))),
                            p("extra_len", e.v("__extra_len")),
                            p("comment_len", e.v("__comment_len")),
                        ),
                    ),
                ),
                o.set(
                    e.v("__pos"),
                    o.operator_add(
                        o.operator_add(e.v("__h"), I(CENTRAL_HEADER)),
                        o.operator_add(e.v("__name_len"), o.operator_add(e.v("__extra_len"), e.v("__comment_len"))),
                    ),
                ),
            ),
            ret_m(e, e.v("__out")),
        ),
        err_t,
    )
    # entry_raw((bytes, entry)): the data as stored, after the local header's own name and extra fields
    z, en = a(0), a(1)
    lo = e.v("__lo")
    L.func(
        top,
        "entry_raw",
        e.tup(bytes_t, L.T("entry")),
        bytes_t,
        e.seq(
            e.let("__lo", e.fld(en, "local_offset")),
            e.if_only(e.not_(e.eq(o.operator_and(e.fld(en, "flags"), I(1)), I(0))), fail("encrypted", lo)),
            e.if_only(o.operator_gt(o.operator_add(lo, I(LOCAL_HEADER)), L.length(z)), fail("truncated", lo)),
            e.if_only(e.not_(e.eq(u32(z, lo), n(LOCAL_SIG))), fail("signature", lo)),
            e.let(
                "__data",
                o.operator_add(
                    o.operator_add(lo, I(LOCAL_HEADER)),
                    o.operator_add(u16(z, o.operator_add(lo, I(26))), u16(z, o.operator_add(lo, I(28)))),
                ),
            ),
            e.if_only(
                o.operator_gt(o.operator_add(e.v("__data"), e.fld(en, "csize")), L.length(z)),
                fail("truncated", e.v("__data")),
            ),
            e.let("__out", L.new_list(L.ubyte_t())),
            L.for_range(
                "__raw",
                "__i",
                e.fld(en, "csize"),
                e.push(e.v("__out"), L.get(z, o.operator_add(e.v("__data"), e.v("__i")))),
            ),
            e.ret(e.v("__out")),
        ),
        err_t,
    )
    # entry_bytes((bytes, entry)): the data decoded by its method, its size and CRC-32 checked
    L.func(
        top,
        "entry_bytes",
        e.tup(bytes_t, L.T("entry")),
        bytes_t,
        e.seq(
            e.let("__raw", L.call("entry_raw", z, en)),
            e.let(
                "__data",
                e.if_else(
                    e.eq(e.fld(en, "method"), I(METHOD_STORED)),
                    e.v("__raw"),
                    e.if_else(
                        e.eq(e.fld(en, "method"), I(METHOD_DEFLATE)),
                        e.mb.try_catch_finally(
                            e.call(e.lower(e.fld(e.v("inf"), "inflate")), e.v("__raw")),
                            (
                                "__ie",
                                e.lower(e.fld(e.v("inf"), "error", "type")),
                                fail("inflate", e.fld(en, "local_offset"), error=e.v("__ie")),
                            ),
                            None,
                        ),
                        fail("method", e.fld(en, "local_offset"), method=e.fld(en, "method")),
                    ),
                ),
            ),
            e.if_only(
                e.not_(e.eq(L.length(e.v("__data")), e.fld(en, "usize"))), fail("size", e.fld(en, "local_offset"))
            ),
            e.let("__found", e.call(e.lower(e.fld(e.v("crc"), "crc32")), e.v("__data"))),
            e.if_only(
                e.not_(e.eq(e.v("__found"), e.fld(en, "crc"))),
                fail("crc", e.fld(en, "local_offset"), expected=e.fld(en, "crc"), found=e.v("__found")),
            ),
            e.ret(e.v("__data")),
        ),
        err_t,
    )
