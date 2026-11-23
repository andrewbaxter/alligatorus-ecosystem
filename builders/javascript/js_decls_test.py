"""js-decls-test.atz (`decls`) and js-decls-app-test.atz: a declarations module exporting a js object type that refers
to itself (`Node.parent: Node | null`), and an app importing it (tests/javascript/js-decls-app-test.att runs it under
node), so a cyclic declaration crosses a module boundary."""

from .. import target_mb as tm


def _js_field(builder, name):
    return builder.field(builder.use("js"), name)


def _js_define(builder, kind, *fields):
    return builder.call(_js_field(builder, kind), builder.record(*fields))


def _function_type(builder, parameters, return_type):
    return _js_define(
        builder, "fn", builder.entry("params", builder.tuple(*parameters)), builder.entry("ret", return_type)
    )


def module(builder, part):
    top = []
    top.append(builder.let("js", builder.import_local("js", "js-es2020.atz")))
    if part == "decls":
        top.append(builder.let("node", _js_define(builder, "object", builder.entry("name", builder.string("Node")))))
        top.append(
            builder.let(
                "parent_t",
                _js_define(
                    builder,
                    "union",
                    builder.entry("node", builder.use("node")),
                    builder.entry("none", _js_field(builder, "null")),
                ),
            )
        )
        top.append(
            _js_define(
                builder,
                "members",
                builder.entry("object", builder.use("node")),
                builder.entry(
                    "fields",
                    builder.record(
                        builder.entry("name", _js_field(builder, "string")),
                        builder.entry("parent", builder.use("parent_t")),
                    ),
                ),
                builder.entry("methods", builder.record()),
            )
        )
        top.append(builder.return_(builder.record(builder.entry("node", builder.use("node")))))
        return top
    top.append(builder.let("decls", builder.import_local("decls", "js-decls-test.atz")))
    top.append(builder.let("m", builder.call(_js_field(builder, "new"), builder.tuple())))
    string = _js_field(builder, "string")
    top.append(
        builder.let(
            "log",
            _js_define(
                builder,
                "global_fn",
                builder.entry("name", builder.string("console.log")),
                builder.entry("ty", _function_type(builder, [string], _js_field(builder, "void"))),
            ),
        )
    )
    node = builder.lower(builder.field(builder.use("decls"), "node"))

    def parent_of(child):
        return builder.match_of(
            builder.field(child, "parent"),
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
