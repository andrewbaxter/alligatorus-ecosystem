"""jvm-jar-test.atz: a class compiled by javac packed as an executable jar (jvm-jar.atz's `app_bytes`), run with
`java -jar` as the module compiles (its output logged), and exported as the module's app (`jar.app`), which
tests/jvm/jvm-jar-test.att runs: the shell line before the archive must leave it a jar. The class name makes the
manifest's `Main-Class` line longer than 72 bytes: `java` finds the class only if the line is continued as the JAR
specification says."""

from ..eco_mb import p
from ..model import inarybay_dynamic
from . import jar
from .test_util import class_bytes, check, exec_

CLASS = "HelloFromAJarWhoseNameMakesTheManifestMainClassLineLongerThanSeventyTwoBytes"
JAVA = r"""
public class %s {
    public static void main(String[] args) {
        System.out.println("hello from a jar, " + args.length + " args");
    }
}
""" % CLASS


def module(e):
    body = [
        e.let("r", exec_(e, "javac", [CLASS + ".java"], [(CLASS + ".java", e.call(e.mb.eval_str_utf8(), e.s(JAVA)))])),
        check(e, e.v("r"), "javac"),
        e.let("bytes", class_bytes(e, e.v("r"), CLASS)),
        e.let(
            "args",
            e.mb.as_(
                e.rec(
                    p("main_class", e.s(CLASS)),
                    p(
                        "entries",
                        e.list_new(
                            e.fld(e.v("jar"), "entry_type"),
                            e.call(e.fld(e.v("jar"), "class_entry"), e.tup(e.s(CLASS), e.v("bytes"))),
                        ),
                    ),
                ),
                e.fld(e.v("jar"), "args_type"),
            ),
        ),
        e.let("app_list", e.list_new(e.mb.types_byte())),
        e.foreach(
            e.call(e.fld(e.v("jar"), "app_bytes"), e.v("args")),
            "b",
            e.push(e.v("app_list"), e.call_m(e.v("b"), "wrap", e.mb.types_byte())),
        ),
        e.let("app_arr", e.call(e.eval_builtin("bytes_from_list"), e.v("app_list"))),
        e.let("run", exec_(e, "java", ["-jar", "app.jar", "one", "two"], [("app.jar", e.v("app_arr"))])),
        check(e, e.v("run"), "java -jar"),
        e.call(e.mb.log(), e.cat(e.s("java -jar: "), e.call_m0(e.v("run"), "stdout"))),
        e.ret(e.call(e.fld(e.v("jar"), "app"), e.v("args"))),
    ]
    # the jar functions throw the codec's error: caught in the block, which panics with its text
    block = [
        e.let("jar", e.import_local("jar", jar.FILE)),
        e.let("ibd", e.import_local("ibd", inarybay_dynamic.FILE)),
        e.ret(
            e.mb.try_catch_finally(
                e.seq(*body),
                (
                    "err",
                    e.fld(e.v("ibd"), "error", "type"),
                    e.mb.panic(e.cat(e.s("jar error: "), e.call(e.fld(e.v("ibd"), "error", "text"), e.v("err")))),
                ),
                None,
            )
        ),
    ]
    return [
        e.let("k", e.lower(e.seq(*block))),
        e.ret(e.v("k")),
    ]
