"""jvm_class_file_test.atz: compiles a Java source with `javac` (builtins.exec) as the module compiles, reads each of
its class files with jvm_class_file.atz, logs what it holds (the pool, each member with its attributes, each method's
instruction count and frames, decoded attribute by attribute, each re-encoded and compared) and writes it back: the
bytes must be identical, as must each method's re-encoded bytecode. tests/jvm/jvm_class_file_test.att compares the
log (the expected text is JDK 21's javac output, which is what the test environment has)."""

from ..source_builder import entry
from ..model import inarybay_dynamic
from ..model.inarybay_dynamic_test import hex_, report_exports, report_functions
from . import class_file, opcodes
from .test_utilities import check, class_bytes, exec_

# Every constant pool kind javac emits for plain code (Long and Double take two slots), both switch forms, a
# handler, invokedynamic for a lambda and a string concatenation, nested loops, a static field with a ConstantValue
# and a `wide` instruction (iinc with a large constant); and every modeled attribute: a `throws` clause
# (Exceptions), a generic field and method (Signature) and a generic local (LocalVariableTypeTable), a record
# (Record, in T$Point), a sealed interface (PermittedSubclasses, in T$Shape), an anonymous class (EnclosingMethod, in
# T$1), the nest (NestHost, NestMembers, InnerClasses), `-parameters` (MethodParameters) and an annotation
# (RuntimeVisibleAnnotations and Deprecated: not modeled, `Other`).
JAVA = r"""
import java.util.ArrayList;
import java.util.List;
import java.util.function.IntUnaryOperator;

public class T {
    static final long BIG = 1234567890123L;
    static final double RATE = 2.5;
    static final float HALF = 0.5f;
    static final int LIMIT = 17;
    static int counter;
    static List<String> names;

    record Point(int x, int y) {}

    sealed interface Shape permits Circle, Square {
        double area();
    }

    record Circle(double r) implements Shape {
        public double area() { return Math.PI * r * r; }
    }

    static final class Square implements Shape {
        final double side;
        Square(double side) { this.side = side; }
        public double area() { return side * side; }
    }

    static int parse(String s) throws java.io.IOException {
        if (s.isEmpty()) throw new java.io.IOException("empty");
        return Integer.parseInt(s);
    }

    static <E extends Comparable<E>> E max(E a, E b) {
        return a.compareTo(b) >= 0 ? a : b;
    }

    @Deprecated
    static int sizes() {
        List<Integer> sizes = new ArrayList<>();
        sizes.add(LIMIT);
        return sizes.size();
    }

    static Runnable bump() {
        return new Runnable() {
            public void run() { counter++; }
        };
    }

    static int dense(int x) {
        switch (x) {
            case 1: return 10;
            case 2: return 20;
            case 3: return 30;
            case 4: return 40;
            default: return -1;
        }
    }

    static int sparse(int x) {
        switch (x) {
            case 1: return 1;
            case 1000: return 2;
            case 1000000: return 3;
            default: return 0;
        }
    }

    static long loop(int n) {
        long acc = 0;
        for (int i = 0; i < n; i++) {
            for (int j = 0; j < i; j++) {
                acc += (long) i * j;
            }
            i += 1000;
            i -= 1000;
        }
        return acc + BIG;
    }

    static double safe(String s) {
        try {
            return Double.parseDouble(s) * RATE;
        } catch (NumberFormatException e) {
            return -RATE;
        }
    }

    static String show(int x, Object o) {
        IntUnaryOperator twice = v -> v * 2;
        return "x=" + twice.applyAsInt(x) + " o=" + o + " h=" + HALF;
    }

    public static void main(String[] args) {
        counter = dense(3) + sparse(1000) + (int) loop(5);
        Shape shape = args.length > 0 ? new Circle(1) : new Square(2);
        counter += new Point(1, 2).x() + (int) shape.area() + sizes() + max(3, 4);
        bump().run();
        try {
            counter += parse("7");
        } catch (java.io.IOException e) {
            counter = -1;
        }
        System.out.println(show(counter, args.length) + " " + safe("4"));
    }
}
"""
# the class files read back (javac's names for the nested classes; `T$1` the anonymous Runnable)
CLASSES = ["T", "T$Point", "T$Shape", "T$1"]

QUALIFIER = "jvm_class_file_test"


def module(builder):
    class_file_field = lambda *path: builder.field(builder.use("class_file"), *path)  # noqa: E731
    inarybay_dynamic_field = lambda *path: builder.field(builder.use("inarybay_dynamic"), *path)  # noqa: E731

    def log(*parts):
        return builder.call(builder.module_builder.log(), builder.concatenate(*parts) if len(parts) > 1 else parts[0])

    read = lambda prefix, bytes_: builder.call(class_file_field("read_" + prefix), bytes_)  # noqa: E731
    write = lambda prefix, value: builder.call(class_file_field("write_" + prefix), value)  # noqa: E731

    def utf8(index):
        return builder.call(class_file_field("attribute", "utf8_at"), builder.tuple(builder.use("pool"), index))

    def same(left, right):
        return builder.if_else(
            builder.equal(hex_(builder, left), hex_(builder, right)),
            builder.string_constant("same"),
            builder.string_constant("differs"),
        )

    # the checks run in a lowered block (code run on the dynamic target as the module compiles); a codec error is
    # caught there and panics with its text
    checks = [
        builder.let(
            "javac_run",
            exec_(
                builder,
                "javac",
                ["-g", "-parameters", "T.java"],
                [("T.java", builder.call(builder.module_builder.eval_str_utf8(), builder.string(JAVA)))],
            ),
        ),
        check(builder, builder.use("javac_run"), "javac"),
    ]
    for name in CLASSES:
        checks.append(builder.sequence(*_class_checks(builder, name, class_file_field, log, read, write, utf8, same)))
    body = [
        builder.let("class_file", builder.import_local("class_file", class_file.FILE)),
        builder.let("inarybay_dynamic", builder.import_local("inarybay_dynamic", inarybay_dynamic.FILE)),
    ]
    # the report functions' `hex` (`hex_`): defined a stage earlier and returned as the record `setup`, as the
    # inarybay tests' setup returns them
    body.append(
        builder.let(
            "setup",
            builder.lower(
                builder.sequence(
                    # `error_text` reads inarybay_dynamic's error kinds
                    builder.let("inarybay_dynamic", builder.import_local("inarybay_dynamic", inarybay_dynamic.FILE)),
                    builder.let("definer", builder.define()),
                    builder.option_type_let(),
                    *report_functions(builder),
                    builder.finish(builder.use("definer")),
                    builder.return_(builder.record(*report_exports(builder))),
                )
            ),
        )
    )
    body.append(
        builder.module_builder.try_catch_finally(
            builder.sequence(*checks),
            (
                "__error",
                inarybay_dynamic_field("error", "type"),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("codec error: "),
                        builder.call(inarybay_dynamic_field("error", "text"), builder.use("__error")),
                    )
                ),
            ),
            None,
        )
    )
    body.append(builder.return_(builder.int_of(0)))
    return [builder.let("checked", builder.lower(builder.sequence(*body)))]


def _class_checks(builder, name, class_file_field, log, read, write, utf8, same):
    """The statements reading, logging and writing back the class file `name`."""
    top = [log(builder.string("file " + name + ".class"))]
    top.append(builder.let("bytes", class_bytes(builder, builder.use("javac_run"), name)))
    top.append(builder.let("parsed_class", read("class", builder.use("bytes"))))
    top.append(builder.let("pool", builder.field(builder.use("parsed_class"), "constant_pool")))
    top.append(
        log(
            builder.string("version "),
            builder.to_string(builder.field(builder.use("parsed_class"), "major")),
            builder.string("."),
            builder.to_string(builder.field(builder.use("parsed_class"), "minor")),
        )
    )
    top.append(log(builder.string("pool entries "), builder.to_string(builder.field(builder.use("pool"), "len"))))
    top.append(
        log(
            builder.string("class "),
            utf8(_class_name(builder, builder.use("pool"), builder.field(builder.use("parsed_class"), "this_class"))),
        )
    )
    top.append(
        log(
            builder.string("super "),
            utf8(_class_name(builder, builder.use("pool"), builder.field(builder.use("parsed_class"), "super_class"))),
        )
    )
    # the kinds of pool entries, counted
    kinds = [name for name, _ in class_file.CONSTANT_POOL_TAGS]
    for name in kinds:
        top.append(builder.let("count_" + name, builder.record(entry("value", builder.int_of(0)))))
    top.append(
        builder.foreach(
            builder.use("pool"),
            "entry",
            builder.module_builder.match_of(
                builder.use("entry"),
                builder.string("__payload"),
                [
                    (builder.string(name), builder.increment(builder.field(builder.use("count_" + name), "value")))
                    for name in kinds
                ],
                None,
            ),
        )
    )
    for name in kinds:
        top.append(
            builder.if_only(
                builder.module_builder.operator_gt(
                    builder.field(builder.use("count_" + name), "value"), builder.int_of(0)
                ),
                log(
                    builder.string("  " + name + " "),
                    builder.to_string(builder.field(builder.use("count_" + name), "value")),
                ),
            )
        )
    for kind in ["fields", "methods"]:
        top.append(log(builder.string(kind)))
        top.append(
            builder.foreach(
                builder.field(builder.use("parsed_class"), kind),
                "member",
                builder.sequence(*_member(builder, class_file_field, log, read, write, utf8, same)),
            )
        )
    top.append(log(builder.string("class attributes")))
    top.append(
        builder.foreach(
            builder.field(builder.use("parsed_class"), "attributes"),
            "attribute",
            _attribute(builder, class_file_field, log, read, write, utf8, same, "  "),
        )
    )
    top.append(
        log(builder.string("class bytes "), same(write("class", builder.use("parsed_class")), builder.use("bytes")))
    )
    return top


def _class_name(builder, pool, index):
    """The name index of the `Class` entry at `index`."""
    return builder.module_builder.match_of(
        builder.call(
            builder.field(builder.use("class_file"), "attribute", "entry_at"),
            builder.tuple(pool, builder.call_method(index, "wrap", builder.module_builder.types_int())),
        ),
        builder.string("__name_index"),
        [(builder.string("Class"), builder.use("__name_index"))],
        builder.module_builder.panic(builder.string("not a Class entry")),
    )


def _member(builder, class_file_field, log, read, write, utf8, same):
    member = builder.use("member")
    return [
        log(
            builder.string("  "),
            utf8(builder.field(member, "name_index")),
            builder.string(" "),
            utf8(builder.field(member, "descriptor_index")),
            builder.string(" flags "),
            builder.to_string(builder.field(member, "access_flags")),
        ),
        builder.foreach(
            builder.field(member, "attributes"),
            "attribute",
            _attribute(builder, class_file_field, log, read, write, utf8, same, "    "),
        ),
    ]


def _attribute(builder, class_file_field, log, read, write, utf8, same, indent, in_code=False):
    """Logs the attribute `attribute` by its decoded body: a Code body with its instructions (re-encoded and compared)
    and its own attributes, a StackMapTable with its frame count, the others with their counts or indexes."""
    body = builder.call(
        class_file_field("attribute", "attribute_decode"), builder.tuple(builder.use("pool"), builder.use("attribute"))
    )
    key = "__decoded_" + str(len(indent))
    body_value = lambda: builder.field(builder.use(key), "value")  # noqa: E731
    count = lambda field: builder.to_string(builder.field(body_value(), field, "len"))  # noqa: E731

    def code():
        return builder.sequence(
            log(
                builder.string(indent + "Code stack "),
                builder.to_string(builder.field(body_value(), "max_stack")),
                builder.string(" locals "),
                builder.to_string(builder.field(body_value(), "max_locals")),
                builder.string(" bytes "),
                count("code"),
                builder.string(" handlers "),
                count("exception_table"),
            ),
            builder.let("__instructions", read("instructions", builder.field(body_value(), "code"))),
            builder.let("__names", builder.list_new(builder.module_builder.types_string())),
            builder.foreach(
                builder.use("__instructions"),
                "__instruction",
                builder.push(
                    builder.use("__names"),
                    builder.module_builder.match_of(
                        builder.use("__instruction"),
                        builder.string("__operand"),
                        [(builder.string(name), builder.string_constant(name)) for name, _, _ in _TRACED],
                        builder.string_constant("."),
                    ),
                ),
            ),
            log(
                builder.string(indent + "  instructions "),
                builder.to_string(builder.field(builder.use("__instructions"), "len")),
                builder.string(": "),
                builder.join(builder.use("__names"), " "),
            ),
            log(
                builder.string(indent + "  instruction bytes "),
                same(write("instructions", builder.use("__instructions")), builder.field(body_value(), "code")),
            ),
            builder.foreach(
                builder.field(body_value(), "attributes"),
                "attribute",
                _attribute(builder, class_file_field, log, read, write, utf8, same, indent + "  ", True),
            ),
        )

    arms = [
        (builder.string("Code"), log(builder.string(indent + "Code inside Code")) if in_code else code()),
        (builder.string("StackMapTable"), log(builder.string(indent + "StackMapTable frames "), count("entries"))),
        (builder.string("BootstrapMethods"), log(builder.string(indent + "BootstrapMethods "), count("methods"))),
        (builder.string("Exceptions"), log(builder.string(indent + "Exceptions "), count("exceptions"))),
        (builder.string("LineNumberTable"), log(builder.string(indent + "LineNumberTable "), count("lines"))),
        (builder.string("LocalVariableTable"), log(builder.string(indent + "LocalVariableTable "), count("entries"))),
        (
            builder.string("LocalVariableTypeTable"),
            log(builder.string(indent + "LocalVariableTypeTable "), count("entries")),
        ),
        (
            builder.string("SourceFile"),
            log(builder.string(indent + "SourceFile "), utf8(builder.field(body_value(), "sourcefile_index"))),
        ),
        (
            builder.string("ConstantValue"),
            log(
                builder.string(indent + "ConstantValue "),
                builder.to_string(builder.field(body_value(), "constantvalue_index")),
            ),
        ),
        (
            builder.string("Signature"),
            log(builder.string(indent + "Signature "), utf8(builder.field(body_value(), "signature_index"))),
        ),
        (builder.string("InnerClasses"), log(builder.string(indent + "InnerClasses "), count("classes"))),
        (builder.string("EnclosingMethod"), log(builder.string(indent + "EnclosingMethod"))),
        (builder.string("NestHost"), log(builder.string(indent + "NestHost"))),
        (builder.string("NestMembers"), log(builder.string(indent + "NestMembers "), count("classes"))),
        (builder.string("PermittedSubclasses"), log(builder.string(indent + "PermittedSubclasses "), count("classes"))),
        (builder.string("MethodParameters"), log(builder.string(indent + "MethodParameters "), count("parameters"))),
        (builder.string("Record"), log(builder.string(indent + "Record "), count("components"))),
        (
            builder.string("Other"),
            log(
                builder.string(indent + "other "),
                utf8(builder.field(builder.use(key), "name_index")),
                builder.string(" "),
                builder.to_string(builder.field(builder.use(key), "info", "len")),
            ),
        ),
    ]
    return builder.sequence(
        builder.let("__body", body),
        builder.module_builder.match_of(builder.use("__body"), builder.string(key), arms, None),
        builder.let(
            "__encoded",
            builder.call(
                class_file_field("attribute", "attribute_encode"),
                builder.tuple(builder.use("pool"), builder.use("__body")),
            ),
        ),
        log(
            builder.string(indent + "  attribute bytes "),
            builder.if_else(
                builder.equal(
                    builder.field(builder.use("__encoded"), "name_index"),
                    builder.field(builder.use("attribute"), "name_index"),
                ),
                same(builder.field(builder.use("__encoded"), "info"), builder.field(builder.use("attribute"), "info")),
                builder.string_constant("differs"),
            ),
        ),
    )


# the instructions named in the log (the others print as `.`)
_TRACED = [
    (name, opcode, shape) for name, opcode, shape in opcodes.OPCODES if shape not in (opcodes.NONE, opcodes.U8_LOCAL)
]
