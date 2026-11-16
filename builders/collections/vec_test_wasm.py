"""vec-test-wasm.atz: a WASI app exercising vec-wasm.atz. It prints `ok` through a byte vec and exits with the
number of failed checks on an i32 vec (push 100, sum, slice checks as in vec-test.atz, pop, length, capacity) and on
a vec of (i32, i32) pairs (push, read by component, assign through `at`)."""

from .. import target_mb as tm

from .. import apps
from ..apps import fails_check, wasi_finish, wasi_setup, wasi_top

COUNT = 100
MESSAGE = b"ok\n"


def module(e):
    setup = []
    wasi_setup(e, setup)
    setup.append(e.let("fd_write_fn_t", e.fld(e.v("wasi"), "fd_write_t")))
    setup.append(
        e.let(
            "start_fn_t",
            e.call(
                e.fld(e.v("wasm"), "fn"),
                e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_void"))),
            ),
        )
    )
    for name in ["ptr_cast", "ptr_to_int"]:
        setup.append(e.let(name, e.fld(e.v("wasm"), name)))
    setup.append(
        e.let(
            "pair_t",
            e.call(e.fld(e.v("wasm"), "tuple"), e.tup(e.v("t_i32"), e.v("t_i32"))),
        )
    )

    top = []
    wasi_top(e, top, setup)
    top.append(e.let("vec", e.import_local("vec", "vec-wasm.atz")))
    top.append(
        e.let(
            "fd_write",
            e.call(
                e.fld(e.v("wasm"), "import_fn"),
                e.rec(
                    e.p("module", e.fld(e.v("wasi"), "module")),
                    e.p("name", e.s("fd_write")),
                    e.p("ty", e.v("fd_write_fn_t")),
                ),
            ),
        )
    )
    for vname, elem in [("ints", "t_i32"), ("bytes", "t_u8"), ("pairs", "pair_t")]:
        top.append(e.let(vname, e.call(e.fld(e.v("vec"), "type"), e.v(elem))))
        for f in ["type", "own", "new"]:
            top.append(e.let(vname + "_" + f, e.fld(e.v(vname), f)))
    # The iovec (address, length) and the written-count cell fd_write fills, as u32 data blocks.
    for name, values in [("iov", e.tup(e.n(0), e.n(0))), ("nwritten", e.tup(e.n(0)))]:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("wasm"), "data_fn"),
                    e.rec(
                        e.p("mod", e.v("m")),
                        e.p("name", e.s(name)),
                        e.p("elem", e.v("t_u32")),
                        e.p("values", values),
                        e.p(
                            "relocs", e.list_new(e.rec(e.p("index", e.mb.types_int()), e.p("decl", e.mb.eval_value())))
                        ),
                    ),
                ),
            )
        )

    def lo(name):
        return e.lower(e.v(name))

    check = fails_check(e)

    def method(v, name, *args):
        return e.call(e.fld(e.v(v), name), args[0] if len(args) == 1 else e.tup(*args))

    def pair(a, b):
        return e.mb.as_(e.tup(e.n(a), e.n(b)), lo("pair_t"))

    def pair_at(i, c):
        return e.mb.field(method("w", "at", e.n(i)), e.n(c))

    def counted_loop(label, limit, body):
        return apps.counted_loop(
            e,
            e.lower(e.call(e.fld(e.v("wasm"), "loop_fn"), e.rec())),
            lo("t_i32"),
            label,
            limit,
            body,
        )

    wasi_finish(
        e,
        top,
        lo,
        [
            e.seq(
                e.let("v", e.call(lo("ints_new"), e.tup())),
                counted_loop("fill", COUNT, method("v", "push", e.v("i"))),
                check(e.eq(e.fld(e.v("v"), "len"), e.n(COUNT))),
                check(e.mb.operator_ge(e.fld(e.v("v"), "cap"), e.n(COUNT))),
                e.let("sum", e.mb.as_(e.n(0), lo("t_i32"))),
                counted_loop(
                    "sum",
                    COUNT,
                    e.mb.set(
                        e.v("sum"),
                        e.mb.operator_add(e.v("sum"), method("v", "at", e.v("i"))),
                    ),
                ),
                check(e.eq(e.v("sum"), e.n(COUNT * (COUNT - 1) // 2))),
                e.let("s", method("v", "slice", e.tup())),
                check(e.eq(e.fld(e.v("s"), "len"), e.n(COUNT))),
                e.let("sum2", e.mb.as_(e.n(0), lo("t_i32"))),
                counted_loop(
                    "sum2",
                    COUNT,
                    e.mb.set(
                        e.v("sum2"),
                        e.mb.operator_add(e.v("sum2"), e.call(e.fld(e.v("s"), "at"), e.v("i"))),
                    ),
                ),
                check(e.eq(e.v("sum2"), e.n(COUNT * (COUNT - 1) // 2))),
                e.let("s2", e.call(e.fld(e.v("s"), "sub"), e.tup(e.n(10), e.n(20)))),
                check(e.eq(e.fld(e.v("s2"), "len"), e.n(10))),
                check(e.eq(e.call(e.fld(e.v("s2"), "at"), e.n(0)), e.n(10))),
                e.mb.set(e.call(e.fld(e.v("s2"), "at"), e.n(1)), e.n(777)),
                check(e.eq(method("v", "at", e.n(11)), e.n(777))),
                check(
                    e.eq(
                        e.match_of(
                            method("v", "pop", e.tup()),
                            "p",
                            None,
                            e.p("some", e.v("p")),
                            e.p("none", e.mb.as_(e.n(-1), lo("t_i32"))),
                        ),
                        e.n(COUNT - 1),
                    )
                ),
                check(e.eq(e.fld(e.v("v"), "len"), e.n(COUNT - 1))),
                e.mb.set(method("v", "at", e.n(3)), e.n(1000)),
                check(e.eq(method("v", "at", e.n(3)), e.n(1000))),
                method("v", "clear", e.tup()),
                check(e.eq(e.fld(e.v("v"), "len"), e.n(0))),
                check(
                    e.eq(
                        e.match_of(
                            method("v", "pop", e.tup()),
                            "p",
                            None,
                            e.p("some", e.v("p")),
                            e.p("none", e.mb.as_(e.n(-1), lo("t_i32"))),
                        ),
                        e.n(-1),
                    )
                ),
                method("v", "push", e.n(1)),
                method("v", "push", e.n(2)),
                method("v", "push", e.n(3)),
                method("v", "insert", e.tup(e.n(1), e.n(9))),
                check(e.eq(method("v", "at", e.n(1)), e.n(9))),
                check(e.eq(method("v", "at", e.n(3)), e.n(3))),
                check(e.eq(e.fld(e.v("v"), "len"), e.n(4))),
                check(e.eq(method("v", "remove", e.n(0)), e.n(1))),
                check(e.eq(method("v", "at", e.n(0)), e.n(9))),
                check(e.eq(e.fld(e.v("v"), "len"), e.n(3))),
                e.let("v2", e.call(lo("ints_new"), e.tup())),
                method("v2", "push", e.n(5)),
                method("v2", "push", e.n(6)),
                method("v", "extend", method("v2", "slice", e.tup())),
                check(e.eq(e.fld(e.v("v"), "len"), e.n(5))),
                check(e.eq(method("v", "at", e.n(4)), e.n(6))),
                e.let("w", e.call(lo("pairs_new"), e.tup())),
                method("w", "push", pair(1, 2)),
                method("w", "push", pair(10, 20)),
                method("w", "push", pair(30, 40)),
                check(e.eq(e.fld(e.v("w"), "len"), e.n(3))),
                check(e.eq(pair_at(0, 1), e.n(2))),
                check(e.eq(pair_at(2, 0), e.n(30))),
                e.mb.set(method("w", "at", e.n(1)), pair(7, 8)),
                check(e.eq(pair_at(1, 0), e.n(7))),
                check(e.eq(pair_at(1, 1), e.n(8))),
                check(e.eq(pair_at(0, 1), e.n(2))),
                check(e.eq(pair_at(2, 1), e.n(40))),
                e.let("s", e.call(lo("bytes_new"), e.tup())),
                *[method("s", "push", e.n(b)) for b in MESSAGE],
                e.mb.set(
                    tm.ptr_at(e, lo("iov"), e.n(0)),
                    tm.conv(e, lo("ptr_to_int"), e.fld(e.v("s"), "data"), lo("t_u32")),
                ),
                e.mb.set(
                    tm.ptr_at(e, lo("iov"), e.n(1)),
                    e.call(e.fld(e.fld(e.v("s"), "len"), "wrap"), lo("t_u32")),
                ),
                e.call(
                    lo("fd_write"),
                    e.tup(
                        e.n(1),
                        tm.conv(e, lo("ptr_cast"), lo("iov"), lo("t_pv")),
                        e.n(1),
                        lo("nwritten"),
                    ),
                ),
            )
        ],
    )
    return top
