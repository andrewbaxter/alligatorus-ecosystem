"""heap_balance_test.atz and its variants: the heap balance check of the test platform layers
(platform_linux_heap_check.atz, platform_wasi_heap_check.atz; built for both). The balanced app (`BALANCED`) goes
through every counting rule (`malloc`, `calloc`, `realloc(NULL, n)`, a moving `realloc`, `realloc(p, 0)` (its result
freed: NULL on glibc, a block on wasi-libc), `free` of each block, `free(NULL)`), frees a block the C library
allocated for it (`realpath(".", NULL)`: glibc's, a shared library's, through the executable's `malloc`; wasi-libc's
through the wrapped one) and returns 0; `EXIT` does the same, then ends through `exit(3)` (the check runs on that path
too: status 3). The leaking ones keep one `malloc` block live and the check ends the run with 86: `LEAK` returning
from `main`, `EXIT_LEAK` through `exit(3)`. Nothing reads a block: the optimizer, not knowing the heap functions,
keeps every call (a leaked block nothing reads is still counted)."""

from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish

BALANCED = "balanced"
EXIT = "exit"
LEAK = "leak"
EXIT_LEAK = "exit_leak"


def module(builder, variant):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    use = builder.use
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    top.append(builder.let("libc", builder.import_local("libc", "libc_hosted.atz")))
    top.append(builder.let("main_function_type", kit.function_type([], "type_i32")))

    def size(byte_count):
        return kit.number(byte_count, "type_usize")

    if variant in [LEAK, EXIT_LEAK]:
        body = [kit.library_call("libc", "malloc", size(8))]
    else:
        kit.text(top, "dot_text", ".")
        body = [
            builder.let("malloc_block", kit.library_call("libc", "malloc", size(8))),
            kit.library_call("libc", "free", use("malloc_block")),
            builder.let("calloc_block", kit.library_call("libc", "calloc", size(4), size(8))),
            kit.library_call("libc", "free", use("calloc_block")),
            builder.let("realloc_block", kit.library_call("libc", "realloc", kit.null(), size(8))),
            kit.set(use("realloc_block"), kit.library_call("libc", "realloc", use("realloc_block"), size(4096))),
            # glibc frees the block and yields NULL; wasi-libc yields a block of its own, which the app frees
            kit.library_call("libc", "free", kit.library_call("libc", "realloc", use("realloc_block"), size(0))),
            kit.library_call("libc", "free", kit.null()),
            kit.library_call(
                "libc",
                "free",
                kit.cast(
                    kit.library_call("libc", "realpath", kit.c_string("dot_text"), kit.null("type_pointer_u8")),
                    "type_pointer_void",
                ),
            ),
        ]
    if variant in [EXIT, EXIT_LEAK]:
        body.append(kit.library_call("libc", "exit", kit.i32(3)))
    body.append(builder.return_(kit.i32(0)))
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(use("platform"), "main_function"),
                builder.record(
                    builder.entry("module", use("llvm_module")),
                    builder.entry("parameters", builder.tuple()),
                    builder.entry("type", use("main_function_type")),
                    builder.entry("body", builder.stage(builder.sequence(*body))),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, use("platform"), use("llvm_module")))
    return top
