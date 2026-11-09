"""hashmap-test.atz / hashmap-test-wasm.atz: apps exercising map and set (`map-<kind>.atz`, `set-<kind>.atz`)
with i32 keys. The wasm app exits with the number of failed checks; the llvm app prints `pass` or `fail` per check
(19 checks)."""

from .. import target_mb as tm
from ..apps import AppTest

COUNT = 200


def module(e, kind):
    app = AppTest(e, kind)
    check = app.lower()
    app.sibling("map")
    app.sibling("set")
    top = app.top
    lo = app.lo
    top.append(e.let("imap", e.call(e.fld(e.v("map"), "type"), e.tup(e.v("t_i32"), e.v("t_i32")))))
    top.append(e.let("iset", e.call(e.fld(e.v("set"), "type"), e.v("t_i32"))))
    for tname in ["imap", "iset"]:
        for f in ["type", "own", "new"]:
            top.append(e.let(tname + "_" + f, e.fld(e.v(tname), f)))

    def method(v, name, *args):
        return e.call(e.fld(e.v(v), name), args[0] if len(args) == 1 else e.tup(*args))

    return app.finish(
        [
            e.seq(
                e.let("mp", e.call(lo("imap_new"), e.tup())),
                app.counted_loop(
                    "fill",
                    COUNT,
                    method("mp", "put", e.v("i"), e.mb.operator_mul(e.v("i"), e.n(3))),
                ),
                check(e.eq(e.fld(e.v("mp"), "len"), e.n(COUNT))),
                check((method("mp", "has", e.n(150)))),
                check(
                    e.eq(
                        e.match_of(
                            method("mp", "get", e.n(7)),
                            "p",
                            None,
                            e.p("some", tm.ptr_at(e, e.v("p"), e.n(0))),
                            e.p("none", e.mb.as_(e.n(-1), lo("t_i32"))),
                        ),
                        e.n(21),
                    )
                ),
                check(
                    e.eq(
                        e.match_of(
                            method("mp", "get", e.n(500)),
                            "p",
                            None,
                            e.p("some", tm.ptr_at(e, e.v("p"), e.n(0))),
                            e.p("none", e.mb.as_(e.n(-1), lo("t_i32"))),
                        ),
                        e.n(-1),
                    )
                ),
                check(e.not_(method("mp", "has", e.n(500)))),
                check((method("mp", "remove", e.n(100)))),
                check(e.not_(method("mp", "has", e.n(100)))),
                check(e.eq(e.fld(e.v("mp"), "len"), e.n(COUNT - 1))),
                method("mp", "put", e.n(100), e.n(5)),
                check(
                    e.eq(
                        e.match_of(
                            method("mp", "get", e.n(100)),
                            "p",
                            None,
                            e.p("some", tm.ptr_at(e, e.v("p"), e.n(0))),
                            e.p("none", e.mb.as_(e.n(-1), lo("t_i32"))),
                        ),
                        e.n(5),
                    )
                ),
                check(e.eq(e.fld(e.v("mp"), "len"), e.n(COUNT))),
                check(e.not_(method("mp", "remove", e.n(999)))),
                method("mp", "clear", e.tup()),
                check(e.eq(e.fld(e.v("mp"), "len"), e.n(0))),
                check(e.not_(method("mp", "has", e.n(7)))),
                e.let("st", e.call(lo("iset_new"), e.tup())),
                app.counted_loop("fills", 50, method("st", "add", e.v("i"))),
                check(e.eq(e.fld(e.v("st"), "len"), e.n(50))),
                check((method("st", "has", e.n(25)))),
                check((method("st", "remove", e.n(25)))),
                check(e.eq(e.fld(e.v("st"), "len"), e.n(49))),
                check(e.not_(method("st", "has", e.n(25)))),
                method("st", "add", e.n(25)),
                method("st", "add", e.n(25)),
                check(e.eq(e.fld(e.v("st"), "len"), e.n(50))),
            )
        ]
    )
