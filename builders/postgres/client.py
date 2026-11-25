"""postgres.atz: a blocking PostgreSQL client for the llvm target (Linux) over socket.atz, speaking the protocol
of postgres-proto.atz (inarybay-llvm.atz readers and writers over themodel-llvm.atz values): simple and
parameterized (extended protocol) queries over a Unix domain socket, trust or cleartext password authentication.
postgres-uv.atz (client_uv.py) is the same client as coroutines on executor-uv.atz, generated from this builder: the
protocol logic is written once here over an I/O layer (`Socket` here, `client_uv.Executor` there).

The constant function `client(setup)` makes the client (the types, the function dependencies) over the protocol
`setup` (postgres-proto.atz's `setup(())`, re-exported here) and yields it as a record of constants: a module using
the client makes it at its top level, `postgres.client(postgres.setup(()))`. The protocol is the function's argument
so that it is set up at the call: a constant function's body is evaluated at its definition as far as it does not
depend on its argument, and a schema and its codec are host values lowered into the code using them, never
exported (as inarybay-llvm.atz's are).

Types:
- `conn` is the connection: socket.atz's owned `socket` (dropping a connection closes its socket without a
  Terminate message; only `connect` makes one: the socket layer adopts the descriptor), `conn_ref` the borrow the
  functions take (an owned connection passes as one). The backend key data (process id, cancellation key) is read and
  dropped.
- `bytes` is socket.atz's byte slice: what text is passed as (`bytes_of` its constructing type). `buf` is the owned
  byte vec (themodel-llvm's `bytes` vecinfo) text and column values come back as and parameters are given as
  (`buf_new(())` an empty one, `buf_ref`/`buf_mut` its borrows; the vec's own `push`/`extend` fill it).
- `result` is `{fields, rows, tag}`, the last statement's row description, rows and tag: the `Field`s of its
  RowDescription (an owned vec; empty for a statement without rows), its `DataRow`s (an owned vec, each `columns` a
  vec of `Column`: `null` or `value` holding the column's bytes: text from `query`, binary from `query_params`), the
  tag of its CommandComplete (`INSERT 0 2`, `SELECT 1`; empty for an empty query, which has no CommandComplete).
  A `Field` is `{name, table_oid, column, type_oid, type_len, type_mod, format}` (`format` 0 text, 1 binary).
- The vecs are each `<name>` (the owned vec type) with `<name>_ref`, `<name>_mut` and `<name>_new` (an empty one):
  `fields`, `rows`, `error_fields`, `columns` (a vec of `Column`: `query_params`'s parameters, a row's columns) and
  `oids` (a vec of i32: `query_params`'s parameter types).
- `column_null(())` and `column_value(b)` make a `Column` (`b` an owned `buf`, moved into it): a parameter.
- The model's types are `t_<Type>` and the union variants `v_<Union>_<variant>` (postgres-proto.atz), `graph` its
  themodel-llvm graph (for `make`), `codec` its inarybay-llvm codec.

Functions (each throws `error`):
- `connect((path, user, database, password))` -> owned `conn`: connects to the socket file `path` (bytes, as
  `socket.unix_connect` takes it), sends the startup message and runs authentication: `ok` needs nothing, a
  cleartext request sends `password`; md5 and every other method fail with `auth`. Parameter statuses, the backend
  key data and notices are read and dropped; the first ReadyForQuery completes the connection.
- `query((c, sql))` -> `result`: the simple query protocol over `sql` (bytes): every statement in it runs, and the
  messages are read until ReadyForQuery; each statement's CommandComplete (or EmptyQueryResponse) ends its result
  set, and the next statement's first message (RowDescription, DataRow, CommandComplete) starts a fresh one, so
  `result` is the last statement's. Parameter statuses and notices are dropped. A server error (ErrorResponse) is
  read to its ReadyForQuery first, so the connection stays usable, then thrown as `server`; the statements after
  the failing one do not run (the server skips them).
- `query_params((c, sql, types, params))` -> `result`: one statement `sql` (bytes; `$1`, `$2`, ... its parameters)
  through the extended query protocol, the unnamed statement and portal, in one write: Parse (with `types`, an
  `oids_ref`: the parameter type oids in order, 0 leaving one to the server; fewer than the parameters leave the
  rest to it), Bind (`params`, a `columns_ref`: each parameter `null` or `value` of its bytes in the BINARY format
  of its type: big endian integers and floats, a bool one byte, text its UTF-8 bytes, bytea its bytes, ...; every
  result column requested in binary), Describe (the portal: its RowDescription, or NoData for a statement without
  rows), Execute (every row) and Sync; the messages are read until ReadyForQuery. Both vecs are borrowed for the call
  (the caller keeps them; they are written from in place, not copied). The result is `query`'s, its column values
  binary and its fields' `format` 1. A server error (at Parse, Bind: a parameter its type's receive function
  refuses, or Execute) is read to its ReadyForQuery (the server skips the rest up to Sync), so the connection stays
  usable, then thrown as `server`. More than 32767 types or parameters (the counts are Int16) is the codec's
  refusal, a `protocol` error, as is a body too long for the length field; nothing is sent then.
- `close(c)`: sends Terminate over the owned connection `c` (taken) and drops it.

`error` is a union (an llvm exception, `llvm.fn_throws`):
- `io {code}`: a socket failure, `code` as socket.atz throws it (errno, a resolver code, 0 at the end of the stream);
- `protocol {type}`: a message the client cannot handle (an unexpected type byte, or a body its reader rejects),
  `type` its type byte;
- `auth {code}`: an authentication method this client does not do (`code` the Authentication code: 5 md5, 10 SASL,
  ...);
- `server {fields}`: an ErrorResponse: `fields` is the owned vec of its `ErrorField`s, each `field {code, value}`
  (severity 'S', SQLSTATE 'C', message 'M', ...) and the `end`; the error owns it, so it drops with the error
  wherever that goes (caught and dropped, or unwinding).

Received messages are dispatched by name over postgres-proto.atz's `BACKEND` table (name -> type byte); a message
with a length under the header's own 4 bytes is a `protocol` error, as is sending a body too long for the Int32
length field (lengths are `usize`, converted at the length field). Frontend messages are framed into one byte vec
and written at once.

Not done by this client: SCRAM-SHA-256 and md5 authentication (both throw `auth`), TCP and TLS connections (Unix
domain sockets only), named prepared statements and portals (every `query_params` parses its statement again), row
limits and PortalSuspended, text-format parameters or results in `query_params`, binary encoding or decoding of
values (the caller's: the bytes go as they are), cancel requests (the backend key data is dropped), COPY, and
asynchronous notifications (a NotificationResponse is a `protocol` error).
"""

from ..eco_mb import p
from ..model import inarybay_llvm, themodel, themodel_llvm
from ..net import socket
from ..target_mb import TargetLlvm, cf_lib_module, const_arg, lib_func_dep
from . import proto

FILE = "postgres.atz"

_TG = TargetLlvm()
# the module-level imports the constant function's body lowers in (besides the I/O layer's)
IMPORTS = ["lib", "heap", "slice", "vec", "option", "union", "tm", "tml", "ibl"]

MODEL_TYPES = [
    "Header",
    "StartupLen",
    "Startup",
    "Password",
    "Query",
    "ParameterStatus",
    "CommandComplete",
    "BackendKeyData",
    "ReadyForQuery",
    "Authentication",
    "Md5Password",
    "AuthenticationOther",
    "RowDescription",
    "Field",
    "DataRow",
    "Column",
    "ErrorResponse",
    "ErrorField",
    "ErrorFieldValue",
    "Parse",
    "Bind",
    "Describe",
    "Execute",
]
VARIANTS = [
    ("Authentication", "ok"),
    ("Authentication", "cleartext_password"),
    ("Authentication", "md5_password"),
    ("Authentication", "other"),
    ("Column", "null"),
    ("Column", "value"),
    ("ErrorField", "end"),
    ("ErrorField", "field"),
]
# `t_io` is the I/O layer's failure code type
ERROR_KINDS = {
    "io": [("code", "t_io")],
    "protocol": [("type", "t_u8")],
    "auth": [("code", "t_i32")],
    "server": [("fields", "error_fields")],
}
# the vecs (`<name>` the owned vec type, `<name>_ref`/`_mut`/`_new` its parts): the graph's bytes, then the protocol's
# lists (postgres-proto.atz's `lists`)
VECS = ["buf", *proto.LISTS]
# the members every build yields (the I/O layer adds its own)
MEMBERS = ["conn", "conn_ref", "result", "error", "graph", "codec", "column_null", "column_value"]
MEMBERS += [f"{n}_{part}" for n in VECS for part in ["ref", "mut", "new"]] + VECS
MEMBERS += ["t_" + n for n in MODEL_TYPES] + [f"v_{u}_{v}" for u, v in VARIANTS]
MEMBERS += ["connect", "query", "query_params", "close"]


def _lo(e, name):
    return e.lower(e.v(name))


def _ibl(e, name):
    return e.lower(e.fld(e.v("ibl"), name))


def _throw(e, value):
    return e.call(e.lower(e.fld(e.v("lib"), "throw")), value)


def _i32(e, n):
    return e.mb.as_(e.n(n), _lo(e, "t_i32"))


def _usize(e, n):
    return e.mb.as_(e.n(n), _lo(e, "t_usize"))


def _u8(e, n):
    return e.mb.as_(e.n(n), _lo(e, "t_u8"))


def _i1(e, b):
    return e.mb.as_(e.b(b), _lo(e, "t_i1"))


def _err(e, kind, **fields):
    """A thrown `error` of `kind` with its payload fields."""
    return _throw(e, e.call(_lo(e, "ek_" + kind), e.rec(*[p(k, v) for k, v in fields.items()])))


def _wire_len(e, name, n, type_byte):
    """Statements binding `name` to the message length field (the protocol's Int32) of a body of `n` bytes (a
    `usize`) and the field's own 4: the one conversion of a length to the wire's Int32, a body too long for it (past
    2147483643 bytes) a `protocol` error over the message's type byte."""
    return [
        e.if_only(e.mb.operator_gt(n, e.n(2147483643)), _err(e, "protocol", type=type_byte)),
        e.let(name, e.call(e.fld(e.mb.operator_add(n, e.n(4)), "wrap"), _lo(e, "t_i32"))),
    ]


def _body_len(e, n):
    """The body length (a `usize`) of a received message's length field less its own 4 bytes, `n` (an `i32`, not
    negative: checked before): the one conversion of the wire's Int32 to a length, lossless there."""
    return e.call(e.fld(n, "wrap"), _lo(e, "t_usize"))


def _read(e, prefix, src, type_byte):
    """The body `src` (an owned byte vec binding) read as the message `prefix`: its value; a reader's failure is a
    `protocol` error over the message's type byte."""
    return e.mb.try_catch_finally(
        e.fld(
            e.call(_ibl(e, "read"), e.tup(_lo(e, "codec"), e.s(prefix), e.call(e.fld(src, "slice"), e.tup()))), "value"
        ),
        ("__pe", _lo(e, "err_t"), _err(e, "protocol", type=type_byte)),
        None,
    )


def _write(e, prefix, value, type_byte):
    """The message `prefix` written over `value` (a binding made before: the writer lends it, and an owned
    temporary's cleanup would stand between the writer's exception and the catch): a new owned byte vec; a writer's
    failure is a `protocol` error over the message's type byte (0 for the startup message)."""
    return e.mb.try_catch_finally(
        e.call(_ibl(e, "write"), e.tup(_lo(e, "codec"), e.s(prefix), value)),
        ("__pe", _lo(e, "err_t"), _err(e, "protocol", type=type_byte)),
        None,
    )


def _call(e, name, *args):
    return e.call(_lo(e, name), args[0] if len(args) == 1 else e.tup(*args))


def _slice(e, v):
    """The vec `v` (an expression) as a byte slice (the vec's slice)."""
    return e.call(e.fld(v, "slice"), e.tup())


def _new_buf(e, name):
    return e.let(name, e.call(_lo(e, "buf_new"), e.tup()))


def _move(e, v):
    return e.call_m0(v, "move")


def _extend(e, dst, src):
    """Statement: the bytes of the byte vec `src` pushed onto the byte vec `dst`."""
    return e.call(e.fld(dst, "extend"), _slice(e, src))


def _new_fields(e):
    return e.call(_lo(e, "fields_new"), e.tup())


def _new_rows(e):
    return e.call(_lo(e, "rows_new"), e.tup())


def _next_statement(e):
    """In a result loop: if the previous statement's result set is `done`, the message starting this one replaces
    `fields` and `rows` with fresh vecs (the old ones dropped by the set) and clears `done`."""
    return e.if_only(
        e.v("done"),
        e.seq(
            e.mb.set(e.v("fields"), _new_fields(e)),
            e.mb.set(e.v("rows"), _new_rows(e)),
            e.mb.set(e.v("done"), _i1(e, False)),
        ),
    )


def _is(e, t, name):
    """Whether the type byte binding `t` is the backend message `name`'s (proto.BACKEND)."""
    return e.eq(e.v(t), _u8(e, proto.BACKEND[name]))


def _frontend(e, name):
    """The type byte of the frontend message `name` (proto.FRONTEND)."""
    return _u8(e, proto.FRONTEND[name])


class Socket:
    """The blocking I/O layer (postgres.atz): socket.atz's calls, the connection its owned socket. A failure code is
    the socket layer's `i32`."""

    FILE = FILE
    LABEL = "postgres.client"
    IMPORTS = ["sk"]
    MEMBERS = ["bytes", "bytes_of"]
    # the parameters `connect` takes before the texts, passed on to `open` ((name, type binding) pairs)
    CONNECT_PARAMS = []

    def __init__(self, e):
        self.e = e

    def imports(self, top):
        e = self.e
        top.append(e.let("sk", e.import_local("socket", socket.FILE)))

    def types(self, x):
        """Binds `conn` (the owned connection), `conn_ref` (what the functions take), `conn_arg` (the connection
        parameter type of the functions doing I/O), `text` (a text parameter: a byte slice), `span` (the byte slice
        `buf_of` copies) and `t_io`."""
        e = self.e
        for name in ["bytes", "bytes_of", "socket", "socket_ref"]:
            x.append(e.let(name, e.fld(e.v("sk"), name)))
        for name, of in [("conn", "socket"), ("conn_ref", "socket_ref"), ("conn_arg", "socket_ref")]:
            x.append(e.let(name, e.v(of)))
        for name in ["text", "span"]:
            x.append(e.let(name, e.v("bytes")))
        x.append(e.let("t_io", e.v("t_i32")))

    def dep(self, x, name, params, fn_t, body, io):
        lib_func_dep(self.e, x, "lib", name, params, fn_t, body)

    def call(self, name, *args):
        return _call(self.e, name, *args)

    def text_span(self, text):
        return text

    def _io(self, expr):
        """`expr`, a socket failure (an `i32`) rethrown as `io`."""
        e = self.e
        return e.mb.try_catch_finally(expr, ("__io", _lo(e, "t_i32"), _err(e, "io", code=e.v("__io"))), None)

    def _sk(self, name, *args):
        e = self.e
        return e.call(e.lower(e.fld(e.v("sk"), name)), e.tup(*args))

    def write(self, s, out):
        """Statement: the byte vec `out` written whole to the connection `s`."""
        return self._io(self._sk("write_all", s, _slice(self.e, out)))

    def read_into(self, s, dst, n):
        """Statement: the next `n` (a usize) bytes from the connection `s` into the fresh empty byte vec `dst`."""
        e = self.e
        return e.seq(e.call(e.fld(dst, "zeroed"), n), self._io(self._sk("read_exact", s, dst, _usize(e, 0), n)))

    def fns(self, fn):
        """The layer's own functions: `open(path)`, the connected socket."""
        e = self.e
        fn(
            "open",
            True,
            ["path"],
            ["text"],
            "conn",
            e.ret(
                e.mb.labeled(
                    "__open",
                    self._io(e.mb.return_to("__open", e.call(e.lower(e.fld(e.v("sk"), "unix_connect")), e.v("path")))),
                )
            ),
        )


def _results(e, io, arms):
    """Statements reading a query's messages up to ReadyForQuery (with the dispatch `arms` besides the result's:
    (backend message name, statements)) and returning the last statement's `result`."""
    return [
        e.let("fields", _new_fields(e)),
        e.let("rows", _new_rows(e)),
        _new_buf(e, "tag"),
        # `done`: a statement's result set is complete (CommandComplete or EmptyQueryResponse); the next statement's
        # messages start over, so `result` is the last statement's
        e.let("done", _i1(e, False)),
        _message_loop(
            e,
            io,
            "__rx",
            [
                *arms,
                (
                    "row_description",
                    [
                        _next_statement(e),
                        e.let("rd", _read(e, "row_description", e.fld(e.v("m"), "body"), e.v("t"))),
                        e.mb.set(e.v("fields"), _move(e, e.fld(e.v("rd"), "fields"))),
                    ],
                ),
                (
                    "data_row",
                    [
                        _next_statement(e),
                        e.call(e.fld(e.v("rows"), "push"), _read(e, "data_row", e.fld(e.v("m"), "body"), e.v("t"))),
                    ],
                ),
                (
                    "command_complete",
                    [
                        _next_statement(e),
                        e.let("cc", _read(e, "command_complete", e.fld(e.v("m"), "body"), e.v("t"))),
                        e.mb.set(e.v("tag"), _move(e, e.fld(e.v("cc"), "tag"))),
                        e.mb.set(e.v("done"), _i1(e, True)),
                    ],
                ),
                ("empty_query_response", [_next_statement(e), e.mb.set(e.v("done"), _i1(e, True))]),
                ("parameter_status", [e.seq()]),
                ("notice_response", [e.seq()]),
                (
                    "error_response",
                    [
                        e.let("ef", _call(e, "server_error", e.fld(e.v("m"), "body"), e.v("t"))),
                        io.call("drain", e.v("s")),
                        _err(e, "server", fields=e.v("ef")),
                    ],
                ),
                ("ready_for_query", [e.mb.return_label("__rx")]),
            ],
            _err(e, "protocol", type=e.v("t")),
        ),
        e.ret(
            e.mb.as_(
                e.rec(p("fields", e.v("fields")), p("rows", e.v("rows")), p("tag", e.v("tag"))),
                _lo(e, "result"),
            )
        ),
    ]


def _message_loop(e, io, label, arms, otherwise):
    """A loop receiving messages into `m` (`{type, body}`), its type byte as `t`, dispatching on it: `arms` is
    (backend message name, statements) pairs, `otherwise` the statements for any other type."""
    dispatch = otherwise
    for name, stmts in reversed(arms):
        dispatch = e.if_else(_is(e, "t", name), e.seq(*stmts), dispatch)
    return e.mb.labeled(
        label,
        e.foreach(
            e.lower(e.fld(e.v("lib"), "loop")),
            "_",
            e.seq(e.let("m", io.call("recv", e.v("s"))), e.let("t", e.fld(e.v("m"), "type")), dispatch),
        ),
    )


def _send(e, io, *frames):
    """Statements: the frontend messages `frames` ((name, body: a byte vec binding)) framed into one byte vec and
    written to the connection `s` at once."""
    return [
        _new_buf(e, "__out"),
        *[_call(e, "frame", e.v("__out"), _frontend(e, name), body) for name, body in frames],
        io.call("flush", e.v("s"), _move(e, e.v("__out"))),
    ]


def _empty(e):
    """A new empty byte vec (an empty name)."""
    return e.call(_lo(e, "buf_new"), e.tup())


def _text(e, io, name):
    """The text parameter `name` copied into a new owned byte vec."""
    return _call(e, "buf_of", io.text_span(e.v(name)))


def _fns(e, io):
    """(name, does I/O, parameter names, parameter type bindings, result type binding, body) of the function
    dependencies; those doing I/O are the layer's (coroutines on the executor)."""
    fns = []

    def fn(name, does_io, params, types, ret, *stmts):
        fns.append((name, does_io, params, types, ret, e.seq(*stmts)))

    # buf_of(sl): the bytes of the slice `sl` as a new owned vec
    fn(
        "buf_of",
        False,
        ["sl"],
        ["span"],
        "buf",
        _new_buf(e, "v"),
        e.call(e.fld(e.v("v"), "extend"), e.v("sl")),
        e.ret(_move(e, e.v("v"))),
    )
    # frame(out, type, body): the header (the type byte and the length counting itself and the body), then the body,
    # pushed onto `out`
    fn(
        "frame",
        False,
        ["out", "type", "body"],
        ["buf_mut", "t_u8", "buf_ref"],
        "t_void",
        *_wire_len(e, "wl", e.fld(e.v("body"), "len"), e.v("type")),
        e.let("hv", e.mb.as_(e.rec(p("type", e.v("type")), p("len", e.v("wl"))), _lo(e, "t_Header"))),
        e.let("hdr", _write(e, "header", e.v("hv"), e.v("type"))),
        _extend(e, e.v("out"), e.v("hdr")),
        _extend(e, e.v("out"), e.v("body")),
    )
    io.fns(fn)
    # flush(s, out): the owned byte vec `out` written to the connection
    fn("flush", True, ["s", "out"], ["conn_arg", "buf"], "t_void", io.write(e.v("s"), e.v("out")))
    # send_startup(s, user, database): the startup message, its length prefix without a type byte
    fn(
        "send_startup",
        True,
        ["s", "user", "database"],
        ["conn_arg", "text", "text"],
        "t_void",
        e.let(
            "sv",
            e.mb.as_(
                e.rec(p("user", _text(e, io, "user")), p("database", _text(e, io, "database"))),
                _lo(e, "t_Startup"),
            ),
        ),
        e.let("body", _write(e, "startup", e.v("sv"), _u8(e, 0))),
        *_wire_len(e, "wl", e.fld(e.v("body"), "len"), _u8(e, 0)),
        e.let("lv", e.mb.as_(e.rec(p("len", e.v("wl"))), _lo(e, "t_StartupLen"))),
        e.let("hdr", _write(e, "startup_len", e.v("lv"), _u8(e, 0))),
        _extend(e, e.v("hdr"), e.v("body")),
        io.call("flush", e.v("s"), _move(e, e.v("hdr"))),
    )
    # recv(s): the next message: its type byte and its body (the bytes after the header); a length under the
    # header's own 4 is a protocol error, exactly 4 an empty body
    fn(
        "recv",
        True,
        ["s"],
        ["conn_arg"],
        "message",
        _new_buf(e, "hb"),
        io.read_into(e.v("s"), e.v("hb"), _usize(e, 5)),
        e.let("h", _read(e, "header", e.v("hb"), _u8(e, 0))),
        e.let("n", e.mb.operator_sub(e.fld(e.v("h"), "len"), _i32(e, 4))),
        e.if_only(
            e.mb.operator_lt(e.v("n"), _i32(e, 0)),
            _err(e, "protocol", type=e.fld(e.v("h"), "type")),
        ),
        _new_buf(e, "body"),
        e.let("bn", _body_len(e, e.v("n"))),
        e.if_only(e.mb.operator_gt(e.v("bn"), e.n(0)), io.read_into(e.v("s"), e.v("body"), e.v("bn"))),
        e.ret(e.mb.as_(e.rec(p("type", e.fld(e.v("h"), "type")), p("body", e.v("body"))), _lo(e, "message"))),
    )
    # server_error(body): the fields of an ErrorResponse body (owned: they leave with the exception)
    fn(
        "server_error",
        False,
        ["body", "type"],
        ["buf_ref", "t_u8"],
        "error_fields",
        e.let("r", _read(e, "fields", e.v("body"), e.v("type"))),
        e.ret(_move(e, e.fld(e.v("r"), "fields"))),
    )
    # drain(s): the messages up to the next ReadyForQuery, dropped (after an ErrorResponse)
    fn(
        "drain",
        True,
        ["s"],
        ["conn_arg"],
        "t_void",
        _message_loop(e, io, "__dr", [("ready_for_query", [e.mb.return_label("__dr")])], e.seq()),
    )
    # connect
    fn(
        "connect",
        True,
        [*[n for n, _ in io.CONNECT_PARAMS], "path", "user", "database", "password"],
        [*[t for _, t in io.CONNECT_PARAMS], "text", "text", "text", "text"],
        "conn",
        e.let("s", io.call("open", *[e.v(n) for n, _ in io.CONNECT_PARAMS], e.v("path"))),
        io.call("send_startup", e.v("s"), e.v("user"), e.v("database")),
        _message_loop(
            e,
            io,
            "__rx",
            [
                (
                    "authentication",
                    [
                        e.let("a", _read(e, "authentication", e.fld(e.v("m"), "body"), e.v("t"))),
                        e.match_of(
                            e.v("a"),
                            "__p",
                            None,
                            ("ok", e.seq()),
                            (
                                "cleartext_password",
                                e.seq(
                                    e.let(
                                        "pv",
                                        e.mb.as_(e.rec(p("password", _text(e, io, "password"))), _lo(e, "t_Password")),
                                    ),
                                    e.let("pw", _write(e, "password", e.v("pv"), _frontend(e, "password"))),
                                    *_send(e, io, ("password", e.v("pw"))),
                                ),
                            ),
                            ("md5_password", _err(e, "auth", code=_i32(e, proto.AUTH_MD5))),
                            ("other", _err(e, "auth", code=e.fld(e.v("__p"), "code"))),
                        ),
                    ],
                ),
                ("parameter_status", [e.seq()]),
                ("notice_response", [e.seq()]),
                ("backend_key_data", [e.seq()]),
                (
                    "error_response",
                    [_err(e, "server", fields=_call(e, "server_error", e.fld(e.v("m"), "body"), e.v("t")))],
                ),
                ("ready_for_query", [e.mb.return_label("__rx")]),
            ],
            _err(e, "protocol", type=e.v("t")),
        ),
        e.ret(e.v("s")),
    )
    # query: the simple query protocol
    fn(
        "query",
        True,
        ["s", "sql"],
        ["conn_arg", "text"],
        "result",
        e.let("qv", e.mb.as_(e.rec(p("query", _text(e, io, "sql"))), _lo(e, "t_Query"))),
        e.let("qw", _write(e, "query", e.v("qv"), _frontend(e, "query"))),
        *_send(e, io, ("query", e.v("qw"))),
        *_results(e, io, []),
    )
    # query_params: the extended query protocol, the unnamed statement and portal, binary parameters and results
    fn(
        "query_params",
        True,
        ["s", "sql", "types", "params"],
        ["conn_arg", "text", "oids_ref", "columns_ref"],
        "result",
        e.let("pv", e.mb.as_(e.rec(p("name", _empty(e)), p("query", _text(e, io, "sql"))), _lo(e, "t_Parse"))),
        e.let("pw", _write(e, "parse", e.v("pv"), _frontend(e, "parse"))),
        e.let("ptw", _write(e, "parse_types", e.v("types"), _frontend(e, "parse"))),
        _extend(e, e.v("pw"), e.v("ptw")),
        e.let("bv", e.mb.as_(e.rec(p("portal", _empty(e)), p("statement", _empty(e))), _lo(e, "t_Bind"))),
        e.let("bw", _write(e, "bind", e.v("bv"), _frontend(e, "bind"))),
        e.let("bpw", _write(e, "bind_params", e.v("params"), _frontend(e, "bind"))),
        _extend(e, e.v("bw"), e.v("bpw")),
        e.let(
            "dv",
            e.mb.as_(e.rec(p("kind", _u8(e, proto.DESCRIBE_PORTAL)), p("name", _empty(e))), _lo(e, "t_Describe")),
        ),
        e.let("dw", _write(e, "describe", e.v("dv"), _frontend(e, "describe"))),
        e.let("xv", e.mb.as_(e.rec(p("portal", _empty(e)), p("max_rows", _i32(e, 0))), _lo(e, "t_Execute"))),
        e.let("xw", _write(e, "execute", e.v("xv"), _frontend(e, "execute"))),
        _new_buf(e, "sync"),
        *_send(
            e,
            io,
            ("parse", e.v("pw")),
            ("bind", e.v("bw")),
            ("describe", e.v("dw")),
            ("execute", e.v("xw")),
            ("sync", e.v("sync")),
        ),
        *_results(e, io, [(name, [e.seq()]) for name in ["parse_complete", "bind_complete", "no_data"]]),
    )
    # close
    fn(
        "close",
        True,
        ["s"],
        ["conn"],
        "t_void",
        _new_buf(e, "empty"),
        *_send(e, io, ("terminate", e.v("empty"))),
    )
    return fns


def module(e, io_layer=Socket):
    top = []
    io = io_layer(e)
    _TG.imports(e, top, heap=True, libs=("slice", "vec", "option", "union"))
    io.imports(top)
    top.append(e.let("tm", e.import_local("tm", themodel.FILE)))
    top.append(e.let("tml", e.import_local("tml", themodel_llvm.FILE)))
    top.append(e.let("ibl", e.import_local("ibl", inarybay_llvm.FILE)))
    top.append(e.let("proto", e.import_local("proto", proto.FILE)))
    cf_lib_module(e, top, io.LABEL, "client", lambda e_: client_body(e_, io), "proto")
    return top


def client_body(e, io):
    """The statements of `client`'s body over the I/O layer `io` (the imports lowered in, the protocol set up, the
    types, the error, the functions) and the names of the record it yields."""
    x = [e.let(n, e.lower(e.v(n))) for n in IMPORTS + io.IMPORTS]
    # the protocol setup: its graph, codec, vecinfos, types and variant handles as host values
    obj = lambda *path: ("obj", e.lower(e.fld(e.v(path[0]), *path[1:], "type")))  # noqa: E731
    spec = [
        ("graph", obj("tml", "graph")),
        ("codec", obj("ibl", "codec")),
        ("lists", ("map", obj("tml", "vecinfo"))),
        ("types", ("map", "type")),
        ("variants", ("map", obj("tm", "variant"))),
    ]
    x += const_arg(e, io.LABEL, e.fld(e.v("arg"), "argument"), ("rec", spec), "k", "setup")
    k = e.v("k")
    for name in ["i1", "u8", "i32", "i64", "usize", "void"]:
        x.append(e.let("t_" + name, e.fld(e.v("lib"), name)))
    x.append(e.let("err_t", e.fld(e.v("ibl"), "error", "type")))
    x.append(e.let("graph", e.fld(k, "graph")))
    x.append(e.let("codec", e.fld(k, "codec")))
    for name in MODEL_TYPES:
        x.append(e.let("t_" + name, e.call_m(e.fld(k, "types"), "get", e.s(name))))
    for union, variant in VARIANTS:
        x.append(e.let(f"v_{union}_{variant}", e.call_m(e.fld(k, "variants"), "get", e.s(f"{union}_{variant}"))))
    for name in ["null", "value"]:
        x.append(e.let("column_" + name, e.call_m(e.v("graph"), "ctor", e.v("v_Column_" + name))))
    # the vecs: bytes (text and column values), then the protocol's lists
    infos = [("buf", e.call_m0(e.v("graph"), "bytes"))]
    infos += [(name, e.call_m(e.fld(k, "lists"), "get", e.s(name))) for name in proto.LISTS]
    for name, info in infos:
        x.append(e.let(name + "_r", info))
        for part in ["type", "ref", "mut", "new"]:
            x.append(e.let(f"{name}_{part}", e.call_m0(e.v(name + "_r"), part)))
        x.append(e.let(name, e.v(name + "_type")))
    io.types(x)
    # the error
    x.append(e.let("ek_d", e.call(e.fld(e.v("union"), "declare"), e.tup(*[e.s(k_) for k_ in ERROR_KINDS]))))
    payloads = []
    for kind, fields in ERROR_KINDS.items():
        x.append(e.let("ekp_" + kind, e.call(e.fld(e.v("lib"), "record"), e.rec(*[p(n, e.v(t_)) for n, t_ in fields]))))
        payloads.append(p(kind, e.v("ekp_" + kind)))
    x.append(
        e.let(
            "ek_i",
            e.call(
                e.fld(e.v("union"), "impl"),
                e.rec(p("union", e.fld(e.v("ek_d"), "raw")), p("payloads", e.rec(*payloads))),
            ),
        )
    )
    x.append(e.let("error", e.fld(e.v("ek_i"), "type")))
    for kind in ERROR_KINDS:
        x.append(e.let("ek_" + kind, e.call(e.fld(e.fld(e.v("ek_i"), "make"), "get"), e.s(kind))))
    # a received message; a result
    x.append(
        e.let(
            "message",
            e.call(e.fld(e.v("lib"), "record"), e.rec(p("type", e.v("t_u8")), p("body", e.v("buf")))),
        )
    )
    x.append(
        e.let(
            "result",
            e.call(
                e.fld(e.v("lib"), "record"),
                e.rec(p("fields", e.v("fields")), p("rows", e.v("rows")), p("tag", e.v("buf"))),
            ),
        )
    )
    for name, does_io, params, types, ret, fbody in _fns(e, io):
        x.append(
            e.let(
                name + "_fn_t",
                e.call(
                    e.fld(e.v("lib"), "fn_throws"),
                    e.rec(
                        p("params", e.tup(*[e.v(t) for t in types])),
                        p("ret", e.v(ret)),
                        p("throws", e.v("error")),
                    ),
                ),
            )
        )
        io.dep(x, name, params, e.v(name + "_fn_t"), fbody, does_io)
    return x, MEMBERS + io.MEMBERS
