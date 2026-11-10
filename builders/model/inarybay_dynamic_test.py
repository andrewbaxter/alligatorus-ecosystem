"""inarybay-dynamic-test.atz: the crate's test cases (inarybay_fixture.py) round-tripped on the dynamic target: each
case's value written (its bytes logged as hex, the crate's expected bytes where it states them) and read back,
the read value written again and compared; tests/model/inarybay-dynamic-test.att compares the log."""

from ..eco_mb import p
from . import inarybay, inarybay_dynamic, inarybay_fixture, themodel, themodel_dynamic

CASES = [
    c
    for c in [
        "fixed_bytes",
        "int_singlebyte",
        "int_signed",
        "int_multibyte_le",
        "int_multibyte_be",
        "int_multibyte_npo2_le",
        "int_multibyte_npo2_be",
        "bitfield_single",
        "bitfield_multiple",
        "const_int",
        "bool_",
        "float_",
        "align",
        "align_shift",
        "delimited_bytes",
        "dynamic_bytes",
        "remaining_bytes",
        "dynamic_array",
        "enum_",
        "enum_default",
        "enum_external_deps",
        "string",
    ]
]


def module(e):
    blk = [
        e.let("tm", e.import_local("tm", themodel.FILE)),
        e.let("tmd", e.import_local("tmd", themodel_dynamic.FILE)),
        e.let("ib", e.import_local("ib", inarybay.FILE)),
        e.let("ibd", e.import_local("ibd", inarybay_dynamic.FILE)),
    ]
    names = inarybay_fixture.cases(e, blk)
    assert names == CASES, names
    blk.append(e.let("g", e.call(e.fld(e.v("tmd"), "build"), e.v("m"))))
    exports = [p("g", e.v("g"))]
    for name in CASES:
        blk.append(
            e.let(
                "c_" + name,
                e.call(e.fld(e.v("ibd"), "build"), e.rec(p("schema", e.v("s_" + name)), p("graph", e.v("g")))),
            )
        )
        exports.append(p("c_" + name, e.v("c_" + name)))
    for rname, _ in inarybay_fixture.RECORDS + inarybay_fixture.UNIONS:
        exports.append(p("t_" + rname, e.call_m(e.v("g"), "type", e.v("h_" + rname))))
    for uname, variants in inarybay_fixture.UNIONS:
        for vname, _ in variants:
            exports.append(p("v_" + uname + "_" + vname, e.v("v_" + uname + "_" + vname)))
    blk.append(e.ret(e.rec(*exports)))
    top = [
        e.let("tmd", e.import_local("tmd", themodel_dynamic.FILE)),
        e.let("ibd", e.import_local("ibd", inarybay_dynamic.FILE)),
        e.let("k", e.lower(e.seq(*blk))),
    ]

    def k(name):
        return e.fld(e.v("k"), name)

    ubyte = e.mb.builtin("types", "ubyte")

    def ub(v):
        return e.mb.as_(e.n(v), ubyte)

    def bytes_(*vals):
        return e.list_new(ubyte, *[ub(v) for v in vals])

    def text_bytes(s):
        return bytes_(*s.encode())

    def int_(v, t):
        return e.mb.as_(e.n(v), e.mb.builtin("types", t))

    def rec(type_name, **fields):
        return e.mb.as_(e.rec(*[p(f, v) for f, v in fields.items()]), k("t_" + type_name))

    def make(union, variant, payload):
        return e.call(e.fld(e.v("tmd"), "make"), e.tup(k("g"), k("v_" + union + "_" + variant), payload))

    # the hex digits of a byte list
    digits = e.list_new(e.mb.types_string(), *[e.s(c) for c in "0123456789abcdef"])
    top.append(e.let("digits", digits))

    def hex_(bytes_expr):
        return e.mb.labeled(
            "__hx",
            e.seq(
                e.let("__parts", e.list_new(e.mb.types_string())),
                e.foreach(
                    bytes_expr,
                    "__b",
                    e.seq(
                        e.let("__n", e.mb.as_(e.v("__b"), e.mb.types_int())),
                        e.push(
                            e.v("__parts"), e.call_m(e.v("digits"), "get", e.mb.operator_div(e.v("__n"), e.int_of(16)))
                        ),
                        e.push(
                            e.v("__parts"), e.call_m(e.v("digits"), "get", e.mb.operator_mod(e.v("__n"), e.int_of(16)))
                        ),
                    ),
                ),
                e.mb.return_to("__hx", e.join(e.v("__parts"), "")),
            ),
        )

    err_t = e.fld(e.v("ibd"), "error", "type")

    def case(name, value):
        """Writes `value`, reads it back, writes again; logs the hex of both."""
        write = lambda v: e.call(e.fld(e.v("ibd"), "write"), e.tup(k("c_" + name), e.s(""), v))
        read = lambda b: e.call(e.fld(e.v("ibd"), "read"), e.tup(k("c_" + name), e.s(""), b))
        return e.mb.try_catch_finally(
            e.seq(
                e.let("__b1", write(value)),
                e.let("__b2", write(read(e.v("__b1")))),
                e.call(e.mb.log(), e.cat(e.s(name + ": "), hex_(e.v("__b1")), e.s(" "), hex_(e.v("__b2")))),
            ),
            (
                "__err",
                err_t,
                e.call(
                    e.mb.log(),
                    e.cat(
                        e.s(name + ": error "), e.fld(e.v("__err"), "code"), e.s(": "), e.fld(e.v("__err"), "detail")
                    ),
                ),
            ),
            None,
        )

    def failing(name, bytes_expr):
        read = e.call(e.fld(e.v("ibd"), "read"), e.tup(k("c_" + name), e.s(""), bytes_expr))
        return e.mb.try_catch_finally(
            e.seq(e.let("__v", read), e.call(e.mb.log(), e.s(name + ": read without error"))),
            ("__err", err_t, e.call(e.mb.log(), e.cat(e.s(name + " bad: error "), e.fld(e.v("__err"), "code")))),
            None,
        )

    top += [
        case("fixed_bytes", rec("Fixed", f=bytes_(1, 12, 0, 3))),
        case("int_singlebyte", rec("U8", f=int_(29, "ubyte"))),
        case("int_signed", rec("I8", f=int_(-122, "byte"))),
        case("int_multibyte_le", rec("I32", f=int_(-3, "int"))),
        case("int_multibyte_be", rec("I32", f=int_(-3, "int"))),
        case("int_multibyte_npo2_le", rec("I32", f=int_(-3, "int"))),
        case("int_multibyte_npo2_be", rec("I32", f=int_(-3, "int"))),
        case("bitfield_single", rec("U8", f=int_(5, "ubyte"))),
        case("bitfield_multiple", rec("Bits", f=int_(5, "ubyte"), g=int_(2, "ubyte"))),
        case("const_int", rec("Const")),
        case("bool_", rec("Bool", f=e.mb.as_(e.b(True), e.mb.types_bool()))),
        case("float_", rec("Float", f=e.mb.as_(e.n(-32.132), e.types_double()))),
        case("align", rec("Align", f=int_(1, "ubyte"), g=int_(1, "ubyte"))),
        case("align_shift", rec("Align", f=int_(1, "ubyte"), g=int_(1, "ubyte"))),
        case("delimited_bytes", rec("Delim", g=text_bytes("1234567890"), f=text_bytes("helo"))),
        case("dynamic_bytes", rec("Dyn", f=text_bytes("hello"))),
        case("remaining_bytes", rec("Delim", f=text_bytes("helo"), g=text_bytes("1234567890"))),
        case("dynamic_array", rec("Arr", thrusters=e.list_new(k("t_Thrusters"), rec("Thrusters", f=int_(7, "byte"))))),
        case("enum_", rec("Enum", august=make("August", "December", rec("December", f=int_(107, "byte"))))),
        case("enum_default", rec("EnumD", august=make("AugustD", "December", rec("DecemberD", what=int_(3, "ubyte"))))),
        case(
            "enum_external_deps", rec("Enum", august=make("August", "December", rec("December", f=int_(107, "byte"))))
        ),
        case("string", rec("Text", g=e.s("the last test"))),
        failing("const_int", bytes_(1, 0, 0, 0)),
        failing("int_multibyte_le", bytes_(1, 2)),
        failing("enum_", bytes_(7, 1)),
    ]
    return top
