"""llvm-config-<arch>.atz: a configuration of the llvm target, the one module llvm-ir-22.atz takes it from (it imports
llvm-config-x86_64.atz); a program for another configuration redirects that import (`config_select`), so the target
and every library compiled under the program see the one configuration. A configuration is constants:

- `triple` and `data_layout`: the module's `target triple` and `target datalayout`.
- `usize` and `isize`: the address-sized integers (`size_t`, `ssize_t`; `ptr_to_int`'s and `int_to_ptr`'s integer
  is `isize`), as the `{bits, signed, min, max}` of their llvm integer types; a pointer takes `usize.bits / 8` bytes,
  aligned to its size.
- `os`: the operating system the program runs on, as Rust's `target_os` names it: `linux`, or `wasi` (WASI preview 1
  through wasi-libc, for a WASI command and a browser module alike): a library whose behavior is the platform's
  (jiff's system time zone) selects it by this.
- `main`: the symbol the C runtime calls as `main` (a public function named `main` is defined under it): `main`
  natively, `__main_void` under WASI's C runtime (wasi-libc's `_start` calls it, as clang names a `main(void)`).
- `cc`: the compiler driver `build` runs on the IR (clang, or wasi-sdk-style `wasm32-unknown-wasi-clang`, whose
  sysroot is wasi-libc and whose runtime is compiler-rt's wasm32 builtins) and `cc_args` its arguments before the
  input (wasm32: `--no-wasm-opt`, the driver would otherwise run binaryen's `wasm-opt` over the linked module when
  it is on PATH, which rewrites the DWARF the line tables are, and rejects DWARF 5), and `executor`: what runs the
  program (none for a native executable or a browser module, wasmtime for a WASI command)."""

from collections import namedtuple

from ..target_mb import int_fields, int_spec

FILE_PREFIX = "llvm-config-"
DEFAULT = "x86_64"

Config = namedtuple("Config", ["triple", "data_layout", "usize", "isize", "os", "main", "cc", "cc_args", "executor"])

CONFIGS = {
    "x86_64": Config(
        "x86_64-unknown-linux-gnu",
        "e-m:e-p270:32:32-p271:32:32-p272:64:64-i64:64-i128:128-f80:128-n8:16:32:64-S128",
        "u64",
        "i64",
        "linux",
        "main",
        "clang",
        [],
        None,
    ),
    "wasm32": Config(
        "wasm32-unknown-wasi",
        "e-m:e-p:32:32-p10:8:8-p20:8:8-i64:64-i128:128-n32:64-S128-ni:1:10:20",
        "u32",
        "i32",
        "wasi",
        "__main_void",
        "wasm32-unknown-wasi-clang",
        ["--no-wasm-opt"],
        "wasmtime",
    ),
    # A browser module (web-llvm.atz builds it): wasi-libc's reactor (no `_start`: the host calls `_initialize`,
    # then the module's exports), which links malloc and memcpy without any WASI import; the function table exported
    # (`__indirect_function_table`: the host calls callbacks through it); aggregate results returned as multiple
    # values (the host ABI of the wat target: an import returning a pair returns two values, not through memory).
    "wasm32-browser": Config(
        "wasm32-unknown-wasi",
        "e-m:e-p:32:32-p10:8:8-p20:8:8-i64:64-i128:128-n32:64-S128-ni:1:10:20",
        "u32",
        "i32",
        "wasi",
        "__main_void",
        "wasm32-unknown-wasi-clang",
        [
            "--no-wasm-opt",
            "-mexec-model=reactor",
            "-Wl,--export-table",
            "-Xclang",
            "-target-abi",
            "-Xclang",
            "experimental-mv",
        ],
        None,
    ),
}


def file_of(arch):
    """The configuration module of `arch` (a `CONFIGS` key)."""
    return FILE_PREFIX + arch + ".atz"


def _int_spec(e, name):
    """The integer type `name` as the `{bits, signed, min, max}` record its llvm type is made from."""
    spec = int_spec(name)
    return e.rec(*int_fields(e, spec, e.int_of(spec.bits)))


def module(e, arch):
    config = CONFIGS[arch]
    executor = (
        e.opt_none(e.mb.types_string())
        if config.executor is None
        else e.opt_some(e.mb.types_string(), e.s(config.executor))
    )
    return [
        e.ret(
            e.rec(
                e.p("triple", e.s(config.triple)),
                e.p("data_layout", e.s(config.data_layout)),
                e.p("usize", _int_spec(e, config.usize)),
                e.p("isize", _int_spec(e, config.isize)),
                e.p("os", e.s(config.os)),
                e.p("main", e.s(config.main)),
                e.p("cc", e.s(config.cc)),
                e.p("cc_args", e.str_list(*[e.s(arg) for arg in config.cc_args])),
                e.p("executor", executor),
            )
        )
    ]


def config_select(e, arch):
    """The statement making the rest of its block (a program's module, its first statement) compile for `arch`: the
    imports evaluated after it, and every import they make, take llvm-config-<arch>.atz for the default
    configuration's module."""
    mb = e.mb

    def spec(arch_):
        return mb.as_(e.source_local(file_of(arch_)), mb.builtin("types", "source_spec"))

    request = e.v("arg")
    return mb.import_override(
        e.seq(
            e.if_only(
                e.call(
                    mb.builtin("source", "same"),
                    e.rec(e.p("a", e.fld(request, "spec")), e.p("b", spec(DEFAULT))),
                ),
                e.ret(
                    e.call(
                        mb.builtin("source", "request"),
                        e.rec(e.p("spec", spec(arch)), e.p("headers", e.fld(request, "headers"))),
                    )
                ),
            ),
            e.ret(request),
        )
    )
