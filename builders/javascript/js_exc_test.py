"""js-exc-test.atz: a js app dir exercising exceptions on the js target (tests/javascript/js-exc-test.att runs it under
node and compares its lines and exit): a language `throw` out of a function declared to throw, caught by its caller; a
`finally` on the normal and the exceptional path; a declared throwing host function (`JSON.parse` throws a
`SyntaxError`); an owned value (destructor.atz) dropped while the exception unwinds; a valued `try`; and a `panic`,
which no catch takes."""

from .. import target_mb as tm

from .js import fn_t


def _jsf(builder, name):
    return builder.field(builder.use("js"), name)


def _def(builder, kind, *fields):
    return builder.call(_jsf(builder, kind), builder.record(*fields))


def _fn(builder, params, ret, throws=None):
    return fn_t(builder, builder.use("js"), params, ret, throws)


def _s(builder, text):
    return builder.module_builder.as_(builder.string(text), builder.lower(_jsf(builder, "string")))


def _log(builder, text):
    return builder.call(builder.lower(builder.use("log")), text)


def _num(builder, n):
    return builder.call(builder.lower(builder.use("str")), n)


def _try(builder, body, name, exc_t, catch_body, finally_=None):
    return builder.module_builder.try_catch_finally(body, (name, exc_t, catch_body), finally_)


def module(builder):
    top = []
    top.append(builder.let("js", builder.import_local("js", "js-es2020.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
    top.append(builder.let("m", builder.call(_jsf(builder, "new"), builder.tuple())))
    number, string, void = _jsf(builder, "number"), _jsf(builder, "string"), _jsf(builder, "void")
    top.append(builder.let("syntax_t", _def(builder, "object", builder.entry("name", builder.string("SyntaxError")))))
    top.append(
        _def(
            builder,
            "members",
            builder.entry("object", builder.use("syntax_t")),
            builder.entry("fields", builder.record(builder.entry("name", string))),
            builder.entry("methods", builder.record()),
        )
    )
    top.append(builder.let("parsed_t", _def(builder, "object", builder.entry("name", builder.string("Parsed")))))
    for name, js_name, ty_ in [
        ("log", "console.log", _fn(builder, [string], void)),
        ("str", "String", _fn(builder, [number], string)),
        ("parse", "JSON.parse", _fn(builder, [string], builder.use("parsed_t"), builder.use("syntax_t"))),
    ]:
        top.append(
            builder.let(
                name,
                _def(builder, "global_fn", builder.entry("name", builder.string(js_name)), builder.entry("ty", ty_)),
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
            _def(
                builder,
                "func_fn",
                builder.entry("mod", builder.use("m")),
                builder.entry("name", builder.string("check")),
                builder.entry("params", builder.tuple(builder.string("n"))),
                builder.entry("ty", _fn(builder, [number], number, string)),
                builder.entry(
                    "body",
                    builder.stage(
                        builder.module_builder.labeled(
                            "f",
                            builder.sequence(
                                builder.if_only(
                                    builder.module_builder.operator_gt(builder.use("n"), builder.number(2)),
                                    builder.call(
                                        builder.lower(_jsf(builder, "throw")),
                                        builder.module_builder.operator_add(
                                            _s(builder, "big "),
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
    string_s = builder.lower(string)
    check = builder.lower(builder.use("check"))
    staged = builder.sequence(
        _try(
            builder,
            builder.sequence(
                _log(
                    builder,
                    builder.module_builder.operator_add(
                        _s(builder, "ok "), _num(builder, builder.call(check, builder.number(1)))
                    ),
                ),
                _log(builder, _num(builder, builder.call(check, builder.number(5)))),
            ),
            "err",
            string_s,
            _log(builder, builder.module_builder.operator_add(_s(builder, "caught "), builder.use("err"))),
            _log(builder, _s(builder, "finally")),
        ),
        _try(
            builder,
            builder.sequence(
                builder.call(builder.lower(builder.use("parse")), _s(builder, "{bad")), builder.sequence()
            ),
            "err",
            builder.lower(builder.use("syntax_t")),
            _log(
                builder,
                builder.module_builder.operator_add(_s(builder, "parse "), builder.field(builder.use("err"), "name")),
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
                _log(builder, _num(builder, builder.call(check, builder.number(9)))),
            ),
            "err",
            string_s,
            _log(builder, builder.module_builder.operator_add(_s(builder, "caught "), builder.use("err"))),
        ),
        builder.let(
            "v",
            _try(
                builder,
                builder.call(check, builder.number(1)),
                "err",
                string_s,
                builder.module_builder.as_(builder.number(0), builder.lower(number)),
            ),
        ),
        _log(builder, builder.module_builder.operator_add(_s(builder, "v "), _num(builder, builder.use("v")))),
        # the panic's `try` has a throw site (`check(1)`, which does not throw at runtime) so its catch is reachable
        # as an exception handler; the panic itself is not an exception and escapes it
        _try(
            builder,
            builder.sequence(
                builder.call(check, builder.number(1)),
                builder.call(builder.lower(_jsf(builder, "panic")), _s(builder, "boom")),
            ),
            "err",
            string_s,
            _log(builder, builder.module_builder.operator_add(_s(builder, "caught "), builder.use("err"))),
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
