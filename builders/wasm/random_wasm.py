"""random-wasm.atz / random-llvm.atz: a deterministic pseudo-random sequence, one module per target from this builder
(the wat target, or the llvm target). `r_next(state)` is the state after `state`, a 32-bit linear congruential step
(`state * 1664525 + 1013904223`, wrapping); `r_unit(state)` reads a state as an f64 in [0, 1) (its top 24 bits over
2^24). The caller keeps the state (any i32 seeds it). Both are dependencies a module gets on first use.
"""

from ..eco_mb import p
from ..llvm.kit import Kit as KitLlvm
from ..target_mb import LLVM, WASM
from .kit import Kit as KitWat

FILES = {WASM: "random-wasm.atz", LLVM: "random-llvm.atz"}
FILE = FILES[WASM]
EXPORTS = ["r_next", "r_unit"]
MULTIPLIER = 1664525
INCREMENT = 1013904223


def module(e, kind):
    k = KitWat(e) if kind == WASM else KitLlvm(e)
    x = []
    k.bind(x)
    v = e.v
    k.dep(x, "r_next", ["state"], ["t_i32"], "t_i32", k.ret(k.add(k.mul(v("state"), e.n(MULTIPLIER)), e.n(INCREMENT))))
    k.dep(
        x,
        "r_unit",
        ["state"],
        ["t_i32"],
        "t_f64",
        k.ret(k.div(k.m(k.ushr(v("state"), e.n(8)), "to_float", k.lo("t_f64")), e.n(16777216))),
    )
    return x + [e.ret(e.rec(*[p(n, v(n)) for n in EXPORTS]))]
