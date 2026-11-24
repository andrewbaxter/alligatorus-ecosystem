"""js-types-test.atz: a js app dir pinning the typed js target's semantics (tests/javascript/js-types-test.att runs it
under node and compares its lines): `number` and `bigint` with js's operators (float division, int32 bitwise ops,
unbounded BigInts), their conversions, bool and string operators, a typed function, a valued `if`.
"""

from .. import target_builder


def _bytes_type(builder):
    return builder.call(builder.module_builder.types_array(), builder.module_builder.types_byte())


def _utf8(builder, text):
    return builder.call(builder.module_builder.eval_str_utf8(), text)


def _js(builder, name):
    return builder.lower(builder.field(builder.use("js"), name))


def _number(builder, kind, value):
    """The constant `value` as a js `kind` number."""
    return builder.module_builder.as_(builder.number(value), _js(builder, kind))


def _js_string(builder, text):
    return builder.module_builder.as_(builder.string(text), _js(builder, "string"))


def _to_string(builder, kind, value):
    """`String(value)` for a `kind` value (`String` is declared once per parameter type)."""
    return builder.call(builder.lower(builder.use("to_string_" + kind)), value)


def _log(builder, label, text):
    return builder.call(
        builder.lower(builder.use("log")), builder.module_builder.operator_add(_js_string(builder, label + " "), text)
    )


def _function_type(builder, parameters, return_type):
    return builder.call(
        builder.field(builder.use("js"), "function"),
        builder.record(
            builder.entry("parameters", builder.tuple(*parameters)), builder.entry("return_type", return_type)
        ),
    )


def module(builder):
    top = []
    top.append(builder.let("js", builder.import_local("js", "js-es2020.atz")))
    top.append(builder.let("js_module", builder.call(builder.field(builder.use("js"), "new"), builder.tuple())))

    def js_field(name):
        return builder.field(builder.use("js"), name)

    top.append(
        builder.let(
            "log",
            builder.call(
                builder.field(builder.use("js"), "global_function"),
                builder.record(
                    builder.entry("name", builder.string("console.log")),
                    builder.entry("type", _function_type(builder, [js_field("string")], js_field("void"))),
                ),
            ),
        )
    )
    for kind in ["number", "bigint", "bool"]:
        top.append(
            builder.let(
                "to_string_" + kind,
                builder.call(
                    builder.field(builder.use("js"), "global_function"),
                    builder.record(
                        builder.entry("name", builder.string("String")),
                        builder.entry("type", _function_type(builder, [js_field(kind)], js_field("string"))),
                    ),
                ),
            )
        )
    # `clamp(value, low, high)`: a typed function with two early returns.
    top.append(
        builder.let(
            "clamp",
            builder.call(
                builder.field(builder.use("js"), "internal_function"),
                builder.record(
                    builder.entry("module", builder.use("js_module")),
                    builder.entry("name", builder.string("clamp")),
                    builder.entry(
                        "parameters",
                        builder.tuple(builder.string("value"), builder.string("low"), builder.string("high")),
                    ),
                    builder.entry(
                        "type",
                        _function_type(
                            builder, [js_field("number"), js_field("number"), js_field("number")], js_field("number")
                        ),
                    ),
                    builder.entry(
                        "body",
                        builder.stage(
                            builder.module_builder.labeled(
                                "clamp_body",
                                builder.sequence(
                                    builder.if_only(
                                        builder.module_builder.operator_lt(builder.use("value"), builder.use("low")),
                                        builder.module_builder.return_to("clamp_body", builder.use("low")),
                                    ),
                                    builder.if_only(
                                        builder.module_builder.operator_gt(builder.use("value"), builder.use("high")),
                                        builder.module_builder.return_to("clamp_body", builder.use("high")),
                                    ),
                                    builder.module_builder.return_to("clamp_body", builder.use("value")),
                                ),
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    add = builder.module_builder.operator_add
    module_builder = builder.module_builder
    staged = builder.sequence(
        builder.let("seven", _number(builder, "number", 7)),
        _log(
            builder,
            "number div",
            _to_string(builder, "number", module_builder.operator_div(builder.use("seven"), builder.number(2))),
        ),
        _log(
            builder,
            "number mod",
            _to_string(
                builder,
                "number",
                module_builder.operator_mod(module_builder.operator_neg(builder.use("seven")), builder.number(2)),
            ),
        ),
        _log(
            builder,
            "number big",
            _to_string(builder, "number", add(_number(builder, "number", 2147483647), builder.number(1))),
        ),
        _log(
            builder,
            "number ushr",
            _to_string(
                builder, "number", module_builder.operator_ushr(_number(builder, "number", -1), builder.number(28))
            ),
        ),
        _log(
            builder,
            "number shl",
            _to_string(
                builder, "number", module_builder.operator_shl(_number(builder, "number", 1), builder.number(31))
            ),
        ),
        _log(
            builder,
            "number and",
            _to_string(builder, "number", module_builder.operator_and(builder.use("seven"), builder.number(3))),
        ),
        builder.let("two_to_the_32", _number(builder, "bigint", 4294967296)),
        _log(
            builder,
            "bigint mul",
            _to_string(
                builder,
                "bigint",
                module_builder.operator_mul(builder.use("two_to_the_32"), builder.use("two_to_the_32")),
            ),
        ),
        _log(
            builder,
            "bigint div",
            _to_string(
                builder, "bigint", module_builder.operator_div(_number(builder, "bigint", 7), builder.number(2))
            ),
        ),
        _log(
            builder,
            "bigint mod",
            _to_string(
                builder, "bigint", module_builder.operator_mod(_number(builder, "bigint", -7), builder.number(2))
            ),
        ),
        _log(
            builder,
            "trunc",
            _to_string(
                builder,
                "bigint",
                module_builder.operator_mul(
                    builder.call(builder.field(builder.use("seven"), "trunc"), _js(builder, "bigint")),
                    builder.number(3),
                ),
            ),
        ),
        _log(
            builder,
            "to_float",
            _to_string(
                builder,
                "number",
                module_builder.operator_div(
                    builder.call(builder.field(_number(builder, "bigint", 5), "to_float"), _js(builder, "number")),
                    builder.number(2),
                ),
            ),
        ),
        _log(
            builder,
            "bool",
            _to_string(
                builder,
                "bool",
                module_builder.operator_and(
                    module_builder.operator_lt(_number(builder, "number", 1), builder.number(2)),
                    builder.not_(module_builder.operator_eq(_number(builder, "number", 3), builder.number(4))),
                ),
            ),
        ),
        _log(
            builder,
            "string lt",
            _to_string(
                builder, "bool", module_builder.operator_lt(_js_string(builder, "ab"), _js_string(builder, "b"))
            ),
        ),
        _log(builder, "string add", add(_js_string(builder, "a"), _js_string(builder, "b"))),
        _log(
            builder,
            "clamp",
            _to_string(
                builder,
                "number",
                builder.call(
                    builder.lower(builder.use("clamp")),
                    builder.tuple(builder.number(12), builder.number(0), builder.number(10)),
                ),
            ),
        ),
        builder.let(
            "if_result",
            module_builder.if_of(
                [(module_builder.operator_lt(builder.use("seven"), builder.number(3)), builder.use("seven"))],
                _number(builder, "number", 3),
            ),
        ),
        _log(builder, "if", _to_string(builder, "number", builder.use("if_result"))),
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
