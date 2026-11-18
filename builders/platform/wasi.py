"""platform-wasi.atz: the platform layer of a WASI command (driver.py, WASI preview 1) on wasm32: wasi-libc's `_start`
calls `__main_void` (as clang names a `main(void)`); the wasi-sdk-style driver `wasm32-unknown-wasi-clang` (sysroot
wasi-libc, runtime compiler-rt's wasm32 builtins) compiles and links it, `--no-wasm-opt` (the driver would otherwise
run binaryen's `wasm-opt` over the linked module when it is on PATH, which rewrites the DWARF the line tables are, and
rejects DWARF 5), and wasmtime runs it."""

from . import driver


def module(e):
    return driver.module(
        e,
        "__main_void",
        "wasm32-unknown-wasi-clang",
        ["--no-wasm-opt"],
        e.opt_some(e.mb.types_string(), e.s("wasmtime")),
        [],
        [],
    )
