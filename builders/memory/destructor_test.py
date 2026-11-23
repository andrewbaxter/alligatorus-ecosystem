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
from ..llvm.app import llvm_setup
from .. import target_mb

ERR = "err"
ERR_LOAN = "err_loan"
ERR_BORROW = "err_borrow"
ERR_MOVE = "err_move"
ERR_PLAIN = "err_plain"


def _c_string(builder, name):
    """The address of the C string dependency `name` (a module-level binding), in a body."""
    return builder.module_builder.field(builder.call(_lower_use(builder, name), builder.tuple()), builder.number(0))


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder, mode):
    top = []
    llvm_setup(builder, top)
    puts = builder.lower(builder.field(builder.use("c"), "puts"))
    top.append(
        builder.let(
            "t_pu8", builder.call(builder.field(builder.use("llvm"), "ptr"), builder.field(builder.use("llvm"), "u8"))
        )
    )
    top.append(
        builder.let(
            "main_fn_t",
            builder.call(
                builder.field(builder.use("llvm"), "fn"),
                builder.record(
                    builder.entry("params", builder.tuple()),
                    builder.entry("ret", builder.field(builder.use("llvm"), "i32")),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "cond_fn_t",
            builder.call(
                builder.field(builder.use("llvm"), "fn"),
                builder.record(
                    builder.entry("params", builder.tuple(builder.field(builder.use("llvm"), "i32"))),
                    builder.entry("ret", builder.field(builder.use("llvm"), "void")),
                ),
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

    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
    top.append(
        builder.let(
            "owned_r",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("t_pu8")),
                    builder.entry(
                        "destroy",
                        builder.stage(
                            builder.call(builder.lower(builder.field(builder.use("c"), "puts")), builder.use("self"))
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("owned_str", builder.field(builder.use("owned_r"), "type")))
    top.append(builder.let("own_str", builder.field(builder.use("owned_r"), "own")))
    top.append(builder.let("str_ref", builder.field(builder.use("owned_r"), "ref")))
    top.append(builder.let("str_mut", builder.field(builder.use("owned_r"), "mut")))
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
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "cstr_dep"),
                    builder.record(
                        builder.entry("name", builder.string(name)), builder.entry("text", builder.string(text))
                    ),
                ),
            )
        )
    # A function taking an owned parameter: the callee owns it and destroys it when it returns (a dependency, so
    # its type, made here from the owned type, needs no lowering boundary).
    top.append(
        builder.let(
            "consume",
            builder.call(
                builder.field(builder.use("llvm"), "func_dep"),
                builder.record(
                    builder.entry("name", builder.string("consume")),
                    builder.entry("params", builder.tuple(builder.string("o"))),
                    builder.entry(
                        "ty",
                        builder.call(
                            builder.field(builder.use("llvm"), "fn"),
                            builder.record(
                                builder.entry("params", builder.tuple(builder.use("owned_str"))),
                                builder.entry("ret", builder.field(builder.use("llvm"), "void")),
                            ),
                        ),
                    ),
                    builder.entry("body", builder.stage(builder.sequence())),
                ),
            ),
        )
    )
    # A function returning an owned value: a dependency whose return type is the owned type; its body yields an
    # owned temporary (the constant `D` or `D2`, by the argument), which the caller owns.
    top.append(
        builder.let(
            "make",
            builder.call(
                builder.field(builder.use("llvm"), "func_dep"),
                builder.record(
                    builder.entry("name", builder.string("make")),
                    builder.entry("params", builder.tuple(builder.string("second"))),
                    builder.entry(
                        "ty",
                        builder.call(
                            builder.field(builder.use("llvm"), "fn"),
                            builder.record(
                                builder.entry("params", builder.tuple(builder.field(builder.use("llvm"), "i32"))),
                                builder.entry("ret", builder.use("owned_str")),
                            ),
                        ),
                    ),
                    builder.entry(
                        "body",
                        builder.stage(
                            builder.sequence(
                                builder.return_(
                                    builder.if_else(
                                        builder.equal(builder.use("second"), builder.number(0)),
                                        builder.module_builder.as_(
                                            _c_string(builder, "s_d"), _lower_use(builder, "own_str")
                                        ),
                                        builder.module_builder.as_(
                                            _c_string(builder, "s_d2"), _lower_use(builder, "own_str")
                                        ),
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
        body = builder.sequence(
            builder.let("a", builder.module_builder.as_(_c_string(builder, "s_a"), _lower_use(builder, "own_str"))),
            builder.let("b", builder.module_builder.as_(_c_string(builder, "s_b"), _lower_use(builder, "own_str"))),
            # two shared borrows of `a` at once, read as the under type; both drop with the block, so `a` can be
            # reassigned below
            builder.sequence(
                builder.let("r1", builder.module_builder.as_(builder.use("a"), _lower_use(builder, "str_ref"))),
                builder.let("r2", builder.module_builder.as_(builder.use("a"), _lower_use(builder, "str_ref"))),
                builder.call(puts, builder.use("r2")),
            ),
            builder.let("c2", builder.call(builder.field(builder.use("b"), "move"), builder.tuple())),
            builder.module_builder.set(
                builder.use("a"), builder.module_builder.as_(_c_string(builder, "s_a2"), _lower_use(builder, "own_str"))
            ),
            builder.let("c3", builder.module_builder.as_(_c_string(builder, "s_c"), _lower_use(builder, "own_str"))),
            builder.call(
                _lower_use(builder, "consume"), builder.call(builder.field(builder.use("c3"), "move"), builder.tuple())
            ),
            builder.call(_lower_use(builder, "consume"), builder.call(_lower_use(builder, "make"), builder.number(0))),
            builder.let("d", builder.call(_lower_use(builder, "make"), builder.number(1))),
            builder.call(puts, builder.use("a")),
            builder.call(puts, _c_string(builder, "s_end")),
            builder.return_(builder.number(0)),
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
    elif mode == ERR:
        body = builder.sequence(
            builder.let("a", builder.module_builder.as_(_c_string(builder, "s_a"), _lower_use(builder, "own_str"))),
            builder.if_only(
                builder.module_builder.operator_gt(builder.use("x"), builder.number(0)),
                builder.sequence(
                    builder.let("m", builder.call(builder.field(builder.use("a"), "move"), builder.tuple()))
                ),
            ),
        )
        top.append(
            builder.let(
                "cond",
                builder.call(
                    builder.field(builder.use("llvm"), "func_fn"),
                    builder.record(
                        builder.entry("mod", builder.use("ll")),
                        builder.entry("name", builder.string("cond")),
                        builder.entry("params", builder.tuple(builder.string("x"))),
                        builder.entry("ty", builder.use("cond_fn_t")),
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
    elif mode in (ERR_BORROW, ERR_MOVE):
        # Two mutable borrows of one binding at once, or a move while a borrow is live, must not compile.
        second = (
            builder.let("r2", builder.module_builder.as_(builder.use("a"), _lower_use(builder, "str_mut")))
            if mode == ERR_BORROW
            else builder.let("m", builder.call(builder.field(builder.use("a"), "move"), builder.tuple()))
        )
        body = builder.sequence(
            builder.let("a", builder.module_builder.as_(_c_string(builder, "s_a"), _lower_use(builder, "own_str"))),
            builder.let(
                "r1",
                builder.module_builder.as_(
                    builder.use("a"), _lower_use(builder, "str_mut" if mode == ERR_BORROW else "str_ref")
                ),
            ),
            second,
            builder.call(puts, builder.use("r1")),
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
                        builder.entry("ty", builder.use("void_fn_t")),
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
    elif mode == ERR_LOAN:
        # A function returning a borrow of its own owned binding (dangling once the binding drops) must not compile:
        # a dependency (its result type, a borrow type, is made here without a lowering boundary) called from `bad`.
        body = builder.sequence(
            builder.let("a", builder.module_builder.as_(_c_string(builder, "s_a"), _lower_use(builder, "own_str"))),
            builder.return_(builder.use("a")),
        )
        top.append(
            builder.let(
                "leak",
                builder.call(
                    builder.field(builder.use("llvm"), "func_dep"),
                    builder.record(
                        builder.entry("name", builder.string("leak")),
                        builder.entry("params", builder.tuple()),
                        builder.entry(
                            "ty",
                            builder.call(
                                builder.field(builder.use("llvm"), "fn"),
                                builder.record(
                                    builder.entry("params", builder.tuple()),
                                    builder.entry("ret", builder.use("str_ref")),
                                ),
                            ),
                        ),
                        builder.entry("body", builder.stage(body)),
                    ),
                ),
            )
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
                        builder.entry("ty", builder.use("void_fn_t")),
                        builder.entry(
                            "body",
                            builder.stage(
                                builder.sequence(
                                    builder.let("r", builder.call(_lower_use(builder, "leak"), builder.tuple()))
                                )
                            ),
                        ),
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
    elif mode == ERR_PLAIN:
        # A borrow of an owned binding as its plain under type (storable past the binding) must not compile; an
        # extern's argument is the one place that gets the plain value, so `puts(a)` compiles while `a as ptr` does
        # not.
        body = builder.sequence(
            builder.let("a", builder.module_builder.as_(_c_string(builder, "s_a"), _lower_use(builder, "own_str"))),
            builder.call(puts, builder.use("a")),
            builder.let("raw", builder.module_builder.as_(builder.use("a"), _lower_use(builder, "t_pu8"))),
            builder.call(puts, builder.use("raw")),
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
                        builder.entry("ty", builder.use("void_fn_t")),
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
