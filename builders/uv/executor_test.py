"""executor-uv-test.atz (and the failing variants): an llvm app checking executor-uv.atz. Three spawned coroutine
tasks interleave: `ticker` prints `tick <i>` every 100 ms three times and sets an event after the first;
`waiter` waits on the event, prints `woken`, then waits for SIGUSR1 (raised by itself) and prints `signal`;
`files` sleeps 150 ms, prints `mid`, writes a file, stats it, reads it back and prints it, opens a directory (not a
regular file) and a missing file (`fs_open` yields the owned file or the status; a file closes when dropped), and
connects pipes to a missing socket file (`uv.e_noent`) and to an empty path (`uv.e_inval`). The
event is owned by `main` and cloned for each task that uses it. All print through the executor's stdout. The exit
status is what `run` returns (0: every task completed) plus the failed checks. ERR_RET and ERR_THROW spawn a
coroutine that returns a value or throws, ERR_PENDING moves a buffer out while a read into it is pending, ERR_BORROW
spawns a coroutine handed a mutable borrow of a local of `main` (its frame by value, made by `new`, would hold the
address of the local past it: refused there): each must fail to compile. ERR_LEVELED spawns a coroutine handed a
leveled owned record (destructor.leveled: level 1 of a set of `main`, holding a level 0 reference to a block `main`
owns), ERR_LOANED one handed the owned result of a lifetime function (lifetimes.call_of) holding a loan on such a
block: a detached task may outlive `main`, so neither may reach it, and each must fail to compile (the escape probes
of the threaded executor plan: executor-uv-core.atz's spawn checks `values.detach`)."""

from .. import target_mb as tm
from ..llvm.kit import Kit
from ..eco_mb import p
from ..llvm.app import lifetime_func_deps
from ..root_mode import APP, platform_let, root_mode_finish
from . import tasks

ERR_RET = "err_ret"
ERR_THROW = "err_throw"
ERR_PENDING = "err_pending"
ERR_BORROW = "err_borrow"
ERR_LEVELED = "err_leveled"
ERR_LOANED = "err_loaned"


def module(e, mode=APP):
    k = Kit(e)
    top = []
    k.bind(top)
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    tasks.bind_libs(e, k, top)
    top.append(e.let("t_event", e.fld(e.v("ex"), "event")))
    top.append(e.let("t_loop", e.fld(e.v("ex"), "loop")))
    top.append(e.let("ticker_fn_t", k.fn_t(["t_loop", "t_event", "t_i32"], "t_void")))
    top.append(e.let("waiter_fn_t", k.fn_t(["t_loop", "t_event"], "t_void")))
    top.append(e.let("files_fn_t", k.fn_t(["t_loop", "t_i32"], "t_void")))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))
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
        k.text(top, name, text)
    top.append(e.let("fails", e.call(k.llvm("alloc_dep"), e.rec(p("name", e.s("fails")), p("ty", e.v("t_i32"))))))
    v = e.v
    let = e.let
    io = tasks.Io(e, k)

    def fails():
        return k.at(k.gptr("fails"))

    def check(cond):
        return k.if_(e.not_(cond), k.set(fails(), k.add(fails(), e.n(1))), io.print_("s_bad"))

    def u64(n):
        return k.num(n, "t_u64")

    def usize(n):
        return k.num(n, "t_usize")

    def i32(n):
        return k.num(n, "t_i32")

    def open_(path, flags):
        """The text dependency `path` opened (the text as an owned buffer bound for the call)."""
        return e.mb.labeled(
            "__op",
            e.seq(
                let("__opb", io.text_buf(path)),
                e.mb.return_to("__op", io.open(v("__opb"), flags, i32(0o644))),
            ),
        )

    def must_open(name, path, flags):
        """Binds `name` to the file `path` opens; an error ends the run (a failed check, then a trap)."""
        return let(
            name,
            e.match_of(
                open_(path, flags),
                "f",
                None,
                p("file", e.call(e.fld(v("f"), "move"), e.tup())),
                p("err", e.seq(check(e.b(False)), e.call(k.lof("llvm", "trap"), e.tup()))),
            ),
        )

    def open_status(path, flags):
        """The status of opening `path`: 0 when it opened (the file dropped at once)."""
        return e.match_of(open_(path, flags), "f", None, p("file", i32(0)), p("err", v("f")))

    ticker = e.seq(
        let("i", i32(0)),
        let("line", io.text_buf("s_tick")),
        k.loop(
            "ticks",
            k.if_(k.eq(v("i"), v("n")), k.brk("ticks")),
            io.await_op(io.ex("sleep", v("l"), u64(100))),
            k.set(k.m(v("line"), "at", usize(5)), k.wrap(k.add(v("i"), e.n(48)), "t_u8")),
            io.stdout(v("line"), usize(0), usize(7)),
            k.if_(k.eq(v("i"), e.n(0)), io.ex("event_set", v("ev"))),
            k.set(v("i"), k.add(v("i"), e.n(1))),
        ),
    )
    tasks.coro(e, k, top, "ticker", ["l", "ev", "n"], "ticker_fn_t", ticker, local=True)

    waiter = e.seq(
        check(k.eq(io.event_wait(v("ev")), e.n(0))),
        io.print_("s_woken"),
        let("sig", io.ex("signal", v("l"), k.lof("uv", "sig_usr1"))),
        k.lib("c_linux", "raise", k.lof("uv", "sig_usr1")),
        check(k.eq(io.await_op(e.call(e.fld(v("sig"), "move"), e.tup())), k.lof("uv", "sig_usr1"))),
        io.print_("s_signal"),
    )
    tasks.coro(e, k, top, "waiter", ["l", "ev"], "waiter_fn_t", waiter, local=True)

    content_len = len("file content\n")
    files = e.seq(
        io.await_op(io.ex("sleep", v("l"), u64(150))),
        io.print_("s_mid"),
        e.seq(
            must_open(
                "wf", "s_path", k.add(k.lof("uv", "o_wronly"), k.add(k.lof("uv", "o_creat"), k.lof("uv", "o_trunc")))
            ),
            let("content", io.text_buf("s_content")),
            let("wrote", io.fwrite(v("wf"), v("content"), usize(0), usize(content_len), k.num(0, "t_i64"))),
            check(k.eq(v("wrote"), e.n(content_len))),
        ),
        must_open("rf", "s_path", k.lof("uv", "o_rdonly")),
        check(k.eq(io.fstat(v("rf")), e.n(content_len))),
        *(
            [
                # The buffer moved out while an operation filling it is pending: a compile error.
                e.let("tmp", io.ex("buf_new", usize(8))),
                e.let(
                    "held",
                    io.ex("fs_read", v("rf"), v("tmp"), usize(0), usize(8), k.num(0, "t_i64")),
                ),
                e.let("stolen", e.call(e.fld(v("tmp"), "move"), e.tup())),
            ]
            if mode == ERR_PENDING
            else []
        ),
        let("buf", io.ex("buf_new", usize(64))),
        let("got", io.fread(v("rf"), v("buf"), usize(0), usize(64), k.num(0, "t_i64"))),
        check(k.eq(v("got"), e.n(content_len))),
        io.stdout(v("buf"), usize(0), io.count(v("got"))),
        check(k.eq(io.fread(v("rf"), v("buf"), usize(0), usize(64), v("got")), e.n(0))),
        # A directory is not a regular file; a missing file does not open.
        must_open("df", "s_dot", k.lof("uv", "o_rdonly")),
        check(k.eq(io.fstat(v("df")), k.lof("uv", "e_isdir"))),
        check(k.eq(open_status("s_missing", k.lof("uv", "o_rdonly")), k.lof("uv", "e_noent"))),
        # A Unix domain socket that is not there does not connect; an empty path is refused.
        let("pipe", io.ex("pipe_new", v("l"))),
        let("pipe_path", io.text_buf("s_missing")),
        check(k.eq(io.pipe_connect(v("pipe"), v("pipe_path")), k.lof("uv", "e_noent"))),
        let("pipe_empty", io.ex("pipe_new", v("l"))),
        let("no_path", io.ex("buf_new", usize(0))),
        check(k.eq(io.pipe_connect(v("pipe_empty"), v("no_path")), k.lof("uv", "e_inval"))),
    )
    tasks.coro(e, k, top, "files", ["l", "n"], "files_fn_t", files, local=True)

    def l0():
        """A fresh handle of loop 0 (for a spawned frame)."""
        return io.ex("loop_clone", v("l0"))

    spawns = [
        tasks.spawn(e, k, "ticker", v("l0"), l0(), io.ex("event_clone", v("ev")), i32(3)),
        tasks.spawn(e, k, "waiter", v("l0"), l0(), io.ex("event_clone", v("ev"))),
        tasks.spawn(e, k, "files", v("l0"), l0(), i32(0)),
    ]
    if mode == ERR_RET:
        top.append(e.let("ret_fn_t", k.fn_t(["t_loop", "t_i32"], "t_i32")))
        tasks.coro(e, k, top, "bad", ["l", "n"], "ret_fn_t", e.seq(e.ret(v("n"))), local=True)
        spawns.append(tasks.spawn(e, k, "bad", v("l0"), l0(), i32(1)))
    if mode == ERR_THROW:
        top.append(
            e.let(
                "throw_fn_t",
                e.call(
                    k.llvm("fn_throws"),
                    e.rec(p("params", e.tup(v("t_loop"), v("t_i32"))), p("ret", v("t_void")), p("throws", v("t_i32"))),
                ),
            )
        )
        tasks.coro(
            e, k, top, "bad", ["l", "n"], "throw_fn_t", e.seq(e.call(k.lof("llvm", "throw"), v("n"))), local=True
        )
        spawns.append(tasks.spawn(e, k, "bad", v("l0"), l0(), i32(1)))
    if mode == ERR_BORROW:
        top.append(e.let("lt", e.import_local("lifetimes", "lifetimes.atz")))
        top.append(e.let("i32_mut", e.call(e.fld(v("lt"), "mut_type"), v("t_i32"))))
        top.append(e.let("borrow_fn_t", k.fn_t(["t_loop", "i32_mut"], "t_void")))
        tasks.coro(e, k, top, "bad", ["l", "m"], "borrow_fn_t", e.seq(k.set(v("m"), k.add(v("m"), e.n(1)))), local=True)
        spawns.extend([let("q", i32(1)), tasks.spawn(e, k, "bad", v("l0"), l0(), v("q"))])
    if mode in (ERR_LEVELED, ERR_LOANED):
        # a heap block owned by `main` (destructor-sys's `type`: the probes make an owned type over a raw pointer)
        top.append(e.let("destructor", e.import_local("destructor", "destructor-sys.atz")))
        top.append(e.let("lifetimes", e.import_local("lifetimes", "lifetimes-sys.atz")))
        top.append(
            e.let(
                "blk_r",
                e.call(
                    e.fld(v("destructor"), "type"),
                    e.rec(p("under", v("t_pv")), p("destroy", e.stage(k.lib("c", "free", v("self"))))),
                ),
            )
        )
        for f in ["own", "ref"]:
            top.append(e.let("blk_" + f, e.fld(v("blk_r"), f)))
        k.dep(top, "noop", ["x"], ["t_i32"], "t_void", k.ret())
        spawns.append(let("a", e.mb.as_(k.lib("c", "malloc", k.num(16, "t_usize")), k.lo("blk_own"))))
    if mode == ERR_LEVELED:
        top.append(e.let("lt", e.call(e.fld(v("lifetimes"), "set"), e.rec(p("name", e.s("lt")), p("count", e.n(2))))))
        top.append(
            e.let(
                "L0",
                e.call(
                    e.fld(v("lifetimes"), "at"), e.rec(p("set", v("lt")), p("index", e.n(0)), p("under", v("t_pv")))
                ),
            )
        )
        top.append(e.let("rec_t", e.call(k.llvm("record"), e.rec(p("b", v("L0")), p("x", v("t_i32"))))))
        top.append(
            e.let(
                "rec_r",
                e.call(
                    e.fld(v("destructor"), "type"),
                    e.rec(p("under", v("rec_t")), p("destroy", e.stage(k.call("noop", e.fld(v("self"), "x"))))),
                ),
            )
        )
        top.append(e.let("rec_own", e.fld(v("rec_r"), "own")))
        top.append(
            e.let(
                "rec_l1",
                e.fld(
                    e.call(
                        e.fld(v("destructor"), "leveled"),
                        e.rec(p("type", e.fld(v("rec_r"), "type")), p("set", v("lt")), p("level", e.n(1))),
                    ),
                    "type",
                ),
            )
        )
        top.append(e.let("leveled_fn_t", k.fn_t(["t_loop", "rec_l1"], "t_void")))
        tasks.coro(e, k, top, "bad", ["l", "r"], "leveled_fn_t", e.seq(k.call("noop", e.fld(v("r"), "x"))), local=True)
        spawns.extend(
            [
                let(
                    "r",
                    e.mb.as_(
                        e.mb.as_(e.rec(p("b", e.mb.as_(v("a"), k.lo("L0"))), p("x", i32(1))), k.lo("rec_own")),
                        k.lo("rec_l1"),
                    ),
                ),
                tasks.spawn(e, k, "bad", v("l0"), l0(), e.call_m0(v("r"), "move")),
            ]
        )
    if mode == ERR_LOANED:
        # the lifetime function `pend` yields an owned record holding the block's plain pointer: its loan on the
        # block's binding
        top.append(e.let("prec_t", e.call(k.llvm("record"), e.rec(p("b", v("t_pv")), p("x", v("t_i32"))))))
        top.append(
            e.let(
                "prec_r",
                e.call(
                    e.fld(v("destructor"), "type"),
                    e.rec(p("under", v("prec_t")), p("destroy", e.stage(k.call("noop", e.fld(v("self"), "x"))))),
                ),
            )
        )
        for f in ["type", "own"]:
            top.append(e.let("prec_" + f, e.fld(v("prec_r"), f)))
        top.extend(
            lifetime_func_deps(
                e,
                e.v("llvm"),
                v("lifetimes"),
                "pend",
                ["b"],
                ["blk_ref"],
                "prec_type",
                e.seq(
                    e.ret(
                        e.mb.as_(
                            e.rec(
                                p("b", tm.sys_raw(e, v("b"), e.lower(e.fld(v("destructor"), "raw_key")))),
                                p("x", i32(1)),
                            ),
                            k.lo("prec_own"),
                        )
                    )
                ),
            )
        )
        top.append(e.let("loaned_fn_t", k.fn_t(["t_loop", "prec_type"], "t_void")))
        tasks.coro(e, k, top, "bad", ["l", "r"], "loaned_fn_t", e.seq(k.call("noop", e.fld(v("r"), "x"))), local=True)
        spawns.extend(
            [let("q", k.call("pend", v("a"))), tasks.spawn(e, k, "bad", v("l0"), l0(), e.call_m0(v("q"), "move"))]
        )
    body = tasks.main_body(
        e,
        k,
        k.set(fails(), i32(0)),
        let("g", io.ex("group", i32(1))),
        let("l0", io.ex("loop_at", v("g"), i32(0))),
        let("ev", io.ex("event_new", e.tup())),
        *spawns,
        let("left", io.ex("run", v("g"))),
        e.mb.return_to("main", k.add(v("left"), fails())),
    )
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(
                    p("mod", v("ll")),
                    p("params", e.tup()),
                    p("ty", v("main_fn_t")),
                    p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("platform"), v("ll")))
    return top
