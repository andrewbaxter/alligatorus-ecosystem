"""js-types-test.atz: a js app dir pinning the typed js target's semantics (tests/javascript/js-types-test.att runs it
under node and compares its lines): `number` and `bigint` with js's operators (float division, int32 bitwise ops,
unbounded BigInts), their conversions, bool and string operators, a typed function, a valued `if`.
"""

from .. import target_mb as tm


def _bytes_t(builder):
    return builder.call(builder.module_builder.types_array(), builder.module_builder.types_byte())


def _utf8(builder, text):
    return builder.call(builder.module_builder.eval_str_utf8(), text)


def _js(builder, name):
    return builder.lower(builder.field(builder.use("js"), name))


def _n(builder, kind, v):
    """The constant `v` as a js `kind` number."""
    return builder.module_builder.as_(builder.number(v), _js(builder, kind))


def _s(builder, text):
    return builder.module_builder.as_(builder.string(text), _js(builder, "string"))


def _str(builder, kind, v):
    """`String(v)` for a `kind` value (`String` is declared once per parameter type)."""
    return builder.call(builder.lower(builder.use("str_" + kind)), v)


def _log(builder, label, text):
    return builder.call(
        builder.lower(builder.use("log")), builder.module_builder.operator_add(_s(builder, label + " "), text)
    )


def _fn(builder, params, ret):
    return builder.call(
        builder.field(builder.use("js"), "fn"),
        builder.record(builder.entry("params", builder.tuple(*params)), builder.entry("ret", ret)),
    )


def module(builder):
    top = []
    top.append(builder.let("js", builder.import_local("js", "js-es2020.atz")))
    top.append(builder.let("m", builder.call(builder.field(builder.use("js"), "new"), builder.tuple())))

    def jt(name):
        return builder.field(builder.use("js"), name)

    top.append(
        builder.let(
            "log",
            builder.call(
                builder.field(builder.use("js"), "global_fn"),
                builder.record(
                    builder.entry("name", builder.string("console.log")),
                    builder.entry("ty", _fn(builder, [jt("string")], jt("void"))),
                ),
            ),
        )
    )
    for kind in ["number", "bigint", "bool"]:
        top.append(
            builder.let(
                "str_" + kind,
                builder.call(
                    builder.field(builder.use("js"), "global_fn"),
                    builder.record(
                        builder.entry("name", builder.string("String")),
                        builder.entry("ty", _fn(builder, [jt(kind)], jt("string"))),
                    ),
                ),
            )
        )
    # `clamp(a, lo, hi)`: a typed function with two early returns.
    top.append(
        builder.let(
            "clamp",
            builder.call(
                builder.field(builder.use("js"), "func_fn"),
                builder.record(
                    builder.entry("mod", builder.use("m")),
                    builder.entry("name", builder.string("clamp")),
                    builder.entry(
                        "params", builder.tuple(builder.string("a"), builder.string("lo"), builder.string("hi"))
                    ),
                    builder.entry(
                        "ty",
                        _fn(builder, [jt("number"), jt("number"), jt("number")], jt("number")),
                    ),
                    builder.entry(
                        "body",
                        builder.stage(
                            builder.module_builder.labeled(
                                "f",
                                builder.sequence(
                                    builder.if_only(
                                        builder.module_builder.operator_lt(builder.use("a"), builder.use("lo")),
                                        builder.module_builder.return_to("f", builder.use("lo")),
                                    ),
                                    builder.if_only(
                                        builder.module_builder.operator_gt(builder.use("a"), builder.use("hi")),
                                        builder.module_builder.return_to("f", builder.use("hi")),
                                    ),
                                    builder.module_builder.return_to("f", builder.use("a")),
                                ),
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    add = builder.module_builder.operator_add
    mb = builder.module_builder
    staged = builder.sequence(
        builder.let("n7", _n(builder, "number", 7)),
        _log(builder, "number div", _str(builder, "number", mb.operator_div(builder.use("n7"), builder.number(2)))),
        _log(
            builder,
            "number mod",
            _str(builder, "number", mb.operator_mod(mb.operator_neg(builder.use("n7")), builder.number(2))),
        ),
        _log(builder, "number big", _str(builder, "number", add(_n(builder, "number", 2147483647), builder.number(1)))),
        _log(
            builder,
            "number ushr",
            _str(builder, "number", mb.operator_ushr(_n(builder, "number", -1), builder.number(28))),
        ),
        _log(
            builder,
            "number shl",
            _str(builder, "number", mb.operator_shl(_n(builder, "number", 1), builder.number(31))),
        ),
        _log(builder, "number and", _str(builder, "number", mb.operator_and(builder.use("n7"), builder.number(3)))),
        builder.let("b32", _n(builder, "bigint", 4294967296)),
        _log(builder, "bigint mul", _str(builder, "bigint", mb.operator_mul(builder.use("b32"), builder.use("b32")))),
        _log(
            builder,
            "bigint div",
            _str(builder, "bigint", mb.operator_div(_n(builder, "bigint", 7), builder.number(2))),
        ),
        _log(
            builder,
            "bigint mod",
            _str(builder, "bigint", mb.operator_mod(_n(builder, "bigint", -7), builder.number(2))),
        ),
        _log(
            builder,
            "trunc",
            _str(
                builder,
                "bigint",
                mb.operator_mul(
                    builder.call(builder.field(builder.use("n7"), "trunc"), _js(builder, "bigint")), builder.number(3)
                ),
            ),
        ),
        _log(
            builder,
            "to_float",
            _str(
                builder,
                "number",
                mb.operator_div(
                    builder.call(builder.field(_n(builder, "bigint", 5), "to_float"), _js(builder, "number")),
                    builder.number(2),
                ),
            ),
        ),
        _log(
            builder,
            "bool",
            _str(
                builder,
                "bool",
                mb.operator_and(
                    mb.operator_lt(_n(builder, "number", 1), builder.number(2)),
                    builder.not_(mb.operator_eq(_n(builder, "number", 3), builder.number(4))),
                ),
            ),
        ),
        _log(builder, "string lt", _str(builder, "bool", mb.operator_lt(_s(builder, "ab"), _s(builder, "b")))),
        _log(builder, "string add", add(_s(builder, "a"), _s(builder, "b"))),
        _log(
            builder,
            "clamp",
            _str(
                builder,
                "number",
                builder.call(
                    builder.lower(builder.use("clamp")),
                    builder.tuple(builder.number(12), builder.number(0), builder.number(10)),
                ),
            ),
        ),
        builder.let(
            "lo",
            mb.if_of(
                [(mb.operator_lt(builder.use("n7"), builder.number(3)), builder.use("n7"))], _n(builder, "number", 3)
            ),
        ),
        _log(builder, "if", _str(builder, "number", builder.use("lo"))),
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
                    _bytes_t(builder),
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
