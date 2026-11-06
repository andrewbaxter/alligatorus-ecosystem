"""recursion-test.atz (llvm) / recursion-test-wasm.atz (wasi): apps whose dependencies recurse: `fact` calls itself
and `even`/`odd` call each other, declared (`func_declare`) before their bodies are given (`func_impl`); the exit
status is `fact(4) + 100 * even(10)` = 124."""

from ..apps import AppTest
from ..target_mb import lib_func_impl


def module(e, kind):
    app = AppTest(e, kind)
    app.fn_type("i32_fn_t", ["t_i32"], "t_i32")
    app.lower()
    lib = app.lib_v()
    lo = app.lo
    for name in ["fact", "even", "odd"]:
        app.top.append(
            e.let(
                name,
                e.call(
                    e.fld(lib, "func_declare"),
                    e.rec(
                        e.p("name", e.s(name)),
                        e.p("params", e.tup(e.s("n"))),
                        e.p("ty", e.v("i32_fn_t")),
                    ),
                ),
            )
        )

    def dcall(name, arg):
        return e.call(lo(name), arg)

    def impl(name, body):
        lib_func_impl(e, app.top, lib, name, body)

    n = e.v("n")
    impl(
        "fact",
        e.if_else(
            e.mb.operator_le(n, e.n(1)),
            e.mb.as_(e.n(1), lo("t_i32")),
            e.mb.operator_mul(n, dcall("fact", e.mb.operator_sub(n, e.n(1)))),
        ),
    )
    impl(
        "even",
        e.if_else(
            e.eq(n, e.n(0)),
            e.mb.as_(e.n(1), lo("t_i32")),
            dcall("odd", e.mb.operator_sub(n, e.n(1))),
        ),
    )
    impl(
        "odd",
        e.if_else(
            e.eq(n, e.n(0)),
            e.mb.as_(e.n(0), lo("t_i32")),
            dcall("even", e.mb.operator_sub(n, e.n(1))),
        ),
    )
    return app.exit(
        e.mb.operator_add(
            dcall("fact", e.mb.as_(e.n(4), lo("t_i32"))),
            e.mb.operator_mul(e.n(100), dcall("even", e.mb.as_(e.n(10), lo("t_i32")))),
        )
    )
