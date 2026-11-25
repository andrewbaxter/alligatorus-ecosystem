"""executor-uv.atz: an executor for llvm coroutines (`llvm.coro_fn`) over libuv, the typed layer: owned values,
borrows and the compile-time checks, over executor-uv-core.atz (the scheduler: loops, threads, tasks, operations and
channel primitives on raw pointers, which imports no safety library; this module is the one place the checks live)
and libuv-1.52.atz (the sys layer: externs, C callbacks).

Loops and threads: the executor is a value. `group(n)` yields the owned `group` of `n` libuv loops, each on a thread of
its own (thread-per-core: a task runs on its loop's thread from its spawn to its end, so nothing of a task migrates;
libuv handles belong to their loop's thread), and nothing is found implicitly: no global, no thread-local.
`loop_at(ref group, i)` is a `loop` handle (owned, counted on its group: dropping the group while one lives is a bug, a
trap; `loop_clone(ref loop)` another of the same loop):
what every spawn names and what a task is given as a parameter (by convention its first, `l`) to make resources and
operations on. A loop used from a thread that is not its own traps (the core compares thread ids). `run(ref group)`
(on the thread that made the group) starts the other loops' threads, runs loop 0 on the caller's until the group ends
and joins them; `stop(ref loop)` stops the loop's group. Dropping the group tears the executor down (`uv_loop_close`
on every loop, `uv_library_shutdown`: libuv's thread pool joined), so nothing of libuv outlives it; a drop with a loop
running, a task live or a handle still open (a stream or a signal watch not yet dropped) is a bug (a trap): an app
drops it once `run` has returned, and what libuv keeps until then is the app's to release
(platform-linux-heapcheck.atz counts it).

Tasks: `task(co)` checks the coroutine `co` (a `coro_fn` result) can run detached, neither throwing nor returning a
value (else a compile error at the coroutine), that every declared parameter type passes values.atz's `detach` walk
(nothing in the frame refers to a binding of the spawning function: no borrow, no lifetime level, no loan, since the
task outlives it) and the `send` walk (the frame may run on another loop's thread: no raw pointer, no non-atomic
shared value, no owned type not declared `send`), and yields its `spawn(ref loop, frame)`: a function taking the
address of a frame never resumed (`llvm.addr_of` on `co.new(args)`, a `ptr(frame)`) and moving its bytes (`memcpy`)
into a heap task of that loop (a frame is never a value: coro.py, the optimizer would unpack it leaf by leaf).
`task_local(co)` asks `detach`
alone: its spawn takes the calling thread's own loop (another's traps), so the frame may hold that loop's streams and
events. Each loop resumes its ready tasks in FIFO order, each until it suspends or completes (its frame is then
freed), and when none is ready runs one libuv loop iteration (`uv_run` once: it blocks for I/O, timers and signals,
whose callbacks wake tasks). The group ends when a task called `stop` (`run` yields 0, once each loop's ready tasks
have run) or when every loop has nothing ready, nothing pending in libuv and no message from another loop in flight
(the tasks left wait for what never comes: `run` yields their number; with every task completed, 0); the tasks still
there are then destroyed (their frames' drop glue: what they hold is dropped, so streams close and pending operations
are cancelled), and `run` returns once libuv is done with what they released. `run` may be called again.
`spawn_join(co)` takes a coroutine returning a value (not throwing; its parameters checked as `task`'s, its result
type passing `detach` and `send`) and yields `{spawn, channel}`: `spawn(ref loop, frame)` (the frame's address, as
`task`'s) spawns it and yields the
receiver of a channel of its result type (`channel`, the record `channel(T)` yields for it), which receives the result
once the task completes, or closes without one when the task is destroyed first.
`channel(T)` (a constant element type passing `detach` and `send`) yields `{sender, sender_ref, receiver,
receiver_ref, pending, received, new, sender_of, sender_clone, send, recv, recv_ready, recv_take}`: `new()` is the
owned `receiver` (the channel's one receiving end; with no sender alive the channel reads as closed), `sender_of(ref
receiver)` and `sender_clone(ref sender)` owned `sender`s (any thread's: senders and receivers move to other threads
and are never shared), `send(ref sender, x)` moves `x` in (0; `uv.e_canceled` once the receiver is gone, `x` dropped),
`recv(ref loop, ref receiver)` is a pending value (`pending`, a lifetime function's result holding loans on the task's
loop handle and the receiver) awaited with `recv_ready`/`recv_take` yielding `received`, option-llvm.atz's option of
`T`: `some(x)` the first element waiting, `none` once every sender is gone and nothing waits; dropping the receiver
drops what still waits. Shared state between threads is a mutex (mutex-uv.atz) behind an atomic shared pointer
(shared-atomic-llvm.atz); a mutex guard live across a suspension is refused at compile time (values.atz's
`suspend_i`, asked by the coroutine lowering at every suspension).
Before a group's first use, a standard descriptor (0, 1, 2) the process was started without is held by /dev/null
opened the other way (fd 0 write-only, 1 and 2 read-only): its use fails with EBADF as a closed one's does, and no
descriptor libuv opens takes its number (libuv refuses to close a standard descriptor: a loop's own would trap the
group's drop). Mutable plain globals (`llvm.global_def`) are checked by nothing here: they are the unsafe boundary,
like the sys layer. The executor's own owned values (`stream`, `file`, `op`, the pending values, `event`) are of one
loop's thread: none is `send`; a `buf` (a byte vec) is, as every container of `send` elements. Every operation names its
loop: the resource-free ones take `ref loop` first
(`sleep`, `signal`, `signal_watch_new`, `tcp_new`, `pipe_new`, `file_new`, `stdout_write`, `fs_open`, `resolve`,
`now`; the pending `event_wait` and `fs_realpath` too), the others work on a resource that remembers the loop it was
made on (a stream's, a file's: `stream_loop(ref stream)` is a handle of it, `stream_now(ref stream)` its time).

Waiting: an operation is awaited like a coroutine frame through `llvm.await_fn{resume, result}`: the resume is a
readiness check registering the running task as the one to wake while it is not ready, the result its outcome (an
i64: negative is a libuv error). Releasing an operation before it completes (dropping it: awaiting does once it is
done) cancels it: a sleep's or signal's handle closes, a read stops, an accept or event wait stops waiting, an fs
request is cancelled if the thread pool has not started it; a write or shutdown runs on (the bytes are the
operation's), and libuv's completion frees what was released. `timeout(op, ms)` gives an operation a deadline: past
it the operation is ready with `uv.e_timedout` (awaiting then cancels it); a later `timeout` on the same operation
replaces the deadline. Operations that refer to nothing the caller holds are owned `op` values (awaited with
`op_ready`/`op_take`):
- `sleep(loop, ms)` (0), `signal(loop, signum)` (the signal, once delivered: one-shot, the default action is back
afterwards);
- `signal_next(watch)` (the next delivery to a `signal_watch` (`signal_watch_new(loop, signum)`, owned: the signal is
  caught while it lives, deliveries nobody waits for are counted);
- `write(stream, buf, at, len)` (`len` bytes of the borrowed buffer from `at`, copied, so the buffer is free at
  once), `write_own(stream, buf, len)` (the owned buffer moves into the write, which drops it once libuv is done:
  nothing is copied), `write_gather(stream, spans)` (the byte ranges of `spans`, in order, as one write: `spans`
  is a `spans` slice (slice-llvm.atz, `(ptr, n) as spans_of`) of `span`s, each a slice of u8 (`(ptr, len) as
  span_of`), views of bytes the caller holds; what the stream takes at once is written straight from them, only the
  rest copied, so they are free once the call returns), `shutdown(stream)` (the write side, once the pending writes
  are out); closing the stream
  completes a pending write with `uv.e_canceled`; `stdout_write(loop, buf, at, len)` writes to fd 1 (copied; blocking
  writes on libuv's thread pool, one at a time in the order they were made, so fd 1 keeps its mode and its sharers
  see whole writes; `uv.e_badf` when fd 1 is closed; `run` returns once the pending ones are out);
- `fs_open(loop, path, flags, mode)` (`path` a text: a borrowed byte vec, `buf_ref`, as every text an operation takes;
the
  executor copies it NUL-terminated for libuv, and one holding a NUL byte is refused with `uv.e_inval`; awaited with
  `fs_open_ready`/`fs_open_take`: an `opened` union, `file` holding the owned file or `err` the status; a result not
  taken closes with the operation), `fs_fstat(file)` (the size of a
  regular file, `uv.e_isdir` for anything else, or the error), `fs_write(file, buf, at, len, offset)` (copied);
- `resolve(loop, host, port, ms)` (`uv_getaddrinfo` on the thread pool over the text `host`, a name or a numeric address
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
accepted into the fresh `client`: 0, or the error), `event_wait(loop, event)` (0, once the event is set; `uv.e_busy`
while
another wait on it is pending), `fs_read(file, buf, at, len, offset)` (the bytes read, 0 at the end),
`fs_realpath(loop, path, buf)` (the canonical form of the text `path` (a NUL byte in it `uv.e_inval`) into `buf`, which
must hold it with its NUL: its length, or the error),
`tcp_connect(stream, addrs, i, ms)` (the fresh TCP `stream` connected to address `i` of `addrs`, an index past the
list being a bug, within `ms` milliseconds: 0 once connected, or the error, `uv.e_connrefused` and `uv.e_timedout`
among them; a failed connect leaves the handle unusable, so the next attempt takes a fresh `tcp_new(loop)`; the request
runs on when the pending value is released, and closing the stream completes it with `uv.e_canceled`).,
`pipe_connect(stream, path)` (the fresh `pipe_new(loop)` stream connected to the Unix domain socket file at the text
`path` (a NUL byte in it, an empty path or one too long for `sockaddr_un` `uv.e_inval`, never cut): 0 once connected,
or the error, `uv.e_noent` and `uv.e_connrefused` among them; no deadline (a local connect completes or fails at once);
a failed connect leaves the handle unusable, and the request runs on when released, as a TCP connect's).
Each is awaited with its `<name>_ready`/`<name>_take`; dropping one releases its operation. A pending fs read fills
an operation-owned buffer and copies into `buf` on completion, so a cancelled one that the thread pool had started
never writes into released memory. A range `at`/`len` past a buffer's end traps (a bug, not an outcome), as does a
libuv status the executor cannot report (a handle that fails to initialize) and `run` called from a task or from a
thread other than the group's.

Sizes: every length, offset into a buffer, byte count and index (`at`, `len`, `buf_new`'s length, `addrs_len`,
`tcp_connect`'s `i`) is a `usize`; deadlines and times are u64 milliseconds, file offsets i64 (libuv's `int64_t`) and
outcomes i64. `count(n)` is an outcome that is a byte count (a read's, a write's, checked non-negative first) as a
`usize` length: the one conversion from the signed outcome (a negative one traps).

Owned values (destructor.atz): `stream` (`tcp_new(loop)`, `pipe_new(loop)`; set up by `tcp_listen(stream, host, port,
backlog)` (`host` a text, an IPv4 address, a NUL byte in it `uv.e_inval`; `port` a u16; `tcp_listen_flags` takes the
`uv_tcp_bind` flags too: `uv.tcp_reuseport` lets every loop bind its own listener to one port) and `pipe_open(stream,
fd)`, each a libuv status; dropping one closes it, its memory freed once libuv has
closed the handle; `tcp_port(stream)` is the port a bound or connected TCP stream has, or the error), `file`
(dropping one closes the descriptor, after the last fs operation still using it, so a descriptor is never reused
under one), `buf` (vec-llvm.atz's byte vec, `vec(u8)`: `buf_new(len)` is one of `len` zero bytes; its own `len`,
`at(i)`, `data` and growth are the vec's) and `addrs` (what `resolve` yields, an `addrinfo` list freed when dropped;
`addrs_len(addrs)` counts its addresses); operations take them as borrows (`stream_ref`, `file_ref`, `buf_ref`
(`buf_mut` for the pending ones filling it), `addrs_ref`); `file_fd(file)` is a file's descriptor. An `event`
(shared-llvm.atz's shared record: `event_new()`, and `event_clone(event)` another owner of the same event for another
task; the event goes with its last owner) is an auto-reset flag: `event_set(event)` completes the pending
`event_wait` or, with none, the next one. One read per stream and one accept per listener are pending at a time
(another is `uv.e_busy`). A listener error with no accept pending is reported by the next accept, once. `now(loop)` is
the loop's time in milliseconds (for deadlines).
"""

from ..llvm.kit import Kit, co_record_t
from ..eco_mb import p
from ..core import values
from ..memory import box, destructor
from ..collections import vec
from . import executor_core
from .libuv import SOCKADDR_STORAGE
from .. import target_mb as tm
from ..target_mb import errs_t, loc_t, module_fail

FILE = "executor-uv.atz"
# the decimal digits of a port (a u16) and the NUL after them: `resolve`'s service text
SERVICE_LEN = 6

_STREAM = [
    ("handle", "t_pv"),
    ("rop", "t_pv"),
    ("rbuf", "t_pu8"),
    ("rlen", "t_usize"),
    ("aop", "t_pv"),
    ("conns", "t_i32"),
    ("lstatus", "t_i32"),
    ("loop", "t_pv"),
]
_EVENT = [("flag", "t_i32"), ("op", "t_pv")]
_FILE = [("fd", "t_i32"), ("ops", "t_i32"), ("closing", "t_i32"), ("loop", "t_pv")]
_WATCH = [
    ("handle", "t_pv"),
    ("op", "t_pv"),
    ("count", "t_i32"),
    ("signum", "t_i32"),
    ("status", "t_i32"),
    ("loop", "t_pv"),
]


def _buf_data(k, b):
    """The bytes of the buffer handle `b` (a vec's: a borrow's under value), a `ptr(u8)`."""
    return k.cast(k.e.mb.field(b, k.lo("vec_data_key")), "t_pu8")


def _buf_n(k, b):
    """The byte count of the buffer handle `b`, a usize."""
    return k.num(k.e.fld(b, "len"), "t_usize")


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
        lambda k, v: k.lib(
            "core",
            "ex_op_arm",
            k.call("ex_read_start", v("s"), _span(k, v("b"), v("at"), v("len")), v("len")),
            v("ms"),
        ),
    ),
    (
        "event_wait",
        [("lr", "loop"), ("ev", "event")],
        [("ev", "ev")],
        lambda k, v: k.call("ex_event_wait_start", v("lr"), v("ev")),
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
        [("lr", "loop"), ("path", "text"), ("b", "buf")],
        [("b", "b")],
        lambda k, v: k.call("ex_fs_realpath_start", v("lr"), v("path_in"), _buf_data(k, v("b")), _buf_n(k, v("b"))),
    ),
    (
        "tcp_connect",
        [("s", "stream"), ("a", "addrs"), ("i", "t_usize"), ("ms", "t_u64")],
        [("s", "s"), ("a", "a")],
        lambda k, v: k.lib(
            "core", "ex_op_arm", k.call("ex_connect_start", v("s"), k.call("ex_addr_at", v("a"), v("i"))), v("ms")
        ),
    ),
    (
        "pipe_connect",
        [("s", "stream"), ("path", "text")],
        [("s", "s")],
        lambda k, v: k.call("ex_pipe_connect_start", v("s"), v("path_in")),
    ),
]

# What `channel(T)` yields: the types (the owned sender and receiver handles and their borrows, the owned pending
# receive, the received option) and the functions.
CHAN_TYPES = ["sender", "sender_ref", "receiver", "receiver_ref", "pending", "received"]
CHAN_FNS = ["new", "sender_of", "sender_clone", "send", "recv", "recv_ready", "recv_take"]
# (export, module-level binding): what the module yields besides the spawns and `channel`.
EXPORTS = [
    ("group", "ex_group_make"),
    ("group_type", "group_t"),
    ("group_ref", "group_ref"),
    ("run", "ex_run_group"),
    ("stop", "ex_stop_loop"),
    ("loop_at", "ex_loop_at_group"),
    ("loop_clone", "ex_loop_clone"),
    ("loop", "loop_t"),
    ("loop_ref", "loop_ref"),
    ("now", "ex_now_loop"),
    ("stream_loop", "ex_stream_loop"),
    ("stream_now", "ex_stream_now"),
    ("timeout", "ex_timeout"),
    ("signal_watch_new", "ex_signal_watch_new"),
    ("signal_next", "ex_signal_next"),
    ("signal_watch", "signal_watch_t"),
    ("signal_watch_ref", "signal_watch_ref"),
    ("file_new", "ex_file_new"),
    ("file_fd", "ex_file_fd"),
    ("op_ready", "ex_op_ready"),
    ("op_take", "ex_op_take_ref"),
    ("count", "ex_count"),
    ("sleep", "ex_sleep"),
    ("signal", "ex_signal"),
    ("event_new", "ex_event_new"),
    ("event_clone", "ex_event_clone"),
    ("event_set", "ex_event_set"),
    ("tcp_new", "ex_tcp_new"),
    ("tcp_listen", "ex_tcp_listen"),
    ("tcp_listen_flags", "ex_tcp_listen_flags"),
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


def module(e):
    k = Kit(e)
    top = []
    k.bind(top)
    top.append(e.let("uv", e.import_local("uv", "libuv-1.52.atz")))
    top.append(e.let("core", e.import_local("executor_core", executor_core.FILE)))
    top.append(e.let("c", e.import_local("libc", "libc-hosted.atz")))
    top.append(e.let("destructor", e.import_local("destructor", destructor.FILE_SYS)))
    top.append(e.let("vec", e.import_local("vec", vec.FILE_SYS)))
    top.append(e.let("vec_data_key", e.fld(e.v("vec"), "data_key")))
    top.append(e.let("slice", e.import_local("slice", "slice-llvm.atz")))
    top.append(e.let("shared", e.import_local("shared", box.FILES[box.SHARED])))
    top.append(e.let("t_uv_buf", e.fld(e.v("uv"), "uv_buf")))
    top.append(e.let("t_p_uv_buf", e.fld(e.v("uv"), "p_uv_buf")))
    top.append(e.let("t_p_sockaddr_in", e.fld(e.v("uv"), "p_sockaddr_in")))
    top.append(e.let("t_p_addrinfo", e.fld(e.v("uv"), "p_addrinfo")))
    top.append(e.let("values", e.import_local("values", values.FILE)))
    # `getsockname`'s out-parameters, a stack local: the length (first: its address is the struct's), then a block
    # any socket address fits
    top.append(
        e.let(
            "t_sa_block",
            e.call(e.fld(e.v("llvm"), "array"), e.rec(p("elem", e.v("t_u8")), p("count", e.n(SOCKADDR_STORAGE)))),
        )
    )
    top.append(e.let("t_sockname", k.struct_t("ex.sockname", [("len", "t_i32"), ("sa", "t_sa_block")])))
    # the scheduler's structs and callback types are the core's (shared with it: a typed value is cast to them)
    for name in executor_core.TYPE_EXPORTS:
        top.append(e.let(name, e.fld(e.v("core"), name)))
    for name, fields in [("stream", _STREAM), ("file", _FILE), ("watch", _WATCH)]:
        top.append(e.let("t_" + name, k.struct_t("uv_exec." + name, fields)))
        top.append(e.let("t_p_" + name, k.ptr_t("t_" + name)))
    # buffers: byte vecs (their handle and adopting types for the operations holding one)
    top.append(e.let("buf_r", e.call(e.fld(e.v("vec"), "type"), e.v("t_u8"))))
    for name, part in [("buf_t", "type"), ("buf_ref", "ref"), ("buf_mut", "mut"), ("buf_new_empty", "new")]:
        top.append(e.let(name, e.fld(e.v("buf_r"), part)))
    top.append(e.let("buf_parts", e.call(e.fld(e.v("destructor"), "owner_parts"), e.v("buf_t"))))
    # a gather write's ranges: byte slices (slice-llvm.atz views) and a slice of them
    for name, elem in [("span", "t_u8"), ("spans", "span_t")]:
        top.append(e.let(name + "_r", e.call(e.fld(e.v("slice"), "type"), e.v(elem))))
        top.append(e.let(name + "_t", e.fld(e.v(name + "_r"), "type")))
        top.append(e.let(name + "_of", e.fld(e.v(name + "_r"), "of")))
    top.append(e.let("buf_raw", e.fld(e.v("buf_parts"), "raw")))
    top.append(e.let("buf_own", e.fld(e.v("buf_parts"), "own")))
    # events: shared records (shared-llvm.atz's element: values.atz's size and alignment)
    top.append(e.let("t_event", k.record_t(_EVENT)))
    top.append(e.let("event_r", e.call(e.fld(e.v("shared"), "type"), e.v("t_event"))))
    for name, part in [
        ("event_t", "type"),
        ("event_ref", "ref"),
        ("event_new_shared", "new"),
        ("ex_event_clone", "clone"),
    ]:
        top.append(e.let(name, e.fld(e.v("event_r"), part)))
    top.append(e.let("event_raw", e.fld(e.call(e.fld(e.v("destructor"), "owner_parts"), e.v("event_t")), "raw")))
    k.text(top, "s_port_fmt", "%d")

    v = e.v
    seq = e.seq
    let = e.let

    def uv(name, *args):
        return k.lib("uv", name, *args)

    def c(name, *args):
        return k.lib("c", name, *args)

    def kon(name):
        return k.lof("uv", name)

    def lp(ptr):
        """A loop pointer (`t_pv` stored in a resource) as the core's loop struct pointer."""
        return k.cast(ptr, "t_p_loop")

    def detached(l, by):
        """The loop `l`'s count of handles closing, changed by `by`."""
        return incr(k.fld(l, "detached"), by)

    def uvl(l):
        """The libuv loop of the core loop `l`."""
        return call("ex_loop_uv", l)

    op = k.fld
    stream = k.fld
    watch = k.fld

    def as_op(ptr):
        return k.cast(ptr, "t_p_op")

    def as_stream(ptr):
        return k.cast(ptr, "t_p_stream")

    def raw(owned):
        """The under value of a borrow of an owned value."""
        return tm.sys_raw(e, owned, k.lof("destructor", "raw_key"))

    def sizeof(ptr_ty):
        return k.sizeof(k.lo(ptr_ty))

    def trap():
        return e.call(k.lof("llvm", "trap"), e.tup())

    def checked(status):
        """A libuv status the executor has nowhere to report: a failure is a bug (a handle on a live loop
        initializes), so it traps."""
        return k.if_(k.lt(status, e.n(0)), trap())

    def malloc(size):
        """`size` bytes from libc, or a trap when the allocation fails (target_mb's one allocate-or-trap)."""
        return tm.alloc_or_trap(e, c("malloc", size), k.lof("llvm", "ptr_to_int"), k.lo("t_isize"), trap())

    def free(ptr):
        return c("free", ptr)

    def i32(n):
        return k.num(n, "t_i32")

    def true():
        return e.mb.as_(e.b(True), k.lo("t_i1"))

    def false():
        return e.mb.as_(e.b(False), k.lo("t_i1"))

    def call(f, *args):
        """A call of the module's dependency `f`, or of the core's when it is one of its exports."""
        if f in executor_core.FN_EXPORTS:
            return k.lib("core", f, *args) if args else k.lib("core", f, e.tup())
        return k.call(f, *args) if args else k.call(f, e.tup())

    def incr(place, by):
        return k.set(place, k.add(place, e.n(by)))

    def not_null(ptr):
        return e.not_(k.is_null(ptr))

    # --- owned types ---
    def owned(name, under, destroy):
        top.append(
            e.let(
                name + "_r",
                e.call(
                    e.fld(e.v("destructor"), "type"),
                    e.rec(p("under", e.v(under)), p("destroy", e.stage(destroy))),
                ),
            )
        )
        top.append(e.let(name + "_t", e.fld(e.v(name + "_r"), "type")))
        top.append(e.let("own_" + name, e.fld(e.v(name + "_r"), "own")))
        top.append(e.let(name + "_ref", e.fld(e.v(name + "_r"), "ref")))

    # the group: owned, torn down when dropped (after `run`: with a task live, a loop running or a loop handle still
    # held, a bug); the loop handle: a pointer to a loop of the group, any thread's to hold (a loop used from a thread
    # other than its own traps in the core), counted on the group while it lives
    owned("group", "t_p_group", call("ex_teardown", v("self")))
    top.append(
        e.let(
            "loop_r",
            e.call(
                e.fld(e.v("destructor"), "type_thread"),
                e.rec(
                    p("under", e.v("t_p_loop")),
                    p("destroy", e.stage(call("ex_loop_release", v("self")))),
                    p("send", e.b(True)),
                    p("sync", e.b(True)),
                ),
            ),
        )
    )
    for name, part in [("loop_t", "type"), ("own_loop", "own"), ("loop_ref", "ref")]:
        top.append(e.let(name, e.fld(e.v("loop_r"), part)))

    def as_loop(l):
        """A fresh handle of the loop `l` (a statement list: counted, then the owned value)."""
        return seq(call("ex_loop_hold", l), k.ret(e.mb.as_(l, k.lo("own_loop"))))

    k.dep(
        top,
        "ex_group_make",
        ["n"],
        ["t_i32"],
        "group_t",
        k.ret(e.mb.as_(call("ex_group_new", v("n")), k.lo("own_group"))),
    )
    k.dep(top, "ex_run_group", ["gr"], ["group_ref"], "t_i32", k.ret(call("ex_run", raw(v("gr")))))
    # stopping names a loop: the group is its (a task holds loop handles, never the group)
    k.dep(
        top,
        "ex_stop_loop",
        ["lr"],
        ["loop_ref"],
        "t_void",
        call("ex_stop", k.cast(k.fld(raw(v("lr")), "group"), "t_p_group")),
    )
    k.dep(top, "ex_loop_clone", ["lr"], ["loop_ref"], "loop_t", let("l", raw(v("lr"))), as_loop(v("l")))
    k.dep(
        top,
        "ex_loop_at_group",
        ["gr", "i"],
        ["group_ref", "t_i32"],
        "loop_t",
        let("l", call("ex_loop_at", raw(v("gr")), v("i"))),
        as_loop(v("l")),
    )
    k.dep(top, "ex_now_loop", ["lr"], ["loop_ref"], "t_u64", k.ret(call("ex_now", raw(v("lr")))))
    owned("op", "t_p_op", call("ex_op_release", v("self")))
    k.dep(
        top,
        "ex_timeout",
        ["o", "ms"],
        ["op_t", "t_u64"],
        "op_t",
        call("ex_op_arm", raw(v("o")), v("ms")),
        k.ret(e.call(e.fld(v("o"), "move"), e.tup())),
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
        k.if_(k.lt(v("n"), e.n(0)), trap()),
        k.ret(k.wrap(v("n"), "t_usize")),
    )

    def own_op(o):
        return e.mb.as_(o, k.lo("own_op"))

    # A buffer is vec-llvm.atz's byte vec: every range into it is checked against its length. The executor reaches
    # its bytes through the vec's handle (a borrow's under value, `raw`), never past the call that borrows it but for
    # a pending value, whose loan keeps the buffer in place.
    k.dep(
        top,
        "ex_buf_new",
        ["len"],
        ["t_usize"],
        "buf_t",
        let("b", e.call(k.lo("buf_new_empty"), e.tup())),
        k.m(v("b"), "zeroed", v("len")),
        k.ret(e.call(e.fld(v("b"), "move"), e.tup())),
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
        let("z", e.call(k.lo("buf_new_empty"), e.tup())),
        k.m(v("z"), "zeroed", k.add(v("n"), e.n(1))),
        # an empty vec may have no data pointer, which memcpy must not be given
        k.if_(
            k.gt(v("n"), e.n(0)),
            c("memcpy", k.cast(_buf_data(k, v("z")), "t_pv"), k.cast(_buf_data(k, v("src")), "t_pv"), v("n")),
        ),
        k.ret(e.call(e.fld(v("z"), "move"), e.tup())),
    )
    k.dep(
        top,
        "ex_text_whole",
        ["z"],
        ["buf_ref"],
        "t_i1",
        let("zr", raw(v("z"))),
        k.ret(k.eq(c("strlen", _buf_data(k, v("zr"))), k.sub(_buf_n(k, v("zr")), e.n(1)))),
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
        return seq(let("st", status), k.if_(k.lt(v("st"), e.n(0)), *undo, finish(v("o"), v("st"))))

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
            ["lr"] + params,
            ["loop_ref"] + param_types,
            "op_t",
            let("l", raw(v("lr"))),
            let("o", call("ex_op_new", v("l"), uv("uv_handle_size", kon(kind)))),
            let("h", op(v("o"), "req")),
            # a handle that does not initialize (a signal's pipe: no descriptor) never starts: the operation fails
            # at once, its memory the operation's
            let("ist", init(v("h"))),
            k.if_(k.lt(v("ist"), e.n(0)), finish(v("o"), v("ist")), k.ret(own_op(v("o")))),
            uv("uv_handle_set_data", v("h"), k.cast(v("o"), "t_pv")),
            let("st", start(v("h"))),
            k.if_else(
                k.lt(v("st"), e.n(0)),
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
        lambda h: uv("uv_timer_init", uvl(v("l")), h),
        lambda h: uv("uv_timer_start", h, k.fn_ptr("ex_on_sleep"), v("ms"), k.num(0, "t_u64")),
        ([], [], []),
    )
    handle_op(
        "ex_signal",
        ["signum"],
        ["t_i32"],
        "handle_signal",
        lambda h: uv("uv_signal_init", uvl(v("l")), h),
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
        return e.fld(e.call(e.fld(h, "get"), e.tup()), name)

    k.dep(
        top,
        "ex_event_new",
        [],
        [],
        "event_t",
        k.ret(e.call(k.lo("event_new_shared"), k.make("t_event", flag=i32(0), op=k.null()))),
    )
    # A pending wait's operation holds the event's handle (`o.ctx`): the waiter's loan keeps the event alive.
    k.dep(
        top,
        "ex_event_cancel",
        ["o"],
        ["t_p_op"],
        "t_void",
        k.set(ev(e.mb.as_(op(v("o"), "ctx"), k.lo("event_raw")), "op"), k.null()),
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
        ["l", "h"],
        ["t_p_loop", "event_raw"],
        "t_p_op",
        let("o", call("ex_op_new", v("l"), k.num(0, "t_usize"))),
        k.if_(not_null(ev(v("h"), "op")), finish(v("o"), kon("e_busy")), k.ret(v("o"))),
        k.if_(
            k.ne(ev(v("h"), "flag"), e.n(0)),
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
        let("w", as_watch(uv("uv_handle_get_data", v("h")))),
        detached(lp(watch(v("w"), "loop")), -1),
        free(k.cast(v("w"), "t_pv")),
        free(v("h")),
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
            k.lt(watch(v("w"), "status"), e.n(0)),
            free(watch(v("w"), "handle")),
            free(k.cast(v("w"), "t_pv")),
            k.ret(),
        ),
        detached(lp(watch(v("w"), "loop")), 1),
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
        ["lr", "signum"],
        ["loop_ref", "t_i32"],
        "signal_watch_t",
        let("l", raw(v("lr"))),
        call("ex_loop_check", v("l")),
        let("w", as_watch(malloc(sizeof("t_p_watch")))),
        let("h", malloc(uv("uv_handle_size", kon("handle_signal")))),
        k.set(watch(v("w"), "loop"), k.cast(v("l"), "t_pv")),
        k.set(watch(v("w"), "handle"), v("h")),
        k.set(watch(v("w"), "op"), k.null()),
        k.set(watch(v("w"), "count"), i32(0)),
        k.set(watch(v("w"), "signum"), v("signum")),
        k.set(watch(v("w"), "status"), uv("uv_signal_init", uvl(v("l")), v("h"))),
        k.if_(
            k.ge(watch(v("w"), "status"), e.n(0)),
            uv("uv_handle_set_data", v("h"), k.cast(v("w"), "t_pv")),
            k.set(watch(v("w"), "status"), uv("uv_signal_start", v("h"), k.fn_ptr("ex_on_watch"), v("signum"))),
        ),
        k.ret(e.mb.as_(v("w"), k.lo("own_signal_watch"))),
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
        let("o", call("ex_op_new", lp(watch(v("w"), "loop")), k.num(0, "t_usize"))),
        k.if_(k.lt(watch(v("w"), "status"), e.n(0)), finish(v("o"), watch(v("w"), "status")), k.ret(own_op(v("o")))),
        k.if_(not_null(watch(v("w"), "op")), finish(v("o"), kon("e_busy")), k.ret(own_op(v("o")))),
        k.if_(
            k.gt(watch(v("w"), "count"), e.n(0)),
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
        let("s", as_stream(uv("uv_handle_get_data", v("h")))),
        detached(lp(stream(v("s"), "loop")), -1),
        free(v("h")),
        free(k.cast(v("s"), "t_pv")),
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
        detached(lp(stream(v("s"), "loop")), 1),
        uv("uv_close", stream(v("s"), "handle"), k.fn_ptr("ex_stream_closed")),
    )
    owned("stream", "t_p_stream", call("ex_stream_close", v("self")))
    k.dep(
        top,
        "ex_stream_alloc",
        ["l", "handle_size"],
        ["t_p_loop", "t_usize"],
        "t_p_stream",
        call("ex_loop_check", v("l")),
        let("s", as_stream(malloc(sizeof("t_p_stream")))),
        k.set(stream(v("s"), "loop"), k.cast(v("l"), "t_pv")),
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
        ["lr"],
        ["loop_ref"],
        "stream_t",
        let("l", raw(v("lr"))),
        let("s", call("ex_stream_alloc", v("l"), uv("uv_handle_size", kon("handle_tcp")))),
        checked(uv("uv_tcp_init", uvl(v("l")), stream(v("s"), "handle"))),
        k.ret(e.mb.as_(v("s"), k.lo("own_stream"))),
    )
    k.dep(
        top,
        "ex_pipe_new",
        ["lr"],
        ["loop_ref"],
        "stream_t",
        let("l", raw(v("lr"))),
        let("s", call("ex_stream_alloc", v("l"), uv("uv_handle_size", kon("handle_named_pipe")))),
        checked(uv("uv_pipe_init", uvl(v("l")), stream(v("s"), "handle"), i32(0))),
        k.ret(e.mb.as_(v("s"), k.lo("own_stream"))),
    )
    k.dep(top, "ex_stream_loop", ["sr"], ["stream_ref"], "loop_t", k.ret(as_loop(lp(stream(raw(v("sr")), "loop")))))
    k.dep(
        top, "ex_stream_now", ["sr"], ["stream_ref"], "t_u64", k.ret(call("ex_now", lp(stream(raw(v("sr")), "loop"))))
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
        let("o", call("ex_op_new", lp(stream(v("s"), "loop")), uv("uv_req_size", kon("req_write")))),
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
        let("n", k.num(e.fld(v("sp"), "len"), "t_usize")),
        let("o", call("ex_op_new", lp(stream(raw(v("sr")), "loop")), uv("uv_req_size", kon("req_write")))),
        k.if_(k.eq(v("n"), e.n(0)), finish(v("o"), i32(0)), k.ret(own_op(v("o")))),
        let("b", k.cast(malloc(k.mul(sizeof("t_p_uv_buf"), v("n"))), "t_p_uv_buf")),
        k.set(op(v("o"), "aux"), k.cast(v("b"), "t_pv")),
        let("total", k.num(0, "t_usize")),
        k.for_(
            "i",
            k.num(0, "t_usize"),
            v("n"),
            "spans",
            let("pt", e.call(e.fld(v("sp"), "at"), v("i"))),
            k.set(k.fld(k.add(v("b"), v("i")), "base"), e.fld(v("pt"), "data")),
            k.set(k.fld(k.add(v("b"), v("i")), "len"), k.num(e.fld(v("pt"), "len"), "t_usize")),
            k.set(v("total"), k.add(v("total"), k.num(e.fld(v("pt"), "len"), "t_usize"))),
        ),
        k.if_(k.eq(v("total"), e.n(0)), finish(v("o"), i32(0)), k.ret(own_op(v("o")))),
        let("w", uv("uv_try_write", v("h"), v("b"), k.wrap(v("n"), "t_u32"))),
        k.if_(k.eq(v("w"), kon("e_again")), k.set(v("w"), i32(0))),
        k.if_(k.lt(v("w"), e.n(0)), finish(v("o"), v("w")), k.ret(own_op(v("o")))),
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
    k.dep(
        top,
        "ex_stdout_write",
        ["lr", "br", "at", "len"],
        ["loop_ref", "buf_ref", "t_usize", "t_usize"],
        "op_t",
        k.ret(own_op(call("ex_stdout_raw", raw(v("lr")), span(raw(v("br")), v("at"), v("len")), v("len")))),
    )
    # The drop of an owned buffer an operation holds (`o.data`, its `ddrop`): adopted back, dropped.
    k.dep(
        top,
        "ex_buf_drop",
        ["pb"],
        ["t_pv"],
        "t_void",
        let("__b", e.mb.as_(e.mb.as_(v("pb"), k.lo("buf_raw")), k.lo("buf_own"))),
    )
    # A write of an owned buffer: the operation takes it (dropped once libuv is done), so nothing is copied.
    k.dep(
        top,
        "ex_write_own",
        ["sr", "b", "len"],
        ["stream_ref", "buf_t", "t_usize"],
        "op_t",
        let("hb", tm.sys_forget(e, v("b"), k.lof("destructor", "forget_key"))),
        let("base", span(v("hb"), k.num(0, "t_usize"), v("len"))),
        let("o", call("ex_op_new", lp(stream(raw(v("sr")), "loop")), uv("uv_req_size", kon("req_write")))),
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
        let("o", call("ex_op_new", lp(stream(raw(v("sr")), "loop")), uv("uv_req_size", kon("req_shutdown")))),
        uv("uv_req_set_data", op(v("o"), "req"), k.cast(v("o"), "t_pv")),
        started(uv("uv_shutdown", op(v("o"), "req"), stream(raw(v("sr")), "handle"), k.fn_ptr("ex_on_write"))),
        k.ret(own_op(v("o"))),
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
        k.if_(k.eq(v("nread"), e.n(0)), k.ret()),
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
        let("o", call("ex_op_new", lp(stream(v("s"), "loop")), k.num(0, "t_usize"))),
        k.if_(not_null(stream(v("s"), "rop")), finish(v("o"), kon("e_busy")), k.ret(v("o"))),
        k.set(stream(v("s"), "rbuf"), v("base")),
        k.set(stream(v("s"), "rlen"), v("len")),
        k.set(stream(v("s"), "rop"), k.cast(v("o"), "t_pv")),
        let("st", uv("uv_read_start", stream(v("s"), "handle"), k.fn_ptr("ex_on_alloc"), k.fn_ptr("ex_on_read"))),
        k.if_(
            k.lt(v("st"), e.n(0)),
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
                k.lt(v("status"), e.n(0)),
                k.set(stream(v("s"), "lstatus"), v("status")),
                incr(stream(v("s"), "conns"), 1),
            ),
            k.ret(),
        ),
        k.set(stream(v("s"), "aop"), k.null()),
        k.if_else(
            k.lt(v("status"), e.n(0)),
            finish(as_op(v("o")), v("status")),
            call("ex_accept_into", v("s"), as_op(v("o"))),
        ),
    )
    k.dep(
        top,
        "ex_tcp_listen_flags",
        ["sr", "host", "port", "backlog", "flags"],
        ["stream_ref", "buf_ref", "t_u16", "t_i32", "t_u32"],
        "t_i32",
        let("hz", call("ex_text_z", v("host"))),
        k.if_(e.not_(call("ex_text_whole", v("hz"))), k.ret(k.num(kon("e_inval"), "t_i32"))),
        let("h", stream(raw(v("sr")), "handle")),
        # the address, a stack local (as `ex_tcp_port`'s): filled by `uv_ip4_addr`, read by the bind
        let("sn", e.call(k.lof("values", "zero"), k.lo("t_sockname"))),
        let(
            "addr",
            k.cast(
                e.call(k.lof("llvm", "addr_of"), e.rec(p("value", e.fld(v("sn"), "sa")), p("to", k.lo("t_pv")))),
                "t_p_sockaddr_in",
            ),
        ),
        let("r", uv("uv_ip4_addr", _buf_data(k, v("hz")), k.numc(v("port"), "t_i32"), v("addr"))),
        k.if_(k.eq(v("r"), e.n(0)), k.set(v("r"), uv("uv_tcp_bind", v("h"), v("addr"), v("flags")))),
        k.if_(
            k.eq(v("r"), e.n(0)),
            k.set(v("r"), uv("uv_listen", v("h"), v("backlog"), k.fn_ptr("ex_on_connection"))),
        ),
        k.ret(v("r")),
    )
    k.dep(
        top,
        "ex_tcp_listen",
        ["sr", "host", "port", "backlog"],
        ["stream_ref", "buf_ref", "t_u16", "t_i32"],
        "t_i32",
        k.ret(call("ex_tcp_listen_flags", v("sr"), v("host"), v("port"), v("backlog"), k.num(0, "t_u32"))),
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
        let("o", call("ex_op_new", lp(stream(v("s"), "loop")), k.num(0, "t_usize"))),
        k.set(op(v("o"), "target"), k.cast(v("c"), "t_pv")),
        let("lerr", stream(v("s"), "lstatus")),
        # An error is reported once: the next accept tries again.
        k.if_(
            k.lt(v("lerr"), e.n(0)), k.set(stream(v("s"), "lstatus"), i32(0)), finish(v("o"), v("lerr")), k.ret(v("o"))
        ),
        k.if_(not_null(stream(v("s"), "aop")), finish(v("o"), kon("e_busy")), k.ret(v("o"))),
        k.if_(
            k.gt(stream(v("s"), "conns"), e.n(0)),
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
        ["l", "fd"],
        ["t_p_loop", "t_i32"],
        "t_void",
        # Synchronously (no callback): a drop cannot wait.
        let("req", malloc(uv("uv_req_size", kon("req_fs")))),
        uv("uv_fs_close", uvl(v("l")), v("req"), v("fd"), k.null()),
        uv("uv_fs_req_cleanup", v("req")),
        free(v("req")),
    )
    k.dep(
        top,
        "ex_file_close",
        ["f"],
        ["t_p_file"],
        "t_void",
        call("ex_fd_close", lp(k.fld(v("f"), "loop")), k.fld(v("f"), "fd")),
        free(k.cast(v("f"), "t_pv")),
    )
    k.dep(
        top,
        "ex_file_drop",
        ["f"],
        ["t_p_file"],
        "t_void",
        k.set(k.fld(v("f"), "closing"), i32(1)),
        k.if_(k.eq(k.fld(v("f"), "ops"), e.n(0)), call("ex_file_close", v("f"))),
    )
    owned("file", "t_p_file", call("ex_file_drop", v("self")))
    k.dep(
        top,
        "ex_file_raw",
        ["l", "fd"],
        ["t_p_loop", "t_i32"],
        "t_p_file",
        let("f", k.cast(malloc(sizeof("t_p_file")), "t_p_file")),
        k.set(k.fld(v("f"), "loop"), k.cast(v("l"), "t_pv")),
        k.set(k.fld(v("f"), "fd"), v("fd")),
        k.set(k.fld(v("f"), "ops"), i32(0)),
        k.set(k.fld(v("f"), "closing"), i32(0)),
        k.ret(v("f")),
    )
    k.dep(
        top,
        "ex_file_new",
        ["lr", "fd"],
        ["loop_ref", "t_i32"],
        "file_t",
        k.ret(e.mb.as_(call("ex_file_raw", raw(v("lr")), v("fd")), k.lo("own_file"))),
    )
    k.dep(top, "ex_file_fd", ["fr"], ["file_ref"], "t_i32", k.ret(k.fld(raw(v("fr")), "fd")))
    top.append(e.let("union", e.import_local("union", "union-llvm.atz")))

    def taken(name, union_name, variant, payload, ptr_t, adopt, release_untaken):
        """The operation `name` whose result waits in the operation (`o.ctx`, a pointer) until taken: the union
        `union_name` (`variant` holding the owned result, `payload` its type; `err` the status), the owned
        operation type `<name>_t` (released untaken, `release_untaken(ptr)` lets the result go), `ex_<name>_ready`
        and `ex_<name>_take` (the result cast to `ptr_t` and adopted as `adopt`, once)."""
        top.append(e.let(union_name + "_d", e.call(e.fld(e.v("union"), "declare"), e.tup(e.s(variant), e.s("err")))))
        top.append(
            e.let(
                union_name,
                e.call(
                    e.fld(e.v("union"), "impl"),
                    e.rec(
                        p("union", e.fld(e.v(union_name + "_d"), "raw")),
                        p("payloads", e.rec(p(variant, e.v(payload)), p("err", e.v("t_i32")))),
                    ),
                ),
            )
        )
        top.append(e.let(union_name + "_t", e.fld(e.v(union_name), "type")))
        for vn in [variant, "err"]:
            top.append(e.let(f"{union_name}_{vn}", e.call_m(e.fld(e.v(union_name), "make"), "get", e.s(vn))))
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
                k.ret(e.call(k.lo(f"{union_name}_{variant}"), e.mb.as_(k.cast(v("r"), ptr_t), k.lo(adopt)))),
            ),
            k.ret(e.call(k.lo(union_name + "_err"), k.wrap(call("ex_op_take", v("o")), "t_i32"))),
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
            e.mb.operator_and(k.ne(k.fld(v("f"), "closing"), e.n(0)), k.eq(k.fld(v("f"), "ops"), e.n(0))),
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
            k.ge(v("r"), e.n(0)),
            # Released while opening: nobody will own the descriptor.
            k.if_else(
                k.ne(op(v("o"), "abandoned"), e.n(0)),
                call("ex_fd_close", lp(op(v("o"), "loop")), k.wrap(v("r"), "t_i32")),
                k.set(
                    op(v("o"), "ctx"),
                    k.cast(call("ex_file_raw", lp(op(v("o"), "loop")), k.wrap(v("r"), "t_i32")), "t_pv"),
                ),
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
            k.ge(v("r"), e.n(0)),
            let("st", uv("uv_fs_get_statbuf", v("req"))),
            k.if_else(
                k.eq(e.mb.operator_and(k.fld(v("st"), "mode"), kon("s_ifmt")), kon("s_ifreg")),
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
            e.mb.operator_and(k.eq(op(v("o"), "abandoned"), e.n(0)), k.gt(v("r"), e.n(0))),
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
            k.ge(v("r"), e.n(0)),
            let("p", uv("uv_fs_get_ptr", v("req"))),
            let("n", c("strlen", k.cast(v("p"), "t_pu8"))),
            k.set(v("r"), k.numc(v("n"), "t_i64")),
            k.if_else(
                k.ge(v("n"), op(v("o"), "cap")),
                k.set(v("r"), kon("e_nametoolong")),
                k.if_(
                    k.eq(op(v("o"), "abandoned"), e.n(0)),
                    c("memcpy", op(v("o"), "target"), v("p"), k.add(v("n"), e.n(1))),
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
        initialized, so nothing of it is cleaned up). The operation's loop is the file's; without a file, the first
        parameter is the loop: a `loop_ref` in an owned operation, the raw loop `l` in a pending one's start."""
        if file:
            loop_let = [let("l", lp(k.fld(raw(v(file)), "loop")))]
        elif owns:
            params = ["lr"] + params
            param_types = ["loop_ref"] + param_types
            loop_let = [let("l", raw(v("lr")))]
        else:
            params = ["l"] + params
            param_types = ["t_p_loop"] + param_types
            loop_let = []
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
            *loop_let,
            let("o", call("ex_op_new", v("l"), uv("uv_req_size", kon("req_fs")))),
            uv("uv_req_set_data", op(v("o"), "req"), k.cast(v("o"), "t_pv")),
            *copy,
            *pre,
            *holds,
            k.set(op(v("o"), "cancel"), k.fn_ptr("ex_fs_cancel")),
            run(k.fn_ptr(cb)),
            k.ret(e.mb.as_(v("o"), k.lo("own_" + owns)) if owns else v("o")),
        )

    def fd():
        return k.fld(v("f"), "fd")

    fs_dep(
        "ex_fs_open",
        ["path", "flags", "mode"],
        ["buf_ref", "t_i32", "t_i32"],
        lambda cb: uv(
            "uv_fs_open", uvl(v("l")), op(v("o"), "req"), _buf_data(k, v("path_z")), v("flags"), v("mode"), cb
        ),
        cb="ex_on_fs_open",
        owns="fs_open",
        text="path",
    )
    fs_dep(
        "ex_fs_fstat",
        ["file"],
        ["file_ref"],
        lambda cb: uv("uv_fs_fstat", uvl(v("l")), op(v("o"), "req"), fd(), cb),
        cb="ex_on_fs_stat",
        owns="op",
        file="file",
    )
    fs_dep(
        "ex_fs_read_start",
        ["file", "base", "len", "offset"],
        ["file_ref", "t_pu8", "t_usize", "t_i64"],
        lambda cb: uv("uv_fs_read", uvl(v("l")), op(v("o"), "req"), fd(), v("b"), k.num(1, "t_u32"), v("offset"), cb),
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
        lambda cb: uv("uv_fs_write", uvl(v("l")), op(v("o"), "req"), fd(), v("b"), k.num(1, "t_u32"), v("offset"), cb),
        pre=copied(span(raw(v("br")), v("at"), v("len")), v("len")) + buf_aux(k.cast(v("copy"), "t_pu8"), v("len")),
        owns="op",
        file="file",
    )
    fs_dep(
        "ex_fs_realpath_start",
        ["path", "base", "cap"],
        ["buf_ref", "t_pu8", "t_usize"],
        lambda cb: uv("uv_fs_realpath", uvl(v("l")), op(v("o"), "req"), _buf_data(k, v("path_z")), cb),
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
            k.if_(k.eq(v("n"), e.n(0)), k.brk("walk")),
            k.set(v("cur"), k.fld(k.cast(v("cur"), "t_p_addrinfo"), "next")),
            k.set(v("n"), k.sub(v("n"), e.n(1))),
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
                k.ne(op(v("o"), "abandoned"), e.n(0)),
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
        ["lr", "host", "port", "ms"],
        ["loop_ref", "buf_ref", "t_u16", "t_u64"],
        "resolve_t",
        let("l", raw(v("lr"))),
        let("o", call("ex_op_new", v("l"), uv("uv_req_size", kon("req_getaddrinfo")))),
        uv("uv_req_set_data", op(v("o"), "req"), k.cast(v("o"), "t_pv")),
        let("hints", k.cast(malloc(sizeof("t_p_addrinfo")), "t_p_addrinfo")),
        c("memset", k.cast(v("hints"), "t_pv"), i32(0), sizeof("t_p_addrinfo")),
        k.set(k.fld(v("hints"), "family"), k.num(kon("af_unspec"), "t_i32")),
        k.set(k.fld(v("hints"), "socktype"), k.num(kon("sock_stream"), "t_i32")),
        k.set(op(v("o"), "aux"), k.cast(v("hints"), "t_pv")),
        let("hz", call("ex_text_z", v("host"))),
        let("service", e.call(k.lo("buf_new_empty"), e.tup())),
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
            e.if_else(
                call("ex_text_whole", v("hz")),
                uv(
                    "uv_getaddrinfo",
                    uvl(v("l")),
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
        k.ret(e.mb.as_(call("ex_op_arm", v("o"), v("ms")), k.lo("own_resolve"))),
    )
    # A connect request completes with a status, as a write does (`ex_on_write`); it is never cancelled: released,
    # it runs on, and closing the stream completes it.
    k.dep(
        top,
        "ex_connect_start",
        ["s", "addr"],
        ["t_p_stream", "t_pv"],
        "t_p_op",
        let("o", call("ex_op_new", lp(stream(v("s"), "loop")), uv("uv_req_size", kon("req_connect")))),
        uv("uv_req_set_data", op(v("o"), "req"), k.cast(v("o"), "t_pv")),
        started(uv("uv_tcp_connect", op(v("o"), "req"), stream(v("s"), "handle"), v("addr"), k.fn_ptr("ex_on_write"))),
        k.ret(v("o")),
    )
    # A Unix domain socket connect: the path (copied NUL-terminated: a NUL byte inside it is `uv.e_inval`, the
    # operation completing at once; one too long for `sockaddr_un` libuv's `uv.e_inval`, never cut) is copied by
    # libuv into the socket address before `uv_pipe_connect2` returns. Like a TCP connect it completes with a status
    # (`ex_on_write`) and is never cancelled.
    k.dep(
        top,
        "ex_pipe_connect_start",
        ["s", "path"],
        ["t_p_stream", "buf_ref"],
        "t_p_op",
        let("o", call("ex_op_new", lp(stream(v("s"), "loop")), uv("uv_req_size", kon("req_connect")))),
        uv("uv_req_set_data", op(v("o"), "req"), k.cast(v("o"), "t_pv")),
        let("pz", call("ex_text_z", v("path"))),
        started(
            e.if_else(
                call("ex_text_whole", v("pz")),
                uv(
                    "uv_pipe_connect2",
                    op(v("o"), "req"),
                    stream(v("s"), "handle"),
                    _buf_data(k, v("pz")),
                    k.sub(_buf_n(k, v("pz")), e.n(1)),
                    k.num(kon("pipe_no_truncate"), "t_u32"),
                    k.fn_ptr("ex_on_write"),
                ),
                k.num(kon("e_inval"), "t_i32"),
            )
        ),
        k.ret(v("o")),
    )
    # The port of a TCP stream's own address (big endian in the sockaddr, at the same place for IPv4 and IPv6).
    k.dep(
        top,
        "ex_tcp_port",
        ["sr"],
        ["stream_ref"],
        "t_i32",
        let("sn", e.call(k.lof("values", "zero"), k.lo("t_sockname"))),
        k.set(e.fld(v("sn"), "len"), k.num(SOCKADDR_STORAGE, "t_i32")),
        let("sa", e.call(k.lof("llvm", "addr_of"), e.rec(p("value", e.fld(v("sn"), "sa")), p("to", k.lo("t_pv"))))),
        let("lenp", e.call(k.lof("llvm", "addr_of"), e.rec(p("value", v("sn")), p("to", k.lo("t_pv"))))),
        let("r", uv("uv_tcp_getsockname", stream(raw(v("sr")), "handle"), v("sa"), v("lenp"))),
        k.if_(
            k.eq(v("r"), e.n(0)),
            let("be", k.numc(k.fld(k.cast(v("sa"), "t_p_sockaddr_in"), "port"), "t_i32")),
            k.set(v("r"), k.add(k.div(v("be"), e.n(256)), k.mul(k.rem(v("be"), e.n(256)), e.n(256)))),
        ),
        k.ret(v("r")),
    )

    # --- pending values: an operation next to raw pointers to the resources it uses, which it borrows ---
    # Each constructor is a lifetime function (lifetimes.call_of): a resource is an input borrow of the function (a
    # buffer mutable, a stream or event shared), so the pending value it returns holds a loan on the caller's binding
    # of it until it is dropped; the record keeps the plain pointers (the loans keep what they point at alive).
    top.append(e.let("lifetimes", e.import_local("lifetimes", "lifetimes-sys.atz")))
    unders = {"stream": "t_p_stream", "buf": "buf_raw", "event": "event_raw", "addrs": "t_pv", "loop": "t_p_loop"}
    borrowed = {
        "stream": "stream_ref",
        "buf": "buf_mut",
        "event": "event_ref",
        "addrs": "addrs_ref",
        "text": "buf_ref",
        "loop": "loop_ref",
    }
    for name, params, fields, start in PENDING_FNS:
        pre = "pd_" + name
        kinds = dict(params)

        def ptype(pn, kind, pre=pre):
            return pre + "_in_" + pn if kind in borrowed else kind

        for level, (pn, kind) in enumerate(params):
            if kind in borrowed:
                top.append(
                    e.let(
                        ptype(pn, kind),
                        e.call(
                            e.fld(v("lifetimes"), "input"),
                            e.rec(p("level", e.n(level)), p("type", v(borrowed[kind]))),
                        ),
                    )
                )
        rec_fields = [p(f, v(unders[kinds[pn]])) for f, pn in fields] + [p("o", v("t_p_op"))]
        top.append(e.let(pre + "_rec", e.call(k.llvm("record"), e.rec(*rec_fields))))
        top.append(
            e.let(
                pre + "_r",
                e.call(
                    e.fld(v("destructor"), "type"),
                    e.rec(
                        p("under", v(pre + "_rec")),
                        p("destroy", e.stage(call("ex_op_release", e.fld(v("self"), "o")))),
                    ),
                ),
            )
        )
        top.append(e.let(pre, e.fld(v(pre + "_r"), "type")))
        top.append(e.let(pre + "_own", e.fld(v(pre + "_r"), "own")))
        top.append(e.let(pre + "_ref", e.fld(v(pre + "_r"), "ref")))
        for fn, target, ret in [("ready", "ex_op_done", "t_i1"), ("take", "ex_op_take", "t_i64")]:
            k.dep(top, pre + "_" + fn, ["q"], [pre + "_ref"], ret, k.ret(call(target, e.fld(v("q"), "o"))))
        # the body: each borrowed resource as its plain pointer under its parameter's name
        plain = [let(pn, raw(v(pn + "_in"))) for pn, kind in params if kind in unders]
        value = e.rec(*[p(f, v(pn)) for f, pn in fields], p("o", start(k, v)))
        k.dep(
            top,
            "ex_" + name,
            [pn + "_in" if kind in borrowed else pn for pn, kind in params],
            [ptype(pn, kind) for pn, kind in params],
            pre,
            *plain,
            k.ret(e.mb.as_(value, k.lo(pre + "_own"))),
        )
        top.append(
            e.let(
                name + "_fn",
                e.call(
                    e.fld(v("lifetimes"), "call_of"),
                    e.rec(
                        p("dep", v("ex_" + name)),
                        p("params", e.tup(*[v(ptype(pn, kind)) for pn, kind in params])),
                        p("ret", v(pre)),
                    ),
                ),
            )
        )

    # --- task(co), task_local(co): the checked spawn of a coroutine ---
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    co_t = co_record_t(e)
    # The spawn's body, staged in the host function: module-level names two stages up, the host's locals one. The
    # frame's bytes move from the caller's place into the task's block (never a frame value: the module's doc).
    k2 = Kit(e, depth=2)
    fr_ptr_t = k2.host("fr_ptr_t")

    def fn_ptr2(name):
        return e.call(k2.lof("llvm", "fn_to_ptr"), e.rec(p("value", k2.host(name)), p("to", k2.lo("t_pv"))))

    def loop_arg():
        """The loop of the spawn's `lr` argument (a borrow of a loop handle), in the staged body."""
        return tm.sys_raw(e, v("lr"), k2.lof("destructor", "raw_key"))

    def spawn_body(on):
        """The spawn's statements: the frame moved to the heap and the task made on the loop `lr` (local to the
        calling thread without `on`: a trap when it is another thread's)."""
        return e.seq(
            let(
                "p",
                tm.alloc_or_trap(
                    e,
                    k2.lib("c", "malloc", k2.sizeof(fr_ptr_t)),
                    k2.lof("llvm", "ptr_to_int"),
                    k2.lo("t_isize"),
                    e.call(k2.lof("llvm", "trap"), e.tup()),
                ),
            ),
            k2.lib("c", "memcpy", v("p"), k2.cast_to(v("fr"), k2.lo("t_pv")), k2.sizeof(fr_ptr_t)),
            (
                k2.lib(
                    "core",
                    "ex_spawn_at",
                    loop_arg(),
                    v("p"),
                    fn_ptr2("resume"),
                    fn_ptr2("destroy"),
                    k2.null(),
                    k2.null(),
                    k2.null(),
                )
                if on
                else k2.lib("core", "ex_spawn_local", loop_arg(), v("p"), fn_ptr2("resume"), fn_ptr2("destroy"))
            ),
        )

    def arg(name):
        return e.fld(e.v("arg"), name)

    def lo_llvm(name):
        return e.lower(e.fld(e.v("llvm"), name))

    def thread_checks(on):
        """Host statements: every declared parameter type of the coroutine passes the detach walk (nothing in the
        frame refers to a binding of the spawning function: the task outlives it) and, for a spawn onto another loop
        (`on`), the send walk (the frame runs on that loop's thread), errors at the coroutine (values.atz)."""
        return [
            e.foreach(
                arg("params"),
                "__pt",
                e.seq(
                    *[
                        tm.module_must(
                            e,
                            e.call(
                                e.lower(e.fld(e.v("values"), name + "_check")),
                                e.rec(p("xx", tm.runtime_xx(e)), p("loc", arg("loc")), p("type", e.v("__pt"))),
                            ),
                        )
                        for name in (["detach", "send"] if on else ["detach"])
                    ]
                ),
            )
        ]

    params = ["lr", "fr"]
    param_types = [e.lower(e.v("loop_ref")), e.call(lo_llvm("h_ptr"), arg("frame_t"))]
    for name, on in [("task", True), ("task_local", False)]:
        top.append(e.let(name + "_b", e.def_func(e.v("d"), name)))
        top.append(
            e.func_impl(
                e.v(name + "_b"),
                co_t,
                e.option_type_some(e.mb.eval_value()),
                # A coroutine that cannot be spawned is the build's compile error (thrown to the module's top level).
                e.option_type_some(errs_t(e)),
                e.stage(
                    e.seq(
                        e.if_only(
                            arg("throws"),
                            module_fail(e, arg("loc"), "executor-uv: a spawned coroutine must not throw"),
                        ),
                        e.if_only(
                            arg("returns"),
                            module_fail(e, arg("loc"), "executor-uv: a spawned coroutine must not return a value"),
                        ),
                        *thread_checks(on),
                        e.let("resume", arg("resume")),
                        e.let("destroy", arg("destroy")),
                        e.let("fr_ptr_t", e.call(lo_llvm("h_ptr"), arg("frame_t"))),
                        e.ret(
                            e.call(
                                lo_llvm("func_dep"),
                                e.rec(
                                    p("name", e.s("spawn")),
                                    p("params", e.list_new(e.mb.types_string(), *[e.s(pn) for pn in params])),
                                    p(
                                        "ty",
                                        e.call(
                                            lo_llvm("h_fn"),
                                            e.rec(
                                                p("params", e.list_new(e.mb.eval_type(), *param_types)),
                                                p("ret", e.lower(e.v("t_void"))),
                                            ),
                                        ),
                                    ),
                                    p("body", e.stage(spawn_body(on))),
                                ),
                            )
                        ),
                    )
                ),
            )
        )

    # --- channels: channel(T), and spawn_join(co) over one ---
    top.append(e.let("option", e.import_local("option", "option-llvm.atz")))
    # the raw drops the per-type owned handles call: a sender's, a pending receive's
    k.dep(
        top, "ex_sender_drop", ["ch"], ["t_pv"], "t_void", call("ex_chan_sender_release", k.cast(v("ch"), "t_p_chan"))
    )
    k.dep(top, "ex_recv_drop", ["r"], ["t_pv"], "t_void", call("ex_recv_free", k.cast(v("r"), "t_p_recv")))
    label = "executor-uv: channel"
    chan_pub_t = e.rec(*[p(n, e.mb.eval_type()) for n in CHAN_TYPES], *[p(n, e.mb.eval_value()) for n in CHAN_FNS])
    tm.fn_def(
        e,
        top,
        "executor",
        "c_channel",
        e.rec(p("xx", tm.xx_t(e)), p("loc", loc_t(e)), p("elem", e.mb.eval_type())),
        e.rec(p("pub", chan_pub_t), p("receiver_own", e.mb.eval_type())),
    )
    tm.fn_fails(e, "c_channel")
    fail = tm.Fail(lambda msg: tm.fail_err(e, tm.loc(e), msg), lambda errs: tm.fail_errs(e, errs), True)

    def hm(name):
        """A module binding in the host body."""
        return e.lower(e.v(name))

    def m2(name):
        """A module binding in a body staged from the host body."""
        return tm.up(e, e.v(name), 2)

    def lib2(lib, name):
        return tm.up(e, e.fld(e.v(lib), name), 2)

    def h1(name):
        """A host local in a body staged from the host body."""
        return e.lower(e.v(name))

    def core2(f, *args):
        return e.call(lib2("core", f), args[0] if len(args) == 1 else e.tup(*args))

    def cast2(value, to):
        return tm.conv(e, lib2("llvm", "ptr_cast"), value, to)

    def pchan(ptr):
        return cast2(ptr, lib2("core", "t_p_chan"))

    def precv(ptr):
        return cast2(ptr, lib2("core", "t_p_recv"))

    def pv2(ptr):
        return cast2(ptr, m2("t_pv"))

    def raw2(ref):
        return tm.sys_raw(e, ref, lib2("destructor", "raw_key"))

    def null_pelem():
        return tm.conv(e, lib2("llvm", "int_to_ptr"), e.mb.as_(e.n(0), m2("t_isize")), h1("pelem"))

    def is_null2(ptr):
        return e.eq(tm.conv(e, lib2("llvm", "ptr_to_int"), ptr, m2("t_isize")), e.n(0))

    def place2(n):
        """The element's place in the channel node `n`."""
        return tm.ptr_at(e, cast2(core2("ex_chan_node_elem", n), h1("pelem")), e.n(0))

    def take2(n):
        return e.call(lib2("values", "elem_take"), place2(n))

    def dep(suffix, params, param_types, ret, body_):
        return tm.func_dep(
            e,
            e.lower(e.fld(e.v("llvm"), "h_func_dep")),
            e.cat(e.v("cname"), e.s(suffix)),
            params,
            tm.fn_type_of(e, hm("llvm"), param_types, ret),
            body_,
        )

    def mtype(bind, fn_mod, arg_):
        """Host statements (in the failing body): `bind` the type the const function `fn_mod` yields for `arg_`."""
        return [
            e.let(bind + "_cv", tm.must_ok(e, tm.macro_result(e, fn_mod, arg_))),
            *tm.const_type_arg(e, label, e.v(bind + "_cv"), bind, fail),
        ]

    def mtypes(bind, fn_mod, arg_, fields, values=()):
        """Host statements: `bind_<field>` each type field and value field of the record `fn_mod` yields."""
        return [
            e.let(bind + "_cv", tm.must_ok(e, tm.macro_result(e, fn_mod, arg_))),
            *tm.macro_fields(e, label, bind, fields, values, fail=fail),
        ]

    def macro_rec(bind, fields):
        return mtype(bind, e.fld(e.v("llvm"), "record"), e.rec(*fields))

    def owned_thread(bind, under, destroy, send):
        """Host statements: `bind_type`, `bind_ref`, `bind_own` of the owned type over the host local `under`, declared
        to move to other threads when `send` (destructor-sys's `h_type_thread`: a host call, so `destroy` is staged
        one below this body), else of one thread like the executor's other operations."""
        return [
            e.let(
                bind + "_r",
                e.call(
                    e.lower(e.fld(e.v("destructor"), "h_type_thread")),
                    e.rec(p("under", e.v(under)), p("destroy", destroy), p("send", e.b(send)), p("sync", e.b(False))),
                ),
            ),
            *[e.let(bind + "_" + f, e.fld(e.v(bind + "_r"), f)) for f in ["type", "ref", "own"]],
        ]

    # rx_drop(ch): the receiver's drop: no more sends, the elements left dropped, the channel's count released
    rx_drop_body = e.seq(
        core2("ex_chan_receiver_close", pchan(e.v("ch"))),
        e.mb.labeled(
            "drain",
            e.mb.loop(
                e.seq(
                    e.let("n", core2("ex_chan_pop", pchan(e.v("ch")))),
                    e.if_only(is_null2(e.v("n")), e.mb.return_label("drain")),
                    e.let("__x", take2(e.v("n"))),
                    core2("ex_chan_node_free", e.v("n")),
                )
            ),
        ),
        core2("ex_chan_release", pchan(e.v("ch"))),
    )

    def handle_of(ch, own, field):
        """A handle record (`{ch, <field>: null}`) adopted as `own`."""
        return e.mb.as_(e.rec(p("ch", ch), p(field, null_pelem())), h1(own))

    # recv_take(q): the first element (moved out of the receive's buffer, where the core copied it) as `some`, or
    # `none` when the channel is closed and empty
    take_body = e.seq(
        e.let("b", core2("ex_recv_take", precv(e.fld(raw2(e.v("q")), "r")))),
        e.ret(
            e.if_else(
                is_null2(e.v("b")),
                e.call(h1("opt_none"), e.tup()),
                e.call(
                    h1("opt_some"),
                    e.call(lib2("values", "elem_take"), tm.ptr_at(e, cast2(e.v("b"), h1("pelem")), e.n(0))),
                ),
            )
        ),
    )

    tm.fn_impl(
        e,
        top,
        "c_channel",
        tm.body(
            e,
            e.let("elem", e.fld(e.v("arg"), "elem")),
            # the element outlives the sending function and runs on the receiving thread
            *[
                tm.must_ok(
                    e,
                    e.call(
                        e.lower(e.fld(e.v("values"), n + "_check")),
                        e.rec(p("xx", tm.xx(e)), p("loc", tm.loc(e)), p("type", e.v("elem"))),
                    ),
                )
                for n in ["detach", "send"]
            ],
            *vec.size_of(e, label, e.v("elem"), "elem_size", fail),
            e.let("pelem", e.call(e.lower(e.fld(e.v("llvm"), "h_ptr")), e.v("elem"))),
            e.let("cname", e.cat(e.s("chan_"), tm.ident_of(e, tm.ty_desc(e, e.v("elem"))))),
            # the handles: a record of the channel pointer and a null pointer to the element type, which tells the
            # channels of one element type from another's and the sender from the receiver (never read)
            *macro_rec("tx_rec", [p("ch", m2("t_pv")), p("tx", h1("pelem"))]),
            *macro_rec("rx_rec", [p("ch", m2("t_pv")), p("rx", h1("pelem"))]),
            *macro_rec("pd_rec", [p("r", m2("t_pv")), p("l", m2("t_pv")), p("rx", h1("pelem"))]),
            *mtypes("opt", e.fld(e.v("option"), "type"), h1("elem"), ["type"], ["some", "none"]),
            e.let("rx_drop", dep("_rx_drop", ["ch"], [hm("t_pv")], hm("t_void"), e.stage(rx_drop_body))),
            # the owned handles: they move to other threads (nothing of a thread's own in them) but are not shared
            *owned_thread("tx", "tx_rec", e.stage(e.call(m2("ex_sender_drop"), e.fld(e.v("self"), "ch"))), True),
            *owned_thread("rx", "rx_rec", e.stage(e.call(h1("rx_drop"), e.fld(e.v("self"), "ch"))), True),
            # (the pending receive names the task waiting: of one thread)
            *owned_thread("pd", "pd_rec", e.stage(e.call(m2("ex_recv_drop"), e.fld(e.v("self"), "r"))), False),
            e.let(
                "new_dep",
                dep(
                    "_new",
                    [],
                    [],
                    e.v("rx_type"),
                    e.stage(
                        e.seq(
                            e.let("ch", core2("ex_chan_new", e.mb.as_(h1("elem_size"), m2("t_usize")))),
                            e.ret(handle_of(pv2(e.v("ch")), "rx_own", "rx")),
                        )
                    ),
                ),
            ),
            *[
                e.let(
                    name + "_dep",
                    dep(
                        "_" + name,
                        ["r"],
                        [e.v(from_ref)],
                        e.v("tx_type"),
                        e.stage(
                            e.seq(
                                e.let("ch", e.fld(raw2(e.v("r")), "ch")),
                                core2("ex_chan_sender_add", pchan(e.v("ch"))),
                                e.ret(handle_of(e.v("ch"), "tx_own", "tx")),
                            )
                        ),
                    ),
                )
                for name, from_ref in [("sender_of", "rx_ref"), ("sender_clone", "tx_ref")]
            ],
            e.let(
                "send_dep",
                dep(
                    "_send",
                    ["s", "x"],
                    [e.v("tx_ref"), e.v("elem")],
                    hm("t_i32"),
                    e.stage(
                        e.seq(
                            e.let("ch", pchan(e.fld(raw2(e.v("s")), "ch"))),
                            e.let("n", core2("ex_chan_node_new", e.v("ch"))),
                            e.call(lib2("values", "elem_put"), e.tup(place2(e.v("n")), e.v("x"))),
                            e.let("st", core2("ex_chan_push", e.v("ch"), e.v("n"))),
                            # refused (no receiver): the element is back with the caller's side, dropped here
                            e.if_only(
                                e.not_(e.eq(e.v("st"), e.n(0))),
                                e.seq(e.let("__x", take2(e.v("n"))), core2("ex_chan_node_free", e.v("n"))),
                            ),
                            e.ret(e.v("st")),
                        )
                    ),
                ),
            ),
            # recv(loop, receiver): a lifetime function over shared borrows of the task's loop handle and the receiver
            # yielding the owned pending receive, which holds loans on both
            *mtype("cin_l", e.fld(e.v("lifetimes"), "input"), e.rec(p("level", e.n(0)), p("type", m2("loop_ref")))),
            *mtype("cin", e.fld(e.v("lifetimes"), "input"), e.rec(p("level", e.n(1)), p("type", h1("rx_ref")))),
            e.let(
                "recv_dep",
                dep(
                    "_recv",
                    ["lr", "c"],
                    [e.v("cin_l"), e.v("cin")],
                    e.v("pd_type"),
                    e.stage(
                        e.seq(
                            e.let("r", core2("ex_recv_new", pchan(e.fld(raw2(e.v("c")), "ch")))),
                            e.ret(
                                e.mb.as_(
                                    e.rec(p("r", pv2(e.v("r"))), p("l", pv2(raw2(e.v("lr")))), p("rx", null_pelem())),
                                    h1("pd_own"),
                                )
                            ),
                        )
                    ),
                ),
            ),
            e.let(
                "recv_fn",
                tm.cve_value(
                    e,
                    tm.must_ok(
                        e,
                        tm.macro_result(
                            e,
                            e.fld(e.v("lifetimes"), "call_of"),
                            e.rec(
                                p("dep", h1("recv_dep")),
                                p("params", e.tup(h1("cin_l"), h1("cin"))),
                                p("ret", h1("pd_type")),
                            ),
                        ),
                    ),
                ),
            ),
            e.let(
                "ready_dep",
                dep(
                    "_recv_ready",
                    ["q"],
                    [e.v("pd_ref")],
                    hm("t_i1"),
                    e.stage(
                        e.seq(
                            e.let("q0", raw2(e.v("q"))),
                            e.ret(
                                core2(
                                    "ex_recv_ready",
                                    cast2(e.fld(e.v("q0"), "l"), lib2("core", "t_p_loop")),
                                    precv(e.fld(e.v("q0"), "r")),
                                )
                            ),
                        )
                    ),
                ),
            ),
            e.let(
                "take_dep",
                dep(
                    "_recv_take",
                    ["q"],
                    [e.v("pd_ref")],
                    e.v("opt_type"),
                    e.stage(take_body),
                ),
            ),
            e.ret(
                e.rec(
                    p(
                        "pub",
                        e.rec(
                            p("sender", e.v("tx_type")),
                            p("sender_ref", e.v("tx_ref")),
                            p("receiver", e.v("rx_type")),
                            p("receiver_ref", e.v("rx_ref")),
                            p("pending", e.v("pd_type")),
                            p("received", e.v("opt_type")),
                            p("new", e.v("new_dep")),
                            p("sender_of", e.v("sender_of_dep")),
                            p("sender_clone", e.v("sender_clone_dep")),
                            p("send", e.v("send_dep")),
                            p("recv", e.v("recv_fn")),
                            p("recv_ready", e.v("ready_dep")),
                            p("recv_take", e.v("take_dep")),
                        ),
                    ),
                    p("receiver_own", e.v("rx_own")),
                )
            ),
        ),
    )
    tm.const_fn(
        e,
        top,
        "channel_b",
        "executor.channel",
        tm.body(
            e,
            e.let("argv", e.fld(e.v("arg"), "argument")),
            e.if_only(
                e.not_(tm.cve_has(e, e.v("argv"))),
                tm.ret_m(e, tm.err_cve(e, tm.loc(e), label + ": argument has no value")),
            ),
            *tm.const_type_arg(e, label, e.v("argv"), "elem"),
            e.let(
                "__c",
                tm.unwrap_or(
                    e,
                    tm.hf_rec(e, "c_channel", p("xx", tm.xx(e)), p("loc", tm.loc(e)), p("elem", e.v("elem"))),
                    tm.fail_ret(e),
                ),
            ),
            tm.const_result(e, *[(n, e.fld(e.fld(e.v("__c"), "pub"), n)) for n in CHAN_TYPES + CHAN_FNS]),
        ),
        result=("rec", [(n, "type") for n in CHAN_TYPES] + [(n, "wrapper") for n in CHAN_FNS]),
        arg="type",
    )

    # spawn_join(co): the coroutine returns a value, delivered through a channel of its result type whose receiver the
    # spawn yields (closed without a value when the task is destroyed instead)
    name = "spawn_join"
    top.append(e.let(name + "_b", e.def_func(e.v("d"), name)))

    def place_j(n):
        return tm.ptr_at(e, k2.cast_to(k2.lib("core", "ex_chan_node_elem", n), k2.host("pelem")), e.n(0))

    join_end_body = e.seq(
        let("ch", k2.cast_to(v("ctx"), k2.lof("core", "t_p_chan"))),
        let("n", k2.lib("core", "ex_chan_node_new", v("ch"))),
        e.call(
            k2.lof("values", "elem_put"),
            e.tup(place_j(v("n")), e.call(k2.host("result"), k2.cast_to(v("fr"), fr_ptr_t))),
        ),
        let("st", k2.lib("core", "ex_chan_push", v("ch"), v("n"))),
        k2.if_(
            k2.ne(v("st"), e.n(0)),
            let("__x", e.call(k2.lof("values", "elem_take"), place_j(v("n")))),
            k2.lib("core", "ex_chan_node_free", v("n")),
        ),
        k2.lib("core", "ex_chan_sender_release", v("ch")),
    )
    join_abort_body = e.seq(k2.lib("core", "ex_chan_sender_release", k2.cast_to(v("ctx"), k2.lof("core", "t_p_chan"))))
    spawn_join_body = e.seq(
        let(
            "ch",
            k2.lib(
                "core",
                "ex_chan_new",
                k2.num(e.call(k2.lof("values", "size"), k2.host("ret_t")), "t_usize"),
            ),
        ),
        # the task is the channel's one sender
        k2.lib("core", "ex_chan_sender_add", v("ch")),
        let(
            "p",
            tm.alloc_or_trap(
                e,
                k2.lib("c", "malloc", k2.sizeof(fr_ptr_t)),
                k2.lof("llvm", "ptr_to_int"),
                k2.lo("t_isize"),
                e.call(k2.lof("llvm", "trap"), e.tup()),
            ),
        ),
        k2.lib("c", "memcpy", v("p"), k2.cast_to(v("fr"), k2.lo("t_pv")), k2.sizeof(fr_ptr_t)),
        k2.lib(
            "core",
            "ex_spawn_at",
            loop_arg(),
            v("p"),
            fn_ptr2("resume"),
            fn_ptr2("destroy"),
            e.call(k2.lof("llvm", "fn_to_ptr"), e.rec(p("value", e.lower(e.v("join_end"))), p("to", k2.lo("t_pv")))),
            e.call(k2.lof("llvm", "fn_to_ptr"), e.rec(p("value", e.lower(e.v("join_abort"))), p("to", k2.lo("t_pv")))),
            k2.cast_to(v("ch"), k2.lo("t_pv")),
        ),
        e.ret(
            e.mb.as_(
                e.rec(
                    p("ch", k2.cast_to(v("ch"), k2.lo("t_pv"))),
                    p(
                        "rx",
                        tm.conv(e, k2.lof("llvm", "int_to_ptr"), e.mb.as_(e.n(0), k2.lo("t_isize")), k2.host("pelem")),
                    ),
                ),
                k2.host("rx_own"),
            )
        ),
    )
    top.append(
        e.func_impl(
            e.v(name + "_b"),
            co_t,
            e.option_type_some(e.rec(p("spawn", e.mb.eval_value()), p("channel", chan_pub_t))),
            e.option_type_some(errs_t(e)),
            e.stage(
                e.seq(
                    e.if_only(
                        arg("throws"),
                        module_fail(e, arg("loc"), "executor-uv: a spawned coroutine must not throw"),
                    ),
                    e.if_only(
                        e.not_(arg("returns")),
                        module_fail(e, arg("loc"), "executor-uv: spawn_join takes a coroutine returning a value"),
                    ),
                    *thread_checks(on),
                    e.let("ret_t", arg("ret")),
                    e.let(
                        "chn",
                        tm.module_must(
                            e,
                            tm.hf_rec(
                                e,
                                "c_channel",
                                p("xx", tm.runtime_xx(e)),
                                p("loc", arg("loc")),
                                p("elem", e.v("ret_t")),
                            ),
                        ),
                    ),
                    e.let("rx_own", e.fld(e.v("chn"), "receiver_own")),
                    e.let("resume", arg("resume")),
                    e.let("destroy", arg("destroy")),
                    e.let("result", arg("result")),
                    e.let("fr_ptr_t", e.call(lo_llvm("h_ptr"), arg("frame_t"))),
                    e.let("pelem", e.call(lo_llvm("h_ptr"), e.v("ret_t"))),
                    e.let(
                        "join_end",
                        tm.func_dep(
                            e,
                            lo_llvm("h_func_dep"),
                            e.s("join_end"),
                            ["fr", "ctx"],
                            tm.fn_type_of(e, hm("llvm"), [hm("t_pv"), hm("t_pv")], hm("t_void")),
                            e.stage(join_end_body),
                        ),
                    ),
                    e.let(
                        "join_abort",
                        tm.func_dep(
                            e,
                            lo_llvm("h_func_dep"),
                            e.s("join_abort"),
                            ["ctx"],
                            tm.fn_type_of(e, hm("llvm"), [hm("t_pv")], hm("t_void")),
                            e.stage(join_abort_body),
                        ),
                    ),
                    e.ret(
                        e.rec(
                            p(
                                "spawn",
                                tm.func_dep(
                                    e,
                                    lo_llvm("h_func_dep"),
                                    e.s("spawn_join"),
                                    params,
                                    tm.fn_type_of(
                                        e, hm("llvm"), param_types, e.fld(e.fld(e.v("chn"), "pub"), "receiver")
                                    ),
                                    e.stage(spawn_join_body),
                                ),
                            ),
                            p("channel", e.fld(e.v("chn"), "pub")),
                        )
                    ),
                )
            ),
        )
    )

    top.append(e.finish(e.v("d")))

    fields = [p(name, e.fld(e.v(name + "_b"), "func")) for name in ["task", "task_local", "spawn_join"]]
    fields.append(p("channel", e.fld(e.v("channel_b"), "func")))
    for name, _, _, _ in PENDING_FNS:
        fields += [
            p(name, v(name + "_fn")),
            p(name + "_ready", v("pd_" + name + "_ready")),
            p(name + "_take", v("pd_" + name + "_take")),
            p("pending_" + name, v("pd_" + name)),
        ]
    fields += [p(name, v(binding)) for name, binding in EXPORTS]
    # every dependency the module made compiles, used here or not (llvm.atz's `deps_check`)
    top.append(e.call(e.fld(e.v("llvm"), "deps_check"), e.tup()))
    top.append(e.ret(e.rec(*fields)))
    return top
