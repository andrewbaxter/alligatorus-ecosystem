"""java-test.atz: a program on the java target: arithmetic, a function dependency (recursion), function values (a
dependency bound to a local, passed to a function, called through its handle), `Integer.parseInt` as a throwing
static function caught by `try` (and rethrown through a catch), NaN comparisons, `main`'s `args`, an int array, char
arithmetic, `null_of`/`is`/`cast` over `java/lang/Object`, a declared record (`toString` through `Object`, `equals`
as `==`, a field assigned and re-read), a declared exception thrown with a payload and caught (its field read), a
`java/util/List` host interface over a `host_new` `ArrayList`, `java/awt/Point`'s instance fields through `members`,
a tagged union matched through its variants, an implementation method over `inner` and a parameter; each result
printed through `System.out`; the module's app is the jar (tests/jvm/java-test.att runs it)."""

from .. import target_mb as tm
from ..eco_mb import p
from . import java


def module(e):
    jv = lambda *fs: e.fld(e.v("java"), *fs)  # noqa: E731
    lo = lambda *fs: e.lower(e.fld(e.v("java"), *fs))  # noqa: E731

    def fn_t(params, ret, **throws):
        """`java.fn{params, ret}`, or `java.fn_throws{params, ret, throws}` with a `throws=` type."""
        fields = [p("params", e.tup(*params)), p("ret", ret)] + [p(k, v) for k, v in throws.items()]
        return e.call(jv("fn_throws" if throws else "fn"), e.rec(*fields))

    def host(name, kind="host_class"):
        return e.call(jv(kind), e.rec(p("name", e.s(name))))

    def members(obj, methods, fields=()):
        return e.call(
            jv("members"),
            e.rec(
                p("object", obj),
                p("methods", e.rec(*[p(n, t_) for n, t_ in methods])),
                p("fields", e.rec(*[p(n, t_) for n, t_ in fields])),
            ),
        )

    def typed(v, ty):
        return e.mb.as_(v, e.lower(ty))

    def i(n):
        return e.mb.as_(e.n(n), lo("int"))

    def func(name, params, ty, body):
        return [
            e.let(
                name, e.call(jv("func_declare"), e.rec(p("name", e.s(name)), p("params", e.tup(*params)), p("ty", ty)))
            ),
            e.let(name, e.call(jv("func_impl"), e.rec(p("dep", e.v(name)), p("body", e.stage(body))))),
        ]

    top = [
        e.let("java", e.import_local("java", java.FILE)),
        e.let("m", e.call(jv("new"), e.tup())),
        e.let("out_t", host("java/io/PrintStream")),
        members(
            e.v("out_t"), [("println", fn_t([jv("int")], jv("void"))), ("print", fn_t([jv("string")], jv("void")))]
        ),
        e.let(
            "out",
            e.call(
                jv("static_field"),
                e.rec(p("owner", e.s("java/lang/System")), p("name", e.s("out")), p("ty", e.v("out_t"))),
            ),
        ),
        e.let("nfe_t", host("java/lang/NumberFormatException")),
        e.let("obj_t", host("java/lang/Object")),
        members(e.v("obj_t"), [("toString", fn_t([], jv("string")))]),
        e.let("jstr_t", host("java/lang/String")),
        members(e.v("jstr_t"), [("endsWith", fn_t([jv("string")], jv("bool")))]),
        e.let("to_jstr", e.call(jv("cast"), e.rec(p("ty", e.v("jstr_t"))))),
        # a record, an exception, a host interface over a host constructor, host instance fields, a union, an impl
        e.let("pt_t", e.call(jv("record_declare"), e.rec(p("name", e.s("Pt"))))),
        e.call(
            jv("record_impl"), e.rec(p("rec", e.v("pt_t")), p("fields", e.rec(p("x", jv("int")), p("y", jv("int")))))
        ),
        e.let("err_t", e.call(jv("exception_declare"), e.rec(p("name", e.s("MyErr"))))),
        e.call(jv("exception_impl"), e.rec(p("exc", e.v("err_t")), p("fields", e.rec(p("code", jv("int")))))),
        e.let("list_t", host("java/util/List", "host_interface")),
        members(e.v("list_t"), [("add", fn_t([e.v("obj_t")], jv("bool"))), ("size", fn_t([], jv("int")))]),
        e.let("alist_t", host("java/util/ArrayList")),
        e.let("new_alist", e.call(jv("host_new"), e.rec(p("cls", e.v("alist_t")), p("params", e.tup())))),
        e.let("to_list", e.call(jv("cast"), e.rec(p("ty", e.v("list_t"))))),
        e.let("point_t", host("java/awt/Point")),
        members(e.v("point_t"), [], [("x", jv("int")), ("y", jv("int"))]),
        e.let(
            "new_point",
            e.call(jv("host_new"), e.rec(p("cls", e.v("point_t")), p("params", e.tup(jv("int"), jv("int"))))),
        ),
        e.let("shape_t", e.call(jv("tagged_declare"), e.rec(p("name", e.s("Shape"))))),
        e.call(
            jv("tagged_impl"),
            e.rec(p("ty", e.v("shape_t")), p("variants", e.rec(p("circle", jv("int")), p("empty", jv("unit"))))),
        ),
        e.let("circle", e.call(jv("variant"), e.rec(p("ty", e.v("shape_t")), p("key", e.s("circle"))))),
        e.let("empty", e.call(jv("variant"), e.rec(p("ty", e.v("shape_t")), p("key", e.s("empty"))))),
        e.let("counter_t", e.call(jv("object"), e.rec(p("name", e.s("Counter"))))),
        members(e.v("counter_t"), [("add", fn_t([jv("int")], jv("int")))]),
        e.let(
            "counter_impl",
            e.call(
                jv("impl"),
                e.rec(
                    p("name", e.s("CounterImpl")),
                    p("object", e.v("counter_t")),
                    p("inner", jv("int")),
                    p(
                        "methods",
                        e.rec(
                            p(
                                "add",
                                e.rec(
                                    p("params", e.tup(e.s("k"))),
                                    p("body", e.stage(e.mb.operator_add(e.v("inner"), e.v("k")))),
                                ),
                            )
                        ),
                    ),
                ),
            ),
        ),
        e.let("new_counter", e.call(jv("impl_new"), e.rec(p("ty", e.v("counter_impl"))))),
        e.let(
            "parse_int",
            e.call(
                jv("static_fn"),
                e.rec(
                    p("owner", e.s("java/lang/Integer")),
                    p("name", e.s("parseInt")),
                    p("ty", fn_t([jv("string")], jv("int"), throws=e.v("nfe_t"))),
                ),
            ),
        ),
        e.let("arr_new", e.call(jv("array_new"), e.rec(p("elem", jv("int"))))),
        e.let("to_obj", e.call(jv("cast"), e.rec(p("ty", e.v("obj_t"))))),
        e.let("to_str", e.call(jv("cast"), e.rec(p("ty", jv("string"))))),
        e.let("is_str", e.call(jv("is"), e.rec(p("ty", jv("string"))))),
        # fact(n): n <= 1 ? 1 : n * fact(n - 1)
        *func(
            "fact",
            [e.s("n")],
            fn_t([jv("int")], jv("int")),
            e.seq(
                e.ret(
                    e.if_else(
                        e.mb.operator_le(e.v("n"), i(1)),
                        i(1),
                        e.mb.operator_mul(e.v("n"), e.call(e.lower(e.v("fact")), e.mb.operator_sub(e.v("n"), i(1)))),
                    )
                )
            ),
        ),
        # apply(f, x): f(x), the function a value
        *func(
            "apply",
            [e.s("f"), e.s("x")],
            fn_t([fn_t([jv("int")], jv("int")), jv("int")], jv("int")),
            e.seq(e.ret(e.call(e.v("f"), e.v("x")))),
        ),
        # parse_or(s): parseInt, its exception caught and thrown again
        *func(
            "parse_or",
            [e.s("s")],
            fn_t([jv("string")], jv("int"), throws=e.v("nfe_t")),
            e.seq(
                e.ret(
                    e.mb.try_catch_finally(
                        e.call(e.lower(e.v("parse_int")), e.v("s")),
                        ("ex", e.lower(e.v("nfe_t")), e.call(lo("throw"), e.v("ex"))),
                        None,
                    )
                )
            ),
        ),
        # boom(n): throws MyErr{code: n}
        *func(
            "boom",
            [e.s("n")],
            fn_t([jv("int")], jv("void"), throws=e.v("err_t")),
            e.seq(e.call(lo("throw"), typed(e.rec(p("code", e.v("n"))), e.v("err_t")))),
        ),
    ]
    o = e.v("o")

    def println(v):
        return e.call_m(o, "println", v)

    def print_(text):
        return e.call_m(o, "print", e.mb.as_(e.s(text), lo("string")))

    def flag(b):
        return println(e.if_else(b, i(1), i(0)))

    nan = e.v("nan")
    body = [
        e.let("o", e.lower(e.v("out"))),
        println(e.mb.operator_add(i(40), i(2))),
        println(e.call(e.lower(e.v("fact")), i(5))),
        println(e.call(e.lower(e.v("apply")), e.tup(e.lower(e.v("fact")), i(4)))),
        e.let("f", e.lower(e.v("fact"))),
        println(e.call(e.v("f"), i(3))),
        e.mb.try_catch_finally(
            println(e.call(e.lower(e.v("parse_or")), e.mb.as_(e.s("12"), lo("string")))),
            ("ex", e.lower(e.v("nfe_t")), print_("nfe\n")),
            None,
        ),
        e.mb.try_catch_finally(
            println(e.call(e.lower(e.v("parse_or")), e.mb.as_(e.s("zz"), lo("string")))),
            ("ex", e.lower(e.v("nfe_t")), print_("caught\n")),
            None,
        ),
        e.let("nan", e.mb.operator_div(e.mb.as_(e.n(0.0), lo("double")), e.mb.as_(e.n(0.0), lo("double")))),
        flag(e.mb.operator_lt(nan, nan)),
        flag(e.mb.operator_le(nan, nan)),
        flag(e.mb.operator_gt(nan, nan)),
        flag(e.mb.operator_ge(nan, nan)),
        flag(e.mb.operator_eq(nan, nan)),
        flag(e.mb.operator_ne(nan, nan)),
        println(e.fld(e.v("args"), "length")),
        e.let("a", e.call(e.lower(e.v("arr_new")), i(3))),
        e.mb.set(e.call_m(e.v("a"), "at", i(0)), i(1)),
        e.mb.set(e.call_m(e.v("a"), "at", i(1)), i(2)),
        e.mb.set(e.call_m(e.v("a"), "at", i(2)), i(3)),
        println(
            e.mb.operator_add(
                e.mb.operator_add(e.call_m(e.v("a"), "at", i(0)), e.call_m(e.v("a"), "at", i(1))),
                e.call_m(e.v("a"), "at", i(2)),
            )
        ),
        println(e.fld(e.v("a"), "length")),
        e.let("c", e.mb.as_(e.n(65), lo("char"))),
        e.let("d", e.mb.operator_add(e.v("c"), e.mb.as_(e.n(1), lo("char")))),
        println(e.v("d")),
        e.let("s", e.mb.as_(e.s("hi"), lo("string"))),
        e.let("ob", e.call(e.lower(e.v("to_obj")), e.v("s"))),
        flag(e.call(e.lower(e.v("is_str")), e.v("ob"))),
        flag(e.call(e.lower(e.v("is_str")), e.call(lo("null_of"), e.rec(p("ty", e.lower(e.v("obj_t"))))))),
        e.call_m(
            o, "print", e.mb.operator_add(e.call(e.lower(e.v("to_str")), e.v("ob")), e.mb.as_(e.s("\n"), lo("string")))
        ),
        e.let("r", typed(e.rec(p("x", i(1)), p("y", i(2))), e.v("pt_t"))),
        e.let("r2", typed(e.rec(p("x", i(1)), p("y", i(2))), e.v("pt_t"))),
        flag(e.mb.operator_eq(e.v("r"), e.v("r2"))),
        e.let("rs", e.call_m(e.call(e.lower(e.v("to_obj")), e.v("r")), "toString", e.tup())),
        flag(
            e.call_m(
                e.call(e.lower(e.v("to_jstr")), e.call(e.lower(e.v("to_obj")), e.v("rs"))),
                "endsWith",
                e.mb.as_(e.s("[x=1, y=2]"), lo("string")),
            )
        ),
        e.mb.set(e.fld(e.v("r"), "x"), i(10)),
        flag(e.mb.operator_ne(e.v("r"), e.v("r2"))),
        println(e.mb.operator_add(e.fld(e.v("r"), "x"), e.fld(e.v("r"), "y"))),
        e.mb.try_catch_finally(
            e.call(e.lower(e.v("boom")), i(7)),
            ("ex", e.lower(e.v("err_t")), println(e.fld(e.v("ex"), "code"))),
            None,
        ),
        e.let("l", e.call(e.lower(e.v("to_list")), e.call(e.lower(e.v("new_alist")), e.tup()))),
        flag(e.call_m(e.v("l"), "add", e.call(e.lower(e.v("to_obj")), e.v("s")))),
        flag(e.call_m(e.v("l"), "add", e.call(e.lower(e.v("to_obj")), e.v("r")))),
        println(e.call_m(e.v("l"), "size", e.tup())),
        e.let("pt", e.call(e.lower(e.v("new_point")), e.tup(i(3), i(4)))),
        e.mb.set(e.fld(e.v("pt"), "x"), i(5)),
        println(e.mb.operator_add(e.fld(e.v("pt"), "x"), e.fld(e.v("pt"), "y"))),
        e.let("sh", e.call(e.lower(e.v("circle")), i(9))),
        e.match_of(e.v("sh"), "c", None, p("circle", println(e.v("c"))), p("empty", println(i(0)))),
        e.let("sh2", e.call(e.lower(e.v("empty")), e.tup())),
        e.match_of(e.v("sh2"), "c", None, p("circle", println(e.v("c"))), p("empty", println(i(0)))),
        e.let("cnt", typed(e.call(e.lower(e.v("new_counter")), i(10)), e.v("counter_t"))),
        println(e.call_m(e.v("cnt"), "add", i(5))),
    ]
    top.append(tm.module_must(e, e.call_m(e.v("m"), "run", e.stage(e.seq(*body)))))
    top.append(e.ret(tm.module_must(e, e.call_m(e.v("m"), "app", e.tup()))))
    return top
