"""inarybay-dynamic-test.atz: the crate's basic test cases (crate_tests/src/lib.rs over inarybay_cases.py)
round-tripped on the dynamic target: each case's value written (its bytes logged as hex; the crate's expected bytes,
where it states them, are in the expected log), read back and written again; and the crate's error cases (an
overflowing length or int, a read ending early, an unknown tag) logged with the failing node and offset.
tests/model/inarybay-dynamic-test.att compares the log."""

from ..eco_mb import entry
from . import iby_mirror, inarybay, inarybay_cases, inarybay_dynamic, themodel, themodel_dynamic
from .iby_mirror import Record, Variant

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
    """The staged setup statements: the test's target functions (`fns`, an `inarybay_formats_test.Fns`: their own
    definition set), each case's model and schema, graph and codec; the record of what the tests use (`c_<case>`,
    `g_<case>`, the types and variant handles) is returned. Yields (statements, mirrors)."""
    block = [
        builder.let("tm", builder.import_local("tm", themodel.FILE)),
        builder.let("tmd", builder.import_local("tmd", themodel_dynamic.FILE)),
        builder.let("ib", builder.import_local("ib", inarybay.FILE)),
        builder.let("ibd", builder.import_local("ibd", inarybay_dynamic.FILE)),
    ]
    if functions is not None:
        block += [
            builder.let("d", builder.define()),
            builder.option_type_let(),
            *functions.statements,
            builder.finish(builder.use("d")),
        ]
    mirrors = {}
    exports = []
    for name, build in cases.items():
        mirror = iby_mirror.Mirror(builder, name, None if functions is None else functions.names)
        block += mirror.run(build)
        block.append(
            builder.let("g_" + name, builder.call(builder.field(builder.use("tmd"), "build"), builder.use(name + "_m")))
        )
        block.append(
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
        ] + iby_mirror.exports(mirror)
        mirrors[name] = mirror
    block.append(builder.return_(builder.record(*exports)))
    return block, mirrors


def hex_function(builder, top):
    """Binds `hex`, the hex digits of a byte list, as a host lambda over a digit table."""
    top.append(
        builder.let(
            "digits",
            builder.list_new(
                builder.module_builder.types_string(), *[builder.string(digit) for digit in "0123456789abcdef"]
            ),
        )
    )


def hex_(builder, bytes_expr):
    return builder.module_builder.labeled(
        "__hx",
        builder.sequence(
            builder.let("__parts", builder.list_new(builder.module_builder.types_string())),
            builder.foreach(
                bytes_expr,
                "__b",
                builder.sequence(
                    builder.let(
                        "__n", builder.module_builder.as_(builder.use("__b"), builder.module_builder.types_int())
                    ),
                    builder.push(
                        builder.use("__parts"),
                        builder.call_method(
                            builder.use("digits"),
                            "get",
                            builder.module_builder.operator_div(builder.use("__n"), builder.int_of(16)),
                        ),
                    ),
                    builder.push(
                        builder.use("__parts"),
                        builder.call_method(
                            builder.use("digits"),
                            "get",
                            builder.module_builder.operator_mod(builder.use("__n"), builder.int_of(16)),
                        ),
                    ),
                ),
            ),
            builder.module_builder.return_to("__hx", builder.join(builder.use("__parts"), "")),
        ),
    )


def error_text(builder, error):
    """The error's kind, node and offset (`-` for a write error)."""
    return builder.concatenate(
        builder.call(builder.field(builder.use("ibd"), "error", "kind_name"), builder.field(error, "kind")),
        builder.string(" at "),
        builder.field(error, "node"),
        builder.string(" "),
        builder.match_of(
            builder.field(error, "offset"),
            "__eo",
            None,
            entry("some", builder.to_string(builder.use("__eo"))),
            entry("none", builder.string_constant("-")),
        ),
    )


def round_trip(builder, setup_record, label, case, value, prefix=""):
    """Writes `value`, reads it back, writes again; logs the hex of both writes (or the error)."""
    codec = builder.field(setup_record, "c_" + case)

    def write(written):
        return builder.call(
            builder.field(builder.use("ibd"), "write"), builder.tuple(codec, builder.string(prefix), written)
        )

    def read(data):
        return builder.call(
            builder.field(builder.use("ibd"), "read"), builder.tuple(codec, builder.string(prefix), data)
        )

    return builder.module_builder.try_catch_finally(
        builder.sequence(
            builder.let("__b1", write(value)),
            builder.let("__b2", write(read(builder.use("__b1")))),
            builder.call(
                builder.module_builder.log(),
                builder.concatenate(
                    builder.string(label + ": "),
                    hex_(builder, builder.use("__b1")),
                    builder.string(" "),
                    hex_(builder, builder.use("__b2")),
                ),
            ),
        ),
        (
            "__err",
            builder.field(builder.use("ibd"), "error", "type"),
            builder.call(
                builder.module_builder.log(),
                builder.concatenate(builder.string(label + ": error "), error_text(builder, builder.use("__err"))),
            ),
        ),
        None,
    )


def write_only(builder, setup_record, label, case, value, prefix=""):
    codec = builder.field(setup_record, "c_" + case)
    return builder.module_builder.try_catch_finally(
        builder.sequence(
            builder.let(
                "__b1",
                builder.call(
                    builder.field(builder.use("ibd"), "write"), builder.tuple(codec, builder.string(prefix), value)
                ),
            ),
            builder.call(
                builder.module_builder.log(),
                builder.concatenate(builder.string(label + ": ok "), hex_(builder, builder.use("__b1"))),
            ),
        ),
        (
            "__err",
            builder.field(builder.use("ibd"), "error", "type"),
            builder.call(
                builder.module_builder.log(),
                builder.concatenate(builder.string(label + ": error "), error_text(builder, builder.use("__err"))),
            ),
        ),
        None,
    )


def read_only(builder, setup_record, label, case, bytes_, prefix=""):
    codec = builder.field(setup_record, "c_" + case)
    ubyte = builder.module_builder.builtin("types", "ubyte")
    data = builder.list_new(ubyte, *[builder.module_builder.as_(builder.number(byte), ubyte) for byte in bytes_])
    return builder.module_builder.try_catch_finally(
        builder.sequence(
            builder.let(
                "__v",
                builder.call(
                    builder.field(builder.use("ibd"), "read"), builder.tuple(codec, builder.string(prefix), data)
                ),
            ),
            builder.call(builder.module_builder.log(), builder.string(label + ": read")),
        ),
        (
            "__err",
            builder.field(builder.use("ibd"), "error", "type"),
            builder.sequence(
                builder.call(
                    builder.module_builder.log(),
                    builder.concatenate(builder.string(label + ": error "), error_text(builder, builder.use("__err"))),
                ),
                builder.call(
                    builder.module_builder.log(),
                    builder.concatenate(
                        builder.string(label + ": "),
                        builder.call(builder.field(builder.use("ibd"), "error", "text"), builder.use("__err")),
                    ),
                ),
            ),
        ),
        None,
    )


def module(builder):
    block, mirrors = setup(builder, inarybay_cases.CASES)
    top = [
        builder.let("tmd", builder.import_local("tmd", themodel_dynamic.FILE)),
        builder.let("ibd", builder.import_local("ibd", inarybay_dynamic.FILE)),
        builder.let("k", builder.lower(builder.sequence(*block))),
    ]
    hex_function(builder, top)
    setup_record = builder.use("k")
    for case, value, _ in ROUND_TRIPS:
        mirror = mirrors[case]
        top.append(
            round_trip(
                builder,
                setup_record,
                case,
                case,
                iby_mirror.value(mirror, setup_record, iby_mirror.root_type(mirror), value),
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
                iby_mirror.value(mirror, setup_record, iby_mirror.root_type(mirror), value),
            )
        )
    for label, case, bytes_ in READS:
        top.append(read_only(builder, setup_record, label, case, bytes_))
    return top
