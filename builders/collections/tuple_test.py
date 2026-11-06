"""tuple-test-wasm.atz / tuple-test.atz: apps exercising the targets' tuple values (wasm multi-value, llvm first-class
aggregates): a tuple built from a host tuple, bound, read by component, passed to and returned from a function,
yielded by an `if`, assigned through its binding and returned through a labeled block; and the tuples' storage layout
(values.atz `size`/`align`: a pair of i32 is 8 bytes aligned to 4, an (i32, f64, i32) is 24 bytes aligned to 8, as C
lays out a struct). The wasm app exits with the number of failed checks; the llvm app prints `pass` or `fail` per
check."""

from ..core import values
from ..apps import AppTest


def _checks(e, lo, check, pair, swap):
    """The checks over a pair type `pair(a, b)` (a host pair cast to the target tuple) and `swap`, the function
    swapping a pair's components."""

    def at(v, i):
        return e.mb.field(e.v(v), e.n(i))

    return [
        e.let("t", pair(3, 4)),
        check(e.eq(at("t", 0), e.n(3))),
        check(e.eq(at("t", 1), e.n(4))),
        e.let("r", e.call(swap, e.v("t"))),
        check(e.eq(at("r", 0), e.n(4))),
        check(e.eq(at("r", 1), e.n(3))),
        e.let("u", e.if_else(e.eq(at("r", 0), e.n(4)), pair(1, 2), pair(5, 6))),
        check(e.eq(at("u", 0), e.n(1))),
        check(e.eq(at("u", 1), e.n(2))),
        e.mb.set(e.v("t"), pair(7, 8)),
        check(e.eq(e.mb.operator_add(at("t", 0), at("t", 1)), e.n(15))),
        e.let(
            "w",
            e.mb.labeled("w", e.seq(e.mb.return_to("w", e.call(swap, pair(9, 10))))),
        ),
        check(e.eq(e.mb.operator_sub(at("w", 0), at("w", 1)), e.n(1))),
        check(e.eq(lo("pair_size"), e.n(8))),
        check(e.eq(lo("pair_align"), e.n(4))),
        check(e.eq(lo("trio_size"), e.n(24))),
        check(e.eq(lo("trio_align"), e.n(8))),
    ]


def _layouts(e, top):
    """Top-level statements binding the pair's and the trio's size and alignment (host ints, from the lowered
    types: a const function's argument must come from an inner block)."""
    top.append(e.let("values", e.import_local("values", values.FILE)))
    for t in ["pair", "trio"]:
        for what in ["size", "align"]:
            top.append(
                e.let(t + "_" + what, e.call(e.fld(e.v("values"), what), e.v(t + "_t")))
            )


def _swap_body(e, pair_t):
    """swap(p) -> (p.1, p.0)."""
    return e.mb.as_(
        e.tup(e.mb.field(e.v("p"), e.n(1)), e.mb.field(e.v("p"), e.n(0))), pair_t
    )


def module(e, kind):
    app = AppTest(e, kind)
    app.prim("f64")
    app.let(
        "pair_t", e.call(e.fld(app.lib_v(), "tuple"), e.tup(e.v("t_i32"), e.v("t_i32")))
    )
    app.let(
        "trio_t",
        e.call(
            e.fld(app.lib_v(), "tuple"), e.tup(e.v("t_i32"), e.v("t_f64"), e.v("t_i32"))
        ),
    )
    app.fn_type("swap_fn_t", ["pair_t"], "pair_t")
    check = app.lower()
    _layouts(e, app.top)
    lo = app.lo

    def pair(a, b):
        return e.mb.as_(e.tup(e.n(a), e.n(b)), lo("pair_t"))

    app.func("swap", ["p"], "swap_fn_t", _swap_body(e, lo("pair_t")))
    return app.finish(_checks(e, lo, check, pair, lo("swap")))
