"""platform-linux.atz: the platform layer of a Linux command (driver.py) on x86_64: glibc's C runtime calls `main`;
clang compiles and links it into a native executable, which runs itself."""

from . import driver


def module(e):
    return driver.module(e, "main", "clang", [], e.opt_none(e.mb.types_string()), [], [])
