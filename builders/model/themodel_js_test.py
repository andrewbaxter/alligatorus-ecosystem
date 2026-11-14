"""themodel-js-test.atz: the shapes model's data structures on the js target, a js app (tests/model/themodel-js-test.att
runs it under node and compares its lines): structs as plain js objects (nested, `JSON.stringify` of one, self
referential through options, mutually recursive), an option made with its constructors, a list, a map (`new Map`,
`set`, `get`), bytes (a `Uint8Array`, indexed), 64-bit ints as bigints, and union values made with the graph's
constructors and with `make`, read with `match`."""

from .. import target_mb as tm
from ..eco_mb import p
from . import fixture, themodel, themodel_js


def module(e):
    mb = e.mb
    blk = [
        e.let("tm", e.import_local("tm", themodel.FILE)),
        e.let("tmj", e.import_local("tmj", themodel_js.FILE)),
    ]
    fixture.shapes(e, blk, "tm")
    blk.append(e.let("g", e.call(e.fld(e.v("tmj"), "build"), e.v("m"))))

    def gtype(h):
        return e.call_m(e.v("g"), "type", e.v(h))

    def variant(i):
        return e.call_m(e.call_m0(e.v("shape"), "variants"), "get", e.int_of(i))

    def field_ref(h, i):
        return e.call_m0(e.call_m(e.call_m0(e.v(h), "fields"), "get", e.int_of(i)), "type")

    blk.append(
        e.ret(
            e.rec(
                p("g", e.v("g")),
                p("point", gtype("point")),
                p("circle", gtype("circle")),
                p("polygon", gtype("polygon")),
                p("node", gtype("node")),
                p("a", gtype("a_")),
                p("b", gtype("b_")),
                p("v_circle", variant(0)),
                p("v_empty", variant(2)),
                p("v_poly", variant(1)),
                p("ctor_circle", e.call_m(e.v("g"), "ctor", variant(0))),
                p("ctor_empty", e.call_m(e.v("g"), "ctor", variant(2))),
                p("points", e.call_m(e.v("g"), "type_of", field_ref("polygon", 0))),
                p("name_opt", e.call_m(e.v("g"), "type_of", field_ref("polygon", 1))),
                p("tags", e.call_m(e.v("g"), "map", field_ref("polygon", 2))),
                p("sizes", e.call_m(e.v("g"), "type_of", field_ref("polygon", 5))),
                p("node_opt", e.call_m(e.v("g"), "type_of", field_ref("node", 1))),
                p("a_opt", e.call_m(e.v("g"), "type_of", field_ref("b_", 0))),
                p("b_opt", e.call_m(e.v("g"), "type_of", field_ref("a_", 0))),
            )
        )
    )
    top = [
        e.let("js", e.import_local("js", themodel_js.JS_FILE)),
        e.let("tmj", e.import_local("tmj", themodel_js.FILE)),
        e.let("k", e.lower(e.seq(*blk))),
        e.let("m", e.call(e.fld(e.v("js"), "new"), e.tup())),
    ]

    def k(name):
        return e.fld(e.v("k"), name)

    def jsf(name):
        return e.fld(e.v("js"), name)

    def jdef(kind, *fields):
        return e.call(jsf(kind), e.rec(*fields))

    number, string, bigint = jsf("number"), jsf("string"), jsf("bigint")

    def fn_t(params, ret):
        return jdef("fn", p("params", e.tup(*params)), p("ret", ret))

    for name, js_name, ty_ in [
        ("log", "console.log", fn_t([string], jsf("void"))),
        ("str", "String", fn_t([number], string)),
        ("str_big", "String", fn_t([bigint], string)),
        ("json_point", "JSON.stringify", fn_t([k("point")], string)),
    ]:
        top.append(e.let(name, jdef("global_fn", p("name", e.s(js_name)), p("ty", ty_))))
    # the options' constructors
    for name, ty_ in [("name", "name_opt"), ("node", "node_opt"), ("a", "a_opt"), ("b", "b_opt")]:
        for v in ["some", "none"]:
            top.append(e.let(name + "_" + v, jdef("variant", p("ty", k(ty_)), p("key", e.s(v)))))

    def lo(name):
        return e.lower(e.v(name))

    def log(text):
        return e.call(lo("log"), text)

    def num(v):
        return mb.as_(e.n(v), e.lower(number))

    def s_(text):
        return mb.as_(e.s(text), e.lower(string))

    def cat(*parts):
        out = parts[0]
        for part in parts[1:]:
            out = mb.operator_add(out, part)
        return out

    def str_n(x):
        return e.call(lo("str"), x)

    def make(variant_, payload):
        return e.call(e.lower(e.fld(e.v("tmj"), "make")), e.tup(e.lower(k("g")), e.lower(k(variant_)), payload))

    def lk(name):
        return e.lower(k(name))

    def shape_text(x):
        return e.match_of(
            x,
            "pl",
            None,
            p("circle", log(cat(s_("circle "), str_n(e.fld(e.v("pl"), "radius"))))),
            p("poly", log(cat(s_("poly "), str_n(e.fld(e.v("pl"), "points", "length"))))),
            p("empty", log(s_("empty"))),
        )

    staged = e.seq(
        e.let("pt", mb.as_(e.rec(p("x", num(1.5)), p("y", num(2.5))), lk("point"))),
        log(str_n(mb.operator_add(e.fld(e.v("pt"), "x"), e.fld(e.v("pt"), "y")))),
        log(e.call(lo("json_point"), e.v("pt"))),
        e.let("c", mb.as_(e.rec(p("center", e.v("pt")), p("radius", num(3))), lk("circle"))),
        mb.set(e.fld(e.v("c"), "radius"), num(4)),
        log(str_n(mb.operator_mul(e.fld(e.v("c"), "center", "y"), e.fld(e.v("c"), "radius")))),
        e.let(
            "n2",
            mb.as_(
                e.rec(p("value", mb.as_(e.n(2), e.lower(bigint))), p("next", e.call(lo("node_none"), e.tup()))),
                lk("node"),
            ),
        ),
        e.let(
            "n1",
            mb.as_(
                e.rec(p("value", mb.as_(e.n(1), e.lower(bigint))), p("next", e.call(lo("node_some"), e.v("n2")))),
                lk("node"),
            ),
        ),
        log(
            e.call(
                lo("str_big"),
                mb.operator_add(
                    e.fld(e.v("n1"), "value"),
                    e.match_of(
                        e.fld(e.v("n1"), "next"),
                        "nx",
                        None,
                        p("some", e.fld(e.v("nx"), "value")),
                        p("none", mb.as_(e.n(0), e.lower(bigint))),
                    ),
                ),
            )
        ),
        e.let("b", mb.as_(e.rec(p("a", e.call(lo("a_none"), e.tup()))), lk("b"))),
        e.let("a", mb.as_(e.rec(p("b", e.call(lo("b_some"), e.v("b")))), lk("a"))),
        e.match_of(
            e.fld(e.v("a"), "b"),
            "bb",
            None,
            p(
                "some",
                e.match_of(
                    e.fld(e.v("bb"), "a"),
                    "aa",
                    None,
                    p("some", log(s_("a.b.a"))),
                    p("none", log(s_("a.b"))),
                ),
            ),
            p("none", log(s_("a"))),
        ),
        e.let("tags", e.call(e.lower(e.call_m0(k("tags"), "new")), e.tup())),
        e.call(e.fld(e.v("tags"), "set"), e.tup(s_("n"), num(7))),
        e.let("raw", e.call(e.lower(e.fld(e.v("js"), "uint8array", "new")), num(2))),
        mb.set(e.call(e.fld(e.v("raw"), "at"), num(1)), num(255)),
        e.let(
            "poly",
            mb.as_(
                e.rec(
                    p("points", mb.as_(e.tup(e.v("pt"), e.v("pt")), lk("points"))),
                    p("name", e.call(lo("name_some"), s_("tri"))),
                    p("tags", e.v("tags")),
                    p("raw", e.v("raw")),
                    p("flag", mb.as_(e.b(True), e.lower(jsf("bool")))),
                    p("sizes", mb.as_(e.tup(num(1), num(2)), lk("sizes"))),
                    p("extra", mb.as_(e.b(False), e.lower(jsf("bool")))),
                ),
                lk("polygon"),
            ),
        ),
        log(
            cat(
                str_n(e.fld(e.v("poly"), "points", "length")),
                s_(" "),
                e.match_of(e.fld(e.v("poly"), "name"), "nm", None, p("some", e.v("nm")), p("none", s_("-"))),
                s_(" "),
                e.match_of(
                    e.call(e.fld(e.v("poly"), "tags", "get"), s_("n")),
                    "tg",
                    None,
                    p("some", str_n(e.v("tg"))),
                    p("none", s_("missing")),
                ),
                s_(" "),
                str_n(e.call(e.fld(e.v("poly"), "sizes", "at"), num(1))),
                s_(" "),
                str_n(e.call(e.fld(e.v("poly"), "raw", "at"), num(1))),
                s_(" "),
                str_n(e.fld(e.v("poly"), "raw", "length")),
            )
        ),
        e.let("s1", e.call(lk("ctor_circle"), e.v("c"))),
        e.let("s2", e.call(lk("ctor_empty"), e.tup())),
        e.let("s3", make("v_poly", e.v("poly"))),
        shape_text(e.v("s1")),
        shape_text(e.v("s2")),
        shape_text(e.v("s3")),
    )
    top.append(tm.module_must(e, e.call_m(e.v("m"), "run", e.stage(staged))))
    top.append(e.let("out", tm.module_must(e, e.call_m(e.v("m"), "render", e.rec(p("frames", e.s("frames.json")))))))
    top.append(
        e.ret(
            e.call(
                mb.builtin("app"),
                e.rec(
                    p("executor", e.opt_some(mb.types_string(), e.s("node"))),
                    p("bytes", e.call(mb.eval_str_utf8(), e.fld(e.v("out"), "js"))),
                ),
            )
        )
    )
    return top
