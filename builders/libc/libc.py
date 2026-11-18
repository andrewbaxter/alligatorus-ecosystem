"""libc-2.42.atz: libc/libm externs, the C contract glibc and wasi-libc both implement (built for every triple).
`size_t` is the llvm target's `usize` and `ssize_t` its `isize` (the triple's address-sized integers: u64/i64 on
x86_64, u32/i32 on wasm32). What one libc has beyond it is its own module's (libc-linux.atz: glibc's)."""

from ..llvm.extern import Extern, bind_types, llvm_top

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
    Extern("memset", ["pv", "i32", "usize"], "pv", False),
    Extern("memcpy", ["pv", "pv", "usize"], "pv", False),
    Extern("memmove", ["pv", "pv", "usize"], "pv", False),
    Extern("puts", ["pu8"], "i32", False),
    Extern("getchar", [], "i32", False),
    Extern("putchar", ["i32"], "i32", False),
    Extern("exit", ["i32"], "void", False),
    Extern("atexit", ["pv"], "i32", False),
    Extern("printf", ["pu8"], "i32", True),
    Extern("malloc", ["usize"], "pv", False),
    Extern("calloc", ["usize", "usize"], "pv", False),
    Extern("realloc", ["pv", "usize"], "pv", False),
    Extern("free", ["pv"], "void", False),
    Extern("strlen", ["pu8"], "usize", False),
    Extern("strstr", ["pu8", "pu8"], "pu8", False),
    Extern("strchr", ["pu8", "i32"], "pu8", False),
    Extern("strrchr", ["pu8", "i32"], "pu8", False),
    Extern("strcmp", ["pu8", "pu8"], "i32", False),
    Extern("strncmp", ["pu8", "pu8", "usize"], "i32", False),
    Extern("memcmp", ["pv", "pv", "usize"], "i32", False),
    Extern("snprintf", ["pu8", "usize", "pu8"], "i32", True),
    Extern("getenv", ["pu8"], "pu8", False),
    Extern("atoi", ["pu8"], "i32", False),
    Extern("strtod", ["pu8", "pv"], "f64", False),
    Extern("realpath", ["pu8", "pu8"], "pu8", False),
    Extern("clock_gettime", ["i32", "pv"], "i32", False),
    Extern("readlink", ["pu8", "pu8", "usize"], "isize", False),
    Extern("open", ["pu8", "i32"], "i32", True),
    Extern("read", ["i32", "pv", "usize"], "isize", False),
    Extern("write", ["i32", "pv", "usize"], "isize", False),
    Extern("close", ["i32"], "i32", False),
    Extern("__errno_location", [], "pv", False),
]

MATH_LIB = "m"

NOT_MATH = [
    "memset",
    "memcpy",
    "puts",
    "getchar",
    "putchar",
    "exit",
    "atexit",
    "printf",
    "malloc",
    "calloc",
    "realloc",
    "free",
    "strlen",
    "strstr",
    "strchr",
    "strrchr",
    "strcmp",
    "strncmp",
    "memcmp",
    "snprintf",
    "getenv",
    "atoi",
    "strtod",
    "clock_gettime",
    "readlink",
    "open",
    "read",
    "write",
    "close",
    "__errno_location",
]


def externs_module(e, externs):
    """The module exporting `externs` (pairs of an `Extern` and the libraries it links)."""
    top = []
    top.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
    llvm = llvm_top(e)
    bind_types(e, top, llvm)
    for ex, _ in externs:
        top.append(e.let(ex.name + "_fn_t", ex.fn_type(e, llvm)))
    fields = []
    for ex, libs in externs:
        fields.append(e.p(ex.name, ex.declare(e, llvm("extern_fn"), e.v(ex.name + "_fn_t"), *libs)))
    top.append(e.ret(e.rec(*fields)))
    return top


def module(e):
    return externs_module(e, [(ex, [] if ex.name in NOT_MATH else [MATH_LIB]) for ex in EXTERNS])
