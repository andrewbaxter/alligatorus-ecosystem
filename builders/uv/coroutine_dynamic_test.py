"""coroutine_dyn_uv_test.atz (and its failing variant): an llvm app checking coroutine_dyn_llvm.atz on executor_uv.atz.
One dyn type `fn_throws(() -> i64 throws i64)` boxes three coroutines of different frame types, each over its loop
handle (the sleeps are a loop's): `a(l, n)` (holds an owned token whose destroy counts into `drops`, sleeps, yields `n *
2`), `b(l, x, y)` (a token, sleeps, throws `x` over 100, else yields `x + y`) and `c(l, m)` over a mutable borrow of an
i64 (adds one in place, sleeps, yields the sum). The task `drive` awaits a boxed `a` as a temporary (consumed by the
await), a boxed `b` moved out of a binding, a boxed `a` through a borrow (the binding dropped later: a free alone),
catches the exception a boxed `b` throws, resumes a boxed `a` once through a borrow and drops it suspended (its destroy
drops the token, the heap check sees the free), calls the callback it was handed (a function pointer to `cb(n) -> dyn`,
held in an option) and awaits the dyn it yields, and boxes `c` over a mutable borrow of a local, awaits it in place and
reads the local after (`drive` is declared non-throwing, so its body is one try: an exception reaching its catch is a
failure). `main` spawns `drive`, runs the executor, checks the drop count (one token per `a`/`b` run: six) and exits
with the failed checks. ERR_BORROW reads the borrowed local while the dyn holding its loan is alive: it must fail to
compile."""

from ..llvm.kit import Kit
from ..source_builder import entry
from ..root_mode import APP, platform_let, root_mode_finish
from ..target_builder import convert
from . import tasks

ERROR_BORROW = "err_borrow"
# the tokens dropped by the end: a(3), b(4, 5), a(5), b(200, 1) (unwound), a(7) (destroyed suspended), a(11)
EXPECTED_DROPS = 6


def module(builder, mode=APP):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("ll", builder.call(kit.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, kit, top)
    top.append(builder.let("coro_dyn", builder.import_local("coro_dyn", "coroutine_dyn_llvm.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")))
    top.append(builder.let("option", builder.import_local("option", "option_llvm.atz")))
    use = builder.use
    let = builder.let
    io = tasks.Io(builder, kit)

    def i64(value):
        return kit.number(value, "type_i64")

    # the erased signature and the dyn type over it
    top.append(
        let(
            "sig",
            builder.call(
                kit.llvm("fn_throws"),
                builder.record(
                    entry("parameters", builder.tuple()),
                    entry("ret", use("type_i64")),
                    entry("throws", use("type_i64")),
                ),
            ),
        )
    )
    top.append(let("dyn", builder.call(builder.field(use("coro_dyn"), "type"), use("sig"))))
    for field_name in ["type", "mut", "await", "resume"]:
        top.append(let("dyn_" + field_name, builder.field(use("dyn"), field_name)))
    # the owned i64 token whose destroy counts into `drops`, and the owned local the borrowed argument comes from
    kit.global_zeroed(top, "drops", "type_i32")

    def drops():
        return kit.at(kit.global_pointer("drops"))

    top.append(
        let(
            "token_types",
            builder.call(
                builder.field(use("destructor"), "type"),
                builder.record(
                    entry("under", use("type_i64")),
                    entry("destroy", builder.stage(kit.set(drops(), kit.add(drops(), builder.number(1))))),
                ),
            ),
        )
    )
    top.append(let("own_token", builder.field(use("token_types"), "own")))
    top.append(let("loc_r", builder.call(builder.field(use("destructor"), "local"), use("type_i64"))))
    top.append(let("loc_own", builder.field(use("loc_r"), "own")))
    top.append(let("loc_mut", builder.field(use("loc_r"), "mut")))
    # the coroutines, each declared as throwing i64 (the dyn's signature over its own parameters)

    def throwing(parameters):
        return builder.call(
            kit.llvm("fn_throws"),
            builder.record(
                entry("parameters", builder.tuple(*[use(type_name) for type_name in parameters])),
                entry("ret", use("type_i64")),
                entry("throws", use("type_i64")),
            ),
        )

    top.append(let("t_loop", builder.field(use("ex"), "loop")))
    top.append(let("a_fn_t", throwing(["t_loop", "t_i64"])))
    top.append(let("b_fn_t", throwing(["t_loop", "t_i64", "t_i64"])))
    top.append(let("c_fn_t", throwing(["t_loop", "loc_mut"])))

    def sleep():
        return io.await_operation(io.executor_call("sleep", use("l"), kit.number(1, "type_u64")))

    def loop_clone():
        """A clone of the body's loop handle: what a boxed coroutine takes as its own."""
        return io.executor_call("loop_clone", use("l"))

    tasks.coroutine(
        builder,
        kit,
        top,
        "a",
        ["l", "n"],
        "a_fn_t",
        builder.sequence(
            let("tok", builder.module_builder.as_(use("n"), kit.lower_use("own_token"))),
            sleep(),
            builder.return_(kit.multiply(use("n"), i64(2))),
        ),
        spawned=False,
    )
    tasks.coroutine(
        builder,
        kit,
        top,
        "b",
        ["l", "x", "y"],
        "b_fn_t",
        builder.sequence(
            let("tok", builder.module_builder.as_(use("x"), kit.lower_use("own_token"))),
            sleep(),
            kit.if_(kit.greater(use("x"), i64(100)), builder.call(kit.lower_field("llvm", "throw"), use("x"))),
            builder.return_(kit.add(use("x"), use("y"))),
        ),
        spawned=False,
    )
    tasks.coroutine(
        builder,
        kit,
        top,
        "c",
        ["l", "m"],
        "c_fn_t",
        builder.sequence(
            kit.set(use("m"), kit.add(use("m"), i64(1))), sleep(), builder.return_(kit.value_copy(use("m"), "type_i64"))
        ),
        spawned=False,
    )
    for name in ["a", "b", "c"]:
        top.append(
            let(
                "box_" + name,
                builder.call(
                    builder.field(use("coro_dyn"), "box"),
                    builder.record(entry("dyn", use("dyn")), entry("co", use(name))),
                ),
            )
        )
    # the callback: a function yielding a boxed `a`, held as a pointer in an option
    kit.dependency(
        top, "cb", ["l", "n"], ["t_loop", "t_i64"], "dyn_type", kit.return_(kit.call("box_a", use("l"), use("n")))
    )
    top.append(let("cb_t", kit.function_type(["t_loop", "t_i64"], "dyn_type")))
    top.append(let("cb_p", kit.pointer_type("cb_t")))
    top.append(let("opt_cb", builder.call(builder.field(use("option"), "type"), use("cb_p"))))
    top.append(let("opt_cb_t", builder.field(use("opt_cb"), "type")))
    top.append(let("drive_fn_t", kit.function_type(["t_loop", "opt_cb_t"], "type_void")))
    top.append(let("main_fn_t", kit.function_type([], "type_i32")))
    kit.global_zeroed(top, "fails", "type_i32")

    def fails():
        return kit.at(kit.global_pointer("fails"))

    def count(condition):
        return kit.if_(builder.not_(condition), kit.set(fails(), kit.add(fails(), builder.number(1))))

    def await_(dynamic):
        return builder.call(kit.lower_use("dyn_await"), dynamic)

    def as_mut(dynamic):
        return builder.module_builder.as_(dynamic, kit.lower_use("dyn_mut"))

    def box(name, *arguments):
        return kit.call("box_" + name, loop_clone(), *arguments)

    borrowed = [
        let("q", builder.module_builder.as_(i64(5), kit.lower_use("loc_own"))),
        let("d4", box("c", use("q"))),
        *([count(kit.equal(kit.value_copy(use("q"), "type_i64"), i64(5)))] if mode == ERROR_BORROW else []),
        count(kit.equal(await_(kit.call_method(use("d4"), "move")), i64(6))),
        count(kit.equal(kit.value_copy(use("q"), "type_i64"), i64(6))),
    ]
    # `drive` is declared non-throwing while every erased `await` and `resume` throws the signature's exception: its
    # body is one try, whose catch counts an unexpected exception as a failure
    checks = builder.sequence(
        # (1) a temporary, consumed by the await
        count(kit.equal(await_(box("a", i64(3))), i64(6))),
        # (2) a binding, moved into the await
        let("d", box("b", i64(4), i64(5))),
        count(kit.equal(await_(kit.call_method(use("d"), "move")), i64(9))),
        # (3) through a borrow: the binding keeps the dyn (finished) and frees it when it drops
        let("d2", box("a", i64(5))),
        count(kit.equal(await_(as_mut(use("d2"))), i64(10))),
        # (4) the exception propagates through the erased resume
        builder.module_builder.try_catch_finally(
            builder.sequence(await_(box("b", i64(200), i64(1))), count(kit.boolean(False))),
            ("err", kit.lower_use("type_i64"), count(kit.equal(use("err"), i64(200)))),
            None,
        ),
        # (5) resumed once (suspended on the sleep), then dropped suspended: destroy drops the token, then the free
        builder.sequence(
            let("d3", box("a", i64(7))),
            count(builder.not_(builder.call(kit.lower_use("dyn_resume"), as_mut(use("d3"))))),
        ),
        # (6) the callback through its pointer, its dyn awaited
        builder.match_of(
            use("cb"),
            "f",
            None,
            entry(
                "some",
                count(
                    kit.equal(
                        await_(builder.call(kit.function_of(use("f"), "cb_t"), builder.tuple(loop_clone(), i64(11)))),
                        i64(22),
                    )
                ),
            ),
            entry("none", count(kit.boolean(False))),
        ),
        # (7) a boxed coroutine over a mutable borrow of a local: the dyn holds the loan until the await consumes it
        builder.sequence(*borrowed),
    )
    drive = builder.module_builder.try_catch_finally(
        checks, ("unexpected", kit.lower_use("type_i64"), count(kit.boolean(False))), None
    )
    tasks.coroutine(builder, kit, top, "drive", ["l", "cb"], "drive_fn_t", drive)
    body = tasks.main_body(
        builder,
        kit,
        kit.set(fails(), kit.number(0, "type_i32")),
        kit.set(drops(), kit.number(0, "type_i32")),
        let("g", io.executor_call("group", kit.number(1, "type_i32"))),
        let("l0", io.executor_call("loop_at", use("g"), kit.number(0, "type_i32"))),
        tasks.spawn(
            builder,
            kit,
            "drive",
            use("l0"),
            io.executor_call("loop_clone", use("l0")),
            builder.call(
                kit.lower_field("opt_cb", "some"),
                convert(
                    builder, kit.lower_field("llvm", "function_to_pointer"), kit.lower_use("cb"), kit.lower_use("cb_p")
                ),
            ),
        ),
        count(kit.equal(io.executor_call("run", use("g")), builder.number(0))),
        count(kit.equal(drops(), kit.number(EXPECTED_DROPS, "type_i32"))),
        builder.module_builder.return_to("main", fails()),
    )
    top.append(platform_let(builder))
    top.append(
        let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    entry("mod", use("ll")),
                    entry("parameters", builder.tuple()),
                    entry("ty", use("main_fn_t")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), use("ll")))
    return top
