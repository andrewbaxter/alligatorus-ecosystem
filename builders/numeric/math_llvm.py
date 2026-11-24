"""math-llvm.atz: elementary math for the llvm target, with its exports: libm's (libc-core.atz: every platform's C
runtime has it, a browser's included) `math_sin`, `math_cos`, `math_exp`, `math_log` (f64 -> f64), `math_atan2(y, x)`,
`math_pow(x, y)` and `math_hypot(x, y)` (libm's `sin`, ..., `hypot`: correctly scaled, so it neither overflows nor
underflows in between), and the dependencies `math_clamp(value, low, high)` (libm's `fmax` then `fmin`) and
`math_lerp(start, end, fraction)`, which a module gets on first use."""

from ..source_builder import entry
from ..llvm.kit import Kit

FILE = "math-llvm.atz"

EXPORTS = [
    "math_sin",
    "math_cos",
    "math_exp",
    "math_log",
    "math_atan2",
    "math_pow",
    "math_clamp",
    "math_lerp",
    "math_hypot",
]

# The exports that are libm's functions, by their libm names.
LIBM = {
    "math_sin": "sin",
    "math_cos": "cos",
    "math_exp": "exp",
    "math_log": "log",
    "math_atan2": "atan2",
    "math_pow": "pow",
    "math_hypot": "hypot",
}


def module(builder):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("libc", builder.import_local("libc", "libc-core.atz")))
    for name, libm_name in LIBM.items():
        top.append(builder.let(name, builder.field(builder.use("libc"), libm_name)))
    use = builder.use
    kit.dependency(
        top,
        "math_clamp",
        ["value", "low", "high"],
        ["type_f64", "type_f64", "type_f64"],
        "type_f64",
        kit.return_(
            kit.library_call("libc", "fmin", kit.library_call("libc", "fmax", use("value"), use("low")), use("high"))
        ),
    )
    kit.dependency(
        top,
        "math_lerp",
        ["start", "end", "fraction"],
        ["type_f64", "type_f64", "type_f64"],
        "type_f64",
        kit.return_(kit.add(use("start"), kit.multiply(kit.subtract(use("end"), use("start")), use("fraction")))),
    )
    return top + [builder.return_(builder.record(*[entry(name, use(name)) for name in EXPORTS]))]
