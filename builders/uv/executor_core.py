"""executor-uv-core.atz: the executor's scheduler, the sys layer under executor-uv.atz (the typed layer): raw pointers,
frames by value, C callbacks, no owned types and no checks (it imports neither destructor.atz nor lifetimes.atz; the
typed layer is the one place the safety checks live, so another safety library could wrap this core). Nothing here is
global: every function takes the group or loop it works on, and a task knows its loop by being given it.

A group (`uv_exec.group`, `ex_group_new(n)`) is `count` loops (`uv_exec.loop`, `ex_loop_at(g, i)`), each a libuv loop
of its own (`uv_loop_init`) with its task lists, its stdout queue and an inbox; loop 0 runs on the thread that made
the group (its thread id is recorded there), loops 1.. each on a thread of their own (`uv_thread_create`, at
`ex_run`), and a task runs on its loop's thread from its spawn to its end (libuv handles belong to their loop's
thread, so nothing of a task migrates). Whether the calling thread is a loop's is its recorded thread id (stored
atomically by the thread running it, 0 while none does) against `uv_thread_self`: what decides between a local and a remote wake or spawn, and what
`ex_loop_check` traps on when a loop is used from another thread (a resource made on it, a task spawned locally). The
group's first use holds the standard descriptors: one the process was started without is /dev/null opened the other
way, so its use fails with EBADF and no descriptor libuv opens takes its number.

Spawning: `ex_spawn_at(loop, frame, resume, destroy, end, abort, ctx)` puts a frame (heap memory the caller
allocated, freed here at the task's end) into a task of `loop`: on that loop's thread the task is adopted at once,
else it is pushed onto the loop's inbox (a mutex-protected list, `uv_async_send` waking the loop), which the owning
thread drains (`ex_on_async`). `ex_spawn_local` is the same for the calling thread's own loop alone (a trap else).
`end(frame, ctx)` runs on the task's thread when its coroutine completes (the typed layer's result delivery),
`abort(ctx)` when the task is destroyed instead (the executor stopping, or a spawn that reached a loop whose run had
ended); either may be null.

Waking: every completion calls `ex_wake(task)`: on the task's own thread it joins the ready list; from another
thread (a channel send) the task is pushed onto its loop's inbox with its `inflight` count raised, and the owning
thread wakes it when it drains. A task that ends with wakes in flight (`inflight` above zero) is marked dead and freed
by the drain that brings the count to zero, so a pointer in an inbox never dangles; a thread may hold a task pointer
only while the task is registered as a waiter under a mutex it holds (a channel's), and raises `inflight` before it
lets go of that mutex.

Running: `ex_run(g)` (on the group's thread) starts the other loops' threads and runs loop 0 on the caller's; each
loop resumes its ready tasks in FIFO order, then runs one libuv iteration (`uv_run` once: blocking for I/O, timers
and signals, whose callbacks wake tasks; the inbox's async handle is unreferenced so an idle loop's `uv_run`
returns). A loop with nothing ready and nothing pending in libuv counts itself waiting (the group's mutex); when
every loop waits and no inbox message is in flight (`pending`), nothing can wake anyone: the group stops. Otherwise
it waits for its inbox (the async handle referenced for that one `uv_run`). `ex_stop(g)` stops the group (every
loop's async sent); each loop then destroys its remaining tasks (their frames' drop glue, `abort` for those with
one), settles (libuv done with what they released) and its thread ends; `ex_run` joins them and yields 0 after a
stop, else the number of tasks that were waiting for what never comes. `ex_run` may be called again.
`ex_teardown(g)` closes every loop, frees the group and shuts libuv down (nothing of any executor may be used after
it); a loop still running, a task still live, a loop handle still held (`ex_loop_hold`/`ex_loop_release`: the typed
layer's handles, counted on the group) or a libuv handle still open is a bug (a trap). The one process-wide state is
the flag that the standard descriptors were held (the first group's making does it, once).

Operations (`uv_exec.op`, each of one loop: `ex_op_new(loop, req_size)`): the readiness protocol the typed layer's
awaits use (`ex_op_done`, `ex_op_take`, `ex_op_finish`, `ex_op_release`, the deadline timers `ex_op_arm`/
`ex_op_disarm`) and the stdout queue (`ex_stdout_raw(loop, data, len)`: blocking writes of fd 1 on the thread pool,
one in flight per loop). `ex_now(loop)` is the loop's time.

Channels (`uv_exec.chan`): a mutex-protected list of nodes (`ex_chan_node_new(ch)`, `ex_chan_node_elem(node)`: the
element's bytes, 16-aligned, `ex_chan_node_free`), one receiver and counted senders (`ex_chan_new(elem_size)` makes
one held by its receiver alone; with no sender alive it reads as closed). `ex_chan_push(ch, node)` appends (0;
`uv.e_canceled` without a receiver: the node is still the caller's) and wakes the waiting receiver task;
`ex_chan_pop(ch)` takes the first node or null. A receive is `uv_exec.recv`: `ex_recv_new(ch)`, `ex_recv_ready(loop,
r)` (a node waits or every sender is gone, else the loop's current task is registered as the waiter),
`ex_recv_take(r)` (the first node's element bytes copied into the receive's own buffer, which is yielded, the node
freed; null: closed and empty), `ex_recv_free(r)` (the waiter unregistered, the buffer freed). `ex_chan_sender_add`,
`ex_chan_sender_release` (the last one wakes the receiver, which then sees the channel closed),
`ex_chan_receiver_close` (later pushes fail) and `ex_chan_release` (the memory, counted per handle) manage the ends.
"""

from ..llvm.kit import Kit, library
from ..eco_mb import p

FILE = "executor-uv-core.atz"
# fcntl's F_GETFD and open's flags (Linux)
F_GETFD = 1
O_RDONLY = 0
O_WRONLY = 1
# a channel node's header (the next pointer, padded): the element follows at the widest alignment
NODE_HEADER = 16

TASK = [
    ("resume", "t_pv"),
    ("destroy", "t_pv"),
    ("frame", "t_pv"),
    ("next", "t_pv"),
    ("inbox_next", "t_pv"),
    ("all_next", "t_pv"),
    ("all_prev", "t_pv"),
    ("loop", "t_pv"),
    ("end", "t_pv"),
    ("abort", "t_pv"),
    ("ctx", "t_pv"),
    ("queued", "t_i32"),
    ("inflight", "t_i32"),
    ("dead", "t_i32"),
]
LOOP = [
    ("head", "t_pv"),
    ("tail", "t_pv"),
    ("all", "t_pv"),
    ("current", "t_pv"),
    ("out_head", "t_pv"),
    ("out_tail", "t_pv"),
    ("out_cur", "t_pv"),
    ("out_cb", "t_pv"),
    ("uv", "t_pv"),
    ("inbox_mutex", "t_pv"),
    ("inbox_head", "t_pv"),
    ("inbox_tail", "t_pv"),
    ("async", "t_pv"),
    ("thread", "t_pv"),
    ("group", "t_pv"),
    ("tid", "t_usize"),
    ("index", "t_i32"),
    ("running", "t_i32"),
    ("live", "t_i32"),
    ("stopping", "t_i32"),
    ("detached", "t_i32"),
    ("stuck", "t_i32"),
]
GROUP = [
    ("loops", "t_pv"),
    ("mutex", "t_pv"),
    ("count", "t_i32"),
    ("waiting", "t_i32"),
    ("pending", "t_i32"),
    ("stopping", "t_i32"),
    ("stop_requested", "t_i32"),
    ("running", "t_i32"),
    ("handles", "t_i32"),
]
OP = [
    ("task", "t_pv"),
    ("loop", "t_pv"),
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
CHAN = [
    ("mutex", "t_pv"),
    ("head", "t_pv"),
    ("tail", "t_pv"),
    ("waiter", "t_pv"),
    ("elem_size", "t_usize"),
    ("senders", "t_i32"),
    ("refs", "t_i32"),
    ("receiver", "t_i32"),
]
RECV = [("chan", "t_pv"), ("task", "t_pv"), ("buf", "t_pv")]
STRUCTS = [("task", TASK), ("loop", LOOP), ("group", GROUP), ("op", OP), ("chan", CHAN), ("recv", RECV)]

# What the module exports: the struct types and their pointers, the function types the typed layer casts callbacks
# to, and the dependencies.
TYPE_EXPORTS = [f"t_{n}" for n, _ in STRUCTS] + [f"t_p_{n}" for n, _ in STRUCTS]
TYPE_EXPORTS += ["resume_fn_t", "destroy_fn_t", "cancel_fn_t", "ddrop_fn_t", "end_fn_t", "abort_fn_t"]
FN_EXPORTS = [
    "ex_loop_check",
    "ex_loop_uv",
    "ex_now",
    "ex_group_new",
    "ex_loop_at",
    "ex_loop_hold",
    "ex_loop_release",
    "ex_wake",
    "ex_spawn_at",
    "ex_spawn_local",
    "ex_stop",
    "ex_run",
    "ex_teardown",
    "ex_op_new",
    "ex_op_free",
    "ex_op_finish",
    "ex_op_done",
    "ex_op_take",
    "ex_op_arm",
    "ex_op_disarm",
    "ex_op_release",
    "ex_stdout_raw",
    "ex_chan_new",
    "ex_chan_node_new",
    "ex_chan_node_elem",
    "ex_chan_node_free",
    "ex_chan_push",
    "ex_chan_pop",
    "ex_chan_sender_add",
    "ex_chan_sender_release",
    "ex_chan_receiver_close",
    "ex_chan_release",
    "ex_recv_new",
    "ex_recv_ready",
    "ex_recv_take",
    "ex_recv_free",
]


def module(e):
    k = Kit(e)
    top = []
    k.bind(top)
    top.append(e.let("uv", e.import_local("uv", "libuv-1.52.atz")))
    top.append(e.let("c", e.import_local("libc", "libc-hosted.atz")))
    top.append(e.let("c_linux", e.import_local("libc_linux", "libc-linux.atz")))
    top.append(e.let("t_uv_buf", e.fld(e.v("uv"), "uv_buf")))
    top.append(e.let("t_p_uv_buf", e.fld(e.v("uv"), "p_uv_buf")))
    top.append(e.let("t_pi32", k.ptr_t("t_i32")))
    top.append(e.let("t_pusize", k.ptr_t("t_usize")))
    for name, fields in STRUCTS:
        top.append(e.let("t_" + name, k.struct_t("uv_exec." + name, fields)))
        top.append(e.let("t_p_" + name, k.ptr_t("t_" + name)))
    top.append(e.let("resume_fn_t", k.fn_t(["t_pv"], "t_i1")))
    top.append(e.let("destroy_fn_t", k.fn_t(["t_pv"], "t_void")))
    top.append(e.let("cancel_fn_t", k.fn_t(["t_p_op"], "t_void")))
    top.append(e.let("ddrop_fn_t", k.fn_t(["t_pv"], "t_void")))
    top.append(e.let("end_fn_t", k.fn_t(["t_pv", "t_pv"], "t_void")))
    top.append(e.let("abort_fn_t", k.fn_t(["t_pv"], "t_void")))
    # whether the standard descriptors were held (the first group's making does it, once per process)
    k.global_(top, "ex_stdio_held", "t_i32")
    # the atomic counters: a task's wakes in flight, a group's inbox messages in flight, a channel's senders and
    # handles (each read on one thread and changed on others)
    k.atomic(top, "at_add", "rmw", ["t_pi32", "t_i32"], "t_i32", op="add")
    k.atomic(top, "at_sub", "rmw", ["t_pi32", "t_i32"], "t_i32", op="sub")
    k.atomic(top, "at_load", "load", ["t_pi32"], "t_i32", ordering="acquire")
    k.atomic(top, "at_store", "store", ["t_pi32", "t_i32"], "t_void", ordering="release")
    # a loop's thread id: stored by the thread that runs the loop, read by any thread deciding whether it is that one
    k.atomic(top, "at_load_tid", "load", ["t_pusize"], "t_usize", ordering="acquire")
    k.atomic(top, "at_store_tid", "store", ["t_pusize", "t_usize"], "t_void", ordering="release")
    k.text(top, "s_dev_null", "/dev/null")

    v = e.v
    let = e.let
    seq = e.seq

    def uv(name, *args):
        return k.lib("uv", name, *args)

    def c(name, *args):
        return k.lib("c", name, *args)

    def kon(name):
        return k.lof("uv", name)

    def call(f, *args):
        return k.call(f, *args) if args else k.call(f, e.tup())

    def i32(n):
        return k.num(n, "t_i32")

    def true():
        return e.mb.as_(e.b(True), k.lo("t_i1"))

    def false():
        return e.mb.as_(e.b(False), k.lo("t_i1"))

    def trap():
        return e.call(k.lof("llvm", "trap"), e.tup())

    def checked(status):
        """A libuv status with nowhere to go: a failure (a handle on a live loop that does not initialize, a thread
        that does not start) is a bug, so it traps."""
        return k.if_(k.lt(status, e.n(0)), trap())

    def malloc(size):
        return e.mb.labeled(
            "alloc",
            seq(let("__p", c("malloc", size)), k.if_(k.is_null(v("__p")), trap()), e.mb.return_to("alloc", v("__p"))),
        )

    def free(ptr):
        return c("free", ptr)

    def sizeof(ptr_ty):
        return k.sizeof(k.lo(ptr_ty))

    def incr(place, by):
        return k.set(place, k.add(place, e.n(by)))

    def not_null(ptr):
        return e.not_(k.is_null(ptr))

    def addr(place, ptr_ty="t_pi32"):
        """The address of the field place `place` (an atomic operand), as the pointer type binding `ptr_ty`."""
        return k.cast_to(
            e.call(k.lof("llvm", "addr_of"), e.rec(p("value", place), p("to", k.lo("t_pv")))), k.lo(ptr_ty)
        )

    def at_add(place, n):
        return call("at_add", addr(place), i32(n))

    def at_sub(place, n):
        return call("at_sub", addr(place), i32(n))

    def at_load(place):
        return call("at_load", addr(place))

    def at_store(place, n):
        return call("at_store", addr(place), i32(n))

    def tid_load(l):
        return call("at_load_tid", addr(lp(l, "tid"), "t_pusize"))

    def tid_store(l, value):
        return call("at_store_tid", addr(lp(l, "tid"), "t_pusize"), value)

    def task(t, name):
        return k.fld(k.cast(t, "t_p_task"), name)

    def lp(l, name):
        return k.fld(k.cast(l, "t_p_loop"), name)

    def grp(g, name):
        return k.fld(k.cast(g, "t_p_group"), name)

    def chan(ch, name):
        return k.fld(k.cast(ch, "t_p_chan"), name)

    op = k.fld

    def as_op(ptr):
        return k.cast(ptr, "t_p_op")

    def lock(m):
        return uv("uv_mutex_lock", m)

    def unlock(m):
        return uv("uv_mutex_unlock", m)

    def here(l):
        """Whether the calling thread is the loop `l`'s: its recorded thread id (0 while no thread runs it: a loop
        of a thread not yet started, or whose run ended, is nobody's, so it is reached through its inbox)."""
        return k.eq(tid_load(l), uv("uv_thread_self", e.tup()))

    def op_loop(o):
        return k.cast(op(o, "loop"), "t_p_loop")

    # --- tasks: the ready list, the inbox (what another thread hands a loop) ---
    k.dep(
        top,
        "ex_wake_local",
        ["l", "t"],
        ["t_p_loop", "t_pv"],
        "t_void",
        k.if_(k.is_null(v("t")), k.ret()),
        # tasks being destroyed, and dead ones, are not run again
        k.if_(k.ne(lp(v("l"), "stopping"), e.n(0)), k.ret()),
        k.if_(k.ne(task(v("t"), "dead"), e.n(0)), k.ret()),
        k.if_(k.ne(task(v("t"), "queued"), e.n(0)), k.ret()),
        k.set(task(v("t"), "queued"), i32(1)),
        k.set(task(v("t"), "next"), k.null()),
        k.if_else(
            k.is_null(lp(v("l"), "tail")),
            k.set(lp(v("l"), "head"), v("t")),
            k.set(task(lp(v("l"), "tail"), "next"), v("t")),
        ),
        k.set(lp(v("l"), "tail"), v("t")),
    )
    # A message for the loop `l`: a task (fresh, or woken from another thread), counted as pending for the group until
    # the loop drains it.
    k.dep(
        top,
        "ex_inbox_push",
        ["l", "t"],
        ["t_p_loop", "t_pv"],
        "t_void",
        at_add(grp(lp(v("l"), "group"), "pending"), 1),
        lock(lp(v("l"), "inbox_mutex")),
        k.set(task(v("t"), "inbox_next"), k.null()),
        k.if_else(
            k.is_null(lp(v("l"), "inbox_tail")),
            k.set(lp(v("l"), "inbox_head"), v("t")),
            k.set(task(lp(v("l"), "inbox_tail"), "inbox_next"), v("t")),
        ),
        k.set(lp(v("l"), "inbox_tail"), v("t")),
        unlock(lp(v("l"), "inbox_mutex")),
        checked(uv("uv_async_send", lp(v("l"), "async"))),
    )
    k.dep(
        top,
        "ex_adopt",
        ["l", "t"],
        ["t_p_loop", "t_pv"],
        "t_void",
        k.set(task(v("t"), "loop"), k.cast(v("l"), "t_pv")),
        k.set(task(v("t"), "all_prev"), k.null()),
        k.set(task(v("t"), "all_next"), lp(v("l"), "all")),
        k.if_(not_null(lp(v("l"), "all")), k.set(task(lp(v("l"), "all"), "all_prev"), v("t"))),
        k.set(lp(v("l"), "all"), v("t")),
        incr(lp(v("l"), "live"), 1),
        call("ex_wake_local", v("l"), v("t")),
    )
    k.dep(
        top,
        "ex_task_free",
        ["t"],
        ["t_pv"],
        "t_void",
        free(v("t")),
    )
    # A fresh task that arrived once its loop's run ended (spawned after a stop): destroyed unrun, as the tasks left
    # at the end are.
    k.dep(
        top,
        "ex_task_discard",
        ["t"],
        ["t_pv"],
        "t_void",
        e.call(k.fn_of(task(v("t"), "destroy"), "destroy_fn_t"), task(v("t"), "frame")),
        k.if_(
            not_null(task(v("t"), "abort")),
            e.call(k.fn_of(task(v("t"), "abort"), "abort_fn_t"), task(v("t"), "ctx")),
        ),
        free(task(v("t"), "frame")),
        call("ex_task_free", v("t")),
    )
    k.dep(
        top,
        "ex_inbox_drain",
        ["l", "running"],
        ["t_p_loop", "t_i1"],
        "t_void",
        lock(lp(v("l"), "inbox_mutex")),
        let("t", lp(v("l"), "inbox_head")),
        k.set(lp(v("l"), "inbox_head"), k.null()),
        k.set(lp(v("l"), "inbox_tail"), k.null()),
        unlock(lp(v("l"), "inbox_mutex")),
        k.loop(
            "drain",
            k.if_(k.is_null(v("t")), k.brk("drain")),
            let("n", task(v("t"), "inbox_next")),
            k.if_else(
                k.is_null(task(v("t"), "loop")),
                k.if_else(v("running"), call("ex_adopt", v("l"), v("t")), call("ex_task_discard", v("t"))),
                seq(
                    let("was", at_sub(task(v("t"), "inflight"), 1)),
                    k.if_else(
                        k.ne(task(v("t"), "dead"), e.n(0)),
                        k.if_(k.eq(v("was"), e.n(1)), call("ex_task_free", v("t"))),
                        call("ex_wake_local", v("l"), v("t")),
                    ),
                ),
            ),
            at_sub(grp(lp(v("l"), "group"), "pending"), 1),
            k.set(v("t"), v("n")),
        ),
    )
    k.dep(
        top,
        "ex_on_async",
        ["h"],
        ["t_pv"],
        "t_void",
        call("ex_inbox_drain", k.cast(uv("uv_handle_get_data", v("h")), "t_p_loop"), true()),
    )
    # --- the current loop ---
    k.dep(
        top,
        "ex_loop_at",
        ["g", "i"],
        ["t_p_group", "t_i32"],
        "t_p_loop",
        k.if_(k.or_(k.lt(v("i"), e.n(0)), k.ge(v("i"), grp(v("g"), "count"))), trap()),
        k.ret(k.add(k.cast(grp(v("g"), "loops"), "t_p_loop"), v("i"))),
    )
    k.dep(
        top,
        "ex_stdio_hold",
        [],
        [],
        "t_void",
        *[
            k.if_(
                k.lt(k.lib("c_linux", "fcntl", i32(fd), i32(F_GETFD)), e.n(0)),
                k.if_(k.ne(c("open", k.cstr("s_dev_null"), i32(O_WRONLY if fd == 0 else O_RDONLY)), e.n(fd)), trap()),
            )
            for fd in range(3)
        ],
    )
    k.dep(
        top,
        "ex_loop_init",
        ["l", "g", "i"],
        ["t_p_loop", "t_p_group", "t_i32"],
        "t_void",
        *[k.set(lp(v("l"), f), k.null()) for f, t in LOOP if t == "t_pv"],
        *[k.set(lp(v("l"), f), i32(0)) for f, t in LOOP if t == "t_i32"],
        # loop 0 is the group's thread's from the start; the others are their threads' once those run (`ex_thread_main`)
        k.set(lp(v("l"), "tid"), k.num(0, "t_usize")),
        k.if_(k.eq(v("i"), e.n(0)), k.set(lp(v("l"), "tid"), uv("uv_thread_self", e.tup()))),
        k.set(lp(v("l"), "group"), k.cast(v("g"), "t_pv")),
        k.set(lp(v("l"), "index"), v("i")),
        k.set(lp(v("l"), "uv"), malloc(uv("uv_loop_size", e.tup()))),
        checked(uv("uv_loop_init", lp(v("l"), "uv"))),
        k.set(lp(v("l"), "inbox_mutex"), malloc(k.num(kon("mutex_size"), "t_usize"))),
        checked(uv("uv_mutex_init", lp(v("l"), "inbox_mutex"))),
        k.set(lp(v("l"), "async"), malloc(uv("uv_handle_size", kon("handle_async")))),
        checked(uv("uv_async_init", lp(v("l"), "uv"), lp(v("l"), "async"), k.fn_ptr("ex_on_async"))),
        uv("uv_handle_set_data", lp(v("l"), "async"), k.cast(v("l"), "t_pv")),
        # the inbox's wakeup keeps no idle loop alive: `uv_run` returns when nothing else is pending
        uv("uv_unref", lp(v("l"), "async")),
        k.set(lp(v("l"), "thread"), malloc(k.num(kon("thread_size"), "t_usize"))),
    )
    k.dep(
        top,
        "ex_group_new",
        ["n"],
        ["t_i32"],
        "t_p_group",
        k.if_(k.lt(v("n"), e.n(1)), trap()),
        k.if_(
            k.eq(call("at_add", k.cast_to(k.gptr("ex_stdio_held"), k.lo("t_pi32")), i32(1)), e.n(0)),
            call("ex_stdio_hold"),
        ),
        let("g", k.cast(malloc(sizeof("t_p_group")), "t_p_group")),
        k.set(grp(v("g"), "count"), v("n")),
        *[
            k.set(grp(v("g"), f), i32(0))
            for f in ["waiting", "pending", "stopping", "stop_requested", "running", "handles"]
        ],
        k.set(grp(v("g"), "mutex"), malloc(k.num(kon("mutex_size"), "t_usize"))),
        checked(uv("uv_mutex_init", grp(v("g"), "mutex"))),
        k.set(grp(v("g"), "loops"), malloc(k.mul(sizeof("t_p_loop"), k.numc(v("n"), "t_usize")))),
        k.for_("i", 0, v("n"), "loops", call("ex_loop_init", call("ex_loop_at", v("g"), v("i")), v("g"), v("i"))),
        k.ret(v("g")),
    )
    # A loop used from a thread that is not its own: a bug.
    k.dep(top, "ex_loop_check", ["l"], ["t_p_loop"], "t_void", k.if_(e.not_(here(v("l"))), trap()))
    k.dep(top, "ex_loop_uv", ["l"], ["t_p_loop"], "t_pv", k.ret(lp(v("l"), "uv")))
    k.dep(
        top,
        "ex_now",
        ["l"],
        ["t_p_loop"],
        "t_u64",
        call("ex_loop_check", v("l")),
        k.ret(uv("uv_now", lp(v("l"), "uv"))),
    )
    # The handles the typed layer hands out for a loop are counted on its group (any thread's): a group torn down
    # while one is held is a bug.
    k.dep(top, "ex_loop_hold", ["l"], ["t_p_loop"], "t_void", at_add(grp(lp(v("l"), "group"), "handles"), 1))
    k.dep(top, "ex_loop_release", ["l"], ["t_p_loop"], "t_void", at_sub(grp(lp(v("l"), "group"), "handles"), 1))

    # --- waking a task: on its own thread the ready list, from another its loop's inbox ---
    k.dep(
        top,
        "ex_wake",
        ["t"],
        ["t_pv"],
        "t_void",
        k.if_(k.is_null(v("t")), k.ret()),
        let("l", k.cast(task(v("t"), "loop"), "t_p_loop")),
        k.if_(here(v("l")), call("ex_wake_local", v("l"), v("t")), k.ret()),
        at_add(task(v("t"), "inflight"), 1),
        call("ex_inbox_push", v("l"), v("t")),
    )
    # --- spawning and ending tasks ---
    k.dep(
        top,
        "ex_spawn_at",
        ["l", "frame", "resume", "destroy", "end", "abort", "ctx"],
        ["t_p_loop", "t_pv", "t_pv", "t_pv", "t_pv", "t_pv", "t_pv"],
        "t_void",
        let("t", malloc(sizeof("t_p_task"))),
        k.set(task(v("t"), "resume"), v("resume")),
        k.set(task(v("t"), "destroy"), v("destroy")),
        k.set(task(v("t"), "frame"), v("frame")),
        k.set(task(v("t"), "end"), v("end")),
        k.set(task(v("t"), "abort"), v("abort")),
        k.set(task(v("t"), "ctx"), v("ctx")),
        *[k.set(task(v("t"), f), k.null()) for f in ["next", "inbox_next", "all_next", "all_prev", "loop"]],
        *[k.set(task(v("t"), f), i32(0)) for f in ["queued", "inflight", "dead"]],
        k.if_(here(v("l")), call("ex_adopt", v("l"), v("t")), k.ret()),
        call("ex_inbox_push", v("l"), v("t")),
    )
    k.dep(
        top,
        "ex_spawn_local",
        ["l", "frame", "resume", "destroy"],
        ["t_p_loop", "t_pv", "t_pv", "t_pv"],
        "t_void",
        call("ex_loop_check", v("l")),
        call("ex_spawn_at", v("l"), v("frame"), v("resume"), v("destroy"), k.null(), k.null(), k.null()),
    )
    # A task leaving its loop (ended or destroyed): its frame freed, its memory once no wake is in flight.
    k.dep(
        top,
        "ex_task_gone",
        ["l", "t"],
        ["t_p_loop", "t_pv"],
        "t_void",
        let("n", task(v("t"), "all_next")),
        let("p", task(v("t"), "all_prev")),
        k.if_(not_null(v("n")), k.set(task(v("n"), "all_prev"), v("p"))),
        k.if_else(not_null(v("p")), k.set(task(v("p"), "all_next"), v("n")), k.set(lp(v("l"), "all"), v("n"))),
        free(task(v("t"), "frame")),
        incr(lp(v("l"), "live"), -1),
        k.set(task(v("t"), "dead"), i32(1)),
        k.if_(k.eq(at_load(task(v("t"), "inflight")), e.n(0)), call("ex_task_free", v("t"))),
    )
    k.dep(
        top,
        "ex_task_end",
        ["l", "t"],
        ["t_p_loop", "t_pv"],
        "t_void",
        k.if_(
            not_null(task(v("t"), "end")),
            e.call(k.fn_of(task(v("t"), "end"), "end_fn_t"), e.tup(task(v("t"), "frame"), task(v("t"), "ctx"))),
        ),
        call("ex_task_gone", v("l"), v("t")),
    )
    k.dep(
        top,
        "ex_task_abort",
        ["l", "t"],
        ["t_p_loop", "t_pv"],
        "t_void",
        e.call(k.fn_of(task(v("t"), "destroy"), "destroy_fn_t"), task(v("t"), "frame")),
        k.if_(
            not_null(task(v("t"), "abort")),
            e.call(k.fn_of(task(v("t"), "abort"), "abort_fn_t"), task(v("t"), "ctx")),
        ),
        call("ex_task_gone", v("l"), v("t")),
    )
    k.dep(
        top,
        "ex_group_stopping",
        ["g"],
        ["t_p_group"],
        "t_void",
        at_store(grp(v("g"), "stopping"), 1),
        k.for_(
            "i",
            0,
            grp(v("g"), "count"),
            "loops",
            checked(uv("uv_async_send", lp(call("ex_loop_at", v("g"), v("i")), "async"))),
        ),
    )
    k.dep(
        top,
        "ex_stop",
        ["g"],
        ["t_p_group"],
        "t_void",
        at_store(grp(v("g"), "stop_requested"), 1),
        call("ex_group_stopping", v("g")),
    )

    # --- operations ---
    k.dep(
        top,
        "ex_op_new",
        ["l", "req_size"],
        ["t_p_loop", "t_usize"],
        "t_p_op",
        call("ex_loop_check", v("l")),
        let("o", as_op(malloc(sizeof("t_p_op")))),
        *[k.set(op(v("o"), f), k.null()) for f, t in OP if t == "t_pv" and f not in ("req", "loop")],
        k.set(op(v("o"), "loop"), k.cast(v("l"), "t_pv")),
        k.set(op(v("o"), "req"), malloc(v("req_size"))),
        k.set(op(v("o"), "cap"), k.num(0, "t_usize")),
        k.set(op(v("o"), "off"), k.num(0, "t_usize")),
        *[k.set(op(v("o"), f), i32(0)) for f in ["done", "abandoned", "timed"]],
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
            e.call(k.fn_of(op(v("o"), "ddrop"), "ddrop_fn_t"), op(v("o"), "data")),
        ),
        free(k.cast(v("o"), "t_pv")),
    )
    k.dep(
        top,
        "ex_timer_closed",
        ["h"],
        ["t_pv"],
        "t_void",
        incr(lp(uv("uv_handle_get_data", v("h")), "detached"), -1),
        free(v("h")),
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
        incr(lp(op_loop(v("o")), "detached"), 1),
        # (the closing timer names its loop, the operation may be gone when it closes)
        uv("uv_handle_set_data", v("t"), op(v("o"), "loop")),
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
            k.ne(op(v("o"), "abandoned"), e.n(0)),
            incr(lp(op_loop(v("o")), "detached"), -1),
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
        k.if_(k.ne(op(v("o"), "done"), e.n(0)), k.ret(true())),
        k.if_(k.ne(op(v("o"), "timed"), e.n(0)), k.ret(true())),
        k.set(op(v("o"), "task"), lp(op_loop(v("o")), "current")),
        k.ret(false()),
    )
    k.dep(
        top,
        "ex_op_take",
        ["o"],
        ["t_p_op"],
        "t_i64",
        k.if_(k.ne(op(v("o"), "done"), e.n(0)), k.ret(op(v("o"), "result"))),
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
        k.if_(k.ne(op(v("o"), "done"), e.n(0)), k.ret(v("o"))),
        # a deadline already set is replaced
        call("ex_op_disarm", v("o")),
        let("h", malloc(uv("uv_handle_size", kon("handle_timer")))),
        checked(uv("uv_timer_init", lp(op_loop(v("o")), "uv"), v("h"))),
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
        k.if_(k.ne(op(v("o"), "done"), e.n(0)), call("ex_op_free", v("o")), k.ret()),
        k.set(op(v("o"), "abandoned"), i32(1)),
        incr(lp(op_loop(v("o")), "detached"), 1),
        let("c", op(v("o"), "cancel")),
        k.if_(
            not_null(v("c")),
            k.set(op(v("o"), "cancel"), k.null()),
            e.call(k.fn_of(v("c"), "cancel_fn_t"), v("o")),
        ),
    )

    # --- stdout: blocking writes of fd 1 on the thread pool (`uv_fs_write`), one in flight at a time per loop
    # (`out_cur`), the rest queued in order (`out_head`/`out_tail`, `o.next`); a short write continues from where it
    # stopped (`o.off` of `o.cap`). The completion callback resubmits, so the write stores its address (`out_cb`) for
    # the submit. ---
    k.dep(
        top,
        "ex_stdout_submit",
        ["o"],
        ["t_p_op"],
        "t_i32",
        k.set(lp(op_loop(v("o")), "out_cur"), k.cast(v("o"), "t_pv")),
        let("b", k.cast(op(v("o"), "aux"), "t_p_uv_buf")),
        k.set(k.fld(v("b"), "base"), k.add(k.cast(op(v("o"), "data"), "t_pu8"), op(v("o"), "off"))),
        k.set(k.fld(v("b"), "len"), k.sub(op(v("o"), "cap"), op(v("o"), "off"))),
        let(
            "st",
            uv(
                "uv_fs_write",
                lp(op_loop(v("o")), "uv"),
                op(v("o"), "req"),
                i32(1),
                v("b"),
                k.num(1, "t_u32"),
                k.num(-1, "t_i64"),
                lp(op_loop(v("o")), "out_cb"),
            ),
        ),
        k.if_(
            k.lt(v("st"), e.n(0)),
            uv("uv_fs_req_cleanup", op(v("o"), "req")),
            k.set(lp(op_loop(v("o")), "out_cur"), k.null()),
        ),
        k.ret(v("st")),
    )
    k.dep(
        top,
        "ex_stdout_pump",
        ["l"],
        ["t_p_loop"],
        "t_void",
        k.loop(
            "pump",
            k.if_(not_null(lp(v("l"), "out_cur")), k.brk("pump")),
            let("n", lp(v("l"), "out_head")),
            k.if_(k.is_null(v("n")), k.brk("pump")),
            k.set(lp(v("l"), "out_head"), op(as_op(v("n")), "next")),
            k.if_(k.is_null(lp(v("l"), "out_head")), k.set(lp(v("l"), "out_tail"), k.null())),
            let("st", call("ex_stdout_submit", as_op(v("n")))),
            k.if_(k.lt(v("st"), e.n(0)), call("ex_op_finish", as_op(v("n")), k.numc(v("st"), "t_i64"))),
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
        # (the loop read before the finish: an abandoned operation is freed by it)
        let("l", op_loop(v("o"))),
        k.set(lp(v("l"), "out_cur"), k.null()),
        k.if_else(
            k.lt(v("r"), e.n(0)),
            call("ex_op_finish", v("o"), v("r")),
            seq(
                k.set(op(v("o"), "off"), k.add(op(v("o"), "off"), k.wrap(v("r"), "t_usize"))),
                k.if_else(
                    k.lt(op(v("o"), "off"), op(v("o"), "cap")),
                    seq(
                        let("st", call("ex_stdout_submit", v("o"))),
                        k.if_(k.lt(v("st"), e.n(0)), call("ex_op_finish", v("o"), k.numc(v("st"), "t_i64"))),
                    ),
                    call("ex_op_finish", v("o"), k.numc(op(v("o"), "cap"), "t_i64")),
                ),
            ),
        ),
        call("ex_stdout_pump", v("l")),
    )
    # Released while queued: it leaves the queue; in flight, the write runs on and frees it.
    k.dep(
        top,
        "ex_stdout_cancel",
        ["o"],
        ["t_p_op"],
        "t_void",
        k.if_(k.eq(k.to_int(lp(op_loop(v("o")), "out_cur")), k.to_int(v("o"))), k.ret()),
        let("prev", k.null()),
        let("cur", lp(op_loop(v("o")), "out_head")),
        k.loop(
            "unlink",
            k.if_(k.is_null(v("cur")), k.brk("unlink")),
            k.if_(
                k.eq(k.to_int(v("cur")), k.to_int(v("o"))),
                k.if_else(
                    k.is_null(v("prev")),
                    k.set(lp(op_loop(v("o")), "out_head"), op(v("o"), "next")),
                    k.set(op(as_op(v("prev")), "next"), op(v("o"), "next")),
                ),
                k.if_(
                    k.eq(k.to_int(lp(op_loop(v("o")), "out_tail")), k.to_int(v("o"))),
                    k.set(lp(op_loop(v("o")), "out_tail"), v("prev")),
                ),
                k.brk("unlink"),
            ),
            k.set(v("prev"), v("cur")),
            k.set(v("cur"), op(as_op(v("cur")), "next")),
        ),
        call("ex_op_finish", v("o"), k.numc(kon("e_canceled"), "t_i64")),
    )
    k.dep(
        top,
        "ex_stdout_raw",
        ["l", "data", "len"],
        ["t_p_loop", "t_pu8", "t_usize"],
        "t_p_op",
        k.set(lp(v("l"), "out_cb"), k.fn_ptr("ex_on_stdout")),
        let("o", call("ex_op_new", v("l"), uv("uv_req_size", kon("req_fs")))),
        let("copy", malloc(v("len"))),
        c("memcpy", v("copy"), k.cast(v("data"), "t_pv"), v("len")),
        k.set(op(v("o"), "data"), v("copy")),
        let("b", k.cast(malloc(sizeof("t_p_uv_buf")), "t_p_uv_buf")),
        k.set(op(v("o"), "aux"), k.cast(v("b"), "t_pv")),
        k.set(k.fld(v("b"), "base"), k.cast(v("copy"), "t_pu8")),
        k.set(k.fld(v("b"), "len"), v("len")),
        k.set(op(v("o"), "cap"), v("len")),
        uv("uv_req_set_data", op(v("o"), "req"), k.cast(v("o"), "t_pv")),
        k.set(op(v("o"), "cancel"), k.fn_ptr("ex_stdout_cancel")),
        k.if_else(
            k.is_null(lp(op_loop(v("o")), "out_tail")),
            k.set(lp(op_loop(v("o")), "out_head"), k.cast(v("o"), "t_pv")),
            k.set(op(as_op(lp(op_loop(v("o")), "out_tail")), "next"), k.cast(v("o"), "t_pv")),
        ),
        k.set(lp(op_loop(v("o")), "out_tail"), k.cast(v("o"), "t_pv")),
        call("ex_stdout_pump", v("l")),
        k.ret(v("o")),
    )

    # --- running ---
    k.dep(
        top,
        "ex_settle",
        ["l"],
        ["t_p_loop"],
        "t_void",
        k.loop(
            "settle",
            k.if_(k.and_(k.eq(lp(v("l"), "detached"), e.n(0)), k.is_null(lp(v("l"), "out_cur"))), k.brk("settle")),
            k.if_(k.eq(uv("uv_run", lp(v("l"), "uv"), kon("run_once")), e.n(0)), k.brk("settle")),
        ),
    )
    k.dep(
        top,
        "ex_run_loop",
        ["l"],
        ["t_p_loop"],
        "t_void",
        let("g", k.cast(lp(v("l"), "group"), "t_p_group")),
        k.set(lp(v("l"), "running"), i32(1)),
        k.loop(
            "run",
            k.loop(
                "drain",
                let("t", lp(v("l"), "head")),
                k.if_(k.is_null(v("t")), k.brk("drain")),
                k.set(lp(v("l"), "head"), task(v("t"), "next")),
                k.if_(k.is_null(lp(v("l"), "head")), k.set(lp(v("l"), "tail"), k.null())),
                k.set(task(v("t"), "queued"), i32(0)),
                k.set(lp(v("l"), "current"), v("t")),
                let("done", e.call(k.fn_of(task(v("t"), "resume"), "resume_fn_t"), task(v("t"), "frame"))),
                k.set(lp(v("l"), "current"), k.null()),
                k.if_(v("done"), call("ex_task_end", v("l"), v("t"))),
            ),
            k.if_(k.ne(at_load(grp(v("g"), "stopping")), e.n(0)), k.brk("run")),
            let("active", uv("uv_run", lp(v("l"), "uv"), kon("run_once"))),
            k.if_(not_null(lp(v("l"), "head")), k.cont("run")),
            k.if_(k.ne(v("active"), e.n(0)), k.cont("run")),
            # Nothing to do here: the last loop to find that, with no inbox message in flight, ends the group (the
            # remaining tasks wait for what never comes); any other waits for its inbox.
            lock(grp(v("g"), "mutex")),
            incr(grp(v("g"), "waiting"), 1),
            let(
                "all_waiting",
                k.and_(
                    k.eq(grp(v("g"), "waiting"), grp(v("g"), "count")),
                    k.eq(at_load(grp(v("g"), "pending")), e.n(0)),
                ),
            ),
            unlock(grp(v("g"), "mutex")),
            k.if_(v("all_waiting"), call("ex_group_stopping", v("g")), k.brk("run")),
            uv("uv_ref", lp(v("l"), "async")),
            uv("uv_run", lp(v("l"), "uv"), kon("run_once")),
            uv("uv_unref", lp(v("l"), "async")),
            lock(grp(v("g"), "mutex")),
            incr(grp(v("g"), "waiting"), -1),
            unlock(grp(v("g"), "mutex")),
        ),
        # the tasks left are destroyed: their frames' drop glue releases what they hold
        k.set(lp(v("l"), "stuck"), lp(v("l"), "live")),
        k.if_(
            k.gt(lp(v("l"), "live"), e.n(0)),
            k.set(lp(v("l"), "stopping"), i32(1)),
            k.loop(
                "teardown",
                let("t", lp(v("l"), "all")),
                k.if_(k.is_null(v("t")), k.brk("teardown")),
                call("ex_task_abort", v("l"), v("t")),
            ),
            k.set(lp(v("l"), "stopping"), i32(0)),
            k.set(lp(v("l"), "head"), k.null()),
            k.set(lp(v("l"), "tail"), k.null()),
        ),
        call("ex_settle", v("l")),
        # messages that arrived meanwhile: wakes of tasks now gone are dropped, fresh tasks destroyed unrun
        call("ex_inbox_drain", v("l"), false()),
        k.set(lp(v("l"), "running"), i32(0)),
    )
    k.dep(
        top,
        "ex_thread_main",
        ["arg"],
        ["t_pv"],
        "t_void",
        tid_store(k.cast(v("arg"), "t_p_loop"), uv("uv_thread_self", e.tup())),
        call("ex_run_loop", k.cast(v("arg"), "t_p_loop")),
        # (the thread's id may be reused by a later thread: the loop is nobody's again)
        tid_store(k.cast(v("arg"), "t_p_loop"), k.num(0, "t_usize")),
    )
    k.dep(
        top,
        "ex_run",
        ["g"],
        ["t_p_group"],
        "t_i32",
        # from inside a task, while running, or from a thread other than the group's: a bug
        k.if_(k.ne(grp(v("g"), "running"), e.n(0)), trap()),
        call("ex_loop_check", call("ex_loop_at", v("g"), i32(0))),
        k.set(grp(v("g"), "running"), i32(1)),
        at_store(grp(v("g"), "stopping"), 0),
        at_store(grp(v("g"), "stop_requested"), 0),
        k.set(grp(v("g"), "waiting"), i32(0)),
        k.for_(
            "i",
            1,
            grp(v("g"), "count"),
            "start",
            let("l", call("ex_loop_at", v("g"), v("i"))),
            checked(uv("uv_thread_create", lp(v("l"), "thread"), k.fn_ptr("ex_thread_main"), k.cast(v("l"), "t_pv"))),
        ),
        call("ex_run_loop", call("ex_loop_at", v("g"), i32(0))),
        let("stuck", i32(0)),
        k.for_(
            "j",
            0,
            grp(v("g"), "count"),
            "join",
            let("l", call("ex_loop_at", v("g"), v("j"))),
            k.if_(k.gt(v("j"), e.n(0)), checked(uv("uv_thread_join", lp(v("l"), "thread")))),
            k.set(v("stuck"), k.add(v("stuck"), lp(v("l"), "stuck"))),
        ),
        k.if_(k.ne(at_load(grp(v("g"), "stop_requested")), e.n(0)), k.set(v("stuck"), i32(0))),
        k.set(grp(v("g"), "running"), i32(0)),
        k.ret(v("stuck")),
    )
    k.dep(
        top,
        "ex_teardown",
        ["g"],
        ["t_p_group"],
        "t_void",
        k.if_(k.ne(grp(v("g"), "running"), e.n(0)), trap()),
        k.if_(k.ne(at_load(grp(v("g"), "handles")), e.n(0)), trap()),
        k.for_(
            "i",
            0,
            grp(v("g"), "count"),
            "close",
            let("l", call("ex_loop_at", v("g"), v("i"))),
            k.if_(k.ne(lp(v("l"), "live"), e.n(0)), trap()),
            uv("uv_close", lp(v("l"), "async"), k.null()),
            uv("uv_run", lp(v("l"), "uv"), kon("run_default")),
            # a handle still open (a stream, a signal watch) fails the close: a bug
            checked(uv("uv_loop_close", lp(v("l"), "uv"))),
            free(lp(v("l"), "uv")),
            free(lp(v("l"), "async")),
            uv("uv_mutex_destroy", lp(v("l"), "inbox_mutex")),
            free(lp(v("l"), "inbox_mutex")),
            free(lp(v("l"), "thread")),
        ),
        uv("uv_mutex_destroy", grp(v("g"), "mutex")),
        free(grp(v("g"), "mutex")),
        free(grp(v("g"), "loops")),
        free(k.cast(v("g"), "t_pv")),
        uv("uv_library_shutdown", e.tup()),
    )

    # --- channels ---
    k.dep(
        top,
        "ex_chan_new",
        ["elem_size"],
        ["t_usize"],
        "t_p_chan",
        let("ch", k.cast(malloc(sizeof("t_p_chan")), "t_p_chan")),
        k.set(chan(v("ch"), "mutex"), malloc(k.num(kon("mutex_size"), "t_usize"))),
        checked(uv("uv_mutex_init", chan(v("ch"), "mutex"))),
        *[k.set(chan(v("ch"), f), k.null()) for f in ["head", "tail", "waiter"]],
        k.set(chan(v("ch"), "elem_size"), v("elem_size")),
        # the receiver alone holds it: senders are added (a channel with no sender reads as closed)
        k.set(chan(v("ch"), "senders"), i32(0)),
        k.set(chan(v("ch"), "refs"), i32(1)),
        k.set(chan(v("ch"), "receiver"), i32(1)),
        k.ret(v("ch")),
    )
    k.dep(
        top,
        "ex_chan_node_new",
        ["ch"],
        ["t_p_chan"],
        "t_pv",
        let("n", malloc(k.add(k.num(NODE_HEADER, "t_usize"), chan(v("ch"), "elem_size")))),
        k.set(k.fld(k.cast(v("n"), "t_p_recv"), "chan"), k.null()),
        k.set(k.fld(k.cast(v("n"), "t_p_recv"), "task"), k.null()),
        k.ret(v("n")),
    )

    # (a node's header is read as a `recv` struct: two pointers, the first the next node)
    def node_next(n):
        return k.fld(k.cast(n, "t_p_recv"), "chan")

    k.dep(
        top,
        "ex_chan_node_elem",
        ["n"],
        ["t_pv"],
        "t_pv",
        k.ret(k.cast(k.add(k.cast(v("n"), "t_pu8"), k.num(NODE_HEADER, "t_usize")), "t_pv")),
    )
    k.dep(top, "ex_chan_node_free", ["n"], ["t_pv"], "t_void", free(v("n")))
    k.dep(
        top,
        "ex_chan_wake_waiter",
        ["ch"],
        ["t_p_chan"],
        "t_void",
        let("w", chan(v("ch"), "waiter")),
        k.if_(k.is_null(v("w")), k.ret()),
        k.set(chan(v("ch"), "waiter"), k.null()),
        call("ex_wake", v("w")),
    )
    k.dep(
        top,
        "ex_chan_push",
        ["ch", "n"],
        ["t_p_chan", "t_pv"],
        "t_i32",
        lock(chan(v("ch"), "mutex")),
        k.if_(
            k.eq(chan(v("ch"), "receiver"), e.n(0)),
            unlock(chan(v("ch"), "mutex")),
            k.ret(k.num(kon("e_canceled"), "t_i32")),
        ),
        k.set(node_next(v("n")), k.null()),
        k.if_else(
            k.is_null(chan(v("ch"), "tail")),
            k.set(chan(v("ch"), "head"), v("n")),
            k.set(node_next(chan(v("ch"), "tail")), v("n")),
        ),
        k.set(chan(v("ch"), "tail"), v("n")),
        call("ex_chan_wake_waiter", v("ch")),
        unlock(chan(v("ch"), "mutex")),
        k.ret(i32(0)),
    )
    k.dep(
        top,
        "ex_chan_pop",
        ["ch"],
        ["t_p_chan"],
        "t_pv",
        lock(chan(v("ch"), "mutex")),
        let("n", chan(v("ch"), "head")),
        k.if_(
            not_null(v("n")),
            k.set(chan(v("ch"), "head"), node_next(v("n"))),
            k.if_(k.is_null(chan(v("ch"), "head")), k.set(chan(v("ch"), "tail"), k.null())),
        ),
        unlock(chan(v("ch"), "mutex")),
        k.ret(v("n")),
    )
    k.dep(
        top,
        "ex_chan_sender_add",
        ["ch"],
        ["t_p_chan"],
        "t_void",
        at_add(chan(v("ch"), "senders"), 1),
        at_add(chan(v("ch"), "refs"), 1),
    )
    k.dep(
        top,
        "ex_chan_release",
        ["ch"],
        ["t_p_chan"],
        "t_void",
        k.if_(k.ne(at_sub(chan(v("ch"), "refs"), 1), e.n(1)), k.ret()),
        uv("uv_mutex_destroy", chan(v("ch"), "mutex")),
        free(chan(v("ch"), "mutex")),
        free(k.cast(v("ch"), "t_pv")),
    )
    k.dep(
        top,
        "ex_chan_sender_release",
        ["ch"],
        ["t_p_chan"],
        "t_void",
        k.if_(
            k.eq(at_sub(chan(v("ch"), "senders"), 1), e.n(1)),
            lock(chan(v("ch"), "mutex")),
            call("ex_chan_wake_waiter", v("ch")),
            unlock(chan(v("ch"), "mutex")),
        ),
        call("ex_chan_release", v("ch")),
    )
    k.dep(
        top,
        "ex_chan_receiver_close",
        ["ch"],
        ["t_p_chan"],
        "t_void",
        lock(chan(v("ch"), "mutex")),
        k.set(chan(v("ch"), "receiver"), i32(0)),
        unlock(chan(v("ch"), "mutex")),
    )
    k.dep(
        top,
        "ex_recv_new",
        ["ch"],
        ["t_p_chan"],
        "t_p_recv",
        let("r", k.cast(malloc(sizeof("t_p_recv")), "t_p_recv")),
        k.set(k.fld(v("r"), "chan"), k.cast(v("ch"), "t_pv")),
        k.set(k.fld(v("r"), "task"), k.null()),
        k.set(k.fld(v("r"), "buf"), malloc(chan(v("ch"), "elem_size"))),
        k.ret(v("r")),
    )
    k.dep(
        top,
        "ex_recv_ready",
        ["l", "r"],
        ["t_p_loop", "t_p_recv"],
        "t_i1",
        call("ex_loop_check", v("l")),
        let("ch", k.cast(k.fld(v("r"), "chan"), "t_p_chan")),
        lock(chan(v("ch"), "mutex")),
        let("ready", k.or_(not_null(chan(v("ch"), "head")), k.eq(at_load(chan(v("ch"), "senders")), e.n(0)))),
        k.if_else(
            v("ready"),
            seq(k.set(chan(v("ch"), "waiter"), k.null()), k.set(k.fld(v("r"), "task"), k.null())),
            seq(
                k.set(k.fld(v("r"), "task"), lp(v("l"), "current")),
                k.set(chan(v("ch"), "waiter"), lp(v("l"), "current")),
            ),
        ),
        unlock(chan(v("ch"), "mutex")),
        k.ret(v("ready")),
    )
    k.dep(
        top,
        "ex_recv_take",
        ["r"],
        ["t_p_recv"],
        "t_pv",
        let("ch", k.cast(k.fld(v("r"), "chan"), "t_p_chan")),
        let("n", call("ex_chan_pop", v("ch"))),
        k.if_(k.is_null(v("n")), k.ret(k.null())),
        c("memcpy", k.fld(v("r"), "buf"), call("ex_chan_node_elem", v("n")), chan(v("ch"), "elem_size")),
        call("ex_chan_node_free", v("n")),
        k.ret(k.fld(v("r"), "buf")),
    )
    k.dep(
        top,
        "ex_recv_free",
        ["r"],
        ["t_p_recv"],
        "t_void",
        let("ch", k.cast(k.fld(v("r"), "chan"), "t_p_chan")),
        k.if_(
            not_null(k.fld(v("r"), "task")),
            lock(chan(v("ch"), "mutex")),
            k.if_(
                k.eq(k.to_int(chan(v("ch"), "waiter")), k.to_int(k.fld(v("r"), "task"))),
                k.set(chan(v("ch"), "waiter"), k.null()),
            ),
            unlock(chan(v("ch"), "mutex")),
        ),
        free(k.fld(v("r"), "buf")),
        free(k.cast(v("r"), "t_pv")),
    )
    return library(e, top, TYPE_EXPORTS, FN_EXPORTS)
