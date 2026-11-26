"""llvm_x86_64.atz: the llvm target's x86_64 extension, what LLVM IR offers on x86_64 only, over the target built for
x86_64 (llvm_ir_22_x86_64.atz). A module using it imports it beside the target; a module built for another triple cannot
(registry.py builds it for x86_64 only), so a use there is an unknown module, not a link error.

- `f80`: x87 `x86_fp80`, stored as x86-64's long double (16 bytes aligned to 16, its 10 value bytes first); its
  constants are spelled `0xK` and the bits (sign, 15 exponent bits, the explicit integer bit, 63 fraction bits), any
  host double held exactly; an f32, f64, i64 or u64 casts to it implicitly (its 64-bit significand holds every i64 and
  u64). Its arithmetic and conversions compile only in a strict function (the target's `internal_strict_function`,
  `export_strict_function`, `function_dependency_strict`): their results depend on the x87 control word the program
  loads.
"""

from .llvm_ir import float_format

FILE = "llvm_x86_64.atz"


def module(builder):
    llvm = builder.use("llvm")
    f80 = float_format(builder, 80, "x86_fp80", 16, 2.0**64, True, ("K", 15, True, 63))
    return [
        builder.let("llvm", builder.import_local("llvm", "llvm_ir_22.atz")),
        builder.return_(builder.record(builder.entry("f80", builder.call(builder.field(llvm, "host_float"), f80)))),
    ]
