"""hello-wasm32.atz: an llvm app for the wasm32 configuration (a WASI command) printing a message through WASI's
`fd_write` and exiting through `proc_exit`, both imported from the host (`llvm.import_fn`) rather than reached
through libc: the iovec is a zeroed global of an llvm struct (`{buf, len}`, pointer-wide fields), the message a
text dependency."""

from ..llvm.kit import Kit
from ..llvm.llvm_config import config_select
from ..root_mode import APP, root_mode_finish
from ..wasi.wasi import MODULE

MESSAGE = "hello wasm32!\n"


def module(e):
    top = [config_select(e, "wasm32")]
    k = Kit(e)
    k.bind(top)
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    top.append(e.let("t_iov", k.struct_t("iovec", [("buf", "t_pu8"), ("len", "t_usize")])))
    top.append(e.let("t_piov", k.ptr_t("t_iov")))
    top.append(e.let("t_pusize", k.ptr_t("t_usize")))
    top.append(e.let("fd_write_fn_t", k.fn_t(["t_i32", "t_piov", "t_usize", "t_pusize"], "t_i32")))
    top.append(e.let("proc_exit_fn_t", k.fn_t(["t_i32"], "t_void")))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))
    for name in ["fd_write", "proc_exit"]:
        top.append(
            e.let(
                name,
                e.call(
                    k.llvm("import_fn"),
                    e.rec(e.p("module", e.s(MODULE)), e.p("name", e.s(name)), e.p("ty", e.v(name + "_fn_t"))),
                ),
            )
        )
    k.global_(top, "iov", "t_iov")
    k.global_(top, "nwritten", "t_usize")
    k.text(top, "s_hello", MESSAGE)
    body = e.seq(
        k.set(k.fld(k.gptr("iov"), "buf"), k.cstr("s_hello")),
        k.set(k.fld(k.gptr("iov"), "len"), k.num(len(MESSAGE.encode()), "t_usize")),
        e.let("errno", k.call("fd_write", k.num(1, "t_i32"), k.gptr("iov"), k.num(1, "t_usize"), k.gptr("nwritten"))),
        k.call("proc_exit", e.v("errno")),
        e.ret(k.num(0, "t_i32")),
    )
    top.append(
        e.let(
            "main",
            e.call(
                k.llvm("export_fn"),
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
