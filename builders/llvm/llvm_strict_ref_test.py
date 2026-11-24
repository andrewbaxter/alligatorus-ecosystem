"""llvm-strict-ref-test.atz / llvm-strict-ref-test-ir.atz: a function dependency taken as a value
(`function_to_pointer`, then called through `pointer_to_function`) is defined with its own strictness: `strict_half`
(`function_dependency_strict`) carries `strictfp` and constrains its division, `plain_half` (`function_dependency`) does
neither. The app exits with the number of failed checks; its `-ir` variant logs the IR
(tests/llvm/llvm-strict-ref-test-ir.sh checks each definition).
"""

from .app import fails_check, llvm_setup
from ..root_mode import APP, root_mode_finish

# (binding, factory): the dependencies taken as values.
DEPENDENCIES = [("strict_half", "function_dependency_strict"), ("plain_half", "function_dependency")]


def module(builder, mode=APP):
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("type_f64", builder.field(builder.use("llvm"), "f64")))
    top.append(
        builder.let(
            "type_pointer_void",
            builder.call(builder.field(builder.use("llvm"), "pointer"), builder.field(builder.use("llvm"), "void")),
        )
    )
    for name, parameter_types, result_type in [
        ("half_function_type", ["type_f64"], "type_f64"),
        ("main_function_type", [], "type_i32"),
    ]:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "function"),
                    builder.record(
                        builder.entry("parameters", builder.tuple(*[builder.use(pn) for pn in parameter_types])),
                        builder.entry("return_type", builder.use(result_type)),
                    ),
                ),
            )
        )

    def lower_use(name):
        return builder.lower(builder.use(name))

    def lower_field(base, name):
        return builder.lower(builder.field(builder.use(base), name))

    def convert(function_name, value, to):
        return builder.call(
            lower_field("llvm", function_name), builder.record(builder.entry("value", value), builder.entry("to", to))
        )

    for name, factory in DEPENDENCIES:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), factory),
                    builder.record(
                        builder.entry("name", builder.string(name)),
                        builder.entry("parameters", builder.tuple(builder.string("value"))),
                        builder.entry("type", builder.use("half_function_type")),
                        builder.entry(
                            "body",
                            builder.stage(
                                builder.sequence(
                                    builder.return_(
                                        builder.module_builder.operator_div(builder.use("value"), builder.number(2))
                                    )
                                )
                            ),
                        ),
                    ),
                ),
            )
        )
    check = fails_check(builder)
    checks = []
    for name, _ in DEPENDENCIES:
        pointer_name = name + "_pointer"
        checks.append(
            builder.let(pointer_name, convert("function_to_pointer", lower_use(name), lower_use("type_pointer_void")))
        )
        called = builder.call(
            convert("pointer_to_function", builder.use(pointer_name), lower_use("half_function_type")),
            builder.module_builder.as_(builder.number(5), lower_use("type_f64")),
        )
        checks.append(check(builder.equal(called, builder.number(2.5))))
    body = builder.sequence(
        builder.let("fails", builder.module_builder.as_(builder.number(0), lower_use("type_i32"))),
        *checks,
        builder.return_(builder.use("fails"))
    )
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    builder.entry("module", builder.use("llvm_module")),
                    builder.entry("parameters", builder.tuple()),
                    builder.entry("type", builder.use("main_function_type")),
                    builder.entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(mode, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
