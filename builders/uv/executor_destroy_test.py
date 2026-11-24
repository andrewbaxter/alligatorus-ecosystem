"""executor-uv-destroy-test.atz: an llvm app checking that destroying a task drops what the coroutines it awaits in
place (their `call`) hold. `outer` holds a buffer and awaits `middle` in place, which holds one and awaits `inner` in
place, which holds one and waits on an event: nobody sets it, so `run` returns 1 after destroying the task, which
destroys the three frames, each dropping its buffer. Then the same chain completes (the event set by `setter`): `run`
returns 0, the frames finished, nothing destroyed twice. The exit status is the failed checks; the process heap
check (every block freed at exit) sees anything a destroy missed."""

from ..llvm.kit import Kit
from ..eco_mb import p
from ..root_mode import APP, platform_let, root_mode_finish
from . import tasks


def module(e):
    k = Kit(e)
    top = []
    k.bind(top)
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    tasks.bind_libs(e, k, top)
    top.append(e.let("t_event", e.fld(e.v("ex"), "event")))
    top.append(e.let("t_loop", e.fld(e.v("ex"), "loop")))
    top.append(e.let("ev_fn_t", k.fn_t(["t_loop", "t_event"], "t_void")))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))
    top.append(e.let("fails", e.call(k.llvm("alloc_dep"), e.rec(p("name", e.s("fails")), p("ty", e.v("t_i32"))))))
    v = e.v
    let = e.let
    io = tasks.Io(e, k)

    def fails():
        return k.at(k.gptr("fails"))

    def count(cond):
        return k.if_(e.not_(cond), k.set(fails(), k.add(fails(), e.n(1))))

    def holding(name, *stmts):
        """A body: a buffer of 16 bytes bound as `name`, then `stmts`."""
        return e.seq(let(name, io.ex("buf_new", k.num(16, "t_usize"))), *stmts)

    def move(name):
        return e.call_m0(v(name), "move")

    tasks.coro(e, k, top, "inner", ["l", "ev"], "ev_fn_t", holding("ib", io.event_wait(v("ev"))), spawned=False)
    # (the awaited frames take the loop handle and the event: moved in, the awaiter's own are gone)
    middle = holding("mb", e.call(k.lof("inner", "call"), e.tup(move("l"), move("ev"))))
    tasks.coro(e, k, top, "middle", ["l", "ev"], "ev_fn_t", middle, spawned=False)
    outer = holding("ob", e.call(k.lof("middle", "call"), e.tup(move("l"), move("ev"))))
    tasks.coro(e, k, top, "outer", ["l", "ev"], "ev_fn_t", outer, local=True)
    tasks.coro(e, k, top, "setter", ["l", "ev"], "ev_fn_t", e.seq(io.ex("event_set", v("ev"))), local=True)

    def l0():
        return io.ex("loop_clone", v("l0"))

    body = tasks.main_body(
        e,
        k,
        k.set(fails(), k.num(0, "t_i32")),
        let("g", io.ex("group", k.num(1, "t_i32"))),
        let("l0", io.ex("loop_at", v("g"), k.num(0, "t_i32"))),
        let("ev", io.ex("event_new", e.tup())),
        tasks.spawn(e, k, "outer", v("l0"), l0(), io.ex("event_clone", v("ev"))),
        count(k.eq(io.ex("run", v("g")), e.n(1))),
        let("ev2", io.ex("event_new", e.tup())),
        tasks.spawn(e, k, "outer", v("l0"), l0(), io.ex("event_clone", v("ev2"))),
        tasks.spawn(e, k, "setter", v("l0"), l0(), io.ex("event_clone", v("ev2"))),
        count(k.eq(io.ex("run", v("g")), e.n(0))),
        e.mb.return_to("main", fails()),
    )
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(
                    p("mod", v("ll")),
                    p("params", e.tup()),
                    p("ty", v("main_fn_t")),
                    p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("platform"), v("ll")))
    return top
