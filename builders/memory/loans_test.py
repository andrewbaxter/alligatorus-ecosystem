"""loans-test.atz (an llvm app): owned results of lifetime functions (lifetimes.atz's
`call_of`) holding loans on their borrowed arguments (an owned value whose type holds loans, destructor.atz). A
block (destructor.atz, a destroy counting into a cell) is passed to `pend`, a lifetime function taking a shared borrow
of it and returning an owned record holding its plain pointer, or to `pendm`, the same over a mutable borrow; each
step is bound in a sequence of its own and checked against the destroy count it must leave: the exit status is 0,
else the number of the first step whose count was wrong. The steps: a result held while its block lives, results
bound in each round of a loop a branch leaves, a result moved to another binding, a result reassigned with another
over the same block, in one branch only, a result as a temporary, the block moved out once the result is dropped, a
borrow result of `idf` (returning its mutable borrow) passed to a plain function and the block moved out after the
call (the call borrows it for its duration only); matches on the borrow `ido` returns of an owned option of blocks
(a reference without a root, its loans on the option): every arm ends them, the `none` arm (its unit payload reaches
nothing) and the `some` arm (its payload binding drops), with and without a fallback, so the option moves out after
the match (`match_*`), and the `none` arm borrows the option mutably again inside the match (`match_arm`).

ERR_<step> builds one step that must fail to compile: the block moved out while a result lives (`move`),
reassigned (`set`) or borrowed mutably (`mut`) while a result holds a shared loan on it, read while a result holds a
mutable loan on it (`read`), a result passed where an owned record without its loans is taken (`pass`) or bound as
that type (`typed`), the block reassigned while a result moved on from the first still lives (`moved`), a result
reassigned with one over another block in one branch only (`branch`), and a result carried out of the block holding
its argument (`escape`: the block drops while the result, whose loans were registered at the call, lives), as is a
borrow result of a lifetime function (`escape_borrow`: `idf`, returning its mutable borrow); through the borrow a
lifetime function returns of a record (a reference without a root), its plain field assigned through the shared one
(`wrap_set`) and its owned field passed where an owned block is taken (`wrap_take`: a borrow of the field); a call's
argument borrows coexist (each is held for the call, as every target's call holds them), so one block passed to `pair`
(a mutable borrow and a shared one) as both arguments (`overlap`), or to `pairm` (two mutable borrows) twice (`twice`),
is refused, while two blocks passed to `pair` build and run (`pair2`).
"""

from .. import target_mb
from ..llvm.app import lifetime_func_deps, typed_func_dep
from ..root_mode import APP, IR, platform_let, root_mode_finish

ERR_STEPS = [
    "move",
    "set",
    "mut",
    "read",
    "pass",
    "typed",
    "moved",
    "branch",
    "escape",
    "escape_borrow",
    "wrap_set",
    "wrap_take",
    "wrap_bound",
    "overlap",
    "twice",
]
# the run's steps in order, each with the destroys it adds
RUN_STEPS = [
    ("hold", 1),
    ("loop", 1),
    ("moveon", 1),
    ("reset", 1),
    ("branch1", 1),
    ("tmp", 1),
    ("after", 1),
    ("pass_borrow", 1),
    ("wrap_mut", 1),
    ("wrap_read", 1),
    ("view", 1),
    ("match_unit", 1),
    ("match_some", 1),
    ("match_else", 1),
    ("match_else_some", 1),
    ("match_arm", 1),
    ("pair2", 2),
]


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder, mode=APP):
    error = mode[4:] if mode.startswith("err_") else None
    top = []
    top.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    top.append(builder.let("ll", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
    top.append(builder.let("c", builder.import_local("libc", "libc-hosted.atz")))
    library = builder.use("llvm")
    for type_name in ["i32", "void"]:
        top.append(builder.let("t_" + type_name, builder.field(library, type_name)))
    top.append(builder.let("t_pv", builder.call(builder.field(library, "ptr"), builder.use("t_void"))))
    top.append(builder.let("t_pi32", builder.call(builder.field(library, "ptr"), builder.use("t_i32"))))
    top.append(builder.let("ptr_cast", builder.field(library, "ptr_cast")))
    top.append(
        builder.let(
            "main_fn_t",
            builder.call(
                builder.field(library, "fn"),
                builder.record(builder.entry("params", builder.tuple()), builder.entry("ret", builder.use("t_i32"))),
            ),
        )
    )
    top.append(
        builder.let(
            "count",
            builder.call(
                builder.field(library, "alloc_dep"),
                builder.record(
                    builder.entry("name", builder.string("destroy_count")), builder.entry("ty", builder.use("t_i32"))
                ),
            ),
        )
    )

    def cell():
        return target_mb.pointer_at(
            builder,
            target_mb.convert(
                builder,
                _lower_use(builder, "ptr_cast"),
                builder.call(_lower_use(builder, "count"), builder.tuple()),
                _lower_use(builder, "t_pi32"),
            ),
            builder.number(0),
        )

    def function_dependency(name, parameters, parameter_types, result_type, body_):
        return typed_func_dep(builder, library, name, parameters, parameter_types, result_type, body_)

    top.append(
        function_dependency(
            "destroy",
            ["p"],
            ["t_pv"],
            "t_void",
            builder.sequence(
                builder.module_builder.set(cell(), builder.module_builder.operator_add(cell(), builder.number(1))),
                builder.call(builder.field(_lower_use(builder, "c"), "free"), builder.use("p")),
            ),
        )
    )
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
    top.append(
        builder.let(
            "blk",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("t_pv")),
                    builder.entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("destroy")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    for field in ["type", "own", "ref", "mut"]:
        top.append(builder.let("blk_" + field, builder.field(builder.use("blk"), field)))
    # the result: an owned record holding the block's plain pointer (the loan keeps the block alive)
    top.append(
        builder.let(
            "rec_t",
            builder.call(
                builder.field(library, "record"),
                builder.record(builder.entry("b", builder.use("t_pv")), builder.entry("x", builder.use("t_i32"))),
            ),
        )
    )
    top.append(function_dependency("rsink", ["q"], ["rec_t"], "t_void", builder.sequence()))
    top.append(
        builder.let(
            "prec",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("rec_t")),
                    builder.entry(
                        "destroy", builder.stage(builder.call(builder.lower(builder.use("rsink")), builder.use("self")))
                    ),
                ),
            ),
        )
    )
    for field in ["type", "own"]:
        top.append(builder.let("prec_" + field, builder.field(builder.use("prec"), field)))
    top.append(function_dependency("bsink", ["q"], ["blk_type"], "t_void", builder.sequence()))
    top.append(function_dependency("keep", ["q"], ["prec_type"], "t_void", builder.sequence()))
    top.append(builder.let("lt", builder.import_local("lifetimes", "lifetimes-sys.atz")))

    def result(block_borrow):
        return builder.sequence(
            builder.return_(
                builder.module_builder.as_(
                    builder.record(
                        builder.entry(
                            "b",
                            target_mb.sys_raw(
                                builder,
                                block_borrow,
                                builder.lower(builder.field(builder.use("destructor"), "raw_key")),
                            ),
                        ),
                        builder.entry("x", builder.module_builder.as_(builder.number(1), _lower_use(builder, "t_i32"))),
                    ),
                    _lower_use(builder, "prec_own"),
                )
            )
        )

    top.extend(
        lifetime_func_deps(
            builder, library, builder.use("lt"), "pend", ["b"], ["blk_ref"], "prec_type", result(builder.use("b"))
        )
    )
    top.extend(
        lifetime_func_deps(
            builder, library, builder.use("lt"), "pendm", ["b"], ["blk_mut"], "prec_type", result(builder.use("b"))
        )
    )
    top.extend(
        lifetime_func_deps(
            builder,
            library,
            builder.use("lt"),
            "idf",
            ["b"],
            ["blk_mut"],
            "blk_mut",
            builder.sequence(builder.return_(builder.use("b"))),
        )
    )
    # two borrowed parameters: a mutable one and a shared one, and two mutable ones (the call's holds of its
    # argument borrows coexist, so both over one block are refused)
    top.extend(
        lifetime_func_deps(
            builder,
            library,
            builder.use("lt"),
            "pair",
            ["a", "b"],
            ["blk_mut", "blk_ref"],
            "prec_type",
            result(builder.use("a")),
        )
    )
    top.extend(
        lifetime_func_deps(
            builder,
            library,
            builder.use("lt"),
            "pairm",
            ["a", "b"],
            ["blk_mut", "blk_mut"],
            "prec_type",
            result(builder.use("a")),
        )
    )
    top.append(function_dependency("msink", ["q"], ["blk_mut"], "t_void", builder.sequence()))
    # a record of a plain field and an owned one, and lifetime functions returning their borrow of it (references
    # without a root: what is reached through them is wrapped at the borrow's kind)
    top.append(builder.let("record", builder.import_local("record", "record-llvm.atz")))
    top.append(
        builder.let(
            "hrec",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(
                    builder.entry(
                        "fields",
                        builder.record(
                            builder.entry("n", builder.use("t_i32")), builder.entry("b", builder.use("blk_type"))
                        ),
                    )
                ),
            ),
        )
    )
    for field in ["new", "ref", "mut"]:
        top.append(builder.let("hrec_" + field, builder.field(builder.use("hrec"), field)))
    # a library's handle type over the record's mutable borrow (view-test-lib-llvm.atz)
    top.append(builder.let("view", builder.import_local("view", "view-test-lib-llvm.atz")))
    top.append(
        builder.let("hrec_view", builder.call(builder.field(builder.use("view"), "of"), builder.use("hrec_mut")))
    )
    top.extend(
        lifetime_func_deps(
            builder,
            library,
            builder.use("lt"),
            "idr",
            ["h"],
            ["hrec_ref"],
            "hrec_ref",
            builder.sequence(builder.return_(builder.use("h"))),
        )
    )
    top.extend(
        lifetime_func_deps(
            builder,
            library,
            builder.use("lt"),
            "idm",
            ["h"],
            ["hrec_mut"],
            "hrec_mut",
            builder.sequence(builder.return_(builder.use("h"))),
        )
    )

    # an option of blocks and a lifetime function returning its mutable borrow (a reference without a root: a match on
    # the result reaches the payload through it)
    top.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    top.append(builder.let("ob", builder.call(builder.field(builder.use("option"), "type"), builder.use("blk_type"))))
    for field in ["some", "none", "mut"]:
        top.append(builder.let("ob_" + field, builder.field(builder.use("ob"), field)))
    top.extend(
        lifetime_func_deps(
            builder,
            library,
            builder.use("lt"),
            "ido",
            ["o"],
            ["ob_mut"],
            "ob_mut",
            builder.sequence(builder.return_(builder.use("o"))),
        )
    )

    def block():
        return builder.module_builder.as_(
            builder.call(builder.field(_lower_use(builder, "c"), "malloc"), builder.number(16)),
            _lower_use(builder, "blk_own"),
        )

    def i32(value):
        return builder.module_builder.as_(builder.number(value), _lower_use(builder, "t_i32"))

    def fail(code):
        return builder.if_only(
            builder.equal(builder.use("fails"), i32(0)), builder.module_builder.set(builder.use("fails"), i32(code))
        )

    def call(name, *arguments):
        return builder.call(
            _lower_use(builder, name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def move(name):
        return builder.call(builder.field(builder.use(name), "move"), builder.tuple())

    def rounds(*body):
        """Three rounds of `body`, left by a branch."""
        return builder.sequence(
            builder.let("i", i32(0)),
            builder.module_builder.labeled(
                "rounds",
                builder.module_builder.loop(
                    builder.sequence(
                        *body,
                        builder.if_only(
                            builder.module_builder.operator_ge(builder.use("i"), builder.number(2)),
                            builder.module_builder.return_label("rounds"),
                        ),
                        builder.module_builder.set(
                            builder.use("i"), builder.module_builder.operator_add(builder.use("i"), builder.number(1))
                        ),
                    )
                ),
            ),
        )

    steps = {
        "hold": builder.sequence(builder.let("x", block()), builder.let("r", call("pend", builder.use("x")))),
        "loop": builder.sequence(builder.let("x", block()), rounds(builder.let("r", call("pend", builder.use("x"))))),
        "moveon": builder.sequence(
            builder.let("x", block()), builder.let("r", call("pend", builder.use("x"))), builder.let("r2", move("r"))
        ),
        "reset": builder.sequence(
            builder.let("x", block()),
            builder.let("r", call("pend", builder.use("x"))),
            builder.module_builder.set(builder.use("r"), call("pend", builder.use("x"))),
        ),
        "branch1": builder.sequence(
            builder.let("x", block()),
            builder.let("r", call("pend", builder.use("x"))),
            builder.if_only(
                builder.equal(cell(), builder.number(4)),
                builder.module_builder.set(builder.use("r"), call("pend", builder.use("x"))),
            ),
        ),
        "tmp": builder.sequence(builder.let("x", block()), call("pend", builder.use("x"))),
        "after": builder.sequence(
            builder.let("x", block()),
            builder.sequence(builder.let("r", call("pendm", builder.use("x")))),
            call("bsink", move("x")),
        ),
        # the errors
        "move": builder.sequence(
            builder.let("x", block()), builder.let("r", call("pend", builder.use("x"))), call("bsink", move("x"))
        ),
        "set": builder.sequence(
            builder.let("x", block()),
            builder.let("r", call("pend", builder.use("x"))),
            builder.module_builder.set(builder.use("x"), block()),
        ),
        "mut": builder.sequence(
            builder.let("x", block()),
            builder.let("r", call("pend", builder.use("x"))),
            builder.let("w", builder.module_builder.as_(builder.use("x"), _lower_use(builder, "blk_mut"))),
        ),
        "read": builder.sequence(
            builder.let("x", block()),
            builder.let("r", call("pendm", builder.use("x"))),
            builder.let("w", builder.module_builder.as_(builder.use("x"), _lower_use(builder, "blk_ref"))),
        ),
        "pass": builder.sequence(
            builder.let("x", block()), builder.let("r", call("pend", builder.use("x"))), call("keep", move("r"))
        ),
        "typed": builder.sequence(
            builder.let("x", block()),
            builder.let("r", call("pend", builder.use("x"))),
            builder.let("q", builder.module_builder.as_(move("r"), _lower_use(builder, "prec_type"))),
        ),
        "moved": builder.sequence(
            builder.let("x", block()),
            builder.let("r", call("pend", builder.use("x"))),
            builder.let("r2", move("r")),
            builder.module_builder.set(builder.use("x"), block()),
        ),
        "branch": builder.sequence(
            builder.let("x", block()),
            builder.let("y", block()),
            builder.let("r", call("pend", builder.use("x"))),
            builder.if_only(
                builder.equal(cell(), builder.number(0)),
                builder.module_builder.set(builder.use("r"), call("pend", builder.use("y"))),
            ),
        ),
    }

    steps["escape"] = builder.sequence(
        builder.let(
            "r",
            builder.module_builder.labeled(
                "lb",
                builder.sequence(
                    builder.let("x", block()), builder.module_builder.return_to("lb", call("pend", builder.use("x")))
                ),
            ),
        ),
    )
    steps["pass_borrow"] = builder.sequence(
        builder.let("x", block()), call("msink", call("idf", builder.use("x"))), call("bsink", move("x"))
    )
    steps["escape_borrow"] = builder.sequence(
        builder.let(
            "r",
            builder.module_builder.labeled(
                "lb",
                builder.sequence(
                    builder.let("x", block()), builder.module_builder.return_to("lb", call("idf", builder.use("x")))
                ),
            ),
        ),
    )

    def owning_record():
        return builder.call(
            _lower_use(builder, "hrec_new"), builder.record(builder.entry("n", i32(1)), builder.entry("b", block()))
        )

    # the plain field assigned through the shared result (its place is a shared borrow)
    steps["wrap_set"] = builder.sequence(
        builder.let("x", owning_record()),
        builder.module_builder.set(builder.field(call("idr", builder.use("x")), "n"), i32(5)),
    )
    # the owned field passed where an owned block is taken through the mutable result (a borrow of the record's
    # field: nothing moves out of the record through a reference)
    steps["wrap_take"] = builder.sequence(
        builder.let("x", owning_record()), call("bsink", builder.field(call("idm", builder.use("x")), "b"))
    )
    # the controls: a borrow a lifetime function returns, accessed as a temporary, holds its loans as long as what
    # is reached through it lives (to the end of the statement here): the record is used again after the
    # assignment through it, after a read through it in a condition, and dropped at the end
    steps["wrap_mut"] = builder.sequence(
        builder.let("x", owning_record()),
        builder.module_builder.set(builder.field(call("idm", builder.use("x")), "n"), i32(5)),
        builder.sequence(
            builder.let("w", builder.module_builder.as_(builder.use("x"), _lower_use(builder, "hrec_ref")))
        ),
        builder.module_builder.set(builder.field(call("idm", builder.use("x")), "n"), i32(6)),
    )
    steps["wrap_read"] = builder.sequence(
        builder.let("x", owning_record()),
        builder.if_only(
            builder.equal(builder.field(call("idr", builder.use("x")), "n"), i32(1)),
            builder.module_builder.set(builder.field(call("idm", builder.use("x")), "n"), i32(2)),
        ),
        builder.let("w", builder.module_builder.as_(builder.use("x"), _lower_use(builder, "hrec_mut"))),
    )
    # a borrow binding loaded and converted to a handle over its type (a library's view of the record): the load's
    # reservation ends at the conversion, so the binding drops at its block's end and the record is used after
    steps["view"] = builder.sequence(
        builder.let("x", owning_record()),
        builder.sequence(
            builder.let("m", builder.module_builder.as_(builder.use("x"), _lower_use(builder, "hrec_mut"))),
            builder.let("v", builder.module_builder.as_(builder.use("m"), _lower_use(builder, "hrec_view"))),
            builder.module_builder.set(builder.field(builder.use("v"), "n"), i32(3)),
        ),
        builder.module_builder.set(builder.field(call("idm", builder.use("x")), "n"), i32(4)),
    )
    # a match on the result: every arm ends the result's loans, the arm binding no payload (a unit variant's) and
    # the arm whose payload binding drops alike, so the option moves out after the match
    for name, constructor, argument in [("match_unit", "ob_none", builder.tuple()), ("match_some", "ob_some", block())]:
        steps[name] = builder.sequence(
            builder.let("x", call(constructor, argument)),
            builder.match_of(
                call("ido", builder.use("x")),
                "v",
                None,
                builder.entry("some", builder.sequence()),
                builder.entry("none", builder.sequence()),
            ),
            builder.let("y", move("x")),
            builder.match_of(
                move("y"),
                "v",
                None,
                builder.entry("some", builder.sequence()),
                builder.entry(
                    "none",
                    builder.module_builder.set(cell(), builder.module_builder.operator_add(cell(), builder.number(1))),
                ),
            ),
        )
    for name, constructor, argument in [
        ("match_else", "ob_none", builder.tuple()),
        ("match_else_some", "ob_some", block()),
    ]:
        steps[name] = builder.sequence(
            builder.let("x", call(constructor, argument)),
            builder.match_of(
                call("ido", builder.use("x")), "v", builder.sequence(), builder.entry("some", builder.sequence())
            ),
            builder.let("y", move("x")),
            builder.match_of(
                move("y"),
                "v",
                None,
                builder.entry("some", builder.sequence()),
                builder.entry(
                    "none",
                    builder.module_builder.set(cell(), builder.module_builder.operator_add(cell(), builder.number(1))),
                ),
            ),
        )
    steps["match_arm"] = builder.sequence(
        builder.let("x", call("ob_none", builder.tuple())),
        builder.match_of(
            call("ido", builder.use("x")),
            "v",
            None,
            builder.entry("some", builder.sequence()),
            builder.entry(
                "none",
                builder.sequence(
                    builder.let("w", builder.module_builder.as_(builder.use("x"), _lower_use(builder, "ob_mut"))),
                    builder.module_builder.set(cell(), builder.module_builder.operator_add(cell(), builder.number(1))),
                ),
            ),
        ),
    )
    # one block as both arguments of a call: its mutable borrow and its shared one (`pair`), or two mutable ones
    # (`pairm`), are held for the call together and conflict; two blocks are two unrelated paths
    steps["overlap"] = builder.sequence(
        builder.let("x", block()), builder.let("r", call("pair", builder.use("x"), builder.use("x")))
    )
    steps["twice"] = builder.sequence(
        builder.let("x", block()), builder.let("r", call("pairm", builder.use("x"), builder.use("x")))
    )
    steps["pair2"] = builder.sequence(
        builder.let("x", block()),
        builder.let("y", block()),
        builder.let("r", call("pair", builder.use("x"), builder.use("y"))),
    )
    # a reference reached through the result and bound holds the loans: the record cannot move while it lives
    steps["wrap_bound"] = builder.sequence(
        builder.let("x", owning_record()),
        builder.let(
            "r",
            builder.module_builder.as_(
                builder.field(call("idm", builder.use("x")), "b"), _lower_use(builder, "blk_mut")
            ),
        ),
        builder.let("y", move("x")),
    )
    statements = [builder.let("fails", i32(0))]
    if error is not None:
        statements.append(steps[error])
    else:
        total = 0
        for number, (name, delta) in enumerate(RUN_STEPS, 1):
            statements.append(steps[name])
            total += delta
            statements.append(builder.if_only(builder.not_(builder.equal(cell(), builder.number(total))), fail(number)))
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    builder.entry("mod", builder.use("ll")),
                    builder.entry("params", builder.tuple()),
                    builder.entry("ty", builder.use("main_fn_t")),
                    builder.entry(
                        "body", builder.stage(builder.sequence(*statements, builder.return_(builder.use("fails"))))
                    ),
                ),
            ),
        )
    )
    top.append(root_mode_finish(IR if error is not None else mode, builder, builder.use("platform"), builder.use("ll")))
    return top
