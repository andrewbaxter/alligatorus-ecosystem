"""vec-trap.atz: an llvm app that indexes an empty vec, which must trap (the process ends with a non-zero status). It
prints nothing, since buffered stdout is lost in the trap."""

from ..root_mode import APP, root_mode_finish
from ..llvm.app import llvm_setup, llvm_top_start


def module(builder):
    setup = []
    llvm_setup(builder, setup)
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

    top = []
    llvm_top_start(builder, top, setup)
    top.append(builder.let("vec", builder.import_local("vec", "vec-llvm.atz")))
    top.append(builder.let("ints", builder.call(builder.field(builder.use("vec"), "type"), builder.use("type_i32"))))
    for member in ["type", "new"]:
        top.append(builder.let("ints_" + member, builder.field(builder.use("ints"), member)))
    body = builder.sequence(
        builder.let("empty", builder.call(builder.lower(builder.use("ints_new")), builder.tuple())),
        builder.let("element", builder.call(builder.field(builder.use("empty"), "at"), builder.number(0))),
        builder.return_(builder.use("element")),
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
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
