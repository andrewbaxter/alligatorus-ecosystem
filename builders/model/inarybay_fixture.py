"""The inarybay test schemas, ported from the crate's crate_tests_build (one schema per case) over a model of the
case types; `cases(e, top)` appends the statements building the model as `m` (handles bound by name) and each
case's schema as `s_<case>` (its top scope as `sc_<case>`), given the bindings `tm` and `ib`."""

from ..eco_mb import p

# (struct name, fields) of the model; an int field is (signed, bits).
RECORDS = [
    ("Fixed", [("f", "bytes")]),
    ("U8", [("f", (False, 8))]),
    ("I8", [("f", (True, 8))]),
    ("I32", [("f", (True, 32))]),
    ("Bits", [("f", (False, 8)), ("g", (False, 8))]),
    ("Const", []),
    ("Bool", [("f", "bool")]),
    ("Float", [("f", "float64")]),
    ("Align", [("f", (False, 8)), ("g", (False, 8))]),
    ("Delim", [("g", "bytes"), ("f", "bytes")]),
    ("Dyn", [("f", "bytes")]),
    ("Thrusters", [("f", (True, 8))]),
    ("Arr", [("thrusters", "list Thrusters")]),
    ("November", [("f", (True, 8))]),
    ("December", [("f", (True, 8))]),
    ("Enum", [("august", "named August")]),
    ("DecemberD", [("what", (False, 8))]),
    ("EnumD", [("august", "named AugustD")]),
    ("Text", [("g", "string")]),
]
UNIONS = [
    ("August", [("November", "November"), ("December", "December")]),
    ("AugustD", [("November", "November"), ("December", "DecemberD")]),
]


def _bool(e, v):
    return e.mb.as_(e.b(v), e.mb.types_bool())


def model(e, top):
    ref = e.fld(e.v("tm"), "ref")

    def r(spec):
        if spec == "bytes":
            return e.call(e.fld(ref, "bytes"), e.tup())
        if spec == "bool":
            return e.call(e.fld(ref, "bool"), e.tup())
        if spec == "string":
            return e.call(e.fld(ref, "string"), e.tup())
        if spec == "float64":
            return e.call(e.fld(ref, "float"), e.rec(p("bits", e.int_of(64))))
        if isinstance(spec, tuple):
            return e.call(e.fld(ref, "int"), e.rec(p("signed", _bool(e, spec[0])), p("bits", e.int_of(spec[1]))))
        kind, name = spec.split(" ")
        if kind == "named":
            return e.call(e.fld(ref, "named"), e.v("h_" + name))
        if kind == "list":
            return e.call(e.fld(ref, "list"), e.call(e.fld(ref, "named"), e.v("h_" + name)))
        raise ValueError(spec)

    top.append(e.let("m", e.call(e.fld(e.v("tm"), "model", "new"), e.tup())))
    for name, _ in RECORDS + UNIONS:
        top.append(
            e.let("h_" + name, e.call_m(e.v("m"), "declare", e.rec(p("name", e.s(name)), p("description", e.s("")))))
        )
    for name, fields in RECORDS:
        top.append(e.call_m(e.v("h_" + name), "struct", e.tup()))
        for fname, spec in fields:
            top.append(
                e.let(
                    "f_" + name + "_" + fname,
                    e.call_m(
                        e.v("h_" + name),
                        "field",
                        e.rec(p("name", e.s(fname)), p("description", e.s("")), p("type", r(spec))),
                    ),
                )
            )
    opt_ref = e.call(e.mb.types_option(), e.fld(ref, "type"))
    for name, variants in UNIONS:
        top.append(e.call_m(e.v("h_" + name), "union", e.tup()))
        for vname, payload in variants:
            top.append(
                e.let(
                    "v_" + name + "_" + vname,
                    e.call_m(
                        e.v("h_" + name),
                        "variant",
                        e.rec(
                            p("name", e.s(vname)),
                            p("description", e.s("")),
                            p("payload", e.call_m(opt_ref, "some", e.call(e.fld(ref, "named"), e.v("h_" + payload)))),
                        ),
                    ),
                )
            )
    top.append(e.call_m(e.v("m"), "finish", e.tup()))


class Builder:
    """The schema calls of one case: `s` the schema binding, `sc` its top scope binding."""

    def __init__(self, e, top, case):
        self.e = e
        self.top = top
        self.case = case
        self.s = "s_" + case
        self.sc = "sc_" + case
        top.append(e.let(self.s, e.call(e.fld(e.v("ib"), "schema"), e.tup())))
        top.append(
            e.let(
                self.sc,
                self.ib(
                    "scope",
                    p("schema", e.v(self.s)),
                    p("id", e.s("root")),
                    p("prefix", e.s("")),
                    p("read", _bool(e, True)),
                    p("write", _bool(e, True)),
                ),
            )
        )

    def ib(self, name, *fields):
        return self.e.call(self.e.fld(self.e.v("ib"), name), self.e.rec(*fields))

    def let(self, bind, expr):
        self.top.append(self.e.let(bind, expr))
        return self.e.v(bind)

    def stmt(self, expr):
        self.top.append(expr)

    def scope(self, bind=None):
        return self.e.v(bind or self.sc)

    def range(self, bind, id_, bytes_, scope=None):
        return self.let(
            bind,
            self.ib(
                "fixed_range", p("scope", self.scope(scope)), p("id", self.e.s(id_)), p("bytes", self.e.int_of(bytes_))
            ),
        )

    def int(self, bind, id_, range_, big=False, signed=False, scope=None):
        return self.let(
            bind,
            self.ib(
                "int",
                p("scope", self.scope(scope)),
                p("id", self.e.s(id_)),
                p("range", range_),
                p("big", _bool(self.e, big)),
                p("signed", _bool(self.e, signed)),
            ),
        )

    def obj(self, bind, id_, type_name, scope=None):
        return self.let(
            bind,
            self.ib(
                "object", p("scope", self.scope(scope)), p("id", self.e.s(id_)), p("type", self.e.v("h_" + type_name))
            ),
        )

    def field(self, obj, type_name, fname, serial):
        self.stmt(
            self.ib("field", p("obj", obj), p("field", self.e.v("f_" + type_name + "_" + fname)), p("serial", serial))
        )

    def root(self, node, scope=None):
        self.stmt(self.ib("root", p("scope", self.scope(scope)), p("node", node)))


def cases(e, top):
    """Every case's schema; the list of case names."""
    model(e, top)
    names = []

    def case(name):
        names.append(name)
        return Builder(e, top, name)

    # Fixed bytes
    b = case("fixed_bytes")
    o = b.obj("o", "obj", "Fixed")
    b.root(o)
    b.field(
        o,
        "Fixed",
        "f",
        b.let("n", b.ib("bytes", p("scope", b.scope()), p("id", e.s("f_val")), p("range", b.range("r", "range0", 4)))),
    )
    # Single byte int, signed single byte int, multibyte LE/BE, non-power-of-two LE/BE
    for name, type_name, nbytes, big, signed in [
        ("int_singlebyte", "U8", 1, False, False),
        ("int_signed", "I8", 1, False, True),
        ("int_multibyte_le", "I32", 4, False, True),
        ("int_multibyte_be", "I32", 4, True, True),
        ("int_multibyte_npo2_le", "I32", 3, False, True),
        ("int_multibyte_npo2_be", "I32", 3, True, True),
    ]:
        b = case(name)
        o = b.obj("o", "obj", type_name)
        b.root(o)
        b.field(o, type_name, "f", b.int("n", "f_val", b.range("r", "range0", nbytes), big, signed))
    # Bit fields: one, then two from one byte
    b = case("bitfield_single")
    r = b.range("r", "range0", 1)
    o = b.obj("o", "obj", "U8")
    b.root(o)
    sub = b.let(
        "sub", b.ib("subrange", p("scope", b.scope()), p("range", r), p("bytes", e.int_of(0)), p("bits", e.int_of(3)))
    )
    b.field(o, "U8", "f", b.int("n", "f_val", sub))
    b = case("bitfield_multiple")
    r = b.range("r", "range0", 1)
    o = b.obj("o", "obj", "Bits")
    b.root(o)
    sub1 = b.let(
        "sub1", b.ib("subrange", p("scope", b.scope()), p("range", r), p("bytes", e.int_of(0)), p("bits", e.int_of(3)))
    )
    b.field(o, "Bits", "f", b.int("n1", "f_val", sub1))
    sub2 = b.let(
        "sub2", b.ib("subrange", p("scope", b.scope()), p("range", r), p("bytes", e.int_of(0)), p("bits", e.int_of(5)))
    )
    b.field(o, "Bits", "g", b.int("n2", "g_val", sub2))
    # Const int
    b = case("const_int")
    n = b.int("n", "range0_int", b.range("r", "range0", 4), False, True)
    b.stmt(
        b.ib(
            "const_int",
            p("scope", b.scope()),
            p("id", e.s("range0_magic")),
            p("serial", n),
            p("value", e.mb.as_(e.n(33), e.mb.types_long())),
        )
    )
    o = b.obj("o", "obj", "Const")
    b.root(o)
    # Bool
    b = case("bool_")
    o = b.obj("o", "obj", "Bool")
    b.root(o)
    n = b.int("n", "f_val", b.range("r", "range0", 1))
    b.field(
        o, "Bool", "f", b.let("bl", b.ib("bool", p("scope", b.scope()), p("id", e.s("f_val_bool")), p("serial", n)))
    )
    # Float
    b = case("float_")
    o = b.obj("o", "obj", "Float")
    b.root(o)
    b.field(
        o,
        "Float",
        "f",
        b.let(
            "fl",
            b.ib(
                "float",
                p("scope", b.scope()),
                p("id", e.s("f_val")),
                p("range", b.range("r", "range0", 8)),
                p("big", _bool(e, False)),
            ),
        ),
    )
    # Alignment, with and without shift
    for name, shift in [("align", 0), ("align_shift", 1)]:
        b = case(name)
        o = b.obj("o", "obj", "Align")
        b.root(o)
        b.field(o, "Align", "f", b.int("n1", "g_val", b.range("r0", "range0", 1)))
        b.stmt(
            b.ib(
                "align",
                p("scope", b.scope()),
                p("id", e.s("align")),
                p("shift", e.int_of(shift)),
                p("alignment", e.int_of(4)),
            )
        )
        b.field(o, "Align", "g", b.int("n2", "f_val", b.range("r1", "range1", 1)))
    # Delimited bytes
    b = case("delimited_bytes")
    o = b.obj("o", "obj", "Delim")
    b.root(o)
    delim = e.list_new(
        e.mb.builtin("types", "ubyte"), *[e.mb.as_(e.n(10), e.mb.builtin("types", "ubyte")) for _ in range(2)]
    )
    b.field(
        o,
        "Delim",
        "g",
        b.let("d", b.ib("delimited_bytes", p("scope", b.scope()), p("id", e.s("g_val")), p("delimiter", delim))),
    )
    b.field(
        o,
        "Delim",
        "f",
        b.let("n", b.ib("bytes", p("scope", b.scope()), p("id", e.s("f_val")), p("range", b.range("r", "range0", 4)))),
    )
    # Dynamic bytes
    b = case("dynamic_bytes")
    ln = b.int("ln", "f_len", b.range("r", "range0", 1))
    o = b.obj("o", "obj", "Dyn")
    b.root(o)
    b.field(
        o, "Dyn", "f", b.let("n", b.ib("dynamic_bytes", p("scope", b.scope()), p("id", e.s("f_val")), p("len", ln)))
    )
    # Remaining bytes
    b = case("remaining_bytes")
    o = b.obj("o", "obj", "Delim")
    b.root(o)
    b.field(
        o,
        "Delim",
        "f",
        b.let("n", b.ib("bytes", p("scope", b.scope()), p("id", e.s("f_val")), p("range", b.range("r", "range0", 4)))),
    )
    b.field(o, "Delim", "g", b.let("rem", b.ib("remaining_bytes", p("scope", b.scope()), p("id", e.s("g_val")))))
    # Dynamic array
    b = case("dynamic_array")
    o = b.obj("o", "obj", "Arr")
    b.root(o)
    ln = b.int("ln", "thrusters_len", b.range("r", "range0", 1))
    arr = b.let("arr", b.ib("dynamic_array", p("scope", b.scope()), p("id", e.s("thrusters_val")), p("len", ln)))
    b.let("arr_scope", e.fld(arr, "scope"))
    ao = b.obj("ao", "thrusters_obj", "Thrusters", scope="arr_scope")
    b.root(ao, scope="arr_scope")
    b.field(
        ao,
        "Thrusters",
        "f",
        b.int("af", "f_val", b.range("ar", "range1", 1, scope="arr_scope"), False, True, scope="arr_scope"),
    )
    b.field(o, "Arr", "thrusters", e.fld(arr, "node"))

    def enum_case(name, default, external):
        b = case(name)
        tag = b.int("tag", "august_tag", b.range("r", "range0", 1))
        ext = b.range("shared0", "shared0", 1) if external else None
        union_name = "AugustD" if default else "August"
        en = b.let(
            "en",
            b.ib(
                "enum_",
                p("scope", b.scope()),
                p("id", e.s("august_val")),
                p("tag", tag),
                p("type", e.v("h_" + union_name)),
            ),
        )
        # November
        b.let(
            "nov",
            b.ib(
                "variant",
                p("enum_", en),
                p("id", e.s("var_nov")),
                p("variant", e.v("v_" + union_name + "_November")),
                p("tag_value", e.mb.as_(e.n(0), e.mb.types_long())),
            ),
        )
        no = b.obj("no", "nov_obj", "November", scope="nov")
        rng = ext if external else b.range("nr", "range1", 1, scope="nov")
        b.field(no, "November", "f", b.int("nf", "f_val1" if external else "f_val", rng, False, True, scope="nov"))
        b.root(no, scope="nov")
        # December
        if default:
            dflt = b.let(
                "dflt",
                b.ib("default", p("enum_", en), p("id", e.s("var_dec")), p("variant", e.v("v_AugustD_December"))),
            )
            b.let("dec", e.fld(dflt, "scope"))
            do = b.obj("do", "dec_obj", "DecemberD", scope="dec")
            b.field(do, "DecemberD", "what", e.fld(dflt, "tag"))
        else:
            b.let(
                "dec",
                b.ib(
                    "variant",
                    p("enum_", en),
                    p("id", e.s("var_dec")),
                    p("variant", e.v("v_August_December")),
                    p("tag_value", e.mb.as_(e.n(1), e.mb.types_long())),
                ),
            )
            do = b.obj("do", "dec_obj", "December", scope="dec")
            rng = ext if external else b.range("dr", "range1", 1, scope="dec")
            b.field(do, "December", "f", b.int("df", "f_val2" if external else "f_val", rng, False, True, scope="dec"))
        b.root(do, scope="dec")
        o = b.obj("o", "obj", "EnumD" if default else "Enum")
        b.root(o)
        b.field(o, "EnumD" if default else "Enum", "august", en)

    enum_case("enum_", False, False)
    enum_case("enum_default", True, False)
    enum_case("enum_external_deps", False, True)
    # String
    b = case("string")
    o = b.obj("o", "obj", "Text")
    b.root(o)
    rem = b.let("rem", b.ib("remaining_bytes", p("scope", b.scope()), p("id", e.s("g_val"))))
    b.field(
        o, "Text", "g", b.let("st", b.ib("string_utf8", p("scope", b.scope()), p("id", e.s("g_str")), p("serial", rem)))
    )
    return names
