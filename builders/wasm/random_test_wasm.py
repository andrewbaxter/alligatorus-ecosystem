"""random-test-wasm.atz / random-test-llvm.atz: an app printing random-wasm.atz's (random-llvm.atz's) first three
states after the seed 1 (one per line, the text library's `int_text`) and `ok` when each state's `r_unit` lies in
[0, 1): a WASI app on the wat target, a native app on the llvm target (random-test-wasm32.atz runs it as a WASI
command)."""

from ..llvm.kit import Kit as KitLlvm
from ..target_mb import WASM
from . import random_wasm, text_llvm, text_test_llvm, text_wasm
from .kit import Kit as KitWat
from .text_test_wasm import app_start, print_str

SEED = 1
STEPS = 3


def module(e, kind):
    k = KitWat(e) if kind == WASM else KitLlvm(e)
    top = []
    k.bind(top)
    k.text(top, "nl", "\n")
    k.text(top, "ok_s", "ok")
    k.text(top, "bad_s", "bad")
    v = e.v
    if kind == WASM:

        def line(s):
            return e.seq(print_str(e, k, s), print_str(e, k, k.sconst("nl")))

        sconst = k.sconst
        i32 = k.i32
    else:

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
    ifelse = k.ifelse if kind == WASM else k.if_else
    body.append(line(ifelse(k.ne(v("good"), e.n(0)), sconst("ok_s"), sconst("bad_s"))))
    if kind == WASM:
        imports = [
            ("text", text_wasm.FILE, text_wasm.TYPE_EXPORTS + text_wasm.EXPORTS),
            ("random", random_wasm.FILES[kind], random_wasm.EXPORTS),
        ]
        return app_start(e, k, top, imports, body)
    imports = [("text", text_llvm.FILE, text_llvm.TYPE_EXPORTS), ("random", random_wasm.FILES[kind], [])]
    return text_test_llvm.app_main(e, k, top, imports, body)
