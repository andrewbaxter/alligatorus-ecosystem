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
E_CANCELED = -125
ERRS = [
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
        E_CANCELED,
    )


def module(builder, mode=APP):
    err = mode[4:] if mode.startswith("error_") else None
    k = Kit(builder)
    top = []
    k.bind(top)
    top.append(builder.let("ll", builder.call(k.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, k, top)
    top.append(builder.let("mutexm", builder.import_local("mutex", "mutex_uv.atz")))
    top.append(builder.let("arcm", builder.import_local("shared_atomic", "shared_atomic_llvm.atz")))
    top.append(builder.let("staticm", builder.import_local("static", "static_llvm.atz")))
    v = builder.use
    let = builder.let

    def i32(n):
        return k.number(n, "type_i32")

    def ex(name):
        return builder.field(builder.use("ex"), name)

    def get(x):
        return builder.call(builder.field(x, "get"), builder.tuple())

    def move(x):
        return builder.call(builder.field(x, "move"), builder.tuple())

    def printf(*args):
        return builder.call(k.lower_field("c", "printf"), builder.tuple(*args))

    def recv(ch, rx):
        """Awaits a receive on the receiver binding `rx` of the channel record `ch` (the body's loop `l`): the
        received option."""
        return builder.call(
            builder.call(
                k.lower_field("llvm", "await_function"),
                builder.record(
                    entry("resume", k.lower_field(ch, "recv_ready")), entry("result", k.lower_field(ch, "recv_take"))
                ),
            ),
            builder.call(k.lower_field(ch, "recv"), builder.tuple(v("l"), v(rx))),
        )

    def received(opt, none):
        """The value of the received option `opt`, `none` when the channel closed."""
        return builder.match_of(opt, "__r", None, entry("some", v("__r")), entry("none", none))

    def li(i):
        """A fresh handle of loop `i` of the group `g` (in the staged main body)."""
        return k.library_call("ex", "loop_at", v("g"), i32(i))

    # the channels: loop indices, done signals; the counter behind a mutex, shared atomically
    for name, elem in [("ch", "t_i32"), ("done", "t_i32")]:
        top.append(builder.let(name, builder.call(ex("channel"), builder.use(elem))))
        for f in ["sender", "receiver", "send"]:
            top.append(builder.let(name + "_" + f, builder.field(builder.use(name), f)))
    top.append(builder.let("mx", builder.call(builder.field(builder.use("mutexm"), "type"), builder.use("type_i32"))))
    top.append(builder.let("mx_t", builder.field(builder.use("mx"), "type")))
    top.append(builder.let("ar", builder.call(builder.field(builder.use("arcm"), "type"), builder.use("mx_t"))))
    top.append(builder.let("ar_t", builder.field(builder.use("ar"), "type")))
    # a second counter in a static slot: a mutex nobody passes around
    top.append(builder.let("st", builder.call(builder.field(builder.use("staticm"), "type"), builder.use("mx_t"))))
    top.append(builder.let("t_loop", builder.field(builder.use("ex"), "loop")))
    main_params = ["l", "rx", "d_rx", "a"] + ["j%d" % i for i in range(LOOPS)]
    top.append(builder.let("worker_fn_t", k.function_type(["t_loop", "ch_sender", "t_i32"], "type_void")))
    top.append(builder.let("square_fn_t", k.function_type(["t_loop", "t_i32"], "type_i32")))
    top.append(builder.let("bumper_fn_t", k.function_type(["t_loop", "ar_t", "done_sender"], "type_void")))
    top.append(builder.let("main_fn_t", k.function_type([], "type_i32")))
    for name, text in [
        ("s_sum", "sum %d\n"),
        ("s_squares", "squares %d\n"),
        ("s_count", "count %d\n"),
        ("s_static", "static %d\n"),
        ("s_late", "late %d\n"),
    ]:
        k.text(top, name, text)

    # worker(l, tx, i): sends its index; the sender drops with the frame
    tasks.coroutine(
        builder,
        k,
        top,
        "worker",
        ["l", "tx", "i"],
        "worker_fn_t",
        builder.sequence(let("__st", k.call("ch_send", v("tx"), v("i")))),
    )
    # square(l, i): a result, delivered through its join receiver
    tasks.coroutine(
        builder,
        k,
        top,
        "square",
        ["l", "i"],
        "square_fn_t",
        builder.sequence(builder.return_(k.multiply(v("i"), v("i")))),
        spawned=False,
    )
    top.append(builder.let("sq", builder.call(ex("spawn_join"), builder.use("square"))))
    top.append(builder.let("sq_spawn", builder.field(builder.use("sq"), "spawn")))
    top.append(builder.let("sq_ch", builder.field(builder.use("sq"), "channel")))
    top.append(builder.let("sq_receiver", builder.field(builder.use("sq_ch"), "receiver")))
    top.append(
        builder.let("square_frame_p", builder.call(k.llvm("ptr"), builder.field(builder.use("square"), "frame_type")))
    )
    # bumper(l, a, tx): BUMPS times, the shared counter and the static one each locked and raised; then the done signal
    bumper = builder.sequence(
        let("sh", builder.call(k.lower_field("st", "at"), builder.tuple())),
        k.for_(
            "n",
            0,
            i32(BUMPS),
            "bumps",
            builder.sequence(
                let("g", builder.call(k.lower_field("mx", "lock"), get(v("a")))),
                k.set(get(v("g")), k.add(get(v("g")), builder.number(1))),
            ),
            builder.sequence(
                let("g2", builder.call(k.lower_field("mx", "lock"), get(v("sh")))),
                k.set(get(v("g2")), k.add(get(v("g2")), builder.number(1))),
            ),
        ),
        let("__st", k.call("done_send", v("tx"), i32(1))),
    )
    tasks.coroutine(builder, k, top, "bumper", ["l", "a", "tx"], "bumper_fn_t", bumper)
    # main_task: the four indices summed, the four squares summed, the four done signals, then the count
    top.append(
        builder.let(
            "main_task_fn_t",
            k.function_type(["t_loop", "ch_receiver", "done_receiver", "ar_t"] + ["sq_receiver"] * LOOPS, "type_void"),
        )
    )
    main_task = builder.sequence(
        let("sum", i32(0)),
        k.for_("i", 0, i32(LOOPS), "rxs", k.set(v("sum"), k.add(v("sum"), received(recv("ch", "rx"), i32(0))))),
        printf(k.c_string("s_sum"), v("sum")),
        let("squares", i32(0)),
        *[k.set(v("squares"), k.add(v("squares"), received(recv("sq_ch", "j%d" % i), i32(0)))) for i in range(LOOPS)],
        printf(k.c_string("s_squares"), v("squares")),
        k.for_("i", 0, i32(LOOPS), "dones", let("__d", received(recv("done", "d_rx"), i32(0)))),
        builder.sequence(
            let("g", builder.call(k.lower_field("mx", "lock"), get(v("a")))), printf(k.c_string("s_count"), get(v("g")))
        ),
        let("sh", builder.call(k.lower_field("st", "at"), builder.tuple())),
        builder.sequence(
            let("g2", builder.call(k.lower_field("mx", "lock"), get(v("sh")))),
            printf(k.c_string("s_static"), get(v("g2"))),
        ),
        # a sender outliving its receiver: the send is refused with e_canceled (the element dropped)
        let("tx_late", builder.call(k.lower_field("ch", "sender_of"), v("rx"))),
        builder.sequence(let("__rx_gone", move(v("rx")))),
        printf(k.c_string("s_late"), k.call("ch_send", v("tx_late"), i32(9))),
    )
    tasks.coroutine(builder, k, top, "main_task", main_params, "main_task_fn_t", main_task)

    spawns = [
        let("g", k.library_call("ex", "group", i32(LOOPS))),
        *[let("l%d" % i, li(i)) for i in range(LOOPS)],
        let("rx", builder.call(k.lower_field("ch", "new"), builder.tuple())),
        let("d_rx", builder.call(k.lower_field("done", "new"), builder.tuple())),
        let("a", builder.call(k.lower_field("ar", "new"), builder.call(k.lower_field("mx", "new"), i32(0)))),
        # the static counter, filled before the threads start and taken out (dropped) once they are done
        builder.call(k.lower_field("st", "init"), builder.call(k.lower_field("mx", "new"), i32(0))),
    ]
    for i in range(LOOPS):
        l = v("l%d" % i)
        spawns.append(
            tasks.spawn(builder, k, "worker", l, li(i), builder.call(k.lower_field("ch", "sender_of"), v("rx")), i32(i))
        )
        # (a spawn takes the frame's address: the frame is a place, `tasks.spawn`)
        square = builder.call(k.lower_field("square", "new"), builder.tuple(li(i), i32(i)))
        spawns.append(
            let(
                "j%d" % i,
                k.call(
                    "sq_spawn",
                    l,
                    convert(builder, k.lower_field("llvm", "address_of"), square, k.lower_use("square_frame_p")),
                ),
            )
        )
        spawns.append(
            tasks.spawn(
                builder,
                k,
                "bumper",
                l,
                li(i),
                builder.call(k.lower_field("ar", "clone"), v("a")),
                builder.call(k.lower_field("done", "sender_of"), v("d_rx")),
            )
        )
    spawns.append(tasks.spawn(builder, k, "main_task", v("l0"), li(0), *[move(v(n)) for n in main_params[1:]]))
    if err in ("raw", "shared", "slice"):
        if err == "raw":
            top.append(builder.let("bad_t", k.record_type([("p", "t_pv"), ("n", "t_i32")])))
            bad_arg = builder.module_builder.as_(
                builder.record(entry("p", k.null()), entry("n", i32(1))), k.lower_use("bad_t")
            )
        elif err == "shared":
            top.append(builder.let("sharedm", builder.import_local("shared", "shared_llvm.atz")))
            top.append(
                builder.let(
                    "bad_r", builder.call(builder.field(builder.use("sharedm"), "type"), builder.use("type_i32"))
                )
            )
            top.append(builder.let("bad_t", builder.field(builder.use("bad_r"), "type")))
            bad_arg = builder.call(k.lower_field("bad_r", "new"), i32(1))
        else:
            top.append(builder.let("bad_t", builder.field(builder.use("ex"), "span")))
            bad_arg = builder.module_builder.as_(
                builder.tuple(k.null("type_pointer_u8"), k.number(0, "type_usize")), k.lower_use("ex_str_of")
            )
        top.append(builder.let("bad_fn_t", k.function_type(["t_loop", "bad_t"], "type_void")))
        tasks.coroutine(builder, k, top, "bad", ["l", "x"], "bad_fn_t", builder.sequence())
        spawns.append(tasks.spawn(builder, k, "bad", v("l1"), li(1), bad_arg))
    if err == "borrow":
        top.append(builder.let("lt", builder.import_local("lifetimes", "lifetimes.atz")))
        top.append(builder.let("i32_mut", builder.call(builder.field(v("lt"), "mut_type"), v("type_i32"))))
        top.append(builder.let("bad_fn_t", k.function_type(["t_loop", "i32_mut"], "type_void")))
        tasks.coroutine(
            builder,
            k,
            top,
            "bad",
            ["l", "m"],
            "bad_fn_t",
            builder.sequence(k.set(v("m"), k.add(v("m"), builder.number(1)))),
        )
        spawns.extend([let("q", i32(1)), tasks.spawn(builder, k, "bad", v("l1"), li(1), v("q"))])
    if err == "chan_raw":
        top.append(builder.let("bad_t", k.record_type([("p", "t_pv"), ("n", "t_i32")])))
        top.append(builder.let("bad_ch", builder.call(ex("channel"), builder.use("bad_t"))))
    if err == "arc_raw":
        top.append(builder.let("bad_t", k.record_type([("p", "t_pv"), ("n", "t_i32")])))
        top.append(
            builder.let("bad_mx", builder.call(builder.field(builder.use("mutexm"), "type"), builder.use("bad_t")))
        )
        top.append(
            builder.let(
                "bad_ar",
                builder.call(builder.field(builder.use("arcm"), "type"), builder.field(builder.use("bad_mx"), "type")),
            )
        )
    if err == "arc_sender":
        top.append(
            builder.let("bad_ar", builder.call(builder.field(builder.use("arcm"), "type"), builder.use("ch_sender")))
        )
    if err == "join_throws":
        top.append(
            builder.let(
                "throw_fn_t",
                builder.call(
                    k.llvm("fn_throws"),
                    builder.record(
                        entry("parameters", builder.tuple(v("t_loop"), v("type_i32"))),
                        entry("ret", v("type_i32")),
                        entry("throws", v("type_i32")),
                    ),
                ),
            )
        )
        tasks.coroutine(
            builder,
            k,
            top,
            "bad",
            ["l", "n"],
            "throw_fn_t",
            builder.sequence(builder.call(k.lower_field("llvm", "throw"), v("n"))),
            spawned=False,
        )
        top.append(builder.let("bad_sj", builder.call(ex("spawn_join"), builder.use("bad"))))
    if err == "guard":
        # a mutex guard live across a suspension (an awaited sleep): refused at the suspension
        top.append(builder.let("bad_fn_t", k.function_type(["t_loop", "ar_t"], "type_void")))
        tasks.coroutine(
            builder,
            k,
            top,
            "bad",
            ["l", "a"],
            "bad_fn_t",
            builder.sequence(
                let("g", builder.call(k.lower_field("mx", "lock"), get(v("a")))),
                builder.call(
                    builder.call(
                        k.lower_field("llvm", "await_function"),
                        builder.record(
                            entry("resume", k.lower_field("ex", "operation_ready")),
                            entry("result", k.lower_field("ex", "operation_take")),
                        ),
                    ),
                    k.library_call("ex", "sleep", v("l"), k.number(10, "type_u64")),
                ),
                k.set(get(v("g")), k.add(get(v("g")), builder.number(1))),
            ),
        )
        spawns.append(
            tasks.spawn(builder, k, "bad", v("l1"), li(1), builder.call(k.lower_field("ar", "clone"), v("a")))
        )
    if err == "guard_temp":
        # the guard an unnamed intermediate of the statement that suspends: the lock's result and an awaited sleep as
        # the arguments of one call taking the guard by value
        top.append(builder.let("mx_guard", builder.field(builder.use("mx"), "guard")))
        top.append(builder.let("bad_fn_t", k.function_type(["t_loop", "ar_t"], "type_void")))
        k.dependency(
            top, "hold", ["g", "n"], ["mx_guard", "t_i32"], "type_void", k.set(get(v("g")), k.add(get(v("g")), v("n")))
        )
        tasks.coroutine(
            builder,
            k,
            top,
            "bad",
            ["l", "a"],
            "bad_fn_t",
            builder.sequence(
                k.call(
                    "hold",
                    builder.call(k.lower_field("mx", "lock"), get(v("a"))),
                    k.numeric_cast(
                        builder.call(
                            builder.call(
                                k.lower_field("llvm", "await_function"),
                                builder.record(
                                    entry("resume", k.lower_field("ex", "operation_ready")),
                                    entry("result", k.lower_field("ex", "operation_take")),
                                ),
                            ),
                            k.library_call("ex", "sleep", v("l"), k.number(10, "type_u64")),
                        ),
                        "type_i32",
                    ),
                )
            ),
        )
        spawns.append(
            tasks.spawn(builder, k, "bad", v("l1"), li(1), builder.call(k.lower_field("ar", "clone"), v("a")))
        )
    if err == "static":
        # a static of a record holding a raw pointer: not shareable between threads
        top.append(builder.let("bad_t", k.record_type([("p", "t_pv"), ("n", "t_i32")])))
        top.append(
            builder.let("bad_st", builder.call(builder.field(builder.use("staticm"), "type"), builder.use("bad_t")))
        )
    if err == "join_raw":
        top.append(builder.let("bad_t", k.record_type([("p", "t_pv"), ("n", "t_i32")])))
        top.append(builder.let("raw_fn_t", k.function_type(["t_loop", "t_i32"], "bad_t")))
        tasks.coroutine(
            builder,
            k,
            top,
            "bad",
            ["l", "n"],
            "raw_fn_t",
            builder.sequence(
                builder.return_(
                    builder.module_builder.as_(
                        builder.record(entry("p", k.null()), entry("n", v("n"))), k.lower_use("bad_t")
                    )
                )
            ),
            spawned=False,
        )
        top.append(builder.let("bad_sj", builder.call(ex("spawn_join"), builder.use("bad"))))
    if err == "task_stream":
        top.append(builder.let("ex_stream", builder.field(builder.use("ex"), "stream")))
        top.append(builder.let("bad_fn_t", k.function_type(["t_loop", "ex_stream"], "type_void")))
        tasks.coroutine(builder, k, top, "bad", ["l", "s"], "bad_fn_t", builder.sequence())
        spawns.append(tasks.spawn(builder, k, "bad", v("l1"), li(1), k.library_call("ex", "tcp_new", v("l1"))))
    if err == "join_void":
        top.append(builder.let("void_function_type", k.function_type(["t_loop", "t_i32"], "type_void")))
        tasks.coroutine(builder, k, top, "bad", ["l", "n"], "void_function_type", builder.sequence(), spawned=False)
        top.append(builder.let("bad_sj", builder.call(ex("spawn_join"), builder.use("bad"))))
    body = tasks.main_body(
        builder,
        k,
        *spawns,
        let("left", k.library_call("ex", "run", v("g"))),
        let("__taken", builder.call(k.lower_field("st", "take"), builder.tuple())),
        builder.module_builder.return_to("main", v("left")),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    entry("mod", v("ll")),
                    entry("parameters", builder.tuple()),
                    entry("ty", v("main_fn_t")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), v("ll")))
    return top
