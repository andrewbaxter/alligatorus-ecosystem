"""What the heap checking test platform layers (platform_linux_heap_check.atz, platform_wasi_heap_check.atz) build the
same way: the counting heap functions, the exit handler's verdict and the layer's module over driver.py. Each layer
decides where the real heap functions are, how its count is kept, and what its C runtime keeps for the process life.
The browser's check (web/crt_browser_heap_check.py, web/platform_browser_heap_check.py) shares the counting functions
(`counting_functions`) and the optimizer's arguments (`OPTIMIZER_ARGUMENTS`) alone: its count is read by the host, not
at an exit.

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

from ..source_builder import entry
from ..llvm.extern import Extern, bind_types, llvm_field_accessor
from ..llvm.kit import Kit
from ..target_builder import argument, string_type
from . import driver

LEAK_STATUS = 86
# The heap functions counted, and that the optimizer does not know as library functions.
HEAP_FUNCTIONS = ["malloc", "calloc", "realloc", "free"]
# `opt`'s arguments: the IR optimized with the heap functions disabled as library functions (the module's doc).
OPTIMIZER_ARGUMENTS = ["-O2", *[f"-disable-builtin={name}" for name in HEAP_FUNCTIONS]]
# The C functions the exit handler reports through.
EXTERNS = [
    Extern("dprintf", ["i32", "pointer_u8"], "i32", True),
    Extern("atexit", ["pointer_void"], "i32", False),
    Extern("_exit", ["i32"], "void", False),
]


def _heap_externs(real):
    """The heap functions' externs under the names `real(name)` gives (the real implementations)."""
    return [
        Extern(real("malloc"), ["usize"], "pointer_void", False),
        Extern(real("calloc"), ["usize", "usize"], "pointer_void", False),
        Extern(real("realloc"), ["pointer_void", "usize"], "pointer_void", False),
        Extern(real("free"), ["pointer_void"], "void", False),
    ]


def counting_functions(builder, kit, real, count, return_statement):
    """The counting heap functions' (name, parameter names, statements): each forwards to the real one (the
    module-level callable `real(name)`, called through the kit `kit`) and keeps the count (the module's doc):
    `count(delta)` is the statement changing it by the int `delta`, `return_statement(value)` the statement returning
    `value`.
    """
    use = builder.use

    def call(name, *arguments):
        return kit.call(real(name), *arguments)

    return [
        (
            "malloc",
            ["n"],
            [
                builder.let("r", call("malloc", use("n"))),
                kit.if_(kit.not_(kit.is_null(use("r"))), count(1)),
                return_statement(use("r")),
            ],
        ),
        (
            "calloc",
            ["n", "size"],
            [
                builder.let("r", call("calloc", use("n"), use("size"))),
                kit.if_(kit.not_(kit.is_null(use("r"))), count(1)),
                return_statement(use("r")),
            ],
        ),
        (
            "realloc",
            ["q", "n"],
            [
                builder.let("r", call("realloc", use("q"), use("n"))),
                kit.if_else(
                    kit.is_null(use("q")),
                    kit.if_(kit.not_(kit.is_null(use("r"))), count(1)),
                    kit.if_(kit.and_(kit.is_null(use("r")), kit.equal(use("n"), builder.number(0))), count(-1)),
                ),
                return_statement(use("r")),
            ],
        ),
        ("free", ["q"], [kit.if_(kit.not_(kit.is_null(use("q"))), count(-1)), call("free", use("q"))]),
    ]


class HeapCheck:
    """A heap checking layer's module. `real(name)` names the real implementation of the heap function `name`;
    `externs` are the layer's own C functions (besides the reporting ones and the real heap functions)."""

    def __init__(self, builder, real, externs):
        self.builder = builder
        self.real = real
        self.llvm = llvm_field_accessor(builder)
        self.definitions = []
        bind_types(builder, self.definitions, self.llvm)
        for extern in [*EXTERNS, *_heap_externs(real), *externs]:
            self.definitions.append(
                builder.let(extern.name + "_function_type", extern.function_type(builder, self.llvm))
            )
            self.definitions.append(
                builder.let(
                    extern.name,
                    extern.declare(builder, self.llvm("extern_function"), builder.use(extern.name + "_function_type")),
                )
            )
        self.global_zeroed("heap_live", "type_i64")
        self.definitions.append(
            builder.let(
                "heap_live_text",
                builder.call(
                    self.llvm("c_string_dependency"),
                    builder.record(
                        entry("name", builder.string("heap_live_text")),
                        entry("text", builder.string("heap: %lld blocks live at exit\n")),
                    ),
                ),
            )
        )
        # module-level dependencies (bodies one stage up), and the exported functions' bodies, staged in `main_function`
        # (module-level names two stages up)
        self.dependency_kit = Kit(builder, depth=1)
        self.export_kit = Kit(builder, depth=2)
        self.main_definitions = []

    def global_zeroed(self, name, type_):
        """A zeroed global of the type `type_` (a binding name, or an expression), a dependency bound under `name`."""
        builder = self.builder
        type_expression = builder.use(type_) if isinstance(type_, str) else type_
        self.definitions.append(
            builder.let(
                name,
                builder.call(
                    self.llvm("allocation_dependency"),
                    builder.record(entry("name", builder.string(name)), entry("type", type_expression)),
                ),
            )
        )

    def exit_handler(self, before, baseline, on_leak):
        """The exit handler `heap_at_exit` (a dependency): the statements `before` (at depth 1), then the verdict:
        `heap_live` other than `baseline` (an i64 expression at depth 1) runs the statements `on_leak`, reports and
        ends the process with 86."""
        dependency_kit = self.dependency_kit
        live = dependency_kit.at(dependency_kit.global_pointer("heap_live"))
        dependency_kit.dependency(
            self.definitions,
            "heap_at_exit",
            [],
            [],
            "type_void",
            *before,
            dependency_kit.if_(
                dependency_kit.not_equal(live, baseline),
                *on_leak,
                dependency_kit.call(
                    "dprintf",
                    dependency_kit.i32(2),
                    dependency_kit.c_string("heap_live_text"),
                    dependency_kit.subtract(live, baseline),
                ),
                dependency_kit.call("_exit", dependency_kit.i32(LEAK_STATUS)),
            ),
        )

    def export(self, name, parameters, type_name, body):
        """The function `name` exported under that symbol, its parameter names, its type the binding `type_name` (a
        module-level function type) and its body (at depth 2)."""
        builder = self.builder
        self.main_definitions.append(
            builder.call(
                builder.lower(self.llvm("export_function")),
                builder.record(
                    entry("module", argument(builder, "module")),
                    entry("name", builder.string(name)),
                    entry(
                        "parameters",
                        builder.list_new(
                            string_type(builder), *[builder.string(parameter_name) for parameter_name in parameters]
                        ),
                    ),
                    entry("type", builder.lower(builder.use(type_name))),
                    entry("body", builder.stage(body)),
                ),
            )
        )

    def counting(self, prefix, count):
        """The counting heap functions (`counting_functions`), exported as `prefix + name`; `count(delta)` is the
        statement (at depth 2) changing the count by the int `delta`."""
        builder = self.builder
        for name, parameters, statements in counting_functions(
            builder, self.export_kit, self.real, count, builder.return_
        ):
            self.export(prefix + name, parameters, self.real(name) + "_function_type", builder.sequence(*statements))

    def module(
        self, triple, data_layout, entry, llc_arguments, compiler, compiler_arguments, c_runtime_libraries, executor
    ):
        """The layer's module over driver.py: the IR through `opt` (the heap functions disabled as library
        functions) and `llc` (`llc_arguments` besides `-O2` and an object output), then linked by `compiler`."""
        passes = [
            ("opt", OPTIMIZER_ARGUMENTS, "app.bc"),
            ("llc", ["-O2", *llc_arguments, "-filetype=obj"], "app.o"),
        ]
        return driver.module(
            self.builder,
            triple,
            data_layout,
            entry,
            passes,
            compiler,
            compiler_arguments,
            c_runtime_libraries,
            executor,
            self.definitions,
            self.main_definitions,
        )
