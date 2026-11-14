"""loans-test.atz (llvm) / loans-test-wasm.atz (wasi): owned results of lifetime functions (lifetimes.atz's
`call_of`) holding loans on their borrowed arguments (an owned value whose type holds loans, destructor.atz). A
block (destructor.atz, a destroy counting into a cell) is passed to `pend`, a lifetime function taking a shared borrow
of it and returning an owned record holding its plain pointer, or to `pendm`, the same over a mutable borrow; each
step is bound in a sequence of its own and checked against the destroy count it must leave: the exit status is 0,
else the number of the first step whose count was wrong. The steps: a result held while its block lives, results
bound in each round of a loop a branch leaves, a result moved to another binding, a result reassigned with another
over the same block, in one branch only, a result as a temporary, the block moved out once the result is dropped, a
borrow result of `idf` (returning its mutable borrow) passed to a plain function and the block moved out after the
call (the call borrows it for its duration only).

ERR_<step> (llvm) builds one step that must fail to compile: the block moved out while a result lives (`move`),
reassigned (`set`) or borrowed mutably (`mut`) while a result holds a shared loan on it, read while a result holds a
mutable loan on it (`read`), a result passed where an owned record without its loans is taken (`pass`) or bound as
that type (`typed`), the block reassigned while a result moved on from the first still lives (`moved`), a result
reassigned with one over another block in one branch only (`branch`), and a result carried out of the block holding
its argument (`escape`: the block drops while the result, whose loans were registered at the call, lives), as is a
borrow result of a lifetime function (`escape_borrow`: `idf`, returning its mutable borrow).
"""

from .. import target_mb as tm
from ..apps import lifetime_func_deps, typed_func_dep, wasi_proc_exit
from ..root_mode import APP, IR, root_mode_finish
from ..wasm.wat import bind_types

LLVM = "llvm"
WASM = "wasm"
FILES = {LLVM: "loans-test.atz", WASM: "loans-test-wasm.atz"}
ERR_STEPS = ["move", "set", "mut", "read", "pass", "typed", "moved", "branch", "escape", "escape_borrow"]
# the run's steps in order, each with the destroys it adds
RUN_STEPS = [
    ("hold", 1),
    ("loop", 1),
    ("moveon", 1),
    ("reset", 1),
    ("branch1", 1),
    ("tmp", 1),
    ("after", 1),
    ("pass_borrow", 1),
]


def _lo(e, name):
    return e.lower(e.v(name))


def module(e, kind, mode=APP):
    wasm = kind == WASM
    err = mode[4:] if mode.startswith("err_") else None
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
                e.rec(e.p("name", e.s("destroy_count")), e.p("size", e.n(4)) if wasm else e.p("ty", e.v("t_i32"))),
            ),
        )
    )

    def cell():
        return tm.ptr_at(e, tm.conv(e, _lo(e, "ptr_cast"), e.call(_lo(e, "count"), e.tup()), _lo(e, "t_pi32")), e.n(0))

    def fn_dep(name, params, param_types, ret, body_):
        return typed_func_dep(e, lib, name, params, param_types, ret, body_)

    top.append(fn_dep("destroy", ["p"], ["t_pv"], "t_void", e.mb.set(cell(), e.mb.operator_add(cell(), e.n(1)))))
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
    for f in ["type", "own", "ref", "mut"]:
        top.append(e.let("blk_" + f, e.fld(e.v("blk"), f)))
    # the result: an owned record holding the block's plain pointer (the loan keeps the block alive)
    top.append(e.let("rec_t", e.call(e.fld(lib, "record"), e.rec(e.p("b", e.v("t_pv")), e.p("x", e.v("t_i32"))))))
    top.append(fn_dep("rsink", ["q"], ["rec_t"], "t_void", e.seq()))
    top.append(
        e.let(
            "prec",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(e.p("under", e.v("rec_t")), e.p("destroy", e.stage(e.call(e.lower(e.v("rsink")), e.v("self"))))),
            ),
        )
    )
    for f in ["type", "own"]:
        top.append(e.let("prec_" + f, e.fld(e.v("prec"), f)))
    top.append(fn_dep("bsink", ["q"], ["blk_type"], "t_void", e.seq()))
    top.append(fn_dep("keep", ["q"], ["prec_type"], "t_void", e.seq()))
    top.append(e.let("lt", e.import_local("lifetimes", "lifetimes.atz")))

    def result(b):
        return e.seq(
            e.ret(
                e.mb.as_(
                    e.rec(e.p("b", e.call(e.fld(b, "raw"), e.tup())), e.p("x", e.mb.as_(e.n(1), _lo(e, "t_i32")))),
                    _lo(e, "prec_own"),
                )
            )
        )

    top.extend(lifetime_func_deps(e, lib, e.v("lt"), "pend", ["b"], ["blk_ref"], "prec_type", result(e.v("b"))))
    top.extend(lifetime_func_deps(e, lib, e.v("lt"), "pendm", ["b"], ["blk_mut"], "prec_type", result(e.v("b"))))
    top.extend(lifetime_func_deps(e, lib, e.v("lt"), "idf", ["b"], ["blk_mut"], "blk_mut", e.seq(e.ret(e.v("b")))))
    top.append(fn_dep("msink", ["q"], ["blk_mut"], "t_void", e.seq()))

    def block():
        heap = e.fld(_lo(e, "heap"), "malloc") if wasm else e.fld(_lo(e, "c"), "malloc")
        return e.mb.as_(e.call(heap, e.n(16)), _lo(e, "blk_own"))

    def i32(n):
        return e.mb.as_(e.n(n), _lo(e, "t_i32"))

    def fail(code):
        return e.if_only(e.eq(e.v("fails"), i32(0)), e.mb.set(e.v("fails"), i32(code)))

    def call(name, *args):
        return e.call(_lo(e, name), args[0] if len(args) == 1 else e.tup(*args))

    def move(name):
        return e.call(e.fld(e.v(name), "move"), e.tup())

    def rounds(*body):
        """Three rounds of `body`, left by a branch."""
        return e.seq(
            e.let("i", i32(0)),
            e.mb.labeled(
                "rounds",
                e.mb.loop(
                    e.seq(
                        *body,
                        e.if_only(e.mb.operator_ge(e.v("i"), e.n(2)), e.mb.return_label("rounds")),
                        e.mb.set(e.v("i"), e.mb.operator_add(e.v("i"), e.n(1))),
                    )
                ),
            ),
        )

    steps = {
        "hold": e.seq(e.let("x", block()), e.let("r", call("pend", e.v("x")))),
        "loop": e.seq(e.let("x", block()), rounds(e.let("r", call("pend", e.v("x"))))),
        "moveon": e.seq(e.let("x", block()), e.let("r", call("pend", e.v("x"))), e.let("r2", move("r"))),
        "reset": e.seq(
            e.let("x", block()), e.let("r", call("pend", e.v("x"))), e.mb.set(e.v("r"), call("pend", e.v("x")))
        ),
        "branch1": e.seq(
            e.let("x", block()),
            e.let("r", call("pend", e.v("x"))),
            e.if_only(e.eq(cell(), e.n(4)), e.mb.set(e.v("r"), call("pend", e.v("x")))),
        ),
        "tmp": e.seq(e.let("x", block()), call("pend", e.v("x"))),
        "after": e.seq(e.let("x", block()), e.seq(e.let("r", call("pendm", e.v("x")))), call("bsink", move("x"))),
        # the errors
        "move": e.seq(e.let("x", block()), e.let("r", call("pend", e.v("x"))), call("bsink", move("x"))),
        "set": e.seq(e.let("x", block()), e.let("r", call("pend", e.v("x"))), e.mb.set(e.v("x"), block())),
        "mut": e.seq(
            e.let("x", block()), e.let("r", call("pend", e.v("x"))), e.let("w", e.mb.as_(e.v("x"), _lo(e, "blk_mut")))
        ),
        "read": e.seq(
            e.let("x", block()), e.let("r", call("pendm", e.v("x"))), e.let("w", e.mb.as_(e.v("x"), _lo(e, "blk_ref")))
        ),
        "pass": e.seq(e.let("x", block()), e.let("r", call("pend", e.v("x"))), call("keep", move("r"))),
        "typed": e.seq(
            e.let("x", block()),
            e.let("r", call("pend", e.v("x"))),
            e.let("q", e.mb.as_(move("r"), _lo(e, "prec_type"))),
        ),
        "moved": e.seq(
            e.let("x", block()),
            e.let("r", call("pend", e.v("x"))),
            e.let("r2", move("r")),
            e.mb.set(e.v("x"), block()),
        ),
        "branch": e.seq(
            e.let("x", block()),
            e.let("y", block()),
            e.let("r", call("pend", e.v("x"))),
            e.if_only(e.eq(cell(), e.n(0)), e.mb.set(e.v("r"), call("pend", e.v("y")))),
        ),
    }

    steps["escape"] = e.seq(
        e.let("r", e.mb.labeled("lb", e.seq(e.let("x", block()), e.mb.return_to("lb", call("pend", e.v("x")))))),
    )
    steps["pass_borrow"] = e.seq(e.let("x", block()), call("msink", call("idf", e.v("x"))), call("bsink", move("x")))
    steps["escape_borrow"] = e.seq(
        e.let("r", e.mb.labeled("lb", e.seq(e.let("x", block()), e.mb.return_to("lb", call("idf", e.v("x")))))),
    )
    stmts = [e.let("fails", i32(0))]
    if err is not None:
        stmts.append(steps[err])
    else:
        total = 0
        for number, (name, delta) in enumerate(RUN_STEPS, 1):
            stmts.append(steps[name])
            total += delta
            stmts.append(e.if_only(e.not_(e.eq(cell(), e.n(total))), fail(number)))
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
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("llvm"), "export_fn"),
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
    top.append(root_mode_finish(IR if err is not None else mode, e, e.v("llvm"), e.v("ll")))
    return top
