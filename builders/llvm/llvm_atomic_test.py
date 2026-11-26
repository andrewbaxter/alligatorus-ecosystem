"""llvm_atomic_test.atz (an llvm app) and llvm_atomic_test_ir.atz (the rendered IR logged, checked by
tests/llvm/llvm_atomic_test_ir.sh): `llvm.atomic_function`'s five kinds over an i32 global counter: 1000 `rmw add`
steps, an `rmw add` of 0 reading the count (the old value), a `cmpxchg` that exchanges (the compared value is the count)
and one that does not (the old value differs), a `store` of 11, a `fence` and a `load` of it; it prints the four values
read (`1000 1000 7 11`)."""

from .kit import Kit
from ..source_builder import entry
from ..root_mode import APP, platform_let, root_mode_finish

STEPS = 1000
EXCHANGED = 7
STORED = 11


def module(builder, mode=APP):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    use = builder.use
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    top.append(builder.let("libc", builder.import_local("libc", "libc_hosted.atz")))
    top.append(builder.let("type_pointer_i32", kit.pointer_type("type_i32")))
    top.append(builder.let("main_function_type", kit.function_type([], "type_i32")))
    kit.global_zeroed(top, "counter", "type_i32")
    kit.atomic(top, "add", "rmw", ["type_pointer_i32", "type_i32"], "type_i32", operation="add")
    kit.atomic(top, "swap", "cmpxchg", ["type_pointer_i32", "type_i32", "type_i32"], "type_i32", failure="monotonic")
    kit.atomic(top, "put", "store", ["type_pointer_i32", "type_i32"], "type_void", ordering="release")
    kit.atomic(top, "sync", "fence", [], "type_void")
    kit.atomic(top, "get", "load", ["type_pointer_i32"], "type_i32", ordering="acquire")
    kit.text(top, "string_format", "%d %d %d %d\n")
    body = builder.sequence(
        builder.let("counter_pointer", kit.global_pointer("counter")),
        kit.set(kit.at(use("counter_pointer")), kit.i32(0)),
        kit.for_("i", 0, kit.i32(STEPS), "steps", kit.call("add", use("counter_pointer"), kit.i32(1))),
        builder.let("count", kit.call("add", use("counter_pointer"), kit.i32(0))),
        builder.let("old_exchanged", kit.call("swap", use("counter_pointer"), kit.i32(STEPS), kit.i32(EXCHANGED))),
        builder.let("old_unchanged", kit.call("swap", use("counter_pointer"), kit.i32(STEPS), kit.i32(EXCHANGED + 2))),
        kit.call("put", use("counter_pointer"), kit.i32(STORED)),
        kit.call("sync", builder.tuple()),
        builder.let("loaded", kit.call("get", use("counter_pointer"))),
        builder.call(
            kit.lower_field("libc", "printf"),
            builder.tuple(
                kit.c_string("string_format"), use("count"), use("old_exchanged"), use("old_unchanged"), use("loaded")
            ),
        ),
        builder.return_(kit.i32(0)),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    entry("module", use("llvm_module")),
                    entry("parameters", builder.tuple()),
                    entry("type", use("main_function_type")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(mode, builder, builder.use("platform"), use("llvm_module")))
    return top
