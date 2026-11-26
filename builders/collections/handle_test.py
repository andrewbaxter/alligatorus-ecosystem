"""handle_test.atz: an llvm app exercising handle_llvm.atz: a handle made with `of`, read back with `raw`, compared
with `==` and `!=`, bound and assigned, passed to and returned from a function, and stored in a vec. It prints
`fail N` per failed check and exits with the number of failed checks.

handle_test_error.atz (mode `error`) must fail to build: an integer literal cast to a handle type.
"""

from ..llvm.app import AppTest
from ..root_mode import APP

ERROR = "error"


def _checks(builder, lower_use, check, bump):
    """The checks over the handle type `seconds` (lowered as `seconds_type`, with `seconds_of` and `seconds_raw`) and
    `bump`, the function yielding the handle of the next integer."""

    def of(number):
        return builder.call(
            lower_use("seconds_of"), builder.module_builder.as_(builder.number(number), lower_use("type_i32"))
        )

    def raw(handle):
        return builder.call(lower_use("seconds_raw"), handle)

    return [
        builder.let("current", of(5)),
        check(builder.equal(raw(builder.use("current")), builder.number(5))),
        check(builder.equal(builder.use("current"), of(5))),
        check(builder.not_(builder.equal(builder.use("current"), of(6)))),
        check(builder.module_builder.operator_ne(builder.use("current"), of(6))),
        builder.module_builder.set(builder.use("current"), of(7)),
        check(builder.equal(raw(builder.use("current")), builder.number(7))),
        check(builder.equal(raw(builder.call(bump, builder.use("current"))), builder.number(8))),
        builder.let("handles", builder.call(lower_use("seconds_vec_new"), builder.tuple())),
        builder.call(builder.field(builder.use("handles"), "push"), builder.use("current")),
        check(
            builder.equal(
                raw(builder.call(builder.field(builder.use("handles"), "at"), builder.number(0))), builder.number(7)
            )
        ),
    ]


def _bump_body(builder, lower_use):
    """bump(current): the handle of the next integer."""
    return builder.call(
        lower_use("seconds_of"),
        builder.module_builder.operator_add(
            builder.call(lower_use("seconds_raw"), builder.use("current")), builder.number(1)
        ),
    )


def _error_body(builder, lower_use):
    """An integer literal cast to the handle: a compile error."""
    return builder.sequence(
        builder.let("current", builder.module_builder.as_(builder.number(5), lower_use("seconds_type")))
    )


def module(builder, mode=APP):
    app = AppTest(builder)
    app.setup.append(builder.let("handle", builder.import_local("handle", "handle_llvm.atz")))
    app.setup.append(
        builder.let("seconds", builder.call(builder.field(builder.use("handle"), "type"), builder.use("type_i32")))
    )
    app.let("seconds_type", builder.field(builder.use("seconds"), "type"))
    for name in ["of", "raw"]:
        app.let("seconds_" + name, builder.field(builder.use("seconds"), name))
    app.function_type("bump_function_type", ["seconds_type"], "seconds_type")
    app.sibling("vec")
    check = app.top_start()
    app.top.append(
        builder.let("seconds_vec", builder.call(builder.field(builder.use("vec"), "type"), builder.use("seconds_type")))
    )
    app.top.append(builder.let("seconds_vec_new", builder.field(builder.use("seconds_vec"), "new")))
    lower_use = app.lower_use
    app.function("bump", ["current"], "bump_function_type", _bump_body(builder, lower_use))
    if mode == ERROR:
        # an integer literal cast to the handle (a build error), then 0
        return app.entry(builder.sequence(_error_body(builder, lower_use), builder.return_(builder.number(0))))
    if mode == APP:
        return app.finish(_checks(builder, lower_use, check, lower_use("bump")))
    raise AssertionError(mode)
