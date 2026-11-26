"""llvm_data_test.atz: an app checking the llvm target's data globals (`constant_definition`,
`global_variable_definition`, `const_list`, `global_list`) with every initializer form: an integer and a float scalar
read and written in memory, byte, unsigned byte, integer, float and pointer lists, a struct mixing an integer and a
pointer, an array zeroed, a null pointer; a constant's declaration is a pointer to its data, a global's the data in
memory. The exit status is the number of failed checks."""

from .. import target_builder

from ..root_mode import APP, root_mode_finish
from .app import fails_check, llvm_setup


def module(builder):
    top = []
    llvm_setup(builder, top)

    def llvm(name):
        return builder.field(builder.use("llvm"), name)

    def initializer(form, *args):
        return builder.call(llvm("initializer_" + form), args[0] if args else builder.tuple())

    def data(factory, name, type_, initializer_value):
        key = "values" if factory.endswith("_list") else "init"
        slot = "element" if factory.endswith("_list") else "type"
        top.append(
            builder.let(
                name,
                builder.call(
                    llvm(factory),
                    builder.record(
                        builder.entry("module", builder.use("llvm_module")),
                        builder.entry("name", builder.string(name)),
                        builder.entry(slot, type_),
                        builder.entry(key, initializer_value),
                    ),
                ),
            )
        )

    for name, base in [("type_i8", "i8"), ("type_u8", "u8"), ("type_f64", "f64")]:
        top.append(builder.let(name, llvm(base)))
    for name, to in [
        ("pointer_i8", "type_i8"),
        ("pointer_u8", "type_u8"),
        ("pointer_i32", "type_i32"),
        ("pointer_f64", "type_f64"),
    ]:
        top.append(builder.let(name, builder.call(llvm("pointer"), builder.use(to))))
    top.append(builder.let("pointer_pointer_i32", builder.call(llvm("pointer"), builder.use("pointer_i32"))))
    top.append(
        builder.let(
            "array_3_type",
            builder.call(
                llvm("array"),
                builder.record(
                    builder.entry("element", builder.use("type_i32")), builder.entry("count", builder.number(3))
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "point_type",
            builder.call(
                llvm("struct"),
                builder.record(
                    builder.entry("name", builder.string("point")),
                    builder.entry(
                        "fields",
                        builder.tuple(
                            builder.call(
                                llvm("field"),
                                builder.record(
                                    builder.entry("key", builder.string("number")),
                                    builder.entry("type", builder.use("type_i32")),
                                ),
                            ),
                            builder.call(
                                llvm("field"),
                                builder.record(
                                    builder.entry("key", builder.string("pointer")),
                                    builder.entry("type", builder.use("pointer_i32")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "main_function_type",
            builder.call(
                llvm("function"),
                builder.record(
                    builder.entry("parameters", builder.tuple()), builder.entry("return_type", builder.use("type_i32"))
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "null_i32",
            builder.call(
                llvm("reference_function"),
                builder.record(
                    builder.entry("ref", builder.string("null")), builder.entry("type", builder.use("pointer_i32"))
                ),
            ),
        )
    )
    data(
        "global_variable_definition",
        "global_integer",
        builder.use("type_i32"),
        initializer("integer", builder.number(7)),
    )
    data(
        "global_variable_definition", "global_float", builder.use("type_f64"), initializer("float", builder.number(2.5))
    )
    data("const_list", "constant_bytes", builder.use("type_i8"), initializer("bytes", builder.string("ab")))
    data(
        "const_list",
        "constant_unsigned_bytes",
        builder.use("type_u8"),
        initializer(
            "unsigned_bytes", builder.list_new(builder.module_builder.builtin("types", "ubyte"), builder.number(200))
        ),
    )
    data(
        "global_list",
        "global_integers",
        builder.use("type_i32"),
        initializer(
            "integers",
            builder.list_new(
                builder.module_builder.types_long(), builder.number(3), builder.number(4), builder.number(5)
            ),
        ),
    )
    data(
        "const_list",
        "constant_floats",
        builder.use("type_f64"),
        initializer("floats", builder.list_new(builder.types_double(), builder.number(1.5), builder.number(2.5))),
    )
    data(
        "const_list",
        "constant_pointers",
        builder.use("pointer_i32"),
        initializer("pointers", builder.list_new(builder.module_builder.eval_value(), builder.use("global_integer"))),
    )
    data(
        "constant_definition",
        "constant_point",
        builder.use("point_type"),
        initializer(
            "aggregate",
            builder.list_new(
                llvm("initializer_type"),
                initializer("integer", builder.number(9)),
                initializer("pointer", builder.use("global_integer")),
            ),
        ),
    )
    data("constant_definition", "constant_zero", builder.use("array_3_type"), initializer("zero"))
    data("constant_definition", "constant_null", builder.use("pointer_i32"), initializer("null"))

    def lower_use(name):
        return builder.lower(builder.use(name))

    def at(value, to, index):
        """Element `i` of the data `value` points to, as `to` (a pointer type binding)."""
        return target_builder.pointer_at(
            builder,
            builder.call(
                lower_use("pointer_cast"),
                builder.record(builder.entry("value", value), builder.entry("to", lower_use(to))),
            ),
            builder.number(index),
        )

    def i32(value):
        return builder.module_builder.as_(builder.number(value), lower_use("type_i32"))

    top.append(builder.let("pointer_cast", llvm("pointer_cast")))
    check = fails_check(builder)
    body = builder.sequence(
        builder.let("fails", i32(0)),
        check(builder.equal(lower_use("global_integer"), builder.number(7))),
        builder.module_builder.set(lower_use("global_integer"), i32(8)),
        check(builder.equal(lower_use("global_integer"), builder.number(8))),
        check(builder.equal(lower_use("global_float"), builder.number(2.5))),
        check(builder.equal(at(lower_use("constant_bytes"), "pointer_i8", 1), builder.number(98))),
        check(builder.equal(at(lower_use("constant_unsigned_bytes"), "pointer_u8", 0), builder.number(200))),
        check(builder.equal(at(lower_use("global_integers"), "pointer_i32", 2), builder.number(5))),
        check(builder.equal(at(lower_use("constant_floats"), "pointer_f64", 1), builder.number(2.5))),
        check(
            builder.equal(
                target_builder.pointer_at(
                    builder, at(lower_use("constant_pointers"), "pointer_pointer_i32", 0), builder.number(0)
                ),
                builder.number(8),
            )
        ),
        check(builder.equal(at(lower_use("constant_point"), "pointer_i32", 0), builder.number(9))),
        check(
            builder.equal(
                target_builder.pointer_at(
                    builder, at(lower_use("constant_point"), "pointer_pointer_i32", 1), builder.number(0)
                ),
                builder.number(8),
            )
        ),
        check(builder.equal(at(lower_use("constant_zero"), "pointer_i32", 2), builder.number(0))),
        check(builder.equal(at(lower_use("constant_null"), "pointer_pointer_i32", 0), lower_use("null_i32"))),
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
