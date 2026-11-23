"""math-llvm.atz: elementary math for the llvm target, with its exports: libm's (libc-core.atz: every
platform's C runtime has it, a browser's included) `m_sin`, `m_cos`, `m_exp`, `m_log` (f64 ->
f64), `m_atan2(y, x)`, `m_pow(x, y)` and `m_hypot(x, y)` (libm's `sin`, ..., `hypot`: correctly scaled, so it
neither overflows nor underflows in between), and the dependencies `m_clamp(x, lo, hi)` (libm's `fmax` then `fmin`)
and `m_lerp(a, b, t)`, which a module gets on first use."""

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
    k = Kit(builder)
    x = []
    k.bind(x)
    x.append(builder.let("libc", builder.import_local("libc", "libc-core.atz")))
    for name, libm in LIBM.items():
        x.append(builder.let(name, builder.field(builder.use("libc"), libm)))
    v = builder.use
    k.dep(
        x,
        "m_clamp",
        ["x", "lo", "hi"],
        ["t_f64", "t_f64", "t_f64"],
        "t_f64",
        k.ret(k.lib("libc", "fmin", k.lib("libc", "fmax", v("x"), v("lo")), v("hi"))),
    )
    k.dep(
        x,
        "m_lerp",
        ["a", "b", "t"],
        ["t_f64", "t_f64", "t_f64"],
        "t_f64",
        k.ret(k.add(v("a"), k.mul(k.sub(v("b"), v("a")), v("t")))),
    )
    return x + [builder.return_(builder.record(*[entry(n, v(n)) for n in EXPORTS]))]
