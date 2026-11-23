"""inarybay-formats-test.atz: the crate's real-world format tests (crate_tests/src/formats.rs) over the schemas of
inarybay_formats.py on the dynamic target: vectors read and written back byte for byte, the crate's assertions on
the values read, its write and read error cases. The custom nodes' code is the target functions defined here (the
crate's `quote!` closures, as the generator's calling convention takes them: inarybay_dynamic.py).
tests/model/inarybay-formats-test.att compares the log with the lines the crate's assertions call for
(`EXPECTED`, written by `expected_text`).

Not ported: the crate's async tests (no async here) and its `*_unbuffered` and `simple_errors` (lowheap) variants,
Rust code generation options with no counterpart (their assertions run on the plain schema); its assertions on error
message text (the error's code, node and offset are compared instead)."""

import zlib

from ..eco_mb import entry
from ..target_mb import body, return_method
from . import (
    iby_fns,
    iby_mirror,
    inarybay,
    inarybay_dynamic,
    inarybay_formats,
    themodel,
    themodel_dynamic,
)
from .iby import Library
from .iby_check import Case
from .iby_fns import Fns
from .iby_mirror import Rec, Var

QUAL = "inarybay_formats_test"


def _ub(builder, n):
    return builder.module_builder.as_(builder.number(n), builder.module_builder.builtin("types", "ubyte"))


def functions(builder):
    f = Fns(builder, QUAL)
    ub = builder.module_builder.builtin("types", "ubyte")
    s = builder.field(builder.use("arg"), "inputs")
    v = builder.field(builder.use("arg"), "value")
    # tcp / ipv4: the options length from the header length in 32-bit words, and back
    f.func(
        "tcp_opts_len_read",
        [entry("inputs", ub), entry("context", builder.tuple())],
        ub,
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_lt(s, _ub(builder, 5)),
                f.throw("header length below the minimum header size"),
            ),
            return_method(
                builder,
                builder.module_builder.operator_sub(
                    builder.module_builder.operator_mul(s, _ub(builder, 4)), _ub(builder, 20)
                ),
            ),
        ),
    )
    f.func(
        "tcp_opts_len_write",
        [entry("value", ub), entry("context", builder.tuple())],
        ub,
        body(
            builder,
            builder.if_only(
                builder.if_else(
                    builder.not_(
                        builder.equal(builder.module_builder.operator_mod(v, _ub(builder, 4)), _ub(builder, 0))
                    ),
                    builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()),
                    builder.module_builder.operator_gt(v, _ub(builder, 40)),
                ),
                f.throw("options must be a multiple of 4 bytes, at most 40"),
            ),
            return_method(
                builder,
                builder.module_builder.operator_div(
                    builder.module_builder.operator_add(v, _ub(builder, 20)), _ub(builder, 4)
                ),
            ),
        ),
    )
    _formats_functions(builder, f)
    return f


def _t(builder, name):
    return builder.module_builder.builtin("types", name)


def _formats_functions(builder, f):
    """The custom code of the schemas after ipv4."""
    ub, ulong, ushort, uint = _t(builder, "ubyte"), _t(builder, "ulong"), _t(builder, "ushort"), _t(builder, "uint")
    lng = builder.module_builder.types_long()
    bytes_t = builder.list_type(ub)
    true = builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool())
    false = builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool())
    s = builder.field(builder.use("arg"), "inputs")
    v = builder.field(builder.use("arg"), "value")
    cx = builder.field(builder.use("arg"), "context")
    library = Library(builder, QUAL, "inarybay_formats_test")

    def n(x, t_):
        return builder.module_builder.as_(builder.number(x), t_)

    # websocket: each extended length variant widens its length to the u64 payload length, and narrows it back
    f.func(
        "ws_u16_widen_read",
        [entry("inputs", ushort), entry("context", builder.tuple())],
        ulong,
        builder.sequence(builder.return_(builder.call_method(s, "wrap", ulong))),
    )
    f.func(
        "ws_u16_widen_write",
        [entry("value", ulong), entry("context", builder.tuple())],
        ushort,
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_gt(v, n(0xFFFF, ulong)), f.throw("payload too long for 16 bit length")
            ),
            return_method(builder, builder.call_method(v, "wrap", ushort)),
        ),
    )
    f.func(
        "ws_small_widen_read",
        [entry("inputs", ub), entry("context", builder.tuple())],
        ulong,
        builder.sequence(builder.return_(builder.call_method(s, "wrap", ulong))),
    )
    f.func(
        "ws_small_widen_write",
        [entry("value", ulong), entry("context", builder.tuple())],
        ub,
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_ge(v, n(126, ulong)), f.throw("payload too long for 7 bit length")
            ),
            return_method(builder, builder.call_method(v, "wrap", ub)),
        ),
    )
    # png_crc: the crate's crc32 (crate_tests/src/lib.rs), checked when reading, computed when writing
    c = builder.use("__c")
    f.plain(
        "crc32",
        bytes_t,
        uint,
        builder.sequence(
            builder.let("__c", n(0xFFFFFFFF, lng)),
            builder.foreach(
                builder.use("arg"),
                "__b",
                builder.sequence(
                    builder.module_builder.set(
                        c, builder.module_builder.operator_xor(c, builder.call_method(builder.use("__b"), "wrap", lng))
                    ),
                    library.for_range(
                        "__k",
                        "__i",
                        builder.int_of(8),
                        builder.module_builder.set(
                            c,
                            builder.if_else(
                                builder.equal(builder.module_builder.operator_and(c, n(1, lng)), n(0, lng)),
                                builder.module_builder.operator_ushr(c, n(1, lng)),
                                builder.module_builder.operator_xor(
                                    builder.module_builder.operator_ushr(c, n(1, lng)), n(0xEDB88320, lng)
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.call_method(builder.module_builder.operator_xor(c, n(0xFFFFFFFF, lng)), "wrap", uint)
            ),
        ),
    )
    f.func(
        "png_crc_check",
        [entry("inputs", uint), entry("context", bytes_t)],
        None,
        builder.if_only(builder.not_(builder.equal(s, f.call("crc32", cx))), f.throw("crc mismatch")),
    )
    f.func("png_crc_compute", [entry("context", bytes_t)], uint, builder.sequence(builder.return_(f.call("crc32", cx))))
    # labels: the array ends with the End label
    label_t = builder.call_method(builder.use("g_labels"), "type", builder.use("labels_h_Label"))
    f.late_func(
        "labels",
        "labels_is_end",
        [entry("context", label_t)],
        builder.module_builder.types_bool(),
        builder.sequence(
            builder.return_(
                builder.module_builder.match_of(cx, builder.string("__lb"), [(builder.string("End"), true)], false)
            )
        ),
    )
    # trailer, sized_at: constant positions
    for name, value in [("trailer_footer_dist", 5), ("trailer_section_dist", 3), ("sized_at_first_pos", 0)]:
        f.func(name, [entry("context", builder.tuple())], ulong, builder.sequence(builder.return_(n(value, ulong))))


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
    return Var(
        "Payload",
        "Connect",
        Rec(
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


def cases(builder, k, mirrors):
    out = []

    def case(schema, label):
        c = Case(builder, k, mirrors[schema], label)
        out.append(c)
        return c

    scripts(case)
    return out


def scripts(case):
    """The crate's assertions as case scripts over `case(schema, label)` (a Case of either target: iby_check.Case,
    iby_llvm_check.Case)."""
    c = case("mqtt", "mqtt")
    c.round_trip("p", MQTT_CONNECT)
    c.check("p", ["flags"], 0)
    pc = ["payload", ("var", "Connect")]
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
        c.check("p", pc + [field], value)
    c = case("mqtt", "mqtt_pingreq")
    c.round_trip("p", bytes([0xC0, 0x00]))
    c.check("p", ["payload", ("var", "Other"), "packet_type"], 12)
    c.check("p", ["payload", ("var", "Other"), "data"], b"")
    # writing derives the varint length; a long client id needs a 2-byte varint
    c = case("mqtt", "mqtt_long")
    c.write("out", Rec("MqttPacket", flags=0, payload=_connect("x" * 200)))
    for i, b in enumerate([0x10, 0xD4, 0x01]):
        c.check_bytes("out", i, b)
    c.check("out", ["len"], 3 + 212)
    c.read_var("back", "out")
    c.check("back", ["payload", ("var", "Connect"), "client_id"], "x" * 200)

    c = case("tcp", "tcp")
    c.round_trip("s", TCP)
    for field, value in [("src_port", 8080), ("dst_port", 443), ("seq", 1), ("ack", 0), ("reserved", 0), ("syn", True)]:
        c.check("s", [field], value)
    for field in ["ack_flag", "fin", "psh", "rst", "urg", "ece", "cwr"]:
        c.check("s", [field], False)
    c.check("s", ["window"], 0xFFFF)
    c.check("s", ["checksum"], 0x1234)
    c.check("s", ["options"], bytes([0x02, 0x04, 0x05, 0xB4]))
    c.check("s", ["payload"], b"hi")
    c.modify("long", "s", "options", bytes([1] * 8))
    c.write_var("out", "long")
    c.check_bytes("out", 12, 0x70)
    c.read_var("back", "out")
    c.check("back", ["options"], bytes([1] * 8))
    c.modify("bad", "s", "options", bytes([1, 2, 3]))
    c.write_var_err("bad", "custom", "opts_len")
    bad = bytearray(TCP)
    bad[12] = 0x40
    # the eager pass reaches the custom node after the fixed header fields created before it (offset 20)
    c.read_err(bytes(bad), "custom", "opts_len", 20)

    c = case("tree", "tree_wide")
    c.round_trip("d", bytes([1, 0, 5, 2, 0, 1, 0, 0, 2, 1, 0, 3, 0]))
    c.check("d", ["wide"], True)
    t_ = ["tree"]
    c.check("d", t_ + ["value", ("var", "Wide")], 5)
    c.check("d", t_ + ["children", "len"], 2)
    c.check("d", t_ + ["children", 0, "value", ("var", "Wide")], 1)
    c.check("d", t_ + ["children", 0, "children", "len"], 0)
    c.check("d", t_ + ["children", 1, "value", ("var", "Wide")], 2)
    c.check("d", t_ + ["children", 1, "children", 0, "value", ("var", "Wide")], 3)
    c.check("d", t_ + ["children", 1, "children", 0, "children", "len"], 0)
    c = case("tree", "tree_narrow")
    c.round_trip("d", bytes([0, 7, 1, 8, 0]))
    c.check("d", ["wide"], False)
    c.check("d", t_ + ["value", ("var", "Narrow")], 7)
    c.check("d", t_ + ["children", 0, "value", ("var", "Narrow")], 8)
    c.check("d", t_ + ["children", 0, "children", "len"], 0)
    c = case("tree", "tree_inconsistent_param")
    c.write_err(
        Rec("Doc", wide=False, tree=Rec("TreeNode", value=Var("Value", "Wide", 5), children=[])),
        "inconsistent",
        "value",
    )

    # not the crate's: a union holding itself (inarybay_formats.expr)
    c = case("expr", "expr_sum")
    c.round_trip("x", bytes([1, 3, 0, 5, 1, 1, 0, 7, 0, 9]))
    x_ = ["expr", ("var", "Sum")]
    c.check("x", x_ + ["len"], 3)
    c.check("x", x_ + [0, ("var", "Lit")], 5)
    c.check("x", x_ + [1, ("var", "Sum"), "len"], 1)
    c.check("x", x_ + [1, ("var", "Sum"), 0, ("var", "Lit")], 7)
    c.check("x", x_ + [2, ("var", "Lit")], 9)

    c = case("lowheap", "lowheap")
    c.round_trip("l", b"GET / HTTP/1.1\r\nHost: x\r\n")
    c.check("l", ["line"], "GET / HTTP/1.1")
    c.check("l", ["rest"], b"Host: x\r\n")
    c.read_err(b"no newline", "unterminated", "line_bytes", 0)
    c.read_err(b"\xff\xfe\r\n", "utf8", "line", 4)

    c = case("ipv4", "ipv4")
    c.round_trip("p", IPV4)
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
        c.check("p", [field], value)
    frag = bytearray(IPV4)
    frag[6] = 0x3F
    frag[7] = 0xFF
    c = case("ipv4", "ipv4_frag")
    c.round_trip("p", bytes(frag))
    c.check("p", ["flags"], 1)
    c.check("p", ["frag_offset"], 0x1FFF)
    c.modify("too_big", "p", "frag_offset", 0x2000)
    c.write_var_err("too_big", "range", "frag_offset")
    v6 = bytearray(IPV4)
    v6[0] = 0x65
    c.read_err(bytes(v6), "magic", "version_check", 1)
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
    return Var(
        "ChunkBody",
        "Ihdr",
        Rec("Ihdr", width=width, height=1, bit_depth=8, color_type=6, compression=0, filter=0, interlace=0),
    )


def _bench_value():
    """crate_bench's `bench_msg_value`."""
    records = []
    for i in range(16):
        if i % 2 == 0:
            payload = Var("Payload", "Point", Rec("Point", x=i * -3, y=i * 11))
        else:
            payload = Var("Payload", "Label", Rec("Label", text=f"label-{i}"))
        records.append(Rec("Record", id=i * 7, payload=payload))
    return Rec("Msg", version=3, compressed=1, priority=5, kind=9, body=bytes(range(64)), records=records)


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
    c = case("png", "png")
    c.round_trip("png", PNG)
    c.check("png", ["chunks", "len"], 3)
    ihdr = ["chunks", 0, "body", ("var", "Ihdr")]
    for field, value in [
        ("width", 1),
        ("height", 1),
        ("bit_depth", 8),
        ("color_type", 6),
        ("compression", 0),
        ("filter", 0),
        ("interlace", 0),
    ]:
        c.check("png", ihdr + [field], value)
    c.check("png", ["chunks", 0, "crc"], 0x1F15C489)
    c.check("png", ["chunks", 1, "body", ("var", "Other"), "kind"], b"IDAT")
    c.check("png", ["chunks", 1, "body", ("var", "Other"), "data", "len"], 13)
    c.check("png", ["chunks", 2, "body", ("var", "Other"), "kind"], b"IEND")
    c.check("png", ["chunks", 2, "body", ("var", "Other"), "data", "len"], 0)
    c = case("png", "png_errors")
    bad = bytearray(PNG)
    bad[0] = 0
    c.read_err(bytes(bad), "magic", "sig", 8)
    # truncated inside a chunk's data: reported at the data's start
    c.read_err(PNG[:20], "eof", "data", 16)
    # a chunk length that doesn't match the content (IHDR claims 14 bytes); the crate asserts the node only, the
    # offset is the region's start
    bad = bytearray(PNG)
    bad[11] = 14
    c.read_err(bytes(bad), "unconsumed", "data", 16)

    c = case("dns", "dns")
    c.round_trip("msg", DNS_QUERY)
    for field, value in [
        ("id", 0x1234),
        ("qr", False),
        ("opcode", 0),
        ("rd", True),
        ("ra", False),
        ("rcode", 0),
        ("ancount", 0),
    ]:
        c.check("msg", [field], value)
    c.check("msg", ["questions", "len"], 1)
    q = ["questions", 0]
    c.check("msg", q + ["qtype"], 1)
    c.check("msg", q + ["qclass"], 1)
    name = q + ["name", ("var", "Part")]
    c.check("msg", name + ["text"], "example")
    c.check("msg", name + ["next", ("var", "Part"), "text"], "com")
    c.check_variant("msg", name + ["next", ("var", "Part"), "next"], "End")
    c.check("msg", ["rest"], b"")
    # the procedure on its own (through the `name` scope, see inarybay_formats.dns): the crate's offset 13 after
    # reading and writing is the name's bytes, written back alone
    c = case("dns", "dns_name_standalone")
    c.read("n", DNS_QUERY[12:], prefix="name")
    c.check_variant("n", [], "Part")
    c.write_var("out", "n", prefix="name")
    c.bytes_equal("out", DNS_QUERY[12:25])

    c = case("png_crc", "png_crc")
    c.round_trip("png", PNG)
    c.check("png", ["chunks", "len"], 3)
    c.check_variant("png", ["chunks", 0], "Ihdr")
    bad = bytearray(PNG)
    bad[16] = 9
    # the crate asserts the node only; the check runs after the chunk's CRC field (offset 33)
    c.read_err(bytes(bad), "custom", "crc_check", 33)
    # writing a modified chunk recomputes the CRC: the bytes are PNG's with the width changed and the IHDR CRC
    # being crc32 of the chunk's kind and data (the crate's assertions)
    modified = Rec(
        "Png",
        chunks=[
            _ihdr(2),
            Var("ChunkBody", "Other", Rec("OtherChunk", kind=b"IDAT", data=PNG[41:54])),
            Var("ChunkBody", "Other", Rec("OtherChunk", kind=b"IEND", data=b"")),
        ],
    )
    c.write("out", modified)
    expected = bytearray(PNG)
    expected[19] = 2
    expected[29:33] = zlib.crc32(bytes(expected[12:29])).to_bytes(4, "big")
    c.bytes_equal("out", bytes(expected))
    c.read_var("back", "out")
    c.check("back", ["chunks", "len"], 3)
    c.check("back", ["chunks", 0, ("var", "Ihdr"), "width"], 2)
    c.check("back", ["chunks", 1, ("var", "Other"), "data"], PNG[41:54])
    c.check("back", ["chunks", 2, ("var", "Other"), "kind"], b"IEND")

    c = case("labels", "labels")
    c.round_trip("n", DNS_QUERY[12:25])
    c.check("n", ["labels", "len"], 3)
    c.check("n", ["labels", 0, ("var", "Part")], "example")
    c.check("n", ["labels", 1, ("var", "Part")], "com")
    c.check_variant("n", ["labels", 2], "End")
    # missing terminator: the crate asserts only an error; the next label's length at 12 is past the end
    c.read_err(DNS_QUERY[12:24], "eof", "label_len_bytes", 12)

    c = case("table", "table")
    c.round_trip("t", TABLE)
    c.check("t", ["entries", "len"], 2)
    c.check("t", ["entries", 0, "offset"], 9)
    c.check("t", ["entries", 0, "text"], "hello")
    c.check("t", ["entries", 1, "offset"], 16)
    c.check("t", ["entries", 1, "text"], "abc")
    # the stream position is restored after each region, so `rest` is the data area read sequentially
    c.check("t", ["rest"], TABLE[9:])
    # regions beyond the sequential data extend the output with zero padding
    c = case("table", "table_sparse")
    c.write("out", Rec("Table", entries=[Rec("Entry", offset=12, text="x")], rest=b""))
    c.check("out", ["len"], 15)
    c.bytes_equal("out", bytes([1, 0, 0, 0, 12, *bytes(7), 0, 1, *b"x"]))
    c.read_var("back", "out")
    c.check("back", ["entries", 0, "text"], "x")

    c = case("trailer", "trailer")
    c.round_trip("t", TRAILER)
    c.check("t", ["version"], 7)
    c.check("t", ["body"], b"hello")
    c.check("t", ["section", "check"], 0x1234)
    c.check("t", ["section", "data"], b"abc")
    # lengths are derived when writing
    c = case("trailer", "trailer_derived")
    c.write("out", Rec("Trailer", version=1, body=b"xy", section=Rec("Section", check=9, data=b"")))
    c.bytes_equal("out", bytes([*b"xy", 3, 0, 0, 9, *b"FT", 0, 2, 1]))
    c.read_var("back", "out")
    c.check("back", ["version"], 1)
    c.check("back", ["body"], b"xy")
    c.check("back", ["section", "check"], 9)
    c.check("back", ["section", "data"], b"")
    c = case("trailer", "trailer_errors")
    # shorter than the footer distance: can't seek before the start (the crate asserts the node)
    c.read_err(TRAILER[:3], "before_start", "footer", 0)
    # bad footer magic (the crate asserts only an error)
    bad = bytearray(TRAILER)
    bad[12] = ord("X")
    c.read_err(bytes(bad), "magic", "footer_magic", 14)
    # section data shorter than the section minus its trailer: not fully consumed (the crate asserts the node)
    bad = bytearray(TRAILER)
    bad[9] = 2
    c.read_err(bytes(bad), "unconsumed", "section", 6)

    c = case("sized_at", "sized_at")
    c.round_trip("t", bytes([9, 3, 7, 8, 8]))
    c.check("t", ["pad"], 9)
    c.check("t", ["section", "first"], 7)
    c.check("t", ["section", "rest"], bytes([7, 8, 8]))

    c = case("zip", "zip")
    c.round_trip("z", ZIP)
    # the comment contains the EOCD signature; that candidate (nearest the end) doesn't consume exactly to the end,
    # so the real record is used
    c.check("z", ["eocd", "comment"], b"note PK\x05\x06 fake")
    c.check("z", ["eocd", "disk_entries"], 2)
    c.check("z", ["cd_offset"], 102)
    c.check("z", ["cd_size"], 106)
    c.check("z", ["entries", "len"], 2)
    a = ["entries", 0]
    c.check("z", a + ["name"], b"a.txt")
    c.check("z", a + ["method"], 0)
    c.check("z", a + ["local_offset"], 0)
    c.check("z", a + ["local", "name"], b"a.txt")
    c.check("z", a + ["local", "data"], b"hello zip\n")
    c.check("z", a + ["size"], 10)
    c.check("z", a + ["crc"], zlib.crc32(b"hello zip\n"))
    b = ["entries", 1]
    c.check("z", b + ["name"], b"dir/b.txt")
    c.check("z", b + ["method"], 8)
    c.check("z", b + ["local_offset"], 45)
    c.check("z", b + ["size"], 260)
    c.check("z", b + ["local", "data", "len"], 18)
    # a different comment length moves the EOCD; lengths are derived (the EOCD, scanned for, is written last)
    comment = b"PK\x05\x06PK\x05\x06"
    c.modify_path("z2", "z", ["eocd", "comment"], comment)
    c.write_var("out", "z2")
    c.check("out", ["len"], len(ZIP) - 14 + 8)
    c.bytes_equal("out", ZIP[:-16] + len(comment).to_bytes(2, "little") + comment)
    c.read_var("back", "out")
    c.check("back", ["eocd", "comment"], comment)
    c.check("back", ["eocd", "disk_entries"], 2)
    c.check("back", ["cd_offset"], 102)
    c.check("back", ["cd_size"], 106)
    c.check("back", ["entries", 0, "local", "data"], b"hello zip\n")
    c.check("back", ["entries", 1, "local", "data", "len"], 18)
    c = case("zip", "zip_errors")
    # trailing garbage: no candidate's comment reaches exactly to the end
    c.read_err(ZIP + b"\x00", "not_found", "eocd", 0)
    # no signature at all
    c.read_err(b"not a zip file at all, just text", "not_found", "eocd", 0)
    # empty
    c.read_err(b"", "not_found", "eocd", 0)

    c = case("sized_scan", "sized_scan")
    # the region ends before `after`, so the search starts there
    c.round_trip("t", bytes([5, 1, *b"END", 9, 7]))
    c.check("t", ["section", "lead"], 1)
    c.check("t", ["section", "value"], 9)
    c.check("t", ["after"], 7)
    # sequential contents must end where the scanned region starts (the crate asserts the node)
    c.read_err(bytes([6, 1, 2, *b"END", 9, 7]), "unconsumed", "section", 1)

    # bench_msg: the crate's benchmark value (it asserts the original and current generators agree)
    c = case("bench_msg", "bench_msg")
    c.write("out", _bench_value())
    c.bytes_equal("out", _bench_bytes())
    c.read_var("back", "out")
    for field, value in [("version", 3), ("compressed", 1), ("priority", 5), ("kind", 9)]:
        c.check("back", [field], value)
    c.check("back", ["records", "len"], 16)
    c.check("back", ["records", 3, "id"], 21)
    c.check("back", ["records", 3, "payload", ("var", "Label"), "text"], "label-3")
    c.check("back", ["records", 4, "payload", ("var", "Point"), "x"], -12)
    c.check("back", ["records", 4, "payload", ("var", "Point"), "y"], 44)
    c.write_var("again", "back")
    c.bytes_equal("again", _bench_bytes())


def setup(builder, fns):
    """`inarybay_dynamic_test.setup` with functions over a schema's model types (`Fns.late_func`): every function is
    declared first, a schema's late functions are implemented between its model (and graph) and its schema, the
    set is finished after the last schema and before the codecs are built. Yields (statements, mirrors)."""
    blk = [
        builder.let("tm", builder.import_local("tm", themodel.FILE)),
        builder.let("tmd", builder.import_local("tmd", themodel_dynamic.FILE)),
        builder.let("ib", builder.import_local("ib", inarybay.FILE)),
        builder.let("ibd", builder.import_local("ibd", inarybay_dynamic.FILE)),
        builder.let("d", builder.define()),
        builder.option_type_let(),
        *fns.decls,
        *fns.stmts,
    ]
    mirrors = {}
    for name, build in inarybay_formats.CASES.items():
        m = iby_mirror.Mirror(builder, name, fns.names)
        head, schema = iby_mirror.run_parts(m, build)
        blk += head
        blk.append(
            builder.let("g_" + name, builder.call(builder.field(builder.use("tmd"), "build"), builder.use(name + "_m")))
        )
        blk += fns.late.get(name, [])
        blk += schema
        mirrors[name] = m
    blk.append(builder.finish(builder.use("d")))
    exports = []
    for name, m in mirrors.items():
        blk.append(
            builder.let(
                "c_" + name,
                builder.call(
                    builder.field(builder.use("ibd"), "build"),
                    builder.record(entry("schema", builder.use(name + "_s")), entry("graph", builder.use("g_" + name))),
                ),
            )
        )
        exports += [
            entry("c_" + name, builder.use("c_" + name)),
            entry("g_" + name, builder.use("g_" + name)),
        ] + iby_mirror.exports(m)
    blk.append(builder.return_(builder.record(*exports)))
    return blk, mirrors


def module(builder):
    return iby_fns.test_module(builder, functions(builder), setup, cases)


def expected_text(builder):
    """The expected log: the lines the crate's assertions call for."""
    return iby_fns.expected_log(builder, functions(builder), setup, cases)


def _websocket_cases(case):
    """The websocket tests."""
    c = case("websocket", "websocket_masked")
    c.round_trip("f", bytes([0x81, 0x85, 0x37, 0xFA, 0x21, 0x3D, 0x7F, 0x9F, 0x4D, 0x51, 0x58]))
    c.check("f", ["fin"], True)
    c.check("f", ["rsv"], 0)
    c.check("f", ["opcode"], 1)
    c.check("f", ["mask", "some"], bytes([0x37, 0xFA, 0x21, 0x3D]))
    c.check_variant("f", ["ext"], "Small")
    c.check("f", ["payload"], bytes([0x7F, 0x9F, 0x4D, 0x51, 0x58]))
    c = case("websocket", "websocket_unmasked")
    c.round_trip("f", bytes([0x81, 0x05, *b"Hello"]))
    c.check("f", ["mask"], None)
    c.check("f", ["payload"], b"Hello")
    c = case("websocket", "websocket_u16")
    c.round_trip("f", bytes([0x82, 0x7E, 0x01, 0x00, *range(256)]))
    c.check("f", ["opcode"], 2)
    c.check_variant("f", ["ext"], "U16")
    c.check("f", ["payload", "len"], 256)
    c = case("websocket", "websocket_u64")
    long_frame = bytes([0x82, 0x7F, 0, 0, 0, 0, 0, 0, 0, 3, 1, 2, 3])
    c.round_trip("f", long_frame)
    c.check_variant("f", ["ext"], "U64")
    c.check("f", ["payload"], bytes([1, 2, 3]))
    # the crate asserts only an error; the payload starts at 10
    c.read_err(long_frame[:-1], "eof", "payload", 10)
    # a payload too long for the chosen length encoding
    c.write_err(
        Rec(
            "Frame",
            fin=True,
            rsv=0,
            opcode=2,
            ext=Var("ExtLen", "Small", Rec("ExtSmall")),
            mask=None,
            payload=bytes(200),
        ),
        "custom",
        "small_widen",
    )
