"""The inarybay crate's basic test schemas (crate_tests_build/src/lib.rs), written over the mirror API
(inarybay_mirror.py) as the crate writes them; `CASES` maps each case to its schema builder."""

BIG = "big"
LITTLE = "little"


def _one_field(value):
    """A case whose root object `T1` has the one field `f`, the port `value(m, scope, serial)` makes."""

    def build(mirror):
        scope = mirror.scope("root")
        serial = scope.serial()
        object_node = scope.object("obj", "T1")
        scope.rust_root(object_node.output())
        mirror.connect(value(mirror, scope, serial), object_node.field("f"))

    return build


def _int_of(mirror, scope, serial, byte_count, endian, signed):
    field_f = scope.int("f_val", endian, signed)
    mirror.connect(serial.fixed_range("range0", byte_count).port(), field_f.input())
    return field_f.output()


fixed_bytes = _one_field(lambda mirror, scope, serial: serial.fixed_range("range0", 4).port())


def _int_case(byte_count, endian, signed):
    return _one_field(lambda mirror, scope, serial: _int_of(mirror, scope, serial, byte_count, endian, signed))


def bitfield_single(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    bitfield = serial.fixed_range("range0", 1)
    object_node = scope.object("obj", "T1")
    scope.rust_root(object_node.output())
    field_f = scope.int("f_val", LITTLE, False)
    mirror.connect(bitfield.sub(0, 3), field_f.input())
    mirror.connect(field_f.output(), object_node.field("f"))


def bitfield_multiple(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    bitfield = serial.fixed_range("range0", 1)
    object_node = scope.object("obj", "T1")
    scope.rust_root(object_node.output())
    field_f = scope.int("f_val", LITTLE, False)
    mirror.connect(bitfield.sub(0, 3), field_f.input())
    mirror.connect(field_f.output(), object_node.field("f"))
    field_g = scope.int("g_val", LITTLE, False)
    mirror.connect(bitfield.sub(0, 5), field_g.input())
    mirror.connect(field_g.output(), object_node.field("g"))


def const_int(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    magic = scope.int("range0_int", LITTLE, True)
    mirror.connect(serial.fixed_range("range0", 4).port(), magic.input())
    scope.const_("range0_magic", magic.output(), 33)
    object_node = scope.object("obj", "T1")
    scope.rust_root(object_node.output())


bool_ = _one_field(
    lambda mirror, scope, serial: scope.bool("f_val_bool", _int_of(mirror, scope, serial, 1, LITTLE, False)).output()
)
float_ = _one_field(
    lambda mirror, scope, serial: scope.float("f_val", serial.fixed_range("range0", 8).port(), LITTLE).output()
)


def _align_case(shift):
    def build(mirror):
        scope = mirror.scope("root")
        serial = scope.serial()
        object_node = scope.object("obj", "T1")
        scope.rust_root(object_node.output())
        field_f = scope.int("f_val", LITTLE, False)
        mirror.connect(serial.fixed_range("range0", 1).port(), field_f.input())
        mirror.connect(field_f.output(), object_node.field("f"))
        serial.align("align", shift, 4)
        field_g = scope.int("g_val", LITTLE, False)
        mirror.connect(serial.fixed_range("range1", 1).port(), field_g.input())
        mirror.connect(field_g.output(), object_node.field("g"))

    return build


def delimited_bytes(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    object_node = scope.object("obj", "T1")
    scope.rust_root(object_node.output())
    mirror.connect(serial.delimited_bytes("g_val", b"\n\n").output(), object_node.field("g"))
    mirror.connect(serial.fixed_range("range0", 4).port(), object_node.field("f"))


def _dynamic_bytes(shared_length):
    """Bytes counted by a one-byte length; `shared_length`: the length is a field of the object too."""

    def build(mirror):
        scope = mirror.scope("root")
        serial = scope.serial()
        length = scope.int("f_len", LITTLE, False)
        mirror.connect(serial.fixed_range("range0", 1).port(), length.input())
        object_node = scope.object("obj", "T1")
        scope.rust_root(object_node.output())
        field_f = serial.dynamic_bytes("f_val")
        mirror.connect(length.output(), field_f.len())
        if shared_length:
            mirror.connect(length.output(), object_node.field("len"))
        mirror.connect(field_f.output(), object_node.field("f"))

    return build


def remaining_bytes(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    object_node = scope.object("obj", "T1")
    scope.rust_root(object_node.output())
    mirror.connect(serial.fixed_range("range0", 4).port(), object_node.field("f"))
    mirror.connect(serial.remaining_bytes("g_val").output(), object_node.field("g"))


def dynamic_array(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    object_node = scope.object("obj", "T1")
    scope.rust_root(object_node.output())
    length = scope.int("thrusters_len", LITTLE, False)
    mirror.connect(serial.fixed_range("range0", 1).port(), length.input())
    array, arr_scope = serial.dynamic_array("thrusters_val")
    mirror.connect(length.output(), array.len())
    arr_serial = arr_scope.serial()
    arr_obj = arr_scope.object("thrusters_obj", "Thrusters")
    arr_scope.rust_root(arr_obj.output())
    field_f = arr_scope.int("f_val", LITTLE, True)
    mirror.connect(arr_serial.fixed_range("range1", 1).port(), field_f.input())
    mirror.connect(field_f.output(), arr_obj.field("f"))
    mirror.connect(array.output(), object_node.field("thrusters"))


def _enum_case(kind):
    def build(mirror):
        scope = mirror.scope("root")
        serial = scope.serial()
        tag = scope.int("august_tag", LITTLE, False)
        mirror.connect(serial.fixed_range("range0", 1).port(), tag.input())
        external = serial.fixed_range("shared0", 1) if kind == "external" else None
        enum_ = serial.enum_("august_val", "August")
        mirror.connect(tag.output(), enum_.tag())
        november = enum_.variant("var_nov", "November", 0)
        object_node = november.object("nov_obj", "November")
        field_f = november.int("f_val1" if kind == "external" else "f_val", LITTLE, True)
        mirror.connect(
            external.port() if kind == "external" else november.serial().fixed_range("range1", 1).port(),
            field_f.input(),
        )
        mirror.connect(field_f.output(), object_node.field("f"))
        november.rust_root(object_node.output())
        if kind == "default":
            december, default_tag = enum_.default("var_dec", "December")
            object_node = december.object("dec_obj", "December")
            mirror.connect(default_tag.output(), object_node.field("what"))
            december.rust_root(object_node.output())
        else:
            december = enum_.variant("var_dec", "December", 1)
            object_node = december.object("dec_obj", "December")
            field_f = december.int("f_val2" if kind == "external" else "f_val", LITTLE, True)
            mirror.connect(
                external.port() if kind == "external" else december.serial().fixed_range("range1", 1).port(),
                field_f.input(),
            )
            mirror.connect(field_f.output(), object_node.field("f"))
            december.rust_root(object_node.output())
        object_node = scope.object("obj", "T1")
        scope.rust_root(object_node.output())
        mirror.connect(enum_.output(), object_node.field("august"))

    return build


def string(mirror):
    scope = mirror.scope("root")
    serial = scope.serial()
    object_node = scope.object("obj", "T1")
    scope.rust_root(object_node.output())
    mirror.connect(
        scope.string_utf8("g_str", serial.remaining_bytes("g_val").output()).output(), object_node.field("g")
    )


CASES = {
    "fixed_bytes": fixed_bytes,
    "int_singlebyte": _int_case(1, LITTLE, False),
    "int_signed": _int_case(1, LITTLE, True),
    "int_multibyte_le": _int_case(4, LITTLE, True),
    "int_multibyte_be": _int_case(4, BIG, True),
    "int_multibyte_npo2_le": _int_case(3, LITTLE, True),
    "int_multibyte_npo2_be": _int_case(3, BIG, True),
    "int_multibyte_npo2_unsigned": _int_case(3, BIG, False),
    "bitfield_single": bitfield_single,
    "bitfield_multiple": bitfield_multiple,
    "const_int": const_int,
    "bool_": bool_,
    "float_": float_,
    "align": _align_case(0),
    "align_shift": _align_case(1),
    "delimited_bytes": delimited_bytes,
    "dynamic_bytes": _dynamic_bytes(False),
    "dynamic_bytes_shared_len": _dynamic_bytes(True),
    "remaining_bytes": remaining_bytes,
    "dynamic_array": dynamic_array,
    "enum": _enum_case("plain"),
    "enum_default": _enum_case("default"),
    "enum_external_deps": _enum_case("external"),
    "string": string,
}
