"""inarybay_formats_test.atz: the crate's real-world format tests (crate_tests/src/formats.rs) over the schemas of
inarybay_formats.py on the dynamic target: vectors read and written back byte for byte, the crate's assertions on
the values read, its write and read error cases. The custom nodes' code is the target functions defined here (the
crate's `quote!` closures, as the generator's calling convention takes them: inarybay_dynamic.py).
tests/model/inarybay_formats_test.att compares the log with the lines the crate's assertions call for
(`EXPECTED`, written by `expected_text`).

Not ported: the crate's async tests (no async here) and its `*_unbuffered` and `simple_errors` (lowheap) variants,
Rust code generation options with no counterpart (their assertions run on the plain schema); its assertions on error
message text (the error's code, node and offset are compared instead)."""

import zlib

from ..source_builder import entry
from ..target_builder import body, return_method
from . import (
    inarybay_dynamic_test,
    inarybay_functions,
    inarybay_mirror,
    inarybay,
    inarybay_dynamic,
    inarybay_formats,
    themodel,
    themodel_dynamic,
)
from .inarybay_shorthands import Library
from .inarybay_check import Case
from .inarybay_functions import Functions
from .inarybay_mirror import Record, Variant

QUALIFIER = "inarybay_formats_test"


def _ubyte_of(builder, number):
    return builder.module_builder.as_(builder.number(number), builder.module_builder.builtin("types", "ubyte"))


def functions(builder):
    functions = Functions(builder, QUALIFIER)
    ubyte = builder.module_builder.builtin("types", "ubyte")
    inputs = builder.field(builder.use("arg"), "inputs")
    argument_value = builder.field(builder.use("arg"), "value")
    # tcp / ipv4: the options length from the header length in 32-bit words, and back
    functions.function(
        "tcp_options_length_read",
        [entry("inputs", ubyte), entry("context", builder.tuple())],
        ubyte,
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_lt(inputs, _ubyte_of(builder, 5)),
                functions.throw("header length below the minimum header size"),
            ),
            return_method(
                builder,
                builder.module_builder.operator_sub(
                    builder.module_builder.operator_mul(inputs, _ubyte_of(builder, 4)), _ubyte_of(builder, 20)
                ),
            ),
        ),
    )
    functions.function(
        "tcp_options_length_write",
        [entry("value", ubyte), entry("context", builder.tuple())],
        ubyte,
        body(
            builder,
            builder.if_only(
                builder.if_else(
                    builder.not_(
                        builder.equal(
                            builder.module_builder.operator_mod(argument_value, _ubyte_of(builder, 4)),
                            _ubyte_of(builder, 0),
                        )
                    ),
                    builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()),
                    builder.module_builder.operator_gt(argument_value, _ubyte_of(builder, 40)),
                ),
                functions.throw("options must be a multiple of 4 bytes, at most 40"),
            ),
            return_method(
                builder,
                builder.module_builder.operator_div(
                    builder.module_builder.operator_add(argument_value, _ubyte_of(builder, 20)), _ubyte_of(builder, 4)
                ),
            ),
        ),
    )
    _formats_functions(builder, functions)
    return functions


def _builtin_type(builder, name):
    return builder.module_builder.builtin("types", name)


def _formats_functions(builder, functions):
    """The custom code of the schemas after ipv4."""
    ubyte, ulong_type, ushort_type, uint = (
        _builtin_type(builder, "ubyte"),
        _builtin_type(builder, "ulong"),
        _builtin_type(builder, "ushort"),
        _builtin_type(builder, "uint"),
    )
    long_type = builder.module_builder.types_long()
    bytes_type = builder.list_type(ubyte)
    true = builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool())
    false = builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool())
    inputs = builder.field(builder.use("arg"), "inputs")
    argument_value = builder.field(builder.use("arg"), "value")
    context = builder.field(builder.use("arg"), "context")
    library = Library(builder, QUALIFIER, "inarybay_formats_test")

    def typed_number(number, type_):
        return builder.module_builder.as_(builder.number(number), type_)

    # websocket: each extended length variant widens its length to the u64 payload length, and narrows it back
    functions.function(
        "websocket_u16_widen_read",
        [entry("inputs", ushort_type), entry("context", builder.tuple())],
        ulong_type,
        builder.sequence(builder.return_(builder.call_method(inputs, "wrap", ulong_type))),
    )
    functions.function(
        "websocket_u16_widen_write",
        [entry("value", ulong_type), entry("context", builder.tuple())],
        ushort_type,
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_gt(argument_value, typed_number(0xFFFF, ulong_type)),
                functions.throw("payload too long for 16 bit length"),
            ),
            return_method(builder, builder.call_method(argument_value, "wrap", ushort_type)),
        ),
    )
    functions.function(
        "websocket_small_widen_read",
        [entry("inputs", ubyte), entry("context", builder.tuple())],
        ulong_type,
        builder.sequence(builder.return_(builder.call_method(inputs, "wrap", ulong_type))),
    )
    functions.function(
        "websocket_small_widen_write",
        [entry("value", ulong_type), entry("context", builder.tuple())],
        ubyte,
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_ge(argument_value, typed_number(126, ulong_type)),
                functions.throw("payload too long for 7 bit length"),
            ),
            return_method(builder, builder.call_method(argument_value, "wrap", ubyte)),
        ),
    )
    # png_crc: the crate's crc32 (crate_tests/src/lib.rs), checked when reading, computed when writing
    crc = builder.use("__crc")
    functions.plain(
        "crc32",
        bytes_type,
        uint,
        builder.sequence(
            builder.let("__crc", typed_number(0xFFFFFFFF, long_type)),
            builder.foreach(
                builder.use("arg"),
                "__byte",
                builder.sequence(
                    builder.module_builder.set(
                        crc,
                        builder.module_builder.operator_xor(
                            crc, builder.call_method(builder.use("__byte"), "wrap", long_type)
                        ),
                    ),
                    library.for_range(
                        "__bit_loop",
                        "__bit",
                        builder.int_of(8),
                        builder.module_builder.set(
                            crc,
                            builder.if_else(
                                builder.equal(
                                    builder.module_builder.operator_and(crc, typed_number(1, long_type)),
                                    typed_number(0, long_type),
                                ),
                                builder.module_builder.operator_ushr(crc, typed_number(1, long_type)),
                                builder.module_builder.operator_xor(
                                    builder.module_builder.operator_ushr(crc, typed_number(1, long_type)),
                                    typed_number(0xEDB88320, long_type),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.call_method(
                    builder.module_builder.operator_xor(crc, typed_number(0xFFFFFFFF, long_type)), "wrap", uint
                )
            ),
        ),
    )
    functions.function(
        "png_crc_check",
        [entry("inputs", uint), entry("context", bytes_type)],
        None,
        builder.if_only(
            builder.not_(builder.equal(inputs, functions.call("crc32", context))), functions.throw("crc mismatch")
        ),
    )
    functions.function(
        "png_crc_compute",
        [entry("context", bytes_type)],
        uint,
        builder.sequence(builder.return_(functions.call("crc32", context))),
    )
    # labels: the array ends with the End label
    label_type = builder.call_method(builder.use("graph_labels"), "type", builder.use("labels_handle_Label"))
    functions.late_function(
        "labels",
        "labels_is_end",
        [entry("context", label_type)],
        builder.module_builder.types_bool(),
        builder.sequence(
            builder.return_(
                builder.module_builder.match_of(
                    context, builder.string("__label"), [(builder.string("End"), true)], false
                )
            )
        ),
    )
    # trailer, sized_at: constant positions
    for name, value in [
        ("trailer_footer_distance", 5),
        ("trailer_section_distance", 3),
        ("sized_at_first_position", 0),
    ]:
        functions.function(
            name,
            [entry("context", builder.tuple())],
            ulong_type,
            builder.sequence(builder.return_(typed_number(value, ulong_type))),
        )


MQTT_CONNECT = bytes([0x10, 0x12, 0x00, 0x04, *b"MQTT", 0x04, 0x02, 0x00, 0x3C, 0x00, 0x06, *b"client"])
TCP = bytes(
    [
        0x1F,
        0x90,
        0x01,
        0xBB,
        0,
        0,
        0,
        1,
        0,
        0,
        0,
        0,
        0x60,
        0x02,
        0xFF,
        0xFF,
        0x12,
        0x34,
        0,
        0,
        0x02,
        0x04,
        0x05,
        0xB4,
        *b"hi",
    ]
)
IPV4 = bytes(
    [
        0x45,
        0x00,
        0x00,
        0x3C,
        0x1C,
        0x46,
        0x40,
        0x00,
        0x40,
        0x06,
        0xB1,
        0xE6,
        0xAC,
        0x10,
        0x0A,
        0x63,
        0xAC,
        0x10,
        0x0A,
        0x0C,
        0xDE,
        0xAD,
    ]
)


def _connect(client_id):
    return Variant(
        "Payload",
        "Connect",
        Record(
            "Connect",
            proto_name="MQTT",
            level=4,
            username=False,
            password=False,
            will_retain=False,
            will_qos=0,
            will_flag=False,
            clean_session=True,
            keep_alive=60,
            client_id=client_id,
        ),
    )


def cases(builder, setup, mirrors, vectors):
    out = []

    def case(schema, label):
        test_case = Case(builder, setup, mirrors[schema], label, vectors)
        out.append(test_case)
        return test_case

    scripts(case)
    return out


def scripts(case):
    """The crate's assertions as case scripts over `case(schema, label)` (a Case of either target: inarybay_check.Case,
    inarybay_llvm_check.Case)."""
    test_case = case("mqtt", "mqtt")
    test_case.round_trip("packet", MQTT_CONNECT)
    test_case.check("packet", ["flags"], 0)
    connect_path = ["payload", ("variant", "Connect")]
    for field, value in [
        ("proto_name", "MQTT"),
        ("level", 4),
        ("username", False),
        ("password", False),
        ("will_retain", False),
        ("will_qos", 0),
        ("will_flag", False),
        ("clean_session", True),
        ("keep_alive", 60),
        ("client_id", "client"),
    ]:
        test_case.check("packet", connect_path + [field], value)
    test_case = case("mqtt", "mqtt_pingreq")
    test_case.round_trip("packet", bytes([0xC0, 0x00]))
    test_case.check("packet", ["payload", ("variant", "Other"), "packet_type"], 12)
    test_case.check("packet", ["payload", ("variant", "Other"), "data"], b"")
    # writing derives the varint length; a long client id needs a 2-byte varint
    test_case = case("mqtt", "mqtt_long")
    test_case.write("out", Record("MqttPacket", flags=0, payload=_connect("x" * 200)))
    for i, byte in enumerate([0x10, 0xD4, 0x01]):
        test_case.check_bytes("out", i, byte)
    test_case.check("out", ["len"], 3 + 212)
    test_case.read_binding("back", "out")
    test_case.check("back", ["payload", ("variant", "Connect"), "client_id"], "x" * 200)

    test_case = case("tcp", "tcp")
    test_case.round_trip("segment", TCP)
    for field, value in [("src_port", 8080), ("dst_port", 443), ("seq", 1), ("ack", 0), ("reserved", 0), ("syn", True)]:
        test_case.check("segment", [field], value)
    for field in ["ack_flag", "fin", "psh", "rst", "urg", "ece", "cwr"]:
        test_case.check("segment", [field], False)
    test_case.check("segment", ["window"], 0xFFFF)
    test_case.check("segment", ["checksum"], 0x1234)
    test_case.check("segment", ["options"], bytes([0x02, 0x04, 0x05, 0xB4]))
    test_case.check("segment", ["payload"], b"hi")
    test_case.modify("long", "segment", "options", bytes([1] * 8))
    test_case.write_binding("out", "long")
    test_case.check_bytes("out", 12, 0x70)
    test_case.read_binding("back", "out")
    test_case.check("back", ["options"], bytes([1] * 8))
    test_case.modify("bad", "segment", "options", bytes([1, 2, 3]))
    test_case.write_binding_error("bad", "custom", "opts_len")
    bad = bytearray(TCP)
    bad[12] = 0x40
    # the eager pass reaches the custom node after the fixed header fields created before it (offset 20)
    test_case.read_error(bytes(bad), "custom", "opts_len", 20)

    test_case = case("tree", "tree_wide")
    test_case.round_trip("document", bytes([1, 0, 5, 2, 0, 1, 0, 0, 2, 1, 0, 3, 0]))
    test_case.check("document", ["wide"], True)
    type_ = ["tree"]
    test_case.check("document", type_ + ["value", ("variant", "Wide")], 5)
    test_case.check("document", type_ + ["children", "len"], 2)
    test_case.check("document", type_ + ["children", 0, "value", ("variant", "Wide")], 1)
    test_case.check("document", type_ + ["children", 0, "children", "len"], 0)
    test_case.check("document", type_ + ["children", 1, "value", ("variant", "Wide")], 2)
    test_case.check("document", type_ + ["children", 1, "children", 0, "value", ("variant", "Wide")], 3)
    test_case.check("document", type_ + ["children", 1, "children", 0, "children", "len"], 0)
    test_case = case("tree", "tree_narrow")
    test_case.round_trip("document", bytes([0, 7, 1, 8, 0]))
    test_case.check("document", ["wide"], False)
    test_case.check("document", type_ + ["value", ("variant", "Narrow")], 7)
    test_case.check("document", type_ + ["children", 0, "value", ("variant", "Narrow")], 8)
    test_case.check("document", type_ + ["children", 0, "children", "len"], 0)
    test_case = case("tree", "tree_inconsistent_param")
    test_case.write_error(
        Record("Doc", wide=False, tree=Record("TreeNode", value=Variant("Value", "Wide", 5), children=[])),
        "inconsistent",
        "value",
    )

    # not the crate's: a union holding itself (inarybay_formats.expr)
    test_case = case("expr", "expr_sum")
    test_case.round_trip("expression", bytes([1, 3, 0, 5, 1, 1, 0, 7, 0, 9]))
    unused = ["expr", ("variant", "Sum")]
    test_case.check("expression", unused + ["len"], 3)
    test_case.check("expression", unused + [0, ("variant", "Lit")], 5)
    test_case.check("expression", unused + [1, ("variant", "Sum"), "len"], 1)
    test_case.check("expression", unused + [1, ("variant", "Sum"), 0, ("variant", "Lit")], 7)
    test_case.check("expression", unused + [2, ("variant", "Lit")], 9)

    test_case = case("lowheap", "lowheap")
    test_case.round_trip("request", b"GET / HTTP/1.1\r\nHost: x\r\n")
    test_case.check("request", ["line"], "GET / HTTP/1.1")
    test_case.check("request", ["rest"], b"Host: x\r\n")
    test_case.read_error(b"no newline", "unterminated", "line_bytes", 0)
    test_case.read_error(b"\xff\xfe\r\n", "utf8", "line", 4)

    test_case = case("ipv4", "ipv4")
    test_case.round_trip("packet", IPV4)
    for field, value in [
        ("total_len", 60),
        ("ident", 0x1C46),
        ("flags", 2),
        ("frag_offset", 0),
        ("ttl", 64),
        ("protocol", 6),
        ("checksum", 0xB1E6),
        ("src", bytes([172, 16, 10, 99])),
        ("dst", bytes([172, 16, 10, 12])),
        ("options", b""),
        ("payload", bytes([0xDE, 0xAD])),
    ]:
        test_case.check("packet", [field], value)
    fragmented = bytearray(IPV4)
    fragmented[6] = 0x3F
    fragmented[7] = 0xFF
    test_case = case("ipv4", "ipv4_frag")
    test_case.round_trip("packet", bytes(fragmented))
    test_case.check("packet", ["flags"], 1)
    test_case.check("packet", ["frag_offset"], 0x1FFF)
    test_case.modify("too_big", "packet", "frag_offset", 0x2000)
    test_case.write_binding_error("too_big", "range", "frag_offset")
    version_6 = bytearray(IPV4)
    version_6[0] = 0x65
    test_case.read_error(bytes(version_6), "magic", "version_check", 1)
    _cases_more(case)
    _websocket_cases(case)


PNG = bytes(
    [
        0x89,
        0x50,
        0x4E,
        0x47,
        0x0D,
        0x0A,
        0x1A,
        0x0A,
        0x00,
        0x00,
        0x00,
        0x0D,
        0x49,
        0x48,
        0x44,
        0x52,
        0x00,
        0x00,
        0x00,
        0x01,
        0x00,
        0x00,
        0x00,
        0x01,
        0x08,
        0x06,
        0x00,
        0x00,
        0x00,
        0x1F,
        0x15,
        0xC4,
        0x89,
        0x00,
        0x00,
        0x00,
        0x0D,
        0x49,
        0x44,
        0x41,
        0x54,
        0x78,
        0x9C,
        0x63,
        0xF8,
        0xCF,
        0xC0,
        0xF0,
        0x1F,
        0x00,
        0x05,
        0x00,
        0x01,
        0xFF,
        0x89,
        0x99,
        0x3D,
        0x1D,
        0x00,
        0x00,
        0x00,
        0x00,
        0x49,
        0x45,
        0x4E,
        0x44,
        0xAE,
        0x42,
        0x60,
        0x82,
    ]
)
DNS_QUERY = bytes(
    [0x12, 0x34, 0x01, 0x00, 0x00, 0x01, 0, 0, 0, 0, 0, 0, 7, *b"example", 3, *b"com", 0, 0x00, 0x01, 0x00, 0x01]
)
TABLE = bytes([2, 0, 0, 0, 9, 0, 0, 0, 16, 0, 5, *b"hello", 0, 3, *b"abc"])
TRAILER = bytes([*b"hello", 6, *b"abc", 3, 0x12, 0x34, *b"FT", 0, 5, 7])
# crate_tests/captures/zip_python.zip
ZIP = bytes.fromhex(
    "504b030414000000000000605b5d48c911480a0000000a00000005000000612e74787468656c6c6f207a69700a504b030414000000080001"
    "605b5dda401be31200000004010000090000006469722f622e7478744bcecf2d284a2d2ece4cca4955481e991c00504b0102140314000000"
    "000000605b5d48c911480a0000000a000000050000000000000000000000800100000000612e747874504b0102140314000000080001605b"
    "5dda401be3120000000401000009000000000000000000000080012d0000006469722f622e747874504b050600000000020002006a000000"
    "660000000e006e6f746520504b05062066616b65"
)


def _ihdr(width):
    return Variant(
        "ChunkBody",
        "Ihdr",
        Record("Ihdr", width=width, height=1, bit_depth=8, color_type=6, compression=0, filter=0, interlace=0),
    )


def _bench_value():
    """crate_bench's `bench_msg_value`."""
    records = []
    for i in range(16):
        if i % 2 == 0:
            payload = Variant("Payload", "Point", Record("Point", x=i * -3, y=i * 11))
        else:
            payload = Variant("Payload", "Label", Record("Label", text=f"label-{i}"))
        records.append(Record("Record", id=i * 7, payload=payload))
    return Record("Msg", version=3, compressed=1, priority=5, kind=9, body=bytes(range(64)), records=records)


def _bench_bytes():
    """The bytes of `_bench_value` by the schema (little endian ints, the flags byte's fields from its least
    significant bit)."""
    out = bytearray((0x4D53474E).to_bytes(4, "little"))
    out += (3).to_bytes(2, "little")
    out.append(1 | 5 << 1 | 9 << 4)
    out += (64).to_bytes(4, "little") + bytes(range(64))
    out += (16).to_bytes(2, "little")
    for i in range(16):
        out += (i * 7).to_bytes(4, "little")
        if i % 2 == 0:
            out.append(0)
            out += (i * -3).to_bytes(4, "little", signed=True) + (i * 11).to_bytes(4, "little", signed=True)
        else:
            text = f"label-{i}".encode()
            out += bytes([1, len(text)]) + text
    return bytes(out)


def _cases_more(case):
    test_case = case("png", "png")
    test_case.round_trip("png", PNG)
    test_case.check("png", ["chunks", "len"], 3)
    ihdr = ["chunks", 0, "body", ("variant", "Ihdr")]
    for field, value in [
        ("width", 1),
        ("height", 1),
        ("bit_depth", 8),
        ("color_type", 6),
        ("compression", 0),
        ("filter", 0),
        ("interlace", 0),
    ]:
        test_case.check("png", ihdr + [field], value)
    test_case.check("png", ["chunks", 0, "crc"], 0x1F15C489)
    test_case.check("png", ["chunks", 1, "body", ("variant", "Other"), "kind"], b"IDAT")
    test_case.check("png", ["chunks", 1, "body", ("variant", "Other"), "data", "len"], 13)
    test_case.check("png", ["chunks", 2, "body", ("variant", "Other"), "kind"], b"IEND")
    test_case.check("png", ["chunks", 2, "body", ("variant", "Other"), "data", "len"], 0)
    test_case = case("png", "png_errors")
    bad = bytearray(PNG)
    bad[0] = 0
    test_case.read_error(bytes(bad), "magic", "sig", 8)
    # truncated inside a chunk's data: reported at the data's start
    test_case.read_error(PNG[:20], "eof", "data", 16)
    # a chunk length that doesn't match the content (IHDR claims 14 bytes); the crate asserts the node only, the
    # offset is the region's start
    bad = bytearray(PNG)
    bad[11] = 14
    test_case.read_error(bytes(bad), "unconsumed", "data", 16)

    test_case = case("dns", "dns")
    test_case.round_trip("message", DNS_QUERY)
    for field, value in [
        ("id", 0x1234),
        ("qr", False),
        ("opcode", 0),
        ("rd", True),
        ("ra", False),
        ("rcode", 0),
        ("ancount", 0),
    ]:
        test_case.check("message", [field], value)
    test_case.check("message", ["questions", "len"], 1)
    question_path = ["questions", 0]
    test_case.check("message", question_path + ["qtype"], 1)
    test_case.check("message", question_path + ["qclass"], 1)
    name = question_path + ["name", ("variant", "Part")]
    test_case.check("message", name + ["text"], "example")
    test_case.check("message", name + ["next", ("variant", "Part"), "text"], "com")
    test_case.check_variant("message", name + ["next", ("variant", "Part"), "next"], "End")
    test_case.check("message", ["rest"], b"")
    # the procedure on its own (through the `name` scope, see inarybay_formats.dns): the crate's offset 13 after
    # reading and writing is the name's bytes, written back alone
    test_case = case("dns", "dns_name_standalone")
    test_case.read("dns_name", DNS_QUERY[12:], prefix="name")
    test_case.check_variant("dns_name", [], "Part")
    test_case.write_binding("out", "dns_name", prefix="name")
    test_case.bytes_equal("out", DNS_QUERY[12:25])

    test_case = case("png_crc", "png_crc")
    test_case.round_trip("png", PNG)
    test_case.check("png", ["chunks", "len"], 3)
    test_case.check_variant("png", ["chunks", 0], "Ihdr")
    bad = bytearray(PNG)
    bad[16] = 9
    # the crate asserts the node only; the check runs after the chunk's CRC field (offset 33)
    test_case.read_error(bytes(bad), "custom", "crc_check", 33)
    # writing a modified chunk recomputes the CRC: the bytes are PNG's with the width changed and the IHDR CRC
    # being crc32 of the chunk's kind and data (the crate's assertions)
    modified = Record(
        "Png",
        chunks=[
            _ihdr(2),
            Variant("ChunkBody", "Other", Record("OtherChunk", kind=b"IDAT", data=PNG[41:54])),
            Variant("ChunkBody", "Other", Record("OtherChunk", kind=b"IEND", data=b"")),
        ],
    )
    test_case.write("out", modified)
    expected = bytearray(PNG)
    expected[19] = 2
    expected[29:33] = zlib.crc32(bytes(expected[12:29])).to_bytes(4, "big")
    test_case.bytes_equal("out", bytes(expected))
    test_case.read_binding("back", "out")
    test_case.check("back", ["chunks", "len"], 3)
    test_case.check("back", ["chunks", 0, ("variant", "Ihdr"), "width"], 2)
    test_case.check("back", ["chunks", 1, ("variant", "Other"), "data"], PNG[41:54])
    test_case.check("back", ["chunks", 2, ("variant", "Other"), "kind"], b"IEND")

    test_case = case("labels", "labels")
    test_case.round_trip("dns_name", DNS_QUERY[12:25])
    test_case.check("dns_name", ["labels", "len"], 3)
    test_case.check("dns_name", ["labels", 0, ("variant", "Part")], "example")
    test_case.check("dns_name", ["labels", 1, ("variant", "Part")], "com")
    test_case.check_variant("dns_name", ["labels", 2], "End")
    # missing terminator: the crate asserts only an error; the next label's length at 12 is past the end
    test_case.read_error(DNS_QUERY[12:24], "eof", "label_len_bytes", 12)

    test_case = case("table", "table")
    test_case.round_trip("table", TABLE)
    test_case.check("table", ["entries", "len"], 2)
    test_case.check("table", ["entries", 0, "offset"], 9)
    test_case.check("table", ["entries", 0, "text"], "hello")
    test_case.check("table", ["entries", 1, "offset"], 16)
    test_case.check("table", ["entries", 1, "text"], "abc")
    # the stream position is restored after each region, so `rest` is the data area read sequentially
    test_case.check("table", ["rest"], TABLE[9:])
    # regions beyond the sequential data extend the output with zero padding
    test_case = case("table", "table_sparse")
    test_case.write("out", Record("Table", entries=[Record("Entry", offset=12, text="x")], rest=b""))
    test_case.check("out", ["len"], 15)
    test_case.bytes_equal("out", bytes([1, 0, 0, 0, 12, *bytes(7), 0, 1, *b"x"]))
    test_case.read_binding("back", "out")
    test_case.check("back", ["entries", 0, "text"], "x")

    test_case = case("trailer", "trailer")
    test_case.round_trip("trailer", TRAILER)
    test_case.check("trailer", ["version"], 7)
    test_case.check("trailer", ["body"], b"hello")
    test_case.check("trailer", ["section", "check"], 0x1234)
    test_case.check("trailer", ["section", "data"], b"abc")
    # lengths are derived when writing
    test_case = case("trailer", "trailer_derived")
    test_case.write("out", Record("Trailer", version=1, body=b"xy", section=Record("Section", check=9, data=b"")))
    test_case.bytes_equal("out", bytes([*b"xy", 3, 0, 0, 9, *b"FT", 0, 2, 1]))
    test_case.read_binding("back", "out")
    test_case.check("back", ["version"], 1)
    test_case.check("back", ["body"], b"xy")
    test_case.check("back", ["section", "check"], 9)
    test_case.check("back", ["section", "data"], b"")
    test_case = case("trailer", "trailer_errors")
    # shorter than the footer distance: can't seek before the start (the crate asserts the node)
    test_case.read_error(TRAILER[:3], "before_start", "footer", 0)
    # bad footer magic (the crate asserts only an error)
    bad = bytearray(TRAILER)
    bad[12] = ord("X")
    test_case.read_error(bytes(bad), "magic", "footer_magic", 14)
    # section data shorter than the section minus its trailer: not fully consumed (the crate asserts the node)
    bad = bytearray(TRAILER)
    bad[9] = 2
    test_case.read_error(bytes(bad), "unconsumed", "section", 6)

    test_case = case("sized_at", "sized_at")
    test_case.round_trip("sized", bytes([9, 3, 7, 8, 8]))
    test_case.check("sized", ["pad"], 9)
    test_case.check("sized", ["section", "first"], 7)
    test_case.check("sized", ["section", "rest"], bytes([7, 8, 8]))

    test_case = case("zip", "zip")
    test_case.round_trip("archive", ZIP)
    # the comment contains the EOCD signature; that candidate (nearest the end) doesn't consume exactly to the end,
    # so the real record is used
    test_case.check("archive", ["eocd", "comment"], b"note PK\x05\x06 fake")
    test_case.check("archive", ["eocd", "disk_entries"], 2)
    test_case.check("archive", ["cd_offset"], 102)
    test_case.check("archive", ["cd_size"], 106)
    test_case.check("archive", ["entries", "len"], 2)
    first_entry_path = ["entries", 0]
    test_case.check("archive", first_entry_path + ["name"], b"a.txt")
    test_case.check("archive", first_entry_path + ["method"], 0)
    test_case.check("archive", first_entry_path + ["local_offset"], 0)
    test_case.check("archive", first_entry_path + ["local", "name"], b"a.txt")
    test_case.check("archive", first_entry_path + ["local", "data"], b"hello zip\n")
    test_case.check("archive", first_entry_path + ["size"], 10)
    test_case.check("archive", first_entry_path + ["crc"], zlib.crc32(b"hello zip\n"))
    second_entry_path = ["entries", 1]
    test_case.check("archive", second_entry_path + ["name"], b"dir/b.txt")
    test_case.check("archive", second_entry_path + ["method"], 8)
    test_case.check("archive", second_entry_path + ["local_offset"], 45)
    test_case.check("archive", second_entry_path + ["size"], 260)
    test_case.check("archive", second_entry_path + ["local", "data", "len"], 18)
    # a different comment length moves the EOCD; lengths are derived (the EOCD, scanned for, is written last)
    comment = b"PK\x05\x06PK\x05\x06"
    test_case.modify_path("archive_modified", "archive", ["eocd", "comment"], comment)
    test_case.write_binding("out", "archive_modified")
    test_case.check("out", ["len"], len(ZIP) - 14 + 8)
    test_case.bytes_equal("out", ZIP[:-16] + len(comment).to_bytes(2, "little") + comment)
    test_case.read_binding("back", "out")
    test_case.check("back", ["eocd", "comment"], comment)
    test_case.check("back", ["eocd", "disk_entries"], 2)
    test_case.check("back", ["cd_offset"], 102)
    test_case.check("back", ["cd_size"], 106)
    test_case.check("back", ["entries", 0, "local", "data"], b"hello zip\n")
    test_case.check("back", ["entries", 1, "local", "data", "len"], 18)
    test_case = case("zip", "zip_errors")
    # trailing garbage: no candidate's comment reaches exactly to the end
    test_case.read_error(ZIP + b"\x00", "not_found", "eocd", 0)
    # no signature at all
    test_case.read_error(b"not a zip file at all, just text", "not_found", "eocd", 0)
    # empty
    test_case.read_error(b"", "not_found", "eocd", 0)

    test_case = case("sized_scan", "sized_scan")
    # the region ends before `after`, so the search starts there
    test_case.round_trip("sized", bytes([5, 1, *b"END", 9, 7]))
    test_case.check("sized", ["section", "lead"], 1)
    test_case.check("sized", ["section", "value"], 9)
    test_case.check("sized", ["after"], 7)
    # sequential contents must end where the scanned region starts (the crate asserts the node)
    test_case.read_error(bytes([6, 1, 2, *b"END", 9, 7]), "unconsumed", "section", 1)

    # bench_msg: the crate's benchmark value (it asserts the original and current generators agree)
    test_case = case("bench_msg", "bench_msg")
    test_case.write("out", _bench_value())
    test_case.bytes_equal("out", _bench_bytes())
    test_case.read_binding("back", "out")
    for field, value in [("version", 3), ("compressed", 1), ("priority", 5), ("kind", 9)]:
        test_case.check("back", [field], value)
    test_case.check("back", ["records", "len"], 16)
    test_case.check("back", ["records", 3, "id"], 21)
    test_case.check("back", ["records", 3, "payload", ("variant", "Label"), "text"], "label-3")
    test_case.check("back", ["records", 4, "payload", ("variant", "Point"), "x"], -12)
    test_case.check("back", ["records", 4, "payload", ("variant", "Point"), "y"], 44)
    test_case.write_binding("again", "back")
    test_case.bytes_equal("again", _bench_bytes())


def setup(builder, functions):
    """`inarybay_dynamic_test.setup` with functions over a schema's model types (`Functions.late_function`): every
    function is declared first, a schema's late functions are implemented between its model (and graph) and its
    schema, the set is finished after the last schema and before the codecs are built. Yields (statements,
    mirrors)."""
    block = [
        builder.let("themodel", builder.import_local("themodel", themodel.FILE)),
        builder.let("themodel_dynamic", builder.import_local("themodel_dynamic", themodel_dynamic.FILE)),
        builder.let("inarybay", builder.import_local("inarybay", inarybay.FILE)),
        builder.let("inarybay_dynamic", builder.import_local("inarybay_dynamic", inarybay_dynamic.FILE)),
        builder.let("definer", builder.define()),
        builder.option_type_let(),
        *functions.declarations,
        *functions.statements,
        *inarybay_dynamic_test.report_functions(builder),
    ]
    mirrors = {}
    for name, build in inarybay_formats.CASES.items():
        mirror = inarybay_mirror.Mirror(builder, name, functions.names)
        head, schema = inarybay_mirror.run_parts(mirror, build)
        block += head
        block.append(
            builder.let(
                "graph_" + name,
                builder.call(builder.field(builder.use("themodel_dynamic"), "build"), builder.use(name + "_model")),
            )
        )
        block += functions.late.get(name, [])
        block += schema
        mirrors[name] = mirror
    block.append(builder.finish(builder.use("definer")))
    exports = inarybay_dynamic_test.report_exports(builder)
    for name, mirror in mirrors.items():
        block.append(
            builder.let(
                "codec_" + name,
                builder.call(
                    builder.field(builder.use("inarybay_dynamic"), "build"),
                    builder.record(
                        entry("schema", builder.use(name + "_schema")), entry("graph", builder.use("graph_" + name))
                    ),
                ),
            )
        )
        exports += [
            entry("codec_" + name, builder.use("codec_" + name)),
            entry("graph_" + name, builder.use("graph_" + name)),
        ] + inarybay_mirror.exports(mirror)
    block.append(builder.return_(builder.record(*exports)))
    return block, mirrors


SETUP_FILE = "inarybay_formats_test_setup.atz"


def module(builder, part="test"):
    return inarybay_functions.test_module(builder, functions(builder), setup, cases, SETUP_FILE, part)


def expected_text(builder):
    """The expected log: the lines the crate's assertions call for."""
    return inarybay_functions.expected_log(builder, functions(builder), setup, cases)


def _websocket_cases(case):
    """The websocket tests."""
    test_case = case("websocket", "websocket_masked")
    test_case.round_trip("frame", bytes([0x81, 0x85, 0x37, 0xFA, 0x21, 0x3D, 0x7F, 0x9F, 0x4D, 0x51, 0x58]))
    test_case.check("frame", ["fin"], True)
    test_case.check("frame", ["rsv"], 0)
    test_case.check("frame", ["opcode"], 1)
    test_case.check("frame", ["mask", "some"], bytes([0x37, 0xFA, 0x21, 0x3D]))
    test_case.check_variant("frame", ["ext"], "Small")
    test_case.check("frame", ["payload"], bytes([0x7F, 0x9F, 0x4D, 0x51, 0x58]))
    test_case = case("websocket", "websocket_unmasked")
    test_case.round_trip("frame", bytes([0x81, 0x05, *b"Hello"]))
    test_case.check("frame", ["mask"], None)
    test_case.check("frame", ["payload"], b"Hello")
    test_case = case("websocket", "websocket_u16")
    test_case.round_trip("frame", bytes([0x82, 0x7E, 0x01, 0x00, *range(256)]))
    test_case.check("frame", ["opcode"], 2)
    test_case.check_variant("frame", ["ext"], "U16")
    test_case.check("frame", ["payload", "len"], 256)
    test_case = case("websocket", "websocket_u64")
    long_frame = bytes([0x82, 0x7F, 0, 0, 0, 0, 0, 0, 0, 3, 1, 2, 3])
    test_case.round_trip("frame", long_frame)
    test_case.check_variant("frame", ["ext"], "U64")
    test_case.check("frame", ["payload"], bytes([1, 2, 3]))
    # the crate asserts only an error; the payload starts at 10
    test_case.read_error(long_frame[:-1], "eof", "payload", 10)
    # a payload too long for the chosen length encoding
    test_case.write_error(
        Record(
            "Frame",
            fin=True,
            rsv=0,
            opcode=2,
            ext=Variant("ExtLen", "Small", Record("ExtSmall")),
            mask=None,
            payload=bytes(200),
        ),
        "custom",
        "small_widen",
    )
