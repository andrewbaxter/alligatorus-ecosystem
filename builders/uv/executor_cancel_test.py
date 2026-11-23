"""executor-uv-cancel-test.atz (and its failing variant): an llvm app checking cancellation, deadlines and the
executor's teardown, over pipes. Four runs:

- `holder` writes a byte into a pipe and waits on an event nobody sets: `run` returns 1 (one task left, nothing to
  wake it) after destroying it, which closes its stream;
- `reader` reads that byte and then the end of the pipe (the holder's stream was closed by the teardown), drops a
  pending 60 s sleep and a pending signal (both cancelled, so nothing keeps the run waiting), drops an event wait
  after a second waiter got `uv.e_busy` (the event then completes the next wait), drops a pending read and reads
  again (the stream is free), times out a read and a sleep, sees a long deadline pass without effect and a later
  deadline replace an earlier one, takes two deliveries of one signal from a watch, writes an owned buffer without
  a copy and a byte under a deadline, drops a pending file read and a pending realpath (both cancelled on the
  thread pool, the file closing after them) and an unawaited stdout write;
- `stopper` stops the executor while `forever` sleeps in a loop holding a pipe's write end: `run` returns 0;
- `eof` reads that pipe's end (the teardown closed `forever`'s stream).

The exit status is the failed checks. ERR_PENDING_STREAM moves a stream out while a read on it is pending, which must
fail to compile."""

from ..collections import vec
from ..eco_mb import p
from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish
from . import tasks

ERR_PENDING_STREAM = "err_pending_stream"


def module(e, mode=APP):
    k = Kit(e)
    top = []
    k.bind(top)
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    tasks.bind_libs(e, k, top)
    top.append(e.let("t_event", e.fld(e.v("ex"), "event")))
    top.append(e.let("t_loop", e.fld(e.v("ex"), "loop")))
    top.append(e.let("vec", e.import_local("vec", "vec-llvm.atz")))
    # the descriptor pairs `pipe` fills are vec storage handed to libc: the sys-only key (registry.py SYS_IMPORTERS)
    top.append(e.let("vec_sys", e.import_local("vec_sys", vec.FILE_SYS)))
    top.append(e.let("vec_data_key", e.fld(e.v("vec_sys"), "data_key")))
    # the pipes' descriptors: an owned i32 vec (`pipe` fills two at a time through its `data`), dropped at the end
    top.append(e.let("ints_new", e.fld(e.call(e.fld(e.v("vec"), "type"), e.v("t_i32")), "new")))
    top.append(e.let("holder_fn_t", k.fn_t(["t_loop", "t_event", "t_i32"], "t_void")))
    top.append(e.let("reader_fn_t", k.fn_t(["t_loop", "t_event", "t_i32", "t_i32", "t_i32"], "t_void")))
    top.append(e.let("stopper_fn_t", k.fn_t(["t_loop", "t_i32"], "t_void")))
    top.append(e.let("fd_fn_t", k.fn_t(["t_loop", "t_i32"], "t_void")))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))
    for name, text in [
        ("s_x", "x"),
        ("s_y", "y"),
        ("s_holding", "holding\n"),
        ("s_reader", "reader done\n"),
        ("s_stopping", "stopping\n"),
        ("s_done", "done\n"),
        ("s_bad", "check failed\n"),
        ("s_dot", "."),
        ("s_unawaited", "unawaited\n"),
    ]:
        k.text(top, name, text)
    top.append(e.let("fails", e.call(k.llvm("alloc_dep"), e.rec(p("name", e.s("fails")), p("ty", e.v("t_i32"))))))
    v = e.v
    let = e.let
    io = tasks.Io(e, k)

    def fails():
        return k.at(k.gptr("fails"))

    def check(cond):
        return k.if_(e.not_(cond), k.set(fails(), k.add(fails(), e.n(1))), io.print_("s_bad"))

    def count(cond):
        """`check` outside a task: no printing."""
        return k.if_(e.not_(cond), k.set(fails(), k.add(fails(), e.n(1))))

    def u64(n):
        return k.num(n, "t_u64")

    def usize(n):
        return k.num(n, "t_usize")

    def i32(n):
        return k.num(n, "t_i32")

    def pipe_stream(name, fd):
        return [let(name, io.ex("pipe_new", v("l"))), io.ex("pipe_open", v(name), fd)]

    def write(stream, text):
        """Writes the first byte of the text dependency `text` to `stream` (awaited)."""
        return e.seq(let("__wb", io.text_buf(text)), io.await_op(io.ex("write", stream, v("__wb"), usize(0), usize(1))))

    def move(name):
        return e.call(e.fld(v(name), "move"), e.tup())

    holder = e.seq(
        *pipe_stream("w", v("wfd")),
        write(v("w"), "s_x"),
        io.print_("s_holding"),
        io.event_wait(v("ev")),
    )
    tasks.coro(e, k, top, "holder", ["l", "ev", "wfd"], "holder_fn_t", holder, local=True)

    usr1 = k.lof("uv", "sig_usr1")
    reader = e.seq(
        *pipe_stream("r", v("rfd")),
        let("buf", io.ex("buf_new", usize(16))),
        check(k.eq(io.read(v("r"), v("buf"), usize(0), usize(16)), e.n(1))),
        check(k.eq(io.read(v("r"), v("buf"), usize(0), usize(16)), k.lof("uv", "e_eof"))),
        # Dropped while pending: their handles close, so nothing waits for them.
        e.seq(let("s1", io.ex("sleep", v("l"), u64(60000))), let("s2", io.ex("signal", v("l"), usr1))),
        e.seq(
            let("w1", io.ex("event_wait", v("l"), v("ev"))),
            check(k.eq(io.event_wait(v("ev")), k.lof("uv", "e_busy"))),
        ),
        io.ex("event_set", v("ev")),
        check(k.eq(io.event_wait(v("ev")), e.n(0))),
        *pipe_stream("r2", v("r2fd")),
        *pipe_stream("w2", v("w2fd")),
        e.seq(let("held", io.ex("read", v("r2"), v("buf"), usize(0), usize(16)))),
        *(
            [
                # The stream moved out while a read on it is pending: a compile error.
                let("held2", io.ex("read", v("r2"), v("buf"), usize(0), usize(16))),
                let("stolen", move("r2")),
            ]
            if mode == ERR_PENDING_STREAM
            else []
        ),
        check(k.eq(io.read_within(v("r2"), v("buf"), usize(0), usize(16), u64(50)), k.lof("uv", "e_timedout"))),
        write(v("w2"), "s_y"),
        check(k.eq(io.read(v("r2"), v("buf"), usize(0), usize(16)), e.n(1))),
        check(k.eq(k.m(v("buf"), "at", usize(0)), e.n(ord("y")))),
        check(
            k.eq(io.await_op(io.ex("timeout", io.ex("sleep", v("l"), u64(5000)), u64(50))), k.lof("uv", "e_timedout"))
        ),
        check(k.eq(io.await_op(io.ex("timeout", io.ex("sleep", v("l"), u64(10)), u64(1000))), e.n(0))),
        # a later deadline replaces the earlier one
        check(
            k.eq(
                io.await_op(io.ex("timeout", io.ex("timeout", io.ex("sleep", v("l"), u64(5000)), u64(2000)), u64(50))),
                k.lof("uv", "e_timedout"),
            )
        ),
        # a write under a deadline that completes
        let("xb", io.text_buf("s_x")),
        check(
            k.eq(io.await_op(io.ex("timeout", io.ex("write", v("w2"), v("xb"), usize(0), usize(1)), u64(1000))), e.n(0))
        ),
        check(k.eq(io.read(v("r2"), v("buf"), usize(0), usize(16)), e.n(1))),
        # file operations dropped while the thread pool may run them: cancelled, the file closing after them
        e.seq(
            let("dot", io.text_buf("s_dot")),
            let(
                "df",
                e.match_of(
                    io.open(v("dot"), k.lof("uv", "o_rdonly"), i32(0)),
                    "f",
                    None,
                    p("file", e.call(e.fld(v("f"), "move"), e.tup())),
                    p("err", e.seq(check(e.b(False)), e.call(k.lof("llvm", "trap"), e.tup()))),
                ),
            ),
            e.seq(
                # each fills its own buffer: two operations filling one buffer at once is refused (each loans it
                # mutably)
                let("pbuf", io.ex("buf_new", usize(4096))),
                let("pr", io.ex("fs_read", v("df"), v("buf"), usize(0), usize(16), k.num(0, "t_i64"))),
                let("pp", io.ex("fs_realpath", v("l"), v("dot"), v("pbuf"))),
            ),
        ),
        # an open never taken closes with its operation
        e.seq(
            let("dot2", io.text_buf("s_dot")),
            let("un", io.ex("fs_open", v("l"), v("dot2"), k.lof("uv", "o_rdonly"), i32(0))),
        ),
        # a stdout write never awaited still goes out
        e.seq(
            let("swb", io.text_buf("s_unawaited")),
            let("sw0", io.ex("stdout_write", v("l"), v("swb"), usize(0), k.num(k.clen("s_unawaited"), "t_usize"))),
        ),
        let("sw", io.ex("signal_watch_new", v("l"), usr1)),
        k.lib("c_linux", "raise", usr1),
        k.lib("c_linux", "raise", usr1),
        check(k.eq(io.await_op(io.ex("signal_next", v("sw"))), usr1)),
        check(k.eq(io.await_op(io.ex("signal_next", v("sw"))), usr1)),
        let("ob", io.ex("buf_new", usize(4))),
        k.set(k.m(v("ob"), "at", usize(0)), k.num(ord("z"), "t_u8")),
        check(k.eq(io.await_op(io.ex("write_own", v("w2"), move("ob"), usize(1))), e.n(0))),
        check(k.eq(io.read(v("r2"), v("buf"), usize(0), usize(16)), e.n(1))),
        check(k.eq(k.m(v("buf"), "at", usize(0)), e.n(ord("z")))),
        io.print_("s_reader"),
    )
    tasks.coro(e, k, top, "reader", ["l", "ev", "rfd", "r2fd", "w2fd"], "reader_fn_t", reader, local=True)

    stopper = e.seq(
        io.await_op(io.ex("sleep", v("l"), u64(50))),
        io.print_("s_stopping"),
        io.ex("stop", v("l")),
    )
    tasks.coro(e, k, top, "stopper", ["l", "n"], "stopper_fn_t", stopper, local=True)
    forever = e.seq(
        *pipe_stream("w", v("fd")),
        let("i", i32(0)),
        k.loop("ticks", io.await_op(io.ex("sleep", v("l"), u64(20))), k.set(v("i"), k.add(v("i"), e.n(1)))),
    )
    tasks.coro(e, k, top, "forever", ["l", "fd"], "fd_fn_t", forever, local=True)
    eof = e.seq(
        *pipe_stream("r", v("fd")),
        let("buf", io.ex("buf_new", usize(4))),
        check(k.eq(io.read(v("r"), v("buf"), usize(0), usize(4)), k.lof("uv", "e_eof"))),
        io.print_("s_done"),
    )
    tasks.coro(e, k, top, "eof", ["l", "fd"], "fd_fn_t", eof, local=True)

    def l0():
        return io.ex("loop_clone", v("l0"))

    def fd(i):
        return k.m(v("fds"), "at", usize(i))

    def fds_at(i):
        """The pointer to descriptor `i` in the vec's storage: a `pipe` call's pair."""
        return k.cast(k.add(e.mb.field(v("fds"), k.lo("vec_data_key")), e.n(i)), "t_pv")

    body = tasks.main_body(
        e,
        k,
        k.set(fails(), i32(0)),
        let("fds", k.call("ints_new", e.tup())),
        k.m(v("fds"), "zeroed", usize(6)),
        k.lib("c_linux", "pipe", fds_at(0)),
        k.lib("c_linux", "pipe", fds_at(2)),
        k.lib("c_linux", "pipe", fds_at(4)),
        let("g", io.ex("group", i32(1))),
        let("l0", io.ex("loop_at", v("g"), i32(0))),
        let("ev", io.ex("event_new", e.tup())),
        tasks.spawn(e, k, "holder", v("l0"), l0(), io.ex("event_clone", v("ev")), fd(1)),
        count(k.eq(io.ex("run", v("g")), e.n(1))),
        tasks.spawn(e, k, "reader", v("l0"), l0(), io.ex("event_clone", v("ev")), fd(0), fd(2), fd(3)),
        count(k.eq(io.ex("run", v("g")), e.n(0))),
        tasks.spawn(e, k, "stopper", v("l0"), l0(), i32(0)),
        tasks.spawn(e, k, "forever", v("l0"), l0(), fd(5)),
        count(k.eq(io.ex("run", v("g")), e.n(0))),
        tasks.spawn(e, k, "eof", v("l0"), l0(), fd(4)),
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
