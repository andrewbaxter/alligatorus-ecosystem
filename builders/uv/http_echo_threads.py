"""http_echo_threads_uv.atz: a TCP echo server on executor_uv.atz's threaded form, checked by
tests/uv/http_echo_threads_uv.py. `main` reads `$PORT`, makes a group of four loops and spawns a `listener` task on each
(`ex.task` onto each loop's handle): every listener binds its own TCP socket to 0.0.0.0 at the port with `SO_REUSEPORT`
(`tcp_listen_flags` with `uv.tcp_reuseport`: the kernel spreads connections over the four sockets), accepts connections
and spawns a `handler` task per connection on its own loop, which reads up to 64 KiB at a time and writes it back until
the peer closes (the connection closes with the handler's bindings). A `stopper` task stops the executor on SIGTERM
(every task destroyed, every socket closed) and the process exits with what `run` returns (0). A listener that fails to
bind prints the error and stops the executor (`run` then returns 0 as well: the check expects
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
    top.append(builder.let("ll", builder.call(kit.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, kit, top)
    use = builder.use
    let = builder.let
    io = tasks.Io(builder, kit)
    top.append(builder.let("type_stream", builder.field(builder.use("ex"), "stream")))
    top.append(builder.let("t_loop", builder.field(builder.use("ex"), "loop")))
    top.append(builder.let("listener_fn_t", kit.function_type(["t_loop", "t_u16"], "type_void")))
    top.append(builder.let("handler_fn_t", kit.function_type(["t_loop", "t_stream"], "type_void")))
    top.append(builder.let("stopper_function_type", kit.function_type(["t_loop", "t_i32"], "type_void")))
    top.append(builder.let("main_fn_t", kit.function_type([], "type_i32")))
    for name, text in [("s_any", "0.0.0.0"), ("s_port_env", "PORT"), ("s_listen_failed", "listen failed: %s\n")]:
        kit.text(top, name, text)

    def i32(value):
        return kit.number(value, "type_i32")

    def usize(value):
        return kit.number(value, "type_usize")

    def u64(value):
        return kit.number(value, "type_u64")

    # handler(c): what the peer sends, sent back, until it closes or a transfer fails
    handler = builder.sequence(
        let("buf", io.executor_call("buffer_new", usize(CHUNK))),
        kit.loop(
            "echo",
            let("n", io.read(use("c"), use("buf"), usize(0), usize(CHUNK))),
            kit.if_(kit.less(use("n"), builder.number(0)), kit.break_("echo")),
            let("w", io.await_operation(io.executor_call("write", use("c"), use("buf"), usize(0), io.count(use("n"))))),
            kit.if_(kit.less(use("w"), builder.number(0)), kit.break_("echo")),
        ),
    )
    tasks.coroutine(builder, kit, top, "handler", ["l", "c"], "handler_fn_t", handler, local=True)
    # listener(port): its own socket at the port (shared with the other loops' by SO_REUSEPORT), a handler per
    # connection; a failed accept is retried after a pause
    listener = builder.sequence(
        let("s", io.executor_call("tcp_new", use("l"))),
        let("any", io.text_buffer("s_any")),
        let(
            "st",
            io.executor_call(
                "tcp_listen_flags",
                use("s"),
                use("any"),
                use("port"),
                i32(BACKLOG),
                kit.number(kit.lower_field("uv", "tcp_reuseport"), "type_u32"),
            ),
        ),
        kit.if_else(
            kit.less(use("st"), builder.number(0)),
            builder.sequence(
                builder.call(
                    kit.lower_field("c", "printf"),
                    builder.tuple(
                        kit.c_string("string_listen_failed"), kit.library_call("uv", "uv_strerror", use("st"))
                    ),
                ),
                io.executor_call("stop", use("l")),
            ),
            kit.loop(
                "conns",
                let("c", io.executor_call("tcp_new", use("l"))),
                let("ast", io.accept(use("s"), use("c"))),
                kit.if_(
                    kit.less(use("ast"), builder.number(0)),
                    io.await_operation(io.executor_call("sleep", use("l"), u64(ACCEPT_RETRY_MS))),
                    kit.continue_("conns"),
                ),
                tasks.spawn(
                    builder,
                    kit,
                    "handler",
                    use("l"),
                    io.executor_call("loop_clone", use("l")),
                    builder.call_method_no_argument(use("c"), "move"),
                ),
            ),
        ),
    )
    tasks.coroutine(builder, kit, top, "listener", ["l", "port"], "listener_fn_t", listener)
    stopper = builder.sequence(
        io.await_operation(io.executor_call("signal", use("l"), use("signum"))), io.executor_call("stop", use("l"))
    )
    tasks.coroutine(builder, kit, top, "stopper", ["l", "signum"], "stopper_function_type", stopper)

    def loop_at(index):
        return io.executor_call("loop_at", use("g"), i32(index))

    body = tasks.main_body(
        builder,
        kit,
        let(
            "port",
            kit.wrap(
                kit.library_call("c", "atoi", kit.library_call("c", "getenv", kit.c_string("string_port_environment"))),
                "type_u16",
            ),
        ),
        let("g", io.executor_call("group", i32(LOOPS))),
        *[let("l%d" % i, loop_at(i)) for i in range(LOOPS)],
        *[tasks.spawn(builder, kit, "listener", use("l%d" % i), loop_at(i), use("port")) for i in range(LOOPS)],
        tasks.spawn(builder, kit, "stopper", use("l0"), loop_at(0), kit.lower_field("uv", "sig_term")),
        let("ran", io.executor_call("run", use("g"))),
        builder.module_builder.return_to("main", use("ran")),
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
    top.append(root_mode_finish(mode, builder, builder.use("platform"), use("ll")))
    return top
