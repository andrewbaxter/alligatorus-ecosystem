"""http.atz: low-level HTTP/1.1 connections for the llvm target on executor-uv.atz: coroutines (`llvm.coro_dep`:
awaited from an application's coroutines) reading and writing message heads through http-proto.atz's inarybay-llvm
codec and streaming bodies by the framing the heads declare, for a server (over connections `ex.accept` yields) and a
client (`connect`). Nothing here schedules: the application spawns its own tasks (`ex.task`) and awaits these.

The constant function `lib(setup)` makes the library (its types, dependencies and coroutines) over the protocol
`setup` (http-proto.atz's `setup(())`, re-exported here) and yields it as a record of constants: a module using it
makes it at its top level, `http.lib(http.setup(()))`. The protocol is the argument because a schema and its codec
are host values lowered into the code using them, never exported (postgres.atz does the same).

Types:
- `conn` is a connection: a record `{s, b, h}` of an owned executor stream, an owned read buffer (`ex.buf`, the
  capacity (usize) `conn_new` was given: a head longer than it is refused) and the framing state (a box-llvm.atz box of a
  record, owned: freed with the connection); dropping a connection closes its stream. `conn_new(stream, cap)` makes
  one over a connected or accepted stream; `conn_ref`/`conn_mut` are lifetimes.atz's borrows of it, what the
  coroutines take.
- `deadline` arguments (`dl`, u64) are absolute executor times (`ex.now()` in milliseconds): every wait on the peer
  inside a call ends there with `io {code: uv.e_timedout}`, whatever came before, so a request or a response has one
  deadline across its head and body.
- `request` is `{method, target, version, headers}` and `response` `{version, status: u16, reason, headers}` (llvm
  records, owned through their fields): the heads as the application reads and writes them. `bytes` is the owned
  byte vec text is (`bytes_ref`, `bytes_mut`; `bytes_new(())` an owned empty one), `headers` the owned vec of
  `t_Header` (`{name, value}`; `headers_ref`, `headers_mut`, `headers_new`), in order; a header element's fields
  are read in place (`hd.at(i).name`). The protocol's heads (http-proto.atz's `t_Request`, `t_Response`) hold their
  header lines with the end line; http.atz converts. `graph` and `codec` are the protocol's.
- `error` is a union (an llvm exception; every coroutine throws it, the dependencies never do): `io {code}` (an
  executor status, i64: `uv.e_timedout` past the deadline, `uv.e_eof` when the peer ends the stream inside a head
  or a body, `uv.e_ai_*` when a name does not resolve, `uv.e_connrefused`, ...), `malformed {offset}` (a head or
  chunk framing the codec refuses, a header name holding whitespace among them, or one it is short of bytes for
  once the head's terminator has arrived; `offset` where in the head, -1 for a framing header the library refuses:
  a `Content-Length` that is not a number, a `Transfer-Encoding` other than `chunked`, a chunk not followed by CRLF),
  `too_large {limit}` (a head longer than the connection's buffer, `limit` its capacity: usize) and `invalid {offset}` (a head the application
  built that the codec refuses to write: a header name or value with forbidden bytes, a status outside 100..999;
  `offset` the codec's, -1); `ek_<kind>` are the variants' constructors.

Coroutines (each takes `c: conn_mut` and a deadline):
- `read_request(c, dl)` -> `request`: the next request head; its body's framing is recorded for `body_read`
  (`Transfer-Encoding: chunked`, else `Content-Length: n` with n > 0, else no body) and whether the peer allows the
  connection to serve another request after it (`keep_alive`: HTTP/1.1 without `Connection: close`, or HTTP/1.0 with
  `Connection: keep-alive`). Bytes already buffered past the previous body (a pipelined request) are read first.
- `read_response(c, dl, head_only)` -> `response`: the next response head; `head_only` (i1) says the request was
  HEAD, so the response has no body whatever it declares, as a 1xx, 204 or 304 has none; else chunked,
  `Content-Length`, or (neither) a body running until the peer closes.
- `body_read(c, buf, at, dl)` -> usize: the next bytes of the current body copied into `buf` (an `ex.buf`) from
  `at` (usize) to its end: their count, 0 once the body is over (a chunked body's last chunk read and its trailers parsed and
  dropped), so a body is read in a loop until 0; a range past the buffer traps. A peer closing inside a declared body
  is `io {code: uv.e_eof}`; a body running until close ends at the close. Reading a head while a body is
  unfinished is a bug: it traps.
- `write_request(c, req, dl)` and `write_response(c, resp, head_only, dl)`: the head written (taken: its
  fields move into the codec's writer); the body framing for `body_write` is what the head's headers declare:
  `Transfer-Encoding: chunked` (each `body_write` one chunk, `body_end` the last), else `Content-Length: n` (the
  writes must add up to `n` before `body_end`: a longer write or a shorter total traps), else nothing (a
  `body_write` traps; `head_only` says so for a response to HEAD whatever its headers). A body running until close
  is not framed here: write it with `ex.write` on the stream and shut it down.
- `body_write(c, data, len, dl)`: `len` (usize) bytes at `data` of the body, copied out before the call returns (an empty
  chunked write sends nothing: the empty chunk ends a body). `body_end(c, dl)`: the body complete.
- `connect(host, port, cap, dl)` -> `conn`: `host` (a NUL-terminated name or address) resolved (`ex.resolve`), each
  address tried in order on a fresh TCP stream until one connects (the last failure's status is the `io` error when
  none does), the connection made with a buffer of `cap` (usize) bytes.
- `shutdown(c, dl)` -> i64: the write side shut (`ex.shutdown`), its status; what the peer still sends is the
  application's to read away (`ex.read` on `c.s`) before dropping the connection, if it wants the peer to see the
  response (closing with unread bytes resets the connection).
Dependencies: `keep_alive(c)` (conn_ref -> i1), `body_done(c)` (whether no body is left to read), `header_find(hd,
name)` (headers_ref, a NUL-terminated name -> the index (usize) of the first header with that name, ASCII
case-insensitive, or the header count `hd.len` when none has it), `header_value_is(hd, i, text)` (whether header
`i`'s value is `text`, case-insensitive; indices are usize),
`header_value_u64(hd, i)` (header `i`'s value as a decimal number, or -1), `text_eq(a, b)` (bytes_ref, a
NUL-terminated text -> i1, case-insensitive), `parse_u64(a)` (bytes_ref -> the decimal number, or -1), `text(s)` (a
NUL-terminated text -> a new `bytes`), `bytes_of(ptr, len)` (`len` (usize) bytes copied into a new `bytes`) and `header(name,
value)` (two NUL-terminated texts -> a new `t_Header`).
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
IMPORTS = ["lib", "box", "union", "lt", "tm", "tml", "ibl", "uv", "ex", "ex_slice", "c", "values"]

ERROR_KINDS = {
    "io": [("code", "t_i64")],
    "malformed": [("offset", "t_i64")],
    "too_large": [("limit", "t_usize")],
    "invalid": [("offset", "t_i64")],
}
# the framing state: what is buffered (positions in the read buffer), the body being read, the body being written
# (what is left of a declared body: a count on the wire, u64 as a `Content-Length` or a chunk size is)
HS = [
    ("start", "t_usize"),
    ("end", "t_usize"),
    ("rmode", "t_i32"),
    ("rstate", "t_i32"),
    ("rleft", "t_u64"),
    ("wmode", "t_i32"),
    ("wleft", "t_u64"),
    ("keep", "t_i32"),
]
# what a head's headers say of its body (`frame_request`, `frame_response`, `frame_write`): the mode (`R_*` reading,
# `W_*` writing), the length a `Content-Length` declares, whether the connection may serve another message (reading)
FRAMING = [("mode", "t_i32"), ("left", "t_u64"), ("keep", "t_i32")]
R_NONE, R_LENGTH, R_CHUNKED, R_UNTIL_CLOSE = 0, 1, 2, 3
S_HEAD, S_DATA, S_CRLF, S_TRAILERS = 0, 1, 2, 3
W_NONE, W_LENGTH, W_CHUNKED = 0, 1, 2
# the dependencies that fail (a framing header they refuse); the others are plain functions
THROWING = ["frame_request", "frame_response", "frame_write"]
# the error kinds of the codec's reader that mean the head is not all there yet
NEED_MORE = ["eof", "unterminated"]
TEXTS = [
    ("s_transfer_encoding", "transfer-encoding"),
    ("s_content_length", "content-length"),
    ("s_connection", "connection"),
    ("s_chunked", "chunked"),
    ("s_close", "close"),
    ("s_keep_alive", "keep-alive"),
    ("s_http11", "HTTP/1.1"),
    ("s_last_chunk", "0\r\n\r\n"),
]
LAST_CHUNK_LEN = 5
MAX_DECIMAL_DIGITS = 18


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
    # what `io.text_buf` reads
    x.append(let("ex_str_of", e.fld(e.call(e.fld(v("ex_slice"), "type"), v("t_u8")), "of")))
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
    for name in ["stream", "stream_ref", "buf", "buf_ref", "addrs", "addrs_ref"]:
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
    # the framing state (boxed: owned by the connection, freed with it), what a head's framing says, the connection
    for name, fields in [("t_hs", HS), ("t_framing", FRAMING)]:
        x.append(let(name, e.call(e.fld(v("lib"), "record"), e.rec(*[p(n, v(t_)) for n, t_ in fields]))))
    x.append(let("hs_box", e.call(e.fld(v("box"), "type"), v("t_hs"))))
    x.append(let("hs_t", e.fld(v("hs_box"), "type")))
    x.append(let("hs_new", e.fld(v("hs_box"), "new")))
    x.append(
        let("conn", e.call(e.fld(v("lib"), "record"), e.rec(p("s", v("stream")), p("b", v("buf")), p("h", v("hs_t")))))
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

    def throw(kind, **fields):
        return e.call(
            k.lof("lib", "throw"), e.call(k.lo("ek_" + kind), e.rec(*[p(n, val) for n, val in fields.items()]))
        )

    def trap():
        return e.call(k.lof("lib", "trap"), e.tup())

    def c(name, *args):
        return k.lib("c", name, *args)

    def kon(name):
        return k.lof("uv", name)

    def valued(label, *stmts):
        return e.mb.labeled(label, e.seq(*stmts[:-1], e.mb.return_to(label, stmts[-1])))

    def cs():
        return e.fld(v("c"), "s")

    def cb():
        return e.fld(v("c"), "b")

    def hs(name):
        """The place of the field `name` of the connection `c`'s framing state (in its box)."""
        return e.fld(e.call(e.fld(e.fld(v("c"), "h"), "get"), e.tup()), name)

    def bdata(b):
        """The bytes of the buffer `b` (an `ex.buf`: its vec's data)."""
        return k.cast(e.fld(b, "data"), "t_pu8")

    def blen(b):
        """The byte count of the buffer `b`, a usize."""
        return k.num(e.fld(b, "len"), "t_usize")

    def base():
        return bdata(cb())

    def unread():
        return k.sub(hs("end"), hs("start"))

    def remaining():
        """What is left of the deadline `dl` (0 past it: a wait then times out at once)."""
        now = io.ex("now", e.tup())
        return e.if_else(k.ge(now, v("dl")), u64(0), k.sub(v("dl"), now))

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

    def vdata(vec):
        return k.cast(e.fld(vec, "data"), "t_pv")

    def new_bytes(name):
        return let(name, e.call(k.lo("bytes_new"), e.tup()))

    def at(vec, i):
        return e.call(e.fld(vec, "at"), i)

    def push(vec, val):
        return e.call(e.fld(vec, "push"), val)

    def lower(x):
        """The byte `x` (u8) with an ASCII capital made small."""
        return e.if_else(
            e.mb.operator_and(k.ge(x, e.n(ord("A"))), k.le(x, e.n(ord("Z")))),
            k.add(x, k.num(32, "t_u8")),
            x,
        )

    def codec_read(prefix, src):
        return e.call(e.lower(e.fld(v("ibl"), "read")), e.tup(k.lo("codec"), e.s(prefix), src))

    def codec_write(prefix, value):
        """The message `prefix` written over `value` (an expression over a binding: the writer takes it): a new
        owned byte vec; the codec's refusal is `invalid`."""
        return e.mb.try_catch_finally(
            e.call(e.lower(e.fld(v("ibl"), "write")), e.tup(k.lo("codec"), e.s(prefix), value)),
            # a write error has no input position: -1
            ("__we", k.lo("err_t"), throw("invalid", offset=i64(-1))),
            None,
        )

    def write_out(buf, len_):
        """Statements: the first `len_` bytes of `buf` (an `ex.buf` binding) written to the connection's stream
        (copied), a failure thrown."""
        return [
            let("__ws", io.await_op(timed(io.ex("write", cs(), buf, usize(0), len_)))),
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

    def loop_i(label, limit, *stmts):
        """`i` from 0 (usize) while below `limit`, `stmts` each round."""
        return e.seq(
            let("i", usize(0)),
            k.loop(label, k.if_(k.ge(v("i"), limit), k.brk(label)), *stmts, k.set(v("i"), k.add(v("i"), e.n(1)))),
        )

    dep(
        "text_eq",
        ["a", "b"],
        ["bytes_ref", "t_pu8"],
        "t_i1",
        let("n", c("strlen", v("b"))),
        k.if_(k.ne(vlen(v("a")), v("n")), k.ret(false())),
        loop_i(
            "cmp",
            v("n"),
            k.if_(k.ne(lower(at(v("a"), v("i"))), lower(k.at(v("b"), v("i")))), k.ret(false())),
        ),
        k.ret(true()),
    )
    dep(
        "header_find",
        ["hd", "name"],
        ["headers_ref", "t_pu8"],
        "t_usize",
        loop_i(
            "find",
            e.fld(v("hd"), "len"),
            k.if_(k.call("text_eq", e.fld(at(v("hd"), v("i")), "name"), v("name")), k.ret(v("i"))),
        ),
        k.ret(e.fld(v("hd"), "len")),
    )
    dep(
        "parse_u64",
        ["a"],
        ["bytes_ref"],
        "t_i64",
        let("n", i64(0)),
        let("count", e.fld(v("a"), "len")),
        k.if_(e.mb.operator_or(k.eq(v("count"), e.n(0)), k.gt(v("count"), e.n(MAX_DECIMAL_DIGITS))), k.ret(i64(-1))),
        loop_i(
            "digits",
            v("count"),
            let("d", at(v("a"), v("i"))),
            k.if_(e.mb.operator_or(k.lt(v("d"), e.n(ord("0"))), k.gt(v("d"), e.n(ord("9")))), k.ret(i64(-1))),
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

    def crlf_at(i):
        return e.mb.operator_and(
            k.eq(k.at(v("ptr"), i), e.n(ord("\r"))), k.eq(k.at(v("ptr"), k.add(i, e.n(1))), e.n(ord("\n")))
        )

    # ends(ptr, len, double): whether the `len` bytes at `ptr` hold CRLF (CRLF CRLF when `double`)
    dep(
        "ends",
        ["ptr", "len", "double"],
        ["t_pu8", "t_usize", "t_i1"],
        "t_i1",
        let("need", e.if_else(v("double"), usize(4), usize(2))),
        let("i", usize(0)),
        k.loop(
            "scan",
            k.if_(k.gt(k.add(v("i"), v("need")), v("len")), k.ret(false())),
            k.if_(
                crlf_at(v("i")),
                k.if_(e.not_(v("double")), k.ret(true())),
                k.if_(crlf_at(k.add(v("i"), e.n(2))), k.ret(true())),
            ),
            k.set(v("i"), k.add(v("i"), e.n(1))),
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
        k.ret(k.call("parse_u64", e.fld(at(v("hd"), v("i")), "value"))),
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
        k.ret(
            e.mb.as_(
                e.rec(
                    p("s", v("s")),
                    p("b", io.ex("buf_new", v("cap"))),
                    p("h", e.call(k.lo("hs_new"), e.call(k.lof("values", "zero"), k.lo("t_hs")))),
                ),
                k.lo("conn"),
            )
        ),
    )
    dep("keep_alive", ["c"], ["conn_ref"], "t_i1", k.ret(k.ne(hs("keep"), e.n(0))))
    dep("body_done", ["c"], ["conn_ref"], "t_i1", k.ret(k.eq(hs("rmode"), e.n(R_NONE))))

    def framing(coded, length):
        """Statements over the headers `hd`: `coded()` when `Transfer-Encoding: chunked` (another coding is
        `malformed`), else `length(n)` for a `Content-Length` (not a number: `malformed`), else nothing."""
        return [
            let("te", k.call("header_find", v("hd"), k.cstr("s_transfer_encoding"))),
            k.if_else(
                k.lt(v("te"), e.fld(v("hd"), "len")),
                e.seq(
                    k.if_(
                        e.not_(k.call("header_value_is", v("hd"), v("te"), k.cstr("s_chunked"))),
                        throw("malformed", offset=i64(-1)),
                    ),
                    coded(),
                ),
                e.seq(
                    let("cl", k.call("header_find", v("hd"), k.cstr("s_content_length"))),
                    k.if_(
                        k.lt(v("cl"), e.fld(v("hd"), "len")),
                        let("n", k.call("header_value_u64", v("hd"), v("cl"))),
                        k.if_(k.lt(v("n"), e.n(0)), throw("malformed", offset=i64(-1))),
                        length(k.numc(v("n"), "t_u64")),
                    ),
                ),
            ),
        ]

    def connection_says(text):
        """Whether the `Connection` header (index `cn`, when present) says `text`."""
        return e.if_else(
            k.lt(v("cn"), e.fld(v("hd"), "len")), k.call("header_value_is", v("hd"), v("cn"), k.cstr(text)), false()
        )

    def framed():
        """The `t_framing` of the locals `mode`, `left` and `keep`, returned."""
        return k.ret(
            e.mb.as_(e.rec(p("mode", v("mode")), p("left", v("left")), p("keep", v("keep"))), k.lo("t_framing"))
        )

    def read_framing(none, body_default):
        """Statements: the body framing to read from the headers `hd` and the version, returned: no body when
        `none`, chunked, a length (0: none), else `body_default`; and whether the connection stays open."""
        return [
            let("mode", i32(body_default)),
            let("left", u64(0)),
            k.if_else(
                none,
                k.set(v("mode"), i32(R_NONE)),
                e.seq(
                    *framing(
                        lambda: k.set(v("mode"), i32(R_CHUNKED)),
                        lambda n: e.seq(
                            k.set(v("left"), n),
                            k.set(v("mode"), e.if_else(k.eq(n, e.n(0)), i32(R_NONE), i32(R_LENGTH))),
                        ),
                    )
                ),
            ),
            let("cn", k.call("header_find", v("hd"), k.cstr("s_connection"))),
            let(
                "keep",
                e.if_else(
                    k.call("text_eq", v("version"), k.cstr("s_http11")),
                    e.if_else(connection_says("s_close"), i32(0), i32(1)),
                    e.if_else(connection_says("s_keep_alive"), i32(1), i32(0)),
                ),
            ),
            framed(),
        ]

    dep(
        "frame_request",
        ["hd", "version"],
        ["headers_ref", "bytes_ref"],
        "t_framing",
        *read_framing(false(), R_NONE),
    )
    dep(
        "frame_response",
        ["hd", "version", "status", "head_only"],
        ["headers_ref", "bytes_ref", "t_u16", "t_i1"],
        "t_framing",
        *read_framing(
            e.mb.operator_or(
                v("head_only"),
                e.mb.operator_or(
                    k.lt(v("status"), e.n(200)),
                    e.mb.operator_or(k.eq(v("status"), e.n(204)), k.eq(v("status"), e.n(304))),
                ),
            ),
            R_UNTIL_CLOSE,
        ),
    )
    dep(
        "frame_write",
        ["hd", "none"],
        ["headers_ref", "t_i1"],
        "t_framing",
        let("mode", i32(W_NONE)),
        let("left", u64(0)),
        let("keep", i32(0)),
        k.if_(
            e.not_(v("none")),
            *framing(
                lambda: k.set(v("mode"), i32(W_CHUNKED)),
                lambda n: e.seq(k.set(v("left"), n), k.set(v("mode"), i32(W_LENGTH))),
            ),
        ),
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

    def fill():
        """In a coroutine taking `c` and `dl`, `h` bound: more bytes from the peer into the buffer (what is unread moved
        to its start when the end is reached): their count, 0 at the end of the stream; a full buffer holding one
        unfinished head is `too_large`. Inline code: the connection's borrow stays the caller's (handed to another
        coroutine's frame it would move)."""
        return valued(
            "__fill",
            let("__cap", blen(cb())),
            k.if_(k.eq(hs("start"), hs("end")), k.set(hs("start"), usize(0)), k.set(hs("end"), usize(0))),
            k.if_(
                k.eq(hs("end"), v("__cap")),
                k.if_(k.eq(hs("start"), e.n(0)), throw("too_large", limit=v("__cap"))),
                c("memmove", k.cast(base(), "t_pv"), k.cast(k.add(base(), hs("start")), "t_pv"), unread()),
                k.set(hs("end"), unread()),
                k.set(hs("start"), usize(0)),
            ),
            let("__got", io.read_within(cs(), cb(), hs("end"), k.sub(v("__cap"), hs("end")), remaining())),
            k.if_(k.eq(v("__got"), kon("e_eof")), e.mb.return_to("__fill", i64(0))),
            k.if_(k.lt(v("__got"), e.n(0)), throw("io", code=v("__got"))),
            k.set(hs("end"), k.add(hs("end"), io.count(v("__got")))),
            v("__got"),
        )

    def need_more():
        """Statement: the buffer filled from the peer; the stream ending first is `io {uv.e_eof}`."""
        return k.if_(k.eq(fill(), e.n(0)), throw("io", code=k.numc(kon("e_eof"), "t_i64")))

    def parse(label, prefix, *on_value):
        """A loop parsing the message `prefix` from the buffered bytes: `on_value` statements over `r` (`{value,
        pos}`) and the state `h` (bound before), which leave the loop; a head not all there yet (the codec short of
        bytes before the head's terminator, CRLF CRLF or a chunk line's CRLF, has arrived) is read further, one short
        of bytes with its terminator there is `malformed`."""
        return k.loop(
            label,
            let("n", unread()),
            new_bytes("src"),
            e.call(e.fld(v("src"), "zeroed"), v("n")),
            c("memcpy", vdata(v("src")), k.cast(k.add(base(), hs("start")), "t_pv"), v("n")),
            # the read alone is guarded (a guard has one exception type): a head not all there yet is read further
            let(
                "r",
                e.mb.try_catch_finally(
                    codec_read(prefix, v("src")),
                    (
                        "__pe",
                        k.lo("err_t"),
                        e.match_of(
                            e.fld(v("__pe"), "kind"),
                            "__kind",
                            throw("malformed", offset=k.numc(e.fld(v("__pe"), "offset"), "t_i64")),
                            *[
                                p(
                                    kind,
                                    e.seq(
                                        # short of bytes with the terminator there: the head itself is wrong
                                        k.if_(
                                            k.call(
                                                "ends",
                                                k.add(base(), hs("start")),
                                                v("n"),
                                                false() if prefix == "chunk" else true(),
                                            ),
                                            throw("malformed", offset=k.numc(e.fld(v("__pe"), "offset"), "t_i64")),
                                        ),
                                        need_more(),
                                        k.cont(label),
                                    ),
                                )
                                for kind in NEED_MORE
                            ],
                        ),
                    ),
                    None,
                ),
            ),
            *on_value,
        )

    def consumed():
        """Statement: the parsed head's bytes taken off the buffer (the codec's position, a usize)."""
        return k.set(hs("start"), k.add(hs("start"), e.fld(v("r"), "pos")))

    def no_body_pending():
        """Statements: a head read while a body is unfinished is a bug."""
        return [k.if_(k.ne(hs("rmode"), e.n(R_NONE)), trap())]

    def read_state(framing_call):
        """Statements: the framing of the head just read (`framing_call`, a `t_framing`) as the body to read."""
        return [
            let("fr", framing_call),
            k.set(hs("rmode"), e.fld(v("fr"), "mode")),
            k.set(hs("rleft"), e.fld(v("fr"), "left")),
            k.set(hs("rstate"), i32(S_HEAD)),
            k.set(hs("keep"), e.fld(v("fr"), "keep")),
        ]

    coro(
        "read_request",
        ["c", "dl"],
        ["conn_mut", "t_u64"],
        "request",
        *no_body_pending(),
        parse(
            "head",
            "request",
            consumed(),
            let("rv", e.fld(v("r"), "value")),
            let(
                "m",
                e.mb.as_(
                    e.rec(
                        *[p(f, e.call_m0(e.fld(v("rv"), f), "move")) for f in ["method", "target", "version"]],
                        p("headers", k.call("headers_of_lines", e.call_m0(e.fld(v("rv"), "headers"), "move"))),
                    ),
                    k.lo("request"),
                ),
            ),
            *read_state(k.call("frame_request", e.fld(v("m"), "headers"), e.fld(v("m"), "version"))),
            k.ret(v("m")),
        ),
    )
    coro(
        "read_response",
        ["c", "dl", "head_only"],
        ["conn_mut", "t_u64", "t_i1"],
        "response",
        *no_body_pending(),
        parse(
            "head",
            "response",
            consumed(),
            let("rv", e.fld(v("r"), "value")),
            let(
                "m",
                e.mb.as_(
                    e.rec(
                        p("version", e.call_m0(e.fld(v("rv"), "version"), "move")),
                        p("status", e.fld(v("rv"), "status")),
                        p("reason", e.call_m0(e.fld(v("rv"), "reason"), "move")),
                        p("headers", k.call("headers_of_lines", e.call_m0(e.fld(v("rv"), "headers"), "move"))),
                    ),
                    k.lo("response"),
                ),
            ),
            *read_state(
                k.call(
                    "frame_response",
                    e.fld(v("m"), "headers"),
                    e.fld(v("m"), "version"),
                    e.fld(v("m"), "status"),
                    v("head_only"),
                )
            ),
            k.ret(v("m")),
        ),
    )

    def copy_out(*limit):
        """Statements: the buffered bytes (what is there, at most `len`; at most `limit`, a wire count, when given)
        copied to the caller's `dst`, their count as `n` (usize), taken off the buffer."""
        return [
            let("n", min_(v("len"), unread())),
            # a limit below a usize count fits a usize
            *[k.if_(k.lt(lim, wire(v("n"))), k.set(v("n"), k.numc(lim, "t_usize"))) for lim in limit],
            c("memcpy", k.cast(v("dst"), "t_pv"), k.cast(k.add(base(), hs("start")), "t_pv"), v("n")),
            k.set(hs("start"), k.add(hs("start"), v("n"))),
        ]

    def in_state(mode, state=None):
        test = k.eq(hs("rmode"), e.n(mode))
        if state is not None:
            test = e.mb.operator_and(test, k.eq(hs("rstate"), e.n(state)))
        return test

    coro(
        "body_read",
        ["c", "buf", "at", "dl"],
        ["conn_mut", "buf_ref", "t_usize", "t_u64"],
        "t_usize",
        k.if_(k.gt(v("at"), blen(v("buf"))), trap()),
        let("len", k.sub(blen(v("buf")), v("at"))),
        let("dst", k.add(bdata(v("buf")), v("at"))),
        k.loop(
            "body",
            k.if_(in_state(R_NONE), k.ret(usize(0))),
            k.if_(k.eq(v("len"), e.n(0)), k.ret(usize(0))),
            # declared bytes: a length's, or a chunk's data
            k.if_(
                e.mb.operator_or(in_state(R_LENGTH), in_state(R_CHUNKED, S_DATA)),
                k.if_(k.eq(unread(), e.n(0)), need_more(), k.cont("body")),
                *copy_out(hs("rleft")),
                k.set(hs("rleft"), k.sub(hs("rleft"), wire(v("n")))),
                k.if_(
                    k.eq(hs("rleft"), e.n(0)),
                    k.if_else(in_state(R_LENGTH), k.set(hs("rmode"), i32(R_NONE)), k.set(hs("rstate"), i32(S_CRLF))),
                ),
                k.ret(v("n")),
            ),
            # the CRLF after a chunk's data
            k.if_(
                in_state(R_CHUNKED, S_CRLF),
                k.if_(k.lt(unread(), e.n(2)), need_more(), k.cont("body")),
                k.if_(
                    e.mb.operator_or(
                        k.ne(k.at(base(), hs("start")), e.n(ord("\r"))),
                        k.ne(k.at(base(), k.add(hs("start"), e.n(1))), e.n(ord("\n"))),
                    ),
                    throw("malformed", offset=i64(-1)),
                ),
                k.set(hs("start"), k.add(hs("start"), e.n(2))),
                k.set(hs("rstate"), i32(S_HEAD)),
                k.cont("body"),
            ),
            # a chunk's size line: 0 ends the chunks, the trailers follow
            k.if_(
                in_state(R_CHUNKED, S_HEAD),
                parse(
                    "chunk",
                    "chunk",
                    consumed(),
                    let("size", e.fld(e.fld(v("r"), "value"), "size")),
                    k.if_else(
                        k.eq(v("size"), e.n(0)),
                        k.set(hs("rstate"), i32(S_TRAILERS)),
                        e.seq(k.set(hs("rleft"), v("size")), k.set(hs("rstate"), i32(S_DATA))),
                    ),
                    k.brk("chunk"),
                ),
                k.cont("body"),
            ),
            k.if_(
                in_state(R_CHUNKED, S_TRAILERS),
                parse("trailers", "trailers", consumed(), k.set(hs("rmode"), i32(R_NONE)), k.brk("trailers")),
                k.cont("body"),
            ),
            # until the peer closes
            k.if_(
                k.eq(unread(), e.n(0)),
                k.if_(k.eq(fill(), e.n(0)), k.set(hs("rmode"), i32(R_NONE)), k.ret(usize(0))),
                k.cont("body"),
            ),
            *copy_out(),
            k.ret(v("n")),
        ),
    )

    def write_head(name, params, types, prefix, fields, none):
        """The coroutine writing a head of `prefix` over the parameter `m` (taken, `fields` its text fields, the
        status as it is): the body framing to write is the head's, none when `none`; the protocol's head holds the
        header lines. The framing becomes the connection's once the head is written."""
        coro(
            name,
            ["c", "m"] + params + ["dl"],
            ["conn_mut", prefix] + types + ["t_u64"],
            "t_void",
            let("fr", k.call("frame_write", e.fld(v("m"), "headers"), none)),
            let(
                "pm",
                e.mb.as_(
                    e.rec(
                        *[
                            p(f, e.fld(v("m"), f) if f == "status" else e.call_m0(e.fld(v("m"), f), "move"))
                            for f in fields
                        ],
                        p("headers", k.call("lines_of_headers", e.call_m0(e.fld(v("m"), "headers"), "move"))),
                    ),
                    k.lo("t_" + prefix.capitalize()),
                ),
            ),
            let("out", codec_write(prefix, v("pm"))),
            *write_out(v("out"), vlen(v("out"))),
            k.set(hs("wmode"), e.fld(v("fr"), "mode")),
            k.set(hs("wleft"), e.fld(v("fr"), "left")),
        )

    write_head("write_request", [], [], "request", ["method", "target", "version"], false())
    write_head("write_response", ["head_only"], ["t_i1"], "response", ["version", "status", "reason"], v("head_only"))
    coro(
        "body_write",
        ["c", "data", "len", "dl"],
        ["conn_mut", "t_pu8", "t_usize", "t_u64"],
        "t_void",
        k.if_(
            k.eq(hs("wmode"), e.n(W_LENGTH)),
            k.if_(k.gt(wire(v("len")), hs("wleft")), trap()),
            k.set(hs("wleft"), k.sub(hs("wleft"), wire(v("len")))),
            let("db", io.ex("buf_new", v("len"))),
            c("memcpy", vdata(v("db")), k.cast(v("data"), "t_pv"), v("len")),
            *write_out(v("db"), v("len")),
            k.ret(),
        ),
        k.if_(k.ne(hs("wmode"), e.n(W_CHUNKED)), trap()),
        k.if_(k.eq(v("len"), e.n(0)), k.ret()),
        # one chunk, one write: the size line, the data, CRLF
        let("sz", e.mb.as_(e.rec(p("size", wire(v("len")))), k.lo("t_ChunkHead"))),
        let("head", codec_write("chunk", v("sz"))),
        let("hn", vlen(v("head"))),
        let("total", k.add(k.add(v("hn"), v("len")), e.n(2))),
        let("out", io.ex("buf_new", v("total"))),
        let("op", bdata(v("out"))),
        c("memcpy", k.cast(v("op"), "t_pv"), vdata(v("head")), v("hn")),
        c("memcpy", k.cast(k.add(v("op"), v("hn")), "t_pv"), k.cast(v("data"), "t_pv"), v("len")),
        k.set(k.at(v("op"), k.sub(v("total"), e.n(2))), k.num(ord("\r"), "t_u8")),
        k.set(k.at(v("op"), k.sub(v("total"), e.n(1))), k.num(ord("\n"), "t_u8")),
        let("ws", io.await_op(timed(io.ex("write_own", cs(), e.call(e.fld(v("out"), "move"), e.tup()), v("total"))))),
        k.if_(k.lt(v("ws"), e.n(0)), throw("io", code=v("ws"))),
    )
    coro(
        "body_end",
        ["c", "dl"],
        ["conn_mut", "t_u64"],
        "t_void",
        k.if_(k.eq(hs("wmode"), e.n(W_LENGTH)), k.if_(k.ne(hs("wleft"), e.n(0)), trap())),
        k.if_(
            k.eq(hs("wmode"), e.n(W_CHUNKED)),
            let("lc", io.text_buf("s_last_chunk")),
            *write_out(v("lc"), usize(LAST_CHUNK_LEN)),
        ),
        k.set(hs("wmode"), i32(W_NONE)),
    )
    coro(
        "shutdown",
        ["c", "dl"],
        ["conn_mut", "t_u64"],
        "t_i64",
        k.ret(io.await_op(timed(io.ex("shutdown", cs())))),
    )
    coro(
        "connect",
        ["host", "port", "cap", "dl"],
        ["t_pu8", "t_i32", "t_usize", "t_u64"],
        "conn",
        let(
            "addrs",
            e.match_of(
                io.resolve(v("host"), v("port")),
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
            let("st", io.tcp_connect(v("s"), v("addrs"), v("i"), remaining())),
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
    members += ["text_eq", "header_find", "header_value_is", "header_value_u64", "parse_u64", "bytes_of", "text"]
    members += ["header", "conn_new", "keep_alive", "body_done"]
    members += [
        "read_request",
        "read_response",
        "body_read",
        "write_request",
        "write_response",
        "body_write",
        "body_end",
        "shutdown",
        "connect",
    ]
    return x, members


def module(e):
    top = []
    _TG.imports(e, top, libs=("union",))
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
