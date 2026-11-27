"""postgres_uv_test.atz: an llvm app checking postgres_uv.atz against a server (tests/postgres/postgres_test.sh makes
one, as for postgres_test.atz): postgres_test.atz's checks (client_test.py `checks`), each library call awaited from
one coroutine task (`checks`, over its loop handle) on the executor; `main` makes a group of one loop, spawns it there
and runs the group (dropping the group tears the executor down). The app exits
with the number of failed checks (each printed `fail N`) plus the tasks `run` left."""

import itertools

from ..source_builder import entry
from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish
from ..target_builder import library_function_dependency
from ..uv import tasks
from . import client_test, client_uv

FILE = "postgres_uv_test.atz"


class Awaiting:
    """The checks' harness over postgres_uv.atz: a library call is the coroutine's `call`, awaited in place; text
    arguments are owned byte vecs of their constants bound first (the call borrows them), in a block yielding the
    call's result."""

    def __init__(self, builder, kit, io):
        self.builder = builder
        self.kit = kit
        self.io = io
        self.lower_use = kit.lower_use
        self.calls = itertools.count()
        self.checks = itertools.count()

    def postgres_field(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("postgres"), name))

    def loop(self):
        return self.kit.lower_field("llvm", "loop")

    def check(self, condition):
        """A check (its index N from 0) calling `check_failed(N)` when `condition` fails."""
        kit = self.kit
        builder = self.builder
        return kit.if_(
            builder.not_(condition),
            builder.call(self.lower_use("check_failed"), kit.number(next(self.checks), "type_i32")),
        )

    def call(self, name, *arguments):
        builder = self.builder
        call_index = next(self.calls)
        lets = []
        # a connection is made on the task's loop (`loop`, the coroutine's parameter)
        actual = [builder.use("loop")] if name == "connect" else []
        for argument_index, argument in enumerate(arguments):
            if isinstance(argument, client_test.Text):
                binding = f"__text_{call_index}_{argument_index}"
                lets.append(builder.let(binding, self.io.text_buffer(argument.name)))
                actual.append(builder.use(binding))
            else:
                actual.append(argument)
        awaited = builder.call(
            builder.lower(builder.field(builder.use("postgres"), name, "call")),
            actual[0] if len(actual) == 1 else builder.tuple(*actual),
        )
        if not lets:
            return awaited
        label = f"__call_{call_index}"
        return builder.module_builder.labeled(
            label, builder.sequence(*lets, builder.module_builder.return_to(label, awaited))
        )


def check_failed_let(builder, kit, top):
    """Binds in `top` the text `string_fail`, the global `fails` (the failed checks' count) and the function
    `check_failed(index)` (`Awaiting.check`): a failed check printed as `fail <index>` and counted in `fails`."""
    use = builder.use
    kit.text(top, "string_fail", "fail %d\n")
    kit.global_zeroed(top, "fails", "type_i32")
    # check_failed(index): a failed check printed as `fail <index>` and counted in the global `fails`
    top.append(builder.let("check_failed_function_type", kit.function_type(["type_i32"], "type_void")))
    library_function_dependency(
        builder,
        top,
        "llvm",
        "check_failed",
        ["index"],
        use("check_failed_function_type"),
        builder.sequence(
            kit.library_call("libc", "printf", kit.c_string("string_fail"), use("index")),
            kit.set(
                kit.at(kit.global_pointer("fails")), kit.add(kit.at(kit.global_pointer("fails")), builder.number(1))
            ),
        ),
    )


def module(builder):
    kit = Kit(builder)
    use = builder.use
    top = []
    kit.bind(top)
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, kit, top)
    for name, text in client_test.TEXTS:
        kit.text(top, name, text)
    check_failed_let(builder, kit, top)
    client_test.postgres_let(builder, top, client_uv.FILE)
    top.append(builder.let("type_loop", builder.field(builder.use("executor"), "loop")))
    top.append(builder.let("checks_function_type", kit.function_type(["type_loop"], "type_void")))
    top.append(builder.let("main_function_type", kit.function_type([], "type_i32")))
    io = tasks.Io(builder, kit, loop="loop")
    tasks.coroutine(
        builder,
        kit,
        top,
        "checks",
        ["loop"],
        "checks_function_type",
        builder.sequence(*client_test.checks(builder, Awaiting(builder, kit, io))),
    )
    body = tasks.main_body(
        builder,
        kit,
        kit.set(kit.at(kit.global_pointer("fails")), kit.number(0, "type_i32")),
        builder.let("group", io.executor_call("group", kit.number(1, "type_i32"))),
        builder.let("loop_0", io.executor_call("loop_at", use("group"), kit.number(0, "type_i32"))),
        tasks.spawn(builder, kit, "checks", use("loop_0"), io.executor_call("loop_clone", use("loop_0"))),
        builder.let("left", io.executor_call("run", use("group"))),
        builder.module_builder.return_to("main", kit.add(builder.use("left"), kit.at(kit.global_pointer("fails")))),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    entry("module", builder.use("llvm_module")),
                    entry("parameters", builder.tuple()),
                    entry("type", builder.use("main_function_type")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
