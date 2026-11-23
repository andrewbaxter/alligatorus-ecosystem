"""js-decls-test.atz (`decls`) and js-decls-app-test.atz: a declarations module exporting a js object type that refers
to itself (`Node.parent: Node | null`), and an app importing it (tests/javascript/js-decls-app-test.att runs it under
node), so a cyclic declaration crosses a module boundary."""

from .. import target_mb as tm


def _jsf(builder, name):
    return builder.field(builder.use("js"), name)


def _def(builder, kind, *fields):
    return builder.call(_jsf(builder, kind), builder.record(*fields))


def _fn(builder, params, ret):
    return _def(builder, "fn", builder.entry("params", builder.tuple(*params)), builder.entry("ret", ret))


def module(builder, part):
    top = []
    top.append(builder.let("js", builder.import_local("js", "js-es2020.atz")))
    if part == "decls":
        top.append(builder.let("node", _def(builder, "object", builder.entry("name", builder.string("Node")))))
        top.append(
            builder.let(
                "parent_t",
                _def(
                    builder,
                    "union",
                    builder.entry("node", builder.use("node")),
                    builder.entry("none", _jsf(builder, "null")),
                ),
            )
        )
        top.append(
            _def(
                builder,
                "members",
                builder.entry("object", builder.use("node")),
                builder.entry(
                    "fields",
                    builder.record(
                        builder.entry("name", _jsf(builder, "string")), builder.entry("parent", builder.use("parent_t"))
                    ),
                ),
                builder.entry("methods", builder.record()),
            )
        )
        top.append(builder.return_(builder.record(builder.entry("node", builder.use("node")))))
        return top
    top.append(builder.let("decls", builder.import_local("decls", "js-decls-test.atz")))
    top.append(builder.let("m", builder.call(_jsf(builder, "new"), builder.tuple())))
    string = _jsf(builder, "string")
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
    node = builder.lower(builder.field(builder.use("decls"), "node"))

    def parent_of(n):
        return builder.match_of(
            builder.field(n, "parent"),
            "p",
            None,
            (
                "node",
                builder.call(
                    builder.lower(builder.use("log")),
                    builder.module_builder.operator_add(
                        builder.module_builder.as_(builder.string("parent "), builder.lower(string)),
                        builder.field(builder.use("p"), "name"),
                    ),
                ),
            ),
            (
                "none",
                builder.call(
                    builder.lower(builder.use("log")),
                    builder.module_builder.as_(builder.string("root"), builder.lower(string)),
                ),
            ),
        )

    staged = builder.sequence(
        builder.let(
            "a",
            builder.module_builder.as_(
                builder.record(builder.entry("name", builder.string("a")), builder.entry("parent", builder.tuple())),
                node,
            ),
        ),
        builder.let(
            "b",
            builder.module_builder.as_(
                builder.record(builder.entry("name", builder.string("b")), builder.entry("parent", builder.use("a"))),
                node,
            ),
        ),
        parent_of(builder.use("b")),
        parent_of(builder.use("a")),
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
