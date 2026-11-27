"""destructor_test.atz / destructor_test_error.atz: llvm apps exercising destructor.atz.

APP prints, via puts as the destroy function: A (read through two shared borrows, dropped at their block's end), A
(reassignment destroys the old value), C (an owned parameter: the callee destroys it when it returns), D (an owned
value returned by a function and passed on as a temporary), A2 (a borrow), E E E E (`branch(0)` and `branch(1)`: a
mutable borrow of an owned binding bound in one branch alone, the sibling branch reading the binding, which the first
branch's stake must not reach, and the binding moved into `consume` after the merge, which no stake survives), end, D2
(the binding of a returned owned value drops), B (the moved-into binding drops), A2 (the reassigned binding drops).
ERROR moves an owned binding in one branch only, which must fail to compile. ERROR_LOAN returns a borrow of a local
owned binding from a function, ERROR_BORROW takes two mutable borrows of one binding, ERROR_MOVE moves a binding while
a borrow of it is live, ERROR_MERGE moves a binding after a branch while a borrow of it bound before the branch is live
(the stake survives the merge) and ERROR_PLAIN converts a borrow of an owned binding to its plain under type (only an
extern's argument may, as puts's does in APP): each must fail to compile."""

from ..root_mode import APP, root_mode_finish
from ..llvm.app import llvm_setup
from .. import target_builder

ERROR = "error"
ERROR_LOAN = "error_loan"
ERROR_BORROW = "error_borrow"
ERROR_MOVE = "error_move"
ERROR_MERGE = "error_merge"
ERROR_PLAIN = "error_plain"


def _c_string(builder, name):
    """The address of the C string dependency `name` (a module-level binding), in a body."""
    return builder.module_builder.field(builder.call(_lower_use(builder, name), builder.tuple()), builder.number(0))


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder, mode):
    top = []
    llvm_setup(builder, top)
    puts = builder.lower(builder.field(builder.use("libc"), "puts"))
    top.append(
        builder.let(
            "type_pointer_u8",
            builder.call(builder.field(builder.use("llvm"), "pointer"), builder.field(builder.use("llvm"), "u8")),
        )
    )
    top.append(
        builder.let(
            "main_function_type",
            builder.call(
                builder.field(builder.use("llvm"), "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple()),
                    builder.entry("return_type", builder.field(builder.use("llvm"), "i32")),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "condition_function_type",
            builder.call(
                builder.field(builder.use("llvm"), "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple(builder.field(builder.use("llvm"), "i32"))),
                    builder.entry("return_type", builder.field(builder.use("llvm"), "void")),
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

    top.append(builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")))
    top.append(
        builder.let(
            "owned_parts",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("type_pointer_u8")),
                    builder.entry(
                        "destroy",
                        builder.stage(
                            builder.call(builder.lower(builder.field(builder.use("libc"), "puts")), builder.use("self"))
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("string_type", builder.field(builder.use("owned_parts"), "type")))
    top.append(builder.let("string_owned", builder.field(builder.use("owned_parts"), "own")))
    top.append(builder.let("string_reference", builder.field(builder.use("owned_parts"), "ref")))
    top.append(builder.let("string_mutable", builder.field(builder.use("owned_parts"), "mut")))
    for name, text in [
        ("text_a", "A"),
        ("text_a2", "A2"),
        ("text_b", "B"),
        ("text_c", "C"),
        ("text_d", "D"),
        ("text_d2", "D2"),
        ("text_e", "E"),
        ("text_end", "end"),
    ]:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "c_string_dependency"),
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
                builder.field(builder.use("llvm"), "function_dependency"),
                builder.record(
                    builder.entry("name", builder.string("consume")),
                    builder.entry("parameters", builder.tuple(builder.string("owned"))),
                    builder.entry(
                        "type",
                        builder.call(
                            builder.field(builder.use("llvm"), "function"),
                            builder.record(
                                builder.entry("parameters", builder.tuple(builder.use("string_type"))),
                                builder.entry("return_type", builder.field(builder.use("llvm"), "void")),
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
                builder.field(builder.use("llvm"), "function_dependency"),
                builder.record(
                    builder.entry("name", builder.string("make")),
                    builder.entry("parameters", builder.tuple(builder.string("second"))),
                    builder.entry(
                        "type",
                        builder.call(
                            builder.field(builder.use("llvm"), "function"),
                            builder.record(
                                builder.entry("parameters", builder.tuple(builder.field(builder.use("llvm"), "i32"))),
                                builder.entry("return_type", builder.use("string_type")),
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
                                            _c_string(builder, "text_d"), _lower_use(builder, "string_owned")
                                        ),
                                        builder.module_builder.as_(
                                            _c_string(builder, "text_d2"), _lower_use(builder, "string_owned")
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
        # `branch(value)`: an owned binding mutably borrowed in one branch alone (the stake is that fork's: the
        # sibling's read of the binding is not refused by it) and moved after the merge (no stake survived it).
        branch_body = builder.sequence(
            builder.let(
                "owner_e", builder.module_builder.as_(_c_string(builder, "text_e"), _lower_use(builder, "string_owned"))
            ),
            builder.if_else(
                builder.equal(builder.use("value"), builder.number(0)),
                builder.sequence(
                    builder.let(
                        "mutable",
                        builder.module_builder.as_(builder.use("owner_e"), _lower_use(builder, "string_mutable")),
                    ),
                    builder.let("printed_mutable", builder.call(puts, builder.use("mutable"))),
                ),
                builder.sequence(builder.let("printed_shared", builder.call(puts, builder.use("owner_e")))),
            ),
            builder.call(
                _lower_use(builder, "consume"),
                builder.call(builder.field(builder.use("owner_e"), "move"), builder.tuple()),
            ),
        )
        top.append(
            builder.let(
                "branch",
                builder.call(
                    builder.field(builder.use("llvm"), "internal_function"),
                    builder.record(
                        builder.entry("module", builder.use("llvm_module")),
                        builder.entry("name", builder.string("branch")),
                        builder.entry("parameters", builder.tuple(builder.string("value"))),
                        builder.entry("type", builder.use("condition_function_type")),
                        builder.entry("body", builder.stage(branch_body)),
                    ),
                ),
            )
        )
        body = builder.sequence(
            builder.let(
                "owner_a", builder.module_builder.as_(_c_string(builder, "text_a"), _lower_use(builder, "string_owned"))
            ),
            builder.let(
                "owner_b", builder.module_builder.as_(_c_string(builder, "text_b"), _lower_use(builder, "string_owned"))
            ),
            # two shared borrows of `owner_a` at once, read as the under type; both drop with the block, so `owner_a`
            # can be reassigned below
            builder.sequence(
                builder.let(
                    "borrow_1",
                    builder.module_builder.as_(builder.use("owner_a"), _lower_use(builder, "string_reference")),
                ),
                builder.let(
                    "borrow_2",
                    builder.module_builder.as_(builder.use("owner_a"), _lower_use(builder, "string_reference")),
                ),
                builder.call(puts, builder.use("borrow_2")),
            ),
            builder.let("moved_b", builder.call(builder.field(builder.use("owner_b"), "move"), builder.tuple())),
            builder.module_builder.set(
                builder.use("owner_a"),
                builder.module_builder.as_(_c_string(builder, "text_a2"), _lower_use(builder, "string_owned")),
            ),
            builder.let(
                "owner_c", builder.module_builder.as_(_c_string(builder, "text_c"), _lower_use(builder, "string_owned"))
            ),
            builder.call(
                _lower_use(builder, "consume"),
                builder.call(builder.field(builder.use("owner_c"), "move"), builder.tuple()),
            ),
            builder.call(_lower_use(builder, "consume"), builder.call(_lower_use(builder, "make"), builder.number(0))),
            builder.let("owner_d", builder.call(_lower_use(builder, "make"), builder.number(1))),
            builder.call(puts, builder.use("owner_a")),
            builder.call(_lower_use(builder, "branch"), builder.number(0)),
            builder.call(_lower_use(builder, "branch"), builder.number(1)),
            builder.call(puts, _c_string(builder, "text_end")),
            builder.return_(builder.number(0)),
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
    elif mode == ERROR:
        body = builder.sequence(
            builder.let(
                "owner_a", builder.module_builder.as_(_c_string(builder, "text_a"), _lower_use(builder, "string_owned"))
            ),
            builder.if_only(
                builder.module_builder.operator_gt(builder.use("value"), builder.number(0)),
                builder.sequence(
                    builder.let("moved", builder.call(builder.field(builder.use("owner_a"), "move"), builder.tuple()))
                ),
            ),
        )
        top.append(
            builder.let(
                "condition",
                builder.call(
                    builder.field(builder.use("llvm"), "internal_function"),
                    builder.record(
                        builder.entry("module", builder.use("llvm_module")),
                        builder.entry("name", builder.string("condition")),
                        builder.entry("parameters", builder.tuple(builder.string("value"))),
                        builder.entry("type", builder.use("condition_function_type")),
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
    elif mode in (ERROR_BORROW, ERROR_MOVE):
        # Two mutable borrows of one binding at once, or a move while a borrow is live, must not compile.
        second = (
            builder.let(
                "borrow_2", builder.module_builder.as_(builder.use("owner_a"), _lower_use(builder, "string_mutable"))
            )
            if mode == ERROR_BORROW
            else builder.let("moved", builder.call(builder.field(builder.use("owner_a"), "move"), builder.tuple()))
        )
        body = builder.sequence(
            builder.let(
                "owner_a", builder.module_builder.as_(_c_string(builder, "text_a"), _lower_use(builder, "string_owned"))
            ),
            builder.let(
                "borrow_1",
                builder.module_builder.as_(
                    builder.use("owner_a"),
                    _lower_use(builder, "string_mutable" if mode == ERROR_BORROW else "string_reference"),
                ),
            ),
            second,
            builder.call(puts, builder.use("borrow_1")),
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
                        builder.entry("type", builder.use("void_function_type")),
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
    elif mode == ERROR_MERGE:
        # A borrow bound before a branch is live after the merge (the branches' stakes are unioned, both hold it):
        # moving the binding then must not compile.
        body = builder.sequence(
            builder.let(
                "owner_a", builder.module_builder.as_(_c_string(builder, "text_a"), _lower_use(builder, "string_owned"))
            ),
            builder.let(
                "borrow_1", builder.module_builder.as_(builder.use("owner_a"), _lower_use(builder, "string_reference"))
            ),
            builder.if_else(
                builder.equal(builder.use("value"), builder.number(0)),
                builder.sequence(builder.let("printed_borrow", builder.call(puts, builder.use("borrow_1")))),
                builder.sequence(builder.let("printed_owner", builder.call(puts, builder.use("owner_a")))),
            ),
            builder.let("moved", builder.call(builder.field(builder.use("owner_a"), "move"), builder.tuple())),
            builder.call(puts, builder.use("borrow_1")),
        )
        top.append(
            builder.let(
                "bad",
                builder.call(
                    builder.field(builder.use("llvm"), "internal_function"),
                    builder.record(
                        builder.entry("module", builder.use("llvm_module")),
                        builder.entry("name", builder.string("bad")),
                        builder.entry("parameters", builder.tuple(builder.string("value"))),
                        builder.entry("type", builder.use("condition_function_type")),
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
    elif mode == ERROR_LOAN:
        # A function returning a borrow of its own owned binding (dangling once the binding drops) must not compile:
        # a dependency (its result type, a borrow type, is made here without a lowering boundary) called from `bad`.
        body = builder.sequence(
            builder.let(
                "owner_a", builder.module_builder.as_(_c_string(builder, "text_a"), _lower_use(builder, "string_owned"))
            ),
            builder.return_(builder.use("owner_a")),
        )
        top.append(
            builder.let(
                "leak",
                builder.call(
                    builder.field(builder.use("llvm"), "function_dependency"),
                    builder.record(
                        builder.entry("name", builder.string("leak")),
                        builder.entry("parameters", builder.tuple()),
                        builder.entry(
                            "type",
                            builder.call(
                                builder.field(builder.use("llvm"), "function"),
                                builder.record(
                                    builder.entry("parameters", builder.tuple()),
                                    builder.entry("return_type", builder.use("string_reference")),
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
                    builder.field(builder.use("llvm"), "internal_function"),
                    builder.record(
                        builder.entry("module", builder.use("llvm_module")),
                        builder.entry("name", builder.string("bad")),
                        builder.entry("parameters", builder.tuple()),
                        builder.entry("type", builder.use("void_function_type")),
                        builder.entry(
                            "body",
                            builder.stage(
                                builder.sequence(
                                    builder.let("leaked", builder.call(_lower_use(builder, "leak"), builder.tuple()))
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
                    target_builder.module_must(
                        builder, builder.call_method_no_argument(builder.use("llvm_module"), "render")
                    ),
                    "ir",
                ),
            )
        )
    elif mode == ERROR_PLAIN:
        # A borrow of an owned binding as its plain under type (storable past the binding) must not compile; an
        # extern's argument is the one place that gets the plain value, so `puts(owner_a)` compiles while
        # `owner_a as ptr` does not.
        body = builder.sequence(
            builder.let(
                "owner_a", builder.module_builder.as_(_c_string(builder, "text_a"), _lower_use(builder, "string_owned"))
            ),
            builder.call(puts, builder.use("owner_a")),
            builder.let(
                "raw", builder.module_builder.as_(builder.use("owner_a"), _lower_use(builder, "type_pointer_u8"))
            ),
            builder.call(puts, builder.use("raw")),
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
                        builder.entry("type", builder.use("void_function_type")),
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
