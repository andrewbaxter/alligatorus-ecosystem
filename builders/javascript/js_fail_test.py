"""js-fail-<case>.atz: js apps that must fail to build with a static error (tests/javascript/js-fail-<case>.att checks
the message): an undeclared member, a wrong argument type, a union whose members share a runtime tag, a non-bool
condition, an undeclared global's type, a `throw` in a function declaring no exception type, a data dependency's
value out of its element type's range.
"""

from .. import target_mb as tm


def _jsf(builder, name):
    return builder.field(builder.use("js"), name)


def _def(builder, kind, *fields):
    return builder.call(_jsf(builder, kind), builder.record(*fields))


def _fn(builder, params, ret):
    return _def(builder, "fn", builder.entry("params", builder.tuple(*params)), builder.entry("ret", ret))


def module(builder, case):
    top = []
    top.append(builder.let("js", builder.import_local("js", "js-es2020.atz")))
    top.append(builder.let("m", builder.call(_jsf(builder, "new"), builder.tuple())))
    number, string = _jsf(builder, "number"), _jsf(builder, "string")
    top.append(
        builder.let(
            "log",
            _def(
                builder,
                "global_fn",
                builder.entry("name", builder.string("console.log")),
                builder.entry("ty", _fn(builder, [string], _jsf(builder, "void"))),
            ),
        )
    )
    top.append(builder.let("point", _def(builder, "object", builder.entry("name", builder.string("Point")))))
    top.append(
        _def(
            builder,
            "members",
            builder.entry("object", builder.use("point")),
            builder.entry("fields", builder.record(builder.entry("x", number))),
            builder.entry("methods", builder.record()),
        )
    )
    num = builder.module_builder.as_(builder.number(1), builder.lower(number))
    if case == "member":
        staged = builder.sequence(
            builder.let(
                "p",
                builder.module_builder.as_(
                    builder.record(builder.entry("x", builder.number(1))), builder.lower(builder.use("point"))
                ),
            ),
            builder.call(builder.lower(builder.use("log")), builder.field(builder.use("p"), "z")),
        )
    elif case == "arg":
        staged = builder.call(builder.lower(builder.use("log")), num)
    elif case == "union":
        top.append(builder.let("u", _def(builder, "union", builder.entry("a", number), builder.entry("b", number))))
        staged = builder.sequence()
    elif case == "cond":
        staged = builder.if_only(num, builder.call(builder.lower(builder.use("log")), builder.string("x")))
    elif case == "untyped":
        top.append(builder.let("g", _def(builder, "global_fn", builder.entry("name", builder.string("g")))))
        staged = builder.sequence()
    elif case == "data":
        values = builder.list_new(builder.module_builder.types_int(), builder.int_of(1), builder.int_of(256))
        top.append(
            builder.let(
                "bytes",
                _def(
                    builder,
                    "data_dep",
                    builder.entry("name", builder.string("bytes")),
                    builder.entry("ty", builder.field(_jsf(builder, "uint8array"), "type")),
                    builder.entry("values", values),
                ),
            )
        )
        staged = builder.sequence(builder.let("b", builder.field(builder.lower(builder.use("bytes")), "length")))
    else:
        staged = builder.call(
            builder.lower(_jsf(builder, "throw")),
            builder.module_builder.as_(builder.string("x"), builder.lower(string)),
        )
    top.append(tm.module_must(builder, builder.call_method(builder.use("m"), "run", builder.stage(staged))))
    top.append(
        builder.let(
            "out",
            tm.module_must(
                builder,
                builder.call_method(
                    builder.use("m"), "render", builder.record(builder.entry("frames", builder.string("frames.json")))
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
