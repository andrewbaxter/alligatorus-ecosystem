"""enum-test.atz: an llvm app exercising enum-llvm.atz: an enumeration's constants (`red(())`), read with `match`
(with and without a fallback), compared with `==`, bound and assigned, passed to and returned from a function, and
stored in a vec. It prints `fail N` per failed check and exits with the number of failed checks.

enum-test-err-set.atz (mode `err_set`) must fail to build: a runtime i32 assigned to an enumeration binding.
enum-test-err.atz (mode `err`) must fail to build: a match over an enumeration missing a variant and without a
fallback."""

from ..llvm.app import AppTest
from ..root_mode import APP

ERROR = "err"
ERROR_SET = "err_set"
NAMES = ("red", "green", "blue")


def _checks(builder, lower_use, check, next_):
    """The checks over the enumeration `color` (lowered as `color_t`) and `next_`, the function mapping each
    variant to the following one (blue to red)."""

    def color(name):
        return builder.call(lower_use("color_" + name), builder.tuple())

    def i32(number):
        return builder.module_builder.as_(builder.number(number), lower_use("t_i32"))

    def index_of(value):
        """The variant's index by an exhaustive match."""
        return builder.match_of(value, "_", None, *[builder.entry(name, i32(i)) for i, name in enumerate(NAMES)])

    return [
        builder.let("c", color("green")),
        check(builder.equal(index_of(builder.use("c")), builder.number(1))),
        check(builder.equal(builder.use("c"), color("green"))),
        check(builder.not_(builder.equal(builder.use("c"), color("red")))),
        builder.module_builder.set(builder.use("c"), color("blue")),
        check(builder.equal(index_of(builder.use("c")), builder.number(2))),
        check(
            builder.equal(
                builder.match_of(builder.use("c"), "_", i32(9), builder.entry("red", i32(0))), builder.number(9)
            )
        ),
        check(builder.equal(index_of(builder.call(next_, color("red"))), builder.number(1))),
        check(builder.equal(index_of(builder.call(next_, color("blue"))), builder.number(0))),
        builder.let("v", builder.call(lower_use("colors_new"), builder.tuple())),
        builder.call(builder.field(builder.use("v"), "push"), color("green")),
        check(
            builder.equal(
                index_of(builder.call(builder.field(builder.use("v"), "at"), builder.number(0))), builder.number(1)
            )
        ),
    ]


def _next_body(builder, lower_use):
    """next(c): the following variant, wrapping."""
    return builder.match_of(
        builder.use("c"),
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
    """A runtime i32 assigned to an enumeration binding: a compile error (an enumeration converts from a variant or a
    constant index only)."""
    return builder.sequence(
        builder.let("c", builder.call(lower_use("color_red"), builder.tuple())),
        builder.let("n", builder.module_builder.as_(builder.number(2), lower_use("t_i32"))),
        builder.module_builder.set(builder.use("c"), builder.use("n")),
    )


def _error_entry(builder, app, body):
    """The entry running `body`, a build error, then returning 0; the module's statements."""
    return app.entry(builder.sequence(body, builder.return_(builder.number(0))))


def module(builder, mode=APP):
    app = AppTest(builder)
    app.setup.append(builder.let("enum", builder.import_local("enum", "enum-llvm.atz")))
    app.setup.append(
        builder.let(
            "color",
            builder.call(
                builder.field(builder.use("enum"), "type"), builder.tuple(*[builder.string(name) for name in NAMES])
            ),
        )
    )
    app.let("color_t", builder.field(builder.use("color"), "type"))
    for name in NAMES:
        app.let(
            "color_" + name,
            builder.call_method(builder.field(builder.use("color"), "make"), "get", builder.string(name)),
        )
    app.fn_type("next_fn_t", ["color_t"], "color_t")
    app.sibling("vec")
    check = app.lower()
    app.top.append(
        builder.let("colors", builder.call(builder.field(builder.use("vec"), "type"), builder.use("color_t")))
    )
    app.top.append(builder.let("colors_new", builder.field(builder.use("colors"), "new")))
    lower_use = app.lo
    app.func("next", ["c"], "next_fn_t", _next_body(builder, lower_use))
    if mode == ERROR:
        return _error_entry(builder, app, _error_body(builder, lower_use))
    if mode == ERROR_SET:
        return _error_entry(builder, app, _error_set_body(builder, lower_use))
    if mode == APP:
        return app.finish(_checks(builder, lower_use, check, lower_use("next")))
    raise AssertionError(mode)
