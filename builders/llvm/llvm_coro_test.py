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
completion; `new` frames moved while unstarted and awaited in place through `llvm.addr_of`; the exit status is the
number of failed checks.
"""

from .. import target_mb as tm
from .app import fails_check, frame_dep, func, llvm_setup
from ..root_mode import APP, root_mode_finish


def module(builder, mode=APP):
    top = []
    llvm_setup(builder, top)
    for name, params, ret in [
        ("count_fn_t", ["t_i32"], "t_i32"),
        ("outer_fn_t", ["t_i32"], "t_i32"),
        ("sumr_fn_t", ["t_i32"], "t_i32"),
        ("held_fn_t", ["t_i32"], "t_i32"),
        ("held_loop_fn_t", ["t_i32"], "t_i32"),
        ("main_fn_t", [], "t_i32"),
    ]:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "fn"),
                    builder.record(
                        builder.entry("params", builder.tuple(*[builder.use(pn) for pn in params])),
                        builder.entry("ret", builder.use(ret)),
                    ),
                ),
            )
        )

    top.append(
        builder.let(
            "thrower_fn_t",
            builder.call(
                builder.field(builder.use("llvm"), "fn_throws"),
                builder.record(
                    builder.entry("params", builder.tuple(builder.use("t_i32"))),
                    builder.entry("ret", builder.use("t_i32")),
                    builder.entry("throws", builder.use("t_i32")),
                ),
            ),
        )
    )

    def lo(name):
        return builder.lower(builder.use(name))

    def lof(base, name):
        return builder.lower(builder.field(builder.use(base), name))

    def i32(n):
        return builder.module_builder.as_(builder.number(n), lo("t_i32"))

    def suspend():
        return builder.call(lof("llvm", "suspend"), builder.tuple())

    def loop(label, *stmts):
        return builder.module_builder.labeled(label, builder.module_builder.loop(builder.sequence(*stmts)))

    def coro(name, param, fn_t, body_):
        return func(builder, "llvm", "ll", name, [param], fn_t, body_, kind="coro_fn")

    def frame(co):
        return frame_dep(builder, co)

    def try_(body_, name, exc_t, catch_body):
        return builder.module_builder.try_catch_finally(body_, (name, exc_t, catch_body), None)

    def valued(label, *stmts):
        """A block running `stmts` but the last, which it yields."""
        return builder.module_builder.labeled(
            label, builder.sequence(*stmts[:-1], builder.module_builder.return_to(label, stmts[-1]))
        )

    # count(n): acc = 0 + 1 + ... + (n - 1), suspending after each addition.
    n = builder.use("n")
    top.append(
        coro(
            "count",
            "n",
            "count_fn_t",
            builder.sequence(
                builder.let("acc", i32(0)),
                builder.let("i", i32(0)),
                loop(
                    "steps",
                    builder.if_only(builder.equal(builder.use("i"), n), builder.module_builder.return_label("steps")),
                    builder.module_builder.set(
                        builder.use("acc"), builder.module_builder.operator_add(builder.use("acc"), builder.use("i"))
                    ),
                    suspend(),
                    builder.module_builder.set(
                        builder.use("i"), builder.module_builder.operator_add(builder.use("i"), builder.number(1))
                    ),
                ),
                builder.return_(builder.use("acc")),
            ),
        )
    )
    top.append(
        builder.let(
            "count_frame",
            builder.call(
                builder.field(builder.use("llvm"), "alloc_dep"),
                builder.record(
                    builder.entry("name", builder.string("count_frame")),
                    builder.entry("ty", builder.field(builder.use("count"), "frame_t")),
                ),
            ),
        )
    )

    def count_init(frame, arg):
        return builder.call(lof("count", "init"), builder.tuple(frame, arg))

    # outer(n): count(n) then count(n + 1), awaited through the one count frame; their sum.
    top.append(
        coro(
            "outer",
            "n",
            "outer_fn_t",
            builder.sequence(
                builder.let("fr", builder.call(lo("count_frame"), builder.tuple())),
                count_init(builder.use("fr"), n),
                builder.let("a", builder.call(lof("count", "await"), builder.use("fr"))),
                count_init(builder.use("fr"), builder.module_builder.operator_add(n, builder.number(1))),
                builder.let("b", builder.call(lof("count", "await"), builder.use("fr"))),
                builder.return_(builder.module_builder.operator_add(builder.use("a"), builder.use("b"))),
            ),
        )
    )
    top.append(
        builder.let(
            "outer_frame",
            builder.call(
                builder.field(builder.use("llvm"), "alloc_dep"),
                builder.record(
                    builder.entry("name", builder.string("outer_frame")),
                    builder.entry("ty", builder.field(builder.use("outer"), "frame_t")),
                ),
            ),
        )
    )

    # sumr(n): the sum of 0..n-1 iterated with foreach over range, suspending once per element.
    top.append(builder.let("range_i32", builder.call_method(builder.use("llvm"), "range", builder.use("t_i32"))))
    top.append(
        coro(
            "sumr",
            "n",
            "sumr_fn_t",
            builder.sequence(
                builder.let("acc", i32(0)),
                builder.foreach(
                    builder.call(lo("range_i32"), n),
                    "i",
                    builder.sequence(
                        builder.module_builder.set(
                            builder.use("acc"),
                            builder.module_builder.operator_add(builder.use("acc"), builder.use("i")),
                        ),
                        suspend(),
                    ),
                ),
                builder.return_(builder.use("acc")),
            ),
        )
    )
    top.append(
        builder.let(
            "sumr_frame",
            builder.call(
                builder.field(builder.use("llvm"), "alloc_dep"),
                builder.record(
                    builder.entry("name", builder.string("sumr_frame")),
                    builder.entry("ty", builder.field(builder.use("sumr"), "frame_t")),
                ),
            ),
        )
    )

    # held(n): an owned i32 token whose destroy counts into `drops`, held across n suspends; n once done.
    top.append(
        builder.let(
            "drops",
            builder.call(
                builder.field(builder.use("llvm"), "alloc_dep"),
                builder.record(
                    builder.entry("name", builder.string("drops")), builder.entry("ty", builder.use("t_i32"))
                ),
            ),
        )
    )

    def drops():
        return tm.pointer_at(builder, builder.call(lo("drops"), builder.tuple()), builder.number(0))

    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
    top.append(
        builder.let(
            "tok_r",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("t_i32")),
                    builder.entry(
                        "destroy",
                        builder.stage(
                            builder.module_builder.set(
                                drops(), builder.module_builder.operator_add(drops(), builder.number(1))
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("own_tok", builder.field(builder.use("tok_r"), "own")))
    top.append(
        coro(
            "held",
            "n",
            "held_fn_t",
            builder.sequence(
                builder.let("tok", builder.module_builder.as_(n, lo("own_tok"))),
                builder.let("i", i32(0)),
                loop(
                    "hold",
                    builder.if_only(builder.equal(builder.use("i"), n), builder.module_builder.return_label("hold")),
                    suspend(),
                    builder.module_builder.set(
                        builder.use("i"), builder.module_builder.operator_add(builder.use("i"), builder.number(1))
                    ),
                ),
                builder.return_(builder.use("i")),
            ),
        )
    )
    top.append(
        builder.let(
            "held_frame",
            builder.call(
                builder.field(builder.use("llvm"), "alloc_dep"),
                builder.record(
                    builder.entry("name", builder.string("held_frame")),
                    builder.entry("ty", builder.field(builder.use("held"), "frame_t")),
                ),
            ),
        )
    )

    # held_loop(n): a token per round of a foreach over range(n), suspending while it is held; n once done.
    top.append(
        coro(
            "held_loop",
            "n",
            "held_loop_fn_t",
            builder.sequence(
                builder.foreach(
                    builder.call(lo("range_i32"), n),
                    "i",
                    builder.sequence(
                        builder.let("tok", builder.module_builder.as_(builder.use("i"), lo("own_tok"))), suspend()
                    ),
                ),
                builder.return_(n),
            ),
        )
    )
    top.append(frame("held_loop"))
    # held_param(tok): an owned parameter (the start's drop glue drops it), held across one suspend.
    top.append(
        builder.let(
            "held_param_fn_t",
            builder.call(
                builder.field(builder.use("llvm"), "fn"),
                builder.record(
                    builder.entry("params", builder.tuple(builder.field(builder.use("tok_r"), "type"))),
                    builder.entry("ret", builder.use("t_i32")),
                ),
            ),
        )
    )
    top.append(coro("held_param", "tok", "held_param_fn_t", builder.sequence(suspend(), builder.return_(i32(1)))))
    top.append(frame("held_param"))
    # thrower(n): holds a token, suspends once, then throws n when n is over 2, else n.
    top.append(
        coro(
            "thrower",
            "n",
            "thrower_fn_t",
            builder.sequence(
                builder.let("tok", builder.module_builder.as_(n, lo("own_tok"))),
                suspend(),
                builder.if_only(
                    builder.module_builder.operator_gt(n, builder.number(2)), builder.call(lof("llvm", "throw"), n)
                ),
                builder.return_(n),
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
            builder.sequence(
                builder.let("fr", builder.call(lo("thrower_frame"), builder.tuple())),
                builder.call(lof("thrower", "init"), builder.tuple(builder.use("fr"), n)),
                builder.return_(
                    builder.module_builder.operator_add(
                        builder.call(lof("thrower", "await"), builder.use("fr")), builder.number(1)
                    )
                ),
            ),
        )
    )
    top.append(frame("awaiter"))
    # inplace(n): count(n) as a frame value (`new`), moved once while unstarted, then awaited where it lives (the
    # binding: in inplace's own frame, since its address escapes) twice over: count(n) + count(n + 1).
    top.append(
        builder.let(
            "count_frame_p",
            builder.call(builder.field(builder.use("llvm"), "ptr"), builder.field(builder.use("count"), "frame_t")),
        )
    )

    def addr(name):
        return builder.call(
            lof("llvm", "addr_of"),
            builder.record(builder.entry("value", builder.use(name)), builder.entry("to", lo("count_frame_p"))),
        )

    top.append(
        coro(
            "inplace",
            "n",
            "outer_fn_t",
            builder.sequence(
                builder.let("unstarted", builder.call(lof("count", "new"), n)),
                builder.let("cf", builder.use("unstarted")),
                builder.let("a", builder.call(lof("count", "await"), addr("cf"))),
                builder.module_builder.set(
                    builder.use("cf"),
                    builder.call(lof("count", "new"), builder.module_builder.operator_add(n, builder.number(1))),
                ),
                builder.let("b", builder.call(lof("count", "await"), addr("cf"))),
                builder.return_(builder.module_builder.operator_add(builder.use("a"), builder.use("b"))),
            ),
        )
    )
    top.append(frame("inplace"))
    check = fails_check(builder)

    def drive(co, frame, steps_var):
        """Resumes the coroutine `co` at `frame` to completion, counting its suspends in `steps_var`."""
        return loop(
            "drive_" + co,
            builder.if_only(builder.call(lof(co, "resume"), frame), builder.module_builder.return_label("drive_" + co)),
            builder.module_builder.set(
                builder.use(steps_var), builder.module_builder.operator_add(builder.use(steps_var), builder.number(1))
            ),
        )

    base_checks = [
        builder.let("fails", i32(0)),
        builder.let("cf", builder.call(lo("count_frame"), builder.tuple())),
        builder.let("steps", i32(0)),
        count_init(builder.use("cf"), i32(5)),
        drive("count", builder.use("cf"), "steps"),
        check(builder.equal(builder.use("steps"), builder.number(5))),
        check(builder.equal(builder.call(lof("count", "result"), builder.use("cf")), builder.number(10))),
        # A second run through the same frame starts over.
        builder.module_builder.set(builder.use("steps"), i32(0)),
        count_init(builder.use("cf"), i32(2)),
        drive("count", builder.use("cf"), "steps"),
        check(builder.equal(builder.use("steps"), builder.number(2))),
        check(builder.equal(builder.call(lof("count", "result"), builder.use("cf")), builder.number(1))),
        # outer(3) = count(3) + count(4) = 3 + 6, suspending once per inner step: 7 times.
        builder.let("of", builder.call(lo("outer_frame"), builder.tuple())),
        builder.let("osteps", i32(0)),
        builder.call(lof("outer", "init"), builder.tuple(builder.use("of"), i32(3))),
        drive("outer", builder.use("of"), "osteps"),
        check(builder.equal(builder.use("osteps"), builder.number(7))),
        check(builder.equal(builder.call(lof("outer", "result"), builder.use("of")), builder.number(9))),
        # sumr(6) = 15, suspending once per element: 6 times.
        builder.let("sf", builder.call(lo("sumr_frame"), builder.tuple())),
        builder.let("ssteps", i32(0)),
        builder.call(lof("sumr", "init"), builder.tuple(builder.use("sf"), i32(6))),
        drive("sumr", builder.use("sf"), "ssteps"),
        check(builder.equal(builder.use("ssteps"), builder.number(6))),
        check(builder.equal(builder.call(lof("sumr", "result"), builder.use("sf")), builder.number(15))),
        # held(3) destroyed after two steps: the token drops once; the frame is complete.
        builder.module_builder.set(drops(), i32(0)),
        builder.let("hf", builder.call(lo("held_frame"), builder.tuple())),
        builder.call(lof("held", "init"), builder.tuple(builder.use("hf"), i32(3))),
        check(builder.not_(builder.call(lof("held", "resume"), builder.use("hf")))),
        check(builder.not_(builder.call(lof("held", "resume"), builder.use("hf")))),
        check(builder.equal(drops(), builder.number(0))),
        builder.call(lof("held", "destroy"), builder.use("hf")),
        check(builder.equal(drops(), builder.number(1))),
        check(builder.call(lof("held", "resume"), builder.use("hf"))),
        builder.call(lof("held", "destroy"), builder.use("hf")),
        check(builder.equal(drops(), builder.number(1))),
        # Destroyed before its first step: nothing owned yet.
        builder.call(lof("held", "init"), builder.tuple(builder.use("hf"), i32(1))),
        builder.call(lof("held", "destroy"), builder.use("hf")),
        check(builder.equal(drops(), builder.number(1))),
        # Run to completion: the token drops with the body.
        builder.let("hsteps", i32(0)),
        builder.call(lof("held", "init"), builder.tuple(builder.use("hf"), i32(2))),
        drive("held", builder.use("hf"), "hsteps"),
        check(builder.equal(builder.use("hsteps"), builder.number(2))),
        check(builder.equal(builder.call(lof("held", "result"), builder.use("hf")), builder.number(2))),
        check(builder.equal(drops(), builder.number(2))),
    ]
    loop_checks = [
        # held_loop(3) destroyed inside its second round: that round's token drops (the first's dropped with its
        # round); the frame is finished.
        builder.module_builder.set(drops(), i32(0)),
        builder.let("lf", builder.call(lo("held_loop_frame"), builder.tuple())),
        builder.call(lof("held_loop", "init"), builder.tuple(builder.use("lf"), i32(3))),
        check(builder.not_(builder.call(lof("held_loop", "resume"), builder.use("lf")))),
        check(builder.not_(builder.call(lof("held_loop", "resume"), builder.use("lf")))),
        check(builder.equal(drops(), builder.number(1))),
        builder.call(lof("held_loop", "destroy"), builder.use("lf")),
        check(builder.equal(drops(), builder.number(2))),
        check(builder.call(lof("held_loop", "resume"), builder.use("lf"))),
    ]
    throw_checks = [
        # thrower(5): its second resume throws 5 after its token drops; the frame is finished.
        builder.module_builder.set(drops(), i32(0)),
        builder.let("tf", builder.call(lo("thrower_frame"), builder.tuple())),
        builder.call(lof("thrower", "init"), builder.tuple(builder.use("tf"), i32(5))),
        builder.let("caught", i32(0)),
        try_(
            builder.sequence(
                check(builder.not_(builder.call(lof("thrower", "resume"), builder.use("tf")))),
                builder.let("r2", builder.call(lof("thrower", "resume"), builder.use("tf"))),
                builder.module_builder.set(builder.use("caught"), i32(-1)),
            ),
            "err",
            lo("t_i32"),
            builder.module_builder.set(builder.use("caught"), builder.use("err")),
        ),
        check(builder.equal(builder.use("caught"), builder.number(5))),
        check(builder.equal(drops(), builder.number(1))),
        builder.let("again", i32(0)),
        try_(
            builder.sequence(
                builder.if_only(
                    builder.call(lof("thrower", "resume"), builder.use("tf")),
                    builder.module_builder.set(builder.use("again"), i32(1)),
                )
            ),
            "err",
            lo("t_i32"),
            builder.module_builder.set(builder.use("again"), i32(-1)),
        ),
        check(builder.equal(builder.use("again"), builder.number(1))),
        # thrower(2) completes with 2 (the token drops with the body).
        builder.call(lof("thrower", "init"), builder.tuple(builder.use("tf"), i32(2))),
        builder.let(
            "t2",
            try_(
                valued(
                    "t2b",
                    builder.let("tsteps", i32(0)),
                    drive("thrower", builder.use("tf"), "tsteps"),
                    builder.call(lof("thrower", "result"), builder.use("tf")),
                ),
                "err",
                lo("t_i32"),
                i32(-1),
            ),
        ),
        check(builder.equal(builder.use("t2"), builder.number(2))),
        check(builder.equal(drops(), builder.number(2))),
    ]
    await_checks = [
        # awaiter(7): the awaited thrower's exception leaves through the awaiter's resume (its own bindings
        # dropped); awaiter(1) yields thrower(1) + 1.
        builder.let("af", builder.call(lo("awaiter_frame"), builder.tuple())),
        builder.call(lof("awaiter", "init"), builder.tuple(builder.use("af"), i32(7))),
        builder.let(
            "a7",
            try_(
                valued(
                    "a7b",
                    builder.let("asteps", i32(0)),
                    drive("awaiter", builder.use("af"), "asteps"),
                    i32(-1),
                ),
                "err",
                lo("t_i32"),
                builder.use("err"),
            ),
        ),
        check(builder.equal(builder.use("a7"), builder.number(7))),
        builder.let("again2", i32(0)),
        try_(
            builder.sequence(
                builder.if_only(
                    builder.call(lof("awaiter", "resume"), builder.use("af")),
                    builder.module_builder.set(builder.use("again2"), i32(1)),
                )
            ),
            "err",
            lo("t_i32"),
            builder.module_builder.set(builder.use("again2"), i32(-1)),
        ),
        check(builder.equal(builder.use("again2"), builder.number(1))),
        builder.call(lof("awaiter", "init"), builder.tuple(builder.use("af"), i32(1))),
        builder.let(
            "a1",
            try_(
                valued(
                    "a1b",
                    builder.let("asteps1", i32(0)),
                    drive("awaiter", builder.use("af"), "asteps1"),
                    builder.call(lof("awaiter", "result"), builder.use("af")),
                ),
                "err",
                lo("t_i32"),
                i32(-1),
            ),
        ),
        check(builder.equal(builder.use("a1"), builder.number(2))),
    ]
    param_checks = [
        # held_param destroyed before its first step: the owned parameter drops once (the start's glue); run to
        # completion it drops with the body.
        builder.module_builder.set(drops(), i32(0)),
        builder.let("pf", builder.call(lo("held_param_frame"), builder.tuple())),
        builder.call(
            lof("held_param", "init"),
            builder.tuple(builder.use("pf"), builder.module_builder.as_(i32(4), lo("own_tok"))),
        ),
        builder.call(lof("held_param", "destroy"), builder.use("pf")),
        check(builder.equal(drops(), builder.number(1))),
        builder.call(
            lof("held_param", "init"),
            builder.tuple(builder.use("pf"), builder.module_builder.as_(i32(4), lo("own_tok"))),
        ),
        builder.let("psteps", i32(0)),
        drive("held_param", builder.use("pf"), "psteps"),
        check(builder.equal(drops(), builder.number(2))),
    ]
    inplace_checks = [
        # inplace(3) = count(3) + count(4) = 9, suspending once per inner step: 7 times.
        builder.let("ipf", builder.call(lo("inplace_frame"), builder.tuple())),
        builder.let("ipsteps", i32(0)),
        builder.call(lof("inplace", "init"), builder.tuple(builder.use("ipf"), i32(3))),
        drive("inplace", builder.use("ipf"), "ipsteps"),
        check(builder.equal(builder.use("ipsteps"), builder.number(7))),
        check(builder.equal(builder.call(lof("inplace", "result"), builder.use("ipf")), builder.number(9))),
        # A frame value driven from main through its address.
        builder.let("mf", builder.call(lof("count", "new"), i32(5))),
        builder.let("msteps", i32(0)),
        drive(
            "count",
            builder.call(
                lof("llvm", "addr_of"),
                builder.record(builder.entry("value", builder.use("mf")), builder.entry("to", lo("count_frame_p"))),
            ),
            "msteps",
        ),
        check(builder.equal(builder.use("msteps"), builder.number(5))),
    ]
    body = builder.sequence(
        *base_checks,
        *loop_checks,
        *throw_checks,
        *await_checks,
        *param_checks,
        *inplace_checks,
        builder.return_(builder.use("fails"))
    )
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    builder.entry("mod", builder.use("ll")),
                    builder.entry("params", builder.tuple()),
                    builder.entry("ty", builder.use("main_fn_t")),
                    builder.entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(mode, builder, builder.use("platform"), builder.use("ll")))
    return top
