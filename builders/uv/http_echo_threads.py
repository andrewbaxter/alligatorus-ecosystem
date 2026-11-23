"""http-echo-threads-uv.atz: a TCP echo server on executor-uv.atz's threaded form, checked by
tests/uv/http-echo-threads-uv.py. `main` reads `$PORT`, makes a group of four loops and spawns a `listener` task on
each (`task_on`): every listener binds its own TCP socket to 0.0.0.0 at the port with `SO_REUSEPORT`
(`tcp_listen_flags` with `uv.tcp_reuseport`: the kernel spreads connections over the four sockets), accepts
connections and spawns a `handler` task per connection on its own loop, which reads up to 64 KiB at a time and
writes it back until the peer closes (the connection closes with the handler's bindings). A `stopper` task stops the
executor on SIGTERM (every task destroyed, every socket closed) and the process exits with what `run` returns (0). A
listener that fails to bind prints the error and stops the executor (`run` then returns 0 as well: the check expects
echo traffic, so a server that does not listen fails it)."""

from ..llvm.kit import Kit
from ..eco_mb import p
from ..root_mode import APP, platform_let, root_mode_finish
from . import tasks

LOOPS = 4
BACKLOG = 128
CHUNK = 65536
ACCEPT_RETRY_MS = 100


def module(e, mode=APP):
    k = Kit(e)
    top = []
    k.bind(top)
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    tasks.bind_libs(e, k, top)
    v = e.v
    let = e.let
    io = tasks.Io(e, k)
    top.append(e.let("t_stream", e.fld(e.v("ex"), "stream")))
    top.append(e.let("listener_fn_t", k.fn_t(["t_u16"], "t_void")))
    top.append(e.let("handler_fn_t", k.fn_t(["t_stream"], "t_void")))
    top.append(e.let("stopper_fn_t", k.fn_t(["t_i32"], "t_void")))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))
    for name, text in [("s_any", "0.0.0.0"), ("s_port_env", "PORT"), ("s_listen_failed", "listen failed: %s\n")]:
        k.text(top, name, text)

    def i32(n):
        return k.num(n, "t_i32")

    def usize(n):
        return k.num(n, "t_usize")

    def u64(n):
        return k.num(n, "t_u64")

    # handler(c): what the peer sends, sent back, until it closes or a transfer fails
    handler = e.seq(
        let("buf", io.ex("buf_new", usize(CHUNK))),
        k.loop(
            "echo",
            let("n", io.read(v("c"), v("buf"), usize(0), usize(CHUNK))),
            k.if_(k.lt(v("n"), e.n(0)), k.brk("echo")),
            let("w", io.await_op(io.ex("write", v("c"), v("buf"), usize(0), io.count(v("n"))))),
            k.if_(k.lt(v("w"), e.n(0)), k.brk("echo")),
        ),
    )
    tasks.coro(e, k, top, "handler", ["c"], "handler_fn_t", handler)
    # listener(port): its own socket at the port (shared with the other loops' by SO_REUSEPORT), a handler per
    # connection; a failed accept is retried after a pause
    listener = e.seq(
        let("s", io.ex("tcp_new", e.tup())),
        let("any", io.text_buf("s_any")),
        let(
            "st",
            io.ex(
                "tcp_listen_flags",
                v("s"),
                v("any"),
                v("port"),
                i32(BACKLOG),
                k.num(k.lof("uv", "tcp_reuseport"), "t_u32"),
            ),
        ),
        k.if_else(
            k.lt(v("st"), e.n(0)),
            e.seq(
                e.call(k.lof("c", "printf"), e.tup(k.cstr("s_listen_failed"), k.lib("uv", "uv_strerror", v("st")))),
                io.ex("stop", e.tup()),
            ),
            k.loop(
                "conns",
                let("c", io.ex("tcp_new", e.tup())),
                let("ast", io.accept(v("s"), v("c"))),
                k.if_(k.lt(v("ast"), e.n(0)), io.await_op(io.ex("sleep", u64(ACCEPT_RETRY_MS))), k.cont("conns")),
                tasks.spawn(e, k, "handler", e.call_m0(v("c"), "move")),
            ),
        ),
    )
    tasks.coro(e, k, top, "listener", ["port"], "listener_fn_t", listener, spawned=False)
    top.append(e.let("listener_on", e.call(e.fld(e.v("ex"), "task_on"), e.v("listener"))))
    stopper = e.seq(io.await_op(io.ex("signal", v("signum"))), io.ex("stop", e.tup()))
    tasks.coro(e, k, top, "stopper", ["signum"], "stopper_fn_t", stopper)
    body = tasks.main_body(
        e,
        k,
        let("port", k.wrap(k.lib("c", "atoi", k.lib("c", "getenv", k.cstr("s_port_env"))), "t_u16")),
        k.lib("ex", "group", i32(LOOPS)),
        *[k.call("listener_on", i32(i), e.call(k.lof("listener", "new"), v("port"))) for i in range(LOOPS)],
        tasks.spawn(e, k, "stopper", k.lof("uv", "sig_term")),
        let("ran", io.ex("run", e.tup())),
        e.mb.return_to("main", v("ran")),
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
    top.append(root_mode_finish(mode, e, e.v("platform"), v("ll")))
    return top
