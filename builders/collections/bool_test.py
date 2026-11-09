"""bool-test-wasm.atz / bool-test.atz: apps exercising the targets' boolean (the 1-bit integer comparisons yield
and `if` reads): `and` and `or` short-circuit (the right operand, a call counting into a cell, runs only when the
left one does not decide), `not`, and a boolean bound, assigned and returned from a function. The wasm app exits
with the number of failed checks; the llvm app prints `pass` or `fail` per check."""

from .. import target_mb as tm
from ..apps import AppTest


def _checks(e, lo, check, bump):
    """The checks: `bump()` adds one to the cell and yields 1 (so `bump() == 1` is a true boolean with an effect)."""

    def cell():
        return tm.ptr_at(
            e,
            tm.conv(e, lo("ptr_cast"), e.call(lo("count"), e.tup()), lo("t_pi32")),
            e.n(0),
        )

    def bumped():
        return e.eq(e.call(bump, e.tup()), e.n(1))

    return [
        e.mb.set(cell(), e.n(0)),
        e.let("one", e.mb.as_(e.n(1), lo("t_i32"))),
        e.let("t", e.eq(e.v("one"), e.n(1))),
        e.let("f", e.eq(e.v("one"), e.n(2))),
        # the left operand decides: the right one does not run
        check(e.not_(e.mb.operator_and(e.v("f"), bumped()))),
        check(e.eq(cell(), e.n(0))),
        check(e.mb.operator_or(e.v("t"), bumped())),
        check(e.eq(cell(), e.n(0))),
        # the left operand does not decide: the right one runs and decides
        check(e.mb.operator_and(e.v("t"), bumped())),
        check(e.eq(cell(), e.n(1))),
        check(e.mb.operator_or(e.v("f"), bumped())),
        check(e.eq(cell(), e.n(2))),
        check(e.not_(e.not_(e.v("t")))),
        e.mb.set(e.v("f"), e.v("t")),
        check(e.v("f")),
    ]


def _bump_body(e, cell):
    return e.seq(
        e.mb.set(cell, e.mb.operator_add(cell, e.n(1))),
        e.ret(e.mb.as_(e.n(1), e.lower(e.v("t_i32")))),
    )


def module(e, kind):
    app = AppTest(e, kind)
    app.ptr("t_pi32", "t_i32")
    app.let("ptr_cast", e.fld(app.lib_v(), "ptr_cast"))
    app.block("count", "t_i32", 4)
    app.fn_type("bump_fn_t", [], "t_i32")
    check = app.lower()
    lo = app.lo
    cell = tm.ptr_at(e, tm.conv(e, lo("ptr_cast"), e.call(lo("count"), e.tup()), lo("t_pi32")), e.n(0))
    app.func("bump", [], "bump_fn_t", _bump_body(e, cell))
    return app.finish(_checks(e, lo, check, lo("bump")))
