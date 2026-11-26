"""lifetimes_test.atz / lifetimes_test_error*.atz: llvm apps exercising lifetimes.atz. The app binds two owners, gives
the earlier one level 0 and the later one level 1 (so drops happen in descending level order) and prints `ok`; before
that it takes a level reference to the first owner in a block, uses it there and reassigns the owner after the block
(the reference, a borrow of the owner binding, has dropped), and passes a level reference through a plain function
returning its level parameter. ERROR assigns the levels the other way round, so the level-0 owner is dropped while the
level-1 owner is alive; ERROR_REASSIGN reassigns an owner while a level reference derived from it is bound; ERROR_RETURN
returns a level reference to a function-local owner from a plain function: each must fail to compile (the ERROR modes
log the rendered IR instead of building)."""

from ..root_mode import APP, root_mode_finish
from ..llvm.app import llvm_setup, typed_function_dependency
from .. import target_builder

ERROR = "error"
ERROR_REASSIGN = "error_reassign"
ERROR_RETURN = "error_return"


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder, mode):
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes_sys.atz")))
    top.append(
        builder.let(
            "type_pointer_void",
            builder.call(builder.field(builder.use("llvm"), "pointer"), builder.field(builder.use("llvm"), "void")),
        )
    )
    top.append(
        builder.let(
            "main_function_type",
            builder.call(
                builder.field(builder.use("llvm"), "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple()), builder.entry("return_type", builder.use("type_i32"))
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "void_function_type",
            builder.call(
                builder.field(builder.use("llvm"), "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple()),
                    builder.entry("return_type", builder.field(builder.use("llvm"), "void")),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "lifetime_set",
            builder.call(
                builder.field(builder.use("lifetimes"), "set"),
                builder.record(
                    builder.entry("name", builder.string("lifetime_set")), builder.entry("count", builder.number(2))
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "own",
            builder.call(
                builder.field(builder.use("lifetimes"), "own"),
                builder.record(
                    builder.entry("set", builder.use("lifetime_set")),
                    builder.entry("under", builder.use("type_pointer_void")),
                ),
            ),
        )
    )
    for i in range(2):
        top.append(
            builder.let(
                "level_%d" % i,
                builder.call(
                    builder.field(builder.use("lifetimes"), "at"),
                    builder.record(
                        builder.entry("set", builder.use("lifetime_set")),
                        builder.entry("index", builder.number(i)),
                        builder.entry("under", builder.use("type_pointer_void")),
                    ),
                ),
            )
        )

    top.append(
        builder.let("text_ok", builder.call_method(builder.use("llvm_module"), "c_string", builder.string("ok")))
    )
    # A function taking a `level_1` reference: the parameter is live at level 1 inside it and released when it returns.
    top.append(
        builder.let(
            "use_reference",
            builder.call(
                builder.field(builder.use("llvm"), "function_dependency"),
                builder.record(
                    builder.entry("name", builder.string("use_reference")),
                    builder.entry("parameters", builder.tuple(builder.string("reference"))),
                    builder.entry(
                        "type",
                        builder.call(
                            builder.field(builder.use("llvm"), "function"),
                            builder.record(
                                builder.entry("parameters", builder.tuple(builder.use("level_1"))),
                                builder.entry("return_type", builder.field(builder.use("llvm"), "void")),
                            ),
                        ),
                    ),
                    builder.entry(
                        "body",
                        builder.stage(
                            builder.sequence(
                                builder.let(
                                    "pointer",
                                    builder.module_builder.as_(
                                        builder.use("reference"), _lower_use(builder, "type_pointer_void")
                                    ),
                                )
                            )
                        ),
                    ),
                ),
            ),
        )
    )

    # A plain function returning its `level_1` parameter: the parameter reads as the declared level type (what it
    # references lives in the caller), so it may leave.
    top.append(
        typed_function_dependency(
            builder,
            builder.use("llvm"),
            "pass_reference",
            ["reference"],
            ["level_1"],
            "level_1",
            builder.sequence(builder.return_(builder.use("reference"))),
        )
    )

    def malloc(size):
        return builder.call(
            builder.lower(builder.field(builder.use("libc"), "malloc")),
            builder.module_builder.as_(
                builder.number(size), builder.lower(builder.field(builder.use("llvm"), "usize"))
            ),
        )

    def owners():
        return [
            builder.let("earlier", builder.module_builder.as_(malloc(16), _lower_use(builder, "own"))),
            builder.let("later", builder.module_builder.as_(malloc(16), _lower_use(builder, "own"))),
        ]

    def free(ref):
        return builder.call(
            builder.lower(builder.field(builder.use("libc"), "free")),
            builder.module_builder.as_(ref, _lower_use(builder, "type_pointer_void")),
        )

    if mode == APP:
        # `earlier` (declared first, dropped last) is the longer-lived level 0; `later` is level 1.
        flag = builder.use("flag")
        body = builder.sequence(
            builder.let("flag", builder.module_builder.as_(builder.number(0), _lower_use(builder, "type_i32"))),
            *owners(),
            # a level reference to `earlier` in a block, used there (the block freed through it): it drops at the
            # block's end, so `earlier` can be reassigned after
            builder.module_builder.labeled(
                "scoped",
                builder.sequence(
                    builder.let(
                        "scoped_reference",
                        builder.module_builder.as_(builder.use("earlier"), _lower_use(builder, "level_0")),
                    ),
                    free(builder.use("scoped_reference")),
                ),
            ),
            builder.module_builder.set(
                builder.use("earlier"), builder.module_builder.as_(malloc(16), _lower_use(builder, "own"))
            ),
            builder.let(
                "level_0_reference", builder.module_builder.as_(builder.use("earlier"), _lower_use(builder, "level_0"))
            ),
            builder.let(
                "level_1_reference", builder.module_builder.as_(builder.use("later"), _lower_use(builder, "level_1"))
            ),
            # an early exit: its cleanup chain drops forked bindings speculatively, which must not disturb the check
            builder.if_only(
                builder.not_(builder.equal(flag, builder.number(0))),
                builder.return_(builder.module_builder.as_(builder.number(2), _lower_use(builder, "type_i32"))),
            ),
            # a branch binding another reference to `later`, dropped at the branch's end
            builder.if_else(
                builder.equal(flag, builder.number(0)),
                builder.sequence(
                    builder.let(
                        "branch_reference",
                        builder.module_builder.as_(builder.use("later"), _lower_use(builder, "level_1")),
                    ),
                    builder.let(
                        "branch_pointer",
                        builder.module_builder.as_(
                            builder.use("branch_reference"), _lower_use(builder, "type_pointer_void")
                        ),
                    ),
                    builder.module_builder.set(
                        flag, builder.module_builder.as_(builder.number(0), _lower_use(builder, "type_i32"))
                    ),
                ),
                builder.sequence(
                    builder.module_builder.set(
                        flag, builder.module_builder.as_(builder.number(3), _lower_use(builder, "type_i32"))
                    )
                ),
            ),
            builder.call(
                _lower_use(builder, "use_reference"),
                builder.module_builder.as_(builder.use("later"), _lower_use(builder, "level_1")),
            ),
            # the returned parameter is the caller's level reference to `later`, used here
            builder.let(
                "passed_reference",
                builder.call(
                    _lower_use(builder, "pass_reference"),
                    builder.module_builder.as_(builder.use("later"), _lower_use(builder, "level_1")),
                ),
            ),
            builder.let(
                "passed_pointer",
                builder.module_builder.as_(builder.use("passed_reference"), _lower_use(builder, "type_pointer_void")),
            ),
            # references act as their underlying type; the owners have no destroy, so the app frees both blocks
            free(builder.use("level_1_reference")),
            free(builder.use("level_0_reference")),
            builder.call(builder.lower(builder.field(builder.use("libc"), "puts")), _lower_use(builder, "text_ok")),
            builder.return_(builder.module_builder.as_(builder.number(0), _lower_use(builder, "type_i32"))),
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
        top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    elif mode in (ERROR, ERROR_REASSIGN, ERROR_RETURN):
        function_type = builder.use("void_function_type")
        if mode == ERROR:
            # `later` (dropped first) is given the longer level 0 while `earlier` keeps level 1: dropping `later`
            # violates the order.
            body = builder.sequence(
                *owners(),
                builder.let(
                    "level_0_reference",
                    builder.module_builder.as_(builder.use("later"), _lower_use(builder, "level_0")),
                ),
                builder.let(
                    "level_1_reference",
                    builder.module_builder.as_(builder.use("earlier"), _lower_use(builder, "level_1")),
                ),
            )
        elif mode == ERROR_REASSIGN:
            # `earlier` is reassigned while `level_0_reference`, a level reference derived from it, is bound (and used
            # after)
            body = builder.sequence(
                *owners(),
                builder.let(
                    "level_0_reference",
                    builder.module_builder.as_(builder.use("earlier"), _lower_use(builder, "level_0")),
                ),
                builder.module_builder.set(
                    builder.use("earlier"), builder.module_builder.as_(malloc(16), _lower_use(builder, "own"))
                ),
                free(builder.use("level_0_reference")),
            )
        else:
            # the level reference to `owner`, an owner of the function's own, is the function's result
            function_type = builder.call(
                builder.field(builder.use("llvm"), "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple()), builder.entry("return_type", builder.use("level_0"))
                ),
            )
            body = builder.sequence(
                builder.let("owner", builder.module_builder.as_(malloc(16), _lower_use(builder, "own"))),
                builder.return_(builder.module_builder.as_(builder.use("owner"), _lower_use(builder, "level_0"))),
            )
        top.append(
            builder.let(
                "bad",
                builder.call(
                    builder.field(builder.use("llvm"), "internal_function"),
                    builder.record(
                        builder.entry("module", builder.use("llvm_module")),
                        builder.entry("name", builder.string("bad")),
                        builder.entry("parameters", builder.tuple()),
                        builder.entry("type", function_type),
                        builder.entry("body", builder.stage(body)),
                    ),
                ),
            )
        )
        top.append(
            builder.call(
                builder.module_builder.log(),
                builder.field(
                    target_builder.module_must(
                        builder, builder.call_method_no_argument(builder.use("llvm_module"), "render")
                    ),
                    "ir",
                ),
            )
        )
    else:
        raise AssertionError(mode)
    return top
