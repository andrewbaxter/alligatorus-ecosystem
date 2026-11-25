"""postgres_uv_test.atz: an llvm app checking postgres_uv.atz against a server (tests/postgres/postgres_test.sh makes
one, as for postgres_test.atz): postgres_test.atz's checks (client_test.py `checks`), each library call awaited from
one coroutine task (`checks`, over its loop handle) on the executor; `main` makes a group of one loop, spawns it there
and runs the group (dropping the group tears the executor down). The app exits
with the number of failed checks (each printed `fail N`) plus the tasks `run` left."""

import itertools

from ..source_builder import entry
from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish
from ..uv import tasks
from . import client_test, client_uv

FILE = "postgres_uv_test.atz"


class Awaiting:
    """The checks' harness over postgres_uv.atz: a library call is the coroutine's `call`, awaited in place; text
    arguments are owned byte vecs of their constants bound first (the call borrows them), in a block yielding the
    call's result."""

    def __init__(self, builder, k, io):
        self.builder = builder
        self.k = k
        self.io = io
        self.lower_use = k.lower_use
        self.calls = itertools.count()
        self.checks = itertools.count()

    def postgres_field(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("pg"), name))

    def loop(self):
        return self.k.lower_field("llvm", "loop")

    def check(self, cond):
        """A check (its index N from 0) printing `fail N` and counting in the global `fails` when `cond` fails."""
        k = self.k
        return k.if_(
            self.builder.not_(cond),
            k.library_call("c", "printf", k.c_string("s_fail"), k.number(next(self.checks), "type_i32")),
            k.set(k.at(k.global_pointer("fails")), k.add(k.at(k.global_pointer("fails")), self.builder.number(1))),
        )

    def call(self, name, *args):
        builder = self.builder
        n = next(self.calls)
        lets = []
        # a connection is made on the task's loop (`l`, the coroutine's parameter)
        real = [builder.use("l")] if name == "connect" else []
        for j, a in enumerate(args):
            if isinstance(a, client_test.Text):
                b = f"__t{n}_{j}"
                lets.append(builder.let(b, self.io.text_buffer(a.name)))
                real.append(builder.use(b))
            else:
                real.append(a)
        awaited = builder.call(
            builder.lower(builder.field(builder.use("pg"), name, "call")),
            real[0] if len(real) == 1 else builder.tuple(*real),
        )
        if not lets:
            return awaited
        label = f"__c{n}"
        return builder.module_builder.labeled(
            label, builder.sequence(*lets, builder.module_builder.return_to(label, awaited))
        )


def module(builder):
    k = Kit(builder)
    v = builder.use
    top = []
    k.bind(top)
    top.append(builder.let("ll", builder.call(k.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, k, top)
    for name, text in client_test.TEXTS:
        k.text(top, name, text)
    k.text(top, "s_fail", "fail %d\n")
    k.global_zeroed(top, "fails", "type_i32")
    client_test.pg_let(builder, top, client_uv.FILE)
    top.append(builder.let("t_loop", builder.field(builder.use("ex"), "loop")))
    top.append(builder.let("checks_fn_t", k.function_type(["t_loop"], "type_void")))
    top.append(builder.let("main_fn_t", k.function_type([], "type_i32")))
    io = tasks.Io(builder, k)
    tasks.coroutine(
        builder,
        k,
        top,
        "checks",
        ["l"],
        "checks_fn_t",
        builder.sequence(*client_test.checks(builder, Awaiting(builder, k, io))),
    )
    body = tasks.main_body(
        builder,
        k,
        k.set(k.at(k.global_pointer("fails")), k.number(0, "type_i32")),
        builder.let("g", io.executor_call("group", k.number(1, "type_i32"))),
        builder.let("l0", io.executor_call("loop_at", v("g"), k.number(0, "type_i32"))),
        tasks.spawn(builder, k, "checks", v("l0"), io.executor_call("loop_clone", v("l0"))),
        builder.let("left", io.executor_call("run", v("g"))),
        builder.module_builder.return_to("main", k.add(builder.use("left"), k.at(k.global_pointer("fails")))),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    entry("mod", builder.use("ll")),
                    entry("parameters", builder.tuple()),
                    entry("ty", builder.use("main_fn_t")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top
