"""executor_uv_threads_test.atz (and the failing variants): an llvm app checking executor_uv.atz's threaded form. A
group of four loops; four `worker` tasks, one per loop (`ex.task` onto each loop's handle), each sending its loop
index through a channel of i32 whose receiver a `main_task` on loop 0 holds (it prints the sum of the four, `sum
6`); four `square` coroutines spawned one per loop with `spawn_join`, their results received through their join
receivers (`squares 14`); a
counter behind a mutex (mutex_uv.atz) shared through an atomic shared pointer (shared_atomic_llvm.atz) that four
`bumper` tasks, one per loop, each lock and add one to a thousand times, and a second counter in a static slot
(static_llvm.atz: a mutex nobody passes around, reached through the slot's handle) they raise the same way, each
sending a done signal through a second channel; `main_task` then locks and prints both counts (`count 4000`, `static
4000`), and sends on a sender whose receiver it has dropped (`late -125`: `uv.e_canceled`); `main` takes the static's
mutex out at the end so it drops. The exit status is what `run` returns.

The ERR variants must each fail to compile: `task` handed a record holding a raw pointer (`raw`: it may alias
anything), a shared (non-atomic) record (`shared`), a mutable borrow of a local (`borrow`), a byte slice (`slice`: a
view of memory, refused like a pointer); a channel of a record holding a raw pointer (`chan_raw`); an atomic shared
pointer over a mutex of a record holding a raw pointer (`arc_raw`: the mutex is no more sendable than its element) and
over a channel sender (`arc_sender`: sendable, not shareable); `spawn_join` over a coroutine that throws
(`join_throws`), over one returning nothing (`join_void`) and over one returning a record holding a raw pointer
(`join_raw`: the result crosses to the receiver's thread); `task` handed one of the executor's own owned values, a
stream (`task_stream`: of one loop's thread, declared `send` by nothing); a mutex guard held across an awaited sleep
(`guard`:
refused at the suspension) and one that is a temporary of the suspending statement (`guard_temp`: a locked count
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
    "chan_raw",
    "arc_raw",
    "arc_sender",
    "join_throws",
    "join_void",
    "join_raw",
    "task_stream",
    "guard",
    "guard_temp",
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
    error = mode[4:] if mode.startswith("error_") else None
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("ll", builder.call(kit.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, kit, top)
    top.append(builder.let("mutexm", builder.import_local("mutex", "mutex_uv.atz")))
    top.append(builder.let("arcm", builder.import_local("shared_atomic", "shared_atomic_llvm.atz")))
    top.append(builder.let("staticm", builder.import_local("static", "static_llvm.atz")))
    use = builder.use
    let = builder.let

    def i32(value):
        return kit.number(value, "type_i32")

    def executor_field(name):
        return builder.field(builder.use("ex"), name)

    def get(value):
        return builder.call(builder.field(value, "get"), builder.tuple())

    def move(value):
        return builder.call(builder.field(value, "move"), builder.tuple())

    def printf(*arguments):
        return builder.call(kit.lower_field("c", "printf"), builder.tuple(*arguments))

    def receive(channel, receiver):
        """Awaits a receive on the receiver binding `rx` of the channel record `ch` (the body's loop `l`): the
        received option."""
        return builder.call(
            builder.call(
                kit.lower_field("llvm", "await_function"),
                builder.record(
                    entry("resume", kit.lower_field(channel, "recv_ready")),
                    entry("result", kit.lower_field(channel, "recv_take")),
                ),
            ),
            builder.call(kit.lower_field(channel, "recv"), builder.tuple(use("l"), use(receiver))),
        )

    def received(option, none):
        """The value of the received option `opt`, `none` when the channel closed."""
        return builder.match_of(option, "__r", None, entry("some", use("__r")), entry("none", none))

    def loop_handle(i):
        """A fresh handle of loop `i` of the group `g` (in the staged main body)."""
        return kit.library_call("ex", "loop_at", use("g"), i32(i))

    # the channels: loop indices, done signals; the counter behind a mutex, shared atomically
    for name, element in [("ch", "t_i32"), ("done", "t_i32")]:
        top.append(builder.let(name, builder.call(executor_field("channel"), builder.use(element))))
        for field_name in ["sender", "receiver", "send"]:
            top.append(builder.let(name + "_" + field_name, builder.field(builder.use(name), field_name)))
    top.append(builder.let("mx", builder.call(builder.field(builder.use("mutexm"), "type"), builder.use("type_i32"))))
    top.append(builder.let("mx_t", builder.field(builder.use("mx"), "type")))
    top.append(builder.let("ar", builder.call(builder.field(builder.use("arcm"), "type"), builder.use("mx_t"))))
    top.append(builder.let("ar_t", builder.field(builder.use("ar"), "type")))
    # a second counter in a static slot: a mutex nobody passes around
    top.append(builder.let("st", builder.call(builder.field(builder.use("staticm"), "type"), builder.use("mx_t"))))
    top.append(builder.let("t_loop", builder.field(builder.use("ex"), "loop")))
    main_parameters = ["l", "rx", "d_rx", "a"] + ["j%d" % i for i in range(LOOPS)]
    top.append(builder.let("worker_fn_t", kit.function_type(["t_loop", "ch_sender", "t_i32"], "type_void")))
    top.append(builder.let("square_fn_t", kit.function_type(["t_loop", "t_i32"], "type_i32")))
    top.append(builder.let("bumper_fn_t", kit.function_type(["t_loop", "ar_t", "done_sender"], "type_void")))
    top.append(builder.let("main_fn_t", kit.function_type([], "type_i32")))
    for name, text in [
        ("s_sum", "sum %d\n"),
        ("s_squares", "squares %d\n"),
        ("s_count", "count %d\n"),
        ("s_static", "static %d\n"),
        ("s_late", "late %d\n"),
    ]:
        kit.text(top, name, text)

    # worker(l, tx, i): sends its index; the sender drops with the frame
    tasks.coroutine(
        builder,
        kit,
        top,
        "worker",
        ["l", "tx", "i"],
        "worker_fn_t",
        builder.sequence(let("__st", kit.call("ch_send", use("tx"), use("i")))),
    )
    # square(l, i): a result, delivered through its join receiver
    tasks.coroutine(
        builder,
        kit,
        top,
        "square",
        ["l", "i"],
        "square_fn_t",
        builder.sequence(builder.return_(kit.multiply(use("i"), use("i")))),
        spawned=False,
    )
    top.append(builder.let("sq", builder.call(executor_field("spawn_join"), builder.use("square"))))
    top.append(builder.let("sq_spawn", builder.field(builder.use("sq"), "spawn")))
    top.append(builder.let("sq_ch", builder.field(builder.use("sq"), "channel")))
    top.append(builder.let("sq_receiver", builder.field(builder.use("sq_ch"), "receiver")))
    top.append(
        builder.let("square_frame_p", builder.call(kit.llvm("ptr"), builder.field(builder.use("square"), "frame_type")))
    )
    # bumper(l, a, tx): BUMPS times, the shared counter and the static one each locked and raised; then the done signal
    bumper = builder.sequence(
        let("sh", builder.call(kit.lower_field("st", "at"), builder.tuple())),
        kit.for_(
            "n",
            0,
            i32(BUMPS),
            "bumps",
            builder.sequence(
                let("g", builder.call(kit.lower_field("mx", "lock"), get(use("a")))),
                kit.set(get(use("g")), kit.add(get(use("g")), builder.number(1))),
            ),
            builder.sequence(
                let("g2", builder.call(kit.lower_field("mx", "lock"), get(use("sh")))),
                kit.set(get(use("g2")), kit.add(get(use("g2")), builder.number(1))),
            ),
        ),
        let("__st", kit.call("done_send", use("tx"), i32(1))),
    )
    tasks.coroutine(builder, kit, top, "bumper", ["l", "a", "tx"], "bumper_fn_t", bumper)
    # main_task: the four indices summed, the four squares summed, the four done signals, then the count
    top.append(
        builder.let(
            "main_task_fn_t",
            kit.function_type(
                ["t_loop", "ch_receiver", "done_receiver", "ar_t"] + ["sq_receiver"] * LOOPS, "type_void"
            ),
        )
    )
    main_task = builder.sequence(
        let("sum", i32(0)),
        kit.for_(
            "i", 0, i32(LOOPS), "rxs", kit.set(use("sum"), kit.add(use("sum"), received(receive("ch", "rx"), i32(0))))
        ),
        printf(kit.c_string("s_sum"), use("sum")),
        let("squares", i32(0)),
        *[
            kit.set(use("squares"), kit.add(use("squares"), received(receive("sq_ch", "j%d" % i), i32(0))))
            for i in range(LOOPS)
        ],
        printf(kit.c_string("s_squares"), use("squares")),
        kit.for_("i", 0, i32(LOOPS), "dones", let("__d", received(receive("done", "d_rx"), i32(0)))),
        builder.sequence(
            let("g", builder.call(kit.lower_field("mx", "lock"), get(use("a")))),
            printf(kit.c_string("s_count"), get(use("g"))),
        ),
        let("sh", builder.call(kit.lower_field("st", "at"), builder.tuple())),
        builder.sequence(
            let("g2", builder.call(kit.lower_field("mx", "lock"), get(use("sh")))),
            printf(kit.c_string("s_static"), get(use("g2"))),
        ),
        # a sender outliving its receiver: the send is refused with e_canceled (the element dropped)
        let("tx_late", builder.call(kit.lower_field("ch", "sender_of"), use("rx"))),
        builder.sequence(let("__rx_gone", move(use("rx")))),
        printf(kit.c_string("s_late"), kit.call("ch_send", use("tx_late"), i32(9))),
    )
    tasks.coroutine(builder, kit, top, "main_task", main_parameters, "main_task_fn_t", main_task)

    spawns = [
        let("g", kit.library_call("ex", "group", i32(LOOPS))),
        *[let("l%d" % i, loop_handle(i)) for i in range(LOOPS)],
        let("rx", builder.call(kit.lower_field("ch", "new"), builder.tuple())),
        let("d_rx", builder.call(kit.lower_field("done", "new"), builder.tuple())),
        let("a", builder.call(kit.lower_field("ar", "new"), builder.call(kit.lower_field("mx", "new"), i32(0)))),
        # the static counter, filled before the threads start and taken out (dropped) once they are done
        builder.call(kit.lower_field("st", "init"), builder.call(kit.lower_field("mx", "new"), i32(0))),
    ]
    for i in range(LOOPS):
        loop = use("l%d" % i)
        spawns.append(
            tasks.spawn(
                builder,
                kit,
                "worker",
                loop,
                loop_handle(i),
                builder.call(kit.lower_field("ch", "sender_of"), use("rx")),
                i32(i),
            )
        )
        # (a spawn takes the frame's address: the frame is a place, `tasks.spawn`)
        square = builder.call(kit.lower_field("square", "new"), builder.tuple(loop_handle(i), i32(i)))
        spawns.append(
            let(
                "j%d" % i,
                kit.call(
                    "sq_spawn",
                    loop,
                    convert(builder, kit.lower_field("llvm", "address_of"), square, kit.lower_use("square_frame_p")),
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
                builder.call(kit.lower_field("ar", "clone"), use("a")),
                builder.call(kit.lower_field("done", "sender_of"), use("d_rx")),
            )
        )
    spawns.append(
        tasks.spawn(
            builder,
            kit,
            "main_task",
            use("l0"),
            loop_handle(0),
            *[move(use(parameter_name)) for parameter_name in main_parameters[1:]],
        )
    )
    if error in ("raw", "shared", "slice"):
        if error == "raw":
            top.append(builder.let("bad_t", kit.record_type([("p", "t_pv"), ("n", "t_i32")])))
            bad_argument = builder.module_builder.as_(
                builder.record(entry("p", kit.null()), entry("n", i32(1))), kit.lower_use("bad_t")
            )
        elif error == "shared":
            top.append(builder.let("sharedm", builder.import_local("shared", "shared_llvm.atz")))
            top.append(
                builder.let(
                    "bad_r", builder.call(builder.field(builder.use("sharedm"), "type"), builder.use("type_i32"))
                )
            )
            top.append(builder.let("bad_t", builder.field(builder.use("bad_r"), "type")))
            bad_argument = builder.call(kit.lower_field("bad_r", "new"), i32(1))
        else:
            top.append(builder.let("bad_t", builder.field(builder.use("ex"), "span")))
            bad_argument = builder.module_builder.as_(
                builder.tuple(kit.null("type_pointer_u8"), kit.number(0, "type_usize")), kit.lower_use("ex_str_of")
            )
        top.append(builder.let("bad_fn_t", kit.function_type(["t_loop", "bad_t"], "type_void")))
        tasks.coroutine(builder, kit, top, "bad", ["l", "x"], "bad_fn_t", builder.sequence())
        spawns.append(tasks.spawn(builder, kit, "bad", use("l1"), loop_handle(1), bad_argument))
    if error == "borrow":
        top.append(builder.let("lt", builder.import_local("lifetimes", "lifetimes.atz")))
        top.append(builder.let("i32_mut", builder.call(builder.field(use("lt"), "mut_type"), use("type_i32"))))
        top.append(builder.let("bad_fn_t", kit.function_type(["t_loop", "i32_mut"], "type_void")))
        tasks.coroutine(
            builder,
            kit,
            top,
            "bad",
            ["l", "m"],
            "bad_fn_t",
            builder.sequence(kit.set(use("m"), kit.add(use("m"), builder.number(1)))),
        )
        spawns.extend([let("q", i32(1)), tasks.spawn(builder, kit, "bad", use("l1"), loop_handle(1), use("q"))])
    if error == "chan_raw":
        top.append(builder.let("bad_t", kit.record_type([("p", "t_pv"), ("n", "t_i32")])))
        top.append(builder.let("bad_ch", builder.call(executor_field("channel"), builder.use("bad_t"))))
    if error == "arc_raw":
        top.append(builder.let("bad_t", kit.record_type([("p", "t_pv"), ("n", "t_i32")])))
        top.append(
            builder.let("bad_mx", builder.call(builder.field(builder.use("mutexm"), "type"), builder.use("bad_t")))
        )
        top.append(
            builder.let(
                "bad_ar",
                builder.call(builder.field(builder.use("arcm"), "type"), builder.field(builder.use("bad_mx"), "type")),
            )
        )
    if error == "arc_sender":
        top.append(
            builder.let("bad_ar", builder.call(builder.field(builder.use("arcm"), "type"), builder.use("ch_sender")))
        )
    if error == "join_throws":
        top.append(
            builder.let(
                "throw_fn_t",
                builder.call(
                    kit.llvm("fn_throws"),
                    builder.record(
                        entry("parameters", builder.tuple(use("t_loop"), use("type_i32"))),
                        entry("ret", use("type_i32")),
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
            ["l", "n"],
            "throw_fn_t",
            builder.sequence(builder.call(kit.lower_field("llvm", "throw"), use("n"))),
            spawned=False,
        )
        top.append(builder.let("bad_sj", builder.call(executor_field("spawn_join"), builder.use("bad"))))
    if error == "guard":
        # a mutex guard live across a suspension (an awaited sleep): refused at the suspension
        top.append(builder.let("bad_fn_t", kit.function_type(["t_loop", "ar_t"], "type_void")))
        tasks.coroutine(
            builder,
            kit,
            top,
            "bad",
            ["l", "a"],
            "bad_fn_t",
            builder.sequence(
                let("g", builder.call(kit.lower_field("mx", "lock"), get(use("a")))),
                builder.call(
                    builder.call(
                        kit.lower_field("llvm", "await_function"),
                        builder.record(
                            entry("resume", kit.lower_field("ex", "operation_ready")),
                            entry("result", kit.lower_field("ex", "operation_take")),
                        ),
                    ),
                    kit.library_call("ex", "sleep", use("l"), kit.number(10, "type_u64")),
                ),
                kit.set(get(use("g")), kit.add(get(use("g")), builder.number(1))),
            ),
        )
        spawns.append(
            tasks.spawn(
                builder, kit, "bad", use("l1"), loop_handle(1), builder.call(kit.lower_field("ar", "clone"), use("a"))
            )
        )
    if error == "guard_temp":
        # the guard an unnamed intermediate of the statement that suspends: the lock's result and an awaited sleep as
        # the arguments of one call taking the guard by value
        top.append(builder.let("mx_guard", builder.field(builder.use("mx"), "guard")))
        top.append(builder.let("bad_fn_t", kit.function_type(["t_loop", "ar_t"], "type_void")))
        kit.dependency(
            top,
            "hold",
            ["g", "n"],
            ["mx_guard", "t_i32"],
            "type_void",
            kit.set(get(use("g")), kit.add(get(use("g")), use("n"))),
        )
        tasks.coroutine(
            builder,
            kit,
            top,
            "bad",
            ["l", "a"],
            "bad_fn_t",
            builder.sequence(
                kit.call(
                    "hold",
                    builder.call(kit.lower_field("mx", "lock"), get(use("a"))),
                    kit.numeric_cast(
                        builder.call(
                            builder.call(
                                kit.lower_field("llvm", "await_function"),
                                builder.record(
                                    entry("resume", kit.lower_field("ex", "operation_ready")),
                                    entry("result", kit.lower_field("ex", "operation_take")),
                                ),
                            ),
                            kit.library_call("ex", "sleep", use("l"), kit.number(10, "type_u64")),
                        ),
                        "type_i32",
                    ),
                )
            ),
        )
        spawns.append(
            tasks.spawn(
                builder, kit, "bad", use("l1"), loop_handle(1), builder.call(kit.lower_field("ar", "clone"), use("a"))
            )
        )
    if error == "static":
        # a static of a record holding a raw pointer: not shareable between threads
        top.append(builder.let("bad_t", kit.record_type([("p", "t_pv"), ("n", "t_i32")])))
        top.append(
            builder.let("bad_st", builder.call(builder.field(builder.use("staticm"), "type"), builder.use("bad_t")))
        )
    if error == "join_raw":
        top.append(builder.let("bad_t", kit.record_type([("p", "t_pv"), ("n", "t_i32")])))
        top.append(builder.let("raw_fn_t", kit.function_type(["t_loop", "t_i32"], "bad_t")))
        tasks.coroutine(
            builder,
            kit,
            top,
            "bad",
            ["l", "n"],
            "raw_fn_t",
            builder.sequence(
                builder.return_(
                    builder.module_builder.as_(
                        builder.record(entry("p", kit.null()), entry("n", use("n"))), kit.lower_use("bad_t")
                    )
                )
            ),
            spawned=False,
        )
        top.append(builder.let("bad_sj", builder.call(executor_field("spawn_join"), builder.use("bad"))))
    if error == "task_stream":
        top.append(builder.let("ex_stream", builder.field(builder.use("ex"), "stream")))
        top.append(builder.let("bad_fn_t", kit.function_type(["t_loop", "ex_stream"], "type_void")))
        tasks.coroutine(builder, kit, top, "bad", ["l", "s"], "bad_fn_t", builder.sequence())
        spawns.append(
            tasks.spawn(builder, kit, "bad", use("l1"), loop_handle(1), kit.library_call("ex", "tcp_new", use("l1")))
        )
    if error == "join_void":
        top.append(builder.let("void_function_type", kit.function_type(["t_loop", "t_i32"], "type_void")))
        tasks.coroutine(builder, kit, top, "bad", ["l", "n"], "void_function_type", builder.sequence(), spawned=False)
        top.append(builder.let("bad_sj", builder.call(executor_field("spawn_join"), builder.use("bad"))))
    body = tasks.main_body(
        builder,
        kit,
        *spawns,
        let("left", kit.library_call("ex", "run", use("g"))),
        let("__taken", builder.call(kit.lower_field("st", "take"), builder.tuple())),
        builder.module_builder.return_to("main", use("left")),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    entry("mod", use("ll")),
                    entry("parameters", builder.tuple()),
                    entry("ty", use("main_fn_t")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), use("ll")))
    return top
