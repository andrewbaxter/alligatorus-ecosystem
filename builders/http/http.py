"""http.atz: low-level HTTP/1.1 connections for the llvm target on executor-uv.atz: coroutines (`llvm.coro_dep`:
awaited from an application's coroutines) reading and writing message heads through http-proto.atz's inarybay-llvm
codec and streaming bodies by the framing the heads declare, for a server (over connections `ex.accept` yields) and a
client (`connect`). Nothing here schedules: the application spawns its own tasks (`ex.task`) and awaits these. No
signature holds a raw pointer: texts are byte vecs (`bytes`) borrowed or taken, a body's bytes a range of one.

The constant function `lib(setup)` makes the library (its types, dependencies and coroutines) over the protocol
`setup` (http-proto.atz's `setup(())`, re-exported here) and yields it as a record of constants: a module using it
makes it at its top level, `http.lib(http.setup(()))`. The protocol is the argument because a schema and its codec
are host values lowered into the code using them, never exported (postgres.atz does the same). A second build,
http-instrumented.atz (`FILE_INSTRUMENTED`), is the same library counting what parsing costs (`conn_stats`): what
the tests import to check that cost; the library itself has no such counters.

Types:
- `conn` is a connection: a record `{stream, buf, state}` of an owned executor stream, an owned read buffer (`ex.buf`,
  the capacity `conn_new` was given: a head longer than it is refused) and the framing state (a box-llvm.atz box of a
  record, owned: freed with the connection); dropping a connection closes its stream. `conn_new(tcp, cap)` makes
  one over a connected or accepted stream (`cap` a usize; zero, a buffer no head fits, is `invalid`); `conn_ref`/
  `conn_mut` are lifetimes.atz's borrows of it, what the coroutines take.
- `deadline` arguments (u64, always the last) are absolute executor times (`ex.now()` in milliseconds): every wait on
  the peer inside a call ends there with `io {code: uv.e_timedout}`, whatever came before, so a request or a response
  has one deadline across its head and body.
- the heads are the protocol's (http-proto.atz), as the application reads and writes them: `t_Request` is
  `{method, target, version, headers}` and `t_Response` `{version, status, reason, headers}` (llvm records, owned
  through their fields; `status` a u16, 100..999 both ways, `reason` the text after it, empty when the status line has
  none). `bytes` is the owned byte vec text is (`bytes_ref`, `bytes_mut`; `bytes_new(())` an owned empty one: the
  vec's own `push`/`extend` fill it; an executor `ex.buf` is the same vec), `headers` the owned vec of headers
  `t_Header` (`{name, value}`, two owned `bytes`; `headers_ref`, `headers_mut`, `headers_new`), in order, the
  headers alone: the empty line ending a head on the wire is the codec's (http-proto.atz's presented header lines),
  never in the vec. A header is read in place (`lines.at(i).name`). `request_ref`/`response_ref` are the heads'
  shared borrows (lifetimes.atz), what the write coroutines take: the codec's lent root types.
- `error` is a union (an llvm exception; every coroutine throws it): `io {code}` (an executor status, i64:
  `uv.e_timedout` past the deadline, `uv.e_eof` when the peer ends the stream inside a head or a declared body,
  `uv.e_ai_*` when a name does not resolve, `uv.e_connrefused`, ...), `malformed {reason}` (what the peer sent is
  refused; `reason` a union, `malformed_reason`: `syntax {offset}` a head or chunk line the codec refuses (see
  http-proto.atz: a method or header name not a token, a control byte in a target, value or reason, a status not
  three digits or below 100, ...) or one it is short of bytes for once the terminator has arrived, `offset` (usize)
  where in it; `version` a request line whose version is well-formed, `HTTP/<digit>.<digit>`, with a major version
  other than 1 (what a server answers 505 to, RFC 9110 15.6.6: the codec refuses it as syntax, and the library then
  classifies the request line itself: the bytes after its second space up to CR); a version token that is not
  well-formed (`HTTP/1.`, `HTTP/11`, `HTTP/1.1x`, `http/1.1`) stays `syntax`; `host` a request's `Host` value that is not a
  `uri-host [":" port]` (RFC 9112 3.2, RFC 3986 3.2.2: an IP-literal of hex digits, `:` and `.` in brackets, or a
  reg-name of unreserved, sub-delims and pct-encoded bytes, then an optional `:` and digits); `framing` the framing
  the library refuses: a `Content-Length` that is not a decimal number fitting a u64 or a list of differing ones, a
  request without exactly one `Host` (none in HTTP/1.1, more than one in any version: RFC 9112 3.2), both
  `Transfer-Encoding` and `Content-Length` (request smuggling, RFC 9112 6.3), an HTTP/1.0 request with a
  `Transfer-Encoding` (RFC 9112 6.1: a 1.0 recipient cannot frame it), a request's `Transfer-Encoding` not ending in
  `chunked` or naming it twice (RFC 9112 6.3: its body cannot be framed), a response's naming `chunked` twice;
  `chunk` a chunk's data not followed by CRLF), `unsupported` (a request's `Transfer-Encoding` with a coding besides
  the final `chunked`: the library decodes none, and a server answers 501, RFC 9112 7), `too_large {what}` (more
  bytes than the connection's buffer holds before a terminator arrives; `what` an enumeration, `too_large_what`:
  `head` (a head: a server answers 431), `chunk_line`, `trailers`) and `invalid {offset}` (what the application
  asked that the library refuses: a head it built that the codec refuses to write, a header name or value with
  forbidden bytes (header injection), a status outside 100..999 (`offset` `none`: a write has no input position),
  the same framing refusals as `malformed` on a head it writes, a head read while the body before it is unfinished,
  a head written while the body before it is, a body write past the declared length, with no body declared or of a
  range outside its data, a body ended short of it, a `body_read` range of no bytes, a connection of no buffer);
  `error_<kind>` are the variants' constructors, `malformed_reason_<reason>` the reasons', `too_large_what_<what>`
  the enumeration's constants. Nothing the peer sends and nothing the application asks out of turn traps.

Coroutines (each but `connect` takes `conn: conn_mut` first and a deadline last; a coroutine is awaited in place by
its `call`, a plain call in the application's coroutine, `request_read.call(conn, deadline)`, which lends the
borrowed connection for the await):
- `request_read(conn, deadline)` -> `t_Request`: the next request head (empty lines before its request line are
  dropped, RFC 9112 2.2); its body's framing is recorded for `body_read` (`Transfer-Encoding` ending in `chunked`,
  else `Content-Length: n` with n > 0, else no body) and whether the peer allows the connection to serve another
  request after it (`conn_keep_alive`: HTTP/1.1 without a `close` in `Connection`, or HTTP/1.0 with a `keep-alive`
  and no `close` there; `Connection` read as a comma list of tokens, case-insensitive; never for a chunked HTTP/1.0
  message). Bytes already buffered past the previous body (a pipelined request) are read first. An HTTP/1.1 request
  with a body whose `Expect` lists `100-continue` (RFC 9110 10.1.1) is answered `HTTP/1.1 100 Continue` once, when
  the application first reads its body (`body_read`, `body_discard`) and no body bytes have arrived yet; a response
  the application writes before that answers the request instead (nothing is sent then, whenever the body is read).
- `response_read(conn, head_only, deadline)` -> `t_Response`: the next response head; `head_only` (i1) says the
  request was HEAD, so the response has no body whatever it declares, as a 1xx, 204 or 304 has none: such a head is
  returned bodiless (`body_read` yields `none` at once), and after a 1xx (an interim response: `100 Continue` when the
  request carried `Expect: 100-continue`, a 103, ...) the application calls `response_read` again for the final
  one, so a client sending `Expect` loops on 1xx. Else chunked when `Transfer-Encoding` ends in `chunked` (RFC 9112
  6.3; the codings before it, `gzip, chunked` say, are the application's: the body it reads is the chunked payload,
  undecoded), running until the peer closes when that header names codings without a final `chunked`, else of its
  `Content-Length`, else (neither header) running until close (the connection then not kept).
- `body_read(conn, buf, at, deadline)` -> an option of a usize: the next bytes of the current body copied into `buf`
  (an `ex.buf`, borrowed mutably) from `at` (usize) to its end: `some` of their count (never 0), `none` once the body
  is over (a chunked body's last chunk read and its trailers parsed and dropped), so a body is read in a loop until
  `none`; `at` not below the buffer's length is `invalid`. A peer closing inside a declared body is `io {code: uv.e_eof}`; a body running until close ends at
  the close.
- `body_discard(conn, deadline)`: the rest of the current body read and dropped (what an application not wanting a
  body, or the rest of one past its buffer, does before reading the next head).
- `request_write(conn, message, deadline)` and `response_write(conn, message, head_only, deadline)`: the head
  (`request_ref`/`response_ref`: borrowed, the application keeps it) serialized from the borrowed message by the
  codec's writer, the bytes it makes moving into the write (`ex.write_own`); the body framing for `body_write` is what the head's headers declare: a `Transfer-Encoding` ending in `chunked` (each
  `body_write` one chunk, `body_end` the last; the codings before it are the application's), else `Content-Length: n`
  (the writes must add up to `n` before `body_end`), else nothing (`head_only`, a 1xx, 204 or 304 status say so for
  a response whatever its headers). A body running until close is not framed here: write it with `ex.write` on the
  stream and shut it down.
- `body_write(conn, data, at, len, deadline)`: the `len` bytes of `data` (`bytes_ref`) from `at` (both usize) of the
  body, written in place (`ex.write_gather`: a chunk's size line, its data and CRLF as one write; what the stream
  does not take at once is copied), so they are free once the call returns (an empty chunked write sends nothing:
  the empty chunk ends a body). `body_end(conn, deadline)`: the body complete.
- `connect(host, port, cap, deadline)` -> `conn`: `host` (`bytes_ref`, a name or address; one holding a NUL is `io
  {code: uv.e_inval}`, the executor's refusal) and `port` (u16) resolved (`ex.resolve`, within the deadline), each
  address tried in order on a fresh TCP stream until one connects (the last failure's status is the `io` error when
  none does), the connection made with a buffer of `cap` (usize) bytes (zero `invalid`, before resolving).
- `shutdown(conn, deadline)`: the write side shut (`ex.shutdown`), a failure `io`. `drain(conn, deadline)`: what the
  peer still sends read and dropped until it ends its stream (what a connection whose write side is shut does
  before it is dropped, so the peer sees the whole response: closing with unread bytes resets the connection), with
  whatever was buffered; a failure (the deadline among them) `io`; the connection reads nothing more.
Heads are parsed in place: the codec reads the buffered bytes up to a head's terminator (an empty line; a chunk
line's CRLF) as a byte slice, once, after the terminator has arrived; the search for it resumes where the previous
one stopped, so a head arriving a byte at a time costs O(n).

Dependencies (indices are usize, texts byte vec borrows, comparisons ASCII case-insensitive): `conn_keep_alive(conn)`
(conn_ref -> i1), `body_done(conn)` (whether no body is left to read), `header_find(lines, name)` (headers_ref ->
`some` index of the first header with that name, `none` when none has it), `header_value_is(lines, i, text)`
(whether header `i`'s value is `text`), `header_value_u64(lines, i)` (header `i`'s value as a decimal number: an
option of a u64, `none` for a value that is not decimal digits fitting a u64; `i` an index `header_find` yielded: one
past the headers is a bug, it traps as the vec's `at` does), `header_has_token(lines, name, token)` (whether a header `name`'s
value, read as a comma list, holds the token), `text_eq(a, b)` (-> i1), `text_u64(a)` (the decimal number, an option
of a u64 as `header_value_u64`'s), `header(name, value)` (two owned `bytes`, taken -> a new `t_Header`); in the
instrumented build `conn_stats(conn)` (conn_ref -> `t_stats` `{parses, scanned}`, u64s: the codec's runs on the
connection and the buffer positions searched for a terminator).
"""

from ..core import values
from ..eco_mb import entry
from ..llvm.kit import Kit
from ..memory import box
from ..model import inarybay_llvm, themodel, themodel_llvm
from ..target_mb import (
    TargetLlvm,
    const_function_library_module,
    const_argument,
    library_coroutine_dependency,
    library_function_dependency,
    loc,
    xx,
)
from ..uv import tasks
from . import proto

FILE = "http.atz"

_TG = TargetLlvm()
# the module-level imports the constant function's body lowers in
IMPORTS = ["lib", "box", "union", "option", "enum", "vec", "lt", "tm", "tml", "ibl", "uv", "ex", "c", "values"]

ERROR_KINDS = {
    "io": [("code", "t_i64")],
    "malformed": [("reason", "malformed_reason")],
    "unsupported": [],
    "too_large": [("what", "too_large_what_t")],
    "invalid": [("offset", "t_option_usize")],
}
# why a message is `malformed` (`syntax` carries where in the head the codec stopped)
MALFORMED_REASONS = ["syntax", "version", "host", "framing", "chunk"]
# the framing state: what is buffered (positions in the read buffer), how far the search for the terminator of the
# head being read has come (`scan`, from `start`: the next position a terminator may begin at), the body being read
# (its mode, where a chunked one is (`read_chunk`) and what is left of a declared length or chunk), the body being
# written (its mode, what is left of a declared body: a count on the wire, u64 as a `Content-Length` or a chunk size
# is), whether the peer allows another message, whether the request read last expects `100 Continue` before its body
# (`expect`); and, in the instrumented build, what parsing has cost (`STATS`)
STATE = [
    ("start", "t_usize"),
    ("end", "t_usize"),
    ("scan", "t_usize"),
    ("read_mode", "read_mode_t"),
    ("read_chunk", "chunk_step_t"),
    ("read_left", "t_u64"),
    ("write_mode", "write_mode_t"),
    ("write_left", "t_u64"),
    ("keep_alive", "t_i1"),
    ("expect", "t_i1"),
]
# the enumerations (enum-llvm.atz; the first variant is a zeroed state's): how a body is read (none left), where a
# chunked body is, how a body is written, what a parsing loop's `more` asks of its next round (nothing, bytes (the
# stream may not end), bytes or the end), and what overran the buffer (`too_large`)
ENUMS = [
    ("read_mode", ["none", "length", "chunked", "until_close"]),
    ("chunk_step", ["head", "data", "crlf", "trailers"]),
    ("write_mode", ["none", "length", "chunked"]),
    ("more", ["none", "needed", "until_close"]),
    ("too_large_what", ["head", "chunk_line", "trailers"]),
]
# what each message a parsing loop reads is to `too_large`
TOO_LARGE_WHAT = {"request": "head", "response": "head", "chunk": "chunk_line", "trailers": "trailers"}
# what a head's headers say of its body: reading (`framing_request`, `framing_response`) the mode, the length a
# `Content-Length` declares, whether the connection may serve another message and whether `100 Continue` is expected;
# writing (`framing_write`) the mode and the length
FRAMING_READ = [("mode", "read_mode_t"), ("left", "t_u64"), ("keep_alive", "t_i1"), ("expect", "t_i1")]
FRAMING_WRITE = [("mode", "write_mode_t"), ("left", "t_u64")]
# what `list_count` finds in a header's comma list: its elements, those that are the token, whether the last one is
COUNTS = [("total", "t_usize"), ("matched", "t_usize"), ("last", "t_i1")]
# what parsing has cost on a connection (the instrumented build's `conn_stats`): the codec's runs (one per head, chunk
# line or trailer section, however its bytes arrived) and the positions searched for a terminator (each at most once)
STATS = [("parses", "t_u64"), ("scanned", "t_u64")]
# what `content_length` yields: no `Content-Length`, the one length declared (`n`), or one declared badly
LENGTH_KINDS = ["absent", "declared", "invalid"]
# the dependencies that fail (a framing header they refuse, a capacity of zero); the others are plain
THROWING = ["framing_request", "framing_response", "framing_write", "conn_new"]
TEXTS = [
    ("s_transfer_encoding", "transfer-encoding"),
    ("s_content_length", "content-length"),
    ("s_connection", "connection"),
    ("s_host", "host"),
    ("s_expect", "expect"),
    ("s_chunked", "chunked"),
    ("s_close", "close"),
    ("s_keep_alive", "keep-alive"),
    ("s_100_continue", "100-continue"),
    ("s_continue_line", "HTTP/1.1 100 Continue\r\n\r\n"),
    ("s_last_chunk", "0\r\n\r\n"),
    ("s_crlf", "\r\n"),
]
CRLF_LEN = 2
# a decimal number fits a u64 while it is below this before its last digit, or equal to it with that digit at most
# U64_MAX_LAST_DIGIT (18446744073709551615 = U64_MAX_DIV_10 * 10 + 5)
U64_MAX_DIV_10 = 1844674407370955161
U64_MAX_LAST_DIGIT = 5
# a version as the codec reads it: `HTTP/1.<digit>`; a well-formed one is `HTTP/<digit>.<digit>`, its major digit at
# VERSION_MAJOR_AT and its minor at VERSION_MINOR_AT
VERSION_PREFIX = "HTTP/"
VERSION_LEN = 8
VERSION_MAJOR_AT = 5
VERSION_MINOR_AT = 7
# the heads the application reads and writes (the codec's chunk lines and trailers are the library's own)
PUBLIC_MODEL_TYPES = ["Request", "Response", "Header"]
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
    "drain",
    "connect",
]
# the module of each build: the library, and the instrumented one the tests import (`conn_stats` besides)
FILE_INSTRUMENTED = "http-instrumented.atz"


def lib_body(builder, instrumented):
    """The statements of `lib`'s body and the names of the record it yields; `instrumented`, the parsing cost counted
    (`STATS`) and yielded (`conn_stats`)."""
    k = Kit(builder, 1)
    io = tasks.Io(builder, k)
    v = builder.use
    let = builder.let
    x = [let(n, builder.lower(v(n))) for n in IMPORTS]
    x.append(let("llvm", v("lib")))
    obj = lambda *path: ("obj", builder.lower(builder.field(v(path[0]), *path[1:], "type")))  # noqa: E731
    spec = [
        ("graph", obj("tml", "graph")),
        ("codec", obj("ibl", "codec")),
        ("lists", ("map", obj("tml", "vecinfo"))),
        ("types", ("map", "type")),
        ("handles", ("map", obj("tm", "handle"))),
    ]
    x += const_argument(builder, "http.lib", builder.field(v("arg"), "argument"), ("rec", spec), "st", "setup")
    st = v("st")
    for name in ["i1", "u8", "u16", "i32", "i64", "u64", "usize", "void", "unit"]:
        x.append(let("t_" + name, builder.field(v("lib"), name)))
    x.append(let("t_pv", k.ptr_t("t_void")))
    x.append(let("t_pu8", k.ptr_t("t_u8")))
    # a byte slice (a view: what the codec reads, a gather write's range, the library's own texts compared)
    x.append(let("t_span", builder.field(v("ex"), "span")))
    x.append(let("span_of", builder.field(v("ex"), "span_of")))
    # a position that may be absent (a header's index, an error's offset), a number that may be (a decimal header)
    for name in ["usize", "u64"]:
        x.append(let("option_" + name, builder.call(builder.field(v("option"), "type"), v("t_" + name))))
        x.append(let("t_option_" + name, builder.field(v("option_" + name), "type")))
    # a gather write's ranges: a vec of spans the connection keeps (cleared and filled per write, its slice given to
    # `ex.write_gather`: no allocation after `conn_new`)
    x.append(let("spans_r", builder.call(builder.field(v("vec"), "type"), v("t_span"))))
    x.append(let("spans_vec", builder.field(v("spans_r"), "type")))
    x.append(let("spans_new", builder.field(v("spans_r"), "new")))
    x.append(let("err_t", builder.field(v("ibl"), "error", "type")))
    x.append(let("graph", builder.field(st, "graph")))
    x.append(let("codec", builder.field(st, "codec")))
    for name in proto.MODEL_TYPES:
        x.append(let("t_" + name, builder.call_method(builder.field(st, "types"), "get", builder.string(name))))
    # the heads' borrows: the codec's lent root types (what its `write` takes: the message is serialized from them)
    for name in ["request", "response"]:
        x.append(let(name + "_ref", builder.call_method(v("codec"), "wval", builder.string(name))))
    for name, info in [
        ("bytes", builder.call_method_no_argument(v("graph"), "bytes")),
        ("headers", builder.call_method(builder.field(st, "lists"), "get", builder.string("headers"))),
    ]:
        x.append(let(name + "_r", info))
        for part in ["type", "ref", "mut", "new"]:
            x.append(let(f"{name}_{part}", builder.call_method_no_argument(v(name + "_r"), part)))
        x.append(let(name, v(name + "_type")))
    for name in ["stream", "stream_ref", "buf", "buf_mut", "addrs", "addrs_ref"]:
        x.append(let(name, builder.field(v("ex"), name)))
    for name, text in TEXTS:
        k.text(x, name, text)
    # the enumerations: `<name>_t` the type, `<name>_<variant>` each constant's constructor
    for name, variants in ENUMS:
        x.append(
            let(
                name,
                builder.call(builder.field(v("enum"), "type"), builder.tuple(*[builder.string(n) for n in variants])),
            )
        )
        x.append(let(name + "_t", builder.field(v(name), "type")))
        for variant in variants:
            x.append(
                let(
                    f"{name}_{variant}",
                    builder.call_method(builder.field(v(name), "make"), "get", builder.string(variant)),
                )
            )

    def union_lets(name, payloads):
        """Statements: the union `name` of the (variant, payload type binding) `payloads` (the unit for a variant
        without one): `name` its type, `<name>_<variant>` each constructor."""
        x.append(
            let(
                name + "_decl",
                builder.call(
                    builder.field(v("union"), "declare"), builder.tuple(*[builder.string(kd) for kd, _ in payloads])
                ),
            )
        )
        x.append(
            let(
                name + "_union",
                builder.call(
                    builder.field(v("union"), "impl"),
                    builder.record(
                        entry("union", builder.field(v(name + "_decl"), "raw")),
                        entry("payloads", builder.record(*[entry(kd, v(t_ or "t_unit")) for kd, t_ in payloads])),
                    ),
                ),
            )
        )
        x.append(let(name, builder.field(v(name + "_union"), "type")))
        for kd, _ in payloads:
            x.append(
                let(
                    f"{name}_{kd}",
                    builder.call(builder.field(builder.field(v(name + "_union"), "make"), "get"), builder.string(kd)),
                )
            )

    # the error: `malformed`'s reason first (its `syntax` payload a record of the offset)
    x.append(
        let(
            "malformed_syntax_t",
            builder.call(builder.field(v("lib"), "record"), builder.record(entry("offset", v("t_usize")))),
        )
    )
    union_lets("malformed_reason", [(r, "malformed_syntax_t" if r == "syntax" else None) for r in MALFORMED_REASONS])
    for kind, fields in ERROR_KINDS.items():
        if fields:
            x.append(
                let(
                    "error_payload_" + kind,
                    builder.call(
                        builder.field(v("lib"), "record"), builder.record(*[entry(n, v(t_)) for n, t_ in fields])
                    ),
                )
            )
    union_lets("error", [(kind, "error_payload_" + kind if fields else None) for kind, fields in ERROR_KINDS.items()])
    # what `content_length` yields
    x.append(
        let(
            "length_declared_t", builder.call(builder.field(v("lib"), "record"), builder.record(entry("n", v("t_u64"))))
        )
    )
    union_lets("t_length", [(kd, "length_declared_t" if kd == "declared" else None) for kd in LENGTH_KINDS])
    # the framing state (boxed: owned by the connection, freed with it), what a head's framing says, what a comma
    # list holds, the connection
    records = [
        ("t_state", STATE + (STATS if instrumented else [])),
        ("t_framing_read", FRAMING_READ),
        ("t_framing_write", FRAMING_WRITE),
        ("t_counts", COUNTS),
    ]
    if instrumented:
        records.append(("t_stats", STATS))
    for name, fields in records:
        x.append(
            let(
                name,
                builder.call(builder.field(v("lib"), "record"), builder.record(*[entry(n, v(t_)) for n, t_ in fields])),
            )
        )
    x.append(let("state_box", builder.call(builder.field(v("box"), "type"), v("t_state"))))
    x.append(let("state_t", builder.field(v("state_box"), "type")))
    x.append(let("state_new", builder.field(v("state_box"), "new")))
    x.append(
        let(
            "conn",
            builder.call(
                builder.field(v("lib"), "record"),
                builder.record(
                    entry("stream", v("stream")),
                    entry("buf", v("buf")),
                    entry("state", v("state_t")),
                    entry("spans", v("spans_vec")),
                ),
            ),
        )
    )
    for part, fn in [("conn_ref", "ref"), ("conn_mut", "mut")]:
        x.append(
            let(
                part,
                builder.call(
                    builder.lower(builder.field(v("lt"), fn)),
                    builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), entry("type", v("conn"))),
                ),
            )
        )

    # --- in bodies ---
    def u64(n):
        return k.num(n, "t_u64")

    def usize(n):
        return k.num(n, "t_usize")

    def i64(n):
        return k.num(n, "t_i64")

    def true():
        return builder.module_builder.as_(builder.boolean(True), k.lo("t_i1"))

    def false():
        return builder.module_builder.as_(builder.boolean(False), k.lo("t_i1"))

    def and_(a, b):
        """`a` and `b`, `b` evaluated only when `a` holds."""
        return builder.if_else(a, b, false())

    def or_(a, b):
        """`a` or `b`, `b` evaluated only when `a` does not hold."""
        return builder.if_else(a, true(), b)

    def both(a, b):
        """`a` and `b`, both evaluated (comparisons that are safe either way: smaller code than `and_`)."""
        return builder.module_builder.operator_and(a, b)

    def either(a, b):
        """`a` or `b`, both evaluated."""
        return builder.module_builder.operator_or(a, b)

    def enum_const(name, variant):
        """The constant `variant` of the enumeration `name` (`ENUMS`)."""
        return builder.call(k.lo(f"{name}_{variant}"), builder.tuple())

    def rm(variant):
        return enum_const("read_mode", variant)

    def cs(variant):
        return enum_const("chunk_step", variant)

    def wm(variant):
        return enum_const("write_mode", variant)

    def more(variant):
        return enum_const("more", variant)

    def tlw(variant):
        return enum_const("too_large_what", variant)

    def some_of(prim, x):
        """`some` of `x` (`t_option_<prim>`)."""
        return builder.call(builder.field(k.lo("option_" + prim), "some"), x)

    def none_of(prim):
        return builder.call(builder.field(k.lo("option_" + prim), "none"), builder.tuple())

    def some_u(x):
        return some_of("usize", x)

    def none_u():
        return none_of("usize")

    def found(opt):
        """Whether the option `opt` holds a value (i1)."""
        return builder.match_of(opt, "__found", None, entry("some", true()), entry("none", false()))

    def payload(fields):
        """A variant's payload: the record of `fields` (name to expression), the empty tuple for none."""
        return builder.record(*[entry(n, val) for n, val in fields.items()]) if fields else builder.tuple()

    def throw(kind, **fields):
        return builder.call(k.lof("lib", "throw"), builder.call(k.lo("error_" + kind), payload(fields)))

    def malformed(reason, **fields):
        """Statement: what the peer sent is refused for `reason` (`MALFORMED_REASONS`; `syntax` over `offset`)."""
        return throw("malformed", reason=builder.call(k.lo("malformed_reason_" + reason), payload(fields)))

    def misuse():
        """Statement: what the application asked is refused (`invalid`, no input position)."""
        return throw("invalid", offset=none_u())

    def kon(name):
        return k.lof("uv", name)

    def stream():
        return builder.field(v("conn"), "stream")

    def buffer():
        return builder.field(v("conn"), "buf")

    def st(name):
        """The place of the field `name` of the connection `conn`'s framing state (in its box)."""
        return builder.field(
            builder.call(builder.field(builder.field(v("conn"), "state"), "get"), builder.tuple()), name
        )

    def blen(b):
        """The byte count of the byte vec `b`, a usize."""
        return k.num(builder.field(b, "len"), "t_usize")

    def slen(s):
        """The byte count of the byte slice `s`, a usize."""
        return k.num(builder.field(s, "len"), "t_usize")

    def span_bytes(b):
        """The bytes of the byte vec `b` as a byte slice (the vec's slice: the span type)."""
        return builder.call(builder.field(b, "slice"), builder.tuple())

    def sub(s, from_, to):
        """The byte slice `s` from `from_` up to `to` (usizes; out of its range traps)."""
        return builder.call(builder.field(s, "sub"), builder.tuple(from_, to))

    def buffered(from_, to):
        """The connection's read buffer from `from_` up to `to` (positions in it) as a byte slice."""
        return sub(span_bytes(buffer()), from_, to)

    def unread():
        return k.sub(st("end"), st("start"))

    def remaining():
        """What is left until the deadline `deadline` (an absolute executor time, `ex.now()`'s u64 milliseconds): 0
        past it, so a wait given it times out at once."""
        now = io.ex("now", builder.tuple())
        return builder.if_else(k.ge(now, v("deadline")), u64(0), k.sub(v("deadline"), now))

    def timed(op):
        return io.ex("timeout", op, remaining())

    def min_(a, b):
        return builder.if_else(k.lt(a, b), a, b)

    def wire(n):
        """The byte count `n` (a usize) as a count on the wire (u64, what is left of a declared body): lossless, a
        usize being at most 64 bits."""
        return k.numc(n, "t_u64")

    def at(s, i):
        """The byte `i` of the byte vec or slice `s` (its `at`: out of range traps)."""
        return builder.call(builder.field(s, "at"), i)

    def lower(x):
        """The byte `x` (u8) with an ASCII capital made small."""
        return builder.if_else(
            both(k.ge(x, builder.number(ord("A"))), k.le(x, builder.number(ord("Z")))), k.add(x, k.num(32, "t_u8")), x
        )

    def blank(x):
        return either(k.eq(x, builder.number(ord(" "))), k.eq(x, builder.number(ord("\t"))))

    def incr(name):
        return k.set(v(name), k.add(v(name), builder.number(1)))

    def span_text(name):
        """The text dependency `name`'s bytes (no NUL) as a byte slice (the slice's constructing cast over the
        constant's pointer and length)."""
        return builder.module_builder.as_(builder.tuple(k.cstr(name), k.num(k.clen(name), "t_usize")), k.lo("span_of"))

    def codec_read(prefix, src):
        return builder.call(
            builder.lower(builder.field(v("ibl"), "read")), builder.tuple(k.lo("codec"), builder.string(prefix), src)
        )

    def codec_write(prefix, value):
        """The message `prefix` written over `value` (an expression over a binding: the writer lends it): a new
        owned byte vec; the codec's refusal is `invalid`."""
        return builder.module_builder.try_catch_finally(
            builder.call(
                builder.lower(builder.field(v("ibl"), "write")),
                builder.tuple(k.lo("codec"), builder.string(prefix), value),
            ),
            # a write error has no input position
            ("__we", k.lo("err_t"), misuse()),
            None,
        )

    def gather_write(*spans):
        """Statements: the byte slices `spans` written to the connection's stream as one write (`ex.write_gather`
        over the connection's span vec, filled anew: what the stream does not take at once is copied, so nothing is
        held past the call), a failure thrown."""
        spans_vec = builder.field(v("conn"), "spans")
        return [
            k.m(spans_vec, "clear"),
            *[k.m(spans_vec, "push", span) for span in spans],
            let("__ws", io.await_op(timed(io.ex("write_gather", stream(), k.m(spans_vec, "slice"))))),
            k.if_(k.lt(v("__ws"), builder.number(0)), throw("io", code=v("__ws"))),
        ]

    def text_write(name):
        """Statements: the text dependency `name` written to the connection's stream (in place), a failure thrown."""
        return gather_write(span_text(name))

    # --- dependencies ---
    def dep(name, params, types, ret, *stmts):
        """A function dependency, throwing `error` when it is one that can fail (`THROWING`)."""
        sig = [entry("params", builder.tuple(*[v(t_) for t_ in types])), entry("ret", v(ret))]
        if name in THROWING:
            fn_t = builder.call(builder.field(v("lib"), "fn_throws"), builder.record(*sig, entry("throws", v("error"))))
        else:
            fn_t = builder.call(builder.field(v("lib"), "fn"), builder.record(*sig))
        x.append(let(name + "_fn_t", fn_t))
        library_function_dependency(
            builder,
            x,
            "lib",
            name,
            params,
            v(name + "_fn_t"),
            builder.module_builder.labeled("fn", builder.sequence(*stmts)),
        )

    def loop_over(label, var, start, limit, *stmts):
        """`var` from `start` while below `limit`, `stmts` each round."""
        return builder.sequence(
            let(var, start),
            k.loop(label, k.if_(k.ge(v(var), limit), k.brk(label)), *stmts, incr(var)),
        )

    def loop_i(label, limit, *stmts):
        """`i` from 0 (usize) while below `limit`, `stmts` each round."""
        return loop_over(label, "i", usize(0), limit, *stmts)

    def text_is(a, b):
        """Whether the byte vec `a` (a place: a text, a header's name or value) is the byte slice `b`, ASCII
        case-insensitive."""
        return k.call("range_eq", span_bytes(a), b)

    # range_eq(a, b): whether the byte slices `a` and `b` hold the same bytes, case-insensitive
    dep(
        "range_eq",
        ["a", "b"],
        ["t_span", "t_span"],
        "t_i1",
        let("count", slen(v("b"))),
        k.if_(k.ne(slen(v("a")), v("count")), k.ret(false())),
        loop_i("cmp", v("count"), k.if_(k.ne(lower(at(v("a"), v("i"))), lower(at(v("b"), v("i")))), k.ret(false()))),
        k.ret(true()),
    )
    dep("text_eq", ["a", "b"], ["bytes_ref", "bytes_ref"], "t_i1", k.ret(text_is(v("a"), span_bytes(v("b")))))

    def header_at(i):
        """The header `i` of the headers `lines`, in place."""
        return at(v("lines"), i)

    # header_index(lines, name): the first header named the byte slice `name`
    dep(
        "header_index",
        ["lines", "name"],
        ["headers_ref", "t_span"],
        "t_option_usize",
        loop_i(
            "find",
            builder.field(v("lines"), "len"),
            k.if_(text_is(builder.field(header_at(v("i")), "name"), v("name")), k.ret(some_u(v("i")))),
        ),
        k.ret(none_u()),
    )
    dep(
        "header_find",
        ["lines", "name"],
        ["headers_ref", "bytes_ref"],
        "t_option_usize",
        k.ret(k.call("header_index", v("lines"), span_bytes(v("name")))),
    )

    def header_values(name, *stmts):
        """A loop over the headers `lines` named by the byte slice `name`: `stmts` over `value` (the value's bytes, a
        byte slice) and `count` (their number, usize)."""
        return loop_over(
            "fields",
            "field_i",
            usize(0),
            builder.field(v("lines"), "len"),
            k.if_(
                text_is(builder.field(header_at(v("field_i")), "name"), name),
                let("value", span_bytes(builder.field(header_at(v("field_i")), "value"))),
                let("count", slen(v("value"))),
                *stmts,
            ),
        )

    def val_at(j):
        """The byte `j` of the value `header_values` is at."""
        return at(v("value"), j)

    # list_count(lines, name, token): the elements of the comma lists the headers `name` hold (RFC 9110 5.6.1: empty
    # ones dropped, each trimmed of spaces and tabs), how many of them are `token` (case-insensitive) and whether the
    # last one is; both byte slices
    dep(
        "list_count",
        ["lines", "name", "token"],
        ["headers_ref", "t_span", "t_span"],
        "t_counts",
        let("total", usize(0)),
        let("matched", usize(0)),
        let("last", false()),
        header_values(
            v("name"),
            let("from", usize(0)),
            loop_over(
                "elems",
                "j",
                usize(0),
                k.add(v("count"), builder.number(1)),
                k.if_(
                    or_(k.eq(v("j"), v("count")), k.eq(val_at(v("j")), builder.number(ord(",")))),
                    let("first", v("from")),
                    let("past", v("j")),
                    k.loop(
                        "lead",
                        k.if_(or_(k.ge(v("first"), v("past")), builder.not_(blank(val_at(v("first"))))), k.brk("lead")),
                        incr("first"),
                    ),
                    k.loop(
                        "trail",
                        k.if_(
                            or_(
                                k.ge(v("first"), v("past")),
                                builder.not_(blank(val_at(k.sub(v("past"), builder.number(1))))),
                            ),
                            k.brk("trail"),
                        ),
                        k.set(v("past"), k.sub(v("past"), builder.number(1))),
                    ),
                    k.if_(
                        k.gt(v("past"), v("first")),
                        incr("total"),
                        k.set(v("last"), k.call("range_eq", sub(v("value"), v("first"), v("past")), v("token"))),
                        k.if_(v("last"), incr("matched")),
                    ),
                    k.set(v("from"), k.add(v("j"), builder.number(1))),
                ),
            ),
        ),
        k.ret(
            builder.module_builder.as_(
                builder.record(entry("total", v("total")), entry("matched", v("matched")), entry("last", v("last"))),
                k.lo("t_counts"),
            )
        ),
    )

    def listed(name, token):
        """Whether a header named by the byte slice `name` lists the byte slice `token` (`list_count`)."""
        return k.gt(builder.field(k.call("list_count", v("lines"), name, token), "matched"), builder.number(0))

    dep(
        "header_has_token",
        ["lines", "name", "token"],
        ["headers_ref", "bytes_ref", "bytes_ref"],
        "t_i1",
        k.ret(listed(span_bytes(v("name")), span_bytes(v("token")))),
    )

    def between(x, lo, hi):
        """Whether the byte `x` is from the character `lo` to `hi`, both included."""
        return both(k.ge(x, builder.number(ord(lo))), k.le(x, builder.number(ord(hi))))

    def digit(d):
        return between(d, "0", "9")

    def length(kind, *fields):
        """A `t_length` of `kind` (`LENGTH_KINDS`) over `fields`."""
        payload = (
            builder.module_builder.as_(builder.record(*fields), k.lo("length_declared_t"))
            if fields
            else builder.tuple()
        )
        return builder.call(k.lo("t_length_" + kind), payload)

    def invalid_length():
        return k.ret(length("invalid"))

    def digit_pushed(d, refuse):
        """Statements: the decimal number `num` (u64) grown by the digit byte `d` (u8), the statement `refuse` (it
        leaves) when the result would not fit a u64."""
        return [
            let("dv", k.sub(k.numc(d, "t_u64"), builder.number(ord("0")))),
            k.if_(
                either(
                    k.gt(v("num"), u64(U64_MAX_DIV_10)),
                    both(k.eq(v("num"), u64(U64_MAX_DIV_10)), k.gt(v("dv"), builder.number(U64_MAX_LAST_DIGIT))),
                ),
                refuse,
            ),
            k.set(v("num"), k.add(k.mul(v("num"), builder.number(10)), v("dv"))),
        ]

    # content_length(lines): the length the `Content-Length` headers declare: each a comma list of decimal numbers
    # (RFC 9110 8.6), all the same; `absent` without one, `invalid` for anything else (an empty or non-decimal
    # element, differing numbers, one not fitting a u64)
    dep(
        "content_length",
        ["lines"],
        ["headers_ref"],
        "t_length",
        let("found", length("absent")),
        header_values(
            span_text("s_content_length"),
            let("num", u64(0)),
            let("digits", usize(0)),
            let("after", false()),
            loop_over(
                "elems",
                "j",
                usize(0),
                k.add(v("count"), builder.number(1)),
                k.if_else(
                    or_(k.eq(v("j"), v("count")), k.eq(val_at(v("j")), builder.number(ord(",")))),
                    builder.sequence(
                        k.if_(k.eq(v("digits"), builder.number(0)), invalid_length()),
                        builder.match_of(
                            v("found"),
                            "__len",
                            builder.sequence(),
                            entry("declared", k.if_(k.ne(builder.field(v("__len"), "n"), v("num")), invalid_length())),
                        ),
                        k.set(v("found"), length("declared", entry("n", v("num")))),
                        k.set(v("num"), u64(0)),
                        k.set(v("digits"), usize(0)),
                        k.set(v("after"), false()),
                    ),
                    builder.sequence(
                        let("d", val_at(v("j"))),
                        k.if_else(
                            blank(v("d")),
                            k.if_(k.gt(v("digits"), builder.number(0)), k.set(v("after"), true())),
                            builder.sequence(
                                k.if_(either(builder.not_(digit(v("d"))), v("after")), invalid_length()),
                                *digit_pushed(v("d"), invalid_length()),
                                incr("digits"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        k.ret(v("found")),
    )
    # digits_u64(s): the byte slice `s` as a decimal number: `some`, `none` for no digits, anything but digits or a
    # number not fitting a u64
    dep(
        "digits_u64",
        ["s"],
        ["t_span"],
        "t_option_u64",
        let("num", u64(0)),
        let("count", slen(v("s"))),
        k.if_(k.eq(v("count"), builder.number(0)), k.ret(none_of("u64"))),
        loop_i(
            "digits",
            v("count"),
            let("d", at(v("s"), v("i"))),
            k.if_(builder.not_(digit(v("d"))), k.ret(none_of("u64"))),
            *digit_pushed(v("d"), k.ret(none_of("u64"))),
        ),
        k.ret(some_of("u64", v("num"))),
    )
    dep("text_u64", ["a"], ["bytes_ref"], "t_option_u64", k.ret(k.call("digits_u64", span_bytes(v("a")))))

    def crlf_at(i):
        return both(
            k.eq(at(v("s"), i), builder.number(ord("\r"))),
            k.eq(at(v("s"), k.add(i, builder.number(1))), builder.number(ord("\n"))),
        )

    # terminator_find(s, from, empty): the end of the first terminator starting at or past `from` within the byte
    # slice `s` (`some` of the length of what it ends, a usize), `none` when there is none yet: a CRLF; with `empty`,
    # the CRLF of an empty line (one at the start, or one right after another CRLF): a head's or a trailer section's
    # end. Each position from `from` is looked at once (a caller searches from where the last search stopped, the
    # length less one, as the bytes arrive).
    dep(
        "terminator_find",
        ["s", "from", "empty"],
        ["t_span", "t_usize", "t_i1"],
        "t_option_usize",
        let("len", slen(v("s"))),
        let("i", v("from")),
        k.loop(
            "scan",
            k.if_(k.gt(k.add(v("i"), builder.number(CRLF_LEN)), v("len")), k.ret(none_u())),
            k.if_(
                crlf_at(v("i")),
                k.if_(builder.not_(v("empty")), k.ret(some_u(k.add(v("i"), builder.number(CRLF_LEN))))),
                k.if_(k.eq(v("i"), builder.number(0)), k.ret(some_u(usize(CRLF_LEN)))),
                k.if_(
                    k.ge(v("i"), builder.number(CRLF_LEN)),
                    k.if_(
                        crlf_at(k.sub(v("i"), builder.number(CRLF_LEN))),
                        k.ret(some_u(k.add(v("i"), builder.number(CRLF_LEN)))),
                    ),
                ),
            ),
            incr("i"),
        ),
    )

    # header(name, value): a new header of two owned byte vecs (taken)
    dep(
        "header",
        ["name", "value"],
        ["bytes", "bytes"],
        "t_Header",
        k.ret(
            builder.module_builder.as_(
                builder.record(
                    entry("name", builder.call_method_no_argument(v("name"), "move")),
                    entry("value", builder.call_method_no_argument(v("value"), "move")),
                ),
                k.lo("t_Header"),
            )
        ),
    )
    dep(
        "header_value_is",
        ["lines", "i", "text"],
        ["headers_ref", "t_usize", "bytes_ref"],
        "t_i1",
        k.ret(text_is(builder.field(header_at(v("i")), "value"), span_bytes(v("text")))),
    )
    dep(
        "header_value_u64",
        ["lines", "i"],
        ["headers_ref", "t_usize"],
        "t_option_u64",
        k.ret(k.call("digits_u64", span_bytes(builder.field(header_at(v("i")), "value")))),
    )
    dep(
        "conn_new",
        ["tcp", "cap"],
        ["stream", "t_usize"],
        "conn",
        # a buffer of no bytes could hold no head
        k.if_(k.eq(v("cap"), builder.number(0)), misuse()),
        k.ret(
            builder.module_builder.as_(
                builder.record(
                    entry("stream", v("tcp")),
                    entry("buf", io.ex("buf_new", v("cap"))),
                    entry(
                        "state", builder.call(k.lo("state_new"), builder.call(k.lof("values", "zero"), k.lo("t_state")))
                    ),
                    entry("spans", builder.call(k.lo("spans_new"), builder.tuple())),
                ),
                k.lo("conn"),
            )
        ),
    )
    # (the field's place read as a value: a dependency's result is its own)
    dep(
        "conn_keep_alive",
        ["conn"],
        ["conn_ref"],
        "t_i1",
        k.ret(builder.module_builder.as_(st("keep_alive"), k.lo("t_i1"))),
    )
    if instrumented:
        dep(
            "conn_stats",
            ["conn"],
            ["conn_ref"],
            "t_stats",
            k.ret(builder.module_builder.as_(builder.record(*[entry(n, st(n)) for n, _ in STATS]), k.lo("t_stats"))),
        )
    dep("body_done", ["conn"], ["conn_ref"], "t_i1", k.ret(k.eq(st("read_mode"), rm("none"))))

    def length_let(refuse):
        """Statements over the headers `lines`: `length` (an option of a u64) the `Content-Length` they declare, `none`
        without one; one declared badly (not one decimal number) is the statement `refuse` (a throw: that arm yields
        nothing)."""
        return [
            let(
                "length",
                builder.match_of(
                    k.call("content_length", v("lines")),
                    "__cl",
                    None,
                    entry("absent", none_of("u64")),
                    entry("declared", some_of("u64", builder.field(v("__cl"), "n"))),
                    entry("invalid", refuse),
                ),
            )
        ]

    def transfer_coded(refuse, *stmts):
        """Statement: when the headers `lines` hold a `Transfer-Encoding`, `stmts` over `codings` (`list_count` of
        `chunked` in it), a `Content-Length` beside it `refuse`d first (RFC 9112 6.3: a message with both is refused,
        never one of them believed)."""
        return k.if_(
            found(k.call("header_index", v("lines"), span_text("s_transfer_encoding"))),
            k.if_(found(v("length")), refuse),
            let("codings", k.call("list_count", v("lines"), span_text("s_transfer_encoding"), span_text("s_chunked"))),
            *stmts,
        )

    def chunked_final():
        """Whether `codings` has `chunked` once, as its final coding (RFC 9112 6.3: what makes a message chunked)."""
        return both(
            builder.field(v("codings"), "last"), k.eq(builder.field(v("codings"), "matched"), builder.number(1))
        )

    def declared(*stmts):
        """Statement: `stmts` over `n` (u64) when `length` (`length_let`) holds a `Content-Length`."""
        return builder.match_of(
            v("length"), "n", None, entry("some", builder.sequence(*stmts)), entry("none", builder.sequence())
        )

    def connection_has(token):
        return listed(span_text("s_connection"), span_text(token))

    def version_let():
        """Statement: `version_1_0`, whether the message's `version` (`HTTP/1.<digit>`: the codec checks) is 1.0."""
        return let("version_1_0", k.eq(at(v("version"), usize(VERSION_MINOR_AT)), builder.number(ord("0"))))

    def keep_alive_let():
        """Statements: `keep_alive`, whether the connection stays open after the message whose read `mode` and
        `version_1_0` these are: HTTP/1.1 unless `Connection` lists `close`; HTTP/1.0 only when it lists `keep-alive`
        and not `close`; never after a body running until close, nor a chunked HTTP/1.0 one (RFC 9112 6.1)."""
        return [
            # 1.0 closes unless asked, later versions keep unless asked
            let(
                "keep_alive",
                builder.if_else(
                    connection_has("s_close"),
                    false(),
                    builder.if_else(v("version_1_0"), connection_has("s_keep_alive"), true()),
                ),
            ),
            k.if_(
                either(k.eq(v("mode"), rm("until_close")), both(v("version_1_0"), k.eq(v("mode"), rm("chunked")))),
                k.set(v("keep_alive"), false()),
            ),
        ]

    def framed_read():
        """The `t_framing_read` of the locals `mode`, `left`, `keep_alive` and `expect`, returned."""
        return k.ret(
            builder.module_builder.as_(
                builder.record(*[entry(n, v(n)) for n, _ in FRAMING_READ]),
                k.lo("t_framing_read"),
            )
        )

    def length_read(n):
        """Statements: a declared body of `n` (u64) bytes to read: none when 0."""
        return [
            k.set(v("left"), n),
            k.set(v("mode"), builder.if_else(k.eq(n, builder.number(0)), rm("none"), rm("length"))),
        ]

    def byte_in(x, chars):
        """Whether the byte `x` is one of the Python string `chars`."""
        cond = k.eq(x, builder.number(ord(chars[0])))
        for ch in chars[1:]:
            cond = either(cond, k.eq(x, builder.number(ord(ch))))
        return cond

    def alpha(x):
        return either(between(x, "a", "z"), between(x, "A", "Z"))

    def hex_digit(x):
        return either(digit(x), either(between(x, "a", "f"), between(x, "A", "F")))

    # host_valid(s): whether the byte slice `s` is a `uri-host [":" port]` (RFC 9112 3.2; RFC 3986 3.2.2-3.2.3): an
    # IP-literal (`[`, hex digits, `:` and `.`, `]`) or a reg-name (unreserved, sub-delims and pct-encoded bytes, as
    # many as there are: empty included), then nothing or `:` and digits (as many as there are)
    dep(
        "host_valid",
        ["s"],
        ["t_span"],
        "t_i1",
        let("n", slen(v("s"))),
        let("i", usize(0)),
        k.if_else(
            both(k.gt(v("n"), builder.number(0)), k.eq(at(v("s"), usize(0)), builder.number(ord("[")))),
            builder.sequence(
                k.set(v("i"), usize(1)),
                k.loop(
                    "literal",
                    k.if_(k.ge(v("i"), v("n")), k.ret(false())),
                    k.if_(k.eq(at(v("s"), v("i")), builder.number(ord("]"))), k.brk("literal")),
                    k.if_(
                        builder.not_(either(hex_digit(at(v("s"), v("i"))), byte_in(at(v("s"), v("i")), ":."))),
                        k.ret(false()),
                    ),
                    incr("i"),
                ),
                # the literal has at least one byte between the brackets, and the closing one is passed
                k.if_(k.eq(v("i"), builder.number(1)), k.ret(false())),
                incr("i"),
            ),
            k.loop(
                "name",
                k.if_(k.ge(v("i"), v("n")), k.brk("name")),
                let("b", at(v("s"), v("i"))),
                k.if_(k.eq(v("b"), builder.number(ord(":"))), k.brk("name")),
                k.if_else(
                    k.eq(v("b"), builder.number(ord("%"))),
                    builder.sequence(
                        k.if_(k.gt(k.add(v("i"), builder.number(3)), v("n")), k.ret(false())),
                        k.if_(
                            builder.not_(
                                both(
                                    hex_digit(at(v("s"), k.add(v("i"), builder.number(1)))),
                                    hex_digit(at(v("s"), k.add(v("i"), builder.number(2)))),
                                )
                            ),
                            k.ret(false()),
                        ),
                        k.set(v("i"), k.add(v("i"), builder.number(3))),
                    ),
                    builder.sequence(
                        k.if_(
                            builder.not_(
                                either(either(alpha(v("b")), digit(v("b"))), byte_in(v("b"), "-._~!$&'()*+,;="))
                            ),
                            k.ret(false()),
                        ),
                        incr("i"),
                    ),
                ),
            ),
        ),
        # what follows the host is nothing, or a port: `:` and digits
        k.if_(k.ge(v("i"), v("n")), k.ret(true())),
        k.if_(k.ne(at(v("s"), v("i")), builder.number(ord(":"))), k.ret(false())),
        incr("i"),
        k.loop(
            "port",
            k.if_(k.ge(v("i"), v("n")), k.ret(true())),
            k.if_(builder.not_(digit(at(v("s"), v("i")))), k.ret(false())),
            incr("i"),
        ),
    )

    # a request has exactly one `Host` (RFC 9112 3.2): none is refused in HTTP/1.1, more than one in any version, one
    # whose value is not a `uri-host [":" port]` too (`host_valid`); an HTTP/1.0 request with a `Transfer-Encoding`
    # is refused (RFC 9112 6.1: a 1.0 recipient cannot frame it); its body is chunked (`Transfer-Encoding` ending in
    # `chunked`, once: another arrangement is `malformed`, a coding besides it `unsupported`: the library does not
    # decode it, RFC 9112 7), else of its `Content-Length`, else none; it expects `100 Continue` (`expect`) when
    # `Expect` lists `100-continue` and it has a body, in HTTP/1.1 (RFC 9110 10.1.1: an HTTP/1.0 request's
    # expectation is ignored)
    refuse_malformed = malformed("framing")
    dep(
        "framing_request",
        ["lines", "version"],
        ["headers_ref", "bytes_ref"],
        "t_framing_read",
        version_let(),
        let("hosts", usize(0)),
        header_values(
            span_text("s_host"), incr("hosts"), k.if_(builder.not_(k.call("host_valid", v("value"))), malformed("host"))
        ),
        k.if_(
            either(
                k.gt(v("hosts"), builder.number(1)),
                both(k.eq(v("hosts"), builder.number(0)), builder.not_(v("version_1_0"))),
            ),
            refuse_malformed,
        ),
        k.if_(
            both(v("version_1_0"), found(k.call("header_index", v("lines"), span_text("s_transfer_encoding")))),
            refuse_malformed,
        ),
        let("mode", rm("none")),
        let("left", u64(0)),
        *length_let(refuse_malformed),
        transfer_coded(
            refuse_malformed,
            k.if_(builder.not_(chunked_final()), refuse_malformed),
            k.if_(
                k.ne(builder.field(v("codings"), "total"), builder.field(v("codings"), "matched")), throw("unsupported")
            ),
            k.set(v("mode"), rm("chunked")),
        ),
        k.if_(k.eq(v("mode"), rm("none")), declared(*length_read(v("n")))),
        *keep_alive_let(),
        let(
            "expect",
            and_(
                both(builder.not_(v("version_1_0")), k.ne(v("mode"), rm("none"))),
                listed(span_text("s_expect"), span_text("s_100_continue")),
            ),
        ),
        framed_read(),
    )

    def bodiless(status):
        """Whether a response's `status` (u16) says it has no body: 1xx, 204, 304."""
        return either(
            k.lt(status, builder.number(200)),
            either(k.eq(status, builder.number(204)), k.eq(status, builder.number(304))),
        )

    # a response has no body when `head_only` or its status says so; else it is chunked when `Transfer-Encoding` ends
    # in `chunked` (once: the codings before it are the application's to decode), runs until the peer closes when
    # that header names other codings (RFC 9112 6.3), else is of its `Content-Length`, else runs until close
    dep(
        "framing_response",
        ["lines", "version", "status", "head_only"],
        ["headers_ref", "bytes_ref", "t_u16", "t_i1"],
        "t_framing_read",
        version_let(),
        let("mode", rm("until_close")),
        let("left", u64(0)),
        k.if_else(
            either(v("head_only"), bodiless(v("status"))),
            k.set(v("mode"), rm("none")),
            builder.sequence(
                *length_let(refuse_malformed),
                k.if_else(
                    found(k.call("header_index", v("lines"), span_text("s_transfer_encoding"))),
                    transfer_coded(
                        refuse_malformed,
                        k.if_(k.gt(builder.field(v("codings"), "matched"), builder.number(1)), refuse_malformed),
                        k.if_(chunked_final(), k.set(v("mode"), rm("chunked"))),
                    ),
                    declared(*length_read(v("n"))),
                ),
            ),
        ),
        *keep_alive_let(),
        let("expect", false()),
        framed_read(),
    )
    # the application's head: the body to write is chunked when `Transfer-Encoding` ends in `chunked` (once; the
    # codings before it are the application's), else of its `Content-Length`, else none; the framing refusals are
    # `invalid`; `none` says the message has no body whatever the headers declare
    dep(
        "framing_write",
        ["lines", "none"],
        ["headers_ref", "t_i1"],
        "t_framing_write",
        let("mode", wm("none")),
        let("left", u64(0)),
        *length_let(misuse()),
        transfer_coded(
            misuse(),
            k.if_(builder.not_(chunked_final()), misuse()),
            k.set(v("mode"), wm("chunked")),
        ),
        k.if_(k.eq(v("mode"), wm("none")), declared(k.set(v("left"), v("n")), k.set(v("mode"), wm("length")))),
        k.if_(v("none"), k.set(v("mode"), wm("none")), k.set(v("left"), u64(0))),
        k.ret(
            builder.module_builder.as_(
                builder.record(entry("mode", v("mode")), entry("left", v("left"))), k.lo("t_framing_write")
            )
        ),
    )

    # --- coroutines ---
    def coro(name, params, types, ret, *stmts):
        """A coroutine dependency throwing `error`, labeled `fn` (`k.ret` leaves it)."""
        x.append(
            let(
                name + "_fn_t",
                builder.call(
                    builder.field(v("lib"), "fn_throws"),
                    builder.record(
                        entry("params", builder.tuple(*[v(t_) for t_ in types])),
                        entry("ret", v(ret)),
                        entry("throws", v("error")),
                    ),
                ),
            )
        )
        library_coroutine_dependency(
            builder,
            x,
            "lib",
            name,
            params,
            v(name + "_fn_t"),
            builder.module_builder.labeled("fn", builder.sequence(*stmts)),
        )

    # fill(conn, what, deadline) -> i64: more bytes from the peer into the buffer (what is unread moved to its start
    # when the end is reached): their count, 0 at the end of the stream; a full buffer holding one unfinished message
    # (`what`, a `too_large_what`) is `too_large`
    coro(
        "fill",
        ["conn", "what", "deadline"],
        ["conn_mut", "too_large_what_t", "t_u64"],
        "t_i64",
        let("cap", blen(buffer())),
        k.if_(k.eq(st("start"), st("end")), k.set(st("start"), usize(0)), k.set(st("end"), usize(0))),
        k.if_(
            k.eq(st("end"), v("cap")),
            k.if_(k.eq(st("start"), builder.number(0)), throw("too_large", what=v("what"))),
            k.m(buffer(), "copy_within", builder.tuple(usize(0), st("start"), unread())),
            k.set(st("end"), unread()),
            k.set(st("start"), usize(0)),
        ),
        let("got", io.read_within(stream(), buffer(), st("end"), k.sub(v("cap"), st("end")), remaining())),
        k.if_(k.eq(v("got"), kon("e_eof")), k.ret(i64(0))),
        k.if_(k.lt(v("got"), builder.number(0)), throw("io", code=v("got"))),
        k.set(st("end"), k.add(st("end"), io.count(v("got")))),
        k.ret(v("got")),
    )

    def fill():
        """In a coroutine taking `conn` and `deadline`, over the local `what` (what is being read, a
        `too_large_what`): `fill` awaited on them (its `call`: the connection's borrow reborrowed for the await)."""
        return builder.call(k.lof("fill", "call"), builder.tuple(v("conn"), v("what"), v("deadline")))

    def more_read():
        """Statement: when the local `more` says so (a loop round found too few bytes: `needed`, the stream ending
        first `io {uv.e_eof}`; or a body running until close: `until_close`, the stream ending the body), the
        buffer filled first. The one place a loop fills (inline code: each copy of it is big)."""
        return k.if_(
            k.ne(v("more"), more("none")),
            k.if_(
                k.eq(fill(), builder.number(0)),
                k.if_(k.ne(v("more"), more("until_close")), throw("io", code=k.numc(kon("e_eof"), "t_i64"))),
                k.set(st("read_mode"), rm("none")),
            ),
            k.set(v("more"), more("none")),
        )

    def counted(name, amount):
        """Statements: the instrumented build's parsing cost `name` (`STATS`) grown by `amount` (u64); nothing in the
        library."""
        return [k.set(st(name), k.add(st(name), amount))] if instrumented else []

    def crlf_skipped():
        """Statement: empty lines buffered before a request line dropped (RFC 9112 2.2: a server ignores at least one
        CRLF before a request-line; every one here); the terminator search starts over after them."""
        return k.loop(
            "crlf",
            k.if_(
                or_(
                    k.lt(unread(), builder.number(CRLF_LEN)),
                    builder.not_(
                        both(
                            k.eq(at(buffer(), st("start")), builder.number(ord("\r"))),
                            k.eq(at(buffer(), k.add(st("start"), builder.number(1))), builder.number(ord("\n"))),
                        )
                    ),
                ),
                k.brk("crlf"),
            ),
            k.set(st("start"), k.add(st("start"), builder.number(CRLF_LEN))),
            k.set(st("scan"), usize(0)),
        )

    def parse(label, prefix, again, *on_value):
        """A loop parsing the message `prefix` in place from the buffered bytes: `on_value` statements over `parsed`
        (`{value, pos}`), which leave the loop. The codec runs once, over the bytes up to the message's terminator
        (an empty line's CRLF, a chunk line's CRLF: `terminator_find`, searched from where the last round stopped,
        the connection's `scan`): until it has arrived the head is read further (`more` set and the loop `again`
        next: this one, starting with `more_read`, or an enclosing one that does), so a head arriving a byte at a
        time costs each byte one look. Whatever the codec refuses of the bytes up to the terminator is
        `malformed` (`syntax`, its offset where in the head; a request line whose well-formed version is not 1.x
        `version`: `version_bad`). A request's empty lines before it are dropped first. The local `what` names the
        message to `too_large`."""
        return k.loop(
            label,
            *([more_read()] if again == label else []),
            *([crlf_skipped()] if prefix == "request" else []),
            let("count", unread()),
            let(
                "head_len",
                builder.match_of(
                    k.call(
                        "terminator_find",
                        buffered(st("start"), st("end")),
                        st("scan"),
                        false() if prefix == "chunk" else true(),
                    ),
                    "__found",
                    None,
                    entry("some", v("__found")),
                    entry(
                        "none",
                        builder.sequence(
                            # every position a terminator could begin at with the bytes there was looked at: the next
                            # search starts at the last byte (a CRLF's first byte may be the last one there)
                            let(
                                "__next",
                                builder.if_else(
                                    k.gt(v("count"), builder.number(0)), k.sub(v("count"), builder.number(1)), usize(0)
                                ),
                            ),
                            k.if_(
                                k.gt(v("__next"), st("scan")),
                                *counted("scanned", wire(k.sub(v("__next"), st("scan")))),
                                k.set(st("scan"), v("__next")),
                            ),
                            k.set(v("more"), more("needed")),
                            k.set(v("what"), tlw(TOO_LARGE_WHAT[prefix])),
                            k.cont(again),
                        ),
                    ),
                ),
            ),
            # positions up to the terminator's start looked at
            *counted("scanned", wire(k.sub(k.sub(v("head_len"), builder.number(CRLF_LEN - 1)), st("scan")))),
            k.set(st("scan"), usize(0)),
            *counted("parses", u64(1)),
            let("head", buffered(st("start"), k.add(st("start"), v("head_len")))),
            # the read alone is guarded (a guard has one exception type)
            let(
                "parsed",
                builder.module_builder.try_catch_finally(
                    codec_read(prefix, v("head")),
                    ("__pe", k.lo("err_t"), refused_head(prefix)),
                    None,
                ),
            ),
            *on_value,
        )

    def refused_head(prefix):
        """Statement: the codec's refusal `__pe` of the head `head` (a byte slice) as `malformed`: a request line's
        bad version `version`, else `syntax` at the codec's offset (a read error always has one)."""
        return builder.match_of(
            builder.field(v("__pe"), "offset"),
            "__at",
            None,
            entry(
                "some",
                builder.sequence(
                    *([k.if_(k.call("version_bad", v("head")), malformed("version"))] if prefix == "request" else []),
                    malformed("syntax", offset=v("__at")),
                ),
            ),
            entry("none", k.trap()),
        )

    def space_skipped(label):
        """Statements: `i` moved past the next space of the byte slice `head` (false returned when there is none
        before the end `n`)."""
        return [
            k.loop(
                label,
                k.if_(k.ge(v("i"), v("n")), k.ret(false())),
                k.if_(k.eq(at(v("head"), v("i")), builder.number(ord(" "))), k.brk(label)),
                incr("i"),
            ),
            incr("i"),
        ]

    # version_bad(head): whether the request line starting the byte slice `head` (what the codec refused) has a
    # well-formed version (the bytes after its second space up to CR: `HTTP/<digit>.<digit>`) whose major version is
    # not 1: what a server answers 505 to (RFC 9110 15.6.6); a version token not of that form is syntax
    dep(
        "version_bad",
        ["head"],
        ["t_span"],
        "t_i1",
        let("n", slen(v("head"))),
        let("i", usize(0)),
        *space_skipped("method"),
        *space_skipped("target"),
        let("from", v("i")),
        k.loop(
            "version",
            k.if_(k.ge(v("i"), v("n")), k.ret(false())),
            k.if_(k.eq(at(v("head"), v("i")), builder.number(ord("\r"))), k.brk("version")),
            incr("i"),
        ),
        k.if_(k.ne(k.sub(v("i"), v("from")), builder.number(VERSION_LEN)), k.ret(false())),
        *[
            k.if_(k.ne(at(v("head"), k.add(v("from"), builder.number(j))), builder.number(ord(ch))), k.ret(false()))
            for j, ch in enumerate(VERSION_PREFIX)
        ],
        let("major", at(v("head"), k.add(v("from"), builder.number(VERSION_MAJOR_AT)))),
        k.ret(
            both(
                both(digit(v("major")), k.ne(v("major"), builder.number(ord("1")))),
                both(
                    k.eq(
                        at(v("head"), k.add(v("from"), builder.number(VERSION_MAJOR_AT + 1))), builder.number(ord("."))
                    ),
                    digit(at(v("head"), k.add(v("from"), builder.number(VERSION_MINOR_AT)))),
                ),
            )
        ),
    )

    def consumed():
        """Statement: the parsed head's bytes taken off the buffer (the codec's position, a usize)."""
        return k.set(st("start"), k.add(st("start"), builder.field(v("parsed"), "pos")))

    def body_unfinished_refused():
        """Statement: a head read while the body before it is unfinished is the application's misuse (it reads or
        discards the body first)."""
        return k.if_(k.ne(st("read_mode"), rm("none")), misuse())

    def state_read_set(framing_call):
        """Statements: the framing of the head just read (`framing_call`, a `t_framing_read`) as the body to read."""
        return [
            let("framing", framing_call),
            k.set(st("read_mode"), builder.field(v("framing"), "mode")),
            k.set(st("read_left"), builder.field(v("framing"), "left")),
            k.set(st("read_chunk"), cs("head")),
            k.set(st("keep_alive"), builder.field(v("framing"), "keep_alive")),
            k.set(st("expect"), builder.field(v("framing"), "expect")),
        ]

    coro(
        "request_read",
        ["conn", "deadline"],
        ["conn_mut", "t_u64"],
        "t_Request",
        body_unfinished_refused(),
        let("more", more("none")),
        let("what", tlw("head")),
        parse(
            "head",
            "request",
            "head",
            consumed(),
            let("message", builder.field(v("parsed"), "value")),
            *state_read_set(
                k.call(
                    "framing_request", builder.field(v("message"), "headers"), builder.field(v("message"), "version")
                )
            ),
            k.ret(v("message")),
        ),
    )
    coro(
        "response_read",
        ["conn", "head_only", "deadline"],
        ["conn_mut", "t_i1", "t_u64"],
        "t_Response",
        body_unfinished_refused(),
        let("more", more("none")),
        let("what", tlw("head")),
        parse(
            "head",
            "response",
            "head",
            consumed(),
            let("message", builder.field(v("parsed"), "value")),
            *state_read_set(
                k.call(
                    "framing_response",
                    builder.field(v("message"), "headers"),
                    builder.field(v("message"), "version"),
                    builder.field(v("message"), "status"),
                    v("head_only"),
                )
            ),
            k.ret(v("message")),
        ),
    )

    def in_state(mode, chunk=None):
        test = k.eq(st("read_mode"), rm(mode))
        if chunk is not None:
            test = both(test, k.eq(st("read_chunk"), cs(chunk)))
        return test

    def continued():
        """Statement: the `100 Continue` the request read last expects (RFC 9110 10.1.1) sent, once, now that the
        application first reads its body, unless body bytes have arrived already (the peer did not wait) or the
        body is over; the expectation is met either way."""
        return k.if_(
            st("expect"),
            k.set(st("expect"), false()),
            k.if_(
                both(k.ne(st("read_mode"), rm("none")), k.eq(unread(), builder.number(0))),
                *text_write("s_continue_line"),
            ),
        )

    def body_loop(done, take, taken):
        """The loop reading the current body: `done` when it is over, `take(*limit)` statements taking buffered
        bytes (at most `limit`, a wire count, when given), binding their count `count` (usize) and taking them off
        the buffer, `taken` after a take."""
        return builder.sequence(
            continued(),
            let("more", more("none")),
            let("what", tlw("chunk_line")),
            k.loop(
                "body",
                k.if_(in_state("none"), done),
                more_read(),
                # declared bytes: a length's, or a chunk's data
                k.if_(
                    either(in_state("length"), in_state("chunked", "data")),
                    k.if_(k.eq(unread(), builder.number(0)), k.set(v("more"), more("needed")), k.cont("body")),
                    *take(st("read_left")),
                    k.set(st("read_left"), k.sub(st("read_left"), wire(v("count")))),
                    k.if_(
                        k.eq(st("read_left"), builder.number(0)),
                        k.if_else(
                            in_state("length"),
                            k.set(st("read_mode"), rm("none")),
                            k.set(st("read_chunk"), cs("crlf")),
                        ),
                    ),
                    taken,
                ),
                # the CRLF after a chunk's data
                k.if_(
                    in_state("chunked", "crlf"),
                    k.if_(k.lt(unread(), builder.number(2)), k.set(v("more"), more("needed")), k.cont("body")),
                    k.if_(
                        either(
                            k.ne(at(buffer(), st("start")), builder.number(ord("\r"))),
                            k.ne(at(buffer(), k.add(st("start"), builder.number(1))), builder.number(ord("\n"))),
                        ),
                        malformed("chunk"),
                    ),
                    k.set(st("start"), k.add(st("start"), builder.number(2))),
                    k.set(st("read_chunk"), cs("head")),
                    k.cont("body"),
                ),
                # a chunk's size line: 0 ends the chunks, the trailers follow
                k.if_(
                    in_state("chunked", "head"),
                    parse(
                        "chunk",
                        "chunk",
                        "body",
                        consumed(),
                        let("size", builder.field(builder.field(v("parsed"), "value"), "size")),
                        k.if_else(
                            k.eq(v("size"), builder.number(0)),
                            k.set(st("read_chunk"), cs("trailers")),
                            builder.sequence(k.set(st("read_left"), v("size")), k.set(st("read_chunk"), cs("data"))),
                        ),
                        k.brk("chunk"),
                    ),
                    k.cont("body"),
                ),
                k.if_(
                    in_state("chunked", "trailers"),
                    parse(
                        "trailers",
                        "trailers",
                        "body",
                        consumed(),
                        k.set(st("read_mode"), rm("none")),
                        k.brk("trailers"),
                    ),
                    k.cont("body"),
                ),
                # until the peer closes
                k.if_(
                    k.eq(unread(), builder.number(0)),
                    k.set(v("more"), more("until_close")),
                    k.cont("body"),
                ),
                *take(),
                taken,
            ),
        )

    def limited(limit):
        """Statements: the take's `count` cut to `limit` (a wire count) when given: a limit below a usize count
        fits a usize."""
        return [k.if_(k.lt(lim, wire(v("count"))), k.set(v("count"), k.numc(lim, "t_usize"))) for lim in limit]

    coro(
        "body_read",
        ["conn", "buf", "at", "deadline"],
        ["conn_mut", "buf_mut", "t_usize", "t_u64"],
        "t_option_usize",
        # a range of no bytes could not tell bytes from the body's end
        k.if_(k.ge(v("at"), blen(v("buf"))), misuse()),
        let("room", k.sub(blen(v("buf")), v("at"))),
        body_loop(
            k.ret(none_u()),
            lambda *limit: [
                let("count", min_(v("room"), unread())),
                *limited(limit),
                k.m(
                    v("buf"), "copy_from", builder.tuple(v("at"), buffered(st("start"), k.add(st("start"), v("count"))))
                ),
                k.set(st("start"), k.add(st("start"), v("count"))),
            ],
            k.ret(some_u(v("count"))),
        ),
    )
    coro(
        "body_discard",
        ["conn", "deadline"],
        ["conn_mut", "t_u64"],
        "t_void",
        body_loop(
            k.ret(),
            lambda *limit: [
                let("count", unread()),
                *limited(limit),
                k.set(st("start"), k.add(st("start"), v("count"))),
            ],
            k.cont("body"),
        ),
    )

    def write_head(name, params, types, prefix, none):
        """The coroutine writing a head of `prefix` (the parameter `message`, borrowed: `<prefix>_ref`, the codec's
        lent root; the head is serialized from the borrowed message, and the bytes made move into the write): the
        body framing to write is the head's, none when `none`. The framing becomes the connection's once the head is
        written; a body before it unfinished (chunked, or a length not all written) is the application's misuse. A
        `100 Continue` still expected is not sent afterwards: this response answers the request."""
        coro(
            name,
            ["conn", "message"] + params + ["deadline"],
            ["conn_mut", prefix + "_ref"] + types + ["t_u64"],
            "t_void",
            k.if_(
                either(
                    k.eq(st("write_mode"), wm("chunked")),
                    both(k.eq(st("write_mode"), wm("length")), k.ne(st("write_left"), builder.number(0))),
                ),
                misuse(),
            ),
            let("framing", k.call("framing_write", builder.field(v("message"), "headers"), none)),
            let("out", codec_write(prefix, v("message"))),
            let("out_len", blen(v("out"))),
            let(
                "__ws",
                io.await_op(
                    timed(io.ex("write_own", stream(), builder.call_method_no_argument(v("out"), "move"), v("out_len")))
                ),
            ),
            k.if_(k.lt(v("__ws"), builder.number(0)), throw("io", code=v("__ws"))),
            k.set(st("expect"), false()),
            k.set(st("write_mode"), builder.field(v("framing"), "mode")),
            k.set(st("write_left"), builder.field(v("framing"), "left")),
        )

    write_head("request_write", [], [], "request", false())
    # a status outside 100..999 is the codec's refusal (`invalid`)
    write_head(
        "response_write",
        ["head_only"],
        ["t_i1"],
        "response",
        either(v("head_only"), bodiless(builder.field(v("message"), "status"))),
    )
    coro(
        "body_write",
        ["conn", "data", "at", "len", "deadline"],
        ["conn_mut", "bytes_ref", "t_usize", "t_usize", "t_u64"],
        "t_void",
        # the range lies in the data
        k.if_(or_(k.gt(v("at"), blen(v("data"))), k.gt(v("len"), k.sub(blen(v("data")), v("at")))), misuse()),
        let("range", sub(span_bytes(v("data")), v("at"), k.add(v("at"), v("len")))),
        k.if_(
            k.eq(st("write_mode"), wm("length")),
            k.if_(k.gt(wire(v("len")), st("write_left")), misuse()),
            k.set(st("write_left"), k.sub(st("write_left"), wire(v("len")))),
            *gather_write(v("range")),
            k.ret(),
        ),
        k.if_(k.ne(st("write_mode"), wm("chunked")), misuse()),
        k.if_(k.eq(v("len"), builder.number(0)), k.ret()),
        # one chunk, one write: the size line, the data, CRLF
        let(
            "chunk_head", builder.module_builder.as_(builder.record(entry("size", wire(v("len")))), k.lo("t_ChunkHead"))
        ),
        let("size_line", codec_write("chunk", v("chunk_head"))),
        *gather_write(span_bytes(v("size_line")), v("range"), span_text("s_crlf")),
    )
    coro(
        "body_end",
        ["conn", "deadline"],
        ["conn_mut", "t_u64"],
        "t_void",
        k.if_(k.eq(st("write_mode"), wm("length")), k.if_(k.ne(st("write_left"), builder.number(0)), misuse())),
        k.if_(k.eq(st("write_mode"), wm("chunked")), *text_write("s_last_chunk")),
        k.set(st("write_mode"), wm("none")),
    )
    coro(
        "shutdown",
        ["conn", "deadline"],
        ["conn_mut", "t_u64"],
        "t_void",
        let("status", io.await_op(timed(io.ex("shutdown", stream())))),
        k.if_(k.lt(v("status"), builder.number(0)), throw("io", code=v("status"))),
    )
    coro(
        "drain",
        ["conn", "deadline"],
        ["conn_mut", "t_u64"],
        "t_void",
        # what is buffered is dropped with the rest: the connection serves nothing more
        k.set(st("start"), usize(0)),
        k.set(st("end"), usize(0)),
        k.set(st("read_mode"), rm("none")),
        k.loop(
            "drain",
            let("got", io.read_within(stream(), buffer(), usize(0), blen(buffer()), remaining())),
            k.if_(k.eq(v("got"), kon("e_eof")), k.ret()),
            k.if_(k.lt(v("got"), builder.number(0)), throw("io", code=v("got"))),
        ),
    )
    coro(
        "connect",
        ["host", "port", "cap", "deadline"],
        ["bytes_ref", "t_u16", "t_usize", "t_u64"],
        "conn",
        # a buffer of no bytes could hold no head: refused before any resolving
        k.if_(k.eq(v("cap"), builder.number(0)), misuse()),
        let(
            "addrs",
            builder.match_of(
                io.resolve(v("host"), v("port"), remaining()),
                "resolved",
                None,
                entry("addrs", builder.call(builder.field(v("resolved"), "move"), builder.tuple())),
                entry("err", throw("io", code=k.numc(v("resolved"), "t_i64"))),
            ),
        ),
        let("count", io.ex("addrs_len", v("addrs"))),
        let("last", k.numc(kon("e_ai_noname"), "t_i64")),
        loop_i(
            "addresses",
            v("count"),
            let("tcp", io.ex("tcp_new", builder.tuple())),
            let("status", io.tcp_connect(v("tcp"), v("addrs"), v("i"), remaining())),
            k.if_(
                k.eq(v("status"), builder.number(0)),
                k.ret(k.call("conn_new", builder.call(builder.field(v("tcp"), "move"), builder.tuple()), v("cap"))),
            ),
            k.set(v("last"), v("status")),
        ),
        throw("io", code=v("last")),
    )

    members = ["conn", "conn_ref", "conn_mut", "error", "request_ref", "response_ref"]
    members += ["error_" + kind for kind in ERROR_KINDS]
    members += ["malformed_reason"] + ["malformed_reason_" + r for r in MALFORMED_REASONS]
    members += ["too_large_what_t"] + ["too_large_what_" + w for w in ENUMS[-1][1]]
    members += [f"{n}_{part}" for n in ["bytes", "headers"] for part in ["ref", "mut", "new"]]
    members += ["bytes", "headers"]
    members += ["t_" + n for n in PUBLIC_MODEL_TYPES]
    members += ["text_eq", "text_u64", "header", "header_find", "header_value_is", "header_value_u64"]
    members += ["header_has_token", "conn_new", "conn_keep_alive", "body_done"]
    if instrumented:
        members += ["conn_stats", "t_stats"]
    members += COROUTINES
    return x, members


def module(builder, instrumented=False):
    """The library (`http.atz`), or with `instrumented` the build the tests import (`FILE_INSTRUMENTED`: the
    parsing cost counted, `conn_stats`)."""
    top = []
    _TG.imports(builder, top, libs=("union", "option", "enum", "vec"))
    top.append(builder.let("c", builder.import_local("libc", "libc-hosted.atz")))
    top.append(builder.let("box", builder.import_local("box", box.FILES[box.BOX])))
    top.append(builder.let("lt", builder.import_local("lifetimes", "lifetimes.atz")))
    top.append(builder.let("values", builder.import_local("values", values.FILE)))
    top.append(builder.let("tm", builder.import_local("tm", themodel.FILE)))
    top.append(builder.let("tml", builder.import_local("tml", themodel_llvm.FILE)))
    top.append(builder.let("ibl", builder.import_local("ibl", inarybay_llvm.FILE)))
    top.append(builder.let("uv", builder.import_local("uv", "libuv-1.52.atz")))
    top.append(builder.let("ex", builder.import_local("executor", "executor-uv.atz")))

    top.append(builder.let("proto", builder.import_local("proto", proto.FILE)))
    label = "http_instrumented.lib" if instrumented else "http.lib"
    const_function_library_module(builder, top, label, "lib", lambda e_: lib_body(e_, instrumented), "proto")
    return top
