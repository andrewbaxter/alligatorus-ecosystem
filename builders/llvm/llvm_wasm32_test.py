"""llvm-wasm32-test.atz: an llvm app for wasm32 (a WASI command) exercising the wasm32 extension's own surface
(llvm-wasm32.atz) beside the target's: `memory_size` and `memory_grow` (the linear memory grows by one 64 KiB page:
the growth yields the size before, the size after is one more, and the new page holds a store), `export_host_fn` with
an aggregate result (a record of two i32s, called from `main`; the module exports it to the host under its name, which
tests/llvm/llvm-wasm32-test-exports.sh checks on the built module beside the indirect call's `call_indirect`), and an
indirect call through the function table (a function's pointer stored in a global, read back and called under its
function type: wasm's `call_indirect`). The app exits with the number of failed checks (7)."""

from .. import target_mb as tm
from .app import AppTest
from .kit import Kit

PAGE = 65536
PAIR = (3, 4)
ADDENDS = (5, 7)


def module(e):
    app = AppTest(e)
    k = Kit(e)
    v = e.v
    lo = app.lo
    app.let("wasm32", e.import_local("wasm32", "llvm-wasm32.atz"))
    for prim in ["void", "isize"]:
        app.prim(prim)
    app.ptr("t_pv", "t_void")
    app.ptr("t_pi32", "t_i32")
    app.let("pair_t", k.record_t([("a", "t_i32"), ("b", "t_i32")]))
    app.fn_type("pair_fn_t", [], "pair_t")
    app.fn_type("add_fn_t", ["t_i32", "t_i32"], "t_i32")
    app.block("slot", "t_pv")
    check = app.lower()
    # the exported function with the aggregate result
    app.top.append(
        e.let(
            "pair_of",
            e.call(
                e.fld(v("wasm32"), "export_host_fn"),
                e.rec(
                    e.p("mod", v("ll")),
                    e.p("name", e.s("pair_of")),
                    e.p("params", e.list_new(e.mb.types_string())),
                    e.p("ty", v("pair_fn_t")),
                    e.p("body", e.stage(e.seq(e.ret(k.make("pair_t", a=k.i32(PAIR[0]), b=k.i32(PAIR[1])))))),
                ),
            ),
        )
    )
    app.func("add", ["x", "y"], "add_fn_t", e.seq(e.ret(k.add(v("x"), v("y")))))

    def mem(name, *args):
        return e.call(e.lower(e.fld(v("wasm32"), name)), args[0] if len(args) == 1 else e.tup(*args))

    checks = [
        e.let("pr", e.call(lo("pair_of"), e.tup())),
        check(e.eq(e.fld(v("pr"), "a"), e.n(PAIR[0]))),
        check(e.eq(e.fld(v("pr"), "b"), e.n(PAIR[1]))),
        # the function's pointer through memory, called under its type
        k.set(k.at(k.gptr("slot")), k.fn_ptr("add")),
        e.let("added", e.call(k.fn_of(k.at(k.gptr("slot")), "add_fn_t"), e.tup(k.i32(ADDENDS[0]), k.i32(ADDENDS[1])))),
        check(e.eq(v("added"), e.n(sum(ADDENDS)))),
        # one page more: the growth yields the size before, the new page is addressable
        e.let("before", mem("memory_size", k.i32(0))),
        e.let("grown", mem("memory_grow", k.i32(0), k.num(1, "t_isize"))),
        check(e.eq(v("grown"), v("before"))),
        check(e.eq(mem("memory_size", k.i32(0)), k.add(v("before"), e.n(1)))),
        e.let("fresh", tm.conv(e, k.lof("llvm", "int_to_ptr"), k.mul(v("before"), e.n(PAGE)), lo("t_pi32"))),
        k.set(k.at(v("fresh")), k.i32(42)),
        check(e.eq(k.at(v("fresh")), e.n(42))),
        check(k.ge(v("grown"), e.n(0))),
    ]
    return app.finish(checks)
