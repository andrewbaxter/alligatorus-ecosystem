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
    k = Kit(builder)
    top = []
    k.bind(top)
    v = builder.use
    top.append(builder.let("ll", builder.call(k.llvm("new"), builder.tuple())))
    top.append(builder.let("c", builder.import_local("libc", "libc_hosted.atz")))
    top.append(builder.let("type_pointer_i32", k.pointer_type("type_i32")))
    top.append(builder.let("main_fn_t", k.function_type([], "type_i32")))
    k.global_zeroed(top, "counter", "type_i32")
    k.atomic(top, "add", "rmw", ["t_pi32", "t_i32"], "type_i32", op="add")
    k.atomic(top, "swap", "cmpxchg", ["t_pi32", "t_i32", "t_i32"], "type_i32", failure="monotonic")
    k.atomic(top, "put", "store", ["t_pi32", "t_i32"], "type_void", ordering="release")
    k.atomic(top, "sync", "fence", [], "type_void")
    k.atomic(top, "get", "load", ["t_pi32"], "type_i32", ordering="acquire")
    k.text(top, "s_fmt", "%d %d %d %d\n")
    body = builder.sequence(
        builder.let("cp", k.global_pointer("counter")),
        k.set(k.at(v("cp")), k.i32(0)),
        k.for_("i", 0, k.i32(STEPS), "steps", k.call("add", v("cp"), k.i32(1))),
        builder.let("n1", k.call("add", v("cp"), k.i32(0))),
        builder.let("old", k.call("swap", v("cp"), k.i32(STEPS), k.i32(EXCHANGED))),
        builder.let("old2", k.call("swap", v("cp"), k.i32(STEPS), k.i32(EXCHANGED + 2))),
        k.call("put", v("cp"), k.i32(STORED)),
        k.call("sync", builder.tuple()),
        builder.let("got", k.call("get", v("cp"))),
        builder.call(
            k.lower_field("c", "printf"), builder.tuple(k.c_string("s_fmt"), v("n1"), v("old"), v("old2"), v("got"))
        ),
        builder.return_(k.i32(0)),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    entry("mod", v("ll")),
                    entry("parameters", builder.tuple()),
                    entry("ty", v("main_fn_t")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(mode, builder, builder.use("platform"), v("ll")))
    return top
