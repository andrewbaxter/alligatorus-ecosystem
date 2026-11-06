"""random-test-wasm.atz: a WASI app printing random-wasm.atz's first three states after the seed 1 (one per line,
`int_text`) and `ok` when each state's `r_unit` lies in [0, 1)."""

from . import random_wasm, text_wasm
from .kit import Kit
from .text_test_wasm import app_start, print_str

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
        return e.seq(print_str(e, k, s), print_str(e, k, k.sconst("nl")))

    body = [
        e.let("out", k.call("bytes_new", e.tup())),
        e.let("state", k.i32(SEED)),
        e.let("good", k.i32(1)),
    ]
    for _ in range(STEPS):
        body.append(e.mb.set(v("state"), k.lib("random", "r_next", v("state"))))
        body.append(
            line(k.lib("text", "int_text", k.mut(v("out"), "bytes"), v("state")))
        )
        body.append(e.let("u", k.lib("random", "r_unit", v("state"))))
        body.append(
            k.if_(
                k.or_(k.lt(v("u"), e.n(0.0)), k.ge(v("u"), e.n(1.0))),
                e.mb.set(v("good"), k.i32(0)),
            )
        )
    body.append(
        line(k.ifelse(k.ne(v("good"), e.n(0)), k.sconst("ok_s"), k.sconst("bad_s")))
    )
    return app_start(
        e,
        k,
        top,
        [
            ("text", text_wasm.FILE, text_wasm.TYPE_EXPORTS + text_wasm.EXPORTS),
            ("random", random_wasm.FILE, random_wasm.EXPORTS),
        ],
        body,
    )
