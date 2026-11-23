"""math-test.atz: math-llvm.atz's functions checked on the llvm target (built for Linux and WASI, a
file per triple): editor-math-test.atz's math checks (`m_clamp`, `m_lerp`, `m_hypot` exactly, the libm functions to
about one ulp of Python's values); it prints `ok`, or the index of the first failed check (exit status 1)."""

from ..llvm.kit import Kit
from ..editor.editor_math_test import MATH_CASES
from . import math_llvm, text_llvm
from .text_test_llvm import app_main, line, sconst


def module(builder):
    top = []
    k = Kit(builder)
    k.bind(top)
    k.text(top, "nl", "\n")
    k.text(top, "ok_s", "ok")
    v = builder.use

    def f(x):
        return k.num(x, "t_f64")

    def c(fn, *args):
        return k.lib("math", fn, *args)

    checks = [
        k.eq(c("m_clamp", f(5), f(0), f(2)), builder.number(2)),
        k.eq(c("m_clamp", f(-1), f(0), f(2)), builder.number(0)),
        k.eq(c("m_clamp", f(1.5), f(0), f(2)), builder.number(1.5)),
        k.eq(c("m_lerp", f(2), f(4), f(0.25)), builder.number(2.5)),
        k.eq(c("m_hypot", f(3), f(4)), builder.number(5)),
        *[
            k.le(
                k.lib("libc", "fabs", k.sub(c(fn, *[f(a) for a in args]), builder.number(want))),
                builder.number(abs(want) * 2e-15 + 1e-300),
            )
            for fn, args, want in MATH_CASES
        ],
    ]
    body = [builder.let("out", k.call("bytes_new", builder.tuple()))]
    for i, check in enumerate(checks):
        body.append(
            k.if_(
                k.not_(check),
                line(
                    builder,
                    k,
                    k.lib(
                        "text", "int_text", builder.module_builder.as_(v("out"), k.lo("bytes_mut")), k.num(i, "t_i32")
                    ),
                ),
                builder.module_builder.return_to("main", k.num(1, "t_i32")),
            )
        )
    body.append(line(builder, k, sconst(builder, k, "ok_s")))
    return app_main(
        builder,
        k,
        top,
        [("text", text_llvm.FILE, text_llvm.TYPE_EXPORTS), ("math", math_llvm.FILE, [])],
        body,
    )
