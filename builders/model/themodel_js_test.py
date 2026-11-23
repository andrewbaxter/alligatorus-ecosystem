"""themodel-js-test.atz: the shapes model's data structures on the js target, a js app (tests/model/themodel-js-test.att
runs it under node and compares its lines): structs as plain js objects (nested, `JSON.stringify` of one, self
referential through options, mutually recursive), an option made with its constructors, a list, a map (`new Map`,
`set`, `get`), bytes (a `Uint8Array`, indexed), 64-bit ints as bigints, and union values made with the graph's
constructors and with `make`, read with `match`."""

from .. import target_mb as tm
from ..eco_mb import entry
from . import fixture, themodel, themodel_js


def module(builder):
    mb = builder.module_builder
    blk = [
        builder.let("tm", builder.import_local("tm", themodel.FILE)),
        builder.let("tmj", builder.import_local("tmj", themodel_js.FILE)),
    ]
    fixture.shapes(builder, blk, "tm")
    blk.append(builder.let("g", builder.call(builder.field(builder.use("tmj"), "build"), builder.use("m"))))

    def gtype(h):
        return builder.call_method(builder.use("g"), "type", builder.use(h))

    def variant(i):
        return builder.call_method(
            builder.call_method_no_argument(builder.use("shape"), "variants"), "get", builder.int_of(i)
        )

    def field_ref(h, i):
        return builder.call_method_no_argument(
            builder.call_method(builder.call_method_no_argument(builder.use(h), "fields"), "get", builder.int_of(i)),
            "type",
        )

    blk.append(
        builder.return_(
            builder.record(
                entry("g", builder.use("g")),
                entry("point", gtype("point")),
                entry("circle", gtype("circle")),
                entry("polygon", gtype("polygon")),
                entry("node", gtype("node")),
                entry("a", gtype("a_")),
                entry("b", gtype("b_")),
                entry("v_circle", variant(0)),
                entry("v_empty", variant(2)),
                entry("v_poly", variant(1)),
                entry("ctor_circle", builder.call_method(builder.use("g"), "ctor", variant(0))),
                entry("ctor_empty", builder.call_method(builder.use("g"), "ctor", variant(2))),
                entry("points", builder.call_method(builder.use("g"), "type_of", field_ref("polygon", 0))),
                entry("name_opt", builder.call_method(builder.use("g"), "type_of", field_ref("polygon", 1))),
                entry("tags", builder.call_method(builder.use("g"), "map", field_ref("polygon", 2))),
                entry("sizes", builder.call_method(builder.use("g"), "type_of", field_ref("polygon", 5))),
                entry("node_opt", builder.call_method(builder.use("g"), "type_of", field_ref("node", 1))),
                entry("a_opt", builder.call_method(builder.use("g"), "type_of", field_ref("b_", 0))),
                entry("b_opt", builder.call_method(builder.use("g"), "type_of", field_ref("a_", 0))),
            )
        )
    )
    top = [
        builder.let("js", builder.import_local("js", themodel_js.JS_FILE)),
        builder.let("tmj", builder.import_local("tmj", themodel_js.FILE)),
        builder.let("k", builder.lower(builder.sequence(*blk))),
        builder.let("m", builder.call(builder.field(builder.use("js"), "new"), builder.tuple())),
    ]

    def k(name):
        return builder.field(builder.use("k"), name)

    def jsf(name):
        return builder.field(builder.use("js"), name)

    def jdef(kind, *fields):
        return builder.call(jsf(kind), builder.record(*fields))

    number, string, bigint = jsf("number"), jsf("string"), jsf("bigint")

    def fn_t(params, ret):
        return jdef("fn", entry("params", builder.tuple(*params)), entry("ret", ret))

    for name, js_name, ty_ in [
        ("log", "console.log", fn_t([string], jsf("void"))),
        ("str", "String", fn_t([number], string)),
        ("str_big", "String", fn_t([bigint], string)),
        ("json_point", "JSON.stringify", fn_t([k("point")], string)),
    ]:
        top.append(builder.let(name, jdef("global_fn", entry("name", builder.string(js_name)), entry("ty", ty_))))
    # the options' constructors
    for name, ty_ in [("name", "name_opt"), ("node", "node_opt"), ("a", "a_opt"), ("b", "b_opt")]:
        for v in ["some", "none"]:
            top.append(
                builder.let(name + "_" + v, jdef("variant", entry("ty", k(ty_)), entry("key", builder.string(v))))
            )

    def lo(name):
        return builder.lower(builder.use(name))

    def log(text):
        return builder.call(lo("log"), text)

    def num(v):
        return mb.as_(builder.number(v), builder.lower(number))

    def s_(text):
        return mb.as_(builder.string(text), builder.lower(string))

    def cat(*parts):
        out = parts[0]
        for part in parts[1:]:
            out = mb.operator_add(out, part)
        return out

    def str_n(x):
        return builder.call(lo("str"), x)

    def make(variant_, payload):
        return builder.call(
            builder.lower(builder.field(builder.use("tmj"), "make")),
            builder.tuple(builder.lower(k("g")), builder.lower(k(variant_)), payload),
        )

    def lk(name):
        return builder.lower(k(name))

    def shape_text(x):
        return builder.match_of(
            x,
            "pl",
            None,
            entry("circle", log(cat(s_("circle "), str_n(builder.field(builder.use("pl"), "radius"))))),
            entry("poly", log(cat(s_("poly "), str_n(builder.field(builder.use("pl"), "points", "length"))))),
            entry("empty", log(s_("empty"))),
        )

    staged = builder.sequence(
        builder.let("pt", mb.as_(builder.record(entry("x", num(1.5)), entry("y", num(2.5))), lk("point"))),
        log(str_n(mb.operator_add(builder.field(builder.use("pt"), "x"), builder.field(builder.use("pt"), "y")))),
        log(builder.call(lo("json_point"), builder.use("pt"))),
        builder.let(
            "c", mb.as_(builder.record(entry("center", builder.use("pt")), entry("radius", num(3))), lk("circle"))
        ),
        mb.set(builder.field(builder.use("c"), "radius"), num(4)),
        log(
            str_n(
                mb.operator_mul(
                    builder.field(builder.use("c"), "center", "y"), builder.field(builder.use("c"), "radius")
                )
            )
        ),
        builder.let(
            "n2",
            mb.as_(
                builder.record(
                    entry("value", mb.as_(builder.number(2), builder.lower(bigint))),
                    entry("next", builder.call(lo("node_none"), builder.tuple())),
                ),
                lk("node"),
            ),
        ),
        builder.let(
            "n1",
            mb.as_(
                builder.record(
                    entry("value", mb.as_(builder.number(1), builder.lower(bigint))),
                    entry("next", builder.call(lo("node_some"), builder.use("n2"))),
                ),
                lk("node"),
            ),
        ),
        log(
            builder.call(
                lo("str_big"),
                mb.operator_add(
                    builder.field(builder.use("n1"), "value"),
                    builder.match_of(
                        builder.field(builder.use("n1"), "next"),
                        "nx",
                        None,
                        entry("some", builder.field(builder.use("nx"), "value")),
                        entry("none", mb.as_(builder.number(0), builder.lower(bigint))),
                    ),
                ),
            )
        ),
        builder.let("b", mb.as_(builder.record(entry("a", builder.call(lo("a_none"), builder.tuple()))), lk("b"))),
        builder.let("a", mb.as_(builder.record(entry("b", builder.call(lo("b_some"), builder.use("b")))), lk("a"))),
        builder.match_of(
            builder.field(builder.use("a"), "b"),
            "bb",
            None,
            entry(
                "some",
                builder.match_of(
                    builder.field(builder.use("bb"), "a"),
                    "aa",
                    None,
                    entry("some", log(s_("a.b.a"))),
                    entry("none", log(s_("a.b"))),
                ),
            ),
            entry("none", log(s_("a"))),
        ),
        builder.let(
            "tags", builder.call(builder.lower(builder.call_method_no_argument(k("tags"), "new")), builder.tuple())
        ),
        builder.call(builder.field(builder.use("tags"), "set"), builder.tuple(s_("n"), num(7))),
        builder.let("raw", builder.call(builder.lower(builder.field(builder.use("js"), "uint8array", "new")), num(2))),
        mb.set(builder.call(builder.field(builder.use("raw"), "at"), num(1)), num(255)),
        builder.let(
            "poly",
            mb.as_(
                builder.record(
                    entry("points", mb.as_(builder.tuple(builder.use("pt"), builder.use("pt")), lk("points"))),
                    entry("name", builder.call(lo("name_some"), s_("tri"))),
                    entry("tags", builder.use("tags")),
                    entry("raw", builder.use("raw")),
                    entry("flag", mb.as_(builder.boolean(True), builder.lower(jsf("bool")))),
                    entry("sizes", mb.as_(builder.tuple(num(1), num(2)), lk("sizes"))),
                    entry("extra", mb.as_(builder.boolean(False), builder.lower(jsf("bool")))),
                ),
                lk("polygon"),
            ),
        ),
        log(
            cat(
                str_n(builder.field(builder.use("poly"), "points", "length")),
                s_(" "),
                builder.match_of(
                    builder.field(builder.use("poly"), "name"),
                    "nm",
                    None,
                    entry("some", builder.use("nm")),
                    entry("none", s_("-")),
                ),
                s_(" "),
                builder.match_of(
                    builder.call(builder.field(builder.use("poly"), "tags", "get"), s_("n")),
                    "tg",
                    None,
                    entry("some", str_n(builder.use("tg"))),
                    entry("none", s_("missing")),
                ),
                s_(" "),
                str_n(builder.call(builder.field(builder.use("poly"), "sizes", "at"), num(1))),
                s_(" "),
                str_n(builder.call(builder.field(builder.use("poly"), "raw", "at"), num(1))),
                s_(" "),
                str_n(builder.field(builder.use("poly"), "raw", "length")),
            )
        ),
        builder.let("s1", builder.call(lk("ctor_circle"), builder.use("c"))),
        builder.let("s2", builder.call(lk("ctor_empty"), builder.tuple())),
        builder.let("s3", make("v_poly", builder.use("poly"))),
        shape_text(builder.use("s1")),
        shape_text(builder.use("s2")),
        shape_text(builder.use("s3")),
    )
    top.append(tm.module_must(builder, builder.call_method(builder.use("m"), "run", builder.stage(staged))))
    top.append(
        builder.let(
            "out",
            tm.module_must(
                builder,
                builder.call_method(
                    builder.use("m"), "render", builder.record(entry("frames", builder.string("frames.json")))
                ),
            ),
        )
    )
    top.append(
        builder.return_(
            builder.call(
                mb.builtin("app"),
                builder.record(
                    entry("executor", builder.option_some(mb.types_string(), builder.string("node"))),
                    entry("bytes", builder.call(mb.eval_str_utf8(), builder.field(builder.use("out"), "js"))),
                ),
            )
        )
    )
    return top
