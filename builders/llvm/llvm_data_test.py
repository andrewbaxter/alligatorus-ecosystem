"""llvm-data-test.atz: an app checking the llvm target's data globals (`const_def`, `global_def`, `const_list`,
`global_list`) with every initializer form: an integer and a float scalar read and written in memory, byte, unsigned
byte, integer, float and pointer lists, a struct mixing an integer and a pointer, an array zeroed, a null pointer;
a constant's declaration is a pointer to its data, a global's the data in memory. The exit status is the number of
failed checks."""

from ..root_mode import APP, root_mode_finish
from ..apps import fails_check, llvm_setup


def module(e):
    top = []
    llvm_setup(e, top)

    def llvm(name):
        return e.fld(e.v("llvm"), name)

    def init(form, *args):
        return e.call(llvm("init_" + form), args[0] if args else e.tup())

    def data(factory, name, ty, init_):
        key = "values" if factory.endswith("_list") else "init"
        slot = "elem" if factory.endswith("_list") else "ty"
        top.append(
            e.let(
                name,
                e.call(
                    llvm(factory),
                    e.rec(
                        e.p("mod", e.v("ll")),
                        e.p("name", e.s(name)),
                        e.p(slot, ty),
                        e.p(key, init_),
                    ),
                ),
            )
        )

    for name, base in [("t_i8", "i8"), ("t_u8", "u8"), ("t_f64", "f64")]:
        top.append(e.let(name, llvm(base)))
    for name, to in [
        ("p_i8", "t_i8"),
        ("p_u8", "t_u8"),
        ("p_i32", "t_i32"),
        ("p_f64", "t_f64"),
    ]:
        top.append(e.let(name, e.call(llvm("ptr"), e.v(to))))
    top.append(e.let("p_p_i32", e.call(llvm("ptr"), e.v("p_i32"))))
    top.append(
        e.let(
            "arr3_t",
            e.call(
                llvm("array"), e.rec(e.p("elem", e.v("t_i32")), e.p("count", e.n(3)))
            ),
        )
    )
    top.append(
        e.let(
            "pt_t",
            e.call(
                llvm("struct"),
                e.rec(
                    e.p("name", e.s("pt")),
                    e.p(
                        "fields",
                        e.tup(
                            e.call(
                                llvm("field"),
                                e.rec(e.p("name", e.s("x")), e.p("ty", e.v("t_i32"))),
                            ),
                            e.call(
                                llvm("field"),
                                e.rec(e.p("name", e.s("p")), e.p("ty", e.v("p_i32"))),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(
        e.let(
            "main_fn_t",
            e.call(llvm("fn"), e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32")))),
        )
    )
    top.append(
        e.let(
            "null_i32",
            e.call(
                llvm("ref_fn"), e.rec(e.p("ref", e.s("null")), e.p("ty", e.v("p_i32")))
            ),
        )
    )
    data("global_def", "g_i", e.v("t_i32"), init("int", e.n(7)))
    data("global_def", "g_f", e.v("t_f64"), init("float", e.n(2.5)))
    data("const_list", "c_b", e.v("t_i8"), init("bytes", e.s("ab")))
    data(
        "const_list",
        "c_ub",
        e.v("t_u8"),
        init("ubytes", e.list_new(e.mb.builtin("types", "ubyte"), e.n(200))),
    )
    data(
        "global_list",
        "g_ints",
        e.v("t_i32"),
        init("ints", e.list_new(e.mb.types_long(), e.n(3), e.n(4), e.n(5))),
    )
    data(
        "const_list",
        "c_fl",
        e.v("t_f64"),
        init("floats", e.list_new(e.types_double(), e.n(1.5), e.n(2.5))),
    )
    data(
        "const_list",
        "c_ptrs",
        e.v("p_i32"),
        init("ptrs", e.list_new(e.mb.eval_value(), e.v("g_i"))),
    )
    data(
        "const_def",
        "c_pt",
        e.v("pt_t"),
        init(
            "agg",
            e.list_new(llvm("init_t"), init("int", e.n(9)), init("ptr", e.v("g_i"))),
        ),
    )
    data("const_def", "c_z", e.v("arr3_t"), init("zero"))
    data("const_def", "c_n", e.v("p_i32"), init("null"))

    def lo(name):
        return e.lower(e.v(name))

    def at(value, to, i):
        """Element `i` of the data `value` points to, as `to` (a pointer type binding)."""
        return e.mb.field(
            e.call(lo("ptr_cast"), e.rec(e.p("value", value), e.p("to", lo(to)))),
            e.n(i),
        )

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    top.append(e.let("ptr_cast", llvm("ptr_cast")))
    check = fails_check(e)
    body = e.seq(
        e.let("fails", i32(0)),
        check(e.eq(lo("g_i"), e.n(7))),
        e.mb.set(lo("g_i"), i32(8)),
        check(e.eq(lo("g_i"), e.n(8))),
        check(e.eq(lo("g_f"), e.n(2.5))),
        check(e.eq(at(lo("c_b"), "p_i8", 1), e.n(98))),
        check(e.eq(at(lo("c_ub"), "p_u8", 0), e.n(200))),
        check(e.eq(at(lo("g_ints"), "p_i32", 2), e.n(5))),
        check(e.eq(at(lo("c_fl"), "p_f64", 1), e.n(2.5))),
        check(e.eq(e.mb.field(at(lo("c_ptrs"), "p_p_i32", 0), e.n(0)), e.n(8))),
        check(e.eq(at(lo("c_pt"), "p_i32", 0), e.n(9))),
        check(e.eq(e.mb.field(at(lo("c_pt"), "p_p_i32", 1), e.n(0)), e.n(8))),
        check(e.eq(at(lo("c_z"), "p_i32", 2), e.n(0))),
        check(e.eq(at(lo("c_n"), "p_p_i32", 0), lo("null_i32"))),
        e.ret(e.v("fails")),
    )
    top.append(
        e.let(
            "main",
            e.call(
                llvm("export_fn"),
                e.rec(
                    e.p("mod", e.v("ll")),
                    e.p("name", e.s("main")),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("main_fn_t")),
                    e.p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("llvm"), e.v("ll")))
    return top
