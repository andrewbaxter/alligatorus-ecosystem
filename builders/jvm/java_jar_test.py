"""java_jar_test.atz (`run`): a program on the java target over the fixture jar tests/jvm/jar_fixture.jar (sources in
tests/jvm/jar_fixture/) imported with `java.jar` (its classes by field access on the jar constant:
`deps."fix/Base".type`, `deps."fix/Base".new."(I)V"`, `deps."fix/Base".static.twice`): a static call, a constructor by
descriptor, overloads by their qualified keys, an instance field and static field read, a static `final` field, an
interface call through `cast`, virtual dispatch through a static factory, `is` of the subclass, the subclass's own and
inherited members through its own view (and through a `cast` to the base), the declared exception caught with its field
read, the interface's static method (`deps."fix/Greeter".static.of`, an `InterfaceMethodref`) and static constant
(`VERSION`), a hand-declared `java.static_iface_fn` (`java/util/List.of`, its result's `size()` through `members` on a
`host_interface`), then the URL `java.maven_url` formats (a group's dots become path separators; `java.maven` over the
same coordinates and a hex digest is bound, never opened: no network); each result printed through `System.out`, the
module's app the jar (tests/jvm/java_jar_test.att runs it; the fixture's classes and resources ride in it).
java_jar_app_test.atz (`app`): one line printed, the app built for tests/jvm/java_jar_app_test.att, whose check lists
the fat jar (the fixture's resources, no directories, one manifest) and runs it. java_jar_fail_overload.atz
(`overload`): a plain-name lookup of an overloaded method, a compile error (tests/jvm/java_jar_fail_overload.att).
java_jar_fail_protected.atz (`protected`): a protected method of the fixture reached by its qualified key, a compile
error: only public members are imported (tests/jvm/java_jar_fail_protected.att). java_jar_fail_dup.atz (`dup`): the
fixture imported as two jar values, both reached, so the app has every path twice: a compile error
(tests/jvm/java_jar_fail_dup.att)."""

import pathlib

from .. import target_builder
from ..compress.test_util import hex_bytes
from ..source_builder import entry
from . import java

JAR = pathlib.Path(__file__).resolve().parents[2] / "tests" / "jvm" / "jar_fixture.jar"
RUN = "run"
APP = "app"
OVERLOAD = "overload"
PROTECTED = "protected"
DUP = "dup"
COORDS = [entry("group", "org.example.lib"), entry("artifact", "thing"), entry("version", "1.2.3")]
DIGEST = "00112233445566778899aabbccddeeffAABBCCDDEEFF00112233445566778899"
MAVEN_URL = "https://repo1.maven.org/maven2/org/example/lib/thing/1.2.3/thing-1.2.3.jar"


def module(builder, kind):
    jv = lambda *fs: builder.field(builder.use("java"), *fs)  # noqa: E731
    lo = lambda *fs: builder.lower(builder.field(builder.use("java"), *fs))  # noqa: E731

    def fn_t(params, ret):
        return builder.call(jv("fn"), builder.record(entry("parameters", builder.tuple(*params)), entry("ret", ret)))

    def i(n):
        return builder.module_builder.as_(builder.number(n), lo("int"))

    def s(text):
        return builder.module_builder.as_(builder.string(text), lo("string"))

    def cls(name):
        return builder.field(builder.use("deps"), name, "type")

    def new(name, desc):
        return builder.field(builder.use("deps"), name, "new", desc)

    def static(name, key, deps="deps"):
        return builder.field(builder.use(deps), name, "static", key)

    def jar_value():
        return builder.lower(
            builder.sequence(
                builder.let("jh", builder.import_local("jh", java.FILE)),
                builder.return_(
                    builder.module_builder.try_catch_finally(
                        builder.call(
                            builder.field(builder.use("jh"), "jar"),
                            builder.record(entry("bytes", hex_bytes(builder, JAR.read_bytes()))),
                        ),
                        (
                            "__je",
                            builder.field(builder.use("jh"), "jar_error"),
                            builder.module_builder.panic(
                                builder.concatenate(
                                    builder.string("jar: "),
                                    builder.call(
                                        builder.field(builder.use("jh"), "jar_error_text"), builder.use("__je")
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
        return builder.record(*[entry(k, builder.string(v)) for k, v in COORDS], *fields)

    top = [
        builder.let("java", builder.import_local("java", java.FILE)),
        builder.let("m", builder.call(jv("new"), builder.tuple())),
        builder.let(
            "out_t",
            builder.call(jv("host_class"), builder.record(entry("name", builder.string("java/io/PrintStream")))),
        ),
        builder.call(
            jv("members"),
            builder.record(
                entry("object", builder.use("out_t")),
                entry(
                    "methods",
                    builder.record(
                        entry("println", fn_t([jv("int")], jv("void"))),
                        entry("print", fn_t([jv("string")], jv("void"))),
                    ),
                ),
                entry("fields", builder.record()),
            ),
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
        # the jar value is a constant of its own type: the host function runs in a lowered block (with its own import
        # of the target); a malformed archive would panic with its error text; its fields are the class views
        builder.let("deps", jar_value()),
        builder.let("base_t", cls("fix/Base")),
        builder.let("new_base", new("fix/Base", "(I)V")),
        builder.let("twice", static("fix/Base", "twice")),
        builder.let("make", static("fix/Base", "make")),
        builder.let("total", static("fix/Base", "TOTAL")),
        builder.let("name", static("fix/Base", "NAME")),
        builder.let("greeter_t", cls("fix/Greeter")),
        builder.let("sub_t", cls("fix/Sub")),
        builder.let("new_sub", new("fix/Sub", "(I)V")),
        builder.let("exc_t", cls("fix/FixException")),
        builder.let("greeter_of", static("fix/Greeter", "of")),
        builder.let("version", static("fix/Greeter", "VERSION")),
        builder.let(
            "list_t",
            builder.call(jv("host_interface"), builder.record(entry("name", builder.string("java/util/List")))),
        ),
        builder.call(
            jv("members"),
            builder.record(
                entry("object", builder.use("list_t")),
                entry("methods", builder.record(entry("size", fn_t([], jv("int"))))),
                entry("fields", builder.record()),
            ),
        ),
        builder.let(
            "list_of",
            builder.call(
                jv("static_iface_fn"),
                builder.record(
                    entry("owner", builder.string("java/util/List")),
                    entry("name", builder.string("of")),
                    entry("ty", fn_t([], builder.use("list_t"))),
                ),
            ),
        ),
        builder.let("to_greeter", builder.call(jv("cast"), builder.record(entry("ty", builder.use("greeter_t"))))),
        builder.let("to_base", builder.call(jv("cast"), builder.record(entry("ty", builder.use("base_t"))))),
        builder.let("is_sub", builder.call(jv("is"), builder.record(entry("ty", builder.use("sub_t"))))),
        builder.let("url", builder.call(jv("maven_url"), coords())),
        builder.let("spec", builder.call(jv("maven"), coords(entry("sha256", builder.string(DIGEST))))),
    ]
    if kind == DUP:
        top.append(builder.let("deps2", jar_value()))
        top.append(builder.let("twice2", static("fix/Base", "twice", "deps2")))
    o = builder.use("o")

    def println(v):
        return builder.call_method(o, "println", v)

    def print_line(v):
        return builder.call_method(o, "print", builder.module_builder.operator_add(v, s("\n")))

    def flag(b):
        return println(builder.if_else(b, i(1), i(0)))

    b = builder.use("b")
    if kind == RUN:
        body = [
            builder.let("o", builder.lower(builder.use("out"))),
            println(builder.call(builder.lower(builder.use("twice")), i(21))),
            builder.let("b", builder.call(builder.lower(builder.use("new_base")), i(5))),
            println(builder.call_method(b, "add(I)I", i(3))),
            println(builder.call_method(b, "add(II)I", builder.tuple(i(1), i(2)))),
            println(builder.field(b, "count")),
            println(builder.lower(builder.use("total"))),
            print_line(builder.lower(builder.use("name"))),
            print_line(builder.call_method(b, "greet", s("z"))),
            builder.let(
                "g",
                builder.call(
                    builder.lower(builder.use("to_greeter")), builder.call(builder.lower(builder.use("make")), i(1))
                ),
            ),
            print_line(builder.call_method(builder.use("g"), "greet", s("x"))),
            builder.let("b2", builder.call(builder.lower(builder.use("make")), i(2))),
            print_line(builder.call_method(builder.use("b2"), "greet", s("y"))),
            flag(builder.call(builder.lower(builder.use("is_sub")), builder.use("b2"))),
            builder.let("sb", builder.call(builder.lower(builder.use("new_sub")), i(3))),
            print_line(builder.call_method(builder.use("sb"), "greet", s("q"))),
            println(
                builder.call_method(
                    builder.call(builder.lower(builder.use("to_base")), builder.use("sb")), "add(I)I", i(4)
                )
            ),
            println(builder.call_method(builder.use("sb"), "add(II)I", builder.tuple(i(1), i(1)))),
            println(builder.field(builder.use("sb"), "count")),
            builder.module_builder.try_catch_finally(
                builder.call_method(b, "fail", i(1)),
                ("ex", builder.lower(builder.use("exc_t")), println(builder.field(builder.use("ex"), "code"))),
                None,
            ),
            print_line(
                builder.call_method(builder.call(builder.lower(builder.use("greeter_of")), s("hey ")), "greet", s("w"))
            ),
            println(builder.lower(builder.use("version"))),
            println(
                builder.call_method(
                    builder.call(builder.lower(builder.use("list_of")), builder.tuple()), "size", builder.tuple()
                )
            ),
            print_line(builder.module_builder.as_(builder.lower(builder.use("url")), lo("string"))),
        ]
    elif kind == APP:
        body = [
            builder.let("o", builder.lower(builder.use("out"))),
            print_line(
                builder.call_method(builder.call(builder.lower(builder.use("new_base")), i(5)), "greet", s("jar"))
            ),
        ]
    elif kind == DUP:
        body = [
            builder.let("o", builder.lower(builder.use("out"))),
            println(builder.call(builder.lower(builder.use("twice")), i(1))),
            println(builder.call(builder.lower(builder.use("twice2")), i(2))),
        ]
    elif kind == PROTECTED:
        body = [
            builder.let("o", builder.lower(builder.use("out"))),
            builder.let("b", builder.call(builder.lower(builder.use("new_base")), i(5))),
            println(builder.call_method(b, "protectedTwice()I", builder.tuple())),
        ]
    else:
        assert kind == OVERLOAD
        body = [
            builder.let("o", builder.lower(builder.use("out"))),
            builder.let("b", builder.call(builder.lower(builder.use("new_base")), i(5))),
            println(builder.call_method(b, "add", i(3))),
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
