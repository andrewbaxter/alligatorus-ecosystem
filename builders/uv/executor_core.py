"""executor_uv_core.atz: the executor's scheduler, the sys layer under executor_uv.atz (the typed layer): raw pointers,
frames by value, C callbacks, no owned types and no checks (it imports neither destructor.atz nor lifetimes.atz; the
typed layer is the one place the safety checks live, so another safety library could wrap this core). Nothing here is
global: every function takes the group or loop it works on, and a task knows its loop by being given it.

A group (`uv_exec.group`, `ex_group_new(n)`) is `count` loops (`uv_exec.loop`, `ex_loop_at(g, i)`), each a libuv loop of
its own (`uv_loop_init`) with its task lists, its stdout queue and an inbox; loop 0 runs on the thread that made the
group (its thread id is recorded there), loops 1.. each on a thread of their own (`uv_thread_create`, at `ex_run`), and
a task runs on its loop's thread from its spawn to its end (libuv handles belong to their loop's thread, so nothing of a
task migrates). Whether the calling thread is a loop's is its recorded thread id (stored atomically by the thread
running it, 0 while none does) against `uv_thread_self`: what decides between a local and a remote wake or spawn, and
what `ex_loop_check` traps on when a loop is used from another thread (a resource made on it, a task spawned locally).
The group's first use holds the standard descriptors: one the process was started without is /dev/null opened the other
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
from ..source_builder import entry

FILE = "executor_uv_core.atz"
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


def module(builder):
    k = Kit(builder)
    top = []
    k.bind(top)
    top.append(builder.let("uv", builder.import_local("uv", "libuv_1_52.atz")))
    top.append(builder.let("c", builder.import_local("libc", "libc_hosted.atz")))
    top.append(builder.let("libc_linux", builder.import_local("libc_linux", "libc_linux.atz")))
    top.append(builder.let("t_uv_buf", builder.field(builder.use("uv"), "uv_buf")))
    top.append(builder.let("t_p_uv_buf", builder.field(builder.use("uv"), "pointer_uv_buf")))
    top.append(builder.let("type_pointer_i32", k.pointer_type("type_i32")))
    top.append(builder.let("t_pusize", k.pointer_type("type_usize")))
    for name, fields in STRUCTS:
        top.append(builder.let("t_" + name, k.struct_type("uv_exec." + name, fields)))
        top.append(builder.let("t_p_" + name, k.pointer_type("t_" + name)))
    top.append(builder.let("resume_function_type", k.function_type(["t_pv"], "type_i1")))
    top.append(builder.let("destroy_fn_t", k.function_type(["t_pv"], "type_void")))
    top.append(builder.let("cancel_fn_t", k.function_type(["t_p_op"], "type_void")))
    top.append(builder.let("ddrop_fn_t", k.function_type(["t_pv"], "type_void")))
    top.append(builder.let("end_fn_t", k.function_type(["t_pv", "t_pv"], "type_void")))
    top.append(builder.let("abort_fn_t", k.function_type(["t_pv"], "type_void")))
    # whether the standard descriptors were held (the first group's making does it, once per process)
    k.global_zeroed(top, "ex_stdio_held", "type_i32")
    # the atomic counters: a task's wakes in flight, a group's inbox messages in flight, a channel's senders and
    # handles (each read on one thread and changed on others)
    k.atomic(top, "at_add", "rmw", ["t_pi32", "t_i32"], "type_i32", op="add")
    k.atomic(top, "at_sub", "rmw", ["t_pi32", "t_i32"], "type_i32", op="sub")
    k.atomic(top, "at_load", "load", ["t_pi32"], "type_i32", ordering="acquire")
    k.atomic(top, "at_store", "store", ["t_pi32", "t_i32"], "type_void", ordering="release")
    # a loop's thread id: stored by the thread that runs the loop, read by any thread deciding whether it is that one
    k.atomic(top, "at_load_tid", "load", ["t_pusize"], "type_usize", ordering="acquire")
    k.atomic(top, "at_store_tid", "store", ["t_pusize", "t_usize"], "type_void", ordering="release")
    k.text(top, "s_dev_null", "/dev/null")

    v = builder.use
    let = builder.let
    seq = builder.sequence

    def uv(name, *args):
        return k.library_call("uv", name, *args)

    def c(name, *args):
        return k.library_call("c", name, *args)

    def kon(name):
        return k.lower_field("uv", name)

    def call(f, *args):
        return k.call(f, *args) if args else k.call(f, builder.tuple())

    def i32(n):
        return k.number(n, "type_i32")

    def true():
        return builder.module_builder.as_(builder.boolean(True), k.lower_use("type_i1"))

    def false():
        return builder.module_builder.as_(builder.boolean(False), k.lower_use("type_i1"))

    def trap():
        return builder.call(k.lower_field("llvm", "trap"), builder.tuple())

    def checked(status):
        """A libuv status with nowhere to go: a failure (a handle on a live loop that does not initialize, a thread
        that does not start) is a bug, so it traps."""
        return k.if_(k.less(status, builder.number(0)), trap())

    def malloc(size):
        return builder.module_builder.labeled(
            "alloc",
            seq(
                let("__p", c("malloc", size)),
                k.if_(k.is_null(v("__p")), trap()),
                builder.module_builder.return_to("alloc", v("__p")),
            ),
        )

    def free(ptr):
        return c("free", ptr)

    def sizeof(ptr_ty):
        return k.size_of(k.lower_use(ptr_ty))

    def incr(place, by):
        return k.set(place, k.add(place, builder.number(by)))

    def not_null(ptr):
        return builder.not_(k.is_null(ptr))

    def addr(place, ptr_ty="t_pi32"):
        """The address of the field place `place` (an atomic operand), as the pointer type binding `ptr_ty`."""
        return k.cast_to(
            builder.call(
                k.lower_field("llvm", "address_of"),
                builder.record(entry("value", place), entry("to", k.lower_use("type_pointer_void"))),
            ),
            k.lower_use(ptr_ty),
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
        return k.field(k.cast(t, "t_p_task"), name)

    def lp(l, name):
        return k.field(k.cast(l, "t_p_loop"), name)

    def grp(g, name):
        return k.field(k.cast(g, "t_p_group"), name)

    def chan(ch, name):
        return k.field(k.cast(ch, "t_p_chan"), name)

    op = k.field

    def as_op(ptr):
        return k.cast(ptr, "t_p_op")

    def lock(m):
        return uv("uv_mutex_lock", m)

    def unlock(m):
        return uv("uv_mutex_unlock", m)

    def here(l):
        """Whether the calling thread is the loop `l`'s: its recorded thread id (0 while no thread runs it: a loop
        of a thread not yet started, or whose run ended, is nobody's, so it is reached through its inbox)."""
        return k.equal(tid_load(l), uv("uv_thread_self", builder.tuple()))

    def op_loop(o):
        return k.cast(op(o, "loop"), "t_p_loop")

    # --- tasks: the ready list, the inbox (what another thread hands a loop) ---
    k.dependency(
        top,
        "ex_wake_local",
        ["l", "t"],
        ["t_p_loop", "t_pv"],
        "type_void",
        k.if_(k.is_null(v("t")), k.return_()),
        # tasks being destroyed, and dead ones, are not run again
        k.if_(k.not_equal(lp(v("l"), "stopping"), builder.number(0)), k.return_()),
        k.if_(k.not_equal(task(v("t"), "dead"), builder.number(0)), k.return_()),
        k.if_(k.not_equal(task(v("t"), "queued"), builder.number(0)), k.return_()),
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
    k.dependency(
        top,
        "ex_inbox_push",
        ["l", "t"],
        ["t_p_loop", "t_pv"],
        "type_void",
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
    k.dependency(
        top,
        "ex_adopt",
        ["l", "t"],
        ["t_p_loop", "t_pv"],
        "type_void",
        k.set(task(v("t"), "loop"), k.cast(v("l"), "type_pointer_void")),
        k.set(task(v("t"), "all_prev"), k.null()),
        k.set(task(v("t"), "all_next"), lp(v("l"), "all")),
        k.if_(not_null(lp(v("l"), "all")), k.set(task(lp(v("l"), "all"), "all_prev"), v("t"))),
        k.set(lp(v("l"), "all"), v("t")),
        incr(lp(v("l"), "live"), 1),
        call("ex_wake_local", v("l"), v("t")),
    )
    k.dependency(
        top,
        "ex_task_free",
        ["t"],
        ["t_pv"],
        "type_void",
        free(v("t")),
    )
    # A fresh task that arrived once its loop's run ended (spawned after a stop): destroyed unrun, as the tasks left
    # at the end are.
    k.dependency(
        top,
        "ex_task_discard",
        ["t"],
        ["t_pv"],
        "type_void",
        builder.call(k.function_of(task(v("t"), "destroy"), "destroy_fn_t"), task(v("t"), "frame")),
        k.if_(
            not_null(task(v("t"), "abort")),
            builder.call(k.function_of(task(v("t"), "abort"), "abort_fn_t"), task(v("t"), "ctx")),
        ),
        free(task(v("t"), "frame")),
        call("ex_task_free", v("t")),
    )
    k.dependency(
        top,
        "ex_inbox_drain",
        ["l", "running"],
        ["t_p_loop", "t_i1"],
        "type_void",
        lock(lp(v("l"), "inbox_mutex")),
        let("t", lp(v("l"), "inbox_head")),
        k.set(lp(v("l"), "inbox_head"), k.null()),
        k.set(lp(v("l"), "inbox_tail"), k.null()),
        unlock(lp(v("l"), "inbox_mutex")),
        k.loop(
            "drain",
            k.if_(k.is_null(v("t")), k.break_("drain")),
            let("n", task(v("t"), "inbox_next")),
            k.if_else(
                k.is_null(task(v("t"), "loop")),
                k.if_else(v("running"), call("ex_adopt", v("l"), v("t")), call("ex_task_discard", v("t"))),
                seq(
                    let("was", at_sub(task(v("t"), "inflight"), 1)),
                    k.if_else(
                        k.not_equal(task(v("t"), "dead"), builder.number(0)),
                        k.if_(k.equal(v("was"), builder.number(1)), call("ex_task_free", v("t"))),
                        call("ex_wake_local", v("l"), v("t")),
                    ),
                ),
            ),
            at_sub(grp(lp(v("l"), "group"), "pending"), 1),
            k.set(v("t"), v("n")),
        ),
    )
    k.dependency(
        top,
        "ex_on_async",
        ["h"],
        ["t_pv"],
        "type_void",
        call("ex_inbox_drain", k.cast(uv("uv_handle_get_data", v("h")), "t_p_loop"), true()),
    )
    # --- the current loop ---
    k.dependency(
        top,
        "ex_loop_at",
        ["g", "i"],
        ["t_p_group", "t_i32"],
        "t_p_loop",
        k.if_(k.or_(k.less(v("i"), builder.number(0)), k.greater_equal(v("i"), grp(v("g"), "count"))), trap()),
        k.return_(k.add(k.cast(grp(v("g"), "loops"), "t_p_loop"), v("i"))),
    )
    k.dependency(
        top,
        "ex_stdio_hold",
        [],
        [],
        "type_void",
        *[
            k.if_(
                k.less(k.library_call("libc_linux", "fcntl", i32(fd), i32(F_GETFD)), builder.number(0)),
                k.if_(
                    k.not_equal(
                        c("open", k.c_string("s_dev_null"), i32(O_WRONLY if fd == 0 else O_RDONLY)), builder.number(fd)
                    ),
                    trap(),
                ),
            )
            for fd in range(3)
        ],
    )
    k.dependency(
        top,
        "ex_loop_init",
        ["l", "g", "i"],
        ["t_p_loop", "t_p_group", "t_i32"],
        "type_void",
        *[k.set(lp(v("l"), f), k.null()) for f, t in LOOP if t == "t_pv"],
        *[k.set(lp(v("l"), f), i32(0)) for f, t in LOOP if t == "t_i32"],
        # loop 0 is the group's thread's from the start; the others are their threads' once those run (`ex_thread_main`)
        k.set(lp(v("l"), "tid"), k.number(0, "type_usize")),
        k.if_(k.equal(v("i"), builder.number(0)), k.set(lp(v("l"), "tid"), uv("uv_thread_self", builder.tuple()))),
        k.set(lp(v("l"), "group"), k.cast(v("g"), "type_pointer_void")),
        k.set(lp(v("l"), "index"), v("i")),
        k.set(lp(v("l"), "uv"), malloc(uv("uv_loop_size", builder.tuple()))),
        checked(uv("uv_loop_init", lp(v("l"), "uv"))),
        k.set(lp(v("l"), "inbox_mutex"), malloc(k.number(kon("mutex_size"), "type_usize"))),
        checked(uv("uv_mutex_init", lp(v("l"), "inbox_mutex"))),
        k.set(lp(v("l"), "async"), malloc(uv("uv_handle_size", kon("handle_async")))),
        checked(uv("uv_async_init", lp(v("l"), "uv"), lp(v("l"), "async"), k.function_pointer("ex_on_async"))),
        uv("uv_handle_set_data", lp(v("l"), "async"), k.cast(v("l"), "type_pointer_void")),
        # the inbox's wakeup keeps no idle loop alive: `uv_run` returns when nothing else is pending
        uv("uv_unref", lp(v("l"), "async")),
        k.set(lp(v("l"), "thread"), malloc(k.number(kon("thread_size"), "type_usize"))),
    )
    k.dependency(
        top,
        "ex_group_new",
        ["n"],
        ["t_i32"],
        "t_p_group",
        k.if_(k.less(v("n"), builder.number(1)), trap()),
        k.if_(
            k.equal(
                call("at_add", k.cast_to(k.global_pointer("ex_stdio_held"), k.lower_use("type_pointer_i32")), i32(1)),
                builder.number(0),
            ),
            call("ex_stdio_hold"),
        ),
        let("g", k.cast(malloc(sizeof("t_p_group")), "t_p_group")),
        k.set(grp(v("g"), "count"), v("n")),
        *[
            k.set(grp(v("g"), f), i32(0))
            for f in ["waiting", "pending", "stopping", "stop_requested", "running", "handles"]
        ],
        k.set(grp(v("g"), "mutex"), malloc(k.number(kon("mutex_size"), "type_usize"))),
        checked(uv("uv_mutex_init", grp(v("g"), "mutex"))),
        k.set(grp(v("g"), "loops"), malloc(k.multiply(sizeof("t_p_loop"), k.numeric_cast(v("n"), "type_usize")))),
        k.for_("i", 0, v("n"), "loops", call("ex_loop_init", call("ex_loop_at", v("g"), v("i")), v("g"), v("i"))),
        k.return_(v("g")),
    )
    # A loop used from a thread that is not its own: a bug.
    k.dependency(top, "ex_loop_check", ["l"], ["t_p_loop"], "type_void", k.if_(builder.not_(here(v("l"))), trap()))
    k.dependency(top, "ex_loop_uv", ["l"], ["t_p_loop"], "type_pointer_void", k.return_(lp(v("l"), "uv")))
    k.dependency(
        top,
        "ex_now",
        ["l"],
        ["t_p_loop"],
        "type_u64",
        call("ex_loop_check", v("l")),
        k.return_(uv("uv_now", lp(v("l"), "uv"))),
    )
    # The handles the typed layer hands out for a loop are counted on its group (any thread's): a group torn down
    # while one is held is a bug.
    k.dependency(top, "ex_loop_hold", ["l"], ["t_p_loop"], "type_void", at_add(grp(lp(v("l"), "group"), "handles"), 1))
    k.dependency(
        top, "ex_loop_release", ["l"], ["t_p_loop"], "type_void", at_sub(grp(lp(v("l"), "group"), "handles"), 1)
    )

    # --- waking a task: on its own thread the ready list, from another its loop's inbox ---
    k.dependency(
        top,
        "ex_wake",
        ["t"],
        ["t_pv"],
        "type_void",
        k.if_(k.is_null(v("t")), k.return_()),
        let("l", k.cast(task(v("t"), "loop"), "t_p_loop")),
        k.if_(here(v("l")), call("ex_wake_local", v("l"), v("t")), k.return_()),
        at_add(task(v("t"), "inflight"), 1),
        call("ex_inbox_push", v("l"), v("t")),
    )
    # --- spawning and ending tasks ---
    k.dependency(
        top,
        "ex_spawn_at",
        ["l", "frame", "resume", "destroy", "end", "abort", "ctx"],
        ["t_p_loop", "t_pv", "t_pv", "t_pv", "t_pv", "t_pv", "t_pv"],
        "type_void",
        let("t", malloc(sizeof("t_p_task"))),
        k.set(task(v("t"), "resume"), v("resume")),
        k.set(task(v("t"), "destroy"), v("destroy")),
        k.set(task(v("t"), "frame"), v("frame")),
        k.set(task(v("t"), "end"), v("end")),
        k.set(task(v("t"), "abort"), v("abort")),
        k.set(task(v("t"), "ctx"), v("ctx")),
        *[k.set(task(v("t"), f), k.null()) for f in ["next", "inbox_next", "all_next", "all_prev", "loop"]],
        *[k.set(task(v("t"), f), i32(0)) for f in ["queued", "inflight", "dead"]],
        k.if_(here(v("l")), call("ex_adopt", v("l"), v("t")), k.return_()),
        call("ex_inbox_push", v("l"), v("t")),
    )
    k.dependency(
        top,
        "ex_spawn_local",
        ["l", "frame", "resume", "destroy"],
        ["t_p_loop", "t_pv", "t_pv", "t_pv"],
        "type_void",
        call("ex_loop_check", v("l")),
        call("ex_spawn_at", v("l"), v("frame"), v("resume"), v("destroy"), k.null(), k.null(), k.null()),
    )
    # A task leaving its loop (ended or destroyed): its frame freed, its memory once no wake is in flight.
    k.dependency(
        top,
        "ex_task_gone",
        ["l", "t"],
        ["t_p_loop", "t_pv"],
        "type_void",
        let("n", task(v("t"), "all_next")),
        let("p", task(v("t"), "all_prev")),
        k.if_(not_null(v("n")), k.set(task(v("n"), "all_prev"), v("p"))),
        k.if_else(not_null(v("p")), k.set(task(v("p"), "all_next"), v("n")), k.set(lp(v("l"), "all"), v("n"))),
        free(task(v("t"), "frame")),
        incr(lp(v("l"), "live"), -1),
        k.set(task(v("t"), "dead"), i32(1)),
        k.if_(k.equal(at_load(task(v("t"), "inflight")), builder.number(0)), call("ex_task_free", v("t"))),
    )
    k.dependency(
        top,
        "ex_task_end",
        ["l", "t"],
        ["t_p_loop", "t_pv"],
        "type_void",
        k.if_(
            not_null(task(v("t"), "end")),
            builder.call(
                k.function_of(task(v("t"), "end"), "end_fn_t"),
                builder.tuple(task(v("t"), "frame"), task(v("t"), "ctx")),
            ),
        ),
        call("ex_task_gone", v("l"), v("t")),
    )
    k.dependency(
        top,
        "ex_task_abort",
        ["l", "t"],
        ["t_p_loop", "t_pv"],
        "type_void",
        builder.call(k.function_of(task(v("t"), "destroy"), "destroy_fn_t"), task(v("t"), "frame")),
        k.if_(
            not_null(task(v("t"), "abort")),
            builder.call(k.function_of(task(v("t"), "abort"), "abort_fn_t"), task(v("t"), "ctx")),
        ),
        call("ex_task_gone", v("l"), v("t")),
    )
    k.dependency(
        top,
        "ex_group_stopping",
        ["g"],
        ["t_p_group"],
        "type_void",
        at_store(grp(v("g"), "stopping"), 1),
        k.for_(
            "i",
            0,
            grp(v("g"), "count"),
            "loops",
            checked(uv("uv_async_send", lp(call("ex_loop_at", v("g"), v("i")), "async"))),
        ),
    )
    k.dependency(
        top,
        "ex_stop",
        ["g"],
        ["t_p_group"],
        "type_void",
        at_store(grp(v("g"), "stop_requested"), 1),
        call("ex_group_stopping", v("g")),
    )

    # --- operations ---
    k.dependency(
        top,
        "ex_op_new",
        ["l", "req_size"],
        ["t_p_loop", "t_usize"],
        "t_p_op",
        call("ex_loop_check", v("l")),
        let("o", as_op(malloc(sizeof("t_p_op")))),
        *[k.set(op(v("o"), f), k.null()) for f, t in OP if t == "t_pv" and f not in ("req", "loop")],
        k.set(op(v("o"), "loop"), k.cast(v("l"), "type_pointer_void")),
        k.set(op(v("o"), "req"), malloc(v("req_size"))),
        k.set(op(v("o"), "cap"), k.number(0, "type_usize")),
        k.set(op(v("o"), "off"), k.number(0, "type_usize")),
        *[k.set(op(v("o"), f), i32(0)) for f in ["done", "abandoned", "timed"]],
        k.set(op(v("o"), "result"), k.number(0, "type_i64")),
        k.return_(v("o")),
    )
    k.dependency(
        top,
        "ex_op_free",
        ["o"],
        ["t_p_op"],
        "type_void",
        free(op(v("o"), "req")),
        k.if_(not_null(op(v("o"), "aux")), free(op(v("o"), "aux"))),
        # `data` is the operation's: plain bytes, or an owned value it drops through `ddrop`
        k.if_else(
            k.is_null(op(v("o"), "ddrop")),
            k.if_(not_null(op(v("o"), "data")), free(op(v("o"), "data"))),
            builder.call(k.function_of(op(v("o"), "ddrop"), "ddrop_fn_t"), op(v("o"), "data")),
        ),
        free(k.cast(v("o"), "type_pointer_void")),
    )
    k.dependency(
        top,
        "ex_timer_closed",
        ["h"],
        ["t_pv"],
        "type_void",
        incr(lp(uv("uv_handle_get_data", v("h")), "detached"), -1),
        free(v("h")),
    )
    k.dependency(
        top,
        "ex_op_disarm",
        ["o"],
        ["t_p_op"],
        "type_void",
        let("t", op(v("o"), "timer")),
        k.if_(k.is_null(v("t")), k.return_()),
        k.set(op(v("o"), "timer"), k.null()),
        incr(lp(op_loop(v("o")), "detached"), 1),
        # (the closing timer names its loop, the operation may be gone when it closes)
        uv("uv_handle_set_data", v("t"), op(v("o"), "loop")),
        uv("uv_close", v("t"), k.function_pointer("ex_timer_closed")),
    )
    k.dependency(
        top,
        "ex_op_finish",
        ["o", "result"],
        ["t_p_op", "t_i64"],
        "type_void",
        call("ex_op_disarm", v("o")),
        # Released by its owner while pending: nobody waits, the operation goes once libuv is done with it.
        k.if_(
            k.not_equal(op(v("o"), "abandoned"), builder.number(0)),
            incr(lp(op_loop(v("o")), "detached"), -1),
            call("ex_op_free", v("o")),
            k.return_(),
        ),
        k.set(op(v("o"), "result"), v("result")),
        k.set(op(v("o"), "done"), i32(1)),
        call("ex_wake", op(v("o"), "task")),
    )
    k.dependency(
        top,
        "ex_op_done",
        ["o"],
        ["t_p_op"],
        "type_i1",
        k.if_(k.not_equal(op(v("o"), "done"), builder.number(0)), k.return_(true())),
        k.if_(k.not_equal(op(v("o"), "timed"), builder.number(0)), k.return_(true())),
        k.set(op(v("o"), "task"), lp(op_loop(v("o")), "current")),
        k.return_(false()),
    )
    k.dependency(
        top,
        "ex_op_take",
        ["o"],
        ["t_p_op"],
        "type_i64",
        k.if_(k.not_equal(op(v("o"), "done"), builder.number(0)), k.return_(op(v("o"), "result"))),
        k.return_(k.numeric_cast(kon("e_timedout"), "type_i64")),
    )
    # The deadline of an operation: past `ms` it is ready, its outcome `uv.e_timedout`, and releasing it (as awaiting
    # does) cancels what is still running.
    k.dependency(
        top,
        "ex_on_op_timer",
        ["h"],
        ["t_pv"],
        "type_void",
        let("o", as_op(uv("uv_handle_get_data", v("h")))),
        call("ex_op_disarm", v("o")),
        k.set(op(v("o"), "timed"), i32(1)),
        call("ex_wake", op(v("o"), "task")),
    )
    k.dependency(
        top,
        "ex_op_arm",
        ["o", "ms"],
        ["t_p_op", "t_u64"],
        "t_p_op",
        k.if_(k.not_equal(op(v("o"), "done"), builder.number(0)), k.return_(v("o"))),
        # a deadline already set is replaced
        call("ex_op_disarm", v("o")),
        let("h", malloc(uv("uv_handle_size", kon("handle_timer")))),
        checked(uv("uv_timer_init", lp(op_loop(v("o")), "uv"), v("h"))),
        uv("uv_handle_set_data", v("h"), k.cast(v("o"), "type_pointer_void")),
        k.set(op(v("o"), "timer"), v("h")),
        checked(uv("uv_timer_start", v("h"), k.function_pointer("ex_on_op_timer"), v("ms"), k.number(0, "type_u64"))),
        k.return_(v("o")),
    )
    k.dependency(
        top,
        "ex_op_release",
        ["o"],
        ["t_p_op"],
        "type_void",
        call("ex_op_disarm", v("o")),
        k.if_(k.not_equal(op(v("o"), "done"), builder.number(0)), call("ex_op_free", v("o")), k.return_()),
        k.set(op(v("o"), "abandoned"), i32(1)),
        incr(lp(op_loop(v("o")), "detached"), 1),
        let("c", op(v("o"), "cancel")),
        k.if_(
            not_null(v("c")),
            k.set(op(v("o"), "cancel"), k.null()),
            builder.call(k.function_of(v("c"), "cancel_fn_t"), v("o")),
        ),
    )

    # --- stdout: blocking writes of fd 1 on the thread pool (`uv_fs_write`), one in flight at a time per loop
    # (`out_cur`), the rest queued in order (`out_head`/`out_tail`, `o.next`); a short write continues from where it
    # stopped (`o.off` of `o.cap`). The completion callback resubmits, so the write stores its address (`out_cb`) for
    # the submit. ---
    k.dependency(
        top,
        "ex_stdout_submit",
        ["o"],
        ["t_p_op"],
        "type_i32",
        k.set(lp(op_loop(v("o")), "out_cur"), k.cast(v("o"), "type_pointer_void")),
        let("b", k.cast(op(v("o"), "aux"), "t_p_uv_buf")),
        k.set(k.field(v("b"), "base"), k.add(k.cast(op(v("o"), "data"), "type_pointer_u8"), op(v("o"), "off"))),
        k.set(k.field(v("b"), "len"), k.subtract(op(v("o"), "cap"), op(v("o"), "off"))),
        let(
            "st",
            uv(
                "uv_fs_write",
                lp(op_loop(v("o")), "uv"),
                op(v("o"), "req"),
                i32(1),
                v("b"),
                k.number(1, "type_u32"),
                k.number(-1, "type_i64"),
                lp(op_loop(v("o")), "out_cb"),
            ),
        ),
        k.if_(
            k.less(v("st"), builder.number(0)),
            uv("uv_fs_req_cleanup", op(v("o"), "req")),
            k.set(lp(op_loop(v("o")), "out_cur"), k.null()),
        ),
        k.return_(v("st")),
    )
    k.dependency(
        top,
        "ex_stdout_pump",
        ["l"],
        ["t_p_loop"],
        "type_void",
        k.loop(
            "pump",
            k.if_(not_null(lp(v("l"), "out_cur")), k.break_("pump")),
            let("n", lp(v("l"), "out_head")),
            k.if_(k.is_null(v("n")), k.break_("pump")),
            k.set(lp(v("l"), "out_head"), op(as_op(v("n")), "next")),
            k.if_(k.is_null(lp(v("l"), "out_head")), k.set(lp(v("l"), "out_tail"), k.null())),
            let("st", call("ex_stdout_submit", as_op(v("n")))),
            k.if_(
                k.less(v("st"), builder.number(0)),
                call("ex_op_finish", as_op(v("n")), k.numeric_cast(v("st"), "type_i64")),
            ),
        ),
    )
    k.dependency(
        top,
        "ex_on_stdout",
        ["req"],
        ["t_pv"],
        "type_void",
        let("r", k.numeric_cast(uv("uv_fs_get_result", v("req")), "type_i64")),
        uv("uv_fs_req_cleanup", v("req")),
        let("o", as_op(uv("uv_req_get_data", v("req")))),
        # (the loop read before the finish: an abandoned operation is freed by it)
        let("l", op_loop(v("o"))),
        k.set(lp(v("l"), "out_cur"), k.null()),
        k.if_else(
            k.less(v("r"), builder.number(0)),
            call("ex_op_finish", v("o"), v("r")),
            seq(
                k.set(op(v("o"), "off"), k.add(op(v("o"), "off"), k.wrap(v("r"), "type_usize"))),
                k.if_else(
                    k.less(op(v("o"), "off"), op(v("o"), "cap")),
                    seq(
                        let("st", call("ex_stdout_submit", v("o"))),
                        k.if_(
                            k.less(v("st"), builder.number(0)),
                            call("ex_op_finish", v("o"), k.numeric_cast(v("st"), "type_i64")),
                        ),
                    ),
                    call("ex_op_finish", v("o"), k.numeric_cast(op(v("o"), "cap"), "type_i64")),
                ),
            ),
        ),
        call("ex_stdout_pump", v("l")),
    )
    # Released while queued: it leaves the queue; in flight, the write runs on and frees it.
    k.dependency(
        top,
        "ex_stdout_cancel",
        ["o"],
        ["t_p_op"],
        "type_void",
        k.if_(k.equal(k.to_integer(lp(op_loop(v("o")), "out_cur")), k.to_integer(v("o"))), k.return_()),
        let("prev", k.null()),
        let("cur", lp(op_loop(v("o")), "out_head")),
        k.loop(
            "unlink",
            k.if_(k.is_null(v("cur")), k.break_("unlink")),
            k.if_(
                k.equal(k.to_integer(v("cur")), k.to_integer(v("o"))),
                k.if_else(
                    k.is_null(v("prev")),
                    k.set(lp(op_loop(v("o")), "out_head"), op(v("o"), "next")),
                    k.set(op(as_op(v("prev")), "next"), op(v("o"), "next")),
                ),
                k.if_(
                    k.equal(k.to_integer(lp(op_loop(v("o")), "out_tail")), k.to_integer(v("o"))),
                    k.set(lp(op_loop(v("o")), "out_tail"), v("prev")),
                ),
                k.break_("unlink"),
            ),
            k.set(v("prev"), v("cur")),
            k.set(v("cur"), op(as_op(v("cur")), "next")),
        ),
        call("ex_op_finish", v("o"), k.numeric_cast(kon("e_canceled"), "type_i64")),
    )
    k.dependency(
        top,
        "ex_stdout_raw",
        ["l", "data", "len"],
        ["t_p_loop", "t_pu8", "t_usize"],
        "t_p_op",
        k.set(lp(v("l"), "out_cb"), k.function_pointer("ex_on_stdout")),
        let("o", call("ex_op_new", v("l"), uv("uv_req_size", kon("req_fs")))),
        let("copy", malloc(v("len"))),
        c("memcpy", v("copy"), k.cast(v("data"), "type_pointer_void"), v("len")),
        k.set(op(v("o"), "data"), v("copy")),
        let("b", k.cast(malloc(sizeof("t_p_uv_buf")), "t_p_uv_buf")),
        k.set(op(v("o"), "aux"), k.cast(v("b"), "type_pointer_void")),
        k.set(k.field(v("b"), "base"), k.cast(v("copy"), "type_pointer_u8")),
        k.set(k.field(v("b"), "len"), v("len")),
        k.set(op(v("o"), "cap"), v("len")),
        uv("uv_req_set_data", op(v("o"), "req"), k.cast(v("o"), "type_pointer_void")),
        k.set(op(v("o"), "cancel"), k.function_pointer("ex_stdout_cancel")),
        k.if_else(
            k.is_null(lp(op_loop(v("o")), "out_tail")),
            k.set(lp(op_loop(v("o")), "out_head"), k.cast(v("o"), "type_pointer_void")),
            k.set(op(as_op(lp(op_loop(v("o")), "out_tail")), "next"), k.cast(v("o"), "type_pointer_void")),
        ),
        k.set(lp(op_loop(v("o")), "out_tail"), k.cast(v("o"), "type_pointer_void")),
        call("ex_stdout_pump", v("l")),
        k.return_(v("o")),
    )

    # --- running ---
    k.dependency(
        top,
        "ex_settle",
        ["l"],
        ["t_p_loop"],
        "type_void",
        k.loop(
            "settle",
            k.if_(
                k.and_(k.equal(lp(v("l"), "detached"), builder.number(0)), k.is_null(lp(v("l"), "out_cur"))),
                k.break_("settle"),
            ),
            k.if_(k.equal(uv("uv_run", lp(v("l"), "uv"), kon("run_once")), builder.number(0)), k.break_("settle")),
        ),
    )
    k.dependency(
        top,
        "ex_run_loop",
        ["l"],
        ["t_p_loop"],
        "type_void",
        let("g", k.cast(lp(v("l"), "group"), "t_p_group")),
        k.set(lp(v("l"), "running"), i32(1)),
        k.loop(
            "run",
            k.loop(
                "drain",
                let("t", lp(v("l"), "head")),
                k.if_(k.is_null(v("t")), k.break_("drain")),
                k.set(lp(v("l"), "head"), task(v("t"), "next")),
                k.if_(k.is_null(lp(v("l"), "head")), k.set(lp(v("l"), "tail"), k.null())),
                k.set(task(v("t"), "queued"), i32(0)),
                k.set(lp(v("l"), "current"), v("t")),
                let(
                    "done",
                    builder.call(k.function_of(task(v("t"), "resume"), "resume_function_type"), task(v("t"), "frame")),
                ),
                k.set(lp(v("l"), "current"), k.null()),
                k.if_(v("done"), call("ex_task_end", v("l"), v("t"))),
            ),
            k.if_(k.not_equal(at_load(grp(v("g"), "stopping")), builder.number(0)), k.break_("run")),
            let("active", uv("uv_run", lp(v("l"), "uv"), kon("run_once"))),
            k.if_(not_null(lp(v("l"), "head")), k.continue_("run")),
            k.if_(k.not_equal(v("active"), builder.number(0)), k.continue_("run")),
            # Nothing to do here: the last loop to find that, with no inbox message in flight, ends the group (the
            # remaining tasks wait for what never comes); any other waits for its inbox.
            lock(grp(v("g"), "mutex")),
            incr(grp(v("g"), "waiting"), 1),
            let(
                "all_waiting",
                k.and_(
                    k.equal(grp(v("g"), "waiting"), grp(v("g"), "count")),
                    k.equal(at_load(grp(v("g"), "pending")), builder.number(0)),
                ),
            ),
            unlock(grp(v("g"), "mutex")),
            k.if_(v("all_waiting"), call("ex_group_stopping", v("g")), k.break_("run")),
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
            k.greater(lp(v("l"), "live"), builder.number(0)),
            k.set(lp(v("l"), "stopping"), i32(1)),
            k.loop(
                "teardown",
                let("t", lp(v("l"), "all")),
                k.if_(k.is_null(v("t")), k.break_("teardown")),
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
    k.dependency(
        top,
        "ex_thread_main",
        ["arg"],
        ["t_pv"],
        "type_void",
        tid_store(k.cast(v("arg"), "t_p_loop"), uv("uv_thread_self", builder.tuple())),
        call("ex_run_loop", k.cast(v("arg"), "t_p_loop")),
        # (the thread's id may be reused by a later thread: the loop is nobody's again)
        tid_store(k.cast(v("arg"), "t_p_loop"), k.number(0, "type_usize")),
    )
    k.dependency(
        top,
        "ex_run",
        ["g"],
        ["t_p_group"],
        "type_i32",
        # from inside a task, while running, or from a thread other than the group's: a bug
        k.if_(k.not_equal(grp(v("g"), "running"), builder.number(0)), trap()),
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
            checked(
                uv(
                    "uv_thread_create",
                    lp(v("l"), "thread"),
                    k.function_pointer("ex_thread_main"),
                    k.cast(v("l"), "type_pointer_void"),
                )
            ),
        ),
        call("ex_run_loop", call("ex_loop_at", v("g"), i32(0))),
        let("stuck", i32(0)),
        k.for_(
            "j",
            0,
            grp(v("g"), "count"),
            "join",
            let("l", call("ex_loop_at", v("g"), v("j"))),
            k.if_(k.greater(v("j"), builder.number(0)), checked(uv("uv_thread_join", lp(v("l"), "thread")))),
            k.set(v("stuck"), k.add(v("stuck"), lp(v("l"), "stuck"))),
        ),
        k.if_(k.not_equal(at_load(grp(v("g"), "stop_requested")), builder.number(0)), k.set(v("stuck"), i32(0))),
        k.set(grp(v("g"), "running"), i32(0)),
        k.return_(v("stuck")),
    )
    k.dependency(
        top,
        "ex_teardown",
        ["g"],
        ["t_p_group"],
        "type_void",
        k.if_(k.not_equal(grp(v("g"), "running"), builder.number(0)), trap()),
        k.if_(k.not_equal(at_load(grp(v("g"), "handles")), builder.number(0)), trap()),
        k.for_(
            "i",
            0,
            grp(v("g"), "count"),
            "close",
            let("l", call("ex_loop_at", v("g"), v("i"))),
            k.if_(k.not_equal(lp(v("l"), "live"), builder.number(0)), trap()),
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
        free(k.cast(v("g"), "type_pointer_void")),
        uv("uv_library_shutdown", builder.tuple()),
    )

    # --- channels ---
    k.dependency(
        top,
        "ex_chan_new",
        ["elem_size"],
        ["t_usize"],
        "t_p_chan",
        let("ch", k.cast(malloc(sizeof("t_p_chan")), "t_p_chan")),
        k.set(chan(v("ch"), "mutex"), malloc(k.number(kon("mutex_size"), "type_usize"))),
        checked(uv("uv_mutex_init", chan(v("ch"), "mutex"))),
        *[k.set(chan(v("ch"), f), k.null()) for f in ["head", "tail", "waiter"]],
        k.set(chan(v("ch"), "element_size"), v("element_size")),
        # the receiver alone holds it: senders are added (a channel with no sender reads as closed)
        k.set(chan(v("ch"), "senders"), i32(0)),
        k.set(chan(v("ch"), "refs"), i32(1)),
        k.set(chan(v("ch"), "receiver"), i32(1)),
        k.return_(v("ch")),
    )
    k.dependency(
        top,
        "ex_chan_node_new",
        ["ch"],
        ["t_p_chan"],
        "type_pointer_void",
        let("n", malloc(k.add(k.number(NODE_HEADER, "type_usize"), chan(v("ch"), "element_size")))),
        k.set(k.field(k.cast(v("n"), "t_p_recv"), "chan"), k.null()),
        k.set(k.field(k.cast(v("n"), "t_p_recv"), "task"), k.null()),
        k.return_(v("n")),
    )

    # (a node's header is read as a `recv` struct: two pointers, the first the next node)
    def node_next(n):
        return k.field(k.cast(n, "t_p_recv"), "chan")

    k.dependency(
        top,
        "ex_chan_node_elem",
        ["n"],
        ["t_pv"],
        "type_pointer_void",
        k.return_(
            k.cast(k.add(k.cast(v("n"), "type_pointer_u8"), k.number(NODE_HEADER, "type_usize")), "type_pointer_void")
        ),
    )
    k.dependency(top, "ex_chan_node_free", ["n"], ["t_pv"], "type_void", free(v("n")))
    k.dependency(
        top,
        "ex_chan_wake_waiter",
        ["ch"],
        ["t_p_chan"],
        "type_void",
        let("w", chan(v("ch"), "waiter")),
        k.if_(k.is_null(v("w")), k.return_()),
        k.set(chan(v("ch"), "waiter"), k.null()),
        call("ex_wake", v("w")),
    )
    k.dependency(
        top,
        "ex_chan_push",
        ["ch", "n"],
        ["t_p_chan", "t_pv"],
        "type_i32",
        lock(chan(v("ch"), "mutex")),
        k.if_(
            k.equal(chan(v("ch"), "receiver"), builder.number(0)),
            unlock(chan(v("ch"), "mutex")),
            k.return_(k.number(kon("e_canceled"), "type_i32")),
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
        k.return_(i32(0)),
    )
    k.dependency(
        top,
        "ex_chan_pop",
        ["ch"],
        ["t_p_chan"],
        "type_pointer_void",
        lock(chan(v("ch"), "mutex")),
        let("n", chan(v("ch"), "head")),
        k.if_(
            not_null(v("n")),
            k.set(chan(v("ch"), "head"), node_next(v("n"))),
            k.if_(k.is_null(chan(v("ch"), "head")), k.set(chan(v("ch"), "tail"), k.null())),
        ),
        unlock(chan(v("ch"), "mutex")),
        k.return_(v("n")),
    )
    k.dependency(
        top,
        "ex_chan_sender_add",
        ["ch"],
        ["t_p_chan"],
        "type_void",
        at_add(chan(v("ch"), "senders"), 1),
        at_add(chan(v("ch"), "refs"), 1),
    )
    k.dependency(
        top,
        "ex_chan_release",
        ["ch"],
        ["t_p_chan"],
        "type_void",
        k.if_(k.not_equal(at_sub(chan(v("ch"), "refs"), 1), builder.number(1)), k.return_()),
        uv("uv_mutex_destroy", chan(v("ch"), "mutex")),
        free(chan(v("ch"), "mutex")),
        free(k.cast(v("ch"), "type_pointer_void")),
    )
    k.dependency(
        top,
        "ex_chan_sender_release",
        ["ch"],
        ["t_p_chan"],
        "type_void",
        k.if_(
            k.equal(at_sub(chan(v("ch"), "senders"), 1), builder.number(1)),
            lock(chan(v("ch"), "mutex")),
            call("ex_chan_wake_waiter", v("ch")),
            unlock(chan(v("ch"), "mutex")),
        ),
        call("ex_chan_release", v("ch")),
    )
    k.dependency(
        top,
        "ex_chan_receiver_close",
        ["ch"],
        ["t_p_chan"],
        "type_void",
        lock(chan(v("ch"), "mutex")),
        k.set(chan(v("ch"), "receiver"), i32(0)),
        unlock(chan(v("ch"), "mutex")),
    )
    k.dependency(
        top,
        "ex_recv_new",
        ["ch"],
        ["t_p_chan"],
        "t_p_recv",
        let("r", k.cast(malloc(sizeof("t_p_recv")), "t_p_recv")),
        k.set(k.field(v("r"), "chan"), k.cast(v("ch"), "type_pointer_void")),
        k.set(k.field(v("r"), "task"), k.null()),
        k.set(k.field(v("r"), "buf"), malloc(chan(v("ch"), "element_size"))),
        k.return_(v("r")),
    )
    k.dependency(
        top,
        "ex_recv_ready",
        ["l", "r"],
        ["t_p_loop", "t_p_recv"],
        "type_i1",
        call("ex_loop_check", v("l")),
        let("ch", k.cast(k.field(v("r"), "chan"), "t_p_chan")),
        lock(chan(v("ch"), "mutex")),
        let(
            "ready",
            k.or_(not_null(chan(v("ch"), "head")), k.equal(at_load(chan(v("ch"), "senders")), builder.number(0))),
        ),
        k.if_else(
            v("ready"),
            seq(k.set(chan(v("ch"), "waiter"), k.null()), k.set(k.field(v("r"), "task"), k.null())),
            seq(
                k.set(k.field(v("r"), "task"), lp(v("l"), "current")),
                k.set(chan(v("ch"), "waiter"), lp(v("l"), "current")),
            ),
        ),
        unlock(chan(v("ch"), "mutex")),
        k.return_(v("ready")),
    )
    k.dependency(
        top,
        "ex_recv_take",
        ["r"],
        ["t_p_recv"],
        "type_pointer_void",
        let("ch", k.cast(k.field(v("r"), "chan"), "t_p_chan")),
        let("n", call("ex_chan_pop", v("ch"))),
        k.if_(k.is_null(v("n")), k.return_(k.null())),
        c("memcpy", k.field(v("r"), "buf"), call("ex_chan_node_elem", v("n")), chan(v("ch"), "element_size")),
        call("ex_chan_node_free", v("n")),
        k.return_(k.field(v("r"), "buf")),
    )
    k.dependency(
        top,
        "ex_recv_free",
        ["r"],
        ["t_p_recv"],
        "type_void",
        let("ch", k.cast(k.field(v("r"), "chan"), "t_p_chan")),
        k.if_(
            not_null(k.field(v("r"), "task")),
            lock(chan(v("ch"), "mutex")),
            k.if_(
                k.equal(k.to_integer(chan(v("ch"), "waiter")), k.to_integer(k.field(v("r"), "task"))),
                k.set(chan(v("ch"), "waiter"), k.null()),
            ),
            unlock(chan(v("ch"), "mutex")),
        ),
        free(k.field(v("r"), "buf")),
        free(k.cast(v("r"), "type_pointer_void")),
    )
    return library(builder, top, TYPE_EXPORTS, FN_EXPORTS)
