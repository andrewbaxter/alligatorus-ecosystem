"""http.atz: low-level HTTP/1.1 connections for the llvm target on executor-uv.atz: coroutines (`llvm.coro_dep`:
awaited from an application's coroutines) reading and writing message heads through http-proto.atz's inarybay-llvm
codec and streaming bodies by the framing the heads declare, for a server (over connections `ex.accept` yields) and a
client (`connect`). Nothing here schedules: the application spawns its own tasks (`ex.task`) and awaits these.

The constant function `lib(setup)` makes the library (its types, dependencies and coroutines) over the protocol
`setup` (http-proto.atz's `setup(())`, re-exported here) and yields it as a record of constants: a module using it
makes it at its top level, `http.lib(http.setup(()))`. The protocol is the argument because a schema and its codec
are host values lowered into the code using them, never exported (postgres.atz does the same).

Types:
- `conn` is a connection: a record `{stream, buf, state}` of an owned executor stream, an owned read buffer (`ex.buf`,
  the capacity `conn_new` was given: a head longer than it is refused) and the framing state (a box-llvm.atz box of a
  record, owned: freed with the connection); dropping a connection closes its stream. `conn_new(stream, cap)` makes
  one over a connected or accepted stream (`cap` a usize: zero is a bug, it traps); `conn_ref`/`conn_mut` are
  lifetimes.atz's borrows of it, what the coroutines take.
- `deadline` arguments (`dl`, u64) are absolute executor times (`ex.now()` in milliseconds): every wait on the peer
  inside a call ends there with `io {code: uv.e_timedout}`, whatever came before, so a request or a response has one
  deadline across its head and body.
- `request` is `{method, target, version, headers}` and `response` `{version, status: u16, reason, headers}` (llvm
  records, owned through their fields): the heads as the application reads and writes them. `bytes` is the owned
  byte vec text is (`bytes_ref`, `bytes_mut`; `bytes_new(())` an owned empty one), `headers` the owned vec of
  `t_Header` (`{name, value}`; `headers_ref`, `headers_mut`, `headers_new`), in order; a header element's fields
  are read in place (`hd.at(i).name`). The protocol's heads (http-proto.atz's `t_Request`, `t_Response`) hold their
  header lines with the end line and the status line's rest as one text; http.atz converts. `graph` and `codec` are
  the protocol's.
- `error` is a union (an llvm exception; every coroutine throws it): `io {code}` (an executor status, i64:
  `uv.e_timedout` past the deadline, `uv.e_eof` when the peer ends the stream inside a head or a declared body,
  `uv.e_ai_*` when a name does not resolve, `uv.e_connrefused`, ...), `malformed {offset}` (a head or chunk framing
  the peer sent that the codec refuses (see http-proto.atz: a method or header name not a token, a control byte in a
  target, value or reason, a version not `HTTP/1.<digit>`, ...) or one it is short of bytes for once the head's
  terminator has arrived; `offset` (an option of a usize) `some` of where in the head, `none` for framing the
  library refuses: a `Content-Length` that is
  not a decimal number or a list of differing ones, a request without exactly one `Host` (none in HTTP/1.1, more
  than one in any version: RFC 9112 3.2), both `Transfer-Encoding` and `Content-Length` (request
  smuggling, RFC 9112 6.3), a `Transfer-Encoding` other than the one coding `chunked`, a chunk not followed by CRLF),
  `too_large {limit}` (a head longer than the connection's buffer, `limit` its capacity: usize) and `invalid
  {offset}` (what the application asked that the library refuses: a head it built that the codec refuses to write, a
  header name or value with forbidden bytes (header injection), a status outside 100..999 (`offset` `none`: a
  write has no input position), the same framing refusals as `malformed`, a head read while the body before it is unfinished,
  a head written while the body before it is, a body write past the declared length or with no body declared, a
  body ended short of it, a `body_read` range of no bytes); `ek_<kind>` are the variants' constructors. Nothing the
  peer sends and nothing the application asks out of turn traps.

Coroutines (each takes `c: conn_mut` and a deadline; `<name>_frame_p` is the pointer type of each one's frame, what
`tasks.Io.await_co` awaits it through):
- `request_read(c, dl)` -> `request`: the next request head; its body's framing is recorded for `body_read`
  (`Transfer-Encoding: chunked`, else `Content-Length: n` with n > 0, else no body) and whether the peer allows the
  connection to serve another request after it (`keep_alive`: HTTP/1.1 without a `close` in `Connection`, or HTTP/1.0
  with a `keep-alive` and no `close` there; `Connection` read as a comma list of tokens, case-insensitive; never for
  a chunked HTTP/1.0 message). Bytes already buffered past the previous body (a pipelined request) are read first.
- `response_read(c, dl, head_only)` -> `response`: the next response head; `head_only` (i1) says the request was
  HEAD, so the response has no body whatever it declares, as a 1xx, 204 or 304 has none; else chunked,
  `Content-Length`, or (neither) a body running until the peer closes (the connection then not kept).
- `body_read(c, buf, at, dl)` -> usize: the next bytes of the current body copied into `buf` (an `ex.buf`, borrowed
  mutably) from `at` (usize) to its end: their count, 0 once the body is over (a chunked body's last chunk read and its
  trailers parsed and dropped), so a body is read in a loop until 0; `at` not below the buffer's length is
  `invalid`. A peer closing inside a declared body is `io {code: uv.e_eof}`; a body running until close ends at the
  close.
- `body_discard(c, dl)`: the rest of the current body read and dropped (what an application not wanting a body, or
  the rest of one past its buffer, does before reading the next head).
- `request_write(c, req, dl)` and `response_write(c, resp, head_only, dl)`: the head written (taken: its
  fields move into the codec's writer); the body framing for `body_write` is what the head's headers declare:
  `Transfer-Encoding: chunked` (each `body_write` one chunk, `body_end` the last), else `Content-Length: n` (the
  writes must add up to `n` before `body_end`), else nothing (`head_only`, a 1xx, 204 or 304 status say so for a
  response whatever its headers). A body running until close is not framed here: write it with `ex.write` on the
  stream and shut it down.
- `body_write(c, data, len, dl)`: `len` (usize) bytes at `data` of the body, written in place (`ex.write_gather`: a
  chunk's size line, its data and CRLF as one write; what the stream does not take at once is copied), so they are
  free once the call returns (an empty chunked write sends nothing: the empty chunk ends a body). `body_end(c, dl)`: the body complete.
- `connect(host, port, cap, dl)` -> `conn`: `host` (a NUL-terminated name or address) resolved (`ex.resolve`, within
  the deadline), each address tried in order on a fresh TCP stream until one connects (the last failure's status is
  the `io` error when none does), the connection made with a buffer of `cap` (usize) bytes.
- `shutdown(c, dl)`: the write side shut (`ex.shutdown`), a failure `io`; what the peer still sends is the
  application's to read away (`ex.read` on `c.stream`) before dropping the connection, if it wants the peer to see
  the response (closing with unread bytes resets the connection).
Heads are parsed in place: the codec reads the buffered bytes up to a head's terminator (an empty line; a chunk
line's CRLF) as a byte slice, once, after the terminator has arrived; the search for it resumes where the previous
one stopped, so a head arriving a byte at a time costs O(n).

Dependencies: `keep_alive(c)` (conn_ref -> i1), `body_done(c)` (whether no body is left to read), `conn_stats(c)`
(conn_ref -> `t_stats` `{parses, scanned}`, u64s: the codec's runs on the connection and the buffer positions searched
for a terminator), `header_find(hd, name)` (headers_ref, a NUL-terminated name -> `some` index (usize) of the first
header with that name, ASCII case-insensitive, `none` when none has it), `header_value_is(hd, i, text)` (whether header
`i`'s value is `text`, case-insensitive; indices are usize),
`header_value_u64(hd, i)` (header `i`'s value as a decimal number, or -1), `header_has_token(hd, name, token)`
(whether a header `name`'s value, read as a comma list, holds the token, case-insensitive), `text_eq(a, b)`
(bytes_ref, a NUL-terminated text -> i1, case-insensitive), `text_u64(a)` (bytes_ref -> the decimal number, or -1),
`text(s)` (a NUL-terminated text -> a new `bytes`), `bytes_of(ptr, len)` (`len` (usize) bytes copied into a new `bytes`)
 and
`header(name, value)` (two NUL-terminated texts -> a new `t_Header`).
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
    unwrap_cve_m,
    xx,
)
from ..uv import tasks
from . import proto

FILE = "http.atz"

_TG = TargetLlvm()
# the module-level imports the constant function's body lowers in
IMPORTS = ["lib", "box", "union", "option", "lt", "tm", "tml", "ibl", "uv", "ex", "ex_slice", "c", "values"]

ERROR_KINDS = {
    "io": [("code", "t_i64")],
    "malformed": [("offset", "t_ousize")],
    "too_large": [("limit", "t_usize")],
    "invalid": [("offset", "t_ousize")],
}
# the framing state: what is buffered (positions in the read buffer), how far the search for the terminator of the
# head being read has come (`scan`, from `start`: the next position a terminator may begin at), the body being read,
# the body being written (what is left of a declared body: a count on the wire, u64 as a `Content-Length` or a chunk
# size is), and what parsing has cost (`STATS`)
STATE = [
    ("start", "t_usize"),
    ("end", "t_usize"),
    ("scan", "t_usize"),
    ("parses", "t_u64"),
    ("scanned", "t_u64"),
    ("rmode", "t_i32"),
    ("rstate", "t_i32"),
    ("rleft", "t_u64"),
    ("wmode", "t_i32"),
    ("wleft", "t_u64"),
    ("keep", "t_i32"),
]
# what a head's headers say of its body (`framing_request`, `framing_response`, `framing_write`): the mode (`R_*`
# reading, `W_*` writing), the length a `Content-Length` declares, whether the connection may serve another message
# (reading)
FRAMING = [("mode", "t_i32"), ("left", "t_u64"), ("keep", "t_i32")]
# what `list_count` finds in a header's comma list: its elements, those that are the token
COUNTS = [("total", "t_usize"), ("matched", "t_usize")]
# what parsing has cost on a connection (`conn_stats`): the codec's runs (one per head, chunk line or trailer
# section, however its bytes arrived) and the positions searched for a terminator (each at most once)
STATS = [("parses", "t_u64"), ("scanned", "t_u64")]
R_NONE, R_LENGTH, R_CHUNKED, R_UNTIL_CLOSE = 0, 1, 2, 3
S_HEAD, S_DATA, S_CRLF, S_TRAILERS = 0, 1, 2, 3
W_NONE, W_LENGTH, W_CHUNKED = 0, 1, 2
# what `content_length` yields besides a length
CL_NONE, CL_INVALID = -1, -2
# the dependencies that fail (a framing header they refuse, a status they cannot write); the others are plain
THROWING = ["framing_request", "framing_response", "framing_write", "status_line_of"]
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
    "connect",
]


def lib_body(e):
    """The statements of `lib`'s body and the names of the record it yields."""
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
    # what `io.text_buf` and the codec read (a byte slice)
    x.append(let("ex_str_of", e.fld(e.call(e.fld(v("ex_slice"), "type"), v("t_u8")), "of")))
    # a position that may be absent (a header's index, an error's offset)
    x.append(let("ousize", e.call(e.fld(v("option"), "type"), v("t_usize"))))
    x.append(let("t_ousize", e.fld(v("ousize"), "type")))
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
        ("lines", e.call_m(e.fld(st, "lists"), "get", e.s("lines"))),
        (
            "headers",
            unwrap_cve_m(
                e,
                e.call(
                    e.fld(v("tml"), "list_of"),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p("graph", v("graph")),
                        p(
                            "ref",
                            e.call(
                                e.fld(v("tm"), "ref", "list"),
                                e.call(
                                    e.fld(v("tm"), "ref", "named"), e.call_m(e.fld(st, "handles"), "get", e.s("Header"))
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    ]:
        x.append(let(name + "_r", info))
        for part in ["type", "ref", "mut", "new"]:
            x.append(let(f"{name}_{part}", e.call_m0(v(name + "_r"), part)))
        x.append(let(name, v(name + "_type")))
    # the heads as the application has them: the protocol's, their header lines as the headers alone
    for name, fields in [
        ("request", [("method", "bytes"), ("target", "bytes"), ("version", "bytes"), ("headers", "headers")]),
        ("response", [("version", "bytes"), ("status", "t_u16"), ("reason", "bytes"), ("headers", "headers")]),
    ]:
        x.append(let(name, e.call(e.fld(v("lib"), "record"), e.rec(*[p(f, v(t_)) for f, t_ in fields]))))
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
    x.append(let("ek_d", e.call(e.fld(v("union"), "declare"), e.tup(*[e.s(kd) for kd in ERROR_KINDS]))))
    payloads = []
    for kind, fields in ERROR_KINDS.items():
        x.append(let("ekp_" + kind, e.call(e.fld(v("lib"), "record"), e.rec(*[p(n, v(t_)) for n, t_ in fields]))))
        payloads.append(p(kind, v("ekp_" + kind)))
    x.append(
        let(
            "ek_i",
            e.call(
                e.fld(v("union"), "impl"), e.rec(p("union", e.fld(v("ek_d"), "raw")), p("payloads", e.rec(*payloads)))
            ),
        )
    )
    x.append(let("error", e.fld(v("ek_i"), "type")))
    for kind in ERROR_KINDS:
        x.append(let("ek_" + kind, e.call(e.fld(e.fld(v("ek_i"), "make"), "get"), e.s(kind))))
    # the framing state (boxed: owned by the connection, freed with it), what a head's framing says, what a comma
    # list holds, the connection
    for name, fields in [("t_state", STATE), ("t_framing", FRAMING), ("t_counts", COUNTS), ("t_stats", STATS)]:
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

    def some_u(x):
        """`some` of the usize `x` (`t_ousize`)."""
        return e.call(e.fld(k.lo("ousize"), "some"), x)

    def none_u():
        return e.call(e.fld(k.lo("ousize"), "none"), e.tup())

    def found(opt):
        """Whether the option `opt` holds a value (i1)."""
        return e.match_of(opt, "__found", None, p("some", true()), p("none", false()))

    def throw(kind, **fields):
        return e.call(
            k.lof("lib", "throw"), e.call(k.lo("ek_" + kind), e.rec(*[p(n, val) for n, val in fields.items()]))
        )

    def c(name, *args):
        return k.lib("c", name, *args)

    def kon(name):
        return k.lof("uv", name)

    def valued(label, *stmts):
        return e.mb.labeled(label, e.seq(*stmts[:-1], e.mb.return_to(label, stmts[-1])))

    def stream():
        return e.fld(v("c"), "stream")

    def buffer():
        return e.fld(v("c"), "buf")

    def st(name):
        """The place of the field `name` of the connection `c`'s framing state (in its box)."""
        return e.fld(e.call(e.fld(e.fld(v("c"), "state"), "get"), e.tup()), name)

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

    def timed(op):
        return io.ex("timeout", op, io.remaining(v("dl")))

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

    def span(ptr, len_):
        """The `len_` (usize) bytes at `ptr` as an executor span (a byte slice: a view)."""
        return e.mb.as_(e.tup(ptr, len_), k.lo("ex_str_of"))

    def gather_write(n):
        """Statements: the first `n` spans at `spp` (a pointer into a stack array of them) written to the
        connection's stream as one write, a failure thrown."""
        spans = e.mb.as_(e.tup(v("spp"), usize(n)), k.lo("ex_spans_of"))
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

    # range_eq(a, start, end, b): whether the bytes `start` up to `end` of `a` are the text `b`, case-insensitive
    dep(
        "range_eq",
        ["a", "start", "end", "b"],
        ["bytes_ref", "t_usize", "t_usize", "t_pu8"],
        "t_i1",
        let("n", c("strlen", v("b"))),
        k.if_(k.ne(k.sub(v("end"), v("start")), v("n")), k.ret(false())),
        loop_i(
            "cmp",
            v("n"),
            k.if_(k.ne(lower(at(v("a"), k.add(v("start"), v("i")))), lower(k.at(v("b"), v("i")))), k.ret(false())),
        ),
        k.ret(true()),
    )
    dep(
        "text_eq",
        ["a", "b"],
        ["bytes_ref", "t_pu8"],
        "t_i1",
        k.ret(k.call("range_eq", v("a"), usize(0), e.fld(v("a"), "len"), v("b"))),
    )
    dep(
        "header_find",
        ["hd", "name"],
        ["headers_ref", "t_pu8"],
        "t_ousize",
        loop_i(
            "find",
            e.fld(v("hd"), "len"),
            k.if_(k.call("text_eq", e.fld(at(v("hd"), v("i")), "name"), v("name")), k.ret(some_u(v("i")))),
        ),
        k.ret(none_u()),
    )

    def header_values(name, *stmts):
        """A loop over the headers `hd` named by the text `name`: `stmts` over `val` (the value, in place) and `n`
        (its length, usize)."""
        return loop_over(
            "hdrs",
            "hi",
            usize(0),
            e.fld(v("hd"), "len"),
            k.if_(
                k.call("text_eq", e.fld(at(v("hd"), v("hi")), "name"), name),
                let("n", e.fld(e.fld(at(v("hd"), v("hi")), "value"), "len")),
                *stmts,
            ),
        )

    def val():
        return e.fld(at(v("hd"), v("hi")), "value")

    # list_count(hd, name, token): the elements of the comma lists the headers `name` hold (RFC 9110 5.6.1: empty
    # ones dropped, each trimmed of spaces and tabs) and how many of them are `token` (case-insensitive)
    dep(
        "list_count",
        ["hd", "name", "token"],
        ["headers_ref", "t_pu8", "t_pu8"],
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
                k.add(v("n"), e.n(1)),
                k.if_(
                    or_(k.eq(v("j"), v("n")), k.eq(at(val(), v("j")), e.n(ord(",")))),
                    let("s", v("from")),
                    let("t", v("j")),
                    k.loop(
                        "lead",
                        k.if_(or_(k.ge(v("s"), v("t")), e.not_(blank(at(val(), v("s"))))), k.brk("lead")),
                        incr("s"),
                    ),
                    k.loop(
                        "trail",
                        k.if_(
                            or_(k.ge(v("s"), v("t")), e.not_(blank(at(val(), k.sub(v("t"), e.n(1)))))), k.brk("trail")
                        ),
                        k.set(v("t"), k.sub(v("t"), e.n(1))),
                    ),
                    k.if_(
                        k.gt(v("t"), v("s")),
                        incr("total"),
                        k.if_(k.call("range_eq", val(), v("s"), v("t"), v("token")), incr("matched")),
                    ),
                    k.set(v("from"), k.add(v("j"), e.n(1))),
                ),
            ),
        ),
        k.ret(e.mb.as_(e.rec(p("total", v("total")), p("matched", v("matched"))), k.lo("t_counts"))),
    )
    dep(
        "header_has_token",
        ["hd", "name", "token"],
        ["headers_ref", "t_pu8", "t_pu8"],
        "t_i1",
        k.ret(k.gt(e.fld(k.call("list_count", v("hd"), v("name"), v("token")), "matched"), e.n(0))),
    )

    def digit(d):
        return both(k.ge(d, e.n(ord("0"))), k.le(d, e.n(ord("9"))))

    # content_length(hd): the length the `Content-Length` headers declare: each a comma list of decimal numbers
    # (RFC 9110 8.6), all the same; CL_NONE without one, CL_INVALID for anything else (an empty or non-decimal
    # element, differing numbers, more digits than fit)
    dep(
        "content_length",
        ["hd"],
        ["headers_ref"],
        "t_i64",
        let("found", i64(CL_NONE)),
        header_values(
            k.cstr("s_content_length"),
            let("num", i64(0)),
            let("digits", i32(0)),
            let("after", i32(0)),
            loop_over(
                "elems",
                "j",
                usize(0),
                k.add(v("n"), e.n(1)),
                k.if_else(
                    or_(k.eq(v("j"), v("n")), k.eq(at(val(), v("j")), e.n(ord(",")))),
                    e.seq(
                        k.if_(k.eq(v("digits"), e.n(0)), k.ret(i64(CL_INVALID))),
                        k.if_(both(k.ge(v("found"), e.n(0)), k.ne(v("found"), v("num"))), k.ret(i64(CL_INVALID))),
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
                                    k.ret(i64(CL_INVALID)),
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
    dep(
        "text_u64",
        ["a"],
        ["bytes_ref"],
        "t_i64",
        let("n", i64(0)),
        let("count", e.fld(v("a"), "len")),
        k.if_(either(k.eq(v("count"), e.n(0)), k.gt(v("count"), e.n(MAX_DECIMAL_DIGITS))), k.ret(i64(-1))),
        loop_i(
            "digits",
            v("count"),
            let("d", at(v("a"), v("i"))),
            k.if_(e.not_(digit(v("d"))), k.ret(i64(-1))),
            k.set(v("n"), k.add(k.mul(v("n"), e.n(10)), k.sub(k.numc(v("d"), "t_i64"), e.n(ord("0"))))),
        ),
        k.ret(v("n")),
    )
    dep(
        "bytes_of",
        ["ptr", "len"],
        ["t_pu8", "t_usize"],
        "bytes",
        new_bytes("out"),
        loop_i("copy", v("len"), push(v("out"), k.at(v("ptr"), v("i")))),
        k.ret(e.call_m0(v("out"), "move")),
    )
    dep("text", ["s"], ["t_pu8"], "bytes", k.ret(k.call("bytes_of", v("s"), c("strlen", v("s")))))

    # the status line's rest (the codec's `status_reason`: three digits, then nothing or a space and the reason) and
    # back
    dep(
        "status_of",
        ["sr"],
        ["bytes_ref"],
        "t_u16",
        let("n", k.num(0, "t_u16")),
        loop_i(
            "digits",
            usize(STATUS_DIGITS),
            k.set(v("n"), k.add(k.mul(v("n"), e.n(10)), k.sub(k.numc(at(v("sr"), v("i")), "t_u16"), e.n(ord("0"))))),
        ),
        k.ret(v("n")),
    )
    dep(
        "reason_of",
        ["sr"],
        ["bytes_ref"],
        "bytes",
        new_bytes("out"),
        loop_over("copy", "i", usize(STATUS_DIGITS + 1), e.fld(v("sr"), "len"), push(v("out"), at(v("sr"), v("i")))),
        k.ret(e.call_m0(v("out"), "move")),
    )

    def status_digit(div):
        return k.wrap(k.add(k.rem(k.div(v("status"), e.n(div)), e.n(10)), e.n(ord("0"))), "t_u8")

    dep(
        "status_line_of",
        ["status", "reason"],
        ["t_u16", "bytes_ref"],
        "bytes",
        k.if_(either(k.lt(v("status"), e.n(100)), k.gt(v("status"), e.n(999))), throw("invalid", offset=none_u())),
        new_bytes("out"),
        *[push(v("out"), status_digit(div)) for div in [100, 10, 1]],
        push(v("out"), k.num(ord(" "), "t_u8")),
        loop_i("copy", e.fld(v("reason"), "len"), push(v("out"), at(v("reason"), v("i")))),
        k.ret(e.call_m0(v("out"), "move")),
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
        "t_ousize",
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

    dep(
        "header",
        ["name", "value"],
        ["t_pu8", "t_pu8"],
        "t_Header",
        k.ret(
            e.mb.as_(
                e.rec(p("name", k.call("text", v("name"))), p("value", k.call("text", v("value")))), k.lo("t_Header")
            )
        ),
    )
    dep(
        "header_value_is",
        ["hd", "i", "text"],
        ["headers_ref", "t_usize", "t_pu8"],
        "t_i1",
        k.ret(k.call("text_eq", e.fld(at(v("hd"), v("i")), "value"), v("text"))),
    )
    dep(
        "header_value_u64",
        ["hd", "i"],
        ["headers_ref", "t_usize"],
        "t_i64",
        k.ret(k.call("text_u64", e.fld(at(v("hd"), v("i")), "value"))),
    )
    # the codec's header lines and the application's headers: each line taken off in order, a field's header kept
    # (the end line dropped); and back, the end line last
    dep(
        "headers_of_lines",
        ["ls"],
        ["lines"],
        "headers",
        let("out", e.call(k.lo("headers_new"), e.tup())),
        k.loop(
            "lines",
            k.if_(k.eq(e.fld(v("ls"), "len"), e.n(0)), k.brk("lines")),
            e.match_of(
                e.call(e.fld(v("ls"), "remove"), usize(0)),
                "__l",
                None,
                p("Field", push(v("out"), v("__l"))),
                p("End", e.seq()),
            ),
        ),
        k.ret(e.call_m0(v("out"), "move")),
    )
    dep(
        "lines_of_headers",
        ["hs"],
        ["headers"],
        "lines",
        let("out", e.call(k.lo("lines_new"), e.tup())),
        k.loop(
            "headers",
            k.if_(k.eq(e.fld(v("hs"), "len"), e.n(0)), k.brk("headers")),
            push(v("out"), line("Field", e.call(e.fld(v("hs"), "remove"), usize(0)))),
        ),
        push(v("out"), line("End", e.call(k.lof("values", "zero"), k.lo("t_EndOfHeaders")))),
        k.ret(e.call_m0(v("out"), "move")),
    )
    dep(
        "conn_new",
        ["s", "cap"],
        ["stream", "t_usize"],
        "conn",
        # a zero capacity is the program's bug
        k.if_(k.eq(v("cap"), e.n(0)), e.call(k.lof("lib", "trap"), e.tup())),
        k.ret(
            e.mb.as_(
                e.rec(
                    p("stream", v("s")),
                    p("buf", io.ex("buf_new", v("cap"))),
                    p("state", e.call(k.lo("state_new"), e.call(k.lof("values", "zero"), k.lo("t_state")))),
                ),
                k.lo("conn"),
            )
        ),
    )
    dep("keep_alive", ["c"], ["conn_ref"], "t_i1", k.ret(k.ne(st("keep"), e.n(0))))
    dep(
        "conn_stats",
        ["c"],
        ["conn_ref"],
        "t_stats",
        k.ret(e.mb.as_(e.rec(*[p(n, st(n)) for n, _ in STATS]), k.lo("t_stats"))),
    )
    dep("body_done", ["c"], ["conn_ref"], "t_i1", k.ret(k.eq(st("rmode"), e.n(R_NONE))))

    def framing(refusal, coded, length):
        """Statements over the headers `hd`: `coded()` for `Transfer-Encoding: chunked`, else `length(n)` for a
        `Content-Length`, else nothing; the error kind `refusal` (offset `none`) for another coding, both headers (RFC
        9112 6.3: a message with both is refused, never one of them believed) or a `Content-Length` that is not one
        decimal number."""
        refuse = throw(refusal, offset=none_u())
        return [
            let("cl", k.call("content_length", v("hd"))),
            k.if_(k.eq(v("cl"), e.n(CL_INVALID)), refuse),
            k.if_else(
                found(k.call("header_find", v("hd"), k.cstr("s_transfer_encoding"))),
                e.seq(
                    k.if_(k.ge(v("cl"), e.n(0)), refuse),
                    let("tc", k.call("list_count", v("hd"), k.cstr("s_transfer_encoding"), k.cstr("s_chunked"))),
                    k.if_(
                        either(k.ne(e.fld(v("tc"), "total"), e.n(1)), k.ne(e.fld(v("tc"), "matched"), e.n(1))), refuse
                    ),
                    coded(),
                ),
                k.if_(k.ge(v("cl"), e.n(0)), length(k.numc(v("cl"), "t_u64"))),
            ),
        ]

    def framed():
        """The `t_framing` of the locals `mode`, `left` and `keep`, returned."""
        return k.ret(
            e.mb.as_(e.rec(p("mode", v("mode")), p("left", v("left")), p("keep", v("keep"))), k.lo("t_framing"))
        )

    def connection_has(token):
        return k.call("header_has_token", v("hd"), k.cstr("s_connection"), k.cstr(token))

    def framing_read(none, body_default):
        """Statements: the body framing to read from the headers `hd` and the version, returned: no body when
        `none`, chunked, a length (0: none), else `body_default`; and whether the connection stays open (never after
        a body running until close, nor a chunked HTTP/1.0 one, RFC 9112 6.1)."""
        return [
            let("mode", i32(body_default)),
            let("left", u64(0)),
            k.if_else(
                none,
                k.set(v("mode"), i32(R_NONE)),
                e.seq(
                    *framing(
                        "malformed",
                        lambda: k.set(v("mode"), i32(R_CHUNKED)),
                        lambda n: e.seq(
                            k.set(v("left"), n),
                            k.set(v("mode"), e.if_else(k.eq(n, e.n(0)), i32(R_NONE), i32(R_LENGTH))),
                        ),
                    )
                ),
            ),
            # the version is `HTTP/1.<digit>` (the codec checks): 1.0 closes unless asked, later ones keep unless asked
            let("v10", k.eq(at(v("version"), usize(VERSION_MINOR_AT)), e.n(ord("0")))),
            let(
                "keep",
                e.if_else(
                    connection_has("s_close"),
                    i32(0),
                    e.if_else(v("v10"), e.if_else(connection_has("s_keep_alive"), i32(1), i32(0)), i32(1)),
                ),
            ),
            k.if_(
                either(k.eq(v("mode"), e.n(R_UNTIL_CLOSE)), both(v("v10"), k.eq(v("mode"), e.n(R_CHUNKED)))),
                k.set(v("keep"), i32(0)),
            ),
            framed(),
        ]

    # a request has exactly one `Host` (RFC 9112 3.2): none is refused in HTTP/1.1, more than one in any version
    dep(
        "framing_request",
        ["hd", "version"],
        ["headers_ref", "bytes_ref"],
        "t_framing",
        let("hosts", usize(0)),
        header_values(k.cstr("s_host"), incr("hosts")),
        k.if_(
            either(
                k.gt(v("hosts"), e.n(1)),
                both(k.eq(v("hosts"), e.n(0)), k.ne(at(v("version"), usize(VERSION_MINOR_AT)), e.n(ord("0")))),
            ),
            throw("malformed", offset=none_u()),
        ),
        *framing_read(false(), R_NONE),
    )

    def bodiless(status):
        """Whether a response's `status` (u16) says it has no body: 1xx, 204, 304."""
        return either(k.lt(status, e.n(200)), either(k.eq(status, e.n(204)), k.eq(status, e.n(304))))

    dep(
        "framing_response",
        ["hd", "version", "status", "head_only"],
        ["headers_ref", "bytes_ref", "t_u16", "t_i1"],
        "t_framing",
        *framing_read(either(v("head_only"), bodiless(v("status"))), R_UNTIL_CLOSE),
    )
    dep(
        "framing_write",
        ["hd", "none"],
        ["headers_ref", "t_i1"],
        "t_framing",
        let("mode", i32(W_NONE)),
        let("left", u64(0)),
        let("keep", i32(0)),
        # the application's head: the same framing refusals, as `invalid`
        *framing(
            "invalid",
            lambda: k.set(v("mode"), i32(W_CHUNKED)),
            lambda n: e.seq(k.set(v("left"), n), k.set(v("mode"), i32(W_LENGTH))),
        ),
        k.if_(v("none"), k.set(v("mode"), i32(W_NONE)), k.set(v("left"), u64(0))),
        framed(),
    )

    # --- coroutines ---
    def coro(name, params, types, ret, *stmts):
        """A coroutine dependency throwing `error`, labeled `fn` (`k.ret` leaves it), with its frame pointer type
        `<name>_frame_p`."""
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
        x.append(let(name + "_frame_p", e.call(e.fld(v("lib"), "ptr"), e.fld(v(name), "frame_t"))))

    def fill():
        """In a coroutine taking `c` and `dl`: more bytes from the peer into the buffer (what is unread moved to its
        start when the end is reached): their count, 0 at the end of the stream; a full buffer holding one
        unfinished head is `too_large`. Inline code: the connection's borrow stays the caller's (handed to another
        coroutine's frame it would move)."""
        return valued(
            "__fill",
            let("__cap", blen(buffer())),
            k.if_(k.eq(st("start"), st("end")), k.set(st("start"), usize(0)), k.set(st("end"), usize(0))),
            k.if_(
                k.eq(st("end"), v("__cap")),
                k.if_(k.eq(st("start"), e.n(0)), throw("too_large", limit=v("__cap"))),
                c("memmove", k.cast(base(), "t_pv"), k.cast(k.add(base(), st("start")), "t_pv"), unread()),
                k.set(st("end"), unread()),
                k.set(st("start"), usize(0)),
            ),
            let(
                "__got",
                io.read_within(stream(), buffer(), st("end"), k.sub(v("__cap"), st("end")), io.remaining(v("dl"))),
            ),
            k.if_(k.eq(v("__got"), kon("e_eof")), e.mb.return_to("__fill", i64(0))),
            k.if_(k.lt(v("__got"), e.n(0)), throw("io", code=v("__got"))),
            k.set(st("end"), k.add(st("end"), io.count(v("__got")))),
            v("__got"),
        )

    def more_read():
        """Statement: when the local `more` says so (a loop round found too few bytes: MORE_NEEDED, the stream ending
        first `io {uv.e_eof}`; or a body running until close: MORE_UNTIL_CLOSE, the stream ending the body), the
        buffer filled first. The one place a loop fills (inline code: each copy of it is big)."""
        return k.if_(
            k.ne(v("more"), e.n(0)),
            k.if_(
                k.eq(fill(), e.n(0)),
                k.if_(k.ne(v("more"), e.n(MORE_UNTIL_CLOSE)), throw("io", code=k.numc(kon("e_eof"), "t_i64"))),
                k.set(st("rmode"), i32(R_NONE)),
            ),
            k.set(v("more"), i32(MORE_NONE)),
        )

    def parse(label, prefix, again, *on_value):
        """A loop parsing the message `prefix` in place from the buffered bytes: `on_value` statements over `r`
        (`{value, pos}`), which leave the loop. The codec runs once, over the bytes up to the message's terminator
        (an empty line's CRLF, a chunk line's CRLF: `terminator_find`, searched from where the last round stopped,
        the connection's `scan`): until it has arrived the head is read further (`more` set and the loop `again`
        next: this one, starting with `more_read`, or an enclosing one that does), so a head arriving a byte at a
        time costs each byte one look. Whatever the codec refuses of the bytes up to the terminator is
        `malformed` (its offset where in the head)."""
        return k.loop(
            label,
            *([more_read()] if again == label else []),
            let("n", unread()),
            let("head", k.add(base(), st("start"))),
            let(
                "hl",
                e.match_of(
                    k.call("terminator_find", v("head"), v("n"), st("scan"), false() if prefix == "chunk" else true()),
                    "__hl",
                    None,
                    p("some", v("__hl")),
                    p(
                        "none",
                        e.seq(
                            # every position a terminator could begin at with the bytes there was looked at: the next
                            # search starts at the last byte (a CRLF's first byte may be the last one there)
                            let("__next", e.if_else(k.gt(v("n"), e.n(0)), k.sub(v("n"), e.n(1)), usize(0))),
                            k.if_(
                                k.gt(v("__next"), st("scan")),
                                k.set(st("scanned"), k.add(st("scanned"), wire(k.sub(v("__next"), st("scan"))))),
                                k.set(st("scan"), v("__next")),
                            ),
                            k.set(v("more"), i32(MORE_NEEDED)),
                            k.cont(again),
                        ),
                    ),
                ),
            ),
            # positions up to the terminator's start looked at
            k.set(st("scanned"), k.add(st("scanned"), wire(k.sub(k.sub(v("hl"), e.n(CRLF_LEN - 1)), st("scan"))))),
            k.set(st("scan"), usize(0)),
            k.set(st("parses"), k.add(st("parses"), e.n(1))),
            # the read alone is guarded (a guard has one exception type)
            let(
                "r",
                e.mb.try_catch_finally(
                    codec_read(prefix, e.mb.as_(e.tup(v("head"), v("hl")), k.lo("ex_str_of"))),
                    ("__pe", k.lo("err_t"), throw("malformed", offset=e.fld(v("__pe"), "offset"))),
                    None,
                ),
            ),
            *on_value,
        )

    def consumed():
        """Statement: the parsed head's bytes taken off the buffer (the codec's position, a usize)."""
        return k.set(st("start"), k.add(st("start"), e.fld(v("r"), "pos")))

    def misuse():
        return throw("invalid", offset=none_u())

    def body_unfinished_refused():
        """Statement: a head read while the body before it is unfinished is the application's misuse (it reads or
        discards the body first)."""
        return k.if_(k.ne(st("rmode"), e.n(R_NONE)), misuse())

    def state_read_set(framing_call):
        """Statements: the framing of the head just read (`framing_call`, a `t_framing`) as the body to read."""
        return [
            let("fr", framing_call),
            k.set(st("rmode"), e.fld(v("fr"), "mode")),
            k.set(st("rleft"), e.fld(v("fr"), "left")),
            k.set(st("rstate"), i32(S_HEAD)),
            k.set(st("keep"), e.fld(v("fr"), "keep")),
        ]

    def headers_moved(rv):
        return p("headers", k.call("headers_of_lines", e.call_m0(e.fld(v(rv), "headers"), "move")))

    coro(
        "request_read",
        ["c", "dl"],
        ["conn_mut", "t_u64"],
        "request",
        body_unfinished_refused(),
        let("more", i32(MORE_NONE)),
        parse(
            "head",
            "request",
            "head",
            consumed(),
            let("rv", e.fld(v("r"), "value")),
            let(
                "m",
                e.mb.as_(
                    e.rec(
                        *[p(f, e.call_m0(e.fld(v("rv"), f), "move")) for f in ["method", "target", "version"]],
                        headers_moved("rv"),
                    ),
                    k.lo("request"),
                ),
            ),
            *state_read_set(k.call("framing_request", e.fld(v("m"), "headers"), e.fld(v("m"), "version"))),
            k.ret(v("m")),
        ),
    )
    coro(
        "response_read",
        ["c", "dl", "head_only"],
        ["conn_mut", "t_u64", "t_i1"],
        "response",
        body_unfinished_refused(),
        let("more", i32(MORE_NONE)),
        parse(
            "head",
            "response",
            "head",
            consumed(),
            let("rv", e.fld(v("r"), "value")),
            let(
                "m",
                e.mb.as_(
                    e.rec(
                        p("version", e.call_m0(e.fld(v("rv"), "version"), "move")),
                        p("status", k.call("status_of", e.fld(v("rv"), "status_reason"))),
                        p("reason", k.call("reason_of", e.fld(v("rv"), "status_reason"))),
                        headers_moved("rv"),
                    ),
                    k.lo("response"),
                ),
            ),
            *state_read_set(
                k.call(
                    "framing_response",
                    e.fld(v("m"), "headers"),
                    e.fld(v("m"), "version"),
                    e.fld(v("m"), "status"),
                    v("head_only"),
                )
            ),
            k.ret(v("m")),
        ),
    )

    def in_state(mode, state=None):
        test = k.eq(st("rmode"), e.n(mode))
        if state is not None:
            test = both(test, k.eq(st("rstate"), e.n(state)))
        return test

    def body_loop(done, take, taken):
        """The loop reading the current body: `done` when it is over, `take(*limit)` statements taking buffered
        bytes (at most `limit`, a wire count, when given), binding their count `n` (usize) and taking them off the
        buffer, `taken` after a take."""
        return e.seq(
            let("more", i32(MORE_NONE)),
            k.loop(
                "body",
                k.if_(in_state(R_NONE), done),
                more_read(),
                # declared bytes: a length's, or a chunk's data
                k.if_(
                    either(in_state(R_LENGTH), in_state(R_CHUNKED, S_DATA)),
                    k.if_(k.eq(unread(), e.n(0)), k.set(v("more"), i32(MORE_NEEDED)), k.cont("body")),
                    *take(st("rleft")),
                    k.set(st("rleft"), k.sub(st("rleft"), wire(v("n")))),
                    k.if_(
                        k.eq(st("rleft"), e.n(0)),
                        k.if_else(
                            in_state(R_LENGTH), k.set(st("rmode"), i32(R_NONE)), k.set(st("rstate"), i32(S_CRLF))
                        ),
                    ),
                    taken,
                ),
                # the CRLF after a chunk's data
                k.if_(
                    in_state(R_CHUNKED, S_CRLF),
                    k.if_(k.lt(unread(), e.n(2)), k.set(v("more"), i32(MORE_NEEDED)), k.cont("body")),
                    k.if_(
                        either(
                            k.ne(k.at(base(), st("start")), e.n(ord("\r"))),
                            k.ne(k.at(base(), k.add(st("start"), e.n(1))), e.n(ord("\n"))),
                        ),
                        throw("malformed", offset=none_u()),
                    ),
                    k.set(st("start"), k.add(st("start"), e.n(2))),
                    k.set(st("rstate"), i32(S_HEAD)),
                    k.cont("body"),
                ),
                # a chunk's size line: 0 ends the chunks, the trailers follow
                k.if_(
                    in_state(R_CHUNKED, S_HEAD),
                    parse(
                        "chunk",
                        "chunk",
                        "body",
                        consumed(),
                        let("size", e.fld(e.fld(v("r"), "value"), "size")),
                        k.if_else(
                            k.eq(v("size"), e.n(0)),
                            k.set(st("rstate"), i32(S_TRAILERS)),
                            e.seq(k.set(st("rleft"), v("size")), k.set(st("rstate"), i32(S_DATA))),
                        ),
                        k.brk("chunk"),
                    ),
                    k.cont("body"),
                ),
                k.if_(
                    in_state(R_CHUNKED, S_TRAILERS),
                    parse(
                        "trailers", "trailers", "body", consumed(), k.set(st("rmode"), i32(R_NONE)), k.brk("trailers")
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

    coro(
        "body_read",
        ["c", "buf", "at", "dl"],
        ["conn_mut", "buf_mut", "t_usize", "t_u64"],
        "t_usize",
        # a range of no bytes would read as the body's end
        k.if_(k.ge(v("at"), blen(v("buf"))), misuse()),
        let("len", k.sub(blen(v("buf")), v("at"))),
        let("dst", k.add(bdata(v("buf")), v("at"))),
        body_loop(
            k.ret(usize(0)),
            lambda *limit: [
                let("n", min_(v("len"), unread())),
                # a limit below a usize count fits a usize
                *[k.if_(k.lt(lim, wire(v("n"))), k.set(v("n"), k.numc(lim, "t_usize"))) for lim in limit],
                c("memcpy", k.cast(v("dst"), "t_pv"), k.cast(k.add(base(), st("start")), "t_pv"), v("n")),
                k.set(st("start"), k.add(st("start"), v("n"))),
            ],
            k.ret(v("n")),
        ),
    )
    coro(
        "body_discard",
        ["c", "dl"],
        ["conn_mut", "t_u64"],
        "t_void",
        body_loop(
            k.ret(),
            lambda *limit: [
                let("n", unread()),
                *[k.if_(k.lt(lim, wire(v("n"))), k.set(v("n"), k.numc(lim, "t_usize"))) for lim in limit],
                k.set(st("start"), k.add(st("start"), v("n"))),
            ],
            k.cont("body"),
        ),
    )

    def write_head(name, params, types, prefix, fields, none):
        """The coroutine writing a head of `prefix` over the parameter `m` (taken, `fields` the protocol head's
        fields from it): the body framing to write is the head's, none when `none`; the protocol's head holds the
        header lines. The framing becomes the connection's once the head is written; a body before it unfinished
        (chunked, or a length not all written) is the application's misuse."""
        coro(
            name,
            ["c", "m"] + params + ["dl"],
            ["conn_mut", prefix] + types + ["t_u64"],
            "t_void",
            k.if_(
                either(
                    k.eq(st("wmode"), e.n(W_CHUNKED)), both(k.eq(st("wmode"), e.n(W_LENGTH)), k.ne(st("wleft"), e.n(0)))
                ),
                misuse(),
            ),
            let("fr", k.call("framing_write", e.fld(v("m"), "headers"), none)),
            let(
                "pm",
                e.mb.as_(
                    e.rec(
                        *[p(f, val) for f, val in fields],
                        p("headers", k.call("lines_of_headers", e.call_m0(e.fld(v("m"), "headers"), "move"))),
                    ),
                    k.lo("t_" + prefix.capitalize()),
                ),
            ),
            let("out", codec_write(prefix, v("pm"))),
            *stream_write(v("out"), vlen(v("out"))),
            k.set(st("wmode"), e.fld(v("fr"), "mode")),
            k.set(st("wleft"), e.fld(v("fr"), "left")),
        )

    def moved(f):
        return e.call_m0(e.fld(v("m"), f), "move")

    write_head("request_write", [], [], "request", [(f, moved(f)) for f in ["method", "target", "version"]], false())
    write_head(
        "response_write",
        ["head_only"],
        ["t_i1"],
        "response",
        [
            ("version", moved("version")),
            ("status_reason", k.call("status_line_of", e.fld(v("m"), "status"), e.fld(v("m"), "reason"))),
        ],
        either(v("head_only"), bodiless(e.fld(v("m"), "status"))),
    )
    coro(
        "body_write",
        ["c", "data", "len", "dl"],
        ["conn_mut", "t_pu8", "t_usize", "t_u64"],
        "t_void",
        # the spans written, in place (`ex.write_gather`: what the stream does not take at once is copied, so
        # nothing here is held past the call)
        let("sp", e.call(k.lof("values", "zero"), k.lo("t_chunk_spans"))),
        let("spp", e.call(k.lof("lib", "addr_of"), e.rec(p("value", v("sp")), p("to", k.lo("t_pspan"))))),
        k.if_(
            k.eq(st("wmode"), e.n(W_LENGTH)),
            k.if_(k.gt(wire(v("len")), st("wleft")), misuse()),
            k.set(st("wleft"), k.sub(st("wleft"), wire(v("len")))),
            k.set(k.at(v("spp"), usize(0)), span(v("data"), v("len"))),
            *gather_write(1),
            k.ret(),
        ),
        k.if_(k.ne(st("wmode"), e.n(W_CHUNKED)), misuse()),
        k.if_(k.eq(v("len"), e.n(0)), k.ret()),
        # one chunk, one write: the size line, the data, CRLF
        let("sz", e.mb.as_(e.rec(p("size", wire(v("len")))), k.lo("t_ChunkHead"))),
        let("head", codec_write("chunk", v("sz"))),
        k.set(k.at(v("spp"), usize(0)), span(bdata(v("head")), vlen(v("head")))),
        k.set(k.at(v("spp"), usize(1)), span(v("data"), v("len"))),
        k.set(k.at(v("spp"), usize(2)), span(k.cstr("s_crlf"), usize(CRLF_LEN))),
        *gather_write(CHUNK_SPANS),
    )
    coro(
        "body_end",
        ["c", "dl"],
        ["conn_mut", "t_u64"],
        "t_void",
        k.if_(k.eq(st("wmode"), e.n(W_LENGTH)), k.if_(k.ne(st("wleft"), e.n(0)), misuse())),
        k.if_(
            k.eq(st("wmode"), e.n(W_CHUNKED)),
            let("lc", io.text_buf("s_last_chunk")),
            *stream_write(v("lc"), usize(LAST_CHUNK_LEN)),
        ),
        k.set(st("wmode"), i32(W_NONE)),
    )
    coro(
        "shutdown",
        ["c", "dl"],
        ["conn_mut", "t_u64"],
        "t_void",
        let("r", io.await_op(timed(io.ex("shutdown", stream())))),
        k.if_(k.lt(v("r"), e.n(0)), throw("io", code=v("r"))),
    )
    coro(
        "connect",
        ["host", "port", "cap", "dl"],
        ["t_pu8", "t_i32", "t_usize", "t_u64"],
        "conn",
        let(
            "addrs",
            e.match_of(
                io.resolve(v("host"), v("port"), io.remaining(v("dl"))),
                "rs",
                None,
                p("addrs", e.call(e.fld(v("rs"), "move"), e.tup())),
                p("err", throw("io", code=k.numc(v("rs"), "t_i64"))),
            ),
        ),
        let("count", io.ex("addrs_len", v("addrs"))),
        let("last", k.numc(kon("e_ai_noname"), "t_i64")),
        loop_i(
            "addresses",
            v("count"),
            let("s", io.ex("tcp_new", e.tup())),
            let("st", io.tcp_connect(v("s"), v("addrs"), v("i"), io.remaining(v("dl")))),
            k.if_(
                k.eq(v("st"), e.n(0)),
                k.ret(k.call("conn_new", e.call(e.fld(v("s"), "move"), e.tup()), v("cap"))),
            ),
            k.set(v("last"), v("st")),
        ),
        throw("io", code=v("last")),
    )

    members = ["conn", "conn_ref", "conn_mut", "error", "graph", "codec"]
    members += ["ek_" + kind for kind in ERROR_KINDS]
    members += [f"{n}_{part}" for n in ["bytes", "headers"] for part in ["ref", "mut", "new"]]
    members += ["bytes", "headers", "request", "response"]
    members += ["t_" + n for n in proto.MODEL_TYPES]
    members += ["text_eq", "header_find", "header_value_is", "header_value_u64", "header_has_token", "text_u64"]
    members += ["bytes_of", "text", "header", "conn_new", "keep_alive", "body_done", "conn_stats", "t_stats"]
    members += COROUTINES + [name + "_frame_p" for name in COROUTINES]
    return x, members


def module(e):
    top = []
    _TG.imports(e, top, libs=("union", "option"))
    top.append(e.let("c", e.import_local("libc", "libc-2.42.atz")))
    top.append(e.let("box", e.import_local("box", box.FILES[box.BOX])))
    top.append(e.let("lt", e.import_local("lifetimes", "lifetimes.atz")))
    top.append(e.let("values", e.import_local("values", values.FILE)))
    top.append(e.let("tm", e.import_local("tm", themodel.FILE)))
    top.append(e.let("tml", e.import_local("tml", themodel_llvm.FILE)))
    top.append(e.let("ibl", e.import_local("ibl", inarybay_llvm.FILE)))
    top.append(e.let("uv", e.import_local("uv", "libuv-1.52.atz")))
    top.append(e.let("ex", e.import_local("executor", "executor-uv.atz")))
    top.append(e.let("ex_slice", e.import_local("slice", "slice-llvm.atz")))

    top.append(e.let("proto", e.import_local("proto", proto.FILE)))
    cf_lib_module(e, top, "http.lib", "lib", lib_body, "proto")
    return top
