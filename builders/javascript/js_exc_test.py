"""js-exc-test.atz: a js app dir exercising exceptions on the js target (tests/javascript/js-exc-test.att runs it under
node and compares its lines and exit): a language `throw` out of a function declared to throw, caught by its caller; a
`finally` on the normal and the exceptional path; a declared throwing host function (`JSON.parse` throws a
`SyntaxError`); an owned value (destructor.atz) dropped while the exception unwinds; a valued `try`; and a `panic`,
which no catch takes."""

from .. import target_mb as tm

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
    return builder.call(builder.lower(builder.use("str")), value)


def _try(builder, body, name, exception_type, catch_body, finally_=None):
    return builder.module_builder.try_catch_finally(body, (name, exception_type, catch_body), finally_)


def module(builder):
    top = []
    top.append(builder.let("js", builder.import_local("js", "js-es2020.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
    top.append(builder.let("m", builder.call(_js_field(builder, "new"), builder.tuple())))
    number, string, void = _js_field(builder, "number"), _js_field(builder, "string"), _js_field(builder, "void")
    top.append(
        builder.let("syntax_t", _js_define(builder, "object", builder.entry("name", builder.string("SyntaxError"))))
    )
    top.append(
        _js_define(
            builder,
            "members",
            builder.entry("object", builder.use("syntax_t")),
            builder.entry("fields", builder.record(builder.entry("name", string))),
            builder.entry("methods", builder.record()),
        )
    )
    top.append(builder.let("parsed_t", _js_define(builder, "object", builder.entry("name", builder.string("Parsed")))))
    for name, js_name, type_ in [
        ("log", "console.log", _function_type(builder, [string], void)),
        ("str", "String", _function_type(builder, [number], string)),
        ("parse", "JSON.parse", _function_type(builder, [string], builder.use("parsed_t"), builder.use("syntax_t"))),
    ]:
        top.append(
            builder.let(
                name,
                _js_define(
                    builder, "global_fn", builder.entry("name", builder.string(js_name)), builder.entry("ty", type_)
                ),
            )
        )
    # The owned number logs itself when destroyed: the destroy body calls the declared host functions.
    top.append(
        builder.let(
            "owned_r",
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
                                    builder.call(builder.lower(builder.use("str")), builder.use("self")),
                                ),
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("own_n", builder.field(builder.use("owned_r"), "own")))
    # `check(n)` returns `n`, or throws `big <n>` when `n` is over 2.
    top.append(
        builder.let(
            "check",
            _js_define(
                builder,
                "func_fn",
                builder.entry("mod", builder.use("m")),
                builder.entry("name", builder.string("check")),
                builder.entry("params", builder.tuple(builder.string("n"))),
                builder.entry("ty", _function_type(builder, [number], number, string)),
                builder.entry(
                    "body",
                    builder.stage(
                        builder.module_builder.labeled(
                            "f",
                            builder.sequence(
                                builder.if_only(
                                    builder.module_builder.operator_gt(builder.use("n"), builder.number(2)),
                                    builder.call(
                                        builder.lower(_js_field(builder, "throw")),
                                        builder.module_builder.operator_add(
                                            _js_string(builder, "big "),
                                            builder.call(builder.lower(builder.use("str")), builder.use("n")),
                                        ),
                                    ),
                                ),
                                builder.module_builder.return_to("f", builder.use("n")),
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
            "err",
            lowered_string,
            _log(builder, builder.module_builder.operator_add(_js_string(builder, "caught "), builder.use("err"))),
            _log(builder, _js_string(builder, "finally")),
        ),
        _try(
            builder,
            builder.sequence(
                builder.call(builder.lower(builder.use("parse")), _js_string(builder, "{bad")), builder.sequence()
            ),
            "err",
            builder.lower(builder.use("syntax_t")),
            _log(
                builder,
                builder.module_builder.operator_add(
                    _js_string(builder, "parse "), builder.field(builder.use("err"), "name")
                ),
            ),
        ),
        _try(
            builder,
            builder.sequence(
                builder.let(
                    "o",
                    builder.module_builder.as_(
                        builder.module_builder.as_(builder.number(7), builder.lower(number)),
                        builder.lower(builder.use("own_n")),
                    ),
                ),
                _log(builder, _to_string(builder, builder.call(check, builder.number(9)))),
            ),
            "err",
            lowered_string,
            _log(builder, builder.module_builder.operator_add(_js_string(builder, "caught "), builder.use("err"))),
        ),
        builder.let(
            "v",
            _try(
                builder,
                builder.call(check, builder.number(1)),
                "err",
                lowered_string,
                builder.module_builder.as_(builder.number(0), builder.lower(number)),
            ),
        ),
        _log(
            builder,
            builder.module_builder.operator_add(_js_string(builder, "v "), _to_string(builder, builder.use("v"))),
        ),
        # the panic's `try` has a throw site (`check(1)`, which does not throw at runtime) so its catch is reachable
        # as an exception handler; the panic itself is not an exception and escapes it
        _try(
            builder,
            builder.sequence(
                builder.call(check, builder.number(1)),
                builder.call(builder.lower(_js_field(builder, "panic")), _js_string(builder, "boom")),
            ),
            "err",
            lowered_string,
            _log(builder, builder.module_builder.operator_add(_js_string(builder, "caught "), builder.use("err"))),
        ),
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
