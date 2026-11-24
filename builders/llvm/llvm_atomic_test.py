"""llvm-atomic-test.atz (an llvm app) and llvm-atomic-test-ir.atz (the rendered IR logged, checked by
tests/llvm/llvm-atomic-test-ir.sh): `llvm.atomic_fn`'s five kinds over an i32 global counter: 1000 `rmw add` steps,
an `rmw add` of 0 reading the count (the old value), a `cmpxchg` that exchanges (the compared value is the count) and
one that does not (the old value differs), a `store` of 11, a `fence` and a `load` of it; it prints the four values
read (`1000 1000 7 11`)."""

from .kit import Kit
from ..eco_mb import p
from ..root_mode import APP, platform_let, root_mode_finish

STEPS = 1000
EXCHANGED = 7
STORED = 11


def module(e, mode=APP):
    k = Kit(e)
    top = []
    k.bind(top)
    v = e.v
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    top.append(e.let("c", e.import_local("libc", "libc-hosted.atz")))
    top.append(e.let("t_pi32", k.ptr_t("t_i32")))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))
    k.global_(top, "counter", "t_i32")
    k.atomic(top, "add", "rmw", ["t_pi32", "t_i32"], "t_i32", op="add")
    k.atomic(top, "swap", "cmpxchg", ["t_pi32", "t_i32", "t_i32"], "t_i32", failure="monotonic")
    k.atomic(top, "put", "store", ["t_pi32", "t_i32"], "t_void", ordering="release")
    k.atomic(top, "sync", "fence", [], "t_void")
    k.atomic(top, "get", "load", ["t_pi32"], "t_i32", ordering="acquire")
    k.text(top, "s_fmt", "%d %d %d %d\n")
    body = e.seq(
        e.let("cp", k.gptr("counter")),
        k.set(k.at(v("cp")), k.i32(0)),
        k.for_("i", 0, k.i32(STEPS), "steps", k.call("add", v("cp"), k.i32(1))),
        e.let("n1", k.call("add", v("cp"), k.i32(0))),
        e.let("old", k.call("swap", v("cp"), k.i32(STEPS), k.i32(EXCHANGED))),
        e.let("old2", k.call("swap", v("cp"), k.i32(STEPS), k.i32(EXCHANGED + 2))),
        k.call("put", v("cp"), k.i32(STORED)),
        k.call("sync", e.tup()),
        e.let("got", k.call("get", v("cp"))),
        e.call(k.lof("c", "printf"), e.tup(k.cstr("s_fmt"), v("n1"), v("old"), v("old2"), v("got"))),
        e.ret(k.i32(0)),
    )
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(p("mod", v("ll")), p("params", e.tup()), p("ty", v("main_fn_t")), p("body", e.stage(body))),
            ),
        )
    )
    top.append(root_mode_finish(mode, e, e.v("platform"), v("ll")))
    return top
