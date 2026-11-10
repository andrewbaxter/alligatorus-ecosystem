"""The inarybay crate's basic test schemas (crate_tests_build/src/lib.rs), written over the mirror API
(iby_mirror.py) as the crate writes them; `CASES` maps each case to its schema builder."""

BIG = "big"
LITTLE = "little"


def _one_field(value):
    """A case whose root object `T1` has the one field `f`, the port `value(m, scope, serial)` makes."""

    def build(m):
        scope = m.scope("root")
        serial = scope.serial()
        obj = scope.object("obj", "T1")
        scope.rust_root(obj.output())
        m.connect(value(m, scope, serial), obj.field("f"))

    return build


def _int_of(m, scope, serial, nbytes, endian, signed):
    f = scope.int("f_val", endian, signed)
    m.connect(serial.fixed_range("range0", nbytes).port(), f.input())
    return f.output()


fixed_bytes = _one_field(lambda m, scope, serial: serial.fixed_range("range0", 4).port())


def _int_case(nbytes, endian, signed):
    return _one_field(lambda m, scope, serial: _int_of(m, scope, serial, nbytes, endian, signed))


def bitfield_single(m):
    scope = m.scope("root")
    serial = scope.serial()
    bitfield = serial.fixed_range("range0", 1)
    obj = scope.object("obj", "T1")
    scope.rust_root(obj.output())
    f = scope.int("f_val", LITTLE, False)
    m.connect(bitfield.sub(0, 3), f.input())
    m.connect(f.output(), obj.field("f"))


def bitfield_multiple(m):
    scope = m.scope("root")
    serial = scope.serial()
    bitfield = serial.fixed_range("range0", 1)
    obj = scope.object("obj", "T1")
    scope.rust_root(obj.output())
    f = scope.int("f_val", LITTLE, False)
    m.connect(bitfield.sub(0, 3), f.input())
    m.connect(f.output(), obj.field("f"))
    g = scope.int("g_val", LITTLE, False)
    m.connect(bitfield.sub(0, 5), g.input())
    m.connect(g.output(), obj.field("g"))


def const_int(m):
    scope = m.scope("root")
    serial = scope.serial()
    magic = scope.int("range0_int", LITTLE, True)
    m.connect(serial.fixed_range("range0", 4).port(), magic.input())
    scope.const_("range0_magic", magic.output(), 33)
    obj = scope.object("obj", "T1")
    scope.rust_root(obj.output())


bool_ = _one_field(
    lambda m, scope, serial: scope.bool("f_val_bool", _int_of(m, scope, serial, 1, LITTLE, False)).output()
)
float_ = _one_field(
    lambda m, scope, serial: scope.float("f_val", serial.fixed_range("range0", 8).port(), LITTLE).output()
)


def _align_case(shift):
    def build(m):
        scope = m.scope("root")
        serial = scope.serial()
        obj = scope.object("obj", "T1")
        scope.rust_root(obj.output())
        f = scope.int("f_val", LITTLE, False)
        m.connect(serial.fixed_range("range0", 1).port(), f.input())
        m.connect(f.output(), obj.field("f"))
        serial.align("align", shift, 4)
        g = scope.int("g_val", LITTLE, False)
        m.connect(serial.fixed_range("range1", 1).port(), g.input())
        m.connect(g.output(), obj.field("g"))

    return build


def delimited_bytes(m):
    scope = m.scope("root")
    serial = scope.serial()
    obj = scope.object("obj", "T1")
    scope.rust_root(obj.output())
    m.connect(serial.delimited_bytes("g_val", b"\n\n").output(), obj.field("g"))
    m.connect(serial.fixed_range("range0", 4).port(), obj.field("f"))


def _dynamic_bytes(shared_len):
    """Bytes counted by a one-byte length; `shared_len`: the length is a field of the object too."""

    def build(m):
        scope = m.scope("root")
        serial = scope.serial()
        ln = scope.int("f_len", LITTLE, False)
        m.connect(serial.fixed_range("range0", 1).port(), ln.input())
        obj = scope.object("obj", "T1")
        scope.rust_root(obj.output())
        f = serial.dynamic_bytes("f_val")
        m.connect(ln.output(), f.len())
        if shared_len:
            m.connect(ln.output(), obj.field("len"))
        m.connect(f.output(), obj.field("f"))

    return build


def remaining_bytes(m):
    scope = m.scope("root")
    serial = scope.serial()
    obj = scope.object("obj", "T1")
    scope.rust_root(obj.output())
    m.connect(serial.fixed_range("range0", 4).port(), obj.field("f"))
    m.connect(serial.remaining_bytes("g_val").output(), obj.field("g"))


def dynamic_array(m):
    scope = m.scope("root")
    serial = scope.serial()
    obj = scope.object("obj", "T1")
    scope.rust_root(obj.output())
    ln = scope.int("thrusters_len", LITTLE, False)
    m.connect(serial.fixed_range("range0", 1).port(), ln.input())
    arr, arr_scope = serial.dynamic_array("thrusters_val")
    m.connect(ln.output(), arr.len())
    arr_serial = arr_scope.serial()
    arr_obj = arr_scope.object("thrusters_obj", "Thrusters")
    arr_scope.rust_root(arr_obj.output())
    f = arr_scope.int("f_val", LITTLE, True)
    m.connect(arr_serial.fixed_range("range1", 1).port(), f.input())
    m.connect(f.output(), arr_obj.field("f"))
    m.connect(arr.output(), obj.field("thrusters"))


def _enum_case(kind):
    def build(m):
        scope = m.scope("root")
        serial = scope.serial()
        tag = scope.int("august_tag", LITTLE, False)
        m.connect(serial.fixed_range("range0", 1).port(), tag.input())
        external = serial.fixed_range("shared0", 1) if kind == "external" else None
        enum_ = serial.enum_("august_val", "August")
        m.connect(tag.output(), enum_.tag())
        november = enum_.variant("var_nov", "November", 0)
        obj = november.object("nov_obj", "November")
        f = november.int("f_val1" if kind == "external" else "f_val", LITTLE, True)
        m.connect(
            external.port() if kind == "external" else november.serial().fixed_range("range1", 1).port(), f.input()
        )
        m.connect(f.output(), obj.field("f"))
        november.rust_root(obj.output())
        if kind == "default":
            december, dtag = enum_.default("var_dec", "December")
            obj = december.object("dec_obj", "December")
            m.connect(dtag.output(), obj.field("what"))
            december.rust_root(obj.output())
        else:
            december = enum_.variant("var_dec", "December", 1)
            obj = december.object("dec_obj", "December")
            f = december.int("f_val2" if kind == "external" else "f_val", LITTLE, True)
            m.connect(
                external.port() if kind == "external" else december.serial().fixed_range("range1", 1).port(), f.input()
            )
            m.connect(f.output(), obj.field("f"))
            december.rust_root(obj.output())
        obj = scope.object("obj", "T1")
        scope.rust_root(obj.output())
        m.connect(enum_.output(), obj.field("august"))

    return build


def string(m):
    scope = m.scope("root")
    serial = scope.serial()
    obj = scope.object("obj", "T1")
    scope.rust_root(obj.output())
    m.connect(scope.string_utf8("g_str", serial.remaining_bytes("g_val").output()).output(), obj.field("g"))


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
