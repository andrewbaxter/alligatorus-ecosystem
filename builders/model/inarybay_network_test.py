"""inarybay-network-test.atz: the crate's network protocol tests (crate_tests/src/network.rs) and its tests over real
captured traffic (crate_tests/src/real.rs) over the schemas of inarybay_network.py on the dynamic target: vectors
and captures read and written back byte for byte, the crate's assertions on the values read, its modified values
written and read back, its write and read error cases. The custom nodes' code is the target functions defined here
(the crate's `quote!` closures, as the generator's calling convention takes them: inarybay_dynamic.py); functions
over a schema's model types are defined after its model's graph is built, before its schema (iby_mirror.run_parts).
The captures are the crate's (crate_tests/captures, copied to inarybay_captures/), read when building.

A crate test comparing whole values (`read(write(v)) == v`) is ported as: the value read back from the written
bytes writes the same bytes again (`same`), which the round trips of the read values make a value equality.
Skipped: the async test (no async here) and the crate's codegen variants (simple errors, unbuffered writes): their
assertions are those of the plain schema, run here once. Error cases assert the code and node (never message text);
where the crate asserts only `is_err`, the code, node and offset are the ones the crate's algorithm gives.
tests/model/inarybay-network-test.att compares the log with the lines the crate's assertions call for
(`expected_text`)."""

import itertools
import os

from ..eco_mb import entry
from ..target_mb import body, return_method
from . import (
    iby_fns,
    iby_mirror,
    inarybay,
    inarybay_dynamic,
    inarybay_network,
    themodel,
    themodel_dynamic,
)
from .iby_check import Case, _path_text, text_of
from .iby_fns import Fns
from .iby_mirror import Rec, Var

QUAL = "inarybay_network_test"

CAPTURES = os.path.join(os.path.dirname(__file__), "inarybay_captures")


def _capture(name):
    with open(os.path.join(CAPTURES, name), "rb") as f:
        return f.read()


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
    chr(c).encode("utf-8")
    for c in [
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


def _ub(builder, n):
    return builder.module_builder.as_(builder.number(n), builder.module_builder.builtin("types", "ubyte"))


def _us(builder, n):
    return builder.module_builder.as_(builder.number(n), builder.module_builder.builtin("types", "ushort"))


def _ul(builder, n):
    return builder.module_builder.as_(builder.number(n), builder.module_builder.builtin("types", "ulong"))


def tuple_t(builder, *types):
    return builder.call(
        builder.module_builder.builtin("types", "tuple"), builder.list_new(builder.module_builder.eval_type(), *types)
    )


def model_t(builder, case, name):
    """At the setup block's level: the target type of the declared type `name` of the case's model."""
    return builder.call_method(builder.use("g_" + case), "type", builder.use(f"{case}_h_{name}"))


def _make(builder, case, union, variant, payload):
    """In a body: the union value of the case's variant over `payload`."""
    return builder.call(
        builder.lower(builder.field(builder.use("tmd"), "make")),
        builder.tuple(
            builder.lower(builder.use("g_" + case)), builder.lower(builder.use(f"{case}_v_{union}_{variant}")), payload
        ),
    )


def helpers(f):
    """Byte and text helpers of the HTTP functions."""
    builder, library = f.builder, f.library
    ub = library.ubyte_type()
    bt = library.ubytes_type()
    a = builder.use("arg")
    nth = library.tuple_element
    it = library.int_type()
    ul = builder.module_builder.builtin("types", "ulong")
    f.plain(
        "utf8",
        library.string_type(),
        bt,
        builder.sequence(
            builder.let("__out", library.new_list(ub)),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), a),
                "__sb",
                builder.push(builder.use("__out"), builder.call_method(builder.use("__sb"), "wrap", ub)),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    f.plain(
        "text",
        bt,
        library.option_type(library.string_type()),
        builder.sequence(
            builder.let("__signed", library.new_list(builder.module_builder.types_byte())),
            builder.foreach(
                a,
                "__b",
                builder.push(
                    builder.use("__signed"),
                    builder.call_method(builder.use("__b"), "wrap", builder.module_builder.types_byte()),
                ),
            ),
            builder.return_(builder.call(builder.eval_builtin("str_from_utf8"), builder.use("__signed"))),
        ),
    )
    # slice((bytes, start, end))
    f.plain(
        "slice",
        tuple_t(builder, bt, it, it),
        bt,
        builder.sequence(
            builder.let("__out", library.new_list(ub)),
            builder.let("__i", nth(a, 1)),
            library.while_(
                "__l",
                builder.module_builder.operator_lt(builder.use("__i"), nth(a, 2)),
                builder.push(builder.use("__out"), library.get(nth(a, 0), builder.use("__i"))),
                builder.increment(builder.use("__i")),
            ),
            builder.return_(builder.use("__out")),
        ),
    )

    # ieq((a, b)): ASCII case-insensitive equality (`eq_ignore_ascii_case`)
    def low(x):
        return builder.if_else(
            library.and_(
                builder.module_builder.operator_ge(x, _ub(builder, 65)),
                builder.module_builder.operator_le(x, _ub(builder, 90)),
            ),
            builder.module_builder.operator_add(x, _ub(builder, 32)),
            x,
        )

    f.plain(
        "ieq",
        tuple_t(builder, bt, bt),
        library.bool_type(),
        body(
            builder,
            builder.if_only(
                builder.not_(builder.equal(library.length(nth(a, 0)), library.length(nth(a, 1)))),
                return_method(builder, library.false()),
            ),
            library.for_range(
                "__l",
                "__i",
                library.length(nth(a, 0)),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            low(library.get(nth(a, 0), builder.use("__i"))),
                            low(library.get(nth(a, 1), builder.use("__i"))),
                        )
                    ),
                    return_method(builder, library.false()),
                ),
            ),
            return_method(builder, library.true()),
        ),
    )

    def matches(bytes_, at, pat):
        cond = library.true()
        for i in reversed(range(len(pat))):
            cond = library.and_(
                builder.equal(
                    library.get(bytes_, builder.module_builder.operator_add(at, builder.int_of(i))),
                    _ub(builder, pat[i]),
                ),
                cond,
            )
        return cond

    # ws_at((bytes, i, end)): the length of the whitespace code point at i (before end), 0 for none
    f.plain(
        "ws_at",
        tuple_t(builder, bt, it, it),
        it,
        body(
            builder,
            *[
                builder.if_only(
                    library.and_(
                        builder.module_builder.operator_le(
                            builder.module_builder.operator_add(nth(a, 1), builder.int_of(len(w))), nth(a, 2)
                        ),
                        matches(nth(a, 0), nth(a, 1), w),
                    ),
                    return_method(builder, builder.int_of(len(w))),
                )
                for w in WHITESPACE
            ],
            return_method(builder, builder.int_of(0)),
        ),
    )
    # ws_before((bytes, start, j)): the length of the whitespace code point ending at j (after start), 0 for none
    f.plain(
        "ws_before",
        tuple_t(builder, bt, it, it),
        it,
        body(
            builder,
            *[
                builder.if_only(
                    library.and_(
                        builder.module_builder.operator_ge(
                            builder.module_builder.operator_sub(nth(a, 2), builder.int_of(len(w))), nth(a, 1)
                        ),
                        matches(nth(a, 0), builder.module_builder.operator_sub(nth(a, 2), builder.int_of(len(w))), w),
                    ),
                    return_method(builder, builder.int_of(len(w))),
                )
                for w in WHITESPACE
            ],
            return_method(builder, builder.int_of(0)),
        ),
    )
    # trim(bytes): without leading and trailing whitespace (`str::trim` over UTF-8 text)
    f.plain(
        "trim",
        bt,
        bt,
        builder.sequence(
            builder.let("__s", builder.int_of(0)),
            builder.let("__t", library.length(a)),
            builder.module_builder.labeled(
                "__ls",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.let("__n", f.call("ws_at", a, builder.use("__s"), builder.use("__t"))),
                        builder.if_only(
                            builder.equal(builder.use("__n"), builder.int_of(0)),
                            builder.module_builder.return_label("__ls"),
                        ),
                        builder.module_builder.set(
                            builder.use("__s"),
                            builder.module_builder.operator_add(builder.use("__s"), builder.use("__n")),
                        ),
                    )
                ),
            ),
            builder.module_builder.labeled(
                "__lt",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.let("__n", f.call("ws_before", a, builder.use("__s"), builder.use("__t"))),
                        builder.if_only(
                            builder.equal(builder.use("__n"), builder.int_of(0)),
                            builder.module_builder.return_label("__lt"),
                        ),
                        builder.module_builder.set(
                            builder.use("__t"),
                            builder.module_builder.operator_sub(builder.use("__t"), builder.use("__n")),
                        ),
                    )
                ),
            ),
            builder.return_(f.call("slice", a, builder.use("__s"), builder.use("__t"))),
        ),
    )
    # parse((bytes, radix)): an unsigned 64-bit integer (Rust's `u64::from_str_radix`: an optional `+`, then at
    # least one digit of the radix, without overflow), none when it is not one
    c = builder.use("__c")
    digit = builder.if_else(
        library.and_(
            builder.module_builder.operator_ge(c, _ub(builder, 48)),
            builder.module_builder.operator_le(c, _ub(builder, 57)),
        ),
        builder.module_builder.operator_sub(builder.call_method(c, "wrap", ul), _ul(builder, 48)),
        builder.if_else(
            library.and_(
                builder.module_builder.operator_ge(c, _ub(builder, 97)),
                builder.module_builder.operator_le(c, _ub(builder, 122)),
            ),
            builder.module_builder.operator_sub(builder.call_method(c, "wrap", ul), _ul(builder, 87)),
            builder.if_else(
                library.and_(
                    builder.module_builder.operator_ge(c, _ub(builder, 65)),
                    builder.module_builder.operator_le(c, _ub(builder, 90)),
                ),
                builder.module_builder.operator_sub(builder.call_method(c, "wrap", ul), _ul(builder, 55)),
                _ul(builder, 99),
            ),
        ),
    )
    b, radix = nth(a, 0), nth(a, 1)
    f.plain(
        "parse",
        tuple_t(builder, bt, ul),
        library.option_type(ul),
        body(
            builder,
            builder.let("__i", builder.int_of(0)),
            builder.if_only(
                library.and_(library.nonempty(b), builder.equal(library.first(b), _ub(builder, ord("+")))),
                builder.module_builder.set(builder.use("__i"), builder.int_of(1)),
            ),
            builder.if_only(
                builder.equal(builder.use("__i"), library.length(b)), return_method(builder, library.none(ul))
            ),
            builder.let("__v", _ul(builder, 0)),
            builder.let(
                "__max",
                builder.call_method(
                    builder.module_builder.as_(builder.number(-1), builder.module_builder.types_long()), "wrap", ul
                ),
            ),
            library.while_(
                "__l",
                builder.module_builder.operator_lt(builder.use("__i"), library.length(b)),
                builder.let("__c", library.get(b, builder.use("__i"))),
                builder.let("__d", digit),
                builder.if_only(
                    builder.module_builder.operator_ge(builder.use("__d"), radix),
                    return_method(builder, library.none(ul)),
                ),
                builder.if_only(
                    builder.module_builder.operator_gt(
                        builder.use("__v"),
                        builder.module_builder.operator_div(
                            builder.module_builder.operator_sub(builder.use("__max"), builder.use("__d")), radix
                        ),
                    ),
                    return_method(builder, library.none(ul)),
                ),
                builder.module_builder.set(
                    builder.use("__v"),
                    builder.module_builder.operator_add(
                        builder.module_builder.operator_mul(builder.use("__v"), radix), builder.use("__d")
                    ),
                ),
                builder.increment(builder.use("__i")),
            ),
            return_method(builder, library.some(ul, builder.use("__v"))),
        ),
    )

    # unhex(text): the bytes of lowercase hex digits (the tests' inputs: a string constant is far smaller code than
    # a list of byte literals)
    def hexval(x):
        return builder.if_else(
            builder.module_builder.operator_le(x, _ub(builder, 57)),
            builder.module_builder.operator_sub(x, _ub(builder, 48)),
            builder.module_builder.operator_sub(x, _ub(builder, 87)),
        )

    f.plain(
        "unhex",
        library.string_type(),
        bt,
        builder.sequence(
            builder.let("__b", f.call("utf8", a)),
            builder.let("__out", library.new_list(ub)),
            library.for_range(
                "__l",
                "__i",
                builder.module_builder.operator_div(library.length(builder.use("__b")), builder.int_of(2)),
                builder.push(
                    builder.use("__out"),
                    builder.module_builder.operator_add(
                        builder.module_builder.operator_mul(
                            hexval(
                                library.get(
                                    builder.use("__b"),
                                    builder.module_builder.operator_mul(builder.use("__i"), builder.int_of(2)),
                                )
                            ),
                            _ub(builder, 16),
                        ),
                        hexval(
                            library.get(
                                builder.use("__b"),
                                builder.module_builder.operator_add(
                                    builder.module_builder.operator_mul(builder.use("__i"), builder.int_of(2)),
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
    nib = builder.call_method(builder.module_builder.operator_mod(builder.use("__v"), _ul(builder, 16)), "wrap", ub)
    f.plain(
        "hex",
        ul,
        bt,
        body(
            builder,
            builder.if_only(
                builder.equal(a, _ul(builder, 0)), return_method(builder, library.new_list(ub, _ub(builder, ord("0"))))
            ),
            builder.let("__rev", library.new_list(ub)),
            builder.let("__v", a),
            library.while_(
                "__l",
                builder.module_builder.operator_gt(builder.use("__v"), _ul(builder, 0)),
                builder.let("__n", nib),
                builder.push(
                    builder.use("__rev"),
                    builder.if_else(
                        builder.module_builder.operator_lt(builder.use("__n"), _ub(builder, 10)),
                        builder.module_builder.operator_add(builder.use("__n"), _ub(builder, 48)),
                        builder.module_builder.operator_add(builder.use("__n"), _ub(builder, 87)),
                    ),
                ),
                builder.module_builder.set(
                    builder.use("__v"), builder.module_builder.operator_div(builder.use("__v"), _ul(builder, 16))
                ),
            ),
            builder.let("__out", library.new_list(ub)),
            builder.let("__i", library.length(builder.use("__rev"))),
            library.while_(
                "__l2",
                builder.module_builder.operator_gt(builder.use("__i"), builder.int_of(0)),
                builder.module_builder.set(
                    builder.use("__i"), builder.module_builder.operator_sub(builder.use("__i"), builder.int_of(1))
                ),
                builder.push(builder.use("__out"), library.get(builder.use("__rev"), builder.use("__i"))),
            ),
            return_method(builder, builder.use("__out")),
        ),
    )


def functions(builder):
    f = Fns(builder, QUAL)
    library = f.library
    ub = library.ubyte_type()
    us = builder.module_builder.builtin("types", "ushort")
    ul = builder.module_builder.builtin("types", "ulong")
    bt = library.ubytes_type()
    it = library.int_type()
    s = builder.field(builder.use("arg"), "inputs")
    v = builder.field(builder.use("arg"), "value")
    cx = builder.field(builder.use("arg"), "context")
    none_ctx = entry("context", builder.tuple())
    helpers(f)
    # ethernet: the UDP payload length (the UDP length less its 8 byte header), and back
    f.func(
        "minus8_read",
        [entry("inputs", us), none_ctx],
        us,
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_lt(s, _us(builder, 8)), f.throw("length below header size")
            ),
            return_method(builder, builder.module_builder.operator_sub(s, _us(builder, 8))),
        ),
    )
    f.func(
        "minus8_write",
        [entry("value", us), none_ctx],
        us,
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_gt(v, _us(builder, 0xFFFF - 8)), f.throw("length too large")
            ),
            return_method(builder, builder.module_builder.operator_add(v, _us(builder, 8))),
        ),
    )
    # ethernet: a header length in 32-bit words to the options' length after the 20 byte fixed header, and back
    f.func(
        "words_read",
        [entry("inputs", ub), none_ctx],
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
        "words_write",
        [entry("value", ub), none_ctx],
        ub,
        body(
            builder,
            builder.if_only(
                library.or_(
                    builder.not_(
                        builder.equal(builder.module_builder.operator_mod(v, _ub(builder, 4)), _ub(builder, 0))
                    ),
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
    # ethernet: the IPv4 payload length (the total length less the header length, the IHL in context), and back
    header = builder.module_builder.operator_mul(builder.call_method(cx, "wrap", us), _us(builder, 4))
    f.func(
        "ip4_payload_len_read",
        [entry("inputs", us), entry("context", ub)],
        us,
        body(
            builder,
            builder.let("__h", header),
            builder.if_only(
                builder.module_builder.operator_lt(s, builder.use("__h")), f.throw("total length below header length")
            ),
            return_method(builder, builder.module_builder.operator_sub(s, builder.use("__h"))),
        ),
    )
    f.func(
        "ip4_payload_len_write",
        [entry("value", us), entry("context", ub)],
        us,
        body(
            builder,
            builder.let(
                "__t",
                builder.module_builder.operator_add(
                    builder.call_method(v, "wrap", it),
                    builder.module_builder.operator_mul(builder.call_method(cx, "wrap", it), builder.int_of(4)),
                ),
            ),
            builder.if_only(
                builder.module_builder.operator_gt(builder.use("__t"), builder.int_of(0xFFFF)),
                f.throw("packet too long"),
            ),
            return_method(builder, builder.call_method(builder.use("__t"), "wrap", us)),
        ),
    )
    # dns: a compression pointer's 14-bit offset from its two parts, and back
    f.func(
        "dns_pointer_read",
        [entry("inputs", tuple_t(builder, ub, ub)), none_ctx],
        us,
        builder.sequence(
            builder.return_(
                builder.module_builder.operator_add(
                    builder.module_builder.operator_mul(
                        builder.call_method(library.tuple_element(s, 0), "wrap", us), _us(builder, 256)
                    ),
                    builder.call_method(library.tuple_element(s, 1), "wrap", us),
                )
            )
        ),
    )
    f.func(
        "dns_pointer_write",
        [entry("value", us), none_ctx],
        tuple_t(builder, ub, ub),
        body(
            builder,
            builder.if_only(
                builder.module_builder.operator_ge(v, _us(builder, 0x4000)),
                f.throw("compression pointer offset must be below 0x4000"),
            ),
            return_method(
                builder,
                builder.module_builder.as_(
                    builder.tuple(
                        builder.call_method(builder.module_builder.operator_div(v, _us(builder, 256)), "wrap", ub),
                        builder.call_method(builder.module_builder.operator_mod(v, _us(builder, 256)), "wrap", ub),
                    ),
                    builder.lower(tuple_t(builder, ub, ub)),
                ),
            ),
        ),
    )
    # dhcp: the option list ends with the End option
    if "dhcp" in inarybay_network.CASES:
        f.func(
            "dhcp_is_end",
            [entry("context", model_t(builder, "dhcp", "DhcpOption"))],
            library.bool_type(),
            builder.sequence(
                builder.return_(builder.match_of(cx, "__o", library.false(), entry("End", library.true())))
            ),
        )
    # http: a header name, its first byte read as the line's tag
    f.func(
        "header_name_read",
        [entry("inputs", tuple_t(builder, ub, bt)), none_ctx],
        library.string_type(),
        builder.sequence(
            builder.let("__b", library.new_list(ub, library.tuple_element(s, 0))),
            builder.foreach(library.tuple_element(s, 1), "__c", builder.push(builder.use("__b"), builder.use("__c"))),
            builder.return_(
                builder.match_of(
                    f.call("text", builder.use("__b")),
                    "__t",
                    None,
                    entry("some", builder.use("__t")),
                    entry("none", f.throw("header name isn't utf8")),
                )
            ),
        ),
    )
    bad_name = [ord(x) for x in ":\r\n \t"]

    def any_of(x, cs):
        """`x` is one of the bytes `cs`."""
        return (
            library.or_(builder.equal(x, _ub(builder, cs[0])), any_of(x, cs[1:]))
            if len(cs) > 1
            else builder.equal(x, _ub(builder, cs[0]))
        )

    f.func(
        "header_name_write",
        [entry("value", library.string_type()), none_ctx],
        tuple_t(builder, ub, bt),
        builder.sequence(
            builder.let("__b", f.call("utf8", v)),
            builder.if_only(
                library.empty(builder.use("__b")),
                f.throw("header names must be non-empty tokens (no whitespace, ':', CR or LF)"),
            ),
            builder.foreach(
                builder.use("__b"),
                "__c",
                builder.if_only(
                    any_of(builder.use("__c"), bad_name),
                    f.throw("header names must be non-empty tokens (no whitespace, ':', CR or LF)"),
                ),
            ),
            builder.return_(
                builder.module_builder.as_(
                    builder.tuple(
                        library.first(builder.use("__b")),
                        f.call("slice", builder.use("__b"), builder.int_of(1), library.length(builder.use("__b"))),
                    ),
                    builder.lower(tuple_t(builder, ub, bt)),
                )
            ),
        ),
    )
    f.func(
        "header_value_read",
        [entry("inputs", bt), none_ctx],
        library.string_type(),
        builder.sequence(
            builder.let("__i", builder.int_of(0)),
            library.while_(
                "__l",
                library.and_(
                    builder.module_builder.operator_lt(builder.use("__i"), library.length(s)),
                    any_of(library.get(s, builder.use("__i")), [ord(" "), ord("\t")]),
                ),
                builder.increment(builder.use("__i")),
            ),
            builder.return_(
                builder.match_of(
                    f.call("text", f.call("slice", s, builder.use("__i"), library.length(s))),
                    "__t",
                    None,
                    entry("some", builder.use("__t")),
                    entry("none", f.throw("header value isn't utf8")),
                )
            ),
        ),
    )
    f.func(
        "header_value_write",
        [entry("value", library.string_type()), none_ctx],
        bt,
        builder.sequence(
            builder.let("__b", f.call("utf8", v)),
            builder.foreach(
                builder.use("__b"),
                "__c",
                builder.if_only(any_of(builder.use("__c"), [13, 10]), f.throw("header values can't contain CR or LF")),
            ),
            builder.let("__out", library.new_list(ub, _ub(builder, ord(" ")))),
            builder.foreach(builder.use("__b"), "__c", builder.push(builder.use("__out"), builder.use("__c"))),
            builder.return_(builder.use("__out")),
        ),
    )

    def is_name(h, name):
        return f.call("ieq", f.call("utf8", builder.field(h, "name")), f.call("utf8", builder.string(name)))

    for case in [c_ for c_ in ["http_request", "http_response"] if c_ in inarybay_network.CASES]:
        hl = model_t(builder, case, "HeaderLine")
        hd = model_t(builder, case, "Header")
        f.func(
            f"{case}_line_is_end",
            [entry("context", hl)],
            library.bool_type(),
            builder.sequence(
                builder.return_(builder.match_of(cx, "__l", library.false(), entry("End", library.true())))
            ),
        )
        f.func(
            f"{case}_headers_read",
            [entry("inputs", builder.list_type(hl)), none_ctx],
            builder.list_type(hd),
            builder.sequence(
                builder.let("__out", library.new_list(builder.lower(hd))),
                builder.foreach(
                    s,
                    "__l",
                    builder.match_of(
                        builder.use("__l"),
                        "__h",
                        None,
                        entry("Field", builder.push(builder.use("__out"), builder.use("__h"))),
                        entry("End", builder.sequence()),
                    ),
                ),
                builder.return_(builder.use("__out")),
            ),
        )
        f.func(
            f"{case}_headers_write",
            [entry("value", builder.list_type(hd)), none_ctx],
            builder.list_type(hl),
            builder.sequence(
                builder.let("__out", library.new_list(builder.lower(hl))),
                builder.foreach(
                    v,
                    "__h",
                    builder.push(builder.use("__out"), _make(builder, case, "HeaderLine", "Field", builder.use("__h"))),
                ),
                builder.push(
                    builder.use("__out"),
                    _make(
                        builder,
                        case,
                        "HeaderLine",
                        "End",
                        builder.module_builder.as_(
                            builder.record(), builder.lower(model_t(builder, case, "EndOfHeaders"))
                        ),
                    ),
                ),
                builder.return_(builder.use("__out")),
            ),
        )
        f.func(
            f"{case}_body_mode",
            [entry("context", builder.list_type(hd))],
            ub,
            builder.sequence(
                builder.let("__mode", _ub(builder, 0)),
                builder.foreach(
                    cx,
                    "__h",
                    builder.if_else(
                        library.and_(
                            is_name(builder.use("__h"), "transfer-encoding"),
                            f.call(
                                "ieq",
                                f.call("trim", f.call("utf8", builder.field(builder.use("__h"), "value"))),
                                f.call("utf8", builder.string("chunked")),
                            ),
                        ),
                        builder.module_builder.set(builder.use("__mode"), _ub(builder, 2)),
                        builder.if_only(
                            library.and_(
                                is_name(builder.use("__h"), "content-length"),
                                builder.equal(builder.use("__mode"), _ub(builder, 0)),
                            ),
                            builder.module_builder.set(builder.use("__mode"), _ub(builder, 1)),
                        ),
                    ),
                ),
                builder.return_(builder.use("__mode")),
            ),
        )
        # the first Content-Length header's value
        f.func(
            f"{case}_content_length",
            [entry("context", builder.list_type(hd))],
            ul,
            body(
                builder,
                builder.foreach(
                    cx,
                    "__h",
                    builder.if_only(
                        is_name(builder.use("__h"), "content-length"),
                        builder.match_of(
                            f.call(
                                "parse",
                                f.call("trim", f.call("utf8", builder.field(builder.use("__h"), "value"))),
                                _ul(builder, 10),
                            ),
                            "__v",
                            None,
                            entry("some", return_method(builder, builder.use("__v"))),
                            entry("none", f.throw("invalid content-length")),
                        ),
                    ),
                ),
                f.throw("invalid content-length"),
            ),
        )
    # http: a chunk's size line (hex digits, extensions after a `;`), and back
    f.func(
        "chunk_size_read",
        [entry("inputs", bt), none_ctx],
        ul,
        builder.sequence(
            builder.let("__e", builder.int_of(0)),
            library.while_(
                "__l",
                library.and_(
                    builder.module_builder.operator_lt(builder.use("__e"), library.length(s)),
                    builder.not_(builder.equal(library.get(s, builder.use("__e")), _ub(builder, ord(";")))),
                ),
                builder.increment(builder.use("__e")),
            ),
            builder.let("__hex", f.call("slice", s, builder.int_of(0), builder.use("__e"))),
            builder.return_(
                builder.match_of(
                    f.call("text", builder.use("__hex")),
                    "__t",
                    None,
                    entry(
                        "some",
                        builder.match_of(
                            f.call("parse", f.call("trim", builder.use("__hex")), _ul(builder, 16)),
                            "__v",
                            None,
                            entry("some", builder.use("__v")),
                            entry("none", f.throw("invalid chunk size")),
                        ),
                    ),
                    entry("none", f.throw("invalid chunk size")),
                )
            ),
        ),
    )
    f.func("chunk_size_write", [entry("value", ul), none_ctx], bt, builder.sequence(builder.return_(f.call("hex", v))))
    f.func(
        "chunk_has_data",
        [entry("context", ul)],
        library.bool_type(),
        builder.sequence(builder.return_(builder.not_(builder.equal(cx, _ul(builder, 0))))),
    )
    f.func(
        "chunk_last",
        [entry("context", ul)],
        library.bool_type(),
        builder.sequence(builder.return_(builder.equal(cx, _ul(builder, 0)))),
    )
    # the crate's check is empty: the size read is the size the data takes, nothing more to check
    f.func(
        "chunk_size_of_check",
        [entry("inputs", ul), entry("context", library.option_type(bt))],
        None,
        builder.module_builder.labeled("m", builder.module_builder.return_label("m")),
    )
    f.func(
        "chunk_size_of_compute",
        [entry("context", library.option_type(bt))],
        ul,
        builder.sequence(
            builder.return_(
                builder.match_of(
                    cx,
                    "__c",
                    None,
                    entry("some", builder.call_method(library.length(builder.use("__c")), "wrap", ul)),
                    entry("none", _ul(builder, 0)),
                )
            )
        ),
    )
    f.func(
        "data_chunks_read",
        [entry("inputs", builder.list_type(library.option_type(bt))), none_ctx],
        builder.list_type(bt),
        builder.sequence(
            builder.let("__out", library.new_list(bt)),
            builder.foreach(
                s,
                "__c",
                builder.match_of(
                    builder.use("__c"),
                    "__d",
                    None,
                    entry("some", builder.push(builder.use("__out"), builder.use("__d"))),
                    entry("none", builder.sequence()),
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    f.func(
        "data_chunks_write",
        [entry("value", builder.list_type(bt)), none_ctx],
        builder.list_type(library.option_type(bt)),
        builder.sequence(
            builder.let("__out", library.new_list(library.option_type(bt))),
            builder.foreach(v, "__c", builder.push(builder.use("__out"), library.some(bt, builder.use("__c")))),
            builder.push(builder.use("__out"), library.none(bt)),
            builder.return_(builder.use("__out")),
        ),
    )
    # http: a status code (three digits), and back
    f.func(
        "status_read",
        [entry("inputs", bt), none_ctx],
        us,
        body(
            builder,
            builder.if_only(
                builder.not_(builder.equal(library.length(s), builder.int_of(3))), f.throw("invalid status code")
            ),
            builder.if_only(
                builder.equal(
                    builder.match_of(
                        f.call("text", s), "__t", None, entry("some", library.true()), entry("none", library.false())
                    ),
                    library.false(),
                ),
                f.throw("invalid status code"),
            ),
            builder.match_of(
                f.call("parse", s, _ul(builder, 10)),
                "__v",
                None,
                entry(
                    "some",
                    builder.if_only(
                        builder.module_builder.operator_le(builder.use("__v"), _ul(builder, 0xFFFF)),
                        return_method(builder, builder.call_method(builder.use("__v"), "wrap", us)),
                    ),
                ),
                entry("none", builder.sequence()),
            ),
            f.throw("invalid status code"),
        ),
    )
    f.func(
        "status_write",
        [entry("value", us), none_ctx],
        bt,
        body(
            builder,
            builder.if_only(
                library.or_(
                    builder.module_builder.operator_lt(v, _us(builder, 100)),
                    builder.module_builder.operator_gt(v, _us(builder, 999)),
                ),
                f.throw("status codes have three digits"),
            ),
            return_method(builder, f.call("utf8", builder.to_string(v))),
        ),
    )
    return f


def setup(builder, fns):
    """The staged setup statements: each case's model and its graph, the test's target functions (their own
    definition set: they take the graphs' types), each case's schema and codec; the record of what the tests use
    (`c_<case>`, `g_<case>`, the types and variant handles, the helpers `fn_ieq`/`fn_utf8`/`fn_unhex`) is returned.
    Yields (statements, mirrors)."""
    blk = [
        builder.let("tm", builder.import_local("tm", themodel.FILE)),
        builder.let("tmd", builder.import_local("tmd", themodel_dynamic.FILE)),
        builder.let("ib", builder.import_local("ib", inarybay.FILE)),
        builder.let("ibd", builder.import_local("ibd", inarybay_dynamic.FILE)),
    ]
    mirrors = {}
    tails = []
    for name, build in inarybay_network.CASES.items():
        m = iby_mirror.Mirror(builder, name, fns.names)
        head, tail = iby_mirror.run_parts(m, build)
        blk += head
        blk.append(
            builder.let("g_" + name, builder.call(builder.field(builder.use("tmd"), "build"), builder.use(name + "_m")))
        )
        tails.append((name, tail))
        mirrors[name] = m
    blk += [builder.let("d", builder.define()), builder.option_type_let(), *fns.stmts, builder.finish(builder.use("d"))]
    exports = [
        entry("fn_ieq", builder.use("fn_ieq")),
        entry("fn_utf8", builder.use("fn_utf8")),
        entry("fn_unhex", builder.use("fn_unhex")),
    ]
    for name, tail in tails:
        blk += tail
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
        ] + iby_mirror.exports(mirrors[name])
    blk.append(builder.return_(builder.record(*exports)))
    return blk, mirrors


class Checks:
    """Checks beyond iby_check.Case's, over a case's statements: variants, whole lists, values found in lists, whole
    values compared by their bytes, values updated deep inside, a byte list built from a value."""

    def __init__(self, builder, k):
        self.builder = builder
        self.k = k
        self.ids = itertools.count()

    def fresh(self, base):
        return f"__{base}{next(self.ids)}"

    def at(self, c, var, path):
        return c._at(self.builder.use(var), c.types[var], path)

    def variant(self, c, var, path, expected):
        """The variant of the union value at `path` is `expected`."""
        builder = self.builder
        expr, t_ = self.at(c, var, path)
        names = [vn for vn, _ in c.m.unions[t_[1]]]
        c._log(
            builder.concatenate(
                builder.string(_path_text(path) + " is "),
                builder.match_of(
                    expr, self.fresh("vn"), None, *[entry(vn, builder.string_constant(vn)) for vn in names]
                ),
            )
        )
        c.expected.append(f"{c.label}: {_path_text(path)} is {expected}")

    def list_(self, c, var, path, values):
        """The list at `path` is `values` (its length, then each element)."""
        c.check(var, path + ["len"], len(values))
        for i, x in enumerate(values):
            c.check(var, path + [i], x)

    def same(self, c, a, b):
        """The byte lists bound as `a` and `b` are equal."""
        builder = self.builder
        c._log(
            builder.concatenate(
                builder.string(f"{a} == {b}: "),
                builder.if_else(
                    builder.equal(c._hex(builder.use(a)), c._hex(builder.use(b))),
                    builder.string_constant("true"),
                    builder.string_constant("false"),
                ),
            )
        )
        c.expected.append(f"{c.label}: {a} == {b}: true")

    def part(self, c, new, var, path):
        """Binds `new` to the value at `path` of `var` (a layer's payload bytes, for the next layer's parser)."""
        expr, t_ = self.at(c, var, path)
        c.stmts.append(self.builder.let(new, expr))
        c.types[new] = t_

    def layer(self, c, var, data_var, prefix):
        """`var` read by the layer `prefix` from the bytes bound as `data_var`, which it writes again."""
        builder = self.builder
        c.read_var(var, data_var, prefix)
        c.write_var(var + "__rt", var, prefix)
        c._log(
            builder.concatenate(
                builder.string(prefix + " "),
                builder.if_else(
                    builder.equal(c._hex(builder.use(var + "__rt")), c._hex(builder.use(data_var))),
                    builder.string_constant("rt same"),
                    builder.string_constant("rt differs"),
                ),
            )
        )
        c.expected.append(f"{c.label}: {prefix} rt same")

    def wrap(self, c, new, var, path, inner):
        """Binds `new` to `var` with the bytes at `path` (its payload) replaced by the bytes bound as `inner`."""
        self.update(c, new, var, path, lambda expr, t_: self.builder.use(inner))

    def same_after_read(self, c, out, var, prefix=""):
        """The value read back from the bytes `out` (written from `var`) is `var`'s value: it writes `out` again."""
        back = var + "_back"
        c.read_var(back, out, prefix)
        c.write_var(back + "_out", back, prefix)
        self.same(c, back + "_out", out)

    def find(self, c, var, path, variant, sub, label, expected):
        """Logs `label` = the value at `sub` in the payload of the first element of the list at `path` that is the
        variant `variant`, or `none` (`expected` the value, as `Case.check` takes it)."""
        builder = self.builder
        lst, lt = self.at(c, var, path)
        et = iby_mirror.data_of(lt[1])
        pt = dict(c.m.unions[et[1]])[variant]
        lbl, x, pv = self.fresh("fl"), self.fresh("fx"), self.fresh("fp")
        expr, t_ = c._at(builder.use(pv), pt, sub)
        c._log(
            builder.concatenate(
                builder.string(label + " = "),
                builder.module_builder.labeled(
                    lbl,
                    builder.sequence(
                        builder.foreach(
                            lst,
                            x,
                            builder.match_of(
                                builder.use(x),
                                pv,
                                builder.sequence(),
                                entry(variant, builder.module_builder.return_to(lbl, c._text(expr, t_))),
                            ),
                        ),
                        builder.module_builder.return_to(lbl, builder.string_constant("none")),
                    ),
                ),
            )
        )
        c.expected.append(f"{c.label}: {label} = {text_of(expected)}")

    def contains(self, c, var, path, variant, value, label, expected):
        """Logs `label` = whether the list payload of the first `variant` element of the list at `path` contains the
        int `value` (`expected` True or False), `none` without one (`expected` None)."""
        builder = self.builder
        lst, lt = self.at(c, var, path)
        et = iby_mirror.data_of(iby_mirror.data_of(lt)[1])
        pt = iby_mirror.data_of(dict(c.m.unions[et[1]])[variant])
        lbl, el, pv, y = self.fresh("cl"), self.fresh("ce"), self.fresh("cp"), self.fresh("cy")
        vt = iby_mirror.type_expr(c.m, self.k, pt[1])
        c._log(
            builder.concatenate(
                builder.string(label + " = "),
                builder.module_builder.labeled(
                    lbl,
                    builder.sequence(
                        builder.foreach(
                            lst,
                            el,
                            builder.match_of(
                                builder.use(el),
                                pv,
                                builder.sequence(),
                                entry(
                                    variant,
                                    builder.sequence(
                                        builder.foreach(
                                            builder.use(pv),
                                            y,
                                            builder.if_only(
                                                builder.equal(
                                                    builder.use(y),
                                                    builder.module_builder.as_(builder.number(value), vt),
                                                ),
                                                builder.module_builder.return_to(lbl, builder.string_constant("true")),
                                            ),
                                        ),
                                        builder.module_builder.return_to(lbl, builder.string_constant("false")),
                                    ),
                                ),
                            ),
                        ),
                        builder.module_builder.return_to(lbl, builder.string_constant("none")),
                    ),
                ),
            )
        )
        c.expected.append(f"{c.label}: {label} = {text_of(expected)}")

    def selected(self, c, var, path, value):
        """Logs whether the list at `path` contains the ServerExtension `SelectedVersion(value)`."""
        builder = self.builder
        lst, lt = self.at(c, var, path)
        et = iby_mirror.data_of(lt[1])
        pt = iby_mirror.data_of(dict(c.m.unions[et[1]])["SelectedVersion"])
        lbl, el, pv = self.fresh("sl"), self.fresh("se"), self.fresh("sp")
        vt = iby_mirror.type_expr(c.m, self.k, pt)
        c._log(
            builder.concatenate(
                builder.string(f"selected version {value:04x} = "),
                builder.module_builder.labeled(
                    lbl,
                    builder.sequence(
                        builder.foreach(
                            lst,
                            el,
                            builder.match_of(
                                builder.use(el),
                                pv,
                                builder.sequence(),
                                entry(
                                    "SelectedVersion",
                                    builder.if_only(
                                        builder.equal(
                                            builder.use(pv), builder.module_builder.as_(builder.number(value), vt)
                                        ),
                                        builder.module_builder.return_to(lbl, builder.string_constant("true")),
                                    ),
                                ),
                            ),
                        ),
                        builder.module_builder.return_to(lbl, builder.string_constant("false")),
                    ),
                ),
            )
        )
        c.expected.append(f"{c.label}: selected version {value:04x} = true")

    def shared(self, c, m, label):
        """A case over the mirror `m` sharing `c`'s statements, bindings and expected lines."""
        return shared(c, m, label)

    def update(self, c, new, var, path, leaf):
        """Binds `new` to the value of `var` with the value at `path` replaced by `leaf(expr, type)` (an expression
        over the old value); records, union payloads and list elements on the way are copies."""
        c.stmts.append(self.builder.let(new, self._upd(c, self.builder.use(var), c.types[var], path, leaf)))
        c.types[new] = c.types[var]

    def _upd(self, c, expr, t_, path, leaf):
        builder, m, k = self.builder, c.m, self.k
        t_ = iby_mirror.data_of(t_)
        if not path:
            return leaf(expr, t_)
        step, rest = path[0], path[1:]
        lbl, tmp = self.fresh("ul"), self.fresh("ut")
        if isinstance(step, tuple) and step[0] == "var":
            pt = dict(m.unions[t_[1]])[step[1]]
            payload = self._upd(c, builder.use(tmp), pt, rest, leaf)
            made = builder.call(
                builder.field(builder.use("tmd"), "make"),
                builder.tuple(
                    builder.field(k, "g_" + m.name), builder.field(k, f"{m.name}_v_{t_[1]}_{step[1]}"), payload
                ),
            )
            return builder.match_of(
                expr,
                tmp,
                builder.module_builder.panic(builder.string("update: another variant than " + step[1])),
                entry(step[1], made),
            )
        if isinstance(step, int):
            out, i, x = self.fresh("uo"), self.fresh("ui"), self.fresh("ux")
            et = _elem(t_)
            return builder.module_builder.labeled(
                lbl,
                builder.sequence(
                    builder.let(out, builder.list_new(iby_mirror.type_expr(m, k, et))),
                    builder.let(i, builder.int_of(0)),
                    builder.foreach(
                        expr,
                        x,
                        builder.sequence(
                            builder.push(
                                builder.use(out),
                                builder.if_else(
                                    builder.equal(builder.use(i), builder.int_of(step)),
                                    self._upd(c, builder.use(x), et, rest, leaf),
                                    builder.use(x),
                                ),
                            ),
                            builder.increment(builder.use(i)),
                        ),
                    ),
                    builder.module_builder.return_to(lbl, builder.use(out)),
                ),
            )
        ft = dict(m.records[t_[1]])[step]
        return builder.module_builder.labeled(
            lbl,
            builder.sequence(
                builder.let(tmp, expr),
                builder.module_builder.set(
                    builder.field(builder.use(tmp), step),
                    self._upd(c, builder.field(builder.use(tmp), step), ft, rest, leaf),
                ),
                builder.module_builder.return_to(lbl, builder.use(tmp)),
            ),
        )

    # --- leaves of `update` ---

    def to(self, c, value):
        """The mirror value `value`."""
        return lambda expr, t_: iby_mirror.value(c.m, self.k, t_, value)

    def rebuild(self, c, keep, extra_before=None, extra_after=()):
        """A list rebuilt: the elements `keep(x)` (an expression) holds for (all for None), the mirror values
        `extra_after` appended, and `extra_before = (index, value)` inserted before the element at the index."""
        builder = self.builder

        def leaf(expr, t_):
            et = _elem(t_)
            lbl, out, i, x = self.fresh("rl"), self.fresh("ro"), self.fresh("ri"), self.fresh("rx")
            push = builder.push(builder.use(out), builder.use(x))
            stmts = []
            if extra_before is not None:
                stmts.append(
                    builder.if_only(
                        builder.equal(builder.use(i), builder.int_of(extra_before[0])),
                        builder.push(builder.use(out), iby_mirror.value(c.m, self.k, et, extra_before[1])),
                    )
                )
            stmts.append(push if keep is None else builder.if_only(keep(builder.use(x)), push))
            stmts.append(builder.increment(builder.use(i)))
            return builder.module_builder.labeled(
                lbl,
                builder.sequence(
                    builder.let(out, builder.list_new(iby_mirror.type_expr(c.m, self.k, et))),
                    builder.let(i, builder.int_of(0)),
                    builder.foreach(expr, x, builder.sequence(*stmts)),
                    *[builder.push(builder.use(out), iby_mirror.value(c.m, self.k, et, v)) for v in extra_after],
                    builder.module_builder.return_to(lbl, builder.use(out)),
                ),
            )

        return leaf

    def append(self, c, values):
        """A list with the mirror values `values` appended."""
        return self.rebuild(c, None, extra_after=values)

    def map_(self, c, cond, path, leaf):
        """A list whose elements `cond(x)` holds for are updated at `path` by `leaf`."""
        builder = self.builder

        def outer(expr, t_):
            et = _elem(t_)
            lbl, out, x = self.fresh("ml"), self.fresh("mo"), self.fresh("mx")
            return builder.module_builder.labeled(
                lbl,
                builder.sequence(
                    builder.let(out, builder.list_new(iby_mirror.type_expr(c.m, self.k, et))),
                    builder.foreach(
                        expr,
                        x,
                        builder.push(
                            builder.use(out),
                            builder.if_else(
                                cond(builder.use(x)), self._upd(c, builder.use(x), et, path, leaf), builder.use(x)
                            ),
                        ),
                    ),
                    builder.module_builder.return_to(lbl, builder.use(out)),
                ),
            )

        return outer

    def ieq(self, a, b):
        """At the test's level: ASCII case-insensitive equality of the text `a` and the Python text `b`."""
        builder, k = self.builder, self.k

        def u(x):
            return builder.call(builder.field(k, "fn_utf8"), x)

        return builder.call(builder.field(k, "fn_ieq"), builder.tuple(u(a), u(builder.string(b))))

    def header(self, c, var, path, name, expected):
        """Logs the value of the first header named `name` (ASCII case-insensitively) in the list at `path`."""
        builder = self.builder
        lst, _ = self.at(c, var, path)
        lbl, x = self.fresh("hl"), self.fresh("hx")
        c._log(
            builder.concatenate(
                builder.string(f"header {name} = "),
                builder.module_builder.labeled(
                    lbl,
                    builder.sequence(
                        builder.foreach(
                            lst,
                            x,
                            builder.if_only(
                                self.ieq(builder.field(builder.use(x), "name"), name),
                                builder.module_builder.return_to(lbl, builder.field(builder.use(x), "value")),
                            ),
                        ),
                        builder.module_builder.return_to(lbl, builder.string_constant("none")),
                    ),
                ),
            )
        )
        c.expected.append(f"{c.label}: header {name} = {expected}")

    def dns_name(self, c, cn, msg, var, path, expected):
        """Logs the name at `path` (dns_full's `Name`) followed through compression pointers against the message bytes
        bound as `msg` (the crate's `dns_name_string`): a pointer's name is read by the name procedure's own reader
        (the `dns_name` case `cn`, sharing `c`'s statements) from the message at the pointer's offset."""
        builder, k = self.builder, self.k
        expr, _ = self.at(c, var, path)
        parts, ptr = self.fresh("dp"), self.fresh("dq")
        ub = builder.module_builder.builtin("types", "ubyte")

        def walk(start):
            at, lbl, a, lb = self.fresh("da"), self.fresh("dl"), self.fresh("dv"), self.fresh("dw")
            return builder.sequence(
                builder.let(at, start),
                builder.module_builder.labeled(
                    lbl,
                    builder.module_builder.loop(
                        builder.match_of(
                            builder.use(at),
                            a,
                            None,
                            entry(
                                "Labels",
                                builder.match_of(
                                    builder.use(a),
                                    lb,
                                    None,
                                    entry("End", builder.module_builder.return_label(lbl)),
                                    entry(
                                        "Part",
                                        builder.sequence(
                                            builder.push(builder.use(parts), builder.field(builder.use(lb), "text")),
                                            builder.module_builder.set(
                                                builder.use(at), builder.field(builder.use(lb), "next")
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            entry(
                                "Pointer",
                                builder.sequence(
                                    builder.module_builder.set(
                                        builder.use(ptr),
                                        builder.call_method(builder.use(a), "wrap", builder.module_builder.types_int()),
                                    ),
                                    builder.module_builder.return_label(lbl),
                                ),
                            ),
                        )
                    ),
                ),
            )

        tail, i, lp, lc = self.fresh("dt"), self.fresh("di"), self.fresh("dz"), self.fresh("dc")
        read = builder.call(
            builder.field(builder.use("ibd"), "read"),
            builder.tuple(builder.field(k, "c_" + cn.m.name), builder.string(""), builder.use(tail)),
        )
        c.stmts += [
            builder.let(parts, builder.list_new(builder.module_builder.types_string())),
            builder.let(ptr, builder.int_of(-1)),
            walk(expr),
            builder.module_builder.labeled(
                lp,
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.module_builder.operator_lt(builder.use(ptr), builder.int_of(0)),
                            builder.module_builder.return_label(lp),
                        ),
                        builder.let(tail, builder.list_new(ub)),
                        builder.let(i, builder.use(ptr)),
                        builder.module_builder.labeled(
                            lc,
                            builder.module_builder.loop(
                                builder.sequence(
                                    builder.if_only(
                                        builder.module_builder.operator_ge(
                                            builder.use(i), builder.field(builder.use(msg), "len")
                                        ),
                                        builder.module_builder.return_label(lc),
                                    ),
                                    builder.push(
                                        builder.use(tail), builder.call_method(builder.use(msg), "get", builder.use(i))
                                    ),
                                    builder.increment(builder.use(i)),
                                )
                            ),
                        ),
                        builder.module_builder.set(builder.use(ptr), builder.int_of(-1)),
                        walk(read),
                    )
                ),
            ),
        ]
        c._log(
            builder.concatenate(builder.string(_path_text(path) + " name = "), builder.join(builder.use(parts), "."))
        )
        c.expected.append(f"{c.label}: {_path_text(path)} name = {expected}")

    def data(self, data):
        """The bytes `data` (a Python byte string) at the test's level."""
        return self.builder.call(self.builder.field(self.k, "fn_unhex"), self.builder.string(bytes(data).hex()))

    def bytes_of(self, c, var, data):
        """Binds `var` to the bytes `data` (a Python byte string)."""
        c.stmts.append(self.builder.let(var, self.data(data)))
        c.types[var] = ("vec",)

    def rt(self, c, var, data):
        """`Case.round_trip` over `data` given as hex text: `var` read from it writes it again."""
        builder = self.builder
        src = self.fresh("src")
        self.bytes_of(c, src, data)
        c.read_var(var, src)
        c.write_var(var + "__rt", var)
        c._log(
            builder.if_else(
                builder.equal(c._hex(builder.use(var + "__rt")), builder.string(bytes(data).hex())),
                builder.string_constant("rt same"),
                builder.concatenate(builder.string("rt differs "), c._hex(builder.use(var + "__rt"))),
            )
        )
        c.expected.append(f"{c.label}: rt same")

    def read_err(self, c, data, code, node, offset):
        """`Case.read_err` over `data` given as hex text."""
        c._fails("read", "", self.data(data), code, node, offset)

    def plaintext_handshake(self, c, out, var):
        """Binds `out` to the plaintext handshake layer of the record stream `var` (the crate's
        `captures::plaintext_handshake`): handshake fragments up to the first ChangeCipherSpec."""
        builder = self.builder
        ub = builder.module_builder.builtin("types", "ubyte")
        lbl, r, b = self.fresh("pl"), self.fresh("pr"), self.fresh("pb")
        ct = builder.field(builder.use(r), "content_type")
        c.stmts += [
            builder.let(out, builder.list_new(ub)),
            builder.module_builder.labeled(
                lbl,
                builder.foreach(
                    builder.field(builder.use(var), "records"),
                    r,
                    builder.sequence(
                        builder.if_only(builder.equal(ct, _ub(builder, 20)), builder.module_builder.return_label(lbl)),
                        builder.if_only(
                            builder.equal(ct, _ub(builder, 22)),
                            builder.foreach(
                                builder.field(builder.use(r), "fragment"),
                                b,
                                builder.push(builder.use(out), builder.use(b)),
                            ),
                        ),
                    ),
                ),
            ),
        ]
        c.types[out] = ("vec",)

    def ints(self, c, var, path, field, expected):
        """Logs the int field `field` of each element of the list at `path`, comma separated."""
        builder = self.builder
        lst, _ = self.at(c, var, path)
        parts, x = self.fresh("ip"), self.fresh("ix")
        c.stmts.append(builder.let(parts, builder.list_new(builder.module_builder.types_string())))
        c.stmts.append(
            builder.foreach(
                lst, x, builder.push(builder.use(parts), builder.to_string(builder.field(builder.use(x), field)))
            )
        )
        c._log(
            builder.concatenate(
                builder.string(f"{_path_text(path)} {field}s = "), builder.join(builder.use(parts), ",")
            )
        )
        c.expected.append(f"{c.label}: {_path_text(path)} {field}s = {','.join(str(v) for v in expected)}")


def _elem(t_):
    """The element type of a list type (a byte list's elements are u8)."""
    return ("int", False, 8) if t_[0] == "vec" else t_[1]


def shared(c, m, label):
    """A case over the mirror `m` sharing `c`'s statements, bindings and expected lines."""
    o = Case(c.builder, c.k, m, label)
    o.stmts, o.expected, o.types = c.stmts, c.expected, c.types
    return o


def network_cases(mirrors, x, case):
    """The crate's network.rs assertions as case scripts over `case(schema, label)` and the checks `x` (either
    target's: `Checks` here, iby_llvm_check.Checks)."""

    if "ethernet" in mirrors:
        # Each layer is its own reader: the crate's assertions on a frame, made layer by layer (each layer's payload
        # bytes read by the next layer's reader, as the protocol number in its header names).

        # ethernet_ipv4_udp
        c = case("ethernet", "ethernet_ipv4_udp")
        x.bytes_of(c, "raw", ETH_IPV4_UDP)
        x.layer(c, "f", "raw", "ethernet")
        c.check("f", ["dst"], bytes([0xFF] * 6))
        c.check("f", ["ethertype"], 0x0800)
        x.part(c, "f_p", "f", ["payload"])
        x.layer(c, "ip", "f_p", "ipv4")
        c.check("ip", ["ttl"], 64)
        c.check("ip", ["dont_fragment"], True)
        c.check("ip", ["src"], bytes([192, 168, 1, 10]))
        c.check("ip", ["protocol"], 17)
        c.check("ip", ["trailer", "len"], 0)
        x.part(c, "ip_p", "ip", ["payload"])
        x.layer(c, "udp", "ip_p", "udp")
        c.check("udp", ["src_port"], 53000)
        c.check("udp", ["dst_port"], 53)
        c.check("udp", ["payload", "len"], 33)
        # lengths are derived when writing: grow the UDP payload, write the layers back from the inside out, and both
        # the UDP and IPv4 lengths follow
        x.update(c, "udp2", "udp", ["payload"], x.append(c, [0] * 100))
        c.write_var("udp2_out", "udp2", "udp")
        x.wrap(c, "ip2", "ip", ["payload"], "udp2_out")
        c.write_var("ip2_out", "ip2", "ipv4")
        x.wrap(c, "f2", "f", ["payload"], "ip2_out")
        c.write_var("out", "f2", "ethernet")
        for i, b in [(16, 0), (17, 20 + 8 + 133), (38, 0), (39, 8 + 133)]:
            c.check_bytes("out", i, b)
        x.same_after_read(c, "out", "f2", "ethernet")

        # ethernet_vlan_ipv6_tcp
        c = case("ethernet", "ethernet_vlan_ipv6_tcp")
        x.bytes_of(c, "raw", ETH_VLAN_IPV6_TCP)
        x.layer(c, "f", "raw", "ethernet")
        c.check("f", ["ethertype"], 0x8100)
        x.part(c, "f_p", "f", ["payload"])
        x.layer(c, "vl", "f_p", "vlan")
        c.check("vl", ["pcp"], 5)
        c.check("vl", ["dei"], True)
        c.check("vl", ["vid"], 100)
        c.check("vl", ["ethertype"], 0x86DD)
        x.part(c, "vl_p", "vl", ["payload"])
        x.layer(c, "ip6", "vl_p", "ipv6")
        c.check("ip6", ["traffic_class"], 0x2E)
        c.check("ip6", ["flow_label"], 0x12345)
        c.check("ip6", ["hop_limit"], 64)
        c.check("ip6", ["next_header"], 6)
        # an 82 byte frame: no minimum-size padding
        c.check("ip6", ["trailer", "len"], 0)
        x.part(c, "ip6_p", "ip6", ["payload"])
        x.layer(c, "tcp", "ip6_p", "tcp")
        c.check("tcp", ["src_port"], 443)
        c.check("tcp", ["dst_port"], 51000)
        c.check("tcp", ["flags"], 0x02)
        c.check("tcp", ["options"], bytes([2, 4, 5, 0xB4]))
        # a 20 bit flow label doesn't take 21 bits (the crate asserts `is_err`)
        x.update(c, "bad", "ip6", ["flow_label"], x.to(c, 1 << 20))
        c.write_var_err("bad", "range", "ip6_flow", "ipv6")

        # ethernet_qinq_ipv4_icmp
        c = case("ethernet", "ethernet_qinq_ipv4_icmp")
        x.bytes_of(c, "raw", ETH_QINQ_IPV4_ICMP)
        x.layer(c, "f", "raw", "ethernet")
        c.check("f", ["ethertype"], 0x88A8)
        x.part(c, "f_p", "f", ["payload"])
        x.layer(c, "outer", "f_p", "vlan")
        c.check("outer", ["pcp"], 3)
        c.check("outer", ["vid"], 10)
        c.check("outer", ["ethertype"], 0x8100)
        x.part(c, "outer_p", "outer", ["payload"])
        x.layer(c, "inner", "outer_p", "vlan")
        c.check("inner", ["vid"], 200)
        c.check("inner", ["ethertype"], 0x0800)
        x.part(c, "inner_p", "inner", ["payload"])
        x.layer(c, "ip", "inner_p", "ipv4")
        c.check("ip", ["dont_fragment"], False)
        c.check("ip", ["protocol"], 1)
        x.part(c, "ip_p", "ip", ["payload"])
        x.layer(c, "icmp", "ip_p", "icmp")
        c.check("icmp", ["icmp_type"], 8)
        c.check("icmp", ["code"], 0)
        c.check("icmp", ["rest_of_header"], bytes([0, 1, 0, 7]))
        c.check("icmp", ["data"], b"abcdefghijklmnop")

        # ethernet_arp
        c = case("ethernet", "ethernet_arp")
        x.bytes_of(c, "raw", ETH_ARP)
        x.layer(c, "f", "raw", "ethernet")
        c.check("f", ["ethertype"], 0x0806)
        x.part(c, "f_p", "f", ["payload"])
        x.layer(c, "arp", "f_p", "arp")
        c.check("arp", ["htype"], 1)
        c.check("arp", ["ptype"], 0x0800)
        c.check("arp", ["oper"], 1)
        c.check("arp", ["sender_proto"], bytes([192, 168, 1, 10]))
        c.check("arp", ["target_proto"], bytes([192, 168, 1, 1]))
        c.check("arp", ["trailer", "len"], 18)
        # one length field drives both hardware addresses; inconsistent lengths can't be written
        x.update(c, "bad", "arp", ["target_hw"], x.to(c, bytes(8)))
        c.write_var_err("bad", "inconsistent", "arp_target_hw", "arp")

    if "dns_full" in mirrors and "dns_name" in mirrors:
        # dns_response
        c = case("dns_full", "dns_response")
        cn = x.shared(c, mirrors["dns_name"], c.label)
        x.rt(c, "m", DNS_RESPONSE)
        x.bytes_of(c, "msg", DNS_RESPONSE)
        c.check("m", ["id"], 0xBEEF)
        for f_ in ["qr", "rd", "ra"]:
            c.check("m", [f_], True)
        c.check("m", ["questions", "len"], 1)
        x.dns_name(c, cn, "msg", "m", ["questions", 0, "name"], "www.example.com")
        c.check("m", ["answers", "len"], 3)
        c.check("m", ["answers", 0, "name", ("var", "Pointer")], 12)
        x.variant(c, "m", ["answers", 0, "data"], "Cname")
        x.dns_name(c, cn, "msg", "m", ["answers", 0, "data", ("var", "Cname")], "example.com")
        x.variant(c, "m", ["answers", 1, "data"], "A")
        c.check("m", ["answers", 1, "data", ("var", "A")], bytes([93, 184, 216, 34]))
        x.variant(c, "m", ["answers", 2, "data"], "Aaaa")
        c.check("m", ["additional", 0, "ttl"], 60)
        x.variant(c, "m", ["additional", 0, "data"], "Txt")
        x.list_(c, "m", ["additional", 0, "data", ("var", "Txt")], ["v=spf1 -all", "hello"])
        # pointer offsets have 14 bits (the crate asserts `is_err`)
        x.update(c, "bad", "m", ["answers", 0, "name"], x.to(c, Var("Name", "Pointer", 0x4000)))
        c.write_var_err("bad", "custom", "offset")

    # ntp
    c = case("ntp", "ntp")
    x.rt(c, "p", NTP_RESPONSE)
    for f_, v in [("leap", 0), ("version", 4), ("mode", 4), ("stratum", 2), ("poll", 6), ("precision", -23)]:
        c.check("p", [f_], v)
    c.check("p", ["ref_id"], b"GPS\0")
    c.check("p", ["xmit_ts"], 0xE7C0A8C340000000)
    c.check("p", ["extensions", "len"], 0)

    # dhcp
    c = case("dhcp", "dhcp")
    x.rt(c, "m", DHCP_DISCOVER)
    c.check("m", ["xid"], 0x3903F326)
    c.check("m", ["broadcast"], True)
    c.check("m", ["flags_reserved"], 0)
    c.check("m", ["chaddr"], bytes([0x00, 0x05, 0x3C, 0x04, 0x8D, 0x59] + [0] * 10))
    opts = ["options"]
    x.variant(c, "m", opts + [0], "MessageType")
    c.check("m", opts + [0, ("var", "MessageType")], 1)
    x.variant(c, "m", opts + [1], "Other")
    c.check("m", opts + [1, ("var", "Other"), "code"], 61)
    c.check("m", opts + [1, ("var", "Other"), "data", "len"], 7)
    x.variant(c, "m", opts + [2], "RequestedIp")
    c.check("m", opts + [2, ("var", "RequestedIp")], bytes([192, 168, 1, 100]))
    x.variant(c, "m", opts + [3], "Hostname")
    c.check("m", opts + [3, ("var", "Hostname")], "host1")
    x.variant(c, "m", opts + [4], "ParameterRequestList")
    c.check("m", opts + [4, ("var", "ParameterRequestList")], bytes([1, 3, 6, 15]))
    c.check("m", opts + ["len"], 8)
    for i, vn in [(5, "Pad"), (6, "Pad"), (7, "End")]:
        x.variant(c, "m", opts + [i], vn)
    # options: 3 + 9 + 6 + 7 + 6 + 2 pad + 1 end
    c.check("m", ["padding", "len"], 300 - 240 - 34)
    # missing End option (the crate asserts `is_err`): the cut is in the parameter list option's body (4 bytes
    # announced at 266, 2 left)
    x.read_err(c, DHCP_DISCOVER[: 240 + 29], "eof", "var_params_body", 267)

    # tls_client_hello
    c = case("tls", "tls_client_hello")
    x.rt(c, "r", TLS_CLIENT_HELLO)
    c.check("r", ["version"], 0x0301)
    ch = ["content", ("var", "Handshake"), ("var", "ClientHello")]
    c.check("r", ch + ["version"], 0x0303)
    c.check("r", ch + ["session_id", "len"], 32)
    x.list_(c, "r", ch + ["cipher_suites"], [0x1301, 0x1302, 0xC02B, 0xC02F])
    c.check("r", ch + ["compression_methods"], bytes([0]))
    c.check("r", ch + ["extensions", "len"], 3)
    ext = ch + ["extensions"]
    x.variant(c, "r", ext + [0], "ServerName")
    c.check("r", ext + [0, ("var", "ServerName"), 0, "name"], "example.com")
    x.variant(c, "r", ext + [1], "SupportedVersions")
    x.list_(c, "r", ext + [1, ("var", "SupportedVersions")], [0x0304, 0x0303])
    x.variant(c, "r", ext + [2], "SupportedGroups")
    x.list_(c, "r", ext + [2, ("var", "SupportedGroups")], [0x001D, 0x0017])
    # adding an extension: four nested lengths (record, handshake u24, extensions, extension) are all derived
    x.update(
        c,
        "more",
        "r",
        ext,
        x.append(c, [Var("Extension", "Other", Rec("OtherExtension", ext_type=0xFF01, data=bytes([0])))]),
    )
    c.write_var("out", "more")
    c.check("out", ["len"], len(TLS_CLIENT_HELLO) + 5)
    x.same_after_read(c, "out", "more")

    # http2
    c = case("http2", "http2")
    x.rt(c, "s", H2_CLIENT_START)
    fr = ["frames"]
    c.check("s", fr + ["len"], 4)
    x.variant(c, "s", fr + [0, "body"], "Settings")
    st = fr + [0, "body", ("var", "Settings")]
    c.check("s", st + ["len"], 3)
    for i, (id_, v) in enumerate([(1, 65536), (3, 1000), (4, 6291456)]):
        c.check("s", st + [i, "id"], id_)
        c.check("s", st + [i, "value"], v)
    x.variant(c, "s", fr + [1, "body"], "WindowUpdate")
    c.check("s", fr + [1, "body", ("var", "WindowUpdate"), "reserved"], False)
    c.check("s", fr + [1, "body", ("var", "WindowUpdate"), "increment"], 15663105)
    x.variant(c, "s", fr + [2, "body"], "Ping")
    c.check("s", fr + [2, "body", ("var", "Ping")], b"pingpong")
    c.check("s", fr + [3, "stream_id"], 1)
    c.check("s", fr + [3, "flags"], 0x05)
    x.variant(c, "s", fr + [3, "body"], "Other")
    c.check("s", fr + [3, "body", ("var", "Other"), "frame_type"], 1)
    # bad preface (the crate asserts the node; the offset is after the preface's bytes)
    bad = bytearray(H2_CLIENT_START)
    bad[0] = ord("X")
    x.read_err(c, bytes(bad), "magic", "preface", 24)


def real_cases(mirrors, x, case):
    """The crate's real.rs assertions as case scripts (as `network_cases`)."""

    def is_header(name):
        return lambda h: x.ieq(x.builder.field(h, "name"), name)

    def not_header(name):
        return lambda h: x.builder.not_(x.ieq(x.builder.field(h, "name"), name))

    if "http_request" in mirrors:
        # http_request_curl
        c = case("http_request", "http_request_curl")
        x.rt(c, "r", HTTP_REQUEST_CURL)
        c.check("r", ["method"], "GET")
        c.check("r", ["target"], "/hello.txt")
        c.check("r", ["version"], "HTTP/1.1")
        c.check("r", ["headers", "len"], 3)
        for i, n in enumerate(["Host", "User-Agent", "Accept"]):
            c.check("r", ["headers", i, "name"], n)
        c.check("r", ["headers", 2, "value"], "*/*")
        x.variant(c, "r", ["body"], "None")
        # header injection is a write error (the crate asserts `is_err`)
        x.update(c, "bad", "r", ["headers", 0, "value"], x.to(c, "x\r\nEvil: 1"))
        c.write_var_err("bad", "custom", "headers_value")
        x.update(c, "bad2", "r", ["headers", 0, "name"], x.to(c, "Bad Name"))
        c.write_var_err("bad2", "custom", "headers_name")

        # http_request_with_body
        c = case("http_request", "http_request_with_body")
        x.rt(c, "r", b"POST /submit HTTP/1.1\r\nHost: x\r\ncontent-length: 5\r\n\r\nhello")
        x.variant(c, "r", ["body"], "Length")
        c.check("r", ["body", ("var", "Length")], b"hello")

    if "http_response" in mirrors:
        # http_response_python
        c = case("http_response", "http_response_python")
        x.rt(c, "r", HTTP_RESPONSE_PYTHON)
        c.check("r", ["version"], "HTTP/1.0")
        c.check("r", ["status"], 200)
        c.check("r", ["reason"], "OK")
        c.check("r", ["headers", "len"], 5)
        x.header(c, "r", ["headers"], "content-type", "text/plain")
        x.variant(c, "r", ["body"], "Length")
        c.check("r", ["body", ("var", "Length")], b"Hello from a real server.\n")
        # the Content-Length header is user data, so it's checked against the body rather than silently rewritten
        x.update(c, "bad", "r", ["body"], x.to(c, Var("Body", "Length", b"longer body")))
        # the header's derived length wins (created first): the body's own length loses and reports the mismatch
        c.write_var_err("bad", "inconsistent", "length_body")
        x.update(c, "fixed", "bad", ["headers"], x.map_(c, is_header("content-length"), ["value"], x.to(c, "11")))
        c.write_var("out", "fixed")
        x.same_after_read(c, "out", "fixed")
        # without Content-Length or chunking, a response body runs to the end
        x.update(c, "close0", "r", ["headers"], x.rebuild(c, not_header("content-length")))
        x.update(c, "close", "close0", ["body"], x.to(c, Var("Body", "UntilClose", b"streamed")))
        c.write_var("out2", "close")
        x.same_after_read(c, "out2", "close")
        c.read_var("close_back", "out2")
        x.variant(c, "close_back", ["body"], "UntilClose")
        c.check("close_back", ["body", ("var", "UntilClose")], b"streamed")

        # http_response_chunked
        c = case("http_response", "http_response_chunked")
        x.rt(c, "r", HTTP_RESPONSE_CHUNKED)
        x.variant(c, "r", ["body"], "Chunked")
        ck = ["body", ("var", "Chunked")]
        x.list_(c, "r", ck + ["chunks"], [b"Mozilla", b"Developer", b"Network"])
        c.check("r", ck + ["trailers", 0, "name"], "Expires")
        # a chunked body without the header that says so can't be written
        x.update(c, "bad", "r", ["headers"], x.rebuild(c, not_header("transfer-encoding")))
        c.write_var_err("bad", "inconsistent", "body")
        # nor can an empty chunk, which would end the body early (the crate asserts `is_err`)
        x.update(c, "bad2", "r", ck + ["chunks"], x.rebuild(c, None, extra_before=(1, b"")))
        # the derived predicate wins (created first): the option's presence loses and reports the mismatch
        c.write_var_err("bad2", "inconsistent", "chunk")
        # truncated in the middle of a chunk (the crate asserts `is_err`)
        x.read_err(c, HTTP_RESPONSE_CHUNKED[:90], "eof", "chunk_data", 88)

    # tls_record_layer
    for label, data, types in [
        ("tls_record_layer_13_client", TLS13_CLIENT, [22, 20, 23, 23, 23]),
        ("tls_record_layer_12_client", TLS12_CLIENT, [22, 22, 20, 22, 23, 21]),
    ]:
        c = case("tls_records", label)
        x.rt(c, "r", data)
        x.ints(c, "r", ["records"], "content_type", types)
    for label, data, n in [
        ("tls_record_layer_13_server", TLS13_SERVER, 10),
        ("tls_record_layer_12_server", TLS12_SERVER, 9),
    ]:
        c = case("tls_records", label)
        x.rt(c, "r", data)
        c.check("r", ["records", "len"], n)

    # tls_client_hello_real
    for label, data, ext_count, tls13 in [
        ("tls_client_hello_real_13", TLS13_CLIENT, 10, True),
        ("tls_client_hello_real_12", TLS12_CLIENT, 8, False),
    ]:
        c = case("tls", label)
        x.rt(c, "rec", first_record(data))
        exts = ["content", ("var", "Handshake"), ("var", "ClientHello"), "extensions"]
        c.check("rec", exts + ["len"], ext_count)
        x.find(c, "rec", exts, "ServerName", [0, "name"], "sni", "example.com")
        # `versions.map(|v| v.contains(&0x0304))`: some(true) with TLS 1.3, none without the extension
        x.contains(c, "rec", exts, "SupportedVersions", 0x0304, "versions contain 0304", True if tls13 else None)

    def handshake(label, stream):
        c = case("tls_records", label)
        x.rt(c, "records", stream)
        x.plaintext_handshake(c, "hs", "records")
        h = x.shared(c, mirrors["tls_handshake"], label)
        h.read_var("h", "hs")
        h.write_var("h_out", "h")
        x.same(h, "h_out", "hs")
        return h

    # tls13_server_hello_real
    h = handshake("tls13_server_hello_real", TLS13_SERVER)
    h.check("h", ["messages", "len"], 1)
    x.variant(h, "h", ["messages", 0], "ServerHello")
    sh = ["messages", 0, ("var", "ServerHello")]
    h.check("h", sh + ["version"], 0x0303)
    x.selected(h, "h", sh + ["extensions"], 0x0304)
    # the hybrid post-quantum group (X25519MLKEM768) has a large key share
    x.find(h, "h", sh + ["extensions"], "KeyShare", ["group"], "key share group", 0x11EC)
    x.find(h, "h", sh + ["extensions"], "KeyShare", ["key_exchange", "len"], "key share length", 1120)

    # tls12_server_flight_real
    h = handshake("tls12_server_flight_real", TLS12_SERVER)
    h.check("h", ["messages", "len"], 5)
    for i, kind in enumerate(["ServerHello", "Certificate", "Other", "ServerHelloDone", "Other"]):
        x.variant(h, "h", ["messages", i], kind)
    h.check("h", ["messages", 2, ("var", "Other"), "hs_type"], 12)
    h.check("h", ["messages", 4, ("var", "Other"), "hs_type"], 4)
    x.list_(h, "h", ["messages", 1, ("var", "Certificate")], [SERVER_CERT_DER])
    h.check("h", ["messages", 0, ("var", "ServerHello"), "version"], 0x0303)

    # tls12_client_flight_real
    h = handshake("tls12_client_flight_real", TLS12_CLIENT)
    x.variant(h, "h", ["messages", 0], "ClientHello")
    x.variant(h, "h", ["messages", 1], "Other")
    h.check("h", ["messages", 1, ("var", "Other"), "hs_type"], 16)


def cases(builder, k, mirrors):
    out = []

    def case(schema, label):
        c = Case(builder, k, mirrors[schema], label)
        out.append(c)
        return c

    x = Checks(builder, k)
    network_cases(mirrors, x, case)
    real_cases(mirrors, x, case)
    return out


def module(builder):
    return iby_fns.test_module(builder, functions(builder), setup, cases)


def expected_text(builder):
    """The expected log: the lines the crate's assertions call for."""
    return iby_fns.expected_log(builder, functions(builder), setup, cases)
