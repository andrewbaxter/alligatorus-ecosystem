"""coro-dyn-uv-test.atz (and its failing variant): an llvm app checking coro-dyn-llvm.atz on executor-uv.atz. One
dyn type `fn_throws(() -> i64 throws i64)` boxes three coroutines of different frame types, each over its loop handle
(the sleeps are a loop's): `a(l, n)` (holds an owned token whose destroy counts into `drops`, sleeps, yields `n * 2`),
`b(l, x, y)` (a token, sleeps, throws `x` over 100, else yields `x + y`) and `c(l, m)` over a mutable borrow of an i64
(adds one in place, sleeps, yields the sum). The task
`drive` awaits a boxed `a` as a temporary (consumed by the await), a boxed `b` moved out of a binding, a boxed `a`
through a borrow (the binding dropped later: a free alone), catches the exception a boxed `b` throws, resumes a boxed
`a` once through a borrow and drops it suspended (its destroy drops the token, the heap check sees the free), calls
the callback it was handed (a function pointer to `cb(n) -> dyn`, held in an option) and awaits the dyn it yields,
and boxes `c` over a mutable borrow of a local, awaits it in place and reads the local after (`drive` is declared
non-throwing, so its body is one try: an exception reaching its catch is a failure). `main` spawns `drive`,
runs the executor, checks the drop count (one token per `a`/`b` run: six) and exits with the failed checks. ERR_BORROW
reads the borrowed local while the dyn holding its loan is alive: it must fail to compile."""

from ..llvm.kit import Kit
from ..eco_mb import p
from ..root_mode import APP, platform_let, root_mode_finish
from ..target_mb import conv
from . import tasks

ERR_BORROW = "err_borrow"
# the tokens dropped by the end: a(3), b(4, 5), a(5), b(200, 1) (unwound), a(7) (destroyed suspended), a(11)
EXPECTED_DROPS = 6


def module(e, mode=APP):
    k = Kit(e)
    top = []
    k.bind(top)
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    tasks.bind_libs(e, k, top)
    top.append(e.let("coro_dyn", e.import_local("coro_dyn", "coro-dyn-llvm.atz")))
    top.append(e.let("destructor", e.import_local("destructor", "destructor-sys.atz")))
    top.append(e.let("option", e.import_local("option", "option-llvm.atz")))
    v = e.v
    let = e.let
    io = tasks.Io(e, k)

    def i64(n):
        return k.num(n, "t_i64")

    # the erased signature and the dyn type over it
    top.append(
        let(
            "sig",
            e.call(k.llvm("fn_throws"), e.rec(p("params", e.tup()), p("ret", v("t_i64")), p("throws", v("t_i64")))),
        )
    )
    top.append(let("dyn", e.call(e.fld(v("coro_dyn"), "type"), v("sig"))))
    for f in ["type", "mut", "await", "resume"]:
        top.append(let("dyn_" + f, e.fld(v("dyn"), f)))
    # the owned i64 token whose destroy counts into `drops`, and the owned local the borrowed argument comes from
    k.global_(top, "drops", "t_i32")

    def drops():
        return k.at(k.gptr("drops"))

    top.append(
        let(
            "tok_r",
            e.call(
                e.fld(v("destructor"), "type"),
                e.rec(p("under", v("t_i64")), p("destroy", e.stage(k.set(drops(), k.add(drops(), e.n(1)))))),
            ),
        )
    )
    top.append(let("own_tok", e.fld(v("tok_r"), "own")))
    top.append(let("loc_r", e.call(e.fld(v("destructor"), "local"), v("t_i64"))))
    top.append(let("loc_own", e.fld(v("loc_r"), "own")))
    top.append(let("loc_mut", e.fld(v("loc_r"), "mut")))
    # the coroutines, each declared as throwing i64 (the dyn's signature over its own parameters)

    def throwing(params):
        return e.call(
            k.llvm("fn_throws"),
            e.rec(p("params", e.tup(*[v(t) for t in params])), p("ret", v("t_i64")), p("throws", v("t_i64"))),
        )

    top.append(let("t_loop", e.fld(v("ex"), "loop")))
    top.append(let("a_fn_t", throwing(["t_loop", "t_i64"])))
    top.append(let("b_fn_t", throwing(["t_loop", "t_i64", "t_i64"])))
    top.append(let("c_fn_t", throwing(["t_loop", "loc_mut"])))

    def sleep():
        return io.await_op(io.ex("sleep", v("l"), k.num(1, "t_u64")))

    def lc():
        """A clone of the body's loop handle: what a boxed coroutine takes as its own."""
        return io.ex("loop_clone", v("l"))

    tasks.coro(
        e,
        k,
        top,
        "a",
        ["l", "n"],
        "a_fn_t",
        e.seq(let("tok", e.mb.as_(v("n"), k.lo("own_tok"))), sleep(), e.ret(k.mul(v("n"), i64(2)))),
        spawned=False,
    )
    tasks.coro(
        e,
        k,
        top,
        "b",
        ["l", "x", "y"],
        "b_fn_t",
        e.seq(
            let("tok", e.mb.as_(v("x"), k.lo("own_tok"))),
            sleep(),
            k.if_(k.gt(v("x"), i64(100)), e.call(k.lof("llvm", "throw"), v("x"))),
            e.ret(k.add(v("x"), v("y"))),
        ),
        spawned=False,
    )
    tasks.coro(
        e,
        k,
        top,
        "c",
        ["l", "m"],
        "c_fn_t",
        e.seq(k.set(v("m"), k.add(v("m"), i64(1))), sleep(), e.ret(k.val(v("m"), "t_i64"))),
        spawned=False,
    )
    for name in ["a", "b", "c"]:
        top.append(let("box_" + name, e.call(e.fld(v("coro_dyn"), "box"), e.rec(p("dyn", v("dyn")), p("co", v(name))))))
    # the callback: a function yielding a boxed `a`, held as a pointer in an option
    k.dep(top, "cb", ["l", "n"], ["t_loop", "t_i64"], "dyn_type", k.ret(k.call("box_a", v("l"), v("n"))))
    top.append(let("cb_t", k.fn_t(["t_loop", "t_i64"], "dyn_type")))
    top.append(let("cb_p", k.ptr_t("cb_t")))
    top.append(let("opt_cb", e.call(e.fld(v("option"), "type"), v("cb_p"))))
    top.append(let("opt_cb_t", e.fld(v("opt_cb"), "type")))
    top.append(let("drive_fn_t", k.fn_t(["t_loop", "opt_cb_t"], "t_void")))
    top.append(let("main_fn_t", k.fn_t([], "t_i32")))
    k.global_(top, "fails", "t_i32")

    def fails():
        return k.at(k.gptr("fails"))

    def count(cond):
        return k.if_(e.not_(cond), k.set(fails(), k.add(fails(), e.n(1))))

    def await_(d):
        return e.call(k.lo("dyn_await"), d)

    def as_mut(d):
        return e.mb.as_(d, k.lo("dyn_mut"))

    def box(name, *args):
        return k.call("box_" + name, lc(), *args)

    borrowed = [
        let("q", e.mb.as_(i64(5), k.lo("loc_own"))),
        let("d4", box("c", v("q"))),
        *([count(k.eq(k.val(v("q"), "t_i64"), i64(5)))] if mode == ERR_BORROW else []),
        count(k.eq(await_(k.m(v("d4"), "move")), i64(6))),
        count(k.eq(k.val(v("q"), "t_i64"), i64(6))),
    ]
    # `drive` is declared non-throwing while every erased `await` and `resume` throws the signature's exception: its
    # body is one try, whose catch counts an unexpected exception as a failure
    checks = e.seq(
        # (1) a temporary, consumed by the await
        count(k.eq(await_(box("a", i64(3))), i64(6))),
        # (2) a binding, moved into the await
        let("d", box("b", i64(4), i64(5))),
        count(k.eq(await_(k.m(v("d"), "move")), i64(9))),
        # (3) through a borrow: the binding keeps the dyn (finished) and frees it when it drops
        let("d2", box("a", i64(5))),
        count(k.eq(await_(as_mut(v("d2"))), i64(10))),
        # (4) the exception propagates through the erased resume
        e.mb.try_catch_finally(
            e.seq(await_(box("b", i64(200), i64(1))), count(k.b(False))),
            ("err", k.lo("t_i64"), count(k.eq(v("err"), i64(200)))),
            None,
        ),
        # (5) resumed once (suspended on the sleep), then dropped suspended: destroy drops the token, then the free
        e.seq(let("d3", box("a", i64(7))), count(e.not_(e.call(k.lo("dyn_resume"), as_mut(v("d3")))))),
        # (6) the callback through its pointer, its dyn awaited
        e.match_of(
            v("cb"),
            "f",
            None,
            p("some", count(k.eq(await_(e.call(k.fn_of(v("f"), "cb_t"), e.tup(lc(), i64(11)))), i64(22)))),
            p("none", count(k.b(False))),
        ),
        # (7) a boxed coroutine over a mutable borrow of a local: the dyn holds the loan until the await consumes it
        e.seq(*borrowed),
    )
    drive = e.mb.try_catch_finally(checks, ("unexpected", k.lo("t_i64"), count(k.b(False))), None)
    tasks.coro(e, k, top, "drive", ["l", "cb"], "drive_fn_t", drive)
    body = tasks.main_body(
        e,
        k,
        k.set(fails(), k.num(0, "t_i32")),
        k.set(drops(), k.num(0, "t_i32")),
        let("g", io.ex("group", k.num(1, "t_i32"))),
        let("l0", io.ex("loop_at", v("g"), k.num(0, "t_i32"))),
        tasks.spawn(
            e,
            k,
            "drive",
            v("l0"),
            io.ex("loop_clone", v("l0")),
            e.call(k.lof("opt_cb", "some"), conv(e, k.lof("llvm", "fn_to_ptr"), k.lo("cb"), k.lo("cb_p"))),
        ),
        count(k.eq(io.ex("run", v("g")), e.n(0))),
        count(k.eq(drops(), k.num(EXPECTED_DROPS, "t_i32"))),
        e.mb.return_to("main", fails()),
    )
    top.append(platform_let(e))
    top.append(
        let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(p("mod", v("ll")), p("params", e.tup()), p("ty", v("main_fn_t")), p("body", e.stage(body))),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("platform"), v("ll")))
    return top
