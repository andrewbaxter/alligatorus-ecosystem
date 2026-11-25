"""jvm_asm_test.atz: classes assembled with jvm_asm.atz, run with `java` as the module compiles (the output logged)
and exported as an executable jar app, which tests/jvm/jvm_asm_test.att runs. The JVM verifies the classes as it
loads them: the frames, the stack depths and the locals the assembler computed must hold. `Main`'s methods cover a
counted loop (conditional jumps, `iinc`), a `tableswitch` and a `lookupswitch`, an exception handler and nested
handlers, a jump past 32 KB of code (widened to `goto_w` behind an inverted condition), long and double constants,
long locals beside int locals across a branch, a string concatenation through `invokedynamic`, a static field, two
marks at one offset reached with different locals, a local index past 255 (`wide`), an interface call, every `dup*`,
`swap` and `pop2` form, arrays, `checkcast`/`instanceof`, `MethodHandle.invokeExact` through an `ldc` handle and a
`throws` declaration; `Base` (abstract, sealed over `Pt2` and `Pt3` through `permitted`) and its subclasses cover
constructors (`uninitializedThis`, `new` + `<init>` of another class) and a join of two classes to their declared
common superclass through `supers`."""

from ..source_builder import entry
from ..model import inarybay_dynamic
from . import asm, jar
from .test_util import exec_

MAJOR = 65  # Java 21
FAR = 17000  # pairs of iconst_0/pop: 34000 bytes, past a 16-bit branch
OBJECT = "java/lang/Object"
STRING = "java/lang/String"
CLASSES = ["Base", "Pt2", "Pt3", "Main"]


def module(builder):
    int_t = builder.module_builder.types_int()
    str_t = builder.module_builder.types_string()
    asm_ = lambda *fs: builder.field(builder.use("asm"), *fs)  # noqa: E731
    op = lambda name: builder.field(builder.use("ops"), name)  # noqa: E731
    acc = lambda *names: _sum(builder, [builder.field(builder.use("access"), n) for n in names])  # noqa: E731
    bool_ = lambda v: builder.module_builder.as_(builder.boolean(v), builder.module_builder.types_bool())  # noqa: E731

    def m(name, arg):
        return builder.call_method(builder.use("m"), name, arg)

    def opc(name):
        return m("op", op(name))

    def local(name, index):
        return m("local", builder.tuple(op(name), builder.int_of(index)))

    def jump(name, label):
        return m("jump", builder.tuple(op(name), builder.use(label)))

    def label(name):
        return builder.let(name, m("label", builder.tuple()))

    def labels(*names):
        """Statements (to splice: a binding is local to its sequence) binding every label name."""
        return [label(n) for n in names]

    def mark(name):
        return m("mark", builder.use(name))

    def push(n):
        return m("push_int", builder.int_of(n))

    def invoke(name, owner, mname, desc, itf=False):
        return m(
            "invoke",
            builder.tuple(op(name), builder.string(owner), builder.string(mname), builder.string(desc), bool_(itf)),
        )

    def field(name, owner, fname, desc):
        return m("field", builder.tuple(op(name), builder.string(owner), builder.string(fname), builder.string(desc)))

    def type_op(name, cls):
        return m("type_op", builder.tuple(op(name), builder.string(cls)))

    def new(cls, desc, *args):
        """`new cls; dup; args; invokespecial <init>`."""
        return builder.sequence(type_op("new", cls), opc("dup"), *args, invoke("invokespecial", cls, "<init>", desc))

    def try_catch(start, end, handler, catch):
        return m(
            "try_catch",
            builder.record(
                entry("start", builder.use(start)),
                entry("end", builder.use(end)),
                entry("handler", builder.use(handler)),
                entry(
                    "catch",
                    builder.option_none(str_t) if catch is None else builder.option_some(str_t, builder.string(catch)),
                ),
            ),
        )

    def method(name, desc, flags, *stmts):
        return builder.sequence(
            builder.let(
                "m",
                builder.call_method(
                    builder.use("c"),
                    "method",
                    builder.record(
                        entry("name", builder.string(name)), entry("desc", builder.string(desc)), entry("flags", flags)
                    ),
                ),
            ),
            *stmts,
        )

    def println(desc, *push_):
        return builder.sequence(
            field("getstatic", "java/lang/System", "out", "Ljava/io/PrintStream;"),
            *push_,
            invoke("invokevirtual", "java/io/PrintStream", "println", desc),
        )

    def call_main(name, desc, *args):
        return builder.sequence(*args, invoke("invokestatic", "Main", name, desc))

    def handle(kind, owner, name, desc):
        return builder.call(
            asm_("c_handle"),
            builder.record(
                entry("kind", builder.field(builder.use("handle_kinds"), kind)),
                entry("owner", builder.string(owner)),
                entry("name", builder.string(name)),
                entry("desc", builder.string(desc)),
                entry("itf", bool_(False)),
            ),
        )

    def subclass(name, factor):
        """`Pt<n> extends Base`: a constructor passing `x` up and `get()` returning `x * factor`."""
        return [
            method(
                "<init>",
                "(I)V",
                acc("public"),
                local("aload", 0),
                local("iload", 1),
                invoke("invokespecial", "Base", "<init>", "(I)V"),
                opc("return"),
            ),
            method(
                "get",
                "()I",
                acc("public"),
                local("aload", 0),
                field("getfield", "Base", "x", "I"),
                push(factor),
                opc("imul"),
                opc("ireturn"),
            ),
        ]

    # every dup form, swap and pop2, each leaving one int (the comment: the stack after the form), summed
    dups = [
        # dup: [2 2]
        [opc("iconst_2"), opc("dup"), opc("imul")],  # 4
        # dup_x1: [2 1 2]
        [opc("iconst_1"), opc("iconst_2"), opc("dup_x1"), opc("iadd"), opc("imul")],  # 6
        # dup_x2 over three ints: [3 1 2 3]
        [opc("iconst_1"), opc("iconst_2"), opc("iconst_3"), opc("dup_x2"), opc("iadd"), opc("iadd"), opc("imul")],  # 18
        # dup_x2 over a long: [3 1L 3]
        [opc("lconst_1"), opc("iconst_3"), opc("dup_x2"), opc("i2l"), opc("ladd"), opc("l2i"), opc("iadd")],  # 7
        # dup2 over two ints: [1 2 1 2]
        [opc("iconst_1"), opc("iconst_2"), opc("dup2"), opc("iadd"), opc("iadd"), opc("iadd")],  # 6
        # dup2 over a long: [1L 1L]
        [opc("lconst_1"), opc("dup2"), opc("ladd"), opc("l2i")],  # 2
        # dup2_x1 over three ints: [2 3 1 2 3]
        [opc("iconst_1"), opc("iconst_2"), opc("iconst_3"), opc("dup2_x1")] + [opc("iadd")] * 4,  # 11
        # dup2_x1 over an int and a long: [1L 3 1L]
        [
            opc("iconst_3"),
            opc("lconst_1"),
            opc("dup2_x1"),
            opc("l2i"),
            opc("iadd"),
            opc("i2l"),
            opc("ladd"),
            opc("l2i"),
        ],
        # dup2_x2 over four ints: [3 4 1 2 3 4]
        [opc("iconst_1"), opc("iconst_2"), opc("iconst_3"), opc("iconst_4"), opc("dup2_x2")] + [opc("iadd")] * 5,  # 17
        # dup2_x2, a long over two ints: [1L 1 2 1L]
        [opc("iconst_1"), opc("iconst_2"), opc("lconst_1"), opc("dup2_x2"), opc("l2i"), opc("iadd"), opc("iadd")]
        + [opc("i2l"), opc("ladd"), opc("l2i")],  # 5
        # dup2_x2, two ints over a long: [2 3 1L 2 3]
        [opc("lconst_1"), opc("iconst_2"), opc("iconst_3"), opc("dup2_x2"), opc("iadd"), opc("i2l"), opc("ladd")]
        + [opc("l2i"), opc("iadd"), opc("iadd")],  # 11
        # dup2_x2 over two longs: [2L 1L 2L]
        [
            opc("lconst_1"),
            m("push_long", builder.module_builder.as_(builder.number(2), builder.module_builder.types_long())),
            opc("dup2_x2"),
            opc("ladd"),
        ]
        + [opc("ladd"), opc("l2i")],  # 5
        # swap: [2 1]
        [opc("iconst_1"), opc("iconst_2"), opc("swap"), opc("isub")],  # 1
        # pop2 over two ints, over a long
        [push(7), opc("iconst_1"), opc("iconst_2"), opc("pop2")],  # 7
        [push(8), opc("lconst_1"), opc("pop2")],  # 8
    ]

    main_methods = [
        # sum(n): acc = 0; for i in 0..n: acc += i
        method(
            "sum",
            "(I)I",
            acc("public", "static"),
            push(0),
            local("istore", 1),
            push(0),
            local("istore", 2),
            *labels("loop", "end"),
            mark("loop"),
            local("iload", 2),
            local("iload", 0),
            jump("if_icmpge", "end"),
            local("iload", 1),
            local("iload", 2),
            opc("iadd"),
            local("istore", 1),
            m("iinc", builder.tuple(builder.int_of(2), builder.int_of(1))),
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
            *labels("d", "c1", "c2", "c3"),
            local("iload", 0),
            m(
                "tableswitch",
                builder.record(
                    entry("default", builder.use("d")),
                    entry("low", builder.int_of(1)),
                    entry("high", builder.int_of(3)),
                    entry("targets", builder.list_new(int_t, builder.use("c1"), builder.use("c2"), builder.use("c3"))),
                ),
            ),
            *[
                builder.sequence(mark(n), push(v), opc("ireturn"))
                for n, v in [("c1", 10), ("c2", 20), ("c3", 30), ("d", -1)]
            ],
        ),
        # sw2(x): 1 -> 1, 1000 -> 2, 1000000 -> 3, else 0 (lookupswitch)
        method(
            "sw2",
            "(I)I",
            acc("public", "static"),
            *labels("d", "c1", "c2", "c3"),
            local("iload", 0),
            m(
                "lookupswitch",
                builder.record(
                    entry("default", builder.use("d")),
                    entry(
                        "matches",
                        builder.list_new(int_t, builder.int_of(1), builder.int_of(1000), builder.int_of(1000000)),
                    ),
                    entry("targets", builder.list_new(int_t, builder.use("c1"), builder.use("c2"), builder.use("c3"))),
                ),
            ),
            *[
                builder.sequence(mark(n), push(v), opc("ireturn"))
                for n, v in [("c1", 1), ("c2", 2), ("c3", 3), ("d", 0)]
            ],
        ),
        # safe(a, b): a / b, or -1 on ArithmeticException
        method(
            "safe",
            "(II)I",
            acc("public", "static"),
            *labels("start", "end", "handler"),
            try_catch("start", "end", "handler", "java/lang/ArithmeticException"),
            mark("start"),
            local("iload", 0),
            local("iload", 1),
            opc("idiv"),
            mark("end"),
            opc("ireturn"),
            mark("handler"),
            local("astore", 2),
            push(-1),
            opc("ireturn"),
        ),
        # nested(a, b): a / b; an ArithmeticException's handler throws null, which the outer handler (covering the
        # inner one, catching everything) turns into -2
        method(
            "nested",
            "(II)I",
            acc("public", "static"),
            *labels("s1", "e1", "h1", "s2", "e2", "h2"),
            try_catch("s1", "e1", "h1", "java/lang/ArithmeticException"),
            try_catch("s2", "e2", "h2", None),
            mark("s2"),
            mark("s1"),
            local("iload", 0),
            local("iload", 1),
            opc("idiv"),
            mark("e1"),
            opc("ireturn"),
            mark("h1"),
            local("astore", 2),
            opc("aconst_null"),
            opc("athrow"),
            mark("e2"),
            mark("h2"),
            local("astore", 2),
            push(-2),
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
            *[builder.sequence(opc("iconst_0"), opc("pop")) for _ in range(FAR)],
            mark("far"),
            local("iload", 0),
            push(2),
            opc("imul"),
            opc("ireturn"),
        ),
        # longs(): 1234567890123 + 1
        method(
            "longs",
            "()J",
            acc("public", "static"),
            m(
                "push_long",
                builder.module_builder.as_(builder.number(1234567890123), builder.module_builder.types_long()),
            ),
            opc("lconst_1"),
            opc("ladd"),
            opc("lreturn"),
        ),
        # doubles(): 1.5 + 1.0
        method(
            "doubles",
            "()D",
            acc("public", "static"),
            m(
                "push_double",
                builder.module_builder.as_(
                    builder.number(0x3FF8000000000000), builder.module_builder.builtin("types", "ulong")
                ),
            ),
            opc("dconst_1"),
            opc("dadd"),
            opc("dreturn"),
        ),
        # slots(x): a long copied to locals 2-3 beside an int in local 4, both live across a branch: 2 * x
        method(
            "slots",
            "(J)J",
            acc("public", "static"),
            label("skip"),
            local("lload", 0),
            local("lstore", 2),
            push(5),
            local("istore", 4),
            local("iload", 4),
            jump("ifeq", "skip"),
            local("lload", 2),
            local("lload", 0),
            opc("ladd"),
            opc("lreturn"),
            mark("skip"),
            local("lload", 2),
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
                builder.record(
                    entry("name", builder.string("makeConcatWithConstants")),
                    entry("desc", builder.string("(I)Ljava/lang/String;")),
                    entry(
                        "handle",
                        handle(
                            "invoke_static",
                            "java/lang/invoke/StringConcatFactory",
                            "makeConcatWithConstants",
                            "(Ljava/lang/invoke/MethodHandles$Lookup;Ljava/lang/String;Ljava/lang/invoke/MethodType;"
                            "Ljava/lang/String;[Ljava/lang/Object;)Ljava/lang/invoke/CallSite;",
                        ),
                    ),
                    entry(
                        "args",
                        builder.list_new(
                            asm_("const_type"), builder.call(asm_("c_string"), builder.string("x=\u0001!"))
                        ),
                    ),
                ),
            ),
            opc("areturn"),
        ),
        # pick(x, which): new Pt2(x) or new Pt3(x) into one local, then Base.get() on it (the join is Base)
        method(
            "pick",
            "(II)I",
            acc("public", "static"),
            *labels("three", "join"),
            local("iload", 1),
            jump("ifeq", "three"),
            new("Pt2", "(I)V", local("iload", 0)),
            local("astore", 2),
            jump("goto", "join"),
            mark("three"),
            new("Pt3", "(I)V", local("iload", 0)),
            local("astore", 2),
            mark("join"),
            local("aload", 2),
            invoke("invokevirtual", "Base", "get", "()I"),
            opc("ireturn"),
        ),
        # marks(x): labels a and b at one offset, reached with local 1 set on one path only
        method(
            "marks",
            "(I)I",
            acc("public", "static"),
            *labels("x", "a", "b"),
            local("iload", 0),
            jump("ifeq", "x"),
            push(1),
            local("istore", 1),
            jump("goto", "a"),
            mark("x"),
            jump("goto", "b"),
            mark("a"),
            mark("b"),
            local("iload", 0),
            opc("ireturn"),
        ),
        # wide(x): x + 1 through local 300
        method(
            "wide",
            "(I)I",
            acc("public", "static"),
            local("iload", 0),
            local("istore", 300),
            local("iload", 300),
            push(1),
            opc("iadd"),
            opc("ireturn"),
        ),
        # iface(): an ArrayList with one element through List's interface methods
        method(
            "iface",
            "()I",
            acc("public", "static"),
            new("java/util/ArrayList", "()V"),
            local("astore", 0),
            local("aload", 0),
            m("push_string", builder.string("a")),
            invoke("invokeinterface", "java/util/List", "add", "(Ljava/lang/Object;)Z"),
            opc("pop"),
            local("aload", 0),
            invoke("invokeinterface", "java/util/List", "size", "()I", True),
            opc("ireturn"),
        ),
        # dups(): the sum of every form's result
        method(
            "dups",
            "()I",
            acc("public", "static"),
            *dups[0],
            *[builder.sequence(*form, opc("iadd")) for form in dups[1:]],
            opc("ireturn"),
        ),
        # arrays(): int[3] with 7 at 1 -> 7 + 3; String[2] with "hey" at 0 -> + 3
        method(
            "arrays",
            "()I",
            acc("public", "static"),
            push(3),
            m("newarray", builder.field(builder.use("array_types"), "int")),
            local("astore", 0),
            local("aload", 0),
            push(1),
            push(7),
            opc("iastore"),
            local("aload", 0),
            push(1),
            opc("iaload"),
            local("aload", 0),
            opc("arraylength"),
            opc("iadd"),
            push(2),
            type_op("anewarray", STRING),
            local("astore", 1),
            local("aload", 1),
            push(0),
            m("push_string", builder.string("hey")),
            opc("aastore"),
            local("aload", 1),
            push(0),
            opc("aaload"),
            invoke("invokevirtual", STRING, "length", "()I"),
            opc("iadd"),
            opc("ireturn"),
        ),
        # casts(o): o's length when it is a String, else -1
        method(
            "casts",
            "(Ljava/lang/Object;)I",
            acc("public", "static"),
            label("other"),
            local("aload", 0),
            type_op("instanceof", STRING),
            jump("ifeq", "other"),
            local("aload", 0),
            type_op("checkcast", STRING),
            invoke("invokevirtual", STRING, "length", "()I"),
            opc("ireturn"),
            mark("other"),
            push(-1),
            opc("ireturn"),
        ),
        # handle(x): sum(x) through a MethodHandle constant
        method(
            "handle",
            "(I)I",
            acc("public", "static"),
            m("ldc", handle("invoke_static", "Main", "sum", "(I)I")),
            local("iload", 0),
            invoke("invokevirtual", "java/lang/invoke/MethodHandle", "invokeExact", "(I)I"),
            opc("ireturn"),
        ),
        # thrower(): declares IOException
        method(
            "thrower", "()V", acc("public", "static"), m("throws", builder.string("java/io/IOException")), opc("return")
        ),
        # main: prints every result; counter counts the prints
        method(
            "main",
            "([Ljava/lang/String;)V",
            acc("public", "static"),
            println("(I)V", call_main("sum", "(I)I", push(10))),
            println("(I)V", call_main("sw", "(I)I", push(2))),
            println("(I)V", call_main("sw", "(I)I", push(9))),
            println("(I)V", call_main("sw2", "(I)I", push(1000))),
            println("(I)V", call_main("sw2", "(I)I", push(7))),
            println("(I)V", call_main("safe", "(II)I", push(7), push(2))),
            println("(I)V", call_main("safe", "(II)I", push(1), push(0))),
            println("(I)V", call_main("nested", "(II)I", push(6), push(3))),
            println("(I)V", call_main("nested", "(II)I", push(1), push(0))),
            println("(I)V", call_main("far", "(I)I", push(0))),
            println("(I)V", call_main("far", "(I)I", push(5))),
            println("(J)V", call_main("longs", "()J")),
            println("(D)V", call_main("doubles", "()D")),
            println(
                "(J)V",
                call_main(
                    "slots",
                    "(J)J",
                    m("push_long", builder.module_builder.as_(builder.number(21), builder.module_builder.types_long())),
                ),
            ),
            println("(Ljava/lang/String;)V", call_main("concat", "(I)Ljava/lang/String;", push(7))),
            println("(I)V", call_main("pick", "(II)I", push(5), push(1))),
            println("(I)V", call_main("pick", "(II)I", push(5), push(0))),
            println("(I)V", call_main("marks", "(I)I", push(4))),
            println("(I)V", call_main("marks", "(I)I", push(0))),
            println("(I)V", call_main("wide", "(I)I", push(41))),
            println("(I)V", call_main("iface", "()I")),
            println("(I)V", call_main("dups", "()I")),
            println("(I)V", call_main("arrays", "()I")),
            println("(I)V", call_main("casts", "(Ljava/lang/Object;)I", m("push_string", builder.string("abc")))),
            println("(I)V", call_main("casts", "(Ljava/lang/Object;)I", new(OBJECT, "()V"))),
            println("(I)V", call_main("handle", "(I)I", push(4))),
            call_main("thrower", "()V"),
            # counter = 26; print it
            push(26),
            field("putstatic", "Main", "counter", "I"),
            println("(I)V", field("getstatic", "Main", "counter", "I")),
            opc("return"),
        ),
    ]

    def class_(name, super_name, flags, *stmts):
        """Statements assembling the class `name` and binding its bytes as `<name>_bytes`."""
        return [
            builder.let(
                "c",
                builder.call(
                    asm_("class_new"),
                    builder.record(
                        entry("name", builder.string(name)),
                        entry("super_name", builder.string(super_name)),
                        entry("interfaces", builder.list_new(str_t)),
                        entry("flags", flags),
                        entry("major", builder.int_of(MAJOR)),
                        entry("supers", builder.use("supers")),
                    ),
                ),
            ),
            builder.call_method(builder.use("c"), "source", builder.string(name + ".at")),
            *stmts,
            builder.let(name + "_bytes", builder.call_method(builder.use("c"), "bytes", builder.tuple())),
        ]

    def bytes_array(name):
        """The class bytes as an array(byte) for `exec`."""
        return [
            builder.let(name + "_list", builder.list_new(builder.module_builder.types_byte())),
            builder.foreach(
                builder.use(name + "_bytes"),
                "b",
                builder.push(
                    builder.use(name + "_list"),
                    builder.call_method(builder.use("b"), "wrap", builder.module_builder.types_byte()),
                ),
            ),
            builder.let(
                name + "_arr", builder.call(builder.eval_builtin("bytes_from_list"), builder.use(name + "_list"))
            ),
        ]

    body = [
        builder.let(
            "supers",
            builder.map_new(
                str_t,
                str_t,
                entry("Base", builder.string(OBJECT)),
                entry("Pt2", builder.string("Base")),
                entry("Pt3", builder.string("Base")),
            ),
        ),
        *class_(
            "Base",
            OBJECT,
            acc("public", "super", "abstract"),
            builder.call_method(builder.use("c"), "permitted", builder.string("Pt2")),
            builder.call_method(builder.use("c"), "permitted", builder.string("Pt3")),
            builder.call_method(
                builder.use("c"),
                "field",
                builder.record(
                    entry("name", builder.string("x")),
                    entry("desc", builder.string("I")),
                    entry("flags", acc("public")),
                ),
            ),
            method(
                "<init>",
                "(I)V",
                acc("public"),
                local("aload", 0),
                invoke("invokespecial", OBJECT, "<init>", "()V"),
                local("aload", 0),
                local("iload", 1),
                field("putfield", "Base", "x", "I"),
                opc("return"),
            ),
            method("get", "()I", acc("public", "abstract")),
        ),
        *class_("Pt2", "Base", acc("public", "super", "final"), *subclass("Pt2", 2)),
        *class_("Pt3", "Base", acc("public", "super", "final"), *subclass("Pt3", 3)),
        *class_(
            "Main",
            OBJECT,
            acc("public", "super"),
            builder.call_method(
                builder.use("c"),
                "field",
                builder.record(
                    entry("name", builder.string("counter")),
                    entry("desc", builder.string("I")),
                    entry("flags", acc("public", "static")),
                ),
            ),
            *main_methods,
        ),
        *[stmt for name in CLASSES for stmt in bytes_array(name)],
        builder.let(
            "run",
            exec_(
                builder,
                "java",
                ["-cp", ".", "Main"],
                [(name + ".class", builder.use(name + "_arr")) for name in CLASSES],
            ),
        ),
        builder.if_only(
            builder.not_(
                builder.equal(builder.call_method_no_argument(builder.use("run"), "exit_code"), builder.int_of(0))
            ),
            builder.module_builder.panic(
                builder.concatenate(
                    builder.string("java failed: "), builder.call_method_no_argument(builder.use("run"), "stderr")
                )
            ),
        ),
        builder.call(
            builder.module_builder.log(),
            builder.concatenate(
                builder.string("java: "), builder.call_method_no_argument(builder.use("run"), "stdout")
            ),
        ),
        builder.return_(
            builder.list_new(
                builder.field(builder.use("jar"), "entry_type"),
                *[
                    builder.call(
                        builder.field(builder.use("jar"), "class_entry"),
                        builder.tuple(builder.string(name), builder.use(name + "_bytes")),
                    )
                    for name in CLASSES
                ],
            )
        ),
    ]
    # the assembler's error is caught around the classes, the jar's codec error around the app
    app = builder.call(
        builder.field(builder.use("jar"), "app"),
        builder.module_builder.as_(
            builder.record(entry("main_class", builder.string("Main")), entry("entries", builder.use("entries"))),
            builder.field(builder.use("jar"), "args_type"),
        ),
    )
    block = [
        builder.let("asm", builder.import_local("asm", asm.FILE)),
        builder.let("jar", builder.import_local("jar", jar.FILE)),
        builder.let("ibd", builder.import_local("ibd", inarybay_dynamic.FILE)),
        builder.let("ops", builder.field(builder.use("asm"), "ops")),
        builder.let("access", builder.field(builder.use("asm"), "access")),
        builder.let("handle_kinds", builder.field(builder.use("asm"), "handle_kinds")),
        builder.let("array_types", builder.field(builder.use("asm"), "array_types")),
        builder.let(
            "entries",
            builder.module_builder.try_catch_finally(
                builder.sequence(*body),
                (
                    "err",
                    asm_("error_type"),
                    builder.module_builder.panic(
                        builder.concatenate(
                            builder.string("assembler error: "), builder.field(builder.use("err"), "message")
                        )
                    ),
                ),
                None,
            ),
        ),
        builder.return_(
            builder.module_builder.try_catch_finally(
                app,
                (
                    "jerr",
                    builder.field(builder.use("ibd"), "error", "type"),
                    builder.module_builder.panic(
                        builder.concatenate(
                            builder.string("jar error: "),
                            builder.call(builder.field(builder.use("ibd"), "error", "text"), builder.use("jerr")),
                        )
                    ),
                ),
                None,
            )
        ),
    ]
    return [builder.let("k", builder.lower(builder.sequence(*block))), builder.return_(builder.use("k"))]


def _sum(builder, parts):
    out = parts[0]
    for part in parts[1:]:
        out = builder.module_builder.operator_or(out, part)
    return out
