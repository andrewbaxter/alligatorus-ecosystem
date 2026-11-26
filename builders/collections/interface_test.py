"""interface_test.atz: an llvm app exercising interface_llvm.atz: a `counter` interface (`increment(number)`, `get()`)
implemented by two owned types over a cell (one adds, one multiplies, with destroys counting 1 and 10 into a cell), both
used through owned interface values whose drops run the right destroys, and by a plain pointer type (`plain`: the
interface value owns nothing, its drop destroys nothing); each exits with its number of failed checks.
"""

from .. import target_builder

from ..source_builder import entry
from ..memory import destructor
from ..target_builder import library_function_dependency, convert
from . import interface
from ..llvm.app import AppTest

CELLS = ["counter_cell", "adder_cell", "multiplier_cell"]


def module(builder):
    app = AppTest(builder)
    library = app.target_use()
    app.primitive("void")
    app.pointer_type("type_pointer_void", "type_void")
    app.pointer_type("type_pointer_i32", "type_i32")
    app.let("pointer_cast", builder.field(library, "pointer_cast"))
    app.function_type("unary_function_type", ["type_pointer_void"], "type_void")
    app.function_type("binary_function_type", ["type_pointer_void", "type_i32"], "type_void")
    app.function_type("getter_function_type", ["type_pointer_void"], "type_i32")
    for name in CELLS:
        app.block(name, "type_i32")
    check = app.top_start()
    top = app.top
    lower_use = app.lower_use

    # The dependencies' bodies lower the top's values.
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
        "adder_destroy",
        ["context"],
        "unary_function_type",
        [builder.module_builder.set(counter, builder.module_builder.operator_add(counter, builder.number(1)))],
    )
    dependency(
        "multiplier_destroy",
        ["context"],
        "unary_function_type",
        [builder.module_builder.set(counter, builder.module_builder.operator_add(counter, builder.number(10)))],
    )
    dependency(
        "adder_increment",
        ["context", "number"],
        "binary_function_type",
        [
            builder.module_builder.set(
                cell(builder.use("context")),
                builder.module_builder.operator_add(cell(builder.use("context")), builder.use("number")),
            )
        ],
    )
    dependency(
        "multiplier_increment",
        ["context", "number"],
        "binary_function_type",
        [
            builder.module_builder.set(
                cell(builder.use("context")),
                builder.module_builder.operator_mul(cell(builder.use("context")), builder.use("number")),
            )
        ],
    )
    dependency("cell_get", ["context"], "getter_function_type", [builder.return_(cell(builder.use("context")))])

    # The owned types and the interface, declared in the top too (a const function's result is a value of the
    # context it ran in, one stage in, so each composition step is a stage of its own).
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    top.append(builder.let("iface", builder.import_local("iface", interface.FILE)))
    for name, destroy in [("adder", "adder_destroy"), ("multiplier", "multiplier_destroy")]:
        top.append(
            builder.let(
                name + "_destructor",
                builder.call(
                    builder.field(builder.use("destructor"), "type"),
                    builder.record(
                        entry("under", builder.use("type_pointer_void")),
                        entry(
                            "destroy",
                            builder.stage(builder.call(builder.lower(builder.use(destroy)), builder.use("self"))),
                        ),
                    ),
                ),
            )
        )
        top.append(builder.let(name + "_type", builder.field(builder.use(name + "_destructor"), "type")))
        top.append(builder.let(name + "_own", builder.field(builder.use(name + "_destructor"), "own")))
    top.append(
        builder.let(
            "counter",
            builder.call(
                builder.field(builder.use("iface"), "declare"),
                builder.record(
                    entry(
                        "methods",
                        # `get` is keyed by the integer 0: a method's key is any constkey
                        builder.module_builder.record(
                            [
                                (
                                    builder.string("increment"),
                                    builder.record(
                                        entry("arg", builder.use("type_i32")),
                                        entry("ret", builder.use("type_void")),
                                        entry("self", builder.string("mut")),
                                    ),
                                ),
                                (
                                    builder.number(0),
                                    builder.record(
                                        entry("arg", builder.use("type_void")),
                                        entry("ret", builder.use("type_i32")),
                                        entry("self", builder.string("shared")),
                                    ),
                                ),
                            ]
                        ),
                    )
                ),
            ),
        )
    )
    top.append(builder.let("counter_type", builder.field(builder.use("counter"), "type")))

    # The implementations, one stage in: over the declaration's constants; `plain` over the plain pointer type.
    for name, self_type, increment in [
        ("adder", "adder_type", "adder_increment"),
        ("multiplier", "multiplier_type", "multiplier_increment"),
        ("plain", "type_pointer_void", "adder_increment"),
    ]:
        top.append(
            builder.let(
                name + "_upcast",
                builder.field(
                    builder.call(
                        builder.field(builder.use("iface"), "implement"),
                        builder.record(
                            entry("iface", builder.use("counter_type")),
                            entry("self", builder.use(self_type)),
                            entry(
                                "methods",
                                builder.module_builder.record(
                                    [
                                        (builder.string("increment"), builder.use(increment)),
                                        (builder.number(0), builder.use("cell_get")),
                                    ]
                                ),
                            ),
                        ),
                    ),
                    "upcast",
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

    def method(binding, key, *arguments):
        """The method `key` (a name, or a key expression) of `binding` called over `arguments`."""
        member = (
            builder.field(builder.use(binding), key)
            if isinstance(key, str)
            else builder.module_builder.field(builder.use(binding), key)
        )
        return builder.call(member, arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    return app.finish(
        [
            builder.module_builder.set(block_cell("counter_cell"), builder.number(0)),
            builder.module_builder.set(block_cell("adder_cell"), builder.number(0)),
            builder.module_builder.set(block_cell("multiplier_cell"), builder.number(1)),
            builder.sequence(
                builder.let(
                    "adder",
                    builder.module_builder.as_(block("adder_cell"), lower_use("adder_own")),
                ),
                builder.let(
                    "multiplier",
                    builder.module_builder.as_(block("multiplier_cell"), lower_use("multiplier_own")),
                ),
                builder.let("added", builder.call(lower_use("adder_upcast"), builder.use("adder"))),
                builder.let("multiplied", builder.call(lower_use("multiplier_upcast"), builder.use("multiplier"))),
                method("added", "increment", builder.number(5)),
                method("multiplied", "increment", builder.number(5)),
                method("multiplied", "increment", builder.number(3)),
                check(builder.equal(method("added", builder.number(0), builder.tuple()), builder.number(5))),
                check(builder.equal(method("multiplied", builder.number(0), builder.tuple()), builder.number(15))),
                # nothing destroyed while x and y live
                check(builder.equal(block_cell("counter_cell"), builder.number(0))),
            ),
            check(builder.equal(block_cell("counter_cell"), builder.number(11))),
            builder.sequence(
                builder.let(
                    "unowned",
                    builder.call(lower_use("plain_upcast"), block("adder_cell")),
                ),
                method("unowned", "increment", builder.number(2)),
                check(builder.equal(method("unowned", builder.number(0), builder.tuple()), builder.number(7))),
            ),
            check(builder.equal(block_cell("counter_cell"), builder.number(11))),
        ],
    )
