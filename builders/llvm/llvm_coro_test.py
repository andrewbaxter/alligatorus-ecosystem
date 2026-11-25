"""llvm-coro-test.atz: an app checking llvm coroutines (`llvm.coro_fn`): a coroutine summing 0..n-1 one step per
resume (its bindings live in the frame across suspends), driven to completion by `init`/`resume`/`result` from
`main`, then from another coroutine awaiting it twice through one frame (the awaiting coroutine's own frame
pointer register is live across its suspends), a coroutine suspending inside a `foreach` over `llvm.range` (the
desugared loop's cursor binding lives in the frame), and a coroutine holding an owned value (destructor.atz)
destroyed mid-way (`destroy` drops the value once; the frame is then finished, a resume returns true at once, a
destroy of a finished frame does nothing), at its start (the parameter drops), and run to completion (the value drops
with the body); a coroutine holding an owned value inside a `foreach` body destroyed there (the loop body's binding
drops); a throwing coroutine (`llvm.fn_throws`) whose exception leaves through `resume` after its bindings drop,
caught by `main`, and awaited by another throwing coroutine whose exception the awaiter's `resume` raises in turn;
a coroutine with an owned parameter destroyed before its first step (the parameter drops once) and run to
completion; `new` frames (places in a binding) awaited in place through `llvm.addr_of` and `init`ed again; the exit
status is the number of failed checks. The failing variants misuse a frame as a value, which its type refuses (a frame
is a place, never a register): ERR_REBIND rebinds a frame binding (`let b = a`), ERR_PASS passes one by value to a
declared function taking the frame type, ERR_TEMP uses a `new` temporary as a value (a part of a tuple literal); each
must fail to compile.
"""

from .. import target_mb as tm
from .app import fails_check, frame_dep, func, llvm_setup
from ..root_mode import APP, IR, root_mode_finish

ERR_REBIND = "err_rebind"
ERR_PASS = "err_pass"
ERR_TEMP = "err_temp"


def module(e, mode=APP):
    top = []
    llvm_setup(e, top)
    for name, params, ret in [
        ("count_fn_t", ["t_i32"], "t_i32"),
        ("outer_fn_t", ["t_i32"], "t_i32"),
        ("sumr_fn_t", ["t_i32"], "t_i32"),
        ("held_fn_t", ["t_i32"], "t_i32"),
        ("held_loop_fn_t", ["t_i32"], "t_i32"),
        ("main_fn_t", [], "t_i32"),
    ]:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("llvm"), "fn"),
                    e.rec(
                        e.p("params", e.tup(*[e.v(pn) for pn in params])),
                        e.p("ret", e.v(ret)),
                    ),
                ),
            )
        )

    top.append(
        e.let(
            "thrower_fn_t",
            e.call(
                e.fld(e.v("llvm"), "fn_throws"),
                e.rec(e.p("params", e.tup(e.v("t_i32"))), e.p("ret", e.v("t_i32")), e.p("throws", e.v("t_i32"))),
            ),
        )
    )

    def lo(name):
        return e.lower(e.v(name))

    def lof(base, name):
        return e.lower(e.fld(e.v(base), name))

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    def suspend():
        return e.call(lof("llvm", "suspend"), e.tup())

    def loop(label, *stmts):
        return e.mb.labeled(label, e.mb.loop(e.seq(*stmts)))

    def coro(name, param, fn_t, body_):
        return func(e, "llvm", "ll", name, [param], fn_t, body_, kind="coro_fn")

    def frame(co):
        return frame_dep(e, co)

    def try_(body_, name, exc_t, catch_body):
        return e.mb.try_catch_finally(body_, (name, exc_t, catch_body), None)

    def valued(label, *stmts):
        """A block running `stmts` but the last, which it yields."""
        return e.mb.labeled(label, e.seq(*stmts[:-1], e.mb.return_to(label, stmts[-1])))

    # count(n): acc = 0 + 1 + ... + (n - 1), suspending after each addition.
    n = e.v("n")
    top.append(
        coro(
            "count",
            "n",
            "count_fn_t",
            e.seq(
                e.let("acc", i32(0)),
                e.let("i", i32(0)),
                loop(
                    "steps",
                    e.if_only(e.eq(e.v("i"), n), e.mb.return_label("steps")),
                    e.mb.set(e.v("acc"), e.mb.operator_add(e.v("acc"), e.v("i"))),
                    suspend(),
                    e.mb.set(e.v("i"), e.mb.operator_add(e.v("i"), e.n(1))),
                ),
                e.ret(e.v("acc")),
            ),
        )
    )
    top.append(
        e.let(
            "count_frame",
            e.call(
                e.fld(e.v("llvm"), "alloc_dep"),
                e.rec(e.p("name", e.s("count_frame")), e.p("ty", e.fld(e.v("count"), "frame_t"))),
            ),
        )
    )

    def count_init(frame, arg):
        return e.call(lof("count", "init"), e.tup(frame, arg))

    # outer(n): count(n) then count(n + 1), awaited through the one count frame; their sum.
    top.append(
        coro(
            "outer",
            "n",
            "outer_fn_t",
            e.seq(
                e.let("fr", e.call(lo("count_frame"), e.tup())),
                count_init(e.v("fr"), n),
                e.let("a", e.call(lof("count", "await"), e.v("fr"))),
                count_init(e.v("fr"), e.mb.operator_add(n, e.n(1))),
                e.let("b", e.call(lof("count", "await"), e.v("fr"))),
                e.ret(e.mb.operator_add(e.v("a"), e.v("b"))),
            ),
        )
    )
    top.append(
        e.let(
            "outer_frame",
            e.call(
                e.fld(e.v("llvm"), "alloc_dep"),
                e.rec(e.p("name", e.s("outer_frame")), e.p("ty", e.fld(e.v("outer"), "frame_t"))),
            ),
        )
    )

    # sumr(n): the sum of 0..n-1 iterated with foreach over range, suspending once per element.
    top.append(e.let("range_i32", e.call_m(e.v("llvm"), "range", e.v("t_i32"))))
    top.append(
        coro(
            "sumr",
            "n",
            "sumr_fn_t",
            e.seq(
                e.let("acc", i32(0)),
                e.foreach(
                    e.call(lo("range_i32"), n),
                    "i",
                    e.seq(
                        e.mb.set(e.v("acc"), e.mb.operator_add(e.v("acc"), e.v("i"))),
                        suspend(),
                    ),
                ),
                e.ret(e.v("acc")),
            ),
        )
    )
    top.append(
        e.let(
            "sumr_frame",
            e.call(
                e.fld(e.v("llvm"), "alloc_dep"),
                e.rec(e.p("name", e.s("sumr_frame")), e.p("ty", e.fld(e.v("sumr"), "frame_t"))),
            ),
        )
    )

    # held(n): an owned i32 token whose destroy counts into `drops`, held across n suspends; n once done.
    top.append(
        e.let(
            "drops",
            e.call(e.fld(e.v("llvm"), "alloc_dep"), e.rec(e.p("name", e.s("drops")), e.p("ty", e.v("t_i32")))),
        )
    )

    def drops():
        return tm.ptr_at(e, e.call(lo("drops"), e.tup()), e.n(0))

    top.append(e.let("destructor", e.import_local("destructor", "destructor-sys.atz")))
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
    top.append(
        coro(
            "held",
            "n",
            "held_fn_t",
            e.seq(
                e.let("tok", e.mb.as_(n, lo("own_tok"))),
                e.let("i", i32(0)),
                loop(
                    "hold",
                    e.if_only(e.eq(e.v("i"), n), e.mb.return_label("hold")),
                    suspend(),
                    e.mb.set(e.v("i"), e.mb.operator_add(e.v("i"), e.n(1))),
                ),
                e.ret(e.v("i")),
            ),
        )
    )
    top.append(
        e.let(
            "held_frame",
            e.call(
                e.fld(e.v("llvm"), "alloc_dep"),
                e.rec(e.p("name", e.s("held_frame")), e.p("ty", e.fld(e.v("held"), "frame_t"))),
            ),
        )
    )

    # held_loop(n): a token per round of a foreach over range(n), suspending while it is held; n once done.
    top.append(
        coro(
            "held_loop",
            "n",
            "held_loop_fn_t",
            e.seq(
                e.foreach(
                    e.call(lo("range_i32"), n),
                    "i",
                    e.seq(e.let("tok", e.mb.as_(e.v("i"), lo("own_tok"))), suspend()),
                ),
                e.ret(n),
            ),
        )
    )
    top.append(frame("held_loop"))
    # held_param(tok): an owned parameter (the start's drop glue drops it), held across one suspend.
    top.append(
        e.let(
            "held_param_fn_t",
            e.call(
                e.fld(e.v("llvm"), "fn"),
                e.rec(e.p("params", e.tup(e.fld(e.v("tok_r"), "type"))), e.p("ret", e.v("t_i32"))),
            ),
        )
    )
    top.append(coro("held_param", "tok", "held_param_fn_t", e.seq(suspend(), e.ret(i32(1)))))
    top.append(frame("held_param"))
    # thrower(n): holds a token, suspends once, then throws n when n is over 2, else n.
    top.append(
        coro(
            "thrower",
            "n",
            "thrower_fn_t",
            e.seq(
                e.let("tok", e.mb.as_(n, lo("own_tok"))),
                suspend(),
                e.if_only(e.mb.operator_gt(n, e.n(2)), e.call(lof("llvm", "throw"), n)),
                e.ret(n),
            ),
        )
    )
    top.append(frame("thrower"))
    # awaiter(n): thrower(n) awaited through its frame; its exception is the awaiter's.
    top.append(
        coro(
            "awaiter",
            "n",
            "thrower_fn_t",
            e.seq(
                e.let("fr", e.call(lo("thrower_frame"), e.tup())),
                e.call(lof("thrower", "init"), e.tup(e.v("fr"), n)),
                e.ret(e.mb.operator_add(e.call(lof("thrower", "await"), e.v("fr")), e.n(1))),
            ),
        )
    )
    top.append(frame("awaiter"))
    # inplace(n): count(n) made in a binding (`new`: a place, never a value), awaited where it lives (in inplace's own
    # frame, since its address escapes), then `init`ed again there and awaited again: count(n) + count(n + 1).
    top.append(e.let("count_frame_p", e.call(e.fld(e.v("llvm"), "ptr"), e.fld(e.v("count"), "frame_t"))))

    def addr(name):
        return e.call(lof("llvm", "addr_of"), e.rec(e.p("value", e.v(name)), e.p("to", lo("count_frame_p"))))

    top.append(
        coro(
            "inplace",
            "n",
            "outer_fn_t",
            e.seq(
                e.let("cf", e.call(lof("count", "new"), n)),
                e.let("a", e.call(lof("count", "await"), addr("cf"))),
                e.call(lof("count", "init"), e.tup(addr("cf"), e.mb.operator_add(n, e.n(1)))),
                e.let("b", e.call(lof("count", "await"), addr("cf"))),
                e.ret(e.mb.operator_add(e.v("a"), e.v("b"))),
            ),
        )
    )
    top.append(frame("inplace"))
    check = fails_check(e)

    def drive(co, frame, steps_var):
        """Resumes the coroutine `co` at `frame` to completion, counting its suspends in `steps_var`."""
        return loop(
            "drive_" + co,
            e.if_only(e.call(lof(co, "resume"), frame), e.mb.return_label("drive_" + co)),
            e.mb.set(e.v(steps_var), e.mb.operator_add(e.v(steps_var), e.n(1))),
        )

    base_checks = [
        e.let("fails", i32(0)),
        e.let("cf", e.call(lo("count_frame"), e.tup())),
        e.let("steps", i32(0)),
        count_init(e.v("cf"), i32(5)),
        drive("count", e.v("cf"), "steps"),
        check(e.eq(e.v("steps"), e.n(5))),
        check(e.eq(e.call(lof("count", "result"), e.v("cf")), e.n(10))),
        # A second run through the same frame starts over.
        e.mb.set(e.v("steps"), i32(0)),
        count_init(e.v("cf"), i32(2)),
        drive("count", e.v("cf"), "steps"),
        check(e.eq(e.v("steps"), e.n(2))),
        check(e.eq(e.call(lof("count", "result"), e.v("cf")), e.n(1))),
        # outer(3) = count(3) + count(4) = 3 + 6, suspending once per inner step: 7 times.
        e.let("of", e.call(lo("outer_frame"), e.tup())),
        e.let("osteps", i32(0)),
        e.call(lof("outer", "init"), e.tup(e.v("of"), i32(3))),
        drive("outer", e.v("of"), "osteps"),
        check(e.eq(e.v("osteps"), e.n(7))),
        check(e.eq(e.call(lof("outer", "result"), e.v("of")), e.n(9))),
        # sumr(6) = 15, suspending once per element: 6 times.
        e.let("sf", e.call(lo("sumr_frame"), e.tup())),
        e.let("ssteps", i32(0)),
        e.call(lof("sumr", "init"), e.tup(e.v("sf"), i32(6))),
        drive("sumr", e.v("sf"), "ssteps"),
        check(e.eq(e.v("ssteps"), e.n(6))),
        check(e.eq(e.call(lof("sumr", "result"), e.v("sf")), e.n(15))),
        # held(3) destroyed after two steps: the token drops once; the frame is complete.
        e.mb.set(drops(), i32(0)),
        e.let("hf", e.call(lo("held_frame"), e.tup())),
        e.call(lof("held", "init"), e.tup(e.v("hf"), i32(3))),
        check(e.not_(e.call(lof("held", "resume"), e.v("hf")))),
        check(e.not_(e.call(lof("held", "resume"), e.v("hf")))),
        check(e.eq(drops(), e.n(0))),
        e.call(lof("held", "destroy"), e.v("hf")),
        check(e.eq(drops(), e.n(1))),
        check(e.call(lof("held", "resume"), e.v("hf"))),
        e.call(lof("held", "destroy"), e.v("hf")),
        check(e.eq(drops(), e.n(1))),
        # Destroyed before its first step: nothing owned yet.
        e.call(lof("held", "init"), e.tup(e.v("hf"), i32(1))),
        e.call(lof("held", "destroy"), e.v("hf")),
        check(e.eq(drops(), e.n(1))),
        # Run to completion: the token drops with the body.
        e.let("hsteps", i32(0)),
        e.call(lof("held", "init"), e.tup(e.v("hf"), i32(2))),
        drive("held", e.v("hf"), "hsteps"),
        check(e.eq(e.v("hsteps"), e.n(2))),
        check(e.eq(e.call(lof("held", "result"), e.v("hf")), e.n(2))),
        check(e.eq(drops(), e.n(2))),
    ]
    loop_checks = [
        # held_loop(3) destroyed inside its second round: that round's token drops (the first's dropped with its
        # round); the frame is finished.
        e.mb.set(drops(), i32(0)),
        e.let("lf", e.call(lo("held_loop_frame"), e.tup())),
        e.call(lof("held_loop", "init"), e.tup(e.v("lf"), i32(3))),
        check(e.not_(e.call(lof("held_loop", "resume"), e.v("lf")))),
        check(e.not_(e.call(lof("held_loop", "resume"), e.v("lf")))),
        check(e.eq(drops(), e.n(1))),
        e.call(lof("held_loop", "destroy"), e.v("lf")),
        check(e.eq(drops(), e.n(2))),
        check(e.call(lof("held_loop", "resume"), e.v("lf"))),
    ]
    throw_checks = [
        # thrower(5): its second resume throws 5 after its token drops; the frame is finished.
        e.mb.set(drops(), i32(0)),
        e.let("tf", e.call(lo("thrower_frame"), e.tup())),
        e.call(lof("thrower", "init"), e.tup(e.v("tf"), i32(5))),
        e.let("caught", i32(0)),
        try_(
            e.seq(
                check(e.not_(e.call(lof("thrower", "resume"), e.v("tf")))),
                e.let("r2", e.call(lof("thrower", "resume"), e.v("tf"))),
                e.mb.set(e.v("caught"), i32(-1)),
            ),
            "err",
            lo("t_i32"),
            e.mb.set(e.v("caught"), e.v("err")),
        ),
        check(e.eq(e.v("caught"), e.n(5))),
        check(e.eq(drops(), e.n(1))),
        e.let("again", i32(0)),
        try_(
            e.seq(e.if_only(e.call(lof("thrower", "resume"), e.v("tf")), e.mb.set(e.v("again"), i32(1)))),
            "err",
            lo("t_i32"),
            e.mb.set(e.v("again"), i32(-1)),
        ),
        check(e.eq(e.v("again"), e.n(1))),
        # thrower(2) completes with 2 (the token drops with the body).
        e.call(lof("thrower", "init"), e.tup(e.v("tf"), i32(2))),
        e.let(
            "t2",
            try_(
                valued(
                    "t2b",
                    e.let("tsteps", i32(0)),
                    drive("thrower", e.v("tf"), "tsteps"),
                    e.call(lof("thrower", "result"), e.v("tf")),
                ),
                "err",
                lo("t_i32"),
                i32(-1),
            ),
        ),
        check(e.eq(e.v("t2"), e.n(2))),
        check(e.eq(drops(), e.n(2))),
    ]
    await_checks = [
        # awaiter(7): the awaited thrower's exception leaves through the awaiter's resume (its own bindings
        # dropped); awaiter(1) yields thrower(1) + 1.
        e.let("af", e.call(lo("awaiter_frame"), e.tup())),
        e.call(lof("awaiter", "init"), e.tup(e.v("af"), i32(7))),
        e.let(
            "a7",
            try_(
                valued(
                    "a7b",
                    e.let("asteps", i32(0)),
                    drive("awaiter", e.v("af"), "asteps"),
                    i32(-1),
                ),
                "err",
                lo("t_i32"),
                e.v("err"),
            ),
        ),
        check(e.eq(e.v("a7"), e.n(7))),
        e.let("again2", i32(0)),
        try_(
            e.seq(e.if_only(e.call(lof("awaiter", "resume"), e.v("af")), e.mb.set(e.v("again2"), i32(1)))),
            "err",
            lo("t_i32"),
            e.mb.set(e.v("again2"), i32(-1)),
        ),
        check(e.eq(e.v("again2"), e.n(1))),
        e.call(lof("awaiter", "init"), e.tup(e.v("af"), i32(1))),
        e.let(
            "a1",
            try_(
                valued(
                    "a1b",
                    e.let("asteps1", i32(0)),
                    drive("awaiter", e.v("af"), "asteps1"),
                    e.call(lof("awaiter", "result"), e.v("af")),
                ),
                "err",
                lo("t_i32"),
                i32(-1),
            ),
        ),
        check(e.eq(e.v("a1"), e.n(2))),
    ]
    param_checks = [
        # held_param destroyed before its first step: the owned parameter drops once (the start's glue); run to
        # completion it drops with the body.
        e.mb.set(drops(), i32(0)),
        e.let("pf", e.call(lo("held_param_frame"), e.tup())),
        e.call(lof("held_param", "init"), e.tup(e.v("pf"), e.mb.as_(i32(4), lo("own_tok")))),
        e.call(lof("held_param", "destroy"), e.v("pf")),
        check(e.eq(drops(), e.n(1))),
        e.call(lof("held_param", "init"), e.tup(e.v("pf"), e.mb.as_(i32(4), lo("own_tok")))),
        e.let("psteps", i32(0)),
        drive("held_param", e.v("pf"), "psteps"),
        check(e.eq(drops(), e.n(2))),
    ]
    inplace_checks = [
        # inplace(3) = count(3) + count(4) = 9, suspending once per inner step: 7 times.
        e.let("ipf", e.call(lo("inplace_frame"), e.tup())),
        e.let("ipsteps", i32(0)),
        e.call(lof("inplace", "init"), e.tup(e.v("ipf"), i32(3))),
        drive("inplace", e.v("ipf"), "ipsteps"),
        check(e.eq(e.v("ipsteps"), e.n(7))),
        check(e.eq(e.call(lof("inplace", "result"), e.v("ipf")), e.n(9))),
        # A frame made in a binding of main's, driven through its address.
        e.let("mf", e.call(lof("count", "new"), i32(5))),
        e.let("msteps", i32(0)),
        drive(
            "count",
            e.call(lof("llvm", "addr_of"), e.rec(e.p("value", e.v("mf")), e.p("to", lo("count_frame_p")))),
            "msteps",
        ),
        check(e.eq(e.v("msteps"), e.n(5))),
    ]
    if mode == ERR_REBIND:
        inplace_checks.append(e.let("mf2", e.v("mf")))
    if mode == ERR_PASS:
        top.append(
            e.let(
                "take_frame_fn_t",
                e.call(
                    e.fld(e.v("llvm"), "fn"),
                    e.rec(e.p("params", e.tup(e.fld(e.v("count"), "frame_t"))), e.p("ret", e.v("t_i32"))),
                ),
            )
        )
        top.append(
            e.let(
                "take_frame",
                e.call(
                    e.fld(e.v("llvm"), "func_declare"),
                    e.rec(
                        e.p("name", e.s("take_frame")),
                        e.p("params", e.tup(e.s("fr"))),
                        e.p("ty", e.v("take_frame_fn_t")),
                    ),
                ),
            )
        )
        inplace_checks.append(check(e.eq(e.call(lo("take_frame"), e.v("mf")), e.n(0))))
    if mode == ERR_TEMP:
        inplace_checks.append(e.let("mt", e.tup(e.call(lof("count", "new"), i32(1)), i32(2))))
    body = e.seq(
        *base_checks, *loop_checks, *throw_checks, *await_checks, *param_checks, *inplace_checks, e.ret(e.v("fails"))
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
    top.append(root_mode_finish(IR if mode == IR else APP, e, e.v("platform"), e.v("ll")))
    return top
