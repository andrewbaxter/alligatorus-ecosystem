"""destructor-test-wasm.atz: a WASI app owning heap blocks through destructor.atz; its exit status is the number
of destroy calls, expected 5 (a reassignment, a discarded owned value returned by a function, the binding of a
returned owned value, the moved-into binding, the reassigned binding; the moved-from binding is not destroyed).
"""

from .. import target_mb as tm
from ..apps import wasi_proc_exit, wasi_setup

EXPECTED_DESTROYS = 5


def module(e):
    top = []
    wasi_setup(e, top)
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

    top.append(e.let("heap", e.import_local("wasm_alloc", "wasm-alloc.atz")))
    top.append(e.let("destructor", e.import_local("destructor", "destructor.atz")))
    wasi_proc_exit(e, top)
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
    top.append(e.let("owned_blk", e.fld(e.v("owned_r"), "type")))
    top.append(e.let("own_blk", e.fld(e.v("owned_r"), "own")))

    def malloc(n):
        return e.call(e.fld(lo("heap"), "malloc"), e.n(n))

    def owned(v):
        return e.mb.as_(v, lo("own_blk"))

    # A function returning an owned value: a dependency whose return type is the owned type; the caller owns the
    # block it yields.
    top.append(
        e.let(
            "make",
            e.call(
                e.fld(e.v("wasm"), "func_dep"),
                e.rec(
                    e.p("name", e.s("make")),
                    e.p("params", e.tup()),
                    e.p(
                        "ty",
                        e.call(
                            e.fld(e.v("wasm"), "fn"),
                            e.rec(e.p("params", e.tup()), e.p("ret", e.v("owned_blk"))),
                        ),
                    ),
                    e.p("body", e.stage(e.seq(e.ret(owned(malloc(16)))))),
                ),
            ),
        )
    )

    body = e.seq(
        e.seq(
            e.let("a", owned(malloc(16))),
            e.let("b", owned(malloc(16))),
            e.let("c", e.call(e.fld(e.v("b"), "move"), e.tup())),
            e.mb.set(e.v("a"), owned(malloc(16))),
            e.call(lo("make"), e.tup()),
            e.let("d", e.call(lo("make"), e.tup())),
            # a write into the block through its raw pointer (`raw()`: the binding stays the owner)
            e.mb.set(
                e.mb.field(
                    tm.conv(
                        e,
                        lo("ptr_cast"),
                        e.call(e.fld(e.v("c"), "raw"), e.tup()),
                        lo("t_pi32"),
                    ),
                    e.n(0),
                ),
                e.n(5),
            ),
        ),
        e.call(lo("proc_exit"), e.call(e.fld(cell(), "wrap"), lo("t_u32"))),
    )
    top.append(e.let("t_pi32", e.call(e.fld(e.v("wasm"), "ptr"), e.v("t_i32"))))
    top.append(e.let("ptr_cast", e.fld(e.v("wasm"), "ptr_cast")))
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
