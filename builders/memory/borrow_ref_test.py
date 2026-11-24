"""borrow-ref-test.atz: an llvm app checking that a borrow refers to the place it
borrows (writes through a mutable borrow reach that place, whoever holds the borrow). The exit status is 0, else the
number of the first check that failed:
1. an owned local i32 (`destructor.local`: borrows come only from owned values) assigned through a local mutable
   borrow of it;
2. an owned local record's field assigned in a function taking a mutable borrow of the record (`set_value`);
3. an owned local i32 assigned in a function taking a mutable borrow of it (`set_i32`);
4. a function reading through a shared borrow sees the caller's current value (`get_value` after 2);
5-7. an owned block (destructor.atz, counting its destroys) replaced in a function taking a mutable borrow of it
   (`swap`, marking the new block 42): the old block destroyed there, once (count 1); the caller's binding holds the
   new block (its mark read back), which drops once at the end of its scope (count 2: no block destroyed twice);
8. a record owned through a lifetime set (`lifetimes.own`), a field assigned, read through a level reference
`record_level_0` to it
   (a level reference is the address of the owner's place; it is a shared borrow: nothing is assigned through it,
   memory/leveled-test-err-set).
"""

from .. import target_builder

from ..llvm.app import typed_function_dependency
from ..root_mode import APP, platform_let, root_mode_finish


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder):
    top = []
    top.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    top.append(builder.let("llvm_module", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
    top.append(builder.let("heap", builder.import_local("libc", "libc-hosted.atz")))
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

    top.append(
        typed_function_dependency(
            builder,
            library,
            "destroy",
            ["pointer"],
            ["type_pointer_void"],
            "type_void",
            builder.sequence(
                builder.module_builder.set(cell(), builder.module_builder.operator_add(cell(), builder.number(1))),
                builder.call(builder.field(_lower_use(builder, "heap"), "free"), builder.use("pointer")),
            ),
        )
    )
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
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
    for name, field in [("block_type", "type"), ("block_owned", "own"), ("block_mutable", "mut")]:
        top.append(builder.let(name, builder.field(builder.use("block"), field)))
    top.append(
        builder.let(
            "record_type",
            builder.call(
                builder.field(library, "record"),
                builder.record(
                    builder.entry("value", builder.use("type_i32")), builder.entry("mark", builder.use("type_i32"))
                ),
            ),
        )
    )
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes-sys.atz")))
    # the owned locals the checks lend by reference (a plain value never converts to a borrow)
    for name, of in [("i32_owned_local", "type_i32"), ("record_owned_local", "record_type")]:
        top.append(
            builder.let(
                name,
                builder.field(builder.call(builder.field(builder.use("destructor"), "local"), builder.use(of)), "own"),
            )
        )
    for name, of in [
        ("record_reference", ("ref_type", "record_type")),
        ("record_mutable", ("mut_type", "record_type")),
        ("i32_mutable", ("mut_type", "type_i32")),
    ]:
        top.append(builder.let(name, builder.call(builder.field(builder.use("lifetimes"), of[0]), builder.use(of[1]))))
    top.append(
        builder.let(
            "lifetime_set",
            builder.call(
                builder.field(builder.use("lifetimes"), "set"),
                builder.record(builder.entry("name", builder.string("b")), builder.entry("count", builder.number(1))),
            ),
        )
    )
    top.append(
        builder.let(
            "record_owned",
            builder.call(
                builder.field(builder.use("lifetimes"), "own"),
                builder.record(
                    builder.entry("set", builder.use("lifetime_set")),
                    builder.entry("under", builder.use("record_type")),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "record_level_0",
            builder.call(
                builder.field(builder.use("lifetimes"), "at"),
                builder.record(
                    builder.entry("set", builder.use("lifetime_set")),
                    builder.entry("index", builder.number(0)),
                    builder.entry("under", builder.use("record_type")),
                ),
            ),
        )
    )

    def i32(value):
        return builder.module_builder.as_(builder.number(value), _lower_use(builder, "type_i32"))

    def block():
        # the test's counted resource: a block adopted by the destructor type under test
        return builder.module_builder.as_(
            builder.call(builder.field(_lower_use(builder, "heap"), "malloc"), builder.number(16)),
            _lower_use(builder, "block_owned"),
        )

    def function_dependency(name, parameters, types, result_type, body_):
        top.append(typed_function_dependency(builder, library, name, parameters, types, result_type, body_))

    function_dependency(
        "set_value",
        ["borrow", "value"],
        ["record_mutable", "type_i32"],
        "type_void",
        builder.module_builder.set(builder.field(builder.use("borrow"), "value"), builder.use("value")),
    )
    function_dependency(
        "set_i32",
        ["borrow", "value"],
        ["i32_mutable", "type_i32"],
        "type_void",
        builder.module_builder.set(builder.use("borrow"), builder.use("value")),
    )
    function_dependency(
        "get_value",
        ["borrow"],
        ["record_reference"],
        "type_i32",
        builder.sequence(builder.return_(builder.field(builder.use("borrow"), "value"))),
    )

    def marker(block):
        """The first i32 of the block `block` (a load of an owned binding)."""
        return target_builder.pointer_at(
            builder,
            target_builder.convert(
                builder,
                _lower_use(builder, "pointer_cast"),
                target_builder.sys_raw(
                    builder, block, builder.lower(builder.field(builder.use("destructor"), "raw_key"))
                ),
                _lower_use(builder, "type_pointer_i32"),
            ),
            builder.number(0),
        )

    function_dependency(
        "swap",
        ["slot"],
        ["block_mutable"],
        "type_void",
        builder.sequence(
            builder.let("new_block", block()),
            builder.module_builder.set(marker(builder.use("new_block")), i32(42)),
            builder.module_builder.set(
                builder.use("slot"), builder.call(builder.field(builder.use("new_block"), "move"), builder.tuple())
            ),
        ),
    )

    numbers = iter(range(1, 100))

    def check(condition):
        """The first failed check's number is the status."""
        number = next(numbers)
        return builder.if_only(
            builder.module_builder.operator_and(
                builder.not_(condition), builder.equal(builder.use("fails"), builder.number(0))
            ),
            builder.module_builder.set(builder.use("fails"), i32(number)),
        )

    statements = [
        builder.let("fails", i32(0)),
        builder.sequence(
            builder.let("number", builder.module_builder.as_(i32(1), _lower_use(builder, "i32_owned_local"))),
            builder.sequence(
                builder.let(
                    "number_borrow",
                    builder.module_builder.as_(builder.use("number"), _lower_use(builder, "i32_mutable")),
                ),
                builder.module_builder.set(builder.use("number_borrow"), i32(2)),
            ),
            check(builder.equal(builder.use("number"), builder.number(2))),
        ),
        builder.sequence(
            builder.let(
                "record",
                builder.module_builder.as_(
                    builder.module_builder.as_(
                        builder.record(builder.entry("value", i32(1)), builder.entry("mark", i32(9))),
                        _lower_use(builder, "record_type"),
                    ),
                    _lower_use(builder, "record_owned_local"),
                ),
            ),
            builder.call(_lower_use(builder, "set_value"), builder.tuple(builder.use("record"), i32(5))),
            builder.let("integer", builder.module_builder.as_(i32(1), _lower_use(builder, "i32_owned_local"))),
            builder.call(_lower_use(builder, "set_i32"), builder.tuple(builder.use("integer"), i32(7))),
            check(builder.equal(builder.field(builder.use("record"), "value"), builder.number(5))),
            check(builder.equal(builder.use("integer"), builder.number(7))),
            check(
                builder.equal(builder.call(_lower_use(builder, "get_value"), builder.use("record")), builder.number(5))
            ),
        ),
        builder.sequence(
            builder.let("owned", block()),
            builder.module_builder.set(marker(builder.use("owned")), i32(1)),
            builder.call(_lower_use(builder, "swap"), builder.use("owned")),
            check(builder.equal(cell(), builder.number(1))),
            check(builder.equal(marker(builder.use("owned")), builder.number(42))),
        ),
        check(builder.equal(cell(), builder.number(2))),
        builder.sequence(
            builder.let(
                "record_owner",
                builder.module_builder.as_(
                    builder.record(builder.entry("value", i32(1)), builder.entry("mark", i32(9))),
                    _lower_use(builder, "record_owned"),
                ),
            ),
            builder.module_builder.set(builder.field(builder.use("record_owner"), "value"), i32(6)),
            builder.let(
                "level_reference",
                builder.module_builder.as_(builder.use("record_owner"), _lower_use(builder, "record_level_0")),
            ),
            check(builder.equal(builder.field(builder.use("level_reference"), "value"), builder.number(6))),
        ),
    ]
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
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
