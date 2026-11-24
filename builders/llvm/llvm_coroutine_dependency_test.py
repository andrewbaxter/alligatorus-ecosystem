"""llvm_coroutine_dependency_library.atz and llvm_coroutine_dependency_test.atz: a library defining coroutines as
dependencies (`llvm.coroutine_dependency`) and an app checking them. The library (no module of its own) yields `count`
(0 + 1 + ... + (limit - 1), suspending after each addition), `held` (holding an owned token while it suspends `limit`
times; the token's drop counts into the library's `drops` global) and `thrower` (`llvm.function_throws`: suspends once,
then throws `limit` when it is over 2) with the token type. The app drives `count` from `main` through
`init`/`resume`/`result` over a frame it allocates from the dependency's frame type, awaits it from a coroutine of its
own (`outer`: a `new` frame by value, awaited in place through `llvm.address_of`, twice), destroys `held` mid-way (the
token drops once; a finished frame resumes true at once), catches `thrower`'s exception out of `resume`, and calls
`resume` through a function pointer (`function_to_pointer` of the dependency, as an executor stores it), and drives a
coroutine of its own whose record parameter's fields are read after a suspension; the exit status is the number of
failed checks.
"""

from ..source_builder import entry
from ..memory import destructor
from .app import fails_check, frame_dependency, module_function, llvm_setup, main_function
from ..target_builder import library_coroutine_dependency
from ..root_mode import APP, root_mode_finish

LIBRARY = "llvm_coroutine_dependency_library.atz"
LIBRARY_PART = "library"
APP_PART = "app"


def _function_type(builder, llvm, parameter_types, result_type, throws=None):
    if throws is None:
        return builder.call(
            builder.field(llvm, "function"),
            builder.record(entry("parameters", builder.tuple(*parameter_types)), entry("return_type", result_type)),
        )
    return builder.call(
        builder.field(llvm, "function_throws"),
        builder.record(
            entry("parameters", builder.tuple(*parameter_types)),
            entry("return_type", result_type),
            entry("throws", throws),
        ),
    )


def _library(builder):
    top = []
    top.append(builder.let("llvm", builder.import_local("llvm", "llvm_ir_22.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    top.append(builder.let("type_i32", builder.field(builder.use("llvm"), "i32")))
    top.append(
        builder.let(
            "type_pointer_i32", builder.call(builder.field(builder.use("llvm"), "pointer"), builder.use("type_i32"))
        )
    )
    top.append(
        builder.let(
            "drops",
            builder.call(
                builder.field(builder.use("llvm"), "allocation_dependency"),
                builder.record(entry("name", builder.string("drops")), entry("type", builder.use("type_i32"))),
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

    def drops_cell():
        return builder.call(builder.field(builder.call(lower_use("drops"), builder.tuple()), "at"), builder.number(0))

    # the token: an i32 whose drop counts
    top.append(
        builder.let(
            "token_types",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    entry("under", builder.use("type_i32")),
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
    top.append(builder.let("own_token", builder.field(builder.use("token_types"), "own")))
    top.append(
        builder.let(
            "i32_function_type",
            _function_type(builder, builder.use("llvm"), [builder.use("type_i32")], builder.use("type_i32")),
        )
    )
    top.append(
        builder.let(
            "thrower_function_type",
            _function_type(
                builder,
                builder.use("llvm"),
                [builder.use("type_i32")],
                builder.use("type_i32"),
                builder.use("type_i32"),
            ),
        )
    )

    def coroutine(name, function_type, body_):
        library_coroutine_dependency(builder, top, "llvm", name, ["limit"], builder.use(function_type), body_)

    limit = builder.use("limit")
    coroutine(
        "count",
        "i32_function_type",
        builder.sequence(
            builder.let("sum", i32(0)),
            builder.let("i", i32(0)),
            builder.module_builder.labeled(
                "steps",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.equal(builder.use("i"), limit), builder.module_builder.return_label("steps")
                        ),
                        builder.module_builder.set(
                            builder.use("sum"),
                            builder.module_builder.operator_add(builder.use("sum"), builder.use("i")),
                        ),
                        suspend(),
                        builder.module_builder.set(
                            builder.use("i"), builder.module_builder.operator_add(builder.use("i"), builder.number(1))
                        ),
                    )
                ),
            ),
            builder.return_(builder.use("sum")),
        ),
    )
    coroutine(
        "held",
        "i32_function_type",
        builder.sequence(
            builder.let("token", builder.module_builder.as_(limit, lower_use("own_token"))),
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
        "thrower_function_type",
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
                entry("own_token", builder.use("own_token")),
                entry(
                    "resume_function_type",
                    _function_type(
                        builder,
                        builder.use("llvm"),
                        [
                            builder.call(
                                builder.field(builder.use("llvm"), "pointer"),
                                builder.field(builder.use("count"), "frame_type"),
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
    top.append(builder.let("library", builder.import_local("library", LIBRARY)))
    for name in ["count", "held", "thrower", "drops", "own_token", "resume_function_type"]:
        top.append(builder.let(name, builder.field(builder.use("library"), name)))
    top.append(
        builder.let(
            "type_pointer_void",
            builder.call(builder.field(builder.use("llvm"), "pointer"), builder.field(builder.use("llvm"), "void")),
        )
    )
    top.append(
        builder.let(
            "count_frame_pointer",
            builder.call(
                builder.field(builder.use("llvm"), "pointer"), builder.field(builder.use("count"), "frame_type")
            ),
        )
    )
    top.append(
        builder.let(
            "outer_function_type",
            _function_type(builder, builder.use("llvm"), [builder.use("type_i32")], builder.use("type_i32")),
        )
    )
    top.append(
        builder.let(
            "pair_type",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(entry("first", builder.use("type_i32")), entry("second", builder.use("type_i32"))),
            ),
        )
    )
    top.append(
        builder.let(
            "pair_function_type",
            _function_type(builder, builder.use("llvm"), [builder.use("pair_type")], builder.use("type_i32")),
        )
    )
    top.append(
        builder.let("main_function_type", _function_type(builder, builder.use("llvm"), [], builder.use("type_i32")))
    )

    def lower_use(name):
        return builder.lower(builder.use(name))

    def lower_field(base, name):
        return builder.lower(builder.field(builder.use(base), name))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), lower_use("type_i32"))

    def address_of(name):
        return builder.call(
            lower_field("llvm", "address_of"),
            builder.record(entry("value", builder.use(name)), entry("to", lower_use("count_frame_pointer"))),
        )

    def drops():
        return builder.call(builder.field(builder.call(lower_use("drops"), builder.tuple()), "at"), builder.number(0))

    def resume_function():
        """The `resume` pointer `resume_pointer` as a callable function (a function value binds to nothing: called where
        made)."""
        return builder.call(
            lower_field("llvm", "pointer_to_function"),
            builder.record(
                entry("value", builder.use("resume_pointer")), entry("to", lower_use("resume_function_type"))
            ),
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

    # outer(limit): count(limit) + count(limit + 1), each a `new` frame awaited in place.
    limit = builder.use("limit")
    top.append(
        module_function(
            builder,
            "llvm",
            "llvm_module",
            "outer",
            ["limit"],
            "outer_function_type",
            builder.sequence(
                builder.let("count_frame_value", builder.call(lower_field("count", "new"), limit)),
                builder.let("first_sum", builder.call(lower_field("count", "await"), address_of("count_frame_value"))),
                builder.module_builder.set(
                    builder.use("count_frame_value"),
                    builder.call(
                        lower_field("count", "new"), builder.module_builder.operator_add(limit, builder.number(1))
                    ),
                ),
                builder.let("second_sum", builder.call(lower_field("count", "await"), address_of("count_frame_value"))),
                builder.return_(
                    builder.module_builder.operator_add(builder.use("first_sum"), builder.use("second_sum"))
                ),
            ),
            kind="coroutine_function",
        )
    )
    # pair_sum(pair): a record parameter's fields read after a suspension (their places are the resume's own)
    top.append(
        module_function(
            builder,
            "llvm",
            "llvm_module",
            "pair_sum",
            ["pair"],
            "pair_function_type",
            builder.sequence(
                builder.call(lower_field("llvm", "suspend"), builder.tuple()),
                builder.return_(
                    builder.module_builder.operator_add(
                        builder.field(builder.use("pair"), "first"), builder.field(builder.use("pair"), "second")
                    )
                ),
            ),
            kind="coroutine_function",
        )
    )
    for coroutine in ["count", "held", "thrower", "outer", "pair_sum"]:
        top.append(frame_dependency(builder, coroutine))
    check = fails_check(builder)
    checks = [
        builder.let("fails", i32(0)),
        # count(5) driven from main: 5 suspends, 10.
        builder.let("count_frame_value", builder.call(lower_use("count_frame"), builder.tuple())),
        builder.let("steps", i32(0)),
        builder.call(lower_field("count", "init"), builder.tuple(builder.use("count_frame_value"), i32(5))),
        drive("count", builder.use("count_frame_value"), "steps"),
        check(builder.equal(builder.use("steps"), builder.number(5))),
        check(
            builder.equal(
                builder.call(lower_field("count", "result"), builder.use("count_frame_value")), builder.number(10)
            )
        ),
        # resume through a function pointer, as an executor keeps it: count(2) steps twice.
        builder.let(
            "resume_pointer",
            builder.call(
                lower_field("llvm", "function_to_pointer"),
                builder.record(
                    entry("value", lower_field("count", "resume")), entry("to", lower_use("type_pointer_void"))
                ),
            ),
        ),
        builder.call(lower_field("count", "init"), builder.tuple(builder.use("count_frame_value"), i32(2))),
        check(builder.not_(builder.call(resume_function(), builder.use("count_frame_value")))),
        check(builder.not_(builder.call(resume_function(), builder.use("count_frame_value")))),
        check(builder.call(resume_function(), builder.use("count_frame_value"))),
        check(
            builder.equal(
                builder.call(lower_field("count", "result"), builder.use("count_frame_value")), builder.number(1)
            )
        ),
        # outer(3) = 3 + 6, suspending 7 times.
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
        # held(3) destroyed after two steps: the token drops once; the frame is finished.
        builder.let("held_frame_value", builder.call(lower_use("held_frame"), builder.tuple())),
        builder.call(lower_field("held", "init"), builder.tuple(builder.use("held_frame_value"), i32(3))),
        check(builder.not_(builder.call(lower_field("held", "resume"), builder.use("held_frame_value")))),
        check(builder.not_(builder.call(lower_field("held", "resume"), builder.use("held_frame_value")))),
        check(builder.equal(drops(), builder.number(0))),
        builder.call(lower_field("held", "destroy"), builder.use("held_frame_value")),
        check(builder.equal(drops(), builder.number(1))),
        check(builder.call(lower_field("held", "resume"), builder.use("held_frame_value"))),
        # held(2) run to completion: the token drops with the body.
        builder.let("held_steps", i32(0)),
        builder.call(lower_field("held", "init"), builder.tuple(builder.use("held_frame_value"), i32(2))),
        drive("held", builder.use("held_frame_value"), "held_steps"),
        check(builder.equal(builder.use("held_steps"), builder.number(2))),
        check(builder.equal(drops(), builder.number(2))),
        # thrower(5) throws 5 out of its second resume; thrower(1) yields 1.
        builder.let("thrower_frame_value", builder.call(lower_use("thrower_frame"), builder.tuple())),
        builder.call(lower_field("thrower", "init"), builder.tuple(builder.use("thrower_frame_value"), i32(5))),
        builder.let("caught", i32(0)),
        builder.module_builder.try_catch_finally(
            builder.sequence(
                check(builder.not_(builder.call(lower_field("thrower", "resume"), builder.use("thrower_frame_value")))),
                builder.call(lower_field("thrower", "resume"), builder.use("thrower_frame_value")),
                builder.module_builder.set(builder.use("caught"), i32(-1)),
            ),
            ("error", lower_use("type_i32"), builder.module_builder.set(builder.use("caught"), builder.use("error"))),
            None,
        ),
        check(builder.equal(builder.use("caught"), builder.number(5))),
        builder.call(lower_field("thrower", "init"), builder.tuple(builder.use("thrower_frame_value"), i32(1))),
        builder.let("thrower_steps", i32(0)),
        builder.module_builder.try_catch_finally(
            drive("thrower", builder.use("thrower_frame_value"), "thrower_steps"),
            ("second_error", lower_use("type_i32"), check(builder.boolean(False))),
            None,
        ),
        check(builder.equal(builder.use("thrower_steps"), builder.number(1))),
        check(
            builder.equal(
                builder.call(lower_field("thrower", "result"), builder.use("thrower_frame_value")), builder.number(1)
            )
        ),
        # pair_sum({first: 2, second: 5}): one suspend, 7
        builder.let("pair_sum_frame_value", builder.call(lower_use("pair_sum_frame"), builder.tuple())),
        builder.let("pair_sum_steps", i32(0)),
        builder.call(
            lower_field("pair_sum", "init"),
            builder.tuple(
                builder.use("pair_sum_frame_value"),
                builder.module_builder.as_(
                    builder.record(entry("first", i32(2)), entry("second", i32(5))), lower_use("pair_type")
                ),
            ),
        ),
        drive("pair_sum", builder.use("pair_sum_frame_value"), "pair_sum_steps"),
        check(builder.equal(builder.use("pair_sum_steps"), builder.number(1))),
        check(
            builder.equal(
                builder.call(lower_field("pair_sum", "result"), builder.use("pair_sum_frame_value")), builder.number(7)
            )
        ),
        builder.return_(builder.use("fails")),
    ]
    top.append(main_function(builder, "llvm_module", "main_function_type", builder.sequence(*checks)))
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top


def module(builder, part):
    return _library(builder) if part == LIBRARY_PART else _app(builder)
