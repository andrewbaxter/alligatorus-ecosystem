"""postgres-uv-test.atz: an llvm app checking postgres-uv.atz against a server (tests/postgres/postgres-test.sh makes
one, as for postgres-test.atz): postgres-test.atz's checks (client_test.py `checks`), each library call awaited from
one coroutine task (`checks`, over its loop handle) on the executor; `main` makes a group of one loop, spawns it there
and runs the group (dropping the group tears the executor down). The app exits
with the number of failed checks (each printed `fail N`) plus the tasks `run` left."""

import itertools

from ..eco_mb import p
from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish
from ..uv import tasks
from . import client_test, client_uv

FILE = "postgres-uv-test.atz"


class Awaiting:
    """The checks' harness over postgres-uv.atz: a library call is the coroutine's `call`, awaited in place; text
    arguments are owned byte vecs of their constants bound first (the call borrows them), in a block yielding the
    call's result."""

    def __init__(self, e, k, io):
        self.e = e
        self.k = k
        self.io = io
        self.lo = k.lo
        self.calls = itertools.count()
        self.checks = itertools.count()

    def pg(self, name):
        return self.e.lower(self.e.fld(self.e.v("pg"), name))

    def loop(self):
        return self.k.lof("llvm", "loop")

    def check(self, cond):
        """A check (its index N from 0) printing `fail N` and counting in the global `fails` when `cond` fails."""
        k = self.k
        return k.if_(
            self.e.not_(cond),
            k.lib("c", "printf", k.cstr("s_fail"), k.num(next(self.checks), "t_i32")),
            k.set(k.at(k.gptr("fails")), k.add(k.at(k.gptr("fails")), self.e.n(1))),
        )

    def call(self, name, *args):
        e = self.e
        n = next(self.calls)
        lets = []
        # a connection is made on the task's loop (`l`, the coroutine's parameter)
        real = [e.v("l")] if name == "connect" else []
        for j, a in enumerate(args):
            if isinstance(a, client_test.Text):
                b = f"__t{n}_{j}"
                lets.append(e.let(b, self.io.text_buf(a.name)))
                real.append(e.v(b))
            else:
                real.append(a)
        awaited = e.call(e.lower(e.fld(e.v("pg"), name, "call")), real[0] if len(real) == 1 else e.tup(*real))
        if not lets:
            return awaited
        label = f"__c{n}"
        return e.mb.labeled(label, e.seq(*lets, e.mb.return_to(label, awaited)))


def module(e):
    k = Kit(e)
    v = e.v
    top = []
    k.bind(top)
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    tasks.bind_libs(e, k, top)
    for name, text in client_test.TEXTS:
        k.text(top, name, text)
    k.text(top, "s_fail", "fail %d\n")
    k.global_(top, "fails", "t_i32")
    client_test.pg_let(e, top, client_uv.FILE)
    top.append(e.let("t_loop", e.fld(e.v("ex"), "loop")))
    top.append(e.let("checks_fn_t", k.fn_t(["t_loop"], "t_void")))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))
    io = tasks.Io(e, k)
    tasks.coro(e, k, top, "checks", ["l"], "checks_fn_t", e.seq(*client_test.checks(e, Awaiting(e, k, io))))
    body = tasks.main_body(
        e,
        k,
        k.set(k.at(k.gptr("fails")), k.num(0, "t_i32")),
        e.let("g", io.ex("group", k.num(1, "t_i32"))),
        e.let("l0", io.ex("loop_at", v("g"), k.num(0, "t_i32"))),
        tasks.spawn(e, k, "checks", v("l0"), io.ex("loop_clone", v("l0"))),
        e.let("left", io.ex("run", v("g"))),
        e.mb.return_to("main", k.add(e.v("left"), k.at(k.gptr("fails")))),
    )
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(p("mod", e.v("ll")), p("params", e.tup()), p("ty", e.v("main_fn_t")), p("body", e.stage(body))),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))
    return top
