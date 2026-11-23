"""iface-tagged-test.atz: an llvm app exercising iface-tagged-llvm.atz: a `shape` interface
(`area() -> i32`) over two plain records (`sq {side}`, `rt {w, h}`) and an owned block (destructor.atz, a destroy
counting into a cell; its method takes a shared borrow), each value's area read through the interface: a plain
record's by value; an owned block's through a borrow of the interface value, which a bound block moves into (and is
destroyed with, after the call), and a bound interface value (a bound block converted: an owned temporary converts
to nothing, destructor.atz) is read in place, destroyed with its scope. The app exits with the number of failed
checks (9).
"""

from .. import target_mb as tm
from ..llvm.app import AppTest, typed_func_dep


def module(builder):
    app = AppTest(builder)
    app.prim("void")
    app.ptr("t_pv", "t_void")
    app.ptr("t_pi32", "t_i32")
    app.let("ptr_cast", builder.field(app.lib_v(), "ptr_cast"))
    app.block("count", "t_i32")
    check = app.lower()
    top = app.top
    lower_use = app.lo
    library = builder.use(app.lib)
    top.append(builder.let("iface", builder.import_local("iface", "iface-tagged-llvm.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))

    def function_dependency(name, parameters, parameter_types, result, body):
        return typed_func_dep(builder, library, name, parameters, parameter_types, result, body)

    def cell():
        return tm.pointer_at(
            builder,
            tm.convert(
                builder, lower_use("ptr_cast"), builder.call(lower_use("count"), builder.tuple()), lower_use("t_pi32")
            ),
            builder.number(0),
        )

    def i32(number):
        return builder.module_builder.as_(builder.number(number), lower_use("t_i32"))

    # the owned block: its destroy counts into the cell
    top.append(
        function_dependency(
            "destroy",
            ["p"],
            ["t_pv"],
            "t_void",
            builder.sequence(
                builder.module_builder.set(cell(), builder.module_builder.operator_add(cell(), builder.number(1))),
                builder.call(builder.field(lower_use("c"), "free"), builder.use("p")),
            ),
        )
    )
    top.append(
        builder.let(
            "blk",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("t_pv")),
                    builder.entry("destroy", builder.stage(builder.call(lower_use("destroy"), builder.use("self")))),
                ),
            ),
        )
    )
    for member in ["type", "ref", "own"]:
        top.append(builder.let("blk_" + member, builder.field(builder.use("blk"), member)))
    top.append(
        builder.let(
            "sq_t",
            builder.call(builder.field(library, "record"), builder.record(builder.entry("side", builder.use("t_i32")))),
        )
    )
    top.append(
        builder.let(
            "rt_t",
            builder.call(
                builder.field(library, "record"),
                builder.record(builder.entry("w", builder.use("t_i32")), builder.entry("h", builder.use("t_i32"))),
            ),
        )
    )
    top.append(
        function_dependency(
            "sq_area",
            ["q"],
            ["sq_t"],
            "t_i32",
            builder.sequence(
                builder.return_(
                    builder.module_builder.operator_mul(
                        builder.field(builder.use("q"), "side"), builder.field(builder.use("q"), "side")
                    )
                )
            ),
        )
    )
    top.append(
        function_dependency(
            "rt_area",
            ["q"],
            ["rt_t"],
            "t_i32",
            builder.sequence(
                builder.return_(
                    builder.module_builder.operator_mul(
                        builder.field(builder.use("q"), "w"), builder.field(builder.use("q"), "h")
                    )
                )
            ),
        )
    )
    # the block's method takes a shared borrow of it (an owned self never moves out of the interface value)
    top.append(function_dependency("blk_area", ["q"], ["blk_ref"], "t_i32", builder.sequence(builder.return_(i32(7)))))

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
                    builder.entry("methods", builder.record(builder.entry("area", builder.use("t_i32")))),
                    builder.entry(
                        "impls",
                        builder.record(
                            builder.entry("sq", implementation("sq_t", "sq_area")),
                            builder.entry("rt", implementation("rt_t", "rt_area")),
                            builder.entry("blk", implementation("blk_type", "blk_area")),
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("shape_t", builder.field(builder.use("shape"), "type")))
    top.append(
        builder.let(
            "area", builder.call_method(builder.field(builder.use("shape"), "methods"), "get", builder.string("area"))
        )
    )

    def area(receiver):
        return builder.call(lower_use("area"), builder.tuple(receiver))

    def block():
        return builder.module_builder.as_(
            builder.call(builder.field(lower_use("c"), "malloc"), builder.number(16)), lower_use("blk_own")
        )

    return app.finish(
        [
            builder.sequence(
                check(
                    builder.equal(
                        area(
                            builder.module_builder.as_(builder.record(builder.entry("side", i32(3))), lower_use("sq_t"))
                        ),
                        builder.number(9),
                    )
                ),
                check(
                    builder.equal(
                        area(
                            builder.module_builder.as_(
                                builder.record(builder.entry("w", i32(2)), builder.entry("h", i32(5))),
                                lower_use("rt_t"),
                            )
                        ),
                        builder.number(10),
                    )
                ),
                builder.module_builder.set(cell(), builder.number(0)),
                # a bound block moves into the call's interface value and is destroyed after the call
                builder.sequence(
                    builder.let("b", block()),
                    check(builder.equal(area(builder.use("b")), builder.number(7))),
                    check(builder.equal(cell(), builder.number(1))),
                ),
                check(builder.equal(cell(), builder.number(1))),
                # a bound interface value (a bound block moved into it): read in place through a borrow, destroyed
                # with its scope
                builder.sequence(
                    builder.let("b2", block()),
                    builder.let("s", builder.module_builder.as_(builder.use("b2"), lower_use("shape_t"))),
                    check(builder.equal(area(builder.use("s")), builder.number(7))),
                    check(builder.equal(area(builder.use("s")), builder.number(7))),
                    check(builder.equal(cell(), builder.number(1))),
                ),
                check(builder.equal(cell(), builder.number(2))),
            )
        ]
    )
