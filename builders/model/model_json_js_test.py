"""model-json-js-test.atz: the shapes model's values written as JSON and read back on the js target
(model-json-js.atz), a js app (tests/model/model-json-js-test.att runs it under node and compares its lines): the
JSON of each value, the JSON of the value read back from it (the same), and the codes of the errors malformed
documents raise; the same cases as model-json-dynamic-test, plus 64-bit integers beyond a double's exact range."""

from .. import target_mb
from ..eco_mb import entry
from . import fixture, model_json_dynamic_test, model_json_js, themodel, themodel_js


def module(builder):
    module_builder = builder.module_builder
    block = [
        builder.let("tm", builder.import_local("tm", themodel.FILE)),
        builder.let("tmj", builder.import_local("tmj", themodel_js.FILE)),
        builder.let("mj", builder.import_local("mj", model_json_js.FILE)),
    ]
    fixture.shapes(builder, block, "tm")
    block.append(builder.let("g", builder.call(builder.field(builder.use("tmj"), "build"), builder.use("m"))))
    block.append(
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
    block.append(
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

    def field_ref(handle, i):
        return builder.call_method_no_argument(
            builder.call_method(
                builder.call_method_no_argument(builder.use(handle), "fields"), "get", builder.int_of(i)
            ),
            "type",
        )

    def variant(i):
        return builder.call_method(
            builder.call_method_no_argument(builder.use("shape"), "variants"), "get", builder.int_of(i)
        )

    handles = ["point", "circle", "polygon", "node", "shape"]
    block.append(
        builder.return_(
            builder.record(
                entry("codec", builder.use("codec")),
                entry("lenient", builder.use("lenient")),
                *[entry(handle, builder.use(handle)) for handle in handles],
                *[
                    entry("t_" + handle, builder.call_method(builder.use("g"), "type", builder.use(handle)))
                    for handle in handles
                ],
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
        builder.let("k", builder.lower(builder.sequence(*block))),
        builder.let("m", builder.call(builder.field(builder.use("js"), "new"), builder.tuple())),
    ]

    def constant(name):
        return builder.field(builder.use("k"), name)

    def js_field(name):
        return builder.field(builder.use("js"), name)

    def js_factory(kind, *fields):
        return builder.call(js_field(kind), builder.record(*fields))

    string, number, bigint = js_field("string"), js_field("number"), js_field("bigint")
    top.append(
        builder.let(
            "log",
            js_factory(
                "global_fn",
                entry("name", builder.string("console.log")),
                entry("ty", js_factory("fn", entry("params", builder.tuple(string)), entry("ret", js_field("void")))),
            ),
        )
    )
    for name, type_key in [("name", "name_opt"), ("node", "node_opt")]:
        for variant_tag in ["some", "none"]:
            top.append(
                builder.let(
                    name + "_" + variant_tag,
                    js_factory("variant", entry("ty", constant(type_key)), entry("key", builder.string(variant_tag))),
                )
            )

    def lower_use(name):
        return builder.lower(builder.use(name))

    def lower_constant(name):
        return builder.lower(constant(name))

    def js_string(text):
        return module_builder.as_(builder.string(text), builder.lower(string))

    def js_number(value):
        return module_builder.as_(builder.number(value), builder.lower(number))

    def js_bigint(value):
        return module_builder.as_(builder.number(value), builder.lower(bigint))

    def log(text):
        return builder.call(lower_use("log"), text)

    def write(codec, handle, value):
        return builder.call(
            builder.lower(builder.field(builder.use("mj"), "write")),
            builder.tuple(lower_constant(codec), lower_constant(handle), value),
        )

    def read(codec, handle, text):
        return builder.call(
            builder.lower(builder.field(builder.use("mj"), "read")),
            builder.tuple(lower_constant(codec), lower_constant(handle), text),
        )

    error_type = builder.lower(builder.field(builder.use("mj"), "error", "type"))

    def caught(body_, detail):
        return module_builder.try_catch_finally(
            body_,
            (
                "__err",
                error_type,
                log(
                    module_builder.operator_add(js_string("error "), builder.field(builder.use("__err"), "code"))
                    if not detail
                    else module_builder.operator_add(
                        module_builder.operator_add(
                            module_builder.operator_add(
                                js_string("error "), builder.field(builder.use("__err"), "code")
                            ),
                            js_string(": "),
                        ),
                        builder.field(builder.use("__err"), "detail"),
                    )
                ),
            ),
            None,
        )

    def round_trip(codec, handle, value):
        """Logs the value's JSON and the JSON of the value read back from it."""
        return caught(
            builder.sequence(
                builder.let("__j", write(codec, handle, value)),
                log(builder.use("__j")),
                log(write(codec, handle, read(codec, handle, builder.use("__j")))),
            ),
            True,
        )

    def failing(codec, handle, text):
        return caught(
            builder.sequence(
                builder.let("__v", read(codec, handle, js_string(text))),
                log(module_builder.operator_add(js_string("read "), write(codec, handle, builder.use("__v")))),
            ),
            False,
        )

    staged = [
        builder.let(
            "pt",
            module_builder.as_(
                builder.record(entry("x", js_number(1.5)), entry("y", js_number(-2))), lower_constant("t_point")
            ),
        ),
        round_trip("codec", "point", builder.use("pt")),
        builder.let(
            "c",
            module_builder.as_(
                builder.record(entry("center", builder.use("pt")), entry("radius", js_number(3))),
                lower_constant("t_circle"),
            ),
        ),
        round_trip("codec", "circle", builder.use("c")),
        builder.let(
            "n2",
            module_builder.as_(
                builder.record(
                    entry("value", js_bigint(-7)), entry("next", builder.call(lower_use("node_none"), builder.tuple()))
                ),
                lower_constant("t_node"),
            ),
        ),
        builder.let(
            "n1",
            module_builder.as_(
                builder.record(
                    entry("value", js_bigint(1)), entry("next", builder.call(lower_use("node_some"), builder.use("n2")))
                ),
                lower_constant("t_node"),
            ),
        ),
        round_trip("codec", "node", builder.use("n1")),
        round_trip("lenient", "node", builder.use("n1")),
        builder.let(
            "tags",
            builder.call(builder.lower(builder.call_method_no_argument(constant("tags"), "new")), builder.tuple()),
        ),
        builder.call(builder.field(builder.use("tags"), "set"), builder.tuple(js_string("n"), js_number(7))),
        builder.call(builder.field(builder.use("tags"), "set"), builder.tuple(js_string("m"), js_number(-1))),
        builder.let(
            "raw", builder.call(builder.lower(builder.field(builder.use("js"), "uint8array", "new")), js_number(2))
        ),
        module_builder.set(builder.call(builder.field(builder.use("raw"), "at"), js_number(1)), js_number(255)),
        builder.let(
            "poly",
            module_builder.as_(
                builder.record(
                    entry(
                        "points",
                        module_builder.as_(
                            builder.tuple(builder.use("pt"), builder.use("pt")), lower_constant("points")
                        ),
                    ),
                    entry("name", builder.call(lower_use("name_some"), js_string('tri "quoted"'))),
                    entry("tags", builder.use("tags")),
                    entry("raw", builder.use("raw")),
                    entry("flag", module_builder.as_(builder.boolean(True), builder.lower(js_field("bool")))),
                    entry(
                        "sizes", module_builder.as_(builder.tuple(js_number(1), js_number(2)), lower_constant("sizes"))
                    ),
                    entry("extra", module_builder.as_(builder.boolean(False), builder.lower(js_field("bool")))),
                ),
                lower_constant("t_polygon"),
            ),
        ),
        round_trip("codec", "polygon", builder.use("poly")),
        builder.let("s1", builder.call(lower_constant("ctor_circle"), builder.use("c"))),
        builder.let("s2", builder.call(lower_constant("ctor_empty"), builder.tuple())),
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
        target_mb.module_must(
            builder, builder.call_method(builder.use("m"), "run", builder.stage(builder.sequence(*staged)))
        )
    )
    top.append(
        builder.let(
            "out",
            target_mb.module_must(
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
                module_builder.builtin("app"),
                builder.record(
                    entry("executor", builder.option_some(module_builder.types_string(), builder.string("node"))),
                    entry(
                        "bytes", builder.call(module_builder.eval_str_utf8(), builder.field(builder.use("out"), "js"))
                    ),
                ),
            )
        )
    )
    return top
