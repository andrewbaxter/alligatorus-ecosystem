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
  Terminate message; only `connect` makes one: the socket layer adopts the descriptor), `conn_ref` the borrow the
  functions take (an owned connection passes as one). The backend key data (process id, cancellation key) is read and
dropped. - `bytes` is socket.atz's byte slice: what text is passed as. `buf` is the owned byte vec (themodel-llvm's
  `bytes` vecinfo) text and column values come back as (`buf_new`, `buf_ref` its parts).
- `result` is `{fields, rows, tag}`, the last statement's row description, rows and tag: the `Field`s of its
  RowDescription (an owned vec; empty for a statement without rows), its `DataRow`s (an owned vec, each `columns` a
  vec of `Column`: `null` or `value` holding the column's text bytes), the tag of its CommandComplete (`INSERT 0 2`,
  `SELECT 1`; empty for an empty query, which has no CommandComplete). `fields` and `rows` are the vecinfos of those
  vecs (`fields_ref`, `fields_new` and the `rows_*` their parts).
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
- `server {fields}`: an ErrorResponse: `fields` is the owned vec of its `ErrorField`s, each `field {code, value}`
  (severity 'S', SQLSTATE 'C', message 'M', ...) and the `end`; the error owns it, so it drops with the error
  wherever that goes (caught and dropped, or unwinding). `error_fields` is that vec's vecinfo (`error_fields_ref`,
  `error_fields_new` its parts).

Received messages are dispatched by name over postgres-proto.atz's `BACKEND` table (name -> type byte); a message
with a length under the header's own 4 bytes is a `protocol` error, as is sending a body too long for the Int32
length field (lengths are `usize`, converted at the length field).

Not done by this client: SCRAM-SHA-256 and md5 authentication (both throw `auth`), TCP and TLS connections (Unix
domain sockets only), the extended query protocol (Parse/Bind/Execute: no parameters, no binary formats), cancel
requests (the backend key data is dropped).
"""

from ..eco_mb import entry
from ..model import inarybay_llvm, themodel, themodel_llvm
from ..net import socket
from ..target_mb import (
    TargetLlvm,
    const_function_library_module,
    const_argument,
    library_function_dependency,
)
from . import proto

FILE = "postgres.atz"

_TG = TargetLlvm()
# the module-level imports the constant function's body lowers in
IMPORTS = ["lib", "heap", "slice", "vec", "option", "union", "sk", "tm", "tml", "ibl"]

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
    "server": [("fields", "error_fields")],
}


def _lo(builder, name):
    return builder.lower(builder.use(name))


def _ibl(builder, name):
    return builder.lower(builder.field(builder.use("ibl"), name))


def _sk(builder, name):
    return builder.lower(builder.field(builder.use("sk"), name))


def _throw(builder, value):
    return builder.call(builder.lower(builder.field(builder.use("lib"), "throw")), value)


def _i32(builder, n):
    return builder.module_builder.as_(builder.number(n), _lo(builder, "t_i32"))


def _usize(builder, n):
    return builder.module_builder.as_(builder.number(n), _lo(builder, "t_usize"))


def _wire_len(builder, name, n, type_byte):
    """Statements binding `name` to the message length field (the protocol's Int32) of a body of `n` bytes (a
    `usize`) and the field's own 4: the one conversion of a length to the wire's Int32, a body too long for it (past
    2147483643 bytes) a `protocol` error over the message's type byte."""
    return [
        builder.if_only(
            builder.module_builder.operator_gt(n, builder.number(2147483643)), _err(builder, "protocol", type=type_byte)
        ),
        builder.let(
            name,
            builder.call(
                builder.field(builder.module_builder.operator_add(n, builder.number(4)), "wrap"), _lo(builder, "t_i32")
            ),
        ),
    ]


def _body_len(builder, n):
    """The body length (a `usize`) of a received message's length field less its own 4 bytes, `n` (an `i32`, not
    negative: checked before): the one conversion of the wire's Int32 to a length, lossless there."""
    return builder.call(builder.field(n, "wrap"), _lo(builder, "t_usize"))


def _u8(builder, n):
    return builder.module_builder.as_(builder.number(n), _lo(builder, "t_u8"))


def _i1(builder, b):
    return builder.module_builder.as_(builder.boolean(b), _lo(builder, "t_i1"))


def _err(builder, kind, **fields):
    """A thrown `error` of `kind` with its payload fields."""
    return _throw(
        builder, builder.call(_lo(builder, "ek_" + kind), builder.record(*[entry(k, v) for k, v in fields.items()]))
    )


def _io(builder, *stmts):
    """`stmts`, a socket failure (an `i32`) rethrown as `io`."""
    return _io_v(builder, builder.sequence(*stmts))


def _io_v(builder, expr):
    """`expr` (a statement, or the value it yields), a socket failure (an `i32`) rethrown as `io`."""
    return builder.module_builder.try_catch_finally(
        expr, ("__io", _lo(builder, "t_i32"), _err(builder, "io", code=builder.use("__io"))), None
    )


def _read(builder, prefix, src, type_byte):
    """The body `src` (an owned byte vec binding) read as the message `prefix`: its value; a reader's failure is a
    `protocol` error over the message's type byte."""
    return builder.module_builder.try_catch_finally(
        builder.field(
            builder.call(
                _ibl(builder, "read"),
                builder.tuple(
                    _lo(builder, "codec"),
                    builder.string(prefix),
                    builder.call(builder.field(src, "slice"), builder.tuple()),
                ),
            ),
            "value",
        ),
        ("__pe", _lo(builder, "err_t"), _err(builder, "protocol", type=type_byte)),
        None,
    )


def _write(builder, prefix, value, type_byte):
    """The message `prefix` written over `value` (an expression over a binding made before: the writer lends it, and
    an owned temporary's cleanup would stand between the writer's exception and the catch): a new owned byte vec;
    a writer's failure is a `protocol` error over the message's type byte (0 for the startup message)."""
    return builder.module_builder.try_catch_finally(
        builder.call(_ibl(builder, "write"), builder.tuple(_lo(builder, "codec"), builder.string(prefix), value)),
        ("__pe", _lo(builder, "err_t"), _err(builder, "protocol", type=type_byte)),
        None,
    )


def _call(builder, name, *args):
    return builder.call(_lo(builder, name), args[0] if len(args) == 1 else builder.tuple(*args))


def _slice(builder, v):
    """The vec `v` (an expression) as a socket byte slice (the vec's slice: the same slice type)."""
    return builder.call(builder.field(v, "slice"), builder.tuple())


def _new_buf(builder, name):
    return builder.let(name, builder.call(_lo(builder, "buf_new"), builder.tuple()))


def _new_fields(builder):
    return builder.call(_lo(builder, "fields_new"), builder.tuple())


def _new_rows(builder):
    return builder.call(_lo(builder, "rows_new"), builder.tuple())


def _next_statement(builder):
    """In `query`'s loop: if the previous statement's result set is `done`, the message starting this one replaces
    `fields` and `rows` with fresh vecs (the old ones dropped by the set) and clears `done`."""
    return builder.if_only(
        builder.use("done"),
        builder.sequence(
            builder.module_builder.set(builder.use("fields"), _new_fields(builder)),
            builder.module_builder.set(builder.use("rows"), _new_rows(builder)),
            builder.module_builder.set(builder.use("done"), _i1(builder, False)),
        ),
    )


def _is(builder, t, name):
    """Whether the type byte binding `t` is the backend message `name`'s (proto.BACKEND)."""
    return builder.equal(builder.use(t), _u8(builder, proto.BACKEND[name]))


def _message_loop(builder, label, arms, otherwise):
    """A loop receiving messages into `m` (`{type, body}`), its type byte as `t`, dispatching on it: `arms` is
    (backend message name, statements) pairs, `otherwise` the statements for any other type."""
    dispatch = otherwise
    for name, stmts in reversed(arms):
        dispatch = builder.if_else(_is(builder, "t", name), builder.sequence(*stmts), dispatch)
    return builder.module_builder.labeled(
        label,
        builder.foreach(
            builder.lower(builder.field(builder.use("lib"), "loop")),
            "_",
            builder.sequence(
                builder.let("m", _call(builder, "recv", builder.use("s"))),
                builder.let("t", builder.field(builder.use("m"), "type")),
                dispatch,
            ),
        ),
    )


def _fns(builder):
    """(name, parameter names, parameter type bindings, result type binding, body) of the function dependencies."""
    fns = []

    def fn(name, params, types, ret, *stmts):
        fns.append((name, params, types, ret, builder.sequence(*stmts)))

    # buf_of(s): the bytes of the slice `s` as a new owned vec
    fn(
        "buf_of",
        ["sl"],
        ["bytes"],
        "buf",
        _new_buf(builder, "v"),
        builder.let("i", _usize(builder, 0)),
        builder.module_builder.labeled(
            "__cp",
            builder.foreach(
                builder.lower(builder.field(builder.use("lib"), "loop")),
                "_",
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.use("i"), builder.field(builder.use("sl"), "len")),
                        builder.module_builder.return_label("__cp"),
                    ),
                    builder.call(
                        builder.field(builder.use("v"), "push"),
                        builder.call(builder.field(builder.use("sl"), "at"), builder.use("i")),
                    ),
                    builder.module_builder.set(
                        builder.use("i"), builder.module_builder.operator_add(builder.use("i"), builder.number(1))
                    ),
                ),
            ),
        ),
        builder.return_(builder.use("v")),
    )
    # send(s, type, body): the header (the type byte and the length counting itself and the body) then the body
    fn(
        "send",
        ["s", "type", "body"],
        ["socket_ref", "t_u8", "buf"],
        "t_void",
        *_wire_len(builder, "wl", builder.field(builder.use("body"), "len"), builder.use("type")),
        builder.let(
            "hv",
            builder.module_builder.as_(
                builder.record(entry("type", builder.use("type")), entry("len", builder.use("wl"))),
                _lo(builder, "t_Header"),
            ),
        ),
        builder.let("hdr", _write(builder, "header", builder.use("hv"), builder.use("type"))),
        _io(
            builder,
            builder.call(
                _sk(builder, "write_all"), builder.tuple(builder.use("s"), _slice(builder, builder.use("hdr")))
            ),
            builder.call(
                _sk(builder, "write_all"), builder.tuple(builder.use("s"), _slice(builder, builder.use("body")))
            ),
        ),
    )
    # send_startup(s, user, database): the startup message, its length prefix without a type byte
    fn(
        "send_startup",
        ["s", "user", "database"],
        ["socket_ref", "bytes", "bytes"],
        "t_void",
        builder.let(
            "sv",
            builder.module_builder.as_(
                builder.record(
                    entry("user", _call(builder, "buf_of", builder.use("user"))),
                    entry("database", _call(builder, "buf_of", builder.use("database"))),
                ),
                _lo(builder, "t_Startup"),
            ),
        ),
        builder.let("body", _write(builder, "startup", builder.use("sv"), _u8(builder, 0))),
        *_wire_len(builder, "wl", builder.field(builder.use("body"), "len"), _u8(builder, 0)),
        builder.let(
            "lv",
            builder.module_builder.as_(builder.record(entry("len", builder.use("wl"))), _lo(builder, "t_StartupLen")),
        ),
        builder.let("hdr", _write(builder, "startup_len", builder.use("lv"), _u8(builder, 0))),
        _io(
            builder,
            builder.call(
                _sk(builder, "write_all"), builder.tuple(builder.use("s"), _slice(builder, builder.use("hdr")))
            ),
            builder.call(
                _sk(builder, "write_all"), builder.tuple(builder.use("s"), _slice(builder, builder.use("body")))
            ),
        ),
    )
    # recv(s): the next message: its type byte and its body (the bytes after the header); a length under the
    # header's own 4 is a protocol error, exactly 4 an empty body
    fn(
        "recv",
        ["s"],
        ["socket_ref"],
        "message",
        _new_buf(builder, "hb"),
        builder.call(builder.field(builder.use("hb"), "zeroed"), _usize(builder, 5)),
        _io(
            builder,
            builder.call(
                _sk(builder, "read_exact"),
                builder.tuple(builder.use("s"), builder.use("hb"), _usize(builder, 0), _usize(builder, 5)),
            ),
        ),
        builder.let("h", _read(builder, "header", builder.use("hb"), _u8(builder, 0))),
        builder.let("n", builder.module_builder.operator_sub(builder.field(builder.use("h"), "len"), _i32(builder, 4))),
        builder.if_only(
            builder.module_builder.operator_lt(builder.use("n"), _i32(builder, 0)),
            _err(builder, "protocol", type=builder.field(builder.use("h"), "type")),
        ),
        _new_buf(builder, "body"),
        builder.let("bn", _body_len(builder, builder.use("n"))),
        builder.if_only(
            builder.module_builder.operator_gt(builder.use("bn"), builder.number(0)),
            builder.sequence(
                builder.call(builder.field(builder.use("body"), "zeroed"), builder.use("bn")),
                _io(
                    builder,
                    builder.call(
                        _sk(builder, "read_exact"),
                        builder.tuple(builder.use("s"), builder.use("body"), _usize(builder, 0), builder.use("bn")),
                    ),
                ),
            ),
        ),
        builder.return_(
            builder.module_builder.as_(
                builder.record(
                    entry("type", builder.field(builder.use("h"), "type")), entry("body", builder.use("body"))
                ),
                _lo(builder, "message"),
            )
        ),
    )
    # server_error(body): the fields of an ErrorResponse body (owned: they leave with the exception)
    fn(
        "server_error",
        ["body", "type"],
        ["buf_ref", "t_u8"],
        "error_fields",
        builder.let("r", _read(builder, "fields", builder.use("body"), builder.use("type"))),
        builder.return_(builder.call_method_no_argument(builder.field(builder.use("r"), "fields"), "move")),
    )
    # open(path): the connected socket, a failure as `io`
    fn(
        "open",
        ["path"],
        ["bytes"],
        "socket",
        builder.return_(
            builder.module_builder.labeled(
                "__open",
                _io_v(
                    builder,
                    builder.module_builder.return_to(
                        "__open", builder.call(_sk(builder, "unix_connect"), builder.use("path"))
                    ),
                ),
            )
        ),
    )
    # drain(s): the messages up to the next ReadyForQuery, dropped (after an ErrorResponse)
    fn(
        "drain",
        ["s"],
        ["socket_ref"],
        "t_void",
        _message_loop(
            builder, "__dr", [("ready_for_query", [builder.module_builder.return_label("__dr")])], builder.sequence()
        ),
    )
    # connect
    fn(
        "connect",
        ["path", "user", "database", "password"],
        ["bytes", "bytes", "bytes", "bytes"],
        "conn",
        builder.let("s", _call(builder, "open", builder.use("path"))),
        _call(builder, "send_startup", builder.use("s"), builder.use("user"), builder.use("database")),
        _message_loop(
            builder,
            "__rx",
            [
                (
                    "authentication",
                    [
                        builder.let(
                            "a",
                            _read(builder, "authentication", builder.field(builder.use("m"), "body"), builder.use("t")),
                        ),
                        builder.match_of(
                            builder.use("a"),
                            "__p",
                            None,
                            ("ok", builder.sequence()),
                            (
                                "cleartext_password",
                                builder.sequence(
                                    builder.let(
                                        "pv",
                                        builder.module_builder.as_(
                                            builder.record(
                                                entry("password", _call(builder, "buf_of", builder.use("password")))
                                            ),
                                            _lo(builder, "t_Password"),
                                        ),
                                    ),
                                    builder.let(
                                        "pw",
                                        _write(
                                            builder,
                                            "password",
                                            builder.use("pv"),
                                            _u8(builder, proto.FRONTEND["password"]),
                                        ),
                                    ),
                                    _call(
                                        builder,
                                        "send",
                                        builder.use("s"),
                                        _u8(builder, proto.FRONTEND["password"]),
                                        builder.use("pw"),
                                    ),
                                ),
                            ),
                            ("md5_password", _err(builder, "auth", code=_i32(builder, proto.AUTH_MD5))),
                            ("other", _err(builder, "auth", code=builder.field(builder.use("__p"), "code"))),
                        ),
                    ],
                ),
                ("parameter_status", [builder.sequence()]),
                ("notice_response", [builder.sequence()]),
                ("backend_key_data", [builder.sequence()]),
                (
                    "error_response",
                    [
                        _err(
                            builder,
                            "server",
                            fields=_call(
                                builder, "server_error", builder.field(builder.use("m"), "body"), builder.use("t")
                            ),
                        )
                    ],
                ),
                ("ready_for_query", [builder.module_builder.return_label("__rx")]),
            ],
            _err(builder, "protocol", type=builder.use("t")),
        ),
        builder.return_(builder.use("s")),
    )
    # query
    fn(
        "query",
        ["s", "sql"],
        ["conn_ref", "bytes"],
        "result",
        builder.let(
            "qv",
            builder.module_builder.as_(
                builder.record(entry("query", _call(builder, "buf_of", builder.use("sql")))), _lo(builder, "t_Query")
            ),
        ),
        builder.let("qw", _write(builder, "query", builder.use("qv"), _u8(builder, proto.FRONTEND["query"]))),
        _call(builder, "send", builder.use("s"), _u8(builder, proto.FRONTEND["query"]), builder.use("qw")),
        builder.let("fields", _new_fields(builder)),
        builder.let("rows", _new_rows(builder)),
        _new_buf(builder, "tag"),
        # `done`: a statement's result set is complete (CommandComplete or EmptyQueryResponse); the next statement's
        # messages start over, so `result` is the last statement's
        builder.let("done", _i1(builder, False)),
        _message_loop(
            builder,
            "__rx",
            [
                (
                    "row_description",
                    [
                        _next_statement(builder),
                        builder.let(
                            "rd",
                            _read(
                                builder, "row_description", builder.field(builder.use("m"), "body"), builder.use("t")
                            ),
                        ),
                        builder.module_builder.set(
                            builder.use("fields"),
                            builder.call_method_no_argument(builder.field(builder.use("rd"), "fields"), "move"),
                        ),
                    ],
                ),
                (
                    "data_row",
                    [
                        _next_statement(builder),
                        builder.call(
                            builder.field(builder.use("rows"), "push"),
                            _read(builder, "data_row", builder.field(builder.use("m"), "body"), builder.use("t")),
                        ),
                    ],
                ),
                (
                    "command_complete",
                    [
                        _next_statement(builder),
                        builder.let(
                            "cc",
                            _read(
                                builder, "command_complete", builder.field(builder.use("m"), "body"), builder.use("t")
                            ),
                        ),
                        builder.module_builder.set(
                            builder.use("tag"),
                            builder.call_method_no_argument(builder.field(builder.use("cc"), "tag"), "move"),
                        ),
                        builder.module_builder.set(builder.use("done"), _i1(builder, True)),
                    ],
                ),
                (
                    "empty_query_response",
                    [_next_statement(builder), builder.module_builder.set(builder.use("done"), _i1(builder, True))],
                ),
                ("parameter_status", [builder.sequence()]),
                ("notice_response", [builder.sequence()]),
                (
                    "error_response",
                    [
                        builder.let(
                            "ef",
                            _call(builder, "server_error", builder.field(builder.use("m"), "body"), builder.use("t")),
                        ),
                        _call(builder, "drain", builder.use("s")),
                        _err(builder, "server", fields=builder.use("ef")),
                    ],
                ),
                ("ready_for_query", [builder.module_builder.return_label("__rx")]),
            ],
            _err(builder, "protocol", type=builder.use("t")),
        ),
        builder.return_(
            builder.module_builder.as_(
                builder.record(
                    entry("fields", builder.use("fields")),
                    entry("rows", builder.use("rows")),
                    entry("tag", builder.use("tag")),
                ),
                _lo(builder, "result"),
            )
        ),
    )
    # close
    fn(
        "close",
        ["s"],
        ["conn"],
        "t_void",
        _new_buf(builder, "empty"),
        _call(builder, "send", builder.use("s"), _u8(builder, proto.FRONTEND["terminate"]), builder.use("empty")),
    )
    return fns


def module(builder):
    top = []
    _TG.imports(builder, top, heap=True, libs=("slice", "vec", "option", "union"))
    top.append(builder.let("sk", builder.import_local("socket", socket.FILE)))
    top.append(builder.let("tm", builder.import_local("tm", themodel.FILE)))
    top.append(builder.let("tml", builder.import_local("tml", themodel_llvm.FILE)))
    top.append(builder.let("ibl", builder.import_local("ibl", inarybay_llvm.FILE)))
    top.append(builder.let("proto", builder.import_local("proto", proto.FILE)))
    const_function_library_module(builder, top, "postgres.client", "client", client_body, "proto")
    return top


def client_body(builder):
    """The statements of `client`'s body (the imports lowered in, the protocol set up, the types, the error, the
    functions) and the names of the record it yields."""
    x = [builder.let(n, builder.lower(builder.use(n))) for n in IMPORTS]
    # the protocol setup: its graph, codec, vecinfos, types and variant handles as host values
    obj = lambda *path: ("obj", builder.lower(builder.field(builder.use(path[0]), *path[1:], "type")))  # noqa: E731
    spec = [
        ("graph", obj("tml", "graph")),
        ("codec", obj("ibl", "codec")),
        ("lists", ("map", obj("tml", "vecinfo"))),
        ("types", ("map", "type")),
        ("variants", ("map", obj("tm", "variant"))),
    ]
    x += const_argument(
        builder, "postgres.client", builder.field(builder.use("arg"), "argument"), ("rec", spec), "k", "setup"
    )
    k = builder.use("k")
    for name in ["i1", "u8", "i32", "usize", "void"]:
        x.append(builder.let("t_" + name, builder.field(builder.use("lib"), name)))
    x.append(builder.let("err_t", builder.field(builder.use("ibl"), "error", "type")))
    x.append(builder.let("graph", builder.field(k, "graph")))
    x.append(builder.let("codec", builder.field(k, "codec")))
    for name in MODEL_TYPES:
        x.append(builder.let("t_" + name, builder.call_method(builder.field(k, "types"), "get", builder.string(name))))
    for union, variant in VARIANTS:
        x.append(
            builder.let(
                f"v_{union}_{variant}",
                builder.call_method(builder.field(k, "variants"), "get", builder.string(f"{union}_{variant}")),
            )
        )
    # the vecs: bytes (text and column values), the fields, the rows, the error fields
    for name, info in [
        ("buf", builder.call_method_no_argument(builder.use("graph"), "bytes")),
        ("fields", builder.call_method(builder.field(k, "lists"), "get", builder.string("fields"))),
        ("rows", builder.call_method(builder.field(k, "lists"), "get", builder.string("rows"))),
        ("error_fields", builder.call_method(builder.field(k, "lists"), "get", builder.string("error_fields"))),
    ]:
        x.append(builder.let(name + "_r", info))
        for part in ["type", "ref", "new"]:
            x.append(builder.let(f"{name}_{part}", builder.call_method_no_argument(builder.use(name + "_r"), part)))
        x.append(builder.let(name, builder.use(name + "_type")))
    for name in ["bytes", "bytes_of", "socket", "socket_ref"]:
        x.append(builder.let(name, builder.field(builder.use("sk"), name)))
    # the error
    x.append(
        builder.let(
            "ek_d",
            builder.call(
                builder.field(builder.use("union"), "declare"),
                builder.tuple(*[builder.string(k_) for k_ in ERROR_KINDS]),
            ),
        )
    )
    payloads = []
    for kind, fields in ERROR_KINDS.items():
        x.append(
            builder.let(
                "ekp_" + kind,
                builder.call(
                    builder.field(builder.use("lib"), "record"),
                    builder.record(*[entry(n, builder.use(t_)) for n, t_ in fields]),
                ),
            )
        )
        payloads.append(entry(kind, builder.use("ekp_" + kind)))
    x.append(
        builder.let(
            "ek_i",
            builder.call(
                builder.field(builder.use("union"), "impl"),
                builder.record(
                    entry("union", builder.field(builder.use("ek_d"), "raw")),
                    entry("payloads", builder.record(*payloads)),
                ),
            ),
        )
    )
    x.append(builder.let("error", builder.field(builder.use("ek_i"), "type")))
    for kind in ERROR_KINDS:
        x.append(
            builder.let(
                "ek_" + kind,
                builder.call(builder.field(builder.field(builder.use("ek_i"), "make"), "get"), builder.string(kind)),
            )
        )
    # the connection: the owned socket; a received message; a result
    x.append(builder.let("conn", builder.use("socket")))
    x.append(builder.let("conn_ref", builder.use("socket_ref")))
    x.append(
        builder.let(
            "message",
            builder.call(
                builder.field(builder.use("lib"), "record"),
                builder.record(entry("type", builder.use("t_u8")), entry("body", builder.use("buf"))),
            ),
        )
    )
    x.append(
        builder.let(
            "result",
            builder.call(
                builder.field(builder.use("lib"), "record"),
                builder.record(
                    entry("fields", builder.use("fields")),
                    entry("rows", builder.use("rows")),
                    entry("tag", builder.use("buf")),
                ),
            ),
        )
    )
    fns = _fns(builder)
    for name, params, types, ret, fbody in fns:
        x.append(
            builder.let(
                name + "_fn_t",
                builder.call(
                    builder.field(builder.use("lib"), "fn_throws"),
                    builder.record(
                        entry("params", builder.tuple(*[builder.use(t) for t in types])),
                        entry("ret", builder.use(ret)),
                        entry("throws", builder.use("error")),
                    ),
                ),
            )
        )
        library_function_dependency(builder, x, "lib", name, params, builder.use(name + "_fn_t"), fbody)
    members = ["conn", "conn_ref", "bytes", "bytes_of", "result", "error", "graph", "codec"]
    members += [f"{n}_{part}" for n in ["buf", "fields", "rows", "error_fields"] for part in ["ref", "new"]]
    members += ["buf", "fields", "rows", "error_fields"]
    members += ["t_" + n for n in MODEL_TYPES] + [f"v_{u}_{v}" for u, v in VARIANTS]
    members += [name for name, *_ in fns if name in ("connect", "query", "close")]
    return x, members
