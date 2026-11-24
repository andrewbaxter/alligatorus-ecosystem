"""enum_test.atz: an llvm app exercising enum_llvm.atz: an enumeration's constants (`red(())`), read with `match`
(with and without a fallback), compared with `==`, bound and assigned, passed to and returned from a function, and
stored in a vec. It prints `fail N` per failed check and exits with the number of failed checks.

enum_test_error_set.atz (mode `error_set`) must fail to build: a dynamic i32 assigned to an enumeration binding.
enum_test_error.atz (mode `error`) must fail to build: a match over an enumeration missing a variant and without a
fallback."""

from ..llvm.app import AppTest
from ..root_mode import APP

ERROR = "error"
ERROR_SET = "error_set"
NAMES = ("red", "green", "blue")


def _checks(builder, lower_use, check, next_):
    """The checks over the enumeration `color` (lowered as `color_t`) and `next_`, the function mapping each
    variant to the following one (blue to red)."""

    def color(name):
        return builder.call(lower_use("color_" + name), builder.tuple())

    def i32(number):
        return builder.module_builder.as_(builder.number(number), lower_use("type_i32"))

    def index_of(value):
        """The variant's index by an exhaustive match."""
        return builder.match_of(value, "_", None, *[builder.entry(name, i32(i)) for i, name in enumerate(NAMES)])

    return [
        builder.let("current", color("green")),
        check(builder.equal(index_of(builder.use("current")), builder.number(1))),
        check(builder.equal(builder.use("current"), color("green"))),
        check(builder.not_(builder.equal(builder.use("current"), color("red")))),
        builder.module_builder.set(builder.use("current"), color("blue")),
        check(builder.equal(index_of(builder.use("current")), builder.number(2))),
        check(
            builder.equal(
                builder.match_of(builder.use("current"), "_", i32(9), builder.entry("red", i32(0))), builder.number(9)
            )
        ),
        check(builder.equal(index_of(builder.call(next_, color("red"))), builder.number(1))),
        check(builder.equal(index_of(builder.call(next_, color("blue"))), builder.number(0))),
        builder.let("color_vec", builder.call(lower_use("color_vecs_new"), builder.tuple())),
        builder.call(builder.field(builder.use("color_vec"), "push"), color("green")),
        check(
            builder.equal(
                index_of(builder.call(builder.field(builder.use("color_vec"), "at"), builder.number(0))),
                builder.number(1),
            )
        ),
    ]


def _next_body(builder, lower_use):
    """next(c): the following variant, wrapping."""
    return builder.match_of(
        builder.use("current"),
        "_",
        None,
        *[
            builder.entry(name, builder.call(lower_use("color_" + NAMES[(i + 1) % len(NAMES)]), builder.tuple()))
            for i, name in enumerate(NAMES)
        ],
    )


def _error_body(builder, lower_use):
    """A non-exhaustive match without a fallback: a compile error."""
    return builder.match_of(
        builder.call(lower_use("color_red"), builder.tuple()), "_", None, builder.entry("red", builder.number(0))
    )


def _error_set_body(builder, lower_use):
    """A dynamic i32 assigned to an enumeration binding: a compile error (an enumeration converts from a variant or a
    constant index only)."""
    return builder.sequence(
        builder.let("current", builder.call(lower_use("color_red"), builder.tuple())),
        builder.let("number", builder.module_builder.as_(builder.number(2), lower_use("type_i32"))),
        builder.module_builder.set(builder.use("current"), builder.use("number")),
    )


def _error_entry(builder, app, body):
    """The entry running `body`, a build error, then returning 0; the module's statements."""
    return app.entry(builder.sequence(body, builder.return_(builder.number(0))))


def module(builder, mode=APP):
    app = AppTest(builder)
    app.setup.append(builder.let("enum", builder.import_local("enum", "enum_llvm.atz")))
    app.setup.append(
        builder.let(
            "color",
            builder.call(
                builder.field(builder.use("enum"), "type"), builder.tuple(*[builder.string(name) for name in NAMES])
            ),
        )
    )
    app.let("color_type", builder.field(builder.use("color"), "type"))
    for name in NAMES:
        app.let(
            "color_" + name,
            builder.call_method(builder.field(builder.use("color"), "make"), "get", builder.string(name)),
        )
    app.function_type("next_function_type", ["color_type"], "color_type")
    app.sibling("vec")
    check = app.top_start()
    app.top.append(
        builder.let("color_vecs", builder.call(builder.field(builder.use("vec"), "type"), builder.use("color_type")))
    )
    app.top.append(builder.let("color_vecs_new", builder.field(builder.use("color_vecs"), "new")))
    lower_use = app.lower_use
    app.function("next", ["current"], "next_function_type", _next_body(builder, lower_use))
    if mode == ERROR:
        return _error_entry(builder, app, _error_body(builder, lower_use))
    if mode == ERROR_SET:
        return _error_entry(builder, app, _error_set_body(builder, lower_use))
    if mode == APP:
        return app.finish(_checks(builder, lower_use, check, lower_use("next")))
    raise AssertionError(mode)
