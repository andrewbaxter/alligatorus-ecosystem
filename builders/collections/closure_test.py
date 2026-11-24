"""closure-test.atz: an llvm app exercising closure-llvm.atz: one
`callable(i32) -> i32` signature; an accumulator closure whose captures are read and written across calls, a
closure over an owned capture (destroyed with the closure, counted into a cell), `closure.of` a plain function, and
`closure.callback_of` of a closure moved in (its owned callback destroys the closure when it drops); each exits with its
number of failed checks.

ERROR_<name> builds a callback that would outlive the closure it is made from, which `callback_of` refuses (the build
fails): of a closure's binding not moved out (`callback_binding`: `callback_of(adding)`) and of a borrow of it
(`callback_ref`: `callback_of(adding as callable_ref)`)."""

from .. import target_builder

from ..source_builder import entry
from ..memory import destructor
from ..target_builder import library_function_dependency, convert
from . import closure
from ..llvm.app import AppTest
from ..root_mode import APP

CELLS = ["counter_cell", "block_cell"]
ERROR_STEPS = ["callback_binding", "callback_ref"]


def module(builder, mode=APP):
    error_step = mode.removeprefix("error_") if mode.startswith("error_") else None
    app = AppTest(builder)
    library = app.target_use()
    app.primitive("void")
    app.pointer_type("type_pointer_void", "type_void")
    app.pointer_type("type_pointer_i32", "type_i32")
    app.let("pointer_cast", builder.field(library, "pointer_cast"))
    app.function_type("unary_function_type", ["type_pointer_void"], "type_void")
    app.function_type("double_function_type", ["type_pointer_void", "type_i32"], "type_i32")
    for name in CELLS:
        app.block(name, "type_i32")
    check = app.top_start()
    top = app.top
    lower_use = app.lower_use
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    top.append(builder.let("closure", builder.import_local("closure", closure.FILE)))

    def cell(pointer):
        return target_builder.pointer_at(
            builder,
            convert(builder, lower_use("pointer_cast"), pointer, lower_use("type_pointer_i32")),
            builder.number(0),
        )

    def block(name):
        """The static block `name` as a `ptr(void)`."""
        static_block = builder.call(lower_use(name), builder.tuple())
        return convert(builder, lower_use("pointer_cast"), static_block, lower_use("type_pointer_void"))

    def dependency(name, parameters, type_name, body):
        library_function_dependency(
            builder, top, app.target, name, parameters, builder.use(type_name), builder.sequence(*body)
        )

    counter = cell(block("counter_cell"))
    dependency(
        "block_destroy",
        ["context"],
        "unary_function_type",
        [builder.module_builder.set(counter, builder.module_builder.operator_add(counter, builder.number(1)))],
    )
    dependency(
        "double",
        ["context", "number"],
        "double_function_type",
        [builder.return_(builder.module_builder.operator_mul(builder.use("number"), builder.number(2)))],
    )
    top.append(
        builder.let(
            "block_destructor",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    entry("under", builder.use("type_pointer_void")),
                    entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("block_destroy")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("block_type", builder.field(builder.use("block_destructor"), "type")))
    top.append(builder.let("block_own", builder.field(builder.use("block_destructor"), "own")))
    top.append(
        builder.let(
            "callable_signature",
            builder.call(
                builder.field(builder.use("closure"), "callable"),
                builder.record(entry("arg", builder.use("type_i32")), entry("ret", builder.use("type_i32"))),
            ),
        )
    )
    top.append(builder.let("callable_type", builder.field(builder.use("callable_signature"), "type")))
    top.append(builder.let("callable_ref", builder.field(builder.use("callable_signature"), "ref")))

    # The closures over the constants above.
    def self_capture(name):
        return builder.field(builder.use("self"), name)

    # acc: total += step * arg, yielding total (two i32 captures, read and written)
    accumulator_body = builder.sequence(
        builder.module_builder.set(
            self_capture("total"),
            builder.module_builder.operator_add(
                self_capture("total"), builder.module_builder.operator_mul(self_capture("step"), builder.use("arg"))
            ),
        ),
        builder.return_(self_capture("total")),
    )
    # over: the owned block's cell plus arg (an owned capture, read as a borrow)
    over_body = builder.sequence(
        builder.return_(builder.module_builder.operator_add(cell(self_capture("block")), builder.use("arg")))
    )
    for name, captures, body in [
        ("accumulator", [("total", "type_i32"), ("step", "type_i32")], accumulator_body),
        ("over", [("block", "block_type")], over_body),
    ]:
        top.append(
            builder.let(
                name + "_make",
                builder.field(
                    builder.call(
                        builder.field(builder.use("closure"), "new"),
                        builder.record(
                            entry("callable", builder.use("callable_type")),
                            entry(
                                "capture",
                                builder.record(
                                    *[
                                        entry(capture_name, builder.use(capture_type))
                                        for capture_name, capture_type in captures
                                    ]
                                ),
                            ),
                            entry("body", builder.stage(body)),
                        ),
                    ),
                    "make",
                ),
            )
        )

    # kacc: the accumulator with captures keyed by an integer (the total) and a boolean (the step)
    def keyed_capture(key):
        return builder.module_builder.field(builder.use("self"), key)

    keyed_accumulator_body = builder.sequence(
        builder.module_builder.set(
            keyed_capture(builder.number(0)),
            builder.module_builder.operator_add(
                keyed_capture(builder.number(0)),
                builder.module_builder.operator_mul(keyed_capture(builder.boolean(True)), builder.use("arg")),
            ),
        ),
        builder.return_(keyed_capture(builder.number(0))),
    )
    top.append(
        builder.let(
            "keyed_accumulator_make",
            builder.field(
                builder.call(
                    builder.field(builder.use("closure"), "new"),
                    builder.record(
                        entry("callable", builder.use("callable_type")),
                        entry(
                            "capture",
                            builder.module_builder.record(
                                [
                                    (builder.number(0), builder.use("type_i32")),
                                    (builder.boolean(True), builder.use("type_i32")),
                                ]
                            ),
                        ),
                        entry("body", builder.stage(keyed_accumulator_body)),
                    ),
                ),
                "make",
            ),
        )
    )
    top.append(
        builder.let(
            "double_make",
            builder.field(
                builder.call(
                    builder.field(builder.use("closure"), "of"),
                    builder.record(
                        entry("callable", builder.use("callable_type")), entry("function", builder.use("double"))
                    ),
                ),
                "make",
            ),
        )
    )

    def block_cell(name):
        return target_builder.pointer_at(
            builder,
            convert(
                builder,
                lower_use("pointer_cast"),
                builder.call(lower_use(name), builder.tuple()),
                lower_use("type_pointer_i32"),
            ),
            builder.number(0),
        )

    def call(binding, argument):
        return builder.call(builder.field(builder.use(binding), "call"), argument)

    def method(binding, name):
        return builder.call(builder.field(builder.use(binding), name), builder.tuple())

    def made(name, argument):
        return builder.call(lower_use(name), argument)

    def callback_of(argument):
        return builder.call(builder.lower(builder.field(builder.use("closure"), "callback_of")), argument)

    if error_step is not None:
        accumulator = builder.use("adding")
        return app.finish(
            [
                builder.let(
                    "adding",
                    made(
                        "accumulator_make",
                        builder.record(entry("total", builder.number(10)), entry("step", builder.number(2))),
                    ),
                ),
                builder.let(
                    "callback",
                    callback_of(
                        accumulator
                        if error_step == "callback_binding"
                        else builder.module_builder.as_(accumulator, lower_use("callable_ref"))
                    ),
                ),
            ]
        )

    return app.finish(
        [
            builder.module_builder.set(block_cell("counter_cell"), builder.number(0)),
            builder.module_builder.set(block_cell("block_cell"), builder.number(100)),
            builder.sequence(
                builder.let(
                    "adding",
                    made(
                        "accumulator_make",
                        builder.record(entry("total", builder.number(10)), entry("step", builder.number(2))),
                    ),
                ),
                check(builder.equal(call("adding", builder.number(1)), builder.number(12))),
                check(builder.equal(call("adding", builder.number(3)), builder.number(18))),
                builder.let(
                    "keyed_adding",
                    made(
                        "keyed_accumulator_make",
                        builder.module_builder.record(
                            [(builder.number(0), builder.number(10)), (builder.boolean(True), builder.number(2))]
                        ),
                    ),
                ),
                check(builder.equal(call("keyed_adding", builder.number(1)), builder.number(12))),
                check(builder.equal(call("keyed_adding", builder.number(3)), builder.number(18))),
                builder.let("doubling", made("double_make", builder.tuple())),
                check(builder.equal(call("doubling", builder.number(21)), builder.number(42))),
                builder.let(
                    "block",
                    builder.module_builder.as_(block("block_cell"), lower_use("block_own")),
                ),
                builder.let(
                    "owning",
                    made(
                        "over_make",
                        builder.record(
                            entry("block", builder.call(builder.field(builder.use("block"), "move"), builder.tuple()))
                        ),
                    ),
                ),
                check(builder.equal(call("owning", builder.number(5)), builder.number(105))),
                # two closures of one signature are values of one type: rebinding drops f's closure, pick then owns h's
                builder.let("pick", method("adding", "move")),
                builder.module_builder.set(builder.use("pick"), method("owning", "move")),
                check(builder.equal(call("pick", builder.number(7)), builder.number(107))),
                # the callback owns the closure moved in: its drop (at the block's end) destroys it
                builder.let("callback", callback_of(method("pick", "move"))),
                # nothing destroyed while the closures live
                check(builder.equal(block_cell("counter_cell"), builder.number(0))),
            ),
            check(builder.equal(block_cell("counter_cell"), builder.number(1))),
        ],
    )
