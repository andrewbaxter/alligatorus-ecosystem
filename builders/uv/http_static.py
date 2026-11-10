"""http-static-uv.atz: a static file web server (HTTP/1.1) on executor-uv.atz that also prints the time (UTC,
`HH:MM:SS UTC`) to stdout every second.

`main` ignores SIGPIPE (a peer closing early is a failed write, not a signal), listens on 0.0.0.0 at `$PORT` (8080
without it), spawns `ticker` and `acceptor` (checked spawns: `ex.task`; the listener moves into the acceptor), then
runs the executor; every task prints through the executor's stdout. `acceptor` prints `listening on <port>` and
accepts each connection into a fresh owned stream it moves into a new `handler` task (an accept error is printed
and retried after 100 ms). A handler reads the request head (up to 8 KiB, else 431), serves `GET` and `HEAD` (any other
method is 405) for the path (its query dropped, percent-decoded; not starting with `/`, holding `..` or a `%00` is
400) relative to the working directory, `index.html` for a path ending in `/`, a 301 to `<path>/` for a directory,
404 for anything missing or not a regular file; a file is sent with its length and a content type from its
extension, read and written in 64 KiB chunks. Every response closes the connection (`Connection: close`): the
write side shuts once the response is out and what the peer still sends is read away (up to 1 MiB) until it
closes, so unread request bytes never reset the connection before the peer has the response. The connection and
the file are owned (executor-uv.atz): they close when the handler's bindings drop, whichever way it leaves.
"""

from ..llvm.kit import Kit
from ..eco_mb import p
from ..target_mb import conv
from ..root_mode import APP, root_mode_finish
from . import tasks

FILE = "http-static-uv.atz"

DEFAULT_PORT = 8080
BACKLOG = 128
TICK_MS = 1000
REQ_MAX = 8192
CHUNK = 65536
HEAD_MAX = 1024
ACCEPT_RETRY_MS = 100
# What a lingering close reads away at most before closing regardless.
DRAIN_MAX = 1 << 20

CONTENT_TYPES = [
    (".html", "text/html; charset=utf-8"),
    (".htm", "text/html; charset=utf-8"),
    (".txt", "text/plain; charset=utf-8"),
    (".css", "text/css; charset=utf-8"),
    (".js", "text/javascript; charset=utf-8"),
    (".json", "application/json"),
    (".svg", "image/svg+xml"),
    (".png", "image/png"),
    (".jpg", "image/jpeg"),
    (".jpeg", "image/jpeg"),
    (".gif", "image/gif"),
    (".ico", "image/x-icon"),
    (".wasm", "application/wasm"),
]
CONTENT_TYPE_DEFAULT = "application/octet-stream"

ERRORS = [
    (400, "Bad Request"),
    (403, "Forbidden"),
    (404, "Not Found"),
    (405, "Method Not Allowed"),
    (431, "Request Header Fields Too Large"),
]


def _error_response(code, reason):
    body = "%d %s\n" % (code, reason)
    return (
        "HTTP/1.1 %d %s\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s"
        % (code, reason, len(body), body)
    )


def module(e, mode=APP):
    k = Kit(e)
    top = []
    k.bind(top)
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    tasks.bind_libs(e, k, top)
    top.append(e.let("t_p_timeval64", e.fld(e.v("uv"), "p_timeval64")))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))
    top.append(e.let("t_stream", e.fld(e.v("ex"), "stream")))
    top.append(e.let("ticker_fn_t", k.fn_t(["t_u64"], "t_void")))
    top.append(e.let("acceptor_fn_t", k.fn_t(["t_stream", "t_i32"], "t_void")))
    top.append(e.let("handler_fn_t", k.fn_t(["t_stream"], "t_void")))
    texts = [
        ("s_port_env", "PORT"),
        ("s_any", "0.0.0.0"),
        ("s_listen_failed", "listen failed: %s\n"),
        ("s_accept_failed", "accept failed: %s\n"),
        ("s_listening", "listening on %d\n"),
        ("s_time", "%02lld:%02lld:%02lld UTC\n"),
        ("s_get", "GET "),
        ("s_head", "HEAD "),
        ("s_head_end", "\r\n\r\n"),
        ("s_dotdot", ".."),
        ("s_index", "index.html"),
        ("s_empty", ""),
        ("s_file_path", ".%s%s"),
        (
            "s_ok",
            "HTTP/1.1 200 OK\r\nContent-Type: %s\r\nContent-Length: %lld\r\nConnection: close\r\n\r\n",
        ),
        (
            "s_moved",
            "HTTP/1.1 301 Moved Permanently\r\nLocation: %s/\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
        ),
        ("s_ct_default", CONTENT_TYPE_DEFAULT),
    ]
    for i, (ext, ct) in enumerate(CONTENT_TYPES):
        texts.append(("s_ext_%d" % i, ext))
        texts.append(("s_ct_%d" % i, ct))
    for code, reason in ERRORS:
        texts.append(("s_err_%d" % code, _error_response(code, reason)))
    for name, text in texts:
        k.text(top, name, text)

    v = e.v
    let = e.let
    io = tasks.Io(e, k)

    def c(name, *args):
        return k.lib("c", name, *args)

    def u64(n):
        return k.num(n, "t_u64")

    def i32(n):
        return k.num(n, "t_i32")

    def malloc_u8(n):
        return k.cast(c("malloc", u64(n)), "t_pu8")

    def free(ptr):
        return c("free", k.cast(ptr, "t_pv"))

    def write_bytes(stream, ptr, len_):
        return io.await_op(io.ex("write", stream, ptr, len_))

    def write_buf(stream, buf, len_):
        return io.await_op(io.ex("write_buf", stream, buf, u64(0), len_))

    def write_text(stream, name):
        return write_bytes(stream, k.cstr(name), c("strlen", k.cstr(name)))

    def snprintf(buf, size, fmt, *args):
        return c("snprintf", buf, u64(size), k.cstr(fmt), *args)

    # hexval(ch): the value of a hex digit, -1 for anything else.
    def digit_range(lo, hi, base):
        return k.if_(
            e.mb.operator_and(k.ge(v("x"), e.n(ord(lo))), k.le(v("x"), e.n(ord(hi)))),
            k.ret(k.sub(v("x"), e.n(ord(lo) - base))),
        )

    k.dep(
        top,
        "hexval",
        ["ch"],
        ["t_u8"],
        "t_i32",
        let("x", e.mb.as_(v("ch"), k.lo("t_i32"))),
        digit_range("0", "9", 0),
        digit_range("a", "f", 10),
        digit_range("A", "F", 10),
        k.ret(i32(-1)),
    )

    # ticker(ms): every `ms` milliseconds, the time of day (UTC) on stdout.
    ticker = e.seq(
        let("line", malloc_u8(64)),
        let("tv", k.cast(c("malloc", u64(16)), "t_p_timeval64")),
        k.loop(
            "ticks",
            io.await_op(io.ex("sleep", v("ms"))),
            k.lib("uv", "uv_gettimeofday", v("tv")),
            let("day", k.rem(k.fld(v("tv"), "sec"), e.n(86400))),
            let(
                "n",
                snprintf(
                    v("line"),
                    64,
                    "s_time",
                    k.div(v("day"), e.n(3600)),
                    k.rem(k.div(v("day"), e.n(60)), e.n(60)),
                    k.rem(v("day"), e.n(60)),
                ),
            ),
            io.stdout(v("line"), k.numc(v("n"), "t_u64")),
        ),
    )
    tasks.coro(e, k, top, "ticker", ["ms"], "ticker_fn_t", ticker)

    # handler(conn): one request, one response, then the connection (owned) closes as the task ends.
    def fail(code):
        return e.seq(k.set(v("code"), i32(code)), k.brk("serve"))

    def at(ptr, i):
        return k.at(ptr, i)

    def ch(ptr, i, char):
        return k.eq(at(ptr, i), e.n(ord(char)))

    decode = [
        let("src", u64(0)),
        let("dst", u64(0)),
        k.loop(
            "dec",
            let("cur", at(v("path"), v("src"))),
            k.if_(k.eq(v("cur"), e.n(0)), k.brk("dec")),
            k.if_else(
                k.eq(v("cur"), e.n(ord("%"))),
                e.seq(
                    let("hi", k.call("hexval", at(v("path"), k.add(v("src"), e.n(1))))),
                    k.if_(k.lt(v("hi"), e.n(0)), fail(400)),
                    let("lo", k.call("hexval", at(v("path"), k.add(v("src"), e.n(2))))),
                    k.if_(k.lt(v("lo"), e.n(0)), fail(400)),
                    let("val", k.add(k.mul(v("hi"), e.n(16)), v("lo"))),
                    k.if_(k.eq(v("val"), e.n(0)), fail(400)),
                    k.set(at(v("path"), v("dst")), k.wrap(v("val"), "t_u8")),
                    k.set(v("src"), k.add(v("src"), e.n(3))),
                ),
                e.seq(
                    k.set(at(v("path"), v("dst")), v("cur")),
                    k.set(v("src"), k.add(v("src"), e.n(1))),
                ),
            ),
            k.set(v("dst"), k.add(v("dst"), e.n(1))),
        ),
        k.set(at(v("path"), v("dst")), k.num(0, "t_u8")),
    ]

    content_type = [let("ctype", k.cstr("s_ct_default")), let("ext", c("strrchr", v("fpath"), i32(ord("."))))]
    for i in range(len(CONTENT_TYPES)):
        content_type.append(
            k.if_(
                e.not_(k.is_null(v("ext"))),
                k.if_(
                    k.eq(c("strcmp", v("ext"), k.cstr("s_ext_%d" % i)), e.n(0)),
                    k.set(v("ctype"), k.cstr("s_ct_%d" % i)),
                ),
            )
        )

    serve = k.loop(
        "serve",
        # The request head: read until its blank line.
        k.loop(
            "fill",
            k.if_(k.eq(v("used"), e.n(REQ_MAX)), fail(431)),
            let("n", io.read(v("conn"), v("buf"), v("used"), k.sub(u64(REQ_MAX), v("used")))),
            k.if_(k.lt(v("n"), e.n(0)), k.set(v("code"), i32(-1)), k.brk("serve")),
            k.set(v("used"), k.add(v("used"), k.numc(v("n"), "t_u64"))),
            k.set(at(v("buf"), v("used")), k.num(0, "t_u8")),
            k.if_(e.not_(k.is_null(c("strstr", v("buf"), k.cstr("s_head_end")))), k.brk("fill")),
        ),
        let("head_only", i32(0)),
        # The method, then the path after its space (a pointer libc yields: a plain value into the buffer, which
        # stays bound and alive while the path is parsed).
        k.if_(
            k.eq(c("strncmp", v("buf"), k.cstr("s_head"), u64(5)), e.n(0)),
            k.set(v("head_only"), i32(1)),
        ),
        k.if_(
            e.mb.operator_and(
                k.eq(v("head_only"), e.n(0)), k.ne(c("strncmp", v("buf"), k.cstr("s_get"), u64(4)), e.n(0))
            ),
            k.if_else(k.is_null(c("strchr", v("buf"), i32(ord(" ")))), fail(400), fail(405)),
        ),
        let("path", k.add(c("strchr", v("buf"), i32(ord(" "))), e.n(1))),
        let("sp", c("strchr", v("path"), i32(ord(" ")))),
        k.if_(k.is_null(v("sp")), fail(400)),
        k.set(at(v("sp"), 0), k.num(0, "t_u8")),
        let("q", c("strchr", v("path"), i32(ord("?")))),
        k.if_(e.not_(k.is_null(v("q"))), k.set(at(v("q"), 0), k.num(0, "t_u8"))),
        k.if_(e.not_(ch(v("path"), 0, "/")), fail(400)),
        *decode,
        k.if_(e.not_(k.is_null(c("strstr", v("path"), k.cstr("s_dotdot")))), fail(403)),
        let("plen", c("strlen", v("path"))),
        let("suffix", k.cstr("s_empty")),
        k.if_(ch(v("path"), k.sub(v("plen"), e.n(1)), "/"), k.set(v("suffix"), k.cstr("s_index"))),
        let("fpath", malloc_u8(REQ_MAX + 16)),
        snprintf(v("fpath"), REQ_MAX + 16, "s_file_path", v("path"), v("suffix")),
        let("fd", io.await_op(io.ex("fs_open", v("fpath"), k.lof("uv", "o_rdonly"), i32(0)))),
        k.if_(k.lt(v("fd"), e.n(0)), free(v("fpath")), fail(404)),
        # The descriptor owned: every way out of `serve` closes it.
        let("file", e.mb.as_(k.wrap(v("fd"), "t_i32"), k.lof("ex", "own_file"))),
        let("size", io.fstat(v("file"))),
        k.if_(
            k.lt(v("size"), e.n(0)),
            free(v("fpath")),
            k.if_(
                e.mb.operator_and(
                    k.eq(v("size"), k.lof("uv", "e_isdir")), e.not_(ch(v("path"), k.sub(v("plen"), e.n(1)), "/"))
                ),
                let("mn", snprintf(v("hbuf"), HEAD_MAX, "s_moved", v("path"))),
                write_buf(v("conn"), v("hbuf"), k.numc(v("mn"), "t_u64")),
                k.brk("serve"),
            ),
            fail(404),
        ),
        *content_type,
        free(v("fpath")),
        let("hn", snprintf(v("hbuf"), HEAD_MAX, "s_ok", v("ctype"), v("size"))),
        let("sent", write_buf(v("conn"), v("hbuf"), k.numc(v("hn"), "t_u64"))),
        k.if_(
            e.mb.operator_and(k.eq(v("head_only"), e.n(0)), k.ge(v("sent"), e.n(0))),
            let("fbuf", io.ex("buf_new", u64(CHUNK))),
            io.level("fbuf", "buf"),
            let("offset", k.num(0, "t_i64")),
            k.loop(
                "body",
                let("got", io.fread(v("file"), v("fbuf"), u64(0), u64(CHUNK), v("offset"))),
                k.if_(k.le(v("got"), e.n(0)), k.brk("body")),
                k.if_(k.lt(write_buf(v("conn"), v("fbuf"), k.numc(v("got"), "t_u64")), e.n(0)), k.brk("body")),
                k.set(v("offset"), k.add(v("offset"), v("got"))),
            ),
        ),
        k.brk("serve"),
    )
    errors = [k.if_(k.eq(v("code"), e.n(code)), write_text(v("conn"), "s_err_%d" % code)) for code, _ in ERRORS]
    handler = e.seq(
        let("buf", io.ex("buf_new", u64(REQ_MAX + 1))),
        let("hbuf", io.ex("buf_new", u64(HEAD_MAX))),
        io.level("conn", "stream"),
        io.level("buf", "buf"),
        let("used", u64(0)),
        let("code", i32(0)),
        serve,
        *errors,
        # A lingering close: the write side shut, then what the peer still sends read away until it closes (closing
        # with unread bytes would reset the connection, losing the response).
        k.if_(
            k.ge(v("code"), e.n(0)),
            k.if_(
                k.ge(io.await_op(io.ex("shutdown", v("conn"))), e.n(0)),
                let("drained", u64(0)),
                k.loop(
                    "drain",
                    k.if_(k.ge(v("drained"), e.n(DRAIN_MAX)), k.brk("drain")),
                    let("dn", io.read(v("conn"), v("buf"), u64(0), u64(REQ_MAX))),
                    k.if_(k.lt(v("dn"), e.n(0)), k.brk("drain")),
                    k.set(v("drained"), k.add(v("drained"), k.numc(v("dn"), "t_u64"))),
                ),
            ),
        ),
    )
    tasks.coro(e, k, top, "handler", ["conn"], "handler_fn_t", handler)

    # acceptor(listener, port): a handler task per connection, each owning its connection; an accept that fails is
    # reported and retried after a pause (a full descriptor table clears as connections close).
    acceptor = e.seq(
        io.level("listener", "stream"),
        let("line", malloc_u8(HEAD_MAX)),
        let("n", snprintf(v("line"), HEAD_MAX, "s_listening", v("port"))),
        io.stdout(v("line"), k.numc(v("n"), "t_u64")),
        k.loop(
            "conns",
            let("conn", io.ex("tcp_new", e.tup())),
            let("st", io.accept(v("listener"), v("conn"))),
            k.if_(
                k.lt(v("st"), e.n(0)),
                let(
                    "en",
                    snprintf(
                        v("line"), HEAD_MAX, "s_accept_failed", k.lib("uv", "uv_strerror", k.wrap(v("st"), "t_i32"))
                    ),
                ),
                io.stdout(v("line"), k.numc(v("en"), "t_u64")),
                io.await_op(io.ex("sleep", u64(ACCEPT_RETRY_MS))),
                k.cont("conns"),
            ),
            tasks.spawn(e, k, "handler", e.call(e.fld(v("conn"), "move"), e.tup())),
        ),
    )
    tasks.coro(e, k, top, "acceptor", ["listener", "port"], "acceptor_fn_t", acceptor)

    body = e.mb.labeled(
        "main",
        e.seq(
            # SIGPIPE (13) ignored: SIG_IGN is the handler address 1.
            c("signal", i32(13), conv(e, k.lof("llvm", "int_to_ptr"), k.num(1, "t_i64"), k.lo("t_pv"))),
            let("port_s", c("getenv", k.cstr("s_port_env"))),
            let("port", i32(DEFAULT_PORT)),
            k.if_(e.not_(k.is_null(v("port_s"))), k.set(v("port"), c("atoi", v("port_s")))),
            let("listener", io.ex("tcp_new", e.tup())),
            let("r", io.ex("tcp_listen", v("listener"), k.cstr("s_any"), v("port"), i32(BACKLOG))),
            k.if_(
                k.lt(v("r"), e.n(0)),
                c("printf", k.cstr("s_listen_failed"), k.lib("uv", "uv_strerror", v("r"))),
                e.mb.return_to("main", i32(1)),
            ),
            tasks.spawn(e, k, "ticker", u64(TICK_MS)),
            tasks.spawn(e, k, "acceptor", e.call(e.fld(v("listener"), "move"), e.tup()), v("port")),
            e.mb.return_to("main", io.ex("run", e.tup())),
        ),
    )
    top.append(
        e.let(
            "main",
            e.call(
                k.llvm("export_fn"),
                e.rec(
                    p("mod", v("ll")),
                    p("name", e.s("main")),
                    p("params", e.tup()),
                    p("ty", v("main_fn_t")),
                    p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(mode, e, v("llvm"), v("ll")))
    return top
