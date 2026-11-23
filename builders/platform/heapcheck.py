"""What the heap checking test platform layers (platform-linux-heapcheck.atz, platform-wasi-heapcheck.atz) build the
same way: the counting heap functions, the exit handler's verdict and the layer's module over driver.py. Each layer
decides where the real heap functions are, how its count is kept, and what its C runtime keeps for the process life.
The browser's check (web/crt_browser_heapcheck.py, web/platform_browser_heapcheck.py) shares the counting functions
(`counting_fns`) and the optimizer's arguments (`OPT_ARGS`) alone: its count is read by the host, not at an exit.

The count is `heap_live`, the process's live heap blocks: +1 for a non-null result of `malloc` or `calloc`, and of
`realloc(NULL, n)`; -1 for `free(p)` of a non-null `p`, and for `realloc(p, 0)` of a non-null `p` returning NULL (the
C library frees `p` then); any other `realloc(p, n)` keeps the count (it moves the block, or fails and leaves `p`
live). The entry point's wrapper registers the exit handler with `atexit` before the app's `main` runs, so the C
runtime's `exit` (called by the app, or with `main`'s result once it returns) runs it after every handler the app
registered (a static owned slot dropping its value): a count other than the layer's baseline prints `heap: N blocks
live at exit` to stderr and ends the process with status 86 instead of the app's (`_exit`; a status no trap, signal
(128 + n) or sanitizer convention uses).

The optimizer must not know the heap functions: knowing them, it deletes an allocation whose block nothing reads (a
`malloc` whose result is only stored to memory that is later overwritten or dropped, its `free`, a block that only
lives between the two), so a block the app's code leaks (an old value overwritten, a forgotten owner) has no call
left to count, and the leak the code has is not seen. The IR is optimized by `opt -O2` with each heap function
disabled as a library function (`-disable-builtin`, which the compiler drivers do not offer for IR input) and
compiled by `llc -O2`; the compiler driver only links: every allocation the code makes is a call the count sees."""

from ..eco_mb import p
from ..llvm.extern import Extern, bind_types, llvm_top
from ..llvm.kit import Kit
from ..target_mb import a, str_
from . import driver

LEAK_STATUS = 86
# The heap functions counted, and that the optimizer does not know as library functions.
HEAP_FNS = ["malloc", "calloc", "realloc", "free"]
# `opt`'s arguments: the IR optimized with the heap functions disabled as library functions (the module's doc).
OPT_ARGS = ["-O2", *[f"-disable-builtin={name}" for name in HEAP_FNS]]
# The C functions the exit handler reports through.
EXTERNS = [
    Extern("dprintf", ["i32", "pu8"], "i32", True),
    Extern("atexit", ["pv"], "i32", False),
    Extern("_exit", ["i32"], "void", False),
]


def _heap_sigs(real):
    """The heap functions' externs under the names `real(name)` gives (the real implementations)."""
    return [
        Extern(real("malloc"), ["usize"], "pv", False),
        Extern(real("calloc"), ["usize", "usize"], "pv", False),
        Extern(real("realloc"), ["pv", "usize"], "pv", False),
        Extern(real("free"), ["pv"], "void", False),
    ]


def counting_fns(e, k, real, count, ret):
    """The counting heap functions' (name, parameter names, statements): each forwards to the real one (the
    module-level callable `real(name)`, called through the kit `k`) and keeps the count (the module's doc):
    `count(delta)` is the statement changing it by the int `delta`, `ret(value)` the statement returning `value`."""
    v = e.v

    def call(name, *args):
        return k.call(real(name), *args)

    return [
        (
            "malloc",
            ["n"],
            [e.let("r", call("malloc", v("n"))), k.if_(k.not_(k.is_null(v("r"))), count(1)), ret(v("r"))],
        ),
        (
            "calloc",
            ["n", "size"],
            [e.let("r", call("calloc", v("n"), v("size"))), k.if_(k.not_(k.is_null(v("r"))), count(1)), ret(v("r"))],
        ),
        (
            "realloc",
            ["q", "n"],
            [
                e.let("r", call("realloc", v("q"), v("n"))),
                k.if_else(
                    k.is_null(v("q")),
                    k.if_(k.not_(k.is_null(v("r"))), count(1)),
                    k.if_(k.and_(k.is_null(v("r")), k.eq(v("n"), e.n(0))), count(-1)),
                ),
                ret(v("r")),
            ],
        ),
        ("free", ["q"], [k.if_(k.not_(k.is_null(v("q"))), count(-1)), call("free", v("q"))]),
    ]


class HeapCheck:
    """A heap checking layer's module. `real(name)` names the real implementation of the heap function `name`;
    `externs` are the layer's own C functions (besides the reporting ones and the real heap functions)."""

    def __init__(self, e, real, externs):
        self.e = e
        self.real = real
        self.llvm = llvm_top(e)
        self.defs = []
        bind_types(e, self.defs, self.llvm)
        for ex in [*EXTERNS, *_heap_sigs(real), *externs]:
            self.defs.append(e.let(ex.name + "_fn_t", ex.fn_type(e, self.llvm)))
            self.defs.append(e.let(ex.name, ex.declare(e, self.llvm("extern_fn"), e.v(ex.name + "_fn_t"))))
        self.global_("heap_live", "t_i64")
        self.defs.append(
            e.let(
                "heap_live_text",
                e.call(
                    self.llvm("cstr_dep"),
                    e.rec(p("name", e.s("heap_live_text")), p("text", e.s("heap: %lld blocks live at exit\n"))),
                ),
            )
        )
        # module-level dependencies (bodies one stage up), and the exported functions' bodies, staged in `main_fn`
        # (module-level names two stages up)
        self.k1 = Kit(e, depth=1)
        self.k = Kit(e, depth=2)
        self.main_defs = []

    def global_(self, name, ty):
        """A zeroed global of the type `ty` (a binding name, or an expression), a dependency bound under `name`."""
        e = self.e
        ty_expr = e.v(ty) if isinstance(ty, str) else ty
        self.defs.append(e.let(name, e.call(self.llvm("alloc_dep"), e.rec(p("name", e.s(name)), p("ty", ty_expr)))))

    def exit_handler(self, before, baseline, on_leak):
        """The exit handler `heap_at_exit` (a dependency): the statements `before` (at depth 1), then the verdict:
        `heap_live` other than `baseline` (an i64 expression at depth 1) runs the statements `on_leak`, reports and
        ends the process with 86."""
        k1 = self.k1
        live = k1.at(k1.gptr("heap_live"))
        k1.dep(
            self.defs,
            "heap_at_exit",
            [],
            [],
            "t_void",
            *before,
            k1.if_(
                k1.ne(live, baseline),
                *on_leak,
                k1.call("dprintf", k1.i32(2), k1.cstr("heap_live_text"), k1.sub(live, baseline)),
                k1.call("_exit", k1.i32(LEAK_STATUS)),
            ),
        )

    def export(self, name, params, ty_name, body):
        """The function `name` exported under that symbol, its parameter names, its type the binding `ty_name` (a
        module-level function type) and its body (at depth 2)."""
        e = self.e
        self.main_defs.append(
            e.call(
                e.lower(self.llvm("export_fn")),
                e.rec(
                    p("mod", a(e, "mod")),
                    p("name", e.s(name)),
                    p("params", e.list_new(str_(e), *[e.s(pn) for pn in params])),
                    p("ty", e.lower(e.v(ty_name))),
                    p("body", e.stage(body)),
                ),
            )
        )

    def counting(self, prefix, count):
        """The counting heap functions (`counting_fns`), exported as `prefix + name`; `count(delta)` is the statement
        (at depth 2) changing the count by the int `delta`."""
        e = self.e
        for name, params, stmts in counting_fns(e, self.k, self.real, count, e.ret):
            self.export(prefix + name, params, self.real(name) + "_fn_t", e.seq(*stmts))

    def module(self, triple, data_layout, entry, llc_args, cc, cc_args, runtime_libs, executor):
        """The layer's module over driver.py: the IR through `opt` (the heap functions disabled as library
        functions) and `llc` (`llc_args` besides `-O2` and an object output), then linked by `cc`."""
        passes = [
            ("opt", OPT_ARGS, "app.bc"),
            ("llc", ["-O2", *llc_args, "-filetype=obj"], "app.o"),
        ]
        return driver.module(
            self.e,
            triple,
            data_layout,
            entry,
            passes,
            cc,
            cc_args,
            runtime_libs,
            executor,
            self.defs,
            self.main_defs,
        )
