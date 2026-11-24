"""js-data-test.atz: a js app dir exercising the typed js target's data types (tests/javascript/js-data-test.att runs it
under node and compares its lines): an array from a tuple literal (`push`, `length`, `foreach`, elements read and set),
a declared object type referring to itself through a `Point | null` union field, record literals as objects, `match` on
unions, js's `Map` declared as an object type with a constructor and methods (`get` gives `number | undefined`), a
`Uint8Array` declared as an indexed object (`js.index`: `bytes.at(i)` reads and sets `bytes[i]`), and a declared tagged
union containing itself through an array (`js.tagged_declare` then `js.tagged_implementation`), read with `match`.
"""

from .. import target_builder


def _bytes_type(builder):
    return builder.call(builder.module_builder.types_array(), builder.module_builder.types_byte())


def _utf8(builder, text):
    return builder.call(builder.module_builder.eval_str_utf8(), text)


def _js_field(builder, name):
    return builder.field(builder.use("js"), name)


def _js_define(builder, kind, *fields):
    return builder.call(_js_field(builder, kind), builder.record(*fields))


def _function_type(builder, parameters, return_type):
    return _js_define(
        builder,
        "function",
        builder.entry("parameters", builder.tuple(*parameters)),
        builder.entry("return_type", return_type),
    )


def _log(builder, label, text):
    return builder.call(
        builder.lower(builder.use("log")),
        builder.module_builder.operator_add(
            builder.module_builder.as_(builder.string(label + " "), builder.lower(_js_field(builder, "string"))), text
        ),
    )


def _to_string(builder, value):
    return builder.call(builder.lower(builder.use("to_string")), value)


def module(builder):
    top = []
    top.append(builder.let("js", builder.import_local("js", "js-es2020.atz")))
    top.append(builder.let("js_module", builder.call(_js_field(builder, "new"), builder.tuple())))
    number, string = _js_field(builder, "number"), _js_field(builder, "string")
    top.append(builder.let("numbers", _js_define(builder, "array", builder.entry("element", number))))
    top.append(builder.let("point", _js_define(builder, "object", builder.entry("name", builder.string("Point")))))
    top.append(
        builder.let(
            "next_type",
            _js_define(
                builder,
                "union",
                builder.entry("point", builder.use("point")),
                builder.entry("none", _js_field(builder, "null")),
            ),
        )
    )
    top.append(
        _js_define(
            builder,
            "members",
            builder.entry("object", builder.use("point")),
            builder.entry(
                "fields",
                builder.record(
                    builder.entry("x", number),
                    builder.entry("y", number),
                    builder.entry("next", builder.use("next_type")),
                ),
            ),
            builder.entry("methods", builder.record()),
        )
    )
    top.append(builder.let("map_type", _js_define(builder, "object", builder.entry("name", builder.string("Map")))))
    top.append(
        builder.let(
            "get_result_type",
            _js_define(
                builder,
                "union",
                builder.entry("number", number),
                builder.entry("missing", _js_field(builder, "undefined")),
            ),
        )
    )
    top.append(
        _js_define(
            builder,
            "members",
            builder.entry("object", builder.use("map_type")),
            builder.entry("fields", builder.record(builder.entry("size", number))),
            builder.entry(
                "methods",
                builder.record(
                    builder.entry("set", _function_type(builder, [string, number], builder.use("map_type"))),
                    builder.entry("get", _function_type(builder, [string], builder.use("get_result_type"))),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "uint8_array_type", _js_define(builder, "object", builder.entry("name", builder.string("Uint8Array")))
        )
    )
    top.append(
        _js_define(
            builder,
            "members",
            builder.entry("object", builder.use("uint8_array_type")),
            builder.entry("fields", builder.record(builder.entry("length", number))),
            builder.entry("methods", builder.record()),
        )
    )
    top.append(
        _js_define(
            builder, "index", builder.entry("object", builder.use("uint8_array_type")), builder.entry("element", number)
        )
    )
    top.append(
        builder.let(
            "expression_type", _js_define(builder, "tagged_declare", builder.entry("name", builder.string("Expr")))
        )
    )
    top.append(
        _js_define(
            builder,
            "tagged_implementation",
            builder.entry("type", builder.use("expression_type")),
            builder.entry(
                "variants",
                builder.record(
                    builder.entry("literal", number),
                    builder.entry(
                        "add", _js_define(builder, "array", builder.entry("element", builder.use("expression_type")))
                    ),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "expressions_type", _js_define(builder, "array", builder.entry("element", builder.use("expression_type")))
        )
    )
    for variant_key in ["literal", "add"]:
        top.append(
            builder.let(
                "expression_" + variant_key,
                _js_define(
                    builder,
                    "variant",
                    builder.entry("type", builder.use("expression_type")),
                    builder.entry("key", builder.string(variant_key)),
                ),
            )
        )
    for name, js_name, type_ in [
        (
            "uint8_array_new",
            "Uint8Array",
            _js_define(
                builder,
                "constructor",
                builder.entry("parameters", builder.tuple(number)),
                builder.entry("return_type", builder.use("uint8_array_type")),
            ),
        ),
        ("log", "console.log", _function_type(builder, [string], _js_field(builder, "void"))),
        ("to_string", "String", _function_type(builder, [number], string)),
        ("json", "JSON.stringify", _function_type(builder, [builder.use("point")], string)),
        (
            "map_new",
            "Map",
            _js_define(
                builder,
                "constructor",
                builder.entry("parameters", builder.tuple()),
                builder.entry("return_type", builder.use("map_type")),
            ),
        ),
    ]:
        top.append(
            builder.let(
                name,
                _js_define(
                    builder,
                    "global_function",
                    builder.entry("name", builder.string(js_name)),
                    builder.entry("type", type_),
                ),
            )
        )
    top.append(
        builder.let(
            "total",
            _js_define(
                builder,
                "variable_function",
                builder.entry("module", builder.use("js_module")),
                builder.entry("name", builder.string("total")),
                builder.entry("type", number),
            ),
        )
    )
    module_builder = builder.module_builder
    total = builder.lower(builder.use("total"))

    def next_of(point, label):
        return builder.match_of(
            builder.field(point, "next"),
            "next_point",
            None,
            ("point", _log(builder, label, _to_string(builder, builder.field(builder.use("next_point"), "x")))),
            (
                "none",
                builder.call(
                    builder.lower(builder.use("log")),
                    module_builder.as_(builder.string(label + " none"), builder.lower(string)),
                ),
            ),
        )

    def got(key):
        return builder.match_of(
            builder.call(builder.field(builder.use("number_map"), "get"), builder.string(key)),
            "found",
            None,
            ("number", _log(builder, "map " + key, _to_string(builder, builder.use("found")))),
            (
                "missing",
                builder.call(
                    builder.lower(builder.use("log")),
                    module_builder.as_(builder.string("map " + key + " missing"), builder.lower(string)),
                ),
            ),
        )

    staged = builder.sequence(
        builder.let(
            "number_array",
            module_builder.as_(
                builder.tuple(builder.number(1), builder.number(2), builder.number(3)),
                builder.lower(builder.use("numbers")),
            ),
        ),
        builder.call(builder.field(builder.use("number_array"), "push"), builder.number(4)),
        _log(builder, "len", _to_string(builder, builder.field(builder.use("number_array"), "length"))),
        module_builder.set(total, builder.number(0)),
        builder.foreach(
            builder.use("number_array"),
            "element",
            module_builder.set(total, module_builder.operator_add(total, builder.use("element"))),
        ),
        _log(builder, "sum", _to_string(builder, total)),
        _log(
            builder,
            "elem",
            _to_string(
                builder,
                builder.call(
                    builder.field(builder.use("number_array"), "at"),
                    builder.module_builder.as_(builder.number(1), builder.lower(number)),
                ),
            ),
        ),
        module_builder.set(
            builder.call(
                builder.field(builder.use("number_array"), "at"),
                module_builder.as_(builder.number(0), builder.lower(number)),
            ),
            builder.number(9),
        ),
        _log(
            builder,
            "set",
            _to_string(
                builder,
                builder.call(
                    builder.field(builder.use("number_array"), "at"),
                    module_builder.as_(builder.number(0), builder.lower(number)),
                ),
            ),
        ),
        builder.let(
            "first_point",
            module_builder.as_(
                builder.record(
                    builder.entry("x", builder.number(1)),
                    builder.entry("y", builder.number(2)),
                    builder.entry("next", builder.tuple()),
                ),
                builder.lower(builder.use("point")),
            ),
        ),
        builder.let(
            "second_point",
            module_builder.as_(
                builder.record(
                    builder.entry("x", builder.number(3)),
                    builder.entry("y", builder.number(4)),
                    builder.entry("next", builder.use("first_point")),
                ),
                builder.lower(builder.use("point")),
            ),
        ),
        _log(
            builder,
            "point",
            _to_string(
                builder,
                module_builder.operator_add(
                    builder.field(builder.use("first_point"), "x"), builder.field(builder.use("first_point"), "y")
                ),
            ),
        ),
        _log(builder, "json", builder.call(builder.lower(builder.use("json")), builder.use("first_point"))),
        next_of(builder.use("second_point"), "q.next"),
        next_of(builder.use("first_point"), "p.next"),
        builder.let("number_map", builder.call(builder.lower(builder.use("map_new")), builder.tuple())),
        builder.call(
            builder.field(builder.use("number_map"), "set"), builder.tuple(builder.string("a"), builder.number(5))
        ),
        got("a"),
        got("zz"),
        _log(builder, "size", _to_string(builder, builder.field(builder.use("number_map"), "size"))),
        builder.let("bytes", builder.call(builder.lower(builder.use("uint8_array_new")), builder.number(3))),
        module_builder.set(
            builder.call(
                builder.field(builder.use("bytes"), "at"), module_builder.as_(builder.number(1), builder.lower(number))
            ),
            builder.number(7),
        ),
        _log(
            builder,
            "u8",
            _to_string(
                builder,
                builder.call(
                    builder.field(builder.use("bytes"), "at"),
                    module_builder.as_(builder.number(1), builder.lower(number)),
                ),
            ),
        ),
        _log(builder, "u8 len", _to_string(builder, builder.field(builder.use("bytes"), "length"))),
        builder.let(
            "expression",
            builder.call(
                builder.lower(builder.use("expression_add")),
                module_builder.as_(
                    builder.tuple(
                        builder.call(builder.lower(builder.use("expression_literal")), builder.number(2)),
                        builder.call(builder.lower(builder.use("expression_literal")), builder.number(3)),
                    ),
                    builder.lower(builder.use("expressions_type")),
                ),
            ),
        ),
        module_builder.set(total, builder.number(0)),
        builder.match_of(
            builder.use("expression"),
            "payload",
            None,
            ("literal", module_builder.set(total, builder.use("payload"))),
            (
                "add",
                builder.foreach(
                    builder.use("payload"),
                    "operand",
                    builder.match_of(
                        builder.use("operand"),
                        "operand_value",
                        None,
                        (
                            "literal",
                            module_builder.set(total, module_builder.operator_add(total, builder.use("operand_value"))),
                        ),
                        ("add", builder.sequence()),
                    ),
                ),
            ),
        ),
        _log(builder, "expr", _to_string(builder, total)),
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
                    builder.use("js_module"),
                    "render",
                    builder.record(builder.entry("frames", builder.string("frames.json"))),
                ),
            ),
        )
    )
    top.append(
        builder.return_(
            builder.call(
                builder.module_builder.builtin("dir"),
                builder.map_new(
                    builder.module_builder.types_string(),
                    _bytes_type(builder),
                    builder.entry(
                        "main.js",
                        _utf8(
                            builder,
                            builder.concatenate(
                                builder.field(builder.use("out"), "js"),
                                builder.string("//# sourceMappingURL=main.js.map\n"),
                            ),
                        ),
                    ),
                    builder.entry("main.js.map", _utf8(builder, builder.field(builder.use("out"), "map"))),
                    builder.entry("frames.json", _utf8(builder, builder.field(builder.use("out"), "frames"))),
                ),
            )
        )
    )
    return top
