"""leveled-test.atz: an llvm app owning a heap block (libc's malloc, destructor.atz; its destroy counts into a cell and
frees it) and keeping a level reference to it in a record (record-llvm.atz) bound as a leveled type
(`destructor.leveled`); its exit status is the number of destroy calls, expected 1. APP binds the block `a`, a record
`r` at level 1 holding `a as L0` (the binding `a` takes level 0) and a copy of that reference, and lets them drop in
order. ERR_DROP (leveled-test-err-drop.atz) moves `a` out while `r` is alive, which must fail to compile (an owner of
level 0 dropped while a value of level 1 is alive). ERR_LEVEL (leveled-test-err-level.atz) declares the record at level
0, not above its field's level, which must fail to compile. A level reference carries its root's provenance (its view, a
borrow): ERR_RETURN returns a block-local owner `o` as `L0` from a plain function, ERR_CARRY carries `o as L0` out of
the labeled block that drops `o`, ERR_FRAME passes `o as L0` to a coroutine's `new` (the frame keeps it past the call);
each must fail to compile. LAND (leveled-test-land.atz) lands level references of two levels at one `if` (the level type's
`merge`): two more blocks `o` (level 0) and `s` (level 1, both assigned before the `if`: a level is assigned in every
branch or none), `m0 = if c { o as L0 } else { s as L1 }` and `m1 = if c { s as L1 } else { o as L0 }`, each bound as
`L1` (a landing's reference lives as long as the shorter-lived arm: the higher level, 1); the exit status is 3. ERR_LAND
binds `m0` as the landing yields it and keeps it where level 1 is too short (a record whose field is `L0`), which must
fail to compile. RO (leveled-test-ro.atz) adds a block `o` at level 0 of a second set `u` (`M0`/`M1`) and a level 1
view of it (`o as M0 as M1`: a level reference converts to a higher level) bound as a read-only type over `M1`
(readonly.atz: a wrapper binding over the level binding, the only holder of a level of `u`) and runs as APP does (exit
status 2); ERR_RO_DROP moves `o` out while that wrapped level 1 reference is alive, which must fail to compile (the
wrapper forwards the levels its inner holds). ERR_PART_DROP binds the level 1 view as a part of a tuple (the target's
composite binding, its parts bound part by part) and moves `o` out while it is alive, which must fail to compile (a
set's release scans the parts of a composite). The ERR modes log the rendered IR instead of building."""

from .. import target_mb as tm
from ..llvm.app import frame_dep, func, typed_func_dep
from ..root_mode import APP, IR, platform_let, root_mode_finish

ERR_DROP = "err_drop"
ERR_LEVEL = "err_level"
ERR_RETURN = "err_return"
ERR_CARRY = "err_carry"
ERR_FRAME = "err_frame"
LAND = "land"
ERR_LAND = "err_land"
RO = "ro"
ERR_RO_DROP = "err_ro_drop"
ERR_PART_DROP = "err_part_drop"
EXPECTED_DESTROYS = 1


def _lo(builder, name):
    return builder.lower(builder.use(name))


def module(builder, mode):
    top = []
    top.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    top.append(builder.let("ll", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
    top.append(builder.let("c", builder.import_local("libc", "libc-hosted.atz")))
    lib = builder.use("llvm")
    for t in ["i32", "void"]:
        top.append(builder.let("t_" + t, builder.field(lib, t)))
    top.append(builder.let("t_pv", builder.call(builder.field(lib, "ptr"), builder.use("t_void"))))
    top.append(builder.let("t_pi32", builder.call(builder.field(lib, "ptr"), builder.use("t_i32"))))
    top.append(builder.let("ptr_cast", builder.field(lib, "ptr_cast")))
    top.append(
        builder.let(
            "main_fn_t",
            builder.call(
                builder.field(lib, "fn"),
                builder.record(builder.entry("params", builder.tuple()), builder.entry("ret", builder.use("t_i32"))),
            ),
        )
    )
    top.append(
        builder.let(
            "count",
            builder.call(
                builder.field(lib, "alloc_dep"),
                builder.record(
                    builder.entry("name", builder.string("destroy_count")), builder.entry("ty", builder.use("t_i32"))
                ),
            ),
        )
    )
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes-sys.atz")))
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
            "L0",
            builder.call(
                builder.field(builder.use("lifetimes"), "at"),
                builder.record(
                    builder.entry("set", builder.use("lt")),
                    builder.entry("index", builder.number(0)),
                    builder.entry("under", builder.use("t_pv")),
                ),
            ),
        )
    )

    top.append(
        builder.let(
            "L1",
            builder.call(
                builder.field(builder.use("lifetimes"), "at"),
                builder.record(
                    builder.entry("set", builder.use("lt")),
                    builder.entry("index", builder.number(1)),
                    builder.entry("under", builder.use("t_pv")),
                ),
            ),
        )
    )

    def cell():
        return tm.pointer_at(
            builder,
            tm.convert(
                builder,
                _lo(builder, "ptr_cast"),
                builder.call(_lo(builder, "count"), builder.tuple()),
                _lo(builder, "t_pi32"),
            ),
            builder.number(0),
        )

    # The block's destroy: counted, then freed.
    top.append(
        typed_func_dep(
            builder,
            lib,
            "release",
            ["p"],
            ["t_pv"],
            "t_void",
            builder.sequence(
                builder.module_builder.set(cell(), builder.module_builder.operator_add(cell(), builder.number(1))),
                builder.call(builder.field(_lo(builder, "c"), "free"), builder.use("p")),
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
                    builder.entry("under", builder.use("t_pv")),
                    builder.entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("release")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("own_blk", builder.field(builder.use("owned_r"), "own")))
    top.append(builder.let("record", builder.import_local("record", "record-llvm.atz")))
    top.append(
        builder.let(
            "rec_r",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(builder.entry("fields", builder.record(builder.entry("a", builder.use("L0"))))),
            ),
        )
    )
    top.append(builder.let("rec_t", builder.field(builder.use("rec_r"), "type")))
    top.append(builder.let("rec_new", builder.field(builder.use("rec_r"), "new")))
    # The record as an owned type at level 1 (ERR_LEVEL: at level 0, not above its field's level).
    top.append(
        builder.let(
            "rl",
            builder.call(
                builder.field(builder.use("destructor"), "leveled"),
                builder.record(
                    builder.entry("type", builder.use("rec_t")),
                    builder.entry("set", builder.use("lt")),
                    builder.entry("level", builder.number(0 if mode == ERR_LEVEL else 1)),
                ),
            ),
        )
    )
    top.append(builder.let("rl_t", builder.field(builder.use("rl"), "type")))
    if mode in (RO, ERR_RO_DROP, ERR_PART_DROP):
        # a second set, `u`: the wrapped reference is its only level 1 holder
        top.append(
            builder.let(
                "lu",
                builder.call(
                    builder.field(builder.use("lifetimes"), "set"),
                    builder.record(
                        builder.entry("name", builder.string("u")), builder.entry("count", builder.number(2))
                    ),
                ),
            )
        )
        for i in [0, 1]:
            top.append(
                builder.let(
                    "M" + str(i),
                    builder.call(
                        builder.field(builder.use("lifetimes"), "at"),
                        builder.record(
                            builder.entry("set", builder.use("lu")),
                            builder.entry("index", builder.number(i)),
                            builder.entry("under", builder.use("t_pv")),
                        ),
                    ),
                )
            )
    if mode in (RO, ERR_RO_DROP):
        top.append(builder.let("readonly", builder.import_local("readonly", "readonly.atz")))
        top.append(
            builder.let("ro_m1", builder.call(builder.field(builder.use("readonly"), "type"), builder.use("M1")))
        )

    def owned_block(name):
        return builder.let(
            name,
            builder.module_builder.as_(
                builder.call(builder.field(_lo(builder, "c"), "malloc"), builder.number(16)), _lo(builder, "own_blk")
            ),
        )

    def as_l0(name):
        return builder.module_builder.as_(builder.use(name), _lo(builder, "L0"))

    if mode == ERR_RETURN:
        top.append(
            typed_func_dep(
                builder, lib, "leak", [], [], "L0", builder.sequence(owned_block("o"), builder.return_(as_l0("o")))
            )
        )
    if mode == ERR_FRAME:
        top.append(
            builder.let(
                "keep_fn_t",
                builder.call(
                    builder.field(lib, "fn"),
                    builder.record(
                        builder.entry("params", builder.tuple(builder.use("L0"))),
                        builder.entry("ret", builder.use("t_i32")),
                    ),
                ),
            )
        )
        top.append(
            func(
                builder,
                "llvm",
                "ll",
                "keep",
                ["m"],
                "keep_fn_t",
                builder.sequence(
                    builder.call(builder.lower(builder.field(builder.use("llvm"), "suspend")), builder.tuple()),
                    builder.return_(builder.module_builder.as_(builder.number(0), _lo(builder, "t_i32"))),
                ),
                kind="coro_fn",
            )
        )
        top.append(frame_dep(builder, "keep"))

    uses = [
        owned_block("a"),
        # the record takes a level 0 reference to `a` (its binding becomes a level 0 owner) and is bound at level 1
        builder.let(
            "r",
            builder.module_builder.as_(
                builder.call(
                    _lo(builder, "rec_new"),
                    builder.record(
                        builder.entry("a", builder.module_builder.as_(builder.use("a"), _lo(builder, "L0")))
                    ),
                ),
                _lo(builder, "rl_t"),
            ),
        ),
        # a copy of the reference, read back from the record: live at level 0 until its block ends
        builder.let("q", builder.field(builder.use("r"), "a")),
    ]
    if mode == ERR_DROP:
        uses.append(builder.let("b", builder.call(builder.field(builder.use("a"), "move"), builder.tuple())))
    if mode in (RO, ERR_RO_DROP, ERR_PART_DROP):
        # `o` takes level 0 of `u`; its level 1 view lives behind a wrapper binding: read-only over `M1` (readonly's
        # binding over the level binding) or a tuple's part (the target's composite binding)
        om1 = builder.module_builder.as_(
            builder.module_builder.as_(builder.use("o"), _lo(builder, "M0")), _lo(builder, "M1")
        )
        uses.append(owned_block("o"))
        if mode == ERR_PART_DROP:
            uses.append(
                builder.let(
                    "w", builder.tuple(om1, builder.module_builder.as_(builder.number(1), _lo(builder, "t_i32")))
                )
            )
        else:
            uses.append(builder.let("om1", builder.module_builder.as_(om1, _lo(builder, "ro_m1"))))
        if mode != RO:
            # the level 0 owner moved out while the wrapped level 1 reference is alive
            uses.append(builder.let("b", builder.call(builder.field(builder.use("o"), "move"), builder.tuple())))
    if mode == ERR_RETURN:
        uses.append(builder.let("z", builder.call(_lo(builder, "leak"), builder.tuple())))
    if mode == ERR_CARRY:
        uses.append(
            builder.let(
                "z",
                builder.module_builder.labeled(
                    "blk", builder.sequence(owned_block("o"), builder.module_builder.return_to("blk", as_l0("o")))
                ),
            )
        )
    if mode == ERR_FRAME:
        uses.append(owned_block("o"))
        uses.append(
            builder.let("f", builder.call(builder.lower(builder.field(builder.use("keep"), "new")), as_l0("o")))
        )
    if mode in (LAND, ERR_LAND):
        # a runtime condition (no destroy has run yet): either arm may arrive
        cond = builder.equal(cell(), builder.number(0))

        def as_l1(name):
            return builder.module_builder.as_(builder.use(name), _lo(builder, "L1"))

        # bound before `r` (level 1), so the level 0 owner `o` drops after it
        uses[1:1] = [owned_block("o"), owned_block("s")]
        # the owners take their levels before the arms (a level is assigned in every branch or none)
        uses.append(builder.let("ol", as_l0("o")))
        uses.append(builder.let("sl", as_l1("s")))
        lower_first = builder.if_else(cond, as_l0("o"), as_l1("s"))
        if mode == LAND:
            uses.append(builder.let("m0", builder.module_builder.as_(lower_first, _lo(builder, "L1"))))
            uses.append(
                builder.let(
                    "m1", builder.module_builder.as_(builder.if_else(cond, as_l1("s"), as_l0("o")), _lo(builder, "L1"))
                )
            )
        else:
            uses.append(builder.let("m0", lower_first))
            uses.append(
                builder.let(
                    "k", builder.call(_lo(builder, "rec_new"), builder.record(builder.entry("a", builder.use("m0"))))
                )
            )
    # the uses' bindings drop at their sequence's end, before the count is read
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
                        "body", builder.stage(builder.sequence(builder.sequence(*uses), builder.return_(cell())))
                    ),
                ),
            ),
        )
    )
    top.append(
        root_mode_finish(APP if mode in (APP, LAND, RO) else IR, builder, builder.use("platform"), builder.use("ll"))
    )
    return top
