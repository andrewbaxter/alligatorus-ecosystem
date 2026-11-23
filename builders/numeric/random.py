"""random-llvm.atz: a deterministic pseudo-random sequence for the llvm target. `r_next(state)` is the state after
`state`, a 32-bit linear congruential step (`state * 1664525 + 1013904223`, wrapping); `r_unit(state)` reads a state
as an f64 in [0, 1) (its top 24 bits over 2^24). The caller keeps the state (any i32 seeds it). Both are dependencies a
module gets on first use.
"""

from ..eco_mb import entry
from ..llvm.kit import Kit

FILE = "random-llvm.atz"
EXPORTS = ["r_next", "r_unit"]
MULTIPLIER = 1664525
INCREMENT = 1013904223


def module(builder):
    k = Kit(builder)
    x = []
    k.bind(x)
    v = builder.use
    k.dep(
        x,
        "r_next",
        ["state"],
        ["t_i32"],
        "t_i32",
        k.ret(k.add(k.mul(v("state"), builder.number(MULTIPLIER)), builder.number(INCREMENT))),
    )
    k.dep(
        x,
        "r_unit",
        ["state"],
        ["t_i32"],
        "t_f64",
        k.ret(k.div(k.m(k.ushr(v("state"), builder.number(8)), "to_float", k.lo("t_f64")), builder.number(16777216))),
    )
    return x + [builder.return_(builder.record(*[entry(n, v(n)) for n in EXPORTS]))]
