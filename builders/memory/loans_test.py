"""loans_test.atz (an llvm app): owned results of lifetime functions (lifetimes.atz's
`call_of`) holding loans on their borrowed arguments (an owned value whose type holds loans, destructor.atz). A
block (destructor.atz, a destroy counting into a cell) is passed to `hold_shared`, a lifetime function taking a shared
borrow of it and returning an owned record holding its plain pointer, or to `hold_mutable`, the same over a mutable
borrow; each step is bound in a sequence of its own and checked against the destroy count it must leave: the exit status
is 0, else the number of the first step whose count was wrong. The steps: a result held while its block lives, results
bound in each round of a loop a branch leaves, a result moved to another binding, a result reassigned with another
over the same block, in one branch only, a result as a temporary, the block moved out once the result is dropped, a
borrow result of `identity_block` (returning its mutable borrow) passed to a plain function and the block moved out
after the call (the call borrows it for its duration only); matches on the borrow `identity_option` returns of an owned
option of blocks (a reference without a root, its loans on the option): every arm ends them, the `none` arm (its unit
payload reaches nothing) and the `some` arm (its payload binding drops), with and without a fallback, so the option
moves out after the match (`match_*`), and the `none` arm borrows the option mutably again inside the match
(`match_arm`).

ERROR_<step> builds one step that must fail to compile: the block moved out while a result lives (`move`),
reassigned (`set`) or borrowed mutably (`mut`) while a result holds a shared loan on it, read while a result holds a
mutable loan on it (`read`), a result passed where an owned record without its loans is taken (`pass`) or bound as
that type (`typed`), the block reassigned while a result moved on from the first still lives (`moved`), a result
reassigned with one over another block in one branch only (`branch`), and a result carried out of the block holding
its argument (`escape`: the block drops while the result, whose loans were registered at the call, lives), as is a
borrow result of a lifetime function (`escape_borrow`: `identity_block`, returning its mutable borrow); through the
borrow a lifetime function returns of a record (a reference without a root), its plain field assigned through the shared
one (`wrap_set`) and its owned field passed where an owned block is taken (`wrap_take`: a borrow of the field); a call's
argument borrows coexist (each is held for the call, as every target's call holds them), so one block passed to `pair`
(a mutable borrow and a shared one) as both arguments (`overlap`), or to `pair_mutable` (two mutable borrows) twice
(`twice`), is refused, while two blocks passed to `pair` build and run (`pair2`).
"""

from .. import target_builder
from ..llvm.app import lifetime_function_dependencies, typed_function_dependency
from ..root_mode import APP, IR, platform_let, root_mode_finish

ERROR_STEPS = [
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
    error = mode.removeprefix("error_") if mode.startswith("error_") else None
    top = []
    top.append(builder.let("llvm", builder.import_local("llvm", "llvm_ir_22.atz")))
    top.append(builder.let("llvm_module", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
    top.append(builder.let("libc", builder.import_local("libc", "libc_hosted.atz")))
    library = builder.use("llvm")
    for type_name in ["i32", "void"]:
        top.append(builder.let("type_" + type_name, builder.field(library, type_name)))
    top.append(
        builder.let("type_pointer_void", builder.call(builder.field(library, "pointer"), builder.use("type_void")))
    )
    top.append(
        builder.let("type_pointer_i32", builder.call(builder.field(library, "pointer"), builder.use("type_i32")))
    )
    top.append(builder.let("pointer_cast", builder.field(library, "pointer_cast")))
    top.append(
        builder.let(
            "main_function_type",
            builder.call(
                builder.field(library, "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple()), builder.entry("return_type", builder.use("type_i32"))
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "count",
            builder.call(
                builder.field(library, "allocation_dependency"),
                builder.record(
                    builder.entry("name", builder.string("destroy_count")),
                    builder.entry("type", builder.use("type_i32")),
                ),
            ),
        )
    )

    def cell():
        return target_builder.pointer_at(
            builder,
            target_builder.convert(
                builder,
                _lower_use(builder, "pointer_cast"),
                builder.call(_lower_use(builder, "count"), builder.tuple()),
                _lower_use(builder, "type_pointer_i32"),
            ),
            builder.number(0),
        )

    def function_dependency(name, parameters, parameter_types, result_type, body_):
        return typed_function_dependency(builder, library, name, parameters, parameter_types, result_type, body_)

    top.append(
        function_dependency(
            "destroy",
            ["pointer"],
            ["type_pointer_void"],
            "type_void",
            builder.sequence(
                builder.module_builder.set(cell(), builder.module_builder.operator_add(cell(), builder.number(1))),
                builder.call(builder.field(_lower_use(builder, "libc"), "free"), builder.use("pointer")),
            ),
        )
    )
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")))
    top.append(
        builder.let(
            "block",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("type_pointer_void")),
                    builder.entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("destroy")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    for name, field in [
        ("block_type", "type"),
        ("block_owned", "own"),
        ("block_reference", "ref"),
        ("block_mutable", "mut"),
    ]:
        top.append(builder.let(name, builder.field(builder.use("block"), field)))
    # the result: an owned record holding the block's plain pointer (the loan keeps the block alive)
    top.append(
        builder.let(
            "record_type",
            builder.call(
                builder.field(library, "record"),
                builder.record(
                    builder.entry("pointer", builder.use("type_pointer_void")),
                    builder.entry("number", builder.use("type_i32")),
                ),
            ),
        )
    )
    top.append(function_dependency("record_sink", ["sunk"], ["record_type"], "type_void", builder.sequence()))
    top.append(
        builder.let(
            "result_record",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("record_type")),
                    builder.entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("record_sink")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    for name, field in [("result_record_type", "type"), ("result_record_owned", "own")]:
        top.append(builder.let(name, builder.field(builder.use("result_record"), field)))
    top.append(function_dependency("block_sink", ["sunk"], ["block_type"], "type_void", builder.sequence()))
    top.append(function_dependency("keep", ["sunk"], ["result_record_type"], "type_void", builder.sequence()))
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes_sys.atz")))

    def result(block_borrow):
        return builder.sequence(
            builder.return_(
                builder.module_builder.as_(
                    builder.record(
                        builder.entry(
                            "pointer",
                            target_builder.sys_raw(
                                builder,
                                block_borrow,
                                builder.lower(builder.field(builder.use("destructor"), "raw_key")),
                            ),
                        ),
                        builder.entry(
                            "number", builder.module_builder.as_(builder.number(1), _lower_use(builder, "type_i32"))
                        ),
                    ),
                    _lower_use(builder, "result_record_owned"),
                )
            )
        )

    top.extend(
        lifetime_function_dependencies(
            builder,
            library,
            builder.use("lifetimes"),
            "hold_shared",
            ["block_borrow"],
            ["block_reference"],
            "result_record_type",
            result(builder.use("block_borrow")),
        )
    )
    top.extend(
        lifetime_function_dependencies(
            builder,
            library,
            builder.use("lifetimes"),
            "hold_mutable",
            ["block_borrow"],
            ["block_mutable"],
            "result_record_type",
            result(builder.use("block_borrow")),
        )
    )
    top.extend(
        lifetime_function_dependencies(
            builder,
            library,
            builder.use("lifetimes"),
            "identity_block",
            ["block_borrow"],
            ["block_mutable"],
            "block_mutable",
            builder.sequence(builder.return_(builder.use("block_borrow"))),
        )
    )
    # two borrowed parameters: a mutable one and a shared one, and two mutable ones (the call's holds of its
    # argument borrows coexist, so both over one block are refused)
    top.extend(
        lifetime_function_dependencies(
            builder,
            library,
            builder.use("lifetimes"),
            "pair",
            ["first", "second"],
            ["block_mutable", "block_reference"],
            "result_record_type",
            result(builder.use("first")),
        )
    )
    top.extend(
        lifetime_function_dependencies(
            builder,
            library,
            builder.use("lifetimes"),
            "pair_mutable",
            ["first", "second"],
            ["block_mutable", "block_mutable"],
            "result_record_type",
            result(builder.use("first")),
        )
    )
    top.append(function_dependency("mutable_sink", ["sunk"], ["block_mutable"], "type_void", builder.sequence()))
    # a record of a plain field and an owned one, and lifetime functions returning their borrow of it (references
    # without a root: what is reached through them is wrapped at the borrow's kind)
    top.append(builder.let("record", builder.import_local("record", "record_llvm.atz")))
    top.append(
        builder.let(
            "holding_record",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(
                    builder.entry(
                        "fields",
                        builder.record(
                            builder.entry("number", builder.use("type_i32")),
                            builder.entry("block", builder.use("block_type")),
                        ),
                    )
                ),
            ),
        )
    )
    for name, field in [
        ("holding_record_new", "new"),
        ("holding_record_reference", "ref"),
        ("holding_record_mutable", "mut"),
    ]:
        top.append(builder.let(name, builder.field(builder.use("holding_record"), field)))
    # a library's handle type over the record's mutable borrow (view_test_library_llvm.atz)
    top.append(builder.let("view", builder.import_local("view", "view_test_library_llvm.atz")))
    top.append(
        builder.let(
            "holding_record_view",
            builder.call(builder.field(builder.use("view"), "of"), builder.use("holding_record_mutable")),
        )
    )
    top.extend(
        lifetime_function_dependencies(
            builder,
            library,
            builder.use("lifetimes"),
            "identity_reference",
            ["borrow"],
            ["holding_record_reference"],
            "holding_record_reference",
            builder.sequence(builder.return_(builder.use("borrow"))),
        )
    )
    top.extend(
        lifetime_function_dependencies(
            builder,
            library,
            builder.use("lifetimes"),
            "identity_mutable",
            ["borrow"],
            ["holding_record_mutable"],
            "holding_record_mutable",
            builder.sequence(builder.return_(builder.use("borrow"))),
        )
    )

    # an option of blocks and a lifetime function returning its mutable borrow (a reference without a root: a match on
    # the result reaches the payload through it)
    top.append(builder.let("option", builder.import_local("option", "option_llvm.atz")))
    top.append(
        builder.let(
            "block_option", builder.call(builder.field(builder.use("option"), "type"), builder.use("block_type"))
        )
    )
    for name, field in [("block_option_some", "some"), ("block_option_none", "none"), ("block_option_mutable", "mut")]:
        top.append(builder.let(name, builder.field(builder.use("block_option"), field)))
    top.extend(
        lifetime_function_dependencies(
            builder,
            library,
            builder.use("lifetimes"),
            "identity_option",
            ["option_borrow"],
            ["block_option_mutable"],
            "block_option_mutable",
            builder.sequence(builder.return_(builder.use("option_borrow"))),
        )
    )

    def block():
        return builder.module_builder.as_(
            builder.call(builder.field(_lower_use(builder, "libc"), "malloc"), builder.number(16)),
            _lower_use(builder, "block_owned"),
        )

    def i32(value):
        return builder.module_builder.as_(builder.number(value), _lower_use(builder, "type_i32"))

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
        "hold": builder.sequence(
            builder.let("owned", block()), builder.let("result", call("hold_shared", builder.use("owned")))
        ),
        "loop": builder.sequence(
            builder.let("owned", block()), rounds(builder.let("result", call("hold_shared", builder.use("owned"))))
        ),
        "moveon": builder.sequence(
            builder.let("owned", block()),
            builder.let("result", call("hold_shared", builder.use("owned"))),
            builder.let("moved_result", move("result")),
        ),
        "reset": builder.sequence(
            builder.let("owned", block()),
            builder.let("result", call("hold_shared", builder.use("owned"))),
            builder.module_builder.set(builder.use("result"), call("hold_shared", builder.use("owned"))),
        ),
        "branch1": builder.sequence(
            builder.let("owned", block()),
            builder.let("result", call("hold_shared", builder.use("owned"))),
            builder.if_only(
                builder.equal(cell(), builder.number(4)),
                builder.module_builder.set(builder.use("result"), call("hold_shared", builder.use("owned"))),
            ),
        ),
        "tmp": builder.sequence(builder.let("owned", block()), call("hold_shared", builder.use("owned"))),
        "after": builder.sequence(
            builder.let("owned", block()),
            builder.sequence(builder.let("result", call("hold_mutable", builder.use("owned")))),
            call("block_sink", move("owned")),
        ),
        # the errors
        "move": builder.sequence(
            builder.let("owned", block()),
            builder.let("result", call("hold_shared", builder.use("owned"))),
            call("block_sink", move("owned")),
        ),
        "set": builder.sequence(
            builder.let("owned", block()),
            builder.let("result", call("hold_shared", builder.use("owned"))),
            builder.module_builder.set(builder.use("owned"), block()),
        ),
        "mut": builder.sequence(
            builder.let("owned", block()),
            builder.let("result", call("hold_shared", builder.use("owned"))),
            builder.let(
                "borrow", builder.module_builder.as_(builder.use("owned"), _lower_use(builder, "block_mutable"))
            ),
        ),
        "read": builder.sequence(
            builder.let("owned", block()),
            builder.let("result", call("hold_mutable", builder.use("owned"))),
            builder.let(
                "borrow", builder.module_builder.as_(builder.use("owned"), _lower_use(builder, "block_reference"))
            ),
        ),
        "pass": builder.sequence(
            builder.let("owned", block()),
            builder.let("result", call("hold_shared", builder.use("owned"))),
            call("keep", move("result")),
        ),
        "typed": builder.sequence(
            builder.let("owned", block()),
            builder.let("result", call("hold_shared", builder.use("owned"))),
            builder.let("typed", builder.module_builder.as_(move("result"), _lower_use(builder, "result_record_type"))),
        ),
        "moved": builder.sequence(
            builder.let("owned", block()),
            builder.let("result", call("hold_shared", builder.use("owned"))),
            builder.let("moved_result", move("result")),
            builder.module_builder.set(builder.use("owned"), block()),
        ),
        "branch": builder.sequence(
            builder.let("owned", block()),
            builder.let("other", block()),
            builder.let("result", call("hold_shared", builder.use("owned"))),
            builder.if_only(
                builder.equal(cell(), builder.number(0)),
                builder.module_builder.set(builder.use("result"), call("hold_shared", builder.use("other"))),
            ),
        ),
    }

    steps["escape"] = builder.sequence(
        builder.let(
            "result",
            builder.module_builder.labeled(
                "escaping",
                builder.sequence(
                    builder.let("owned", block()),
                    builder.module_builder.return_to("escaping", call("hold_shared", builder.use("owned"))),
                ),
            ),
        ),
    )
    steps["pass_borrow"] = builder.sequence(
        builder.let("owned", block()),
        call("mutable_sink", call("identity_block", builder.use("owned"))),
        call("block_sink", move("owned")),
    )
    steps["escape_borrow"] = builder.sequence(
        builder.let(
            "result",
            builder.module_builder.labeled(
                "escaping",
                builder.sequence(
                    builder.let("owned", block()),
                    builder.module_builder.return_to("escaping", call("identity_block", builder.use("owned"))),
                ),
            ),
        ),
    )

    def owning_record():
        return builder.call(
            _lower_use(builder, "holding_record_new"),
            builder.record(builder.entry("number", i32(1)), builder.entry("block", block())),
        )

    # the plain field assigned through the shared result (its place is a shared borrow)
    steps["wrap_set"] = builder.sequence(
        builder.let("owned", owning_record()),
        builder.module_builder.set(builder.field(call("identity_reference", builder.use("owned")), "number"), i32(5)),
    )
    # the owned field passed where an owned block is taken through the mutable result (a borrow of the record's
    # field: nothing moves out of the record through a reference)
    steps["wrap_take"] = builder.sequence(
        builder.let("owned", owning_record()),
        call("block_sink", builder.field(call("identity_mutable", builder.use("owned")), "block")),
    )
    # the controls: a borrow a lifetime function returns, accessed as a temporary, holds its loans as long as what
    # is reached through it lives (to the end of the statement here): the record is used again after the
    # assignment through it, after a read through it in a condition, and dropped at the end
    steps["wrap_mut"] = builder.sequence(
        builder.let("owned", owning_record()),
        builder.module_builder.set(builder.field(call("identity_mutable", builder.use("owned")), "number"), i32(5)),
        builder.sequence(
            builder.let(
                "borrow",
                builder.module_builder.as_(builder.use("owned"), _lower_use(builder, "holding_record_reference")),
            )
        ),
        builder.module_builder.set(builder.field(call("identity_mutable", builder.use("owned")), "number"), i32(6)),
    )
    steps["wrap_read"] = builder.sequence(
        builder.let("owned", owning_record()),
        builder.if_only(
            builder.equal(builder.field(call("identity_reference", builder.use("owned")), "number"), i32(1)),
            builder.module_builder.set(builder.field(call("identity_mutable", builder.use("owned")), "number"), i32(2)),
        ),
        builder.let(
            "borrow", builder.module_builder.as_(builder.use("owned"), _lower_use(builder, "holding_record_mutable"))
        ),
    )
    # a borrow binding loaded and converted to a handle over its type (a library's view of the record): the load's
    # reservation ends at the conversion, so the binding drops at its block's end and the record is used after
    steps["view"] = builder.sequence(
        builder.let("owned", owning_record()),
        builder.sequence(
            builder.let(
                "mutable_borrow",
                builder.module_builder.as_(builder.use("owned"), _lower_use(builder, "holding_record_mutable")),
            ),
            builder.let(
                "handle",
                builder.module_builder.as_(builder.use("mutable_borrow"), _lower_use(builder, "holding_record_view")),
            ),
            builder.module_builder.set(builder.field(builder.use("handle"), "number"), i32(3)),
        ),
        builder.module_builder.set(builder.field(call("identity_mutable", builder.use("owned")), "number"), i32(4)),
    )
    # a match on the result: every arm ends the result's loans, the arm binding no payload (a unit variant's) and
    # the arm whose payload binding drops alike, so the option moves out after the match
    for name, constructor, argument in [
        ("match_unit", "block_option_none", builder.tuple()),
        ("match_some", "block_option_some", block()),
    ]:
        steps[name] = builder.sequence(
            builder.let("owned", call(constructor, argument)),
            builder.match_of(
                call("identity_option", builder.use("owned")),
                "payload",
                None,
                builder.entry("some", builder.sequence()),
                builder.entry("none", builder.sequence()),
            ),
            builder.let("other", move("owned")),
            builder.match_of(
                move("other"),
                "payload",
                None,
                builder.entry("some", builder.sequence()),
                builder.entry(
                    "none",
                    builder.module_builder.set(cell(), builder.module_builder.operator_add(cell(), builder.number(1))),
                ),
            ),
        )
    for name, constructor, argument in [
        ("match_else", "block_option_none", builder.tuple()),
        ("match_else_some", "block_option_some", block()),
    ]:
        steps[name] = builder.sequence(
            builder.let("owned", call(constructor, argument)),
            builder.match_of(
                call("identity_option", builder.use("owned")),
                "payload",
                builder.sequence(),
                builder.entry("some", builder.sequence()),
            ),
            builder.let("other", move("owned")),
            builder.match_of(
                move("other"),
                "payload",
                None,
                builder.entry("some", builder.sequence()),
                builder.entry(
                    "none",
                    builder.module_builder.set(cell(), builder.module_builder.operator_add(cell(), builder.number(1))),
                ),
            ),
        )
    steps["match_arm"] = builder.sequence(
        builder.let("owned", call("block_option_none", builder.tuple())),
        builder.match_of(
            call("identity_option", builder.use("owned")),
            "payload",
            None,
            builder.entry("some", builder.sequence()),
            builder.entry(
                "none",
                builder.sequence(
                    builder.let(
                        "borrow",
                        builder.module_builder.as_(builder.use("owned"), _lower_use(builder, "block_option_mutable")),
                    ),
                    builder.module_builder.set(cell(), builder.module_builder.operator_add(cell(), builder.number(1))),
                ),
            ),
        ),
    )
    # one block as both arguments of a call: its mutable borrow and its shared one (`pair`), or two mutable ones
    # (`pairm`), are held for the call together and conflict; two blocks are two unrelated paths
    steps["overlap"] = builder.sequence(
        builder.let("owned", block()), builder.let("result", call("pair", builder.use("owned"), builder.use("owned")))
    )
    steps["twice"] = builder.sequence(
        builder.let("owned", block()),
        builder.let("result", call("pair_mutable", builder.use("owned"), builder.use("owned"))),
    )
    steps["pair2"] = builder.sequence(
        builder.let("owned", block()),
        builder.let("other", block()),
        builder.let("result", call("pair", builder.use("owned"), builder.use("other"))),
    )
    # a reference reached through the result and bound holds the loans: the record cannot move while it lives
    steps["wrap_bound"] = builder.sequence(
        builder.let("owned", owning_record()),
        builder.let(
            "result",
            builder.module_builder.as_(
                builder.field(call("identity_mutable", builder.use("owned")), "block"),
                _lower_use(builder, "block_mutable"),
            ),
        ),
        builder.let("other", move("owned")),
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
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    builder.entry("module", builder.use("llvm_module")),
                    builder.entry("parameters", builder.tuple()),
                    builder.entry("type", builder.use("main_function_type")),
                    builder.entry(
                        "body", builder.stage(builder.sequence(*statements, builder.return_(builder.use("fails"))))
                    ),
                ),
            ),
        )
    )
    top.append(
        root_mode_finish(
            IR if error is not None else mode, builder, builder.use("platform"), builder.use("llvm_module")
        )
    )
    return top
