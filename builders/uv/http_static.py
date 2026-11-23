"""http-static-uv.atz: a static file web server (HTTP/1.1, over http.atz) on executor-uv.atz that also prints the time
(UTC, `HH:MM:SS UTC`) to stdout every second.

`main` ignores SIGPIPE (a peer closing early is a failed write, not a signal), reads `$PORT` (8080 without it; a value
that is not a number from 1 to 65535 is a message on stdout and exit status 1) and `$HTTP_TIMEOUT_MS` (10000 without
it; 1 to 86400000 the same way), listens on 0.0.0.0 at the port (the executor's `tcp_listen` takes an IPv4 address,
so the server is IPv4-only), spawns `ticker`, `acceptor` (checked spawns: `ex.task`; the listener moves into the
acceptor) and a `stopper` per SIGTERM and SIGINT (either stops the executor: every task is destroyed, closing what it
holds, and the process exits 0), then runs the executor; every task prints through the executor's stdout. `acceptor`
resolves the working directory (the root: the executor's `fs_realpath` of `.`, an owned byte vec; a failure prints a
message, stops the executor and the process exits 1), prints `listening on <port>` and accepts each connection into a
fresh owned stream it wraps in a library connection (`conn_new`, a head buffer of 8 KiB) and moves into a new
`handler` task with its own copy of the root (an accept error is printed and retried after 100 ms).

A handler serves requests on its connection until the peer stops keeping it (`conn_keep_alive`: HTTP/1.1 without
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
(executor-uv.atz, http.atz): they close when the handler's bindings drop, whichever way it leaves. The texts the
server builds (the `Date`, a `Content-Length`, the time lines, the messages) are byte vecs filled by the vec's own
operations (uv/tasks.py's `Http`): no formatting into scratch memory, no raw pointer.
"""

from ..core import values
from ..llvm.kit import Kit
from ..eco_mb import entry
from ..root_mode import APP, platform_let, root_mode_finish
from ..http import http
from . import tasks

FILE = "http-static-uv.atz"

DEFAULT_PORT = 8080
PORT_MAX = 65535
DEFAULT_TIMEOUT_MS = 10000
# a day: the longest idle timeout
TIMEOUT_MAX_MS = 86400000
PATH_MAX = 4096
BACKLOG = 128
TICK_MS = 1000
# the connection's head buffer: a longer head is 431
CAP = 8192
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
    "conn_new",
    "conn_keep_alive",
    "text_eq",
    "request_read",
    "body_discard",
    "shutdown",
    "drain",
]


def module(builder, mode=APP):
    k = Kit(builder)
    top = []
    k.bind(top)
    top.append(builder.let("ll", builder.call(k.llvm("new"), builder.tuple())))
    tasks.bind_libs(builder, k, top)
    top.append(builder.let("values", builder.import_local("values", values.FILE)))
    top.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    top.append(builder.let("http", builder.import_local("http", http.FILE)))
    top.append(
        builder.let(
            "h",
            builder.call(
                builder.field(builder.use("http"), "lib"),
                builder.call(builder.field(builder.use("http"), "setup"), builder.tuple()),
            ),
        )
    )
    for name in LIB_NAMES:
        top.append(builder.let(name, builder.field(builder.use("h"), name)))
    # a hex digit's value, when the byte is one
    top.append(
        builder.let("option_u8", builder.call(builder.field(builder.use("option"), "type"), builder.use("t_u8")))
    )
    top.append(builder.let("t_option_u8", builder.field(builder.use("option_u8"), "type")))
    top.append(builder.let("t_timeval64", builder.field(builder.use("uv"), "timeval64")))
    top.append(builder.let("t_p_timeval64", builder.field(builder.use("uv"), "p_timeval64")))
    top.append(builder.let("main_fn_t", k.fn_t([], "t_i32")))
    top.append(builder.let("t_stream", builder.field(builder.use("ex"), "stream")))
    top.append(builder.let("ticker_fn_t", k.fn_t(["t_u64"], "t_void")))
    top.append(builder.let("acceptor_fn_t", k.fn_t(["t_stream", "t_u64", "t_u64"], "t_void")))
    top.append(builder.let("handler_fn_t", k.fn_t(["conn", "bytes", "t_u64"], "t_void")))
    top.append(builder.let("stopper_fn_t", k.fn_t(["t_i32"], "t_void")))
    # what the process exits with when a task stops the executor over a failure (the root unresolved)
    k.global_(top, "exit_status", "t_i32")
    texts = [
        ("s_port_env", "PORT"),
        ("s_tmo_env", "HTTP_TIMEOUT_MS"),
        ("s_port_bad", "PORT must be a number from 1 to %d\n" % PORT_MAX),
        ("s_tmo_bad", "HTTP_TIMEOUT_MS must be a number from 1 to %d\n" % TIMEOUT_MAX_MS),
        ("s_dot", "."),
        ("s_root_failed", "cannot resolve the working directory\n"),
        ("s_proc_fd", "/proc/self/fd/"),
        ("s_any", "0.0.0.0"),
        ("s_listen_failed", "listen failed: %s\n"),
        ("s_accept_failed", "accept failed: "),
        ("s_listening", "listening on "),
        ("s_utc", " UTC\n"),
        ("s_gmt", " GMT"),
        ("s_weekdays", WEEKDAYS),
        ("s_months", MONTHS),
        ("s_get", "GET"),
        ("s_head", "HEAD"),
        ("s_index", "index.html"),
        ("s_content_type", "content-type"),
        ("s_content_length", "content-length"),
        ("s_connection", "connection"),
        ("s_close", "close"),
        ("s_location", "location"),
        ("s_allow", "allow"),
        ("s_allowed", "GET, HEAD"),
        ("s_date", "date"),
        ("s_zero", "0"),
        ("s_text_plain", "text/plain; charset=utf-8"),
        ("s_ct_default", CONTENT_TYPE_DEFAULT),
    ]
    for i, (ext, ct) in enumerate(CONTENT_TYPES):
        texts.append(("s_ext_%d" % i, ext))
        texts.append(("s_ct_%d" % i, ct))
    for code in ERRORS:
        body = "%d %s\n" % (code, REASONS[code])
        texts.append(("s_err_%d" % code, body))
        texts.append(("s_err_len_%d" % code, str(len(body))))
    for name, text_ in texts:
        k.text(top, name, text_)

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

    def u8(n):
        return k.num(n, "t_u8")

    def now():
        return io.ex("now", builder.tuple())

    lib = hg.lib
    awaited = hg.awaited
    blen = hg.blen
    bat = hg.bat
    push = hg.push
    text = hg.text
    b = hg.b
    push_header = hg.push_header

    def push_byte(dst, ch):
        return push(dst, u8(ord(ch)))

    def text_span(name):
        """The text dependency `name`'s bytes as a byte slice."""
        return io.span(k.cstr(name), usize(len(dict(texts)[name])))

    def digit(x):
        """The hex digit (a u8) for the value `x` (a u8 below 16)."""
        return k.if_else(k.lt(x, builder.number(10)), k.add(x, u8(ord("0"))), k.add(x, u8(ord("A") - 10)))

    def is_between(ch, lo, hi):
        return k.and_(k.ge(ch, builder.number(ord(lo))), k.le(ch, builder.number(ord(hi))))

    def control(byte):
        """Whether the byte (a u8) is a control character (NUL included), which no path holds."""
        return k.or_(k.lt(byte, builder.number(32)), k.eq(byte, builder.number(127)))

    def lower(x):
        """The byte `x` (u8) with an ASCII capital made small."""
        return k.if_else(is_between(x, "A", "Z"), k.add(x, u8(32)), x)

    def incr(name, by=1):
        return k.set(v(name), k.add(v(name), builder.number(by)))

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
    # is a path this server takes (starting with `/`, every escape two hex digits, no control character). An
    # absolute-form target (`http://`, case-insensitive, then an authority up to the first `/`) is its path; the
    # authority alone, or with a query, is `/`.
    def hex_at(i, var):
        """Statement: `var` the value of the hex digit at `i` of the target, or the decoding refused."""
        return let(
            var,
            builder.match_of(
                k.call("hexval", bat(v("target"), i)),
                "__d",
                None,
                entry("some", v("__d")),
                entry("none", k.ret(k.b(False))),
            ),
        )

    scheme_is = k.eq(lower(bat(v("target"), usize(0))), builder.number(ord(SCHEME[0])))
    for j, ch in enumerate(SCHEME[1:], 1):
        scheme_is = k.and_(scheme_is, k.eq(lower(bat(v("target"), usize(j))), builder.number(ord(ch))))
    k.dep(
        top,
        "decode",
        ["target", "dst"],
        ["bytes_ref", "bytes_mut"],
        "t_i1",
        let("n", blen(v("target"))),
        let("i", usize(0)),
        k.if_(
            k.ge(v("n"), builder.number(len(SCHEME))),
            k.if_(
                scheme_is,
                k.set(v("i"), usize(len(SCHEME))),
                k.loop(
                    "authority",
                    k.if_(
                        k.or_(k.ge(v("i"), v("n")), k.eq(bat(v("target"), v("i")), builder.number(ord("?")))),
                        push_byte(v("dst"), "/"),
                        k.ret(k.b(True)),
                    ),
                    k.if_(k.eq(bat(v("target"), v("i")), builder.number(ord("/"))), k.brk("authority")),
                    incr("i"),
                ),
            ),
        ),
        k.if_(k.or_(k.ge(v("i"), v("n")), k.ne(bat(v("target"), v("i")), builder.number(ord("/")))), k.ret(k.b(False))),
        k.loop(
            "dec",
            k.if_(k.ge(v("i"), v("n")), k.brk("dec")),
            let("cur", bat(v("target"), v("i"))),
            k.if_(k.eq(v("cur"), builder.number(ord("?"))), k.brk("dec")),
            k.if_else(
                k.eq(v("cur"), builder.number(ord("%"))),
                builder.sequence(
                    k.if_(k.gt(k.add(v("i"), builder.number(3)), v("n")), k.ret(k.b(False))),
                    hex_at(k.add(v("i"), builder.number(1)), "hi"),
                    hex_at(k.add(v("i"), builder.number(2)), "lo"),
                    let("val", k.add(k.mul(v("hi"), u8(16)), v("lo"))),
                    k.if_(control(v("val")), k.ret(k.b(False))),
                    push(v("dst"), v("val")),
                    incr("i", 3),
                ),
                builder.sequence(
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
        for cond in [is_between(ch, "A", "Z"), is_between(ch, "0", "9")] + [
            k.eq(ch, builder.number(ord(x))) for x in "-._~/"
        ]:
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
                builder.sequence(
                    push_byte(v("dst"), "%"),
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
            k.if_(k.gt(k.add(v("i"), builder.number(3)), v("n")), k.brk("scan")),
            k.if_(
                k.and_(
                    k.and_(
                        k.eq(bat(v("path"), v("i")), builder.number(ord("/"))),
                        k.eq(bat(v("path"), k.add(v("i"), builder.number(1))), builder.number(ord("."))),
                    ),
                    k.and_(
                        k.eq(bat(v("path"), k.add(v("i"), builder.number(2))), builder.number(ord("."))),
                        k.or_(
                            k.eq(k.add(v("i"), builder.number(3)), v("n")),
                            k.eq(bat(v("path"), k.add(v("i"), builder.number(3))), builder.number(ord("/"))),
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
        k.ret(k.or_(k.eq(v("n"), v("m")), k.eq(bat(v("real"), v("m")), builder.number(ord("/"))))),
    )

    # push_2d(dst, n): `n` (a u64 below 100) as two decimal digits pushed onto `dst`.
    k.dep(
        top,
        "push_2d",
        ["dst", "n"],
        ["bytes_mut", "t_u64"],
        "t_void",
        push(v("dst"), k.add(k.wrap(k.div(v("n"), builder.number(10)), "t_u8"), u8(ord("0")))),
        push(v("dst"), k.add(k.wrap(k.rem(v("n"), builder.number(10)), "t_u8"), u8(ord("0")))),
        k.ret(),
    )

    # time_now(): the seconds since the epoch (UTC), from libuv's `uv_gettimeofday` into a stack `timeval64`.
    k.dep(
        top,
        "time_now",
        [],
        [],
        "t_u64",
        let("tv", builder.call(k.lof("values", "zero"), k.lo("t_timeval64"))),
        let(
            "tvp",
            builder.call(
                k.lof("llvm", "addr_of"), builder.record(entry("value", v("tv")), entry("to", k.lo("t_p_timeval64")))
            ),
        ),
        k.lib("uv", "uv_gettimeofday", v("tvp")),
        k.ret(k.numc(k.fld(v("tvp"), "sec"), "t_u64")),
    )

    def name_of(names, index):
        """Statement: entry `index` (a u64) of the three-letter names text `names` pushed onto `dst`."""
        at = k.numc(k.mul(index, builder.number(3)), "t_usize")
        return k.m(v("dst"), "extend", k.m(text_span(names), "sub", builder.tuple(at, k.add(at, builder.number(3)))))

    # date_push(dst, sec): the IMF-fixdate (`Sun, 06 Nov 1994 08:49:37 GMT`) of the epoch seconds `sec` pushed onto
    # `dst`: the weekday from the day count, the civil date by Hinnant's algorithm (all u64: no date before 1970).
    k.dep(
        top,
        "date_push",
        ["dst", "sec"],
        ["bytes_mut", "t_u64"],
        "t_void",
        let("days", k.div(v("sec"), builder.number(SECONDS_PER_DAY))),
        let("tod", k.rem(v("sec"), builder.number(SECONDS_PER_DAY))),
        name_of("s_weekdays", k.rem(k.add(v("days"), builder.number(EPOCH_WEEKDAY)), builder.number(7))),
        push_byte(v("dst"), ","),
        push_byte(v("dst"), " "),
        let("z", k.add(v("days"), builder.number(DAYS_TO_UNIX_EPOCH))),
        let("era", k.div(v("z"), builder.number(DAYS_PER_ERA))),
        let("doe", k.sub(v("z"), k.mul(v("era"), builder.number(DAYS_PER_ERA)))),
        let(
            "yoe",
            k.div(
                k.sub(
                    k.add(
                        k.sub(v("doe"), k.div(v("doe"), builder.number(1460))), k.div(v("doe"), builder.number(36524))
                    ),
                    k.div(v("doe"), builder.number(146096)),
                ),
                builder.number(365),
            ),
        ),
        let(
            "doy",
            k.sub(
                v("doe"),
                k.sub(
                    k.add(k.mul(v("yoe"), builder.number(365)), k.div(v("yoe"), builder.number(4))),
                    k.div(v("yoe"), builder.number(100)),
                ),
            ),
        ),
        let("mp", k.div(k.add(k.mul(v("doy"), builder.number(5)), builder.number(2)), builder.number(153))),
        let(
            "d",
            k.add(
                k.sub(
                    v("doy"), k.div(k.add(k.mul(v("mp"), builder.number(153)), builder.number(2)), builder.number(5))
                ),
                builder.number(1),
            ),
        ),
        let(
            "m",
            k.if_else(
                k.lt(v("mp"), builder.number(10)), k.add(v("mp"), builder.number(3)), k.sub(v("mp"), builder.number(9))
            ),
        ),
        let(
            "y",
            k.add(
                k.add(v("yoe"), k.mul(v("era"), builder.number(400))),
                k.if_else(k.le(v("m"), builder.number(2)), u64(1), u64(0)),
            ),
        ),
        k.call("push_2d", v("dst"), v("d")),
        push_byte(v("dst"), " "),
        name_of("s_months", k.sub(v("m"), builder.number(1))),
        push_byte(v("dst"), " "),
        hg.push_u64(v("dst"), v("y")),
        push_byte(v("dst"), " "),
        k.call("push_2d", v("dst"), k.div(v("tod"), builder.number(3600))),
        push_byte(v("dst"), ":"),
        k.call("push_2d", v("dst"), k.rem(k.div(v("tod"), builder.number(60)), builder.number(60))),
        push_byte(v("dst"), ":"),
        k.call("push_2d", v("dst"), k.rem(v("tod"), builder.number(60))),
        hg.push_text(v("dst"), "s_gmt"),
        k.ret(),
    )

    def date_now():
        """A new owned byte vec holding the current IMF-fixdate."""
        return builder.module_builder.labeled(
            "__date",
            builder.sequence(
                let("__dt", lib("bytes_new", builder.tuple())),
                k.call("date_push", v("__dt"), k.call("time_now", builder.tuple())),
                builder.module_builder.return_to("__date", builder.call_method_no_argument(v("__dt"), "move")),
            ),
        )

    # ticker(ms): every `ms` milliseconds, the time of day (UTC) on stdout.
    ticker = builder.sequence(
        k.loop(
            "ticks",
            io.await_op(io.ex("sleep", v("ms"))),
            let("tod", k.rem(k.call("time_now", builder.tuple()), builder.number(SECONDS_PER_DAY))),
            let("line", lib("bytes_new", builder.tuple())),
            k.call("push_2d", v("line"), k.div(v("tod"), builder.number(3600))),
            push_byte(v("line"), ":"),
            k.call("push_2d", v("line"), k.rem(k.div(v("tod"), builder.number(60)), builder.number(60))),
            push_byte(v("line"), ":"),
            k.call("push_2d", v("line"), k.rem(v("tod"), builder.number(60))),
            hg.push_text(v("line"), "s_utc"),
            hg.print_("line"),
        ),
    )
    tasks.coro(builder, k, top, "ticker", ["ms"], "ticker_fn_t", ticker)

    # handler(conn, root, tmo): the requests of one connection, each answered; then the connection (owned) closes as
    # the task ends.
    def fail(code):
        return builder.sequence(k.set(v("code"), i32(code)), k.brk("serve"))

    def common_headers(hl, length):
        """Statements: `Date`, `Content-Length` (`length`, an owned byte vec expression) and, for a connection not
        kept, `Connection: close` pushed onto `hl`."""
        return [
            push_header(hl, "s_date", date_now()),
            push_header(hl, "s_content_length", length),
            k.if_(v("close"), push_header(hl, "s_connection", text("s_close"))),
        ]

    def send(status, hl):
        """Statements: the response `status` with the header list binding `hl` (moved) written."""
        return hg.send(status, builder.call_method_no_argument(v(hl), "move"), v("head_only"))

    def send_status(code):
        """Statements: the error status `code` with its `text/plain` body (unless `head_only`) written."""
        return [
            let("ehl", lib("headers_new", builder.tuple())),
            push_header(v("ehl"), "s_content_type", text("s_text_plain")),
            *common_headers(v("ehl"), text("s_err_len_%d" % code)),
            *([push_header(v("ehl"), "s_allow", text("s_allowed"))] if code == 405 else []),
            *send(code, "ehl"),
            k.if_(
                builder.not_(v("head_only")),
                let("eb", text("s_err_%d" % code)),
                awaited("body_write", v("conn"), v("eb"), usize(0), blen(v("eb")), v("dl")),
            ),
        ]

    def last_is_slash(path):
        return k.eq(bat(path, k.sub(blen(path), builder.number(1))), builder.number(ord("/")))

    content_type = builder.module_builder.labeled(
        "ct",
        builder.sequence(
            *[
                k.if_(
                    k.call("ends_with", v("fpath"), b("ext_%d" % i)),
                    builder.module_builder.return_to("ct", text("s_ct_%d" % i)),
                )
                for i in range(len(CONTENT_TYPES))
            ],
            builder.module_builder.return_to("ct", text("s_ct_default")),
        ),
    )

    def fs_read_start(buf):
        """The pending read of the next chunk into `buf` at the file's `offset`."""
        return io.ex("fs_read", v("file"), v(buf), usize(0), usize(CHUNK), v("offset"))

    def half(cur, got, nxt, got_nxt):
        """Statements: the next chunk read into `nxt` while the `got` bytes of `cur` go out, the write under its own
        deadline (the idle timeout); `got_nxt` its count."""
        return [
            k.set(v("offset"), k.add(v("offset"), v(got))),
            let("pending_" + nxt, fs_read_start(nxt)),
            k.set(v("dl"), k.add(now(), v("tmo"))),
            awaited("body_write", v("conn"), v(cur), usize(0), io.count(v(got)), v("dl")),
            k.set(
                v(got_nxt), io.await_pending("fs_read", builder.call_method_no_argument(v("pending_" + nxt), "move"))
            ),
            k.if_(k.le(v(got_nxt), builder.number(0)), k.brk("body")),
        ]

    # the block answering a GET or HEAD, left (`fail`, `brk("serve")`) with `code` set when the answer is an error
    # status, else once the response is written
    serve = builder.module_builder.labeled(
        "serve",
        builder.sequence(
            k.if_(builder.not_(k.call("decode", builder.field(v("req"), "target"), v("path"))), fail(400)),
            k.if_(k.call("has_dotdot", v("path")), fail(403)),
            # the file's path: the root is the working directory
            let("fpath", lib("bytes_new", builder.tuple())),
            push_byte(v("fpath"), "."),
            k.m(v("fpath"), "extend", k.m(v("path"), "slice")),
            let("dir", last_is_slash(v("path"))),
            k.if_(v("dir"), k.m(v("fpath"), "extend", k.m(b("index"), "slice"))),
            # The file owned: every way out of `serve` closes it. Out of descriptors: the peer may retry.
            let(
                "file",
                builder.match_of(
                    io.open(v("fpath"), k.lof("uv", "o_rdonly"), i32(0)),
                    "f",
                    None,
                    entry("file", builder.call_method_no_argument(v("f"), "move")),
                    entry(
                        "err",
                        builder.sequence(
                            k.if_else(
                                k.eq(v("f"), k.lof("uv", "e_mfile")),
                                k.set(v("code"), i32(503)),
                                k.set(v("code"), i32(404)),
                            ),
                            k.brk("serve"),
                        ),
                    ),
                ),
            ),
            # Where the descriptor really is (symbolic links followed): inside the root, or refused.
            let("proc", text("s_proc_fd")),
            hg.push_u64(v("proc"), k.numc(io.ex("file_fd", v("file")), "t_u64")),
            let("rl", io.realpath(v("proc"), v("rbuf"))),
            k.if_(k.lt(v("rl"), builder.number(0)), fail(404)),
            k.if_(builder.not_(k.call("within_root", v("rbuf"), io.count(v("rl")), v("root"))), fail(403)),
            let("size", io.fstat(v("file"))),
            k.if_(
                k.lt(v("size"), builder.number(0)),
                k.if_(
                    k.and_(k.eq(v("size"), k.lof("uv", "e_isdir")), builder.not_(v("dir"))),
                    # a directory asked without its slash: moved to the slashed path, encoded again
                    let("loc", lib("bytes_new", builder.tuple())),
                    k.call("encode", v("path"), v("loc")),
                    push_byte(v("loc"), "/"),
                    let("mhl", lib("headers_new", builder.tuple())),
                    push_header(v("mhl"), "s_location", builder.call_method_no_argument(v("loc"), "move")),
                    *common_headers(v("mhl"), text("s_zero")),
                    *send(301, "mhl"),
                    k.brk("serve"),
                ),
                fail(404),
            ),
            let("ohl", lib("headers_new", builder.tuple())),
            push_header(v("ohl"), "s_content_type", content_type),
            *common_headers(v("ohl"), hg.decimal(k.numc(v("size"), "t_u64"))),
            *send(200, "ohl"),
            k.if_(
                builder.not_(v("head_only")),
                # Chunk by chunk, two buffers: the next read runs while the previous chunk goes out.
                let("fa", io.ex("buf_new", usize(CHUNK))),
                let("fb", io.ex("buf_new", usize(CHUNK))),
                let("offset", k.num(0, "t_i64")),
                let("got_a", io.fread(v("file"), v("fa"), usize(0), usize(CHUNK), v("offset"))),
                let("got_b", k.num(0, "t_i64")),
                k.loop(
                    "body",
                    k.if_(k.le(v("got_a"), builder.number(0)), k.brk("body")),
                    *half("fa", "got_a", "fb", "got_b"),
                    *half("fb", "got_b", "fa", "got_a"),
                ),
            ),
        ),
    )
    one_request = builder.sequence(
        let("req", awaited("request_read", v("conn"), v("dl"))),
        # this server takes no body: what the request carries is read away (its `Expect` answered by the library)
        awaited("body_discard", v("conn"), v("dl")),
        let("head_only", lib("text_eq", builder.field(v("req"), "method"), b("head"))),
        let("close", builder.not_(lib("conn_keep_alive", v("conn")))),
        let("code", i32(0)),
        k.if_else(
            k.or_(v("head_only"), lib("text_eq", builder.field(v("req"), "method"), b("get"))),
            builder.sequence(let("path", lib("bytes_new", builder.tuple())), serve),
            k.set(v("code"), i32(405)),
        ),
        *[k.if_(k.eq(v("code"), builder.number(code)), *send_status(code)) for code in ERRORS],
        awaited("body_end", v("conn"), v("dl")),
        k.if_(v("close"), k.brk("requests")),
    )

    def refused(code):
        """The statement answering a head the library refused `code` with `Connection: close`, the connection done."""
        return builder.sequence(*hg.refused(let("head_only", k.b(False)), let("close", k.b(True)), *send_status(code)))

    handler = builder.sequence(
        let("rbuf", io.ex("buf_new", usize(PATH_MAX))),
        *hg.texts_let("get", "head", "index", *["ext_%d" % i for i in range(len(CONTENT_TYPES))]),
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
    tasks.coro(builder, k, top, "handler", ["conn", "root", "tmo"], "handler_fn_t", handler)

    # acceptor(listener, port, tmo): the root resolved (the working directory; a failure stops the server with status
    # 1), then a handler task per connection, each owning its connection and a copy of the root; an accept that
    # fails is reported and retried after a pause (a full descriptor table clears as connections close).
    accepting = builder.sequence(
        # the root as an owned byte vec (`/` is the empty root: every path is below it)
        let("root", lib("bytes_new", builder.tuple())),
        k.m(v("root"), "extend", k.m(k.m(v("rbuf"), "slice"), "sub", builder.tuple(usize(0), io.count(v("rl"))))),
        k.if_(k.eq(blen(v("root")), builder.number(1)), k.m(v("root"), "clear")),
        let("line", text("s_listening")),
        hg.push_u64(v("line"), v("port")),
        push_byte(v("line"), "\n"),
        hg.print_("line"),
        k.loop(
            "conns",
            let("tcp", io.ex("tcp_new", builder.tuple())),
            let("st", io.accept(v("listener"), v("tcp"))),
            k.if_(
                k.lt(v("st"), builder.number(0)),
                let("msg", text("s_accept_failed")),
                let("es", k.lib("uv", "uv_strerror", k.wrap(v("st"), "t_i32"))),
                io.append(v("msg"), v("es"), c("strlen", v("es"))),
                push_byte(v("msg"), "\n"),
                hg.print_("msg"),
                io.await_op(io.ex("sleep", u64(ACCEPT_RETRY_MS))),
                k.cont("conns"),
            ),
            # (a connection over a capacity of zero is refused: this server's would be its own bug)
            builder.module_builder.try_catch_finally(
                tasks.spawn(
                    builder,
                    k,
                    "handler",
                    lib("conn_new", builder.call_method_no_argument(v("tcp"), "move"), usize(CAP)),
                    hg.copy(v("root")),
                    v("tmo"),
                ),
                ("__e4", k.lo("error"), k.trap()),
                None,
            ),
        ),
    )
    acceptor = builder.sequence(
        let("rbuf", io.ex("buf_new", usize(PATH_MAX))),
        let("dot", text("s_dot")),
        let("rl", io.realpath(v("dot"), v("rbuf"))),
        k.if_else(
            k.lt(v("rl"), builder.number(0)),
            builder.sequence(
                let("msg", text("s_root_failed")),
                hg.print_("msg"),
                k.set(k.at(k.gptr("exit_status")), i32(1)),
                io.ex("stop", builder.tuple()),
            ),
            accepting,
        ),
    )
    tasks.coro(builder, k, top, "acceptor", ["listener", "port", "tmo"], "acceptor_fn_t", acceptor)

    # stopper(signum): once the signal comes, the executor stops.
    stopper = builder.sequence(io.await_op(io.ex("signal", v("signum"))), io.ex("stop", builder.tuple()))
    tasks.coro(builder, k, top, "stopper", ["signum"], "stopper_fn_t", stopper)

    body = tasks.main_body(
        builder,
        k,
        hg.sigpipe_ignored(),
        *hg.env_u64("port", DEFAULT_PORT, 1, PORT_MAX, "s_port_bad"),
        *hg.env_u64("tmo", DEFAULT_TIMEOUT_MS, 1, TIMEOUT_MAX_MS, "s_tmo_bad"),
        let("listener", io.ex("tcp_new", builder.tuple())),
        let("any", text("s_any")),
        let("r", io.ex("tcp_listen", v("listener"), v("any"), k.wrap(v("port"), "t_u16"), i32(BACKLOG))),
        k.if_(
            k.lt(v("r"), builder.number(0)),
            c("printf", k.cstr("s_listen_failed"), k.lib("uv", "uv_strerror", v("r"))),
            builder.module_builder.return_to("main", i32(1)),
        ),
        tasks.spawn(builder, k, "ticker", u64(TICK_MS)),
        tasks.spawn(
            builder, k, "acceptor", builder.call_method_no_argument(v("listener"), "move"), v("port"), v("tmo")
        ),
        tasks.spawn(builder, k, "stopper", k.lof("uv", "sig_term")),
        tasks.spawn(builder, k, "stopper", k.lof("uv", "sig_int")),
        let("ran", io.ex("run", builder.tuple())),
        # a task that stopped the executor over a failure set the status
        builder.module_builder.return_to(
            "main",
            k.if_else(k.ne(k.at(k.gptr("exit_status")), builder.number(0)), k.at(k.gptr("exit_status")), v("ran")),
        ),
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
