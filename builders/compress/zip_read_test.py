"""zip_read_test.atz: zip_read.atz over two archives embedded by the builder: the jar tests/compress/zip_read_fixture.jar
(`javac` + `jar`: a deflated class, manifest and resource, stored directory entries, data descriptor flags) and a zip
Python's zipfile writes as the module is built (an archive comment the end record scan passes over, a stored and a
deflated entry). Every entry is listed in directory order with its method and sizes, its stored data and its decoded
data compared with what Python reads from the same archive; then the jar damaged in each way the reader refuses
(a CRC, method, flag, size or local offset patched in the directory, a local signature or the deflated data
overwritten, ZIP64 and multi-disk markers, a truncated end, a repeated and a non-UTF-8 name), each failing with the
kind of error the test expects, matched structurally. tests/compress/zip_read_test.att compares the log."""

import io
import pathlib
import struct
import zipfile

from . import zip_read
from .test_util import hex_bytes, log, same_bytes

JAR = pathlib.Path(__file__).resolve().parents[2] / "tests" / "compress" / "zip_read_fixture.jar"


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


def module(builder):
    zr = lambda *fs: builder.field(builder.use("zr"), *fs)  # noqa: E731
    checks = []
    for name, data in archives():
        stmts = [
            builder.let("__z", hex_bytes(builder, data)),
            builder.let("__entries", builder.call(zr("entries"), builder.use("__z"))),
            builder.let("__names", builder.list_new(builder.module_builder.types_string())),
            builder.foreach(
                builder.use("__entries"),
                "__entry",
                builder.push(builder.use("__names"), builder.field(builder.use("__entry"), "key")),
            ),
            log(builder, builder.string(name + ": "), builder.join(builder.use("__names"), " ")),
        ]
        for entry_name, method, raw, decoded in entries_of(data):
            stmts.append(
                builder.sequence(
                    builder.let(
                        "__entry", builder.call_method(builder.use("__entries"), "get", builder.string(entry_name))
                    ),
                    log(
                        builder,
                        builder.string("  " + entry_name + ": method "),
                        builder.to_string(builder.field(builder.use("__entry"), "method")),
                        builder.string(" "),
                        builder.to_string(builder.field(builder.use("__entry"), "csize")),
                        builder.string(" -> "),
                        builder.to_string(builder.field(builder.use("__entry"), "usize")),
                        builder.string(" bytes, stored "),
                        same_bytes(
                            builder,
                            builder.call(zr("entry_raw"), builder.tuple(builder.use("__z"), builder.use("__entry"))),
                            hex_bytes(builder, raw),
                        ),
                        builder.string(", decoded "),
                        same_bytes(
                            builder,
                            builder.call(zr("entry_bytes"), builder.tuple(builder.use("__z"), builder.use("__entry"))),
                            hex_bytes(builder, decoded),
                        ),
                    ),
                )
            )
        checks.append(builder.sequence(*stmts))
    for name, data, entry, kind in damaged():
        read = [
            builder.let("__z", hex_bytes(builder, data)),
            builder.let("__entries", builder.call(zr("entries"), builder.use("__z"))),
        ]
        if entry is None:
            read.append(log(builder, builder.string(name + ": read")))
        else:
            read.append(
                builder.let(
                    "__data",
                    builder.call(
                        zr("entry_bytes"),
                        builder.tuple(
                            builder.use("__z"),
                            builder.call_method(builder.use("__entries"), "get", builder.string(entry)),
                        ),
                    ),
                )
            )
            read.append(
                log(
                    builder,
                    builder.string(name + ": read "),
                    builder.to_string(builder.field(builder.use("__data"), "len")),
                    builder.string(" bytes"),
                )
            )
        checks.append(
            builder.module_builder.try_catch_finally(
                builder.sequence(*read),
                (
                    "__err",
                    zr("error", "type"),
                    log(
                        builder,
                        builder.string(name + ": "),
                        builder.match_of(
                            builder.field(builder.use("__error"), "kind"),
                            "__k",
                            builder.string_constant("fails with another kind"),
                            (kind, builder.string_constant("fails as expected")),
                        ),
                    ),
                ),
                None,
            )
        )
    # a well-formed archive's failure leaves the block, which panics with its text
    body = [
        builder.let("zr", builder.import_local("zr", zip_read.FILE)),
        builder.module_builder.try_catch_finally(
            builder.sequence(*checks),
            (
                "__err",
                zr("error", "type"),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("zip error: "), builder.call(zr("error", "text"), builder.use("__error"))
                    )
                ),
            ),
            None,
        ),
        builder.return_(builder.int_of(0)),
    ]
    return [builder.let("k", builder.lower(builder.sequence(*body)))]
