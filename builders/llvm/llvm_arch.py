"""llvm_arch.atz: the architecture the llvm target is built for, the one module each build of the target takes it
from (registry.py builds both once per architecture: llvm_ir_22_x86_64.atz imports llvm_arch_x86_64.atz,
llvm_ir_22_wasm32.atz llvm_arch_wasm32.atz). It holds what libraries compute from, constants:

- `usize` and `isize`: the address-sized integers (`size_t`, `ssize_t`; `pointer_to_integer`'s and
  `integer_to_pointer`'s integer is `isize`), as the `{bits, signed, min, max}` of their llvm integer types; a pointer
  takes `usize.bits / 8` bytes, aligned to its size.

The target triple and the data layout are no architecture's but the triple's (x86_64's layout is ELF's, its `m:e`
mangling): a platform layer names both in the IR it builds (registry.py `PLATFORMS`).
What the architecture offers beyond the target is its extension's (llvm_x86_64.atz, llvm_wasm32.atz)."""

from collections import namedtuple

from ..registry import ARCH_WASM32, ARCH_X86_64
from ..target_builder import int_fields, int_spec

FILE = "llvm_arch.atz"

Architecture = namedtuple("Arch", ["usize", "isize"])

ARCHITECTURES = {
    ARCH_X86_64: Architecture("u64", "i64"),
    ARCH_WASM32: Architecture("u32", "i32"),
}


def _int_spec(builder, name):
    """The integer type `name` as the `{bits, signed, min, max}` record its llvm type is made from."""
    spec = int_spec(name)
    return builder.record(*int_fields(builder, spec, builder.int_of(spec.bits)))


def module(builder):
    architecture = ARCHITECTURES[builder.architecture]
    return [
        builder.return_(
            builder.record(
                builder.entry("usize", _int_spec(builder, architecture.usize)),
                builder.entry("isize", _int_spec(builder, architecture.isize)),
            )
        )
    ]
