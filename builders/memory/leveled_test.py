"""leveled-test.atz: an llvm app owning a heap block (libc's malloc, destructor.atz; its destroy counts into a cell
and frees it) and keeping a level reference to it in a record (record-llvm.atz) bound as a leveled type
(`destructor.leveled`); its exit status is the number of destroy calls, expected 1. APP binds the block `a`, a record
`r` at level 1 holding `a as L0` (the binding `a` takes level 0) and a copy of that reference, and lets them drop in
order. ERR_DROP (leveled-test-err-drop.atz) moves `a` out while `r` is alive, which must fail to compile (an owner of
level 0 dropped while a value of level 1 is alive). ERR_LEVEL (leveled-test-err-level.atz) declares the record at
level 0, not above its field's level, which must fail to compile. The ERR modes log the rendered IR instead of
building."""

from .. import target_mb as tm
from ..apps import typed_func_dep
from ..root_mode import APP, IR, platform_let, root_mode_finish

ERR_DROP = "err_drop"
ERR_LEVEL = "err_level"
EXPECTED_DESTROYS = 1


def _lo(e, name):
    return e.lower(e.v(name))


def module(e, mode):
    top = []
    top.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
    top.append(e.let("ll", e.call(e.fld(e.v("llvm"), "new"), e.tup())))
    top.append(e.let("c", e.import_local("libc", "libc-2.42.atz")))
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

    uses = [
        e.let("a", e.mb.as_(e.call(e.fld(_lo(e, "c"), "malloc"), e.n(16)), _lo(e, "own_blk"))),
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
    top.append(root_mode_finish(APP if mode == APP else IR, e, e.v("platform"), e.v("ll")))
    return top
