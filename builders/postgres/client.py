"""postgres.atz: a blocking PostgreSQL client for the llvm target (Linux) over socket.atz, speaking the protocol
of postgres_protocol.atz (inarybay_llvm.atz readers and writers over themodel_llvm.atz values): simple and
parameterized (extended protocol) queries over a Unix domain socket, trust or cleartext password authentication.
postgres_uv.atz (client_uv.py) is the same client as coroutines on executor_uv.atz, generated from this builder: the
protocol logic is written once here over an I/O layer (`Socket` here, `client_uv.Executor` there).

The constant function `client(setup)` makes the client (the types, the function dependencies) over the protocol
`setup` (postgres_protocol.atz's `setup(())`, re-exported here) and yields it as a record of constants: a module using
the client makes it at its top level, `postgres.client(postgres.setup(()))`. The protocol is the function's argument
so that it is set up at the call: a constant function's body is evaluated at its definition as far as it does not
depend on its argument, and a schema and its codec are host values lowered into the code using them, never
exported (as inarybay_llvm.atz's are).

Types:
- `connection` is the connection: socket.atz's owned `socket` (dropping a connection closes its socket without a
  Terminate message; only `connect` makes one: the socket layer adopts the descriptor), `connection_ref` the borrow the
  functions take (an owned connection passes as one). The backend key data (process id, cancellation key) is read and
  dropped.
- `bytes` is socket.atz's byte slice: what text is passed as (`bytes_of` its constructing type). `buffer` is the owned
  byte vec (themodel_llvm's `bytes` vector information) text and column values come back as and parameters are given as
  (`buffer_new(())` an empty one, `buffer_ref`/`buffer_mut` its borrows; the vec's own `push`/`extend` fill it).
- `result` is `{fields, rows, tag}`, the last statement's row description, rows and tag: the `Field`s of its
  RowDescription (an owned vec; empty for a statement without rows), its `DataRow`s (an owned vec, each `columns` a
  vec of `Column`: `null` or `value` holding the column's bytes: text from `query`, binary from `query_parameters`), the
  tag of its CommandComplete (`INSERT 0 2`, `SELECT 1`; empty for an empty query, which has no CommandComplete).
  A `Field` is `{name, table_oid, column, type_oid, type_len, type_mod, format}` (`format` 0 text, 1 binary).
- The vecs are each `<name>` (the owned vec type) with `<name>_ref`, `<name>_mut` and `<name>_new` (an empty one):
  `fields`, `rows`, `error_fields`, `columns` (a vec of `Column`: `query_parameters`'s parameters, a row's columns) and
  `oids` (a vec of i32: `query_parameters`'s parameter types).
- `column_null(())` and `column_value(value)` make a `Column` (`value` an owned `buffer`, moved into it): a parameter.
- The model's types are `type_<Type>` and the union variants `variant_<Union>_<variant>` (postgres_protocol.atz),
  `graph` its themodel_llvm graph (for `make`), `codec` its inarybay_llvm codec.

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
- `query_parameters((connection, sql, types, parameters))` -> `result`: one statement `sql` (bytes; `$1`, `$2`, ... its
  parameters) through the extended query protocol, the unnamed statement and portal, in one write: Parse (with `types`,
  an `oids_ref`: the parameter type oids in order, 0 leaving one to the server; fewer than the parameters leave the rest
  to it), Bind (`parameters`, a `columns_ref`: each parameter `null` or `value` of its bytes in the BINARY format of its
  type: big endian integers and floats, a bool one byte, text its UTF-8 bytes, bytea its bytes, ...; every result column
  requested in binary), Describe (the portal: its RowDescription, or NoData for a statement without rows), Execute
  (every row) and Sync; the messages are read until ReadyForQuery. Both vecs are borrowed for the call (the caller keeps
  them; they are written from in place, not copied). The result is `query`'s, its column values binary and its fields'
  `format` 1. A server error (at Parse, Bind: a parameter its type's receive function refuses, or Execute) is read to
  its ReadyForQuery (the server skips the rest up to Sync), so the connection stays usable, then thrown as `server`.
  More than 32767 types or parameters (the counts are Int16) is the codec's refusal, a `protocol` error, as is a body
  too long for the length field; nothing is sent then.
- `close(connection)`: sends Terminate over the owned connection `connection` (taken) and drops it.

`error` is a union (an llvm exception, `llvm.function_throws`):
- `io {code}`: a socket failure, `code` as socket.atz throws it (errno, a resolver code, 0 at the end of the stream);
- `protocol {type}`: a message the client cannot handle (an unexpected type byte, or a body its reader rejects),
  `type` its type byte;
- `auth {code}`: an authentication method this client does not do (`code` the Authentication code: 5 md5, 10 SASL,
  ...);
- `server {fields}`: an ErrorResponse: `fields` is the owned vec of its `ErrorField`s, each `field {code, value}`
  (severity 'S', SQLSTATE 'C', message 'M', ...) and the `end`; the error owns it, so it drops with the error
  wherever that goes (caught and dropped, or unwinding).

Received messages are dispatched by name over postgres_protocol.atz's `BACKEND` table (name -> type byte); a message
with a length under the header's own 4 bytes is a `protocol` error, as is sending a body too long for the Int32
length field (lengths are `usize`, converted at the length field). Frontend messages are framed into one byte vec
and written at once.

Not done by this client: SCRAM-SHA-256 and md5 authentication (both throw `authentication`), TCP and TLS connections
(Unix domain sockets only), named prepared statements and portals (every `query_parameters` parses its statement again),
row limits and PortalSuspended, text-format parameters or results in `query_parameters`, binary encoding or decoding of
values (the caller's: the bytes go as they are), cancel requests (the backend key data is dropped), COPY, and
asynchronous notifications (a NotificationResponse is a `protocol` error).
"""

from ..source_builder import entry
from ..model import inarybay_llvm, themodel, themodel_llvm
from ..net import socket
from ..target_builder import TargetLlvm, const_function_library_module, const_argument, library_function_dependency
from . import protocol

FILE = "postgres.atz"

_TARGET = TargetLlvm()
# the module-level imports the constant function's body lowers in (besides the I/O layer's)
IMPORTS = ["lib", "heap", "slice", "vec", "option", "union", "themodel", "themodel_llvm", "inarybay_llvm"]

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
# `type_io` is the I/O layer's failure code type
ERROR_KINDS = {
    "io": [("code", "type_io")],
    "protocol": [("type", "type_u8")],
    "authentication": [("code", "type_i32")],
    "server": [("fields", "error_fields")],
}
# the vecs (`<name>` the owned vec type, `<name>_ref`/`_mut`/`_new` its parts): the graph's bytes, then the protocol's
# lists (postgres_protocol.atz's `lists`)
VECS = ["buffer", *protocol.LISTS]
# the members every build yields (the I/O layer adds its own)
MEMBERS = ["connection", "connection_ref", "result", "error", "graph", "codec", "column_null", "column_value"]
MEMBERS += [f"{name}_{part}" for name in VECS for part in ["ref", "mut", "new"]] + VECS
MEMBERS += ["type_" + name for name in MODEL_TYPES] + [f"variant_{union}_{variant}" for union, variant in VARIANTS]
MEMBERS += ["connect", "query", "query_parameters", "close"]


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def _inarybay_field(builder, name):
    return builder.lower(builder.field(builder.use("inarybay_llvm"), name))


def _throw(builder, value):
    return builder.call(builder.lower(builder.field(builder.use("lib"), "throw")), value)


def _i32(builder, value):
    return builder.module_builder.as_(builder.number(value), _lower_use(builder, "type_i32"))


def _usize(builder, value):
    return builder.module_builder.as_(builder.number(value), _lower_use(builder, "type_usize"))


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


def _wire_length(builder, name, length, type_byte):
    """Statements binding `name` to the message length field (the protocol's Int32) of a body of `length` bytes (a
    `usize`) and the field's own 4: the one conversion of a length to the wire's Int32, a body too long for it (past
    2147483643 bytes) a `protocol` error over the message's type byte."""
    return [
        builder.if_only(
            builder.module_builder.operator_gt(length, builder.number(2147483643)),
            _error(builder, "protocol", type=type_byte),
        ),
        builder.let(
            name,
            builder.call(
                builder.field(builder.module_builder.operator_add(length, builder.number(4)), "wrap"),
                _lower_use(builder, "type_i32"),
            ),
        ),
    ]


def _body_length(builder, length_field):
    """The body length (a `usize`) of a received message's length field less its own 4 bytes, `length_field` (an `i32`,
    not negative: checked before): the one conversion of the wire's Int32 to a length, lossless there."""
    return builder.call(builder.field(length_field, "wrap"), _lower_use(builder, "type_usize"))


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
    """The message `prefix` written over `value` (a binding made before: the writer lends it, and an owned
    temporary's cleanup would stand between the writer's exception and the catch): a new owned byte vec; a writer's
    failure is a `protocol` error over the message's type byte (0 for the startup message)."""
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
    """The vec `value` (an expression) as a byte slice (the vec's slice)."""
    return builder.call(builder.field(value, "slice"), builder.tuple())


def _new_buffer(builder, name):
    return builder.let(name, builder.call(_lower_use(builder, "buffer_new"), builder.tuple()))


def _move(builder, value):
    return builder.call_method_no_argument(value, "move")


def _extend(builder, destination, source):
    """Statement: the bytes of the byte vec `source` pushed onto the byte vec `destination`."""
    return builder.call(builder.field(destination, "extend"), _slice(builder, source))


def _new_fields(builder):
    return builder.call(_lower_use(builder, "fields_new"), builder.tuple())


def _new_rows(builder):
    return builder.call(_lower_use(builder, "rows_new"), builder.tuple())


def _next_statement(builder):
    """In a result loop: if the previous statement's result set is `done`, the message starting this one replaces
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
    """Whether the type byte binding `type_byte` is the backend message `name`'s (protocol.BACKEND)."""
    return builder.equal(builder.use(type_byte), _u8(builder, protocol.BACKEND[name]))


def _frontend(builder, name):
    """The type byte of the frontend message `name` (protocol.FRONTEND)."""
    return _u8(builder, protocol.FRONTEND[name])


class Socket:
    """The blocking I/O layer (postgres.atz): socket.atz's calls, the connection its owned socket. A failure code is
    the socket layer's `i32`."""

    FILE = FILE
    LABEL = "postgres.client"
    IMPORTS = ["sockets"]
    MEMBERS = ["bytes", "bytes_of"]
    # the parameters `connect` takes before the texts, passed on to `open` ((name, type binding) pairs)
    CONNECT_PARAMETERS = []

    def __init__(self, builder):
        self.builder = builder

    def imports(self, top):
        builder = self.builder
        top.append(builder.let("sockets", builder.import_local("socket", socket.FILE)))

    def types(self, library_statements):
        """Binds `connection` (the owned connection), `connection_ref` (what the functions take),
        `connection_argument` (the connection parameter type of the functions doing I/O), `text` (a text parameter: a
        byte slice), `span` (the byte slice `buffer_of` copies) and `type_io`."""
        builder = self.builder
        for name in ["bytes", "bytes_of", "socket", "socket_ref"]:
            library_statements.append(builder.let(name, builder.field(builder.use("sockets"), name)))
        for name, of in [
            ("connection", "socket"),
            ("connection_ref", "socket_ref"),
            ("connection_argument", "socket_ref"),
        ]:
            library_statements.append(builder.let(name, builder.use(of)))
        for name in ["text", "span"]:
            library_statements.append(builder.let(name, builder.use("bytes")))
        library_statements.append(builder.let("type_io", builder.use("type_i32")))

    def dependency(self, library_statements, name, parameters, function_type, body, io):
        library_function_dependency(self.builder, library_statements, "lib", name, parameters, function_type, body)

    def call(self, name, *arguments):
        return _call(self.builder, name, *arguments)

    def text_span(self, text):
        return text

    def _io_rethrown(self, expr):
        """`expr`, a socket failure (an `i32`) rethrown as `io`."""
        builder = self.builder
        return builder.module_builder.try_catch_finally(
            expr,
            ("__io_error", _lower_use(builder, "type_i32"), _error(builder, "io", code=builder.use("__io_error"))),
            None,
        )

    def _socket_field(self, name, *arguments):
        builder = self.builder
        return builder.call(builder.lower(builder.field(builder.use("sockets"), name)), builder.tuple(*arguments))

    def write(self, connection, out):
        """Statement: the byte vec `out` written whole to the connection `connection`."""
        return self._io_rethrown(self._socket_field("write_all", connection, _slice(self.builder, out)))

    def read_into(self, connection, destination, count):
        """Statement: the next `count` (a usize) bytes from the connection `connection` into the fresh empty byte vec
        `destination`."""
        builder = self.builder
        return builder.sequence(
            builder.call(builder.field(destination, "zeroed"), count),
            self._io_rethrown(self._socket_field("read_exact", connection, destination, _usize(builder, 0), count)),
        )

    def functions(self, function):
        """The layer's own functions: `open(path)`, the connected socket."""
        builder = self.builder
        function(
            "open",
            True,
            ["path"],
            ["text"],
            "connection",
            builder.return_(
                builder.module_builder.labeled(
                    "__open",
                    self._io_rethrown(
                        builder.module_builder.return_to(
                            "__open",
                            builder.call(
                                builder.lower(builder.field(builder.use("sockets"), "unix_connect")),
                                builder.use("path"),
                            ),
                        )
                    ),
                )
            ),
        )


def _results(builder, io):
    """The body of `results(client_socket, extended)`: a query's messages read up to ReadyForQuery, returning the last
    statement's `result`; `extended` (an i1): the extended query protocol's, whose ParseComplete, BindComplete and
    NoData are passed over."""
    extended_arms = [
        (
            builder.if_else(builder.use("extended"), _is_message(builder, "type_byte", name), _i1(builder, False)),
            [builder.sequence()],
        )
        for name in ["parse_complete", "bind_complete", "no_data"]
    ]
    return [
        builder.let("fields", _new_fields(builder)),
        builder.let("rows", _new_rows(builder)),
        _new_buffer(builder, "tag"),
        # `done`: a statement's result set is complete (CommandComplete or EmptyQueryResponse); the next statement's
        # messages start over, so `result` is the last statement's
        builder.let("done", _i1(builder, False)),
        _message_loop(
            builder,
            io,
            "__receive",
            [
                *extended_arms,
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
                            _move(builder, builder.field(builder.use("row_description"), "fields")),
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
                            builder.use("tag"), _move(builder, builder.field(builder.use("command_complete"), "tag"))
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
                        io.call("drain", builder.use("client_socket")),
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
    ]


def _message_loop(builder, io, label, arms, otherwise):
    """A loop receiving messages into `received` (`{type, body}`), its type byte as `type_byte`, dispatching on it:
    `arms` is (backend message name or i1 condition, statements) pairs, `otherwise` the statements for any other
    type."""
    dispatch = otherwise
    for key, statements in reversed(arms):
        condition = _is_message(builder, "type_byte", key) if isinstance(key, str) else key
        dispatch = builder.if_else(condition, builder.sequence(*statements), dispatch)
    return builder.module_builder.labeled(
        label,
        builder.foreach(
            builder.lower(builder.field(builder.use("lib"), "loop")),
            "_",
            builder.sequence(
                builder.let("received", io.call("receive", builder.use("client_socket"))),
                builder.let("type_byte", builder.field(builder.use("received"), "type")),
                dispatch,
            ),
        ),
    )


def _send(builder, io, *frames):
    """Statements: the frontend messages `frames` ((name, body: a byte vec binding)) framed into one byte vec and
    written to the connection `client_socket` at once."""
    return [
        _new_buffer(builder, "__out"),
        *[_call(builder, "frame", builder.use("__out"), _frontend(builder, name), body) for name, body in frames],
        io.call("flush", builder.use("client_socket"), _move(builder, builder.use("__out"))),
    ]


def _empty(builder):
    """A new empty byte vec (an empty name)."""
    return builder.call(_lower_use(builder, "buffer_new"), builder.tuple())


def _text(builder, io, name):
    """The text parameter `name` copied into a new owned byte vec."""
    return _call(builder, "buffer_of", io.text_span(builder.use(name)))


def _functions(builder, io):
    """(name, does I/O, parameter names, parameter type bindings, result type binding, body) of the function
    dependencies; those doing I/O are the layer's (coroutines on the executor)."""
    functions = []

    def function(name, does_io, parameters, types, return_type, *statements):
        functions.append((name, does_io, parameters, types, return_type, builder.sequence(*statements)))

    # buffer_of(source): the bytes of the slice `source` as a new owned vec
    function(
        "buffer_of",
        False,
        ["source"],
        ["span"],
        "buffer",
        _new_buffer(builder, "buffer"),
        builder.call(builder.field(builder.use("buffer"), "extend"), builder.use("source")),
        builder.return_(_move(builder, builder.use("buffer"))),
    )
    # frame(out, type, body): the header (the type byte and the length counting itself and the body), then the body,
    # pushed onto `out`
    function(
        "frame",
        False,
        ["out", "type", "body"],
        ["buffer_mut", "type_u8", "buffer_ref"],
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
        _extend(builder, builder.use("out"), builder.use("header_bytes")),
        _extend(builder, builder.use("out"), builder.use("body")),
    )
    io.functions(function)
    # flush(client_socket, out): the owned byte vec `out` written to the connection
    function(
        "flush",
        True,
        ["client_socket", "out"],
        ["connection_argument", "buffer"],
        "type_void",
        io.write(builder.use("client_socket"), builder.use("out")),
    )
    # send_startup(client_socket, user, database): the startup message, its length prefix without a type byte
    function(
        "send_startup",
        True,
        ["client_socket", "user", "database"],
        ["connection_argument", "text", "text"],
        "type_void",
        builder.let(
            "startup_value",
            builder.module_builder.as_(
                builder.record(
                    entry("user", _text(builder, io, "user")), entry("database", _text(builder, io, "database"))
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
        _extend(builder, builder.use("header_bytes"), builder.use("body")),
        io.call("flush", builder.use("client_socket"), _move(builder, builder.use("header_bytes"))),
    )
    # receive(client_socket): the next message: its type byte and its body (the bytes after the header); a length under
    # the header's own 4 is a protocol error, exactly 4 an empty body
    function(
        "receive",
        True,
        ["client_socket"],
        ["connection_argument"],
        "message",
        _new_buffer(builder, "header_bytes"),
        io.read_into(builder.use("client_socket"), builder.use("header_bytes"), _usize(builder, 5)),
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
            io.read_into(builder.use("client_socket"), builder.use("body"), builder.use("body_length")),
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
        False,
        ["body", "type"],
        ["buffer_ref", "type_u8"],
        "error_fields",
        builder.let("response", _read(builder, "fields", builder.use("body"), builder.use("type"))),
        builder.return_(_move(builder, builder.field(builder.use("response"), "fields"))),
    )
    # drain(client_socket): the messages up to the next ReadyForQuery, dropped (after an ErrorResponse)
    function(
        "drain",
        True,
        ["client_socket"],
        ["connection_argument"],
        "type_void",
        _message_loop(
            builder,
            io,
            "__drain",
            [("ready_for_query", [builder.module_builder.return_label("__drain")])],
            builder.sequence(),
        ),
    )
    # connect
    function(
        "connect",
        True,
        [*[name for name, _ in io.CONNECT_PARAMETERS], "path", "user", "database", "password"],
        [*[type_name for _, type_name in io.CONNECT_PARAMETERS], "text", "text", "text", "text"],
        "connection",
        builder.let(
            "client_socket",
            io.call("open", *[builder.use(name) for name, _ in io.CONNECT_PARAMETERS], builder.use("path")),
        ),
        io.call("send_startup", builder.use("client_socket"), builder.use("user"), builder.use("database")),
        _message_loop(
            builder,
            io,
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
                                            builder.record(entry("password", _text(builder, io, "password"))),
                                            _lower_use(builder, "type_Password"),
                                        ),
                                    ),
                                    builder.let(
                                        "password_bytes",
                                        _write(
                                            builder,
                                            "password",
                                            builder.use("password_value"),
                                            _frontend(builder, "password"),
                                        ),
                                    ),
                                    *_send(builder, io, ("password", builder.use("password_bytes"))),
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
    # query: the simple query protocol
    function(
        "results",
        True,
        ["client_socket", "extended"],
        ["connection_argument", "type_i1"],
        "result",
        *_results(builder, io),
    )
    function(
        "query",
        True,
        ["client_socket", "sql"],
        ["connection_argument", "text"],
        "result",
        builder.let(
            "query_value",
            builder.module_builder.as_(
                builder.record(entry("query", _text(builder, io, "sql"))), _lower_use(builder, "type_Query")
            ),
        ),
        builder.let("query_bytes", _write(builder, "query", builder.use("query_value"), _frontend(builder, "query"))),
        *_send(builder, io, ("query", builder.use("query_bytes"))),
        builder.return_(io.call("results", builder.use("client_socket"), _i1(builder, False))),
    )
    # query_parameters: the extended query protocol, the unnamed statement and portal, binary parameters and results
    function(
        "query_parameters",
        True,
        ["client_socket", "sql", "types", "parameters"],
        ["connection_argument", "text", "oids_ref", "columns_ref"],
        "result",
        builder.let(
            "parse_value",
            builder.module_builder.as_(
                builder.record(entry("name", _empty(builder)), entry("query", _text(builder, io, "sql"))),
                _lower_use(builder, "type_Parse"),
            ),
        ),
        builder.let("parse_bytes", _write(builder, "parse", builder.use("parse_value"), _frontend(builder, "parse"))),
        builder.let(
            "parse_types_bytes", _write(builder, "parse_types", builder.use("types"), _frontend(builder, "parse"))
        ),
        _extend(builder, builder.use("parse_bytes"), builder.use("parse_types_bytes")),
        builder.let(
            "bind_value",
            builder.module_builder.as_(
                builder.record(entry("portal", _empty(builder)), entry("statement", _empty(builder))),
                _lower_use(builder, "type_Bind"),
            ),
        ),
        builder.let("bind_bytes", _write(builder, "bind", builder.use("bind_value"), _frontend(builder, "bind"))),
        builder.let(
            "bind_parameters_bytes",
            _write(builder, "bind_parameters", builder.use("parameters"), _frontend(builder, "bind")),
        ),
        _extend(builder, builder.use("bind_bytes"), builder.use("bind_parameters_bytes")),
        builder.let(
            "describe_value",
            builder.module_builder.as_(
                builder.record(entry("kind", _u8(builder, protocol.DESCRIBE_PORTAL)), entry("name", _empty(builder))),
                _lower_use(builder, "type_Describe"),
            ),
        ),
        builder.let(
            "describe_bytes", _write(builder, "describe", builder.use("describe_value"), _frontend(builder, "describe"))
        ),
        builder.let(
            "execute_value",
            builder.module_builder.as_(
                builder.record(entry("portal", _empty(builder)), entry("max_rows", _i32(builder, 0))),
                _lower_use(builder, "type_Execute"),
            ),
        ),
        builder.let(
            "execute_bytes", _write(builder, "execute", builder.use("execute_value"), _frontend(builder, "execute"))
        ),
        _new_buffer(builder, "sync"),
        *_send(
            builder,
            io,
            ("parse", builder.use("parse_bytes")),
            ("bind", builder.use("bind_bytes")),
            ("describe", builder.use("describe_bytes")),
            ("execute", builder.use("execute_bytes")),
            ("sync", builder.use("sync")),
        ),
        builder.return_(io.call("results", builder.use("client_socket"), _i1(builder, True))),
    )
    # close
    function(
        "close",
        True,
        ["client_socket"],
        ["connection"],
        "type_void",
        _new_buffer(builder, "empty"),
        *_send(builder, io, ("terminate", builder.use("empty"))),
    )
    return functions


def module(builder, io_layer=Socket):
    top = []
    io = io_layer(builder)
    _TARGET.imports(builder, top, heap=True, libraries=("slice", "vec", "option", "union"))
    io.imports(top)
    top.append(builder.let("themodel", builder.import_local("themodel", themodel.FILE)))
    top.append(builder.let("themodel_llvm", builder.import_local("themodel_llvm", themodel_llvm.FILE)))
    top.append(builder.let("inarybay_llvm", builder.import_local("inarybay_llvm", inarybay_llvm.FILE)))
    top.append(builder.let("protocol", builder.import_local("protocol", protocol.FILE)))
    const_function_library_module(
        builder, top, io.LABEL, "client", lambda body_builder: client_body(body_builder, io), "protocol"
    )
    return top


def client_body(builder, io):
    """The statements of `client`'s body over the I/O layer `io` (the imports lowered in, the protocol set up, the
    types, the error, the functions) and the names of the record it yields."""
    library_statements = [builder.let(name, builder.lower(builder.use(name))) for name in IMPORTS + io.IMPORTS]

    # the protocol setup: its graph, codec, vector informations, types and variant handles as host values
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
        builder, io.LABEL, builder.field(builder.use("arg"), "argument"), ("record", spec), "protocol_setup", "setup"
    )
    setup = builder.use("protocol_setup")
    for name in ["i1", "u8", "i32", "i64", "usize", "void"]:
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
    for name in ["null", "value"]:
        library_statements.append(
            builder.let(
                "column_" + name,
                builder.call_method(builder.use("graph"), "constructor", builder.use("variant_Column_" + name)),
            )
        )
    # the vecs: bytes (text and column values), then the protocol's lists
    vectors = [("buffer", builder.call_method_no_argument(builder.use("graph"), "bytes"))]
    vectors += [
        (name, builder.call_method(builder.field(setup, "lists"), "get", builder.string(name)))
        for name in protocol.LISTS
    ]
    for name, vector_information in vectors:
        library_statements.append(builder.let(name + "_vector_information", vector_information))
        for part in ["type", "ref", "mut", "new"]:
            library_statements.append(
                builder.let(
                    f"{name}_{part}", builder.call_method_no_argument(builder.use(name + "_vector_information"), part)
                )
            )
        library_statements.append(builder.let(name, builder.use(name + "_type")))
    io.types(library_statements)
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
    # a received message; a result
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
    for name, does_io, parameters, types, return_type, function_body in _functions(builder, io):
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
        io.dependency(
            library_statements, name, parameters, builder.use(name + "_function_type"), function_body, does_io
        )
    return library_statements, MEMBERS + io.MEMBERS
