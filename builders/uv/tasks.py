"""What an llvm app on executor-uv.atz builds the same way: the imports, coroutines with their checked spawns, the
awaits and stdout writes."""

from ..eco_mb import p


def bind_libs(e, k, top):
    """libc as `c` and glibc's own part as `c_linux` (signals, pipes), libuv as `uv`, the executor as `ex` (after
    `Kit.bind` and the module `ll`)."""
    top.append(e.let("c", e.import_local("libc", "libc-2.42.atz")))
    top.append(e.let("c_linux", e.import_local("libc_linux", "libc-linux.atz")))
    top.append(e.let("uv", e.import_local("uv", "libuv-1.52.atz")))
    top.append(e.let("ex", e.import_local("executor", "executor-uv.atz")))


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


def frame_ptrs(e, k, top, names):
    """Module-level lets `<name>_frame_p`: the pointer type of the frame of each coroutine `name` (bound before),
    what `Io.await_co` awaits it through."""
    for name in names:
        top.append(e.let(name + "_frame_p", e.call(k.llvm("ptr"), e.fld(e.v(name), "frame_t"))))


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
        return self._await(k.lof("ex", "op_ready"), k.lof("ex", "op_take"), op)

    def await_pending(self, name, pending):
        """Awaits the pending value an executor constructor `name` made (`read`, `read_within`, `accept`,
        `event_wait`, `fs_read`, `fs_realpath`; a temporary, or a binding's `.move()`): its i64 result."""
        k = self.k
        return self._await(k.lof("ex", name + "_ready"), k.lof("ex", name + "_take"), pending)

    def remaining(self, dl):
        """What is left until the absolute executor time `dl` (u64 milliseconds, `ex.now()`'s): 0 past it, so a wait
        given it times out at once."""
        e = self.e
        k = self.k
        now = self.ex("now", e.tup())
        return e.if_else(k.ge(now, dl), k.num(0, "t_u64"), k.sub(dl, now))

    def await_co(self, name, *args):
        """The coroutine `name` (a module-level binding, `<name>_frame_p` its frame pointer type: `frame_ptrs`)
        awaited on `args`: a `new` frame awaited in place, its result."""
        e = self.e
        k = self.k
        fr = "__" + name
        label = "__aw_" + name
        return e.mb.labeled(
            label,
            e.seq(
                e.let(fr, e.call(k.lof(name, "new"), e.tup(*args))),
                e.mb.return_to(
                    label,
                    e.call(
                        k.lof(name, "await"),
                        e.call(k.lof("llvm", "addr_of"), e.rec(p("value", e.v(fr)), p("to", k.lo(name + "_frame_p")))),
                    ),
                ),
            ),
        )

    def base(self, buf):
        """The bytes of `buf` (an `ex.buf`), a plain pointer: for libc, while the buffer is bound."""
        return self.ex("buf_base", buf)

    def event_wait(self, event):
        """Waits for `event` (an `ex.event`) to be set: 0, or `uv.e_busy` while another wait on it is pending."""
        return self.await_pending("event_wait", self.ex("event_wait", event))

    def open(self, path, flags, mode):
        """Opens `path`: an `ex.opened` union, `file` the owned file or `err` the status."""
        k = self.k
        return self._await(
            k.lof("ex", "fs_open_ready"), k.lof("ex", "fs_open_take"), self.ex("fs_open", path, flags, mode)
        )

    def resolve(self, host, port, ms):
        """Resolves `host` (a NUL-terminated name or address) and `port` within `ms` milliseconds: an `ex.resolved`
        union, `addrs` the owned address list or `err` the status (`uv.e_timedout` past the deadline)."""
        k = self.k
        return self._await(
            k.lof("ex", "resolve_ready"), k.lof("ex", "resolve_take"), self.ex("resolve", host, port, ms)
        )

    def tcp_connect(self, stream, addrs, i, ms):
        """Connects the fresh TCP `stream` to address `i` of `addrs` (an `ex.addrs`) within `ms` milliseconds: 0,
        `uv.e_timedout` or an error."""
        return self.await_pending("tcp_connect", self.ex("tcp_connect", stream, addrs, i, ms))

    def read(self, stream, buf, at, len_):
        """Reads up to `len_` bytes from `stream` into `buf` (an `ex.buf`) at `at`: the byte count, `uv.e_eof` or an
        error."""
        return self.await_pending("read", self.ex("read", stream, buf, at, len_))

    def read_within(self, stream, buf, at, len_, ms):
        """`read`, or `uv.e_timedout` after `ms` milliseconds."""
        return self.await_pending("read_within", self.ex("read_within", stream, buf, at, len_, ms))

    def accept(self, listener, client):
        """Accepts a connection of `listener` into `client` (a fresh stream): 0 or an error."""
        return self.await_pending("accept", self.ex("accept", listener, client))

    def fstat(self, file):
        return self.await_op(self.ex("fs_fstat", file))

    def fwrite(self, file, data, len_, offset):
        return self.await_op(self.ex("fs_write", file, data, len_, offset))

    def fread(self, file, buf, at, len_, offset):
        return self.await_pending("fs_read", self.ex("fs_read", file, buf, at, len_, offset))

    def realpath(self, path, buf):
        """The canonical form of `path` into `buf` (which must hold it with its NUL): its length or an error."""
        return self.await_pending("fs_realpath", self.ex("fs_realpath", path, buf))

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
