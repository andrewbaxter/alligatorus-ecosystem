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
    int_type = builder.module_builder.types_int()
    string_type = builder.module_builder.types_string()
    assembler = lambda *fs: builder.field(builder.use("assembler"), *fs)  # noqa: E731
    opcode = lambda name: builder.field(builder.use("ops"), name)  # noqa: E731

    def access(*names):
        return _flags_union(builder, [builder.field(builder.use("access"), name) for name in names])

    def boolean_constant(value):
        return builder.module_builder.as_(builder.boolean(value), builder.module_builder.types_bool())

    def method_call(name, argument):
        return builder.call_method(builder.use("m"), name, argument)

    def opcode_instruction(name):
        return method_call("op", opcode(name))

    def local(name, index):
        return method_call("local", builder.tuple(opcode(name), builder.int_of(index)))

    def jump(name, label):
        return method_call("jump", builder.tuple(opcode(name), builder.use(label)))

    def label(name):
        return builder.let(name, method_call("label", builder.tuple()))

    def labels(*names):
        """Statements (to splice: a binding is local to its sequence) binding every label name."""
        return [label(n) for n in names]

    def mark(name):
        return method_call("mark", builder.use(name))

    def push(n):
        return method_call("push_int", builder.int_of(n))

    def invoke(name, owner, method_name, descriptor, interface=False):
        return method_call(
            "invoke",
            builder.tuple(
                opcode(name),
                builder.string(owner),
                builder.string(method_name),
                builder.string(descriptor),
                boolean_constant(interface),
            ),
        )

    def field(name, owner, field_name, descriptor):
        return method_call(
            "field",
            builder.tuple(opcode(name), builder.string(owner), builder.string(field_name), builder.string(descriptor)),
        )

    def type_op(name, class_name):
        return method_call("type_op", builder.tuple(opcode(name), builder.string(class_name)))

    def new(class_name, descriptor, *arguments):
        """`new cls; dup; args; invokespecial <init>`."""
        return builder.sequence(
            type_op("new", class_name),
            opcode_instruction("dup"),
            *arguments,
            invoke("invokespecial", class_name, "<init>", descriptor),
        )

    def try_catch(start, end, handler, catch):
        return method_call(
            "try_catch",
            builder.record(
                entry("start", builder.use(start)),
                entry("end", builder.use(end)),
                entry("handler", builder.use(handler)),
                entry(
                    "catch",
                    (
                        builder.option_none(string_type)
                        if catch is None
                        else builder.option_some(string_type, builder.string(catch))
                    ),
                ),
            ),
        )

    def method(name, descriptor, flags, *statements):
        return builder.sequence(
            builder.let(
                "m",
                builder.call_method(
                    builder.use("c"),
                    "method",
                    builder.record(
                        entry("name", builder.string(name)),
                        entry("desc", builder.string(descriptor)),
                        entry("flags", flags),
                    ),
                ),
            ),
            *statements,
        )

    def println(descriptor, *push_):
        return builder.sequence(
            field("getstatic", "java/lang/System", "out", "Ljava/io/PrintStream;"),
            *push_,
            invoke("invokevirtual", "java/io/PrintStream", "println", descriptor),
        )

    def call_main(name, descriptor, *arguments):
        return builder.sequence(*arguments, invoke("invokestatic", "Main", name, descriptor))

    def handle(kind, owner, name, descriptor):
        return builder.call(
            assembler("c_handle"),
            builder.record(
                entry("kind", builder.field(builder.use("handle_kinds"), kind)),
                entry("owner", builder.string(owner)),
                entry("name", builder.string(name)),
                entry("desc", builder.string(descriptor)),
                entry("itf", boolean_constant(False)),
            ),
        )

    def subclass(name, factor):
        """`Pt<n> extends Base`: a constructor passing `x` up and `get()` returning `x * factor`."""
        return [
            method(
                "<init>",
                "(I)V",
                access("public"),
                local("aload", 0),
                local("iload", 1),
                invoke("invokespecial", "Base", "<init>", "(I)V"),
                opcode_instruction("return"),
            ),
            method(
                "get",
                "()I",
                access("public"),
                local("aload", 0),
                field("getfield", "Base", "x", "I"),
                push(factor),
                opcode_instruction("imul"),
                opcode_instruction("ireturn"),
            ),
        ]

    # every dup form, swap and pop2, each leaving one int (the comment: the stack after the form), summed
    dups = [
        # dup: [2 2]
        [opcode_instruction("iconst_2"), opcode_instruction("dup"), opcode_instruction("imul")],  # 4
        # dup_x1: [2 1 2]
        [
            opcode_instruction("iconst_1"),
            opcode_instruction("iconst_2"),
            opcode_instruction("dup_x1"),
            opcode_instruction("iadd"),
            opcode_instruction("imul"),
        ],  # 6
        # dup_x2 over three ints: [3 1 2 3]
        [
            opcode_instruction("iconst_1"),
            opcode_instruction("iconst_2"),
            opcode_instruction("iconst_3"),
            opcode_instruction("dup_x2"),
            opcode_instruction("iadd"),
            opcode_instruction("iadd"),
            opcode_instruction("imul"),
        ],  # 18
        # dup_x2 over a long: [3 1L 3]
        [
            opcode_instruction("lconst_1"),
            opcode_instruction("iconst_3"),
            opcode_instruction("dup_x2"),
            opcode_instruction("i2l"),
            opcode_instruction("ladd"),
            opcode_instruction("l2i"),
            opcode_instruction("iadd"),
        ],  # 7
        # dup2 over two ints: [1 2 1 2]
        [
            opcode_instruction("iconst_1"),
            opcode_instruction("iconst_2"),
            opcode_instruction("dup2"),
            opcode_instruction("iadd"),
            opcode_instruction("iadd"),
            opcode_instruction("iadd"),
        ],  # 6
        # dup2 over a long: [1L 1L]
        [
            opcode_instruction("lconst_1"),
            opcode_instruction("dup2"),
            opcode_instruction("ladd"),
            opcode_instruction("l2i"),
        ],  # 2
        # dup2_x1 over three ints: [2 3 1 2 3]
        [
            opcode_instruction("iconst_1"),
            opcode_instruction("iconst_2"),
            opcode_instruction("iconst_3"),
            opcode_instruction("dup2_x1"),
        ]
        + [opcode_instruction("iadd")] * 4,  # 11
        # dup2_x1 over an int and a long: [1L 3 1L]
        [
            opcode_instruction("iconst_3"),
            opcode_instruction("lconst_1"),
            opcode_instruction("dup2_x1"),
            opcode_instruction("l2i"),
            opcode_instruction("iadd"),
            opcode_instruction("i2l"),
            opcode_instruction("ladd"),
            opcode_instruction("l2i"),
        ],
        # dup2_x2 over four ints: [3 4 1 2 3 4]
        [
            opcode_instruction("iconst_1"),
            opcode_instruction("iconst_2"),
            opcode_instruction("iconst_3"),
            opcode_instruction("iconst_4"),
            opcode_instruction("dup2_x2"),
        ]
        + [opcode_instruction("iadd")] * 5,  # 17
        # dup2_x2, a long over two ints: [1L 1 2 1L]
        [
            opcode_instruction("iconst_1"),
            opcode_instruction("iconst_2"),
            opcode_instruction("lconst_1"),
            opcode_instruction("dup2_x2"),
            opcode_instruction("l2i"),
            opcode_instruction("iadd"),
            opcode_instruction("iadd"),
        ]
        + [opcode_instruction("i2l"), opcode_instruction("ladd"), opcode_instruction("l2i")],  # 5
        # dup2_x2, two ints over a long: [2 3 1L 2 3]
        [
            opcode_instruction("lconst_1"),
            opcode_instruction("iconst_2"),
            opcode_instruction("iconst_3"),
            opcode_instruction("dup2_x2"),
            opcode_instruction("iadd"),
            opcode_instruction("i2l"),
            opcode_instruction("ladd"),
        ]
        + [opcode_instruction("l2i"), opcode_instruction("iadd"), opcode_instruction("iadd")],  # 11
        # dup2_x2 over two longs: [2L 1L 2L]
        [
            opcode_instruction("lconst_1"),
            method_call(
                "push_long", builder.module_builder.as_(builder.number(2), builder.module_builder.types_long())
            ),
            opcode_instruction("dup2_x2"),
            opcode_instruction("ladd"),
        ]
        + [opcode_instruction("ladd"), opcode_instruction("l2i")],  # 5
        # swap: [2 1]
        [
            opcode_instruction("iconst_1"),
            opcode_instruction("iconst_2"),
            opcode_instruction("swap"),
            opcode_instruction("isub"),
        ],  # 1
        # pop2 over two ints, over a long
        [push(7), opcode_instruction("iconst_1"), opcode_instruction("iconst_2"), opcode_instruction("pop2")],  # 7
        [push(8), opcode_instruction("lconst_1"), opcode_instruction("pop2")],  # 8
    ]

    main_methods = [
        # sum(n): acc = 0; for i in 0..n: acc += i
        method(
            "sum",
            "(I)I",
            access("public", "static"),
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
            opcode_instruction("iadd"),
            local("istore", 1),
            method_call("iinc", builder.tuple(builder.int_of(2), builder.int_of(1))),
            jump("goto", "loop"),
            mark("end"),
            local("iload", 1),
            opcode_instruction("ireturn"),
        ),
        # sw(x): 1 -> 10, 2 -> 20, 3 -> 30, else -1 (tableswitch)
        method(
            "sw",
            "(I)I",
            access("public", "static"),
            *labels("definer", "c1", "c2", "c3"),
            local("iload", 0),
            method_call(
                "tableswitch",
                builder.record(
                    entry("default", builder.use("definer")),
                    entry("low", builder.int_of(1)),
                    entry("high", builder.int_of(3)),
                    entry(
                        "targets", builder.list_new(int_type, builder.use("c1"), builder.use("c2"), builder.use("c3"))
                    ),
                ),
            ),
            *[
                builder.sequence(mark(n), push(v), opcode_instruction("ireturn"))
                for n, v in [("c1", 10), ("c2", 20), ("c3", 30), ("definer", -1)]
            ],
        ),
        # sw2(x): 1 -> 1, 1000 -> 2, 1000000 -> 3, else 0 (lookupswitch)
        method(
            "sw2",
            "(I)I",
            access("public", "static"),
            *labels("definer", "c1", "c2", "c3"),
            local("iload", 0),
            method_call(
                "lookupswitch",
                builder.record(
                    entry("default", builder.use("definer")),
                    entry(
                        "matches",
                        builder.list_new(int_type, builder.int_of(1), builder.int_of(1000), builder.int_of(1000000)),
                    ),
                    entry(
                        "targets", builder.list_new(int_type, builder.use("c1"), builder.use("c2"), builder.use("c3"))
                    ),
                ),
            ),
            *[
                builder.sequence(mark(n), push(v), opcode_instruction("ireturn"))
                for n, v in [("c1", 1), ("c2", 2), ("c3", 3), ("definer", 0)]
            ],
        ),
        # safe(a, b): a / b, or -1 on ArithmeticException
        method(
            "safe",
            "(II)I",
            access("public", "static"),
            *labels("start", "end", "handler"),
            try_catch("start", "end", "handler", "java/lang/ArithmeticException"),
            mark("start"),
            local("iload", 0),
            local("iload", 1),
            opcode_instruction("idiv"),
            mark("end"),
            opcode_instruction("ireturn"),
            mark("handler"),
            local("astore", 2),
            push(-1),
            opcode_instruction("ireturn"),
        ),
        # nested(a, b): a / b; an ArithmeticException's handler throws null, which the outer handler (covering the
        # inner one, catching everything) turns into -2
        method(
            "nested",
            "(II)I",
            access("public", "static"),
            *labels("s1", "e1", "h1", "s2", "e2", "h2"),
            try_catch("s1", "e1", "h1", "java/lang/ArithmeticException"),
            try_catch("s2", "e2", "h2", None),
            mark("s2"),
            mark("s1"),
            local("iload", 0),
            local("iload", 1),
            opcode_instruction("idiv"),
            mark("e1"),
            opcode_instruction("ireturn"),
            mark("h1"),
            local("astore", 2),
            opcode_instruction("aconst_null"),
            opcode_instruction("athrow"),
            mark("e2"),
            mark("h2"),
            local("astore", 2),
            push(-2),
            opcode_instruction("ireturn"),
        ),
        # far(x): if x == 0 jump past 34000 bytes of code to return x * 2, else fall through them
        method(
            "far",
            "(I)I",
            access("public", "static"),
            label("far"),
            local("iload", 0),
            jump("ifeq", "far"),
            *[builder.sequence(opcode_instruction("iconst_0"), opcode_instruction("pop")) for _ in range(FAR)],
            mark("far"),
            local("iload", 0),
            push(2),
            opcode_instruction("imul"),
            opcode_instruction("ireturn"),
        ),
        # longs(): 1234567890123 + 1
        method(
            "longs",
            "()J",
            access("public", "static"),
            method_call(
                "push_long",
                builder.module_builder.as_(builder.number(1234567890123), builder.module_builder.types_long()),
            ),
            opcode_instruction("lconst_1"),
            opcode_instruction("ladd"),
            opcode_instruction("lreturn"),
        ),
        # doubles(): 1.5 + 1.0
        method(
            "doubles",
            "()D",
            access("public", "static"),
            method_call(
                "push_double",
                builder.module_builder.as_(
                    builder.number(0x3FF8000000000000), builder.module_builder.builtin("types", "ulong")
                ),
            ),
            opcode_instruction("dconst_1"),
            opcode_instruction("dadd"),
            opcode_instruction("dreturn"),
        ),
        # slots(x): a long copied to locals 2-3 beside an int in local 4, both live across a branch: 2 * x
        method(
            "slots",
            "(J)J",
            access("public", "static"),
            label("skip"),
            local("lload", 0),
            local("lstore", 2),
            push(5),
            local("istore", 4),
            local("iload", 4),
            jump("ifeq", "skip"),
            local("lload", 2),
            local("lload", 0),
            opcode_instruction("ladd"),
            opcode_instruction("lreturn"),
            mark("skip"),
            local("lload", 2),
            opcode_instruction("lreturn"),
        ),
        # concat(x): "x=" + x + "!" through StringConcatFactory
        method(
            "concat",
            "(I)Ljava/lang/String;",
            access("public", "static"),
            local("iload", 0),
            method_call(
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
                            assembler("const_type"), builder.call(assembler("c_string"), builder.string("x=\u0001!"))
                        ),
                    ),
                ),
            ),
            opcode_instruction("areturn"),
        ),
        # pick(x, which): new Pt2(x) or new Pt3(x) into one local, then Base.get() on it (the join is Base)
        method(
            "pick",
            "(II)I",
            access("public", "static"),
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
            opcode_instruction("ireturn"),
        ),
        # marks(x): labels a and b at one offset, reached with local 1 set on one path only
        method(
            "marks",
            "(I)I",
            access("public", "static"),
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
            opcode_instruction("ireturn"),
        ),
        # wide(x): x + 1 through local 300
        method(
            "wide",
            "(I)I",
            access("public", "static"),
            local("iload", 0),
            local("istore", 300),
            local("iload", 300),
            push(1),
            opcode_instruction("iadd"),
            opcode_instruction("ireturn"),
        ),
        # iface(): an ArrayList with one element through List's interface methods
        method(
            "iface",
            "()I",
            access("public", "static"),
            new("java/util/ArrayList", "()V"),
            local("astore", 0),
            local("aload", 0),
            method_call("push_string", builder.string("a")),
            invoke("invokeinterface", "java/util/List", "add", "(Ljava/lang/Object;)Z"),
            opcode_instruction("pop"),
            local("aload", 0),
            invoke("invokeinterface", "java/util/List", "size", "()I", True),
            opcode_instruction("ireturn"),
        ),
        # dups(): the sum of every form's result
        method(
            "dups",
            "()I",
            access("public", "static"),
            *dups[0],
            *[builder.sequence(*form, opcode_instruction("iadd")) for form in dups[1:]],
            opcode_instruction("ireturn"),
        ),
        # arrays(): int[3] with 7 at 1 -> 7 + 3; String[2] with "hey" at 0 -> + 3
        method(
            "arrays",
            "()I",
            access("public", "static"),
            push(3),
            method_call("newarray", builder.field(builder.use("array_types"), "int")),
            local("astore", 0),
            local("aload", 0),
            push(1),
            push(7),
            opcode_instruction("iastore"),
            local("aload", 0),
            push(1),
            opcode_instruction("iaload"),
            local("aload", 0),
            opcode_instruction("arraylength"),
            opcode_instruction("iadd"),
            push(2),
            type_op("anewarray", STRING),
            local("astore", 1),
            local("aload", 1),
            push(0),
            method_call("push_string", builder.string("hey")),
            opcode_instruction("aastore"),
            local("aload", 1),
            push(0),
            opcode_instruction("aaload"),
            invoke("invokevirtual", STRING, "length", "()I"),
            opcode_instruction("iadd"),
            opcode_instruction("ireturn"),
        ),
        # casts(o): o's length when it is a String, else -1
        method(
            "casts",
            "(Ljava/lang/Object;)I",
            access("public", "static"),
            label("other"),
            local("aload", 0),
            type_op("instanceof", STRING),
            jump("ifeq", "other"),
            local("aload", 0),
            type_op("checkcast", STRING),
            invoke("invokevirtual", STRING, "length", "()I"),
            opcode_instruction("ireturn"),
            mark("other"),
            push(-1),
            opcode_instruction("ireturn"),
        ),
        # handle(x): sum(x) through a MethodHandle constant
        method(
            "handle",
            "(I)I",
            access("public", "static"),
            method_call("ldc", handle("invoke_static", "Main", "sum", "(I)I")),
            local("iload", 0),
            invoke("invokevirtual", "java/lang/invoke/MethodHandle", "invokeExact", "(I)I"),
            opcode_instruction("ireturn"),
        ),
        # thrower(): declares IOException
        method(
            "thrower",
            "()V",
            access("public", "static"),
            method_call("throws", builder.string("java/io/IOException")),
            opcode_instruction("return"),
        ),
        # main: prints every result; counter counts the prints
        method(
            "main",
            "([Ljava/lang/String;)V",
            access("public", "static"),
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
                    method_call(
                        "push_long", builder.module_builder.as_(builder.number(21), builder.module_builder.types_long())
                    ),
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
            println(
                "(I)V", call_main("casts", "(Ljava/lang/Object;)I", method_call("push_string", builder.string("abc")))
            ),
            println("(I)V", call_main("casts", "(Ljava/lang/Object;)I", new(OBJECT, "()V"))),
            println("(I)V", call_main("handle", "(I)I", push(4))),
            call_main("thrower", "()V"),
            # counter = 26; print it
            push(26),
            field("putstatic", "Main", "counter", "I"),
            println("(I)V", field("getstatic", "Main", "counter", "I")),
            opcode_instruction("return"),
        ),
    ]

    def class_(name, super_name, flags, *statements):
        """Statements assembling the class `name` and binding its bytes as `<name>_bytes`."""
        return [
            builder.let(
                "c",
                builder.call(
                    assembler("class_new"),
                    builder.record(
                        entry("name", builder.string(name)),
                        entry("super_name", builder.string(super_name)),
                        entry("interfaces", builder.list_new(string_type)),
                        entry("flags", flags),
                        entry("major", builder.int_of(MAJOR)),
                        entry("supers", builder.use("supers")),
                    ),
                ),
            ),
            builder.call_method(builder.use("c"), "source", builder.string(name + ".at")),
            *statements,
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
                string_type,
                string_type,
                entry("Base", builder.string(OBJECT)),
                entry("Pt2", builder.string("Base")),
                entry("Pt3", builder.string("Base")),
            ),
        ),
        *class_(
            "Base",
            OBJECT,
            access("public", "super", "abstract"),
            builder.call_method(builder.use("c"), "permitted", builder.string("Pt2")),
            builder.call_method(builder.use("c"), "permitted", builder.string("Pt3")),
            builder.call_method(
                builder.use("c"),
                "field",
                builder.record(
                    entry("name", builder.string("x")),
                    entry("desc", builder.string("I")),
                    entry("flags", access("public")),
                ),
            ),
            method(
                "<init>",
                "(I)V",
                access("public"),
                local("aload", 0),
                invoke("invokespecial", OBJECT, "<init>", "()V"),
                local("aload", 0),
                local("iload", 1),
                field("putfield", "Base", "x", "I"),
                opcode_instruction("return"),
            ),
            method("get", "()I", access("public", "abstract")),
        ),
        *class_("Pt2", "Base", access("public", "super", "final"), *subclass("Pt2", 2)),
        *class_("Pt3", "Base", access("public", "super", "final"), *subclass("Pt3", 3)),
        *class_(
            "Main",
            OBJECT,
            access("public", "super"),
            builder.call_method(
                builder.use("c"),
                "field",
                builder.record(
                    entry("name", builder.string("counter")),
                    entry("desc", builder.string("I")),
                    entry("flags", access("public", "static")),
                ),
            ),
            *main_methods,
        ),
        *[statement for name in CLASSES for statement in bytes_array(name)],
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
        builder.let("assembler", builder.import_local("assembler", asm.FILE)),
        builder.let("jar", builder.import_local("jar", jar.FILE)),
        builder.let("inarybay_dynamic", builder.import_local("inarybay_dynamic", inarybay_dynamic.FILE)),
        builder.let("ops", builder.field(builder.use("assembler"), "ops")),
        builder.let("access", builder.field(builder.use("assembler"), "access")),
        builder.let("handle_kinds", builder.field(builder.use("assembler"), "handle_kinds")),
        builder.let("array_types", builder.field(builder.use("assembler"), "array_types")),
        builder.let(
            "entries",
            builder.module_builder.try_catch_finally(
                builder.sequence(*body),
                (
                    "err",
                    assembler("error_type"),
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
                    builder.field(builder.use("inarybay_dynamic"), "error", "type"),
                    builder.module_builder.panic(
                        builder.concatenate(
                            builder.string("jar error: "),
                            builder.call(
                                builder.field(builder.use("inarybay_dynamic"), "error", "text"), builder.use("jerr")
                            ),
                        )
                    ),
                ),
                None,
            )
        ),
    ]
    return [builder.let("k", builder.lower(builder.sequence(*block))), builder.return_(builder.use("k"))]


def _flags_union(builder, parts):
    out = parts[0]
    for part in parts[1:]:
        out = builder.module_builder.operator_or(out, part)
    return out
