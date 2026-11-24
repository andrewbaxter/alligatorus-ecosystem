"""tuple-test.atz: an llvm app exercising the target's tuple values (first-class aggregates): a tuple built from a
host tuple, bound, read by component, passed to and returned from a function,
yielded by an `if`, assigned through its binding and returned through a labeled block; and the tuples' storage layout
(values.atz `size`/`alignment`: a pair of i32 is 8 bytes aligned to 4, an (i32, f64, i32) is 24 bytes aligned to 8, as C
lays out a struct). The app exits with the number of failed checks."""

from ..core import values
from ..llvm.app import AppTest


def _checks(builder, lower_use, check, pair, swap):
    """The checks over a pair type `pair(first, second)` (a host pair cast to the target tuple) and `swap`, the function
    swapping a pair's components."""

    def at(name, index):
        return builder.module_builder.field(builder.use(name), builder.number(index))

    return [
        builder.let("original", pair(3, 4)),
        check(builder.equal(at("original", 0), builder.number(3))),
        check(builder.equal(at("original", 1), builder.number(4))),
        builder.let("swapped", builder.call(swap, builder.use("original"))),
        check(builder.equal(at("swapped", 0), builder.number(4))),
        check(builder.equal(at("swapped", 1), builder.number(3))),
        builder.let(
            "chosen", builder.if_else(builder.equal(at("swapped", 0), builder.number(4)), pair(1, 2), pair(5, 6))
        ),
        check(builder.equal(at("chosen", 0), builder.number(1))),
        check(builder.equal(at("chosen", 1), builder.number(2))),
        builder.module_builder.set(builder.use("original"), pair(7, 8)),
        check(
            builder.equal(builder.module_builder.operator_add(at("original", 0), at("original", 1)), builder.number(15))
        ),
        builder.let(
            "labeled",
            builder.module_builder.labeled(
                "labeled",
                builder.sequence(builder.module_builder.return_to("labeled", builder.call(swap, pair(9, 10)))),
            ),
        ),
        check(
            builder.equal(builder.module_builder.operator_sub(at("labeled", 0), at("labeled", 1)), builder.number(1))
        ),
        check(builder.equal(lower_use("pair_size"), builder.number(8))),
        check(builder.equal(lower_use("pair_alignment"), builder.number(4))),
        check(builder.equal(lower_use("trio_size"), builder.number(24))),
        check(builder.equal(lower_use("trio_alignment"), builder.number(8))),
    ]


def _layouts(builder, top):
    """Top-level statements binding the pair's and the trio's size and alignment (host ints, from the lowered
    types: a const function's argument must come from an inner block)."""
    top.append(builder.let("values", builder.import_local("values", values.FILE)))
    for tuple_name in ["pair", "trio"]:
        for what in ["size", "alignment"]:
            top.append(
                builder.let(
                    tuple_name + "_" + what,
                    builder.call(builder.field(builder.use("values"), what), builder.use(tuple_name + "_type")),
                )
            )


def _swap_body(builder, pair_type):
    """swap(p) -> (p.1, p.0)."""
    return builder.module_builder.as_(
        builder.tuple(
            builder.module_builder.field(builder.use("input"), builder.number(1)),
            builder.module_builder.field(builder.use("input"), builder.number(0)),
        ),
        pair_type,
    )


def module(builder):
    app = AppTest(builder)
    app.primitive("f64")
    app.let(
        "pair_type",
        builder.call(
            builder.field(app.target_use(), "tuple"), builder.tuple(builder.use("type_i32"), builder.use("type_i32"))
        ),
    )
    app.let(
        "trio_type",
        builder.call(
            builder.field(app.target_use(), "tuple"),
            builder.tuple(builder.use("type_i32"), builder.use("type_f64"), builder.use("type_i32")),
        ),
    )
    app.function_type("swap_function_type", ["pair_type"], "pair_type")
    check = app.top_start()
    _layouts(builder, app.top)
    lower_use = app.lower_use

    def pair(first, second):
        return builder.module_builder.as_(
            builder.tuple(builder.number(first), builder.number(second)), lower_use("pair_type")
        )

    app.function("swap", ["input"], "swap_function_type", _swap_body(builder, lower_use("pair_type")))
    return app.finish(_checks(builder, lower_use, check, pair, lower_use("swap")))
