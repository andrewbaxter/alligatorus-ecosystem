"""json_js_test.atz: json_js.atz under node (tests/json_js/json_js_test.att compares its lines): documents parsed and
echoed compactly through the parser and writer (nesting, escapes both ways, a surrogate pair, UTF-8 text, numbers
kept as their text), malformed documents (their error codes), and the writer's own number pieces (`int`, and a
bigint beyond a double's exact range)."""

from .. import target_builder
from . import json_js

# (document, what the echo prints)
DOCS = [
    ' { "a" : [1, -2.5e3, true, false, null], "b": {"c": "x\\ty"} } ',
    '"\\u00e9\\ud83d\\ude00 \\" \\\\ \\/ \\b\\f\\n\\r\\t\\u0001"',
    '"é😀"',
    "[]",
    "{}",
    '{"a": 1} x',
    '"\\q"',
    "[1, 2",
    '"\\udc00"',
]


def module(builder):
    module_builder = builder.module_builder
    top = [
        builder.let("js", builder.import_local("js", json_js.JS_FILE)),
        builder.let("json_js", builder.import_local("json_js", json_js.FILE)),
        builder.let("js_module", builder.call(builder.field(builder.use("js"), "new"), builder.tuple())),
    ]

    def js_field(name):
        return builder.field(builder.use("js"), name)

    def json_definition(kind, *fields):
        return builder.call(js_field(kind), builder.record(*fields))

    def function_type(parameters, return_type):
        return json_definition(
            "function",
            builder.entry("parameters", builder.tuple(*parameters)),
            builder.entry("return_type", return_type),
        )

    string, number = js_field("string"), js_field("number")
    top.append(
        builder.let(
            "log",
            json_definition(
                "global_function",
                builder.entry("name", builder.string("console.log")),
                builder.entry("type", function_type([string], js_field("void"))),
            ),
        )
    )
    top.append(
        builder.let(
            "number_string",
            json_definition(
                "global_function",
                builder.entry("name", builder.string("String")),
                builder.entry("type", function_type([number], string)),
            ),
        )
    )

    def lowered(name):
        return builder.lower(builder.use(name))

    def text_constant(text):
        return module_builder.as_(builder.string(text), builder.lower(string))

    def piece(name, *arguments):
        return builder.entry(
            name,
            builder.call(builder.field(builder.use("writer"), name), arguments[0] if arguments else builder.tuple()),
        )

    echo_body = builder.sequence(
        builder.let(
            "parser",
            builder.call(builder.lower(builder.field(builder.use("json_js"), "parser", "new")), builder.use("text")),
        ),
        builder.let(
            "writer",
            builder.call(builder.lower(builder.field(builder.use("json_js"), "writer", "new")), builder.tuple()),
        ),
        builder.return_(
            builder.module_builder.labeled(
                "doc",
                builder.module_builder.loop(
                    builder.match_of(
                        builder.call(builder.field(builder.use("parser"), "next"), builder.tuple()),
                        "event",
                        None,
                        builder.entry(
                            "end",
                            builder.module_builder.return_to(
                                "doc", builder.call(builder.field(builder.use("writer"), "text"), builder.tuple())
                            ),
                        ),
                        builder.entry(
                            "error",
                            builder.module_builder.return_to(
                                "doc",
                                module_builder.operator_add(
                                    text_constant("json error "),
                                    builder.call(lowered("number_string"), builder.use("event")),
                                ),
                            ),
                        ),
                        piece("null"),
                        piece("bool", builder.use("event")),
                        piece("number", builder.use("event")),
                        piece("string", builder.use("event")),
                        piece("key", builder.use("event")),
                        piece("object_begin"),
                        piece("object_end"),
                        piece("array_begin"),
                        piece("array_end"),
                    )
                ),
            )
        ),
    )
    top.append(
        builder.let(
            "echo",
            json_definition(
                "function_declare",
                builder.entry("name", builder.string("echo")),
                builder.entry("parameters", builder.tuple(builder.string("text"))),
                builder.entry("type", function_type([string], string)),
            ),
        )
    )
    top.append(
        builder.let(
            "echo",
            json_definition(
                "function_implementation",
                builder.entry("dependency", builder.use("echo")),
                builder.entry("body", builder.stage(echo_body)),
            ),
        )
    )
    staged = [builder.call(lowered("log"), builder.call(lowered("echo"), text_constant(doc))) for doc in DOCS]
    staged += [
        builder.let(
            "number_writer",
            builder.call(builder.lower(builder.field(builder.use("json_js"), "writer", "new")), builder.tuple()),
        ),
        builder.call(builder.field(builder.use("number_writer"), "array_begin"), builder.tuple()),
        builder.call(
            builder.field(builder.use("number_writer"), "int"),
            module_builder.as_(builder.number(42), builder.lower(number)),
        ),
        builder.call(
            builder.field(builder.use("number_writer"), "int"),
            module_builder.as_(builder.number(-0.5), builder.lower(number)),
        ),
        # 2^53 + 1, summed at run time (a literal is a double: it cannot hold the value)
        builder.let("big", module_builder.as_(builder.number(9007199254740992), builder.lower(js_field("bigint")))),
        builder.call(
            builder.field(builder.use("number_writer"), "bigint"),
            module_builder.operator_add(
                builder.use("big"), module_builder.as_(builder.number(1), builder.lower(js_field("bigint")))
            ),
        ),
        builder.call(builder.field(builder.use("number_writer"), "array_end"), builder.tuple()),
        builder.call(
            lowered("log"), builder.call(builder.field(builder.use("number_writer"), "text"), builder.tuple())
        ),
    ]
    top.append(
        target_builder.module_must(
            builder, builder.call_method(builder.use("js_module"), "run", builder.stage(builder.sequence(*staged)))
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
                module_builder.builtin("app"),
                builder.record(
                    builder.entry(
                        "executor", builder.option_some(module_builder.types_string(), builder.string("node"))
                    ),
                    builder.entry(
                        "bytes", builder.call(module_builder.eval_str_utf8(), builder.field(builder.use("out"), "js"))
                    ),
                ),
            )
        )
    )
    return top
