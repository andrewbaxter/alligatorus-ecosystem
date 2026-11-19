"""owned-returns-test-llvm.atz: a function returning an owned heap block (destructor.atz) from two returns, the
caller binding the result and letting it drop; both returns convert to the one declared type. Exits 0."""

from ..llvm.kit import Kit
from ..eco_mb import p
from ..root_mode import APP, platform_let, root_mode_finish
from . import destructor


def module(e):
    k = Kit(e)
    top = []
    k.bind(top)
    v = e.v
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    top.append(e.let("c", e.import_local("libc", "libc-2.42.atz")))
    top.append(e.let("destructor", e.import_local("destructor", destructor.FILE_SYS)))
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
        return e.mb.as_(k.lib("c", "malloc", k.num(8, "t_usize")), k.lo("own_blk"))

    k.dep(top, "two", ["n"], ["t_i32"], "blk_t", k.if_(e.eq(v("n"), e.n(0)), k.ret(fresh())), k.ret(fresh()))
    body = e.seq(
        e.let("a", k.call("two", k.num(0, "t_i32"))),
        e.let("b", k.call("two", k.num(1, "t_i32"))),
        e.ret(k.num(0, "t_i32")),
    )
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(
                    p("mod", v("ll")),
                    p("params", e.tup()),
                    p("ty", v("main_fn_t")),
                    p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("platform"), v("ll")))
    return top
