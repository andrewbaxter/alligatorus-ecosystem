"""http-static-uv.atz: a static file web server (HTTP/1.1, over http.atz) on executor-uv.atz that also prints the time
(UTC, `HH:MM:SS UTC`) to stdout every second.

`main` ignores SIGPIPE (a peer closing early is a failed write, not a signal), resolves the working directory (the
root: libc's `realpath`, copied into an owned byte vec), listens on 0.0.0.0 at `$PORT` (8080 without it; the
executor's `tcp_listen` takes an IPv4 address, so the server is IPv4-only), spawns `ticker`, `acceptor` (checked
spawns: `ex.task`; the listener and the root move into the acceptor) and a `stopper` per SIGTERM and SIGINT (either
stops the executor: every task is destroyed, closing what it holds, and the process exits 0), then runs the executor;
every task prints through the executor's stdout. `acceptor` prints `listening on <port>` and accepts each connection
into a fresh owned stream it wraps in a library connection (`conn_new`, a head buffer of 8 KiB) and moves into a new
`handler` task with its own copy of the root (an accept error is printed and retried after 100 ms).

A handler serves requests on its connection until the peer stops keeping it (`conn_keep_alive`: HTTP/1.1 without
`Connection: close`, HTTP/1.0 with `keep-alive`), pipelined requests included, each under one deadline
(`$HTTP_TIMEOUT_MS` after the request starts, 10 s without it): the head is read by the library (`request_read`: the
`Host` rule, `Expect: 100-continue` and the body framing are its), the request body, if any, is read away
(`body_discard`: this server takes no body), then the request is answered. `GET` and `HEAD` are served (a `HEAD`
response is the head alone, with the length it would have had); any other method is 405 with `Allow: GET, HEAD`, the
connection kept. The target's query is dropped and the path percent-decoded (a target not starting with `/`, an
escape that is not two hex digits, a control character in the path, decoded or not, is 400; a `..` component,
anywhere, is 403), then served relative to the root: `index.html` for a path ending in `/`, a 301 to `<path>/` for a
directory (the path percent-encoded again in the `Location`), 404 for anything missing or not a regular file, 503
when the process is out of descriptors, 403 for a file whose resolved path (`/proc/self/fd/<fd>` through
`fs_realpath`, symbolic links followed) leaves the root. A file is sent with `Content-Length` and a `Content-Type` from
its extension, in 64 KiB chunks, each read while the previous one is written. Every response carries `Connection:
close` when the connection is not kept (HTTP/1.0 without `keep-alive`, a `Connection: close`), and the error statuses
have a `text/plain` body naming them. A head the library refuses is answered and the connection closed: malformed
framing (a request line or header the codec refuses, a missing `Host` in HTTP/1.1, conflicting framing) 400, a head
over 8 KiB 431, a transfer coding the library does not decode 501; a failed read or write (the deadline among them)
ends the connection unanswered. Once the connection is done, its write side shuts and what the peer still sends is
read away until it closes (`drain`), so unread bytes never reset the connection before the peer has the response.

Deliberately not here: `Range`, `ETag`/conditional requests (`If-*`), a `Date` header, directory listings,
absolute-form targets (`GET http://host/path`: 400) and TLS. The connection, the files and the buffers are owned
(executor-uv.atz, http.atz): they close when the handler's bindings drop, whichever way it leaves.
"""

from ..llvm.kit import Kit
from ..eco_mb import p
from ..target_mb import conv
from ..root_mode import APP, platform_let, root_mode_finish
from ..http import http
from . import tasks

FILE = "http-static-uv.atz"

DEFAULT_PORT = 8080
DEFAULT_TIMEOUT_MS = 10000
PATH_MAX = 4096
BACKLOG = 128
TICK_MS = 1000
# the connection's head buffer: a longer head is 431
CAP = 8192
CHUNK = 65536
LINE_MAX = 1024
ACCEPT_RETRY_MS = 100
# the handler address that ignores a signal
SIG_IGN = 1

CONTENT_TYPES = [
    (".html", "text/html; charset=utf-8"),
    (".htm", "text/html; charset=utf-8"),
    (".txt", "text/plain; charset=utf-8"),
    (".css", "text/css; charset=utf-8"),
    (".js", "text/javascript; charset=utf-8"),
    (".mjs", "text/javascript; charset=utf-8"),
    (".json", "application/json"),
    (".xml", "application/xml"),
    (".svg", "image/svg+xml"),
    (".png", "image/png"),
    (".jpg", "image/jpeg"),
    (".jpeg", "image/jpeg"),
    (".gif", "image/gif"),
    (".webp", "image/webp"),
    (".ico", "image/x-icon"),
    (".woff2", "font/woff2"),
    (".pdf", "application/pdf"),
    (".wasm", "application/wasm"),
]
CONTENT_TYPE_DEFAULT = "application/octet-stream"

REASONS = {
    200: "OK",
    301: "Moved Permanently",
    400: "Bad Request",
    403: "Forbidden",
    404: "Not Found",
    405: "Method Not Allowed",
    431: "Request Header Fields Too Large",
    501: "Not Implemented",
    503: "Service Unavailable",
}
# the statuses answered with a `text/plain` body naming them
ERRORS = [400, 403, 404, 405, 431, 501, 503]
# the fields of the library the app binds under the same names
LIB_NAMES = [
    "conn",
    "error",
    "t_Request",
    "t_Response",
    "bytes",
    "bytes_ref",
    "bytes_mut",
    "bytes_new",
    "headers_new",
    "header",
    "conn_new",
    "conn_keep_alive",
    "text_eq",
    "request_read",
    "body_discard",
    "response_write",
    "body_write",
    "body_end",
    "shutdown",
    "drain",
]


def module(e, mode=APP):
    k = Kit(e)
    top = []
    k.bind(top)
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    tasks.bind_libs(e, k, top)
    top.append(e.let("option", e.import_local("option", "option-llvm.atz")))
    top.append(e.let("http", e.import_local("http", http.FILE)))
    top.append(e.let("h", e.call(e.fld(e.v("http"), "lib"), e.call(e.fld(e.v("http"), "setup"), e.tup()))))
    for name in LIB_NAMES:
        top.append(e.let(name, e.fld(e.v("h"), name)))
    # a hex digit's value, when the byte is one
    top.append(e.let("option_u8", e.call(e.fld(e.v("option"), "type"), e.v("t_u8"))))
    top.append(e.let("t_option_u8", e.fld(e.v("option_u8"), "type")))
    top.append(e.let("t_p_timeval64", e.fld(e.v("uv"), "p_timeval64")))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))
    top.append(e.let("t_stream", e.fld(e.v("ex"), "stream")))
    top.append(e.let("ticker_fn_t", k.fn_t(["t_u64"], "t_void")))
    top.append(e.let("acceptor_fn_t", k.fn_t(["t_stream", "t_i32", "bytes", "t_u64"], "t_void")))
    top.append(e.let("handler_fn_t", k.fn_t(["conn", "bytes", "t_u64"], "t_void")))
    top.append(e.let("stopper_fn_t", k.fn_t(["t_i32"], "t_void")))
    texts = [
        ("s_port_env", "PORT"),
        ("s_timeout_env", "HTTP_TIMEOUT_MS"),
        ("s_dot", "."),
        ("s_root_failed", "cannot resolve the working directory\n"),
        ("s_proc_fd", "/proc/self/fd/"),
        ("s_any", "0.0.0.0"),
        ("s_listen_failed", "listen failed: %s\n"),
        ("s_accept_failed", "accept failed: %s\n"),
        ("s_listening", "listening on %d\n"),
        ("s_time", "%02lld:%02lld:%02lld UTC\n"),
        ("s_get", "GET"),
        ("s_head", "HEAD"),
        ("s_http11", "HTTP/1.1"),
        ("s_index", "index.html"),
        ("s_content_type", "content-type"),
        ("s_content_length", "content-length"),
        ("s_connection", "connection"),
        ("s_close", "close"),
        ("s_location", "location"),
        ("s_allow", "allow"),
        ("s_allowed", "GET, HEAD"),
        ("s_zero", "0"),
        ("s_text_plain", "text/plain; charset=utf-8"),
        ("s_ct_default", CONTENT_TYPE_DEFAULT),
    ]
    for i, (ext, ct) in enumerate(CONTENT_TYPES):
        texts.append(("s_ext_%d" % i, ext))
        texts.append(("s_ct_%d" % i, ct))
    for code, reason in REASONS.items():
        texts.append(("s_reason_%d" % code, reason))
    for code in ERRORS:
        body = "%d %s\n" % (code, REASONS[code])
        texts.append(("s_err_%d" % code, body))
        texts.append(("s_err_len_%d" % code, str(len(body))))
    for name, text_ in texts:
        k.text(top, name, text_)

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

    def u8(n):
        return k.num(n, "t_u8")

    def lib(name, *args):
        """A call of the library dependency `name`."""
        return e.call(k.lo(name), args[0] if len(args) == 1 else e.tup(*args))

    def awaited(name, *args):
        """The library coroutine `name` awaited in place: its `call` (a borrow passed is lent for the await)."""
        return e.call(k.lof(name, "call"), args[0] if len(args) == 1 else e.tup(*args))

    def now():
        return io.ex("now", e.tup())

    fmt = k.snprintf_len

    def owned_bytes(name, n):
        """Statements binding `name` to an owned buffer of `n` zero bytes and `<name>p` to its bytes (the vec's data:
        what `snprintf` formats into, while the buffer is bound)."""
        return [let(name, io.ex("buf_new", usize(n))), let(name + "p", k.cast(e.fld(v(name), "data"), "t_pu8"))]

    def blen(b):
        """The length (usize) of the byte vec `b`."""
        return k.num(e.fld(b, "len"), "t_usize")

    def bat(b, i):
        """Byte `i` of the byte vec `b`, in place (bounds-checked)."""
        return e.call(e.fld(b, "at"), i)

    def push(b, byte):
        return k.m(b, "push", byte)

    # a new owned byte vec of a text dependency (no NUL)
    text = io.text_buf

    def copy(b):
        """A new owned byte vec holding the bytes of `b`."""
        return e.mb.labeled(
            "__cp",
            e.seq(
                let("__cb", lib("bytes_new", e.tup())),
                k.m(v("__cb"), "extend", k.m(b, "slice")),
                e.mb.return_to("__cp", e.call_m0(v("__cb"), "move")),
            ),
        )

    def texts_let(*names):
        """Statements: each text dependency `s_<name>` of `names` as an owned byte vec `b_<name>` (what the library's
        calls borrow)."""
        return [let("b_" + name, text("s_" + name)) for name in names]

    def b(name):
        return v("b_" + name)

    def push_header(hl, name, value):
        """Statement: the header `name` (a text dependency) saying `value` (an owned byte vec expression) pushed onto
        the header list `hl`."""
        return k.m(hl, "push", lib("header", text(name), value))

    def response(status, hl):
        return e.mb.as_(
            e.rec(
                p("version", text("s_http11")),
                p("status", k.num(status, "t_u16")),
                p("reason", text("s_reason_%d" % status)),
                p("headers", hl),
            ),
            k.lo("t_Response"),
        )

    def send(status, hl, head_only):
        """Statements: the response `status` with the headers `hl` (an owned header list binding's name) written."""
        return [
            let("__resp", response(status, e.call_m0(v(hl), "move"))),
            awaited("response_write", v("conn"), v("__resp"), head_only, v("dl")),
        ]

    def digit(x):
        """The hex digit (a u8) for the value `x` (a u8 below 16)."""
        return k.if_else(k.lt(x, e.n(10)), k.add(x, u8(ord("0"))), k.add(x, u8(ord("A") - 10)))

    def is_between(ch, lo, hi):
        return k.and_(k.ge(ch, e.n(ord(lo))), k.le(ch, e.n(ord(hi))))

    def control(byte):
        """Whether the byte (a u8) is a control character (NUL included), which no path holds."""
        return k.or_(k.lt(byte, e.n(32)), k.eq(byte, e.n(127)))

    def incr(name, by=1):
        return k.set(v(name), k.add(v(name), e.n(by)))

    # hexval(ch): the value of a hex digit, `none` for anything else.
    def digit_range(lo, hi, base):
        return k.if_(is_between(v("ch"), lo, hi), k.ret(k.some("option_u8", k.sub(v("ch"), u8(ord(lo) - base)))))

    k.dep(
        top,
        "hexval",
        ["ch"],
        ["t_u8"],
        "t_option_u8",
        digit_range("0", "9", 0),
        digit_range("a", "f", 10),
        digit_range("A", "F", 10),
        k.ret(k.none("option_u8")),
    )

    # decode(target, dst): the request target's path (what is before its `?`) percent-decoded onto `dst`: whether it
    # is a path this server takes (starting with `/`, every escape two hex digits, no control character).
    def hex_at(i, var):
        """Statement: `var` the value of the hex digit at `i` of the target, or the decoding refused."""
        return let(
            var,
            e.match_of(
                k.call("hexval", bat(v("target"), i)), "__d", None, p("some", v("__d")), p("none", k.ret(k.b(False)))
            ),
        )

    k.dep(
        top,
        "decode",
        ["target", "dst"],
        ["bytes_ref", "bytes_mut"],
        "t_i1",
        let("n", blen(v("target"))),
        k.if_(k.or_(k.eq(v("n"), e.n(0)), k.ne(bat(v("target"), usize(0)), e.n(ord("/")))), k.ret(k.b(False))),
        let("i", usize(0)),
        k.loop(
            "dec",
            k.if_(k.ge(v("i"), v("n")), k.brk("dec")),
            let("cur", bat(v("target"), v("i"))),
            k.if_(k.eq(v("cur"), e.n(ord("?"))), k.brk("dec")),
            k.if_else(
                k.eq(v("cur"), e.n(ord("%"))),
                e.seq(
                    k.if_(k.gt(k.add(v("i"), e.n(3)), v("n")), k.ret(k.b(False))),
                    hex_at(k.add(v("i"), e.n(1)), "hi"),
                    hex_at(k.add(v("i"), e.n(2)), "lo"),
                    let("val", k.add(k.mul(v("hi"), u8(16)), v("lo"))),
                    k.if_(control(v("val")), k.ret(k.b(False))),
                    push(v("dst"), v("val")),
                    incr("i", 3),
                ),
                e.seq(
                    k.if_(control(v("cur")), k.ret(k.b(False))),
                    push(v("dst"), v("cur")),
                    incr("i"),
                ),
            ),
        ),
        k.ret(k.b(True)),
    )

    # encode(src, dst): `src` percent-encoded onto `dst`. Unreserved bytes and `/` stay; everything else (a space, `%`,
    # a quote, a byte beyond ASCII) is `%XX`, so a decoded path goes back into a header as one token.
    def unreserved(ch):
        plain = is_between(ch, "a", "z")
        for cond in [is_between(ch, "A", "Z"), is_between(ch, "0", "9")] + [k.eq(ch, e.n(ord(x))) for x in "-._~/"]:
            plain = k.or_(plain, cond)
        return plain

    k.dep(
        top,
        "encode",
        ["src", "dst"],
        ["bytes_ref", "bytes_mut"],
        "t_void",
        let("n", blen(v("src"))),
        let("i", usize(0)),
        k.loop(
            "enc",
            k.if_(k.ge(v("i"), v("n")), k.brk("enc")),
            let("ch", bat(v("src"), v("i"))),
            k.if_else(
                unreserved(v("ch")),
                push(v("dst"), v("ch")),
                e.seq(
                    push(v("dst"), u8(ord("%"))),
                    push(v("dst"), digit(k.div(v("ch"), u8(16)))),
                    push(v("dst"), digit(k.rem(v("ch"), u8(16)))),
                ),
            ),
            incr("i"),
        ),
        k.ret(),
    )

    # has_dotdot(path): whether the path (starting with `/`) has a `..` component: `/..` followed by `/` or its end.
    k.dep(
        top,
        "has_dotdot",
        ["path"],
        ["bytes_ref"],
        "t_i1",
        let("n", blen(v("path"))),
        let("i", usize(0)),
        k.loop(
            "scan",
            k.if_(k.gt(k.add(v("i"), e.n(3)), v("n")), k.brk("scan")),
            k.if_(
                k.and_(
                    k.and_(
                        k.eq(bat(v("path"), v("i")), e.n(ord("/"))),
                        k.eq(bat(v("path"), k.add(v("i"), e.n(1))), e.n(ord("."))),
                    ),
                    k.and_(
                        k.eq(bat(v("path"), k.add(v("i"), e.n(2))), e.n(ord("."))),
                        k.or_(
                            k.eq(k.add(v("i"), e.n(3)), v("n")),
                            k.eq(bat(v("path"), k.add(v("i"), e.n(3))), e.n(ord("/"))),
                        ),
                    ),
                ),
                k.ret(k.b(True)),
            ),
            incr("i"),
        ),
        k.ret(k.b(False)),
    )

    # ends_with(a, b): whether the byte vec `a` ends with the bytes of `b`.
    k.dep(
        top,
        "ends_with",
        ["a", "b"],
        ["bytes_ref", "bytes_ref"],
        "t_i1",
        let("n", blen(v("a"))),
        let("m", blen(v("b"))),
        k.if_(k.lt(v("n"), v("m")), k.ret(k.b(False))),
        let("start", k.sub(v("n"), v("m"))),
        let("i", usize(0)),
        k.loop(
            "cmp",
            k.if_(k.ge(v("i"), v("m")), k.brk("cmp")),
            k.if_(k.ne(bat(v("a"), k.add(v("start"), v("i"))), bat(v("b"), v("i"))), k.ret(k.b(False))),
            incr("i"),
        ),
        k.ret(k.b(True)),
    )

    # within_root(real, n, root): whether the `n` bytes of the resolved path `real` are the root (`/` is the empty
    # root) or below it: the root, then `/` or the end.
    k.dep(
        top,
        "within_root",
        ["real", "n", "root"],
        ["bytes_ref", "t_usize", "bytes_ref"],
        "t_i1",
        let("m", blen(v("root"))),
        k.if_(k.lt(v("n"), v("m")), k.ret(k.b(False))),
        let("i", usize(0)),
        k.loop(
            "cmp",
            k.if_(k.ge(v("i"), v("m")), k.brk("cmp")),
            k.if_(k.ne(bat(v("real"), v("i")), bat(v("root"), v("i"))), k.ret(k.b(False))),
            incr("i"),
        ),
        k.ret(k.or_(k.eq(v("n"), v("m")), k.eq(bat(v("real"), v("m")), e.n(ord("/"))))),
    )

    # push_u64(dst, n): the decimal digits of `n` pushed onto `dst`.
    k.dep(
        top,
        "push_u64",
        ["dst", "n"],
        ["bytes_mut", "t_u64"],
        "t_void",
        let("div", u64(1)),
        k.loop(
            "widen",
            k.if_(k.lt(k.div(v("n"), v("div")), e.n(10)), k.brk("widen")),
            k.set(v("div"), k.mul(v("div"), e.n(10))),
        ),
        k.loop(
            "digits",
            push(v("dst"), k.add(k.wrap(k.rem(k.div(v("n"), v("div")), e.n(10)), "t_u8"), u8(ord("0")))),
            k.if_(k.eq(v("div"), e.n(1)), k.brk("digits")),
            k.set(v("div"), k.div(v("div"), e.n(10))),
        ),
        k.ret(),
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

    # handler(conn, root, tmo): the requests of one connection, each answered; then the connection (owned) closes as
    # the task ends.
    def fail(code):
        return e.seq(k.set(v("code"), i32(code)), k.brk("serve"))

    def common_headers(hl, length):
        """Statements: `Content-Length` (`length`, an owned byte vec expression) and, for a connection not kept,
        `Connection: close` pushed onto `hl`."""
        return [
            push_header(hl, "s_content_length", length),
            k.if_(v("close"), push_header(hl, "s_connection", text("s_close"))),
        ]

    def send_status(code):
        """Statements: the error status `code` with its `text/plain` body (unless `head_only`) written."""
        return [
            let("ehl", lib("headers_new", e.tup())),
            push_header(v("ehl"), "s_content_type", text("s_text_plain")),
            *common_headers(v("ehl"), text("s_err_len_%d" % code)),
            *([push_header(v("ehl"), "s_allow", text("s_allowed"))] if code == 405 else []),
            *send(code, "ehl", v("head_only")),
            k.if_(
                e.not_(v("head_only")),
                let("eb", text("s_err_%d" % code)),
                awaited("body_write", v("conn"), v("eb"), usize(0), blen(v("eb")), v("dl")),
            ),
        ]

    def last_is_slash(path):
        return k.eq(bat(path, k.sub(blen(path), e.n(1))), e.n(ord("/")))

    content_type = e.mb.labeled(
        "ct",
        e.seq(
            *[
                k.if_(k.call("ends_with", v("fpath"), b("ext_%d" % i)), e.mb.return_to("ct", text("s_ct_%d" % i)))
                for i in range(len(CONTENT_TYPES))
            ],
            e.mb.return_to("ct", text("s_ct_default")),
        ),
    )

    def fs_read_start(buf):
        """The pending read of the next chunk into `buf` at the file's `offset`."""
        return io.ex("fs_read", v("file"), v(buf), usize(0), usize(CHUNK), v("offset"))

    def half(cur, got, nxt, got_nxt):
        """Statements: the next chunk read into `nxt` while the `got` bytes of `cur` go out; `got_nxt` its count."""
        return [
            k.set(v("offset"), k.add(v("offset"), v(got))),
            let("pending_" + nxt, fs_read_start(nxt)),
            awaited("body_write", v("conn"), v(cur), usize(0), io.count(v(got)), v("dl")),
            k.set(v(got_nxt), io.await_pending("fs_read", e.call_m0(v("pending_" + nxt), "move"))),
            k.if_(k.le(v(got_nxt), e.n(0)), k.brk("body")),
        ]

    serve = k.loop(
        "serve",
        k.if_(e.not_(k.call("decode", e.fld(v("req"), "target"), v("path"))), fail(400)),
        k.if_(k.call("has_dotdot", v("path")), fail(403)),
        # the file's path: the root is the working directory
        let("fpath", lib("bytes_new", e.tup())),
        push(v("fpath"), u8(ord("."))),
        k.m(v("fpath"), "extend", k.m(v("path"), "slice")),
        let("dir", last_is_slash(v("path"))),
        k.if_(v("dir"), k.m(v("fpath"), "extend", k.m(b("index"), "slice"))),
        # The file owned: every way out of `serve` closes it. Out of descriptors: the peer may retry.
        let(
            "file",
            e.match_of(
                io.open(v("fpath"), k.lof("uv", "o_rdonly"), i32(0)),
                "f",
                None,
                p("file", e.call_m0(v("f"), "move")),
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
        # Where the descriptor really is (symbolic links followed): inside the root, or refused.
        let("proc", text("s_proc_fd")),
        k.call("push_u64", v("proc"), k.numc(io.ex("file_fd", v("file")), "t_u64")),
        let("rl", io.realpath(v("proc"), v("rbuf"))),
        k.if_(k.lt(v("rl"), e.n(0)), fail(404)),
        k.if_(e.not_(k.call("within_root", v("rbuf"), io.count(v("rl")), v("root"))), fail(403)),
        let("size", io.fstat(v("file"))),
        k.if_(
            k.lt(v("size"), e.n(0)),
            k.if_(
                k.and_(k.eq(v("size"), k.lof("uv", "e_isdir")), e.not_(v("dir"))),
                # a directory asked without its slash: moved to the slashed path, encoded again
                let("loc", lib("bytes_new", e.tup())),
                k.call("encode", v("path"), v("loc")),
                push(v("loc"), u8(ord("/"))),
                let("mhl", lib("headers_new", e.tup())),
                push_header(v("mhl"), "s_location", e.call_m0(v("loc"), "move")),
                *common_headers(v("mhl"), text("s_zero")),
                *send(301, "mhl", v("head_only")),
                k.brk("serve"),
            ),
            fail(404),
        ),
        let("length", lib("bytes_new", e.tup())),
        k.call("push_u64", v("length"), k.numc(v("size"), "t_u64")),
        let("ohl", lib("headers_new", e.tup())),
        push_header(v("ohl"), "s_content_type", content_type),
        *common_headers(v("ohl"), e.call_m0(v("length"), "move")),
        *send(200, "ohl", v("head_only")),
        k.if_(
            e.not_(v("head_only")),
            # Chunk by chunk, two buffers: the next read runs while the previous chunk goes out.
            let("fa", io.ex("buf_new", usize(CHUNK))),
            let("fb", io.ex("buf_new", usize(CHUNK))),
            let("offset", k.num(0, "t_i64")),
            let("got_a", io.fread(v("file"), v("fa"), usize(0), usize(CHUNK), v("offset"))),
            let("got_b", k.num(0, "t_i64")),
            k.loop(
                "body",
                k.if_(k.le(v("got_a"), e.n(0)), k.brk("body")),
                *half("fa", "got_a", "fb", "got_b"),
                *half("fb", "got_b", "fa", "got_a"),
            ),
        ),
        k.brk("serve"),
    )
    one_request = e.seq(
        let("req", awaited("request_read", v("conn"), v("dl"))),
        # this server takes no body: what the request carries is read away (its `Expect` answered by the library)
        awaited("body_discard", v("conn"), v("dl")),
        let("head_only", lib("text_eq", e.fld(v("req"), "method"), b("head"))),
        let("close", e.not_(lib("conn_keep_alive", v("conn")))),
        let("code", i32(0)),
        k.if_else(
            k.or_(v("head_only"), lib("text_eq", e.fld(v("req"), "method"), b("get"))),
            e.seq(let("path", lib("bytes_new", e.tup())), serve),
            k.set(v("code"), i32(405)),
        ),
        *[k.if_(k.eq(v("code"), e.n(code)), *send_status(code)) for code in ERRORS],
        awaited("body_end", v("conn"), v("dl")),
        k.if_(v("close"), k.brk("requests")),
    )

    def refused(code):
        """Statements: a head the library refused answered `code` with `Connection: close` (the write's own failure
        ends the connection anyway) and the connection done."""
        return [
            e.mb.try_catch_finally(
                e.seq(
                    let("head_only", k.b(False)),
                    let("close", k.b(True)),
                    *send_status(code),
                    awaited("body_end", v("conn"), v("dl")),
                ),
                ("__e2", k.lo("error"), e.seq()),
                None,
            ),
            k.brk("requests"),
        ]

    handler = e.seq(
        *owned_bytes("rbuf", PATH_MAX),
        *texts_let("get", "head", "index", *["ext_%d" % i for i in range(len(CONTENT_TYPES))]),
        k.loop(
            "requests",
            let("dl", k.add(now(), v("tmo"))),
            e.mb.try_catch_finally(
                one_request,
                (
                    "err",
                    k.lo("error"),
                    e.match_of(
                        v("err"),
                        "__pl",
                        k.brk("requests"),
                        p("malformed", e.seq(*refused(400))),
                        p("unsupported", e.seq(*refused(501))),
                        p("too_large", e.seq(*refused(431))),
                    ),
                ),
                None,
            ),
        ),
        # the write side shut, then what the peer still sends read away until it closes
        let("dl", k.add(now(), v("tmo"))),
        e.mb.try_catch_finally(
            e.seq(awaited("shutdown", v("conn"), v("dl")), awaited("drain", v("conn"), v("dl"))),
            ("__e3", k.lo("error"), e.seq()),
            None,
        ),
    )
    tasks.coro(e, k, top, "handler", ["conn", "root", "tmo"], "handler_fn_t", handler)

    # acceptor(listener, port, root, tmo): a handler task per connection, each owning its connection and a copy of
    # the root; an accept that fails is reported and retried after a pause (a full descriptor table clears as
    # connections close).
    acceptor = e.seq(
        *owned_bytes("line", LINE_MAX),
        *fmt("n", v("linep"), LINE_MAX, "s_listening", v("port")),
        io.stdout(v("line"), usize(0), v("n")),
        k.loop(
            "conns",
            let("tcp", io.ex("tcp_new", e.tup())),
            let("st", io.accept(v("listener"), v("tcp"))),
            k.if_(
                k.lt(v("st"), e.n(0)),
                *fmt(
                    "en", v("linep"), LINE_MAX, "s_accept_failed", k.lib("uv", "uv_strerror", k.wrap(v("st"), "t_i32"))
                ),
                io.stdout(v("line"), usize(0), v("en")),
                io.await_op(io.ex("sleep", u64(ACCEPT_RETRY_MS))),
                k.cont("conns"),
            ),
            # (a connection over a capacity of zero is refused: this server's would be its own bug)
            e.mb.try_catch_finally(
                tasks.spawn(
                    e,
                    k,
                    "handler",
                    lib("conn_new", e.call_m0(v("tcp"), "move"), usize(CAP)),
                    copy(v("root")),
                    v("tmo"),
                ),
                ("__e4", k.lo("error"), k.trap()),
                None,
            ),
        ),
    )
    tasks.coro(e, k, top, "acceptor", ["listener", "port", "root", "tmo"], "acceptor_fn_t", acceptor)

    # stopper(signum): once the signal comes, the executor stops.
    stopper = e.seq(io.await_op(io.ex("signal", v("signum"))), io.ex("stop", e.tup()))
    tasks.coro(e, k, top, "stopper", ["signum"], "stopper_fn_t", stopper)

    body = tasks.main_body(
        e,
        k,
        k.lib(
            "c_linux",
            "signal",
            k.lof("uv", "sig_pipe"),
            conv(e, k.lof("llvm", "int_to_ptr"), k.num(SIG_IGN, "t_i64"), k.lo("t_pv")),
        ),
        let("port_s", c("getenv", k.cstr("s_port_env"))),
        let("port", i32(DEFAULT_PORT)),
        k.if_(e.not_(k.is_null(v("port_s"))), k.set(v("port"), c("atoi", v("port_s")))),
        let("tmo_s", c("getenv", k.cstr("s_timeout_env"))),
        let("tmo", u64(DEFAULT_TIMEOUT_MS)),
        k.if_(e.not_(k.is_null(v("tmo_s"))), k.set(v("tmo"), k.numc(c("atoi", v("tmo_s")), "t_u64"))),
        # The root: the working directory resolved, as an owned byte vec (`/` is the empty root: every path is below
        # it).
        let("root_c", c("realpath", k.cstr("s_dot"), k.null("t_pu8"))),
        k.if_(
            k.is_null(v("root_c")),
            e.call(k.lof("c", "printf"), e.tup(k.cstr("s_root_failed"))),
            e.mb.return_to("main", i32(1)),
        ),
        let("root", io.bytes_of(v("root_c"), c("strlen", v("root_c")))),
        c("free", k.cast(v("root_c"), "t_pv")),
        k.if_(k.eq(blen(v("root")), e.n(1)), k.m(v("root"), "clear")),
        let("listener", io.ex("tcp_new", e.tup())),
        let("any", io.text_buf("s_any")),
        let("r", io.ex("tcp_listen", v("listener"), v("any"), k.wrap(v("port"), "t_u16"), i32(BACKLOG))),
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
            e.call_m0(v("listener"), "move"),
            v("port"),
            e.call_m0(v("root"), "move"),
            v("tmo"),
        ),
        tasks.spawn(e, k, "stopper", k.lof("uv", "sig_term")),
        tasks.spawn(e, k, "stopper", k.lof("uv", "sig_int")),
        e.mb.return_to("main", io.ex("run", e.tup())),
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
