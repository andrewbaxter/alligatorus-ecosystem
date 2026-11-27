"""jvm_class_file_test.atz: compiles a Java source with `javac` (builtins.exec) as the module compiles, reads each of
its class files with jvm_class_file.atz, logs what it holds (the pool, each member with its attributes, each method's
instruction count and frames, decoded attribute by attribute, each re-encoded and compared) and writes it back: the
bytes must be identical, as must each method's re-encoded bytecode. tests/jvm/jvm_class_file_test.att compares the
log (the expected text is JDK 21's javac output, which is what the test environment has)."""

import functools

from ..source_builder import entry
from ..target_builder import set_function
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
    string_type = builder.module_builder.types_string()
    # the host functions `check_class` (one class file read, logged and written back) and `log_attribute` (one
    # attribute, a Code body's own attributes by itself again), made a stage below the checks that call them
    top = _imports(builder) + [builder.let("definer", builder.define()), builder.option_type_let()]
    # the report functions' `hex` (`hex_`), read by the bodies (a stage above) from the record `setup`, as the
    # inarybay tests read it
    top += [*report_functions(builder), builder.let("setup", builder.record(*report_exports(builder)))]
    top.append(
        builder.let(
            "log_attribute_definition",
            builder.define_function(builder.use("definer"), QUALIFIER + ".log_attribute"),
        )
    )
    top.append(builder.let("log_attribute", builder.field(builder.use("log_attribute_definition"), "func")))
    error_type = inarybay_dynamic_field("error", "type")
    set_function(
        builder,
        top,
        QUALIFIER,
        "log_attribute",
        builder.record(
            entry("pool", builder.list_type(class_file_field("types", "ConstantPoolEntry"))),
            entry("attribute", class_file_field("types", "Attribute")),
            entry("indent", string_type),
            entry("in_code", builder.module_builder.types_bool()),
        ),
        None,
        _log_attribute_body(builder, class_file_field),
        error_type,
        declare=False,
    )
    set_function(
        builder,
        top,
        QUALIFIER,
        "check_class",
        builder.record(
            entry("name", string_type),
            entry("bytes", builder.list_type(builder.module_builder.builtin("types", "ubyte"))),
        ),
        None,
        _check_class_body(builder, class_file_field),
        error_type,
    )
    top.append(builder.finish(builder.use("definer")))
    top.append(builder.return_(builder.record(entry("check_class", builder.use("check_class")))))
    # the checks run in a lowered block (code run on the dynamic target as the module compiles): javac, then each
    # class's check; a codec error is caught there and panics with its text
    body = _imports(builder)
    body.append(builder.let("class_checks", builder.lower(builder.sequence(*top))))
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
        builder.foreach(
            builder.string_list(*[builder.string(name) for name in CLASSES]),
            "class_name",
            builder.call(
                builder.field(builder.use("class_checks"), "check_class"),
                builder.record(
                    entry("name", builder.use("class_name")),
                    entry(
                        "bytes",
                        class_bytes(
                            builder,
                            builder.use("javac_run"),
                            builder.concatenate(builder.use("class_name"), builder.string(".class")),
                        ),
                    ),
                ),
            ),
        ),
    ]
    body.append(
        builder.module_builder.try_catch_finally(
            builder.sequence(*checks),
            (
                "__error",
                error_type,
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


def _imports(builder):
    """The imports the module's levels each read: jvm_class_file.atz and inarybay_dynamic.atz."""
    return [
        builder.let("class_file", builder.import_local("class_file", class_file.FILE)),
        builder.let("inarybay_dynamic", builder.import_local("inarybay_dynamic", inarybay_dynamic.FILE)),
    ]


def _log(builder, *parts):
    return builder.call(builder.module_builder.log(), builder.concatenate(*parts) if len(parts) > 1 else parts[0])


def _utf8(builder, class_file_field, index):
    return builder.call(class_file_field("attribute", "utf8_at"), builder.tuple(builder.use("pool"), index))


def _same(builder, left, right):
    return builder.if_else(
        builder.equal(hex_(builder, left), hex_(builder, right)),
        builder.string_constant("same"),
        builder.string_constant("differs"),
    )


def _log_attribute_call(builder, attribute, indent, in_code):
    """`log_attribute` of `attribute` at the indent `indent` (an expression), in a Code body or not."""
    return builder.call(
        builder.lower(builder.use("log_attribute")),
        builder.record(
            entry("pool", builder.use("pool")),
            entry("attribute", attribute),
            entry("indent", indent),
            entry("in_code", builder.boolean(in_code)),
        ),
    )


def _check_class_body(builder, class_file_field):
    """`check_class({name, bytes})`: the class file `name` (its bytes `bytes`) read, logged and written back."""
    log = functools.partial(_log, builder)
    utf8 = functools.partial(_utf8, builder, class_file_field)
    parsed = lambda *path: builder.field(builder.use("parsed_class"), *path)  # noqa: E731
    top = _imports(builder) + [
        builder.let("setup", builder.lower(builder.use("setup"))),
        builder.let("bytes", builder.field(builder.use("arg"), "bytes")),
        log(builder.string("file "), builder.field(builder.use("arg"), "name"), builder.string(".class")),
        builder.let("parsed_class", builder.call(class_file_field("read_class"), builder.use("bytes"))),
        builder.let("pool", parsed("constant_pool")),
        log(
            builder.string("version "),
            builder.to_string(parsed("major")),
            builder.string("."),
            builder.to_string(parsed("minor")),
        ),
        log(builder.string("pool entries "), builder.to_string(builder.field(builder.use("pool"), "len"))),
        log(builder.string("class "), utf8(_class_name(builder, builder.use("pool"), parsed("this_class")))),
        log(builder.string("super "), utf8(_class_name(builder, builder.use("pool"), parsed("super_class")))),
    ]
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
    # the fields, then the methods: each member's line and its attributes
    members_type = builder.list_type(class_file_field("types", "Member"))
    top.append(
        builder.foreach(
            builder.list_new(
                builder.record(entry("kind", builder.module_builder.types_string()), entry("members", members_type)),
                *[
                    builder.record(entry("kind", builder.string(kind)), entry("members", parsed(kind)))
                    for kind in ["fields", "methods"]
                ],
            ),
            "member_kind",
            builder.sequence(
                log(builder.field(builder.use("member_kind"), "kind")),
                builder.foreach(
                    builder.field(builder.use("member_kind"), "members"),
                    "member",
                    builder.sequence(*_member(builder, utf8)),
                ),
            ),
        )
    )
    top.append(log(builder.string("class attributes")))
    top.append(
        builder.foreach(
            parsed("attributes"),
            "attribute",
            _log_attribute_call(builder, builder.use("attribute"), builder.string("  "), False),
        )
    )
    top.append(
        log(
            builder.string("class bytes "),
            _same(
                builder,
                builder.call(class_file_field("write_class"), builder.use("parsed_class")),
                builder.use("bytes"),
            ),
        )
    )
    return builder.sequence(*top)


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


def _member(builder, utf8):
    member = builder.use("member")
    return [
        _log(
            builder,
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
            _log_attribute_call(builder, builder.use("attribute"), builder.string("    "), False),
        ),
    ]


def _log_attribute_body(builder, class_file_field):
    """`log_attribute({pool, attribute, indent, in_code})`: logs the attribute by its decoded body (each line
    at `indent`): a Code body with its instructions (re-encoded and compared) and its own attributes (`in_code`, a
    Code among them logged as such), a StackMapTable with its frame count, the others with their counts or indexes."""
    log = functools.partial(_log, builder)
    utf8 = functools.partial(_utf8, builder, class_file_field)
    indent = lambda text: builder.concatenate(builder.use("indent"), builder.string(text))  # noqa: E731
    key = "__decoded"
    body_value = lambda: builder.field(builder.use(key), "value")  # noqa: E731
    count = lambda field: builder.to_string(builder.field(body_value(), field, "len"))  # noqa: E731
    read = lambda prefix, bytes_: builder.call(class_file_field("read_" + prefix), bytes_)  # noqa: E731
    write = lambda prefix, value: builder.call(class_file_field("write_" + prefix), value)  # noqa: E731

    def code():
        return builder.sequence(
            log(
                indent("Code stack "),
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
                indent("  instructions "),
                builder.to_string(builder.field(builder.use("__instructions"), "len")),
                builder.string(": "),
                builder.join(builder.use("__names"), " "),
            ),
            log(
                indent("  instruction bytes "),
                _same(
                    builder, write("instructions", builder.use("__instructions")), builder.field(body_value(), "code")
                ),
            ),
            builder.foreach(
                builder.field(body_value(), "attributes"),
                "__code_attribute",
                _log_attribute_call(
                    builder,
                    builder.use("__code_attribute"),
                    builder.concatenate(builder.use("indent"), builder.string("  ")),
                    True,
                ),
            ),
        )

    arms = [
        (
            builder.string("Code"),
            builder.if_else(builder.use("in_code"), log(indent("Code inside Code")), code()),
        ),
        (builder.string("StackMapTable"), log(indent("StackMapTable frames "), count("entries"))),
        (builder.string("BootstrapMethods"), log(indent("BootstrapMethods "), count("methods"))),
        (builder.string("Exceptions"), log(indent("Exceptions "), count("exceptions"))),
        (builder.string("LineNumberTable"), log(indent("LineNumberTable "), count("lines"))),
        (builder.string("LocalVariableTable"), log(indent("LocalVariableTable "), count("entries"))),
        (builder.string("LocalVariableTypeTable"), log(indent("LocalVariableTypeTable "), count("entries"))),
        (
            builder.string("SourceFile"),
            log(indent("SourceFile "), utf8(builder.field(body_value(), "sourcefile_index"))),
        ),
        (
            builder.string("ConstantValue"),
            log(indent("ConstantValue "), builder.to_string(builder.field(body_value(), "constantvalue_index"))),
        ),
        (builder.string("Signature"), log(indent("Signature "), utf8(builder.field(body_value(), "signature_index")))),
        (builder.string("InnerClasses"), log(indent("InnerClasses "), count("classes"))),
        (builder.string("EnclosingMethod"), log(indent("EnclosingMethod"))),
        (builder.string("NestHost"), log(indent("NestHost"))),
        (builder.string("NestMembers"), log(indent("NestMembers "), count("classes"))),
        (builder.string("PermittedSubclasses"), log(indent("PermittedSubclasses "), count("classes"))),
        (builder.string("MethodParameters"), log(indent("MethodParameters "), count("parameters"))),
        (builder.string("Record"), log(indent("Record "), count("components"))),
        (
            builder.string("Other"),
            log(
                indent("other "),
                utf8(builder.field(builder.use(key), "name_index")),
                builder.string(" "),
                builder.to_string(builder.field(builder.use(key), "info", "len")),
            ),
        ),
    ]
    argument = lambda name: builder.let(name, builder.field(builder.use("arg"), name))  # noqa: E731
    return builder.sequence(
        *_imports(builder),
        argument("pool"),
        argument("attribute"),
        argument("indent"),
        argument("in_code"),
        builder.let("setup", builder.lower(builder.use("setup"))),
        builder.let(
            "__body",
            builder.call(
                class_file_field("attribute", "attribute_decode"),
                builder.tuple(builder.use("pool"), builder.use("attribute")),
            ),
        ),
        builder.module_builder.match_of(builder.use("__body"), builder.string(key), arms, None),
        builder.let(
            "__encoded",
            builder.call(
                class_file_field("attribute", "attribute_encode"),
                builder.tuple(builder.use("pool"), builder.use("__body")),
            ),
        ),
        log(
            indent("  attribute bytes "),
            builder.if_else(
                builder.equal(
                    builder.field(builder.use("__encoded"), "name_index"),
                    builder.field(builder.use("attribute"), "name_index"),
                ),
                _same(
                    builder,
                    builder.field(builder.use("__encoded"), "info"),
                    builder.field(builder.use("attribute"), "info"),
                ),
                builder.string_constant("differs"),
            ),
        ),
    )


# the instructions named in the log (the others print as `.`)
_TRACED = [
    (name, opcode, shape) for name, opcode, shape in opcodes.OPCODES if shape not in (opcodes.NONE, opcodes.U8_LOCAL)
]
