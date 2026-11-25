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
    def java_field(*path):
        return builder.field(builder.use("java"), *path)

    def java_lowered(*path):
        return builder.lower(builder.field(builder.use("java"), *path))

    def function_type(parameters, return_type, **throws):
        """`java.fn{params, ret}`, or `java.fn_throws{params, ret, throws}` with a `throws=` type."""
        fields = [entry("parameters", builder.tuple(*parameters)), entry("ret", return_type)] + [
            entry(key, value) for key, value in throws.items()
        ]
        return builder.call(java_field("fn_throws" if throws else "fn"), builder.record(*fields))

    def host(name, kind="host_class"):
        return builder.call(java_field(kind), builder.record(entry("name", builder.string(name))))

    def members(object_, methods, fields=()):
        return builder.call(
            java_field("members"),
            builder.record(
                entry("object", object_),
                entry("methods", builder.record(*[entry(name, type_) for name, type_ in methods])),
                entry("fields", builder.record(*[entry(name, type_) for name, type_ in fields])),
            ),
        )

    def typed(value, type_):
        return builder.module_builder.as_(value, builder.lower(type_))

    def int_of(number):
        return builder.module_builder.as_(builder.number(number), java_lowered("int"))

    def function_declaration(name, parameters, type_, body):
        return [
            builder.let(
                name,
                builder.call(
                    java_field("func_declare"),
                    builder.record(
                        entry("name", builder.string(name)),
                        entry("parameters", builder.tuple(*parameters)),
                        entry("type", type_),
                    ),
                ),
            ),
            builder.let(
                name,
                builder.call(
                    java_field("func_impl"),
                    builder.record(entry("dep", builder.use(name)), entry("body", builder.stage(body))),
                ),
            ),
        ]

    top = [
        builder.let("java", builder.import_local("java", java.FILE)),
        builder.let("m", builder.call(java_field("new"), builder.tuple())),
        builder.let("out_t", host("java/io/PrintStream")),
        members(
            builder.use("out_t"),
            [
                ("println", function_type([java_field("int")], java_field("void"))),
                ("print", function_type([java_field("string")], java_field("void"))),
            ],
        ),
        builder.let(
            "out",
            builder.call(
                java_field("static_field"),
                builder.record(
                    entry("owner", builder.string("java/lang/System")),
                    entry("name", builder.string("out")),
                    entry("ty", builder.use("out_t")),
                ),
            ),
        ),
        builder.let("nfe_t", host("java/lang/NumberFormatException")),
        builder.let("obj_t", host("java/lang/Object")),
        members(builder.use("obj_t"), [("toString", function_type([], java_field("string")))]),
        builder.let("jstr_t", host("java/lang/String")),
        members(builder.use("jstr_t"), [("endsWith", function_type([java_field("string")], java_field("bool")))]),
        builder.let("to_jstr", builder.call(java_field("cast"), builder.record(entry("ty", builder.use("jstr_t"))))),
        # a record, an exception, a host interface over a host constructor, host instance fields, a union, an impl
        builder.let(
            "record_point_type",
            builder.call(java_field("record_declare"), builder.record(entry("name", builder.string("Pt")))),
        ),
        builder.call(
            java_field("record_implementation"),
            builder.record(
                entry("rec", builder.use("record_point_type")),
                entry("fields", builder.record(entry("x", java_field("int")), entry("y", java_field("int")))),
            ),
        ),
        builder.let(
            "err_t",
            builder.call(java_field("exception_declare"), builder.record(entry("name", builder.string("MyErr")))),
        ),
        builder.call(
            java_field("exception_implementation"),
            builder.record(
                entry("exc", builder.use("err_t")), entry("fields", builder.record(entry("code", java_field("int"))))
            ),
        ),
        builder.let("list_t", host("java/util/List", "host_interface")),
        members(
            builder.use("list_t"),
            [
                ("add", function_type([builder.use("obj_t")], java_field("bool"))),
                ("size", function_type([], java_field("int"))),
            ],
        ),
        builder.let("alist_t", host("java/util/ArrayList")),
        builder.let(
            "new_alist",
            builder.call(
                java_field("host_new"),
                builder.record(entry("cls", builder.use("alist_t")), entry("parameters", builder.tuple())),
            ),
        ),
        builder.let("to_list", builder.call(java_field("cast"), builder.record(entry("ty", builder.use("list_t"))))),
        builder.let("point_type", host("java/awt/Point")),
        members(builder.use("point_type"), [], [("x", java_field("int")), ("y", java_field("int"))]),
        builder.let(
            "new_point",
            builder.call(
                java_field("host_new"),
                builder.record(
                    entry("cls", builder.use("point_type")),
                    entry("parameters", builder.tuple(java_field("int"), java_field("int"))),
                ),
            ),
        ),
        builder.let(
            "shape_t",
            builder.call(java_field("tagged_declare"), builder.record(entry("name", builder.string("Shape")))),
        ),
        builder.call(
            java_field("tagged_impl"),
            builder.record(
                entry("ty", builder.use("shape_t")),
                entry(
                    "variants", builder.record(entry("circle", java_field("int")), entry("empty", java_field("unit")))
                ),
            ),
        ),
        builder.let(
            "circle",
            builder.call(
                java_field("variant"),
                builder.record(entry("ty", builder.use("shape_t")), entry("key", builder.string("circle"))),
            ),
        ),
        builder.let(
            "empty",
            builder.call(
                java_field("variant"),
                builder.record(entry("ty", builder.use("shape_t")), entry("key", builder.string("empty"))),
            ),
        ),
        builder.let(
            "counter_t", builder.call(java_field("object"), builder.record(entry("name", builder.string("Counter"))))
        ),
        members(builder.use("counter_t"), [("add", function_type([java_field("int")], java_field("int")))]),
        builder.let(
            "counter_impl",
            builder.call(
                java_field("impl"),
                builder.record(
                    entry("name", builder.string("CounterImpl")),
                    entry("object", builder.use("counter_t")),
                    entry("inner", java_field("int")),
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
            builder.call(java_field("implementation_new"), builder.record(entry("ty", builder.use("counter_impl")))),
        ),
        builder.let(
            "parse_int",
            builder.call(
                java_field("static_fn"),
                builder.record(
                    entry("owner", builder.string("java/lang/Integer")),
                    entry("name", builder.string("parseInt")),
                    entry("ty", function_type([java_field("string")], java_field("int"), throws=builder.use("nfe_t"))),
                ),
            ),
        ),
        builder.let(
            "arr_new", builder.call(java_field("array_new"), builder.record(entry("element", java_field("int"))))
        ),
        builder.let("to_obj", builder.call(java_field("cast"), builder.record(entry("ty", builder.use("obj_t"))))),
        builder.let("to_str", builder.call(java_field("cast"), builder.record(entry("ty", java_field("string"))))),
        builder.let("is_str", builder.call(java_field("is"), builder.record(entry("ty", java_field("string"))))),
        # fact(n): n <= 1 ? 1 : n * fact(n - 1)
        *function_declaration(
            "fact",
            [builder.string("n")],
            function_type([java_field("int")], java_field("int")),
            builder.sequence(
                builder.return_(
                    builder.if_else(
                        builder.module_builder.operator_le(builder.use("n"), int_of(1)),
                        int_of(1),
                        builder.module_builder.operator_mul(
                            builder.use("n"),
                            builder.call(
                                builder.lower(builder.use("fact")),
                                builder.module_builder.operator_sub(builder.use("n"), int_of(1)),
                            ),
                        ),
                    )
                )
            ),
        ),
        # apply(f, x): f(x), the function a value
        *function_declaration(
            "apply",
            [builder.string("f"), builder.string("x")],
            function_type(
                [function_type([java_field("int")], java_field("int")), java_field("int")], java_field("int")
            ),
            builder.sequence(builder.return_(builder.call(builder.use("f"), builder.use("x")))),
        ),
        # parse_or(s): parseInt, its exception caught and thrown again
        *function_declaration(
            "parse_or",
            [builder.string("s")],
            function_type([java_field("string")], java_field("int"), throws=builder.use("nfe_t")),
            builder.sequence(
                builder.return_(
                    builder.module_builder.try_catch_finally(
                        builder.call(builder.lower(builder.use("parse_int")), builder.use("s")),
                        (
                            "ex",
                            builder.lower(builder.use("nfe_t")),
                            builder.call(java_lowered("throw"), builder.use("ex")),
                        ),
                        None,
                    )
                )
            ),
        ),
        # boom(n): throws MyErr{code: n}
        *function_declaration(
            "boom",
            [builder.string("n")],
            function_type([java_field("int")], java_field("void"), throws=builder.use("err_t")),
            builder.sequence(
                builder.call(
                    java_lowered("throw"), typed(builder.record(entry("code", builder.use("n"))), builder.use("err_t"))
                )
            ),
        ),
    ]
    output = builder.use("o")

    def println(value):
        return builder.call_method(output, "println", value)

    def print_(text):
        return builder.call_method(
            output, "print", builder.module_builder.as_(builder.string(text), java_lowered("string"))
        )

    def flag(condition):
        return println(builder.if_else(condition, int_of(1), int_of(0)))

    nan = builder.use("nan")
    body = [
        builder.let("o", builder.lower(builder.use("out"))),
        println(builder.module_builder.operator_add(int_of(40), int_of(2))),
        println(builder.call(builder.lower(builder.use("fact")), int_of(5))),
        println(
            builder.call(
                builder.lower(builder.use("apply")), builder.tuple(builder.lower(builder.use("fact")), int_of(4))
            )
        ),
        builder.let("f", builder.lower(builder.use("fact"))),
        println(builder.call(builder.use("f"), int_of(3))),
        builder.module_builder.try_catch_finally(
            println(
                builder.call(
                    builder.lower(builder.use("parse_or")),
                    builder.module_builder.as_(builder.string("12"), java_lowered("string")),
                )
            ),
            ("ex", builder.lower(builder.use("nfe_t")), print_("nfe\n")),
            None,
        ),
        builder.module_builder.try_catch_finally(
            println(
                builder.call(
                    builder.lower(builder.use("parse_or")),
                    builder.module_builder.as_(builder.string("zz"), java_lowered("string")),
                )
            ),
            ("ex", builder.lower(builder.use("nfe_t")), print_("caught\n")),
            None,
        ),
        builder.let(
            "nan",
            builder.module_builder.operator_div(
                builder.module_builder.as_(builder.number(0.0), java_lowered("double")),
                builder.module_builder.as_(builder.number(0.0), java_lowered("double")),
            ),
        ),
        flag(builder.module_builder.operator_lt(nan, nan)),
        flag(builder.module_builder.operator_le(nan, nan)),
        flag(builder.module_builder.operator_gt(nan, nan)),
        flag(builder.module_builder.operator_ge(nan, nan)),
        flag(builder.module_builder.operator_eq(nan, nan)),
        flag(builder.module_builder.operator_ne(nan, nan)),
        println(builder.field(builder.use("args"), "length")),
        builder.let("a", builder.call(builder.lower(builder.use("arr_new")), int_of(3))),
        builder.module_builder.set(builder.call_method(builder.use("a"), "at", int_of(0)), int_of(1)),
        builder.module_builder.set(builder.call_method(builder.use("a"), "at", int_of(1)), int_of(2)),
        builder.module_builder.set(builder.call_method(builder.use("a"), "at", int_of(2)), int_of(3)),
        println(
            builder.module_builder.operator_add(
                builder.module_builder.operator_add(
                    builder.call_method(builder.use("a"), "at", int_of(0)),
                    builder.call_method(builder.use("a"), "at", int_of(1)),
                ),
                builder.call_method(builder.use("a"), "at", int_of(2)),
            )
        ),
        println(builder.field(builder.use("a"), "length")),
        builder.let("c", builder.module_builder.as_(builder.number(65), java_lowered("char"))),
        builder.let(
            "d",
            builder.module_builder.operator_add(
                builder.use("c"), builder.module_builder.as_(builder.number(1), java_lowered("char"))
            ),
        ),
        println(builder.use("d")),
        builder.let("s", builder.module_builder.as_(builder.string("hi"), java_lowered("string"))),
        builder.let("ob", builder.call(builder.lower(builder.use("to_obj")), builder.use("s"))),
        flag(builder.call(builder.lower(builder.use("is_str")), builder.use("ob"))),
        flag(
            builder.call(
                builder.lower(builder.use("is_str")),
                builder.call(java_lowered("null_of"), builder.record(entry("ty", builder.lower(builder.use("obj_t"))))),
            )
        ),
        builder.call_method(
            output,
            "print",
            builder.module_builder.operator_add(
                builder.call(builder.lower(builder.use("to_str")), builder.use("ob")),
                builder.module_builder.as_(builder.string("\n"), java_lowered("string")),
            ),
        ),
        builder.let(
            "r", typed(builder.record(entry("x", int_of(1)), entry("y", int_of(2))), builder.use("record_point_type"))
        ),
        builder.let(
            "r2", typed(builder.record(entry("x", int_of(1)), entry("y", int_of(2))), builder.use("record_point_type"))
        ),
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
                builder.module_builder.as_(builder.string("[x=1, y=2]"), java_lowered("string")),
            )
        ),
        builder.module_builder.set(builder.field(builder.use("r"), "x"), int_of(10)),
        flag(builder.module_builder.operator_ne(builder.use("r"), builder.use("r2"))),
        println(
            builder.module_builder.operator_add(
                builder.field(builder.use("r"), "x"), builder.field(builder.use("r"), "y")
            )
        ),
        builder.module_builder.try_catch_finally(
            builder.call(builder.lower(builder.use("boom")), int_of(7)),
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
        builder.let("pt", builder.call(builder.lower(builder.use("new_point")), builder.tuple(int_of(3), int_of(4)))),
        builder.module_builder.set(builder.field(builder.use("pt"), "x"), int_of(5)),
        println(
            builder.module_builder.operator_add(
                builder.field(builder.use("pt"), "x"), builder.field(builder.use("pt"), "y")
            )
        ),
        builder.let("sh", builder.call(builder.lower(builder.use("circle")), int_of(9))),
        builder.match_of(
            builder.use("sh"), "c", None, entry("circle", println(builder.use("c"))), entry("empty", println(int_of(0)))
        ),
        builder.let("sh2", builder.call(builder.lower(builder.use("empty")), builder.tuple())),
        builder.match_of(
            builder.use("sh2"),
            "c",
            None,
            entry("circle", println(builder.use("c"))),
            entry("empty", println(int_of(0))),
        ),
        builder.let(
            "cnt", typed(builder.call(builder.lower(builder.use("new_counter")), int_of(10)), builder.use("counter_t"))
        ),
        println(builder.call_method(builder.use("cnt"), "add", int_of(5))),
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
