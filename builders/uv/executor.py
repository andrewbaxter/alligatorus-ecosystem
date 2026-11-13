"""executor-uv.atz: a single-threaded executor for llvm coroutines (`llvm.coro_fn`), the typed layer over
libuv-1.52.atz (the sys layer: raw pointers, C callbacks), on libuv's default loop.

Tasks: `task(co)` checks the coroutine `co` (a `coro_fn` result) can run detached, neither throwing nor returning a
value (else a compile error at the coroutine), and yields its `spawn`: a function taking a frame by value
(`co.new(args)`, never resumed) and moving it into a heap task. `run()` resumes ready tasks in FIFO order, each until
it suspends or completes (its frame is then freed), and when none is ready runs one libuv loop iteration (`uv_run`
once: it blocks for I/O, timers and signals, whose callbacks wake tasks); it returns when every task has completed
(0) or when tasks remain but nothing can wake them (the number of those). A task runs to completion.

Waiting: an operation is awaited like a coroutine frame through `llvm.await_fn{resume, result}`: the resume is a
readiness check registering the running task as the one to wake while it is not ready, the result its outcome (an
i64: negative is a libuv error). Operations that refer to nothing the caller holds are owned `op` values (awaited
with `op_ready`/`op_value`; dropping one unawaited releases it, libuv's completion then freeing it):
- `sleep(ms)` (0), `signal(signum)` (the signal, once delivered), `event_wait(event)` (0, once the event is set);
- `write(stream, data, len)`, `write_buf(stream, buf, at, len)` (the bytes are copied, so the source is free at
  once; closing the stream completes a pending write with `uv.e_canceled`), `shutdown(stream)` (the write side, once
  the pending writes are out), `stdout_write(data, len)` and `stdout_buf(buf, at, len)` (writes to the executor's
  stdout stream, a pipe over fd 1 opened on first use and shared by every task);
- `fs_open(path, flags, mode)` (the descriptor: `fd as own_file` owns it).
Operations on a resource the caller owns yield the raw operation (`op_raw`), which the caller holds in a pending value
next to level references to the resources (lifetimes.atz; uv/tasks.py builds them), so the checker refuses dropping
a resource while the operation on it is pending; `raw_ready`/`raw_take` await it, `raw_release` is the pending
value's drop: `read(stream, buf, at, len)` (into `buf` from `at`: the byte count, `uv.e_eof` at the end),
`accept(listener, client)` (a connection of the listening `listener` accepted into the fresh `client`: 0, or the
error), `fs_fstat(file)` (the size of a regular file, `uv.e_isdir` for anything else, or the error), `fs_read(file,
buf, at, len, offset)` (the bytes read, 0 at the end), `fs_write(file, data, len, offset)` (copied).
Owned values (destructor.atz): `stream` (`tcp_new()`, `pipe_new()`; set up by `tcp_listen(stream, host, port,
backlog)` and `pipe_open(stream, fd)`, each a libuv status; dropping one closes it, its memory freed once libuv has
closed the handle), `file` (dropping one closes the descriptor) and `buf` (`buf_new(len)`, heap bytes; dropping
one frees it); operations take them as borrows (`stream_ref`, `file_ref`, `buf_ref`). An `event` (`ptr(event)`:
shared by the tasks that set and wait on it, so not owned; `event_new()`, `event_free(event)`) is an auto-reset
flag: `event_set(event)` completes the pending `event_wait` or, with none, the next one. One task at a time awaits
one stream's read, one listener's accept and one event's wait.
"""

from ..llvm.kit import Kit
from ..eco_mb import p
from ..memory import destructor
from ..target_mb import module_fail, errs_t, loc_t

FILE = "executor-uv.atz"

_TASK = [("resume", "t_pv"), ("frame", "t_pv"), ("next", "t_pv"), ("queued", "t_i32")]
_STATE = [("head", "t_pv"), ("tail", "t_pv"), ("current", "t_pv"), ("live", "t_i32"), ("stdout", "t_pv")]
_OP = [
    ("task", "t_pv"),
    ("req", "t_pv"),
    ("aux", "t_pv"),
    ("data", "t_pv"),
    ("target", "t_pv"),
    ("done", "t_i32"),
    ("abandoned", "t_i32"),
    ("result", "t_i64"),
]
_STREAM = [
    ("handle", "t_pv"),
    ("rop", "t_pv"),
    ("rbuf", "t_pu8"),
    ("rlen", "t_u64"),
    ("aop", "t_pv"),
    ("conns", "t_i32"),
    ("lstatus", "t_i32"),
]
_EVENT = [("flag", "t_i32"), ("op", "t_pv")]

# (export, module-level binding): what the module yields besides `task`.
EXPORTS = [
    ("run", "ex_run"),
    ("op_ready", "ex_op_ready"),
    ("op_value", "ex_op_value"),
    ("raw_ready", "ex_op_done"),
    ("raw_take", "ex_op_take"),
    ("raw_release", "ex_op_release"),
    ("sleep", "ex_sleep"),
    ("signal", "ex_signal"),
    ("event_new", "ex_event_new"),
    ("event_free", "ex_event_free"),
    ("event_set", "ex_event_set"),
    ("event_wait", "ex_event_wait"),
    ("tcp_new", "ex_tcp_new"),
    ("tcp_listen", "ex_tcp_listen"),
    ("pipe_new", "ex_pipe_new"),
    ("pipe_open", "ex_pipe_open"),
    ("buf_new", "ex_buf_new"),
    ("read", "ex_read"),
    ("write", "ex_write"),
    ("write_buf", "ex_write_buf"),
    ("stdout_buf", "ex_stdout_buf"),
    ("shutdown", "ex_shutdown"),
    ("accept", "ex_accept"),
    ("stdout_write", "ex_stdout_write"),
    ("fs_open", "ex_fs_open"),
    ("fs_fstat", "ex_fs_fstat"),
    ("fs_read", "ex_fs_read"),
    ("fs_write", "ex_fs_write"),
    ("op", "op_t"),
    ("op_ref", "op_ref"),
    ("op_raw", "t_p_op"),
    ("stream", "stream_t"),
    ("stream_raw", "t_p_stream"),
    ("stream_ref", "stream_ref"),
    ("own_stream", "own_stream"),
    ("file", "file_t"),
    ("file_ref", "file_ref"),
    ("own_file", "own_file"),
    ("buf", "buf_t"),
    ("buf_ref", "buf_ref"),
    ("event", "t_p_event"),
]


def module(e):
    k = Kit(e)
    top = []
    k.bind(top)
    top.append(e.let("uv", e.import_local("uv", "libuv-1.52.atz")))
    top.append(e.let("c", e.import_local("libc", "libc-2.42.atz")))
    top.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    top.append(e.let("t_uv_buf", e.fld(e.v("uv"), "uv_buf")))
    top.append(e.let("t_p_uv_buf", e.fld(e.v("uv"), "p_uv_buf")))
    top.append(e.let("t_p_sockaddr_in", e.fld(e.v("uv"), "p_sockaddr_in")))
    for name, fields in [("task", _TASK), ("exec", _STATE), ("op", _OP), ("stream", _STREAM), ("event", _EVENT)]:
        top.append(e.let("t_" + name, k.struct_t("uv_exec." + name, fields)))
        top.append(e.let("t_p_" + name, k.ptr_t("t_" + name)))
    top.append(e.let("resume_fn_t", k.fn_t(["t_pv"], "t_i1")))
    k.global_(top, "ex_state", "t_exec")

    v = e.v
    seq = e.seq
    let = e.let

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

    def op(o, name):
        return k.fld(o, name)

    def as_op(ptr):
        return k.cast(ptr, "t_p_op")

    def stream(s, name):
        return k.fld(s, name)

    def as_stream(ptr):
        return k.cast(ptr, "t_p_stream")

    def raw(owned):
        """The under value of a borrow of an owned value."""
        return e.call(e.fld(owned, "raw"), e.tup())

    def sizeof(ptr_ty):
        """The byte size of the pointee of `ptr_ty`: the address one element past a null pointer."""
        return k.numc(k.to_int(k.add(k.null(ptr_ty), e.n(1))), "t_u64")

    def malloc(size):
        return c("malloc", size)

    def free(ptr):
        return c("free", ptr)

    def loop():
        return uv("uv_default_loop", e.tup())

    def i32(n):
        return k.num(n, "t_i32")

    def true():
        return e.mb.as_(e.b(True), k.lo("t_i1"))

    def false():
        return e.mb.as_(e.b(False), k.lo("t_i1"))

    def call(f, *args):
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

    # --- tasks ---
    k.dep(
        top,
        "ex_wake",
        ["t"],
        ["t_pv"],
        "t_void",
        k.if_(k.is_null(v("t")), k.ret()),
        k.if_(k.ne(task(v("t"), "queued"), e.n(0)), k.ret()),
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
        ["frame", "resume"],
        ["t_pv", "t_pv"],
        "t_void",
        let("t", malloc(sizeof("t_p_task"))),
        k.set(task(v("t"), "resume"), v("resume")),
        k.set(task(v("t"), "frame"), v("frame")),
        k.set(task(v("t"), "next"), k.null()),
        k.set(task(v("t"), "queued"), i32(0)),
        incr(state("live"), 1),
        call("ex_wake", v("t")),
    )
    k.dep(
        top,
        "ex_run",
        [],
        [],
        "t_i32",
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
                let("done", e.call(k.fn_of(task(v("t"), "resume"), "resume_fn_t"), task(v("t"), "frame"))),
                k.set(state("current"), k.null()),
                k.if_(
                    v("done"),
                    free(task(v("t"), "frame")),
                    free(v("t")),
                    incr(state("live"), -1),
                ),
            ),
            k.if_(k.eq(state("live"), e.n(0)), k.brk("run")),
            let("active", uv("uv_run", loop(), kon("run_once"))),
            # Nothing pending in libuv and nothing woken: the remaining tasks wait for what never comes.
            k.if_(e.mb.operator_and(k.eq(v("active"), e.n(0)), k.is_null(state("head"))), k.brk("run")),
        ),
        k.ret(state("live")),
    )

    # --- operations ---
    k.dep(
        top,
        "ex_op_new",
        ["req_size"],
        ["t_u64"],
        "t_p_op",
        let("o", as_op(malloc(sizeof("t_p_op")))),
        k.set(op(v("o"), "task"), k.null()),
        k.set(op(v("o"), "req"), malloc(v("req_size"))),
        k.set(op(v("o"), "aux"), k.null()),
        k.set(op(v("o"), "data"), k.null()),
        k.set(op(v("o"), "target"), k.null()),
        k.set(op(v("o"), "done"), i32(0)),
        k.set(op(v("o"), "abandoned"), i32(0)),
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
        k.if_(not_null(op(v("o"), "data")), free(op(v("o"), "data"))),
        free(k.cast(v("o"), "t_pv")),
    )
    k.dep(
        top,
        "ex_op_finish",
        ["o", "result"],
        ["t_p_op", "t_i64"],
        "t_void",
        # Released by its owner while pending: nobody waits, the operation goes once libuv is done with it.
        k.if_(k.ne(op(v("o"), "abandoned"), e.n(0)), call("ex_op_free", v("o")), k.ret()),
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
        k.if_(k.ne(op(v("o"), "done"), e.n(0)), k.ret(true())),
        k.set(op(v("o"), "task"), state("current")),
        k.ret(false()),
    )
    k.dep(top, "ex_op_take", ["o"], ["t_p_op"], "t_i64", k.ret(op(v("o"), "result")))
    k.dep(
        top,
        "ex_op_release",
        ["o"],
        ["t_p_op"],
        "t_void",
        k.if_else(k.ne(op(v("o"), "done"), e.n(0)), call("ex_op_free", v("o")), k.set(op(v("o"), "abandoned"), i32(1))),
    )
    owned("op", "t_p_op", call("ex_op_release", v("self")))
    k.dep(top, "ex_op_ready", ["or"], ["op_ref"], "t_i1", k.ret(call("ex_op_done", raw(v("or")))))
    k.dep(top, "ex_op_value", ["or"], ["op_ref"], "t_i64", k.ret(call("ex_op_take", raw(v("or")))))

    def own_op(o):
        return e.mb.as_(o, k.lo("own_op"))

    owned("buf", "t_pu8", free(k.cast(v("self"), "t_pv")))
    k.dep(
        top,
        "ex_buf_new",
        ["len"],
        ["t_u64"],
        "buf_t",
        k.ret(e.mb.as_(k.cast(malloc(v("len")), "t_pu8"), k.lo("own_buf"))),
    )

    def finish(o, result):
        return call("ex_op_finish", o, k.numc(result, "t_i64"))

    def started(status):
        """After a libuv call starting the operation `o`: a failure to start completes it at once."""
        return seq(let("st", status), k.if_(k.lt(v("st"), e.n(0)), finish(v("o"), v("st"))))

    def buf_aux(base, len_):
        """Statements: `o`'s one-element uv_buf array over `base` (a `ptr(u8)`) and `len_`, bound as `b`."""
        return [
            let("b", k.cast(malloc(sizeof("t_p_uv_buf")), "t_p_uv_buf")),
            k.set(op(v("o"), "aux"), k.cast(v("b"), "t_pv")),
            k.set(k.fld(v("b"), "base"), base),
            k.set(k.fld(v("b"), "len"), len_),
        ]

    def copied(data, len_):
        """Statements: a heap copy of `len_` bytes at `data` the operation `o` owns, bound as `copy`."""
        return [
            let("copy", malloc(len_)),
            c("memcpy", v("copy"), k.cast(data, "t_pv"), len_),
            k.set(op(v("o"), "data"), v("copy")),
        ]

    def handle_op(name, params, param_types, kind, start, cb, closed_result):
        """An operation over a one-shot handle of `kind` (`o.req`, its data the operation): `start(h)` starts it,
        `cb` (the handle's callback: its parameters after the handle, their types, its statements) closes it, and
        the operation completes once libuv has closed it, with `closed_result` (over the stored result)."""
        k.dep(
            top,
            name + "_closed",
            ["h"],
            ["t_pv"],
            "t_void",
            let("o", as_op(uv("uv_handle_get_data", v("h")))),
            finish(v("o"), closed_result(op(v("o"), "result"))),
        )
        cb_params, cb_types, cb_body = cb
        k.dep(
            top,
            name + "_cb",
            ["h"] + cb_params,
            ["t_pv"] + cb_types,
            "t_void",
            *cb_body,
            uv("uv_close", v("h"), k.fn_ptr(name + "_closed")),
        )
        k.dep(
            top,
            name,
            params,
            param_types,
            "op_t",
            let("o", call("ex_op_new", uv("uv_handle_size", kon(kind)))),
            let("h", op(v("o"), "req")),
            uv("uv_handle_set_data", v("h"), k.cast(v("o"), "t_pv")),
            *start(v("h")),
            k.ret(own_op(v("o"))),
        )

    handle_op(
        "ex_sleep",
        ["ms"],
        ["t_u64"],
        "handle_timer",
        lambda h: [
            uv("uv_timer_init", loop(), h),
            started(uv("uv_timer_start", h, k.fn_ptr("ex_sleep_cb"), v("ms"), k.num(0, "t_u64"))),
        ],
        ([], [], []),
        lambda stored: k.num(0, "t_i64"),
    )
    handle_op(
        "ex_signal",
        ["signum"],
        ["t_i32"],
        "handle_signal",
        lambda h: [
            uv("uv_signal_init", loop(), h),
            started(uv("uv_signal_start_oneshot", h, k.fn_ptr("ex_signal_cb"), v("signum"))),
        ],
        (
            ["signum"],
            ["t_i32"],
            [k.set(op(as_op(uv("uv_handle_get_data", v("h"))), "result"), k.numc(v("signum"), "t_i64"))],
        ),
        lambda stored: stored,
    )

    # --- events ---
    k.dep(
        top,
        "ex_event_new",
        [],
        [],
        "t_p_event",
        let("ev", k.cast(malloc(sizeof("t_p_event")), "t_p_event")),
        k.set(k.fld(v("ev"), "flag"), i32(0)),
        k.set(k.fld(v("ev"), "op"), k.null()),
        k.ret(v("ev")),
    )
    k.dep(top, "ex_event_free", ["ev"], ["t_p_event"], "t_void", free(k.cast(v("ev"), "t_pv")))
    k.dep(
        top,
        "ex_event_set",
        ["ev"],
        ["t_p_event"],
        "t_void",
        let("o", k.fld(v("ev"), "op")),
        k.if_(k.is_null(v("o")), k.set(k.fld(v("ev"), "flag"), i32(1)), k.ret()),
        k.set(k.fld(v("ev"), "op"), k.null()),
        finish(as_op(v("o")), k.num(0, "t_i64")),
    )
    k.dep(
        top,
        "ex_event_wait",
        ["ev"],
        ["t_p_event"],
        "op_t",
        let("o", call("ex_op_new", k.num(0, "t_u64"))),
        k.if_else(
            k.ne(k.fld(v("ev"), "flag"), e.n(0)),
            seq(k.set(k.fld(v("ev"), "flag"), i32(0)), finish(v("o"), k.num(0, "t_i64"))),
            k.set(k.fld(v("ev"), "op"), k.cast(v("o"), "t_pv")),
        ),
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
    )
    k.dep(
        top,
        "ex_stream_close",
        ["s"],
        ["t_p_stream"],
        "t_void",
        uv("uv_close", stream(v("s"), "handle"), k.fn_ptr("ex_stream_closed")),
    )
    owned("stream", "t_p_stream", call("ex_stream_close", v("self")))
    k.dep(
        top,
        "ex_stream_alloc",
        ["handle_size"],
        ["t_u64"],
        "t_p_stream",
        let("s", as_stream(malloc(sizeof("t_p_stream")))),
        k.set(stream(v("s"), "handle"), malloc(v("handle_size"))),
        k.set(stream(v("s"), "rop"), k.null()),
        k.set(stream(v("s"), "rbuf"), k.null("t_pu8")),
        k.set(stream(v("s"), "rlen"), k.num(0, "t_u64")),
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
        uv("uv_tcp_init", loop(), stream(v("s"), "handle")),
        k.ret(e.mb.as_(v("s"), k.lo("own_stream"))),
    )
    k.dep(
        top,
        "ex_pipe_raw",
        [],
        [],
        "t_p_stream",
        let("s", call("ex_stream_alloc", uv("uv_handle_size", kon("handle_named_pipe")))),
        uv("uv_pipe_init", loop(), stream(v("s"), "handle"), i32(0)),
        k.ret(v("s")),
    )
    k.dep(top, "ex_pipe_new", [], [], "stream_t", k.ret(e.mb.as_(call("ex_pipe_raw"), k.lo("own_stream"))))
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
        ["t_p_stream", "t_pu8", "t_u64"],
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
        ["sr", "data", "len"],
        ["stream_ref", "t_pu8", "t_u64"],
        "op_t",
        k.ret(own_op(call("ex_write_raw", raw(v("sr")), v("data"), v("len")))),
    )
    k.dep(
        top,
        "ex_stdout_write",
        ["data", "len"],
        ["t_pu8", "t_u64"],
        "op_t",
        k.if_(
            k.is_null(state("stdout")),
            let("so", call("ex_pipe_raw")),
            uv("uv_pipe_open", stream(v("so"), "handle"), i32(1)),
            k.set(state("stdout"), k.cast(v("so"), "t_pv")),
        ),
        k.ret(own_op(call("ex_write_raw", as_stream(state("stdout")), v("data"), v("len")))),
    )
    k.dep(
        top,
        "ex_write_buf",
        ["sr", "br", "at", "len"],
        ["stream_ref", "buf_ref", "t_u64", "t_u64"],
        "op_t",
        k.ret(own_op(call("ex_write_raw", raw(v("sr")), k.add(raw(v("br")), v("at")), v("len")))),
    )
    k.dep(
        top,
        "ex_stdout_buf",
        ["br", "at", "len"],
        ["buf_ref", "t_u64", "t_u64"],
        "op_t",
        k.ret(call("ex_stdout_write", k.add(raw(v("br")), v("at")), v("len"))),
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

    # reads
    k.dep(
        top,
        "ex_on_alloc",
        ["h", "suggested", "buf"],
        ["t_pv", "t_u64", "t_p_uv_buf"],
        "t_void",
        let("s", as_stream(uv("uv_handle_get_data", v("h")))),
        k.set(k.fld(v("buf"), "base"), stream(v("s"), "rbuf")),
        k.set(k.fld(v("buf"), "len"), stream(v("s"), "rlen")),
    )
    k.dep(
        top,
        "ex_on_read",
        ["h", "nread", "buf"],
        ["t_pv", "t_i64", "t_p_uv_buf"],
        "t_void",
        # Nothing read (EAGAIN): libuv calls again when there is.
        k.if_(k.eq(v("nread"), e.n(0)), k.ret()),
        let("s", as_stream(uv("uv_handle_get_data", v("h")))),
        uv("uv_read_stop", v("h")),
        let("o", stream(v("s"), "rop")),
        k.set(stream(v("s"), "rop"), k.null()),
        finish(as_op(v("o")), v("nread")),
    )
    k.dep(
        top,
        "ex_read",
        ["sr", "br", "at", "len"],
        ["stream_ref", "buf_ref", "t_u64", "t_u64"],
        "t_p_op",
        let("s", raw(v("sr"))),
        let("o", call("ex_op_new", k.num(0, "t_u64"))),
        k.set(stream(v("s"), "rbuf"), k.add(raw(v("br")), v("at"))),
        k.set(stream(v("s"), "rlen"), v("len")),
        k.set(stream(v("s"), "rop"), k.cast(v("o"), "t_pv")),
        let("st", uv("uv_read_start", stream(v("s"), "handle"), k.fn_ptr("ex_on_alloc"), k.fn_ptr("ex_on_read"))),
        k.if_(
            k.lt(v("st"), e.n(0)),
            k.set(stream(v("s"), "rop"), k.null()),
            finish(v("o"), v("st")),
        ),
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
        k.if_(k.lt(v("status"), e.n(0)), k.set(stream(v("s"), "lstatus"), v("status"))),
        let("o", stream(v("s"), "aop")),
        k.if_(
            k.is_null(v("o")),
            k.if_(k.ge(v("status"), e.n(0)), incr(stream(v("s"), "conns"), 1)),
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
        "ex_tcp_listen",
        ["sr", "host", "port", "backlog"],
        ["stream_ref", "t_pu8", "t_i32", "t_i32"],
        "t_i32",
        let("h", stream(raw(v("sr")), "handle")),
        let("addr", k.cast(malloc(sizeof("t_p_sockaddr_in")), "t_p_sockaddr_in")),
        let("r", uv("uv_ip4_addr", v("host"), v("port"), v("addr"))),
        k.if_(k.eq(v("r"), e.n(0)), k.set(v("r"), uv("uv_tcp_bind", v("h"), v("addr"), k.num(0, "t_u32")))),
        free(k.cast(v("addr"), "t_pv")),
        k.if_(
            k.eq(v("r"), e.n(0)),
            k.set(v("r"), uv("uv_listen", v("h"), v("backlog"), k.fn_ptr("ex_on_connection"))),
        ),
        k.ret(v("r")),
    )
    k.dep(
        top,
        "ex_accept",
        ["lr", "cr"],
        ["stream_ref", "stream_ref"],
        "t_p_op",
        let("s", raw(v("lr"))),
        let("o", call("ex_op_new", k.num(0, "t_u64"))),
        k.set(op(v("o"), "target"), k.cast(raw(v("cr")), "t_pv")),
        k.if_(k.lt(stream(v("s"), "lstatus"), e.n(0)), finish(v("o"), stream(v("s"), "lstatus")), k.ret(v("o"))),
        k.if_(
            k.gt(stream(v("s"), "conns"), e.n(0)),
            incr(stream(v("s"), "conns"), -1),
            call("ex_accept_into", v("s"), v("o")),
            k.ret(v("o")),
        ),
        k.set(stream(v("s"), "aop"), k.cast(v("o"), "t_pv")),
        k.ret(v("o")),
    )

    # --- files ---
    k.dep(
        top,
        "ex_file_close",
        ["fd"],
        ["t_i32"],
        "t_void",
        # Synchronously (no callback): a drop cannot wait.
        let("req", malloc(uv("uv_req_size", kon("req_fs")))),
        uv("uv_fs_close", loop(), v("req"), v("fd"), k.null()),
        uv("uv_fs_req_cleanup", v("req")),
        free(v("req")),
    )
    owned("file", "t_i32", call("ex_file_close", v("self")))
    k.dep(
        top,
        "ex_on_fs",
        ["req"],
        ["t_pv"],
        "t_void",
        let("r", uv("uv_fs_get_result", v("req"))),
        uv("uv_fs_req_cleanup", v("req")),
        finish(as_op(uv("uv_req_get_data", v("req"))), v("r")),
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
        finish(as_op(uv("uv_req_get_data", v("req"))), v("r")),
    )

    def fs_dep(name, params, param_types, start, cb="ex_on_fs", pre=(), owns=False):
        """An fs operation: a request (data: the operation), `pre` statements, then `start(cb)`; an owned `op` when
        `owns` (it refers to nothing the caller holds), else the raw operation a pending value holds."""
        k.dep(
            top,
            name,
            params,
            param_types,
            "op_t" if owns else "t_p_op",
            let("o", call("ex_op_new", uv("uv_req_size", kon("req_fs")))),
            uv("uv_req_set_data", op(v("o"), "req"), k.cast(v("o"), "t_pv")),
            *pre,
            let("st", start(k.fn_ptr(cb))),
            k.if_(
                k.lt(v("st"), e.n(0)),
                uv("uv_fs_req_cleanup", op(v("o"), "req")),
                finish(v("o"), v("st")),
            ),
            k.ret(own_op(v("o")) if owns else v("o")),
        )

    def fd(name):
        return raw(v(name))

    fs_dep(
        "ex_fs_open",
        ["path", "flags", "mode"],
        ["t_pu8", "t_i32", "t_i32"],
        lambda cb: uv("uv_fs_open", loop(), op(v("o"), "req"), v("path"), v("flags"), v("mode"), cb),
        owns=True,
    )
    fs_dep(
        "ex_fs_fstat",
        ["file"],
        ["file_ref"],
        lambda cb: uv("uv_fs_fstat", loop(), op(v("o"), "req"), fd("file"), cb),
        cb="ex_on_fs_stat",
    )
    fs_dep(
        "ex_fs_read",
        ["file", "br", "at", "len", "offset"],
        ["file_ref", "buf_ref", "t_u64", "t_u64", "t_i64"],
        lambda cb: uv("uv_fs_read", loop(), op(v("o"), "req"), fd("file"), v("b"), k.num(1, "t_u32"), v("offset"), cb),
        pre=buf_aux(k.add(raw(v("br")), v("at")), v("len")),
    )
    fs_dep(
        "ex_fs_write",
        ["file", "data", "len", "offset"],
        ["file_ref", "t_pu8", "t_u64", "t_i64"],
        lambda cb: uv("uv_fs_write", loop(), op(v("o"), "req"), fd("file"), v("b"), k.num(1, "t_u32"), v("offset"), cb),
        pre=copied(v("data"), v("len")) + buf_aux(k.cast(v("copy"), "t_pu8"), v("len")),
    )

    # --- task(co): the checked spawn of a coroutine ---
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    top.append(e.let("task_b", e.def_func(e.v("d"), "task")))
    co_t = e.rec(
        p("frame_t", e.mb.eval_type()),
        p("init", e.mb.eval_value()),
        p("resume", e.mb.eval_value()),
        p("destroy", e.mb.eval_value()),
        p("result", e.mb.eval_value()),
        p("await", e.mb.eval_value()),
        p("new", e.mb.eval_value()),
        p("throws", e.mb.types_bool()),
        p("returns", e.mb.types_bool()),
        p("loc", loc_t(e)),
    )
    # The spawn's body, staged in the host function: module-level names two stages up, the host's locals one.
    k2 = Kit(e, depth=2)
    fr_ptr_t = k2.host("fr_ptr_t")
    spawn_body = e.seq(
        let("p", k2.lib("c", "malloc", k2.numc(k2.to_int(k2.add(k2.null_of(fr_ptr_t), e.n(1))), "t_u64"))),
        k2.set(k2.at(k2.cast_to(v("p"), fr_ptr_t)), v("fr")),
        k2.call(
            "ex_spawn",
            v("p"),
            e.call(k2.lof("llvm", "fn_to_ptr"), e.rec(p("value", k2.host("resume")), p("to", k2.lo("t_pv")))),
        ),
    )

    def arg(name):
        return e.fld(e.v("arg"), name)

    def lo_llvm(name):
        return e.lower(e.fld(e.v("llvm"), name))

    top.append(
        e.func_impl(
            e.v("task_b"),
            co_t,
            e.option_type_some(e.mb.eval_value()),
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
                    e.let("resume", arg("resume")),
                    e.let("fr_ptr_t", e.call(lo_llvm("h_ptr"), arg("frame_t"))),
                    e.ret(
                        e.call(
                            lo_llvm("func_dep"),
                            e.rec(
                                p("name", e.s("spawn")),
                                p("params", e.list_new(e.mb.types_string(), e.s("fr"))),
                                p(
                                    "ty",
                                    e.call(
                                        lo_llvm("h_fn"),
                                        e.rec(
                                            p("params", e.list_new(e.mb.eval_type(), arg("frame_t"))),
                                            p("ret", e.lower(e.v("t_void"))),
                                        ),
                                    ),
                                ),
                                p("body", e.stage(spawn_body)),
                            ),
                        )
                    ),
                )
            ),
        )
    )
    top.append(e.finish(e.v("d")))

    fields = [p("task", e.fld(e.v("task_b"), "func"))]
    fields += [p(name, v(binding)) for name, binding in EXPORTS]
    top.append(e.ret(e.rec(*fields)))
    return top
