"""heap-balance-test.atz and its variants: the heap balance check of the test platform layers
(platform-linux-heapcheck.atz, platform-wasi-heapcheck.atz; built for both). The balanced app (`BALANCED`) goes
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
    k = Kit(builder)
    top = []
    k.bind(top)
    v = builder.use
    top.append(builder.let("ll", builder.call(k.llvm("new"), builder.tuple())))
    top.append(builder.let("c", builder.import_local("libc", "libc-hosted.atz")))
    top.append(builder.let("main_fn_t", k.fn_t([], "t_i32")))

    def size(n):
        return k.num(n, "t_usize")

    if variant in [LEAK, EXIT_LEAK]:
        body = [k.lib("c", "malloc", size(8))]
    else:
        k.text(top, "s_dot", ".")
        body = [
            builder.let("p", k.lib("c", "malloc", size(8))),
            k.lib("c", "free", v("p")),
            builder.let("q", k.lib("c", "calloc", size(4), size(8))),
            k.lib("c", "free", v("q")),
            builder.let("r", k.lib("c", "realloc", k.null(), size(8))),
            k.set(v("r"), k.lib("c", "realloc", v("r"), size(4096))),
            # glibc frees the block and yields NULL; wasi-libc yields a block of its own, which the app frees
            k.lib("c", "free", k.lib("c", "realloc", v("r"), size(0))),
            k.lib("c", "free", k.null()),
            k.lib("c", "free", k.cast(k.lib("c", "realpath", k.cstr("s_dot"), k.null("t_pu8")), "t_pv")),
        ]
    if variant in [EXIT, EXIT_LEAK]:
        body.append(k.lib("c", "exit", k.i32(3)))
    body.append(builder.return_(k.i32(0)))
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(v("platform"), "main_fn"),
                builder.record(
                    builder.entry("mod", v("ll")),
                    builder.entry("params", builder.tuple()),
                    builder.entry("ty", v("main_fn_t")),
                    builder.entry("body", builder.stage(builder.sequence(*body))),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, v("platform"), v("ll")))
    return top
