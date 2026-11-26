"""leveled_test.atz: an llvm app owning a heap block (libc's malloc, destructor.atz; its destroy counts into a cell and
frees it) and keeping a level reference to it in a record (record_llvm.atz) bound as a leveled type
(`destructor.leveled`); its exit status is the number of destroy calls, expected 1. APP binds the block `owner`, a
record `holder` at level 1 holding `owner as level_0` (the binding `owner` takes level 0) and a copy of that reference,
and lets them drop in order. ERROR_DROP (leveled_test_error_drop.atz) moves `owner` out while `holder` is alive, which
must fail to compile (an owner of level 0 dropped while a value of level 1 is alive). ERROR_LEVEL
(leveled_test_error_level.atz) declares the record at level 0, not above its field's level, which must fail to compile.
A level reference carries its root's provenance (its view, a borrow): ERROR_RETURN returns a block-local owner
`level_0_owner` as `level_0` from a plain function, ERROR_CARRY carries `level_0_owner as level_0` out of the labeled
block that drops `level_0_owner`, ERROR_FRAME passes `level_0_owner as level_0` to a coroutine's `new` (the frame keeps
it past the call); each must fail to compile. LAND (leveled_test_land.atz) lands level references of two levels at one
`if` (the level type's `merge`): two more blocks `level_0_owner` (level 0) and `level_1_owner` (level 1, both assigned
before the `if`: a level is assigned in every branch or none), `landing_0 = if c { level_0_owner as level_0 } else {
level_1_owner as level_1 }` and `landing_1 = if c { level_1_owner as level_1 } else { level_0_owner as level_0 }`, each
bound as `level_1` (a landing's reference lives as long as the shorter-lived arm: the higher level, 1); the exit status
is 3. ERROR_LAND binds `landing_0` as the landing yields it and keeps it where level 1 is too short (a record whose
field is `level_0`), which must fail to compile. READONLY (leveled_test_readonly.atz) adds a block `level_0_owner` at
level 0 of a second set `second_lifetime_set` (`second_level_0`/`second_level_1`) and a level 1 view of it
(`level_0_owner as second_level_0 as second_level_1`: a level reference converts to a higher level) bound as a read-only
type over `second_level_1` (readonly.atz: a wrapper binding over the level binding, the only holder of a level of
`second_lifetime_set`) and runs as APP does (exit status 2); ERROR_READONLY_DROP moves `level_0_owner` out while that
wrapped level 1 reference is alive, which must fail to compile (the wrapper forwards the levels its inner holds).
ERROR_PART_DROP binds the level 1 view as a part of a tuple (the target's composite binding, its parts bound part by
part) and moves `level_0_owner` out while it is alive, which must fail to compile (a set's release scans the parts of a
composite). The error modes log the rendered IR instead of building."""

from .. import target_builder
from ..llvm.app import frame_dependency, module_function, typed_function_dependency
from ..root_mode import APP, IR, platform_let, root_mode_finish

ERROR_DROP = "error_drop"
ERROR_LEVEL = "error_level"
ERROR_RETURN = "error_return"
ERROR_CARRY = "error_carry"
ERROR_FRAME = "error_frame"
LAND = "land"
ERROR_LAND = "error_land"
READONLY = "readonly"
ERROR_READONLY_DROP = "error_readonly_drop"
ERROR_PART_DROP = "error_part_drop"
EXPECTED_DESTROYS = 1


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder, mode):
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
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes_sys.atz")))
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
            "level_0",
            builder.call(
                builder.field(builder.use("lifetimes"), "at"),
                builder.record(
                    builder.entry("set", builder.use("lifetime_set")),
                    builder.entry("index", builder.number(0)),
                    builder.entry("under", builder.use("type_pointer_void")),
                ),
            ),
        )
    )

    top.append(
        builder.let(
            "level_1",
            builder.call(
                builder.field(builder.use("lifetimes"), "at"),
                builder.record(
                    builder.entry("set", builder.use("lifetime_set")),
                    builder.entry("index", builder.number(1)),
                    builder.entry("under", builder.use("type_pointer_void")),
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

    # The block's destroy: counted, then freed.
    top.append(
        typed_function_dependency(
            builder,
            library,
            "release",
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
            "owned_parts",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("type_pointer_void")),
                    builder.entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("release")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("owned_block", builder.field(builder.use("owned_parts"), "own")))
    top.append(builder.let("record", builder.import_local("record", "record_llvm.atz")))
    top.append(
        builder.let(
            "record_parts",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(
                    builder.entry("fields", builder.record(builder.entry("reference", builder.use("level_0"))))
                ),
            ),
        )
    )
    top.append(builder.let("record_type", builder.field(builder.use("record_parts"), "type")))
    top.append(builder.let("record_new", builder.field(builder.use("record_parts"), "new")))
    # The record as an owned type at level 1 (ERROR_LEVEL: at level 0, not above its field's level).
    top.append(
        builder.let(
            "record_leveled",
            builder.call(
                builder.field(builder.use("destructor"), "leveled"),
                builder.record(
                    builder.entry("type", builder.use("record_type")),
                    builder.entry("set", builder.use("lifetime_set")),
                    builder.entry("level", builder.number(0 if mode == ERROR_LEVEL else 1)),
                ),
            ),
        )
    )
    top.append(builder.let("record_leveled_type", builder.field(builder.use("record_leveled"), "type")))
    if mode in (READONLY, ERROR_READONLY_DROP, ERROR_PART_DROP):
        # a second set, `second_lifetime_set`: the wrapped reference is its only level 1 holder
        top.append(
            builder.let(
                "second_lifetime_set",
                builder.call(
                    builder.field(builder.use("lifetimes"), "set"),
                    builder.record(
                        builder.entry("name", builder.string("second_lifetime_set")),
                        builder.entry("count", builder.number(2)),
                    ),
                ),
            )
        )
        for i in [0, 1]:
            top.append(
                builder.let(
                    "second_level_" + str(i),
                    builder.call(
                        builder.field(builder.use("lifetimes"), "at"),
                        builder.record(
                            builder.entry("set", builder.use("second_lifetime_set")),
                            builder.entry("index", builder.number(i)),
                            builder.entry("under", builder.use("type_pointer_void")),
                        ),
                    ),
                )
            )
    if mode in (READONLY, ERROR_READONLY_DROP):
        top.append(builder.let("readonly", builder.import_local("readonly", "readonly.atz")))
        top.append(
            builder.let(
                "readonly_second_level_1",
                builder.call(builder.field(builder.use("readonly"), "type"), builder.use("second_level_1")),
            )
        )

    def owned_block(name):
        return builder.let(
            name,
            builder.module_builder.as_(
                builder.call(builder.field(_lower_use(builder, "libc"), "malloc"), builder.number(16)),
                _lower_use(builder, "owned_block"),
            ),
        )

    def as_level_0(name):
        return builder.module_builder.as_(builder.use(name), _lower_use(builder, "level_0"))

    if mode == ERROR_RETURN:
        top.append(
            typed_function_dependency(
                builder,
                library,
                "leak",
                [],
                [],
                "level_0",
                builder.sequence(owned_block("level_0_owner"), builder.return_(as_level_0("level_0_owner"))),
            )
        )
    if mode == ERROR_FRAME:
        top.append(
            builder.let(
                "keep_function_type",
                builder.call(
                    builder.field(library, "function"),
                    builder.record(
                        builder.entry("parameters", builder.tuple(builder.use("level_0"))),
                        builder.entry("return_type", builder.use("type_i32")),
                    ),
                ),
            )
        )
        top.append(
            module_function(
                builder,
                "llvm",
                "llvm_module",
                "keep",
                ["held"],
                "keep_function_type",
                builder.sequence(
                    builder.call(builder.lower(builder.field(builder.use("llvm"), "suspend")), builder.tuple()),
                    builder.return_(builder.module_builder.as_(builder.number(0), _lower_use(builder, "type_i32"))),
                ),
                kind="coroutine_function",
            )
        )
        top.append(frame_dependency(builder, "keep"))

    uses = [
        owned_block("owner"),
        # the record takes a level 0 reference to `owner` (its binding becomes a level 0 owner) and is bound at level 1
        builder.let(
            "holder",
            builder.module_builder.as_(
                builder.call(
                    _lower_use(builder, "record_new"),
                    builder.record(
                        builder.entry(
                            "reference",
                            builder.module_builder.as_(builder.use("owner"), _lower_use(builder, "level_0")),
                        )
                    ),
                ),
                _lower_use(builder, "record_leveled_type"),
            ),
        ),
        # a copy of the reference, read back from the record: live at level 0 until its block ends
        builder.let("copy", builder.field(builder.use("holder"), "reference")),
    ]
    if mode == ERROR_DROP:
        uses.append(builder.let("moved", builder.call(builder.field(builder.use("owner"), "move"), builder.tuple())))
    if mode in (READONLY, ERROR_READONLY_DROP, ERROR_PART_DROP):
        # `level_0_owner` takes level 0 of `second_lifetime_set`; its level 1 view lives behind a wrapper binding:
        # read-only over `second_level_1` (readonly's binding over the level binding) or a tuple's part (the target's
        # composite binding)
        level_1_view = builder.module_builder.as_(
            builder.module_builder.as_(builder.use("level_0_owner"), _lower_use(builder, "second_level_0")),
            _lower_use(builder, "second_level_1"),
        )
        uses.append(owned_block("level_0_owner"))
        if mode == ERROR_PART_DROP:
            uses.append(
                builder.let(
                    "tuple_holder",
                    builder.tuple(
                        level_1_view, builder.module_builder.as_(builder.number(1), _lower_use(builder, "type_i32"))
                    ),
                )
            )
        else:
            uses.append(
                builder.let(
                    "readonly_view",
                    builder.module_builder.as_(level_1_view, _lower_use(builder, "readonly_second_level_1")),
                )
            )
        if mode != READONLY:
            # the level 0 owner moved out while the wrapped level 1 reference is alive
            uses.append(
                builder.let("moved", builder.call(builder.field(builder.use("level_0_owner"), "move"), builder.tuple()))
            )
    if mode == ERROR_RETURN:
        uses.append(builder.let("leaked", builder.call(_lower_use(builder, "leak"), builder.tuple())))
    if mode == ERROR_CARRY:
        uses.append(
            builder.let(
                "carried",
                builder.module_builder.labeled(
                    "carry",
                    builder.sequence(
                        owned_block("level_0_owner"),
                        builder.module_builder.return_to("carry", as_level_0("level_0_owner")),
                    ),
                ),
            )
        )
    if mode == ERROR_FRAME:
        uses.append(owned_block("level_0_owner"))
        uses.append(
            builder.let(
                "frame",
                builder.call(builder.lower(builder.field(builder.use("keep"), "new")), as_level_0("level_0_owner")),
            )
        )
    if mode in (LAND, ERROR_LAND):
        # a dynamic condition (no destroy has run yet): either arm may arrive
        condition = builder.equal(cell(), builder.number(0))

        def as_level_1(name):
            return builder.module_builder.as_(builder.use(name), _lower_use(builder, "level_1"))

        # bound before `holder` (level 1), so the level 0 owner `level_0_owner` drops after it
        uses[1:1] = [owned_block("level_0_owner"), owned_block("level_1_owner")]
        # the owners take their levels before the arms (a level is assigned in every branch or none)
        uses.append(builder.let("level_0_view", as_level_0("level_0_owner")))
        uses.append(builder.let("level_1_view", as_level_1("level_1_owner")))
        level_0_first = builder.if_else(condition, as_level_0("level_0_owner"), as_level_1("level_1_owner"))
        if mode == LAND:
            uses.append(
                builder.let("landing_0", builder.module_builder.as_(level_0_first, _lower_use(builder, "level_1")))
            )
            uses.append(
                builder.let(
                    "landing_1",
                    builder.module_builder.as_(
                        builder.if_else(condition, as_level_1("level_1_owner"), as_level_0("level_0_owner")),
                        _lower_use(builder, "level_1"),
                    ),
                )
            )
        else:
            uses.append(builder.let("landing_0", level_0_first))
            uses.append(
                builder.let(
                    "kept",
                    builder.call(
                        _lower_use(builder, "record_new"),
                        builder.record(builder.entry("reference", builder.use("landing_0"))),
                    ),
                )
            )
    # the uses' bindings drop at their sequence's end, before the count is read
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
                        "body", builder.stage(builder.sequence(builder.sequence(*uses), builder.return_(cell())))
                    ),
                ),
            ),
        )
    )
    top.append(
        root_mode_finish(
            APP if mode in (APP, LAND, READONLY) else IR, builder, builder.use("platform"), builder.use("llvm_module")
        )
    )
    return top
