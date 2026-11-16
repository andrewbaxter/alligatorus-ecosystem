"""Shared shape of the editor project's WASI test apps: `_start` runs the checks the builder gives; when one fails it
prints the 1-based index of the first that did (a line on stdout) and exits with 1, else with 0
(tests/cases/editor); editor-types.atz's `str` and `bytes` are bound for the checks."""

from . import editor_types
from ..wasm import text_wasm
from ..wasm.kit import Kit
from .. import target_mb as tm


def module(e, imports, checks):
    """`imports`: (binding, file) pairs; `checks(k)`: the list of statements, using `check(cond)` from the kit
    (`k.check`)."""
    k = Kit(e)
    top = []
    k.bind(top)
    top.append(e.let("wasi", e.import_local("wasi", "wasi-0.1.atz")))
    top.append(e.let("m", e.call(e.fld(e.v("wasm"), "new"), e.tup())))
    top.append(e.let("proc_exit_t", e.fld(e.v("wasi"), "proc_exit_t")))
    top.append(e.let("fd_write_t", e.fld(e.v("wasi"), "fd_write_t")))
    top.append(e.let("t_pv", e.call(e.fld(e.v("wasm"), "ptr"), e.fld(e.v("wasm"), "void"))))
    top.append(e.let("start_t", k.fn_t([], "t_void")))
    for name, file in imports:
        top.append(e.let(name, e.import_local(name, file)))
    top.append(e.let("types", e.import_local("types", editor_types.FILE)))
    top.append(e.let("text", e.import_local("text", text_wasm.FILE)))
    for n in editor_types.EXPORTS:
        if n != "t_pu8":
            top.append(e.let(n, e.fld(e.v("types"), n)))
    top.append(
        e.let(
            "proc_exit",
            e.call(
                e.fld(e.v("wasm"), "import_fn"),
                e.rec(
                    e.p("module", e.fld(e.v("wasi"), "module")),
                    e.p("name", e.s("proc_exit")),
                    e.p("ty", e.v("proc_exit_t")),
                ),
            ),
        )
    )

    top.append(
        e.let(
            "fd_write",
            e.call(
                e.fld(e.v("wasm"), "import_fn"),
                e.rec(
                    e.p("module", e.fld(e.v("wasi"), "module")),
                    e.p("name", e.s("fd_write")),
                    e.p("ty", e.v("fd_write_t")),
                ),
            ),
        )
    )
    # The report block: an iovec (pointer, length) at 0, the count written at 8.
    k.block(top, "report", 16)
    count = [0]

    def check(cond):
        count[0] += 1
        return e.if_only(
            e.not_(cond),
            e.if_only(
                e.mb.operator_eq(e.v("fail"), e.n(0)),
                e.mb.set(e.v("fail"), e.n(count[0])),
            ),
        )

    k.check = check
    v = e.v

    # `print_i32(n)`: prints `n` in decimal and a newline on stdout (`k.print(expr)` in the checks, for looking at
    # values while a test is being written): text-wasm.atz's digits into a buffer, a newline after them.
    k.dep(
        top,
        "print_i32",
        ["n"],
        ["t_i32"],
        "t_void",
        e.seq(
            e.let("buf", k.block_addr("report")),
            e.let("b", k.call("bytes_new", e.tup())),
            e.let("digits", k.lib("text", "int_text", k.mut(v("b"), "bytes"), v("n"))),
            k.m(v("b"), "push", k.m(k.i32(10), "wrap", k.lo("t_u8"))),
            k.set(k.at(v("buf"), 0, "t_pi32"), k.addr(e.fld(v("b"), "data"))),
            k.set(
                k.at(v("buf"), 1, "t_pi32"),
                e.mb.as_(e.fld(v("b"), "len"), k.lo("t_i32")),
            ),
            e.seq(
                e.let(
                    "werr",
                    e.call(
                        k.lo("fd_write"),
                        e.tup(
                            e.n(1),
                            k.ptr_of(v("buf"), "t_pv"),
                            e.n(1),
                            k.ptr_of(k.add(v("buf"), e.n(8)), "t_pu32"),
                        ),
                    ),
                )
            ),
        ),
    )

    def print_(value):
        return k.dcall("print_i32", e.mb.as_(value, k.lo("t_i32")))

    k.print = print_

    body = e.seq(
        e.let("fail", k.i32(0)),
        *checks(k),
        k.if_(k.ne(v("fail"), e.n(0)), print_(v("fail"))),
        k.call(
            "proc_exit",
            k.m(
                k.ifelse(k.ne(v("fail"), e.n(0)), k.i32(1), k.i32(0)),
                "wrap",
                k.lo("t_u32"),
            ),
        ),
    )
    top.append(
        e.call(
            e.fld(e.v("wasm"), "export_fn"),
            e.rec(
                e.p("mod", e.v("m")),
                e.p("name", e.s("_start")),
                e.p("params", e.tup()),
                e.p("ty", e.v("start_t")),
                e.p("body", e.stage(body)),
            ),
        )
    )
    top.append(e.ret(e.call(e.fld(e.v("wasm"), "build"), tm.module_must(e, e.call_m0(e.v("m"), "render")))))
    return top
