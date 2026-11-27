"""model_json_js_test.atz: the shapes model's values written as JSON and read back on the js target
(model_json_js.atz), a js app (tests/model/model_json_js_test.att runs it under node and compares its lines): the
JSON of each value, the JSON of the value read back from it (the same), and the codes of the errors malformed
documents raise; the same cases as model_json_dynamic_test, plus 64-bit integers beyond a double's exact range."""

from .. import target_builder
from ..source_builder import entry
from . import fixture, model_json_dynamic_test, model_json_js, themodel, themodel_js


def module(builder):
    module_builder = builder.module_builder
    block = [
        builder.let("themodel", builder.import_local("themodel", themodel.FILE)),
        builder.let("themodel_js", builder.import_local("themodel_js", themodel_js.FILE)),
        builder.let("model_json", builder.import_local("model_json", model_json_js.FILE)),
    ]
    fixture.shapes(builder, block, "themodel")
    block.append(
        builder.let("graph", builder.call(builder.field(builder.use("themodel_js"), "build"), builder.use("m")))
    )
    block.append(
        builder.let(
            "codec",
            builder.call(
                builder.field(builder.use("model_json"), "build"),
                builder.record(
                    entry("graph", builder.use("graph")),
                    entry(
                        "options", builder.call(builder.field(builder.use("model_json"), "defaults"), builder.tuple())
                    ),
                ),
            ),
        )
    )
    block.append(
        builder.let(
            "lenient",
            builder.call(
                builder.field(builder.use("model_json"), "build"),
                builder.record(
                    entry("graph", builder.use("graph")),
                    entry(
                        "options",
                        builder.call(
                            builder.field(builder.use("model_json"), "options"),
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
                    entry("type_" + handle, builder.call_method(builder.use("graph"), "type", builder.use(handle)))
                    for handle in handles
                ],
                entry("constructor_circle", builder.call_method(builder.use("graph"), "constructor", variant(0))),
                entry("constructor_empty", builder.call_method(builder.use("graph"), "constructor", variant(2))),
                entry("points", builder.call_method(builder.use("graph"), "type_of", field_ref("polygon", 0))),
                entry("name_option", builder.call_method(builder.use("graph"), "type_of", field_ref("polygon", 1))),
                entry("tags", builder.call_method(builder.use("graph"), "map", field_ref("polygon", 2))),
                entry("sizes", builder.call_method(builder.use("graph"), "type_of", field_ref("polygon", 5))),
                entry("node_option", builder.call_method(builder.use("graph"), "type_of", field_ref("node", 1))),
            )
        )
    )
    top = [
        builder.let("js", builder.import_local("js", themodel_js.JS_FILE)),
        builder.let("model_json", builder.import_local("model_json", model_json_js.FILE)),
        builder.let("constant", builder.lower(builder.sequence(*block))),
        builder.let("m", builder.call(builder.field(builder.use("js"), "new"), builder.tuple())),
    ]

    def constant(name):
        return builder.field(builder.use("constant"), name)

    def js_field(name):
        return builder.field(builder.use("js"), name)

    def js_factory(kind, *fields):
        return builder.call(js_field(kind), builder.record(*fields))

    string, number, bigint = js_field("string"), js_field("number"), js_field("bigint")
    top.append(
        builder.let(
            "log",
            js_factory(
                "global_function",
                entry("name", builder.string("console.log")),
                entry(
                    "type",
                    js_factory(
                        "function", entry("parameters", builder.tuple(string)), entry("return_type", js_field("void"))
                    ),
                ),
            ),
        )
    )
    for name, type_key in [("name", "name_option"), ("node", "node_option")]:
        for variant_tag in ["some", "none"]:
            top.append(
                builder.let(
                    name + "_" + variant_tag,
                    js_factory("variant", entry("type", constant(type_key)), entry("key", builder.string(variant_tag))),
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
            builder.lower(builder.field(builder.use("model_json"), "write")),
            builder.tuple(lower_constant(codec), lower_constant(handle), value),
        )

    def read(codec, handle, text):
        return builder.call(
            builder.lower(builder.field(builder.use("model_json"), "read")),
            builder.tuple(lower_constant(codec), lower_constant(handle), text),
        )

    error_type = builder.lower(builder.field(builder.use("model_json"), "error", "type"))

    # report_error(error), report_error_detail(error): a catch arm's log of "error " and the error's code (and
    # detail)
    for name, parts in [("report_error", ["code"]), ("report_error_detail", ["code", "detail"])]:
        text = module_builder.operator_add(js_string("error "), builder.field(builder.use("error"), parts[0]))
        for part in parts[1:]:
            text = module_builder.operator_add(
                module_builder.operator_add(text, js_string(": ")), builder.field(builder.use("error"), part)
            )
        top.append(
            builder.let(
                name,
                js_factory(
                    "function_declare",
                    entry("name", builder.string(name)),
                    entry("parameters", builder.tuple(builder.string("error"))),
                    entry(
                        "type",
                        js_factory(
                            "function",
                            entry(
                                "parameters", builder.tuple(builder.field(builder.use("model_json"), "error", "type"))
                            ),
                            entry("return_type", js_field("void")),
                        ),
                    ),
                ),
            )
        )
        top.append(
            builder.let(
                name,
                js_factory(
                    "function_implementation",
                    entry("dependency", builder.use(name)),
                    entry("body", builder.stage(log(text))),
                ),
            )
        )

    def caught(body_, detail):
        return module_builder.try_catch_finally(
            body_,
            (
                "__error",
                error_type,
                builder.call(lower_use("report_error_detail" if detail else "report_error"), builder.use("__error")),
            ),
            None,
        )

    def round_trip(codec, handle, value):
        """Logs the value's JSON and the JSON of the value read back from it."""
        return caught(
            builder.sequence(
                builder.let("__json", write(codec, handle, value)),
                log(builder.use("__json")),
                log(write(codec, handle, read(codec, handle, builder.use("__json")))),
            ),
            True,
        )

    def failing(codec, handle, text):
        return caught(
            builder.sequence(
                builder.let("__value", read(codec, handle, js_string(text))),
                log(module_builder.operator_add(js_string("read "), write(codec, handle, builder.use("__value")))),
            ),
            False,
        )

    staged = [
        builder.let(
            "point_value",
            module_builder.as_(
                builder.record(entry("x", js_number(1.5)), entry("y", js_number(-2))), lower_constant("type_point")
            ),
        ),
        round_trip("codec", "point", builder.use("point_value")),
        builder.let(
            "circle_value",
            module_builder.as_(
                builder.record(entry("center", builder.use("point_value")), entry("radius", js_number(3))),
                lower_constant("type_circle"),
            ),
        ),
        round_trip("codec", "circle", builder.use("circle_value")),
        builder.let(
            "node_2",
            module_builder.as_(
                builder.record(
                    entry("value", js_bigint(-7)), entry("next", builder.call(lower_use("node_none"), builder.tuple()))
                ),
                lower_constant("type_node"),
            ),
        ),
        builder.let(
            "node_1",
            module_builder.as_(
                builder.record(
                    entry("value", js_bigint(1)),
                    entry("next", builder.call(lower_use("node_some"), builder.use("node_2"))),
                ),
                lower_constant("type_node"),
            ),
        ),
        round_trip("codec", "node", builder.use("node_1")),
        round_trip("lenient", "node", builder.use("node_1")),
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
            "polygon_value",
            module_builder.as_(
                builder.record(
                    entry(
                        "points",
                        module_builder.as_(
                            builder.tuple(builder.use("point_value"), builder.use("point_value")),
                            lower_constant("points"),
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
                lower_constant("type_polygon"),
            ),
        ),
        round_trip("codec", "polygon", builder.use("polygon_value")),
        builder.let("shape_1", builder.call(lower_constant("constructor_circle"), builder.use("circle_value"))),
        builder.let("shape_2", builder.call(lower_constant("constructor_empty"), builder.tuple())),
        round_trip("codec", "shape", builder.use("shape_1")),
        round_trip("codec", "shape", builder.use("shape_2")),
        round_trip("lenient", "shape", builder.use("shape_1")),
        round_trip("lenient", "shape", builder.use("shape_2")),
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
        target_builder.module_must(
            builder, builder.call_method(builder.use("m"), "run", builder.stage(builder.sequence(*staged)))
        )
    )
    top.append(
        builder.let(
            "out",
            target_builder.module_must(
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
