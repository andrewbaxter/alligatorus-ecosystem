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
CHANNEL = [
    ("mutex", "t_pv"),
    ("head", "t_pv"),
    ("tail", "t_pv"),
    ("waiter", "t_pv"),
    ("elem_size", "t_usize"),
    ("senders", "t_i32"),
    ("refs", "t_i32"),
    ("receiver", "t_i32"),
]
RECEIVE = [("chan", "t_pv"), ("task", "t_pv"), ("buf", "t_pv")]
STRUCTS = [("task", TASK), ("loop", LOOP), ("group", GROUP), ("op", OP), ("chan", CHANNEL), ("recv", RECEIVE)]

# What the module exports: the struct types and their pointers, the function types the typed layer casts callbacks
# to, and the dependencies.
TYPE_EXPORTS = [f"t_{name}" for name, _ in STRUCTS] + [f"t_p_{name}" for name, _ in STRUCTS]
TYPE_EXPORTS += ["resume_fn_t", "destroy_fn_t", "cancel_fn_t", "ddrop_fn_t", "end_fn_t", "abort_fn_t"]
FUNCTION_EXPORTS = [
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
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("uv", builder.import_local("uv", "libuv_1_52.atz")))
    top.append(builder.let("c", builder.import_local("libc", "libc_hosted.atz")))
    top.append(builder.let("libc_linux", builder.import_local("libc_linux", "libc_linux.atz")))
    top.append(builder.let("t_uv_buf", builder.field(builder.use("uv"), "uv_buf")))
    top.append(builder.let("t_p_uv_buf", builder.field(builder.use("uv"), "pointer_uv_buf")))
    top.append(builder.let("type_pointer_i32", kit.pointer_type("type_i32")))
    top.append(builder.let("t_pusize", kit.pointer_type("type_usize")))
    for name, fields in STRUCTS:
        top.append(builder.let("t_" + name, kit.struct_type("uv_exec." + name, fields)))
        top.append(builder.let("t_p_" + name, kit.pointer_type("t_" + name)))
    top.append(builder.let("resume_function_type", kit.function_type(["t_pv"], "type_i1")))
    top.append(builder.let("destroy_fn_t", kit.function_type(["t_pv"], "type_void")))
    top.append(builder.let("cancel_fn_t", kit.function_type(["t_p_op"], "type_void")))
    top.append(builder.let("ddrop_fn_t", kit.function_type(["t_pv"], "type_void")))
    top.append(builder.let("end_fn_t", kit.function_type(["t_pv", "t_pv"], "type_void")))
    top.append(builder.let("abort_fn_t", kit.function_type(["t_pv"], "type_void")))
    # whether the standard descriptors were held (the first group's making does it, once per process)
    kit.global_zeroed(top, "ex_stdio_held", "type_i32")
    # the atomic counters: a task's wakes in flight, a group's inbox messages in flight, a channel's senders and
    # handles (each read on one thread and changed on others)
    kit.atomic(top, "at_add", "rmw", ["t_pi32", "t_i32"], "type_i32", operation="add")
    kit.atomic(top, "at_sub", "rmw", ["t_pi32", "t_i32"], "type_i32", operation="sub")
    kit.atomic(top, "at_load", "load", ["t_pi32"], "type_i32", ordering="acquire")
    kit.atomic(top, "at_store", "store", ["t_pi32", "t_i32"], "type_void", ordering="release")
    # a loop's thread id: stored by the thread that runs the loop, read by any thread deciding whether it is that one
    kit.atomic(top, "at_load_tid", "load", ["t_pusize"], "type_usize", ordering="acquire")
    kit.atomic(top, "at_store_tid", "store", ["t_pusize", "t_usize"], "type_void", ordering="release")
    kit.text(top, "s_dev_null", "/dev/null")

    use = builder.use
    let = builder.let
    sequence = builder.sequence

    def uv(name, *arguments):
        return kit.library_call("uv", name, *arguments)

    def libc_call(name, *arguments):
        return kit.library_call("c", name, *arguments)

    def uv_constant(name):
        return kit.lower_field("uv", name)

    def call(function, *arguments):
        return kit.call(function, *arguments) if arguments else kit.call(function, builder.tuple())

    def i32(value):
        return kit.number(value, "type_i32")

    def true():
        return builder.module_builder.as_(builder.boolean(True), kit.lower_use("type_i1"))

    def false():
        return builder.module_builder.as_(builder.boolean(False), kit.lower_use("type_i1"))

    def trap():
        return builder.call(kit.lower_field("llvm", "trap"), builder.tuple())

    def checked(status):
        """A libuv status with nowhere to go: a failure (a handle on a live loop that does not initialize, a thread
        that does not start) is a bug, so it traps."""
        return kit.if_(kit.less(status, builder.number(0)), trap())

    def allocate(size):
        return builder.module_builder.labeled(
            "alloc",
            sequence(
                let("__p", libc_call("malloc", size)),
                kit.if_(kit.is_null(use("__p")), trap()),
                builder.module_builder.return_to("alloc", use("__p")),
            ),
        )

    def free(pointer):
        return libc_call("free", pointer)

    def size_of(pointer_type):
        return kit.size_of(kit.lower_use(pointer_type))

    def increment(place, by):
        return kit.set(place, kit.add(place, builder.number(by)))

    def not_null(pointer):
        return builder.not_(kit.is_null(pointer))

    def address(place, pointer_type="t_pi32"):
        """The address of the field place `place` (an atomic operand), as the pointer type binding `ptr_ty`."""
        return kit.cast_to(
            builder.call(
                kit.lower_field("llvm", "address_of"),
                builder.record(entry("value", place), entry("to", kit.lower_use("type_pointer_void"))),
            ),
            kit.lower_use(pointer_type),
        )

    def at_add(place, amount):
        return call("at_add", address(place), i32(amount))

    def at_sub(place, amount):
        return call("at_sub", address(place), i32(amount))

    def at_load(place):
        return call("at_load", address(place))

    def at_store(place, value):
        return call("at_store", address(place), i32(value))

    def thread_id_load(loop):
        return call("at_load_tid", address(loop_field(loop, "tid"), "t_pusize"))

    def thread_id_store(loop, value):
        return call("at_store_tid", address(loop_field(loop, "tid"), "t_pusize"), value)

    def task(pointer, name):
        return kit.field(kit.cast(pointer, "t_p_task"), name)

    def loop_field(loop, name):
        return kit.field(kit.cast(loop, "t_p_loop"), name)

    def group_field(group, name):
        return kit.field(kit.cast(group, "t_p_group"), name)

    def channel_field(channel, name):
        return kit.field(kit.cast(channel, "t_p_chan"), name)

    operation_field = kit.field

    def as_operation(pointer):
        return kit.cast(pointer, "t_p_op")

    def lock(mutex):
        return uv("uv_mutex_lock", mutex)

    def unlock(mutex):
        return uv("uv_mutex_unlock", mutex)

    def here(loop):
        """Whether the calling thread is the loop `l`'s: its recorded thread id (0 while no thread runs it: a loop
        of a thread not yet started, or whose run ended, is nobody's, so it is reached through its inbox)."""
        return kit.equal(thread_id_load(loop), uv("uv_thread_self", builder.tuple()))

    def operation_loop(operation):
        return kit.cast(operation_field(operation, "loop"), "t_p_loop")

    # --- tasks: the ready list, the inbox (what another thread hands a loop) ---
    kit.dependency(
        top,
        "ex_wake_local",
        ["l", "t"],
        ["t_p_loop", "t_pv"],
        "type_void",
        kit.if_(kit.is_null(use("t")), kit.return_()),
        # tasks being destroyed, and dead ones, are not run again
        kit.if_(kit.not_equal(loop_field(use("l"), "stopping"), builder.number(0)), kit.return_()),
        kit.if_(kit.not_equal(task(use("t"), "dead"), builder.number(0)), kit.return_()),
        kit.if_(kit.not_equal(task(use("t"), "queued"), builder.number(0)), kit.return_()),
        kit.set(task(use("t"), "queued"), i32(1)),
        kit.set(task(use("t"), "next"), kit.null()),
        kit.if_else(
            kit.is_null(loop_field(use("l"), "tail")),
            kit.set(loop_field(use("l"), "head"), use("t")),
            kit.set(task(loop_field(use("l"), "tail"), "next"), use("t")),
        ),
        kit.set(loop_field(use("l"), "tail"), use("t")),
    )
    # A message for the loop `l`: a task (fresh, or woken from another thread), counted as pending for the group until
    # the loop drains it.
    kit.dependency(
        top,
        "ex_inbox_push",
        ["l", "t"],
        ["t_p_loop", "t_pv"],
        "type_void",
        at_add(group_field(loop_field(use("l"), "group"), "pending"), 1),
        lock(loop_field(use("l"), "inbox_mutex")),
        kit.set(task(use("t"), "inbox_next"), kit.null()),
        kit.if_else(
            kit.is_null(loop_field(use("l"), "inbox_tail")),
            kit.set(loop_field(use("l"), "inbox_head"), use("t")),
            kit.set(task(loop_field(use("l"), "inbox_tail"), "inbox_next"), use("t")),
        ),
        kit.set(loop_field(use("l"), "inbox_tail"), use("t")),
        unlock(loop_field(use("l"), "inbox_mutex")),
        checked(uv("uv_async_send", loop_field(use("l"), "async"))),
    )
    kit.dependency(
        top,
        "ex_adopt",
        ["l", "t"],
        ["t_p_loop", "t_pv"],
        "type_void",
        kit.set(task(use("t"), "loop"), kit.cast(use("l"), "type_pointer_void")),
        kit.set(task(use("t"), "all_prev"), kit.null()),
        kit.set(task(use("t"), "all_next"), loop_field(use("l"), "all")),
        kit.if_(
            not_null(loop_field(use("l"), "all")), kit.set(task(loop_field(use("l"), "all"), "all_prev"), use("t"))
        ),
        kit.set(loop_field(use("l"), "all"), use("t")),
        increment(loop_field(use("l"), "live"), 1),
        call("ex_wake_local", use("l"), use("t")),
    )
    kit.dependency(
        top,
        "ex_task_free",
        ["t"],
        ["t_pv"],
        "type_void",
        free(use("t")),
    )
    # A fresh task that arrived once its loop's run ended (spawned after a stop): destroyed unrun, as the tasks left
    # at the end are.
    kit.dependency(
        top,
        "ex_task_discard",
        ["t"],
        ["t_pv"],
        "type_void",
        builder.call(kit.function_of(task(use("t"), "destroy"), "destroy_fn_t"), task(use("t"), "frame")),
        kit.if_(
            not_null(task(use("t"), "abort")),
            builder.call(kit.function_of(task(use("t"), "abort"), "abort_fn_t"), task(use("t"), "ctx")),
        ),
        free(task(use("t"), "frame")),
        call("ex_task_free", use("t")),
    )
    kit.dependency(
        top,
        "ex_inbox_drain",
        ["l", "running"],
        ["t_p_loop", "t_i1"],
        "type_void",
        lock(loop_field(use("l"), "inbox_mutex")),
        let("t", loop_field(use("l"), "inbox_head")),
        kit.set(loop_field(use("l"), "inbox_head"), kit.null()),
        kit.set(loop_field(use("l"), "inbox_tail"), kit.null()),
        unlock(loop_field(use("l"), "inbox_mutex")),
        kit.loop(
            "drain",
            kit.if_(kit.is_null(use("t")), kit.break_("drain")),
            let("n", task(use("t"), "inbox_next")),
            kit.if_else(
                kit.is_null(task(use("t"), "loop")),
                kit.if_else(use("running"), call("ex_adopt", use("l"), use("t")), call("ex_task_discard", use("t"))),
                sequence(
                    let("was", at_sub(task(use("t"), "inflight"), 1)),
                    kit.if_else(
                        kit.not_equal(task(use("t"), "dead"), builder.number(0)),
                        kit.if_(kit.equal(use("was"), builder.number(1)), call("ex_task_free", use("t"))),
                        call("ex_wake_local", use("l"), use("t")),
                    ),
                ),
            ),
            at_sub(group_field(loop_field(use("l"), "group"), "pending"), 1),
            kit.set(use("t"), use("n")),
        ),
    )
    kit.dependency(
        top,
        "ex_on_async",
        ["h"],
        ["t_pv"],
        "type_void",
        call("ex_inbox_drain", kit.cast(uv("uv_handle_get_data", use("h")), "t_p_loop"), true()),
    )
    # --- the current loop ---
    kit.dependency(
        top,
        "ex_loop_at",
        ["g", "i"],
        ["t_p_group", "t_i32"],
        "t_p_loop",
        kit.if_(
            kit.or_(kit.less(use("i"), builder.number(0)), kit.greater_equal(use("i"), group_field(use("g"), "count"))),
            trap(),
        ),
        kit.return_(kit.add(kit.cast(group_field(use("g"), "loops"), "t_p_loop"), use("i"))),
    )
    kit.dependency(
        top,
        "ex_stdio_hold",
        [],
        [],
        "type_void",
        *[
            kit.if_(
                kit.less(kit.library_call("libc_linux", "fcntl", i32(descriptor), i32(F_GETFD)), builder.number(0)),
                kit.if_(
                    kit.not_equal(
                        libc_call("open", kit.c_string("s_dev_null"), i32(O_WRONLY if descriptor == 0 else O_RDONLY)),
                        builder.number(descriptor),
                    ),
                    trap(),
                ),
            )
            for descriptor in range(3)
        ],
    )
    kit.dependency(
        top,
        "ex_loop_init",
        ["l", "g", "i"],
        ["t_p_loop", "t_p_group", "t_i32"],
        "type_void",
        *[
            kit.set(loop_field(use("l"), field_name), kit.null())
            for field_name, field_type in LOOP
            if field_type == "t_pv"
        ],
        *[
            kit.set(loop_field(use("l"), field_name), i32(0))
            for field_name, field_type in LOOP
            if field_type == "t_i32"
        ],
        # loop 0 is the group's thread's from the start; the others are their threads' once those run (`ex_thread_main`)
        kit.set(loop_field(use("l"), "tid"), kit.number(0, "type_usize")),
        kit.if_(
            kit.equal(use("i"), builder.number(0)),
            kit.set(loop_field(use("l"), "tid"), uv("uv_thread_self", builder.tuple())),
        ),
        kit.set(loop_field(use("l"), "group"), kit.cast(use("g"), "type_pointer_void")),
        kit.set(loop_field(use("l"), "index"), use("i")),
        kit.set(loop_field(use("l"), "uv"), allocate(uv("uv_loop_size", builder.tuple()))),
        checked(uv("uv_loop_init", loop_field(use("l"), "uv"))),
        kit.set(loop_field(use("l"), "inbox_mutex"), allocate(kit.number(uv_constant("mutex_size"), "type_usize"))),
        checked(uv("uv_mutex_init", loop_field(use("l"), "inbox_mutex"))),
        kit.set(loop_field(use("l"), "async"), allocate(uv("uv_handle_size", uv_constant("handle_async")))),
        checked(
            uv(
                "uv_async_init",
                loop_field(use("l"), "uv"),
                loop_field(use("l"), "async"),
                kit.function_pointer("ex_on_async"),
            )
        ),
        uv("uv_handle_set_data", loop_field(use("l"), "async"), kit.cast(use("l"), "type_pointer_void")),
        # the inbox's wakeup keeps no idle loop alive: `uv_run` returns when nothing else is pending
        uv("uv_unref", loop_field(use("l"), "async")),
        kit.set(loop_field(use("l"), "thread"), allocate(kit.number(uv_constant("thread_size"), "type_usize"))),
    )
    kit.dependency(
        top,
        "ex_group_new",
        ["n"],
        ["t_i32"],
        "t_p_group",
        kit.if_(kit.less(use("n"), builder.number(1)), trap()),
        kit.if_(
            kit.equal(
                call(
                    "at_add",
                    kit.cast_to(kit.global_pointer("ex_stdio_held"), kit.lower_use("type_pointer_i32")),
                    i32(1),
                ),
                builder.number(0),
            ),
            call("ex_stdio_hold"),
        ),
        let("g", kit.cast(allocate(size_of("t_p_group")), "t_p_group")),
        kit.set(group_field(use("g"), "count"), use("n")),
        *[
            kit.set(group_field(use("g"), field_name), i32(0))
            for field_name in ["waiting", "pending", "stopping", "stop_requested", "running", "handles"]
        ],
        kit.set(group_field(use("g"), "mutex"), allocate(kit.number(uv_constant("mutex_size"), "type_usize"))),
        checked(uv("uv_mutex_init", group_field(use("g"), "mutex"))),
        kit.set(
            group_field(use("g"), "loops"),
            allocate(kit.multiply(size_of("t_p_loop"), kit.numeric_cast(use("n"), "type_usize"))),
        ),
        kit.for_(
            "i", 0, use("n"), "loops", call("ex_loop_init", call("ex_loop_at", use("g"), use("i")), use("g"), use("i"))
        ),
        kit.return_(use("g")),
    )
    # A loop used from a thread that is not its own: a bug.
    kit.dependency(
        top, "ex_loop_check", ["l"], ["t_p_loop"], "type_void", kit.if_(builder.not_(here(use("l"))), trap())
    )
    kit.dependency(top, "ex_loop_uv", ["l"], ["t_p_loop"], "type_pointer_void", kit.return_(loop_field(use("l"), "uv")))
    kit.dependency(
        top,
        "ex_now",
        ["l"],
        ["t_p_loop"],
        "type_u64",
        call("ex_loop_check", use("l")),
        kit.return_(uv("uv_now", loop_field(use("l"), "uv"))),
    )
    # The handles the typed layer hands out for a loop are counted on its group (any thread's): a group torn down
    # while one is held is a bug.
    kit.dependency(
        top,
        "ex_loop_hold",
        ["l"],
        ["t_p_loop"],
        "type_void",
        at_add(group_field(loop_field(use("l"), "group"), "handles"), 1),
    )
    kit.dependency(
        top,
        "ex_loop_release",
        ["l"],
        ["t_p_loop"],
        "type_void",
        at_sub(group_field(loop_field(use("l"), "group"), "handles"), 1),
    )

    # --- waking a task: on its own thread the ready list, from another its loop's inbox ---
    kit.dependency(
        top,
        "ex_wake",
        ["t"],
        ["t_pv"],
        "type_void",
        kit.if_(kit.is_null(use("t")), kit.return_()),
        let("l", kit.cast(task(use("t"), "loop"), "t_p_loop")),
        kit.if_(here(use("l")), call("ex_wake_local", use("l"), use("t")), kit.return_()),
        at_add(task(use("t"), "inflight"), 1),
        call("ex_inbox_push", use("l"), use("t")),
    )
    # --- spawning and ending tasks ---
    kit.dependency(
        top,
        "ex_spawn_at",
        ["l", "frame", "resume", "destroy", "end", "abort", "ctx"],
        ["t_p_loop", "t_pv", "t_pv", "t_pv", "t_pv", "t_pv", "t_pv"],
        "type_void",
        let("t", allocate(size_of("t_p_task"))),
        kit.set(task(use("t"), "resume"), use("resume")),
        kit.set(task(use("t"), "destroy"), use("destroy")),
        kit.set(task(use("t"), "frame"), use("frame")),
        kit.set(task(use("t"), "end"), use("end")),
        kit.set(task(use("t"), "abort"), use("abort")),
        kit.set(task(use("t"), "ctx"), use("ctx")),
        *[
            kit.set(task(use("t"), field_name), kit.null())
            for field_name in ["next", "inbox_next", "all_next", "all_prev", "loop"]
        ],
        *[kit.set(task(use("t"), field_name), i32(0)) for field_name in ["queued", "inflight", "dead"]],
        kit.if_(here(use("l")), call("ex_adopt", use("l"), use("t")), kit.return_()),
        call("ex_inbox_push", use("l"), use("t")),
    )
    kit.dependency(
        top,
        "ex_spawn_local",
        ["l", "frame", "resume", "destroy"],
        ["t_p_loop", "t_pv", "t_pv", "t_pv"],
        "type_void",
        call("ex_loop_check", use("l")),
        call("ex_spawn_at", use("l"), use("frame"), use("resume"), use("destroy"), kit.null(), kit.null(), kit.null()),
    )
    # A task leaving its loop (ended or destroyed): its frame freed, its memory once no wake is in flight.
    kit.dependency(
        top,
        "ex_task_gone",
        ["l", "t"],
        ["t_p_loop", "t_pv"],
        "type_void",
        let("n", task(use("t"), "all_next")),
        let("p", task(use("t"), "all_prev")),
        kit.if_(not_null(use("n")), kit.set(task(use("n"), "all_prev"), use("p"))),
        kit.if_else(
            not_null(use("p")),
            kit.set(task(use("p"), "all_next"), use("n")),
            kit.set(loop_field(use("l"), "all"), use("n")),
        ),
        free(task(use("t"), "frame")),
        increment(loop_field(use("l"), "live"), -1),
        kit.set(task(use("t"), "dead"), i32(1)),
        kit.if_(kit.equal(at_load(task(use("t"), "inflight")), builder.number(0)), call("ex_task_free", use("t"))),
    )
    kit.dependency(
        top,
        "ex_task_end",
        ["l", "t"],
        ["t_p_loop", "t_pv"],
        "type_void",
        kit.if_(
            not_null(task(use("t"), "end")),
            builder.call(
                kit.function_of(task(use("t"), "end"), "end_fn_t"),
                builder.tuple(task(use("t"), "frame"), task(use("t"), "ctx")),
            ),
        ),
        call("ex_task_gone", use("l"), use("t")),
    )
    kit.dependency(
        top,
        "ex_task_abort",
        ["l", "t"],
        ["t_p_loop", "t_pv"],
        "type_void",
        builder.call(kit.function_of(task(use("t"), "destroy"), "destroy_fn_t"), task(use("t"), "frame")),
        kit.if_(
            not_null(task(use("t"), "abort")),
            builder.call(kit.function_of(task(use("t"), "abort"), "abort_fn_t"), task(use("t"), "ctx")),
        ),
        call("ex_task_gone", use("l"), use("t")),
    )
    kit.dependency(
        top,
        "ex_group_stopping",
        ["g"],
        ["t_p_group"],
        "type_void",
        at_store(group_field(use("g"), "stopping"), 1),
        kit.for_(
            "i",
            0,
            group_field(use("g"), "count"),
            "loops",
            checked(uv("uv_async_send", loop_field(call("ex_loop_at", use("g"), use("i")), "async"))),
        ),
    )
    kit.dependency(
        top,
        "ex_stop",
        ["g"],
        ["t_p_group"],
        "type_void",
        at_store(group_field(use("g"), "stop_requested"), 1),
        call("ex_group_stopping", use("g")),
    )

    # --- operations ---
    kit.dependency(
        top,
        "ex_op_new",
        ["l", "req_size"],
        ["t_p_loop", "t_usize"],
        "t_p_op",
        call("ex_loop_check", use("l")),
        let("o", as_operation(allocate(size_of("t_p_op")))),
        *[
            kit.set(operation_field(use("o"), field_name), kit.null())
            for field_name, field_type in OP
            if field_type == "t_pv" and field_name not in ("req", "loop")
        ],
        kit.set(operation_field(use("o"), "loop"), kit.cast(use("l"), "type_pointer_void")),
        kit.set(operation_field(use("o"), "req"), allocate(use("req_size"))),
        kit.set(operation_field(use("o"), "cap"), kit.number(0, "type_usize")),
        kit.set(operation_field(use("o"), "off"), kit.number(0, "type_usize")),
        *[kit.set(operation_field(use("o"), field_name), i32(0)) for field_name in ["done", "abandoned", "timed"]],
        kit.set(operation_field(use("o"), "result"), kit.number(0, "type_i64")),
        kit.return_(use("o")),
    )
    kit.dependency(
        top,
        "ex_op_free",
        ["o"],
        ["t_p_op"],
        "type_void",
        free(operation_field(use("o"), "req")),
        kit.if_(not_null(operation_field(use("o"), "aux")), free(operation_field(use("o"), "aux"))),
        # `data` is the operation's: plain bytes, or an owned value it drops through `ddrop`
        kit.if_else(
            kit.is_null(operation_field(use("o"), "ddrop")),
            kit.if_(not_null(operation_field(use("o"), "data")), free(operation_field(use("o"), "data"))),
            builder.call(
                kit.function_of(operation_field(use("o"), "ddrop"), "ddrop_fn_t"), operation_field(use("o"), "data")
            ),
        ),
        free(kit.cast(use("o"), "type_pointer_void")),
    )
    kit.dependency(
        top,
        "ex_timer_closed",
        ["h"],
        ["t_pv"],
        "type_void",
        increment(loop_field(uv("uv_handle_get_data", use("h")), "detached"), -1),
        free(use("h")),
    )
    kit.dependency(
        top,
        "ex_op_disarm",
        ["o"],
        ["t_p_op"],
        "type_void",
        let("t", operation_field(use("o"), "timer")),
        kit.if_(kit.is_null(use("t")), kit.return_()),
        kit.set(operation_field(use("o"), "timer"), kit.null()),
        increment(loop_field(operation_loop(use("o")), "detached"), 1),
        # (the closing timer names its loop, the operation may be gone when it closes)
        uv("uv_handle_set_data", use("t"), operation_field(use("o"), "loop")),
        uv("uv_close", use("t"), kit.function_pointer("ex_timer_closed")),
    )
    kit.dependency(
        top,
        "ex_op_finish",
        ["o", "result"],
        ["t_p_op", "t_i64"],
        "type_void",
        call("ex_op_disarm", use("o")),
        # Released by its owner while pending: nobody waits, the operation goes once libuv is done with it.
        kit.if_(
            kit.not_equal(operation_field(use("o"), "abandoned"), builder.number(0)),
            increment(loop_field(operation_loop(use("o")), "detached"), -1),
            call("ex_op_free", use("o")),
            kit.return_(),
        ),
        kit.set(operation_field(use("o"), "result"), use("result")),
        kit.set(operation_field(use("o"), "done"), i32(1)),
        call("ex_wake", operation_field(use("o"), "task")),
    )
    kit.dependency(
        top,
        "ex_op_done",
        ["o"],
        ["t_p_op"],
        "type_i1",
        kit.if_(kit.not_equal(operation_field(use("o"), "done"), builder.number(0)), kit.return_(true())),
        kit.if_(kit.not_equal(operation_field(use("o"), "timed"), builder.number(0)), kit.return_(true())),
        kit.set(operation_field(use("o"), "task"), loop_field(operation_loop(use("o")), "current")),
        kit.return_(false()),
    )
    kit.dependency(
        top,
        "ex_op_take",
        ["o"],
        ["t_p_op"],
        "type_i64",
        kit.if_(
            kit.not_equal(operation_field(use("o"), "done"), builder.number(0)),
            kit.return_(operation_field(use("o"), "result")),
        ),
        kit.return_(kit.numeric_cast(uv_constant("e_timedout"), "type_i64")),
    )
    # The deadline of an operation: past `ms` it is ready, its outcome `uv.e_timedout`, and releasing it (as awaiting
    # does) cancels what is still running.
    kit.dependency(
        top,
        "ex_on_op_timer",
        ["h"],
        ["t_pv"],
        "type_void",
        let("o", as_operation(uv("uv_handle_get_data", use("h")))),
        call("ex_op_disarm", use("o")),
        kit.set(operation_field(use("o"), "timed"), i32(1)),
        call("ex_wake", operation_field(use("o"), "task")),
    )
    kit.dependency(
        top,
        "ex_op_arm",
        ["o", "ms"],
        ["t_p_op", "t_u64"],
        "t_p_op",
        kit.if_(kit.not_equal(operation_field(use("o"), "done"), builder.number(0)), kit.return_(use("o"))),
        # a deadline already set is replaced
        call("ex_op_disarm", use("o")),
        let("h", allocate(uv("uv_handle_size", uv_constant("handle_timer")))),
        checked(uv("uv_timer_init", loop_field(operation_loop(use("o")), "uv"), use("h"))),
        uv("uv_handle_set_data", use("h"), kit.cast(use("o"), "type_pointer_void")),
        kit.set(operation_field(use("o"), "timer"), use("h")),
        checked(
            uv("uv_timer_start", use("h"), kit.function_pointer("ex_on_op_timer"), use("ms"), kit.number(0, "type_u64"))
        ),
        kit.return_(use("o")),
    )
    kit.dependency(
        top,
        "ex_op_release",
        ["o"],
        ["t_p_op"],
        "type_void",
        call("ex_op_disarm", use("o")),
        kit.if_(
            kit.not_equal(operation_field(use("o"), "done"), builder.number(0)),
            call("ex_op_free", use("o")),
            kit.return_(),
        ),
        kit.set(operation_field(use("o"), "abandoned"), i32(1)),
        increment(loop_field(operation_loop(use("o")), "detached"), 1),
        let("c", operation_field(use("o"), "cancel")),
        kit.if_(
            not_null(use("c")),
            kit.set(operation_field(use("o"), "cancel"), kit.null()),
            builder.call(kit.function_of(use("c"), "cancel_fn_t"), use("o")),
        ),
    )

    # --- stdout: blocking writes of fd 1 on the thread pool (`uv_fs_write`), one in flight at a time per loop
    # (`out_cur`), the rest queued in order (`out_head`/`out_tail`, `o.next`); a short write continues from where it
    # stopped (`o.off` of `o.cap`). The completion callback resubmits, so the write stores its address (`out_cb`) for
    # the submit. ---
    kit.dependency(
        top,
        "ex_stdout_submit",
        ["o"],
        ["t_p_op"],
        "type_i32",
        kit.set(loop_field(operation_loop(use("o")), "out_cur"), kit.cast(use("o"), "type_pointer_void")),
        let("b", kit.cast(operation_field(use("o"), "aux"), "t_p_uv_buf")),
        kit.set(
            kit.field(use("b"), "base"),
            kit.add(kit.cast(operation_field(use("o"), "data"), "type_pointer_u8"), operation_field(use("o"), "off")),
        ),
        kit.set(
            kit.field(use("b"), "len"), kit.subtract(operation_field(use("o"), "cap"), operation_field(use("o"), "off"))
        ),
        let(
            "st",
            uv(
                "uv_fs_write",
                loop_field(operation_loop(use("o")), "uv"),
                operation_field(use("o"), "req"),
                i32(1),
                use("b"),
                kit.number(1, "type_u32"),
                kit.number(-1, "type_i64"),
                loop_field(operation_loop(use("o")), "out_cb"),
            ),
        ),
        kit.if_(
            kit.less(use("st"), builder.number(0)),
            uv("uv_fs_req_cleanup", operation_field(use("o"), "req")),
            kit.set(loop_field(operation_loop(use("o")), "out_cur"), kit.null()),
        ),
        kit.return_(use("st")),
    )
    kit.dependency(
        top,
        "ex_stdout_pump",
        ["l"],
        ["t_p_loop"],
        "type_void",
        kit.loop(
            "pump",
            kit.if_(not_null(loop_field(use("l"), "out_cur")), kit.break_("pump")),
            let("n", loop_field(use("l"), "out_head")),
            kit.if_(kit.is_null(use("n")), kit.break_("pump")),
            kit.set(loop_field(use("l"), "out_head"), operation_field(as_operation(use("n")), "next")),
            kit.if_(
                kit.is_null(loop_field(use("l"), "out_head")), kit.set(loop_field(use("l"), "out_tail"), kit.null())
            ),
            let("st", call("ex_stdout_submit", as_operation(use("n")))),
            kit.if_(
                kit.less(use("st"), builder.number(0)),
                call("ex_op_finish", as_operation(use("n")), kit.numeric_cast(use("st"), "type_i64")),
            ),
        ),
    )
    kit.dependency(
        top,
        "ex_on_stdout",
        ["req"],
        ["t_pv"],
        "type_void",
        let("r", kit.numeric_cast(uv("uv_fs_get_result", use("req")), "type_i64")),
        uv("uv_fs_req_cleanup", use("req")),
        let("o", as_operation(uv("uv_req_get_data", use("req")))),
        # (the loop read before the finish: an abandoned operation is freed by it)
        let("l", operation_loop(use("o"))),
        kit.set(loop_field(use("l"), "out_cur"), kit.null()),
        kit.if_else(
            kit.less(use("r"), builder.number(0)),
            call("ex_op_finish", use("o"), use("r")),
            sequence(
                kit.set(
                    operation_field(use("o"), "off"),
                    kit.add(operation_field(use("o"), "off"), kit.wrap(use("r"), "type_usize")),
                ),
                kit.if_else(
                    kit.less(operation_field(use("o"), "off"), operation_field(use("o"), "cap")),
                    sequence(
                        let("st", call("ex_stdout_submit", use("o"))),
                        kit.if_(
                            kit.less(use("st"), builder.number(0)),
                            call("ex_op_finish", use("o"), kit.numeric_cast(use("st"), "type_i64")),
                        ),
                    ),
                    call("ex_op_finish", use("o"), kit.numeric_cast(operation_field(use("o"), "cap"), "type_i64")),
                ),
            ),
        ),
        call("ex_stdout_pump", use("l")),
    )
    # Released while queued: it leaves the queue; in flight, the write runs on and frees it.
    kit.dependency(
        top,
        "ex_stdout_cancel",
        ["o"],
        ["t_p_op"],
        "type_void",
        kit.if_(
            kit.equal(kit.to_integer(loop_field(operation_loop(use("o")), "out_cur")), kit.to_integer(use("o"))),
            kit.return_(),
        ),
        let("prev", kit.null()),
        let("cur", loop_field(operation_loop(use("o")), "out_head")),
        kit.loop(
            "unlink",
            kit.if_(kit.is_null(use("cur")), kit.break_("unlink")),
            kit.if_(
                kit.equal(kit.to_integer(use("cur")), kit.to_integer(use("o"))),
                kit.if_else(
                    kit.is_null(use("prev")),
                    kit.set(loop_field(operation_loop(use("o")), "out_head"), operation_field(use("o"), "next")),
                    kit.set(operation_field(as_operation(use("prev")), "next"), operation_field(use("o"), "next")),
                ),
                kit.if_(
                    kit.equal(
                        kit.to_integer(loop_field(operation_loop(use("o")), "out_tail")), kit.to_integer(use("o"))
                    ),
                    kit.set(loop_field(operation_loop(use("o")), "out_tail"), use("prev")),
                ),
                kit.break_("unlink"),
            ),
            kit.set(use("prev"), use("cur")),
            kit.set(use("cur"), operation_field(as_operation(use("cur")), "next")),
        ),
        call("ex_op_finish", use("o"), kit.numeric_cast(uv_constant("e_canceled"), "type_i64")),
    )
    kit.dependency(
        top,
        "ex_stdout_raw",
        ["l", "data", "len"],
        ["t_p_loop", "t_pu8", "t_usize"],
        "t_p_op",
        kit.set(loop_field(use("l"), "out_cb"), kit.function_pointer("ex_on_stdout")),
        let("o", call("ex_op_new", use("l"), uv("uv_req_size", uv_constant("req_fs")))),
        let("copy", allocate(use("len"))),
        libc_call("memcpy", use("copy"), kit.cast(use("data"), "type_pointer_void"), use("len")),
        kit.set(operation_field(use("o"), "data"), use("copy")),
        let("b", kit.cast(allocate(size_of("t_p_uv_buf")), "t_p_uv_buf")),
        kit.set(operation_field(use("o"), "aux"), kit.cast(use("b"), "type_pointer_void")),
        kit.set(kit.field(use("b"), "base"), kit.cast(use("copy"), "type_pointer_u8")),
        kit.set(kit.field(use("b"), "len"), use("len")),
        kit.set(operation_field(use("o"), "cap"), use("len")),
        uv("uv_req_set_data", operation_field(use("o"), "req"), kit.cast(use("o"), "type_pointer_void")),
        kit.set(operation_field(use("o"), "cancel"), kit.function_pointer("ex_stdout_cancel")),
        kit.if_else(
            kit.is_null(loop_field(operation_loop(use("o")), "out_tail")),
            kit.set(loop_field(operation_loop(use("o")), "out_head"), kit.cast(use("o"), "type_pointer_void")),
            kit.set(
                operation_field(as_operation(loop_field(operation_loop(use("o")), "out_tail")), "next"),
                kit.cast(use("o"), "type_pointer_void"),
            ),
        ),
        kit.set(loop_field(operation_loop(use("o")), "out_tail"), kit.cast(use("o"), "type_pointer_void")),
        call("ex_stdout_pump", use("l")),
        kit.return_(use("o")),
    )

    # --- running ---
    kit.dependency(
        top,
        "ex_settle",
        ["l"],
        ["t_p_loop"],
        "type_void",
        kit.loop(
            "settle",
            kit.if_(
                kit.and_(
                    kit.equal(loop_field(use("l"), "detached"), builder.number(0)),
                    kit.is_null(loop_field(use("l"), "out_cur")),
                ),
                kit.break_("settle"),
            ),
            kit.if_(
                kit.equal(uv("uv_run", loop_field(use("l"), "uv"), uv_constant("run_once")), builder.number(0)),
                kit.break_("settle"),
            ),
        ),
    )
    kit.dependency(
        top,
        "ex_run_loop",
        ["l"],
        ["t_p_loop"],
        "type_void",
        let("g", kit.cast(loop_field(use("l"), "group"), "t_p_group")),
        kit.set(loop_field(use("l"), "running"), i32(1)),
        kit.loop(
            "run",
            kit.loop(
                "drain",
                let("t", loop_field(use("l"), "head")),
                kit.if_(kit.is_null(use("t")), kit.break_("drain")),
                kit.set(loop_field(use("l"), "head"), task(use("t"), "next")),
                kit.if_(kit.is_null(loop_field(use("l"), "head")), kit.set(loop_field(use("l"), "tail"), kit.null())),
                kit.set(task(use("t"), "queued"), i32(0)),
                kit.set(loop_field(use("l"), "current"), use("t")),
                let(
                    "done",
                    builder.call(
                        kit.function_of(task(use("t"), "resume"), "resume_function_type"), task(use("t"), "frame")
                    ),
                ),
                kit.set(loop_field(use("l"), "current"), kit.null()),
                kit.if_(use("done"), call("ex_task_end", use("l"), use("t"))),
            ),
            kit.if_(kit.not_equal(at_load(group_field(use("g"), "stopping")), builder.number(0)), kit.break_("run")),
            let("active", uv("uv_run", loop_field(use("l"), "uv"), uv_constant("run_once"))),
            kit.if_(not_null(loop_field(use("l"), "head")), kit.continue_("run")),
            kit.if_(kit.not_equal(use("active"), builder.number(0)), kit.continue_("run")),
            # Nothing to do here: the last loop to find that, with no inbox message in flight, ends the group (the
            # remaining tasks wait for what never comes); any other waits for its inbox.
            lock(group_field(use("g"), "mutex")),
            increment(group_field(use("g"), "waiting"), 1),
            let(
                "all_waiting",
                kit.and_(
                    kit.equal(group_field(use("g"), "waiting"), group_field(use("g"), "count")),
                    kit.equal(at_load(group_field(use("g"), "pending")), builder.number(0)),
                ),
            ),
            unlock(group_field(use("g"), "mutex")),
            kit.if_(use("all_waiting"), call("ex_group_stopping", use("g")), kit.break_("run")),
            uv("uv_ref", loop_field(use("l"), "async")),
            uv("uv_run", loop_field(use("l"), "uv"), uv_constant("run_once")),
            uv("uv_unref", loop_field(use("l"), "async")),
            lock(group_field(use("g"), "mutex")),
            increment(group_field(use("g"), "waiting"), -1),
            unlock(group_field(use("g"), "mutex")),
        ),
        # the tasks left are destroyed: their frames' drop glue releases what they hold
        kit.set(loop_field(use("l"), "stuck"), loop_field(use("l"), "live")),
        kit.if_(
            kit.greater(loop_field(use("l"), "live"), builder.number(0)),
            kit.set(loop_field(use("l"), "stopping"), i32(1)),
            kit.loop(
                "teardown",
                let("t", loop_field(use("l"), "all")),
                kit.if_(kit.is_null(use("t")), kit.break_("teardown")),
                call("ex_task_abort", use("l"), use("t")),
            ),
            kit.set(loop_field(use("l"), "stopping"), i32(0)),
            kit.set(loop_field(use("l"), "head"), kit.null()),
            kit.set(loop_field(use("l"), "tail"), kit.null()),
        ),
        call("ex_settle", use("l")),
        # messages that arrived meanwhile: wakes of tasks now gone are dropped, fresh tasks destroyed unrun
        call("ex_inbox_drain", use("l"), false()),
        kit.set(loop_field(use("l"), "running"), i32(0)),
    )
    kit.dependency(
        top,
        "ex_thread_main",
        ["arg"],
        ["t_pv"],
        "type_void",
        thread_id_store(kit.cast(use("arg"), "t_p_loop"), uv("uv_thread_self", builder.tuple())),
        call("ex_run_loop", kit.cast(use("arg"), "t_p_loop")),
        # (the thread's id may be reused by a later thread: the loop is nobody's again)
        thread_id_store(kit.cast(use("arg"), "t_p_loop"), kit.number(0, "type_usize")),
    )
    kit.dependency(
        top,
        "ex_run",
        ["g"],
        ["t_p_group"],
        "type_i32",
        # from inside a task, while running, or from a thread other than the group's: a bug
        kit.if_(kit.not_equal(group_field(use("g"), "running"), builder.number(0)), trap()),
        call("ex_loop_check", call("ex_loop_at", use("g"), i32(0))),
        kit.set(group_field(use("g"), "running"), i32(1)),
        at_store(group_field(use("g"), "stopping"), 0),
        at_store(group_field(use("g"), "stop_requested"), 0),
        kit.set(group_field(use("g"), "waiting"), i32(0)),
        kit.for_(
            "i",
            1,
            group_field(use("g"), "count"),
            "start",
            let("l", call("ex_loop_at", use("g"), use("i"))),
            checked(
                uv(
                    "uv_thread_create",
                    loop_field(use("l"), "thread"),
                    kit.function_pointer("ex_thread_main"),
                    kit.cast(use("l"), "type_pointer_void"),
                )
            ),
        ),
        call("ex_run_loop", call("ex_loop_at", use("g"), i32(0))),
        let("stuck", i32(0)),
        kit.for_(
            "j",
            0,
            group_field(use("g"), "count"),
            "join",
            let("l", call("ex_loop_at", use("g"), use("j"))),
            kit.if_(
                kit.greater(use("j"), builder.number(0)), checked(uv("uv_thread_join", loop_field(use("l"), "thread")))
            ),
            kit.set(use("stuck"), kit.add(use("stuck"), loop_field(use("l"), "stuck"))),
        ),
        kit.if_(
            kit.not_equal(at_load(group_field(use("g"), "stop_requested")), builder.number(0)),
            kit.set(use("stuck"), i32(0)),
        ),
        kit.set(group_field(use("g"), "running"), i32(0)),
        kit.return_(use("stuck")),
    )
    kit.dependency(
        top,
        "ex_teardown",
        ["g"],
        ["t_p_group"],
        "type_void",
        kit.if_(kit.not_equal(group_field(use("g"), "running"), builder.number(0)), trap()),
        kit.if_(kit.not_equal(at_load(group_field(use("g"), "handles")), builder.number(0)), trap()),
        kit.for_(
            "i",
            0,
            group_field(use("g"), "count"),
            "close",
            let("l", call("ex_loop_at", use("g"), use("i"))),
            kit.if_(kit.not_equal(loop_field(use("l"), "live"), builder.number(0)), trap()),
            uv("uv_close", loop_field(use("l"), "async"), kit.null()),
            uv("uv_run", loop_field(use("l"), "uv"), uv_constant("run_default")),
            # a handle still open (a stream, a signal watch) fails the close: a bug
            checked(uv("uv_loop_close", loop_field(use("l"), "uv"))),
            free(loop_field(use("l"), "uv")),
            free(loop_field(use("l"), "async")),
            uv("uv_mutex_destroy", loop_field(use("l"), "inbox_mutex")),
            free(loop_field(use("l"), "inbox_mutex")),
            free(loop_field(use("l"), "thread")),
        ),
        uv("uv_mutex_destroy", group_field(use("g"), "mutex")),
        free(group_field(use("g"), "mutex")),
        free(group_field(use("g"), "loops")),
        free(kit.cast(use("g"), "type_pointer_void")),
        uv("uv_library_shutdown", builder.tuple()),
    )

    # --- channels ---
    kit.dependency(
        top,
        "ex_chan_new",
        ["elem_size"],
        ["t_usize"],
        "t_p_chan",
        let("ch", kit.cast(allocate(size_of("t_p_chan")), "t_p_chan")),
        kit.set(channel_field(use("ch"), "mutex"), allocate(kit.number(uv_constant("mutex_size"), "type_usize"))),
        checked(uv("uv_mutex_init", channel_field(use("ch"), "mutex"))),
        *[kit.set(channel_field(use("ch"), field_name), kit.null()) for field_name in ["head", "tail", "waiter"]],
        kit.set(channel_field(use("ch"), "element_size"), use("element_size")),
        # the receiver alone holds it: senders are added (a channel with no sender reads as closed)
        kit.set(channel_field(use("ch"), "senders"), i32(0)),
        kit.set(channel_field(use("ch"), "refs"), i32(1)),
        kit.set(channel_field(use("ch"), "receiver"), i32(1)),
        kit.return_(use("ch")),
    )
    kit.dependency(
        top,
        "ex_chan_node_new",
        ["ch"],
        ["t_p_chan"],
        "type_pointer_void",
        let("n", allocate(kit.add(kit.number(NODE_HEADER, "type_usize"), channel_field(use("ch"), "element_size")))),
        kit.set(kit.field(kit.cast(use("n"), "t_p_recv"), "chan"), kit.null()),
        kit.set(kit.field(kit.cast(use("n"), "t_p_recv"), "task"), kit.null()),
        kit.return_(use("n")),
    )

    # (a node's header is read as a `recv` struct: two pointers, the first the next node)
    def node_next(node):
        return kit.field(kit.cast(node, "t_p_recv"), "chan")

    kit.dependency(
        top,
        "ex_chan_node_elem",
        ["n"],
        ["t_pv"],
        "type_pointer_void",
        kit.return_(
            kit.cast(
                kit.add(kit.cast(use("n"), "type_pointer_u8"), kit.number(NODE_HEADER, "type_usize")),
                "type_pointer_void",
            )
        ),
    )
    kit.dependency(top, "ex_chan_node_free", ["n"], ["t_pv"], "type_void", free(use("n")))
    kit.dependency(
        top,
        "ex_chan_wake_waiter",
        ["ch"],
        ["t_p_chan"],
        "type_void",
        let("w", channel_field(use("ch"), "waiter")),
        kit.if_(kit.is_null(use("w")), kit.return_()),
        kit.set(channel_field(use("ch"), "waiter"), kit.null()),
        call("ex_wake", use("w")),
    )
    kit.dependency(
        top,
        "ex_chan_push",
        ["ch", "n"],
        ["t_p_chan", "t_pv"],
        "type_i32",
        lock(channel_field(use("ch"), "mutex")),
        kit.if_(
            kit.equal(channel_field(use("ch"), "receiver"), builder.number(0)),
            unlock(channel_field(use("ch"), "mutex")),
            kit.return_(kit.number(uv_constant("e_canceled"), "type_i32")),
        ),
        kit.set(node_next(use("n")), kit.null()),
        kit.if_else(
            kit.is_null(channel_field(use("ch"), "tail")),
            kit.set(channel_field(use("ch"), "head"), use("n")),
            kit.set(node_next(channel_field(use("ch"), "tail")), use("n")),
        ),
        kit.set(channel_field(use("ch"), "tail"), use("n")),
        call("ex_chan_wake_waiter", use("ch")),
        unlock(channel_field(use("ch"), "mutex")),
        kit.return_(i32(0)),
    )
    kit.dependency(
        top,
        "ex_chan_pop",
        ["ch"],
        ["t_p_chan"],
        "type_pointer_void",
        lock(channel_field(use("ch"), "mutex")),
        let("n", channel_field(use("ch"), "head")),
        kit.if_(
            not_null(use("n")),
            kit.set(channel_field(use("ch"), "head"), node_next(use("n"))),
            kit.if_(
                kit.is_null(channel_field(use("ch"), "head")), kit.set(channel_field(use("ch"), "tail"), kit.null())
            ),
        ),
        unlock(channel_field(use("ch"), "mutex")),
        kit.return_(use("n")),
    )
    kit.dependency(
        top,
        "ex_chan_sender_add",
        ["ch"],
        ["t_p_chan"],
        "type_void",
        at_add(channel_field(use("ch"), "senders"), 1),
        at_add(channel_field(use("ch"), "refs"), 1),
    )
    kit.dependency(
        top,
        "ex_chan_release",
        ["ch"],
        ["t_p_chan"],
        "type_void",
        kit.if_(kit.not_equal(at_sub(channel_field(use("ch"), "refs"), 1), builder.number(1)), kit.return_()),
        uv("uv_mutex_destroy", channel_field(use("ch"), "mutex")),
        free(channel_field(use("ch"), "mutex")),
        free(kit.cast(use("ch"), "type_pointer_void")),
    )
    kit.dependency(
        top,
        "ex_chan_sender_release",
        ["ch"],
        ["t_p_chan"],
        "type_void",
        kit.if_(
            kit.equal(at_sub(channel_field(use("ch"), "senders"), 1), builder.number(1)),
            lock(channel_field(use("ch"), "mutex")),
            call("ex_chan_wake_waiter", use("ch")),
            unlock(channel_field(use("ch"), "mutex")),
        ),
        call("ex_chan_release", use("ch")),
    )
    kit.dependency(
        top,
        "ex_chan_receiver_close",
        ["ch"],
        ["t_p_chan"],
        "type_void",
        lock(channel_field(use("ch"), "mutex")),
        kit.set(channel_field(use("ch"), "receiver"), i32(0)),
        unlock(channel_field(use("ch"), "mutex")),
    )
    kit.dependency(
        top,
        "ex_recv_new",
        ["ch"],
        ["t_p_chan"],
        "t_p_recv",
        let("r", kit.cast(allocate(size_of("t_p_recv")), "t_p_recv")),
        kit.set(kit.field(use("r"), "chan"), kit.cast(use("ch"), "type_pointer_void")),
        kit.set(kit.field(use("r"), "task"), kit.null()),
        kit.set(kit.field(use("r"), "buf"), allocate(channel_field(use("ch"), "element_size"))),
        kit.return_(use("r")),
    )
    kit.dependency(
        top,
        "ex_recv_ready",
        ["l", "r"],
        ["t_p_loop", "t_p_recv"],
        "type_i1",
        call("ex_loop_check", use("l")),
        let("ch", kit.cast(kit.field(use("r"), "chan"), "t_p_chan")),
        lock(channel_field(use("ch"), "mutex")),
        let(
            "ready",
            kit.or_(
                not_null(channel_field(use("ch"), "head")),
                kit.equal(at_load(channel_field(use("ch"), "senders")), builder.number(0)),
            ),
        ),
        kit.if_else(
            use("ready"),
            sequence(
                kit.set(channel_field(use("ch"), "waiter"), kit.null()),
                kit.set(kit.field(use("r"), "task"), kit.null()),
            ),
            sequence(
                kit.set(kit.field(use("r"), "task"), loop_field(use("l"), "current")),
                kit.set(channel_field(use("ch"), "waiter"), loop_field(use("l"), "current")),
            ),
        ),
        unlock(channel_field(use("ch"), "mutex")),
        kit.return_(use("ready")),
    )
    kit.dependency(
        top,
        "ex_recv_take",
        ["r"],
        ["t_p_recv"],
        "type_pointer_void",
        let("ch", kit.cast(kit.field(use("r"), "chan"), "t_p_chan")),
        let("n", call("ex_chan_pop", use("ch"))),
        kit.if_(kit.is_null(use("n")), kit.return_(kit.null())),
        libc_call(
            "memcpy",
            kit.field(use("r"), "buf"),
            call("ex_chan_node_elem", use("n")),
            channel_field(use("ch"), "element_size"),
        ),
        call("ex_chan_node_free", use("n")),
        kit.return_(kit.field(use("r"), "buf")),
    )
    kit.dependency(
        top,
        "ex_recv_free",
        ["r"],
        ["t_p_recv"],
        "type_void",
        let("ch", kit.cast(kit.field(use("r"), "chan"), "t_p_chan")),
        kit.if_(
            not_null(kit.field(use("r"), "task")),
            lock(channel_field(use("ch"), "mutex")),
            kit.if_(
                kit.equal(
                    kit.to_integer(channel_field(use("ch"), "waiter")), kit.to_integer(kit.field(use("r"), "task"))
                ),
                kit.set(channel_field(use("ch"), "waiter"), kit.null()),
            ),
            unlock(channel_field(use("ch"), "mutex")),
        ),
        free(kit.field(use("r"), "buf")),
        free(kit.cast(use("r"), "type_pointer_void")),
    )
    return library(builder, top, TYPE_EXPORTS, FUNCTION_EXPORTS)
