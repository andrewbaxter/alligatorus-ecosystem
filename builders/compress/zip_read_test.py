"""zip-read-test.atz: zip-read.atz over two archives embedded by the builder: the jar tests/compress/zip-read-fixture.jar
(`javac` + `jar`: a deflated class, manifest and resource, stored directory entries, data descriptor flags) and a zip
Python's zipfile writes as the module is built (an archive comment the end record scan passes over, a stored and a
deflated entry). Every entry is listed in directory order with its method and sizes, its stored data and its decoded
data compared with what Python reads from the same archive; then the jar damaged in each way the reader refuses
(a CRC, method, flag, size or local offset patched in the directory, a local signature or the deflated data
overwritten, ZIP64 and multi-disk markers, a truncated end, a repeated and a non-UTF-8 name), each failing with the
kind of error the test expects, matched structurally. tests/compress/zip-read-test.att compares the log."""

import io
import pathlib
import struct
import zipfile

from . import zip_read
from .test_util import hex_bytes, log, same_bytes

JAR = pathlib.Path(__file__).resolve().parents[2] / "tests" / "compress" / "zip-read-fixture.jar"


def _zip():
    """A zipfile-made archive with a comment, one stored and one deflated entry."""
    buf = io.BytesIO()
    text = b"".join(b"line %d of the deflated entry\n" % (i % 7) for i in range(200))
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(zipfile.ZipInfo("a.txt"), b"stored entry", compress_type=zipfile.ZIP_STORED)
        z.writestr(zipfile.ZipInfo("b.txt"), text, compress_type=zipfile.ZIP_DEFLATED)
        z.comment = b"the archive comment, which the end record scan passes over"
    return buf.getvalue()


def _central(data, name):
    """The offset of the central directory header of the entry `name`."""
    pos = 0
    while True:
        pos = data.index(b"PK\x01\x02", pos)
        name_len = struct.unpack_from("<H", data, pos + 28)[0]
        if data[pos + 46 : pos + 46 + name_len] == name.encode():
            return pos
        pos += 4


def _local_data(data, name):
    """The offset of the entry `name`'s stored data."""
    lo = struct.unpack_from("<I", data, _central(data, name) + 42)[0]
    name_len, extra_len = struct.unpack_from("<HH", data, lo + 26)
    return lo + 30 + name_len + extra_len


def _eocd(data):
    return data.rindex(b"PK\x05\x06")


def _patched(data, offset, replacement):
    return data[:offset] + replacement + data[offset + len(replacement) :]


def entries_of(data):
    """(name, method, compressed bytes, decoded bytes) of each entry, in directory order."""
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            start = _local_data(data, info.filename)
            out.append((info.filename, info.compress_type, data[start : start + info.compress_size], z.read(info)))
    return out


def archives():
    """(name, archive bytes) of the well-formed archives."""
    return [("jar", JAR.read_bytes()), ("zip", _zip())]


def damaged():
    """(name, archive bytes, entry read, the error kind expected) of the damaged archives (`entry` None: `entries`
    itself fails)."""
    jar = JAR.read_bytes()
    cls = "fixture/Hello.class"
    c = _central(jar, cls)
    lo = struct.unpack_from("<I", jar, c + 42)[0]
    eocd = _eocd(jar)
    zip_ = _zip()
    b_central = _central(zip_, "b.txt")
    return [
        ("crc", _patched(jar, c + 16, b"\x01\x02\x03\x04"), cls, "crc"),
        ("method", _patched(jar, c + 10, struct.pack("<H", 9)), cls, "method"),
        ("encrypted", _patched(jar, c + 8, struct.pack("<H", 1)), cls, "encrypted"),
        ("size", _patched(jar, c + 24, struct.pack("<I", 1000)), cls, "size"),
        ("truncated", _patched(jar, c + 42, struct.pack("<I", len(jar) - 4)), cls, "truncated"),
        ("signature", _patched(jar, lo, b"PK\x03\x05"), cls, "signature"),
        ("inflate", _patched(jar, _local_data(jar, cls), b"\x07"), cls, "inflate"),
        ("zip64", _patched(jar, eocd + 8, b"\xff\xff\xff\xff"), None, "zip64"),
        ("split", _patched(jar, eocd + 4, struct.pack("<H", 1)), None, "split"),
        ("no_end_record", jar[:-10], None, "no_end_record"),
        ("name_twice", _patched(zip_, b_central + 46, b"a.txt"), None, "name"),
        ("name_bytes", _patched(zip_, b_central + 46, b"\xff"), None, "name"),
    ]


def module(e):
    zr = lambda *fs: e.fld(e.v("zr"), *fs)  # noqa: E731
    checks = []
    for name, data in archives():
        stmts = [
            e.let("__z", hex_bytes(e, data)),
            e.let("__entries", e.call(zr("entries"), e.v("__z"))),
            e.let("__names", e.list_new(e.mb.types_string())),
            e.foreach(e.v("__entries"), "__en", e.push(e.v("__names"), e.fld(e.v("__en"), "key"))),
            log(e, e.s(name + ": "), e.join(e.v("__names"), " ")),
        ]
        for entry_name, method, raw, decoded in entries_of(data):
            stmts.append(
                e.seq(
                    e.let("__en", e.call_m(e.v("__entries"), "get", e.s(entry_name))),
                    log(
                        e,
                        e.s("  " + entry_name + ": method "),
                        e.to_str(e.fld(e.v("__en"), "method")),
                        e.s(" "),
                        e.to_str(e.fld(e.v("__en"), "csize")),
                        e.s(" -> "),
                        e.to_str(e.fld(e.v("__en"), "usize")),
                        e.s(" bytes, stored "),
                        same_bytes(e, e.call(zr("entry_raw"), e.tup(e.v("__z"), e.v("__en"))), hex_bytes(e, raw)),
                        e.s(", decoded "),
                        same_bytes(e, e.call(zr("entry_bytes"), e.tup(e.v("__z"), e.v("__en"))), hex_bytes(e, decoded)),
                    ),
                )
            )
        checks.append(e.seq(*stmts))
    for name, data, entry, kind in damaged():
        read = [e.let("__z", hex_bytes(e, data)), e.let("__entries", e.call(zr("entries"), e.v("__z")))]
        if entry is None:
            read.append(log(e, e.s(name + ": read")))
        else:
            read.append(
                e.let(
                    "__data",
                    e.call(zr("entry_bytes"), e.tup(e.v("__z"), e.call_m(e.v("__entries"), "get", e.s(entry)))),
                )
            )
            read.append(log(e, e.s(name + ": read "), e.to_str(e.fld(e.v("__data"), "len")), e.s(" bytes")))
        checks.append(
            e.mb.try_catch_finally(
                e.seq(*read),
                (
                    "__err",
                    zr("error", "type"),
                    log(
                        e,
                        e.s(name + ": "),
                        e.match_of(
                            e.fld(e.v("__err"), "kind"),
                            "__k",
                            e.dstr("fails with another kind"),
                            (kind, e.dstr("fails as expected")),
                        ),
                    ),
                ),
                None,
            )
        )
    # a well-formed archive's failure leaves the block, which panics with its text
    body = [
        e.let("zr", e.import_local("zr", zip_read.FILE)),
        e.mb.try_catch_finally(
            e.seq(*checks),
            (
                "__err",
                zr("error", "type"),
                e.mb.panic(e.cat(e.s("zip error: "), e.call(zr("error", "text"), e.v("__err")))),
            ),
            None,
        ),
        e.ret(e.int_of(0)),
    ]
    return [e.let("k", e.lower(e.seq(*body)))]
