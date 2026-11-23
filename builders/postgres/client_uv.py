"""postgres-uv.atz: postgres.atz's client as coroutines on executor-uv.atz (llvm, Linux): the same protocol logic
(postgres-proto.atz's messages, the same functions and results) generated from the same builder (client.py) over the
executor's streams instead of socket.atz's blocking calls. Nothing here schedules: an application spawns its own
tasks (`ex.task`), runs the executor and awaits these coroutines from its own, each by its `call`, a plain call in
the application's coroutine (`pg.query.call(conn, sql)`, which lends a borrowed argument for the await and moves an
owned one in).

The constant function `client(setup)` makes the client over the protocol `setup` (postgres-proto.atz's `setup(())`,
re-exported here) and yields it as a record of constants: a module using it makes it at its top level,
`pg.client(pg.setup(()))` (the protocol is the argument for the reason postgres.atz's is).

Types:
- `conn` is the connection: an owned record `{stream, buf, state}` of the executor stream connected to the server
  (`ex.stream`, a pipe), its read buffer (8192 bytes: messages are read through it, so a read from the stream takes
  what the server has sent, many messages at once) and the buffer's state (a box-llvm.atz box: what of the buffer is
  unread); dropping a connection closes its stream without a Terminate message. `conn_ref`/`conn_mut` are
  lifetimes.atz's borrows of it; the coroutines take `conn_mut`.
- Texts (the socket path, user, database, password, SQL) are borrowed byte vecs, `buf_ref`: `buf` is the owned byte
  vec (themodel-llvm's `bytes` vecinfo, the same vec as `ex.buf`; `buf_new(())` an empty one, `buf_mut` its mutable
  borrow), what text and column values come back as. The client copies what it sends: nothing is held past a call.
- `result`, the model's types and variants (`t_<Type>`, `v_<Union>_<variant>`), `graph`, `codec`, the vecs (`fields`,
  `rows`, `error_fields`, `columns`, `oids` and their `_ref`/`_mut`/`_new`) and the column constructors
  (`column_null`, `column_value`) are postgres.atz's.

Coroutines (each throws `error`; postgres.atz's functions, with the same messages, results and failures):
- `connect(path, user, database, password)` -> owned `conn` (`buf_ref`s): a fresh pipe (`ex.pipe_new()`) connected
  to the socket file `path` (`ex.pipe_connect`: a NUL byte in it, an empty one or one too long for `sockaddr_un` is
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
from ..eco_mb import p
from ..llvm.kit import Kit
from ..memory import box
from ..target_mb import lib_coro_dep, lib_func_dep, loc, xx
from ..uv import tasks
from . import client

FILE = "postgres-uv.atz"
# the connection's read buffer (bytes)
CAP = 8192
# what of the read buffer is unread: from `start` up to `end`
STATE = [("start", "t_usize"), ("end", "t_usize")]


class Executor:
    """The executor I/O layer (postgres-uv.atz): the functions doing I/O are coroutines awaiting the executor's
    operations, the connection a record of its stream, read buffer and state. A failure code is the executor's i64
    status."""

    FILE = FILE
    LABEL = "postgres_uv.client"
    IMPORTS = ["ex", "uv", "box", "lt", "values"]
    MEMBERS = ["conn_mut"]

    def __init__(self, e):
        self.e = e
        self.k = Kit(e, 1)
        self.io = tasks.Io(e, self.k)

    def imports(self, top):
        e = self.e
        top.append(e.let("uv", e.import_local("uv", "libuv-1.52.atz")))
        top.append(e.let("ex", e.import_local("executor", "executor-uv.atz")))
        top.append(e.let("box", e.import_local("box", box.FILES[box.BOX])))
        top.append(e.let("lt", e.import_local("lifetimes", "lifetimes.atz")))
        top.append(e.let("values", e.import_local("values", values.FILE)))

    def types(self, x):
        """Binds `conn`, `conn_ref`, `conn_mut`, `conn_arg` (the connection parameter type of the coroutines), `text`
        (a text parameter: a borrowed byte vec), `span` (the byte slice `buf_of` copies) and `t_io`."""
        e = self.e
        v = e.v
        let = e.let
        # tasks.Io's awaits name the target `llvm`
        x.append(let("llvm", v("lib")))
        x.append(let("stream", e.fld(v("ex"), "stream")))
        x.append(let("span", e.fld(v("ex"), "span")))
        x.append(let("t_state", e.call(e.fld(v("lib"), "record"), e.rec(*[p(n, v(t_)) for n, t_ in STATE]))))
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
                    part,
                    e.call(e.lower(e.fld(v("lt"), fn)), e.rec(p("xx", xx(e)), p("loc", loc(e)), p("type", v("conn")))),
                )
            )
        x.append(let("conn_arg", v("conn_mut")))
        x.append(let("text", v("buf_ref")))
        x.append(let("t_io", v("t_i64")))

    def dep(self, x, name, params, fn_t, body, io):
        (lib_coro_dep if io else lib_func_dep)(self.e, x, "lib", name, params, fn_t, body)

    def call(self, name, *args):
        """The coroutine `name` awaited in place (its `call`: a borrow passed is lent for the await)."""
        e = self.e
        return e.call(self.k.lof(name, "call"), args[0] if len(args) == 1 else e.tup(*args))

    def text_span(self, text):
        return client._slice(self.e, text)

    def _failed(self, status):
        """Statement: the executor status binding `status` (an i64) thrown as `io` when it is an error."""
        k = self.k
        return k.if_(k.lt(status, self.e.n(0)), client._err(self.e, "io", code=status))

    def write(self, s, out):
        """Statements: the owned byte vec `out` moved into a write to the connection `s`'s stream (awaited)."""
        e = self.e
        k = self.k
        io = self.io
        return e.seq(
            e.let("__wl", k.num(e.fld(out, "len"), "t_usize")),
            e.let("__ws", io.await_op(io.ex("write_own", e.fld(s, "stream"), client._move(e, out), e.v("__wl")))),
            self._failed(e.v("__ws")),
        )

    def read_into(self, s, dst, n):
        return self.call("read_into", s, dst, n)

    def fns(self, fn):
        """The layer's own functions: `conn_new(stream)` (the connection over a connected stream), `open(path)` (the
        connection to the socket file `path`), `read_into(s, dst, n)` (`n` bytes pushed onto the byte vec `dst` from
        the connection's read buffer, refilled from the stream whenever it runs out)."""
        e = self.e
        k = self.k
        io = self.io
        v = e.v

        def st(name):
            """The place of the field `name` of the connection `s`'s state (in its box)."""
            return e.fld(e.call(e.fld(e.fld(v("s"), "state"), "get"), e.tup()), name)

        def blen(b):
            return k.num(e.fld(b, "len"), "t_usize")

        fn(
            "conn_new",
            False,
            ["st"],
            ["stream"],
            "conn",
            e.ret(
                e.mb.as_(
                    e.rec(
                        p("stream", v("st")),
                        p("buf", io.ex("buf_new", k.num(CAP, "t_usize"))),
                        p("state", e.call(k.lo("state_new"), e.call(k.lof("values", "zero"), k.lo("t_state")))),
                    ),
                    k.lo("conn"),
                )
            ),
        )
        fn(
            "open",
            True,
            ["path"],
            ["text"],
            "conn",
            e.let("ps", io.ex("pipe_new", e.tup())),
            e.let("pr", io.pipe_connect(v("ps"), v("path"))),
            self._failed(v("pr")),
            e.ret(client._call(e, "conn_new", client._move(e, v("ps")))),
        )
        fn(
            "read_into",
            True,
            ["s", "dst", "n"],
            ["conn_arg", "buf_mut", "t_usize"],
            "t_void",
            k.loop(
                "fill",
                k.if_(k.eq(blen(v("dst")), v("n")), k.brk("fill")),
                k.if_(
                    k.eq(st("start"), st("end")),
                    e.let(
                        "got",
                        io.read(
                            e.fld(v("s"), "stream"),
                            e.fld(v("s"), "buf"),
                            k.num(0, "t_usize"),
                            blen(e.fld(v("s"), "buf")),
                        ),
                    ),
                    self._failed(v("got")),
                    k.set(st("start"), k.num(0, "t_usize")),
                    k.set(st("end"), io.count(v("got"))),
                ),
                e.let("want", k.sub(v("n"), blen(v("dst")))),
                e.let("take", k.sub(st("end"), st("start"))),
                k.if_(k.lt(v("want"), v("take")), k.set(v("take"), v("want"))),
                e.let("from", st("start")),
                e.call(
                    e.fld(v("dst"), "extend"),
                    e.call(
                        e.fld(client._slice(e, e.fld(v("s"), "buf")), "sub"),
                        e.tup(v("from"), k.add(v("from"), v("take"))),
                    ),
                ),
                k.set(st("start"), k.add(v("from"), v("take"))),
            ),
        )


def module(e):
    return client.module(e, Executor)
