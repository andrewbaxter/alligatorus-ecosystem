"""vec-test.atz: an llvm app exercising vec-llvm.atz. It prints `hi` through a byte vec, then exits with the number of
failed checks (`fail N` each) on an i32 vec (push 100, sum, an i1 vec's length and elements, slice length, sum through
the slice, sub-slice length and element, write through a sub-slice element, pop, length, capacity, write through `at`,
clear, pop of the empty vec, insert, remove, extend, an `if` yielding an element on one arm and a temporary on the
other, in both orders: an `if` takes its first valued arm's type, so an element first is cast to the element type,
`if c { v.at(i) as i32 } else { -1 }`); then `pushed(v)` through a `lifetimes.mut` parameter (the length read, three
pushes, `v.at(n) = 7`) on an owned vec, through `pushed_via(v)` (the parameter first passed on to `pushed` inside an
`if`, then `v.len as usize`, a push and `v.at(n) = 8`: a parameter's call-argument use leaves no reservation standing),
with the length and elements checked after; then `pv.push(pv.at(0))`: the receiver is held shared while the
element reference is copied into the value argument and borrowed mutably only at the call (two-phase, as in Rust).

vec-test-err-cast.atz (mode `err_cast`) must fail to build: an owned vec of i32 cast to the owned vec of u8. Both
are handles over the same pointer representation, and a type's identity is its own (values.atz `ident_i`), so
neither the pointer type nor the other vec type takes the value for its own.

vec-test-err-temp.atz (mode `err_temp`) must fail to build: `if c { v.at(i) } else { -1 }`, the element uncast: the
`if` is the element's borrow type, and a temporary (the second arm) has no place to borrow.

vec-test-err-set.atz (mode `err_set`) must fail to build: `v.at(0) = { v.push(1); 5 }`: the element reference (a plain
heap place reached through the vec) holds a shared reservation of the vec until the assignment consumes it, and the
push in the value block mutates the vec while it stands (the push could move the elements)."""

from ..root_mode import APP, root_mode_finish
from ..llvm import app
from ..llvm.app import llvm_check, llvm_fails_body, llvm_setup, llvm_top, typed_func_dep

ERR_CAST = "err_cast"
ERR_TEMP = "err_temp"
ERR_SET = "err_set"

COUNT = 100
MESSAGE = b"hi"


def _lo(e, name):
    return e.lower(e.v(name))


def module(e, mode):
    setup = []
    llvm_setup(e, setup)
    setup.append(e.let("t_u8", e.fld(e.v("llvm"), "u8")))
    setup.append(e.let("t_i1", e.fld(e.v("llvm"), "i1")))
    setup.append(e.let("t_usize", e.fld(e.v("llvm"), "usize")))
    setup.append(e.let("t_void", e.fld(e.v("llvm"), "void")))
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
        for f in ["type", "new"]:
            top.append(e.let(vname + "_" + f, e.fld(e.v(vname), f)))
    top.append(
        e.let(
            "loop",
            e.fld(e.v("llvm"), "loop"),
        )
    )
    top.append(e.let("lt", e.import_local("lifetimes", "lifetimes.atz")))
    top.append(e.let("ints_mut", e.call(e.fld(e.v("lt"), "mut_type"), e.v("ints_type"))))
    # pushed(v): through a mutable borrow parameter, the length read, three elements pushed, the first of them
    # assigned (each use of the parameter ends with its statement)
    top.append(
        typed_func_dep(
            e,
            e.v("llvm"),
            "pushed",
            ["v"],
            ["ints_mut"],
            "t_void",
            e.seq(
                e.let("n", e.mb.as_(e.fld(e.v("v"), "len"), _lo(e, "t_usize"))),
                e.call(e.fld(e.v("v"), "push"), e.n(1)),
                e.call(e.fld(e.v("v"), "push"), e.n(2)),
                e.call(e.fld(e.v("v"), "push"), e.n(3)),
                e.mb.set(e.call(e.fld(e.v("v"), "at"), e.v("n")), e.mb.as_(e.n(7), _lo(e, "t_i32"))),
            ),
        )
    )

    # pushed_via(v): the parameter first passed on as a call argument (inside an `if` on a field read, as a flush
    # under a length check), then its length read and cast, then a push: every reservation of the argument use ends
    # with the call that consumed it, none stands when the receiver is promoted
    top.append(
        typed_func_dep(
            e,
            e.v("llvm"),
            "pushed_via",
            ["v"],
            ["ints_mut"],
            "t_void",
            e.seq(
                e.if_only(
                    e.mb.operator_gt(e.fld(e.v("v"), "len"), e.n(0)),
                    e.call(_lo(e, "pushed"), e.v("v")),
                ),
                e.let("n", e.mb.as_(e.fld(e.v("v"), "len"), _lo(e, "t_usize"))),
                e.call(e.fld(e.v("v"), "push"), e.n(4)),
                e.mb.set(e.call(e.fld(e.v("v"), "at"), e.v("n")), e.mb.as_(e.n(8), _lo(e, "t_i32"))),
            ),
        )
    )

    check = llvm_check(e, printf, lambda name: _lo(e, name))

    def method(v, name, *args):
        return e.call(e.fld(e.v(v), name), args[0] if len(args) == 1 else e.tup(*args))

    def counted_loop(label, limit, body, int_t="t_i32"):
        return app.counted_loop(e, _lo(e, "loop"), _lo(e, int_t), label, limit, body)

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
            "t_usize",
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
            "t_usize",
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
        # an `if` whose one branch is an element and the other a temporary
        *[
            check(
                e.eq(
                    e.if_else(
                        e.mb.operator_gt(e.fld(e.v("v"), "len"), e.n(at)),
                        e.mb.as_(method("v", "at", e.n(at)), _lo(e, "t_i32")),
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
    through = e.seq(
        e.let("pv", e.call(_lo(e, "ints_new"), e.tup())),
        method("pv", "push", e.n(5)),
        e.call(_lo(e, "pushed_via"), e.mb.as_(e.v("pv"), _lo(e, "ints_mut"))),
        check(e.eq(e.fld(e.v("pv"), "len"), e.n(5))),
        check(e.eq(method("pv", "at", e.n(0)), e.n(5))),
        check(e.eq(method("pv", "at", e.n(1)), e.n(7))),
        check(e.eq(method("pv", "at", e.n(3)), e.n(3))),
        check(e.eq(method("pv", "at", e.n(4)), e.n(8))),
        method("pv", "push", method("pv", "at", e.n(0))),
        check(e.eq(method("pv", "at", e.n(5)), e.n(5))),
    )
    if mode == APP:
        body = llvm_fails_body(e, [checks, through], lambda name: _lo(e, name))
    elif mode == ERR_CAST:
        body = e.seq(
            e.let("v", e.call(_lo(e, "ints_new"), e.tup())),
            e.let("bad", e.mb.as_(e.v("v"), _lo(e, "bytes_type"))),
            e.ret(e.n(0)),
        )
    elif mode == ERR_TEMP:
        body = e.seq(
            e.let("v", e.call(_lo(e, "ints_new"), e.tup())),
            method("v", "push", e.n(1)),
            e.let(
                "bad",
                e.if_else(
                    e.mb.operator_gt(e.fld(e.v("v"), "len"), e.n(0)),
                    method("v", "at", e.n(0)),
                    e.mb.as_(e.n(-1), _lo(e, "t_i32")),
                ),
            ),
            e.ret(e.n(0)),
        )
    elif mode == ERR_SET:
        body = e.seq(
            e.let("v", e.call(_lo(e, "ints_new"), e.tup())),
            method("v", "push", e.n(1)),
            e.mb.set(
                method("v", "at", e.n(0)),
                e.mb.labeled(
                    "__blk",
                    e.seq(method("v", "push", e.n(1)), e.mb.return_to("__blk", e.mb.as_(e.n(5), _lo(e, "t_i32")))),
                ),
            ),
            e.ret(e.n(0)),
        )
    else:
        raise AssertionError(mode)
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(
                    e.p("mod", e.v("ll")),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("main_fn_t")),
                    e.p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))
    return top
