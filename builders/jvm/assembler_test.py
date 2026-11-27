"""jvm_assembler_test.atz: classes assembled with jvm_assembler.atz, run with `java` as the module compiles (the output
logged) and exported as an executable jar app, which tests/jvm/jvm_assembler_test.att runs. The JVM verifies the classes
as it loads them: the frames, the stack depths and the locals the assembler computed must hold. `Main`'s methods cover a
counted loop (conditional jumps, `iinc`), a `tableswitch` and a `lookupswitch`, an exception handler and nested
handlers, a jump past 32 KB of code (widened to `goto_w` behind an inverted condition), long and double constants,
long locals beside int locals across a branch, a string concatenation through `invokedynamic`, a static field, two
marks at one offset reached with different locals, a local index past 255 (`wide`), an interface call, every `dup*`,
`swap` and `pop2` form, arrays, `checkcast`/`instanceof`, `MethodHandle.invokeExact` through an `ldc` handle and a
`throws` declaration; `Base` (abstract, sealed over `Times2` and `Times3` through `permitted`) and its subclasses cover
constructors (`uninitializedThis`, `new` + `<init>` of another class) and a join of two classes to their declared
common superclass through `supers`."""

from ..source_builder import entry
from ..model import inarybay_dynamic
from . import assembler, jar
from .test_utilities import exec_

MAJOR = 65  # Java 21
FAR = 17000  # pairs of iconst_0/pop: 34000 bytes, past a 16-bit branch
OBJECT = "java/lang/Object"
STRING = "java/lang/String"
CLASSES = ["Base", "Times2", "Times3", "Main"]


def module(builder):
    int_type = builder.module_builder.types_int()
    string_type = builder.module_builder.types_string()
    assembler_field = lambda *path: builder.field(builder.use("assembler"), *path)  # noqa: E731
    opcode = lambda name: builder.field(builder.use("opcodes"), name)  # noqa: E731

    def access(*names):
        return _flags_union(builder, [builder.field(builder.use("access"), name) for name in names])

    def boolean_constant(value):
        return builder.module_builder.as_(builder.boolean(value), builder.module_builder.types_bool())

    def method_call(name, argument):
        return builder.call_method(builder.use("method_builder"), name, argument)

    def opcode_instruction(name):
        return method_call("no_operand", opcode(name))

    def local(name, index):
        return method_call("local", builder.tuple(opcode(name), builder.int_of(index)))

    def jump(name, label):
        return method_call("jump", builder.tuple(opcode(name), builder.use(label)))

    def label(name):
        return builder.let(name, method_call("label", builder.tuple()))

    def labels(*names):
        """Statements (to splice: a binding is local to its sequence) binding every label name."""
        return [label(name) for name in names]

    def mark(name):
        return method_call("mark", builder.use(name))

    def push(value):
        return method_call("push_int", builder.int_of(value))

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

    def type_operation(name, class_name):
        return method_call("type_operation", builder.tuple(opcode(name), builder.string(class_name)))

    def new(class_name, descriptor, *arguments):
        """`new cls; dup; args; invokespecial <init>`."""
        return builder.sequence(
            type_operation("new", class_name),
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
                "method_builder",
                builder.call_method(
                    builder.use("class_builder"),
                    "method",
                    builder.record(
                        entry("name", builder.string(name)),
                        entry("descriptor", builder.string(descriptor)),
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
            assembler_field("constant_handle"),
            builder.record(
                entry("kind", builder.field(builder.use("handle_kinds"), kind)),
                entry("owner", builder.string(owner)),
                entry("name", builder.string(name)),
                entry("descriptor", builder.string(descriptor)),
                entry("interface", boolean_constant(False)),
            ),
        )

    def subclass(name, factor):
        """`Times<n> extends Base`: a constructor passing `value` up and `get()` returning `value * factor`."""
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
                field("getfield", "Base", "value", "I"),
                push(factor),
                opcode_instruction("imul"),
                opcode_instruction("ireturn"),
            ),
        ]

    # every dup form, swap and pop2, each leaving one int (the comment: the stack after the form), summed
    duplicate_forms = [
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
        # table_switch(value): 1 -> 10, 2 -> 20, 3 -> 30, else -1 (tableswitch)
        method(
            "table_switch",
            "(I)I",
            access("public", "static"),
            *labels("default_case", "case_1", "case_2", "case_3"),
            local("iload", 0),
            method_call(
                "tableswitch",
                builder.record(
                    entry("default", builder.use("default_case")),
                    entry("low", builder.int_of(1)),
                    entry("high", builder.int_of(3)),
                    entry(
                        "targets",
                        builder.list_new(int_type, builder.use("case_1"), builder.use("case_2"), builder.use("case_3")),
                    ),
                ),
            ),
            *[
                builder.sequence(mark(label_name), push(value), opcode_instruction("ireturn"))
                for label_name, value in [("case_1", 10), ("case_2", 20), ("case_3", 30), ("default_case", -1)]
            ],
        ),
        # lookup_switch(value): 1 -> 1, 1000 -> 2, 1000000 -> 3, else 0 (lookupswitch)
        method(
            "lookup_switch",
            "(I)I",
            access("public", "static"),
            *labels("default_case", "case_1", "case_2", "case_3"),
            local("iload", 0),
            method_call(
                "lookupswitch",
                builder.record(
                    entry("default", builder.use("default_case")),
                    entry(
                        "matches",
                        builder.list_new(int_type, builder.int_of(1), builder.int_of(1000), builder.int_of(1000000)),
                    ),
                    entry(
                        "targets",
                        builder.list_new(int_type, builder.use("case_1"), builder.use("case_2"), builder.use("case_3")),
                    ),
                ),
            ),
            *[
                builder.sequence(mark(label_name), push(value), opcode_instruction("ireturn"))
                for label_name, value in [("case_1", 1), ("case_2", 2), ("case_3", 3), ("default_case", 0)]
            ],
        ),
        # safe(dividend, divisor): dividend / divisor, or -1 on ArithmeticException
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
        # nested(dividend, divisor): dividend / divisor; an ArithmeticException's handler throws null, which the outer
        # handler (covering the inner one, catching everything) turns into -2
        method(
            "nested",
            "(II)I",
            access("public", "static"),
            *labels("inner_start", "inner_end", "inner_handler", "outer_start", "outer_end", "outer_handler"),
            try_catch("inner_start", "inner_end", "inner_handler", "java/lang/ArithmeticException"),
            try_catch("outer_start", "outer_end", "outer_handler", None),
            mark("outer_start"),
            mark("inner_start"),
            local("iload", 0),
            local("iload", 1),
            opcode_instruction("idiv"),
            mark("inner_end"),
            opcode_instruction("ireturn"),
            mark("inner_handler"),
            local("astore", 2),
            opcode_instruction("aconst_null"),
            opcode_instruction("athrow"),
            mark("outer_end"),
            mark("outer_handler"),
            local("astore", 2),
            push(-2),
            opcode_instruction("ireturn"),
        ),
        # far(value): if value == 0 jump past 34000 bytes of code to return value * 2, else fall through them
        method(
            "far",
            "(I)I",
            access("public", "static"),
            label("far"),
            local("iload", 0),
            jump("ifeq", "far"),
            builder.let("far_filler", builder.int_of(0)),
            builder.module_builder.labeled(
                "far_filled",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.module_builder.operator_ge(builder.use("far_filler"), builder.int_of(FAR)),
                            builder.module_builder.return_label("far_filled"),
                        ),
                        opcode_instruction("iconst_0"),
                        opcode_instruction("pop"),
                        builder.increment(builder.use("far_filler")),
                    )
                ),
            ),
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
        # concat(value): "x=" + value + "!" through StringConcatFactory
        method(
            "concat",
            "(I)Ljava/lang/String;",
            access("public", "static"),
            local("iload", 0),
            method_call(
                "invokedynamic",
                builder.record(
                    entry("name", builder.string("makeConcatWithConstants")),
                    entry("descriptor", builder.string("(I)Ljava/lang/String;")),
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
                        "arguments",
                        builder.list_new(
                            assembler_field("constant_type"),
                            builder.call(assembler_field("constant_string"), builder.string("x=\u0001!")),
                        ),
                    ),
                ),
            ),
            opcode_instruction("areturn"),
        ),
        # pick(value, which): new Times2(value) or new Times3(value) into one local, then Base.get() on it (the join is
        # Base)
        method(
            "pick",
            "(II)I",
            access("public", "static"),
            *labels("three", "join"),
            local("iload", 1),
            jump("ifeq", "three"),
            new("Times2", "(I)V", local("iload", 0)),
            local("astore", 2),
            jump("goto", "join"),
            mark("three"),
            new("Times3", "(I)V", local("iload", 0)),
            local("astore", 2),
            mark("join"),
            local("aload", 2),
            invoke("invokevirtual", "Base", "get", "()I"),
            opcode_instruction("ireturn"),
        ),
        # marks(value): labels first_mark and second_mark at one offset, reached with local 1 set on one path only
        method(
            "marks",
            "(I)I",
            access("public", "static"),
            *labels("unset", "first_mark", "second_mark"),
            local("iload", 0),
            jump("ifeq", "unset"),
            push(1),
            local("istore", 1),
            jump("goto", "first_mark"),
            mark("unset"),
            jump("goto", "second_mark"),
            mark("first_mark"),
            mark("second_mark"),
            local("iload", 0),
            opcode_instruction("ireturn"),
        ),
        # wide(value): value + 1 through local 300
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
        # interface_call(): an ArrayList with one element through List's interface methods
        method(
            "interface_call",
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
        # duplicates(): the sum of every form's result
        method(
            "duplicates",
            "()I",
            access("public", "static"),
            *duplicate_forms[0],
            *[builder.sequence(*form, opcode_instruction("iadd")) for form in duplicate_forms[1:]],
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
            type_operation("anewarray", STRING),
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
        # casts(object): its length when it is a String, else -1
        method(
            "casts",
            "(Ljava/lang/Object;)I",
            access("public", "static"),
            label("other"),
            local("aload", 0),
            type_operation("instanceof", STRING),
            jump("ifeq", "other"),
            local("aload", 0),
            type_operation("checkcast", STRING),
            invoke("invokevirtual", STRING, "length", "()I"),
            opcode_instruction("ireturn"),
            mark("other"),
            push(-1),
            opcode_instruction("ireturn"),
        ),
        # handle(value): sum(value) through a MethodHandle constant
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
            println("(I)V", call_main("table_switch", "(I)I", push(2))),
            println("(I)V", call_main("table_switch", "(I)I", push(9))),
            println("(I)V", call_main("lookup_switch", "(I)I", push(1000))),
            println("(I)V", call_main("lookup_switch", "(I)I", push(7))),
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
            println("(I)V", call_main("interface_call", "()I")),
            println("(I)V", call_main("duplicates", "()I")),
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
                "class_builder",
                builder.call(
                    assembler_field("class_new"),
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
            builder.call_method(builder.use("class_builder"), "source", builder.string(name + ".at")),
            *statements,
            builder.let(name + "_bytes", builder.call_method(builder.use("class_builder"), "bytes", builder.tuple())),
        ]

    def bytes_array(name):
        """The class bytes as an array(byte) for `exec`."""
        return [
            builder.let(name + "_list", builder.list_new(builder.module_builder.types_byte())),
            builder.foreach(
                builder.use(name + "_bytes"),
                "byte",
                builder.push(
                    builder.use(name + "_list"),
                    builder.call_method(builder.use("byte"), "wrap", builder.module_builder.types_byte()),
                ),
            ),
            builder.let(
                name + "_array", builder.call(builder.eval_builtin("bytes_from_list"), builder.use(name + "_list"))
            ),
        ]

    body = [
        builder.let(
            "supers",
            builder.map_new(
                string_type,
                string_type,
                entry("Base", builder.string(OBJECT)),
                entry("Times2", builder.string("Base")),
                entry("Times3", builder.string("Base")),
            ),
        ),
        *class_(
            "Base",
            OBJECT,
            access("public", "super", "abstract"),
            builder.call_method(builder.use("class_builder"), "permitted", builder.string("Times2")),
            builder.call_method(builder.use("class_builder"), "permitted", builder.string("Times3")),
            builder.call_method(
                builder.use("class_builder"),
                "field",
                builder.record(
                    entry("name", builder.string("value")),
                    entry("descriptor", builder.string("I")),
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
                field("putfield", "Base", "value", "I"),
                opcode_instruction("return"),
            ),
            method("get", "()I", access("public", "abstract")),
        ),
        *class_("Times2", "Base", access("public", "super", "final"), *subclass("Times2", 2)),
        *class_("Times3", "Base", access("public", "super", "final"), *subclass("Times3", 3)),
        *class_(
            "Main",
            OBJECT,
            access("public", "super"),
            builder.call_method(
                builder.use("class_builder"),
                "field",
                builder.record(
                    entry("name", builder.string("counter")),
                    entry("descriptor", builder.string("I")),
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
                [(name + ".class", builder.use(name + "_array")) for name in CLASSES],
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
            builder.field(builder.use("jar"), "arguments_type"),
        ),
    )
    block = [
        builder.let("assembler", builder.import_local("assembler", assembler.FILE)),
        builder.let("jar", builder.import_local("jar", jar.FILE)),
        builder.let("inarybay_dynamic", builder.import_local("inarybay_dynamic", inarybay_dynamic.FILE)),
        builder.let("opcodes", builder.field(builder.use("assembler"), "opcodes")),
        builder.let("access", builder.field(builder.use("assembler"), "access")),
        builder.let("handle_kinds", builder.field(builder.use("assembler"), "handle_kinds")),
        builder.let("array_types", builder.field(builder.use("assembler"), "array_types")),
        builder.let(
            "entries",
            builder.module_builder.try_catch_finally(
                builder.sequence(*body),
                (
                    "error",
                    assembler_field("error_type"),
                    builder.module_builder.panic(
                        builder.concatenate(
                            builder.string("assembler error: "), builder.field(builder.use("error"), "message")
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
                    "jar_error",
                    builder.field(builder.use("inarybay_dynamic"), "error", "type"),
                    builder.module_builder.panic(
                        builder.concatenate(
                            builder.string("jar error: "),
                            builder.call(
                                builder.field(builder.use("inarybay_dynamic"), "error", "text"),
                                builder.use("jar_error"),
                            ),
                        )
                    ),
                ),
                None,
            )
        ),
    ]
    return [builder.let("result", builder.lower(builder.sequence(*block))), builder.return_(builder.use("result"))]


def _flags_union(builder, parts):
    out = parts[0]
    for part in parts[1:]:
        out = builder.module_builder.operator_or(out, part)
    return out
