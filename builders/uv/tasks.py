"""What an llvm app on executor-uv.atz builds the same way: the imports, coroutines with their checked spawns (onto an
explicit loop handle, which every coroutine takes as its first parameter `l` by convention), the awaits, buffers of
constant text and stdout writes (`Io`); and what a server over http.atz builds the same way
(`Http`): texts as byte vecs built by vec operations (no formatting into scratch memory), the responses, the
refusals of a head the library refuses and their statuses, the environment's numbers and the SIGPIPE disposition."""

from ..eco_mb import p
from ..target_mb import conv

# the handler address that ignores a signal (SIG_IGN)
SIG_IGN = 1
# the statuses a server answers a head the library refuses with (`Http.error_arm`), and their reasons
REFUSALS = {
    400: "Bad Request",
    431: "Request Header Fields Too Large",
    501: "Not Implemented",
    505: "HTTP Version Not Supported",
}


def bind_libs(e, k, top):
    """libc as `c` and glibc's own part as `c_linux` (signals, pipes), libuv as `uv`, the executor as `ex`, the byte
    slice's constructing type as `ex_str_of` (after `Kit.bind` and the module `ll`)."""
    top.append(e.let("c", e.import_local("libc", "libc-hosted.atz")))
    top.append(e.let("c_linux", e.import_local("libc_linux", "libc-linux.atz")))
    top.append(e.let("uv", e.import_local("uv", "libuv-1.52.atz")))
    top.append(e.let("ex", e.import_local("executor", "executor-uv.atz")))
    bind_text(e, top)


def bind_text(e, top):
    """The byte slice's constructing type as `ex_str_of`, which `Io.text_buf` reads (after `Kit.bind`)."""
    top.append(e.let("ex_slice", e.import_local("slice", "slice-llvm.atz")))
    top.append(e.let("ex_str_of", e.fld(e.call(e.fld(e.v("ex_slice"), "type"), e.v("t_u8")), "of")))


def coro(e, k, top, name, params, fn_t, body, spawned=True, local=False):
    """The coroutine `name` (module `ll`) over its parameter names, its type binding `fn_t` and its body; when
    `spawned`, its checked spawn as `<name>_spawn` (`ex.task`, any loop of the group: the parameters must be `send`;
    with `local`, `ex.task_local`: the calling thread's own loop, the parameters `detach` alone) and its frame pointer
    type as `<name>_frame_p`."""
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
        top.append(e.let(name + "_spawn", e.call(e.fld(e.v("ex"), "task_local" if local else "task"), e.v(name))))
        top.append(e.let(name + "_frame_p", e.call(k.llvm("ptr"), e.fld(e.v(name), "frame_t"))))


def spawn(e, k, name, loop, *args):
    """Spawns the coroutine `name` onto the loop handle `loop` (an expression: a binding of an `ex.loop`, borrowed)
    with `args`: its frame made in the caller's function (`new`, a place), its address (`<name>_frame_p`) given to the
    task, which copies the bytes into its heap block."""
    frame = e.call(k.lof(name, "new"), e.tup(*args) if len(args) != 1 else args[0])
    return k.call(name + "_spawn", loop, conv(e, k.lof("llvm", "addr_of"), frame, k.lo(name + "_frame_p")))


def main_body(e, k, *stmts):
    """The body of an app's `main` on the executor: `stmts` in a block labeled `main` (left by `return_to("main",
    status)`, an i32), whose values are dropped when it ends (the group among them: dropping it tears the executor
    down, what libuv holds released, which the heap check counts); then the status returned."""
    return e.seq(e.let("main_status", e.mb.labeled("main", e.seq(*stmts))), e.ret(e.v("main_status")))


class Io:
    """Executor calls and awaits in coroutine bodies, whose loop handle is the binding `loop` (a coroutine's first
    parameter by convention: the operations that take the loop get it)."""

    def __init__(self, e, k, loop="l"):
        self.e = e
        self.k = k
        self.loop = loop

    def ex(self, name, *args):
        return self.k.lib("ex", name, *args)

    def l(self):
        """The body's loop handle."""
        return self.e.v(self.loop)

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
        `event_wait`, `fs_read`, `fs_realpath`, `tcp_connect`, `pipe_connect`; a temporary, or a binding's
        `.move()`): its i64 result."""
        k = self.k
        return self._await(k.lof("ex", name + "_ready"), k.lof("ex", name + "_take"), pending)

    def span(self, ptr, len_):
        """The `len_` (usize) bytes at `ptr` (a `ptr(u8)`) as a byte slice (`ex.span`; the module binds `ex_str_of`,
        `bind_text`)."""
        e = self.e
        return e.mb.as_(e.tup(ptr, len_), self.k.lo("ex_str_of"))

    def append(self, buf, ptr, len_):
        """Statement: the `len_` bytes at `ptr` pushed onto the byte vec `buf`."""
        return self.k.m(buf, "extend", self.span(ptr, len_))

    def bytes_of(self, ptr, len_):
        """A new owned byte vec (an `ex.buf`: the byte vec text is) of the `len_` (usize) bytes at `ptr` (a
        `ptr(u8)`)."""
        e = self.e
        k = self.k
        return e.mb.labeled(
            "__tb",
            e.seq(
                e.let("__tb_b", self.ex("buf_new", k.num(0, "t_usize"))),
                self.append(e.v("__tb_b"), ptr, len_),
                e.mb.return_to("__tb", e.call(e.fld(e.v("__tb_b"), "move"), e.tup())),
            ),
        )

    def text_buf(self, text):
        """A new owned byte vec holding the bytes of the text dependency `text` (no NUL)."""
        k = self.k
        return self.bytes_of(k.cstr(text), k.clen(text))

    def count(self, n):
        """The outcome `n` (an i64) of a read or write that completed as a byte count, as a `usize` length
        (`ex.count`: a negative outcome traps, so check for errors first)."""
        return self.ex("count", n)

    def event_wait(self, event):
        """Waits for `event` (an `ex.event`) to be set: 0, or `uv.e_busy` while another wait on it is pending."""
        return self.await_pending("event_wait", self.ex("event_wait", self.l(), event))

    def open(self, path, flags, mode):
        """Opens `path` (a text: a byte vec, borrowed; one holding a NUL byte is `err` `uv.e_inval`): an `ex.opened`
        union, `file` the owned file or `err` the status."""
        k = self.k
        return self._await(
            k.lof("ex", "fs_open_ready"), k.lof("ex", "fs_open_take"), self.ex("fs_open", self.l(), path, flags, mode)
        )

    def resolve(self, host, port, ms):
        """Resolves `host` (a text: a byte vec, borrowed, a name or address; one holding a NUL byte is `err`
        `uv.e_inval`) and `port` (a u16) within `ms` milliseconds: an `ex.resolved` union, `addrs` the owned address
        list or `err` the status (`uv.e_timedout` past the deadline)."""
        k = self.k
        return self._await(
            k.lof("ex", "resolve_ready"), k.lof("ex", "resolve_take"), self.ex("resolve", self.l(), host, port, ms)
        )

    def tcp_connect(self, stream, addrs, i, ms):
        """Connects the fresh TCP `stream` to address `i` of `addrs` (an `ex.addrs`) within `ms` milliseconds: 0,
        `uv.e_timedout` or an error."""
        return self.await_pending("tcp_connect", self.ex("tcp_connect", stream, addrs, i, ms))

    def pipe_connect(self, stream, path):
        """Connects the fresh pipe `stream` to the Unix domain socket file at `path` (a text: a byte vec, borrowed; a
        NUL byte in it `uv.e_inval`): 0 or an error."""
        return self.await_pending("pipe_connect", self.ex("pipe_connect", stream, path))

    def read(self, stream, buf, at, len_):
        """Reads up to `len_` bytes from `stream` into `buf` (an `ex.buf`) at `at` (both usize): the byte count,
        `uv.e_eof` or an error."""
        return self.await_pending("read", self.ex("read", stream, buf, at, len_))

    def read_within(self, stream, buf, at, len_, ms):
        """`read`, or `uv.e_timedout` after `ms` milliseconds."""
        return self.await_pending("read_within", self.ex("read_within", stream, buf, at, len_, ms))

    def accept(self, listener, client):
        """Accepts a connection of `listener` into `client` (a fresh stream): 0 or an error."""
        return self.await_pending("accept", self.ex("accept", listener, client))

    def fstat(self, file):
        return self.await_op(self.ex("fs_fstat", file))

    def fwrite(self, file, buf, at, len_, offset):
        """Writes `len_` bytes of `buf` (an `ex.buf`) from `at` to `file` at `offset` (awaited)."""
        return self.await_op(self.ex("fs_write", file, buf, at, len_, offset))

    def fread(self, file, buf, at, len_, offset):
        return self.await_pending("fs_read", self.ex("fs_read", file, buf, at, len_, offset))

    def realpath(self, path, buf):
        """The canonical form of `path` (a text: a byte vec, borrowed; a NUL byte in it `uv.e_inval`) into `buf`
        (which must hold it with its NUL): its length or an error."""
        return self.await_pending("fs_realpath", self.ex("fs_realpath", self.l(), path, buf))

    def stdout(self, buf, at, len_):
        """Writes `len_` bytes of `buf` (an `ex.buf`) from `at` to stdout (awaited)."""
        return self.await_op(self.ex("stdout_write", self.l(), buf, at, len_))

    def print_(self, text):
        """Writes the text dependency `text` to stdout (awaited)."""
        e = self.e
        k = self.k
        return e.seq(
            e.let("__pr", self.text_buf(text)),
            self.stdout(e.v("__pr"), k.num(0, "t_usize"), k.num(k.clen(text), "t_usize")),
        )


class Http:
    """What a server app over http.atz builds the same way, in its coroutine bodies: the library's record is bound as
    `h` and its members under their own names (`LIB_NAMES` among them), the connection served is the local `conn`
    and the deadline of the current wait the local `dl` (a u64), the loop over a connection's requests is labeled
    `requests`; `texts` registers the texts the responses need, `deps` the dependencies."""

    # the members of the library an app binds under the same names for this glue
    LIB_NAMES = [
        "conn",
        "error",
        "t_Response",
        "bytes",
        "bytes_ref",
        "bytes_mut",
        "bytes_new",
        "headers_new",
        "header",
        "text_u64",
        "too_large_what_head",
        "response_write",
        "body_write",
        "body_end",
    ]

    def __init__(self, e, k, io):
        self.e = e
        self.k = k
        self.io = io

    def texts(self, top, reasons):
        """Registers the response texts: `s_http11` and `s_reason_<status>` for each status of `reasons` (status to
        reason phrase; `REFUSALS` among them)."""
        self.k.text(top, "s_http11", "HTTP/1.1")
        for status, reason in reasons.items():
            self.k.text(top, "s_reason_%d" % status, reason)

    def deps(self, top):
        """The dependencies: `push_u64(dst, n)`, the decimal digits of `n` (a u64) pushed onto the byte vec `dst`."""
        e = self.e
        k = self.k
        v = e.v
        k.dep(
            top,
            "push_u64",
            ["dst", "n"],
            ["bytes_mut", "t_u64"],
            "t_void",
            e.let("div", k.num(1, "t_u64")),
            k.loop(
                "widen",
                k.if_(k.lt(k.div(v("n"), v("div")), e.n(10)), k.brk("widen")),
                k.set(v("div"), k.mul(v("div"), e.n(10))),
            ),
            k.loop(
                "digits",
                self.push(
                    v("dst"), k.add(k.wrap(k.rem(k.div(v("n"), v("div")), e.n(10)), "t_u8"), k.num(ord("0"), "t_u8"))
                ),
                k.if_(k.eq(v("div"), e.n(1)), k.brk("digits")),
                k.set(v("div"), k.div(v("div"), e.n(10))),
            ),
            k.ret(),
        )

    # --- the library's calls ---

    def lib(self, name, *args):
        """A call of the library dependency `name`."""
        e = self.e
        return e.call(self.k.lo(name), args[0] if len(args) == 1 else e.tup(*args))

    def awaited(self, name, *args):
        """The library coroutine `name` awaited in place: its `call` (a borrow passed is lent for the await)."""
        e = self.e
        return e.call(self.k.lof(name, "call"), args[0] if len(args) == 1 else e.tup(*args))

    # --- byte vecs ---

    def blen(self, b):
        """The length (usize) of the byte vec `b`."""
        return self.k.num(self.e.fld(b, "len"), "t_usize")

    def bat(self, b, i):
        """Byte `i` of the byte vec `b`, in place (bounds-checked)."""
        return self.e.call(self.e.fld(b, "at"), i)

    def push(self, b, byte):
        return self.k.m(b, "push", byte)

    def push_text(self, b, name):
        """Statement: the text dependency `name`'s bytes (no NUL) pushed onto the byte vec `b`."""
        k = self.k
        return self.io.append(b, k.cstr(name), k.num(k.clen(name), "t_usize"))

    def push_u64(self, b, n):
        """Statement: the decimal digits of `n` (a u64) pushed onto the byte vec `b`."""
        return self.k.call("push_u64", b, n)

    def text(self, name):
        """A new owned byte vec of the text dependency `name` (no NUL)."""
        return self.io.text_buf(name)

    def decimal(self, n):
        """A new owned byte vec of the decimal digits of `n` (a u64)."""
        e = self.e
        return e.mb.labeled(
            "__dec",
            e.seq(
                e.let("__db", self.lib("bytes_new", e.tup())),
                self.push_u64(e.v("__db"), n),
                e.mb.return_to("__dec", e.call_m0(e.v("__db"), "move")),
            ),
        )

    def copy(self, b):
        """A new owned byte vec holding the bytes of `b`."""
        e = self.e
        return e.mb.labeled(
            "__cp",
            e.seq(
                e.let("__cb", self.lib("bytes_new", e.tup())),
                self.k.m(e.v("__cb"), "extend", self.k.m(b, "slice")),
                e.mb.return_to("__cp", e.call_m0(e.v("__cb"), "move")),
            ),
        )

    def texts_let(self, *names):
        """Statements: each text dependency `s_<name>` of `names` as an owned byte vec `b_<name>` (what the library's
        calls borrow)."""
        return [self.e.let("b_" + name, self.text("s_" + name)) for name in names]

    def b(self, name):
        return self.e.v("b_" + name)

    def print_(self, b):
        """Statement: the byte vec `b` (a binding's name) written whole to stdout (awaited)."""
        e = self.e
        return self.io.stdout(e.v(b), self.k.num(0, "t_usize"), self.blen(e.v(b)))

    # --- responses ---

    def push_header(self, hl, name, value):
        """Statement: the header `name` (a text dependency) saying `value` (an owned byte vec expression) pushed onto
        the header list `hl`."""
        return self.k.m(hl, "push", self.lib("header", self.text(name), value))

    def headers(self, *pairs):
        """A new owned header list of the (name text, value text) `pairs`."""
        e = self.e
        return e.mb.labeled(
            "__hv",
            e.seq(
                e.let("__hl", self.lib("headers_new", e.tup())),
                *[self.push_header(e.v("__hl"), n, self.text(val)) for n, val in pairs],
                e.mb.return_to("__hv", e.call_m0(e.v("__hl"), "move")),
            ),
        )

    def response(self, status, hl):
        """The response `status` (its reason the text `s_reason_<status>`, `texts`) with the owned header list
        expression `hl`."""
        e = self.e
        return e.mb.as_(
            e.rec(
                p("version", self.text("s_http11")),
                p("status", self.k.num(status, "t_u16")),
                p("reason", self.text("s_reason_%d" % status)),
                p("headers", hl),
            ),
            self.k.lo("t_Response"),
        )

    def send(self, status, hl, head_only):
        """Statements: the response `status` with the owned header list expression `hl` written to `conn`."""
        e = self.e
        return [
            e.let("__resp", self.response(status, hl)),
            self.awaited("response_write", e.v("conn"), e.v("__resp"), head_only, e.v("dl")),
        ]

    def refused(self, *stmts):
        """Statements: a head the library refused answered by `stmts` (the response and its body, with `Connection:
        close`), the body ended, and the connection done (left `requests`); the answer's own failure (the write's)
        ends the connection anyway."""
        e = self.e
        k = self.k
        return [
            e.mb.try_catch_finally(
                e.seq(*stmts, self.awaited("body_end", e.v("conn"), e.v("dl"))),
                ("__e2", k.lo("error"), e.seq()),
                None,
            ),
            k.brk("requests"),
        ]

    def error_arm(self, answer):
        """The handler of a request's error `err` (the library's `error`): a head the peer sent that the library
        refuses is answered (`answer(status)`, a statement over `refused`) 505 for a well-formed version other than
        1.x (`malformed {version}`), 400 for anything else malformed, 501 for a transfer coding it does not decode
        (`unsupported`), 431 for a head over the buffer (`too_large {head}`) and 400 for a chunk line or trailers
        over it; any other error (the peer gone, the deadline) ends the connection unanswered."""
        e = self.e
        k = self.k
        v = e.v
        return e.match_of(
            v("err"),
            "__pl",
            k.brk("requests"),
            p("malformed", e.match_of(e.fld(v("__pl"), "reason"), "__reason", answer(400), p("version", answer(505)))),
            p("unsupported", answer(501)),
            p(
                "too_large",
                e.if_else(
                    k.eq(e.fld(v("__pl"), "what"), e.call(k.lo("too_large_what_head"), e.tup())),
                    answer(431),
                    answer(400),
                ),
            ),
        )

    # --- main ---

    def sigpipe_ignored(self):
        """Statement: SIGPIPE ignored (glibc's `signal`, the handler address `SIG_IGN`): a write to a peer gone is a
        failed write, not the end of the process."""
        k = self.k
        return k.lib(
            "c_linux",
            "signal",
            k.lof("uv", "sig_pipe"),
            conv(self.e, k.lof("llvm", "int_to_ptr"), k.num(SIG_IGN, "t_i64"), k.lo("t_pv")),
        )

    def env_u64(self, name, default, lo, hi, message):
        """Statements (in `main`, labeled `main`): `name` bound (a u64) to the number the environment variable named
        by the text `s_<name>_env` holds, `default` without it; a value that is not a decimal number from `lo` to
        `hi` prints the text `message` and leaves `main` with 1."""
        e = self.e
        k = self.k
        v = e.v
        s = name + "_s"
        return [
            e.let(s, k.lib("c", "getenv", k.cstr("s_" + name + "_env"))),
            e.let(name, k.num(default, "t_u64")),
            k.if_(
                e.not_(k.is_null(v(s))),
                e.let(name + "_b", self.io.bytes_of(v(s), k.lib("c", "strlen", v(s)))),
                e.let(
                    name + "_ok",
                    e.match_of(
                        self.lib("text_u64", v(name + "_b")),
                        "__n",
                        None,
                        # (a block yields through `return_to`: a sequence alone yields nothing)
                        p(
                            "some",
                            e.mb.labeled(
                                "__ok",
                                e.seq(
                                    k.set(v(name), v("__n")),
                                    e.mb.return_to("__ok", k.and_(k.ge(v("__n"), e.n(lo)), k.le(v("__n"), e.n(hi)))),
                                ),
                            ),
                        ),
                        p("none", k.b(False)),
                    ),
                ),
                k.if_(
                    e.not_(v(name + "_ok")),
                    # (printf is variadic: its arguments are always a tuple)
                    e.call(k.lof("c", "printf"), e.tup(k.cstr(message))),
                    e.mb.return_to("main", k.num(1, "t_i32")),
                ),
            ),
        ]
