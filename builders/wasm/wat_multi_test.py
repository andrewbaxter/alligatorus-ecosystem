"""wat-multi-test.atz: a WASI app checking wat-2.0.atz's multi-value (tuple) results where the values are consumed
straight off the stack: a call's pair result as the argument of another call (alone and beside another argument),
bound first, chosen by an if/else, returned through a labeled block, the last component of an unbound (i32, i64)
result as an operator's operand (the unused earlier component dropped under the pending later one), and the
projections of two unbound results spliced into one argument tuple; its exit status is the number of failed checks."""

from .. import target_mb as tm

from ..apps import func, fails_check, wasi_finish, wasi_setup, wasi_top


def module(e):
    setup = []
    wasi_setup(e, setup)
    setup.append(
        e.let(
            "pair_t",
            e.call(e.fld(e.v("wasm"), "tuple"), e.tup(e.v("t_i32"), e.v("t_i32"))),
        )
    )
    setup.append(e.let("t_i64", e.fld(e.v("wasm"), "i64")))
    setup.append(e.let("mixed_t", e.call(e.fld(e.v("wasm"), "tuple"), e.tup(e.v("t_i32"), e.v("t_i64")))))
    # a slice of bytes: the target's (ptr(u8), i32) tuple viewed as its own type, its parts the places `data`, `len`
    setup.append(e.let("slice", e.import_local("slice", "slice-wasm.atz")))
    setup.append(e.let("str_r", e.call(e.fld(e.v("slice"), "type"), e.v("t_u8"))))
    setup.append(e.let("str_t", e.fld(e.v("str_r"), "type")))
    setup.append(e.let("str_of", e.fld(e.v("str_r"), "of")))
    for name, params, ret in [
        ("start_fn_t", [], "t_void"),
        ("pair_fn_t", ["t_i32"], "pair_t"),
        ("mixed_fn_t", ["t_i32"], "mixed_t"),
        ("diff_fn_t", ["pair_t"], "t_i32"),
        ("diff2_fn_t", ["t_i32", "pair_t"], "t_i32"),
        ("quad_fn_t", ["t_i32", "t_i32", "t_i32", "t_i32"], "t_i32"),
        ("sl_fn_t", ["t_i32"], "str_t"),
        ("quadu_fn_t", ["t_i32", "t_u32", "t_i32", "t_u32"], "t_i32"),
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
        """A function body yielding `value` (a return leaves the innermost block: the body is one labeled block)."""
        return e.mb.labeled("fn", e.seq(e.mb.return_to("fn", value)))

    # pair(n) = (n, n + 2); diff(p) = p.1 - p.0; diff2(a, p) = a * 100 + p.1 - p.0.
    top.append(
        func(
            e,
            "wasm",
            "m",
            "pair",
            ["n"],
            "pair_fn_t",
            returning(e.mb.as_(e.tup(e.v("n"), e.mb.operator_add(e.v("n"), e.n(2))), lo("pair_t"))),
        )
    )
    top.append(
        func(
            e,
            "wasm",
            "m",
            "diff",
            ["p"],
            "diff_fn_t",
            returning(e.mb.operator_sub(e.mb.field(e.v("p"), e.n(1)), e.mb.field(e.v("p"), e.n(0)))),
        )
    )
    top.append(
        func(
            e,
            "wasm",
            "m",
            "diff2",
            ["a", "p"],
            "diff2_fn_t",
            returning(
                e.mb.operator_add(
                    e.mb.operator_mul(e.v("a"), e.n(100)),
                    e.mb.operator_sub(e.mb.field(e.v("p"), e.n(1)), e.mb.field(e.v("p"), e.n(0))),
                )
            ),
        )
    )

    # mixed(n) = (n, n * 3 as i64)
    top.append(
        func(
            e,
            "wasm",
            "m",
            "mixed",
            ["n"],
            "mixed_fn_t",
            returning(
                e.mb.as_(
                    e.tup(e.v("n"), e.call(e.fld(e.mb.operator_mul(e.v("n"), e.n(3)), "wrap"), lo("t_i64"))),
                    lo("mixed_t"),
                )
            ),
        )
    )

    # quad(a, b, c, d) = a * 1000 + b * 100 + c * 10 + d
    top.append(
        func(
            e,
            "wasm",
            "m",
            "quad",
            ["a", "b", "c", "d"],
            "quad_fn_t",
            returning(
                e.mb.operator_add(
                    e.mb.operator_add(
                        e.mb.operator_mul(e.v("a"), e.n(1000)),
                        e.mb.operator_mul(e.v("b"), e.n(100)),
                    ),
                    e.mb.operator_add(e.mb.operator_mul(e.v("c"), e.n(10)), e.v("d")),
                )
            ),
        )
    )

    def conv(name, value, to):
        return tm.conv(e, e.lower(e.fld(e.v("wasm"), name)), value, lo(to))

    # sl(n) = (n as a pointer, n + 2) as a slice; quadu(a, b, c, d) = a * 1000 + b * 100 + c * 10 + d over the
    # mixed types a hook's text arguments have (a pointer's integer, a wrapped u32 length)
    top.append(
        func(
            e,
            "wasm",
            "m",
            "sl",
            ["n"],
            "sl_fn_t",
            returning(
                e.mb.as_(
                    e.tup(
                        conv("int_to_ptr", e.v("n"), "t_pu8"),
                        e.mb.operator_add(e.v("n"), e.n(2)),
                    ),
                    lo("str_of"),
                )
            ),
        )
    )
    top.append(
        func(
            e,
            "wasm",
            "m",
            "quadu",
            ["a", "b", "c", "d"],
            "quadu_fn_t",
            returning(
                e.mb.operator_add(
                    e.mb.operator_add(
                        e.mb.operator_mul(e.v("a"), e.n(1000)),
                        e.mb.operator_mul(e.call(e.fld(e.v("b"), "wrap"), lo("t_i32")), e.n(100)),
                    ),
                    e.mb.operator_add(
                        e.mb.operator_mul(e.v("c"), e.n(10)),
                        e.call(e.fld(e.v("d"), "wrap"), lo("t_i32")),
                    ),
                )
            ),
        )
    )
    check = fails_check(e)

    def sl(n):
        return e.call(lo("sl"), i32(n))

    def sargs(s_):
        """The slice `s_` as a hook's text argument: (ptr(u8), u32)."""
        return [e.fld(s_, "data"), e.call(e.fld(e.fld(s_, "len"), "wrap"), lo("t_u32"))]

    def pair(n):
        return e.call(lo("pair"), i32(n))

    wasi_finish(
        e,
        top,
        lo,
        [
            check(e.eq(e.call(lo("diff"), pair(7)), e.n(2))),
            check(e.eq(e.call(lo("diff2"), e.tup(i32(3), pair(7))), e.n(302))),
            e.let("q", pair(10)),
            check(e.eq(e.call(lo("diff"), e.v("q")), e.n(2))),
            check(e.eq(e.mb.field(e.v("q"), e.n(0)), e.n(10))),
            check(e.eq(e.mb.field(e.v("q"), e.n(1)), e.n(12))),
            e.let("c", i32(1)),
            check(
                e.eq(
                    e.mb.field(e.if_else(e.eq(e.v("c"), e.n(1)), pair(20), pair(30)), e.n(0)),
                    e.n(20),
                )
            ),
            e.let("r", e.if_else(e.eq(e.v("c"), e.n(1)), pair(20), pair(30))),
            check(e.eq(e.mb.field(e.v("r"), e.n(1)), e.n(22))),
            check(
                e.eq(
                    e.call(
                        lo("diff"),
                        e.if_else(e.eq(e.v("c"), e.n(0)), pair(20), pair(30)),
                    ),
                    e.n(2),
                )
            ),
            e.let("w", e.mb.labeled("w", e.seq(e.mb.return_to("w", pair(40))))),
            check(e.eq(e.mb.field(e.v("w"), e.n(0)), e.n(40))),
            check(
                e.eq(
                    e.call(
                        lo("diff"),
                        e.mb.labeled("w2", e.seq(e.mb.return_to("w2", pair(50)))),
                    ),
                    e.n(2),
                )
            ),
            # the last component of an unbound result as an operand, the earlier one unused (dropped below it)
            e.let("k", e.mb.as_(e.n(14), lo("t_i64"))),
            check(e.mb.operator_gt(e.mb.field(e.call(lo("mixed"), i32(5)), e.n(1)), e.v("k"))),
            check(e.eq(e.mb.field(e.call(lo("mixed"), i32(5)), e.n(1)), e.mb.operator_add(e.v("k"), e.n(1)))),
            # the projections of two unbound pair results spliced into one argument tuple, in call order
            check(
                e.eq(
                    e.call(
                        lo("quad"),
                        e.tup(
                            e.mb.field(pair(1), e.n(0)),
                            e.mb.field(pair(1), e.n(1)),
                            e.mb.field(pair(5), e.n(0)),
                            e.mb.field(pair(5), e.n(1)),
                        ),
                    ),
                    e.n(1357),
                )
            ),
            check(
                e.eq(
                    e.call(
                        lo("quad"),
                        e.tup(
                            i32(2),
                            e.mb.field(pair(1), e.n(1)),
                            e.mb.field(pair(5), e.n(0)),
                            e.mb.field(pair(5), e.n(1)),
                        ),
                    ),
                    e.n(2357),
                )
            ),
            # the `data` and `len` places of two unbound slice results spliced into one argument tuple (the pointer
            # read back as its integer)
            check(
                e.eq(
                    e.call(
                        lo("quadu"),
                        e.tup(
                            conv("ptr_to_int", sargs(sl(1))[0], "t_i32"),
                            sargs(sl(1))[1],
                            conv("ptr_to_int", sargs(sl(5))[0], "t_i32"),
                            sargs(sl(5))[1],
                        ),
                    ),
                    e.n(1357),
                )
            ),
        ],
    )
    return top
