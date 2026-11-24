"""bool-test.atz: an llvm app exercising the target's boolean (the 1-bit integer comparisons yield
and `if` reads): `and` and `or` short-circuit (the right operand, a call counting into a cell, runs only when the
left one does not decide), `not`, and a boolean bound, assigned and returned from a function. The app exits with the
number of failed checks."""

from .. import target_builder
from ..llvm.app import AppTest


def _checks(builder, lower_use, check, bump):
    """The checks: `bump()` adds one to the cell and yields 1 (so `bump() == 1` is a true boolean with an effect)."""

    def cell():
        return target_builder.pointer_at(
            builder,
            target_builder.convert(
                builder,
                lower_use("pointer_cast"),
                builder.call(lower_use("count"), builder.tuple()),
                lower_use("type_pointer_i32"),
            ),
            builder.number(0),
        )

    def bumped():
        return builder.equal(builder.call(bump, builder.tuple()), builder.number(1))

    return [
        builder.module_builder.set(cell(), builder.number(0)),
        builder.let("one", builder.module_builder.as_(builder.number(1), lower_use("type_i32"))),
        builder.let("true_value", builder.equal(builder.use("one"), builder.number(1))),
        builder.let("false_value", builder.equal(builder.use("one"), builder.number(2))),
        # the left operand decides: the right one does not run
        check(builder.not_(builder.module_builder.operator_and(builder.use("false_value"), bumped()))),
        check(builder.equal(cell(), builder.number(0))),
        check(builder.module_builder.operator_or(builder.use("true_value"), bumped())),
        check(builder.equal(cell(), builder.number(0))),
        # the left operand does not decide: the right one runs and decides
        check(builder.module_builder.operator_and(builder.use("true_value"), bumped())),
        check(builder.equal(cell(), builder.number(1))),
        check(builder.module_builder.operator_or(builder.use("false_value"), bumped())),
        check(builder.equal(cell(), builder.number(2))),
        check(builder.not_(builder.not_(builder.use("true_value")))),
        builder.module_builder.set(builder.use("false_value"), builder.use("true_value")),
        check(builder.use("false_value")),
    ]


def _bump_body(builder, cell):
    return builder.sequence(
        builder.module_builder.set(cell, builder.module_builder.operator_add(cell, builder.number(1))),
        builder.return_(builder.module_builder.as_(builder.number(1), builder.lower(builder.use("type_i32")))),
    )


def module(builder):
    app = AppTest(builder)
    app.pointer_type("type_pointer_i32", "type_i32")
    app.let("pointer_cast", builder.field(app.target_use(), "pointer_cast"))
    app.block("count", "type_i32")
    app.function_type("bump_function_type", [], "type_i32")
    check = app.top_start()
    lower_use = app.lower_use
    cell = target_builder.pointer_at(
        builder,
        target_builder.convert(
            builder,
            lower_use("pointer_cast"),
            builder.call(lower_use("count"), builder.tuple()),
            lower_use("type_pointer_i32"),
        ),
        builder.number(0),
    )
    app.function("bump", [], "bump_function_type", _bump_body(builder, cell))
    return app.finish(_checks(builder, lower_use, check, lower_use("bump")))
