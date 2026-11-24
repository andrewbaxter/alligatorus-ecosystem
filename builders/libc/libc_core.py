"""libc-core.atz: the core of the C library, what every platform's C runtime provides (built per architecture;
glibc on Linux, wasi-libc on WASI, crt-browser.atz in a browser: upstream dlmalloc and musl, the rest llvm code):
allocation (`malloc`, `calloc`, `realloc`, `free`), memory (`memset`, `memcpy`, `memmove`, `memcmp`), `strlen`,
`strtod` and libm. None of it reaches a host: a portable llvm library takes what it needs of the C library
from here alone (registry.py `LIBS`), and the hosted C library (libc-hosted.atz: stdio, files, the environment, clocks)
re-exports it. The externs name no library: which ones hold the core is the platform's C runtime's
(its platform layer links them: glibc's libm is a library of its own). `size_t` is the llvm target's `usize`
(the architecture's)."""

from ..llvm.extern import Extern, bind_types, llvm_field_accessor

EXTERNS = [
    Extern("sin", ["f64"], "f64", False),
    Extern("exp2", ["f64"], "f64", False),
    Extern("fmod", ["f64", "f64"], "f64", False),
    Extern("sinf", ["f32"], "f32", False),
    Extern("cosf", ["f32"], "f32", False),
    Extern("tanf", ["f32"], "f32", False),
    Extern("expf", ["f32"], "f32", False),
    Extern("exp2f", ["f32"], "f32", False),
    Extern("logf", ["f32"], "f32", False),
    Extern("powf", ["f32", "f32"], "f32", False),
    Extern("sqrtf", ["f32"], "f32", False),
    Extern("floorf", ["f32"], "f32", False),
    Extern("fabsf", ["f32"], "f32", False),
    Extern("fmodf", ["f32", "f32"], "f32", False),
    Extern("pow", ["f64", "f64"], "f64", False),
    Extern("exp", ["f64"], "f64", False),
    Extern("log", ["f64"], "f64", False),
    Extern("cos", ["f64"], "f64", False),
    Extern("tan", ["f64"], "f64", False),
    Extern("sqrt", ["f64"], "f64", False),
    Extern("floor", ["f64"], "f64", False),
    Extern("fabs", ["f64"], "f64", False),
    Extern("ceil", ["f64"], "f64", False),
    Extern("atan2", ["f64", "f64"], "f64", False),
    Extern("hypot", ["f64", "f64"], "f64", False),
    Extern("fmin", ["f64", "f64"], "f64", False),
    Extern("fmax", ["f64", "f64"], "f64", False),
    Extern("memset", ["pointer_void", "i32", "usize"], "pointer_void", False),
    Extern("memcpy", ["pointer_void", "pointer_void", "usize"], "pointer_void", False),
    Extern("memmove", ["pointer_void", "pointer_void", "usize"], "pointer_void", False),
    Extern("malloc", ["usize"], "pointer_void", False),
    Extern("calloc", ["usize", "usize"], "pointer_void", False),
    Extern("realloc", ["pointer_void", "usize"], "pointer_void", False),
    Extern("free", ["pointer_void"], "void", False),
    Extern("strlen", ["pointer_u8"], "usize", False),
    Extern("memcmp", ["pointer_void", "pointer_void", "usize"], "i32", False),
    Extern("strtod", ["pointer_u8", "pointer_void"], "f64", False),
]


def externs_module(builder, externs, reexport=()):
    """The module exporting `externs` (pairs of an `Extern` and the libraries it links) and the fields `reexport` of
    the module bound as `core`."""
    top = []
    top.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    llvm = llvm_field_accessor(builder)
    bind_types(builder, top, llvm)
    for extern, _ in externs:
        top.append(builder.let(extern.name + "_function_type", extern.function_type(builder, llvm)))
    fields = []
    for extern, libraries in externs:
        fields.append(
            builder.entry(
                extern.name,
                extern.declare(
                    builder, llvm("extern_function"), builder.use(extern.name + "_function_type"), *libraries
                ),
            )
        )
    fields += [builder.entry(name, builder.field(builder.use("core"), name)) for name in reexport]
    top.append(builder.return_(builder.record(*fields)))
    return top


def module(builder):
    return externs_module(builder, [(extern, []) for extern in EXTERNS])
