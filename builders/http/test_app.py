"""http_test.atz / http_test_instrumented.atz: llvm apps checking http.atz with a server and a client in one process
(tests/http/http_test.py drives them over real sockets and against a Python peer server), awaiting the library's
coroutines as plain calls of their `call`. http_test.atz imports the library itself (http.atz) and has the server and
the client; http_test_instrumented.atz imports the instrumented build (http_instrumented.atz) for `connection_stats` and
has the server alone, with `/cost` (what the counting check of a slow sender reads). `main` reads `$PORT` (0, a free
port, without it), `$PEER_PORT` (a server to fetch from, 0 without it), `$DEAD_PORT`
(one nobody listens at) and `$HTTP_TIMEOUT_MS` (10000 without it; a value out of range is a message and exit status 1,
`Http.env_u64`), listens on 127.0.0.1 at the port, spawns the acceptor (which prints `listening on <port>`), the
client (http_test.atz) and a stopper per SIGTERM and SIGINT, then runs the executor and tears it down. Every text
printed or echoed is a byte vec built by the vec's operations: no formatting into scratch memory.

The server (`serve`, one task per connection, each request under the timeout) answers
`/reject` at once, 417 with `Connection: close`, without reading the request's body (what a server that will not take
a body a client expects to send does: the client's `Expect` gets this instead of `100 Continue`), then ends the
connection; otherwise it reads the request body up to 64 KiB and discards the rest (`body_discard`), then answers by
target: `/hello` is `hello\\n` with a `Content-Length`; `/echo` is a chunked body holding the request line (method
and target), each header as `name: value` on a line, then the request body; `/nobody` is 204; in
http_test_instrumented.atz `/cost` is 200 with no body and `x-cost: <parses> <scanned>`, what parsing has cost on the
connection so far (`connection_stats`); anything else 404 with a `Content-Length` body. A HEAD request gets the head
alone. A head or body framing the library refuses is answered by its error (uv/tasks.py's `Http.error_arm`: 505 for a
well-formed version other than 1.x, 400 for anything else malformed, 431 for a head over the buffer, 400 for a chunk
line or trailers over it, 501 for a transfer coding it does not decode) and the connection closes; any other error ends
the connection; the connection serves requests while the peer allows it (`connection_keep_alive`), then shuts down its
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
(vec_llvm_sys.atz's `data_key`: the one raw pointer here, what no borrow allows while the write holds the buffer; the
app is a declared sys importer for it), so the peer's 200 (every byte the pattern) means the rest went out of the
copy. Then the failures, each checked by its error kind: connecting
to the dead port, to an unresolvable name and to a name holding a NUL (`io`: the executor's refusal), a connection of
no buffer, writing a header value holding CRLF, statuses 99 and 1000, body ranges past their data and reading a body
into no room (`invalid`). It prints `client done <failed checks>`, `peer done <failed checks>` and `errors done
<failed checks>`.
"""

from ..collections import vec
from ..llvm.kit import Kit
from ..source_builder import entry
from ..root_mode import APP, platform_let, root_mode_finish
from ..uv import tasks
from . import http

FILE = "http_test.atz"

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
    "connection_mut",
    "type_Request",
    *[name for name in http.COROUTINES if name not in tasks.Http.LIB_NAMES],
    "connection_new",
    "connection_keep_alive",
    "text_equal",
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
    ("string_port_environment", "PORT"),
    ("string_peer_environment", "PEER_PORT"),
    ("string_dead_environment", "DEAD_PORT"),
    ("string_timeout_environment", "HTTP_TIMEOUT_MS"),
    ("string_port_bad", "PORT must be a number from 0 to %d\n" % PORT_MAX),
    ("string_peer_bad", "PEER_PORT must be a number from 0 to %d\n" % PORT_MAX),
    ("string_dead_bad", "DEAD_PORT must be a number from 0 to %d\n" % PORT_MAX),
    ("string_timeout_bad", "HTTP_TIMEOUT_MS must be a number from 1 to %d\n" % TIMEOUT_MAX_MS),
    ("string_errors_done", "errors done "),
    ("string_close_path", "/close"),
    ("string_no_space_path", "/nosp"),
    ("string_bad_digits_path", "/bad-digits"),
    ("string_low_status_path", "/low-status"),
    ("string_reason_unspaced_path", "/reason-unspaced"),
    ("string_sink_path", "/sink"),
    ("string_reject_path", "/reject"),
    ("string_early_path", "/early"),
    ("string_not_modified_path", "/notmod"),
    ("string_expect_path", "/expect"),
    ("string_transfer_encoding_gzip_chunked_path", "/te-gzip-chunked"),
    ("string_transfer_encoding_gzip_path", "/te-gzip"),
    ("string_expect", "expect"),
    ("string_100_continue", "100-continue"),
    ("string_sink_pending", "sink pending\n"),
    ("string_close_body", CLOSE_BODY),
    ("string_no_space_body", NO_SPACE_BODY),
    ("string_injected", INJECTED),
    ("string_invalid_host", INVALID_HOST),
    ("string_x_note", "x-note"),
    ("string_loopback", "127.0.0.1"),
    ("string_localhost", "localhost"),
    ("string_listen_failed", "listen failed: %s\n"),
    ("string_listening", "listening on "),
    ("string_client_done", "client done "),
    ("string_peer_done", "peer done "),
    ("string_client_error", "client error "),
    ("string_fail", "check failed "),
    ("string_get", "GET"),
    ("string_post", "POST"),
    ("string_head", "HEAD"),
    ("string_hello_path", "/hello"),
    ("string_echo_path", "/echo"),
    ("string_nobody_path", "/nobody"),
    ("string_cost_path", "/cost"),
    ("string_x_cost", "x-cost"),
    ("string_peer_path", PEER_PATH),
    ("string_hello", HELLO),
    ("string_not_found", NOT_FOUND),
    ("string_content_type", "content-type"),
    ("string_text_plain", "text/plain"),
    ("string_content_length", "content-length"),
    ("string_hello_length", str(len(HELLO))),
    ("string_not_found_length", str(len(NOT_FOUND))),
    ("string_sink_length", str(SINK_LENGTH)),
    ("string_zero", "0"),
    ("string_transfer_encoding", "transfer-encoding"),
    ("string_chunked", "chunked"),
    ("string_connection", "connection"),
    ("string_close", "close"),
    ("string_host", "host"),
    ("string_abc", "abc"),
    ("string_defgh", "defgh"),
    ("string_echo_expected", "POST /echo\nhost: localhost\ntransfer-encoding: chunked\nabcdefgh"),
]
ECHO_EXPECTED_LENGTH = len("POST /echo\nhost: localhost\ntransfer-encoding: chunked\nabcdefgh")
# the error kinds, numbered for the client's report
ERROR_KINDS = ["io", "malformed", "unsupported", "too_large", "invalid"]


def module(builder, mode=APP, instrumented=False):
    """http_test.atz, or with `instrumented` http_test_instrumented.atz (`FILE_INSTRUMENTED`)."""
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, kit, top)
    # the sink buffer's raw storage (the sink check alone reads vec's `data_key`)
    top.append(builder.let("vec_sys", builder.import_local("vec_sys", vec.FILE_SYS)))
    top.append(builder.let("vec_data_key", builder.field(builder.use("vec_sys"), "data_key")))
    top.append(builder.let("http", builder.import_local("http", http.FILE_INSTRUMENTED if instrumented else http.FILE)))
    top.append(
        builder.let(
            "http_library",
            builder.call(
                builder.field(builder.use("http"), "library"),
                builder.call(builder.field(builder.use("http"), "setup"), builder.tuple()),
            ),
        )
    )
    for name in LIB_NAMES + (["connection_stats"] if instrumented else []):
        top.append(builder.let(name, builder.field(builder.use("http_library"), name)))
    top.append(builder.let("type_stream", builder.field(builder.use("executor"), "stream")))
    top.append(builder.let("type_span", builder.field(builder.use("executor"), "span")))
    top.append(builder.let("main_function_type", kit.function_type([], "type_i32")))
    top.append(builder.let("type_loop", builder.field(builder.use("executor"), "loop")))
    top.append(
        builder.let("serve_function_type", kit.function_type(["type_loop", "connection", "type_u64"], "type_void"))
    )
    top.append(
        builder.let(
            "acceptor_function_type",
            kit.function_type(["type_loop", "type_stream", "type_i32", "type_u64"], "type_void"),
        )
    )
    top.append(
        builder.let(
            "client_function_type",
            kit.function_type(["type_loop", "type_i32", "type_u64", "type_u64", "type_u64"], "type_void"),
        )
    )
    top.append(builder.let("stopper_function_type", kit.function_type(["type_loop", "type_i32"], "type_void")))
    top.append(builder.let("event_type", builder.field(builder.use("executor"), "event")))
    top.append(
        builder.let(
            "sink_signal_function_type", kit.function_type(["type_loop", "event_type", "type_pointer_u8"], "type_void")
        )
    )
    for name, text in TEXTS:
        kit.text(top, name, text)
    kit.global_zeroed(top, "fails", "type_i32")
    # where the client is in a `/sink` write: 1 inside its `body_write`, else 0
    kit.global_zeroed(top, "sink_phase", "type_i32")

    use = builder.use
    let = builder.let
    io = tasks.Io(builder, kit, loop="loop")
    http_glue = tasks.Http(builder, kit, io)
    http_glue.texts(top, REASONS)
    http_glue.dependencies(top)

    def libc_call(name, *arguments):
        return kit.library_call("libc", name, *arguments)

    def u64(value):
        return kit.number(value, "type_u64")

    def usize(value):
        return kit.number(value, "type_usize")

    def i32(value):
        return kit.number(value, "type_i32")

    boolean = kit.boolean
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
        return io.executor_call("now", use("loop"))

    def fails():
        return kit.at(kit.global_pointer("fails"))

    def push_byte(destination, character):
        return http_glue.push(destination, kit.number(ord(character), "type_u8"))

    def say(name, number):
        """Statements: the text `name`, the decimal `number` (a u64) and a newline printed."""
        return [
            let("__say", text(name)),
            http_glue.push_u64(use("__say"), number),
            push_byte(use("__say"), "\n"),
            http_glue.print_("__say"),
        ]

    # check(loop, passed, number): the check `number` (a u64) of the client: a failure counts and is printed
    checked = tasks.awaited_coroutine(
        builder,
        kit,
        top,
        io,
        "check",
        ["passed", "number"],
        ["type_bool", "type_u64"],
        kit.if_(
            builder.not_(use("passed")),
            kit.set(fails(), kit.add(fails(), builder.number(1))),
            *say("string_fail", use("number")),
        ),
    )

    def check(condition, check_number):
        """The check `check_number` of the client (`check`, awaited)."""
        return checked(condition, u64(check_number))

    def raw_data(bytes_):
        """The raw storage of the byte vec `bytes_` (a `ptr(u8)`; vec_llvm_sys.atz's `data_key`)."""
        return kit.cast(builder.module_builder.field(bytes_, kit.lower_use("vec_data_key")), "type_pointer_u8")

    def header_at(resp, i):
        """The header `i` (usize) of `response`'s headers, in place."""
        return builder.call(builder.field(builder.field(use(resp), "headers"), "at"), i)

    # span_eq(left, right): whether the byte slices `left` and `right` hold the same bytes
    kit.dependency(
        top,
        "span_eq",
        ["left", "right"],
        ["type_span", "type_span"],
        "type_i1",
        let("length", kit.number(builder.field(use("left"), "len"), "type_usize")),
        kit.if_(
            kit.not_equal(use("length"), kit.number(builder.field(use("right"), "len"), "type_usize")),
            kit.return_(kit.boolean(False)),
        ),
        let("i", usize(0)),
        kit.loop(
            "compare",
            kit.if_(kit.greater_equal(use("i"), use("length")), kit.break_("compare")),
            kit.if_(
                kit.not_equal(
                    kit.call_method(use("left"), "at", use("i")), kit.call_method(use("right"), "at", use("i"))
                ),
                kit.return_(kit.boolean(False)),
            ),
            kit.set(use("i"), kit.add(use("i"), builder.number(1))),
        ),
        kit.return_(kit.boolean(True)),
    )

    def request(method, target, header_values):
        return builder.module_builder.as_(
            builder.record(
                entry("method", text(method)),
                entry("target", text(target)),
                entry("version", text("string_http11")),
                entry("headers", header_values),
            ),
            kit.lower_use("type_Request"),
        )

    # read_body(loop, connection, buffer, start, deadline): the body of `connection` read into `buffer` from `start`
    # (usize); the length read up to (a body past the buffer is read up to its end)
    body_read = tasks.awaited_coroutine(
        builder,
        kit,
        top,
        io,
        "read_body",
        ["connection", "buffer", "start", "deadline"],
        ["connection_mut", "bytes_mut", "type_usize", "type_u64"],
        builder.sequence(
            let("total", use("start")),
            kit.loop(
                "read_body",
                kit.if_(kit.greater_equal(use("total"), byte_length(use("buffer"))), kit.break_("read_body")),
                builder.match_of(
                    awaited("body_read", use("connection"), use("buffer"), use("total"), use("deadline")),
                    "__received",
                    None,
                    entry("some", kit.set(use("total"), kit.add(use("total"), use("__received")))),
                    entry("none", kit.break_("read_body")),
                ),
            ),
            builder.return_(use("total")),
        ),
        result="type_usize",
        throws="error",
    )

    def read_body(connection, buffer, total):
        """Statements: the body of `connection` read into `buffer` from `total` (usize, bound before), then its length
        (`read_body`, awaited)."""
        return [kit.set(use(total), body_read(use(connection), use(buffer), use(total), use("deadline")))]

    send = http_glue.send

    def body_text(connection, name):
        """The whole byte vec `bytes_<name>` (`texts_let`) written as body bytes on `connection`."""
        return awaited(
            "body_write", use(connection), text_bytes(name), usize(0), byte_length(text_bytes(name)), use("deadline")
        )

    def echo_line(*parts):
        """Statements: the echo buffer cleared, each of `parts` (a byte slice expression, or a one-character text)
        pushed onto it, then a newline, and the line written as body bytes."""
        return [
            kit.call_method(use("echo_buffer"), "clear"),
            *[
                (
                    push_byte(use("echo_buffer"), part)
                    if isinstance(part, str)
                    else kit.call_method(use("echo_buffer"), "extend", part)
                )
                for part in parts
            ],
            push_byte(use("echo_buffer"), "\n"),
            awaited(
                "body_write",
                use("connection"),
                use("echo_buffer"),
                usize(0),
                byte_length(use("echo_buffer")),
                use("deadline"),
            ),
        ]

    def target_is(name):
        return library_call("text_equal", builder.field(use("request"), "target"), text_bytes(name))

    def status_is(resp, status):
        return kit.equal(builder.field(use(resp), "status"), builder.number(status))

    # serve(connection, timeout): requests until the peer stops keeping the connection, each answered by its target.
    def part(base, *names):
        """The bytes of the byte vec at `names` under `base` (a place) as a byte slice."""
        return kit.call_method(builder.field(base, *names), "slice")

    echo = [
        *send(200, headers(("string_transfer_encoding", "string_chunked")), use("head_only")),
        kit.if_(
            builder.not_(use("head_only")),
            *echo_line(part(use("request"), "method"), " ", part(use("request"), "target")),
            let("line_index", usize(0)),
            kit.loop(
                "lines",
                kit.if_(
                    kit.greater_equal(
                        use("line_index"), builder.field(builder.field(use("request"), "headers"), "len")
                    ),
                    kit.break_("lines"),
                ),
                # the header's name and value read in place
                *echo_line(
                    part(header_at("request", use("line_index")), "name"),
                    ":",
                    " ",
                    part(header_at("request", use("line_index")), "value"),
                ),
                kit.set(use("line_index"), kit.add(use("line_index"), builder.number(1))),
            ),
            awaited("body_write", use("connection"), use("body"), usize(0), use("total"), use("deadline")),
        ),
    ]
    # /cost: what parsing has cost on the connection so far (the instrumented build's `connection_stats`), as
    # `x-cost: <parses> <scanned>`
    cost = (
        []
        if not instrumented
        else [
            let("stats", library_call("connection_stats", use("connection"))),
            let("cost_text", library_call("bytes_new", builder.tuple())),
            http_glue.push_u64(use("cost_text"), builder.field(use("stats"), "parses")),
            push_byte(use("cost_text"), " "),
            http_glue.push_u64(use("cost_text"), builder.field(use("stats"), "scanned")),
            let("cost_headers", library_call("headers_new", builder.tuple())),
            http_glue.push_header(use("cost_headers"), "string_content_length", text("string_zero")),
            http_glue.push_header(
                use("cost_headers"), "string_x_cost", builder.call_method_no_argument(use("cost_text"), "move")
            ),
            *send(200, builder.call_method_no_argument(use("cost_headers"), "move"), use("head_only")),
        ]
    )
    not_found = builder.sequence(
        *send(404, headers(("string_content_length", "string_not_found_length")), use("head_only")),
        kit.if_(builder.not_(use("head_only")), body_text("connection", "not_found")),
    )
    one_request = builder.sequence(
        let("request", awaited("request_read", use("connection"), use("deadline"))),
        # the final response before the body: what the peer's `Expect` gets instead of `100 Continue`, the connection
        # then done (its body never read: `drain` drops what arrives)
        kit.if_(
            target_is("reject_path"),
            *send(
                417,
                headers(("string_content_length", "string_zero"), ("string_connection", "string_close")),
                boolean(False),
            ),
            awaited("body_end", use("connection"), use("deadline")),
            kit.break_("requests"),
        ),
        let("total", usize(0)),
        *read_body("connection", "body", "total"),
        # what the buffer does not hold is dropped
        awaited("body_discard", use("connection"), use("deadline")),
        let("head_only", library_call("text_equal", builder.field(use("request"), "method"), text_bytes("head"))),
        kit.if_else(
            target_is("hello_path"),
            builder.sequence(
                *send(
                    200,
                    headers(
                        ("string_content_type", "string_text_plain"), ("string_content_length", "string_hello_length")
                    ),
                    use("head_only"),
                ),
                kit.if_(builder.not_(use("head_only")), body_text("connection", "hello")),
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
        awaited("body_end", use("connection"), use("deadline")),
        kit.if_(builder.not_(library_call("connection_keep_alive", use("connection"))), kit.break_("requests")),
    )

    def refused(status):
        """The statement answering a head the library refused `status` with no body and `Connection: close`, the
        connection done."""
        return builder.sequence(
            *http_glue.refused(
                *send(
                    status,
                    headers(("string_content_length", "string_zero"), ("string_connection", "string_close")),
                    boolean(False),
                )
            )
        )

    serve = builder.sequence(
        let("body", io.executor_call("buffer_new", usize(BODY_MAX))),
        let("echo_buffer", library_call("bytes_new", builder.tuple())),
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
            let("deadline", kit.add(now(), use("timeout"))),
            builder.module_builder.try_catch_finally(
                one_request, ("request_error", kit.lower_use("error"), http_glue.error_arm(refused)), None
            ),
        ),
        # the write side shut, then what the peer still sends read away until it closes
        let("deadline", kit.add(now(), use("timeout"))),
        builder.module_builder.try_catch_finally(
            builder.sequence(
                awaited("shutdown", use("connection"), use("deadline")),
                awaited("drain", use("connection"), use("deadline")),
            ),
            ("__ignored_error", kit.lower_use("error"), builder.sequence()),
            None,
        ),
    )
    tasks.coroutine(
        builder, kit, top, "serve", ["loop", "connection", "timeout"], "serve_function_type", serve, local=True
    )

    # acceptor(listener, port, tmo): `listening on <port>` printed, then a serving task per connection.
    acceptor = builder.sequence(
        let("line", text("string_listening")),
        http_glue.push_u64(use("line"), kit.numeric_cast(use("port"), "type_u64")),
        push_byte(use("line"), "\n"),
        http_glue.print_("line"),
        kit.loop(
            "connections",
            let("tcp_stream", io.executor_call("tcp_new", use("loop"))),
            let("status", io.accept(use("listener"), use("tcp_stream"))),
            kit.if_(
                kit.less(use("status"), builder.number(0)),
                io.await_operation(io.executor_call("sleep", use("loop"), u64(100))),
                kit.continue_("connections"),
            ),
            # (a connection over a capacity of zero is refused: this server's would be its own bug)
            builder.module_builder.try_catch_finally(
                tasks.spawn(
                    builder,
                    kit,
                    "serve",
                    use("loop"),
                    io.executor_call("loop_clone", use("loop")),
                    library_call(
                        "connection_new",
                        builder.call(builder.field(use("tcp_stream"), "move"), builder.tuple()),
                        usize(CAPACITY),
                    ),
                    use("timeout"),
                ),
                ("__fatal_error", kit.lower_use("error"), kit.trap()),
                None,
            ),
        ),
    )
    tasks.coroutine(
        builder,
        kit,
        top,
        "acceptor",
        ["loop", "listener", "port", "timeout"],
        "acceptor_function_type",
        acceptor,
        local=True,
    )

    # client(port, peer, timeout): the checks over one connection to the server, then one to the peer.
    def header_is(resp, name, value, check_number):
        """The check `check_number`: `response` has the header `bytes_<name>` saying `bytes_<value>`."""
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
        """The check `check_number`: `response` has the header at `index` (an option of a usize, `header_index`) and its
        value is the decimal `number` (None: no number)."""
        return check(
            builder.match_of(
                index,
                "__header_index",
                None,
                entry(
                    "some",
                    builder.match_of(
                        library_call("header_value_u64", builder.field(use(resp), "headers"), use("__header_index")),
                        "__number",
                        None,
                        entry(
                            "some",
                            boolean(False) if number is None else kit.equal(use("__number"), builder.number(number)),
                        ),
                        entry("none", boolean(number is None)),
                    ),
                ),
                entry("none", boolean(False)),
            ),
            check_number,
        )

    def header_index(resp, name):
        """The index (an option of a usize) of `response`'s header `bytes_<name>`."""
        return library_call("header_find", builder.field(use(resp), "headers"), text_bytes(name))

    def headers_count_is(resp, count, check_number):
        """The check `check_number`: `response` holds `count` headers (the headers alone: no terminator line)."""
        return check(
            kit.equal(builder.field(builder.field(use(resp), "headers"), "len"), builder.number(count)), check_number
        )

    def port16(name):
        """The port `name` (the bound port, an i32, or one from the environment, a u64) as a u16."""
        return kit.wrap(use(name), "type_u16")

    def body_is(name, length, check_number):
        """The check `check_number`: the body read (`total` bytes in `read_buffer`) is the text `name` of `length`
        bytes."""
        return check(
            kit.call(
                "span_eq",
                kit.call_method(
                    kit.call_method(use("read_buffer"), "slice"), "sub", builder.tuple(usize(0), use("total"))
                ),
                io.span(kit.c_string(name), usize(length)),
            ),
            check_number,
        )

    def exchange(request, head_only, *checks):
        """A block: `request` sent on `remote` (no body), the response read as `response`, its body into `read_buffer`
        as `total`, then `checks`."""
        return builder.sequence(
            let("__request", request),
            awaited("request_write", use("remote"), use("__request"), use("deadline")),
            awaited("body_end", use("remote"), use("deadline")),
            let("response", awaited("response_read", use("remote"), head_only, use("deadline"))),
            let("total", usize(0)),
            *read_body("remote", "read_buffer", "total"),
            *checks,
        )

    def connected(host):
        """A new connection to the peer at `bytes_<host>`."""
        return let(
            "remote",
            awaited("connect", use("loop"), text_bytes(host), port16("peer"), usize(CAPACITY), use("deadline")),
        )

    # error_kind(caught): the number of the error `caught`'s kind (`ERROR_KINDS`)
    kit.dependency(
        top,
        "error_kind",
        ["caught"],
        ["error"],
        "type_i32",
        kit.return_(
            builder.match_of(
                use("caught"), "__pl", None, *[entry(kind, i32(ordinal)) for ordinal, kind in enumerate(ERROR_KINDS)]
            )
        ),
    )

    def kind_of():
        """The number of the error `caught`'s kind (`error_kind`: the error moved into it)."""
        return kit.call("error_kind", use("caught"))

    def expect_error(kind, check_number, *statements):
        """The check `check_number`: `statements` fail with an error of `kind`."""
        return builder.sequence(
            let("__received", i32(-1)),
            builder.module_builder.try_catch_finally(
                builder.sequence(*statements),
                ("caught", kit.lower_use("error"), kit.set(use("__received"), kind_of())),
                None,
            ),
            check(kit.equal(use("__received"), builder.number(ERROR_KINDS.index(kind))), check_number),
        )

    client_checks = [
        let(
            "remote",
            awaited("connect", use("loop"), text_bytes("localhost"), port16("port"), usize(CAPACITY), use("deadline")),
        ),
        # GET /hello
        exchange(
            request("string_get", "string_hello_path", headers(("string_host", "string_localhost"))),
            boolean(False),
            check(status_is("response", 200), 1),
            header_is("response", "content_length", "hello_length", 2),
            body_is("string_hello", len(HELLO), 3),
            check(library_call("connection_keep_alive", use("remote")), 4),
            # a header value that is no number: `none`; the two headers alone in the head
            header_number_is("response", header_index("response", "content_type"), None, 13),
            headers_count_is("response", 2, 14),
            header_number_is("response", header_index("response", "content_length"), len(HELLO), 15),
        ),
        # POST /echo, chunked
        let(
            "__request_2",
            request(
                "string_post",
                "string_echo_path",
                headers(("string_host", "string_localhost"), ("string_transfer_encoding", "string_chunked")),
            ),
        ),
        awaited("request_write", use("remote"), use("__request_2"), use("deadline")),
        body_text("remote", "abc"),
        body_text("remote", "defgh"),
        awaited("body_end", use("remote"), use("deadline")),
        let("response_2", awaited("response_read", use("remote"), boolean(False), use("deadline"))),
        let("total", usize(0)),
        *read_body("remote", "read_buffer", "total"),
        check(status_is("response_2", 200), 5),
        header_is("response_2", "transfer_encoding", "chunked", 6),
        body_is("string_echo_expected", ECHO_EXPECTED_LENGTH, 7),
        # GET /nobody
        exchange(
            request("string_get", "string_nobody_path", headers(("string_host", "string_localhost"))),
            boolean(False),
            check(status_is("response", 204), 8),
            check(kit.equal(use("total"), builder.number(0)), 9),
        ),
        # HEAD /hello
        exchange(
            request("string_head", "string_hello_path", headers(("string_host", "string_localhost"))),
            boolean(True),
            check(status_is("response", 200), 10),
            header_is("response", "content_length", "hello_length", 11),
            check(kit.equal(use("total"), builder.number(0)), 12),
        ),
    ]

    def sink_fill(value):
        """Statements: every byte i of the sink buffer set to `value(i)` (a usize to a u8)."""
        return [
            let("sink_index", usize(0)),
            kit.loop(
                "sink_fill",
                kit.if_(kit.greater_equal(use("sink_index"), builder.number(SINK_LENGTH)), kit.break_("sink_fill")),
                kit.set(kit.at(use("sink_buffer_pointer"), use("sink_index")), value(use("sink_index"))),
                kit.set(use("sink_index"), kit.add(use("sink_index"), builder.number(1))),
            ),
        ]

    def sink(check_number, *length_header):
        """The check `check_number`: the whole sink buffer (byte i is i % 251) written to the peer's `/sink` in one
        `body_write`, chunked or with `length_header` (the header pair declaring its length), the peer answering 200
        when every byte arrived. The peer reads nothing until `sink_signal` prints `sink pending` (the event `sev`
        set just before the write wakes it, and it runs once the write suspends): the socket cannot take the body at
        once, so the write suspends with the rest copied, and `sink_signal` overwrites the buffer before the peer
        reads: the peer sees the pattern only if what the socket did not take was sent from the copy."""
        framing = length_header if length_header else [("string_transfer_encoding", "string_chunked")]
        return builder.sequence(
            *sink_fill(lambda i: kit.wrap(kit.remainder(i, builder.number(251)), "type_u8")),
            kit.set(use("deadline"), kit.add(now(), use("timeout"))),
            connected("loopback"),
            let(
                "__sink_request",
                request("string_post", "string_sink_path", headers(("string_host", "string_localhost"), *framing)),
            ),
            awaited("request_write", use("remote"), use("__sink_request"), use("deadline")),
            io.executor_call("event_set", use("sink_event")),
            kit.set(kit.at(kit.global_pointer("sink_phase")), i32(1)),
            awaited("body_write", use("remote"), use("sink_buffer"), usize(0), usize(SINK_LENGTH), use("deadline")),
            kit.set(kit.at(kit.global_pointer("sink_phase")), i32(0)),
            awaited("body_end", use("remote"), use("deadline")),
            let("__sink_response", awaited("response_read", use("remote"), boolean(False), use("deadline"))),
            awaited("body_discard", use("remote"), use("deadline")),
            check(status_is("__sink_response", 200), check_number),
        )

    peer_checks = [
        connected("loopback"),
        exchange(
            request("string_get", "string_peer_path", headers(("string_host", "string_localhost"))),
            boolean(False),
            check(status_is("response", 200), 21),
            check(kit.equal(use("total"), builder.number(PEER_LENGTH)), 22),
            header_number_is("response", header_index("response", "content_length"), PEER_LENGTH, 23),
            # the file's bytes: byte i is i % 251
            let("ok", boolean(True)),
            let("byte_index", usize(0)),
            kit.loop(
                "bytes",
                kit.if_(kit.greater_equal(use("byte_index"), use("total")), kit.break_("bytes")),
                kit.if_(
                    kit.not_equal(
                        byte_at(use("read_buffer"), use("byte_index")),
                        kit.wrap(kit.remainder(use("byte_index"), builder.number(251)), "type_u8"),
                    ),
                    kit.set(use("ok"), boolean(False)),
                ),
                kit.set(use("byte_index"), kit.add(use("byte_index"), builder.number(1))),
            ),
            check(use("ok"), 24),
        ),
        # a body running until the peer closes: the connection is not kept
        builder.sequence(
            connected("loopback"),
            exchange(
                request("string_get", "string_close_path", headers(("string_host", "string_localhost"))),
                boolean(False),
                check(status_is("response", 200), 25),
                body_is("string_close_body", len(CLOSE_BODY), 26),
                check(builder.not_(library_call("connection_keep_alive", use("remote"))), 27),
            ),
        ),
        # a status line with no space before its empty reason
        builder.sequence(
            connected("loopback"),
            exchange(
                request("string_get", "string_no_space_path", headers(("string_host", "string_localhost"))),
                boolean(False),
                check(status_is("response", 200), 28),
                check(kit.equal(builder.field(builder.field(use("response"), "reason"), "len"), builder.number(0)), 29),
                body_is("string_no_space_body", len(NO_SPACE_BODY), 30),
            ),
        ),
        # status lines the codec refuses: a status with a letter, one below 100, a reason not after a space
        *[
            builder.sequence(
                connected("loopback"),
                expect_error(
                    "malformed",
                    check_number,
                    exchange(request("string_get", path, headers(("string_host", "string_localhost"))), boolean(False)),
                ),
            )
            for check_number, path in [
                (31, "string_bad_digits_path"),
                (32, "string_low_status_path"),
                (33, "string_reason_unspaced_path"),
            ]
        ],
        # an interim response (102) read bodiless, then the final one
        builder.sequence(
            connected("loopback"),
            exchange(
                request("string_get", "string_early_path", headers(("string_host", "string_localhost"))),
                boolean(False),
                check(status_is("response", 102), 61),
                check(kit.equal(use("total"), builder.number(0)), 62),
            ),
            let("response_final", awaited("response_read", use("remote"), boolean(False), use("deadline"))),
            let("total", usize(0)),
            *read_body("remote", "read_buffer", "total"),
            check(status_is("response_final", 200), 63),
            body_is("string_no_space_body", len(NO_SPACE_BODY), 64),
        ),
        # a 304 declaring a length has no body, and keeps the connection
        builder.sequence(
            connected("loopback"),
            exchange(
                request("string_get", "string_not_modified_path", headers(("string_host", "string_localhost"))),
                boolean(False),
                check(status_is("response", 304), 65),
                check(kit.equal(use("total"), builder.number(0)), 66),
                check(library_call("connection_keep_alive", use("remote")), 67),
            ),
        ),
        # Expect: 100-continue: the 100 read before the body is written, then the final response
        builder.sequence(
            connected("loopback"),
            let(
                "__expect_request",
                request(
                    "string_post",
                    "string_expect_path",
                    headers(
                        ("string_host", "string_localhost"),
                        ("string_expect", "string_100_continue"),
                        ("string_transfer_encoding", "string_chunked"),
                    ),
                ),
            ),
            awaited("request_write", use("remote"), use("__expect_request"), use("deadline")),
            let("response_100", awaited("response_read", use("remote"), boolean(False), use("deadline"))),
            check(status_is("response_100", 100), 68),
            body_text("remote", "abc"),
            awaited("body_end", use("remote"), use("deadline")),
            let("response_after", awaited("response_read", use("remote"), boolean(False), use("deadline"))),
            let("total", usize(0)),
            *read_body("remote", "read_buffer", "total"),
            check(status_is("response_after", 200), 69),
            check(kit.equal(use("total"), builder.number(0)), 70),
        ),
        # codings before a final `chunked` are the application's: the body is the chunked payload, undecoded
        builder.sequence(
            connected("loopback"),
            exchange(
                request(
                    "string_get",
                    "string_transfer_encoding_gzip_chunked_path",
                    headers(("string_host", "string_localhost")),
                ),
                boolean(False),
                check(status_is("response", 200), 71),
                body_is("string_abc", 3, 72),
                check(library_call("connection_keep_alive", use("remote")), 73),
            ),
        ),
        # a Transfer-Encoding without a final `chunked`: the body runs until the peer closes
        builder.sequence(
            connected("loopback"),
            exchange(
                request(
                    "string_get", "string_transfer_encoding_gzip_path", headers(("string_host", "string_localhost"))
                ),
                boolean(False),
                check(status_is("response", 200), 74),
                body_is("string_abc", 3, 75),
                check(builder.not_(library_call("connection_keep_alive", use("remote"))), 76),
            ),
        ),
        # a body past what the socket takes at once (the gather write copies the rest), chunked and by length; the
        # buffer's raw storage: what `sink_signal` overwrites under the suspended write, and the client fills
        let("sink_buffer", io.executor_call("buffer_new", usize(SINK_LENGTH))),
        let("sink_buffer_pointer", raw_data(use("sink_buffer"))),
        let("sink_event", io.executor_call("event_new", builder.tuple())),
        tasks.spawn(
            builder,
            kit,
            "sink_signal",
            use("loop"),
            io.executor_call("loop_clone", use("loop")),
            io.executor_call("event_clone", use("sink_event")),
            use("sink_buffer_pointer"),
        ),
        sink(34),
        sink(35, ("string_content_length", "string_sink_length")),
    ]

    error_checks = [
        # nobody listens at the dead port
        expect_error(
            "io",
            41,
            let(
                "remote",
                awaited(
                    "connect", use("loop"), text_bytes("loopback"), port16("dead"), usize(CAPACITY), use("deadline")
                ),
            ),
        ),
        # a name that never resolves (RFC 6761 `.invalid`)
        expect_error(
            "io",
            42,
            let(
                "remote",
                awaited(
                    "connect", use("loop"), text_bytes("invalid_host"), port16("port"), usize(CAPACITY), use("deadline")
                ),
            ),
        ),
        # a name holding a NUL is refused by the executor (`uv.e_inval`), not cut short
        builder.sequence(
            let("host_with_nul", text("string_localhost")),
            builder.call(builder.field(use("host_with_nul"), "push"), kit.number(0, "type_u8")),
            expect_error(
                "io",
                51,
                let(
                    "remote",
                    awaited(
                        "connect", use("loop"), use("host_with_nul"), port16("port"), usize(CAPACITY), use("deadline")
                    ),
                ),
            ),
        ),
        # a connection of no buffer could hold no head
        expect_error(
            "invalid",
            52,
            let(
                "__connection_zero", library_call("connection_new", io.executor_call("tcp_new", use("loop")), usize(0))
            ),
        ),
        builder.sequence(
            let(
                "remote",
                awaited(
                    "connect", use("loop"), text_bytes("loopback"), port16("port"), usize(CAPACITY), use("deadline")
                ),
            ),
            # a header value holding CRLF is never written
            expect_error(
                "invalid",
                43,
                let(
                    "__request",
                    request(
                        "string_get",
                        "string_hello_path",
                        headers(("string_host", "string_localhost"), ("string_x_note", "string_injected")),
                    ),
                ),
                awaited("request_write", use("remote"), use("__request"), use("deadline")),
            ),
            # a body read into no room is refused, not an empty read
            expect_error(
                "invalid", 44, awaited("body_read", use("remote"), use("read_buffer"), usize(BODY_MAX), use("deadline"))
            ),
            # statuses outside 100..999 are never written
            *[
                expect_error(
                    "invalid",
                    check_number,
                    let("__response", response(status, headers(("string_content_length", "string_zero")))),
                    awaited("response_write", use("remote"), use("__response"), boolean(False), use("deadline")),
                )
                for check_number, status in [(47, 99), (48, 1000)]
            ],
            # body ranges past the data are refused
            let(
                "__request",
                request(
                    "string_post",
                    "string_echo_path",
                    headers(("string_host", "string_localhost"), ("string_transfer_encoding", "string_chunked")),
                ),
            ),
            awaited("request_write", use("remote"), use("__request"), use("deadline")),
            expect_error(
                "invalid",
                49,
                awaited("body_write", use("remote"), text_bytes("abc"), usize(1), usize(3), use("deadline")),
            ),
            expect_error(
                "invalid",
                50,
                awaited("body_write", use("remote"), text_bytes("abc"), usize(4), usize(0), use("deadline")),
            ),
            awaited("body_end", use("remote"), use("deadline")),
        ),
    ]

    def guarded(statements, done_text, error_check):
        """A block: `statements` under the client's error handler (an error is the failed check `error_check`, printed
        with its kind), then `done_text` with the failed count."""
        return builder.sequence(
            let("deadline", kit.add(now(), use("timeout"))),
            builder.module_builder.try_catch_finally(
                builder.sequence(*statements),
                (
                    "caught",
                    kit.lower_use("error"),
                    builder.sequence(
                        *say("string_client_error", kit.numeric_cast(kind_of(), "type_u64")),
                        check(boolean(False), error_check),
                    ),
                ),
                None,
            ),
            *say(done_text, kit.numeric_cast(fails(), "type_u64")),
            kit.set(fails(), i32(0)),
        )

    # each of the two `/sink` writes: once the client is suspended inside its `body_write` (check 36 when not), the
    # buffer overwritten (zeros) through its data pointer, then `sink pending` printed: the peer reads from then on
    sink_signal = builder.sequence(
        let("sink_count", i32(0)),
        kit.loop(
            "sinks",
            kit.if_(kit.greater_equal(use("sink_count"), builder.number(2)), kit.break_("sinks")),
            check(kit.equal(io.event_wait(use("event")), builder.number(0)), 37),
            check(kit.equal(kit.at(kit.global_pointer("sink_phase")), builder.number(1)), 36),
            *sink_fill(lambda i: kit.number(0, "type_u8")),
            io.print_("string_sink_pending"),
            kit.set(use("sink_count"), kit.add(use("sink_count"), builder.number(1))),
        ),
    )
    tasks.coroutine(
        builder,
        kit,
        top,
        "sink_signal",
        ["loop", "event", "sink_buffer_pointer"],
        "sink_signal_function_type",
        sink_signal,
        local=True,
    )

    client = builder.sequence(
        let("read_buffer", io.executor_call("buffer_new", usize(BODY_MAX))),
        *texts_let(
            "localhost",
            "loopback",
            "invalid_host",
            "content_type",
            "content_length",
            "hello_length",
            "transfer_encoding",
            "chunked",
            "abc",
            "defgh",
        ),
        guarded(client_checks, "string_client_done", 0),
        kit.if_(kit.greater(use("peer"), builder.number(0)), guarded(peer_checks, "string_peer_done", 20)),
        guarded(error_checks, "string_errors_done", 40),
    )
    tasks.coroutine(
        builder,
        kit,
        top,
        "client",
        ["loop", "port", "peer", "dead", "timeout"],
        "client_function_type",
        client,
        local=True,
    )

    stopper = builder.sequence(
        io.await_operation(io.executor_call("signal", use("loop"), use("signal_number"))),
        io.executor_call("stop", use("loop")),
    )
    tasks.coroutine(
        builder, kit, top, "stopper", ["loop", "signal_number"], "stopper_function_type", stopper, local=True
    )

    def first_loop_clone():
        return io.executor_call("loop_clone", use("first_loop"))

    body = tasks.main_body(
        builder,
        kit,
        http_glue.sigpipe_ignored(),
        *http_glue.environment_u64("port", 0, 0, PORT_MAX, "string_port_bad"),
        *http_glue.environment_u64("peer", 0, 0, PORT_MAX, "string_peer_bad"),
        *http_glue.environment_u64("dead", 0, 0, PORT_MAX, "string_dead_bad"),
        *http_glue.environment_u64("timeout", DEFAULT_TIMEOUT_MS, 1, TIMEOUT_MAX_MS, "string_timeout_bad"),
        let("group", io.executor_call("group", i32(1))),
        let("first_loop", io.executor_call("loop_at", use("group"), i32(0))),
        let("listener", io.executor_call("tcp_new", use("first_loop"))),
        let("loopback", text("string_loopback")),
        let(
            "listen_status",
            io.executor_call(
                "tcp_listen", use("listener"), use("loopback"), kit.wrap(use("port"), "type_u16"), i32(BACKLOG)
            ),
        ),
        kit.if_(
            kit.less(use("listen_status"), builder.number(0)),
            libc_call(
                "printf",
                kit.c_string("string_listen_failed"),
                kit.library_call("uv", "uv_strerror", use("listen_status")),
            ),
            builder.module_builder.return_to("main", i32(1)),
        ),
        let("bound", io.executor_call("tcp_port", use("listener"))),
        tasks.spawn(
            builder,
            kit,
            "acceptor",
            use("first_loop"),
            first_loop_clone(),
            builder.call(builder.field(use("listener"), "move"), builder.tuple()),
            use("bound"),
            use("timeout"),
        ),
        *(
            []
            if instrumented
            else [
                tasks.spawn(
                    builder,
                    kit,
                    "client",
                    use("first_loop"),
                    first_loop_clone(),
                    use("bound"),
                    use("peer"),
                    use("dead"),
                    use("timeout"),
                )
            ]
        ),
        tasks.spawn(builder, kit, "stopper", use("first_loop"), first_loop_clone(), kit.lower_field("uv", "sig_term")),
        tasks.spawn(builder, kit, "stopper", use("first_loop"), first_loop_clone(), kit.lower_field("uv", "sig_int")),
        builder.module_builder.return_to("main", io.executor_call("run", use("group"))),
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
