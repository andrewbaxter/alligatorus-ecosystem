"""js-loop-test.atz: a js app dir exercising `loop` and block returns on the js target: a loop left by a return to its
enclosing block, a valued return out of a loop, two returns of one block sharing its slot, a nested loop leaving
the outer block, and a function returning from inside a loop (tests/javascript/js-loop-test.att runs it under node). The
loops count in the module variables `counter` and `outer_count`."""

from .. import target_builder
from .js_test_builder import log_number as _log


def _bytes_type(builder):
    return builder.call(builder.module_builder.types_array(), builder.module_builder.types_byte())


def _utf8(builder, text):
    return builder.call(builder.module_builder.eval_str_utf8(), text)


def _function_type(builder, parameters, return_type):
    return builder.call(
        builder.field(builder.use("js"), "function"),
        builder.record(
            builder.entry("parameters", builder.tuple(*parameters)), builder.entry("return_type", return_type)
        ),
    )


def _increment(builder, variable):
    return builder.module_builder.set(
        builder.lower(builder.use(variable)),
        builder.module_builder.operator_add(builder.lower(builder.use(variable)), builder.number(1)),
    )


def _is(builder, variable, number):
    return builder.module_builder.operator_eq(builder.lower(builder.use(variable)), builder.number(number))


def module(builder):
    top = []
    top.append(builder.let("js", builder.import_local("js", "js-es2020.atz")))
    top.append(builder.let("js_module", builder.call(builder.field(builder.use("js"), "new"), builder.tuple())))
    number = builder.field(builder.use("js"), "number")
    string = builder.field(builder.use("js"), "string")
    for name, js_name, type_ in [
        ("log", "console.log", _function_type(builder, [string], builder.field(builder.use("js"), "void"))),
        ("to_string", "String", _function_type(builder, [number], string)),
    ]:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("js"), "global_function"),
                    builder.record(builder.entry("name", builder.string(js_name)), builder.entry("type", type_)),
                ),
            )
        )
    for variable in ["counter", "outer_count"]:
        top.append(
            builder.let(
                variable,
                builder.call(
                    builder.field(builder.use("js"), "variable_function"),
                    builder.record(
                        builder.entry("module", builder.use("js_module")),
                        builder.entry("name", builder.string(variable)),
                        builder.entry("type", number),
                    ),
                ),
            )
        )
    # `drain(limit)` counts `counter` up to `limit`, returning from the function inside its loop.
    top.append(
        builder.let(
            "drain",
            builder.call(
                builder.field(builder.use("js"), "internal_function"),
                builder.record(
                    builder.entry("module", builder.use("js_module")),
                    builder.entry("name", builder.string("drain")),
                    builder.entry("parameters", builder.tuple(builder.string("limit"))),
                    builder.entry("type", _function_type(builder, [number], number)),
                    builder.entry(
                        "body",
                        builder.stage(
                            builder.module_builder.labeled(
                                "drain",
                                builder.module_builder.loop(
                                    builder.sequence(
                                        builder.if_only(
                                            builder.module_builder.operator_eq(
                                                builder.lower(builder.use("counter")), builder.use("limit")
                                            ),
                                            builder.module_builder.return_to(
                                                "drain", builder.lower(builder.use("counter"))
                                            ),
                                        ),
                                        _increment(builder, "counter"),
                                    )
                                ),
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    lowered_string = builder.lower(string)
    top.append(
        target_builder.module_must(
            builder,
            builder.call_method(
                builder.use("js_module"),
                "run",
                builder.stage(
                    builder.sequence(
                        builder.module_builder.set(builder.lower(builder.use("counter")), builder.number(0)),
                        builder.module_builder.labeled(
                            "count",
                            builder.module_builder.loop(
                                builder.sequence(
                                    _increment(builder, "counter"),
                                    builder.if_only(
                                        _is(builder, "counter", 3), builder.module_builder.return_label("count")
                                    ),
                                )
                            ),
                        ),
                        _log(builder, "count", builder.lower(builder.use("counter"))),
                        builder.let(
                            "found",
                            builder.module_builder.labeled(
                                "found",
                                builder.module_builder.loop(
                                    builder.sequence(
                                        _increment(builder, "counter"),
                                        builder.if_only(
                                            _is(builder, "counter", 5),
                                            builder.module_builder.return_to(
                                                "found", builder.lower(builder.use("counter"))
                                            ),
                                        ),
                                    )
                                ),
                            ),
                        ),
                        _log(builder, "found", builder.use("found")),
                        builder.let(
                            "pick",
                            builder.module_builder.labeled(
                                "pick",
                                builder.sequence(
                                    builder.if_only(
                                        _is(builder, "counter", 4),
                                        builder.module_builder.return_to(
                                            "pick", builder.module_builder.as_(builder.string("four"), lowered_string)
                                        ),
                                    ),
                                    builder.module_builder.return_to(
                                        "pick", builder.module_builder.as_(builder.string("five"), lowered_string)
                                    ),
                                ),
                            ),
                        ),
                        builder.call(
                            builder.lower(builder.use("log")),
                            builder.module_builder.operator_add(
                                builder.module_builder.as_(builder.string("pick "), lowered_string), builder.use("pick")
                            ),
                        ),
                        builder.module_builder.set(builder.lower(builder.use("outer_count")), builder.number(0)),
                        builder.module_builder.labeled(
                            "outer",
                            builder.module_builder.loop(
                                builder.sequence(
                                    _increment(builder, "outer_count"),
                                    builder.module_builder.labeled(
                                        "inner",
                                        builder.module_builder.loop(
                                            builder.sequence(
                                                _increment(builder, "counter"),
                                                builder.if_only(
                                                    _is(builder, "counter", 7),
                                                    builder.module_builder.return_label("inner"),
                                                ),
                                                builder.if_only(
                                                    _is(builder, "counter", 9),
                                                    builder.module_builder.return_label("outer"),
                                                ),
                                            )
                                        ),
                                    ),
                                )
                            ),
                        ),
                        _log(
                            builder,
                            "nested",
                            builder.module_builder.operator_add(
                                builder.module_builder.operator_mul(
                                    builder.lower(builder.use("outer_count")), builder.number(10)
                                ),
                                builder.lower(builder.use("counter")),
                            ),
                        ),
                        _log(builder, "drain", builder.call(builder.lower(builder.use("drain")), builder.number(12))),
                    )
                ),
            ),
        )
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
