"""js_exception_test.atz: a js app dir exercising exceptions on the js target (tests/javascript/js_exception_test.att
runs it under node and compares its lines and exit): a language `throw` out of a function declared to throw, caught by
its caller; a `finally` on the normal and the exceptional path; a declared throwing host function (`JSON.parse` throws a
`SyntaxError`); an owned value (destructor.atz) dropped while the exception unwinds; a valued `try`; and a `panic`,
which no catch takes."""

from .. import target_builder

from .js import function_type


def _js_field(builder, name):
    return builder.field(builder.use("js"), name)


def _js_define(builder, kind, *fields):
    return builder.call(_js_field(builder, kind), builder.record(*fields))


def _function_type(builder, parameters, return_type, throws=None):
    return function_type(builder, builder.use("js"), parameters, return_type, throws)


def _js_string(builder, text):
    return builder.module_builder.as_(builder.string(text), builder.lower(_js_field(builder, "string")))


def _log(builder, text):
    return builder.call(builder.lower(builder.use("log")), text)


def _to_string(builder, value):
    return builder.call(builder.lower(builder.use("to_string")), value)


def _try(builder, body, name, exception_type, catch_body, finally_=None):
    return builder.module_builder.try_catch_finally(body, (name, exception_type, catch_body), finally_)


def module(builder):
    top = []
    top.append(builder.let("js", builder.import_local("js", "js_es2020.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")))
    top.append(builder.let("js_module", builder.call(_js_field(builder, "new"), builder.tuple())))
    number, string, void = _js_field(builder, "number"), _js_field(builder, "string"), _js_field(builder, "void")
    top.append(
        builder.let(
            "syntax_error_type", _js_define(builder, "object", builder.entry("name", builder.string("SyntaxError")))
        )
    )
    top.append(
        _js_define(
            builder,
            "members",
            builder.entry("object", builder.use("syntax_error_type")),
            builder.entry("fields", builder.record(builder.entry("name", string))),
            builder.entry("methods", builder.record()),
        )
    )
    top.append(
        builder.let("parsed_type", _js_define(builder, "object", builder.entry("name", builder.string("Parsed"))))
    )
    for name, js_name, type_ in [
        ("log", "console.log", _function_type(builder, [string], void)),
        ("to_string", "String", _function_type(builder, [number], string)),
        (
            "parse",
            "JSON.parse",
            _function_type(builder, [string], builder.use("parsed_type"), builder.use("syntax_error_type")),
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
    # The owned number logs itself when destroyed: the destroy body calls the declared host functions.
    top.append(
        builder.let(
            "owned_destructor",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", number),
                    builder.entry(
                        "destroy",
                        builder.stage(
                            builder.call(
                                builder.lower(builder.use("log")),
                                builder.module_builder.operator_add(
                                    builder.module_builder.as_(builder.string("drop "), builder.lower(string)),
                                    builder.call(builder.lower(builder.use("to_string")), builder.use("self")),
                                ),
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("owned_number", builder.field(builder.use("owned_destructor"), "own")))
    # `check(n)` returns `n`, or throws `big <n>` when `n` is over 2.
    top.append(
        builder.let(
            "check",
            _js_define(
                builder,
                "internal_function",
                builder.entry("module", builder.use("js_module")),
                builder.entry("name", builder.string("check")),
                builder.entry("parameters", builder.tuple(builder.string("value"))),
                builder.entry("type", _function_type(builder, [number], number, string)),
                builder.entry(
                    "body",
                    builder.stage(
                        builder.module_builder.labeled(
                            "check_body",
                            builder.sequence(
                                builder.if_only(
                                    builder.module_builder.operator_gt(builder.use("value"), builder.number(2)),
                                    builder.call(
                                        builder.lower(_js_field(builder, "throw")),
                                        builder.module_builder.operator_add(
                                            _js_string(builder, "big "),
                                            builder.call(builder.lower(builder.use("to_string")), builder.use("value")),
                                        ),
                                    ),
                                ),
                                builder.module_builder.return_to("check_body", builder.use("value")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    lowered_string = builder.lower(string)
    check = builder.lower(builder.use("check"))
    staged = builder.sequence(
        _try(
            builder,
            builder.sequence(
                _log(
                    builder,
                    builder.module_builder.operator_add(
                        _js_string(builder, "ok "), _to_string(builder, builder.call(check, builder.number(1)))
                    ),
                ),
                _log(builder, _to_string(builder, builder.call(check, builder.number(5)))),
            ),
            "error",
            lowered_string,
            _log(builder, builder.module_builder.operator_add(_js_string(builder, "caught "), builder.use("error"))),
            _log(builder, _js_string(builder, "finally")),
        ),
        _try(
            builder,
            builder.sequence(
                builder.call(builder.lower(builder.use("parse")), _js_string(builder, "{bad")), builder.sequence()
            ),
            "error",
            builder.lower(builder.use("syntax_error_type")),
            _log(
                builder,
                builder.module_builder.operator_add(
                    _js_string(builder, "parse "), builder.field(builder.use("error"), "name")
                ),
            ),
        ),
        _try(
            builder,
            builder.sequence(
                builder.let(
                    "owned",
                    builder.module_builder.as_(
                        builder.module_builder.as_(builder.number(7), builder.lower(number)),
                        builder.lower(builder.use("owned_number")),
                    ),
                ),
                _log(builder, _to_string(builder, builder.call(check, builder.number(9)))),
            ),
            "error",
            lowered_string,
            _log(builder, builder.module_builder.operator_add(_js_string(builder, "caught "), builder.use("error"))),
        ),
        builder.let(
            "try_value",
            _try(
                builder,
                builder.call(check, builder.number(1)),
                "error",
                lowered_string,
                builder.module_builder.as_(builder.number(0), builder.lower(number)),
            ),
        ),
        _log(
            builder,
            builder.module_builder.operator_add(
                _js_string(builder, "v "), _to_string(builder, builder.use("try_value"))
            ),
        ),
        # the panic's `try` has a throw site (`check(1)`, which does not throw dynamically) so its catch is reachable
        # as an exception handler; the panic itself is not an exception and escapes it
        _try(
            builder,
            builder.sequence(
                builder.call(check, builder.number(1)),
                builder.call(builder.lower(_js_field(builder, "panic")), _js_string(builder, "boom")),
            ),
            "error",
            lowered_string,
            _log(builder, builder.module_builder.operator_add(_js_string(builder, "caught "), builder.use("error"))),
        ),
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
