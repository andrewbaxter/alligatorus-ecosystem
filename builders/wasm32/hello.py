"""hello_wasm32.atz: an llvm app for wasm32 (a WASI command) printing a message through WASI's `fd_write` and
exiting through `proc_exit`, both imported from the host (llvm_wasm32.atz's `import_function`, typed by wasi_0_1.atz:
`fd_write(fd, iovs, iovs_len, nwritten) -> errno`, `proc_exit(code)`) rather than reached through libc: the iovec
is a zeroed global of an llvm struct (`{buf, buf_len}`, pointer-wide fields), the message a text dependency; the errno
is the exit code."""

from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish
from ..wasi import wasi

MESSAGE = "hello wasm32!\n"


def module(builder):
    top = []
    kit = Kit(builder)
    kit.bind(top)
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    top.append(
        builder.let("iovec_type", kit.struct_type("iovec", [("buf", "type_pointer_u8"), ("buf_len", "type_usize")]))
    )
    top.append(builder.let("wasm32", builder.import_local("wasm32", "llvm_wasm32.atz")))
    top.append(builder.let("wasi", builder.import_local("wasi", wasi.FILE)))
    top.append(builder.let("main_function_type", kit.function_type([], "type_i32")))
    for name in ["fd_write", "proc_exit"]:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("wasm32"), "import_function"),
                    builder.record(
                        builder.entry("module", builder.field(builder.use("wasi"), "module")),
                        builder.entry("name", builder.string(name)),
                        builder.entry("type", builder.field(builder.use("wasi"), name + "_type")),
                    ),
                ),
            )
        )
    kit.global_zeroed(top, "iovec", "iovec_type")
    kit.global_zeroed(top, "nwritten", "type_u32")
    kit.text(top, "hello_text", MESSAGE)
    body = builder.sequence(
        kit.set(kit.field(kit.global_pointer("iovec"), "buf"), kit.c_string("hello_text")),
        kit.set(kit.field(kit.global_pointer("iovec"), "buf_len"), kit.number(len(MESSAGE.encode()), "type_usize")),
        builder.let(
            "errno",
            kit.call(
                "fd_write",
                kit.number(1, "type_i32"),
                kit.cast(kit.global_pointer("iovec"), "type_pointer_void"),
                kit.number(1, "type_u32"),
                kit.global_pointer("nwritten"),
            ),
        ),
        kit.call("proc_exit", kit.wrap(builder.use("errno"), "type_u32")),
        builder.return_(kit.number(0, "type_i32")),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    builder.entry("module", builder.use("llvm_module")),
                    builder.entry("parameters", builder.tuple()),
                    builder.entry("type", builder.use("main_function_type")),
                    builder.entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
