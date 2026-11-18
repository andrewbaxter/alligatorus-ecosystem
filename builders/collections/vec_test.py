"""vec-test.atz: an llvm app exercising vec-llvm.atz. It prints `hi` through a byte vec, then exits with the number of failed
checks (`fail N` each) on an i32 vec (push 100, sum, an i1 vec's length and elements, slice length, sum through the slice, sub-slice length and element, write
through a sub-slice element, pop, length, capacity, write through `at`, clear, pop of the empty vec, insert, remove, extend, an `if` yielding an element in place on one arm and a temporary on
the other, in both orders: the temporary is spilled to a place of its own when the element's borrow types the `if`).

vec-test-err-cast.atz (mode `err_cast`) must fail to build: an owned vec of i32 cast to the owned vec of u8. Both
are handles over the same pointer representation, and a type's identity is its own (values.atz `ident_i`), so
neither the pointer type nor the other vec type takes the value for its own."""

from ..root_mode import APP, root_mode_finish
from .. import apps
from ..apps import llvm_check, llvm_fails_body, llvm_setup, llvm_top

ERR_CAST = "err_cast"

COUNT = 100
MESSAGE = b"hi"


def _lo(e, name):
    return e.lower(e.v(name))


def module(e, mode):
    setup = []
    llvm_setup(e, setup)
    setup.append(e.let("t_u8", e.fld(e.v("llvm"), "u8")))
    setup.append(e.let("t_i1", e.fld(e.v("llvm"), "i1")))
    setup.append(e.let("t_pu8", e.call(e.fld(e.v("llvm"), "ptr"), e.v("t_u8"))))
    setup.append(
        e.let(
            "main_fn_t",
            e.call(
                e.fld(e.v("llvm"), "fn"),
                e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32"))),
            ),
        )
    )

    top = []
    printf = llvm_top(e, top, setup)
    puts = e.lower(e.fld(e.v("c"), "puts"))
    top.append(e.let("vec", e.import_local("vec", "vec-llvm.atz")))
    for vname, elem in [("ints", "t_i32"), ("bytes", "t_u8"), ("bits", "t_i1")]:
        top.append(e.let(vname, e.call(e.fld(e.v("vec"), "type"), e.v(elem))))
        for f in ["type", "own", "new"]:
            top.append(e.let(vname + "_" + f, e.fld(e.v(vname), f)))
    top.append(
        e.let(
            "loop",
            e.fld(e.v("llvm"), "loop"),
        )
    )

    check = llvm_check(e, printf, lambda name: _lo(e, name))

    def method(v, name, *args):
        return e.call(e.fld(e.v(v), name), args[0] if len(args) == 1 else e.tup(*args))

    def counted_loop(label, limit, body):
        return apps.counted_loop(e, _lo(e, "loop"), _lo(e, "t_i32"), label, limit, body)

    checks = e.seq(
        e.let("s", e.call(_lo(e, "bytes_new"), e.tup())),
        *[method("s", "push", e.n(b)) for b in MESSAGE + b"\0"],
        e.call(puts, e.fld(e.v("s"), "data")),
        e.let("v", e.call(_lo(e, "ints_new"), e.tup())),
        counted_loop("fill", COUNT, method("v", "push", e.v("i"))),
        check(e.eq(e.fld(e.v("v"), "len"), e.n(COUNT))),
        check(e.mb.operator_ge(e.fld(e.v("v"), "cap"), e.n(COUNT))),
        # a vec of the 1-bit integer: a boolean takes a byte in memory
        e.let("bv", e.call(_lo(e, "bits_new"), e.tup())),
        method("bv", "push", e.eq(e.fld(e.v("v"), "len"), e.n(COUNT))),
        method("bv", "push", e.eq(e.fld(e.v("v"), "len"), e.n(COUNT + 1))),
        method("bv", "push", e.eq(e.fld(e.v("v"), "len"), e.n(COUNT))),
        check(e.eq(e.fld(e.v("bv"), "len"), e.n(3))),
        check(method("bv", "at", e.n(0))),
        check(e.not_(method("bv", "at", e.n(1)))),
        check(method("bv", "at", e.n(2))),
        e.let("sum", e.mb.as_(e.n(0), _lo(e, "t_i32"))),
        counted_loop(
            "sum",
            COUNT,
            e.mb.set(e.v("sum"), e.mb.operator_add(e.v("sum"), method("v", "at", e.v("i")))),
        ),
        check(e.eq(e.v("sum"), e.n(COUNT * (COUNT - 1) // 2))),
        e.let("s", method("v", "slice", e.tup())),
        check(e.eq(e.fld(e.v("s"), "len"), e.n(COUNT))),
        e.let("sum2", e.mb.as_(e.n(0), _lo(e, "t_i32"))),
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
                    e.p("none", e.mb.as_(e.n(-1), _lo(e, "t_i32"))),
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
                    e.p("none", e.mb.as_(e.n(-1), _lo(e, "t_i32"))),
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
        e.let("v2", e.call(_lo(e, "ints_new"), e.tup())),
        method("v2", "push", e.n(5)),
        method("v2", "push", e.n(6)),
        method("v", "extend", method("v2", "slice", e.tup())),
        check(e.eq(e.fld(e.v("v"), "len"), e.n(5))),
        check(e.eq(method("v", "at", e.n(4)), e.n(6))),
        # an `if` whose one branch is an element in place and the other a temporary
        *[
            check(
                e.eq(
                    e.if_else(
                        e.mb.operator_gt(e.fld(e.v("v"), "len"), e.n(at)),
                        method("v", "at", e.n(at)),
                        e.mb.as_(e.n(-1), _lo(e, "t_i32")),
                    ),
                    e.n(want),
                )
            )
            for at, want in [(4, 6), (5, -1)]
        ],
        check(
            e.eq(
                e.if_else(
                    e.mb.operator_gt(e.n(4), e.fld(e.v("v"), "len")),
                    e.mb.as_(e.n(-1), _lo(e, "t_i32")),
                    method("v", "at", e.n(4)),
                ),
                e.n(6),
            )
        ),
    )
    if mode == APP:
        body = llvm_fails_body(e, [checks], lambda name: _lo(e, name))
    elif mode == ERR_CAST:
        body = e.seq(
            e.let("v", e.call(_lo(e, "ints_new"), e.tup())),
            e.let("bad", e.mb.as_(e.v("v"), _lo(e, "bytes_own"))),
            e.ret(e.n(0)),
        )
    else:
        raise AssertionError(mode)
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("llvm"), "export_fn"),
                e.rec(
                    e.p("mod", e.v("ll")),
                    e.p("name", e.s("main")),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("main_fn_t")),
                    e.p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("llvm"), e.v("ll")))
    return top
