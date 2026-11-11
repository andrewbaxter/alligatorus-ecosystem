"""inarybay-unit-<case>.atz: the inarybay crate's unit tests (src/tests.rs), each a schema built directly over
inarybay.atz. A misuse case panics while its schema is built or validated (the crate's `should_panic` cases:
tests/model/inarybay-unit-<case>.att expect the build to fail); `ok` builds the crate's passing cases and their
codecs (validated and generated). The crate's `type_normalization` (Rust type text) has no counterpart: types are
the model's."""

from ..eco_mb import p
from ..target_mb import set_func
from . import inarybay, inarybay_dynamic, themodel, themodel_dynamic

FAILING = [
    "type_mismatch",
    "constraint_mismatch",
    "unresolved_output",
    "cross_array_boundary",
    "unconnected_field",
    "overlapping_range",
    "value_escapes_one_variant",
    "default_tag_unconsumed",
    "param_outside_procedure",
    "procedure_captures_outer_value",
]


class U:
    """Direct schema statements: `ib(name, **fields)` binds a fresh name to an inarybay.atz call."""

    def __init__(self, e, top):
        self.e = e
        self.top = top
        self.n = 0

    def ib(self, fn_name, *args, **fields):
        e = self.e
        f = e.fld(e.v("ib"), fn_name)
        if fields:
            return e.call(f, e.rec(*[p(k, v) for k, v in fields.items()]))
        return e.call(f, args[0] if len(args) == 1 else e.tup(*args))

    def let(self, expr):
        self.n += 1
        v = f"u{self.n}"
        self.top.append(self.e.let(v, expr))
        return self.e.v(v)

    def do(self, expr):
        self.top.append(expr)

    def model(self, records, unions=()):
        """Declares the records (name, [(field, ref)]) and unions (name, [(variant, ref or None)]); binds `h_<name>`,
        `f_<name>_<field>`, `v_<name>_<variant>`."""
        e = self.e
        tm = lambda *xs: e.fld(e.v("tm"), *xs)  # noqa: E731
        self.do(e.let("m", e.call(tm("model", "new"), e.tup())))
        for name, _ in list(records) + list(unions):
            self.do(
                e.let(
                    "h_" + name, e.call_m(e.v("m"), "declare", e.rec(p("name", e.s(name)), p("description", e.s(""))))
                )
            )
        for name, fields in records:
            self.do(e.call_m(e.v("h_" + name), "struct", e.tup()))
            for fname, ref in fields:
                self.do(
                    e.let(
                        f"f_{name}_{fname}",
                        e.call_m(
                            e.v("h_" + name),
                            "field",
                            e.rec(p("name", e.s(fname)), p("description", e.s("")), p("type", ref)),
                        ),
                    )
                )
        opt_ref = e.call(e.mb.types_option(), tm("ref", "type"))
        for name, variants in unions:
            self.do(e.call_m(e.v("h_" + name), "union", e.tup()))
            for vname, ref in variants:
                payload = e.call_m(opt_ref, "none", e.tup()) if ref is None else e.call_m(opt_ref, "some", ref)
                self.do(
                    e.let(
                        f"v_{name}_{vname}",
                        e.call_m(
                            e.v("h_" + name),
                            "variant",
                            e.rec(p("name", e.s(vname)), p("description", e.s("")), p("payload", payload)),
                        ),
                    )
                )
        self.do(e.call_m(e.v("m"), "finish", e.tup()))

    def ref(self, name, *args):
        e = self.e
        r = e.fld(e.v("tm"), "ref", name)
        return e.call(r, args[0] if args else e.tup())

    def u8(self):
        e = self.e
        return self.ref("int", e.rec(p("signed", e.b(False)), p("bits", e.int_of(8))))

    def scope(self, s):
        e = self.e
        return self.let(self.ib("scope", schema=s, id=e.s("root"), prefix=e.s(""), read=e.b(True), write=e.b(True)))

    def int(self, scope, id_, signed=False, big=False):
        e = self.e
        return self.let(self.ib("int", scope=scope, id=e.s(id_), big=e.b(big), signed=e.b(signed)))

    def range_port(self, scope, id_, n):
        e = self.e
        return self.ib("range_port", self.let(self.ib("fixed_range", scope=scope, id=e.s(id_), bytes=e.int_of(n))))

    def connect(self, a, b):
        self.do(self.ib("connect", a, b))

    def obj(self, scope, id_, type_name):
        return self.let(self.ib("object", scope=scope, id=self.e.s(id_), type=self.e.v("h_" + type_name)))

    def field(self, obj, type_name, field):
        return self.ib("field", obj=self.e.fld(obj, "node"), field=self.e.v(f"f_{type_name}_{field}"))


def _case(e, u, case):
    """The statements of a case, its schema bound as `s`."""
    fld = e.fld
    u.do(e.let("s", u.ib("schema", e.tup())))
    s = e.v("s")
    if case == "type_mismatch":
        u.model([("T1", [("f", u.u8())])])
        sc = u.scope(s)
        a = u.int(sc, "a")
        u.connect(u.range_port(sc, "range0", 1), fld(a, "input"))
        b = u.int(sc, "b")
        u.connect(u.range_port(sc, "range1", 2), fld(b, "input"))
        obj = u.obj(sc, "obj", "T1")
        f = u.let(u.field(obj, "T1", "f"))
        u.connect(fld(a, "output"), f)
        u.connect(fld(b, "output"), f)
    elif case == "constraint_mismatch":
        u.model([])
        sc = u.scope(s)
        db = u.let(u.ib("dynamic_bytes", scope=sc, id=e.s("bytes")))
        u.connect(u.range_port(sc, "range0", 1), fld(db, "len"))
    elif case == "unresolved_output":
        u.model([("T1", [("f", u.u8())])])
        sc = u.scope(s)
        a = u.int(sc, "a")
        obj = u.obj(sc, "obj", "T1")
        u.connect(fld(a, "output"), u.field(obj, "T1", "f"))
    elif case == "cross_array_boundary":
        u.model([("Elem", [("f", u.u8())])])
        sc = u.scope(s)
        ln = u.int(sc, "len")
        u.connect(u.range_port(sc, "range0", 1), fld(ln, "input"))
        arr = u.let(u.ib("dynamic_array", scope=sc, id=e.s("arr")))
        u.connect(fld(ln, "output"), fld(arr, "len"))
        obj = u.obj(fld(arr, "element"), "obj", "Elem")
        u.connect(fld(ln, "output"), u.field(obj, "Elem", "f"))
    elif case == "unconnected_field":
        u.model([("T1", [("f", u.u8())])])
        sc = u.scope(s)
        obj = u.obj(sc, "obj", "T1")
        u.let(u.field(obj, "T1", "f"))
        u.do(u.ib("root", scope=sc, port=fld(obj, "output")))
        u.do(u.ib("validate_schema", s))
    elif case == "overlapping_range":
        u.model([("T1", [("f", u.ref("bytes")), ("g", u.ref("bytes"))])])
        sc = u.scope(s)
        r = u.let(u.ib("fixed_range", scope=sc, id=e.s("range0"), bytes=e.int_of(1)))
        obj = u.obj(sc, "obj", "T1")
        u.connect(u.ib("range_port", r), u.field(obj, "T1", "f"))
        u.connect(u.ib("range_port", r), u.field(obj, "T1", "g"))
        u.do(u.ib("root", scope=sc, port=fld(obj, "output")))
        u.do(u.ib("validate_schema", s))
    elif case in ("value_escapes_one_variant", "value_provided_in_every_variant"):
        every = case == "value_provided_in_every_variant"
        records = [("A", []), ("B", []), ("T1", [("e", u.ref("named", e.v("h_E"))), ("inner", u.u8())])]
        u.model(records, [("E", [("A", u.ref("named", e.v("h_A"))), ("B", u.ref("named", e.v("h_B")))])])
        sc = u.scope(s)
        tag = u.int(sc, "tag")
        u.connect(u.range_port(sc, "range0", 1), fld(tag, "input"))
        en = u.let(u.ib("enum_", scope=sc, id=e.s("e"), type=e.v("h_E")))
        u.connect(fld(tag, "output"), fld(en, "tag"))
        obj = u.obj(sc, "obj", "T1")
        inner_field = u.let(u.field(obj, "T1", "inner"))
        for i, (vid, vname) in enumerate([("var_a", "A"), ("var_b", "B")]):
            v = u.let(
                u.ib(
                    "variant",
                    enum_=fld(en, "node"),
                    id=e.s(vid),
                    variant=e.v(f"v_E_{vname}"),
                    tag=u.ib("tag_int", e.mb.as_(e.n(i), e.mb.types_long())),
                )
            )
            vo = u.obj(v, f"{vid}_obj" if every else f"{vname.lower()}_obj", vname)
            u.do(u.ib("root", scope=v, port=fld(vo, "output")))
            if every or vname == "A":
                inner = u.int(v, f"{vid}_inner" if every else "inner")
                u.connect(u.range_port(v, f"{vid}_range" if every else "range1", 1), fld(inner, "input"))
                u.connect(fld(inner, "output"), inner_field)
        u.connect(fld(en, "output"), u.field(obj, "T1", "e"))
        u.do(u.ib("root", scope=sc, port=fld(obj, "output")))
        u.do(u.ib("validate_schema", s))
    elif case == "default_tag_unconsumed":
        u.model([("D", []), ("T1", [("e", u.ref("named", e.v("h_E")))])], [("E", [("D", u.ref("named", e.v("h_D")))])])
        sc = u.scope(s)
        tag = u.int(sc, "tag")
        u.connect(u.range_port(sc, "range0", 1), fld(tag, "input"))
        en = u.let(u.ib("enum_", scope=sc, id=e.s("e"), type=e.v("h_E")))
        u.connect(fld(tag, "output"), fld(en, "tag"))
        d = u.let(u.ib("default", enum_=fld(en, "node"), id=e.s("var_d"), variant=e.v("v_E_D")))
        do_ = u.obj(fld(d, "scope"), "d_obj", "D")
        u.do(u.ib("root", scope=fld(d, "scope"), port=fld(do_, "output")))
        obj = u.obj(sc, "obj", "T1")
        u.connect(fld(en, "output"), u.field(obj, "T1", "e"))
        u.do(u.ib("root", scope=sc, port=fld(obj, "output")))
        u.do(u.ib("validate_schema", s))
    elif case == "param_outside_procedure":
        u.model([])
        sc = u.scope(s)
        u.let(u.ib("param", scope=sc, name=e.s("x"), type=u.u8()))
    elif case == "procedure_captures_outer_value":
        u.model([("P", [("f", u.u8())])])
        pr = u.let(u.ib("procedure", schema=s, id=e.s("p")))
        sc = u.scope(s)
        v = u.int(sc, "v")
        u.connect(u.range_port(sc, "range0", 1), fld(v, "input"))
        obj = u.obj(pr, "obj", "P")
        u.connect(fld(v, "output"), u.field(obj, "P", "f"))
    elif case == "generates":
        u.model([("T1", [("f", u.ref("int", e.rec(p("signed", e.b(True)), p("bits", e.int_of(16)))))])])
        sc = u.scope(s)
        a = u.int(sc, "a", signed=True, big=True)
        u.connect(u.range_port(sc, "range0", 2), fld(a, "input"))
        obj = u.obj(sc, "obj", "T1")
        u.connect(fld(a, "output"), u.field(obj, "T1", "f"))
        u.do(u.ib("root", scope=sc, port=fld(obj, "output")))
    elif case == "context_port_reads_across_array_boundary":
        u16 = u.ref("int", e.rec(p("signed", e.b(False)), p("bits", e.int_of(16))))
        u.model([("T1", [("arr", u.ref("list", u16))])])
        sc = u.scope(s)
        ln = u.int(sc, "len")
        u.connect(u.range_port(sc, "range0", 1), fld(ln, "input"))
        arr = u.let(u.ib("dynamic_array", scope=sc, id=e.s("arr")))
        u.connect(fld(ln, "output"), fld(arr, "len"))
        el = fld(arr, "element")
        elem = u.int(el, "elem")
        u.connect(u.range_port(el, "range1", 1), fld(elem, "input"))
        cu = u.let(
            u.ib("custom", scope=el, id=e.s("scaled"), type=u16, read=e.v("scaled_read"), write=e.v("scaled_write"))
        )
        u.connect(fld(elem, "output"), u.ib("input", node=fld(cu, "node"), name=e.s("v")))
        u.connect(fld(ln, "output"), u.ib("context", node=fld(cu, "node"), name=e.s("k")))
        u.do(u.ib("root", scope=el, port=fld(cu, "output")))
        obj = u.obj(sc, "obj", "T1")
        u.connect(fld(arr, "output"), u.field(obj, "T1", "arr"))
        u.do(u.ib("root", scope=sc, port=fld(obj, "output")))
    else:
        raise ValueError(case)


PASSING = ["generates", "value_provided_in_every_variant", "context_port_reads_across_array_boundary"]


def _scaled_fns(e, top):
    """The context case's conversion: the element times the outer length, and back."""
    ub = e.mb.builtin("types", "ubyte")
    us = e.mb.builtin("types", "ushort")
    ctx_t = e.fld(e.v("ibd"), "ctx", "type")
    top += [e.let("d", e.define()), e.option_type_let()]
    a = lambda *xs: e.fld(e.v("arg"), *xs)  # noqa: E731
    set_func(
        e,
        top,
        "inarybay_unit",
        "scaled_read",
        e.rec(p("ctx", ctx_t), p("inputs", ub), p("context", ub)),
        us,
        e.seq(e.ret(e.mb.operator_mul(e.call_m(a("inputs"), "wrap", us), e.call_m(a("context"), "wrap", us)))),
    )
    set_func(
        e,
        top,
        "inarybay_unit",
        "scaled_write",
        e.rec(p("ctx", ctx_t), p("value", us), p("context", ub)),
        ub,
        e.seq(e.ret(e.call_m(e.mb.operator_div(a("value"), e.call_m(a("context"), "wrap", us)), "wrap", ub))),
    )
    top.append(e.finish(e.v("d")))


def module(e, case):
    top = [e.let("tm", e.import_local("tm", themodel.FILE)), e.let("ib", e.import_local("ib", inarybay.FILE))]
    if case != "ok":
        _case(e, U(e, top), case)
        return top
    top += [
        e.let("tmd", e.import_local("tmd", themodel_dynamic.FILE)),
        e.let("ibd", e.import_local("ibd", inarybay_dynamic.FILE)),
    ]
    _scaled_fns(e, top)
    for name in PASSING:
        blk = []
        _case(e, U(e, blk), name)
        blk += [
            e.call(e.fld(e.v("ib"), "validate_schema"), e.v("s")),
            e.let(
                "c",
                e.call(
                    e.fld(e.v("ibd"), "build"),
                    e.rec(p("schema", e.v("s")), p("graph", e.call(e.fld(e.v("tmd"), "build"), e.v("m")))),
                ),
            ),
            e.call(e.mb.log(), e.s(name + ": generated")),
        ]
        top.append(e.seq(*blk))
    return top
