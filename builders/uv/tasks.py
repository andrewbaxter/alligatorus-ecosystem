"""What an llvm app on executor-uv.atz builds the same way: the imports, coroutines with their checked spawns, the
awaits and stdout writes.

An operation that refers to a resource the caller owns (a stream, a file, a buffer) is awaited as a pending value
that holds level references to them: one lifetime set (`io`, lifetimes.atz) per app, the resources referenced at
level 0 (`L0_stream`, `L0_buf`, `L0_file`) and the pending values owned at level 1 (destructor.leveled), so a
resource cannot be dropped, moved or reassigned while an operation on it is pending (a compile error); a pending
value dropped unawaited releases its operation. The shapes (`PENDING`): `read` (stream, buffer), `accept` (listener,
client), `file` (file), `fread` (file, buffer)."""

from ..eco_mb import p


# (shape, [(field, resource)]): every pending value also holds its operation, `o`.
PENDING = [
    ("read", [("s", "stream"), ("b", "buf")]),
    ("accept", [("s", "stream"), ("c", "stream")]),
    ("file", [("f", "file")]),
    ("fread", [("f", "file"), ("b", "buf")]),
]


def bind_libs(e, k, top):
    """libc as `c`, libuv as `uv`, the executor as `ex` (after `Kit.bind` and the module `ll`), the lifetime set,
    the level references and the pending shapes with their await functions (`pd_<shape>_ready`/`_take`)."""
    v = e.v
    top.append(e.let("c", e.import_local("libc", "libc-2.42.atz")))
    top.append(e.let("uv", e.import_local("uv", "libuv-1.52.atz")))
    top.append(e.let("ex", e.import_local("executor", "executor-uv.atz")))
    top.append(e.let("lifetimes", e.import_local("lifetimes", "lifetimes.atz")))
    top.append(e.let("destructor", e.import_local("destructor", "destructor.atz")))
    top.append(e.let("io_set", e.call(e.fld(v("lifetimes"), "set"), e.rec(p("name", e.s("io")), p("count", e.n(2))))))
    for res, under in [("stream", e.fld(v("ex"), "stream_raw")), ("buf", v("t_pu8")), ("file", v("t_i32"))]:
        top.append(
            e.let(
                "L0_" + res,
                e.call(
                    e.fld(v("lifetimes"), "at"),
                    e.rec(p("set", v("io_set")), p("index", e.n(0)), p("under", under)),
                ),
            )
        )
    for shape, fields in PENDING:
        rec_fields = [p(f, v("L0_" + res)) for f, res in fields] + [p("o", e.fld(v("ex"), "op_raw"))]
        top.append(e.let("pd_" + shape + "_rec", e.call(k.llvm("record"), e.rec(*rec_fields))))
        top.append(
            e.let(
                "pd_" + shape + "_r",
                e.call(
                    e.fld(v("destructor"), "type"),
                    e.rec(
                        p("under", v("pd_" + shape + "_rec")),
                        p("destroy", e.stage(k.lib("ex", "raw_release", e.fld(v("self"), "o")))),
                    ),
                ),
            )
        )
        top.append(e.let("pd_" + shape + "_own", e.fld(v("pd_" + shape + "_r"), "own")))
        top.append(e.let("pd_" + shape + "_ref", e.fld(v("pd_" + shape + "_r"), "ref")))
        top.append(
            e.let(
                "pd_" + shape,
                e.fld(
                    e.call(
                        e.fld(v("destructor"), "leveled"),
                        e.rec(
                            p("type", e.fld(v("pd_" + shape + "_r"), "type")),
                            p("set", v("io_set")),
                            p("level", e.n(1)),
                        ),
                    ),
                    "type",
                ),
            )
        )
        for fn, export, ret in [("ready", "raw_ready", "t_i1"), ("take", "raw_take", "t_i64")]:
            k.dep(
                top,
                "pd_" + shape + "_" + fn,
                ["q"],
                ["pd_" + shape + "_ref"],
                ret,
                k.ret(k.lib("ex", export, e.fld(v("q"), "o"))),
            )


def coro(e, k, top, name, params, fn_t, body, spawned=True):
    """The coroutine `name` (module `ll`) over its parameter names, its type binding `fn_t` and its body; when
    `spawned`, its checked spawn (`ex.task`) as `<name>_spawn`."""
    top.append(
        e.let(
            name,
            e.call(
                k.llvm("coro_fn"),
                e.rec(
                    p("mod", e.v("ll")),
                    p("name", e.s(name)),
                    p("params", e.tup(*[e.s(pn) for pn in params])),
                    p("ty", e.v(fn_t)),
                    p("body", e.stage(body)),
                ),
            ),
        )
    )
    if spawned:
        top.append(e.let(name + "_spawn", e.call(e.fld(e.v("ex"), "task"), e.v(name))))


def spawn(e, k, name, *args):
    """Spawns the coroutine `name` on `args`: its frame by value (`new`), moved into a task."""
    return k.call(name + "_spawn", e.call(k.lof(name, "new"), e.tup(*args) if len(args) != 1 else args[0]))


class Io:
    """Executor calls and awaits in coroutine bodies."""

    def __init__(self, e, k):
        self.e = e
        self.k = k

    def ex(self, name, *args):
        return self.k.lib("ex", name, *args)

    def _await(self, ready, take, pending):
        e = self.e
        k = self.k
        return e.call(e.call(k.lof("llvm", "await_fn"), e.rec(p("resume", ready), p("result", take))), pending)

    def await_op(self, op):
        """Awaits an owned operation (an `ex.op`: `sleep`, `write`, ...; a temporary, or a binding's `.move()`): its
        i64 result."""
        k = self.k
        return self._await(k.lof("ex", "op_ready"), k.lof("ex", "op_value"), op)

    def await_pending(self, shape, op, **resources):
        """Awaits the raw operation `op` as the pending value of `shape` over `resources` (field: owned binding,
        each referenced at level 0 while it is pending): its i64 result."""
        k = self.k
        return self._await(
            k.lo("pd_" + shape + "_ready"), k.lo("pd_" + shape + "_take"), self.pending(shape, op, **resources)
        )

    def level(self, name, resource):
        """Statement: the owned binding `name` (a `resource`: stream, buf, file) takes level 0 here, where it is
        bound (a level is assigned once, so not first inside a loop or a branch that may not run)."""
        e = self.e
        return e.let("_" + name + "_lv", e.mb.as_(e.v(name), self.k.lo("L0_" + resource)))

    def pending(self, shape, op, **resources):
        """The pending value of `shape` over `resources` holding the raw operation `op` (owned at level 1)."""
        e = self.e
        k = self.k
        res = dict(PENDING)[shape]
        fields = [p(f, e.mb.as_(resources[f], k.lo("L0_" + r))) for f, r in res] + [p("o", op)]
        return e.mb.as_(e.mb.as_(e.rec(*fields), k.lo("pd_" + shape + "_own")), k.lo("pd_" + shape))

    def read(self, stream, buf, at, len_):
        """Reads up to `len_` bytes from `stream` into `buf` (an `ex.buf`) at `at`: the byte count, `uv.e_eof` or an
        error."""
        return self.await_pending("read", self.ex("read", stream, buf, at, len_), s=stream, b=buf)

    def accept(self, listener, client):
        """Accepts a connection of `listener` into `client` (a fresh stream): 0 or an error."""
        return self.await_pending("accept", self.ex("accept", listener, client), s=listener, c=client)

    def fstat(self, file):
        return self.await_pending("file", self.ex("fs_fstat", file), f=file)

    def fwrite(self, file, data, len_, offset):
        return self.await_pending("file", self.ex("fs_write", file, data, len_, offset), f=file)

    def fread(self, file, buf, at, len_, offset):
        return self.await_pending("fread", self.ex("fs_read", file, buf, at, len_, offset), f=file, b=buf)

    def stdout_buf(self, buf, at, len_):
        """Writes `len_` bytes of `buf` (an `ex.buf`) from `at` to stdout (awaited)."""
        return self.await_op(self.ex("stdout_buf", buf, at, len_))

    def stdout(self, ptr, len_):
        """Writes `len_` bytes at `ptr` to stdout (awaited)."""
        return self.await_op(self.ex("stdout_write", ptr, len_))

    def print_(self, text):
        """Writes the text dependency `text` to stdout (awaited)."""
        k = self.k
        return self.stdout(k.cstr(text), k.lib("c", "strlen", k.cstr(text)))
