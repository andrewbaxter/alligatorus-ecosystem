"""iface-tagged-test.atz / iface-tagged-test-wasm.atz: apps exercising iface-tagged-<kind>.atz: a `shape` interface
(`area() -> i32`) over two plain records (`sq {side}`, `rt {w, h}`) and an owned block (destructor.atz, a destroy
counting into a cell; its method takes a shared borrow), each value's area read through the interface: a plain
record's by value; an owned block's through a borrow of the interface value, which a bound block moves into (and is
destroyed with, after the call), and a bound interface value (a bound block converted: an owned temporary converts
to nothing, destructor.atz) is read in place, destroyed with its scope. The llvm app prints `pass` or `fail` per
check (9 checks); the wasm app exits with the number of failed checks.
"""

from .. import target_mb as tm
from ..apps import AppTest, typed_func_dep

WASM = "wasm"
LLVM = "llvm"
FILES = {LLVM: "iface-tagged-test.atz", WASM: "iface-tagged-test-wasm.atz"}


def module(e, kind):
    app = AppTest(e, kind)
    if kind == LLVM:
        app.prim("void")
        app.ptr("t_pv", "t_void")
    app.ptr("t_pi32", "t_i32")
    app.let("ptr_cast", e.fld(app.lib_v(), "ptr_cast"))
    app.block("count", "t_i32", 4)
    check = app.lower()
    top = app.top
    lo = app.lo
    lib = e.v(app.lib)
    if kind == WASM:
        top.append(e.let("heap", e.import_local("wasm_alloc", "wasm-alloc.atz")))
    top.append(e.let("iface", e.import_local("iface", "iface-tagged-%s.atz" % kind)))
    top.append(e.let("destructor", e.import_local("destructor", "destructor.atz")))

    def fn_dep(name, params, param_types, ret, body_):
        return typed_func_dep(e, lib, name, params, param_types, ret, body_)

    def cell():
        return tm.ptr_at(e, tm.conv(e, lo("ptr_cast"), e.call(lo("count"), e.tup()), lo("t_pi32")), e.n(0))

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    # the owned block: its destroy counts into the cell
    top.append(fn_dep("destroy", ["p"], ["t_pv"], "t_void", e.mb.set(cell(), e.mb.operator_add(cell(), e.n(1)))))
    top.append(
        e.let(
            "blk",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(e.p("under", e.v("t_pv")), e.p("destroy", e.stage(e.call(lo("destroy"), e.v("self"))))),
            ),
        )
    )
    for f in ["type", "ref", "own"]:
        top.append(e.let("blk_" + f, e.fld(e.v("blk"), f)))
    top.append(e.let("sq_t", e.call(e.fld(lib, "record"), e.rec(e.p("side", e.v("t_i32"))))))
    top.append(e.let("rt_t", e.call(e.fld(lib, "record"), e.rec(e.p("w", e.v("t_i32")), e.p("h", e.v("t_i32"))))))
    top.append(
        fn_dep(
            "sq_area",
            ["q"],
            ["sq_t"],
            "t_i32",
            e.seq(e.ret(e.mb.operator_mul(e.fld(e.v("q"), "side"), e.fld(e.v("q"), "side")))),
        )
    )
    top.append(
        fn_dep(
            "rt_area",
            ["q"],
            ["rt_t"],
            "t_i32",
            e.seq(e.ret(e.mb.operator_mul(e.fld(e.v("q"), "w"), e.fld(e.v("q"), "h")))),
        )
    )
    # the block's method takes a shared borrow of it (an owned self never moves out of the interface value)
    top.append(fn_dep("blk_area", ["q"], ["blk_ref"], "t_i32", e.seq(e.ret(i32(7)))))

    def impl(self_, area):
        return e.rec(e.p("self", e.v(self_)), e.p("methods", e.rec(e.p("area", e.v(area)))))

    top.append(
        e.let(
            "shape",
            e.call(
                e.fld(e.v("iface"), "declare"),
                e.rec(
                    e.p("methods", e.rec(e.p("area", e.v("t_i32")))),
                    e.p(
                        "impls",
                        e.rec(
                            e.p("sq", impl("sq_t", "sq_area")),
                            e.p("rt", impl("rt_t", "rt_area")),
                            e.p("blk", impl("blk_type", "blk_area")),
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(e.let("shape_t", e.fld(e.v("shape"), "type")))
    top.append(e.let("area", e.call_m(e.fld(e.v("shape"), "methods"), "get", e.s("area"))))

    def area(recv):
        return e.call(lo("area"), e.tup(recv))

    def block():
        heap = e.fld(lo("heap"), "malloc") if kind == WASM else e.fld(lo("c"), "malloc")
        return e.mb.as_(e.call(heap, e.n(16)), lo("blk_own"))

    return app.finish(
        [
            e.seq(
                check(e.eq(area(e.mb.as_(e.rec(e.p("side", i32(3))), lo("sq_t"))), e.n(9))),
                check(e.eq(area(e.mb.as_(e.rec(e.p("w", i32(2)), e.p("h", i32(5))), lo("rt_t"))), e.n(10))),
                e.mb.set(cell(), e.n(0)),
                # a bound block moves into the call's interface value and is destroyed after the call
                e.seq(
                    e.let("b", block()),
                    check(e.eq(area(e.v("b")), e.n(7))),
                    check(e.eq(cell(), e.n(1))),
                ),
                check(e.eq(cell(), e.n(1))),
                # a bound interface value (a bound block moved into it): read in place through a borrow, destroyed
                # with its scope
                e.seq(
                    e.let("b2", block()),
                    e.let("s", e.mb.as_(e.v("b2"), lo("shape_t"))),
                    check(e.eq(area(e.v("s")), e.n(7))),
                    check(e.eq(area(e.v("s")), e.n(7))),
                    check(e.eq(cell(), e.n(1))),
                ),
                check(e.eq(cell(), e.n(2))),
            )
        ]
    )
