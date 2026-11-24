"""js_declarations_test.atz (`declarations`) and js_declarations_app_test.atz: a declarations module exporting a js
object type that refers to itself (`Node.parent: Node | null`), and an app importing it
(tests/javascript/js_declarations_app_test.att runs it under node), so a cyclic declaration crosses a module
boundary."""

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


def module(builder, part):
    top = []
    top.append(builder.let("js", builder.import_local("js", "js_es2020.atz")))
    if part == "declarations":
        top.append(builder.let("node", _js_define(builder, "object", builder.entry("name", builder.string("Node")))))
        top.append(
            builder.let(
                "parent_type",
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
                        builder.entry("parent", builder.use("parent_type")),
                    ),
                ),
                builder.entry("methods", builder.record()),
            )
        )
        top.append(builder.return_(builder.record(builder.entry("node", builder.use("node")))))
        return top
    top.append(builder.let("declarations", builder.import_local("declarations", "js_declarations_test.atz")))
    top.append(builder.let("js_module", builder.call(_js_field(builder, "new"), builder.tuple())))
    string = _js_field(builder, "string")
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
    node = builder.lower(builder.field(builder.use("declarations"), "node"))

    def parent_of(child):
        return builder.match_of(
            builder.field(child, "parent"),
            "parent",
            None,
            (
                "node",
                builder.call(
                    builder.lower(builder.use("log")),
                    builder.module_builder.operator_add(
                        builder.module_builder.as_(builder.string("parent "), builder.lower(string)),
                        builder.field(builder.use("parent"), "name"),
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
            "root_node",
            builder.module_builder.as_(
                builder.record(builder.entry("name", builder.string("a")), builder.entry("parent", builder.tuple())),
                node,
            ),
        ),
        builder.let(
            "child_node",
            builder.module_builder.as_(
                builder.record(
                    builder.entry("name", builder.string("b")), builder.entry("parent", builder.use("root_node"))
                ),
                node,
            ),
        ),
        parent_of(builder.use("child_node")),
        parent_of(builder.use("root_node")),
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
