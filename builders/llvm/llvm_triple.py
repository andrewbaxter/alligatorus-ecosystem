"""llvm-triple-<triple>.atz: the parameters of the llvm target built for a triple, the one module the target's build
for it takes them from (llvm-ir-22.atz, the x86_64 build, imports llvm-triple-x86_64.atz; llvm-ir-22-wasm32.atz
llvm-triple-wasm32.atz; registry.py builds every module importing the target once per triple it is used under,
each importing that triple's target and libraries). They are what LLVM IR itself depends on, constants:

- `triple` and `data_layout`: the module's `target triple` and `target datalayout`.
- `usize` and `isize`: the address-sized integers (`size_t`, `ssize_t`; `ptr_to_int`'s and `int_to_ptr`'s integer
  is `isize`), as the `{bits, signed, min, max}` of their llvm integer types; a pointer takes `usize.bits / 8` bytes,
  aligned to its size.

What the triple offers beyond the target is its extension's (llvm-x86_64.atz, llvm-wasm32.atz); how a program is
linked, entered and run is its platform layer's (registry.py `PLATFORM_FILES`)."""

from collections import namedtuple

from ..registry import TRIPLE_WASM32, TRIPLE_X86_64
from ..target_mb import int_fields, int_spec

FILE_PREFIX = "llvm-triple-"

Triple = namedtuple("Triple", ["triple", "data_layout", "usize", "isize"])

TRIPLES = {
    TRIPLE_X86_64: Triple(
        "x86_64-unknown-linux-gnu",
        "e-m:e-p270:32:32-p271:32:32-p272:64:64-i64:64-i128:128-f80:128-n8:16:32:64-S128",
        "u64",
        "i64",
    ),
    TRIPLE_WASM32: Triple(
        "wasm32-unknown-wasi",
        "e-m:e-p:32:32-p10:8:8-p20:8:8-i64:64-i128:128-n32:64-S128-ni:1:10:20",
        "u32",
        "i32",
    ),
}


def file_of(triple):
    """The parameters module of `triple` (a `TRIPLES` key)."""
    return FILE_PREFIX + triple + ".atz"


def _int_spec(e, name):
    """The integer type `name` as the `{bits, signed, min, max}` record its llvm type is made from."""
    spec = int_spec(name)
    return e.rec(*int_fields(e, spec, e.int_of(spec.bits)))


def module(e, triple):
    params = TRIPLES[triple]
    return [
        e.ret(
            e.rec(
                e.p("triple", e.s(params.triple)),
                e.p("data_layout", e.s(params.data_layout)),
                e.p("usize", _int_spec(e, params.usize)),
                e.p("isize", _int_spec(e, params.isize)),
            )
        )
    ]
