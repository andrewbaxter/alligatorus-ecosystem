"""recursion-test.atz: an llvm app whose dependencies recurse: `fact` calls itself
and `even`/`odd` call each other, declared (`func_declare`) before their bodies are given (`func_impl`); the exit
status is `fact(4) + 100 * even(10)` = 124."""

from ..llvm.app import AppTest
from ..target_mb import library_function_implementation


def module(builder):
    app = AppTest(builder)
    app.fn_type("i32_fn_t", ["t_i32"], "t_i32")
    app.lower()
    lib = app.lib_v()
    lo = app.lo
    for name in ["fact", "even", "odd"]:
        app.top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(lib, "func_declare"),
                    builder.record(
                        builder.entry("name", builder.string(name)),
                        builder.entry("params", builder.tuple(builder.string("n"))),
                        builder.entry("ty", builder.use("i32_fn_t")),
                    ),
                ),
            )
        )

    def dcall(name, arg):
        return builder.call(lo(name), arg)

    def impl(name, body):
        library_function_implementation(builder, app.top, lib, name, body)

    n = builder.use("n")
    impl(
        "fact",
        builder.if_else(
            builder.module_builder.operator_le(n, builder.number(1)),
            builder.module_builder.as_(builder.number(1), lo("t_i32")),
            builder.module_builder.operator_mul(
                n, dcall("fact", builder.module_builder.operator_sub(n, builder.number(1)))
            ),
        ),
    )
    impl(
        "even",
        builder.if_else(
            builder.equal(n, builder.number(0)),
            builder.module_builder.as_(builder.number(1), lo("t_i32")),
            dcall("odd", builder.module_builder.operator_sub(n, builder.number(1))),
        ),
    )
    impl(
        "odd",
        builder.if_else(
            builder.equal(n, builder.number(0)),
            builder.module_builder.as_(builder.number(0), lo("t_i32")),
            dcall("even", builder.module_builder.operator_sub(n, builder.number(1))),
        ),
    )
    return app.exit(
        builder.module_builder.operator_add(
            dcall("fact", builder.module_builder.as_(builder.number(4), lo("t_i32"))),
            builder.module_builder.operator_mul(
                builder.number(100), dcall("even", builder.module_builder.as_(builder.number(10), lo("t_i32")))
            ),
        )
    )
