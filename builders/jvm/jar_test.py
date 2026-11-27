"""jvm_jar_test.atz: a class compiled by javac packed as an executable jar (jvm_jar.atz's `app_bytes`), run with
`java -jar` as the module compiles (its output logged), and exported as the module's app (`jar.app`), which
tests/jvm/jvm_jar_test.att runs: the shell line before the archive must leave it a jar. The class name makes the
manifest's `Main-Class` line longer than 72 bytes: `java` finds the class only if the line is continued as the JAR
specification says."""

from ..source_builder import entry
from ..model import inarybay_dynamic
from . import jar
from .test_utilities import class_bytes, check, exec_

CLASS = "HelloFromAJarWhoseNameMakesTheManifestMainClassLineLongerThanSeventyTwoBytes"
JAVA = r"""
public class %s {
    public static void main(String[] args) {
        System.out.println("hello from a jar, " + args.length + " args");
    }
}
""" % CLASS


def module(builder):
    body = [
        builder.let(
            "javac_run",
            exec_(
                builder,
                "javac",
                [CLASS + ".java"],
                [(CLASS + ".java", builder.call(builder.module_builder.eval_str_utf8(), builder.string(JAVA)))],
            ),
        ),
        check(builder, builder.use("javac_run"), "javac"),
        builder.let("bytes", class_bytes(builder, builder.use("javac_run"), builder.string(CLASS + ".class"))),
        builder.let(
            "arguments",
            builder.module_builder.as_(
                builder.record(
                    entry("main_class", builder.string(CLASS)),
                    entry(
                        "entries",
                        builder.list_new(
                            builder.field(builder.use("jar"), "entry_type"),
                            builder.call(
                                builder.field(builder.use("jar"), "class_entry"),
                                builder.tuple(builder.string(CLASS), builder.use("bytes")),
                            ),
                        ),
                    ),
                ),
                builder.field(builder.use("jar"), "arguments_type"),
            ),
        ),
        builder.let("app_list", builder.list_new(builder.module_builder.types_byte())),
        builder.foreach(
            builder.call(builder.field(builder.use("jar"), "app_bytes"), builder.use("arguments")),
            "byte",
            builder.push(
                builder.use("app_list"),
                builder.call_method(builder.use("byte"), "wrap", builder.module_builder.types_byte()),
            ),
        ),
        builder.let("app_array", builder.call(builder.eval_builtin("bytes_from_list"), builder.use("app_list"))),
        builder.let(
            "run", exec_(builder, "java", ["-jar", "app.jar", "one", "two"], [("app.jar", builder.use("app_array"))])
        ),
        check(builder, builder.use("run"), "java -jar"),
        builder.call(
            builder.module_builder.log(),
            builder.concatenate(
                builder.string("java -jar: "), builder.call_method_no_argument(builder.use("run"), "stdout")
            ),
        ),
        builder.return_(builder.call(builder.field(builder.use("jar"), "app"), builder.use("arguments"))),
    ]
    # the jar functions throw the codec's error: caught in the block, which panics with its text
    block = [
        builder.let("jar", builder.import_local("jar", jar.FILE)),
        builder.let("inarybay_dynamic", builder.import_local("inarybay_dynamic", inarybay_dynamic.FILE)),
        builder.return_(
            builder.module_builder.try_catch_finally(
                builder.sequence(*body),
                (
                    "error",
                    builder.field(builder.use("inarybay_dynamic"), "error", "type"),
                    builder.module_builder.panic(
                        builder.concatenate(
                            builder.string("jar error: "),
                            builder.call(
                                builder.field(builder.use("inarybay_dynamic"), "error", "text"), builder.use("error")
                            ),
                        )
                    ),
                ),
                None,
            )
        ),
    ]
    return [
        builder.let("result", builder.lower(builder.sequence(*block))),
        builder.return_(builder.use("result")),
    ]
