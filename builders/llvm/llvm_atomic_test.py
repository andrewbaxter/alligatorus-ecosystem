"""llvm_atomic_test.atz (an llvm app) and llvm_atomic_test_ir.atz (the rendered IR logged, checked by
tests/llvm/llvm_atomic_test_ir.sh): `llvm.atomic_fn`'s five kinds over an i32 global counter: 1000 `rmw add` steps,
an `rmw add` of 0 reading the count (the old value), a `cmpxchg` that exchanges (the compared value is the count) and
one that does not (the old value differs), a `store` of 11, a `fence` and a `load` of it; it prints the four values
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
    top.append(builder.let("ll", builder.call(kit.llvm("new"), builder.tuple())))
    top.append(builder.let("c", builder.import_local("libc", "libc_hosted.atz")))
    top.append(builder.let("type_pointer_i32", kit.pointer_type("type_i32")))
    top.append(builder.let("main_fn_t", kit.function_type([], "type_i32")))
    kit.global_zeroed(top, "counter", "type_i32")
    kit.atomic(top, "add", "rmw", ["t_pi32", "t_i32"], "type_i32", operation="add")
    kit.atomic(top, "swap", "cmpxchg", ["t_pi32", "t_i32", "t_i32"], "type_i32", failure="monotonic")
    kit.atomic(top, "put", "store", ["t_pi32", "t_i32"], "type_void", ordering="release")
    kit.atomic(top, "sync", "fence", [], "type_void")
    kit.atomic(top, "get", "load", ["t_pi32"], "type_i32", ordering="acquire")
    kit.text(top, "s_fmt", "%d %d %d %d\n")
    body = builder.sequence(
        builder.let("cp", kit.global_pointer("counter")),
        kit.set(kit.at(use("cp")), kit.i32(0)),
        kit.for_("i", 0, kit.i32(STEPS), "steps", kit.call("add", use("cp"), kit.i32(1))),
        builder.let("n1", kit.call("add", use("cp"), kit.i32(0))),
        builder.let("old", kit.call("swap", use("cp"), kit.i32(STEPS), kit.i32(EXCHANGED))),
        builder.let("old2", kit.call("swap", use("cp"), kit.i32(STEPS), kit.i32(EXCHANGED + 2))),
        kit.call("put", use("cp"), kit.i32(STORED)),
        kit.call("sync", builder.tuple()),
        builder.let("got", kit.call("get", use("cp"))),
        builder.call(
            kit.lower_field("c", "printf"),
            builder.tuple(kit.c_string("s_fmt"), use("n1"), use("old"), use("old2"), use("got")),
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
                    entry("mod", use("ll")),
                    entry("parameters", builder.tuple()),
                    entry("ty", use("main_fn_t")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(mode, builder, builder.use("platform"), use("ll")))
    return top
