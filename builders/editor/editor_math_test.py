"""editor_math_test.atz: a WASI app (llvm, wasm32) checking math_llvm.atz's functions and editor_memory.atz's memory
functions; it prints the index of the first failed check (exit status 1)."""

import math

from ..numeric import math_llvm
from . import wasi_test, editor_memory

# (function, arguments, expected): the libm values, to about one ulp.
MATH_CASES = [
    (function, arguments, getattr(math, python_function)(*arguments))
    for function, python_function, arguments in [
        ("math_exp", "exp", [1.0]),
        ("math_exp", "exp", [-3.25]),
        ("math_exp", "exp", [700.5]),
        ("math_exp", "exp", [-740.0]),
        ("math_log", "log", [10.0]),
        ("math_log", "log", [1e-300]),
        ("math_log", "log", [0.7]),
        ("math_sin", "sin", [0.5]),
        ("math_sin", "sin", [3.0]),
        ("math_sin", "sin", [-100.25]),
        ("math_cos", "cos", [0.5]),
        ("math_cos", "cos", [-2.0]),
        ("math_cos", "cos", [1000.0]),
        ("math_atan2", "atan2", [1.0, 2.0]),
        ("math_atan2", "atan2", [-3.0, -0.5]),
        ("math_atan2", "atan2", [0.3, -1.0]),
        ("math_atan2", "atan2", [5.0, 1.0]),
        ("math_pow", "pow", [2.5, 3.5]),
    ]
]


def module(builder):
    def checks(kit):
        math_binding = "math"

        def math_call(function, *arguments):
            return kit.library_call(math_binding, function, *arguments)

        use = builder.use
        return [
            # an allocation is zeroed, usable and freed
            builder.let("allocation", kit.library_call("memory", "memory_allocate", builder.number(64))),
            kit.check(kit.not_(kit.is_null(use("allocation")))),
            kit.check(kit.equal(kit.at(use("allocation"), 15), builder.number(0))),
            kit.set(kit.at(use("allocation"), 15), builder.number(7)),
            kit.check(kit.equal(kit.at(use("allocation"), 15), builder.number(7))),
            kit.library_call("memory", "memory_free", use("allocation")),
            kit.check(kit.equal(math_call("math_clamp", kit.f64(5), kit.f64(0), kit.f64(2)), builder.number(2))),
            kit.check(kit.equal(math_call("math_lerp", kit.f64(2), kit.f64(4), kit.f64(0.25)), builder.number(2.5))),
            kit.check(kit.equal(math_call("math_hypot", kit.f64(3), kit.f64(4)), builder.number(5))),
            *[
                kit.check(
                    kit.less_equal(
                        kit.fabs(
                            kit.subtract(
                                math_call(function, *[kit.f64(argument) for argument in arguments]),
                                builder.number(want),
                            )
                        ),
                        builder.number(abs(want) * 2e-15 + 1e-300),
                    )
                )
                for function, arguments, want in MATH_CASES
            ],
        ]

    return wasi_test.module(builder, [("math", math_llvm.FILE), ("memory", editor_memory.FILE)], checks)
