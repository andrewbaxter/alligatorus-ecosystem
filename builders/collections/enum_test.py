"""enum-test.atz: an llvm app exercising enum-llvm.atz: an enumeration's constants (`red(())`), read with `match`
(with and without a fallback), compared with `==`, bound and assigned, passed to and returned from a function, and
stored in a vec. It prints `fail N` per failed check and exits with the number of failed checks.

enum-test-err-set.atz (mode `err_set`) must fail to build: a runtime i32 assigned to an enumeration binding.
enum-test-err.atz (mode `err`) must fail to build: a match over an enumeration missing a variant and without a
fallback."""

from ..apps import LLVM, AppTest
from ..root_mode import APP

ERR = "err"
ERR_SET = "err_set"
NAMES = ("red", "green", "blue")


def _checks(e, lo, check, next_):
    """The checks over the enumeration `color` (lowered as `color_t`) and `next_`, the function mapping each
    variant to the following one (blue to red)."""

    def color(name):
        return e.call(lo("color_" + name), e.tup())

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    def index_of(v):
        """The variant's index by an exhaustive match."""
        return e.match_of(v, "_", None, *[e.p(n, i32(i)) for i, n in enumerate(NAMES)])

    return [
        e.let("c", color("green")),
        check(e.eq(index_of(e.v("c")), e.n(1))),
        check(e.eq(e.v("c"), color("green"))),
        check(e.not_(e.eq(e.v("c"), color("red")))),
        e.mb.set(e.v("c"), color("blue")),
        check(e.eq(index_of(e.v("c")), e.n(2))),
        check(e.eq(e.match_of(e.v("c"), "_", i32(9), e.p("red", i32(0))), e.n(9))),
        check(e.eq(index_of(e.call(next_, color("red"))), e.n(1))),
        check(e.eq(index_of(e.call(next_, color("blue"))), e.n(0))),
        e.let("v", e.call(lo("colors_new"), e.tup())),
        e.call(e.fld(e.v("v"), "push"), color("green")),
        check(e.eq(index_of(e.call(e.fld(e.v("v"), "at"), e.n(0))), e.n(1))),
    ]


def _next_body(e, lo):
    """next(c): the following variant, wrapping."""
    return e.match_of(
        e.v("c"),
        "_",
        None,
        *[e.p(n, e.call(lo("color_" + NAMES[(i + 1) % len(NAMES)]), e.tup())) for i, n in enumerate(NAMES)],
    )


def _err_body(e, lo):
    """A non-exhaustive match without a fallback: a compile error."""
    return e.match_of(e.call(lo("color_red"), e.tup()), "_", None, e.p("red", e.n(0)))


def _err_set_body(e, lo):
    """A runtime i32 assigned to an enumeration binding: a compile error (an enumeration converts from a variant or a
    constant index only)."""
    return e.seq(
        e.let("c", e.call(lo("color_red"), e.tup())),
        e.let("n", e.mb.as_(e.n(2), lo("t_i32"))),
        e.mb.set(e.v("c"), e.v("n")),
    )


def _err_entry(e, app, body):
    """The entry running `body`, a build error, then returning 0; the module's statements."""
    return app.entry(e.seq(body, e.ret(e.n(0))))


def module(e, mode=APP):
    app = AppTest(e, LLVM)
    app.setup.append(e.let("enum", e.import_local("enum", "enum-llvm.atz")))
    app.setup.append(e.let("color", e.call(e.fld(e.v("enum"), "type"), e.tup(*[e.s(n) for n in NAMES]))))
    app.let("color_t", e.fld(e.v("color"), "type"))
    for n in NAMES:
        app.let("color_" + n, e.call_m(e.fld(e.v("color"), "make"), "get", e.s(n)))
    app.fn_type("next_fn_t", ["color_t"], "color_t")
    app.sibling("vec")
    check = app.lower()
    app.top.append(e.let("colors", e.call(e.fld(e.v("vec"), "type"), e.v("color_t"))))
    for f in ["own", "new"]:
        app.top.append(e.let("colors_" + f, e.fld(e.v("colors"), f)))
    lo = app.lo
    app.func("next", ["c"], "next_fn_t", _next_body(e, lo))
    if mode == ERR:
        return _err_entry(e, app, _err_body(e, lo))
    if mode == ERR_SET:
        return _err_entry(e, app, _err_set_body(e, lo))
    if mode == APP:
        return app.finish(_checks(e, lo, check, lo("next")))
    raise AssertionError(mode)
