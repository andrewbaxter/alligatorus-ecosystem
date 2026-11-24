"""jvm-asm-test.atz: a class assembled with jvm-asm.atz, run with `java` as the module compiles (its output logged) and
exported as an executable jar app, which tests/jvm/jvm-asm-test.att runs. The JVM verifies the class as it loads
it: the frames, the stack depths and the locals the assembler computed must hold. The methods cover a counted loop
(conditional jumps, `iinc`), a `tableswitch` and a `lookupswitch`, an exception handler, a jump past 32 KB of code
(widened to `goto_w` behind an inverted condition), long constants and arithmetic, a string concatenation through
`invokedynamic` (a bootstrap method with a constant argument) and a static field."""

from ..eco_mb import p
from ..model import inarybay_dynamic
from . import asm, jar

MAJOR = 65  # Java 21
FAR = 17000  # pairs of iconst_0/pop: 34000 bytes, past a 16-bit branch


def module(e):
    int_t = e.mb.types_int()
    str_t = e.mb.types_string()
    arr_t = e.call(e.mb.types_array(), e.mb.types_byte())
    asm_ = lambda *fs: e.fld(e.v("asm"), *fs)  # noqa: E731
    op = lambda name: e.fld(e.v("ops"), name)  # noqa: E731
    acc = lambda *names: _sum(e, [e.fld(e.v("access"), n) for n in names])  # noqa: E731

    def m(name, arg):
        return e.call_m(e.v("m"), name, arg)

    def opc(name):
        return m("op", op(name))

    def local(name, index):
        return m("local", e.tup(op(name), e.int_of(index)))

    def jump(name, label):
        return m("jump", e.tup(op(name), e.v(label)))

    def label(name):
        return e.let(name, m("label", e.tup()))

    def mark(name):
        return m("mark", e.v(name))

    def invoke(name, owner, mname, desc, itf=False):
        return m("invoke", e.tup(op(name), e.s(owner), e.s(mname), e.s(desc), e.mb.as_(e.b(itf), e.mb.types_bool())))

    def method(name, desc, flags, *stmts):
        return e.seq(
            e.let(
                "m", e.call_m(e.v("c"), "method", e.rec(p("name", e.s(name)), p("desc", e.s(desc)), p("flags", flags)))
            ),
            *stmts,
        )

    def println(desc, *push):
        return e.seq(
            m("field", e.tup(op("getstatic"), e.s("java/lang/System"), e.s("out"), e.s("Ljava/io/PrintStream;"))),
            *push,
            invoke("invokevirtual", "java/io/PrintStream", "println", desc),
        )

    def call_main(name, desc, *args):
        return e.seq(*args, invoke("invokestatic", "Main", name, desc))

    methods = [
        # sum(n): acc = 0; for i in 0..n: acc += i
        method(
            "sum",
            "(I)I",
            acc("public", "static"),
            m("push_int", e.int_of(0)),
            local("istore", 1),
            m("push_int", e.int_of(0)),
            local("istore", 2),
            label("loop"),
            label("end"),
            mark("loop"),
            local("iload", 2),
            local("iload", 0),
            jump("if_icmpge", "end"),
            local("iload", 1),
            local("iload", 2),
            opc("iadd"),
            local("istore", 1),
            m("iinc", e.tup(e.int_of(2), e.int_of(1))),
            jump("goto", "loop"),
            mark("end"),
            local("iload", 1),
            opc("ireturn"),
        ),
        # sw(x): 1 -> 10, 2 -> 20, 3 -> 30, else -1 (tableswitch)
        method(
            "sw",
            "(I)I",
            acc("public", "static"),
            *[label(n) for n in ["d", "c1", "c2", "c3"]],
            local("iload", 0),
            m(
                "tableswitch",
                e.rec(
                    p("default", e.v("d")),
                    p("low", e.int_of(1)),
                    p("high", e.int_of(3)),
                    p("targets", e.list_new(int_t, e.v("c1"), e.v("c2"), e.v("c3"))),
                ),
            ),
            *[
                e.seq(mark(n), m("push_int", e.int_of(v)), opc("ireturn"))
                for n, v in [("c1", 10), ("c2", 20), ("c3", 30), ("d", -1)]
            ],
        ),
        # sw2(x): 1 -> 1, 1000 -> 2, 1000000 -> 3, else 0 (lookupswitch)
        method(
            "sw2",
            "(I)I",
            acc("public", "static"),
            *[label(n) for n in ["d", "c1", "c2", "c3"]],
            local("iload", 0),
            m(
                "lookupswitch",
                e.rec(
                    p("default", e.v("d")),
                    p("matches", e.list_new(int_t, e.int_of(1), e.int_of(1000), e.int_of(1000000))),
                    p("targets", e.list_new(int_t, e.v("c1"), e.v("c2"), e.v("c3"))),
                ),
            ),
            *[
                e.seq(mark(n), m("push_int", e.int_of(v)), opc("ireturn"))
                for n, v in [("c1", 1), ("c2", 2), ("c3", 3), ("d", 0)]
            ],
        ),
        # safe(a, b): a / b, or -1 on ArithmeticException
        method(
            "safe",
            "(II)I",
            acc("public", "static"),
            *[label(n) for n in ["start", "end", "handler"]],
            m(
                "try_catch",
                e.rec(
                    p("start", e.v("start")),
                    p("end", e.v("end")),
                    p("handler", e.v("handler")),
                    p("catch", e.opt_some(str_t, e.s("java/lang/ArithmeticException"))),
                ),
            ),
            mark("start"),
            local("iload", 0),
            local("iload", 1),
            opc("idiv"),
            mark("end"),
            opc("ireturn"),
            mark("handler"),
            local("astore", 2),
            m("push_int", e.int_of(-1)),
            opc("ireturn"),
        ),
        # far(x): if x == 0 jump past 34000 bytes of code to return x * 2, else fall through them
        method(
            "far",
            "(I)I",
            acc("public", "static"),
            label("far"),
            local("iload", 0),
            jump("ifeq", "far"),
            *[e.seq(opc("iconst_0"), opc("pop")) for _ in range(FAR)],
            mark("far"),
            local("iload", 0),
            m("push_int", e.int_of(2)),
            opc("imul"),
            opc("ireturn"),
        ),
        # longs(): 1234567890123 + 1
        method(
            "longs",
            "()J",
            acc("public", "static"),
            m("push_long", e.mb.as_(e.n(1234567890123), e.mb.types_long())),
            opc("lconst_1"),
            opc("ladd"),
            opc("lreturn"),
        ),
        # concat(x): "x=" + x + "!" through StringConcatFactory
        method(
            "concat",
            "(I)Ljava/lang/String;",
            acc("public", "static"),
            local("iload", 0),
            m(
                "indy",
                e.rec(
                    p("name", e.s("makeConcatWithConstants")),
                    p("desc", e.s("(I)Ljava/lang/String;")),
                    p(
                        "handle",
                        e.call(
                            asm_("c_handle"),
                            e.rec(
                                p("kind", e.fld(e.v("handle_kinds"), "invoke_static")),
                                p("owner", e.s("java/lang/invoke/StringConcatFactory")),
                                p("name", e.s("makeConcatWithConstants")),
                                p(
                                    "desc",
                                    e.s(
                                        "(Ljava/lang/invoke/MethodHandles$Lookup;Ljava/lang/String;Ljava/lang/invoke/MethodType;"
                                        "Ljava/lang/String;[Ljava/lang/Object;)Ljava/lang/invoke/CallSite;"
                                    ),
                                ),
                                p("itf", e.mb.as_(e.b(False), e.mb.types_bool())),
                            ),
                        ),
                    ),
                    p("args", e.list_new(asm_("const_type"), e.call(asm_("c_string"), e.s("x=\u0001!")))),
                ),
            ),
            opc("areturn"),
        ),
        # main: prints every result; counter counts the prints
        method(
            "main",
            "([Ljava/lang/String;)V",
            acc("public", "static"),
            println("(I)V", call_main("sum", "(I)I", m("push_int", e.int_of(10)))),
            println("(I)V", call_main("sw", "(I)I", m("push_int", e.int_of(2)))),
            println("(I)V", call_main("sw", "(I)I", m("push_int", e.int_of(9)))),
            println("(I)V", call_main("sw2", "(I)I", m("push_int", e.int_of(1000)))),
            println("(I)V", call_main("sw2", "(I)I", m("push_int", e.int_of(7)))),
            println("(I)V", call_main("safe", "(II)I", m("push_int", e.int_of(7)), m("push_int", e.int_of(2)))),
            println("(I)V", call_main("safe", "(II)I", m("push_int", e.int_of(1)), m("push_int", e.int_of(0)))),
            println("(I)V", call_main("far", "(I)I", m("push_int", e.int_of(0)))),
            println("(I)V", call_main("far", "(I)I", m("push_int", e.int_of(5)))),
            println("(J)V", call_main("longs", "()J")),
            println("(Ljava/lang/String;)V", call_main("concat", "(I)Ljava/lang/String;", m("push_int", e.int_of(7)))),
            # counter = 11; print it
            m("push_int", e.int_of(11)),
            m("field", e.tup(op("putstatic"), e.s("Main"), e.s("counter"), e.s("I"))),
            println("(I)V", m("field", e.tup(op("getstatic"), e.s("Main"), e.s("counter"), e.s("I")))),
            opc("return"),
        ),
    ]

    def exec_(command, args, files):
        return e.call(
            e.mb.builtin("exec"),
            e.rec(
                p("command", e.s(command)),
                p("args", e.str_list(*[e.s(x) for x in args])),
                p("env", e.map_new(str_t, str_t)),
                p("files", e.map_new(str_t, arr_t, *[p(name, value) for name, value in files])),
                p("success_codes", e.opt_none(e.list_type(int_t))),
            ),
        )

    body = [
        e.let(
            "c",
            e.call(
                asm_("class_new"),
                e.rec(
                    p("name", e.s("Main")),
                    p("super_name", e.s("java/lang/Object")),
                    p("interfaces", e.list_new(str_t)),
                    p("flags", acc("public", "super")),
                    p("major", e.int_of(MAJOR)),
                ),
            ),
        ),
        e.call_m(e.v("c"), "source", e.s("Main.at")),
        e.call_m(
            e.v("c"),
            "field",
            e.rec(p("name", e.s("counter")), p("desc", e.s("I")), p("flags", acc("public", "static"))),
        ),
        *methods,
        e.let("bytes", e.call_m(e.v("c"), "bytes", e.tup())),
        e.let("arr_list", e.list_new(e.mb.types_byte())),
        e.foreach(e.v("bytes"), "b", e.push(e.v("arr_list"), e.call_m(e.v("b"), "wrap", e.mb.types_byte()))),
        e.let("arr", e.call(e.eval_builtin("bytes_from_list"), e.v("arr_list"))),
        e.let("run", exec_("java", ["-cp", ".", "Main"], [("Main.class", e.v("arr"))])),
        e.if_only(
            e.not_(e.eq(e.call_m0(e.v("run"), "exit_code"), e.int_of(0))),
            e.mb.panic(e.cat(e.s("java failed: "), e.call_m0(e.v("run"), "stderr"))),
        ),
        e.call(e.mb.log(), e.cat(e.s("java: "), e.call_m0(e.v("run"), "stdout"))),
        e.ret(
            e.call(
                e.fld(e.v("jar"), "app"),
                e.mb.as_(
                    e.rec(
                        p("main_class", e.s("Main")),
                        p(
                            "entries",
                            e.list_new(
                                e.fld(e.v("jar"), "entry_type"),
                                e.call(e.fld(e.v("jar"), "class_entry"), e.tup(e.s("Main"), e.v("bytes"))),
                            ),
                        ),
                    ),
                    e.fld(e.v("jar"), "args_type"),
                ),
            )
        ),
    ]
    block = [
        e.let("asm", e.import_local("asm", asm.FILE)),
        e.let("jar", e.import_local("jar", jar.FILE)),
        e.let("ibd", e.import_local("ibd", inarybay_dynamic.FILE)),
        e.let("ops", e.fld(e.v("asm"), "ops")),
        e.let("access", e.fld(e.v("asm"), "access")),
        e.let("handle_kinds", e.fld(e.v("asm"), "handle_kinds")),
        e.ret(
            e.mb.try_catch_finally(
                e.seq(*body),
                (
                    "err",
                    e.fld(e.v("ibd"), "error", "type"),
                    e.mb.panic(e.cat(e.s("codec error: "), e.call(e.fld(e.v("ibd"), "error", "text"), e.v("err")))),
                ),
                None,
            )
        ),
    ]
    return [e.let("k", e.lower(e.seq(*block))), e.ret(e.v("k"))]


def _sum(e, parts):
    out = parts[0]
    for part in parts[1:]:
        out = e.mb.operator_or(out, part)
    return out
