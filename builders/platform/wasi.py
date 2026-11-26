"""platform_wasi.atz: the platform layer of a WASI command (driver.py, WASI preview 1) on wasm32: wasi-libc's `_start`
calls `__main_void` (as clang names a `main(void)`); the wasi-sdk-style driver `wasm32-unknown-wasi-clang` (sysroot
wasi-libc, runtime compiler-rt's wasm32 builtins) compiles and links it (`LINK_ARGS`, platform_wasi_heap_check.atz's
too), and wasmtime runs it. The data layout is the triple's (clang's for wasm32-unknown-wasi).

The shipped module carries no DWARF: the link strips it (`wasm-ld --strip-debug`; the name section stays, so a
wasmtime trap's backtrace names the functions). The IR's debug info is the compile's (the `-ir` tests check it on the
object: tests/tools/ir_lines.sh), and nothing reads it from a WASI module: a WASI app has no source map (the browser's
source_map_wasm.atz is the only reader of a module's line table, and it builds its map from the linked module and strips
it there). The driver is told `--no-wasm-opt`: it would otherwise run binaryen's `wasm-opt` over the linked module
when it is on PATH, a second optimizer whose output would depend on the environment; the module is what the link
made."""

from . import driver

DATA_LAYOUT = "e-m:e-p:32:32-p10:8:8-p20:8:8-i64:64-i128:128-n32:64-S128-ni:1:10:20"
# The driver's link arguments (the module's doc): no post-link wasm-opt, the DWARF stripped.
LINK_ARGS = ["--no-wasm-opt", "-Wl,--strip-debug"]


def module(builder, triple):
    return driver.module(
        builder,
        triple,
        DATA_LAYOUT,
        "__main_void",
        [],
        "wasm32-unknown-wasi-clang",
        ["-O2", *LINK_ARGS],
        [],
        builder.option_some(builder.module_builder.types_string(), builder.string("wasmtime")),
        [],
        [],
    )
