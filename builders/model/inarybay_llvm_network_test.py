"""inarybay-llvm-network-<case>.atz (one app per case, iby_llvm_cases.NETWORK; tests/model's .att files from
`python3 -m builders.model`) and the setup module inarybay-llvm-network-test-setup.atz: the crate's network
protocol tests (crate_tests/src/network.rs) and its tests over real captured traffic (crate_tests/src/real.rs) over
the schemas of inarybay_network.py on the llvm target: the dynamic target's case scripts
(inarybay_network_test.network_cases, real_cases: the same vectors, captures, values and assertions) over llvm cases
(iby_llvm_check.Case and Checks mirror iby_check.Case and the dynamic test's Checks), each case an llvm app silent
when it passes (iby_llvm_check). The custom nodes' code is the constant functions of the setup module
(iby_llvm_fns.LlvmFns).

A crate test comparing whole values (`read(write(v)) == v`) is ported as the dynamic test does: the value read back
from the written bytes writes the same bytes again. The dynamic test's `dns_name` (a name followed through
compression pointers at run time) walks the message's bytes at build time here (iby_llvm_check.Checks.dns_name):
the labels checked in place, a pointer's offset checked and the name at that offset read by the name procedure's
own reader (the `dns_name` schema). Error cases check the error's kind, node id and offset (a write error's offset
is -1).

Cases depending on themodel-llvm features still being added: `dns_response` (recursive types: a label holding the
next name; the `dns_full` and `dns_name` schemas).

Not ported: `http_request` and `http_response` (their node functions are text processing over UTF-8 strings:
`str_from_utf8`, trimming, case-insensitive comparison, integer parsing and formatting; the llvm target has byte
vecs for strings and no text helper library yet), and, as the dynamic test, the crate's async test and its codegen
variants (simple errors, unbuffered writes)."""

from ..eco_mb import entry
from . import inarybay_network, inarybay_network_test
from .iby_llvm_cases import NETWORK
from .iby_llvm_check import Checks, Suite, check_labels, setup_module
from .iby_llvm_fns import DERIVE, READ, WRITE, LlvmFns

QUAL = "inarybay_llvm_network_test"
SETUP_FILE = NETWORK.setup_file

# the http schemas' node functions are text processing the llvm layer has no helpers for (the module docstring)
CASES = {k: v for k, v in inarybay_network.CASES.items() if k not in ("http_request", "http_response")}


def functions(builder):
    f = LlvmFns(builder, QUAL)
    s, v, cx = f.arg("inputs"), f.arg("value"), f.arg("context")

    def u8(x):
        return f.n(x, "u8")

    def u16(x):
        return f.n(x, "u16")

    def i32(x):
        return f.n(x, "i32")

    # ethernet: the UDP payload length (the UDP length less its 8 byte header), and back
    f.func(
        "minus8_read",
        READ,
        f.valued(
            "__m",
            builder.let("__s", s),
            builder.if_only(
                builder.module_builder.operator_lt(builder.use("__s"), u16(8)), f.throw("length below header size")
            ),
            builder.module_builder.operator_sub(builder.use("__s"), u16(8)),
        ),
    )
    f.func(
        "minus8_write",
        WRITE,
        f.valued(
            "__m",
            builder.let("__v", v),
            builder.if_only(
                builder.module_builder.operator_gt(builder.use("__v"), u16(0xFFFF - 8)), f.throw("length too large")
            ),
            builder.module_builder.operator_add(builder.use("__v"), u16(8)),
        ),
    )
    # ethernet: a header length in 32-bit words to the options' length after the 20 byte fixed header, and back
    f.func(
        "words_read",
        READ,
        f.valued(
            "__m",
            builder.let("__s", s),
            builder.if_only(
                builder.module_builder.operator_lt(builder.use("__s"), u8(5)),
                f.throw("header length below the minimum header size"),
            ),
            builder.module_builder.operator_sub(builder.module_builder.operator_mul(builder.use("__s"), u8(4)), u8(20)),
        ),
    )
    f.func(
        "words_write",
        WRITE,
        f.valued(
            "__m",
            builder.let("__v", v),
            builder.if_only(
                f.or_(
                    builder.not_(builder.equal(builder.module_builder.operator_mod(builder.use("__v"), u8(4)), u8(0))),
                    builder.module_builder.operator_gt(builder.use("__v"), u8(40)),
                ),
                f.throw("options must be a multiple of 4 bytes, at most 40"),
            ),
            builder.module_builder.operator_div(builder.module_builder.operator_add(builder.use("__v"), u8(20)), u8(4)),
        ),
    )
    # ethernet: the IPv4 payload length (the total length less the header length, the IHL in context), and back
    f.func(
        "ip4_payload_len_read",
        READ,
        f.valued(
            "__m",
            builder.let("__s", s),
            builder.let("__h", builder.module_builder.operator_mul(f.wrap(cx, "u16"), u16(4))),
            builder.if_only(
                builder.module_builder.operator_lt(builder.use("__s"), builder.use("__h")),
                f.throw("total length below header length"),
            ),
            builder.module_builder.operator_sub(builder.use("__s"), builder.use("__h")),
        ),
    )
    f.func(
        "ip4_payload_len_write",
        WRITE,
        f.valued(
            "__m",
            builder.let(
                "__t",
                builder.module_builder.operator_add(
                    f.wrap(v, "i32"), builder.module_builder.operator_mul(f.wrap(cx, "i32"), i32(4))
                ),
            ),
            builder.if_only(
                builder.module_builder.operator_gt(builder.use("__t"), i32(0xFFFF)), f.throw("packet too long")
            ),
            f.wrap(builder.use("__t"), "u16"),
        ),
    )
    # dns: a compression pointer's 14-bit offset from its two parts (the inputs `hi`, `lo` in creation order), and
    # back
    f.func(
        "dns_pointer_read",
        READ,
        builder.module_builder.operator_add(
            builder.module_builder.operator_mul(
                f.wrap(builder.module_builder.field(s, builder.number(0)), "u16"), u16(256)
            ),
            f.wrap(builder.module_builder.field(s, builder.number(1)), "u16"),
        ),
    )
    f.func(
        "dns_pointer_write",
        WRITE,
        f.valued(
            "__m",
            builder.let("__v", v),
            builder.if_only(
                builder.module_builder.operator_ge(builder.use("__v"), u16(0x4000)),
                f.throw("compression pointer offset must be below 0x4000"),
            ),
            builder.tuple(
                f.wrap(builder.module_builder.operator_div(builder.use("__v"), u16(256)), "u8"),
                f.wrap(builder.module_builder.operator_mod(builder.use("__v"), u16(256)), "u8"),
            ),
        ),
    )
    # dhcp: the option list ends with the End option
    f.func("dhcp_is_end", DERIVE, builder.match_of(cx, "__o", f.false(), entry("End", f.true())))
    return f


def suite(builder):
    """The suite, its cases made."""
    s = Suite(builder, CASES, functions(builder).names.keys(), SETUP_FILE)
    x = Checks()
    inarybay_network_test.network_cases(s.mirrors, x, s.case)
    inarybay_network_test.real_cases(s.mirrors, x, s.case)
    check_labels(s, NETWORK)
    return s


def module(builder, part):
    """`part`: "setup" or a case's label."""
    if part == "setup":
        return setup_module(builder, QUAL, CASES, functions(builder))
    return suite(builder).finish_case(part)
