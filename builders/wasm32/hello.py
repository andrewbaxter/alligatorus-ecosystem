"""hello-wasm32.atz: an llvm app for wasm32 (a WASI command) printing a message through WASI's `fd_write` and
exiting through `proc_exit`, both imported from the host (llvm-wasm32.atz's `import_fn`, typed by wasi-0.1-llvm.atz:
`fd_write(fd, iovs, iovs_len, nwritten) -> errno`, `proc_exit(code)`) rather than reached through libc: the iovec
is a zeroed global of an llvm struct (`{buf, len}`, pointer-wide fields), the message a text dependency; the errno
is the exit code."""

from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish
from ..wasi import wasi

MESSAGE = "hello wasm32!\n"


def module(e):
    top = []
    k = Kit(e)
    k.bind(top)
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    top.append(e.let("t_iov", k.struct_t("iovec", [("buf", "t_pu8"), ("len", "t_usize")])))
    top.append(e.let("wasm32", e.import_local("wasm32", "llvm-wasm32.atz")))
    top.append(e.let("wasi", e.import_local("wasi", wasi.FILES[wasi.LLVM])))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))
    for name in ["fd_write", "proc_exit"]:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("wasm32"), "import_fn"),
                    e.rec(
                        e.p("module", e.fld(e.v("wasi"), "module")),
                        e.p("name", e.s(name)),
                        e.p("ty", e.fld(e.v("wasi"), name + "_t")),
                    ),
                ),
            )
        )
    k.global_(top, "iov", "t_iov")
    k.global_(top, "nwritten", "t_u32")
    k.text(top, "s_hello", MESSAGE)
    body = e.seq(
        k.set(k.fld(k.gptr("iov"), "buf"), k.cstr("s_hello")),
        k.set(k.fld(k.gptr("iov"), "len"), k.num(len(MESSAGE.encode()), "t_usize")),
        e.let(
            "errno",
            k.call("fd_write", k.num(1, "t_i32"), k.cast(k.gptr("iov"), "t_pv"), k.num(1, "t_u32"), k.gptr("nwritten")),
        ),
        k.call("proc_exit", k.wrap(e.v("errno"), "t_u32")),
        e.ret(k.num(0, "t_i32")),
    )
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(
                    e.p("mod", e.v("ll")),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("main_fn_t")),
                    e.p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))
    return top
