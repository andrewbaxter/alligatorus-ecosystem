"""defer-test.atz: an llvm app exercising defer.atz; the exit status encodes the order of four `tick(k)` calls
(`cell = cell * 4 + k`): a direct tick(1) in an inner block, that block's deferred tick(2) at its end, a deferred
tick(3) run by a labeled return out of its block (the tick(2) after the return never runs), and the outer block's
deferred tick(1) last: 109."""

from .. import target_mb as tm

from ..root_mode import APP, platform_let, root_mode_finish
from ..target_mb import up

EXPECTED_STATUS = 109


def _lo(e, name):
    return e.lower(e.v(name))


def module(e):
    top = []
    top.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
    top.append(e.let("ll", e.call(e.fld(e.v("llvm"), "new"), e.tup())))
    lib = e.v("llvm")
    mod = e.v("ll")
    for t in ["i32", "void"]:
        top.append(e.let("t_" + t, e.fld(lib, t)))
    top.append(
        e.let(
            "main_fn_t",
            e.call(
                e.fld(lib, "fn"),
                e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32"))),
            ),
        )
    )
    top.append(e.let("t_pi32", e.call(e.fld(lib, "ptr"), e.v("t_i32"))))
    top.append(e.let("ptr_cast", e.fld(lib, "ptr_cast")))
    top.append(
        e.let(
            "tick_fn_t",
            e.call(
                e.fld(lib, "fn"),
                e.rec(e.p("params", e.tup(e.v("t_i32"))), e.p("ret", e.v("t_void"))),
            ),
        )
    )
    top.append(
        e.let(
            "cells",
            e.call(e.fld(lib, "alloc_dep"), e.rec(e.p("name", e.s("cells")), e.p("ty", e.v("t_i32")))),
        )
    )
    top.append(e.let("defer", e.import_local("defer", "defer.atz")))

    def cell():
        return tm.ptr_at(
            e,
            tm.conv(
                e,
                _lo(e, "ptr_cast"),
                e.call(_lo(e, "cells"), e.tup()),
                _lo(e, "t_pi32"),
            ),
            e.n(0),
        )

    top.append(
        e.let(
            "tick",
            e.call(
                e.fld(lib, "func_fn"),
                e.rec(
                    e.p("mod", mod),
                    e.p("name", e.s("tick")),
                    e.p("params", e.tup(e.s("k"))),
                    e.p("ty", e.v("tick_fn_t")),
                    e.p(
                        "body",
                        e.stage(
                            e.mb.set(
                                cell(),
                                e.mb.operator_add(e.mb.operator_mul(cell(), e.n(4)), e.v("k")),
                            )
                        ),
                    ),
                ),
            ),
        )
    )

    def tick(k):
        return e.call(_lo(e, "tick"), e.mb.as_(e.n(k), _lo(e, "t_i32")))

    def deferred(name, k):
        return e.let(
            name,
            e.call(
                e.fld(_lo(e, "defer"), "of"),
                e.stage(e.call(up(e, e.v("tick"), 2), e.mb.as_(e.n(k), up(e, e.v("t_i32"), 2)))),
            ),
        )

    body = e.seq(
        deferred("a", 1),
        e.seq(deferred("b", 2), tick(1)),
        e.mb.labeled(
            "x",
            e.seq(
                deferred("c", 3),
                e.if_only(e.not_(e.eq(cell(), e.n(0))), e.mb.return_label("x")),
                tick(2),
            ),
        ),
    )
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(
                    e.p("mod", mod),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("main_fn_t")),
                    e.p("body", e.stage(e.seq(body, e.ret(cell())))),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))
    return top
