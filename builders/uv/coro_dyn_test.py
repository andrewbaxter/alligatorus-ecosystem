"""coroutine_dyn_uv_test.atz (and its failing variant): an llvm app checking coroutine_dyn_llvm.atz on executor_uv.atz. One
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
from ..source_builder import entry
from ..root_mode import APP, platform_let, root_mode_finish
from ..target_builder import convert
from . import tasks

ERR_BORROW = "err_borrow"
# the tokens dropped by the end: a(3), b(4, 5), a(5), b(200, 1) (unwound), a(7) (destroyed suspended), a(11)
EXPECTED_DROPS = 6


def module(builder, mode=APP):
    k = Kit(builder)
    top = []
    k.bind(top)
    top.append(builder.let("ll", builder.call(k.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, k, top)
    top.append(builder.let("coro_dyn", builder.import_local("coro_dyn", "coroutine_dyn_llvm.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")))
    top.append(builder.let("option", builder.import_local("option", "option_llvm.atz")))
    v = builder.use
    let = builder.let
    io = tasks.Io(builder, k)

    def i64(n):
        return k.number(n, "type_i64")

    # the erased signature and the dyn type over it
    top.append(
        let(
            "sig",
            builder.call(
                k.llvm("fn_throws"),
                builder.record(
                    entry("parameters", builder.tuple()), entry("ret", v("type_i64")), entry("throws", v("type_i64"))
                ),
            ),
        )
    )
    top.append(let("dyn", builder.call(builder.field(v("coro_dyn"), "type"), v("sig"))))
    for f in ["type", "mut", "await", "resume"]:
        top.append(let("dyn_" + f, builder.field(v("dyn"), f)))
    # the owned i64 token whose destroy counts into `drops`, and the owned local the borrowed argument comes from
    k.global_zeroed(top, "drops", "type_i32")

    def drops():
        return k.at(k.global_pointer("drops"))

    top.append(
        let(
            "token_types",
            builder.call(
                builder.field(v("destructor"), "type"),
                builder.record(
                    entry("under", v("type_i64")),
                    entry("destroy", builder.stage(k.set(drops(), k.add(drops(), builder.number(1))))),
                ),
            ),
        )
    )
    top.append(let("own_token", builder.field(v("token_types"), "own")))
    top.append(let("loc_r", builder.call(builder.field(v("destructor"), "local"), v("type_i64"))))
    top.append(let("loc_own", builder.field(v("loc_r"), "own")))
    top.append(let("loc_mut", builder.field(v("loc_r"), "mut")))
    # the coroutines, each declared as throwing i64 (the dyn's signature over its own parameters)

    def throwing(params):
        return builder.call(
            k.llvm("fn_throws"),
            builder.record(
                entry("parameters", builder.tuple(*[v(t) for t in params])),
                entry("ret", v("type_i64")),
                entry("throws", v("type_i64")),
            ),
        )

    top.append(let("t_loop", builder.field(v("ex"), "loop")))
    top.append(let("a_fn_t", throwing(["t_loop", "t_i64"])))
    top.append(let("b_fn_t", throwing(["t_loop", "t_i64", "t_i64"])))
    top.append(let("c_fn_t", throwing(["t_loop", "loc_mut"])))

    def sleep():
        return io.await_operation(io.executor_call("sleep", v("l"), k.number(1, "type_u64")))

    def lc():
        """A clone of the body's loop handle: what a boxed coroutine takes as its own."""
        return io.executor_call("loop_clone", v("l"))

    tasks.coroutine(
        builder,
        k,
        top,
        "a",
        ["l", "n"],
        "a_fn_t",
        builder.sequence(
            let("tok", builder.module_builder.as_(v("n"), k.lower_use("own_token"))),
            sleep(),
            builder.return_(k.multiply(v("n"), i64(2))),
        ),
        spawned=False,
    )
    tasks.coroutine(
        builder,
        k,
        top,
        "b",
        ["l", "x", "y"],
        "b_fn_t",
        builder.sequence(
            let("tok", builder.module_builder.as_(v("x"), k.lower_use("own_token"))),
            sleep(),
            k.if_(k.greater(v("x"), i64(100)), builder.call(k.lower_field("llvm", "throw"), v("x"))),
            builder.return_(k.add(v("x"), v("y"))),
        ),
        spawned=False,
    )
    tasks.coroutine(
        builder,
        k,
        top,
        "c",
        ["l", "m"],
        "c_fn_t",
        builder.sequence(
            k.set(v("m"), k.add(v("m"), i64(1))), sleep(), builder.return_(k.value_copy(v("m"), "type_i64"))
        ),
        spawned=False,
    )
    for name in ["a", "b", "c"]:
        top.append(
            let(
                "box_" + name,
                builder.call(
                    builder.field(v("coro_dyn"), "box"), builder.record(entry("dyn", v("dyn")), entry("co", v(name)))
                ),
            )
        )
    # the callback: a function yielding a boxed `a`, held as a pointer in an option
    k.dependency(top, "cb", ["l", "n"], ["t_loop", "t_i64"], "dyn_type", k.return_(k.call("box_a", v("l"), v("n"))))
    top.append(let("cb_t", k.function_type(["t_loop", "t_i64"], "dyn_type")))
    top.append(let("cb_p", k.pointer_type("cb_t")))
    top.append(let("opt_cb", builder.call(builder.field(v("option"), "type"), v("cb_p"))))
    top.append(let("opt_cb_t", builder.field(v("opt_cb"), "type")))
    top.append(let("drive_fn_t", k.function_type(["t_loop", "opt_cb_t"], "type_void")))
    top.append(let("main_fn_t", k.function_type([], "type_i32")))
    k.global_zeroed(top, "fails", "type_i32")

    def fails():
        return k.at(k.global_pointer("fails"))

    def count(cond):
        return k.if_(builder.not_(cond), k.set(fails(), k.add(fails(), builder.number(1))))

    def await_(d):
        return builder.call(k.lower_use("dyn_await"), d)

    def as_mut(d):
        return builder.module_builder.as_(d, k.lower_use("dyn_mut"))

    def box(name, *args):
        return k.call("box_" + name, lc(), *args)

    borrowed = [
        let("q", builder.module_builder.as_(i64(5), k.lower_use("loc_own"))),
        let("d4", box("c", v("q"))),
        *([count(k.equal(k.value_copy(v("q"), "type_i64"), i64(5)))] if mode == ERR_BORROW else []),
        count(k.equal(await_(k.call_method(v("d4"), "move")), i64(6))),
        count(k.equal(k.value_copy(v("q"), "type_i64"), i64(6))),
    ]
    # `drive` is declared non-throwing while every erased `await` and `resume` throws the signature's exception: its
    # body is one try, whose catch counts an unexpected exception as a failure
    checks = builder.sequence(
        # (1) a temporary, consumed by the await
        count(k.equal(await_(box("a", i64(3))), i64(6))),
        # (2) a binding, moved into the await
        let("d", box("b", i64(4), i64(5))),
        count(k.equal(await_(k.call_method(v("d"), "move")), i64(9))),
        # (3) through a borrow: the binding keeps the dyn (finished) and frees it when it drops
        let("d2", box("a", i64(5))),
        count(k.equal(await_(as_mut(v("d2"))), i64(10))),
        # (4) the exception propagates through the erased resume
        builder.module_builder.try_catch_finally(
            builder.sequence(await_(box("b", i64(200), i64(1))), count(k.boolean(False))),
            ("err", k.lower_use("type_i64"), count(k.equal(v("err"), i64(200)))),
            None,
        ),
        # (5) resumed once (suspended on the sleep), then dropped suspended: destroy drops the token, then the free
        builder.sequence(
            let("d3", box("a", i64(7))), count(builder.not_(builder.call(k.lower_use("dyn_resume"), as_mut(v("d3")))))
        ),
        # (6) the callback through its pointer, its dyn awaited
        builder.match_of(
            v("cb"),
            "f",
            None,
            entry(
                "some",
                count(
                    k.equal(await_(builder.call(k.function_of(v("f"), "cb_t"), builder.tuple(lc(), i64(11)))), i64(22))
                ),
            ),
            entry("none", count(k.boolean(False))),
        ),
        # (7) a boxed coroutine over a mutable borrow of a local: the dyn holds the loan until the await consumes it
        builder.sequence(*borrowed),
    )
    drive = builder.module_builder.try_catch_finally(
        checks, ("unexpected", k.lower_use("type_i64"), count(k.boolean(False))), None
    )
    tasks.coroutine(builder, k, top, "drive", ["l", "cb"], "drive_fn_t", drive)
    body = tasks.main_body(
        builder,
        k,
        k.set(fails(), k.number(0, "type_i32")),
        k.set(drops(), k.number(0, "type_i32")),
        let("g", io.executor_call("group", k.number(1, "type_i32"))),
        let("l0", io.executor_call("loop_at", v("g"), k.number(0, "type_i32"))),
        tasks.spawn(
            builder,
            k,
            "drive",
            v("l0"),
            io.executor_call("loop_clone", v("l0")),
            builder.call(
                k.lower_field("opt_cb", "some"),
                convert(builder, k.lower_field("llvm", "function_to_pointer"), k.lower_use("cb"), k.lower_use("cb_p")),
            ),
        ),
        count(k.equal(io.executor_call("run", v("g")), builder.number(0))),
        count(k.equal(drops(), k.number(EXPECTED_DROPS, "type_i32"))),
        builder.module_builder.return_to("main", fails()),
    )
    top.append(platform_let(builder))
    top.append(
        let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    entry("mod", v("ll")),
                    entry("parameters", builder.tuple()),
                    entry("ty", v("main_fn_t")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), v("ll")))
    return top
