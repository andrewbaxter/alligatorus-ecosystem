"""java-jar-test.atz (`run`): a program on the java target over the fixture jar tests/jvm/jar-fixture.jar (sources in
tests/jvm/jar-fixture/) imported with `java.jar` (its classes by field access on the jar constant: `deps."fix/Base".type`,
`deps."fix/Base".new."(I)V"`, `deps."fix/Base".static.twice`): a static call, a constructor by descriptor, overloads by
their qualified keys, an instance field and static field read, a static `final` field, an interface call through `cast`,
virtual dispatch through a static factory, `is` of the subclass, the subclass's own and inherited members through its
own view (and through a `cast` to the base), the declared exception caught with its field read, the interface's
static method (`deps."fix/Greeter".static.of`, an `InterfaceMethodref`) and static constant (`VERSION`), a hand-declared
`java.static_iface_fn` (`java/util/List.of`, its result's `size()` through `members` on a `host_interface`), then the
URL `java.maven_url` formats (a group's dots become path separators; `java.maven` over the same coordinates and a hex
digest is bound, never opened: no network); each result printed through `System.out`, the module's app the jar
(tests/jvm/java-jar-test.att runs it; the fixture's classes and resources ride in it). java-jar-app-test.atz (`app`):
one line printed, the app built for tests/jvm/java-jar-app-test.att, whose check lists the fat jar (the fixture's
resources, no directories, one manifest) and runs it. java-jar-fail-overload.atz (`overload`): a plain-name lookup of
an overloaded method, a compile error (tests/jvm/java-jar-fail-overload.att). java-jar-fail-protected.atz
(`protected`): a protected method of the fixture reached by its qualified key, a compile error: only public members
are imported (tests/jvm/java-jar-fail-protected.att). java-jar-fail-dup.atz (`dup`): the
fixture imported as two jar values, both reached, so the app has every path twice: a compile error
(tests/jvm/java-jar-fail-dup.att)."""

import pathlib

from .. import target_mb as tm
from ..compress.test_util import hex_bytes
from ..eco_mb import p
from . import java

JAR = pathlib.Path(__file__).resolve().parents[2] / "tests" / "jvm" / "jar-fixture.jar"
RUN = "run"
APP = "app"
OVERLOAD = "overload"
PROTECTED = "protected"
DUP = "dup"
COORDS = [p("group", "org.example.lib"), p("artifact", "thing"), p("version", "1.2.3")]
DIGEST = "00112233445566778899aabbccddeeffAABBCCDDEEFF00112233445566778899"
MAVEN_URL = "https://repo1.maven.org/maven2/org/example/lib/thing/1.2.3/thing-1.2.3.jar"


def module(e, kind):
    jv = lambda *fs: e.fld(e.v("java"), *fs)  # noqa: E731
    lo = lambda *fs: e.lower(e.fld(e.v("java"), *fs))  # noqa: E731

    def fn_t(params, ret):
        return e.call(jv("fn"), e.rec(p("params", e.tup(*params)), p("ret", ret)))

    def i(n):
        return e.mb.as_(e.n(n), lo("int"))

    def s(text):
        return e.mb.as_(e.s(text), lo("string"))

    def cls(name):
        return e.fld(e.v("deps"), name, "type")

    def new(name, desc):
        return e.fld(e.v("deps"), name, "new", desc)

    def static(name, key, deps="deps"):
        return e.fld(e.v(deps), name, "static", key)

    def jar_value():
        return e.lower(
            e.seq(
                e.let("jh", e.import_local("jh", java.FILE)),
                e.ret(
                    e.mb.try_catch_finally(
                        e.call(e.fld(e.v("jh"), "jar"), e.rec(p("bytes", hex_bytes(e, JAR.read_bytes())))),
                        (
                            "__je",
                            e.fld(e.v("jh"), "jar_error"),
                            e.mb.panic(e.cat(e.s("jar: "), e.call(e.fld(e.v("jh"), "jar_error_text"), e.v("__je")))),
                        ),
                        None,
                    )
                ),
            )
        )

    def coords(*fields):
        return e.rec(*[p(k, e.s(v)) for k, v in COORDS], *fields)

    top = [
        e.let("java", e.import_local("java", java.FILE)),
        e.let("m", e.call(jv("new"), e.tup())),
        e.let("out_t", e.call(jv("host_class"), e.rec(p("name", e.s("java/io/PrintStream"))))),
        e.call(
            jv("members"),
            e.rec(
                p("object", e.v("out_t")),
                p(
                    "methods",
                    e.rec(p("println", fn_t([jv("int")], jv("void"))), p("print", fn_t([jv("string")], jv("void")))),
                ),
                p("fields", e.rec()),
            ),
        ),
        e.let(
            "out",
            e.call(
                jv("static_field"),
                e.rec(p("owner", e.s("java/lang/System")), p("name", e.s("out")), p("ty", e.v("out_t"))),
            ),
        ),
        # the jar value is a constant of its own type: the host function runs in a lowered block (with its own import
        # of the target); a malformed archive would panic with its error text; its fields are the class views
        e.let("deps", jar_value()),
        e.let("base_t", cls("fix/Base")),
        e.let("new_base", new("fix/Base", "(I)V")),
        e.let("twice", static("fix/Base", "twice")),
        e.let("make", static("fix/Base", "make")),
        e.let("total", static("fix/Base", "TOTAL")),
        e.let("name", static("fix/Base", "NAME")),
        e.let("greeter_t", cls("fix/Greeter")),
        e.let("sub_t", cls("fix/Sub")),
        e.let("new_sub", new("fix/Sub", "(I)V")),
        e.let("exc_t", cls("fix/FixException")),
        e.let("greeter_of", static("fix/Greeter", "of")),
        e.let("version", static("fix/Greeter", "VERSION")),
        e.let("list_t", e.call(jv("host_interface"), e.rec(p("name", e.s("java/util/List"))))),
        e.call(
            jv("members"),
            e.rec(
                p("object", e.v("list_t")), p("methods", e.rec(p("size", fn_t([], jv("int"))))), p("fields", e.rec())
            ),
        ),
        e.let(
            "list_of",
            e.call(
                jv("static_iface_fn"),
                e.rec(p("owner", e.s("java/util/List")), p("name", e.s("of")), p("ty", fn_t([], e.v("list_t")))),
            ),
        ),
        e.let("to_greeter", e.call(jv("cast"), e.rec(p("ty", e.v("greeter_t"))))),
        e.let("to_base", e.call(jv("cast"), e.rec(p("ty", e.v("base_t"))))),
        e.let("is_sub", e.call(jv("is"), e.rec(p("ty", e.v("sub_t"))))),
        e.let("url", e.call(jv("maven_url"), coords())),
        e.let("spec", e.call(jv("maven"), coords(p("sha256", e.s(DIGEST))))),
    ]
    if kind == DUP:
        top.append(e.let("deps2", jar_value()))
        top.append(e.let("twice2", static("fix/Base", "twice", "deps2")))
    o = e.v("o")

    def println(v):
        return e.call_m(o, "println", v)

    def print_line(v):
        return e.call_m(o, "print", e.mb.operator_add(v, s("\n")))

    def flag(b):
        return println(e.if_else(b, i(1), i(0)))

    b = e.v("b")
    if kind == RUN:
        body = [
            e.let("o", e.lower(e.v("out"))),
            println(e.call(e.lower(e.v("twice")), i(21))),
            e.let("b", e.call(e.lower(e.v("new_base")), i(5))),
            println(e.call_m(b, "add(I)I", i(3))),
            println(e.call_m(b, "add(II)I", e.tup(i(1), i(2)))),
            println(e.fld(b, "count")),
            println(e.lower(e.v("total"))),
            print_line(e.lower(e.v("name"))),
            print_line(e.call_m(b, "greet", s("z"))),
            e.let("g", e.call(e.lower(e.v("to_greeter")), e.call(e.lower(e.v("make")), i(1)))),
            print_line(e.call_m(e.v("g"), "greet", s("x"))),
            e.let("b2", e.call(e.lower(e.v("make")), i(2))),
            print_line(e.call_m(e.v("b2"), "greet", s("y"))),
            flag(e.call(e.lower(e.v("is_sub")), e.v("b2"))),
            e.let("sb", e.call(e.lower(e.v("new_sub")), i(3))),
            print_line(e.call_m(e.v("sb"), "greet", s("q"))),
            println(e.call_m(e.call(e.lower(e.v("to_base")), e.v("sb")), "add(I)I", i(4))),
            println(e.call_m(e.v("sb"), "add(II)I", e.tup(i(1), i(1)))),
            println(e.fld(e.v("sb"), "count")),
            e.mb.try_catch_finally(
                e.call_m(b, "fail", i(1)),
                ("ex", e.lower(e.v("exc_t")), println(e.fld(e.v("ex"), "code"))),
                None,
            ),
            print_line(e.call_m(e.call(e.lower(e.v("greeter_of")), s("hey ")), "greet", s("w"))),
            println(e.lower(e.v("version"))),
            println(e.call_m(e.call(e.lower(e.v("list_of")), e.tup()), "size", e.tup())),
            print_line(e.mb.as_(e.lower(e.v("url")), lo("string"))),
        ]
    elif kind == APP:
        body = [
            e.let("o", e.lower(e.v("out"))),
            print_line(e.call_m(e.call(e.lower(e.v("new_base")), i(5)), "greet", s("jar"))),
        ]
    elif kind == DUP:
        body = [
            e.let("o", e.lower(e.v("out"))),
            println(e.call(e.lower(e.v("twice")), i(1))),
            println(e.call(e.lower(e.v("twice2")), i(2))),
        ]
    elif kind == PROTECTED:
        body = [
            e.let("o", e.lower(e.v("out"))),
            e.let("b", e.call(e.lower(e.v("new_base")), i(5))),
            println(e.call_m(b, "protectedTwice()I", e.tup())),
        ]
    else:
        assert kind == OVERLOAD
        body = [
            e.let("o", e.lower(e.v("out"))),
            e.let("b", e.call(e.lower(e.v("new_base")), i(5))),
            println(e.call_m(b, "add", i(3))),
        ]
    top.append(tm.module_must(e, e.call_m(e.v("m"), "run", e.stage(e.seq(*body)))))
    top.append(e.ret(tm.module_must(e, e.call_m(e.v("m"), "app", e.tup()))))
    return top
