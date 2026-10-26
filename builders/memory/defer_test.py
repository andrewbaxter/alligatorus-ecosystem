"""defer-test.atz (llvm) / defer-test-wasm.atz (wasi): apps exercising defer.atz; the exit status encodes the order of
four `tick(k)` calls (`cell = cell * 4 + k`): a direct tick(1) in an inner block, that block's deferred tick(2) at its
end, a deferred tick(3) run by a labeled return out of its block (the tick(2) after the return never runs), and the
outer block's deferred tick(1) last: 109."""

from ..root_mode import APP, root_mode_finish
from .. import target_mb as tm
from ..target_mb import fn_of
from ..wasm.wat import bind_types

LLVM = "llvm"
WASM = "wasm"
FILES = {LLVM: "defer-test.atz", WASM: "defer-test-wasm.atz"}
EXPECTED_STATUS = 109


def _lo(e, name):
    return e.lower(e.v(name))


def module(e, kind):
    setup = []
    if kind == LLVM:
        setup.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
        setup.append(e.let("ll", e.call(e.fld(e.v("llvm"), "new"), e.tup())))
        lib = e.v("llvm")
        for t in ["i32", "void"]:
            setup.append(e.let("t_" + t, e.fld(lib, t)))
        setup.append(
            e.let(
                "main_fn_t",
                e.call(e.fld(lib, "fn"), e.rec(e.p("params", e.list_new(e.mb.eval_type())), e.p("ret", e.v("t_i32")))),
            )
        )
        cell_arg = e.p("ty", e.v("t_i32"))
        exported = ["llvm", "ll", "t_i32", "main_fn_t"]
    else:
        setup.append(e.let("wasm", e.import_local("wasm", "wat-2.0.atz")))
        setup.append(e.let("wasi", e.import_local("wasi", "wasi-0.1.atz")))
        setup.append(e.let("m", e.call(e.fld(e.v("wasm"), "new"), e.tup())))
        lib = e.v("wasm")
        bind_types(e, setup)
        setup.append(e.let("proc_exit_fn_t", e.fld(e.v("wasi"), "proc_exit_t")))
        setup.append(
            e.let(
                "start_fn_t",
                e.call(e.fld(lib, "fn"), e.rec(e.p("params", e.list_new(e.mb.eval_type())), e.p("ret", e.v("t_void")))),
            )
        )
        cell_arg = e.p("size", e.int_of(4))
        exported = ["m", "t_i32", "t_u32", "proc_exit_fn_t", "start_fn_t"]
    setup.append(e.let("t_pi32", e.call(e.fld(lib, "ptr"), e.v("t_i32"))))
    setup.append(e.let("ptr_cast", e.fld(lib, "ptr_cast")))
    setup.append(
        e.let(
            "tick_fn_t",
            e.call(
                e.fld(lib, "fn"),
                e.rec(e.p("params", e.list_new(e.mb.eval_type(), e.v("t_i32"))), e.p("ret", e.v("t_void"))),
            ),
        )
    )
    setup.append(e.let("cells", e.call(e.fld(lib, "alloc_dep"), e.rec(e.p("name", e.s("cells")), cell_arg))))
    exported += ["t_pi32", "ptr_cast", "tick_fn_t", "cells"]
    setup.append(e.ret(e.rec(*[e.p(n, e.v(n)) for n in exported])))

    top = []
    if kind == WASM:
        top.append(e.let("wasm", e.import_local("wasm", "wat-2.0.atz")))
        top.append(e.let("wasi", e.import_local("wasi", "wasi-0.1.atz")))
    top.append(e.let("k", e.lower(e.mb.seq(setup))))
    for n in exported:
        top.append(e.let(n, e.fld(e.v("k"), n)))
    top.append(e.let("defer", e.import_local("defer", "defer.atz")))
    lib = e.v("llvm" if kind == LLVM else "wasm")
    mod = e.v("ll" if kind == LLVM else "m")

    def cell():
        return e.mb.field(
            tm.conv(e, _lo(e, "ptr_cast"), e.call(fn_of(e, _lo(e, "cells")), e.tup()), _lo(e, "t_pi32")), e.n(0)
        )

    top.append(
        e.let(
            "tick",
            e.call(
                e.fld(lib, "func_fn"),
                e.rec(
                    e.p("mod", mod),
                    e.p("name", e.s("tick")),
                    e.p("params", e.tup(e.s("k"))),
                    e.p("ty", e.v("tick_fn_t")),
                    e.p(
                        "body",
                        e.stage(e.mb.set(cell(), e.mb.operator_add(e.mb.operator_mul(cell(), e.n(4)), e.v("k")))),
                    ),
                ),
            ),
        )
    )

    def tick(k):
        return e.call(_lo(e, "tick"), e.mb.as_(e.n(k), _lo(e, "t_i32")))

    def deferred(name, k):
        return e.let(
            name, e.call(e.fld(_lo(e, "defer"), "of"), e.tup(_lo(e, "tick"), e.mb.as_(e.n(k), _lo(e, "t_i32"))))
        )

    body = e.seq(
        deferred("a", 1),
        e.seq(deferred("b", 2), tick(1)),
        e.mb.labeled(
            "x",
            e.seq(
                deferred("c", 3),
                e.if_only(e.not_(e.eq(cell(), e.n(0))), e.mb.return_label("x")),
                tick(2),
            ),
        ),
    )
    if kind == LLVM:
        top.append(
            e.let(
                "main",
                e.call(
                    e.fld(lib, "export_fn"),
                    e.rec(
                        e.p("mod", mod),
                        e.p("name", e.s("main")),
                        e.p("params", e.tup()),
                        e.p("ty", e.v("main_fn_t")),
                        e.p("body", e.stage(e.seq(body, e.ret(cell())))),
                    ),
                ),
            )
        )
        top.append(root_mode_finish(APP, e, e.v("llvm"), e.v("ll")))
        return top
    top.append(
        e.let(
            "proc_exit",
            e.call(
                e.fld(lib, "import_fn"),
                e.rec(
                    e.p("module", e.fld(e.v("wasi"), "module")),
                    e.p("name", e.s("proc_exit")),
                    e.p("ty", e.v("proc_exit_fn_t")),
                ),
            ),
        )
    )
    top.append(
        e.let(
            "start",
            e.call(
                e.fld(lib, "export_fn"),
                e.rec(
                    e.p("mod", mod),
                    e.p("name", e.s("_start")),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("start_fn_t")),
                    e.p(
                        "body",
                        e.stage(
                            e.seq(body, e.call(_lo(e, "proc_exit"), e.call(e.fld(cell(), "wrap"), _lo(e, "t_u32"))))
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(e.ret(e.call(e.fld(lib, "build"), e.call_m0(mod, "render"))))
    return top
