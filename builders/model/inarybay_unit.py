"""inarybay-unit-<case>.atz: the inarybay crate's unit tests (src/tests.rs), each a schema built directly over
inarybay.atz. A misuse case panics while its schema is built or validated (the crate's `should_panic` cases:
tests/model/inarybay-unit-<case>.att expect the build to fail); `ok` builds the crate's passing cases and their
codecs (validated and generated). The crate's `type_normalization` (Rust type text) has no counterpart: types are
the model's."""

from ..eco_mb import entry
from ..target_mb import set_function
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

    def __init__(self, builder, top):
        self.builder = builder
        self.top = top
        self.n = 0

    def ib(self, fn_name, *args, **fields):
        builder = self.builder
        f = builder.field(builder.use("ib"), fn_name)
        if fields:
            return builder.call(f, builder.record(*[entry(k, v) for k, v in fields.items()]))
        return builder.call(f, args[0] if len(args) == 1 else builder.tuple(*args))

    def let(self, expr):
        self.n += 1
        v = f"u{self.n}"
        self.top.append(self.builder.let(v, expr))
        return self.builder.use(v)

    def do(self, expr):
        self.top.append(expr)

    def model(self, records, unions=()):
        """Declares the records (name, [(field, ref)]) and unions (name, [(variant, ref or None)]); binds `h_<name>`,
        `f_<name>_<field>`, `v_<name>_<variant>`."""
        builder = self.builder
        tm = lambda *xs: builder.field(builder.use("tm"), *xs)  # noqa: E731
        self.do(builder.let("m", builder.call(tm("model", "new"), builder.tuple())))
        for name, _ in list(records) + list(unions):
            self.do(
                builder.let(
                    "h_" + name,
                    builder.call_method(
                        builder.use("m"),
                        "declare",
                        builder.record(entry("name", builder.string(name)), entry("description", builder.string(""))),
                    ),
                )
            )
        for name, fields in records:
            self.do(builder.call_method(builder.use("h_" + name), "struct", builder.tuple()))
            for fname, ref in fields:
                self.do(
                    builder.let(
                        f"f_{name}_{fname}",
                        builder.call_method(
                            builder.use("h_" + name),
                            "field",
                            builder.record(
                                entry("name", builder.string(fname)),
                                entry("description", builder.string("")),
                                entry("type", ref),
                            ),
                        ),
                    )
                )
        opt_ref = builder.call(builder.module_builder.types_option(), tm("ref", "type"))
        for name, variants in unions:
            self.do(builder.call_method(builder.use("h_" + name), "union", builder.tuple()))
            for vname, ref in variants:
                payload = (
                    builder.call_method(opt_ref, "none", builder.tuple())
                    if ref is None
                    else builder.call_method(opt_ref, "some", ref)
                )
                self.do(
                    builder.let(
                        f"v_{name}_{vname}",
                        builder.call_method(
                            builder.use("h_" + name),
                            "variant",
                            builder.record(
                                entry("name", builder.string(vname)),
                                entry("description", builder.string("")),
                                entry("payload", payload),
                            ),
                        ),
                    )
                )
        self.do(builder.call_method(builder.use("m"), "finish", builder.tuple()))

    def ref(self, name, *args):
        builder = self.builder
        r = builder.field(builder.use("tm"), "ref", name)
        return builder.call(r, args[0] if args else builder.tuple())

    def u8(self):
        builder = self.builder
        return self.ref(
            "int", builder.record(entry("signed", builder.boolean(False)), entry("bits", builder.int_of(8)))
        )

    def scope(self, s):
        builder = self.builder
        return self.let(
            self.ib(
                "scope",
                schema=s,
                id=builder.string("root"),
                prefix=builder.string(""),
                read=builder.boolean(True),
                write=builder.boolean(True),
            )
        )

    def int(self, scope, id_, signed=False, big=False):
        builder = self.builder
        return self.let(
            self.ib(
                "int", scope=scope, id=builder.string(id_), big=builder.boolean(big), signed=builder.boolean(signed)
            )
        )

    def range_port(self, scope, id_, n):
        builder = self.builder
        return self.ib(
            "range_port", self.let(self.ib("fixed_range", scope=scope, id=builder.string(id_), bytes=builder.int_of(n)))
        )

    def connect(self, a, b):
        self.do(self.ib("connect", a, b))

    def obj(self, scope, id_, type_name):
        return self.let(
            self.ib("object", scope=scope, id=self.builder.string(id_), type=self.builder.use("h_" + type_name))
        )

    def field(self, obj, type_name, field):
        return self.ib("field", obj=self.builder.field(obj, "node"), field=self.builder.use(f"f_{type_name}_{field}"))


def _case(builder, u, case):
    """The statements of a case, its schema bound as `s`."""
    fld = builder.field
    u.do(builder.let("s", u.ib("schema", builder.tuple())))
    s = builder.use("s")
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
        db = u.let(u.ib("dynamic_bytes", scope=sc, id=builder.string("bytes")))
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
        arr = u.let(u.ib("dynamic_array", scope=sc, id=builder.string("arr")))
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
        r = u.let(u.ib("fixed_range", scope=sc, id=builder.string("range0"), bytes=builder.int_of(1)))
        obj = u.obj(sc, "obj", "T1")
        u.connect(u.ib("range_port", r), u.field(obj, "T1", "f"))
        u.connect(u.ib("range_port", r), u.field(obj, "T1", "g"))
        u.do(u.ib("root", scope=sc, port=fld(obj, "output")))
        u.do(u.ib("validate_schema", s))
    elif case in ("value_escapes_one_variant", "value_provided_in_every_variant"):
        every = case == "value_provided_in_every_variant"
        records = [("A", []), ("B", []), ("T1", [("e", u.ref("named", builder.use("h_E"))), ("inner", u.u8())])]
        u.model(
            records, [("E", [("A", u.ref("named", builder.use("h_A"))), ("B", u.ref("named", builder.use("h_B")))])]
        )
        sc = u.scope(s)
        tag = u.int(sc, "tag")
        u.connect(u.range_port(sc, "range0", 1), fld(tag, "input"))
        en = u.let(u.ib("enum_", scope=sc, id=builder.string("e"), type=builder.use("h_E")))
        u.connect(fld(tag, "output"), fld(en, "tag"))
        obj = u.obj(sc, "obj", "T1")
        inner_field = u.let(u.field(obj, "T1", "inner"))
        for i, (vid, vname) in enumerate([("var_a", "A"), ("var_b", "B")]):
            v = u.let(
                u.ib(
                    "variant",
                    enum_=fld(en, "node"),
                    id=builder.string(vid),
                    variant=builder.use(f"v_E_{vname}"),
                    tag=u.ib(
                        "tag_int", builder.module_builder.as_(builder.number(i), builder.module_builder.types_long())
                    ),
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
        u.model(
            [("D", []), ("T1", [("e", u.ref("named", builder.use("h_E")))])],
            [("E", [("D", u.ref("named", builder.use("h_D")))])],
        )
        sc = u.scope(s)
        tag = u.int(sc, "tag")
        u.connect(u.range_port(sc, "range0", 1), fld(tag, "input"))
        en = u.let(u.ib("enum_", scope=sc, id=builder.string("e"), type=builder.use("h_E")))
        u.connect(fld(tag, "output"), fld(en, "tag"))
        d = u.let(u.ib("default", enum_=fld(en, "node"), id=builder.string("var_d"), variant=builder.use("v_E_D")))
        do_ = u.obj(fld(d, "scope"), "d_obj", "D")
        u.do(u.ib("root", scope=fld(d, "scope"), port=fld(do_, "output")))
        obj = u.obj(sc, "obj", "T1")
        u.connect(fld(en, "output"), u.field(obj, "T1", "e"))
        u.do(u.ib("root", scope=sc, port=fld(obj, "output")))
        u.do(u.ib("validate_schema", s))
    elif case == "param_outside_procedure":
        u.model([])
        sc = u.scope(s)
        u.let(u.ib("param", scope=sc, name=builder.string("x"), type=u.u8()))
    elif case == "procedure_captures_outer_value":
        u.model([("P", [("f", u.u8())])])
        pr = u.let(u.ib("procedure", schema=s, id=builder.string("p")))
        sc = u.scope(s)
        v = u.int(sc, "v")
        u.connect(u.range_port(sc, "range0", 1), fld(v, "input"))
        obj = u.obj(pr, "obj", "P")
        u.connect(fld(v, "output"), u.field(obj, "P", "f"))
    elif case == "generates":
        u.model(
            [
                (
                    "T1",
                    [
                        (
                            "f",
                            u.ref(
                                "int",
                                builder.record(
                                    entry("signed", builder.boolean(True)), entry("bits", builder.int_of(16))
                                ),
                            ),
                        )
                    ],
                )
            ]
        )
        sc = u.scope(s)
        a = u.int(sc, "a", signed=True, big=True)
        u.connect(u.range_port(sc, "range0", 2), fld(a, "input"))
        obj = u.obj(sc, "obj", "T1")
        u.connect(fld(a, "output"), u.field(obj, "T1", "f"))
        u.do(u.ib("root", scope=sc, port=fld(obj, "output")))
    elif case == "context_port_reads_across_array_boundary":
        u16 = u.ref("int", builder.record(entry("signed", builder.boolean(False)), entry("bits", builder.int_of(16))))
        u.model([("T1", [("arr", u.ref("list", u16))])])
        sc = u.scope(s)
        ln = u.int(sc, "len")
        u.connect(u.range_port(sc, "range0", 1), fld(ln, "input"))
        arr = u.let(u.ib("dynamic_array", scope=sc, id=builder.string("arr")))
        u.connect(fld(ln, "output"), fld(arr, "len"))
        el = fld(arr, "element")
        elem = u.int(el, "elem")
        u.connect(u.range_port(el, "range1", 1), fld(elem, "input"))
        cu = u.let(
            u.ib(
                "custom",
                scope=el,
                id=builder.string("scaled"),
                type=u16,
                read=builder.use("scaled_read"),
                write=builder.use("scaled_write"),
            )
        )
        u.connect(fld(elem, "output"), u.ib("input", node=fld(cu, "node"), name=builder.string("v")))
        u.connect(fld(ln, "output"), u.ib("context", node=fld(cu, "node"), name=builder.string("k")))
        u.do(u.ib("root", scope=el, port=fld(cu, "output")))
        obj = u.obj(sc, "obj", "T1")
        u.connect(fld(arr, "output"), u.field(obj, "T1", "arr"))
        u.do(u.ib("root", scope=sc, port=fld(obj, "output")))
    else:
        raise ValueError(case)


PASSING = ["generates", "value_provided_in_every_variant", "context_port_reads_across_array_boundary"]


def _scaled_fns(builder, top):
    """The context case's conversion: the element times the outer length, and back."""
    ub = builder.module_builder.builtin("types", "ubyte")
    us = builder.module_builder.builtin("types", "ushort")
    ctx_t = builder.field(builder.use("ibd"), "ctx", "type")
    top += [builder.let("d", builder.define()), builder.option_type_let()]
    a = lambda *xs: builder.field(builder.use("arg"), *xs)  # noqa: E731
    set_function(
        builder,
        top,
        "inarybay_unit",
        "scaled_read",
        builder.record(entry("ctx", ctx_t), entry("inputs", ub), entry("context", ub)),
        us,
        builder.sequence(
            builder.return_(
                builder.module_builder.operator_mul(
                    builder.call_method(a("inputs"), "wrap", us), builder.call_method(a("context"), "wrap", us)
                )
            )
        ),
    )
    set_function(
        builder,
        top,
        "inarybay_unit",
        "scaled_write",
        builder.record(entry("ctx", ctx_t), entry("value", us), entry("context", ub)),
        ub,
        builder.sequence(
            builder.return_(
                builder.call_method(
                    builder.module_builder.operator_div(a("value"), builder.call_method(a("context"), "wrap", us)),
                    "wrap",
                    ub,
                )
            )
        ),
    )
    top.append(builder.finish(builder.use("d")))


def module(builder, case):
    top = [
        builder.let("tm", builder.import_local("tm", themodel.FILE)),
        builder.let("ib", builder.import_local("ib", inarybay.FILE)),
    ]
    if case != "ok":
        _case(builder, U(builder, top), case)
        return top
    top += [
        builder.let("tmd", builder.import_local("tmd", themodel_dynamic.FILE)),
        builder.let("ibd", builder.import_local("ibd", inarybay_dynamic.FILE)),
    ]
    _scaled_fns(builder, top)
    for name in PASSING:
        blk = []
        _case(builder, U(builder, blk), name)
        blk += [
            builder.call(builder.field(builder.use("ib"), "validate_schema"), builder.use("s")),
            builder.let(
                "c",
                builder.call(
                    builder.field(builder.use("ibd"), "build"),
                    builder.record(
                        entry("schema", builder.use("s")),
                        entry("graph", builder.call(builder.field(builder.use("tmd"), "build"), builder.use("m"))),
                    ),
                ),
            ),
            builder.call(builder.module_builder.log(), builder.string(name + ": generated")),
        ]
        top.append(builder.sequence(*blk))
    return top
