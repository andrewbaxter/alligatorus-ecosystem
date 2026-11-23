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
SERVICE_LENGTH = 6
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
_OPERATION = [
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


def _buffer_data(kit, buffer):
    """The bytes of the buffer handle `b` (a vec's: a borrow's under value), a `ptr(u8)`."""
    return kit.cast(kit.builder.module_builder.field(buffer, kit.lo("vec_data_key")), "t_pu8")


def _buffer_length(kit, buffer):
    """The byte count of the buffer handle `b`, a usize."""
    return kit.num(kit.builder.field(buffer, "len"), "t_usize")


def _span(kit, buffer, at, length):
    """The bytes of the buffer handle `b` from `at`, `len_` of them: a range past its end traps."""
    return kit.call("ex_buf_span", _buffer_data(kit, buffer), _buffer_length(kit, buffer), at, length)


# (name, parameters (name, a resource kind: stream, buf, event, addrs; `text`, a borrowed byte vec the operation copies
# at once, so it holds no loan on it; or a type binding), the pending value's fields (field, parameter), its operation
# from the parameters): the pending constructors. Every pending value also holds its operation, `o`.
PENDING_FUNCTIONS = [
    (
        "read",
        [("s", "stream"), ("b", "buf"), ("at", "t_usize"), ("len", "t_usize")],
        [("s", "s"), ("b", "b")],
        lambda kit, use: kit.call("ex_read_start", use("s"), _span(kit, use("b"), use("at"), use("len")), use("len")),
    ),
    (
        "read_within",
        [("s", "stream"), ("b", "buf"), ("at", "t_usize"), ("len", "t_usize"), ("ms", "t_u64")],
        [("s", "s"), ("b", "b")],
        lambda kit, use: kit.call(
            "ex_op_arm",
            kit.call("ex_read_start", use("s"), _span(kit, use("b"), use("at"), use("len")), use("len")),
            use("ms"),
        ),
    ),
    (
        "event_wait",
        [("ev", "event")],
        [("ev", "ev")],
        lambda kit, use: kit.call("ex_event_wait_start", use("ev")),
    ),
    (
        "accept",
        [("l", "stream"), ("c", "stream")],
        [("s", "l"), ("c", "c")],
        lambda kit, use: kit.call("ex_accept_start", use("l"), use("c")),
    ),
    (
        "fs_read",
        [("file", "file_ref"), ("b", "buf"), ("at", "t_usize"), ("len", "t_usize"), ("offset", "t_i64")],
        [("b", "b")],
        lambda kit, use: kit.call(
            "ex_fs_read_start", use("file"), _span(kit, use("b"), use("at"), use("len")), use("len"), use("offset")
        ),
    ),
    (
        "fs_realpath",
        [("path", "text"), ("b", "buf")],
        [("b", "b")],
        lambda kit, use: kit.call(
            "ex_fs_realpath_start", use("path_in"), _buffer_data(kit, use("b")), _buffer_length(kit, use("b"))
        ),
    ),
    (
        "tcp_connect",
        [("s", "stream"), ("a", "addrs"), ("i", "t_usize"), ("ms", "t_u64")],
        [("s", "s"), ("a", "a")],
        lambda kit, use: kit.call(
            "ex_op_arm", kit.call("ex_connect_start", use("s"), kit.call("ex_addr_at", use("a"), use("i"))), use("ms")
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
    kit = Kit(builder)
    top = []
    kit.bind(top)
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
    top.append(builder.let("t_sockname", kit.struct_t("ex.sockname", [("len", "t_i32"), ("sa", "t_sa_block")])))
    for name, fields in [
        ("task", _TASK),
        ("exec", _STATE),
        ("op", _OPERATION),
        ("stream", _STREAM),
        ("file", _FILE),
        ("watch", _WATCH),
    ]:
        top.append(builder.let("t_" + name, kit.struct_t("uv_exec." + name, fields)))
        top.append(builder.let("t_p_" + name, kit.ptr_t("t_" + name)))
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
    top.append(builder.let("t_event", kit.record_t(_EVENT)))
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
    top.append(builder.let("resume_fn_t", kit.fn_t(["t_pv"], "t_i1")))
    top.append(builder.let("destroy_fn_t", kit.fn_t(["t_pv"], "t_void")))
    top.append(builder.let("cancel_fn_t", kit.fn_t(["t_p_op"], "t_void")))
    top.append(builder.let("ddrop_fn_t", kit.fn_t(["t_pv"], "t_void")))
    kit.global_(top, "ex_state", "t_exec")
    top.append(builder.let("t_pi32", kit.ptr_t("t_i32")))
    kit.text(top, "s_port_fmt", "%d")

    use = builder.use
    sequence = builder.sequence
    let = builder.let

    def uv_call(name, *arguments):
        return kit.lib("uv", name, *arguments)

    def libc_call(name, *arguments):
        return kit.lib("c", name, *arguments)

    def uv_constant(name):
        return kit.lof("uv", name)

    def state(name):
        return kit.fld(kit.gptr("ex_state"), name)

    def task(task_pointer, name):
        return kit.fld(kit.cast(task_pointer, "t_p_task"), name)

    operation_field = kit.fld
    stream = kit.fld
    watch = kit.fld

    def as_op(pointer):
        return kit.cast(pointer, "t_p_op")

    def as_stream(pointer):
        return kit.cast(pointer, "t_p_stream")

    def raw(owned):
        """The under value of a borrow of an owned value."""
        return tm.sys_raw(builder, owned, kit.lof("destructor", "raw_key"))

    def size_of(pointer_type):
        return kit.sizeof(kit.lo(pointer_type))

    def trap():
        return builder.call(kit.lof("llvm", "trap"), builder.tuple())

    def checked(status):
        """A libuv status the executor has nowhere to report: a failure is a bug (a handle on a live loop
        initializes), so it traps."""
        return kit.if_(kit.lt(status, builder.number(0)), trap())

    def allocate(size):
        """`size` bytes from libc, or a trap when the allocation fails (target_mb's one allocate-or-trap)."""
        return tm.allocate_or_trap(
            builder, libc_call("malloc", size), kit.lof("llvm", "ptr_to_int"), kit.lo("t_isize"), trap()
        )

    def free(pointer):
        return libc_call("free", pointer)

    def loop():
        return call("ex_loop")

    def i32(value):
        return kit.num(value, "t_i32")

    def true():
        return builder.module_builder.as_(builder.boolean(True), kit.lo("t_i1"))

    def false():
        return builder.module_builder.as_(builder.boolean(False), kit.lo("t_i1"))

    def call(function, *arguments):
        return kit.call(function, *arguments) if arguments else kit.call(function, builder.tuple())

    def increment(place, by):
        return kit.set(place, kit.add(place, builder.number(by)))

    def not_null(pointer):
        return builder.not_(kit.is_null(pointer))

    # libuv's loop on first use, the standard descriptors held first: one the process was started without is
    # /dev/null opened the other way (fd 0 write-only, 1 and 2 read-only), so its use still fails with EBADF as a
    # closed one's does, and no descriptor libuv or the app opens takes its number (libuv refuses to close one)
    kit.text(top, "s_dev_null", "/dev/null")
    kit.dep(
        top,
        "ex_loop",
        [],
        [],
        "t_pv",
        kit.if_(
            kit.eq(state("stdio_held"), builder.number(0)),
            kit.set(state("stdio_held"), i32(1)),
            *[
                kit.if_(
                    kit.lt(kit.lib("c_linux", "fcntl", i32(fd), i32(F_GETFD)), builder.number(0)),
                    kit.if_(
                        kit.ne(
                            libc_call("open", kit.cstr("s_dev_null"), i32(O_WRONLY if fd == 0 else O_RDONLY)),
                            builder.number(fd),
                        ),
                        trap(),
                    ),
                )
                for fd in range(3)
            ],
        ),
        kit.ret(uv_call("uv_default_loop", builder.tuple())),
    )
    kit.dep(top, "ex_now", [], [], "t_u64", kit.ret(uv_call("uv_now", loop())))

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
    kit.dep(
        top,
        "ex_wake",
        ["t"],
        ["t_pv"],
        "t_void",
        kit.if_(kit.is_null(use("t")), kit.ret()),
        # Tasks being destroyed are not run again.
        kit.if_(kit.ne(state("stopping"), builder.number(0)), kit.ret()),
        kit.if_(kit.ne(task(use("t"), "queued"), builder.number(0)), kit.ret()),
        kit.set(task(use("t"), "queued"), i32(1)),
        kit.set(task(use("t"), "next"), kit.null()),
        kit.if_else(
            kit.is_null(state("tail")),
            kit.set(state("head"), use("t")),
            kit.set(task(state("tail"), "next"), use("t")),
        ),
        kit.set(state("tail"), use("t")),
    )
    kit.dep(
        top,
        "ex_spawn",
        ["frame", "resume", "destroy"],
        ["t_pv", "t_pv", "t_pv"],
        "t_void",
        let("t", allocate(size_of("t_p_task"))),
        kit.set(task(use("t"), "resume"), use("resume")),
        kit.set(task(use("t"), "destroy"), use("destroy")),
        kit.set(task(use("t"), "frame"), use("frame")),
        kit.set(task(use("t"), "next"), kit.null()),
        kit.set(task(use("t"), "queued"), i32(0)),
        kit.set(task(use("t"), "all_prev"), kit.null()),
        kit.set(task(use("t"), "all_next"), state("all")),
        kit.if_(not_null(state("all")), kit.set(task(state("all"), "all_prev"), use("t"))),
        kit.set(state("all"), use("t")),
        increment(state("live"), 1),
        call("ex_wake", use("t")),
    )
    kit.dep(
        top,
        "ex_task_end",
        ["t"],
        ["t_pv"],
        "t_void",
        let("n", task(use("t"), "all_next")),
        let("p", task(use("t"), "all_prev")),
        kit.if_(not_null(use("n")), kit.set(task(use("n"), "all_prev"), use("p"))),
        kit.if_else(not_null(use("p")), kit.set(task(use("p"), "all_next"), use("n")), kit.set(state("all"), use("n"))),
        free(task(use("t"), "frame")),
        free(use("t")),
        increment(state("live"), -1),
    )
    kit.dep(top, "ex_stop", [], [], "t_void", kit.set(state("stop"), i32(1)))

    # --- operations ---
    kit.dep(
        top,
        "ex_op_new",
        ["req_size"],
        ["t_usize"],
        "t_p_op",
        let("o", as_op(allocate(size_of("t_p_op")))),
        kit.set(operation_field(use("o"), "task"), kit.null()),
        kit.set(operation_field(use("o"), "req"), allocate(use("req_size"))),
        kit.set(operation_field(use("o"), "aux"), kit.null()),
        kit.set(operation_field(use("o"), "data"), kit.null()),
        kit.set(operation_field(use("o"), "target"), kit.null()),
        kit.set(operation_field(use("o"), "cancel"), kit.null()),
        kit.set(operation_field(use("o"), "ctx"), kit.null()),
        kit.set(operation_field(use("o"), "timer"), kit.null()),
        kit.set(operation_field(use("o"), "next"), kit.null()),
        kit.set(operation_field(use("o"), "ddrop"), kit.null()),
        kit.set(operation_field(use("o"), "cap"), kit.num(0, "t_usize")),
        kit.set(operation_field(use("o"), "off"), kit.num(0, "t_usize")),
        kit.set(operation_field(use("o"), "done"), i32(0)),
        kit.set(operation_field(use("o"), "abandoned"), i32(0)),
        kit.set(operation_field(use("o"), "timed"), i32(0)),
        kit.set(operation_field(use("o"), "result"), kit.num(0, "t_i64")),
        kit.ret(use("o")),
    )
    kit.dep(
        top,
        "ex_op_free",
        ["o"],
        ["t_p_op"],
        "t_void",
        free(operation_field(use("o"), "req")),
        kit.if_(not_null(operation_field(use("o"), "aux")), free(operation_field(use("o"), "aux"))),
        # `data` is the operation's: plain bytes, or an owned value it drops through `ddrop`
        kit.if_else(
            kit.is_null(operation_field(use("o"), "ddrop")),
            kit.if_(not_null(operation_field(use("o"), "data")), free(operation_field(use("o"), "data"))),
            builder.call(
                kit.fn_of(operation_field(use("o"), "ddrop"), "ddrop_fn_t"), operation_field(use("o"), "data")
            ),
        ),
        free(kit.cast(use("o"), "t_pv")),
    )
    kit.dep(
        top,
        "ex_timer_closed",
        ["h"],
        ["t_pv"],
        "t_void",
        free(use("h")),
        increment(state("detached"), -1),
    )
    kit.dep(
        top,
        "ex_op_disarm",
        ["o"],
        ["t_p_op"],
        "t_void",
        let("t", operation_field(use("o"), "timer")),
        kit.if_(kit.is_null(use("t")), kit.ret()),
        kit.set(operation_field(use("o"), "timer"), kit.null()),
        increment(state("detached"), 1),
        uv_call("uv_close", use("t"), kit.fn_ptr("ex_timer_closed")),
    )
    kit.dep(
        top,
        "ex_op_finish",
        ["o", "result"],
        ["t_p_op", "t_i64"],
        "t_void",
        call("ex_op_disarm", use("o")),
        # Released by its owner while pending: nobody waits, the operation goes once libuv is done with it.
        kit.if_(
            kit.ne(operation_field(use("o"), "abandoned"), builder.number(0)),
            increment(state("detached"), -1),
            call("ex_op_free", use("o")),
            kit.ret(),
        ),
        kit.set(operation_field(use("o"), "result"), use("result")),
        kit.set(operation_field(use("o"), "done"), i32(1)),
        call("ex_wake", operation_field(use("o"), "task")),
    )
    kit.dep(
        top,
        "ex_op_done",
        ["o"],
        ["t_p_op"],
        "t_i1",
        kit.if_(kit.ne(operation_field(use("o"), "done"), builder.number(0)), kit.ret(true())),
        kit.if_(kit.ne(operation_field(use("o"), "timed"), builder.number(0)), kit.ret(true())),
        kit.set(operation_field(use("o"), "task"), state("current")),
        kit.ret(false()),
    )
    kit.dep(
        top,
        "ex_op_take",
        ["o"],
        ["t_p_op"],
        "t_i64",
        kit.if_(
            kit.ne(operation_field(use("o"), "done"), builder.number(0)), kit.ret(operation_field(use("o"), "result"))
        ),
        kit.ret(kit.numc(uv_constant("e_timedout"), "t_i64")),
    )
    # The deadline of an operation: past `ms` it is ready, its outcome `uv.e_timedout`, and releasing it (as awaiting
    # does) cancels what is still running.
    kit.dep(
        top,
        "ex_on_op_timer",
        ["h"],
        ["t_pv"],
        "t_void",
        let("o", as_op(uv_call("uv_handle_get_data", use("h")))),
        call("ex_op_disarm", use("o")),
        kit.set(operation_field(use("o"), "timed"), i32(1)),
        call("ex_wake", operation_field(use("o"), "task")),
    )
    kit.dep(
        top,
        "ex_op_arm",
        ["o", "ms"],
        ["t_p_op", "t_u64"],
        "t_p_op",
        kit.if_(kit.ne(operation_field(use("o"), "done"), builder.number(0)), kit.ret(use("o"))),
        # a deadline already set is replaced
        call("ex_op_disarm", use("o")),
        let("h", allocate(uv_call("uv_handle_size", uv_constant("handle_timer")))),
        checked(uv_call("uv_timer_init", loop(), use("h"))),
        uv_call("uv_handle_set_data", use("h"), kit.cast(use("o"), "t_pv")),
        kit.set(operation_field(use("o"), "timer"), use("h")),
        checked(uv_call("uv_timer_start", use("h"), kit.fn_ptr("ex_on_op_timer"), use("ms"), kit.num(0, "t_u64"))),
        kit.ret(use("o")),
    )
    kit.dep(
        top,
        "ex_op_release",
        ["o"],
        ["t_p_op"],
        "t_void",
        call("ex_op_disarm", use("o")),
        kit.if_(kit.ne(operation_field(use("o"), "done"), builder.number(0)), call("ex_op_free", use("o")), kit.ret()),
        kit.set(operation_field(use("o"), "abandoned"), i32(1)),
        increment(state("detached"), 1),
        let("c", operation_field(use("o"), "cancel")),
        kit.if_(
            not_null(use("c")),
            kit.set(operation_field(use("o"), "cancel"), kit.null()),
            builder.call(kit.fn_of(use("c"), "cancel_fn_t"), use("o")),
        ),
    )
    owned("op", "t_p_op", call("ex_op_release", use("self")))
    kit.dep(
        top,
        "ex_timeout",
        ["o", "ms"],
        ["op_t", "t_u64"],
        "op_t",
        call("ex_op_arm", raw(use("o")), use("ms")),
        kit.ret(builder.call(builder.field(use("o"), "move"), builder.tuple())),
    )
    kit.dep(top, "ex_op_ready", ["or"], ["op_ref"], "t_i1", kit.ret(call("ex_op_done", raw(use("or")))))
    kit.dep(top, "ex_op_take_ref", ["or"], ["op_ref"], "t_i64", kit.ret(call("ex_op_take", raw(use("or")))))
    # An operation's outcome that is a byte count (a read's, a write's: a libuv `ssize_t` result or the length
    # written) as a length: the one conversion from the signed outcome, lossless once the errors (negative) are
    # excluded; a negative one is a bug (the caller checks the outcome first), so it traps.
    kit.dep(
        top,
        "ex_count",
        ["n"],
        ["t_i64"],
        "t_usize",
        kit.if_(kit.lt(use("n"), builder.number(0)), trap()),
        kit.ret(kit.wrap(use("n"), "t_usize")),
    )

    def own_op(operation):
        return builder.module_builder.as_(operation, kit.lo("own_op"))

    # A buffer is vec-llvm.atz's byte vec: every range into it is checked against its length. The executor reaches
    # its bytes through the vec's handle (a borrow's under value, `raw`), never past the call that borrows it but for
    # a pending value, whose loan keeps the buffer in place.
    kit.dep(
        top,
        "ex_buf_new",
        ["len"],
        ["t_usize"],
        "buf_t",
        let("b", builder.call(kit.lo("buf_new_empty"), builder.tuple())),
        kit.m(use("b"), "zeroed", use("len")),
        kit.ret(builder.call(builder.field(use("b"), "move"), builder.tuple())),
    )
    # A text (a borrowed byte vec) copied NUL-terminated for a libuv call, an owned buffer the call's body holds while
    # libuv copies it (every libuv call taking a text copies it before returning); `ex_text_whole(z)` says whether the
    # copy reads as all of the text: a NUL byte inside it is refused (`uv.e_inval`) rather than cutting the text.
    kit.dep(
        top,
        "ex_text_z",
        ["br"],
        ["buf_ref"],
        "buf_t",
        let("src", raw(use("br"))),
        let("n", _buffer_length(kit, use("src"))),
        let("z", builder.call(kit.lo("buf_new_empty"), builder.tuple())),
        kit.m(use("z"), "zeroed", kit.add(use("n"), builder.number(1))),
        # an empty vec may have no data pointer, which memcpy must not be given
        kit.if_(
            kit.gt(use("n"), builder.number(0)),
            libc_call(
                "memcpy",
                kit.cast(_buffer_data(kit, use("z")), "t_pv"),
                kit.cast(_buffer_data(kit, use("src")), "t_pv"),
                use("n"),
            ),
        ),
        kit.ret(builder.call(builder.field(use("z"), "move"), builder.tuple())),
    )
    kit.dep(
        top,
        "ex_text_whole",
        ["z"],
        ["buf_ref"],
        "t_i1",
        let("zr", raw(use("z"))),
        kit.ret(
            kit.eq(
                libc_call("strlen", _buffer_data(kit, use("zr"))),
                kit.sub(_buffer_length(kit, use("zr")), builder.number(1)),
            )
        ),
    )
    # The bytes `data` (the `n` of a buffer) from `at`, `len` of them: a range past the end is a bug.
    kit.dep(
        top,
        "ex_buf_span",
        ["data", "n", "at", "len"],
        ["t_pu8", "t_usize", "t_usize", "t_usize"],
        "t_pu8",
        kit.if_(kit.gt(use("at"), use("n")), trap()),
        kit.if_(kit.gt(use("len"), kit.sub(use("n"), use("at"))), trap()),
        kit.ret(kit.add(use("data"), use("at"))),
    )

    def span(buffer, at, length):
        return _span(kit, buffer, at, length)

    def finish(operation, result):
        return call("ex_op_finish", operation, kit.numc(result, "t_i64"))

    def started(status, *undo):
        """After a libuv call starting the operation `o`: a failure to start runs `undo` and completes it at once."""
        return sequence(
            let("st", status), kit.if_(kit.lt(use("st"), builder.number(0)), *undo, finish(use("o"), use("st")))
        )

    def buffer_auxiliary(base, length):
        """Statements: `o`'s one-element uv_buf array over `base` (a `ptr(u8)`) and `len_`, bound as `b`."""
        return [
            let("b", kit.cast(allocate(size_of("t_p_uv_buf")), "t_p_uv_buf")),
            kit.set(operation_field(use("o"), "aux"), kit.cast(use("b"), "t_pv")),
            kit.set(kit.fld(use("b"), "base"), base),
            kit.set(kit.fld(use("b"), "len"), length),
        ]

    def copied_space(length):
        """Statements: `len_` heap bytes the operation `o` owns, bound as `copy`."""
        return [let("copy", allocate(length)), kit.set(operation_field(use("o"), "data"), use("copy"))]

    def copied(data, length):
        """Statements: a heap copy of `len_` bytes at `data` the operation `o` owns, bound as `copy`."""
        return [
            let("copy", allocate(length)),
            libc_call("memcpy", use("copy"), kit.cast(data, "t_pv"), length),
            kit.set(operation_field(use("o"), "data"), use("copy")),
        ]

    def handle_op(name, parameters, parameter_types, kind, initialize, start, callback):
        """An operation over a one-shot handle of `kind` (`o.req`, its data the operation): `init(h)` initializes it,
        `start(h)` starts it (a libuv status), `cb` (the handle's callback: its parameters after the handle, their
        types, its statements) closes it, and the operation completes once libuv has closed it, with the stored
        result; releasing it pending closes it at once."""
        kit.dep(
            top,
            name + "_closed",
            ["h"],
            ["t_pv"],
            "t_void",
            let("o", as_op(uv_call("uv_handle_get_data", use("h")))),
            finish(use("o"), operation_field(use("o"), "result")),
        )
        callback_parameters, callback_types, callback_body = callback
        kit.dep(
            top,
            "ex_on_" + name[3:],
            ["h"] + callback_parameters,
            ["t_pv"] + callback_types,
            "t_void",
            *callback_body,
            kit.set(operation_field(as_op(uv_call("uv_handle_get_data", use("h"))), "cancel"), kit.null()),
            uv_call("uv_close", use("h"), kit.fn_ptr(name + "_closed")),
        )
        kit.dep(
            top,
            name + "_cancel",
            ["o"],
            ["t_p_op"],
            "t_void",
            uv_call("uv_close", operation_field(use("o"), "req"), kit.fn_ptr(name + "_closed")),
        )
        kit.dep(
            top,
            name,
            parameters,
            parameter_types,
            "op_t",
            let("o", call("ex_op_new", uv_call("uv_handle_size", uv_constant(kind)))),
            let("h", operation_field(use("o"), "req")),
            # a handle that does not initialize (a signal's pipe: no descriptor) never starts: the operation fails
            # at once, its memory the operation's
            let("ist", initialize(use("h"))),
            kit.if_(kit.lt(use("ist"), builder.number(0)), finish(use("o"), use("ist")), kit.ret(own_op(use("o")))),
            uv_call("uv_handle_set_data", use("h"), kit.cast(use("o"), "t_pv")),
            let("st", start(use("h"))),
            kit.if_else(
                kit.lt(use("st"), builder.number(0)),
                sequence(
                    kit.set(operation_field(use("o"), "result"), kit.numc(use("st"), "t_i64")),
                    uv_call("uv_close", use("h"), kit.fn_ptr(name + "_closed")),
                ),
                kit.set(operation_field(use("o"), "cancel"), kit.fn_ptr(name + "_cancel")),
            ),
            kit.ret(own_op(use("o"))),
        )

    handle_op(
        "ex_sleep",
        ["ms"],
        ["t_u64"],
        "handle_timer",
        lambda handle: uv_call("uv_timer_init", loop(), handle),
        lambda handle: uv_call("uv_timer_start", handle, kit.fn_ptr("ex_on_sleep"), use("ms"), kit.num(0, "t_u64")),
        ([], [], []),
    )
    handle_op(
        "ex_signal",
        ["signum"],
        ["t_i32"],
        "handle_signal",
        lambda handle: uv_call("uv_signal_init", loop(), handle),
        lambda handle: uv_call("uv_signal_start_oneshot", handle, kit.fn_ptr("ex_on_signal"), use("signum")),
        (
            ["signum"],
            ["t_i32"],
            [
                kit.set(
                    operation_field(as_op(uv_call("uv_handle_get_data", use("h"))), "result"),
                    kit.numc(use("signum"), "t_i64"),
                )
            ],
        ),
    )

    # --- events: one flag, as many owners as tasks share it (shared-llvm.atz: the last owner frees it); a pending
    # wait holds its waiter's owner at level 0, so the last owner never drops under a wait. The flag and the waiting
    # operation change through any owner: the executor writes the shared element in place (single-threaded). ---
    def event_field(handle, name):
        """The place of the field `name` of the event the handle `h` (a shared block's) holds."""
        return builder.field(builder.call(builder.field(handle, "get"), builder.tuple()), name)

    kit.dep(
        top,
        "ex_event_new",
        [],
        [],
        "event_t",
        kit.ret(builder.call(kit.lo("event_new_shared"), kit.make("t_event", flag=i32(0), op=kit.null()))),
    )
    # A pending wait's operation holds the event's handle (`o.ctx`): the waiter's loan keeps the event alive.
    kit.dep(
        top,
        "ex_event_cancel",
        ["o"],
        ["t_p_op"],
        "t_void",
        kit.set(
            event_field(builder.module_builder.as_(operation_field(use("o"), "ctx"), kit.lo("event_raw")), "op"),
            kit.null(),
        ),
        finish(use("o"), uv_constant("e_canceled")),
    )
    kit.dep(
        top,
        "ex_event_set",
        ["er"],
        ["event_ref"],
        "t_void",
        let("h", raw(use("er"))),
        let("o", event_field(use("h"), "op")),
        kit.if_(kit.is_null(use("o")), kit.set(event_field(use("h"), "flag"), i32(1)), kit.ret()),
        kit.set(event_field(use("h"), "op"), kit.null()),
        finish(as_op(use("o")), kit.num(0, "t_i64")),
    )
    kit.dep(
        top,
        "ex_event_wait_start",
        ["h"],
        ["event_raw"],
        "t_p_op",
        let("o", call("ex_op_new", kit.num(0, "t_usize"))),
        kit.if_(not_null(event_field(use("h"), "op")), finish(use("o"), uv_constant("e_busy")), kit.ret(use("o"))),
        kit.if_(
            kit.ne(event_field(use("h"), "flag"), builder.number(0)),
            kit.set(event_field(use("h"), "flag"), i32(0)),
            finish(use("o"), kit.num(0, "t_i64")),
            kit.ret(use("o")),
        ),
        kit.set(event_field(use("h"), "op"), kit.cast(use("o"), "t_pv")),
        kit.set(operation_field(use("o"), "ctx"), use("h")),
        kit.set(operation_field(use("o"), "cancel"), kit.fn_ptr("ex_event_cancel")),
        kit.ret(use("o")),
    )

    # --- signal watches ---
    def as_watch(pointer):
        return kit.cast(pointer, "t_p_watch")

    kit.dep(
        top,
        "ex_watch_closed",
        ["h"],
        ["t_pv"],
        "t_void",
        free(uv_call("uv_handle_get_data", use("h"))),
        free(use("h")),
        increment(state("detached"), -1),
    )
    kit.dep(
        top,
        "ex_watch_drop",
        ["w"],
        ["t_p_watch"],
        "t_void",
        let("o", watch(use("w"), "op")),
        kit.if_(
            not_null(use("o")),
            kit.set(watch(use("w"), "op"), kit.null()),
            finish(as_op(use("o")), uv_constant("e_canceled")),
        ),
        kit.if_(
            kit.lt(watch(use("w"), "status"), builder.number(0)),
            free(watch(use("w"), "handle")),
            free(kit.cast(use("w"), "t_pv")),
            kit.ret(),
        ),
        increment(state("detached"), 1),
        uv_call("uv_close", watch(use("w"), "handle"), kit.fn_ptr("ex_watch_closed")),
    )
    owned("signal_watch", "t_p_watch", call("ex_watch_drop", use("self")))
    kit.dep(
        top,
        "ex_on_watch",
        ["h", "signum"],
        ["t_pv", "t_i32"],
        "t_void",
        let("w", as_watch(uv_call("uv_handle_get_data", use("h")))),
        let("o", watch(use("w"), "op")),
        kit.if_(kit.is_null(use("o")), increment(watch(use("w"), "count"), 1), kit.ret()),
        kit.set(watch(use("w"), "op"), kit.null()),
        finish(as_op(use("o")), use("signum")),
    )
    # A watch whose handle does not initialize (a signal's pipe: no descriptor) reports that status on every
    # `signal_next`; its handle memory goes with the watch (nothing to close).
    kit.dep(
        top,
        "ex_signal_watch_new",
        ["signum"],
        ["t_i32"],
        "signal_watch_t",
        let("w", as_watch(allocate(size_of("t_p_watch")))),
        let("h", allocate(uv_call("uv_handle_size", uv_constant("handle_signal")))),
        kit.set(watch(use("w"), "handle"), use("h")),
        kit.set(watch(use("w"), "op"), kit.null()),
        kit.set(watch(use("w"), "count"), i32(0)),
        kit.set(watch(use("w"), "signum"), use("signum")),
        kit.set(watch(use("w"), "status"), uv_call("uv_signal_init", loop(), use("h"))),
        kit.if_(
            kit.ge(watch(use("w"), "status"), builder.number(0)),
            uv_call("uv_handle_set_data", use("h"), kit.cast(use("w"), "t_pv")),
            kit.set(
                watch(use("w"), "status"),
                uv_call("uv_signal_start", use("h"), kit.fn_ptr("ex_on_watch"), use("signum")),
            ),
        ),
        kit.ret(builder.module_builder.as_(use("w"), kit.lo("own_signal_watch"))),
    )
    kit.dep(
        top,
        "ex_watch_cancel",
        ["o"],
        ["t_p_op"],
        "t_void",
        kit.set(watch(as_watch(operation_field(use("o"), "ctx")), "op"), kit.null()),
        finish(use("o"), uv_constant("e_canceled")),
    )
    kit.dep(
        top,
        "ex_signal_next",
        ["wr"],
        ["signal_watch_ref"],
        "op_t",
        let("w", raw(use("wr"))),
        let("o", call("ex_op_new", kit.num(0, "t_usize"))),
        kit.if_(
            kit.lt(watch(use("w"), "status"), builder.number(0)),
            finish(use("o"), watch(use("w"), "status")),
            kit.ret(own_op(use("o"))),
        ),
        kit.if_(not_null(watch(use("w"), "op")), finish(use("o"), uv_constant("e_busy")), kit.ret(own_op(use("o")))),
        kit.if_(
            kit.gt(watch(use("w"), "count"), builder.number(0)),
            increment(watch(use("w"), "count"), -1),
            finish(use("o"), watch(use("w"), "signum")),
            kit.ret(own_op(use("o"))),
        ),
        kit.set(watch(use("w"), "op"), kit.cast(use("o"), "t_pv")),
        kit.set(operation_field(use("o"), "ctx"), kit.cast(use("w"), "t_pv")),
        kit.set(operation_field(use("o"), "cancel"), kit.fn_ptr("ex_watch_cancel")),
        kit.ret(own_op(use("o"))),
    )

    # --- streams ---
    kit.dep(
        top,
        "ex_stream_closed",
        ["h"],
        ["t_pv"],
        "t_void",
        let("s", uv_call("uv_handle_get_data", use("h"))),
        free(use("h")),
        free(use("s")),
        increment(state("detached"), -1),
    )
    kit.dep(
        top,
        "ex_stream_close",
        ["s"],
        ["t_p_stream"],
        "t_void",
        # libuv never calls back a read or an accept once the handle closes: they complete here.
        let("r", stream(use("s"), "rop")),
        kit.if_(
            not_null(use("r")),
            kit.set(stream(use("s"), "rop"), kit.null()),
            finish(as_op(use("r")), uv_constant("e_canceled")),
        ),
        let("a", stream(use("s"), "aop")),
        kit.if_(
            not_null(use("a")),
            kit.set(stream(use("s"), "aop"), kit.null()),
            finish(as_op(use("a")), uv_constant("e_canceled")),
        ),
        increment(state("detached"), 1),
        uv_call("uv_close", stream(use("s"), "handle"), kit.fn_ptr("ex_stream_closed")),
    )
    owned("stream", "t_p_stream", call("ex_stream_close", use("self")))
    kit.dep(
        top,
        "ex_stream_alloc",
        ["handle_size"],
        ["t_usize"],
        "t_p_stream",
        let("s", as_stream(allocate(size_of("t_p_stream")))),
        kit.set(stream(use("s"), "handle"), allocate(use("handle_size"))),
        kit.set(stream(use("s"), "rop"), kit.null()),
        kit.set(stream(use("s"), "rbuf"), kit.null("t_pu8")),
        kit.set(stream(use("s"), "rlen"), kit.num(0, "t_usize")),
        kit.set(stream(use("s"), "aop"), kit.null()),
        kit.set(stream(use("s"), "conns"), i32(0)),
        kit.set(stream(use("s"), "lstatus"), i32(0)),
        uv_call("uv_handle_set_data", stream(use("s"), "handle"), kit.cast(use("s"), "t_pv")),
        kit.ret(use("s")),
    )
    kit.dep(
        top,
        "ex_tcp_new",
        [],
        [],
        "stream_t",
        let("s", call("ex_stream_alloc", uv_call("uv_handle_size", uv_constant("handle_tcp")))),
        checked(uv_call("uv_tcp_init", loop(), stream(use("s"), "handle"))),
        kit.ret(builder.module_builder.as_(use("s"), kit.lo("own_stream"))),
    )
    kit.dep(
        top,
        "ex_pipe_new",
        [],
        [],
        "stream_t",
        let("s", call("ex_stream_alloc", uv_call("uv_handle_size", uv_constant("handle_named_pipe")))),
        checked(uv_call("uv_pipe_init", loop(), stream(use("s"), "handle"), i32(0))),
        kit.ret(builder.module_builder.as_(use("s"), kit.lo("own_stream"))),
    )
    kit.dep(
        top,
        "ex_pipe_open",
        ["sr", "fd"],
        ["stream_ref", "t_i32"],
        "t_i32",
        kit.ret(uv_call("uv_pipe_open", stream(raw(use("sr")), "handle"), use("fd"))),
    )

    # writes
    kit.dep(
        top,
        "ex_on_write",
        ["req", "status"],
        ["t_pv", "t_i32"],
        "t_void",
        finish(as_op(uv_call("uv_req_get_data", use("req"))), use("status")),
    )
    kit.dep(
        top,
        "ex_write_raw",
        ["s", "data", "len"],
        ["t_p_stream", "t_pu8", "t_usize"],
        "t_p_op",
        let("o", call("ex_op_new", uv_call("uv_req_size", uv_constant("req_write")))),
        *copied(use("data"), use("len")),
        *buffer_auxiliary(kit.cast(use("copy"), "t_pu8"), use("len")),
        uv_call("uv_req_set_data", operation_field(use("o"), "req"), kit.cast(use("o"), "t_pv")),
        started(
            uv_call(
                "uv_write",
                operation_field(use("o"), "req"),
                stream(use("s"), "handle"),
                use("b"),
                kit.num(1, "t_u32"),
                kit.fn_ptr("ex_on_write"),
            )
        ),
        kit.ret(use("o")),
    )
    kit.dep(
        top,
        "ex_write",
        ["sr", "br", "at", "len"],
        ["stream_ref", "buf_ref", "t_usize", "t_usize"],
        "op_t",
        kit.ret(own_op(call("ex_write_raw", raw(use("sr")), span(raw(use("br")), use("at"), use("len")), use("len")))),
    )
    # A gather write: the ranges' descriptors in `o.aux` (an array of uv_bufs), as much as the stream takes at once
    # written straight from the caller's bytes (`uv_try_write`: nothing of theirs is kept), the rest (all of it while
    # earlier writes are queued, `uv.e_again`) copied into `o.data` and written from there, so the ranges are free
    # once the call returns, as `write`'s buffer is. The outcome is 0 or the error, as a write's.
    kit.dep(
        top,
        "ex_write_gather",
        ["sr", "sp"],
        ["stream_ref", "spans_t"],
        "op_t",
        let("h", stream(raw(use("sr")), "handle")),
        let("n", kit.num(builder.field(use("sp"), "len"), "t_usize")),
        let("o", call("ex_op_new", uv_call("uv_req_size", uv_constant("req_write")))),
        kit.if_(kit.eq(use("n"), builder.number(0)), finish(use("o"), i32(0)), kit.ret(own_op(use("o")))),
        let("b", kit.cast(allocate(kit.mul(size_of("t_p_uv_buf"), use("n"))), "t_p_uv_buf")),
        kit.set(operation_field(use("o"), "aux"), kit.cast(use("b"), "t_pv")),
        let("total", kit.num(0, "t_usize")),
        kit.for_(
            "i",
            kit.num(0, "t_usize"),
            use("n"),
            "spans",
            let("pt", builder.call(builder.field(use("sp"), "at"), use("i"))),
            kit.set(kit.fld(kit.add(use("b"), use("i")), "base"), builder.field(use("pt"), "data")),
            kit.set(kit.fld(kit.add(use("b"), use("i")), "len"), kit.num(builder.field(use("pt"), "len"), "t_usize")),
            kit.set(use("total"), kit.add(use("total"), kit.num(builder.field(use("pt"), "len"), "t_usize"))),
        ),
        kit.if_(kit.eq(use("total"), builder.number(0)), finish(use("o"), i32(0)), kit.ret(own_op(use("o")))),
        let("w", uv_call("uv_try_write", use("h"), use("b"), kit.wrap(use("n"), "t_u32"))),
        kit.if_(kit.eq(use("w"), uv_constant("e_again")), kit.set(use("w"), i32(0))),
        kit.if_(kit.lt(use("w"), builder.number(0)), finish(use("o"), use("w")), kit.ret(own_op(use("o")))),
        let("skip", kit.wrap(use("w"), "t_usize")),
        kit.if_(kit.eq(use("skip"), use("total")), finish(use("o"), i32(0)), kit.ret(own_op(use("o")))),
        # the rest: each range past what was written, in order
        *copied_space(kit.sub(use("total"), use("skip"))),
        let("off", kit.num(0, "t_usize")),
        kit.for_(
            "j",
            kit.num(0, "t_usize"),
            use("n"),
            "rest",
            let("bl", kit.fld(kit.add(use("b"), use("j")), "len")),
            kit.if_(
                kit.ge(use("skip"), use("bl")), kit.set(use("skip"), kit.sub(use("skip"), use("bl"))), kit.cont("rest")
            ),
            libc_call(
                "memcpy",
                kit.cast(kit.add(kit.cast(use("copy"), "t_pu8"), use("off")), "t_pv"),
                kit.cast(kit.add(kit.fld(kit.add(use("b"), use("j")), "base"), use("skip")), "t_pv"),
                kit.sub(use("bl"), use("skip")),
            ),
            kit.set(use("off"), kit.add(use("off"), kit.sub(use("bl"), use("skip")))),
            kit.set(use("skip"), kit.num(0, "t_usize")),
        ),
        kit.set(kit.fld(use("b"), "base"), kit.cast(use("copy"), "t_pu8")),
        kit.set(kit.fld(use("b"), "len"), use("off")),
        uv_call("uv_req_set_data", operation_field(use("o"), "req"), kit.cast(use("o"), "t_pv")),
        started(
            uv_call(
                "uv_write",
                operation_field(use("o"), "req"),
                use("h"),
                use("b"),
                kit.num(1, "t_u32"),
                kit.fn_ptr("ex_on_write"),
            )
        ),
        kit.ret(own_op(use("o"))),
    )
    # stdout: blocking writes of fd 1 on the thread pool (`uv_fs_write`), one in flight at a time (`out_cur`), the
    # rest queued in order (`out_head`/`out_tail`, `o.next`); a short write continues from where it stopped (`o.off`
    # of `o.cap`). The completion callback resubmits, so the write stores its address (`out_cb`) for the submit.
    kit.dep(
        top,
        "ex_stdout_submit",
        ["o"],
        ["t_p_op"],
        "t_i32",
        kit.set(state("out_cur"), kit.cast(use("o"), "t_pv")),
        let("b", kit.cast(operation_field(use("o"), "aux"), "t_p_uv_buf")),
        kit.set(
            kit.fld(use("b"), "base"),
            kit.add(kit.cast(operation_field(use("o"), "data"), "t_pu8"), operation_field(use("o"), "off")),
        ),
        kit.set(kit.fld(use("b"), "len"), kit.sub(operation_field(use("o"), "cap"), operation_field(use("o"), "off"))),
        let(
            "st",
            uv_call(
                "uv_fs_write",
                loop(),
                operation_field(use("o"), "req"),
                i32(1),
                use("b"),
                kit.num(1, "t_u32"),
                kit.num(-1, "t_i64"),
                state("out_cb"),
            ),
        ),
        kit.if_(
            kit.lt(use("st"), builder.number(0)),
            uv_call("uv_fs_req_cleanup", operation_field(use("o"), "req")),
            kit.set(state("out_cur"), kit.null()),
        ),
        kit.ret(use("st")),
    )
    # The queue runs on until a write is in flight or it is empty.
    kit.dep(
        top,
        "ex_stdout_pump",
        [],
        [],
        "t_void",
        kit.loop(
            "pump",
            kit.if_(not_null(state("out_cur")), kit.brk("pump")),
            let("n", state("out_head")),
            kit.if_(kit.is_null(use("n")), kit.brk("pump")),
            kit.set(state("out_head"), operation_field(as_op(use("n")), "next")),
            kit.if_(kit.is_null(state("out_head")), kit.set(state("out_tail"), kit.null())),
            let("st", call("ex_stdout_submit", as_op(use("n")))),
            kit.if_(kit.lt(use("st"), builder.number(0)), finish(as_op(use("n")), use("st"))),
        ),
    )
    kit.dep(
        top,
        "ex_on_stdout",
        ["req"],
        ["t_pv"],
        "t_void",
        let("r", kit.numc(uv_call("uv_fs_get_result", use("req")), "t_i64")),
        uv_call("uv_fs_req_cleanup", use("req")),
        let("o", as_op(uv_call("uv_req_get_data", use("req")))),
        kit.set(state("out_cur"), kit.null()),
        kit.if_else(
            kit.lt(use("r"), builder.number(0)),
            finish(use("o"), use("r")),
            sequence(
                kit.set(
                    operation_field(use("o"), "off"),
                    kit.add(operation_field(use("o"), "off"), call("ex_count", use("r"))),
                ),
                kit.if_else(
                    kit.lt(operation_field(use("o"), "off"), operation_field(use("o"), "cap")),
                    sequence(
                        let("st", call("ex_stdout_submit", use("o"))),
                        kit.if_(kit.lt(use("st"), builder.number(0)), finish(use("o"), use("st"))),
                    ),
                    finish(use("o"), kit.numc(operation_field(use("o"), "cap"), "t_i64")),
                ),
            ),
        ),
        call("ex_stdout_pump"),
    )
    # Released while queued: it leaves the queue; in flight, the write runs on and frees it.
    kit.dep(
        top,
        "ex_stdout_cancel",
        ["o"],
        ["t_p_op"],
        "t_void",
        kit.if_(kit.eq(kit.to_int(state("out_cur")), kit.to_int(use("o"))), kit.ret()),
        let("prev", kit.null()),
        let("cur", state("out_head")),
        kit.loop(
            "unlink",
            kit.if_(kit.is_null(use("cur")), kit.brk("unlink")),
            kit.if_(
                kit.eq(kit.to_int(use("cur")), kit.to_int(use("o"))),
                kit.if_else(
                    kit.is_null(use("prev")),
                    kit.set(state("out_head"), operation_field(use("o"), "next")),
                    kit.set(operation_field(as_op(use("prev")), "next"), operation_field(use("o"), "next")),
                ),
                kit.if_(
                    kit.eq(kit.to_int(state("out_tail")), kit.to_int(use("o"))), kit.set(state("out_tail"), use("prev"))
                ),
                kit.brk("unlink"),
            ),
            kit.set(use("prev"), use("cur")),
            kit.set(use("cur"), operation_field(as_op(use("cur")), "next")),
        ),
        finish(use("o"), uv_constant("e_canceled")),
    )
    kit.dep(
        top,
        "ex_stdout_raw",
        ["data", "len"],
        ["t_pu8", "t_usize"],
        "op_t",
        kit.set(state("out_cb"), kit.fn_ptr("ex_on_stdout")),
        let("o", call("ex_op_new", uv_call("uv_req_size", uv_constant("req_fs")))),
        *copied(use("data"), use("len")),
        *buffer_auxiliary(kit.cast(use("copy"), "t_pu8"), use("len")),
        kit.set(operation_field(use("o"), "cap"), use("len")),
        uv_call("uv_req_set_data", operation_field(use("o"), "req"), kit.cast(use("o"), "t_pv")),
        kit.set(operation_field(use("o"), "cancel"), kit.fn_ptr("ex_stdout_cancel")),
        kit.if_else(
            kit.is_null(state("out_tail")),
            kit.set(state("out_head"), kit.cast(use("o"), "t_pv")),
            kit.set(operation_field(as_op(state("out_tail")), "next"), kit.cast(use("o"), "t_pv")),
        ),
        kit.set(state("out_tail"), kit.cast(use("o"), "t_pv")),
        call("ex_stdout_pump"),
        kit.ret(own_op(use("o"))),
    )
    kit.dep(
        top,
        "ex_stdout_write",
        ["br", "at", "len"],
        ["buf_ref", "t_usize", "t_usize"],
        "op_t",
        kit.ret(call("ex_stdout_raw", span(raw(use("br")), use("at"), use("len")), use("len"))),
    )
    # The drop of an owned buffer an operation holds (`o.data`, its `ddrop`): adopted back, dropped.
    kit.dep(
        top,
        "ex_buf_drop",
        ["pb"],
        ["t_pv"],
        "t_void",
        let(
            "__b",
            builder.module_builder.as_(builder.module_builder.as_(use("pb"), kit.lo("buf_raw")), kit.lo("buf_own")),
        ),
    )
    # A write of an owned buffer: the operation takes it (dropped once libuv is done), so nothing is copied.
    kit.dep(
        top,
        "ex_write_own",
        ["sr", "b", "len"],
        ["stream_ref", "buf_t", "t_usize"],
        "op_t",
        let("hb", tm.sys_forget(builder, use("b"), kit.lof("destructor", "forget_key"))),
        let("base", span(use("hb"), kit.num(0, "t_usize"), use("len"))),
        let("o", call("ex_op_new", uv_call("uv_req_size", uv_constant("req_write")))),
        kit.set(operation_field(use("o"), "data"), use("hb")),
        kit.set(operation_field(use("o"), "ddrop"), kit.fn_ptr("ex_buf_drop")),
        *buffer_auxiliary(use("base"), use("len")),
        uv_call("uv_req_set_data", operation_field(use("o"), "req"), kit.cast(use("o"), "t_pv")),
        started(
            uv_call(
                "uv_write",
                operation_field(use("o"), "req"),
                stream(raw(use("sr")), "handle"),
                use("b"),
                kit.num(1, "t_u32"),
                kit.fn_ptr("ex_on_write"),
            )
        ),
        kit.ret(own_op(use("o"))),
    )
    kit.dep(
        top,
        "ex_shutdown",
        ["sr"],
        ["stream_ref"],
        "op_t",
        let("o", call("ex_op_new", uv_call("uv_req_size", uv_constant("req_shutdown")))),
        uv_call("uv_req_set_data", operation_field(use("o"), "req"), kit.cast(use("o"), "t_pv")),
        started(
            uv_call(
                "uv_shutdown",
                operation_field(use("o"), "req"),
                stream(raw(use("sr")), "handle"),
                kit.fn_ptr("ex_on_write"),
            )
        ),
        kit.ret(own_op(use("o"))),
    )

    kit.dep(
        top,
        "ex_settle",
        [],
        [],
        "t_void",
        kit.loop(
            "settle",
            kit.if_(
                builder.module_builder.operator_and(
                    kit.eq(state("detached"), builder.number(0)), kit.is_null(state("out_cur"))
                ),
                kit.brk("settle"),
            ),
            kit.if_(kit.eq(uv_call("uv_run", loop(), uv_constant("run_once")), builder.number(0)), kit.brk("settle")),
        ),
    )
    kit.dep(
        top,
        "ex_run",
        [],
        [],
        "t_i32",
        # from inside a task: a bug
        kit.if_(kit.ne(state("running"), builder.number(0)), trap()),
        kit.set(state("running"), i32(1)),
        kit.loop(
            "run",
            kit.loop(
                "drain",
                let("t", state("head")),
                kit.if_(kit.is_null(use("t")), kit.brk("drain")),
                kit.set(state("head"), task(use("t"), "next")),
                kit.if_(kit.is_null(state("head")), kit.set(state("tail"), kit.null())),
                kit.set(task(use("t"), "queued"), i32(0)),
                kit.set(state("current"), use("t")),
                let("done", builder.call(kit.fn_of(task(use("t"), "resume"), "resume_fn_t"), task(use("t"), "frame"))),
                kit.set(state("current"), kit.null()),
                kit.if_(use("done"), call("ex_task_end", use("t"))),
            ),
            kit.if_(kit.ne(state("stop"), builder.number(0)), kit.brk("run")),
            kit.if_(kit.eq(state("live"), builder.number(0)), kit.brk("run")),
            let("active", uv_call("uv_run", loop(), uv_constant("run_once"))),
            # Nothing pending in libuv and nothing woken: the remaining tasks wait for what never comes.
            kit.if_(
                builder.module_builder.operator_and(
                    kit.eq(use("active"), builder.number(0)), kit.is_null(state("head"))
                ),
                kit.brk("run"),
            ),
        ),
        let("stuck", state("live")),
        kit.if_(kit.ne(state("stop"), builder.number(0)), kit.set(use("stuck"), i32(0))),
        kit.if_(
            kit.gt(state("live"), builder.number(0)),
            kit.set(state("stopping"), i32(1)),
            kit.loop(
                "teardown",
                let("t", state("all")),
                kit.if_(kit.is_null(use("t")), kit.brk("teardown")),
                builder.call(kit.fn_of(task(use("t"), "destroy"), "destroy_fn_t"), task(use("t"), "frame")),
                call("ex_task_end", use("t")),
            ),
            kit.set(state("stopping"), i32(0)),
            kit.set(state("head"), kit.null()),
            kit.set(state("tail"), kit.null()),
        ),
        call("ex_settle"),
        kit.set(state("stop"), i32(0)),
        kit.set(state("running"), i32(0)),
        kit.ret(use("stuck")),
    )
    kit.dep(
        top,
        "ex_teardown",
        [],
        [],
        "t_void",
        # from inside a task, or with tasks spawned and not run: a bug
        kit.if_(kit.ne(state("running"), builder.number(0)), trap()),
        kit.if_(kit.ne(state("live"), builder.number(0)), trap()),
        # a handle still open (a stream, a signal watch) fails the close: a bug
        checked(uv_call("uv_loop_close", loop())),
        uv_call("uv_library_shutdown", builder.tuple()),
    )

    # reads
    kit.dep(
        top,
        "ex_on_alloc",
        ["h", "suggested", "buf"],
        ["t_pv", "t_usize", "t_p_uv_buf"],
        "t_void",
        let("s", as_stream(uv_call("uv_handle_get_data", use("h")))),
        kit.set(kit.fld(use("buf"), "base"), stream(use("s"), "rbuf")),
        kit.set(kit.fld(use("buf"), "len"), stream(use("s"), "rlen")),
    )
    kit.dep(
        top,
        "ex_on_read",
        ["h", "nread", "buf"],
        ["t_pv", "t_isize", "t_p_uv_buf"],
        "t_void",
        # Nothing read (EAGAIN): libuv calls again when there is.
        kit.if_(kit.eq(use("nread"), builder.number(0)), kit.ret()),
        let("s", as_stream(uv_call("uv_handle_get_data", use("h")))),
        checked(uv_call("uv_read_stop", use("h"))),
        let("o", stream(use("s"), "rop")),
        kit.set(stream(use("s"), "rop"), kit.null()),
        finish(as_op(use("o")), use("nread")),
    )
    kit.dep(
        top,
        "ex_read_cancel",
        ["o"],
        ["t_p_op"],
        "t_void",
        let("s", as_stream(operation_field(use("o"), "ctx"))),
        checked(uv_call("uv_read_stop", stream(use("s"), "handle"))),
        kit.set(stream(use("s"), "rop"), kit.null()),
        finish(use("o"), uv_constant("e_canceled")),
    )
    kit.dep(
        top,
        "ex_read_start",
        ["s", "base", "len"],
        ["t_p_stream", "t_pu8", "t_usize"],
        "t_p_op",
        let("o", call("ex_op_new", kit.num(0, "t_usize"))),
        kit.if_(not_null(stream(use("s"), "rop")), finish(use("o"), uv_constant("e_busy")), kit.ret(use("o"))),
        kit.set(stream(use("s"), "rbuf"), use("base")),
        kit.set(stream(use("s"), "rlen"), use("len")),
        kit.set(stream(use("s"), "rop"), kit.cast(use("o"), "t_pv")),
        let(
            "st",
            uv_call("uv_read_start", stream(use("s"), "handle"), kit.fn_ptr("ex_on_alloc"), kit.fn_ptr("ex_on_read")),
        ),
        kit.if_(
            kit.lt(use("st"), builder.number(0)),
            kit.set(stream(use("s"), "rop"), kit.null()),
            finish(use("o"), use("st")),
            kit.ret(use("o")),
        ),
        kit.set(operation_field(use("o"), "ctx"), kit.cast(use("s"), "t_pv")),
        kit.set(operation_field(use("o"), "cancel"), kit.fn_ptr("ex_read_cancel")),
        kit.ret(use("o")),
    )

    # connections
    kit.dep(
        top,
        "ex_accept_into",
        ["s", "o"],
        ["t_p_stream", "t_p_op"],
        "t_void",
        finish(
            use("o"),
            uv_call(
                "uv_accept",
                stream(use("s"), "handle"),
                stream(as_stream(operation_field(use("o"), "target")), "handle"),
            ),
        ),
    )
    kit.dep(
        top,
        "ex_on_connection",
        ["server", "status"],
        ["t_pv", "t_i32"],
        "t_void",
        let("s", as_stream(uv_call("uv_handle_get_data", use("server")))),
        let("o", stream(use("s"), "aop")),
        # Nobody accepting: the connection, or the error, waits for the next accept.
        kit.if_(
            kit.is_null(use("o")),
            kit.if_else(
                kit.lt(use("status"), builder.number(0)),
                kit.set(stream(use("s"), "lstatus"), use("status")),
                increment(stream(use("s"), "conns"), 1),
            ),
            kit.ret(),
        ),
        kit.set(stream(use("s"), "aop"), kit.null()),
        kit.if_else(
            kit.lt(use("status"), builder.number(0)),
            finish(as_op(use("o")), use("status")),
            call("ex_accept_into", use("s"), as_op(use("o"))),
        ),
    )
    kit.dep(
        top,
        "ex_tcp_listen",
        ["sr", "host", "port", "backlog"],
        ["stream_ref", "buf_ref", "t_u16", "t_i32"],
        "t_i32",
        let("hz", call("ex_text_z", use("host"))),
        kit.if_(builder.not_(call("ex_text_whole", use("hz"))), kit.ret(kit.num(uv_constant("e_inval"), "t_i32"))),
        let("h", stream(raw(use("sr")), "handle")),
        # the address, a stack local (as `ex_tcp_port`'s): filled by `uv_ip4_addr`, read by the bind
        let("sn", builder.call(kit.lof("values", "zero"), kit.lo("t_sockname"))),
        let(
            "addr",
            kit.cast(
                builder.call(
                    kit.lof("llvm", "addr_of"),
                    builder.record(entry("value", builder.field(use("sn"), "sa")), entry("to", kit.lo("t_pv"))),
                ),
                "t_p_sockaddr_in",
            ),
        ),
        let("r", uv_call("uv_ip4_addr", _buffer_data(kit, use("hz")), kit.numc(use("port"), "t_i32"), use("addr"))),
        kit.if_(
            kit.eq(use("r"), builder.number(0)),
            kit.set(use("r"), uv_call("uv_tcp_bind", use("h"), use("addr"), kit.num(0, "t_u32"))),
        ),
        kit.if_(
            kit.eq(use("r"), builder.number(0)),
            kit.set(use("r"), uv_call("uv_listen", use("h"), use("backlog"), kit.fn_ptr("ex_on_connection"))),
        ),
        kit.ret(use("r")),
    )
    kit.dep(
        top,
        "ex_accept_cancel",
        ["o"],
        ["t_p_op"],
        "t_void",
        kit.set(stream(as_stream(operation_field(use("o"), "ctx")), "aop"), kit.null()),
        finish(use("o"), uv_constant("e_canceled")),
    )
    kit.dep(
        top,
        "ex_accept_start",
        ["s", "c"],
        ["t_p_stream", "t_p_stream"],
        "t_p_op",
        let("o", call("ex_op_new", kit.num(0, "t_usize"))),
        kit.set(operation_field(use("o"), "target"), kit.cast(use("c"), "t_pv")),
        let("lerr", stream(use("s"), "lstatus")),
        # An error is reported once: the next accept tries again.
        kit.if_(
            kit.lt(use("lerr"), builder.number(0)),
            kit.set(stream(use("s"), "lstatus"), i32(0)),
            finish(use("o"), use("lerr")),
            kit.ret(use("o")),
        ),
        kit.if_(not_null(stream(use("s"), "aop")), finish(use("o"), uv_constant("e_busy")), kit.ret(use("o"))),
        kit.if_(
            kit.gt(stream(use("s"), "conns"), builder.number(0)),
            increment(stream(use("s"), "conns"), -1),
            call("ex_accept_into", use("s"), use("o")),
            kit.ret(use("o")),
        ),
        kit.set(stream(use("s"), "aop"), kit.cast(use("o"), "t_pv")),
        kit.set(operation_field(use("o"), "ctx"), kit.cast(use("s"), "t_pv")),
        kit.set(operation_field(use("o"), "cancel"), kit.fn_ptr("ex_accept_cancel")),
        kit.ret(use("o")),
    )

    # --- files ---
    # A file is `{fd, ops, closing}`: an operation libuv's thread pool may still be running holds it (`o.ctx`,
    # `ops`), so the descriptor closes after the last of them and is never reused under one.
    kit.dep(
        top,
        "ex_fd_close",
        ["fd"],
        ["t_i32"],
        "t_void",
        # Synchronously (no callback): a drop cannot wait.
        let("req", allocate(uv_call("uv_req_size", uv_constant("req_fs")))),
        uv_call("uv_fs_close", loop(), use("req"), use("fd"), kit.null()),
        uv_call("uv_fs_req_cleanup", use("req")),
        free(use("req")),
    )
    kit.dep(
        top,
        "ex_file_close",
        ["f"],
        ["t_p_file"],
        "t_void",
        call("ex_fd_close", kit.fld(use("f"), "fd")),
        free(kit.cast(use("f"), "t_pv")),
    )
    kit.dep(
        top,
        "ex_file_drop",
        ["f"],
        ["t_p_file"],
        "t_void",
        kit.set(kit.fld(use("f"), "closing"), i32(1)),
        kit.if_(kit.eq(kit.fld(use("f"), "ops"), builder.number(0)), call("ex_file_close", use("f"))),
    )
    owned("file", "t_p_file", call("ex_file_drop", use("self")))
    kit.dep(
        top,
        "ex_file_raw",
        ["fd"],
        ["t_i32"],
        "t_p_file",
        let("f", kit.cast(allocate(size_of("t_p_file")), "t_p_file")),
        kit.set(kit.fld(use("f"), "fd"), use("fd")),
        kit.set(kit.fld(use("f"), "ops"), i32(0)),
        kit.set(kit.fld(use("f"), "closing"), i32(0)),
        kit.ret(use("f")),
    )
    kit.dep(
        top,
        "ex_file_new",
        ["fd"],
        ["t_i32"],
        "file_t",
        kit.ret(builder.module_builder.as_(call("ex_file_raw", use("fd")), kit.lo("own_file"))),
    )
    kit.dep(top, "ex_file_fd", ["fr"], ["file_ref"], "t_i32", kit.ret(kit.fld(raw(use("fr")), "fd")))
    top.append(builder.let("union", builder.import_local("union", "union-llvm.atz")))

    def taken(name, union_name, variant, payload, pointer_type, adopt, release_untaken):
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
        for variant_name in [variant, "err"]:
            top.append(
                builder.let(
                    f"{union_name}_{variant_name}",
                    builder.call_method(
                        builder.field(builder.use(union_name), "make"), "get", builder.string(variant_name)
                    ),
                )
            )
        kit.dep(
            top,
            f"ex_{name}_release",
            ["o"],
            ["t_p_op"],
            "t_void",
            let("r", operation_field(use("o"), "ctx")),
            kit.if_(
                not_null(use("r")),
                kit.set(operation_field(use("o"), "ctx"), kit.null()),
                release_untaken(kit.cast(use("r"), pointer_type)),
            ),
            call("ex_op_release", use("o")),
        )
        owned(name, "t_p_op", call(f"ex_{name}_release", use("self")))
        kit.dep(top, f"ex_{name}_ready", ["or"], [name + "_ref"], "t_i1", kit.ret(call("ex_op_done", raw(use("or")))))
        kit.dep(
            top,
            f"ex_{name}_take",
            ["or"],
            [name + "_ref"],
            union_name + "_t",
            let("o", raw(use("or"))),
            let("r", operation_field(use("o"), "ctx")),
            kit.if_(
                not_null(use("r")),
                kit.set(operation_field(use("o"), "ctx"), kit.null()),
                kit.ret(
                    builder.call(
                        kit.lo(f"{union_name}_{variant}"),
                        builder.module_builder.as_(kit.cast(use("r"), pointer_type), kit.lo(adopt)),
                    )
                ),
            ),
            kit.ret(builder.call(kit.lo(union_name + "_err"), kit.wrap(call("ex_op_take", use("o")), "t_i32"))),
        )

    # `opened`: what `fs_open` yields, the owned file or the status; released untaken, the descriptor closes.
    taken("fs_open", "opened", "file", "file_t", "t_p_file", "own_file", lambda file: call("ex_file_drop", file))
    kit.dep(
        top,
        "ex_file_op_done",
        ["o"],
        ["t_p_op"],
        "t_void",
        kit.if_(kit.is_null(operation_field(use("o"), "ctx")), kit.ret()),
        let("f", kit.cast(operation_field(use("o"), "ctx"), "t_p_file")),
        kit.set(operation_field(use("o"), "ctx"), kit.null()),
        increment(kit.fld(use("f"), "ops"), -1),
        kit.if_(
            builder.module_builder.operator_and(
                kit.ne(kit.fld(use("f"), "closing"), builder.number(0)),
                kit.eq(kit.fld(use("f"), "ops"), builder.number(0)),
            ),
            call("ex_file_close", use("f")),
        ),
    )
    kit.dep(
        top,
        "ex_fs_cancel",
        ["o"],
        ["t_p_op"],
        "t_void",
        # The callback still comes (`uv.e_canceled`, or the result if the thread pool had started): that frees it.
        uv_call("uv_cancel", operation_field(use("o"), "req")),
    )
    kit.dep(
        top,
        "ex_on_fs",
        ["req"],
        ["t_pv"],
        "t_void",
        let("r", uv_call("uv_fs_get_result", use("req"))),
        uv_call("uv_fs_req_cleanup", use("req")),
        let("o", as_op(uv_call("uv_req_get_data", use("req")))),
        call("ex_file_op_done", use("o")),
        finish(use("o"), use("r")),
    )
    kit.dep(
        top,
        "ex_on_fs_open",
        ["req"],
        ["t_pv"],
        "t_void",
        let("r", uv_call("uv_fs_get_result", use("req"))),
        uv_call("uv_fs_req_cleanup", use("req")),
        let("o", as_op(uv_call("uv_req_get_data", use("req")))),
        kit.if_(
            kit.ge(use("r"), builder.number(0)),
            # Released while opening: nobody will own the descriptor.
            kit.if_else(
                kit.ne(operation_field(use("o"), "abandoned"), builder.number(0)),
                call("ex_fd_close", kit.wrap(use("r"), "t_i32")),
                kit.set(
                    operation_field(use("o"), "ctx"), kit.cast(call("ex_file_raw", kit.wrap(use("r"), "t_i32")), "t_pv")
                ),
            ),
        ),
        finish(use("o"), use("r")),
    )
    kit.dep(
        top,
        "ex_on_fs_stat",
        ["req"],
        ["t_pv"],
        "t_void",
        let("r", uv_call("uv_fs_get_result", use("req"))),
        kit.if_(
            kit.ge(use("r"), builder.number(0)),
            let("st", uv_call("uv_fs_get_statbuf", use("req"))),
            kit.if_else(
                kit.eq(
                    builder.module_builder.operator_and(kit.fld(use("st"), "mode"), uv_constant("s_ifmt")),
                    uv_constant("s_ifreg"),
                ),
                kit.set(use("r"), kit.numc(kit.fld(use("st"), "size"), "t_i64")),
                kit.set(use("r"), uv_constant("e_isdir")),
            ),
        ),
        uv_call("uv_fs_req_cleanup", use("req")),
        let("o", as_op(uv_call("uv_req_get_data", use("req")))),
        call("ex_file_op_done", use("o")),
        finish(use("o"), use("r")),
    )
    kit.dep(
        top,
        "ex_on_fs_read",
        ["req"],
        ["t_pv"],
        "t_void",
        let("r", kit.numc(uv_call("uv_fs_get_result", use("req")), "t_i64")),
        uv_call("uv_fs_req_cleanup", use("req")),
        let("o", as_op(uv_call("uv_req_get_data", use("req")))),
        # The bytes reach the caller's buffer only while the caller still holds the operation.
        kit.if_(
            builder.module_builder.operator_and(
                kit.eq(operation_field(use("o"), "abandoned"), builder.number(0)), kit.gt(use("r"), builder.number(0))
            ),
            libc_call(
                "memcpy",
                operation_field(use("o"), "target"),
                operation_field(use("o"), "data"),
                call("ex_count", use("r")),
            ),
        ),
        call("ex_file_op_done", use("o")),
        finish(use("o"), use("r")),
    )
    kit.dep(
        top,
        "ex_on_fs_realpath",
        ["req"],
        ["t_pv"],
        "t_void",
        let("r", uv_call("uv_fs_get_result", use("req"))),
        let("o", as_op(uv_call("uv_req_get_data", use("req")))),
        kit.if_(
            kit.ge(use("r"), builder.number(0)),
            let("p", uv_call("uv_fs_get_ptr", use("req"))),
            let("n", libc_call("strlen", kit.cast(use("p"), "t_pu8"))),
            kit.set(use("r"), kit.numc(use("n"), "t_i64")),
            kit.if_else(
                kit.ge(use("n"), operation_field(use("o"), "cap")),
                kit.set(use("r"), uv_constant("e_nametoolong")),
                kit.if_(
                    kit.eq(operation_field(use("o"), "abandoned"), builder.number(0)),
                    libc_call(
                        "memcpy", operation_field(use("o"), "target"), use("p"), kit.add(use("n"), builder.number(1))
                    ),
                ),
            ),
        ),
        uv_call("uv_fs_req_cleanup", use("req")),
        finish(use("o"), use("r")),
    )

    def file_system_dependency(
        name, parameters, parameter_types, start, callback="ex_on_fs", before=(), owns=None, file=None, text=None
    ):
        """An fs operation: a request (data: the operation), `pre` statements, then `start(cb)`; owned as the
        adopting type `owns` when given (it refers to nothing the caller holds), else the raw operation a pending
        value holds. `file`: the parameter of the file it holds until libuv is done. `text`: the parameter that is a
        text (`buf_ref`), copied NUL-terminated as `<text>_z` for `start` (libuv copies it again before returning);
        one holding a NUL byte completes the operation with `uv.e_inval` without starting it (the request was never
        initialized, so nothing of it is cleaned up)."""
        copy = [let(text + "_z", call("ex_text_z", use(text)))] if text else []
        if text:
            undo = [kit.set(operation_field(use("o"), "cancel"), kit.null()), call("ex_file_op_done", use("o"))]

            def run(callback_name):
                return kit.if_else(
                    call("ex_text_whole", use(text + "_z")),
                    started(
                        start(callback_name), *undo, uv_call("uv_fs_req_cleanup", operation_field(use("o"), "req"))
                    ),
                    sequence(*undo, finish(use("o"), kit.num(uv_constant("e_inval"), "t_i32"))),
                )

        else:

            def run(callback_name):
                return started(
                    start(callback_name),
                    kit.set(operation_field(use("o"), "cancel"), kit.null()),
                    uv_call("uv_fs_req_cleanup", operation_field(use("o"), "req")),
                    call("ex_file_op_done", use("o")),
                )

        holds = (
            [
                let("f", raw(use(file))),
                kit.set(operation_field(use("o"), "ctx"), kit.cast(use("f"), "t_pv")),
                increment(kit.fld(use("f"), "ops"), 1),
            ]
            if file
            else []
        )
        kit.dep(
            top,
            name,
            parameters,
            parameter_types,
            owns + "_t" if owns else "t_p_op",
            let("o", call("ex_op_new", uv_call("uv_req_size", uv_constant("req_fs")))),
            uv_call("uv_req_set_data", operation_field(use("o"), "req"), kit.cast(use("o"), "t_pv")),
            *copy,
            *before,
            *holds,
            kit.set(operation_field(use("o"), "cancel"), kit.fn_ptr("ex_fs_cancel")),
            run(kit.fn_ptr(callback)),
            kit.ret(builder.module_builder.as_(use("o"), kit.lo("own_" + owns)) if owns else use("o")),
        )

    def descriptor():
        return kit.fld(use("f"), "fd")

    file_system_dependency(
        "ex_fs_open",
        ["path", "flags", "mode"],
        ["buf_ref", "t_i32", "t_i32"],
        lambda callback: uv_call(
            "uv_fs_open",
            loop(),
            operation_field(use("o"), "req"),
            _buffer_data(kit, use("path_z")),
            use("flags"),
            use("mode"),
            callback,
        ),
        callback="ex_on_fs_open",
        owns="fs_open",
        text="path",
    )
    file_system_dependency(
        "ex_fs_fstat",
        ["file"],
        ["file_ref"],
        lambda callback: uv_call("uv_fs_fstat", loop(), operation_field(use("o"), "req"), descriptor(), callback),
        callback="ex_on_fs_stat",
        owns="op",
        file="file",
    )
    file_system_dependency(
        "ex_fs_read_start",
        ["file", "base", "len", "offset"],
        ["file_ref", "t_pu8", "t_usize", "t_i64"],
        lambda callback: uv_call(
            "uv_fs_read",
            loop(),
            operation_field(use("o"), "req"),
            descriptor(),
            use("b"),
            kit.num(1, "t_u32"),
            use("offset"),
            callback,
        ),
        callback="ex_on_fs_read",
        before=[
            kit.set(operation_field(use("o"), "target"), kit.cast(use("base"), "t_pv")),
            *copied_space(use("len")),
            *buffer_auxiliary(kit.cast(use("copy"), "t_pu8"), use("len")),
        ],
        file="file",
    )
    file_system_dependency(
        "ex_fs_write",
        ["file", "br", "at", "len", "offset"],
        ["file_ref", "buf_ref", "t_usize", "t_usize", "t_i64"],
        lambda callback: uv_call(
            "uv_fs_write",
            loop(),
            operation_field(use("o"), "req"),
            descriptor(),
            use("b"),
            kit.num(1, "t_u32"),
            use("offset"),
            callback,
        ),
        before=copied(span(raw(use("br")), use("at"), use("len")), use("len"))
        + buffer_auxiliary(kit.cast(use("copy"), "t_pu8"), use("len")),
        owns="op",
        file="file",
    )
    file_system_dependency(
        "ex_fs_realpath_start",
        ["path", "base", "cap"],
        ["buf_ref", "t_pu8", "t_usize"],
        lambda callback: uv_call(
            "uv_fs_realpath", loop(), operation_field(use("o"), "req"), _buffer_data(kit, use("path_z")), callback
        ),
        callback="ex_on_fs_realpath",
        before=[
            kit.set(operation_field(use("o"), "target"), kit.cast(use("base"), "t_pv")),
            kit.set(operation_field(use("o"), "cap"), use("cap")),
        ],
        text="path",
    )

    # --- addresses: `resolve` yields an owned addrinfo list, `tcp_connect` connects a stream to one of its entries ---
    owned("addrs", "t_pv", uv_call("uv_freeaddrinfo", use("self")))
    kit.dep(
        top,
        "ex_addrs_len",
        ["ar"],
        ["addrs_ref"],
        "t_usize",
        let("n", kit.num(0, "t_usize")),
        let("a", raw(use("ar"))),
        kit.loop(
            "count",
            kit.if_(kit.is_null(use("a")), kit.brk("count")),
            increment(use("n"), 1),
            kit.set(use("a"), kit.fld(kit.cast(use("a"), "t_p_addrinfo"), "next")),
        ),
        kit.ret(use("n")),
    )
    # The socket address of entry `i` of the list `a`: an index past its end is a bug.
    kit.dep(
        top,
        "ex_addr_at",
        ["a", "i"],
        ["t_pv", "t_usize"],
        "t_pv",
        let("cur", use("a")),
        let("n", use("i")),
        kit.loop(
            "walk",
            kit.if_(kit.is_null(use("cur")), trap()),
            kit.if_(kit.eq(use("n"), builder.number(0)), kit.brk("walk")),
            kit.set(use("cur"), kit.fld(kit.cast(use("cur"), "t_p_addrinfo"), "next")),
            kit.set(use("n"), kit.sub(use("n"), builder.number(1))),
        ),
        kit.ret(kit.fld(kit.cast(use("cur"), "t_p_addrinfo"), "addr")),
    )
    # The list reaches the caller only while the caller still holds the operation.
    kit.dep(
        top,
        "ex_on_resolve",
        ["req", "status", "res"],
        ["t_pv", "t_i32", "t_pv"],
        "t_void",
        let("o", as_op(uv_call("uv_req_get_data", use("req")))),
        kit.if_(
            not_null(use("res")),
            kit.if_else(
                kit.ne(operation_field(use("o"), "abandoned"), builder.number(0)),
                uv_call("uv_freeaddrinfo", use("res")),
                kit.set(operation_field(use("o"), "ctx"), use("res")),
            ),
        ),
        finish(use("o"), use("status")),
    )
    # `resolved`: what `resolve` yields, the owned list or the status; released untaken, the list is freed.
    taken(
        "resolve",
        "resolved",
        "addrs",
        "addrs_t",
        "t_pv",
        "own_addrs",
        lambda addresses: uv_call("uv_freeaddrinfo", addresses),
    )
    # The hints (`o.aux`: stream sockets, any family) are the operation's; the host (copied NUL-terminated: a NUL
    # byte inside it is `uv.e_inval`, the operation completing at once) and the service text (the port, decimal, in a
    # call-local buffer) are copied by libuv before `uv_getaddrinfo` returns, so nothing of the caller's is kept.
    kit.dep(
        top,
        "ex_resolve",
        ["host", "port", "ms"],
        ["buf_ref", "t_u16", "t_u64"],
        "resolve_t",
        let("o", call("ex_op_new", uv_call("uv_req_size", uv_constant("req_getaddrinfo")))),
        uv_call("uv_req_set_data", operation_field(use("o"), "req"), kit.cast(use("o"), "t_pv")),
        let("hints", kit.cast(allocate(size_of("t_p_addrinfo")), "t_p_addrinfo")),
        libc_call("memset", kit.cast(use("hints"), "t_pv"), i32(0), size_of("t_p_addrinfo")),
        kit.set(kit.fld(use("hints"), "family"), kit.num(uv_constant("af_unspec"), "t_i32")),
        kit.set(kit.fld(use("hints"), "socktype"), kit.num(uv_constant("sock_stream"), "t_i32")),
        kit.set(operation_field(use("o"), "aux"), kit.cast(use("hints"), "t_pv")),
        let("hz", call("ex_text_z", use("host"))),
        let("service", builder.call(kit.lo("buf_new_empty"), builder.tuple())),
        kit.m(use("service"), "zeroed", kit.num(SERVICE_LENGTH, "t_usize")),
        libc_call(
            "snprintf",
            _buffer_data(kit, use("service")),
            kit.num(SERVICE_LENGTH, "t_usize"),
            kit.cstr("s_port_fmt"),
            kit.numc(use("port"), "t_i32"),
        ),
        kit.set(operation_field(use("o"), "cancel"), kit.fn_ptr("ex_fs_cancel")),
        started(
            builder.if_else(
                call("ex_text_whole", use("hz")),
                uv_call(
                    "uv_getaddrinfo",
                    loop(),
                    operation_field(use("o"), "req"),
                    kit.fn_ptr("ex_on_resolve"),
                    _buffer_data(kit, use("hz")),
                    _buffer_data(kit, use("service")),
                    kit.cast(use("hints"), "t_pv"),
                ),
                kit.num(uv_constant("e_inval"), "t_i32"),
            ),
            kit.set(operation_field(use("o"), "cancel"), kit.null()),
        ),
        # past the deadline the resolve is ready with `uv.e_timedout`; releasing it cancels it while still queued
        kit.ret(builder.module_builder.as_(call("ex_op_arm", use("o"), use("ms")), kit.lo("own_resolve"))),
    )
    # A connect request completes with a status, as a write does (`ex_on_write`); it is never cancelled: released,
    # it runs on, and closing the stream completes it.
    kit.dep(
        top,
        "ex_connect_start",
        ["s", "addr"],
        ["t_p_stream", "t_pv"],
        "t_p_op",
        let("o", call("ex_op_new", uv_call("uv_req_size", uv_constant("req_connect")))),
        uv_call("uv_req_set_data", operation_field(use("o"), "req"), kit.cast(use("o"), "t_pv")),
        started(
            uv_call(
                "uv_tcp_connect",
                operation_field(use("o"), "req"),
                stream(use("s"), "handle"),
                use("addr"),
                kit.fn_ptr("ex_on_write"),
            )
        ),
        kit.ret(use("o")),
    )
    # The port of a TCP stream's own address (big endian in the sockaddr, at the same place for IPv4 and IPv6).
    kit.dep(
        top,
        "ex_tcp_port",
        ["sr"],
        ["stream_ref"],
        "t_i32",
        let("sn", builder.call(kit.lof("values", "zero"), kit.lo("t_sockname"))),
        kit.set(builder.field(use("sn"), "len"), kit.num(SOCKADDR_STORAGE, "t_i32")),
        let(
            "sa",
            builder.call(
                kit.lof("llvm", "addr_of"),
                builder.record(entry("value", builder.field(use("sn"), "sa")), entry("to", kit.lo("t_pv"))),
            ),
        ),
        let(
            "lenp",
            builder.call(
                kit.lof("llvm", "addr_of"), builder.record(entry("value", use("sn")), entry("to", kit.lo("t_pv")))
            ),
        ),
        let("r", uv_call("uv_tcp_getsockname", stream(raw(use("sr")), "handle"), use("sa"), use("lenp"))),
        kit.if_(
            kit.eq(use("r"), builder.number(0)),
            let("be", kit.numc(kit.fld(kit.cast(use("sa"), "t_p_sockaddr_in"), "port"), "t_i32")),
            kit.set(
                use("r"),
                kit.add(
                    kit.div(use("be"), builder.number(256)),
                    kit.mul(kit.rem(use("be"), builder.number(256)), builder.number(256)),
                ),
            ),
        ),
        kit.ret(use("r")),
    )

    # --- pending values: an operation next to raw pointers to the resources it uses, which it borrows ---
    # Each constructor is a lifetime function (lifetimes.call_of): a resource is an input borrow of the function (a
    # buffer mutable, a stream or event shared), so the pending value it returns holds a loan on the caller's binding
    # of it until it is dropped; the record keeps the plain pointers (the loans keep what they point at alive).
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes-sys.atz")))
    underlying = {"stream": "t_p_stream", "buf": "buf_raw", "event": "event_raw", "addrs": "t_pv"}
    borrowed = {"stream": "stream_ref", "buf": "buf_mut", "event": "event_ref", "addrs": "addrs_ref", "text": "buf_ref"}
    for name, parameters, fields, start in PENDING_FUNCTIONS:
        prefix = "pd_" + name
        kinds = dict(parameters)

        def parameter_type(parameter_name, kind, prefix=prefix):
            return prefix + "_in_" + parameter_name if kind in borrowed else kind

        for level, (parameter_name, kind) in enumerate(parameters):
            if kind in borrowed:
                top.append(
                    builder.let(
                        parameter_type(parameter_name, kind),
                        builder.call(
                            builder.field(use("lifetimes"), "input"),
                            builder.record(entry("level", builder.number(level)), entry("type", use(borrowed[kind]))),
                        ),
                    )
                )
        record_fields = [entry(field, use(underlying[kinds[parameter_name]])) for field, parameter_name in fields] + [
            entry("o", use("t_p_op"))
        ]
        top.append(builder.let(prefix + "_rec", builder.call(kit.llvm("record"), builder.record(*record_fields))))
        top.append(
            builder.let(
                prefix + "_r",
                builder.call(
                    builder.field(use("destructor"), "type"),
                    builder.record(
                        entry("under", use(prefix + "_rec")),
                        entry("destroy", builder.stage(call("ex_op_release", builder.field(use("self"), "o")))),
                    ),
                ),
            )
        )
        top.append(builder.let(prefix, builder.field(use(prefix + "_r"), "type")))
        top.append(builder.let(prefix + "_own", builder.field(use(prefix + "_r"), "own")))
        top.append(builder.let(prefix + "_ref", builder.field(use(prefix + "_r"), "ref")))
        for suffix, target, return_type in [("ready", "ex_op_done", "t_i1"), ("take", "ex_op_take", "t_i64")]:
            kit.dep(
                top,
                prefix + "_" + suffix,
                ["q"],
                [prefix + "_ref"],
                return_type,
                kit.ret(call(target, builder.field(use("q"), "o"))),
            )
        # the body: each borrowed resource as its plain pointer under its parameter's name
        plain = [
            let(parameter_name, raw(use(parameter_name + "_in")))
            for parameter_name, kind in parameters
            if kind in underlying
        ]
        value = builder.record(
            *[entry(field, use(parameter_name)) for field, parameter_name in fields], entry("o", start(kit, use))
        )
        kit.dep(
            top,
            "ex_" + name,
            [parameter_name + "_in" if kind in borrowed else parameter_name for parameter_name, kind in parameters],
            [parameter_type(parameter_name, kind) for parameter_name, kind in parameters],
            prefix,
            *plain,
            kit.ret(builder.module_builder.as_(value, kit.lo(prefix + "_own"))),
        )
        top.append(
            builder.let(
                name + "_fn",
                builder.call(
                    builder.field(use("lifetimes"), "call_of"),
                    builder.record(
                        entry("dep", use("ex_" + name)),
                        entry(
                            "params",
                            builder.tuple(
                                *[use(parameter_type(parameter_name, kind)) for parameter_name, kind in parameters]
                            ),
                        ),
                        entry("ret", use(prefix)),
                    ),
                ),
            )
        )

    # --- task(co): the checked spawn of a coroutine ---
    top.append(builder.let("d", builder.define()))
    top.append(builder.option_type_let())
    top.append(builder.let("task_b", builder.define_function(builder.use("d"), "task")))
    coroutine_type = builder.record(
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
    host_kit = Kit(builder, depth=2)
    frame_pointer_type = host_kit.host("fr_ptr_t")
    spawn_body = builder.sequence(
        let(
            "p",
            tm.allocate_or_trap(
                builder,
                host_kit.lib("c", "malloc", host_kit.sizeof(frame_pointer_type)),
                host_kit.lof("llvm", "ptr_to_int"),
                host_kit.lo("t_isize"),
                builder.call(host_kit.lof("llvm", "trap"), builder.tuple()),
            ),
        ),
        host_kit.set(host_kit.at(host_kit.cast_to(use("p"), frame_pointer_type)), use("fr")),
        host_kit.call(
            "ex_spawn",
            use("p"),
            builder.call(
                host_kit.lof("llvm", "fn_to_ptr"),
                builder.record(entry("value", host_kit.host("resume")), entry("to", host_kit.lo("t_pv"))),
            ),
            builder.call(
                host_kit.lof("llvm", "fn_to_ptr"),
                builder.record(entry("value", host_kit.host("destroy")), entry("to", host_kit.lo("t_pv"))),
            ),
        ),
    )

    def argument_field(name):
        return builder.field(builder.use("arg"), name)

    def lowered_llvm(name):
        return builder.lower(builder.field(builder.use("llvm"), name))

    top.append(
        builder.function_implementation(
            builder.use("task_b"),
            coroutine_type,
            builder.option_type_some(builder.module_builder.eval_value()),
            # A coroutine that cannot be spawned is the build's compile error (thrown to the module's top level).
            builder.option_type_some(errors_type(builder)),
            builder.stage(
                builder.sequence(
                    builder.if_only(
                        argument_field("throws"),
                        module_fail(builder, argument_field("loc"), "executor-uv: a spawned coroutine must not throw"),
                    ),
                    builder.if_only(
                        argument_field("returns"),
                        module_fail(
                            builder, argument_field("loc"), "executor-uv: a spawned coroutine must not return a value"
                        ),
                    ),
                    builder.let("resume", argument_field("resume")),
                    builder.let("destroy", argument_field("destroy")),
                    builder.let("fr_ptr_t", builder.call(lowered_llvm("h_ptr"), argument_field("frame_t"))),
                    builder.return_(
                        builder.call(
                            lowered_llvm("func_dep"),
                            builder.record(
                                entry("name", builder.string("spawn")),
                                entry(
                                    "params",
                                    builder.list_new(builder.module_builder.types_string(), builder.string("fr")),
                                ),
                                entry(
                                    "ty",
                                    builder.call(
                                        lowered_llvm("h_fn"),
                                        builder.record(
                                            entry(
                                                "params",
                                                builder.list_new(
                                                    builder.module_builder.eval_type(), argument_field("frame_t")
                                                ),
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
    for name, _, _, _ in PENDING_FUNCTIONS:
        fields += [
            entry(name, use(name + "_fn")),
            entry(name + "_ready", use("pd_" + name + "_ready")),
            entry(name + "_take", use("pd_" + name + "_take")),
            entry("pending_" + name, use("pd_" + name)),
        ]
    fields += [entry(name, use(binding)) for name, binding in EXPORTS]
    # every dependency the module made compiles, used here or not (llvm.atz's `deps_check`)
    top.append(builder.call(builder.field(builder.use("llvm"), "deps_check"), builder.tuple()))
    top.append(builder.return_(builder.record(*fields)))
    return top
