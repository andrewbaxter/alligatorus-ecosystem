"""platform-linux-heapcheck.atz: the test platform layer of a Linux command (registry.py `PLATFORMS_TEST`, the
platform of the x86_64-unknown-linux-gnu test apps): platform-linux.atz's entry point, triple and data layout
(driver.py, glibc's C runtime calls `main`, a native executable that runs itself, with libm) with a heap balance
check. Production apps (registry.py `APPS_PRODUCTION`) run on platform-linux.atz, which has none.

The app is linked with `--wrap` over `malloc`, `calloc`, `realloc`, `free` and `main`, so every reference to them from
the app's own object (and the C runtime's reference to `main`) goes to the layer's `__wrap_*` definitions, which forward
to the `__real_*` ones and keep `heap_live`, the count of the app's live heap blocks: +1 for a non-null result of
`malloc` or `calloc`, and of `realloc(NULL, n)`; -1 for `free(p)` of a non-null `p`, and for `realloc(p, 0)` of a
non-null `p` returning NULL (glibc frees `p` then); any other `realloc(p, n)` keeps the count (it moves the block, or
fails and leaves `p` live). `__wrap_main` registers `heap_at_exit` with `atexit` and runs the app's `main`, marking
that it returned (`heap_returned`); the C runtime's `exit` then runs the exit handlers in reverse order of
registration, the app's own first (a static owned slot dropping its value), `heap_at_exit` last: after a return from
`main`, a nonzero count prints `heap: N blocks live at exit` to stderr and ends the process with status 86 instead of
`main`'s (`_exit`; a status no trap, signal (128 + n) or sanitizer convention uses).

The optimizer must not know the heap functions: knowing them, it deletes an allocation whose block nothing reads (a
`malloc` whose result is only stored to memory that is later overwritten or dropped, its `free`, a block that only
lives between the two), so a block the app's code leaks (an old value overwritten, a forgotten owner) has no call
left to count, and the leak the code has is not seen. The IR is optimized by `opt -O2` with each heap function
disabled as a library function (`-disable-builtin`, which the compiler driver does not offer for IR input), compiled
by `llc -O2` (position-independent, the driver's default executable is) and only linked by clang: every allocation
the code makes is a call the wraps count. Its leaking controls are heap-balance-test-leak.atz (a bare `malloc`) and
heap-leak-test-<route>.atz (one per library allocation route).

What it does not check: an app ending through `exit()` or a trap never returns from `main`, so its count is never
read; references from shared libraries (libc, libuv, sqlite) are not wrapped, so a block a library allocates and the
app frees (or the reverse) unbalances the count; the count is a plain (non-atomic) global, so the app's allocating
code must run on one thread."""

from ..eco_mb import p
from ..llvm.extern import Extern, bind_types, llvm_top
from ..llvm.kit import Kit
from ..target_mb import a, str_
from . import driver, linux

# The real functions the wrappers forward to, and the stderr printer.
EXTERNS = [
    Extern("__real_malloc", ["usize"], "pv", False),
    Extern("__real_calloc", ["usize", "usize"], "pv", False),
    Extern("__real_realloc", ["pv", "usize"], "pv", False),
    Extern("__real_free", ["pv"], "void", False),
    Extern("__real_main", ["i32", "pv", "pv"], "i32", False),
    Extern("dprintf", ["i32", "pu8"], "i32", True),
    Extern("atexit", ["pv"], "i32", False),
    Extern("_exit", ["i32"], "void", False),
]
LEAK_STATUS = 86
# The heap functions the app's references to are wrapped, and that the optimizer does not know as library functions.
HEAP_FNS = ["malloc", "calloc", "realloc", "free"]


def module(e, triple):
    llvm = llvm_top(e)
    defs = []
    bind_types(e, defs, llvm)
    for ex in EXTERNS:
        defs.append(e.let(ex.name + "_fn_t", ex.fn_type(e, llvm)))
        defs.append(e.let(ex.name, ex.declare(e, llvm("extern_fn"), e.v(ex.name + "_fn_t"))))
    defs.append(
        e.let("heap_live", e.call(llvm("alloc_dep"), e.rec(p("name", e.s("heap_live")), p("ty", e.v("t_i64")))))
    )
    defs.append(
        e.let("heap_returned", e.call(llvm("alloc_dep"), e.rec(p("name", e.s("heap_returned")), p("ty", e.v("t_i8")))))
    )
    defs.append(
        e.let(
            "heap_live_text",
            e.call(
                llvm("cstr_dep"),
                e.rec(p("name", e.s("heap_live_text")), p("text", e.s("heap: %ld blocks live at exit\n"))),
            ),
        )
    )
    # The exit handler, a module-level dependency (its body one stage up).
    k1 = Kit(e, depth=1)
    k1.dep(
        defs,
        "heap_at_exit",
        [],
        [],
        "t_void",
        k1.if_(
            k1.and_(k1.ne(k1.at(k1.gptr("heap_returned")), e.n(0)), k1.ne(k1.at(k1.gptr("heap_live")), e.n(0))),
            k1.call("dprintf", k1.i32(2), k1.cstr("heap_live_text"), k1.at(k1.gptr("heap_live"))),
            k1.call("_exit", k1.i32(LEAK_STATUS)),
        ),
    )
    # The wrappers' bodies, staged in `main_fn`: module-level names two stages up.
    k = Kit(e, depth=2)
    v = e.v
    live = k.at(k.gptr("heap_live"))

    def count(delta):
        return k.set(live, k.add(live, e.n(delta)))

    def real(name, *args):
        return k.call("__real_" + name, *args)

    wrappers = [
        (
            "malloc",
            ["n"],
            e.seq(
                e.let("r", real("malloc", v("n"))),
                k.if_(k.not_(k.is_null(v("r"))), count(1)),
                e.ret(v("r")),
            ),
        ),
        (
            "calloc",
            ["n", "size"],
            e.seq(
                e.let("r", real("calloc", v("n"), v("size"))),
                k.if_(k.not_(k.is_null(v("r"))), count(1)),
                e.ret(v("r")),
            ),
        ),
        (
            "realloc",
            ["q", "n"],
            e.seq(
                e.let("r", real("realloc", v("q"), v("n"))),
                k.if_else(
                    k.is_null(v("q")),
                    k.if_(k.not_(k.is_null(v("r"))), count(1)),
                    k.if_(k.and_(k.is_null(v("r")), k.eq(v("n"), e.n(0))), count(-1)),
                ),
                e.ret(v("r")),
            ),
        ),
        (
            "free",
            ["q"],
            e.seq(k.if_(k.not_(k.is_null(v("q"))), count(-1)), real("free", v("q"))),
        ),
        (
            "main",
            ["argc", "argv", "envp"],
            e.seq(
                k.call("atexit", k.fn_ptr("heap_at_exit")),
                e.let("status", real("main", v("argc"), v("argv"), v("envp"))),
                k.set(k.at(k.gptr("heap_returned")), e.n(1)),
                e.ret(v("status")),
            ),
        ),
    ]
    main_defs = [
        e.call(
            e.lower(llvm("export_fn")),
            e.rec(
                p("mod", a(e, "mod")),
                p("name", e.s("__wrap_" + name)),
                p("params", e.list_new(str_(e), *[e.s(pn) for pn in params])),
                p("ty", e.lower(v("__real_" + name + "_fn_t"))),
                p("body", e.stage(body)),
            ),
        )
        for name, params, body in wrappers
    ]
    passes = [
        ("opt", ["-O2", *[f"-disable-builtin={name}" for name in HEAP_FNS]], "app.bc"),
        ("llc", ["-O2", "-relocation-model=pic", "-filetype=obj"], "app.o"),
    ]
    cc_args = ["-Wl," + ",".join(f"--wrap={name}" for name in [*HEAP_FNS, "main"])]
    return driver.module(
        e,
        triple,
        linux.DATA_LAYOUT,
        "main",
        passes,
        "clang",
        cc_args,
        ["m"],
        e.opt_none(e.mb.types_string()),
        defs,
        main_defs,
    )
