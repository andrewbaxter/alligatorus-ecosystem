"""inarybay-llvm-test.atz: the crate's basic test cases (inarybay_cases.py, as inarybay-dynamic-test.atz runs them)
on the llvm target, an llvm app exiting with the number of failed checks: each round trip's value written (its bytes
compared with the bytes the dynamic target writes), read back and written again (the same bytes); the writes the
crate expects to fail failing with a `range` error, the others writing their bytes; the reads it expects to fail
failing with their error's kind at their offset. The `const_int` case's `T1` has no fields (a zero-field struct:
themodel-llvm)."""

from ..llvm.app import AppTest
from ..core import values
from ..source_builder import entry
from . import inarybay_mirror, inarybay_cases, inarybay_llvm, themodel, themodel_llvm
from .inarybay_llvm_check import setup_module
from .inarybay_llvm_functions import LlvmFunctions
from .inarybay_mirror import Record, Variant, data_of

CASES = inarybay_cases.CASES

# (case, value, the bytes written: inarybay-dynamic-test.expected)
ROUND_TRIPS = [
    ("fixed_bytes", Record("T1", f=bytes([1, 12, 0, 3])), "010c0003"),
    ("int_singlebyte", Record("T1", f=29), "1d"),
    ("int_signed", Record("T1", f=-122), "86"),
    ("int_multibyte_le", Record("T1", f=-3), "fdffffff"),
    ("int_multibyte_be", Record("T1", f=-3), "fffffffd"),
    ("int_multibyte_npo2_le", Record("T1", f=-3), "fdffff"),
    ("int_multibyte_npo2_be", Record("T1", f=-3), "fffffd"),
    ("int_multibyte_npo2_unsigned", Record("T1", f=0x800001), "800001"),
    ("bitfield_single", Record("T1", f=5), "05"),
    ("bitfield_multiple", Record("T1", f=5, g=2), "15"),
    ("const_int", Record("T1"), "21000000"),
    ("align", Record("T1", f=1, g=1), "0100000001"),
    ("align_shift", Record("T1", f=1, g=1), "01000001"),
    ("bool_", Record("T1", f=True), "01"),
    ("float_", Record("T1", f=-32.132), "37894160e51040c0"),
    ("delimited_bytes", Record("T1", f=b"helo", g=b"1234567890"), "313233343536373839300a0a68656c6f"),
    ("dynamic_bytes", Record("T1", f=b"hello"), "0568656c6c6f"),
    ("dynamic_bytes_shared_len", Record("T1", len=5, f=b"hello"), "0568656c6c6f"),
    ("remaining_bytes", Record("T1", f=b"helo", g=b"1234567890"), "68656c6f31323334353637383930"),
    ("dynamic_array", Record("T1", thrusters=[Record("Thrusters", f=7)]), "0107"),
    ("enum", Record("T1", august=Variant("August", "December", Record("December", f=107))), "016b"),
    ("enum_default", Record("T1", august=Variant("August", "December", Record("December", what=3))), "03"),
    ("enum_external_deps", Record("T1", august=Variant("August", "December", Record("December", f=107))), "016b"),
    ("string", Record("T1", g="the last test"), "746865206c6173742074657374"),
    ("dynamic_bytes", Record("T1", f=b""), "00"),
]

# (case, value, the bytes written or None: a range error)
WRITES = [
    ("dynamic_bytes", Record("T1", f=bytes(300)), None),
    ("int_multibyte_npo2_le", Record("T1", f=1 << 23), None),
    ("int_multibyte_npo2_le", Record("T1", f=(1 << 23) - 1), "ffff7f"),
    ("int_multibyte_npo2_le", Record("T1", f=-(1 << 23)), "000080"),
    ("int_multibyte_npo2_le", Record("T1", f=-(1 << 23) - 1), None),
    ("bitfield_single", Record("T1", f=8), None),
    ("bitfield_single", Record("T1", f=7), "07"),
]

# (case, bytes, the error's kind, its offset)
READS = [("int_multibyte_le", [1, 2], "eof", 0), ("enum", [9, 0], "tag", 1)]

# Reads over a view into a larger buffer (the message's bytes between other bytes: the reader is given the
# `sub` slice of them, read in place): (case, the bytes before, the message's bytes (the round trip's), the bytes
# after). Each checks the position (where the message ends in the view), then overwrites the whole buffer and
# writes the value read: the same bytes (what the value holds was copied out; the buffer is free to change).
SLICE_READS = [
    ("delimited_bytes", [0xEE, 0x0A], "313233343536373839300a0a68656c6f", [0x0A, 0x0A, 0xFF]),
    ("string", [0x00], "746865206c6173742074657374", [0x41, 0x42]),
    ("dynamic_bytes", [0x05, 0x05], "0568656c6c6f", [0x01]),
]
# An error over a view: the offset is the view's (case, before, bytes, after, kind, offset).
SLICE_ERRORS = [("delimited_bytes", [0x0A, 0x0A], "3132", [0x0A, 0x0A], "unterminated", 0)]

PRIMITIVES = ["i1", "i8", "u8", "i16", "u16", "i32", "u32", "i64", "u64", "f32", "f64", "usize"]


class Values:
    """Llvm values of mirror types in the app's entry: statements made along the way (the owned vecs filled) go to
    `statements`."""

    def __init__(self, builder, lower_use, case, mirror):
        self.builder, self.lower_use, self.case, self.mirror = builder, lower_use, case, mirror
        self.statements = []
        self.count = 0

    def fresh(self):
        self.count += 1
        return f"__{self.case}_{self.count}"

    def vector(self, information, elements):
        builder, lower_use = self.builder, self.lower_use
        name = self.fresh()
        self.statements.append(builder.let(name, builder.call(lower_use(information + "_new"), builder.tuple())))
        for element in elements:
            self.statements.append(builder.call(builder.field(builder.use(name), "push"), element))
        return builder.use(name)

    def of(self, type_, value):
        builder, lower_use, mirror = self.builder, self.lower_use, self.mirror
        type_ = data_of(type_)
        if type_[0] == "named":
            name = type_[1]
            if name in mirror.records:
                fields = [
                    (field, self.of(field_type, value.fields[field])) for field, field_type in mirror.records[name]
                ]
                if not fields:
                    return builder.call(
                        builder.lower(builder.field(builder.use("values"), "zero")),
                        lower_use(f"{self.case}_type_{name}"),
                    )
                return builder.module_builder.as_(
                    builder.record(*[entry(field, field_value) for field, field_value in fields]),
                    lower_use(f"{self.case}_type_{name}"),
                )
            payload_type = dict(mirror.unions[name])[value.variant]
            payload = builder.tuple() if payload_type is None else self.of(payload_type, value.payload)
            return builder.call(
                builder.lower(builder.field(builder.use("themodel_llvm"), "make")),
                builder.tuple(
                    lower_use("graph_" + self.case), lower_use(f"{self.case}_variant_{name}_{value.variant}"), payload
                ),
            )
        if type_[0] == "int":
            return builder.module_builder.as_(
                builder.number(value), lower_use("type_" + ("i" if type_[1] else "u") + str(type_[2]))
            )
        if type_[0] == "bool":
            return builder.module_builder.as_(builder.boolean(value), lower_use("type_i1"))
        if type_[0] == "float":
            return builder.module_builder.as_(builder.number(value), lower_use("type_f" + str(type_[1])))
        if type_[0] in ("vec", "string"):
            data = value.encode() if isinstance(value, str) else value
            return self.vector(
                "bytes_" + self.case,
                [builder.module_builder.as_(builder.number(byte), lower_use("type_u8")) for byte in data],
            )
        if type_[0] == "list":
            return self.vector(list_information(self.case, type_[1]), [self.of(type_[1], element) for element in value])
        raise ValueError(type_)


def list_information(case, element_type):
    return f"{case}_list_{'_'.join(str(part) for part in data_of(element_type))}"


def list_types(mirror):
    """The element types of the lists in the mirror's records."""
    out = []

    def walk(type_):
        type_ = data_of(type_)
        if type_[0] == "list":
            if type_[1] not in out:
                out.append(type_[1])
            walk(type_[1])
        if type_[0] == "option":
            walk(type_[1])

    for fields in mirror.records.values():
        for _, field_type in fields:
            walk(field_type)
    return out


QUALIFIER = "inarybay_llvm_test"
SETUP_FILE = "inarybay-llvm-test-setup.atz"


def _cases():
    return (
        {name for name, _, _ in ROUND_TRIPS}
        | {name for name, _, _ in WRITES}
        | {name for name, *_ in READS + SLICE_READS + SLICE_ERRORS}
    )


def _mirrors(builder, cases):
    """The cases' mirrors, run (their statements made: `run` yields them)."""
    out = {}
    for name, build in CASES.items():
        if name in cases:
            mirror = inarybay_mirror.Mirror(builder, name, None)
            out[name] = (mirror, mirror.run(build))
    return out


def module(builder, part="test"):
    if part == "setup":
        return setup_module(
            builder,
            QUALIFIER,
            {name: case for name, case in CASES.items() if name in _cases()},
            LlvmFunctions(builder, QUALIFIER),
        )
    module_builder = builder.module_builder
    app = AppTest(builder)
    for primitive in PRIMITIVES:
        app.primitive(primitive)
    check = app.top_start()
    top = app.top
    lower_use = app.lower_use
    cases = _cases()
    top.append(builder.let("themodel", builder.import_local("themodel", themodel.FILE)))
    top.append(builder.let("themodel_llvm", builder.import_local("themodel_llvm", themodel_llvm.FILE)))
    top.append(builder.let("inarybay_llvm", builder.import_local("inarybay_llvm", inarybay_llvm.FILE)))
    top.append(builder.let("values", builder.import_local("values", values.FILE)))
    top.append(builder.let("test_setup", builder.import_local("test_setup", SETUP_FILE)))
    top.append(builder.let("setup", builder.call(builder.field(builder.use("test_setup"), "setup"), builder.tuple())))
    mirrors = {name: mirror for name, (mirror, _) in _mirrors(builder, cases).items()}
    setup = builder.use("setup")
    for name, mirror in mirrors.items():
        top.append(builder.let("graph_" + name, builder.field(setup, "graph_" + name)))
        top.append(builder.let("codec_" + name, builder.field(setup, "codec_" + name)))
        for type_name in [*mirror.records, *mirror.unions]:
            top.append(builder.let(f"{name}_handle_{type_name}", builder.field(setup, f"{name}_handle_{type_name}")))
            top.append(
                builder.let(
                    f"{name}_type_{type_name}",
                    builder.call_method(
                        builder.use("graph_" + name), "type", builder.use(f"{name}_handle_{type_name}")
                    ),
                )
            )
        for union, variants in mirror.unions.items():
            for variant_name, _ in variants:
                top.append(
                    builder.let(
                        f"{name}_variant_{union}_{variant_name}",
                        builder.field(setup, f"{name}_variant_{union}_{variant_name}"),
                    )
                )
        top.append(builder.let("bytes_" + name, builder.call_method_no_argument(builder.use("graph_" + name), "bytes")))
        for element_type in list_types(mirror):
            information = list_information(name, element_type)
            top.append(
                builder.let(
                    information,
                    builder.call_method(builder.use("graph_" + name), "list", mirror.ref(("list", element_type))),
                )
            )
            top.append(
                builder.let(information + "_new", builder.call_method_no_argument(builder.use(information), "new"))
            )
        top.append(
            builder.let(f"bytes_{name}_new", builder.call_method_no_argument(builder.use("bytes_" + name), "new"))
        )

    def inarybay_llvm_field(name):
        return builder.lower(builder.field(builder.use("inarybay_llvm"), name))

    def same(binding, hex_):
        """Whether the byte vector `binding` holds the bytes of `hex_`."""
        data = bytes.fromhex(hex_)
        condition = builder.equal(builder.field(builder.use(binding), "len"), builder.number(len(data)))
        for i, byte in enumerate(data):
            condition = builder.if_else(
                condition,
                builder.equal(
                    builder.call(builder.field(builder.use(binding), "at"), builder.number(i)), builder.number(byte)
                ),
                module_builder.as_(builder.boolean(False), lower_use("type_i1")),
            )
        return condition

    def write(case, value):
        return builder.call(
            inarybay_llvm_field("write"), builder.tuple(lower_use("codec_" + case), builder.string(""), value)
        )

    def read(case, byte_vector):
        """The byte vector `byte_vector` read through its slice."""
        return builder.call(
            inarybay_llvm_field("read"),
            builder.tuple(
                lower_use("codec_" + case),
                builder.string(""),
                builder.call(builder.field(byte_vector, "slice"), builder.tuple()),
            ),
        )

    def caught(body_, on_error):
        return module_builder.try_catch_finally(body_, ("__error", lower_use("error_type"), on_error), None)

    top.append(builder.let("error_type", builder.field(builder.use("inarybay_llvm"), "error", "type")))
    checks = []
    for i, (case, value, hex_) in enumerate(ROUND_TRIPS):
        llvm_values = Values(builder, lower_use, case, mirrors[case])
        value_code = llvm_values.of(inarybay_mirror.root_type(mirrors[case]), value)
        first_bytes, read_result, second_bytes = f"__bytes_1_{i}", f"__read_{i}", f"__bytes_2_{i}"
        checks.append(
            caught(
                builder.sequence(
                    *llvm_values.statements,
                    builder.let(f"__value_{i}", value_code),
                    builder.let(first_bytes, write(case, builder.use(f"__value_{i}"))),
                    check(same(first_bytes, hex_)),
                    builder.let(read_result, read(case, builder.use(first_bytes))),
                    check(
                        builder.equal(
                            builder.field(builder.use(read_result), "position"),
                            builder.number(len(bytes.fromhex(hex_))),
                        )
                    ),
                    builder.let(f"__value_2_{i}", builder.field(builder.use(read_result), "value")),
                    builder.let(second_bytes, write(case, builder.use(f"__value_2_{i}"))),
                    check(same(second_bytes, hex_)),
                ),
                builder.sequence(
                    check(module_builder.as_(builder.boolean(False), lower_use("type_i1"))),
                    check(module_builder.as_(builder.boolean(False), lower_use("type_i1"))),
                    check(module_builder.as_(builder.boolean(False), lower_use("type_i1"))),
                ),
            )
        )
    for i, (case, value, hex_) in enumerate(WRITES):
        llvm_values = Values(builder, lower_use, f"{case}", mirrors[case])
        llvm_values.count = 1000 + 10 * i
        value_code = llvm_values.of(inarybay_mirror.root_type(mirrors[case]), value)
        written_value, written_bytes = f"__written_value_{i}", f"__written_bytes_{i}"
        if hex_ is None:
            ok_check = check(module_builder.as_(builder.boolean(False), lower_use("type_i1")))
            error_check = check(
                builder.match_of(
                    builder.field(builder.use("__error"), "kind"),
                    "__error_kind",
                    module_builder.as_(builder.boolean(False), lower_use("type_i1")),
                    entry("range", module_builder.as_(builder.boolean(True), lower_use("type_i1"))),
                )
            )
        else:
            ok_check = check(same(written_bytes, hex_))
            error_check = check(module_builder.as_(builder.boolean(False), lower_use("type_i1")))
        checks.append(
            caught(
                builder.sequence(
                    *llvm_values.statements,
                    builder.let(written_value, value_code),
                    builder.let(written_bytes, write(case, builder.use(written_value))),
                    ok_check,
                ),
                builder.sequence(error_check),
            )
        )
    for i, (case, data, kind, offset) in enumerate(READS):
        read_bytes, read_value = f"__read_bytes_{i}", f"__read_value_{i}"
        checks.append(
            caught(
                builder.sequence(
                    builder.let(read_bytes, builder.call(lower_use(f"bytes_{case}_new"), builder.tuple())),
                    *[
                        builder.call(
                            builder.field(builder.use(read_bytes), "push"),
                            module_builder.as_(builder.number(byte), lower_use("type_u8")),
                        )
                        for byte in data
                    ],
                    builder.let(read_value, read(case, builder.use(read_bytes))),
                    check(module_builder.as_(builder.boolean(False), lower_use("type_i1"))),
                ),
                builder.sequence(
                    check(
                        builder.if_else(
                            builder.match_of(
                                builder.field(builder.use("__error"), "offset"),
                                "__error_offset",
                                None,
                                entry("some", builder.equal(builder.use("__error_offset"), builder.number(offset))),
                                entry("none", module_builder.as_(builder.boolean(False), lower_use("type_i1"))),
                            ),
                            builder.match_of(
                                builder.field(builder.use("__error"), "kind"),
                                "__error_kind",
                                module_builder.as_(builder.boolean(False), lower_use("type_i1")),
                                entry(kind, module_builder.as_(builder.boolean(True), lower_use("type_i1"))),
                            ),
                            module_builder.as_(builder.boolean(False), lower_use("type_i1")),
                        )
                    )
                ),
            )
        )

    def buffer(name, case, data):
        """Statements binding `name` to a new byte vector of `data`."""
        return [
            builder.let(name, builder.call(lower_use(f"bytes_{case}_new"), builder.tuple())),
            *[
                builder.call(
                    builder.field(builder.use(name), "push"),
                    module_builder.as_(builder.number(byte), lower_use("type_u8")),
                )
                for byte in data
            ],
        ]

    def view(name, before, length):
        """The `length` bytes of the byte vector `name` after the first `before`: a sub-slice."""
        return builder.call(
            builder.field(builder.call(builder.field(builder.use(name), "slice"), builder.tuple()), "sub"),
            builder.tuple(
                module_builder.as_(builder.number(before), lower_use("type_usize")),
                module_builder.as_(builder.number(before + length), lower_use("type_usize")),
            ),
        )

    def read_view(case, name, before, length):
        return builder.call(
            inarybay_llvm_field("read"),
            builder.tuple(lower_use("codec_" + case), builder.string(""), view(name, before, length)),
        )

    for i, (case, before, hex_, after) in enumerate(SLICE_READS):
        message = bytes.fromhex(hex_)
        data = before + list(message) + after
        slice_buffer, slice_result, slice_value, slice_written = (
            f"__slice_buffer_{i}",
            f"__slice_result_{i}",
            f"__slice_value_{i}",
            f"__slice_written_{i}",
        )
        checks.append(
            caught(
                builder.sequence(
                    *buffer(slice_buffer, case, data),
                    builder.let(slice_result, read_view(case, slice_buffer, len(before), len(message))),
                    check(
                        builder.equal(
                            builder.field(builder.use(slice_result), "position"), builder.number(len(message))
                        )
                    ),
                    builder.let(slice_value, builder.field(builder.use(slice_result), "value")),
                    # the buffer overwritten: nothing the value holds is a view of it
                    builder.call(builder.field(builder.use(slice_buffer), "clear"), builder.tuple()),
                    *[
                        builder.call(
                            builder.field(builder.use(slice_buffer), "push"),
                            module_builder.as_(builder.number(0xA5), lower_use("type_u8")),
                        )
                        for _ in data
                    ],
                    builder.let(slice_written, write(case, builder.use(slice_value))),
                    check(same(slice_written, hex_)),
                ),
                builder.sequence(
                    check(module_builder.as_(builder.boolean(False), lower_use("type_i1"))),
                    check(module_builder.as_(builder.boolean(False), lower_use("type_i1"))),
                ),
            )
        )
    for i, (case, before, hex_, after, kind, offset) in enumerate(SLICE_ERRORS):
        message = bytes.fromhex(hex_)
        error_buffer, error_result = f"__error_buffer_{i}", f"__error_result_{i}"
        checks.append(
            caught(
                builder.sequence(
                    *buffer(error_buffer, case, before + list(message) + after),
                    builder.let(error_result, read_view(case, error_buffer, len(before), len(message))),
                    check(module_builder.as_(builder.boolean(False), lower_use("type_i1"))),
                ),
                builder.sequence(
                    check(
                        builder.if_else(
                            builder.match_of(
                                builder.field(builder.use("__error"), "offset"),
                                "__error_offset",
                                None,
                                entry("some", builder.equal(builder.use("__error_offset"), builder.number(offset))),
                                entry("none", module_builder.as_(builder.boolean(False), lower_use("type_i1"))),
                            ),
                            builder.match_of(
                                builder.field(builder.use("__error"), "kind"),
                                "__error_kind",
                                module_builder.as_(builder.boolean(False), lower_use("type_i1")),
                                entry(kind, module_builder.as_(builder.boolean(True), lower_use("type_i1"))),
                            ),
                            module_builder.as_(builder.boolean(False), lower_use("type_i1")),
                        )
                    )
                ),
            )
        )
    return app.finish([builder.sequence(*checks)])


CHECK_COUNT = 3 * len(ROUND_TRIPS) + len(WRITES) + len(READS) + 2 * len(SLICE_READS) + len(SLICE_ERRORS)
