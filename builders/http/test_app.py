"""http-test.atz / http-test-instrumented.atz: llvm apps checking http.atz with a server and a client in one process
(tests/http/http-test.py drives them over real sockets and against a Python peer server), awaiting the library's
coroutines as plain calls of their `call`. http-test.atz imports the library itself (http.atz) and has the server and
the client; http-test-instrumented.atz imports the instrumented build (http-instrumented.atz) for `conn_stats` and
has the server alone, with `/cost` (what the counting check of a slow sender reads). `main` reads `$PORT` (0, a free port, without it), `$PEER_PORT` (a server to fetch from, 0 without it), `$DEAD_PORT`
(one nobody listens at) and `$HTTP_TIMEOUT_MS` (10000 without it; a value out of range is a message and exit status 1,
`Http.env_u64`), listens on 127.0.0.1 at the port, spawns the acceptor (which prints `listening on <port>`), the
client (http-test.atz) and a stopper per SIGTERM and SIGINT, then runs the executor and tears it down. Every text
printed or echoed is a byte vec built by the vec's operations: no formatting into scratch memory.

The server (`serve`, one task per connection, each request under the timeout) answers
`/reject` at once, 417 with `Connection: close`, without reading the request's body (what a server that will not take
a body a client expects to send does: the client's `Expect` gets this instead of `100 Continue`), then ends the
connection; otherwise it reads the request body up to 64 KiB and discards the rest (`body_discard`), then answers by
target: `/hello` is `hello\\n` with a `Content-Length`; `/echo` is a chunked body holding the request line (method
and target), each header as `name: value` on a line, then the request body; `/nobody` is 204; in
http-test-instrumented.atz `/cost` is 200 with no body and `x-cost: <parses> <scanned>`, what parsing has cost on the
connection so far (`conn_stats`); anything else 404 with a `Content-Length` body. A HEAD request gets the head alone.
A head or body framing the library refuses is answered by its error (uv/tasks.py's `Http.error_arm`: 505 for a
well-formed version other than 1.x, 400 for anything else malformed, 431 for a head over the buffer, 400 for a chunk
line or trailers over it, 501 for a transfer coding it does not decode) and the connection closes; any other error ends
the connection; the connection serves requests while the peer allows it (`conn_keep_alive`), then shuts down its
write side and drains what the peer still sends (`drain`).

The client connects to `localhost` at the port (the addresses tried in order) and, on one connection, checks `GET
/hello` (200, the body and its length, the headers alone in the head (no terminator line), `header_value_u64` of a
header that is no number `none`), `POST /echo` with a chunked body (the echo chunked back), `GET /nobody` (204, no
body) and `HEAD /hello` (the head alone, the length header there); with a peer port it fetches from the peer
`/data.bin` (1000 bytes with a `Content-Length`, HTTP/1.0), `/close` (a body running until the peer closes: the
connection not kept), `/nosp` (a status line without the space before an empty reason), status lines the codec
refuses (`malformed`: `/bad-digits`, `/low-status`, `/reason-unspaced`), `/early` (a 102 read bodiless, then the
final 200 read next), `/notmod` (a 304 declaring a length has no body and keeps the connection), `/expect` (the
request sent with `Expect: 100-continue`: the 100 read before the chunked body is written, then the 200),
`/te-gzip-chunked` (`Transfer-Encoding: gzip, chunked`: the body is the chunked payload, undecoded, the connection
kept) and `/te-gzip` (a coding without a final `chunked`: the body runs until the peer closes), and writes 8 MiB to
`/sink` in one `body_write`, chunked and by length: the peer, its receive buffer small, reads nothing until the app
prints `sink pending`, which `sink_signal` does once the client's write has suspended (the socket took part, the
gather write copied the rest; checked by the task) and the buffer is overwritten with zeros through its raw storage
(vec-llvm-sys.atz's `data_key`: the one raw pointer here, what no borrow allows while the write holds the buffer; the
app is a declared sys importer for it), so the peer's 200 (every byte the pattern) means the rest went out of the
copy. Then the failures, each checked by its error kind: connecting
to the dead port, to an unresolvable name and to a name holding a NUL (`io`: the executor's refusal), a connection of
no buffer, writing a header value holding CRLF, statuses 99 and 1000, body ranges past their data and reading a body
into no room (`invalid`). It prints `client done <failed checks>`, `peer done <failed checks>` and `errors done
<failed checks>`.
"""

from ..collections import vec
from ..llvm.kit import Kit
from ..eco_mb import entry
from ..root_mode import APP, platform_let, root_mode_finish
from ..uv import tasks
from . import http

FILE = "http-test.atz"

DEFAULT_TIMEOUT_MS = 10000
TIMEOUT_MAX_MS = 86400000
PORT_MAX = 65535
BACKLOG = 128
CAP = 16384
BODY_MAX = 65536
HELLO = "hello\n"
NOT_FOUND = "not found\n"
PEER_LEN = 1000
PEER_PATH = "/data.bin"
# what the peer's `/close` sends as a body running until it closes, and `/nosp`'s body (its status line has no reason)
CLOSE_BODY = "until the peer closes\n"
NOSP_BODY = "ok"
# the body the client writes to the peer's `/sink` in one `body_write` (byte i is i % 251): far more than a socket
# takes at once while the peer, its receive buffer small, waits before reading, so the gather write copies the rest
SINK_LEN = 8 * 1024 * 1024 + 1
# a header value the codec refuses to write (header injection)
INJECTED = "a\r\nX-Injected: b"
INVALID_HOST = "nonexistent.invalid"
# the fields of the library the app binds under the same names (the glue's, then its own)
LIB_NAMES = tasks.Http.LIB_NAMES + [
    "t_Request",
    *[name for name in http.COROUTINES if name not in tasks.Http.LIB_NAMES],
    "conn_new",
    "conn_keep_alive",
    "text_eq",
    "header_find",
    "header_value_is",
    "header_value_u64",
]
# the statuses the server answers, and 99 and 1000: heads the client builds that the library refuses to write
REASONS = {
    200: "OK",
    204: "No Content",
    404: "Not Found",
    417: "Expectation Failed",
    99: "Below the Range",
    1000: "Past the Range",
    **tasks.REFUSALS,
}
TEXTS = [
    ("s_port_env", "PORT"),
    ("s_peer_env", "PEER_PORT"),
    ("s_dead_env", "DEAD_PORT"),
    ("s_tmo_env", "HTTP_TIMEOUT_MS"),
    ("s_port_bad", "PORT must be a number from 0 to %d\n" % PORT_MAX),
    ("s_peer_bad", "PEER_PORT must be a number from 0 to %d\n" % PORT_MAX),
    ("s_dead_bad", "DEAD_PORT must be a number from 0 to %d\n" % PORT_MAX),
    ("s_tmo_bad", "HTTP_TIMEOUT_MS must be a number from 1 to %d\n" % TIMEOUT_MAX_MS),
    ("s_errors_done", "errors done "),
    ("s_close_path", "/close"),
    ("s_nosp_path", "/nosp"),
    ("s_bad_digits_path", "/bad-digits"),
    ("s_low_status_path", "/low-status"),
    ("s_reason_unspaced_path", "/reason-unspaced"),
    ("s_sink_path", "/sink"),
    ("s_reject_path", "/reject"),
    ("s_early_path", "/early"),
    ("s_notmod_path", "/notmod"),
    ("s_expect_path", "/expect"),
    ("s_te_gzip_chunked_path", "/te-gzip-chunked"),
    ("s_te_gzip_path", "/te-gzip"),
    ("s_expect", "expect"),
    ("s_100_continue", "100-continue"),
    ("s_sink_pending", "sink pending\n"),
    ("s_close_body", CLOSE_BODY),
    ("s_nosp_body", NOSP_BODY),
    ("s_injected", INJECTED),
    ("s_invalid_host", INVALID_HOST),
    ("s_x_note", "x-note"),
    ("s_loopback", "127.0.0.1"),
    ("s_localhost", "localhost"),
    ("s_listen_failed", "listen failed: %s\n"),
    ("s_listening", "listening on "),
    ("s_client_done", "client done "),
    ("s_peer_done", "peer done "),
    ("s_client_error", "client error "),
    ("s_fail", "check failed "),
    ("s_get", "GET"),
    ("s_post", "POST"),
    ("s_head", "HEAD"),
    ("s_hello_path", "/hello"),
    ("s_echo_path", "/echo"),
    ("s_nobody_path", "/nobody"),
    ("s_cost_path", "/cost"),
    ("s_x_cost", "x-cost"),
    ("s_peer_path", PEER_PATH),
    ("s_hello", HELLO),
    ("s_not_found", NOT_FOUND),
    ("s_content_type", "content-type"),
    ("s_text_plain", "text/plain"),
    ("s_content_length", "content-length"),
    ("s_hello_len", str(len(HELLO))),
    ("s_not_found_len", str(len(NOT_FOUND))),
    ("s_sink_len", str(SINK_LEN)),
    ("s_zero", "0"),
    ("s_transfer_encoding", "transfer-encoding"),
    ("s_chunked", "chunked"),
    ("s_connection", "connection"),
    ("s_close", "close"),
    ("s_host", "host"),
    ("s_abc", "abc"),
    ("s_defgh", "defgh"),
    ("s_echo_expected", "POST /echo\nhost: localhost\ntransfer-encoding: chunked\nabcdefgh"),
]
ECHO_EXPECTED_LEN = len("POST /echo\nhost: localhost\ntransfer-encoding: chunked\nabcdefgh")
# the error kinds, numbered for the client's report
ERROR_KINDS = ["io", "malformed", "unsupported", "too_large", "invalid"]


def module(builder, mode=APP, instrumented=False):
    """http-test.atz, or with `instrumented` http-test-instrumented.atz (`FILE_INSTRUMENTED`)."""
    k = Kit(builder)
    top = []
    k.bind(top)
    top.append(builder.let("ll", builder.call(k.llvm("new"), builder.tuple())))
    tasks.bind_libs(builder, k, top)
    # the sink buffer's raw storage (the sink check alone reads vec's `data_key`)
    top.append(builder.let("vec_sys", builder.import_local("vec_sys", vec.FILE_SYS)))
    top.append(builder.let("vec_data_key", builder.field(builder.use("vec_sys"), "data_key")))
    top.append(builder.let("http", builder.import_local("http", http.FILE_INSTRUMENTED if instrumented else http.FILE)))
    top.append(
        builder.let(
            "h",
            builder.call(
                builder.field(builder.use("http"), "lib"),
                builder.call(builder.field(builder.use("http"), "setup"), builder.tuple()),
            ),
        )
    )
    for name in LIB_NAMES + (["conn_stats"] if instrumented else []):
        top.append(builder.let(name, builder.field(builder.use("h"), name)))
    top.append(builder.let("t_stream", builder.field(builder.use("ex"), "stream")))
    top.append(builder.let("t_span", builder.field(builder.use("ex"), "span")))
    top.append(builder.let("main_fn_t", k.fn_t([], "t_i32")))
    top.append(builder.let("serve_fn_t", k.fn_t(["conn", "t_u64"], "t_void")))
    top.append(builder.let("acceptor_fn_t", k.fn_t(["t_stream", "t_i32", "t_u64"], "t_void")))
    top.append(builder.let("client_fn_t", k.fn_t(["t_i32", "t_u64", "t_u64", "t_u64"], "t_void")))
    top.append(builder.let("stopper_fn_t", k.fn_t(["t_i32"], "t_void")))
    top.append(builder.let("event_t", builder.field(builder.use("ex"), "event")))
    top.append(builder.let("sink_signal_fn_t", k.fn_t(["event_t", "t_pu8"], "t_void")))
    for name, text in TEXTS:
        k.text(top, name, text)
    k.global_(top, "fails", "t_i32")
    # where the client is in a `/sink` write: 1 inside its `body_write`, else 0
    k.global_(top, "sink_phase", "t_i32")

    v = builder.use
    let = builder.let
    io = tasks.Io(builder, k)
    hg = tasks.Http(builder, k, io)
    hg.texts(top, REASONS)
    hg.deps(top)

    def c(name, *args):
        return k.lib("c", name, *args)

    def u64(n):
        return k.num(n, "t_u64")

    def usize(n):
        return k.num(n, "t_usize")

    def i32(n):
        return k.num(n, "t_i32")

    i1 = k.b
    lib = hg.lib
    awaited = hg.awaited
    blen = hg.blen
    bat = hg.bat
    text = hg.text
    texts_let = hg.texts_let
    b = hg.b
    headers = hg.headers
    response = hg.response

    def now():
        return io.ex("now", builder.tuple())

    def fails():
        return k.at(k.gptr("fails"))

    def push_byte(dst, ch):
        return hg.push(dst, k.num(ord(ch), "t_u8"))

    def say(name, number):
        """Statements: the text `name`, the decimal `number` (a u64) and a newline printed."""
        return [
            let("__say", text(name)),
            hg.push_u64(v("__say"), number),
            push_byte(v("__say"), "\n"),
            hg.print_("__say"),
        ]

    def check(cond, n):
        """The check `n` of the client: a failure counts and is printed."""
        return k.if_(builder.not_(cond), k.set(fails(), k.add(fails(), builder.number(1))), *say("s_fail", u64(n)))

    def raw_data(b):
        """The raw storage of the byte vec `b` (a `ptr(u8)`; vec-llvm-sys.atz's `data_key`)."""
        return k.cast(builder.module_builder.field(b, k.lo("vec_data_key")), "t_pu8")

    def header_at(resp, i):
        """The header `i` (usize) of `resp`'s headers, in place."""
        return builder.call(builder.field(builder.field(v(resp), "headers"), "at"), i)

    # span_eq(a, b): whether the byte slices `a` and `b` hold the same bytes
    k.dep(
        top,
        "span_eq",
        ["a", "b"],
        ["t_span", "t_span"],
        "t_i1",
        let("n", k.num(builder.field(v("a"), "len"), "t_usize")),
        k.if_(k.ne(v("n"), k.num(builder.field(v("b"), "len"), "t_usize")), k.ret(k.b(False))),
        let("i", usize(0)),
        k.loop(
            "cmp",
            k.if_(k.ge(v("i"), v("n")), k.brk("cmp")),
            k.if_(k.ne(k.m(v("a"), "at", v("i")), k.m(v("b"), "at", v("i"))), k.ret(k.b(False))),
            k.set(v("i"), k.add(v("i"), builder.number(1))),
        ),
        k.ret(k.b(True)),
    )

    def request(method, target, hv):
        return builder.module_builder.as_(
            builder.record(
                entry("method", text(method)),
                entry("target", text(target)),
                entry("version", text("s_http11")),
                entry("headers", hv),
            ),
            k.lo("t_Request"),
        )

    def read_body(conn, buf, total):
        """Statements: the body of `conn` read into `buf` from its start, `total` (usize, bound before) its length; a
        body past the buffer is read up to it."""
        return [
            k.loop(
                "read_body",
                k.if_(k.ge(v(total), blen(v(buf))), k.brk("read_body")),
                builder.match_of(
                    awaited("body_read", v(conn), v(buf), v(total), v("dl")),
                    "__got",
                    None,
                    entry("some", k.set(v(total), k.add(v(total), v("__got")))),
                    entry("none", k.brk("read_body")),
                ),
            )
        ]

    send = hg.send

    def body_text(conn, name):
        """The whole byte vec `b_<name>` (`texts_let`) written as body bytes on `conn`."""
        return awaited("body_write", v(conn), b(name), usize(0), blen(b(name)), v("dl"))

    def echo_line(*parts):
        """Statements: the echo buffer cleared, each of `parts` (a byte slice expression, or a one-character text)
        pushed onto it, then a newline, and the line written as body bytes."""
        return [
            k.m(v("echo_buf"), "clear"),
            *[
                push_byte(v("echo_buf"), part) if isinstance(part, str) else k.m(v("echo_buf"), "extend", part)
                for part in parts
            ],
            push_byte(v("echo_buf"), "\n"),
            awaited("body_write", v("conn"), v("echo_buf"), usize(0), blen(v("echo_buf")), v("dl")),
        ]

    def target_is(name):
        return lib("text_eq", builder.field(v("req"), "target"), b(name))

    def status_is(resp, status):
        return k.eq(builder.field(v(resp), "status"), builder.number(status))

    # serve(conn, tmo): requests until the peer stops keeping the connection, each answered by its target.
    def part(base, *names):
        """The bytes of the byte vec at `names` under `base` (a place) as a byte slice."""
        return k.m(builder.field(base, *names), "slice")

    echo = [
        *send(200, headers(("s_transfer_encoding", "s_chunked")), v("head_only")),
        k.if_(
            builder.not_(v("head_only")),
            *echo_line(part(v("req"), "method"), " ", part(v("req"), "target")),
            let("line_i", usize(0)),
            k.loop(
                "lines",
                k.if_(k.ge(v("line_i"), builder.field(builder.field(v("req"), "headers"), "len")), k.brk("lines")),
                # the header's name and value read in place
                *echo_line(
                    part(header_at("req", v("line_i")), "name"), ":", " ", part(header_at("req", v("line_i")), "value")
                ),
                k.set(v("line_i"), k.add(v("line_i"), builder.number(1))),
            ),
            awaited("body_write", v("conn"), v("body"), usize(0), v("total"), v("dl")),
        ),
    ]
    # /cost: what parsing has cost on the connection so far (the instrumented build's `conn_stats`), as
    # `x-cost: <parses> <scanned>`
    cost = (
        []
        if not instrumented
        else [
            let("stats", lib("conn_stats", v("conn"))),
            let("cost_text", lib("bytes_new", builder.tuple())),
            hg.push_u64(v("cost_text"), builder.field(v("stats"), "parses")),
            push_byte(v("cost_text"), " "),
            hg.push_u64(v("cost_text"), builder.field(v("stats"), "scanned")),
            let("cost_headers", lib("headers_new", builder.tuple())),
            hg.push_header(v("cost_headers"), "s_content_length", text("s_zero")),
            hg.push_header(v("cost_headers"), "s_x_cost", builder.call_method_no_argument(v("cost_text"), "move")),
            *send(200, builder.call_method_no_argument(v("cost_headers"), "move"), v("head_only")),
        ]
    )
    not_found = builder.sequence(
        *send(404, headers(("s_content_length", "s_not_found_len")), v("head_only")),
        k.if_(builder.not_(v("head_only")), body_text("conn", "not_found")),
    )
    one_request = builder.sequence(
        let("req", awaited("request_read", v("conn"), v("dl"))),
        # the final response before the body: what the peer's `Expect` gets instead of `100 Continue`, the connection
        # then done (its body never read: `drain` drops what arrives)
        k.if_(
            target_is("reject_path"),
            *send(417, headers(("s_content_length", "s_zero"), ("s_connection", "s_close")), i1(False)),
            awaited("body_end", v("conn"), v("dl")),
            k.brk("requests"),
        ),
        let("total", usize(0)),
        *read_body("conn", "body", "total"),
        # what the buffer does not hold is dropped
        awaited("body_discard", v("conn"), v("dl")),
        let("head_only", lib("text_eq", builder.field(v("req"), "method"), b("head"))),
        k.if_else(
            target_is("hello_path"),
            builder.sequence(
                *send(
                    200,
                    headers(("s_content_type", "s_text_plain"), ("s_content_length", "s_hello_len")),
                    v("head_only"),
                ),
                k.if_(builder.not_(v("head_only")), body_text("conn", "hello")),
            ),
            k.if_else(
                target_is("echo_path"),
                builder.sequence(*echo),
                k.if_else(
                    target_is("nobody_path"),
                    builder.sequence(*send(204, headers(), v("head_only"))),
                    (
                        k.if_else(target_is("cost_path"), builder.sequence(*cost), not_found)
                        if instrumented
                        else not_found
                    ),
                ),
            ),
        ),
        awaited("body_end", v("conn"), v("dl")),
        k.if_(builder.not_(lib("conn_keep_alive", v("conn"))), k.brk("requests")),
    )

    def refused(status):
        """The statement answering a head the library refused `status` with no body and `Connection: close`, the
        connection done."""
        return builder.sequence(
            *hg.refused(*send(status, headers(("s_content_length", "s_zero"), ("s_connection", "s_close")), i1(False)))
        )

    serve = builder.sequence(
        let("body", io.ex("buf_new", usize(BODY_MAX))),
        let("echo_buf", lib("bytes_new", builder.tuple())),
        *texts_let(
            "head",
            "hello",
            "not_found",
            "hello_path",
            "echo_path",
            "nobody_path",
            "reject_path",
            *(["cost_path"] if instrumented else []),
        ),
        k.loop(
            "requests",
            let("dl", k.add(now(), v("tmo"))),
            builder.module_builder.try_catch_finally(one_request, ("err", k.lo("error"), hg.error_arm(refused)), None),
        ),
        # the write side shut, then what the peer still sends read away until it closes
        let("dl", k.add(now(), v("tmo"))),
        builder.module_builder.try_catch_finally(
            builder.sequence(awaited("shutdown", v("conn"), v("dl")), awaited("drain", v("conn"), v("dl"))),
            ("__e3", k.lo("error"), builder.sequence()),
            None,
        ),
    )
    tasks.coro(builder, k, top, "serve", ["conn", "tmo"], "serve_fn_t", serve)

    # acceptor(listener, port, tmo): `listening on <port>` printed, then a serving task per connection.
    acceptor = builder.sequence(
        let("line", text("s_listening")),
        hg.push_u64(v("line"), k.numc(v("port"), "t_u64")),
        push_byte(v("line"), "\n"),
        hg.print_("line"),
        k.loop(
            "conns",
            let("tcp", io.ex("tcp_new", builder.tuple())),
            let("status", io.accept(v("listener"), v("tcp"))),
            k.if_(k.lt(v("status"), builder.number(0)), io.await_op(io.ex("sleep", u64(100))), k.cont("conns")),
            # (a connection over a capacity of zero is refused: this server's would be its own bug)
            builder.module_builder.try_catch_finally(
                tasks.spawn(
                    builder,
                    k,
                    "serve",
                    lib("conn_new", builder.call(builder.field(v("tcp"), "move"), builder.tuple()), usize(CAP)),
                    v("tmo"),
                ),
                ("__e4", k.lo("error"), k.trap()),
                None,
            ),
        ),
    )
    tasks.coro(builder, k, top, "acceptor", ["listener", "port", "tmo"], "acceptor_fn_t", acceptor)

    # client(port, peer, tmo): the checks over one connection to the server, then one to the peer.
    def header_is(resp, name, value, n):
        """The check `n`: `resp` has the header `b_<name>` saying `b_<value>`."""
        return check(
            builder.match_of(
                lib("header_find", builder.field(v(resp), "headers"), b(name)),
                "__index",
                None,
                entry("some", lib("header_value_is", builder.field(v(resp), "headers"), v("__index"), b(value))),
                entry("none", i1(False)),
            ),
            n,
        )

    def header_number_is(resp, index, number, n):
        """The check `n`: `resp` has the header at `index` (an option of a usize, `header_index`) and its value is
        the decimal `number` (None: no number)."""
        return check(
            builder.match_of(
                index,
                "__hi",
                None,
                entry(
                    "some",
                    builder.match_of(
                        lib("header_value_u64", builder.field(v(resp), "headers"), v("__hi")),
                        "__number",
                        None,
                        entry("some", i1(False) if number is None else k.eq(v("__number"), builder.number(number))),
                        entry("none", i1(number is None)),
                    ),
                ),
                entry("none", i1(False)),
            ),
            n,
        )

    def header_index(resp, name):
        """The index (an option of a usize) of `resp`'s header `b_<name>`."""
        return lib("header_find", builder.field(v(resp), "headers"), b(name))

    def headers_count_is(resp, count, n):
        """The check `n`: `resp` holds `count` headers (the headers alone: no terminator line)."""
        return check(k.eq(builder.field(builder.field(v(resp), "headers"), "len"), builder.number(count)), n)

    def port16(name):
        """The port `name` (the bound port, an i32, or one from the environment, a u64) as a u16."""
        return k.wrap(v(name), "t_u16")

    def body_is(name, length, n):
        """The check `n`: the body read (`total` bytes in `rbuf`) is the text `name` of `length` bytes."""
        return check(
            k.call(
                "span_eq",
                k.m(k.m(v("rbuf"), "slice"), "sub", builder.tuple(usize(0), v("total"))),
                io.span(k.cstr(name), usize(length)),
            ),
            n,
        )

    def exchange(req, head_only, *checks):
        """A block: `req` sent on `remote` (no body), the response read as `resp`, its body into `rbuf` as `total`,
        then `checks`."""
        return builder.sequence(
            let("__req", req),
            awaited("request_write", v("remote"), v("__req"), v("dl")),
            awaited("body_end", v("remote"), v("dl")),
            let("resp", awaited("response_read", v("remote"), head_only, v("dl"))),
            let("total", usize(0)),
            *read_body("remote", "rbuf", "total"),
            *checks,
        )

    def connected(host):
        """A new connection to the peer at `b_<host>`."""
        return let("remote", awaited("connect", b(host), port16("peer"), usize(CAP), v("dl")))

    def kind_of():
        """The number of the error `err`'s kind (`ERROR_KINDS`)."""
        return builder.match_of(v("err"), "__pl", None, *[entry(kind, i32(n)) for n, kind in enumerate(ERROR_KINDS)])

    def expect_error(kind, n, *stmts):
        """The check `n`: `stmts` fail with an error of `kind`."""
        return builder.sequence(
            let("__got", i32(-1)),
            builder.module_builder.try_catch_finally(
                builder.sequence(*stmts), ("err", k.lo("error"), k.set(v("__got"), kind_of())), None
            ),
            check(k.eq(v("__got"), builder.number(ERROR_KINDS.index(kind))), n),
        )

    client_checks = [
        let("remote", awaited("connect", b("localhost"), port16("port"), usize(CAP), v("dl"))),
        # GET /hello
        exchange(
            request("s_get", "s_hello_path", headers(("s_host", "s_localhost"))),
            i1(False),
            check(status_is("resp", 200), 1),
            header_is("resp", "content_length", "hello_len", 2),
            body_is("s_hello", len(HELLO), 3),
            check(lib("conn_keep_alive", v("remote")), 4),
            # a header value that is no number: `none`; the two headers alone in the head
            header_number_is("resp", header_index("resp", "content_type"), None, 13),
            headers_count_is("resp", 2, 14),
            header_number_is("resp", header_index("resp", "content_length"), len(HELLO), 15),
        ),
        # POST /echo, chunked
        let(
            "__req2",
            request("s_post", "s_echo_path", headers(("s_host", "s_localhost"), ("s_transfer_encoding", "s_chunked"))),
        ),
        awaited("request_write", v("remote"), v("__req2"), v("dl")),
        body_text("remote", "abc"),
        body_text("remote", "defgh"),
        awaited("body_end", v("remote"), v("dl")),
        let("resp2", awaited("response_read", v("remote"), i1(False), v("dl"))),
        let("total", usize(0)),
        *read_body("remote", "rbuf", "total"),
        check(status_is("resp2", 200), 5),
        header_is("resp2", "transfer_encoding", "chunked", 6),
        body_is("s_echo_expected", ECHO_EXPECTED_LEN, 7),
        # GET /nobody
        exchange(
            request("s_get", "s_nobody_path", headers(("s_host", "s_localhost"))),
            i1(False),
            check(status_is("resp", 204), 8),
            check(k.eq(v("total"), builder.number(0)), 9),
        ),
        # HEAD /hello
        exchange(
            request("s_head", "s_hello_path", headers(("s_host", "s_localhost"))),
            i1(True),
            check(status_is("resp", 200), 10),
            header_is("resp", "content_length", "hello_len", 11),
            check(k.eq(v("total"), builder.number(0)), 12),
        ),
    ]

    def sink_fill(value):
        """Statements: every byte i of the sink buffer set to `value(i)` (a usize to a u8)."""
        return [
            let("sink_i", usize(0)),
            k.loop(
                "sink_fill",
                k.if_(k.ge(v("sink_i"), builder.number(SINK_LEN)), k.brk("sink_fill")),
                k.set(k.at(v("sink_bufp"), v("sink_i")), value(v("sink_i"))),
                k.set(v("sink_i"), k.add(v("sink_i"), builder.number(1))),
            ),
        ]

    def sink(n, *length_header):
        """The check `n`: the whole sink buffer (byte i is i % 251) written to the peer's `/sink` in one
        `body_write`, chunked or with `length_header` (the header pair declaring its length), the peer answering 200
        when every byte arrived. The peer reads nothing until `sink_signal` prints `sink pending` (the event `sev`
        set just before the write wakes it, and it runs once the write suspends): the socket cannot take the body at
        once, so the write suspends with the rest copied, and `sink_signal` overwrites the buffer before the peer
        reads: the peer sees the pattern only if what the socket did not take was sent from the copy."""
        framing = length_header if length_header else [("s_transfer_encoding", "s_chunked")]
        return builder.sequence(
            *sink_fill(lambda i: k.wrap(k.rem(i, builder.number(251)), "t_u8")),
            k.set(v("dl"), k.add(now(), v("tmo"))),
            connected("loopback"),
            let("__sink_req", request("s_post", "s_sink_path", headers(("s_host", "s_localhost"), *framing))),
            awaited("request_write", v("remote"), v("__sink_req"), v("dl")),
            io.ex("event_set", v("sev")),
            k.set(k.at(k.gptr("sink_phase")), i32(1)),
            awaited("body_write", v("remote"), v("sink_buf"), usize(0), usize(SINK_LEN), v("dl")),
            k.set(k.at(k.gptr("sink_phase")), i32(0)),
            awaited("body_end", v("remote"), v("dl")),
            let("__sink_resp", awaited("response_read", v("remote"), i1(False), v("dl"))),
            awaited("body_discard", v("remote"), v("dl")),
            check(status_is("__sink_resp", 200), n),
        )

    peer_checks = [
        connected("loopback"),
        exchange(
            request("s_get", "s_peer_path", headers(("s_host", "s_localhost"))),
            i1(False),
            check(status_is("resp", 200), 21),
            check(k.eq(v("total"), builder.number(PEER_LEN)), 22),
            header_number_is("resp", header_index("resp", "content_length"), PEER_LEN, 23),
            # the file's bytes: byte i is i % 251
            let("ok", i1(True)),
            let("byte_i", usize(0)),
            k.loop(
                "bytes",
                k.if_(k.ge(v("byte_i"), v("total")), k.brk("bytes")),
                k.if_(
                    k.ne(bat(v("rbuf"), v("byte_i")), k.wrap(k.rem(v("byte_i"), builder.number(251)), "t_u8")),
                    k.set(v("ok"), i1(False)),
                ),
                k.set(v("byte_i"), k.add(v("byte_i"), builder.number(1))),
            ),
            check(v("ok"), 24),
        ),
        # a body running until the peer closes: the connection is not kept
        builder.sequence(
            connected("loopback"),
            exchange(
                request("s_get", "s_close_path", headers(("s_host", "s_localhost"))),
                i1(False),
                check(status_is("resp", 200), 25),
                body_is("s_close_body", len(CLOSE_BODY), 26),
                check(builder.not_(lib("conn_keep_alive", v("remote"))), 27),
            ),
        ),
        # a status line with no space before its empty reason
        builder.sequence(
            connected("loopback"),
            exchange(
                request("s_get", "s_nosp_path", headers(("s_host", "s_localhost"))),
                i1(False),
                check(status_is("resp", 200), 28),
                check(k.eq(builder.field(builder.field(v("resp"), "reason"), "len"), builder.number(0)), 29),
                body_is("s_nosp_body", len(NOSP_BODY), 30),
            ),
        ),
        # status lines the codec refuses: a status with a letter, one below 100, a reason not after a space
        *[
            builder.sequence(
                connected("loopback"),
                expect_error(
                    "malformed",
                    n,
                    exchange(request("s_get", path, headers(("s_host", "s_localhost"))), i1(False)),
                ),
            )
            for n, path in [(31, "s_bad_digits_path"), (32, "s_low_status_path"), (33, "s_reason_unspaced_path")]
        ],
        # an interim response (102) read bodiless, then the final one
        builder.sequence(
            connected("loopback"),
            exchange(
                request("s_get", "s_early_path", headers(("s_host", "s_localhost"))),
                i1(False),
                check(status_is("resp", 102), 61),
                check(k.eq(v("total"), builder.number(0)), 62),
            ),
            let("resp_final", awaited("response_read", v("remote"), i1(False), v("dl"))),
            let("total", usize(0)),
            *read_body("remote", "rbuf", "total"),
            check(status_is("resp_final", 200), 63),
            body_is("s_nosp_body", len(NOSP_BODY), 64),
        ),
        # a 304 declaring a length has no body, and keeps the connection
        builder.sequence(
            connected("loopback"),
            exchange(
                request("s_get", "s_notmod_path", headers(("s_host", "s_localhost"))),
                i1(False),
                check(status_is("resp", 304), 65),
                check(k.eq(v("total"), builder.number(0)), 66),
                check(lib("conn_keep_alive", v("remote")), 67),
            ),
        ),
        # Expect: 100-continue: the 100 read before the body is written, then the final response
        builder.sequence(
            connected("loopback"),
            let(
                "__expect_req",
                request(
                    "s_post",
                    "s_expect_path",
                    headers(
                        ("s_host", "s_localhost"), ("s_expect", "s_100_continue"), ("s_transfer_encoding", "s_chunked")
                    ),
                ),
            ),
            awaited("request_write", v("remote"), v("__expect_req"), v("dl")),
            let("resp_100", awaited("response_read", v("remote"), i1(False), v("dl"))),
            check(status_is("resp_100", 100), 68),
            body_text("remote", "abc"),
            awaited("body_end", v("remote"), v("dl")),
            let("resp_after", awaited("response_read", v("remote"), i1(False), v("dl"))),
            let("total", usize(0)),
            *read_body("remote", "rbuf", "total"),
            check(status_is("resp_after", 200), 69),
            check(k.eq(v("total"), builder.number(0)), 70),
        ),
        # codings before a final `chunked` are the application's: the body is the chunked payload, undecoded
        builder.sequence(
            connected("loopback"),
            exchange(
                request("s_get", "s_te_gzip_chunked_path", headers(("s_host", "s_localhost"))),
                i1(False),
                check(status_is("resp", 200), 71),
                body_is("s_abc", 3, 72),
                check(lib("conn_keep_alive", v("remote")), 73),
            ),
        ),
        # a Transfer-Encoding without a final `chunked`: the body runs until the peer closes
        builder.sequence(
            connected("loopback"),
            exchange(
                request("s_get", "s_te_gzip_path", headers(("s_host", "s_localhost"))),
                i1(False),
                check(status_is("resp", 200), 74),
                body_is("s_abc", 3, 75),
                check(builder.not_(lib("conn_keep_alive", v("remote"))), 76),
            ),
        ),
        # a body past what the socket takes at once (the gather write copies the rest), chunked and by length; the
        # buffer's raw storage: what `sink_signal` overwrites under the suspended write, and the client fills
        let("sink_buf", io.ex("buf_new", usize(SINK_LEN))),
        let("sink_bufp", raw_data(v("sink_buf"))),
        let("sev", io.ex("event_new", builder.tuple())),
        tasks.spawn(builder, k, "sink_signal", io.ex("event_clone", v("sev")), v("sink_bufp")),
        sink(34),
        sink(35, ("s_content_length", "s_sink_len")),
    ]

    error_checks = [
        # nobody listens at the dead port
        expect_error("io", 41, let("remote", awaited("connect", b("loopback"), port16("dead"), usize(CAP), v("dl")))),
        # a name that never resolves (RFC 6761 `.invalid`)
        expect_error(
            "io", 42, let("remote", awaited("connect", b("invalid_host"), port16("port"), usize(CAP), v("dl")))
        ),
        # a name holding a NUL is refused by the executor (`uv.e_inval`), not cut short
        builder.sequence(
            let("host_nul", text("s_localhost")),
            builder.call(builder.field(v("host_nul"), "push"), k.num(0, "t_u8")),
            expect_error(
                "io", 51, let("remote", awaited("connect", v("host_nul"), port16("port"), usize(CAP), v("dl")))
            ),
        ),
        # a connection of no buffer could hold no head
        expect_error("invalid", 52, let("__c0", lib("conn_new", io.ex("tcp_new", builder.tuple()), usize(0)))),
        builder.sequence(
            let("remote", awaited("connect", b("loopback"), port16("port"), usize(CAP), v("dl"))),
            # a header value holding CRLF is never written
            expect_error(
                "invalid",
                43,
                let(
                    "__req",
                    request("s_get", "s_hello_path", headers(("s_host", "s_localhost"), ("s_x_note", "s_injected"))),
                ),
                awaited("request_write", v("remote"), v("__req"), v("dl")),
            ),
            # a body read into no room is refused, not an empty read
            expect_error("invalid", 44, awaited("body_read", v("remote"), v("rbuf"), usize(BODY_MAX), v("dl"))),
            # statuses outside 100..999 are never written
            *[
                expect_error(
                    "invalid",
                    n,
                    let("__resp", response(status, headers(("s_content_length", "s_zero")))),
                    awaited("response_write", v("remote"), v("__resp"), i1(False), v("dl")),
                )
                for n, status in [(47, 99), (48, 1000)]
            ],
            # body ranges past the data are refused
            let(
                "__req",
                request(
                    "s_post", "s_echo_path", headers(("s_host", "s_localhost"), ("s_transfer_encoding", "s_chunked"))
                ),
            ),
            awaited("request_write", v("remote"), v("__req"), v("dl")),
            expect_error("invalid", 49, awaited("body_write", v("remote"), b("abc"), usize(1), usize(3), v("dl"))),
            expect_error("invalid", 50, awaited("body_write", v("remote"), b("abc"), usize(4), usize(0), v("dl"))),
            awaited("body_end", v("remote"), v("dl")),
        ),
    ]

    def guarded(stmts, done_text, error_check):
        """A block: `stmts` under the client's error handler (an error is the failed check `error_check`, printed
        with its kind), then `done_text` with the failed count."""
        return builder.sequence(
            let("dl", k.add(now(), v("tmo"))),
            builder.module_builder.try_catch_finally(
                builder.sequence(*stmts),
                (
                    "err",
                    k.lo("error"),
                    builder.sequence(*say("s_client_error", k.numc(kind_of(), "t_u64")), check(i1(False), error_check)),
                ),
                None,
            ),
            *say(done_text, k.numc(fails(), "t_u64")),
            k.set(fails(), i32(0)),
        )

    # each of the two `/sink` writes: once the client is suspended inside its `body_write` (check 36 when not), the
    # buffer overwritten (zeros) through its data pointer, then `sink pending` printed: the peer reads from then on
    sink_signal = builder.sequence(
        let("sink_n", i32(0)),
        k.loop(
            "sinks",
            k.if_(k.ge(v("sink_n"), builder.number(2)), k.brk("sinks")),
            check(k.eq(io.event_wait(v("ev")), builder.number(0)), 37),
            check(k.eq(k.at(k.gptr("sink_phase")), builder.number(1)), 36),
            *sink_fill(lambda i: k.num(0, "t_u8")),
            io.print_("s_sink_pending"),
            k.set(v("sink_n"), k.add(v("sink_n"), builder.number(1))),
        ),
    )
    tasks.coro(builder, k, top, "sink_signal", ["ev", "sink_bufp"], "sink_signal_fn_t", sink_signal)

    client = builder.sequence(
        let("rbuf", io.ex("buf_new", usize(BODY_MAX))),
        *texts_let(
            "localhost",
            "loopback",
            "invalid_host",
            "content_type",
            "content_length",
            "hello_len",
            "transfer_encoding",
            "chunked",
            "abc",
            "defgh",
        ),
        guarded(client_checks, "s_client_done", 0),
        k.if_(k.gt(v("peer"), builder.number(0)), guarded(peer_checks, "s_peer_done", 20)),
        guarded(error_checks, "s_errors_done", 40),
    )
    tasks.coro(builder, k, top, "client", ["port", "peer", "dead", "tmo"], "client_fn_t", client)

    stopper = builder.sequence(io.await_op(io.ex("signal", v("signum"))), io.ex("stop", builder.tuple()))
    tasks.coro(builder, k, top, "stopper", ["signum"], "stopper_fn_t", stopper)

    body = tasks.main_body(
        builder,
        k,
        hg.sigpipe_ignored(),
        *hg.env_u64("port", 0, 0, PORT_MAX, "s_port_bad"),
        *hg.env_u64("peer", 0, 0, PORT_MAX, "s_peer_bad"),
        *hg.env_u64("dead", 0, 0, PORT_MAX, "s_dead_bad"),
        *hg.env_u64("tmo", DEFAULT_TIMEOUT_MS, 1, TIMEOUT_MAX_MS, "s_tmo_bad"),
        let("listener", io.ex("tcp_new", builder.tuple())),
        let("loopback", text("s_loopback")),
        let("r", io.ex("tcp_listen", v("listener"), v("loopback"), k.wrap(v("port"), "t_u16"), i32(BACKLOG))),
        k.if_(
            k.lt(v("r"), builder.number(0)),
            c("printf", k.cstr("s_listen_failed"), k.lib("uv", "uv_strerror", v("r"))),
            builder.module_builder.return_to("main", i32(1)),
        ),
        let("bound", io.ex("tcp_port", v("listener"))),
        tasks.spawn(
            builder,
            k,
            "acceptor",
            builder.call(builder.field(v("listener"), "move"), builder.tuple()),
            v("bound"),
            v("tmo"),
        ),
        *([] if instrumented else [tasks.spawn(builder, k, "client", v("bound"), v("peer"), v("dead"), v("tmo"))]),
        tasks.spawn(builder, k, "stopper", k.lof("uv", "sig_term")),
        tasks.spawn(builder, k, "stopper", k.lof("uv", "sig_int")),
        builder.module_builder.return_to("main", io.ex("run", builder.tuple())),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    entry("mod", v("ll")),
                    entry("params", builder.tuple()),
                    entry("ty", v("main_fn_t")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(mode, builder, builder.use("platform"), v("ll")))
    return top
