"""handle-test-wasm.atz / handle-test.atz: apps exercising handle.atz: a handle made with `of`, read back with
`raw`, compared with `==` and `!=`, bound and assigned, passed to and returned from a function, and stored in a vec.
The wasm app exits with the number of failed checks; the llvm app prints `pass` or `fail` per check.

handle-test-err.atz (mode `err`) must fail to build: an integer literal cast to a handle type.
"""

from ..apps import LLVM, WASM, AppTest

ERR = "err"


def _checks(e, lo, check, bump):
    """The checks over the handle type `sec` (lowered as `sec_t`, with `sec_of` and `sec_raw`) and `bump`, the
    function yielding the handle of the next integer."""

    def of(n):
        return e.call(lo("sec_of"), e.mb.as_(e.n(n), lo("t_i32")))

    def raw(h):
        return e.call(lo("sec_raw"), h)

    return [
        e.let("h", of(5)),
        check(e.eq(raw(e.v("h")), e.n(5))),
        check(e.eq(e.v("h"), of(5))),
        check(e.not_(e.eq(e.v("h"), of(6)))),
        check(e.mb.operator_ne(e.v("h"), of(6))),
        e.mb.set(e.v("h"), of(7)),
        check(e.eq(raw(e.v("h")), e.n(7))),
        check(e.eq(raw(e.call(bump, e.v("h"))), e.n(8))),
        e.let("v", e.call(lo("secs_new"), e.tup())),
        e.call(e.fld(e.v("v"), "push"), e.v("h")),
        check(e.eq(raw(e.call(e.fld(e.v("v"), "at"), e.n(0))), e.n(7))),
    ]


def _bump_body(e, lo):
    """bump(h): the handle of the next integer."""
    return e.call(
        lo("sec_of"), e.mb.operator_add(e.call(lo("sec_raw"), e.v("h")), e.n(1))
    )


def _err_body(e, lo):
    """An integer literal cast to the handle: a compile error."""
    return e.seq(e.let("h", e.mb.as_(e.n(5), lo("sec_t"))))


def module(e, kind):
    app = AppTest(e, LLVM if kind == LLVM else WASM)
    app.setup.append(
        e.let("handle", e.import_local("handle", "handle-" + app.kind + ".atz"))
    )
    app.setup.append(e.let("sec", e.call(e.fld(e.v("handle"), "type"), e.v("t_i32"))))
    app.let("sec_t", e.fld(e.v("sec"), "type"))
    for n in ["of", "raw"]:
        app.let("sec_" + n, e.fld(e.v("sec"), n))
    app.fn_type("bump_fn_t", ["sec_t"], "sec_t")
    app.sibling("vec")
    check = app.lower()
    app.top.append(e.let("secs", e.call(e.fld(e.v("vec"), "type"), e.v("sec_t"))))
    for f in ["own", "new"]:
        app.top.append(e.let("secs_" + f, e.fld(e.v("secs"), f)))
    lo = app.lo
    app.func("bump", ["h"], "bump_fn_t", _bump_body(e, lo))
    if kind == ERR:
        return app.err_entry(_err_body(e, lo))
    return app.finish(_checks(e, lo, check, lo("bump")))
