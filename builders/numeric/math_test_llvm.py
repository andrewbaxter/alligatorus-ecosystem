"""math-test.atz: math-llvm.atz's functions checked on the llvm target (built for Linux and WASI, a
file per triple): editor-math-test.atz's math checks (`m_clamp`, `m_lerp`, `m_hypot` exactly, the libm functions to
about one ulp of Python's values); it prints `ok`, or the index of the first failed check (exit status 1)."""

from ..llvm.kit import Kit
from ..editor.editor_math_test import MATH_CASES
from . import math_llvm, text_llvm
from .text_test_llvm import app_main, line, string_constant


def module(builder):
    top = []
    kit = Kit(builder)
    kit.bind(top)
    kit.text(top, "newline", "\n")
    kit.text(top, "ok_text", "ok")
    use = builder.use

    def f64_value(value):
        return kit.num(value, "t_f64")

    def math_call(function, *arguments):
        return kit.lib("math", function, *arguments)

    checks = [
        kit.eq(math_call("m_clamp", f64_value(5), f64_value(0), f64_value(2)), builder.number(2)),
        kit.eq(math_call("m_clamp", f64_value(-1), f64_value(0), f64_value(2)), builder.number(0)),
        kit.eq(math_call("m_clamp", f64_value(1.5), f64_value(0), f64_value(2)), builder.number(1.5)),
        kit.eq(math_call("m_lerp", f64_value(2), f64_value(4), f64_value(0.25)), builder.number(2.5)),
        kit.eq(math_call("m_hypot", f64_value(3), f64_value(4)), builder.number(5)),
        *[
            kit.le(
                kit.lib(
                    "libc",
                    "fabs",
                    kit.sub(
                        math_call(function, *[f64_value(argument) for argument in arguments]), builder.number(want)
                    ),
                ),
                builder.number(abs(want) * 2e-15 + 1e-300),
            )
            for function, arguments, want in MATH_CASES
        ],
    ]
    body = [builder.let("out", kit.call("bytes_new", builder.tuple()))]
    for i, check in enumerate(checks):
        body.append(
            kit.if_(
                kit.not_(check),
                line(
                    builder,
                    kit,
                    kit.lib(
                        "text",
                        "int_text",
                        builder.module_builder.as_(use("out"), kit.lo("bytes_mut")),
                        kit.num(i, "t_i32"),
                    ),
                ),
                builder.module_builder.return_to("main", kit.num(1, "t_i32")),
            )
        )
    body.append(line(builder, kit, string_constant(builder, kit, "ok_text")))
    return app_main(
        builder,
        kit,
        top,
        [("text", text_llvm.FILE, text_llvm.TYPE_EXPORTS), ("math", math_llvm.FILE, [])],
        body,
    )
