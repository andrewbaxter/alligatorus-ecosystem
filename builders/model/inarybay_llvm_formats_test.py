"""inarybay-llvm-formats-<case>.atz (one app per case, inarybay_llvm_cases.FORMATS; tests/model's .att files from
`python3 -m builders.model`) and the setup module inarybay_llvm_formats_test_setup.atz: the crate's real-world
format tests (crate_tests/src/formats.rs) over the schemas of inarybay_formats.py on the llvm target: the dynamic
target's case scripts (inarybay_formats_test.scripts, the same vectors, values and assertions) over llvm cases
(inarybay_llvm_check.Case mirrors inarybay_check.Case), each case an llvm app silent when it passes
(inarybay_llvm_check). The custom nodes' code is the constant functions of the setup module
(inarybay_llvm_functions.LlvmFunctions: the crate's `quote!` closures as llvm snippets).

Error cases check the error's kind, node id and offset (a write error's offset is `none`); where the crate asserts only
`is_err`, they are the ones the crate's algorithm gives (the dynamic test's).

Cases depending on themodel_llvm features still being added: `tree`, `dns` (recursive types: a node holding a list of
nodes, a label holding the next label) and `websocket` (the zero-field structs `ExtSmall`, `ExtU64`).

Not ported (as the dynamic test): the crate's async tests and its `*_unbuffered` and `simple_errors` variants."""

from ..source_builder import entry
from . import inarybay_formats, inarybay_formats_test
from .inarybay_llvm_cases import FORMATS
from .inarybay_llvm_check import Suite, check_labels, setup_module
from .inarybay_llvm_functions import CHECK, COMPUTE, DERIVE, READ, WRITE, LlvmFunctions

QUALIFIER = "inarybay_llvm_formats_test"
SETUP_FILE = FORMATS.setup_file


def crc32(node_functions, bytes_expr):
    """The crate's crc32 (crate_tests/src/lib.rs) of the borrowed bytes `bytes_expr`, as a valued block."""
    builder = node_functions.builder
    crc_value, index, bit, crc_bytes = (
        builder.use("__crc_value"),
        builder.use("__crc_index"),
        builder.use("__crc_bit"),
        builder.use("__crc_bytes"),
    )

    def u32(value):
        return node_functions.number(value, "u32")

    step = builder.module_builder.set(
        crc_value,
        builder.if_else(
            builder.equal(builder.module_builder.operator_and(crc_value, u32(1)), u32(0)),
            builder.module_builder.operator_ushr(crc_value, u32(1)),
            builder.module_builder.operator_xor(
                builder.module_builder.operator_ushr(crc_value, u32(1)), u32(0xEDB88320)
            ),
        ),
    )
    return node_functions.valued(
        "__crc",
        builder.let("__crc_bytes", bytes_expr),
        builder.let("__crc_value", u32(0xFFFFFFFF)),
        builder.let("__crc_index", node_functions.number(0, "usize")),
        builder.let("__crc_bit", u32(0)),
        node_functions.while_(
            "__crc_loop",
            builder.module_builder.operator_lt(index, builder.field(crc_bytes, "len")),
            builder.module_builder.set(
                crc_value,
                builder.module_builder.operator_xor(
                    crc_value, node_functions.wrap(builder.call(builder.field(crc_bytes, "at"), index), "u32")
                ),
            ),
            builder.module_builder.set(bit, u32(0)),
            node_functions.while_(
                "__crc_bit_loop",
                builder.module_builder.operator_lt(bit, u32(8)),
                step,
                builder.module_builder.set(bit, builder.module_builder.operator_add(bit, u32(1))),
            ),
            builder.module_builder.set(
                index, builder.module_builder.operator_add(index, node_functions.number(1, "usize"))
            ),
        ),
        builder.module_builder.operator_xor(crc_value, u32(0xFFFFFFFF)),
    )


def functions(builder):
    node_functions = LlvmFunctions(builder, QUALIFIER)
    inputs, written_value, context = (
        node_functions.argument("inputs"),
        node_functions.argument("value"),
        node_functions.argument("context"),
    )

    def u8(value):
        return node_functions.number(value, "u8")

    def u64(value):
        return node_functions.number(value, "u64")

    # tcp / ipv4: the options length from the header length in 32-bit words, and back
    node_functions.function(
        "tcp_options_length_read",
        READ,
        node_functions.valued(
            "__result",
            builder.let("__header_length", inputs),
            builder.if_only(
                builder.module_builder.operator_lt(builder.use("__header_length"), u8(5)),
                node_functions.throw("header length below the minimum header size"),
            ),
            builder.module_builder.operator_sub(
                builder.module_builder.operator_mul(builder.use("__header_length"), u8(4)), u8(20)
            ),
        ),
    )
    node_functions.function(
        "tcp_options_length_write",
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
    # websocket: each extended length variant widens its length to the u64 payload length, and narrows it back
    node_functions.function("websocket_u16_widen_read", READ, node_functions.wrap(inputs, "u64"))
    node_functions.function(
        "websocket_u16_widen_write",
        WRITE,
        node_functions.valued(
            "__result",
            builder.let("__written", written_value),
            builder.if_only(
                builder.module_builder.operator_gt(builder.use("__written"), u64(0xFFFF)),
                node_functions.throw("payload too long for 16 bit length"),
            ),
            node_functions.wrap(builder.use("__written"), "u16"),
        ),
    )
    node_functions.function("websocket_small_widen_read", READ, node_functions.wrap(inputs, "u64"))
    node_functions.function(
        "websocket_small_widen_write",
        WRITE,
        node_functions.valued(
            "__result",
            builder.let("__written", written_value),
            builder.if_only(
                builder.module_builder.operator_ge(builder.use("__written"), u64(126)),
                node_functions.throw("payload too long for 7 bit length"),
            ),
            node_functions.wrap(builder.use("__written"), "u8"),
        ),
    )
    # png_crc: the crate's crc32, checked when reading, computed when writing
    node_functions.function(
        "png_crc_check",
        CHECK,
        builder.if_only(
            builder.not_(builder.equal(inputs, crc32(node_functions, context))), node_functions.throw("crc mismatch")
        ),
    )
    node_functions.function("png_crc_compute", COMPUTE, crc32(node_functions, context))
    # labels: the array ends with the End label
    node_functions.function(
        "labels_is_end",
        DERIVE,
        builder.match_of(context, "__label", node_functions.false(), entry("End", node_functions.true())),
    )
    # trailer, sized_at: constant positions
    for name, value in [
        ("trailer_footer_distance", 5),
        ("trailer_section_distance", 3),
        ("sized_at_first_position", 0),
    ]:
        node_functions.function(name, DERIVE, u64(value))
    return node_functions


def suite(builder):
    """The suite, its cases made."""
    test_suite = Suite(builder, inarybay_formats.CASES, functions(builder).names.keys(), SETUP_FILE)
    inarybay_formats_test.scripts(test_suite.case)
    check_labels(test_suite, FORMATS)
    return test_suite


def module(builder, part):
    """`part`: "setup" or a case's label."""
    if part == "setup":
        return setup_module(builder, QUALIFIER, inarybay_formats.CASES, functions(builder))
    return suite(builder).finish_case(part)
