"""platform-wasi.atz: the platform layer of a WASI command (driver.py, WASI preview 1) on wasm32: wasi-libc's `_start`
calls `__main_void` (as clang names a `main(void)`); the wasi-sdk-style driver `wasm32-unknown-wasi-clang` (sysroot
wasi-libc, runtime compiler-rt's wasm32 builtins) compiles and links it, `--no-wasm-opt` (the driver would otherwise
run binaryen's `wasm-opt` over the linked module when it is on PATH, which rewrites the DWARF the line tables are, and
rejects DWARF 5), and wasmtime runs it. The data layout is the triple's (clang's for wasm32-unknown-wasi)."""

from . import driver

DATA_LAYOUT = "e-m:e-p:32:32-p10:8:8-p20:8:8-i64:64-i128:128-n32:64-S128-ni:1:10:20"


def module(e, triple):
    return driver.module(
        e,
        triple,
        DATA_LAYOUT,
        "__main_void",
        [],
        "wasm32-unknown-wasi-clang",
        ["-O2", "--no-wasm-opt"],
        [],
        e.opt_some(e.mb.types_string(), e.s("wasmtime")),
        [],
        [],
    )
