"""recursion_test.atz: an llvm app whose dependencies recurse: `fact` calls itself
and `even`/`odd` call each other, declared (`function_declare`) before their bodies are given
(`function_implementation`); the exit status is `fact(4) + 100 * even(10)` = 124."""

from ..llvm.app import AppTest
from ..target_builder import library_function_implementation


def module(builder):
    app = AppTest(builder)
    app.function_type("i32_function_type", ["type_i32"], "type_i32")
    app.top_start()
    llvm = app.target_use()
    lower_use = app.lower_use
    for name in ["fact", "even", "odd"]:
        app.top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(llvm, "function_declare"),
                    builder.record(
                        builder.entry("name", builder.string(name)),
                        builder.entry("parameters", builder.tuple(builder.string("number"))),
                        builder.entry("type", builder.use("i32_function_type")),
                    ),
                ),
            )
        )

    def call_dependency(name, argument):
        return builder.call(lower_use(name), argument)

    def implement(name, body):
        library_function_implementation(builder, app.top, llvm, name, body)

    parameter = builder.use("number")
    implement(
        "fact",
        builder.if_else(
            builder.module_builder.operator_le(parameter, builder.number(1)),
            builder.module_builder.as_(builder.number(1), lower_use("type_i32")),
            builder.module_builder.operator_mul(
                parameter, call_dependency("fact", builder.module_builder.operator_sub(parameter, builder.number(1)))
            ),
        ),
    )
    implement(
        "even",
        builder.if_else(
            builder.equal(parameter, builder.number(0)),
            builder.module_builder.as_(builder.number(1), lower_use("type_i32")),
            call_dependency("odd", builder.module_builder.operator_sub(parameter, builder.number(1))),
        ),
    )
    implement(
        "odd",
        builder.if_else(
            builder.equal(parameter, builder.number(0)),
            builder.module_builder.as_(builder.number(0), lower_use("type_i32")),
            call_dependency("even", builder.module_builder.operator_sub(parameter, builder.number(1))),
        ),
    )
    return app.exit(
        builder.module_builder.operator_add(
            call_dependency("fact", builder.module_builder.as_(builder.number(4), lower_use("type_i32"))),
            builder.module_builder.operator_mul(
                builder.number(100),
                call_dependency("even", builder.module_builder.as_(builder.number(10), lower_use("type_i32"))),
            ),
        )
    )
