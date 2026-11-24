"""llvm-record-test.atz: an app checking the llvm target's composites: a record literal whose fields are llvm values
is an `llvm.record` value (a named aggregate: bound, projected by name, passed and returned whole), a literal mixing
llvm values and constants holds the constants in its type, a constant record casts to a record type, and a tuple
literal of llvm values is an `llvm.tuple` value without a cast; the exit status is the number of failed checks.
"""

from ..root_mode import APP, root_mode_finish
from ..target_builder import library_function_implementation
from .app import fails_check, llvm_setup


def module(builder):
    top = []
    llvm_setup(builder, top)
    top.append(
        builder.let(
            "point_type",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(
                    builder.entry("first", builder.use("type_i32")), builder.entry("second", builder.use("type_i32"))
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "pair_type",
            builder.call(
                builder.field(builder.use("llvm"), "tuple"),
                builder.tuple(builder.use("type_i32"), builder.use("type_i32")),
            ),
        )
    )
    for name, parameter_types, result_type in [
        ("make_point_function_type", ["type_i32"], "point_type"),
        ("sum_function_type", ["point_type"], "type_i32"),
        ("difference_function_type", ["pair_type"], "type_i32"),
        ("main_function_type", [], "type_i32"),
    ]:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "function"),
                    builder.record(
                        builder.entry("parameters", builder.tuple(*[builder.use(pn) for pn in parameter_types])),
                        builder.entry("return_type", builder.use(result_type)),
                    ),
                ),
            )
        )
    for name, parameter, function_type in [
        ("make_point", "number", "make_point_function_type"),
        ("sum", "point", "sum_function_type"),
        ("difference", "pair", "difference_function_type"),
    ]:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "function_declare"),
                    builder.record(
                        builder.entry("name", builder.string(name)),
                        builder.entry("parameters", builder.tuple(builder.string(parameter))),
                        builder.entry("type", builder.use(function_type)),
                    ),
                ),
            )
        )

    def lower_use(name):
        return builder.lower(builder.use(name))

    def implement_record(name, body):
        library_function_implementation(builder, top, builder.use("llvm"), name, body)

    def field_of(base, name):
        return builder.module_builder.field(base, builder.string(name))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), lower_use("type_i32"))

    number = builder.use("number")
    # make_point(number) = {first: number, second: number + 2} (the literal names second first: the record's layout is
    # by name); sum(point) = point.first + point.second;
    # difference(pair) = pair.1 - pair.0.
    implement_record(
        "make_point",
        builder.module_builder.as_(
            builder.record(
                builder.entry("second", builder.module_builder.operator_add(number, builder.number(2))),
                builder.entry("first", number),
            ),
            lower_use("point_type"),
        ),
    )
    implement_record(
        "sum",
        builder.module_builder.operator_add(
            field_of(builder.use("point"), "first"), field_of(builder.use("point"), "second")
        ),
    )
    implement_record(
        "difference",
        builder.module_builder.operator_sub(
            builder.module_builder.field(builder.use("pair"), builder.number(1)),
            builder.module_builder.field(builder.use("pair"), builder.number(0)),
        ),
    )

    check = fails_check(builder)

    def make_point(value):
        return builder.call(lower_use("make_point"), i32(value))

    body = builder.sequence(
        builder.let("fails", i32(0)),
        builder.let("made", make_point(5)),
        check(builder.equal(field_of(builder.use("made"), "first"), builder.number(5))),
        check(builder.equal(field_of(builder.use("made"), "second"), builder.number(7))),
        check(builder.equal(builder.call(lower_use("sum"), make_point(10)), builder.number(22))),
        builder.let("base", i32(3)),
        builder.let(
            "scaled",
            builder.record(
                builder.entry("first", builder.use("base")),
                builder.entry("second", builder.module_builder.operator_mul(builder.use("base"), builder.number(4))),
            ),
        ),
        check(builder.equal(field_of(builder.use("scaled"), "second"), builder.number(12))),
        check(builder.equal(builder.call(lower_use("sum"), builder.use("scaled")), builder.number(15))),
        builder.let(
            "mixed",
            builder.record(builder.entry("first", builder.use("base")), builder.entry("second", builder.number(100))),
        ),
        check(builder.equal(field_of(builder.use("mixed"), "second"), builder.number(100))),
        check(builder.equal(builder.call(lower_use("sum"), builder.use("mixed")), builder.number(103))),
        check(
            builder.equal(
                builder.call(
                    lower_use("sum"),
                    builder.module_builder.as_(
                        builder.record(
                            builder.entry("first", builder.number(1)), builder.entry("second", builder.number(2))
                        ),
                        lower_use("point_type"),
                    ),
                ),
                builder.number(3),
            )
        ),
        builder.let(
            "tuple_value",
            builder.tuple(
                builder.use("base"), builder.module_builder.operator_add(builder.use("base"), builder.number(2))
            ),
        ),
        check(
            builder.equal(
                builder.module_builder.field(builder.use("tuple_value"), builder.number(1)), builder.number(5)
            )
        ),
        check(builder.equal(builder.call(lower_use("difference"), builder.use("tuple_value")), builder.number(2))),
        # A bound record and a bound tuple reassigned whole (the new value lands component by component), and a
        # bound record's field reassigned through the projection.
        builder.module_builder.set(builder.use("made"), make_point(20)),
        check(builder.equal(field_of(builder.use("made"), "second"), builder.number(22))),
        builder.module_builder.set(
            builder.use("tuple_value"),
            builder.tuple(
                builder.use("base"), builder.module_builder.operator_mul(builder.use("base"), builder.number(5))
            ),
        ),
        check(builder.equal(builder.call(lower_use("difference"), builder.use("tuple_value")), builder.number(12))),
        builder.module_builder.set(field_of(builder.use("made"), "first"), i32(1)),
        check(builder.equal(builder.call(lower_use("sum"), builder.use("made")), builder.number(23))),
        builder.return_(builder.use("fails")),
    )
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    builder.entry("module", builder.use("llvm_module")),
                    builder.entry("parameters", builder.tuple()),
                    builder.entry("type", builder.use("main_function_type")),
                    builder.entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
