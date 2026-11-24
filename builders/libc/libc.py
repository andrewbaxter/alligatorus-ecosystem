"""libc-hosted.atz: the hosted C library, the C contract glibc and wasi-libc both implement beyond the core every C
runtime has (libc-core.atz, re-exported here): stdio, files, the environment, clocks, process exit and exit handlers,
errno and strings beyond `strlen` (built for Linux and WASI, registry.py; a browser has no hosted C library). `size_t`
is the llvm target's `usize` and `ssize_t` its `isize` (the architecture's). What one libc has beyond it is its own
module's (libc-linux.atz: glibc's)."""

from ..llvm.extern import Extern
from . import libc_core
from .libc_core import externs_module

EXTERNS = [
    Extern("puts", ["pu8"], "i32", False),
    Extern("getchar", [], "i32", False),
    Extern("putchar", ["i32"], "i32", False),
    Extern("exit", ["i32"], "void", False),
    Extern("atexit", ["pointer_void"], "i32", False),
    Extern("printf", ["pu8"], "i32", True),
    Extern("strstr", ["pu8", "pu8"], "pu8", False),
    Extern("strchr", ["pu8", "i32"], "pu8", False),
    Extern("strrchr", ["pu8", "i32"], "pu8", False),
    Extern("strcmp", ["pu8", "pu8"], "i32", False),
    Extern("strncmp", ["pu8", "pu8", "usize"], "i32", False),
    Extern("snprintf", ["pu8", "usize", "pu8"], "i32", True),
    Extern("getenv", ["pu8"], "pu8", False),
    Extern("atoi", ["pu8"], "i32", False),
    Extern("realpath", ["pu8", "pu8"], "pu8", False),
    Extern("clock_gettime", ["i32", "pointer_void"], "i32", False),
    Extern("readlink", ["pu8", "pu8", "usize"], "isize", False),
    Extern("open", ["pu8", "i32"], "i32", True),
    Extern("read", ["i32", "pointer_void", "usize"], "isize", False),
    Extern("write", ["i32", "pointer_void", "usize"], "isize", False),
    Extern("close", ["i32"], "i32", False),
    Extern("__errno_location", [], "pointer_void", False),
]


def module(builder):
    return [
        builder.let("core", builder.import_local("core", "libc-core.atz")),
        *externs_module(builder, [(extern, []) for extern in EXTERNS], [extern.name for extern in libc_core.EXTERNS]),
    ]
