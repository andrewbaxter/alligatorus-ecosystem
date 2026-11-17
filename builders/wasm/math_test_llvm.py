"""math-test-llvm.atz: math-llvm.atz's functions checked on the llvm target (native; math-test-wasm32.atz runs it as
a WASI command): editor-math-test.atz's math checks (`m_clamp`, `m_lerp`, `m_hypot` exactly, the libm functions to
about one ulp of Python's values); it prints `ok`, or the index of the first failed check (exit status 1)."""

from ..llvm.kit import Kit
from ..editor.editor_math_test import MATH_CASES
from . import math_llvm, text_llvm
from .text_test_llvm import app_main, line, sconst


def module(e):
    top = []
    k = Kit(e)
    k.bind(top)
    k.text(top, "nl", "\n")
    k.text(top, "ok_s", "ok")
    v = e.v

    def f(x):
        return k.num(x, "t_f64")

    def c(fn, *args):
        return k.lib("math", fn, *args)

    checks = [
        k.eq(c("m_clamp", f(5), f(0), f(2)), e.n(2)),
        k.eq(c("m_clamp", f(-1), f(0), f(2)), e.n(0)),
        k.eq(c("m_clamp", f(1.5), f(0), f(2)), e.n(1.5)),
        k.eq(c("m_lerp", f(2), f(4), f(0.25)), e.n(2.5)),
        k.eq(c("m_hypot", f(3), f(4)), e.n(5)),
        *[
            k.le(k.lib("libc", "fabs", k.sub(c(fn, *[f(a) for a in args]), e.n(want))), e.n(abs(want) * 2e-15 + 1e-300))
            for fn, args, want in MATH_CASES
        ],
    ]
    body = [e.let("out", k.call("bytes_new", e.tup()))]
    for i, check in enumerate(checks):
        body.append(
            k.if_(
                k.not_(check),
                line(e, k, k.lib("text", "int_text", e.mb.as_(v("out"), k.lo("bytes_mut")), k.num(i, "t_i32"))),
                k.lib("libc", "exit", k.num(1, "t_i32")),
            )
        )
    body.append(line(e, k, sconst(e, k, "ok_s")))
    return app_main(
        e,
        k,
        top,
        [("text", text_llvm.FILE, text_llvm.TYPE_EXPORTS), ("math", math_llvm.FILE, [])],
        body,
    )
