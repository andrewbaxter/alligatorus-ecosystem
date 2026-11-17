"""llvm-coro-dep-lib.atz and llvm-coro-dep-test.atz: a library defining coroutines as dependencies (`llvm.coro_dep`)
and an app checking them. The library (no module of its own) yields `count` (0 + 1 + ... + (n - 1), suspending after
each addition), `held` (holding an owned token while it suspends `n` times; the token's drop counts into the
library's `drops` global) and `thrower` (`llvm.fn_throws`: suspends once, then throws `n` when it is over 2) with the
token type. The app drives `count` from `main` through `init`/`resume`/`result` over a frame it allocates from the
dependency's frame type, awaits it from a coroutine of its own (`outer`: a `new` frame by value, awaited in place
through `llvm.addr_of`, twice), destroys `held` mid-way (the token drops once; a finished frame resumes true at
once), catches `thrower`'s exception out of `resume`, and calls `resume` through a function pointer (`fn_to_ptr` of
the dependency, as an executor stores it), and drives a coroutine of its own whose record parameter's fields are
read after a suspension; the exit status is the number of failed checks.
"""

from ..eco_mb import p
from ..memory import destructor
from ..apps import fails_check, frame_dep, func, llvm_setup
from ..target_mb import lib_coro_dep
from ..root_mode import APP, root_mode_finish

LIB = "llvm-coro-dep-lib.atz"
LIB_PART = "lib"
APP_PART = "app"


def _fn_t(e, llvm, params, ret, throws=None):
    if throws is None:
        return e.call(e.fld(llvm, "fn"), e.rec(p("params", e.tup(*params)), p("ret", ret)))
    return e.call(e.fld(llvm, "fn_throws"), e.rec(p("params", e.tup(*params)), p("ret", ret), p("throws", throws)))


def _lib(e):
    top = []
    top.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
    top.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    top.append(e.let("t_i32", e.fld(e.v("llvm"), "i32")))
    top.append(e.let("t_pi32", e.call(e.fld(e.v("llvm"), "ptr"), e.v("t_i32"))))
    top.append(
        e.let("drops", e.call(e.fld(e.v("llvm"), "alloc_dep"), e.rec(p("name", e.s("drops")), p("ty", e.v("t_i32")))))
    )

    def lo(name):
        return e.lower(e.v(name))

    def lof(base, name):
        return e.lower(e.fld(e.v(base), name))

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    def suspend():
        return e.call(lof("llvm", "suspend"), e.tup())

    def drops_cell():
        return e.call(e.fld(e.call(lo("drops"), e.tup()), "at"), e.n(0))

    # the token: an i32 whose drop counts
    top.append(
        e.let(
            "tok_r",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(
                    p("under", e.v("t_i32")),
                    p("destroy", e.stage(e.mb.set(drops_cell(), e.mb.operator_add(drops_cell(), e.n(1))))),
                ),
            ),
        )
    )
    top.append(e.let("own_tok", e.fld(e.v("tok_r"), "own")))
    top.append(e.let("i32_fn_t", _fn_t(e, e.v("llvm"), [e.v("t_i32")], e.v("t_i32"))))
    top.append(e.let("thrower_fn_t", _fn_t(e, e.v("llvm"), [e.v("t_i32")], e.v("t_i32"), e.v("t_i32"))))

    def coro(name, fn_t, body_):
        lib_coro_dep(e, top, "llvm", name, ["n"], e.v(fn_t), body_)

    n = e.v("n")
    coro(
        "count",
        "i32_fn_t",
        e.seq(
            e.let("acc", i32(0)),
            e.let("i", i32(0)),
            e.mb.labeled(
                "steps",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.eq(e.v("i"), n), e.mb.return_label("steps")),
                        e.mb.set(e.v("acc"), e.mb.operator_add(e.v("acc"), e.v("i"))),
                        suspend(),
                        e.mb.set(e.v("i"), e.mb.operator_add(e.v("i"), e.n(1))),
                    )
                ),
            ),
            e.ret(e.v("acc")),
        ),
    )
    coro(
        "held",
        "i32_fn_t",
        e.seq(
            e.let("tok", e.mb.as_(n, lo("own_tok"))),
            e.let("i", i32(0)),
            e.mb.labeled(
                "holds",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.eq(e.v("i"), n), e.mb.return_label("holds")),
                        suspend(),
                        e.mb.set(e.v("i"), e.mb.operator_add(e.v("i"), e.n(1))),
                    )
                ),
            ),
            e.ret(n),
        ),
    )
    coro(
        "thrower",
        "thrower_fn_t",
        e.seq(suspend(), e.if_only(e.mb.operator_gt(n, e.n(2)), e.call(lof("llvm", "throw"), n)), e.ret(n)),
    )
    top.append(
        e.ret(
            e.rec(
                p("count", e.v("count")),
                p("held", e.v("held")),
                p("thrower", e.v("thrower")),
                p("drops", e.v("drops")),
                p("own_tok", e.v("own_tok")),
                p(
                    "resume_fn_t",
                    _fn_t(
                        e,
                        e.v("llvm"),
                        [e.call(e.fld(e.v("llvm"), "ptr"), e.fld(e.v("count"), "frame_t"))],
                        e.fld(e.v("llvm"), "i1"),
                    ),
                ),
            )
        )
    )
    return top


def _app(e):
    top = []
    llvm_setup(e, top)
    top.append(e.let("lib", e.import_local("lib", LIB)))
    for name in ["count", "held", "thrower", "drops", "own_tok", "resume_fn_t"]:
        top.append(e.let(name, e.fld(e.v("lib"), name)))
    top.append(e.let("t_pv", e.call(e.fld(e.v("llvm"), "ptr"), e.fld(e.v("llvm"), "void"))))
    top.append(e.let("count_frame_p", e.call(e.fld(e.v("llvm"), "ptr"), e.fld(e.v("count"), "frame_t"))))
    top.append(e.let("outer_fn_t", _fn_t(e, e.v("llvm"), [e.v("t_i32")], e.v("t_i32"))))
    top.append(e.let("pair_t", e.call(e.fld(e.v("llvm"), "record"), e.rec(p("a", e.v("t_i32")), p("b", e.v("t_i32"))))))
    top.append(e.let("pair_fn_t", _fn_t(e, e.v("llvm"), [e.v("pair_t")], e.v("t_i32"))))
    top.append(e.let("main_fn_t", _fn_t(e, e.v("llvm"), [], e.v("t_i32"))))

    def lo(name):
        return e.lower(e.v(name))

    def lof(base, name):
        return e.lower(e.fld(e.v(base), name))

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    def addr(name):
        return e.call(lof("llvm", "addr_of"), e.rec(p("value", e.v(name)), p("to", lo("count_frame_p"))))

    def drops():
        return e.call(e.fld(e.call(lo("drops"), e.tup()), "at"), e.n(0))

    def rf():
        """The `resume` pointer `rp` as a callable function (a function value binds to nothing: called where made)."""
        return e.call(lof("llvm", "ptr_to_fn"), e.rec(p("value", e.v("rp")), p("to", lo("resume_fn_t"))))

    def drive(co, frame_, steps_var):
        label = "drive_" + co
        return e.mb.labeled(
            label,
            e.mb.loop(
                e.seq(
                    e.if_only(e.call(lof(co, "resume"), frame_), e.mb.return_label(label)),
                    e.mb.set(e.v(steps_var), e.mb.operator_add(e.v(steps_var), e.n(1))),
                )
            ),
        )

    # outer(n): count(n) + count(n + 1), each a `new` frame awaited in place.
    n = e.v("n")
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "outer",
            ["n"],
            "outer_fn_t",
            e.seq(
                e.let("cf", e.call(lof("count", "new"), n)),
                e.let("a", e.call(lof("count", "await"), addr("cf"))),
                e.mb.set(e.v("cf"), e.call(lof("count", "new"), e.mb.operator_add(n, e.n(1)))),
                e.let("b", e.call(lof("count", "await"), addr("cf"))),
                e.ret(e.mb.operator_add(e.v("a"), e.v("b"))),
            ),
            kind="coro_fn",
        )
    )
    # pairsum(pr): a record parameter's fields read after a suspension (their places are the resume's own)
    top.append(
        func(
            e,
            "llvm",
            "ll",
            "pairsum",
            ["pr"],
            "pair_fn_t",
            e.seq(
                e.call(lof("llvm", "suspend"), e.tup()),
                e.ret(e.mb.operator_add(e.fld(e.v("pr"), "a"), e.fld(e.v("pr"), "b"))),
            ),
            kind="coro_fn",
        )
    )
    for co in ["count", "held", "thrower", "outer", "pairsum"]:
        top.append(frame_dep(e, co))
    check = fails_check(e)
    checks = [
        e.let("fails", i32(0)),
        # count(5) driven from main: 5 suspends, 10.
        e.let("cf", e.call(lo("count_frame"), e.tup())),
        e.let("steps", i32(0)),
        e.call(lof("count", "init"), e.tup(e.v("cf"), i32(5))),
        drive("count", e.v("cf"), "steps"),
        check(e.eq(e.v("steps"), e.n(5))),
        check(e.eq(e.call(lof("count", "result"), e.v("cf")), e.n(10))),
        # resume through a function pointer, as an executor keeps it: count(2) steps twice.
        e.let("rp", e.call(lof("llvm", "fn_to_ptr"), e.rec(p("value", lof("count", "resume")), p("to", lo("t_pv"))))),
        e.call(lof("count", "init"), e.tup(e.v("cf"), i32(2))),
        check(e.not_(e.call(rf(), e.v("cf")))),
        check(e.not_(e.call(rf(), e.v("cf")))),
        check(e.call(rf(), e.v("cf"))),
        check(e.eq(e.call(lof("count", "result"), e.v("cf")), e.n(1))),
        # outer(3) = 3 + 6, suspending 7 times.
        e.let("of", e.call(lo("outer_frame"), e.tup())),
        e.let("osteps", i32(0)),
        e.call(lof("outer", "init"), e.tup(e.v("of"), i32(3))),
        drive("outer", e.v("of"), "osteps"),
        check(e.eq(e.v("osteps"), e.n(7))),
        check(e.eq(e.call(lof("outer", "result"), e.v("of")), e.n(9))),
        # held(3) destroyed after two steps: the token drops once; the frame is finished.
        e.let("hf", e.call(lo("held_frame"), e.tup())),
        e.call(lof("held", "init"), e.tup(e.v("hf"), i32(3))),
        check(e.not_(e.call(lof("held", "resume"), e.v("hf")))),
        check(e.not_(e.call(lof("held", "resume"), e.v("hf")))),
        check(e.eq(drops(), e.n(0))),
        e.call(lof("held", "destroy"), e.v("hf")),
        check(e.eq(drops(), e.n(1))),
        check(e.call(lof("held", "resume"), e.v("hf"))),
        # held(2) run to completion: the token drops with the body.
        e.let("hsteps", i32(0)),
        e.call(lof("held", "init"), e.tup(e.v("hf"), i32(2))),
        drive("held", e.v("hf"), "hsteps"),
        check(e.eq(e.v("hsteps"), e.n(2))),
        check(e.eq(drops(), e.n(2))),
        # thrower(5) throws 5 out of its second resume; thrower(1) yields 1.
        e.let("tf", e.call(lo("thrower_frame"), e.tup())),
        e.call(lof("thrower", "init"), e.tup(e.v("tf"), i32(5))),
        e.let("caught", i32(0)),
        e.mb.try_catch_finally(
            e.seq(
                check(e.not_(e.call(lof("thrower", "resume"), e.v("tf")))),
                e.call(lof("thrower", "resume"), e.v("tf")),
                e.mb.set(e.v("caught"), i32(-1)),
            ),
            ("err", lo("t_i32"), e.mb.set(e.v("caught"), e.v("err"))),
            None,
        ),
        check(e.eq(e.v("caught"), e.n(5))),
        e.call(lof("thrower", "init"), e.tup(e.v("tf"), i32(1))),
        e.let("tsteps", i32(0)),
        e.mb.try_catch_finally(drive("thrower", e.v("tf"), "tsteps"), ("err2", lo("t_i32"), check(e.b(False))), None),
        check(e.eq(e.v("tsteps"), e.n(1))),
        check(e.eq(e.call(lof("thrower", "result"), e.v("tf")), e.n(1))),
        # pairsum({a: 2, b: 5}): one suspend, 7
        e.let("pf", e.call(lo("pairsum_frame"), e.tup())),
        e.let("psteps", i32(0)),
        e.call(lof("pairsum", "init"), e.tup(e.v("pf"), e.mb.as_(e.rec(p("a", i32(2)), p("b", i32(5))), lo("pair_t")))),
        drive("pairsum", e.v("pf"), "psteps"),
        check(e.eq(e.v("psteps"), e.n(1))),
        check(e.eq(e.call(lof("pairsum", "result"), e.v("pf")), e.n(7))),
        e.ret(e.v("fails")),
    ]
    top.append(func(e, "llvm", "ll", "main", [], "main_fn_t", e.seq(*checks), "export_fn"))
    top.append(root_mode_finish(APP, e, e.v("llvm"), e.v("ll")))
    return top


def module(e, part):
    return _lib(e) if part == LIB_PART else _app(e)
