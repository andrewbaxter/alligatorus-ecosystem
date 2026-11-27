"""http.atz: low-level HTTP/1.1 connections for the llvm target on executor_uv.atz: coroutines
(`llvm.coroutine_dependency`: awaited from an application's coroutines) reading and writing message heads through
http_protocol.atz's inarybay_llvm codec and streaming bodies by the framing the heads declare, for a server (over
connections `executor.accept` yields) and a client (`connect`). Nothing here schedules: the application spawns its own
tasks (`executor.task`) and awaits these. No signature holds a raw pointer: texts are byte vecs (`bytes`) borrowed or
taken, a body's bytes a range of one.

The constant function `library(setup)` makes the library (its types, dependencies and coroutines) over the protocol
`setup` (http_protocol.atz's `setup(())`, re-exported here) and yields it as a record of constants: a module using it
makes it at its top level, `http.library(http.setup(()))`. The protocol is the argument because a schema and its codec
are host values lowered into the code using them, never exported (postgres.atz does the same). A second build,
http_instrumented.atz (`FILE_INSTRUMENTED`), is the same library counting what parsing costs (`connection_stats`): what
the tests import to check that cost; the library itself has no such counters.

Types:
- `connection` is a connection: a record `{stream, buffer, state}` of an owned executor stream, an owned read buffer
  (`executor.buffer`, the capacity `connection_new` was given: a head longer than it is refused) and the framing state
  (a box_llvm.atz box of a record, owned: freed with the connection); dropping a connection closes its stream.
  `connection_new(tcp_stream, capacity)` makes one over a connected or accepted stream (`capacity` a usize; zero, a
  buffer no head fits, is `invalid`); `connection_ref`/`connection_mut` are lifetimes.atz's borrows of it, what the
  coroutines take.
- `deadline` arguments (u64, always the last) are absolute executor times (`executor.now()` in milliseconds): every wait
  on the peer inside a call ends there with `io {code: uv.e_timedout}`, whatever came before, so a request or a response
  has one deadline across its head and body.
- the heads are the protocol's (http_protocol.atz), as the application reads and writes them: `type_Request` is
  `{method, target, version, headers}` and `type_Response` `{version, status, reason, headers}` (llvm records, owned
  through their fields; `status` a u16, 100..999 both ways, `reason` the text after it, empty when the status line has
  none). `bytes` is the owned byte vec text is (`bytes_ref`, `bytes_mut`; `bytes_new(())` an owned empty one: the
  vec's own `push`/`extend` fill it; an `executor.buffer` is the same vec), `headers` the owned vec of headers
  `type_Header` (`{name, value}`, two owned `bytes`; `headers_ref`, `headers_mut`, `headers_new`), in order, the
  headers alone: the empty line ending a head on the wire is the codec's (http_protocol.atz's presented header lines),
  never in the vec. A header is read in place (`lines.at(i).name`). `request_ref`/`response_ref` are the heads'
  shared borrows (lifetimes.atz), what the write coroutines take: the codec's lent root types.
- `error` is a union (an llvm exception; every coroutine throws it): `io {code}` (an executor status, i64:
  `uv.e_timedout` past the deadline, `uv.e_eof` when the peer ends the stream inside a head or a declared body,
  `uv.e_ai_*` when a name does not resolve, `uv.e_connrefused`, ...), `malformed {reason}` (what the peer sent is
  refused; `reason` a union, `malformed_reason`: `syntax {offset}` a head or chunk line the codec refuses (see
  http_protocol.atz: a method or header name not a token, a control byte in a target, value or reason, a status not
  three digits or below 100, ...) or one it is short of bytes for once the terminator has arrived, `offset` (usize)
  where in it; `version` a request line whose version is well-formed, `HTTP/<digit>.<digit>`, with a major version
  other than 1 (what a server answers 505 to, RFC 9110 15.6.6: the codec refuses it as syntax, and the library then
  classifies the request line itself: the bytes after its second space up to CR); a version token that is not
  well-formed (`HTTP/1.`, `HTTP/11`, `HTTP/1.1x`, `http/1.1`) stays `syntax`; `host` a request's `Host` value that is
  not a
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

Coroutines (each but `connect` takes `connection: connection_mut` first and a deadline last; a coroutine is awaited in
place by its `call`, a plain call in the application's coroutine, `request_read.call(connection, deadline)`, which lends
the borrowed connection for the await):
- `request_read(connection, deadline)` -> `type_Request`: the next request head (empty lines before its request line are
  dropped, RFC 9112 2.2); its body's framing is recorded for `body_read` (`Transfer-Encoding` ending in `chunked`,
  else `Content-Length: n` with n > 0, else no body) and whether the peer allows the connection to serve another
  request after it (`connection_keep_alive`: HTTP/1.1 without a `close` in `Connection`, or HTTP/1.0 with a `keep-alive`
  and no `close` there; `Connection` read as a comma list of tokens, case-insensitive; never for a chunked HTTP/1.0
  message). Bytes already buffered past the previous body (a pipelined request) are read first. An HTTP/1.1 request
  with a body whose `Expect` lists `100-continue` (RFC 9110 10.1.1) is answered `HTTP/1.1 100 Continue` once, when
  the application first reads its body (`body_read`, `body_discard`) and no body bytes have arrived yet; a response
  the application writes before that answers the request instead (nothing is sent then, whenever the body is read).
- `response_read(connection, head_only, deadline)` -> `type_Response`: the next response head; `head_only` (i1) says the
  request was HEAD, so the response has no body whatever it declares, as a 1xx, 204 or 304 has none: such a head is
  returned bodiless (`body_read` yields `none` at once), and after a 1xx (an interim response: `100 Continue` when the
  request carried `Expect: 100-continue`, a 103, ...) the application calls `response_read` again for the final
  one, so a client sending `Expect` loops on 1xx. Else chunked when `Transfer-Encoding` ends in `chunked` (RFC 9112
  6.3; the codings before it, `gzip, chunked` say, are the application's: the body it reads is the chunked payload,
  undecoded), running until the peer closes when that header names codings without a final `chunked`, else of its
  `Content-Length`, else (neither header) running until close (the connection then not kept).
- `body_read(connection, buffer, at, deadline)` -> an option of a usize: the next bytes of the current body copied into
  `buffer` (an `executor.buffer`, borrowed mutably) from `at` (usize) to its end: `some` of their count (never 0),
  `none` once the body is over (a chunked body's last chunk read and its trailers parsed and dropped), so a body is read
  in a loop until `none`; `at` not below the buffer's length is `invalid`. A peer closing inside a declared body is `io
  {code: uv.e_eof}`; a body running until close ends at the close.
- `body_discard(connection, deadline)`: the rest of the current body read and dropped (what an application not wanting a
  body, or the rest of one past its buffer, does before reading the next head).
- `request_write(connection, message, deadline)` and `response_write(connection, message, head_only, deadline)`: the
  head (`request_ref`/`response_ref`: borrowed, the application keeps it) serialized from the borrowed message by the
  codec's writer, the bytes it makes moving into the write (`executor.write_own`); the body framing for `body_write` is
  what the head's headers declare: a `Transfer-Encoding` ending in `chunked` (each `body_write` one chunk, `body_end`
  the last; the codings before it are the application's), else `Content-Length: n` (the writes must add up to `n` before
  `body_end`), else nothing (`head_only`, a 1xx, 204 or 304 status say so for a response whatever its headers). A body
  running until close is not framed here: write it with `executor.write` on the stream and shut it down.
- `body_write(connection, data, at, length, deadline)`: the `length` bytes of `data` (`bytes_ref`) from `at` (both
  usize) of the body, written in place (`executor.write_gather`: a chunk's size line, its data and CRLF as one write;
  what the stream does not take at once is copied), so they are free once the call returns (an empty chunked write sends
  nothing: the empty chunk ends a body). `body_end(connection, deadline)`: the body complete.
- `connect(host, port, capacity, deadline)` -> `connection`: `host` (`bytes_ref`, a name or address; one holding a NUL
  is `io {code: uv.e_inval}`, the executor's refusal) and `port` (u16) resolved (`executor.resolve`, within the
  deadline), each address tried in order on a fresh TCP stream until one connects (the last failure's status is the `io`
  error when none does), the connection made with a buffer of `capacity` (usize) bytes (zero `invalid`, before
  resolving).
- `shutdown(connection, deadline)`: the write side shut (`executor.shutdown`), a failure `io`. `drain(connection,
  deadline)`: what the peer still sends read and dropped until it ends its stream (what a connection whose write side is
  shut does before it is dropped, so the peer sees the whole response: closing with unread bytes resets the connection),
  with whatever was buffered; a failure (the deadline among them) `io`; the connection reads nothing more. Heads are
  parsed in place: the codec reads the buffered bytes up to a head's terminator (an empty line; a chunk line's CRLF) as
  a byte slice, once, after the terminator has arrived; the search for it resumes where the previous one stopped, so a
  head arriving a byte at a time costs O(n).

Dependencies (indices are usize, texts byte vec borrows, comparisons ASCII case-insensitive):
`connection_keep_alive(connection)` (connection_ref -> i1), `body_done(connection)` (whether no body is left to read),
`header_find(lines, name)` (headers_ref -> `some` index of the first header with that name, `none` when none has it),
`header_value_is(lines, i, text)` (whether header `i`'s value is `text`), `header_value_u64(lines, i)` (header `i`'s
value as a decimal number: an option of a u64, `none` for a value that is not decimal digits fitting a u64; `i` an index
`header_find` yielded: one past the headers is a bug, it traps as the vec's `at` does), `header_has_token(lines, name,
token)` (whether a header `name`'s
value, read as a comma list, holds the token), `text_equal(a, b)` (-> i1), `text_u64(a)` (the decimal number, an option
of a u64 as `header_value_u64`'s), `header(name, value)` (two owned `bytes`, taken -> a new `type_Header`); in the
instrumented build `connection_stats(connection)` (connection_ref -> `type_stats` `{parses, scanned}`, u64s: the codec's
runs on the connection and the buffer positions searched for a terminator).
"""

from ..core import values
from ..source_builder import entry
from ..llvm.kit import Kit
from ..memory import box
from ..model import inarybay_llvm, themodel, themodel_llvm
from ..target_builder import (
    TargetLlvm,
    const_function_library_module,
    const_argument,
    library_coroutine_dependency,
    library_function_dependency,
    loc,
    xx,
)
from ..uv import tasks
from . import protocol

FILE = "http.atz"

_TARGET = TargetLlvm()
# the module-level imports the constant function's body lowers in
IMPORTS = [
    "lib",
    "box",
    "union",
    "option",
    "enum",
    "vec",
    "lifetimes",
    "themodel",
    "themodel_llvm",
    "inarybay_llvm",
    "uv",
    "executor",
    "libc",
    "values",
]

ERROR_KINDS = {
    "io": [("code", "type_i64")],
    "malformed": [("reason", "malformed_reason")],
    "unsupported": [],
    "too_large": [("what", "too_large_what_type")],
    "invalid": [("offset", "type_option_usize")],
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
    ("start", "type_usize"),
    ("end", "type_usize"),
    ("scan", "type_usize"),
    ("read_mode", "read_mode_type"),
    ("read_chunk", "chunk_step_type"),
    ("read_left", "type_u64"),
    ("write_mode", "write_mode_type"),
    ("write_left", "type_u64"),
    ("keep_alive", "type_i1"),
    ("expect", "type_i1"),
]
# the enumerations (enum_llvm.atz; the first variant is a zeroed state's): how a body is read (none left), where a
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
FRAMING_READ = [("mode", "read_mode_type"), ("left", "type_u64"), ("keep_alive", "type_i1"), ("expect", "type_i1")]
FRAMING_WRITE = [("mode", "write_mode_type"), ("left", "type_u64")]
# what `list_count` finds in a header's comma list: its elements, those that are the token, whether the last one is
COUNTS = [("total", "type_usize"), ("matched", "type_usize"), ("last", "type_i1")]
# what parsing has cost on a connection (the instrumented build's `connection_stats`): the codec's runs (one per head,
# chunk line or trailer section, however its bytes arrived) and the positions searched for a terminator (each at most
# once)
STATS = [("parses", "type_u64"), ("scanned", "type_u64")]
# what `content_length` yields: no `Content-Length`, the one length declared (`length`), or one declared badly
LENGTH_KINDS = ["absent", "declared", "invalid"]
# the dependencies that fail (a framing header they refuse, a capacity of zero); the others are plain
THROWING = ["framing_request", "framing_response", "framing_write", "connection_new"]
TEXTS = [
    ("string_transfer_encoding", "transfer-encoding"),
    ("string_content_length", "content-length"),
    ("string_connection", "connection"),
    ("string_host", "host"),
    ("string_expect", "expect"),
    ("string_chunked", "chunked"),
    ("string_close", "close"),
    ("string_keep_alive", "keep-alive"),
    ("string_100_continue", "100-continue"),
    ("string_continue_line", "HTTP/1.1 100 Continue\r\n\r\n"),
    ("string_last_chunk", "0\r\n\r\n"),
    ("string_crlf", "\r\n"),
]
CRLF_LENGTH = 2
# a decimal number fits a u64 while it is below this before its last digit, or equal to it with that digit at most
# U64_MAX_LAST_DIGIT (18446744073709551615 = U64_MAX_DIV_10 * 10 + 5)
U64_MAX_DIVIDED_BY_10 = 1844674407370955161
U64_MAX_LAST_DIGIT = 5
# a version as the codec reads it: `HTTP/1.<digit>`; a well-formed one is `HTTP/<digit>.<digit>`, its major digit at
# VERSION_MAJOR_AT and its minor at VERSION_MINOR_AT
VERSION_PREFIX = "HTTP/"
VERSION_LENGTH = 8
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
# the module of each build: the library, and the instrumented one the tests import (`connection_stats` besides)
FILE_INSTRUMENTED = "http_instrumented.atz"


def lib_body(builder, instrumented):
    """The statements of `library`'s body and the names of the record it yields; `instrumented`, the parsing cost
    counted (`STATS`) and yielded (`connection_stats`)."""
    kit = Kit(builder, 1)
    io = tasks.Io(builder, kit, loop="loop")
    use = builder.use
    let = builder.let
    library_statements = [let(name, builder.lower(use(name))) for name in IMPORTS]
    library_statements.append(let("llvm", use("lib")))

    def object_type(*path):
        return ("object", builder.lower(builder.field(use(path[0]), *path[1:], "type")))

    spec = [
        ("graph", object_type("themodel_llvm", "graph")),
        ("codec", object_type("inarybay_llvm", "codec")),
        ("lists", ("map", object_type("themodel_llvm", "vector_information"))),
        ("types", ("map", "type")),
        ("handles", ("map", object_type("themodel", "handle"))),
    ]
    library_statements += const_argument(
        builder, "http.library", builder.field(use("arg"), "argument"), ("record", spec), "setup", "setup"
    )
    setup = use("setup")
    for name in ["i1", "u8", "u16", "i32", "i64", "u64", "usize", "void", "unit"]:
        library_statements.append(let("type_" + name, builder.field(use("lib"), name)))
    library_statements.append(let("type_pointer_void", kit.pointer_type("type_void")))
    library_statements.append(let("type_pointer_u8", kit.pointer_type("type_u8")))
    # a byte slice (a view: what the codec reads, a gather write's range, the library's own texts compared)
    library_statements.append(let("type_span", builder.field(use("executor"), "span")))
    library_statements.append(let("span_of", builder.field(use("executor"), "span_of")))
    # a position that may be absent (a header's index, an error's offset), a number that may be (a decimal header)
    for name in ["usize", "u64"]:
        library_statements.append(
            let("option_" + name, builder.call(builder.field(use("option"), "type"), use("type_" + name)))
        )
        library_statements.append(let("type_option_" + name, builder.field(use("option_" + name), "type")))
    # a gather write's ranges: a vec of spans the connection keeps (cleared and filled per write, its slice given to
    # `executor.write_gather`: no allocation after `connection_new`)
    library_statements.append(let("spans_info", builder.call(builder.field(use("vec"), "type"), use("type_span"))))
    library_statements.append(let("spans_type", builder.field(use("spans_info"), "type")))
    library_statements.append(let("spans_new", builder.field(use("spans_info"), "new")))
    library_statements.append(let("codec_error_type", builder.field(use("inarybay_llvm"), "error", "type")))
    library_statements.append(let("graph", builder.field(setup, "graph")))
    library_statements.append(let("codec", builder.field(setup, "codec")))
    for name in protocol.MODEL_TYPES:
        library_statements.append(
            let("type_" + name, builder.call_method(builder.field(setup, "types"), "get", builder.string(name)))
        )
    # the heads' borrows: the codec's lent root types (what its `write` takes: the message is serialized from them)
    for name in ["request", "response"]:
        library_statements.append(
            let(name + "_ref", builder.call_method(use("codec"), "write_value", builder.string(name)))
        )
    for name, info in [
        ("bytes", builder.call_method_no_argument(use("graph"), "bytes")),
        ("headers", builder.call_method(builder.field(setup, "lists"), "get", builder.string("headers"))),
    ]:
        library_statements.append(let(name + "_info", info))
        for part in ["type", "ref", "mut", "new"]:
            library_statements.append(let(f"{name}_{part}", builder.call_method_no_argument(use(name + "_info"), part)))
        library_statements.append(let(name, use(name + "_type")))
    for name, export in [
        ("stream", "stream"),
        ("stream_ref", "stream_ref"),
        ("buffer_type", "buffer"),
        ("buffer_mut", "buffer_mut"),
        ("addresses_type", "addresses"),
        ("addresses_ref", "addresses_ref"),
        ("loop_ref", "loop_ref"),
    ]:
        library_statements.append(let(name, builder.field(use("executor"), export)))
    for name, text in TEXTS:
        kit.text(library_statements, name, text)
    # the enumerations: `<name>_t` the type, `<name>_<variant>` each constant's constructor
    for name, variants in ENUMS:
        library_statements.append(
            let(
                name,
                builder.call(
                    builder.field(use("enum"), "type"), builder.tuple(*[builder.string(name) for name in variants])
                ),
            )
        )
        library_statements.append(let(name + "_type", builder.field(use(name), "type")))
        for variant in variants:
            library_statements.append(
                let(
                    f"{name}_{variant}",
                    builder.call_method(builder.field(use(name), "make"), "get", builder.string(variant)),
                )
            )

    def union_lets(name, payloads):
        """Statements: the union `name` of the (variant, payload type binding) `payloads` (the unit for a variant
        without one): `name` its type, `<name>_<variant>` each constructor."""
        library_statements.append(
            let(
                name + "_declaration",
                builder.call(
                    builder.field(use("union"), "declare"),
                    builder.tuple(*[builder.string(kind) for kind, _ in payloads]),
                ),
            )
        )
        library_statements.append(
            let(
                name + "_union",
                builder.call(
                    builder.field(use("union"), "implement"),
                    builder.record(
                        entry("union", builder.field(use(name + "_declaration"), "raw")),
                        entry(
                            "payloads",
                            builder.record(
                                *[entry(kind, use(type_name or "type_unit")) for kind, type_name in payloads]
                            ),
                        ),
                    ),
                ),
            )
        )
        library_statements.append(let(name, builder.field(use(name + "_union"), "type")))
        for kind, _ in payloads:
            library_statements.append(
                let(
                    f"{name}_{kind}",
                    builder.call(
                        builder.field(builder.field(use(name + "_union"), "make"), "get"), builder.string(kind)
                    ),
                )
            )

    # the error: `malformed`'s reason first (its `syntax` payload a record of the offset)
    library_statements.append(
        let(
            "malformed_syntax_type",
            builder.call(builder.field(use("lib"), "record"), builder.record(entry("offset", use("type_usize")))),
        )
    )
    union_lets(
        "malformed_reason",
        [(reason, "malformed_syntax_type" if reason == "syntax" else None) for reason in MALFORMED_REASONS],
    )
    for kind, fields in ERROR_KINDS.items():
        if fields:
            library_statements.append(
                let(
                    "error_payload_" + kind,
                    builder.call(
                        builder.field(use("lib"), "record"),
                        builder.record(*[entry(name, use(type_name)) for name, type_name in fields]),
                    ),
                )
            )
    union_lets("error", [(kind, "error_payload_" + kind if fields else None) for kind, fields in ERROR_KINDS.items()])
    # what `content_length` yields
    library_statements.append(
        let(
            "length_declared_type",
            builder.call(builder.field(use("lib"), "record"), builder.record(entry("length", use("type_u64")))),
        )
    )
    union_lets("type_length", [(kind, "length_declared_type" if kind == "declared" else None) for kind in LENGTH_KINDS])
    # the framing state (boxed: owned by the connection, freed with it), what a head's framing says, what a comma
    # list holds, the connection
    records = [
        ("type_state", STATE + (STATS if instrumented else [])),
        ("type_framing_read", FRAMING_READ),
        ("type_framing_write", FRAMING_WRITE),
        ("type_counts", COUNTS),
    ]
    if instrumented:
        records.append(("type_stats", STATS))
    for name, fields in records:
        library_statements.append(
            let(
                name,
                builder.call(
                    builder.field(use("lib"), "record"),
                    builder.record(*[entry(name, use(type_name)) for name, type_name in fields]),
                ),
            )
        )
    library_statements.append(let("state_box", builder.call(builder.field(use("box"), "type"), use("type_state"))))
    library_statements.append(let("state_box_type", builder.field(use("state_box"), "type")))
    library_statements.append(let("state_new", builder.field(use("state_box"), "new")))
    library_statements.append(
        let(
            "connection",
            builder.call(
                builder.field(use("lib"), "record"),
                builder.record(
                    entry("stream", use("stream")),
                    entry("buffer", use("buffer_type")),
                    entry("state", use("state_box_type")),
                    entry("spans", use("spans_type")),
                ),
            ),
        )
    )
    for part, borrow_kind in [("connection_ref", "ref"), ("connection_mut", "mut")]:
        library_statements.append(
            let(
                part,
                builder.call(
                    builder.lower(builder.field(use("lifetimes"), borrow_kind)),
                    builder.record(
                        entry("xx", xx(builder)), entry("loc", loc(builder)), entry("type", use("connection"))
                    ),
                ),
            )
        )

    # --- in bodies ---
    def u64(value):
        return kit.number(value, "type_u64")

    def usize(value):
        return kit.number(value, "type_usize")

    def i64(value):
        return kit.number(value, "type_i64")

    def true():
        return builder.module_builder.as_(builder.boolean(True), kit.lower_use("type_i1"))

    def false():
        return builder.module_builder.as_(builder.boolean(False), kit.lower_use("type_i1"))

    def and_(first, second):
        """`first` and `second`, `second` evaluated only when `first` holds."""
        return builder.if_else(first, second, false())

    def or_(first, second):
        """`first` or `second`, `second` evaluated only when `first` does not hold."""
        return builder.if_else(first, true(), second)

    def both(first, second):
        """`first` and `second`, both evaluated (comparisons that are safe either way: smaller code than `and_`)."""
        return builder.module_builder.operator_and(first, second)

    def either(first, second):
        """`first` or `second`, both evaluated."""
        return builder.module_builder.operator_or(first, second)

    def enum_constant(name, variant):
        """The constant `variant` of the enumeration `name` (`ENUMS`)."""
        return builder.call(kit.lower_use(f"{name}_{variant}"), builder.tuple())

    def read_mode(variant):
        return enum_constant("read_mode", variant)

    def chunk_step(variant):
        return enum_constant("chunk_step", variant)

    def write_mode(variant):
        return enum_constant("write_mode", variant)

    def more(variant):
        return enum_constant("more", variant)

    def too_large_what(variant):
        return enum_constant("too_large_what", variant)

    def some_of(prim, byte):
        """`some` of `byte` (`t_option_<prim>`)."""
        return builder.call(builder.field(kit.lower_use("option_" + prim), "some"), byte)

    def none_of(prim):
        return builder.call(builder.field(kit.lower_use("option_" + prim), "none"), builder.tuple())

    def some_usize(byte):
        return some_of("usize", byte)

    def none_usize():
        return none_of("usize")

    def found(option):
        """Whether the option `option` holds a value (i1)."""
        return builder.match_of(option, "__found", None, entry("some", true()), entry("none", false()))

    def payload(fields):
        """A variant's payload: the record of `fields` (name to expression), the empty tuple for none."""
        return builder.record(*[entry(name, value) for name, value in fields.items()]) if fields else builder.tuple()

    def throw(kind, **fields):
        return builder.call(
            kit.lower_field("lib", "throw"), builder.call(kit.lower_use("error_" + kind), payload(fields))
        )

    def malformed(reason, **fields):
        """Statement: what the peer sent is refused for `reason` (`MALFORMED_REASONS`; `syntax` over `offset`)."""
        return throw("malformed", reason=builder.call(kit.lower_use("malformed_reason_" + reason), payload(fields)))

    def misuse():
        """Statement: what the application asked is refused (`invalid`, no input position)."""
        return throw("invalid", offset=none_usize())

    def uv_constant(name):
        return kit.lower_field("uv", name)

    def stream():
        return builder.field(use("connection"), "stream")

    def buffer():
        return builder.field(use("connection"), "buffer")

    def state_field(name):
        """The place of the field `name` of the connection `connection`'s framing state (in its box)."""
        return builder.field(
            builder.call(builder.field(builder.field(use("connection"), "state"), "get"), builder.tuple()), name
        )

    def byte_length(bytes_):
        """The byte count of the byte vec `bytes_`, a usize."""
        return kit.number(builder.field(bytes_, "len"), "type_usize")

    def slice_length(slice):
        """The byte count of the byte slice `slice`, a usize."""
        return kit.number(builder.field(slice, "len"), "type_usize")

    def span_bytes(bytes_):
        """The bytes of the byte vec `bytes_` as a byte slice (the vec's slice: the span type)."""
        return builder.call(builder.field(bytes_, "slice"), builder.tuple())

    def sub_slice(slice, from_, to):
        """The byte slice `slice` from `from_` up to `to` (usizes; out of its range traps)."""
        return builder.call(builder.field(slice, "sub"), builder.tuple(from_, to))

    def buffered(from_, to):
        """The connection's read buffer from `from_` up to `to` (positions in it) as a byte slice."""
        return sub_slice(span_bytes(buffer()), from_, to)

    def unread():
        """The connection `connection`'s buffered bytes not yet taken (`unread`, usize)."""
        return kit.call("unread", use("connection"))

    def remaining(loop=None):
        """What is left until the deadline `deadline` (an absolute executor time, `executor.now`'s u64 milliseconds: the
        connection's stream's loop's, or the loop handle `loop` where there is no connection yet): 0 past it, so a
        wait given it times out at once."""
        if loop is None:
            return kit.call("remaining", use("connection"), use("deadline"))
        now = io.executor_call("now", use(loop))
        return builder.if_else(kit.greater_equal(now, use("deadline")), u64(0), kit.subtract(use("deadline"), now))

    def timed(operation):
        return io.executor_call("timeout", operation, remaining())

    def min_(first, second):
        return builder.if_else(kit.less(first, second), first, second)

    def wire(count):
        """The byte count `count` (a usize) as a count on the wire (u64, what is left of a declared body): lossless, a
        usize being at most 64 bits."""
        return kit.numeric_cast(count, "type_u64")

    def at(bytes_, i):
        """The byte `i` of the byte vec or slice `bytes_` (its `at`: out of range traps)."""
        return builder.call(builder.field(bytes_, "at"), i)

    def ascii_lowercase(byte):
        """The byte `byte` (u8) with an ASCII capital made small."""
        return builder.if_else(
            both(kit.greater_equal(byte, builder.number(ord("A"))), kit.less_equal(byte, builder.number(ord("Z")))),
            kit.add(byte, kit.number(32, "type_u8")),
            byte,
        )

    def blank(byte):
        return either(kit.equal(byte, builder.number(ord(" "))), kit.equal(byte, builder.number(ord("\t"))))

    def increment(name):
        return kit.set(use(name), kit.add(use(name), builder.number(1)))

    def span_text(name):
        """The text dependency `name`'s bytes (no NUL) as a byte slice (the slice's constructing cast over the
        constant's pointer and length)."""
        return builder.module_builder.as_(
            builder.tuple(kit.c_string(name), kit.number(kit.c_string_length(name), "type_usize")),
            kit.lower_use("span_of"),
        )

    def codec_read(prefix, source):
        return builder.call(
            builder.lower(builder.field(use("inarybay_llvm"), "read")),
            builder.tuple(kit.lower_use("codec"), builder.string(prefix), source),
        )

    def codec_write(prefix, value):
        """The message `prefix` written over `value` (an expression over a binding: the writer lends it): a new
        owned byte vec; the codec's refusal is `invalid`."""
        return builder.module_builder.try_catch_finally(
            builder.call(
                builder.lower(builder.field(use("inarybay_llvm"), "write")),
                builder.tuple(kit.lower_use("codec"), builder.string(prefix), value),
            ),
            # a write error has no input position
            ("__write_error", kit.lower_use("codec_error_type"), misuse()),
            None,
        )

    def gather_write(*spans):
        """Statements: the byte slices `spans` written to the connection's stream as one write (`executor.write_gather`
        over the connection's span vec, filled anew: what the stream does not take at once is copied, so nothing is
        held past the call), a failure thrown."""
        spans_vec = builder.field(use("connection"), "spans")
        return [
            kit.call_method(spans_vec, "clear"),
            *[kit.call_method(spans_vec, "push", span) for span in spans],
            builder.call(kit.lower_field("spans_write", "call"), builder.tuple(use("connection"), use("deadline"))),
        ]

    def text_write(name):
        """Statements: the text dependency `name` written to the connection's stream (in place), a failure thrown."""
        return gather_write(span_text(name))

    # --- dependencies ---
    def dependency(name, parameters, types, return_type, *statements):
        """A function dependency, throwing `error` when it is one that can fail (`THROWING`)."""
        signature = [
            entry("parameters", builder.tuple(*[use(type_name) for type_name in types])),
            entry("return_type", use(return_type)),
        ]
        if name in THROWING:
            function_type = builder.call(
                builder.field(use("lib"), "function_throws"), builder.record(*signature, entry("throws", use("error")))
            )
        else:
            function_type = builder.call(builder.field(use("lib"), "function"), builder.record(*signature))
        library_statements.append(let(name + "_function_type", function_type))
        library_function_dependency(
            builder,
            library_statements,
            "lib",
            name,
            parameters,
            use(name + "_function_type"),
            builder.module_builder.labeled("function", builder.sequence(*statements)),
        )

    # unread(connection): the connection's buffered bytes not yet taken (usize; the connection lent shared)
    dependency(
        "unread",
        ["connection"],
        ["connection_ref"],
        "type_usize",
        kit.return_(kit.subtract(state_field("end"), state_field("start"))),
    )

    # remaining(connection, deadline): `remaining` on the connection's stream's loop
    def now():
        return io.executor_call("stream_now", stream())

    dependency(
        "remaining",
        ["connection", "deadline"],
        ["connection_ref", "type_u64"],
        "type_u64",
        kit.return_(
            builder.if_else(kit.greater_equal(now(), use("deadline")), u64(0), kit.subtract(use("deadline"), now()))
        ),
    )

    def loop_over(label, variable, start, limit, *statements):
        """`variable` from `start` while below `limit`, `statements` each round."""
        return builder.sequence(
            let(variable, start),
            kit.loop(
                label,
                kit.if_(kit.greater_equal(use(variable), limit), kit.break_(label)),
                *statements,
                increment(variable),
            ),
        )

    def loop_index(label, limit, *statements):
        """`i` from 0 (usize) while below `limit`, `statements` each round."""
        return loop_over(label, "i", usize(0), limit, *statements)

    def text_is(first, second):
        """Whether the byte vec `first` (a place: a text, a header's name or value) is the byte slice `second`, ASCII
        case-insensitive."""
        return kit.call("range_eq", span_bytes(first), second)

    # range_eq(left, right): whether the byte slices `left` and `right` hold the same bytes, case-insensitive
    dependency(
        "range_eq",
        ["left", "right"],
        ["type_span", "type_span"],
        "type_i1",
        let("count", slice_length(use("right"))),
        kit.if_(kit.not_equal(slice_length(use("left")), use("count")), kit.return_(false())),
        loop_index(
            "compare",
            use("count"),
            kit.if_(
                kit.not_equal(ascii_lowercase(at(use("left"), use("i"))), ascii_lowercase(at(use("right"), use("i")))),
                kit.return_(false()),
            ),
        ),
        kit.return_(true()),
    )
    dependency(
        "text_equal",
        ["left", "right"],
        ["bytes_ref", "bytes_ref"],
        "type_i1",
        kit.return_(text_is(use("left"), span_bytes(use("right")))),
    )

    def header_at(i):
        """The header `i` of the headers `lines`, in place."""
        return at(use("lines"), i)

    # header_index(lines, name): the first header named the byte slice `name`
    dependency(
        "header_index",
        ["lines", "name"],
        ["headers_ref", "type_span"],
        "type_option_usize",
        loop_index(
            "find",
            builder.field(use("lines"), "len"),
            kit.if_(
                text_is(builder.field(header_at(use("i")), "name"), use("name")), kit.return_(some_usize(use("i")))
            ),
        ),
        kit.return_(none_usize()),
    )
    dependency(
        "header_find",
        ["lines", "name"],
        ["headers_ref", "bytes_ref"],
        "type_option_usize",
        kit.return_(kit.call("header_index", use("lines"), span_bytes(use("name")))),
    )

    def header_values(name, *statements):
        """A loop over the headers `lines` named by the byte slice `name`: `statements` over `value` (the value's bytes,
        a byte slice) and `count` (their number, usize)."""
        return loop_over(
            "fields",
            "field_index",
            usize(0),
            builder.field(use("lines"), "len"),
            kit.if_(
                text_is(builder.field(header_at(use("field_index")), "name"), name),
                let("value", span_bytes(builder.field(header_at(use("field_index")), "value"))),
                let("count", slice_length(use("value"))),
                *statements,
            ),
        )

    def val_at(j):
        """The byte `j` of the value `header_values` is at."""
        return at(use("value"), j)

    # list_count(lines, name, token): the elements of the comma lists the headers `name` hold (RFC 9110 5.6.1: empty
    # ones dropped, each trimmed of spaces and tabs), how many of them are `token` (case-insensitive) and whether the
    # last one is; both byte slices
    dependency(
        "list_count",
        ["lines", "name", "token"],
        ["headers_ref", "type_span", "type_span"],
        "type_counts",
        let("total", usize(0)),
        let("matched", usize(0)),
        let("last", false()),
        header_values(
            use("name"),
            let("from", usize(0)),
            loop_over(
                "elements",
                "j",
                usize(0),
                kit.add(use("count"), builder.number(1)),
                kit.if_(
                    or_(kit.equal(use("j"), use("count")), kit.equal(val_at(use("j")), builder.number(ord(",")))),
                    let("first", use("from")),
                    let("past", use("j")),
                    kit.loop(
                        "lead",
                        kit.if_(
                            or_(
                                kit.greater_equal(use("first"), use("past")), builder.not_(blank(val_at(use("first"))))
                            ),
                            kit.break_("lead"),
                        ),
                        increment("first"),
                    ),
                    kit.loop(
                        "trail",
                        kit.if_(
                            or_(
                                kit.greater_equal(use("first"), use("past")),
                                builder.not_(blank(val_at(kit.subtract(use("past"), builder.number(1))))),
                            ),
                            kit.break_("trail"),
                        ),
                        kit.set(use("past"), kit.subtract(use("past"), builder.number(1))),
                    ),
                    kit.if_(
                        kit.greater(use("past"), use("first")),
                        increment("total"),
                        kit.set(
                            use("last"),
                            kit.call("range_eq", sub_slice(use("value"), use("first"), use("past")), use("token")),
                        ),
                        kit.if_(use("last"), increment("matched")),
                    ),
                    kit.set(use("from"), kit.add(use("j"), builder.number(1))),
                ),
            ),
        ),
        kit.return_(
            builder.module_builder.as_(
                builder.record(
                    entry("total", use("total")), entry("matched", use("matched")), entry("last", use("last"))
                ),
                kit.lower_use("type_counts"),
            )
        ),
    )

    def listed(name, token):
        """Whether a header named by the byte slice `name` lists the byte slice `token` (`list_count`)."""
        return kit.greater(
            builder.field(kit.call("list_count", use("lines"), name, token), "matched"), builder.number(0)
        )

    dependency(
        "header_has_token",
        ["lines", "name", "token"],
        ["headers_ref", "bytes_ref", "bytes_ref"],
        "type_i1",
        kit.return_(listed(span_bytes(use("name")), span_bytes(use("token")))),
    )

    def between(byte, low, high):
        """Whether the byte `byte` is from the character `low` to `high`, both included."""
        return both(kit.greater_equal(byte, builder.number(ord(low))), kit.less_equal(byte, builder.number(ord(high))))

    def digit(byte):
        return between(byte, "0", "9")

    def length(kind, *fields):
        """A `type_length` of `kind` (`LENGTH_KINDS`) over `fields`."""
        payload = (
            builder.module_builder.as_(builder.record(*fields), kit.lower_use("length_declared_type"))
            if fields
            else builder.tuple()
        )
        return builder.call(kit.lower_use("type_length_" + kind), payload)

    def invalid_length():
        return kit.return_(length("invalid"))

    def digit_pushed(byte, refuse):
        """Statements: the decimal number `number` (u64) grown by the digit byte `byte` (u8), the statement `refuse` (it
        leaves) when the result would not fit a u64."""
        return [
            let("digit_value", kit.subtract(kit.numeric_cast(byte, "type_u64"), builder.number(ord("0")))),
            kit.if_(
                either(
                    kit.greater(use("number"), u64(U64_MAX_DIVIDED_BY_10)),
                    both(
                        kit.equal(use("number"), u64(U64_MAX_DIVIDED_BY_10)),
                        kit.greater(use("digit_value"), builder.number(U64_MAX_LAST_DIGIT)),
                    ),
                ),
                refuse,
            ),
            kit.set(use("number"), kit.add(kit.multiply(use("number"), builder.number(10)), use("digit_value"))),
        ]

    # content_length(lines): the length the `Content-Length` headers declare: each a comma list of decimal numbers
    # (RFC 9110 8.6), all the same; `absent` without one, `invalid` for anything else (an empty or non-decimal
    # element, differing numbers, one not fitting a u64)
    dependency(
        "content_length",
        ["lines"],
        ["headers_ref"],
        "type_length",
        let("found", length("absent")),
        header_values(
            span_text("string_content_length"),
            let("number", u64(0)),
            let("digits", usize(0)),
            let("after", false()),
            loop_over(
                "elements",
                "j",
                usize(0),
                kit.add(use("count"), builder.number(1)),
                kit.if_else(
                    or_(kit.equal(use("j"), use("count")), kit.equal(val_at(use("j")), builder.number(ord(",")))),
                    builder.sequence(
                        kit.if_(kit.equal(use("digits"), builder.number(0)), invalid_length()),
                        builder.match_of(
                            use("found"),
                            "__declared_length",
                            builder.sequence(),
                            entry(
                                "declared",
                                kit.if_(
                                    kit.not_equal(builder.field(use("__declared_length"), "length"), use("number")),
                                    invalid_length(),
                                ),
                            ),
                        ),
                        kit.set(use("found"), length("declared", entry("length", use("number")))),
                        kit.set(use("number"), u64(0)),
                        kit.set(use("digits"), usize(0)),
                        kit.set(use("after"), false()),
                    ),
                    builder.sequence(
                        let("digit", val_at(use("j"))),
                        kit.if_else(
                            blank(use("digit")),
                            kit.if_(kit.greater(use("digits"), builder.number(0)), kit.set(use("after"), true())),
                            builder.sequence(
                                kit.if_(either(builder.not_(digit(use("digit"))), use("after")), invalid_length()),
                                *digit_pushed(use("digit"), invalid_length()),
                                increment("digits"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        kit.return_(use("found")),
    )
    # digits_u64(text): the byte slice `text` as a decimal number: `some`, `none` for no digits, anything but digits or
    # a number not fitting a u64
    dependency(
        "digits_u64",
        ["text"],
        ["type_span"],
        "type_option_u64",
        let("number", u64(0)),
        let("count", slice_length(use("text"))),
        kit.if_(kit.equal(use("count"), builder.number(0)), kit.return_(none_of("u64"))),
        loop_index(
            "digits",
            use("count"),
            let("digit", at(use("text"), use("i"))),
            kit.if_(builder.not_(digit(use("digit"))), kit.return_(none_of("u64"))),
            *digit_pushed(use("digit"), kit.return_(none_of("u64"))),
        ),
        kit.return_(some_of("u64", use("number"))),
    )
    dependency(
        "text_u64",
        ["text"],
        ["bytes_ref"],
        "type_option_u64",
        kit.return_(kit.call("digits_u64", span_bytes(use("text")))),
    )

    def crlf_found_at(i):
        return both(
            kit.equal(at(use("data"), i), builder.number(ord("\r"))),
            kit.equal(at(use("data"), kit.add(i, builder.number(1))), builder.number(ord("\n"))),
        )

    # terminator_find(data, from, empty): the end of the first terminator starting at or past `from` within the byte
    # slice `data` (`some` of the length of what it ends, a usize), `none` when there is none yet: a CRLF; with `empty`,
    # the CRLF of an empty line (one at the start, or one right after another CRLF): a head's or a trailer section's
    # end. Each position from `from` is looked at once (a caller searches from where the last search stopped, the
    # length less one, as the bytes arrive).
    dependency(
        "terminator_find",
        ["data", "from", "empty"],
        ["type_span", "type_usize", "type_i1"],
        "type_option_usize",
        let("length", slice_length(use("data"))),
        let("i", use("from")),
        kit.loop(
            "scan",
            kit.if_(
                kit.greater(kit.add(use("i"), builder.number(CRLF_LENGTH)), use("length")), kit.return_(none_usize())
            ),
            kit.if_(
                crlf_found_at(use("i")),
                kit.if_(
                    builder.not_(use("empty")), kit.return_(some_usize(kit.add(use("i"), builder.number(CRLF_LENGTH))))
                ),
                kit.if_(kit.equal(use("i"), builder.number(0)), kit.return_(some_usize(usize(CRLF_LENGTH)))),
                kit.if_(
                    kit.greater_equal(use("i"), builder.number(CRLF_LENGTH)),
                    kit.if_(
                        crlf_found_at(kit.subtract(use("i"), builder.number(CRLF_LENGTH))),
                        kit.return_(some_usize(kit.add(use("i"), builder.number(CRLF_LENGTH)))),
                    ),
                ),
            ),
            increment("i"),
        ),
    )

    # header(name, value): a new header of two owned byte vecs (taken)
    dependency(
        "header",
        ["name", "value"],
        ["bytes", "bytes"],
        "type_Header",
        kit.return_(
            builder.module_builder.as_(
                builder.record(
                    entry("name", builder.call_method_no_argument(use("name"), "move")),
                    entry("value", builder.call_method_no_argument(use("value"), "move")),
                ),
                kit.lower_use("type_Header"),
            )
        ),
    )
    dependency(
        "header_value_is",
        ["lines", "i", "text"],
        ["headers_ref", "type_usize", "bytes_ref"],
        "type_i1",
        kit.return_(text_is(builder.field(header_at(use("i")), "value"), span_bytes(use("text")))),
    )
    dependency(
        "header_value_u64",
        ["lines", "i"],
        ["headers_ref", "type_usize"],
        "type_option_u64",
        kit.return_(kit.call("digits_u64", span_bytes(builder.field(header_at(use("i")), "value")))),
    )
    dependency(
        "connection_new",
        ["tcp_stream", "capacity"],
        ["stream", "type_usize"],
        "connection",
        # a buffer of no bytes could hold no head
        kit.if_(kit.equal(use("capacity"), builder.number(0)), misuse()),
        kit.return_(
            builder.module_builder.as_(
                builder.record(
                    entry("stream", use("tcp_stream")),
                    entry("buffer", io.executor_call("buffer_new", use("capacity"))),
                    entry(
                        "state",
                        builder.call(
                            kit.lower_use("state_new"),
                            builder.call(kit.lower_field("values", "zero"), kit.lower_use("type_state")),
                        ),
                    ),
                    entry("spans", builder.call(kit.lower_use("spans_new"), builder.tuple())),
                ),
                kit.lower_use("connection"),
            )
        ),
    )
    # (the field's place read as a value: a dependency's result is its own)
    dependency(
        "connection_keep_alive",
        ["connection"],
        ["connection_ref"],
        "type_i1",
        kit.return_(builder.module_builder.as_(state_field("keep_alive"), kit.lower_use("type_i1"))),
    )
    if instrumented:
        dependency(
            "connection_stats",
            ["connection"],
            ["connection_ref"],
            "type_stats",
            kit.return_(
                builder.module_builder.as_(
                    builder.record(*[entry(name, state_field(name)) for name, _ in STATS]), kit.lower_use("type_stats")
                )
            ),
        )
    dependency(
        "body_done",
        ["connection"],
        ["connection_ref"],
        "type_i1",
        kit.return_(kit.equal(state_field("read_mode"), read_mode("none"))),
    )

    def length_let(refuse):
        """Statements over the headers `lines`: `length` (an option of a u64) the `Content-Length` they declare, `none`
        without one; one declared badly (not one decimal number) is the statement `refuse` (a throw: that arm yields
        nothing)."""
        return [
            let(
                "length",
                builder.match_of(
                    kit.call("content_length", use("lines")),
                    "__content_length",
                    None,
                    entry("absent", none_of("u64")),
                    entry("declared", some_of("u64", builder.field(use("__content_length"), "length"))),
                    entry("invalid", refuse),
                ),
            )
        ]

    def transfer_coded(refuse, *statements):
        """Statement: when the headers `lines` hold a `Transfer-Encoding`, `statements` over `codings` (`list_count` of
        `chunked` in it), a `Content-Length` beside it `refuse`d first (RFC 9112 6.3: a message with both is refused,
        never one of them believed)."""
        return kit.if_(
            kit.call("transfer_encoded", use("lines")),
            kit.if_(found(use("length")), refuse),
            let(
                "codings",
                kit.call("transfer_codings", use("lines")),
            ),
            *statements,
        )

    def chunked_final():
        """Whether `codings` has `chunked` once, as its final coding (RFC 9112 6.3: what makes a message chunked)."""
        return both(
            builder.field(use("codings"), "last"),
            kit.equal(builder.field(use("codings"), "matched"), builder.number(1)),
        )

    def declared(*statements):
        """Statement: `statements` over `declared_length` (u64) when `length` (`length_let`) holds a
        `Content-Length`."""
        return builder.match_of(
            use("length"),
            "declared_length",
            None,
            entry("some", builder.sequence(*statements)),
            entry("none", builder.sequence()),
        )

    def connection_has(token):
        return listed(span_text("string_connection"), span_text(token))

    def version_let():
        """Statement: `version_1_0`, whether the message's `version` (`HTTP/1.<digit>`: the codec checks) is 1.0."""
        return let("version_1_0", kit.equal(at(use("version"), usize(VERSION_MINOR_AT)), builder.number(ord("0"))))

    # keep_alive_of(lines, mode, version_1_0): whether the connection stays open after the message of the headers
    # `lines` whose read `mode` and `version_1_0` these are: HTTP/1.1 unless `Connection` lists `close`; HTTP/1.0 only
    # when it lists `keep-alive` and not `close`; never after a body running until close, nor a chunked HTTP/1.0 one
    # (RFC 9112 6.1)
    dependency(
        "keep_alive_of",
        ["lines", "mode", "version_1_0"],
        ["headers_ref", "read_mode_type", "type_i1"],
        "type_i1",
        kit.if_(
            either(
                kit.equal(use("mode"), read_mode("until_close")),
                both(use("version_1_0"), kit.equal(use("mode"), read_mode("chunked"))),
            ),
            kit.return_(false()),
        ),
        # 1.0 closes unless asked, later versions keep unless asked
        kit.return_(
            builder.if_else(
                connection_has("string_close"),
                false(),
                builder.if_else(use("version_1_0"), connection_has("string_keep_alive"), true()),
            )
        ),
    )
    # transfer_codings(lines): `list_count` of `chunked` in the headers `lines`' `Transfer-Encoding`
    dependency(
        "transfer_codings",
        ["lines"],
        ["headers_ref"],
        "type_counts",
        kit.return_(
            kit.call("list_count", use("lines"), span_text("string_transfer_encoding"), span_text("string_chunked"))
        ),
    )
    # transfer_encoded(lines): whether the headers `lines` hold a `Transfer-Encoding`
    dependency(
        "transfer_encoded",
        ["lines"],
        ["headers_ref"],
        "type_i1",
        kit.return_(found(kit.call("header_index", use("lines"), span_text("string_transfer_encoding")))),
    )

    def keep_alive_let():
        """Statement: `keep_alive` (`keep_alive_of` the headers `lines`, the read `mode` and `version_1_0`)."""
        return [let("keep_alive", kit.call("keep_alive_of", use("lines"), use("mode"), use("version_1_0")))]

    def framed_read():
        """The `type_framing_read` of the locals `mode`, `left`, `keep_alive` and `expect`, returned."""
        return kit.return_(
            builder.module_builder.as_(
                builder.record(*[entry(name, use(name)) for name, _ in FRAMING_READ]),
                kit.lower_use("type_framing_read"),
            )
        )

    def length_read(declared_length):
        """Statements: a declared body of `declared_length` (u64) bytes to read: none when 0."""
        return [
            kit.set(use("left"), declared_length),
            kit.set(
                use("mode"),
                builder.if_else(kit.equal(declared_length, builder.number(0)), read_mode("none"), read_mode("length")),
            ),
        ]

    def byte_in(byte, chars):
        """Whether the byte `byte` is one of the Python string `chars`."""
        condition = kit.equal(byte, builder.number(ord(chars[0])))
        for character in chars[1:]:
            condition = either(condition, kit.equal(byte, builder.number(ord(character))))
        return condition

    def alpha(byte):
        return either(between(byte, "a", "z"), between(byte, "A", "Z"))

    def hex_digit(byte):
        return either(digit(byte), either(between(byte, "a", "f"), between(byte, "A", "F")))

    # host_valid(host): whether the byte slice `host` is a `uri-host [":" port]` (RFC 9112 3.2; RFC 3986 3.2.2-3.2.3):
    # an IP-literal (`[`, hex digits, `:` and `.`, `]`) or a reg-name (unreserved, sub-delims and pct-encoded bytes, as
    # many as there are: empty included), then nothing or `:` and digits (as many as there are)
    dependency(
        "host_valid",
        ["host"],
        ["type_span"],
        "type_i1",
        let("length", slice_length(use("host"))),
        let("i", usize(0)),
        kit.if_else(
            both(
                kit.greater(use("length"), builder.number(0)),
                kit.equal(at(use("host"), usize(0)), builder.number(ord("["))),
            ),
            builder.sequence(
                kit.set(use("i"), usize(1)),
                kit.loop(
                    "literal",
                    kit.if_(kit.greater_equal(use("i"), use("length")), kit.return_(false())),
                    kit.if_(kit.equal(at(use("host"), use("i")), builder.number(ord("]"))), kit.break_("literal")),
                    kit.if_(
                        builder.not_(
                            either(hex_digit(at(use("host"), use("i"))), byte_in(at(use("host"), use("i")), ":."))
                        ),
                        kit.return_(false()),
                    ),
                    increment("i"),
                ),
                # the literal has at least one byte between the brackets, and the closing one is passed
                kit.if_(kit.equal(use("i"), builder.number(1)), kit.return_(false())),
                increment("i"),
            ),
            kit.loop(
                "name",
                kit.if_(kit.greater_equal(use("i"), use("length")), kit.break_("name")),
                let("byte", at(use("host"), use("i"))),
                kit.if_(kit.equal(use("byte"), builder.number(ord(":"))), kit.break_("name")),
                kit.if_else(
                    kit.equal(use("byte"), builder.number(ord("%"))),
                    builder.sequence(
                        kit.if_(kit.greater(kit.add(use("i"), builder.number(3)), use("length")), kit.return_(false())),
                        kit.if_(
                            builder.not_(
                                both(
                                    hex_digit(at(use("host"), kit.add(use("i"), builder.number(1)))),
                                    hex_digit(at(use("host"), kit.add(use("i"), builder.number(2)))),
                                )
                            ),
                            kit.return_(false()),
                        ),
                        kit.set(use("i"), kit.add(use("i"), builder.number(3))),
                    ),
                    builder.sequence(
                        kit.if_(
                            builder.not_(
                                either(
                                    either(alpha(use("byte")), digit(use("byte"))),
                                    byte_in(use("byte"), "-._~!$&'()*+,;="),
                                )
                            ),
                            kit.return_(false()),
                        ),
                        increment("i"),
                    ),
                ),
            ),
        ),
        # what follows the host is nothing, or a port: `:` and digits
        kit.if_(kit.greater_equal(use("i"), use("length")), kit.return_(true())),
        kit.if_(kit.not_equal(at(use("host"), use("i")), builder.number(ord(":"))), kit.return_(false())),
        increment("i"),
        kit.loop(
            "port",
            kit.if_(kit.greater_equal(use("i"), use("length")), kit.return_(true())),
            kit.if_(builder.not_(digit(at(use("host"), use("i")))), kit.return_(false())),
            increment("i"),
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
    dependency(
        "framing_request",
        ["lines", "version"],
        ["headers_ref", "bytes_ref"],
        "type_framing_read",
        version_let(),
        let("hosts", usize(0)),
        header_values(
            span_text("string_host"),
            increment("hosts"),
            kit.if_(builder.not_(kit.call("host_valid", use("value"))), malformed("host")),
        ),
        kit.if_(
            either(
                kit.greater(use("hosts"), builder.number(1)),
                both(kit.equal(use("hosts"), builder.number(0)), builder.not_(use("version_1_0"))),
            ),
            refuse_malformed,
        ),
        kit.if_(
            both(use("version_1_0"), kit.call("transfer_encoded", use("lines"))),
            refuse_malformed,
        ),
        let("mode", read_mode("none")),
        let("left", u64(0)),
        *length_let(refuse_malformed),
        transfer_coded(
            refuse_malformed,
            kit.if_(builder.not_(chunked_final()), refuse_malformed),
            kit.if_(
                kit.not_equal(builder.field(use("codings"), "total"), builder.field(use("codings"), "matched")),
                throw("unsupported"),
            ),
            kit.set(use("mode"), read_mode("chunked")),
        ),
        kit.if_(kit.equal(use("mode"), read_mode("none")), declared(*length_read(use("declared_length")))),
        *keep_alive_let(),
        let(
            "expect",
            and_(
                both(builder.not_(use("version_1_0")), kit.not_equal(use("mode"), read_mode("none"))),
                listed(span_text("string_expect"), span_text("string_100_continue")),
            ),
        ),
        framed_read(),
    )

    def bodiless(status):
        """Whether a response's `status` (u16) says it has no body: 1xx, 204, 304."""
        return either(
            kit.less(status, builder.number(200)),
            either(kit.equal(status, builder.number(204)), kit.equal(status, builder.number(304))),
        )

    # a response has no body when `head_only` or its status says so; else it is chunked when `Transfer-Encoding` ends
    # in `chunked` (once: the codings before it are the application's to decode), runs until the peer closes when
    # that header names other codings (RFC 9112 6.3), else is of its `Content-Length`, else runs until close
    dependency(
        "framing_response",
        ["lines", "version", "status", "head_only"],
        ["headers_ref", "bytes_ref", "type_u16", "type_i1"],
        "type_framing_read",
        version_let(),
        let("mode", read_mode("until_close")),
        let("left", u64(0)),
        kit.if_else(
            either(use("head_only"), bodiless(use("status"))),
            kit.set(use("mode"), read_mode("none")),
            builder.sequence(
                *length_let(refuse_malformed),
                kit.if_else(
                    kit.call("transfer_encoded", use("lines")),
                    transfer_coded(
                        refuse_malformed,
                        kit.if_(
                            kit.greater(builder.field(use("codings"), "matched"), builder.number(1)), refuse_malformed
                        ),
                        kit.if_(chunked_final(), kit.set(use("mode"), read_mode("chunked"))),
                    ),
                    declared(*length_read(use("declared_length"))),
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
    dependency(
        "framing_write",
        ["lines", "none"],
        ["headers_ref", "type_i1"],
        "type_framing_write",
        let("mode", write_mode("none")),
        let("left", u64(0)),
        *length_let(misuse()),
        transfer_coded(
            misuse(),
            kit.if_(builder.not_(chunked_final()), misuse()),
            kit.set(use("mode"), write_mode("chunked")),
        ),
        kit.if_(
            kit.equal(use("mode"), write_mode("none")),
            declared(kit.set(use("left"), use("declared_length")), kit.set(use("mode"), write_mode("length"))),
        ),
        kit.if_(use("none"), kit.set(use("mode"), write_mode("none")), kit.set(use("left"), u64(0))),
        kit.return_(
            builder.module_builder.as_(
                builder.record(entry("mode", use("mode")), entry("left", use("left"))),
                kit.lower_use("type_framing_write"),
            )
        ),
    )

    # --- coroutines ---
    def coroutine(name, parameters, types, return_type, *statements):
        """A coroutine dependency throwing `error`, labeled `function` (`kit.return_` leaves it)."""
        library_statements.append(
            let(
                name + "_function_type",
                builder.call(
                    builder.field(use("lib"), "function_throws"),
                    builder.record(
                        entry("parameters", builder.tuple(*[use(type_name) for type_name in types])),
                        entry("return_type", use(return_type)),
                        entry("throws", use("error")),
                    ),
                ),
            )
        )
        library_coroutine_dependency(
            builder,
            library_statements,
            "lib",
            name,
            parameters,
            use(name + "_function_type"),
            builder.module_builder.labeled("function", builder.sequence(*statements)),
        )

    # spans_write(connection, deadline): the connection's span vec written to its stream as one write
    # (`executor.write_gather`), a failure thrown
    coroutine(
        "spans_write",
        ["connection", "deadline"],
        ["connection_mut", "type_u64"],
        "type_void",
        let(
            "written",
            io.await_operation(
                timed(
                    io.executor_call(
                        "write_gather", stream(), kit.call_method(builder.field(use("connection"), "spans"), "slice")
                    )
                )
            ),
        ),
        kit.if_(kit.less(use("written"), builder.number(0)), throw("io", code=use("written"))),
        kit.return_(),
    )

    # fill(connection, what, deadline) -> i64: more bytes from the peer into the buffer (what is unread moved to its
    # start when the end is reached): their count, 0 at the end of the stream; a full buffer holding one unfinished
    # message (`what`, a `too_large_what`) is `too_large`
    coroutine(
        "fill",
        ["connection", "what", "deadline"],
        ["connection_mut", "too_large_what_type", "type_u64"],
        "type_i64",
        let("capacity", byte_length(buffer())),
        kit.if_(
            kit.equal(state_field("start"), state_field("end")),
            kit.set(state_field("start"), usize(0)),
            kit.set(state_field("end"), usize(0)),
        ),
        kit.if_(
            kit.equal(state_field("end"), use("capacity")),
            kit.if_(kit.equal(state_field("start"), builder.number(0)), throw("too_large", what=use("what"))),
            kit.call_method(buffer(), "copy_within", builder.tuple(usize(0), state_field("start"), unread())),
            kit.set(state_field("end"), unread()),
            kit.set(state_field("start"), usize(0)),
        ),
        let(
            "received",
            io.read_within(
                stream(), buffer(), state_field("end"), kit.subtract(use("capacity"), state_field("end")), remaining()
            ),
        ),
        kit.if_(kit.equal(use("received"), uv_constant("e_eof")), kit.return_(i64(0))),
        kit.if_(kit.less(use("received"), builder.number(0)), throw("io", code=use("received"))),
        kit.set(state_field("end"), kit.add(state_field("end"), io.count(use("received")))),
        kit.return_(use("received")),
    )

    def fill():
        """In a coroutine taking `connection` and `deadline`, over the local `what` (what is being read, a
        `too_large_what`): `fill` awaited on them (its `call`: the connection's borrow reborrowed for the await)."""
        return builder.call(
            kit.lower_field("fill", "call"), builder.tuple(use("connection"), use("what"), use("deadline"))
        )

    # more_read(connection, more, what, deadline): when `more` says so (a loop round found too few bytes: `needed`, the
    # stream ending first `io {uv.e_eof}`; or a body running until close: `until_close`, the stream ending the body),
    # the buffer filled (`fill` over `what`). The one place a loop fills.
    coroutine(
        "more_read",
        ["connection", "more", "what", "deadline"],
        ["connection_mut", "more_type", "too_large_what_type", "type_u64"],
        "type_void",
        kit.if_(
            kit.not_equal(use("more"), more("none")),
            kit.if_(
                kit.equal(fill(), builder.number(0)),
                kit.if_(
                    kit.not_equal(use("more"), more("until_close")),
                    throw("io", code=kit.numeric_cast(uv_constant("e_eof"), "type_i64")),
                ),
                kit.set(state_field("read_mode"), read_mode("none")),
            ),
        ),
        kit.return_(),
    )

    def more_read():
        """Statements, in a coroutine taking `connection` and `deadline`, over the locals `more` and `what`:
        `more_read` awaited in place, then `more` none."""
        return builder.sequence(
            builder.call(
                kit.lower_field("more_read", "call"),
                builder.tuple(use("connection"), use("more"), use("what"), use("deadline")),
            ),
            kit.set(use("more"), more("none")),
        )

    def counted(name, amount):
        """Statements: the instrumented build's parsing cost `name` (`STATS`) grown by `amount` (u64); nothing in the
        library."""
        return [kit.set(state_field(name), kit.add(state_field(name), amount))] if instrumented else []

    def crlf_skipped():
        """Statement: empty lines buffered before a request line dropped (RFC 9112 2.2: a server ignores at least one
        CRLF before a request-line; every one here); the terminator search starts over after them."""
        return kit.loop(
            "crlf",
            kit.if_(
                or_(
                    kit.less(unread(), builder.number(CRLF_LENGTH)),
                    builder.not_(
                        both(
                            kit.equal(at(buffer(), state_field("start")), builder.number(ord("\r"))),
                            kit.equal(
                                at(buffer(), kit.add(state_field("start"), builder.number(1))),
                                builder.number(ord("\n")),
                            ),
                        )
                    ),
                ),
                kit.break_("crlf"),
            ),
            kit.set(state_field("start"), kit.add(state_field("start"), builder.number(CRLF_LENGTH))),
            kit.set(state_field("scan"), usize(0)),
        )

    # terminator_scan(connection, lines): the length of the buffered message up to its terminator (`terminator_find`
    # from the connection's `scan`, a head's empty line when `lines`, else a chunk line's CRLF), the next search
    # starting at 0; none before it has arrived: every position a terminator could begin at with the bytes there was
    # looked at, the next search starts at the last byte (a CRLF's first byte may be the last one there)
    dependency(
        "terminator_scan",
        ["connection", "lines"],
        ["connection_mut", "type_i1"],
        "type_option_usize",
        let("count", unread()),
        let(
            "head_length",
            builder.match_of(
                kit.call(
                    "terminator_find",
                    buffered(state_field("start"), state_field("end")),
                    state_field("scan"),
                    use("lines"),
                ),
                "__found",
                None,
                entry("some", use("__found")),
                entry(
                    "none",
                    builder.sequence(
                        let(
                            "__next",
                            builder.if_else(
                                kit.greater(use("count"), builder.number(0)),
                                kit.subtract(use("count"), builder.number(1)),
                                usize(0),
                            ),
                        ),
                        kit.if_(
                            kit.greater(use("__next"), state_field("scan")),
                            *counted("scanned", wire(kit.subtract(use("__next"), state_field("scan")))),
                            kit.set(state_field("scan"), use("__next")),
                        ),
                        kit.return_(none_usize()),
                    ),
                ),
            ),
        ),
        # positions up to the terminator's start looked at
        *counted(
            "scanned",
            wire(kit.subtract(kit.subtract(use("head_length"), builder.number(CRLF_LENGTH - 1)), state_field("scan"))),
        ),
        kit.set(state_field("scan"), usize(0)),
        *counted("parses", u64(1)),
        kit.return_(some_usize(use("head_length"))),
    )

    def parse(label, prefix, again, *on_value):
        """A loop parsing the message `prefix` in place from the buffered bytes: `on_value` statements over `parsed`
        (`{value, position}`), which leave the loop. The codec runs once, over the bytes up to the message's terminator
        (an empty line's CRLF, a chunk line's CRLF: `terminator_find`, searched from where the last round stopped,
        the connection's `scan`): until it has arrived the head is read further (`more` set and the loop `again`
        next: this one, starting with `more_read`, or an enclosing one that does), so a head arriving a byte at a
        time costs each byte one look. Whatever the codec refuses of the bytes up to the terminator is
        `malformed` (`syntax`, its offset where in the head; a request line whose well-formed version is not 1.x
        `version`: `version_bad`). A request's empty lines before it are dropped first. The local `what` names the
        message to `too_large`."""
        return kit.loop(
            label,
            *([more_read()] if again == label else []),
            *([crlf_skipped()] if prefix == "request" else []),
            let("count", unread()),
            let(
                "head_length",
                builder.match_of(
                    kit.call("terminator_scan", use("connection"), false() if prefix == "chunk" else true()),
                    "__found",
                    None,
                    entry("some", use("__found")),
                    entry(
                        "none",
                        builder.sequence(
                            kit.set(use("more"), more("needed")),
                            kit.set(use("what"), too_large_what(TOO_LARGE_WHAT[prefix])),
                            kit.continue_(again),
                        ),
                    ),
                ),
            ),
            let("head", buffered(state_field("start"), kit.add(state_field("start"), use("head_length")))),
            # the read alone is guarded (a guard has one exception type)
            let(
                "parsed",
                builder.module_builder.try_catch_finally(
                    codec_read(prefix, use("head")),
                    ("__parse_error", kit.lower_use("codec_error_type"), refused_head(prefix)),
                    None,
                ),
            ),
            *on_value,
        )

    def refused_head(prefix):
        """Statement: the codec's refusal `__pe` of the head `head` (a byte slice) as `malformed`: a request line's
        bad version `version`, else `syntax` at the codec's offset (a read error always has one)."""
        return builder.match_of(
            builder.field(use("__parse_error"), "offset"),
            "__at",
            None,
            entry(
                "some",
                builder.sequence(
                    *(
                        [kit.if_(kit.call("version_bad", use("head")), malformed("version"))]
                        if prefix == "request"
                        else []
                    ),
                    malformed("syntax", offset=use("__at")),
                ),
            ),
            entry("none", kit.trap()),
        )

    def space_skipped(label):
        """Statements: `i` moved past the next space of the byte slice `head` (false returned when there is none
        before the end `length`)."""
        return [
            kit.loop(
                label,
                kit.if_(kit.greater_equal(use("i"), use("length")), kit.return_(false())),
                kit.if_(kit.equal(at(use("head"), use("i")), builder.number(ord(" "))), kit.break_(label)),
                increment("i"),
            ),
            increment("i"),
        ]

    # version_bad(head): whether the request line starting the byte slice `head` (what the codec refused) has a
    # well-formed version (the bytes after its second space up to CR: `HTTP/<digit>.<digit>`) whose major version is
    # not 1: what a server answers 505 to (RFC 9110 15.6.6); a version token not of that form is syntax
    dependency(
        "version_bad",
        ["head"],
        ["type_span"],
        "type_i1",
        let("length", slice_length(use("head"))),
        let("i", usize(0)),
        *space_skipped("method"),
        *space_skipped("target"),
        let("from", use("i")),
        kit.loop(
            "version",
            kit.if_(kit.greater_equal(use("i"), use("length")), kit.return_(false())),
            kit.if_(kit.equal(at(use("head"), use("i")), builder.number(ord("\r"))), kit.break_("version")),
            increment("i"),
        ),
        kit.if_(
            kit.not_equal(kit.subtract(use("i"), use("from")), builder.number(VERSION_LENGTH)), kit.return_(false())
        ),
        *[
            kit.if_(
                kit.not_equal(at(use("head"), kit.add(use("from"), builder.number(j))), builder.number(ord(character))),
                kit.return_(false()),
            )
            for j, character in enumerate(VERSION_PREFIX)
        ],
        let("major", at(use("head"), kit.add(use("from"), builder.number(VERSION_MAJOR_AT)))),
        kit.return_(
            both(
                both(digit(use("major")), kit.not_equal(use("major"), builder.number(ord("1")))),
                both(
                    kit.equal(
                        at(use("head"), kit.add(use("from"), builder.number(VERSION_MAJOR_AT + 1))),
                        builder.number(ord(".")),
                    ),
                    digit(at(use("head"), kit.add(use("from"), builder.number(VERSION_MINOR_AT)))),
                ),
            )
        ),
    )

    def consumed():
        """Statement: the parsed head's bytes taken off the buffer (the codec's position, a usize)."""
        return kit.set(state_field("start"), kit.add(state_field("start"), builder.field(use("parsed"), "position")))

    def body_unfinished_refused():
        """Statement: a head read while the body before it is unfinished is the application's misuse (it reads or
        discards the body first)."""
        return kit.if_(kit.not_equal(state_field("read_mode"), read_mode("none")), misuse())

    def state_read_set(framing_call):
        """Statements: the framing of the head just read (`framing_call`, a `type_framing_read`) as the body to read."""
        return [
            let("framing", framing_call),
            kit.set(state_field("read_mode"), builder.field(use("framing"), "mode")),
            kit.set(state_field("read_left"), builder.field(use("framing"), "left")),
            kit.set(state_field("read_chunk"), chunk_step("head")),
            kit.set(state_field("keep_alive"), builder.field(use("framing"), "keep_alive")),
            kit.set(state_field("expect"), builder.field(use("framing"), "expect")),
        ]

    coroutine(
        "request_read",
        ["connection", "deadline"],
        ["connection_mut", "type_u64"],
        "type_Request",
        body_unfinished_refused(),
        let("more", more("none")),
        let("what", too_large_what("head")),
        parse(
            "head",
            "request",
            "head",
            consumed(),
            let("message", builder.field(use("parsed"), "value")),
            *state_read_set(
                kit.call(
                    "framing_request",
                    builder.field(use("message"), "headers"),
                    builder.field(use("message"), "version"),
                )
            ),
            kit.return_(use("message")),
        ),
    )
    coroutine(
        "response_read",
        ["connection", "head_only", "deadline"],
        ["connection_mut", "type_i1", "type_u64"],
        "type_Response",
        body_unfinished_refused(),
        let("more", more("none")),
        let("what", too_large_what("head")),
        parse(
            "head",
            "response",
            "head",
            consumed(),
            let("message", builder.field(use("parsed"), "value")),
            *state_read_set(
                kit.call(
                    "framing_response",
                    builder.field(use("message"), "headers"),
                    builder.field(use("message"), "version"),
                    builder.field(use("message"), "status"),
                    use("head_only"),
                )
            ),
            kit.return_(use("message")),
        ),
    )

    def in_state(mode, chunk=None):
        test = kit.equal(state_field("read_mode"), read_mode(mode))
        if chunk is not None:
            test = both(test, kit.equal(state_field("read_chunk"), chunk_step(chunk)))
        return test

    def continued():
        """Statement: the `100 Continue` the request read last expects (RFC 9110 10.1.1) sent, once, now that the
        application first reads its body, unless body bytes have arrived already (the peer did not wait) or the
        body is over; the expectation is met either way."""
        return kit.if_(
            state_field("expect"),
            kit.set(state_field("expect"), false()),
            kit.if_(
                both(
                    kit.not_equal(state_field("read_mode"), read_mode("none")), kit.equal(unread(), builder.number(0))
                ),
                *text_write("string_continue_line"),
            ),
        )

    # body_next(connection, deadline) -> option(u64): the current body read on until bytes of it are buffered: the most
    # of them a take may have (`read_left` of a declared body, the buffered bytes of one running until close; a take
    # then `body_taken`), none when the body is over
    coroutine(
        "body_next",
        ["connection", "deadline"],
        ["connection_mut", "type_u64"],
        "type_option_u64",
        builder.sequence(
            continued(),
            let("more", more("none")),
            let("what", too_large_what("chunk_line")),
            kit.loop(
                "body",
                kit.if_(in_state("none"), kit.return_(none_of("u64"))),
                more_read(),
                # declared bytes: a length's, or a chunk's data
                kit.if_(
                    either(in_state("length"), in_state("chunked", "data")),
                    kit.if_(
                        kit.equal(unread(), builder.number(0)),
                        kit.set(use("more"), more("needed")),
                        kit.continue_("body"),
                    ),
                    kit.return_(some_of("u64", state_field("read_left"))),
                ),
                # the CRLF after a chunk's data
                kit.if_(
                    in_state("chunked", "crlf"),
                    kit.if_(
                        kit.less(unread(), builder.number(2)),
                        kit.set(use("more"), more("needed")),
                        kit.continue_("body"),
                    ),
                    kit.if_(
                        either(
                            kit.not_equal(at(buffer(), state_field("start")), builder.number(ord("\r"))),
                            kit.not_equal(
                                at(buffer(), kit.add(state_field("start"), builder.number(1))),
                                builder.number(ord("\n")),
                            ),
                        ),
                        malformed("chunk"),
                    ),
                    kit.set(state_field("start"), kit.add(state_field("start"), builder.number(2))),
                    kit.set(state_field("read_chunk"), chunk_step("head")),
                    kit.continue_("body"),
                ),
                # a chunk's size line: 0 ends the chunks, the trailers follow
                kit.if_(
                    in_state("chunked", "head"),
                    parse(
                        "chunk",
                        "chunk",
                        "body",
                        consumed(),
                        let("size", builder.field(builder.field(use("parsed"), "value"), "size")),
                        kit.if_else(
                            kit.equal(use("size"), builder.number(0)),
                            kit.set(state_field("read_chunk"), chunk_step("trailers")),
                            builder.sequence(
                                kit.set(state_field("read_left"), use("size")),
                                kit.set(state_field("read_chunk"), chunk_step("data")),
                            ),
                        ),
                        kit.break_("chunk"),
                    ),
                    kit.continue_("body"),
                ),
                kit.if_(
                    in_state("chunked", "trailers"),
                    parse(
                        "trailers",
                        "trailers",
                        "body",
                        consumed(),
                        kit.set(state_field("read_mode"), read_mode("none")),
                        kit.break_("trailers"),
                    ),
                    kit.continue_("body"),
                ),
                # until the peer closes
                kit.if_(
                    kit.equal(unread(), builder.number(0)),
                    kit.set(use("more"), more("until_close")),
                    kit.continue_("body"),
                ),
                kit.return_(some_of("u64", wire(unread()))),
            ),
        ),
    )
    # body_taken(connection, count): `count` (usize) bytes of the current body taken off the buffer (after
    # `body_next`): what is left of a declared body counted down, its end the next state
    dependency(
        "body_taken",
        ["connection", "count"],
        ["connection_mut", "type_usize"],
        "type_void",
        kit.if_(
            either(in_state("length"), in_state("chunked", "data")),
            kit.set(state_field("read_left"), kit.subtract(state_field("read_left"), wire(use("count")))),
            kit.if_(
                kit.equal(state_field("read_left"), builder.number(0)),
                kit.if_else(
                    in_state("length"),
                    kit.set(state_field("read_mode"), read_mode("none")),
                    kit.set(state_field("read_chunk"), chunk_step("crlf")),
                ),
            ),
        ),
        kit.return_(),
    )

    def body_take(on_none, take, taken):
        """Statements: `body_next` awaited in place; none is `on_none`, else `take(limit)` statements taking at most
        `limit` (a wire count) buffered bytes, binding their count `count` (usize) and taking them off the buffer,
        `body_taken` of them, then `taken`."""
        return builder.match_of(
            builder.call(kit.lower_field("body_next", "call"), builder.tuple(use("connection"), use("deadline"))),
            "limit",
            None,
            entry(
                "some",
                builder.sequence(*take(use("limit")), kit.call("body_taken", use("connection"), use("count")), taken),
            ),
            entry("none", on_none),
        )

    def limited(limit):
        """Statements: the take's `count` cut to `limit` (a wire count) when given: a limit below a usize count
        fits a usize."""
        return [
            kit.if_(
                kit.less(limit_value, wire(use("count"))),
                kit.set(use("count"), kit.numeric_cast(limit_value, "type_usize")),
            )
            for limit_value in limit
        ]

    coroutine(
        "body_read",
        ["connection", "buffer", "at", "deadline"],
        ["connection_mut", "buffer_mut", "type_usize", "type_u64"],
        "type_option_usize",
        # a range of no bytes could not tell bytes from the body's end
        kit.if_(kit.greater_equal(use("at"), byte_length(use("buffer"))), misuse()),
        let("room", kit.subtract(byte_length(use("buffer")), use("at"))),
        body_take(
            kit.return_(none_usize()),
            lambda *limit: [
                let("count", min_(use("room"), unread())),
                *limited(limit),
                kit.call_method(
                    use("buffer"),
                    "copy_from",
                    builder.tuple(
                        use("at"), buffered(state_field("start"), kit.add(state_field("start"), use("count")))
                    ),
                ),
                kit.set(state_field("start"), kit.add(state_field("start"), use("count"))),
            ],
            kit.return_(some_usize(use("count"))),
        ),
    )
    coroutine(
        "body_discard",
        ["connection", "deadline"],
        ["connection_mut", "type_u64"],
        "type_void",
        kit.loop(
            "body",
            body_take(
                kit.return_(),
                lambda *limit: [
                    let("count", unread()),
                    *limited(limit),
                    kit.set(state_field("start"), kit.add(state_field("start"), use("count"))),
                ],
                kit.continue_("body"),
            ),
        ),
    )

    def write_head(name, parameters, types, prefix, none):
        """The coroutine writing a head of `prefix` (the parameter `message`, borrowed: `<prefix>_ref`, the codec's
        lent root; the head is serialized from the borrowed message, and the bytes made move into the write): the
        body framing to write is the head's, none when `none`. The framing becomes the connection's once the head is
        written; a body before it unfinished (chunked, or a length not all written) is the application's misuse. A
        `100 Continue` still expected is not sent afterwards: this response answers the request."""
        coroutine(
            name,
            ["connection", "message"] + parameters + ["deadline"],
            ["connection_mut", prefix + "_ref"] + types + ["type_u64"],
            "type_void",
            kit.if_(
                either(
                    kit.equal(state_field("write_mode"), write_mode("chunked")),
                    both(
                        kit.equal(state_field("write_mode"), write_mode("length")),
                        kit.not_equal(state_field("write_left"), builder.number(0)),
                    ),
                ),
                misuse(),
            ),
            let("framing", kit.call("framing_write", builder.field(use("message"), "headers"), none)),
            let("written", codec_write(prefix, use("message"))),
            let("written_length", byte_length(use("written"))),
            let(
                "__written",
                io.await_operation(
                    timed(
                        io.executor_call(
                            "write_own",
                            stream(),
                            builder.call_method_no_argument(use("written"), "move"),
                            use("written_length"),
                        )
                    )
                ),
            ),
            kit.if_(kit.less(use("__written"), builder.number(0)), throw("io", code=use("__written"))),
            kit.set(state_field("expect"), false()),
            kit.set(state_field("write_mode"), builder.field(use("framing"), "mode")),
            kit.set(state_field("write_left"), builder.field(use("framing"), "left")),
        )

    write_head("request_write", [], [], "request", false())
    # a status outside 100..999 is the codec's refusal (`invalid`)
    write_head(
        "response_write",
        ["head_only"],
        ["type_i1"],
        "response",
        either(use("head_only"), bodiless(builder.field(use("message"), "status"))),
    )
    coroutine(
        "body_write",
        ["connection", "data", "at", "length", "deadline"],
        ["connection_mut", "bytes_ref", "type_usize", "type_usize", "type_u64"],
        "type_void",
        # the range lies in the data
        kit.if_(
            or_(
                kit.greater(use("at"), byte_length(use("data"))),
                kit.greater(use("length"), kit.subtract(byte_length(use("data")), use("at"))),
            ),
            misuse(),
        ),
        let("range", sub_slice(span_bytes(use("data")), use("at"), kit.add(use("at"), use("length")))),
        kit.if_(
            kit.equal(state_field("write_mode"), write_mode("length")),
            kit.if_(kit.greater(wire(use("length")), state_field("write_left")), misuse()),
            kit.set(state_field("write_left"), kit.subtract(state_field("write_left"), wire(use("length")))),
            *gather_write(use("range")),
            kit.return_(),
        ),
        kit.if_(kit.not_equal(state_field("write_mode"), write_mode("chunked")), misuse()),
        kit.if_(kit.equal(use("length"), builder.number(0)), kit.return_()),
        # one chunk, one write: the size line, the data, CRLF
        let(
            "chunk_head",
            builder.module_builder.as_(
                builder.record(entry("size", wire(use("length")))), kit.lower_use("type_ChunkHead")
            ),
        ),
        let("size_line", codec_write("chunk", use("chunk_head"))),
        *gather_write(span_bytes(use("size_line")), use("range"), span_text("string_crlf")),
    )
    coroutine(
        "body_end",
        ["connection", "deadline"],
        ["connection_mut", "type_u64"],
        "type_void",
        kit.if_(
            kit.equal(state_field("write_mode"), write_mode("length")),
            kit.if_(kit.not_equal(state_field("write_left"), builder.number(0)), misuse()),
        ),
        kit.if_(kit.equal(state_field("write_mode"), write_mode("chunked")), *text_write("string_last_chunk")),
        kit.set(state_field("write_mode"), write_mode("none")),
    )
    coroutine(
        "shutdown",
        ["connection", "deadline"],
        ["connection_mut", "type_u64"],
        "type_void",
        let("status", io.await_operation(timed(io.executor_call("shutdown", stream())))),
        kit.if_(kit.less(use("status"), builder.number(0)), throw("io", code=use("status"))),
    )
    coroutine(
        "drain",
        ["connection", "deadline"],
        ["connection_mut", "type_u64"],
        "type_void",
        # what is buffered is dropped with the rest: the connection serves nothing more
        kit.set(state_field("start"), usize(0)),
        kit.set(state_field("end"), usize(0)),
        kit.set(state_field("read_mode"), read_mode("none")),
        kit.loop(
            "drain",
            let("received", io.read_within(stream(), buffer(), usize(0), byte_length(buffer()), remaining())),
            kit.if_(kit.equal(use("received"), uv_constant("e_eof")), kit.return_()),
            kit.if_(kit.less(use("received"), builder.number(0)), throw("io", code=use("received"))),
        ),
    )
    coroutine(
        "connect",
        ["loop", "host", "port", "capacity", "deadline"],
        ["loop_ref", "bytes_ref", "type_u16", "type_usize", "type_u64"],
        "connection",
        # a buffer of no bytes could hold no head: refused before any resolving
        kit.if_(kit.equal(use("capacity"), builder.number(0)), misuse()),
        let(
            "address_list",
            builder.match_of(
                io.resolve(use("host"), use("port"), remaining("loop")),
                "resolved",
                None,
                entry("addresses", builder.call(builder.field(use("resolved"), "move"), builder.tuple())),
                entry("error", throw("io", code=kit.numeric_cast(use("resolved"), "type_i64"))),
            ),
        ),
        let("count", io.executor_call("addresses_length", use("address_list"))),
        let("last", kit.numeric_cast(uv_constant("e_ai_noname"), "type_i64")),
        loop_index(
            "addresses",
            use("count"),
            let("tcp_stream", io.executor_call("tcp_new", use("loop"))),
            let("status", io.tcp_connect(use("tcp_stream"), use("address_list"), use("i"), remaining("loop"))),
            kit.if_(
                kit.equal(use("status"), builder.number(0)),
                kit.return_(
                    kit.call(
                        "connection_new",
                        builder.call(builder.field(use("tcp_stream"), "move"), builder.tuple()),
                        use("capacity"),
                    )
                ),
            ),
            kit.set(use("last"), use("status")),
        ),
        throw("io", code=use("last")),
    )

    members = ["connection", "connection_ref", "connection_mut", "error", "request_ref", "response_ref"]
    members += ["error_" + kind for kind in ERROR_KINDS]
    members += ["malformed_reason"] + ["malformed_reason_" + reason for reason in MALFORMED_REASONS]
    members += ["too_large_what_type"] + ["too_large_what_" + what for what in ENUMS[-1][1]]
    members += [f"{name}_{part}" for name in ["bytes", "headers"] for part in ["ref", "mut", "new"]]
    members += ["bytes", "headers"]
    members += ["type_" + name for name in PUBLIC_MODEL_TYPES]
    members += ["text_equal", "text_u64", "header", "header_find", "header_value_is", "header_value_u64"]
    members += ["header_has_token", "connection_new", "connection_keep_alive", "body_done"]
    if instrumented:
        members += ["connection_stats", "type_stats"]
    members += COROUTINES
    return library_statements, members


def module(builder, instrumented=False):
    """The library (`http.atz`), or with `instrumented` the build the tests import (`FILE_INSTRUMENTED`: the
    parsing cost counted, `connection_stats`)."""
    top = []
    _TARGET.imports(builder, top, libraries=("union", "option", "enum", "vec"))
    top.append(builder.let("libc", builder.import_local("libc", "libc_hosted.atz")))
    top.append(builder.let("box", builder.import_local("box", box.FILES[box.BOX])))
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes.atz")))
    top.append(builder.let("values", builder.import_local("values", values.FILE)))
    top.append(builder.let("themodel", builder.import_local("themodel", themodel.FILE)))
    top.append(builder.let("themodel_llvm", builder.import_local("themodel_llvm", themodel_llvm.FILE)))
    top.append(builder.let("inarybay_llvm", builder.import_local("inarybay_llvm", inarybay_llvm.FILE)))
    top.append(builder.let("uv", builder.import_local("uv", "libuv_1_52.atz")))
    top.append(builder.let("executor", builder.import_local("executor", "executor_uv.atz")))

    top.append(builder.let("proto", builder.import_local("proto", protocol.FILE)))
    label = "http_instrumented.library" if instrumented else "http.library"
    const_function_library_module(
        builder, top, label, "library", lambda inner_builder: lib_body(inner_builder, instrumented), "proto"
    )
    return top
