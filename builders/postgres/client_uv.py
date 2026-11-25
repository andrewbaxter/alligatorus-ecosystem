"""postgres_uv.atz: postgres.atz's client as coroutines on executor_uv.atz (llvm, Linux): the same protocol logic
(postgres_protocol.atz's messages, the same functions and results) generated from the same builder (client.py) over the
executor's streams instead of socket.atz's blocking calls. Nothing here schedules: an application spawns its own
tasks (`ex.task`), runs the executor and awaits these coroutines from its own, each by its `call`, a plain call in
the application's coroutine (`pg.query.call(conn, sql)`, which lends a borrowed argument for the await and moves an
owned one in).

The constant function `client(setup)` makes the client over the protocol `setup` (postgres_protocol.atz's `setup(())`,
re-exported here) and yields it as a record of constants: a module using it makes it at its top level,
`pg.client(pg.setup(()))` (the protocol is the argument for the reason postgres.atz's is).

Types:
- `conn` is the connection: an owned record `{stream, buf, state}` of the executor stream connected to the server
  (`ex.stream`, a pipe), its read buffer (8192 bytes: messages are read through it, so a read from the stream takes
  what the server has sent, many messages at once) and the buffer's state (a record: what of the buffer is unread,
  assigned through the connection's mutable borrow); dropping a connection closes its stream without a Terminate
  message. `conn_ref`/`conn_mut` are
  lifetimes.atz's borrows of it; the coroutines take `conn_mut`.
- Texts (the socket path, user, database, password, SQL) are borrowed byte vecs, `buf_ref`: `buf` is the owned byte
  vec (themodel_llvm's `bytes` vecinfo, the same vec as `ex.buf`; `buf_new(())` an empty one, `buf_mut` its mutable
  borrow), what text and column values come back as. The client copies what it sends: nothing is held past a call.
- `result`, the model's types and variants (`t_<Type>`, `v_<Union>_<variant>`), `graph`, `codec`, the vecs (`fields`,
  `rows`, `error_fields`, `columns`, `oids` and their `_ref`/`_mut`/`_new`) and the column constructors
  (`column_null`, `column_value`) are postgres.atz's.

Coroutines (each throws `error`; postgres.atz's functions, with the same messages, results and failures):
- `connect(l, path, user, database, password)` -> owned `conn` (`l` a borrowed loop handle, `ex.loop_ref`; texts
  `buf_ref`s): a fresh pipe of that loop (`ex.pipe_new(l)`) connected to the socket file `path` (`ex.pipe_connect`: a
  NUL byte in it, an empty one or one too long for `sockaddr_un` is
  `io {code: uv.e_inval}`, a missing file `uv.e_noent`), then the startup and authentication as postgres.atz's
  `connect`.
- `query(conn, sql)` -> `result`: the simple query protocol (postgres.atz's `query`).
- `query_params(conn, sql, types, params)` -> `result`: the extended query protocol (postgres.atz's
  `query_params`: `types` an `oids_ref`, `params` a `columns_ref`, both borrowed for the call; binary parameters and
  results).
- `close(conn)`: Terminate sent over the owned connection (taken), which is then dropped.
No call has a deadline: a server that stops answering leaves the awaiting task suspended until the connection is
dropped (an executor `run` ending with tasks left destroys them, which closes their streams).

`error` is postgres.atz's union but for `io {code}`: an executor status (an i64, a negated errno: `uv.e_eof` when
the server ends the stream inside a message, `uv.e_noent`, `uv.e_connrefused`, `uv.e_inval` from `connect`, ...).

Not done (as postgres.atz): SCRAM-SHA-256 and md5 authentication, TCP and TLS, named statements and portals, row
limits (`Execute` runs every row), text-format parameters or results in `query_params`, cancel requests, COPY,
notifications (a NotificationResponse is a `protocol` error), deadlines.
"""

from ..core import values
from ..source_builder import entry
from ..llvm.kit import Kit
from ..target_builder import library_coroutine_dependency, library_function_dependency, loc, xx
from ..uv import tasks
from . import client

FILE = "postgres_uv.atz"
# the connection's read buffer (bytes)
BUFFER_CAPACITY = 8192
# what of the read buffer is unread: from `start` up to `end`
BUFFER_STATE = [("start", "t_usize"), ("end", "t_usize")]


class Executor:
    """The executor I/O layer (postgres_uv.atz): the functions doing I/O are coroutines awaiting the executor's
    operations, the connection a record of its stream, read buffer and state. A failure code is the executor's i64
    status."""

    FILE = FILE
    LABEL = "postgres_uv.client"
    IMPORTS = ["ex", "uv", "lt", "values"]
    MEMBERS = ["conn_mut"]
    CONNECT_PARAMETERS = [("l", "loop_ref")]

    def __init__(self, builder):
        self.builder = builder
        self.kit = Kit(builder, 1)
        self.io = tasks.Io(builder, self.kit)

    def imports(self, top):
        builder = self.builder
        top.append(builder.let("uv", builder.import_local("uv", "libuv_1_52.atz")))
        top.append(builder.let("ex", builder.import_local("executor", "executor_uv.atz")))
        top.append(builder.let("lt", builder.import_local("lifetimes", "lifetimes.atz")))
        top.append(builder.let("values", builder.import_local("values", values.FILE)))

    def types(self, library_statements):
        """Binds `conn`, `conn_ref`, `conn_mut`, `conn_arg` (the connection parameter type of the coroutines), `text`
        (a text parameter: a borrowed byte vec), `span` (the byte slice `buf_of` copies) and `t_io`."""
        builder = self.builder
        use = builder.use
        let = builder.let
        # tasks.Io's awaits name the target `llvm`
        library_statements.append(let("llvm", use("lib")))
        library_statements.append(let("stream", builder.field(use("ex"), "stream")))
        library_statements.append(let("loop_ref", builder.field(use("ex"), "loop_ref")))
        library_statements.append(let("span", builder.field(use("ex"), "span")))
        library_statements.append(
            let(
                "t_state",
                builder.call(
                    builder.field(use("lib"), "record"),
                    builder.record(*[entry(name, use(type_name)) for name, type_name in BUFFER_STATE]),
                ),
            )
        )
        library_statements.append(
            let(
                "connection",
                builder.call(
                    builder.field(use("lib"), "record"),
                    builder.record(
                        entry("stream", use("stream")), entry("buf", use("buf")), entry("state", use("t_state"))
                    ),
                ),
            )
        )
        for part, borrow in [("conn_ref", "ref"), ("conn_mut", "mut")]:
            library_statements.append(
                let(
                    part,
                    builder.call(
                        builder.lower(builder.field(use("lt"), borrow)),
                        builder.record(
                            entry("xx", xx(builder)), entry("loc", loc(builder)), entry("type", use("connection"))
                        ),
                    ),
                )
            )
        library_statements.append(let("conn_arg", use("conn_mut")))
        library_statements.append(let("text", use("buffer_ref")))
        library_statements.append(let("t_io", use("type_i64")))

    def dependency(self, library_statements, name, parameters, function_type, body, io):
        (library_coroutine_dependency if io else library_function_dependency)(
            self.builder, library_statements, "lib", name, parameters, function_type, body
        )

    def call(self, name, *arguments):
        """The coroutine `name` awaited in place (its `call`: a borrow passed is lent for the await)."""
        builder = self.builder
        return builder.call(
            self.kit.lower_field(name, "call"), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def text_span(self, text):
        return client._slice(self.builder, text)

    def _failed(self, status):
        """Statement: the executor status binding `status` (an i64) thrown as `io` when it is an error."""
        kit = self.kit
        return kit.if_(kit.less(status, self.builder.number(0)), client._error(self.builder, "io", code=status))

    def write(self, connection, out):
        """Statements: the owned byte vec `out` moved into a write to the connection `s`'s stream (awaited)."""
        builder = self.builder
        kit = self.kit
        io = self.io
        return builder.sequence(
            builder.let("__wl", kit.number(builder.field(out, "len"), "type_usize")),
            builder.let(
                "__ws",
                io.await_operation(
                    io.executor_call(
                        "write_own",
                        builder.field(connection, "stream"),
                        client._move(builder, out),
                        builder.use("__wl"),
                    )
                ),
            ),
            self._failed(builder.use("__ws")),
        )

    def read_into(self, connection, destination, count):
        return self.call("read_into", connection, destination, count)

    def functions(self, function):
        """The layer's own functions: `conn_new(stream)` (the connection over a connected stream), `open(l, path)`
        (the connection to the socket file `path`, its pipe the loop `l`'s), `read_into(s, dst, n)` (`n` bytes pushed
        onto the byte vec `dst` from
        the connection's read buffer, refilled from the stream whenever it runs out)."""
        builder = self.builder
        kit = self.kit
        io = self.io
        use = builder.use

        def state_field(name):
            """The place of the field `name` of the connection `s`'s state."""
            return builder.field(builder.field(use("s"), "state"), name)

        def buffer_length(buffer):
            return kit.number(builder.field(buffer, "len"), "type_usize")

        function(
            "connection_new",
            False,
            ["st"],
            ["stream"],
            "connection",
            builder.return_(
                builder.module_builder.as_(
                    builder.record(
                        entry("stream", use("st")),
                        entry("buf", io.executor_call("buffer_new", kit.number(BUFFER_CAPACITY, "type_usize"))),
                        entry("state", builder.call(kit.lower_field("values", "zero"), kit.lower_use("t_state"))),
                    ),
                    kit.lower_use("connection"),
                )
            ),
        )
        function(
            "open",
            True,
            ["l", "path"],
            ["loop_ref", "text"],
            "connection",
            builder.let("ps", io.executor_call("pipe_new", use("l"))),
            builder.let("pr", io.pipe_connect(use("ps"), use("path"))),
            self._failed(use("pr")),
            builder.return_(client._call(builder, "connection_new", client._move(builder, use("ps")))),
        )
        function(
            "read_into",
            True,
            ["s", "dst", "n"],
            ["conn_arg", "buf_mut", "t_usize"],
            "type_void",
            kit.loop(
                "fill",
                kit.if_(kit.equal(buffer_length(use("dst")), use("n")), kit.break_("fill")),
                kit.if_(
                    kit.equal(state_field("start"), state_field("end")),
                    builder.let(
                        "got",
                        io.read(
                            builder.field(use("s"), "stream"),
                            builder.field(use("s"), "buf"),
                            kit.number(0, "type_usize"),
                            buffer_length(builder.field(use("s"), "buf")),
                        ),
                    ),
                    self._failed(use("got")),
                    kit.set(state_field("start"), kit.number(0, "type_usize")),
                    kit.set(state_field("end"), io.count(use("got"))),
                ),
                builder.let("want", kit.subtract(use("n"), buffer_length(use("dst")))),
                builder.let("take", kit.subtract(state_field("end"), state_field("start"))),
                kit.if_(kit.less(use("want"), use("take")), kit.set(use("take"), use("want"))),
                builder.let("from", state_field("start")),
                builder.call(
                    builder.field(use("dst"), "extend"),
                    builder.call(
                        builder.field(client._slice(builder, builder.field(use("s"), "buf")), "sub"),
                        builder.tuple(use("from"), kit.add(use("from"), use("take"))),
                    ),
                ),
                kit.set(state_field("start"), kit.add(use("from"), use("take"))),
            ),
        )


def module(builder):
    return client.module(builder, Executor)
