"""wat-float-test.atz: a WASI app exercising wat-2.0.atz's float math methods (`sqrt`, `abs`, `floor`, `ceil`,
`nearest`, `min`, `max`, `copysign`) on f64 and f32; its exit status is the number of failed checks.
"""

from ..apps import fails_check, wasi_finish, wasi_setup, wasi_top


def module(e):
    setup = []
    wasi_setup(e, setup)
    setup.append(
        e.let(
            "start_fn_t",
            e.call(
                e.fld(e.v("wasm"), "fn"),
                e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_void"))),
            ),
        )
    )

    top = []
    wasi_top(e, top, setup)

    def lo(name):
        return e.lower(e.v(name))

    check = fails_check(e)

    def un(v, op_):
        return e.call(e.fld(v, op_), e.tup())

    def bin_(v, op_, o):
        return e.call(e.fld(v, op_), o)

    checks = []
    for t, name in [("t_f64", "d"), ("t_f32", "f")]:
        x = e.v(name + "x")
        y = e.v(name + "y")
        checks += [
            e.let(name + "x", e.mb.as_(e.n(-2.5), lo(t))),
            e.let(name + "y", e.mb.as_(e.n(6.25), lo(t))),
            check(e.eq(un(y, "sqrt"), e.n(2.5))),
            check(e.eq(un(x, "abs"), e.n(2.5))),
            check(e.eq(un(x, "floor"), e.n(-3))),
            check(e.eq(un(x, "ceil"), e.n(-2))),
            check(e.eq(un(x, "nearest"), e.n(-2))),
            check(e.eq(un(y, "nearest"), e.n(6))),
            check(e.eq(bin_(x, "min", y), e.n(-2.5))),
            check(e.eq(bin_(x, "max", y), e.n(6.25))),
            check(e.eq(bin_(x, "max", e.n(1)), e.n(1))),
            check(e.eq(bin_(y, "copysign", x), e.n(-6.25))),
        ]
    wasi_finish(e, top, lo, [*checks])
    return top
