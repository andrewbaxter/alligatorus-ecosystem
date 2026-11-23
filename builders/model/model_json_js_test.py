"""model-json-js-test.atz: the shapes model's values written as JSON and read back on the js target
(model-json-js.atz), a js app (tests/model/model-json-js-test.att runs it under node and compares its lines): the
JSON of each value, the JSON of the value read back from it (the same), and the codes of the errors malformed
documents raise; the same cases as model-json-dynamic-test, plus 64-bit integers beyond a double's exact range."""

from .. import target_mb as tm
from ..eco_mb import entry
from . import fixture, model_json_dynamic_test, model_json_js, themodel, themodel_js


def module(builder):
    mb = builder.module_builder
    blk = [
        builder.let("tm", builder.import_local("tm", themodel.FILE)),
        builder.let("tmj", builder.import_local("tmj", themodel_js.FILE)),
        builder.let("mj", builder.import_local("mj", model_json_js.FILE)),
    ]
    fixture.shapes(builder, blk, "tm")
    blk.append(builder.let("g", builder.call(builder.field(builder.use("tmj"), "build"), builder.use("m"))))
    blk.append(
        builder.let(
            "codec",
            builder.call(
                builder.field(builder.use("mj"), "build"),
                builder.record(
                    entry("graph", builder.use("g")),
                    entry("options", builder.call(builder.field(builder.use("mj"), "defaults"), builder.tuple())),
                ),
            ),
        )
    )
    blk.append(
        builder.let(
            "lenient",
            builder.call(
                builder.field(builder.use("mj"), "build"),
                builder.record(
                    entry("graph", builder.use("g")),
                    entry(
                        "options",
                        builder.call(
                            builder.field(builder.use("mj"), "options"),
                            builder.record(
                                entry("union", builder.string("adjacent")),
                                entry("tag_key", builder.string("kind")),
                                entry("value_key", builder.string("data")),
                                entry("unknown_keys", builder.string("ignore")),
                                entry(
                                    "omit_none",
                                    builder.module_builder.as_(
                                        builder.boolean(False), builder.module_builder.types_bool()
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )

    def field_ref(h, i):
        return builder.call_method_no_argument(
            builder.call_method(builder.call_method_no_argument(builder.use(h), "fields"), "get", builder.int_of(i)),
            "type",
        )

    def variant(i):
        return builder.call_method(
            builder.call_method_no_argument(builder.use("shape"), "variants"), "get", builder.int_of(i)
        )

    hs = ["point", "circle", "polygon", "node", "shape"]
    blk.append(
        builder.return_(
            builder.record(
                entry("codec", builder.use("codec")),
                entry("lenient", builder.use("lenient")),
                *[entry(h, builder.use(h)) for h in hs],
                *[entry("t_" + h, builder.call_method(builder.use("g"), "type", builder.use(h))) for h in hs],
                entry("ctor_circle", builder.call_method(builder.use("g"), "ctor", variant(0))),
                entry("ctor_empty", builder.call_method(builder.use("g"), "ctor", variant(2))),
                entry("points", builder.call_method(builder.use("g"), "type_of", field_ref("polygon", 0))),
                entry("name_opt", builder.call_method(builder.use("g"), "type_of", field_ref("polygon", 1))),
                entry("tags", builder.call_method(builder.use("g"), "map", field_ref("polygon", 2))),
                entry("sizes", builder.call_method(builder.use("g"), "type_of", field_ref("polygon", 5))),
                entry("node_opt", builder.call_method(builder.use("g"), "type_of", field_ref("node", 1))),
            )
        )
    )
    top = [
        builder.let("js", builder.import_local("js", themodel_js.JS_FILE)),
        builder.let("mj", builder.import_local("mj", model_json_js.FILE)),
        builder.let("k", builder.lower(builder.sequence(*blk))),
        builder.let("m", builder.call(builder.field(builder.use("js"), "new"), builder.tuple())),
    ]

    def k(name):
        return builder.field(builder.use("k"), name)

    def jsf(name):
        return builder.field(builder.use("js"), name)

    def jdef(kind, *fields):
        return builder.call(jsf(kind), builder.record(*fields))

    string, number, bigint = jsf("string"), jsf("number"), jsf("bigint")
    top.append(
        builder.let(
            "log",
            jdef(
                "global_fn",
                entry("name", builder.string("console.log")),
                entry("ty", jdef("fn", entry("params", builder.tuple(string)), entry("ret", jsf("void")))),
            ),
        )
    )
    for name, ty_ in [("name", "name_opt"), ("node", "node_opt")]:
        for v in ["some", "none"]:
            top.append(
                builder.let(name + "_" + v, jdef("variant", entry("ty", k(ty_)), entry("key", builder.string(v))))
            )

    def lo(name):
        return builder.lower(builder.use(name))

    def lk(name):
        return builder.lower(k(name))

    def s_(text):
        return mb.as_(builder.string(text), builder.lower(string))

    def num(v):
        return mb.as_(builder.number(v), builder.lower(number))

    def big(v):
        return mb.as_(builder.number(v), builder.lower(bigint))

    def log(text):
        return builder.call(lo("log"), text)

    def write(codec, h, v):
        return builder.call(
            builder.lower(builder.field(builder.use("mj"), "write")), builder.tuple(lk(codec), lk(h), v)
        )

    def read(codec, h, text):
        return builder.call(
            builder.lower(builder.field(builder.use("mj"), "read")), builder.tuple(lk(codec), lk(h), text)
        )

    err_t = builder.lower(builder.field(builder.use("mj"), "error", "type"))

    def caught(body_, detail):
        return mb.try_catch_finally(
            body_,
            (
                "__err",
                err_t,
                log(
                    mb.operator_add(s_("error "), builder.field(builder.use("__err"), "code"))
                    if not detail
                    else mb.operator_add(
                        mb.operator_add(
                            mb.operator_add(s_("error "), builder.field(builder.use("__err"), "code")), s_(": ")
                        ),
                        builder.field(builder.use("__err"), "detail"),
                    )
                ),
            ),
            None,
        )

    def round_trip(codec, h, value):
        """Logs the value's JSON and the JSON of the value read back from it."""
        return caught(
            builder.sequence(
                builder.let("__j", write(codec, h, value)),
                log(builder.use("__j")),
                log(write(codec, h, read(codec, h, builder.use("__j")))),
            ),
            True,
        )

    def failing(codec, h, text):
        return caught(
            builder.sequence(
                builder.let("__v", read(codec, h, s_(text))),
                log(mb.operator_add(s_("read "), write(codec, h, builder.use("__v")))),
            ),
            False,
        )

    staged = [
        builder.let("pt", mb.as_(builder.record(entry("x", num(1.5)), entry("y", num(-2))), lk("t_point"))),
        round_trip("codec", "point", builder.use("pt")),
        builder.let(
            "c", mb.as_(builder.record(entry("center", builder.use("pt")), entry("radius", num(3))), lk("t_circle"))
        ),
        round_trip("codec", "circle", builder.use("c")),
        builder.let(
            "n2",
            mb.as_(
                builder.record(entry("value", big(-7)), entry("next", builder.call(lo("node_none"), builder.tuple()))),
                lk("t_node"),
            ),
        ),
        builder.let(
            "n1",
            mb.as_(
                builder.record(entry("value", big(1)), entry("next", builder.call(lo("node_some"), builder.use("n2")))),
                lk("t_node"),
            ),
        ),
        round_trip("codec", "node", builder.use("n1")),
        round_trip("lenient", "node", builder.use("n1")),
        builder.let(
            "tags", builder.call(builder.lower(builder.call_method_no_argument(k("tags"), "new")), builder.tuple())
        ),
        builder.call(builder.field(builder.use("tags"), "set"), builder.tuple(s_("n"), num(7))),
        builder.call(builder.field(builder.use("tags"), "set"), builder.tuple(s_("m"), num(-1))),
        builder.let("raw", builder.call(builder.lower(builder.field(builder.use("js"), "uint8array", "new")), num(2))),
        mb.set(builder.call(builder.field(builder.use("raw"), "at"), num(1)), num(255)),
        builder.let(
            "poly",
            mb.as_(
                builder.record(
                    entry("points", mb.as_(builder.tuple(builder.use("pt"), builder.use("pt")), lk("points"))),
                    entry("name", builder.call(lo("name_some"), s_('tri "quoted"'))),
                    entry("tags", builder.use("tags")),
                    entry("raw", builder.use("raw")),
                    entry("flag", mb.as_(builder.boolean(True), builder.lower(jsf("bool")))),
                    entry("sizes", mb.as_(builder.tuple(num(1), num(2)), lk("sizes"))),
                    entry("extra", mb.as_(builder.boolean(False), builder.lower(jsf("bool")))),
                ),
                lk("t_polygon"),
            ),
        ),
        round_trip("codec", "polygon", builder.use("poly")),
        builder.let("s1", builder.call(lk("ctor_circle"), builder.use("c"))),
        builder.let("s2", builder.call(lk("ctor_empty"), builder.tuple())),
        round_trip("codec", "shape", builder.use("s1")),
        round_trip("codec", "shape", builder.use("s2")),
        round_trip("lenient", "shape", builder.use("s1")),
        round_trip("lenient", "shape", builder.use("s2")),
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
    top.append(
        tm.module_must(builder, builder.call_method(builder.use("m"), "run", builder.stage(builder.sequence(*staged))))
    )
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
