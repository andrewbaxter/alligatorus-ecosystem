"""executor-uv-destroy-test.atz: an llvm app checking that destroying a task drops what the coroutines it awaits in
place (their `call`) hold. `outer` holds a buffer and awaits `middle` in place, which holds one and awaits `inner` in
place, which holds one and waits on an event: nobody sets it, so `run` returns 1 after destroying the task, which
destroys the three frames, each dropping its buffer. Then the same chain completes (the event set by `setter`): `run`
returns 0, the frames finished, nothing destroyed twice. The exit status is the failed checks; the process heap
check (every block freed at exit) sees anything a destroy missed."""

from ..llvm.kit import Kit
from ..eco_mb import entry
from ..root_mode import APP, platform_let, root_mode_finish
from . import tasks


def module(builder):
    k = Kit(builder)
    top = []
    k.bind(top)
    top.append(builder.let("ll", builder.call(k.llvm("new"), builder.tuple())))
    tasks.bind_libs(builder, k, top)
    top.append(builder.let("t_event", builder.field(builder.use("ex"), "event")))
    top.append(builder.let("ev_fn_t", k.fn_t(["t_event"], "t_void")))
    top.append(builder.let("main_fn_t", k.fn_t([], "t_i32")))
    top.append(
        builder.let(
            "fails",
            builder.call(
                k.llvm("alloc_dep"),
                builder.record(entry("name", builder.string("fails")), entry("ty", builder.use("t_i32"))),
            ),
        )
    )
    v = builder.use
    let = builder.let
    io = tasks.Io(builder, k)

    def fails():
        return k.at(k.gptr("fails"))

    def count(cond):
        return k.if_(builder.not_(cond), k.set(fails(), k.add(fails(), builder.number(1))))

    def holding(name, *stmts):
        """A body: a buffer of 16 bytes bound as `name`, then `stmts`."""
        return builder.sequence(let(name, io.ex("buf_new", k.num(16, "t_usize"))), *stmts)

    tasks.coro(builder, k, top, "inner", ["ev"], "ev_fn_t", holding("ib", io.event_wait(v("ev"))), spawned=False)
    middle = holding("mb", builder.call(k.lof("inner", "call"), v("ev")))
    tasks.coro(builder, k, top, "middle", ["ev"], "ev_fn_t", middle, spawned=False)
    outer = holding("ob", builder.call(k.lof("middle", "call"), v("ev")))
    tasks.coro(builder, k, top, "outer", ["ev"], "ev_fn_t", outer)
    tasks.coro(builder, k, top, "setter", ["ev"], "ev_fn_t", builder.sequence(io.ex("event_set", v("ev"))))

    body = tasks.main_body(
        builder,
        k,
        k.set(fails(), k.num(0, "t_i32")),
        let("ev", io.ex("event_new", builder.tuple())),
        tasks.spawn(builder, k, "outer", io.ex("event_clone", v("ev"))),
        count(k.eq(io.ex("run", builder.tuple()), builder.number(1))),
        let("ev2", io.ex("event_new", builder.tuple())),
        tasks.spawn(builder, k, "outer", io.ex("event_clone", v("ev2"))),
        tasks.spawn(builder, k, "setter", io.ex("event_clone", v("ev2"))),
        count(k.eq(io.ex("run", builder.tuple()), builder.number(0))),
        builder.module_builder.return_to("main", fails()),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    entry("mod", v("ll")),
                    entry("params", builder.tuple()),
                    entry("ty", v("main_fn_t")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), v("ll")))
    return top
