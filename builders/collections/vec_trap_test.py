"""vec-trap.atz: an llvm app that indexes an empty vec, which must trap (the process ends with a non-zero status). It
prints nothing, since buffered stdout is lost in the trap."""

from ..root_mode import APP, root_mode_finish
from ..apps import llvm_setup, llvm_top


def module(e):
    setup = []
    llvm_setup(e, setup)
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
    llvm_top(e, top, setup)
    top.append(e.let("vec", e.import_local("vec", "vec-llvm.atz")))
    top.append(e.let("ints", e.call(e.fld(e.v("vec"), "type"), e.v("t_i32"))))
    for f in ["type", "own", "new"]:
        top.append(e.let("ints_" + f, e.fld(e.v("ints"), f)))
    body = e.seq(
        e.let("v", e.call(e.lower(e.v("ints_new")), e.tup())),
        e.let("x", e.call(e.fld(e.v("v"), "at"), e.n(0))),
        e.ret(e.v("x")),
    )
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
