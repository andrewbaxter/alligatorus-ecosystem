"""js_reference_test.atz: the compiler's reference aspect on the js target (the value model,
docs/borrows-per-target-2026-11-20.md), through reference_test_library.atz's const functions
(builders/core/reference_test.py): the shared read of a number binding is its value (`shared 5`); the assignment through
a mutable reference lands in the binding (`assign 7`); a kept mutable reference to an object is the object, a field
written through it is seen through the binding (`field 11`). js_fail_reference.atz: a kept mutable reference to a number
binding is refused (build_fail).
"""

from .. import target_builder
from .js_test_builder import log_number as _log

TEST = "test"
FAIL = "fail"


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


def _bytes_type(builder):
    return builder.call(builder.module_builder.types_array(), builder.module_builder.types_byte())


def _utf8(builder, text):
    return builder.call(builder.module_builder.eval_str_utf8(), text)


def module(builder, kind):
    top = []
    top.append(builder.let("js", builder.import_local("js", "js_es2020.atz")))
    top.append(builder.let("library", builder.import_local("library", "reference_test_library.atz")))
    top.append(builder.let("js_module", builder.call(_js_field(builder, "new"), builder.tuple())))
    number, string = _js_field(builder, "number"), _js_field(builder, "string")
    top.append(builder.let("point", _js_define(builder, "object", builder.entry("name", builder.string("Point")))))
    top.append(
        _js_define(
            builder,
            "members",
            builder.entry("object", builder.use("point")),
            builder.entry("fields", builder.record(builder.entry("x", number))),
            builder.entry("methods", builder.record()),
        )
    )
    for name, js_name, type_ in [
        ("log", "console.log", _function_type(builder, [string], _js_field(builder, "void"))),
        ("to_string", "String", _function_type(builder, [number], string)),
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
    shared_read, keep_mutable, assign_through = [
        builder.lower(builder.field(builder.use("library"), field_name))
        for field_name in ["shared_read", "keep_mutable", "assign_through"]
    ]
    statements = [
        builder.let("number", builder.module_builder.as_(builder.number(5), builder.lower(number))),
        _log(builder, "shared", builder.call(shared_read, builder.use("number"))),
        builder.let("assigned", builder.call(assign_through, builder.use("number"))),
        _log(builder, "assign", builder.use("number")),
        _log(builder, "through", builder.use("assigned")),
    ]
    if kind == FAIL:
        # a kept mutable reference to a slot value: refused
        statements.append(builder.let("kept", builder.call(keep_mutable, builder.use("number"))))
    statements += [
        builder.let(
            "point_value",
            builder.module_builder.as_(
                builder.record(builder.entry("x", builder.number(1))), builder.lower(builder.use("point"))
            ),
        ),
        builder.module_builder.set(
            builder.field(builder.call(keep_mutable, builder.use("point_value")), "x"), builder.number(11)
        ),
        _log(builder, "field", builder.field(builder.use("point_value"), "x")),
    ]
    top.append(
        target_builder.module_must(
            builder, builder.call_method(builder.use("js_module"), "run", builder.stage(builder.sequence(*statements)))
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
