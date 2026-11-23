"""readonly-test.atz / readonly-test-err-ro.atz / readonly-test-err-sealed.atz: llvm apps exercising readonly.atz.
The app reads a read-only value and a sealed value (assigned, then sealed) and prints `ok`; the err modules assign a
read-only value, and a sealed value after sealing, which must fail to compile."""

from ..root_mode import APP, root_mode_finish
from ..llvm.app import llvm_setup, llvm_top
from .. import target_mb

ERR_READONLY = "err_ro"
ERR_SEALED = "err_sealed"


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder, mode):
    setup = []
    llvm_setup(builder, setup)
    setup.append(builder.let("readonly", builder.import_local("readonly", "readonly.atz")))
    setup.append(
        builder.let(
            "main_fn_t",
            builder.call(
                builder.field(builder.use("llvm"), "fn"),
                builder.record(builder.entry("params", builder.tuple()), builder.entry("ret", builder.use("t_i32"))),
            ),
        )
    )
    setup.append(
        builder.let("ro_i32", builder.call(builder.field(builder.use("readonly"), "type"), builder.use("t_i32")))
    )
    setup.append(
        builder.let("sealed_i32", builder.call(builder.field(builder.use("readonly"), "sealed"), builder.use("t_i32")))
    )

    top = []
    llvm_top(builder, top, setup)
    puts = builder.lower(builder.field(builder.use("c"), "puts"))
    for name, text in [("s_ok", "ok"), ("s_bad", "bad")]:
        top.append(builder.let(name, builder.call_method(builder.use("ll"), "cstr", builder.string(text))))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), _lower_use(builder, "t_i32"))

    common = [
        builder.let("r", builder.module_builder.as_(i32(5), _lower_use(builder, "ro_i32"))),
        builder.let("s", builder.module_builder.as_(i32(1), _lower_use(builder, "sealed_i32"))),
        builder.module_builder.set(builder.use("s"), i32(7)),
        builder.call(builder.field(builder.use("s"), "seal"), builder.tuple()),
    ]
    if mode == APP:
        body = builder.sequence(
            *common,
            # both read as i32 (a read-only field is plain `final`: reads are the inner value)
            builder.if_else(
                builder.equal(
                    builder.module_builder.operator_add(
                        builder.module_builder.as_(builder.use("r"), _lower_use(builder, "t_i32")),
                        builder.module_builder.as_(builder.use("s"), _lower_use(builder, "t_i32")),
                    ),
                    builder.number(12),
                ),
                builder.call(puts, _lower_use(builder, "s_ok")),
                builder.call(puts, _lower_use(builder, "s_bad")),
            ),
            builder.return_(i32(0)),
        )
    elif mode == ERR_READONLY:
        body = builder.sequence(*common, builder.module_builder.set(builder.use("r"), i32(6)), builder.return_(i32(0)))
    elif mode == ERR_SEALED:
        body = builder.sequence(*common, builder.module_builder.set(builder.use("s"), i32(8)), builder.return_(i32(0)))
    else:
        raise AssertionError(mode)
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    builder.entry("mod", builder.use("ll")),
                    builder.entry("params", builder.tuple()),
                    builder.entry("ty", builder.use("main_fn_t")),
                    builder.entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    if mode == APP:
        top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    else:
        top.append(
            builder.call(
                builder.module_builder.log(),
                builder.field(
                    target_mb.module_must(builder, builder.call_method_no_argument(builder.use("ll"), "render")), "ir"
                ),
            )
        )
    return top
