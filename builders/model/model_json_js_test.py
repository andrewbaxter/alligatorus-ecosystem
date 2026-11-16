"""model-json-js-test.atz: the shapes model's values written as JSON and read back on the js target
(model-json-js.atz), a js app (tests/model/model-json-js-test.att runs it under node and compares its lines): the
JSON of each value, the JSON of the value read back from it (the same), and the codes of the errors malformed
documents raise; the same cases as model-json-dynamic-test, plus 64-bit integers beyond a double's exact range."""

from .. import target_mb as tm
from ..eco_mb import p
from . import fixture, model_json_dynamic_test, model_json_js, themodel, themodel_js


def module(e):
    mb = e.mb
    blk = [
        e.let("tm", e.import_local("tm", themodel.FILE)),
        e.let("tmj", e.import_local("tmj", themodel_js.FILE)),
        e.let("mj", e.import_local("mj", model_json_js.FILE)),
    ]
    fixture.shapes(e, blk, "tm")
    blk.append(e.let("g", e.call(e.fld(e.v("tmj"), "build"), e.v("m"))))
    blk.append(
        e.let(
            "codec",
            e.call(
                e.fld(e.v("mj"), "build"),
                e.rec(p("graph", e.v("g")), p("options", e.call(e.fld(e.v("mj"), "defaults"), e.tup()))),
            ),
        )
    )
    blk.append(
        e.let(
            "lenient",
            e.call(
                e.fld(e.v("mj"), "build"),
                e.rec(
                    p("graph", e.v("g")),
                    p(
                        "options",
                        e.call(
                            e.fld(e.v("mj"), "options"),
                            e.rec(
                                p("union", e.s("adjacent")),
                                p("tag_key", e.s("kind")),
                                p("value_key", e.s("data")),
                                p("unknown_keys", e.s("ignore")),
                                p("omit_none", e.mb.as_(e.b(False), e.mb.types_bool())),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )

    def field_ref(h, i):
        return e.call_m0(e.call_m(e.call_m0(e.v(h), "fields"), "get", e.int_of(i)), "type")

    def variant(i):
        return e.call_m(e.call_m0(e.v("shape"), "variants"), "get", e.int_of(i))

    hs = ["point", "circle", "polygon", "node", "shape"]
    blk.append(
        e.ret(
            e.rec(
                p("codec", e.v("codec")),
                p("lenient", e.v("lenient")),
                *[p(h, e.v(h)) for h in hs],
                *[p("t_" + h, e.call_m(e.v("g"), "type", e.v(h))) for h in hs],
                p("ctor_circle", e.call_m(e.v("g"), "ctor", variant(0))),
                p("ctor_empty", e.call_m(e.v("g"), "ctor", variant(2))),
                p("points", e.call_m(e.v("g"), "type_of", field_ref("polygon", 0))),
                p("name_opt", e.call_m(e.v("g"), "type_of", field_ref("polygon", 1))),
                p("tags", e.call_m(e.v("g"), "map", field_ref("polygon", 2))),
                p("sizes", e.call_m(e.v("g"), "type_of", field_ref("polygon", 5))),
                p("node_opt", e.call_m(e.v("g"), "type_of", field_ref("node", 1))),
            )
        )
    )
    top = [
        e.let("js", e.import_local("js", themodel_js.JS_FILE)),
        e.let("mj", e.import_local("mj", model_json_js.FILE)),
        e.let("k", e.lower(e.seq(*blk))),
        e.let("m", e.call(e.fld(e.v("js"), "new"), e.tup())),
    ]

    def k(name):
        return e.fld(e.v("k"), name)

    def jsf(name):
        return e.fld(e.v("js"), name)

    def jdef(kind, *fields):
        return e.call(jsf(kind), e.rec(*fields))

    string, number, bigint = jsf("string"), jsf("number"), jsf("bigint")
    top.append(
        e.let(
            "log",
            jdef(
                "global_fn",
                p("name", e.s("console.log")),
                p("ty", jdef("fn", p("params", e.tup(string)), p("ret", jsf("void")))),
            ),
        )
    )
    for name, ty_ in [("name", "name_opt"), ("node", "node_opt")]:
        for v in ["some", "none"]:
            top.append(e.let(name + "_" + v, jdef("variant", p("ty", k(ty_)), p("key", e.s(v)))))

    def lo(name):
        return e.lower(e.v(name))

    def lk(name):
        return e.lower(k(name))

    def s_(text):
        return mb.as_(e.s(text), e.lower(string))

    def num(v):
        return mb.as_(e.n(v), e.lower(number))

    def big(v):
        return mb.as_(e.n(v), e.lower(bigint))

    def log(text):
        return e.call(lo("log"), text)

    def write(codec, h, v):
        return e.call(e.lower(e.fld(e.v("mj"), "write")), e.tup(lk(codec), lk(h), v))

    def read(codec, h, text):
        return e.call(e.lower(e.fld(e.v("mj"), "read")), e.tup(lk(codec), lk(h), text))

    err_t = e.lower(e.fld(e.v("mj"), "error", "type"))

    def caught(body_, detail):
        return mb.try_catch_finally(
            body_,
            (
                "__err",
                err_t,
                log(
                    mb.operator_add(s_("error "), e.fld(e.v("__err"), "code"))
                    if not detail
                    else mb.operator_add(
                        mb.operator_add(mb.operator_add(s_("error "), e.fld(e.v("__err"), "code")), s_(": ")),
                        e.fld(e.v("__err"), "detail"),
                    )
                ),
            ),
            None,
        )

    def round_trip(codec, h, value):
        """Logs the value's JSON and the JSON of the value read back from it."""
        return caught(
            e.seq(
                e.let("__j", write(codec, h, value)),
                log(e.v("__j")),
                log(write(codec, h, read(codec, h, e.v("__j")))),
            ),
            True,
        )

    def failing(codec, h, text):
        return caught(
            e.seq(
                e.let("__v", read(codec, h, s_(text))), log(mb.operator_add(s_("read "), write(codec, h, e.v("__v"))))
            ),
            False,
        )

    staged = [
        e.let("pt", mb.as_(e.rec(p("x", num(1.5)), p("y", num(-2))), lk("t_point"))),
        round_trip("codec", "point", e.v("pt")),
        e.let("c", mb.as_(e.rec(p("center", e.v("pt")), p("radius", num(3))), lk("t_circle"))),
        round_trip("codec", "circle", e.v("c")),
        e.let("n2", mb.as_(e.rec(p("value", big(-7)), p("next", e.call(lo("node_none"), e.tup()))), lk("t_node"))),
        e.let("n1", mb.as_(e.rec(p("value", big(1)), p("next", e.call(lo("node_some"), e.v("n2")))), lk("t_node"))),
        round_trip("codec", "node", e.v("n1")),
        round_trip("lenient", "node", e.v("n1")),
        e.let("tags", e.call(e.lower(e.call_m0(k("tags"), "new")), e.tup())),
        e.call(e.fld(e.v("tags"), "set"), e.tup(s_("n"), num(7))),
        e.call(e.fld(e.v("tags"), "set"), e.tup(s_("m"), num(-1))),
        e.let("raw", e.call(e.lower(e.fld(e.v("js"), "uint8array", "new")), num(2))),
        mb.set(e.call(e.fld(e.v("raw"), "at"), num(1)), num(255)),
        e.let(
            "poly",
            mb.as_(
                e.rec(
                    p("points", mb.as_(e.tup(e.v("pt"), e.v("pt")), lk("points"))),
                    p("name", e.call(lo("name_some"), s_('tri "quoted"'))),
                    p("tags", e.v("tags")),
                    p("raw", e.v("raw")),
                    p("flag", mb.as_(e.b(True), e.lower(jsf("bool")))),
                    p("sizes", mb.as_(e.tup(num(1), num(2)), lk("sizes"))),
                    p("extra", mb.as_(e.b(False), e.lower(jsf("bool")))),
                ),
                lk("t_polygon"),
            ),
        ),
        round_trip("codec", "polygon", e.v("poly")),
        e.let("s1", e.call(lk("ctor_circle"), e.v("c"))),
        e.let("s2", e.call(lk("ctor_empty"), e.tup())),
        round_trip("codec", "shape", e.v("s1")),
        round_trip("codec", "shape", e.v("s2")),
        round_trip("lenient", "shape", e.v("s1")),
        round_trip("lenient", "shape", e.v("s2")),
    ]
    bad = model_json_dynamic_test.BAD
    for text in bad:
        staged.append(failing("codec", "point", text))
    staged.append(failing("lenient", "point", bad[1]))
    staged.append(failing("codec", "shape", '{"circle": {"center": {"x": 1, "y": 2}, "radius": 1}, "extra": 1}'))
    staged.append(failing("codec", "shape", '"nothing"'))
    staged.append(failing("codec", "node", '{"value": 99999999999999999999}'))
    staged.append(
        failing(
            "codec", "polygon", '{"points": [], "tags": {}, "raw": [256], "flag": true, "sizes": [], "extra": true}'
        )
    )
    # 64-bit integers exactly (beyond 2^53), and an integer token with a fraction
    staged.append(failing("codec", "node", '{"value": 9223372036854775807}'))
    staged.append(failing("codec", "node", '{"value": -9223372036854775808}'))
    staged.append(failing("codec", "node", '{"value": 9223372036854775808}'))
    staged.append(failing("codec", "node", '{"value": 1.5}'))
    top.append(tm.module_must(e, e.call_m(e.v("m"), "run", e.stage(e.seq(*staged)))))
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
