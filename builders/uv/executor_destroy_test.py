"""executor_uv_destroy_test.atz: an llvm app checking that destroying a task drops what the coroutines it awaits in
place (their `call`) hold. `outer` holds a buffer and awaits `middle` in place, which holds one and awaits `inner` in
place, which holds one and waits on an event: nobody sets it, so `run` returns 1 after destroying the task, which
destroys the three frames, each dropping its buffer. Then the same chain completes (the event set by `setter`): `run`
returns 0, the frames finished, nothing destroyed twice. The exit status is the failed checks; the process heap
check (every block freed at exit) sees anything a destroy missed."""

from ..llvm.kit import Kit
from ..source_builder import entry
from ..root_mode import APP, platform_let, root_mode_finish
from . import tasks


def module(builder):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, kit, top)
    top.append(builder.let("type_event", builder.field(builder.use("executor"), "event")))
    top.append(builder.let("type_loop", builder.field(builder.use("executor"), "loop")))
    top.append(builder.let("event_function_type", kit.function_type(["type_loop", "type_event"], "type_void")))
    top.append(builder.let("main_function_type", kit.function_type([], "type_i32")))
    top.append(
        builder.let(
            "fails",
            builder.call(
                kit.llvm("allocation_dependency"),
                builder.record(entry("name", builder.string("fails")), entry("type", builder.use("type_i32"))),
            ),
        )
    )
    use = builder.use
    let = builder.let
    io = tasks.Io(builder, kit)

    def fails():
        return kit.at(kit.global_pointer("fails"))

    def count(condition):
        return kit.if_(builder.not_(condition), kit.set(fails(), kit.add(fails(), builder.number(1))))

    def holding(name, *statements):
        """A body: a buffer of 16 bytes bound as `name`, then `statements`."""
        return builder.sequence(let(name, io.executor_call("buffer_new", kit.number(16, "type_usize"))), *statements)

    def move(name):
        return builder.call_method_no_argument(use(name), "move")

    tasks.coroutine(
        builder,
        kit,
        top,
        "inner",
        ["loop", "event"],
        "event_function_type",
        holding("inner_buffer", io.event_wait(use("event"))),
        spawned=False,
    )
    # (the awaited frames take the loop handle and the event: moved in, the awaiter's own are gone)
    middle = holding(
        "middle_buffer", builder.call(kit.lower_field("inner", "call"), builder.tuple(move("loop"), move("event")))
    )
    tasks.coroutine(builder, kit, top, "middle", ["loop", "event"], "event_function_type", middle, spawned=False)
    outer = holding(
        "outer_buffer", builder.call(kit.lower_field("middle", "call"), builder.tuple(move("loop"), move("event")))
    )
    tasks.coroutine(builder, kit, top, "outer", ["loop", "event"], "event_function_type", outer, local=True)
    tasks.coroutine(
        builder,
        kit,
        top,
        "setter",
        ["loop", "event"],
        "event_function_type",
        builder.sequence(io.executor_call("event_set", use("event"))),
        local=True,
    )

    def loop_zero_clone():
        return io.executor_call("loop_clone", use("loop"))

    body = tasks.main_body(
        builder,
        kit,
        kit.set(fails(), kit.number(0, "type_i32")),
        let("group", io.executor_call("group", kit.number(1, "type_i32"))),
        let("loop", io.executor_call("loop_at", use("group"), kit.number(0, "type_i32"))),
        let("event", io.executor_call("event_new", builder.tuple())),
        tasks.spawn(
            builder, kit, "outer", use("loop"), loop_zero_clone(), io.executor_call("event_clone", use("event"))
        ),
        count(kit.equal(io.executor_call("run", use("group")), builder.number(1))),
        let("event_again", io.executor_call("event_new", builder.tuple())),
        tasks.spawn(
            builder, kit, "outer", use("loop"), loop_zero_clone(), io.executor_call("event_clone", use("event_again"))
        ),
        tasks.spawn(
            builder, kit, "setter", use("loop"), loop_zero_clone(), io.executor_call("event_clone", use("event_again"))
        ),
        count(kit.equal(io.executor_call("run", use("group")), builder.number(0))),
        builder.module_builder.return_to("main", fails()),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    entry("module", use("llvm_module")),
                    entry("parameters", builder.tuple()),
                    entry("type", use("main_function_type")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), use("llvm_module")))
    return top
