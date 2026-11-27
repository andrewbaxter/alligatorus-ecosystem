"""math_test.atz: math_llvm.atz's functions checked on the llvm target (built for Linux and WASI, a
file per triple): editor_math_test.atz's math checks (`math_clamp`, `math_lerp`, `math_hypot` exactly, the libm
functions to about one ulp of Python's values); it prints `ok`, or the index of the first failed check (exit status
1)."""

from ..llvm.kit import Kit
from ..editor.editor_math_test import MATH_CASES
from . import math_llvm, text_llvm
from .text_test_llvm import app_main, print_line, print_line_definitions, string_constant


def module(builder):
    top = []
    kit = Kit(builder)
    kit.bind(top)
    kit.text(top, "newline", "\n")
    kit.text(top, "ok_text", "ok")
    use = builder.use

    def f64_value(value):
        return kit.number(value, "type_f64")

    def math_call(function, *arguments):
        return kit.library_call("math", function, *arguments)

    checks = [
        kit.equal(math_call("math_clamp", f64_value(5), f64_value(0), f64_value(2)), builder.number(2)),
        kit.equal(math_call("math_clamp", f64_value(-1), f64_value(0), f64_value(2)), builder.number(0)),
        kit.equal(math_call("math_clamp", f64_value(1.5), f64_value(0), f64_value(2)), builder.number(1.5)),
        kit.equal(math_call("math_lerp", f64_value(2), f64_value(4), f64_value(0.25)), builder.number(2.5)),
        kit.equal(math_call("math_hypot", f64_value(3), f64_value(4)), builder.number(5)),
        *[
            kit.less_equal(
                kit.library_call(
                    "libc",
                    "fabs",
                    kit.subtract(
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
                print_line(
                    builder,
                    kit,
                    kit.library_call(
                        "text",
                        "int_text",
                        builder.module_builder.as_(use("out"), kit.lower_use("bytes_mut")),
                        kit.number(i, "type_i32"),
                    ),
                ),
                builder.module_builder.return_to("main", kit.number(1, "type_i32")),
            )
        )
    body.append(print_line(builder, kit, string_constant(builder, kit, "ok_text")))
    return app_main(
        builder,
        kit,
        top,
        [("text", text_llvm.FILE, text_llvm.TYPE_EXPORTS), ("math", math_llvm.FILE, [])],
        body,
        print_line_definitions(builder, kit),
    )
