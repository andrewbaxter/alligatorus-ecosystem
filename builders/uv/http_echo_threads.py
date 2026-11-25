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
    k = Kit(builder)
    top = []
    k.bind(top)
    top.append(builder.let("ll", builder.call(k.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, k, top)
    v = builder.use
    let = builder.let
    io = tasks.Io(builder, k)
    top.append(builder.let("type_stream", builder.field(builder.use("ex"), "stream")))
    top.append(builder.let("t_loop", builder.field(builder.use("ex"), "loop")))
    top.append(builder.let("listener_fn_t", k.function_type(["t_loop", "t_u16"], "type_void")))
    top.append(builder.let("handler_fn_t", k.function_type(["t_loop", "t_stream"], "type_void")))
    top.append(builder.let("stopper_function_type", k.function_type(["t_loop", "t_i32"], "type_void")))
    top.append(builder.let("main_fn_t", k.function_type([], "type_i32")))
    for name, text in [("s_any", "0.0.0.0"), ("s_port_env", "PORT"), ("s_listen_failed", "listen failed: %s\n")]:
        k.text(top, name, text)

    def i32(n):
        return k.number(n, "type_i32")

    def usize(n):
        return k.number(n, "type_usize")

    def u64(n):
        return k.number(n, "type_u64")

    # handler(c): what the peer sends, sent back, until it closes or a transfer fails
    handler = builder.sequence(
        let("buf", io.executor_call("buffer_new", usize(CHUNK))),
        k.loop(
            "echo",
            let("n", io.read(v("c"), v("buf"), usize(0), usize(CHUNK))),
            k.if_(k.less(v("n"), builder.number(0)), k.break_("echo")),
            let("w", io.await_operation(io.executor_call("write", v("c"), v("buf"), usize(0), io.count(v("n"))))),
            k.if_(k.less(v("w"), builder.number(0)), k.break_("echo")),
        ),
    )
    tasks.coroutine(builder, k, top, "handler", ["l", "c"], "handler_fn_t", handler, local=True)
    # listener(port): its own socket at the port (shared with the other loops' by SO_REUSEPORT), a handler per
    # connection; a failed accept is retried after a pause
    listener = builder.sequence(
        let("s", io.executor_call("tcp_new", v("l"))),
        let("any", io.text_buffer("s_any")),
        let(
            "st",
            io.executor_call(
                "tcp_listen_flags",
                v("s"),
                v("any"),
                v("port"),
                i32(BACKLOG),
                k.number(k.lower_field("uv", "tcp_reuseport"), "type_u32"),
            ),
        ),
        k.if_else(
            k.less(v("st"), builder.number(0)),
            builder.sequence(
                builder.call(
                    k.lower_field("c", "printf"),
                    builder.tuple(k.c_string("string_listen_failed"), k.library_call("uv", "uv_strerror", v("st"))),
                ),
                io.executor_call("stop", v("l")),
            ),
            k.loop(
                "conns",
                let("c", io.executor_call("tcp_new", v("l"))),
                let("ast", io.accept(v("s"), v("c"))),
                k.if_(
                    k.less(v("ast"), builder.number(0)),
                    io.await_operation(io.executor_call("sleep", v("l"), u64(ACCEPT_RETRY_MS))),
                    k.continue_("conns"),
                ),
                tasks.spawn(
                    builder,
                    k,
                    "handler",
                    v("l"),
                    io.executor_call("loop_clone", v("l")),
                    builder.call_method_no_argument(v("c"), "move"),
                ),
            ),
        ),
    )
    tasks.coroutine(builder, k, top, "listener", ["l", "port"], "listener_fn_t", listener)
    stopper = builder.sequence(
        io.await_operation(io.executor_call("signal", v("l"), v("signum"))), io.executor_call("stop", v("l"))
    )
    tasks.coroutine(builder, k, top, "stopper", ["l", "signum"], "stopper_function_type", stopper)

    def li(i):
        return io.executor_call("loop_at", v("g"), i32(i))

    body = tasks.main_body(
        builder,
        k,
        let(
            "port",
            k.wrap(
                k.library_call("c", "atoi", k.library_call("c", "getenv", k.c_string("string_port_environment"))),
                "type_u16",
            ),
        ),
        let("g", io.executor_call("group", i32(LOOPS))),
        *[let("l%d" % i, li(i)) for i in range(LOOPS)],
        *[tasks.spawn(builder, k, "listener", v("l%d" % i), li(i), v("port")) for i in range(LOOPS)],
        tasks.spawn(builder, k, "stopper", v("l0"), li(0), k.lower_field("uv", "sig_term")),
        let("ran", io.executor_call("run", v("g"))),
        builder.module_builder.return_to("main", v("ran")),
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
    top.append(root_mode_finish(mode, builder, builder.use("platform"), v("ll")))
    return top
