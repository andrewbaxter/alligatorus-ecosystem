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


def _lo(e, name):
    return e.lower(e.v(name))


def module(e, mode):
    top = []
    top.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
    top.append(e.let("ll", e.call(e.fld(e.v("llvm"), "new"), e.tup())))
    top.append(e.let("c", e.import_local("libc", "libc-hosted.atz")))
    lib = e.v("llvm")
    for t in ["i32", "void"]:
        top.append(e.let("t_" + t, e.fld(lib, t)))
    top.append(e.let("t_pv", e.call(e.fld(lib, "ptr"), e.v("t_void"))))
    top.append(e.let("t_pi32", e.call(e.fld(lib, "ptr"), e.v("t_i32"))))
    top.append(e.let("ptr_cast", e.fld(lib, "ptr_cast")))
    top.append(e.let("main_fn_t", e.call(e.fld(lib, "fn"), e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32"))))))
    top.append(
        e.let(
            "count",
            e.call(
                e.fld(lib, "alloc_dep"),
                e.rec(e.p("name", e.s("destroy_count")), e.p("ty", e.v("t_i32"))),
            ),
        )
    )
    top.append(e.let("lifetimes", e.import_local("lifetimes", "lifetimes-sys.atz")))
    top.append(
        e.let(
            "lt",
            e.call(e.fld(e.v("lifetimes"), "set"), e.rec(e.p("name", e.s("t")), e.p("count", e.n(2)))),
        )
    )
    top.append(
        e.let(
            "L0",
            e.call(
                e.fld(e.v("lifetimes"), "at"),
                e.rec(e.p("set", e.v("lt")), e.p("index", e.n(0)), e.p("under", e.v("t_pv"))),
            ),
        )
    )

    top.append(
        e.let(
            "L1",
            e.call(
                e.fld(e.v("lifetimes"), "at"),
                e.rec(e.p("set", e.v("lt")), e.p("index", e.n(1)), e.p("under", e.v("t_pv"))),
            ),
        )
    )

    def cell():
        return tm.ptr_at(e, tm.conv(e, _lo(e, "ptr_cast"), e.call(_lo(e, "count"), e.tup()), _lo(e, "t_pi32")), e.n(0))

    # The block's destroy: counted, then freed.
    top.append(
        typed_func_dep(
            e,
            lib,
            "release",
            ["p"],
            ["t_pv"],
            "t_void",
            e.seq(
                e.mb.set(cell(), e.mb.operator_add(cell(), e.n(1))),
                e.call(e.fld(_lo(e, "c"), "free"), e.v("p")),
            ),
        )
    )
    top.append(e.let("destructor", e.import_local("destructor", "destructor-sys.atz")))
    top.append(
        e.let(
            "owned_r",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(e.p("under", e.v("t_pv")), e.p("destroy", e.stage(e.call(e.lower(e.v("release")), e.v("self"))))),
            ),
        )
    )
    top.append(e.let("own_blk", e.fld(e.v("owned_r"), "own")))
    top.append(e.let("record", e.import_local("record", "record-llvm.atz")))
    top.append(e.let("rec_r", e.call(e.fld(e.v("record"), "type"), e.rec(e.p("fields", e.rec(e.p("a", e.v("L0"))))))))
    top.append(e.let("rec_t", e.fld(e.v("rec_r"), "type")))
    top.append(e.let("rec_new", e.fld(e.v("rec_r"), "new")))
    # The record as an owned type at level 1 (ERR_LEVEL: at level 0, not above its field's level).
    top.append(
        e.let(
            "rl",
            e.call(
                e.fld(e.v("destructor"), "leveled"),
                e.rec(
                    e.p("type", e.v("rec_t")),
                    e.p("set", e.v("lt")),
                    e.p("level", e.n(0 if mode == ERR_LEVEL else 1)),
                ),
            ),
        )
    )
    top.append(e.let("rl_t", e.fld(e.v("rl"), "type")))
    if mode in (RO, ERR_RO_DROP, ERR_PART_DROP):
        # a second set, `u`: the wrapped reference is its only level 1 holder
        top.append(
            e.let("lu", e.call(e.fld(e.v("lifetimes"), "set"), e.rec(e.p("name", e.s("u")), e.p("count", e.n(2)))))
        )
        for i in [0, 1]:
            top.append(
                e.let(
                    "M" + str(i),
                    e.call(
                        e.fld(e.v("lifetimes"), "at"),
                        e.rec(e.p("set", e.v("lu")), e.p("index", e.n(i)), e.p("under", e.v("t_pv"))),
                    ),
                )
            )
    if mode in (RO, ERR_RO_DROP):
        top.append(e.let("readonly", e.import_local("readonly", "readonly.atz")))
        top.append(e.let("ro_m1", e.call(e.fld(e.v("readonly"), "type"), e.v("M1"))))

    def owned_block(name):
        return e.let(name, e.mb.as_(e.call(e.fld(_lo(e, "c"), "malloc"), e.n(16)), _lo(e, "own_blk")))

    def as_l0(name):
        return e.mb.as_(e.v(name), _lo(e, "L0"))

    if mode == ERR_RETURN:
        top.append(typed_func_dep(e, lib, "leak", [], [], "L0", e.seq(owned_block("o"), e.ret(as_l0("o")))))
    if mode == ERR_FRAME:
        top.append(
            e.let(
                "keep_fn_t", e.call(e.fld(lib, "fn"), e.rec(e.p("params", e.tup(e.v("L0"))), e.p("ret", e.v("t_i32"))))
            )
        )
        top.append(
            func(
                e,
                "llvm",
                "ll",
                "keep",
                ["m"],
                "keep_fn_t",
                e.seq(
                    e.call(e.lower(e.fld(e.v("llvm"), "suspend")), e.tup()), e.ret(e.mb.as_(e.n(0), _lo(e, "t_i32")))
                ),
                kind="coro_fn",
            )
        )
        top.append(frame_dep(e, "keep"))

    uses = [
        owned_block("a"),
        # the record takes a level 0 reference to `a` (its binding becomes a level 0 owner) and is bound at level 1
        e.let(
            "r",
            e.mb.as_(
                e.call(_lo(e, "rec_new"), e.rec(e.p("a", e.mb.as_(e.v("a"), _lo(e, "L0"))))),
                _lo(e, "rl_t"),
            ),
        ),
        # a copy of the reference, read back from the record: live at level 0 until its block ends
        e.let("q", e.fld(e.v("r"), "a")),
    ]
    if mode == ERR_DROP:
        uses.append(e.let("b", e.call(e.fld(e.v("a"), "move"), e.tup())))
    if mode in (RO, ERR_RO_DROP, ERR_PART_DROP):
        # `o` takes level 0 of `u`; its level 1 view lives behind a wrapper binding: read-only over `M1` (readonly's
        # binding over the level binding) or a tuple's part (the target's composite binding)
        om1 = e.mb.as_(e.mb.as_(e.v("o"), _lo(e, "M0")), _lo(e, "M1"))
        uses.append(owned_block("o"))
        if mode == ERR_PART_DROP:
            uses.append(e.let("w", e.tup(om1, e.mb.as_(e.n(1), _lo(e, "t_i32")))))
        else:
            uses.append(e.let("om1", e.mb.as_(om1, _lo(e, "ro_m1"))))
        if mode != RO:
            # the level 0 owner moved out while the wrapped level 1 reference is alive
            uses.append(e.let("b", e.call(e.fld(e.v("o"), "move"), e.tup())))
    if mode == ERR_RETURN:
        uses.append(e.let("z", e.call(_lo(e, "leak"), e.tup())))
    if mode == ERR_CARRY:
        uses.append(e.let("z", e.mb.labeled("blk", e.seq(owned_block("o"), e.mb.return_to("blk", as_l0("o"))))))
    if mode == ERR_FRAME:
        uses.append(owned_block("o"))
        uses.append(e.let("f", e.call(e.lower(e.fld(e.v("keep"), "new")), as_l0("o"))))
    if mode in (LAND, ERR_LAND):
        # a runtime condition (no destroy has run yet): either arm may arrive
        cond = e.eq(cell(), e.n(0))

        def as_l1(name):
            return e.mb.as_(e.v(name), _lo(e, "L1"))

        # bound before `r` (level 1), so the level 0 owner `o` drops after it
        uses[1:1] = [owned_block("o"), owned_block("s")]
        # the owners take their levels before the arms (a level is assigned in every branch or none)
        uses.append(e.let("ol", as_l0("o")))
        uses.append(e.let("sl", as_l1("s")))
        lower_first = e.if_else(cond, as_l0("o"), as_l1("s"))
        if mode == LAND:
            uses.append(e.let("m0", e.mb.as_(lower_first, _lo(e, "L1"))))
            uses.append(e.let("m1", e.mb.as_(e.if_else(cond, as_l1("s"), as_l0("o")), _lo(e, "L1"))))
        else:
            uses.append(e.let("m0", lower_first))
            uses.append(e.let("k", e.call(_lo(e, "rec_new"), e.rec(e.p("a", e.v("m0"))))))
    # the uses' bindings drop at their sequence's end, before the count is read
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(
                    e.p("mod", e.v("ll")),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("main_fn_t")),
                    e.p("body", e.stage(e.seq(e.seq(*uses), e.ret(cell())))),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP if mode in (APP, LAND, RO) else IR, e, e.v("platform"), e.v("ll")))
    return top
