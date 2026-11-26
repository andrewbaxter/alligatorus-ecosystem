"""leveled_loop_test.atz: an llvm app binding a heap block (destructor.atz), a level 0 reference to it
(lifetimes.atz) and, in each round of a loop a branch leaves, a record at level 1 holding the block as a level 0
reference (destructor.leveled). The block's binding is a root in the borrow tracker and the record's binding holds
the level; their forks at the branch must still be told apart (each binding merges its own forks). Its exit status
is 0. ERROR_STRUCT_FLOOR and ERROR_ARRAY_FLOOR own a named llvm struct value `{block: level_0, value}`
and an llvm array value of `level_0` (loaded from heap memory: such values are not made from dynamic parts) as plain
owned bindings, which must fail to compile (the type holds a level 0 reference: its binding must be leveled above it;
the struct's and the array's parts answer for it, values.atz's `parts_aspect`). The app also reads a field of an owned
record `{value}` through a level 0 reference to it; ERROR_SET (leveled_test_error_set.atz) assigns that field through
the reference, which must fail to compile (a level reference is a shared borrow of its owner: nothing is assigned
through it)."""

from ..llvm.kit import Kit
from ..source_builder import entry
from . import destructor
from ..root_mode import APP, platform_let, root_mode_finish

INLINE = "inline"
ERROR_STRUCT_FLOOR = "error_struct_floor"
ERROR_ARRAY_FLOOR = "error_array_floor"
ERROR_SET = "error_set"
FLOORS = (ERROR_STRUCT_FLOOR, ERROR_ARRAY_FLOOR)


def module(builder, mode=INLINE):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    use = builder.use
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    top.append(builder.let("libc", builder.import_local("libc", "libc_hosted.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes_sys.atz")))
    top.append(
        builder.let(
            "lifetime_set",
            builder.call(
                builder.field(use("lifetimes"), "set"),
                builder.record(entry("name", builder.string("lifetime_set")), entry("count", builder.number(2))),
            ),
        )
    )
    top.append(
        builder.let(
            "level_0",
            builder.call(
                builder.field(use("lifetimes"), "at"),
                builder.record(
                    entry("set", use("lifetime_set")),
                    entry("index", builder.number(0)),
                    entry("under", use("type_pointer_void")),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "block_parts",
            builder.call(
                builder.field(use("destructor"), "type"),
                builder.record(
                    entry("under", use("type_pointer_void")),
                    entry("destroy", builder.stage(kit.library_call("libc", "free", use("self")))),
                ),
            ),
        )
    )
    top.append(builder.let("owned_block", builder.field(use("block_parts"), "own")))
    kit.dependency(top, "ignore", ["value"], ["type_i32"], "type_void", kit.return_())
    top.append(
        builder.let(
            "record_type",
            builder.call(
                kit.llvm("record"), builder.record(entry("block", use("level_0")), entry("value", use("type_i32")))
            ),
        )
    )
    top.append(
        builder.let(
            "record_parts",
            builder.call(
                builder.field(use("destructor"), "type"),
                builder.record(
                    entry("under", use("record_type")),
                    entry("destroy", builder.stage(kit.call("ignore", builder.field(use("self"), "value")))),
                ),
            ),
        )
    )
    top.append(builder.let("owned_record", builder.field(use("record_parts"), "own")))
    top.append(
        builder.let(
            "record_level_1",
            builder.field(
                builder.call(
                    builder.field(use("destructor"), "leveled"),
                    builder.record(
                        entry("type", builder.field(use("record_parts"), "type")),
                        entry("set", use("lifetime_set")),
                        entry("level", builder.number(1)),
                    ),
                ),
                "type",
            ),
        )
    )
    # an owned record `{value}` and a level 0 reference type to it
    top.append(
        builder.let("cell_type", builder.call(kit.llvm("record"), builder.record(entry("value", use("type_i32")))))
    )
    top.append(
        builder.let(
            "cell_parts",
            builder.call(
                builder.field(use("destructor"), "type"),
                builder.record(
                    entry("under", use("cell_type")),
                    entry("destroy", builder.stage(kit.call("ignore", builder.field(use("self"), "value")))),
                ),
            ),
        )
    )
    top.append(builder.let("owned_cell", builder.field(use("cell_parts"), "own")))
    top.append(
        builder.let(
            "level_0_cell",
            builder.call(
                builder.field(use("lifetimes"), "at"),
                builder.record(
                    entry("set", use("lifetime_set")),
                    entry("index", builder.number(0)),
                    entry("under", use("cell_type")),
                ),
            ),
        )
    )
    top.append(builder.let("main_function_type", kit.function_type([], "type_i32")))
    held = builder.module_builder.as_(
        builder.module_builder.as_(
            builder.record(
                entry("block", builder.module_builder.as_(use("block_owner"), kit.lower_use("level_0"))),
                entry("value", use("i")),
            ),
            kit.lower_use("owned_record"),
        ),
        kit.lower_use("record_level_1"),
    )
    if mode in FLOORS:
        # a type holding the level 0 reference, as a plain owned type: no binding of it is allowed
        if mode == ERROR_STRUCT_FLOOR:
            top.append(
                builder.let("floor_type", kit.struct_type("floor", [("block", "level_0"), ("value", "type_i32")]))
            )
        else:
            top.append(
                builder.let(
                    "floor_type",
                    builder.call(
                        kit.llvm("array"),
                        builder.record(entry("element", use("level_0")), entry("count", builder.number(2))),
                    ),
                )
            )
        top.append(builder.let("floor_pointer_type", kit.pointer_type("floor_type")))
        top.append(
            builder.let(
                "floor_parts",
                builder.call(
                    builder.field(use("destructor"), "type"),
                    builder.record(
                        entry("under", use("floor_type")),
                        entry("destroy", builder.stage(kit.call("ignore", kit.number(0, "type_i32")))),
                    ),
                ),
            )
        )
        top.append(builder.let("owned_floor", builder.field(use("floor_parts"), "own")))

    def fresh():
        return builder.module_builder.as_(
            kit.library_call("libc", "malloc", kit.number(8, "type_usize")), kit.lower_use("owned_block")
        )

    if mode in FLOORS:
        body = builder.sequence(
            builder.let(
                "floor_pointer",
                kit.cast(kit.library_call("libc", "malloc", kit.number(32, "type_usize")), "floor_pointer_type"),
            ),
            builder.let(
                "floor_value", builder.module_builder.as_(kit.at(use("floor_pointer")), kit.lower_use("owned_floor"))
            ),
            builder.return_(kit.number(0, "type_i32")),
        )
    elif mode == ERROR_SET:
        body = builder.sequence(
            *_cell_ref(builder, kit),
            kit.set(builder.field(use("cell_reference"), "value"), kit.number(2, "type_i32")),
            builder.return_(kit.number(0, "type_i32")),
        )
    else:
        body = _loop_body(builder, kit, held, fresh)
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    entry("module", use("llvm_module")),
                    entry("parameters", builder.tuple()),
                    entry("type", use("main_function_type")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), use("llvm_module")))
    return top


def _loop_body(builder, kit, held, fresh):
    """`main`'s body: the block bound with a level 0 reference to it, then in each of three rounds the held value
    bound, the round's bindings dropping at its end."""
    use = builder.use
    return builder.sequence(
        *_cell_ref(builder, kit),
        builder.if_only(
            kit.not_equal(builder.field(use("cell_reference"), "value"), builder.number(1)),
            builder.return_(kit.number(1, "type_i32")),
        ),
        builder.let("block_owner", fresh()),
        builder.let("block_reference", builder.module_builder.as_(use("block_owner"), kit.lower_use("level_0"))),
        builder.let("i", kit.number(0, "type_i32")),
        kit.loop(
            "rounds",
            builder.let("held", held),
            kit.if_(kit.greater_equal(use("i"), builder.number(3)), kit.break_("rounds")),
            kit.set(use("i"), kit.add(use("i"), builder.number(1))),
        ),
        builder.return_(kit.number(0, "type_i32")),
    )


def _cell_ref(builder, kit):
    """Statements binding an owned record `cell` (`{value: 1}`) and `cell_reference`, a level 0 reference to it."""
    use = builder.use
    return [
        builder.let(
            "cell",
            builder.module_builder.as_(
                builder.module_builder.as_(
                    builder.record(entry("value", kit.number(1, "type_i32"))), kit.lower_use("cell_type")
                ),
                kit.lower_use("owned_cell"),
            ),
        ),
        builder.let("cell_reference", builder.module_builder.as_(use("cell"), kit.lower_use("level_0_cell"))),
    ]
