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
from ..eco_mb import entry
from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish
from . import tasks

ERR_PENDING_STREAM = "err_pending_stream"


def module(builder, mode=APP):
    k = Kit(builder)
    top = []
    k.bind(top)
    top.append(builder.let("ll", builder.call(k.llvm("new"), builder.tuple())))
    tasks.bind_libs(builder, k, top)
    top.append(builder.let("t_event", builder.field(builder.use("ex"), "event")))
    top.append(builder.let("vec", builder.import_local("vec", "vec-llvm.atz")))
    # the descriptor pairs `pipe` fills are vec storage handed to libc: the sys-only key (registry.py SYS_IMPORTERS)
    top.append(builder.let("vec_sys", builder.import_local("vec_sys", vec.FILE_SYS)))
    top.append(builder.let("vec_data_key", builder.field(builder.use("vec_sys"), "data_key")))
    # the pipes' descriptors: an owned i32 vec (`pipe` fills two at a time through its `data`), dropped at the end
    top.append(
        builder.let(
            "ints_new",
            builder.field(builder.call(builder.field(builder.use("vec"), "type"), builder.use("t_i32")), "new"),
        )
    )
    top.append(builder.let("holder_fn_t", k.fn_t(["t_event", "t_i32"], "t_void")))
    top.append(builder.let("reader_fn_t", k.fn_t(["t_event", "t_i32", "t_i32", "t_i32"], "t_void")))
    top.append(builder.let("stopper_fn_t", k.fn_t(["t_i32"], "t_void")))
    top.append(builder.let("fd_fn_t", k.fn_t(["t_i32"], "t_void")))
    top.append(builder.let("main_fn_t", k.fn_t([], "t_i32")))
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

    def check(cond):
        return k.if_(builder.not_(cond), k.set(fails(), k.add(fails(), builder.number(1))), io.print_("s_bad"))

    def count(cond):
        """`check` outside a task: no printing."""
        return k.if_(builder.not_(cond), k.set(fails(), k.add(fails(), builder.number(1))))

    def u64(n):
        return k.num(n, "t_u64")

    def usize(n):
        return k.num(n, "t_usize")

    def i32(n):
        return k.num(n, "t_i32")

    def pipe_stream(name, fd):
        return [let(name, io.ex("pipe_new", builder.tuple())), io.ex("pipe_open", v(name), fd)]

    def write(stream, text):
        """Writes the first byte of the text dependency `text` to `stream` (awaited)."""
        return builder.sequence(
            let("__wb", io.text_buf(text)), io.await_op(io.ex("write", stream, v("__wb"), usize(0), usize(1)))
        )

    def move(name):
        return builder.call(builder.field(v(name), "move"), builder.tuple())

    holder = builder.sequence(
        *pipe_stream("w", v("wfd")),
        write(v("w"), "s_x"),
        io.print_("s_holding"),
        io.event_wait(v("ev")),
    )
    tasks.coro(builder, k, top, "holder", ["ev", "wfd"], "holder_fn_t", holder)

    usr1 = k.lof("uv", "sig_usr1")
    reader = builder.sequence(
        *pipe_stream("r", v("rfd")),
        let("buf", io.ex("buf_new", usize(16))),
        check(k.eq(io.read(v("r"), v("buf"), usize(0), usize(16)), builder.number(1))),
        check(k.eq(io.read(v("r"), v("buf"), usize(0), usize(16)), k.lof("uv", "e_eof"))),
        # Dropped while pending: their handles close, so nothing waits for them.
        builder.sequence(let("s1", io.ex("sleep", u64(60000))), let("s2", io.ex("signal", usr1))),
        builder.sequence(
            let("w1", io.ex("event_wait", v("ev"))),
            check(k.eq(io.event_wait(v("ev")), k.lof("uv", "e_busy"))),
        ),
        io.ex("event_set", v("ev")),
        check(k.eq(io.event_wait(v("ev")), builder.number(0))),
        *pipe_stream("r2", v("r2fd")),
        *pipe_stream("w2", v("w2fd")),
        builder.sequence(let("held", io.ex("read", v("r2"), v("buf"), usize(0), usize(16)))),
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
        check(k.eq(io.read(v("r2"), v("buf"), usize(0), usize(16)), builder.number(1))),
        check(k.eq(k.m(v("buf"), "at", usize(0)), builder.number(ord("y")))),
        check(k.eq(io.await_op(io.ex("timeout", io.ex("sleep", u64(5000)), u64(50))), k.lof("uv", "e_timedout"))),
        check(k.eq(io.await_op(io.ex("timeout", io.ex("sleep", u64(10)), u64(1000))), builder.number(0))),
        # a later deadline replaces the earlier one
        check(
            k.eq(
                io.await_op(io.ex("timeout", io.ex("timeout", io.ex("sleep", u64(5000)), u64(2000)), u64(50))),
                k.lof("uv", "e_timedout"),
            )
        ),
        # a write under a deadline that completes
        let("xb", io.text_buf("s_x")),
        check(
            k.eq(
                io.await_op(io.ex("timeout", io.ex("write", v("w2"), v("xb"), usize(0), usize(1)), u64(1000))),
                builder.number(0),
            )
        ),
        check(k.eq(io.read(v("r2"), v("buf"), usize(0), usize(16)), builder.number(1))),
        # file operations dropped while the thread pool may run them: cancelled, the file closing after them
        builder.sequence(
            let("dot", io.text_buf("s_dot")),
            let(
                "df",
                builder.match_of(
                    io.open(v("dot"), k.lof("uv", "o_rdonly"), i32(0)),
                    "f",
                    None,
                    entry("file", builder.call(builder.field(v("f"), "move"), builder.tuple())),
                    entry(
                        "err",
                        builder.sequence(
                            check(builder.boolean(False)), builder.call(k.lof("llvm", "trap"), builder.tuple())
                        ),
                    ),
                ),
            ),
            builder.sequence(
                # each fills its own buffer: two operations filling one buffer at once is refused (each loans it
                # mutably)
                let("pbuf", io.ex("buf_new", usize(4096))),
                let("pr", io.ex("fs_read", v("df"), v("buf"), usize(0), usize(16), k.num(0, "t_i64"))),
                let("pp", io.ex("fs_realpath", v("dot"), v("pbuf"))),
            ),
        ),
        # an open never taken closes with its operation
        builder.sequence(
            let("dot2", io.text_buf("s_dot")),
            let("un", io.ex("fs_open", v("dot2"), k.lof("uv", "o_rdonly"), i32(0))),
        ),
        # a stdout write never awaited still goes out
        builder.sequence(
            let("swb", io.text_buf("s_unawaited")),
            let("sw0", io.ex("stdout_write", v("swb"), usize(0), k.num(k.clen("s_unawaited"), "t_usize"))),
        ),
        let("sw", io.ex("signal_watch_new", usr1)),
        k.lib("c_linux", "raise", usr1),
        k.lib("c_linux", "raise", usr1),
        check(k.eq(io.await_op(io.ex("signal_next", v("sw"))), usr1)),
        check(k.eq(io.await_op(io.ex("signal_next", v("sw"))), usr1)),
        let("ob", io.ex("buf_new", usize(4))),
        k.set(k.m(v("ob"), "at", usize(0)), k.num(ord("z"), "t_u8")),
        check(k.eq(io.await_op(io.ex("write_own", v("w2"), move("ob"), usize(1))), builder.number(0))),
        check(k.eq(io.read(v("r2"), v("buf"), usize(0), usize(16)), builder.number(1))),
        check(k.eq(k.m(v("buf"), "at", usize(0)), builder.number(ord("z")))),
        io.print_("s_reader"),
    )
    tasks.coro(builder, k, top, "reader", ["ev", "rfd", "r2fd", "w2fd"], "reader_fn_t", reader)

    stopper = builder.sequence(
        io.await_op(io.ex("sleep", u64(50))),
        io.print_("s_stopping"),
        io.ex("stop", builder.tuple()),
    )
    tasks.coro(builder, k, top, "stopper", ["n"], "stopper_fn_t", stopper)
    forever = builder.sequence(
        *pipe_stream("w", v("fd")),
        let("i", i32(0)),
        k.loop("ticks", io.await_op(io.ex("sleep", u64(20))), k.set(v("i"), k.add(v("i"), builder.number(1)))),
    )
    tasks.coro(builder, k, top, "forever", ["fd"], "fd_fn_t", forever)
    eof = builder.sequence(
        *pipe_stream("r", v("fd")),
        let("buf", io.ex("buf_new", usize(4))),
        check(k.eq(io.read(v("r"), v("buf"), usize(0), usize(4)), k.lof("uv", "e_eof"))),
        io.print_("s_done"),
    )
    tasks.coro(builder, k, top, "eof", ["fd"], "fd_fn_t", eof)

    def fd(i):
        return k.m(v("fds"), "at", usize(i))

    def fds_at(i):
        """The pointer to descriptor `i` in the vec's storage: a `pipe` call's pair."""
        return k.cast(k.add(builder.module_builder.field(v("fds"), k.lo("vec_data_key")), builder.number(i)), "t_pv")

    body = tasks.main_body(
        builder,
        k,
        k.set(fails(), i32(0)),
        let("fds", k.call("ints_new", builder.tuple())),
        k.m(v("fds"), "zeroed", usize(6)),
        k.lib("c_linux", "pipe", fds_at(0)),
        k.lib("c_linux", "pipe", fds_at(2)),
        k.lib("c_linux", "pipe", fds_at(4)),
        let("ev", io.ex("event_new", builder.tuple())),
        tasks.spawn(builder, k, "holder", io.ex("event_clone", v("ev")), fd(1)),
        count(k.eq(io.ex("run", builder.tuple()), builder.number(1))),
        tasks.spawn(builder, k, "reader", io.ex("event_clone", v("ev")), fd(0), fd(2), fd(3)),
        count(k.eq(io.ex("run", builder.tuple()), builder.number(0))),
        tasks.spawn(builder, k, "stopper", i32(0)),
        tasks.spawn(builder, k, "forever", fd(5)),
        count(k.eq(io.ex("run", builder.tuple()), builder.number(0))),
        tasks.spawn(builder, k, "eof", fd(4)),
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
