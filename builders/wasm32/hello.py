"""hello-wasm32.atz: an llvm app for wasm32 (a WASI command) printing a message through WASI's `fd_write` and
exiting through `proc_exit`, both imported from the host (llvm-wasm32.atz's `import_fn`, typed by wasi-0.1.atz:
`fd_write(fd, iovs, iovs_len, nwritten) -> errno`, `proc_exit(code)`) rather than reached through libc: the iovec
is a zeroed global of an llvm struct (`{buf, len}`, pointer-wide fields), the message a text dependency; the errno
is the exit code."""

from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish
from ..wasi import wasi

MESSAGE = "hello wasm32!\n"


def module(builder):
    top = []
    k = Kit(builder)
    k.bind(top)
    top.append(builder.let("ll", builder.call(k.llvm("new"), builder.tuple())))
    top.append(builder.let("t_iov", k.struct_t("iovec", [("buf", "t_pu8"), ("len", "t_usize")])))
    top.append(builder.let("wasm32", builder.import_local("wasm32", "llvm-wasm32.atz")))
    top.append(builder.let("wasi", builder.import_local("wasi", wasi.FILE)))
    top.append(builder.let("main_fn_t", k.fn_t([], "t_i32")))
    for name in ["fd_write", "proc_exit"]:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("wasm32"), "import_fn"),
                    builder.record(
                        builder.entry("module", builder.field(builder.use("wasi"), "module")),
                        builder.entry("name", builder.string(name)),
                        builder.entry("ty", builder.field(builder.use("wasi"), name + "_t")),
                    ),
                ),
            )
        )
    k.global_(top, "iov", "t_iov")
    k.global_(top, "nwritten", "t_u32")
    k.text(top, "s_hello", MESSAGE)
    body = builder.sequence(
        k.set(k.fld(k.gptr("iov"), "buf"), k.cstr("s_hello")),
        k.set(k.fld(k.gptr("iov"), "len"), k.num(len(MESSAGE.encode()), "t_usize")),
        builder.let(
            "errno",
            k.call("fd_write", k.num(1, "t_i32"), k.cast(k.gptr("iov"), "t_pv"), k.num(1, "t_u32"), k.gptr("nwritten")),
        ),
        k.call("proc_exit", k.wrap(builder.use("errno"), "t_u32")),
        builder.return_(k.num(0, "t_i32")),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    builder.entry("mod", builder.use("ll")),
                    builder.entry("params", builder.tuple()),
                    builder.entry("ty", builder.use("main_fn_t")),
                    builder.entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top
