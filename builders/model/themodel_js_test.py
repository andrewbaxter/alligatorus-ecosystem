"""themodel_js_test.atz: the shapes model's data structures on the js target, a js app (tests/model/themodel_js_test.att
runs it under node and compares its lines): structs as plain js objects (nested, `JSON.stringify` of one, self
referential through options, mutually recursive), an option made with its constructors, a list, a map (`new Map`,
`set`, `get`), bytes (a `Uint8Array`, indexed), 64-bit ints as bigints, and union values made with the graph's
constructors and with `make`, read with `match`."""

from .. import target_builder
from ..source_builder import entry
from . import fixture, themodel, themodel_js


def module(builder):
    module_builder = builder.module_builder
    block = [
        builder.let("themodel", builder.import_local("themodel", themodel.FILE)),
        builder.let("themodel_js", builder.import_local("themodel_js", themodel_js.FILE)),
    ]
    fixture.shapes(builder, block, "themodel")
    block.append(
        builder.let("graph", builder.call(builder.field(builder.use("themodel_js"), "build"), builder.use("m")))
    )

    def graph_type(handle_name):
        return builder.call_method(builder.use("graph"), "type", builder.use(handle_name))

    def variant(i):
        return builder.call_method(
            builder.call_method_no_argument(builder.use("shape"), "variants"), "get", builder.int_of(i)
        )

    def field_ref(handle_name, i):
        return builder.call_method_no_argument(
            builder.call_method(
                builder.call_method_no_argument(builder.use(handle_name), "fields"), "get", builder.int_of(i)
            ),
            "type",
        )

    block.append(
        builder.return_(
            builder.record(
                entry("graph", builder.use("graph")),
                entry("point", graph_type("point")),
                entry("circle", graph_type("circle")),
                entry("polygon", graph_type("polygon")),
                entry("node", graph_type("node")),
                entry("a_type", graph_type("a_")),
                entry("b_type", graph_type("b_")),
                entry("variant_circle", variant(0)),
                entry("variant_empty", variant(2)),
                entry("variant_poly", variant(1)),
                entry("constructor_circle", builder.call_method(builder.use("graph"), "constructor", variant(0))),
                entry("constructor_empty", builder.call_method(builder.use("graph"), "constructor", variant(2))),
                entry("points", builder.call_method(builder.use("graph"), "type_of", field_ref("polygon", 0))),
                entry("name_option", builder.call_method(builder.use("graph"), "type_of", field_ref("polygon", 1))),
                entry("tags", builder.call_method(builder.use("graph"), "map", field_ref("polygon", 2))),
                entry("sizes", builder.call_method(builder.use("graph"), "type_of", field_ref("polygon", 5))),
                entry("node_option", builder.call_method(builder.use("graph"), "type_of", field_ref("node", 1))),
                entry("a_option", builder.call_method(builder.use("graph"), "type_of", field_ref("b_", 0))),
                entry("b_option", builder.call_method(builder.use("graph"), "type_of", field_ref("a_", 0))),
            )
        )
    )
    top = [
        builder.let("js", builder.import_local("js", themodel_js.JS_FILE)),
        builder.let("themodel_js", builder.import_local("themodel_js", themodel_js.FILE)),
        builder.let("constants", builder.lower(builder.sequence(*block))),
        builder.let("js_module", builder.call(builder.field(builder.use("js"), "new"), builder.tuple())),
    ]

    def constant(name):
        return builder.field(builder.use("constants"), name)

    def js_field(name):
        return builder.field(builder.use("js"), name)

    def js_definition(kind, *fields):
        return builder.call(js_field(kind), builder.record(*fields))

    number, string, bigint = js_field("number"), js_field("string"), js_field("bigint")

    def js_function_type(parameters, result):
        return js_definition("function", entry("parameters", builder.tuple(*parameters)), entry("return_type", result))

    for name, js_name, type_ in [
        ("log", "console.log", js_function_type([string], js_field("void"))),
        ("number_to_string", "String", js_function_type([number], string)),
        ("bigint_to_string", "String", js_function_type([bigint], string)),
        ("json_point", "JSON.stringify", js_function_type([constant("point")], string)),
    ]:
        top.append(
            builder.let(
                name, js_definition("global_function", entry("name", builder.string(js_name)), entry("type", type_))
            )
        )
    # the options' constructors
    for name, type_ in [("name", "name_option"), ("node", "node_option"), ("a", "a_option"), ("b", "b_option")]:
        for tag in ["some", "none"]:
            top.append(
                builder.let(
                    name + "_" + tag,
                    js_definition("variant", entry("type", constant(type_)), entry("key", builder.string(tag))),
                )
            )

    def lower_use(name):
        return builder.lower(builder.use(name))

    def log(text):
        return builder.call(lower_use("log"), text)

    def number_value(value):
        return module_builder.as_(builder.number(value), builder.lower(number))

    def string_value(text):
        return module_builder.as_(builder.string(text), builder.lower(string))

    def concatenate(*parts):
        out = parts[0]
        for part in parts[1:]:
            out = module_builder.operator_add(out, part)
        return out

    def number_string(value):
        return builder.call(lower_use("number_to_string"), value)

    def make(variant_name, payload):
        return builder.call(
            builder.lower(builder.field(builder.use("themodel_js"), "make")),
            builder.tuple(builder.lower(constant("graph")), builder.lower(constant(variant_name)), payload),
        )

    def lowered_constant(name):
        return builder.lower(constant(name))

    def shape_text(value):
        return builder.match_of(
            value,
            "payload",
            None,
            entry(
                "circle",
                log(
                    concatenate(string_value("circle "), number_string(builder.field(builder.use("payload"), "radius")))
                ),
            ),
            entry(
                "poly",
                log(
                    concatenate(
                        string_value("poly "), number_string(builder.field(builder.use("payload"), "points", "length"))
                    )
                ),
            ),
            entry("empty", log(string_value("empty"))),
        )

    staged = builder.sequence(
        builder.let(
            "point_value",
            module_builder.as_(
                builder.record(entry("x", number_value(1.5)), entry("y", number_value(2.5))), lowered_constant("point")
            ),
        ),
        log(
            number_string(
                module_builder.operator_add(
                    builder.field(builder.use("point_value"), "x"), builder.field(builder.use("point_value"), "y")
                )
            )
        ),
        log(builder.call(lower_use("json_point"), builder.use("point_value"))),
        builder.let(
            "circle_value",
            module_builder.as_(
                builder.record(entry("center", builder.use("point_value")), entry("radius", number_value(3))),
                lowered_constant("circle"),
            ),
        ),
        module_builder.set(builder.field(builder.use("circle_value"), "radius"), number_value(4)),
        log(
            number_string(
                module_builder.operator_mul(
                    builder.field(builder.use("circle_value"), "center", "y"),
                    builder.field(builder.use("circle_value"), "radius"),
                )
            )
        ),
        builder.let(
            "node_2",
            module_builder.as_(
                builder.record(
                    entry("value", module_builder.as_(builder.number(2), builder.lower(bigint))),
                    entry("next", builder.call(lower_use("node_none"), builder.tuple())),
                ),
                lowered_constant("node"),
            ),
        ),
        builder.let(
            "node_1",
            module_builder.as_(
                builder.record(
                    entry("value", module_builder.as_(builder.number(1), builder.lower(bigint))),
                    entry("next", builder.call(lower_use("node_some"), builder.use("node_2"))),
                ),
                lowered_constant("node"),
            ),
        ),
        log(
            builder.call(
                lower_use("bigint_to_string"),
                module_builder.operator_add(
                    builder.field(builder.use("node_1"), "value"),
                    builder.match_of(
                        builder.field(builder.use("node_1"), "next"),
                        "next_node",
                        None,
                        entry("some", builder.field(builder.use("next_node"), "value")),
                        entry("none", module_builder.as_(builder.number(0), builder.lower(bigint))),
                    ),
                ),
            )
        ),
        builder.let(
            "b_value",
            module_builder.as_(
                builder.record(entry("a", builder.call(lower_use("a_none"), builder.tuple()))),
                lowered_constant("b_type"),
            ),
        ),
        builder.let(
            "a_value",
            module_builder.as_(
                builder.record(entry("b", builder.call(lower_use("b_some"), builder.use("b_value")))),
                lowered_constant("a_type"),
            ),
        ),
        builder.match_of(
            builder.field(builder.use("a_value"), "b"),
            "b_of_a",
            None,
            entry(
                "some",
                builder.match_of(
                    builder.field(builder.use("b_of_a"), "a"),
                    "a_of_b",
                    None,
                    entry("some", log(string_value("a.b.a"))),
                    entry("none", log(string_value("a.b"))),
                ),
            ),
            entry("none", log(string_value("a"))),
        ),
        builder.let(
            "tags",
            builder.call(builder.lower(builder.call_method_no_argument(constant("tags"), "new")), builder.tuple()),
        ),
        builder.call(builder.field(builder.use("tags"), "set"), builder.tuple(string_value("n"), number_value(7))),
        builder.let(
            "raw", builder.call(builder.lower(builder.field(builder.use("js"), "uint8array", "new")), number_value(2))
        ),
        module_builder.set(builder.call(builder.field(builder.use("raw"), "at"), number_value(1)), number_value(255)),
        builder.let(
            "polygon_value",
            module_builder.as_(
                builder.record(
                    entry(
                        "points",
                        module_builder.as_(
                            builder.tuple(builder.use("point_value"), builder.use("point_value")),
                            lowered_constant("points"),
                        ),
                    ),
                    entry("name", builder.call(lower_use("name_some"), string_value("tri"))),
                    entry("tags", builder.use("tags")),
                    entry("raw", builder.use("raw")),
                    entry("flag", module_builder.as_(builder.boolean(True), builder.lower(js_field("bool")))),
                    entry(
                        "sizes",
                        module_builder.as_(builder.tuple(number_value(1), number_value(2)), lowered_constant("sizes")),
                    ),
                    entry("extra", module_builder.as_(builder.boolean(False), builder.lower(js_field("bool")))),
                ),
                lowered_constant("polygon"),
            ),
        ),
        log(
            concatenate(
                number_string(builder.field(builder.use("polygon_value"), "points", "length")),
                string_value(" "),
                builder.match_of(
                    builder.field(builder.use("polygon_value"), "name"),
                    "name_value",
                    None,
                    entry("some", builder.use("name_value")),
                    entry("none", string_value("-")),
                ),
                string_value(" "),
                builder.match_of(
                    builder.call(builder.field(builder.use("polygon_value"), "tags", "get"), string_value("n")),
                    "tag_value",
                    None,
                    entry("some", number_string(builder.use("tag_value"))),
                    entry("none", string_value("missing")),
                ),
                string_value(" "),
                number_string(
                    builder.call(builder.field(builder.use("polygon_value"), "sizes", "at"), number_value(1))
                ),
                string_value(" "),
                number_string(builder.call(builder.field(builder.use("polygon_value"), "raw", "at"), number_value(1))),
                string_value(" "),
                number_string(builder.field(builder.use("polygon_value"), "raw", "length")),
            )
        ),
        builder.let("shape_1", builder.call(lowered_constant("constructor_circle"), builder.use("circle_value"))),
        builder.let("shape_2", builder.call(lowered_constant("constructor_empty"), builder.tuple())),
        builder.let("shape_3", make("variant_poly", builder.use("polygon_value"))),
        shape_text(builder.use("shape_1")),
        shape_text(builder.use("shape_2")),
        shape_text(builder.use("shape_3")),
    )
    top.append(
        target_builder.module_must(builder, builder.call_method(builder.use("js_module"), "run", builder.stage(staged)))
    )
    top.append(
        builder.let(
            "out",
            target_builder.module_must(
                builder,
                builder.call_method(
                    builder.use("js_module"), "render", builder.record(entry("frames", builder.string("frames.json")))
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
