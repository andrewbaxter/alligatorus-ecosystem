"""llvm-record-test.atz: an app checking the llvm target's composites: a record literal whose fields are llvm values
is an `llvm.record` value (a named aggregate: bound, projected by name, passed and returned whole), a literal mixing
llvm values and constants holds the constants in its type, a constant record casts to a record type, and a tuple
literal of llvm values is an `llvm.tuple` value without a cast; the exit status is the number of failed checks.
"""

from ..root_mode import APP, root_mode_finish
from ..target_mb import lib_func_impl
from ..apps import fails_check, llvm_setup


def module(e):
    top = []
    llvm_setup(e, top)
    top.append(
        e.let(
            "pt_t",
            e.call(
                e.fld(e.v("llvm"), "record"),
                e.rec(e.p("x", e.v("t_i32")), e.p("y", e.v("t_i32"))),
            ),
        )
    )
    top.append(
        e.let(
            "pair_t",
            e.call(e.fld(e.v("llvm"), "tuple"), e.tup(e.v("t_i32"), e.v("t_i32"))),
        )
    )
    for name, params, ret in [
        ("mk_fn_t", ["t_i32"], "pt_t"),
        ("sum_fn_t", ["pt_t"], "t_i32"),
        ("diff_fn_t", ["pair_t"], "t_i32"),
        ("main_fn_t", [], "t_i32"),
    ]:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("llvm"), "fn"),
                    e.rec(
                        e.p("params", e.tup(*[e.v(pn) for pn in params])),
                        e.p("ret", e.v(ret)),
                    ),
                ),
            )
        )
    for name, param, fn_t in [
        ("mk", "n", "mk_fn_t"),
        ("sum", "p", "sum_fn_t"),
        ("diff", "q", "diff_fn_t"),
    ]:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("llvm"), "func_declare"),
                    e.rec(
                        e.p("name", e.s(name)),
                        e.p("params", e.tup(e.s(param))),
                        e.p("ty", e.v(fn_t)),
                    ),
                ),
            )
        )

    def lo(name):
        return e.lower(e.v(name))

    def impl(name, body):
        lib_func_impl(e, top, e.v("llvm"), name, body)

    def fld(base, name):
        return e.mb.field(base, e.s(name))

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    n = e.v("n")
    # mk(n) = {x: n, y: n + 2} (the literal names y first: the record's layout is by name); sum(p) = p.x + p.y;
    # diff(q) = q.1 - q.0.
    impl(
        "mk",
        e.mb.as_(
            e.rec(e.p("y", e.mb.operator_add(n, e.n(2))), e.p("x", n)), lo("pt_t")
        ),
    )
    impl("sum", e.mb.operator_add(fld(e.v("p"), "x"), fld(e.v("p"), "y")))
    impl(
        "diff",
        e.mb.operator_sub(e.mb.field(e.v("q"), e.n(1)), e.mb.field(e.v("q"), e.n(0))),
    )

    check = fails_check(e)

    def mk(k):
        return e.call(lo("mk"), i32(k))

    body = e.seq(
        e.let("fails", i32(0)),
        e.let("r", mk(5)),
        check(e.eq(fld(e.v("r"), "x"), e.n(5))),
        check(e.eq(fld(e.v("r"), "y"), e.n(7))),
        check(e.eq(e.call(lo("sum"), mk(10)), e.n(22))),
        e.let("m", i32(3)),
        e.let(
            "s",
            e.rec(e.p("x", e.v("m")), e.p("y", e.mb.operator_mul(e.v("m"), e.n(4)))),
        ),
        check(e.eq(fld(e.v("s"), "y"), e.n(12))),
        check(e.eq(e.call(lo("sum"), e.v("s")), e.n(15))),
        e.let("h", e.rec(e.p("x", e.v("m")), e.p("y", e.n(100)))),
        check(e.eq(fld(e.v("h"), "y"), e.n(100))),
        check(e.eq(e.call(lo("sum"), e.v("h")), e.n(103))),
        check(
            e.eq(
                e.call(
                    lo("sum"),
                    e.mb.as_(e.rec(e.p("x", e.n(1)), e.p("y", e.n(2))), lo("pt_t")),
                ),
                e.n(3),
            )
        ),
        e.let("t", e.tup(e.v("m"), e.mb.operator_add(e.v("m"), e.n(2)))),
        check(e.eq(e.mb.field(e.v("t"), e.n(1)), e.n(5))),
        check(e.eq(e.call(lo("diff"), e.v("t")), e.n(2))),
        # A bound record and a bound tuple reassigned whole (the new value lands component by component), and a
        # bound record's field reassigned through the projection.
        e.mb.set(e.v("r"), mk(20)),
        check(e.eq(fld(e.v("r"), "y"), e.n(22))),
        e.mb.set(e.v("t"), e.tup(e.v("m"), e.mb.operator_mul(e.v("m"), e.n(5)))),
        check(e.eq(e.call(lo("diff"), e.v("t")), e.n(12))),
        e.mb.set(fld(e.v("r"), "x"), i32(1)),
        check(e.eq(e.call(lo("sum"), e.v("r")), e.n(23))),
        e.ret(e.v("fails")),
    )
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
    top.append(root_mode_finish(APP, e, e.v("llvm"), e.v("ll")))
    return top
