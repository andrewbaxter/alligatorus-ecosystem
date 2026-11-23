"""http-test.atz / http-test-instrumented.atz: llvm apps checking http.atz with a server and a client in one process
(tests/http/http-test.py drives them over real sockets and against a Python peer server), awaiting the library's
coroutines as plain calls of their `call`. http-test.atz imports the library itself (http.atz) and has the server and
the client; http-test-instrumented.atz imports the instrumented build (http-instrumented.atz) for `conn_stats` and
has the server alone, with `/cost` (what the counting check of a slow sender reads). `main` reads `$PORT` (0, a free
port, without it), `$PEER_PORT` (a server to fetch from, 0 without it), `$DEAD_PORT`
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
CAPACITY = 16384
BODY_MAX = 65536
HELLO = "hello\n"
NOT_FOUND = "not found\n"
PEER_LENGTH = 1000
PEER_PATH = "/data.bin"
# what the peer's `/close` sends as a body running until it closes, and `/nosp`'s body (its status line has no reason)
CLOSE_BODY = "until the peer closes\n"
NO_SPACE_BODY = "ok"
# the body the client writes to the peer's `/sink` in one `body_write` (byte i is i % 251): far more than a socket
# takes at once while the peer, its receive buffer small, waits before reading, so the gather write copies the rest
SINK_LENGTH = 8 * 1024 * 1024 + 1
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
    ("s_nosp_body", NO_SPACE_BODY),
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
    ("s_sink_len", str(SINK_LENGTH)),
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
ECHO_EXPECTED_LENGTH = len("POST /echo\nhost: localhost\ntransfer-encoding: chunked\nabcdefgh")
# the error kinds, numbered for the client's report
ERROR_KINDS = ["io", "malformed", "unsupported", "too_large", "invalid"]


def module(builder, mode=APP, instrumented=False):
    """http-test.atz, or with `instrumented` http-test-instrumented.atz (`FILE_INSTRUMENTED`)."""
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("ll", builder.call(kit.llvm("new"), builder.tuple())))
    tasks.bind_libs(builder, kit, top)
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
    top.append(builder.let("main_fn_t", kit.fn_t([], "t_i32")))
    top.append(builder.let("serve_fn_t", kit.fn_t(["conn", "t_u64"], "t_void")))
    top.append(builder.let("acceptor_fn_t", kit.fn_t(["t_stream", "t_i32", "t_u64"], "t_void")))
    top.append(builder.let("client_fn_t", kit.fn_t(["t_i32", "t_u64", "t_u64", "t_u64"], "t_void")))
    top.append(builder.let("stopper_fn_t", kit.fn_t(["t_i32"], "t_void")))
    top.append(builder.let("event_t", builder.field(builder.use("ex"), "event")))
    top.append(builder.let("sink_signal_fn_t", kit.fn_t(["event_t", "t_pu8"], "t_void")))
    for name, text in TEXTS:
        kit.text(top, name, text)
    kit.global_(top, "fails", "t_i32")
    # where the client is in a `/sink` write: 1 inside its `body_write`, else 0
    kit.global_(top, "sink_phase", "t_i32")

    use = builder.use
    let = builder.let
    io = tasks.Io(builder, kit)
    http_glue = tasks.Http(builder, kit, io)
    http_glue.texts(top, REASONS)
    http_glue.dependencies(top)

    def libc_call(name, *arguments):
        return kit.lib("c", name, *arguments)

    def u64(value):
        return kit.num(value, "t_u64")

    def usize(value):
        return kit.num(value, "t_usize")

    def i32(value):
        return kit.num(value, "t_i32")

    boolean = kit.b
    library_call = http_glue.library_call
    awaited = http_glue.awaited
    byte_length = http_glue.byte_length
    byte_at = http_glue.byte_at
    text = http_glue.text
    texts_let = http_glue.texts_let
    text_bytes = http_glue.text_bytes
    headers = http_glue.headers
    response = http_glue.response

    def now():
        return io.ex("now", builder.tuple())

    def fails():
        return kit.at(kit.gptr("fails"))

    def push_byte(destination, character):
        return http_glue.push(destination, kit.num(ord(character), "t_u8"))

    def say(name, number):
        """Statements: the text `name`, the decimal `number` (a u64) and a newline printed."""
        return [
            let("__say", text(name)),
            http_glue.push_u64(use("__say"), number),
            push_byte(use("__say"), "\n"),
            http_glue.print_("__say"),
        ]

    def check(condition, check_number):
        """The check `n` of the client: a failure counts and is printed."""
        return kit.if_(
            builder.not_(condition),
            kit.set(fails(), kit.add(fails(), builder.number(1))),
            *say("s_fail", u64(check_number)),
        )

    def raw_data(bytes_):
        """The raw storage of the byte vec `b` (a `ptr(u8)`; vec-llvm-sys.atz's `data_key`)."""
        return kit.cast(builder.module_builder.field(bytes_, kit.lo("vec_data_key")), "t_pu8")

    def header_at(resp, i):
        """The header `i` (usize) of `resp`'s headers, in place."""
        return builder.call(builder.field(builder.field(use(resp), "headers"), "at"), i)

    # span_eq(a, b): whether the byte slices `a` and `b` hold the same bytes
    kit.dep(
        top,
        "span_eq",
        ["a", "b"],
        ["t_span", "t_span"],
        "t_i1",
        let("n", kit.num(builder.field(use("a"), "len"), "t_usize")),
        kit.if_(kit.ne(use("n"), kit.num(builder.field(use("b"), "len"), "t_usize")), kit.ret(kit.b(False))),
        let("i", usize(0)),
        kit.loop(
            "cmp",
            kit.if_(kit.ge(use("i"), use("n")), kit.brk("cmp")),
            kit.if_(kit.ne(kit.m(use("a"), "at", use("i")), kit.m(use("b"), "at", use("i"))), kit.ret(kit.b(False))),
            kit.set(use("i"), kit.add(use("i"), builder.number(1))),
        ),
        kit.ret(kit.b(True)),
    )

    def request(method, target, header_values):
        return builder.module_builder.as_(
            builder.record(
                entry("method", text(method)),
                entry("target", text(target)),
                entry("version", text("s_http11")),
                entry("headers", header_values),
            ),
            kit.lo("t_Request"),
        )

    def read_body(connection, buffer, total):
        """Statements: the body of `conn` read into `buf` from its start, `total` (usize, bound before) its length; a
        body past the buffer is read up to it."""
        return [
            kit.loop(
                "read_body",
                kit.if_(kit.ge(use(total), byte_length(use(buffer))), kit.brk("read_body")),
                builder.match_of(
                    awaited("body_read", use(connection), use(buffer), use(total), use("dl")),
                    "__got",
                    None,
                    entry("some", kit.set(use(total), kit.add(use(total), use("__got")))),
                    entry("none", kit.brk("read_body")),
                ),
            )
        ]

    send = http_glue.send

    def body_text(connection, name):
        """The whole byte vec `b_<name>` (`texts_let`) written as body bytes on `conn`."""
        return awaited(
            "body_write", use(connection), text_bytes(name), usize(0), byte_length(text_bytes(name)), use("dl")
        )

    def echo_line(*parts):
        """Statements: the echo buffer cleared, each of `parts` (a byte slice expression, or a one-character text)
        pushed onto it, then a newline, and the line written as body bytes."""
        return [
            kit.m(use("echo_buf"), "clear"),
            *[
                push_byte(use("echo_buf"), part) if isinstance(part, str) else kit.m(use("echo_buf"), "extend", part)
                for part in parts
            ],
            push_byte(use("echo_buf"), "\n"),
            awaited("body_write", use("conn"), use("echo_buf"), usize(0), byte_length(use("echo_buf")), use("dl")),
        ]

    def target_is(name):
        return library_call("text_eq", builder.field(use("req"), "target"), text_bytes(name))

    def status_is(resp, status):
        return kit.eq(builder.field(use(resp), "status"), builder.number(status))

    # serve(conn, tmo): requests until the peer stops keeping the connection, each answered by its target.
    def part(base, *names):
        """The bytes of the byte vec at `names` under `base` (a place) as a byte slice."""
        return kit.m(builder.field(base, *names), "slice")

    echo = [
        *send(200, headers(("s_transfer_encoding", "s_chunked")), use("head_only")),
        kit.if_(
            builder.not_(use("head_only")),
            *echo_line(part(use("req"), "method"), " ", part(use("req"), "target")),
            let("line_i", usize(0)),
            kit.loop(
                "lines",
                kit.if_(
                    kit.ge(use("line_i"), builder.field(builder.field(use("req"), "headers"), "len")), kit.brk("lines")
                ),
                # the header's name and value read in place
                *echo_line(
                    part(header_at("req", use("line_i")), "name"),
                    ":",
                    " ",
                    part(header_at("req", use("line_i")), "value"),
                ),
                kit.set(use("line_i"), kit.add(use("line_i"), builder.number(1))),
            ),
            awaited("body_write", use("conn"), use("body"), usize(0), use("total"), use("dl")),
        ),
    ]
    # /cost: what parsing has cost on the connection so far (the instrumented build's `conn_stats`), as
    # `x-cost: <parses> <scanned>`
    cost = (
        []
        if not instrumented
        else [
            let("stats", library_call("conn_stats", use("conn"))),
            let("cost_text", library_call("bytes_new", builder.tuple())),
            http_glue.push_u64(use("cost_text"), builder.field(use("stats"), "parses")),
            push_byte(use("cost_text"), " "),
            http_glue.push_u64(use("cost_text"), builder.field(use("stats"), "scanned")),
            let("cost_headers", library_call("headers_new", builder.tuple())),
            http_glue.push_header(use("cost_headers"), "s_content_length", text("s_zero")),
            http_glue.push_header(
                use("cost_headers"), "s_x_cost", builder.call_method_no_argument(use("cost_text"), "move")
            ),
            *send(200, builder.call_method_no_argument(use("cost_headers"), "move"), use("head_only")),
        ]
    )
    not_found = builder.sequence(
        *send(404, headers(("s_content_length", "s_not_found_len")), use("head_only")),
        kit.if_(builder.not_(use("head_only")), body_text("conn", "not_found")),
    )
    one_request = builder.sequence(
        let("req", awaited("request_read", use("conn"), use("dl"))),
        # the final response before the body: what the peer's `Expect` gets instead of `100 Continue`, the connection
        # then done (its body never read: `drain` drops what arrives)
        kit.if_(
            target_is("reject_path"),
            *send(417, headers(("s_content_length", "s_zero"), ("s_connection", "s_close")), boolean(False)),
            awaited("body_end", use("conn"), use("dl")),
            kit.brk("requests"),
        ),
        let("total", usize(0)),
        *read_body("conn", "body", "total"),
        # what the buffer does not hold is dropped
        awaited("body_discard", use("conn"), use("dl")),
        let("head_only", library_call("text_eq", builder.field(use("req"), "method"), text_bytes("head"))),
        kit.if_else(
            target_is("hello_path"),
            builder.sequence(
                *send(
                    200,
                    headers(("s_content_type", "s_text_plain"), ("s_content_length", "s_hello_len")),
                    use("head_only"),
                ),
                kit.if_(builder.not_(use("head_only")), body_text("conn", "hello")),
            ),
            kit.if_else(
                target_is("echo_path"),
                builder.sequence(*echo),
                kit.if_else(
                    target_is("nobody_path"),
                    builder.sequence(*send(204, headers(), use("head_only"))),
                    (
                        kit.if_else(target_is("cost_path"), builder.sequence(*cost), not_found)
                        if instrumented
                        else not_found
                    ),
                ),
            ),
        ),
        awaited("body_end", use("conn"), use("dl")),
        kit.if_(builder.not_(library_call("conn_keep_alive", use("conn"))), kit.brk("requests")),
    )

    def refused(status):
        """The statement answering a head the library refused `status` with no body and `Connection: close`, the
        connection done."""
        return builder.sequence(
            *http_glue.refused(
                *send(status, headers(("s_content_length", "s_zero"), ("s_connection", "s_close")), boolean(False))
            )
        )

    serve = builder.sequence(
        let("body", io.ex("buf_new", usize(BODY_MAX))),
        let("echo_buf", library_call("bytes_new", builder.tuple())),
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
        kit.loop(
            "requests",
            let("dl", kit.add(now(), use("tmo"))),
            builder.module_builder.try_catch_finally(
                one_request, ("err", kit.lo("error"), http_glue.error_arm(refused)), None
            ),
        ),
        # the write side shut, then what the peer still sends read away until it closes
        let("dl", kit.add(now(), use("tmo"))),
        builder.module_builder.try_catch_finally(
            builder.sequence(awaited("shutdown", use("conn"), use("dl")), awaited("drain", use("conn"), use("dl"))),
            ("__e3", kit.lo("error"), builder.sequence()),
            None,
        ),
    )
    tasks.coro(builder, kit, top, "serve", ["conn", "tmo"], "serve_fn_t", serve)

    # acceptor(listener, port, tmo): `listening on <port>` printed, then a serving task per connection.
    acceptor = builder.sequence(
        let("line", text("s_listening")),
        http_glue.push_u64(use("line"), kit.numc(use("port"), "t_u64")),
        push_byte(use("line"), "\n"),
        http_glue.print_("line"),
        kit.loop(
            "conns",
            let("tcp", io.ex("tcp_new", builder.tuple())),
            let("status", io.accept(use("listener"), use("tcp"))),
            kit.if_(kit.lt(use("status"), builder.number(0)), io.await_op(io.ex("sleep", u64(100))), kit.cont("conns")),
            # (a connection over a capacity of zero is refused: this server's would be its own bug)
            builder.module_builder.try_catch_finally(
                tasks.spawn(
                    builder,
                    kit,
                    "serve",
                    library_call(
                        "conn_new", builder.call(builder.field(use("tcp"), "move"), builder.tuple()), usize(CAPACITY)
                    ),
                    use("tmo"),
                ),
                ("__e4", kit.lo("error"), kit.trap()),
                None,
            ),
        ),
    )
    tasks.coro(builder, kit, top, "acceptor", ["listener", "port", "tmo"], "acceptor_fn_t", acceptor)

    # client(port, peer, tmo): the checks over one connection to the server, then one to the peer.
    def header_is(resp, name, value, check_number):
        """The check `n`: `resp` has the header `b_<name>` saying `b_<value>`."""
        return check(
            builder.match_of(
                library_call("header_find", builder.field(use(resp), "headers"), text_bytes(name)),
                "__index",
                None,
                entry(
                    "some",
                    library_call(
                        "header_value_is", builder.field(use(resp), "headers"), use("__index"), text_bytes(value)
                    ),
                ),
                entry("none", boolean(False)),
            ),
            check_number,
        )

    def header_number_is(resp, index, number, check_number):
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
                        library_call("header_value_u64", builder.field(use(resp), "headers"), use("__hi")),
                        "__number",
                        None,
                        entry(
                            "some",
                            boolean(False) if number is None else kit.eq(use("__number"), builder.number(number)),
                        ),
                        entry("none", boolean(number is None)),
                    ),
                ),
                entry("none", boolean(False)),
            ),
            check_number,
        )

    def header_index(resp, name):
        """The index (an option of a usize) of `resp`'s header `b_<name>`."""
        return library_call("header_find", builder.field(use(resp), "headers"), text_bytes(name))

    def headers_count_is(resp, count, check_number):
        """The check `n`: `resp` holds `count` headers (the headers alone: no terminator line)."""
        return check(
            kit.eq(builder.field(builder.field(use(resp), "headers"), "len"), builder.number(count)), check_number
        )

    def port16(name):
        """The port `name` (the bound port, an i32, or one from the environment, a u64) as a u16."""
        return kit.wrap(use(name), "t_u16")

    def body_is(name, length, check_number):
        """The check `n`: the body read (`total` bytes in `rbuf`) is the text `name` of `length` bytes."""
        return check(
            kit.call(
                "span_eq",
                kit.m(kit.m(use("rbuf"), "slice"), "sub", builder.tuple(usize(0), use("total"))),
                io.span(kit.cstr(name), usize(length)),
            ),
            check_number,
        )

    def exchange(request, head_only, *checks):
        """A block: `req` sent on `remote` (no body), the response read as `resp`, its body into `rbuf` as `total`,
        then `checks`."""
        return builder.sequence(
            let("__req", request),
            awaited("request_write", use("remote"), use("__req"), use("dl")),
            awaited("body_end", use("remote"), use("dl")),
            let("resp", awaited("response_read", use("remote"), head_only, use("dl"))),
            let("total", usize(0)),
            *read_body("remote", "rbuf", "total"),
            *checks,
        )

    def connected(host):
        """A new connection to the peer at `b_<host>`."""
        return let("remote", awaited("connect", text_bytes(host), port16("peer"), usize(CAPACITY), use("dl")))

    def kind_of():
        """The number of the error `err`'s kind (`ERROR_KINDS`)."""
        return builder.match_of(
            use("err"), "__pl", None, *[entry(kind, i32(ordinal)) for ordinal, kind in enumerate(ERROR_KINDS)]
        )

    def expect_error(kind, check_number, *statements):
        """The check `n`: `stmts` fail with an error of `kind`."""
        return builder.sequence(
            let("__got", i32(-1)),
            builder.module_builder.try_catch_finally(
                builder.sequence(*statements), ("err", kit.lo("error"), kit.set(use("__got"), kind_of())), None
            ),
            check(kit.eq(use("__got"), builder.number(ERROR_KINDS.index(kind))), check_number),
        )

    client_checks = [
        let("remote", awaited("connect", text_bytes("localhost"), port16("port"), usize(CAPACITY), use("dl"))),
        # GET /hello
        exchange(
            request("s_get", "s_hello_path", headers(("s_host", "s_localhost"))),
            boolean(False),
            check(status_is("resp", 200), 1),
            header_is("resp", "content_length", "hello_len", 2),
            body_is("s_hello", len(HELLO), 3),
            check(library_call("conn_keep_alive", use("remote")), 4),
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
        awaited("request_write", use("remote"), use("__req2"), use("dl")),
        body_text("remote", "abc"),
        body_text("remote", "defgh"),
        awaited("body_end", use("remote"), use("dl")),
        let("resp2", awaited("response_read", use("remote"), boolean(False), use("dl"))),
        let("total", usize(0)),
        *read_body("remote", "rbuf", "total"),
        check(status_is("resp2", 200), 5),
        header_is("resp2", "transfer_encoding", "chunked", 6),
        body_is("s_echo_expected", ECHO_EXPECTED_LENGTH, 7),
        # GET /nobody
        exchange(
            request("s_get", "s_nobody_path", headers(("s_host", "s_localhost"))),
            boolean(False),
            check(status_is("resp", 204), 8),
            check(kit.eq(use("total"), builder.number(0)), 9),
        ),
        # HEAD /hello
        exchange(
            request("s_head", "s_hello_path", headers(("s_host", "s_localhost"))),
            boolean(True),
            check(status_is("resp", 200), 10),
            header_is("resp", "content_length", "hello_len", 11),
            check(kit.eq(use("total"), builder.number(0)), 12),
        ),
    ]

    def sink_fill(value):
        """Statements: every byte i of the sink buffer set to `value(i)` (a usize to a u8)."""
        return [
            let("sink_i", usize(0)),
            kit.loop(
                "sink_fill",
                kit.if_(kit.ge(use("sink_i"), builder.number(SINK_LENGTH)), kit.brk("sink_fill")),
                kit.set(kit.at(use("sink_bufp"), use("sink_i")), value(use("sink_i"))),
                kit.set(use("sink_i"), kit.add(use("sink_i"), builder.number(1))),
            ),
        ]

    def sink(check_number, *length_header):
        """The check `n`: the whole sink buffer (byte i is i % 251) written to the peer's `/sink` in one
        `body_write`, chunked or with `length_header` (the header pair declaring its length), the peer answering 200
        when every byte arrived. The peer reads nothing until `sink_signal` prints `sink pending` (the event `sev`
        set just before the write wakes it, and it runs once the write suspends): the socket cannot take the body at
        once, so the write suspends with the rest copied, and `sink_signal` overwrites the buffer before the peer
        reads: the peer sees the pattern only if what the socket did not take was sent from the copy."""
        framing = length_header if length_header else [("s_transfer_encoding", "s_chunked")]
        return builder.sequence(
            *sink_fill(lambda i: kit.wrap(kit.rem(i, builder.number(251)), "t_u8")),
            kit.set(use("dl"), kit.add(now(), use("tmo"))),
            connected("loopback"),
            let("__sink_req", request("s_post", "s_sink_path", headers(("s_host", "s_localhost"), *framing))),
            awaited("request_write", use("remote"), use("__sink_req"), use("dl")),
            io.ex("event_set", use("sev")),
            kit.set(kit.at(kit.gptr("sink_phase")), i32(1)),
            awaited("body_write", use("remote"), use("sink_buf"), usize(0), usize(SINK_LENGTH), use("dl")),
            kit.set(kit.at(kit.gptr("sink_phase")), i32(0)),
            awaited("body_end", use("remote"), use("dl")),
            let("__sink_resp", awaited("response_read", use("remote"), boolean(False), use("dl"))),
            awaited("body_discard", use("remote"), use("dl")),
            check(status_is("__sink_resp", 200), check_number),
        )

    peer_checks = [
        connected("loopback"),
        exchange(
            request("s_get", "s_peer_path", headers(("s_host", "s_localhost"))),
            boolean(False),
            check(status_is("resp", 200), 21),
            check(kit.eq(use("total"), builder.number(PEER_LENGTH)), 22),
            header_number_is("resp", header_index("resp", "content_length"), PEER_LENGTH, 23),
            # the file's bytes: byte i is i % 251
            let("ok", boolean(True)),
            let("byte_i", usize(0)),
            kit.loop(
                "bytes",
                kit.if_(kit.ge(use("byte_i"), use("total")), kit.brk("bytes")),
                kit.if_(
                    kit.ne(
                        byte_at(use("rbuf"), use("byte_i")),
                        kit.wrap(kit.rem(use("byte_i"), builder.number(251)), "t_u8"),
                    ),
                    kit.set(use("ok"), boolean(False)),
                ),
                kit.set(use("byte_i"), kit.add(use("byte_i"), builder.number(1))),
            ),
            check(use("ok"), 24),
        ),
        # a body running until the peer closes: the connection is not kept
        builder.sequence(
            connected("loopback"),
            exchange(
                request("s_get", "s_close_path", headers(("s_host", "s_localhost"))),
                boolean(False),
                check(status_is("resp", 200), 25),
                body_is("s_close_body", len(CLOSE_BODY), 26),
                check(builder.not_(library_call("conn_keep_alive", use("remote"))), 27),
            ),
        ),
        # a status line with no space before its empty reason
        builder.sequence(
            connected("loopback"),
            exchange(
                request("s_get", "s_nosp_path", headers(("s_host", "s_localhost"))),
                boolean(False),
                check(status_is("resp", 200), 28),
                check(kit.eq(builder.field(builder.field(use("resp"), "reason"), "len"), builder.number(0)), 29),
                body_is("s_nosp_body", len(NO_SPACE_BODY), 30),
            ),
        ),
        # status lines the codec refuses: a status with a letter, one below 100, a reason not after a space
        *[
            builder.sequence(
                connected("loopback"),
                expect_error(
                    "malformed",
                    check_number,
                    exchange(request("s_get", path, headers(("s_host", "s_localhost"))), boolean(False)),
                ),
            )
            for check_number, path in [
                (31, "s_bad_digits_path"),
                (32, "s_low_status_path"),
                (33, "s_reason_unspaced_path"),
            ]
        ],
        # an interim response (102) read bodiless, then the final one
        builder.sequence(
            connected("loopback"),
            exchange(
                request("s_get", "s_early_path", headers(("s_host", "s_localhost"))),
                boolean(False),
                check(status_is("resp", 102), 61),
                check(kit.eq(use("total"), builder.number(0)), 62),
            ),
            let("resp_final", awaited("response_read", use("remote"), boolean(False), use("dl"))),
            let("total", usize(0)),
            *read_body("remote", "rbuf", "total"),
            check(status_is("resp_final", 200), 63),
            body_is("s_nosp_body", len(NO_SPACE_BODY), 64),
        ),
        # a 304 declaring a length has no body, and keeps the connection
        builder.sequence(
            connected("loopback"),
            exchange(
                request("s_get", "s_notmod_path", headers(("s_host", "s_localhost"))),
                boolean(False),
                check(status_is("resp", 304), 65),
                check(kit.eq(use("total"), builder.number(0)), 66),
                check(library_call("conn_keep_alive", use("remote")), 67),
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
            awaited("request_write", use("remote"), use("__expect_req"), use("dl")),
            let("resp_100", awaited("response_read", use("remote"), boolean(False), use("dl"))),
            check(status_is("resp_100", 100), 68),
            body_text("remote", "abc"),
            awaited("body_end", use("remote"), use("dl")),
            let("resp_after", awaited("response_read", use("remote"), boolean(False), use("dl"))),
            let("total", usize(0)),
            *read_body("remote", "rbuf", "total"),
            check(status_is("resp_after", 200), 69),
            check(kit.eq(use("total"), builder.number(0)), 70),
        ),
        # codings before a final `chunked` are the application's: the body is the chunked payload, undecoded
        builder.sequence(
            connected("loopback"),
            exchange(
                request("s_get", "s_te_gzip_chunked_path", headers(("s_host", "s_localhost"))),
                boolean(False),
                check(status_is("resp", 200), 71),
                body_is("s_abc", 3, 72),
                check(library_call("conn_keep_alive", use("remote")), 73),
            ),
        ),
        # a Transfer-Encoding without a final `chunked`: the body runs until the peer closes
        builder.sequence(
            connected("loopback"),
            exchange(
                request("s_get", "s_te_gzip_path", headers(("s_host", "s_localhost"))),
                boolean(False),
                check(status_is("resp", 200), 74),
                body_is("s_abc", 3, 75),
                check(builder.not_(library_call("conn_keep_alive", use("remote"))), 76),
            ),
        ),
        # a body past what the socket takes at once (the gather write copies the rest), chunked and by length; the
        # buffer's raw storage: what `sink_signal` overwrites under the suspended write, and the client fills
        let("sink_buf", io.ex("buf_new", usize(SINK_LENGTH))),
        let("sink_bufp", raw_data(use("sink_buf"))),
        let("sev", io.ex("event_new", builder.tuple())),
        tasks.spawn(builder, kit, "sink_signal", io.ex("event_clone", use("sev")), use("sink_bufp")),
        sink(34),
        sink(35, ("s_content_length", "s_sink_len")),
    ]

    error_checks = [
        # nobody listens at the dead port
        expect_error(
            "io",
            41,
            let("remote", awaited("connect", text_bytes("loopback"), port16("dead"), usize(CAPACITY), use("dl"))),
        ),
        # a name that never resolves (RFC 6761 `.invalid`)
        expect_error(
            "io",
            42,
            let("remote", awaited("connect", text_bytes("invalid_host"), port16("port"), usize(CAPACITY), use("dl"))),
        ),
        # a name holding a NUL is refused by the executor (`uv.e_inval`), not cut short
        builder.sequence(
            let("host_nul", text("s_localhost")),
            builder.call(builder.field(use("host_nul"), "push"), kit.num(0, "t_u8")),
            expect_error(
                "io", 51, let("remote", awaited("connect", use("host_nul"), port16("port"), usize(CAPACITY), use("dl")))
            ),
        ),
        # a connection of no buffer could hold no head
        expect_error("invalid", 52, let("__c0", library_call("conn_new", io.ex("tcp_new", builder.tuple()), usize(0)))),
        builder.sequence(
            let("remote", awaited("connect", text_bytes("loopback"), port16("port"), usize(CAPACITY), use("dl"))),
            # a header value holding CRLF is never written
            expect_error(
                "invalid",
                43,
                let(
                    "__req",
                    request("s_get", "s_hello_path", headers(("s_host", "s_localhost"), ("s_x_note", "s_injected"))),
                ),
                awaited("request_write", use("remote"), use("__req"), use("dl")),
            ),
            # a body read into no room is refused, not an empty read
            expect_error("invalid", 44, awaited("body_read", use("remote"), use("rbuf"), usize(BODY_MAX), use("dl"))),
            # statuses outside 100..999 are never written
            *[
                expect_error(
                    "invalid",
                    check_number,
                    let("__resp", response(status, headers(("s_content_length", "s_zero")))),
                    awaited("response_write", use("remote"), use("__resp"), boolean(False), use("dl")),
                )
                for check_number, status in [(47, 99), (48, 1000)]
            ],
            # body ranges past the data are refused
            let(
                "__req",
                request(
                    "s_post", "s_echo_path", headers(("s_host", "s_localhost"), ("s_transfer_encoding", "s_chunked"))
                ),
            ),
            awaited("request_write", use("remote"), use("__req"), use("dl")),
            expect_error(
                "invalid", 49, awaited("body_write", use("remote"), text_bytes("abc"), usize(1), usize(3), use("dl"))
            ),
            expect_error(
                "invalid", 50, awaited("body_write", use("remote"), text_bytes("abc"), usize(4), usize(0), use("dl"))
            ),
            awaited("body_end", use("remote"), use("dl")),
        ),
    ]

    def guarded(statements, done_text, error_check):
        """A block: `stmts` under the client's error handler (an error is the failed check `error_check`, printed
        with its kind), then `done_text` with the failed count."""
        return builder.sequence(
            let("dl", kit.add(now(), use("tmo"))),
            builder.module_builder.try_catch_finally(
                builder.sequence(*statements),
                (
                    "err",
                    kit.lo("error"),
                    builder.sequence(
                        *say("s_client_error", kit.numc(kind_of(), "t_u64")), check(boolean(False), error_check)
                    ),
                ),
                None,
            ),
            *say(done_text, kit.numc(fails(), "t_u64")),
            kit.set(fails(), i32(0)),
        )

    # each of the two `/sink` writes: once the client is suspended inside its `body_write` (check 36 when not), the
    # buffer overwritten (zeros) through its data pointer, then `sink pending` printed: the peer reads from then on
    sink_signal = builder.sequence(
        let("sink_n", i32(0)),
        kit.loop(
            "sinks",
            kit.if_(kit.ge(use("sink_n"), builder.number(2)), kit.brk("sinks")),
            check(kit.eq(io.event_wait(use("ev")), builder.number(0)), 37),
            check(kit.eq(kit.at(kit.gptr("sink_phase")), builder.number(1)), 36),
            *sink_fill(lambda i: kit.num(0, "t_u8")),
            io.print_("s_sink_pending"),
            kit.set(use("sink_n"), kit.add(use("sink_n"), builder.number(1))),
        ),
    )
    tasks.coro(builder, kit, top, "sink_signal", ["ev", "sink_bufp"], "sink_signal_fn_t", sink_signal)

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
        kit.if_(kit.gt(use("peer"), builder.number(0)), guarded(peer_checks, "s_peer_done", 20)),
        guarded(error_checks, "s_errors_done", 40),
    )
    tasks.coro(builder, kit, top, "client", ["port", "peer", "dead", "tmo"], "client_fn_t", client)

    stopper = builder.sequence(io.await_op(io.ex("signal", use("signum"))), io.ex("stop", builder.tuple()))
    tasks.coro(builder, kit, top, "stopper", ["signum"], "stopper_fn_t", stopper)

    body = tasks.main_body(
        builder,
        kit,
        http_glue.sigpipe_ignored(),
        *http_glue.environment_u64("port", 0, 0, PORT_MAX, "s_port_bad"),
        *http_glue.environment_u64("peer", 0, 0, PORT_MAX, "s_peer_bad"),
        *http_glue.environment_u64("dead", 0, 0, PORT_MAX, "s_dead_bad"),
        *http_glue.environment_u64("tmo", DEFAULT_TIMEOUT_MS, 1, TIMEOUT_MAX_MS, "s_tmo_bad"),
        let("listener", io.ex("tcp_new", builder.tuple())),
        let("loopback", text("s_loopback")),
        let("r", io.ex("tcp_listen", use("listener"), use("loopback"), kit.wrap(use("port"), "t_u16"), i32(BACKLOG))),
        kit.if_(
            kit.lt(use("r"), builder.number(0)),
            libc_call("printf", kit.cstr("s_listen_failed"), kit.lib("uv", "uv_strerror", use("r"))),
            builder.module_builder.return_to("main", i32(1)),
        ),
        let("bound", io.ex("tcp_port", use("listener"))),
        tasks.spawn(
            builder,
            kit,
            "acceptor",
            builder.call(builder.field(use("listener"), "move"), builder.tuple()),
            use("bound"),
            use("tmo"),
        ),
        *(
            []
            if instrumented
            else [tasks.spawn(builder, kit, "client", use("bound"), use("peer"), use("dead"), use("tmo"))]
        ),
        tasks.spawn(builder, kit, "stopper", kit.lof("uv", "sig_term")),
        tasks.spawn(builder, kit, "stopper", kit.lof("uv", "sig_int")),
        builder.module_builder.return_to("main", io.ex("run", builder.tuple())),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    entry("mod", use("ll")),
                    entry("params", builder.tuple()),
                    entry("ty", use("main_fn_t")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(mode, builder, builder.use("platform"), use("ll")))
    return top
