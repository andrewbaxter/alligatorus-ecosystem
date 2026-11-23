"""inarybay-llvm-formats-<case>.atz (one app per case, iby_llvm_cases.FORMATS; tests/model's .att files from
`python3 -m builders.model`) and the setup module inarybay-llvm-formats-test-setup.atz: the crate's real-world
format tests (crate_tests/src/formats.rs) over the schemas of inarybay_formats.py on the llvm target: the dynamic
target's case scripts (inarybay_formats_test.scripts, the same vectors, values and assertions) over llvm cases
(iby_llvm_check.Case mirrors iby_check.Case), each case an llvm app silent when it passes (iby_llvm_check). The
custom nodes' code is the constant functions of the setup module (iby_llvm_fns.LlvmFns: the crate's `quote!`
closures as llvm snippets).

Error cases check the error's kind, node id and offset (a write error's offset is `none`); where the crate asserts only
`is_err`, they are the ones the crate's algorithm gives (the dynamic test's).

Cases depending on themodel-llvm features still being added: `tree`, `dns` (recursive types: a node holding a list of
nodes, a label holding the next label) and `websocket` (the zero-field structs `ExtSmall`, `ExtU64`).

Not ported (as the dynamic test): the crate's async tests and its `*_unbuffered` and `simple_errors` variants."""

from ..eco_mb import entry
from . import inarybay_formats, inarybay_formats_test
from .iby_llvm_cases import FORMATS
from .iby_llvm_check import Suite, check_labels, setup_module
from .iby_llvm_fns import CHECK, COMPUTE, DERIVE, READ, WRITE, LlvmFns

QUAL = "inarybay_llvm_formats_test"
SETUP_FILE = FORMATS.setup_file


def crc32(f, bytes_expr):
    """The crate's crc32 (crate_tests/src/lib.rs) of the borrowed bytes `bytes_expr`, as a valued block."""
    builder = f.builder
    c, i, bb = builder.use("__crc_c"), builder.use("__crc_i"), builder.use("__crc_b")

    def u32(x):
        return f.n(x, "u32")

    step = builder.module_builder.set(
        c,
        builder.if_else(
            builder.equal(builder.module_builder.operator_and(c, u32(1)), u32(0)),
            builder.module_builder.operator_ushr(c, u32(1)),
            builder.module_builder.operator_xor(builder.module_builder.operator_ushr(c, u32(1)), u32(0xEDB88320)),
        ),
    )
    return f.valued(
        "__crc",
        builder.let("__crc_b", bytes_expr),
        builder.let("__crc_c", u32(0xFFFFFFFF)),
        builder.let("__crc_i", f.n(0, "usize")),
        f.while_(
            "__crc_l",
            builder.module_builder.operator_lt(i, builder.field(bb, "len")),
            builder.module_builder.set(
                c, builder.module_builder.operator_xor(c, f.wrap(builder.call(builder.field(bb, "at"), i), "u32"))
            ),
            *[step] * 8,
            builder.module_builder.set(i, builder.module_builder.operator_add(i, f.n(1, "usize"))),
        ),
        builder.module_builder.operator_xor(c, u32(0xFFFFFFFF)),
    )


def functions(builder):
    f = LlvmFns(builder, QUAL)
    s, v, cx = f.arg("inputs"), f.arg("value"), f.arg("context")

    def u8(x):
        return f.n(x, "u8")

    def u64(x):
        return f.n(x, "u64")

    # tcp / ipv4: the options length from the header length in 32-bit words, and back
    f.func(
        "tcp_opts_len_read",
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
        "tcp_opts_len_write",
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
    # websocket: each extended length variant widens its length to the u64 payload length, and narrows it back
    f.func("ws_u16_widen_read", READ, f.wrap(s, "u64"))
    f.func(
        "ws_u16_widen_write",
        WRITE,
        f.valued(
            "__m",
            builder.let("__v", v),
            builder.if_only(
                builder.module_builder.operator_gt(builder.use("__v"), u64(0xFFFF)),
                f.throw("payload too long for 16 bit length"),
            ),
            f.wrap(builder.use("__v"), "u16"),
        ),
    )
    f.func("ws_small_widen_read", READ, f.wrap(s, "u64"))
    f.func(
        "ws_small_widen_write",
        WRITE,
        f.valued(
            "__m",
            builder.let("__v", v),
            builder.if_only(
                builder.module_builder.operator_ge(builder.use("__v"), u64(126)),
                f.throw("payload too long for 7 bit length"),
            ),
            f.wrap(builder.use("__v"), "u8"),
        ),
    )
    # png_crc: the crate's crc32, checked when reading, computed when writing
    f.func(
        "png_crc_check", CHECK, builder.if_only(builder.not_(builder.equal(s, crc32(f, cx))), f.throw("crc mismatch"))
    )
    f.func("png_crc_compute", COMPUTE, crc32(f, cx))
    # labels: the array ends with the End label
    f.func("labels_is_end", DERIVE, builder.match_of(cx, "__lb", f.false(), entry("End", f.true())))
    # trailer, sized_at: constant positions
    for name, value in [("trailer_footer_dist", 5), ("trailer_section_dist", 3), ("sized_at_first_pos", 0)]:
        f.func(name, DERIVE, u64(value))
    return f


def suite(builder):
    """The suite, its cases made."""
    s = Suite(builder, inarybay_formats.CASES, functions(builder).names.keys(), SETUP_FILE)
    inarybay_formats_test.scripts(s.case)
    check_labels(s, FORMATS)
    return s


def module(builder, part):
    """`part`: "setup" or a case's label."""
    if part == "setup":
        return setup_module(builder, QUAL, inarybay_formats.CASES, functions(builder))
    return suite(builder).finish_case(part)
