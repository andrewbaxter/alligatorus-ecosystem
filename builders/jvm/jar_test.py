"""jvm-jar-test.atz: a class compiled by javac packed as an executable jar (jvm-jar.atz's `app_bytes`), run with
`java -jar` as the module compiles (its output logged), and exported as the module's app (`jar.app`), which
tests/jvm/jvm-jar-test.att runs: the shell line before the archive must leave it a jar."""

from ..eco_mb import p
from ..model import inarybay_dynamic
from . import jar

JAVA = r"""
public class Hello {
    public static void main(String[] args) {
        System.out.println("hello from a jar, " + args.length + " args");
    }
}
"""


def module(e):
    ub = e.mb.builtin("types", "ubyte")
    int_t = e.mb.types_int()
    str_t = e.mb.types_string()
    arr_t = e.call(e.mb.types_array(), e.mb.types_byte())

    def exec_(command, args, files):
        return e.call(
            e.mb.builtin("exec"),
            e.rec(
                p("command", e.s(command)),
                p("args", e.str_list(*[e.s(a) for a in args])),
                p("env", e.map_new(str_t, str_t)),
                p("files", e.map_new(str_t, arr_t, *[p(name, value) for name, value in files])),
                p("success_codes", e.opt_none(e.list_type(int_t))),
            ),
        )

    def check(run, what):
        return e.if_only(
            e.not_(e.eq(e.call_m0(run, "exit_code"), e.int_of(0))),
            e.mb.panic(e.cat(e.s(what + " failed: "), e.call_m0(run, "stderr"))),
        )

    body = [
        e.let("r", exec_("javac", ["Hello.java"], [("Hello.java", e.call(e.mb.eval_str_utf8(), e.s(JAVA)))])),
        check(e.v("r"), "javac"),
        e.let("f", e.call_m(e.call_m0(e.v("r"), "dir"), "open", e.s("Hello.class"))),
        e.let("raw", e.call_m(e.v("f"), "read", e.rec(p("offset", e.int_of(0)), p("len", e.fld(e.v("f"), "len"))))),
        e.let("bytes", e.list_new(ub)),
        e.foreach(
            e.call(e.eval_builtin("bytes_to_list"), e.v("raw")),
            "b",
            e.push(e.v("bytes"), e.call_m(e.v("b"), "wrap", ub)),
        ),
        e.let(
            "args",
            e.mb.as_(
                e.rec(
                    p("main_class", e.s("Hello")),
                    p(
                        "entries",
                        e.list_new(
                            e.fld(e.v("jar"), "entry_type"),
                            e.call(e.fld(e.v("jar"), "class_entry"), e.tup(e.s("Hello"), e.v("bytes"))),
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
        e.let("run", exec_("java", ["-jar", "app.jar", "one", "two"], [("app.jar", e.v("app_arr"))])),
        check(e.v("run"), "java -jar"),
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
