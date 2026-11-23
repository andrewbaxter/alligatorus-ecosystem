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
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("ll", builder.call(kit.llvm("new"), builder.tuple())))
    tasks.bind_libs(builder, kit, top)
    top.append(builder.let("t_event", builder.field(builder.use("ex"), "event")))
    top.append(builder.let("ev_fn_t", kit.fn_t(["t_event"], "t_void")))
    top.append(builder.let("main_fn_t", kit.fn_t([], "t_i32")))
    top.append(
        builder.let(
            "fails",
            builder.call(
                kit.llvm("alloc_dep"),
                builder.record(entry("name", builder.string("fails")), entry("ty", builder.use("t_i32"))),
            ),
        )
    )
    use = builder.use
    let = builder.let
    io = tasks.Io(builder, kit)

    def fails():
        return kit.at(kit.gptr("fails"))

    def count(condition):
        return kit.if_(builder.not_(condition), kit.set(fails(), kit.add(fails(), builder.number(1))))

    def holding(name, *statements):
        """A body: a buffer of 16 bytes bound as `name`, then `stmts`."""
        return builder.sequence(let(name, io.ex("buf_new", kit.num(16, "t_usize"))), *statements)

    tasks.coro(builder, kit, top, "inner", ["ev"], "ev_fn_t", holding("ib", io.event_wait(use("ev"))), spawned=False)
    middle = holding("mb", builder.call(kit.lof("inner", "call"), use("ev")))
    tasks.coro(builder, kit, top, "middle", ["ev"], "ev_fn_t", middle, spawned=False)
    outer = holding("ob", builder.call(kit.lof("middle", "call"), use("ev")))
    tasks.coro(builder, kit, top, "outer", ["ev"], "ev_fn_t", outer)
    tasks.coro(builder, kit, top, "setter", ["ev"], "ev_fn_t", builder.sequence(io.ex("event_set", use("ev"))))

    body = tasks.main_body(
        builder,
        kit,
        kit.set(fails(), kit.num(0, "t_i32")),
        let("ev", io.ex("event_new", builder.tuple())),
        tasks.spawn(builder, kit, "outer", io.ex("event_clone", use("ev"))),
        count(kit.eq(io.ex("run", builder.tuple()), builder.number(1))),
        let("ev2", io.ex("event_new", builder.tuple())),
        tasks.spawn(builder, kit, "outer", io.ex("event_clone", use("ev2"))),
        tasks.spawn(builder, kit, "setter", io.ex("event_clone", use("ev2"))),
        count(kit.eq(io.ex("run", builder.tuple()), builder.number(0))),
        builder.module_builder.return_to("main", fails()),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    entry("mod", use("ll")),
                    entry("params", builder.tuple()),
                    entry("ty", use("main_fn_t")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), use("ll")))
    return top
