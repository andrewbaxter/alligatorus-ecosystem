"""platform_linux_heap_check.atz: the test platform layer of a Linux command (registry.py `PLATFORMS_TEST`, the
platform of the x86_64-unknown-linux-gnu test apps): platform_linux.atz's entry point, triple and data layout
(driver.py, glibc's C runtime calls `main`, a native executable that runs itself, with libm) with a heap balance
check (heap_check.py). Production apps (registry.py `PRODUCTION`) run on platform_linux.atz, which has none.

The check counts the whole process's heap: the executable defines `malloc`, `calloc`, `realloc` and `free` (the
layer's counting `heapcheck_<name>`, linked under the C names with `--defsym`), so the app's own references and
every shared library's (glibc's own internal calls, libuv, sqlite, ...) resolve to them, glibc supporting the
replacement of its allocator by the executable's: they forward to glibc's allocator under its exported names
(`__libc_malloc`, ...). The count is kept under a mutex (`heap_lock`): libraries allocate on threads of their own
(libuv's thread pool resolving names). `main` is linked with `--wrap`, so the C runtime calls `__wrap_main`, which
registers the exit handler and runs the app's `main`.

At exit the handler first has glibc free what it keeps for the process life (`__libc_freeres`: stdio buffers, the
resolver's and locales' state, the stacks of ended threads; what memory debuggers call at exit, after which glibc
runs only the rest of `exit`), then the count must be zero. What any other library keeps until it is torn down is
the app's to tear down before it exits (executor_uv.atz's `teardown`: the loop closed, libuv's thread pool joined):
an app that does not is a leak the check reports, as a block the app loses is.

What it does not check: a process ending through a trap, a signal or `_exit` runs no exit handler; the aligned
allocators (`memalign`, `posix_memalign`, `aligned_alloc`, `valloc`, `pvalloc`) are not counted, so a library using
one would unbalance the count by its `free`s (none of the linked libraries does); a thread still running at exit
(the app started it and did not end it) may change the count after the verdict."""

from ..llvm.extern import Extern
from . import heap_check, linux

# pthread_mutex_t: 40 bytes, 8-aligned (an array of i64s), zeroed is PTHREAD_MUTEX_INITIALIZER
MUTEX_WORDS = 5


def module(builder, triple):
    heap_checker = heap_check.HeapCheck(
        builder,
        lambda name: "__libc_" + name,
        [
            Extern("__real_main", ["i32", "pointer_void", "pointer_void"], "i32", False),
            Extern("__libc_freeres", [], "void", False),
            Extern("pthread_mutex_lock", ["pointer_void"], "i32", False),
            Extern("pthread_mutex_unlock", ["pointer_void"], "i32", False),
        ],
    )
    heap_checker.global_zeroed(
        "heap_lock",
        builder.call(
            heap_checker.llvm("array"),
            builder.record(
                builder.entry("element", builder.use("type_i64")), builder.entry("count", builder.number(MUTEX_WORDS))
            ),
        ),
    )
    dependency_kit = heap_checker.dependency_kit
    live = dependency_kit.at(dependency_kit.global_pointer("heap_live"))
    dependency_kit.dependency(
        heap_checker.definitions,
        "heap_count",
        ["delta"],
        ["type_i64"],
        "type_void",
        dependency_kit.call(
            "pthread_mutex_lock", dependency_kit.cast(dependency_kit.global_pointer("heap_lock"), "type_pointer_void")
        ),
        dependency_kit.set(live, dependency_kit.add(live, builder.use("delta"))),
        dependency_kit.call(
            "pthread_mutex_unlock", dependency_kit.cast(dependency_kit.global_pointer("heap_lock"), "type_pointer_void")
        ),
    )
    heap_checker.exit_handler([dependency_kit.call("__libc_freeres", builder.tuple())], builder.number(0), [])
    export_kit = heap_checker.export_kit
    heap_checker.counting(
        "heapcheck_", lambda delta: export_kit.call("heap_count", export_kit.number(delta, "type_i64"))
    )
    use = builder.use
    heap_checker.export(
        "__wrap_main",
        ["argc", "argv", "envp"],
        "__real_main_function_type",
        builder.sequence(
            export_kit.call("atexit", export_kit.function_pointer("heap_at_exit")),
            builder.return_(export_kit.call("__real_main", use("argc"), use("argv"), use("envp"))),
        ),
    )
    links = ["--wrap=main", *[f"--defsym={name}=heapcheck_{name}" for name in heap_check.HEAP_FUNCTIONS]]
    return heap_checker.module(
        triple,
        linux.DATA_LAYOUT,
        "main",
        ["-relocation-model=pic"],
        "clang",
        ["-Wl," + ",".join(links)],
        ["m"],
        builder.option_none(builder.module_builder.types_string()),
    )
