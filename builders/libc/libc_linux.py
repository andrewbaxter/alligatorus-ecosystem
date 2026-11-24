"""libc_linux.atz: what glibc has beyond the C contract of libc_hosted.atz (wasi-libc has none of it: WASI has no
signals and no pipes), for x86_64 Linux programs: `signal`, `raise`, `pipe`."""

from ..llvm.extern import Extern
from .libc_core import externs_module

EXTERNS = [
    Extern("signal", ["i32", "pointer_void"], "pointer_void", False),
    Extern("raise", ["i32"], "i32", False),
    Extern("pipe", ["pointer_void"], "i32", False),
    Extern("fcntl", ["i32", "i32"], "i32", True),
]


def module(builder):
    return externs_module(builder, [(extern, []) for extern in EXTERNS])
