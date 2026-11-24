"""readonly_test.atz / readonly_test_error_readonly.atz / readonly_test_error_sealed.atz: llvm apps exercising
readonly.atz. The app reads a read-only value and a sealed value (assigned, then sealed) and prints `ok`; the error
modules assign a read-only value, and a sealed value after sealing, which must fail to compile."""

from ..root_mode import APP, root_mode_finish
from ..llvm.app import llvm_setup, llvm_top_start
from .. import target_builder

ERROR_READONLY = "error_readonly"
ERROR_SEALED = "error_sealed"


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder, mode):
    setup = []
    llvm_setup(builder, setup)
    setup.append(builder.let("readonly", builder.import_local("readonly", "readonly.atz")))
    setup.append(
        builder.let(
            "main_function_type",
            builder.call(
                builder.field(builder.use("llvm"), "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple()), builder.entry("return_type", builder.use("type_i32"))
                ),
            ),
        )
    )
    setup.append(
        builder.let(
            "readonly_i32", builder.call(builder.field(builder.use("readonly"), "type"), builder.use("type_i32"))
        )
    )
    setup.append(
        builder.let(
            "sealed_i32", builder.call(builder.field(builder.use("readonly"), "sealed"), builder.use("type_i32"))
        )
    )

    top = []
    llvm_top_start(builder, top, setup)
    puts = builder.lower(builder.field(builder.use("libc"), "puts"))
    for name, text in [("text_ok", "ok"), ("text_bad", "bad")]:
        top.append(builder.let(name, builder.call_method(builder.use("llvm_module"), "c_string", builder.string(text))))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), _lower_use(builder, "type_i32"))

    common = [
        builder.let("readonly_value", builder.module_builder.as_(i32(5), _lower_use(builder, "readonly_i32"))),
        builder.let("sealed_value", builder.module_builder.as_(i32(1), _lower_use(builder, "sealed_i32"))),
        builder.module_builder.set(builder.use("sealed_value"), i32(7)),
        builder.call(builder.field(builder.use("sealed_value"), "seal"), builder.tuple()),
    ]
    if mode == APP:
        body = builder.sequence(
            *common,
            # both read as i32 (a read-only field is plain `final`: reads are the inner value)
            builder.if_else(
                builder.equal(
                    builder.module_builder.operator_add(
                        builder.module_builder.as_(builder.use("readonly_value"), _lower_use(builder, "type_i32")),
                        builder.module_builder.as_(builder.use("sealed_value"), _lower_use(builder, "type_i32")),
                    ),
                    builder.number(12),
                ),
                builder.call(puts, _lower_use(builder, "text_ok")),
                builder.call(puts, _lower_use(builder, "text_bad")),
            ),
            builder.return_(i32(0)),
        )
    elif mode == ERROR_READONLY:
        body = builder.sequence(
            *common, builder.module_builder.set(builder.use("readonly_value"), i32(6)), builder.return_(i32(0))
        )
    elif mode == ERROR_SEALED:
        body = builder.sequence(
            *common, builder.module_builder.set(builder.use("sealed_value"), i32(8)), builder.return_(i32(0))
        )
    else:
        raise AssertionError(mode)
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
    if mode == APP:
        top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    else:
        top.append(
            builder.call(
                builder.module_builder.log(),
                builder.field(
                    target_builder.module_must(
                        builder, builder.call_method_no_argument(builder.use("llvm_module"), "render")
                    ),
                    "ir",
                ),
            )
        )
    return top
