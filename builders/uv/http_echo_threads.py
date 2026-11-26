"""http_echo_threads_uv.atz: a TCP echo server on executor_uv.atz's threaded form, checked by
tests/uv/http_echo_threads_uv.py. `main` reads `$PORT`, makes a group of four loops and spawns a `listener` task on each
(`executor.task` onto each loop's handle): every listener binds its own TCP socket to 0.0.0.0 at the port with
`SO_REUSEPORT` (`tcp_listen_flags` with `uv.tcp_reuseport`: the kernel spreads connections over the four sockets),
accepts connections and spawns a `handler` task per connection on its own loop, which reads up to 64 KiB at a time and
writes it back until the peer closes (the connection closes with the handler's bindings). A `stopper` task stops the
executor on SIGTERM (every task destroyed, every socket closed) and the process exits with what `run` returns (0). A
listener that fails to bind prints the error and stops the executor (`run` then returns 0 as well: the check expects
echo traffic, so a server that does not listen fails it)."""

from ..llvm.kit import Kit
from ..source_builder import entry
from ..root_mode import APP, platform_let, root_mode_finish
from . import tasks

LOOPS = 4
BACKLOG = 128
CHUNK = 65536
ACCEPT_RETRY_MS = 100


def module(builder, mode=APP):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, kit, top)
    use = builder.use
    let = builder.let
    io = tasks.Io(builder, kit)
    top.append(builder.let("type_stream", builder.field(builder.use("executor"), "stream")))
    top.append(builder.let("type_loop", builder.field(builder.use("executor"), "loop")))
    top.append(builder.let("listener_function_type", kit.function_type(["type_loop", "type_u16"], "type_void")))
    top.append(builder.let("handler_function_type", kit.function_type(["type_loop", "type_stream"], "type_void")))
    top.append(builder.let("stopper_function_type", kit.function_type(["type_loop", "type_i32"], "type_void")))
    top.append(builder.let("main_function_type", kit.function_type([], "type_i32")))
    for name, text in [
        ("string_any", "0.0.0.0"),
        ("string_port_environment", "PORT"),
        ("string_listen_failed", "listen failed: %s\n"),
    ]:
        kit.text(top, name, text)

    def i32(value):
        return kit.number(value, "type_i32")

    def usize(value):
        return kit.number(value, "type_usize")

    def u64(value):
        return kit.number(value, "type_u64")

    # handler(c): what the peer sends, sent back, until it closes or a transfer fails
    handler = builder.sequence(
        let("buffer", io.executor_call("buffer_new", usize(CHUNK))),
        kit.loop(
            "echo",
            let("count", io.read(use("connection"), use("buffer"), usize(0), usize(CHUNK))),
            kit.if_(kit.less(use("count"), builder.number(0)), kit.break_("echo")),
            let(
                "written",
                io.await_operation(
                    io.executor_call("write", use("connection"), use("buffer"), usize(0), io.count(use("count")))
                ),
            ),
            kit.if_(kit.less(use("written"), builder.number(0)), kit.break_("echo")),
        ),
    )
    tasks.coroutine(builder, kit, top, "handler", ["loop", "connection"], "handler_function_type", handler, local=True)
    # listener(port): its own socket at the port (shared with the other loops' by SO_REUSEPORT), a handler per
    # connection; a failed accept is retried after a pause
    listener = builder.sequence(
        let("server", io.executor_call("tcp_new", use("loop"))),
        let("any", io.text_buffer("string_any")),
        let(
            "status",
            io.executor_call(
                "tcp_listen_flags",
                use("server"),
                use("any"),
                use("port"),
                i32(BACKLOG),
                kit.number(kit.lower_field("uv", "tcp_reuseport"), "type_u32"),
            ),
        ),
        kit.if_else(
            kit.less(use("status"), builder.number(0)),
            builder.sequence(
                builder.call(
                    kit.lower_field("libc", "printf"),
                    builder.tuple(
                        kit.c_string("string_listen_failed"), kit.library_call("uv", "uv_strerror", use("status"))
                    ),
                ),
                io.executor_call("stop", use("loop")),
            ),
            kit.loop(
                "connections",
                let("connection", io.executor_call("tcp_new", use("loop"))),
                let("accepted", io.accept(use("server"), use("connection"))),
                kit.if_(
                    kit.less(use("accepted"), builder.number(0)),
                    io.await_operation(io.executor_call("sleep", use("loop"), u64(ACCEPT_RETRY_MS))),
                    kit.continue_("connections"),
                ),
                tasks.spawn(
                    builder,
                    kit,
                    "handler",
                    use("loop"),
                    io.executor_call("loop_clone", use("loop")),
                    builder.call_method_no_argument(use("connection"), "move"),
                ),
            ),
        ),
    )
    tasks.coroutine(builder, kit, top, "listener", ["loop", "port"], "listener_function_type", listener)
    stopper = builder.sequence(
        io.await_operation(io.executor_call("signal", use("loop"), use("signum"))),
        io.executor_call("stop", use("loop")),
    )
    tasks.coroutine(builder, kit, top, "stopper", ["loop", "signum"], "stopper_function_type", stopper)

    def loop_at(index):
        return io.executor_call("loop_at", use("group"), i32(index))

    body = tasks.main_body(
        builder,
        kit,
        let(
            "port",
            kit.wrap(
                kit.library_call(
                    "libc", "atoi", kit.library_call("libc", "getenv", kit.c_string("string_port_environment"))
                ),
                "type_u16",
            ),
        ),
        let("group", io.executor_call("group", i32(LOOPS))),
        *[let("loop_%d" % i, loop_at(i)) for i in range(LOOPS)],
        *[tasks.spawn(builder, kit, "listener", use("loop_%d" % i), loop_at(i), use("port")) for i in range(LOOPS)],
        tasks.spawn(builder, kit, "stopper", use("loop_0"), loop_at(0), kit.lower_field("uv", "sig_term")),
        let("ran", io.executor_call("run", use("group"))),
        builder.module_builder.return_to("main", use("ran")),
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
    top.append(root_mode_finish(mode, builder, builder.use("platform"), use("llvm_module")))
    return top
