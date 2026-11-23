"""platform-wasi-heapcheck.atz: the test platform layer of a WASI command (registry.py `PLATFORMS_TEST`, the platform
of the wasm32-unknown-wasi test apps): platform-wasi.atz's entry point, triple, data layout, compiler driver and
runner (driver.py: wasi-libc's `_start` calls `__main_void`, wasmtime runs the module) with a heap balance check
(heapcheck.py). Production apps (registry.py `PRODUCTION`) run on platform-wasi.atz, which has none.

wasi-libc is a static library, linked into the module: the link wraps `malloc`, `calloc`, `realloc`, `free` and
`__main_void` (`wasm-ld --wrap`), so every reference to them from any object of the link, the app's and wasi-libc's
own (`strdup`, `realpath`, `fopen`, its startup), goes to the layer's `__wrap_*` definitions, which forward to the
`__real_*` ones (wasi-libc's allocator). The module has one thread: the count is a plain global.

wasi-libc keeps what it allocates once for the process life: the table of preopened directories (made on the first
path operation: the table and each directory's prefix) and the environment (on its first use). `__wrap___main_void`
initializes the environment (`__wasilibc_ensure_environ`), takes the count then as the baseline (`heap_base`),
registers the exit handler and runs the app's `__main_void`; the handler, run after every handler the app registered,
frees the preopen table (`__wasilibc_reset_preopens`, wasi-libc's own release of it, as glibc's `__libc_freeres` on
Linux), and the count must then be back at the baseline. Before reporting a leak the handler flushes stdio
(`fflush(NULL)`: the process ends with `_exit`, which flushes nothing).

What it does not check: a process ending through a trap (wasm `unreachable`) or `_exit` runs no exit handler; the
aligned allocators (`aligned_alloc`, `posix_memalign`, `memalign`) are not counted, so a use of one would unbalance
the count by its `free` (nothing linked uses them)."""

from ..llvm.extern import Extern
from . import heapcheck, wasi


def module(builder, triple):
    hc = heapcheck.HeapCheck(
        builder,
        lambda name: "__real_" + name,
        [
            Extern("__real___main_void", [], "i32", False),
            Extern("__wasilibc_ensure_environ", [], "void", False),
            Extern("__wasilibc_reset_preopens", [], "void", False),
            Extern("fflush", ["pv"], "i32", False),
        ],
    )
    hc.global_("heap_base", "t_i64")
    k1 = hc.k1
    hc.exit_handler(
        [k1.call("__wasilibc_reset_preopens", builder.tuple())],
        k1.at(k1.gptr("heap_base")),
        [k1.call("fflush", k1.null())],
    )
    k = hc.k
    live = k.at(k.gptr("heap_live"))
    hc.counting("__wrap_", lambda delta: k.set(live, k.add(live, builder.number(delta))))
    hc.export(
        "__wrap___main_void",
        [],
        "__real___main_void_fn_t",
        builder.sequence(
            k.call("__wasilibc_ensure_environ", builder.tuple()),
            k.set(k.at(k.gptr("heap_base")), live),
            k.call("atexit", k.fn_ptr("heap_at_exit")),
            builder.return_(k.call("__real___main_void", builder.tuple())),
        ),
    )
    links = [f"--wrap={name}" for name in [*heapcheck.HEAP_FNS, "__main_void"]]
    return hc.module(
        triple,
        wasi.DATA_LAYOUT,
        "__main_void",
        [],
        "wasm32-unknown-wasi-clang",
        [*wasi.LINK_ARGS, "-Wl," + ",".join(links)],
        [],
        builder.option_some(builder.module_builder.types_string(), builder.string("wasmtime")),
    )
