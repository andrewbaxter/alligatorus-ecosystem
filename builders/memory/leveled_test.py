"""leveled-test-wasm.atz: a WASI app owning a heap block through destructor.atz and keeping a level reference to it
in a record bound as a leveled type (`destructor.leveled`); its exit status is the number of destroy calls, expected
1. APP binds the block `a`, a record `r` at level 1 holding `a as L0` (the binding `a` takes level 0) and a copy of
that reference, and lets them drop in order. ERR_DROP moves `a` out while `r` is alive, which must fail to compile
(an owner of level 0 dropped while a value of level 1 is alive). ERR_LEVEL declares the record at level 0, not above
its field's level, which must fail to compile."""

from ..apps import wasi_proc_exit, wasi_setup

APP = "app"
ERR_DROP = "err_drop"
ERR_LEVEL = "err_level"
EXPECTED_DESTROYS = 1


def module(e, mode):
    top = []
    wasi_setup(e, top)
    top.append(e.let("lifetimes", e.import_local("lifetimes", "lifetimes.atz")))
    for name, params, ret in [
        ("start_fn_t", [], "t_void"),
        ("release_fn_t", ["t_pv"], "t_void"),
    ]:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("wasm"), "fn"),
                    e.rec(
                        e.p("params", e.tup(*[e.v(pn) for pn in params])),
                        e.p("ret", e.v(ret)),
                    ),
                ),
            )
        )
    top.append(
        e.let(
            "lt",
            e.call(
                e.fld(e.v("lifetimes"), "set"),
                e.rec(e.p("name", e.s("t")), e.p("count", e.n(2))),
            ),
        )
    )
    top.append(
        e.let(
            "L0",
            e.call(
                e.fld(e.v("lifetimes"), "at"),
                e.rec(
                    e.p("set", e.v("lt")),
                    e.p("index", e.n(0)),
                    e.p("under", e.v("t_pv")),
                ),
            ),
        )
    )

    # Level one: the heap, the destroy function, the owned block type and the record type (constants one level
    # up, where destructor.leveled wants them).
    top.append(e.let("heap", e.import_local("wasm_alloc", "wasm-alloc.atz")))
    top.append(e.let("destructor", e.import_local("destructor", "destructor.atz")))
    top.append(e.let("record", e.import_local("record", "record-wasm.atz")))
    top.append(
        e.let(
            "cells",
            e.call(
                e.fld(e.v("wasm"), "data_dep"),
                e.rec(
                    e.p("name", e.s("cells")),
                    e.p("elem", e.v("t_i32")),
                    e.p("values", e.tup(e.n(0))),
                ),
            ),
        )
    )

    def lo(name):
        return e.lower(e.v(name))

    def cell():
        return e.mb.field(e.call(lo("cells"), e.tup()), e.n(0))

    release_body = e.seq(
        e.mb.set(cell(), e.mb.operator_add(cell(), e.n(1))),
        e.call(e.fld(lo("heap"), "free"), e.v("p")),
    )
    top.append(
        e.let(
            "release",
            e.call(
                e.fld(e.v("wasm"), "func_dep"),
                e.rec(
                    e.p("name", e.s("release")),
                    e.p("params", e.tup(e.s("p"))),
                    e.p("ty", e.v("release_fn_t")),
                    e.p("body", e.stage(release_body)),
                ),
            ),
        )
    )
    top.append(
        e.let(
            "owned_r",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(
                    e.p("under", e.v("t_pv")),
                    e.p(
                        "destroy", e.stage(e.call(e.lower(e.v("release")), e.v("self")))
                    ),
                ),
            ),
        )
    )
    top.append(e.let("own_blk", e.fld(e.v("owned_r"), "own")))
    top.append(
        e.let(
            "rec_r",
            e.call(
                e.fld(e.v("record"), "type"),
                e.rec(e.p("fields", e.rec(e.p("a", e.v("L0"))))),
            ),
        )
    )
    top.append(e.let("rec_t", e.fld(e.v("rec_r"), "type")))
    top.append(e.let("rec_new", e.fld(e.v("rec_r"), "new")))

    wasi_proc_exit(e, top)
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

    def malloc(n):
        return e.call(e.fld(lo("heap"), "malloc"), e.n(n))

    def owned(v):
        return e.mb.as_(v, lo("own_blk"))

    uses = [
        e.let("a", owned(malloc(16))),
        # the record takes a level 0 reference to `a` (its binding becomes a level 0 owner) and is bound at level 1
        e.let(
            "r",
            e.mb.as_(
                e.call(lo("rec_new"), e.rec(e.p("a", e.mb.as_(e.v("a"), lo("L0"))))),
                lo("rl_t"),
            ),
        ),
        # a copy of the reference, read back from the record: live at level 0 until its block ends
        e.let("q", e.fld(e.v("r"), "a")),
    ]
    if mode == ERR_DROP:
        uses.append(e.let("b", e.call(e.fld(e.v("a"), "move"), e.tup())))
    body = e.seq(
        e.seq(*uses),
        e.call(lo("proc_exit"), e.call(e.fld(cell(), "wrap"), lo("t_u32"))),
    )
    top.append(
        e.let(
            "start",
            e.call(
                e.fld(e.v("wasm"), "export_fn"),
                e.rec(
                    e.p("mod", e.v("m")),
                    e.p("name", e.s("_start")),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("start_fn_t")),
                    e.p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(
        e.ret(e.call(e.fld(e.v("wasm"), "build"), e.call_m0(e.v("m"), "render")))
    )
    return top
