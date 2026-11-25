"""java_test.atz: a program on the java target: arithmetic, a function dependency (recursion), function values (a
dependency bound to a local, passed to a function, called through its handle), `Integer.parseInt` as a throwing
static function caught by `try` (and rethrown through a catch), NaN comparisons, `main`'s `args`, an int array, char
arithmetic, `null_of`/`is`/`cast` over `java/lang/Object`, a declared record (`toString` through `Object`, `equals`
as `==`, a field assigned and re-read), a declared exception thrown with a payload and caught (its field read), a
`java/util/List` host interface over a `host_new` `ArrayList`, `java/awt/Point`'s instance fields through `members`,
a tagged union matched through its variants, an implementation method over `inner` and a parameter; each result
printed through `System.out`; the module's app is the jar (tests/jvm/java_test.att runs it)."""

from .. import target_builder
from ..source_builder import entry
from . import java


def module(builder):
    jv = lambda *fs: builder.field(builder.use("java"), *fs)  # noqa: E731
    lo = lambda *fs: builder.lower(builder.field(builder.use("java"), *fs))  # noqa: E731

    def fn_t(params, ret, **throws):
        """`java.fn{params, ret}`, or `java.fn_throws{params, ret, throws}` with a `throws=` type."""
        fields = [entry("parameters", builder.tuple(*params)), entry("ret", ret)] + [
            entry(k, v) for k, v in throws.items()
        ]
        return builder.call(jv("fn_throws" if throws else "fn"), builder.record(*fields))

    def host(name, kind="host_class"):
        return builder.call(jv(kind), builder.record(entry("name", builder.string(name))))

    def members(obj, methods, fields=()):
        return builder.call(
            jv("members"),
            builder.record(
                entry("object", obj),
                entry("methods", builder.record(*[entry(n, t_) for n, t_ in methods])),
                entry("fields", builder.record(*[entry(n, t_) for n, t_ in fields])),
            ),
        )

    def typed(v, ty):
        return builder.module_builder.as_(v, builder.lower(ty))

    def i(n):
        return builder.module_builder.as_(builder.number(n), lo("int"))

    def func(name, params, ty, body):
        return [
            builder.let(
                name,
                builder.call(
                    jv("func_declare"),
                    builder.record(
                        entry("name", builder.string(name)),
                        entry("parameters", builder.tuple(*params)),
                        entry("ty", ty),
                    ),
                ),
            ),
            builder.let(
                name,
                builder.call(
                    jv("func_impl"), builder.record(entry("dep", builder.use(name)), entry("body", builder.stage(body)))
                ),
            ),
        ]

    top = [
        builder.let("java", builder.import_local("java", java.FILE)),
        builder.let("m", builder.call(jv("new"), builder.tuple())),
        builder.let("out_t", host("java/io/PrintStream")),
        members(
            builder.use("out_t"),
            [("println", fn_t([jv("int")], jv("void"))), ("print", fn_t([jv("string")], jv("void")))],
        ),
        builder.let(
            "out",
            builder.call(
                jv("static_field"),
                builder.record(
                    entry("owner", builder.string("java/lang/System")),
                    entry("name", builder.string("out")),
                    entry("ty", builder.use("out_t")),
                ),
            ),
        ),
        builder.let("nfe_t", host("java/lang/NumberFormatException")),
        builder.let("obj_t", host("java/lang/Object")),
        members(builder.use("obj_t"), [("toString", fn_t([], jv("string")))]),
        builder.let("jstr_t", host("java/lang/String")),
        members(builder.use("jstr_t"), [("endsWith", fn_t([jv("string")], jv("bool")))]),
        builder.let("to_jstr", builder.call(jv("cast"), builder.record(entry("ty", builder.use("jstr_t"))))),
        # a record, an exception, a host interface over a host constructor, host instance fields, a union, an impl
        builder.let(
            "point_type", builder.call(jv("record_declare"), builder.record(entry("name", builder.string("Pt"))))
        ),
        builder.call(
            jv("record_implementation"),
            builder.record(
                entry("rec", builder.use("point_type")),
                entry("fields", builder.record(entry("x", jv("int")), entry("y", jv("int")))),
            ),
        ),
        builder.let(
            "err_t", builder.call(jv("exception_declare"), builder.record(entry("name", builder.string("MyErr"))))
        ),
        builder.call(
            jv("exception_impl"),
            builder.record(
                entry("exc", builder.use("err_t")), entry("fields", builder.record(entry("code", jv("int"))))
            ),
        ),
        builder.let("list_t", host("java/util/List", "host_interface")),
        members(
            builder.use("list_t"), [("add", fn_t([builder.use("obj_t")], jv("bool"))), ("size", fn_t([], jv("int")))]
        ),
        builder.let("alist_t", host("java/util/ArrayList")),
        builder.let(
            "new_alist",
            builder.call(
                jv("host_new"),
                builder.record(entry("cls", builder.use("alist_t")), entry("parameters", builder.tuple())),
            ),
        ),
        builder.let("to_list", builder.call(jv("cast"), builder.record(entry("ty", builder.use("list_t"))))),
        builder.let("point_type", host("java/awt/Point")),
        members(builder.use("point_type"), [], [("x", jv("int")), ("y", jv("int"))]),
        builder.let(
            "new_point",
            builder.call(
                jv("host_new"),
                builder.record(
                    entry("cls", builder.use("point_type")), entry("parameters", builder.tuple(jv("int"), jv("int")))
                ),
            ),
        ),
        builder.let(
            "shape_t", builder.call(jv("tagged_declare"), builder.record(entry("name", builder.string("Shape"))))
        ),
        builder.call(
            jv("tagged_impl"),
            builder.record(
                entry("ty", builder.use("shape_t")),
                entry("variants", builder.record(entry("circle", jv("int")), entry("empty", jv("unit")))),
            ),
        ),
        builder.let(
            "circle",
            builder.call(
                jv("variant"),
                builder.record(entry("ty", builder.use("shape_t")), entry("key", builder.string("circle"))),
            ),
        ),
        builder.let(
            "empty",
            builder.call(
                jv("variant"),
                builder.record(entry("ty", builder.use("shape_t")), entry("key", builder.string("empty"))),
            ),
        ),
        builder.let("counter_t", builder.call(jv("object"), builder.record(entry("name", builder.string("Counter"))))),
        members(builder.use("counter_t"), [("add", fn_t([jv("int")], jv("int")))]),
        builder.let(
            "counter_impl",
            builder.call(
                jv("impl"),
                builder.record(
                    entry("name", builder.string("CounterImpl")),
                    entry("object", builder.use("counter_t")),
                    entry("inner", jv("int")),
                    entry(
                        "methods",
                        builder.record(
                            entry(
                                "add",
                                builder.record(
                                    entry("parameters", builder.tuple(builder.string("k"))),
                                    entry(
                                        "body",
                                        builder.stage(
                                            builder.module_builder.operator_add(builder.use("inner"), builder.use("k"))
                                        ),
                                    ),
                                ),
                            )
                        ),
                    ),
                ),
            ),
        ),
        builder.let(
            "new_counter",
            builder.call(jv("implementation_new"), builder.record(entry("ty", builder.use("counter_impl")))),
        ),
        builder.let(
            "parse_int",
            builder.call(
                jv("static_fn"),
                builder.record(
                    entry("owner", builder.string("java/lang/Integer")),
                    entry("name", builder.string("parseInt")),
                    entry("ty", fn_t([jv("string")], jv("int"), throws=builder.use("nfe_t"))),
                ),
            ),
        ),
        builder.let("arr_new", builder.call(jv("array_new"), builder.record(entry("element", jv("int"))))),
        builder.let("to_obj", builder.call(jv("cast"), builder.record(entry("ty", builder.use("obj_t"))))),
        builder.let("to_str", builder.call(jv("cast"), builder.record(entry("ty", jv("string"))))),
        builder.let("is_str", builder.call(jv("is"), builder.record(entry("ty", jv("string"))))),
        # fact(n): n <= 1 ? 1 : n * fact(n - 1)
        *func(
            "fact",
            [builder.string("n")],
            fn_t([jv("int")], jv("int")),
            builder.sequence(
                builder.return_(
                    builder.if_else(
                        builder.module_builder.operator_le(builder.use("n"), i(1)),
                        i(1),
                        builder.module_builder.operator_mul(
                            builder.use("n"),
                            builder.call(
                                builder.lower(builder.use("fact")),
                                builder.module_builder.operator_sub(builder.use("n"), i(1)),
                            ),
                        ),
                    )
                )
            ),
        ),
        # apply(f, x): f(x), the function a value
        *func(
            "apply",
            [builder.string("f"), builder.string("x")],
            fn_t([fn_t([jv("int")], jv("int")), jv("int")], jv("int")),
            builder.sequence(builder.return_(builder.call(builder.use("f"), builder.use("x")))),
        ),
        # parse_or(s): parseInt, its exception caught and thrown again
        *func(
            "parse_or",
            [builder.string("s")],
            fn_t([jv("string")], jv("int"), throws=builder.use("nfe_t")),
            builder.sequence(
                builder.return_(
                    builder.module_builder.try_catch_finally(
                        builder.call(builder.lower(builder.use("parse_int")), builder.use("s")),
                        ("ex", builder.lower(builder.use("nfe_t")), builder.call(lo("throw"), builder.use("ex"))),
                        None,
                    )
                )
            ),
        ),
        # boom(n): throws MyErr{code: n}
        *func(
            "boom",
            [builder.string("n")],
            fn_t([jv("int")], jv("void"), throws=builder.use("err_t")),
            builder.sequence(
                builder.call(lo("throw"), typed(builder.record(entry("code", builder.use("n"))), builder.use("err_t")))
            ),
        ),
    ]
    o = builder.use("o")

    def println(v):
        return builder.call_method(o, "println", v)

    def print_(text):
        return builder.call_method(o, "print", builder.module_builder.as_(builder.string(text), lo("string")))

    def flag(b):
        return println(builder.if_else(b, i(1), i(0)))

    nan = builder.use("nan")
    body = [
        builder.let("o", builder.lower(builder.use("out"))),
        println(builder.module_builder.operator_add(i(40), i(2))),
        println(builder.call(builder.lower(builder.use("fact")), i(5))),
        println(
            builder.call(builder.lower(builder.use("apply")), builder.tuple(builder.lower(builder.use("fact")), i(4)))
        ),
        builder.let("f", builder.lower(builder.use("fact"))),
        println(builder.call(builder.use("f"), i(3))),
        builder.module_builder.try_catch_finally(
            println(
                builder.call(
                    builder.lower(builder.use("parse_or")),
                    builder.module_builder.as_(builder.string("12"), lo("string")),
                )
            ),
            ("ex", builder.lower(builder.use("nfe_t")), print_("nfe\n")),
            None,
        ),
        builder.module_builder.try_catch_finally(
            println(
                builder.call(
                    builder.lower(builder.use("parse_or")),
                    builder.module_builder.as_(builder.string("zz"), lo("string")),
                )
            ),
            ("ex", builder.lower(builder.use("nfe_t")), print_("caught\n")),
            None,
        ),
        builder.let(
            "nan",
            builder.module_builder.operator_div(
                builder.module_builder.as_(builder.number(0.0), lo("double")),
                builder.module_builder.as_(builder.number(0.0), lo("double")),
            ),
        ),
        flag(builder.module_builder.operator_lt(nan, nan)),
        flag(builder.module_builder.operator_le(nan, nan)),
        flag(builder.module_builder.operator_gt(nan, nan)),
        flag(builder.module_builder.operator_ge(nan, nan)),
        flag(builder.module_builder.operator_eq(nan, nan)),
        flag(builder.module_builder.operator_ne(nan, nan)),
        println(builder.field(builder.use("args"), "length")),
        builder.let("a", builder.call(builder.lower(builder.use("arr_new")), i(3))),
        builder.module_builder.set(builder.call_method(builder.use("a"), "at", i(0)), i(1)),
        builder.module_builder.set(builder.call_method(builder.use("a"), "at", i(1)), i(2)),
        builder.module_builder.set(builder.call_method(builder.use("a"), "at", i(2)), i(3)),
        println(
            builder.module_builder.operator_add(
                builder.module_builder.operator_add(
                    builder.call_method(builder.use("a"), "at", i(0)), builder.call_method(builder.use("a"), "at", i(1))
                ),
                builder.call_method(builder.use("a"), "at", i(2)),
            )
        ),
        println(builder.field(builder.use("a"), "length")),
        builder.let("c", builder.module_builder.as_(builder.number(65), lo("char"))),
        builder.let(
            "d",
            builder.module_builder.operator_add(
                builder.use("c"), builder.module_builder.as_(builder.number(1), lo("char"))
            ),
        ),
        println(builder.use("d")),
        builder.let("s", builder.module_builder.as_(builder.string("hi"), lo("string"))),
        builder.let("ob", builder.call(builder.lower(builder.use("to_obj")), builder.use("s"))),
        flag(builder.call(builder.lower(builder.use("is_str")), builder.use("ob"))),
        flag(
            builder.call(
                builder.lower(builder.use("is_str")),
                builder.call(lo("null_of"), builder.record(entry("ty", builder.lower(builder.use("obj_t"))))),
            )
        ),
        builder.call_method(
            o,
            "print",
            builder.module_builder.operator_add(
                builder.call(builder.lower(builder.use("to_str")), builder.use("ob")),
                builder.module_builder.as_(builder.string("\n"), lo("string")),
            ),
        ),
        builder.let("r", typed(builder.record(entry("x", i(1)), entry("y", i(2))), builder.use("point_type"))),
        builder.let("r2", typed(builder.record(entry("x", i(1)), entry("y", i(2))), builder.use("point_type"))),
        flag(builder.module_builder.operator_eq(builder.use("r"), builder.use("r2"))),
        builder.let(
            "rs",
            builder.call_method(
                builder.call(builder.lower(builder.use("to_obj")), builder.use("r")), "toString", builder.tuple()
            ),
        ),
        flag(
            builder.call_method(
                builder.call(
                    builder.lower(builder.use("to_jstr")),
                    builder.call(builder.lower(builder.use("to_obj")), builder.use("rs")),
                ),
                "endsWith",
                builder.module_builder.as_(builder.string("[x=1, y=2]"), lo("string")),
            )
        ),
        builder.module_builder.set(builder.field(builder.use("r"), "x"), i(10)),
        flag(builder.module_builder.operator_ne(builder.use("r"), builder.use("r2"))),
        println(
            builder.module_builder.operator_add(
                builder.field(builder.use("r"), "x"), builder.field(builder.use("r"), "y")
            )
        ),
        builder.module_builder.try_catch_finally(
            builder.call(builder.lower(builder.use("boom")), i(7)),
            ("ex", builder.lower(builder.use("err_t")), println(builder.field(builder.use("ex"), "code"))),
            None,
        ),
        builder.let(
            "l",
            builder.call(
                builder.lower(builder.use("to_list")),
                builder.call(builder.lower(builder.use("new_alist")), builder.tuple()),
            ),
        ),
        flag(
            builder.call_method(
                builder.use("l"), "add", builder.call(builder.lower(builder.use("to_obj")), builder.use("s"))
            )
        ),
        flag(
            builder.call_method(
                builder.use("l"), "add", builder.call(builder.lower(builder.use("to_obj")), builder.use("r"))
            )
        ),
        println(builder.call_method(builder.use("l"), "size", builder.tuple())),
        builder.let("pt", builder.call(builder.lower(builder.use("new_point")), builder.tuple(i(3), i(4)))),
        builder.module_builder.set(builder.field(builder.use("pt"), "x"), i(5)),
        println(
            builder.module_builder.operator_add(
                builder.field(builder.use("pt"), "x"), builder.field(builder.use("pt"), "y")
            )
        ),
        builder.let("sh", builder.call(builder.lower(builder.use("circle")), i(9))),
        builder.match_of(
            builder.use("sh"), "c", None, entry("circle", println(builder.use("c"))), entry("empty", println(i(0)))
        ),
        builder.let("sh2", builder.call(builder.lower(builder.use("empty")), builder.tuple())),
        builder.match_of(
            builder.use("sh2"), "c", None, entry("circle", println(builder.use("c"))), entry("empty", println(i(0)))
        ),
        builder.let(
            "cnt", typed(builder.call(builder.lower(builder.use("new_counter")), i(10)), builder.use("counter_t"))
        ),
        println(builder.call_method(builder.use("cnt"), "add", i(5))),
    ]
    top.append(
        target_builder.module_must(
            builder, builder.call_method(builder.use("m"), "run", builder.stage(builder.sequence(*body)))
        )
    )
    top.append(
        builder.return_(
            target_builder.module_must(builder, builder.call_method(builder.use("m"), "app", builder.tuple()))
        )
    )
    return top
