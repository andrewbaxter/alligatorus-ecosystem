"""owned-returns-test-{llvm,wasm}.atz: a function returning an owned heap block (destructor.atz) from two returns,
the caller binding the result and letting it drop. A block's result reaches its landing through the landing's slot,
so both returns convert to the one declared type. LLVM exits 0; WASM exits with the number of destroy calls,
expected 1."""

from .. import target_mb as tm
from ..llvm.kit import Kit
from ..eco_mb import p
from ..apps import wasi_proc_exit, wasi_setup
from ..root_mode import APP, root_mode_finish
from . import destructor

LLVM = "llvm"
WASM = "wasm"


def _returns(e, value, n):
    return e.mb.labeled(
        "fn",
        e.seq(
            e.if_only(e.eq(n, e.n(0)), e.mb.return_to("fn", value())),
            e.mb.return_to("fn", value()),
        ),
    )


def _llvm(e):
    k = Kit(e)
    top = []
    k.bind(top)
    v = e.v
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    top.append(e.let("c", e.import_local("libc", "libc-2.42.atz")))
    top.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    top.append(
        e.let(
            "blk_r",
            e.call(
                e.fld(v("destructor"), "type"),
                e.rec(p("under", v("t_pv")), p("destroy", e.stage(k.lib("c", "free", v("self"))))),
            ),
        )
    )
    top.append(e.let("blk_t", e.fld(v("blk_r"), "type")))
    top.append(e.let("own_blk", e.fld(v("blk_r"), "own")))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))

    def fresh():
        return e.mb.as_(k.lib("c", "malloc", k.num(8, "t_u64")), k.lo("own_blk"))

    k.dep(top, "two", ["n"], ["t_i32"], "blk_t", k.if_(e.eq(v("n"), e.n(0)), k.ret(fresh())), k.ret(fresh()))
    body = e.seq(
        e.let("a", k.call("two", k.num(0, "t_i32"))),
        e.let("b", k.call("two", k.num(1, "t_i32"))),
        e.ret(k.num(0, "t_i32")),
    )
    top.append(
        e.let(
            "main",
            e.call(
                k.llvm("export_fn"),
                e.rec(
                    p("mod", v("ll")),
                    p("name", e.s("main")),
                    p("params", e.tup()),
                    p("ty", v("main_fn_t")),
                    p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, v("llvm"), v("ll")))
    return top


def _wasm(e):
    top = []
    wasi_setup(e, top)
    v = e.v

    def fn_t(params, ret):
        return e.call(e.fld(v("wasm"), "fn"), e.rec(e.p("params", e.tup(*[v(n) for n in params])), e.p("ret", v(ret))))

    def lo(name):
        return e.lower(v(name))

    def dep(name, params, ty, body):
        tm.lib_func_dep(e, top, "wasm", name, params, v(ty), body)

    top.append(e.let("start_fn_t", fn_t([], "t_void")))
    top.append(e.let("release_fn_t", fn_t(["t_pv"], "t_void")))
    top.append(e.let("heap", e.import_local("wasm_alloc", "wasm-alloc.atz")))
    top.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    top.append(
        e.let(
            "cells",
            e.call(
                e.fld(v("wasm"), "data_dep"),
                e.rec(e.p("name", e.s("cells")), e.p("elem", v("t_i32")), e.p("values", e.tup(e.n(0)))),
            ),
        )
    )

    def cell():
        return tm.ptr_at(e, e.call(lo("cells"), e.tup()), e.n(0))

    dep(
        "release",
        ["p"],
        "release_fn_t",
        e.seq(
            e.mb.set(cell(), e.mb.operator_add(cell(), e.n(1))),
            e.call(e.fld(lo("heap"), "free"), v("p")),
        ),
    )
    top.append(
        e.let(
            "owned_r",
            e.call(
                e.fld(v("destructor"), "type"),
                e.rec(e.p("under", v("t_pv")), e.p("destroy", e.stage(e.call(lo("release"), v("self"))))),
            ),
        )
    )
    top.append(e.let("blk_t", e.fld(v("owned_r"), "type")))
    top.append(e.let("own_blk", e.fld(v("owned_r"), "own")))
    top.append(e.let("two_fn_t", fn_t(["t_i32"], "blk_t")))

    def fresh():
        return e.mb.as_(e.call(e.fld(lo("heap"), "malloc"), e.n(8)), lo("own_blk"))

    dep("two", ["n"], "two_fn_t", _returns(e, fresh, v("n")))
    wasi_proc_exit(e, top)
    body = e.seq(
        e.seq(e.let("a", e.call(lo("two"), e.n(1)))),
        e.call(lo("proc_exit"), e.call(e.fld(cell(), "wrap"), lo("t_u32"))),
    )
    top.append(
        e.let(
            "start",
            e.call(
                e.fld(v("wasm"), "export_fn"),
                e.rec(
                    e.p("mod", v("m")),
                    e.p("name", e.s("_start")),
                    e.p("params", e.tup()),
                    e.p("ty", v("start_fn_t")),
                    e.p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(e.ret(e.call(e.fld(v("wasm"), "build"), tm.module_must(e, e.call_m0(v("m"), "render")))))
    return top


def module(e, mode):
    return _llvm(e) if mode == LLVM else _wasm(e)
