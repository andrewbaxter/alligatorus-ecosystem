"""llvm-strict-ref-test.atz / llvm-strict-ref-test-ir.atz: a function dependency taken as a value (`fn_to_ptr`, then
called through `ptr_to_fn`) is defined with its own strictness: `strict_half` (`func_dep_strict`) carries `strictfp` and
constrains its division, `plain_half` (`func_dep`) does neither. The app exits with the number of failed checks; its
`-ir` variant logs the IR (tests/llvm/llvm-strict-ref-test-ir.sh checks each definition).
"""

from ..apps import fails_check, llvm_setup
from ..root_mode import APP, root_mode_finish

# (binding, factory): the dependencies taken as values.
DEPS = [("strict_half", "func_dep_strict"), ("plain_half", "func_dep")]


def module(e, mode=APP):
    top = []
    llvm_setup(e, top)
    top.append(e.let("t_f64", e.fld(e.v("llvm"), "f64")))
    top.append(e.let("t_pv", e.call(e.fld(e.v("llvm"), "ptr"), e.fld(e.v("llvm"), "void"))))
    for name, params, ret in [("half_fn_t", ["t_f64"], "t_f64"), ("main_fn_t", [], "t_i32")]:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("llvm"), "fn"),
                    e.rec(e.p("params", e.tup(*[e.v(pn) for pn in params])), e.p("ret", e.v(ret))),
                ),
            )
        )

    def lo(name):
        return e.lower(e.v(name))

    def lof(base, name):
        return e.lower(e.fld(e.v(base), name))

    def conv(fn, value, to):
        return e.call(lof("llvm", fn), e.rec(e.p("value", value), e.p("to", to)))

    for name, factory in DEPS:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("llvm"), factory),
                    e.rec(
                        e.p("name", e.s(name)),
                        e.p("params", e.tup(e.s("x"))),
                        e.p("ty", e.v("half_fn_t")),
                        e.p("body", e.stage(e.seq(e.ret(e.mb.operator_div(e.v("x"), e.n(2)))))),
                    ),
                ),
            )
        )
    check = fails_check(e)
    checks = []
    for name, _ in DEPS:
        ptr = name + "_p"
        checks.append(e.let(ptr, conv("fn_to_ptr", lo(name), lo("t_pv"))))
        called = e.call(conv("ptr_to_fn", e.v(ptr), lo("half_fn_t")), e.mb.as_(e.n(5), lo("t_f64")))
        checks.append(check(e.eq(called, e.n(2.5))))
    body = e.seq(e.let("fails", e.mb.as_(e.n(0), lo("t_i32"))), *checks, e.ret(e.v("fails")))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("llvm"), "export_fn"),
                e.rec(
                    e.p("mod", e.v("ll")),
                    e.p("name", e.s("main")),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("main_fn_t")),
                    e.p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(mode, e, e.v("llvm"), e.v("ll")))
    return top
