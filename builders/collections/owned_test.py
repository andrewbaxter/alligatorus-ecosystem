"""owned_test.atz (an llvm app): a vec and a map holding values with a destructor
(destructor.atz owned blocks over `ptr(void)`); the exit status is the number of destroy calls, expected 12:
vec: pop (1, the popped binding drops), assigning through `at(0)` (1, the old element), clear (2), the owned vec's
drop (2); map: an overwriting put (1), remove (1), clear (2), the owned map's drop (1); a labeled block yielding an
owned binding's value by `move()` (1: the moved binding does not drop, the block's value does); an assignment whose
right side moves the binding out into a function yielding a fresh block (2: the moved-out value when the function
returns, the assigned one with the binding; nothing at the assignment). ERROR_ALIAS
holds a shared borrow of an element across a `push` of the vec, which must fail to compile; ERROR_TEMPORARY does the
same with an unbound element reference: the first element of a tuple whose second element pushes to the vec;
ERROR_RECEIVER calls a method on an owned temporary (a fresh vec), which would never be destroyed. IR
(owned_test_ir.atz) logs the app's llvm IR instead of building it.
"""

from .. import target_builder
from ..root_mode import APP, platform_let, root_mode_finish

EXPECTED_DESTROYS = 14
ERROR_ALIAS = "error_alias"
ERROR_TEMPORARY = "error_temporary"
ERROR_RECEIVER = "error_receiver"


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder, mode=APP):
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
    count_argument = builder.entry("type", builder.use("type_i32"))
    top.append(
        builder.let("type_pointer_i32", builder.call(builder.field(library, "pointer"), builder.use("type_i32")))
    )
    top.append(builder.let("pointer_cast", builder.field(library, "pointer_cast")))
    top.append(
        builder.let(
            "destroy_function_type",
            builder.call(
                builder.field(library, "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple(builder.use("type_pointer_void"))),
                    builder.entry("return_type", builder.use("type_void")),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "count",
            builder.call(
                builder.field(library, "allocation_dependency"),
                builder.record(builder.entry("name", builder.string("destroy_count")), count_argument),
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

    # The destroy function (a dependency) counts into the zeroed block and frees the block.
    top.append(
        builder.let(
            "destroy",
            builder.call(
                builder.field(library, "function_dependency"),
                builder.record(
                    builder.entry("name", builder.string("destroy")),
                    builder.entry("parameters", builder.tuple(builder.string("pointer"))),
                    builder.entry("type", builder.use("destroy_function_type")),
                    builder.entry(
                        "body",
                        builder.stage(
                            builder.sequence(
                                builder.module_builder.set(
                                    cell(), builder.module_builder.operator_add(cell(), builder.number(1))
                                ),
                                builder.call(
                                    builder.field(_lower_use(builder, "libc"), "free"), builder.use("pointer")
                                ),
                            )
                        ),
                    ),
                ),
            ),
        )
    )

    # The owned block type, one stage above the top: a const function's result is a value of the context
    # it ran in, so `destructor.type` takes the lifted destroy dependency, and the collections (below) take the
    # lifted owned type as their constant element type.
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
    for member in ["type", "own", "ref"]:
        top.append(builder.let("block_" + member, builder.field(builder.use("block"), member)))

    # A function taking a block owned (destroyed when it returns) and yielding a fresh one, owned by the caller.
    top.append(
        builder.let(
            "renew_function_type",
            builder.call(
                builder.field(library, "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple(builder.use("block_type"))),
                    builder.entry("return_type", builder.use("block_type")),
                ),
            ),
        )
    )
    top.append(builder.let("vec", builder.import_local("vec", "vec_llvm.atz")))
    top.append(builder.let("map", builder.import_local("map", "map_llvm.atz")))
    top.append(
        builder.let("blocks", builder.call(builder.field(builder.use("vec"), "type"), builder.use("block_type")))
    )
    top.append(builder.let("blocks_new", builder.field(builder.use("blocks"), "new")))
    top.append(
        builder.let(
            "block_map",
            builder.call(
                builder.field(builder.use("map"), "type"),
                builder.tuple(builder.use("type_i32"), builder.use("block_type")),
            ),
        )
    )
    top.append(builder.let("block_map_new", builder.field(builder.use("block_map"), "new")))

    def allocation():
        return builder.call(builder.field(_lower_use(builder, "libc"), "malloc"), builder.number(16))

    def block():
        """A fresh owned block (an owned temporary)."""
        return builder.module_builder.as_(allocation(), _lower_use(builder, "block_own"))

    top.append(
        builder.let(
            "renew",
            builder.call(
                builder.field(library, "function_dependency"),
                builder.record(
                    builder.entry("name", builder.string("renew")),
                    builder.entry("parameters", builder.tuple(builder.string("old"))),
                    builder.entry("type", builder.use("renew_function_type")),
                    builder.entry("body", builder.stage(block())),
                ),
            ),
        )
    )

    def method(binding, name, *arguments):
        return builder.call(
            builder.field(builder.use(binding), name),
            arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        )

    body = builder.sequence(
        builder.sequence(
            builder.let("blocks_vec", builder.call(_lower_use(builder, "blocks_new"), builder.tuple())),
            method("blocks_vec", "push", block()),
            method("blocks_vec", "push", block()),
            method("blocks_vec", "push", block()),
            builder.sequence(builder.let("popped", method("blocks_vec", "pop", builder.tuple()))),
            builder.module_builder.set(method("blocks_vec", "at", builder.number(0)), block()),
            # a shared borrow of an element, used (reborrowed), dropped with its block before the vec changes
            builder.sequence(
                builder.let(
                    "element_borrow",
                    builder.module_builder.as_(
                        method("blocks_vec", "at", builder.number(1)), _lower_use(builder, "block_ref")
                    ),
                ),
                builder.module_builder.as_(builder.use("element_borrow"), _lower_use(builder, "block_ref")),
            ),
            method("blocks_vec", "clear", builder.tuple()),
            method("blocks_vec", "push", block()),
            method("blocks_vec", "push", block()),
            builder.let("blocks_map", builder.call(_lower_use(builder, "block_map_new"), builder.tuple())),
            method("blocks_map", "put", builder.number(1), block()),
            method("blocks_map", "put", builder.number(1), block()),
            builder.let("removed", method("blocks_map", "remove", builder.number(1))),
            method("blocks_map", "put", builder.number(2), block()),
            method("blocks_map", "put", builder.number(3), block()),
            method("blocks_map", "clear", builder.tuple()),
            method("blocks_map", "put", builder.number(4), block()),
            builder.let(
                "yielded",
                builder.module_builder.labeled(
                    "yield_label",
                    builder.sequence(
                        builder.let("temporary", block()),
                        builder.module_builder.return_to("yield_label", method("temporary", "move", builder.tuple())),
                    ),
                ),
            ),
            # an assignment whose right side moves the binding out first: the moved value drops with the block that
            # took it (1), nothing drops at the assignment, the new value drops with the binding (1)
            builder.let("renewed", block()),
            builder.module_builder.set(
                builder.use("renewed"),
                builder.call(_lower_use(builder, "renew"), method("renewed", "move", builder.tuple())),
            ),
        ),
    )
    if mode in (ERROR_ALIAS, ERROR_TEMPORARY, ERROR_RECEIVER):
        # A borrow of an element held while the vec grows (its buffer may move) must not compile: a bound one, or a
        # reference still pending as an operand (the tuple's first element) while its sibling pushes.
        held = (
            builder.sequence(
                builder.let(
                    "element_borrow",
                    builder.module_builder.as_(
                        method("blocks_vec", "at", builder.number(0)), _lower_use(builder, "block_ref")
                    ),
                ),
                method("blocks_vec", "push", block()),
                builder.module_builder.as_(builder.use("element_borrow"), _lower_use(builder, "block_ref")),
            )
            if mode == ERROR_ALIAS
            else builder.tuple(
                method("blocks_vec", "at", builder.number(0)),
                builder.module_builder.labeled(
                    "grow",
                    builder.sequence(
                        method("blocks_vec", "push", block()),
                        builder.module_builder.return_to("grow", builder.number(0)),
                    ),
                ),
            )
        )
        bad = builder.sequence(
            builder.let("blocks_vec", builder.call(_lower_use(builder, "blocks_new"), builder.tuple())),
            method("blocks_vec", "push", block()),
            held,
        )
        if mode == ERROR_RECEIVER:
            bad = builder.call(
                builder.field(builder.call(_lower_use(builder, "blocks_new"), builder.tuple()), "push"), block()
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
                        builder.entry("type", builder.use("main_function_type")),
                        builder.entry("body", builder.stage(builder.sequence(bad, builder.return_(cell())))),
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
        return top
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
                    builder.entry("body", builder.stage(builder.sequence(body, builder.return_(cell())))),
                ),
            ),
        )
    )
    top.append(root_mode_finish(mode, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
