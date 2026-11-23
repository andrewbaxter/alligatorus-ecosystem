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
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("ll", builder.call(kit.llvm("new"), builder.tuple())))
    tasks.bind_libs(builder, kit, top)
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
    top.append(builder.let("holder_fn_t", kit.fn_t(["t_event", "t_i32"], "t_void")))
    top.append(builder.let("reader_fn_t", kit.fn_t(["t_event", "t_i32", "t_i32", "t_i32"], "t_void")))
    top.append(builder.let("stopper_fn_t", kit.fn_t(["t_i32"], "t_void")))
    top.append(builder.let("fd_fn_t", kit.fn_t(["t_i32"], "t_void")))
    top.append(builder.let("main_fn_t", kit.fn_t([], "t_i32")))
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
        kit.text(top, name, text)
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

    def check(condition):
        return kit.if_(
            builder.not_(condition), kit.set(fails(), kit.add(fails(), builder.number(1))), io.print_("s_bad")
        )

    def count(condition):
        """`check` outside a task: no printing."""
        return kit.if_(builder.not_(condition), kit.set(fails(), kit.add(fails(), builder.number(1))))

    def u64(value):
        return kit.num(value, "t_u64")

    def usize(value):
        return kit.num(value, "t_usize")

    def i32(value):
        return kit.num(value, "t_i32")

    def pipe_stream(name, descriptor):
        return [let(name, io.ex("pipe_new", builder.tuple())), io.ex("pipe_open", use(name), descriptor)]

    def write(stream, text):
        """Writes the first byte of the text dependency `text` to `stream` (awaited)."""
        return builder.sequence(
            let("__wb", io.text_buf(text)), io.await_op(io.ex("write", stream, use("__wb"), usize(0), usize(1)))
        )

    def move(name):
        return builder.call(builder.field(use(name), "move"), builder.tuple())

    holder = builder.sequence(
        *pipe_stream("w", use("wfd")),
        write(use("w"), "s_x"),
        io.print_("s_holding"),
        io.event_wait(use("ev")),
    )
    tasks.coro(builder, kit, top, "holder", ["ev", "wfd"], "holder_fn_t", holder)

    user_signal_1 = kit.lof("uv", "sig_usr1")
    reader = builder.sequence(
        *pipe_stream("r", use("rfd")),
        let("buf", io.ex("buf_new", usize(16))),
        check(kit.eq(io.read(use("r"), use("buf"), usize(0), usize(16)), builder.number(1))),
        check(kit.eq(io.read(use("r"), use("buf"), usize(0), usize(16)), kit.lof("uv", "e_eof"))),
        # Dropped while pending: their handles close, so nothing waits for them.
        builder.sequence(let("s1", io.ex("sleep", u64(60000))), let("s2", io.ex("signal", user_signal_1))),
        builder.sequence(
            let("w1", io.ex("event_wait", use("ev"))),
            check(kit.eq(io.event_wait(use("ev")), kit.lof("uv", "e_busy"))),
        ),
        io.ex("event_set", use("ev")),
        check(kit.eq(io.event_wait(use("ev")), builder.number(0))),
        *pipe_stream("r2", use("r2fd")),
        *pipe_stream("w2", use("w2fd")),
        builder.sequence(let("held", io.ex("read", use("r2"), use("buf"), usize(0), usize(16)))),
        *(
            [
                # The stream moved out while a read on it is pending: a compile error.
                let("held2", io.ex("read", use("r2"), use("buf"), usize(0), usize(16))),
                let("stolen", move("r2")),
            ]
            if mode == ERR_PENDING_STREAM
            else []
        ),
        check(kit.eq(io.read_within(use("r2"), use("buf"), usize(0), usize(16), u64(50)), kit.lof("uv", "e_timedout"))),
        write(use("w2"), "s_y"),
        check(kit.eq(io.read(use("r2"), use("buf"), usize(0), usize(16)), builder.number(1))),
        check(kit.eq(kit.m(use("buf"), "at", usize(0)), builder.number(ord("y")))),
        check(kit.eq(io.await_op(io.ex("timeout", io.ex("sleep", u64(5000)), u64(50))), kit.lof("uv", "e_timedout"))),
        check(kit.eq(io.await_op(io.ex("timeout", io.ex("sleep", u64(10)), u64(1000))), builder.number(0))),
        # a later deadline replaces the earlier one
        check(
            kit.eq(
                io.await_op(io.ex("timeout", io.ex("timeout", io.ex("sleep", u64(5000)), u64(2000)), u64(50))),
                kit.lof("uv", "e_timedout"),
            )
        ),
        # a write under a deadline that completes
        let("xb", io.text_buf("s_x")),
        check(
            kit.eq(
                io.await_op(io.ex("timeout", io.ex("write", use("w2"), use("xb"), usize(0), usize(1)), u64(1000))),
                builder.number(0),
            )
        ),
        check(kit.eq(io.read(use("r2"), use("buf"), usize(0), usize(16)), builder.number(1))),
        # file operations dropped while the thread pool may run them: cancelled, the file closing after them
        builder.sequence(
            let("dot", io.text_buf("s_dot")),
            let(
                "df",
                builder.match_of(
                    io.open(use("dot"), kit.lof("uv", "o_rdonly"), i32(0)),
                    "f",
                    None,
                    entry("file", builder.call(builder.field(use("f"), "move"), builder.tuple())),
                    entry(
                        "err",
                        builder.sequence(
                            check(builder.boolean(False)), builder.call(kit.lof("llvm", "trap"), builder.tuple())
                        ),
                    ),
                ),
            ),
            builder.sequence(
                # each fills its own buffer: two operations filling one buffer at once is refused (each loans it
                # mutably)
                let("pbuf", io.ex("buf_new", usize(4096))),
                let("pr", io.ex("fs_read", use("df"), use("buf"), usize(0), usize(16), kit.num(0, "t_i64"))),
                let("pp", io.ex("fs_realpath", use("dot"), use("pbuf"))),
            ),
        ),
        # an open never taken closes with its operation
        builder.sequence(
            let("dot2", io.text_buf("s_dot")),
            let("un", io.ex("fs_open", use("dot2"), kit.lof("uv", "o_rdonly"), i32(0))),
        ),
        # a stdout write never awaited still goes out
        builder.sequence(
            let("swb", io.text_buf("s_unawaited")),
            let("sw0", io.ex("stdout_write", use("swb"), usize(0), kit.num(kit.clen("s_unawaited"), "t_usize"))),
        ),
        let("sw", io.ex("signal_watch_new", user_signal_1)),
        kit.lib("c_linux", "raise", user_signal_1),
        kit.lib("c_linux", "raise", user_signal_1),
        check(kit.eq(io.await_op(io.ex("signal_next", use("sw"))), user_signal_1)),
        check(kit.eq(io.await_op(io.ex("signal_next", use("sw"))), user_signal_1)),
        let("ob", io.ex("buf_new", usize(4))),
        kit.set(kit.m(use("ob"), "at", usize(0)), kit.num(ord("z"), "t_u8")),
        check(kit.eq(io.await_op(io.ex("write_own", use("w2"), move("ob"), usize(1))), builder.number(0))),
        check(kit.eq(io.read(use("r2"), use("buf"), usize(0), usize(16)), builder.number(1))),
        check(kit.eq(kit.m(use("buf"), "at", usize(0)), builder.number(ord("z")))),
        io.print_("s_reader"),
    )
    tasks.coro(builder, kit, top, "reader", ["ev", "rfd", "r2fd", "w2fd"], "reader_fn_t", reader)

    stopper = builder.sequence(
        io.await_op(io.ex("sleep", u64(50))),
        io.print_("s_stopping"),
        io.ex("stop", builder.tuple()),
    )
    tasks.coro(builder, kit, top, "stopper", ["n"], "stopper_fn_t", stopper)
    forever = builder.sequence(
        *pipe_stream("w", use("fd")),
        let("i", i32(0)),
        kit.loop(
            "ticks", io.await_op(io.ex("sleep", u64(20))), kit.set(use("i"), kit.add(use("i"), builder.number(1)))
        ),
    )
    tasks.coro(builder, kit, top, "forever", ["fd"], "fd_fn_t", forever)
    end_of_file = builder.sequence(
        *pipe_stream("r", use("fd")),
        let("buf", io.ex("buf_new", usize(4))),
        check(kit.eq(io.read(use("r"), use("buf"), usize(0), usize(4)), kit.lof("uv", "e_eof"))),
        io.print_("s_done"),
    )
    tasks.coro(builder, kit, top, "eof", ["fd"], "fd_fn_t", end_of_file)

    def descriptor_at(i):
        return kit.m(use("fds"), "at", usize(i))

    def descriptors_at(i):
        """The pointer to descriptor `i` in the vec's storage: a `pipe` call's pair."""
        return kit.cast(
            kit.add(builder.module_builder.field(use("fds"), kit.lo("vec_data_key")), builder.number(i)), "t_pv"
        )

    body = tasks.main_body(
        builder,
        kit,
        kit.set(fails(), i32(0)),
        let("fds", kit.call("ints_new", builder.tuple())),
        kit.m(use("fds"), "zeroed", usize(6)),
        kit.lib("c_linux", "pipe", descriptors_at(0)),
        kit.lib("c_linux", "pipe", descriptors_at(2)),
        kit.lib("c_linux", "pipe", descriptors_at(4)),
        let("ev", io.ex("event_new", builder.tuple())),
        tasks.spawn(builder, kit, "holder", io.ex("event_clone", use("ev")), descriptor_at(1)),
        count(kit.eq(io.ex("run", builder.tuple()), builder.number(1))),
        tasks.spawn(
            builder,
            kit,
            "reader",
            io.ex("event_clone", use("ev")),
            descriptor_at(0),
            descriptor_at(2),
            descriptor_at(3),
        ),
        count(kit.eq(io.ex("run", builder.tuple()), builder.number(0))),
        tasks.spawn(builder, kit, "stopper", i32(0)),
        tasks.spawn(builder, kit, "forever", descriptor_at(5)),
        count(kit.eq(io.ex("run", builder.tuple()), builder.number(0))),
        tasks.spawn(builder, kit, "eof", descriptor_at(4)),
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
