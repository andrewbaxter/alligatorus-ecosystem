"""executor-uv.atz: a single-threaded executor for llvm coroutines (`llvm.coro_fn`), the typed layer over
libuv-1.52.atz (the sys layer: raw pointers, C callbacks), on libuv's default loop.

Tasks: `task(co)` checks the coroutine `co` (a `coro_fn` result) can run detached, neither throwing nor returning a
value (else a compile error at the coroutine), and yields its `spawn`: a function taking a frame by value
(`co.new(args)`, never resumed) and moving it into a heap task. `run()` resumes ready tasks in FIFO order, each until
it suspends or completes (its frame is then freed), and when none is ready runs one libuv loop iteration (`uv_run`
once: it blocks for I/O, timers and signals, whose callbacks wake tasks). It ends when every task has completed (0),
when a task called `stop()` (0, once the ready tasks have run) or when tasks remain but nothing can wake them (the
number of those); the tasks still there are then destroyed (their frames' drop glue: what they hold is dropped, so
streams close and pending operations are cancelled), and `run` returns once libuv is done with what they released.
`run` may be called again.
`teardown()` ends the executor's use in the process: libuv's default loop closed (`uv_loop_close`) and libuv's own
state released (`uv_library_shutdown`: its thread pool joined), so nothing of libuv outlives it; nothing of the
executor may be used after it. Called from a task, with tasks spawned and not run, or with a handle still open (a
stream or a signal watch not yet dropped) it traps. An app calls it once it is done with the executor, before it
exits: what libuv keeps until it is torn down is the app's to release (platform-linux-heapcheck.atz counts it).
Before the loop's first use, a standard descriptor (0, 1, 2) the process was started without is held by /dev/null
opened the other way (fd 0 write-only, 1 and 2 read-only): its use fails with EBADF as a closed one's does, and no
descriptor libuv opens takes its number (libuv refuses to close a standard descriptor: the loop's own would trap
`teardown`).

Waiting: an operation is awaited like a coroutine frame through `llvm.await_fn{resume, result}`: the resume is a
readiness check registering the running task as the one to wake while it is not ready, the result its outcome (an
i64: negative is a libuv error). Releasing an operation before it completes (dropping it: awaiting does once it is
done) cancels it: a sleep's or signal's handle closes, a read stops, an accept or event wait stops waiting, an fs
request is cancelled if the thread pool has not started it; a write or shutdown runs on (the bytes are the
operation's), and libuv's completion frees what was released. `timeout(op, ms)` gives an operation a deadline: past
it the operation is ready with `uv.e_timedout` (awaiting then cancels it); a later `timeout` on the same operation
replaces the deadline. Operations that refer to nothing the caller holds are owned `op` values (awaited with
`op_ready`/`op_take`):
- `sleep(ms)` (0), `signal(signum)` (the signal, once delivered: one-shot, the default action is back afterwards);
- `signal_next(watch)` (the next delivery to a `signal_watch` (`signal_watch_new(signum)`, owned: the signal is
  caught while it lives, deliveries nobody waits for are counted);
- `write(stream, buf, at, len)` (`len` bytes of the borrowed buffer from `at`, copied, so the buffer is free at
  once), `write_own(stream, buf, len)` (the owned buffer moves into the write, which drops it once libuv is done:
  nothing is copied), `write_gather(stream, spans)` (the byte ranges of `spans`, in order, as one write: `spans`
  is a `spans` slice (slice-llvm.atz, `(ptr, n) as spans_of`) of `span`s, each a slice of u8 (`(ptr, len) as
  span_of`), views of bytes the caller holds; what the stream takes at once is written straight from them, only the
  rest copied, so they are free once the call returns), `shutdown(stream)` (the write side, once the pending writes
  are out); closing the stream
  completes a pending write with `uv.e_canceled`; `stdout_write(buf, at, len)` writes to fd 1 (copied; blocking
  writes on libuv's thread pool, one at a time in the order they were made, so fd 1 keeps its mode and its sharers
  see whole writes; `uv.e_badf` when fd 1 is closed; `run` returns once the pending ones are out);
- `fs_open(path, flags, mode)` (`path` a text: a borrowed byte vec, `buf_ref`, as every text an operation takes; the
  executor copies it NUL-terminated for libuv, and one holding a NUL byte is refused with `uv.e_inval`; awaited with
  `fs_open_ready`/`fs_open_take`: an `opened` union, `file` holding the owned file or `err` the status; a result not
  taken closes with the operation), `fs_fstat(file)` (the size of a
  regular file, `uv.e_isdir` for anything else, or the error), `fs_write(file, buf, at, len, offset)` (copied);
- `resolve(host, port, ms)` (`uv_getaddrinfo` on the thread pool over the text `host`, a name or a numeric address
  (a NUL byte in it `uv.e_inval`), and the decimal `port` (u16) as the service, stream sockets of any family, within
  `ms` milliseconds; awaited
  with `resolve_ready`/`resolve_take`: a `resolved` union, `addrs` holding the owned address list or `err` the
  status, a `uv.e_ai_*` code when the name does not resolve, `uv.e_timedout` past the deadline (released then, the
  request is cancelled if the thread pool has not started it; a lookup already running finishes and its list is
  freed); a list not taken is freed with the operation).
Operations that use memory or a handle the caller owns are pending values. Each constructor is a lifetime function
(`lifetimes.call_of`): the resources it is given are borrowed inputs, and the owned pending value it returns holds a
loan on each (a buffer the operation fills mutably, a stream or event shared) until it is dropped, so the checker
refuses dropping, moving or reassigning a resource while an operation on it is pending, and any use of a buffer being
filled; a pending value converts to no type that does not hold its loans, so it never leaves the bindings it
borrows (bind it where it is made): `read(stream, buf, at, len)` (into `buf` from `at`: the byte count, `uv.e_eof` at
the end),
`read_within(stream, buf, at, len, ms)` (with a deadline), `accept(listener, client)` (a connection of `listener`
accepted into the fresh `client`: 0, or the error), `event_wait(event)` (0, once the event is set; `uv.e_busy` while
another wait on it is pending), `fs_read(file, buf, at, len, offset)` (the bytes read, 0 at the end),
`fs_realpath(path, buf)` (the canonical form of the text `path` (a NUL byte in it `uv.e_inval`) into `buf`, which
must hold it with its NUL: its length, or the error),
`tcp_connect(stream, addrs, i, ms)` (the fresh TCP `stream` connected to address `i` of `addrs`, an index past the
list being a bug, within `ms` milliseconds: 0 once connected, or the error, `uv.e_connrefused` and `uv.e_timedout`
among them; a failed connect leaves the handle unusable, so the next attempt takes a fresh `tcp_new()`; the request
runs on when the pending value is released, and closing the stream completes it with `uv.e_canceled`).
Each is awaited with its `<name>_ready`/`<name>_take`; dropping one releases its operation. A pending fs read fills
an operation-owned buffer and copies into `buf` on completion, so a cancelled one that the thread pool had started
never writes into released memory. A range `at`/`len` past a buffer's end traps (a bug, not an outcome), as does a
libuv status the executor cannot report (a handle that fails to initialize) and `run()` called from a task.

Sizes: every length, offset into a buffer, byte count and index (`at`, `len`, `buf_new`'s length, `addrs_len`,
`tcp_connect`'s `i`) is a `usize`; deadlines and times are u64 milliseconds, file offsets i64 (libuv's `int64_t`) and
outcomes i64. `count(n)` is an outcome that is a byte count (a read's, a write's, checked non-negative first) as a
`usize` length: the one conversion from the signed outcome (a negative one traps).

Owned values (destructor.atz): `stream` (`tcp_new()`, `pipe_new()`; set up by `tcp_listen(stream, host, port,
backlog)` (`host` a text, an IPv4 address, a NUL byte in it `uv.e_inval`; `port` a u16) and `pipe_open(stream, fd)`,
each a libuv status; dropping one closes it, its memory freed once libuv has
closed the handle; `tcp_port(stream)` is the port a bound or connected TCP stream has, or the error), `file`
(dropping one closes the descriptor, after the last fs operation still using it, so a descriptor is never reused
under one), `buf` (vec-llvm.atz's byte vec, `vec(u8)`: `buf_new(len)` is one of `len` zero bytes; its own `len`,
`at(i)`, `data` and growth are the vec's) and `addrs` (what `resolve` yields, an `addrinfo` list freed when dropped;
`addrs_len(addrs)` counts its addresses); operations take them as borrows (`stream_ref`, `file_ref`, `buf_ref`
(`buf_mut` for the pending ones filling it), `addrs_ref`); `file_fd(file)` is a file's descriptor. An `event`
(shared-llvm.atz's shared record: `event_new()`, and `event_clone(event)` another owner of the same event for another
task; the event goes with its last owner) is an auto-reset flag: `event_set(event)` completes the pending
`event_wait` or, with none, the next one. One read per stream and one accept per listener are pending at a time
(another is `uv.e_busy`). A listener error with no accept pending is reported by the next accept, once. `now()` is
the loop's time in milliseconds (for deadlines).
"""

from ..llvm.kit import Kit
from ..eco_mb import entry
from ..core import values
from ..memory import box, destructor
from ..collections import vec
from .libuv import SOCKADDR_STORAGE
from .. import target_mb as tm
from ..target_mb import errors_type, loc_type, module_fail

FILE = "executor-uv.atz"
# the decimal digits of a port (a u16) and the NUL after them: `resolve`'s service text
SERVICE_LEN = 6
# fcntl's F_GETFD and open's flags (Linux)
F_GETFD = 1
O_RDONLY = 0
O_WRONLY = 1

_TASK = [
    ("resume", "t_pv"),
    ("destroy", "t_pv"),
    ("frame", "t_pv"),
    ("next", "t_pv"),
    ("all_next", "t_pv"),
    ("all_prev", "t_pv"),
    ("queued", "t_i32"),
]
_STATE = [
    ("head", "t_pv"),
    ("tail", "t_pv"),
    ("all", "t_pv"),
    ("current", "t_pv"),
    ("out_head", "t_pv"),
    ("out_tail", "t_pv"),
    ("out_cur", "t_pv"),
    ("out_cb", "t_pv"),
    ("running", "t_i32"),
    ("live", "t_i32"),
    ("stop", "t_i32"),
    ("stopping", "t_i32"),
    ("detached", "t_i32"),
    ("stdio_held", "t_i32"),
]
_OP = [
    ("task", "t_pv"),
    ("req", "t_pv"),
    ("aux", "t_pv"),
    ("data", "t_pv"),
    ("target", "t_pv"),
    ("cancel", "t_pv"),
    ("ctx", "t_pv"),
    ("timer", "t_pv"),
    ("next", "t_pv"),
    ("ddrop", "t_pv"),
    ("cap", "t_usize"),
    ("off", "t_usize"),
    ("done", "t_i32"),
    ("abandoned", "t_i32"),
    ("timed", "t_i32"),
    ("result", "t_i64"),
]
_STREAM = [
    ("handle", "t_pv"),
    ("rop", "t_pv"),
    ("rbuf", "t_pu8"),
    ("rlen", "t_usize"),
    ("aop", "t_pv"),
    ("conns", "t_i32"),
    ("lstatus", "t_i32"),
]
_EVENT = [("flag", "t_i32"), ("op", "t_pv")]
_FILE = [("fd", "t_i32"), ("ops", "t_i32"), ("closing", "t_i32")]
_WATCH = [("handle", "t_pv"), ("op", "t_pv"), ("count", "t_i32"), ("signum", "t_i32"), ("status", "t_i32")]


def _buf_data(k, b):
    """The bytes of the buffer handle `b` (a vec's: a borrow's under value), a `ptr(u8)`."""
    return k.cast(k.builder.module_builder.field(b, k.lo("vec_data_key")), "t_pu8")


def _buf_n(k, b):
    """The byte count of the buffer handle `b`, a usize."""
    return k.num(k.builder.field(b, "len"), "t_usize")


def _span(k, b, at, len_):
    """The bytes of the buffer handle `b` from `at`, `len_` of them: a range past its end traps."""
    return k.call("ex_buf_span", _buf_data(k, b), _buf_n(k, b), at, len_)


# (name, parameters (name, a resource kind: stream, buf, event, addrs; `text`, a borrowed byte vec the operation copies
# at once, so it holds no loan on it; or a type binding), the pending value's fields (field, parameter), its operation
# from the parameters): the pending constructors. Every pending value also holds its operation, `o`.
PENDING_FNS = [
    (
        "read",
        [("s", "stream"), ("b", "buf"), ("at", "t_usize"), ("len", "t_usize")],
        [("s", "s"), ("b", "b")],
        lambda k, v: k.call("ex_read_start", v("s"), _span(k, v("b"), v("at"), v("len")), v("len")),
    ),
    (
        "read_within",
        [("s", "stream"), ("b", "buf"), ("at", "t_usize"), ("len", "t_usize"), ("ms", "t_u64")],
        [("s", "s"), ("b", "b")],
        lambda k, v: k.call(
            "ex_op_arm",
            k.call("ex_read_start", v("s"), _span(k, v("b"), v("at"), v("len")), v("len")),
            v("ms"),
        ),
    ),
    (
        "event_wait",
        [("ev", "event")],
        [("ev", "ev")],
        lambda k, v: k.call("ex_event_wait_start", v("ev")),
    ),
    (
        "accept",
        [("l", "stream"), ("c", "stream")],
        [("s", "l"), ("c", "c")],
        lambda k, v: k.call("ex_accept_start", v("l"), v("c")),
    ),
    (
        "fs_read",
        [("file", "file_ref"), ("b", "buf"), ("at", "t_usize"), ("len", "t_usize"), ("offset", "t_i64")],
        [("b", "b")],
        lambda k, v: k.call("ex_fs_read_start", v("file"), _span(k, v("b"), v("at"), v("len")), v("len"), v("offset")),
    ),
    (
        "fs_realpath",
        [("path", "text"), ("b", "buf")],
        [("b", "b")],
        lambda k, v: k.call("ex_fs_realpath_start", v("path_in"), _buf_data(k, v("b")), _buf_n(k, v("b"))),
    ),
    (
        "tcp_connect",
        [("s", "stream"), ("a", "addrs"), ("i", "t_usize"), ("ms", "t_u64")],
        [("s", "s"), ("a", "a")],
        lambda k, v: k.call(
            "ex_op_arm", k.call("ex_connect_start", v("s"), k.call("ex_addr_at", v("a"), v("i"))), v("ms")
        ),
    ),
]

# (export, module-level binding): what the module yields besides `task`.
EXPORTS = [
    ("run", "ex_run"),
    ("stop", "ex_stop"),
    ("teardown", "ex_teardown"),
    ("timeout", "ex_timeout"),
    ("signal_watch_new", "ex_signal_watch_new"),
    ("signal_next", "ex_signal_next"),
    ("signal_watch", "signal_watch_t"),
    ("signal_watch_ref", "signal_watch_ref"),
    ("file_new", "ex_file_new"),
    ("file_fd", "ex_file_fd"),
    ("op_ready", "ex_op_ready"),
    ("op_take", "ex_op_take_ref"),
    ("now", "ex_now"),
    ("count", "ex_count"),
    ("sleep", "ex_sleep"),
    ("signal", "ex_signal"),
    ("event_new", "ex_event_new"),
    ("event_clone", "ex_event_clone"),
    ("event_set", "ex_event_set"),
    ("tcp_new", "ex_tcp_new"),
    ("tcp_listen", "ex_tcp_listen"),
    ("pipe_new", "ex_pipe_new"),
    ("pipe_open", "ex_pipe_open"),
    ("buf_new", "ex_buf_new"),
    ("write", "ex_write"),
    ("write_own", "ex_write_own"),
    ("write_gather", "ex_write_gather"),
    ("span", "span_t"),
    ("span_of", "span_of"),
    ("spans", "spans_t"),
    ("spans_of", "spans_of"),
    ("shutdown", "ex_shutdown"),
    ("stdout_write", "ex_stdout_write"),
    ("fs_open", "ex_fs_open"),
    ("fs_open_ready", "ex_fs_open_ready"),
    ("fs_open_take", "ex_fs_open_take"),
    ("opened", "opened_t"),
    ("resolve", "ex_resolve"),
    ("resolve_ready", "ex_resolve_ready"),
    ("resolve_take", "ex_resolve_take"),
    ("resolved", "resolved_t"),
    ("addrs", "addrs_t"),
    ("addrs_ref", "addrs_ref"),
    ("addrs_len", "ex_addrs_len"),
    ("tcp_port", "ex_tcp_port"),
    ("fs_fstat", "ex_fs_fstat"),
    ("fs_write", "ex_fs_write"),
    ("op", "op_t"),
    ("stream", "stream_t"),
    ("stream_ref", "stream_ref"),
    ("file", "file_t"),
    ("file_ref", "file_ref"),
    ("buf", "buf_t"),
    ("buf_ref", "buf_ref"),
    ("buf_mut", "buf_mut"),
    ("event", "event_t"),
    ("event_ref", "event_ref"),
]


def module(builder):
    k = Kit(builder)
    top = []
    k.bind(top)
    top.append(builder.let("uv", builder.import_local("uv", "libuv-1.52.atz")))
    top.append(builder.let("c", builder.import_local("libc", "libc-hosted.atz")))
    top.append(builder.let("c_linux", builder.import_local("libc_linux", "libc-linux.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    top.append(builder.let("vec", builder.import_local("vec", vec.FILE_SYS)))
    top.append(builder.let("vec_data_key", builder.field(builder.use("vec"), "data_key")))
    top.append(builder.let("slice", builder.import_local("slice", "slice-llvm.atz")))
    top.append(builder.let("shared", builder.import_local("shared", box.FILES[box.SHARED])))
    top.append(builder.let("t_uv_buf", builder.field(builder.use("uv"), "uv_buf")))
    top.append(builder.let("t_p_uv_buf", builder.field(builder.use("uv"), "p_uv_buf")))
    top.append(builder.let("t_p_sockaddr_in", builder.field(builder.use("uv"), "p_sockaddr_in")))
    top.append(builder.let("t_p_addrinfo", builder.field(builder.use("uv"), "p_addrinfo")))
    top.append(builder.let("values", builder.import_local("values", values.FILE)))
    # `getsockname`'s out-parameters, a stack local: the length (first: its address is the struct's), then a block
    # any socket address fits
    top.append(
        builder.let(
            "t_sa_block",
            builder.call(
                builder.field(builder.use("llvm"), "array"),
                builder.record(entry("elem", builder.use("t_u8")), entry("count", builder.number(SOCKADDR_STORAGE))),
            ),
        )
    )
    top.append(builder.let("t_sockname", k.struct_t("ex.sockname", [("len", "t_i32"), ("sa", "t_sa_block")])))
    for name, fields in [
        ("task", _TASK),
        ("exec", _STATE),
        ("op", _OP),
        ("stream", _STREAM),
        ("file", _FILE),
        ("watch", _WATCH),
    ]:
        top.append(builder.let("t_" + name, k.struct_t("uv_exec." + name, fields)))
        top.append(builder.let("t_p_" + name, k.ptr_t("t_" + name)))
    # buffers: byte vecs (their handle and adopting types for the operations holding one)
    top.append(builder.let("buf_r", builder.call(builder.field(builder.use("vec"), "type"), builder.use("t_u8"))))
    for name, part in [("buf_t", "type"), ("buf_ref", "ref"), ("buf_mut", "mut"), ("buf_new_empty", "new")]:
        top.append(builder.let(name, builder.field(builder.use("buf_r"), part)))
    top.append(
        builder.let(
            "buf_parts", builder.call(builder.field(builder.use("destructor"), "owner_parts"), builder.use("buf_t"))
        )
    )
    # a gather write's ranges: byte slices (slice-llvm.atz views) and a slice of them
    for name, elem in [("span", "t_u8"), ("spans", "span_t")]:
        top.append(
            builder.let(name + "_r", builder.call(builder.field(builder.use("slice"), "type"), builder.use(elem)))
        )
        top.append(builder.let(name + "_t", builder.field(builder.use(name + "_r"), "type")))
        top.append(builder.let(name + "_of", builder.field(builder.use(name + "_r"), "of")))
    top.append(builder.let("buf_raw", builder.field(builder.use("buf_parts"), "raw")))
    top.append(builder.let("buf_own", builder.field(builder.use("buf_parts"), "own")))
    # events: shared records (shared-llvm.atz's element: values.atz's size and alignment)
    top.append(builder.let("t_event", k.record_t(_EVENT)))
    top.append(
        builder.let("event_r", builder.call(builder.field(builder.use("shared"), "type"), builder.use("t_event")))
    )
    for name, part in [
        ("event_t", "type"),
        ("event_ref", "ref"),
        ("event_new_shared", "new"),
        ("ex_event_clone", "clone"),
    ]:
        top.append(builder.let(name, builder.field(builder.use("event_r"), part)))
    top.append(
        builder.let(
            "event_raw",
            builder.field(
                builder.call(builder.field(builder.use("destructor"), "owner_parts"), builder.use("event_t")), "raw"
            ),
        )
    )
    top.append(builder.let("resume_fn_t", k.fn_t(["t_pv"], "t_i1")))
    top.append(builder.let("destroy_fn_t", k.fn_t(["t_pv"], "t_void")))
    top.append(builder.let("cancel_fn_t", k.fn_t(["t_p_op"], "t_void")))
    top.append(builder.let("ddrop_fn_t", k.fn_t(["t_pv"], "t_void")))
    k.global_(top, "ex_state", "t_exec")
    top.append(builder.let("t_pi32", k.ptr_t("t_i32")))
    k.text(top, "s_port_fmt", "%d")

    v = builder.use
    seq = builder.sequence
    let = builder.let

    def uv(name, *args):
        return k.lib("uv", name, *args)

    def c(name, *args):
        return k.lib("c", name, *args)

    def kon(name):
        return k.lof("uv", name)

    def state(name):
        return k.fld(k.gptr("ex_state"), name)

    def task(t, name):
        return k.fld(k.cast(t, "t_p_task"), name)

    op = k.fld
    stream = k.fld
    watch = k.fld

    def as_op(ptr):
        return k.cast(ptr, "t_p_op")

    def as_stream(ptr):
        return k.cast(ptr, "t_p_stream")

    def raw(owned):
        """The under value of a borrow of an owned value."""
        return tm.sys_raw(builder, owned, k.lof("destructor", "raw_key"))

    def sizeof(ptr_ty):
        return k.sizeof(k.lo(ptr_ty))

    def trap():
        return builder.call(k.lof("llvm", "trap"), builder.tuple())

    def checked(status):
        """A libuv status the executor has nowhere to report: a failure is a bug (a handle on a live loop
        initializes), so it traps."""
        return k.if_(k.lt(status, builder.number(0)), trap())

    def malloc(size):
        """`size` bytes from libc, or a trap when the allocation fails (target_mb's one allocate-or-trap)."""
        return tm.allocate_or_trap(builder, c("malloc", size), k.lof("llvm", "ptr_to_int"), k.lo("t_isize"), trap())

    def free(ptr):
        return c("free", ptr)

    def loop():
        return call("ex_loop")

    def i32(n):
        return k.num(n, "t_i32")

    def true():
        return builder.module_builder.as_(builder.boolean(True), k.lo("t_i1"))

    def false():
        return builder.module_builder.as_(builder.boolean(False), k.lo("t_i1"))

    def call(f, *args):
        return k.call(f, *args) if args else k.call(f, builder.tuple())

    def incr(place, by):
        return k.set(place, k.add(place, builder.number(by)))

    def not_null(ptr):
        return builder.not_(k.is_null(ptr))

    # libuv's loop on first use, the standard descriptors held first: one the process was started without is
    # /dev/null opened the other way (fd 0 write-only, 1 and 2 read-only), so its use still fails with EBADF as a
    # closed one's does, and no descriptor libuv or the app opens takes its number (libuv refuses to close one)
    k.text(top, "s_dev_null", "/dev/null")
    k.dep(
        top,
        "ex_loop",
        [],
        [],
        "t_pv",
        k.if_(
            k.eq(state("stdio_held"), builder.number(0)),
            k.set(state("stdio_held"), i32(1)),
            *[
                k.if_(
                    k.lt(k.lib("c_linux", "fcntl", i32(fd), i32(F_GETFD)), builder.number(0)),
                    k.if_(
                        k.ne(
                            c("open", k.cstr("s_dev_null"), i32(O_WRONLY if fd == 0 else O_RDONLY)), builder.number(fd)
                        ),
                        trap(),
                    ),
                )
                for fd in range(3)
            ],
        ),
        k.ret(uv("uv_default_loop", builder.tuple())),
    )
    k.dep(top, "ex_now", [], [], "t_u64", k.ret(uv("uv_now", loop())))

    # --- owned types ---
    def owned(name, under, destroy):
        top.append(
            builder.let(
                name + "_r",
                builder.call(
                    builder.field(builder.use("destructor"), "type"),
                    builder.record(entry("under", builder.use(under)), entry("destroy", builder.stage(destroy))),
                ),
            )
        )
        top.append(builder.let(name + "_t", builder.field(builder.use(name + "_r"), "type")))
        top.append(builder.let("own_" + name, builder.field(builder.use(name + "_r"), "own")))
        top.append(builder.let(name + "_ref", builder.field(builder.use(name + "_r"), "ref")))

    # --- tasks ---
    k.dep(
        top,
        "ex_wake",
        ["t"],
        ["t_pv"],
        "t_void",
        k.if_(k.is_null(v("t")), k.ret()),
        # Tasks being destroyed are not run again.
        k.if_(k.ne(state("stopping"), builder.number(0)), k.ret()),
        k.if_(k.ne(task(v("t"), "queued"), builder.number(0)), k.ret()),
        k.set(task(v("t"), "queued"), i32(1)),
        k.set(task(v("t"), "next"), k.null()),
        k.if_else(
            k.is_null(state("tail")),
            k.set(state("head"), v("t")),
            k.set(task(state("tail"), "next"), v("t")),
        ),
        k.set(state("tail"), v("t")),
    )
    k.dep(
        top,
        "ex_spawn",
        ["frame", "resume", "destroy"],
        ["t_pv", "t_pv", "t_pv"],
        "t_void",
        let("t", malloc(sizeof("t_p_task"))),
        k.set(task(v("t"), "resume"), v("resume")),
        k.set(task(v("t"), "destroy"), v("destroy")),
        k.set(task(v("t"), "frame"), v("frame")),
        k.set(task(v("t"), "next"), k.null()),
        k.set(task(v("t"), "queued"), i32(0)),
        k.set(task(v("t"), "all_prev"), k.null()),
        k.set(task(v("t"), "all_next"), state("all")),
        k.if_(not_null(state("all")), k.set(task(state("all"), "all_prev"), v("t"))),
        k.set(state("all"), v("t")),
        incr(state("live"), 1),
        call("ex_wake", v("t")),
    )
    k.dep(
        top,
        "ex_task_end",
        ["t"],
        ["t_pv"],
        "t_void",
        let("n", task(v("t"), "all_next")),
        let("p", task(v("t"), "all_prev")),
        k.if_(not_null(v("n")), k.set(task(v("n"), "all_prev"), v("p"))),
        k.if_else(not_null(v("p")), k.set(task(v("p"), "all_next"), v("n")), k.set(state("all"), v("n"))),
        free(task(v("t"), "frame")),
        free(v("t")),
        incr(state("live"), -1),
    )
    k.dep(top, "ex_stop", [], [], "t_void", k.set(state("stop"), i32(1)))

    # --- operations ---
    k.dep(
        top,
        "ex_op_new",
        ["req_size"],
        ["t_usize"],
        "t_p_op",
        let("o", as_op(malloc(sizeof("t_p_op")))),
        k.set(op(v("o"), "task"), k.null()),
        k.set(op(v("o"), "req"), malloc(v("req_size"))),
        k.set(op(v("o"), "aux"), k.null()),
        k.set(op(v("o"), "data"), k.null()),
        k.set(op(v("o"), "target"), k.null()),
        k.set(op(v("o"), "cancel"), k.null()),
        k.set(op(v("o"), "ctx"), k.null()),
        k.set(op(v("o"), "timer"), k.null()),
        k.set(op(v("o"), "next"), k.null()),
        k.set(op(v("o"), "ddrop"), k.null()),
        k.set(op(v("o"), "cap"), k.num(0, "t_usize")),
        k.set(op(v("o"), "off"), k.num(0, "t_usize")),
        k.set(op(v("o"), "done"), i32(0)),
        k.set(op(v("o"), "abandoned"), i32(0)),
        k.set(op(v("o"), "timed"), i32(0)),
        k.set(op(v("o"), "result"), k.num(0, "t_i64")),
        k.ret(v("o")),
    )
    k.dep(
        top,
        "ex_op_free",
        ["o"],
        ["t_p_op"],
        "t_void",
        free(op(v("o"), "req")),
        k.if_(not_null(op(v("o"), "aux")), free(op(v("o"), "aux"))),
        # `data` is the operation's: plain bytes, or an owned value it drops through `ddrop`
        k.if_else(
            k.is_null(op(v("o"), "ddrop")),
            k.if_(not_null(op(v("o"), "data")), free(op(v("o"), "data"))),
            builder.call(k.fn_of(op(v("o"), "ddrop"), "ddrop_fn_t"), op(v("o"), "data")),
        ),
        free(k.cast(v("o"), "t_pv")),
    )
    k.dep(
        top,
        "ex_timer_closed",
        ["h"],
        ["t_pv"],
        "t_void",
        free(v("h")),
        incr(state("detached"), -1),
    )
    k.dep(
        top,
        "ex_op_disarm",
        ["o"],
        ["t_p_op"],
        "t_void",
        let("t", op(v("o"), "timer")),
        k.if_(k.is_null(v("t")), k.ret()),
        k.set(op(v("o"), "timer"), k.null()),
        incr(state("detached"), 1),
        uv("uv_close", v("t"), k.fn_ptr("ex_timer_closed")),
    )
    k.dep(
        top,
        "ex_op_finish",
        ["o", "result"],
        ["t_p_op", "t_i64"],
        "t_void",
        call("ex_op_disarm", v("o")),
        # Released by its owner while pending: nobody waits, the operation goes once libuv is done with it.
        k.if_(
            k.ne(op(v("o"), "abandoned"), builder.number(0)),
            incr(state("detached"), -1),
            call("ex_op_free", v("o")),
            k.ret(),
        ),
        k.set(op(v("o"), "result"), v("result")),
        k.set(op(v("o"), "done"), i32(1)),
        call("ex_wake", op(v("o"), "task")),
    )
    k.dep(
        top,
        "ex_op_done",
        ["o"],
        ["t_p_op"],
        "t_i1",
        k.if_(k.ne(op(v("o"), "done"), builder.number(0)), k.ret(true())),
        k.if_(k.ne(op(v("o"), "timed"), builder.number(0)), k.ret(true())),
        k.set(op(v("o"), "task"), state("current")),
        k.ret(false()),
    )
    k.dep(
        top,
        "ex_op_take",
        ["o"],
        ["t_p_op"],
        "t_i64",
        k.if_(k.ne(op(v("o"), "done"), builder.number(0)), k.ret(op(v("o"), "result"))),
        k.ret(k.numc(kon("e_timedout"), "t_i64")),
    )
    # The deadline of an operation: past `ms` it is ready, its outcome `uv.e_timedout`, and releasing it (as awaiting
    # does) cancels what is still running.
    k.dep(
        top,
        "ex_on_op_timer",
        ["h"],
        ["t_pv"],
        "t_void",
        let("o", as_op(uv("uv_handle_get_data", v("h")))),
        call("ex_op_disarm", v("o")),
        k.set(op(v("o"), "timed"), i32(1)),
        call("ex_wake", op(v("o"), "task")),
    )
    k.dep(
        top,
        "ex_op_arm",
        ["o", "ms"],
        ["t_p_op", "t_u64"],
        "t_p_op",
        k.if_(k.ne(op(v("o"), "done"), builder.number(0)), k.ret(v("o"))),
        # a deadline already set is replaced
        call("ex_op_disarm", v("o")),
        let("h", malloc(uv("uv_handle_size", kon("handle_timer")))),
        checked(uv("uv_timer_init", loop(), v("h"))),
        uv("uv_handle_set_data", v("h"), k.cast(v("o"), "t_pv")),
        k.set(op(v("o"), "timer"), v("h")),
        checked(uv("uv_timer_start", v("h"), k.fn_ptr("ex_on_op_timer"), v("ms"), k.num(0, "t_u64"))),
        k.ret(v("o")),
    )
    k.dep(
        top,
        "ex_op_release",
        ["o"],
        ["t_p_op"],
        "t_void",
        call("ex_op_disarm", v("o")),
        k.if_(k.ne(op(v("o"), "done"), builder.number(0)), call("ex_op_free", v("o")), k.ret()),
        k.set(op(v("o"), "abandoned"), i32(1)),
        incr(state("detached"), 1),
        let("c", op(v("o"), "cancel")),
        k.if_(
            not_null(v("c")),
            k.set(op(v("o"), "cancel"), k.null()),
            builder.call(k.fn_of(v("c"), "cancel_fn_t"), v("o")),
        ),
    )
    owned("op", "t_p_op", call("ex_op_release", v("self")))
    k.dep(
        top,
        "ex_timeout",
        ["o", "ms"],
        ["op_t", "t_u64"],
        "op_t",
        call("ex_op_arm", raw(v("o")), v("ms")),
        k.ret(builder.call(builder.field(v("o"), "move"), builder.tuple())),
    )
    k.dep(top, "ex_op_ready", ["or"], ["op_ref"], "t_i1", k.ret(call("ex_op_done", raw(v("or")))))
    k.dep(top, "ex_op_take_ref", ["or"], ["op_ref"], "t_i64", k.ret(call("ex_op_take", raw(v("or")))))
    # An operation's outcome that is a byte count (a read's, a write's: a libuv `ssize_t` result or the length
    # written) as a length: the one conversion from the signed outcome, lossless once the errors (negative) are
    # excluded; a negative one is a bug (the caller checks the outcome first), so it traps.
    k.dep(
        top,
        "ex_count",
        ["n"],
        ["t_i64"],
        "t_usize",
        k.if_(k.lt(v("n"), builder.number(0)), trap()),
        k.ret(k.wrap(v("n"), "t_usize")),
    )

    def own_op(o):
        return builder.module_builder.as_(o, k.lo("own_op"))

    # A buffer is vec-llvm.atz's byte vec: every range into it is checked against its length. The executor reaches
    # its bytes through the vec's handle (a borrow's under value, `raw`), never past the call that borrows it but for
    # a pending value, whose loan keeps the buffer in place.
    k.dep(
        top,
        "ex_buf_new",
        ["len"],
        ["t_usize"],
        "buf_t",
        let("b", builder.call(k.lo("buf_new_empty"), builder.tuple())),
        k.m(v("b"), "zeroed", v("len")),
        k.ret(builder.call(builder.field(v("b"), "move"), builder.tuple())),
    )
    # A text (a borrowed byte vec) copied NUL-terminated for a libuv call, an owned buffer the call's body holds while
    # libuv copies it (every libuv call taking a text copies it before returning); `ex_text_whole(z)` says whether the
    # copy reads as all of the text: a NUL byte inside it is refused (`uv.e_inval`) rather than cutting the text.
    k.dep(
        top,
        "ex_text_z",
        ["br"],
        ["buf_ref"],
        "buf_t",
        let("src", raw(v("br"))),
        let("n", _buf_n(k, v("src"))),
        let("z", builder.call(k.lo("buf_new_empty"), builder.tuple())),
        k.m(v("z"), "zeroed", k.add(v("n"), builder.number(1))),
        # an empty vec may have no data pointer, which memcpy must not be given
        k.if_(
            k.gt(v("n"), builder.number(0)),
            c("memcpy", k.cast(_buf_data(k, v("z")), "t_pv"), k.cast(_buf_data(k, v("src")), "t_pv"), v("n")),
        ),
        k.ret(builder.call(builder.field(v("z"), "move"), builder.tuple())),
    )
    k.dep(
        top,
        "ex_text_whole",
        ["z"],
        ["buf_ref"],
        "t_i1",
        let("zr", raw(v("z"))),
        k.ret(k.eq(c("strlen", _buf_data(k, v("zr"))), k.sub(_buf_n(k, v("zr")), builder.number(1)))),
    )
    # The bytes `data` (the `n` of a buffer) from `at`, `len` of them: a range past the end is a bug.
    k.dep(
        top,
        "ex_buf_span",
        ["data", "n", "at", "len"],
        ["t_pu8", "t_usize", "t_usize", "t_usize"],
        "t_pu8",
        k.if_(k.gt(v("at"), v("n")), trap()),
        k.if_(k.gt(v("len"), k.sub(v("n"), v("at"))), trap()),
        k.ret(k.add(v("data"), v("at"))),
    )

    def span(b, at, len_):
        return _span(k, b, at, len_)

    def finish(o, result):
        return call("ex_op_finish", o, k.numc(result, "t_i64"))

    def started(status, *undo):
        """After a libuv call starting the operation `o`: a failure to start runs `undo` and completes it at once."""
        return seq(let("st", status), k.if_(k.lt(v("st"), builder.number(0)), *undo, finish(v("o"), v("st"))))

    def buf_aux(base, len_):
        """Statements: `o`'s one-element uv_buf array over `base` (a `ptr(u8)`) and `len_`, bound as `b`."""
        return [
            let("b", k.cast(malloc(sizeof("t_p_uv_buf")), "t_p_uv_buf")),
            k.set(op(v("o"), "aux"), k.cast(v("b"), "t_pv")),
            k.set(k.fld(v("b"), "base"), base),
            k.set(k.fld(v("b"), "len"), len_),
        ]

    def copied_space(len_):
        """Statements: `len_` heap bytes the operation `o` owns, bound as `copy`."""
        return [let("copy", malloc(len_)), k.set(op(v("o"), "data"), v("copy"))]

    def copied(data, len_):
        """Statements: a heap copy of `len_` bytes at `data` the operation `o` owns, bound as `copy`."""
        return [
            let("copy", malloc(len_)),
            c("memcpy", v("copy"), k.cast(data, "t_pv"), len_),
            k.set(op(v("o"), "data"), v("copy")),
        ]

    def handle_op(name, params, param_types, kind, init, start, cb):
        """An operation over a one-shot handle of `kind` (`o.req`, its data the operation): `init(h)` initializes it,
        `start(h)` starts it (a libuv status), `cb` (the handle's callback: its parameters after the handle, their
        types, its statements) closes it, and the operation completes once libuv has closed it, with the stored
        result; releasing it pending closes it at once."""
        k.dep(
            top,
            name + "_closed",
            ["h"],
            ["t_pv"],
            "t_void",
            let("o", as_op(uv("uv_handle_get_data", v("h")))),
            finish(v("o"), op(v("o"), "result")),
        )
        cb_params, cb_types, cb_body = cb
        k.dep(
            top,
            "ex_on_" + name[3:],
            ["h"] + cb_params,
            ["t_pv"] + cb_types,
            "t_void",
            *cb_body,
            k.set(op(as_op(uv("uv_handle_get_data", v("h"))), "cancel"), k.null()),
            uv("uv_close", v("h"), k.fn_ptr(name + "_closed")),
        )
        k.dep(
            top,
            name + "_cancel",
            ["o"],
            ["t_p_op"],
            "t_void",
            uv("uv_close", op(v("o"), "req"), k.fn_ptr(name + "_closed")),
        )
        k.dep(
            top,
            name,
            params,
            param_types,
            "op_t",
            let("o", call("ex_op_new", uv("uv_handle_size", kon(kind)))),
            let("h", op(v("o"), "req")),
            # a handle that does not initialize (a signal's pipe: no descriptor) never starts: the operation fails
            # at once, its memory the operation's
            let("ist", init(v("h"))),
            k.if_(k.lt(v("ist"), builder.number(0)), finish(v("o"), v("ist")), k.ret(own_op(v("o")))),
            uv("uv_handle_set_data", v("h"), k.cast(v("o"), "t_pv")),
            let("st", start(v("h"))),
            k.if_else(
                k.lt(v("st"), builder.number(0)),
                seq(
                    k.set(op(v("o"), "result"), k.numc(v("st"), "t_i64")),
                    uv("uv_close", v("h"), k.fn_ptr(name + "_closed")),
                ),
                k.set(op(v("o"), "cancel"), k.fn_ptr(name + "_cancel")),
            ),
            k.ret(own_op(v("o"))),
        )

    handle_op(
        "ex_sleep",
        ["ms"],
        ["t_u64"],
        "handle_timer",
        lambda h: uv("uv_timer_init", loop(), h),
        lambda h: uv("uv_timer_start", h, k.fn_ptr("ex_on_sleep"), v("ms"), k.num(0, "t_u64")),
        ([], [], []),
    )
    handle_op(
        "ex_signal",
        ["signum"],
        ["t_i32"],
        "handle_signal",
        lambda h: uv("uv_signal_init", loop(), h),
        lambda h: uv("uv_signal_start_oneshot", h, k.fn_ptr("ex_on_signal"), v("signum")),
        (
            ["signum"],
            ["t_i32"],
            [k.set(op(as_op(uv("uv_handle_get_data", v("h"))), "result"), k.numc(v("signum"), "t_i64"))],
        ),
    )

    # --- events: one flag, as many owners as tasks share it (shared-llvm.atz: the last owner frees it); a pending
    # wait holds its waiter's owner at level 0, so the last owner never drops under a wait. The flag and the waiting
    # operation change through any owner: the executor writes the shared element in place (single-threaded). ---
    def ev(h, name):
        """The place of the field `name` of the event the handle `h` (a shared block's) holds."""
        return builder.field(builder.call(builder.field(h, "get"), builder.tuple()), name)

    k.dep(
        top,
        "ex_event_new",
        [],
        [],
        "event_t",
        k.ret(builder.call(k.lo("event_new_shared"), k.make("t_event", flag=i32(0), op=k.null()))),
    )
    # A pending wait's operation holds the event's handle (`o.ctx`): the waiter's loan keeps the event alive.
    k.dep(
        top,
        "ex_event_cancel",
        ["o"],
        ["t_p_op"],
        "t_void",
        k.set(ev(builder.module_builder.as_(op(v("o"), "ctx"), k.lo("event_raw")), "op"), k.null()),
        finish(v("o"), kon("e_canceled")),
    )
    k.dep(
        top,
        "ex_event_set",
        ["er"],
        ["event_ref"],
        "t_void",
        let("h", raw(v("er"))),
        let("o", ev(v("h"), "op")),
        k.if_(k.is_null(v("o")), k.set(ev(v("h"), "flag"), i32(1)), k.ret()),
        k.set(ev(v("h"), "op"), k.null()),
        finish(as_op(v("o")), k.num(0, "t_i64")),
    )
    k.dep(
        top,
        "ex_event_wait_start",
        ["h"],
        ["event_raw"],
        "t_p_op",
        let("o", call("ex_op_new", k.num(0, "t_usize"))),
        k.if_(not_null(ev(v("h"), "op")), finish(v("o"), kon("e_busy")), k.ret(v("o"))),
        k.if_(
            k.ne(ev(v("h"), "flag"), builder.number(0)),
            k.set(ev(v("h"), "flag"), i32(0)),
            finish(v("o"), k.num(0, "t_i64")),
            k.ret(v("o")),
        ),
        k.set(ev(v("h"), "op"), k.cast(v("o"), "t_pv")),
        k.set(op(v("o"), "ctx"), v("h")),
        k.set(op(v("o"), "cancel"), k.fn_ptr("ex_event_cancel")),
        k.ret(v("o")),
    )

    # --- signal watches ---
    def as_watch(ptr):
        return k.cast(ptr, "t_p_watch")

    k.dep(
        top,
        "ex_watch_closed",
        ["h"],
        ["t_pv"],
        "t_void",
        free(uv("uv_handle_get_data", v("h"))),
        free(v("h")),
        incr(state("detached"), -1),
    )
    k.dep(
        top,
        "ex_watch_drop",
        ["w"],
        ["t_p_watch"],
        "t_void",
        let("o", watch(v("w"), "op")),
        k.if_(not_null(v("o")), k.set(watch(v("w"), "op"), k.null()), finish(as_op(v("o")), kon("e_canceled"))),
        k.if_(
            k.lt(watch(v("w"), "status"), builder.number(0)),
            free(watch(v("w"), "handle")),
            free(k.cast(v("w"), "t_pv")),
            k.ret(),
        ),
        incr(state("detached"), 1),
        uv("uv_close", watch(v("w"), "handle"), k.fn_ptr("ex_watch_closed")),
    )
    owned("signal_watch", "t_p_watch", call("ex_watch_drop", v("self")))
    k.dep(
        top,
        "ex_on_watch",
        ["h", "signum"],
        ["t_pv", "t_i32"],
        "t_void",
        let("w", as_watch(uv("uv_handle_get_data", v("h")))),
        let("o", watch(v("w"), "op")),
        k.if_(k.is_null(v("o")), incr(watch(v("w"), "count"), 1), k.ret()),
        k.set(watch(v("w"), "op"), k.null()),
        finish(as_op(v("o")), v("signum")),
    )
    # A watch whose handle does not initialize (a signal's pipe: no descriptor) reports that status on every
    # `signal_next`; its handle memory goes with the watch (nothing to close).
    k.dep(
        top,
        "ex_signal_watch_new",
        ["signum"],
        ["t_i32"],
        "signal_watch_t",
        let("w", as_watch(malloc(sizeof("t_p_watch")))),
        let("h", malloc(uv("uv_handle_size", kon("handle_signal")))),
        k.set(watch(v("w"), "handle"), v("h")),
        k.set(watch(v("w"), "op"), k.null()),
        k.set(watch(v("w"), "count"), i32(0)),
        k.set(watch(v("w"), "signum"), v("signum")),
        k.set(watch(v("w"), "status"), uv("uv_signal_init", loop(), v("h"))),
        k.if_(
            k.ge(watch(v("w"), "status"), builder.number(0)),
            uv("uv_handle_set_data", v("h"), k.cast(v("w"), "t_pv")),
            k.set(watch(v("w"), "status"), uv("uv_signal_start", v("h"), k.fn_ptr("ex_on_watch"), v("signum"))),
        ),
        k.ret(builder.module_builder.as_(v("w"), k.lo("own_signal_watch"))),
    )
    k.dep(
        top,
        "ex_watch_cancel",
        ["o"],
        ["t_p_op"],
        "t_void",
        k.set(watch(as_watch(op(v("o"), "ctx")), "op"), k.null()),
        finish(v("o"), kon("e_canceled")),
    )
    k.dep(
        top,
        "ex_signal_next",
        ["wr"],
        ["signal_watch_ref"],
        "op_t",
        let("w", raw(v("wr"))),
        let("o", call("ex_op_new", k.num(0, "t_usize"))),
        k.if_(
            k.lt(watch(v("w"), "status"), builder.number(0)),
            finish(v("o"), watch(v("w"), "status")),
            k.ret(own_op(v("o"))),
        ),
        k.if_(not_null(watch(v("w"), "op")), finish(v("o"), kon("e_busy")), k.ret(own_op(v("o")))),
        k.if_(
            k.gt(watch(v("w"), "count"), builder.number(0)),
            incr(watch(v("w"), "count"), -1),
            finish(v("o"), watch(v("w"), "signum")),
            k.ret(own_op(v("o"))),
        ),
        k.set(watch(v("w"), "op"), k.cast(v("o"), "t_pv")),
        k.set(op(v("o"), "ctx"), k.cast(v("w"), "t_pv")),
        k.set(op(v("o"), "cancel"), k.fn_ptr("ex_watch_cancel")),
        k.ret(own_op(v("o"))),
    )

    # --- streams ---
    k.dep(
        top,
        "ex_stream_closed",
        ["h"],
        ["t_pv"],
        "t_void",
        let("s", uv("uv_handle_get_data", v("h"))),
        free(v("h")),
        free(v("s")),
        incr(state("detached"), -1),
    )
    k.dep(
        top,
        "ex_stream_close",
        ["s"],
        ["t_p_stream"],
        "t_void",
        # libuv never calls back a read or an accept once the handle closes: they complete here.
        let("r", stream(v("s"), "rop")),
        k.if_(not_null(v("r")), k.set(stream(v("s"), "rop"), k.null()), finish(as_op(v("r")), kon("e_canceled"))),
        let("a", stream(v("s"), "aop")),
        k.if_(not_null(v("a")), k.set(stream(v("s"), "aop"), k.null()), finish(as_op(v("a")), kon("e_canceled"))),
        incr(state("detached"), 1),
        uv("uv_close", stream(v("s"), "handle"), k.fn_ptr("ex_stream_closed")),
    )
    owned("stream", "t_p_stream", call("ex_stream_close", v("self")))
    k.dep(
        top,
        "ex_stream_alloc",
        ["handle_size"],
        ["t_usize"],
        "t_p_stream",
        let("s", as_stream(malloc(sizeof("t_p_stream")))),
        k.set(stream(v("s"), "handle"), malloc(v("handle_size"))),
        k.set(stream(v("s"), "rop"), k.null()),
        k.set(stream(v("s"), "rbuf"), k.null("t_pu8")),
        k.set(stream(v("s"), "rlen"), k.num(0, "t_usize")),
        k.set(stream(v("s"), "aop"), k.null()),
        k.set(stream(v("s"), "conns"), i32(0)),
        k.set(stream(v("s"), "lstatus"), i32(0)),
        uv("uv_handle_set_data", stream(v("s"), "handle"), k.cast(v("s"), "t_pv")),
        k.ret(v("s")),
    )
    k.dep(
        top,
        "ex_tcp_new",
        [],
        [],
        "stream_t",
        let("s", call("ex_stream_alloc", uv("uv_handle_size", kon("handle_tcp")))),
        checked(uv("uv_tcp_init", loop(), stream(v("s"), "handle"))),
        k.ret(builder.module_builder.as_(v("s"), k.lo("own_stream"))),
    )
    k.dep(
        top,
        "ex_pipe_new",
        [],
        [],
        "stream_t",
        let("s", call("ex_stream_alloc", uv("uv_handle_size", kon("handle_named_pipe")))),
        checked(uv("uv_pipe_init", loop(), stream(v("s"), "handle"), i32(0))),
        k.ret(builder.module_builder.as_(v("s"), k.lo("own_stream"))),
    )
    k.dep(
        top,
        "ex_pipe_open",
        ["sr", "fd"],
        ["stream_ref", "t_i32"],
        "t_i32",
        k.ret(uv("uv_pipe_open", stream(raw(v("sr")), "handle"), v("fd"))),
    )

    # writes
    k.dep(
        top,
        "ex_on_write",
        ["req", "status"],
        ["t_pv", "t_i32"],
        "t_void",
        finish(as_op(uv("uv_req_get_data", v("req"))), v("status")),
    )
    k.dep(
        top,
        "ex_write_raw",
        ["s", "data", "len"],
        ["t_p_stream", "t_pu8", "t_usize"],
        "t_p_op",
        let("o", call("ex_op_new", uv("uv_req_size", kon("req_write")))),
        *copied(v("data"), v("len")),
        *buf_aux(k.cast(v("copy"), "t_pu8"), v("len")),
        uv("uv_req_set_data", op(v("o"), "req"), k.cast(v("o"), "t_pv")),
        started(
            uv(
                "uv_write",
                op(v("o"), "req"),
                stream(v("s"), "handle"),
                v("b"),
                k.num(1, "t_u32"),
                k.fn_ptr("ex_on_write"),
            )
        ),
        k.ret(v("o")),
    )
    k.dep(
        top,
        "ex_write",
        ["sr", "br", "at", "len"],
        ["stream_ref", "buf_ref", "t_usize", "t_usize"],
        "op_t",
        k.ret(own_op(call("ex_write_raw", raw(v("sr")), span(raw(v("br")), v("at"), v("len")), v("len")))),
    )
    # A gather write: the ranges' descriptors in `o.aux` (an array of uv_bufs), as much as the stream takes at once
    # written straight from the caller's bytes (`uv_try_write`: nothing of theirs is kept), the rest (all of it while
    # earlier writes are queued, `uv.e_again`) copied into `o.data` and written from there, so the ranges are free
    # once the call returns, as `write`'s buffer is. The outcome is 0 or the error, as a write's.
    k.dep(
        top,
        "ex_write_gather",
        ["sr", "sp"],
        ["stream_ref", "spans_t"],
        "op_t",
        let("h", stream(raw(v("sr")), "handle")),
        let("n", k.num(builder.field(v("sp"), "len"), "t_usize")),
        let("o", call("ex_op_new", uv("uv_req_size", kon("req_write")))),
        k.if_(k.eq(v("n"), builder.number(0)), finish(v("o"), i32(0)), k.ret(own_op(v("o")))),
        let("b", k.cast(malloc(k.mul(sizeof("t_p_uv_buf"), v("n"))), "t_p_uv_buf")),
        k.set(op(v("o"), "aux"), k.cast(v("b"), "t_pv")),
        let("total", k.num(0, "t_usize")),
        k.for_(
            "i",
            k.num(0, "t_usize"),
            v("n"),
            "spans",
            let("pt", builder.call(builder.field(v("sp"), "at"), v("i"))),
            k.set(k.fld(k.add(v("b"), v("i")), "base"), builder.field(v("pt"), "data")),
            k.set(k.fld(k.add(v("b"), v("i")), "len"), k.num(builder.field(v("pt"), "len"), "t_usize")),
            k.set(v("total"), k.add(v("total"), k.num(builder.field(v("pt"), "len"), "t_usize"))),
        ),
        k.if_(k.eq(v("total"), builder.number(0)), finish(v("o"), i32(0)), k.ret(own_op(v("o")))),
        let("w", uv("uv_try_write", v("h"), v("b"), k.wrap(v("n"), "t_u32"))),
        k.if_(k.eq(v("w"), kon("e_again")), k.set(v("w"), i32(0))),
        k.if_(k.lt(v("w"), builder.number(0)), finish(v("o"), v("w")), k.ret(own_op(v("o")))),
        let("skip", k.wrap(v("w"), "t_usize")),
        k.if_(k.eq(v("skip"), v("total")), finish(v("o"), i32(0)), k.ret(own_op(v("o")))),
        # the rest: each range past what was written, in order
        *copied_space(k.sub(v("total"), v("skip"))),
        let("off", k.num(0, "t_usize")),
        k.for_(
            "j",
            k.num(0, "t_usize"),
            v("n"),
            "rest",
            let("bl", k.fld(k.add(v("b"), v("j")), "len")),
            k.if_(k.ge(v("skip"), v("bl")), k.set(v("skip"), k.sub(v("skip"), v("bl"))), k.cont("rest")),
            c(
                "memcpy",
                k.cast(k.add(k.cast(v("copy"), "t_pu8"), v("off")), "t_pv"),
                k.cast(k.add(k.fld(k.add(v("b"), v("j")), "base"), v("skip")), "t_pv"),
                k.sub(v("bl"), v("skip")),
            ),
            k.set(v("off"), k.add(v("off"), k.sub(v("bl"), v("skip")))),
            k.set(v("skip"), k.num(0, "t_usize")),
        ),
        k.set(k.fld(v("b"), "base"), k.cast(v("copy"), "t_pu8")),
        k.set(k.fld(v("b"), "len"), v("off")),
        uv("uv_req_set_data", op(v("o"), "req"), k.cast(v("o"), "t_pv")),
        started(uv("uv_write", op(v("o"), "req"), v("h"), v("b"), k.num(1, "t_u32"), k.fn_ptr("ex_on_write"))),
        k.ret(own_op(v("o"))),
    )
    # stdout: blocking writes of fd 1 on the thread pool (`uv_fs_write`), one in flight at a time (`out_cur`), the
    # rest queued in order (`out_head`/`out_tail`, `o.next`); a short write continues from where it stopped (`o.off`
    # of `o.cap`). The completion callback resubmits, so the write stores its address (`out_cb`) for the submit.
    k.dep(
        top,
        "ex_stdout_submit",
        ["o"],
        ["t_p_op"],
        "t_i32",
        k.set(state("out_cur"), k.cast(v("o"), "t_pv")),
        let("b", k.cast(op(v("o"), "aux"), "t_p_uv_buf")),
        k.set(k.fld(v("b"), "base"), k.add(k.cast(op(v("o"), "data"), "t_pu8"), op(v("o"), "off"))),
        k.set(k.fld(v("b"), "len"), k.sub(op(v("o"), "cap"), op(v("o"), "off"))),
        let(
            "st",
            uv(
                "uv_fs_write",
                loop(),
                op(v("o"), "req"),
                i32(1),
                v("b"),
                k.num(1, "t_u32"),
                k.num(-1, "t_i64"),
                state("out_cb"),
            ),
        ),
        k.if_(
            k.lt(v("st"), builder.number(0)),
            uv("uv_fs_req_cleanup", op(v("o"), "req")),
            k.set(state("out_cur"), k.null()),
        ),
        k.ret(v("st")),
    )
    # The queue runs on until a write is in flight or it is empty.
    k.dep(
        top,
        "ex_stdout_pump",
        [],
        [],
        "t_void",
        k.loop(
            "pump",
            k.if_(not_null(state("out_cur")), k.brk("pump")),
            let("n", state("out_head")),
            k.if_(k.is_null(v("n")), k.brk("pump")),
            k.set(state("out_head"), op(as_op(v("n")), "next")),
            k.if_(k.is_null(state("out_head")), k.set(state("out_tail"), k.null())),
            let("st", call("ex_stdout_submit", as_op(v("n")))),
            k.if_(k.lt(v("st"), builder.number(0)), finish(as_op(v("n")), v("st"))),
        ),
    )
    k.dep(
        top,
        "ex_on_stdout",
        ["req"],
        ["t_pv"],
        "t_void",
        let("r", k.numc(uv("uv_fs_get_result", v("req")), "t_i64")),
        uv("uv_fs_req_cleanup", v("req")),
        let("o", as_op(uv("uv_req_get_data", v("req")))),
        k.set(state("out_cur"), k.null()),
        k.if_else(
            k.lt(v("r"), builder.number(0)),
            finish(v("o"), v("r")),
            seq(
                k.set(op(v("o"), "off"), k.add(op(v("o"), "off"), call("ex_count", v("r")))),
                k.if_else(
                    k.lt(op(v("o"), "off"), op(v("o"), "cap")),
                    seq(
                        let("st", call("ex_stdout_submit", v("o"))),
                        k.if_(k.lt(v("st"), builder.number(0)), finish(v("o"), v("st"))),
                    ),
                    finish(v("o"), k.numc(op(v("o"), "cap"), "t_i64")),
                ),
            ),
        ),
        call("ex_stdout_pump"),
    )
    # Released while queued: it leaves the queue; in flight, the write runs on and frees it.
    k.dep(
        top,
        "ex_stdout_cancel",
        ["o"],
        ["t_p_op"],
        "t_void",
        k.if_(k.eq(k.to_int(state("out_cur")), k.to_int(v("o"))), k.ret()),
        let("prev", k.null()),
        let("cur", state("out_head")),
        k.loop(
            "unlink",
            k.if_(k.is_null(v("cur")), k.brk("unlink")),
            k.if_(
                k.eq(k.to_int(v("cur")), k.to_int(v("o"))),
                k.if_else(
                    k.is_null(v("prev")),
                    k.set(state("out_head"), op(v("o"), "next")),
                    k.set(op(as_op(v("prev")), "next"), op(v("o"), "next")),
                ),
                k.if_(k.eq(k.to_int(state("out_tail")), k.to_int(v("o"))), k.set(state("out_tail"), v("prev"))),
                k.brk("unlink"),
            ),
            k.set(v("prev"), v("cur")),
            k.set(v("cur"), op(as_op(v("cur")), "next")),
        ),
        finish(v("o"), kon("e_canceled")),
    )
    k.dep(
        top,
        "ex_stdout_raw",
        ["data", "len"],
        ["t_pu8", "t_usize"],
        "op_t",
        k.set(state("out_cb"), k.fn_ptr("ex_on_stdout")),
        let("o", call("ex_op_new", uv("uv_req_size", kon("req_fs")))),
        *copied(v("data"), v("len")),
        *buf_aux(k.cast(v("copy"), "t_pu8"), v("len")),
        k.set(op(v("o"), "cap"), v("len")),
        uv("uv_req_set_data", op(v("o"), "req"), k.cast(v("o"), "t_pv")),
        k.set(op(v("o"), "cancel"), k.fn_ptr("ex_stdout_cancel")),
        k.if_else(
            k.is_null(state("out_tail")),
            k.set(state("out_head"), k.cast(v("o"), "t_pv")),
            k.set(op(as_op(state("out_tail")), "next"), k.cast(v("o"), "t_pv")),
        ),
        k.set(state("out_tail"), k.cast(v("o"), "t_pv")),
        call("ex_stdout_pump"),
        k.ret(own_op(v("o"))),
    )
    k.dep(
        top,
        "ex_stdout_write",
        ["br", "at", "len"],
        ["buf_ref", "t_usize", "t_usize"],
        "op_t",
        k.ret(call("ex_stdout_raw", span(raw(v("br")), v("at"), v("len")), v("len"))),
    )
    # The drop of an owned buffer an operation holds (`o.data`, its `ddrop`): adopted back, dropped.
    k.dep(
        top,
        "ex_buf_drop",
        ["pb"],
        ["t_pv"],
        "t_void",
        let("__b", builder.module_builder.as_(builder.module_builder.as_(v("pb"), k.lo("buf_raw")), k.lo("buf_own"))),
    )
    # A write of an owned buffer: the operation takes it (dropped once libuv is done), so nothing is copied.
    k.dep(
        top,
        "ex_write_own",
        ["sr", "b", "len"],
        ["stream_ref", "buf_t", "t_usize"],
        "op_t",
        let("hb", tm.sys_forget(builder, v("b"), k.lof("destructor", "forget_key"))),
        let("base", span(v("hb"), k.num(0, "t_usize"), v("len"))),
        let("o", call("ex_op_new", uv("uv_req_size", kon("req_write")))),
        k.set(op(v("o"), "data"), v("hb")),
        k.set(op(v("o"), "ddrop"), k.fn_ptr("ex_buf_drop")),
        *buf_aux(v("base"), v("len")),
        uv("uv_req_set_data", op(v("o"), "req"), k.cast(v("o"), "t_pv")),
        started(
            uv(
                "uv_write",
                op(v("o"), "req"),
                stream(raw(v("sr")), "handle"),
                v("b"),
                k.num(1, "t_u32"),
                k.fn_ptr("ex_on_write"),
            )
        ),
        k.ret(own_op(v("o"))),
    )
    k.dep(
        top,
        "ex_shutdown",
        ["sr"],
        ["stream_ref"],
        "op_t",
        let("o", call("ex_op_new", uv("uv_req_size", kon("req_shutdown")))),
        uv("uv_req_set_data", op(v("o"), "req"), k.cast(v("o"), "t_pv")),
        started(uv("uv_shutdown", op(v("o"), "req"), stream(raw(v("sr")), "handle"), k.fn_ptr("ex_on_write"))),
        k.ret(own_op(v("o"))),
    )

    k.dep(
        top,
        "ex_settle",
        [],
        [],
        "t_void",
        k.loop(
            "settle",
            k.if_(
                builder.module_builder.operator_and(
                    k.eq(state("detached"), builder.number(0)), k.is_null(state("out_cur"))
                ),
                k.brk("settle"),
            ),
            k.if_(k.eq(uv("uv_run", loop(), kon("run_once")), builder.number(0)), k.brk("settle")),
        ),
    )
    k.dep(
        top,
        "ex_run",
        [],
        [],
        "t_i32",
        # from inside a task: a bug
        k.if_(k.ne(state("running"), builder.number(0)), trap()),
        k.set(state("running"), i32(1)),
        k.loop(
            "run",
            k.loop(
                "drain",
                let("t", state("head")),
                k.if_(k.is_null(v("t")), k.brk("drain")),
                k.set(state("head"), task(v("t"), "next")),
                k.if_(k.is_null(state("head")), k.set(state("tail"), k.null())),
                k.set(task(v("t"), "queued"), i32(0)),
                k.set(state("current"), v("t")),
                let("done", builder.call(k.fn_of(task(v("t"), "resume"), "resume_fn_t"), task(v("t"), "frame"))),
                k.set(state("current"), k.null()),
                k.if_(v("done"), call("ex_task_end", v("t"))),
            ),
            k.if_(k.ne(state("stop"), builder.number(0)), k.brk("run")),
            k.if_(k.eq(state("live"), builder.number(0)), k.brk("run")),
            let("active", uv("uv_run", loop(), kon("run_once"))),
            # Nothing pending in libuv and nothing woken: the remaining tasks wait for what never comes.
            k.if_(
                builder.module_builder.operator_and(k.eq(v("active"), builder.number(0)), k.is_null(state("head"))),
                k.brk("run"),
            ),
        ),
        let("stuck", state("live")),
        k.if_(k.ne(state("stop"), builder.number(0)), k.set(v("stuck"), i32(0))),
        k.if_(
            k.gt(state("live"), builder.number(0)),
            k.set(state("stopping"), i32(1)),
            k.loop(
                "teardown",
                let("t", state("all")),
                k.if_(k.is_null(v("t")), k.brk("teardown")),
                builder.call(k.fn_of(task(v("t"), "destroy"), "destroy_fn_t"), task(v("t"), "frame")),
                call("ex_task_end", v("t")),
            ),
            k.set(state("stopping"), i32(0)),
            k.set(state("head"), k.null()),
            k.set(state("tail"), k.null()),
        ),
        call("ex_settle"),
        k.set(state("stop"), i32(0)),
        k.set(state("running"), i32(0)),
        k.ret(v("stuck")),
    )
    k.dep(
        top,
        "ex_teardown",
        [],
        [],
        "t_void",
        # from inside a task, or with tasks spawned and not run: a bug
        k.if_(k.ne(state("running"), builder.number(0)), trap()),
        k.if_(k.ne(state("live"), builder.number(0)), trap()),
        # a handle still open (a stream, a signal watch) fails the close: a bug
        checked(uv("uv_loop_close", loop())),
        uv("uv_library_shutdown", builder.tuple()),
    )

    # reads
    k.dep(
        top,
        "ex_on_alloc",
        ["h", "suggested", "buf"],
        ["t_pv", "t_usize", "t_p_uv_buf"],
        "t_void",
        let("s", as_stream(uv("uv_handle_get_data", v("h")))),
        k.set(k.fld(v("buf"), "base"), stream(v("s"), "rbuf")),
        k.set(k.fld(v("buf"), "len"), stream(v("s"), "rlen")),
    )
    k.dep(
        top,
        "ex_on_read",
        ["h", "nread", "buf"],
        ["t_pv", "t_isize", "t_p_uv_buf"],
        "t_void",
        # Nothing read (EAGAIN): libuv calls again when there is.
        k.if_(k.eq(v("nread"), builder.number(0)), k.ret()),
        let("s", as_stream(uv("uv_handle_get_data", v("h")))),
        checked(uv("uv_read_stop", v("h"))),
        let("o", stream(v("s"), "rop")),
        k.set(stream(v("s"), "rop"), k.null()),
        finish(as_op(v("o")), v("nread")),
    )
    k.dep(
        top,
        "ex_read_cancel",
        ["o"],
        ["t_p_op"],
        "t_void",
        let("s", as_stream(op(v("o"), "ctx"))),
        checked(uv("uv_read_stop", stream(v("s"), "handle"))),
        k.set(stream(v("s"), "rop"), k.null()),
        finish(v("o"), kon("e_canceled")),
    )
    k.dep(
        top,
        "ex_read_start",
        ["s", "base", "len"],
        ["t_p_stream", "t_pu8", "t_usize"],
        "t_p_op",
        let("o", call("ex_op_new", k.num(0, "t_usize"))),
        k.if_(not_null(stream(v("s"), "rop")), finish(v("o"), kon("e_busy")), k.ret(v("o"))),
        k.set(stream(v("s"), "rbuf"), v("base")),
        k.set(stream(v("s"), "rlen"), v("len")),
        k.set(stream(v("s"), "rop"), k.cast(v("o"), "t_pv")),
        let("st", uv("uv_read_start", stream(v("s"), "handle"), k.fn_ptr("ex_on_alloc"), k.fn_ptr("ex_on_read"))),
        k.if_(
            k.lt(v("st"), builder.number(0)),
            k.set(stream(v("s"), "rop"), k.null()),
            finish(v("o"), v("st")),
            k.ret(v("o")),
        ),
        k.set(op(v("o"), "ctx"), k.cast(v("s"), "t_pv")),
        k.set(op(v("o"), "cancel"), k.fn_ptr("ex_read_cancel")),
        k.ret(v("o")),
    )

    # connections
    k.dep(
        top,
        "ex_accept_into",
        ["s", "o"],
        ["t_p_stream", "t_p_op"],
        "t_void",
        finish(v("o"), uv("uv_accept", stream(v("s"), "handle"), stream(as_stream(op(v("o"), "target")), "handle"))),
    )
    k.dep(
        top,
        "ex_on_connection",
        ["server", "status"],
        ["t_pv", "t_i32"],
        "t_void",
        let("s", as_stream(uv("uv_handle_get_data", v("server")))),
        let("o", stream(v("s"), "aop")),
        # Nobody accepting: the connection, or the error, waits for the next accept.
        k.if_(
            k.is_null(v("o")),
            k.if_else(
                k.lt(v("status"), builder.number(0)),
                k.set(stream(v("s"), "lstatus"), v("status")),
                incr(stream(v("s"), "conns"), 1),
            ),
            k.ret(),
        ),
        k.set(stream(v("s"), "aop"), k.null()),
        k.if_else(
            k.lt(v("status"), builder.number(0)),
            finish(as_op(v("o")), v("status")),
            call("ex_accept_into", v("s"), as_op(v("o"))),
        ),
    )
    k.dep(
        top,
        "ex_tcp_listen",
        ["sr", "host", "port", "backlog"],
        ["stream_ref", "buf_ref", "t_u16", "t_i32"],
        "t_i32",
        let("hz", call("ex_text_z", v("host"))),
        k.if_(builder.not_(call("ex_text_whole", v("hz"))), k.ret(k.num(kon("e_inval"), "t_i32"))),
        let("h", stream(raw(v("sr")), "handle")),
        # the address, a stack local (as `ex_tcp_port`'s): filled by `uv_ip4_addr`, read by the bind
        let("sn", builder.call(k.lof("values", "zero"), k.lo("t_sockname"))),
        let(
            "addr",
            k.cast(
                builder.call(
                    k.lof("llvm", "addr_of"),
                    builder.record(entry("value", builder.field(v("sn"), "sa")), entry("to", k.lo("t_pv"))),
                ),
                "t_p_sockaddr_in",
            ),
        ),
        let("r", uv("uv_ip4_addr", _buf_data(k, v("hz")), k.numc(v("port"), "t_i32"), v("addr"))),
        k.if_(k.eq(v("r"), builder.number(0)), k.set(v("r"), uv("uv_tcp_bind", v("h"), v("addr"), k.num(0, "t_u32")))),
        k.if_(
            k.eq(v("r"), builder.number(0)),
            k.set(v("r"), uv("uv_listen", v("h"), v("backlog"), k.fn_ptr("ex_on_connection"))),
        ),
        k.ret(v("r")),
    )
    k.dep(
        top,
        "ex_accept_cancel",
        ["o"],
        ["t_p_op"],
        "t_void",
        k.set(stream(as_stream(op(v("o"), "ctx")), "aop"), k.null()),
        finish(v("o"), kon("e_canceled")),
    )
    k.dep(
        top,
        "ex_accept_start",
        ["s", "c"],
        ["t_p_stream", "t_p_stream"],
        "t_p_op",
        let("o", call("ex_op_new", k.num(0, "t_usize"))),
        k.set(op(v("o"), "target"), k.cast(v("c"), "t_pv")),
        let("lerr", stream(v("s"), "lstatus")),
        # An error is reported once: the next accept tries again.
        k.if_(
            k.lt(v("lerr"), builder.number(0)),
            k.set(stream(v("s"), "lstatus"), i32(0)),
            finish(v("o"), v("lerr")),
            k.ret(v("o")),
        ),
        k.if_(not_null(stream(v("s"), "aop")), finish(v("o"), kon("e_busy")), k.ret(v("o"))),
        k.if_(
            k.gt(stream(v("s"), "conns"), builder.number(0)),
            incr(stream(v("s"), "conns"), -1),
            call("ex_accept_into", v("s"), v("o")),
            k.ret(v("o")),
        ),
        k.set(stream(v("s"), "aop"), k.cast(v("o"), "t_pv")),
        k.set(op(v("o"), "ctx"), k.cast(v("s"), "t_pv")),
        k.set(op(v("o"), "cancel"), k.fn_ptr("ex_accept_cancel")),
        k.ret(v("o")),
    )

    # --- files ---
    # A file is `{fd, ops, closing}`: an operation libuv's thread pool may still be running holds it (`o.ctx`,
    # `ops`), so the descriptor closes after the last of them and is never reused under one.
    k.dep(
        top,
        "ex_fd_close",
        ["fd"],
        ["t_i32"],
        "t_void",
        # Synchronously (no callback): a drop cannot wait.
        let("req", malloc(uv("uv_req_size", kon("req_fs")))),
        uv("uv_fs_close", loop(), v("req"), v("fd"), k.null()),
        uv("uv_fs_req_cleanup", v("req")),
        free(v("req")),
    )
    k.dep(
        top,
        "ex_file_close",
        ["f"],
        ["t_p_file"],
        "t_void",
        call("ex_fd_close", k.fld(v("f"), "fd")),
        free(k.cast(v("f"), "t_pv")),
    )
    k.dep(
        top,
        "ex_file_drop",
        ["f"],
        ["t_p_file"],
        "t_void",
        k.set(k.fld(v("f"), "closing"), i32(1)),
        k.if_(k.eq(k.fld(v("f"), "ops"), builder.number(0)), call("ex_file_close", v("f"))),
    )
    owned("file", "t_p_file", call("ex_file_drop", v("self")))
    k.dep(
        top,
        "ex_file_raw",
        ["fd"],
        ["t_i32"],
        "t_p_file",
        let("f", k.cast(malloc(sizeof("t_p_file")), "t_p_file")),
        k.set(k.fld(v("f"), "fd"), v("fd")),
        k.set(k.fld(v("f"), "ops"), i32(0)),
        k.set(k.fld(v("f"), "closing"), i32(0)),
        k.ret(v("f")),
    )
    k.dep(
        top,
        "ex_file_new",
        ["fd"],
        ["t_i32"],
        "file_t",
        k.ret(builder.module_builder.as_(call("ex_file_raw", v("fd")), k.lo("own_file"))),
    )
    k.dep(top, "ex_file_fd", ["fr"], ["file_ref"], "t_i32", k.ret(k.fld(raw(v("fr")), "fd")))
    top.append(builder.let("union", builder.import_local("union", "union-llvm.atz")))

    def taken(name, union_name, variant, payload, ptr_t, adopt, release_untaken):
        """The operation `name` whose result waits in the operation (`o.ctx`, a pointer) until taken: the union
        `union_name` (`variant` holding the owned result, `payload` its type; `err` the status), the owned
        operation type `<name>_t` (released untaken, `release_untaken(ptr)` lets the result go), `ex_<name>_ready`
        and `ex_<name>_take` (the result cast to `ptr_t` and adopted as `adopt`, once)."""
        top.append(
            builder.let(
                union_name + "_d",
                builder.call(
                    builder.field(builder.use("union"), "declare"),
                    builder.tuple(builder.string(variant), builder.string("err")),
                ),
            )
        )
        top.append(
            builder.let(
                union_name,
                builder.call(
                    builder.field(builder.use("union"), "impl"),
                    builder.record(
                        entry("union", builder.field(builder.use(union_name + "_d"), "raw")),
                        entry(
                            "payloads",
                            builder.record(entry(variant, builder.use(payload)), entry("err", builder.use("t_i32"))),
                        ),
                    ),
                ),
            )
        )
        top.append(builder.let(union_name + "_t", builder.field(builder.use(union_name), "type")))
        for vn in [variant, "err"]:
            top.append(
                builder.let(
                    f"{union_name}_{vn}",
                    builder.call_method(builder.field(builder.use(union_name), "make"), "get", builder.string(vn)),
                )
            )
        k.dep(
            top,
            f"ex_{name}_release",
            ["o"],
            ["t_p_op"],
            "t_void",
            let("r", op(v("o"), "ctx")),
            k.if_(not_null(v("r")), k.set(op(v("o"), "ctx"), k.null()), release_untaken(k.cast(v("r"), ptr_t))),
            call("ex_op_release", v("o")),
        )
        owned(name, "t_p_op", call(f"ex_{name}_release", v("self")))
        k.dep(top, f"ex_{name}_ready", ["or"], [name + "_ref"], "t_i1", k.ret(call("ex_op_done", raw(v("or")))))
        k.dep(
            top,
            f"ex_{name}_take",
            ["or"],
            [name + "_ref"],
            union_name + "_t",
            let("o", raw(v("or"))),
            let("r", op(v("o"), "ctx")),
            k.if_(
                not_null(v("r")),
                k.set(op(v("o"), "ctx"), k.null()),
                k.ret(
                    builder.call(
                        k.lo(f"{union_name}_{variant}"), builder.module_builder.as_(k.cast(v("r"), ptr_t), k.lo(adopt))
                    )
                ),
            ),
            k.ret(builder.call(k.lo(union_name + "_err"), k.wrap(call("ex_op_take", v("o")), "t_i32"))),
        )

    # `opened`: what `fs_open` yields, the owned file or the status; released untaken, the descriptor closes.
    taken("fs_open", "opened", "file", "file_t", "t_p_file", "own_file", lambda f: call("ex_file_drop", f))
    k.dep(
        top,
        "ex_file_op_done",
        ["o"],
        ["t_p_op"],
        "t_void",
        k.if_(k.is_null(op(v("o"), "ctx")), k.ret()),
        let("f", k.cast(op(v("o"), "ctx"), "t_p_file")),
        k.set(op(v("o"), "ctx"), k.null()),
        incr(k.fld(v("f"), "ops"), -1),
        k.if_(
            builder.module_builder.operator_and(
                k.ne(k.fld(v("f"), "closing"), builder.number(0)), k.eq(k.fld(v("f"), "ops"), builder.number(0))
            ),
            call("ex_file_close", v("f")),
        ),
    )
    k.dep(
        top,
        "ex_fs_cancel",
        ["o"],
        ["t_p_op"],
        "t_void",
        # The callback still comes (`uv.e_canceled`, or the result if the thread pool had started): that frees it.
        uv("uv_cancel", op(v("o"), "req")),
    )
    k.dep(
        top,
        "ex_on_fs",
        ["req"],
        ["t_pv"],
        "t_void",
        let("r", uv("uv_fs_get_result", v("req"))),
        uv("uv_fs_req_cleanup", v("req")),
        let("o", as_op(uv("uv_req_get_data", v("req")))),
        call("ex_file_op_done", v("o")),
        finish(v("o"), v("r")),
    )
    k.dep(
        top,
        "ex_on_fs_open",
        ["req"],
        ["t_pv"],
        "t_void",
        let("r", uv("uv_fs_get_result", v("req"))),
        uv("uv_fs_req_cleanup", v("req")),
        let("o", as_op(uv("uv_req_get_data", v("req")))),
        k.if_(
            k.ge(v("r"), builder.number(0)),
            # Released while opening: nobody will own the descriptor.
            k.if_else(
                k.ne(op(v("o"), "abandoned"), builder.number(0)),
                call("ex_fd_close", k.wrap(v("r"), "t_i32")),
                k.set(op(v("o"), "ctx"), k.cast(call("ex_file_raw", k.wrap(v("r"), "t_i32")), "t_pv")),
            ),
        ),
        finish(v("o"), v("r")),
    )
    k.dep(
        top,
        "ex_on_fs_stat",
        ["req"],
        ["t_pv"],
        "t_void",
        let("r", uv("uv_fs_get_result", v("req"))),
        k.if_(
            k.ge(v("r"), builder.number(0)),
            let("st", uv("uv_fs_get_statbuf", v("req"))),
            k.if_else(
                k.eq(builder.module_builder.operator_and(k.fld(v("st"), "mode"), kon("s_ifmt")), kon("s_ifreg")),
                k.set(v("r"), k.numc(k.fld(v("st"), "size"), "t_i64")),
                k.set(v("r"), kon("e_isdir")),
            ),
        ),
        uv("uv_fs_req_cleanup", v("req")),
        let("o", as_op(uv("uv_req_get_data", v("req")))),
        call("ex_file_op_done", v("o")),
        finish(v("o"), v("r")),
    )
    k.dep(
        top,
        "ex_on_fs_read",
        ["req"],
        ["t_pv"],
        "t_void",
        let("r", k.numc(uv("uv_fs_get_result", v("req")), "t_i64")),
        uv("uv_fs_req_cleanup", v("req")),
        let("o", as_op(uv("uv_req_get_data", v("req")))),
        # The bytes reach the caller's buffer only while the caller still holds the operation.
        k.if_(
            builder.module_builder.operator_and(
                k.eq(op(v("o"), "abandoned"), builder.number(0)), k.gt(v("r"), builder.number(0))
            ),
            c("memcpy", op(v("o"), "target"), op(v("o"), "data"), call("ex_count", v("r"))),
        ),
        call("ex_file_op_done", v("o")),
        finish(v("o"), v("r")),
    )
    k.dep(
        top,
        "ex_on_fs_realpath",
        ["req"],
        ["t_pv"],
        "t_void",
        let("r", uv("uv_fs_get_result", v("req"))),
        let("o", as_op(uv("uv_req_get_data", v("req")))),
        k.if_(
            k.ge(v("r"), builder.number(0)),
            let("p", uv("uv_fs_get_ptr", v("req"))),
            let("n", c("strlen", k.cast(v("p"), "t_pu8"))),
            k.set(v("r"), k.numc(v("n"), "t_i64")),
            k.if_else(
                k.ge(v("n"), op(v("o"), "cap")),
                k.set(v("r"), kon("e_nametoolong")),
                k.if_(
                    k.eq(op(v("o"), "abandoned"), builder.number(0)),
                    c("memcpy", op(v("o"), "target"), v("p"), k.add(v("n"), builder.number(1))),
                ),
            ),
        ),
        uv("uv_fs_req_cleanup", v("req")),
        finish(v("o"), v("r")),
    )

    def fs_dep(name, params, param_types, start, cb="ex_on_fs", pre=(), owns=None, file=None, text=None):
        """An fs operation: a request (data: the operation), `pre` statements, then `start(cb)`; owned as the
        adopting type `owns` when given (it refers to nothing the caller holds), else the raw operation a pending
        value holds. `file`: the parameter of the file it holds until libuv is done. `text`: the parameter that is a
        text (`buf_ref`), copied NUL-terminated as `<text>_z` for `start` (libuv copies it again before returning);
        one holding a NUL byte completes the operation with `uv.e_inval` without starting it (the request was never
        initialized, so nothing of it is cleaned up)."""
        copy = [let(text + "_z", call("ex_text_z", v(text)))] if text else []
        if text:
            undo = [k.set(op(v("o"), "cancel"), k.null()), call("ex_file_op_done", v("o"))]

            def run(cb_):
                return k.if_else(
                    call("ex_text_whole", v(text + "_z")),
                    started(start(cb_), *undo, uv("uv_fs_req_cleanup", op(v("o"), "req"))),
                    seq(*undo, finish(v("o"), k.num(kon("e_inval"), "t_i32"))),
                )

        else:

            def run(cb_):
                return started(
                    start(cb_),
                    k.set(op(v("o"), "cancel"), k.null()),
                    uv("uv_fs_req_cleanup", op(v("o"), "req")),
                    call("ex_file_op_done", v("o")),
                )

        holds = (
            [
                let("f", raw(v(file))),
                k.set(op(v("o"), "ctx"), k.cast(v("f"), "t_pv")),
                incr(k.fld(v("f"), "ops"), 1),
            ]
            if file
            else []
        )
        k.dep(
            top,
            name,
            params,
            param_types,
            owns + "_t" if owns else "t_p_op",
            let("o", call("ex_op_new", uv("uv_req_size", kon("req_fs")))),
            uv("uv_req_set_data", op(v("o"), "req"), k.cast(v("o"), "t_pv")),
            *copy,
            *pre,
            *holds,
            k.set(op(v("o"), "cancel"), k.fn_ptr("ex_fs_cancel")),
            run(k.fn_ptr(cb)),
            k.ret(builder.module_builder.as_(v("o"), k.lo("own_" + owns)) if owns else v("o")),
        )

    def fd():
        return k.fld(v("f"), "fd")

    fs_dep(
        "ex_fs_open",
        ["path", "flags", "mode"],
        ["buf_ref", "t_i32", "t_i32"],
        lambda cb: uv("uv_fs_open", loop(), op(v("o"), "req"), _buf_data(k, v("path_z")), v("flags"), v("mode"), cb),
        cb="ex_on_fs_open",
        owns="fs_open",
        text="path",
    )
    fs_dep(
        "ex_fs_fstat",
        ["file"],
        ["file_ref"],
        lambda cb: uv("uv_fs_fstat", loop(), op(v("o"), "req"), fd(), cb),
        cb="ex_on_fs_stat",
        owns="op",
        file="file",
    )
    fs_dep(
        "ex_fs_read_start",
        ["file", "base", "len", "offset"],
        ["file_ref", "t_pu8", "t_usize", "t_i64"],
        lambda cb: uv("uv_fs_read", loop(), op(v("o"), "req"), fd(), v("b"), k.num(1, "t_u32"), v("offset"), cb),
        cb="ex_on_fs_read",
        pre=[
            k.set(op(v("o"), "target"), k.cast(v("base"), "t_pv")),
            *copied_space(v("len")),
            *buf_aux(k.cast(v("copy"), "t_pu8"), v("len")),
        ],
        file="file",
    )
    fs_dep(
        "ex_fs_write",
        ["file", "br", "at", "len", "offset"],
        ["file_ref", "buf_ref", "t_usize", "t_usize", "t_i64"],
        lambda cb: uv("uv_fs_write", loop(), op(v("o"), "req"), fd(), v("b"), k.num(1, "t_u32"), v("offset"), cb),
        pre=copied(span(raw(v("br")), v("at"), v("len")), v("len")) + buf_aux(k.cast(v("copy"), "t_pu8"), v("len")),
        owns="op",
        file="file",
    )
    fs_dep(
        "ex_fs_realpath_start",
        ["path", "base", "cap"],
        ["buf_ref", "t_pu8", "t_usize"],
        lambda cb: uv("uv_fs_realpath", loop(), op(v("o"), "req"), _buf_data(k, v("path_z")), cb),
        cb="ex_on_fs_realpath",
        pre=[k.set(op(v("o"), "target"), k.cast(v("base"), "t_pv")), k.set(op(v("o"), "cap"), v("cap"))],
        text="path",
    )

    # --- addresses: `resolve` yields an owned addrinfo list, `tcp_connect` connects a stream to one of its entries ---
    owned("addrs", "t_pv", uv("uv_freeaddrinfo", v("self")))
    k.dep(
        top,
        "ex_addrs_len",
        ["ar"],
        ["addrs_ref"],
        "t_usize",
        let("n", k.num(0, "t_usize")),
        let("a", raw(v("ar"))),
        k.loop(
            "count",
            k.if_(k.is_null(v("a")), k.brk("count")),
            incr(v("n"), 1),
            k.set(v("a"), k.fld(k.cast(v("a"), "t_p_addrinfo"), "next")),
        ),
        k.ret(v("n")),
    )
    # The socket address of entry `i` of the list `a`: an index past its end is a bug.
    k.dep(
        top,
        "ex_addr_at",
        ["a", "i"],
        ["t_pv", "t_usize"],
        "t_pv",
        let("cur", v("a")),
        let("n", v("i")),
        k.loop(
            "walk",
            k.if_(k.is_null(v("cur")), trap()),
            k.if_(k.eq(v("n"), builder.number(0)), k.brk("walk")),
            k.set(v("cur"), k.fld(k.cast(v("cur"), "t_p_addrinfo"), "next")),
            k.set(v("n"), k.sub(v("n"), builder.number(1))),
        ),
        k.ret(k.fld(k.cast(v("cur"), "t_p_addrinfo"), "addr")),
    )
    # The list reaches the caller only while the caller still holds the operation.
    k.dep(
        top,
        "ex_on_resolve",
        ["req", "status", "res"],
        ["t_pv", "t_i32", "t_pv"],
        "t_void",
        let("o", as_op(uv("uv_req_get_data", v("req")))),
        k.if_(
            not_null(v("res")),
            k.if_else(
                k.ne(op(v("o"), "abandoned"), builder.number(0)),
                uv("uv_freeaddrinfo", v("res")),
                k.set(op(v("o"), "ctx"), v("res")),
            ),
        ),
        finish(v("o"), v("status")),
    )
    # `resolved`: what `resolve` yields, the owned list or the status; released untaken, the list is freed.
    taken("resolve", "resolved", "addrs", "addrs_t", "t_pv", "own_addrs", lambda a: uv("uv_freeaddrinfo", a))
    # The hints (`o.aux`: stream sockets, any family) are the operation's; the host (copied NUL-terminated: a NUL
    # byte inside it is `uv.e_inval`, the operation completing at once) and the service text (the port, decimal, in a
    # call-local buffer) are copied by libuv before `uv_getaddrinfo` returns, so nothing of the caller's is kept.
    k.dep(
        top,
        "ex_resolve",
        ["host", "port", "ms"],
        ["buf_ref", "t_u16", "t_u64"],
        "resolve_t",
        let("o", call("ex_op_new", uv("uv_req_size", kon("req_getaddrinfo")))),
        uv("uv_req_set_data", op(v("o"), "req"), k.cast(v("o"), "t_pv")),
        let("hints", k.cast(malloc(sizeof("t_p_addrinfo")), "t_p_addrinfo")),
        c("memset", k.cast(v("hints"), "t_pv"), i32(0), sizeof("t_p_addrinfo")),
        k.set(k.fld(v("hints"), "family"), k.num(kon("af_unspec"), "t_i32")),
        k.set(k.fld(v("hints"), "socktype"), k.num(kon("sock_stream"), "t_i32")),
        k.set(op(v("o"), "aux"), k.cast(v("hints"), "t_pv")),
        let("hz", call("ex_text_z", v("host"))),
        let("service", builder.call(k.lo("buf_new_empty"), builder.tuple())),
        k.m(v("service"), "zeroed", k.num(SERVICE_LEN, "t_usize")),
        c(
            "snprintf",
            _buf_data(k, v("service")),
            k.num(SERVICE_LEN, "t_usize"),
            k.cstr("s_port_fmt"),
            k.numc(v("port"), "t_i32"),
        ),
        k.set(op(v("o"), "cancel"), k.fn_ptr("ex_fs_cancel")),
        started(
            builder.if_else(
                call("ex_text_whole", v("hz")),
                uv(
                    "uv_getaddrinfo",
                    loop(),
                    op(v("o"), "req"),
                    k.fn_ptr("ex_on_resolve"),
                    _buf_data(k, v("hz")),
                    _buf_data(k, v("service")),
                    k.cast(v("hints"), "t_pv"),
                ),
                k.num(kon("e_inval"), "t_i32"),
            ),
            k.set(op(v("o"), "cancel"), k.null()),
        ),
        # past the deadline the resolve is ready with `uv.e_timedout`; releasing it cancels it while still queued
        k.ret(builder.module_builder.as_(call("ex_op_arm", v("o"), v("ms")), k.lo("own_resolve"))),
    )
    # A connect request completes with a status, as a write does (`ex_on_write`); it is never cancelled: released,
    # it runs on, and closing the stream completes it.
    k.dep(
        top,
        "ex_connect_start",
        ["s", "addr"],
        ["t_p_stream", "t_pv"],
        "t_p_op",
        let("o", call("ex_op_new", uv("uv_req_size", kon("req_connect")))),
        uv("uv_req_set_data", op(v("o"), "req"), k.cast(v("o"), "t_pv")),
        started(uv("uv_tcp_connect", op(v("o"), "req"), stream(v("s"), "handle"), v("addr"), k.fn_ptr("ex_on_write"))),
        k.ret(v("o")),
    )
    # The port of a TCP stream's own address (big endian in the sockaddr, at the same place for IPv4 and IPv6).
    k.dep(
        top,
        "ex_tcp_port",
        ["sr"],
        ["stream_ref"],
        "t_i32",
        let("sn", builder.call(k.lof("values", "zero"), k.lo("t_sockname"))),
        k.set(builder.field(v("sn"), "len"), k.num(SOCKADDR_STORAGE, "t_i32")),
        let(
            "sa",
            builder.call(
                k.lof("llvm", "addr_of"),
                builder.record(entry("value", builder.field(v("sn"), "sa")), entry("to", k.lo("t_pv"))),
            ),
        ),
        let(
            "lenp",
            builder.call(k.lof("llvm", "addr_of"), builder.record(entry("value", v("sn")), entry("to", k.lo("t_pv")))),
        ),
        let("r", uv("uv_tcp_getsockname", stream(raw(v("sr")), "handle"), v("sa"), v("lenp"))),
        k.if_(
            k.eq(v("r"), builder.number(0)),
            let("be", k.numc(k.fld(k.cast(v("sa"), "t_p_sockaddr_in"), "port"), "t_i32")),
            k.set(
                v("r"),
                k.add(
                    k.div(v("be"), builder.number(256)), k.mul(k.rem(v("be"), builder.number(256)), builder.number(256))
                ),
            ),
        ),
        k.ret(v("r")),
    )

    # --- pending values: an operation next to raw pointers to the resources it uses, which it borrows ---
    # Each constructor is a lifetime function (lifetimes.call_of): a resource is an input borrow of the function (a
    # buffer mutable, a stream or event shared), so the pending value it returns holds a loan on the caller's binding
    # of it until it is dropped; the record keeps the plain pointers (the loans keep what they point at alive).
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes-sys.atz")))
    unders = {"stream": "t_p_stream", "buf": "buf_raw", "event": "event_raw", "addrs": "t_pv"}
    borrowed = {"stream": "stream_ref", "buf": "buf_mut", "event": "event_ref", "addrs": "addrs_ref", "text": "buf_ref"}
    for name, params, fields, start in PENDING_FNS:
        pre = "pd_" + name
        kinds = dict(params)

        def ptype(pn, kind, pre=pre):
            return pre + "_in_" + pn if kind in borrowed else kind

        for level, (pn, kind) in enumerate(params):
            if kind in borrowed:
                top.append(
                    builder.let(
                        ptype(pn, kind),
                        builder.call(
                            builder.field(v("lifetimes"), "input"),
                            builder.record(entry("level", builder.number(level)), entry("type", v(borrowed[kind]))),
                        ),
                    )
                )
        rec_fields = [entry(f, v(unders[kinds[pn]])) for f, pn in fields] + [entry("o", v("t_p_op"))]
        top.append(builder.let(pre + "_rec", builder.call(k.llvm("record"), builder.record(*rec_fields))))
        top.append(
            builder.let(
                pre + "_r",
                builder.call(
                    builder.field(v("destructor"), "type"),
                    builder.record(
                        entry("under", v(pre + "_rec")),
                        entry("destroy", builder.stage(call("ex_op_release", builder.field(v("self"), "o")))),
                    ),
                ),
            )
        )
        top.append(builder.let(pre, builder.field(v(pre + "_r"), "type")))
        top.append(builder.let(pre + "_own", builder.field(v(pre + "_r"), "own")))
        top.append(builder.let(pre + "_ref", builder.field(v(pre + "_r"), "ref")))
        for fn, target, ret in [("ready", "ex_op_done", "t_i1"), ("take", "ex_op_take", "t_i64")]:
            k.dep(top, pre + "_" + fn, ["q"], [pre + "_ref"], ret, k.ret(call(target, builder.field(v("q"), "o"))))
        # the body: each borrowed resource as its plain pointer under its parameter's name
        plain = [let(pn, raw(v(pn + "_in"))) for pn, kind in params if kind in unders]
        value = builder.record(*[entry(f, v(pn)) for f, pn in fields], entry("o", start(k, v)))
        k.dep(
            top,
            "ex_" + name,
            [pn + "_in" if kind in borrowed else pn for pn, kind in params],
            [ptype(pn, kind) for pn, kind in params],
            pre,
            *plain,
            k.ret(builder.module_builder.as_(value, k.lo(pre + "_own"))),
        )
        top.append(
            builder.let(
                name + "_fn",
                builder.call(
                    builder.field(v("lifetimes"), "call_of"),
                    builder.record(
                        entry("dep", v("ex_" + name)),
                        entry("params", builder.tuple(*[v(ptype(pn, kind)) for pn, kind in params])),
                        entry("ret", v(pre)),
                    ),
                ),
            )
        )

    # --- task(co): the checked spawn of a coroutine ---
    top.append(builder.let("d", builder.define()))
    top.append(builder.option_type_let())
    top.append(builder.let("task_b", builder.define_function(builder.use("d"), "task")))
    co_t = builder.record(
        entry("frame_t", builder.module_builder.eval_type()),
        entry("init", builder.module_builder.eval_value()),
        entry("resume", builder.module_builder.eval_value()),
        entry("destroy", builder.module_builder.eval_value()),
        entry("result", builder.module_builder.eval_value()),
        entry("await", builder.module_builder.eval_value()),
        entry("call", builder.module_builder.eval_value()),
        entry("new", builder.module_builder.eval_value()),
        entry("throws", builder.module_builder.types_bool()),
        entry("returns", builder.module_builder.types_bool()),
        entry("loc", loc_type(builder)),
    )
    # The spawn's body, staged in the host function: module-level names two stages up, the host's locals one.
    k2 = Kit(builder, depth=2)
    fr_ptr_t = k2.host("fr_ptr_t")
    spawn_body = builder.sequence(
        let(
            "p",
            tm.allocate_or_trap(
                builder,
                k2.lib("c", "malloc", k2.sizeof(fr_ptr_t)),
                k2.lof("llvm", "ptr_to_int"),
                k2.lo("t_isize"),
                builder.call(k2.lof("llvm", "trap"), builder.tuple()),
            ),
        ),
        k2.set(k2.at(k2.cast_to(v("p"), fr_ptr_t)), v("fr")),
        k2.call(
            "ex_spawn",
            v("p"),
            builder.call(
                k2.lof("llvm", "fn_to_ptr"),
                builder.record(entry("value", k2.host("resume")), entry("to", k2.lo("t_pv"))),
            ),
            builder.call(
                k2.lof("llvm", "fn_to_ptr"),
                builder.record(entry("value", k2.host("destroy")), entry("to", k2.lo("t_pv"))),
            ),
        ),
    )

    def arg(name):
        return builder.field(builder.use("arg"), name)

    def lo_llvm(name):
        return builder.lower(builder.field(builder.use("llvm"), name))

    top.append(
        builder.function_implementation(
            builder.use("task_b"),
            co_t,
            builder.option_type_some(builder.module_builder.eval_value()),
            # A coroutine that cannot be spawned is the build's compile error (thrown to the module's top level).
            builder.option_type_some(errors_type(builder)),
            builder.stage(
                builder.sequence(
                    builder.if_only(
                        arg("throws"),
                        module_fail(builder, arg("loc"), "executor-uv: a spawned coroutine must not throw"),
                    ),
                    builder.if_only(
                        arg("returns"),
                        module_fail(builder, arg("loc"), "executor-uv: a spawned coroutine must not return a value"),
                    ),
                    builder.let("resume", arg("resume")),
                    builder.let("destroy", arg("destroy")),
                    builder.let("fr_ptr_t", builder.call(lo_llvm("h_ptr"), arg("frame_t"))),
                    builder.return_(
                        builder.call(
                            lo_llvm("func_dep"),
                            builder.record(
                                entry("name", builder.string("spawn")),
                                entry(
                                    "params",
                                    builder.list_new(builder.module_builder.types_string(), builder.string("fr")),
                                ),
                                entry(
                                    "ty",
                                    builder.call(
                                        lo_llvm("h_fn"),
                                        builder.record(
                                            entry(
                                                "params",
                                                builder.list_new(builder.module_builder.eval_type(), arg("frame_t")),
                                            ),
                                            entry("ret", builder.lower(builder.use("t_void"))),
                                        ),
                                    ),
                                ),
                                entry("body", builder.stage(spawn_body)),
                            ),
                        )
                    ),
                )
            ),
        )
    )

    top.append(builder.finish(builder.use("d")))

    fields = [entry("task", builder.field(builder.use("task_b"), "func"))]
    for name, _, _, _ in PENDING_FNS:
        fields += [
            entry(name, v(name + "_fn")),
            entry(name + "_ready", v("pd_" + name + "_ready")),
            entry(name + "_take", v("pd_" + name + "_take")),
            entry("pending_" + name, v("pd_" + name)),
        ]
    fields += [entry(name, v(binding)) for name, binding in EXPORTS]
    # every dependency the module made compiles, used here or not (llvm.atz's `deps_check`)
    top.append(builder.call(builder.field(builder.use("llvm"), "deps_check"), builder.tuple()))
    top.append(builder.return_(builder.record(*fields)))
    return top
