"""closure-test.atz: an llvm app exercising closure-llvm.atz: one
`callable(i32) -> i32` signature; an accumulator closure whose captures are read and written across calls, a
closure over an owned capture (destroyed with the closure, counted into a cell), `closure.of` a plain function, and
`closure.callback_of` of a closure moved in (its owned callback destroys the closure when it drops); each exits with its
number of failed checks.

ERR_<name> builds a callback that would outlive the closure it is made from, which `callback_of` refuses (the build
fails): of a closure's binding not moved out (`cb_binding`: `callback_of(f)`) and of a borrow of it (`cb_ref`:
`callback_of(f as callable_ref)`)."""

from .. import target_mb as tm

from ..eco_mb import p
from ..memory import destructor
from ..target_mb import lib_func_dep, conv
from . import closure
from ..apps import LLVM, AppTest
from ..root_mode import APP

CELLS = ["counter_cell", "b_cell"]
ERR_STEPS = ["cb_binding", "cb_ref"]


def module(e, mode=APP):
    err = mode[4:] if mode.startswith("err_") else None
    app = AppTest(e, LLVM)
    lib = app.lib_v()
    app.prim("void")
    app.ptr("t_pv", "t_void")
    app.ptr("t_pi32", "t_i32")
    app.let("ptr_cast", e.fld(lib, "ptr_cast"))
    app.fn_type("unary_t", ["t_pv"], "t_void")
    app.fn_type("dbl_t", ["t_pv", "t_i32"], "t_i32")
    for name in CELLS:
        app.block(name, "t_i32", 4)
    check = app.lower()
    top = app.top
    lo = app.lo
    top.append(e.let("destructor", e.import_local("destructor", destructor.FILE_SYS)))
    top.append(e.let("closure", e.import_local("closure", closure.FILE)))

    def cell(ptr):
        return tm.ptr_at(e, conv(e, lo("ptr_cast"), ptr, lo("t_pi32")), e.n(0))

    def block(name):
        """The static block `name` as a `ptr(void)`."""
        blk = e.call(lo(name), e.tup())
        return conv(e, lo("ptr_cast"), blk, lo("t_pv"))

    def dep(name, params, ty_, body_):
        lib_func_dep(e, top, app.lib, name, params, e.v(ty_), e.seq(*body_))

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
    top.append(e.let("callable_ref", e.fld(e.v("callable_r"), "ref")))

    # The closures over the constants above.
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

    def bcell(name):
        return tm.ptr_at(e, conv(e, lo("ptr_cast"), e.call(lo(name), e.tup()), lo("t_pi32")), e.n(0))

    def call(v, arg):
        return e.call(e.fld(e.v(v), "call"), arg)

    def method(v, name):
        return e.call(e.fld(e.v(v), name), e.tup())

    def made(name, arg):
        return e.call(lo(name), arg)

    def callback_of(arg):
        return e.call(e.lower(e.fld(e.v("closure"), "callback_of")), arg)

    if err is not None:
        f = e.v("f")
        return app.finish(
            [
                e.let("f", made("acc_make", e.rec(p("total", e.n(10)), p("step", e.n(2))))),
                e.let("cb", callback_of(f if err == "cb_binding" else e.mb.as_(f, lo("callable_ref")))),
            ]
        )

    return app.finish(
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
                    e.mb.as_(block("b_cell"), lo("blk_own")),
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
                # the callback owns the closure moved in: its drop (at the block's end) destroys it
                e.let("cb", callback_of(method("pick", "move"))),
                # nothing destroyed while the closures live
                check(e.eq(bcell("counter_cell"), e.n(0))),
            ),
            check(e.eq(bcell("counter_cell"), e.n(1))),
        ],
    )
