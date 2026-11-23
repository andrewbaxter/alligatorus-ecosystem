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
from .. import target_mb

ERR = "err"
ERR_REASSIGN = "err_reassign"
ERR_RETURN = "err_return"


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder, mode):
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes-sys.atz")))
    top.append(
        builder.let(
            "t_pv", builder.call(builder.field(builder.use("llvm"), "ptr"), builder.field(builder.use("llvm"), "void"))
        )
    )
    top.append(
        builder.let(
            "main_fn_t",
            builder.call(
                builder.field(builder.use("llvm"), "fn"),
                builder.record(builder.entry("params", builder.tuple()), builder.entry("ret", builder.use("t_i32"))),
            ),
        )
    )
    top.append(
        builder.let(
            "void_fn_t",
            builder.call(
                builder.field(builder.use("llvm"), "fn"),
                builder.record(
                    builder.entry("params", builder.tuple()),
                    builder.entry("ret", builder.field(builder.use("llvm"), "void")),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "lt",
            builder.call(
                builder.field(builder.use("lifetimes"), "set"),
                builder.record(builder.entry("name", builder.string("t")), builder.entry("count", builder.number(2))),
            ),
        )
    )
    top.append(
        builder.let(
            "own",
            builder.call(
                builder.field(builder.use("lifetimes"), "own"),
                builder.record(builder.entry("set", builder.use("lt")), builder.entry("under", builder.use("t_pv"))),
            ),
        )
    )
    for i in range(2):
        top.append(
            builder.let(
                "L%d" % i,
                builder.call(
                    builder.field(builder.use("lifetimes"), "at"),
                    builder.record(
                        builder.entry("set", builder.use("lt")),
                        builder.entry("index", builder.number(i)),
                        builder.entry("under", builder.use("t_pv")),
                    ),
                ),
            )
        )

    top.append(builder.let("s_ok", builder.call_method(builder.use("ll"), "cstr", builder.string("ok"))))
    # A function taking an L1 reference: the parameter is live at level 1 inside it and released when it returns.
    top.append(
        builder.let(
            "use_ref",
            builder.call(
                builder.field(builder.use("llvm"), "func_dep"),
                builder.record(
                    builder.entry("name", builder.string("use_ref")),
                    builder.entry("params", builder.tuple(builder.string("r"))),
                    builder.entry(
                        "ty",
                        builder.call(
                            builder.field(builder.use("llvm"), "fn"),
                            builder.record(
                                builder.entry("params", builder.tuple(builder.use("L1"))),
                                builder.entry("ret", builder.field(builder.use("llvm"), "void")),
                            ),
                        ),
                    ),
                    builder.entry(
                        "body",
                        builder.stage(
                            builder.sequence(
                                builder.let(
                                    "p", builder.module_builder.as_(builder.use("r"), _lower_use(builder, "t_pv"))
                                )
                            )
                        ),
                    ),
                ),
            ),
        )
    )

    # A plain function returning its L1 parameter: the parameter reads as the declared level type (what it references
    # lives in the caller), so it may leave.
    top.append(
        typed_func_dep(
            builder,
            builder.use("llvm"),
            "pass_ref",
            ["r"],
            ["L1"],
            "L1",
            builder.sequence(builder.return_(builder.use("r"))),
        )
    )

    def malloc(size):
        return builder.call(
            builder.lower(builder.field(builder.use("c"), "malloc")),
            builder.module_builder.as_(
                builder.number(size), builder.lower(builder.field(builder.use("llvm"), "usize"))
            ),
        )

    def owners():
        return [
            builder.let("a", builder.module_builder.as_(malloc(16), _lower_use(builder, "own"))),
            builder.let("b", builder.module_builder.as_(malloc(16), _lower_use(builder, "own"))),
        ]

    def free(ref):
        return builder.call(
            builder.lower(builder.field(builder.use("c"), "free")),
            builder.module_builder.as_(ref, _lower_use(builder, "t_pv")),
        )

    if mode == APP:
        # a (declared first, dropped last) is the longer-lived level 0; b is level 1.
        flag = builder.use("flag")
        body = builder.sequence(
            builder.let("flag", builder.module_builder.as_(builder.number(0), _lower_use(builder, "t_i32"))),
            *owners(),
            # a level reference to a in a block, used there (the block freed through it): it drops at the block's
            # end, so a can be reassigned after
            builder.module_builder.labeled(
                "scoped",
                builder.sequence(
                    builder.let("s0", builder.module_builder.as_(builder.use("a"), _lower_use(builder, "L0"))),
                    free(builder.use("s0")),
                ),
            ),
            builder.module_builder.set(
                builder.use("a"), builder.module_builder.as_(malloc(16), _lower_use(builder, "own"))
            ),
            builder.let("r0", builder.module_builder.as_(builder.use("a"), _lower_use(builder, "L0"))),
            builder.let("r1", builder.module_builder.as_(builder.use("b"), _lower_use(builder, "L1"))),
            # an early exit: its cleanup chain drops forked bindings speculatively, which must not disturb the check
            builder.if_only(
                builder.not_(builder.equal(flag, builder.number(0))),
                builder.return_(builder.module_builder.as_(builder.number(2), _lower_use(builder, "t_i32"))),
            ),
            # a branch binding another reference to b, dropped at the branch's end
            builder.if_else(
                builder.equal(flag, builder.number(0)),
                builder.sequence(
                    builder.let("r1b", builder.module_builder.as_(builder.use("b"), _lower_use(builder, "L1"))),
                    builder.let("p1b", builder.module_builder.as_(builder.use("r1b"), _lower_use(builder, "t_pv"))),
                    builder.module_builder.set(
                        flag, builder.module_builder.as_(builder.number(0), _lower_use(builder, "t_i32"))
                    ),
                ),
                builder.sequence(
                    builder.module_builder.set(
                        flag, builder.module_builder.as_(builder.number(3), _lower_use(builder, "t_i32"))
                    )
                ),
            ),
            builder.call(
                _lower_use(builder, "use_ref"), builder.module_builder.as_(builder.use("b"), _lower_use(builder, "L1"))
            ),
            # the returned parameter is the caller's level reference to b, used here
            builder.let(
                "r1p",
                builder.call(
                    _lower_use(builder, "pass_ref"),
                    builder.module_builder.as_(builder.use("b"), _lower_use(builder, "L1")),
                ),
            ),
            builder.let("p1p", builder.module_builder.as_(builder.use("r1p"), _lower_use(builder, "t_pv"))),
            # references act as their underlying type; the owners have no destroy, so the app frees both blocks
            free(builder.use("r1")),
            free(builder.use("r0")),
            builder.call(builder.lower(builder.field(builder.use("c"), "puts")), _lower_use(builder, "s_ok")),
            builder.return_(builder.module_builder.as_(builder.number(0), _lower_use(builder, "t_i32"))),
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
        top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    elif mode in (ERR, ERR_REASSIGN, ERR_RETURN):
        function_type = builder.use("void_fn_t")
        if mode == ERR:
            # b (dropped first) is given the longer level 0 while a keeps level 1: dropping b violates the order.
            body = builder.sequence(
                *owners(),
                builder.let("r0", builder.module_builder.as_(builder.use("b"), _lower_use(builder, "L0"))),
                builder.let("r1", builder.module_builder.as_(builder.use("a"), _lower_use(builder, "L1"))),
            )
        elif mode == ERR_REASSIGN:
            # a is reassigned while r0, a level reference derived from it, is bound (and used after)
            body = builder.sequence(
                *owners(),
                builder.let("r0", builder.module_builder.as_(builder.use("a"), _lower_use(builder, "L0"))),
                builder.module_builder.set(
                    builder.use("a"), builder.module_builder.as_(malloc(16), _lower_use(builder, "own"))
                ),
                free(builder.use("r0")),
            )
        else:
            # the level reference to o, an owner of the function's own, is the function's result
            function_type = builder.call(
                builder.field(builder.use("llvm"), "fn"),
                builder.record(builder.entry("params", builder.tuple()), builder.entry("ret", builder.use("L0"))),
            )
            body = builder.sequence(
                builder.let("o", builder.module_builder.as_(malloc(16), _lower_use(builder, "own"))),
                builder.return_(builder.module_builder.as_(builder.use("o"), _lower_use(builder, "L0"))),
            )
        top.append(
            builder.let(
                "bad",
                builder.call(
                    builder.field(builder.use("llvm"), "func_fn"),
                    builder.record(
                        builder.entry("mod", builder.use("ll")),
                        builder.entry("name", builder.string("bad")),
                        builder.entry("params", builder.tuple()),
                        builder.entry("ty", function_type),
                        builder.entry("body", builder.stage(body)),
                    ),
                ),
            )
        )
        top.append(
            builder.call(
                builder.module_builder.log(),
                builder.field(
                    target_mb.module_must(builder, builder.call_method_no_argument(builder.use("ll"), "render")), "ir"
                ),
            )
        )
    else:
        raise AssertionError(mode)
    return top
