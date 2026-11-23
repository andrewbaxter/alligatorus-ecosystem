"""tuple-test.atz: an llvm app exercising the target's tuple values (first-class aggregates): a tuple built from a host tuple, bound, read by component, passed to and returned from a function,
yielded by an `if`, assigned through its binding and returned through a labeled block; and the tuples' storage layout
(values.atz `size`/`align`: a pair of i32 is 8 bytes aligned to 4, an (i32, f64, i32) is 24 bytes aligned to 8, as C
lays out a struct). The app exits with the number of failed checks."""

from ..core import values
from ..llvm.app import AppTest


def _checks(builder, lo, check, pair, swap):
    """The checks over a pair type `pair(a, b)` (a host pair cast to the target tuple) and `swap`, the function
    swapping a pair's components."""

    def at(v, i):
        return builder.module_builder.field(builder.use(v), builder.number(i))

    return [
        builder.let("t", pair(3, 4)),
        check(builder.equal(at("t", 0), builder.number(3))),
        check(builder.equal(at("t", 1), builder.number(4))),
        builder.let("r", builder.call(swap, builder.use("t"))),
        check(builder.equal(at("r", 0), builder.number(4))),
        check(builder.equal(at("r", 1), builder.number(3))),
        builder.let("u", builder.if_else(builder.equal(at("r", 0), builder.number(4)), pair(1, 2), pair(5, 6))),
        check(builder.equal(at("u", 0), builder.number(1))),
        check(builder.equal(at("u", 1), builder.number(2))),
        builder.module_builder.set(builder.use("t"), pair(7, 8)),
        check(builder.equal(builder.module_builder.operator_add(at("t", 0), at("t", 1)), builder.number(15))),
        builder.let(
            "w",
            builder.module_builder.labeled(
                "w", builder.sequence(builder.module_builder.return_to("w", builder.call(swap, pair(9, 10))))
            ),
        ),
        check(builder.equal(builder.module_builder.operator_sub(at("w", 0), at("w", 1)), builder.number(1))),
        check(builder.equal(lo("pair_size"), builder.number(8))),
        check(builder.equal(lo("pair_align"), builder.number(4))),
        check(builder.equal(lo("trio_size"), builder.number(24))),
        check(builder.equal(lo("trio_align"), builder.number(8))),
    ]


def _layouts(builder, top):
    """Top-level statements binding the pair's and the trio's size and alignment (host ints, from the lowered
    types: a const function's argument must come from an inner block)."""
    top.append(builder.let("values", builder.import_local("values", values.FILE)))
    for t in ["pair", "trio"]:
        for what in ["size", "align"]:
            top.append(
                builder.let(
                    t + "_" + what, builder.call(builder.field(builder.use("values"), what), builder.use(t + "_t"))
                )
            )


def _swap_body(builder, pair_t):
    """swap(p) -> (p.1, p.0)."""
    return builder.module_builder.as_(
        builder.tuple(
            builder.module_builder.field(builder.use("p"), builder.number(1)),
            builder.module_builder.field(builder.use("p"), builder.number(0)),
        ),
        pair_t,
    )


def module(builder):
    app = AppTest(builder)
    app.prim("f64")
    app.let(
        "pair_t",
        builder.call(builder.field(app.lib_v(), "tuple"), builder.tuple(builder.use("t_i32"), builder.use("t_i32"))),
    )
    app.let(
        "trio_t",
        builder.call(
            builder.field(app.lib_v(), "tuple"),
            builder.tuple(builder.use("t_i32"), builder.use("t_f64"), builder.use("t_i32")),
        ),
    )
    app.fn_type("swap_fn_t", ["pair_t"], "pair_t")
    check = app.lower()
    _layouts(builder, app.top)
    lo = app.lo

    def pair(a, b):
        return builder.module_builder.as_(builder.tuple(builder.number(a), builder.number(b)), lo("pair_t"))

    app.func("swap", ["p"], "swap_fn_t", _swap_body(builder, lo("pair_t")))
    return app.finish(_checks(builder, lo, check, pair, lo("swap")))
