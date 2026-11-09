"""closure-test-wasm.atz: a WASI app exercising closure-wasm.atz: one `callable(i32) -> i32` signature; an
accumulator closure whose captures are read and written across calls, a closure over an owned capture (destroyed
with the closure, counted into a cell), and `closure.of` a plain function; its exit status has a bit per failed
check."""

from .. import target_mb as tm

from ..eco_mb import p
from ..memory import destructor
from ..target_mb import lib_func_dep, conv
from . import closure_wasm
from ..apps import fails_check, wasi_finish, wasi_proc_exit, wasi_setup

TYPES = [
    "m",
    "proc_exit_fn_t",
    "start_fn_t",
    "t_i32",
    "t_u32",
    "t_void",
    "t_pv",
    "t_pi32",
]
CELLS = ["counter_cell", "b_cell"]
DEPS = ["blk_destroy", "dbl"]
DECLARED = ["blk_t", "blk_own", "callable_t", "callable_own"]
MADE = ["acc_make", "kacc_make", "over_make", "dbl_make"]


def module(e):
    # The first stage: the types, the cells, the functions, the owned block type and the callable signature.
    top = []
    wasi_setup(e, top)
    top.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    top.append(e.let("closure", e.import_local("closure", closure_wasm.FILE)))
    top.append(e.let("ptr_cast", e.fld(e.v("wasm"), "ptr_cast")))
    top.append(e.let("t_pi32", e.call(e.fld(e.v("wasm"), "ptr"), e.v("t_i32"))))

    def fn_t(params, ret):
        return e.call(
            e.fld(e.v("wasm"), "fn"),
            e.rec(p("params", e.tup(*[e.v(n) for n in params])), p("ret", e.v(ret))),
        )

    top.append(e.let("start_fn_t", fn_t([], "t_void")))
    top.append(e.let("unary_t", fn_t(["t_pv"], "t_void")))
    top.append(e.let("dbl_t", fn_t(["t_pv", "t_i32"], "t_i32")))
    for name in CELLS:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("wasm"), "alloc_dep"),
                    e.rec(p("name", e.s(name)), p("size", e.n(4))),
                ),
            )
        )

    def cell(ptr):
        return tm.ptr_at(e, conv(e, e.lower(e.v("ptr_cast")), ptr, e.lower(e.v("t_pi32"))), e.n(0))

    def block(name):
        return e.mb.as_(e.call(e.lower(e.v(name)), e.tup()), e.lower(e.v("t_pv")))

    def dep(name, params, ty_, body_):
        lib_func_dep(e, top, "wasm", name, params, e.v(ty_), e.seq(*body_))

    counter = cell(block("counter_cell"))
    dep(
        "blk_destroy",
        ["v"],
        "unary_t",
        [e.mb.set(counter, e.mb.operator_add(counter, e.n(1)))],
    )
    dep("dbl", ["v", "n"], "dbl_t", [e.ret(e.mb.operator_mul(e.v("n"), e.n(2)))])
    top.append(
        e.let(
            "blk_r",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(
                    p("under", e.v("t_pv")),
                    p(
                        "destroy",
                        e.stage(e.call(e.lower(e.v("blk_destroy")), e.v("self"))),
                    ),
                ),
            ),
        )
    )
    top.append(e.let("blk_t", e.fld(e.v("blk_r"), "type")))
    top.append(e.let("blk_own", e.fld(e.v("blk_r"), "own")))
    top.append(
        e.let(
            "callable_r",
            e.call(
                e.fld(e.v("closure"), "callable"),
                e.rec(p("arg", e.v("t_i32")), p("ret", e.v("t_i32"))),
            ),
        )
    )
    top.append(e.let("callable_t", e.fld(e.v("callable_r"), "type")))
    top.append(e.let("callable_own", e.fld(e.v("callable_r"), "own")))

    # The second stage: the closures over the first stage's constants.
    top.append(e.let("ptr_cast", e.fld(e.v("wasm"), "ptr_cast")))

    def self_cap(name):
        return e.fld(e.v("self"), name)

    # acc: total += step * arg, yielding total (two i32 captures, read and written)
    acc_body = e.seq(
        e.mb.set(
            self_cap("total"),
            e.mb.operator_add(self_cap("total"), e.mb.operator_mul(self_cap("step"), e.v("arg"))),
        ),
        e.ret(self_cap("total")),
    )
    # over: the owned block's cell plus arg (an owned capture, read as a borrow)
    over_body = e.seq(e.ret(e.mb.operator_add(cell(self_cap("b")), e.v("arg"))))
    for name, caps, body_ in [
        ("acc", [("total", "t_i32"), ("step", "t_i32")], acc_body),
        ("over", [("b", "blk_t")], over_body),
    ]:
        top.append(
            e.let(
                name + "_make",
                e.fld(
                    e.call(
                        e.fld(e.v("closure"), "new"),
                        e.rec(
                            p("callable", e.v("callable_t")),
                            p("capture", e.rec(*[p(cn, e.v(ct)) for cn, ct in caps])),
                            p("body", e.stage(body_)),
                        ),
                    ),
                    "make",
                ),
            )
        )

    # kacc: the accumulator with captures keyed by an integer (the total) and a boolean (the step)
    def kcap(key):
        return e.mb.field(e.v("self"), key)

    kacc_body = e.seq(
        e.mb.set(kcap(e.n(0)), e.mb.operator_add(kcap(e.n(0)), e.mb.operator_mul(kcap(e.b(True)), e.v("arg")))),
        e.ret(kcap(e.n(0))),
    )
    top.append(
        e.let(
            "kacc_make",
            e.fld(
                e.call(
                    e.fld(e.v("closure"), "new"),
                    e.rec(
                        p("callable", e.v("callable_t")),
                        p("capture", e.mb.record([(e.n(0), e.v("t_i32")), (e.b(True), e.v("t_i32"))])),
                        p("body", e.stage(kacc_body)),
                    ),
                ),
                "make",
            ),
        )
    )
    top.append(
        e.let(
            "dbl_make",
            e.fld(
                e.call(
                    e.fld(e.v("closure"), "of"),
                    e.rec(p("callable", e.v("callable_t")), p("fn", e.v("dbl"))),
                ),
                "make",
            ),
        )
    )

    # The module.
    top.append(e.let("ptr_cast", e.fld(e.v("wasm"), "ptr_cast")))
    wasi_proc_exit(e, top)

    def lo(name):
        return e.lower(e.v(name))

    check = fails_check(e)

    def bcell(name):
        return tm.ptr_at(e, conv(e, lo("ptr_cast"), e.call(lo(name), e.tup()), lo("t_pi32")), e.n(0))

    def call(v, arg):
        return e.call(e.fld(e.v(v), "call"), arg)

    def method(v, name):
        return e.call(e.fld(e.v(v), name), e.tup())

    def made(name, arg):
        return e.call(lo(name), arg)

    wasi_finish(
        e,
        top,
        lo,
        [
            e.mb.set(bcell("counter_cell"), e.n(0)),
            e.mb.set(bcell("b_cell"), e.n(100)),
            e.seq(
                e.let("f", made("acc_make", e.rec(p("total", e.n(10)), p("step", e.n(2))))),
                check(e.eq(call("f", e.n(1)), e.n(12))),
                check(e.eq(call("f", e.n(3)), e.n(18))),
                e.let("kf", made("kacc_make", e.mb.record([(e.n(0), e.n(10)), (e.b(True), e.n(2))]))),
                check(e.eq(call("kf", e.n(1)), e.n(12))),
                check(e.eq(call("kf", e.n(3)), e.n(18))),
                e.let("g", made("dbl_make", e.tup())),
                check(e.eq(call("g", e.n(21)), e.n(42))),
                e.let(
                    "b",
                    e.mb.as_(
                        e.mb.as_(e.call(lo("b_cell"), e.tup()), lo("t_pv")),
                        lo("blk_own"),
                    ),
                ),
                e.let(
                    "h",
                    made(
                        "over_make",
                        e.rec(p("b", e.call(e.fld(e.v("b"), "move"), e.tup()))),
                    ),
                ),
                check(e.eq(call("h", e.n(5)), e.n(105))),
                # two closures of one signature are values of one type: rebinding drops f's closure, pick then owns h's
                e.let("pick", method("f", "move")),
                e.mb.set(e.v("pick"), method("h", "move")),
                check(e.eq(call("pick", e.n(7)), e.n(107))),
                # nothing destroyed while the closures live
                check(e.eq(bcell("counter_cell"), e.n(0))),
            ),
            check(e.eq(bcell("counter_cell"), e.n(1))),
        ],
    )
    return top
