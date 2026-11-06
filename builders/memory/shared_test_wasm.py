"""shared-test-wasm.atz: a WASI app sharing records through shared-wasm.atz: a struct with one owned field (a heap
block whose destroy counts into a cell); its exit status is the number of block destroys, expected 3: one record
shared four ways (one clone dropped early), one owned once, one moved. `new` yields an owner and `clone` another,
from a borrow."""

from .. import target_mb as tm
from . import destructor
from ..apps import wasi_proc_exit, wasi_setup

EXPECTED_DESTROYS = 3


def module(e):
    top = []
    wasi_setup(e, top)
    for name, params, ret in [
        ("start_fn_t", [], "t_void"),
        ("destroy_fn_t", ["t_pv"], "t_void"),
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
    top.append(e.let("t_pi32", e.call(e.fld(e.v("wasm"), "ptr"), e.v("t_i32"))))
    top.append(e.let("ptr_cast", e.fld(e.v("wasm"), "ptr_cast")))
    # The destroy function is a dependency (shared's release function, itself a dependency, calls it), counting into
    # a zeroed block.
    top.append(
        e.let(
            "expected",
            e.call(
                e.fld(e.v("wasm"), "data_dep"),
                e.rec(
                    e.p("name", e.s("expected")),
                    e.p("elem", e.v("t_i32")),
                    e.p("values", e.tup(e.n(3))),
                ),
            ),
        )
    )
    top.append(
        e.let(
            "count",
            e.call(
                e.fld(e.v("wasm"), "alloc_dep"),
                e.rec(e.p("name", e.s("destroy_count")), e.p("size", e.n(4))),
            ),
        )
    )

    def lo(name):
        return e.lower(e.v(name))

    def cell():
        return e.mb.field(
            tm.conv(e, lo("ptr_cast"), e.call(lo("count"), e.tup()), lo("t_pi32")),
            e.n(0),
        )

    top.append(
        e.let(
            "destroy",
            e.call(
                e.fld(e.v("wasm"), "func_dep"),
                e.rec(
                    e.p("name", e.s("destroy")),
                    e.p("params", e.tup(e.s("p"))),
                    e.p("ty", e.v("destroy_fn_t")),
                    e.p(
                        "body",
                        e.stage(e.mb.set(cell(), e.mb.operator_add(cell(), e.n(1)))),
                    ),
                ),
            ),
        )
    )

    top.append(e.let("heap", e.import_local("wasm_alloc", "wasm-alloc.atz")))
    top.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    top.append(e.let("shared", e.import_local("shared", "shared-wasm.atz")))
    # The owned block type: a heap pointer whose destroy counts.
    top.append(
        e.let(
            "blk_r",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(
                    e.p("under", e.v("t_pv")),
                    e.p(
                        "destroy", e.stage(e.call(e.lower(e.v("destroy")), e.v("self")))
                    ),
                ),
            ),
        )
    )
    top.append(e.let("blk_t", e.fld(e.v("blk_r"), "type")))
    top.append(e.let("blk_own", e.fld(e.v("blk_r"), "own")))
    wasi_proc_exit(e, top)
    top.append(
        e.let(
            "sp_s",
            e.call(e.fld(e.v("wasm"), "record"), e.rec(e.p("blk", e.v("blk_t")))),
        )
    )
    top.append(
        e.let(
            "sp",
            e.call(
                e.fld(e.v("shared"), "type"),
                e.rec(e.p("struct", e.v("sp_s")), e.p("destroy", e.stage(e.seq()))),
            ),
        )
    )
    for f in ["type", "new", "clone"]:
        top.append(e.let("sp_" + f, e.fld(e.v("sp"), f)))

    def malloc(n):
        return e.call(e.fld(lo("heap"), "malloc"), e.n(n))

    def new():
        return e.call(
            lo("sp_new"), e.rec(e.p("blk", e.mb.as_(malloc(16), lo("blk_own"))))
        )

    def clone(v):
        return e.call(lo("sp_clone"), v)

    body = e.seq(
        e.seq(
            e.let("a", new()),
            e.let("b", clone(e.v("a"))),
            e.let("c", clone(e.v("b"))),
            e.seq(e.let("d", clone(e.v("c")))),
            e.let("e2", new()),
            e.let("f", new()),
            e.let("g", e.call(e.fld(e.v("f"), "move"), e.tup())),
        ),
        e.if_else(
            e.eq(cell(), e.mb.field(e.call(lo("expected"), e.tup()), e.n(0))),
            e.call(lo("proc_exit"), e.call(e.fld(cell(), "wrap"), lo("t_u32"))),
            e.call(lo("proc_exit"), e.mb.as_(e.n(100), lo("t_u32"))),
        ),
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
