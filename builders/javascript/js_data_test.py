"""js-data-test.atz: a js app dir exercising the typed js target's data types (tests/javascript/js-data-test.att runs it
under node and compares its lines): an array from a tuple literal (`push`, `length`, `foreach`, elements read and set),
a declared object type referring to itself through a `Point | null` union field, record literals as objects, `match` on
unions, js's `Map` declared as an object type with a constructor and methods (`get` gives `number | undefined`), a
`Uint8Array` declared as an indexed object (`js.index`: `b.at(i)` reads and sets `b[i]`), and a declared tagged union
containing itself through an array (`js.tagged_declare` then `js.tagged_impl`), read with `match`.
"""

from .. import target_mb as tm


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
        builder, "fn", builder.entry("params", builder.tuple(*parameters)), builder.entry("ret", return_type)
    )


def _log(builder, label, text):
    return builder.call(
        builder.lower(builder.use("log")),
        builder.module_builder.operator_add(
            builder.module_builder.as_(builder.string(label + " "), builder.lower(_js_field(builder, "string"))), text
        ),
    )


def _to_string(builder, value):
    return builder.call(builder.lower(builder.use("str")), value)


def module(builder):
    top = []
    top.append(builder.let("js", builder.import_local("js", "js-es2020.atz")))
    top.append(builder.let("m", builder.call(_js_field(builder, "new"), builder.tuple())))
    number, string = _js_field(builder, "number"), _js_field(builder, "string")
    top.append(builder.let("nums", _js_define(builder, "array", builder.entry("elem", number))))
    top.append(builder.let("point", _js_define(builder, "object", builder.entry("name", builder.string("Point")))))
    top.append(
        builder.let(
            "next_t",
            _js_define(
                builder,
                "union",
                builder.entry("p", builder.use("point")),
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
                    builder.entry("x", number), builder.entry("y", number), builder.entry("next", builder.use("next_t"))
                ),
            ),
            builder.entry("methods", builder.record()),
        )
    )
    top.append(builder.let("map_t", _js_define(builder, "object", builder.entry("name", builder.string("Map")))))
    top.append(
        builder.let(
            "got_t",
            _js_define(
                builder, "union", builder.entry("n", number), builder.entry("missing", _js_field(builder, "undefined"))
            ),
        )
    )
    top.append(
        _js_define(
            builder,
            "members",
            builder.entry("object", builder.use("map_t")),
            builder.entry("fields", builder.record(builder.entry("size", number))),
            builder.entry(
                "methods",
                builder.record(
                    builder.entry("set", _function_type(builder, [string, number], builder.use("map_t"))),
                    builder.entry("get", _function_type(builder, [string], builder.use("got_t"))),
                ),
            ),
        )
    )
    top.append(builder.let("u8_t", _js_define(builder, "object", builder.entry("name", builder.string("Uint8Array")))))
    top.append(
        _js_define(
            builder,
            "members",
            builder.entry("object", builder.use("u8_t")),
            builder.entry("fields", builder.record(builder.entry("length", number))),
            builder.entry("methods", builder.record()),
        )
    )
    top.append(
        _js_define(builder, "index", builder.entry("object", builder.use("u8_t")), builder.entry("elem", number))
    )
    top.append(
        builder.let("expr_t", _js_define(builder, "tagged_declare", builder.entry("name", builder.string("Expr"))))
    )
    top.append(
        _js_define(
            builder,
            "tagged_impl",
            builder.entry("ty", builder.use("expr_t")),
            builder.entry(
                "variants",
                builder.record(
                    builder.entry("lit", number),
                    builder.entry("add", _js_define(builder, "array", builder.entry("elem", builder.use("expr_t")))),
                ),
            ),
        )
    )
    top.append(builder.let("exprs_t", _js_define(builder, "array", builder.entry("elem", builder.use("expr_t")))))
    for variant_key in ["lit", "add"]:
        top.append(
            builder.let(
                "expr_" + variant_key,
                _js_define(
                    builder,
                    "variant",
                    builder.entry("ty", builder.use("expr_t")),
                    builder.entry("key", builder.string(variant_key)),
                ),
            )
        )
    for name, js_name, type_ in [
        (
            "u8_new",
            "Uint8Array",
            _js_define(
                builder,
                "ctor",
                builder.entry("params", builder.tuple(number)),
                builder.entry("ret", builder.use("u8_t")),
            ),
        ),
        ("log", "console.log", _function_type(builder, [string], _js_field(builder, "void"))),
        ("str", "String", _function_type(builder, [number], string)),
        ("json", "JSON.stringify", _function_type(builder, [builder.use("point")], string)),
        (
            "map_new",
            "Map",
            _js_define(
                builder, "ctor", builder.entry("params", builder.tuple()), builder.entry("ret", builder.use("map_t"))
            ),
        ),
    ]:
        top.append(
            builder.let(
                name,
                _js_define(
                    builder, "global_fn", builder.entry("name", builder.string(js_name)), builder.entry("ty", type_)
                ),
            )
        )
    top.append(
        builder.let(
            "total",
            _js_define(
                builder,
                "var_fn",
                builder.entry("mod", builder.use("m")),
                builder.entry("name", builder.string("total")),
                builder.entry("ty", number),
            ),
        )
    )
    module_builder = builder.module_builder
    total = builder.lower(builder.use("total"))

    def next_of(point, label):
        return builder.match_of(
            builder.field(point, "next"),
            "n",
            None,
            ("p", _log(builder, label, _to_string(builder, builder.field(builder.use("n"), "x")))),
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
            builder.call(builder.field(builder.use("mp"), "get"), builder.string(key)),
            "g",
            None,
            ("n", _log(builder, "map " + key, _to_string(builder, builder.use("g")))),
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
            "a",
            module_builder.as_(
                builder.tuple(builder.number(1), builder.number(2), builder.number(3)),
                builder.lower(builder.use("nums")),
            ),
        ),
        builder.call(builder.field(builder.use("a"), "push"), builder.number(4)),
        _log(builder, "len", _to_string(builder, builder.field(builder.use("a"), "length"))),
        module_builder.set(total, builder.number(0)),
        builder.foreach(
            builder.use("a"), "el", module_builder.set(total, module_builder.operator_add(total, builder.use("el")))
        ),
        _log(builder, "sum", _to_string(builder, total)),
        _log(
            builder,
            "elem",
            _to_string(
                builder,
                builder.call(
                    builder.field(builder.use("a"), "at"),
                    builder.module_builder.as_(builder.number(1), builder.lower(number)),
                ),
            ),
        ),
        module_builder.set(
            builder.call(
                builder.field(builder.use("a"), "at"), module_builder.as_(builder.number(0), builder.lower(number))
            ),
            builder.number(9),
        ),
        _log(
            builder,
            "set",
            _to_string(
                builder,
                builder.call(
                    builder.field(builder.use("a"), "at"), module_builder.as_(builder.number(0), builder.lower(number))
                ),
            ),
        ),
        builder.let(
            "p",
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
            "q",
            module_builder.as_(
                builder.record(
                    builder.entry("x", builder.number(3)),
                    builder.entry("y", builder.number(4)),
                    builder.entry("next", builder.use("p")),
                ),
                builder.lower(builder.use("point")),
            ),
        ),
        _log(
            builder,
            "point",
            _to_string(
                builder,
                module_builder.operator_add(builder.field(builder.use("p"), "x"), builder.field(builder.use("p"), "y")),
            ),
        ),
        _log(builder, "json", builder.call(builder.lower(builder.use("json")), builder.use("p"))),
        next_of(builder.use("q"), "q.next"),
        next_of(builder.use("p"), "p.next"),
        builder.let("mp", builder.call(builder.lower(builder.use("map_new")), builder.tuple())),
        builder.call(builder.field(builder.use("mp"), "set"), builder.tuple(builder.string("a"), builder.number(5))),
        got("a"),
        got("zz"),
        _log(builder, "size", _to_string(builder, builder.field(builder.use("mp"), "size"))),
        builder.let("b", builder.call(builder.lower(builder.use("u8_new")), builder.number(3))),
        module_builder.set(
            builder.call(
                builder.field(builder.use("b"), "at"), module_builder.as_(builder.number(1), builder.lower(number))
            ),
            builder.number(7),
        ),
        _log(
            builder,
            "u8",
            _to_string(
                builder,
                builder.call(
                    builder.field(builder.use("b"), "at"), module_builder.as_(builder.number(1), builder.lower(number))
                ),
            ),
        ),
        _log(builder, "u8 len", _to_string(builder, builder.field(builder.use("b"), "length"))),
        builder.let(
            "ex",
            builder.call(
                builder.lower(builder.use("expr_add")),
                module_builder.as_(
                    builder.tuple(
                        builder.call(builder.lower(builder.use("expr_lit")), builder.number(2)),
                        builder.call(builder.lower(builder.use("expr_lit")), builder.number(3)),
                    ),
                    builder.lower(builder.use("exprs_t")),
                ),
            ),
        ),
        module_builder.set(total, builder.number(0)),
        builder.match_of(
            builder.use("ex"),
            "xa",
            None,
            ("lit", module_builder.set(total, builder.use("xa"))),
            (
                "add",
                builder.foreach(
                    builder.use("xa"),
                    "xe",
                    builder.match_of(
                        builder.use("xe"),
                        "xl",
                        None,
                        ("lit", module_builder.set(total, module_builder.operator_add(total, builder.use("xl")))),
                        ("add", builder.sequence()),
                    ),
                ),
            ),
        ),
        _log(builder, "expr", _to_string(builder, total)),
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
