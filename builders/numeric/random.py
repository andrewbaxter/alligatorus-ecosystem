"""random-llvm.atz: a deterministic pseudo-random sequence for the llvm target. `random_next(state)` is the state after
`state`, a 32-bit linear congruential step (`state * 1664525 + 1013904223`, wrapping); `random_unit(state)` reads a
state as an f64 in [0, 1) (its top 24 bits over 2^24). The caller keeps the state (any i32 seeds it). Both are
dependencies a module gets on first use.
"""

from ..source_builder import entry
from ..llvm.kit import Kit

FILE = "random-llvm.atz"
EXPORTS = ["random_next", "random_unit"]
MULTIPLIER = 1664525
INCREMENT = 1013904223


def module(builder):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    use = builder.use
    kit.dependency(
        top,
        "random_next",
        ["state"],
        ["type_i32"],
        "type_i32",
        kit.return_(kit.add(kit.multiply(use("state"), builder.number(MULTIPLIER)), builder.number(INCREMENT))),
    )
    kit.dependency(
        top,
        "random_unit",
        ["state"],
        ["type_i32"],
        "type_f64",
        kit.return_(
            kit.divide(
                kit.call_method(
                    kit.shift_right_unsigned(use("state"), builder.number(8)), "to_float", kit.lower_use("type_f64")
                ),
                builder.number(16777216),
            )
        ),
    )
    return top + [builder.return_(builder.record(*[entry(name, use(name)) for name in EXPORTS]))]
