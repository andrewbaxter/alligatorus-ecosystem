"""leveled-test-wasm.atz: a WASI app owning a heap block through destructor.atz and keeping a level reference to it
in a record bound as a leveled type (`destructor.leveled`); its exit status is the number of destroy calls, expected
1. APP binds the block `a`, a record `r` at level 1 holding `a as L0` (the binding `a` takes level 0) and a copy of
that reference, and lets them drop in order. ERR_DROP moves `a` out while `r` is alive, which must fail to compile
(an owner of level 0 dropped while a value of level 1 is alive). ERR_LEVEL declares the record at level 0, not above
its field's level, which must fail to compile."""

from ..wasm.wat import bind_types

APP = "app"
ERR_DROP = "err_drop"
ERR_LEVEL = "err_level"
EXPECTED_DESTROYS = 1


def module(e, mode):
    setup = []
    setup.append(e.let("wasm", e.import_local("wasm", "wat-2.0.atz")))
    setup.append(e.let("wasi", e.import_local("wasi", "wasi-0.1.atz")))
    setup.append(e.let("lifetimes", e.import_local("lifetimes", "lifetimes.atz")))
    setup.append(e.let("m", e.call(e.fld(e.v("wasm"), "new"), e.tup())))
    bind_types(e, setup)
    setup.append(e.let("proc_exit_fn_t", e.fld(e.v("wasi"), "proc_exit_t")))
    for name, params, ret in [("start_fn_t", [], "t_void"), ("release_fn_t", ["t_pv"], "t_void")]:
        setup.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("wasm"), "fn"),
                    e.rec(
                        e.p("params", e.list_new(e.mb.eval_type(), *[e.v(pn) for pn in params])),
                        e.p("ret", e.v(ret)),
                    ),
                ),
            )
        )
    setup.append(
        e.let("lt", e.call(e.fld(e.v("lifetimes"), "set"), e.rec(e.p("name", e.s("t")), e.p("count", e.int_of(2)))))
    )
    setup.append(e.let("L0", e.call_m(e.v("lt"), "at", e.rec(e.p("index", e.int_of(0)), e.p("under", e.v("t_pv"))))))
    exported = ["m", "proc_exit_fn_t", "start_fn_t", "release_fn_t", "t_i32", "t_u32", "t_pv", "lt", "L0"]
    setup.append(e.ret(e.rec(*[e.p(n, e.v(n)) for n in exported])))

    # Level one: the heap, the destroy function, the owned block type and the record type (constants one level
    # up, where destructor.leveled wants them).
    x1 = []
    x1.append(e.let("wasm", e.import_local("wasm", "wat-2.0.atz")))
    x1.append(e.let("k", e.lower(e.mb.seq(setup))))
    for n in exported:
        x1.append(e.let(n, e.fld(e.v("k"), n)))
    x1.append(e.let("heap", e.import_local("wasm_alloc", "wasm-alloc.atz")))
    x1.append(e.let("destructor", e.import_local("destructor", "destructor.atz")))
    x1.append(e.let("record", e.import_local("record", "record-wasm.atz")))
    x1.append(
        e.let(
            "cells",
            e.call(
                e.fld(e.v("wasm"), "data_fn"),
                e.rec(
                    e.p("mod", e.v("m")),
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
        return e.mb.field(lo("cells"), e.n(0))

    release_body = e.seq(
        e.mb.set(cell(), e.mb.operator_add(cell(), e.n(1))),
        e.call(e.fld(lo("heap"), "free"), e.v("p")),
    )
    x1.append(
        e.let(
            "release",
            e.call(
                e.fld(e.v("wasm"), "func_fn"),
                e.rec(
                    e.p("mod", e.v("m")),
                    e.p("name", e.s("release")),
                    e.p("params", e.tup(e.s("p"))),
                    e.p("ty", e.v("release_fn_t")),
                    e.p("body", e.stage(release_body)),
                ),
            ),
        )
    )
    x1.append(
        e.let(
            "owned_r",
            e.call(e.fld(e.v("destructor"), "type"), e.rec(e.p("under", e.v("t_pv")), e.p("destroy", e.v("release")))),
        )
    )
    x1.append(e.let("own_blk", e.fld(e.v("owned_r"), "own")))
    x1.append(e.let("rec_r", e.call(e.fld(e.v("record"), "type"), e.rec(e.p("fields", e.rec(e.p("a", e.v("L0"))))))))
    x1.append(e.let("rec_t", e.fld(e.v("rec_r"), "type")))
    x1.append(e.let("rec_new", e.fld(e.v("rec_r"), "new")))
    exported1 = exported + ["heap", "cells", "own_blk", "rec_t", "rec_new"]
    x1.append(e.ret(e.rec(*[e.p(n, e.v(n)) for n in exported1])))

    top = []
    top.append(e.let("wasm", e.import_local("wasm", "wat-2.0.atz")))
    top.append(e.let("wasi", e.import_local("wasi", "wasi-0.1.atz")))
    top.append(e.let("destructor", e.import_local("destructor", "destructor.atz")))
    top.append(e.let("k1", e.lower(e.mb.seq(x1))))
    for n in exported1:
        top.append(e.let(n, e.fld(e.v("k1"), n)))
    top.append(
        e.let(
            "proc_exit",
            e.call(
                e.fld(e.v("wasm"), "import_fn"),
                e.rec(
                    e.p("module", e.fld(e.v("wasi"), "module")),
                    e.p("name", e.s("proc_exit")),
                    e.p("ty", e.v("proc_exit_fn_t")),
                ),
            ),
        )
    )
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
        e.let("r", e.mb.as_(e.call(lo("rec_new"), e.rec(e.p("a", e.mb.as_(e.v("a"), lo("L0"))))), lo("rl_t"))),
        # a copy of the reference, read back from the record: live at level 0 until its block ends
        e.let("q", e.fld(e.v("r"), "a")),
    ]
    if mode == ERR_DROP:
        uses.append(e.let("b", e.call(e.fld(e.v("a"), "move"), e.tup())))
    body = e.seq(e.seq(*uses), e.call(lo("proc_exit"), e.call(e.fld(cell(), "wrap"), lo("t_u32"))))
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
    top.append(e.ret(e.call(e.fld(e.v("wasm"), "build"), e.call_m0(e.v("m"), "render"))))
    return top
