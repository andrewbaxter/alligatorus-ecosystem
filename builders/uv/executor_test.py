"""executor_uv_test.atz (and the failing variants): an llvm app checking executor_uv.atz. Three spawned coroutine
tasks interleave: `ticker` prints `tick <i>` every 100 ms three times and sets an event after the first;
`waiter` waits on the event, prints `woken`, then waits for SIGUSR1 (raised by itself) and prints `signal`;
`files` sleeps 150 ms, prints `mid`, writes a file, stats it, reads it back and prints it, opens a directory (not a
regular file) and a missing file (`fs_open` yields the owned file or the status; a file closes when dropped), and
connects pipes to a missing socket file (`uv.e_noent`) and to an empty path (`uv.e_inval`). The
event is owned by `main` and cloned for each task that uses it. All print through the executor's stdout. The exit
status is what `run` returns (0: every task completed) plus the failed checks. ERROR_RETURN and ERROR_THROW spawn a
coroutine that returns a value or throws, ERROR_PENDING moves a buffer out while a read into it is pending, ERROR_BORROW
spawns a coroutine handed a mutable borrow of a local of `main` (its frame by value, made by `new`, would hold the
address of the local past it: refused there): each must fail to compile. ERR_LEVELED spawns a coroutine handed a
leveled owned record (destructor.leveled: level 1 of a set of `main`, holding a level 0 reference to a block `main`
owns), ERR_LOANED one handed the owned result of a lifetime function (lifetimes.call_of) holding a loan on such a
block: a detached task may outlive `main`, so neither may reach it, and each must fail to compile (the escape probes
of the threaded executor plan: executor_uv_core.atz's spawn checks `values.detach`)."""

from .. import target_builder as tm
from ..llvm.kit import Kit
from ..source_builder import entry
from ..llvm.app import lifetime_function_dependencies
from ..root_mode import APP, platform_let, root_mode_finish
from . import tasks

ERROR_RETURN = "error_return"
ERROR_THROW = "error_throw"
ERROR_PENDING = "error_pending"
ERROR_BORROW = "error_borrow"
ERROR_LEVELED = "err_leveled"
ERROR_LOANED = "err_loaned"


def module(builder, mode=APP):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, kit, top)
    top.append(builder.let("type_event", builder.field(builder.use("executor"), "event")))
    top.append(builder.let("t_loop", builder.field(builder.use("executor"), "loop")))
    top.append(
        builder.let("ticker_function_type", kit.function_type(["t_loop", "type_event", "type_i32"], "type_void"))
    )
    top.append(builder.let("waiter_function_type", kit.function_type(["t_loop", "type_event"], "type_void")))
    top.append(builder.let("files_function_type", kit.function_type(["t_loop", "type_i32"], "type_void")))
    top.append(builder.let("main_function_type", kit.function_type([], "type_i32")))
    for name, text in [
        ("string_tick", "tick 0\n"),
        ("string_mid", "mid\n"),
        ("string_woken", "woken\n"),
        ("string_signal", "signal\n"),
        ("string_path", "executor_test.txt"),
        ("string_content", "file content\n"),
        ("string_bad", "check failed\n"),
        ("string_dot", "."),
        ("string_missing", "no-such-file"),
    ]:
        kit.text(top, name, text)
    top.append(
        builder.let(
            "fails",
            builder.call(
                kit.llvm("allocation_dependency"),
                builder.record(entry("name", builder.string("fails")), entry("type", builder.use("type_i32"))),
            ),
        )
    )
    use = builder.use
    let = builder.let
    io = tasks.Io(builder, kit)

    def fails():
        return kit.at(kit.global_pointer("fails"))

    def check(condition):
        return kit.if_(
            builder.not_(condition), kit.set(fails(), kit.add(fails(), builder.number(1))), io.print_("string_bad")
        )

    def u64(value):
        return kit.number(value, "type_u64")

    def usize(value):
        return kit.number(value, "type_usize")

    def i32(value):
        return kit.number(value, "type_i32")

    def open_(path, flags):
        """The text dependency `path` opened (the text as an owned buffer bound for the call)."""
        return builder.module_builder.labeled(
            "__open",
            builder.sequence(
                let("__open_buffer", io.text_buffer(path)),
                builder.module_builder.return_to("__open", io.open(use("__open_buffer"), flags, i32(0o644))),
            ),
        )

    def must_open(name, path, flags):
        """Binds `name` to the file `path` opens; an error ends the run (a failed check, then a trap)."""
        return let(
            name,
            builder.match_of(
                open_(path, flags),
                "opened",
                None,
                entry("file", builder.call(builder.field(use("opened"), "move"), builder.tuple())),
                entry(
                    "error",
                    builder.sequence(
                        check(builder.boolean(False)), builder.call(kit.lower_field("llvm", "trap"), builder.tuple())
                    ),
                ),
            ),
        )

    def open_status(path, flags):
        """The status of opening `path`: 0 when it opened (the file dropped at once)."""
        return builder.match_of(
            open_(path, flags), "opened", None, entry("file", i32(0)), entry("error", use("opened"))
        )

    ticker = builder.sequence(
        let("i", i32(0)),
        let("line", io.text_buffer("string_tick")),
        kit.loop(
            "ticks",
            kit.if_(kit.equal(use("i"), use("count")), kit.break_("ticks")),
            io.await_operation(io.executor_call("sleep", use("l"), u64(100))),
            kit.set(
                kit.call_method(use("line"), "at", usize(5)), kit.wrap(kit.add(use("i"), builder.number(48)), "type_u8")
            ),
            io.stdout_write(use("line"), usize(0), usize(7)),
            kit.if_(kit.equal(use("i"), builder.number(0)), io.executor_call("event_set", use("event"))),
            kit.set(use("i"), kit.add(use("i"), builder.number(1))),
        ),
    )
    tasks.coroutine(builder, kit, top, "ticker", ["l", "event", "count"], "ticker_function_type", ticker, local=True)

    waiter = builder.sequence(
        check(kit.equal(io.event_wait(use("event")), builder.number(0))),
        io.print_("string_woken"),
        let("signal", io.executor_call("signal", use("l"), kit.lower_field("uv", "sig_usr1"))),
        kit.library_call("libc_linux", "raise", kit.lower_field("uv", "sig_usr1")),
        check(
            kit.equal(
                io.await_operation(builder.call(builder.field(use("signal"), "move"), builder.tuple())),
                kit.lower_field("uv", "sig_usr1"),
            )
        ),
        io.print_("string_signal"),
    )
    tasks.coroutine(builder, kit, top, "waiter", ["l", "event"], "waiter_function_type", waiter, local=True)

    content_length = len("file content\n")
    files = builder.sequence(
        io.await_operation(io.executor_call("sleep", use("l"), u64(150))),
        io.print_("string_mid"),
        builder.sequence(
            must_open(
                "write_file",
                "string_path",
                kit.add(
                    kit.lower_field("uv", "o_wronly"),
                    kit.add(kit.lower_field("uv", "o_creat"), kit.lower_field("uv", "o_trunc")),
                ),
            ),
            let("content", io.text_buffer("string_content")),
            let(
                "wrote",
                io.file_write(
                    use("write_file"), use("content"), usize(0), usize(content_length), kit.number(0, "type_i64")
                ),
            ),
            check(kit.equal(use("wrote"), builder.number(content_length))),
        ),
        must_open("read_file", "string_path", kit.lower_field("uv", "o_rdonly")),
        check(kit.equal(io.file_status(use("read_file")), builder.number(content_length))),
        *(
            [
                # The buffer moved out while an operation filling it is pending: a compile error.
                builder.let("temporary", io.executor_call("buffer_new", usize(8))),
                builder.let(
                    "held",
                    io.executor_call(
                        "fs_read", use("read_file"), use("temporary"), usize(0), usize(8), kit.number(0, "type_i64")
                    ),
                ),
                builder.let("stolen", builder.call(builder.field(use("temporary"), "move"), builder.tuple())),
            ]
            if mode == ERROR_PENDING
            else []
        ),
        let("buffer", io.executor_call("buffer_new", usize(64))),
        let(
            "read_count", io.file_read(use("read_file"), use("buffer"), usize(0), usize(64), kit.number(0, "type_i64"))
        ),
        check(kit.equal(use("read_count"), builder.number(content_length))),
        io.stdout_write(use("buffer"), usize(0), io.count(use("read_count"))),
        check(
            kit.equal(
                io.file_read(use("read_file"), use("buffer"), usize(0), usize(64), use("read_count")), builder.number(0)
            )
        ),
        # A directory is not a regular file; a missing file does not open.
        must_open("directory_file", "string_dot", kit.lower_field("uv", "o_rdonly")),
        check(kit.equal(io.file_status(use("directory_file")), kit.lower_field("uv", "e_isdir"))),
        check(
            kit.equal(
                open_status("string_missing", kit.lower_field("uv", "o_rdonly")), kit.lower_field("uv", "e_noent")
            )
        ),
        # A Unix domain socket that is not there does not connect; an empty path is refused.
        let("pipe", io.executor_call("pipe_new", use("l"))),
        let("pipe_path", io.text_buffer("string_missing")),
        check(kit.equal(io.pipe_connect(use("pipe"), use("pipe_path")), kit.lower_field("uv", "e_noent"))),
        let("pipe_empty", io.executor_call("pipe_new", use("l"))),
        let("no_path", io.executor_call("buffer_new", usize(0))),
        check(kit.equal(io.pipe_connect(use("pipe_empty"), use("no_path")), kit.lower_field("uv", "e_inval"))),
    )
    tasks.coroutine(builder, kit, top, "files", ["l", "count"], "files_function_type", files, local=True)

    def loop_zero_clone():
        """A fresh handle of loop 0 (for a spawned frame)."""
        return io.executor_call("loop_clone", use("l0"))

    spawns = [
        tasks.spawn(
            builder, kit, "ticker", use("l0"), loop_zero_clone(), io.executor_call("event_clone", use("event")), i32(3)
        ),
        tasks.spawn(
            builder, kit, "waiter", use("l0"), loop_zero_clone(), io.executor_call("event_clone", use("event"))
        ),
        tasks.spawn(builder, kit, "files", use("l0"), loop_zero_clone(), i32(0)),
    ]
    if mode == ERROR_RETURN:
        top.append(builder.let("return_function_type", kit.function_type(["t_loop", "type_i32"], "type_i32")))
        tasks.coroutine(
            builder,
            kit,
            top,
            "bad",
            ["l", "count"],
            "return_function_type",
            builder.sequence(builder.return_(use("count"))),
            local=True,
        )
        spawns.append(tasks.spawn(builder, kit, "bad", use("l0"), loop_zero_clone(), i32(1)))
    if mode == ERROR_THROW:
        top.append(
            builder.let(
                "throw_function_type",
                builder.call(
                    kit.llvm("function_throws"),
                    builder.record(
                        entry("parameters", builder.tuple(use("t_loop"), use("type_i32"))),
                        entry("return_type", use("type_void")),
                        entry("throws", use("type_i32")),
                    ),
                ),
            )
        )
        tasks.coroutine(
            builder,
            kit,
            top,
            "bad",
            ["l", "count"],
            "throw_function_type",
            builder.sequence(builder.call(kit.lower_field("llvm", "throw"), use("count"))),
            local=True,
        )
        spawns.append(tasks.spawn(builder, kit, "bad", use("l0"), loop_zero_clone(), i32(1)))
    if mode == ERROR_BORROW:
        top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes.atz")))
        top.append(builder.let("i32_mut", builder.call(builder.field(use("lifetimes"), "mut_type"), use("type_i32"))))
        top.append(builder.let("borrow_function_type", kit.function_type(["t_loop", "i32_mut"], "type_void")))
        tasks.coroutine(
            builder,
            kit,
            top,
            "bad",
            ["l", "borrowed"],
            "borrow_function_type",
            builder.sequence(kit.set(use("borrowed"), kit.add(use("borrowed"), builder.number(1)))),
            local=True,
        )
        spawns.extend(
            [let("local", i32(1)), tasks.spawn(builder, kit, "bad", use("l0"), loop_zero_clone(), use("local"))]
        )
    if mode in (ERROR_LEVELED, ERROR_LOANED):
        # a heap block owned by `main` (destructor_sys's `type`: the probes make an owned type over a raw pointer)
        top.append(builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")))
        top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes_sys.atz")))
        top.append(
            builder.let(
                "blk_r",
                builder.call(
                    builder.field(use("destructor"), "type"),
                    builder.record(
                        entry("under", use("type_pointer_void")),
                        entry("destroy", builder.stage(kit.library_call("c", "free", use("self")))),
                    ),
                ),
            )
        )
        for field_name in ["own", "ref"]:
            top.append(builder.let("block_" + field_name, builder.field(use("blk_r"), field_name)))
        kit.dependency(top, "noop", ["x"], ["type_i32"], "type_void", kit.return_())
        spawns.append(
            let(
                "a",
                builder.module_builder.as_(
                    kit.library_call("c", "malloc", kit.number(16, "type_usize")), kit.lower_use("blk_own")
                ),
            )
        )
    if mode == ERROR_LEVELED:
        top.append(
            builder.let(
                "lifetimes",
                builder.call(
                    builder.field(use("lifetimes"), "set"),
                    builder.record(entry("name", builder.string("lifetimes")), entry("count", builder.number(2))),
                ),
            )
        )
        top.append(
            builder.let(
                "L0",
                builder.call(
                    builder.field(use("lifetimes"), "at"),
                    builder.record(
                        entry("set", use("lifetimes")),
                        entry("index", builder.number(0)),
                        entry("under", use("type_pointer_void")),
                    ),
                ),
            )
        )
        top.append(
            builder.let(
                "rec_t",
                builder.call(kit.llvm("record"), builder.record(entry("b", use("L0")), entry("x", use("type_i32")))),
            )
        )
        top.append(
            builder.let(
                "rec_r",
                builder.call(
                    builder.field(use("destructor"), "type"),
                    builder.record(
                        entry("under", use("rec_t")),
                        entry("destroy", builder.stage(kit.call("noop", builder.field(use("self"), "x")))),
                    ),
                ),
            )
        )
        top.append(builder.let("rec_own", builder.field(use("rec_r"), "own")))
        top.append(
            builder.let(
                "rec_l1",
                builder.field(
                    builder.call(
                        builder.field(use("destructor"), "leveled"),
                        builder.record(
                            entry("type", builder.field(use("rec_r"), "type")),
                            entry("set", use("lifetimes")),
                            entry("level", builder.number(1)),
                        ),
                    ),
                    "type",
                ),
            )
        )
        top.append(builder.let("leveled_fn_t", kit.function_type(["t_loop", "rec_l1"], "type_void")))
        tasks.coroutine(
            builder,
            kit,
            top,
            "bad",
            ["l", "r"],
            "leveled_fn_t",
            builder.sequence(kit.call("noop", builder.field(use("r"), "x"))),
            local=True,
        )
        spawns.extend(
            [
                let(
                    "r",
                    builder.module_builder.as_(
                        builder.module_builder.as_(
                            builder.record(
                                entry("b", builder.module_builder.as_(use("a"), kit.lower_use("L0"))),
                                entry("x", i32(1)),
                            ),
                            kit.lower_use("rec_own"),
                        ),
                        kit.lower_use("rec_l1"),
                    ),
                ),
                tasks.spawn(
                    builder, kit, "bad", use("l0"), loop_zero_clone(), builder.call_method_no_argument(use("r"), "move")
                ),
            ]
        )
    if mode == ERROR_LOANED:
        # the lifetime function `pend` yields an owned record holding the block's plain pointer: its loan on the
        # block's binding
        top.append(
            builder.let(
                "prec_t",
                builder.call(
                    kit.llvm("record"),
                    builder.record(entry("b", use("type_pointer_void")), entry("x", use("type_i32"))),
                ),
            )
        )
        top.append(
            builder.let(
                "prec_r",
                builder.call(
                    builder.field(use("destructor"), "type"),
                    builder.record(
                        entry("under", use("prec_t")),
                        entry("destroy", builder.stage(kit.call("noop", builder.field(use("self"), "x")))),
                    ),
                ),
            )
        )
        for field_name in ["type", "own"]:
            top.append(builder.let("prec_" + field_name, builder.field(use("prec_r"), field_name)))
        top.extend(
            lifetime_function_dependencies(
                builder,
                builder.use("llvm"),
                use("lifetimes"),
                "pend",
                ["b"],
                ["blk_ref"],
                "prec_type",
                builder.sequence(
                    builder.return_(
                        builder.module_builder.as_(
                            builder.record(
                                entry(
                                    "b",
                                    tm.sys_raw(
                                        builder, use("b"), builder.lower(builder.field(use("destructor"), "raw_key"))
                                    ),
                                ),
                                entry("x", i32(1)),
                            ),
                            kit.lower_use("prec_own"),
                        )
                    )
                ),
            )
        )
        top.append(builder.let("loaned_fn_t", kit.function_type(["t_loop", "prec_type"], "type_void")))
        tasks.coroutine(
            builder,
            kit,
            top,
            "bad",
            ["l", "r"],
            "loaned_fn_t",
            builder.sequence(kit.call("noop", builder.field(use("r"), "x"))),
            local=True,
        )
        spawns.extend(
            [
                let("local", kit.call("pend", use("a"))),
                tasks.spawn(
                    builder,
                    kit,
                    "bad",
                    use("l0"),
                    loop_zero_clone(),
                    builder.call_method_no_argument(use("local"), "move"),
                ),
            ]
        )
    body = tasks.main_body(
        builder,
        kit,
        kit.set(fails(), i32(0)),
        let("g", io.executor_call("group", i32(1))),
        let("l0", io.executor_call("loop_at", use("g"), i32(0))),
        let("event", io.executor_call("event_new", builder.tuple())),
        *spawns,
        let("left", io.executor_call("run", use("g"))),
        builder.module_builder.return_to("main", kit.add(use("left"), fails())),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    entry("module", use("llvm_module")),
                    entry("parameters", builder.tuple()),
                    entry("type", use("main_function_type")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), use("llvm_module")))
    return top
