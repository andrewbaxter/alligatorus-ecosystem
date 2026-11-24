"""platform_wasi_heap_check.atz: the test platform layer of a WASI command (registry.py `PLATFORMS_TEST`, the platform
of the wasm32-unknown-wasi test apps): platform_wasi.atz's entry point, triple, data layout, compiler driver and
runner (driver.py: wasi-libc's `_start` calls `__main_void`, wasmtime runs the module) with a heap balance check
(heap_check.py). Production apps (registry.py `PRODUCTION`) run on platform_wasi.atz, which has none.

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
from . import heap_check, wasi


def module(builder, triple):
    heap_checker = heap_check.HeapCheck(
        builder,
        lambda name: "__real_" + name,
        [
            Extern("__real___main_void", [], "i32", False),
            Extern("__wasilibc_ensure_environ", [], "void", False),
            Extern("__wasilibc_reset_preopens", [], "void", False),
            Extern("fflush", ["pointer_void"], "i32", False),
        ],
    )
    heap_checker.global_zeroed("heap_base", "type_i64")
    dependency_kit = heap_checker.dependency_kit
    heap_checker.exit_handler(
        [dependency_kit.call("__wasilibc_reset_preopens", builder.tuple())],
        dependency_kit.at(dependency_kit.global_pointer("heap_base")),
        [dependency_kit.call("fflush", dependency_kit.null())],
    )
    export_kit = heap_checker.export_kit
    live = export_kit.at(export_kit.global_pointer("heap_live"))
    heap_checker.counting("__wrap_", lambda delta: export_kit.set(live, export_kit.add(live, builder.number(delta))))
    heap_checker.export(
        "__wrap___main_void",
        [],
        "__real___main_void_function_type",
        builder.sequence(
            export_kit.call("__wasilibc_ensure_environ", builder.tuple()),
            export_kit.set(export_kit.at(export_kit.global_pointer("heap_base")), live),
            export_kit.call("atexit", export_kit.function_pointer("heap_at_exit")),
            builder.return_(export_kit.call("__real___main_void", builder.tuple())),
        ),
    )
    links = [f"--wrap={name}" for name in [*heap_check.HEAP_FUNCTIONS, "__main_void"]]
    return heap_checker.module(
        triple,
        wasi.DATA_LAYOUT,
        "__main_void",
        [],
        "wasm32-unknown-wasi-clang",
        [*wasi.LINK_ARGS, "-Wl," + ",".join(links)],
        [],
        builder.option_some(builder.module_builder.types_string(), builder.string("wasmtime")),
    )
