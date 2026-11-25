"""executor-uv-threads-test.atz (and the failing variants): an llvm app checking executor-uv.atz's threaded form. A
group of four loops; four `worker` tasks, one per loop (`ex.task` onto each loop's handle), each sending its loop
index through a channel of i32 whose receiver a `main_task` on loop 0 holds (it prints the sum of the four, `sum
6`); four `square` coroutines spawned one per loop with `spawn_join`, their results received through their join
receivers (`squares 14`); a
counter behind a mutex (mutex-uv.atz) shared through an atomic shared pointer (shared-atomic-llvm.atz) that four
`bumper` tasks, one per loop, each lock and add one to a thousand times, and a second counter in a static slot
(static-llvm.atz: a mutex nobody passes around, reached through the slot's handle) they raise the same way, each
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
from ..eco_mb import p
from ..root_mode import APP, platform_let, root_mode_finish
from ..target_mb import conv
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


def module(e, mode=APP):
    err = mode[4:] if mode.startswith("err_") else None
    k = Kit(e)
    top = []
    k.bind(top)
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    tasks.bind_libs(e, k, top)
    top.append(e.let("mutexm", e.import_local("mutex", "mutex-uv.atz")))
    top.append(e.let("arcm", e.import_local("shared_atomic", "shared-atomic-llvm.atz")))
    top.append(e.let("staticm", e.import_local("static", "static-llvm.atz")))
    v = e.v
    let = e.let

    def i32(n):
        return k.num(n, "t_i32")

    def ex(name):
        return e.fld(e.v("ex"), name)

    def get(x):
        return e.call(e.fld(x, "get"), e.tup())

    def move(x):
        return e.call(e.fld(x, "move"), e.tup())

    def printf(*args):
        return e.call(k.lof("c", "printf"), e.tup(*args))

    def recv(ch, rx):
        """Awaits a receive on the receiver binding `rx` of the channel record `ch` (the body's loop `l`): the
        received option."""
        return e.call(
            e.call(
                k.lof("llvm", "await_fn"),
                e.rec(p("resume", k.lof(ch, "recv_ready")), p("result", k.lof(ch, "recv_take"))),
            ),
            e.call(k.lof(ch, "recv"), e.tup(v("l"), v(rx))),
        )

    def received(opt, none):
        """The value of the received option `opt`, `none` when the channel closed."""
        return e.match_of(opt, "__r", None, p("some", v("__r")), p("none", none))

    def li(i):
        """A fresh handle of loop `i` of the group `g` (in the staged main body)."""
        return k.lib("ex", "loop_at", v("g"), i32(i))

    # the channels: loop indices, done signals; the counter behind a mutex, shared atomically
    for name, elem in [("ch", "t_i32"), ("done", "t_i32")]:
        top.append(e.let(name, e.call(ex("channel"), e.v(elem))))
        for f in ["sender", "receiver", "send"]:
            top.append(e.let(name + "_" + f, e.fld(e.v(name), f)))
    top.append(e.let("mx", e.call(e.fld(e.v("mutexm"), "type"), e.v("t_i32"))))
    top.append(e.let("mx_t", e.fld(e.v("mx"), "type")))
    top.append(e.let("ar", e.call(e.fld(e.v("arcm"), "type"), e.v("mx_t"))))
    top.append(e.let("ar_t", e.fld(e.v("ar"), "type")))
    # a second counter in a static slot: a mutex nobody passes around
    top.append(e.let("st", e.call(e.fld(e.v("staticm"), "type"), e.v("mx_t"))))
    top.append(e.let("t_loop", e.fld(e.v("ex"), "loop")))
    main_params = ["l", "rx", "d_rx", "a"] + ["j%d" % i for i in range(LOOPS)]
    top.append(e.let("worker_fn_t", k.fn_t(["t_loop", "ch_sender", "t_i32"], "t_void")))
    top.append(e.let("square_fn_t", k.fn_t(["t_loop", "t_i32"], "t_i32")))
    top.append(e.let("bumper_fn_t", k.fn_t(["t_loop", "ar_t", "done_sender"], "t_void")))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))
    for name, text in [
        ("s_sum", "sum %d\n"),
        ("s_squares", "squares %d\n"),
        ("s_count", "count %d\n"),
        ("s_static", "static %d\n"),
        ("s_late", "late %d\n"),
    ]:
        k.text(top, name, text)

    # worker(l, tx, i): sends its index; the sender drops with the frame
    tasks.coro(
        e, k, top, "worker", ["l", "tx", "i"], "worker_fn_t", e.seq(let("__st", k.call("ch_send", v("tx"), v("i"))))
    )
    # square(l, i): a result, delivered through its join receiver
    tasks.coro(e, k, top, "square", ["l", "i"], "square_fn_t", e.seq(e.ret(k.mul(v("i"), v("i")))), spawned=False)
    top.append(e.let("sq", e.call(ex("spawn_join"), e.v("square"))))
    top.append(e.let("sq_spawn", e.fld(e.v("sq"), "spawn")))
    top.append(e.let("sq_ch", e.fld(e.v("sq"), "channel")))
    top.append(e.let("sq_receiver", e.fld(e.v("sq_ch"), "receiver")))
    top.append(e.let("square_frame_p", e.call(k.llvm("ptr"), e.fld(e.v("square"), "frame_t"))))
    # bumper(l, a, tx): BUMPS times, the shared counter and the static one each locked and raised; then the done signal
    bumper = e.seq(
        let("sh", e.call(k.lof("st", "at"), e.tup())),
        k.for_(
            "n",
            0,
            i32(BUMPS),
            "bumps",
            e.seq(let("g", e.call(k.lof("mx", "lock"), get(v("a")))), k.set(get(v("g")), k.add(get(v("g")), e.n(1)))),
            e.seq(
                let("g2", e.call(k.lof("mx", "lock"), get(v("sh")))), k.set(get(v("g2")), k.add(get(v("g2")), e.n(1)))
            ),
        ),
        let("__st", k.call("done_send", v("tx"), i32(1))),
    )
    tasks.coro(e, k, top, "bumper", ["l", "a", "tx"], "bumper_fn_t", bumper)
    # main_task: the four indices summed, the four squares summed, the four done signals, then the count
    top.append(
        e.let(
            "main_task_fn_t",
            k.fn_t(["t_loop", "ch_receiver", "done_receiver", "ar_t"] + ["sq_receiver"] * LOOPS, "t_void"),
        )
    )
    main_task = e.seq(
        let("sum", i32(0)),
        k.for_("i", 0, i32(LOOPS), "rxs", k.set(v("sum"), k.add(v("sum"), received(recv("ch", "rx"), i32(0))))),
        printf(k.cstr("s_sum"), v("sum")),
        let("squares", i32(0)),
        *[k.set(v("squares"), k.add(v("squares"), received(recv("sq_ch", "j%d" % i), i32(0)))) for i in range(LOOPS)],
        printf(k.cstr("s_squares"), v("squares")),
        k.for_("i", 0, i32(LOOPS), "dones", let("__d", received(recv("done", "d_rx"), i32(0)))),
        e.seq(let("g", e.call(k.lof("mx", "lock"), get(v("a")))), printf(k.cstr("s_count"), get(v("g")))),
        let("sh", e.call(k.lof("st", "at"), e.tup())),
        e.seq(let("g2", e.call(k.lof("mx", "lock"), get(v("sh")))), printf(k.cstr("s_static"), get(v("g2")))),
        # a sender outliving its receiver: the send is refused with e_canceled (the element dropped)
        let("tx_late", e.call(k.lof("ch", "sender_of"), v("rx"))),
        e.seq(let("__rx_gone", move(v("rx")))),
        printf(k.cstr("s_late"), k.call("ch_send", v("tx_late"), i32(9))),
    )
    tasks.coro(e, k, top, "main_task", main_params, "main_task_fn_t", main_task)

    spawns = [
        let("g", k.lib("ex", "group", i32(LOOPS))),
        *[let("l%d" % i, li(i)) for i in range(LOOPS)],
        let("rx", e.call(k.lof("ch", "new"), e.tup())),
        let("d_rx", e.call(k.lof("done", "new"), e.tup())),
        let("a", e.call(k.lof("ar", "new"), e.call(k.lof("mx", "new"), i32(0)))),
        # the static counter, filled before the threads start and taken out (dropped) once they are done
        e.call(k.lof("st", "init"), e.call(k.lof("mx", "new"), i32(0))),
    ]
    for i in range(LOOPS):
        l = v("l%d" % i)
        spawns.append(tasks.spawn(e, k, "worker", l, li(i), e.call(k.lof("ch", "sender_of"), v("rx")), i32(i)))
        # (a spawn takes the frame's address: the frame is a place, `tasks.spawn`)
        square = e.call(k.lof("square", "new"), e.tup(li(i), i32(i)))
        spawns.append(
            let("j%d" % i, k.call("sq_spawn", l, conv(e, k.lof("llvm", "addr_of"), square, k.lo("square_frame_p"))))
        )
        spawns.append(
            tasks.spawn(
                e,
                k,
                "bumper",
                l,
                li(i),
                e.call(k.lof("ar", "clone"), v("a")),
                e.call(k.lof("done", "sender_of"), v("d_rx")),
            )
        )
    spawns.append(tasks.spawn(e, k, "main_task", v("l0"), li(0), *[move(v(n)) for n in main_params[1:]]))
    if err in ("raw", "shared", "slice"):
        if err == "raw":
            top.append(e.let("bad_t", k.record_t([("p", "t_pv"), ("n", "t_i32")])))
            bad_arg = e.mb.as_(e.rec(p("p", k.null()), p("n", i32(1))), k.lo("bad_t"))
        elif err == "shared":
            top.append(e.let("sharedm", e.import_local("shared", "shared-llvm.atz")))
            top.append(e.let("bad_r", e.call(e.fld(e.v("sharedm"), "type"), e.v("t_i32"))))
            top.append(e.let("bad_t", e.fld(e.v("bad_r"), "type")))
            bad_arg = e.call(k.lof("bad_r", "new"), i32(1))
        else:
            top.append(e.let("bad_t", e.fld(e.v("ex"), "span")))
            bad_arg = e.mb.as_(e.tup(k.null("t_pu8"), k.num(0, "t_usize")), k.lo("ex_str_of"))
        top.append(e.let("bad_fn_t", k.fn_t(["t_loop", "bad_t"], "t_void")))
        tasks.coro(e, k, top, "bad", ["l", "x"], "bad_fn_t", e.seq())
        spawns.append(tasks.spawn(e, k, "bad", v("l1"), li(1), bad_arg))
    if err == "borrow":
        top.append(e.let("lt", e.import_local("lifetimes", "lifetimes.atz")))
        top.append(e.let("i32_mut", e.call(e.fld(v("lt"), "mut_type"), v("t_i32"))))
        top.append(e.let("bad_fn_t", k.fn_t(["t_loop", "i32_mut"], "t_void")))
        tasks.coro(e, k, top, "bad", ["l", "m"], "bad_fn_t", e.seq(k.set(v("m"), k.add(v("m"), e.n(1)))))
        spawns.extend([let("q", i32(1)), tasks.spawn(e, k, "bad", v("l1"), li(1), v("q"))])
    if err == "chan_raw":
        top.append(e.let("bad_t", k.record_t([("p", "t_pv"), ("n", "t_i32")])))
        top.append(e.let("bad_ch", e.call(ex("channel"), e.v("bad_t"))))
    if err == "arc_raw":
        top.append(e.let("bad_t", k.record_t([("p", "t_pv"), ("n", "t_i32")])))
        top.append(e.let("bad_mx", e.call(e.fld(e.v("mutexm"), "type"), e.v("bad_t"))))
        top.append(e.let("bad_ar", e.call(e.fld(e.v("arcm"), "type"), e.fld(e.v("bad_mx"), "type"))))
    if err == "arc_sender":
        top.append(e.let("bad_ar", e.call(e.fld(e.v("arcm"), "type"), e.v("ch_sender"))))
    if err == "join_throws":
        top.append(
            e.let(
                "throw_fn_t",
                e.call(
                    k.llvm("fn_throws"),
                    e.rec(p("params", e.tup(v("t_loop"), v("t_i32"))), p("ret", v("t_i32")), p("throws", v("t_i32"))),
                ),
            )
        )
        tasks.coro(
            e, k, top, "bad", ["l", "n"], "throw_fn_t", e.seq(e.call(k.lof("llvm", "throw"), v("n"))), spawned=False
        )
        top.append(e.let("bad_sj", e.call(ex("spawn_join"), e.v("bad"))))
    if err == "guard":
        # a mutex guard live across a suspension (an awaited sleep): refused at the suspension
        top.append(e.let("bad_fn_t", k.fn_t(["t_loop", "ar_t"], "t_void")))
        tasks.coro(
            e,
            k,
            top,
            "bad",
            ["l", "a"],
            "bad_fn_t",
            e.seq(
                let("g", e.call(k.lof("mx", "lock"), get(v("a")))),
                e.call(
                    e.call(
                        k.lof("llvm", "await_fn"),
                        e.rec(p("resume", k.lof("ex", "op_ready")), p("result", k.lof("ex", "op_take"))),
                    ),
                    k.lib("ex", "sleep", v("l"), k.num(10, "t_u64")),
                ),
                k.set(get(v("g")), k.add(get(v("g")), e.n(1))),
            ),
        )
        spawns.append(tasks.spawn(e, k, "bad", v("l1"), li(1), e.call(k.lof("ar", "clone"), v("a"))))
    if err == "guard_temp":
        # the guard an unnamed intermediate of the statement that suspends: the lock's result and an awaited sleep as
        # the arguments of one call taking the guard by value
        top.append(e.let("mx_guard", e.fld(e.v("mx"), "guard")))
        top.append(e.let("bad_fn_t", k.fn_t(["t_loop", "ar_t"], "t_void")))
        k.dep(top, "hold", ["g", "n"], ["mx_guard", "t_i32"], "t_void", k.set(get(v("g")), k.add(get(v("g")), v("n"))))
        tasks.coro(
            e,
            k,
            top,
            "bad",
            ["l", "a"],
            "bad_fn_t",
            e.seq(
                k.call(
                    "hold",
                    e.call(k.lof("mx", "lock"), get(v("a"))),
                    k.numc(
                        e.call(
                            e.call(
                                k.lof("llvm", "await_fn"),
                                e.rec(p("resume", k.lof("ex", "op_ready")), p("result", k.lof("ex", "op_take"))),
                            ),
                            k.lib("ex", "sleep", v("l"), k.num(10, "t_u64")),
                        ),
                        "t_i32",
                    ),
                )
            ),
        )
        spawns.append(tasks.spawn(e, k, "bad", v("l1"), li(1), e.call(k.lof("ar", "clone"), v("a"))))
    if err == "static":
        # a static of a record holding a raw pointer: not shareable between threads
        top.append(e.let("bad_t", k.record_t([("p", "t_pv"), ("n", "t_i32")])))
        top.append(e.let("bad_st", e.call(e.fld(e.v("staticm"), "type"), e.v("bad_t"))))
    if err == "join_raw":
        top.append(e.let("bad_t", k.record_t([("p", "t_pv"), ("n", "t_i32")])))
        top.append(e.let("raw_fn_t", k.fn_t(["t_loop", "t_i32"], "bad_t")))
        tasks.coro(
            e,
            k,
            top,
            "bad",
            ["l", "n"],
            "raw_fn_t",
            e.seq(e.ret(e.mb.as_(e.rec(p("p", k.null()), p("n", v("n"))), k.lo("bad_t")))),
            spawned=False,
        )
        top.append(e.let("bad_sj", e.call(ex("spawn_join"), e.v("bad"))))
    if err == "task_stream":
        top.append(e.let("ex_stream", e.fld(e.v("ex"), "stream")))
        top.append(e.let("bad_fn_t", k.fn_t(["t_loop", "ex_stream"], "t_void")))
        tasks.coro(e, k, top, "bad", ["l", "s"], "bad_fn_t", e.seq())
        spawns.append(tasks.spawn(e, k, "bad", v("l1"), li(1), k.lib("ex", "tcp_new", v("l1"))))
    if err == "join_void":
        top.append(e.let("void_fn_t", k.fn_t(["t_loop", "t_i32"], "t_void")))
        tasks.coro(e, k, top, "bad", ["l", "n"], "void_fn_t", e.seq(), spawned=False)
        top.append(e.let("bad_sj", e.call(ex("spawn_join"), e.v("bad"))))
    body = tasks.main_body(
        e,
        k,
        *spawns,
        let("left", k.lib("ex", "run", v("g"))),
        let("__taken", e.call(k.lof("st", "take"), e.tup())),
        e.mb.return_to("main", v("left")),
    )
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(p("mod", v("ll")), p("params", e.tup()), p("ty", v("main_fn_t")), p("body", e.stage(body))),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("platform"), v("ll")))
    return top
