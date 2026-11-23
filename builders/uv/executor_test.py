"""executor-uv-test.atz (and the failing variants): an llvm app checking executor-uv.atz. Three spawned coroutine
tasks interleave: `ticker` prints `tick <i>` every 100 ms three times and sets an event after the first;
`waiter` waits on the event, prints `woken`, then waits for SIGUSR1 (raised by itself) and prints `signal`;
`files` sleeps 150 ms, prints `mid`, writes a file, stats it, reads it back and prints it, opens a directory (not a
regular file) and a missing file (`fs_open` yields the owned file or the status; a file closes when dropped). The
event is owned by `main` and cloned for each task that uses it. All print through the executor's stdout. The exit
status is what `run` returns (0: every task completed) plus the failed checks. ERR_RET and ERR_THROW spawn a
coroutine that returns a value or throws, ERR_PENDING moves a buffer out while a read into it is pending, ERR_BORROW
spawns a coroutine handed a mutable borrow of a local of `main` (its frame by value, made by `new`, would hold the
address of the local past it: refused there): each must fail to compile."""

from ..llvm.kit import Kit
from ..eco_mb import entry
from ..root_mode import APP, platform_let, root_mode_finish
from . import tasks

ERROR_RETURN = "err_ret"
ERR_THROW = "err_throw"
ERR_PENDING = "err_pending"
ERR_BORROW = "err_borrow"


def module(builder, mode=APP):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("ll", builder.call(kit.llvm("new"), builder.tuple())))
    tasks.bind_libs(builder, kit, top)
    top.append(builder.let("t_event", builder.field(builder.use("ex"), "event")))
    top.append(builder.let("ticker_fn_t", kit.fn_t(["t_event", "t_i32"], "t_void")))
    top.append(builder.let("waiter_fn_t", kit.fn_t(["t_event"], "t_void")))
    top.append(builder.let("files_fn_t", kit.fn_t(["t_i32"], "t_void")))
    top.append(builder.let("main_fn_t", kit.fn_t([], "t_i32")))
    for name, text in [
        ("s_tick", "tick 0\n"),
        ("s_mid", "mid\n"),
        ("s_woken", "woken\n"),
        ("s_signal", "signal\n"),
        ("s_path", "executor-test.txt"),
        ("s_content", "file content\n"),
        ("s_bad", "check failed\n"),
        ("s_dot", "."),
        ("s_missing", "no-such-file"),
    ]:
        kit.text(top, name, text)
    top.append(
        builder.let(
            "fails",
            builder.call(
                kit.llvm("alloc_dep"),
                builder.record(entry("name", builder.string("fails")), entry("ty", builder.use("t_i32"))),
            ),
        )
    )
    use = builder.use
    let = builder.let
    io = tasks.Io(builder, kit)

    def fails():
        return kit.at(kit.gptr("fails"))

    def check(condition):
        return kit.if_(
            builder.not_(condition), kit.set(fails(), kit.add(fails(), builder.number(1))), io.print_("s_bad")
        )

    def u64(value):
        return kit.num(value, "t_u64")

    def usize(value):
        return kit.num(value, "t_usize")

    def i32(value):
        return kit.num(value, "t_i32")

    def open_(path, flags):
        """The text dependency `path` opened (the text as an owned buffer bound for the call)."""
        return builder.module_builder.labeled(
            "__op",
            builder.sequence(
                let("__opb", io.text_buf(path)),
                builder.module_builder.return_to("__op", io.open(use("__opb"), flags, i32(0o644))),
            ),
        )

    def must_open(name, path, flags):
        """Binds `name` to the file `path` opens; an error ends the run (a failed check, then a trap)."""
        return let(
            name,
            builder.match_of(
                open_(path, flags),
                "f",
                None,
                entry("file", builder.call(builder.field(use("f"), "move"), builder.tuple())),
                entry(
                    "err",
                    builder.sequence(
                        check(builder.boolean(False)), builder.call(kit.lof("llvm", "trap"), builder.tuple())
                    ),
                ),
            ),
        )

    def open_status(path, flags):
        """The status of opening `path`: 0 when it opened (the file dropped at once)."""
        return builder.match_of(open_(path, flags), "f", None, entry("file", i32(0)), entry("err", use("f")))

    ticker = builder.sequence(
        let("i", i32(0)),
        let("line", io.text_buf("s_tick")),
        kit.loop(
            "ticks",
            kit.if_(kit.eq(use("i"), use("n")), kit.brk("ticks")),
            io.await_op(io.ex("sleep", u64(100))),
            kit.set(kit.m(use("line"), "at", usize(5)), kit.wrap(kit.add(use("i"), builder.number(48)), "t_u8")),
            io.stdout_write(use("line"), usize(0), usize(7)),
            kit.if_(kit.eq(use("i"), builder.number(0)), io.ex("event_set", use("ev"))),
            kit.set(use("i"), kit.add(use("i"), builder.number(1))),
        ),
    )
    tasks.coro(builder, kit, top, "ticker", ["ev", "n"], "ticker_fn_t", ticker)

    waiter = builder.sequence(
        check(kit.eq(io.event_wait(use("ev")), builder.number(0))),
        io.print_("s_woken"),
        let("sig", io.ex("signal", kit.lof("uv", "sig_usr1"))),
        kit.lib("c_linux", "raise", kit.lof("uv", "sig_usr1")),
        check(
            kit.eq(
                io.await_op(builder.call(builder.field(use("sig"), "move"), builder.tuple())), kit.lof("uv", "sig_usr1")
            )
        ),
        io.print_("s_signal"),
    )
    tasks.coro(builder, kit, top, "waiter", ["ev"], "waiter_fn_t", waiter)

    content_length = len("file content\n")
    files = builder.sequence(
        io.await_op(io.ex("sleep", u64(150))),
        io.print_("s_mid"),
        builder.sequence(
            must_open(
                "wf",
                "s_path",
                kit.add(kit.lof("uv", "o_wronly"), kit.add(kit.lof("uv", "o_creat"), kit.lof("uv", "o_trunc"))),
            ),
            let("content", io.text_buf("s_content")),
            let(
                "wrote", io.file_write(use("wf"), use("content"), usize(0), usize(content_length), kit.num(0, "t_i64"))
            ),
            check(kit.eq(use("wrote"), builder.number(content_length))),
        ),
        must_open("rf", "s_path", kit.lof("uv", "o_rdonly")),
        check(kit.eq(io.file_status(use("rf")), builder.number(content_length))),
        *(
            [
                # The buffer moved out while an operation filling it is pending: a compile error.
                builder.let("tmp", io.ex("buf_new", usize(8))),
                builder.let(
                    "held",
                    io.ex("fs_read", use("rf"), use("tmp"), usize(0), usize(8), kit.num(0, "t_i64")),
                ),
                builder.let("stolen", builder.call(builder.field(use("tmp"), "move"), builder.tuple())),
            ]
            if mode == ERR_PENDING
            else []
        ),
        let("buf", io.ex("buf_new", usize(64))),
        let("got", io.file_read(use("rf"), use("buf"), usize(0), usize(64), kit.num(0, "t_i64"))),
        check(kit.eq(use("got"), builder.number(content_length))),
        io.stdout_write(use("buf"), usize(0), io.count(use("got"))),
        check(kit.eq(io.file_read(use("rf"), use("buf"), usize(0), usize(64), use("got")), builder.number(0))),
        # A directory is not a regular file; a missing file does not open.
        must_open("df", "s_dot", kit.lof("uv", "o_rdonly")),
        check(kit.eq(io.file_status(use("df")), kit.lof("uv", "e_isdir"))),
        check(kit.eq(open_status("s_missing", kit.lof("uv", "o_rdonly")), kit.lof("uv", "e_noent"))),
    )
    tasks.coro(builder, kit, top, "files", ["n"], "files_fn_t", files)

    spawns = [
        tasks.spawn(builder, kit, "ticker", io.ex("event_clone", use("ev")), i32(3)),
        tasks.spawn(builder, kit, "waiter", io.ex("event_clone", use("ev"))),
        tasks.spawn(builder, kit, "files", i32(0)),
    ]
    if mode == ERROR_RETURN:
        top.append(builder.let("ret_fn_t", kit.fn_t(["t_i32"], "t_i32")))
        tasks.coro(builder, kit, top, "bad", ["n"], "ret_fn_t", builder.sequence(builder.return_(use("n"))))
        spawns.append(tasks.spawn(builder, kit, "bad", i32(1)))
    if mode == ERR_THROW:
        top.append(
            builder.let(
                "throw_fn_t",
                builder.call(
                    kit.llvm("fn_throws"),
                    builder.record(
                        entry("params", builder.tuple(use("t_i32"))),
                        entry("ret", use("t_void")),
                        entry("throws", use("t_i32")),
                    ),
                ),
            )
        )
        tasks.coro(
            builder,
            kit,
            top,
            "bad",
            ["n"],
            "throw_fn_t",
            builder.sequence(builder.call(kit.lof("llvm", "throw"), use("n"))),
        )
        spawns.append(tasks.spawn(builder, kit, "bad", i32(1)))
    if mode == ERR_BORROW:
        top.append(builder.let("lt", builder.import_local("lifetimes", "lifetimes.atz")))
        top.append(builder.let("i32_mut", builder.call(builder.field(use("lt"), "mut_type"), use("t_i32"))))
        top.append(builder.let("borrow_fn_t", kit.fn_t(["i32_mut"], "t_void")))
        tasks.coro(
            builder,
            kit,
            top,
            "bad",
            ["m"],
            "borrow_fn_t",
            builder.sequence(kit.set(use("m"), kit.add(use("m"), builder.number(1)))),
        )
        spawns.extend([let("q", i32(1)), tasks.spawn(builder, kit, "bad", use("q"))])
    body = tasks.main_body(
        builder,
        kit,
        kit.set(fails(), i32(0)),
        let("ev", io.ex("event_new", builder.tuple())),
        *spawns,
        let("left", io.ex("run", builder.tuple())),
        builder.module_builder.return_to("main", kit.add(use("left"), fails())),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    entry("mod", use("ll")),
                    entry("params", builder.tuple()),
                    entry("ty", use("main_fn_t")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), use("ll")))
    return top
