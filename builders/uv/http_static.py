"""http-static-uv.atz: a static file web server (HTTP/1.1) on executor-uv.atz that also prints the time (UTC,
`HH:MM:SS UTC`) to stdout every second.

`main` ignores SIGPIPE (a peer closing early is a failed write, not a signal), resolves the working directory (the
root), listens on 0.0.0.0 at `$PORT` (8080 without it), spawns `ticker`, `acceptor` (checked spawns: `ex.task`; the
listener moves into the acceptor) and a `stopper` per SIGTERM and SIGINT (either stops the executor: every task is
destroyed, closing what it holds, and the process exits 0), then runs the executor; every task prints through the
executor's stdout. `acceptor` prints `listening on <port>` and accepts each connection into a fresh owned stream it
moves into a new `handler` task (an accept error is printed and retried after 100 ms). A handler reads the request
head (up to 8 KiB, else 431), serves `GET` and `HEAD` (any other method is 405) for the path (its query dropped,
percent-decoded; not starting with `/` or holding a `%00` is 400, a `..` component is 403) relative to the root,
`index.html` for a path ending in `/`, a 301 to `<path>/` for a directory (the path percent-encoded again in the
`Location`), 404 for anything missing or not a regular file, 503 when the process is out of descriptors, 403 for a
file whose resolved path (symbolic links followed) leaves the root; a path holding a control character (decoded or
not) is 400. A file is sent with its length and a content type from its extension, in 64 KiB chunks, each read
while the previous one is written (the write takes the chunk's buffer: nothing is copied). A request has one
deadline (`$HTTP_TIMEOUT_MS` after the connection, 10 s without it): every wait on the peer (a read of the head, a
write not taken, a peer that does not close) ends there, whatever came before. Every response closes the
connection (`Connection: close`): the write side shuts once the response is out and what the peer still sends is
read away (up to 1 MiB) until it closes, so unread request bytes never reset the connection before the peer has the
response. The connection, the file and the buffers are owned (executor-uv.atz): they close when the handler's
bindings drop, whichever way it leaves.
"""

from ..llvm.kit import Kit
from ..eco_mb import p
from ..target_mb import conv
from ..root_mode import APP, platform_let, root_mode_finish
from . import tasks

FILE = "http-static-uv.atz"

DEFAULT_PORT = 8080
DEFAULT_TIMEOUT_MS = 10000
PATH_MAX = 4096
BACKLOG = 128
TICK_MS = 1000
REQ_MAX = 8192
CHUNK = 65536
HEAD_MAX = 1024
# A path percent-encoded again: three bytes per byte at most, and its NUL.
ENC_MAX = 3 * REQ_MAX + 1
# The response head buffer: a 301's Location holds the whole request path, encoded.
HBUF = HEAD_MAX + ENC_MAX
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
    (503, "Service Unavailable"),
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
    top.append(e.let("acceptor_fn_t", k.fn_t(["t_stream", "t_i32", "t_pu8", "t_usize", "t_u64"], "t_void")))
    top.append(e.let("handler_fn_t", k.fn_t(["t_stream", "t_pu8", "t_usize", "t_u64"], "t_void")))
    top.append(e.let("stopper_fn_t", k.fn_t(["t_i32"], "t_void")))
    texts = [
        ("s_port_env", "PORT"),
        ("s_timeout_env", "HTTP_TIMEOUT_MS"),
        ("s_dot", "."),
        ("s_root_failed", "cannot resolve the working directory\n"),
        ("s_proc_fd", "/proc/self/fd/%lld"),
        ("s_dotdot_end", "/.."),
        ("s_any", "0.0.0.0"),
        ("s_listen_failed", "listen failed: %s\n"),
        ("s_accept_failed", "accept failed: %s\n"),
        ("s_listening", "listening on %d\n"),
        ("s_time", "%02lld:%02lld:%02lld UTC\n"),
        ("s_get", "GET "),
        ("s_head", "HEAD "),
        ("s_head_end", "\r\n\r\n"),
        ("s_dotdot", "/../"),
        ("s_index", "index.html"),
        ("s_empty", ""),
        ("s_file_path", ".%s%s"),
        ("s_hex", "0123456789ABCDEF"),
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

    def usize(n):
        return k.num(n, "t_usize")

    def i32(n):
        return k.num(n, "t_i32")

    def now():
        return io.ex("now", e.tup())

    def remaining():
        """What is left of the request's deadline (0 past it: a wait then times out at once)."""
        return e.if_else(k.ge(now(), v("deadline")), u64(0), k.sub(v("deadline"), now()))

    def owned_bytes(name, n):
        """Statements binding `name` to an owned buffer of `n` bytes and `<name>p` to its bytes (the vec's data: a
        plain pointer for libc, while the buffer is bound)."""
        return [let(name, io.ex("buf_new", usize(n))), let(name + "p", k.cast(e.fld(v(name), "data"), "t_pu8"))]

    def write_buf(stream, buf, len_):
        return io.await_op(timed(io.ex("write", stream, buf, usize(0), len_)))

    def write_text(stream, name):
        return e.seq(let("__wt", io.text_buf(name)), write_buf(stream, v("__wt"), k.num(k.clen(name), "t_usize")))

    def snprintf(buf, size, fmt, *args):
        return c("snprintf", buf, usize(size), k.cstr(fmt), *args)

    def fmt(name, buf, size, fmt_, *args):
        """Statements: `buf` formatted (at most `size` bytes with the NUL), its length (usize) bound as `name`: the
        bytes written, not the length the text would have had. snprintf's count is a C `int`, negative only when
        formatting fails (a bug with these formats: it traps); a non-negative one converts losslessly."""
        return [
            let(name + "_c", snprintf(buf, size, fmt_, *args)),
            k.if_(k.lt(v(name + "_c"), e.n(0)), k.trap()),
            let(name, usize(size - 1)),
            k.if_(k.lt(v(name + "_c"), e.n(size)), k.set(v(name), k.numc(v(name + "_c"), "t_usize"))),
        ]

    def timed(op):
        """The owned operation `op` with the request's deadline."""
        return io.ex("timeout", op, remaining())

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

    # urlenc(src, dst, cap): `src` (NUL-terminated) percent-encoded into `dst` (`cap` bytes with the NUL): its
    # length, or -1 when it does not fit. Unreserved bytes and `/` stay; everything else (a space, `%`, a quote, a
    # byte beyond ASCII) is `%XX`, so a decoded path goes back into a header as one token.
    def unreserved(ch):
        def between(lo, hi):
            return e.mb.operator_and(k.ge(ch, e.n(ord(lo))), k.le(ch, e.n(ord(hi))))

        plain = between("a", "z")
        for cond in [between("A", "Z"), between("0", "9")] + [k.eq(ch, e.n(ord(x))) for x in "-._~/"]:
            plain = e.mb.operator_or(plain, cond)
        return plain

    k.dep(
        top,
        "urlenc",
        ["src", "dst", "cap"],
        ["t_pu8", "t_pu8", "t_usize"],
        "t_i32",
        let("i", usize(0)),
        let("n", usize(0)),
        k.loop(
            "enc",
            let("ch", k.at(v("src"), v("i"))),
            k.if_(k.eq(v("ch"), e.n(0)), k.brk("enc")),
            k.if_(k.gt(k.add(v("n"), e.n(4)), v("cap")), k.ret(i32(-1))),
            k.if_else(
                unreserved(e.mb.as_(v("ch"), k.lo("t_i32"))),
                e.seq(k.set(k.at(v("dst"), v("n")), v("ch")), k.set(v("n"), k.add(v("n"), e.n(1)))),
                e.seq(
                    k.set(k.at(v("dst"), v("n")), k.num(ord("%"), "t_u8")),
                    k.set(k.at(v("dst"), k.add(v("n"), e.n(1))), k.at(k.cstr("s_hex"), k.div(v("ch"), e.n(16)))),
                    k.set(k.at(v("dst"), k.add(v("n"), e.n(2))), k.at(k.cstr("s_hex"), k.rem(v("ch"), e.n(16)))),
                    k.set(v("n"), k.add(v("n"), e.n(3))),
                ),
            ),
            k.set(v("i"), k.add(v("i"), e.n(1))),
        ),
        k.set(k.at(v("dst"), v("n")), k.num(0, "t_u8")),
        k.ret(k.wrap(v("n"), "t_i32")),
    )

    # ticker(ms): every `ms` milliseconds, the time of day (UTC) on stdout.
    ticker = e.seq(
        *owned_bytes("line", 64),
        *owned_bytes("tvb", 16),
        let("tv", k.cast(v("tvbp"), "t_p_timeval64")),
        k.loop(
            "ticks",
            io.await_op(io.ex("sleep", v("ms"))),
            k.lib("uv", "uv_gettimeofday", v("tv")),
            let("day", k.rem(k.fld(v("tv"), "sec"), e.n(86400))),
            *fmt(
                "n",
                v("linep"),
                64,
                "s_time",
                k.div(v("day"), e.n(3600)),
                k.rem(k.div(v("day"), e.n(60)), e.n(60)),
                k.rem(v("day"), e.n(60)),
            ),
            io.stdout(v("line"), usize(0), v("n")),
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

    def control(byte):
        """Whether the byte (an i32) is a control character (NUL included), which no path holds."""
        return e.mb.operator_or(k.lt(byte, e.n(32)), k.eq(byte, e.n(127)))

    decode = [
        let("src", usize(0)),
        let("dst", usize(0)),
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
                    k.if_(control(v("val")), fail(400)),
                    k.set(at(v("path"), v("dst")), k.wrap(v("val"), "t_u8")),
                    k.set(v("src"), k.add(v("src"), e.n(3))),
                ),
                e.seq(
                    k.if_(control(e.mb.as_(v("cur"), k.lo("t_i32"))), fail(400)),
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
            let("n", io.read_within(v("conn"), v("buf"), v("used"), k.sub(usize(REQ_MAX), v("used")), remaining())),
            k.if_(k.lt(v("n"), e.n(0)), k.set(v("code"), i32(-1)), k.brk("serve")),
            k.set(v("used"), k.add(v("used"), io.count(v("n")))),
            k.set(at(v("bufp"), v("used")), k.num(0, "t_u8")),
            k.if_(e.not_(k.is_null(c("strstr", v("bufp"), k.cstr("s_head_end")))), k.brk("fill")),
        ),
        let("head_only", i32(0)),
        # The method, then the path after its space (a pointer libc yields: a plain value into the buffer, which
        # stays bound and alive while the path is parsed).
        k.if_(
            k.eq(c("strncmp", v("bufp"), k.cstr("s_head"), k.num(5, "t_usize")), e.n(0)),
            k.set(v("head_only"), i32(1)),
        ),
        k.if_(
            e.mb.operator_and(
                k.eq(v("head_only"), e.n(0)),
                k.ne(c("strncmp", v("bufp"), k.cstr("s_get"), k.num(4, "t_usize")), e.n(0)),
            ),
            k.if_else(k.is_null(c("strchr", v("bufp"), i32(ord(" ")))), fail(400), fail(405)),
        ),
        let("path", k.add(c("strchr", v("bufp"), i32(ord(" "))), e.n(1))),
        let("sp", c("strchr", v("path"), i32(ord(" ")))),
        k.if_(k.is_null(v("sp")), fail(400)),
        k.set(at(v("sp"), 0), k.num(0, "t_u8")),
        let("q", c("strchr", v("path"), i32(ord("?")))),
        k.if_(e.not_(k.is_null(v("q"))), k.set(at(v("q"), 0), k.num(0, "t_u8"))),
        k.if_(e.not_(ch(v("path"), 0, "/")), fail(400)),
        *decode,
        let("plen", c("strlen", v("path"))),
        # A `..` component: inside the path, or ending it.
        k.if_(e.not_(k.is_null(c("strstr", v("path"), k.cstr("s_dotdot")))), fail(403)),
        k.if_(
            e.mb.operator_and(
                k.ge(v("plen"), e.n(3)),
                k.eq(c("strcmp", k.add(v("path"), k.sub(v("plen"), e.n(3))), k.cstr("s_dotdot_end")), e.n(0)),
            ),
            fail(403),
        ),
        let("suffix", k.cstr("s_empty")),
        k.if_(ch(v("path"), k.sub(v("plen"), e.n(1)), "/"), k.set(v("suffix"), k.cstr("s_index"))),
        *owned_bytes("fpath_b", REQ_MAX + 16),
        let("fpath", v("fpath_bp")),
        snprintf(v("fpath"), REQ_MAX + 16, "s_file_path", v("path"), v("suffix")),
        # The file owned: every way out of `serve` closes it. Out of descriptors: the peer may retry.
        let(
            "file",
            e.match_of(
                io.open(v("fpath"), k.lof("uv", "o_rdonly"), i32(0)),
                "f",
                None,
                p("file", e.call(e.fld(v("f"), "move"), e.tup())),
                p(
                    "err",
                    e.seq(
                        k.if_else(
                            k.eq(v("f"), k.lof("uv", "e_mfile")), k.set(v("code"), i32(503)), k.set(v("code"), i32(404))
                        ),
                        k.brk("serve"),
                    ),
                ),
            ),
        ),
        # The content type from the requested name, before `fpath` is reused.
        *content_type,
        # Where the descriptor really is (symbolic links followed): inside the root, or refused.
        snprintf(v("fpath"), REQ_MAX + 16, "s_proc_fd", k.numc(io.ex("file_fd", v("file")), "t_i64")),
        let("rl", io.realpath(v("fpath"), v("rbuf"))),
        k.if_(k.lt(v("rl"), e.n(0)), fail(404)),
        k.if_(
            e.not_(
                e.mb.operator_and(
                    k.eq(c("strncmp", v("rbufp"), v("root"), v("rootlen")), e.n(0)),
                    e.mb.operator_or(
                        k.eq(k.at(v("rbufp"), v("rootlen")), e.n(ord("/"))),
                        k.eq(k.at(v("rbufp"), v("rootlen")), e.n(0)),
                    ),
                )
            ),
            fail(403),
        ),
        let("size", io.fstat(v("file"))),
        k.if_(
            k.lt(v("size"), e.n(0)),
            k.if_(
                e.mb.operator_and(
                    k.eq(v("size"), k.lof("uv", "e_isdir")), e.not_(ch(v("path"), k.sub(v("plen"), e.n(1)), "/"))
                ),
                let("en", k.call("urlenc", v("path"), v("epathp"), usize(ENC_MAX))),
                k.if_(k.lt(v("en"), e.n(0)), fail(400)),
                *fmt("mn", v("hbufp"), HBUF, "s_moved", v("epathp")),
                write_buf(v("conn"), v("hbuf"), v("mn")),
                k.brk("serve"),
            ),
            fail(404),
        ),
        *fmt("hn", v("hbufp"), HBUF, "s_ok", v("ctype"), v("size")),
        let("sent", write_buf(v("conn"), v("hbuf"), v("hn"))),
        k.if_(
            e.mb.operator_and(k.eq(v("head_only"), e.n(0)), k.ge(v("sent"), e.n(0))),
            # Chunk by chunk: the next read runs while the previous chunk (its buffer moved into the write) goes out.
            let("fbuf", io.ex("buf_new", usize(CHUNK))),
            let("offset", k.num(0, "t_i64")),
            let("got", io.fread(v("file"), v("fbuf"), usize(0), usize(CHUNK), v("offset"))),
            k.loop(
                "body",
                k.if_(k.le(v("got"), e.n(0)), k.brk("body")),
                let(
                    "w",
                    timed(io.ex("write_own", v("conn"), e.call(e.fld(v("fbuf"), "move"), e.tup()), io.count(v("got")))),
                ),
                k.set(v("offset"), k.add(v("offset"), v("got"))),
                k.set(v("fbuf"), io.ex("buf_new", usize(CHUNK))),
                k.set(v("got"), io.fread(v("file"), v("fbuf"), usize(0), usize(CHUNK), v("offset"))),
                k.if_(k.lt(io.await_op(e.call(e.fld(v("w"), "move"), e.tup())), e.n(0)), k.brk("body")),
            ),
        ),
        k.brk("serve"),
    )
    errors = [k.if_(k.eq(v("code"), e.n(code)), write_text(v("conn"), "s_err_%d" % code)) for code, _ in ERRORS]
    handler = e.seq(
        let("deadline", k.add(now(), v("tmo"))),
        *owned_bytes("buf", REQ_MAX + 1),
        *owned_bytes("hbuf", HBUF),
        *owned_bytes("rbuf", PATH_MAX),
        *owned_bytes("epath", ENC_MAX),
        let("used", usize(0)),
        let("code", i32(0)),
        serve,
        *errors,
        # A lingering close: the write side shut, then what the peer still sends read away until it closes (closing
        # with unread bytes would reset the connection, losing the response).
        k.if_(
            k.ge(v("code"), e.n(0)),
            k.if_(
                k.ge(io.await_op(timed(io.ex("shutdown", v("conn")))), e.n(0)),
                let("drained", usize(0)),
                k.loop(
                    "drain",
                    k.if_(k.ge(v("drained"), e.n(DRAIN_MAX)), k.brk("drain")),
                    let("dn", io.read_within(v("conn"), v("buf"), usize(0), usize(REQ_MAX), remaining())),
                    k.if_(k.lt(v("dn"), e.n(0)), k.brk("drain")),
                    k.set(v("drained"), k.add(v("drained"), io.count(v("dn")))),
                ),
            ),
        ),
    )
    tasks.coro(e, k, top, "handler", ["conn", "root", "rootlen", "tmo"], "handler_fn_t", handler)

    # acceptor(listener, port): a handler task per connection, each owning its connection; an accept that fails is
    # reported and retried after a pause (a full descriptor table clears as connections close).
    acceptor = e.seq(
        *owned_bytes("line", HEAD_MAX),
        *fmt("n", v("linep"), HEAD_MAX, "s_listening", v("port")),
        io.stdout(v("line"), usize(0), v("n")),
        k.loop(
            "conns",
            let("conn", io.ex("tcp_new", e.tup())),
            let("st", io.accept(v("listener"), v("conn"))),
            k.if_(
                k.lt(v("st"), e.n(0)),
                *fmt(
                    "en", v("linep"), HEAD_MAX, "s_accept_failed", k.lib("uv", "uv_strerror", k.wrap(v("st"), "t_i32"))
                ),
                io.stdout(v("line"), usize(0), v("en")),
                io.await_op(io.ex("sleep", u64(ACCEPT_RETRY_MS))),
                k.cont("conns"),
            ),
            tasks.spawn(e, k, "handler", e.call(e.fld(v("conn"), "move"), e.tup()), v("root"), v("rootlen"), v("tmo")),
        ),
    )
    tasks.coro(e, k, top, "acceptor", ["listener", "port", "root", "rootlen", "tmo"], "acceptor_fn_t", acceptor)

    # stopper(signum): once the signal comes, the executor stops.
    stopper = e.seq(io.await_op(io.ex("signal", v("signum"))), io.ex("stop", e.tup()))
    tasks.coro(e, k, top, "stopper", ["signum"], "stopper_fn_t", stopper)

    body = e.mb.labeled(
        "main",
        e.seq(
            # SIGPIPE (13) ignored: SIG_IGN is the handler address 1.
            k.lib("c_linux", "signal", i32(13), conv(e, k.lof("llvm", "int_to_ptr"), k.num(1, "t_i64"), k.lo("t_pv"))),
            let("port_s", c("getenv", k.cstr("s_port_env"))),
            let("port", i32(DEFAULT_PORT)),
            k.if_(e.not_(k.is_null(v("port_s"))), k.set(v("port"), c("atoi", v("port_s")))),
            let("tmo_s", c("getenv", k.cstr("s_timeout_env"))),
            let("tmo", u64(DEFAULT_TIMEOUT_MS)),
            k.if_(e.not_(k.is_null(v("tmo_s"))), k.set(v("tmo"), k.numc(c("atoi", v("tmo_s")), "t_u64"))),
            # The root: the working directory resolved (`/` compares as the empty prefix).
            let("root", c("realpath", k.cstr("s_dot"), k.null("t_pu8"))),
            k.if_(
                k.is_null(v("root")),
                e.call(k.lof("c", "printf"), e.tup(k.cstr("s_root_failed"))),
                e.mb.return_to("main", i32(1)),
            ),
            let("rootlen", c("strlen", v("root"))),
            k.if_(k.eq(v("rootlen"), e.n(1)), k.set(v("rootlen"), usize(0))),
            let("listener", io.ex("tcp_new", e.tup())),
            let("r", io.ex("tcp_listen", v("listener"), k.cstr("s_any"), v("port"), i32(BACKLOG))),
            k.if_(
                k.lt(v("r"), e.n(0)),
                c("printf", k.cstr("s_listen_failed"), k.lib("uv", "uv_strerror", v("r"))),
                e.mb.return_to("main", i32(1)),
            ),
            tasks.spawn(e, k, "ticker", u64(TICK_MS)),
            tasks.spawn(
                e,
                k,
                "acceptor",
                e.call(e.fld(v("listener"), "move"), e.tup()),
                v("port"),
                v("root"),
                v("rootlen"),
                v("tmo"),
            ),
            tasks.spawn(e, k, "stopper", k.lof("uv", "sig_term")),
            tasks.spawn(e, k, "stopper", k.lof("uv", "sig_int")),
            e.mb.return_to("main", io.ex("run", e.tup())),
        ),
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
    top.append(root_mode_finish(mode, e, e.v("platform"), v("ll")))
    return top
