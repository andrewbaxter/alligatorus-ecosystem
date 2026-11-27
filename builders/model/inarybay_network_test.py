"""inarybay_network_test.atz: the crate's network protocol tests (crate_tests/src/network.rs) and its tests over real
captured traffic (crate_tests/src/real.rs) over the schemas of inarybay_network.py on the dynamic target: vectors
and captures read and written back byte for byte, the crate's assertions on the values read, its modified values
written and read back, its write and read error cases. The custom nodes' code is the target functions defined here
(the crate's `quote!` closures, as the generator's calling convention takes them: inarybay_dynamic.py); functions
over a schema's model types are defined after its model's graph is built, before its schema (inarybay_mirror.run_parts).
The captures are the crate's (crate_tests/captures, copied to inarybay_captures/), read when building.

A crate test comparing whole values (`read(write(v)) == v`) is ported as: the value read back from the written
bytes writes the same bytes again (`same`), which the round trips of the read values make a value equality.
Skipped: the async test (no async here) and the crate's codegen variants (simple errors, unbuffered writes): their
assertions are those of the plain schema, run here once. Error cases assert the code and node (never message text);
where the crate asserts only `is_err`, the code, node and offset are the ones the crate's algorithm gives.
tests/model/inarybay_network_test.att compares the log with the lines the crate's assertions call for
(`expected_text`)."""

import itertools
import os

from ..source_builder import entry
from ..target_builder import body, return_method
from . import (
    inarybay_dynamic_test,
    inarybay_functions,
    inarybay_mirror,
    inarybay,
    inarybay_dynamic,
    inarybay_network,
    themodel,
    themodel_dynamic,
)
from .inarybay_check import Case, _path_text, text_of
from .inarybay_functions import Functions
from .inarybay_mirror import Record, Variant

QUALIFIER = "inarybay_network_test"

CAPTURES = os.path.join(os.path.dirname(__file__), "inarybay_captures")


def _capture(name):
    with open(os.path.join(CAPTURES, name), "rb") as file:
        return file.read()


# crate_tests/src/vectors.rs
ETH_IPV4_UDP = bytes.fromhex(
    "ffffffffffff00053c048d5908004500003d1c464000401126ddc0a8010a5db8d822cf080035002912341234010000010000"
    "0000000003777777076578616d706c6503636f6d0000010001"
)
ETH_VLAN_IPV6_TCP = bytes.fromhex(
    "ffffffffffff00053c048d598100b06486dd62e123450018064020010db800000000000000000000000120010db800000000"
    "000000000000000201bbc73811223344000000006002faf0abcd0000020405b4"
)
ETH_QINQ_IPV4_ICMP = bytes.fromhex(
    "ffffffffffff00053c048d5988a8600a810000c808004500002c1c460000400166fec0a8010a5db8d8220800b4ac00010007"
    "6162636465666768696a6b6c6d6e6f70"
)
ETH_ARP = bytes.fromhex(
    "ffffffffffff00053c048d590806000108000604000100053c048d59c0a8010a000000000000c0a801010000000000000000"
    "00000000000000000000"
)
DNS_RESPONSE = bytes.fromhex(
    "beef8180000100030000000103777777076578616d706c6503636f6d0000010001c00c000500010000012c0002c010c01000"
    "0100010000012c00045db8d822c010001c00010000012c001026062800022000010248189325c81946c01000100001000000"
    "3c00120b763d73706631202d616c6c0568656c6c6f"
)
NTP_RESPONSE = bytes.fromhex(
    "240206e900000b2e00000c4147505300e7c0a8c110000000e7c0a8c320000000e7c0a8c330000000e7c0a8c340000000"
)
DHCP_DISCOVER = bytes.fromhex(
    "010106003903f326000080000000000000000000000000000000000000053c048d5900000000000000000000000000000000"
    + "00" * 150
    + "000000000000000000000000000000000000000000000000000000000000000000000000638253633501013d070100053c04"
    "8d593204c0a801640c05686f73743137040103060f0000ff0000000000000000000000000000000000000000000000000000"
)
TLS_CLIENT_HELLO = bytes.fromhex(
    "160301007c010000780303000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f20646566676869"
    "6a6b6c6d6e6f707172737475767778797a7b7c7d7e7f80818283000813011302c02bc02f0100002700000010000e00000b65"
    "78616d706c652e636f6d002b00050403040303000a00060004001d0017"
)
H2_CLIENT_START = bytes.fromhex(
    "505249202a20485454502f322e300d0a0d0a534d0d0a0d0a0000120400000000000001000100000003000003e80004006000"
    "0000000408000000000000ef000100000806000000000070696e67706f6e6700000f010500000001828684418aa0e41d139d"
    "09b8f01e07"
)

# crate_tests/src/captures.rs
HTTP_REQUEST_CURL = _capture("http_request_curl.bin")
HTTP_RESPONSE_PYTHON = _capture("http_response_python.bin")
TLS13_CLIENT = _capture("tls13_client.bin")
TLS13_SERVER = _capture("tls13_server.bin")
TLS12_CLIENT = _capture("tls12_client.bin")
TLS12_SERVER = _capture("tls12_server.bin")
SERVER_CERT_DER = _capture("server_cert.der")
# not captured: the chunked example of MDN's Transfer-Encoding page, with a trailer
HTTP_RESPONSE_CHUNKED = (
    b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nTransfer-Encoding: chunked\r\n\r\n7\r\nMozilla\r\n9\r\nDeveloper"
    b"\r\n7\r\nNetwork\r\n0\r\nExpires: Wed, 21 Oct 2015 07:28:00 GMT\r\n\r\n"
)


def first_record(stream):
    """The first record of a TLS stream (the crate's `captures::first_record`)."""
    return stream[: 5 + int.from_bytes(stream[3:5], "big")]


# char::is_whitespace (Rust's `str::trim`): the code points' UTF-8 encodings
WHITESPACE = [
    chr(code_point).encode("utf-8")
    for code_point in [
        *range(0x09, 0x0E),
        0x20,
        0x85,
        0xA0,
        0x1680,
        *range(0x2000, 0x200B),
        0x2028,
        0x2029,
        0x202F,
        0x205F,
        0x3000,
    ]
]


def _ubyte_of(builder, number):
    return builder.module_builder.as_(builder.number(number), builder.module_builder.builtin("types", "ubyte"))


def _ushort_of(builder, number):
    return builder.module_builder.as_(builder.number(number), builder.module_builder.builtin("types", "ushort"))


def _ulong_of(builder, number):
    return builder.module_builder.as_(builder.number(number), builder.module_builder.builtin("types", "ulong"))


def tuple_type(builder, *types):
    return builder.call(
        builder.module_builder.builtin("types", "tuple"), builder.list_new(builder.module_builder.eval_type(), *types)
    )


def model_type(builder, case, name):
    """At the setup block's level: the target type of the declared type `name` of the case's model."""
    return builder.call_method(builder.use("graph_" + case), "type", builder.use(f"{case}_handle_{name}"))


def _make(builder, case, union, variant, payload):
    """In a body: the union value of the case's variant over `payload`."""
    return builder.call(
        builder.lower(builder.field(builder.use("themodel_dynamic"), "make")),
        builder.tuple(
            builder.lower(builder.use("graph_" + case)),
            builder.lower(builder.use(f"{case}_variant_{union}_{variant}")),
            payload,
        ),
    )


def helpers(functions):
    """Byte and text helpers of the HTTP functions."""
    builder, library = functions.builder, functions.library
    ubyte = library.ubyte_type()
    bytes_type = library.ubytes_type()
    argument = builder.use("arg")
    tuple_element = library.tuple_element
    int_type = library.int_type()
    ulong = builder.module_builder.builtin("types", "ulong")
    functions.plain(
        "utf8",
        library.string_type(),
        bytes_type,
        builder.sequence(
            builder.let("__out", library.new_list(ubyte)),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), argument),
                "__signed_byte",
                builder.push(builder.use("__out"), builder.call_method(builder.use("__signed_byte"), "wrap", ubyte)),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    functions.plain(
        "text",
        bytes_type,
        library.option_type(library.string_type()),
        builder.sequence(
            builder.let("__signed", library.new_list(builder.module_builder.types_byte())),
            builder.foreach(
                argument,
                "__byte",
                builder.push(
                    builder.use("__signed"),
                    builder.call_method(builder.use("__byte"), "wrap", builder.module_builder.types_byte()),
                ),
            ),
            builder.return_(builder.call(builder.eval_builtin("str_from_utf8"), builder.use("__signed"))),
        ),
    )
    # slice((bytes, start, end))
    functions.plain(
        "slice",
        tuple_type(builder, bytes_type, int_type, int_type),
        bytes_type,
        builder.sequence(
            builder.let("__out", library.new_list(ubyte)),
            builder.let("__index", tuple_element(argument, 1)),
            library.while_(
                "__loop",
                builder.module_builder.operator_lt(builder.use("__index"), tuple_element(argument, 2)),
                builder.push(builder.use("__out"), library.get(tuple_element(argument, 0), builder.use("__index"))),
                builder.increment(builder.use("__index")),
            ),
            builder.return_(builder.use("__out")),
        ),
    )

    # equal_ignore_ascii_case((a, b)): ASCII case-insensitive equality (`eq_ignore_ascii_case`)
    def low(byte):
        return builder.if_else(
            library.and_(
                builder.module_builder.operator_ge(byte, _ubyte_of(builder, 65)),
                builder.module_builder.operator_le(byte, _ubyte_of(builder, 90)),
            ),
            builder.module_builder.operator_add(byte, _ubyte_of(builder, 32)),
            byte,
        )

    functions.plain(
        "equal_ignore_ascii_case",
        tuple_type(builder, bytes_type, bytes_type),
        library.bool_type(),
        body(
            builder,
            builder.if_only(
                builder.not_(
                    builder.equal(
                        library.length(tuple_element(argument, 0)), library.length(tuple_element(argument, 1))
                    )
                ),
                return_method(builder, library.false()),
            ),
            library.for_range(
                "__loop",
                "__index",
                library.length(tuple_element(argument, 0)),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            low(library.get(tuple_element(argument, 0), builder.use("__index"))),
                            low(library.get(tuple_element(argument, 1), builder.use("__index"))),
                        )
                    ),
                    return_method(builder, library.false()),
                ),
            ),
            return_method(builder, library.true()),
        ),
    )

    def matches(bytes_, at, pattern):
        condition = library.true()
        for i in reversed(range(len(pattern))):
            condition = library.and_(
                builder.equal(
                    library.get(bytes_, builder.module_builder.operator_add(at, builder.int_of(i))),
                    _ubyte_of(builder, pattern[i]),
                ),
                condition,
            )
        return condition

    # whitespace_at((bytes, i, end)): the length of the whitespace code point at i (before end), 0 for none
    functions.plain(
        "whitespace_at",
        tuple_type(builder, bytes_type, int_type, int_type),
        int_type,
        body(
            builder,
            *[
                builder.if_only(
                    library.and_(
                        builder.module_builder.operator_le(
                            builder.module_builder.operator_add(
                                tuple_element(argument, 1), builder.int_of(len(whitespace))
                            ),
                            tuple_element(argument, 2),
                        ),
                        matches(tuple_element(argument, 0), tuple_element(argument, 1), whitespace),
                    ),
                    return_method(builder, builder.int_of(len(whitespace))),
                )
                for whitespace in WHITESPACE
            ],
            return_method(builder, builder.int_of(0)),
        ),
    )
    # whitespace_before((bytes, start, j)): the length of the whitespace code point ending at j (after start), 0 for
    # none
    functions.plain(
        "whitespace_before",
        tuple_type(builder, bytes_type, int_type, int_type),
        int_type,
        body(
            builder,
            *[
                builder.if_only(
                    library.and_(
                        builder.module_builder.operator_ge(
                            builder.module_builder.operator_sub(
                                tuple_element(argument, 2), builder.int_of(len(whitespace))
                            ),
                            tuple_element(argument, 1),
                        ),
                        matches(
                            tuple_element(argument, 0),
                            builder.module_builder.operator_sub(
                                tuple_element(argument, 2), builder.int_of(len(whitespace))
                            ),
                            whitespace,
                        ),
                    ),
                    return_method(builder, builder.int_of(len(whitespace))),
                )
                for whitespace in WHITESPACE
            ],
            return_method(builder, builder.int_of(0)),
        ),
    )
    # trim(bytes): without leading and trailing whitespace (`str::trim` over UTF-8 text)
    functions.plain(
        "trim",
        bytes_type,
        bytes_type,
        builder.sequence(
            builder.let("__start", builder.int_of(0)),
            builder.let("__end", library.length(argument)),
            builder.module_builder.labeled(
                "__leading",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.let(
                            "__length",
                            functions.call("whitespace_at", argument, builder.use("__start"), builder.use("__end")),
                        ),
                        builder.if_only(
                            builder.equal(builder.use("__length"), builder.int_of(0)),
                            builder.module_builder.return_label("__leading"),
                        ),
                        builder.module_builder.set(
                            builder.use("__start"),
                            builder.module_builder.operator_add(builder.use("__start"), builder.use("__length")),
                        ),
                    )
                ),
            ),
            builder.module_builder.labeled(
                "__trailing",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.let(
                            "__length",
                            functions.call("whitespace_before", argument, builder.use("__start"), builder.use("__end")),
                        ),
                        builder.if_only(
                            builder.equal(builder.use("__length"), builder.int_of(0)),
                            builder.module_builder.return_label("__trailing"),
                        ),
                        builder.module_builder.set(
                            builder.use("__end"),
                            builder.module_builder.operator_sub(builder.use("__end"), builder.use("__length")),
                        ),
                    )
                ),
            ),
            builder.return_(functions.call("slice", argument, builder.use("__start"), builder.use("__end"))),
        ),
    )
    # parse((bytes, radix)): an unsigned 64-bit integer (Rust's `u64::from_str_radix`: an optional `+`, then at
    # least one digit of the radix, without overflow), none when it is not one
    byte = builder.use("__character")
    digit = builder.if_else(
        library.and_(
            builder.module_builder.operator_ge(byte, _ubyte_of(builder, 48)),
            builder.module_builder.operator_le(byte, _ubyte_of(builder, 57)),
        ),
        builder.module_builder.operator_sub(builder.call_method(byte, "wrap", ulong), _ulong_of(builder, 48)),
        builder.if_else(
            library.and_(
                builder.module_builder.operator_ge(byte, _ubyte_of(builder, 97)),
                builder.module_builder.operator_le(byte, _ubyte_of(builder, 122)),
            ),
            builder.module_builder.operator_sub(builder.call_method(byte, "wrap", ulong), _ulong_of(builder, 87)),
            builder.if_else(
                library.and_(
                    builder.module_builder.operator_ge(byte, _ubyte_of(builder, 65)),
                    builder.module_builder.operator_le(byte, _ubyte_of(builder, 90)),
                ),
                builder.module_builder.operator_sub(builder.call_method(byte, "wrap", ulong), _ulong_of(builder, 55)),
                _ulong_of(builder, 99),
            ),
        ),
    )
    parsed, radix = tuple_element(argument, 0), tuple_element(argument, 1)
    functions.plain(
        "parse",
        tuple_type(builder, bytes_type, ulong),
        library.option_type(ulong),
        body(
            builder,
            builder.let("__index", builder.int_of(0)),
            builder.if_only(
                library.and_(
                    library.nonempty(parsed), builder.equal(library.first(parsed), _ubyte_of(builder, ord("+")))
                ),
                builder.module_builder.set(builder.use("__index"), builder.int_of(1)),
            ),
            builder.if_only(
                builder.equal(builder.use("__index"), library.length(parsed)),
                return_method(builder, library.none(ulong)),
            ),
            builder.let("__value", _ulong_of(builder, 0)),
            builder.let(
                "__max",
                builder.call_method(
                    builder.module_builder.as_(builder.number(-1), builder.module_builder.types_long()), "wrap", ulong
                ),
            ),
            library.while_(
                "__loop",
                builder.module_builder.operator_lt(builder.use("__index"), library.length(parsed)),
                builder.let("__character", library.get(parsed, builder.use("__index"))),
                builder.let("__digit", digit),
                builder.if_only(
                    builder.module_builder.operator_ge(builder.use("__digit"), radix),
                    return_method(builder, library.none(ulong)),
                ),
                builder.if_only(
                    builder.module_builder.operator_gt(
                        builder.use("__value"),
                        builder.module_builder.operator_div(
                            builder.module_builder.operator_sub(builder.use("__max"), builder.use("__digit")), radix
                        ),
                    ),
                    return_method(builder, library.none(ulong)),
                ),
                builder.module_builder.set(
                    builder.use("__value"),
                    builder.module_builder.operator_add(
                        builder.module_builder.operator_mul(builder.use("__value"), radix), builder.use("__digit")
                    ),
                ),
                builder.increment(builder.use("__index")),
            ),
            return_method(builder, library.some(ulong, builder.use("__value"))),
        ),
    )

    # from_hex(text): the bytes of lowercase hex digits (the tests' inputs: a string constant is far smaller code than
    # a list of byte literals)
    def hex_digit_value(digit):
        return builder.if_else(
            builder.module_builder.operator_le(digit, _ubyte_of(builder, 57)),
            builder.module_builder.operator_sub(digit, _ubyte_of(builder, 48)),
            builder.module_builder.operator_sub(digit, _ubyte_of(builder, 87)),
        )

    functions.plain(
        "from_hex",
        library.string_type(),
        bytes_type,
        builder.sequence(
            builder.let("__digits", functions.call("utf8", argument)),
            builder.let("__out", library.new_list(ubyte)),
            library.for_range(
                "__loop",
                "__index",
                builder.module_builder.operator_div(library.length(builder.use("__digits")), builder.int_of(2)),
                builder.push(
                    builder.use("__out"),
                    builder.module_builder.operator_add(
                        builder.module_builder.operator_mul(
                            hex_digit_value(
                                library.get(
                                    builder.use("__digits"),
                                    builder.module_builder.operator_mul(builder.use("__index"), builder.int_of(2)),
                                )
                            ),
                            _ubyte_of(builder, 16),
                        ),
                        hex_digit_value(
                            library.get(
                                builder.use("__digits"),
                                builder.module_builder.operator_add(
                                    builder.module_builder.operator_mul(builder.use("__index"), builder.int_of(2)),
                                    builder.int_of(1),
                                ),
                            )
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    # hex(value): lowercase hex digits (`format!("{:x}")`)
    nibble = builder.call_method(
        builder.module_builder.operator_mod(builder.use("__value"), _ulong_of(builder, 16)), "wrap", ubyte
    )
    functions.plain(
        "hex",
        ulong,
        bytes_type,
        body(
            builder,
            builder.if_only(
                builder.equal(argument, _ulong_of(builder, 0)),
                return_method(builder, library.new_list(ubyte, _ubyte_of(builder, ord("0")))),
            ),
            builder.let("__reversed", library.new_list(ubyte)),
            builder.let("__value", argument),
            library.while_(
                "__loop",
                builder.module_builder.operator_gt(builder.use("__value"), _ulong_of(builder, 0)),
                builder.let("__nibble", nibble),
                builder.push(
                    builder.use("__reversed"),
                    builder.if_else(
                        builder.module_builder.operator_lt(builder.use("__nibble"), _ubyte_of(builder, 10)),
                        builder.module_builder.operator_add(builder.use("__nibble"), _ubyte_of(builder, 48)),
                        builder.module_builder.operator_add(builder.use("__nibble"), _ubyte_of(builder, 87)),
                    ),
                ),
                builder.module_builder.set(
                    builder.use("__value"),
                    builder.module_builder.operator_div(builder.use("__value"), _ulong_of(builder, 16)),
                ),
            ),
            builder.let("__out", library.new_list(ubyte)),
            builder.let("__index", library.length(builder.use("__reversed"))),
            library.while_(
                "__loop_2",
                builder.module_builder.operator_gt(builder.use("__index"), builder.int_of(0)),
                builder.module_builder.set(
                    builder.use("__index"),
                    builder.module_builder.operator_sub(builder.use("__index"), builder.int_of(1)),
                ),
                builder.push(builder.use("__out"), library.get(builder.use("__reversed"), builder.use("__index"))),
            ),
            return_method(builder, builder.use("__out")),
        ),
    )


def functions(builder):
    functions = Functions(builder, QUALIFIER)
    library = functions.library
    ubyte = library.ubyte_type()
    ushort = builder.module_builder.builtin("types", "ushort")
    ulong = builder.module_builder.builtin("types", "ulong")
    bytes_type = library.ubytes_type()
    int_type = library.int_type()
    inputs = builder.field(builder.use("arg"), "inputs")
    argument_value = builder.field(builder.use("arg"), "value")
    context = builder.field(builder.use("arg"), "context")
    no_context = entry("context", builder.tuple())
    helpers(functions)
    # ethernet: the UDP payload length (the UDP length less its 8 byte header), and back
    functions.function(
        "minus8_read",
        [entry("inputs", ushort), no_context],
        ushort,
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_lt(inputs, _ushort_of(builder, 8)),
                functions.throw("length below header size"),
            ),
            return_method(builder, builder.module_builder.operator_sub(inputs, _ushort_of(builder, 8))),
        ),
    )
    functions.function(
        "minus8_write",
        [entry("value", ushort), no_context],
        ushort,
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_gt(argument_value, _ushort_of(builder, 0xFFFF - 8)),
                functions.throw("length too large"),
            ),
            return_method(builder, builder.module_builder.operator_add(argument_value, _ushort_of(builder, 8))),
        ),
    )
    # ethernet: a header length in 32-bit words to the options' length after the 20 byte fixed header, and back
    functions.function(
        "words_read",
        [entry("inputs", ubyte), no_context],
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
        "words_write",
        [entry("value", ubyte), no_context],
        ubyte,
        body(
            builder,
            builder.if_only(
                library.or_(
                    builder.not_(
                        builder.equal(
                            builder.module_builder.operator_mod(argument_value, _ubyte_of(builder, 4)),
                            _ubyte_of(builder, 0),
                        )
                    ),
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
    # ethernet: the IPv4 payload length (the total length less the header length, the IHL in context), and back
    header = builder.module_builder.operator_mul(builder.call_method(context, "wrap", ushort), _ushort_of(builder, 4))
    functions.function(
        "ip4_payload_length_read",
        [entry("inputs", ushort), entry("context", ubyte)],
        ushort,
        body(
            builder,
            builder.let("__header_length", header),
            builder.if_only(
                builder.module_builder.operator_lt(inputs, builder.use("__header_length")),
                functions.throw("total length below header length"),
            ),
            return_method(builder, builder.module_builder.operator_sub(inputs, builder.use("__header_length"))),
        ),
    )
    functions.function(
        "ip4_payload_length_write",
        [entry("value", ushort), entry("context", ubyte)],
        ushort,
        body(
            builder,
            builder.let(
                "__total",
                builder.module_builder.operator_add(
                    builder.call_method(argument_value, "wrap", int_type),
                    builder.module_builder.operator_mul(
                        builder.call_method(context, "wrap", int_type), builder.int_of(4)
                    ),
                ),
            ),
            builder.if_only(
                builder.module_builder.operator_gt(builder.use("__total"), builder.int_of(0xFFFF)),
                functions.throw("packet too long"),
            ),
            return_method(builder, builder.call_method(builder.use("__total"), "wrap", ushort)),
        ),
    )
    # dns: a compression pointer's 14-bit offset from its two parts, and back
    functions.function(
        "dns_pointer_read",
        [entry("inputs", tuple_type(builder, ubyte, ubyte)), no_context],
        ushort,
        builder.sequence(
            builder.return_(
                builder.module_builder.operator_add(
                    builder.module_builder.operator_mul(
                        builder.call_method(library.tuple_element(inputs, 0), "wrap", ushort), _ushort_of(builder, 256)
                    ),
                    builder.call_method(library.tuple_element(inputs, 1), "wrap", ushort),
                )
            )
        ),
    )
    functions.function(
        "dns_pointer_write",
        [entry("value", ushort), no_context],
        tuple_type(builder, ubyte, ubyte),
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_ge(argument_value, _ushort_of(builder, 0x4000)),
                functions.throw("compression pointer offset must be below 0x4000"),
            ),
            return_method(
                builder,
                builder.module_builder.as_(
                    builder.tuple(
                        builder.call_method(
                            builder.module_builder.operator_div(argument_value, _ushort_of(builder, 256)), "wrap", ubyte
                        ),
                        builder.call_method(
                            builder.module_builder.operator_mod(argument_value, _ushort_of(builder, 256)), "wrap", ubyte
                        ),
                    ),
                    builder.lower(tuple_type(builder, ubyte, ubyte)),
                ),
            ),
        ),
    )
    # dhcp: the option list ends with the End option
    if "dhcp" in inarybay_network.CASES:
        functions.function(
            "dhcp_is_end",
            [entry("context", model_type(builder, "dhcp", "DhcpOption"))],
            library.bool_type(),
            builder.sequence(
                builder.return_(builder.match_of(context, "__option", library.false(), entry("End", library.true())))
            ),
        )
    # http: a header name, its first byte read as the line's tag
    functions.function(
        "header_name_read",
        [entry("inputs", tuple_type(builder, ubyte, bytes_type)), no_context],
        library.string_type(),
        builder.sequence(
            builder.let("__bytes", library.new_list(ubyte, library.tuple_element(inputs, 0))),
            builder.foreach(
                library.tuple_element(inputs, 1),
                "__character",
                builder.push(builder.use("__bytes"), builder.use("__character")),
            ),
            builder.return_(
                builder.match_of(
                    functions.call("text", builder.use("__bytes")),
                    "__text",
                    None,
                    entry("some", builder.use("__text")),
                    entry("none", functions.throw("header name isn't utf8")),
                )
            ),
        ),
    )
    bad_name = [ord(character) for character in ":\r\n \t"]

    def any_of(byte, candidates):
        """`byte` is one of the bytes `candidates`."""
        return (
            library.or_(builder.equal(byte, _ubyte_of(builder, candidates[0])), any_of(byte, candidates[1:]))
            if len(candidates) > 1
            else builder.equal(byte, _ubyte_of(builder, candidates[0]))
        )

    functions.function(
        "header_name_write",
        [entry("value", library.string_type()), no_context],
        tuple_type(builder, ubyte, bytes_type),
        builder.sequence(
            builder.let("__bytes", functions.call("utf8", argument_value)),
            builder.if_only(
                library.empty(builder.use("__bytes")),
                functions.throw("header names must be non-empty tokens (no whitespace, ':', CR or LF)"),
            ),
            builder.foreach(
                builder.use("__bytes"),
                "__character",
                builder.if_only(
                    any_of(builder.use("__character"), bad_name),
                    functions.throw("header names must be non-empty tokens (no whitespace, ':', CR or LF)"),
                ),
            ),
            builder.return_(
                builder.module_builder.as_(
                    builder.tuple(
                        library.first(builder.use("__bytes")),
                        functions.call(
                            "slice", builder.use("__bytes"), builder.int_of(1), library.length(builder.use("__bytes"))
                        ),
                    ),
                    builder.lower(tuple_type(builder, ubyte, bytes_type)),
                )
            ),
        ),
    )
    functions.function(
        "header_value_read",
        [entry("inputs", bytes_type), no_context],
        library.string_type(),
        builder.sequence(
            builder.let("__index", builder.int_of(0)),
            library.while_(
                "__loop",
                library.and_(
                    builder.module_builder.operator_lt(builder.use("__index"), library.length(inputs)),
                    any_of(library.get(inputs, builder.use("__index")), [ord(" "), ord("\t")]),
                ),
                builder.increment(builder.use("__index")),
            ),
            builder.return_(
                builder.match_of(
                    functions.call(
                        "text", functions.call("slice", inputs, builder.use("__index"), library.length(inputs))
                    ),
                    "__text",
                    None,
                    entry("some", builder.use("__text")),
                    entry("none", functions.throw("header value isn't utf8")),
                )
            ),
        ),
    )
    functions.function(
        "header_value_write",
        [entry("value", library.string_type()), no_context],
        bytes_type,
        builder.sequence(
            builder.let("__bytes", functions.call("utf8", argument_value)),
            builder.foreach(
                builder.use("__bytes"),
                "__character",
                builder.if_only(
                    any_of(builder.use("__character"), [13, 10]),
                    functions.throw("header values can't contain CR or LF"),
                ),
            ),
            builder.let("__out", library.new_list(ubyte, _ubyte_of(builder, ord(" ")))),
            builder.foreach(
                builder.use("__bytes"), "__character", builder.push(builder.use("__out"), builder.use("__character"))
            ),
            builder.return_(builder.use("__out")),
        ),
    )

    def is_name(header, name):
        return functions.call(
            "equal_ignore_ascii_case",
            functions.call("utf8", builder.field(header, "name")),
            functions.call("utf8", builder.string(name)),
        )

    for case in [case_name for case_name in ["http_request", "http_response"] if case_name in inarybay_network.CASES]:
        header_list = model_type(builder, case, "HeaderLine")
        header_type = model_type(builder, case, "Header")
        functions.function(
            f"{case}_line_is_end",
            [entry("context", header_list)],
            library.bool_type(),
            builder.sequence(
                builder.return_(builder.match_of(context, "__line", library.false(), entry("End", library.true())))
            ),
        )
        functions.function(
            f"{case}_headers_read",
            [entry("inputs", builder.list_type(header_list)), no_context],
            builder.list_type(header_type),
            builder.sequence(
                builder.let("__out", library.new_list(builder.lower(header_type))),
                builder.foreach(
                    inputs,
                    "__line",
                    builder.match_of(
                        builder.use("__line"),
                        "__header",
                        None,
                        entry("Field", builder.push(builder.use("__out"), builder.use("__header"))),
                        entry("End", builder.sequence()),
                    ),
                ),
                builder.return_(builder.use("__out")),
            ),
        )
        functions.function(
            f"{case}_headers_write",
            [entry("value", builder.list_type(header_type)), no_context],
            builder.list_type(header_list),
            builder.sequence(
                builder.let("__out", library.new_list(builder.lower(header_list))),
                builder.foreach(
                    argument_value,
                    "__header",
                    builder.push(
                        builder.use("__out"), _make(builder, case, "HeaderLine", "Field", builder.use("__header"))
                    ),
                ),
                builder.push(
                    builder.use("__out"),
                    _make(
                        builder,
                        case,
                        "HeaderLine",
                        "End",
                        builder.module_builder.as_(
                            builder.record(), builder.lower(model_type(builder, case, "EndOfHeaders"))
                        ),
                    ),
                ),
                builder.return_(builder.use("__out")),
            ),
        )
        functions.function(
            f"{case}_body_mode",
            [entry("context", builder.list_type(header_type))],
            ubyte,
            builder.sequence(
                builder.let("__mode", _ubyte_of(builder, 0)),
                builder.foreach(
                    context,
                    "__header",
                    builder.if_else(
                        library.and_(
                            is_name(builder.use("__header"), "transfer-encoding"),
                            functions.call(
                                "equal_ignore_ascii_case",
                                functions.call(
                                    "trim", functions.call("utf8", builder.field(builder.use("__header"), "value"))
                                ),
                                functions.call("utf8", builder.string("chunked")),
                            ),
                        ),
                        builder.module_builder.set(builder.use("__mode"), _ubyte_of(builder, 2)),
                        builder.if_only(
                            library.and_(
                                is_name(builder.use("__header"), "content-length"),
                                builder.equal(builder.use("__mode"), _ubyte_of(builder, 0)),
                            ),
                            builder.module_builder.set(builder.use("__mode"), _ubyte_of(builder, 1)),
                        ),
                    ),
                ),
                builder.return_(builder.use("__mode")),
            ),
        )
        # the first Content-Length header's value
        functions.function(
            f"{case}_content_length",
            [entry("context", builder.list_type(header_type))],
            ulong,
            body(
                builder,
                builder.foreach(
                    context,
                    "__header",
                    builder.if_only(
                        is_name(builder.use("__header"), "content-length"),
                        builder.match_of(
                            functions.call(
                                "parse",
                                functions.call(
                                    "trim", functions.call("utf8", builder.field(builder.use("__header"), "value"))
                                ),
                                _ulong_of(builder, 10),
                            ),
                            "__value",
                            None,
                            entry("some", return_method(builder, builder.use("__value"))),
                            entry("none", functions.throw("invalid content-length")),
                        ),
                    ),
                ),
                functions.throw("invalid content-length"),
            ),
        )
    # http: a chunk's size line (hex digits, extensions after a `;`), and back
    functions.function(
        "chunk_size_read",
        [entry("inputs", bytes_type), no_context],
        ulong,
        builder.sequence(
            builder.let("__end", builder.int_of(0)),
            library.while_(
                "__loop",
                library.and_(
                    builder.module_builder.operator_lt(builder.use("__end"), library.length(inputs)),
                    builder.not_(
                        builder.equal(library.get(inputs, builder.use("__end")), _ubyte_of(builder, ord(";")))
                    ),
                ),
                builder.increment(builder.use("__end")),
            ),
            builder.let("__hex", functions.call("slice", inputs, builder.int_of(0), builder.use("__end"))),
            builder.return_(
                builder.match_of(
                    functions.call("text", builder.use("__hex")),
                    "__text",
                    None,
                    entry(
                        "some",
                        builder.match_of(
                            functions.call(
                                "parse", functions.call("trim", builder.use("__hex")), _ulong_of(builder, 16)
                            ),
                            "__value",
                            None,
                            entry("some", builder.use("__value")),
                            entry("none", functions.throw("invalid chunk size")),
                        ),
                    ),
                    entry("none", functions.throw("invalid chunk size")),
                )
            ),
        ),
    )
    functions.function(
        "chunk_size_write",
        [entry("value", ulong), no_context],
        bytes_type,
        builder.sequence(builder.return_(functions.call("hex", argument_value))),
    )
    functions.function(
        "chunk_has_data",
        [entry("context", ulong)],
        library.bool_type(),
        builder.sequence(builder.return_(builder.not_(builder.equal(context, _ulong_of(builder, 0))))),
    )
    functions.function(
        "chunk_last",
        [entry("context", ulong)],
        library.bool_type(),
        builder.sequence(builder.return_(builder.equal(context, _ulong_of(builder, 0)))),
    )
    # the crate's check is empty: the size read is the size the data takes, nothing more to check
    functions.function(
        "chunk_size_of_check",
        [entry("inputs", ulong), entry("context", library.option_type(bytes_type))],
        None,
        builder.module_builder.labeled("method", builder.module_builder.return_label("method")),
    )
    functions.function(
        "chunk_size_of_compute",
        [entry("context", library.option_type(bytes_type))],
        ulong,
        builder.sequence(
            builder.return_(
                builder.match_of(
                    context,
                    "__chunk",
                    None,
                    entry("some", builder.call_method(library.length(builder.use("__chunk")), "wrap", ulong)),
                    entry("none", _ulong_of(builder, 0)),
                )
            )
        ),
    )
    functions.function(
        "data_chunks_read",
        [entry("inputs", builder.list_type(library.option_type(bytes_type))), no_context],
        builder.list_type(bytes_type),
        builder.sequence(
            builder.let("__out", library.new_list(bytes_type)),
            builder.foreach(
                inputs,
                "__chunk",
                builder.match_of(
                    builder.use("__chunk"),
                    "__data",
                    None,
                    entry("some", builder.push(builder.use("__out"), builder.use("__data"))),
                    entry("none", builder.sequence()),
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    functions.function(
        "data_chunks_write",
        [entry("value", builder.list_type(bytes_type)), no_context],
        builder.list_type(library.option_type(bytes_type)),
        builder.sequence(
            builder.let("__out", library.new_list(library.option_type(bytes_type))),
            builder.foreach(
                argument_value,
                "__chunk",
                builder.push(builder.use("__out"), library.some(bytes_type, builder.use("__chunk"))),
            ),
            builder.push(builder.use("__out"), library.none(bytes_type)),
            builder.return_(builder.use("__out")),
        ),
    )
    # http: a status code (three digits), and back
    functions.function(
        "status_read",
        [entry("inputs", bytes_type), no_context],
        ushort,
        body(
            builder,
            builder.if_only(
                builder.not_(builder.equal(library.length(inputs), builder.int_of(3))),
                functions.throw("invalid status code"),
            ),
            builder.if_only(
                builder.equal(
                    builder.match_of(
                        functions.call("text", inputs),
                        "__text",
                        None,
                        entry("some", library.true()),
                        entry("none", library.false()),
                    ),
                    library.false(),
                ),
                functions.throw("invalid status code"),
            ),
            builder.match_of(
                functions.call("parse", inputs, _ulong_of(builder, 10)),
                "__value",
                None,
                entry(
                    "some",
                    builder.if_only(
                        builder.module_builder.operator_le(builder.use("__value"), _ulong_of(builder, 0xFFFF)),
                        return_method(builder, builder.call_method(builder.use("__value"), "wrap", ushort)),
                    ),
                ),
                entry("none", builder.sequence()),
            ),
            functions.throw("invalid status code"),
        ),
    )
    functions.function(
        "status_write",
        [entry("value", ushort), no_context],
        bytes_type,
        body(
            builder,
            builder.if_only(
                library.or_(
                    builder.module_builder.operator_lt(argument_value, _ushort_of(builder, 100)),
                    builder.module_builder.operator_gt(argument_value, _ushort_of(builder, 999)),
                ),
                functions.throw("status codes have three digits"),
            ),
            return_method(builder, functions.call("utf8", builder.to_string(argument_value))),
        ),
    )
    return functions


def setup(builder, functions):
    """The staged setup statements: each case's model and its graph, the test's target functions (their own
    definition set: they take the graphs' types), each case's schema and codec; the record of what the tests use
    (`codec_<case>`, `graph_<case>`, the types and variant handles, the helpers
    `function_equal_ignore_ascii_case`/`function_utf8`/`function_from_hex`) is returned. Yields (statements,
    mirrors)."""
    block = [
        builder.let("themodel", builder.import_local("themodel", themodel.FILE)),
        builder.let("themodel_dynamic", builder.import_local("themodel_dynamic", themodel_dynamic.FILE)),
        builder.let("inarybay", builder.import_local("inarybay", inarybay.FILE)),
        builder.let("inarybay_dynamic", builder.import_local("inarybay_dynamic", inarybay_dynamic.FILE)),
    ]
    mirrors = {}
    tails = []
    for name, build in inarybay_network.CASES.items():
        mirror = inarybay_mirror.Mirror(builder, name, functions.names)
        head, tail = inarybay_mirror.run_parts(mirror, build)
        block += head
        block.append(
            builder.let(
                "graph_" + name,
                builder.call(builder.field(builder.use("themodel_dynamic"), "build"), builder.use(name + "_model")),
            )
        )
        tails.append((name, tail))
        mirrors[name] = mirror
    block += [
        builder.let("definer", builder.define()),
        builder.option_type_let(),
        *functions.statements,
        *inarybay_dynamic_test.report_functions(builder),
        builder.finish(builder.use("definer")),
    ]
    exports = [
        *inarybay_dynamic_test.report_exports(builder),
        entry("function_equal_ignore_ascii_case", builder.use("function_equal_ignore_ascii_case")),
        entry("function_utf8", builder.use("function_utf8")),
        entry("function_from_hex", builder.use("function_from_hex")),
    ]
    for name, tail in tails:
        block += tail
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
        ] + inarybay_mirror.exports(mirrors[name])
    block.append(builder.return_(builder.record(*exports)))
    return block, mirrors


class Checks:
    """Checks beyond inarybay_check.Case's, over a case's statements: variants, whole lists, values found in lists,
    whole values compared by their bytes, values updated deep inside, a byte list built from a value."""

    def __init__(self, builder, setup):
        self.builder = builder
        self.setup = setup
        self.ids = itertools.count()

    def fresh(self, base):
        return f"__{base}{next(self.ids)}"

    def at(self, test_case, var, path):
        return test_case._at(self.builder.use(var), test_case.types[var], path)

    def variant(self, test_case, var, path, expected):
        """The variant of the union value at `path` is `expected`."""
        builder = self.builder
        expr, type_ = self.at(test_case, var, path)
        names = [variant_name for variant_name, _ in test_case.mirror.unions[type_[1]]]
        test_case._log(
            builder.concatenate(
                builder.string(_path_text(path) + " is "),
                builder.match_of(
                    expr,
                    self.fresh("variant_name"),
                    None,
                    *[entry(variant_name, builder.string_constant(variant_name)) for variant_name in names],
                ),
            )
        )
        test_case.expected.append(f"{test_case.label}: {_path_text(path)} is {expected}")

    def list_(self, test_case, var, path, values):
        """The list at `path` is `values` (its length, then each element)."""
        test_case.check(var, path + ["len"], len(values))
        for i, value in enumerate(values):
            test_case.check(var, path + [i], value)

    def same(self, test_case, first, second):
        """The byte lists bound as `first` and `second` are equal."""
        builder = self.builder
        test_case._log(
            builder.concatenate(
                builder.string(f"{first} == {second}: "),
                builder.if_else(
                    builder.equal(test_case._hex(builder.use(first)), test_case._hex(builder.use(second))),
                    builder.string_constant("true"),
                    builder.string_constant("false"),
                ),
            )
        )
        test_case.expected.append(f"{test_case.label}: {first} == {second}: true")

    def part(self, test_case, new, var, path):
        """Binds `new` to the value at `path` of `var` (a layer's payload bytes, for the next layer's parser)."""
        expr, type_ = self.at(test_case, var, path)
        test_case.statements.append(self.builder.let(new, expr))
        test_case.types[new] = type_

    def layer(self, test_case, var, data_var, prefix):
        """`var` read by the layer `prefix` from the bytes bound as `data_var`, which it writes again."""
        builder = self.builder
        test_case.read_binding(var, data_var, prefix)
        test_case.write_binding(var + "__rt", var, prefix)
        test_case._log(
            builder.concatenate(
                builder.string(prefix + " "),
                builder.if_else(
                    builder.equal(test_case._hex(builder.use(var + "__rt")), test_case._hex(builder.use(data_var))),
                    builder.string_constant("rt same"),
                    builder.string_constant("rt differs"),
                ),
            )
        )
        test_case.expected.append(f"{test_case.label}: {prefix} rt same")

    def wrap(self, test_case, new, var, path, inner):
        """Binds `new` to `var` with the bytes at `path` (its payload) replaced by the bytes bound as `inner`."""
        self.update(test_case, new, var, path, lambda expr, type_: self.builder.use(inner))

    def same_after_read(self, test_case, out, var, prefix=""):
        """The value read back from the bytes `out` (written from `var`) is `var`'s value: it writes `out` again."""
        back = var + "_back"
        test_case.read_binding(back, out, prefix)
        test_case.write_binding(back + "_out", back, prefix)
        self.same(test_case, back + "_out", out)

    def find(self, test_case, var, path, variant, sub, label, expected):
        """Logs `label` = the value at `sub` in the payload of the first element of the list at `path` that is the
        variant `variant`, or `none` (`expected` the value, as `Case.check` takes it)."""
        builder = self.builder
        list_value, list_type = self.at(test_case, var, path)
        element_type = inarybay_mirror.data_of(list_type[1])
        payload_type = dict(test_case.mirror.unions[element_type[1]])[variant]
        exit_label, element, payload = self.fresh("find_exit"), self.fresh("find_element"), self.fresh("find_payload")
        expr, type_ = test_case._at(builder.use(payload), payload_type, sub)
        test_case._log(
            builder.concatenate(
                builder.string(label + " = "),
                builder.module_builder.labeled(
                    exit_label,
                    builder.sequence(
                        builder.foreach(
                            list_value,
                            element,
                            builder.match_of(
                                builder.use(element),
                                payload,
                                builder.sequence(),
                                entry(
                                    variant, builder.module_builder.return_to(exit_label, test_case._text(expr, type_))
                                ),
                            ),
                        ),
                        builder.module_builder.return_to(exit_label, builder.string_constant("none")),
                    ),
                ),
            )
        )
        test_case.expected.append(f"{test_case.label}: {label} = {text_of(expected)}")

    def contains(self, test_case, var, path, variant, value, label, expected):
        """Logs `label` = whether the list payload of the first `variant` element of the list at `path` contains the
        int `value` (`expected` True or False), `none` without one (`expected` None)."""
        builder = self.builder
        list_value, list_type = self.at(test_case, var, path)
        element_type = inarybay_mirror.data_of(inarybay_mirror.data_of(list_type)[1])
        payload_type = inarybay_mirror.data_of(dict(test_case.mirror.unions[element_type[1]])[variant])
        exit_label, element, payload, payload_element = (
            self.fresh("contains_exit"),
            self.fresh("contains_element"),
            self.fresh("contains_payload"),
            self.fresh("contains_payload_element"),
        )
        value_type = inarybay_mirror.type_expr(test_case.mirror, self.setup, payload_type[1])
        test_case._log(
            builder.concatenate(
                builder.string(label + " = "),
                builder.module_builder.labeled(
                    exit_label,
                    builder.sequence(
                        builder.foreach(
                            list_value,
                            element,
                            builder.match_of(
                                builder.use(element),
                                payload,
                                builder.sequence(),
                                entry(
                                    variant,
                                    builder.sequence(
                                        builder.foreach(
                                            builder.use(payload),
                                            payload_element,
                                            builder.if_only(
                                                builder.equal(
                                                    builder.use(payload_element),
                                                    builder.module_builder.as_(builder.number(value), value_type),
                                                ),
                                                builder.module_builder.return_to(
                                                    exit_label, builder.string_constant("true")
                                                ),
                                            ),
                                        ),
                                        builder.module_builder.return_to(exit_label, builder.string_constant("false")),
                                    ),
                                ),
                            ),
                        ),
                        builder.module_builder.return_to(exit_label, builder.string_constant("none")),
                    ),
                ),
            )
        )
        test_case.expected.append(f"{test_case.label}: {label} = {text_of(expected)}")

    def selected(self, test_case, var, path, value):
        """Logs whether the list at `path` contains the ServerExtension `SelectedVersion(value)`."""
        builder = self.builder
        list_value, list_type = self.at(test_case, var, path)
        element_type = inarybay_mirror.data_of(list_type[1])
        payload_type = inarybay_mirror.data_of(dict(test_case.mirror.unions[element_type[1]])["SelectedVersion"])
        exit_label, element, payload = (
            self.fresh("selected_exit"),
            self.fresh("selected_element"),
            self.fresh("selected_payload"),
        )
        value_type = inarybay_mirror.type_expr(test_case.mirror, self.setup, payload_type)
        test_case._log(
            builder.concatenate(
                builder.string(f"selected version {value:04x} = "),
                builder.module_builder.labeled(
                    exit_label,
                    builder.sequence(
                        builder.foreach(
                            list_value,
                            element,
                            builder.match_of(
                                builder.use(element),
                                payload,
                                builder.sequence(),
                                entry(
                                    "SelectedVersion",
                                    builder.if_only(
                                        builder.equal(
                                            builder.use(payload),
                                            builder.module_builder.as_(builder.number(value), value_type),
                                        ),
                                        builder.module_builder.return_to(exit_label, builder.string_constant("true")),
                                    ),
                                ),
                            ),
                        ),
                        builder.module_builder.return_to(exit_label, builder.string_constant("false")),
                    ),
                ),
            )
        )
        test_case.expected.append(f"{test_case.label}: selected version {value:04x} = true")

    def shared(self, test_case, mirror, label):
        """A case over the mirror `mirror` sharing `test_case`'s statements, bindings and expected lines."""
        return shared(test_case, mirror, label)

    def update(self, test_case, new, var, path, leaf):
        """Binds `new` to the value of `var` with the value at `path` replaced by `leaf(expr, type)` (an expression
        over the old value); records, union payloads and list elements on the way are copies."""
        test_case.statements.append(
            self.builder.let(new, self._updated(test_case, self.builder.use(var), test_case.types[var], path, leaf))
        )
        test_case.types[new] = test_case.types[var]

    def _updated(self, test_case, expr, type_, path, leaf):
        builder, mirror, setup = self.builder, test_case.mirror, self.setup
        type_ = inarybay_mirror.data_of(type_)
        if not path:
            return leaf(expr, type_)
        step, rest = path[0], path[1:]
        exit_label, temporary = self.fresh("update_exit"), self.fresh("update_temporary")
        if isinstance(step, tuple) and step[0] == "variant":
            payload_type = dict(mirror.unions[type_[1]])[step[1]]
            payload = self._updated(test_case, builder.use(temporary), payload_type, rest, leaf)
            made = builder.call(
                builder.field(builder.use("themodel_dynamic"), "make"),
                builder.tuple(
                    builder.field(setup, "graph_" + mirror.name),
                    builder.field(setup, f"{mirror.name}_variant_{type_[1]}_{step[1]}"),
                    payload,
                ),
            )
            return builder.match_of(
                expr,
                temporary,
                builder.module_builder.panic(builder.string("update: another variant than " + step[1])),
                entry(step[1], made),
            )
        if isinstance(step, int):
            out, i, element = self.fresh("update_out"), self.fresh("update_index"), self.fresh("update_element")
            element_type = _element_type(type_)
            return builder.module_builder.labeled(
                exit_label,
                builder.sequence(
                    builder.let(out, builder.list_new(inarybay_mirror.type_expr(mirror, setup, element_type))),
                    builder.let(i, builder.int_of(0)),
                    builder.foreach(
                        expr,
                        element,
                        builder.sequence(
                            builder.push(
                                builder.use(out),
                                builder.if_else(
                                    builder.equal(builder.use(i), builder.int_of(step)),
                                    self._updated(test_case, builder.use(element), element_type, rest, leaf),
                                    builder.use(element),
                                ),
                            ),
                            builder.increment(builder.use(i)),
                        ),
                    ),
                    builder.module_builder.return_to(exit_label, builder.use(out)),
                ),
            )
        field_type = dict(mirror.records[type_[1]])[step]
        return builder.module_builder.labeled(
            exit_label,
            builder.sequence(
                builder.let(temporary, expr),
                builder.module_builder.set(
                    builder.field(builder.use(temporary), step),
                    self._updated(test_case, builder.field(builder.use(temporary), step), field_type, rest, leaf),
                ),
                builder.module_builder.return_to(exit_label, builder.use(temporary)),
            ),
        )

    # --- leaves of `update` ---

    def to(self, test_case, value):
        """The mirror value `value`."""
        return lambda expr, type_: inarybay_mirror.value(test_case.mirror, self.setup, type_, value)

    def rebuild(self, test_case, keep, extra_before=None, extra_after=()):
        """A list rebuilt: the elements `keep(element)` (an expression) holds for (all for None), the mirror values
        `extra_after` appended, and `extra_before = (index, value)` inserted before the element at the index."""
        builder = self.builder

        def leaf(expr, type_):
            element_type = _element_type(type_)
            exit_label, out, i, element = (
                self.fresh("rebuild_exit"),
                self.fresh("rebuild_out"),
                self.fresh("rebuild_index"),
                self.fresh("rebuild_element"),
            )
            push = builder.push(builder.use(out), builder.use(element))
            statements = []
            if extra_before is not None:
                statements.append(
                    builder.if_only(
                        builder.equal(builder.use(i), builder.int_of(extra_before[0])),
                        builder.push(
                            builder.use(out),
                            inarybay_mirror.value(test_case.mirror, self.setup, element_type, extra_before[1]),
                        ),
                    )
                )
            statements.append(push if keep is None else builder.if_only(keep(builder.use(element)), push))
            statements.append(builder.increment(builder.use(i)))
            return builder.module_builder.labeled(
                exit_label,
                builder.sequence(
                    builder.let(
                        out, builder.list_new(inarybay_mirror.type_expr(test_case.mirror, self.setup, element_type))
                    ),
                    builder.let(i, builder.int_of(0)),
                    builder.foreach(expr, element, builder.sequence(*statements)),
                    *[
                        builder.push(
                            builder.use(out),
                            inarybay_mirror.value(test_case.mirror, self.setup, element_type, value),
                        )
                        for value in extra_after
                    ],
                    builder.module_builder.return_to(exit_label, builder.use(out)),
                ),
            )

        return leaf

    def append(self, test_case, values):
        """A list with the mirror values `values` appended."""
        return self.rebuild(test_case, None, extra_after=values)

    def map_(self, test_case, condition, path, leaf):
        """A list whose elements `condition(element)` holds for are updated at `path` by `leaf`."""
        builder = self.builder

        def outer(expr, type_):
            element_type = _element_type(type_)
            exit_label, out, element = self.fresh("map_exit"), self.fresh("map_out"), self.fresh("map_element")
            return builder.module_builder.labeled(
                exit_label,
                builder.sequence(
                    builder.let(
                        out, builder.list_new(inarybay_mirror.type_expr(test_case.mirror, self.setup, element_type))
                    ),
                    builder.foreach(
                        expr,
                        element,
                        builder.push(
                            builder.use(out),
                            builder.if_else(
                                condition(builder.use(element)),
                                self._updated(test_case, builder.use(element), element_type, path, leaf),
                                builder.use(element),
                            ),
                        ),
                    ),
                    builder.module_builder.return_to(exit_label, builder.use(out)),
                ),
            )

        return outer

    def equal_ignoring_case(self, text, python_text):
        """At the test's level: ASCII case-insensitive equality of the text `text` and the Python text `python_text`."""
        builder, setup = self.builder, self.setup

        def utf8_bytes(text):
            return builder.call(builder.field(setup, "function_utf8"), text)

        return builder.call(
            builder.field(setup, "function_equal_ignore_ascii_case"),
            builder.tuple(utf8_bytes(text), utf8_bytes(builder.string(python_text))),
        )

    def header(self, test_case, var, path, name, expected):
        """Logs the value of the first header named `name` (ASCII case-insensitively) in the list at `path`."""
        builder = self.builder
        list_value, _ = self.at(test_case, var, path)
        exit_label, header = self.fresh("header_exit"), self.fresh("header_element")
        test_case._log(
            builder.concatenate(
                builder.string(f"header {name} = "),
                builder.module_builder.labeled(
                    exit_label,
                    builder.sequence(
                        builder.foreach(
                            list_value,
                            header,
                            builder.if_only(
                                self.equal_ignoring_case(builder.field(builder.use(header), "name"), name),
                                builder.module_builder.return_to(
                                    exit_label, builder.field(builder.use(header), "value")
                                ),
                            ),
                        ),
                        builder.module_builder.return_to(exit_label, builder.string_constant("none")),
                    ),
                ),
            )
        )
        test_case.expected.append(f"{test_case.label}: header {name} = {expected}")

    def dns_name(self, test_case, name_case, message, var, path, expected):
        """Logs the name at `path` (dns_full's `Name`) followed through compression pointers against the message bytes
        bound as `message` (the crate's `dns_name_string`): a pointer's name is read by the name procedure's own reader
        (the `dns_name` case `name_case`, sharing `test_case`'s statements) from the message at the pointer's offset."""
        builder, setup = self.builder, self.setup
        expr, _ = self.at(test_case, var, path)
        parts, pointer = self.fresh("dns_parts"), self.fresh("dns_pointer")
        ubyte = builder.module_builder.builtin("types", "ubyte")

        def walk(start):
            at, exit_label, payload, labels = (
                self.fresh("dns_at"),
                self.fresh("dns_exit"),
                self.fresh("dns_payload"),
                self.fresh("dns_labels"),
            )
            return builder.sequence(
                builder.let(at, start),
                builder.module_builder.labeled(
                    exit_label,
                    builder.module_builder.loop(
                        builder.match_of(
                            builder.use(at),
                            payload,
                            None,
                            entry(
                                "Labels",
                                builder.match_of(
                                    builder.use(payload),
                                    labels,
                                    None,
                                    entry("End", builder.module_builder.return_label(exit_label)),
                                    entry(
                                        "Part",
                                        builder.sequence(
                                            builder.push(
                                                builder.use(parts), builder.field(builder.use(labels), "text")
                                            ),
                                            builder.module_builder.set(
                                                builder.use(at), builder.field(builder.use(labels), "next")
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            entry(
                                "Pointer",
                                builder.sequence(
                                    builder.module_builder.set(
                                        builder.use(pointer),
                                        builder.call_method(
                                            builder.use(payload), "wrap", builder.module_builder.types_int()
                                        ),
                                    ),
                                    builder.module_builder.return_label(exit_label),
                                ),
                            ),
                        )
                    ),
                ),
            )

        tail, i, pointer_loop, copy_loop = (
            self.fresh("dns_tail"),
            self.fresh("dns_index"),
            self.fresh("dns_pointer_loop"),
            self.fresh("dns_copy_loop"),
        )
        read = builder.call(
            builder.field(builder.use("inarybay_dynamic"), "read"),
            builder.tuple(
                builder.field(setup, "codec_" + name_case.mirror.name), builder.string(""), builder.use(tail)
            ),
        )
        test_case.statements += [
            builder.let(parts, builder.list_new(builder.module_builder.types_string())),
            builder.let(pointer, builder.int_of(-1)),
            walk(expr),
            builder.module_builder.labeled(
                pointer_loop,
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.module_builder.operator_lt(builder.use(pointer), builder.int_of(0)),
                            builder.module_builder.return_label(pointer_loop),
                        ),
                        builder.let(tail, builder.list_new(ubyte)),
                        builder.let(i, builder.use(pointer)),
                        builder.module_builder.labeled(
                            copy_loop,
                            builder.module_builder.loop(
                                builder.sequence(
                                    builder.if_only(
                                        builder.module_builder.operator_ge(
                                            builder.use(i), builder.field(builder.use(message), "len")
                                        ),
                                        builder.module_builder.return_label(copy_loop),
                                    ),
                                    builder.push(
                                        builder.use(tail),
                                        builder.call_method(builder.use(message), "get", builder.use(i)),
                                    ),
                                    builder.increment(builder.use(i)),
                                )
                            ),
                        ),
                        builder.module_builder.set(builder.use(pointer), builder.int_of(-1)),
                        walk(read),
                    )
                ),
            ),
        ]
        test_case._log(
            builder.concatenate(builder.string(_path_text(path) + " name = "), builder.join(builder.use(parts), "."))
        )
        test_case.expected.append(f"{test_case.label}: {_path_text(path)} name = {expected}")

    def data(self, data):
        """The bytes `data` (a Python byte string) at the test's level."""
        return self.builder.call(
            self.builder.field(self.setup, "function_from_hex"), self.builder.string(bytes(data).hex())
        )

    def bytes_of(self, test_case, var, data):
        """Binds `var` to the bytes `data` (a Python byte string)."""
        test_case.statements.append(self.builder.let(var, self.data(data)))
        test_case.types[var] = ("vec",)

    def round_trip(self, test_case, var, data):
        """`Case.round_trip` over `data` given as hex text: `var` read from it writes it again."""
        builder = self.builder
        input_bytes = self.fresh("input_bytes")
        self.bytes_of(test_case, input_bytes, data)
        test_case.read_binding(var, input_bytes)
        test_case.write_binding(var + "__rt", var)
        test_case._log(
            builder.if_else(
                builder.equal(test_case._hex(builder.use(var + "__rt")), builder.string(bytes(data).hex())),
                builder.string_constant("rt same"),
                builder.concatenate(builder.string("rt differs "), test_case._hex(builder.use(var + "__rt"))),
            )
        )
        test_case.expected.append(f"{test_case.label}: rt same")

    def read_error(self, test_case, data, code, node, offset):
        """`Case.read_err` over `data` given as hex text."""
        test_case._fails("read", "", self.data(data), code, node, offset)

    def plaintext_handshake(self, test_case, out, var):
        """Binds `out` to the plaintext handshake layer of the record stream `var` (the crate's
        `captures::plaintext_handshake`): handshake fragments up to the first ChangeCipherSpec."""
        builder = self.builder
        ubyte = builder.module_builder.builtin("types", "ubyte")
        exit_label, tls_record, byte = (
            self.fresh("handshake_exit"),
            self.fresh("handshake_record"),
            self.fresh("handshake_byte"),
        )
        content_type = builder.field(builder.use(tls_record), "content_type")
        test_case.statements += [
            builder.let(out, builder.list_new(ubyte)),
            builder.module_builder.labeled(
                exit_label,
                builder.foreach(
                    builder.field(builder.use(var), "records"),
                    tls_record,
                    builder.sequence(
                        builder.if_only(
                            builder.equal(content_type, _ubyte_of(builder, 20)),
                            builder.module_builder.return_label(exit_label),
                        ),
                        builder.if_only(
                            builder.equal(content_type, _ubyte_of(builder, 22)),
                            builder.foreach(
                                builder.field(builder.use(tls_record), "fragment"),
                                byte,
                                builder.push(builder.use(out), builder.use(byte)),
                            ),
                        ),
                    ),
                ),
            ),
        ]
        test_case.types[out] = ("vec",)

    def ints(self, test_case, var, path, field, expected):
        """Logs the int field `field` of each element of the list at `path`, comma separated."""
        builder = self.builder
        list_value, _ = self.at(test_case, var, path)
        parts, element = self.fresh("ints_parts"), self.fresh("ints_element")
        test_case.statements.append(builder.let(parts, builder.list_new(builder.module_builder.types_string())))
        test_case.statements.append(
            builder.foreach(
                list_value,
                element,
                builder.push(builder.use(parts), builder.to_string(builder.field(builder.use(element), field))),
            )
        )
        test_case._log(
            builder.concatenate(
                builder.string(f"{_path_text(path)} {field}s = "), builder.join(builder.use(parts), ",")
            )
        )
        listed = ",".join(str(value) for value in expected)
        test_case.expected.append(f"{test_case.label}: {_path_text(path)} {field}s = {listed}")


def _element_type(type_):
    """The element type of a list type (a byte list's elements are u8)."""
    return ("int", False, 8) if type_[0] == "vec" else type_[1]


def shared(test_case, mirror, label):
    """A case over the mirror `mirror` sharing `test_case`'s statements, bindings and expected lines."""
    shared_case = Case(test_case.builder, test_case.setup, mirror, label, test_case.vectors)
    shared_case.statements, shared_case.expected, shared_case.types = (
        test_case.statements,
        test_case.expected,
        test_case.types,
    )
    return shared_case


def network_cases(mirrors, checks, case):
    """The crate's network.rs assertions as case scripts over `case(schema, label)` and the checks `checks` (either
    target's: `Checks` here, inarybay_llvm_check.Checks)."""

    if "ethernet" in mirrors:
        # Each layer is its own reader: the crate's assertions on a frame, made layer by layer (each layer's payload
        # bytes read by the next layer's reader, as the protocol number in its header names).

        # ethernet_ipv4_udp
        test_case = case("ethernet", "ethernet_ipv4_udp")
        checks.bytes_of(test_case, "raw", ETH_IPV4_UDP)
        checks.layer(test_case, "frame", "raw", "ethernet")
        test_case.check("frame", ["dst"], bytes([0xFF] * 6))
        test_case.check("frame", ["ethertype"], 0x0800)
        checks.part(test_case, "frame_payload", "frame", ["payload"])
        checks.layer(test_case, "ip", "frame_payload", "ipv4")
        test_case.check("ip", ["ttl"], 64)
        test_case.check("ip", ["dont_fragment"], True)
        test_case.check("ip", ["src"], bytes([192, 168, 1, 10]))
        test_case.check("ip", ["protocol"], 17)
        test_case.check("ip", ["trailer", "len"], 0)
        checks.part(test_case, "ip_payload", "ip", ["payload"])
        checks.layer(test_case, "udp", "ip_payload", "udp")
        test_case.check("udp", ["src_port"], 53000)
        test_case.check("udp", ["dst_port"], 53)
        test_case.check("udp", ["payload", "len"], 33)
        # lengths are derived when writing: grow the UDP payload, write the layers back from the inside out, and both
        # the UDP and IPv4 lengths follow
        checks.update(test_case, "udp_updated", "udp", ["payload"], checks.append(test_case, [0] * 100))
        test_case.write_binding("udp_updated_out", "udp_updated", "udp")
        checks.wrap(test_case, "ip_updated", "ip", ["payload"], "udp_updated_out")
        test_case.write_binding("ip_updated_out", "ip_updated", "ipv4")
        checks.wrap(test_case, "frame_updated", "frame", ["payload"], "ip_updated_out")
        test_case.write_binding("out", "frame_updated", "ethernet")
        for i, byte in [(16, 0), (17, 20 + 8 + 133), (38, 0), (39, 8 + 133)]:
            test_case.check_bytes("out", i, byte)
        checks.same_after_read(test_case, "out", "frame_updated", "ethernet")

        # ethernet_vlan_ipv6_tcp
        test_case = case("ethernet", "ethernet_vlan_ipv6_tcp")
        checks.bytes_of(test_case, "raw", ETH_VLAN_IPV6_TCP)
        checks.layer(test_case, "frame", "raw", "ethernet")
        test_case.check("frame", ["ethertype"], 0x8100)
        checks.part(test_case, "frame_payload", "frame", ["payload"])
        checks.layer(test_case, "vlan_header", "frame_payload", "vlan")
        test_case.check("vlan_header", ["pcp"], 5)
        test_case.check("vlan_header", ["dei"], True)
        test_case.check("vlan_header", ["vid"], 100)
        test_case.check("vlan_header", ["ethertype"], 0x86DD)
        checks.part(test_case, "vlan_payload", "vlan_header", ["payload"])
        checks.layer(test_case, "ip6", "vlan_payload", "ipv6")
        test_case.check("ip6", ["traffic_class"], 0x2E)
        test_case.check("ip6", ["flow_label"], 0x12345)
        test_case.check("ip6", ["hop_limit"], 64)
        test_case.check("ip6", ["next_header"], 6)
        # an 82 byte frame: no minimum-size padding
        test_case.check("ip6", ["trailer", "len"], 0)
        checks.part(test_case, "ip6_payload", "ip6", ["payload"])
        checks.layer(test_case, "tcp", "ip6_payload", "tcp")
        test_case.check("tcp", ["src_port"], 443)
        test_case.check("tcp", ["dst_port"], 51000)
        test_case.check("tcp", ["flags"], 0x02)
        test_case.check("tcp", ["options"], bytes([2, 4, 5, 0xB4]))
        # a 20 bit flow label doesn't take 21 bits (the crate asserts `is_err`)
        checks.update(test_case, "bad", "ip6", ["flow_label"], checks.to(test_case, 1 << 20))
        test_case.write_binding_error("bad", "range", "ip6_flow", "ipv6")

        # ethernet_qinq_ipv4_icmp
        test_case = case("ethernet", "ethernet_qinq_ipv4_icmp")
        checks.bytes_of(test_case, "raw", ETH_QINQ_IPV4_ICMP)
        checks.layer(test_case, "frame", "raw", "ethernet")
        test_case.check("frame", ["ethertype"], 0x88A8)
        checks.part(test_case, "frame_payload", "frame", ["payload"])
        checks.layer(test_case, "outer", "frame_payload", "vlan")
        test_case.check("outer", ["pcp"], 3)
        test_case.check("outer", ["vid"], 10)
        test_case.check("outer", ["ethertype"], 0x8100)
        checks.part(test_case, "outer_payload", "outer", ["payload"])
        checks.layer(test_case, "inner", "outer_payload", "vlan")
        test_case.check("inner", ["vid"], 200)
        test_case.check("inner", ["ethertype"], 0x0800)
        checks.part(test_case, "inner_payload", "inner", ["payload"])
        checks.layer(test_case, "ip", "inner_payload", "ipv4")
        test_case.check("ip", ["dont_fragment"], False)
        test_case.check("ip", ["protocol"], 1)
        checks.part(test_case, "ip_payload", "ip", ["payload"])
        checks.layer(test_case, "icmp", "ip_payload", "icmp")
        test_case.check("icmp", ["icmp_type"], 8)
        test_case.check("icmp", ["code"], 0)
        test_case.check("icmp", ["rest_of_header"], bytes([0, 1, 0, 7]))
        test_case.check("icmp", ["data"], b"abcdefghijklmnop")

        # ethernet_arp
        test_case = case("ethernet", "ethernet_arp")
        checks.bytes_of(test_case, "raw", ETH_ARP)
        checks.layer(test_case, "frame", "raw", "ethernet")
        test_case.check("frame", ["ethertype"], 0x0806)
        checks.part(test_case, "frame_payload", "frame", ["payload"])
        checks.layer(test_case, "arp", "frame_payload", "arp")
        test_case.check("arp", ["htype"], 1)
        test_case.check("arp", ["ptype"], 0x0800)
        test_case.check("arp", ["oper"], 1)
        test_case.check("arp", ["sender_proto"], bytes([192, 168, 1, 10]))
        test_case.check("arp", ["target_proto"], bytes([192, 168, 1, 1]))
        test_case.check("arp", ["trailer", "len"], 18)
        # one length field drives both hardware addresses; inconsistent lengths can't be written
        checks.update(test_case, "bad", "arp", ["target_hw"], checks.to(test_case, bytes(8)))
        test_case.write_binding_error("bad", "inconsistent", "arp_target_hw", "arp")

    if "dns_full" in mirrors and "dns_name" in mirrors:
        # dns_response
        test_case = case("dns_full", "dns_response")
        name_case = checks.shared(test_case, mirrors["dns_name"], test_case.label)
        checks.round_trip(test_case, "message", DNS_RESPONSE)
        checks.bytes_of(test_case, "message_bytes", DNS_RESPONSE)
        test_case.check("message", ["id"], 0xBEEF)
        for field_name in ["qr", "rd", "ra"]:
            test_case.check("message", [field_name], True)
        test_case.check("message", ["questions", "len"], 1)
        checks.dns_name(test_case, name_case, "message_bytes", "message", ["questions", 0, "name"], "www.example.com")
        test_case.check("message", ["answers", "len"], 3)
        test_case.check("message", ["answers", 0, "name", ("variant", "Pointer")], 12)
        checks.variant(test_case, "message", ["answers", 0, "data"], "Cname")
        checks.dns_name(
            test_case,
            name_case,
            "message_bytes",
            "message",
            ["answers", 0, "data", ("variant", "Cname")],
            "example.com",
        )
        checks.variant(test_case, "message", ["answers", 1, "data"], "A")
        test_case.check("message", ["answers", 1, "data", ("variant", "A")], bytes([93, 184, 216, 34]))
        checks.variant(test_case, "message", ["answers", 2, "data"], "Aaaa")
        test_case.check("message", ["additional", 0, "ttl"], 60)
        checks.variant(test_case, "message", ["additional", 0, "data"], "Txt")
        checks.list_(test_case, "message", ["additional", 0, "data", ("variant", "Txt")], ["v=spf1 -all", "hello"])
        # pointer offsets have 14 bits (the crate asserts `is_err`)
        checks.update(
            test_case,
            "bad",
            "message",
            ["answers", 0, "name"],
            checks.to(test_case, Variant("Name", "Pointer", 0x4000)),
        )
        test_case.write_binding_error("bad", "custom", "offset")

    # ntp
    test_case = case("ntp", "ntp")
    checks.round_trip(test_case, "packet", NTP_RESPONSE)
    for field_name, value in [
        ("leap", 0),
        ("version", 4),
        ("mode", 4),
        ("stratum", 2),
        ("poll", 6),
        ("precision", -23),
    ]:
        test_case.check("packet", [field_name], value)
    test_case.check("packet", ["ref_id"], b"GPS\0")
    test_case.check("packet", ["xmit_ts"], 0xE7C0A8C340000000)
    test_case.check("packet", ["extensions", "len"], 0)

    # dhcp
    test_case = case("dhcp", "dhcp")
    checks.round_trip(test_case, "message", DHCP_DISCOVER)
    test_case.check("message", ["xid"], 0x3903F326)
    test_case.check("message", ["broadcast"], True)
    test_case.check("message", ["flags_reserved"], 0)
    test_case.check("message", ["chaddr"], bytes([0x00, 0x05, 0x3C, 0x04, 0x8D, 0x59] + [0] * 10))
    options_path = ["options"]
    checks.variant(test_case, "message", options_path + [0], "MessageType")
    test_case.check("message", options_path + [0, ("variant", "MessageType")], 1)
    checks.variant(test_case, "message", options_path + [1], "Other")
    test_case.check("message", options_path + [1, ("variant", "Other"), "code"], 61)
    test_case.check("message", options_path + [1, ("variant", "Other"), "data", "len"], 7)
    checks.variant(test_case, "message", options_path + [2], "RequestedIp")
    test_case.check("message", options_path + [2, ("variant", "RequestedIp")], bytes([192, 168, 1, 100]))
    checks.variant(test_case, "message", options_path + [3], "Hostname")
    test_case.check("message", options_path + [3, ("variant", "Hostname")], "host1")
    checks.variant(test_case, "message", options_path + [4], "ParameterRequestList")
    test_case.check("message", options_path + [4, ("variant", "ParameterRequestList")], bytes([1, 3, 6, 15]))
    test_case.check("message", options_path + ["len"], 8)
    for i, variant_name in [(5, "Pad"), (6, "Pad"), (7, "End")]:
        checks.variant(test_case, "message", options_path + [i], variant_name)
    # options: 3 + 9 + 6 + 7 + 6 + 2 pad + 1 end
    test_case.check("message", ["padding", "len"], 300 - 240 - 34)
    # missing End option (the crate asserts `is_err`): the cut is in the parameter list option's body (4 bytes
    # announced at 266, 2 left)
    checks.read_error(test_case, DHCP_DISCOVER[: 240 + 29], "eof", "var_params_body", 267)

    # tls_client_hello
    test_case = case("tls", "tls_client_hello")
    checks.round_trip(test_case, "record", TLS_CLIENT_HELLO)
    test_case.check("record", ["version"], 0x0301)
    client_hello_path = ["content", ("variant", "Handshake"), ("variant", "ClientHello")]
    test_case.check("record", client_hello_path + ["version"], 0x0303)
    test_case.check("record", client_hello_path + ["session_id", "len"], 32)
    checks.list_(test_case, "record", client_hello_path + ["cipher_suites"], [0x1301, 0x1302, 0xC02B, 0xC02F])
    test_case.check("record", client_hello_path + ["compression_methods"], bytes([0]))
    test_case.check("record", client_hello_path + ["extensions", "len"], 3)
    extensions_path = client_hello_path + ["extensions"]
    checks.variant(test_case, "record", extensions_path + [0], "ServerName")
    test_case.check("record", extensions_path + [0, ("variant", "ServerName"), 0, "name"], "example.com")
    checks.variant(test_case, "record", extensions_path + [1], "SupportedVersions")
    checks.list_(test_case, "record", extensions_path + [1, ("variant", "SupportedVersions")], [0x0304, 0x0303])
    checks.variant(test_case, "record", extensions_path + [2], "SupportedGroups")
    checks.list_(test_case, "record", extensions_path + [2, ("variant", "SupportedGroups")], [0x001D, 0x0017])
    # adding an extension: four nested lengths (record, handshake u24, extensions, extension) are all derived
    checks.update(
        test_case,
        "more",
        "record",
        extensions_path,
        checks.append(
            test_case, [Variant("Extension", "Other", Record("OtherExtension", ext_type=0xFF01, data=bytes([0])))]
        ),
    )
    test_case.write_binding("out", "more")
    test_case.check("out", ["len"], len(TLS_CLIENT_HELLO) + 5)
    checks.same_after_read(test_case, "out", "more")

    # http2
    test_case = case("http2", "http2")
    checks.round_trip(test_case, "stream", H2_CLIENT_START)
    frames_path = ["frames"]
    test_case.check("stream", frames_path + ["len"], 4)
    checks.variant(test_case, "stream", frames_path + [0, "body"], "Settings")
    settings_path = frames_path + [0, "body", ("variant", "Settings")]
    test_case.check("stream", settings_path + ["len"], 3)
    for i, (setting_id, value) in enumerate([(1, 65536), (3, 1000), (4, 6291456)]):
        test_case.check("stream", settings_path + [i, "id"], setting_id)
        test_case.check("stream", settings_path + [i, "value"], value)
    checks.variant(test_case, "stream", frames_path + [1, "body"], "WindowUpdate")
    test_case.check("stream", frames_path + [1, "body", ("variant", "WindowUpdate"), "reserved"], False)
    test_case.check("stream", frames_path + [1, "body", ("variant", "WindowUpdate"), "increment"], 15663105)
    checks.variant(test_case, "stream", frames_path + [2, "body"], "Ping")
    test_case.check("stream", frames_path + [2, "body", ("variant", "Ping")], b"pingpong")
    test_case.check("stream", frames_path + [3, "stream_id"], 1)
    test_case.check("stream", frames_path + [3, "flags"], 0x05)
    checks.variant(test_case, "stream", frames_path + [3, "body"], "Other")
    test_case.check("stream", frames_path + [3, "body", ("variant", "Other"), "frame_type"], 1)
    # bad preface (the crate asserts the node; the offset is after the preface's bytes)
    bad = bytearray(H2_CLIENT_START)
    bad[0] = ord("X")
    checks.read_error(test_case, bytes(bad), "magic", "preface", 24)


def real_cases(mirrors, checks, case):
    """The crate's real.rs assertions as case scripts (as `network_cases`)."""

    def is_header(name):
        return lambda header: checks.equal_ignoring_case(checks.builder.field(header, "name"), name)

    def not_header(name):
        return lambda header: checks.builder.not_(
            checks.equal_ignoring_case(checks.builder.field(header, "name"), name)
        )

    if "http_request" in mirrors:
        # http_request_curl
        test_case = case("http_request", "http_request_curl")
        checks.round_trip(test_case, "request", HTTP_REQUEST_CURL)
        test_case.check("request", ["method"], "GET")
        test_case.check("request", ["target"], "/hello.txt")
        test_case.check("request", ["version"], "HTTP/1.1")
        test_case.check("request", ["headers", "len"], 3)
        for i, header_name in enumerate(["Host", "User-Agent", "Accept"]):
            test_case.check("request", ["headers", i, "name"], header_name)
        test_case.check("request", ["headers", 2, "value"], "*/*")
        checks.variant(test_case, "request", ["body"], "None")
        # header injection is a write error (the crate asserts `is_err`)
        checks.update(test_case, "bad", "request", ["headers", 0, "value"], checks.to(test_case, "x\r\nEvil: 1"))
        test_case.write_binding_error("bad", "custom", "headers_value")
        checks.update(test_case, "bad2", "request", ["headers", 0, "name"], checks.to(test_case, "Bad Name"))
        test_case.write_binding_error("bad2", "custom", "headers_name")

        # http_request_with_body
        test_case = case("http_request", "http_request_with_body")
        checks.round_trip(test_case, "request", b"POST /submit HTTP/1.1\r\nHost: x\r\ncontent-length: 5\r\n\r\nhello")
        checks.variant(test_case, "request", ["body"], "Length")
        test_case.check("request", ["body", ("variant", "Length")], b"hello")

    if "http_response" in mirrors:
        # http_response_python
        test_case = case("http_response", "http_response_python")
        checks.round_trip(test_case, "response", HTTP_RESPONSE_PYTHON)
        test_case.check("response", ["version"], "HTTP/1.0")
        test_case.check("response", ["status"], 200)
        test_case.check("response", ["reason"], "OK")
        test_case.check("response", ["headers", "len"], 5)
        checks.header(test_case, "response", ["headers"], "content-type", "text/plain")
        checks.variant(test_case, "response", ["body"], "Length")
        test_case.check("response", ["body", ("variant", "Length")], b"Hello from a real server.\n")
        # the Content-Length header is user data, so it's checked against the body rather than silently rewritten
        checks.update(
            test_case, "bad", "response", ["body"], checks.to(test_case, Variant("Body", "Length", b"longer body"))
        )
        # the header's derived length wins (created first): the body's own length loses and reports the mismatch
        test_case.write_binding_error("bad", "inconsistent", "length_body")
        checks.update(
            test_case,
            "fixed",
            "bad",
            ["headers"],
            checks.map_(test_case, is_header("content-length"), ["value"], checks.to(test_case, "11")),
        )
        test_case.write_binding("out", "fixed")
        checks.same_after_read(test_case, "out", "fixed")
        # without Content-Length or chunking, a response body runs to the end
        checks.update(
            test_case, "close0", "response", ["headers"], checks.rebuild(test_case, not_header("content-length"))
        )
        checks.update(
            test_case, "close", "close0", ["body"], checks.to(test_case, Variant("Body", "UntilClose", b"streamed"))
        )
        test_case.write_binding("out2", "close")
        checks.same_after_read(test_case, "out2", "close")
        test_case.read_binding("close_back", "out2")
        checks.variant(test_case, "close_back", ["body"], "UntilClose")
        test_case.check("close_back", ["body", ("variant", "UntilClose")], b"streamed")

        # http_response_chunked
        test_case = case("http_response", "http_response_chunked")
        checks.round_trip(test_case, "response", HTTP_RESPONSE_CHUNKED)
        checks.variant(test_case, "response", ["body"], "Chunked")
        chunked_path = ["body", ("variant", "Chunked")]
        checks.list_(test_case, "response", chunked_path + ["chunks"], [b"Mozilla", b"Developer", b"Network"])
        test_case.check("response", chunked_path + ["trailers", 0, "name"], "Expires")
        # a chunked body without the header that says so can't be written
        checks.update(
            test_case, "bad", "response", ["headers"], checks.rebuild(test_case, not_header("transfer-encoding"))
        )
        test_case.write_binding_error("bad", "inconsistent", "body")
        # nor can an empty chunk, which would end the body early (the crate asserts `is_err`)
        checks.update(
            test_case,
            "bad2",
            "response",
            chunked_path + ["chunks"],
            checks.rebuild(test_case, None, extra_before=(1, b"")),
        )
        # the derived predicate wins (created first): the option's presence loses and reports the mismatch
        test_case.write_binding_error("bad2", "inconsistent", "chunk")
        # truncated in the middle of a chunk (the crate asserts `is_err`)
        checks.read_error(test_case, HTTP_RESPONSE_CHUNKED[:90], "eof", "chunk_data", 88)

    # tls_record_layer
    for label, data, types in [
        ("tls_record_layer_13_client", TLS13_CLIENT, [22, 20, 23, 23, 23]),
        ("tls_record_layer_12_client", TLS12_CLIENT, [22, 22, 20, 22, 23, 21]),
    ]:
        test_case = case("tls_records", label)
        checks.round_trip(test_case, "stream", data)
        checks.ints(test_case, "stream", ["records"], "content_type", types)
    for label, data, record_count in [
        ("tls_record_layer_13_server", TLS13_SERVER, 10),
        ("tls_record_layer_12_server", TLS12_SERVER, 9),
    ]:
        test_case = case("tls_records", label)
        checks.round_trip(test_case, "stream", data)
        test_case.check("stream", ["records", "len"], record_count)

    # tls_client_hello_real
    for label, data, extension_count, is_tls13 in [
        ("tls_client_hello_real_13", TLS13_CLIENT, 10, True),
        ("tls_client_hello_real_12", TLS12_CLIENT, 8, False),
    ]:
        test_case = case("tls", label)
        checks.round_trip(test_case, "first_record", first_record(data))
        extensions_path = ["content", ("variant", "Handshake"), ("variant", "ClientHello"), "extensions"]
        test_case.check("first_record", extensions_path + ["len"], extension_count)
        checks.find(test_case, "first_record", extensions_path, "ServerName", [0, "name"], "sni", "example.com")
        # `versions.map(|v| v.contains(&0x0304))`: some(true) with TLS 1.3, none without the extension
        checks.contains(
            test_case,
            "first_record",
            extensions_path,
            "SupportedVersions",
            0x0304,
            "versions contain 0304",
            True if is_tls13 else None,
        )

    def handshake(label, stream):
        test_case = case("tls_records", label)
        checks.round_trip(test_case, "records", stream)
        checks.plaintext_handshake(test_case, "handshake_bytes", "records")
        handshake_case = checks.shared(test_case, mirrors["tls_handshake"], label)
        handshake_case.read_binding("handshake", "handshake_bytes")
        handshake_case.write_binding("handshake_out", "handshake")
        checks.same(handshake_case, "handshake_out", "handshake_bytes")
        return handshake_case

    # tls13_server_hello_real
    handshake_case = handshake("tls13_server_hello_real", TLS13_SERVER)
    handshake_case.check("handshake", ["messages", "len"], 1)
    checks.variant(handshake_case, "handshake", ["messages", 0], "ServerHello")
    server_hello_path = ["messages", 0, ("variant", "ServerHello")]
    handshake_case.check("handshake", server_hello_path + ["version"], 0x0303)
    checks.selected(handshake_case, "handshake", server_hello_path + ["extensions"], 0x0304)
    # the hybrid post-quantum group (X25519MLKEM768) has a large key share
    checks.find(
        handshake_case,
        "handshake",
        server_hello_path + ["extensions"],
        "KeyShare",
        ["group"],
        "key share group",
        0x11EC,
    )
    checks.find(
        handshake_case,
        "handshake",
        server_hello_path + ["extensions"],
        "KeyShare",
        ["key_exchange", "len"],
        "key share length",
        1120,
    )

    # tls12_server_flight_real
    handshake_case = handshake("tls12_server_flight_real", TLS12_SERVER)
    handshake_case.check("handshake", ["messages", "len"], 5)
    for i, kind in enumerate(["ServerHello", "Certificate", "Other", "ServerHelloDone", "Other"]):
        checks.variant(handshake_case, "handshake", ["messages", i], kind)
    handshake_case.check("handshake", ["messages", 2, ("variant", "Other"), "hs_type"], 12)
    handshake_case.check("handshake", ["messages", 4, ("variant", "Other"), "hs_type"], 4)
    checks.list_(handshake_case, "handshake", ["messages", 1, ("variant", "Certificate")], [SERVER_CERT_DER])
    handshake_case.check("handshake", ["messages", 0, ("variant", "ServerHello"), "version"], 0x0303)

    # tls12_client_flight_real
    handshake_case = handshake("tls12_client_flight_real", TLS12_CLIENT)
    checks.variant(handshake_case, "handshake", ["messages", 0], "ClientHello")
    checks.variant(handshake_case, "handshake", ["messages", 1], "Other")
    handshake_case.check("handshake", ["messages", 1, ("variant", "Other"), "hs_type"], 16)


def cases(builder, setup, mirrors, vectors):
    out = []

    def case(schema, label):
        test_case = Case(builder, setup, mirrors[schema], label, vectors)
        out.append(test_case)
        return test_case

    checks = Checks(builder, setup)
    network_cases(mirrors, checks, case)
    real_cases(mirrors, checks, case)
    return out


SETUP_FILE = "inarybay_network_test_setup.atz"


def module(builder, part="test"):
    return inarybay_functions.test_module(builder, functions(builder), setup, cases, SETUP_FILE, part)


def expected_text(builder):
    """The expected log: the lines the crate's assertions call for."""
    return inarybay_functions.expected_log(builder, functions(builder), setup, cases)
