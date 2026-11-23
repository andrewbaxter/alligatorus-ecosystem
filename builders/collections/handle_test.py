"""handle-test.atz: an llvm app exercising handle-llvm.atz: a handle made with `of`, read back with `raw`, compared
with `==` and `!=`, bound and assigned, passed to and returned from a function, and stored in a vec. It prints
`fail N` per failed check and exits with the number of failed checks.

handle-test-err.atz (mode `err`) must fail to build: an integer literal cast to a handle type.
"""

from ..llvm.app import AppTest
from ..root_mode import APP

ERR = "err"


def _checks(builder, lo, check, bump):
    """The checks over the handle type `sec` (lowered as `sec_t`, with `sec_of` and `sec_raw`) and `bump`, the
    function yielding the handle of the next integer."""

    def of(n):
        return builder.call(lo("sec_of"), builder.module_builder.as_(builder.number(n), lo("t_i32")))

    def raw(h):
        return builder.call(lo("sec_raw"), h)

    return [
        builder.let("h", of(5)),
        check(builder.equal(raw(builder.use("h")), builder.number(5))),
        check(builder.equal(builder.use("h"), of(5))),
        check(builder.not_(builder.equal(builder.use("h"), of(6)))),
        check(builder.module_builder.operator_ne(builder.use("h"), of(6))),
        builder.module_builder.set(builder.use("h"), of(7)),
        check(builder.equal(raw(builder.use("h")), builder.number(7))),
        check(builder.equal(raw(builder.call(bump, builder.use("h"))), builder.number(8))),
        builder.let("v", builder.call(lo("secs_new"), builder.tuple())),
        builder.call(builder.field(builder.use("v"), "push"), builder.use("h")),
        check(
            builder.equal(
                raw(builder.call(builder.field(builder.use("v"), "at"), builder.number(0))), builder.number(7)
            )
        ),
    ]


def _bump_body(builder, lo):
    """bump(h): the handle of the next integer."""
    return builder.call(
        lo("sec_of"),
        builder.module_builder.operator_add(builder.call(lo("sec_raw"), builder.use("h")), builder.number(1)),
    )


def _err_body(builder, lo):
    """An integer literal cast to the handle: a compile error."""
    return builder.sequence(builder.let("h", builder.module_builder.as_(builder.number(5), lo("sec_t"))))


def module(builder, mode=APP):
    app = AppTest(builder)
    app.setup.append(builder.let("handle", builder.import_local("handle", "handle-llvm.atz")))
    app.setup.append(
        builder.let("sec", builder.call(builder.field(builder.use("handle"), "type"), builder.use("t_i32")))
    )
    app.let("sec_t", builder.field(builder.use("sec"), "type"))
    for n in ["of", "raw"]:
        app.let("sec_" + n, builder.field(builder.use("sec"), n))
    app.fn_type("bump_fn_t", ["sec_t"], "sec_t")
    app.sibling("vec")
    check = app.lower()
    app.top.append(builder.let("secs", builder.call(builder.field(builder.use("vec"), "type"), builder.use("sec_t"))))
    app.top.append(builder.let("secs_new", builder.field(builder.use("secs"), "new")))
    lo = app.lo
    app.func("bump", ["h"], "bump_fn_t", _bump_body(builder, lo))
    if mode == ERR:
        # an integer literal cast to the handle (a build error), then 0
        return app.entry(builder.sequence(_err_body(builder, lo), builder.return_(builder.number(0))))
    if mode == APP:
        return app.finish(_checks(builder, lo, check, lo("bump")))
    raise AssertionError(mode)
