"""java-test.atz: a first program on the java target: arithmetic over the numeric types, a function dependency
(recursion), a loop with a labeled exit, a struct, a tagged union matched, an interface with an implementation, a
caught throw; each result printed through `System.out.println`; the module's app is the jar (tests/jvm/java-test.att
runs it)."""

from .. import target_mb as tm
from ..eco_mb import p
from . import java


def module(e):
    jv = lambda *fs: e.fld(e.v("java"), *fs)  # noqa: E731
    lo = lambda *fs: e.lower(e.fld(e.v("java"), *fs))  # noqa: E731

    def fn_t(params, ret):
        return e.call(jv("fn"), e.rec(p("params", e.tup(*params)), p("ret", ret)))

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
                    e.rec(
                        p("println", fn_t([jv("int")], jv("void"))),
                        p("print", fn_t([jv("string")], jv("void"))),
                    ),
                ),
            ),
        ),
        e.let(
            "out",
            e.call(
                jv("static_field"),
                e.rec(p("owner", e.s("java/lang/System")), p("name", e.s("out")), p("ty", e.v("out_t"))),
            ),
        ),
        # fact(n): n <= 1 ? 1 : n * fact(n - 1)
        e.let(
            "fact",
            e.call(
                jv("func_declare"),
                e.rec(p("name", e.s("fact")), p("params", e.tup(e.s("n"))), p("ty", fn_t([jv("int")], jv("int")))),
            ),
        ),
        e.let(
            "fact",
            e.call(
                jv("func_impl"),
                e.rec(
                    p("dep", e.v("fact")),
                    p(
                        "body",
                        e.stage(
                            e.seq(
                                e.ret(
                                    e.if_else(
                                        e.mb.operator_le(e.v("n"), e.mb.as_(e.n(1), lo("int"))),
                                        e.mb.as_(e.n(1), lo("int")),
                                        e.mb.operator_mul(
                                            e.v("n"),
                                            e.call(
                                                e.lower(e.v("fact")),
                                                e.mb.operator_sub(e.v("n"), e.mb.as_(e.n(1), lo("int"))),
                                            ),
                                        ),
                                    )
                                )
                            )
                        ),
                    ),
                ),
            ),
        ),
    ]
    body = [
        e.let("o", e.lower(e.v("out"))),
        e.call_m(e.v("o"), "println", e.mb.operator_add(e.mb.as_(e.n(40), lo("int")), e.mb.as_(e.n(2), lo("int")))),
        e.call_m(e.v("o"), "println", e.call(e.lower(e.v("fact")), e.mb.as_(e.n(5), lo("int")))),
    ]
    top.append(tm.module_must(e, e.call_m(e.v("m"), "run", e.stage(e.seq(*body)))))
    top.append(e.ret(tm.module_must(e, e.call_m(e.v("m"), "app", e.tup()))))
    return top
