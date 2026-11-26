"""libc_hosted.atz: the hosted C library, the C contract glibc and wasi-libc both implement beyond the core every C
runtime has (libc_core.atz, re-exported here): stdio, files, the environment, clocks, process exit and exit handlers,
errno and strings beyond `strlen` (built for Linux and WASI, registry.py; a browser has no hosted C library). `size_t`
is the llvm target's `usize` and `ssize_t` its `isize` (the architecture's). What one libc has beyond it is its own
module's (libc_linux.atz: glibc's)."""

from ..llvm.extern import Extern
from . import libc_core
from .libc_core import externs_module

EXTERNS = [
    Extern("puts", ["pointer_u8"], "i32", False),
    Extern("getchar", [], "i32", False),
    Extern("putchar", ["i32"], "i32", False),
    Extern("exit", ["i32"], "void", False),
    Extern("atexit", ["pointer_void"], "i32", False),
    Extern("printf", ["pointer_u8"], "i32", True),
    Extern("strstr", ["pointer_u8", "pointer_u8"], "pointer_u8", False),
    Extern("strchr", ["pointer_u8", "i32"], "pointer_u8", False),
    Extern("strrchr", ["pointer_u8", "i32"], "pointer_u8", False),
    Extern("strcmp", ["pointer_u8", "pointer_u8"], "i32", False),
    Extern("strncmp", ["pointer_u8", "pointer_u8", "usize"], "i32", False),
    Extern("snprintf", ["pointer_u8", "usize", "pointer_u8"], "i32", True),
    Extern("getenv", ["pointer_u8"], "pointer_u8", False),
    Extern("atoi", ["pointer_u8"], "i32", False),
    Extern("realpath", ["pointer_u8", "pointer_u8"], "pointer_u8", False),
    Extern("clock_gettime", ["i32", "pointer_void"], "i32", False),
    Extern("readlink", ["pointer_u8", "pointer_u8", "usize"], "isize", False),
    Extern("open", ["pointer_u8", "i32"], "i32", True),
    Extern("read", ["i32", "pointer_void", "usize"], "isize", False),
    Extern("write", ["i32", "pointer_void", "usize"], "isize", False),
    Extern("close", ["i32"], "i32", False),
    Extern("__errno_location", [], "pointer_void", False),
]


def module(builder):
    return [
        builder.let("core", builder.import_local("core", "libc_core.atz")),
        *externs_module(builder, [(extern, []) for extern in EXTERNS], [extern.name for extern in libc_core.EXTERNS]),
    ]
