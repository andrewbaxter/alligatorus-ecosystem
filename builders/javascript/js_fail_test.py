"""js-fail-<case>.atz: js apps that must fail to build with a static error (tests/javascript/js-fail-<case>.att checks
the message): an undeclared member, a wrong argument type, a union whose members share a dynamic tag, a non-bool
condition, an undeclared global's type, a `throw` in a function declaring no exception type, a data dependency's
value out of its element type's range.
"""

from .. import target_builder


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


def module(builder, case):
    top = []
    top.append(builder.let("js", builder.import_local("js", "js_es2020.atz")))
    top.append(builder.let("js_module", builder.call(_js_field(builder, "new"), builder.tuple())))
    number, string = _js_field(builder, "number"), _js_field(builder, "string")
    top.append(
        builder.let(
            "log",
            _js_define(
                builder,
                "global_function",
                builder.entry("name", builder.string("console.log")),
                builder.entry("type", _function_type(builder, [string], _js_field(builder, "void"))),
            ),
        )
    )
    top.append(builder.let("point", _js_define(builder, "object", builder.entry("name", builder.string("Point")))))
    top.append(
        _js_define(
            builder,
            "members",
            builder.entry("object", builder.use("point")),
            builder.entry("fields", builder.record(builder.entry("x", number))),
            builder.entry("methods", builder.record()),
        )
    )
    number_value = builder.module_builder.as_(builder.number(1), builder.lower(number))
    if case == "member":
        staged = builder.sequence(
            builder.let(
                "point_value",
                builder.module_builder.as_(
                    builder.record(builder.entry("x", builder.number(1))), builder.lower(builder.use("point"))
                ),
            ),
            builder.call(builder.lower(builder.use("log")), builder.field(builder.use("point_value"), "undeclared")),
        )
    elif case == "argument":
        staged = builder.call(builder.lower(builder.use("log")), number_value)
    elif case == "union":
        top.append(
            builder.let(
                "ambiguous_union",
                _js_define(builder, "union", builder.entry("first", number), builder.entry("second", number)),
            )
        )
        staged = builder.sequence()
    elif case == "condition":
        staged = builder.if_only(number_value, builder.call(builder.lower(builder.use("log")), builder.string("x")))
    elif case == "untyped":
        top.append(
            builder.let(
                "untyped", _js_define(builder, "global_function", builder.entry("name", builder.string("untyped")))
            )
        )
        staged = builder.sequence()
    elif case == "data":
        values = builder.list_new(builder.module_builder.types_int(), builder.int_of(1), builder.int_of(256))
        top.append(
            builder.let(
                "bytes",
                _js_define(
                    builder,
                    "data_dependency",
                    builder.entry("name", builder.string("bytes")),
                    builder.entry("type", builder.field(_js_field(builder, "uint8array"), "type")),
                    builder.entry("values", values),
                ),
            )
        )
        staged = builder.sequence(
            builder.let("bytes_length", builder.field(builder.lower(builder.use("bytes")), "length"))
        )
    else:
        staged = builder.call(
            builder.lower(_js_field(builder, "throw")),
            builder.module_builder.as_(builder.string("x"), builder.lower(string)),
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
                    builder.call(builder.module_builder.types_array(), builder.module_builder.types_byte()),
                    builder.entry(
                        "main.js",
                        builder.call(builder.module_builder.eval_str_utf8(), builder.field(builder.use("out"), "js")),
                    ),
                ),
            )
        )
    )
    return top
