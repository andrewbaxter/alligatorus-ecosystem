"""jvm-classfile-test.atz: compiles a Java source with `javac` (builtins.exec) as the module compiles, reads each of
its class files with jvm-classfile.atz, logs what it holds (the pool, each member with its attributes, each method's
instruction count and frames, decoded attribute by attribute, each re-encoded and compared) and writes it back: the
bytes must be identical, as must each method's re-encoded bytecode. tests/jvm/jvm-classfile-test.att compares the
log (the expected text is JDK 21's javac output, which is what the test environment has)."""

from ..eco_mb import p
from ..model import inarybay_dynamic
from ..model.inarybay_dynamic_test import hex_, hex_fn
from . import classfile, opcodes
from .test_util import check, class_bytes, exec_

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

QUAL = "jvm_classfile_test"


def module(e):
    cf = lambda *fs: e.fld(e.v("cf"), *fs)  # noqa: E731
    ibd = lambda *fs: e.fld(e.v("ibd"), *fs)  # noqa: E731
    log = lambda *parts: e.call(e.mb.log(), e.cat(*parts) if len(parts) > 1 else parts[0])  # noqa: E731
    read = lambda prefix, bytes_: e.call(cf("read_" + prefix), bytes_)  # noqa: E731
    write = lambda prefix, v: e.call(cf("write_" + prefix), v)  # noqa: E731
    utf8 = lambda index: e.call(cf("attr", "utf8_at"), e.tup(e.v("pool"), index))  # noqa: E731
    same = lambda a, b: e.if_else(e.eq(hex_(e, a), hex_(e, b)), e.dstr("same"), e.dstr("differs"))  # noqa: E731
    # the checks run in a lowered block (code run on the dynamic target as the module compiles); a codec error is
    # caught there and panics with its text
    checks = [
        e.let(
            "r",
            exec_(e, "javac", ["-g", "-parameters", "T.java"], [("T.java", e.call(e.mb.eval_str_utf8(), e.s(JAVA)))]),
        ),
        check(e, e.v("r"), "javac"),
    ]
    for name in CLASSES:
        checks.append(e.seq(*_class_checks(e, name, cf, log, read, write, utf8, same)))
    body = [
        e.let("cf", e.import_local("cf", classfile.FILE)),
        e.let("ibd", e.import_local("ibd", inarybay_dynamic.FILE)),
    ]
    hex_fn(e, body)
    body.append(
        e.mb.try_catch_finally(
            e.seq(*checks),
            (
                "__err",
                ibd("error", "type"),
                e.mb.panic(e.cat(e.s("codec error: "), e.call(ibd("error", "text"), e.v("__err")))),
            ),
            None,
        )
    )
    body.append(e.ret(e.int_of(0)))
    return [e.let("k", e.lower(e.seq(*body)))]


def _class_checks(e, name, cf, log, read, write, utf8, same):
    """The statements reading, logging and writing back the class file `name`."""
    top = [log(e.s("file " + name + ".class"))]
    top.append(e.let("bytes", class_bytes(e, e.v("r"), name)))
    top.append(e.let("c", read("class", e.v("bytes"))))
    top.append(e.let("pool", e.fld(e.v("c"), "constant_pool")))
    top.append(log(e.s("version "), e.to_str(e.fld(e.v("c"), "major")), e.s("."), e.to_str(e.fld(e.v("c"), "minor"))))
    top.append(log(e.s("pool entries "), e.to_str(e.fld(e.v("pool"), "len"))))
    top.append(log(e.s("class "), utf8(_class_name(e, e.v("pool"), e.fld(e.v("c"), "this_class")))))
    top.append(log(e.s("super "), utf8(_class_name(e, e.v("pool"), e.fld(e.v("c"), "super_class")))))
    # the kinds of pool entries, counted
    kinds = [name for name, _ in classfile.CP_TAGS]
    for name in kinds:
        top.append(e.let("n_" + name, e.rec(p("v", e.int_of(0)))))
    top.append(
        e.foreach(
            e.v("pool"),
            "entry",
            e.mb.match_of(
                e.v("entry"),
                e.s("__p"),
                [(e.s(name), e.incr(e.fld(e.v("n_" + name), "v"))) for name in kinds],
                None,
            ),
        )
    )
    for name in kinds:
        top.append(
            e.if_only(
                e.mb.operator_gt(e.fld(e.v("n_" + name), "v"), e.int_of(0)),
                log(e.s("  " + name + " "), e.to_str(e.fld(e.v("n_" + name), "v"))),
            )
        )
    for kind in ["fields", "methods"]:
        top.append(log(e.s(kind)))
        top.append(e.foreach(e.fld(e.v("c"), kind), "mem", e.seq(*_member(e, cf, log, read, write, utf8, same))))
    top.append(log(e.s("class attributes")))
    top.append(e.foreach(e.fld(e.v("c"), "attributes"), "attr", _attr(e, cf, log, read, write, utf8, same, "  ")))
    top.append(log(e.s("class bytes "), same(write("class", e.v("c")), e.v("bytes"))))
    return top


def _class_name(e, pool, index):
    """The name index of the `Class` entry at `index`."""
    return e.mb.match_of(
        e.call(e.fld(e.v("cf"), "attr", "entry_at"), e.tup(pool, e.call_m(index, "wrap", e.mb.types_int()))),
        e.s("__c"),
        [(e.s("Class"), e.v("__c"))],
        e.mb.panic(e.s("not a Class entry")),
    )


def _member(e, cf, log, read, write, utf8, same):
    mem = e.v("mem")
    return [
        log(
            e.s("  "),
            utf8(e.fld(mem, "name_index")),
            e.s(" "),
            utf8(e.fld(mem, "descriptor_index")),
            e.s(" flags "),
            e.to_str(e.fld(mem, "access_flags")),
        ),
        e.foreach(e.fld(mem, "attributes"), "attr", _attr(e, cf, log, read, write, utf8, same, "    ")),
    ]


def _attr(e, cf, log, read, write, utf8, same, indent, in_code=False):
    """Logs the attribute `attr` by its decoded body: a Code body with its instructions (re-encoded and compared)
    and its own attributes, a StackMapTable with its frame count, the others with their counts or indexes."""
    body = e.call(cf("attr", "attr_decode"), e.tup(e.v("pool"), e.v("attr")))
    key = "__b" + str(len(indent))
    v = lambda: e.fld(e.v(key), "v")  # noqa: E731
    count = lambda field: e.to_str(e.fld(v(), field, "len"))  # noqa: E731

    def code():
        return e.seq(
            log(
                e.s(indent + "Code stack "),
                e.to_str(e.fld(v(), "max_stack")),
                e.s(" locals "),
                e.to_str(e.fld(v(), "max_locals")),
                e.s(" bytes "),
                count("code"),
                e.s(" handlers "),
                count("exception_table"),
            ),
            e.let("__insns", read("insns", e.fld(v(), "code"))),
            e.let("__names", e.list_new(e.mb.types_string())),
            e.foreach(
                e.v("__insns"),
                "__in",
                e.push(
                    e.v("__names"),
                    e.mb.match_of(
                        e.v("__in"),
                        e.s("__op"),
                        [(e.s(name), e.dstr(name)) for name, _, _ in _TRACED],
                        e.dstr("."),
                    ),
                ),
            ),
            log(
                e.s(indent + "  insns "), e.to_str(e.fld(e.v("__insns"), "len")), e.s(": "), e.join(e.v("__names"), " ")
            ),
            log(e.s(indent + "  insns bytes "), same(write("insns", e.v("__insns")), e.fld(v(), "code"))),
            e.foreach(
                e.fld(v(), "attributes"), "attr", _attr(e, cf, log, read, write, utf8, same, indent + "  ", True)
            ),
        )

    arms = [
        (e.s("Code"), log(e.s(indent + "Code inside Code")) if in_code else code()),
        (e.s("StackMapTable"), log(e.s(indent + "StackMapTable frames "), count("entries"))),
        (e.s("BootstrapMethods"), log(e.s(indent + "BootstrapMethods "), count("methods"))),
        (e.s("Exceptions"), log(e.s(indent + "Exceptions "), count("exceptions"))),
        (e.s("LineNumberTable"), log(e.s(indent + "LineNumberTable "), count("lines"))),
        (e.s("LocalVariableTable"), log(e.s(indent + "LocalVariableTable "), count("entries"))),
        (e.s("LocalVariableTypeTable"), log(e.s(indent + "LocalVariableTypeTable "), count("entries"))),
        (e.s("SourceFile"), log(e.s(indent + "SourceFile "), utf8(e.fld(v(), "sourcefile_index")))),
        (e.s("ConstantValue"), log(e.s(indent + "ConstantValue "), e.to_str(e.fld(v(), "constantvalue_index")))),
        (e.s("Signature"), log(e.s(indent + "Signature "), utf8(e.fld(v(), "signature_index")))),
        (e.s("InnerClasses"), log(e.s(indent + "InnerClasses "), count("classes"))),
        (e.s("EnclosingMethod"), log(e.s(indent + "EnclosingMethod"))),
        (e.s("NestHost"), log(e.s(indent + "NestHost"))),
        (e.s("NestMembers"), log(e.s(indent + "NestMembers "), count("classes"))),
        (e.s("PermittedSubclasses"), log(e.s(indent + "PermittedSubclasses "), count("classes"))),
        (e.s("MethodParameters"), log(e.s(indent + "MethodParameters "), count("parameters"))),
        (e.s("Record"), log(e.s(indent + "Record "), count("components"))),
        (
            e.s("Other"),
            log(
                e.s(indent + "other "),
                utf8(e.fld(e.v(key), "name_index")),
                e.s(" "),
                e.to_str(e.fld(e.v(key), "info", "len")),
            ),
        ),
    ]
    return e.seq(
        e.let("__body", body),
        e.mb.match_of(e.v("__body"), e.s(key), arms, None),
        e.let("__back", e.call(cf("attr", "attr_encode"), e.tup(e.v("pool"), e.v("__body")))),
        log(
            e.s(indent + "  attr bytes "),
            e.if_else(
                e.eq(e.fld(e.v("__back"), "name_index"), e.fld(e.v("attr"), "name_index")),
                same(e.fld(e.v("__back"), "info"), e.fld(e.v("attr"), "info")),
                e.dstr("differs"),
            ),
        ),
    )


# the instructions named in the log (the others print as `.`)
_TRACED = [(name, op, shape) for name, op, shape in opcodes.OPCODES if shape not in (opcodes.NONE, opcodes.U8_LOCAL)]
