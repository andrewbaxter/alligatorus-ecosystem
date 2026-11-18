"""random-test-llvm.atz: a native llvm app printing random-llvm.atz's first three states after the seed 1 (one per
line, the text library's `int_text`) and `ok` when each state's `r_unit` lies in [0, 1) (random-test-wasm32.atz runs
it as a WASI command)."""

from ..llvm.kit import Kit
from ..target_mb import LLVM
from . import random_wasm, text_llvm, text_test_llvm

SEED = 1
STEPS = 3


def module(e):
    k = Kit(e)
    top = []
    k.bind(top)
    k.text(top, "nl", "\n")
    k.text(top, "ok_s", "ok")
    k.text(top, "bad_s", "bad")
    v = e.v

    def line(s):
        return text_test_llvm.line(e, k, s)

    def sconst(name):
        return text_test_llvm.sconst(e, k, name)

    def i32(n):
        return k.num(n, "t_i32")

    body = [
        e.let("out", k.call("bytes_new", e.tup())),
        e.let("state", i32(SEED)),
        e.let("good", i32(1)),
    ]
    for _ in range(STEPS):
        body.append(e.mb.set(v("state"), k.lib("random", "r_next", v("state"))))
        body.append(line(k.lib("text", "int_text", e.mb.as_(v("out"), k.lo("bytes_mut")), v("state"))))
        body.append(e.let("u", k.lib("random", "r_unit", v("state"))))
        body.append(k.if_(k.or_(k.lt(v("u"), e.n(0.0)), k.ge(v("u"), e.n(1.0))), e.mb.set(v("good"), i32(0))))
    body.append(line(k.if_else(k.ne(v("good"), e.n(0)), sconst("ok_s"), sconst("bad_s"))))
    imports = [("text", text_llvm.FILE, text_llvm.TYPE_EXPORTS), ("random", random_wasm.FILES[LLVM], [])]
    return text_test_llvm.app_main(e, k, top, imports, body)
