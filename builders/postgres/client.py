"""postgres.atz: a blocking PostgreSQL client for the llvm target (Linux) over socket.atz, speaking the protocol
of postgres_protocol.atz (inarybay_llvm.atz readers and writers over themodel_llvm.atz values): simple queries over a
Unix domain socket, trust or cleartext password authentication.

The constant function `client(setup)` makes the client (the types, the function dependencies) over the protocol
`setup` (postgres_protocol.atz's `setup(())`, re-exported here) and yields it as a record of constants: a module using
the client makes it at its top level, `postgres.client(postgres.setup(()))`. The protocol is the function's argument
so that it is set up at the call: a constant function's body is evaluated at its definition as far as it does not
depend on its argument, and a schema and its codec are host values lowered into the code using them, never
exported (as inarybay_llvm.atz's are).

Types:
- `connection` is the connection: socket.atz's owned `socket` (dropping a connection closes its socket without a
  Terminate message; only `connect` makes one: the socket layer adopts the descriptor), `connection_ref` the borrow
  the functions take (an owned connection passes as one). The backend key data (process id, cancellation key) is
  read and dropped.
- `bytes` is socket.atz's byte slice: what text is passed as. `buffer` is the owned byte vec (themodel_llvm's
  `bytes` vector information) text and column values come back as (`buffer_new`, `buffer_ref` its parts).
- `result` is `{fields, rows, tag}`, the last statement's row description, rows and tag: the `Field`s of its
  RowDescription (an owned vec; empty for a statement without rows), its `DataRow`s (an owned vec, each `columns` a
  vec of `Column`: `null` or `value` holding the column's text bytes), the tag of its CommandComplete (`INSERT 0 2`,
  `SELECT 1`; empty for an empty query, which has no CommandComplete). `fields` and `rows` are the vector information
  objects of those vecs (`fields_ref`, `fields_new` and the `rows_*` their parts).
- The model's types are `t_<Type>` and the union variants `variant_<Union>_<variant>` (postgres_protocol.atz), `graph`
  its themodel_llvm graph (for `make`), `codec` its inarybay_llvm codec.

Functions (each throws `error`):
- `connect((path, user, database, password))` -> owned `connection`: connects to the socket file `path` (bytes, as
  `socket.unix_connect` takes it), sends the startup message and runs authentication: `ok` needs nothing, a
  cleartext request sends `password`; md5 and every other method fail with `authentication`. Parameter statuses, the
  backend key data and notices are read and dropped; the first ReadyForQuery completes the connection.
- `query((connection, sql))` -> `result`: the simple query protocol over `sql` (bytes): every statement in it runs,
  and the messages are read until ReadyForQuery; each statement's CommandComplete (or EmptyQueryResponse) ends its
  result set, and the next statement's first message (RowDescription, DataRow, CommandComplete) starts a fresh one,
  so `result` is the last statement's. Parameter statuses and notices are dropped. A server error (ErrorResponse) is
  read to its ReadyForQuery first, so the connection stays usable, then thrown as `server`; the statements after
  the failing one do not run (the server skips them).
- `close(connection)`: sends Terminate over the owned connection `connection` (taken) and drops it.

`error` is a union (an llvm exception, `llvm.function_throws`):
- `io {code}`: a socket failure, `code` as socket.atz throws it (errno, a resolver code, 0 at the end of the stream);
- `protocol {type}`: a message the client cannot handle (an unexpected type byte, or a body its reader rejects),
  `type` its type byte;
- `auth {code}`: an authentication method this client does not do (`code` the Authentication code: 5 md5, 10 SASL,
  ...);
- `server {fields}`: an ErrorResponse: `fields` is the owned vec of its `ErrorField`s, each `field {code, value}`
  (severity 'S', SQLSTATE 'C', message 'M', ...) and the `end`; the error owns it, so it drops with the error
  wherever that goes (caught and dropped, or unwinding). `error_fields` is that vec's vector information
  (`error_fields_ref`, `error_fields_new` its parts).

Received messages are dispatched by name over postgres_protocol.atz's `BACKEND` table (name -> type byte); a message
with a length under the header's own 4 bytes is a `protocol` error, as is sending a body too long for the Int32
length field (lengths are `usize`, converted at the length field).

Not done by this client: SCRAM-SHA-256 and md5 authentication (both throw `authentication`), TCP and TLS connections
(Unix domain sockets only), the extended query protocol (Parse/Bind/Execute: no parameters, no binary formats), cancel
requests (the backend key data is dropped).
"""

from ..source_builder import entry
from ..model import inarybay_llvm, themodel, themodel_llvm
from ..net import socket
from ..target_builder import (
    TargetLlvm,
    const_function_library_module,
    const_argument,
    library_function_dependency,
)
from . import protocol

FILE = "postgres.atz"

_TARGET = TargetLlvm()
# the module-level imports the constant function's body lowers in
IMPORTS = ["lib", "heap", "slice", "vec", "option", "union", "sockets", "themodel", "themodel_llvm", "inarybay_llvm"]

MODEL_TYPES = [
    "Header",
    "StartupLength",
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
    "io": [("code", "type_i32")],
    "protocol": [("type", "type_u8")],
    "authentication": [("code", "type_i32")],
    "server": [("fields", "error_fields")],
}


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def _inarybay_field(builder, name):
    return builder.lower(builder.field(builder.use("inarybay_llvm"), name))


def _socket_field(builder, name):
    return builder.lower(builder.field(builder.use("sockets"), name))


def _throw(builder, value):
    return builder.call(builder.lower(builder.field(builder.use("lib"), "throw")), value)


def _i32(builder, value):
    return builder.module_builder.as_(builder.number(value), _lower_use(builder, "type_i32"))


def _usize(builder, value):
    return builder.module_builder.as_(builder.number(value), _lower_use(builder, "type_usize"))


def _wire_length(builder, name, count, type_byte):
    """Statements binding `name` to the message length field (the protocol's Int32) of a body of `count` bytes (a
    `usize`) and the field's own 4: the one conversion of a length to the wire's Int32, a body too long for it (past
    2147483643 bytes) a `protocol` error over the message's type byte."""
    return [
        builder.if_only(
            builder.module_builder.operator_gt(count, builder.number(2147483643)),
            _error(builder, "protocol", type=type_byte),
        ),
        builder.let(
            name,
            builder.call(
                builder.field(builder.module_builder.operator_add(count, builder.number(4)), "wrap"),
                _lower_use(builder, "type_i32"),
            ),
        ),
    ]


def _body_length(builder, length_field):
    """The body length (a `usize`) of a received message's length field less its own 4 bytes, `length_field` (an `i32`,
    not negative: checked before): the one conversion of the wire's Int32 to a length, lossless there."""
    return builder.call(builder.field(length_field, "wrap"), _lower_use(builder, "type_usize"))


def _u8(builder, value):
    return builder.module_builder.as_(builder.number(value), _lower_use(builder, "type_u8"))


def _i1(builder, boolean):
    return builder.module_builder.as_(builder.boolean(boolean), _lower_use(builder, "type_i1"))


def _error(builder, kind, **fields):
    """A thrown `error` of `kind` with its payload fields."""
    return _throw(
        builder,
        builder.call(
            _lower_use(builder, "error_" + kind),
            builder.record(*[entry(key, value) for key, value in fields.items()]),
        ),
    )


def _io_rethrown(builder, *statements):
    """`statements`, a socket failure (an `i32`) rethrown as `io`."""
    return _io_rethrown_value(builder, builder.sequence(*statements))


def _io_rethrown_value(builder, expr):
    """`expr` (a statement, or the value it yields), a socket failure (an `i32`) rethrown as `io`."""
    return builder.module_builder.try_catch_finally(
        expr,
        ("__io_error", _lower_use(builder, "type_i32"), _error(builder, "io", code=builder.use("__io_error"))),
        None,
    )


def _read(builder, prefix, source, type_byte):
    """The body `source` (an owned byte vec binding) read as the message `prefix`: its value; a reader's failure is a
    `protocol` error over the message's type byte."""
    return builder.module_builder.try_catch_finally(
        builder.field(
            builder.call(
                _inarybay_field(builder, "read"),
                builder.tuple(
                    _lower_use(builder, "codec"),
                    builder.string(prefix),
                    builder.call(builder.field(source, "slice"), builder.tuple()),
                ),
            ),
            "value",
        ),
        ("__protocol_error", _lower_use(builder, "reader_error_type"), _error(builder, "protocol", type=type_byte)),
        None,
    )


def _write(builder, prefix, value, type_byte):
    """The message `prefix` written over `value` (an expression over a binding made before: the writer lends it, and
    an owned temporary's cleanup would stand between the writer's exception and the catch): a new owned byte vec;
    a writer's failure is a `protocol` error over the message's type byte (0 for the startup message)."""
    return builder.module_builder.try_catch_finally(
        builder.call(
            _inarybay_field(builder, "write"),
            builder.tuple(_lower_use(builder, "codec"), builder.string(prefix), value),
        ),
        ("__protocol_error", _lower_use(builder, "reader_error_type"), _error(builder, "protocol", type=type_byte)),
        None,
    )


def _call(builder, name, *arguments):
    return builder.call(_lower_use(builder, name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))


def _slice(builder, value):
    """The vec `v` (an expression) as a socket byte slice (the vec's slice: the same slice type)."""
    return builder.call(builder.field(value, "slice"), builder.tuple())


def _new_buffer(builder, name):
    return builder.let(name, builder.call(_lower_use(builder, "buffer_new"), builder.tuple()))


def _new_fields(builder):
    return builder.call(_lower_use(builder, "fields_new"), builder.tuple())


def _new_rows(builder):
    return builder.call(_lower_use(builder, "rows_new"), builder.tuple())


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


def _is_message(builder, type_byte, name):
    """Whether the type byte binding `type_byte` is the backend message `name`'s (proto.BACKEND)."""
    return builder.equal(builder.use(type_byte), _u8(builder, protocol.BACKEND[name]))


def _message_loop(builder, label, arms, otherwise):
    """A loop receiving messages into `received` (`{type, body}`), its type byte as `type_byte`, dispatching on it:
    `arms` is (backend message name, statements) pairs, `otherwise` the statements for any other type."""
    dispatch = otherwise
    for name, statements in reversed(arms):
        dispatch = builder.if_else(_is_message(builder, "type_byte", name), builder.sequence(*statements), dispatch)
    return builder.module_builder.labeled(
        label,
        builder.foreach(
            builder.lower(builder.field(builder.use("lib"), "loop")),
            "_",
            builder.sequence(
                builder.let("received", _call(builder, "receive", builder.use("client_socket"))),
                builder.let("type_byte", builder.field(builder.use("received"), "type")),
                dispatch,
            ),
        ),
    )


def _functions(builder):
    """(name, parameter names, parameter type bindings, result type binding, body) of the function dependencies."""
    functions = []

    def function(name, parameters, types, return_type, *statements):
        functions.append((name, parameters, types, return_type, builder.sequence(*statements)))

    # buffer_of(source): the bytes of the slice `source` as a new owned vec
    function(
        "buffer_of",
        ["source"],
        ["bytes"],
        "buffer",
        _new_buffer(builder, "buffer"),
        builder.let("i", _usize(builder, 0)),
        builder.module_builder.labeled(
            "__copy",
            builder.foreach(
                builder.lower(builder.field(builder.use("lib"), "loop")),
                "_",
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.use("i"), builder.field(builder.use("source"), "len")),
                        builder.module_builder.return_label("__copy"),
                    ),
                    builder.call(
                        builder.field(builder.use("buffer"), "push"),
                        builder.call(builder.field(builder.use("source"), "at"), builder.use("i")),
                    ),
                    builder.module_builder.set(
                        builder.use("i"), builder.module_builder.operator_add(builder.use("i"), builder.number(1))
                    ),
                ),
            ),
        ),
        builder.return_(builder.use("buffer")),
    )
    # send(client_socket, type, body): the header (the type byte and the length counting itself and the body) then the
    # body
    function(
        "send",
        ["client_socket", "type", "body"],
        ["socket_ref", "type_u8", "buffer"],
        "type_void",
        *_wire_length(builder, "wire_length", builder.field(builder.use("body"), "len"), builder.use("type")),
        builder.let(
            "header_value",
            builder.module_builder.as_(
                builder.record(entry("type", builder.use("type")), entry("length", builder.use("wire_length"))),
                _lower_use(builder, "type_Header"),
            ),
        ),
        builder.let("header_bytes", _write(builder, "header", builder.use("header_value"), builder.use("type"))),
        _io_rethrown(
            builder,
            builder.call(
                _socket_field(builder, "write_all"),
                builder.tuple(builder.use("client_socket"), _slice(builder, builder.use("header_bytes"))),
            ),
            builder.call(
                _socket_field(builder, "write_all"),
                builder.tuple(builder.use("client_socket"), _slice(builder, builder.use("body"))),
            ),
        ),
    )
    # send_startup(client_socket, user, database): the startup message, its length prefix without a type byte
    function(
        "send_startup",
        ["client_socket", "user", "database"],
        ["socket_ref", "bytes", "bytes"],
        "type_void",
        builder.let(
            "startup_value",
            builder.module_builder.as_(
                builder.record(
                    entry("user", _call(builder, "buffer_of", builder.use("user"))),
                    entry("database", _call(builder, "buffer_of", builder.use("database"))),
                ),
                _lower_use(builder, "type_Startup"),
            ),
        ),
        builder.let("body", _write(builder, "startup", builder.use("startup_value"), _u8(builder, 0))),
        *_wire_length(builder, "wire_length", builder.field(builder.use("body"), "len"), _u8(builder, 0)),
        builder.let(
            "length_value",
            builder.module_builder.as_(
                builder.record(entry("length", builder.use("wire_length"))), _lower_use(builder, "type_StartupLength")
            ),
        ),
        builder.let("header_bytes", _write(builder, "startup_length", builder.use("length_value"), _u8(builder, 0))),
        _io_rethrown(
            builder,
            builder.call(
                _socket_field(builder, "write_all"),
                builder.tuple(builder.use("client_socket"), _slice(builder, builder.use("header_bytes"))),
            ),
            builder.call(
                _socket_field(builder, "write_all"),
                builder.tuple(builder.use("client_socket"), _slice(builder, builder.use("body"))),
            ),
        ),
    )
    # receive(client_socket): the next message: its type byte and its body (the bytes after the header); a length under
    # the header's own 4 is a protocol error, exactly 4 an empty body
    function(
        "receive",
        ["client_socket"],
        ["socket_ref"],
        "message",
        _new_buffer(builder, "header_bytes"),
        builder.call(builder.field(builder.use("header_bytes"), "zeroed"), _usize(builder, 5)),
        _io_rethrown(
            builder,
            builder.call(
                _socket_field(builder, "read_exact"),
                builder.tuple(
                    builder.use("client_socket"), builder.use("header_bytes"), _usize(builder, 0), _usize(builder, 5)
                ),
            ),
        ),
        builder.let("header", _read(builder, "header", builder.use("header_bytes"), _u8(builder, 0))),
        builder.let(
            "body_length_field",
            builder.module_builder.operator_sub(builder.field(builder.use("header"), "length"), _i32(builder, 4)),
        ),
        builder.if_only(
            builder.module_builder.operator_lt(builder.use("body_length_field"), _i32(builder, 0)),
            _error(builder, "protocol", type=builder.field(builder.use("header"), "type")),
        ),
        _new_buffer(builder, "body"),
        builder.let("body_length", _body_length(builder, builder.use("body_length_field"))),
        builder.if_only(
            builder.module_builder.operator_gt(builder.use("body_length"), builder.number(0)),
            builder.sequence(
                builder.call(builder.field(builder.use("body"), "zeroed"), builder.use("body_length")),
                _io_rethrown(
                    builder,
                    builder.call(
                        _socket_field(builder, "read_exact"),
                        builder.tuple(
                            builder.use("client_socket"),
                            builder.use("body"),
                            _usize(builder, 0),
                            builder.use("body_length"),
                        ),
                    ),
                ),
            ),
        ),
        builder.return_(
            builder.module_builder.as_(
                builder.record(
                    entry("type", builder.field(builder.use("header"), "type")), entry("body", builder.use("body"))
                ),
                _lower_use(builder, "message"),
            )
        ),
    )
    # server_error(body): the fields of an ErrorResponse body (owned: they leave with the exception)
    function(
        "server_error",
        ["body", "type"],
        ["buffer_ref", "type_u8"],
        "error_fields",
        builder.let("response", _read(builder, "fields", builder.use("body"), builder.use("type"))),
        builder.return_(builder.call_method_no_argument(builder.field(builder.use("response"), "fields"), "move")),
    )
    # open(path): the connected socket, a failure as `io`
    function(
        "open",
        ["path"],
        ["bytes"],
        "socket",
        builder.return_(
            builder.module_builder.labeled(
                "__open",
                _io_rethrown_value(
                    builder,
                    builder.module_builder.return_to(
                        "__open", builder.call(_socket_field(builder, "unix_connect"), builder.use("path"))
                    ),
                ),
            )
        ),
    )
    # drain(client_socket): the messages up to the next ReadyForQuery, dropped (after an ErrorResponse)
    function(
        "drain",
        ["client_socket"],
        ["socket_ref"],
        "type_void",
        _message_loop(
            builder,
            "__drain",
            [("ready_for_query", [builder.module_builder.return_label("__drain")])],
            builder.sequence(),
        ),
    )
    # connect
    function(
        "connect",
        ["path", "user", "database", "password"],
        ["bytes", "bytes", "bytes", "bytes"],
        "connection",
        builder.let("client_socket", _call(builder, "open", builder.use("path"))),
        _call(builder, "send_startup", builder.use("client_socket"), builder.use("user"), builder.use("database")),
        _message_loop(
            builder,
            "__receive",
            [
                (
                    "authentication",
                    [
                        builder.let(
                            "authentication",
                            _read(
                                builder,
                                "authentication",
                                builder.field(builder.use("received"), "body"),
                                builder.use("type_byte"),
                            ),
                        ),
                        builder.match_of(
                            builder.use("authentication"),
                            "__payload",
                            None,
                            ("ok", builder.sequence()),
                            (
                                "cleartext_password",
                                builder.sequence(
                                    builder.let(
                                        "password_value",
                                        builder.module_builder.as_(
                                            builder.record(
                                                entry("password", _call(builder, "buffer_of", builder.use("password")))
                                            ),
                                            _lower_use(builder, "type_Password"),
                                        ),
                                    ),
                                    builder.let(
                                        "password_bytes",
                                        _write(
                                            builder,
                                            "password",
                                            builder.use("password_value"),
                                            _u8(builder, protocol.FRONTEND["password"]),
                                        ),
                                    ),
                                    _call(
                                        builder,
                                        "send",
                                        builder.use("client_socket"),
                                        _u8(builder, protocol.FRONTEND["password"]),
                                        builder.use("password_bytes"),
                                    ),
                                ),
                            ),
                            ("md5_password", _error(builder, "authentication", code=_i32(builder, protocol.AUTH_MD5))),
                            (
                                "other",
                                _error(builder, "authentication", code=builder.field(builder.use("__payload"), "code")),
                            ),
                        ),
                    ],
                ),
                ("parameter_status", [builder.sequence()]),
                ("notice_response", [builder.sequence()]),
                ("backend_key_data", [builder.sequence()]),
                (
                    "error_response",
                    [
                        _error(
                            builder,
                            "server",
                            fields=_call(
                                builder,
                                "server_error",
                                builder.field(builder.use("received"), "body"),
                                builder.use("type_byte"),
                            ),
                        )
                    ],
                ),
                ("ready_for_query", [builder.module_builder.return_label("__receive")]),
            ],
            _error(builder, "protocol", type=builder.use("type_byte")),
        ),
        builder.return_(builder.use("client_socket")),
    )
    # query
    function(
        "query",
        ["client_socket", "sql"],
        ["connection_ref", "bytes"],
        "result",
        builder.let(
            "query_value",
            builder.module_builder.as_(
                builder.record(entry("query", _call(builder, "buffer_of", builder.use("sql")))),
                _lower_use(builder, "type_Query"),
            ),
        ),
        builder.let(
            "query_bytes",
            _write(builder, "query", builder.use("query_value"), _u8(builder, protocol.FRONTEND["query"])),
        ),
        _call(
            builder,
            "send",
            builder.use("client_socket"),
            _u8(builder, protocol.FRONTEND["query"]),
            builder.use("query_bytes"),
        ),
        builder.let("fields", _new_fields(builder)),
        builder.let("rows", _new_rows(builder)),
        _new_buffer(builder, "tag"),
        # `done`: a statement's result set is complete (CommandComplete or EmptyQueryResponse); the next statement's
        # messages start over, so `result` is the last statement's
        builder.let("done", _i1(builder, False)),
        _message_loop(
            builder,
            "__receive",
            [
                (
                    "row_description",
                    [
                        _next_statement(builder),
                        builder.let(
                            "row_description",
                            _read(
                                builder,
                                "row_description",
                                builder.field(builder.use("received"), "body"),
                                builder.use("type_byte"),
                            ),
                        ),
                        builder.module_builder.set(
                            builder.use("fields"),
                            builder.call_method_no_argument(
                                builder.field(builder.use("row_description"), "fields"), "move"
                            ),
                        ),
                    ],
                ),
                (
                    "data_row",
                    [
                        _next_statement(builder),
                        builder.call(
                            builder.field(builder.use("rows"), "push"),
                            _read(
                                builder,
                                "data_row",
                                builder.field(builder.use("received"), "body"),
                                builder.use("type_byte"),
                            ),
                        ),
                    ],
                ),
                (
                    "command_complete",
                    [
                        _next_statement(builder),
                        builder.let(
                            "command_complete",
                            _read(
                                builder,
                                "command_complete",
                                builder.field(builder.use("received"), "body"),
                                builder.use("type_byte"),
                            ),
                        ),
                        builder.module_builder.set(
                            builder.use("tag"),
                            builder.call_method_no_argument(
                                builder.field(builder.use("command_complete"), "tag"), "move"
                            ),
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
                            "server_fields",
                            _call(
                                builder,
                                "server_error",
                                builder.field(builder.use("received"), "body"),
                                builder.use("type_byte"),
                            ),
                        ),
                        _call(builder, "drain", builder.use("client_socket")),
                        _error(builder, "server", fields=builder.use("server_fields")),
                    ],
                ),
                ("ready_for_query", [builder.module_builder.return_label("__receive")]),
            ],
            _error(builder, "protocol", type=builder.use("type_byte")),
        ),
        builder.return_(
            builder.module_builder.as_(
                builder.record(
                    entry("fields", builder.use("fields")),
                    entry("rows", builder.use("rows")),
                    entry("tag", builder.use("tag")),
                ),
                _lower_use(builder, "result"),
            )
        ),
    )
    # close
    function(
        "close",
        ["client_socket"],
        ["connection"],
        "type_void",
        _new_buffer(builder, "empty"),
        _call(
            builder,
            "send",
            builder.use("client_socket"),
            _u8(builder, protocol.FRONTEND["terminate"]),
            builder.use("empty"),
        ),
    )
    return functions


def module(builder):
    top = []
    _TARGET.imports(builder, top, heap=True, libraries=("slice", "vec", "option", "union"))
    top.append(builder.let("sockets", builder.import_local("socket", socket.FILE)))
    top.append(builder.let("themodel", builder.import_local("themodel", themodel.FILE)))
    top.append(builder.let("themodel_llvm", builder.import_local("themodel_llvm", themodel_llvm.FILE)))
    top.append(builder.let("inarybay_llvm", builder.import_local("inarybay_llvm", inarybay_llvm.FILE)))
    top.append(builder.let("protocol", builder.import_local("protocol", protocol.FILE)))
    const_function_library_module(builder, top, "postgres.client", "client", client_body, "protocol")
    return top


def client_body(builder):
    """The statements of `client`'s body (the imports lowered in, the protocol set up, the types, the error, the
    functions) and the names of the record it yields."""
    library_statements = [builder.let(name, builder.lower(builder.use(name))) for name in IMPORTS]

    # the protocol setup: its graph, codec, vector information objects, types and variant handles as host values
    def object_type(*path):
        return ("object", builder.lower(builder.field(builder.use(path[0]), *path[1:], "type")))

    spec = [
        ("graph", object_type("themodel_llvm", "graph")),
        ("codec", object_type("inarybay_llvm", "codec")),
        ("lists", ("map", object_type("themodel_llvm", "vector_information"))),
        ("types", ("map", "type")),
        ("variants", ("map", object_type("themodel", "variant"))),
    ]
    library_statements += const_argument(
        builder,
        "postgres.client",
        builder.field(builder.use("arg"), "argument"),
        ("record", spec),
        "protocol_setup",
        "setup",
    )
    setup = builder.use("protocol_setup")
    for name in ["i1", "u8", "i32", "usize", "void"]:
        library_statements.append(builder.let("type_" + name, builder.field(builder.use("lib"), name)))
    library_statements.append(
        builder.let("reader_error_type", builder.field(builder.use("inarybay_llvm"), "error", "type"))
    )
    library_statements.append(builder.let("graph", builder.field(setup, "graph")))
    library_statements.append(builder.let("codec", builder.field(setup, "codec")))
    for name in MODEL_TYPES:
        library_statements.append(
            builder.let("type_" + name, builder.call_method(builder.field(setup, "types"), "get", builder.string(name)))
        )
    for union, variant in VARIANTS:
        library_statements.append(
            builder.let(
                f"variant_{union}_{variant}",
                builder.call_method(builder.field(setup, "variants"), "get", builder.string(f"{union}_{variant}")),
            )
        )
    # the vecs: bytes (text and column values), the fields, the rows, the error fields
    for name, info in [
        ("buffer", builder.call_method_no_argument(builder.use("graph"), "bytes")),
        ("fields", builder.call_method(builder.field(setup, "lists"), "get", builder.string("fields"))),
        ("rows", builder.call_method(builder.field(setup, "lists"), "get", builder.string("rows"))),
        ("error_fields", builder.call_method(builder.field(setup, "lists"), "get", builder.string("error_fields"))),
    ]:
        library_statements.append(builder.let(name + "_vector_information", info))
        for part in ["type", "ref", "new"]:
            library_statements.append(
                builder.let(
                    f"{name}_{part}", builder.call_method_no_argument(builder.use(name + "_vector_information"), part)
                )
            )
        library_statements.append(builder.let(name, builder.use(name + "_type")))
    for name in ["bytes", "bytes_of", "socket", "socket_ref"]:
        library_statements.append(builder.let(name, builder.field(builder.use("sockets"), name)))
    # the error
    library_statements.append(
        builder.let(
            "error_declaration",
            builder.call(
                builder.field(builder.use("union"), "declare"),
                builder.tuple(*[builder.string(kind) for kind in ERROR_KINDS]),
            ),
        )
    )
    payloads = []
    for kind, fields in ERROR_KINDS.items():
        library_statements.append(
            builder.let(
                "error_payload_" + kind,
                builder.call(
                    builder.field(builder.use("lib"), "record"),
                    builder.record(*[entry(name, builder.use(type_name)) for name, type_name in fields]),
                ),
            )
        )
        payloads.append(entry(kind, builder.use("error_payload_" + kind)))
    library_statements.append(
        builder.let(
            "error_implementation",
            builder.call(
                builder.field(builder.use("union"), "implement"),
                builder.record(
                    entry("union", builder.field(builder.use("error_declaration"), "raw")),
                    entry("payloads", builder.record(*payloads)),
                ),
            ),
        )
    )
    library_statements.append(builder.let("error", builder.field(builder.use("error_implementation"), "type")))
    for kind in ERROR_KINDS:
        library_statements.append(
            builder.let(
                "error_" + kind,
                builder.call(
                    builder.field(builder.field(builder.use("error_implementation"), "make"), "get"),
                    builder.string(kind),
                ),
            )
        )
    # the connection: the owned socket; a received message; a result
    library_statements.append(builder.let("connection", builder.use("socket")))
    library_statements.append(builder.let("connection_ref", builder.use("socket_ref")))
    library_statements.append(
        builder.let(
            "message",
            builder.call(
                builder.field(builder.use("lib"), "record"),
                builder.record(entry("type", builder.use("type_u8")), entry("body", builder.use("buffer"))),
            ),
        )
    )
    library_statements.append(
        builder.let(
            "result",
            builder.call(
                builder.field(builder.use("lib"), "record"),
                builder.record(
                    entry("fields", builder.use("fields")),
                    entry("rows", builder.use("rows")),
                    entry("tag", builder.use("buffer")),
                ),
            ),
        )
    )
    functions = _functions(builder)
    for name, parameters, types, return_type, function_body in functions:
        library_statements.append(
            builder.let(
                name + "_function_type",
                builder.call(
                    builder.field(builder.use("lib"), "function_throws"),
                    builder.record(
                        entry("parameters", builder.tuple(*[builder.use(type_name) for type_name in types])),
                        entry("return_type", builder.use(return_type)),
                        entry("throws", builder.use("error")),
                    ),
                ),
            )
        )
        library_function_dependency(
            builder, library_statements, "lib", name, parameters, builder.use(name + "_function_type"), function_body
        )
    members = ["connection", "connection_ref", "bytes", "bytes_of", "result", "error", "graph", "codec"]
    members += [f"{name}_{part}" for name in ["buffer", "fields", "rows", "error_fields"] for part in ["ref", "new"]]
    members += ["buffer", "fields", "rows", "error_fields"]
    members += ["type_" + name for name in MODEL_TYPES] + [f"variant_{union}_{variant}" for union, variant in VARIANTS]
    members += [name for name, *_ in functions if name in ("connect", "query", "close")]
    return library_statements, members
