"""executor_uv_cancel_test.atz (and its failing variant): an llvm app checking cancellation, deadlines and the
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

The exit status is the failed checks. ERROR_PENDING_STREAM moves a stream out while a read on it is pending, which must
fail to compile."""

from ..collections import vec
from ..source_builder import entry
from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish
from . import tasks

ERROR_PENDING_STREAM = "error_pending_stream"


def module(builder, mode=APP):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, kit, top)
    top.append(builder.let("type_event", builder.field(builder.use("executor"), "event")))
    top.append(builder.let("type_loop", builder.field(builder.use("executor"), "loop")))
    top.append(builder.let("vec", builder.import_local("vec", "vec_llvm.atz")))
    # the descriptor pairs `pipe` fills are vec storage handed to libc: the sys-only key (registry.py SYS_IMPORTERS)
    top.append(builder.let("vec_sys", builder.import_local("vec_sys", vec.FILE_SYS)))
    top.append(builder.let("vec_data_key", builder.field(builder.use("vec_sys"), "data_key")))
    # the pipes' descriptors: an owned i32 vec (`pipe` fills two at a time through its `data`), dropped at the end
    top.append(
        builder.let(
            "ints_new",
            builder.field(builder.call(builder.field(builder.use("vec"), "type"), builder.use("type_i32")), "new"),
        )
    )
    top.append(
        builder.let("holder_function_type", kit.function_type(["type_loop", "type_event", "type_i32"], "type_void"))
    )
    top.append(
        builder.let(
            "reader_function_type",
            kit.function_type(["type_loop", "type_event", "type_i32", "type_i32", "type_i32"], "type_void"),
        )
    )
    top.append(builder.let("stopper_function_type", kit.function_type(["type_loop", "type_i32"], "type_void")))
    top.append(builder.let("descriptor_function_type", kit.function_type(["type_loop", "type_i32"], "type_void")))
    top.append(builder.let("main_function_type", kit.function_type([], "type_i32")))
    for name, text in [
        ("string_x", "x"),
        ("string_y", "y"),
        ("string_holding", "holding\n"),
        ("string_reader", "reader done\n"),
        ("string_stopping", "stopping\n"),
        ("string_done", "done\n"),
        ("string_bad", "check failed\n"),
        ("string_dot", "."),
        ("string_unawaited", "unawaited\n"),
    ]:
        kit.text(top, name, text)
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

    def check(condition):
        return kit.if_(
            builder.not_(condition), kit.set(fails(), kit.add(fails(), builder.number(1))), io.print_("string_bad")
        )

    def count(condition):
        """`check` outside a task: no printing."""
        return kit.if_(builder.not_(condition), kit.set(fails(), kit.add(fails(), builder.number(1))))

    def u64(value):
        return kit.number(value, "type_u64")

    def usize(value):
        return kit.number(value, "type_usize")

    def i32(value):
        return kit.number(value, "type_i32")

    def pipe_stream(name, descriptor):
        return [
            let(name, io.executor_call("pipe_new", use("loop"))),
            io.executor_call("pipe_open", use(name), descriptor),
        ]

    def write(stream, text):
        """Writes the first byte of the text dependency `text` to `stream` (awaited)."""
        return builder.sequence(
            let("__write_buffer", io.text_buffer(text)),
            io.await_operation(io.executor_call("write", stream, use("__write_buffer"), usize(0), usize(1))),
        )

    def move(name):
        return builder.call(builder.field(use(name), "move"), builder.tuple())

    holder = builder.sequence(
        *pipe_stream("write_stream", use("write_descriptor")),
        write(use("write_stream"), "string_x"),
        io.print_("string_holding"),
        io.event_wait(use("event")),
    )
    tasks.coroutine(
        builder, kit, top, "holder", ["loop", "event", "write_descriptor"], "holder_function_type", holder, local=True
    )

    user_signal_1 = kit.lower_field("uv", "sig_usr1")
    reader = builder.sequence(
        *pipe_stream("read_stream", use("read_descriptor")),
        let("buffer", io.executor_call("buffer_new", usize(16))),
        check(kit.equal(io.read(use("read_stream"), use("buffer"), usize(0), usize(16)), builder.number(1))),
        check(
            kit.equal(io.read(use("read_stream"), use("buffer"), usize(0), usize(16)), kit.lower_field("uv", "e_eof"))
        ),
        # Dropped while pending: their handles close, so nothing waits for them.
        builder.sequence(
            let("dropped_sleep", io.executor_call("sleep", use("loop"), u64(60000))),
            let("dropped_signal", io.executor_call("signal", use("loop"), user_signal_1)),
        ),
        builder.sequence(
            let("dropped_wait", io.executor_call("event_wait", use("loop"), use("event"))),
            check(kit.equal(io.event_wait(use("event")), kit.lower_field("uv", "e_busy"))),
        ),
        io.executor_call("event_set", use("event")),
        check(kit.equal(io.event_wait(use("event")), builder.number(0))),
        *pipe_stream("read_stream_2", use("read_descriptor_2")),
        *pipe_stream("write_stream_2", use("write_descriptor_2")),
        builder.sequence(
            let("held", io.executor_call("read", use("read_stream_2"), use("buffer"), usize(0), usize(16)))
        ),
        *(
            [
                # The stream moved out while a read on it is pending: a compile error.
                let("held_again", io.executor_call("read", use("read_stream_2"), use("buffer"), usize(0), usize(16))),
                let("stolen", move("read_stream_2")),
            ]
            if mode == ERROR_PENDING_STREAM
            else []
        ),
        check(
            kit.equal(
                io.read_within(use("read_stream_2"), use("buffer"), usize(0), usize(16), u64(50)),
                kit.lower_field("uv", "e_timedout"),
            )
        ),
        write(use("write_stream_2"), "string_y"),
        check(kit.equal(io.read(use("read_stream_2"), use("buffer"), usize(0), usize(16)), builder.number(1))),
        check(kit.equal(kit.call_method(use("buffer"), "at", usize(0)), builder.number(ord("y")))),
        check(
            kit.equal(
                io.await_operation(
                    io.executor_call("timeout", io.executor_call("sleep", use("loop"), u64(5000)), u64(50))
                ),
                kit.lower_field("uv", "e_timedout"),
            )
        ),
        check(
            kit.equal(
                io.await_operation(
                    io.executor_call("timeout", io.executor_call("sleep", use("loop"), u64(10)), u64(1000))
                ),
                builder.number(0),
            )
        ),
        # a later deadline replaces the earlier one
        check(
            kit.equal(
                io.await_operation(
                    io.executor_call(
                        "timeout",
                        io.executor_call("timeout", io.executor_call("sleep", use("loop"), u64(5000)), u64(2000)),
                        u64(50),
                    )
                ),
                kit.lower_field("uv", "e_timedout"),
            )
        ),
        # a write under a deadline that completes
        let("x_text", io.text_buffer("string_x")),
        check(
            kit.equal(
                io.await_operation(
                    io.executor_call(
                        "timeout",
                        io.executor_call("write", use("write_stream_2"), use("x_text"), usize(0), usize(1)),
                        u64(1000),
                    )
                ),
                builder.number(0),
            )
        ),
        check(kit.equal(io.read(use("read_stream_2"), use("buffer"), usize(0), usize(16)), builder.number(1))),
        # file operations dropped while the thread pool may run them: cancelled, the file closing after them
        builder.sequence(
            let("dot", io.text_buffer("string_dot")),
            let(
                "directory_file",
                builder.match_of(
                    io.open(use("dot"), kit.lower_field("uv", "o_rdonly"), i32(0)),
                    "opened",
                    None,
                    entry("file", builder.call(builder.field(use("opened"), "move"), builder.tuple())),
                    entry(
                        "error",
                        builder.sequence(
                            check(builder.boolean(False)),
                            builder.call(kit.lower_field("llvm", "trap"), builder.tuple()),
                        ),
                    ),
                ),
            ),
            builder.sequence(
                # each fills its own buffer: two operations filling one buffer at once is refused (each loans it
                # mutably)
                let("path_buffer", io.executor_call("buffer_new", usize(4096))),
                let(
                    "pending_read",
                    io.executor_call(
                        "fs_read", use("directory_file"), use("buffer"), usize(0), usize(16), kit.number(0, "type_i64")
                    ),
                ),
                let("pending_path", io.executor_call("fs_realpath", use("loop"), use("dot"), use("path_buffer"))),
            ),
        ),
        # an open never taken closes with its operation
        builder.sequence(
            let("dot_again", io.text_buffer("string_dot")),
            let(
                "untaken",
                io.executor_call("fs_open", use("loop"), use("dot_again"), kit.lower_field("uv", "o_rdonly"), i32(0)),
            ),
        ),
        # a stdout write never awaited still goes out
        builder.sequence(
            let("unawaited_text", io.text_buffer("string_unawaited")),
            let(
                "unawaited_write",
                io.executor_call(
                    "stdout_write",
                    use("loop"),
                    use("unawaited_text"),
                    usize(0),
                    kit.number(kit.c_string_length("string_unawaited"), "type_usize"),
                ),
            ),
        ),
        let("signal_watch", io.executor_call("signal_watch_new", use("loop"), user_signal_1)),
        kit.library_call("libc_linux", "raise", user_signal_1),
        kit.library_call("libc_linux", "raise", user_signal_1),
        check(kit.equal(io.await_operation(io.executor_call("signal_next", use("signal_watch"))), user_signal_1)),
        check(kit.equal(io.await_operation(io.executor_call("signal_next", use("signal_watch"))), user_signal_1)),
        let("owned_buffer", io.executor_call("buffer_new", usize(4))),
        kit.set(kit.call_method(use("owned_buffer"), "at", usize(0)), kit.number(ord("z"), "type_u8")),
        check(
            kit.equal(
                io.await_operation(
                    io.executor_call("write_own", use("write_stream_2"), move("owned_buffer"), usize(1))
                ),
                builder.number(0),
            )
        ),
        check(kit.equal(io.read(use("read_stream_2"), use("buffer"), usize(0), usize(16)), builder.number(1))),
        check(kit.equal(kit.call_method(use("buffer"), "at", usize(0)), builder.number(ord("z")))),
        io.print_("string_reader"),
    )
    tasks.coroutine(
        builder,
        kit,
        top,
        "reader",
        ["loop", "event", "read_descriptor", "read_descriptor_2", "write_descriptor_2"],
        "reader_function_type",
        reader,
        local=True,
    )

    stopper = builder.sequence(
        io.await_operation(io.executor_call("sleep", use("loop"), u64(50))),
        io.print_("string_stopping"),
        io.executor_call("stop", use("loop")),
    )
    tasks.coroutine(builder, kit, top, "stopper", ["loop", "unused"], "stopper_function_type", stopper, local=True)
    forever = builder.sequence(
        *pipe_stream("write_stream", use("descriptor")),
        let("i", i32(0)),
        kit.loop(
            "ticks",
            io.await_operation(io.executor_call("sleep", use("loop"), u64(20))),
            kit.set(use("i"), kit.add(use("i"), builder.number(1))),
        ),
    )
    tasks.coroutine(
        builder, kit, top, "forever", ["loop", "descriptor"], "descriptor_function_type", forever, local=True
    )
    end_of_file = builder.sequence(
        *pipe_stream("read_stream", use("descriptor")),
        let("buffer", io.executor_call("buffer_new", usize(4))),
        check(
            kit.equal(io.read(use("read_stream"), use("buffer"), usize(0), usize(4)), kit.lower_field("uv", "e_eof"))
        ),
        io.print_("string_done"),
    )
    tasks.coroutine(
        builder, kit, top, "end_of_file", ["loop", "descriptor"], "descriptor_function_type", end_of_file, local=True
    )

    def loop_zero_clone():
        return io.executor_call("loop_clone", use("loop"))

    def descriptor_at(i):
        return kit.call_method(use("descriptors"), "at", usize(i))

    def descriptors_at(i):
        """The pointer to descriptor `i` in the vec's storage: a `pipe` call's pair."""
        return kit.cast(
            kit.add(builder.module_builder.field(use("descriptors"), kit.lower_use("vec_data_key")), builder.number(i)),
            "type_pointer_void",
        )

    body = tasks.main_body(
        builder,
        kit,
        kit.set(fails(), i32(0)),
        let("descriptors", kit.call("ints_new", builder.tuple())),
        kit.call_method(use("descriptors"), "zeroed", usize(6)),
        kit.library_call("libc_linux", "pipe", descriptors_at(0)),
        kit.library_call("libc_linux", "pipe", descriptors_at(2)),
        kit.library_call("libc_linux", "pipe", descriptors_at(4)),
        let("group", io.executor_call("group", i32(1))),
        let("loop", io.executor_call("loop_at", use("group"), i32(0))),
        let("event", io.executor_call("event_new", builder.tuple())),
        tasks.spawn(
            builder,
            kit,
            "holder",
            use("loop"),
            loop_zero_clone(),
            io.executor_call("event_clone", use("event")),
            descriptor_at(1),
        ),
        count(kit.equal(io.executor_call("run", use("group")), builder.number(1))),
        tasks.spawn(
            builder,
            kit,
            "reader",
            use("loop"),
            loop_zero_clone(),
            io.executor_call("event_clone", use("event")),
            descriptor_at(0),
            descriptor_at(2),
            descriptor_at(3),
        ),
        count(kit.equal(io.executor_call("run", use("group")), builder.number(0))),
        tasks.spawn(builder, kit, "stopper", use("loop"), loop_zero_clone(), i32(0)),
        tasks.spawn(builder, kit, "forever", use("loop"), loop_zero_clone(), descriptor_at(5)),
        count(kit.equal(io.executor_call("run", use("group")), builder.number(0))),
        tasks.spawn(builder, kit, "end_of_file", use("loop"), loop_zero_clone(), descriptor_at(4)),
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
