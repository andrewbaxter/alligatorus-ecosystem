"""vec-trap.atz / vec-trap-wasm.atz: apps that index an empty vec, which must trap (the process ends with a non-zero
status). The wasm app first writes `before` to stdout (fd_write is unbuffered, so it survives the trap); the llvm app
prints nothing, since buffered stdout is lost in the trap."""

from .. import target_mb as tm

from ..root_mode import APP, root_mode_finish
from ..apps import llvm_setup, llvm_top, wasi_setup, wasi_top

WASM = "wasm"
LLVM = "llvm"
MESSAGE = b"before\n"


def _llvm(e):
    setup = []
    llvm_setup(e, setup)
    setup.append(
        e.let(
            "main_fn_t",
            e.call(
                e.fld(e.v("llvm"), "fn"),
                e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32"))),
            ),
        )
    )

    top = []
    llvm_top(e, top, setup)
    top.append(e.let("vec", e.import_local("vec", "vec-llvm.atz")))
    top.append(e.let("ints", e.call(e.fld(e.v("vec"), "type"), e.v("t_i32"))))
    for f in ["type", "own", "new"]:
        top.append(e.let("ints_" + f, e.fld(e.v("ints"), f)))
    body = e.seq(
        e.let("v", e.call(e.lower(e.v("ints_new")), e.tup())),
        e.let("x", e.call(e.fld(e.v("v"), "at"), e.n(0))),
        e.ret(e.v("x")),
    )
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
                    e.p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("llvm"), e.v("ll")))
    return top


def _wasm(e):
    setup = []
    wasi_setup(e, setup)
    setup.append(e.let("fd_write_fn_t", e.fld(e.v("wasi"), "fd_write_t")))
    setup.append(
        e.let(
            "start_fn_t",
            e.call(
                e.fld(e.v("wasm"), "fn"),
                e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_void"))),
            ),
        )
    )
    for name in ["ptr_cast", "ptr_to_int"]:
        setup.append(e.let(name, e.fld(e.v("wasm"), name)))

    top = []
    wasi_top(e, top, setup)
    top.append(e.let("vec", e.import_local("vec", "vec-wasm.atz")))
    for name, ty in [("proc_exit", "proc_exit_fn_t"), ("fd_write", "fd_write_fn_t")]:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("wasm"), "import_fn"),
                    e.rec(
                        e.p("module", e.fld(e.v("wasi"), "module")),
                        e.p("name", e.s(name)),
                        e.p("ty", e.v(ty)),
                    ),
                ),
            )
        )
    for vname, elem in [("ints", "t_i32"), ("bytes", "t_u8")]:
        top.append(e.let(vname, e.call(e.fld(e.v("vec"), "type"), e.v(elem))))
        for f in ["type", "own", "new"]:
            top.append(e.let(vname + "_" + f, e.fld(e.v(vname), f)))
    # The iovec (address, length) and the written-count cell fd_write fills, as u32 data blocks.
    for name, values in [("iov", e.tup(e.n(0), e.n(0))), ("nwritten", e.tup(e.n(0)))]:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("wasm"), "data_fn"),
                    e.rec(
                        e.p("mod", e.v("m")),
                        e.p("name", e.s(name)),
                        e.p("elem", e.v("t_u32")),
                        e.p("values", values),
                        e.p(
                            "relocs", e.list_new(e.rec(e.p("index", e.mb.types_int()), e.p("decl", e.mb.eval_value())))
                        ),
                    ),
                ),
            )
        )

    def lo(name):
        return e.lower(e.v(name))

    def method(v, name, *args):
        return e.call(e.fld(e.v(v), name), args[0] if len(args) == 1 else e.tup(*args))

    body = e.seq(
        e.let("s", e.call(lo("bytes_new"), e.tup())),
        *[method("s", "push", e.n(b)) for b in MESSAGE],
        e.mb.set(
            tm.ptr_at(e, lo("iov"), e.n(0)),
            tm.conv(e, lo("ptr_to_int"), e.fld(e.v("s"), "data"), lo("t_u32")),
        ),
        e.mb.set(
            tm.ptr_at(e, lo("iov"), e.n(1)),
            e.call(e.fld(e.fld(e.v("s"), "len"), "wrap"), lo("t_u32")),
        ),
        e.call(
            lo("fd_write"),
            e.tup(
                e.n(1),
                tm.conv(e, lo("ptr_cast"), lo("iov"), lo("t_pv")),
                e.n(1),
                lo("nwritten"),
            ),
        ),
        e.let("v", e.call(lo("ints_new"), e.tup())),
        e.let("x", method("v", "at", e.n(0))),
        e.call(lo("proc_exit"), e.call(e.fld(e.v("x"), "wrap"), lo("t_u32"))),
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
    top.append(e.ret(e.call(e.fld(e.v("wasm"), "build"), tm.module_must(e, e.call_m0(e.v("m"), "render")))))
    return top


def module(e, kind):
    if kind == LLVM:
        return _llvm(e)
    if kind == WASM:
        return _wasm(e)
    raise AssertionError(kind)
