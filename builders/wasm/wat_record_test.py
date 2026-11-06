"""wat-record-test.atz: a WASI app checking the wasm target's composites: a record literal whose fields are wasm
values is a `wasm.record` value (named multi-value: bound, projected by name, passed and returned whole), a literal
mixing wasm values and constants holds the constants in its type, a constant record casts to a record type, a tuple
literal of wasm values is a `wasm.tuple` value without a cast, and a const function walks a runtime record's fields;
its exit status is the number of failed checks."""

from ..apps import func, fails_check, wasi_finish, wasi_setup, wasi_top


def module(e):
    setup = []
    wasi_setup(e, setup)
    setup.append(
        e.let(
            "pt_t",
            e.call(
                e.fld(e.v("wasm"), "record"),
                e.rec(e.p("x", e.v("t_i32")), e.p("y", e.v("t_i32"))),
            ),
        )
    )
    setup.append(
        e.let(
            "pair_t",
            e.call(e.fld(e.v("wasm"), "tuple"), e.tup(e.v("t_i32"), e.v("t_i32"))),
        )
    )
    for name, params, ret in [
        ("start_fn_t", [], "t_void"),
        ("mk_fn_t", ["t_i32"], "pt_t"),
        ("sum_fn_t", ["pt_t"], "t_i32"),
        ("diff_fn_t", ["pair_t"], "t_i32"),
    ]:
        setup.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("wasm"), "fn"),
                    e.rec(
                        e.p("params", e.tup(*[e.v(pn) for pn in params])),
                        e.p("ret", e.v(ret)),
                    ),
                ),
            )
        )

    top = []
    wasi_top(e, top, setup)

    def lo(name):
        return e.lower(e.v(name))

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    def returning(value):
        return e.mb.labeled("fn", e.seq(e.mb.return_to("fn", value)))

    def fld(base, name):
        return e.mb.field(base, e.s(name))

    # mk(n) = {x: n, y: n + 2} (the literal names y first: the record's layout is by name, not by the literal);
    # sum(p) = p.x + p.y; diff(q) = q.1 - q.0.
    top.append(
        func(
            e,
            "wasm",
            "m",
            "mk",
            ["n"],
            "mk_fn_t",
            returning(
                e.mb.as_(
                    e.rec(
                        e.p("y", e.mb.operator_add(e.v("n"), e.n(2))),
                        e.p("x", e.v("n")),
                    ),
                    lo("pt_t"),
                )
            ),
        )
    )
    top.append(
        func(
            e,
            "wasm",
            "m",
            "sum",
            ["p"],
            "sum_fn_t",
            returning(e.mb.operator_add(fld(e.v("p"), "x"), fld(e.v("p"), "y"))),
        )
    )
    top.append(
        func(
            e,
            "wasm",
            "m",
            "diff",
            ["q"],
            "diff_fn_t",
            returning(
                e.mb.operator_sub(
                    e.mb.field(e.v("q"), e.n(1)), e.mb.field(e.v("q"), e.n(0))
                )
            ),
        )
    )

    check = fails_check(e)

    def mk(n):
        return e.call(lo("mk"), i32(n))

    wasi_finish(
        e,
        top,
        lo,
        [
            e.let("r", mk(5)),
            check(e.eq(fld(e.v("r"), "x"), e.n(5))),
            check(e.eq(fld(e.v("r"), "y"), e.n(7))),
            check(e.eq(e.call(lo("sum"), mk(10)), e.n(22))),
            e.let("n", i32(3)),
            e.let(
                "s",
                e.rec(
                    e.p("x", e.v("n")), e.p("y", e.mb.operator_mul(e.v("n"), e.n(4)))
                ),
            ),
            check(e.eq(fld(e.v("s"), "y"), e.n(12))),
            check(e.eq(e.call(lo("sum"), e.v("s")), e.n(15))),
            e.let("h", e.rec(e.p("x", e.v("n")), e.p("y", e.n(100)))),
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
            e.let("t", e.tup(e.v("n"), e.mb.operator_add(e.v("n"), e.n(2)))),
            check(e.eq(e.mb.field(e.v("t"), e.n(1)), e.n(5))),
            check(e.eq(e.call(lo("diff"), e.v("t")), e.n(2))),
            e.mb.set(e.v("r"), mk(20)),
            check(e.eq(fld(e.v("r"), "y"), e.n(22))),
            e.mb.set(e.v("t"), e.tup(e.v("n"), e.mb.operator_mul(e.v("n"), e.n(5)))),
            check(e.eq(e.call(lo("diff"), e.v("t")), e.n(12))),
            e.mb.set(fld(e.v("r"), "x"), i32(1)),
            check(e.eq(e.call(lo("sum"), e.v("r")), e.n(23))),
        ],
    )
    return top
