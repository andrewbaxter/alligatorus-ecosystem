"""platform_linux.atz: the platform layer of a Linux command (driver.py) on x86_64: glibc's C runtime calls `main`;
clang compiles and links it into a native executable, which runs itself; glibc keeps libm, the C core's math, in a
library of its own (`m`). The data layout is the triple's (ELF's symbol mangling, `m:e`)."""

from . import driver

DATA_LAYOUT = "e-m:e-p270:32:32-p271:32:32-p272:64:64-i64:64-i128:128-f80:128-n8:16:32:64-S128"


def module(builder, triple):
    return driver.module(
        builder,
        triple,
        DATA_LAYOUT,
        "main",
        [],
        "clang",
        ["-O2"],
        ["m"],
        builder.option_none(builder.module_builder.types_string()),
        [],
        [],
    )
