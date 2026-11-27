"""http_static_uv.atz: a static file web server (HTTP/1.1, over http.atz) on executor_uv.atz that also prints the time
(UTC, `HH:MM:SS UTC`) to stdout every second.

`main` ignores SIGPIPE (a peer closing early is a failed write, not a signal), reads `$PORT` (8080 without it; a value
that is not a number from 1 to 65535 is a message on stdout and exit status 1) and `$HTTP_TIMEOUT_MS` (10000 without
it; 1 to 86400000 the same way), listens on 0.0.0.0 at the port (the executor's `tcp_listen` takes an IPv4 address,
so the server is IPv4-only), spawns `ticker`, `acceptor` (checked spawns: `executor.task`; the listener moves into the
acceptor) and a `stopper` per SIGTERM and SIGINT (either stops the executor: every task is destroyed, closing what it
holds, and the process exits 0), then runs the executor; every task prints through the executor's stdout. `acceptor`
resolves the working directory (the root: the executor's `fs_realpath` of `.`, an owned byte vec; a failure prints a
message, stops the executor and the process exits 1), prints `listening on <port>` and accepts each connection into a
fresh owned stream it wraps in a library connection (`connection_new`, a head buffer of 8 KiB) and moves into a new
`handler` task with its own copy of the root (an accept error is printed and retried after 100 ms).

A handler serves requests on its connection until the peer stops keeping it (`connection_keep_alive`: HTTP/1.1 without
`Connection: close`, HTTP/1.0 with `keep-alive`), pipelined requests included. The timeout (`$HTTP_TIMEOUT_MS`) is an
idle timeout: the request's head and body are read under one deadline set when the request starts, and each write of
a body chunk under its own, set when it starts, so a slow download that keeps taking bytes is not cut while a peer
that stops reading is dropped. The head is read by the library (`request_read`: the `Host` rule, `Expect:
100-continue` and the body framing are its), the request body, if any, is read away (`body_discard`: this server
takes no body), then the request is answered. `GET` and `HEAD` are served (a `HEAD` response is the head alone, with
the length it would have had); any other method is 405 with `Allow: GET, HEAD`, the connection kept. The target's
query is dropped and the path percent-decoded; an absolute-form target (`http://authority/path`, the scheme
case-insensitive; RFC 9112 3.2.2) is its path (the authority alone is `/`); a target not starting with `/` after
that, an escape that is not two hex digits, a control character in the path, decoded or not, is 400; a `..`
component, anywhere, is 403. The path is served relative to the root: `index.html` for a path ending in `/`, a 301 to
`<path>/` for a directory (the path percent-encoded again in the `Location`), 404 for anything missing or not a
regular file, 503 when the process is out of descriptors, 403 for a file whose resolved path (`/proc/self/fd/<fd>`
through `fs_realpath`, symbolic links followed) leaves the root. A file is sent with `Content-Length` and a
`Content-Type` from its extension, in 64 KiB chunks, each read while the previous one is written. Every response
carries a `Date` (IMF-fixdate, RFC 9110 5.6.7, from `uv_gettimeofday`: the civil date by days since the epoch) and
`Connection: close` when the connection is not kept (HTTP/1.0 without `keep-alive`, a `Connection: close`), and the
error statuses have a `text/plain` body naming them. A head the library refuses is answered and the connection
closed: a well-formed request version other than 1.x (`HTTP/2.0`) 505, anything else malformed (a request line or
header the codec refuses, a missing or invalid `Host` in HTTP/1.1, conflicting framing) 400, a head over 8 KiB 431 (a
chunk line or trailers over the buffer 400), a transfer coding the library does not decode 501; a failed read or
write (the deadline among them) ends the connection unanswered. Once the connection is done, its write side shuts and
what the peer still sends is read away until it closes (`drain`), so unread bytes never reset the connection before
the peer has the response.

Deliberately not here: `Range`, `ETag`/conditional requests (`If-*`), directory listings, the `https` scheme in an
absolute-form target (400: this server has no TLS) and TLS. The connection, the files and the buffers are owned
(executor_uv.atz, http.atz): they close when the handler's bindings drop, whichever way it leaves. The texts the
server builds (the `Date`, a `Content-Length`, the time lines, the messages) are byte vecs filled by the vec's own
operations (uv/tasks.py's `Http`): no formatting into scratch memory, no raw pointer.
"""

from ..core import values
from ..llvm.kit import Kit
from ..source_builder import entry
from ..root_mode import APP, platform_let, root_mode_finish
from ..http import http
from . import tasks

FILE = "http_static_uv.atz"

DEFAULT_PORT = 8080
PORT_MAX = 65535
DEFAULT_TIMEOUT_MS = 10000
# a day: the longest idle timeout
TIMEOUT_MAX_MS = 86400000
PATH_MAX = 4096
BACKLOG = 128
TICK_MS = 1000
# the connection's head buffer: a longer head is 431
CAPACITY = 8192
CHUNK = 65536
ACCEPT_RETRY_MS = 100
SECONDS_PER_DAY = 86400
# the civil date from days since 1970-01-01 (Howard Hinnant's algorithm): days are counted from 0000-03-01, an era is
# 400 years of 146097 days, and the day of the year of such a year starts in March, so a leap day is its last
DAYS_TO_UNIX_EPOCH = 719468
DAYS_PER_ERA = 146097
# 1970-01-01 was a Thursday (day 4 of a week starting Sunday)
EPOCH_WEEKDAY = 4
WEEKDAYS = "SunMonTueWedThuFriSat"
MONTHS = "JanFebMarAprMayJunJulAugSepOctNovDec"
# the scheme of an absolute-form target this server takes, case-insensitively
SCHEME = "http://"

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
    403: "Forbidden",
    404: "Not Found",
    405: "Method Not Allowed",
    503: "Service Unavailable",
    **tasks.REFUSALS,
}
# the statuses answered with a `text/plain` body naming them
ERRORS = [400, 403, 404, 405, 431, 501, 503, 505]
# the fields of the library the app binds under the same names (the glue's, then its own)
LIB_NAMES = tasks.Http.LIB_NAMES + [
    "headers_mut",
    "connection_new",
    "connection_keep_alive",
    "text_equal",
    "request_read",
    "body_discard",
    "shutdown",
    "drain",
]


def module(builder, mode=APP):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, kit, top)
    top.append(builder.let("values", builder.import_local("values", values.FILE)))
    top.append(builder.let("option", builder.import_local("option", "option_llvm.atz")))
    top.append(builder.let("http", builder.import_local("http", http.FILE)))
    top.append(
        builder.let(
            "http_library",
            builder.call(
                builder.field(builder.use("http"), "library"),
                builder.call(builder.field(builder.use("http"), "setup"), builder.tuple()),
            ),
        )
    )
    for name in LIB_NAMES:
        top.append(builder.let(name, builder.field(builder.use("http_library"), name)))
    # a hex digit's value, when the byte is one
    top.append(
        builder.let("option_u8", builder.call(builder.field(builder.use("option"), "type"), builder.use("type_u8")))
    )
    top.append(builder.let("type_option_u8", builder.field(builder.use("option_u8"), "type")))
    top.append(builder.let("type_timeval64", builder.field(builder.use("uv"), "timeval64")))
    top.append(builder.let("type_pointer_timeval64", builder.field(builder.use("uv"), "pointer_timeval64")))
    top.append(builder.let("main_function_type", kit.function_type([], "type_i32")))
    top.append(builder.let("type_stream", builder.field(builder.use("executor"), "stream")))
    top.append(builder.let("type_loop", builder.field(builder.use("executor"), "loop")))
    top.append(builder.let("ticker_function_type", kit.function_type(["type_loop", "type_u64"], "type_void")))
    top.append(
        builder.let(
            "acceptor_function_type",
            kit.function_type(["type_loop", "type_stream", "type_u64", "type_u64"], "type_void"),
        )
    )
    top.append(
        builder.let(
            "handler_function_type", kit.function_type(["type_loop", "connection", "bytes", "type_u64"], "type_void")
        )
    )
    top.append(builder.let("stopper_function_type", kit.function_type(["type_loop", "type_i32"], "type_void")))
    # what the process exits with when a task stops the executor over a failure (the root unresolved)
    kit.global_zeroed(top, "exit_status", "type_i32")
    texts = [
        ("string_port_environment", "PORT"),
        ("string_timeout_environment", "HTTP_TIMEOUT_MS"),
        ("string_port_bad", "PORT must be a number from 1 to %d\n" % PORT_MAX),
        ("string_timeout_bad", "HTTP_TIMEOUT_MS must be a number from 1 to %d\n" % TIMEOUT_MAX_MS),
        ("string_dot", "."),
        ("string_root_failed", "cannot resolve the working directory\n"),
        ("string_proc_fd", "/proc/self/fd/"),
        ("string_any", "0.0.0.0"),
        ("string_listen_failed", "listen failed: %s\n"),
        ("string_accept_failed", "accept failed: "),
        ("string_listening", "listening on "),
        ("string_utc", " UTC\n"),
        ("string_gmt", " GMT"),
        ("string_weekdays", WEEKDAYS),
        ("string_months", MONTHS),
        ("string_get", "GET"),
        ("string_head", "HEAD"),
        ("string_index", "index.html"),
        ("string_content_type", "content-type"),
        ("string_content_length", "content-length"),
        ("string_connection", "connection"),
        ("string_close", "close"),
        ("string_location", "location"),
        ("string_allow", "allow"),
        ("string_allowed", "GET, HEAD"),
        ("string_date", "date"),
        ("string_zero", "0"),
        ("string_text_plain", "text/plain; charset=utf-8"),
        ("string_content_type_default", CONTENT_TYPE_DEFAULT),
    ]
    for i, (extension, media_type) in enumerate(CONTENT_TYPES):
        texts.append(("string_extension_%d" % i, extension))
        texts.append(("string_content_type_%d" % i, media_type))
    for code in ERRORS:
        body = "%d %s\n" % (code, REASONS[code])
        texts.append(("string_error_%d" % code, body))
        texts.append(("string_error_length_%d" % code, str(len(body))))
    for name, text_ in texts:
        kit.text(top, name, text_)

    use = builder.use
    let = builder.let
    io = tasks.Io(builder, kit)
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

    def u8(value):
        return kit.number(value, "type_u8")

    def now():
        return io.executor_call("now", use("loop"))

    library_call = http_glue.library_call
    awaited = http_glue.awaited
    byte_length = http_glue.byte_length
    byte_at = http_glue.byte_at
    push = http_glue.push
    text = http_glue.text
    text_bytes = http_glue.text_bytes
    push_header = http_glue.push_header

    def push_byte(destination, character):
        return push(destination, u8(ord(character)))

    def text_span(name):
        """The text dependency `name`'s bytes as a byte slice."""
        return io.span(kit.c_string(name), usize(len(dict(texts)[name])))

    def digit(value):
        """The hex digit (a u8) for the value `value` (a u8 below 16)."""
        return kit.if_else(
            kit.less(value, builder.number(10)), kit.add(value, u8(ord("0"))), kit.add(value, u8(ord("A") - 10))
        )

    def is_between(character, low, high):
        return kit.and_(
            kit.greater_equal(character, builder.number(ord(low))), kit.less_equal(character, builder.number(ord(high)))
        )

    def control(byte):
        """Whether the byte (a u8) is a control character (NUL included), which no path holds."""
        return kit.or_(kit.less(byte, builder.number(32)), kit.equal(byte, builder.number(127)))

    def ascii_lowercase(byte):
        """The byte `byte` (u8) with an ASCII capital made small."""
        return kit.if_else(is_between(byte, "A", "Z"), kit.add(byte, u8(32)), byte)

    def increment(name, by=1):
        return kit.set(use(name), kit.add(use(name), builder.number(by)))

    # hex_value(character): the value of a hex digit, `none` for anything else.
    def digit_range(low, high, base):
        return kit.if_(
            is_between(use("character"), low, high),
            kit.return_(kit.some("option_u8", kit.subtract(use("character"), u8(ord(low) - base)))),
        )

    kit.dependency(
        top,
        "hex_value",
        ["character"],
        ["type_u8"],
        "type_option_u8",
        digit_range("0", "9", 0),
        digit_range("a", "f", 10),
        digit_range("A", "F", 10),
        kit.return_(kit.none("option_u8")),
    )

    # decode(target, destination): the request target's path (what is before its `?`) percent-decoded onto
    # `destination`: whether it is a path this server takes (starting with `/`, every escape two hex digits, no control
    # character). An absolute-form target (`http://`, case-insensitive, then an authority up to the first `/`) is its
    # path; the authority alone, or with a query, is `/`.
    def hex_at(i, variable):
        """Statement: `variable` the value of the hex digit at `i` of the target, or the decoding refused."""
        return let(
            variable,
            builder.match_of(
                kit.call("hex_value", byte_at(use("target"), i)),
                "__digit",
                None,
                entry("some", use("__digit")),
                entry("none", kit.return_(kit.boolean(False))),
            ),
        )

    scheme_is = kit.equal(ascii_lowercase(byte_at(use("target"), usize(0))), builder.number(ord(SCHEME[0])))
    for j, character in enumerate(SCHEME[1:], 1):
        scheme_is = kit.and_(
            scheme_is, kit.equal(ascii_lowercase(byte_at(use("target"), usize(j))), builder.number(ord(character)))
        )
    kit.dependency(
        top,
        "decode",
        ["target", "destination"],
        ["bytes_ref", "bytes_mut"],
        "type_i1",
        let("length", byte_length(use("target"))),
        let("i", usize(0)),
        kit.if_(
            kit.greater_equal(use("length"), builder.number(len(SCHEME))),
            kit.if_(
                scheme_is,
                kit.set(use("i"), usize(len(SCHEME))),
                kit.loop(
                    "authority",
                    kit.if_(
                        kit.or_(
                            kit.greater_equal(use("i"), use("length")),
                            kit.equal(byte_at(use("target"), use("i")), builder.number(ord("?"))),
                        ),
                        push_byte(use("destination"), "/"),
                        kit.return_(kit.boolean(True)),
                    ),
                    kit.if_(
                        kit.equal(byte_at(use("target"), use("i")), builder.number(ord("/"))), kit.break_("authority")
                    ),
                    increment("i"),
                ),
            ),
        ),
        kit.if_(
            kit.or_(
                kit.greater_equal(use("i"), use("length")),
                kit.not_equal(byte_at(use("target"), use("i")), builder.number(ord("/"))),
            ),
            kit.return_(kit.boolean(False)),
        ),
        kit.loop(
            "decoding",
            kit.if_(kit.greater_equal(use("i"), use("length")), kit.break_("decoding")),
            let("current", byte_at(use("target"), use("i"))),
            kit.if_(kit.equal(use("current"), builder.number(ord("?"))), kit.break_("decoding")),
            kit.if_else(
                kit.equal(use("current"), builder.number(ord("%"))),
                builder.sequence(
                    kit.if_(
                        kit.greater(kit.add(use("i"), builder.number(3)), use("length")),
                        kit.return_(kit.boolean(False)),
                    ),
                    hex_at(kit.add(use("i"), builder.number(1)), "high"),
                    hex_at(kit.add(use("i"), builder.number(2)), "low"),
                    let("decoded", kit.add(kit.multiply(use("high"), u8(16)), use("low"))),
                    kit.if_(control(use("decoded")), kit.return_(kit.boolean(False))),
                    push(use("destination"), use("decoded")),
                    increment("i", 3),
                ),
                builder.sequence(
                    kit.if_(control(use("current")), kit.return_(kit.boolean(False))),
                    push(use("destination"), use("current")),
                    increment("i"),
                ),
            ),
        ),
        kit.return_(kit.boolean(True)),
    )

    # encode(src, dst): `src` percent-encoded onto `destination`. Unreserved bytes and `/` stay; everything else (a
    # space, `%`, a quote, a byte beyond ASCII) is `%XX`, so a decoded path goes back into a header as one token.
    def unreserved(character):
        plain = is_between(character, "a", "z")
        for condition in [is_between(character, "A", "Z"), is_between(character, "0", "9")] + [
            kit.equal(character, builder.number(ord(mark))) for mark in "-._~/"
        ]:
            plain = kit.or_(plain, condition)
        return plain

    kit.dependency(
        top,
        "encode",
        ["source", "destination"],
        ["bytes_ref", "bytes_mut"],
        "type_void",
        let("length", byte_length(use("source"))),
        let("i", usize(0)),
        kit.loop(
            "encoding",
            kit.if_(kit.greater_equal(use("i"), use("length")), kit.break_("encoding")),
            let("character", byte_at(use("source"), use("i"))),
            kit.if_else(
                unreserved(use("character")),
                push(use("destination"), use("character")),
                builder.sequence(
                    push_byte(use("destination"), "%"),
                    push(use("destination"), digit(kit.divide(use("character"), u8(16)))),
                    push(use("destination"), digit(kit.remainder(use("character"), u8(16)))),
                ),
            ),
            increment("i"),
        ),
        kit.return_(),
    )

    # has_dot_dot(path): whether the path (starting with `/`) has a `..` component: `/..` followed by `/` or its end.
    kit.dependency(
        top,
        "has_dot_dot",
        ["path"],
        ["bytes_ref"],
        "type_i1",
        let("length", byte_length(use("path"))),
        let("i", usize(0)),
        kit.loop(
            "scan",
            kit.if_(kit.greater(kit.add(use("i"), builder.number(3)), use("length")), kit.break_("scan")),
            kit.if_(
                kit.and_(
                    kit.and_(
                        kit.equal(byte_at(use("path"), use("i")), builder.number(ord("/"))),
                        kit.equal(byte_at(use("path"), kit.add(use("i"), builder.number(1))), builder.number(ord("."))),
                    ),
                    kit.and_(
                        kit.equal(byte_at(use("path"), kit.add(use("i"), builder.number(2))), builder.number(ord("."))),
                        kit.or_(
                            kit.equal(kit.add(use("i"), builder.number(3)), use("length")),
                            kit.equal(
                                byte_at(use("path"), kit.add(use("i"), builder.number(3))), builder.number(ord("/"))
                            ),
                        ),
                    ),
                ),
                kit.return_(kit.boolean(True)),
            ),
            increment("i"),
        ),
        kit.return_(kit.boolean(False)),
    )

    # ends_with(text, suffix): whether the byte vec `text` ends with the bytes of `suffix`.
    kit.dependency(
        top,
        "ends_with",
        ["text", "suffix"],
        ["bytes_ref", "bytes_ref"],
        "type_i1",
        let("length", byte_length(use("text"))),
        let("suffix_length", byte_length(use("suffix"))),
        kit.if_(kit.less(use("length"), use("suffix_length")), kit.return_(kit.boolean(False))),
        let("start", kit.subtract(use("length"), use("suffix_length"))),
        let("i", usize(0)),
        kit.loop(
            "compare",
            kit.if_(kit.greater_equal(use("i"), use("suffix_length")), kit.break_("compare")),
            kit.if_(
                kit.not_equal(byte_at(use("text"), kit.add(use("start"), use("i"))), byte_at(use("suffix"), use("i"))),
                kit.return_(kit.boolean(False)),
            ),
            increment("i"),
        ),
        kit.return_(kit.boolean(True)),
    )

    # within_root(real, length, root): whether the `length` bytes of the resolved path `real` are the root (`/` is the
    # empty root) or below it: the root, then `/` or the end.
    kit.dependency(
        top,
        "within_root",
        ["real", "length", "root"],
        ["bytes_ref", "type_usize", "bytes_ref"],
        "type_i1",
        let("root_length", byte_length(use("root"))),
        kit.if_(kit.less(use("length"), use("root_length")), kit.return_(kit.boolean(False))),
        let("i", usize(0)),
        kit.loop(
            "compare",
            kit.if_(kit.greater_equal(use("i"), use("root_length")), kit.break_("compare")),
            kit.if_(
                kit.not_equal(byte_at(use("real"), use("i")), byte_at(use("root"), use("i"))),
                kit.return_(kit.boolean(False)),
            ),
            increment("i"),
        ),
        kit.return_(
            kit.or_(
                kit.equal(use("length"), use("root_length")),
                kit.equal(byte_at(use("real"), use("root_length")), builder.number(ord("/"))),
            )
        ),
    )

    # push_two_digits(destination, number): `number` (a u64 below 100) as two decimal digits pushed onto `destination`.
    kit.dependency(
        top,
        "push_two_digits",
        ["destination", "number"],
        ["bytes_mut", "type_u64"],
        "type_void",
        push(
            use("destination"),
            kit.add(kit.wrap(kit.divide(use("number"), builder.number(10)), "type_u8"), u8(ord("0"))),
        ),
        push(
            use("destination"),
            kit.add(kit.wrap(kit.remainder(use("number"), builder.number(10)), "type_u8"), u8(ord("0"))),
        ),
        kit.return_(),
    )

    # time_now(): the seconds since the epoch (UTC), from libuv's `uv_gettimeofday` into a stack `timeval64`.
    kit.dependency(
        top,
        "time_now",
        [],
        [],
        "type_u64",
        let("time_value", builder.call(kit.lower_field("values", "zero"), kit.lower_use("type_timeval64"))),
        let(
            "time_value_pointer",
            builder.call(
                kit.lower_field("llvm", "address_of"),
                builder.record(entry("value", use("time_value")), entry("to", kit.lower_use("type_pointer_timeval64"))),
            ),
        ),
        kit.library_call("uv", "uv_gettimeofday", use("time_value_pointer")),
        kit.return_(kit.numeric_cast(kit.field(use("time_value_pointer"), "sec"), "type_u64")),
    )

    def name_of(names, index):
        """Statement: entry `index` (a u64) of the three-letter names text `names` pushed onto `destination`."""
        offset = kit.numeric_cast(kit.multiply(index, builder.number(3)), "type_usize")
        return kit.call_method(
            use("destination"),
            "extend",
            kit.call_method(text_span(names), "sub", builder.tuple(offset, kit.add(offset, builder.number(3)))),
        )

    # date_push(destination, seconds): the IMF-fixdate (`Sun, 06 Nov 1994 08:49:37 GMT`) of the epoch seconds `seconds`
    # pushed onto `destination`: the weekday from the day count, the civil date by Hinnant's algorithm (all u64: no date
    # before 1970).
    kit.dependency(
        top,
        "date_push",
        ["destination", "seconds"],
        ["bytes_mut", "type_u64"],
        "type_void",
        let("days", kit.divide(use("seconds"), builder.number(SECONDS_PER_DAY))),
        let("time_of_day", kit.remainder(use("seconds"), builder.number(SECONDS_PER_DAY))),
        name_of(
            "string_weekdays", kit.remainder(kit.add(use("days"), builder.number(EPOCH_WEEKDAY)), builder.number(7))
        ),
        push_byte(use("destination"), ","),
        push_byte(use("destination"), " "),
        let("civil_days", kit.add(use("days"), builder.number(DAYS_TO_UNIX_EPOCH))),
        let("era", kit.divide(use("civil_days"), builder.number(DAYS_PER_ERA))),
        let("day_of_era", kit.subtract(use("civil_days"), kit.multiply(use("era"), builder.number(DAYS_PER_ERA)))),
        let(
            "year_of_era",
            kit.divide(
                kit.subtract(
                    kit.add(
                        kit.subtract(use("day_of_era"), kit.divide(use("day_of_era"), builder.number(1460))),
                        kit.divide(use("day_of_era"), builder.number(36524)),
                    ),
                    kit.divide(use("day_of_era"), builder.number(146096)),
                ),
                builder.number(365),
            ),
        ),
        let(
            "day_of_year",
            kit.subtract(
                use("day_of_era"),
                kit.subtract(
                    kit.add(
                        kit.multiply(use("year_of_era"), builder.number(365)),
                        kit.divide(use("year_of_era"), builder.number(4)),
                    ),
                    kit.divide(use("year_of_era"), builder.number(100)),
                ),
            ),
        ),
        let(
            "month_shifted",
            kit.divide(
                kit.add(kit.multiply(use("day_of_year"), builder.number(5)), builder.number(2)), builder.number(153)
            ),
        ),
        let(
            "day",
            kit.add(
                kit.subtract(
                    use("day_of_year"),
                    kit.divide(
                        kit.add(kit.multiply(use("month_shifted"), builder.number(153)), builder.number(2)),
                        builder.number(5),
                    ),
                ),
                builder.number(1),
            ),
        ),
        let(
            "month",
            kit.if_else(
                kit.less(use("month_shifted"), builder.number(10)),
                kit.add(use("month_shifted"), builder.number(3)),
                kit.subtract(use("month_shifted"), builder.number(9)),
            ),
        ),
        let(
            "year",
            kit.add(
                kit.add(use("year_of_era"), kit.multiply(use("era"), builder.number(400))),
                kit.if_else(kit.less_equal(use("month"), builder.number(2)), u64(1), u64(0)),
            ),
        ),
        kit.call("push_two_digits", use("destination"), use("day")),
        push_byte(use("destination"), " "),
        name_of("string_months", kit.subtract(use("month"), builder.number(1))),
        push_byte(use("destination"), " "),
        http_glue.push_u64(use("destination"), use("year")),
        push_byte(use("destination"), " "),
        kit.call("push_two_digits", use("destination"), kit.divide(use("time_of_day"), builder.number(3600))),
        push_byte(use("destination"), ":"),
        kit.call(
            "push_two_digits",
            use("destination"),
            kit.remainder(kit.divide(use("time_of_day"), builder.number(60)), builder.number(60)),
        ),
        push_byte(use("destination"), ":"),
        kit.call("push_two_digits", use("destination"), kit.remainder(use("time_of_day"), builder.number(60))),
        http_glue.push_text(use("destination"), "string_gmt"),
        kit.return_(),
    )

    def date_now():
        """A new owned byte vec holding the current IMF-fixdate."""
        return builder.module_builder.labeled(
            "__date",
            builder.sequence(
                let("__date_bytes", library_call("bytes_new", builder.tuple())),
                kit.call("date_push", use("__date_bytes"), kit.call("time_now", builder.tuple())),
                builder.module_builder.return_to(
                    "__date", builder.call_method_no_argument(use("__date_bytes"), "move")
                ),
            ),
        )

    # ticker(ms): every `milliseconds` milliseconds, the time of day (UTC) on stdout.
    ticker = builder.sequence(
        kit.loop(
            "ticks",
            io.await_operation(io.executor_call("sleep", use("loop"), use("milliseconds"))),
            let("time_of_day", kit.remainder(kit.call("time_now", builder.tuple()), builder.number(SECONDS_PER_DAY))),
            let("line", library_call("bytes_new", builder.tuple())),
            kit.call("push_two_digits", use("line"), kit.divide(use("time_of_day"), builder.number(3600))),
            push_byte(use("line"), ":"),
            kit.call(
                "push_two_digits",
                use("line"),
                kit.remainder(kit.divide(use("time_of_day"), builder.number(60)), builder.number(60)),
            ),
            push_byte(use("line"), ":"),
            kit.call("push_two_digits", use("line"), kit.remainder(use("time_of_day"), builder.number(60))),
            http_glue.push_text(use("line"), "string_utc"),
            http_glue.print_("line"),
        ),
    )
    tasks.coroutine(builder, kit, top, "ticker", ["loop", "milliseconds"], "ticker_function_type", ticker, local=True)

    # handler(connection, root, timeout): the requests of one connection, each answered; then the connection (owned)
    # closes as the task ends.
    def fail(code):
        return builder.sequence(kit.set(use("code"), i32(code)), kit.break_("serve"))

    # common_headers(header_list, length, close): `Date`, `Content-Length` (`length`, an owned byte vec) and, for a
    # connection not kept (`close`), `Connection: close` pushed onto `header_list`
    kit.dependency(
        top,
        "common_headers",
        ["header_list", "length", "close"],
        ["headers_mut", "bytes", "type_bool"],
        "type_void",
        push_header(use("header_list"), "string_date", date_now()),
        push_header(use("header_list"), "string_content_length", use("length")),
        kit.if_(use("close"), push_header(use("header_list"), "string_connection", text("string_close"))),
        kit.return_(),
    )
    # error_headers(length, close): a new header list of an error status: `Content-Type: text/plain`, then
    # `common_headers`
    kit.dependency(
        top,
        "error_headers",
        ["length", "close"],
        ["bytes", "type_bool"],
        "headers",
        let("header_list", library_call("headers_new", builder.tuple())),
        push_header(use("header_list"), "string_content_type", text("string_text_plain")),
        kit.call("common_headers", use("header_list"), use("length"), use("close")),
        kit.return_(builder.call_method_no_argument(use("header_list"), "move")),
    )

    def common_headers(header_list, length):
        """Statement: `common_headers` of `header_list` and `length` (an owned byte vec expression) for `close`."""
        return kit.call("common_headers", header_list, length, use("close"))

    def send(status, header_list):
        """Statements: the response `status` with the header list binding `header_list` (moved) written."""
        return http_glue.send(status, builder.call_method_no_argument(use(header_list), "move"), use("head_only"))

    def send_status(code):
        """Statements: the error status `code` with its `text/plain` body (unless `head_only`) written."""
        return [
            let("error_headers", kit.call("error_headers", text("string_error_length_%d" % code), use("close"))),
            *([push_header(use("error_headers"), "string_allow", text("string_allowed"))] if code == 405 else []),
            *send(code, "error_headers"),
            kit.if_(
                builder.not_(use("head_only")),
                let("error_body", text("string_error_%d" % code)),
                awaited(
                    "body_write",
                    use("connection"),
                    use("error_body"),
                    usize(0),
                    byte_length(use("error_body")),
                    use("deadline"),
                ),
            ),
        ]

    def last_is_slash(path):
        return kit.equal(byte_at(path, kit.subtract(byte_length(path), builder.number(1))), builder.number(ord("/")))

    content_type = builder.module_builder.labeled(
        "content_type",
        builder.sequence(
            *[
                kit.if_(
                    kit.call("ends_with", use("file_path"), text_bytes("extension_%d" % i)),
                    builder.module_builder.return_to("content_type", text("string_content_type_%d" % i)),
                )
                for i in range(len(CONTENT_TYPES))
            ],
            builder.module_builder.return_to("content_type", text("string_content_type_default")),
        ),
    )

    def file_read_start(buffer):
        """The pending read of the next chunk into `buffer` at the file's `offset`."""
        return io.executor_call("fs_read", use("file"), use(buffer), usize(0), usize(CHUNK), use("offset"))

    def half(current, received, next_, next_received):
        """Statements: the next chunk read into `next_` while the `received` bytes of `current` go out, the write under
        its own deadline (the idle timeout); `next_received` its count."""
        return [
            kit.set(use("offset"), kit.add(use("offset"), use(received))),
            let("pending_" + next_, file_read_start(next_)),
            kit.set(use("deadline"), kit.add(now(), use("timeout"))),
            awaited("body_write", use("connection"), use(current), usize(0), io.count(use(received)), use("deadline")),
            kit.set(
                use(next_received),
                io.await_pending("fs_read", builder.call_method_no_argument(use("pending_" + next_), "move")),
            ),
            kit.if_(kit.less_equal(use(next_received), builder.number(0)), kit.break_("body")),
        ]

    # the block answering a GET or HEAD, left (`fail`, `brk("serve")`) with `code` set when the answer is an error
    # status, else once the response is written
    serve = builder.module_builder.labeled(
        "serve",
        builder.sequence(
            kit.if_(builder.not_(kit.call("decode", builder.field(use("request"), "target"), use("path"))), fail(400)),
            kit.if_(kit.call("has_dot_dot", use("path")), fail(403)),
            # the file's path: the root is the working directory
            let("file_path", library_call("bytes_new", builder.tuple())),
            push_byte(use("file_path"), "."),
            kit.call_method(use("file_path"), "extend", kit.call_method(use("path"), "slice")),
            let("is_directory", last_is_slash(use("path"))),
            kit.if_(
                use("is_directory"),
                kit.call_method(use("file_path"), "extend", kit.call_method(text_bytes("index"), "slice")),
            ),
            # The file owned: every way out of `serve` closes it. Out of descriptors: the peer may retry.
            let(
                "file",
                builder.match_of(
                    io.open(use("file_path"), kit.lower_field("uv", "o_rdonly"), i32(0)),
                    "opened",
                    None,
                    entry("file", builder.call_method_no_argument(use("opened"), "move")),
                    entry(
                        "error",
                        builder.sequence(
                            kit.if_else(
                                kit.equal(use("opened"), kit.lower_field("uv", "e_mfile")),
                                kit.set(use("code"), i32(503)),
                                kit.set(use("code"), i32(404)),
                            ),
                            kit.break_("serve"),
                        ),
                    ),
                ),
            ),
            # Where the descriptor really is (symbolic links followed): inside the root, or refused.
            let("proc_path", text("string_proc_fd")),
            http_glue.push_u64(
                use("proc_path"), kit.numeric_cast(io.executor_call("file_descriptor", use("file")), "type_u64")
            ),
            let("real_length", io.real_path(use("proc_path"), use("real_path_buffer"))),
            kit.if_(kit.less(use("real_length"), builder.number(0)), fail(404)),
            kit.if_(
                builder.not_(
                    kit.call("within_root", use("real_path_buffer"), io.count(use("real_length")), use("root"))
                ),
                fail(403),
            ),
            let("size", io.file_status(use("file"))),
            kit.if_(
                kit.less(use("size"), builder.number(0)),
                kit.if_(
                    kit.and_(
                        kit.equal(use("size"), kit.lower_field("uv", "e_isdir")), builder.not_(use("is_directory"))
                    ),
                    # a directory asked without its slash: moved to the slashed path, encoded again
                    let("location", library_call("bytes_new", builder.tuple())),
                    kit.call("encode", use("path"), use("location")),
                    push_byte(use("location"), "/"),
                    let("redirect_headers", library_call("headers_new", builder.tuple())),
                    push_header(
                        use("redirect_headers"),
                        "string_location",
                        builder.call_method_no_argument(use("location"), "move"),
                    ),
                    common_headers(use("redirect_headers"), text("string_zero")),
                    *send(301, "redirect_headers"),
                    kit.break_("serve"),
                ),
                fail(404),
            ),
            let("ok_headers", library_call("headers_new", builder.tuple())),
            push_header(use("ok_headers"), "string_content_type", content_type),
            common_headers(use("ok_headers"), http_glue.decimal(kit.numeric_cast(use("size"), "type_u64"))),
            *send(200, "ok_headers"),
            kit.if_(
                builder.not_(use("head_only")),
                # Chunk by chunk, two buffers: the next read runs while the previous chunk goes out.
                let("first_buffer", io.executor_call("buffer_new", usize(CHUNK))),
                let("second_buffer", io.executor_call("buffer_new", usize(CHUNK))),
                let("offset", kit.number(0, "type_i64")),
                let(
                    "first_received",
                    io.file_read(use("file"), use("first_buffer"), usize(0), usize(CHUNK), use("offset")),
                ),
                let("second_received", kit.number(0, "type_i64")),
                kit.loop(
                    "body",
                    kit.if_(kit.less_equal(use("first_received"), builder.number(0)), kit.break_("body")),
                    *half("first_buffer", "first_received", "second_buffer", "second_received"),
                    *half("second_buffer", "second_received", "first_buffer", "first_received"),
                ),
            ),
        ),
    )
    one_request = builder.sequence(
        let("request", awaited("request_read", use("connection"), use("deadline"))),
        # this server takes no body: what the request carries is read away (its `Expect` answered by the library)
        awaited("body_discard", use("connection"), use("deadline")),
        let("head_only", library_call("text_equal", builder.field(use("request"), "method"), text_bytes("head"))),
        let("close", builder.not_(library_call("connection_keep_alive", use("connection")))),
        let("code", i32(0)),
        kit.if_else(
            kit.or_(
                use("head_only"), library_call("text_equal", builder.field(use("request"), "method"), text_bytes("get"))
            ),
            builder.sequence(let("path", library_call("bytes_new", builder.tuple())), serve),
            kit.set(use("code"), i32(405)),
        ),
        *[kit.if_(kit.equal(use("code"), builder.number(code)), *send_status(code)) for code in ERRORS],
        awaited("body_end", use("connection"), use("deadline")),
        kit.if_(use("close"), kit.break_("requests")),
    )

    def refused(code):
        """The statement answering a head the library refused `code` with `Connection: close`, the connection done."""
        return builder.sequence(
            *http_glue.refused(
                let("head_only", kit.boolean(False)), let("close", kit.boolean(True)), *send_status(code)
            )
        )

    handler = builder.sequence(
        let("real_path_buffer", io.executor_call("buffer_new", usize(PATH_MAX))),
        *http_glue.texts_let("get", "head", "index", *["extension_%d" % i for i in range(len(CONTENT_TYPES))]),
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
        builder,
        kit,
        top,
        "handler",
        ["loop", "connection", "root", "timeout"],
        "handler_function_type",
        handler,
        local=True,
    )

    # acceptor(listener, port, tmo): the root resolved (the working directory; a failure stops the server with status
    # 1), then a handler task per connection, each owning its connection and a copy of the root; an accept that
    # fails is reported and retried after a pause (a full descriptor table clears as connections close).
    accepting = builder.sequence(
        # the root as an owned byte vec (`/` is the empty root: every path is below it)
        let("root", library_call("bytes_new", builder.tuple())),
        kit.call_method(
            use("root"),
            "extend",
            kit.call_method(
                kit.call_method(use("real_path_buffer"), "slice"),
                "sub",
                builder.tuple(usize(0), io.count(use("real_length"))),
            ),
        ),
        kit.if_(kit.equal(byte_length(use("root")), builder.number(1)), kit.call_method(use("root"), "clear")),
        let("line", text("string_listening")),
        http_glue.push_u64(use("line"), use("port")),
        push_byte(use("line"), "\n"),
        http_glue.print_("line"),
        kit.loop(
            "connections",
            let("tcp_stream", io.executor_call("tcp_new", use("loop"))),
            let("accept_status", io.accept(use("listener"), use("tcp_stream"))),
            kit.if_(
                kit.less(use("accept_status"), builder.number(0)),
                let("message", text("string_accept_failed")),
                let("error_text", kit.library_call("uv", "uv_strerror", kit.wrap(use("accept_status"), "type_i32"))),
                io.append(use("message"), use("error_text"), libc_call("strlen", use("error_text"))),
                push_byte(use("message"), "\n"),
                http_glue.print_("message"),
                io.await_operation(io.executor_call("sleep", use("loop"), u64(ACCEPT_RETRY_MS))),
                kit.continue_("connections"),
            ),
            # (a connection over a capacity of zero is refused: this server's would be its own bug)
            builder.module_builder.try_catch_finally(
                tasks.spawn(
                    builder,
                    kit,
                    "handler",
                    use("loop"),
                    io.executor_call("loop_clone", use("loop")),
                    library_call(
                        "connection_new", builder.call_method_no_argument(use("tcp_stream"), "move"), usize(CAPACITY)
                    ),
                    http_glue.copy(use("root")),
                    use("timeout"),
                ),
                ("__fatal_error", kit.lower_use("error"), kit.trap()),
                None,
            ),
        ),
    )
    acceptor = builder.sequence(
        let("real_path_buffer", io.executor_call("buffer_new", usize(PATH_MAX))),
        let("dot", text("string_dot")),
        let("real_length", io.real_path(use("dot"), use("real_path_buffer"))),
        kit.if_else(
            kit.less(use("real_length"), builder.number(0)),
            builder.sequence(
                let("message", text("string_root_failed")),
                http_glue.print_("message"),
                kit.set(kit.at(kit.global_pointer("exit_status")), i32(1)),
                io.executor_call("stop", use("loop")),
            ),
            accepting,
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

    # stopper(signum): once the signal comes, the executor stops.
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
        *http_glue.environment_u64("port", DEFAULT_PORT, 1, PORT_MAX, "string_port_bad"),
        *http_glue.environment_u64("timeout", DEFAULT_TIMEOUT_MS, 1, TIMEOUT_MAX_MS, "string_timeout_bad"),
        let("group", io.executor_call("group", i32(1))),
        let("first_loop", io.executor_call("loop_at", use("group"), i32(0))),
        let("listener", io.executor_call("tcp_new", use("first_loop"))),
        let("any", text("string_any")),
        let(
            "listen_status",
            io.executor_call(
                "tcp_listen", use("listener"), use("any"), kit.wrap(use("port"), "type_u16"), i32(BACKLOG)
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
        tasks.spawn(builder, kit, "ticker", use("first_loop"), first_loop_clone(), u64(TICK_MS)),
        tasks.spawn(
            builder,
            kit,
            "acceptor",
            use("first_loop"),
            first_loop_clone(),
            builder.call_method_no_argument(use("listener"), "move"),
            use("port"),
            use("timeout"),
        ),
        tasks.spawn(builder, kit, "stopper", use("first_loop"), first_loop_clone(), kit.lower_field("uv", "sig_term")),
        tasks.spawn(builder, kit, "stopper", use("first_loop"), first_loop_clone(), kit.lower_field("uv", "sig_int")),
        let("run_status", io.executor_call("run", use("group"))),
        # a task that stopped the executor over a failure set the status
        builder.module_builder.return_to(
            "main",
            kit.if_else(
                kit.not_equal(kit.at(kit.global_pointer("exit_status")), builder.number(0)),
                kit.at(kit.global_pointer("exit_status")),
                use("run_status"),
            ),
        ),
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
