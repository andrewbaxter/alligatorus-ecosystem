"""java_jar_test.atz (`run`): a program on the java target over the fixture jar tests/jvm/jar_fixture.jar (sources in
tests/jvm/jar_fixture/) imported with `java.jar` (its classes by field access on the jar constant:
`deps."fixture/Base".type`, `deps."fixture/Base".new."(I)V"`, `deps."fixture/Base".static.twice`): a static call, a
constructor by descriptor, overloads by their qualified keys, an instance field and static field read, a static `final`
field, an interface call through `cast`, virtual dispatch through a static factory, `is` of the subclass, the subclass's
own and inherited members through its own view (and through a `cast` to the base), the declared exception caught with
its field read, the interface's static method (`deps."fixture/Greeter".static.of`, an `InterfaceMethodref`) and static
constant (`VERSION`), a hand-declared `java.static_iface_fn` (`java/util/List.of`, its result's `size()` through
`members` on a `host_interface`), then the URL `java.maven_url` formats (a group's dots become path separators;
`java.maven` over the same coordinates and a hex digest is bound, never opened: no network); each result printed through
`System.out`, the module's app the jar (tests/jvm/java_jar_test.att runs it; the fixture's classes and resources ride in
it). java_jar_app_test.atz (`app`): one line printed, the app built for tests/jvm/java_jar_app_test.att, whose check
lists the fat jar (the fixture's resources, no directories, one manifest) and runs it. java_jar_fail_overload.atz
(`overload`): a plain-name lookup of an overloaded method, a compile error (tests/jvm/java_jar_fail_overload.att).
java_jar_fail_protected.atz (`protected`): a protected method of the fixture reached by its qualified key, a compile
error: only public members are imported (tests/jvm/java_jar_fail_protected.att). java_jar_fail_duplicate.atz
(`duplicate`): the fixture imported as two jar values, both reached, so the app has every path twice: a compile error
(tests/jvm/java_jar_fail_duplicate.att)."""

import pathlib

from .. import target_builder
from ..compress.test_utilities import hex_bytes
from ..source_builder import entry
from . import java

JAR = pathlib.Path(__file__).resolve().parents[2] / "tests" / "jvm" / "jar_fixture.jar"
RUN = "run"
APP = "app"
OVERLOAD = "overload"
PROTECTED = "protected"
DUPLICATE = "duplicate"
COORDINATES = [entry("group", "org.example.lib"), entry("artifact", "thing"), entry("version", "1.2.3")]
DIGEST = "00112233445566778899aabbccddeeffAABBCCDDEEFF00112233445566778899"
MAVEN_URL = "https://repo1.maven.org/maven2/org/example/lib/thing/1.2.3/thing-1.2.3.jar"


def module(builder, kind):
    def java_field(*path):
        return builder.field(builder.use("java"), *path)

    def java_lowered(*path):
        return builder.lower(builder.field(builder.use("java"), *path))

    def function_type(parameters, return_type):
        return builder.call(
            java_field("function"),
            builder.record(entry("parameters", builder.tuple(*parameters)), entry("return_type", return_type)),
        )

    def int_of(number):
        return builder.module_builder.as_(builder.number(number), java_lowered("int"))

    def string_of(text):
        return builder.module_builder.as_(builder.string(text), java_lowered("string"))

    def class_type(name):
        return builder.field(builder.use("dependencies"), name, "type")

    def new(name, descriptor):
        return builder.field(builder.use("dependencies"), name, "new", descriptor)

    def static(name, key, dependencies="dependencies"):
        return builder.field(builder.use(dependencies), name, "static", key)

    def jar_value(*names):
        """The jar value of the fixture, lowered; with `names`, a record of that many jar values of it (each its own
        `java.jar` of the bytes) by those names."""
        jar = lambda: builder.call(  # noqa: E731
            builder.field(builder.use("java"), "jar"), builder.record(entry("bytes", builder.use("jar_bytes")))
        )
        return builder.lower(
            builder.sequence(
                builder.let("java", builder.import_local("java", java.FILE)),
                builder.let("jar_bytes", hex_bytes(builder, JAR.read_bytes())),
                builder.return_(
                    builder.module_builder.try_catch_finally(
                        builder.record(*[entry(name, jar()) for name in names]) if names else jar(),
                        (
                            "__jar_error",
                            builder.field(builder.use("java"), "jar_error"),
                            builder.module_builder.panic(
                                builder.concatenate(
                                    builder.string("jar: "),
                                    builder.call(
                                        builder.field(builder.use("java"), "jar_error_text"), builder.use("__jar_error")
                                    ),
                                )
                            ),
                        ),
                        None,
                    )
                ),
            )
        )

    def coords(*fields):
        return builder.record(*[entry(key, builder.string(value)) for key, value in COORDINATES], *fields)

    top = [
        builder.let("java", builder.import_local("java", java.FILE)),
        builder.let("java_module", builder.call(java_field("new"), builder.tuple())),
        builder.let(
            "print_stream_type",
            builder.call(
                java_field("host_class"), builder.record(entry("name", builder.string("java/io/PrintStream")))
            ),
        ),
        builder.call(
            java_field("members"),
            builder.record(
                entry("object", builder.use("print_stream_type")),
                entry(
                    "methods",
                    builder.record(
                        entry("println", function_type([java_field("int")], java_field("void"))),
                        entry("print", function_type([java_field("string")], java_field("void"))),
                    ),
                ),
                entry("fields", builder.record()),
            ),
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
        # the jar value is a constant of its own type: the host function runs in a lowered block (with its own import
        # of the target); a malformed archive would panic with its error text; its fields are the class views
        *(
            [
                builder.let("jars", jar_value("first", "second")),
                builder.let("dependencies", builder.field(builder.use("jars"), "first")),
            ]
            if kind == DUPLICATE
            else [builder.let("dependencies", jar_value())]
        ),
        builder.let("base_type", class_type("fixture/Base")),
        builder.let("new_base", new("fixture/Base", "(I)V")),
        builder.let("twice", static("fixture/Base", "twice")),
        builder.let("make", static("fixture/Base", "make")),
        builder.let("total", static("fixture/Base", "TOTAL")),
        builder.let("name", static("fixture/Base", "NAME")),
        builder.let("greeter_type", class_type("fixture/Greeter")),
        builder.let("sub_type", class_type("fixture/Sub")),
        builder.let("new_sub", new("fixture/Sub", "(I)V")),
        builder.let("fixture_exception_type", class_type("fixture/FixtureException")),
        builder.let("greeter_of", static("fixture/Greeter", "of")),
        builder.let("version", static("fixture/Greeter", "VERSION")),
        builder.let(
            "list_type",
            builder.call(java_field("host_interface"), builder.record(entry("name", builder.string("java/util/List")))),
        ),
        builder.call(
            java_field("members"),
            builder.record(
                entry("object", builder.use("list_type")),
                entry("methods", builder.record(entry("size", function_type([], java_field("int"))))),
                entry("fields", builder.record()),
            ),
        ),
        builder.let(
            "list_of",
            builder.call(
                java_field("static_interface_function"),
                builder.record(
                    entry("owner", builder.string("java/util/List")),
                    entry("name", builder.string("of")),
                    entry("type", function_type([], builder.use("list_type"))),
                ),
            ),
        ),
        builder.let(
            "to_greeter", builder.call(java_field("cast"), builder.record(entry("type", builder.use("greeter_type"))))
        ),
        builder.let(
            "to_base", builder.call(java_field("cast"), builder.record(entry("type", builder.use("base_type"))))
        ),
        builder.let(
            "is_subclass", builder.call(java_field("is"), builder.record(entry("type", builder.use("sub_type"))))
        ),
        builder.let("url", builder.call(java_field("maven_url"), coords())),
        builder.let("spec", builder.call(java_field("maven"), coords(entry("sha256", builder.string(DIGEST))))),
    ]
    if kind == DUPLICATE:
        top.append(builder.let("duplicate_dependencies", builder.field(builder.use("jars"), "second")))
        top.append(builder.let("duplicate_twice", static("fixture/Base", "twice", "duplicate_dependencies")))
    output = builder.use("output")

    def println(value):
        return builder.call_method(output, "println", value)

    def print_line(value):
        return builder.call_method(output, "print", builder.module_builder.operator_add(value, string_of("\n")))

    def flag(condition):
        return println(builder.if_else(condition, int_of(1), int_of(0)))

    base = builder.use("base")
    if kind == RUN:
        body = [
            builder.let("output", builder.lower(builder.use("out"))),
            println(builder.call(builder.lower(builder.use("twice")), int_of(21))),
            builder.let("base", builder.call(builder.lower(builder.use("new_base")), int_of(5))),
            println(builder.call_method(base, "add(I)I", int_of(3))),
            println(builder.call_method(base, "add(II)I", builder.tuple(int_of(1), int_of(2)))),
            println(builder.field(base, "count")),
            println(builder.lower(builder.use("total"))),
            print_line(builder.lower(builder.use("name"))),
            print_line(builder.call_method(base, "greet", string_of("z"))),
            builder.let(
                "greeter",
                builder.call(
                    builder.lower(builder.use("to_greeter")),
                    builder.call(builder.lower(builder.use("make")), int_of(1)),
                ),
            ),
            print_line(builder.call_method(builder.use("greeter"), "greet", string_of("x"))),
            builder.let("second_base", builder.call(builder.lower(builder.use("make")), int_of(2))),
            print_line(builder.call_method(builder.use("second_base"), "greet", string_of("y"))),
            flag(builder.call(builder.lower(builder.use("is_subclass")), builder.use("second_base"))),
            builder.let("sub", builder.call(builder.lower(builder.use("new_sub")), int_of(3))),
            print_line(builder.call_method(builder.use("sub"), "greet", string_of("q"))),
            println(
                builder.call_method(
                    builder.call(builder.lower(builder.use("to_base")), builder.use("sub")), "add(I)I", int_of(4)
                )
            ),
            println(builder.call_method(builder.use("sub"), "add(II)I", builder.tuple(int_of(1), int_of(1)))),
            println(builder.field(builder.use("sub"), "count")),
            builder.module_builder.try_catch_finally(
                builder.call_method(base, "fail", int_of(1)),
                (
                    "exception",
                    builder.lower(builder.use("fixture_exception_type")),
                    println(builder.field(builder.use("exception"), "code")),
                ),
                None,
            ),
            print_line(
                builder.call_method(
                    builder.call(builder.lower(builder.use("greeter_of")), string_of("hey ")), "greet", string_of("w")
                )
            ),
            println(builder.lower(builder.use("version"))),
            println(
                builder.call_method(
                    builder.call(builder.lower(builder.use("list_of")), builder.tuple()), "size", builder.tuple()
                )
            ),
            print_line(builder.module_builder.as_(builder.lower(builder.use("url")), java_lowered("string"))),
        ]
    elif kind == APP:
        body = [
            builder.let("output", builder.lower(builder.use("out"))),
            print_line(
                builder.call_method(
                    builder.call(builder.lower(builder.use("new_base")), int_of(5)), "greet", string_of("jar")
                )
            ),
        ]
    elif kind == DUPLICATE:
        body = [
            builder.let("output", builder.lower(builder.use("out"))),
            println(builder.call(builder.lower(builder.use("twice")), int_of(1))),
            println(builder.call(builder.lower(builder.use("duplicate_twice")), int_of(2))),
        ]
    elif kind == PROTECTED:
        body = [
            builder.let("output", builder.lower(builder.use("out"))),
            builder.let("base", builder.call(builder.lower(builder.use("new_base")), int_of(5))),
            println(builder.call_method(base, "protectedTwice()I", builder.tuple())),
        ]
    else:
        assert kind == OVERLOAD
        body = [
            builder.let("output", builder.lower(builder.use("out"))),
            builder.let("base", builder.call(builder.lower(builder.use("new_base")), int_of(5))),
            println(builder.call_method(base, "add", int_of(3))),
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
