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

from ..eco_mb import entry
from ..memory import destructor
from .app import fails_check, frame_dep, func, llvm_setup, main_func
from ..target_mb import library_coroutine_dependency
from ..root_mode import APP, root_mode_finish

LIBRARY = "llvm-coro-dep-lib.atz"
LIBRARY_PART = "lib"
APP_PART = "app"


def _function_type(builder, llvm, parameter_types, result_type, throws=None):
    if throws is None:
        return builder.call(
            builder.field(llvm, "fn"),
            builder.record(entry("params", builder.tuple(*parameter_types)), entry("ret", result_type)),
        )
    return builder.call(
        builder.field(llvm, "fn_throws"),
        builder.record(
            entry("params", builder.tuple(*parameter_types)), entry("ret", result_type), entry("throws", throws)
        ),
    )


def _library(builder):
    top = []
    top.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    top.append(builder.let("t_i32", builder.field(builder.use("llvm"), "i32")))
    top.append(builder.let("t_pi32", builder.call(builder.field(builder.use("llvm"), "ptr"), builder.use("t_i32"))))
    top.append(
        builder.let(
            "drops",
            builder.call(
                builder.field(builder.use("llvm"), "alloc_dep"),
                builder.record(entry("name", builder.string("drops")), entry("ty", builder.use("t_i32"))),
            ),
        )
    )

    def lower_use(name):
        return builder.lower(builder.use(name))

    def lower_field(base, name):
        return builder.lower(builder.field(builder.use(base), name))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), lower_use("t_i32"))

    def suspend():
        return builder.call(lower_field("llvm", "suspend"), builder.tuple())

    def drops_cell():
        return builder.call(builder.field(builder.call(lower_use("drops"), builder.tuple()), "at"), builder.number(0))

    # the token: an i32 whose drop counts
    top.append(
        builder.let(
            "tok_r",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    entry("under", builder.use("t_i32")),
                    entry(
                        "destroy",
                        builder.stage(
                            builder.module_builder.set(
                                drops_cell(), builder.module_builder.operator_add(drops_cell(), builder.number(1))
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("own_tok", builder.field(builder.use("tok_r"), "own")))
    top.append(
        builder.let(
            "i32_fn_t", _function_type(builder, builder.use("llvm"), [builder.use("t_i32")], builder.use("t_i32"))
        )
    )
    top.append(
        builder.let(
            "thrower_fn_t",
            _function_type(
                builder, builder.use("llvm"), [builder.use("t_i32")], builder.use("t_i32"), builder.use("t_i32")
            ),
        )
    )

    def coroutine(name, function_type, body_):
        library_coroutine_dependency(builder, top, "llvm", name, ["n"], builder.use(function_type), body_)

    limit = builder.use("n")
    coroutine(
        "count",
        "i32_fn_t",
        builder.sequence(
            builder.let("acc", i32(0)),
            builder.let("i", i32(0)),
            builder.module_builder.labeled(
                "steps",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.equal(builder.use("i"), limit), builder.module_builder.return_label("steps")
                        ),
                        builder.module_builder.set(
                            builder.use("acc"),
                            builder.module_builder.operator_add(builder.use("acc"), builder.use("i")),
                        ),
                        suspend(),
                        builder.module_builder.set(
                            builder.use("i"), builder.module_builder.operator_add(builder.use("i"), builder.number(1))
                        ),
                    )
                ),
            ),
            builder.return_(builder.use("acc")),
        ),
    )
    coroutine(
        "held",
        "i32_fn_t",
        builder.sequence(
            builder.let("tok", builder.module_builder.as_(limit, lower_use("own_tok"))),
            builder.let("i", i32(0)),
            builder.module_builder.labeled(
                "holds",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.equal(builder.use("i"), limit), builder.module_builder.return_label("holds")
                        ),
                        suspend(),
                        builder.module_builder.set(
                            builder.use("i"), builder.module_builder.operator_add(builder.use("i"), builder.number(1))
                        ),
                    )
                ),
            ),
            builder.return_(limit),
        ),
    )
    coroutine(
        "thrower",
        "thrower_fn_t",
        builder.sequence(
            suspend(),
            builder.if_only(
                builder.module_builder.operator_gt(limit, builder.number(2)),
                builder.call(lower_field("llvm", "throw"), limit),
            ),
            builder.return_(limit),
        ),
    )
    top.append(
        builder.return_(
            builder.record(
                entry("count", builder.use("count")),
                entry("held", builder.use("held")),
                entry("thrower", builder.use("thrower")),
                entry("drops", builder.use("drops")),
                entry("own_tok", builder.use("own_tok")),
                entry(
                    "resume_fn_t",
                    _function_type(
                        builder,
                        builder.use("llvm"),
                        [
                            builder.call(
                                builder.field(builder.use("llvm"), "ptr"),
                                builder.field(builder.use("count"), "frame_t"),
                            )
                        ],
                        builder.field(builder.use("llvm"), "i1"),
                    ),
                ),
            )
        )
    )
    return top


def _app(builder):
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("lib", builder.import_local("lib", LIBRARY)))
    for name in ["count", "held", "thrower", "drops", "own_tok", "resume_fn_t"]:
        top.append(builder.let(name, builder.field(builder.use("lib"), name)))
    top.append(
        builder.let(
            "t_pv", builder.call(builder.field(builder.use("llvm"), "ptr"), builder.field(builder.use("llvm"), "void"))
        )
    )
    top.append(
        builder.let(
            "count_frame_p",
            builder.call(builder.field(builder.use("llvm"), "ptr"), builder.field(builder.use("count"), "frame_t")),
        )
    )
    top.append(
        builder.let(
            "outer_fn_t", _function_type(builder, builder.use("llvm"), [builder.use("t_i32")], builder.use("t_i32"))
        )
    )
    top.append(
        builder.let(
            "pair_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(entry("a", builder.use("t_i32")), entry("b", builder.use("t_i32"))),
            ),
        )
    )
    top.append(
        builder.let(
            "pair_fn_t", _function_type(builder, builder.use("llvm"), [builder.use("pair_t")], builder.use("t_i32"))
        )
    )
    top.append(builder.let("main_fn_t", _function_type(builder, builder.use("llvm"), [], builder.use("t_i32"))))

    def lower_use(name):
        return builder.lower(builder.use(name))

    def lower_field(base, name):
        return builder.lower(builder.field(builder.use(base), name))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), lower_use("t_i32"))

    def address_of(name):
        return builder.call(
            lower_field("llvm", "addr_of"),
            builder.record(entry("value", builder.use(name)), entry("to", lower_use("count_frame_p"))),
        )

    def drops():
        return builder.call(builder.field(builder.call(lower_use("drops"), builder.tuple()), "at"), builder.number(0))

    def resume_function():
        """The `resume` pointer `rp` as a callable function (a function value binds to nothing: called where made)."""
        return builder.call(
            lower_field("llvm", "ptr_to_fn"),
            builder.record(entry("value", builder.use("rp")), entry("to", lower_use("resume_fn_t"))),
        )

    def drive(coroutine, frame, steps_var):
        label = "drive_" + coroutine
        return builder.module_builder.labeled(
            label,
            builder.module_builder.loop(
                builder.sequence(
                    builder.if_only(
                        builder.call(lower_field(coroutine, "resume"), frame),
                        builder.module_builder.return_label(label),
                    ),
                    builder.module_builder.set(
                        builder.use(steps_var),
                        builder.module_builder.operator_add(builder.use(steps_var), builder.number(1)),
                    ),
                )
            ),
        )

    # outer(n): count(n) + count(n + 1), each a `new` frame awaited in place.
    limit = builder.use("n")
    top.append(
        func(
            builder,
            "llvm",
            "ll",
            "outer",
            ["n"],
            "outer_fn_t",
            builder.sequence(
                builder.let("cf", builder.call(lower_field("count", "new"), limit)),
                builder.let("a", builder.call(lower_field("count", "await"), address_of("cf"))),
                builder.module_builder.set(
                    builder.use("cf"),
                    builder.call(
                        lower_field("count", "new"), builder.module_builder.operator_add(limit, builder.number(1))
                    ),
                ),
                builder.let("b", builder.call(lower_field("count", "await"), address_of("cf"))),
                builder.return_(builder.module_builder.operator_add(builder.use("a"), builder.use("b"))),
            ),
            kind="coro_fn",
        )
    )
    # pairsum(pr): a record parameter's fields read after a suspension (their places are the resume's own)
    top.append(
        func(
            builder,
            "llvm",
            "ll",
            "pairsum",
            ["pr"],
            "pair_fn_t",
            builder.sequence(
                builder.call(lower_field("llvm", "suspend"), builder.tuple()),
                builder.return_(
                    builder.module_builder.operator_add(
                        builder.field(builder.use("pr"), "a"), builder.field(builder.use("pr"), "b")
                    )
                ),
            ),
            kind="coro_fn",
        )
    )
    for coroutine in ["count", "held", "thrower", "outer", "pairsum"]:
        top.append(frame_dep(builder, coroutine))
    check = fails_check(builder)
    checks = [
        builder.let("fails", i32(0)),
        # count(5) driven from main: 5 suspends, 10.
        builder.let("cf", builder.call(lower_use("count_frame"), builder.tuple())),
        builder.let("steps", i32(0)),
        builder.call(lower_field("count", "init"), builder.tuple(builder.use("cf"), i32(5))),
        drive("count", builder.use("cf"), "steps"),
        check(builder.equal(builder.use("steps"), builder.number(5))),
        check(builder.equal(builder.call(lower_field("count", "result"), builder.use("cf")), builder.number(10))),
        # resume through a function pointer, as an executor keeps it: count(2) steps twice.
        builder.let(
            "rp",
            builder.call(
                lower_field("llvm", "fn_to_ptr"),
                builder.record(entry("value", lower_field("count", "resume")), entry("to", lower_use("t_pv"))),
            ),
        ),
        builder.call(lower_field("count", "init"), builder.tuple(builder.use("cf"), i32(2))),
        check(builder.not_(builder.call(resume_function(), builder.use("cf")))),
        check(builder.not_(builder.call(resume_function(), builder.use("cf")))),
        check(builder.call(resume_function(), builder.use("cf"))),
        check(builder.equal(builder.call(lower_field("count", "result"), builder.use("cf")), builder.number(1))),
        # outer(3) = 3 + 6, suspending 7 times.
        builder.let("of", builder.call(lower_use("outer_frame"), builder.tuple())),
        builder.let("osteps", i32(0)),
        builder.call(lower_field("outer", "init"), builder.tuple(builder.use("of"), i32(3))),
        drive("outer", builder.use("of"), "osteps"),
        check(builder.equal(builder.use("osteps"), builder.number(7))),
        check(builder.equal(builder.call(lower_field("outer", "result"), builder.use("of")), builder.number(9))),
        # held(3) destroyed after two steps: the token drops once; the frame is finished.
        builder.let("hf", builder.call(lower_use("held_frame"), builder.tuple())),
        builder.call(lower_field("held", "init"), builder.tuple(builder.use("hf"), i32(3))),
        check(builder.not_(builder.call(lower_field("held", "resume"), builder.use("hf")))),
        check(builder.not_(builder.call(lower_field("held", "resume"), builder.use("hf")))),
        check(builder.equal(drops(), builder.number(0))),
        builder.call(lower_field("held", "destroy"), builder.use("hf")),
        check(builder.equal(drops(), builder.number(1))),
        check(builder.call(lower_field("held", "resume"), builder.use("hf"))),
        # held(2) run to completion: the token drops with the body.
        builder.let("hsteps", i32(0)),
        builder.call(lower_field("held", "init"), builder.tuple(builder.use("hf"), i32(2))),
        drive("held", builder.use("hf"), "hsteps"),
        check(builder.equal(builder.use("hsteps"), builder.number(2))),
        check(builder.equal(drops(), builder.number(2))),
        # thrower(5) throws 5 out of its second resume; thrower(1) yields 1.
        builder.let("tf", builder.call(lower_use("thrower_frame"), builder.tuple())),
        builder.call(lower_field("thrower", "init"), builder.tuple(builder.use("tf"), i32(5))),
        builder.let("caught", i32(0)),
        builder.module_builder.try_catch_finally(
            builder.sequence(
                check(builder.not_(builder.call(lower_field("thrower", "resume"), builder.use("tf")))),
                builder.call(lower_field("thrower", "resume"), builder.use("tf")),
                builder.module_builder.set(builder.use("caught"), i32(-1)),
            ),
            ("err", lower_use("t_i32"), builder.module_builder.set(builder.use("caught"), builder.use("err"))),
            None,
        ),
        check(builder.equal(builder.use("caught"), builder.number(5))),
        builder.call(lower_field("thrower", "init"), builder.tuple(builder.use("tf"), i32(1))),
        builder.let("tsteps", i32(0)),
        builder.module_builder.try_catch_finally(
            drive("thrower", builder.use("tf"), "tsteps"),
            ("err2", lower_use("t_i32"), check(builder.boolean(False))),
            None,
        ),
        check(builder.equal(builder.use("tsteps"), builder.number(1))),
        check(builder.equal(builder.call(lower_field("thrower", "result"), builder.use("tf")), builder.number(1))),
        # pairsum({a: 2, b: 5}): one suspend, 7
        builder.let("pf", builder.call(lower_use("pairsum_frame"), builder.tuple())),
        builder.let("psteps", i32(0)),
        builder.call(
            lower_field("pairsum", "init"),
            builder.tuple(
                builder.use("pf"),
                builder.module_builder.as_(builder.record(entry("a", i32(2)), entry("b", i32(5))), lower_use("pair_t")),
            ),
        ),
        drive("pairsum", builder.use("pf"), "psteps"),
        check(builder.equal(builder.use("psteps"), builder.number(1))),
        check(builder.equal(builder.call(lower_field("pairsum", "result"), builder.use("pf")), builder.number(7))),
        builder.return_(builder.use("fails")),
    ]
    top.append(main_func(builder, "ll", "main_fn_t", builder.sequence(*checks)))
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top


def module(builder, part):
    return _library(builder) if part == LIBRARY_PART else _app(builder)
