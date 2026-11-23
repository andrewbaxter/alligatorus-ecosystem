"""themodel-js-test.atz: the shapes model's data structures on the js target, a js app (tests/model/themodel-js-test.att
runs it under node and compares its lines): structs as plain js objects (nested, `JSON.stringify` of one, self
referential through options, mutually recursive), an option made with its constructors, a list, a map (`new Map`,
`set`, `get`), bytes (a `Uint8Array`, indexed), 64-bit ints as bigints, and union values made with the graph's
constructors and with `make`, read with `match`."""

from .. import target_mb
from ..eco_mb import entry
from . import fixture, themodel, themodel_js


def module(builder):
    module_builder = builder.module_builder
    block = [
        builder.let("tm", builder.import_local("tm", themodel.FILE)),
        builder.let("tmj", builder.import_local("tmj", themodel_js.FILE)),
    ]
    fixture.shapes(builder, block, "tm")
    block.append(builder.let("g", builder.call(builder.field(builder.use("tmj"), "build"), builder.use("m"))))

    def graph_type(handle_name):
        return builder.call_method(builder.use("g"), "type", builder.use(handle_name))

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
                entry("g", builder.use("g")),
                entry("point", graph_type("point")),
                entry("circle", graph_type("circle")),
                entry("polygon", graph_type("polygon")),
                entry("node", graph_type("node")),
                entry("a", graph_type("a_")),
                entry("b", graph_type("b_")),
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
        builder.let("k", builder.lower(builder.sequence(*block))),
        builder.let("m", builder.call(builder.field(builder.use("js"), "new"), builder.tuple())),
    ]

    def constant(name):
        return builder.field(builder.use("k"), name)

    def js_field(name):
        return builder.field(builder.use("js"), name)

    def js_definition(kind, *fields):
        return builder.call(js_field(kind), builder.record(*fields))

    number, string, bigint = js_field("number"), js_field("string"), js_field("bigint")

    def js_function_type(parameters, result):
        return js_definition("fn", entry("params", builder.tuple(*parameters)), entry("ret", result))

    for name, js_name, type_ in [
        ("log", "console.log", js_function_type([string], js_field("void"))),
        ("str", "String", js_function_type([number], string)),
        ("str_big", "String", js_function_type([bigint], string)),
        ("json_point", "JSON.stringify", js_function_type([constant("point")], string)),
    ]:
        top.append(
            builder.let(name, js_definition("global_fn", entry("name", builder.string(js_name)), entry("ty", type_)))
        )
    # the options' constructors
    for name, type_ in [("name", "name_opt"), ("node", "node_opt"), ("a", "a_opt"), ("b", "b_opt")]:
        for tag in ["some", "none"]:
            top.append(
                builder.let(
                    name + "_" + tag,
                    js_definition("variant", entry("ty", constant(type_)), entry("key", builder.string(tag))),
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
        return builder.call(lower_use("str"), value)

    def make(variant_name, payload):
        return builder.call(
            builder.lower(builder.field(builder.use("tmj"), "make")),
            builder.tuple(builder.lower(constant("g")), builder.lower(constant(variant_name)), payload),
        )

    def lowered_constant(name):
        return builder.lower(constant(name))

    def shape_text(value):
        return builder.match_of(
            value,
            "pl",
            None,
            entry(
                "circle",
                log(concatenate(string_value("circle "), number_string(builder.field(builder.use("pl"), "radius")))),
            ),
            entry(
                "poly",
                log(
                    concatenate(
                        string_value("poly "), number_string(builder.field(builder.use("pl"), "points", "length"))
                    )
                ),
            ),
            entry("empty", log(string_value("empty"))),
        )

    staged = builder.sequence(
        builder.let(
            "pt",
            module_builder.as_(
                builder.record(entry("x", number_value(1.5)), entry("y", number_value(2.5))), lowered_constant("point")
            ),
        ),
        log(
            number_string(
                module_builder.operator_add(
                    builder.field(builder.use("pt"), "x"), builder.field(builder.use("pt"), "y")
                )
            )
        ),
        log(builder.call(lower_use("json_point"), builder.use("pt"))),
        builder.let(
            "c",
            module_builder.as_(
                builder.record(entry("center", builder.use("pt")), entry("radius", number_value(3))),
                lowered_constant("circle"),
            ),
        ),
        module_builder.set(builder.field(builder.use("c"), "radius"), number_value(4)),
        log(
            number_string(
                module_builder.operator_mul(
                    builder.field(builder.use("c"), "center", "y"), builder.field(builder.use("c"), "radius")
                )
            )
        ),
        builder.let(
            "n2",
            module_builder.as_(
                builder.record(
                    entry("value", module_builder.as_(builder.number(2), builder.lower(bigint))),
                    entry("next", builder.call(lower_use("node_none"), builder.tuple())),
                ),
                lowered_constant("node"),
            ),
        ),
        builder.let(
            "n1",
            module_builder.as_(
                builder.record(
                    entry("value", module_builder.as_(builder.number(1), builder.lower(bigint))),
                    entry("next", builder.call(lower_use("node_some"), builder.use("n2"))),
                ),
                lowered_constant("node"),
            ),
        ),
        log(
            builder.call(
                lower_use("str_big"),
                module_builder.operator_add(
                    builder.field(builder.use("n1"), "value"),
                    builder.match_of(
                        builder.field(builder.use("n1"), "next"),
                        "nx",
                        None,
                        entry("some", builder.field(builder.use("nx"), "value")),
                        entry("none", module_builder.as_(builder.number(0), builder.lower(bigint))),
                    ),
                ),
            )
        ),
        builder.let(
            "b",
            module_builder.as_(
                builder.record(entry("a", builder.call(lower_use("a_none"), builder.tuple()))), lowered_constant("b")
            ),
        ),
        builder.let(
            "a",
            module_builder.as_(
                builder.record(entry("b", builder.call(lower_use("b_some"), builder.use("b")))), lowered_constant("a")
            ),
        ),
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
            "poly",
            module_builder.as_(
                builder.record(
                    entry(
                        "points",
                        module_builder.as_(
                            builder.tuple(builder.use("pt"), builder.use("pt")), lowered_constant("points")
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
                number_string(builder.field(builder.use("poly"), "points", "length")),
                string_value(" "),
                builder.match_of(
                    builder.field(builder.use("poly"), "name"),
                    "nm",
                    None,
                    entry("some", builder.use("nm")),
                    entry("none", string_value("-")),
                ),
                string_value(" "),
                builder.match_of(
                    builder.call(builder.field(builder.use("poly"), "tags", "get"), string_value("n")),
                    "tg",
                    None,
                    entry("some", number_string(builder.use("tg"))),
                    entry("none", string_value("missing")),
                ),
                string_value(" "),
                number_string(builder.call(builder.field(builder.use("poly"), "sizes", "at"), number_value(1))),
                string_value(" "),
                number_string(builder.call(builder.field(builder.use("poly"), "raw", "at"), number_value(1))),
                string_value(" "),
                number_string(builder.field(builder.use("poly"), "raw", "length")),
            )
        ),
        builder.let("s1", builder.call(lowered_constant("ctor_circle"), builder.use("c"))),
        builder.let("s2", builder.call(lowered_constant("ctor_empty"), builder.tuple())),
        builder.let("s3", make("v_poly", builder.use("poly"))),
        shape_text(builder.use("s1")),
        shape_text(builder.use("s2")),
        shape_text(builder.use("s3")),
    )
    top.append(target_mb.module_must(builder, builder.call_method(builder.use("m"), "run", builder.stage(staged))))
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
