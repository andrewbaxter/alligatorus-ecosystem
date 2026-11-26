"""executor_uv.atz: an executor for llvm coroutines (`llvm.coroutine_function`) over libuv, the typed layer: owned
values, borrows and the compile-time checks, over executor_uv_core.atz (the scheduler: loops, threads, tasks, operations
and channel primitives on raw pointers, which imports no safety library; this module is the one place the checks live)
and libuv_1_52.atz (the sys layer: externs, C callbacks).

Loops and threads: the executor is a value. `group(count)` yields the owned `group` of `count` libuv loops, each on a
thread of its own (thread-per-core: a task runs on its loop's thread from its spawn to its end, so nothing of a task
migrates; libuv handles belong to their loop's thread), and nothing is found implicitly: no global, no thread-local.
`loop_at(ref group, index)` is a `loop` handle (owned, counted on its group: dropping the group while one lives is a
bug, a trap; `loop_clone(ref loop)` another of the same loop):
what every spawn names and what a task is given as a parameter (by convention its first, `loop`) to make resources and
operations on. A loop used from a thread that is not its own traps (the core compares thread ids). `run(ref group)`
(on the thread that made the group) starts the other loops' threads, runs loop 0 on the caller's until the group ends
and joins them; `stop(ref loop)` stops the loop's group. Dropping the group tears the executor down (`uv_loop_close`
on every loop, `uv_library_shutdown`: libuv's thread pool joined), so nothing of libuv outlives it; a drop with a loop
running, a task live or a handle still open (a stream or a signal watch not yet dropped) is a bug (a trap): an app
drops it once `run` has returned, and what libuv keeps until then is the app's to release
(platform_linux_heap_check.atz counts it).

Tasks: `task(coroutine)` checks the coroutine `coroutine` (a `coroutine_function` result) can run detached, neither
throwing nor returning a value (else a compile error at the coroutine), that every declared parameter type passes
values.atz's `detach` walk (nothing in the frame refers to a binding of the spawning function: no borrow, no lifetime
level, no loan, since the task outlives it) and the `send` walk (the frame may run on another loop's thread: no raw
pointer, no non-atomic shared value, no owned type not declared `send`), and yields its `spawn(ref loop, frame)`: a
function taking the address of a frame never resumed (`llvm.address_of` on `coroutine.new(arguments)`, a
`pointer(frame)`) and moving its bytes (`memcpy`) into a heap task of that loop (a frame is never a value: coroutine.py,
the optimizer would unpack it leaf by leaf). `task_local(coroutine)` asks `detach` alone: its spawn takes the calling
thread's own loop (another's traps), so the frame may hold that loop's streams and events. Each loop resumes its ready
tasks in FIFO order, each until it suspends or completes (its frame is then freed), and when none is ready runs one
libuv loop iteration (`uv_run` once: it blocks for I/O, timers and signals, whose callbacks wake tasks). The group ends
when a task called `stop` (`run` yields 0, once each loop's ready tasks have run) or when every loop has nothing ready,
nothing pending in libuv and no message from another loop in flight (the tasks left wait for what never comes: `run`
yields their number; with every task completed, 0); the tasks still there are then destroyed (their frames' drop glue:
what they hold is dropped, so streams close and pending operations are cancelled), and `run` returns once libuv is done
with what they released. `run` may be called again. `spawn_join(coroutine)` takes a coroutine returning a value (not
throwing; its parameters checked as `task`'s, its result type passing `detach` and `send`) and yields `{spawn,
channel}`: `spawn(ref loop, frame)` (the frame's address, as `task`'s) spawns it and yields the receiver of a channel of
its result type (`channel`, the record `channel(T)` yields for it), which receives the result once the task completes,
or closes without one when the task is destroyed first. `channel(T)` (a constant element type passing `detach` and
`send`) yields `{sender, sender_ref, receiver, receiver_ref, pending, received, new, sender_of, sender_clone, send,
receive, receive_ready, receive_take}`: `new()` is the owned `receiver` (the channel's one receiving end; with no sender
alive the channel reads as closed), `sender_of(ref receiver)` and `sender_clone(ref sender)` owned `sender`s (any
thread's: senders and receivers move to other threads and are never shared), `send(ref sender, value)` moves `value` in
(0; `uv.e_canceled` once the receiver is gone, `value` dropped), `receive(ref loop, ref receiver)` is a pending value
(`pending`, a lifetime function's result holding loans on the task's loop handle and the receiver) awaited with
`receive_ready`/`receive_take` yielding `received`, option_llvm.atz's option of `T`: `some(value)` the first element
waiting, `none` once every sender is gone and nothing waits; dropping the receiver drops what still waits. Shared state
between threads is a mutex (mutex_uv.atz) behind an atomic shared pointer (shared_atomic_llvm.atz); a mutex guard live
across a suspension is refused at compile time (values.atz's `suspend_interface`, asked by the coroutine lowering at
every suspension). Before a group's first use, a standard descriptor (0, 1, 2) the process was started without is held
by /dev/null opened the other way (fd 0 write-only, 1 and 2 read-only): its use fails with EBADF as a closed one's does,
and no descriptor libuv opens takes its number (libuv refuses to close a standard descriptor: a loop's own would trap
the group's drop). Mutable plain globals (`llvm.global_definition`) are checked by nothing here: they are the unsafe
boundary, like the sys layer. The executor's own owned values (`stream`, `file`, `operation`, the pending values,
`event`) are of one loop's thread: none is `send`; a `buffer` (a byte vec) is, as every container of `send` elements.
Every operation names its loop: the resource-free ones take `ref loop` first (`sleep`, `signal`, `signal_watch_new`,
`tcp_new`, `pipe_new`, `file_new`, `stdout_write`, `fs_open`, `resolve`, `now`; the pending `event_wait` and
`fs_realpath` too), the others work on a resource that remembers the loop it was made on (a stream's, a file's:
`stream_loop(ref stream)` is a handle of it, `stream_now(ref stream)` its time).

Waiting: an operation is awaited like a coroutine frame through `llvm.await_function{resume, result}`: the resume is a
readiness check registering the running task as the one to wake while it is not ready, the result its outcome (an i64:
negative is a libuv error). Releasing an operation before it completes (dropping it: awaiting does once it is done)
cancels it: a sleep's or signal's handle closes, a read stops, an accept or event wait stops waiting, an fs request is
cancelled if the thread pool has not started it; a write or shutdown runs on (the bytes are the operation's), and
libuv's completion frees what was released. `timeout(operation, milliseconds)` gives an operation a deadline: past it
the operation is ready with `uv.e_timedout` (awaiting then cancels it); a later `timeout` on the same operation replaces
the deadline. Operations that refer to nothing the caller holds are owned `operation` values (awaited with
`operation_ready`/`operation_take`):
- `sleep(loop, milliseconds)` (0), `signal(loop, signal_number)` (the signal, once delivered: one-shot, the default
  action is back
afterwards);
- `signal_next(watch)` (the next delivery to a `signal_watch` (`signal_watch_new(loop, signal_number)`, owned: the
  signal is caught while it lives, deliveries nobody waits for are counted);
- `write(stream, buffer, at, length)` (`length` bytes of the borrowed buffer from `at`, copied, so the buffer is free at
  once), `write_own(stream, buffer, length)` (the owned buffer moves into the write, which drops it once libuv is done:
  nothing is copied), `write_gather(stream, spans)` (the byte ranges of `spans`, in order, as one write: `spans` is a
  `spans` slice (slice_llvm.atz, `(pointer, count) as spans_of`) of `span`s, each a slice of u8 (`(pointer, length) as
  span_of`), views of bytes the caller holds; what the stream takes at once is written straight from them, only the rest
  copied, so they are free once the call returns), `shutdown(stream)` (the write side, once the pending writes are out);
  closing the stream completes a pending write with `uv.e_canceled`; `stdout_write(loop, buffer, at, length)` writes to
  fd 1 (copied; blocking writes on libuv's thread pool, one at a time in the order they were made, so fd 1 keeps its
  mode and its sharers see whole writes; `uv.e_badf` when fd 1 is closed; `run` returns once the pending ones are out);
- `fs_open(loop, path, flags, mode)` (`path` a text: a borrowed byte vec, `buffer_ref`, as every text an operation
  takes;
the
  executor copies it NUL-terminated for libuv, and one holding a NUL byte is refused with `uv.e_inval`; awaited with
  `fs_open_ready`/`fs_open_take`: an `opened` union, `file` holding the owned file or `error` the status; a result not
  taken closes with the operation), `fs_fstat(file)` (the size of a
  regular file, `uv.e_isdir` for anything else, or the error), `fs_write(file, buffer, at, length, offset)` (copied);
- `resolve(loop, host, port, milliseconds)` (`uv_getaddrinfo` on the thread pool over the text `host`, a name or a
  numeric address (a NUL byte in it `uv.e_inval`), and the decimal `port` (u16) as the service, stream sockets of any
  family, within `milliseconds` milliseconds; awaited with `resolve_ready`/`resolve_take`: a `resolved` union,
  `addresses` holding the owned address list or `error` the status, a `uv.e_ai_*` code when the name does not resolve,
  `uv.e_timedout` past the deadline (released then, the request is cancelled if the thread pool has not started it; a
  lookup already running finishes and its list is freed); a list not taken is freed with the operation).
Operations that use memory or a handle the caller owns are pending values. Each constructor is a lifetime function
(`lifetimes.call_of`): the resources it is given are borrowed inputs, and the owned pending value it returns holds a
loan on each (a buffer the operation fills mutably, a stream or event shared) until it is dropped, so the checker
refuses dropping, moving or reassigning a resource while an operation on it is pending, and any use of a buffer being
filled; a pending value converts to no type that does not hold its loans, so it never leaves the bindings it borrows
(bind it where it is made): `read(stream, buffer, at, length)` (into `buffer` from `at`: the byte count, `uv.e_eof` at
the end), `read_within(stream, buffer, at, length, milliseconds)` (with a deadline), `accept(listener, client)` (a
connection of `listener` accepted into the fresh `client`: 0, or the error), `event_wait(loop, event)` (0, once the
event is set; `uv.e_busy` while another wait on it is pending), `fs_read(file, buffer, at, length, offset)` (the bytes
read, 0 at the end), `fs_realpath(loop, path, buffer)` (the canonical form of the text `path` (a NUL byte in it
`uv.e_inval`) into `buffer`, which must hold it with its NUL: its length, or the error), `tcp_connect(stream, addresses,
i, milliseconds)` (the fresh TCP `stream` connected to address `i` of `addresses`, an index past the list being a bug,
within `milliseconds` milliseconds: 0 once connected, or the error, `uv.e_connrefused` and `uv.e_timedout` among them; a
failed connect leaves the handle unusable, so the next attempt takes a fresh `tcp_new(loop)`; the request runs on when
the pending value is released, and closing the stream completes it with `uv.e_canceled`)., `pipe_connect(stream, path)`
(the fresh `pipe_new(loop)` stream connected to the Unix domain socket file at the text `path` (a NUL byte in it, an
empty path or one too long for `sockaddr_un` `uv.e_inval`, never cut): 0 once connected, or the error, `uv.e_noent` and
`uv.e_connrefused` among them; no deadline (a local connect completes or fails at once); a failed connect leaves the
handle unusable, and the request runs on when released, as a TCP connect's). Each is awaited with its
`<name>_ready`/`<name>_take`; dropping one releases its operation. A pending fs read fills an operation-owned buffer and
copies into `buffer` on completion, so a cancelled one that the thread pool had started never writes into released
memory. A range `at`/`length` past a buffer's end traps (a bug, not an outcome), as does a libuv status the executor
cannot report (a handle that fails to initialize) and `run` called from a task or from a thread other than the group's.

Sizes: every length, offset into a buffer, byte count and index (`at`, `length`, `buffer_new`'s length,
`addresses_length`, `tcp_connect`'s `i`) is a `usize`; deadlines and times are u64 milliseconds, file offsets i64
(libuv's `int64_t`) and outcomes i64. `count(outcome)` is an outcome that is a byte count (a read's, a write's, checked
non-negative first) as a `usize` length: the one conversion from the signed outcome (a negative one traps).

Owned values (destructor.atz): `stream` (`tcp_new(loop)`, `pipe_new(loop)`; set up by `tcp_listen(stream, host, port,
backlog)` (`host` a text, an IPv4 address, a NUL byte in it `uv.e_inval`; `port` a u16; `tcp_listen_flags` takes the
`uv_tcp_bind` flags too: `uv.tcp_reuseport` lets every loop bind its own listener to one port) and `pipe_open(stream,
descriptor)`, each a libuv status; dropping one closes it, its memory freed once libuv has closed the handle;
`tcp_port(stream)` is the port a bound or connected TCP stream has, or the error), `file` (dropping one closes the
descriptor, after the last fs operation still using it, so a descriptor is never reused under one), `buffer`
(vec_llvm.atz's byte vec, `vec(u8)`: `buffer_new(length)` is one of `length` zero bytes; its own `len`, `at(i)`, `data`
and growth are the vec's) and `addresses` (what `resolve` yields, an `addrinfo` list freed when dropped;
`addresses_length(addresses)` counts its addresses); operations take them as borrows (`stream_ref`, `file_ref`,
`buffer_ref` (`buffer_mut` for the pending ones filling it), `addresses_ref`); `file_descriptor(file)` is a file's
descriptor. An `event` (shared_llvm.atz's shared record: `event_new()`, and `event_clone(event)` another owner of the
same event for another task; the event goes with its last owner) is an auto-reset flag: `event_set(event)` completes the
pending `event_wait` or, with none, the next one. One read per stream and one accept per listener are pending at a time
(another is `uv.e_busy`). A listener error with no accept pending is reported by the next accept, once. `now(loop)` is
the loop's time in milliseconds (for deadlines).
"""

from ..llvm.kit import Kit, coroutine_record_type
from ..source_builder import entry
from ..core import values
from ..memory import box, destructor
from ..collections import vec
from . import executor_core
from .libuv import SOCKADDR_STORAGE
from .. import target_builder
from ..target_builder import errors_type, loc_type, module_fail

FILE = "executor_uv.atz"
# the decimal digits of a port (a u16) and the NUL after them: `resolve`'s service text
SERVICE_LENGTH = 6

_STREAM = [
    ("handle", "type_pointer_void"),
    ("read_operation", "type_pointer_void"),
    ("read_buffer", "type_pointer_u8"),
    ("read_length", "type_usize"),
    ("accept_operation", "type_pointer_void"),
    ("connections", "type_i32"),
    ("listen_status", "type_i32"),
    ("loop", "type_pointer_void"),
]
_EVENT = [("flag", "type_i32"), ("operation", "type_pointer_void")]
_FILE = [("descriptor", "type_i32"), ("operations", "type_i32"), ("closing", "type_i32"), ("loop", "type_pointer_void")]
_WATCH = [
    ("handle", "type_pointer_void"),
    ("operation", "type_pointer_void"),
    ("count", "type_i32"),
    ("signal_number", "type_i32"),
    ("status", "type_i32"),
    ("loop", "type_pointer_void"),
]


def _buffer_data(kit, buffer):
    """The bytes of the buffer handle `buffer` (a vec's: a borrow's under value), a `pointer(u8)`."""
    return kit.cast(kit.builder.module_builder.field(buffer, kit.lower_use("vec_data_key")), "type_pointer_u8")


def _buffer_length(kit, buffer):
    """The byte count of the buffer handle `buffer`, a usize."""
    return kit.number(kit.builder.field(buffer, "len"), "type_usize")


def _span(kit, buffer, at, length):
    """The bytes of the buffer handle `buffer` from `at`, `length` of them: a range past its end traps."""
    return kit.call("executor_buffer_span", _buffer_data(kit, buffer), _buffer_length(kit, buffer), at, length)


# (name, parameters (name, a resource kind: stream, buffer, event, addresses; `text`, a borrowed byte vec the operation
# copies at once, so it holds no loan on it; or a type binding), the pending value's fields (field, parameter), its
# operation from the parameters): the pending constructors. Every pending value also holds its operation, `operation`.
PENDING_FUNCTIONS = [
    (
        "read",
        [("stream", "stream"), ("buffer", "buffer"), ("at", "type_usize"), ("length", "type_usize")],
        [("stream", "stream"), ("buffer", "buffer")],
        lambda kit, use: kit.call(
            "executor_read_start", use("stream"), _span(kit, use("buffer"), use("at"), use("length")), use("length")
        ),
    ),
    (
        "read_within",
        [
            ("stream", "stream"),
            ("buffer", "buffer"),
            ("at", "type_usize"),
            ("length", "type_usize"),
            ("milliseconds", "type_u64"),
        ],
        [("stream", "stream"), ("buffer", "buffer")],
        lambda kit, use: kit.library_call(
            "core",
            "executor_core_operation_arm",
            kit.call(
                "executor_read_start", use("stream"), _span(kit, use("buffer"), use("at"), use("length")), use("length")
            ),
            use("milliseconds"),
        ),
    ),
    (
        "event_wait",
        [("loop", "loop"), ("event", "event")],
        [("event", "event")],
        lambda kit, use: kit.call("executor_event_wait_start", use("loop"), use("event")),
    ),
    (
        "accept",
        [("listener", "stream"), ("client", "stream")],
        [("stream", "listener"), ("client", "client")],
        lambda kit, use: kit.call("executor_accept_start", use("listener"), use("client")),
    ),
    (
        "fs_read",
        [
            ("file", "file_ref"),
            ("buffer", "buffer"),
            ("at", "type_usize"),
            ("length", "type_usize"),
            ("offset", "type_i64"),
        ],
        [("buffer", "buffer")],
        lambda kit, use: kit.call(
            "executor_fs_read_start",
            use("file"),
            _span(kit, use("buffer"), use("at"), use("length")),
            use("length"),
            use("offset"),
        ),
    ),
    (
        "fs_realpath",
        [("loop", "loop"), ("path", "text"), ("buffer", "buffer")],
        [("buffer", "buffer")],
        lambda kit, use: kit.call(
            "executor_fs_realpath_start",
            use("loop"),
            use("path_in"),
            _buffer_data(kit, use("buffer")),
            _buffer_length(kit, use("buffer")),
        ),
    ),
    (
        "tcp_connect",
        [("stream", "stream"), ("addresses", "addresses"), ("i", "type_usize"), ("milliseconds", "type_u64")],
        [("stream", "stream"), ("addresses", "addresses")],
        lambda kit, use: kit.library_call(
            "core",
            "executor_core_operation_arm",
            kit.call(
                "executor_connect_start", use("stream"), kit.call("executor_address_at", use("addresses"), use("i"))
            ),
            use("milliseconds"),
        ),
    ),
    (
        "pipe_connect",
        [("stream", "stream"), ("path", "text")],
        [("stream", "stream")],
        lambda kit, use: kit.call("executor_pipe_connect_start", use("stream"), use("path_in")),
    ),
]

# What `channel(T)` yields: the types (the owned sender and receiver handles and their borrows, the owned pending
# receive, the received option) and the functions.
CHANNEL_TYPES = ["sender", "sender_ref", "receiver", "receiver_ref", "pending", "received"]
CHANNEL_FUNCTIONS = ["new", "sender_of", "sender_clone", "send", "receive", "receive_ready", "receive_take"]
# (export, module-level binding): what the module yields besides the spawns and `channel`.
EXPORTS = [
    ("group", "executor_group_make"),
    ("group_type", "group_type"),
    ("group_ref", "group_ref"),
    ("run", "executor_run_group"),
    ("stop", "executor_stop_loop"),
    ("loop_at", "executor_loop_at_group"),
    ("loop_clone", "executor_loop_clone"),
    ("loop", "loop_type"),
    ("loop_ref", "loop_ref"),
    ("now", "executor_now_loop"),
    ("stream_loop", "executor_stream_loop"),
    ("stream_now", "executor_stream_now"),
    ("timeout", "executor_timeout"),
    ("signal_watch_new", "executor_signal_watch_new"),
    ("signal_next", "executor_signal_next"),
    ("signal_watch", "signal_watch_type"),
    ("signal_watch_ref", "signal_watch_ref"),
    ("file_new", "executor_file_new"),
    ("file_descriptor", "executor_file_descriptor"),
    ("operation_ready", "executor_operation_ready"),
    ("operation_take", "executor_operation_take_ref"),
    ("count", "executor_count"),
    ("sleep", "executor_sleep"),
    ("signal", "executor_signal"),
    ("event_new", "executor_event_new"),
    ("event_clone", "executor_event_clone"),
    ("event_set", "executor_event_set"),
    ("tcp_new", "executor_tcp_new"),
    ("tcp_listen", "executor_tcp_listen"),
    ("tcp_listen_flags", "executor_tcp_listen_flags"),
    ("pipe_new", "executor_pipe_new"),
    ("pipe_open", "executor_pipe_open"),
    ("buffer_new", "executor_buffer_new"),
    ("write", "executor_write"),
    ("write_own", "executor_write_own"),
    ("write_gather", "executor_write_gather"),
    ("span", "span_type"),
    ("span_of", "span_of"),
    ("spans", "spans_type"),
    ("spans_of", "spans_of"),
    ("shutdown", "executor_shutdown"),
    ("stdout_write", "executor_stdout_write"),
    ("fs_open", "executor_fs_open"),
    ("fs_open_ready", "executor_fs_open_ready"),
    ("fs_open_take", "executor_fs_open_take"),
    ("opened", "opened_type"),
    ("resolve", "executor_resolve"),
    ("resolve_ready", "executor_resolve_ready"),
    ("resolve_take", "executor_resolve_take"),
    ("resolved", "resolved_type"),
    ("addresses", "addresses_type"),
    ("addresses_ref", "addresses_ref"),
    ("addresses_length", "executor_addresses_length"),
    ("tcp_port", "executor_tcp_port"),
    ("fs_fstat", "executor_fs_fstat"),
    ("fs_write", "executor_fs_write"),
    ("operation", "operation_type"),
    ("stream", "stream_type"),
    ("stream_ref", "stream_ref"),
    ("file", "file_type"),
    ("file_ref", "file_ref"),
    ("buffer", "buffer_type"),
    ("buffer_ref", "buffer_ref"),
    ("buffer_mut", "buffer_mut"),
    ("event", "event_type"),
    ("event_ref", "event_ref"),
]


def module(builder):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("uv", builder.import_local("uv", "libuv_1_52.atz")))
    top.append(builder.let("core", builder.import_local("executor_core", executor_core.FILE)))
    top.append(builder.let("libc", builder.import_local("libc", "libc_hosted.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    top.append(builder.let("vec", builder.import_local("vec", vec.FILE_SYS)))
    top.append(builder.let("vec_data_key", builder.field(builder.use("vec"), "data_key")))
    top.append(builder.let("slice", builder.import_local("slice", "slice_llvm.atz")))
    top.append(builder.let("shared", builder.import_local("shared", box.FILES[box.SHARED])))
    top.append(builder.let("type_uv_buf", builder.field(builder.use("uv"), "uv_buf")))
    top.append(builder.let("type_pointer_uv_buf", builder.field(builder.use("uv"), "pointer_uv_buf")))
    top.append(builder.let("type_pointer_sockaddr_in", builder.field(builder.use("uv"), "pointer_sockaddr_in")))
    top.append(builder.let("type_pointer_addrinfo", builder.field(builder.use("uv"), "pointer_addrinfo")))
    top.append(builder.let("values", builder.import_local("values", values.FILE)))
    # `getsockname`'s out-parameters, a stack local: the length (first: its address is the struct's), then a block
    # any socket address fits
    top.append(
        builder.let(
            "type_socket_address_block",
            builder.call(
                builder.field(builder.use("llvm"), "array"),
                builder.record(
                    entry("element", builder.use("type_u8")), entry("count", builder.number(SOCKADDR_STORAGE))
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "type_socket_name",
            kit.struct_type(
                "executor.socket_name", [("length", "type_i32"), ("socket_address", "type_socket_address_block")]
            ),
        )
    )
    # the scheduler's structs and callback types are the core's (shared with it: a typed value is cast to them)
    for name in executor_core.TYPE_EXPORTS:
        top.append(builder.let(name, builder.field(builder.use("core"), name)))
    for name, fields in [("stream", _STREAM), ("file", _FILE), ("watch", _WATCH)]:
        top.append(builder.let("type_" + name, kit.struct_type("uv_executor." + name, fields)))
        top.append(builder.let("type_pointer_" + name, kit.pointer_type("type_" + name)))
    # buffers: byte vecs (their handle and adopting types for the operations holding one)
    top.append(
        builder.let("buffer_vec", builder.call(builder.field(builder.use("vec"), "type"), builder.use("type_u8")))
    )
    for name, part in [
        ("buffer_type", "type"),
        ("buffer_ref", "ref"),
        ("buffer_mut", "mut"),
        ("buffer_new_empty", "new"),
    ]:
        top.append(builder.let(name, builder.field(builder.use("buffer_vec"), part)))
    top.append(
        builder.let(
            "buffer_parts",
            builder.call(builder.field(builder.use("destructor"), "owner_parts"), builder.use("buffer_type")),
        )
    )
    # a gather write's ranges: byte slices (slice_llvm.atz views) and a slice of them
    for name, elem in [("span", "type_u8"), ("spans", "span_type")]:
        top.append(
            builder.let(name + "_slice", builder.call(builder.field(builder.use("slice"), "type"), builder.use(elem)))
        )
        top.append(builder.let(name + "_type", builder.field(builder.use(name + "_slice"), "type")))
        top.append(builder.let(name + "_of", builder.field(builder.use(name + "_slice"), "of")))
    top.append(builder.let("buffer_raw", builder.field(builder.use("buffer_parts"), "raw")))
    top.append(builder.let("buffer_own", builder.field(builder.use("buffer_parts"), "own")))
    # events: shared records (shared_llvm.atz's element: values.atz's size and alignment)
    top.append(builder.let("type_event", kit.record_type(_EVENT)))
    top.append(
        builder.let(
            "event_shared", builder.call(builder.field(builder.use("shared"), "type"), builder.use("type_event"))
        )
    )
    for name, part in [
        ("event_type", "type"),
        ("event_ref", "ref"),
        ("event_new_shared", "new"),
        ("executor_event_clone", "clone"),
    ]:
        top.append(builder.let(name, builder.field(builder.use("event_shared"), part)))
    top.append(
        builder.let(
            "event_raw",
            builder.field(
                builder.call(builder.field(builder.use("destructor"), "owner_parts"), builder.use("event_type")), "raw"
            ),
        )
    )
    kit.text(top, "string_port_format", "%d")

    use = builder.use
    sequence = builder.sequence
    let = builder.let

    def uv_call(name, *arguments):
        return kit.library_call("uv", name, *arguments)

    def libc_call(name, *arguments):
        return kit.library_call("libc", name, *arguments)

    def uv_constant(name):
        return kit.lower_field("uv", name)

    def loop_pointer(pointer):
        """A loop pointer (`type_pointer_void` stored in a resource) as the core's loop struct pointer."""
        return kit.cast(pointer, "type_pointer_loop")

    def detached(core_loop, by):
        """The loop `core_loop`'s count of handles closing, changed by `by`."""
        return increment(kit.field(core_loop, "detached"), by)

    def uv_loop(core_loop):
        """The libuv loop of the core loop `core_loop`."""
        return call("executor_core_loop_uv", core_loop)

    operation_field = kit.field
    stream = kit.field
    watch = kit.field

    def as_op(pointer):
        return kit.cast(pointer, "type_pointer_operation")

    def as_stream(pointer):
        return kit.cast(pointer, "type_pointer_stream")

    def raw(owned):
        """The under value of a borrow of an owned value."""
        return target_builder.sys_raw(builder, owned, kit.lower_field("destructor", "raw_key"))

    def size_of(pointer_type):
        return kit.size_of(kit.lower_use(pointer_type))

    def trap():
        return builder.call(kit.lower_field("llvm", "trap"), builder.tuple())

    def checked(status):
        """A libuv status the executor has nowhere to report: a failure is a bug (a handle on a live loop
        initializes), so it traps."""
        return kit.if_(kit.less(status, builder.number(0)), trap())

    def allocate(size):
        """`size` bytes from libc, or a trap when the allocation fails (target_builder's one allocate-or-trap)."""
        return target_builder.allocate_or_trap(
            builder,
            libc_call("malloc", size),
            kit.lower_field("llvm", "pointer_to_integer"),
            kit.lower_use("type_isize"),
            trap(),
        )

    def free(pointer):
        return libc_call("free", pointer)

    def i32(value):
        return kit.number(value, "type_i32")

    def true():
        return builder.module_builder.as_(builder.boolean(True), kit.lower_use("type_i1"))

    def false():
        return builder.module_builder.as_(builder.boolean(False), kit.lower_use("type_i1"))

    def call(function, *arguments):
        """A call of the module's dependency `function`, or of the core's when it is one of its exports."""
        if function in executor_core.FUNCTION_EXPORTS:
            return (
                kit.library_call("core", function, *arguments)
                if arguments
                else kit.library_call("core", function, builder.tuple())
            )
        return kit.call(function, *arguments) if arguments else kit.call(function, builder.tuple())

    def increment(place, by):
        return kit.set(place, kit.add(place, builder.number(by)))

    def not_null(pointer):
        return builder.not_(kit.is_null(pointer))

    # --- owned types ---
    def owned(name, under, destroy):
        top.append(
            builder.let(
                name + "_destructor",
                builder.call(
                    builder.field(builder.use("destructor"), "type"),
                    builder.record(entry("under", builder.use(under)), entry("destroy", builder.stage(destroy))),
                ),
            )
        )
        top.append(builder.let(name + "_type", builder.field(builder.use(name + "_destructor"), "type")))
        top.append(builder.let("own_" + name, builder.field(builder.use(name + "_destructor"), "own")))
        top.append(builder.let(name + "_ref", builder.field(builder.use(name + "_destructor"), "ref")))

    # the group: owned, torn down when dropped (after `run`: with a task live, a loop running or a loop handle still
    # held, a bug); the loop handle: a pointer to a loop of the group, any thread's to hold (a loop used from a thread
    # other than its own traps in the core), counted on the group while it lives
    owned("group", "type_pointer_group", call("executor_core_teardown", use("self")))
    top.append(
        builder.let(
            "loop_destructor",
            builder.call(
                builder.field(builder.use("destructor"), "type_thread"),
                builder.record(
                    entry("under", builder.use("type_pointer_loop")),
                    entry("destroy", builder.stage(call("executor_core_loop_release", use("self")))),
                    entry("send", builder.boolean(True)),
                    entry("sync", builder.boolean(True)),
                ),
            ),
        )
    )
    for name, part in [("loop_type", "type"), ("own_loop", "own"), ("loop_ref", "ref")]:
        top.append(builder.let(name, builder.field(builder.use("loop_destructor"), part)))

    def as_loop(core_loop):
        """A fresh handle of the loop `core_loop` (a statement list: counted, then the owned value)."""
        return sequence(
            call("executor_core_loop_hold", core_loop),
            kit.return_(builder.module_builder.as_(core_loop, kit.lower_use("own_loop"))),
        )

    kit.dependency(
        top,
        "executor_group_make",
        ["count"],
        ["type_i32"],
        "group_type",
        kit.return_(
            builder.module_builder.as_(call("executor_core_group_new", use("count")), kit.lower_use("own_group"))
        ),
    )
    kit.dependency(
        top,
        "executor_run_group",
        ["borrowed_group"],
        ["group_ref"],
        "type_i32",
        kit.return_(call("executor_core_run", raw(use("borrowed_group")))),
    )
    # stopping names a loop: the group is its (a task holds loop handles, never the group)
    kit.dependency(
        top,
        "executor_stop_loop",
        ["borrowed_loop"],
        ["loop_ref"],
        "type_void",
        call("executor_core_stop", kit.cast(kit.field(raw(use("borrowed_loop")), "group"), "type_pointer_group")),
    )
    kit.dependency(
        top,
        "executor_loop_clone",
        ["borrowed_loop"],
        ["loop_ref"],
        "loop_type",
        let("loop", raw(use("borrowed_loop"))),
        as_loop(use("loop")),
    )
    kit.dependency(
        top,
        "executor_loop_at_group",
        ["borrowed_group", "index"],
        ["group_ref", "type_i32"],
        "loop_type",
        let("loop", call("executor_core_loop_at", raw(use("borrowed_group")), use("index"))),
        as_loop(use("loop")),
    )
    kit.dependency(
        top,
        "executor_now_loop",
        ["borrowed_loop"],
        ["loop_ref"],
        "type_u64",
        kit.return_(call("executor_core_now", raw(use("borrowed_loop")))),
    )
    owned("operation", "type_pointer_operation", call("executor_core_operation_release", use("self")))
    kit.dependency(
        top,
        "executor_timeout",
        ["operation", "milliseconds"],
        ["operation_type", "type_u64"],
        "operation_type",
        call("executor_core_operation_arm", raw(use("operation")), use("milliseconds")),
        kit.return_(builder.call(builder.field(use("operation"), "move"), builder.tuple())),
    )
    kit.dependency(
        top,
        "executor_operation_ready",
        ["borrowed_operation"],
        ["operation_ref"],
        "type_i1",
        kit.return_(call("executor_core_operation_done", raw(use("borrowed_operation")))),
    )
    kit.dependency(
        top,
        "executor_operation_take_ref",
        ["borrowed_operation"],
        ["operation_ref"],
        "type_i64",
        kit.return_(call("executor_core_operation_take", raw(use("borrowed_operation")))),
    )
    # An operation's outcome that is a byte count (a read's, a write's: a libuv `ssize_t` result or the length
    # written) as a length: the one conversion from the signed outcome, lossless once the errors (negative) are
    # excluded; a negative one is a bug (the caller checks the outcome first), so it traps.
    kit.dependency(
        top,
        "executor_count",
        ["outcome"],
        ["type_i64"],
        "type_usize",
        kit.if_(kit.less(use("outcome"), builder.number(0)), trap()),
        kit.return_(kit.wrap(use("outcome"), "type_usize")),
    )

    def own_op(operation):
        return builder.module_builder.as_(operation, kit.lower_use("own_operation"))

    # A buffer is vec_llvm.atz's byte vec: every range into it is checked against its length. The executor reaches
    # its bytes through the vec's handle (a borrow's under value, `raw`), never past the call that borrows it but for
    # a pending value, whose loan keeps the buffer in place.
    kit.dependency(
        top,
        "executor_buffer_new",
        ["length"],
        ["type_usize"],
        "buffer_type",
        let("buffer", builder.call(kit.lower_use("buffer_new_empty"), builder.tuple())),
        kit.call_method(use("buffer"), "zeroed", use("length")),
        kit.return_(builder.call(builder.field(use("buffer"), "move"), builder.tuple())),
    )
    # A text (a borrowed byte vec) copied NUL-terminated for a libuv call, an owned buffer the call's body holds while
    # libuv copies it (every libuv call taking a text copies it before returning); `executor_text_whole(terminated)`
    # says whether the copy reads as all of the text: a NUL byte inside it is refused (`uv.e_inval`) rather than cutting
    # the text.
    kit.dependency(
        top,
        "executor_text_terminated",
        ["borrowed_buffer"],
        ["buffer_ref"],
        "buffer_type",
        let("source", raw(use("borrowed_buffer"))),
        let("length", _buffer_length(kit, use("source"))),
        let("terminated", builder.call(kit.lower_use("buffer_new_empty"), builder.tuple())),
        kit.call_method(use("terminated"), "zeroed", kit.add(use("length"), builder.number(1))),
        # an empty vec may have no data pointer, which memcpy must not be given
        kit.if_(
            kit.greater(use("length"), builder.number(0)),
            libc_call(
                "memcpy",
                kit.cast(_buffer_data(kit, use("terminated")), "type_pointer_void"),
                kit.cast(_buffer_data(kit, use("source")), "type_pointer_void"),
                use("length"),
            ),
        ),
        kit.return_(builder.call(builder.field(use("terminated"), "move"), builder.tuple())),
    )
    kit.dependency(
        top,
        "executor_text_whole",
        ["terminated"],
        ["buffer_ref"],
        "type_i1",
        let("terminated_raw", raw(use("terminated"))),
        kit.return_(
            kit.equal(
                libc_call("strlen", _buffer_data(kit, use("terminated_raw"))),
                kit.subtract(_buffer_length(kit, use("terminated_raw")), builder.number(1)),
            )
        ),
    )
    # The bytes `data` (the `size` of a buffer) from `at`, `length` of them: a range past the end is a bug.
    kit.dependency(
        top,
        "executor_buffer_span",
        ["data", "size", "at", "length"],
        ["type_pointer_u8", "type_usize", "type_usize", "type_usize"],
        "type_pointer_u8",
        kit.if_(kit.greater(use("at"), use("size")), trap()),
        kit.if_(kit.greater(use("length"), kit.subtract(use("size"), use("at"))), trap()),
        kit.return_(kit.add(use("data"), use("at"))),
    )

    def span(buffer, at, length):
        return _span(kit, buffer, at, length)

    def finish(operation, result):
        return call("executor_core_operation_finish", operation, kit.numeric_cast(result, "type_i64"))

    def started(status, *undo):
        """After a libuv call starting the operation `operation`: a failure to start runs `undo` and completes it at
        once."""
        return sequence(
            let("status", status),
            kit.if_(kit.less(use("status"), builder.number(0)), *undo, finish(use("operation"), use("status"))),
        )

    def buffer_auxiliary(base, length):
        """Statements: `operation`'s one-element uv_buf array over `base` (a `pointer(u8)`) and `length`, bound as
        `buffer`."""
        return [
            let("buffer", kit.cast(allocate(size_of("type_pointer_uv_buf")), "type_pointer_uv_buf")),
            kit.set(operation_field(use("operation"), "auxiliary"), kit.cast(use("buffer"), "type_pointer_void")),
            kit.set(kit.field(use("buffer"), "base"), base),
            kit.set(kit.field(use("buffer"), "len"), length),
        ]

    def copied_space(length):
        """Statements: `length` heap bytes the operation `operation` owns, bound as `copy`."""
        return [let("copy", allocate(length)), kit.set(operation_field(use("operation"), "data"), use("copy"))]

    def copied(data, length):
        """Statements: a heap copy of `length` bytes at `data` the operation `operation` owns, bound as `copy`."""
        return [
            let("copy", allocate(length)),
            libc_call("memcpy", use("copy"), kit.cast(data, "type_pointer_void"), length),
            kit.set(operation_field(use("operation"), "data"), use("copy")),
        ]

    def handle_op(name, parameters, parameter_types, kind, initialize, start, callback):
        """An operation over a one-shot handle of `kind` (`operation.request`, its data the operation):
        `initialize(handle)` initializes it, `start(handle)` starts it (a libuv status), `callback` (the handle's
        callback: its parameters after the handle, their types, its statements) closes it, and the operation completes
        once libuv has closed it, with the stored result; releasing it pending closes it at once."""
        kit.dependency(
            top,
            name + "_closed",
            ["handle"],
            ["type_pointer_void"],
            "type_void",
            let("operation", as_op(uv_call("uv_handle_get_data", use("handle")))),
            finish(use("operation"), operation_field(use("operation"), "result")),
        )
        callback_parameters, callback_types, callback_body = callback
        kit.dependency(
            top,
            "executor_on_" + name[len("executor_") :],
            ["handle"] + callback_parameters,
            ["type_pointer_void"] + callback_types,
            "type_void",
            *callback_body,
            kit.set(operation_field(as_op(uv_call("uv_handle_get_data", use("handle"))), "cancel"), kit.null()),
            uv_call("uv_close", use("handle"), kit.function_pointer(name + "_closed")),
        )
        kit.dependency(
            top,
            name + "_cancel",
            ["operation"],
            ["type_pointer_operation"],
            "type_void",
            uv_call("uv_close", operation_field(use("operation"), "request"), kit.function_pointer(name + "_closed")),
        )
        kit.dependency(
            top,
            name,
            ["borrowed_loop"] + parameters,
            ["loop_ref"] + parameter_types,
            "operation_type",
            let("loop", raw(use("borrowed_loop"))),
            let(
                "operation",
                call("executor_core_operation_new", use("loop"), uv_call("uv_handle_size", uv_constant(kind))),
            ),
            let("handle", operation_field(use("operation"), "request")),
            # a handle that does not initialize (a signal's pipe: no descriptor) never starts: the operation fails
            # at once, its memory the operation's
            let("initialize_status", initialize(use("handle"))),
            kit.if_(
                kit.less(use("initialize_status"), builder.number(0)),
                finish(use("operation"), use("initialize_status")),
                kit.return_(own_op(use("operation"))),
            ),
            uv_call("uv_handle_set_data", use("handle"), kit.cast(use("operation"), "type_pointer_void")),
            let("status", start(use("handle"))),
            kit.if_else(
                kit.less(use("status"), builder.number(0)),
                sequence(
                    kit.set(operation_field(use("operation"), "result"), kit.numeric_cast(use("status"), "type_i64")),
                    uv_call("uv_close", use("handle"), kit.function_pointer(name + "_closed")),
                ),
                kit.set(operation_field(use("operation"), "cancel"), kit.function_pointer(name + "_cancel")),
            ),
            kit.return_(own_op(use("operation"))),
        )

    handle_op(
        "executor_sleep",
        ["milliseconds"],
        ["type_u64"],
        "handle_timer",
        lambda handle: uv_call("uv_timer_init", uv_loop(use("loop")), handle),
        lambda handle: uv_call(
            "uv_timer_start",
            handle,
            kit.function_pointer("executor_on_sleep"),
            use("milliseconds"),
            kit.number(0, "type_u64"),
        ),
        ([], [], []),
    )
    handle_op(
        "executor_signal",
        ["signal_number"],
        ["type_i32"],
        "handle_signal",
        lambda handle: uv_call("uv_signal_init", uv_loop(use("loop")), handle),
        lambda handle: uv_call(
            "uv_signal_start_oneshot", handle, kit.function_pointer("executor_on_signal"), use("signal_number")
        ),
        (
            ["signal_number"],
            ["type_i32"],
            [
                kit.set(
                    operation_field(as_op(uv_call("uv_handle_get_data", use("handle"))), "result"),
                    kit.numeric_cast(use("signal_number"), "type_i64"),
                )
            ],
        ),
    )

    # --- events: one flag, as many owners as tasks share it (shared_llvm.atz: the last owner frees it); a pending
    # wait holds its waiter's owner at level 0, so the last owner never drops under a wait. The flag and the waiting
    # operation change through any owner: the executor writes the shared element in place (single-threaded). ---
    def event_field(handle, name):
        """The place of the field `name` of the event the handle `handle` (a shared block's) holds."""
        return builder.field(builder.call(builder.field(handle, "get"), builder.tuple()), name)

    kit.dependency(
        top,
        "executor_event_new",
        [],
        [],
        "event_type",
        kit.return_(
            builder.call(kit.lower_use("event_new_shared"), kit.make("type_event", flag=i32(0), operation=kit.null()))
        ),
    )
    # A pending wait's operation holds the event's handle (`operation.context`): the waiter's loan keeps the event
    # alive.
    kit.dependency(
        top,
        "executor_event_cancel",
        ["operation"],
        ["type_pointer_operation"],
        "type_void",
        kit.set(
            event_field(
                builder.module_builder.as_(operation_field(use("operation"), "context"), kit.lower_use("event_raw")),
                "operation",
            ),
            kit.null(),
        ),
        finish(use("operation"), uv_constant("e_canceled")),
    )
    kit.dependency(
        top,
        "executor_event_set",
        ["borrowed_event"],
        ["event_ref"],
        "type_void",
        let("handle", raw(use("borrowed_event"))),
        let("operation", event_field(use("handle"), "operation")),
        kit.if_(kit.is_null(use("operation")), kit.set(event_field(use("handle"), "flag"), i32(1)), kit.return_()),
        kit.set(event_field(use("handle"), "operation"), kit.null()),
        finish(as_op(use("operation")), kit.number(0, "type_i64")),
    )
    kit.dependency(
        top,
        "executor_event_wait_start",
        ["loop", "handle"],
        ["type_pointer_loop", "event_raw"],
        "type_pointer_operation",
        let("operation", call("executor_core_operation_new", use("loop"), kit.number(0, "type_usize"))),
        kit.if_(
            not_null(event_field(use("handle"), "operation")),
            finish(use("operation"), uv_constant("e_busy")),
            kit.return_(use("operation")),
        ),
        kit.if_(
            kit.not_equal(event_field(use("handle"), "flag"), builder.number(0)),
            kit.set(event_field(use("handle"), "flag"), i32(0)),
            finish(use("operation"), kit.number(0, "type_i64")),
            kit.return_(use("operation")),
        ),
        kit.set(event_field(use("handle"), "operation"), kit.cast(use("operation"), "type_pointer_void")),
        kit.set(operation_field(use("operation"), "context"), use("handle")),
        kit.set(operation_field(use("operation"), "cancel"), kit.function_pointer("executor_event_cancel")),
        kit.return_(use("operation")),
    )

    # --- signal watches ---
    def as_watch(pointer):
        return kit.cast(pointer, "type_pointer_watch")

    kit.dependency(
        top,
        "executor_watch_closed",
        ["handle"],
        ["type_pointer_void"],
        "type_void",
        let("watch", as_watch(uv_call("uv_handle_get_data", use("handle")))),
        detached(loop_pointer(watch(use("watch"), "loop")), -1),
        free(kit.cast(use("watch"), "type_pointer_void")),
        free(use("handle")),
    )
    kit.dependency(
        top,
        "executor_watch_drop",
        ["watch"],
        ["type_pointer_watch"],
        "type_void",
        let("operation", watch(use("watch"), "operation")),
        kit.if_(
            not_null(use("operation")),
            kit.set(watch(use("watch"), "operation"), kit.null()),
            finish(as_op(use("operation")), uv_constant("e_canceled")),
        ),
        kit.if_(
            kit.less(watch(use("watch"), "status"), builder.number(0)),
            free(watch(use("watch"), "handle")),
            free(kit.cast(use("watch"), "type_pointer_void")),
            kit.return_(),
        ),
        detached(loop_pointer(watch(use("watch"), "loop")), 1),
        uv_call("uv_close", watch(use("watch"), "handle"), kit.function_pointer("executor_watch_closed")),
    )
    owned("signal_watch", "type_pointer_watch", call("executor_watch_drop", use("self")))
    kit.dependency(
        top,
        "executor_on_watch",
        ["handle", "signal_number"],
        ["type_pointer_void", "type_i32"],
        "type_void",
        let("watch", as_watch(uv_call("uv_handle_get_data", use("handle")))),
        let("operation", watch(use("watch"), "operation")),
        kit.if_(kit.is_null(use("operation")), increment(watch(use("watch"), "count"), 1), kit.return_()),
        kit.set(watch(use("watch"), "operation"), kit.null()),
        finish(as_op(use("operation")), use("signal_number")),
    )
    # A watch whose handle does not initialize (a signal's pipe: no descriptor) reports that status on every
    # `signal_next`; its handle memory goes with the watch (nothing to close).
    kit.dependency(
        top,
        "executor_signal_watch_new",
        ["borrowed_loop", "signal_number"],
        ["loop_ref", "type_i32"],
        "signal_watch_type",
        let("loop", raw(use("borrowed_loop"))),
        call("executor_core_loop_check", use("loop")),
        let("watch", as_watch(allocate(size_of("type_pointer_watch")))),
        let("handle", allocate(uv_call("uv_handle_size", uv_constant("handle_signal")))),
        kit.set(watch(use("watch"), "loop"), kit.cast(use("loop"), "type_pointer_void")),
        kit.set(watch(use("watch"), "handle"), use("handle")),
        kit.set(watch(use("watch"), "operation"), kit.null()),
        kit.set(watch(use("watch"), "count"), i32(0)),
        kit.set(watch(use("watch"), "signal_number"), use("signal_number")),
        kit.set(watch(use("watch"), "status"), uv_call("uv_signal_init", uv_loop(use("loop")), use("handle"))),
        kit.if_(
            kit.greater_equal(watch(use("watch"), "status"), builder.number(0)),
            uv_call("uv_handle_set_data", use("handle"), kit.cast(use("watch"), "type_pointer_void")),
            kit.set(
                watch(use("watch"), "status"),
                uv_call(
                    "uv_signal_start", use("handle"), kit.function_pointer("executor_on_watch"), use("signal_number")
                ),
            ),
        ),
        kit.return_(builder.module_builder.as_(use("watch"), kit.lower_use("own_signal_watch"))),
    )
    kit.dependency(
        top,
        "executor_watch_cancel",
        ["operation"],
        ["type_pointer_operation"],
        "type_void",
        kit.set(watch(as_watch(operation_field(use("operation"), "context")), "operation"), kit.null()),
        finish(use("operation"), uv_constant("e_canceled")),
    )
    kit.dependency(
        top,
        "executor_signal_next",
        ["borrowed_watch"],
        ["signal_watch_ref"],
        "operation_type",
        let("watch", raw(use("borrowed_watch"))),
        let(
            "operation",
            call("executor_core_operation_new", loop_pointer(watch(use("watch"), "loop")), kit.number(0, "type_usize")),
        ),
        kit.if_(
            kit.less(watch(use("watch"), "status"), builder.number(0)),
            finish(use("operation"), watch(use("watch"), "status")),
            kit.return_(own_op(use("operation"))),
        ),
        kit.if_(
            not_null(watch(use("watch"), "operation")),
            finish(use("operation"), uv_constant("e_busy")),
            kit.return_(own_op(use("operation"))),
        ),
        kit.if_(
            kit.greater(watch(use("watch"), "count"), builder.number(0)),
            increment(watch(use("watch"), "count"), -1),
            finish(use("operation"), watch(use("watch"), "signal_number")),
            kit.return_(own_op(use("operation"))),
        ),
        kit.set(watch(use("watch"), "operation"), kit.cast(use("operation"), "type_pointer_void")),
        kit.set(operation_field(use("operation"), "context"), kit.cast(use("watch"), "type_pointer_void")),
        kit.set(operation_field(use("operation"), "cancel"), kit.function_pointer("executor_watch_cancel")),
        kit.return_(own_op(use("operation"))),
    )

    # --- streams ---
    kit.dependency(
        top,
        "executor_stream_closed",
        ["handle"],
        ["type_pointer_void"],
        "type_void",
        let("stream", as_stream(uv_call("uv_handle_get_data", use("handle")))),
        detached(loop_pointer(stream(use("stream"), "loop")), -1),
        free(use("handle")),
        free(kit.cast(use("stream"), "type_pointer_void")),
    )
    kit.dependency(
        top,
        "executor_stream_close",
        ["stream"],
        ["type_pointer_stream"],
        "type_void",
        # libuv never calls back a read or an accept once the handle closes: they complete here.
        let("read_operation", stream(use("stream"), "read_operation")),
        kit.if_(
            not_null(use("read_operation")),
            kit.set(stream(use("stream"), "read_operation"), kit.null()),
            finish(as_op(use("read_operation")), uv_constant("e_canceled")),
        ),
        let("accept_operation", stream(use("stream"), "accept_operation")),
        kit.if_(
            not_null(use("accept_operation")),
            kit.set(stream(use("stream"), "accept_operation"), kit.null()),
            finish(as_op(use("accept_operation")), uv_constant("e_canceled")),
        ),
        detached(loop_pointer(stream(use("stream"), "loop")), 1),
        uv_call("uv_close", stream(use("stream"), "handle"), kit.function_pointer("executor_stream_closed")),
    )
    owned("stream", "type_pointer_stream", call("executor_stream_close", use("self")))
    kit.dependency(
        top,
        "executor_stream_allocate",
        ["loop", "handle_size"],
        ["type_pointer_loop", "type_usize"],
        "type_pointer_stream",
        call("executor_core_loop_check", use("loop")),
        let("stream", as_stream(allocate(size_of("type_pointer_stream")))),
        kit.set(stream(use("stream"), "loop"), kit.cast(use("loop"), "type_pointer_void")),
        kit.set(stream(use("stream"), "handle"), allocate(use("handle_size"))),
        kit.set(stream(use("stream"), "read_operation"), kit.null()),
        kit.set(stream(use("stream"), "read_buffer"), kit.null("type_pointer_u8")),
        kit.set(stream(use("stream"), "read_length"), kit.number(0, "type_usize")),
        kit.set(stream(use("stream"), "accept_operation"), kit.null()),
        kit.set(stream(use("stream"), "connections"), i32(0)),
        kit.set(stream(use("stream"), "listen_status"), i32(0)),
        uv_call("uv_handle_set_data", stream(use("stream"), "handle"), kit.cast(use("stream"), "type_pointer_void")),
        kit.return_(use("stream")),
    )
    kit.dependency(
        top,
        "executor_tcp_new",
        ["borrowed_loop"],
        ["loop_ref"],
        "stream_type",
        let("loop", raw(use("borrowed_loop"))),
        let(
            "stream",
            call("executor_stream_allocate", use("loop"), uv_call("uv_handle_size", uv_constant("handle_tcp"))),
        ),
        checked(uv_call("uv_tcp_init", uv_loop(use("loop")), stream(use("stream"), "handle"))),
        kit.return_(builder.module_builder.as_(use("stream"), kit.lower_use("own_stream"))),
    )
    kit.dependency(
        top,
        "executor_pipe_new",
        ["borrowed_loop"],
        ["loop_ref"],
        "stream_type",
        let("loop", raw(use("borrowed_loop"))),
        let(
            "stream",
            call("executor_stream_allocate", use("loop"), uv_call("uv_handle_size", uv_constant("handle_named_pipe"))),
        ),
        checked(uv_call("uv_pipe_init", uv_loop(use("loop")), stream(use("stream"), "handle"), i32(0))),
        kit.return_(builder.module_builder.as_(use("stream"), kit.lower_use("own_stream"))),
    )
    kit.dependency(
        top,
        "executor_stream_loop",
        ["borrowed_stream"],
        ["stream_ref"],
        "loop_type",
        kit.return_(as_loop(loop_pointer(stream(raw(use("borrowed_stream")), "loop")))),
    )
    kit.dependency(
        top,
        "executor_stream_now",
        ["borrowed_stream"],
        ["stream_ref"],
        "type_u64",
        kit.return_(call("executor_core_now", loop_pointer(stream(raw(use("borrowed_stream")), "loop")))),
    )
    kit.dependency(
        top,
        "executor_pipe_open",
        ["borrowed_stream", "descriptor"],
        ["stream_ref", "type_i32"],
        "type_i32",
        kit.return_(uv_call("uv_pipe_open", stream(raw(use("borrowed_stream")), "handle"), use("descriptor"))),
    )

    # writes
    kit.dependency(
        top,
        "executor_on_write",
        ["request", "status"],
        ["type_pointer_void", "type_i32"],
        "type_void",
        finish(as_op(uv_call("uv_req_get_data", use("request"))), use("status")),
    )
    kit.dependency(
        top,
        "executor_write_raw",
        ["stream", "data", "length"],
        ["type_pointer_stream", "type_pointer_u8", "type_usize"],
        "type_pointer_operation",
        let(
            "operation",
            call(
                "executor_core_operation_new",
                loop_pointer(stream(use("stream"), "loop")),
                uv_call("uv_req_size", uv_constant("req_write")),
            ),
        ),
        *copied(use("data"), use("length")),
        *buffer_auxiliary(kit.cast(use("copy"), "type_pointer_u8"), use("length")),
        uv_call(
            "uv_req_set_data",
            operation_field(use("operation"), "request"),
            kit.cast(use("operation"), "type_pointer_void"),
        ),
        started(
            uv_call(
                "uv_write",
                operation_field(use("operation"), "request"),
                stream(use("stream"), "handle"),
                use("buffer"),
                kit.number(1, "type_u32"),
                kit.function_pointer("executor_on_write"),
            )
        ),
        kit.return_(use("operation")),
    )
    kit.dependency(
        top,
        "executor_write",
        ["borrowed_stream", "borrowed_buffer", "at", "length"],
        ["stream_ref", "buffer_ref", "type_usize", "type_usize"],
        "operation_type",
        kit.return_(
            own_op(
                call(
                    "executor_write_raw",
                    raw(use("borrowed_stream")),
                    span(raw(use("borrowed_buffer")), use("at"), use("length")),
                    use("length"),
                )
            )
        ),
    )
    # A gather write: the ranges' descriptors in `operation.auxiliary` (an array of uv_bufs), as much as the stream
    # takes at once written straight from the caller's bytes (`uv_try_write`: nothing of theirs is kept), the rest (all
    # of it while earlier writes are queued, `uv.e_again`) copied into `operation.data` and written from there, so the
    # ranges are free once the call returns, as `write`'s buffer is. The outcome is 0 or the error, as a write's.
    kit.dependency(
        top,
        "executor_write_gather",
        ["borrowed_stream", "spans"],
        ["stream_ref", "spans_type"],
        "operation_type",
        let("handle", stream(raw(use("borrowed_stream")), "handle")),
        let("count", kit.number(builder.field(use("spans"), "len"), "type_usize")),
        let(
            "operation",
            call(
                "executor_core_operation_new",
                loop_pointer(stream(raw(use("borrowed_stream")), "loop")),
                uv_call("uv_req_size", uv_constant("req_write")),
            ),
        ),
        kit.if_(
            kit.equal(use("count"), builder.number(0)),
            finish(use("operation"), i32(0)),
            kit.return_(own_op(use("operation"))),
        ),
        let(
            "buffers",
            kit.cast(allocate(kit.multiply(size_of("type_pointer_uv_buf"), use("count"))), "type_pointer_uv_buf"),
        ),
        kit.set(operation_field(use("operation"), "auxiliary"), kit.cast(use("buffers"), "type_pointer_void")),
        let("total", kit.number(0, "type_usize")),
        kit.for_(
            "i",
            kit.number(0, "type_usize"),
            use("count"),
            "spans",
            let("span", builder.call(builder.field(use("spans"), "at"), use("i"))),
            kit.set(kit.field(kit.add(use("buffers"), use("i")), "base"), builder.field(use("span"), "data")),
            kit.set(
                kit.field(kit.add(use("buffers"), use("i")), "len"),
                kit.number(builder.field(use("span"), "len"), "type_usize"),
            ),
            kit.set(use("total"), kit.add(use("total"), kit.number(builder.field(use("span"), "len"), "type_usize"))),
        ),
        kit.if_(
            kit.equal(use("total"), builder.number(0)),
            finish(use("operation"), i32(0)),
            kit.return_(own_op(use("operation"))),
        ),
        let("written", uv_call("uv_try_write", use("handle"), use("buffers"), kit.wrap(use("count"), "type_u32"))),
        kit.if_(kit.equal(use("written"), uv_constant("e_again")), kit.set(use("written"), i32(0))),
        kit.if_(
            kit.less(use("written"), builder.number(0)),
            finish(use("operation"), use("written")),
            kit.return_(own_op(use("operation"))),
        ),
        let("skip", kit.wrap(use("written"), "type_usize")),
        kit.if_(
            kit.equal(use("skip"), use("total")),
            finish(use("operation"), i32(0)),
            kit.return_(own_op(use("operation"))),
        ),
        # the rest: each range past what was written, in order
        *copied_space(kit.subtract(use("total"), use("skip"))),
        let("offset", kit.number(0, "type_usize")),
        kit.for_(
            "j",
            kit.number(0, "type_usize"),
            use("count"),
            "rest",
            let("buffer_length", kit.field(kit.add(use("buffers"), use("j")), "len")),
            kit.if_(
                kit.greater_equal(use("skip"), use("buffer_length")),
                kit.set(use("skip"), kit.subtract(use("skip"), use("buffer_length"))),
                kit.continue_("rest"),
            ),
            libc_call(
                "memcpy",
                kit.cast(kit.add(kit.cast(use("copy"), "type_pointer_u8"), use("offset")), "type_pointer_void"),
                kit.cast(
                    kit.add(kit.field(kit.add(use("buffers"), use("j")), "base"), use("skip")), "type_pointer_void"
                ),
                kit.subtract(use("buffer_length"), use("skip")),
            ),
            kit.set(use("offset"), kit.add(use("offset"), kit.subtract(use("buffer_length"), use("skip")))),
            kit.set(use("skip"), kit.number(0, "type_usize")),
        ),
        kit.set(kit.field(use("buffers"), "base"), kit.cast(use("copy"), "type_pointer_u8")),
        kit.set(kit.field(use("buffers"), "len"), use("offset")),
        uv_call(
            "uv_req_set_data",
            operation_field(use("operation"), "request"),
            kit.cast(use("operation"), "type_pointer_void"),
        ),
        started(
            uv_call(
                "uv_write",
                operation_field(use("operation"), "request"),
                use("handle"),
                use("buffers"),
                kit.number(1, "type_u32"),
                kit.function_pointer("executor_on_write"),
            )
        ),
        kit.return_(own_op(use("operation"))),
    )
    kit.dependency(
        top,
        "executor_stdout_write",
        ["borrowed_loop", "borrowed_buffer", "at", "length"],
        ["loop_ref", "buffer_ref", "type_usize", "type_usize"],
        "operation_type",
        kit.return_(
            own_op(
                call(
                    "executor_core_stdout_raw",
                    raw(use("borrowed_loop")),
                    span(raw(use("borrowed_buffer")), use("at"), use("length")),
                    use("length"),
                )
            )
        ),
    )
    # The drop of an owned buffer an operation holds (`operation.data`, its `data_drop`): adopted back, dropped.
    kit.dependency(
        top,
        "executor_buffer_drop",
        ["buffer_pointer"],
        ["type_pointer_void"],
        "type_void",
        let(
            "__buffer",
            builder.module_builder.as_(
                builder.module_builder.as_(use("buffer_pointer"), kit.lower_use("buffer_raw")),
                kit.lower_use("buffer_own"),
            ),
        ),
    )
    # A write of an owned buffer: the operation takes it (dropped once libuv is done), so nothing is copied.
    kit.dependency(
        top,
        "executor_write_own",
        ["borrowed_stream", "buffer", "length"],
        ["stream_ref", "buffer_type", "type_usize"],
        "operation_type",
        let(
            "forgotten_buffer",
            target_builder.sys_forget(builder, use("buffer"), kit.lower_field("destructor", "forget_key")),
        ),
        let("base", span(use("forgotten_buffer"), kit.number(0, "type_usize"), use("length"))),
        let(
            "operation",
            call(
                "executor_core_operation_new",
                loop_pointer(stream(raw(use("borrowed_stream")), "loop")),
                uv_call("uv_req_size", uv_constant("req_write")),
            ),
        ),
        kit.set(operation_field(use("operation"), "data"), use("forgotten_buffer")),
        kit.set(operation_field(use("operation"), "data_drop"), kit.function_pointer("executor_buffer_drop")),
        *buffer_auxiliary(use("base"), use("length")),
        uv_call(
            "uv_req_set_data",
            operation_field(use("operation"), "request"),
            kit.cast(use("operation"), "type_pointer_void"),
        ),
        started(
            uv_call(
                "uv_write",
                operation_field(use("operation"), "request"),
                stream(raw(use("borrowed_stream")), "handle"),
                use("buffer"),
                kit.number(1, "type_u32"),
                kit.function_pointer("executor_on_write"),
            )
        ),
        kit.return_(own_op(use("operation"))),
    )
    kit.dependency(
        top,
        "executor_shutdown",
        ["borrowed_stream"],
        ["stream_ref"],
        "operation_type",
        let(
            "operation",
            call(
                "executor_core_operation_new",
                loop_pointer(stream(raw(use("borrowed_stream")), "loop")),
                uv_call("uv_req_size", uv_constant("req_shutdown")),
            ),
        ),
        uv_call(
            "uv_req_set_data",
            operation_field(use("operation"), "request"),
            kit.cast(use("operation"), "type_pointer_void"),
        ),
        started(
            uv_call(
                "uv_shutdown",
                operation_field(use("operation"), "request"),
                stream(raw(use("borrowed_stream")), "handle"),
                kit.function_pointer("executor_on_write"),
            )
        ),
        kit.return_(own_op(use("operation"))),
    )

    # reads
    kit.dependency(
        top,
        "executor_on_allocate",
        ["handle", "suggested", "buffer"],
        ["type_pointer_void", "type_usize", "type_pointer_uv_buf"],
        "type_void",
        let("stream", as_stream(uv_call("uv_handle_get_data", use("handle")))),
        kit.set(kit.field(use("buffer"), "base"), stream(use("stream"), "read_buffer")),
        kit.set(kit.field(use("buffer"), "len"), stream(use("stream"), "read_length")),
    )
    kit.dependency(
        top,
        "executor_on_read",
        ["handle", "read_count", "buffer"],
        ["type_pointer_void", "type_isize", "type_pointer_uv_buf"],
        "type_void",
        # Nothing read (EAGAIN): libuv calls again when there is.
        kit.if_(kit.equal(use("read_count"), builder.number(0)), kit.return_()),
        let("stream", as_stream(uv_call("uv_handle_get_data", use("handle")))),
        checked(uv_call("uv_read_stop", use("handle"))),
        let("operation", stream(use("stream"), "read_operation")),
        kit.set(stream(use("stream"), "read_operation"), kit.null()),
        finish(as_op(use("operation")), use("read_count")),
    )
    kit.dependency(
        top,
        "executor_read_cancel",
        ["operation"],
        ["type_pointer_operation"],
        "type_void",
        let("stream", as_stream(operation_field(use("operation"), "context"))),
        checked(uv_call("uv_read_stop", stream(use("stream"), "handle"))),
        kit.set(stream(use("stream"), "read_operation"), kit.null()),
        finish(use("operation"), uv_constant("e_canceled")),
    )
    kit.dependency(
        top,
        "executor_read_start",
        ["stream", "base", "length"],
        ["type_pointer_stream", "type_pointer_u8", "type_usize"],
        "type_pointer_operation",
        let(
            "operation",
            call(
                "executor_core_operation_new", loop_pointer(stream(use("stream"), "loop")), kit.number(0, "type_usize")
            ),
        ),
        kit.if_(
            not_null(stream(use("stream"), "read_operation")),
            finish(use("operation"), uv_constant("e_busy")),
            kit.return_(use("operation")),
        ),
        kit.set(stream(use("stream"), "read_buffer"), use("base")),
        kit.set(stream(use("stream"), "read_length"), use("length")),
        kit.set(stream(use("stream"), "read_operation"), kit.cast(use("operation"), "type_pointer_void")),
        let(
            "status",
            uv_call(
                "uv_read_start",
                stream(use("stream"), "handle"),
                kit.function_pointer("executor_on_allocate"),
                kit.function_pointer("executor_on_read"),
            ),
        ),
        kit.if_(
            kit.less(use("status"), builder.number(0)),
            kit.set(stream(use("stream"), "read_operation"), kit.null()),
            finish(use("operation"), use("status")),
            kit.return_(use("operation")),
        ),
        kit.set(operation_field(use("operation"), "context"), kit.cast(use("stream"), "type_pointer_void")),
        kit.set(operation_field(use("operation"), "cancel"), kit.function_pointer("executor_read_cancel")),
        kit.return_(use("operation")),
    )

    # connections
    kit.dependency(
        top,
        "executor_accept_into",
        ["stream", "operation"],
        ["type_pointer_stream", "type_pointer_operation"],
        "type_void",
        finish(
            use("operation"),
            uv_call(
                "uv_accept",
                stream(use("stream"), "handle"),
                stream(as_stream(operation_field(use("operation"), "target")), "handle"),
            ),
        ),
    )
    kit.dependency(
        top,
        "executor_on_connection",
        ["server", "status"],
        ["type_pointer_void", "type_i32"],
        "type_void",
        let("stream", as_stream(uv_call("uv_handle_get_data", use("server")))),
        let("operation", stream(use("stream"), "accept_operation")),
        # Nobody accepting: the connection, or the error, waits for the next accept.
        kit.if_(
            kit.is_null(use("operation")),
            kit.if_else(
                kit.less(use("status"), builder.number(0)),
                kit.set(stream(use("stream"), "listen_status"), use("status")),
                increment(stream(use("stream"), "connections"), 1),
            ),
            kit.return_(),
        ),
        kit.set(stream(use("stream"), "accept_operation"), kit.null()),
        kit.if_else(
            kit.less(use("status"), builder.number(0)),
            finish(as_op(use("operation")), use("status")),
            call("executor_accept_into", use("stream"), as_op(use("operation"))),
        ),
    )
    kit.dependency(
        top,
        "executor_tcp_listen_flags",
        ["borrowed_stream", "host", "port", "backlog", "flags"],
        ["stream_ref", "buffer_ref", "type_u16", "type_i32", "type_u32"],
        "type_i32",
        let("host_terminated", call("executor_text_terminated", use("host"))),
        kit.if_(
            builder.not_(call("executor_text_whole", use("host_terminated"))),
            kit.return_(kit.number(uv_constant("e_inval"), "type_i32")),
        ),
        let("handle", stream(raw(use("borrowed_stream")), "handle")),
        # the address, a stack local (as `executor_tcp_port`'s): filled by `uv_ip4_addr`, read by the bind
        let("socket_name", builder.call(kit.lower_field("values", "zero"), kit.lower_use("type_socket_name"))),
        let(
            "address",
            kit.cast(
                builder.call(
                    kit.lower_field("llvm", "address_of"),
                    builder.record(
                        entry("value", builder.field(use("socket_name"), "socket_address")),
                        entry("to", kit.lower_use("type_pointer_void")),
                    ),
                ),
                "type_pointer_sockaddr_in",
            ),
        ),
        let(
            "status",
            uv_call(
                "uv_ip4_addr",
                _buffer_data(kit, use("host_terminated")),
                kit.numeric_cast(use("port"), "type_i32"),
                use("address"),
            ),
        ),
        kit.if_(
            kit.equal(use("status"), builder.number(0)),
            kit.set(use("status"), uv_call("uv_tcp_bind", use("handle"), use("address"), use("flags"))),
        ),
        kit.if_(
            kit.equal(use("status"), builder.number(0)),
            kit.set(
                use("status"),
                uv_call("uv_listen", use("handle"), use("backlog"), kit.function_pointer("executor_on_connection")),
            ),
        ),
        kit.return_(use("status")),
    )
    kit.dependency(
        top,
        "executor_tcp_listen",
        ["borrowed_stream", "host", "port", "backlog"],
        ["stream_ref", "buffer_ref", "type_u16", "type_i32"],
        "type_i32",
        kit.return_(
            call(
                "executor_tcp_listen_flags",
                use("borrowed_stream"),
                use("host"),
                use("port"),
                use("backlog"),
                kit.number(0, "type_u32"),
            )
        ),
    )
    kit.dependency(
        top,
        "executor_accept_cancel",
        ["operation"],
        ["type_pointer_operation"],
        "type_void",
        kit.set(stream(as_stream(operation_field(use("operation"), "context")), "accept_operation"), kit.null()),
        finish(use("operation"), uv_constant("e_canceled")),
    )
    kit.dependency(
        top,
        "executor_accept_start",
        ["stream", "client"],
        ["type_pointer_stream", "type_pointer_stream"],
        "type_pointer_operation",
        let(
            "operation",
            call(
                "executor_core_operation_new", loop_pointer(stream(use("stream"), "loop")), kit.number(0, "type_usize")
            ),
        ),
        kit.set(operation_field(use("operation"), "target"), kit.cast(use("client"), "type_pointer_void")),
        let("listen_error", stream(use("stream"), "listen_status")),
        # An error is reported once: the next accept tries again.
        kit.if_(
            kit.less(use("listen_error"), builder.number(0)),
            kit.set(stream(use("stream"), "listen_status"), i32(0)),
            finish(use("operation"), use("listen_error")),
            kit.return_(use("operation")),
        ),
        kit.if_(
            not_null(stream(use("stream"), "accept_operation")),
            finish(use("operation"), uv_constant("e_busy")),
            kit.return_(use("operation")),
        ),
        kit.if_(
            kit.greater(stream(use("stream"), "connections"), builder.number(0)),
            increment(stream(use("stream"), "connections"), -1),
            call("executor_accept_into", use("stream"), use("operation")),
            kit.return_(use("operation")),
        ),
        kit.set(stream(use("stream"), "accept_operation"), kit.cast(use("operation"), "type_pointer_void")),
        kit.set(operation_field(use("operation"), "context"), kit.cast(use("stream"), "type_pointer_void")),
        kit.set(operation_field(use("operation"), "cancel"), kit.function_pointer("executor_accept_cancel")),
        kit.return_(use("operation")),
    )

    # --- files ---
    # A file is `{descriptor, operations, closing}`: an operation libuv's thread pool may still be running holds it
    # (`operation.context`, `operations`), so the descriptor closes after the last of them and is never reused under
    # one.
    kit.dependency(
        top,
        "executor_descriptor_close",
        ["loop", "descriptor"],
        ["type_pointer_loop", "type_i32"],
        "type_void",
        # Synchronously (no callback): a drop cannot wait.
        let("request", allocate(uv_call("uv_req_size", uv_constant("req_fs")))),
        uv_call("uv_fs_close", uv_loop(use("loop")), use("request"), use("descriptor"), kit.null()),
        uv_call("uv_fs_req_cleanup", use("request")),
        free(use("request")),
    )
    kit.dependency(
        top,
        "executor_file_close",
        ["file"],
        ["type_pointer_file"],
        "type_void",
        call(
            "executor_descriptor_close",
            loop_pointer(kit.field(use("file"), "loop")),
            kit.field(use("file"), "descriptor"),
        ),
        free(kit.cast(use("file"), "type_pointer_void")),
    )
    kit.dependency(
        top,
        "executor_file_drop",
        ["file"],
        ["type_pointer_file"],
        "type_void",
        kit.set(kit.field(use("file"), "closing"), i32(1)),
        kit.if_(
            kit.equal(kit.field(use("file"), "operations"), builder.number(0)), call("executor_file_close", use("file"))
        ),
    )
    owned("file", "type_pointer_file", call("executor_file_drop", use("self")))
    kit.dependency(
        top,
        "executor_file_raw",
        ["loop", "descriptor"],
        ["type_pointer_loop", "type_i32"],
        "type_pointer_file",
        let("file", kit.cast(allocate(size_of("type_pointer_file")), "type_pointer_file")),
        kit.set(kit.field(use("file"), "loop"), kit.cast(use("loop"), "type_pointer_void")),
        kit.set(kit.field(use("file"), "descriptor"), use("descriptor")),
        kit.set(kit.field(use("file"), "operations"), i32(0)),
        kit.set(kit.field(use("file"), "closing"), i32(0)),
        kit.return_(use("file")),
    )
    kit.dependency(
        top,
        "executor_file_new",
        ["borrowed_loop", "descriptor"],
        ["loop_ref", "type_i32"],
        "file_type",
        kit.return_(
            builder.module_builder.as_(
                call("executor_file_raw", raw(use("borrowed_loop")), use("descriptor")), kit.lower_use("own_file")
            )
        ),
    )
    kit.dependency(
        top,
        "executor_file_descriptor",
        ["borrowed_file"],
        ["file_ref"],
        "type_i32",
        kit.return_(kit.field(raw(use("borrowed_file")), "descriptor")),
    )
    top.append(builder.let("union", builder.import_local("union", "union_llvm.atz")))

    def taken(name, union_name, variant, payload, pointer_type, adopt, release_untaken):
        """The operation `name` whose result waits in the operation (`operation.context`, a pointer) until taken: the
        union `union_name` (`variant` holding the owned result, `payload` its type; `error` the status), the owned
        operation type `<name>_type` (released untaken, `release_untaken(pointer)` lets the result go),
        `executor_<name>_ready` and `executor_<name>_take` (the result cast to `pointer_type` and adopted as `adopt`,
        once)."""
        top.append(
            builder.let(
                union_name + "_declaration",
                builder.call(
                    builder.field(builder.use("union"), "declare"),
                    builder.tuple(builder.string(variant), builder.string("error")),
                ),
            )
        )
        top.append(
            builder.let(
                union_name,
                builder.call(
                    builder.field(builder.use("union"), "implement"),
                    builder.record(
                        entry("union", builder.field(builder.use(union_name + "_declaration"), "raw")),
                        entry(
                            "payloads",
                            builder.record(
                                entry(variant, builder.use(payload)), entry("error", builder.use("type_i32"))
                            ),
                        ),
                    ),
                ),
            )
        )
        top.append(builder.let(union_name + "_type", builder.field(builder.use(union_name), "type")))
        for variant_name in [variant, "error"]:
            top.append(
                builder.let(
                    f"{union_name}_{variant_name}",
                    builder.call_method(
                        builder.field(builder.use(union_name), "make"), "get", builder.string(variant_name)
                    ),
                )
            )
        kit.dependency(
            top,
            f"executor_{name}_release",
            ["operation"],
            ["type_pointer_operation"],
            "type_void",
            let("result", operation_field(use("operation"), "context")),
            kit.if_(
                not_null(use("result")),
                kit.set(operation_field(use("operation"), "context"), kit.null()),
                release_untaken(kit.cast(use("result"), pointer_type)),
            ),
            call("executor_core_operation_release", use("operation")),
        )
        owned(name, "type_pointer_operation", call(f"executor_{name}_release", use("self")))
        kit.dependency(
            top,
            f"executor_{name}_ready",
            ["borrowed_operation"],
            [name + "_ref"],
            "type_i1",
            kit.return_(call("executor_core_operation_done", raw(use("borrowed_operation")))),
        )
        kit.dependency(
            top,
            f"executor_{name}_take",
            ["borrowed_operation"],
            [name + "_ref"],
            union_name + "_type",
            let("operation", raw(use("borrowed_operation"))),
            let("result", operation_field(use("operation"), "context")),
            kit.if_(
                not_null(use("result")),
                kit.set(operation_field(use("operation"), "context"), kit.null()),
                kit.return_(
                    builder.call(
                        kit.lower_use(f"{union_name}_{variant}"),
                        builder.module_builder.as_(kit.cast(use("result"), pointer_type), kit.lower_use(adopt)),
                    )
                ),
            ),
            kit.return_(
                builder.call(
                    kit.lower_use(union_name + "_error"),
                    kit.wrap(call("executor_core_operation_take", use("operation")), "type_i32"),
                )
            ),
        )

    # `opened`: what `fs_open` yields, the owned file or the status; released untaken, the descriptor closes.
    taken(
        "fs_open",
        "opened",
        "file",
        "file_type",
        "type_pointer_file",
        "own_file",
        lambda file: call("executor_file_drop", file),
    )
    kit.dependency(
        top,
        "executor_file_operation_done",
        ["operation"],
        ["type_pointer_operation"],
        "type_void",
        kit.if_(kit.is_null(operation_field(use("operation"), "context")), kit.return_()),
        let("file", kit.cast(operation_field(use("operation"), "context"), "type_pointer_file")),
        kit.set(operation_field(use("operation"), "context"), kit.null()),
        increment(kit.field(use("file"), "operations"), -1),
        kit.if_(
            builder.module_builder.operator_and(
                kit.not_equal(kit.field(use("file"), "closing"), builder.number(0)),
                kit.equal(kit.field(use("file"), "operations"), builder.number(0)),
            ),
            call("executor_file_close", use("file")),
        ),
    )
    kit.dependency(
        top,
        "executor_fs_cancel",
        ["operation"],
        ["type_pointer_operation"],
        "type_void",
        # The callback still comes (`uv.e_canceled`, or the result if the thread pool had started): that frees it.
        uv_call("uv_cancel", operation_field(use("operation"), "request")),
    )
    kit.dependency(
        top,
        "executor_on_fs",
        ["request"],
        ["type_pointer_void"],
        "type_void",
        let("result", uv_call("uv_fs_get_result", use("request"))),
        uv_call("uv_fs_req_cleanup", use("request")),
        let("operation", as_op(uv_call("uv_req_get_data", use("request")))),
        call("executor_file_operation_done", use("operation")),
        finish(use("operation"), use("result")),
    )
    kit.dependency(
        top,
        "executor_on_fs_open",
        ["request"],
        ["type_pointer_void"],
        "type_void",
        let("result", uv_call("uv_fs_get_result", use("request"))),
        uv_call("uv_fs_req_cleanup", use("request")),
        let("operation", as_op(uv_call("uv_req_get_data", use("request")))),
        kit.if_(
            kit.greater_equal(use("result"), builder.number(0)),
            # Released while opening: nobody will own the descriptor.
            kit.if_else(
                kit.not_equal(operation_field(use("operation"), "abandoned"), builder.number(0)),
                call(
                    "executor_descriptor_close",
                    loop_pointer(operation_field(use("operation"), "loop")),
                    kit.wrap(use("result"), "type_i32"),
                ),
                kit.set(
                    operation_field(use("operation"), "context"),
                    kit.cast(
                        call(
                            "executor_file_raw",
                            loop_pointer(operation_field(use("operation"), "loop")),
                            kit.wrap(use("result"), "type_i32"),
                        ),
                        "type_pointer_void",
                    ),
                ),
            ),
        ),
        finish(use("operation"), use("result")),
    )
    kit.dependency(
        top,
        "executor_on_fs_stat",
        ["request"],
        ["type_pointer_void"],
        "type_void",
        let("result", uv_call("uv_fs_get_result", use("request"))),
        kit.if_(
            kit.greater_equal(use("result"), builder.number(0)),
            let("stat_buffer", uv_call("uv_fs_get_statbuf", use("request"))),
            kit.if_else(
                kit.equal(
                    builder.module_builder.operator_and(kit.field(use("stat_buffer"), "mode"), uv_constant("s_ifmt")),
                    uv_constant("s_ifreg"),
                ),
                kit.set(use("result"), kit.numeric_cast(kit.field(use("stat_buffer"), "size"), "type_i64")),
                kit.set(use("result"), uv_constant("e_isdir")),
            ),
        ),
        uv_call("uv_fs_req_cleanup", use("request")),
        let("operation", as_op(uv_call("uv_req_get_data", use("request")))),
        call("executor_file_operation_done", use("operation")),
        finish(use("operation"), use("result")),
    )
    kit.dependency(
        top,
        "executor_on_fs_read",
        ["request"],
        ["type_pointer_void"],
        "type_void",
        let("result", kit.numeric_cast(uv_call("uv_fs_get_result", use("request")), "type_i64")),
        uv_call("uv_fs_req_cleanup", use("request")),
        let("operation", as_op(uv_call("uv_req_get_data", use("request")))),
        # The bytes reach the caller's buffer only while the caller still holds the operation.
        kit.if_(
            builder.module_builder.operator_and(
                kit.equal(operation_field(use("operation"), "abandoned"), builder.number(0)),
                kit.greater(use("result"), builder.number(0)),
            ),
            libc_call(
                "memcpy",
                operation_field(use("operation"), "target"),
                operation_field(use("operation"), "data"),
                call("executor_count", use("result")),
            ),
        ),
        call("executor_file_operation_done", use("operation")),
        finish(use("operation"), use("result")),
    )
    kit.dependency(
        top,
        "executor_on_fs_realpath",
        ["request"],
        ["type_pointer_void"],
        "type_void",
        let("result", uv_call("uv_fs_get_result", use("request"))),
        let("operation", as_op(uv_call("uv_req_get_data", use("request")))),
        kit.if_(
            kit.greater_equal(use("result"), builder.number(0)),
            let("resolved_path", uv_call("uv_fs_get_ptr", use("request"))),
            let("length", libc_call("strlen", kit.cast(use("resolved_path"), "type_pointer_u8"))),
            kit.set(use("result"), kit.numeric_cast(use("length"), "type_i64")),
            kit.if_else(
                kit.greater_equal(use("length"), operation_field(use("operation"), "capacity")),
                kit.set(use("result"), uv_constant("e_nametoolong")),
                kit.if_(
                    kit.equal(operation_field(use("operation"), "abandoned"), builder.number(0)),
                    libc_call(
                        "memcpy",
                        operation_field(use("operation"), "target"),
                        use("resolved_path"),
                        kit.add(use("length"), builder.number(1)),
                    ),
                ),
            ),
        ),
        uv_call("uv_fs_req_cleanup", use("request")),
        finish(use("operation"), use("result")),
    )

    def file_system_dependency(
        name, parameters, parameter_types, start, callback="executor_on_fs", before=(), owns=None, file=None, text=None
    ):
        """An fs operation: a request (data: the operation), `before` statements, then `start(callback)`; owned as the
        adopting type `owns` when given (it refers to nothing the caller holds), else the raw operation a pending value
        holds. `file`: the parameter of the file it holds until libuv is done. `text`: the parameter that is a text
        (`buffer_ref`), copied NUL-terminated as `<text>_terminated` for `start` (libuv copies it again before
        returning); one holding a NUL byte completes the operation with `uv.e_inval` without starting it (the request
        was never initialized, so nothing of it is cleaned up). The operation's loop is the file's; without a file, the
        first
        parameter is the loop: a `loop_ref` in an owned operation, the raw loop `loop` in a pending one's start."""
        if file:
            loop_let = [let("loop", loop_pointer(kit.field(raw(use(file)), "loop")))]
        elif owns:
            parameters = ["borrowed_loop"] + parameters
            parameter_types = ["loop_ref"] + parameter_types
            loop_let = [let("loop", raw(use("borrowed_loop")))]
        else:
            parameters = ["loop"] + parameters
            parameter_types = ["type_pointer_loop"] + parameter_types
            loop_let = []
        copy = [let(text + "_terminated", call("executor_text_terminated", use(text)))] if text else []
        if text:
            undo = [
                kit.set(operation_field(use("operation"), "cancel"), kit.null()),
                call("executor_file_operation_done", use("operation")),
            ]

            def run(callback_name):
                return kit.if_else(
                    call("executor_text_whole", use(text + "_terminated")),
                    started(
                        start(callback_name),
                        *undo,
                        uv_call("uv_fs_req_cleanup", operation_field(use("operation"), "request")),
                    ),
                    sequence(*undo, finish(use("operation"), kit.number(uv_constant("e_inval"), "type_i32"))),
                )

        else:

            def run(callback_name):
                return started(
                    start(callback_name),
                    kit.set(operation_field(use("operation"), "cancel"), kit.null()),
                    uv_call("uv_fs_req_cleanup", operation_field(use("operation"), "request")),
                    call("executor_file_operation_done", use("operation")),
                )

        holds = (
            [
                let("file_pointer", raw(use(file))),
                kit.set(
                    operation_field(use("operation"), "context"), kit.cast(use("file_pointer"), "type_pointer_void")
                ),
                increment(kit.field(use("file_pointer"), "operations"), 1),
            ]
            if file
            else []
        )
        kit.dependency(
            top,
            name,
            parameters,
            parameter_types,
            owns + "_type" if owns else "type_pointer_operation",
            *loop_let,
            let(
                "operation",
                call("executor_core_operation_new", use("loop"), uv_call("uv_req_size", uv_constant("req_fs"))),
            ),
            uv_call(
                "uv_req_set_data",
                operation_field(use("operation"), "request"),
                kit.cast(use("operation"), "type_pointer_void"),
            ),
            *copy,
            *before,
            *holds,
            kit.set(operation_field(use("operation"), "cancel"), kit.function_pointer("executor_fs_cancel")),
            run(kit.function_pointer(callback)),
            kit.return_(
                builder.module_builder.as_(use("operation"), kit.lower_use("own_" + owns)) if owns else use("operation")
            ),
        )

    def descriptor():
        return kit.field(use("file_pointer"), "descriptor")

    file_system_dependency(
        "executor_fs_open",
        ["path", "flags", "mode"],
        ["buffer_ref", "type_i32", "type_i32"],
        lambda callback: uv_call(
            "uv_fs_open",
            uv_loop(use("loop")),
            operation_field(use("operation"), "request"),
            _buffer_data(kit, use("path_terminated")),
            use("flags"),
            use("mode"),
            callback,
        ),
        callback="executor_on_fs_open",
        owns="fs_open",
        text="path",
    )
    file_system_dependency(
        "executor_fs_fstat",
        ["file"],
        ["file_ref"],
        lambda callback: uv_call(
            "uv_fs_fstat",
            uv_loop(use("loop")),
            operation_field(use("operation"), "request"),
            descriptor(),
            callback,
        ),
        callback="executor_on_fs_stat",
        owns="operation",
        file="file",
    )
    file_system_dependency(
        "executor_fs_read_start",
        ["file", "base", "length", "offset"],
        ["file_ref", "type_pointer_u8", "type_usize", "type_i64"],
        lambda callback: uv_call(
            "uv_fs_read",
            uv_loop(use("loop")),
            operation_field(use("operation"), "request"),
            descriptor(),
            use("buffer"),
            kit.number(1, "type_u32"),
            use("offset"),
            callback,
        ),
        callback="executor_on_fs_read",
        before=[
            kit.set(operation_field(use("operation"), "target"), kit.cast(use("base"), "type_pointer_void")),
            *copied_space(use("length")),
            *buffer_auxiliary(kit.cast(use("copy"), "type_pointer_u8"), use("length")),
        ],
        file="file",
    )
    file_system_dependency(
        "executor_fs_write",
        ["file", "borrowed_buffer", "at", "length", "offset"],
        ["file_ref", "buffer_ref", "type_usize", "type_usize", "type_i64"],
        lambda callback: uv_call(
            "uv_fs_write",
            uv_loop(use("loop")),
            operation_field(use("operation"), "request"),
            descriptor(),
            use("buffer"),
            kit.number(1, "type_u32"),
            use("offset"),
            callback,
        ),
        before=copied(span(raw(use("borrowed_buffer")), use("at"), use("length")), use("length"))
        + buffer_auxiliary(kit.cast(use("copy"), "type_pointer_u8"), use("length")),
        owns="operation",
        file="file",
    )
    file_system_dependency(
        "executor_fs_realpath_start",
        ["path", "base", "capacity"],
        ["buffer_ref", "type_pointer_u8", "type_usize"],
        lambda callback: uv_call(
            "uv_fs_realpath",
            uv_loop(use("loop")),
            operation_field(use("operation"), "request"),
            _buffer_data(kit, use("path_terminated")),
            callback,
        ),
        callback="executor_on_fs_realpath",
        before=[
            kit.set(operation_field(use("operation"), "target"), kit.cast(use("base"), "type_pointer_void")),
            kit.set(operation_field(use("operation"), "capacity"), use("capacity")),
        ],
        text="path",
    )

    # --- addresses: `resolve` yields an owned addrinfo list, `tcp_connect` connects a stream to one of its entries ---
    owned("addresses", "type_pointer_void", uv_call("uv_freeaddrinfo", use("self")))
    kit.dependency(
        top,
        "executor_addresses_length",
        ["borrowed_addresses"],
        ["addresses_ref"],
        "type_usize",
        let("count", kit.number(0, "type_usize")),
        let("address", raw(use("borrowed_addresses"))),
        kit.loop(
            "count",
            kit.if_(kit.is_null(use("address")), kit.break_("count")),
            increment(use("count"), 1),
            kit.set(use("address"), kit.field(kit.cast(use("address"), "type_pointer_addrinfo"), "next")),
        ),
        kit.return_(use("count")),
    )
    # The socket address of entry `i` of the list `addresses`: an index past its end is a bug.
    kit.dependency(
        top,
        "executor_address_at",
        ["addresses", "i"],
        ["type_pointer_void", "type_usize"],
        "type_pointer_void",
        let("current", use("addresses")),
        let("remaining", use("i")),
        kit.loop(
            "walk",
            kit.if_(kit.is_null(use("current")), trap()),
            kit.if_(kit.equal(use("remaining"), builder.number(0)), kit.break_("walk")),
            kit.set(use("current"), kit.field(kit.cast(use("current"), "type_pointer_addrinfo"), "next")),
            kit.set(use("remaining"), kit.subtract(use("remaining"), builder.number(1))),
        ),
        kit.return_(kit.field(kit.cast(use("current"), "type_pointer_addrinfo"), "addr")),
    )
    # The list reaches the caller only while the caller still holds the operation.
    kit.dependency(
        top,
        "executor_on_resolve",
        ["request", "status", "address_list"],
        ["type_pointer_void", "type_i32", "type_pointer_void"],
        "type_void",
        let("operation", as_op(uv_call("uv_req_get_data", use("request")))),
        kit.if_(
            not_null(use("address_list")),
            kit.if_else(
                kit.not_equal(operation_field(use("operation"), "abandoned"), builder.number(0)),
                uv_call("uv_freeaddrinfo", use("address_list")),
                kit.set(operation_field(use("operation"), "context"), use("address_list")),
            ),
        ),
        finish(use("operation"), use("status")),
    )
    # `resolved`: what `resolve` yields, the owned list or the status; released untaken, the list is freed.
    taken(
        "resolve",
        "resolved",
        "addresses",
        "addresses_type",
        "type_pointer_void",
        "own_addresses",
        lambda addresses: uv_call("uv_freeaddrinfo", addresses),
    )
    # The hints (`operation.auxiliary`: stream sockets, any family) are the operation's; the host (copied
    # NUL-terminated: a NUL byte inside it is `uv.e_inval`, the operation completing at once) and the service text (the
    # port, decimal, in a call-local buffer) are copied by libuv before `uv_getaddrinfo` returns, so nothing of the
    # caller's is kept.
    kit.dependency(
        top,
        "executor_resolve",
        ["borrowed_loop", "host", "port", "milliseconds"],
        ["loop_ref", "buffer_ref", "type_u16", "type_u64"],
        "resolve_type",
        let("loop", raw(use("borrowed_loop"))),
        let(
            "operation",
            call("executor_core_operation_new", use("loop"), uv_call("uv_req_size", uv_constant("req_getaddrinfo"))),
        ),
        uv_call(
            "uv_req_set_data",
            operation_field(use("operation"), "request"),
            kit.cast(use("operation"), "type_pointer_void"),
        ),
        let("hints", kit.cast(allocate(size_of("type_pointer_addrinfo")), "type_pointer_addrinfo")),
        libc_call("memset", kit.cast(use("hints"), "type_pointer_void"), i32(0), size_of("type_pointer_addrinfo")),
        kit.set(kit.field(use("hints"), "family"), kit.number(uv_constant("af_unspec"), "type_i32")),
        kit.set(kit.field(use("hints"), "socktype"), kit.number(uv_constant("sock_stream"), "type_i32")),
        kit.set(operation_field(use("operation"), "auxiliary"), kit.cast(use("hints"), "type_pointer_void")),
        let("host_terminated", call("executor_text_terminated", use("host"))),
        let("service", builder.call(kit.lower_use("buffer_new_empty"), builder.tuple())),
        kit.call_method(use("service"), "zeroed", kit.number(SERVICE_LENGTH, "type_usize")),
        libc_call(
            "snprintf",
            _buffer_data(kit, use("service")),
            kit.number(SERVICE_LENGTH, "type_usize"),
            kit.c_string("string_port_format"),
            kit.numeric_cast(use("port"), "type_i32"),
        ),
        kit.set(operation_field(use("operation"), "cancel"), kit.function_pointer("executor_fs_cancel")),
        started(
            builder.if_else(
                call("executor_text_whole", use("host_terminated")),
                uv_call(
                    "uv_getaddrinfo",
                    uv_loop(use("loop")),
                    operation_field(use("operation"), "request"),
                    kit.function_pointer("executor_on_resolve"),
                    _buffer_data(kit, use("host_terminated")),
                    _buffer_data(kit, use("service")),
                    kit.cast(use("hints"), "type_pointer_void"),
                ),
                kit.number(uv_constant("e_inval"), "type_i32"),
            ),
            kit.set(operation_field(use("operation"), "cancel"), kit.null()),
        ),
        # past the deadline the resolve is ready with `uv.e_timedout`; releasing it cancels it while still queued
        kit.return_(
            builder.module_builder.as_(
                call("executor_core_operation_arm", use("operation"), use("milliseconds")), kit.lower_use("own_resolve")
            )
        ),
    )
    # A connect request completes with a status, as a write does (`executor_on_write`); it is never cancelled: released,
    # it runs on, and closing the stream completes it.
    kit.dependency(
        top,
        "executor_connect_start",
        ["stream", "address"],
        ["type_pointer_stream", "type_pointer_void"],
        "type_pointer_operation",
        let(
            "operation",
            call(
                "executor_core_operation_new",
                loop_pointer(stream(use("stream"), "loop")),
                uv_call("uv_req_size", uv_constant("req_connect")),
            ),
        ),
        uv_call(
            "uv_req_set_data",
            operation_field(use("operation"), "request"),
            kit.cast(use("operation"), "type_pointer_void"),
        ),
        started(
            uv_call(
                "uv_tcp_connect",
                operation_field(use("operation"), "request"),
                stream(use("stream"), "handle"),
                use("address"),
                kit.function_pointer("executor_on_write"),
            )
        ),
        kit.return_(use("operation")),
    )
    # A Unix domain socket connect: the path (copied NUL-terminated: a NUL byte inside it is `uv.e_inval`, the
    # operation completing at once; one too long for `sockaddr_un` libuv's `uv.e_inval`, never cut) is copied by
    # libuv into the socket address before `uv_pipe_connect2` returns. Like a TCP connect it completes with a status
    # (`executor_on_write`) and is never cancelled.
    kit.dependency(
        top,
        "executor_pipe_connect_start",
        ["stream", "path"],
        ["type_pointer_stream", "buffer_ref"],
        "type_pointer_operation",
        let(
            "operation",
            call(
                "executor_core_operation_new",
                loop_pointer(stream(use("stream"), "loop")),
                uv_call("uv_req_size", uv_constant("req_connect")),
            ),
        ),
        uv_call(
            "uv_req_set_data",
            operation_field(use("operation"), "request"),
            kit.cast(use("operation"), "type_pointer_void"),
        ),
        let("path_terminated", call("executor_text_terminated", use("path"))),
        started(
            builder.if_else(
                call("executor_text_whole", use("path_terminated")),
                uv_call(
                    "uv_pipe_connect2",
                    operation_field(use("operation"), "request"),
                    stream(use("stream"), "handle"),
                    _buffer_data(kit, use("path_terminated")),
                    kit.subtract(_buffer_length(kit, use("path_terminated")), builder.number(1)),
                    kit.number(uv_constant("pipe_no_truncate"), "type_u32"),
                    kit.function_pointer("executor_on_write"),
                ),
                kit.number(uv_constant("e_inval"), "type_i32"),
            )
        ),
        kit.return_(use("operation")),
    )
    # The port of a TCP stream's own address (big endian in the sockaddr, at the same place for IPv4 and IPv6).
    kit.dependency(
        top,
        "executor_tcp_port",
        ["borrowed_stream"],
        ["stream_ref"],
        "type_i32",
        let("socket_name", builder.call(kit.lower_field("values", "zero"), kit.lower_use("type_socket_name"))),
        kit.set(builder.field(use("socket_name"), "length"), kit.number(SOCKADDR_STORAGE, "type_i32")),
        let(
            "socket_address",
            builder.call(
                kit.lower_field("llvm", "address_of"),
                builder.record(
                    entry("value", builder.field(use("socket_name"), "socket_address")),
                    entry("to", kit.lower_use("type_pointer_void")),
                ),
            ),
        ),
        let(
            "length_pointer",
            builder.call(
                kit.lower_field("llvm", "address_of"),
                builder.record(entry("value", use("socket_name")), entry("to", kit.lower_use("type_pointer_void"))),
            ),
        ),
        let(
            "status",
            uv_call(
                "uv_tcp_getsockname",
                stream(raw(use("borrowed_stream")), "handle"),
                use("socket_address"),
                use("length_pointer"),
            ),
        ),
        kit.if_(
            kit.equal(use("status"), builder.number(0)),
            let(
                "big_endian_port",
                kit.numeric_cast(
                    kit.field(kit.cast(use("socket_address"), "type_pointer_sockaddr_in"), "port"), "type_i32"
                ),
            ),
            kit.set(
                use("status"),
                kit.add(
                    kit.divide(use("big_endian_port"), builder.number(256)),
                    kit.multiply(kit.remainder(use("big_endian_port"), builder.number(256)), builder.number(256)),
                ),
            ),
        ),
        kit.return_(use("status")),
    )

    # --- pending values: an operation next to raw pointers to the resources it uses, which it borrows ---
    # Each constructor is a lifetime function (lifetimes.call_of): a resource is an input borrow of the function (a
    # buffer mutable, a stream or event shared), so the pending value it returns holds a loan on the caller's binding
    # of it until it is dropped; the record keeps the plain pointers (the loans keep what they point at alive).
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes_sys.atz")))
    underlying = {
        "stream": "type_pointer_stream",
        "buffer": "buffer_raw",
        "event": "event_raw",
        "addresses": "type_pointer_void",
        "loop": "type_pointer_loop",
    }
    borrowed = {
        "stream": "stream_ref",
        "buffer": "buffer_mut",
        "event": "event_ref",
        "addresses": "addresses_ref",
        "text": "buffer_ref",
        "loop": "loop_ref",
    }
    for name, parameters, fields, start in PENDING_FUNCTIONS:
        prefix = "pending_" + name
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
            entry("operation", use("type_pointer_operation"))
        ]
        top.append(builder.let(prefix + "_under", builder.call(kit.llvm("record"), builder.record(*record_fields))))
        top.append(
            builder.let(
                prefix + "_destructor",
                builder.call(
                    builder.field(use("destructor"), "type"),
                    builder.record(
                        entry("under", use(prefix + "_under")),
                        entry(
                            "destroy",
                            builder.stage(
                                call("executor_core_operation_release", builder.field(use("self"), "operation"))
                            ),
                        ),
                    ),
                ),
            )
        )
        top.append(builder.let(prefix, builder.field(use(prefix + "_destructor"), "type")))
        top.append(builder.let(prefix + "_own", builder.field(use(prefix + "_destructor"), "own")))
        top.append(builder.let(prefix + "_ref", builder.field(use(prefix + "_destructor"), "ref")))
        for suffix, target, return_type in [
            ("ready", "executor_core_operation_done", "type_i1"),
            ("take", "executor_core_operation_take", "type_i64"),
        ]:
            kit.dependency(
                top,
                prefix + "_" + suffix,
                ["borrowed_pending"],
                [prefix + "_ref"],
                return_type,
                kit.return_(call(target, builder.field(use("borrowed_pending"), "operation"))),
            )
        # the body: each borrowed resource as its plain pointer under its parameter's name
        plain = [
            let(parameter_name, raw(use(parameter_name + "_in")))
            for parameter_name, kind in parameters
            if kind in underlying
        ]
        value = builder.record(
            *[entry(field, use(parameter_name)) for field, parameter_name in fields],
            entry("operation", start(kit, use)),
        )
        kit.dependency(
            top,
            "executor_" + name,
            [parameter_name + "_in" if kind in borrowed else parameter_name for parameter_name, kind in parameters],
            [parameter_type(parameter_name, kind) for parameter_name, kind in parameters],
            prefix,
            *plain,
            kit.return_(builder.module_builder.as_(value, kit.lower_use(prefix + "_own"))),
        )
        top.append(
            builder.let(
                name + "_function",
                builder.call(
                    builder.field(use("lifetimes"), "call_of"),
                    builder.record(
                        entry("dependency", use("executor_" + name)),
                        entry(
                            "parameters",
                            builder.tuple(
                                *[use(parameter_type(parameter_name, kind)) for parameter_name, kind in parameters]
                            ),
                        ),
                        entry("return_type", use(prefix)),
                    ),
                ),
            )
        )

    # --- task(co), task_local(co): the checked spawn of a coroutine ---
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())
    coroutine_type = coroutine_record_type(builder)
    # The spawn's body, staged in the host function: module-level names two stages up, the host's locals one. The
    # frame's bytes move from the caller's place into the task's block (never a frame value: the module's doc).
    host_kit = Kit(builder, depth=2)
    frame_pointer_type = host_kit.host("frame_pointer_type")

    def staged_function_pointer(name):
        return builder.call(
            host_kit.lower_field("llvm", "function_to_pointer"),
            builder.record(entry("value", host_kit.host(name)), entry("to", host_kit.lower_use("type_pointer_void"))),
        )

    def loop_argument():
        """The loop of the spawn's `borrowed_loop` argument (a borrow of a loop handle), in the staged body."""
        return target_builder.sys_raw(builder, use("borrowed_loop"), host_kit.lower_field("destructor", "raw_key"))

    def spawn_body(on):
        """The spawn's statements: the frame moved to the heap and the task made on the loop `borrowed_loop` (local to
        the calling thread without `on`: a trap when it is another thread's)."""
        return builder.sequence(
            let(
                "frame_copy",
                target_builder.allocate_or_trap(
                    builder,
                    host_kit.library_call("libc", "malloc", host_kit.size_of(frame_pointer_type)),
                    host_kit.lower_field("llvm", "pointer_to_integer"),
                    host_kit.lower_use("type_isize"),
                    builder.call(host_kit.lower_field("llvm", "trap"), builder.tuple()),
                ),
            ),
            host_kit.library_call(
                "libc",
                "memcpy",
                use("frame_copy"),
                host_kit.cast_to(use("frame"), host_kit.lower_use("type_pointer_void")),
                host_kit.size_of(frame_pointer_type),
            ),
            (
                host_kit.library_call(
                    "core",
                    "executor_core_spawn_at",
                    loop_argument(),
                    use("frame_copy"),
                    staged_function_pointer("resume"),
                    staged_function_pointer("destroy"),
                    host_kit.null(),
                    host_kit.null(),
                    host_kit.null(),
                )
                if on
                else host_kit.library_call(
                    "core",
                    "executor_core_spawn_local",
                    loop_argument(),
                    use("frame_copy"),
                    staged_function_pointer("resume"),
                    staged_function_pointer("destroy"),
                )
            ),
        )

    def argument_field(name):
        return builder.field(builder.use("arg"), name)

    def lowered_llvm(name):
        return builder.lower(builder.field(builder.use("llvm"), name))

    def thread_checks(on):
        """Host statements: every declared parameter type of the coroutine passes the detach walk (nothing in the
        frame refers to a binding of the spawning function: the task outlives it) and, for a spawn onto another loop
        (`on`), the send walk (the frame runs on that loop's thread), errors at the coroutine (values.atz)."""
        return [
            builder.foreach(
                argument_field("parameters"),
                "__parameter_type",
                builder.sequence(
                    *[
                        target_builder.module_must(
                            builder,
                            builder.call(
                                builder.lower(builder.field(builder.use("values"), name + "_check")),
                                builder.record(
                                    entry("xx", target_builder.dynamic_xx(builder)),
                                    entry("loc", argument_field("loc")),
                                    entry("type", builder.use("__parameter_type")),
                                ),
                            ),
                        )
                        for name in (["detach", "send"] if on else ["detach"])
                    ]
                ),
            )
        ]

    parameters = ["borrowed_loop", "frame"]
    parameter_types = [
        builder.lower(builder.use("loop_ref")),
        builder.call(lowered_llvm("host_pointer"), argument_field("frame_type")),
    ]
    for name, on in [("task", True), ("task_local", False)]:
        top.append(builder.let(name + "_definition", builder.define_function(builder.use("definer"), name)))
        top.append(
            builder.function_implementation(
                builder.use(name + "_definition"),
                coroutine_type,
                builder.option_type_some(builder.module_builder.eval_value()),
                # A coroutine that cannot be spawned is the build's compile error (thrown to the module's top level).
                builder.option_type_some(errors_type(builder)),
                builder.stage(
                    builder.sequence(
                        builder.if_only(
                            argument_field("throws"),
                            module_fail(
                                builder, argument_field("loc"), "executor_uv: a spawned coroutine must not throw"
                            ),
                        ),
                        builder.if_only(
                            argument_field("returns"),
                            module_fail(
                                builder,
                                argument_field("loc"),
                                "executor_uv: a spawned coroutine must not return a value",
                            ),
                        ),
                        *thread_checks(on),
                        builder.let("resume", argument_field("resume")),
                        builder.let("destroy", argument_field("destroy")),
                        builder.let(
                            "frame_pointer_type",
                            builder.call(lowered_llvm("host_pointer"), argument_field("frame_type")),
                        ),
                        builder.return_(
                            builder.call(
                                lowered_llvm("function_dependency"),
                                builder.record(
                                    entry("name", builder.string("spawn")),
                                    entry(
                                        "parameters",
                                        builder.list_new(
                                            builder.module_builder.types_string(),
                                            *[builder.string(parameter_name) for parameter_name in parameters],
                                        ),
                                    ),
                                    entry(
                                        "type",
                                        builder.call(
                                            lowered_llvm("host_function"),
                                            builder.record(
                                                entry(
                                                    "parameters",
                                                    builder.list_new(
                                                        builder.module_builder.eval_type(), *parameter_types
                                                    ),
                                                ),
                                                entry("return_type", builder.lower(builder.use("type_void"))),
                                            ),
                                        ),
                                    ),
                                    entry("body", builder.stage(spawn_body(on))),
                                ),
                            )
                        ),
                    )
                ),
            )
        )

    # --- channels: channel(T), and spawn_join(co) over one ---
    top.append(builder.let("option", builder.import_local("option", "option_llvm.atz")))
    # the raw drops the per-type owned handles call: a sender's, a pending receive's
    kit.dependency(
        top,
        "executor_sender_drop",
        ["channel"],
        ["type_pointer_void"],
        "type_void",
        call("executor_core_channel_sender_release", kit.cast(use("channel"), "type_pointer_channel")),
    )
    kit.dependency(
        top,
        "executor_receive_drop",
        ["receive"],
        ["type_pointer_void"],
        "type_void",
        call("executor_core_receive_free", kit.cast(use("receive"), "type_pointer_receive")),
    )
    label = "executor_uv: channel"
    channel_public_type = builder.record(
        *[entry(name, builder.module_builder.eval_type()) for name in CHANNEL_TYPES],
        *[entry(name, builder.module_builder.eval_value()) for name in CHANNEL_FUNCTIONS],
    )
    target_builder.function_definition(
        builder,
        top,
        "executor",
        "host_channel",
        builder.record(
            entry("xx", target_builder.xx_type(builder)),
            entry("loc", loc_type(builder)),
            entry("element", builder.module_builder.eval_type()),
        ),
        builder.record(entry("public", channel_public_type), entry("receiver_own", builder.module_builder.eval_type())),
    )
    target_builder.function_fails(builder, "host_channel")
    fail = target_builder.Fail(
        lambda message: target_builder.fail_error(builder, target_builder.loc(builder), message),
        lambda errors: target_builder.fail_errors(builder, errors),
        True,
    )

    def host_module(name):
        """A module binding in the host body."""
        return builder.lower(builder.use(name))

    def staged_module(name):
        """A module binding in a body staged from the host body."""
        return target_builder.lower_times(builder, builder.use(name), 2)

    def staged_library(library, name):
        return target_builder.lower_times(builder, builder.field(builder.use(library), name), 2)

    def staged_host(name):
        """A host local in a body staged from the host body."""
        return builder.lower(builder.use(name))

    def staged_core_call(function, *arguments):
        return builder.call(
            staged_library("core", function), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def staged_cast(value, to):
        return target_builder.convert(builder, staged_library("llvm", "pointer_cast"), value, to)

    def staged_channel_pointer(pointer):
        return staged_cast(pointer, staged_library("core", "type_pointer_channel"))

    def staged_receive_pointer(pointer):
        return staged_cast(pointer, staged_library("core", "type_pointer_receive"))

    def staged_void_pointer(pointer):
        return staged_cast(pointer, staged_module("type_pointer_void"))

    def staged_raw(reference):
        return target_builder.sys_raw(builder, reference, staged_library("destructor", "raw_key"))

    def staged_null_element_pointer():
        return target_builder.convert(
            builder,
            staged_library("llvm", "integer_to_pointer"),
            builder.module_builder.as_(builder.number(0), staged_module("type_isize")),
            staged_host("type_pointer_element"),
        )

    def staged_is_null(pointer):
        return builder.equal(
            target_builder.convert(
                builder, staged_library("llvm", "pointer_to_integer"), pointer, staged_module("type_isize")
            ),
            builder.number(0),
        )

    def staged_element_place(node):
        """The element's place in the channel node `node`."""
        return target_builder.pointer_at(
            builder,
            staged_cast(
                staged_core_call("executor_core_channel_node_element", node), staged_host("type_pointer_element")
            ),
            builder.number(0),
        )

    def staged_element_take(node):
        return builder.call(staged_library("values", "element_take"), staged_element_place(node))

    def dependency(suffix, parameters, parameter_types, return_type, body_):
        return target_builder.function_dependency(
            builder,
            builder.lower(builder.field(builder.use("llvm"), "host_function_dependency")),
            builder.concatenate(builder.use("channel_name"), builder.string(suffix)),
            parameters,
            target_builder.function_type_of(builder, host_module("llvm"), parameter_types, return_type),
            body_,
        )

    def macro_type(bind, macro_function, macro_argument):
        """Host statements (in the failing body): `bind` the type the const function `macro_function` yields for
        `macro_argument`."""
        return [
            builder.let(
                bind + "_code_value",
                target_builder.must_ok(builder, target_builder.macro_result(builder, macro_function, macro_argument)),
            ),
            *target_builder.const_type_argument(builder, label, builder.use(bind + "_code_value"), bind, fail),
        ]

    def macro_types(bind, macro_function, macro_argument, fields, values=()):
        """Host statements: `bind_<field>` each type field and value field of the record `macro_function` yields."""
        return [
            builder.let(
                bind + "_code_value",
                target_builder.must_ok(builder, target_builder.macro_result(builder, macro_function, macro_argument)),
            ),
            *target_builder.macro_fields(builder, label, bind, fields, values, fail=fail),
        ]

    def macro_record(bind, fields):
        return macro_type(bind, builder.field(builder.use("llvm"), "record"), builder.record(*fields))

    def owned_thread(bind, under, destroy, send):
        """Host statements: `bind_type`, `bind_ref`, `bind_own` of the owned type over the host local `under`, declared
        to move to other threads when `send` (destructor_sys's `host_type_thread`: a host call, so `destroy` is staged
        one below this body), else of one thread like the executor's other operations."""
        return [
            builder.let(
                bind + "_destructor",
                builder.call(
                    builder.lower(builder.field(builder.use("destructor"), "host_type_thread")),
                    builder.record(
                        entry("under", builder.use(under)),
                        entry("destroy", destroy),
                        entry("send", builder.boolean(send)),
                        entry("sync", builder.boolean(False)),
                    ),
                ),
            ),
            *[
                builder.let(bind + "_" + part, builder.field(builder.use(bind + "_destructor"), part))
                for part in ["type", "ref", "own"]
            ],
        ]

    # receiver_drop(channel): the receiver's drop: no more sends, the elements left dropped, the channel's count
    # released
    receiver_drop_body = builder.sequence(
        staged_core_call("executor_core_channel_receiver_close", staged_channel_pointer(builder.use("channel"))),
        builder.module_builder.labeled(
            "drain",
            builder.module_builder.loop(
                builder.sequence(
                    builder.let(
                        "node",
                        staged_core_call("executor_core_channel_pop", staged_channel_pointer(builder.use("channel"))),
                    ),
                    builder.if_only(staged_is_null(builder.use("node")), builder.module_builder.return_label("drain")),
                    builder.let("__element", staged_element_take(builder.use("node"))),
                    staged_core_call("executor_core_channel_node_free", builder.use("node")),
                )
            ),
        ),
        staged_core_call("executor_core_channel_release", staged_channel_pointer(builder.use("channel"))),
    )

    def handle_of(channel, own, field):
        """A handle record (`{channel, <field>: null}`) adopted as `own`."""
        return builder.module_builder.as_(
            builder.record(entry("channel", channel), entry(field, staged_null_element_pointer())), staged_host(own)
        )

    # receive_take(pending): the first element (moved out of the receive's buffer, where the core copied it) as
    # `some`, or `none` when the channel is closed and empty
    take_body = builder.sequence(
        builder.let(
            "buffer",
            staged_core_call(
                "executor_core_receive_take",
                staged_receive_pointer(builder.field(staged_raw(builder.use("borrowed_pending")), "receive")),
            ),
        ),
        builder.return_(
            builder.if_else(
                staged_is_null(builder.use("buffer")),
                builder.call(staged_host("received_none"), builder.tuple()),
                builder.call(
                    staged_host("received_some"),
                    builder.call(
                        staged_library("values", "element_take"),
                        target_builder.pointer_at(
                            builder,
                            staged_cast(builder.use("buffer"), staged_host("type_pointer_element")),
                            builder.number(0),
                        ),
                    ),
                ),
            )
        ),
    )

    target_builder.function_implementation(
        builder,
        top,
        "host_channel",
        target_builder.body(
            builder,
            builder.let("element", builder.field(builder.use("arg"), "element")),
            # the element outlives the sending function and runs on the receiving thread
            *[
                target_builder.must_ok(
                    builder,
                    builder.call(
                        builder.lower(builder.field(builder.use("values"), name + "_check")),
                        builder.record(
                            entry("xx", target_builder.xx(builder)),
                            entry("loc", target_builder.loc(builder)),
                            entry("type", builder.use("element")),
                        ),
                    ),
                )
                for name in ["detach", "send"]
            ],
            *vec.size_of(builder, label, builder.use("element"), "element_size", fail),
            builder.let(
                "type_pointer_element",
                builder.call(builder.lower(builder.field(builder.use("llvm"), "host_pointer")), builder.use("element")),
            ),
            builder.let(
                "channel_name",
                builder.concatenate(
                    builder.string("channel_"),
                    target_builder.identifier_of(
                        builder, target_builder.type_description(builder, builder.use("element"))
                    ),
                ),
            ),
            # the handles: a record of the channel pointer and a null pointer to the element type, which tells the
            # channels of one element type from another's and the sender from the receiver (never read)
            *macro_record(
                "sender_under",
                [
                    entry("channel", staged_module("type_pointer_void")),
                    entry("sender", staged_host("type_pointer_element")),
                ],
            ),
            *macro_record(
                "receiver_under",
                [
                    entry("channel", staged_module("type_pointer_void")),
                    entry("receiver", staged_host("type_pointer_element")),
                ],
            ),
            *macro_record(
                "pending_under",
                [
                    entry("receive", staged_module("type_pointer_void")),
                    entry("loop", staged_module("type_pointer_void")),
                    entry("receiver", staged_host("type_pointer_element")),
                ],
            ),
            *macro_types(
                "received",
                builder.field(builder.use("option"), "type"),
                staged_host("element"),
                ["type"],
                ["some", "none"],
            ),
            builder.let(
                "receiver_drop",
                dependency(
                    "_receiver_drop",
                    ["channel"],
                    [host_module("type_pointer_void")],
                    host_module("type_void"),
                    builder.stage(receiver_drop_body),
                ),
            ),
            # the owned handles: they move to other threads (nothing of a thread's own in them) but are not shared
            *owned_thread(
                "sender",
                "sender_under",
                builder.stage(
                    builder.call(staged_module("executor_sender_drop"), builder.field(builder.use("self"), "channel"))
                ),
                True,
            ),
            *owned_thread(
                "receiver",
                "receiver_under",
                builder.stage(
                    builder.call(staged_host("receiver_drop"), builder.field(builder.use("self"), "channel"))
                ),
                True,
            ),
            # (the pending receive names the task waiting: of one thread)
            *owned_thread(
                "pending",
                "pending_under",
                builder.stage(
                    builder.call(staged_module("executor_receive_drop"), builder.field(builder.use("self"), "receive"))
                ),
                False,
            ),
            builder.let(
                "new_dependency",
                dependency(
                    "_new",
                    [],
                    [],
                    builder.use("receiver_type"),
                    builder.stage(
                        builder.sequence(
                            builder.let(
                                "channel",
                                staged_core_call(
                                    "executor_core_channel_new",
                                    builder.module_builder.as_(
                                        staged_host("element_size"), staged_module("type_usize")
                                    ),
                                ),
                            ),
                            builder.return_(
                                handle_of(staged_void_pointer(builder.use("channel")), "receiver_own", "receiver")
                            ),
                        )
                    ),
                ),
            ),
            *[
                builder.let(
                    name + "_dependency",
                    dependency(
                        "_" + name,
                        ["borrowed_handle"],
                        [builder.use(from_ref)],
                        builder.use("sender_type"),
                        builder.stage(
                            builder.sequence(
                                builder.let(
                                    "channel", builder.field(staged_raw(builder.use("borrowed_handle")), "channel")
                                ),
                                staged_core_call(
                                    "executor_core_channel_sender_add", staged_channel_pointer(builder.use("channel"))
                                ),
                                builder.return_(handle_of(builder.use("channel"), "sender_own", "sender")),
                            )
                        ),
                    ),
                )
                for name, from_ref in [("sender_of", "receiver_ref"), ("sender_clone", "sender_ref")]
            ],
            builder.let(
                "send_dependency",
                dependency(
                    "_send",
                    ["borrowed_sender", "value"],
                    [builder.use("sender_ref"), builder.use("element")],
                    host_module("type_i32"),
                    builder.stage(
                        builder.sequence(
                            builder.let(
                                "channel",
                                staged_channel_pointer(
                                    builder.field(staged_raw(builder.use("borrowed_sender")), "channel")
                                ),
                            ),
                            builder.let(
                                "node", staged_core_call("executor_core_channel_node_new", builder.use("channel"))
                            ),
                            builder.call(
                                staged_library("values", "element_put"),
                                builder.tuple(staged_element_place(builder.use("node")), builder.use("value")),
                            ),
                            builder.let(
                                "status",
                                staged_core_call(
                                    "executor_core_channel_push", builder.use("channel"), builder.use("node")
                                ),
                            ),
                            # refused (no receiver): the element is back with the caller's side, dropped here
                            builder.if_only(
                                builder.not_(builder.equal(builder.use("status"), builder.number(0))),
                                builder.sequence(
                                    builder.let("__element", staged_element_take(builder.use("node"))),
                                    staged_core_call("executor_core_channel_node_free", builder.use("node")),
                                ),
                            ),
                            builder.return_(builder.use("status")),
                        )
                    ),
                ),
            ),
            # receive(loop, receiver): a lifetime function over shared borrows of the task's loop handle and the
            # receiver yielding the owned pending receive, which holds loans on both
            *macro_type(
                "receive_input_loop",
                builder.field(builder.use("lifetimes"), "input"),
                builder.record(entry("level", builder.number(0)), entry("type", staged_module("loop_ref"))),
            ),
            *macro_type(
                "receive_input_receiver",
                builder.field(builder.use("lifetimes"), "input"),
                builder.record(entry("level", builder.number(1)), entry("type", staged_host("receiver_ref"))),
            ),
            builder.let(
                "receive_dependency",
                dependency(
                    "_receive",
                    ["borrowed_loop", "borrowed_receiver"],
                    [builder.use("receive_input_loop"), builder.use("receive_input_receiver")],
                    builder.use("pending_type"),
                    builder.stage(
                        builder.sequence(
                            builder.let(
                                "receive",
                                staged_core_call(
                                    "executor_core_receive_new",
                                    staged_channel_pointer(
                                        builder.field(staged_raw(builder.use("borrowed_receiver")), "channel")
                                    ),
                                ),
                            ),
                            builder.return_(
                                builder.module_builder.as_(
                                    builder.record(
                                        entry("receive", staged_void_pointer(builder.use("receive"))),
                                        entry("loop", staged_void_pointer(staged_raw(builder.use("borrowed_loop")))),
                                        entry("receiver", staged_null_element_pointer()),
                                    ),
                                    staged_host("pending_own"),
                                )
                            ),
                        )
                    ),
                ),
            ),
            builder.let(
                "receive_function",
                target_builder.code_value_value(
                    builder,
                    target_builder.must_ok(
                        builder,
                        target_builder.macro_result(
                            builder,
                            builder.field(builder.use("lifetimes"), "call_of"),
                            builder.record(
                                entry("dependency", staged_host("receive_dependency")),
                                entry(
                                    "parameters",
                                    builder.tuple(
                                        staged_host("receive_input_loop"), staged_host("receive_input_receiver")
                                    ),
                                ),
                                entry("return_type", staged_host("pending_type")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "receive_ready_dependency",
                dependency(
                    "_receive_ready",
                    ["borrowed_pending"],
                    [builder.use("pending_ref")],
                    host_module("type_i1"),
                    builder.stage(
                        builder.sequence(
                            builder.let("pending", staged_raw(builder.use("borrowed_pending"))),
                            builder.return_(
                                staged_core_call(
                                    "executor_core_receive_ready",
                                    staged_cast(
                                        builder.field(builder.use("pending"), "loop"),
                                        staged_library("core", "type_pointer_loop"),
                                    ),
                                    staged_receive_pointer(builder.field(builder.use("pending"), "receive")),
                                )
                            ),
                        )
                    ),
                ),
            ),
            builder.let(
                "receive_take_dependency",
                dependency(
                    "_receive_take",
                    ["borrowed_pending"],
                    [builder.use("pending_ref")],
                    builder.use("received_type"),
                    builder.stage(take_body),
                ),
            ),
            builder.return_(
                builder.record(
                    entry(
                        "public",
                        builder.record(
                            entry("sender", builder.use("sender_type")),
                            entry("sender_ref", builder.use("sender_ref")),
                            entry("receiver", builder.use("receiver_type")),
                            entry("receiver_ref", builder.use("receiver_ref")),
                            entry("pending", builder.use("pending_type")),
                            entry("received", builder.use("received_type")),
                            entry("new", builder.use("new_dependency")),
                            entry("sender_of", builder.use("sender_of_dependency")),
                            entry("sender_clone", builder.use("sender_clone_dependency")),
                            entry("send", builder.use("send_dependency")),
                            entry("receive", builder.use("receive_function")),
                            entry("receive_ready", builder.use("receive_ready_dependency")),
                            entry("receive_take", builder.use("receive_take_dependency")),
                        ),
                    ),
                    entry("receiver_own", builder.use("receiver_own")),
                )
            ),
        ),
    )
    target_builder.const_function(
        builder,
        top,
        "channel_definition",
        "executor.channel",
        target_builder.body(
            builder,
            builder.let("argument_value", builder.field(builder.use("arg"), "argument")),
            builder.if_only(
                builder.not_(target_builder.code_value_has_value(builder, builder.use("argument_value"))),
                target_builder.return_method(
                    builder,
                    target_builder.error_code_value(
                        builder, target_builder.loc(builder), label + ": argument has no value"
                    ),
                ),
            ),
            *target_builder.const_type_argument(builder, label, builder.use("argument_value"), "element"),
            builder.let(
                "__channel",
                target_builder.unwrap_or(
                    builder,
                    target_builder.host_call_record(
                        builder,
                        "host_channel",
                        entry("xx", target_builder.xx(builder)),
                        entry("loc", target_builder.loc(builder)),
                        entry("element", builder.use("element")),
                    ),
                    target_builder.fail_return(builder),
                ),
            ),
            target_builder.const_result(
                builder,
                *[
                    (name, builder.field(builder.field(builder.use("__channel"), "public"), name))
                    for name in CHANNEL_TYPES + CHANNEL_FUNCTIONS
                ],
            ),
        ),
        result=(
            "record",
            [(name, "type") for name in CHANNEL_TYPES] + [(name, "wrapper") for name in CHANNEL_FUNCTIONS],
        ),
        argument_spec="type",
    )

    # spawn_join(co): the coroutine returns a value, delivered through a channel of its result type whose receiver the
    # spawn yields (closed without a value when the task is destroyed instead)
    name = "spawn_join"
    top.append(builder.let(name + "_definition", builder.define_function(builder.use("definer"), name)))

    def join_element_place(node):
        return target_builder.pointer_at(
            builder,
            host_kit.cast_to(
                host_kit.library_call("core", "executor_core_channel_node_element", node),
                host_kit.host("type_pointer_element"),
            ),
            builder.number(0),
        )

    join_end_body = builder.sequence(
        let("channel", host_kit.cast_to(use("context"), host_kit.lower_field("core", "type_pointer_channel"))),
        let("node", host_kit.library_call("core", "executor_core_channel_node_new", use("channel"))),
        builder.call(
            host_kit.lower_field("values", "element_put"),
            builder.tuple(
                join_element_place(use("node")),
                builder.call(host_kit.host("result"), host_kit.cast_to(use("frame"), frame_pointer_type)),
            ),
        ),
        let("status", host_kit.library_call("core", "executor_core_channel_push", use("channel"), use("node"))),
        host_kit.if_(
            host_kit.not_equal(use("status"), builder.number(0)),
            let(
                "__element",
                builder.call(host_kit.lower_field("values", "element_take"), join_element_place(use("node"))),
            ),
            host_kit.library_call("core", "executor_core_channel_node_free", use("node")),
        ),
        host_kit.library_call("core", "executor_core_channel_sender_release", use("channel")),
    )
    join_abort_body = builder.sequence(
        host_kit.library_call(
            "core",
            "executor_core_channel_sender_release",
            host_kit.cast_to(use("context"), host_kit.lower_field("core", "type_pointer_channel")),
        )
    )
    spawn_join_body = builder.sequence(
        let(
            "channel",
            host_kit.library_call(
                "core",
                "executor_core_channel_new",
                host_kit.number(
                    builder.call(host_kit.lower_field("values", "size"), host_kit.host("return_type")), "type_usize"
                ),
            ),
        ),
        # the task is the channel's one sender
        host_kit.library_call("core", "executor_core_channel_sender_add", use("channel")),
        let(
            "frame_copy",
            target_builder.allocate_or_trap(
                builder,
                host_kit.library_call("libc", "malloc", host_kit.size_of(frame_pointer_type)),
                host_kit.lower_field("llvm", "pointer_to_integer"),
                host_kit.lower_use("type_isize"),
                builder.call(host_kit.lower_field("llvm", "trap"), builder.tuple()),
            ),
        ),
        host_kit.library_call(
            "libc",
            "memcpy",
            use("frame_copy"),
            host_kit.cast_to(use("frame"), host_kit.lower_use("type_pointer_void")),
            host_kit.size_of(frame_pointer_type),
        ),
        host_kit.library_call(
            "core",
            "executor_core_spawn_at",
            loop_argument(),
            use("frame_copy"),
            staged_function_pointer("resume"),
            staged_function_pointer("destroy"),
            builder.call(
                host_kit.lower_field("llvm", "function_to_pointer"),
                builder.record(
                    entry("value", builder.lower(builder.use("join_end"))),
                    entry("to", host_kit.lower_use("type_pointer_void")),
                ),
            ),
            builder.call(
                host_kit.lower_field("llvm", "function_to_pointer"),
                builder.record(
                    entry("value", builder.lower(builder.use("join_abort"))),
                    entry("to", host_kit.lower_use("type_pointer_void")),
                ),
            ),
            host_kit.cast_to(use("channel"), host_kit.lower_use("type_pointer_void")),
        ),
        builder.return_(
            builder.module_builder.as_(
                builder.record(
                    entry("channel", host_kit.cast_to(use("channel"), host_kit.lower_use("type_pointer_void"))),
                    entry(
                        "receiver",
                        target_builder.convert(
                            builder,
                            host_kit.lower_field("llvm", "integer_to_pointer"),
                            builder.module_builder.as_(builder.number(0), host_kit.lower_use("type_isize")),
                            host_kit.host("type_pointer_element"),
                        ),
                    ),
                ),
                host_kit.host("receiver_own"),
            )
        ),
    )
    top.append(
        builder.function_implementation(
            builder.use(name + "_definition"),
            coroutine_type,
            builder.option_type_some(
                builder.record(
                    entry("spawn", builder.module_builder.eval_value()), entry("channel", channel_public_type)
                )
            ),
            builder.option_type_some(errors_type(builder)),
            builder.stage(
                builder.sequence(
                    builder.if_only(
                        argument_field("throws"),
                        module_fail(builder, argument_field("loc"), "executor_uv: a spawned coroutine must not throw"),
                    ),
                    builder.if_only(
                        builder.not_(argument_field("returns")),
                        module_fail(
                            builder,
                            argument_field("loc"),
                            "executor_uv: spawn_join takes a coroutine returning a value",
                        ),
                    ),
                    *thread_checks(on),
                    builder.let("return_type", argument_field("return_type")),
                    builder.let(
                        "join_channel",
                        target_builder.module_must(
                            builder,
                            target_builder.host_call_record(
                                builder,
                                "host_channel",
                                entry("xx", target_builder.dynamic_xx(builder)),
                                entry("loc", argument_field("loc")),
                                entry("element", builder.use("return_type")),
                            ),
                        ),
                    ),
                    builder.let("receiver_own", builder.field(builder.use("join_channel"), "receiver_own")),
                    builder.let("resume", argument_field("resume")),
                    builder.let("destroy", argument_field("destroy")),
                    builder.let("result", argument_field("result")),
                    builder.let(
                        "frame_pointer_type", builder.call(lowered_llvm("host_pointer"), argument_field("frame_type"))
                    ),
                    builder.let(
                        "type_pointer_element", builder.call(lowered_llvm("host_pointer"), builder.use("return_type"))
                    ),
                    builder.let(
                        "join_end",
                        target_builder.function_dependency(
                            builder,
                            lowered_llvm("host_function_dependency"),
                            builder.string("join_end"),
                            ["frame", "context"],
                            target_builder.function_type_of(
                                builder,
                                host_module("llvm"),
                                [host_module("type_pointer_void"), host_module("type_pointer_void")],
                                host_module("type_void"),
                            ),
                            builder.stage(join_end_body),
                        ),
                    ),
                    builder.let(
                        "join_abort",
                        target_builder.function_dependency(
                            builder,
                            lowered_llvm("host_function_dependency"),
                            builder.string("join_abort"),
                            ["context"],
                            target_builder.function_type_of(
                                builder,
                                host_module("llvm"),
                                [host_module("type_pointer_void")],
                                host_module("type_void"),
                            ),
                            builder.stage(join_abort_body),
                        ),
                    ),
                    builder.return_(
                        builder.record(
                            entry(
                                "spawn",
                                target_builder.function_dependency(
                                    builder,
                                    lowered_llvm("host_function_dependency"),
                                    builder.string("spawn_join"),
                                    parameters,
                                    target_builder.function_type_of(
                                        builder,
                                        host_module("llvm"),
                                        parameter_types,
                                        builder.field(builder.field(builder.use("join_channel"), "public"), "receiver"),
                                    ),
                                    builder.stage(spawn_join_body),
                                ),
                            ),
                            entry("channel", builder.field(builder.use("join_channel"), "public")),
                        )
                    ),
                )
            ),
        )
    )

    top.append(builder.finish(builder.use("definer")))

    fields = [
        entry(name, builder.field(builder.use(name + "_definition"), "func"))
        for name in ["task", "task_local", "spawn_join"]
    ]
    fields.append(entry("channel", builder.field(builder.use("channel_definition"), "func")))
    for name, _, _, _ in PENDING_FUNCTIONS:
        fields += [
            entry(name, use(name + "_function")),
            entry(name + "_ready", use("pending_" + name + "_ready")),
            entry(name + "_take", use("pending_" + name + "_take")),
            entry("pending_" + name, use("pending_" + name)),
        ]
    fields += [entry(name, use(binding)) for name, binding in EXPORTS]
    # every dependency the module made compiles, used here or not (llvm.atz's `dependencies_check`)
    top.append(builder.call(builder.field(builder.use("llvm"), "dependencies_check"), builder.tuple()))
    top.append(builder.return_(builder.record(*fields)))
    return top
