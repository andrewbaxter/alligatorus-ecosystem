"""executor_uv_core.atz: the executor's scheduler, the sys layer under executor_uv.atz (the typed layer): raw pointers,
frames by value, C callbacks, no owned types and no checks (it imports neither destructor.atz nor lifetimes.atz; the
typed layer is the one place the safety checks live, so another safety library could wrap this core). Nothing here is
global: every function takes the group or loop it works on, and a task knows its loop by being given it.

A group (`executor_uv.group`, `executor_core_group_new(count)`) is `count` loops (`executor_uv.loop`,
`executor_core_loop_at(group, index)`), each a libuv loop of its own (`uv_loop_init`) with its task lists, its stdout
queue and an inbox; loop 0 runs on the thread that made the group (its thread id is recorded there), loops 1.. each on
a thread of their own (`uv_thread_create`, at `executor_core_run`), and a task runs on its loop's thread from its spawn
to its end (libuv handles belong to their loop's thread, so nothing of a task migrates). Whether the calling thread is
a loop's is its recorded thread id (stored atomically by the thread running it, 0 while none does) against
`uv_thread_self`: what decides between a local and a remote wake or spawn, and what `executor_core_loop_check` traps on
when a loop is used from another thread (a resource made on it, a task spawned locally). The group's first use holds
the standard descriptors: one the process was started without is /dev/null opened the other way, so its use fails with
EBADF and no descriptor libuv opens takes its number.

Spawning: `executor_core_spawn_at(loop, frame, resume, destroy, end, abort, context)` puts a frame (heap memory the
caller allocated, freed here at the task's end) into a task of `loop`: on that loop's thread the task is adopted at
once, else it is pushed onto the loop's inbox (a mutex-protected list, `uv_async_send` waking the loop), which the
owning thread drains (`executor_core_on_async`). `executor_core_spawn_local` is the same for the calling thread's own
loop alone (a trap else). `end(frame, context)` runs on the task's thread when its coroutine completes (the typed
layer's result delivery), `abort(context)` when the task is destroyed instead (the executor stopping, or a spawn that
reached a loop whose run had ended); either may be null.

Waking: every completion calls `executor_core_wake(task)`: on the task's own thread it joins the ready list; from
another thread (a channel send) the task is pushed onto its loop's inbox with its `in_flight` count raised, and the
owning thread wakes it when it drains. A task that ends with wakes in flight (`in_flight` above zero) is marked dead
and freed by the drain that brings the count to zero, so a pointer in an inbox never dangles; a thread may hold a task
pointer only while the task is registered as a waiter under a mutex it holds (a channel's), and raises `in_flight`
before it lets go of that mutex.

Running: `executor_core_run(group)` (on the group's thread) starts the other loops' threads and runs loop 0 on the
caller's; each loop resumes its ready tasks in FIFO order, then runs one libuv iteration (`uv_run` once: blocking for
I/O, timers and signals, whose callbacks wake tasks; the inbox's async handle is unreferenced so an idle loop's
`uv_run` returns). A loop with nothing ready and nothing pending in libuv counts itself waiting (the group's mutex);
when every loop waits and no inbox message is in flight (`pending`), nothing can wake anyone: the group stops.
Otherwise it waits for its inbox (the async handle referenced for that one `uv_run`). `executor_core_stop(group)` stops
the group (every loop's async sent); each loop then destroys its remaining tasks (their frames' drop glue, `abort` for
those with one), settles (libuv done with what they released) and its thread ends; `executor_core_run` joins them and
yields 0 after a stop, else the number of tasks that were waiting for what never comes. `executor_core_run` may be
called again. `executor_core_teardown(group)` closes every loop, frees the group and shuts libuv down (nothing of any
executor may be used after it); a loop still running, a task still live, a loop handle still held
(`executor_core_loop_hold`/`executor_core_loop_release`: the typed layer's handles, counted on the group) or a libuv
handle still open is a bug (a trap). The one process-wide state is the flag that the standard descriptors were held
(the first group's making does it, once).

Operations (`executor_uv.operation`, each of one loop: `executor_core_operation_new(loop, request_size)`): the
readiness protocol the typed layer's awaits use (`executor_core_operation_done`, `executor_core_operation_take`,
`executor_core_operation_finish`, `executor_core_operation_release`, the deadline timers
`executor_core_operation_arm`/`executor_core_operation_disarm`) and the stdout queue
(`executor_core_stdout_raw(loop, data, length)`: blocking writes of fd 1 on the thread pool, one in flight per loop).
`executor_core_now(loop)` is the loop's time.

Channels (`executor_uv.channel`): a mutex-protected list of nodes (`executor_core_channel_node_new(channel)`,
`executor_core_channel_node_element(node)`: the element's bytes, 16-aligned, `executor_core_channel_node_free`), one
receiver and counted senders (`executor_core_channel_new(element_size)` makes one held by its receiver alone; with no
sender alive it reads as closed). `executor_core_channel_push(channel, node)` appends (0; `uv.e_canceled` without a
receiver: the node is still the caller's) and wakes the waiting receiver task; `executor_core_channel_pop(channel)`
takes the first node or null. A receive is `executor_uv.receive`: `executor_core_receive_new(channel)`,
`executor_core_receive_ready(loop, receive)` (a node waits or every sender is gone, else the loop's current task is
registered as the waiter), `executor_core_receive_take(receive)` (the first node's element bytes copied into the
receive's own buffer, which is yielded, the node freed; null: closed and empty), `executor_core_receive_free(receive)`
(the waiter unregistered, the buffer freed). `executor_core_channel_sender_add`, `executor_core_channel_sender_release`
(the last one wakes the receiver, which then sees the channel closed), `executor_core_channel_receiver_close` (later
pushes fail) and `executor_core_channel_release` (the memory, counted per handle) manage the ends.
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
    ("resume", "type_pointer_void"),
    ("destroy", "type_pointer_void"),
    ("frame", "type_pointer_void"),
    ("next", "type_pointer_void"),
    ("inbox_next", "type_pointer_void"),
    ("all_next", "type_pointer_void"),
    ("all_previous", "type_pointer_void"),
    ("loop", "type_pointer_void"),
    ("end", "type_pointer_void"),
    ("abort", "type_pointer_void"),
    ("context", "type_pointer_void"),
    ("queued", "type_i32"),
    ("in_flight", "type_i32"),
    ("dead", "type_i32"),
]
LOOP = [
    ("head", "type_pointer_void"),
    ("tail", "type_pointer_void"),
    ("all", "type_pointer_void"),
    ("current", "type_pointer_void"),
    ("out_head", "type_pointer_void"),
    ("out_tail", "type_pointer_void"),
    ("out_current", "type_pointer_void"),
    ("out_callback", "type_pointer_void"),
    ("uv", "type_pointer_void"),
    ("inbox_mutex", "type_pointer_void"),
    ("inbox_head", "type_pointer_void"),
    ("inbox_tail", "type_pointer_void"),
    ("async", "type_pointer_void"),
    ("thread", "type_pointer_void"),
    ("group", "type_pointer_void"),
    ("thread_id", "type_usize"),
    ("index", "type_i32"),
    ("running", "type_i32"),
    ("live", "type_i32"),
    ("stopping", "type_i32"),
    ("detached", "type_i32"),
    ("stuck", "type_i32"),
]
GROUP = [
    ("loops", "type_pointer_void"),
    ("mutex", "type_pointer_void"),
    ("count", "type_i32"),
    ("waiting", "type_i32"),
    ("pending", "type_i32"),
    ("stopping", "type_i32"),
    ("stop_requested", "type_i32"),
    ("running", "type_i32"),
    ("handles", "type_i32"),
]
OPERATION = [
    ("task", "type_pointer_void"),
    ("loop", "type_pointer_void"),
    ("request", "type_pointer_void"),
    ("auxiliary", "type_pointer_void"),
    ("data", "type_pointer_void"),
    ("target", "type_pointer_void"),
    ("cancel", "type_pointer_void"),
    ("context", "type_pointer_void"),
    ("timer", "type_pointer_void"),
    ("next", "type_pointer_void"),
    ("data_drop", "type_pointer_void"),
    ("capacity", "type_usize"),
    ("offset", "type_usize"),
    ("done", "type_i32"),
    ("abandoned", "type_i32"),
    ("timed", "type_i32"),
    ("result", "type_i64"),
]
CHANNEL = [
    ("mutex", "type_pointer_void"),
    ("head", "type_pointer_void"),
    ("tail", "type_pointer_void"),
    ("waiter", "type_pointer_void"),
    ("element_size", "type_usize"),
    ("senders", "type_i32"),
    ("references", "type_i32"),
    ("receiver", "type_i32"),
]
RECEIVE = [("channel", "type_pointer_void"), ("task", "type_pointer_void"), ("buffer", "type_pointer_void")]
STRUCTS = [
    ("task", TASK),
    ("loop", LOOP),
    ("group", GROUP),
    ("operation", OPERATION),
    ("channel", CHANNEL),
    ("receive", RECEIVE),
]

# What the module exports: the struct types and their pointers, the function types the typed layer casts callbacks
# to, and the dependencies.
TYPE_EXPORTS = [f"type_{name}" for name, _ in STRUCTS] + [f"type_pointer_{name}" for name, _ in STRUCTS]
TYPE_EXPORTS += [
    "resume_function_type",
    "destroy_function_type",
    "cancel_function_type",
    "data_drop_function_type",
    "end_function_type",
    "abort_function_type",
]
FUNCTION_EXPORTS = [
    "executor_core_allocate",
    "executor_core_copy",
    "executor_core_loop_check",
    "executor_core_loop_uv",
    "executor_core_now",
    "executor_core_group_new",
    "executor_core_loop_at",
    "executor_core_loop_hold",
    "executor_core_loop_release",
    "executor_core_wake",
    "executor_core_spawn_at",
    "executor_core_spawn_local",
    "executor_core_stop",
    "executor_core_run",
    "executor_core_teardown",
    "executor_core_operation_new",
    "executor_core_operation_free",
    "executor_core_operation_finish",
    "executor_core_operation_done",
    "executor_core_operation_take",
    "executor_core_operation_arm",
    "executor_core_operation_disarm",
    "executor_core_operation_release",
    "executor_core_stdout_raw",
    "executor_core_channel_new",
    "executor_core_channel_node_new",
    "executor_core_channel_node_element",
    "executor_core_channel_node_free",
    "executor_core_channel_push",
    "executor_core_channel_pop",
    "executor_core_channel_sender_add",
    "executor_core_channel_sender_release",
    "executor_core_channel_receiver_close",
    "executor_core_channel_release",
    "executor_core_receive_new",
    "executor_core_receive_ready",
    "executor_core_receive_take",
    "executor_core_receive_free",
]


def module(builder):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("uv", builder.import_local("uv", "libuv_1_52.atz")))
    top.append(builder.let("libc", builder.import_local("libc", "libc_hosted.atz")))
    top.append(builder.let("libc_linux", builder.import_local("libc_linux", "libc_linux.atz")))
    top.append(builder.let("type_uv_buf", builder.field(builder.use("uv"), "uv_buf")))
    top.append(builder.let("type_pointer_uv_buf", builder.field(builder.use("uv"), "pointer_uv_buf")))
    top.append(builder.let("type_pointer_i32", kit.pointer_type("type_i32")))
    top.append(builder.let("type_pointer_usize", kit.pointer_type("type_usize")))
    for name, fields in STRUCTS:
        top.append(builder.let("type_" + name, kit.struct_type("executor_uv." + name, fields)))
        top.append(builder.let("type_pointer_" + name, kit.pointer_type("type_" + name)))
    top.append(builder.let("resume_function_type", kit.function_type(["type_pointer_void"], "type_i1")))
    top.append(builder.let("destroy_function_type", kit.function_type(["type_pointer_void"], "type_void")))
    top.append(builder.let("cancel_function_type", kit.function_type(["type_pointer_operation"], "type_void")))
    top.append(builder.let("data_drop_function_type", kit.function_type(["type_pointer_void"], "type_void")))
    top.append(
        builder.let("end_function_type", kit.function_type(["type_pointer_void", "type_pointer_void"], "type_void"))
    )
    top.append(builder.let("abort_function_type", kit.function_type(["type_pointer_void"], "type_void")))
    # whether the standard descriptors were held (the first group's making does it, once per process)
    kit.global_zeroed(top, "executor_core_stdio_held", "type_i32")
    # the atomic counters: a task's wakes in flight, a group's inbox messages in flight, a channel's senders and
    # handles (each read on one thread and changed on others)
    kit.atomic(top, "atomic_add", "rmw", ["type_pointer_i32", "type_i32"], "type_i32", operation="add")
    kit.atomic(top, "atomic_subtract", "rmw", ["type_pointer_i32", "type_i32"], "type_i32", operation="sub")
    kit.atomic(top, "atomic_load", "load", ["type_pointer_i32"], "type_i32", ordering="acquire")
    kit.atomic(top, "atomic_store", "store", ["type_pointer_i32", "type_i32"], "type_void", ordering="release")
    # a loop's thread id: stored by the thread that runs the loop, read by any thread deciding whether it is that one
    kit.atomic(top, "atomic_load_thread_id", "load", ["type_pointer_usize"], "type_usize", ordering="acquire")
    kit.atomic(
        top, "atomic_store_thread_id", "store", ["type_pointer_usize", "type_usize"], "type_void", ordering="release"
    )
    kit.text(top, "string_dev_null", "/dev/null")

    use = builder.use
    let = builder.let
    sequence = builder.sequence

    def uv(name, *arguments):
        return kit.library_call("uv", name, *arguments)

    def libc_call(name, *arguments):
        return kit.library_call("libc", name, *arguments)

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
        return call("executor_core_allocate", size)

    def free(pointer):
        return libc_call("free", pointer)

    def size_of(pointer_type):
        return kit.size_of(kit.lower_use(pointer_type))

    def increment(place, by):
        return kit.set(place, kit.add(place, builder.number(by)))

    def not_null(pointer):
        return builder.not_(kit.is_null(pointer))

    def address(place, pointer_type="type_pointer_i32"):
        """The address of the field place `place` (an atomic operand), as the pointer type binding `pointer_type`."""
        return kit.cast_to(
            builder.call(
                kit.lower_field("llvm", "address_of"),
                builder.record(entry("value", place), entry("to", kit.lower_use("type_pointer_void"))),
            ),
            kit.lower_use(pointer_type),
        )

    def atomic_add(place, amount):
        return call("atomic_add", address(place), i32(amount))

    def atomic_subtract(place, amount):
        return call("atomic_subtract", address(place), i32(amount))

    def atomic_load(place):
        return call("atomic_load", address(place))

    def atomic_store(place, value):
        return call("atomic_store", address(place), i32(value))

    def thread_id_load(loop):
        return call("atomic_load_thread_id", address(kit.field(loop, "thread_id"), "type_pointer_usize"))

    def thread_id_store(loop, value):
        return call("atomic_store_thread_id", address(kit.field(loop, "thread_id"), "type_pointer_usize"), value)

    def task(pointer, name):
        return kit.field(kit.cast(pointer, "type_pointer_task"), name)

    def loop_field(loop, name):
        return kit.field(kit.cast(loop, "type_pointer_loop"), name)

    def group_field(group, name):
        return kit.field(kit.cast(group, "type_pointer_group"), name)

    def channel_field(channel, name):
        return kit.field(kit.cast(channel, "type_pointer_channel"), name)

    operation_field = kit.field

    def as_operation(pointer):
        return kit.cast(pointer, "type_pointer_operation")

    def lock(mutex):
        return uv("uv_mutex_lock", mutex)

    def unlock(mutex):
        return uv("uv_mutex_unlock", mutex)

    def here(loop):
        """Whether the calling thread is the loop `loop`'s: its recorded thread id (0 while no thread runs it: a loop
        of a thread not yet started, or whose run ended, is nobody's, so it is reached through its inbox)."""
        return kit.equal(thread_id_load(loop), uv("uv_thread_self", builder.tuple()))

    def operation_loop(operation):
        return kit.cast(operation_field(operation, "loop"), "type_pointer_loop")

    # `size` bytes from malloc; out of memory traps
    kit.dependency(
        top,
        "executor_core_allocate",
        ["size"],
        ["type_usize"],
        "type_pointer_void",
        let("pointer", libc_call("malloc", use("size"))),
        kit.if_(kit.is_null(use("pointer")), trap()),
        kit.return_(use("pointer")),
    )
    # a heap copy (`executor_core_allocate`) of the `size` bytes at `data`
    kit.dependency(
        top,
        "executor_core_copy",
        ["data", "size"],
        ["type_pointer_void", "type_usize"],
        "type_pointer_void",
        let("copy", allocate(use("size"))),
        libc_call("memcpy", use("copy"), use("data"), use("size")),
        kit.return_(use("copy")),
    )
    # --- tasks: the ready list, the inbox (what another thread hands a loop) ---
    kit.dependency(
        top,
        "executor_core_wake_local",
        ["loop", "task"],
        ["type_pointer_loop", "type_pointer_void"],
        "type_void",
        kit.if_(kit.is_null(use("task")), kit.return_()),
        # tasks being destroyed, and dead ones, are not run again
        kit.if_(kit.not_equal(kit.field(use("loop"), "stopping"), builder.number(0)), kit.return_()),
        kit.if_(kit.not_equal(task(use("task"), "dead"), builder.number(0)), kit.return_()),
        kit.if_(kit.not_equal(task(use("task"), "queued"), builder.number(0)), kit.return_()),
        kit.set(task(use("task"), "queued"), i32(1)),
        kit.set(task(use("task"), "next"), kit.null()),
        kit.if_else(
            kit.is_null(kit.field(use("loop"), "tail")),
            kit.set(kit.field(use("loop"), "head"), use("task")),
            kit.set(task(kit.field(use("loop"), "tail"), "next"), use("task")),
        ),
        kit.set(kit.field(use("loop"), "tail"), use("task")),
    )
    # A message for the loop `loop`: a task (fresh, or woken from another thread), counted as pending for the group
    # until the loop drains it.
    kit.dependency(
        top,
        "executor_core_inbox_push",
        ["loop", "task"],
        ["type_pointer_loop", "type_pointer_void"],
        "type_void",
        atomic_add(group_field(kit.field(use("loop"), "group"), "pending"), 1),
        lock(kit.field(use("loop"), "inbox_mutex")),
        kit.set(task(use("task"), "inbox_next"), kit.null()),
        kit.if_else(
            kit.is_null(kit.field(use("loop"), "inbox_tail")),
            kit.set(kit.field(use("loop"), "inbox_head"), use("task")),
            kit.set(task(kit.field(use("loop"), "inbox_tail"), "inbox_next"), use("task")),
        ),
        kit.set(kit.field(use("loop"), "inbox_tail"), use("task")),
        unlock(kit.field(use("loop"), "inbox_mutex")),
        checked(uv("uv_async_send", kit.field(use("loop"), "async"))),
    )
    kit.dependency(
        top,
        "executor_core_adopt",
        ["loop", "task"],
        ["type_pointer_loop", "type_pointer_void"],
        "type_void",
        kit.set(task(use("task"), "loop"), kit.cast(use("loop"), "type_pointer_void")),
        kit.set(task(use("task"), "all_previous"), kit.null()),
        kit.set(task(use("task"), "all_next"), kit.field(use("loop"), "all")),
        kit.if_(
            not_null(kit.field(use("loop"), "all")),
            kit.set(task(kit.field(use("loop"), "all"), "all_previous"), use("task")),
        ),
        kit.set(kit.field(use("loop"), "all"), use("task")),
        increment(kit.field(use("loop"), "live"), 1),
        call("executor_core_wake_local", use("loop"), use("task")),
    )
    kit.dependency(
        top,
        "executor_core_task_free",
        ["task"],
        ["type_pointer_void"],
        "type_void",
        free(use("task")),
    )
    # A fresh task that arrived once its loop's run ended (spawned after a stop): destroyed unrun, as the tasks left
    # at the end are.
    kit.dependency(
        top,
        "executor_core_task_discard",
        ["task"],
        ["type_pointer_void"],
        "type_void",
        builder.call(
            kit.function_of(task(use("task"), "destroy"), "destroy_function_type"), task(use("task"), "frame")
        ),
        kit.if_(
            not_null(task(use("task"), "abort")),
            builder.call(
                kit.function_of(task(use("task"), "abort"), "abort_function_type"), task(use("task"), "context")
            ),
        ),
        free(task(use("task"), "frame")),
        call("executor_core_task_free", use("task")),
    )
    kit.dependency(
        top,
        "executor_core_inbox_drain",
        ["loop", "running"],
        ["type_pointer_loop", "type_i1"],
        "type_void",
        lock(kit.field(use("loop"), "inbox_mutex")),
        let("task", kit.field(use("loop"), "inbox_head")),
        kit.set(kit.field(use("loop"), "inbox_head"), kit.null()),
        kit.set(kit.field(use("loop"), "inbox_tail"), kit.null()),
        unlock(kit.field(use("loop"), "inbox_mutex")),
        kit.loop(
            "drain",
            kit.if_(kit.is_null(use("task")), kit.break_("drain")),
            let("next_task", task(use("task"), "inbox_next")),
            kit.if_else(
                kit.is_null(task(use("task"), "loop")),
                kit.if_else(
                    use("running"),
                    call("executor_core_adopt", use("loop"), use("task")),
                    call("executor_core_task_discard", use("task")),
                ),
                sequence(
                    let("was", atomic_subtract(task(use("task"), "in_flight"), 1)),
                    kit.if_else(
                        kit.not_equal(task(use("task"), "dead"), builder.number(0)),
                        kit.if_(kit.equal(use("was"), builder.number(1)), call("executor_core_task_free", use("task"))),
                        call("executor_core_wake_local", use("loop"), use("task")),
                    ),
                ),
            ),
            atomic_subtract(group_field(kit.field(use("loop"), "group"), "pending"), 1),
            kit.set(use("task"), use("next_task")),
        ),
    )
    kit.dependency(
        top,
        "executor_core_on_async",
        ["handle"],
        ["type_pointer_void"],
        "type_void",
        call(
            "executor_core_inbox_drain", kit.cast(uv("uv_handle_get_data", use("handle")), "type_pointer_loop"), true()
        ),
    )
    # --- the current loop ---
    kit.dependency(
        top,
        "executor_core_loop_at",
        ["group", "index"],
        ["type_pointer_group", "type_i32"],
        "type_pointer_loop",
        kit.if_(
            kit.or_(
                kit.less(use("index"), builder.number(0)),
                kit.greater_equal(use("index"), kit.field(use("group"), "count")),
            ),
            trap(),
        ),
        kit.return_(kit.add(kit.cast(kit.field(use("group"), "loops"), "type_pointer_loop"), use("index"))),
    )
    kit.dependency(
        top,
        "executor_core_stdio_hold",
        [],
        [],
        "type_void",
        *[
            kit.if_(
                kit.less(kit.library_call("libc_linux", "fcntl", i32(descriptor), i32(F_GETFD)), builder.number(0)),
                kit.if_(
                    kit.not_equal(
                        libc_call(
                            "open", kit.c_string("string_dev_null"), i32(O_WRONLY if descriptor == 0 else O_RDONLY)
                        ),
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
        "executor_core_loop_initialize",
        ["loop", "group", "index"],
        ["type_pointer_loop", "type_pointer_group", "type_i32"],
        "type_void",
        *[
            kit.set(kit.field(use("loop"), field_name), kit.null())
            for field_name, field_type in LOOP
            if field_type == "type_pointer_void"
        ],
        *[
            kit.set(kit.field(use("loop"), field_name), i32(0))
            for field_name, field_type in LOOP
            if field_type == "type_i32"
        ],
        # loop 0 is the group's thread's from the start; the others are their threads' once those run
        # (`executor_core_thread_main`)
        kit.set(kit.field(use("loop"), "thread_id"), kit.number(0, "type_usize")),
        kit.if_(
            kit.equal(use("index"), builder.number(0)),
            kit.set(kit.field(use("loop"), "thread_id"), uv("uv_thread_self", builder.tuple())),
        ),
        kit.set(kit.field(use("loop"), "group"), kit.cast(use("group"), "type_pointer_void")),
        kit.set(kit.field(use("loop"), "index"), use("index")),
        kit.set(kit.field(use("loop"), "uv"), allocate(uv("uv_loop_size", builder.tuple()))),
        checked(uv("uv_loop_init", kit.field(use("loop"), "uv"))),
        kit.set(kit.field(use("loop"), "inbox_mutex"), allocate(kit.number(uv_constant("mutex_size"), "type_usize"))),
        checked(uv("uv_mutex_init", kit.field(use("loop"), "inbox_mutex"))),
        kit.set(kit.field(use("loop"), "async"), allocate(uv("uv_handle_size", uv_constant("handle_async")))),
        checked(
            uv(
                "uv_async_init",
                kit.field(use("loop"), "uv"),
                kit.field(use("loop"), "async"),
                kit.function_pointer("executor_core_on_async"),
            )
        ),
        uv("uv_handle_set_data", kit.field(use("loop"), "async"), kit.cast(use("loop"), "type_pointer_void")),
        # the inbox's wakeup keeps no idle loop alive: `uv_run` returns when nothing else is pending
        uv("uv_unref", kit.field(use("loop"), "async")),
        kit.set(kit.field(use("loop"), "thread"), allocate(kit.number(uv_constant("thread_size"), "type_usize"))),
    )
    kit.dependency(
        top,
        "executor_core_group_new",
        ["count"],
        ["type_i32"],
        "type_pointer_group",
        kit.if_(kit.less(use("count"), builder.number(1)), trap()),
        kit.if_(
            kit.equal(
                call(
                    "atomic_add",
                    kit.cast_to(kit.global_pointer("executor_core_stdio_held"), kit.lower_use("type_pointer_i32")),
                    i32(1),
                ),
                builder.number(0),
            ),
            call("executor_core_stdio_hold"),
        ),
        let("group", kit.cast(allocate(size_of("type_pointer_group")), "type_pointer_group")),
        kit.set(kit.field(use("group"), "count"), use("count")),
        *[
            kit.set(kit.field(use("group"), field_name), i32(0))
            for field_name in ["waiting", "pending", "stopping", "stop_requested", "running", "handles"]
        ],
        kit.set(kit.field(use("group"), "mutex"), allocate(kit.number(uv_constant("mutex_size"), "type_usize"))),
        checked(uv("uv_mutex_init", kit.field(use("group"), "mutex"))),
        kit.set(
            kit.field(use("group"), "loops"),
            allocate(kit.multiply(size_of("type_pointer_loop"), kit.numeric_cast(use("count"), "type_usize"))),
        ),
        kit.for_(
            "i",
            0,
            use("count"),
            "loops",
            call(
                "executor_core_loop_initialize",
                call("executor_core_loop_at", use("group"), use("i")),
                use("group"),
                use("i"),
            ),
        ),
        kit.return_(use("group")),
    )
    # A loop used from a thread that is not its own: a bug.
    kit.dependency(
        top,
        "executor_core_loop_check",
        ["loop"],
        ["type_pointer_loop"],
        "type_void",
        kit.if_(builder.not_(here(use("loop"))), trap()),
    )
    kit.dependency(
        top,
        "executor_core_loop_uv",
        ["loop"],
        ["type_pointer_loop"],
        "type_pointer_void",
        kit.return_(kit.field(use("loop"), "uv")),
    )
    kit.dependency(
        top,
        "executor_core_now",
        ["loop"],
        ["type_pointer_loop"],
        "type_u64",
        call("executor_core_loop_check", use("loop")),
        kit.return_(uv("uv_now", kit.field(use("loop"), "uv"))),
    )
    # The handles the typed layer hands out for a loop are counted on its group (any thread's): a group torn down
    # while one is held is a bug.
    kit.dependency(
        top,
        "executor_core_loop_hold",
        ["loop"],
        ["type_pointer_loop"],
        "type_void",
        atomic_add(group_field(kit.field(use("loop"), "group"), "handles"), 1),
    )
    kit.dependency(
        top,
        "executor_core_loop_release",
        ["loop"],
        ["type_pointer_loop"],
        "type_void",
        atomic_subtract(group_field(kit.field(use("loop"), "group"), "handles"), 1),
    )

    # --- waking a task: on its own thread the ready list, from another its loop's inbox ---
    kit.dependency(
        top,
        "executor_core_wake",
        ["task"],
        ["type_pointer_void"],
        "type_void",
        kit.if_(kit.is_null(use("task")), kit.return_()),
        let("loop", kit.cast(task(use("task"), "loop"), "type_pointer_loop")),
        kit.if_(here(use("loop")), call("executor_core_wake_local", use("loop"), use("task")), kit.return_()),
        atomic_add(task(use("task"), "in_flight"), 1),
        call("executor_core_inbox_push", use("loop"), use("task")),
    )
    # --- spawning and ending tasks ---
    kit.dependency(
        top,
        "executor_core_spawn_at",
        ["loop", "frame", "resume", "destroy", "end", "abort", "context"],
        [
            "type_pointer_loop",
            "type_pointer_void",
            "type_pointer_void",
            "type_pointer_void",
            "type_pointer_void",
            "type_pointer_void",
            "type_pointer_void",
        ],
        "type_void",
        let("task", allocate(size_of("type_pointer_task"))),
        kit.set(task(use("task"), "resume"), use("resume")),
        kit.set(task(use("task"), "destroy"), use("destroy")),
        kit.set(task(use("task"), "frame"), use("frame")),
        kit.set(task(use("task"), "end"), use("end")),
        kit.set(task(use("task"), "abort"), use("abort")),
        kit.set(task(use("task"), "context"), use("context")),
        *[
            kit.set(task(use("task"), field_name), kit.null())
            for field_name in ["next", "inbox_next", "all_next", "all_previous", "loop"]
        ],
        *[kit.set(task(use("task"), field_name), i32(0)) for field_name in ["queued", "in_flight", "dead"]],
        kit.if_(here(use("loop")), call("executor_core_adopt", use("loop"), use("task")), kit.return_()),
        call("executor_core_inbox_push", use("loop"), use("task")),
    )
    kit.dependency(
        top,
        "executor_core_spawn_local",
        ["loop", "frame", "resume", "destroy"],
        ["type_pointer_loop", "type_pointer_void", "type_pointer_void", "type_pointer_void"],
        "type_void",
        call("executor_core_loop_check", use("loop")),
        call(
            "executor_core_spawn_at",
            use("loop"),
            use("frame"),
            use("resume"),
            use("destroy"),
            kit.null(),
            kit.null(),
            kit.null(),
        ),
    )
    # A task leaving its loop (ended or destroyed): its frame freed, its memory once no wake is in flight.
    kit.dependency(
        top,
        "executor_core_task_gone",
        ["loop", "task"],
        ["type_pointer_loop", "type_pointer_void"],
        "type_void",
        let("next_task", task(use("task"), "all_next")),
        let("previous_task", task(use("task"), "all_previous")),
        kit.if_(not_null(use("next_task")), kit.set(task(use("next_task"), "all_previous"), use("previous_task"))),
        kit.if_else(
            not_null(use("previous_task")),
            kit.set(task(use("previous_task"), "all_next"), use("next_task")),
            kit.set(kit.field(use("loop"), "all"), use("next_task")),
        ),
        free(task(use("task"), "frame")),
        increment(kit.field(use("loop"), "live"), -1),
        kit.set(task(use("task"), "dead"), i32(1)),
        kit.if_(
            kit.equal(atomic_load(task(use("task"), "in_flight")), builder.number(0)),
            call("executor_core_task_free", use("task")),
        ),
    )
    kit.dependency(
        top,
        "executor_core_task_end",
        ["loop", "task"],
        ["type_pointer_loop", "type_pointer_void"],
        "type_void",
        kit.if_(
            not_null(task(use("task"), "end")),
            builder.call(
                kit.function_of(task(use("task"), "end"), "end_function_type"),
                builder.tuple(task(use("task"), "frame"), task(use("task"), "context")),
            ),
        ),
        call("executor_core_task_gone", use("loop"), use("task")),
    )
    kit.dependency(
        top,
        "executor_core_task_abort",
        ["loop", "task"],
        ["type_pointer_loop", "type_pointer_void"],
        "type_void",
        builder.call(
            kit.function_of(task(use("task"), "destroy"), "destroy_function_type"), task(use("task"), "frame")
        ),
        kit.if_(
            not_null(task(use("task"), "abort")),
            builder.call(
                kit.function_of(task(use("task"), "abort"), "abort_function_type"), task(use("task"), "context")
            ),
        ),
        call("executor_core_task_gone", use("loop"), use("task")),
    )
    kit.dependency(
        top,
        "executor_core_group_stopping",
        ["group"],
        ["type_pointer_group"],
        "type_void",
        atomic_store(kit.field(use("group"), "stopping"), 1),
        kit.for_(
            "i",
            0,
            kit.field(use("group"), "count"),
            "loops",
            checked(uv("uv_async_send", loop_field(call("executor_core_loop_at", use("group"), use("i")), "async"))),
        ),
    )
    kit.dependency(
        top,
        "executor_core_stop",
        ["group"],
        ["type_pointer_group"],
        "type_void",
        atomic_store(kit.field(use("group"), "stop_requested"), 1),
        call("executor_core_group_stopping", use("group")),
    )

    # --- operations ---
    kit.dependency(
        top,
        "executor_core_operation_new",
        ["loop", "request_size"],
        ["type_pointer_loop", "type_usize"],
        "type_pointer_operation",
        call("executor_core_loop_check", use("loop")),
        let("operation", as_operation(allocate(size_of("type_pointer_operation")))),
        *[
            kit.set(operation_field(use("operation"), field_name), kit.null())
            for field_name, field_type in OPERATION
            if field_type == "type_pointer_void" and field_name not in ("request", "loop")
        ],
        kit.set(operation_field(use("operation"), "loop"), kit.cast(use("loop"), "type_pointer_void")),
        kit.set(operation_field(use("operation"), "request"), allocate(use("request_size"))),
        kit.set(operation_field(use("operation"), "capacity"), kit.number(0, "type_usize")),
        kit.set(operation_field(use("operation"), "offset"), kit.number(0, "type_usize")),
        *[
            kit.set(operation_field(use("operation"), field_name), i32(0))
            for field_name in ["done", "abandoned", "timed"]
        ],
        kit.set(operation_field(use("operation"), "result"), kit.number(0, "type_i64")),
        kit.return_(use("operation")),
    )
    kit.dependency(
        top,
        "executor_core_operation_free",
        ["operation"],
        ["type_pointer_operation"],
        "type_void",
        free(operation_field(use("operation"), "request")),
        kit.if_(
            not_null(operation_field(use("operation"), "auxiliary")),
            free(operation_field(use("operation"), "auxiliary")),
        ),
        # `data` is the operation's: plain bytes, or an owned value it drops through `data_drop`
        kit.if_else(
            kit.is_null(operation_field(use("operation"), "data_drop")),
            kit.if_(
                not_null(operation_field(use("operation"), "data")), free(operation_field(use("operation"), "data"))
            ),
            builder.call(
                kit.function_of(operation_field(use("operation"), "data_drop"), "data_drop_function_type"),
                operation_field(use("operation"), "data"),
            ),
        ),
        free(kit.cast(use("operation"), "type_pointer_void")),
    )
    kit.dependency(
        top,
        "executor_core_timer_closed",
        ["handle"],
        ["type_pointer_void"],
        "type_void",
        increment(loop_field(uv("uv_handle_get_data", use("handle")), "detached"), -1),
        free(use("handle")),
    )
    kit.dependency(
        top,
        "executor_core_operation_disarm",
        ["operation"],
        ["type_pointer_operation"],
        "type_void",
        let("timer", operation_field(use("operation"), "timer")),
        kit.if_(kit.is_null(use("timer")), kit.return_()),
        kit.set(operation_field(use("operation"), "timer"), kit.null()),
        increment(kit.field(operation_loop(use("operation")), "detached"), 1),
        # (the closing timer names its loop, the operation may be gone when it closes)
        uv("uv_handle_set_data", use("timer"), operation_field(use("operation"), "loop")),
        uv("uv_close", use("timer"), kit.function_pointer("executor_core_timer_closed")),
    )
    kit.dependency(
        top,
        "executor_core_operation_finish",
        ["operation", "result"],
        ["type_pointer_operation", "type_i64"],
        "type_void",
        call("executor_core_operation_disarm", use("operation")),
        # Released by its owner while pending: nobody waits, the operation goes once libuv is done with it.
        kit.if_(
            kit.not_equal(operation_field(use("operation"), "abandoned"), builder.number(0)),
            increment(kit.field(operation_loop(use("operation")), "detached"), -1),
            call("executor_core_operation_free", use("operation")),
            kit.return_(),
        ),
        kit.set(operation_field(use("operation"), "result"), use("result")),
        kit.set(operation_field(use("operation"), "done"), i32(1)),
        call("executor_core_wake", operation_field(use("operation"), "task")),
    )
    kit.dependency(
        top,
        "executor_core_operation_done",
        ["operation"],
        ["type_pointer_operation"],
        "type_i1",
        kit.if_(kit.not_equal(operation_field(use("operation"), "done"), builder.number(0)), kit.return_(true())),
        kit.if_(kit.not_equal(operation_field(use("operation"), "timed"), builder.number(0)), kit.return_(true())),
        kit.set(operation_field(use("operation"), "task"), kit.field(operation_loop(use("operation")), "current")),
        kit.return_(false()),
    )
    kit.dependency(
        top,
        "executor_core_operation_take",
        ["operation"],
        ["type_pointer_operation"],
        "type_i64",
        kit.if_(
            kit.not_equal(operation_field(use("operation"), "done"), builder.number(0)),
            kit.return_(operation_field(use("operation"), "result")),
        ),
        kit.return_(kit.numeric_cast(uv_constant("e_timedout"), "type_i64")),
    )
    # The deadline of an operation: past `milliseconds` it is ready, its outcome `uv.e_timedout`, and releasing it (as
    # awaiting does) cancels what is still running.
    kit.dependency(
        top,
        "executor_core_on_operation_timer",
        ["handle"],
        ["type_pointer_void"],
        "type_void",
        let("operation", as_operation(uv("uv_handle_get_data", use("handle")))),
        call("executor_core_operation_disarm", use("operation")),
        kit.set(operation_field(use("operation"), "timed"), i32(1)),
        call("executor_core_wake", operation_field(use("operation"), "task")),
    )
    kit.dependency(
        top,
        "executor_core_operation_arm",
        ["operation", "milliseconds"],
        ["type_pointer_operation", "type_u64"],
        "type_pointer_operation",
        kit.if_(
            kit.not_equal(operation_field(use("operation"), "done"), builder.number(0)), kit.return_(use("operation"))
        ),
        # a deadline already set is replaced
        call("executor_core_operation_disarm", use("operation")),
        let("handle", allocate(uv("uv_handle_size", uv_constant("handle_timer")))),
        checked(uv("uv_timer_init", kit.field(operation_loop(use("operation")), "uv"), use("handle"))),
        uv("uv_handle_set_data", use("handle"), kit.cast(use("operation"), "type_pointer_void")),
        kit.set(operation_field(use("operation"), "timer"), use("handle")),
        checked(
            uv(
                "uv_timer_start",
                use("handle"),
                kit.function_pointer("executor_core_on_operation_timer"),
                use("milliseconds"),
                kit.number(0, "type_u64"),
            )
        ),
        kit.return_(use("operation")),
    )
    kit.dependency(
        top,
        "executor_core_operation_release",
        ["operation"],
        ["type_pointer_operation"],
        "type_void",
        call("executor_core_operation_disarm", use("operation")),
        kit.if_(
            kit.not_equal(operation_field(use("operation"), "done"), builder.number(0)),
            call("executor_core_operation_free", use("operation")),
            kit.return_(),
        ),
        kit.set(operation_field(use("operation"), "abandoned"), i32(1)),
        increment(kit.field(operation_loop(use("operation")), "detached"), 1),
        let("cancel", operation_field(use("operation"), "cancel")),
        kit.if_(
            not_null(use("cancel")),
            kit.set(operation_field(use("operation"), "cancel"), kit.null()),
            builder.call(kit.function_of(use("cancel"), "cancel_function_type"), use("operation")),
        ),
    )

    # --- stdout: blocking writes of fd 1 on the thread pool (`uv_fs_write`), one in flight at a time per loop
    # (`out_current`), the rest queued in order (`out_head`/`out_tail`, `operation.next`); a short write continues from
    # where it stopped (`operation.offset` of `operation.capacity`). The completion callback resubmits, so the write
    # stores its address (`out_callback`) for the submit. ---
    kit.dependency(
        top,
        "executor_core_stdout_submit",
        ["operation"],
        ["type_pointer_operation"],
        "type_i32",
        kit.set(
            kit.field(operation_loop(use("operation")), "out_current"), kit.cast(use("operation"), "type_pointer_void")
        ),
        let("buffer", kit.cast(operation_field(use("operation"), "auxiliary"), "type_pointer_uv_buf")),
        kit.set(
            kit.field(use("buffer"), "base"),
            kit.add(
                kit.cast(operation_field(use("operation"), "data"), "type_pointer_u8"),
                operation_field(use("operation"), "offset"),
            ),
        ),
        kit.set(
            kit.field(use("buffer"), "len"),
            kit.subtract(operation_field(use("operation"), "capacity"), operation_field(use("operation"), "offset")),
        ),
        let(
            "status",
            uv(
                "uv_fs_write",
                kit.field(operation_loop(use("operation")), "uv"),
                operation_field(use("operation"), "request"),
                i32(1),
                use("buffer"),
                kit.number(1, "type_u32"),
                kit.number(-1, "type_i64"),
                kit.field(operation_loop(use("operation")), "out_callback"),
            ),
        ),
        kit.if_(
            kit.less(use("status"), builder.number(0)),
            uv("uv_fs_req_cleanup", operation_field(use("operation"), "request")),
            kit.set(kit.field(operation_loop(use("operation")), "out_current"), kit.null()),
        ),
        kit.return_(use("status")),
    )
    kit.dependency(
        top,
        "executor_core_stdout_pump",
        ["loop"],
        ["type_pointer_loop"],
        "type_void",
        kit.loop(
            "pump",
            kit.if_(not_null(kit.field(use("loop"), "out_current")), kit.break_("pump")),
            let("next_operation", kit.field(use("loop"), "out_head")),
            kit.if_(kit.is_null(use("next_operation")), kit.break_("pump")),
            kit.set(kit.field(use("loop"), "out_head"), operation_field(as_operation(use("next_operation")), "next")),
            kit.if_(
                kit.is_null(kit.field(use("loop"), "out_head")),
                kit.set(kit.field(use("loop"), "out_tail"), kit.null()),
            ),
            let("status", call("executor_core_stdout_submit", as_operation(use("next_operation")))),
            kit.if_(
                kit.less(use("status"), builder.number(0)),
                call(
                    "executor_core_operation_finish",
                    as_operation(use("next_operation")),
                    kit.numeric_cast(use("status"), "type_i64"),
                ),
            ),
        ),
    )
    kit.dependency(
        top,
        "executor_core_on_stdout",
        ["request"],
        ["type_pointer_void"],
        "type_void",
        let("result", kit.numeric_cast(uv("uv_fs_get_result", use("request")), "type_i64")),
        uv("uv_fs_req_cleanup", use("request")),
        let("operation", as_operation(uv("uv_req_get_data", use("request")))),
        # (the loop read before the finish: an abandoned operation is freed by it)
        let("loop", operation_loop(use("operation"))),
        kit.set(kit.field(use("loop"), "out_current"), kit.null()),
        kit.if_else(
            kit.less(use("result"), builder.number(0)),
            call("executor_core_operation_finish", use("operation"), use("result")),
            sequence(
                kit.set(
                    operation_field(use("operation"), "offset"),
                    kit.add(operation_field(use("operation"), "offset"), kit.wrap(use("result"), "type_usize")),
                ),
                kit.if_else(
                    kit.less(
                        operation_field(use("operation"), "offset"), operation_field(use("operation"), "capacity")
                    ),
                    sequence(
                        let("status", call("executor_core_stdout_submit", use("operation"))),
                        kit.if_(
                            kit.less(use("status"), builder.number(0)),
                            call(
                                "executor_core_operation_finish",
                                use("operation"),
                                kit.numeric_cast(use("status"), "type_i64"),
                            ),
                        ),
                    ),
                    call(
                        "executor_core_operation_finish",
                        use("operation"),
                        kit.numeric_cast(operation_field(use("operation"), "capacity"), "type_i64"),
                    ),
                ),
            ),
        ),
        call("executor_core_stdout_pump", use("loop")),
    )
    # Released while queued: it leaves the queue; in flight, the write runs on and frees it.
    kit.dependency(
        top,
        "executor_core_stdout_cancel",
        ["operation"],
        ["type_pointer_operation"],
        "type_void",
        kit.if_(
            kit.equal(
                kit.to_integer(kit.field(operation_loop(use("operation")), "out_current")),
                kit.to_integer(use("operation")),
            ),
            kit.return_(),
        ),
        let("previous", kit.null()),
        let("current", kit.field(operation_loop(use("operation")), "out_head")),
        kit.loop(
            "unlink",
            kit.if_(kit.is_null(use("current")), kit.break_("unlink")),
            kit.if_(
                kit.equal(kit.to_integer(use("current")), kit.to_integer(use("operation"))),
                kit.if_else(
                    kit.is_null(use("previous")),
                    kit.set(
                        kit.field(operation_loop(use("operation")), "out_head"),
                        operation_field(use("operation"), "next"),
                    ),
                    kit.set(
                        operation_field(as_operation(use("previous")), "next"),
                        operation_field(use("operation"), "next"),
                    ),
                ),
                kit.if_(
                    kit.equal(
                        kit.to_integer(kit.field(operation_loop(use("operation")), "out_tail")),
                        kit.to_integer(use("operation")),
                    ),
                    kit.set(kit.field(operation_loop(use("operation")), "out_tail"), use("previous")),
                ),
                kit.break_("unlink"),
            ),
            kit.set(use("previous"), use("current")),
            kit.set(use("current"), operation_field(as_operation(use("current")), "next")),
        ),
        call(
            "executor_core_operation_finish", use("operation"), kit.numeric_cast(uv_constant("e_canceled"), "type_i64")
        ),
    )
    kit.dependency(
        top,
        "executor_core_stdout_raw",
        ["loop", "data", "length"],
        ["type_pointer_loop", "type_pointer_u8", "type_usize"],
        "type_pointer_operation",
        kit.set(kit.field(use("loop"), "out_callback"), kit.function_pointer("executor_core_on_stdout")),
        let("operation", call("executor_core_operation_new", use("loop"), uv("uv_req_size", uv_constant("req_fs")))),
        let("copy", allocate(use("length"))),
        libc_call("memcpy", use("copy"), kit.cast(use("data"), "type_pointer_void"), use("length")),
        kit.set(operation_field(use("operation"), "data"), use("copy")),
        let("buffer", kit.cast(allocate(size_of("type_pointer_uv_buf")), "type_pointer_uv_buf")),
        kit.set(operation_field(use("operation"), "auxiliary"), kit.cast(use("buffer"), "type_pointer_void")),
        kit.set(kit.field(use("buffer"), "base"), kit.cast(use("copy"), "type_pointer_u8")),
        kit.set(kit.field(use("buffer"), "len"), use("length")),
        kit.set(operation_field(use("operation"), "capacity"), use("length")),
        uv(
            "uv_req_set_data",
            operation_field(use("operation"), "request"),
            kit.cast(use("operation"), "type_pointer_void"),
        ),
        kit.set(operation_field(use("operation"), "cancel"), kit.function_pointer("executor_core_stdout_cancel")),
        kit.if_else(
            kit.is_null(kit.field(operation_loop(use("operation")), "out_tail")),
            kit.set(
                kit.field(operation_loop(use("operation")), "out_head"),
                kit.cast(use("operation"), "type_pointer_void"),
            ),
            kit.set(
                operation_field(as_operation(kit.field(operation_loop(use("operation")), "out_tail")), "next"),
                kit.cast(use("operation"), "type_pointer_void"),
            ),
        ),
        kit.set(
            kit.field(operation_loop(use("operation")), "out_tail"), kit.cast(use("operation"), "type_pointer_void")
        ),
        call("executor_core_stdout_pump", use("loop")),
        kit.return_(use("operation")),
    )

    # --- running ---
    kit.dependency(
        top,
        "executor_core_settle",
        ["loop"],
        ["type_pointer_loop"],
        "type_void",
        kit.loop(
            "settle",
            kit.if_(
                kit.and_(
                    kit.equal(kit.field(use("loop"), "detached"), builder.number(0)),
                    kit.is_null(kit.field(use("loop"), "out_current")),
                ),
                kit.break_("settle"),
            ),
            kit.if_(
                kit.equal(uv("uv_run", kit.field(use("loop"), "uv"), uv_constant("run_once")), builder.number(0)),
                kit.break_("settle"),
            ),
        ),
    )
    kit.dependency(
        top,
        "executor_core_run_loop",
        ["loop"],
        ["type_pointer_loop"],
        "type_void",
        let("group", kit.cast(kit.field(use("loop"), "group"), "type_pointer_group")),
        kit.set(kit.field(use("loop"), "running"), i32(1)),
        kit.loop(
            "run",
            kit.loop(
                "drain",
                let("task", kit.field(use("loop"), "head")),
                kit.if_(kit.is_null(use("task")), kit.break_("drain")),
                kit.set(kit.field(use("loop"), "head"), task(use("task"), "next")),
                kit.if_(
                    kit.is_null(kit.field(use("loop"), "head")), kit.set(kit.field(use("loop"), "tail"), kit.null())
                ),
                kit.set(task(use("task"), "queued"), i32(0)),
                kit.set(kit.field(use("loop"), "current"), use("task")),
                let(
                    "done",
                    builder.call(
                        kit.function_of(task(use("task"), "resume"), "resume_function_type"), task(use("task"), "frame")
                    ),
                ),
                kit.set(kit.field(use("loop"), "current"), kit.null()),
                kit.if_(use("done"), call("executor_core_task_end", use("loop"), use("task"))),
            ),
            kit.if_(
                kit.not_equal(atomic_load(kit.field(use("group"), "stopping")), builder.number(0)), kit.break_("run")
            ),
            let("active", uv("uv_run", kit.field(use("loop"), "uv"), uv_constant("run_once"))),
            kit.if_(not_null(kit.field(use("loop"), "head")), kit.continue_("run")),
            kit.if_(kit.not_equal(use("active"), builder.number(0)), kit.continue_("run")),
            # Nothing to do here: the last loop to find that, with no inbox message in flight, ends the group (the
            # remaining tasks wait for what never comes); any other waits for its inbox.
            lock(kit.field(use("group"), "mutex")),
            increment(kit.field(use("group"), "waiting"), 1),
            let(
                "all_waiting",
                kit.and_(
                    kit.equal(kit.field(use("group"), "waiting"), kit.field(use("group"), "count")),
                    kit.equal(atomic_load(kit.field(use("group"), "pending")), builder.number(0)),
                ),
            ),
            unlock(kit.field(use("group"), "mutex")),
            kit.if_(use("all_waiting"), call("executor_core_group_stopping", use("group")), kit.break_("run")),
            uv("uv_ref", kit.field(use("loop"), "async")),
            uv("uv_run", kit.field(use("loop"), "uv"), uv_constant("run_once")),
            uv("uv_unref", kit.field(use("loop"), "async")),
            lock(kit.field(use("group"), "mutex")),
            increment(kit.field(use("group"), "waiting"), -1),
            unlock(kit.field(use("group"), "mutex")),
        ),
        # the tasks left are destroyed: their frames' drop glue releases what they hold
        kit.set(kit.field(use("loop"), "stuck"), kit.field(use("loop"), "live")),
        kit.if_(
            kit.greater(kit.field(use("loop"), "live"), builder.number(0)),
            kit.set(kit.field(use("loop"), "stopping"), i32(1)),
            kit.loop(
                "teardown",
                let("task", kit.field(use("loop"), "all")),
                kit.if_(kit.is_null(use("task")), kit.break_("teardown")),
                call("executor_core_task_abort", use("loop"), use("task")),
            ),
            kit.set(kit.field(use("loop"), "stopping"), i32(0)),
            kit.set(kit.field(use("loop"), "head"), kit.null()),
            kit.set(kit.field(use("loop"), "tail"), kit.null()),
        ),
        call("executor_core_settle", use("loop")),
        # messages that arrived meanwhile: wakes of tasks now gone are dropped, fresh tasks destroyed unrun
        call("executor_core_inbox_drain", use("loop"), false()),
        kit.set(kit.field(use("loop"), "running"), i32(0)),
    )
    kit.dependency(
        top,
        "executor_core_thread_main",
        ["argument"],
        ["type_pointer_void"],
        "type_void",
        thread_id_store(kit.cast(use("argument"), "type_pointer_loop"), uv("uv_thread_self", builder.tuple())),
        call("executor_core_run_loop", kit.cast(use("argument"), "type_pointer_loop")),
        # (the thread's id may be reused by a later thread: the loop is nobody's again)
        thread_id_store(kit.cast(use("argument"), "type_pointer_loop"), kit.number(0, "type_usize")),
    )
    kit.dependency(
        top,
        "executor_core_run",
        ["group"],
        ["type_pointer_group"],
        "type_i32",
        # from inside a task, while running, or from a thread other than the group's: a bug
        kit.if_(kit.not_equal(kit.field(use("group"), "running"), builder.number(0)), trap()),
        call("executor_core_loop_check", call("executor_core_loop_at", use("group"), i32(0))),
        kit.set(kit.field(use("group"), "running"), i32(1)),
        atomic_store(kit.field(use("group"), "stopping"), 0),
        atomic_store(kit.field(use("group"), "stop_requested"), 0),
        kit.set(kit.field(use("group"), "waiting"), i32(0)),
        kit.for_(
            "i",
            1,
            kit.field(use("group"), "count"),
            "start",
            let("loop", call("executor_core_loop_at", use("group"), use("i"))),
            checked(
                uv(
                    "uv_thread_create",
                    kit.field(use("loop"), "thread"),
                    kit.function_pointer("executor_core_thread_main"),
                    kit.cast(use("loop"), "type_pointer_void"),
                )
            ),
        ),
        call("executor_core_run_loop", call("executor_core_loop_at", use("group"), i32(0))),
        let("stuck", i32(0)),
        kit.for_(
            "j",
            0,
            kit.field(use("group"), "count"),
            "join",
            let("loop", call("executor_core_loop_at", use("group"), use("j"))),
            kit.if_(
                kit.greater(use("j"), builder.number(0)),
                checked(uv("uv_thread_join", kit.field(use("loop"), "thread"))),
            ),
            kit.set(use("stuck"), kit.add(use("stuck"), kit.field(use("loop"), "stuck"))),
        ),
        kit.if_(
            kit.not_equal(atomic_load(kit.field(use("group"), "stop_requested")), builder.number(0)),
            kit.set(use("stuck"), i32(0)),
        ),
        kit.set(kit.field(use("group"), "running"), i32(0)),
        kit.return_(use("stuck")),
    )
    kit.dependency(
        top,
        "executor_core_teardown",
        ["group"],
        ["type_pointer_group"],
        "type_void",
        kit.if_(kit.not_equal(kit.field(use("group"), "running"), builder.number(0)), trap()),
        kit.if_(kit.not_equal(atomic_load(kit.field(use("group"), "handles")), builder.number(0)), trap()),
        kit.for_(
            "i",
            0,
            kit.field(use("group"), "count"),
            "close",
            let("loop", call("executor_core_loop_at", use("group"), use("i"))),
            kit.if_(kit.not_equal(kit.field(use("loop"), "live"), builder.number(0)), trap()),
            uv("uv_close", kit.field(use("loop"), "async"), kit.null()),
            uv("uv_run", kit.field(use("loop"), "uv"), uv_constant("run_default")),
            # a handle still open (a stream, a signal watch) fails the close: a bug
            checked(uv("uv_loop_close", kit.field(use("loop"), "uv"))),
            free(kit.field(use("loop"), "uv")),
            free(kit.field(use("loop"), "async")),
            uv("uv_mutex_destroy", kit.field(use("loop"), "inbox_mutex")),
            free(kit.field(use("loop"), "inbox_mutex")),
            free(kit.field(use("loop"), "thread")),
        ),
        uv("uv_mutex_destroy", kit.field(use("group"), "mutex")),
        free(kit.field(use("group"), "mutex")),
        free(kit.field(use("group"), "loops")),
        free(kit.cast(use("group"), "type_pointer_void")),
        uv("uv_library_shutdown", builder.tuple()),
    )

    # --- channels ---
    kit.dependency(
        top,
        "executor_core_channel_new",
        ["element_size"],
        ["type_usize"],
        "type_pointer_channel",
        let("channel", kit.cast(allocate(size_of("type_pointer_channel")), "type_pointer_channel")),
        kit.set(kit.field(use("channel"), "mutex"), allocate(kit.number(uv_constant("mutex_size"), "type_usize"))),
        checked(uv("uv_mutex_init", kit.field(use("channel"), "mutex"))),
        *[kit.set(kit.field(use("channel"), field_name), kit.null()) for field_name in ["head", "tail", "waiter"]],
        kit.set(kit.field(use("channel"), "element_size"), use("element_size")),
        # the receiver alone holds it: senders are added (a channel with no sender reads as closed)
        kit.set(kit.field(use("channel"), "senders"), i32(0)),
        kit.set(kit.field(use("channel"), "references"), i32(1)),
        kit.set(kit.field(use("channel"), "receiver"), i32(1)),
        kit.return_(use("channel")),
    )
    kit.dependency(
        top,
        "executor_core_channel_node_new",
        ["channel"],
        ["type_pointer_channel"],
        "type_pointer_void",
        let(
            "node",
            allocate(kit.add(kit.number(NODE_HEADER, "type_usize"), kit.field(use("channel"), "element_size"))),
        ),
        kit.set(kit.field(kit.cast(use("node"), "type_pointer_receive"), "channel"), kit.null()),
        kit.set(kit.field(kit.cast(use("node"), "type_pointer_receive"), "task"), kit.null()),
        kit.return_(use("node")),
    )

    # (a node's header is read as a `receive` struct: two pointers, the first the next node)
    def node_next(node):
        return kit.field(kit.cast(node, "type_pointer_receive"), "channel")

    kit.dependency(
        top,
        "executor_core_channel_node_element",
        ["node"],
        ["type_pointer_void"],
        "type_pointer_void",
        kit.return_(
            kit.cast(
                kit.add(kit.cast(use("node"), "type_pointer_u8"), kit.number(NODE_HEADER, "type_usize")),
                "type_pointer_void",
            )
        ),
    )
    kit.dependency(
        top, "executor_core_channel_node_free", ["node"], ["type_pointer_void"], "type_void", free(use("node"))
    )
    kit.dependency(
        top,
        "executor_core_channel_wake_waiter",
        ["channel"],
        ["type_pointer_channel"],
        "type_void",
        let("waiter", kit.field(use("channel"), "waiter")),
        kit.if_(kit.is_null(use("waiter")), kit.return_()),
        kit.set(kit.field(use("channel"), "waiter"), kit.null()),
        call("executor_core_wake", use("waiter")),
    )
    kit.dependency(
        top,
        "executor_core_channel_push",
        ["channel", "node"],
        ["type_pointer_channel", "type_pointer_void"],
        "type_i32",
        lock(kit.field(use("channel"), "mutex")),
        kit.if_(
            kit.equal(kit.field(use("channel"), "receiver"), builder.number(0)),
            unlock(kit.field(use("channel"), "mutex")),
            kit.return_(kit.number(uv_constant("e_canceled"), "type_i32")),
        ),
        kit.set(node_next(use("node")), kit.null()),
        kit.if_else(
            kit.is_null(kit.field(use("channel"), "tail")),
            kit.set(kit.field(use("channel"), "head"), use("node")),
            kit.set(node_next(kit.field(use("channel"), "tail")), use("node")),
        ),
        kit.set(kit.field(use("channel"), "tail"), use("node")),
        call("executor_core_channel_wake_waiter", use("channel")),
        unlock(kit.field(use("channel"), "mutex")),
        kit.return_(i32(0)),
    )
    kit.dependency(
        top,
        "executor_core_channel_pop",
        ["channel"],
        ["type_pointer_channel"],
        "type_pointer_void",
        lock(kit.field(use("channel"), "mutex")),
        let("node", kit.field(use("channel"), "head")),
        kit.if_(
            not_null(use("node")),
            kit.set(kit.field(use("channel"), "head"), node_next(use("node"))),
            kit.if_(
                kit.is_null(kit.field(use("channel"), "head")),
                kit.set(kit.field(use("channel"), "tail"), kit.null()),
            ),
        ),
        unlock(kit.field(use("channel"), "mutex")),
        kit.return_(use("node")),
    )
    kit.dependency(
        top,
        "executor_core_channel_sender_add",
        ["channel"],
        ["type_pointer_channel"],
        "type_void",
        atomic_add(kit.field(use("channel"), "senders"), 1),
        atomic_add(kit.field(use("channel"), "references"), 1),
    )
    kit.dependency(
        top,
        "executor_core_channel_release",
        ["channel"],
        ["type_pointer_channel"],
        "type_void",
        kit.if_(
            kit.not_equal(atomic_subtract(kit.field(use("channel"), "references"), 1), builder.number(1)),
            kit.return_(),
        ),
        uv("uv_mutex_destroy", kit.field(use("channel"), "mutex")),
        free(kit.field(use("channel"), "mutex")),
        free(kit.cast(use("channel"), "type_pointer_void")),
    )
    kit.dependency(
        top,
        "executor_core_channel_sender_release",
        ["channel"],
        ["type_pointer_channel"],
        "type_void",
        kit.if_(
            kit.equal(atomic_subtract(kit.field(use("channel"), "senders"), 1), builder.number(1)),
            lock(kit.field(use("channel"), "mutex")),
            call("executor_core_channel_wake_waiter", use("channel")),
            unlock(kit.field(use("channel"), "mutex")),
        ),
        call("executor_core_channel_release", use("channel")),
    )
    kit.dependency(
        top,
        "executor_core_channel_receiver_close",
        ["channel"],
        ["type_pointer_channel"],
        "type_void",
        lock(kit.field(use("channel"), "mutex")),
        kit.set(kit.field(use("channel"), "receiver"), i32(0)),
        unlock(kit.field(use("channel"), "mutex")),
    )
    kit.dependency(
        top,
        "executor_core_receive_new",
        ["channel"],
        ["type_pointer_channel"],
        "type_pointer_receive",
        let("receive", kit.cast(allocate(size_of("type_pointer_receive")), "type_pointer_receive")),
        kit.set(kit.field(use("receive"), "channel"), kit.cast(use("channel"), "type_pointer_void")),
        kit.set(kit.field(use("receive"), "task"), kit.null()),
        kit.set(kit.field(use("receive"), "buffer"), allocate(kit.field(use("channel"), "element_size"))),
        kit.return_(use("receive")),
    )
    kit.dependency(
        top,
        "executor_core_receive_ready",
        ["loop", "receive"],
        ["type_pointer_loop", "type_pointer_receive"],
        "type_i1",
        call("executor_core_loop_check", use("loop")),
        let("channel", kit.cast(kit.field(use("receive"), "channel"), "type_pointer_channel")),
        lock(kit.field(use("channel"), "mutex")),
        let(
            "ready",
            kit.or_(
                not_null(kit.field(use("channel"), "head")),
                kit.equal(atomic_load(kit.field(use("channel"), "senders")), builder.number(0)),
            ),
        ),
        kit.if_else(
            use("ready"),
            sequence(
                kit.set(kit.field(use("channel"), "waiter"), kit.null()),
                kit.set(kit.field(use("receive"), "task"), kit.null()),
            ),
            sequence(
                kit.set(kit.field(use("receive"), "task"), kit.field(use("loop"), "current")),
                kit.set(kit.field(use("channel"), "waiter"), kit.field(use("loop"), "current")),
            ),
        ),
        unlock(kit.field(use("channel"), "mutex")),
        kit.return_(use("ready")),
    )
    kit.dependency(
        top,
        "executor_core_receive_take",
        ["receive"],
        ["type_pointer_receive"],
        "type_pointer_void",
        let("channel", kit.cast(kit.field(use("receive"), "channel"), "type_pointer_channel")),
        let("node", call("executor_core_channel_pop", use("channel"))),
        kit.if_(kit.is_null(use("node")), kit.return_(kit.null())),
        libc_call(
            "memcpy",
            kit.field(use("receive"), "buffer"),
            call("executor_core_channel_node_element", use("node")),
            kit.field(use("channel"), "element_size"),
        ),
        call("executor_core_channel_node_free", use("node")),
        kit.return_(kit.field(use("receive"), "buffer")),
    )
    kit.dependency(
        top,
        "executor_core_receive_free",
        ["receive"],
        ["type_pointer_receive"],
        "type_void",
        let("channel", kit.cast(kit.field(use("receive"), "channel"), "type_pointer_channel")),
        kit.if_(
            not_null(kit.field(use("receive"), "task")),
            lock(kit.field(use("channel"), "mutex")),
            kit.if_(
                kit.equal(
                    kit.to_integer(kit.field(use("channel"), "waiter")),
                    kit.to_integer(kit.field(use("receive"), "task")),
                ),
                kit.set(kit.field(use("channel"), "waiter"), kit.null()),
            ),
            unlock(kit.field(use("channel"), "mutex")),
        ),
        free(kit.field(use("receive"), "buffer")),
        free(kit.cast(use("receive"), "type_pointer_void")),
    )
    return library(builder, top, TYPE_EXPORTS, FUNCTION_EXPORTS)
