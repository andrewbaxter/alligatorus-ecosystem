"""zip_reader_test.atz: zip_reader.atz over two archives embedded by the builder: the jar
tests/compress/zip_reader_fixture.jar (`javac` + `jar`: a deflated class, manifest and resource, stored directory
entries, data descriptor flags) and a zip Python's zipfile writes as the module is built (an archive comment the end
record scan passes over, a stored and a deflated entry). Every entry is listed in directory order with its method and
sizes, its stored data and its decoded data compared with what Python reads from the same archive; then the jar damaged
in each way the reader refuses (a CRC, method, flag, size or local offset patched in the directory, a local signature or
the deflated data overwritten, ZIP64 and multi-disk markers, a truncated end, a repeated and a non-UTF-8 name), each
failing with the
kind of error the test expects, matched structurally. tests/compress/zip_reader_test.att compares the log."""

import io
import pathlib
import struct
import zipfile

from . import zip_reader
from ..source_builder import entry
from .test_utilities import hex_text_bytes, log, same_bytes

JAR = pathlib.Path(__file__).resolve().parents[2] / "tests" / "compress" / "zip_reader_fixture.jar"


def _zip():
    """A zipfile-made archive with a comment, one stored and one deflated entry."""
    buffer = io.BytesIO()
    text = b"".join(b"line %d of the deflated entry\n" % (i % 7) for i in range(200))
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(zipfile.ZipInfo("a.txt"), b"stored entry", compress_type=zipfile.ZIP_STORED)
        archive.writestr(zipfile.ZipInfo("b.txt"), text, compress_type=zipfile.ZIP_DEFLATED)
        archive.comment = b"the archive comment, which the end record scan passes over"
    return buffer.getvalue()


def _central(data, name):
    """The offset of the central directory header of the entry `name`."""
    position = 0
    while True:
        position = data.index(b"PK\x01\x02", position)
        name_length = struct.unpack_from("<H", data, position + 28)[0]
        if data[position + 46 : position + 46 + name_length] == name.encode():
            return position
        position += 4


def _local_data(data, name):
    """The offset of the entry `name`'s stored data."""
    local_offset = struct.unpack_from("<I", data, _central(data, name) + 42)[0]
    name_length, extra_length = struct.unpack_from("<HH", data, local_offset + 26)
    return local_offset + 30 + name_length + extra_length


def _end_record(data):
    return data.rindex(b"PK\x05\x06")


def _patched(data, offset, replacement):
    return data[:offset] + replacement + data[offset + len(replacement) :]


def entries_of(data):
    """(name, method, compressed bytes, decoded bytes) of each entry, in directory order."""
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for info in archive.infolist():
            start = _local_data(data, info.filename)
            out.append(
                (info.filename, info.compress_type, data[start : start + info.compress_size], archive.read(info))
            )
    return out


def archives():
    """(name, archive bytes) of the well-formed archives."""
    return [("jar", JAR.read_bytes()), ("zip", _zip())]


def damaged():
    """(name, archive bytes, entry read, the error kind expected) of the damaged archives (`entry` None: `entries`
    itself fails)."""
    jar = JAR.read_bytes()
    class_name = "fixture/Hello.class"
    central = _central(jar, class_name)
    local_offset = struct.unpack_from("<I", jar, central + 42)[0]
    end_record = _end_record(jar)
    zip_ = _zip()
    deflated_central = _central(zip_, "b.txt")
    return [
        ("crc", _patched(jar, central + 16, b"\x01\x02\x03\x04"), class_name, "crc"),
        ("method", _patched(jar, central + 10, struct.pack("<H", 9)), class_name, "method"),
        ("encrypted", _patched(jar, central + 8, struct.pack("<H", 1)), class_name, "encrypted"),
        ("size", _patched(jar, central + 24, struct.pack("<I", 1000)), class_name, "size"),
        ("truncated", _patched(jar, central + 42, struct.pack("<I", len(jar) - 4)), class_name, "truncated"),
        ("signature", _patched(jar, local_offset, b"PK\x03\x05"), class_name, "signature"),
        ("inflate", _patched(jar, _local_data(jar, class_name), b"\x07"), class_name, "inflate"),
        ("zip64", _patched(jar, end_record + 8, b"\xff\xff\xff\xff"), None, "zip64"),
        ("split", _patched(jar, end_record + 4, struct.pack("<H", 1)), None, "split"),
        ("no_end_record", jar[:-10], None, "no_end_record"),
        ("name_twice", _patched(zip_, deflated_central + 46, b"a.txt"), None, "name"),
        ("name_bytes", _patched(zip_, deflated_central + 46, b"\xff"), None, "name"),
    ]


def module(builder):
    zip_reader_field = lambda *fields: builder.field(builder.use("zip_reader"), *fields)  # noqa: E731
    string_type = builder.module_builder.types_string()
    ubyte = builder.module_builder.builtin("types", "ubyte")
    case = builder.use("__case")
    archive = builder.use("__archive")

    def record_list(element_type, fields, rows, *extra):
        """The rows (tuples of strings, one per field of `fields`) as a list of `element_type` records, `extra` (name,
        type, value per row) appended to each."""
        return builder.list_new(
            element_type,
            *[
                builder.record(
                    *[entry(field, builder.string(value)) for field, value in zip(fields, row)],
                    *[entry(name, values[index]) for name, _, values in extra],
                )
                for index, row in enumerate(rows)
            ],
        )

    entry_fields = ["name", "raw", "decoded"]
    entry_type = builder.use("__entry_type")

    def entry_list(data):
        return record_list(
            entry_type, entry_fields, [(name, raw.hex(), decoded.hex()) for name, _, raw, decoded in entries_of(data)]
        )

    # the cases as data: a well-formed archive with its entries (kind ""), a damaged one with the entry it reads
    # ("" for none) and the error kind
    rows = [(name, data.hex(), "", "") for name, data in archives()]
    rows += [(name, data.hex(), "" if read is None else read, kind) for name, data, read, kind in damaged()]
    entry_lists = [entry_list(data) for _, data in archives()]
    entry_lists += [builder.list_new(entry_type) for _ in damaged()]
    case_fields = ["name", "data", "entry", "kind"]
    case_list = record_list(
        builder.record(
            *[entry(field, string_type) for field in case_fields], entry("entries", builder.list_type(entry_type))
        ),
        case_fields,
        rows,
        ("entries", builder.list_type(entry_type), entry_lists),
    )
    expected = builder.use("__expected")
    well_formed = builder.sequence(
        builder.let("__entries", builder.call(zip_reader_field("entries"), archive)),
        builder.let("__names", builder.list_new(string_type)),
        builder.foreach(
            builder.use("__entries"),
            "__entry",
            builder.push(builder.use("__names"), builder.field(builder.use("__entry"), "key")),
        ),
        log(builder, builder.field(case, "name"), builder.string(": "), builder.join(builder.use("__names"), " ")),
        builder.foreach(
            builder.field(case, "entries"),
            "__expected",
            builder.sequence(
                builder.let(
                    "__entry",
                    builder.call_method(builder.use("__entries"), "get", builder.field(expected, "name")),
                ),
                # the entry's stored and decoded bytes, each against its expected bytes
                builder.let(
                    "__actual",
                    builder.list_new(
                        builder.list_type(ubyte),
                        builder.call(zip_reader_field("entry_raw"), builder.tuple(archive, builder.use("__entry"))),
                        builder.call(zip_reader_field("entry_bytes"), builder.tuple(archive, builder.use("__entry"))),
                    ),
                ),
                builder.let("__same", builder.list_new(string_type)),
                builder.foreach(
                    builder.use("__actual"),
                    "__actual_bytes",
                    builder.sequence(
                        builder.push(
                            builder.use("__same"),
                            same_bytes(
                                builder,
                                builder.use("__actual_bytes"),
                                builder.call_method(builder.use("__bytes"), "get", builder.use("__expected_index")),
                            ),
                        ),
                        builder.increment(builder.use("__expected_index")),
                    ),
                ),
                log(
                    builder,
                    builder.string("  "),
                    builder.field(expected, "name"),
                    builder.string(": method "),
                    builder.to_string(builder.field(builder.use("__entry"), "method")),
                    builder.string(" "),
                    builder.to_string(builder.field(builder.use("__entry"), "compressed_size")),
                    builder.string(" -> "),
                    builder.to_string(builder.field(builder.use("__entry"), "uncompressed_size")),
                    builder.string(" bytes, stored "),
                    builder.call_method(builder.use("__same"), "get", builder.int_of(0)),
                    builder.string(", decoded "),
                    builder.call_method(builder.use("__same"), "get", builder.int_of(1)),
                ),
            ),
        ),
    )
    damaged_check = builder.module_builder.try_catch_finally(
        builder.sequence(
            builder.let("__entries", builder.call(zip_reader_field("entries"), archive)),
            builder.if_else(
                builder.equal(builder.field(case, "entry"), builder.string("")),
                log(builder, builder.field(case, "name"), builder.string(": read")),
                builder.sequence(
                    builder.let(
                        "__data",
                        builder.call(
                            zip_reader_field("entry_bytes"),
                            builder.tuple(
                                archive,
                                builder.call_method(builder.use("__entries"), "get", builder.field(case, "entry")),
                            ),
                        ),
                    ),
                    log(
                        builder,
                        builder.field(case, "name"),
                        builder.string(": read "),
                        builder.to_string(builder.field(builder.use("__data"), "len")),
                        builder.string(" bytes"),
                    ),
                ),
            ),
        ),
        (
            "__error",
            zip_reader_field("error", "type"),
            log(
                builder,
                builder.field(case, "name"),
                builder.string(": "),
                builder.if_else(
                    builder.match_of(
                        builder.field(builder.use("__error"), "kind"),
                        "__payload",
                        # the damaged archives fail with every kind: the match has no fallback
                        None,
                        *[
                            (kind, builder.equal(builder.field(case, "kind"), builder.string(kind)))
                            for kind in sorted({kind for _, _, _, kind in damaged()})
                        ],
                    ),
                    builder.string_constant("fails as expected"),
                    builder.string_constant("fails with another kind"),
                ),
            ),
        ),
        None,
    )
    checks = [
        builder.foreach(
            case_list,
            "__case",
            builder.sequence(
                # every hex text of the case as bytes, decoded once: the archive, then each expected entry's stored
                # and decoded bytes
                builder.let("__hex_texts", builder.list_new(string_type, builder.field(case, "data"))),
                builder.foreach(
                    builder.field(case, "entries"),
                    "__expected",
                    builder.sequence(
                        builder.push(builder.use("__hex_texts"), builder.field(expected, "raw")),
                        builder.push(builder.use("__hex_texts"), builder.field(expected, "decoded")),
                    ),
                ),
                builder.let("__bytes", builder.list_new(builder.list_type(ubyte))),
                builder.foreach(
                    builder.use("__hex_texts"),
                    "__hex",
                    builder.push(builder.use("__bytes"), hex_text_bytes(builder, builder.use("__hex"))),
                ),
                builder.let("__archive", builder.call_method(builder.use("__bytes"), "get", builder.int_of(0))),
                builder.let("__expected_index", builder.int_of(1)),
                builder.if_else(
                    builder.equal(builder.field(case, "kind"), builder.string("")), well_formed, damaged_check
                ),
            ),
        )
    ]
    # a well-formed archive's failure leaves the block, which panics with its text
    body = [
        builder.let("zip_reader", builder.import_local("zip_reader", zip_reader.FILE)),
        builder.let("__entry_type", builder.record(*[entry(field, string_type) for field in entry_fields])),
        builder.module_builder.try_catch_finally(
            builder.sequence(*checks),
            (
                "__error",
                zip_reader_field("error", "type"),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("zip error: "),
                        builder.call(zip_reader_field("error", "text"), builder.use("__error")),
                    )
                ),
            ),
            None,
        ),
        builder.return_(builder.int_of(0)),
    ]
    return [builder.let("constant", builder.lower(builder.sequence(*body)))]
