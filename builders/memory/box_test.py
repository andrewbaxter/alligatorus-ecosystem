"""box-test.atz (llvm) / box-test-wasm.atz (wasi): an app over box-, shared- and cell-<target>.atz. The element is a
record `{a: block, n: i32}` whose `block` is a destructor.atz type over `ptr(void)` counting its destroys into a
zeroed global. The app exits with 0, else the number of the first check that failed:
- a box of the record: `n` read through `get()` (5), assigned in place and read again (7), the block assigned in
  place (the old one destroyed at once: 1), the box dropped (its record's block: 2);
- a box moved to another binding: dropped once (3);
- a box of an i32: assigned through `get()` and read back (nothing drops);
- a box of a box of the record: the inner record's `n` read through both `get()`s, the outer box dropped (4);
- a shared record cloned twice (one clone dropped early): `n` read through two owners, nothing destroyed while an
  owner lives (4 still), the last owner's drop destroys the block once (5);
- a cell of the record: two readers at once (`n` 3 through both), then a writer assigning `n` (4), then a reader
  seeing it, the cell dropped (6); a reader and a writer one after another in a loop (each guard released at the end
  of its round);
- a shared cell (the editor's state shape): a writer through one owner, a reader through another seeing the write,
  the last owner's drop (7).
`ERRS` (llvm) must fail to compile; `TRAPS` (both targets) must trap: a writer while a reader lives (`rw`), a
reader while a writer lives (`wr`), two writers (`ww`).
"""

from .. import target_mb as tm

from ..apps import typed_func_dep, wasi_proc_exit
from ..root_mode import APP, root_mode_finish
from ..target_mb import LLVM, WASM
from ..wasm.wat import bind_types

FILES = {LLVM: "box-test.atz", WASM: "box-test-wasm.atz"}
# llvm modules that must fail to compile: a box of a borrow type (`borrow_elem`: a stored reference carries a
# lifetime level), a shared value's element assigned through `get()` (`shared_set`: owners only share it), a box's
# element assigned through a shared borrow of the box (`ref_set`), a cell's element assigned through a reader
# (`reader_set`), a cell moved while a guard over it lives (`guard_move`: the guard holds a loan on it)
ERRS = ["borrow_elem", "shared_set", "ref_set", "reader_set", "guard_move"]
TRAPS = ["rw", "wr", "ww"]


def _lo(e, name):
    return e.lower(e.v(name))


def module(e, kind, err=None):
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
    for f in ["type", "own", "ref"]:
        top.append(e.let("blk_" + f, e.fld(e.v("blk"), f)))
    top.append(e.let("rec_t", e.call(e.fld(lib, "record"), e.rec(e.p("a", e.v("blk_type")), e.p("n", e.v("t_i32"))))))
    top.append(e.let("box", e.import_local("box", "box-%s.atz" % kind)))
    top.append(e.let("br", e.call(e.fld(e.v("box"), "type"), e.v("rec_t"))))
    top.append(e.let("bi", e.call(e.fld(e.v("box"), "type"), e.v("t_i32"))))
    top.append(e.let("bb", e.call(e.fld(e.v("box"), "type"), e.fld(e.v("br"), "type"))))
    top.append(e.let("shared", e.import_local("shared", "shared-%s.atz" % kind)))
    top.append(e.let("sr", e.call(e.fld(e.v("shared"), "type"), e.v("rec_t"))))
    top.append(e.let("cellm", e.import_local("cell", "cell-%s.atz" % kind)))
    top.append(e.let("cr", e.call(e.fld(e.v("cellm"), "type"), e.v("rec_t"))))
    top.append(e.let("sc", e.call(e.fld(e.v("shared"), "type"), e.fld(e.v("cr"), "type"))))
    if err == "borrow_elem":
        top.append(e.let("bad", e.call(e.fld(e.v("box"), "type"), e.v("blk_ref"))))

    def i32(n):
        return e.mb.as_(e.n(n), _lo(e, "t_i32"))

    def block():
        # the test's counted resource: a block adopted by the destructor type under test
        return e.mb.as_(e.call(e.fld(_lo(e, "heap"), "malloc"), e.n(16)), _lo(e, "blk_own"))

    def row(n):
        return e.mb.as_(e.rec(e.p("a", block()), e.p("n", i32(n))), _lo(e, "rec_t"))

    def new(lib_, x):
        return e.call(e.lower(e.fld(e.v(lib_), "new")), x)

    def get(v):
        return e.call(e.fld(v, "get"), e.tup())

    numbers = iter(range(1, 100))

    def check(cond):
        """The first failed check's number is the status."""
        number = next(numbers)
        return e.if_only(
            e.mb.operator_and(e.not_(cond), e.eq(e.v("fails"), e.n(0))), e.mb.set(e.v("fails"), i32(number))
        )

    def destroyed(n):
        return check(e.eq(cell(), e.n(n)))

    stmts = [
        e.let("fails", i32(0)),
        e.seq(
            e.let("b", new("br", row(5))),
            check(e.eq(e.fld(get(e.v("b")), "n"), e.n(5))),
            e.mb.set(e.fld(get(e.v("b")), "n"), i32(7)),
            check(e.eq(e.fld(get(e.v("b")), "n"), e.n(7))),
            destroyed(0),
            e.mb.set(e.fld(get(e.v("b")), "a"), block()),
            destroyed(1),
        ),
        destroyed(2),
        e.seq(e.let("b", new("br", row(1))), e.let("m", e.call(e.fld(e.v("b"), "move"), e.tup()))),
        destroyed(3),
        e.seq(
            e.let("i", new("bi", i32(5))),
            e.mb.set(get(e.v("i")), i32(6)),
            check(e.eq(get(e.v("i")), e.n(6))),
        ),
        destroyed(3),
        e.seq(
            e.let("o", new("bb", new("br", row(4)))),
            check(e.eq(e.fld(get(get(e.v("o"))), "n"), e.n(4))),
        ),
        destroyed(4),
    ]
    def clone(lib_, r):
        return e.call(e.lower(e.fld(e.v(lib_), "clone")), r)

    def guard(kind, c):
        return e.call(e.lower(e.fld(e.v("cr"), kind)), c)

    loop = e.lower(e.call(e.fld(lib, "loop_fn"), e.rec())) if wasm else e.lower(e.fld(lib, "loop"))
    stmts += [
        e.seq(
            e.let("s", new("sr", row(9))),
            e.let("s2", clone("sr", e.v("s"))),
            e.seq(e.let("s3", clone("sr", e.v("s2")))),
            check(e.eq(e.fld(get(e.v("s")), "n"), e.n(9))),
            check(e.eq(e.fld(get(e.v("s2")), "n"), e.n(9))),
            destroyed(4),
        ),
        destroyed(5),
        e.seq(
            e.let("c", new("cr", row(3))),
            e.seq(
                e.let("r1", guard("read", e.v("c"))),
                e.let("r2", guard("read", e.v("c"))),
                check(e.eq(e.fld(get(e.v("r1")), "n"), e.n(3))),
                check(e.eq(e.fld(get(e.v("r2")), "n"), e.n(3))),
            ),
            e.seq(e.let("w", guard("write", e.v("c"))), e.mb.set(e.fld(get(e.v("w")), "n"), i32(4))),
            e.seq(e.let("r", guard("read", e.v("c"))), check(e.eq(e.fld(get(e.v("r")), "n"), e.n(4)))),
            e.let("i", i32(0)),
            e.mb.labeled(
                "rounds",
                e.foreach(
                    loop,
                    "_",
                    e.seq(
                        e.if_only(e.eq(e.v("i"), e.n(3)), e.mb.return_label("rounds")),
                        e.seq(e.let("r", guard("read", e.v("c"))), check(e.eq(e.fld(get(e.v("r")), "n"), e.n(4)))),
                        e.seq(e.let("w", guard("write", e.v("c"))), e.mb.set(e.fld(get(e.v("w")), "n"), i32(4))),
                        e.mb.set(e.v("i"), e.mb.operator_add(e.v("i"), e.n(1))),
                    ),
                ),
            ),
            destroyed(5),
        ),
        destroyed(6),
        e.seq(
            e.let("t", new("sc", new("cr", row(1)))),
            e.let("t2", clone("sc", e.v("t"))),
            e.seq(e.let("w", guard("write", get(e.v("t2")))), e.mb.set(e.fld(get(e.v("w")), "n"), i32(8))),
            e.seq(e.let("r", guard("read", get(e.v("t")))), check(e.eq(e.fld(get(e.v("r")), "n"), e.n(8)))),
            destroyed(6),
        ),
        destroyed(7),
    ]
    if err in TRAPS:
        first, second = {"rw": ("read", "write"), "wr": ("write", "read"), "ww": ("write", "write")}[err]
        stmts = [
            e.let("fails", i32(0)),
            e.let("c", new("cr", row(1))),
            e.let("g1", guard(first, e.v("c"))),
            e.let("g2", guard(second, e.v("c"))),
        ]
    if err == "reader_set":
        stmts = [
            e.let("fails", i32(0)),
            e.let("c", new("cr", row(1))),
            e.let("r", guard("read", e.v("c"))),
            e.mb.set(e.fld(get(e.v("r")), "n"), i32(2)),
        ]
    if err == "guard_move":
        stmts = [
            e.let("fails", i32(0)),
            e.let("c", new("cr", row(1))),
            e.let("r", guard("read", e.v("c"))),
            e.let("m", e.call(e.fld(e.v("c"), "move"), e.tup())),
            check(e.eq(e.fld(get(e.v("r")), "n"), e.n(1))),
        ]
    if err == "shared_set":
        stmts = [e.let("fails", i32(0)), e.let("s", new("sr", row(1))), e.mb.set(e.fld(get(e.v("s")), "n"), i32(2))]
    if err == "ref_set":
        stmts = [
            e.let("fails", i32(0)),
            e.let("b", new("br", row(1))),
            e.let("r", e.mb.as_(e.v("b"), e.fld(_lo(e, "br"), "ref"))),
            e.mb.set(e.fld(get(e.v("r")), "n"), i32(2)),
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
