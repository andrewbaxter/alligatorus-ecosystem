"""executor_uv_threads_test.atz (and the failing variants): an llvm app checking executor_uv.atz's threaded form. A
group of four loops; four `worker` tasks, one per loop (`executor.task` onto each loop's handle), each sending its loop
index through a channel of i32 whose receiver a `main_task` on loop 0 holds (it prints the sum of the four, `sum
6`); four `square` coroutines spawned one per loop with `spawn_join`, their results received through their join
receivers (`squares 14`); a
counter behind a mutex (mutex_uv.atz) shared through an atomic shared pointer (shared_atomic_llvm.atz) that four
`bumper` tasks, one per loop, each lock and add one to a thousand times, and a second counter in a static slot
(static_llvm.atz: a mutex nobody passes around, reached through the slot's handle) they raise the same way, each
sending a done signal through a second channel; `main_task` then locks and prints both counts (`count 4000`, `static
4000`), and sends on a sender whose receiver it has dropped (`late -125`: `uv.e_canceled`); `main` takes the static's
mutex out at the end so it drops. The exit status is what `run` returns.

The ERROR variants must each fail to compile: `task` handed a record holding a raw pointer (`raw`: it may alias
anything), a shared (non-atomic) record (`shared`), a mutable borrow of a local (`borrow`), a byte slice (`slice`: a
view of memory, refused like a pointer); a channel of a record holding a raw pointer (`channel_raw`); an atomic shared
pointer over a mutex of a record holding a raw pointer (`arc_raw`: the mutex is no more sendable than its element) and
over a channel sender (`arc_sender`: sendable, not shareable); `spawn_join` over a coroutine that throws
(`join_throws`), over one returning nothing (`join_void`) and over one returning a record holding a raw pointer
(`join_raw`: the result crosses to the receiver's thread); `task` handed one of the executor's own owned values, a
stream (`task_stream`: of one loop's thread, declared `send` by nothing); a mutex guard held across an awaited sleep
(`guard`:
refused at the suspension) and one that is a temporary of the suspending statement (`guard_temporary`: a locked count
and an awaited sleep as the arguments of one call); a static of a record holding a raw pointer (`static`: not
shareable).
"""

from ..llvm.kit import Kit
from ..source_builder import entry
from ..root_mode import APP, platform_let, root_mode_finish
from ..target_builder import convert
from . import tasks

LOOPS = 4
BUMPS = 1000
# libuv's UV_ECANCELED: what a send yields once the receiver is gone
ERROR_CANCELED = -125
ERRORS = [
    "raw",
    "shared",
    "borrow",
    "slice",
    "channel_raw",
    "arc_raw",
    "arc_sender",
    "join_throws",
    "join_void",
    "join_raw",
    "task_stream",
    "guard",
    "guard_temporary",
    "static",
]


def expected():
    return "sum %d\nsquares %d\ncount %d\nstatic %d\nlate %d\n" % (
        sum(range(LOOPS)),
        sum(i * i for i in range(LOOPS)),
        LOOPS * BUMPS,
        LOOPS * BUMPS,
        ERROR_CANCELED,
    )


def module(builder, mode=APP):
    error = mode[len("error_") :] if mode.startswith("error_") else None
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, kit, top)
    top.append(builder.let("mutex_module", builder.import_local("mutex", "mutex_uv.atz")))
    top.append(builder.let("shared_atomic_module", builder.import_local("shared_atomic", "shared_atomic_llvm.atz")))
    top.append(builder.let("static_module", builder.import_local("static", "static_llvm.atz")))
    use = builder.use
    let = builder.let

    def i32(value):
        return kit.number(value, "type_i32")

    def executor_field(name):
        return builder.field(builder.use("executor"), name)

    def get(value):
        return builder.call(builder.field(value, "get"), builder.tuple())

    def move(value):
        return builder.call(builder.field(value, "move"), builder.tuple())

    def printf(*arguments):
        return builder.call(kit.lower_field("libc", "printf"), builder.tuple(*arguments))

    def receive(channel, receiver):
        """Awaits a receive on the receiver binding `receiver` of the channel record `channel` (the body's loop `loop`):
        the received option."""
        return builder.call(
            builder.call(
                kit.lower_field("llvm", "await_function"),
                builder.record(
                    entry("resume", kit.lower_field(channel, "receive_ready")),
                    entry("result", kit.lower_field(channel, "receive_take")),
                ),
            ),
            builder.call(kit.lower_field(channel, "receive"), builder.tuple(use("loop"), use(receiver))),
        )

    def received(option, none):
        """The value of the received option `option`, `none` when the channel closed."""
        return builder.match_of(option, "__received", None, entry("some", use("__received")), entry("none", none))

    def loop_handle(i):
        """A fresh handle of loop `i` of the group `group` (in the staged main body)."""
        return kit.library_call("executor", "loop_at", use("group"), i32(i))

    # the channels: loop indices, done signals; the counter behind a mutex, shared atomically
    for name, element in [("index_channel", "type_i32"), ("done", "type_i32")]:
        top.append(builder.let(name, builder.call(executor_field("channel"), builder.use(element))))
        for field_name in ["sender", "receiver", "send"]:
            top.append(builder.let(name + "_" + field_name, builder.field(builder.use(name), field_name)))
    top.append(
        builder.let("mutex", builder.call(builder.field(builder.use("mutex_module"), "type"), builder.use("type_i32")))
    )
    top.append(builder.let("mutex_type", builder.field(builder.use("mutex"), "type")))
    top.append(
        builder.let(
            "arc_mutex",
            builder.call(builder.field(builder.use("shared_atomic_module"), "type"), builder.use("mutex_type")),
        )
    )
    top.append(builder.let("arc_mutex_type", builder.field(builder.use("arc_mutex"), "type")))
    # a second counter in a static slot: a mutex nobody passes around
    top.append(
        builder.let(
            "static_counter",
            builder.call(builder.field(builder.use("static_module"), "type"), builder.use("mutex_type")),
        )
    )
    top.append(builder.let("type_loop", builder.field(builder.use("executor"), "loop")))
    main_parameters = ["loop", "receiver", "done_receiver", "counter"] + ["join_%d" % i for i in range(LOOPS)]
    top.append(
        builder.let(
            "worker_function_type", kit.function_type(["type_loop", "index_channel_sender", "type_i32"], "type_void")
        )
    )
    top.append(builder.let("square_function_type", kit.function_type(["type_loop", "type_i32"], "type_i32")))
    top.append(
        builder.let(
            "bumper_function_type", kit.function_type(["type_loop", "arc_mutex_type", "done_sender"], "type_void")
        )
    )
    top.append(builder.let("main_function_type", kit.function_type([], "type_i32")))
    for name, text in [
        ("string_sum", "sum %d\n"),
        ("string_squares", "squares %d\n"),
        ("string_count", "count %d\n"),
        ("string_static", "static %d\n"),
        ("string_late", "late %d\n"),
    ]:
        kit.text(top, name, text)

    # worker(l, sender, index): sends its index; the sender drops with the frame
    tasks.coroutine(
        builder,
        kit,
        top,
        "worker",
        ["loop", "sender", "index"],
        "worker_function_type",
        builder.sequence(let("__send_status", kit.call("index_channel_send", use("sender"), use("index")))),
    )
    # square(l, index): a result, delivered through its join receiver
    tasks.coroutine(
        builder,
        kit,
        top,
        "square",
        ["loop", "index"],
        "square_function_type",
        builder.sequence(builder.return_(kit.multiply(use("index"), use("index")))),
        spawned=False,
    )
    top.append(builder.let("square_join", builder.call(executor_field("spawn_join"), builder.use("square"))))
    top.append(builder.let("square_join_spawn", builder.field(builder.use("square_join"), "spawn")))
    top.append(builder.let("square_join_channel", builder.field(builder.use("square_join"), "channel")))
    top.append(builder.let("square_join_receiver", builder.field(builder.use("square_join_channel"), "receiver")))
    top.append(
        builder.let(
            "square_frame_pointer_type",
            builder.call(kit.llvm("pointer"), builder.field(builder.use("square"), "frame_type")),
        )
    )
    # bumper(l, counter, sender): BUMPS times, the shared counter and the static one each locked and raised; then the
    # done signal
    bumper = builder.sequence(
        let("static_handle", builder.call(kit.lower_field("static_counter", "at"), builder.tuple())),
        kit.for_(
            "bump",
            0,
            i32(BUMPS),
            "bumps",
            builder.sequence(
                let("guard", builder.call(kit.lower_field("mutex", "lock"), get(use("counter")))),
                kit.set(get(use("guard")), kit.add(get(use("guard")), builder.number(1))),
            ),
            builder.sequence(
                let("static_guard", builder.call(kit.lower_field("mutex", "lock"), get(use("static_handle")))),
                kit.set(get(use("static_guard")), kit.add(get(use("static_guard")), builder.number(1))),
            ),
        ),
        let("__send_status", kit.call("done_send", use("sender"), i32(1))),
    )
    tasks.coroutine(builder, kit, top, "bumper", ["loop", "counter", "sender"], "bumper_function_type", bumper)
    # main_task: the four indices summed, the four squares summed, the four done signals, then the count
    top.append(
        builder.let(
            "main_task_function_type",
            kit.function_type(
                ["type_loop", "index_channel_receiver", "done_receiver", "arc_mutex_type"]
                + ["square_join_receiver"] * LOOPS,
                "type_void",
            ),
        )
    )
    main_task = builder.sequence(
        let("sum", i32(0)),
        kit.for_(
            "i",
            0,
            i32(LOOPS),
            "receives",
            kit.set(use("sum"), kit.add(use("sum"), received(receive("index_channel", "receiver"), i32(0)))),
        ),
        printf(kit.c_string("string_sum"), use("sum")),
        let("squares", i32(0)),
        *[
            kit.set(
                use("squares"), kit.add(use("squares"), received(receive("square_join_channel", "join_%d" % i), i32(0)))
            )
            for i in range(LOOPS)
        ],
        printf(kit.c_string("string_squares"), use("squares")),
        kit.for_("i", 0, i32(LOOPS), "dones", let("__done", received(receive("done", "done_receiver"), i32(0)))),
        builder.sequence(
            let("guard", builder.call(kit.lower_field("mutex", "lock"), get(use("counter")))),
            printf(kit.c_string("string_count"), get(use("guard"))),
        ),
        let("static_handle", builder.call(kit.lower_field("static_counter", "at"), builder.tuple())),
        builder.sequence(
            let("static_guard", builder.call(kit.lower_field("mutex", "lock"), get(use("static_handle")))),
            printf(kit.c_string("string_static"), get(use("static_guard"))),
        ),
        # a sender outliving its receiver: the send is refused with e_canceled (the element dropped)
        let("late_sender", builder.call(kit.lower_field("index_channel", "sender_of"), use("receiver"))),
        builder.sequence(let("__receiver_gone", move(use("receiver")))),
        printf(kit.c_string("string_late"), kit.call("index_channel_send", use("late_sender"), i32(9))),
    )
    tasks.coroutine(builder, kit, top, "main_task", main_parameters, "main_task_function_type", main_task)

    spawns = [
        let("group", kit.library_call("executor", "group", i32(LOOPS))),
        *[let("loop_%d" % i, loop_handle(i)) for i in range(LOOPS)],
        let("receiver", builder.call(kit.lower_field("index_channel", "new"), builder.tuple())),
        let("done_receiver", builder.call(kit.lower_field("done", "new"), builder.tuple())),
        let(
            "counter",
            builder.call(kit.lower_field("arc_mutex", "new"), builder.call(kit.lower_field("mutex", "new"), i32(0))),
        ),
        # the static counter, filled before the threads start and taken out (dropped) once they are done
        builder.call(kit.lower_field("static_counter", "init"), builder.call(kit.lower_field("mutex", "new"), i32(0))),
    ]
    for i in range(LOOPS):
        loop = use("loop_%d" % i)
        spawns.append(
            tasks.spawn(
                builder,
                kit,
                "worker",
                loop,
                loop_handle(i),
                builder.call(kit.lower_field("index_channel", "sender_of"), use("receiver")),
                i32(i),
            )
        )
        # (a spawn takes the frame's address: the frame is a place, `tasks.spawn`)
        square = builder.call(kit.lower_field("square", "new"), builder.tuple(loop_handle(i), i32(i)))
        spawns.append(
            let(
                "join_%d" % i,
                kit.call(
                    "square_join_spawn",
                    loop,
                    convert(
                        builder,
                        kit.lower_field("llvm", "address_of"),
                        square,
                        kit.lower_use("square_frame_pointer_type"),
                    ),
                ),
            )
        )
        spawns.append(
            tasks.spawn(
                builder,
                kit,
                "bumper",
                loop,
                loop_handle(i),
                builder.call(kit.lower_field("arc_mutex", "clone"), use("counter")),
                builder.call(kit.lower_field("done", "sender_of"), use("done_receiver")),
            )
        )
    spawns.append(
        tasks.spawn(
            builder,
            kit,
            "main_task",
            use("loop_0"),
            loop_handle(0),
            *[move(use(parameter_name)) for parameter_name in main_parameters[1:]],
        )
    )
    if error in ("raw", "shared", "slice"):
        if error == "raw":
            top.append(
                builder.let("bad_type", kit.record_type([("pointer", "type_pointer_void"), ("number", "type_i32")]))
            )
            bad_argument = builder.module_builder.as_(
                builder.record(entry("pointer", kit.null()), entry("number", i32(1))), kit.lower_use("bad_type")
            )
        elif error == "shared":
            top.append(builder.let("shared_module", builder.import_local("shared", "shared_llvm.atz")))
            top.append(
                builder.let(
                    "bad_shared",
                    builder.call(builder.field(builder.use("shared_module"), "type"), builder.use("type_i32")),
                )
            )
            top.append(builder.let("bad_type", builder.field(builder.use("bad_shared"), "type")))
            bad_argument = builder.call(kit.lower_field("bad_shared", "new"), i32(1))
        else:
            top.append(builder.let("bad_type", builder.field(builder.use("executor"), "span")))
            bad_argument = builder.module_builder.as_(
                builder.tuple(kit.null("type_pointer_u8"), kit.number(0, "type_usize")), kit.lower_use("byte_slice_of")
            )
        top.append(builder.let("bad_function_type", kit.function_type(["type_loop", "bad_type"], "type_void")))
        tasks.coroutine(builder, kit, top, "bad", ["loop", "argument"], "bad_function_type", builder.sequence())
        spawns.append(tasks.spawn(builder, kit, "bad", use("loop_1"), loop_handle(1), bad_argument))
    if error == "borrow":
        top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes.atz")))
        top.append(builder.let("i32_mut", builder.call(builder.field(use("lifetimes"), "mut_type"), use("type_i32"))))
        top.append(builder.let("bad_function_type", kit.function_type(["type_loop", "i32_mut"], "type_void")))
        tasks.coroutine(
            builder,
            kit,
            top,
            "bad",
            ["loop", "borrowed"],
            "bad_function_type",
            builder.sequence(kit.set(use("borrowed"), kit.add(use("borrowed"), builder.number(1)))),
        )
        spawns.extend(
            [let("local", i32(1)), tasks.spawn(builder, kit, "bad", use("loop_1"), loop_handle(1), use("local"))]
        )
    if error == "channel_raw":
        top.append(builder.let("bad_type", kit.record_type([("pointer", "type_pointer_void"), ("number", "type_i32")])))
        top.append(builder.let("bad_channel", builder.call(executor_field("channel"), builder.use("bad_type"))))
    if error == "arc_raw":
        top.append(builder.let("bad_type", kit.record_type([("pointer", "type_pointer_void"), ("number", "type_i32")])))
        top.append(
            builder.let(
                "bad_mutex", builder.call(builder.field(builder.use("mutex_module"), "type"), builder.use("bad_type"))
            )
        )
        top.append(
            builder.let(
                "bad_arc",
                builder.call(
                    builder.field(builder.use("shared_atomic_module"), "type"),
                    builder.field(builder.use("bad_mutex"), "type"),
                ),
            )
        )
    if error == "arc_sender":
        top.append(
            builder.let(
                "bad_arc",
                builder.call(
                    builder.field(builder.use("shared_atomic_module"), "type"), builder.use("index_channel_sender")
                ),
            )
        )
    if error == "join_throws":
        top.append(
            builder.let(
                "throw_function_type",
                builder.call(
                    kit.llvm("function_throws"),
                    builder.record(
                        entry("parameters", builder.tuple(use("type_loop"), use("type_i32"))),
                        entry("return_type", use("type_i32")),
                        entry("throws", use("type_i32")),
                    ),
                ),
            )
        )
        tasks.coroutine(
            builder,
            kit,
            top,
            "bad",
            ["loop", "number"],
            "throw_function_type",
            builder.sequence(builder.call(kit.lower_field("llvm", "throw"), use("number"))),
            spawned=False,
        )
        top.append(builder.let("bad_spawn_join", builder.call(executor_field("spawn_join"), builder.use("bad"))))
    if error == "guard":
        # a mutex guard live across a suspension (an awaited sleep): refused at the suspension
        top.append(builder.let("bad_function_type", kit.function_type(["type_loop", "arc_mutex_type"], "type_void")))
        tasks.coroutine(
            builder,
            kit,
            top,
            "bad",
            ["loop", "counter"],
            "bad_function_type",
            builder.sequence(
                let("guard", builder.call(kit.lower_field("mutex", "lock"), get(use("counter")))),
                builder.call(
                    builder.call(
                        kit.lower_field("llvm", "await_function"),
                        builder.record(
                            entry("resume", kit.lower_field("executor", "operation_ready")),
                            entry("result", kit.lower_field("executor", "operation_take")),
                        ),
                    ),
                    kit.library_call("executor", "sleep", use("loop"), kit.number(10, "type_u64")),
                ),
                kit.set(get(use("guard")), kit.add(get(use("guard")), builder.number(1))),
            ),
        )
        spawns.append(
            tasks.spawn(
                builder,
                kit,
                "bad",
                use("loop_1"),
                loop_handle(1),
                builder.call(kit.lower_field("arc_mutex", "clone"), use("counter")),
            )
        )
    if error == "guard_temporary":
        # the guard an unnamed intermediate of the statement that suspends: the lock's result and an awaited sleep as
        # the arguments of one call taking the guard by value
        top.append(builder.let("mutex_guard", builder.field(builder.use("mutex"), "guard")))
        top.append(builder.let("bad_function_type", kit.function_type(["type_loop", "arc_mutex_type"], "type_void")))
        kit.dependency(
            top,
            "hold",
            ["guard", "number"],
            ["mutex_guard", "type_i32"],
            "type_void",
            kit.set(get(use("guard")), kit.add(get(use("guard")), use("number"))),
        )
        tasks.coroutine(
            builder,
            kit,
            top,
            "bad",
            ["loop", "counter"],
            "bad_function_type",
            builder.sequence(
                kit.call(
                    "hold",
                    builder.call(kit.lower_field("mutex", "lock"), get(use("counter"))),
                    kit.numeric_cast(
                        builder.call(
                            builder.call(
                                kit.lower_field("llvm", "await_function"),
                                builder.record(
                                    entry("resume", kit.lower_field("executor", "operation_ready")),
                                    entry("result", kit.lower_field("executor", "operation_take")),
                                ),
                            ),
                            kit.library_call("executor", "sleep", use("loop"), kit.number(10, "type_u64")),
                        ),
                        "type_i32",
                    ),
                )
            ),
        )
        spawns.append(
            tasks.spawn(
                builder,
                kit,
                "bad",
                use("loop_1"),
                loop_handle(1),
                builder.call(kit.lower_field("arc_mutex", "clone"), use("counter")),
            )
        )
    if error == "static":
        # a static of a record holding a raw pointer: not shareable between threads
        top.append(builder.let("bad_type", kit.record_type([("pointer", "type_pointer_void"), ("number", "type_i32")])))
        top.append(
            builder.let(
                "bad_static", builder.call(builder.field(builder.use("static_module"), "type"), builder.use("bad_type"))
            )
        )
    if error == "join_raw":
        top.append(builder.let("bad_type", kit.record_type([("pointer", "type_pointer_void"), ("number", "type_i32")])))
        top.append(builder.let("raw_function_type", kit.function_type(["type_loop", "type_i32"], "bad_type")))
        tasks.coroutine(
            builder,
            kit,
            top,
            "bad",
            ["loop", "number"],
            "raw_function_type",
            builder.sequence(
                builder.return_(
                    builder.module_builder.as_(
                        builder.record(entry("pointer", kit.null()), entry("number", use("number"))),
                        kit.lower_use("bad_type"),
                    )
                )
            ),
            spawned=False,
        )
        top.append(builder.let("bad_spawn_join", builder.call(executor_field("spawn_join"), builder.use("bad"))))
    if error == "task_stream":
        top.append(builder.let("stream_type", builder.field(builder.use("executor"), "stream")))
        top.append(builder.let("bad_function_type", kit.function_type(["type_loop", "stream_type"], "type_void")))
        tasks.coroutine(builder, kit, top, "bad", ["loop", "stream"], "bad_function_type", builder.sequence())
        spawns.append(
            tasks.spawn(
                builder,
                kit,
                "bad",
                use("loop_1"),
                loop_handle(1),
                kit.library_call("executor", "tcp_new", use("loop_1")),
            )
        )
    if error == "join_void":
        top.append(builder.let("void_function_type", kit.function_type(["type_loop", "type_i32"], "type_void")))
        tasks.coroutine(
            builder, kit, top, "bad", ["loop", "number"], "void_function_type", builder.sequence(), spawned=False
        )
        top.append(builder.let("bad_spawn_join", builder.call(executor_field("spawn_join"), builder.use("bad"))))
    body = tasks.main_body(
        builder,
        kit,
        *spawns,
        let("left", kit.library_call("executor", "run", use("group"))),
        let("__taken", builder.call(kit.lower_field("static_counter", "take"), builder.tuple())),
        builder.module_builder.return_to("main", use("left")),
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
