"""coroutine_dynamic_uv_test.atz (and its failing variant): an llvm app checking coroutine_dynamic_llvm.atz on
executor_uv.atz. One dynamic type `function_throws(() -> i64 throws i64)` boxes three coroutines of different frame
types, each over its loop handle (the sleeps are a loop's): `doubled(l, number)` (holds an owned token whose destroy
counts into `drops`, sleeps, yields `number * 2`), `summed(l, first, second)` (a token, sleeps, throws `first` over
100, else yields `first + second`) and `incremented(l, borrowed)` over a mutable borrow of an i64 (adds one in place,
sleeps, yields the sum). The task `drive` awaits a boxed `doubled` as a temporary (consumed by the await), a boxed
`summed` moved out of a binding, a boxed `doubled` through a borrow (the binding dropped later: a free alone), catches
the exception a boxed `summed` throws, resumes a boxed `doubled` once through a borrow and drops it suspended (its
destroy drops the token, the heap check sees the free), calls the callback it was handed (a function pointer to
`callback(number) -> dynamic`, held in an option) and awaits the dynamic it yields, and boxes `incremented` over a
mutable borrow of a local, awaits it in place and reads the local after (`drive` is declared non-throwing, so its body
is one try: an exception reaching its catch is a failure). `main` spawns `drive`, runs the executor, checks the drop
count (one token per `doubled`/`summed` run: six) and exits with the failed checks. ERROR_BORROW reads the borrowed
local while the dynamic holding its loan is alive: it must fail to compile."""

from ..llvm.kit import Kit
from ..source_builder import entry
from ..root_mode import APP, platform_let, root_mode_finish
from ..target_builder import convert
from . import tasks

ERROR_BORROW = "error_borrow"
# the tokens dropped by the end: doubled(3), summed(4, 5), doubled(5), summed(200, 1) (unwound), doubled(7) (destroyed
# suspended), doubled(11)
EXPECTED_DROPS = 6


def module(builder, mode=APP):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, kit, top)
    top.append(
        builder.let("coroutine_dynamic", builder.import_local("coroutine_dynamic", "coroutine_dynamic_llvm.atz"))
    )
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")))
    top.append(builder.let("option", builder.import_local("option", "option_llvm.atz")))
    use = builder.use
    let = builder.let
    io = tasks.Io(builder, kit)

    def i64(value):
        return kit.number(value, "type_i64")

    # the erased signature and the dynamic type over it
    top.append(
        let(
            "signature",
            builder.call(
                kit.llvm("function_throws"),
                builder.record(
                    entry("parameters", builder.tuple()),
                    entry("return_type", use("type_i64")),
                    entry("throws", use("type_i64")),
                ),
            ),
        )
    )
    top.append(let("dynamic", builder.call(builder.field(use("coroutine_dynamic"), "type"), use("signature"))))
    for field_name in ["type", "mut", "await", "resume"]:
        top.append(let("dynamic_" + field_name, builder.field(use("dynamic"), field_name)))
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
    top.append(let("local_types", builder.call(builder.field(use("destructor"), "local"), use("type_i64"))))
    top.append(let("local_own", builder.field(use("local_types"), "own")))
    top.append(let("local_mut", builder.field(use("local_types"), "mut")))
    # the coroutines, each declared as throwing i64 (the dynamic's signature over its own parameters)

    def throwing(parameters):
        return builder.call(
            kit.llvm("function_throws"),
            builder.record(
                entry("parameters", builder.tuple(*[use(type_name) for type_name in parameters])),
                entry("return_type", use("type_i64")),
                entry("throws", use("type_i64")),
            ),
        )

    top.append(let("type_loop", builder.field(use("executor"), "loop")))
    top.append(let("doubled_function_type", throwing(["type_loop", "type_i64"])))
    top.append(let("summed_function_type", throwing(["type_loop", "type_i64", "type_i64"])))
    top.append(let("incremented_function_type", throwing(["type_loop", "local_mut"])))

    def sleep():
        return io.await_operation(io.executor_call("sleep", use("loop"), kit.number(1, "type_u64")))

    def loop_clone():
        """A clone of the body's loop handle: what a boxed coroutine takes as its own."""
        return io.executor_call("loop_clone", use("loop"))

    tasks.coroutine(
        builder,
        kit,
        top,
        "doubled",
        ["loop", "number"],
        "doubled_function_type",
        builder.sequence(
            let("token", builder.module_builder.as_(use("number"), kit.lower_use("own_token"))),
            sleep(),
            builder.return_(kit.multiply(use("number"), i64(2))),
        ),
        spawned=False,
    )
    tasks.coroutine(
        builder,
        kit,
        top,
        "summed",
        ["loop", "first", "second"],
        "summed_function_type",
        builder.sequence(
            let("token", builder.module_builder.as_(use("first"), kit.lower_use("own_token"))),
            sleep(),
            kit.if_(kit.greater(use("first"), i64(100)), builder.call(kit.lower_field("llvm", "throw"), use("first"))),
            builder.return_(kit.add(use("first"), use("second"))),
        ),
        spawned=False,
    )
    tasks.coroutine(
        builder,
        kit,
        top,
        "incremented",
        ["loop", "borrowed"],
        "incremented_function_type",
        builder.sequence(
            kit.set(use("borrowed"), kit.add(use("borrowed"), i64(1))),
            sleep(),
            builder.return_(kit.value_copy(use("borrowed"), "type_i64")),
        ),
        spawned=False,
    )
    for name in ["doubled", "summed", "incremented"]:
        top.append(
            let(
                "box_" + name,
                builder.call(
                    builder.field(use("coroutine_dynamic"), "box"),
                    builder.record(entry("dynamic", use("dynamic")), entry("coroutine", use(name))),
                ),
            )
        )
    # the callback: a function yielding a boxed `doubled`, held as a pointer in an option
    kit.dependency(
        top,
        "callback",
        ["loop", "number"],
        ["type_loop", "type_i64"],
        "dynamic_type",
        kit.return_(kit.call("box_doubled", use("loop"), use("number"))),
    )
    top.append(let("callback_type", kit.function_type(["type_loop", "type_i64"], "dynamic_type")))
    top.append(let("callback_pointer_type", kit.pointer_type("callback_type")))
    top.append(let("option_callback", builder.call(builder.field(use("option"), "type"), use("callback_pointer_type"))))
    top.append(let("option_callback_type", builder.field(use("option_callback"), "type")))
    top.append(let("drive_function_type", kit.function_type(["type_loop", "option_callback_type"], "type_void")))
    top.append(let("main_function_type", kit.function_type([], "type_i32")))
    kit.global_zeroed(top, "fails", "type_i32")

    def fails():
        return kit.at(kit.global_pointer("fails"))

    def count(condition):
        return kit.if_(builder.not_(condition), kit.set(fails(), kit.add(fails(), builder.number(1))))

    def await_(dynamic):
        return builder.call(kit.lower_use("dynamic_await"), dynamic)

    def as_mut(dynamic):
        return builder.module_builder.as_(dynamic, kit.lower_use("dynamic_mut"))

    def box(name, *arguments):
        return kit.call("box_" + name, loop_clone(), *arguments)

    borrowed = [
        let("local", builder.module_builder.as_(i64(5), kit.lower_use("local_own"))),
        let("dynamic_borrowing", box("incremented", use("local"))),
        *([count(kit.equal(kit.value_copy(use("local"), "type_i64"), i64(5)))] if mode == ERROR_BORROW else []),
        count(kit.equal(await_(kit.call_method(use("dynamic_borrowing"), "move")), i64(6))),
        count(kit.equal(kit.value_copy(use("local"), "type_i64"), i64(6))),
    ]
    # `drive` is declared non-throwing while every erased `await` and `resume` throws the signature's exception: its
    # body is one try, whose catch counts an unexpected exception as a failure
    checks = builder.sequence(
        # (1) a temporary, consumed by the await
        count(kit.equal(await_(box("doubled", i64(3))), i64(6))),
        # (2) a binding, moved into the await
        let("dynamic_moved", box("summed", i64(4), i64(5))),
        count(kit.equal(await_(kit.call_method(use("dynamic_moved"), "move")), i64(9))),
        # (3) through a borrow: the binding keeps the dynamic (finished) and frees it when it drops
        let("dynamic_borrowed", box("doubled", i64(5))),
        count(kit.equal(await_(as_mut(use("dynamic_borrowed"))), i64(10))),
        # (4) the exception propagates through the erased resume
        builder.module_builder.try_catch_finally(
            builder.sequence(await_(box("summed", i64(200), i64(1))), count(kit.boolean(False))),
            ("error", kit.lower_use("type_i64"), count(kit.equal(use("error"), i64(200)))),
            None,
        ),
        # (5) resumed once (suspended on the sleep), then dropped suspended: destroy drops the token, then the free
        builder.sequence(
            let("dynamic_suspended", box("doubled", i64(7))),
            count(builder.not_(builder.call(kit.lower_use("dynamic_resume"), as_mut(use("dynamic_suspended"))))),
        ),
        # (6) the callback through its pointer, its dynamic awaited
        builder.match_of(
            use("callback_option"),
            "function",
            None,
            entry(
                "some",
                count(
                    kit.equal(
                        await_(
                            builder.call(
                                kit.function_of(use("function"), "callback_type"), builder.tuple(loop_clone(), i64(11))
                            )
                        ),
                        i64(22),
                    )
                ),
            ),
            entry("none", count(kit.boolean(False))),
        ),
        # (7) a boxed coroutine over a mutable borrow of a local: the dynamic holds the loan until the await consumes it
        builder.sequence(*borrowed),
    )
    drive = builder.module_builder.try_catch_finally(
        checks, ("unexpected", kit.lower_use("type_i64"), count(kit.boolean(False))), None
    )
    tasks.coroutine(builder, kit, top, "drive", ["loop", "callback_option"], "drive_function_type", drive)
    body = tasks.main_body(
        builder,
        kit,
        kit.set(fails(), kit.number(0, "type_i32")),
        kit.set(drops(), kit.number(0, "type_i32")),
        let("group", io.executor_call("group", kit.number(1, "type_i32"))),
        let("loop", io.executor_call("loop_at", use("group"), kit.number(0, "type_i32"))),
        tasks.spawn(
            builder,
            kit,
            "drive",
            use("loop"),
            io.executor_call("loop_clone", use("loop")),
            builder.call(
                kit.lower_field("option_callback", "some"),
                convert(
                    builder,
                    kit.lower_field("llvm", "function_to_pointer"),
                    kit.lower_use("callback"),
                    kit.lower_use("callback_pointer_type"),
                ),
            ),
        ),
        count(kit.equal(io.executor_call("run", use("group")), builder.number(0))),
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
