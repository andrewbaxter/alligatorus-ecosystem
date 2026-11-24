"""public-test.atz: an llvm app over the public memory surface alone (destructor.atz, lifetimes.atz, a container
library's owning constructor): an owned vec made by its constructor, filled, read through its shared and mutable
borrow types (the vec type's `ref`/`mut`) and dropped at the end; the exit status is the number of failed
checks. Its builder is not one of registry.py's `SYS_IMPORTERS`: it could not import the sys files.

ERROR_<name> builds one use of the sys-only surface, which the public surface refuses (the build fails): adopting a
raw value as an owned one (`adopt`: `destructor.adopt` of the vec type), making an owned type over a raw under
(`type`: `destructor.type`), and reading the raw pointer out of an owned vec (`raw`: `values.raw()`) or giving up its
ownership (`forget`: `values.forget()`), the fields only the sys surface's keys name."""

from ..llvm.app import llvm_check, llvm_fails_body, llvm_setup, llvm_top_start, main_function
from ..root_mode import APP, root_mode_finish

ERROR_STEPS = ["adopt", "type", "raw", "forget"]


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder, mode=APP):
    error = mode.removeprefix("error_") if mode.startswith("error_") else None
    setup = []
    llvm_setup(builder, setup)
    setup.append(builder.let("type_void", builder.field(builder.use("llvm"), "void")))
    setup.append(
        builder.let(
            "type_pointer_void", builder.call(builder.field(builder.use("llvm"), "pointer"), builder.use("type_void"))
        )
    )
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
    setup.append(builder.let("destructor", builder.import_local("destructor", "destructor.atz")))
    setup.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes.atz")))
    setup.append(builder.let("vec", builder.import_local("vec", "vec-llvm.atz")))
    setup.append(builder.let("ints", builder.call(builder.field(builder.use("vec"), "type"), builder.use("type_i32"))))
    for name, field in [("ints_type", "type"), ("ints_new", "new"), ("ints_reference", "ref"), ("ints_mutable", "mut")]:
        setup.append(builder.let(name, builder.field(builder.use("ints"), field)))
    if error == "adopt":
        setup.append(
            builder.let(
                "ints_owned", builder.call(builder.field(builder.use("destructor"), "adopt"), builder.use("ints_type"))
            )
        )
    elif error == "type":
        setup.append(
            builder.let(
                "block",
                builder.call(
                    builder.field(builder.use("destructor"), "type"),
                    builder.record(
                        builder.entry("under", builder.use("type_pointer_void")),
                        builder.entry("destroy", builder.stage(builder.tuple())),
                    ),
                ),
            )
        )
    top = []
    printf = llvm_top_start(builder, top, setup)
    check = llvm_check(builder, printf, lambda name: _lower_use(builder, name))

    def method(receiver, name, *arguments):
        return builder.call(
            builder.field(builder.use(receiver), name),
            arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        )

    statements = [
        builder.let("values", builder.call(_lower_use(builder, "ints_new"), builder.tuple())),
        method("values", "push", builder.number(3)),
        method("values", "push", builder.number(4)),
        builder.sequence(
            builder.let(
                "values_mutable", builder.module_builder.as_(builder.use("values"), _lower_use(builder, "ints_mutable"))
            ),
            method("values_mutable", "push", builder.number(5)),
        ),
        builder.sequence(
            builder.let(
                "values_reference",
                builder.module_builder.as_(builder.use("values"), _lower_use(builder, "ints_reference")),
            ),
            check(builder.equal(builder.field(builder.use("values_reference"), "len"), builder.number(3))),
            check(builder.equal(method("values_reference", "at", builder.number(2)), builder.number(5))),
        ),
    ]
    if error == "raw":
        statements.append(builder.let("pointer", method("values", "raw", builder.tuple())))
    elif error == "forget":
        statements.append(builder.let("pointer", method("values", "forget", builder.tuple())))
    top.append(
        main_function(
            builder,
            "llvm_module",
            "main_function_type",
            llvm_fails_body(builder, statements, lambda name: _lower_use(builder, name)),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
