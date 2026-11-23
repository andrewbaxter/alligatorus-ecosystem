"""random-test.atz: an llvm app (built for Linux and WASI, a file per triple) printing random-llvm.atz's first
three states after the seed 1 (one per line, the text library's `int_text`) and `ok` when each state's `r_unit` lies
in [0, 1)."""

from ..llvm.kit import Kit
from . import random, text_llvm, text_test_llvm

SEED = 1
STEPS = 3


def module(builder):
    k = Kit(builder)
    top = []
    k.bind(top)
    k.text(top, "nl", "\n")
    k.text(top, "ok_s", "ok")
    k.text(top, "bad_s", "bad")
    v = builder.use

    def line(s):
        return text_test_llvm.line(builder, k, s)

    def sconst(name):
        return text_test_llvm.sconst(builder, k, name)

    def i32(n):
        return k.num(n, "t_i32")

    body = [
        builder.let("out", k.call("bytes_new", builder.tuple())),
        builder.let("state", i32(SEED)),
        builder.let("good", i32(1)),
    ]
    for _ in range(STEPS):
        body.append(builder.module_builder.set(v("state"), k.lib("random", "r_next", v("state"))))
        body.append(
            line(k.lib("text", "int_text", builder.module_builder.as_(v("out"), k.lo("bytes_mut")), v("state")))
        )
        body.append(builder.let("u", k.lib("random", "r_unit", v("state"))))
        body.append(
            k.if_(
                k.or_(k.lt(v("u"), builder.number(0.0)), k.ge(v("u"), builder.number(1.0))),
                builder.module_builder.set(v("good"), i32(0)),
            )
        )
    body.append(line(k.if_else(k.ne(v("good"), builder.number(0)), sconst("ok_s"), sconst("bad_s"))))
    imports = [("text", text_llvm.FILE, text_llvm.TYPE_EXPORTS), ("random", random.FILE, [])]
    return text_test_llvm.app_main(builder, k, top, imports, body)
