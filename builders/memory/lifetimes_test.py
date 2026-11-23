"""lifetimes-test.atz / lifetimes-test-err*.atz: llvm apps exercising lifetimes.atz. The app binds two owners, gives the
earlier one level 0 and the later one level 1 (so drops happen in descending level order) and prints `ok`; before
that it takes a level reference to the first owner in a block, uses it there and reassigns the owner after the block
(the reference, a borrow of the owner binding, has dropped), and passes a level reference through a plain function
returning its level parameter. ERR assigns the levels the other way round, so the
level-0 owner is dropped while the level-1 owner is alive; ERR_REASSIGN reassigns an owner while a level reference
derived from it is bound; ERR_RETURN returns a level reference to a function-local owner from a plain function: each
must fail to compile (the ERR modes log the rendered IR instead of building)."""

from ..root_mode import APP, root_mode_finish
from ..llvm.app import llvm_setup, typed_func_dep
from .. import target_mb as tm

ERR = "err"
ERR_REASSIGN = "err_reassign"
ERR_RETURN = "err_return"


def _lo(e, name):
    return e.lower(e.v(name))


def module(e, mode):
    top = []
    llvm_setup(e, top)
    top.append(e.let("lifetimes", e.import_local("lifetimes", "lifetimes-sys.atz")))
    top.append(e.let("t_pv", e.call(e.fld(e.v("llvm"), "ptr"), e.fld(e.v("llvm"), "void"))))
    top.append(
        e.let(
            "main_fn_t",
            e.call(
                e.fld(e.v("llvm"), "fn"),
                e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32"))),
            ),
        )
    )
    top.append(
        e.let(
            "void_fn_t",
            e.call(
                e.fld(e.v("llvm"), "fn"),
                e.rec(e.p("params", e.tup()), e.p("ret", e.fld(e.v("llvm"), "void"))),
            ),
        )
    )
    top.append(
        e.let(
            "lt",
            e.call(
                e.fld(e.v("lifetimes"), "set"),
                e.rec(e.p("name", e.s("t")), e.p("count", e.n(2))),
            ),
        )
    )
    top.append(
        e.let(
            "own",
            e.call(
                e.fld(e.v("lifetimes"), "own"),
                e.rec(e.p("set", e.v("lt")), e.p("under", e.v("t_pv"))),
            ),
        )
    )
    for i in range(2):
        top.append(
            e.let(
                "L%d" % i,
                e.call(
                    e.fld(e.v("lifetimes"), "at"),
                    e.rec(
                        e.p("set", e.v("lt")),
                        e.p("index", e.n(i)),
                        e.p("under", e.v("t_pv")),
                    ),
                ),
            )
        )

    top.append(e.let("s_ok", e.call_m(e.v("ll"), "cstr", e.s("ok"))))
    # A function taking an L1 reference: the parameter is live at level 1 inside it and released when it returns.
    top.append(
        e.let(
            "use_ref",
            e.call(
                e.fld(e.v("llvm"), "func_dep"),
                e.rec(
                    e.p("name", e.s("use_ref")),
                    e.p("params", e.tup(e.s("r"))),
                    e.p(
                        "ty",
                        e.call(
                            e.fld(e.v("llvm"), "fn"),
                            e.rec(
                                e.p("params", e.tup(e.v("L1"))),
                                e.p("ret", e.fld(e.v("llvm"), "void")),
                            ),
                        ),
                    ),
                    e.p(
                        "body",
                        e.stage(e.seq(e.let("p", e.mb.as_(e.v("r"), _lo(e, "t_pv"))))),
                    ),
                ),
            ),
        )
    )

    # A plain function returning its L1 parameter: the parameter reads as the declared level type (what it references
    # lives in the caller), so it may leave.
    top.append(typed_func_dep(e, e.v("llvm"), "pass_ref", ["r"], ["L1"], "L1", e.seq(e.ret(e.v("r")))))

    def malloc(n):
        return e.call(
            e.lower(e.fld(e.v("c"), "malloc")),
            e.mb.as_(e.n(n), e.lower(e.fld(e.v("llvm"), "usize"))),
        )

    def owners():
        return [
            e.let("a", e.mb.as_(malloc(16), _lo(e, "own"))),
            e.let("b", e.mb.as_(malloc(16), _lo(e, "own"))),
        ]

    def free(ref):
        return e.call(e.lower(e.fld(e.v("c"), "free")), e.mb.as_(ref, _lo(e, "t_pv")))

    if mode == APP:
        # a (declared first, dropped last) is the longer-lived level 0; b is level 1.
        flag = e.v("flag")
        body = e.seq(
            e.let("flag", e.mb.as_(e.n(0), _lo(e, "t_i32"))),
            *owners(),
            # a level reference to a in a block, used there (the block freed through it): it drops at the block's
            # end, so a can be reassigned after
            e.mb.labeled("scoped", e.seq(e.let("s0", e.mb.as_(e.v("a"), _lo(e, "L0"))), free(e.v("s0")))),
            e.mb.set(e.v("a"), e.mb.as_(malloc(16), _lo(e, "own"))),
            e.let("r0", e.mb.as_(e.v("a"), _lo(e, "L0"))),
            e.let("r1", e.mb.as_(e.v("b"), _lo(e, "L1"))),
            # an early exit: its cleanup chain drops forked bindings speculatively, which must not disturb the check
            e.if_only(e.not_(e.eq(flag, e.n(0))), e.ret(e.mb.as_(e.n(2), _lo(e, "t_i32")))),
            # a branch binding another reference to b, dropped at the branch's end
            e.if_else(
                e.eq(flag, e.n(0)),
                e.seq(
                    e.let("r1b", e.mb.as_(e.v("b"), _lo(e, "L1"))),
                    e.let("p1b", e.mb.as_(e.v("r1b"), _lo(e, "t_pv"))),
                    e.mb.set(flag, e.mb.as_(e.n(0), _lo(e, "t_i32"))),
                ),
                e.seq(e.mb.set(flag, e.mb.as_(e.n(3), _lo(e, "t_i32")))),
            ),
            e.call(_lo(e, "use_ref"), e.mb.as_(e.v("b"), _lo(e, "L1"))),
            # the returned parameter is the caller's level reference to b, used here
            e.let("r1p", e.call(_lo(e, "pass_ref"), e.mb.as_(e.v("b"), _lo(e, "L1")))),
            e.let("p1p", e.mb.as_(e.v("r1p"), _lo(e, "t_pv"))),
            # references act as their underlying type; the owners have no destroy, so the app frees both blocks
            free(e.v("r1")),
            free(e.v("r0")),
            e.call(e.lower(e.fld(e.v("c"), "puts")), _lo(e, "s_ok")),
            e.ret(e.mb.as_(e.n(0), _lo(e, "t_i32"))),
        )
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
    elif mode in (ERR, ERR_REASSIGN, ERR_RETURN):
        ty = e.v("void_fn_t")
        if mode == ERR:
            # b (dropped first) is given the longer level 0 while a keeps level 1: dropping b violates the order.
            body = e.seq(
                *owners(),
                e.let("r0", e.mb.as_(e.v("b"), _lo(e, "L0"))),
                e.let("r1", e.mb.as_(e.v("a"), _lo(e, "L1"))),
            )
        elif mode == ERR_REASSIGN:
            # a is reassigned while r0, a level reference derived from it, is bound (and used after)
            body = e.seq(
                *owners(),
                e.let("r0", e.mb.as_(e.v("a"), _lo(e, "L0"))),
                e.mb.set(e.v("a"), e.mb.as_(malloc(16), _lo(e, "own"))),
                free(e.v("r0")),
            )
        else:
            # the level reference to o, an owner of the function's own, is the function's result
            ty = e.call(
                e.fld(e.v("llvm"), "fn"),
                e.rec(e.p("params", e.tup()), e.p("ret", e.v("L0"))),
            )
            body = e.seq(e.let("o", e.mb.as_(malloc(16), _lo(e, "own"))), e.ret(e.mb.as_(e.v("o"), _lo(e, "L0"))))
        top.append(
            e.let(
                "bad",
                e.call(
                    e.fld(e.v("llvm"), "func_fn"),
                    e.rec(
                        e.p("mod", e.v("ll")),
                        e.p("name", e.s("bad")),
                        e.p("params", e.tup()),
                        e.p("ty", ty),
                        e.p("body", e.stage(body)),
                    ),
                ),
            )
        )
        top.append(e.call(e.mb.log(), e.fld(tm.module_must(e, e.call_m0(e.v("ll"), "render")), "ir")))
    else:
        raise AssertionError(mode)
    return top
