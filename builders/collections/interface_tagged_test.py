"""interface_tagged_test.atz: an llvm app exercising interface_tagged_llvm.atz: a `shape` interface
(`area() -> i32`) over two plain records (`square {side}`, `rectangle {width, height}`) and an owned block
(destructor.atz, a destroy counting into a cell; its method takes a shared borrow), each value's area read through the
interface: a plain record's by value; an owned block's through a borrow of the interface value, which a bound block
moves into (and is destroyed with, after the call), and a bound interface value (a bound block converted: an owned
temporary converts to nothing, destructor.atz) is read in place, destroyed with its scope. The app exits with the number
of failed checks (9).
"""

from .. import target_builder
from ..llvm.app import AppTest, typed_function_dependency


def module(builder):
    app = AppTest(builder)
    app.primitive("void")
    app.pointer_type("type_pointer_void", "type_void")
    app.pointer_type("type_pointer_i32", "type_i32")
    app.let("pointer_cast", builder.field(app.target_use(), "pointer_cast"))
    app.block("count", "type_i32")
    check = app.top_start()
    top = app.top
    lower_use = app.lower_use
    library = builder.use(app.target)
    top.append(builder.let("iface", builder.import_local("iface", "interface_tagged_llvm.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")))

    def function_dependency(name, parameters, parameter_types, result, body):
        return typed_function_dependency(builder, library, name, parameters, parameter_types, result, body)

    def cell():
        return target_builder.pointer_at(
            builder,
            target_builder.convert(
                builder,
                lower_use("pointer_cast"),
                builder.call(lower_use("count"), builder.tuple()),
                lower_use("type_pointer_i32"),
            ),
            builder.number(0),
        )

    def i32(number):
        return builder.module_builder.as_(builder.number(number), lower_use("type_i32"))

    # the owned block: its destroy counts into the cell
    top.append(
        function_dependency(
            "destroy",
            ["pointer"],
            ["type_pointer_void"],
            "type_void",
            builder.sequence(
                builder.module_builder.set(cell(), builder.module_builder.operator_add(cell(), builder.number(1))),
                builder.call(builder.field(lower_use("libc"), "free"), builder.use("pointer")),
            ),
        )
    )
    top.append(
        builder.let(
            "block",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("type_pointer_void")),
                    builder.entry("destroy", builder.stage(builder.call(lower_use("destroy"), builder.use("self")))),
                ),
            ),
        )
    )
    for member in ["type", "ref", "own"]:
        top.append(builder.let("block_" + member, builder.field(builder.use("block"), member)))
    top.append(
        builder.let(
            "square_type",
            builder.call(
                builder.field(library, "record"), builder.record(builder.entry("side", builder.use("type_i32")))
            ),
        )
    )
    top.append(
        builder.let(
            "rectangle_type",
            builder.call(
                builder.field(library, "record"),
                builder.record(
                    builder.entry("width", builder.use("type_i32")), builder.entry("height", builder.use("type_i32"))
                ),
            ),
        )
    )
    top.append(
        function_dependency(
            "square_area",
            ["receiver"],
            ["square_type"],
            "type_i32",
            builder.sequence(
                builder.return_(
                    builder.module_builder.operator_mul(
                        builder.field(builder.use("receiver"), "side"), builder.field(builder.use("receiver"), "side")
                    )
                )
            ),
        )
    )
    top.append(
        function_dependency(
            "rectangle_area",
            ["receiver"],
            ["rectangle_type"],
            "type_i32",
            builder.sequence(
                builder.return_(
                    builder.module_builder.operator_mul(
                        builder.field(builder.use("receiver"), "width"),
                        builder.field(builder.use("receiver"), "height"),
                    )
                )
            ),
        )
    )
    # the block's method takes a shared borrow of it (an owned self never moves out of the interface value)
    top.append(
        function_dependency(
            "block_area", ["receiver"], ["block_ref"], "type_i32", builder.sequence(builder.return_(i32(7)))
        )
    )

    def implementation(self_type, area_function):
        return builder.record(
            builder.entry("self", builder.use(self_type)),
            builder.entry("methods", builder.record(builder.entry("area", builder.use(area_function)))),
        )

    top.append(
        builder.let(
            "shape",
            builder.call(
                builder.field(builder.use("iface"), "declare"),
                builder.record(
                    builder.entry("methods", builder.record(builder.entry("area", builder.use("type_i32")))),
                    builder.entry(
                        "implementations",
                        builder.record(
                            builder.entry("square", implementation("square_type", "square_area")),
                            builder.entry("rectangle", implementation("rectangle_type", "rectangle_area")),
                            builder.entry("block", implementation("block_type", "block_area")),
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("shape_type", builder.field(builder.use("shape"), "type")))
    top.append(
        builder.let(
            "area", builder.call_method(builder.field(builder.use("shape"), "methods"), "get", builder.string("area"))
        )
    )

    def area(receiver):
        return builder.call(lower_use("area"), builder.tuple(receiver))

    def block():
        return builder.module_builder.as_(
            builder.call(builder.field(lower_use("libc"), "malloc"), builder.number(16)), lower_use("block_own")
        )

    return app.finish(
        [
            builder.sequence(
                check(
                    builder.equal(
                        area(
                            builder.module_builder.as_(
                                builder.record(builder.entry("side", i32(3))), lower_use("square_type")
                            )
                        ),
                        builder.number(9),
                    )
                ),
                check(
                    builder.equal(
                        area(
                            builder.module_builder.as_(
                                builder.record(builder.entry("width", i32(2)), builder.entry("height", i32(5))),
                                lower_use("rectangle_type"),
                            )
                        ),
                        builder.number(10),
                    )
                ),
                builder.module_builder.set(cell(), builder.number(0)),
                # a bound block moves into the call's interface value and is destroyed after the call
                builder.sequence(
                    builder.let("bound_block", block()),
                    check(builder.equal(area(builder.use("bound_block")), builder.number(7))),
                    check(builder.equal(cell(), builder.number(1))),
                ),
                check(builder.equal(cell(), builder.number(1))),
                # a bound interface value (a bound block moved into it): read in place through a borrow, destroyed
                # with its scope
                builder.sequence(
                    builder.let("moved_block", block()),
                    builder.let(
                        "shape_value", builder.module_builder.as_(builder.use("moved_block"), lower_use("shape_type"))
                    ),
                    check(builder.equal(area(builder.use("shape_value")), builder.number(7))),
                    check(builder.equal(area(builder.use("shape_value")), builder.number(7))),
                    check(builder.equal(cell(), builder.number(1))),
                ),
                check(builder.equal(cell(), builder.number(2))),
            )
        ]
    )
