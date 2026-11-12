"""union-test-wasm.atz / union-test.atz: apps exercising union.atz over the targets' tuple values: a union of a unit
variant, an i32 variant and a pair variant made by its constructors, read with `match` (exhaustive and with a
fallback), passed to and returned from a function, assigned through its binding; and a union over an owned block
(destructor.atz, a destroy counting into a cell) beside a unit variant, declared and implemented with a type made at
runtime: a consumed temporary's payload is destroyed with the case binding, a bound union destroys its payload at
its scope's end, `.move()` consumes, an unmatched union destroys its payload when dropped or assigned over, a unit
variant destroys nothing, a match without `.move()` reads the payload in place. The wasm app exits with the number
of failed checks; the llvm app prints `pass` or `fail` per check."""

from .. import target_mb as tm
from ..apps import typed_func_dep
from .option_test import app_module, owned_checks

CHECKS = 28


def _checks(e, lo, check, bump):
    """The checks over `bump`, the function mapping `b(v)` to `b(v + 1)`, `c((x, y))` to `c((y, x))`, `a` to itself."""

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    def value_of(u):
        """The payload as a number: -1 for `a`, the number of `b`, the second of `c`'s pair."""
        return e.match_of(
            u,
            "v",
            None,
            e.p("a", i32(-1)),
            e.p("b", e.v("v")),
            e.p("c", e.mb.field(e.v("v"), e.n(1))),
        )

    def b_or(u, dflt):
        """`b`'s number, or `dflt` from the fallback arm."""
        return e.match_of(u, "v", i32(dflt), e.p("b", e.v("v")))

    def a():
        return e.call(lo("u_a"), e.tup())

    def b(v):
        return e.call(lo("u_b"), v)

    def c(x, y):
        return e.call(lo("u_c"), e.tup(i32(x), i32(y)))

    return [
        e.let("x", b(e.n(10))),
        check(e.eq(value_of(e.v("x")), e.n(10))),
        e.let("y", a()),
        check(e.eq(value_of(e.v("y")), e.n(-1))),
        check(e.eq(b_or(e.v("y"), -2), e.n(-2))),
        e.let("z", c(3, 4)),
        check(e.eq(value_of(e.v("z")), e.n(4))),
        check(e.eq(b_or(e.v("z"), -3), e.n(-3))),
        # through a function
        check(e.eq(value_of(e.call(bump, e.v("x"))), e.n(11))),
        check(e.eq(value_of(e.call(bump, e.v("y"))), e.n(-1))),
        check(e.eq(value_of(e.call(bump, e.v("z"))), e.n(3))),
        # assigned over, each variant in turn
        e.mb.set(e.v("x"), a()),
        check(e.eq(value_of(e.v("x")), e.n(-1))),
        e.mb.set(e.v("x"), c(7, 8)),
        check(e.eq(value_of(e.v("x")), e.n(8))),
        e.mb.set(e.v("x"), b(e.n(9))),
        check(e.eq(value_of(e.v("x")), e.n(9))),
        # returned through a labeled block
        e.let("w", e.mb.labeled("w", e.seq(e.mb.return_to("w", e.call(bump, b(e.n(20))))))),
        check(e.eq(value_of(e.v("w")), e.n(21))),
    ]


def _bump_body(e, lo):
    """bump(u): b(v + 1) for b(v), c((y, x)) for c((x, y)), a for a."""
    return e.match_of(
        e.v("u"),
        "v",
        None,
        e.p("a", e.call(lo("u_a"), e.tup())),
        e.p("b", e.call(lo("u_b"), e.mb.operator_add(e.v("v"), e.n(1)))),
        e.p(
            "c",
            e.call(
                lo("u_c"),
                e.tup(e.mb.field(e.v("v"), e.n(1)), e.mb.field(e.v("v"), e.n(0))),
            ),
        ),
    )


def _owned(e, lo, check, malloc):
    def cell():
        return tm.ptr_at(e, tm.conv(e, lo("ptr_cast"), e.call(lo("count"), e.tup()), lo("t_pi32")), e.n(0))

    return owned_checks(e, lo, check, malloc, "ou_blk", "ou_empty", "blk", "empty") + [
        # a bound value matched through a shared borrow in a function (`ou_tag`): read in place, nothing moves or
        # drops; the value drops with its scope
        e.seq(
            e.let("o6", e.call(lo("ou_blk"), e.mb.as_(malloc(), lo("blk_own")))),
            check(e.eq(e.call(lo("ou_tag"), e.v("o6")), e.n(1))),
            check(e.eq(cell(), e.n(6))),
        ),
        check(e.eq(cell(), e.n(7))),
    ]


def _union(e, top, bind, names, payloads):
    """Declares and implements the union `bind` of `names` (a tuple) with `payloads` ((name, type expression)
    pairs): binds `<bind>_t` (the type) and `<bind>_<name>` (each constructor)."""
    top.append(
        e.let(
            bind + "_d",
            e.call(e.fld(e.v("union"), "declare"), e.tup(*[e.s(n) for n in names])),
        )
    )
    top.append(
        e.let(
            bind,
            e.call(
                e.fld(e.v("union"), "impl"),
                e.rec(
                    e.p("union", e.fld(e.v(bind + "_d"), "raw")),
                    e.p("payloads", e.rec(*[e.p(n, t) for n, t in payloads])),
                ),
            ),
        )
    )
    top.append(e.let(bind + "_t", e.fld(e.v(bind), "type")))
    for n in names:
        top.append(e.let(bind + "_" + n, e.call_m(e.fld(e.v(bind), "make"), "get", e.s(n))))


def _union_lets(e, top, lib):
    """Binds the union type `u_t` of `{a: unit, b: i32, c: (i32, i32)}` and its constructors `u_a`, `u_b`, `u_c`."""
    top.append(
        e.let(
            "pair_t",
            e.call(e.fld(e.v(lib), "tuple"), e.tup(e.v("t_i32"), e.v("t_i32"))),
        )
    )
    _union(
        e,
        top,
        "u",
        ("a", "b", "c"),
        [("a", e.fld(e.v(lib), "unit")), ("b", e.v("t_i32")), ("c", e.v("pair_t"))],
    )


def _owned_union_lets(e, top, lib):
    """Top-level statements: the union of an owned block or nothing (from the lowered block type: a type made at
    runtime, so `impl` takes its host-runtime twin) and its constructors."""
    _union(
        e,
        top,
        "ou",
        ("empty", "blk"),
        [("empty", e.fld(e.v(lib), "unit")), ("blk", e.v("blk_type"))],
    )
    top.append(e.let("ou_ref", e.fld(e.v("ou"), "ref")))
    # the tag of a union taken by shared borrow: 1 for the block, 0 for nothing
    top.append(
        typed_func_dep(
            e,
            e.v(lib),
            "ou_tag",
            ["s"],
            ["ou_ref"],
            "t_i32",
            e.seq(
                e.match_of(
                    e.v("s"),
                    "x",
                    None,
                    e.p("blk", e.ret(e.mb.as_(e.n(1), e.lower(e.v("t_i32"))))),
                    e.p("empty", e.ret(e.mb.as_(e.n(0), e.lower(e.v("t_i32"))))),
                )
            ),
        )
    )


def module(e, kind):
    return app_module(
        e,
        kind,
        "union",
        _union_lets,
        _owned_union_lets,
        ("bump", "u", "u_t", _bump_body),
        _checks,
        _owned,
    )
