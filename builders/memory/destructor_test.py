"""destructor-test.atz / destructor-test-err.atz: llvm apps exercising destructor.atz.

APP prints, via puts as the destroy function: A (read through two shared borrows, dropped at their block's end), A
(reassignment destroys the old value), C (an owned parameter: the callee destroys it when it returns), D (an owned
value returned by a function and passed on as a temporary), A2 (a borrow), end, D2 (the binding of a returned owned
value drops), B (the moved-into binding drops), A2 (the reassigned binding drops). ERR moves an owned binding in one
branch only, which must fail to compile. ERR_LOAN returns a borrow of a local owned binding from a function,
ERR_BORROW takes two mutable borrows of one binding, ERR_MOVE moves a binding while a borrow of it is live and
ERR_PLAIN converts a borrow of an owned binding to its plain under type (only an extern's argument may, as puts's
does in APP): each must fail to compile."""

from ..root_mode import APP, root_mode_finish
from ..apps import llvm_setup

ERR = "err"
ERR_LOAN = "err_loan"
ERR_BORROW = "err_borrow"
ERR_MOVE = "err_move"
ERR_PLAIN = "err_plain"


def _str(e, name):
    """The address of the C string dependency `name` (a module-level binding), in a body."""
    return e.mb.field(e.call(_lo(e, name), e.tup()), e.n(0))


def _lo(e, name):
    return e.lower(e.v(name))


def module(e, mode):
    top = []
    llvm_setup(e, top)
    puts = e.lower(e.fld(e.v("c"), "puts"))
    top.append(
        e.let("t_pu8", e.call(e.fld(e.v("llvm"), "ptr"), e.fld(e.v("llvm"), "u8")))
    )
    top.append(
        e.let(
            "main_fn_t",
            e.call(
                e.fld(e.v("llvm"), "fn"),
                e.rec(e.p("params", e.tup()), e.p("ret", e.fld(e.v("llvm"), "i32"))),
            ),
        )
    )
    top.append(
        e.let(
            "cond_fn_t",
            e.call(
                e.fld(e.v("llvm"), "fn"),
                e.rec(
                    e.p("params", e.tup(e.fld(e.v("llvm"), "i32"))),
                    e.p("ret", e.fld(e.v("llvm"), "void")),
                ),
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

    top.append(e.let("destructor", e.import_local("destructor", "destructor.atz")))
    top.append(
        e.let(
            "owned_r",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(
                    e.p("under", e.v("t_pu8")),
                    e.p(
                        "destroy",
                        e.stage(e.call(e.lower(e.fld(e.v("c"), "puts")), e.v("self"))),
                    ),
                ),
            ),
        )
    )
    top.append(e.let("owned_str", e.fld(e.v("owned_r"), "type")))
    top.append(e.let("own_str", e.fld(e.v("owned_r"), "own")))
    top.append(e.let("str_ref", e.fld(e.v("owned_r"), "ref")))
    top.append(e.let("str_mut", e.fld(e.v("owned_r"), "mut")))
    for name, text in [
        ("s_a", "A"),
        ("s_a2", "A2"),
        ("s_b", "B"),
        ("s_c", "C"),
        ("s_d", "D"),
        ("s_d2", "D2"),
        ("s_end", "end"),
    ]:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("llvm"), "cstr_dep"),
                    e.rec(e.p("name", e.s(name)), e.p("text", e.s(text))),
                ),
            )
        )
    # A function taking an owned parameter: the callee owns it and destroys it when it returns (a dependency, so
    # its type, made here from the owned type, needs no lowering boundary).
    top.append(
        e.let(
            "consume",
            e.call(
                e.fld(e.v("llvm"), "func_dep"),
                e.rec(
                    e.p("name", e.s("consume")),
                    e.p("params", e.tup(e.s("o"))),
                    e.p(
                        "ty",
                        e.call(
                            e.fld(e.v("llvm"), "fn"),
                            e.rec(
                                e.p("params", e.tup(e.v("owned_str"))),
                                e.p("ret", e.fld(e.v("llvm"), "void")),
                            ),
                        ),
                    ),
                    e.p("body", e.stage(e.seq())),
                ),
            ),
        )
    )
    # A function returning an owned value: a dependency whose return type is the owned type; its body yields an
    # owned temporary (the constant `D` or `D2`, by the argument), which the caller owns.
    top.append(
        e.let(
            "make",
            e.call(
                e.fld(e.v("llvm"), "func_dep"),
                e.rec(
                    e.p("name", e.s("make")),
                    e.p("params", e.tup(e.s("second"))),
                    e.p(
                        "ty",
                        e.call(
                            e.fld(e.v("llvm"), "fn"),
                            e.rec(
                                e.p("params", e.tup(e.fld(e.v("llvm"), "i32"))),
                                e.p("ret", e.v("owned_str")),
                            ),
                        ),
                    ),
                    e.p(
                        "body",
                        e.stage(
                            e.seq(
                                e.ret(
                                    e.if_else(
                                        e.eq(e.v("second"), e.n(0)),
                                        e.mb.as_(_str(e, "s_d"), _lo(e, "own_str")),
                                        e.mb.as_(_str(e, "s_d2"), _lo(e, "own_str")),
                                    )
                                )
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    if mode == APP:
        body = e.seq(
            e.let("a", e.mb.as_(_str(e, "s_a"), _lo(e, "own_str"))),
            e.let("b", e.mb.as_(_str(e, "s_b"), _lo(e, "own_str"))),
            # two shared borrows of `a` at once, read as the under type; both drop with the block, so `a` can be
            # reassigned below
            e.seq(
                e.let("r1", e.mb.as_(e.v("a"), _lo(e, "str_ref"))),
                e.let("r2", e.mb.as_(e.v("a"), _lo(e, "str_ref"))),
                e.call(puts, e.v("r2")),
            ),
            e.let("c2", e.call(e.fld(e.v("b"), "move"), e.tup())),
            e.mb.set(e.v("a"), e.mb.as_(_str(e, "s_a2"), _lo(e, "own_str"))),
            e.let("c3", e.mb.as_(_str(e, "s_c"), _lo(e, "own_str"))),
            e.call(_lo(e, "consume"), e.call(e.fld(e.v("c3"), "move"), e.tup())),
            e.call(_lo(e, "consume"), e.call(_lo(e, "make"), e.n(0))),
            e.let("d", e.call(_lo(e, "make"), e.n(1))),
            e.call(puts, e.v("a")),
            e.call(puts, _str(e, "s_end")),
            e.ret(e.n(0)),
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
    elif mode == ERR:
        body = e.seq(
            e.let("a", e.mb.as_(_str(e, "s_a"), _lo(e, "own_str"))),
            e.if_only(
                e.mb.operator_gt(e.v("x"), e.n(0)),
                e.seq(e.let("m", e.call(e.fld(e.v("a"), "move"), e.tup()))),
            ),
        )
        top.append(
            e.let(
                "cond",
                e.call(
                    e.fld(e.v("llvm"), "func_fn"),
                    e.rec(
                        e.p("mod", e.v("ll")),
                        e.p("name", e.s("cond")),
                        e.p("params", e.tup(e.s("x"))),
                        e.p("ty", e.v("cond_fn_t")),
                        e.p("body", e.stage(body)),
                    ),
                ),
            )
        )
        top.append(e.call(e.mb.log(), e.fld(e.call_m0(e.v("ll"), "render"), "ir")))
    elif mode in (ERR_BORROW, ERR_MOVE):
        # Two mutable borrows of one binding at once, or a move while a borrow is live, must not compile.
        second = (
            e.let("r2", e.mb.as_(e.v("a"), _lo(e, "str_mut")))
            if mode == ERR_BORROW
            else e.let("m", e.call(e.fld(e.v("a"), "move"), e.tup()))
        )
        body = e.seq(
            e.let("a", e.mb.as_(_str(e, "s_a"), _lo(e, "own_str"))),
            e.let(
                "r1",
                e.mb.as_(
                    e.v("a"), _lo(e, "str_mut" if mode == ERR_BORROW else "str_ref")
                ),
            ),
            second,
            e.call(puts, e.v("r1")),
        )
        top.append(
            e.let(
                "bad",
                e.call(
                    e.fld(e.v("llvm"), "func_fn"),
                    e.rec(
                        e.p("mod", e.v("ll")),
                        e.p("name", e.s("bad")),
                        e.p("params", e.tup()),
                        e.p("ty", e.v("void_fn_t")),
                        e.p("body", e.stage(body)),
                    ),
                ),
            )
        )
        top.append(e.call(e.mb.log(), e.fld(e.call_m0(e.v("ll"), "render"), "ir")))
    elif mode == ERR_LOAN:
        # A function returning a borrow of its own owned binding (dangling once the binding drops) must not compile:
        # a dependency (its result type, a borrow type, is made here without a lowering boundary) called from `bad`.
        body = e.seq(
            e.let("a", e.mb.as_(_str(e, "s_a"), _lo(e, "own_str"))), e.ret(e.v("a"))
        )
        top.append(
            e.let(
                "leak",
                e.call(
                    e.fld(e.v("llvm"), "func_dep"),
                    e.rec(
                        e.p("name", e.s("leak")),
                        e.p("params", e.tup()),
                        e.p(
                            "ty",
                            e.call(
                                e.fld(e.v("llvm"), "fn"),
                                e.rec(
                                    e.p("params", e.tup()), e.p("ret", e.v("str_ref"))
                                ),
                            ),
                        ),
                        e.p("body", e.stage(body)),
                    ),
                ),
            )
        )
        top.append(
            e.let(
                "bad",
                e.call(
                    e.fld(e.v("llvm"), "func_fn"),
                    e.rec(
                        e.p("mod", e.v("ll")),
                        e.p("name", e.s("bad")),
                        e.p("params", e.tup()),
                        e.p("ty", e.v("void_fn_t")),
                        e.p(
                            "body",
                            e.stage(e.seq(e.let("r", e.call(_lo(e, "leak"), e.tup())))),
                        ),
                    ),
                ),
            )
        )
        top.append(e.call(e.mb.log(), e.fld(e.call_m0(e.v("ll"), "render"), "ir")))
    elif mode == ERR_PLAIN:
        # A borrow of an owned binding as its plain under type (storable past the binding) must not compile; an
        # extern's argument is the one place that gets the plain value, so `puts(a)` compiles while `a as ptr` does
        # not.
        body = e.seq(
            e.let("a", e.mb.as_(_str(e, "s_a"), _lo(e, "own_str"))),
            e.call(puts, e.v("a")),
            e.let("raw", e.mb.as_(e.v("a"), _lo(e, "t_pu8"))),
            e.call(puts, e.v("raw")),
        )
        top.append(
            e.let(
                "bad",
                e.call(
                    e.fld(e.v("llvm"), "func_fn"),
                    e.rec(
                        e.p("mod", e.v("ll")),
                        e.p("name", e.s("bad")),
                        e.p("params", e.tup()),
                        e.p("ty", e.v("void_fn_t")),
                        e.p("body", e.stage(body)),
                    ),
                ),
            )
        )
        top.append(e.call(e.mb.log(), e.fld(e.call_m0(e.v("ll"), "render"), "ir")))
    else:
        raise AssertionError(mode)
    return top
