"""borrow-ref-test.atz (llvm) / borrow-ref-test-wasm.atz (wasi): an app checking that a borrow refers to the place it
borrows (writes through a mutable borrow reach that place, whoever holds the borrow). The exit status is 0, else the
number of the first check that failed:
1. an i32 binding assigned through a local mutable borrow of it;
2. a record's field assigned in a function taking a mutable borrow of the record (`setn`);
3. an i32 binding assigned in a function taking a mutable borrow of it (`seti`);
4. a function reading through a shared borrow sees the caller's current value (`getn` after 2);
5-7. an owned block (destructor.atz, counting its destroys) replaced in a function taking a mutable borrow of it
   (`swap`, marking the new block 42): the old block destroyed there, once (count 1); the caller's binding holds the
   new block (its mark read back), which drops once at the end of its scope (count 2: no block destroyed twice);
8. a record owned through a lifetime set (`lifetimes.own`) has a field assigned through a level reference `L0` to it:
   the owner sees the write (a level reference is the address of the owner's place).
"""

from .. import target_mb as tm

from ..apps import typed_func_dep, wasi_proc_exit
from ..root_mode import APP, root_mode_finish
from ..target_mb import LLVM, WASM
from ..wasm.wat import bind_types

FILES = {LLVM: "borrow-ref-test.atz", WASM: "borrow-ref-test-wasm.atz"}


def _lo(e, name):
    return e.lower(e.v(name))


def module(e, kind):
    wasm = kind == WASM
    top = []
    if wasm:
        top.append(e.let("wasm", e.import_local("wasm", "wat-2.0.atz")))
        top.append(e.let("wasi", e.import_local("wasi", "wasi-0.1.atz")))
        top.append(e.let("m", e.call(e.fld(e.v("wasm"), "new"), e.tup())))
        top.append(e.let("heap", e.import_local("wasm_alloc", "wasm-alloc.atz")))
        lib = e.v("wasm")
        bind_types(e, top)
        top.append(e.let("proc_exit_fn_t", e.fld(e.v("wasi"), "proc_exit_t")))
    else:
        top.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
        top.append(e.let("ll", e.call(e.fld(e.v("llvm"), "new"), e.tup())))
        top.append(e.let("heap", e.import_local("libc", "libc-2.42.atz")))
        lib = e.v("llvm")
        for t in ["i32", "void"]:
            top.append(e.let("t_" + t, e.fld(lib, t)))
        top.append(e.let("t_pv", e.call(e.fld(lib, "ptr"), e.v("t_void"))))
    top.append(e.let("t_pi32", e.call(e.fld(lib, "ptr"), e.v("t_i32"))))
    top.append(e.let("ptr_cast", e.fld(lib, "ptr_cast")))
    top.append(
        e.let(
            "count",
            e.call(
                e.fld(lib, "alloc_dep"),
                e.rec(e.p("name", e.s("destroy_count")), e.p("size", e.n(4)) if wasm else e.p("ty", e.v("t_i32"))),
            ),
        )
    )

    def cell():
        return tm.ptr_at(e, tm.conv(e, _lo(e, "ptr_cast"), e.call(_lo(e, "count"), e.tup()), _lo(e, "t_pi32")), e.n(0))

    top.append(
        typed_func_dep(
            e, lib, "destroy", ["p"], ["t_pv"], "t_void", e.mb.set(cell(), e.mb.operator_add(cell(), e.n(1)))
        )
    )
    top.append(e.let("destructor", e.import_local("destructor", "destructor.atz")))
    top.append(
        e.let(
            "blk",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(e.p("under", e.v("t_pv")), e.p("destroy", e.stage(e.call(e.lower(e.v("destroy")), e.v("self"))))),
            ),
        )
    )
    for f in ["type", "own", "mut"]:
        top.append(e.let("blk_" + f, e.fld(e.v("blk"), f)))
    top.append(e.let("rec_t", e.call(e.fld(lib, "record"), e.rec(e.p("n", e.v("t_i32")), e.p("k", e.v("t_i32"))))))
    top.append(e.let("lt", e.import_local("lifetimes", "lifetimes.atz")))
    for name, of in [("rec_ref", ("ref_type", "rec_t")), ("rec_mut", ("mut_type", "rec_t")), ("i32_mut", ("mut_type", "t_i32"))]:
        top.append(e.let(name, e.call(e.fld(e.v("lt"), of[0]), e.v(of[1]))))
    top.append(e.let("lset", e.call(e.fld(e.v("lt"), "set"), e.rec(e.p("name", e.s("b")), e.p("count", e.n(1))))))
    top.append(e.let("rec_own", e.call(e.fld(e.v("lt"), "own"), e.rec(e.p("set", e.v("lset")), e.p("under", e.v("rec_t"))))))
    top.append(
        e.let(
            "rec_L0",
            e.call(
                e.fld(e.v("lt"), "at"),
                e.rec(e.p("set", e.v("lset")), e.p("index", e.n(0)), e.p("under", e.v("rec_t"))),
            ),
        )
    )

    def i32(n):
        return e.mb.as_(e.n(n), _lo(e, "t_i32"))

    def block():
        # the test's counted resource: a block adopted by the destructor type under test
        return e.mb.as_(e.call(e.fld(_lo(e, "heap"), "malloc"), e.n(16)), _lo(e, "blk_own"))

    def dep(name, params, types, ret, body_):
        top.append(typed_func_dep(e, lib, name, params, types, ret, body_))

    dep("setn", ["m", "n"], ["rec_mut", "t_i32"], "t_void", e.mb.set(e.fld(e.v("m"), "n"), e.v("n")))
    dep("seti", ["m", "n"], ["i32_mut", "t_i32"], "t_void", e.mb.set(e.v("m"), e.v("n")))
    dep("getn", ["m"], ["rec_ref"], "t_i32", e.seq(e.ret(e.fld(e.v("m"), "n"))))
    def marker(b):
        """The first i32 of the block `b` (a load of an owned binding)."""
        return tm.ptr_at(e, tm.conv(e, _lo(e, "ptr_cast"), e.call(e.fld(b, "raw"), e.tup()), _lo(e, "t_pi32")), e.n(0))

    dep(
        "swap",
        ["b"],
        ["blk_mut"],
        "t_void",
        e.seq(e.let("nb", block()), e.mb.set(marker(e.v("nb")), i32(42)), e.mb.set(e.v("b"), e.call(e.fld(e.v("nb"), "move"), e.tup()))),
    )

    numbers = iter(range(1, 100))

    def check(cond):
        """The first failed check's number is the status."""
        number = next(numbers)
        return e.if_only(
            e.mb.operator_and(e.not_(cond), e.eq(e.v("fails"), e.n(0))), e.mb.set(e.v("fails"), i32(number))
        )

    stmts = [
        e.let("fails", i32(0)),
        e.seq(
            e.let("q", i32(1)),
            e.seq(e.let("qm", e.mb.as_(e.v("q"), _lo(e, "i32_mut"))), e.mb.set(e.v("qm"), i32(2))),
            check(e.eq(e.v("q"), e.n(2))),
        ),
        e.seq(
            e.let("r", e.mb.as_(e.rec(e.p("n", i32(1)), e.p("k", i32(9))), _lo(e, "rec_t"))),
            e.call(_lo(e, "setn"), e.tup(e.v("r"), i32(5))),
            e.let("i", i32(1)),
            e.call(_lo(e, "seti"), e.tup(e.v("i"), i32(7))),
            check(e.eq(e.fld(e.v("r"), "n"), e.n(5))),
            check(e.eq(e.v("i"), e.n(7))),
            check(e.eq(e.call(_lo(e, "getn"), e.v("r")), e.n(5))),
        ),
        e.seq(
            e.let("b", block()),
            e.mb.set(marker(e.v("b")), i32(1)),
            e.call(_lo(e, "swap"), e.v("b")),
            check(e.eq(cell(), e.n(1))),
            check(e.eq(marker(e.v("b")), e.n(42))),
        ),
        check(e.eq(cell(), e.n(2))),
        e.seq(
            e.let("o", e.mb.as_(e.rec(e.p("n", i32(1)), e.p("k", i32(9))), _lo(e, "rec_own"))),
            e.let("ol", e.mb.as_(e.v("o"), _lo(e, "rec_L0"))),
            e.mb.set(e.fld(e.v("ol"), "n"), i32(6)),
            check(e.eq(e.fld(e.v("o"), "n"), e.n(6))),
        ),
    ]
    if wasm:
        wasi_proc_exit(e, top)
        top.append(
            e.let("start_fn_t", e.call(e.fld(lib, "fn"), e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_void")))))
        )
        status = e.call(e.fld(e.v("fails"), "wrap"), _lo(e, "t_u32"))
        top.append(
            e.let(
                "start",
                e.call(
                    e.fld(lib, "export_fn"),
                    e.rec(
                        e.p("mod", e.v("m")),
                        e.p("name", e.s("_start")),
                        e.p("params", e.tup()),
                        e.p("ty", e.v("start_fn_t")),
                        e.p("body", e.stage(e.seq(*stmts, e.call(_lo(e, "proc_exit"), status)))),
                    ),
                ),
            )
        )
        top.append(e.ret(e.call(e.fld(e.v("wasm"), "build"), tm.module_must(e, e.call_m0(e.v("m"), "render")))))
        return top
    top.append(e.let("main_fn_t", e.call(e.fld(lib, "fn"), e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32"))))))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(lib, "export_fn"),
                e.rec(
                    e.p("mod", e.v("ll")),
                    e.p("name", e.s("main")),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("main_fn_t")),
                    e.p("body", e.stage(e.seq(*stmts, e.ret(e.v("fails"))))),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, lib, e.v("ll")))
    return top
