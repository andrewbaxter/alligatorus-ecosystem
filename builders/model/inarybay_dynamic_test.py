"""inarybay_dynamic_test.atz: the crate's basic test cases (crate_tests/src/lib.rs over inarybay_cases.py)
round-tripped on the dynamic target: each case's value written (its bytes logged as hex; the crate's expected bytes,
where it states them, are in the expected log), read back and written again; and the crate's error cases (an
overflowing length or int, a read ending early, an unknown tag) logged with the failing node and offset.
tests/model/inarybay_dynamic_test.att compares the log."""

from ..source_builder import entry
from ..target_builder import argument, body, return_method
from . import gen, inarybay_mirror, inarybay, inarybay_cases, inarybay_dynamic, themodel, themodel_dynamic
from .inarybay_mirror import Record, Variant

# (case, value, the bytes the crate states) per round trip
ROUND_TRIPS = [
    ("fixed_bytes", Record("T1", f=bytes([1, 12, 0, 3])), None),
    ("int_singlebyte", Record("T1", f=29), None),
    ("int_signed", Record("T1", f=-122), None),
    ("int_multibyte_le", Record("T1", f=-3), None),
    ("int_multibyte_be", Record("T1", f=-3), None),
    ("int_multibyte_npo2_le", Record("T1", f=-3), None),
    ("int_multibyte_npo2_be", Record("T1", f=-3), None),
    ("int_multibyte_npo2_unsigned", Record("T1", f=0x800001), [0x80, 0, 1]),
    ("bitfield_single", Record("T1", f=5), None),
    ("bitfield_multiple", Record("T1", f=5, g=2), None),
    ("const_int", Record("T1"), None),
    ("align", Record("T1", f=1, g=1), [1, 0, 0, 0, 1]),
    ("align_shift", Record("T1", f=1, g=1), [1, 0, 0, 1]),
    ("bool_", Record("T1", f=True), None),
    ("float_", Record("T1", f=-32.132), None),
    ("delimited_bytes", Record("T1", f=b"helo", g=b"1234567890"), None),
    ("dynamic_bytes", Record("T1", f=b"hello"), None),
    ("dynamic_bytes_shared_len", Record("T1", len=5, f=b"hello"), [5, *b"hello"]),
    ("remaining_bytes", Record("T1", f=b"helo", g=b"1234567890"), None),
    ("dynamic_array", Record("T1", thrusters=[Record("Thrusters", f=7)]), None),
    ("enum", Record("T1", august=Variant("August", "December", Record("December", f=107))), None),
    ("enum_default", Record("T1", august=Variant("August", "December", Record("December", what=3))), None),
    ("enum_external_deps", Record("T1", august=Variant("August", "December", Record("December", f=107))), None),
    ("string", Record("T1", g="the last test"), None),
    ("dynamic_bytes", Record("T1", f=b""), [0]),
]

# (label, case, value) writes the crate expects to fail (`is_err`) or succeed
WRITES = [
    ("length_overflow", "dynamic_bytes", Record("T1", f=bytes(300))),
    ("npo2_max_plus_one", "int_multibyte_npo2_le", Record("T1", f=1 << 23)),
    ("npo2_max", "int_multibyte_npo2_le", Record("T1", f=(1 << 23) - 1)),
    ("npo2_min", "int_multibyte_npo2_le", Record("T1", f=-(1 << 23))),
    ("npo2_min_minus_one", "int_multibyte_npo2_le", Record("T1", f=-(1 << 23) - 1)),
    ("bitfield_8", "bitfield_single", Record("T1", f=8)),
    ("bitfield_7", "bitfield_single", Record("T1", f=7)),
]

# (label, case, bytes) reads the crate expects to fail
READS = [("short", "int_multibyte_le", [1, 2]), ("unknown_tag", "enum", [9, 0])]


def setup(builder, cases, functions=None):
    """The staged setup statements: the test's target functions (`functions`, an `inarybay_functions.Functions`: their
    own definition set), each case's model and schema, graph and codec; the record of what the tests use
    (`codec_<case>`, `graph_<case>`, the types and variant handles) is returned. Yields (statements, mirrors)."""
    block = [
        builder.let("themodel", builder.import_local("themodel", themodel.FILE)),
        builder.let("themodel_dynamic", builder.import_local("themodel_dynamic", themodel_dynamic.FILE)),
        builder.let("inarybay", builder.import_local("inarybay", inarybay.FILE)),
        builder.let("inarybay_dynamic", builder.import_local("inarybay_dynamic", inarybay_dynamic.FILE)),
    ]
    block += [
        builder.let("definer", builder.define()),
        builder.option_type_let(),
        *([] if functions is None else functions.statements),
        *report_functions(builder),
        builder.finish(builder.use("definer")),
    ]
    mirrors = {}
    exports = report_exports(builder)
    for name, build in cases.items():
        mirror = inarybay_mirror.Mirror(builder, name, None if functions is None else functions.names)
        block += mirror.run(build)
        block.append(
            builder.let(
                "graph_" + name,
                builder.call(builder.field(builder.use("themodel_dynamic"), "build"), builder.use(name + "_model")),
            )
        )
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
        mirrors[name] = mirror
    block.append(builder.return_(builder.record(*exports)))
    return block, mirrors


def report_functions(builder):
    """The setup's statements defining its report functions (host functions of its definition set `definer`, the
    setup exports them): `hex{bytes}`, the hex digits of a byte list; `error_text{error}`, an error's kind, node and
    offset (`-` for a write error)."""
    top = []
    gen.host_function(
        builder,
        top,
        "hex",
        [("bytes", builder.list_type(builder.module_builder.builtin("types", "ubyte")))],
        builder.module_builder.types_string(),
        body(
            builder,
            builder.let(
                "__digits",
                builder.list_new(
                    builder.module_builder.types_string(), *[builder.string(digit) for digit in "0123456789abcdef"]
                ),
            ),
            builder.let("__parts", builder.list_new(builder.module_builder.types_string())),
            builder.foreach(
                argument(builder, "bytes"),
                "__byte",
                builder.sequence(
                    builder.let(
                        "__number",
                        builder.module_builder.as_(builder.use("__byte"), builder.module_builder.types_int()),
                    ),
                    *[
                        builder.push(
                            builder.use("__parts"),
                            builder.call_method(
                                builder.use("__digits"),
                                "get",
                                operator(builder.use("__number"), builder.int_of(16)),
                            ),
                        )
                        for operator in [builder.module_builder.operator_div, builder.module_builder.operator_mod]
                    ],
                ),
            ),
            return_method(builder, builder.join(builder.use("__parts"), "")),
        ),
    )
    error_ = argument(builder, "error")
    gen.host_function(
        builder,
        top,
        "error_text",
        [("error", builder.field(builder.use("inarybay_dynamic"), "error", "type"))],
        builder.module_builder.types_string(),
        body(
            builder,
            return_method(
                builder,
                builder.concatenate(
                    builder.call(
                        builder.lower(builder.field(builder.use("inarybay_dynamic"), "error", "kind_name")),
                        builder.field(error_, "kind"),
                    ),
                    builder.string(" at "),
                    builder.field(error_, "node"),
                    builder.string(" "),
                    builder.match_of(
                        builder.field(error_, "offset"),
                        "__error_offset",
                        None,
                        entry("some", builder.to_string(builder.use("__error_offset"))),
                        entry("none", builder.string_constant("-")),
                    ),
                ),
            ),
        ),
    )
    return top


def report_exports(builder):
    """The setup record's entries of the report functions (`report_functions`)."""
    return [entry(name, builder.use(name)) for name in ["hex", "error_text"]]


def hex_(builder, bytes_expr):
    """The hex digits of the byte list `bytes_expr` (`report_functions`'s `hex`)."""
    return builder.call(builder.field(builder.use("setup"), "hex"), builder.record(entry("bytes", bytes_expr)))


def error_text(builder, error):
    """The error's kind, node and offset (`report_functions`'s `error_text`)."""
    return builder.call(builder.field(builder.use("setup"), "error_text"), builder.record(entry("error", error)))


def round_trip(builder, setup_record, label, case, value, prefix=""):
    """Writes `value`, reads it back, writes again; logs the hex of both writes (or the error)."""
    codec = builder.field(setup_record, "codec_" + case)

    def write(written):
        return builder.call(
            builder.field(builder.use("inarybay_dynamic"), "write"),
            builder.tuple(codec, builder.string(prefix), written),
        )

    def read(data):
        return builder.call(
            builder.field(builder.use("inarybay_dynamic"), "read"), builder.tuple(codec, builder.string(prefix), data)
        )

    return builder.module_builder.try_catch_finally(
        builder.sequence(
            builder.let("__bytes_1", write(value)),
            builder.let("__bytes_2", write(read(builder.use("__bytes_1")))),
            builder.call(
                builder.module_builder.log(),
                builder.concatenate(
                    builder.string(label + ": "),
                    hex_(builder, builder.use("__bytes_1")),
                    builder.string(" "),
                    hex_(builder, builder.use("__bytes_2")),
                ),
            ),
        ),
        (
            "__error",
            builder.field(builder.use("inarybay_dynamic"), "error", "type"),
            builder.call(
                builder.module_builder.log(),
                builder.concatenate(builder.string(label + ": error "), error_text(builder, builder.use("__error"))),
            ),
        ),
        None,
    )


def write_only(builder, setup_record, label, case, value, prefix=""):
    codec = builder.field(setup_record, "codec_" + case)
    return builder.module_builder.try_catch_finally(
        builder.sequence(
            builder.let(
                "__bytes_1",
                builder.call(
                    builder.field(builder.use("inarybay_dynamic"), "write"),
                    builder.tuple(codec, builder.string(prefix), value),
                ),
            ),
            builder.call(
                builder.module_builder.log(),
                builder.concatenate(builder.string(label + ": ok "), hex_(builder, builder.use("__bytes_1"))),
            ),
        ),
        (
            "__error",
            builder.field(builder.use("inarybay_dynamic"), "error", "type"),
            builder.call(
                builder.module_builder.log(),
                builder.concatenate(builder.string(label + ": error "), error_text(builder, builder.use("__error"))),
            ),
        ),
        None,
    )


def read_only(builder, setup_record, label, case, bytes_, prefix=""):
    codec = builder.field(setup_record, "codec_" + case)
    ubyte = builder.module_builder.builtin("types", "ubyte")
    data = builder.list_new(ubyte, *[builder.module_builder.as_(builder.number(byte), ubyte) for byte in bytes_])
    return builder.module_builder.try_catch_finally(
        builder.sequence(
            builder.let(
                "__value",
                builder.call(
                    builder.field(builder.use("inarybay_dynamic"), "read"),
                    builder.tuple(codec, builder.string(prefix), data),
                ),
            ),
            builder.call(builder.module_builder.log(), builder.string(label + ": read")),
        ),
        (
            "__error",
            builder.field(builder.use("inarybay_dynamic"), "error", "type"),
            builder.sequence(
                builder.call(
                    builder.module_builder.log(),
                    builder.concatenate(
                        builder.string(label + ": error "), error_text(builder, builder.use("__error"))
                    ),
                ),
                builder.call(
                    builder.module_builder.log(),
                    builder.concatenate(
                        builder.string(label + ": "),
                        builder.call(
                            builder.field(builder.use("inarybay_dynamic"), "error", "text"), builder.use("__error")
                        ),
                    ),
                ),
            ),
        ),
        None,
    )


def module(builder):
    block, mirrors = setup(builder, inarybay_cases.CASES)
    top = [
        builder.let("themodel_dynamic", builder.import_local("themodel_dynamic", themodel_dynamic.FILE)),
        builder.let("inarybay_dynamic", builder.import_local("inarybay_dynamic", inarybay_dynamic.FILE)),
        builder.let("setup", builder.lower(builder.sequence(*block))),
    ]
    setup_record = builder.use("setup")
    for case, value, _ in ROUND_TRIPS:
        mirror = mirrors[case]
        top.append(
            round_trip(
                builder,
                setup_record,
                case,
                case,
                inarybay_mirror.value(mirror, setup_record, inarybay_mirror.root_type(mirror), value),
            )
        )
    for label, case, value in WRITES:
        mirror = mirrors[case]
        top.append(
            write_only(
                builder,
                setup_record,
                label,
                case,
                inarybay_mirror.value(mirror, setup_record, inarybay_mirror.root_type(mirror), value),
            )
        )
    for label, case, bytes_ in READS:
        top.append(read_only(builder, setup_record, label, case, bytes_))
    return top
