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
  one over a connected or accepted stream (`cap` a usize: zero is a bug, it traps); `conn_ref`/`conn_mut` are
  lifetimes.atz's borrows of it, what the coroutines take.
- `deadline` arguments (u64) are absolute executor times (`ex.now()` in milliseconds): every wait on the peer inside
  a call ends there with `io {code: uv.e_timedout}`, whatever came before, so a request or a response has one
  deadline across its head and body.
- the heads are the protocol's (http-proto.atz), as the application reads and writes them: `t_Request` is
  `{method, target, version, headers}` and `t_Response` `{version, status, reason, headers}` (llvm records, owned
  through their fields; `status` a u16, 100..999 both ways, `reason` the text after it, empty when the status line has
  none). `bytes` is the owned byte vec text is (`bytes_ref`, `bytes_mut`; `bytes_new(())` an owned empty one: the
  vec's own `push`/`extend` fill it; an executor `ex.buf` is the same vec), `headers` the owned vec of header lines
  `t_HeaderLine` (`headers_ref`, `headers_mut`, `headers_new`), in order: a union of `Field` (a `t_Header`, `{name,
  value}`) and `End` (the empty line ending the head: the last line, once; a head written otherwise is `invalid`). A
  line is matched in place, its header bound as a borrow of the element (`match lines.at(i) { Field(h) => h.name
  ... }`). `graph` and `codec` are the protocol's.
- `error` is a union (an llvm exception; every coroutine throws it): `io {code}` (an executor status, i64:
  `uv.e_timedout` past the deadline, `uv.e_eof` when the peer ends the stream inside a head or a declared body,
  `uv.e_ai_*` when a name does not resolve, `uv.e_connrefused`, ...), `malformed {offset}` (a head or chunk framing
  the peer sent that the codec refuses (see http-proto.atz: a method or header name not a token, a control byte in a
  target, value or reason, a version not `HTTP/1.<digit>`, a status not three digits or below 100, ...) or one it is
  short of bytes for once the head's terminator has arrived; `offset` (an option of a usize) `some` of where in the
  head, `none` for framing the library refuses: a `Content-Length` that is not a decimal number or a list of
  differing ones, a request without exactly one `Host` (none in HTTP/1.1, more than one in any version: RFC 9112
  3.2), both `Transfer-Encoding` and `Content-Length` (request smuggling, RFC 9112 6.3), a `Transfer-Encoding` other
  than the one coding `chunked`, a chunk not followed by CRLF), `too_large {limit}` (a head longer than the
  connection's buffer, `limit` its capacity: usize) and `invalid {offset}` (what the application asked that the
  library refuses: a head it built that the codec refuses to write, a header name or value with forbidden bytes
  (header injection), a status outside 100..999, header lines not ended by the one end line (`offset` `none`: a write
  has no input position), the same framing refusals as `malformed`, a head read while the body before it is
  unfinished, a head written while the body before it is, a body write past the declared length, with no body
  declared or of a range outside its data, a body ended short of it, a `body_read` range of no bytes, a host name
  holding a NUL); `error_<kind>` are the variants' constructors. Nothing the peer sends and nothing the application
  asks out of turn traps.

Coroutines (each but `connect` takes `conn: conn_mut` first and a deadline last; a coroutine is awaited in place by
its `call`, a plain call in the application's coroutine, `request_read.call(conn, deadline)`, which lends the
borrowed connection for the await):
- `request_read(conn, deadline)` -> `t_Request`: the next request head; its body's framing is recorded for
  `body_read` (`Transfer-Encoding: chunked`, else `Content-Length: n` with n > 0, else no body) and whether the peer
  allows the connection to serve another request after it (`conn_keep_alive`: HTTP/1.1 without a `close` in
  `Connection`, or HTTP/1.0 with a `keep-alive` and no `close` there; `Connection` read as a comma list of tokens,
  case-insensitive; never for a chunked HTTP/1.0 message). Bytes already buffered past the previous body (a
  pipelined request) are read first.
- `response_read(conn, deadline, head_only)` -> `t_Response`: the next response head; `head_only` (i1) says the
  request was HEAD, so the response has no body whatever it declares, as a 1xx, 204 or 304 has none; else chunked,
  `Content-Length`, or (neither) a body running until the peer closes (the connection then not kept).
- `body_read(conn, buf, at, deadline)` -> usize: the next bytes of the current body copied into `buf` (an `ex.buf`,
  borrowed mutably) from `at` (usize) to its end: their count, 0 once the body is over (a chunked body's last chunk
  read and its trailers parsed and dropped), so a body is read in a loop until 0; `at` not below the buffer's length
  is `invalid`. A peer closing inside a declared body is `io {code: uv.e_eof}`; a body running until close ends at
  the close.
- `body_discard(conn, deadline)`: the rest of the current body read and dropped (what an application not wanting a
  body, or the rest of one past its buffer, does before reading the next head).
- `request_write(conn, message, deadline)` and `response_write(conn, message, head_only, deadline)`: the head written
  (taken: its fields move into the codec's writer); the body framing for `body_write` is what the head's headers
  declare: `Transfer-Encoding: chunked` (each `body_write` one chunk, `body_end` the last), else `Content-Length: n`
  (the writes must add up to `n` before `body_end`), else nothing (`head_only`, a 1xx, 204 or 304 status say so for
  a response whatever its headers). A body running until close is not framed here: write it with `ex.write` on the
  stream and shut it down.
- `body_write(conn, data, at, len, deadline)`: the `len` bytes of `data` (`bytes_ref`) from `at` (both usize) of the
  body, written in place (`ex.write_gather`: a chunk's size line, its data and CRLF as one write; what the stream
  does not take at once is copied), so they are free once the call returns (an empty chunked write sends nothing:
  the empty chunk ends a body). `body_end(conn, deadline)`: the body complete.
- `connect(host, port, cap, deadline)` -> `conn`: `host` (`bytes_ref`, a name or address) resolved (`ex.resolve`,
  within the deadline), each address tried in order on a fresh TCP stream until one connects (the last failure's
  status is the `io` error when none does), the connection made with a buffer of `cap` (usize) bytes.
- `shutdown(conn, deadline)`: the write side shut (`ex.shutdown`), a failure `io`. `drain(conn, deadline)`: what the
  peer still sends read and dropped until it ends its stream (what a connection whose write side is shut does
  before it is dropped, so the peer sees the whole response: closing with unread bytes resets the connection), with
  whatever was buffered; a failure (the deadline among them) `io`; the connection reads nothing more.
Heads are parsed in place: the codec reads the buffered bytes up to a head's terminator (an empty line; a chunk
line's CRLF) as a byte slice, once, after the terminator has arrived; the search for it resumes where the previous
one stopped, so a head arriving a byte at a time costs O(n).

Dependencies (indices are usize, texts byte vec borrows, comparisons ASCII case-insensitive): `conn_keep_alive(conn)`
(conn_ref -> i1), `body_done(conn)` (whether no body is left to read), `header_find(lines, name)` (headers_ref ->
`some` index of the first header line with that name, `none` when none has it), `header_value_is(lines, i, text)`
(whether line `i` is a header whose value is `text`), `header_value_u64(lines, i)` (line `i`'s header value as a
decimal number: an option of a u64, `none` for the end line or a value that is not up to 18 digits),
`header_has_token(lines, name, token)` (whether a header `name`'s value, read as a comma list, holds the token),
`text_eq(a, b)` (-> i1), `text_u64(a)` (the decimal number, an option of a u64 as `header_value_u64`'s),
`header(name, value)` (two owned `bytes`, taken -> a new `Field` line), `header_end()` (the `End` line); in the
instrumented build `conn_stats(conn)` (conn_ref -> `t_stats` `{parses, scanned}`, u64s: the codec's runs on the
connection and the buffer positions searched for a terminator).
"""

from ..core import values
from ..eco_mb import p
from ..llvm.kit import Kit
from ..memory import box
from ..model import inarybay_llvm, themodel, themodel_llvm
from ..target_mb import (
    TargetLlvm,
    cf_lib_module,
    const_arg,
    lib_coro_dep,
    lib_func_dep,
    loc,
    xx,
)
from ..uv import tasks
from . import proto

FILE = "http.atz"

_TG = TargetLlvm()
# the module-level imports the constant function's body lowers in
IMPORTS = ["lib", "box", "union", "option", "lt", "tm", "tml", "ibl", "uv", "ex", "c", "values"]

ERROR_KINDS = {
    "io": [("code", "t_i64")],
    "malformed": [("offset", "t_option_usize")],
    "too_large": [("limit", "t_usize")],
    "invalid": [("offset", "t_option_usize")],
}
# the framing state: what is buffered (positions in the read buffer), how far the search for the terminator of the
# head being read has come (`scan`, from `start`: the next position a terminator may begin at), the body being read
# (its mode, `READ_*`, where a chunked one is, `CHUNK_*`, and what is left of a declared length or chunk), the body
# being written (`WRITE_*`, what is left of a declared body: a count on the wire, u64 as a `Content-Length` or a chunk
# size is), whether the peer allows another message; and, in the instrumented build, what parsing has cost (`STATS`)
STATE = [
    ("start", "t_usize"),
    ("end", "t_usize"),
    ("scan", "t_usize"),
    ("read_mode", "t_i32"),
    ("read_chunk", "t_i32"),
    ("read_left", "t_u64"),
    ("write_mode", "t_i32"),
    ("write_left", "t_u64"),
    ("keep_alive", "t_i32"),
]
# what a head's headers say of its body (`framing_request`, `framing_response`, `framing_write`): the mode (`READ_*`
# reading, `WRITE_*` writing), the length a `Content-Length` declares, whether the connection may serve another
# message (reading)
FRAMING = [("mode", "t_i32"), ("left", "t_u64"), ("keep_alive", "t_i32")]
# what `list_count` finds in a header's comma list: its elements, those that are the token
COUNTS = [("total", "t_usize"), ("matched", "t_usize")]
# what parsing has cost on a connection (the instrumented build's `conn_stats`): the codec's runs (one per head, chunk
# line or trailer section, however its bytes arrived) and the positions searched for a terminator (each at most once)
STATS = [("parses", "t_u64"), ("scanned", "t_u64")]
READ_NONE, READ_LENGTH, READ_CHUNKED, READ_UNTIL_CLOSE = 0, 1, 2, 3
CHUNK_HEAD, CHUNK_DATA, CHUNK_CRLF, CHUNK_TRAILERS = 0, 1, 2, 3
WRITE_NONE, WRITE_LENGTH, WRITE_CHUNKED = 0, 1, 2
# what `content_length` yields besides a length
LENGTH_NONE, LENGTH_INVALID = -1, -2
# the dependencies that fail (a framing header they refuse); the others are plain
THROWING = ["framing_request", "framing_response", "framing_write"]
TEXTS = [
    ("s_transfer_encoding", "transfer-encoding"),
    ("s_content_length", "content-length"),
    ("s_connection", "connection"),
    ("s_host", "host"),
    ("s_chunked", "chunked"),
    ("s_close", "close"),
    ("s_keep_alive", "keep-alive"),
    ("s_last_chunk", "0\r\n\r\n"),
    ("s_crlf", "\r\n"),
]
LAST_CHUNK_LEN = 5
CRLF_LEN = 2
# a chunk as one gather write: its size line, its data, CRLF
CHUNK_SPANS = 3
# what a parsing loop's `more` asks of its next round: nothing, bytes (the stream may not end), bytes or the end
MORE_NONE, MORE_NEEDED, MORE_UNTIL_CLOSE = 0, 1, 2
MAX_DECIMAL_DIGITS = 18
# where a version (`HTTP/1.<digit>`, as the codec reads it) has its minor digit
VERSION_MINOR_AT = 7
STATUS_DIGITS = 3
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


def lib_body(e, instrumented):
    """The statements of `lib`'s body and the names of the record it yields; `instrumented`, the parsing cost counted
    (`STATS`) and yielded (`conn_stats`)."""
    k = Kit(e, 1)
    io = tasks.Io(e, k)
    v = e.v
    let = e.let
    x = [let(n, e.lower(v(n))) for n in IMPORTS]
    x.append(let("llvm", v("lib")))
    obj = lambda *path: ("obj", e.lower(e.fld(v(path[0]), *path[1:], "type")))  # noqa: E731
    spec = [
        ("graph", obj("tml", "graph")),
        ("codec", obj("ibl", "codec")),
        ("lists", ("map", obj("tml", "vecinfo"))),
        ("types", ("map", "type")),
        ("variants", ("map", obj("tm", "variant"))),
        ("handles", ("map", obj("tm", "handle"))),
    ]
    x += const_arg(e, "http.lib", e.fld(v("arg"), "argument"), ("rec", spec), "st", "setup")
    st = v("st")
    for name in ["i1", "u8", "u16", "i32", "i64", "u64", "usize", "void"]:
        x.append(let("t_" + name, e.fld(v("lib"), name)))
    x.append(let("t_pv", k.ptr_t("t_void")))
    x.append(let("t_pu8", k.ptr_t("t_u8")))
    # a byte slice (a view: what the codec reads, a gather write's range, the library's own texts compared)
    x.append(let("t_span", e.fld(v("ex"), "span")))
    x.append(let("span_of", e.fld(v("ex"), "span_of")))
    # a position that may be absent (a header's index, an error's offset), a number that may be (a decimal header)
    for name in ["usize", "u64"]:
        x.append(let("option_" + name, e.call(e.fld(v("option"), "type"), v("t_" + name))))
        x.append(let("t_option_" + name, e.fld(v("option_" + name), "type")))
    # a gather write's ranges in place: a stack array of spans, its elements reached through a pointer
    x.append(let("t_pspan", e.call(e.fld(v("lib"), "ptr"), e.fld(v("ex"), "span"))))
    x.append(let("ex_spans_of", e.fld(v("ex"), "spans_of")))
    x.append(
        let(
            "t_chunk_spans",
            e.call(e.fld(v("lib"), "array"), e.rec(p("elem", e.fld(v("ex"), "span")), p("count", e.n(CHUNK_SPANS)))),
        )
    )
    x.append(let("err_t", e.fld(v("ibl"), "error", "type")))
    x.append(let("graph", e.fld(st, "graph")))
    x.append(let("codec", e.fld(st, "codec")))
    for name in proto.MODEL_TYPES:
        x.append(let("t_" + name, e.call_m(e.fld(st, "types"), "get", e.s(name))))
    for name, info in [
        ("bytes", e.call_m0(v("graph"), "bytes")),
        ("headers", e.call_m(e.fld(st, "lists"), "get", e.s("lines"))),
    ]:
        x.append(let(name + "_r", info))
        for part in ["type", "ref", "mut", "new"]:
            x.append(let(f"{name}_{part}", e.call_m0(v(name + "_r"), part)))
        x.append(let(name, v(name + "_type")))
    for _, variant in proto.VARIANTS:
        x.append(
            let(
                "ctor_" + variant,
                e.call_m(v("graph"), "ctor", e.call_m(e.fld(st, "variants"), "get", e.s("HeaderLine_" + variant))),
            )
        )
    for name in ["stream", "stream_ref", "buf", "buf_mut", "addrs", "addrs_ref"]:
        x.append(let(name, e.fld(v("ex"), name)))
    for name, text in TEXTS:
        k.text(x, name, text)
    # the error
    x.append(let("error_declared", e.call(e.fld(v("union"), "declare"), e.tup(*[e.s(kd) for kd in ERROR_KINDS]))))
    payloads = []
    for kind, fields in ERROR_KINDS.items():
        x.append(
            let("error_payload_" + kind, e.call(e.fld(v("lib"), "record"), e.rec(*[p(n, v(t_)) for n, t_ in fields])))
        )
        payloads.append(p(kind, v("error_payload_" + kind)))
    x.append(
        let(
            "error_union",
            e.call(
                e.fld(v("union"), "impl"),
                e.rec(p("union", e.fld(v("error_declared"), "raw")), p("payloads", e.rec(*payloads))),
            ),
        )
    )
    x.append(let("error", e.fld(v("error_union"), "type")))
    for kind in ERROR_KINDS:
        x.append(let("error_" + kind, e.call(e.fld(e.fld(v("error_union"), "make"), "get"), e.s(kind))))
    # the framing state (boxed: owned by the connection, freed with it), what a head's framing says, what a comma
    # list holds, the connection
    records = [("t_state", STATE + (STATS if instrumented else [])), ("t_framing", FRAMING), ("t_counts", COUNTS)]
    if instrumented:
        records.append(("t_stats", STATS))
    for name, fields in records:
        x.append(let(name, e.call(e.fld(v("lib"), "record"), e.rec(*[p(n, v(t_)) for n, t_ in fields]))))
    x.append(let("state_box", e.call(e.fld(v("box"), "type"), v("t_state"))))
    x.append(let("state_t", e.fld(v("state_box"), "type")))
    x.append(let("state_new", e.fld(v("state_box"), "new")))
    x.append(
        let(
            "conn",
            e.call(
                e.fld(v("lib"), "record"),
                e.rec(p("stream", v("stream")), p("buf", v("buf")), p("state", v("state_t"))),
            ),
        )
    )
    for part, fn in [("conn_ref", "ref"), ("conn_mut", "mut")]:
        x.append(
            let(
                part, e.call(e.lower(e.fld(v("lt"), fn)), e.rec(p("xx", xx(e)), p("loc", loc(e)), p("type", v("conn"))))
            )
        )

    # --- in bodies ---
    def i32(n):
        return k.num(n, "t_i32")

    def u64(n):
        return k.num(n, "t_u64")

    def usize(n):
        return k.num(n, "t_usize")

    def i64(n):
        return k.num(n, "t_i64")

    def true():
        return e.mb.as_(e.b(True), k.lo("t_i1"))

    def false():
        return e.mb.as_(e.b(False), k.lo("t_i1"))

    def and_(a, b):
        """`a` and `b`, `b` evaluated only when `a` holds."""
        return e.if_else(a, b, false())

    def or_(a, b):
        """`a` or `b`, `b` evaluated only when `a` does not hold."""
        return e.if_else(a, true(), b)

    def both(a, b):
        """`a` and `b`, both evaluated (comparisons that are safe either way: smaller code than `and_`)."""
        return e.mb.operator_and(a, b)

    def either(a, b):
        """`a` or `b`, both evaluated."""
        return e.mb.operator_or(a, b)

    def some_of(prim, x):
        """`some` of `x` (`t_option_<prim>`)."""
        return e.call(e.fld(k.lo("option_" + prim), "some"), x)

    def none_of(prim):
        return e.call(e.fld(k.lo("option_" + prim), "none"), e.tup())

    def some_u(x):
        return some_of("usize", x)

    def none_u():
        return none_of("usize")

    def found(opt):
        """Whether the option `opt` holds a value (i1)."""
        return e.match_of(opt, "__found", None, p("some", true()), p("none", false()))

    def throw(kind, **fields):
        return e.call(
            k.lof("lib", "throw"), e.call(k.lo("error_" + kind), e.rec(*[p(n, val) for n, val in fields.items()]))
        )

    def c(name, *args):
        return k.lib("c", name, *args)

    def kon(name):
        return k.lof("uv", name)

    def valued(label, *stmts):
        return e.mb.labeled(label, e.seq(*stmts[:-1], e.mb.return_to(label, stmts[-1])))

    def stream():
        return e.fld(v("conn"), "stream")

    def buffer():
        return e.fld(v("conn"), "buf")

    def st(name):
        """The place of the field `name` of the connection `conn`'s framing state (in its box)."""
        return e.fld(e.call(e.fld(e.fld(v("conn"), "state"), "get"), e.tup()), name)

    def bdata(b):
        """The bytes of the buffer `b` (an `ex.buf`: its vec's data)."""
        return k.cast(e.fld(b, "data"), "t_pu8")

    def blen(b):
        """The byte count of the buffer `b`, a usize."""
        return k.num(e.fld(b, "len"), "t_usize")

    def base():
        return bdata(buffer())

    def unread():
        return k.sub(st("end"), st("start"))

    def remaining():
        """What is left until the deadline `deadline` (an absolute executor time, `ex.now()`'s u64 milliseconds): 0
        past it, so a wait given it times out at once."""
        now = io.ex("now", e.tup())
        return e.if_else(k.ge(now, v("deadline")), u64(0), k.sub(v("deadline"), now))

    def timed(op):
        return io.ex("timeout", op, remaining())

    def min_(a, b):
        return e.if_else(k.lt(a, b), a, b)

    def vlen(vec):
        """A vec's length, a usize."""
        return k.num(e.fld(vec, "len"), "t_usize")

    def wire(n):
        """The byte count `n` (a usize) as a count on the wire (u64, what is left of a declared body): lossless, a
        usize being at most 64 bits."""
        return k.numc(n, "t_u64")

    def new_bytes(name):
        return let(name, e.call(k.lo("bytes_new"), e.tup()))

    def at(vec, i):
        return e.call(e.fld(vec, "at"), i)

    def push(vec, val):
        return e.call(e.fld(vec, "push"), val)

    def lower(x):
        """The byte `x` (u8) with an ASCII capital made small."""
        return e.if_else(both(k.ge(x, e.n(ord("A"))), k.le(x, e.n(ord("Z")))), k.add(x, k.num(32, "t_u8")), x)

    def blank(x):
        return either(k.eq(x, e.n(ord(" "))), k.eq(x, e.n(ord("\t"))))

    def incr(name):
        return k.set(v(name), k.add(v(name), e.n(1)))

    def span(ptr, len_):
        """The `len_` (usize) bytes at `ptr` as a byte slice (a view)."""
        return e.mb.as_(e.tup(ptr, len_), k.lo("span_of"))

    def span_text(name):
        """The text dependency `name`'s bytes (no NUL) as a byte slice."""
        return span(k.cstr(name), k.num(k.clen(name), "t_usize"))

    def span_bytes(b):
        """The bytes of the byte vec `b` as a byte slice."""
        return span(bdata(b), vlen(b))

    def codec_read(prefix, src):
        return e.call(e.lower(e.fld(v("ibl"), "read")), e.tup(k.lo("codec"), e.s(prefix), src))

    def codec_write(prefix, value):
        """The message `prefix` written over `value` (an expression over a binding: the writer takes it): a new
        owned byte vec; the codec's refusal is `invalid`."""
        return e.mb.try_catch_finally(
            e.call(e.lower(e.fld(v("ibl"), "write")), e.tup(k.lo("codec"), e.s(prefix), value)),
            # a write error has no input position
            ("__we", k.lo("err_t"), throw("invalid", offset=none_u())),
            None,
        )

    def spans_let():
        """Statements: a stack array of spans, `spans_at` the pointer its elements are set through."""
        return [
            let("spans", e.call(k.lof("values", "zero"), k.lo("t_chunk_spans"))),
            let("spans_at", e.call(k.lof("lib", "addr_of"), e.rec(p("value", v("spans")), p("to", k.lo("t_pspan"))))),
        ]

    def gather_write(n):
        """Statements: the first `n` spans at `spans_at` (`spans_let`) written to the connection's stream as one
        write, a failure thrown."""
        spans = e.mb.as_(e.tup(v("spans_at"), usize(n)), k.lo("ex_spans_of"))
        return [
            let("__ws", io.await_op(timed(io.ex("write_gather", stream(), spans)))),
            k.if_(k.lt(v("__ws"), e.n(0)), throw("io", code=v("__ws"))),
        ]

    def stream_write(buf, len_):
        """Statements: the first `len_` bytes of `buf` (an `ex.buf` binding) written to the connection's stream
        (copied), a failure thrown."""
        return [
            let("__ws", io.await_op(timed(io.ex("write", stream(), buf, usize(0), len_)))),
            k.if_(k.lt(v("__ws"), e.n(0)), throw("io", code=v("__ws"))),
        ]

    # --- dependencies ---
    def dep(name, params, types, ret, *stmts):
        """A function dependency, throwing `error` when it is one that can fail (`THROWING`)."""
        sig = [p("params", e.tup(*[v(t_) for t_ in types])), p("ret", v(ret))]
        if name in THROWING:
            fn_t = e.call(e.fld(v("lib"), "fn_throws"), e.rec(*sig, p("throws", v("error"))))
        else:
            fn_t = e.call(e.fld(v("lib"), "fn"), e.rec(*sig))
        x.append(let(name + "_fn_t", fn_t))
        lib_func_dep(e, x, "lib", name, params, v(name + "_fn_t"), e.mb.labeled("fn", e.seq(*stmts)))

    def loop_over(label, var, start, limit, *stmts):
        """`var` from `start` while below `limit`, `stmts` each round."""
        return e.seq(
            let(var, start),
            k.loop(label, k.if_(k.ge(v(var), limit), k.brk(label)), *stmts, incr(var)),
        )

    def loop_i(label, limit, *stmts):
        """`i` from 0 (usize) while below `limit`, `stmts` each round."""
        return loop_over(label, "i", usize(0), limit, *stmts)

    def text_is(a, b):
        """Whether the byte vec `a` is the byte slice `b`, ASCII case-insensitive."""
        return k.call("range_eq", a, usize(0), e.fld(a, "len"), b)

    # range_eq(a, start, end, b): whether the bytes `start` up to `end` of `a` are the byte slice `b`,
    # case-insensitive
    dep(
        "range_eq",
        ["a", "start", "end", "b"],
        ["bytes_ref", "t_usize", "t_usize", "t_span"],
        "t_i1",
        let("count", vlen(v("b"))),
        k.if_(k.ne(k.sub(v("end"), v("start")), v("count")), k.ret(false())),
        loop_i(
            "cmp",
            v("count"),
            k.if_(k.ne(lower(at(v("a"), k.add(v("start"), v("i")))), lower(at(v("b"), v("i")))), k.ret(false())),
        ),
        k.ret(true()),
    )
    dep("text_eq", ["a", "b"], ["bytes_ref", "bytes_ref"], "t_i1", k.ret(text_is(v("a"), span_bytes(v("b")))))

    def on_field(line, *stmts):
        """Statement: `stmts` over `header` (borrowed in place) when the header line `line` is a field, nothing for
        the end line."""
        return e.match_of(line, "header", None, p("Field", e.seq(*stmts)), p("End", e.seq()))

    # header_index(lines, name): the first header line named the byte slice `name`
    dep(
        "header_index",
        ["lines", "name"],
        ["headers_ref", "t_span"],
        "t_option_usize",
        loop_i(
            "find",
            e.fld(v("lines"), "len"),
            on_field(
                at(v("lines"), v("i")),
                k.if_(text_is(e.fld(v("header"), "name"), v("name")), k.ret(some_u(v("i")))),
            ),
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
        """A loop over the header lines `lines` whose header is named by the byte slice `name`: `stmts` over
        `header` and `count` (its value's length, usize)."""
        return loop_over(
            "fields",
            "field_i",
            usize(0),
            e.fld(v("lines"), "len"),
            on_field(
                at(v("lines"), v("field_i")),
                k.if_(
                    text_is(e.fld(v("header"), "name"), name),
                    let("count", e.fld(e.fld(v("header"), "value"), "len")),
                    *stmts,
                ),
            ),
        )

    def val():
        return e.fld(v("header"), "value")

    # list_count(lines, name, token): the elements of the comma lists the headers `name` hold (RFC 9110 5.6.1: empty
    # ones dropped, each trimmed of spaces and tabs) and how many of them are `token` (case-insensitive); both byte
    # slices
    dep(
        "list_count",
        ["lines", "name", "token"],
        ["headers_ref", "t_span", "t_span"],
        "t_counts",
        let("total", usize(0)),
        let("matched", usize(0)),
        header_values(
            v("name"),
            let("from", usize(0)),
            loop_over(
                "elems",
                "j",
                usize(0),
                k.add(v("count"), e.n(1)),
                k.if_(
                    or_(k.eq(v("j"), v("count")), k.eq(at(val(), v("j")), e.n(ord(",")))),
                    let("first", v("from")),
                    let("past", v("j")),
                    k.loop(
                        "lead",
                        k.if_(or_(k.ge(v("first"), v("past")), e.not_(blank(at(val(), v("first"))))), k.brk("lead")),
                        incr("first"),
                    ),
                    k.loop(
                        "trail",
                        k.if_(
                            or_(k.ge(v("first"), v("past")), e.not_(blank(at(val(), k.sub(v("past"), e.n(1)))))),
                            k.brk("trail"),
                        ),
                        k.set(v("past"), k.sub(v("past"), e.n(1))),
                    ),
                    k.if_(
                        k.gt(v("past"), v("first")),
                        incr("total"),
                        k.if_(k.call("range_eq", val(), v("first"), v("past"), v("token")), incr("matched")),
                    ),
                    k.set(v("from"), k.add(v("j"), e.n(1))),
                ),
            ),
        ),
        k.ret(e.mb.as_(e.rec(p("total", v("total")), p("matched", v("matched"))), k.lo("t_counts"))),
    )

    def listed(name, token):
        """Whether a header named by the byte slice `name` lists the byte slice `token` (`list_count`)."""
        return k.gt(e.fld(k.call("list_count", v("lines"), name, token), "matched"), e.n(0))

    dep(
        "header_has_token",
        ["lines", "name", "token"],
        ["headers_ref", "bytes_ref", "bytes_ref"],
        "t_i1",
        k.ret(listed(span_bytes(v("name")), span_bytes(v("token")))),
    )

    def digit(d):
        return both(k.ge(d, e.n(ord("0"))), k.le(d, e.n(ord("9"))))

    # content_length(lines): the length the `Content-Length` headers declare: each a comma list of decimal numbers
    # (RFC 9110 8.6), all the same; LENGTH_NONE without one, LENGTH_INVALID for anything else (an empty or
    # non-decimal element, differing numbers, more digits than fit)
    dep(
        "content_length",
        ["lines"],
        ["headers_ref"],
        "t_i64",
        let("found", i64(LENGTH_NONE)),
        header_values(
            span_text("s_content_length"),
            let("num", i64(0)),
            let("digits", i32(0)),
            let("after", i32(0)),
            loop_over(
                "elems",
                "j",
                usize(0),
                k.add(v("count"), e.n(1)),
                k.if_else(
                    or_(k.eq(v("j"), v("count")), k.eq(at(val(), v("j")), e.n(ord(",")))),
                    e.seq(
                        k.if_(k.eq(v("digits"), e.n(0)), k.ret(i64(LENGTH_INVALID))),
                        k.if_(both(k.ge(v("found"), e.n(0)), k.ne(v("found"), v("num"))), k.ret(i64(LENGTH_INVALID))),
                        k.set(v("found"), v("num")),
                        k.set(v("num"), i64(0)),
                        k.set(v("digits"), i32(0)),
                        k.set(v("after"), i32(0)),
                    ),
                    e.seq(
                        let("d", at(val(), v("j"))),
                        k.if_else(
                            blank(v("d")),
                            k.if_(k.gt(v("digits"), e.n(0)), k.set(v("after"), i32(1))),
                            e.seq(
                                k.if_(
                                    either(
                                        e.not_(digit(v("d"))),
                                        either(k.ne(v("after"), e.n(0)), k.eq(v("digits"), e.n(MAX_DECIMAL_DIGITS))),
                                    ),
                                    k.ret(i64(LENGTH_INVALID)),
                                ),
                                k.set(
                                    v("num"),
                                    k.add(k.mul(v("num"), e.n(10)), k.sub(k.numc(v("d"), "t_i64"), e.n(ord("0")))),
                                ),
                                incr("digits"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        k.ret(v("found")),
    )
    # text_u64(a): the byte vec `a` as a decimal number: `some`, `none` for no digits, anything but digits or more
    # than MAX_DECIMAL_DIGITS of them
    dep(
        "text_u64",
        ["a"],
        ["bytes_ref"],
        "t_option_u64",
        let("num", u64(0)),
        let("count", e.fld(v("a"), "len")),
        k.if_(either(k.eq(v("count"), e.n(0)), k.gt(v("count"), e.n(MAX_DECIMAL_DIGITS))), k.ret(none_of("u64"))),
        loop_i(
            "digits",
            v("count"),
            let("d", at(v("a"), v("i"))),
            k.if_(e.not_(digit(v("d"))), k.ret(none_of("u64"))),
            k.set(v("num"), k.add(k.mul(v("num"), e.n(10)), k.sub(k.numc(v("d"), "t_u64"), e.n(ord("0"))))),
        ),
        k.ret(some_of("u64", v("num"))),
    )

    def crlf_at(i):
        return both(k.eq(k.at(v("ptr"), i), e.n(ord("\r"))), k.eq(k.at(v("ptr"), k.add(i, e.n(1))), e.n(ord("\n"))))

    # terminator_find(ptr, len, from, empty): the end of the first terminator starting at or past `from` within the
    # `len` bytes at `ptr` (`some` of the length of what it ends, a usize), `none` when there is none yet: a CRLF;
    # with `empty`, the CRLF of an empty line (one at the start, or one right after another CRLF): a head's or a
    # trailer section's end. Each position from `from` is looked at once (a caller searches from where the last
    # search stopped, `len - 1`, as the bytes arrive).
    dep(
        "terminator_find",
        ["ptr", "len", "from", "empty"],
        ["t_pu8", "t_usize", "t_usize", "t_i1"],
        "t_option_usize",
        let("i", v("from")),
        k.loop(
            "scan",
            k.if_(k.gt(k.add(v("i"), e.n(CRLF_LEN)), v("len")), k.ret(none_u())),
            k.if_(
                crlf_at(v("i")),
                k.if_(e.not_(v("empty")), k.ret(some_u(k.add(v("i"), e.n(CRLF_LEN))))),
                k.if_(k.eq(v("i"), e.n(0)), k.ret(some_u(usize(CRLF_LEN)))),
                k.if_(
                    k.ge(v("i"), e.n(CRLF_LEN)),
                    k.if_(crlf_at(k.sub(v("i"), e.n(CRLF_LEN))), k.ret(some_u(k.add(v("i"), e.n(CRLF_LEN))))),
                ),
            ),
            incr("i"),
        ),
    )

    def line(variant, payload):
        return e.mb.as_(e.call(k.lo("ctor_" + variant), payload), k.lo("t_HeaderLine"))

    # header(name, value): a new `Field` line of two owned byte vecs (taken)
    dep(
        "header",
        ["name", "value"],
        ["bytes", "bytes"],
        "t_HeaderLine",
        k.ret(
            line(
                "Field",
                e.mb.as_(
                    e.rec(p("name", e.call_m0(v("name"), "move")), p("value", e.call_m0(v("value"), "move"))),
                    k.lo("t_Header"),
                ),
            )
        ),
    )
    dep(
        "header_end",
        [],
        [],
        "t_HeaderLine",
        k.ret(line("End", e.call(k.lof("values", "zero"), k.lo("t_EndOfHeaders")))),
    )
    dep(
        "header_value_is",
        ["lines", "i", "text"],
        ["headers_ref", "t_usize", "bytes_ref"],
        "t_i1",
        on_field(at(v("lines"), v("i")), k.ret(text_is(e.fld(v("header"), "value"), span_bytes(v("text"))))),
        k.ret(false()),
    )
    dep(
        "header_value_u64",
        ["lines", "i"],
        ["headers_ref", "t_usize"],
        "t_option_u64",
        on_field(at(v("lines"), v("i")), k.ret(k.call("text_u64", e.fld(v("header"), "value")))),
        k.ret(none_of("u64")),
    )
    dep(
        "conn_new",
        ["tcp", "cap"],
        ["stream", "t_usize"],
        "conn",
        # a zero capacity is the program's bug
        k.if_(k.eq(v("cap"), e.n(0)), e.call(k.lof("lib", "trap"), e.tup())),
        k.ret(
            e.mb.as_(
                e.rec(
                    p("stream", v("tcp")),
                    p("buf", io.ex("buf_new", v("cap"))),
                    p("state", e.call(k.lo("state_new"), e.call(k.lof("values", "zero"), k.lo("t_state")))),
                ),
                k.lo("conn"),
            )
        ),
    )
    dep("conn_keep_alive", ["conn"], ["conn_ref"], "t_i1", k.ret(k.ne(st("keep_alive"), e.n(0))))
    if instrumented:
        dep(
            "conn_stats",
            ["conn"],
            ["conn_ref"],
            "t_stats",
            k.ret(e.mb.as_(e.rec(*[p(n, st(n)) for n, _ in STATS]), k.lo("t_stats"))),
        )
    dep("body_done", ["conn"], ["conn_ref"], "t_i1", k.ret(k.eq(st("read_mode"), e.n(READ_NONE))))

    def framing(refusal, coded, length):
        """Statements over the header lines `lines`: `coded()` for `Transfer-Encoding: chunked`, else `length(n)` for a
        `Content-Length`, else nothing; the error kind `refusal` (offset `none`) for another coding, both headers (RFC
        9112 6.3: a message with both is refused, never one of them believed) or a `Content-Length` that is not one
        decimal number."""
        refuse = throw(refusal, offset=none_u())
        return [
            let("length", k.call("content_length", v("lines"))),
            k.if_(k.eq(v("length"), e.n(LENGTH_INVALID)), refuse),
            k.if_else(
                found(k.call("header_index", v("lines"), span_text("s_transfer_encoding"))),
                e.seq(
                    k.if_(k.ge(v("length"), e.n(0)), refuse),
                    let(
                        "codings",
                        k.call("list_count", v("lines"), span_text("s_transfer_encoding"), span_text("s_chunked")),
                    ),
                    k.if_(
                        either(
                            k.ne(e.fld(v("codings"), "total"), e.n(1)), k.ne(e.fld(v("codings"), "matched"), e.n(1))
                        ),
                        refuse,
                    ),
                    coded(),
                ),
                k.if_(k.ge(v("length"), e.n(0)), length(k.numc(v("length"), "t_u64"))),
            ),
        ]

    def framed():
        """The `t_framing` of the locals `mode`, `left` and `keep_alive`, returned."""
        return k.ret(
            e.mb.as_(
                e.rec(p("mode", v("mode")), p("left", v("left")), p("keep_alive", v("keep_alive"))), k.lo("t_framing")
            )
        )

    def connection_has(token):
        return listed(span_text("s_connection"), span_text(token))

    def framing_read(none, body_default):
        """Statements: the body framing to read from the header lines `lines` and the version, returned: no body when
        `none`, chunked, a length (0: none), else `body_default`; and whether the connection stays open (never after
        a body running until close, nor a chunked HTTP/1.0 one, RFC 9112 6.1)."""
        return [
            let("mode", i32(body_default)),
            let("left", u64(0)),
            k.if_else(
                none,
                k.set(v("mode"), i32(READ_NONE)),
                e.seq(
                    *framing(
                        "malformed",
                        lambda: k.set(v("mode"), i32(READ_CHUNKED)),
                        lambda n: e.seq(
                            k.set(v("left"), n),
                            k.set(v("mode"), e.if_else(k.eq(n, e.n(0)), i32(READ_NONE), i32(READ_LENGTH))),
                        ),
                    )
                ),
            ),
            # the version is `HTTP/1.<digit>` (the codec checks): 1.0 closes unless asked, later ones keep unless asked
            let("version_1_0", k.eq(at(v("version"), usize(VERSION_MINOR_AT)), e.n(ord("0")))),
            let(
                "keep_alive",
                e.if_else(
                    connection_has("s_close"),
                    i32(0),
                    e.if_else(v("version_1_0"), e.if_else(connection_has("s_keep_alive"), i32(1), i32(0)), i32(1)),
                ),
            ),
            k.if_(
                either(
                    k.eq(v("mode"), e.n(READ_UNTIL_CLOSE)), both(v("version_1_0"), k.eq(v("mode"), e.n(READ_CHUNKED)))
                ),
                k.set(v("keep_alive"), i32(0)),
            ),
            framed(),
        ]

    # a request has exactly one `Host` (RFC 9112 3.2): none is refused in HTTP/1.1, more than one in any version
    dep(
        "framing_request",
        ["lines", "version"],
        ["headers_ref", "bytes_ref"],
        "t_framing",
        let("hosts", usize(0)),
        header_values(span_text("s_host"), incr("hosts")),
        k.if_(
            either(
                k.gt(v("hosts"), e.n(1)),
                both(k.eq(v("hosts"), e.n(0)), k.ne(at(v("version"), usize(VERSION_MINOR_AT)), e.n(ord("0")))),
            ),
            throw("malformed", offset=none_u()),
        ),
        *framing_read(false(), READ_NONE),
    )

    def bodiless(status):
        """Whether a response's `status` (u16) says it has no body: 1xx, 204, 304."""
        return either(k.lt(status, e.n(200)), either(k.eq(status, e.n(204)), k.eq(status, e.n(304))))

    dep(
        "framing_response",
        ["lines", "version", "status", "head_only"],
        ["headers_ref", "bytes_ref", "t_u16", "t_i1"],
        "t_framing",
        *framing_read(either(v("head_only"), bodiless(v("status"))), READ_UNTIL_CLOSE),
    )
    # whether the header lines `lines` end with the one end line (what the codec writes ends the head where it is)
    dep(
        "lines_ended",
        ["lines"],
        ["headers_ref"],
        "t_i1",
        let("end_lines", usize(0)),
        loop_i(
            "lines",
            e.fld(v("lines"), "len"),
            e.match_of(
                at(v("lines"), v("i")),
                "header",
                None,
                p("Field", e.seq()),
                p(
                    "End",
                    e.seq(
                        k.if_(k.ne(k.add(v("i"), e.n(1)), e.fld(v("lines"), "len")), k.ret(false())), incr("end_lines")
                    ),
                ),
            ),
        ),
        k.ret(k.eq(v("end_lines"), e.n(1))),
    )
    dep(
        "framing_write",
        ["lines", "none"],
        ["headers_ref", "t_i1"],
        "t_framing",
        # the application's lines end with the one end line
        k.if_(e.not_(k.call("lines_ended", v("lines"))), throw("invalid", offset=none_u())),
        let("mode", i32(WRITE_NONE)),
        let("left", u64(0)),
        let("keep_alive", i32(0)),
        # the application's head: the same framing refusals, as `invalid`
        *framing(
            "invalid",
            lambda: k.set(v("mode"), i32(WRITE_CHUNKED)),
            lambda n: e.seq(k.set(v("left"), n), k.set(v("mode"), i32(WRITE_LENGTH))),
        ),
        k.if_(v("none"), k.set(v("mode"), i32(WRITE_NONE)), k.set(v("left"), u64(0))),
        framed(),
    )

    # --- coroutines ---
    def coro(name, params, types, ret, *stmts):
        """A coroutine dependency throwing `error`, labeled `fn` (`k.ret` leaves it)."""
        x.append(
            let(
                name + "_fn_t",
                e.call(
                    e.fld(v("lib"), "fn_throws"),
                    e.rec(p("params", e.tup(*[v(t_) for t_ in types])), p("ret", v(ret)), p("throws", v("error"))),
                ),
            )
        )
        lib_coro_dep(e, x, "lib", name, params, v(name + "_fn_t"), e.mb.labeled("fn", e.seq(*stmts)))

    # fill(conn, deadline) -> i64: more bytes from the peer into the buffer (what is unread moved to its start when
    # the end is reached): their count, 0 at the end of the stream; a full buffer holding one unfinished head is
    # `too_large`
    coro(
        "fill",
        ["conn", "deadline"],
        ["conn_mut", "t_u64"],
        "t_i64",
        let("cap", blen(buffer())),
        k.if_(k.eq(st("start"), st("end")), k.set(st("start"), usize(0)), k.set(st("end"), usize(0))),
        k.if_(
            k.eq(st("end"), v("cap")),
            k.if_(k.eq(st("start"), e.n(0)), throw("too_large", limit=v("cap"))),
            c("memmove", k.cast(base(), "t_pv"), k.cast(k.add(base(), st("start")), "t_pv"), unread()),
            k.set(st("end"), unread()),
            k.set(st("start"), usize(0)),
        ),
        let("got", io.read_within(stream(), buffer(), st("end"), k.sub(v("cap"), st("end")), remaining())),
        k.if_(k.eq(v("got"), kon("e_eof")), k.ret(i64(0))),
        k.if_(k.lt(v("got"), e.n(0)), throw("io", code=v("got"))),
        k.set(st("end"), k.add(st("end"), io.count(v("got")))),
        k.ret(v("got")),
    )

    def fill():
        """In a coroutine taking `conn` and `deadline`: `fill` awaited on them (its `call`: the connection's borrow
        reborrowed for the await)."""
        return e.call(k.lof("fill", "call"), e.tup(v("conn"), v("deadline")))

    def more_read():
        """Statement: when the local `more` says so (a loop round found too few bytes: MORE_NEEDED, the stream ending
        first `io {uv.e_eof}`; or a body running until close: MORE_UNTIL_CLOSE, the stream ending the body), the
        buffer filled first. The one place a loop fills (inline code: each copy of it is big)."""
        return k.if_(
            k.ne(v("more"), e.n(0)),
            k.if_(
                k.eq(fill(), e.n(0)),
                k.if_(k.ne(v("more"), e.n(MORE_UNTIL_CLOSE)), throw("io", code=k.numc(kon("e_eof"), "t_i64"))),
                k.set(st("read_mode"), i32(READ_NONE)),
            ),
            k.set(v("more"), i32(MORE_NONE)),
        )

    def counted(name, amount):
        """Statements: the instrumented build's parsing cost `name` (`STATS`) grown by `amount` (u64); nothing in the
        library."""
        return [k.set(st(name), k.add(st(name), amount))] if instrumented else []

    def parse(label, prefix, again, *on_value):
        """A loop parsing the message `prefix` in place from the buffered bytes: `on_value` statements over `parsed`
        (`{value, pos}`), which leave the loop. The codec runs once, over the bytes up to the message's terminator
        (an empty line's CRLF, a chunk line's CRLF: `terminator_find`, searched from where the last round stopped,
        the connection's `scan`): until it has arrived the head is read further (`more` set and the loop `again`
        next: this one, starting with `more_read`, or an enclosing one that does), so a head arriving a byte at a
        time costs each byte one look. Whatever the codec refuses of the bytes up to the terminator is
        `malformed` (its offset where in the head)."""
        return k.loop(
            label,
            *([more_read()] if again == label else []),
            let("count", unread()),
            let("head", k.add(base(), st("start"))),
            let(
                "head_len",
                e.match_of(
                    k.call(
                        "terminator_find", v("head"), v("count"), st("scan"), false() if prefix == "chunk" else true()
                    ),
                    "__found",
                    None,
                    p("some", v("__found")),
                    p(
                        "none",
                        e.seq(
                            # every position a terminator could begin at with the bytes there was looked at: the next
                            # search starts at the last byte (a CRLF's first byte may be the last one there)
                            let(
                                "__next",
                                e.if_else(k.gt(v("count"), e.n(0)), k.sub(v("count"), e.n(1)), usize(0)),
                            ),
                            k.if_(
                                k.gt(v("__next"), st("scan")),
                                *counted("scanned", wire(k.sub(v("__next"), st("scan")))),
                                k.set(st("scan"), v("__next")),
                            ),
                            k.set(v("more"), i32(MORE_NEEDED)),
                            k.cont(again),
                        ),
                    ),
                ),
            ),
            # positions up to the terminator's start looked at
            *counted("scanned", wire(k.sub(k.sub(v("head_len"), e.n(CRLF_LEN - 1)), st("scan")))),
            k.set(st("scan"), usize(0)),
            *counted("parses", u64(1)),
            # the read alone is guarded (a guard has one exception type)
            let(
                "parsed",
                e.mb.try_catch_finally(
                    codec_read(prefix, span(v("head"), v("head_len"))),
                    ("__pe", k.lo("err_t"), throw("malformed", offset=e.fld(v("__pe"), "offset"))),
                    None,
                ),
            ),
            *on_value,
        )

    def consumed():
        """Statement: the parsed head's bytes taken off the buffer (the codec's position, a usize)."""
        return k.set(st("start"), k.add(st("start"), e.fld(v("parsed"), "pos")))

    def misuse():
        return throw("invalid", offset=none_u())

    def body_unfinished_refused():
        """Statement: a head read while the body before it is unfinished is the application's misuse (it reads or
        discards the body first)."""
        return k.if_(k.ne(st("read_mode"), e.n(READ_NONE)), misuse())

    def state_read_set(framing_call):
        """Statements: the framing of the head just read (`framing_call`, a `t_framing`) as the body to read."""
        return [
            let("framing", framing_call),
            k.set(st("read_mode"), e.fld(v("framing"), "mode")),
            k.set(st("read_left"), e.fld(v("framing"), "left")),
            k.set(st("read_chunk"), i32(CHUNK_HEAD)),
            k.set(st("keep_alive"), e.fld(v("framing"), "keep_alive")),
        ]

    coro(
        "request_read",
        ["conn", "deadline"],
        ["conn_mut", "t_u64"],
        "t_Request",
        body_unfinished_refused(),
        let("more", i32(MORE_NONE)),
        parse(
            "head",
            "request",
            "head",
            consumed(),
            let("message", e.fld(v("parsed"), "value")),
            *state_read_set(k.call("framing_request", e.fld(v("message"), "headers"), e.fld(v("message"), "version"))),
            k.ret(v("message")),
        ),
    )
    coro(
        "response_read",
        ["conn", "deadline", "head_only"],
        ["conn_mut", "t_u64", "t_i1"],
        "t_Response",
        body_unfinished_refused(),
        let("more", i32(MORE_NONE)),
        parse(
            "head",
            "response",
            "head",
            consumed(),
            let("message", e.fld(v("parsed"), "value")),
            *state_read_set(
                k.call(
                    "framing_response",
                    e.fld(v("message"), "headers"),
                    e.fld(v("message"), "version"),
                    e.fld(v("message"), "status"),
                    v("head_only"),
                )
            ),
            k.ret(v("message")),
        ),
    )

    def in_state(mode, chunk=None):
        test = k.eq(st("read_mode"), e.n(mode))
        if chunk is not None:
            test = both(test, k.eq(st("read_chunk"), e.n(chunk)))
        return test

    def body_loop(done, take, taken):
        """The loop reading the current body: `done` when it is over, `take(*limit)` statements taking buffered
        bytes (at most `limit`, a wire count, when given), binding their count `count` (usize) and taking them off
        the buffer, `taken` after a take."""
        return e.seq(
            let("more", i32(MORE_NONE)),
            k.loop(
                "body",
                k.if_(in_state(READ_NONE), done),
                more_read(),
                # declared bytes: a length's, or a chunk's data
                k.if_(
                    either(in_state(READ_LENGTH), in_state(READ_CHUNKED, CHUNK_DATA)),
                    k.if_(k.eq(unread(), e.n(0)), k.set(v("more"), i32(MORE_NEEDED)), k.cont("body")),
                    *take(st("read_left")),
                    k.set(st("read_left"), k.sub(st("read_left"), wire(v("count")))),
                    k.if_(
                        k.eq(st("read_left"), e.n(0)),
                        k.if_else(
                            in_state(READ_LENGTH),
                            k.set(st("read_mode"), i32(READ_NONE)),
                            k.set(st("read_chunk"), i32(CHUNK_CRLF)),
                        ),
                    ),
                    taken,
                ),
                # the CRLF after a chunk's data
                k.if_(
                    in_state(READ_CHUNKED, CHUNK_CRLF),
                    k.if_(k.lt(unread(), e.n(2)), k.set(v("more"), i32(MORE_NEEDED)), k.cont("body")),
                    k.if_(
                        either(
                            k.ne(k.at(base(), st("start")), e.n(ord("\r"))),
                            k.ne(k.at(base(), k.add(st("start"), e.n(1))), e.n(ord("\n"))),
                        ),
                        throw("malformed", offset=none_u()),
                    ),
                    k.set(st("start"), k.add(st("start"), e.n(2))),
                    k.set(st("read_chunk"), i32(CHUNK_HEAD)),
                    k.cont("body"),
                ),
                # a chunk's size line: 0 ends the chunks, the trailers follow
                k.if_(
                    in_state(READ_CHUNKED, CHUNK_HEAD),
                    parse(
                        "chunk",
                        "chunk",
                        "body",
                        consumed(),
                        let("size", e.fld(e.fld(v("parsed"), "value"), "size")),
                        k.if_else(
                            k.eq(v("size"), e.n(0)),
                            k.set(st("read_chunk"), i32(CHUNK_TRAILERS)),
                            e.seq(k.set(st("read_left"), v("size")), k.set(st("read_chunk"), i32(CHUNK_DATA))),
                        ),
                        k.brk("chunk"),
                    ),
                    k.cont("body"),
                ),
                k.if_(
                    in_state(READ_CHUNKED, CHUNK_TRAILERS),
                    parse(
                        "trailers",
                        "trailers",
                        "body",
                        consumed(),
                        k.set(st("read_mode"), i32(READ_NONE)),
                        k.brk("trailers"),
                    ),
                    k.cont("body"),
                ),
                # until the peer closes
                k.if_(
                    k.eq(unread(), e.n(0)),
                    k.set(v("more"), i32(MORE_UNTIL_CLOSE)),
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
        "t_usize",
        # a range of no bytes would read as the body's end
        k.if_(k.ge(v("at"), blen(v("buf"))), misuse()),
        let("room", k.sub(blen(v("buf")), v("at"))),
        let("dst", k.add(bdata(v("buf")), v("at"))),
        body_loop(
            k.ret(usize(0)),
            lambda *limit: [
                let("count", min_(v("room"), unread())),
                *limited(limit),
                c("memcpy", k.cast(v("dst"), "t_pv"), k.cast(k.add(base(), st("start")), "t_pv"), v("count")),
                k.set(st("start"), k.add(st("start"), v("count"))),
            ],
            k.ret(v("count")),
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
        """The coroutine writing a head of `prefix` (the parameter `message`, taken: the codec's writer takes it): the
        body framing to write is the head's, none when `none`. The framing becomes the connection's once the head is
        written; a body before it unfinished (chunked, or a length not all written) is the application's misuse."""
        coro(
            name,
            ["conn", "message"] + params + ["deadline"],
            ["conn_mut", "t_" + prefix.capitalize()] + types + ["t_u64"],
            "t_void",
            k.if_(
                either(
                    k.eq(st("write_mode"), e.n(WRITE_CHUNKED)),
                    both(k.eq(st("write_mode"), e.n(WRITE_LENGTH)), k.ne(st("write_left"), e.n(0))),
                ),
                misuse(),
            ),
            let("framing", k.call("framing_write", e.fld(v("message"), "headers"), none)),
            let("out", codec_write(prefix, v("message"))),
            *stream_write(v("out"), vlen(v("out"))),
            k.set(st("write_mode"), e.fld(v("framing"), "mode")),
            k.set(st("write_left"), e.fld(v("framing"), "left")),
        )

    write_head("request_write", [], [], "request", false())
    # a status outside 100..999 is the codec's refusal (`invalid`)
    write_head(
        "response_write",
        ["head_only"],
        ["t_i1"],
        "response",
        either(v("head_only"), bodiless(e.fld(v("message"), "status"))),
    )
    coro(
        "body_write",
        ["conn", "data", "at", "len", "deadline"],
        ["conn_mut", "bytes_ref", "t_usize", "t_usize", "t_u64"],
        "t_void",
        # the range lies in the data
        k.if_(or_(k.gt(v("at"), vlen(v("data"))), k.gt(v("len"), k.sub(vlen(v("data")), v("at")))), misuse()),
        let("from", k.add(bdata(v("data")), v("at"))),
        # the spans written, in place (`ex.write_gather`: what the stream does not take at once is copied, so
        # nothing here is held past the call)
        *spans_let(),
        k.if_(
            k.eq(st("write_mode"), e.n(WRITE_LENGTH)),
            k.if_(k.gt(wire(v("len")), st("write_left")), misuse()),
            k.set(st("write_left"), k.sub(st("write_left"), wire(v("len")))),
            k.set(k.at(v("spans_at"), usize(0)), span(v("from"), v("len"))),
            *gather_write(1),
            k.ret(),
        ),
        k.if_(k.ne(st("write_mode"), e.n(WRITE_CHUNKED)), misuse()),
        k.if_(k.eq(v("len"), e.n(0)), k.ret()),
        # one chunk, one write: the size line, the data, CRLF
        let("chunk_head", e.mb.as_(e.rec(p("size", wire(v("len")))), k.lo("t_ChunkHead"))),
        let("size_line", codec_write("chunk", v("chunk_head"))),
        k.set(k.at(v("spans_at"), usize(0)), span_bytes(v("size_line"))),
        k.set(k.at(v("spans_at"), usize(1)), span(v("from"), v("len"))),
        k.set(k.at(v("spans_at"), usize(2)), span_text("s_crlf")),
        *gather_write(CHUNK_SPANS),
    )
    coro(
        "body_end",
        ["conn", "deadline"],
        ["conn_mut", "t_u64"],
        "t_void",
        k.if_(k.eq(st("write_mode"), e.n(WRITE_LENGTH)), k.if_(k.ne(st("write_left"), e.n(0)), misuse())),
        k.if_(
            k.eq(st("write_mode"), e.n(WRITE_CHUNKED)),
            *spans_let(),
            k.set(k.at(v("spans_at"), usize(0)), span_text("s_last_chunk")),
            *gather_write(1),
        ),
        k.set(st("write_mode"), i32(WRITE_NONE)),
    )
    coro(
        "shutdown",
        ["conn", "deadline"],
        ["conn_mut", "t_u64"],
        "t_void",
        let("status", io.await_op(timed(io.ex("shutdown", stream())))),
        k.if_(k.lt(v("status"), e.n(0)), throw("io", code=v("status"))),
    )
    coro(
        "drain",
        ["conn", "deadline"],
        ["conn_mut", "t_u64"],
        "t_void",
        # what is buffered is dropped with the rest: the connection serves nothing more
        k.set(st("start"), usize(0)),
        k.set(st("end"), usize(0)),
        k.set(st("read_mode"), i32(READ_NONE)),
        k.loop(
            "drain",
            let("got", io.read_within(stream(), buffer(), usize(0), blen(buffer()), remaining())),
            k.if_(k.eq(v("got"), kon("e_eof")), k.ret()),
            k.if_(k.lt(v("got"), e.n(0)), throw("io", code=v("got"))),
        ),
    )
    coro(
        "connect",
        ["host", "port", "cap", "deadline"],
        ["bytes_ref", "t_i32", "t_usize", "t_u64"],
        "conn",
        # the name NUL-terminated for the resolver (a NUL inside it would cut it short)
        new_bytes("host_text"),
        loop_i(
            "host",
            vlen(v("host")),
            let("byte", at(v("host"), v("i"))),
            k.if_(k.eq(v("byte"), e.n(0)), misuse()),
            push(v("host_text"), v("byte")),
        ),
        push(v("host_text"), k.num(0, "t_u8")),
        let(
            "addrs",
            e.match_of(
                io.resolve(bdata(v("host_text")), v("port"), remaining()),
                "resolved",
                None,
                p("addrs", e.call(e.fld(v("resolved"), "move"), e.tup())),
                p("err", throw("io", code=k.numc(v("resolved"), "t_i64"))),
            ),
        ),
        let("count", io.ex("addrs_len", v("addrs"))),
        let("last", k.numc(kon("e_ai_noname"), "t_i64")),
        loop_i(
            "addresses",
            v("count"),
            let("tcp", io.ex("tcp_new", e.tup())),
            let("status", io.tcp_connect(v("tcp"), v("addrs"), v("i"), remaining())),
            k.if_(
                k.eq(v("status"), e.n(0)),
                k.ret(k.call("conn_new", e.call(e.fld(v("tcp"), "move"), e.tup()), v("cap"))),
            ),
            k.set(v("last"), v("status")),
        ),
        throw("io", code=v("last")),
    )

    members = ["conn", "conn_ref", "conn_mut", "error", "graph", "codec"]
    members += ["error_" + kind for kind in ERROR_KINDS]
    members += [f"{n}_{part}" for n in ["bytes", "headers"] for part in ["ref", "mut", "new"]]
    members += ["bytes", "headers"]
    members += ["t_" + n for n in proto.MODEL_TYPES]
    members += ["text_eq", "text_u64", "header", "header_end", "header_find", "header_value_is", "header_value_u64"]
    members += ["header_has_token", "conn_new", "conn_keep_alive", "body_done"]
    if instrumented:
        members += ["conn_stats", "t_stats"]
    members += COROUTINES
    return x, members


def module(e, instrumented=False):
    """The library (`http.atz`), or with `instrumented` the build the tests import (`FILE_INSTRUMENTED`: the
    parsing cost counted, `conn_stats`)."""
    top = []
    _TG.imports(e, top, libs=("union", "option"))
    top.append(e.let("c", e.import_local("libc", "libc-hosted.atz")))
    top.append(e.let("box", e.import_local("box", box.FILES[box.BOX])))
    top.append(e.let("lt", e.import_local("lifetimes", "lifetimes.atz")))
    top.append(e.let("values", e.import_local("values", values.FILE)))
    top.append(e.let("tm", e.import_local("tm", themodel.FILE)))
    top.append(e.let("tml", e.import_local("tml", themodel_llvm.FILE)))
    top.append(e.let("ibl", e.import_local("ibl", inarybay_llvm.FILE)))
    top.append(e.let("uv", e.import_local("uv", "libuv-1.52.atz")))
    top.append(e.let("ex", e.import_local("executor", "executor-uv.atz")))

    top.append(e.let("proto", e.import_local("proto", proto.FILE)))
    label = "http_instrumented.lib" if instrumented else "http.lib"
    cf_lib_module(e, top, label, "lib", lambda e_: lib_body(e_, instrumented), "proto")
    return top
