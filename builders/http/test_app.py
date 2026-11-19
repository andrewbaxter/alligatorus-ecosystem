"""http-test.atz: an llvm app checking http.atz with a server and a client in one process (tests/http/http-test.py
drives it over real sockets and against a Python peer server). `main` listens on 127.0.0.1 at a free port, prints
`listening on <port>`, spawns the acceptor, the client (given the port, `$PEER_PORT`: a server to fetch from, 0
without it, and `$DEAD_PORT`: one nobody listens at) and a stopper per SIGTERM and SIGINT, then runs the executor.

The server (`serve`, one task per connection, each request under `$HTTP_TIMEOUT_MS`, 10 s without it) reads the
request body up to 64 KiB and discards the rest (`body_discard`), then answers by target: `/hello` is `hello\\n` with
a `Content-Length`; `/echo` is a chunked body holding the request line (method and target), each header as `name:
value` on a line, then the request body; `/nobody` is 204; `/cost` is 200 with no body and `x-cost: <parses>
<scanned>`, what parsing has cost on the connection so far (`conn_stats`); anything else 404 with a `Content-Length`
body. A HEAD
request gets the head alone. A head or body framing the library refuses is answered 400 (431 when too long) and the
connection closes; any other error ends the connection; the connection serves requests while the peer allows it
(`keep_alive`), then shuts down its write side and reads what the peer still sends until it closes.

The client connects to `localhost` at the port (the addresses tried in order) and, on one connection, checks `GET
/hello` (200, the body and its length), `POST /echo` with a chunked body (the echo chunked back), `GET /nobody`
(204, no body) and `HEAD /hello` (the head alone, the length header there); with a peer port it fetches from the peer
`/data.bin` (1000 bytes with a `Content-Length`, HTTP/1.0), `/close` (a body running until the peer closes: the
connection not kept) and `/nosp` (a status line without the space before an empty reason). Then the failures, each
checked by its error kind: connecting to the dead port and to an unresolvable name (`io`), writing a header value
holding CRLF, writing header lines without the end line and reading a body into no room (`invalid`). It prints
`client done <failed checks>`, `peer done <failed checks>` and `errors done <failed checks>`.
"""

from ..llvm.kit import Kit
from ..eco_mb import p
from ..root_mode import APP, platform_let, root_mode_finish
from ..uv import tasks

FILE = "http-test.atz"

DEFAULT_TIMEOUT_MS = 10000
BACKLOG = 128
CAP = 16384
BODY_MAX = 65536
LINE_MAX = 256
HELLO = "hello\n"
NOT_FOUND = "not found\n"
PEER_LEN = 1000
PEER_PATH = "/data.bin"
# what the peer's `/close` sends as a body running until it closes, and `/nosp`'s body (its status line has no reason)
CLOSE_BODY = "until the peer closes\n"
NOSP_BODY = "ok"
# a header value the codec refuses to write (header injection)
INJECTED = "a\r\nX-Injected: b"
INVALID_HOST = "nonexistent.invalid"
# the fields of the library the app binds under the same names
COROUTINES = [
    "request_read",
    "response_read",
    "body_read",
    "body_discard",
    "request_write",
    "response_write",
    "body_write",
    "body_end",
    "shutdown",
    "connect",
]
LIB_NAMES = [
    "conn",
    "error",
    "t_Request",
    "t_Response",
    "headers_new",
    "bytes_new",
    *COROUTINES,
    "conn_new",
    "keep_alive",
    "conn_stats",
    "text_eq",
    "header_find",
    "header_value_is",
    "header_value_u64",
    "text",
    "header",
    "header_end",
    "status_of",
    "status_line_of",
]
TEXTS = [
    ("s_port_env", "PORT"),
    ("s_peer_env", "PEER_PORT"),
    ("s_dead_env", "DEAD_PORT"),
    ("s_errors_done", "errors done %d\n"),
    ("s_close_path", "/close"),
    ("s_nosp_path", "/nosp"),
    ("s_close_body", CLOSE_BODY),
    ("s_nosp_body", NOSP_BODY),
    ("s_injected", INJECTED),
    ("s_invalid_host", INVALID_HOST),
    ("s_x_note", "x-note"),
    ("s_timeout_env", "HTTP_TIMEOUT_MS"),
    ("s_loopback", "127.0.0.1"),
    ("s_localhost", "localhost"),
    ("s_listen_failed", "listen failed: %s\n"),
    ("s_listening", "listening on %d\n"),
    ("s_client_done", "client done %d\n"),
    ("s_peer_done", "peer done %d\n"),
    ("s_client_error", "client error %d\n"),
    ("s_fail", "check failed %d\n"),
    ("s_http11", "HTTP/1.1"),
    ("s_get", "GET"),
    ("s_post", "POST"),
    ("s_head", "HEAD"),
    ("s_ok", "OK"),
    ("s_no_content", "No Content"),
    ("s_not_found_reason", "Not Found"),
    ("s_bad_request", "Bad Request"),
    ("s_too_large", "Request Header Fields Too Large"),
    ("s_hello_path", "/hello"),
    ("s_echo_path", "/echo"),
    ("s_nobody_path", "/nobody"),
    ("s_cost_path", "/cost"),
    ("s_x_cost", "x-cost"),
    ("s_cost_fmt", "%lu %lu"),
    ("s_peer_path", PEER_PATH),
    ("s_hello", HELLO),
    ("s_not_found", NOT_FOUND),
    ("s_content_type", "content-type"),
    ("s_text_plain", "text/plain"),
    ("s_content_length", "content-length"),
    ("s_hello_len", str(len(HELLO))),
    ("s_not_found_len", str(len(NOT_FOUND))),
    ("s_zero", "0"),
    ("s_transfer_encoding", "transfer-encoding"),
    ("s_chunked", "chunked"),
    ("s_connection", "connection"),
    ("s_close", "close"),
    ("s_host", "host"),
    ("s_request_line", "%.*s %.*s\n"),
    ("s_header_line", "%.*s: %.*s\n"),
    ("s_abc", "abc"),
    ("s_defgh", "defgh"),
    ("s_echo_expected", "POST /echo\nhost: localhost\ntransfer-encoding: chunked\nabcdefgh"),
]
ECHO_EXPECTED_LEN = len("POST /echo\nhost: localhost\ntransfer-encoding: chunked\nabcdefgh")
# the error kinds, numbered for the client's report
ERROR_KINDS = ["io", "malformed", "too_large", "invalid"]


def module(e, mode=APP):
    k = Kit(e)
    top = []
    k.bind(top)
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    tasks.bind_libs(e, k, top)
    top.append(e.let("http", e.import_local("http", "http.atz")))
    top.append(e.let("h", e.call(e.fld(e.v("http"), "lib"), e.call(e.fld(e.v("http"), "setup"), e.tup()))))
    for name in LIB_NAMES:
        top.append(e.let(name, e.fld(e.v("h"), name)))
    top.append(e.let("t_stream", e.fld(e.v("ex"), "stream")))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))
    top.append(e.let("serve_fn_t", k.fn_t(["conn", "t_u64"], "t_void")))
    top.append(e.let("acceptor_fn_t", k.fn_t(["t_stream", "t_u64"], "t_void")))
    top.append(e.let("client_fn_t", k.fn_t(["t_i32", "t_i32", "t_i32", "t_u64"], "t_void")))
    top.append(e.let("stopper_fn_t", k.fn_t(["t_i32"], "t_void")))
    for name, text in TEXTS:
        k.text(top, name, text)
    k.global_(top, "fails", "t_i32")

    v = e.v
    let = e.let
    io = tasks.Io(e, k)

    def c(name, *args):
        return k.lib("c", name, *args)

    def u64(n):
        return k.num(n, "t_u64")

    def usize(n):
        return k.num(n, "t_usize")

    def prec(n):
        """The text length `n` (usize) as a `%.*s` precision, a C `int`: the test's texts are short, far below the
        int range."""
        return k.numc(n, "t_i32")

    def i32(n):
        return k.num(n, "t_i32")

    def i1(b):
        return e.mb.as_(e.b(b), k.lo("t_i1"))

    def lib(name, *args):
        """A call of the library dependency `name`."""
        return e.call(k.lo(name), args[0] if len(args) == 1 else e.tup(*args))

    await_lib = io.await_co

    def now():
        return io.ex("now", e.tup())

    def fails():
        return k.at(k.gptr("fails"))

    def check(cond, n):
        """The check `n` of the client: a failure counts and is printed."""
        return k.if_(
            e.not_(cond),
            k.set(fails(), k.add(fails(), e.n(1))),
            *fmt("fn", v("linep"), LINE_MAX, "s_fail", i32(n)),
            io.stdout(v("line"), usize(0), v("fn")),
        )

    fmt = k.snprintf_len

    def owned_bytes(name, n):
        """Statements binding `name` to an owned buffer of `n` bytes and `<name>p` to its bytes (the vec's data)."""
        return [let(name, io.ex("buf_new", usize(n))), let(name + "p", k.cast(e.fld(v(name), "data"), "t_pu8"))]

    def text(name):
        return lib("text", k.cstr(name))

    def headers(*pairs, ended=True):
        """A new owned header line list of the (name text, value text) `pairs`, the end line last (none unless
        `ended`)."""
        return e.mb.labeled(
            "__hv",
            e.seq(
                let("__hl", e.call(k.lo("headers_new"), e.tup())),
                *[e.call(e.fld(v("__hl"), "push"), lib("header", k.cstr(n), k.cstr(val))) for n, val in pairs],
                *([e.call(e.fld(v("__hl"), "push"), e.call(k.lo("header_end"), e.tup()))] if ended else []),
                e.mb.return_to("__hv", e.call_m0(v("__hl"), "move")),
            ),
        )

    def response(status, reason, hv):
        return e.mb.as_(
            e.rec(
                p("version", text("s_http11")),
                p("status_reason", lib("status_line_of", k.num(status, "t_u16"), k.cstr(reason))),
                p("headers", hv),
            ),
            k.lo("t_Response"),
        )

    def request(method, target, hv):
        return e.mb.as_(
            e.rec(
                p("method", text(method)), p("target", text(target)), p("version", text("s_http11")), p("headers", hv)
            ),
            k.lo("t_Request"),
        )

    def read_body(cn, buf, total):
        """Statements: the body of `cn` read into `buf` from its start, `total` (usize, bound before) its length; a
        body past the buffer is read up to it."""
        return [
            k.loop(
                "rb",
                k.if_(k.ge(v(total), k.num(e.fld(v(buf), "len"), "t_usize")), k.brk("rb")),
                let("__n", await_lib("body_read", v(cn), v(buf), v(total), v("dl"))),
                k.if_(k.eq(v("__n"), e.n(0)), k.brk("rb")),
                k.set(v(total), k.add(v(total), v("__n"))),
            )
        ]

    def send(cn, resp, head_only):
        """Statements: `resp` (a response expression) written to `cn`."""
        return [let("__rv", resp), await_lib("response_write", v(cn), v("__rv"), head_only, v("dl"))]

    def body_text(cn, name):
        return await_lib("body_write", v(cn), k.cstr(name), c("strlen", k.cstr(name)), v("dl"))

    def target_is(name):
        return lib("text_eq", e.fld(v("req"), "target"), k.cstr(name))

    # serve(conn, tmo): requests until the peer stops keeping the connection, each answered by its target.
    echo = [
        *send("conn", response(200, "s_ok", headers(("s_transfer_encoding", "s_chunked"))), v("head_only")),
        k.if_(
            e.not_(v("head_only")),
            *fmt(
                "rn",
                v("ebp"),
                BODY_MAX,
                "s_request_line",
                prec(e.fld(e.fld(v("req"), "method"), "len")),
                e.fld(e.fld(v("req"), "method"), "data"),
                prec(e.fld(e.fld(v("req"), "target"), "len")),
                e.fld(e.fld(v("req"), "target"), "data"),
            ),
            await_lib("body_write", v("conn"), v("ebp"), v("rn"), v("dl")),
            let("hi", usize(0)),
            k.loop(
                "hdrs",
                k.if_(k.ge(v("hi"), e.fld(e.fld(v("req"), "headers"), "len")), k.brk("hdrs")),
                # a header line's header borrowed in place (the end line writes nothing)
                e.match_of(
                    e.call(e.fld(e.fld(v("req"), "headers"), "at"), v("hi")),
                    "h",
                    None,
                    p(
                        "Field",
                        e.seq(
                            *fmt(
                                "hn",
                                v("ebp"),
                                BODY_MAX,
                                "s_header_line",
                                *[
                                    (prec if part == "len" else lambda x: x)(e.fld(e.fld(v("h"), f), part))
                                    for f in ["name", "value"]
                                    for part in ["len", "data"]
                                ],
                            ),
                            await_lib("body_write", v("conn"), v("ebp"), v("hn"), v("dl")),
                        ),
                    ),
                    p("End", e.seq()),
                ),
                k.set(v("hi"), k.add(v("hi"), e.n(1))),
            ),
            await_lib("body_write", v("conn"), v("bodyp"), v("total"), v("dl")),
        ),
    ]
    # /cost: what parsing has cost on the connection so far (`conn_stats`), as `x-cost: <parses> <scanned>`
    cost = [
        let("cs", lib("conn_stats", v("conn"))),
        *fmt("cn", v("ebp"), BODY_MAX, "s_cost_fmt", e.fld(v("cs"), "parses"), e.fld(v("cs"), "scanned")),
        let("ch", e.call(k.lo("headers_new"), e.tup())),
        e.call(e.fld(v("ch"), "push"), lib("header", k.cstr("s_content_length"), k.cstr("s_zero"))),
        e.call(e.fld(v("ch"), "push"), lib("header", k.cstr("s_x_cost"), v("ebp"))),
        e.call(e.fld(v("ch"), "push"), e.call(k.lo("header_end"), e.tup())),
        *send("conn", response(200, "s_ok", e.call_m0(v("ch"), "move")), v("head_only")),
    ]
    one_request = e.seq(
        let("req", await_lib("request_read", v("conn"), v("dl"))),
        let("total", usize(0)),
        *read_body("conn", "body", "total"),
        # what the buffer does not hold is dropped
        await_lib("body_discard", v("conn"), v("dl")),
        let("head_only", lib("text_eq", e.fld(v("req"), "method"), k.cstr("s_head"))),
        k.if_else(
            target_is("s_hello_path"),
            e.seq(
                *send(
                    "conn",
                    response(
                        200, "s_ok", headers(("s_content_type", "s_text_plain"), ("s_content_length", "s_hello_len"))
                    ),
                    v("head_only"),
                ),
                k.if_(e.not_(v("head_only")), body_text("conn", "s_hello")),
            ),
            k.if_else(
                target_is("s_echo_path"),
                e.seq(*echo),
                k.if_else(
                    target_is("s_nobody_path"),
                    e.seq(*send("conn", response(204, "s_no_content", headers()), v("head_only"))),
                    k.if_else(
                        target_is("s_cost_path"),
                        e.seq(*cost),
                        e.seq(
                            *send(
                                "conn",
                                response(404, "s_not_found_reason", headers(("s_content_length", "s_not_found_len"))),
                                v("head_only"),
                            ),
                            k.if_(e.not_(v("head_only")), body_text("conn", "s_not_found")),
                        ),
                    ),
                ),
            ),
        ),
        await_lib("body_end", v("conn"), v("dl")),
        k.if_(e.not_(lib("keep_alive", v("conn"))), k.brk("requests")),
    )

    def refused(status, reason):
        """Statements: a head the library refused answered `status` (the write's own failure ends the connection
        anyway) and the connection done."""
        return [
            e.mb.try_catch_finally(
                e.seq(
                    *send(
                        "conn",
                        response(status, reason, headers(("s_content_length", "s_zero"), ("s_connection", "s_close"))),
                        i1(False),
                    ),
                    await_lib("body_end", v("conn"), v("dl")),
                ),
                ("__e2", k.lo("error"), e.seq()),
                None,
            ),
            k.brk("requests"),
        ]

    serve = e.seq(
        *owned_bytes("body", BODY_MAX),
        *owned_bytes("eb", BODY_MAX),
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
                        p("malformed", e.seq(*refused(400, "s_bad_request"))),
                        p("too_large", e.seq(*refused(431, "s_too_large"))),
                    ),
                ),
                None,
            ),
        ),
        # the write side shut, then what the peer still sends read away until it closes
        let("dl", k.add(now(), v("tmo"))),
        e.mb.try_catch_finally(
            e.seq(
                await_lib("shutdown", v("conn"), v("dl")),
                k.loop(
                    "drain",
                    let(
                        "dn",
                        io.read_within(
                            e.fld(v("conn"), "stream"),
                            e.fld(v("conn"), "buf"),
                            usize(0),
                            usize(CAP),
                            io.remaining(v("dl")),
                        ),
                    ),
                    k.if_(k.lt(v("dn"), e.n(0)), k.brk("drain")),
                ),
            ),
            ("__e3", k.lo("error"), e.seq()),
            None,
        ),
    )
    tasks.coro(e, k, top, "serve", ["conn", "tmo"], "serve_fn_t", serve)

    acceptor = e.seq(
        k.loop(
            "conns",
            let("s", io.ex("tcp_new", e.tup())),
            let("st", io.accept(v("listener"), v("s"))),
            k.if_(k.lt(v("st"), e.n(0)), io.await_op(io.ex("sleep", u64(100))), k.cont("conns")),
            tasks.spawn(e, k, "serve", lib("conn_new", e.call(e.fld(v("s"), "move"), e.tup()), usize(CAP)), v("tmo")),
        )
    )
    tasks.coro(e, k, top, "acceptor", ["listener", "tmo"], "acceptor_fn_t", acceptor)

    # client(port, peer, tmo): the checks over one connection to the server, then one to the peer.
    def header_is(resp, name, value, n):
        """The check `n`: `resp` has the header `name` saying `value`."""
        return e.seq(
            check(
                e.match_of(
                    lib("header_find", e.fld(v(resp), "headers"), k.cstr(name)),
                    "__hx",
                    None,
                    p("some", lib("header_value_is", e.fld(v(resp), "headers"), v("__hx"), k.cstr(value))),
                    p("none", i1(False)),
                ),
                n,
            ),
        )

    def body_is(name, length, n):
        """The check `n`: the body read (`total` bytes in `rbuf`) is the text `name` of `length` bytes."""
        return check(
            e.mb.operator_and(
                k.eq(v("total"), e.n(length)),
                k.eq(
                    c("memcmp", k.cast(v("rbufp"), "t_pv"), k.cast(k.cstr(name), "t_pv"), k.num(length, "t_usize")),
                    e.n(0),
                ),
            ),
            n,
        )

    def exchange(req, head_only, *checks):
        """A block: `req` sent on `cl` (no body), the response read as `resp`, its body into `rbuf` as `total`, then
        `checks`."""
        return e.seq(
            let("__rq", req),
            await_lib("request_write", v("cl"), v("__rq"), v("dl")),
            await_lib("body_end", v("cl"), v("dl")),
            let("resp", await_lib("response_read", v("cl"), v("dl"), head_only)),
            let("total", usize(0)),
            *read_body("cl", "rbuf", "total"),
            *checks,
        )

    client_checks = [
        let("cl", await_lib("connect", k.cstr("s_localhost"), v("port"), usize(CAP), v("dl"))),
        # GET /hello
        exchange(
            request("s_get", "s_hello_path", headers(("s_host", "s_localhost"))),
            i1(False),
            check(k.eq(lib("status_of", e.fld(v("resp"), "status_reason")), e.n(200)), 1),
            header_is("resp", "s_content_length", "s_hello_len", 2),
            body_is("s_hello", len(HELLO), 3),
            check(lib("keep_alive", v("cl")), 4),
        ),
        # POST /echo, chunked
        let(
            "__rq2",
            request("s_post", "s_echo_path", headers(("s_host", "s_localhost"), ("s_transfer_encoding", "s_chunked"))),
        ),
        await_lib("request_write", v("cl"), v("__rq2"), v("dl")),
        body_text("cl", "s_abc"),
        body_text("cl", "s_defgh"),
        await_lib("body_end", v("cl"), v("dl")),
        let("resp2", await_lib("response_read", v("cl"), v("dl"), i1(False))),
        let("total", usize(0)),
        *read_body("cl", "rbuf", "total"),
        check(k.eq(lib("status_of", e.fld(v("resp2"), "status_reason")), e.n(200)), 5),
        header_is("resp2", "s_transfer_encoding", "s_chunked", 6),
        body_is("s_echo_expected", ECHO_EXPECTED_LEN, 7),
        # GET /nobody
        exchange(
            request("s_get", "s_nobody_path", headers(("s_host", "s_localhost"))),
            i1(False),
            check(k.eq(lib("status_of", e.fld(v("resp"), "status_reason")), e.n(204)), 8),
            check(k.eq(v("total"), e.n(0)), 9),
        ),
        # HEAD /hello
        exchange(
            request("s_head", "s_hello_path", headers(("s_host", "s_localhost"))),
            i1(True),
            check(k.eq(lib("status_of", e.fld(v("resp"), "status_reason")), e.n(200)), 10),
            header_is("resp", "s_content_length", "s_hello_len", 11),
            check(k.eq(v("total"), e.n(0)), 12),
        ),
    ]
    peer_checks = [
        let("cl", await_lib("connect", k.cstr("s_loopback"), v("peer"), usize(CAP), v("dl"))),
        exchange(
            request("s_get", "s_peer_path", headers(("s_host", "s_localhost"))),
            i1(False),
            check(k.eq(lib("status_of", e.fld(v("resp"), "status_reason")), e.n(200)), 21),
            check(k.eq(v("total"), e.n(PEER_LEN)), 22),
            check(
                e.match_of(
                    lib("header_find", e.fld(v("resp"), "headers"), k.cstr("s_content_length")),
                    "__hx",
                    None,
                    p("some", k.eq(lib("header_value_u64", e.fld(v("resp"), "headers"), v("__hx")), e.n(PEER_LEN))),
                    p("none", i1(False)),
                ),
                23,
            ),
            # the file's bytes: byte i is i % 251
            let("ok", i1(True)),
            let("bi", usize(0)),
            k.loop(
                "bytes",
                k.if_(k.ge(v("bi"), v("total")), k.brk("bytes")),
                k.if_(
                    k.ne(k.at(v("rbufp"), v("bi")), k.wrap(k.rem(v("bi"), e.n(251)), "t_u8")), k.set(v("ok"), i1(False))
                ),
                k.set(v("bi"), k.add(v("bi"), e.n(1))),
            ),
            check(v("ok"), 24),
        ),
        # a body running until the peer closes: the connection is not kept
        e.seq(
            let("cl", await_lib("connect", k.cstr("s_loopback"), v("peer"), usize(CAP), v("dl"))),
            exchange(
                request("s_get", "s_close_path", headers(("s_host", "s_localhost"))),
                i1(False),
                check(k.eq(lib("status_of", e.fld(v("resp"), "status_reason")), e.n(200)), 25),
                body_is("s_close_body", len(CLOSE_BODY), 26),
                check(e.not_(lib("keep_alive", v("cl"))), 27),
            ),
        ),
        # a status line with no space before its empty reason
        e.seq(
            let("cl", await_lib("connect", k.cstr("s_loopback"), v("peer"), usize(CAP), v("dl"))),
            exchange(
                request("s_get", "s_nosp_path", headers(("s_host", "s_localhost"))),
                i1(False),
                check(k.eq(lib("status_of", e.fld(v("resp"), "status_reason")), e.n(200)), 28),
                check(k.eq(e.fld(e.fld(v("resp"), "status_reason"), "len"), e.n(3)), 29),
                body_is("s_nosp_body", len(NOSP_BODY), 30),
            ),
        ),
    ]

    def kind_of():
        """The number of the error `err`'s kind (`ERROR_KINDS`)."""
        return e.match_of(v("err"), "__pl", None, *[p(kind, i32(n)) for n, kind in enumerate(ERROR_KINDS)])

    def expect_error(kind, n, *stmts):
        """The check `n`: `stmts` fail with an error of `kind`."""
        return e.seq(
            let("__got", i32(-1)),
            e.mb.try_catch_finally(e.seq(*stmts), ("err", k.lo("error"), k.set(v("__got"), kind_of())), None),
            check(k.eq(v("__got"), e.n(ERROR_KINDS.index(kind))), n),
        )

    error_checks = [
        # nobody listens at the dead port
        expect_error("io", 41, let("cl", await_lib("connect", k.cstr("s_loopback"), v("dead"), usize(CAP), v("dl")))),
        # a name that never resolves (RFC 6761 `.invalid`)
        expect_error(
            "io", 42, let("cl", await_lib("connect", k.cstr("s_invalid_host"), v("port"), usize(CAP), v("dl")))
        ),
        e.seq(
            let("cl", await_lib("connect", k.cstr("s_loopback"), v("port"), usize(CAP), v("dl"))),
            # a header value holding CRLF is never written
            expect_error(
                "invalid",
                43,
                let(
                    "__rq",
                    request("s_get", "s_hello_path", headers(("s_host", "s_localhost"), ("s_x_note", "s_injected"))),
                ),
                await_lib("request_write", v("cl"), v("__rq"), v("dl")),
            ),
            # header lines without the end line are never written
            expect_error(
                "invalid",
                45,
                let("__rq", request("s_get", "s_hello_path", headers(("s_host", "s_localhost"), ended=False))),
                await_lib("request_write", v("cl"), v("__rq"), v("dl")),
            ),
            # a body read into no room is refused, not an empty read
            expect_error("invalid", 44, await_lib("body_read", v("cl"), v("rbuf"), usize(BODY_MAX), v("dl"))),
        ),
    ]

    def guarded(stmts, done_text, error_check):
        """A block: `stmts` under the client's error handler (an error is the failed check `error_check`, printed
        with its kind), then `done_text` with the failed count."""
        return e.seq(
            let("dl", k.add(now(), v("tmo"))),
            e.mb.try_catch_finally(
                e.seq(*stmts),
                (
                    "err",
                    k.lo("error"),
                    e.seq(
                        *fmt("en", v("linep"), LINE_MAX, "s_client_error", kind_of()),
                        io.stdout(v("line"), usize(0), v("en")),
                        check(i1(False), error_check),
                    ),
                ),
                None,
            ),
            *fmt("dn", v("linep"), LINE_MAX, done_text, fails()),
            io.stdout(v("line"), usize(0), v("dn")),
            k.set(fails(), i32(0)),
        )

    client = e.seq(
        *owned_bytes("line", LINE_MAX),
        *owned_bytes("rbuf", BODY_MAX),
        guarded(client_checks, "s_client_done", 0),
        k.if_(k.gt(v("peer"), e.n(0)), guarded(peer_checks, "s_peer_done", 20)),
        guarded(error_checks, "s_errors_done", 40),
    )
    tasks.coro(e, k, top, "client", ["port", "peer", "dead", "tmo"], "client_fn_t", client)

    stopper = e.seq(io.await_op(io.ex("signal", v("signum"))), io.ex("stop", e.tup()))
    tasks.coro(e, k, top, "stopper", ["signum"], "stopper_fn_t", stopper)

    def env_int(name, default):
        """Statements: `name` bound to the integer of the environment variable text `name`'s binding, or `default`."""
        return [
            let(name + "_s", c("getenv", k.cstr("s_" + name + "_env"))),
            let(name, i32(default)),
            k.if_(e.not_(k.is_null(v(name + "_s"))), k.set(v(name), c("atoi", v(name + "_s")))),
        ]

    body = e.mb.labeled(
        "main",
        e.seq(
            k.lib("c_linux", "signal", k.lof("uv", "sig_pipe"), k.cast(k.null_of(k.lo("t_pu8")), "t_pv")),
            *env_int("port", 0),
            *env_int("peer", 0),
            *env_int("dead", 0),
            *env_int("timeout", DEFAULT_TIMEOUT_MS),
            let("tmo", k.numc(v("timeout"), "t_u64")),
            let("listener", io.ex("tcp_new", e.tup())),
            let("r", io.ex("tcp_listen", v("listener"), k.cstr("s_loopback"), v("port"), i32(BACKLOG))),
            k.if_(
                k.lt(v("r"), e.n(0)),
                c("printf", k.cstr("s_listen_failed"), k.lib("uv", "uv_strerror", v("r"))),
                e.mb.return_to("main", i32(1)),
            ),
            let("bound", io.ex("tcp_port", v("listener"))),
            *owned_bytes("line", LINE_MAX),
            *fmt("ln", v("linep"), LINE_MAX, "s_listening", v("bound")),
            c("write", i32(1), k.cast(v("linep"), "t_pv"), v("ln")),
            tasks.spawn(e, k, "acceptor", e.call(e.fld(v("listener"), "move"), e.tup()), v("tmo")),
            tasks.spawn(e, k, "client", v("bound"), v("peer"), v("dead"), v("tmo")),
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
