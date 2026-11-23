"""llvm-data-test.atz: an app checking the llvm target's data globals (`const_def`, `global_def`, `const_list`,
`global_list`) with every initializer form: an integer and a float scalar read and written in memory, byte, unsigned
byte, integer, float and pointer lists, a struct mixing an integer and a pointer, an array zeroed, a null pointer;
a constant's declaration is a pointer to its data, a global's the data in memory. The exit status is the number of
failed checks."""

from .. import target_mb as tm

from ..root_mode import APP, root_mode_finish
from .app import fails_check, llvm_setup


def module(builder):
    top = []
    llvm_setup(builder, top)

    def llvm(name):
        return builder.field(builder.use("llvm"), name)

    def initializer(form, *args):
        return builder.call(llvm("init_" + form), args[0] if args else builder.tuple())

    def data(factory, name, type_, initializer_value):
        key = "values" if factory.endswith("_list") else "init"
        slot = "elem" if factory.endswith("_list") else "ty"
        top.append(
            builder.let(
                name,
                builder.call(
                    llvm(factory),
                    builder.record(
                        builder.entry("mod", builder.use("ll")),
                        builder.entry("name", builder.string(name)),
                        builder.entry(slot, type_),
                        builder.entry(key, initializer_value),
                    ),
                ),
            )
        )

    for name, base in [("t_i8", "i8"), ("t_u8", "u8"), ("t_f64", "f64")]:
        top.append(builder.let(name, llvm(base)))
    for name, to in [
        ("p_i8", "t_i8"),
        ("p_u8", "t_u8"),
        ("p_i32", "t_i32"),
        ("p_f64", "t_f64"),
    ]:
        top.append(builder.let(name, builder.call(llvm("ptr"), builder.use(to))))
    top.append(builder.let("p_p_i32", builder.call(llvm("ptr"), builder.use("p_i32"))))
    top.append(
        builder.let(
            "arr3_t",
            builder.call(
                llvm("array"),
                builder.record(builder.entry("elem", builder.use("t_i32")), builder.entry("count", builder.number(3))),
            ),
        )
    )
    top.append(
        builder.let(
            "pt_t",
            builder.call(
                llvm("struct"),
                builder.record(
                    builder.entry("name", builder.string("pt")),
                    builder.entry(
                        "fields",
                        builder.tuple(
                            builder.call(
                                llvm("field"),
                                builder.record(
                                    builder.entry("key", builder.string("x")), builder.entry("ty", builder.use("t_i32"))
                                ),
                            ),
                            builder.call(
                                llvm("field"),
                                builder.record(
                                    builder.entry("key", builder.string("p")), builder.entry("ty", builder.use("p_i32"))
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
            "main_fn_t",
            builder.call(
                llvm("fn"),
                builder.record(builder.entry("params", builder.tuple()), builder.entry("ret", builder.use("t_i32"))),
            ),
        )
    )
    top.append(
        builder.let(
            "null_i32",
            builder.call(
                llvm("ref_fn"),
                builder.record(builder.entry("ref", builder.string("null")), builder.entry("ty", builder.use("p_i32"))),
            ),
        )
    )
    data("global_def", "g_i", builder.use("t_i32"), initializer("int", builder.number(7)))
    data("global_def", "g_f", builder.use("t_f64"), initializer("float", builder.number(2.5)))
    data("const_list", "c_b", builder.use("t_i8"), initializer("bytes", builder.string("ab")))
    data(
        "const_list",
        "c_ub",
        builder.use("t_u8"),
        initializer("ubytes", builder.list_new(builder.module_builder.builtin("types", "ubyte"), builder.number(200))),
    )
    data(
        "global_list",
        "g_ints",
        builder.use("t_i32"),
        initializer(
            "ints",
            builder.list_new(
                builder.module_builder.types_long(), builder.number(3), builder.number(4), builder.number(5)
            ),
        ),
    )
    data(
        "const_list",
        "c_fl",
        builder.use("t_f64"),
        initializer("floats", builder.list_new(builder.types_double(), builder.number(1.5), builder.number(2.5))),
    )
    data(
        "const_list",
        "c_ptrs",
        builder.use("p_i32"),
        initializer("ptrs", builder.list_new(builder.module_builder.eval_value(), builder.use("g_i"))),
    )
    data(
        "const_def",
        "c_pt",
        builder.use("pt_t"),
        initializer(
            "agg",
            builder.list_new(
                llvm("init_t"), initializer("int", builder.number(9)), initializer("ptr", builder.use("g_i"))
            ),
        ),
    )
    data("const_def", "c_z", builder.use("arr3_t"), initializer("zero"))
    data("const_def", "c_n", builder.use("p_i32"), initializer("null"))

    def lower_use(name):
        return builder.lower(builder.use(name))

    def at(value, to, index):
        """Element `i` of the data `value` points to, as `to` (a pointer type binding)."""
        return tm.pointer_at(
            builder,
            builder.call(
                lower_use("ptr_cast"), builder.record(builder.entry("value", value), builder.entry("to", lower_use(to)))
            ),
            builder.number(index),
        )

    def i32(value):
        return builder.module_builder.as_(builder.number(value), lower_use("t_i32"))

    top.append(builder.let("ptr_cast", llvm("ptr_cast")))
    check = fails_check(builder)
    body = builder.sequence(
        builder.let("fails", i32(0)),
        check(builder.equal(lower_use("g_i"), builder.number(7))),
        builder.module_builder.set(lower_use("g_i"), i32(8)),
        check(builder.equal(lower_use("g_i"), builder.number(8))),
        check(builder.equal(lower_use("g_f"), builder.number(2.5))),
        check(builder.equal(at(lower_use("c_b"), "p_i8", 1), builder.number(98))),
        check(builder.equal(at(lower_use("c_ub"), "p_u8", 0), builder.number(200))),
        check(builder.equal(at(lower_use("g_ints"), "p_i32", 2), builder.number(5))),
        check(builder.equal(at(lower_use("c_fl"), "p_f64", 1), builder.number(2.5))),
        check(
            builder.equal(
                tm.pointer_at(builder, at(lower_use("c_ptrs"), "p_p_i32", 0), builder.number(0)), builder.number(8)
            )
        ),
        check(builder.equal(at(lower_use("c_pt"), "p_i32", 0), builder.number(9))),
        check(
            builder.equal(
                tm.pointer_at(builder, at(lower_use("c_pt"), "p_p_i32", 1), builder.number(0)), builder.number(8)
            )
        ),
        check(builder.equal(at(lower_use("c_z"), "p_i32", 2), builder.number(0))),
        check(builder.equal(at(lower_use("c_n"), "p_p_i32", 0), lower_use("null_i32"))),
        builder.return_(builder.use("fails")),
    )
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    builder.entry("mod", builder.use("ll")),
                    builder.entry("params", builder.tuple()),
                    builder.entry("ty", builder.use("main_fn_t")),
                    builder.entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top
