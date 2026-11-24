"""inarybay-llvm-network-<case>.atz (one app per case, inarybay_llvm_cases.NETWORK; tests/model's .att files from
`python3 -m builders.model`) and the setup module inarybay-llvm-network-test-setup.atz: the crate's network
protocol tests (crate_tests/src/network.rs) and its tests over real captured traffic (crate_tests/src/real.rs) over
the schemas of inarybay_network.py on the llvm target: the dynamic target's case scripts
(inarybay_network_test.network_cases, real_cases: the same vectors, captures, values and assertions) over llvm cases
(inarybay_llvm_check.Case and Checks mirror inarybay_check.Case and the dynamic test's Checks), each case an llvm app
silent when it passes (inarybay_llvm_check). The custom nodes' code is the constant functions of the setup module
(inarybay_llvm_functions.LlvmFunctions).

A crate test comparing whole values (`read(write(v)) == v`) is ported as the dynamic test does: the value read back
from the written bytes writes the same bytes again. The dynamic test's `dns_name` (a name followed through
compression pointers at run time) walks the message's bytes at build time here (inarybay_llvm_check.Checks.dns_name):
the labels checked in place, a pointer's offset checked and the name at that offset read by the name procedure's
own reader (the `dns_name` schema). Error cases check the error's kind, node id and offset (a write error's offset
is -1).

Cases depending on themodel-llvm features still being added: `dns_response` (recursive types: a label holding the
next name; the `dns_full` and `dns_name` schemas).

Not ported: `http_request` and `http_response` (their node functions are text processing over UTF-8 strings:
`str_from_utf8`, trimming, case-insensitive comparison, integer parsing and formatting; the llvm target has byte
vecs for strings and no text helper library yet), and, as the dynamic test, the crate's async test and its codegen
variants (simple errors, unbuffered writes)."""

from ..source_builder import entry
from . import inarybay_network, inarybay_network_test
from .inarybay_llvm_cases import NETWORK
from .inarybay_llvm_check import Checks, Suite, check_labels, setup_module
from .inarybay_llvm_functions import DERIVE, READ, WRITE, LlvmFunctions

QUALIFIER = "inarybay_llvm_network_test"
SETUP_FILE = NETWORK.setup_file

# the http schemas' node functions are text processing the llvm layer has no helpers for (the module docstring)
CASES = {name: case for name, case in inarybay_network.CASES.items() if name not in ("http_request", "http_response")}


def functions(builder):
    node_functions = LlvmFunctions(builder, QUALIFIER)
    inputs, written_value, context = (
        node_functions.argument("inputs"),
        node_functions.argument("value"),
        node_functions.argument("context"),
    )

    def u8(value):
        return node_functions.number(value, "u8")

    def u16(value):
        return node_functions.number(value, "u16")

    def i32(value):
        return node_functions.number(value, "i32")

    # ethernet: the UDP payload length (the UDP length less its 8 byte header), and back
    node_functions.function(
        "minus8_read",
        READ,
        node_functions.valued(
            "__result",
            builder.let("__input", inputs),
            builder.if_only(
                builder.module_builder.operator_lt(builder.use("__input"), u16(8)),
                node_functions.throw("length below header size"),
            ),
            builder.module_builder.operator_sub(builder.use("__input"), u16(8)),
        ),
    )
    node_functions.function(
        "minus8_write",
        WRITE,
        node_functions.valued(
            "__result",
            builder.let("__written", written_value),
            builder.if_only(
                builder.module_builder.operator_gt(builder.use("__written"), u16(0xFFFF - 8)),
                node_functions.throw("length too large"),
            ),
            builder.module_builder.operator_add(builder.use("__written"), u16(8)),
        ),
    )
    # ethernet: a header length in 32-bit words to the options' length after the 20 byte fixed header, and back
    node_functions.function(
        "words_read",
        READ,
        node_functions.valued(
            "__result",
            builder.let("__input", inputs),
            builder.if_only(
                builder.module_builder.operator_lt(builder.use("__input"), u8(5)),
                node_functions.throw("header length below the minimum header size"),
            ),
            builder.module_builder.operator_sub(
                builder.module_builder.operator_mul(builder.use("__input"), u8(4)), u8(20)
            ),
        ),
    )
    node_functions.function(
        "words_write",
        WRITE,
        node_functions.valued(
            "__result",
            builder.let("__written", written_value),
            builder.if_only(
                node_functions.or_(
                    builder.not_(
                        builder.equal(builder.module_builder.operator_mod(builder.use("__written"), u8(4)), u8(0))
                    ),
                    builder.module_builder.operator_gt(builder.use("__written"), u8(40)),
                ),
                node_functions.throw("options must be a multiple of 4 bytes, at most 40"),
            ),
            builder.module_builder.operator_div(
                builder.module_builder.operator_add(builder.use("__written"), u8(20)), u8(4)
            ),
        ),
    )
    # ethernet: the IPv4 payload length (the total length less the header length, the IHL in context), and back
    node_functions.function(
        "ip4_payload_length_read",
        READ,
        node_functions.valued(
            "__result",
            builder.let("__input", inputs),
            builder.let(
                "__header_length", builder.module_builder.operator_mul(node_functions.wrap(context, "u16"), u16(4))
            ),
            builder.if_only(
                builder.module_builder.operator_lt(builder.use("__input"), builder.use("__header_length")),
                node_functions.throw("total length below header length"),
            ),
            builder.module_builder.operator_sub(builder.use("__input"), builder.use("__header_length")),
        ),
    )
    node_functions.function(
        "ip4_payload_length_write",
        WRITE,
        node_functions.valued(
            "__result",
            builder.let(
                "__total",
                builder.module_builder.operator_add(
                    node_functions.wrap(written_value, "i32"),
                    builder.module_builder.operator_mul(node_functions.wrap(context, "i32"), i32(4)),
                ),
            ),
            builder.if_only(
                builder.module_builder.operator_gt(builder.use("__total"), i32(0xFFFF)),
                node_functions.throw("packet too long"),
            ),
            node_functions.wrap(builder.use("__total"), "u16"),
        ),
    )
    # dns: a compression pointer's 14-bit offset from its two parts (the inputs `hi`, `lo` in creation order), and
    # back
    node_functions.function(
        "dns_pointer_read",
        READ,
        builder.module_builder.operator_add(
            builder.module_builder.operator_mul(
                node_functions.wrap(builder.module_builder.field(inputs, builder.number(0)), "u16"), u16(256)
            ),
            node_functions.wrap(builder.module_builder.field(inputs, builder.number(1)), "u16"),
        ),
    )
    node_functions.function(
        "dns_pointer_write",
        WRITE,
        node_functions.valued(
            "__result",
            builder.let("__written", written_value),
            builder.if_only(
                builder.module_builder.operator_ge(builder.use("__written"), u16(0x4000)),
                node_functions.throw("compression pointer offset must be below 0x4000"),
            ),
            builder.tuple(
                node_functions.wrap(builder.module_builder.operator_div(builder.use("__written"), u16(256)), "u8"),
                node_functions.wrap(builder.module_builder.operator_mod(builder.use("__written"), u16(256)), "u8"),
            ),
        ),
    )
    # dhcp: the option list ends with the End option
    node_functions.function(
        "dhcp_is_end",
        DERIVE,
        builder.match_of(context, "__option", node_functions.false(), entry("End", node_functions.true())),
    )
    return node_functions


def suite(builder):
    """The suite, its cases made."""
    test_suite = Suite(builder, CASES, functions(builder).names.keys(), SETUP_FILE)
    checks = Checks()
    inarybay_network_test.network_cases(test_suite.mirrors, checks, test_suite.case)
    inarybay_network_test.real_cases(test_suite.mirrors, checks, test_suite.case)
    check_labels(test_suite, NETWORK)
    return test_suite


def module(builder, part):
    """`part`: "setup" or a case's label."""
    if part == "setup":
        return setup_module(builder, QUALIFIER, CASES, functions(builder))
    return suite(builder).finish_case(part)
