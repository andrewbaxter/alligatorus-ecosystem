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
        """`java.function{parameters, return_type}`, or `java.function_throws{parameters, return_type, throws}` with a
        `throws=` type."""
        fields = [entry("parameters", builder.tuple(*parameters)), entry("return_type", return_type)] + [
            entry(key, value) for key, value in throws.items()
        ]
        return builder.call(java_field("function_throws" if throws else "function"), builder.record(*fields))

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
                    java_field("function_declare"),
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
                    java_field("function_implementation"),
                    builder.record(entry("dependency", builder.use(name)), entry("body", builder.stage(body))),
                ),
            ),
        ]

    top = [
        builder.let("java", builder.import_local("java", java.FILE)),
        builder.let("java_module", builder.call(java_field("new"), builder.tuple())),
        builder.let("print_stream_type", host("java/io/PrintStream")),
        members(
            builder.use("print_stream_type"),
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
                    entry("type", builder.use("print_stream_type")),
                ),
            ),
        ),
        builder.let("number_format_exception_type", host("java/lang/NumberFormatException")),
        builder.let("object_type", host("java/lang/Object")),
        members(builder.use("object_type"), [("toString", function_type([], java_field("string")))]),
        builder.let("java_string_type", host("java/lang/String")),
        members(
            builder.use("java_string_type"), [("endsWith", function_type([java_field("string")], java_field("bool")))]
        ),
        builder.let(
            "to_jstr", builder.call(java_field("cast"), builder.record(entry("type", builder.use("java_string_type"))))
        ),
        # a record, an exception, a host interface over a host constructor, host instance fields, a union, an impl
        builder.let(
            "record_point_type",
            builder.call(java_field("record_declare"), builder.record(entry("name", builder.string("Pt")))),
        ),
        builder.call(
            java_field("record_implementation"),
            builder.record(
                entry("record", builder.use("record_point_type")),
                entry("fields", builder.record(entry("x", java_field("int")), entry("y", java_field("int")))),
            ),
        ),
        builder.let(
            "my_error_type",
            builder.call(java_field("exception_declare"), builder.record(entry("name", builder.string("MyErr")))),
        ),
        builder.call(
            java_field("exception_implementation"),
            builder.record(
                entry("exception", builder.use("my_error_type")),
                entry("fields", builder.record(entry("code", java_field("int")))),
            ),
        ),
        builder.let("list_type", host("java/util/List", "host_interface")),
        members(
            builder.use("list_type"),
            [
                ("add", function_type([builder.use("object_type")], java_field("bool"))),
                ("size", function_type([], java_field("int"))),
            ],
        ),
        builder.let("array_list_type", host("java/util/ArrayList")),
        builder.let(
            "new_array_list",
            builder.call(
                java_field("host_new"),
                builder.record(entry("class", builder.use("array_list_type")), entry("parameters", builder.tuple())),
            ),
        ),
        builder.let(
            "to_list", builder.call(java_field("cast"), builder.record(entry("type", builder.use("list_type"))))
        ),
        builder.let("point_type", host("java/awt/Point")),
        members(builder.use("point_type"), [], [("x", java_field("int")), ("y", java_field("int"))]),
        builder.let(
            "new_point",
            builder.call(
                java_field("host_new"),
                builder.record(
                    entry("class", builder.use("point_type")),
                    entry("parameters", builder.tuple(java_field("int"), java_field("int"))),
                ),
            ),
        ),
        builder.let(
            "shape_type",
            builder.call(java_field("tagged_declare"), builder.record(entry("name", builder.string("Shape")))),
        ),
        builder.call(
            java_field("tagged_implementation"),
            builder.record(
                entry("type", builder.use("shape_type")),
                entry(
                    "variants", builder.record(entry("circle", java_field("int")), entry("empty", java_field("unit")))
                ),
            ),
        ),
        builder.let(
            "circle",
            builder.call(
                java_field("variant"),
                builder.record(entry("type", builder.use("shape_type")), entry("key", builder.string("circle"))),
            ),
        ),
        builder.let(
            "empty",
            builder.call(
                java_field("variant"),
                builder.record(entry("type", builder.use("shape_type")), entry("key", builder.string("empty"))),
            ),
        ),
        builder.let(
            "counter_type", builder.call(java_field("object"), builder.record(entry("name", builder.string("Counter"))))
        ),
        members(builder.use("counter_type"), [("add", function_type([java_field("int")], java_field("int")))]),
        builder.let(
            "counter_implementation",
            builder.call(
                java_field("implementation"),
                builder.record(
                    entry("name", builder.string("CounterImpl")),
                    entry("object", builder.use("counter_type")),
                    entry("inner", java_field("int")),
                    entry(
                        "methods",
                        builder.record(
                            entry(
                                "add",
                                builder.record(
                                    entry("parameters", builder.tuple(builder.string("amount"))),
                                    entry(
                                        "body",
                                        builder.stage(
                                            builder.module_builder.operator_add(
                                                builder.use("inner"), builder.use("amount")
                                            )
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
            builder.call(
                java_field("implementation_new"), builder.record(entry("type", builder.use("counter_implementation")))
            ),
        ),
        builder.let(
            "parse_int",
            builder.call(
                java_field("static_function"),
                builder.record(
                    entry("owner", builder.string("java/lang/Integer")),
                    entry("name", builder.string("parseInt")),
                    entry(
                        "type",
                        function_type(
                            [java_field("string")],
                            java_field("int"),
                            throws=builder.use("number_format_exception_type"),
                        ),
                    ),
                ),
            ),
        ),
        builder.let(
            "int_array_new", builder.call(java_field("array_new"), builder.record(entry("element", java_field("int"))))
        ),
        builder.let(
            "to_object", builder.call(java_field("cast"), builder.record(entry("type", builder.use("object_type"))))
        ),
        builder.let("to_string", builder.call(java_field("cast"), builder.record(entry("type", java_field("string"))))),
        builder.let("is_string", builder.call(java_field("is"), builder.record(entry("type", java_field("string"))))),
        # factorial(number): number <= 1 ? 1 : number * factorial(number - 1)
        *function_declaration(
            "factorial",
            [builder.string("number")],
            function_type([java_field("int")], java_field("int")),
            builder.sequence(
                builder.return_(
                    builder.if_else(
                        builder.module_builder.operator_le(builder.use("number"), int_of(1)),
                        int_of(1),
                        builder.module_builder.operator_mul(
                            builder.use("number"),
                            builder.call(
                                builder.lower(builder.use("factorial")),
                                builder.module_builder.operator_sub(builder.use("number"), int_of(1)),
                            ),
                        ),
                    )
                )
            ),
        ),
        # apply(function, argument): function(argument), the function a value
        *function_declaration(
            "apply",
            [builder.string("function"), builder.string("argument")],
            function_type(
                [function_type([java_field("int")], java_field("int")), java_field("int")], java_field("int")
            ),
            builder.sequence(builder.return_(builder.call(builder.use("function"), builder.use("argument")))),
        ),
        # parse_or(text): parseInt, its exception caught and thrown again
        *function_declaration(
            "parse_or",
            [builder.string("text")],
            function_type(
                [java_field("string")], java_field("int"), throws=builder.use("number_format_exception_type")
            ),
            builder.sequence(
                builder.return_(
                    builder.module_builder.try_catch_finally(
                        builder.call(builder.lower(builder.use("parse_int")), builder.use("text")),
                        (
                            "exception",
                            builder.lower(builder.use("number_format_exception_type")),
                            builder.call(java_lowered("throw"), builder.use("exception")),
                        ),
                        None,
                    )
                )
            ),
        ),
        # boom(code): throws MyErr{code: code}
        *function_declaration(
            "boom",
            [builder.string("code")],
            function_type([java_field("int")], java_field("void"), throws=builder.use("my_error_type")),
            builder.sequence(
                builder.call(
                    java_lowered("throw"),
                    typed(builder.record(entry("code", builder.use("code"))), builder.use("my_error_type")),
                )
            ),
        ),
    ]
    output = builder.use("output")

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
        builder.let("output", builder.lower(builder.use("out"))),
        println(builder.module_builder.operator_add(int_of(40), int_of(2))),
        println(builder.call(builder.lower(builder.use("factorial")), int_of(5))),
        println(
            builder.call(
                builder.lower(builder.use("apply")), builder.tuple(builder.lower(builder.use("factorial")), int_of(4))
            )
        ),
        builder.let("lowered_factorial", builder.lower(builder.use("factorial"))),
        println(builder.call(builder.use("lowered_factorial"), int_of(3))),
        builder.module_builder.try_catch_finally(
            println(
                builder.call(
                    builder.lower(builder.use("parse_or")),
                    builder.module_builder.as_(builder.string("12"), java_lowered("string")),
                )
            ),
            ("exception", builder.lower(builder.use("number_format_exception_type")), print_("nfe\n")),
            None,
        ),
        builder.module_builder.try_catch_finally(
            println(
                builder.call(
                    builder.lower(builder.use("parse_or")),
                    builder.module_builder.as_(builder.string("zz"), java_lowered("string")),
                )
            ),
            ("exception", builder.lower(builder.use("number_format_exception_type")), print_("caught\n")),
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
        println(builder.field(builder.use("arguments"), "length")),
        builder.let("array", builder.call(builder.lower(builder.use("int_array_new")), int_of(3))),
        builder.module_builder.set(builder.call_method(builder.use("array"), "at", int_of(0)), int_of(1)),
        builder.module_builder.set(builder.call_method(builder.use("array"), "at", int_of(1)), int_of(2)),
        builder.module_builder.set(builder.call_method(builder.use("array"), "at", int_of(2)), int_of(3)),
        println(
            builder.module_builder.operator_add(
                builder.module_builder.operator_add(
                    builder.call_method(builder.use("array"), "at", int_of(0)),
                    builder.call_method(builder.use("array"), "at", int_of(1)),
                ),
                builder.call_method(builder.use("array"), "at", int_of(2)),
            )
        ),
        println(builder.field(builder.use("array"), "length")),
        builder.let("character", builder.module_builder.as_(builder.number(65), java_lowered("char"))),
        builder.let(
            "next_character",
            builder.module_builder.operator_add(
                builder.use("character"), builder.module_builder.as_(builder.number(1), java_lowered("char"))
            ),
        ),
        println(builder.use("next_character")),
        builder.let("text", builder.module_builder.as_(builder.string("hi"), java_lowered("string"))),
        builder.let("object_value", builder.call(builder.lower(builder.use("to_object")), builder.use("text"))),
        flag(builder.call(builder.lower(builder.use("is_string")), builder.use("object_value"))),
        flag(
            builder.call(
                builder.lower(builder.use("is_string")),
                builder.call(
                    java_lowered("null_of"), builder.record(entry("type", builder.lower(builder.use("object_type"))))
                ),
            )
        ),
        builder.call_method(
            output,
            "print",
            builder.module_builder.operator_add(
                builder.call(builder.lower(builder.use("to_string")), builder.use("object_value")),
                builder.module_builder.as_(builder.string("\n"), java_lowered("string")),
            ),
        ),
        builder.let(
            "record_point",
            typed(builder.record(entry("x", int_of(1)), entry("y", int_of(2))), builder.use("record_point_type")),
        ),
        builder.let(
            "same_record_point",
            typed(builder.record(entry("x", int_of(1)), entry("y", int_of(2))), builder.use("record_point_type")),
        ),
        flag(builder.module_builder.operator_eq(builder.use("record_point"), builder.use("same_record_point"))),
        builder.let(
            "record_string",
            builder.call_method(
                builder.call(builder.lower(builder.use("to_object")), builder.use("record_point")),
                "toString",
                builder.tuple(),
            ),
        ),
        flag(
            builder.call_method(
                builder.call(
                    builder.lower(builder.use("to_jstr")),
                    builder.call(builder.lower(builder.use("to_object")), builder.use("record_string")),
                ),
                "endsWith",
                builder.module_builder.as_(builder.string("[x=1, y=2]"), java_lowered("string")),
            )
        ),
        builder.module_builder.set(builder.field(builder.use("record_point"), "x"), int_of(10)),
        flag(builder.module_builder.operator_ne(builder.use("record_point"), builder.use("same_record_point"))),
        println(
            builder.module_builder.operator_add(
                builder.field(builder.use("record_point"), "x"), builder.field(builder.use("record_point"), "y")
            )
        ),
        builder.module_builder.try_catch_finally(
            builder.call(builder.lower(builder.use("boom")), int_of(7)),
            (
                "exception",
                builder.lower(builder.use("my_error_type")),
                println(builder.field(builder.use("exception"), "code")),
            ),
            None,
        ),
        builder.let(
            "list",
            builder.call(
                builder.lower(builder.use("to_list")),
                builder.call(builder.lower(builder.use("new_array_list")), builder.tuple()),
            ),
        ),
        flag(
            builder.call_method(
                builder.use("list"), "add", builder.call(builder.lower(builder.use("to_object")), builder.use("text"))
            )
        ),
        flag(
            builder.call_method(
                builder.use("list"),
                "add",
                builder.call(builder.lower(builder.use("to_object")), builder.use("record_point")),
            )
        ),
        println(builder.call_method(builder.use("list"), "size", builder.tuple())),
        builder.let(
            "point", builder.call(builder.lower(builder.use("new_point")), builder.tuple(int_of(3), int_of(4)))
        ),
        builder.module_builder.set(builder.field(builder.use("point"), "x"), int_of(5)),
        println(
            builder.module_builder.operator_add(
                builder.field(builder.use("point"), "x"), builder.field(builder.use("point"), "y")
            )
        ),
        builder.let("shape", builder.call(builder.lower(builder.use("circle")), int_of(9))),
        builder.match_of(
            builder.use("shape"),
            "radius",
            None,
            entry("circle", println(builder.use("radius"))),
            entry("empty", println(int_of(0))),
        ),
        builder.let("empty_shape", builder.call(builder.lower(builder.use("empty")), builder.tuple())),
        builder.match_of(
            builder.use("empty_shape"),
            "radius",
            None,
            entry("circle", println(builder.use("radius"))),
            entry("empty", println(int_of(0))),
        ),
        builder.let(
            "counter",
            typed(builder.call(builder.lower(builder.use("new_counter")), int_of(10)), builder.use("counter_type")),
        ),
        println(builder.call_method(builder.use("counter"), "add", int_of(5))),
    ]
    top.append(
        target_builder.module_must(
            builder, builder.call_method(builder.use("java_module"), "run", builder.stage(builder.sequence(*body)))
        )
    )
    top.append(
        builder.return_(
            target_builder.module_must(builder, builder.call_method(builder.use("java_module"), "app", builder.tuple()))
        )
    )
    return top
