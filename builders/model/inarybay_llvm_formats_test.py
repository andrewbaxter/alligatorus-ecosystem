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

from ..eco_mb import p
from . import inarybay_formats, inarybay_formats_test
from .iby_llvm_cases import FORMATS
from .iby_llvm_check import Suite, check_labels, setup_module
from .iby_llvm_fns import CHECK, COMPUTE, DERIVE, READ, WRITE, LlvmFns

QUAL = "inarybay_llvm_formats_test"
SETUP_FILE = FORMATS.setup_file


def crc32(f, bytes_expr):
    """The crate's crc32 (crate_tests/src/lib.rs) of the borrowed bytes `bytes_expr`, as a valued block."""
    e = f.e
    c, i, bb = e.v("__crc_c"), e.v("__crc_i"), e.v("__crc_b")

    def u32(x):
        return f.n(x, "u32")

    step = e.mb.set(
        c,
        e.if_else(
            e.eq(e.mb.operator_and(c, u32(1)), u32(0)),
            e.mb.operator_ushr(c, u32(1)),
            e.mb.operator_xor(e.mb.operator_ushr(c, u32(1)), u32(0xEDB88320)),
        ),
    )
    return f.valued(
        "__crc",
        e.let("__crc_b", bytes_expr),
        e.let("__crc_c", u32(0xFFFFFFFF)),
        e.let("__crc_i", f.n(0, "usize")),
        f.while_(
            "__crc_l",
            e.mb.operator_lt(i, e.fld(bb, "len")),
            e.mb.set(c, e.mb.operator_xor(c, f.wrap(e.call(e.fld(bb, "at"), i), "u32"))),
            *[step] * 8,
            e.mb.set(i, e.mb.operator_add(i, f.n(1, "usize"))),
        ),
        e.mb.operator_xor(c, u32(0xFFFFFFFF)),
    )


def functions(e):
    f = LlvmFns(e, QUAL)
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
            e.let("__s", s),
            e.if_only(e.mb.operator_lt(e.v("__s"), u8(5)), f.throw("header length below the minimum header size")),
            e.mb.operator_sub(e.mb.operator_mul(e.v("__s"), u8(4)), u8(20)),
        ),
    )
    f.func(
        "tcp_opts_len_write",
        WRITE,
        f.valued(
            "__m",
            e.let("__v", v),
            e.if_only(
                f.or_(e.not_(e.eq(e.mb.operator_mod(e.v("__v"), u8(4)), u8(0))), e.mb.operator_gt(e.v("__v"), u8(40))),
                f.throw("options must be a multiple of 4 bytes, at most 40"),
            ),
            e.mb.operator_div(e.mb.operator_add(e.v("__v"), u8(20)), u8(4)),
        ),
    )
    # websocket: each extended length variant widens its length to the u64 payload length, and narrows it back
    f.func("ws_u16_widen_read", READ, f.wrap(s, "u64"))
    f.func(
        "ws_u16_widen_write",
        WRITE,
        f.valued(
            "__m",
            e.let("__v", v),
            e.if_only(e.mb.operator_gt(e.v("__v"), u64(0xFFFF)), f.throw("payload too long for 16 bit length")),
            f.wrap(e.v("__v"), "u16"),
        ),
    )
    f.func("ws_small_widen_read", READ, f.wrap(s, "u64"))
    f.func(
        "ws_small_widen_write",
        WRITE,
        f.valued(
            "__m",
            e.let("__v", v),
            e.if_only(e.mb.operator_ge(e.v("__v"), u64(126)), f.throw("payload too long for 7 bit length")),
            f.wrap(e.v("__v"), "u8"),
        ),
    )
    # png_crc: the crate's crc32, checked when reading, computed when writing
    f.func("png_crc_check", CHECK, e.if_only(e.not_(e.eq(s, crc32(f, cx))), f.throw("crc mismatch")))
    f.func("png_crc_compute", COMPUTE, crc32(f, cx))
    # labels: the array ends with the End label
    f.func("labels_is_end", DERIVE, e.match_of(cx, "__lb", f.false(), p("End", f.true())))
    # trailer, sized_at: constant positions
    for name, value in [("trailer_footer_dist", 5), ("trailer_section_dist", 3), ("sized_at_first_pos", 0)]:
        f.func(name, DERIVE, u64(value))
    return f


def suite(e):
    """The suite, its cases made."""
    s = Suite(e, inarybay_formats.CASES, functions(e).names.keys(), SETUP_FILE)
    inarybay_formats_test.scripts(s.case)
    check_labels(s, FORMATS)
    return s


def module(e, part):
    """`part`: "setup" or a case's label."""
    if part == "setup":
        return setup_module(e, QUAL, inarybay_formats.CASES, functions(e))
    return suite(e).finish_case(part)
