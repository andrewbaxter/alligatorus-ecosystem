"""math-llvm.atz: elementary math for the llvm target, with its exports: libm's (libc-core.atz: every platform's C
runtime has it, a browser's included) `m_sin`, `m_cos`, `m_exp`, `m_log` (f64 -> f64), `m_atan2(y, x)`, `m_pow(x, y)`
and `m_hypot(x, y)` (libm's `sin`, ..., `hypot`: correctly scaled, so it neither overflows nor underflows in between),
and the dependencies `m_clamp(value, low, high)` (libm's `fmax` then `fmin`) and `m_lerp(start, end, fraction)`, which a
module gets on first use."""

from ..eco_mb import entry
from ..llvm.kit import Kit

FILE = "math-llvm.atz"

EXPORTS = [
    "m_sin",
    "m_cos",
    "m_exp",
    "m_log",
    "m_atan2",
    "m_pow",
    "m_clamp",
    "m_lerp",
    "m_hypot",
]

# The exports that are libm's functions, by their libm names.
LIBM = {
    "m_sin": "sin",
    "m_cos": "cos",
    "m_exp": "exp",
    "m_log": "log",
    "m_atan2": "atan2",
    "m_pow": "pow",
    "m_hypot": "hypot",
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
        "m_clamp",
        ["value", "low", "high"],
        ["t_f64", "t_f64", "t_f64"],
        "t_f64",
        kit.return_(
            kit.library_call("libc", "fmin", kit.library_call("libc", "fmax", use("value"), use("low")), use("high"))
        ),
    )
    kit.dependency(
        top,
        "m_lerp",
        ["start", "end", "fraction"],
        ["t_f64", "t_f64", "t_f64"],
        "t_f64",
        kit.return_(kit.add(use("start"), kit.multiply(kit.subtract(use("end"), use("start")), use("fraction")))),
    )
    return top + [builder.return_(builder.record(*[entry(name, use(name)) for name in EXPORTS]))]
