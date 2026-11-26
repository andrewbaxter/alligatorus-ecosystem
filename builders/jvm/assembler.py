"""jvm_assembler.atz: an assembler over jvm_class_file.atz on the dynamic target: what ASM's ClassWriter does for the
compiler today (docs/java-target.md). A class is built from fields and methods whose instructions name labels,
constants and members; `bytes` interns the constant pool, resolves the labels (widening jumps that leave the 16-bit
range), computes `max_stack`, `max_locals` and the `StackMapTable` frames by a worklist fixpoint over the
instructions' frames, and writes the class file.

`class_new({name, super_name, interfaces, flags, major, supers})` -> a class builder (names are internal names,
`a/b/C`; `major` is 50 or more; `supers` maps a class name to its superclass for every class the caller knows, so
that two object types joining at a control-flow merge get their nearest common superclass):
- `c.field({name, descriptor, flags})`; `c.method({name, descriptor, flags})` -> a method builder; `c.source(file)` sets
the
  SourceFile attribute; `c.permitted(name)` adds a PermittedSubclasses entry; `c.pool_slots(())` -> the constant
  pool slots interned so far; `c.bytes(())` -> list(ubyte), throwing `error_type` (`{message}`) when the class
  exceeds a class file limit: code length, `max_stack`, `max_locals`, exception table and line number entries (each
  65535), pool slots (65534), interfaces, fields and methods (65535 each), parameter slots (255), a local index
  (65535), an `iinc` delta (16 bits), a line number (65535); the class file codec's own refusal is folded in.
A method builder `m` (an abstract or native method gets no Code attribute and must have no instructions):
- `m.label(())` -> a label (an int); `m.mark(label)` places it at the current position; `m.line(n)` records the
  source line of what follows; `m.throws(name)` adds an Exceptions entry;
- `m.no_operand(opcode)`: an instruction without operands (`opcodes.<mnemonic>` are the opcodes); `m.local((opcode,
index))`:
  `iload`..`astore` (the `wide` form when the index needs it); `m.iinc((index, delta))`; `m.push_int(n)`:
  the shortest of `iconst_*`, `bipush`, `sipush`, `ldc`; `m.push_long(n)`, `m.push_float(bits)`,
  `m.push_double(bits)`, `m.push_string(s)`, `m.push_class(name)` (`ldc`/`ldc_w`/`ldc2_w` of a pool constant);
  `m.ldc(constant)` for any `constant` (`constant_int(n)`, `constant_long(n)`, `constant_float(bits)`,
  `constant_double(bits)`, `constant_string(s)`, `constant_class(name)`, `constant_method_type(descriptor)`,
  `constant_handle({kind, owner, name, descriptor, interface})`: `handle_kinds.<kind>`; kind 9 implies `interface`);
- `m.field((opcode, owner, name, descriptor))`: `getstatic`, `putstatic`, `getfield`, `putfield`;
  `m.invoke((opcode, owner, name, descriptor, interface))`: `invokevirtual`, `invokespecial`, `invokestatic`,
  `invokeinterface` (`interface`: the owner is an interface; `invokeinterface` implies it); `m.invokedynamic({name,
  descriptor, handle, arguments})`: `invokedynamic` with a bootstrap method handle (`constant_handle`) and its arguments
  (`const`s); `m.type_operation((opcode, name))`: `new`, `anewarray`, `checkcast`, `instanceof`; `m.newarray(code)`
  (`array_types.<name>`); `m.multianewarray((descriptor, dimensions))`;
- `m.jump((opcode, label))`: `goto`, `ifeq`.. `ifnonnull`; `m.tableswitch({default, low, high, targets})`;
  `m.lookupswitch({default, matches, targets})` (matches strictly increasing); `m.try_catch({start, end, handler,
  catch})` (labels, `start` before `end`; `catch` an option of a class name: none catches everything).

The analysis starts from the method's descriptor and runs every instruction's effect on its incoming frame,
merging the result into each successor's frame (a jump target, a switch target, the next instruction, the handlers
covering it with the exception on an empty stack) and revisiting an instruction whose frame changed, until no frame
changes. A join of two object types is their nearest common superclass through `supers` (a name not in `supers` has
`java/lang/Object` as its superclass, which is how the JVM verifier treats interfaces too); two array types join by
element (`[` + the join of reference elements, `java/lang/Object` otherwise); `null` joins to the other type;
different kinds join to `top`. A long or double local occupies its slot and the slot after it, which the locals
list holds as `top`. A `full_frame` is written at every branch target, handler start and widened-jump fall-through,
from the frame of the first real instruction at that offset. Caller bugs are panics: an operand stack underflow, a
local read before it is written, an opcode of the wrong family for the call, `invokespecial <init>` on an
initialized value, a label jumped to, switched to or used by a handler but never marked (or marked twice), a label
or a `line` after the last instruction, an empty handler range, code no path reaches, instructions on an abstract
or native method, a method without instructions, `jsr`/`ret`, a class version below 50.

A record is copied when passed to a function here, so the mutable state of a frame (its stack's height and depth),
the statistics and the pool's next slot live in lists."""

from ..source_builder import entry
from ..model import inarybay_dynamic
from ..model.inarybay_shorthands import Library
from ..target_builder import body, return_method
from . import assembler_tables, class_file, opcodes
from .assembler_tables import OP, int_switch

FILE = "jvm_assembler.atz"
QUALIFIER = "jvm_assembler"

VERIFICATION_TYPE_UNITS = ["top", "int", "float", "long", "double", "null", "uninitialized_this"]
INSTRUCTION_KINDS = {
    "no_operand": [("opcode", "int")],
    "local": [("opcode", "int"), ("index", "int")],
    "iinc": [("index", "int"), ("delta", "int")],
    "push": [("opcode", "int"), ("value", "int")],
    "ldc": [("index", "int"), ("two_slots", "bool"), ("type", "verification_type")],
    "field": [("opcode", "int"), ("index", "int"), ("descriptor", "string")],
    "invoke": [
        ("opcode", "int"),
        ("index", "int"),
        ("owner", "string"),
        ("name", "string"),
        ("descriptor", "string"),
        ("interface", "bool"),
    ],
    "type_operation": [("opcode", "int"), ("index", "int"), ("name", "string")],
    "invoke_dynamic": [("index", "int"), ("descriptor", "string")],
    "newarray": [("atype", "int")],
    "multianewarray": [("index", "int"), ("name", "string"), ("dimensions", "int")],
    "jump": [("opcode", "int"), ("target", "int")],
    "tableswitch": [("default", "int"), ("low", "int"), ("high", "int"), ("targets", "int_list")],
    "lookupswitch": [("default", "int"), ("matches", "int_list"), ("targets", "int_list")],
    "mark": [("label", "int")],
    "line": [("line", "int")],
}
CONSTANT_KINDS = {
    "int": [("value", "int")],
    "long": [("value", "long")],
    "float": [("bits", "uint")],
    "double": [("bits", "ulong")],
    "string": [("value", "string")],
    "class": [("name", "string")],
    "method_type": [("descriptor", "string")],
    "handle": [
        ("kind", "int"),
        ("owner", "string"),
        ("name", "string"),
        ("descriptor", "string"),
        ("interface", "bool"),
    ],
}
OBJECT = "java/lang/Object"
THROWABLE = "java/lang/Throwable"
ATTRIBUTE_NAMES = [
    "Code",
    "StackMapTable",
    "LineNumberTable",
    "BootstrapMethods",
    "SourceFile",
    "Exceptions",
    "PermittedSubclasses",
]
U16_MAX = 65535
# a `Long` or `Double` constant takes two slots; the pool count (one more than the slots) is a u16
POOL_SLOTS_MAX = 65534

POOL_FUNCTIONS = [
    "pool_intern",
    "pool_utf8",
    "pool_class",
    "pool_string",
    "pool_method_type",
    "pool_int",
    "pool_long",
    "pool_float",
    "pool_double",
    "pool_name_and_type",
    "pool_field_reference",
    "pool_method_reference",
    "pool_handle",
    "pool_invoke_dynamic",
    "pool_constant",
]
FUNCTIONS = [
    *POOL_FUNCTIONS,
    "put_u1",
    "put_u2",
    "put_u4",
    "byte_slice",
    "descriptor_type",
    "field_type",
    "method_signature",
    "array_element",
    "class_descriptor",
    "argument_slots",
    "verification_type_width",
    "verification_type_same",
    "join_names",
    "verification_type_merge",
    "frame_copy",
    "frame_merge",
    "stack_pop",
    "stack_push",
    "set_local",
    "get_local",
    "pop_arguments",
    "push_return",
    "initialize_object",
    "effect",
    "instruction_size",
    "layout",
    "check_labels",
    "emit",
    "analyze",
    "verification_type_of",
    "frames_of",
    "class_new",
    "constant_int",
    "constant_long",
    "constant_float",
    "constant_double",
    "constant_string",
    "constant_class",
    "constant_method_type",
    "constant_handle",
]

_suffix_counter = iter(range(1, 1000000))


def _unique_suffix():
    return str(next(_suffix_counter))


class AssemblerShorthands:
    """Shorthands over the builder for this module: types, the union values and the imported class file library."""

    def __init__(self, builder, library):
        self.builder = builder
        self.library = library
        self.int = library.int_type()
        self.long = library.long_type()
        self.string_type = library.string_type()
        self.bool = library.bool_type()
        self.ubyte = library.ubyte_type()
        self.ushort = builder.module_builder.builtin("types", "ushort")
        self.uint = builder.module_builder.builtin("types", "uint")
        self.ulong = builder.module_builder.builtin("types", "ulong")
        self.bytes = library.ubytes_type()
        self.int_list = builder.list_type(self.int)
        # map values are boxed
        self.int_box = builder.module_builder.types_int_box()

    def field_type(self, name):
        """A field type by its short name (signatures, module level)."""
        if name == "verification_type":
            return self.library.union_type("verification_type")
        if name == "int_list":
            return self.int_list
        return {
            "int": self.int,
            "long": self.long,
            "string": self.string_type,
            "bool": self.bool,
            "uint": self.uint,
            "ulong": self.ulong,
        }[name]

    def int_of(self, value):
        return self.builder.int_of(value)

    def ushort_of(self, value):
        return self.builder.call_method(value, "wrap", self.ushort)

    def ubyte_of(self, value):
        return self.builder.call_method(value, "wrap", self.ubyte)

    def class_file(self, *path):
        """A member of the class file library, lowered into a body."""
        return self.builder.lower(self.builder.field(self.builder.use("class_file"), *path))

    def class_file_type(self, name):
        return self.class_file("types", name)

    def class_file_signature_type(self, name):
        """A type of the class file library in a signature (module level: not lowered)."""
        return self.builder.field(self.builder.use("class_file"), "types", name)

    def construct(self, union, variant, payload):
        return self.builder.call(self.class_file("constructors", union + "_" + variant), payload)

    def verification_type(self, tag, **fields):
        """A verification type value."""
        library = self.library
        if tag in VERIFICATION_TYPE_UNITS:
            return library.union_value("verification_type", tag, library.make("verification_type_unit"))
        return library.union_value(
            "verification_type",
            tag,
            library.make("verification_type_" + tag, *[entry(key, value) for key, value in fields.items()]),
        )

    def instruction(self, kind, **fields):
        """An assembler instruction value."""
        library = self.library
        return library.union_value(
            "instruction",
            kind,
            library.make("instruction_" + kind, *[entry(key, value) for key, value in fields.items()]),
        )

    def is_variant(self, value, union, tag):
        """Whether the union value `value` is the variant `tag`."""
        builder, library = self.builder, self.library
        return builder.module_builder.match_of(
            value,
            builder.string("__variant_" + _unique_suffix()),
            [(builder.string(tag), library.true())],
            library.false(),
        )

    def match(self, value, key, arms, fallback):
        builder = self.builder
        return builder.module_builder.match_of(
            value, builder.string(key), [(builder.string(tag), expr) for tag, expr in arms], fallback
        )

    def get(self, list_, index):
        return self.builder.call_method(list_, "get", index)

    def set_at(self, list_, index, value):
        return self.builder.call_method(list_, "set", self.builder.tuple(index, value))

    def length(self, list_):
        return self.builder.field(list_, "len")

    def add(self, left, right):
        return self.builder.module_builder.operator_add(left, right)

    def subtract(self, left, right):
        return self.builder.module_builder.operator_sub(left, right)

    def multiply(self, left, right):
        return self.builder.module_builder.operator_mul(left, right)

    def less(self, left, right):
        return self.builder.module_builder.operator_lt(left, right)

    def greater(self, left, right):
        return self.builder.module_builder.operator_gt(left, right)

    def greater_equal(self, left, right):
        return self.builder.module_builder.operator_ge(left, right)

    def less_equal(self, left, right):
        return self.builder.module_builder.operator_le(left, right)

    def bitwise_and(self, left, right):
        return self.builder.module_builder.operator_and(left, right)

    def unsigned_shift_right(self, left, right):
        return self.builder.module_builder.operator_ushr(left, right)

    def remainder(self, left, right):
        return self.builder.module_builder.operator_mod(left, right)

    def set(self, place, value):
        return self.builder.module_builder.set(place, value)

    def argument_element(self, index):
        return self.library.argument_element(index)

    def argument(self, *path):
        return self.library.argument(*path)

    def inner(self, *path):
        return self.builder.field(self.builder.use("inner"), *path)

    def statistic_max(self, statistics, index, value):
        """`statistics[index] = max(statistics[index], value)` (statistics: [max_stack, max_locals])."""
        return self.builder.if_only(
            self.greater(value, self.get(statistics, self.int_of(index))),
            self.set_at(statistics, self.int_of(index), value),
        )

    def height(self, frame):
        return self.get(self.builder.field(frame, "height_depth"), self.int_of(0))

    def depth(self, frame):
        return self.get(self.builder.field(frame, "height_depth"), self.int_of(1))

    def set_height(self, frame, value):
        return self.set_at(self.builder.field(frame, "height_depth"), self.int_of(0), value)

    def set_depth(self, frame, value):
        return self.set_at(self.builder.field(frame, "height_depth"), self.int_of(1), value)

    def padding(self, position):
        """The padding to a 4-byte boundary at `position`."""
        return self.remainder(self.subtract(self.int_of(4), self.remainder(position, self.int_of(4))), self.int_of(4))


# --- records and unions ---


def records(builder, library, shorthands, top):
    library.record(top, "verification_type_unit")
    library.implement(top, "verification_type_unit")
    library.record(top, "verification_type_uninitialized")
    library.implement(
        top, "verification_type_uninitialized", entry("offset", shorthands.int), entry("name", shorthands.string_type)
    )
    library.record(top, "verification_type_object")
    library.implement(top, "verification_type_object", entry("name", shorthands.string_type))
    library.union(top, "verification_type")
    for tag in VERIFICATION_TYPE_UNITS:
        library.variant(top, "verification_type", tag, "verification_type_unit")
    library.variant(top, "verification_type", "uninitialized", "verification_type_uninitialized")
    library.variant(top, "verification_type", "object", "verification_type_object")
    for kind, fields in INSTRUCTION_KINDS.items():
        library.record(top, "instruction_" + kind)
        library.implement(
            top, "instruction_" + kind, *[entry(name, shorthands.field_type(type_name)) for name, type_name in fields]
        )
    library.union(top, "instruction")
    for kind in INSTRUCTION_KINDS:
        library.variant(top, "instruction", kind, "instruction_" + kind)
    for kind, fields in CONSTANT_KINDS.items():
        library.record(top, "constant_" + kind)
        library.implement(
            top, "constant_" + kind, *[entry(name, shorthands.field_type(type_name)) for name, type_name in fields]
        )
    library.union(top, "constant")
    for kind in CONSTANT_KINDS:
        library.variant(top, "constant", kind, "constant_" + kind)
    verification_type_list = builder.list_type(library.union_type("verification_type"))
    library.record(top, "frame")
    library.implement(
        top,
        "frame",
        entry("locals", verification_type_list),
        entry("stack", verification_type_list),
        entry("height_depth", shorthands.int_list),
    )
    library.record(top, "signature")
    library.implement(
        top,
        "signature",
        entry("arguments", verification_type_list),
        entry("return_type", library.option_type(library.union_type("verification_type"))),
    )
    library.record(top, "parsed")
    library.implement(
        top, "parsed", entry("type", library.union_type("verification_type")), entry("next", shorthands.int)
    )
    library.record(top, "handler")
    library.implement(
        top,
        "handler",
        entry("start", shorthands.int),
        entry("end", shorthands.int),
        entry("handler", shorthands.int),
        entry("catch", library.option_type(shorthands.string_type)),
    )
    library.record(top, "field_definition")
    library.implement(
        top,
        "field_definition",
        entry("name", shorthands.string_type),
        entry("descriptor", shorthands.string_type),
        entry("flags", shorthands.int),
    )
    library.record(top, "bootstrap_method_entry")
    library.implement(
        top, "bootstrap_method_entry", entry("handle", shorthands.int), entry("arguments", shorthands.int_list)
    )
    library.record(top, "error")
    library.implement(top, "error", entry("message", shorthands.string_type))
    library.record(top, "layout")
    library.implement(
        top,
        "layout",
        entry("offsets", shorthands.int_list),
        entry("label_positions", shorthands.int_list),
        entry("label_indexes", shorthands.int_list),
        entry("wide", builder.list_type(shorthands.bool)),
        entry("size", shorthands.int_list),
    )
    library.record(top, "flow")
    library.implement(
        top,
        "flow",
        entry("frames", builder.list_type(library.record_type("frame"))),
        entry("has_frame", builder.list_type(shorthands.bool)),
        entry("targets", builder.list_type(shorthands.bool)),
    )
    library.record(top, "pool_state")
    library.implement(
        top,
        "pool_state",
        entry("entries", builder.list_type(builder.field(builder.use("class_file"), "types", "ConstantPoolEntry"))),
        entry("keys", builder.map_type(shorthands.string_type, shorthands.int_box)),
        entry("slots", shorthands.int_list),
    )
    library.record(top, "class_arguments")
    library.implement(
        top,
        "class_arguments",
        entry("name", shorthands.string_type),
        entry("super_name", shorthands.string_type),
        entry("interfaces", builder.list_type(shorthands.string_type)),
        entry("flags", shorthands.int),
        entry("major", shorthands.int),
        entry("supers", builder.map_type(shorthands.string_type, shorthands.string_type)),
    )
    library.record(top, "member_arguments")
    library.implement(
        top,
        "member_arguments",
        entry("name", shorthands.string_type),
        entry("descriptor", shorthands.string_type),
        entry("flags", shorthands.int),
    )
    library.record(top, "invokedynamic_arguments")
    library.implement(
        top,
        "invokedynamic_arguments",
        entry("name", shorthands.string_type),
        entry("descriptor", shorthands.string_type),
        entry("handle", library.union_type("constant")),
        entry("arguments", builder.list_type(library.union_type("constant"))),
    )
    library.record(top, "tableswitch_arguments")
    library.implement(
        top,
        "tableswitch_arguments",
        entry("default", shorthands.int),
        entry("low", shorthands.int),
        entry("high", shorthands.int),
        entry("targets", shorthands.int_list),
    )
    library.record(top, "lookupswitch_arguments")
    library.implement(
        top,
        "lookupswitch_arguments",
        entry("default", shorthands.int),
        entry("matches", shorthands.int_list),
        entry("targets", shorthands.int_list),
    )
    library.record(top, "handle_arguments")
    library.implement(
        top,
        "handle_arguments",
        entry("kind", shorthands.int),
        entry("owner", shorthands.string_type),
        entry("name", shorthands.string_type),
        entry("descriptor", shorthands.string_type),
        entry("interface", shorthands.bool),
    )
    library.record(top, "analyze_arguments")
    library.implement(
        top,
        "analyze_arguments",
        entry("instructions", builder.list_type(library.union_type("instruction"))),
        entry("layout", library.record_type("layout")),
        entry("handlers", builder.list_type(library.record_type("handler"))),
        entry("descriptor", shorthands.string_type),
        entry("is_static", shorthands.bool),
        entry("is_constructor", shorthands.bool),
        entry("class_name", shorthands.string_type),
        entry("statistics", shorthands.int_list),
        entry("supers", builder.map_type(shorthands.string_type, shorthands.string_type)),
        entry("signatures", builder.map_type(shorthands.string_type, library.record_type("signature"))),
    )
    library.record(top, "effect_arguments")
    library.implement(
        top,
        "effect_arguments",
        entry("frame", library.record_type("frame")),
        entry("instruction", library.union_type("instruction")),
        entry("offset", shorthands.int),
        entry("class_name", shorthands.string_type),
        entry("statistics", shorthands.int_list),
        entry("signatures", builder.map_type(shorthands.string_type, library.record_type("signature"))),
    )
    library.record(top, "check_arguments")
    library.implement(
        top,
        "check_arguments",
        entry("instructions", builder.list_type(library.union_type("instruction"))),
        entry("layout", library.record_type("layout")),
        entry("handlers", builder.list_type(library.record_type("handler"))),
        entry("label_count", shorthands.int),
    )


# --- the constant pool: functions over `pool_state` ---


def pool_functions(builder, library, shorthands, top):
    """`pool_state {entries, keys, slots: [next]}` interns constant pool entries by a canonical key; a `Long` or
    `Double` takes two slots. `pool_<kind>((state, ...))` -> the entry's index."""
    pool_state_type = library.record_type("pool_state")
    pool_state = shorthands.argument_element(0)
    library.define_function(
        top,
        "pool_intern",
        builder.tuple(
            pool_state_type,
            shorthands.string_type,
            shorthands.class_file_signature_type("ConstantPoolEntry"),
            shorthands.int,
        ),
        shorthands.int,
        body(
            builder,
            builder.if_only(
                builder.call_method(builder.field(pool_state, "keys"), "has", shorthands.argument_element(1)),
                return_method(
                    builder,
                    builder.module_builder.as_(
                        builder.call_method(builder.field(pool_state, "keys"), "get", shorthands.argument_element(1)),
                        shorthands.int,
                    ),
                ),
            ),
            builder.let("__index", shorthands.get(builder.field(pool_state, "slots"), shorthands.int_of(0))),
            builder.push(builder.field(pool_state, "entries"), shorthands.argument_element(2)),
            builder.call_method(
                builder.field(pool_state, "keys"),
                "put",
                builder.tuple(
                    shorthands.argument_element(1),
                    builder.module_builder.as_(builder.use("__index"), shorthands.int_box),
                ),
            ),
            shorthands.set_at(
                builder.field(pool_state, "slots"),
                shorthands.int_of(0),
                shorthands.add(builder.use("__index"), shorthands.argument_element(3)),
            ),
            return_method(builder, builder.use("__index")),
        ),
    )

    def intern(key, pool_entry, width):
        return library.call("pool_intern", pool_state, key, pool_entry, shorthands.int_of(width))

    def call(name, *arguments):
        return library.call(name, pool_state, *arguments)

    library.define_function(
        top,
        "pool_utf8",
        builder.tuple(pool_state_type, shorthands.string_type),
        shorthands.int,
        builder.sequence(
            builder.return_(
                intern(
                    builder.concatenate(builder.string("U:"), shorthands.argument_element(1)),
                    shorthands.construct(
                        "ConstantPoolEntry",
                        "Utf8",
                        builder.call(shorthands.class_file("mutf8_encode"), shorthands.argument_element(1)),
                    ),
                    1,
                )
            )
        ),
    )
    for name, tag, prefix in [
        ("pool_class", "Class", "C:"),
        ("pool_string", "String", "S:"),
        ("pool_method_type", "MethodType", "T:"),
    ]:
        library.define_function(
            top,
            name,
            builder.tuple(pool_state_type, shorthands.string_type),
            shorthands.int,
            builder.sequence(
                builder.return_(
                    intern(
                        builder.concatenate(builder.string(prefix), shorthands.argument_element(1)),
                        shorthands.construct(
                            "ConstantPoolEntry",
                            tag,
                            shorthands.ushort_of(call("pool_utf8", shorthands.argument_element(1))),
                        ),
                        1,
                    )
                )
            ),
        )
    for name, tag, prefix, value_type, width in [
        ("pool_int", "Integer", "I:", shorthands.int, 1),
        ("pool_long", "Long", "J:", shorthands.long, 2),
        ("pool_float", "Float", "F:", shorthands.uint, 1),
        ("pool_double", "Double", "D:", shorthands.ulong, 2),
    ]:
        library.define_function(
            top,
            name,
            builder.tuple(pool_state_type, value_type),
            shorthands.int,
            builder.sequence(
                builder.return_(
                    intern(
                        builder.concatenate(builder.string(prefix), builder.to_string(shorthands.argument_element(1))),
                        shorthands.construct("ConstantPoolEntry", tag, shorthands.argument_element(1)),
                        width,
                    )
                )
            ),
        )
    library.define_function(
        top,
        "pool_name_and_type",
        builder.tuple(pool_state_type, shorthands.string_type, shorthands.string_type),
        shorthands.int,
        builder.sequence(
            builder.return_(
                intern(
                    builder.concatenate(
                        builder.string("N:"),
                        shorthands.argument_element(1),
                        builder.string(":"),
                        shorthands.argument_element(2),
                    ),
                    shorthands.construct(
                        "ConstantPoolEntry",
                        "NameAndType",
                        builder.module_builder.as_(
                            builder.record(
                                entry(
                                    "name_index",
                                    shorthands.ushort_of(call("pool_utf8", shorthands.argument_element(1))),
                                ),
                                entry(
                                    "descriptor_index",
                                    shorthands.ushort_of(call("pool_utf8", shorthands.argument_element(2))),
                                ),
                            ),
                            shorthands.class_file_type("NameAndType"),
                        ),
                    ),
                    1,
                )
            )
        ),
    )

    def member_reference(tag):
        return shorthands.construct(
            "ConstantPoolEntry",
            tag,
            builder.module_builder.as_(
                builder.record(
                    entry("class_index", shorthands.ushort_of(call("pool_class", shorthands.argument_element(1)))),
                    entry(
                        "name_and_type_index",
                        shorthands.ushort_of(
                            call("pool_name_and_type", shorthands.argument_element(2), shorthands.argument_element(3))
                        ),
                    ),
                ),
                shorthands.class_file_type("MemberReference"),
            ),
        )

    library.define_function(
        top,
        "pool_field_reference",
        builder.tuple(pool_state_type, shorthands.string_type, shorthands.string_type, shorthands.string_type),
        shorthands.int,
        builder.sequence(
            builder.return_(
                intern(
                    builder.concatenate(
                        builder.string("FR:"),
                        shorthands.argument_element(1),
                        builder.string("."),
                        shorthands.argument_element(2),
                        builder.string(":"),
                        shorthands.argument_element(3),
                    ),
                    member_reference("Fieldref"),
                    1,
                )
            )
        ),
    )
    library.define_function(
        top,
        "pool_method_reference",
        builder.tuple(
            pool_state_type, shorthands.string_type, shorthands.string_type, shorthands.string_type, shorthands.bool
        ),
        shorthands.int,
        builder.sequence(
            builder.return_(
                builder.if_else(
                    shorthands.argument_element(4),
                    intern(
                        builder.concatenate(
                            builder.string("IMR:"),
                            shorthands.argument_element(1),
                            builder.string("."),
                            shorthands.argument_element(2),
                            builder.string(":"),
                            shorthands.argument_element(3),
                        ),
                        member_reference("InterfaceMethodref"),
                        1,
                    ),
                    intern(
                        builder.concatenate(
                            builder.string("MR:"),
                            shorthands.argument_element(1),
                            builder.string("."),
                            shorthands.argument_element(2),
                            builder.string(":"),
                            shorthands.argument_element(3),
                        ),
                        member_reference("Methodref"),
                        1,
                    ),
                )
            )
        ),
    )

    def handle_field(field):
        return builder.field(shorthands.argument_element(1), field)

    library.define_function(
        top,
        "pool_handle",
        builder.tuple(pool_state_type, library.record_type("handle_arguments")),
        shorthands.int,
        builder.sequence(
            builder.let(
                "__interface",
                builder.if_else(
                    builder.equal(
                        handle_field("kind"), shorthands.int_of(assembler_tables.HANDLE_KINDS["invoke_interface"])
                    ),
                    library.true(),
                    handle_field("interface"),
                ),
            ),
            builder.return_(
                intern(
                    builder.concatenate(
                        builder.string("H:"),
                        builder.to_string(handle_field("kind")),
                        builder.string(":"),
                        handle_field("owner"),
                        builder.string("."),
                        handle_field("name"),
                        builder.string(":"),
                        handle_field("descriptor"),
                        builder.if_else(
                            builder.use("__interface"), builder.string_constant(":i"), builder.string_constant("")
                        ),
                    ),
                    shorthands.construct(
                        "ConstantPoolEntry",
                        "MethodHandle",
                        builder.module_builder.as_(
                            builder.record(
                                entry("reference_kind", shorthands.ubyte_of(handle_field("kind"))),
                                entry(
                                    "reference_index",
                                    shorthands.ushort_of(
                                        builder.if_else(
                                            shorthands.less_equal(handle_field("kind"), shorthands.int_of(4)),
                                            call(
                                                "pool_field_reference",
                                                handle_field("owner"),
                                                handle_field("name"),
                                                handle_field("descriptor"),
                                            ),
                                            call(
                                                "pool_method_reference",
                                                handle_field("owner"),
                                                handle_field("name"),
                                                handle_field("descriptor"),
                                                builder.use("__interface"),
                                            ),
                                        )
                                    ),
                                ),
                            ),
                            shorthands.class_file_type("MethodHandle"),
                        ),
                    ),
                    1,
                )
            ),
        ),
    )
    library.define_function(
        top,
        "pool_invoke_dynamic",
        builder.tuple(pool_state_type, shorthands.int, shorthands.string_type, shorthands.string_type),
        shorthands.int,
        builder.sequence(
            builder.return_(
                intern(
                    builder.concatenate(
                        builder.string("ID:"),
                        builder.to_string(shorthands.argument_element(1)),
                        builder.string(":"),
                        shorthands.argument_element(2),
                        builder.string(":"),
                        shorthands.argument_element(3),
                    ),
                    shorthands.construct(
                        "ConstantPoolEntry",
                        "InvokeDynamic",
                        builder.module_builder.as_(
                            builder.record(
                                entry(
                                    "bootstrap_method_attr_index", shorthands.ushort_of(shorthands.argument_element(1))
                                ),
                                entry(
                                    "name_and_type_index",
                                    shorthands.ushort_of(
                                        call(
                                            "pool_name_and_type",
                                            shorthands.argument_element(2),
                                            shorthands.argument_element(3),
                                        )
                                    ),
                                ),
                            ),
                            shorthands.class_file_type("DynamicReference"),
                        ),
                    ),
                    1,
                )
            )
        ),
    )

    def constant_field(field):
        return builder.field(builder.use("__constant"), field)

    library.define_function(
        top,
        "pool_constant",
        builder.tuple(pool_state_type, library.union_type("constant")),
        shorthands.int,
        builder.sequence(
            builder.return_(
                shorthands.match(
                    shorthands.argument_element(1),
                    "__constant",
                    [
                        ("int", call("pool_int", constant_field("value"))),
                        ("long", call("pool_long", constant_field("value"))),
                        ("float", call("pool_float", constant_field("bits"))),
                        ("double", call("pool_double", constant_field("bits"))),
                        ("string", call("pool_string", constant_field("value"))),
                        ("class", call("pool_class", constant_field("name"))),
                        ("method_type", call("pool_method_type", constant_field("descriptor"))),
                        (
                            "handle",
                            call(
                                "pool_handle",
                                library.make(
                                    "handle_arguments",
                                    entry("kind", constant_field("kind")),
                                    entry("owner", constant_field("owner")),
                                    entry("name", constant_field("name")),
                                    entry("descriptor", constant_field("descriptor")),
                                    entry("interface", constant_field("interface")),
                                ),
                            ),
                        ),
                    ],
                    None,
                )
            )
        ),
    )


def pool_new(builder, library, shorthands):
    """A new pool (slot 1 is the first entry), in a body."""
    return library.make(
        "pool_state",
        entry("entries", builder.list_new(shorthands.class_file_type("ConstantPoolEntry"))),
        entry("keys", builder.map_new(shorthands.string_type, shorthands.int_box)),
        entry("slots", builder.list_new(shorthands.int, shorthands.int_of(1))),
    )


# --- helper functions: bytes, descriptors, verification types, frames ---


def helper_functions(builder, library, shorthands, top):
    verification_type_type = library.union_type("verification_type")

    def byte_of(value):
        return shorthands.ubyte_of(shorthands.bitwise_and(value, shorthands.int_of(0xFF)))

    library.define_function(
        top,
        "put_u1",
        builder.tuple(shorthands.bytes, shorthands.int),
        None,
        builder.push(shorthands.argument_element(0), byte_of(shorthands.argument_element(1))),
    )
    library.define_function(
        top,
        "put_u2",
        builder.tuple(shorthands.bytes, shorthands.int),
        None,
        builder.sequence(
            builder.push(
                shorthands.argument_element(0),
                byte_of(shorthands.unsigned_shift_right(shorthands.argument_element(1), shorthands.int_of(8))),
            ),
            builder.push(shorthands.argument_element(0), byte_of(shorthands.argument_element(1))),
        ),
    )
    library.define_function(
        top,
        "put_u4",
        builder.tuple(shorthands.bytes, shorthands.int),
        None,
        builder.sequence(
            *[
                builder.push(
                    shorthands.argument_element(0),
                    byte_of(shorthands.unsigned_shift_right(shorthands.argument_element(1), shorthands.int_of(shift))),
                )
                for shift in [24, 16, 8]
            ],
            builder.push(shorthands.argument_element(0), byte_of(shorthands.argument_element(1))),
        ),
    )
    # bytes [i, j) of a byte list
    library.define_function(
        top,
        "byte_slice",
        builder.tuple(shorthands.bytes, shorthands.int, shorthands.int),
        shorthands.bytes,
        builder.sequence(
            builder.let("__output", builder.list_new(shorthands.ubyte)),
            builder.let("__index", shorthands.argument_element(1)),
            library.while_(
                "__copy_loop",
                shorthands.less(builder.use("__index"), shorthands.argument_element(2)),
                builder.push(
                    builder.use("__output"), shorthands.get(shorthands.argument_element(0), builder.use("__index"))
                ),
                builder.increment(builder.use("__index")),
            ),
            builder.return_(builder.use("__output")),
        ),
    )

    def byte_at(bytes_, index):
        return builder.call_method(shorthands.get(bytes_, index), "wrap", shorthands.int)

    def semicolon(bytes_, start):
        """The index of the `;` at or after `start`."""
        suffix = _unique_suffix()
        return library.block(
            "__semicolon_block_" + suffix,
            builder.let("__position_" + suffix, start),
            library.while_(
                "__semicolon_loop_" + suffix,
                builder.not_(
                    builder.equal(byte_at(bytes_, builder.use("__position_" + suffix)), shorthands.int_of(59))
                ),
                builder.increment(builder.use("__position_" + suffix)),
            ),
            builder.use("__position_" + suffix),
        )

    def parsed(type_, next_index):
        return library.make("parsed", entry("type", type_), entry("next", next_index))

    def name_of(bytes_, start, end):
        return builder.call(shorthands.class_file("mutf8_decode"), library.call("byte_slice", bytes_, start, end))

    # one field type of a descriptor's bytes at an index: its verification type and the index after it
    library.define_function(
        top,
        "descriptor_type",
        builder.tuple(shorthands.bytes, shorthands.int),
        library.record_type("parsed"),
        body(
            builder,
            builder.let("__bytes", shorthands.argument_element(0)),
            builder.let("__start", shorthands.argument_element(1)),
            builder.let("__character", byte_at(builder.use("__bytes"), builder.use("__start"))),
            builder.let("__next", shorthands.add(builder.use("__start"), shorthands.int_of(1))),
            builder.if_only(
                builder.equal(builder.use("__character"), shorthands.int_of(74)),
                return_method(builder, parsed(shorthands.verification_type("long"), builder.use("__next"))),
            ),
            builder.if_only(
                builder.equal(builder.use("__character"), shorthands.int_of(68)),
                return_method(builder, parsed(shorthands.verification_type("double"), builder.use("__next"))),
            ),
            builder.if_only(
                builder.equal(builder.use("__character"), shorthands.int_of(70)),
                return_method(builder, parsed(shorthands.verification_type("float"), builder.use("__next"))),
            ),
            builder.if_only(
                builder.equal(builder.use("__character"), shorthands.int_of(76)),
                builder.sequence(
                    builder.let("__end", semicolon(builder.use("__bytes"), builder.use("__next"))),
                    return_method(
                        builder,
                        parsed(
                            shorthands.verification_type(
                                "object",
                                name=name_of(builder.use("__bytes"), builder.use("__next"), builder.use("__end")),
                            ),
                            shorthands.add(builder.use("__end"), shorthands.int_of(1)),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("__character"), shorthands.int_of(91)),
                builder.sequence(
                    # an array: its whole descriptor is the type's name
                    builder.let("__position", builder.use("__start")),
                    library.while_(
                        "__dimension_loop",
                        builder.equal(
                            byte_at(builder.use("__bytes"), builder.use("__position")), shorthands.int_of(91)
                        ),
                        builder.increment(builder.use("__position")),
                    ),
                    builder.let(
                        "__end",
                        builder.if_else(
                            builder.equal(
                                byte_at(builder.use("__bytes"), builder.use("__position")), shorthands.int_of(76)
                            ),
                            shorthands.add(
                                semicolon(builder.use("__bytes"), builder.use("__position")), shorthands.int_of(1)
                            ),
                            shorthands.add(builder.use("__position"), shorthands.int_of(1)),
                        ),
                    ),
                    return_method(
                        builder,
                        parsed(
                            shorthands.verification_type(
                                "object",
                                name=name_of(builder.use("__bytes"), builder.use("__start"), builder.use("__end")),
                            ),
                            builder.use("__end"),
                        ),
                    ),
                ),
            ),
            # B C I S Z
            return_method(builder, parsed(shorthands.verification_type("int"), builder.use("__next"))),
        ),
    )
    library.define_function(
        top,
        "field_type",
        shorthands.string_type,
        verification_type_type,
        builder.sequence(
            builder.return_(
                builder.field(
                    library.call(
                        "descriptor_type",
                        builder.call(shorthands.class_file("mutf8_encode"), builder.use("arg")),
                        shorthands.int_of(0),
                    ),
                    "type",
                )
            )
        ),
    )
    # a method descriptor's signature, parsed once per descriptor (`signatures` the cache shared by a class's methods)
    signatures_type = builder.map_type(shorthands.string_type, library.record_type("signature"))
    library.define_function(
        top,
        "method_signature",
        builder.tuple(signatures_type, shorthands.string_type),
        library.record_type("signature"),
        body(
            builder,
            builder.if_only(
                builder.call_method(shorthands.argument_element(0), "has", shorthands.argument_element(1)),
                return_method(
                    builder, builder.call_method(shorthands.argument_element(0), "get", shorthands.argument_element(1))
                ),
            ),
            builder.let("__bytes", builder.call(shorthands.class_file("mutf8_encode"), shorthands.argument_element(1))),
            builder.let("__arguments", builder.list_new(builder.lower(verification_type_type))),
            builder.let("__position", shorthands.int_of(1)),
            library.while_(
                "__parameter_loop",
                builder.not_(
                    builder.equal(byte_at(builder.use("__bytes"), builder.use("__position")), shorthands.int_of(41))
                ),
                builder.let(
                    "__parsed", library.call("descriptor_type", builder.use("__bytes"), builder.use("__position"))
                ),
                builder.push(builder.use("__arguments"), builder.field(builder.use("__parsed"), "type")),
                shorthands.set(builder.use("__position"), builder.field(builder.use("__parsed"), "next")),
            ),
            builder.let(
                "__signature",
                library.make(
                    "signature",
                    entry("arguments", builder.use("__arguments")),
                    entry(
                        "return_type",
                        builder.if_else(
                            builder.equal(
                                byte_at(
                                    builder.use("__bytes"),
                                    shorthands.add(builder.use("__position"), shorthands.int_of(1)),
                                ),
                                shorthands.int_of(86),
                            ),
                            library.none(builder.lower(verification_type_type)),
                            library.some(
                                builder.lower(verification_type_type),
                                builder.field(
                                    library.call(
                                        "descriptor_type",
                                        builder.use("__bytes"),
                                        shorthands.add(builder.use("__position"), shorthands.int_of(1)),
                                    ),
                                    "type",
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.call_method(
                shorthands.argument_element(0),
                "put",
                builder.tuple(shorthands.argument_element(1), builder.use("__signature")),
            ),
            return_method(builder, builder.use("__signature")),
        ),
    )
    # the element type of an array type (a null array yields null)
    library.define_function(
        top,
        "array_element",
        verification_type_type,
        verification_type_type,
        builder.sequence(
            builder.return_(
                shorthands.match(
                    builder.use("arg"),
                    "__object",
                    [
                        ("null", shorthands.verification_type("null")),
                        (
                            "object",
                            library.block(
                                "__element_block",
                                builder.let(
                                    "__bytes",
                                    builder.call(
                                        shorthands.class_file("mutf8_encode"),
                                        builder.field(builder.use("__object"), "name"),
                                    ),
                                ),
                                builder.if_only(
                                    builder.not_(
                                        builder.equal(
                                            byte_at(builder.use("__bytes"), shorthands.int_of(0)), shorthands.int_of(91)
                                        )
                                    ),
                                    library.panic(
                                        builder.string("an array element is loaded from "),
                                        builder.field(builder.use("__object"), "name"),
                                    ),
                                ),
                                builder.field(
                                    library.call("descriptor_type", builder.use("__bytes"), shorthands.int_of(1)),
                                    "type",
                                ),
                            ),
                        ),
                    ],
                    library.panic(builder.string("an array element is loaded from a non-reference")),
                )
            )
        ),
    )
    # the descriptor of a class name (an array name is its own descriptor)
    library.define_function(
        top,
        "class_descriptor",
        shorthands.string_type,
        shorthands.string_type,
        builder.sequence(
            builder.return_(
                builder.if_else(
                    builder.equal(
                        byte_at(
                            builder.call(shorthands.class_file("mutf8_encode"), builder.use("arg")),
                            shorthands.int_of(0),
                        ),
                        shorthands.int_of(91),
                    ),
                    builder.use("arg"),
                    builder.concatenate(builder.string("L"), builder.use("arg"), builder.string(";")),
                )
            )
        ),
    )
    library.define_function(
        top,
        "verification_type_width",
        verification_type_type,
        shorthands.int,
        builder.sequence(
            builder.return_(
                shorthands.match(
                    builder.use("arg"),
                    "__payload",
                    [("long", shorthands.int_of(2)), ("double", shorthands.int_of(2))],
                    shorthands.int_of(1),
                )
            )
        ),
    )
    library.define_function(
        top,
        "argument_slots",
        library.record_type("signature"),
        shorthands.int,
        builder.sequence(
            builder.let("__slots", shorthands.int_of(0)),
            builder.foreach(
                shorthands.argument("arguments"),
                "__type",
                shorthands.set(
                    builder.use("__slots"),
                    shorthands.add(
                        builder.use("__slots"), library.call("verification_type_width", builder.use("__type"))
                    ),
                ),
            ),
            builder.return_(builder.use("__slots")),
        ),
    )
    # equality of verification types
    library.define_function(
        top,
        "verification_type_same",
        builder.tuple(verification_type_type, verification_type_type),
        shorthands.bool,
        builder.sequence(
            builder.return_(
                shorthands.match(
                    shorthands.argument_element(0),
                    "__first",
                    [
                        (tag, shorthands.is_variant(shorthands.argument_element(1), "verification_type", tag))
                        for tag in VERIFICATION_TYPE_UNITS
                    ]
                    + [
                        (
                            "uninitialized",
                            shorthands.match(
                                shorthands.argument_element(1),
                                "__second",
                                [
                                    (
                                        "uninitialized",
                                        builder.equal(
                                            builder.field(builder.use("__first"), "offset"),
                                            builder.field(builder.use("__second"), "offset"),
                                        ),
                                    )
                                ],
                                library.false(),
                            ),
                        ),
                        (
                            "object",
                            shorthands.match(
                                shorthands.argument_element(1),
                                "__second",
                                [
                                    (
                                        "object",
                                        builder.equal(
                                            builder.field(builder.use("__first"), "name"),
                                            builder.field(builder.use("__second"), "name"),
                                        ),
                                    )
                                ],
                                library.false(),
                            ),
                        ),
                    ],
                    None,
                )
            )
        ),
    )
    supers_type = builder.map_type(shorthands.string_type, shorthands.string_type)

    def super_of(name):
        """The superclass of `name` through `supers` (`java/lang/Object` for a name it does not know)."""
        return builder.if_else(
            builder.call_method(shorthands.argument_element(2), "has", name),
            builder.call_method(shorthands.argument_element(2), "get", name),
            builder.string_constant(OBJECT),
        )

    def element_name(bytes_, key):
        """The element of the array type `bytes_` as a class name: none for a primitive element."""
        return shorthands.match(
            builder.field(library.call("descriptor_type", bytes_, shorthands.int_of(1)), "type"),
            key,
            [("object", library.some(shorthands.string_type, builder.field(builder.use(key), "name")))],
            library.none(shorthands.string_type),
        )

    # the nearest common superclass of two class names (arrays join by element)
    library.define_function(
        top,
        "join_names",
        builder.tuple(shorthands.string_type, shorthands.string_type, supers_type),
        shorthands.string_type,
        body(
            builder,
            builder.if_only(
                builder.equal(shorthands.argument_element(0), shorthands.argument_element(1)),
                return_method(builder, shorthands.argument_element(0)),
            ),
            builder.let(
                "__first_bytes", builder.call(shorthands.class_file("mutf8_encode"), shorthands.argument_element(0))
            ),
            builder.let(
                "__second_bytes", builder.call(shorthands.class_file("mutf8_encode"), shorthands.argument_element(1))
            ),
            builder.let(
                "__first_is_array",
                builder.equal(byte_at(builder.use("__first_bytes"), shorthands.int_of(0)), shorthands.int_of(91)),
            ),
            builder.let(
                "__second_is_array",
                builder.equal(byte_at(builder.use("__second_bytes"), shorthands.int_of(0)), shorthands.int_of(91)),
            ),
            builder.if_only(
                builder.if_else(builder.use("__first_is_array"), builder.use("__second_is_array"), library.false()),
                builder.sequence(
                    builder.let("__first_element", element_name(builder.use("__first_bytes"), "__first_element_type")),
                    builder.let(
                        "__second_element", element_name(builder.use("__second_bytes"), "__second_element_type")
                    ),
                    builder.match_of(
                        builder.use("__first_element"),
                        "__first_element_name",
                        None,
                        entry(
                            "some",
                            builder.match_of(
                                builder.use("__second_element"),
                                "__second_element_name",
                                None,
                                entry(
                                    "some",
                                    return_method(
                                        builder,
                                        builder.concatenate(
                                            builder.string("["),
                                            library.call(
                                                "class_descriptor",
                                                library.call(
                                                    "join_names",
                                                    builder.use("__first_element_name"),
                                                    builder.use("__second_element_name"),
                                                    shorthands.argument_element(2),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                entry("none", return_method(builder, builder.string_constant(OBJECT))),
                            ),
                        ),
                        entry("none", return_method(builder, builder.string_constant(OBJECT))),
                    ),
                ),
            ),
            builder.if_only(
                builder.if_else(builder.use("__first_is_array"), library.true(), builder.use("__second_is_array")),
                return_method(builder, builder.string_constant(OBJECT)),
            ),
            # the chain of the first name up to java/lang/Object, then the first of the second name's chain in it
            builder.let("__chain", builder.list_new(shorthands.string_type, shorthands.argument_element(0))),
            builder.let("__ancestor", shorthands.argument_element(0)),
            library.while_(
                "__chain_loop",
                builder.not_(builder.equal(builder.use("__ancestor"), builder.string_constant(OBJECT))),
                shorthands.set(builder.use("__ancestor"), super_of(builder.use("__ancestor"))),
                builder.push(builder.use("__chain"), builder.use("__ancestor")),
            ),
            builder.let("__candidate", shorthands.argument_element(1)),
            library.while_(
                "__candidate_loop",
                library.true(),
                builder.foreach(
                    builder.use("__chain"),
                    "__chain_name",
                    builder.if_only(
                        builder.equal(builder.use("__chain_name"), builder.use("__candidate")),
                        return_method(builder, builder.use("__candidate")),
                    ),
                ),
                shorthands.set(builder.use("__candidate"), super_of(builder.use("__candidate"))),
            ),
            return_method(builder, builder.string_constant(OBJECT)),
        ),
    )
    # the join of two verification types
    library.define_function(
        top,
        "verification_type_merge",
        builder.tuple(verification_type_type, verification_type_type, supers_type),
        verification_type_type,
        body(
            builder,
            builder.if_only(
                library.call("verification_type_same", shorthands.argument_element(0), shorthands.argument_element(1)),
                return_method(builder, shorthands.argument_element(0)),
            ),
            return_method(
                builder,
                shorthands.match(
                    shorthands.argument_element(0),
                    "__first",
                    [
                        (
                            "object",
                            shorthands.match(
                                shorthands.argument_element(1),
                                "__second",
                                [
                                    (
                                        "object",
                                        shorthands.verification_type(
                                            "object",
                                            name=library.call(
                                                "join_names",
                                                builder.field(builder.use("__first"), "name"),
                                                builder.field(builder.use("__second"), "name"),
                                                shorthands.argument_element(2),
                                            ),
                                        ),
                                    ),
                                    ("null", shorthands.argument_element(0)),
                                ],
                                shorthands.verification_type("top"),
                            ),
                        ),
                        (
                            "null",
                            shorthands.match(
                                shorthands.argument_element(1),
                                "__second",
                                [("object", shorthands.argument_element(1))],
                                shorthands.verification_type("top"),
                            ),
                        ),
                    ],
                    shorthands.verification_type("top"),
                ),
            ),
        ),
    )
    frame_type = library.record_type("frame")
    library.define_function(
        top,
        "frame_copy",
        frame_type,
        frame_type,
        builder.sequence(
            builder.let("__locals", builder.list_new(builder.lower(verification_type_type))),
            builder.foreach(
                shorthands.argument("locals"), "__type", builder.push(builder.use("__locals"), builder.use("__type"))
            ),
            builder.let("__stack", builder.list_new(builder.lower(verification_type_type))),
            library.for_range(
                "__stack_loop",
                "__index",
                shorthands.height(builder.use("arg")),
                builder.push(
                    builder.use("__stack"), shorthands.get(shorthands.argument("stack"), builder.use("__index"))
                ),
            ),
            builder.return_(
                library.make(
                    "frame",
                    entry("locals", builder.use("__locals")),
                    entry("stack", builder.use("__stack")),
                    entry(
                        "height_depth",
                        builder.list_new(
                            shorthands.int, shorthands.height(builder.use("arg")), shorthands.depth(builder.use("arg"))
                        ),
                    ),
                )
            ),
        ),
    )
    # merges `source` into `destination` (both frames); whether `destination` changed
    library.define_function(
        top,
        "frame_merge",
        builder.tuple(frame_type, frame_type, supers_type),
        shorthands.bool,
        builder.sequence(
            builder.let("__destination", shorthands.argument_element(0)),
            builder.let("__source", shorthands.argument_element(1)),
            builder.let("__changed", builder.list_new(shorthands.int, shorthands.int_of(0))),
            builder.let("__destination_locals", builder.field(builder.use("__destination"), "locals")),
            builder.let("__source_locals", builder.field(builder.use("__source"), "locals")),
            library.for_range(
                "__locals_loop",
                "__index",
                shorthands.length(builder.use("__destination_locals")),
                builder.let(
                    "__merged",
                    builder.if_else(
                        shorthands.less(builder.use("__index"), shorthands.length(builder.use("__source_locals"))),
                        library.call(
                            "verification_type_merge",
                            shorthands.get(builder.use("__destination_locals"), builder.use("__index")),
                            shorthands.get(builder.use("__source_locals"), builder.use("__index")),
                            shorthands.argument_element(2),
                        ),
                        shorthands.verification_type("top"),
                    ),
                ),
                builder.if_only(
                    builder.not_(
                        library.call(
                            "verification_type_same",
                            builder.use("__merged"),
                            shorthands.get(builder.use("__destination_locals"), builder.use("__index")),
                        )
                    ),
                    builder.sequence(
                        shorthands.set_at(
                            builder.use("__destination_locals"), builder.use("__index"), builder.use("__merged")
                        ),
                        shorthands.set_at(builder.use("__changed"), shorthands.int_of(0), shorthands.int_of(1)),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        shorthands.height(builder.use("__destination")), shorthands.height(builder.use("__source"))
                    )
                ),
                library.panic(builder.string("stack heights differ where paths join")),
            ),
            library.for_range(
                "__stack_loop",
                "__index",
                shorthands.height(builder.use("__destination")),
                builder.let(
                    "__merged",
                    library.call(
                        "verification_type_merge",
                        shorthands.get(builder.field(builder.use("__destination"), "stack"), builder.use("__index")),
                        shorthands.get(builder.field(builder.use("__source"), "stack"), builder.use("__index")),
                        shorthands.argument_element(2),
                    ),
                ),
                builder.if_only(
                    builder.not_(
                        library.call(
                            "verification_type_same",
                            builder.use("__merged"),
                            shorthands.get(
                                builder.field(builder.use("__destination"), "stack"), builder.use("__index")
                            ),
                        )
                    ),
                    builder.sequence(
                        shorthands.set_at(
                            builder.field(builder.use("__destination"), "stack"),
                            builder.use("__index"),
                            builder.use("__merged"),
                        ),
                        shorthands.set_at(builder.use("__changed"), shorthands.int_of(0), shorthands.int_of(1)),
                    ),
                ),
            ),
            builder.return_(
                builder.equal(shorthands.get(builder.use("__changed"), shorthands.int_of(0)), shorthands.int_of(1))
            ),
        ),
    )
    library.define_function(
        top,
        "stack_pop",
        frame_type,
        verification_type_type,
        builder.sequence(
            builder.let("__frame", builder.use("arg")),
            builder.if_only(
                builder.equal(shorthands.height(builder.use("__frame")), shorthands.int_of(0)),
                library.panic(builder.string("the operand stack is empty")),
            ),
            shorthands.set_height(
                builder.use("__frame"),
                shorthands.subtract(shorthands.height(builder.use("__frame")), shorthands.int_of(1)),
            ),
            builder.let(
                "__value",
                shorthands.get(
                    builder.field(builder.use("__frame"), "stack"), shorthands.height(builder.use("__frame"))
                ),
            ),
            shorthands.set_depth(
                builder.use("__frame"),
                shorthands.subtract(
                    shorthands.depth(builder.use("__frame")),
                    library.call("verification_type_width", builder.use("__value")),
                ),
            ),
            builder.return_(builder.use("__value")),
        ),
    )
    library.define_function(
        top,
        "stack_push",
        builder.tuple(frame_type, verification_type_type, shorthands.int_list),
        None,
        builder.sequence(
            builder.let("__frame", shorthands.argument_element(0)),
            builder.if_else(
                shorthands.less(
                    shorthands.height(builder.use("__frame")),
                    shorthands.length(builder.field(builder.use("__frame"), "stack")),
                ),
                shorthands.set_at(
                    builder.field(builder.use("__frame"), "stack"),
                    shorthands.height(builder.use("__frame")),
                    shorthands.argument_element(1),
                ),
                builder.push(builder.field(builder.use("__frame"), "stack"), shorthands.argument_element(1)),
            ),
            shorthands.set_height(
                builder.use("__frame"), shorthands.add(shorthands.height(builder.use("__frame")), shorthands.int_of(1))
            ),
            shorthands.set_depth(
                builder.use("__frame"),
                shorthands.add(
                    shorthands.depth(builder.use("__frame")),
                    library.call("verification_type_width", shorthands.argument_element(1)),
                ),
            ),
            shorthands.statistic_max(shorthands.argument_element(2), 0, shorthands.depth(builder.use("__frame"))),
        ),
    )

    def is_wide(value):
        return shorthands.match(
            value,
            "__wide_payload_" + _unique_suffix(),
            [("long", library.true()), ("double", library.true())],
            library.false(),
        )

    library.define_function(
        top,
        "set_local",
        builder.tuple(frame_type, shorthands.int, verification_type_type, shorthands.int_list),
        None,
        builder.sequence(
            builder.let("__locals", builder.field(shorthands.argument_element(0), "locals")),
            builder.let("__index", shorthands.argument_element(1)),
            builder.let("__value", shorthands.argument_element(2)),
            builder.let(
                "__needed",
                builder.if_else(
                    is_wide(builder.use("__value")),
                    shorthands.add(builder.use("__index"), shorthands.int_of(2)),
                    shorthands.add(builder.use("__index"), shorthands.int_of(1)),
                ),
            ),
            library.while_(
                "__grow_loop",
                shorthands.less(shorthands.length(builder.use("__locals")), builder.use("__needed")),
                builder.push(builder.use("__locals"), shorthands.verification_type("top")),
            ),
            # a wide value's second slot is the `top` after it: overwriting either slot of a wide value loses the
            # value, and a wide value written over a wide value's first slot loses that one's second slot too
            builder.if_only(
                builder.if_else(
                    shorthands.greater(builder.use("__index"), shorthands.int_of(0)),
                    is_wide(
                        shorthands.get(
                            builder.use("__locals"), shorthands.subtract(builder.use("__index"), shorthands.int_of(1))
                        )
                    ),
                    library.false(),
                ),
                shorthands.set_at(
                    builder.use("__locals"),
                    shorthands.subtract(builder.use("__index"), shorthands.int_of(1)),
                    shorthands.verification_type("top"),
                ),
            ),
            builder.if_only(
                is_wide(shorthands.get(builder.use("__locals"), builder.use("__index"))),
                shorthands.set_at(
                    builder.use("__locals"),
                    shorthands.add(builder.use("__index"), shorthands.int_of(1)),
                    shorthands.verification_type("top"),
                ),
            ),
            builder.if_only(
                builder.if_else(
                    is_wide(builder.use("__value")),
                    builder.if_else(
                        shorthands.less(
                            shorthands.add(builder.use("__index"), shorthands.int_of(2)),
                            shorthands.length(builder.use("__locals")),
                        ),
                        is_wide(
                            shorthands.get(
                                builder.use("__locals"), shorthands.add(builder.use("__index"), shorthands.int_of(1))
                            )
                        ),
                        library.false(),
                    ),
                    library.false(),
                ),
                shorthands.set_at(
                    builder.use("__locals"),
                    shorthands.add(builder.use("__index"), shorthands.int_of(2)),
                    shorthands.verification_type("top"),
                ),
            ),
            shorthands.set_at(builder.use("__locals"), builder.use("__index"), builder.use("__value")),
            builder.if_only(
                is_wide(builder.use("__value")),
                shorthands.set_at(
                    builder.use("__locals"),
                    shorthands.add(builder.use("__index"), shorthands.int_of(1)),
                    shorthands.verification_type("top"),
                ),
            ),
            shorthands.statistic_max(shorthands.argument_element(3), 1, shorthands.length(builder.use("__locals"))),
        ),
    )
    library.define_function(
        top,
        "get_local",
        builder.tuple(frame_type, shorthands.int),
        verification_type_type,
        builder.sequence(
            builder.if_only(
                shorthands.greater_equal(
                    shorthands.argument_element(1),
                    shorthands.length(builder.field(shorthands.argument_element(0), "locals")),
                ),
                library.panic(
                    builder.string("local "),
                    builder.to_string(shorthands.argument_element(1)),
                    builder.string(" is read before it is written"),
                ),
            ),
            builder.return_(
                shorthands.get(builder.field(shorthands.argument_element(0), "locals"), shorthands.argument_element(1))
            ),
        ),
    )
    library.define_function(
        top,
        "pop_arguments",
        builder.tuple(frame_type, library.record_type("signature")),
        None,
        builder.foreach(
            builder.field(shorthands.argument_element(1), "arguments"),
            "__argument",
            builder.sequence(builder.let("__popped", library.call("stack_pop", shorthands.argument_element(0)))),
        ),
    )
    library.define_function(
        top,
        "push_return",
        builder.tuple(frame_type, library.record_type("signature"), shorthands.int_list),
        None,
        builder.match_of(
            builder.field(shorthands.argument_element(1), "return_type"),
            "__return_type",
            None,
            entry(
                "some",
                library.call(
                    "stack_push",
                    shorthands.argument_element(0),
                    builder.use("__return_type"),
                    shorthands.argument_element(2),
                ),
            ),
            entry("none", builder.sequence()),
        ),
    )
    # every occurrence of the type `from` becomes `to` (an object initialized)
    library.define_function(
        top,
        "initialize_object",
        builder.tuple(frame_type, verification_type_type, verification_type_type),
        None,
        builder.sequence(
            builder.let("__frame", shorthands.argument_element(0)),
            library.for_range(
                "__locals_loop",
                "__index",
                shorthands.length(builder.field(builder.use("__frame"), "locals")),
                builder.if_only(
                    library.call(
                        "verification_type_same",
                        shorthands.get(builder.field(builder.use("__frame"), "locals"), builder.use("__index")),
                        shorthands.argument_element(1),
                    ),
                    shorthands.set_at(
                        builder.field(builder.use("__frame"), "locals"),
                        builder.use("__index"),
                        shorthands.argument_element(2),
                    ),
                ),
            ),
            library.for_range(
                "__stack_loop",
                "__index",
                shorthands.height(builder.use("__frame")),
                builder.if_only(
                    library.call(
                        "verification_type_same",
                        shorthands.get(builder.field(builder.use("__frame"), "stack"), builder.use("__index")),
                        shorthands.argument_element(1),
                    ),
                    shorthands.set_at(
                        builder.field(builder.use("__frame"), "stack"),
                        builder.use("__index"),
                        shorthands.argument_element(2),
                    ),
                ),
            ),
        ),
    )


# --- the effect of one instruction on a frame ---


def effect_function(builder, library, shorthands, top):
    frame = builder.use("__frame")
    statistics = shorthands.argument("statistics")

    def pop():
        return library.call("stack_pop", frame)

    def push(value):
        return library.call("stack_push", frame, value, statistics)

    def drop():
        return builder.let("__dropped_" + _unique_suffix(), pop())

    def pops(count):
        return builder.sequence(*[drop() for _ in range(count)])

    def dup_code(name):
        """The dup forms over operand categories (a wide type is category 2)."""

        def value_use(number):
            return builder.use("__value_" + str(number))

        def is_category_2(number):
            return builder.equal(library.call("verification_type_width", value_use(number)), shorthands.int_of(2))

        def pushes(*numbers):
            return builder.sequence(*[push(value_use(number)) for number in numbers])

        if name == "dup":
            return builder.sequence(builder.let("__value_1", pop()), pushes(1, 1))
        if name == "dup_x1":
            return builder.sequence(builder.let("__value_1", pop()), builder.let("__value_2", pop()), pushes(1, 2, 1))
        if name == "dup_x2":
            return builder.sequence(
                builder.let("__value_1", pop()),
                builder.let("__value_2", pop()),
                builder.if_else(
                    is_category_2(2),
                    pushes(1, 2, 1),
                    builder.sequence(builder.let("__value_3", pop()), pushes(1, 3, 2, 1)),
                ),
            )
        if name == "dup2":
            return builder.sequence(
                builder.let("__value_1", pop()),
                builder.if_else(
                    is_category_2(1),
                    pushes(1, 1),
                    builder.sequence(builder.let("__value_2", pop()), pushes(2, 1, 2, 1)),
                ),
            )
        if name == "dup2_x1":
            return builder.sequence(
                builder.let("__value_1", pop()),
                builder.let("__value_2", pop()),
                builder.if_else(
                    is_category_2(1),
                    pushes(1, 2, 1),
                    builder.sequence(builder.let("__value_3", pop()), pushes(2, 1, 3, 2, 1)),
                ),
            )
        if name == "dup2_x2":
            return builder.sequence(
                builder.let("__value_1", pop()),
                builder.let("__value_2", pop()),
                builder.if_else(
                    is_category_2(1),
                    builder.if_else(
                        is_category_2(2),
                        pushes(1, 2, 1),
                        builder.sequence(builder.let("__value_3", pop()), pushes(1, 3, 2, 1)),
                    ),
                    builder.sequence(
                        builder.let("__value_3", pop()),
                        builder.if_else(
                            is_category_2(3),
                            pushes(2, 1, 3, 2, 1),
                            builder.sequence(builder.let("__value_4", pop()), pushes(2, 1, 4, 3, 2, 1)),
                        ),
                    ),
                ),
            )
        if name == "swap":
            return builder.sequence(builder.let("__value_1", pop()), builder.let("__value_2", pop()), pushes(1, 2))
        raise AssertionError(name)

    def no_operand(effect):
        kind = effect[0]
        if kind == "nop":
            return builder.sequence()
        if kind == "push":
            return push(shorthands.verification_type(effect[1]))
        if kind == "load_n":
            if effect[1] is None:
                return push(library.call("get_local", frame, shorthands.int_of(effect[2])))
            return push(shorthands.verification_type(effect[1]))
        if kind == "store_n":
            return library.call("set_local", frame, shorthands.int_of(effect[1]), pop(), statistics)
        if kind == "aload":
            if effect[1] is None:
                return builder.sequence(
                    drop(), builder.let("__array", pop()), push(library.call("array_element", builder.use("__array")))
                )
            return builder.sequence(pops(2), push(shorthands.verification_type(effect[1])))
        if kind == "astore":
            return pops(3)
        if kind == "binary":
            return builder.sequence(pops(2), push(shorthands.verification_type(effect[1])))
        if kind == "unary":
            return builder.sequence(pops(1), push(shorthands.verification_type(effect[1])))
        if kind == "compare":
            return builder.sequence(pops(2), push(shorthands.verification_type("int")))
        if kind == "pop":
            if effect[1] == 1:
                return pops(1)
            return builder.sequence(
                builder.let("__popped", pop()),
                builder.if_only(
                    builder.equal(
                        library.call("verification_type_width", builder.use("__popped")), shorthands.int_of(1)
                    ),
                    builder.sequence(drop()),
                ),
            )
        if kind == "dup":
            return dup_code(effect[1])
        if kind in ("return", "athrow"):
            return builder.sequence()
        if kind == "arraylength":
            return builder.sequence(pops(1), push(shorthands.verification_type("int")))
        if kind == "monitor":
            return pops(1)
        raise AssertionError(effect)

    opcode_cases = {opcode: no_operand(effect) for opcode, effect in assembler_tables.no_operand_effects().items()}

    def payload_field(*path):
        return builder.field(builder.use("__payload"), *path)

    local_cases = {
        OP["iload"]: push(shorthands.verification_type("int")),
        OP["lload"]: push(shorthands.verification_type("long")),
        OP["fload"]: push(shorthands.verification_type("float")),
        OP["dload"]: push(shorthands.verification_type("double")),
        OP["aload"]: push(library.call("get_local", frame, payload_field("index"))),
    }
    for name in ["istore", "lstore", "fstore", "dstore", "astore"]:
        local_cases[OP[name]] = library.call("set_local", frame, payload_field("index"), pop(), statistics)
    field_cases = {
        OP["getstatic"]: push(library.call("field_type", payload_field("descriptor"))),
        OP["putstatic"]: pops(1),
        OP["getfield"]: builder.sequence(pops(1), push(library.call("field_type", payload_field("descriptor")))),
        OP["putfield"]: pops(2),
    }
    type_cases = {
        OP["new"]: push(
            shorthands.verification_type(
                "uninitialized", offset=shorthands.argument("offset"), name=payload_field("name")
            )
        ),
        OP["anewarray"]: builder.sequence(
            pops(1),
            push(
                shorthands.verification_type(
                    "object",
                    name=builder.concatenate(
                        builder.string("["), library.call("class_descriptor", payload_field("name"))
                    ),
                )
            ),
        ),
        OP["checkcast"]: builder.sequence(
            pops(1), push(shorthands.verification_type("object", name=payload_field("name")))
        ),
        OP["instanceof"]: builder.sequence(pops(1), push(shorthands.verification_type("int"))),
    }
    jump_pops = {}
    for name in ["ifeq", "ifne", "iflt", "ifge", "ifgt", "ifle", "ifnull", "ifnonnull"]:
        jump_pops[OP[name]] = pops(1)
    for name in [
        "if_icmpeq",
        "if_icmpne",
        "if_icmplt",
        "if_icmpge",
        "if_icmpgt",
        "if_icmple",
        "if_acmpeq",
        "if_acmpne",
    ]:
        jump_pops[OP[name]] = pops(2)
    jump_pops[OP["goto"]] = builder.sequence()
    newarray_cases = {
        code: push(shorthands.verification_type("object", name=builder.string(descriptor)))
        for code, descriptor in assembler_tables.ARRAY_DESCRIPTORS.items()
    }

    def switch(cases, what):
        return builder.sequence(
            builder.let("__opcode", payload_field("opcode")),
            int_switch(builder, builder.use("__opcode"), cases, library.panic(builder.string(what))),
        )

    library.define_function(
        top,
        "effect",
        library.record_type("effect_arguments"),
        None,
        builder.sequence(
            builder.let("__frame", shorthands.argument("frame")),
            shorthands.match(
                shorthands.argument("instruction"),
                "__payload",
                [
                    ("no_operand", switch(opcode_cases, "not a no-operand opcode")),
                    ("local", switch(local_cases, "ret is not supported")),
                    ("iinc", builder.sequence()),
                    ("push", push(shorthands.verification_type("int"))),
                    ("ldc", push(payload_field("type"))),
                    ("field", switch(field_cases, "not a field opcode")),
                    (
                        "invoke",
                        builder.sequence(
                            builder.let(
                                "__signature",
                                library.call(
                                    "method_signature", shorthands.argument("signatures"), payload_field("descriptor")
                                ),
                            ),
                            library.call("pop_arguments", frame, builder.use("__signature")),
                            builder.if_only(
                                builder.not_(
                                    builder.equal(payload_field("opcode"), shorthands.int_of(OP["invokestatic"]))
                                ),
                                builder.sequence(
                                    builder.let("__receiver", pop()),
                                    builder.if_only(
                                        builder.if_else(
                                            builder.equal(
                                                payload_field("opcode"), shorthands.int_of(OP["invokespecial"])
                                            ),
                                            builder.equal(payload_field("name"), builder.string("<init>")),
                                            library.false(),
                                        ),
                                        library.call(
                                            "initialize_object",
                                            frame,
                                            builder.use("__receiver"),
                                            shorthands.match(
                                                builder.use("__receiver"),
                                                "__uninitialized",
                                                [
                                                    (
                                                        "uninitialized_this",
                                                        shorthands.verification_type(
                                                            "object", name=shorthands.argument("class_name")
                                                        ),
                                                    ),
                                                    (
                                                        "uninitialized",
                                                        shorthands.verification_type(
                                                            "object",
                                                            name=builder.field(builder.use("__uninitialized"), "name"),
                                                        ),
                                                    ),
                                                ],
                                                library.panic(
                                                    builder.string("<init> is invoked on an initialized value")
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            library.call("push_return", frame, builder.use("__signature"), statistics),
                        ),
                    ),
                    ("type_operation", switch(type_cases, "not a type opcode")),
                    (
                        "invoke_dynamic",
                        builder.sequence(
                            builder.let(
                                "__signature",
                                library.call(
                                    "method_signature", shorthands.argument("signatures"), payload_field("descriptor")
                                ),
                            ),
                            library.call("pop_arguments", frame, builder.use("__signature")),
                            library.call("push_return", frame, builder.use("__signature"), statistics),
                        ),
                    ),
                    (
                        "newarray",
                        builder.sequence(
                            pops(1),
                            builder.let("__opcode", payload_field("atype")),
                            int_switch(
                                builder,
                                builder.use("__opcode"),
                                newarray_cases,
                                library.panic(builder.string("not an array type code")),
                            ),
                        ),
                    ),
                    (
                        "multianewarray",
                        builder.sequence(
                            library.for_range("__dimension_loop", "__index", payload_field("dimensions"), drop()),
                            push(shorthands.verification_type("object", name=payload_field("name"))),
                        ),
                    ),
                    ("jump", switch(jump_pops, "not a jump opcode")),
                    ("tableswitch", pops(1)),
                    ("lookupswitch", pops(1)),
                    ("mark", builder.sequence()),
                    ("line", builder.sequence()),
                ],
                None,
            ),
        ),
    )


# --- layout, emission, analysis ---


def layout_functions(builder, library, shorthands, top):
    def payload_field(*path):
        return builder.field(builder.use("__payload"), *path)

    def fits_byte(value):
        return builder.if_else(
            shorthands.less(value, shorthands.int_of(-128)),
            library.false(),
            shorthands.less_equal(value, shorthands.int_of(127)),
        )

    def wide_iinc():
        return builder.if_else(
            shorthands.greater(payload_field("index"), shorthands.int_of(255)),
            library.true(),
            builder.not_(fits_byte(payload_field("delta"))),
        )

    library.define_function(
        top,
        "instruction_size",
        builder.tuple(library.union_type("instruction"), shorthands.int, shorthands.bool),
        shorthands.int,
        builder.sequence(
            builder.return_(
                shorthands.match(
                    shorthands.argument_element(0),
                    "__payload",
                    [
                        ("no_operand", shorthands.int_of(1)),
                        (
                            "local",
                            builder.if_else(
                                shorthands.greater(payload_field("index"), shorthands.int_of(255)),
                                shorthands.int_of(4),
                                shorthands.int_of(2),
                            ),
                        ),
                        ("iinc", builder.if_else(wide_iinc(), shorthands.int_of(6), shorthands.int_of(3))),
                        (
                            "push",
                            builder.if_else(
                                builder.equal(payload_field("opcode"), shorthands.int_of(OP["bipush"])),
                                shorthands.int_of(2),
                                shorthands.int_of(3),
                            ),
                        ),
                        (
                            "ldc",
                            builder.if_else(
                                payload_field("two_slots"),
                                shorthands.int_of(3),
                                builder.if_else(
                                    shorthands.greater(payload_field("index"), shorthands.int_of(255)),
                                    shorthands.int_of(3),
                                    shorthands.int_of(2),
                                ),
                            ),
                        ),
                        ("field", shorthands.int_of(3)),
                        (
                            "invoke",
                            builder.if_else(
                                builder.equal(payload_field("opcode"), shorthands.int_of(OP["invokeinterface"])),
                                shorthands.int_of(5),
                                shorthands.int_of(3),
                            ),
                        ),
                        ("type_operation", shorthands.int_of(3)),
                        ("invoke_dynamic", shorthands.int_of(5)),
                        ("newarray", shorthands.int_of(2)),
                        ("multianewarray", shorthands.int_of(4)),
                        (
                            "jump",
                            builder.if_else(
                                shorthands.argument_element(2),
                                builder.if_else(
                                    builder.equal(payload_field("opcode"), shorthands.int_of(OP["goto"])),
                                    shorthands.int_of(5),
                                    shorthands.int_of(8),
                                ),
                                shorthands.int_of(3),
                            ),
                        ),
                        (
                            "tableswitch",
                            shorthands.add(
                                shorthands.add(
                                    shorthands.int_of(13),
                                    shorthands.padding(
                                        shorthands.add(shorthands.argument_element(1), shorthands.int_of(1))
                                    ),
                                ),
                                shorthands.multiply(shorthands.int_of(4), shorthands.length(payload_field("targets"))),
                            ),
                        ),
                        (
                            "lookupswitch",
                            shorthands.add(
                                shorthands.add(
                                    shorthands.int_of(9),
                                    shorthands.padding(
                                        shorthands.add(shorthands.argument_element(1), shorthands.int_of(1))
                                    ),
                                ),
                                shorthands.multiply(shorthands.int_of(8), shorthands.length(payload_field("targets"))),
                            ),
                        ),
                        ("mark", shorthands.int_of(0)),
                        ("line", shorthands.int_of(0)),
                    ],
                    None,
                )
            )
        ),
    )
    layout = builder.use("__layout")
    library.define_function(
        top,
        "layout",
        builder.tuple(builder.list_type(library.union_type("instruction")), shorthands.int),
        library.record_type("layout"),
        builder.sequence(
            builder.let("__instructions", shorthands.argument_element(0)),
            builder.let("__count", shorthands.length(builder.use("__instructions"))),
            builder.let(
                "__layout",
                library.make(
                    "layout",
                    entry("offsets", builder.list_new(shorthands.int)),
                    entry("label_positions", builder.list_new(shorthands.int)),
                    entry("label_indexes", builder.list_new(shorthands.int)),
                    entry("wide", builder.list_new(shorthands.bool)),
                    entry("size", builder.list_new(shorthands.int, shorthands.int_of(0))),
                ),
            ),
            library.for_range(
                "__offsets_loop",
                "__index",
                builder.use("__count"),
                builder.push(builder.field(layout, "offsets"), shorthands.int_of(0)),
                builder.push(builder.field(layout, "wide"), library.false()),
            ),
            library.for_range(
                "__labels_loop",
                "__index",
                shorthands.argument_element(1),
                builder.push(builder.field(layout, "label_positions"), shorthands.int_of(-1)),
                builder.push(builder.field(layout, "label_indexes"), shorthands.int_of(-1)),
            ),
            builder.let("__again", builder.list_new(shorthands.int, shorthands.int_of(1))),
            library.while_(
                "__widen_loop",
                builder.equal(shorthands.get(builder.use("__again"), shorthands.int_of(0)), shorthands.int_of(1)),
                shorthands.set_at(builder.use("__again"), shorthands.int_of(0), shorthands.int_of(0)),
                builder.let("__position", shorthands.int_of(0)),
                library.for_range(
                    "__position_loop",
                    "__index",
                    builder.use("__count"),
                    builder.let("__instruction", shorthands.get(builder.use("__instructions"), builder.use("__index"))),
                    shorthands.set_at(
                        builder.field(layout, "offsets"), builder.use("__index"), builder.use("__position")
                    ),
                    shorthands.match(
                        builder.use("__instruction"),
                        "__payload",
                        [
                            (
                                "mark",
                                builder.sequence(
                                    shorthands.set_at(
                                        builder.field(layout, "label_positions"),
                                        payload_field("label"),
                                        builder.use("__position"),
                                    ),
                                    shorthands.set_at(
                                        builder.field(layout, "label_indexes"),
                                        payload_field("label"),
                                        builder.use("__index"),
                                    ),
                                ),
                            )
                        ],
                        builder.sequence(),
                    ),
                    shorthands.set(
                        builder.use("__position"),
                        shorthands.add(
                            builder.use("__position"),
                            library.call(
                                "instruction_size",
                                builder.use("__instruction"),
                                builder.use("__position"),
                                shorthands.get(builder.field(layout, "wide"), builder.use("__index")),
                            ),
                        ),
                    ),
                ),
                shorthands.set_at(builder.field(layout, "size"), shorthands.int_of(0), builder.use("__position")),
                library.for_range(
                    "__jump_loop",
                    "__index",
                    builder.use("__count"),
                    shorthands.match(
                        shorthands.get(builder.use("__instructions"), builder.use("__index")),
                        "__payload",
                        [
                            (
                                "jump",
                                builder.if_only(
                                    builder.not_(shorthands.get(builder.field(layout, "wide"), builder.use("__index"))),
                                    builder.sequence(
                                        builder.let(
                                            "__delta",
                                            shorthands.subtract(
                                                shorthands.get(
                                                    builder.field(layout, "label_positions"), payload_field("target")
                                                ),
                                                shorthands.get(
                                                    builder.field(layout, "offsets"), builder.use("__index")
                                                ),
                                            ),
                                        ),
                                        builder.if_only(
                                            builder.if_else(
                                                shorthands.less(builder.use("__delta"), shorthands.int_of(-32768)),
                                                library.true(),
                                                shorthands.greater(builder.use("__delta"), shorthands.int_of(32767)),
                                            ),
                                            builder.sequence(
                                                shorthands.set_at(
                                                    builder.field(layout, "wide"),
                                                    builder.use("__index"),
                                                    library.true(),
                                                ),
                                                shorthands.set_at(
                                                    builder.use("__again"), shorthands.int_of(0), shorthands.int_of(1)
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            )
                        ],
                        builder.sequence(),
                    ),
                ),
            ),
            builder.return_(layout),
        ),
    )

    def marked(label, usage):
        """Panics when `label` (an expression) has no mark (`usage`: how it is used)."""
        return builder.if_only(
            shorthands.less(shorthands.get(builder.field(layout, "label_indexes"), label), shorthands.int_of(0)),
            library.panic(
                builder.string("label "),
                builder.to_string(label),
                builder.string(" is "),
                builder.string(usage),
                builder.string(" but never marked"),
            ),
        )

    # the labels' use: every label jumped to, switched to or used by a handler is marked once, before the end of the
    # code (as is every line), and a handler's range is not empty
    library.define_function(
        top,
        "check_labels",
        library.record_type("check_arguments"),
        None,
        builder.sequence(
            builder.let("__layout", shorthands.argument("layout")),
            builder.let("__size", shorthands.get(builder.field(layout, "size"), shorthands.int_of(0))),
            builder.let("__seen", builder.list_new(shorthands.bool)),
            library.for_range(
                "__seen_loop",
                "__index",
                shorthands.argument("label_count"),
                builder.push(builder.use("__seen"), library.false()),
            ),
            builder.let("__index", shorthands.int_of(0)),
            builder.foreach(
                shorthands.argument("instructions"),
                "__instruction",
                builder.sequence(
                    shorthands.match(
                        builder.use("__instruction"),
                        "__payload",
                        [
                            (
                                "mark",
                                builder.sequence(
                                    builder.if_only(
                                        shorthands.get(builder.use("__seen"), payload_field("label")),
                                        library.panic(
                                            builder.string("label "),
                                            builder.to_string(payload_field("label")),
                                            builder.string(" is marked twice"),
                                        ),
                                    ),
                                    shorthands.set_at(builder.use("__seen"), payload_field("label"), library.true()),
                                    builder.if_only(
                                        builder.equal(
                                            shorthands.get(builder.field(layout, "offsets"), builder.use("__index")),
                                            builder.use("__size"),
                                        ),
                                        library.panic(
                                            builder.string("label "),
                                            builder.to_string(payload_field("label")),
                                            builder.string(" is marked after the last instruction"),
                                        ),
                                    ),
                                ),
                            ),
                            (
                                "line",
                                builder.if_only(
                                    builder.equal(
                                        shorthands.get(builder.field(layout, "offsets"), builder.use("__index")),
                                        builder.use("__size"),
                                    ),
                                    library.panic(
                                        builder.string("line "),
                                        builder.to_string(payload_field("line")),
                                        builder.string(" is after the last instruction"),
                                    ),
                                ),
                            ),
                            ("jump", marked(payload_field("target"), "jumped to")),
                            (
                                "tableswitch",
                                builder.sequence(
                                    marked(payload_field("default"), "switched to"),
                                    builder.foreach(
                                        payload_field("targets"),
                                        "__target",
                                        marked(builder.use("__target"), "switched to"),
                                    ),
                                ),
                            ),
                            (
                                "lookupswitch",
                                builder.sequence(
                                    marked(payload_field("default"), "switched to"),
                                    builder.foreach(
                                        payload_field("targets"),
                                        "__target",
                                        marked(builder.use("__target"), "switched to"),
                                    ),
                                ),
                            ),
                        ],
                        builder.sequence(),
                    ),
                    builder.increment(builder.use("__index")),
                ),
            ),
            builder.foreach(
                shorthands.argument("handlers"),
                "__handler",
                builder.sequence(
                    marked(builder.field(builder.use("__handler"), "start"), "a handler start"),
                    marked(builder.field(builder.use("__handler"), "end"), "a handler end"),
                    marked(builder.field(builder.use("__handler"), "handler"), "a handler"),
                    builder.if_only(
                        shorthands.greater_equal(
                            shorthands.get(
                                builder.field(layout, "label_positions"),
                                builder.field(builder.use("__handler"), "start"),
                            ),
                            shorthands.get(
                                builder.field(layout, "label_positions"), builder.field(builder.use("__handler"), "end")
                            ),
                        ),
                        library.panic(
                            builder.string("the handler range from label "),
                            builder.to_string(builder.field(builder.use("__handler"), "start")),
                            builder.string(" to label "),
                            builder.to_string(builder.field(builder.use("__handler"), "end")),
                            builder.string(" is empty"),
                        ),
                    ),
                ),
            ),
        ),
    )
    out = builder.use("__output")

    def u1(value):
        return library.call("put_u1", out, value)

    def u2(value):
        return library.call("put_u2", out, value)

    def u4(value):
        return library.call("put_u4", out, value)

    def label_position(label):
        return shorthands.get(builder.field(layout, "label_positions"), label)

    offset = builder.use("__offset")
    inverse = int_switch(
        builder,
        builder.use("__opcode"),
        {key: shorthands.int_of(value) for key, value in assembler_tables.INVERSE.items()},
        library.panic(builder.string("a jump with no inverse")),
    )
    library.define_function(
        top,
        "emit",
        builder.tuple(
            builder.list_type(library.union_type("instruction")),
            library.record_type("layout"),
            builder.map_type(shorthands.string_type, library.record_type("signature")),
        ),
        shorthands.bytes,
        builder.sequence(
            builder.let("__output", builder.list_new(shorthands.ubyte)),
            builder.let("__layout", shorthands.argument_element(1)),
            builder.let("__index", shorthands.int_of(0)),
            builder.foreach(
                shorthands.argument_element(0),
                "__instruction",
                builder.sequence(
                    builder.let("__offset", shorthands.get(builder.field(layout, "offsets"), builder.use("__index"))),
                    shorthands.match(
                        builder.use("__instruction"),
                        "__payload",
                        [
                            ("no_operand", u1(payload_field("opcode"))),
                            (
                                "local",
                                builder.if_else(
                                    shorthands.greater(payload_field("index"), shorthands.int_of(255)),
                                    builder.sequence(
                                        u1(shorthands.int_of(OP["wide"])),
                                        u1(payload_field("opcode")),
                                        u2(payload_field("index")),
                                    ),
                                    builder.sequence(u1(payload_field("opcode")), u1(payload_field("index"))),
                                ),
                            ),
                            (
                                "iinc",
                                builder.if_else(
                                    wide_iinc(),
                                    builder.sequence(
                                        u1(shorthands.int_of(OP["wide"])),
                                        u1(shorthands.int_of(OP["iinc"])),
                                        u2(payload_field("index")),
                                        u2(payload_field("delta")),
                                    ),
                                    builder.sequence(
                                        u1(shorthands.int_of(OP["iinc"])),
                                        u1(payload_field("index")),
                                        u1(payload_field("delta")),
                                    ),
                                ),
                            ),
                            (
                                "push",
                                builder.sequence(
                                    u1(payload_field("opcode")),
                                    builder.if_else(
                                        builder.equal(payload_field("opcode"), shorthands.int_of(OP["bipush"])),
                                        u1(payload_field("value")),
                                        u2(payload_field("value")),
                                    ),
                                ),
                            ),
                            (
                                "ldc",
                                builder.if_else(
                                    payload_field("two_slots"),
                                    builder.sequence(u1(shorthands.int_of(OP["ldc2_w"])), u2(payload_field("index"))),
                                    builder.if_else(
                                        shorthands.greater(payload_field("index"), shorthands.int_of(255)),
                                        builder.sequence(
                                            u1(shorthands.int_of(OP["ldc_w"])), u2(payload_field("index"))
                                        ),
                                        builder.sequence(u1(shorthands.int_of(OP["ldc"])), u1(payload_field("index"))),
                                    ),
                                ),
                            ),
                            ("field", builder.sequence(u1(payload_field("opcode")), u2(payload_field("index")))),
                            (
                                "invoke",
                                builder.sequence(
                                    u1(payload_field("opcode")),
                                    u2(payload_field("index")),
                                    builder.if_only(
                                        builder.equal(
                                            payload_field("opcode"), shorthands.int_of(OP["invokeinterface"])
                                        ),
                                        builder.sequence(
                                            u1(
                                                shorthands.add(
                                                    library.call(
                                                        "argument_slots",
                                                        library.call(
                                                            "method_signature",
                                                            shorthands.argument_element(2),
                                                            payload_field("descriptor"),
                                                        ),
                                                    ),
                                                    shorthands.int_of(1),
                                                )
                                            ),
                                            u1(shorthands.int_of(0)),
                                        ),
                                    ),
                                ),
                            ),
                            (
                                "type_operation",
                                builder.sequence(u1(payload_field("opcode")), u2(payload_field("index"))),
                            ),
                            (
                                "invoke_dynamic",
                                builder.sequence(
                                    u1(shorthands.int_of(OP["invokedynamic"])),
                                    u2(payload_field("index")),
                                    u2(shorthands.int_of(0)),
                                ),
                            ),
                            (
                                "newarray",
                                builder.sequence(u1(shorthands.int_of(OP["newarray"])), u1(payload_field("atype"))),
                            ),
                            (
                                "multianewarray",
                                builder.sequence(
                                    u1(shorthands.int_of(OP["multianewarray"])),
                                    u2(payload_field("index")),
                                    u1(payload_field("dimensions")),
                                ),
                            ),
                            (
                                "jump",
                                builder.sequence(
                                    builder.let("__target", label_position(payload_field("target"))),
                                    builder.if_else(
                                        shorthands.get(builder.field(layout, "wide"), builder.use("__index")),
                                        builder.if_else(
                                            builder.equal(payload_field("opcode"), shorthands.int_of(OP["goto"])),
                                            builder.sequence(
                                                u1(shorthands.int_of(OP["goto_w"])),
                                                u4(shorthands.subtract(builder.use("__target"), offset)),
                                            ),
                                            builder.sequence(
                                                # the inverted condition skips the wide goto
                                                builder.let("__opcode", payload_field("opcode")),
                                                u1(inverse),
                                                u2(shorthands.int_of(8)),
                                                u1(shorthands.int_of(OP["goto_w"])),
                                                u4(
                                                    shorthands.subtract(
                                                        builder.use("__target"),
                                                        shorthands.add(offset, shorthands.int_of(3)),
                                                    )
                                                ),
                                            ),
                                        ),
                                        builder.sequence(
                                            u1(payload_field("opcode")),
                                            u2(shorthands.subtract(builder.use("__target"), offset)),
                                        ),
                                    ),
                                ),
                            ),
                            (
                                "tableswitch",
                                builder.sequence(
                                    u1(shorthands.int_of(OP["tableswitch"])),
                                    library.for_range(
                                        "__tableswitch_padding",
                                        "__padding_index",
                                        shorthands.padding(shorthands.add(offset, shorthands.int_of(1))),
                                        u1(shorthands.int_of(0)),
                                    ),
                                    u4(shorthands.subtract(label_position(payload_field("default")), offset)),
                                    u4(payload_field("low")),
                                    u4(payload_field("high")),
                                    builder.foreach(
                                        payload_field("targets"),
                                        "__label",
                                        u4(shorthands.subtract(label_position(builder.use("__label")), offset)),
                                    ),
                                ),
                            ),
                            (
                                "lookupswitch",
                                builder.sequence(
                                    u1(shorthands.int_of(OP["lookupswitch"])),
                                    library.for_range(
                                        "__lookupswitch_padding",
                                        "__padding_index",
                                        shorthands.padding(shorthands.add(offset, shorthands.int_of(1))),
                                        u1(shorthands.int_of(0)),
                                    ),
                                    u4(shorthands.subtract(label_position(payload_field("default")), offset)),
                                    u4(shorthands.length(payload_field("targets"))),
                                    builder.let("__j", shorthands.int_of(0)),
                                    builder.foreach(
                                        payload_field("targets"),
                                        "__label",
                                        builder.sequence(
                                            u4(shorthands.get(payload_field("matches"), builder.use("__j"))),
                                            u4(shorthands.subtract(label_position(builder.use("__label")), offset)),
                                            builder.increment(builder.use("__j")),
                                        ),
                                    ),
                                ),
                            ),
                            ("mark", builder.sequence()),
                            ("line", builder.sequence()),
                        ],
                        None,
                    ),
                    builder.increment(builder.use("__index")),
                ),
            ),
            builder.return_(builder.use("__output")),
        ),
    )


def analyze_function(builder, library, shorthands, top):
    verification_type_type = library.union_type("verification_type")
    frame_type = library.record_type("frame")
    flow = builder.use("__flow")
    layout = shorthands.argument("layout")

    def payload_field(*path):
        return builder.field(builder.use("__payload"), *path)

    def label_index(label):
        return shorthands.get(builder.field(layout, "label_indexes"), label)

    def enqueue(index):
        """Appends `index` to the worklist (`__pending` holds `__pending_count[0]` entries)."""
        return builder.sequence(
            builder.if_else(
                shorthands.less(
                    shorthands.get(builder.use("__pending_count"), shorthands.int_of(0)),
                    shorthands.length(builder.use("__pending")),
                ),
                shorthands.set_at(
                    builder.use("__pending"),
                    shorthands.get(builder.use("__pending_count"), shorthands.int_of(0)),
                    index,
                ),
                builder.push(builder.use("__pending"), index),
            ),
            shorthands.set_at(
                builder.use("__pending_count"),
                shorthands.int_of(0),
                shorthands.add(
                    shorthands.get(builder.use("__pending_count"), shorthands.int_of(0)), shorthands.int_of(1)
                ),
            ),
        )

    def merge_into(index, frame):
        """The frame `frame` flows into instruction `index`."""
        suffix = _unique_suffix()
        index_use = builder.use("__successor_" + suffix)
        return builder.sequence(
            builder.let("__successor_" + suffix, index),
            builder.if_only(
                shorthands.less(index_use, builder.use("__count")),
                builder.if_else(
                    shorthands.get(builder.field(flow, "has_frame"), index_use),
                    builder.if_only(
                        library.call(
                            "frame_merge",
                            shorthands.get(builder.field(flow, "frames"), index_use),
                            frame,
                            shorthands.argument("supers"),
                        ),
                        enqueue(index_use),
                    ),
                    builder.sequence(
                        shorthands.set_at(builder.field(flow, "frames"), index_use, library.call("frame_copy", frame)),
                        shorthands.set_at(builder.field(flow, "has_frame"), index_use, library.true()),
                        enqueue(index_use),
                    ),
                ),
            ),
        )

    def mark_targets(*labels):
        return builder.sequence(
            *[shorthands.set_at(builder.field(flow, "targets"), label_index(label), library.true()) for label in labels]
        )

    library.define_function(
        top,
        "analyze",
        library.record_type("analyze_arguments"),
        library.record_type("flow"),
        builder.sequence(
            builder.let("__instructions", shorthands.argument("instructions")),
            builder.let("__count", shorthands.length(builder.use("__instructions"))),
            builder.let(
                "__flow",
                library.make(
                    "flow",
                    entry("frames", builder.list_new(builder.lower(frame_type))),
                    entry("has_frame", builder.list_new(shorthands.bool)),
                    entry("targets", builder.list_new(shorthands.bool)),
                ),
            ),
            builder.let(
                "__empty",
                library.make(
                    "frame",
                    entry("locals", builder.list_new(builder.lower(verification_type_type))),
                    entry("stack", builder.list_new(builder.lower(verification_type_type))),
                    entry("height_depth", builder.list_new(shorthands.int, shorthands.int_of(0), shorthands.int_of(0))),
                ),
            ),
            library.for_range(
                "__frames_loop",
                "__index",
                builder.use("__count"),
                builder.push(builder.field(flow, "frames"), builder.use("__empty")),
                builder.push(builder.field(flow, "has_frame"), library.false()),
                builder.push(builder.field(flow, "targets"), library.false()),
            ),
            # the branch targets and handler starts; a widened conditional jump skips its goto_w, so the instruction
            # after it is a target too
            library.for_range(
                "__targets_loop",
                "__index",
                builder.use("__count"),
                shorthands.match(
                    shorthands.get(builder.use("__instructions"), builder.use("__index")),
                    "__payload",
                    [
                        (
                            "jump",
                            builder.sequence(
                                mark_targets(payload_field("target")),
                                builder.if_only(
                                    builder.if_else(
                                        shorthands.get(builder.field(layout, "wide"), builder.use("__index")),
                                        builder.not_(
                                            builder.equal(payload_field("opcode"), shorthands.int_of(OP["goto"]))
                                        ),
                                        library.false(),
                                    ),
                                    shorthands.set_at(
                                        builder.field(flow, "targets"),
                                        shorthands.add(builder.use("__index"), shorthands.int_of(1)),
                                        library.true(),
                                    ),
                                ),
                            ),
                        ),
                        (
                            "tableswitch",
                            builder.sequence(
                                mark_targets(payload_field("default")),
                                builder.foreach(
                                    payload_field("targets"), "__label", mark_targets(builder.use("__label"))
                                ),
                            ),
                        ),
                        (
                            "lookupswitch",
                            builder.sequence(
                                mark_targets(payload_field("default")),
                                builder.foreach(
                                    payload_field("targets"), "__label", mark_targets(builder.use("__label"))
                                ),
                            ),
                        ),
                    ],
                    builder.sequence(),
                ),
            ),
            builder.foreach(
                shorthands.argument("handlers"),
                "__handler",
                mark_targets(builder.field(builder.use("__handler"), "handler")),
            ),
            # the entry frame
            builder.let(
                "__signature",
                library.call("method_signature", shorthands.argument("signatures"), shorthands.argument("descriptor")),
            ),
            builder.let("__entry_frame", library.call("frame_copy", builder.use("__empty"))),
            builder.if_only(
                builder.not_(shorthands.argument("is_static")),
                library.call(
                    "set_local",
                    builder.use("__entry_frame"),
                    shorthands.int_of(0),
                    builder.if_else(
                        shorthands.argument("is_constructor"),
                        shorthands.verification_type("uninitialized_this"),
                        shorthands.verification_type("object", name=shorthands.argument("class_name")),
                    ),
                    shorthands.argument("statistics"),
                ),
            ),
            builder.foreach(
                builder.field(builder.use("__signature"), "arguments"),
                "__type",
                library.call(
                    "set_local",
                    builder.use("__entry_frame"),
                    shorthands.length(builder.field(builder.use("__entry_frame"), "locals")),
                    builder.use("__type"),
                    shorthands.argument("statistics"),
                ),
            ),
            shorthands.statistic_max(
                shorthands.argument("statistics"),
                1,
                shorthands.length(builder.field(builder.use("__entry_frame"), "locals")),
            ),
            builder.let("__pending", builder.list_new(shorthands.int)),
            builder.let("__pending_count", builder.list_new(shorthands.int, shorthands.int_of(0))),
            builder.if_only(
                shorthands.greater(builder.use("__count"), shorthands.int_of(0)),
                merge_into(shorthands.int_of(0), builder.use("__entry_frame")),
            ),
            library.while_(
                "__worklist_loop",
                shorthands.greater(
                    shorthands.get(builder.use("__pending_count"), shorthands.int_of(0)), shorthands.int_of(0)
                ),
                shorthands.set_at(
                    builder.use("__pending_count"),
                    shorthands.int_of(0),
                    shorthands.subtract(
                        shorthands.get(builder.use("__pending_count"), shorthands.int_of(0)), shorthands.int_of(1)
                    ),
                ),
                builder.let(
                    "__current",
                    shorthands.get(
                        builder.use("__pending"), shorthands.get(builder.use("__pending_count"), shorthands.int_of(0))
                    ),
                ),
                builder.let(
                    "__frame",
                    library.call("frame_copy", shorthands.get(builder.field(flow, "frames"), builder.use("__current"))),
                ),
                builder.let("__instruction", shorthands.get(builder.use("__instructions"), builder.use("__current"))),
                # handlers covering this instruction see its locals with the exception on the stack
                builder.foreach(
                    shorthands.argument("handlers"),
                    "__handler",
                    builder.if_only(
                        builder.if_else(
                            shorthands.greater_equal(
                                builder.use("__current"), label_index(builder.field(builder.use("__handler"), "start"))
                            ),
                            shorthands.less(
                                builder.use("__current"), label_index(builder.field(builder.use("__handler"), "end"))
                            ),
                            library.false(),
                        ),
                        builder.sequence(
                            builder.let("__handler_frame", library.call("frame_copy", builder.use("__frame"))),
                            shorthands.set_height(builder.use("__handler_frame"), shorthands.int_of(0)),
                            shorthands.set_depth(builder.use("__handler_frame"), shorthands.int_of(0)),
                            library.call(
                                "stack_push",
                                builder.use("__handler_frame"),
                                shorthands.verification_type(
                                    "object",
                                    name=builder.match_of(
                                        builder.field(builder.use("__handler"), "catch"),
                                        "__catch_name",
                                        None,
                                        entry("some", builder.use("__catch_name")),
                                        entry("none", builder.string_constant(THROWABLE)),
                                    ),
                                ),
                                shorthands.argument("statistics"),
                            ),
                            merge_into(
                                label_index(builder.field(builder.use("__handler"), "handler")),
                                builder.use("__handler_frame"),
                            ),
                        ),
                    ),
                ),
                library.call(
                    "effect",
                    library.make(
                        "effect_arguments",
                        entry("frame", builder.use("__frame")),
                        entry("instruction", builder.use("__instruction")),
                        entry("offset", shorthands.get(builder.field(layout, "offsets"), builder.use("__current"))),
                        entry("class_name", shorthands.argument("class_name")),
                        entry("statistics", shorthands.argument("statistics")),
                        entry("signatures", shorthands.argument("signatures")),
                    ),
                ),
                # successors
                shorthands.match(
                    builder.use("__instruction"),
                    "__payload",
                    [
                        (
                            "no_operand",
                            builder.sequence(
                                builder.let("__opcode", payload_field("opcode")),
                                builder.if_only(
                                    builder.not_(
                                        int_switch(
                                            builder,
                                            builder.use("__opcode"),
                                            {opcode: library.true() for opcode in assembler_tables.TERMINAL},
                                            library.false(),
                                        )
                                    ),
                                    merge_into(
                                        shorthands.add(builder.use("__current"), shorthands.int_of(1)),
                                        builder.use("__frame"),
                                    ),
                                ),
                            ),
                        ),
                        (
                            "jump",
                            builder.sequence(
                                builder.if_only(
                                    builder.not_(builder.equal(payload_field("opcode"), shorthands.int_of(OP["goto"]))),
                                    merge_into(
                                        shorthands.add(builder.use("__current"), shorthands.int_of(1)),
                                        builder.use("__frame"),
                                    ),
                                ),
                                merge_into(label_index(payload_field("target")), builder.use("__frame")),
                            ),
                        ),
                        (
                            "tableswitch",
                            builder.sequence(
                                merge_into(label_index(payload_field("default")), builder.use("__frame")),
                                builder.foreach(
                                    payload_field("targets"),
                                    "__label",
                                    merge_into(label_index(builder.use("__label")), builder.use("__frame")),
                                ),
                            ),
                        ),
                        (
                            "lookupswitch",
                            builder.sequence(
                                merge_into(label_index(payload_field("default")), builder.use("__frame")),
                                builder.foreach(
                                    payload_field("targets"),
                                    "__label",
                                    merge_into(label_index(builder.use("__label")), builder.use("__frame")),
                                ),
                            ),
                        ),
                    ],
                    merge_into(shorthands.add(builder.use("__current"), shorthands.int_of(1)), builder.use("__frame")),
                ),
            ),
            builder.return_(flow),
        ),
    )
    # a frame's verification types for the class file
    library.define_function(
        top,
        "verification_type_of",
        builder.tuple(verification_type_type, library.record_type("pool_state")),
        shorthands.class_file_signature_type("VerificationType"),
        builder.sequence(
            builder.return_(
                shorthands.match(
                    shorthands.argument_element(0),
                    "__payload",
                    [
                        ("top", shorthands.construct("VerificationType", "Top", builder.tuple())),
                        ("int", shorthands.construct("VerificationType", "Integer", builder.tuple())),
                        ("float", shorthands.construct("VerificationType", "Float", builder.tuple())),
                        ("long", shorthands.construct("VerificationType", "Long", builder.tuple())),
                        ("double", shorthands.construct("VerificationType", "Double", builder.tuple())),
                        ("null", shorthands.construct("VerificationType", "Null", builder.tuple())),
                        (
                            "uninitialized_this",
                            shorthands.construct("VerificationType", "UninitializedThis", builder.tuple()),
                        ),
                        (
                            "uninitialized",
                            shorthands.construct(
                                "VerificationType",
                                "Uninitialized",
                                shorthands.ushort_of(builder.field(builder.use("__payload"), "offset")),
                            ),
                        ),
                        (
                            "object",
                            shorthands.construct(
                                "VerificationType",
                                "Object",
                                shorthands.ushort_of(
                                    library.call(
                                        "pool_class",
                                        shorthands.argument_element(1),
                                        builder.field(builder.use("__payload"), "name"),
                                    )
                                ),
                            ),
                        ),
                    ],
                    None,
                )
            )
        ),
    )
    # the StackMapTable frames: a full frame at every target, from the first real instruction at its offset
    frames_layout = builder.use("__layout")
    library.define_function(
        top,
        "frames_of",
        builder.tuple(
            library.record_type("flow"),
            library.record_type("layout"),
            builder.list_type(library.union_type("instruction")),
            library.record_type("pool_state"),
        ),
        builder.list_type(shorthands.class_file_signature_type("Frame")),
        builder.sequence(
            builder.let("__flow", shorthands.argument_element(0)),
            builder.let("__layout", shorthands.argument_element(1)),
            builder.let("__frames", builder.list_new(shorthands.class_file_type("Frame"))),
            builder.let("__previous_offset", shorthands.int_of(-1)),
            builder.let("__pending", library.false()),
            library.for_range(
                "__frames_loop",
                "__i",
                shorthands.length(builder.field(flow, "frames")),
                builder.if_only(
                    shorthands.get(builder.field(flow, "targets"), builder.use("__i")),
                    shorthands.set(builder.use("__pending"), library.true()),
                ),
                builder.if_only(
                    shorthands.match(
                        shorthands.get(shorthands.argument_element(2), builder.use("__i")),
                        "__payload",
                        [("mark", library.false()), ("line", library.false())],
                        library.true(),
                    ),
                    builder.sequence(
                        builder.let(
                            "__offset", shorthands.get(builder.field(frames_layout, "offsets"), builder.use("__i"))
                        ),
                        builder.if_only(
                            builder.not_(shorthands.get(builder.field(flow, "has_frame"), builder.use("__i"))),
                            library.panic(
                                builder.string("unreachable code at offset "),
                                builder.to_string(builder.use("__offset")),
                            ),
                        ),
                        builder.if_only(
                            builder.use("__pending"),
                            builder.sequence(
                                shorthands.set(builder.use("__pending"), library.false()),
                                builder.let(
                                    "__frame", shorthands.get(builder.field(flow, "frames"), builder.use("__i"))
                                ),
                                builder.let(
                                    "__locals", builder.list_new(shorthands.class_file_type("VerificationType"))
                                ),
                                # locals up to the last one that is not top; a wide local's second slot is implied
                                builder.let("__last", shorthands.int_of(-1)),
                                library.for_range(
                                    "__last_loop",
                                    "__index",
                                    shorthands.length(builder.field(builder.use("__frame"), "locals")),
                                    builder.if_only(
                                        builder.not_(
                                            shorthands.is_variant(
                                                shorthands.get(
                                                    builder.field(builder.use("__frame"), "locals"),
                                                    builder.use("__index"),
                                                ),
                                                "verification_type",
                                                "top",
                                            )
                                        ),
                                        shorthands.set(builder.use("__last"), builder.use("__index")),
                                    ),
                                ),
                                builder.let("__index", shorthands.int_of(0)),
                                library.while_(
                                    "__locals_loop",
                                    shorthands.less_equal(builder.use("__index"), builder.use("__last")),
                                    builder.let(
                                        "__type",
                                        shorthands.get(
                                            builder.field(builder.use("__frame"), "locals"), builder.use("__index")
                                        ),
                                    ),
                                    builder.push(
                                        builder.use("__locals"),
                                        library.call(
                                            "verification_type_of",
                                            builder.use("__type"),
                                            shorthands.argument_element(3),
                                        ),
                                    ),
                                    shorthands.set(
                                        builder.use("__index"),
                                        shorthands.add(
                                            builder.use("__index"),
                                            library.call("verification_type_width", builder.use("__type")),
                                        ),
                                    ),
                                ),
                                builder.let(
                                    "__stack", builder.list_new(shorthands.class_file_type("VerificationType"))
                                ),
                                library.for_range(
                                    "__stack_loop",
                                    "__index",
                                    shorthands.height(builder.use("__frame")),
                                    builder.push(
                                        builder.use("__stack"),
                                        library.call(
                                            "verification_type_of",
                                            shorthands.get(
                                                builder.field(builder.use("__frame"), "stack"), builder.use("__index")
                                            ),
                                            shorthands.argument_element(3),
                                        ),
                                    ),
                                ),
                                builder.push(
                                    builder.use("__frames"),
                                    shorthands.construct(
                                        "Frame",
                                        "full_frame",
                                        builder.module_builder.as_(
                                            builder.record(
                                                entry(
                                                    "offset_delta",
                                                    shorthands.ushort_of(
                                                        builder.if_else(
                                                            shorthands.less(
                                                                builder.use("__previous_offset"), shorthands.int_of(0)
                                                            ),
                                                            builder.use("__offset"),
                                                            shorthands.subtract(
                                                                shorthands.subtract(
                                                                    builder.use("__offset"),
                                                                    builder.use("__previous_offset"),
                                                                ),
                                                                shorthands.int_of(1),
                                                            ),
                                                        )
                                                    ),
                                                ),
                                                entry("locals", builder.use("__locals")),
                                                entry("stack", builder.use("__stack")),
                                            ),
                                            shorthands.class_file_type("FrameFull"),
                                        ),
                                    ),
                                ),
                                shorthands.set(builder.use("__previous_offset"), builder.use("__offset")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("__frames")),
        ),
    )


# --- the method and class builder objects ---


def _attribute(builder, library, shorthands, name, body_value):
    """An Attribute from a typed body, through the class file library (the pool holds the name: `bytes` interns the
    attribute names first); the codec's refusal becomes the assembler's error."""
    union = builder.module_builder.as_(
        builder.call(
            shorthands.class_file("attribute", "bodies", name, "variant"),
            builder.module_builder.as_(
                builder.record(entry("value", body_value)), shorthands.class_file("attribute", "bodies", name, "type")
            ),
        ),
        shorthands.class_file("attribute", "body_type"),
    )
    return builder.module_builder.try_catch_finally(
        builder.call(
            shorthands.class_file("attribute", "attribute_encode"),
            builder.tuple(builder.field(builder.use("__pool"), "entries"), union),
        ),
        (
            "__error",
            shorthands.class_file("error_type"),
            builder.module_builder.throw_(
                library.make(
                    "error",
                    entry(
                        "message",
                        builder.concatenate(
                            builder.string("attribute " + name + ": "),
                            builder.call(
                                builder.lower(builder.field(builder.use("inarybay_dynamic"), "error", "text")),
                                builder.use("__error"),
                            ),
                        ),
                    ),
                )
            ),
        ),
        None,
    )


def method_object(builder, library, shorthands, top):
    signatures_type = builder.map_type(shorthands.string_type, library.record_type("signature"))
    inner_type = builder.record(
        entry("name", shorthands.string_type),
        entry("descriptor", shorthands.string_type),
        entry("flags", shorthands.int),
        entry("instructions", builder.list_type(library.union_type("instruction"))),
        entry("label_count", shorthands.int_list),
        entry("handlers", builder.list_type(library.record_type("handler"))),
        entry("throws", builder.list_type(shorthands.string_type)),
        entry("pool", library.record_type("pool_state")),
        entry("class_name", shorthands.string_type),
        entry("supers", builder.map_type(shorthands.string_type, shorthands.string_type)),
        entry("signatures", signatures_type),
        entry("bootstrap_methods", builder.list_type(library.record_type("bootstrap_method_entry"))),
        entry("bootstrap_method_keys", builder.map_type(shorthands.string_type, shorthands.int_box)),
    )
    top.append(builder.let("method_object", builder.define_object(builder.use("definer"), QUALIFIER + ".method")))
    top.append(builder.object_implementation(builder.use("method_object"), inner_type))

    def method(name, argument_type, return_type, body_, exception=None):
        return_option = builder.option_type_some(return_type) if return_type is not None else builder.option_type_none()
        exception_type = (
            builder.module_builder.option_none_type()
            if exception is None
            else builder.module_builder.option_some_type(exception)
        )
        top.append(
            builder.method_implementation(
                builder.use("method_object"), name, argument_type, return_option, exception_type, builder.stage(body_)
            )
        )

    def emit(kind, **fields):
        return builder.push(shorthands.inner("instructions"), shorthands.instruction(kind, **fields))

    def pool(name, *arguments):
        return library.call("pool_" + name, shorthands.inner("pool"), *arguments)

    def family(opcode, names, what):
        """Panics unless `opcode` is one of the mnemonics `names` (`what`: the call)."""
        return builder.if_only(
            builder.not_(int_switch(builder, opcode, {OP[name]: library.true() for name in names}, library.false())),
            library.panic(
                builder.string("opcode "), builder.to_string(opcode), builder.string(" is not "), builder.string(what)
            ),
        )

    method(
        "label",
        builder.tuple(),
        shorthands.int,
        builder.sequence(
            builder.let("__label", shorthands.get(shorthands.inner("label_count"), shorthands.int_of(0))),
            shorthands.set_at(
                shorthands.inner("label_count"),
                shorthands.int_of(0),
                shorthands.add(builder.use("__label"), shorthands.int_of(1)),
            ),
            builder.return_(builder.use("__label")),
        ),
    )
    method("mark", shorthands.int, None, emit("mark", label=shorthands.argument()))
    method("line", shorthands.int, None, emit("line", line=shorthands.argument()))
    method("throws", shorthands.string_type, None, builder.push(shorthands.inner("throws"), shorthands.argument()))
    method("no_operand", shorthands.int, None, emit("no_operand", opcode=shorthands.argument()))
    method(
        "local",
        builder.tuple(shorthands.int, shorthands.int),
        None,
        builder.sequence(
            builder.if_only(
                builder.equal(shorthands.argument_element(0), shorthands.int_of(OP["ret"])),
                library.panic(builder.string("ret is not supported")),
            ),
            family(
                shorthands.argument_element(0),
                [name for name, _ in opcodes.WIDE_OPCODES if name not in ("ret", "iinc")],
                "a local variable opcode",
            ),
            emit("local", opcode=shorthands.argument_element(0), index=shorthands.argument_element(1)),
        ),
    )
    method(
        "iinc",
        builder.tuple(shorthands.int, shorthands.int),
        None,
        emit("iinc", index=shorthands.argument_element(0), delta=shorthands.argument_element(1)),
    )

    def between(value, low, high):
        return builder.if_else(
            shorthands.greater_equal(value, shorthands.int_of(low)),
            shorthands.less_equal(value, shorthands.int_of(high)),
            library.false(),
        )

    method(
        "push_int",
        shorthands.int,
        None,
        builder.if_else(
            between(shorthands.argument(), -1, 5),
            emit("no_operand", opcode=shorthands.add(shorthands.argument(), shorthands.int_of(3))),
            builder.if_else(
                between(shorthands.argument(), -128, 127),
                emit("push", opcode=shorthands.int_of(OP["bipush"]), value=shorthands.argument()),
                builder.if_else(
                    between(shorthands.argument(), -32768, 32767),
                    emit("push", opcode=shorthands.int_of(OP["sipush"]), value=shorthands.argument()),
                    emit(
                        "ldc",
                        index=pool("int", shorthands.argument()),
                        two_slots=library.false(),
                        type=shorthands.verification_type("int"),
                    ),
                ),
            ),
        ),
    )
    method(
        "push_long",
        shorthands.long,
        None,
        emit(
            "ldc",
            index=pool("long", shorthands.argument()),
            two_slots=library.true(),
            type=shorthands.verification_type("long"),
        ),
    )
    method(
        "push_float",
        shorthands.uint,
        None,
        emit(
            "ldc",
            index=pool("float", shorthands.argument()),
            two_slots=library.false(),
            type=shorthands.verification_type("float"),
        ),
    )
    method(
        "push_double",
        shorthands.ulong,
        None,
        emit(
            "ldc",
            index=pool("double", shorthands.argument()),
            two_slots=library.true(),
            type=shorthands.verification_type("double"),
        ),
    )
    method(
        "push_string",
        shorthands.string_type,
        None,
        emit(
            "ldc",
            index=pool("string", shorthands.argument()),
            two_slots=library.false(),
            type=shorthands.verification_type("object", name=builder.string("java/lang/String")),
        ),
    )
    method(
        "push_class",
        shorthands.string_type,
        None,
        emit(
            "ldc",
            index=pool("class", shorthands.argument()),
            two_slots=library.false(),
            type=shorthands.verification_type("object", name=builder.string("java/lang/Class")),
        ),
    )
    method(
        "ldc",
        library.union_type("constant"),
        None,
        emit(
            "ldc",
            index=pool("constant", shorthands.argument()),
            two_slots=shorthands.match(
                shorthands.argument(),
                "__constant",
                [("long", library.true()), ("double", library.true())],
                library.false(),
            ),
            type=shorthands.match(
                shorthands.argument(),
                "__constant",
                [
                    ("int", shorthands.verification_type("int")),
                    ("long", shorthands.verification_type("long")),
                    ("float", shorthands.verification_type("float")),
                    ("double", shorthands.verification_type("double")),
                    ("string", shorthands.verification_type("object", name=builder.string("java/lang/String"))),
                    ("class", shorthands.verification_type("object", name=builder.string("java/lang/Class"))),
                    (
                        "method_type",
                        shorthands.verification_type("object", name=builder.string("java/lang/invoke/MethodType")),
                    ),
                    (
                        "handle",
                        shorthands.verification_type("object", name=builder.string("java/lang/invoke/MethodHandle")),
                    ),
                ],
                None,
            ),
        ),
    )
    method(
        "field",
        builder.tuple(shorthands.int, shorthands.string_type, shorthands.string_type, shorthands.string_type),
        None,
        builder.sequence(
            family(
                shorthands.argument_element(0), ["getstatic", "putstatic", "getfield", "putfield"], "a field opcode"
            ),
            emit(
                "field",
                opcode=shorthands.argument_element(0),
                index=pool(
                    "field_reference",
                    shorthands.argument_element(1),
                    shorthands.argument_element(2),
                    shorthands.argument_element(3),
                ),
                descriptor=shorthands.argument_element(3),
            ),
        ),
    )
    method(
        "invoke",
        builder.tuple(
            shorthands.int, shorthands.string_type, shorthands.string_type, shorthands.string_type, shorthands.bool
        ),
        None,
        builder.sequence(
            family(
                shorthands.argument_element(0),
                ["invokevirtual", "invokespecial", "invokestatic", "invokeinterface"],
                "an invoke opcode",
            ),
            builder.let(
                "__interface",
                builder.if_else(
                    builder.equal(shorthands.argument_element(0), shorthands.int_of(OP["invokeinterface"])),
                    library.true(),
                    shorthands.argument_element(4),
                ),
            ),
            emit(
                "invoke",
                opcode=shorthands.argument_element(0),
                index=pool(
                    "method_reference",
                    shorthands.argument_element(1),
                    shorthands.argument_element(2),
                    shorthands.argument_element(3),
                    builder.use("__interface"),
                ),
                owner=shorthands.argument_element(1),
                name=shorthands.argument_element(2),
                descriptor=shorthands.argument_element(3),
                interface=builder.use("__interface"),
            ),
        ),
    )
    method(
        "invokedynamic",
        library.record_type("invokedynamic_arguments"),
        None,
        builder.sequence(
            builder.let(
                "arg",
                builder.module_builder.as_(builder.use("arg"), library.body_record_type("invokedynamic_arguments")),
            ),
            builder.let("__handle", pool("constant", shorthands.argument("handle"))),
            builder.let("__arguments", builder.list_new(shorthands.int)),
            builder.let("__key", builder.concatenate(builder.string("B:"), builder.to_string(builder.use("__handle")))),
            builder.foreach(
                shorthands.argument("arguments"),
                "__constant",
                builder.sequence(
                    builder.let("__constant_index", pool("constant", builder.use("__constant"))),
                    builder.push(builder.use("__arguments"), builder.use("__constant_index")),
                    shorthands.set(
                        builder.use("__key"),
                        builder.concatenate(
                            builder.use("__key"),
                            builder.string(","),
                            builder.to_string(builder.use("__constant_index")),
                        ),
                    ),
                ),
            ),
            builder.let(
                "__bootstrap_method",
                builder.if_else(
                    builder.call_method(shorthands.inner("bootstrap_method_keys"), "has", builder.use("__key")),
                    builder.module_builder.as_(
                        builder.call_method(shorthands.inner("bootstrap_method_keys"), "get", builder.use("__key")),
                        shorthands.int,
                    ),
                    library.block(
                        "__new_bootstrap_method",
                        builder.let("__index", shorthands.length(shorthands.inner("bootstrap_methods"))),
                        builder.push(
                            shorthands.inner("bootstrap_methods"),
                            library.make(
                                "bootstrap_method_entry",
                                entry("handle", builder.use("__handle")),
                                entry("arguments", builder.use("__arguments")),
                            ),
                        ),
                        builder.call_method(
                            shorthands.inner("bootstrap_method_keys"),
                            "put",
                            builder.tuple(
                                builder.use("__key"),
                                builder.module_builder.as_(builder.use("__index"), shorthands.int_box),
                            ),
                        ),
                        builder.use("__index"),
                    ),
                ),
            ),
            emit(
                "invoke_dynamic",
                index=pool(
                    "invoke_dynamic",
                    builder.use("__bootstrap_method"),
                    shorthands.argument("name"),
                    shorthands.argument("descriptor"),
                ),
                descriptor=shorthands.argument("descriptor"),
            ),
        ),
    )
    method(
        "type_operation",
        builder.tuple(shorthands.int, shorthands.string_type),
        None,
        builder.sequence(
            family(shorthands.argument_element(0), ["new", "anewarray", "checkcast", "instanceof"], "a type opcode"),
            emit(
                "type_operation",
                opcode=shorthands.argument_element(0),
                index=pool("class", shorthands.argument_element(1)),
                name=shorthands.argument_element(1),
            ),
        ),
    )
    method("newarray", shorthands.int, None, emit("newarray", atype=shorthands.argument()))
    method(
        "multianewarray",
        builder.tuple(shorthands.string_type, shorthands.int),
        None,
        builder.sequence(
            builder.if_only(
                builder.if_else(
                    shorthands.less(shorthands.argument_element(1), shorthands.int_of(1)),
                    library.true(),
                    shorthands.greater(shorthands.argument_element(1), shorthands.int_of(255)),
                ),
                library.panic(
                    builder.string("multianewarray: "),
                    builder.to_string(shorthands.argument_element(1)),
                    builder.string(" dimensions (1 to 255)"),
                ),
            ),
            emit(
                "multianewarray",
                index=pool("class", shorthands.argument_element(0)),
                name=shorthands.argument_element(0),
                dimensions=shorthands.argument_element(1),
            ),
        ),
    )
    method(
        "jump",
        builder.tuple(shorthands.int, shorthands.int),
        None,
        builder.sequence(
            builder.if_only(
                builder.equal(shorthands.argument_element(0), shorthands.int_of(OP["jsr"])),
                library.panic(builder.string("jsr is not supported")),
            ),
            family(
                shorthands.argument_element(0),
                [
                    "goto",
                    *[name for name, opcode, _ in opcodes.OPCODES if opcode in assembler_tables.CONDITIONAL_JUMPS],
                ],
                "a jump opcode",
            ),
            emit("jump", opcode=shorthands.argument_element(0), target=shorthands.argument_element(1)),
        ),
    )
    method(
        "tableswitch",
        library.record_type("tableswitch_arguments"),
        None,
        builder.sequence(
            builder.let(
                "arg", builder.module_builder.as_(builder.use("arg"), library.body_record_type("tableswitch_arguments"))
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        shorthands.length(shorthands.argument("targets")),
                        shorthands.add(
                            shorthands.subtract(shorthands.argument("high"), shorthands.argument("low")),
                            shorthands.int_of(1),
                        ),
                    )
                ),
                library.panic(builder.string("tableswitch: the targets must be one per value from low to high")),
            ),
            emit(
                "tableswitch",
                default=shorthands.argument("default"),
                low=shorthands.argument("low"),
                high=shorthands.argument("high"),
                targets=shorthands.argument("targets"),
            ),
        ),
    )
    method(
        "lookupswitch",
        library.record_type("lookupswitch_arguments"),
        None,
        builder.sequence(
            builder.let(
                "arg",
                builder.module_builder.as_(builder.use("arg"), library.body_record_type("lookupswitch_arguments")),
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        shorthands.length(shorthands.argument("targets")),
                        shorthands.length(shorthands.argument("matches")),
                    )
                ),
                library.panic(builder.string("lookupswitch: one target per match")),
            ),
            library.for_range(
                "__matches_loop",
                "__index",
                shorthands.subtract(shorthands.length(shorthands.argument("matches")), shorthands.int_of(1)),
                builder.if_only(
                    shorthands.greater_equal(
                        shorthands.get(shorthands.argument("matches"), builder.use("__index")),
                        shorthands.get(
                            shorthands.argument("matches"), shorthands.add(builder.use("__index"), shorthands.int_of(1))
                        ),
                    ),
                    library.panic(builder.string("lookupswitch: the matches must be strictly increasing")),
                ),
            ),
            emit(
                "lookupswitch",
                default=shorthands.argument("default"),
                matches=shorthands.argument("matches"),
                targets=shorthands.argument("targets"),
            ),
        ),
    )
    method(
        "try_catch",
        library.record_type("handler"),
        None,
        builder.sequence(
            builder.let("arg", builder.module_builder.as_(builder.use("arg"), library.body_record_type("handler"))),
            builder.push(shorthands.inner("handlers"), builder.use("arg")),
        ),
    )
    for name, field in [("name", "name"), ("descriptor", "descriptor")]:
        method(
            name, builder.tuple(), shorthands.string_type, builder.sequence(builder.return_(shorthands.inner(field)))
        )
    method("flags", builder.tuple(), shorthands.int, builder.sequence(builder.return_(shorthands.inner("flags"))))
    method(
        "throws_list",
        builder.tuple(),
        builder.list_type(shorthands.string_type),
        builder.sequence(builder.return_(shorthands.inner("throws"))),
    )
    method(
        "instruction_count",
        builder.tuple(),
        shorthands.int,
        builder.sequence(builder.return_(shorthands.length(shorthands.inner("instructions")))),
    )

    def fail(*parts):
        return builder.module_builder.throw_(
            library.make(
                "error",
                entry(
                    "message",
                    builder.concatenate(
                        builder.string("method "), shorthands.inner("name"), builder.string(": "), *parts
                    ),
                ),
            )
        )

    def limit(value, what, maximum=U16_MAX):
        return builder.if_only(
            shorthands.greater(value, shorthands.int_of(maximum)),
            fail(
                builder.string(what),
                builder.string(" "),
                builder.to_string(value),
                builder.string(" exceeds "),
                builder.string(str(maximum)),
            ),
        )

    def payload_field(*path):
        return builder.field(builder.use("__payload"), *path)

    # the Code attribute body: layout, bytes, frames
    layout = builder.use("__layout")
    method(
        "code",
        builder.tuple(),
        shorthands.class_file_signature_type("AttributeCode"),
        builder.sequence(
            builder.let("__pool", shorthands.inner("pool")),
            builder.if_only(
                builder.equal(shorthands.length(shorthands.inner("instructions")), shorthands.int_of(0)),
                library.panic(builder.string("a method without instructions")),
            ),
            builder.let(
                "__layout",
                library.call(
                    "layout",
                    shorthands.inner("instructions"),
                    shorthands.get(shorthands.inner("label_count"), shorthands.int_of(0)),
                ),
            ),
            library.call(
                "check_labels",
                library.make(
                    "check_arguments",
                    entry("instructions", shorthands.inner("instructions")),
                    entry("layout", builder.use("__layout")),
                    entry("handlers", shorthands.inner("handlers")),
                    entry("label_count", shorthands.get(shorthands.inner("label_count"), shorthands.int_of(0))),
                ),
            ),
            limit(shorthands.get(builder.field(layout, "size"), shorthands.int_of(0)), "the code length"),
            limit(shorthands.length(shorthands.inner("handlers")), "the exception table length"),
            builder.foreach(
                shorthands.inner("instructions"),
                "__instruction",
                shorthands.match(
                    builder.use("__instruction"),
                    "__payload",
                    [
                        ("local", limit(payload_field("index"), "local index")),
                        (
                            "iinc",
                            builder.sequence(
                                limit(payload_field("index"), "local index"),
                                builder.if_only(
                                    builder.if_else(
                                        shorthands.less(payload_field("delta"), shorthands.int_of(-32768)),
                                        library.true(),
                                        shorthands.greater(payload_field("delta"), shorthands.int_of(32767)),
                                    ),
                                    fail(
                                        builder.string("iinc delta "),
                                        builder.to_string(payload_field("delta")),
                                        builder.string(" exceeds 16 bits"),
                                    ),
                                ),
                            ),
                        ),
                        ("line", limit(payload_field("line"), "line number")),
                    ],
                    builder.sequence(),
                ),
            ),
            builder.let(
                "__code",
                library.call(
                    "emit", shorthands.inner("instructions"), builder.use("__layout"), shorthands.inner("signatures")
                ),
            ),
            builder.let("__statistics", builder.list_new(shorthands.int, shorthands.int_of(0), shorthands.int_of(0))),
            builder.let(
                "__flow",
                library.call(
                    "analyze",
                    library.make(
                        "analyze_arguments",
                        entry("instructions", shorthands.inner("instructions")),
                        entry("layout", builder.use("__layout")),
                        entry("handlers", shorthands.inner("handlers")),
                        entry("descriptor", shorthands.inner("descriptor")),
                        entry(
                            "is_static",
                            builder.equal(
                                shorthands.bitwise_and(
                                    shorthands.inner("flags"), shorthands.int_of(assembler_tables.ACCESS["static"])
                                ),
                                shorthands.int_of(8),
                            ),
                        ),
                        entry("is_constructor", builder.equal(shorthands.inner("name"), builder.string("<init>"))),
                        entry("class_name", shorthands.inner("class_name")),
                        entry("statistics", builder.use("__statistics")),
                        entry("supers", shorthands.inner("supers")),
                        entry("signatures", shorthands.inner("signatures")),
                    ),
                ),
            ),
            limit(shorthands.get(builder.use("__statistics"), shorthands.int_of(0)), "max_stack"),
            limit(shorthands.get(builder.use("__statistics"), shorthands.int_of(1)), "max_locals"),
            builder.let(
                "__frames",
                library.call(
                    "frames_of",
                    builder.use("__flow"),
                    builder.use("__layout"),
                    shorthands.inner("instructions"),
                    builder.use("__pool"),
                ),
            ),
            builder.let("__attributes", builder.list_new(shorthands.class_file_type("Attribute"))),
            builder.if_only(
                shorthands.greater(shorthands.length(builder.use("__frames")), shorthands.int_of(0)),
                builder.push(
                    builder.use("__attributes"),
                    _attribute(
                        builder,
                        library,
                        shorthands,
                        "StackMapTable",
                        builder.module_builder.as_(
                            builder.record(entry("entries", builder.use("__frames"))),
                            shorthands.class_file_type("StackMapTable"),
                        ),
                    ),
                ),
            ),
            builder.let("__lines", builder.list_new(shorthands.class_file_type("LineNumber"))),
            builder.let("__index", shorthands.int_of(0)),
            builder.foreach(
                shorthands.inner("instructions"),
                "__instruction",
                builder.sequence(
                    shorthands.match(
                        builder.use("__instruction"),
                        "__payload",
                        [
                            (
                                "line",
                                builder.push(
                                    builder.use("__lines"),
                                    builder.module_builder.as_(
                                        builder.record(
                                            entry(
                                                "start_pc",
                                                shorthands.ushort_of(
                                                    shorthands.get(
                                                        builder.field(layout, "offsets"), builder.use("__index")
                                                    )
                                                ),
                                            ),
                                            entry(
                                                "line_number",
                                                shorthands.ushort_of(builder.field(builder.use("__payload"), "line")),
                                            ),
                                        ),
                                        shorthands.class_file_type("LineNumber"),
                                    ),
                                ),
                            )
                        ],
                        builder.sequence(),
                    ),
                    builder.increment(builder.use("__index")),
                ),
            ),
            limit(shorthands.length(builder.use("__lines")), "the line number table length"),
            builder.if_only(
                shorthands.greater(shorthands.length(builder.use("__lines")), shorthands.int_of(0)),
                builder.push(
                    builder.use("__attributes"),
                    _attribute(
                        builder,
                        library,
                        shorthands,
                        "LineNumberTable",
                        builder.module_builder.as_(
                            builder.record(entry("lines", builder.use("__lines"))),
                            shorthands.class_file_type("LineNumberTable"),
                        ),
                    ),
                ),
            ),
            builder.let("__handlers", builder.list_new(shorthands.class_file_type("ExceptionEntry"))),
            builder.foreach(
                shorthands.inner("handlers"),
                "__handler",
                builder.push(
                    builder.use("__handlers"),
                    builder.module_builder.as_(
                        builder.record(
                            entry(
                                "start_pc",
                                shorthands.ushort_of(
                                    shorthands.get(
                                        builder.field(layout, "label_positions"),
                                        builder.field(builder.use("__handler"), "start"),
                                    )
                                ),
                            ),
                            entry(
                                "end_pc",
                                shorthands.ushort_of(
                                    shorthands.get(
                                        builder.field(layout, "label_positions"),
                                        builder.field(builder.use("__handler"), "end"),
                                    )
                                ),
                            ),
                            entry(
                                "handler_pc",
                                shorthands.ushort_of(
                                    shorthands.get(
                                        builder.field(layout, "label_positions"),
                                        builder.field(builder.use("__handler"), "handler"),
                                    )
                                ),
                            ),
                            entry(
                                "catch_type",
                                shorthands.ushort_of(
                                    builder.match_of(
                                        builder.field(builder.use("__handler"), "catch"),
                                        "__catch_name",
                                        None,
                                        entry("some", pool("class", builder.use("__catch_name"))),
                                        entry("none", shorthands.int_of(0)),
                                    )
                                ),
                            ),
                        ),
                        shorthands.class_file_type("ExceptionEntry"),
                    ),
                ),
            ),
            builder.return_(
                builder.module_builder.as_(
                    builder.record(
                        entry(
                            "max_stack",
                            shorthands.ushort_of(shorthands.get(builder.use("__statistics"), shorthands.int_of(0))),
                        ),
                        entry(
                            "max_locals",
                            shorthands.ushort_of(shorthands.get(builder.use("__statistics"), shorthands.int_of(1))),
                        ),
                        entry("code", builder.use("__code")),
                        entry("exception_table", builder.use("__handlers")),
                        entry("attributes", builder.use("__attributes")),
                    ),
                    shorthands.class_file_type("AttributeCode"),
                )
            ),
        ),
        library.record_type("error"),
    )


def class_object(builder, library, shorthands, top):
    method_type = builder.field(builder.use("method_object"), "type")
    signatures_type = builder.map_type(shorthands.string_type, library.record_type("signature"))
    inner_type = builder.record(
        entry("name", shorthands.string_type),
        entry("super_name", shorthands.string_type),
        entry("interfaces", builder.list_type(shorthands.string_type)),
        entry("flags", shorthands.int),
        entry("major", shorthands.int),
        entry("supers", builder.map_type(shorthands.string_type, shorthands.string_type)),
        entry("signatures", signatures_type),
        entry("pool", library.record_type("pool_state")),
        entry("fields", builder.list_type(library.record_type("field_definition"))),
        entry("methods", builder.list_type(method_type)),
        entry("bootstrap_methods", builder.list_type(library.record_type("bootstrap_method_entry"))),
        entry("bootstrap_method_keys", builder.map_type(shorthands.string_type, shorthands.int_box)),
        entry("source", builder.list_type(shorthands.string_type)),
        entry("permitted", builder.list_type(shorthands.string_type)),
    )
    top.append(builder.let("class_object", builder.define_object(builder.use("definer"), QUALIFIER + ".class")))
    top.append(builder.object_implementation(builder.use("class_object"), inner_type))

    def method(name, argument_type, return_type, body_, exception=None):
        return_option = builder.option_type_some(return_type) if return_type is not None else builder.option_type_none()
        exception_type = (
            builder.module_builder.option_none_type()
            if exception is None
            else builder.module_builder.option_some_type(exception)
        )
        top.append(
            builder.method_implementation(
                builder.use("class_object"), name, argument_type, return_option, exception_type, builder.stage(body_)
            )
        )

    method(
        "field",
        library.record_type("member_arguments"),
        None,
        builder.sequence(
            builder.let(
                "arg", builder.module_builder.as_(builder.use("arg"), library.body_record_type("member_arguments"))
            ),
            builder.push(
                shorthands.inner("fields"),
                library.make(
                    "field_definition",
                    entry("name", shorthands.argument("name")),
                    entry("descriptor", shorthands.argument("descriptor")),
                    entry("flags", shorthands.argument("flags")),
                ),
            ),
        ),
    )
    method(
        "method",
        library.record_type("member_arguments"),
        method_type,
        builder.sequence(
            builder.let(
                "arg", builder.module_builder.as_(builder.use("arg"), library.body_record_type("member_arguments"))
            ),
            builder.let(
                "__method",
                builder.call(
                    builder.lower(builder.field(builder.use("method_object"), "new")),
                    builder.record(
                        entry("name", shorthands.argument("name")),
                        entry("descriptor", shorthands.argument("descriptor")),
                        entry("flags", shorthands.argument("flags")),
                        entry("instructions", builder.list_new(builder.lower(library.union_type("instruction")))),
                        entry("label_count", builder.list_new(shorthands.int, shorthands.int_of(0))),
                        entry("handlers", builder.list_new(library.body_record_type("handler"))),
                        entry("throws", builder.list_new(shorthands.string_type)),
                        entry("pool", shorthands.inner("pool")),
                        entry("class_name", shorthands.inner("name")),
                        entry("supers", shorthands.inner("supers")),
                        entry("signatures", shorthands.inner("signatures")),
                        entry("bootstrap_methods", shorthands.inner("bootstrap_methods")),
                        entry("bootstrap_method_keys", shorthands.inner("bootstrap_method_keys")),
                    ),
                ),
            ),
            builder.push(shorthands.inner("methods"), builder.use("__method")),
            builder.return_(builder.use("__method")),
        ),
    )
    # the source file name: a list of at most one (the inner record's fields are set as places)
    method("source", shorthands.string_type, None, builder.push(shorthands.inner("source"), shorthands.argument()))
    method(
        "permitted", shorthands.string_type, None, builder.push(shorthands.inner("permitted"), shorthands.argument())
    )
    # the slots the pool occupies (its count in the class file is one more)
    method(
        "pool_slots",
        builder.tuple(),
        shorthands.int,
        builder.sequence(
            builder.return_(
                shorthands.subtract(
                    shorthands.get(builder.field(shorthands.inner("pool"), "slots"), shorthands.int_of(0)),
                    shorthands.int_of(1),
                )
            )
        ),
    )

    def pool(name, *arguments):
        return library.call("pool_" + name, builder.use("__pool"), *arguments)

    def member(name, descriptor, flags, attributes):
        return builder.module_builder.as_(
            builder.record(
                entry("access_flags", shorthands.ushort_of(flags)),
                entry("name_index", shorthands.ushort_of(pool("utf8", name))),
                entry("descriptor_index", shorthands.ushort_of(pool("utf8", descriptor))),
                entry("attributes", attributes),
            ),
            shorthands.class_file_type("Member"),
        )

    def fail(*parts):
        return builder.module_builder.throw_(
            library.make(
                "error",
                entry(
                    "message",
                    builder.concatenate(
                        builder.string("class "), shorthands.inner("name"), builder.string(": "), *parts
                    ),
                ),
            )
        )

    def limit(value, what, maximum=U16_MAX):
        return builder.if_only(
            shorthands.greater(value, shorthands.int_of(maximum)),
            fail(
                builder.string(what),
                builder.string(" "),
                builder.to_string(value),
                builder.string(" exceeds "),
                builder.string(str(maximum)),
            ),
        )

    def class_index_list(label, names):
        """A list of class pool indices (u16) of the class names `names`."""
        return [
            builder.let(label, builder.list_new(shorthands.ushort)),
            builder.foreach(
                names,
                "__name",
                builder.push(builder.use(label), shorthands.ushort_of(pool("class", builder.use("__name")))),
            ),
        ]

    method(
        "bytes",
        builder.tuple(),
        shorthands.bytes,
        builder.sequence(
            builder.let("__pool", shorthands.inner("pool")),
            *[
                builder.let("__attribute_name_" + str(index), pool("utf8", builder.string(name)))
                for index, name in enumerate(ATTRIBUTE_NAMES)
            ],
            limit(shorthands.length(shorthands.inner("methods")), "the method count"),
            limit(shorthands.length(shorthands.inner("fields")), "the field count"),
            limit(shorthands.length(shorthands.inner("interfaces")), "the interface count"),
            builder.let("__methods", builder.list_new(shorthands.class_file_type("Member"))),
            builder.foreach(
                shorthands.inner("methods"),
                "__method",
                builder.sequence(
                    builder.let("__attributes", builder.list_new(shorthands.class_file_type("Attribute"))),
                    builder.let(
                        "__method_flags", builder.call_method(builder.use("__method"), "flags", builder.tuple())
                    ),
                    builder.let("__method_name", builder.call_method(builder.use("__method"), "name", builder.tuple())),
                    builder.let(
                        "__method_descriptor",
                        builder.call_method(builder.use("__method"), "descriptor", builder.tuple()),
                    ),
                    builder.let(
                        "__parameter_slots",
                        shorthands.add(
                            library.call(
                                "argument_slots",
                                library.call(
                                    "method_signature",
                                    shorthands.inner("signatures"),
                                    builder.use("__method_descriptor"),
                                ),
                            ),
                            builder.if_else(
                                builder.equal(
                                    shorthands.bitwise_and(
                                        builder.use("__method_flags"),
                                        shorthands.int_of(assembler_tables.ACCESS["static"]),
                                    ),
                                    shorthands.int_of(0),
                                ),
                                shorthands.int_of(1),
                                shorthands.int_of(0),
                            ),
                        ),
                    ),
                    builder.if_only(
                        shorthands.greater(builder.use("__parameter_slots"), shorthands.int_of(255)),
                        fail(
                            builder.string("method "),
                            builder.use("__method_name"),
                            builder.string(" takes "),
                            builder.to_string(builder.use("__parameter_slots")),
                            builder.string(" parameter slots, more than 255"),
                        ),
                    ),
                    # an abstract (or native) method has no code
                    builder.if_else(
                        builder.equal(
                            shorthands.bitwise_and(
                                builder.use("__method_flags"),
                                shorthands.int_of(
                                    assembler_tables.ACCESS["abstract"] | assembler_tables.ACCESS["native"]
                                ),
                            ),
                            shorthands.int_of(0),
                        ),
                        builder.sequence(
                            builder.let(
                                "__code", builder.call_method(builder.use("__method"), "code", builder.tuple())
                            ),
                            builder.push(
                                builder.use("__attributes"),
                                _attribute(builder, library, shorthands, "Code", builder.use("__code")),
                            ),
                        ),
                        builder.if_only(
                            shorthands.greater(
                                builder.call_method(builder.use("__method"), "instruction_count", builder.tuple()),
                                shorthands.int_of(0),
                            ),
                            library.panic(
                                builder.string("the abstract or native method "),
                                builder.use("__method_name"),
                                builder.string(" has instructions"),
                            ),
                        ),
                    ),
                    builder.let(
                        "__throws", builder.call_method(builder.use("__method"), "throws_list", builder.tuple())
                    ),
                    builder.if_only(
                        shorthands.greater(shorthands.length(builder.use("__throws")), shorthands.int_of(0)),
                        builder.sequence(
                            *class_index_list("__exception_indexes", builder.use("__throws")),
                            builder.push(
                                builder.use("__attributes"),
                                _attribute(
                                    builder,
                                    library,
                                    shorthands,
                                    "Exceptions",
                                    builder.module_builder.as_(
                                        builder.record(entry("exceptions", builder.use("__exception_indexes"))),
                                        shorthands.class_file_type("Exceptions"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.push(
                        builder.use("__methods"),
                        member(
                            builder.use("__method_name"),
                            builder.use("__method_descriptor"),
                            builder.use("__method_flags"),
                            builder.use("__attributes"),
                        ),
                    ),
                ),
            ),
            builder.let("__fields", builder.list_new(shorthands.class_file_type("Member"))),
            builder.foreach(
                shorthands.inner("fields"),
                "__field",
                builder.push(
                    builder.use("__fields"),
                    member(
                        builder.field(builder.use("__field"), "name"),
                        builder.field(builder.use("__field"), "descriptor"),
                        builder.field(builder.use("__field"), "flags"),
                        builder.list_new(shorthands.class_file_type("Attribute")),
                    ),
                ),
            ),
            builder.let("__class_attributes", builder.list_new(shorthands.class_file_type("Attribute"))),
            builder.if_only(
                shorthands.greater(shorthands.length(shorthands.inner("bootstrap_methods")), shorthands.int_of(0)),
                builder.sequence(
                    builder.let("__bootstrap_methods", builder.list_new(shorthands.class_file_type("BootstrapMethod"))),
                    builder.foreach(
                        shorthands.inner("bootstrap_methods"),
                        "__bootstrap_method",
                        builder.sequence(
                            builder.let("__bootstrap_arguments", builder.list_new(shorthands.ushort)),
                            builder.foreach(
                                builder.field(builder.use("__bootstrap_method"), "arguments"),
                                "__argument",
                                builder.push(
                                    builder.use("__bootstrap_arguments"),
                                    shorthands.ushort_of(builder.use("__argument")),
                                ),
                            ),
                            builder.push(
                                builder.use("__bootstrap_methods"),
                                builder.module_builder.as_(
                                    builder.record(
                                        entry(
                                            "method_reference",
                                            shorthands.ushort_of(
                                                builder.field(builder.use("__bootstrap_method"), "handle")
                                            ),
                                        ),
                                        entry("arguments", builder.use("__bootstrap_arguments")),
                                    ),
                                    shorthands.class_file_type("BootstrapMethod"),
                                ),
                            ),
                        ),
                    ),
                    builder.push(
                        builder.use("__class_attributes"),
                        _attribute(
                            builder,
                            library,
                            shorthands,
                            "BootstrapMethods",
                            builder.module_builder.as_(
                                builder.record(entry("methods", builder.use("__bootstrap_methods"))),
                                shorthands.class_file_type("BootstrapMethods"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                shorthands.inner("source"),
                "__source",
                builder.push(
                    builder.use("__class_attributes"),
                    _attribute(
                        builder,
                        library,
                        shorthands,
                        "SourceFile",
                        builder.module_builder.as_(
                            builder.record(
                                entry("sourcefile_index", shorthands.ushort_of(pool("utf8", builder.use("__source"))))
                            ),
                            shorthands.class_file_type("SourceFile"),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                shorthands.greater(shorthands.length(shorthands.inner("permitted")), shorthands.int_of(0)),
                builder.sequence(
                    *class_index_list("__permitted_indexes", shorthands.inner("permitted")),
                    builder.push(
                        builder.use("__class_attributes"),
                        _attribute(
                            builder,
                            library,
                            shorthands,
                            "PermittedSubclasses",
                            builder.module_builder.as_(
                                builder.record(entry("classes", builder.use("__permitted_indexes"))),
                                shorthands.class_file_type("PermittedSubclasses"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("__this", pool("class", shorthands.inner("name"))),
            builder.let("__super", pool("class", shorthands.inner("super_name"))),
            *class_index_list("__interface_indexes", shorthands.inner("interfaces")),
            limit(
                shorthands.subtract(
                    shorthands.get(builder.field(builder.use("__pool"), "slots"), shorthands.int_of(0)),
                    shorthands.int_of(1),
                ),
                "the constant pool slot count",
                POOL_SLOTS_MAX,
            ),
            builder.return_(
                builder.module_builder.try_catch_finally(
                    builder.call(
                        shorthands.class_file("write_class"),
                        builder.module_builder.as_(
                            builder.record(
                                entry("minor", shorthands.ushort_of(shorthands.int_of(0))),
                                entry("major", shorthands.ushort_of(shorthands.inner("major"))),
                                entry("constant_pool", builder.field(builder.use("__pool"), "entries")),
                                entry("access_flags", shorthands.ushort_of(shorthands.inner("flags"))),
                                entry("this_class", shorthands.ushort_of(builder.use("__this"))),
                                entry("super_class", shorthands.ushort_of(builder.use("__super"))),
                                entry("interfaces", builder.use("__interface_indexes")),
                                entry("fields", builder.use("__fields")),
                                entry("methods", builder.use("__methods")),
                                entry("attributes", builder.use("__class_attributes")),
                            ),
                            shorthands.class_file_type("ClassFile"),
                        ),
                    ),
                    (
                        "__error",
                        shorthands.class_file("error_type"),
                        fail(
                            builder.string("class file codec: "),
                            builder.call(
                                builder.lower(builder.field(builder.use("inarybay_dynamic"), "error", "text")),
                                builder.use("__error"),
                            ),
                        ),
                    ),
                    None,
                )
            ),
        ),
        library.record_type("error"),
    )


def top_functions(builder, library, shorthands, top):
    """`class_new` and the constant constructors."""
    library.define_function(
        top,
        "class_new",
        library.record_type("class_arguments"),
        builder.field(builder.use("class_object"), "type"),
        builder.sequence(
            builder.if_only(
                shorthands.less(shorthands.argument("major"), shorthands.int_of(50)),
                library.panic(
                    builder.string("class version "),
                    builder.to_string(shorthands.argument("major")),
                    builder.string(" is below 50 (unsupported)"),
                ),
            ),
            builder.return_(
                builder.call(
                    builder.lower(builder.field(builder.use("class_object"), "new")),
                    builder.record(
                        entry("name", shorthands.argument("name")),
                        entry("super_name", shorthands.argument("super_name")),
                        entry("interfaces", shorthands.argument("interfaces")),
                        entry("flags", shorthands.argument("flags")),
                        entry("major", shorthands.argument("major")),
                        entry("supers", shorthands.argument("supers")),
                        entry(
                            "signatures", builder.map_new(shorthands.string_type, library.body_record_type("signature"))
                        ),
                        entry("pool", pool_new(builder, library, shorthands)),
                        entry("fields", builder.list_new(library.body_record_type("field_definition"))),
                        entry(
                            "methods",
                            builder.list_new(builder.lower(builder.field(builder.use("method_object"), "type"))),
                        ),
                        entry(
                            "bootstrap_methods", builder.list_new(library.body_record_type("bootstrap_method_entry"))
                        ),
                        entry("bootstrap_method_keys", builder.map_new(shorthands.string_type, shorthands.int_box)),
                        entry("source", builder.list_new(shorthands.string_type)),
                        entry("permitted", builder.list_new(shorthands.string_type)),
                    ),
                )
            ),
        ),
    )
    for kind, fields in CONSTANT_KINDS.items():
        if kind == "handle":
            library.define_function(
                top,
                "constant_handle",
                library.record_type("handle_arguments"),
                library.union_type("constant"),
                builder.sequence(
                    builder.return_(
                        library.union_value(
                            "constant",
                            "handle",
                            library.make(
                                "constant_handle", *[entry(name, shorthands.argument(name)) for name, _ in fields]
                            ),
                        )
                    )
                ),
            )
            continue
        ((field_name, field_type),) = fields
        library.define_function(
            top,
            "constant_" + kind,
            shorthands.field_type(field_type),
            library.union_type("constant"),
            builder.sequence(
                builder.return_(
                    library.union_value(
                        "constant", kind, library.make("constant_" + kind, entry(field_name, builder.use("arg")))
                    )
                )
            ),
        )


def module(builder):
    top = [
        builder.let("class_file", builder.import_local("class_file", class_file.FILE)),
        builder.let("inarybay_dynamic", builder.import_local("inarybay_dynamic", inarybay_dynamic.FILE)),
        builder.let("definer", builder.define()),
        builder.option_type_let(),
    ]
    library = Library(builder, QUALIFIER, "jvm_assembler")
    shorthands = AssemblerShorthands(builder, library)
    records(builder, library, shorthands, top)
    for name in FUNCTIONS:
        library.declare(top, name)
    pool_functions(builder, library, shorthands, top)
    helper_functions(builder, library, shorthands, top)
    effect_function(builder, library, shorthands, top)
    layout_functions(builder, library, shorthands, top)
    analyze_function(builder, library, shorthands, top)
    method_object(builder, library, shorthands, top)
    class_object(builder, library, shorthands, top)
    top_functions(builder, library, shorthands, top)
    top.append(builder.finish(builder.use("definer")))
    constants = [
        "constant_int",
        "constant_long",
        "constant_float",
        "constant_double",
        "constant_string",
        "constant_class",
        "constant_method_type",
        "constant_handle",
    ]
    argument_types = [
        "class_arguments",
        "member_arguments",
        "invokedynamic_arguments",
        "tableswitch_arguments",
        "lookupswitch_arguments",
        "handle_arguments",
        "handler",
    ]
    top.append(
        builder.return_(
            builder.record(
                entry("class_new", builder.use("class_new")),
                *[entry(name, builder.use(name)) for name in constants],
                entry(
                    "opcodes",
                    builder.record(*[entry(name, builder.int_of(opcode)) for name, opcode, _ in opcodes.OPCODES]),
                ),
                entry(
                    "access",
                    builder.record(
                        *[entry(key, builder.int_of(value)) for key, value in assembler_tables.ACCESS.items()]
                    ),
                ),
                entry(
                    "handle_kinds",
                    builder.record(
                        *[entry(key, builder.int_of(value)) for key, value in assembler_tables.HANDLE_KINDS.items()]
                    ),
                ),
                entry(
                    "array_types",
                    builder.record(
                        *[entry(key, builder.int_of(value)) for key, value in assembler_tables.ARRAY_TYPES.items()]
                    ),
                ),
                entry("class_type", builder.field(builder.use("class_object"), "type")),
                entry("method_type", builder.field(builder.use("method_object"), "type")),
                entry("constant_type", library.union_type("constant")),
                entry("error_type", library.record_type("error")),
                *[entry(name + "_type", library.record_type(name)) for name in argument_types],
            )
        )
    )
    return top
