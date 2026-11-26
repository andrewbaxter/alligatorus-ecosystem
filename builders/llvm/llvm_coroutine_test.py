"""llvm_coroutine_test.atz: an app checking llvm coroutines (`llvm.coroutine_function`): a coroutine summing 0..limit-1
one step per resume (its bindings live in the frame across suspends), driven to completion by `init`/`resume`/`result`
from `main`, then from another coroutine awaiting it twice through one frame (the awaiting coroutine's own frame pointer
register is live across its suspends), a coroutine suspending inside a `foreach` over `llvm.range` (the desugared loop's
cursor binding lives in the frame), and a coroutine holding an owned value (destructor.atz) destroyed mid-way (`destroy`
drops the value once; the frame is then finished, a resume returns true at once, a destroy of a finished frame does
nothing), at its start (the parameter drops), and run to completion (the value drops with the body); a coroutine holding
an owned value inside a `foreach` body destroyed there (the loop body's binding drops); a throwing coroutine
(`llvm.function_throws`) whose exception leaves through `resume` after its bindings drop, caught by `main`, and awaited
by another throwing coroutine whose exception the awaiter's `resume` raises in turn; a coroutine with an owned parameter
destroyed before its first step (the parameter drops once) and run to completion; `new` frames (places in a binding)
awaited in place through `llvm.address_of` and `init`ed again; the exit status is the number of failed checks. The
failing variants misuse a frame as a value, which its type refuses (a frame is a place, never a register): ERROR_REBIND
rebinds a frame binding (`let b = a`), ERROR_PASS passes one by value to a declared function taking the frame type,
ERROR_TEMPORARY uses a `new` temporary as a value (a part of a tuple literal); each must fail to compile.
"""

from .. import target_builder
from .app import fails_check, frame_dependency, module_function, llvm_setup
from ..root_mode import APP, IR, root_mode_finish

ERROR_REBIND = "error_rebind"
ERROR_PASS = "error_pass"
ERROR_TEMPORARY = "error_temporary"


def module(builder, mode=APP):
    top = []
    llvm_setup(builder, top)
    for name, parameter_types, result_type in [
        ("count_function_type", ["type_i32"], "type_i32"),
        ("outer_function_type", ["type_i32"], "type_i32"),
        ("sum_range_function_type", ["type_i32"], "type_i32"),
        ("held_function_type", ["type_i32"], "type_i32"),
        ("held_loop_function_type", ["type_i32"], "type_i32"),
        ("main_function_type", [], "type_i32"),
    ]:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "function"),
                    builder.record(
                        builder.entry(
                            "parameters",
                            builder.tuple(*[builder.use(parameter_name) for parameter_name in parameter_types]),
                        ),
                        builder.entry("return_type", builder.use(result_type)),
                    ),
                ),
            )
        )

    top.append(
        builder.let(
            "thrower_function_type",
            builder.call(
                builder.field(builder.use("llvm"), "function_throws"),
                builder.record(
                    builder.entry("parameters", builder.tuple(builder.use("type_i32"))),
                    builder.entry("return_type", builder.use("type_i32")),
                    builder.entry("throws", builder.use("type_i32")),
                ),
            ),
        )
    )

    def lower_use(name):
        return builder.lower(builder.use(name))

    def lower_field(base, name):
        return builder.lower(builder.field(builder.use(base), name))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), lower_use("type_i32"))

    def suspend():
        return builder.call(lower_field("llvm", "suspend"), builder.tuple())

    def loop(label, *statements):
        return builder.module_builder.labeled(label, builder.module_builder.loop(builder.sequence(*statements)))

    def coroutine(name, parameter, function_type, body_):
        return module_function(
            builder, "llvm", "llvm_module", name, [parameter], function_type, body_, kind="coroutine_function"
        )

    def frame(coroutine):
        return frame_dependency(builder, coroutine)

    def try_(body_, name, exception_type, catch_body):
        return builder.module_builder.try_catch_finally(body_, (name, exception_type, catch_body), None)

    def valued(label, *statements):
        """A block running `statements` but the last, which it yields."""
        return builder.module_builder.labeled(
            label, builder.sequence(*statements[:-1], builder.module_builder.return_to(label, statements[-1]))
        )

    # count(limit): total = 0 + 1 + ... + (limit - 1), suspending after each addition.
    limit = builder.use("limit")
    top.append(
        coroutine(
            "count",
            "limit",
            "count_function_type",
            builder.sequence(
                builder.let("total", i32(0)),
                builder.let("i", i32(0)),
                loop(
                    "steps",
                    builder.if_only(
                        builder.equal(builder.use("i"), limit), builder.module_builder.return_label("steps")
                    ),
                    builder.module_builder.set(
                        builder.use("total"),
                        builder.module_builder.operator_add(builder.use("total"), builder.use("i")),
                    ),
                    suspend(),
                    builder.module_builder.set(
                        builder.use("i"), builder.module_builder.operator_add(builder.use("i"), builder.number(1))
                    ),
                ),
                builder.return_(builder.use("total")),
            ),
        )
    )
    top.append(
        builder.let(
            "count_frame",
            builder.call(
                builder.field(builder.use("llvm"), "allocation_dependency"),
                builder.record(
                    builder.entry("name", builder.string("count_frame")),
                    builder.entry("type", builder.field(builder.use("count"), "frame_type")),
                ),
            ),
        )
    )

    def count_init(frame, argument):
        return builder.call(lower_field("count", "init"), builder.tuple(frame, argument))

    # outer(limit): count(limit) then count(limit + 1), awaited through the one count frame; their sum.
    top.append(
        coroutine(
            "outer",
            "limit",
            "outer_function_type",
            builder.sequence(
                builder.let("frame_pointer", builder.call(lower_use("count_frame"), builder.tuple())),
                count_init(builder.use("frame_pointer"), limit),
                builder.let("first_sum", builder.call(lower_field("count", "await"), builder.use("frame_pointer"))),
                count_init(builder.use("frame_pointer"), builder.module_builder.operator_add(limit, builder.number(1))),
                builder.let("second_sum", builder.call(lower_field("count", "await"), builder.use("frame_pointer"))),
                builder.return_(
                    builder.module_builder.operator_add(builder.use("first_sum"), builder.use("second_sum"))
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "outer_frame",
            builder.call(
                builder.field(builder.use("llvm"), "allocation_dependency"),
                builder.record(
                    builder.entry("name", builder.string("outer_frame")),
                    builder.entry("type", builder.field(builder.use("outer"), "frame_type")),
                ),
            ),
        )
    )

    # sum_range(limit): the sum of 0..limit-1 iterated with foreach over range, suspending once per element.
    top.append(builder.let("range_i32", builder.call_method(builder.use("llvm"), "range", builder.use("type_i32"))))
    top.append(
        coroutine(
            "sum_range",
            "limit",
            "sum_range_function_type",
            builder.sequence(
                builder.let("total", i32(0)),
                builder.foreach(
                    builder.call(lower_use("range_i32"), limit),
                    "i",
                    builder.sequence(
                        builder.module_builder.set(
                            builder.use("total"),
                            builder.module_builder.operator_add(builder.use("total"), builder.use("i")),
                        ),
                        suspend(),
                    ),
                ),
                builder.return_(builder.use("total")),
            ),
        )
    )
    top.append(
        builder.let(
            "sum_range_frame",
            builder.call(
                builder.field(builder.use("llvm"), "allocation_dependency"),
                builder.record(
                    builder.entry("name", builder.string("sum_range_frame")),
                    builder.entry("type", builder.field(builder.use("sum_range"), "frame_type")),
                ),
            ),
        )
    )

    # held(limit): an owned i32 token whose destroy counts into `drops`, held across limit suspends; limit once done.
    top.append(
        builder.let(
            "drops",
            builder.call(
                builder.field(builder.use("llvm"), "allocation_dependency"),
                builder.record(
                    builder.entry("name", builder.string("drops")), builder.entry("type", builder.use("type_i32"))
                ),
            ),
        )
    )

    def drops():
        return target_builder.pointer_at(builder, builder.call(lower_use("drops"), builder.tuple()), builder.number(0))

    top.append(builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")))
    top.append(
        builder.let(
            "token_types",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("type_i32")),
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
    top.append(builder.let("own_token", builder.field(builder.use("token_types"), "own")))
    top.append(
        coroutine(
            "held",
            "limit",
            "held_function_type",
            builder.sequence(
                builder.let("token", builder.module_builder.as_(limit, lower_use("own_token"))),
                builder.let("i", i32(0)),
                loop(
                    "hold",
                    builder.if_only(
                        builder.equal(builder.use("i"), limit), builder.module_builder.return_label("hold")
                    ),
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
                builder.field(builder.use("llvm"), "allocation_dependency"),
                builder.record(
                    builder.entry("name", builder.string("held_frame")),
                    builder.entry("type", builder.field(builder.use("held"), "frame_type")),
                ),
            ),
        )
    )

    # held_loop(limit): a token per round of a foreach over range(limit), suspending while it is held; limit once done.
    top.append(
        coroutine(
            "held_loop",
            "limit",
            "held_loop_function_type",
            builder.sequence(
                builder.foreach(
                    builder.call(lower_use("range_i32"), limit),
                    "i",
                    builder.sequence(
                        builder.let("token", builder.module_builder.as_(builder.use("i"), lower_use("own_token"))),
                        suspend(),
                    ),
                ),
                builder.return_(limit),
            ),
        )
    )
    top.append(frame("held_loop"))
    # held_param(token): an owned parameter (the start's drop glue drops it), held across one suspend.
    top.append(
        builder.let(
            "held_param_function_type",
            builder.call(
                builder.field(builder.use("llvm"), "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple(builder.field(builder.use("token_types"), "type"))),
                    builder.entry("return_type", builder.use("type_i32")),
                ),
            ),
        )
    )
    top.append(
        coroutine(
            "held_param", "token", "held_param_function_type", builder.sequence(suspend(), builder.return_(i32(1)))
        )
    )
    top.append(frame("held_param"))
    # thrower(limit): holds a token, suspends once, then throws limit when limit is over 2, else limit.
    top.append(
        coroutine(
            "thrower",
            "limit",
            "thrower_function_type",
            builder.sequence(
                builder.let("token", builder.module_builder.as_(limit, lower_use("own_token"))),
                suspend(),
                builder.if_only(
                    builder.module_builder.operator_gt(limit, builder.number(2)),
                    builder.call(lower_field("llvm", "throw"), limit),
                ),
                builder.return_(limit),
            ),
        )
    )
    top.append(frame("thrower"))
    # awaiter(limit): thrower(limit) awaited through its frame; its exception is the awaiter's.
    top.append(
        coroutine(
            "awaiter",
            "limit",
            "thrower_function_type",
            builder.sequence(
                builder.let("frame_pointer", builder.call(lower_use("thrower_frame"), builder.tuple())),
                builder.call(lower_field("thrower", "init"), builder.tuple(builder.use("frame_pointer"), limit)),
                builder.return_(
                    builder.module_builder.operator_add(
                        builder.call(lower_field("thrower", "await"), builder.use("frame_pointer")), builder.number(1)
                    )
                ),
            ),
        )
    )
    top.append(frame("awaiter"))
    # inplace(limit): count(limit) made in a binding (`new`: a place, never a value), awaited where it lives (in
    # inplace's own frame, since its address escapes), then `init`ed again there and awaited again: count(limit) +
    # count(limit + 1).
    top.append(
        builder.let(
            "count_frame_pointer",
            builder.call(
                builder.field(builder.use("llvm"), "pointer"), builder.field(builder.use("count"), "frame_type")
            ),
        )
    )

    def address_of(name):
        return builder.call(
            lower_field("llvm", "address_of"),
            builder.record(
                builder.entry("value", builder.use(name)), builder.entry("to", lower_use("count_frame_pointer"))
            ),
        )

    top.append(
        coroutine(
            "inplace",
            "limit",
            "outer_function_type",
            builder.sequence(
                builder.let("count_frame_value", builder.call(lower_field("count", "new"), limit)),
                builder.let("first_sum", builder.call(lower_field("count", "await"), address_of("count_frame_value"))),
                builder.call(
                    lower_field("count", "init"),
                    builder.tuple(
                        address_of("count_frame_value"), builder.module_builder.operator_add(limit, builder.number(1))
                    ),
                ),
                builder.let("second_sum", builder.call(lower_field("count", "await"), address_of("count_frame_value"))),
                builder.return_(
                    builder.module_builder.operator_add(builder.use("first_sum"), builder.use("second_sum"))
                ),
            ),
        )
    )
    top.append(frame("inplace"))
    check = fails_check(builder)

    def drive(coroutine, frame, steps_name):
        """Resumes the coroutine `coroutine` at `frame` to completion, counting its suspends in `steps_name`."""
        return loop(
            "drive_" + coroutine,
            builder.if_only(
                builder.call(lower_field(coroutine, "resume"), frame),
                builder.module_builder.return_label("drive_" + coroutine),
            ),
            builder.module_builder.set(
                builder.use(steps_name), builder.module_builder.operator_add(builder.use(steps_name), builder.number(1))
            ),
        )

    base_checks = [
        builder.let("fails", i32(0)),
        builder.let("count_frame_value", builder.call(lower_use("count_frame"), builder.tuple())),
        builder.let("steps", i32(0)),
        count_init(builder.use("count_frame_value"), i32(5)),
        drive("count", builder.use("count_frame_value"), "steps"),
        check(builder.equal(builder.use("steps"), builder.number(5))),
        check(
            builder.equal(
                builder.call(lower_field("count", "result"), builder.use("count_frame_value")), builder.number(10)
            )
        ),
        # A second run through the same frame starts over.
        builder.module_builder.set(builder.use("steps"), i32(0)),
        count_init(builder.use("count_frame_value"), i32(2)),
        drive("count", builder.use("count_frame_value"), "steps"),
        check(builder.equal(builder.use("steps"), builder.number(2))),
        check(
            builder.equal(
                builder.call(lower_field("count", "result"), builder.use("count_frame_value")), builder.number(1)
            )
        ),
        # outer(3) = count(3) + count(4) = 3 + 6, suspending once per inner step: 7 times.
        builder.let("outer_frame_value", builder.call(lower_use("outer_frame"), builder.tuple())),
        builder.let("outer_steps", i32(0)),
        builder.call(lower_field("outer", "init"), builder.tuple(builder.use("outer_frame_value"), i32(3))),
        drive("outer", builder.use("outer_frame_value"), "outer_steps"),
        check(builder.equal(builder.use("outer_steps"), builder.number(7))),
        check(
            builder.equal(
                builder.call(lower_field("outer", "result"), builder.use("outer_frame_value")), builder.number(9)
            )
        ),
        # sum_range(6) = 15, suspending once per element: 6 times.
        builder.let("sum_range_frame_value", builder.call(lower_use("sum_range_frame"), builder.tuple())),
        builder.let("sum_range_steps", i32(0)),
        builder.call(lower_field("sum_range", "init"), builder.tuple(builder.use("sum_range_frame_value"), i32(6))),
        drive("sum_range", builder.use("sum_range_frame_value"), "sum_range_steps"),
        check(builder.equal(builder.use("sum_range_steps"), builder.number(6))),
        check(
            builder.equal(
                builder.call(lower_field("sum_range", "result"), builder.use("sum_range_frame_value")),
                builder.number(15),
            )
        ),
        # held(3) destroyed after two steps: the token drops once; the frame is complete.
        builder.module_builder.set(drops(), i32(0)),
        builder.let("held_frame_value", builder.call(lower_use("held_frame"), builder.tuple())),
        builder.call(lower_field("held", "init"), builder.tuple(builder.use("held_frame_value"), i32(3))),
        check(builder.not_(builder.call(lower_field("held", "resume"), builder.use("held_frame_value")))),
        check(builder.not_(builder.call(lower_field("held", "resume"), builder.use("held_frame_value")))),
        check(builder.equal(drops(), builder.number(0))),
        builder.call(lower_field("held", "destroy"), builder.use("held_frame_value")),
        check(builder.equal(drops(), builder.number(1))),
        check(builder.call(lower_field("held", "resume"), builder.use("held_frame_value"))),
        builder.call(lower_field("held", "destroy"), builder.use("held_frame_value")),
        check(builder.equal(drops(), builder.number(1))),
        # Destroyed before its first step: nothing owned yet.
        builder.call(lower_field("held", "init"), builder.tuple(builder.use("held_frame_value"), i32(1))),
        builder.call(lower_field("held", "destroy"), builder.use("held_frame_value")),
        check(builder.equal(drops(), builder.number(1))),
        # Run to completion: the token drops with the body.
        builder.let("held_steps", i32(0)),
        builder.call(lower_field("held", "init"), builder.tuple(builder.use("held_frame_value"), i32(2))),
        drive("held", builder.use("held_frame_value"), "held_steps"),
        check(builder.equal(builder.use("held_steps"), builder.number(2))),
        check(
            builder.equal(
                builder.call(lower_field("held", "result"), builder.use("held_frame_value")), builder.number(2)
            )
        ),
        check(builder.equal(drops(), builder.number(2))),
    ]
    loop_checks = [
        # held_loop(3) destroyed inside its second round: that round's token drops (the first's dropped with its
        # round); the frame is finished.
        builder.module_builder.set(drops(), i32(0)),
        builder.let("held_loop_frame_value", builder.call(lower_use("held_loop_frame"), builder.tuple())),
        builder.call(lower_field("held_loop", "init"), builder.tuple(builder.use("held_loop_frame_value"), i32(3))),
        check(builder.not_(builder.call(lower_field("held_loop", "resume"), builder.use("held_loop_frame_value")))),
        check(builder.not_(builder.call(lower_field("held_loop", "resume"), builder.use("held_loop_frame_value")))),
        check(builder.equal(drops(), builder.number(1))),
        builder.call(lower_field("held_loop", "destroy"), builder.use("held_loop_frame_value")),
        check(builder.equal(drops(), builder.number(2))),
        check(builder.call(lower_field("held_loop", "resume"), builder.use("held_loop_frame_value"))),
    ]
    throw_checks = [
        # thrower(5): its second resume throws 5 after its token drops; the frame is finished.
        builder.module_builder.set(drops(), i32(0)),
        builder.let("thrower_frame_value", builder.call(lower_use("thrower_frame"), builder.tuple())),
        builder.call(lower_field("thrower", "init"), builder.tuple(builder.use("thrower_frame_value"), i32(5))),
        builder.let("caught", i32(0)),
        try_(
            builder.sequence(
                check(builder.not_(builder.call(lower_field("thrower", "resume"), builder.use("thrower_frame_value")))),
                builder.let(
                    "second_result", builder.call(lower_field("thrower", "resume"), builder.use("thrower_frame_value"))
                ),
                builder.module_builder.set(builder.use("caught"), i32(-1)),
            ),
            "error",
            lower_use("type_i32"),
            builder.module_builder.set(builder.use("caught"), builder.use("error")),
        ),
        check(builder.equal(builder.use("caught"), builder.number(5))),
        check(builder.equal(drops(), builder.number(1))),
        builder.let("resume_finished", i32(0)),
        try_(
            builder.sequence(
                builder.if_only(
                    builder.call(lower_field("thrower", "resume"), builder.use("thrower_frame_value")),
                    builder.module_builder.set(builder.use("resume_finished"), i32(1)),
                )
            ),
            "error",
            lower_use("type_i32"),
            builder.module_builder.set(builder.use("resume_finished"), i32(-1)),
        ),
        check(builder.equal(builder.use("resume_finished"), builder.number(1))),
        # thrower(2) completes with 2 (the token drops with the body).
        builder.call(lower_field("thrower", "init"), builder.tuple(builder.use("thrower_frame_value"), i32(2))),
        builder.let(
            "thrower_two_result",
            try_(
                valued(
                    "thrower_two_block",
                    builder.let("thrower_steps", i32(0)),
                    drive("thrower", builder.use("thrower_frame_value"), "thrower_steps"),
                    builder.call(lower_field("thrower", "result"), builder.use("thrower_frame_value")),
                ),
                "error",
                lower_use("type_i32"),
                i32(-1),
            ),
        ),
        check(builder.equal(builder.use("thrower_two_result"), builder.number(2))),
        check(builder.equal(drops(), builder.number(2))),
    ]
    await_checks = [
        # awaiter(7): the awaited thrower's exception leaves through the awaiter's resume (its own bindings
        # dropped); awaiter(1) yields thrower(1) + 1.
        builder.let("awaiter_frame_value", builder.call(lower_use("awaiter_frame"), builder.tuple())),
        builder.call(lower_field("awaiter", "init"), builder.tuple(builder.use("awaiter_frame_value"), i32(7))),
        builder.let(
            "awaiter_seven_result",
            try_(
                valued(
                    "awaiter_seven_block",
                    builder.let("awaiter_steps", i32(0)),
                    drive("awaiter", builder.use("awaiter_frame_value"), "awaiter_steps"),
                    i32(-1),
                ),
                "error",
                lower_use("type_i32"),
                builder.use("error"),
            ),
        ),
        check(builder.equal(builder.use("awaiter_seven_result"), builder.number(7))),
        builder.let("awaiter_resume_finished", i32(0)),
        try_(
            builder.sequence(
                builder.if_only(
                    builder.call(lower_field("awaiter", "resume"), builder.use("awaiter_frame_value")),
                    builder.module_builder.set(builder.use("awaiter_resume_finished"), i32(1)),
                )
            ),
            "error",
            lower_use("type_i32"),
            builder.module_builder.set(builder.use("awaiter_resume_finished"), i32(-1)),
        ),
        check(builder.equal(builder.use("awaiter_resume_finished"), builder.number(1))),
        builder.call(lower_field("awaiter", "init"), builder.tuple(builder.use("awaiter_frame_value"), i32(1))),
        builder.let(
            "awaiter_one_result",
            try_(
                valued(
                    "awaiter_one_block",
                    builder.let("awaiter_second_steps", i32(0)),
                    drive("awaiter", builder.use("awaiter_frame_value"), "awaiter_second_steps"),
                    builder.call(lower_field("awaiter", "result"), builder.use("awaiter_frame_value")),
                ),
                "error",
                lower_use("type_i32"),
                i32(-1),
            ),
        ),
        check(builder.equal(builder.use("awaiter_one_result"), builder.number(2))),
    ]
    parameter_checks = [
        # held_param destroyed before its first step: the owned parameter drops once (the start's glue); run to
        # completion it drops with the body.
        builder.module_builder.set(drops(), i32(0)),
        builder.let("held_param_frame_value", builder.call(lower_use("held_param_frame"), builder.tuple())),
        builder.call(
            lower_field("held_param", "init"),
            builder.tuple(
                builder.use("held_param_frame_value"), builder.module_builder.as_(i32(4), lower_use("own_token"))
            ),
        ),
        builder.call(lower_field("held_param", "destroy"), builder.use("held_param_frame_value")),
        check(builder.equal(drops(), builder.number(1))),
        builder.call(
            lower_field("held_param", "init"),
            builder.tuple(
                builder.use("held_param_frame_value"), builder.module_builder.as_(i32(4), lower_use("own_token"))
            ),
        ),
        builder.let("held_param_steps", i32(0)),
        drive("held_param", builder.use("held_param_frame_value"), "held_param_steps"),
        check(builder.equal(drops(), builder.number(2))),
    ]
    inplace_checks = [
        # inplace(3) = count(3) + count(4) = 9, suspending once per inner step: 7 times.
        builder.let("inplace_frame_value", builder.call(lower_use("inplace_frame"), builder.tuple())),
        builder.let("inplace_steps", i32(0)),
        builder.call(lower_field("inplace", "init"), builder.tuple(builder.use("inplace_frame_value"), i32(3))),
        drive("inplace", builder.use("inplace_frame_value"), "inplace_steps"),
        check(builder.equal(builder.use("inplace_steps"), builder.number(7))),
        check(
            builder.equal(
                builder.call(lower_field("inplace", "result"), builder.use("inplace_frame_value")), builder.number(9)
            )
        ),
        # A frame made in a binding of main's, driven through its address.
        builder.let("moved_frame_value", builder.call(lower_field("count", "new"), i32(5))),
        builder.let("moved_steps", i32(0)),
        drive(
            "count",
            builder.call(
                lower_field("llvm", "address_of"),
                builder.record(
                    builder.entry("value", builder.use("moved_frame_value")),
                    builder.entry("to", lower_use("count_frame_pointer")),
                ),
            ),
            "moved_steps",
        ),
        check(builder.equal(builder.use("moved_steps"), builder.number(5))),
    ]
    if mode == ERROR_REBIND:
        inplace_checks.append(builder.let("moved_frame_rebound", builder.use("moved_frame_value")))
    if mode == ERROR_PASS:
        top.append(
            builder.let(
                "take_frame_function_type",
                builder.call(
                    builder.field(builder.use("llvm"), "function"),
                    builder.record(
                        builder.entry("parameters", builder.tuple(builder.field(builder.use("count"), "frame_type"))),
                        builder.entry("return_type", builder.use("type_i32")),
                    ),
                ),
            )
        )
        top.append(
            builder.let(
                "take_frame",
                builder.call(
                    builder.field(builder.use("llvm"), "function_declare"),
                    builder.record(
                        builder.entry("name", builder.string("take_frame")),
                        builder.entry("parameters", builder.tuple(builder.string("frame_pointer"))),
                        builder.entry("type", builder.use("take_frame_function_type")),
                    ),
                ),
            )
        )
        inplace_checks.append(
            check(
                builder.equal(
                    builder.call(lower_use("take_frame"), builder.use("moved_frame_value")), builder.number(0)
                )
            )
        )
    if mode == ERROR_TEMPORARY:
        inplace_checks.append(
            builder.let("frame_tuple", builder.tuple(builder.call(lower_field("count", "new"), i32(1)), i32(2)))
        )
    body = builder.sequence(
        *base_checks,
        *loop_checks,
        *throw_checks,
        *await_checks,
        *parameter_checks,
        *inplace_checks,
        builder.return_(builder.use("fails"))
    )
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    builder.entry("module", builder.use("llvm_module")),
                    builder.entry("parameters", builder.tuple()),
                    builder.entry("type", builder.use("main_function_type")),
                    builder.entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(
        root_mode_finish(IR if mode == IR else APP, builder, builder.use("platform"), builder.use("llvm_module"))
    )
    return top
