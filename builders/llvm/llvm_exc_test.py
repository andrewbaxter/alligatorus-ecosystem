"""llvm-exc-test.atz: an app checking exceptions on the llvm target (exc.py): a function declared to throw
(`llvm.fn_throws`) throwing with `llvm.throw`, caught by its caller in a valued `try`; a `finally` on the normal and
the exceptional path; an owned value (destructor.atz) dropped while the exception unwinds through a frame that does
not catch; a callee's exception converted to the caller's wider exception type on its way up; a void throwing
function and a rethrow from a catch; the exit status is the number of failed checks.
"""

from .. import target_mb as tm
from ..apps import fails_check, func, llvm_setup
from ..root_mode import APP, root_mode_finish


def module(e, mode=APP):
    top = []
    llvm_setup(e, top)
    top.append(e.let("t_i64", e.fld(e.v("llvm"), "i64")))
    top.append(e.let("t_void", e.fld(e.v("llvm"), "void")))
    for name, params, ret, throws in [
        ("check_fn_t", ["t_i32"], "t_i32", "t_i32"),
        ("wide_fn_t", ["t_i32"], "t_i64", "t_i64"),
        ("vcheck_fn_t", ["t_i32"], "t_void", "t_i32"),
    ]:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("llvm"), "fn_throws"),
                    e.rec(
                        e.p("params", e.tup(*[e.v(pn) for pn in params])),
                        e.p("ret", e.v(ret)),
                        e.p("throws", e.v(throws)),
                    ),
                ),
            )
        )
    top.append(
        e.let(
            "main_fn_t",
            e.call(e.fld(e.v("llvm"), "fn"), e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32")))),
        )
    )

    def lo(name):
        return e.lower(e.v(name))

    def lof(base, name):
        return e.lower(e.fld(e.v(base), name))

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    def throw(v):
        return e.call(lof("llvm", "throw"), v)

    def try_(body_, name, exc_t, catch_body, finally_=None):
        return e.mb.try_catch_finally(body_, (name, exc_t, catch_body), finally_)

    n = e.v("n")
    # check(n): n, or throws n when n is over 2.
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "check",
            ["n"],
            "check_fn_t",
            e.seq(e.if_only(e.mb.operator_gt(n, e.n(2)), throw(n)), e.ret(n)),
        )
    )
    # An owned i32 token whose destroy counts into `drops`.
    top.append(
        e.let(
            "drops",
            e.call(e.fld(e.v("llvm"), "alloc_dep"), e.rec(e.p("name", e.s("drops")), e.p("ty", e.v("t_i32")))),
        )
    )

    def drops():
        return tm.ptr_at(e, e.call(lo("drops"), e.tup()), e.n(0))

    top.append(e.let("destructor", e.import_local("destructor", "destructor.atz")))
    top.append(
        e.let(
            "tok_r",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(
                    e.p("under", e.v("t_i32")),
                    e.p("destroy", e.stage(e.mb.set(drops(), e.mb.operator_add(drops(), e.n(1))))),
                ),
            ),
        )
    )
    top.append(e.let("own_tok", e.fld(e.v("tok_r"), "own")))
    # mid(n): holds a token while calling check(n) (no catch: the token drops as the exception unwinds); check(n) + 1.
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "mid",
            ["n"],
            "check_fn_t",
            e.seq(
                e.let("tok", e.mb.as_(n, lo("own_tok"))),
                e.ret(e.mb.operator_add(e.call(lo("check"), n), e.n(1))),
            ),
        )
    )
    # wide(n): check(n) as i64; check's i32 exception converts to wide's i64 one on its way up.
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "wide",
            ["n"],
            "wide_fn_t",
            e.seq(e.ret(e.mb.as_(e.call(lo("check"), n), lo("t_i64")))),
        )
    )
    # vcheck(n): throws n when n is over 2, else nothing.
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "vcheck",
            ["n"],
            "vcheck_fn_t",
            e.if_only(e.mb.operator_gt(n, e.n(2)), throw(n)),
        )
    )
    # rethrow(n): vcheck(n) then 0, or its exception plus one, thrown again from the catch.
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "rethrow",
            ["n"],
            "check_fn_t",
            e.seq(
                e.let(
                    "r",
                    try_(
                        e.seq(e.call(lo("vcheck"), n), e.ret(i32(0))),
                        "err",
                        lo("t_i32"),
                        throw(e.mb.operator_add(e.v("err"), e.n(1))),
                    ),
                ),
                e.ret(e.v("r")),
            ),
        )
    )
    check = fails_check(e)
    body = e.seq(
        e.let("fails", i32(0)),
        # A valued try: the body's value, or the catch's.
        e.let("v1", try_(e.call(lo("check"), i32(1)), "err", lo("t_i32"), e.mb.operator_add(e.v("err"), e.n(100)))),
        check(e.eq(e.v("v1"), e.n(1))),
        e.let("v2", try_(e.call(lo("check"), i32(5)), "err", lo("t_i32"), e.mb.operator_add(e.v("err"), e.n(100)))),
        check(e.eq(e.v("v2"), e.n(105))),
        # finally runs on the normal path and on the exceptional path.
        e.let("fin", i32(0)),
        e.let("caught", i32(0)),
        try_(
            e.seq(e.let("c1", e.call(lo("check"), i32(1)))),
            "err",
            lo("t_i32"),
            e.mb.set(e.v("caught"), e.mb.operator_add(e.v("caught"), e.n(1))),
            e.mb.set(e.v("fin"), e.mb.operator_add(e.v("fin"), e.n(1))),
        ),
        check(e.eq(e.v("fin"), e.n(1))),
        check(e.eq(e.v("caught"), e.n(0))),
        try_(
            e.seq(e.let("c2", e.call(lo("check"), i32(5)))),
            "err",
            lo("t_i32"),
            e.mb.set(e.v("caught"), e.mb.operator_add(e.v("caught"), e.n(1))),
            e.mb.set(e.v("fin"), e.mb.operator_add(e.v("fin"), e.n(1))),
        ),
        check(e.eq(e.v("fin"), e.n(2))),
        check(e.eq(e.v("caught"), e.n(1))),
        # The token mid holds drops once whether check throws (the unwind) or returns (the fallthrough).
        e.mb.set(drops(), i32(0)),
        e.let("v3", try_(e.call(lo("mid"), i32(9)), "err", lo("t_i32"), e.v("err"))),
        check(e.eq(e.v("v3"), e.n(9))),
        check(e.eq(drops(), e.n(1))),
        e.let("v4", try_(e.call(lo("mid"), i32(1)), "err", lo("t_i32"), e.v("err"))),
        check(e.eq(e.v("v4"), e.n(2))),
        check(e.eq(drops(), e.n(2))),
        # check's i32 exception, widened to wide's i64, reaches the catch as an i64.
        e.let("v5", try_(e.call(lo("wide"), i32(4)), "err", lo("t_i64"), e.mb.operator_add(e.v("err"), e.n(1000)))),
        check(e.eq(e.v("v5"), e.n(1004))),
        e.let("v6", try_(e.call(lo("wide"), i32(2)), "err", lo("t_i64"), e.mb.operator_add(e.v("err"), e.n(1000)))),
        check(e.eq(e.v("v6"), e.n(2))),
        # A void throwing function; a throw from a catch leaves the function with the new exception.
        e.let("v7", try_(e.call(lo("rethrow"), i32(3)), "err", lo("t_i32"), e.v("err"))),
        check(e.eq(e.v("v7"), e.n(4))),
        e.let("v8", try_(e.call(lo("rethrow"), i32(1)), "err", lo("t_i32"), e.v("err"))),
        check(e.eq(e.v("v8"), e.n(0))),
        e.ret(e.v("fails")),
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
    top.append(root_mode_finish(mode, e, e.v("llvm"), e.v("ll")))
    return top
