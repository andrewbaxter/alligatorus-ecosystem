"""tracker-body-test-llvm.atz: an llvm app whose `main` loops over owned heap blocks (destructor.atz), borrowing one
and branching, and calls `mk`, a function with owned blocks and a branch of its own, compiled at that first call,
inside main's body. The borrow tracker's generations are per function body: `mk`'s bindings and branches leave
main's current generation as it was, so main's next fresh binding and its branch are checked against main's own.
Its exit status is 0. ERR_BORROW borrows a block of main's right after that first call and moves the block out
while the borrow is alive, which must fail to compile: the borrow is main's, in main's generation, whatever `mk`'s
compile did meanwhile."""

from ..llvm.kit import Kit
from ..eco_mb import p
from . import destructor
from ..root_mode import APP, platform_let, root_mode_finish

LOOP = "loop"
ERR_BORROW = "err_borrow"


def module(e, mode=LOOP):
    k = Kit(e)
    top = []
    k.bind(top)
    v = e.v
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    top.append(e.let("c", e.import_local("libc", "libc-hosted.atz")))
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
    top.append(e.let("own_blk", e.fld(v("blk_r"), "own")))
    top.append(e.let("blk_ref", e.fld(v("blk_r"), "ref")))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))

    def block():
        return e.mb.as_(k.lib("c", "malloc", k.num(8, "t_usize")), k.lo("own_blk"))

    k.dep(top, "peek", ["b"], ["blk_ref"], "t_void", k.ret())
    k.dep(
        top,
        "mk",
        ["n"],
        ["t_i32"],
        "t_i32",
        e.let("c1", block()),
        k.if_(k.gt(v("n"), e.n(1)), e.let("c2", block()), k.call("peek", v("c2"))),
        k.call("peek", v("c1")),
        k.ret(v("n")),
    )
    if mode == ERR_BORROW:
        body = e.seq(
            e.let("a", block()),
            e.let("r", k.call("mk", k.num(2, "t_i32"))),
            e.let("ra", e.mb.as_(v("a"), k.lo("blk_ref"))),
            e.let("stolen", e.call(e.fld(v("a"), "move"), e.tup())),
            k.call("peek", v("ra")),
            e.ret(k.num(0, "t_i32")),
        )
    else:
        body = None
    body = body or e.seq(
        e.let("a", block()),
        e.let("i", k.num(0, "t_i32")),
        k.loop(
            "rounds",
            e.let("b", block()),
            e.let("ra", e.mb.as_(v("a"), k.lo("blk_ref"))),
            e.let("r", k.call("mk", v("i"))),
            e.let("q", block()),
            k.if_(k.ge(v("r"), e.n(3)), k.brk("rounds")),
            k.call("peek", v("q")),
            k.call("peek", v("b")),
            k.set(v("i"), k.add(v("i"), e.n(1))),
        ),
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
