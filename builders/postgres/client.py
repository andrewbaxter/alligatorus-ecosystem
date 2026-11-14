"""postgres.atz: a blocking PostgreSQL client for the llvm target (Linux) over socket.atz, speaking the protocol
of postgres-proto.atz (inarybay-llvm.atz readers and writers over themodel-llvm.atz values): simple queries over a
Unix domain socket, trust or cleartext password authentication.

The constant function `client(setup)` makes the client (the types, the function dependencies) over the protocol
`setup` (postgres-proto.atz's `setup(())`, re-exported here) and yields it as a record of constants: a module using
the client makes it at its top level, `postgres.client(postgres.setup(()))`. The protocol is the function's argument
so that it is set up at the call: a constant function's body is evaluated at its definition as far as it does not
depend on its argument, and a schema and its codec are host values lowered into the code using them, never
exported (as inarybay-llvm.atz's are).

Types:
- `conn` is the connection: socket.atz's owned `socket` (dropping a connection closes its socket without a
  Terminate message), `own_conn` its adopting type, `conn_ref` the borrow the functions take (an owned connection
  passes as one). The backend key data (process id, cancellation key) is read and dropped.
- `bytes` is socket.atz's byte slice: what text is passed as. `buf` is the owned byte vec (themodel-llvm's `bytes`
  vecinfo) text and column values come back as (`buf_own`, `buf_new`, `buf_ref` its parts).
- `result` is `{fields, rows, tag}`, the last statement's row description, rows and tag: the `Field`s of its
  RowDescription (an owned vec; empty for a statement without rows), its `DataRow`s (an owned vec, each `columns` a
  vec of `Column`: `null` or `value` holding the column's text bytes), the tag of its CommandComplete (`INSERT 0 2`,
  `SELECT 1`; empty for an empty query, which has no CommandComplete). `fields` and `rows` are the vecinfos of those
  vecs (`fields_own`, `fields_ref`, `fields_raw`, `fields_new` and the `rows_*` their parts).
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
- `close(c)`: sends Terminate over the owned connection `c` (taken) and drops it.

`error` is a union (an llvm exception, `llvm.fn_throws`):
- `io {code}`: a socket failure, `code` as socket.atz throws it (errno, a resolver code, 0 at the end of the stream);
- `protocol {type}`: a message the client cannot handle (an unexpected type byte, or a body its reader rejects),
  `type` its type byte;
- `auth {code}`: an authentication method this client does not do (`code` the Authentication code: 5 md5, 10 SASL,
  ...);
- `server {fields}`: an ErrorResponse: `fields` is the raw handle (`error_fields_raw`: the owned vec's handle,
  released from ownership so it can leave through the exception) of the `ErrorField` vec, each `field {code,
  value}` (severity 'S', SQLSTATE 'C', message 'M', ...) and the `end`: the catcher adopts it (`fields as
  error_fields_own`) to read and free it, or leaks it. `error_fields` is that vec's vecinfo (`error_fields_own`,
  `error_fields_ref`, `error_fields_raw`, `error_fields_new` its parts).

Received messages are dispatched by name over postgres-proto.atz's `BACKEND` table (name -> type byte); a message
with a length under the header's own 4 bytes is a `protocol` error.

Not done by this client: SCRAM-SHA-256 and md5 authentication (both throw `auth`), TCP and TLS connections (Unix
domain sockets only), the extended query protocol (Parse/Bind/Execute: no parameters, no binary formats), cancel
requests (the backend key data is dropped).
"""

from ..eco_mb import p
from ..memory import destructor
from ..model import inarybay_llvm, themodel, themodel_llvm
from ..net import socket
from ..target_mb import (
    LLVM,
    TargetKind,
    body,
    const_arg,
    const_eval_in,
    errs_t,
    lib_func_dep,
    loc,
    ok_cve,
    ret_m,
    unwrap_cve_m,
    xx,
)
from . import proto

FILE = "postgres.atz"

_TG = TargetKind(LLVM)
# the module-level imports the constant function's body lowers in
IMPORTS = ["lib", "heap", "slice", "vec", "option", "union", "destructor", "sk", "tm", "tml", "ibl"]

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
ERROR_KINDS = {
    "io": [("code", "t_i32")],
    "protocol": [("type", "t_u8")],
    "auth": [("code", "t_i32")],
    "server": [("fields", "error_fields_raw")],
}


def _lo(e, name):
    return e.lower(e.v(name))


def _ibl(e, name):
    return e.lower(e.fld(e.v("ibl"), name))


def _sk(e, name):
    return e.lower(e.fld(e.v("sk"), name))


def _throw(e, value):
    return e.call(e.lower(e.fld(e.v("lib"), "throw")), value)


def _i32(e, n):
    return e.mb.as_(e.n(n), _lo(e, "t_i32"))


def _u8(e, n):
    return e.mb.as_(e.n(n), _lo(e, "t_u8"))


def _i1(e, b):
    return e.mb.as_(e.b(b), _lo(e, "t_i1"))


def _err(e, kind, **fields):
    """A thrown `error` of `kind` with its payload fields."""
    return _throw(e, e.call(_lo(e, "ek_" + kind), e.rec(*[p(k, v) for k, v in fields.items()])))


def _io(e, *stmts):
    """`stmts`, a socket failure (an `i32`) rethrown as `io`."""
    return _io_v(e, e.seq(*stmts))


def _io_v(e, expr):
    """`expr` (a statement, or the value it yields), a socket failure (an `i32`) rethrown as `io`."""
    return e.mb.try_catch_finally(expr, ("__io", _lo(e, "t_i32"), _err(e, "io", code=e.v("__io"))), None)


def _read(e, prefix, src, type_byte):
    """The body `src` (an owned byte vec binding) read as the message `prefix`: its value; a reader's failure is a
    `protocol` error over the message's type byte."""
    return e.mb.try_catch_finally(
        e.fld(e.call(_ibl(e, "read"), e.tup(_lo(e, "codec"), e.s(prefix), src)), "value"),
        ("__pe", _lo(e, "err_t"), _err(e, "protocol", type=type_byte)),
        None,
    )


def _write(e, prefix, value, type_byte):
    """The message `prefix` written over `value` (an expression over a binding made before: the writer takes it, and
    an owned temporary's cleanup would stand between the writer's exception and the catch): a new owned byte vec;
    a writer's failure is a `protocol` error over the message's type byte (0 for the startup message). The writer
    moves the binding inside the try: its catch only throws, so it is no branch the value must survive."""
    return e.mb.try_catch_finally(
        e.call(_ibl(e, "write"), e.tup(_lo(e, "codec"), e.s(prefix), value)),
        ("__pe", _lo(e, "err_t"), _err(e, "protocol", type=type_byte)),
        None,
    )


def _call(e, name, *args):
    return e.call(_lo(e, name), args[0] if len(args) == 1 else e.tup(*args))


def _slice(e, v):
    """The vec `v` (an expression) as a socket byte slice."""
    return e.mb.as_(e.tup(e.fld(v, "data"), e.fld(v, "len")), _sk(e, "bytes_of"))


def _new_buf(e, name):
    return e.let(name, e.mb.as_(e.call(_lo(e, "buf_new"), e.tup()), _lo(e, "buf_own")))


def _new_fields(e):
    return e.mb.as_(e.call(_lo(e, "fields_new"), e.tup()), _lo(e, "fields_own"))


def _new_rows(e):
    return e.mb.as_(e.call(_lo(e, "rows_new"), e.tup()), _lo(e, "rows_own"))


def _next_statement(e):
    """In `query`'s loop: if the previous statement's result set is `done`, the message starting this one replaces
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


def _message_loop(e, label, arms, otherwise):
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
            e.seq(e.let("m", _call(e, "recv", e.v("s"))), e.let("t", e.fld(e.v("m"), "type")), dispatch),
        ),
    )


def _fns(e):
    """(name, parameter names, parameter type bindings, result type binding, body) of the function dependencies."""
    fns = []

    def fn(name, params, types, ret, *stmts):
        fns.append((name, params, types, ret, e.seq(*stmts)))

    # buf_of(s): the bytes of the slice `s` as a new owned vec
    fn(
        "buf_of",
        ["sl"],
        ["bytes"],
        "buf",
        _new_buf(e, "v"),
        e.let("i", _i32(e, 0)),
        e.mb.labeled(
            "__cp",
            e.foreach(
                e.lower(e.fld(e.v("lib"), "loop")),
                "_",
                e.seq(
                    e.if_only(e.eq(e.v("i"), e.fld(e.v("sl"), "len")), e.mb.return_label("__cp")),
                    e.call(e.fld(e.v("v"), "push"), e.call(e.fld(e.v("sl"), "at"), e.v("i"))),
                    e.mb.set(e.v("i"), e.mb.operator_add(e.v("i"), _i32(e, 1))),
                ),
            ),
        ),
        e.ret(e.v("v")),
    )
    # send(s, type, body): the header (the type byte and the length counting itself and the body) then the body
    fn(
        "send",
        ["s", "type", "body"],
        ["socket_ref", "t_u8", "buf"],
        "t_void",
        e.let(
            "hv",
            e.mb.as_(
                e.rec(p("type", e.v("type")), p("len", e.mb.operator_add(e.fld(e.v("body"), "len"), _i32(e, 4)))),
                _lo(e, "t_Header"),
            ),
        ),
        e.let("hdr", _write(e, "header", e.v("hv"), e.v("type"))),
        _io(
            e,
            e.call(_sk(e, "write_all"), e.tup(e.v("s"), _slice(e, e.v("hdr")))),
            e.call(_sk(e, "write_all"), e.tup(e.v("s"), _slice(e, e.v("body")))),
        ),
    )
    # send_startup(s, user, database): the startup message, its length prefix without a type byte
    fn(
        "send_startup",
        ["s", "user", "database"],
        ["socket_ref", "bytes", "bytes"],
        "t_void",
        e.let(
            "sv",
            e.mb.as_(
                e.rec(
                    p("user", _call(e, "buf_of", e.v("user"))),
                    p("database", _call(e, "buf_of", e.v("database"))),
                ),
                _lo(e, "t_Startup"),
            ),
        ),
        e.let("body", _write(e, "startup", e.v("sv"), _u8(e, 0))),
        e.let(
            "lv",
            e.mb.as_(e.rec(p("len", e.mb.operator_add(e.fld(e.v("body"), "len"), _i32(e, 4)))), _lo(e, "t_StartupLen")),
        ),
        e.let("hdr", _write(e, "startup_len", e.v("lv"), _u8(e, 0))),
        _io(
            e,
            e.call(_sk(e, "write_all"), e.tup(e.v("s"), _slice(e, e.v("hdr")))),
            e.call(_sk(e, "write_all"), e.tup(e.v("s"), _slice(e, e.v("body")))),
        ),
    )
    # recv(s): the next message: its type byte and its body (the bytes after the header); a length under the
    # header's own 4 is a protocol error, exactly 4 an empty body
    fn(
        "recv",
        ["s"],
        ["socket_ref"],
        "message",
        _new_buf(e, "hb"),
        e.call(e.fld(e.v("hb"), "zeroed"), _i32(e, 5)),
        _io(e, e.call(_sk(e, "read_exact"), e.tup(e.v("s"), e.fld(e.v("hb"), "data"), _i32(e, 5)))),
        e.let("h", _read(e, "header", e.v("hb"), _u8(e, 0))),
        e.let("n", e.mb.operator_sub(e.fld(e.v("h"), "len"), _i32(e, 4))),
        e.if_only(
            e.mb.operator_lt(e.v("n"), _i32(e, 0)),
            _err(e, "protocol", type=e.fld(e.v("h"), "type")),
        ),
        _new_buf(e, "body"),
        e.if_only(
            e.mb.operator_gt(e.v("n"), _i32(e, 0)),
            e.seq(
                e.call(e.fld(e.v("body"), "zeroed"), e.v("n")),
                _io(e, e.call(_sk(e, "read_exact"), e.tup(e.v("s"), e.fld(e.v("body"), "data"), e.v("n")))),
            ),
        ),
        e.ret(e.mb.as_(e.rec(p("type", e.fld(e.v("h"), "type")), p("body", e.v("body"))), _lo(e, "message"))),
    )
    # server_error(body): the fields of an ErrorResponse body, released from ownership for the exception
    fn(
        "server_error",
        ["body", "type"],
        ["buf_ref", "t_u8"],
        "error_fields_raw",
        e.let("r", _read(e, "fields", e.v("body"), e.v("type"))),
        e.let("f", e.fld(e.v("r"), "fields")),
        e.ret(e.call_m0(e.v("f"), "forget")),
    )
    # open(path): the connected socket, a failure as `io`
    fn(
        "open",
        ["path"],
        ["bytes"],
        "socket",
        e.ret(e.mb.labeled("__open", _io_v(e, e.mb.return_to("__open", e.call(_sk(e, "unix_connect"), e.v("path")))))),
    )
    # drain(s): the messages up to the next ReadyForQuery, dropped (after an ErrorResponse)
    fn(
        "drain",
        ["s"],
        ["socket_ref"],
        "t_void",
        _message_loop(e, "__dr", [("ready_for_query", [e.mb.return_label("__dr")])], e.seq()),
    )
    # connect
    fn(
        "connect",
        ["path", "user", "database", "password"],
        ["bytes", "bytes", "bytes", "bytes"],
        "conn",
        e.let("s", _call(e, "open", e.v("path"))),
        _call(e, "send_startup", e.v("s"), e.v("user"), e.v("database")),
        _message_loop(
            e,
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
                                        e.mb.as_(
                                            e.rec(p("password", _call(e, "buf_of", e.v("password")))),
                                            _lo(e, "t_Password"),
                                        ),
                                    ),
                                    e.let("pw", _write(e, "password", e.v("pv"), _u8(e, proto.FRONTEND["password"]))),
                                    _call(e, "send", e.v("s"), _u8(e, proto.FRONTEND["password"]), e.v("pw")),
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
    # query
    fn(
        "query",
        ["s", "sql"],
        ["conn_ref", "bytes"],
        "result",
        e.let("qv", e.mb.as_(e.rec(p("query", _call(e, "buf_of", e.v("sql")))), _lo(e, "t_Query"))),
        e.let("qw", _write(e, "query", e.v("qv"), _u8(e, proto.FRONTEND["query"]))),
        _call(e, "send", e.v("s"), _u8(e, proto.FRONTEND["query"]), e.v("qw")),
        e.let("fields", _new_fields(e)),
        e.let("rows", _new_rows(e)),
        _new_buf(e, "tag"),
        # `done`: a statement's result set is complete (CommandComplete or EmptyQueryResponse); the next statement's
        # messages start over, so `result` is the last statement's
        e.let("done", _i1(e, False)),
        _message_loop(
            e,
            "__rx",
            [
                (
                    "row_description",
                    [
                        _next_statement(e),
                        e.let("rd", _read(e, "row_description", e.fld(e.v("m"), "body"), e.v("t"))),
                        e.mb.set(e.v("fields"), e.call_m0(e.fld(e.v("rd"), "fields"), "move")),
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
                        e.mb.set(e.v("tag"), e.call_m0(e.fld(e.v("cc"), "tag"), "move")),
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
                        _call(e, "drain", e.v("s")),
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
    )
    # close
    fn(
        "close",
        ["s"],
        ["conn"],
        "t_void",
        _new_buf(e, "empty"),
        _call(e, "send", e.v("s"), _u8(e, proto.FRONTEND["terminate"]), e.v("empty")),
    )
    return fns


def module(e):
    top = []
    _TG.imports(e, top, heap=True, libs=("slice", "vec", "option", "union"))
    top.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    top.append(e.let("sk", e.import_local("socket", socket.FILE)))
    top.append(e.let("tm", e.import_local("tm", themodel.FILE)))
    top.append(e.let("tml", e.import_local("tml", themodel_llvm.FILE)))
    top.append(e.let("ibl", e.import_local("ibl", inarybay_llvm.FILE)))
    top.append(e.let("proto", e.import_local("proto", proto.FILE)))
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    top.append(e.let("client_b", e.call_m(e.v("d"), "const_func", e.s("postgres.client"))))
    x, members = client_body(e)
    # The body makes llvm types and dependencies, which throw their misuse to module-level code: the constant function
    # declares the module-level exception type (what `fn_module_throws` gives a definition function).
    top.append(
        e.call_m(
            e.v("client_b"),
            "impl",
            e.rec(
                p(
                    "impl_body",
                    e.stage(
                        body(
                            e,
                            *x,
                            ret_m(
                                e,
                                ok_cve(
                                    e,
                                    unwrap_cve_m(
                                        e,
                                        const_eval_in(
                                            e,
                                            xx(e),
                                            loc(e),
                                            e.stage(e.lower(e.rec(*[p(m, e.v(m)) for m in members]))),
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
                p("exception_type", e.option_type_some(errs_t(e))),
                p("description", e.opt_none(e.mb.types_string())),
            ),
        )
    )
    top.append(e.finish(e.v("d")))
    top.append(e.ret(e.rec(p("setup", e.fld(e.v("proto"), "setup")), p("client", e.fld(e.v("client_b"), "func")))))
    return top


def client_body(e):
    """The statements of `client`'s body (the imports lowered in, the protocol set up, the types, the error, the
    functions) and the names of the record it yields."""
    x = [e.let(n, e.lower(e.v(n))) for n in IMPORTS]
    # the protocol setup: its graph, codec, vecinfos, types and variant handles as host values
    obj = lambda *path: ("obj", e.lower(e.fld(e.v(path[0]), *path[1:], "type")))  # noqa: E731
    spec = [
        ("graph", obj("tml", "graph")),
        ("codec", obj("ibl", "codec")),
        ("lists", ("map", obj("tml", "vecinfo"))),
        ("types", ("map", "type")),
        ("variants", ("map", obj("tm", "variant"))),
    ]
    x += const_arg(e, "postgres.client", e.fld(e.v("arg"), "argument"), ("rec", spec), "k", "setup")
    k = e.v("k")
    for name in ["i1", "u8", "i32", "void"]:
        x.append(e.let("t_" + name, e.fld(e.v("lib"), name)))
    x.append(e.let("err_t", e.fld(e.v("ibl"), "error", "type")))
    x.append(e.let("graph", e.fld(k, "graph")))
    x.append(e.let("codec", e.fld(k, "codec")))
    for name in MODEL_TYPES:
        x.append(e.let("t_" + name, e.call_m(e.fld(k, "types"), "get", e.s(name))))
    for union, variant in VARIANTS:
        x.append(e.let(f"v_{union}_{variant}", e.call_m(e.fld(k, "variants"), "get", e.s(f"{union}_{variant}"))))
    # the vecs: bytes (text and column values), the fields, the rows, the error fields
    for name, info in [
        ("buf", e.call_m0(e.v("graph"), "bytes")),
        ("fields", e.call_m(e.fld(k, "lists"), "get", e.s("fields"))),
        ("rows", e.call_m(e.fld(k, "lists"), "get", e.s("rows"))),
        ("error_fields", e.call_m(e.fld(k, "lists"), "get", e.s("error_fields"))),
    ]:
        x.append(e.let(name + "_r", info))
        for part in ["type", "own", "ref", "raw", "new"]:
            x.append(e.let(f"{name}_{part}", e.call_m0(e.v(name + "_r"), part)))
        x.append(e.let(name, e.v(name + "_type")))
    for name in ["bytes", "bytes_of", "socket", "socket_ref"]:
        x.append(e.let(name, e.fld(e.v("sk"), name)))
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
    # the connection: the owned socket; a received message; a result
    x.append(e.let("conn", e.v("socket")))
    x.append(e.let("own_conn", e.fld(e.v("sk"), "own_socket")))
    x.append(e.let("conn_ref", e.v("socket_ref")))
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
    fns = _fns(e)
    for name, params, types, ret, fbody in fns:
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
        lib_func_dep(e, x, "lib", name, params, e.v(name + "_fn_t"), fbody)
    members = ["conn", "own_conn", "conn_ref", "bytes", "bytes_of", "result", "error", "graph", "codec"]
    members += [
        f"{n}_{part}" for n in ["buf", "fields", "rows", "error_fields"] for part in ["own", "ref", "raw", "new"]
    ]
    members += ["buf", "fields", "rows", "error_fields"]
    members += ["t_" + n for n in MODEL_TYPES] + [f"v_{u}_{v}" for u, v in VARIANTS]
    members += [name for name, *_ in fns if name in ("connect", "query", "close")]
    return x, members
