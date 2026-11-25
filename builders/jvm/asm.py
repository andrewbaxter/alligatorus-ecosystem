"""jvm_asm.atz: an assembler over jvm_classfile.atz on the dynamic target: what ASM's ClassWriter does for the
compiler today (docs/java-target.md). A class is built from fields and methods whose instructions name labels,
constants and members; `bytes` interns the constant pool, resolves the labels (widening jumps that leave the 16-bit
range), computes `max_stack`, `max_locals` and the `StackMapTable` frames by a worklist fixpoint over the
instructions' frames, and writes the class file.

`class_new({name, super_name, interfaces, flags, major, supers})` -> a class builder (names are internal names,
`a/b/C`; `major` is 50 or more; `supers` maps a class name to its superclass for every class the caller knows, so
that two object types joining at a control-flow merge get their nearest common superclass):
- `c.field({name, desc, flags})`; `c.method({name, desc, flags})` -> a method builder; `c.source(file)` sets the
  SourceFile attribute; `c.permitted(name)` adds a PermittedSubclasses entry; `c.pool_slots(())` -> the constant
  pool slots interned so far; `c.bytes(())` -> list(ubyte), throwing `error_type` (`{message}`) when the class
  exceeds a class file limit: code length, `max_stack`, `max_locals`, exception table and line number entries (each
  65535), pool slots (65534), interfaces, fields and methods (65535 each), parameter slots (255), a local index
  (65535), an `iinc` delta (16 bits), a line number (65535); the class file codec's own refusal is folded in.
A method builder `m` (an abstract or native method gets no Code attribute and must have no instructions):
- `m.label(())` -> a label (an int); `m.mark(label)` places it at the current position; `m.line(n)` records the
  source line of what follows; `m.throws(name)` adds an Exceptions entry;
- `m.op(opcode)`: an instruction without operands (`ops.<mnemonic>` are the opcodes); `m.local((opcode, index))`:
  `iload`..`astore` (the `wide` form when the index needs it); `m.iinc((index, delta))`; `m.push_int(n)`:
  the shortest of `iconst_*`, `bipush`, `sipush`, `ldc`; `m.push_long(n)`, `m.push_float(bits)`,
  `m.push_double(bits)`, `m.push_string(s)`, `m.push_class(name)` (`ldc`/`ldc_w`/`ldc2_w` of a pool constant);
  `m.ldc(const)` for any `const` (`c_int(n)`, `c_long(n)`, `c_float(bits)`, `c_double(bits)`, `c_string(s)`,
  `c_class(name)`, `c_mtype(desc)`, `c_handle({kind, owner, name, desc, itf})`: `handle_kinds.<kind>`; kind 9 implies
  `itf`);
- `m.field((opcode, owner, name, desc))`: `getstatic`, `putstatic`, `getfield`, `putfield`;
  `m.invoke((opcode, owner, name, desc, itf))`: `invokevirtual`, `invokespecial`, `invokestatic`,
  `invokeinterface` (`itf`: the owner is an interface; `invokeinterface` implies it); `m.indy({name, desc, handle,
  args})`: `invokedynamic` with a bootstrap method handle (`c_handle`) and its arguments (`const`s);
  `m.type_op((opcode, name))`: `new`, `anewarray`, `checkcast`, `instanceof`; `m.newarray(code)`
  (`array_types.<name>`); `m.multianewarray((desc, dims))`;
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
the stats and the pool's next slot live in lists."""

from ..source_builder import entry
from ..model import inarybay_dynamic
from ..model.inarybay_shorthands import Library
from ..target_builder import body, return_method
from . import asm_tables, classfile, opcodes
from .asm_tables import OP, int_switch

FILE = "jvm_asm.atz"
QUALIFIER = "jvm_asm"

VERIFICATION_TYPE_UNITS = ["top", "int", "float", "long", "double", "null", "uninit_this"]
INSTRUCTION_KINDS = {
    "op": [("opcode", "int")],
    "local": [("opcode", "int"), ("index", "int")],
    "iinc": [("index", "int"), ("delta", "int")],
    "push": [("opcode", "int"), ("value", "int")],
    "ldc": [("index", "int"), ("ldc2", "bool"), ("ty", "vt")],
    "field": [("opcode", "int"), ("index", "int"), ("desc", "str")],
    "invoke": [
        ("opcode", "int"),
        ("index", "int"),
        ("owner", "str"),
        ("name", "str"),
        ("desc", "str"),
        ("itf", "bool"),
    ],
    "type_op": [("opcode", "int"), ("index", "int"), ("name", "str")],
    "indy": [("index", "int"), ("desc", "str")],
    "newarray": [("atype", "int")],
    "multi": [("index", "int"), ("name", "str"), ("dims", "int")],
    "jump": [("opcode", "int"), ("target", "int")],
    "tswitch": [("default", "int"), ("low", "int"), ("high", "int"), ("targets", "ints")],
    "lswitch": [("default", "int"), ("matches", "ints"), ("targets", "ints")],
    "mark": [("label", "int")],
    "line": [("line", "int")],
}
CONSTANT_KINDS = {
    "int": [("v", "int")],
    "long": [("v", "long")],
    "float": [("bits", "uint")],
    "double": [("bits", "ulong")],
    "string": [("v", "str")],
    "class": [("name", "str")],
    "mtype": [("desc", "str")],
    "handle": [("kind", "int"), ("owner", "str"), ("name", "str"), ("desc", "str"), ("itf", "bool")],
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
    "p_intern",
    "p_utf8",
    "p_class",
    "p_string",
    "p_method_type",
    "p_int",
    "p_long",
    "p_float",
    "p_double",
    "p_nat",
    "p_field_ref",
    "p_method_reference",
    "p_handle",
    "p_indy",
    "p_const",
]
FUNCTIONS = [
    *POOL_FUNCTIONS,
    "put_u1",
    "put_u2",
    "put_u4",
    "sub_bytes",
    "desc_type",
    "field_type",
    "method_sig",
    "array_elem",
    "class_desc",
    "arg_slots",
    "vt_width",
    "vt_same",
    "join_names",
    "vt_merge",
    "frame_copy",
    "frame_merge",
    "st_pop",
    "st_push",
    "set_local",
    "get_local",
    "pop_args",
    "push_ret",
    "init_object",
    "effect",
    "insn_size",
    "layout",
    "check_labels",
    "emit",
    "analyze",
    "vtype_of",
    "frames_of",
    "class_new",
    "c_int",
    "c_long",
    "c_float",
    "c_double",
    "c_string",
    "c_class",
    "c_mtype",
    "c_handle",
]

_suffix_counter = iter(range(1, 1000000))


def _unique_suffix():
    return str(next(_suffix_counter))


class A:
    """Shorthands over the builder for this module: types, the union values and the imported class file library."""

    def __init__(self, builder, library):
        self.builder = builder
        self.L = library
        self.int = library.int_type()
        self.long = library.long_type()
        self.str = library.string_type()
        self.bool = library.bool_type()
        self.ub = library.ubyte_type()
        self.ushort = builder.module_builder.builtin("types", "ushort")
        self.ui = builder.module_builder.builtin("types", "uint")
        self.ul = builder.module_builder.builtin("types", "ulong")
        self.bytes = library.ubytes_type()
        self.int_list = builder.list_type(self.int)
        # map values are boxed
        self.int_box = builder.module_builder.types_int_box()

    def ty(self, name):
        """A field type by its short name (signatures, module level)."""
        if name == "vt":
            return self.L.union_type("vt")
        if name == "ints":
            return self.int_list
        return {
            "int": self.int,
            "long": self.long,
            "str": self.str,
            "bool": self.bool,
            "uint": self.ui,
            "ulong": self.ul,
        }[name]

    def n(self, value):
        return self.builder.int_of(value)

    def ushort_of(self, value):
        return self.builder.call_method(value, "wrap", self.ushort)

    def ubyte_of(self, value):
        return self.builder.call_method(value, "wrap", self.ub)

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
        library = self.L
        if tag in VERIFICATION_TYPE_UNITS:
            return library.union_value("vt", tag, library.make("vt_unit"))
        return library.union_value(
            "vt", tag, library.make("vt_" + tag, *[entry(key, value) for key, value in fields.items()])
        )

    def instruction(self, kind, **fields):
        """An assembler instruction value."""
        library = self.L
        return library.union_value(
            "ainsn", kind, library.make("ai_" + kind, *[entry(key, value) for key, value in fields.items()])
        )

    def is_variant(self, value, union, tag):
        """Whether the union value `value` is the variant `tag`."""
        builder, library = self.builder, self.L
        return builder.module_builder.match_of(
            value, builder.string("__it" + _unique_suffix()), [(builder.string(tag), library.true())], library.false()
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

    def sub(self, left, right):
        return self.builder.module_builder.operator_sub(left, right)

    def mul(self, left, right):
        return self.builder.module_builder.operator_mul(left, right)

    def lt(self, left, right):
        return self.builder.module_builder.operator_lt(left, right)

    def gt(self, left, right):
        return self.builder.module_builder.operator_gt(left, right)

    def greater_equal(self, left, right):
        return self.builder.module_builder.operator_ge(left, right)

    def le(self, left, right):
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
        return self.L.argument_element(index)

    def argument(self, *path):
        return self.L.argument(*path)

    def inner(self, *path):
        return self.builder.field(self.builder.use("inner"), *path)

    def statistic_max(self, statistics, index, value):
        """`stats[index] = max(stats[index], v)` (stats: [max_stack, max_locals])."""
        return self.builder.if_only(
            self.gt(value, self.get(statistics, self.n(index))), self.set_at(statistics, self.n(index), value)
        )

    def height(self, frame):
        return self.get(self.builder.field(frame, "hd"), self.n(0))

    def depth(self, frame):
        return self.get(self.builder.field(frame, "hd"), self.n(1))

    def set_height(self, frame, value):
        return self.set_at(self.builder.field(frame, "hd"), self.n(0), value)

    def set_depth(self, frame, value):
        return self.set_at(self.builder.field(frame, "hd"), self.n(1), value)

    def padding(self, position):
        """The padding to a 4-byte boundary at `pos`."""
        return self.remainder(self.sub(self.n(4), self.remainder(position, self.n(4))), self.n(4))


# --- records and unions ---


def records(builder, library, shorthands, top):
    library.record(top, "vt_unit")
    library.implement(top, "vt_unit")
    library.record(top, "vt_uninit")
    library.implement(top, "vt_uninit", entry("offset", shorthands.int), entry("name", shorthands.str))
    library.record(top, "vt_object")
    library.implement(top, "vt_object", entry("name", shorthands.str))
    library.union(top, "vt")
    for tag in VERIFICATION_TYPE_UNITS:
        library.variant(top, "vt", tag, "vt_unit")
    library.variant(top, "vt", "uninit", "vt_uninit")
    library.variant(top, "vt", "object", "vt_object")
    for kind, fields in INSTRUCTION_KINDS.items():
        library.record(top, "ai_" + kind)
        library.implement(top, "ai_" + kind, *[entry(name, shorthands.ty(type_name)) for name, type_name in fields])
    library.union(top, "ainsn")
    for kind in INSTRUCTION_KINDS:
        library.variant(top, "ainsn", kind, "ai_" + kind)
    for kind, fields in CONSTANT_KINDS.items():
        library.record(top, "c_" + kind)
        library.implement(top, "c_" + kind, *[entry(name, shorthands.ty(type_name)) for name, type_name in fields])
    library.union(top, "const")
    for kind in CONSTANT_KINDS:
        library.variant(top, "const", kind, "c_" + kind)
    verification_type_list = builder.list_type(library.union_type("vt"))
    library.record(top, "frame")
    library.implement(
        top,
        "frame",
        entry("locals", verification_type_list),
        entry("stack", verification_type_list),
        entry("hd", shorthands.int_list),
    )
    library.record(top, "sig")
    library.implement(
        top, "sig", entry("args", verification_type_list), entry("ret", library.option_type(library.union_type("vt")))
    )
    library.record(top, "parsed")
    library.implement(top, "parsed", entry("t", library.union_type("vt")), entry("next", shorthands.int))
    library.record(top, "handler")
    library.implement(
        top,
        "handler",
        entry("start", shorthands.int),
        entry("end", shorthands.int),
        entry("handler", shorthands.int),
        entry("catch", library.option_type(shorthands.str)),
    )
    library.record(top, "fdef")
    library.implement(
        top, "fdef", entry("name", shorthands.str), entry("desc", shorthands.str), entry("flags", shorthands.int)
    )
    library.record(top, "bsm_entry")
    library.implement(top, "bsm_entry", entry("handle", shorthands.int), entry("args", shorthands.int_list))
    library.record(top, "error")
    library.implement(top, "error", entry("message", shorthands.str))
    library.record(top, "layout")
    library.implement(
        top,
        "layout",
        entry("offsets", shorthands.int_list),
        entry("label_pos", shorthands.int_list),
        entry("label_index", shorthands.int_list),
        entry("wide", builder.list_type(shorthands.bool)),
        entry("size", shorthands.int_list),
    )
    library.record(top, "flow")
    library.implement(
        top,
        "flow",
        entry("frames", builder.list_type(library.record_type("frame"))),
        entry("has", builder.list_type(shorthands.bool)),
        entry("targets", builder.list_type(shorthands.bool)),
    )
    library.record(top, "pstate")
    library.implement(
        top,
        "pstate",
        entry("entries", builder.list_type(builder.field(builder.use("class_file"), "types", "ConstantPoolEntry"))),
        entry("keys", builder.map_type(shorthands.str, shorthands.int_box)),
        entry("slots", shorthands.int_list),
    )
    library.record(top, "class_args")
    library.implement(
        top,
        "class_args",
        entry("name", shorthands.str),
        entry("super_name", shorthands.str),
        entry("interfaces", builder.list_type(shorthands.str)),
        entry("flags", shorthands.int),
        entry("major", shorthands.int),
        entry("supers", builder.map_type(shorthands.str, shorthands.str)),
    )
    library.record(top, "member_args")
    library.implement(
        top, "member_args", entry("name", shorthands.str), entry("desc", shorthands.str), entry("flags", shorthands.int)
    )
    library.record(top, "indy_args")
    library.implement(
        top,
        "indy_args",
        entry("name", shorthands.str),
        entry("desc", shorthands.str),
        entry("handle", library.union_type("const")),
        entry("args", builder.list_type(library.union_type("const"))),
    )
    library.record(top, "tswitch_args")
    library.implement(
        top,
        "tswitch_args",
        entry("default", shorthands.int),
        entry("low", shorthands.int),
        entry("high", shorthands.int),
        entry("targets", shorthands.int_list),
    )
    library.record(top, "lswitch_args")
    library.implement(
        top,
        "lswitch_args",
        entry("default", shorthands.int),
        entry("matches", shorthands.int_list),
        entry("targets", shorthands.int_list),
    )
    library.record(top, "handle_args")
    library.implement(
        top,
        "handle_args",
        entry("kind", shorthands.int),
        entry("owner", shorthands.str),
        entry("name", shorthands.str),
        entry("desc", shorthands.str),
        entry("itf", shorthands.bool),
    )
    library.record(top, "analyze_args")
    library.implement(
        top,
        "analyze_args",
        entry("insns", builder.list_type(library.union_type("ainsn"))),
        entry("lay", library.record_type("layout")),
        entry("handlers", builder.list_type(library.record_type("handler"))),
        entry("desc", shorthands.str),
        entry("is_static", shorthands.bool),
        entry("is_init", shorthands.bool),
        entry("cls_name", shorthands.str),
        entry("stats", shorthands.int_list),
        entry("supers", builder.map_type(shorthands.str, shorthands.str)),
        entry("sigs", builder.map_type(shorthands.str, library.record_type("sig"))),
    )
    library.record(top, "effect_args")
    library.implement(
        top,
        "effect_args",
        entry("f", library.record_type("frame")),
        entry("insn", library.union_type("ainsn")),
        entry("offset", shorthands.int),
        entry("cls_name", shorthands.str),
        entry("stats", shorthands.int_list),
        entry("sigs", builder.map_type(shorthands.str, library.record_type("sig"))),
    )
    library.record(top, "check_args")
    library.implement(
        top,
        "check_args",
        entry("insns", builder.list_type(library.union_type("ainsn"))),
        entry("lay", library.record_type("layout")),
        entry("handlers", builder.list_type(library.record_type("handler"))),
        entry("nlabels", shorthands.int),
    )


# --- the constant pool: functions over `pstate` ---


def pool_functions(builder, library, shorthands, top):
    """`pstate {entries, keys, slots: [next]}` interns constant pool entries by a canonical key; a `Long` or `Double`
    takes two slots. `p_<kind>((st, ...))` -> the entry's index."""
    pool_state_type = library.record_type("pstate")
    pool_state = shorthands.argument_element(0)
    library.define_function(
        top,
        "p_intern",
        builder.tuple(
            pool_state_type, shorthands.str, shorthands.class_file_signature_type("ConstantPoolEntry"), shorthands.int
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
            builder.let("__index", shorthands.get(builder.field(pool_state, "slots"), shorthands.n(0))),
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
                shorthands.n(0),
                shorthands.add(builder.use("__index"), shorthands.argument_element(3)),
            ),
            return_method(builder, builder.use("__index")),
        ),
    )

    def intern(key, pool_entry, width):
        return library.call("p_intern", pool_state, key, pool_entry, shorthands.n(width))

    def call(name, *arguments):
        return library.call(name, pool_state, *arguments)

    library.define_function(
        top,
        "p_utf8",
        builder.tuple(pool_state_type, shorthands.str),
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
        ("p_class", "Class", "C:"),
        ("p_string", "String", "S:"),
        ("p_method_type", "MethodType", "T:"),
    ]:
        library.define_function(
            top,
            name,
            builder.tuple(pool_state_type, shorthands.str),
            shorthands.int,
            builder.sequence(
                builder.return_(
                    intern(
                        builder.concatenate(builder.string(prefix), shorthands.argument_element(1)),
                        shorthands.construct(
                            "ConstantPoolEntry",
                            tag,
                            shorthands.ushort_of(call("p_utf8", shorthands.argument_element(1))),
                        ),
                        1,
                    )
                )
            ),
        )
    for name, tag, prefix, value_type, width in [
        ("p_int", "Integer", "I:", shorthands.int, 1),
        ("p_long", "Long", "J:", shorthands.long, 2),
        ("p_float", "Float", "F:", shorthands.ui, 1),
        ("p_double", "Double", "D:", shorthands.ul, 2),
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
        "p_nat",
        builder.tuple(pool_state_type, shorthands.str, shorthands.str),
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
                                    "name_index", shorthands.ushort_of(call("p_utf8", shorthands.argument_element(1)))
                                ),
                                entry(
                                    "descriptor_index",
                                    shorthands.ushort_of(call("p_utf8", shorthands.argument_element(2))),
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
                    entry("class_index", shorthands.ushort_of(call("p_class", shorthands.argument_element(1)))),
                    entry(
                        "name_and_type_index",
                        shorthands.ushort_of(
                            call("p_nat", shorthands.argument_element(2), shorthands.argument_element(3))
                        ),
                    ),
                ),
                shorthands.class_file_type("MemberReference"),
            ),
        )

    library.define_function(
        top,
        "p_field_ref",
        builder.tuple(pool_state_type, shorthands.str, shorthands.str, shorthands.str),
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
        "p_method_reference",
        builder.tuple(pool_state_type, shorthands.str, shorthands.str, shorthands.str, shorthands.bool),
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
        "p_handle",
        builder.tuple(pool_state_type, library.record_type("handle_args")),
        shorthands.int,
        builder.sequence(
            builder.let(
                "__itf",
                builder.if_else(
                    builder.equal(handle_field("kind"), shorthands.n(asm_tables.HANDLE_KINDS["invoke_interface"])),
                    library.true(),
                    handle_field("itf"),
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
                        handle_field("desc"),
                        builder.if_else(
                            builder.use("__itf"), builder.string_constant(":i"), builder.string_constant("")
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
                                            shorthands.le(handle_field("kind"), shorthands.n(4)),
                                            call(
                                                "p_field_ref",
                                                handle_field("owner"),
                                                handle_field("name"),
                                                handle_field("desc"),
                                            ),
                                            call(
                                                "p_method_reference",
                                                handle_field("owner"),
                                                handle_field("name"),
                                                handle_field("desc"),
                                                builder.use("__itf"),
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
        "p_indy",
        builder.tuple(pool_state_type, shorthands.int, shorthands.str, shorthands.str),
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
                                        call("p_nat", shorthands.argument_element(2), shorthands.argument_element(3))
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
        return builder.field(builder.use("__c"), field)

    library.define_function(
        top,
        "p_const",
        builder.tuple(pool_state_type, library.union_type("const")),
        shorthands.int,
        builder.sequence(
            builder.return_(
                shorthands.match(
                    shorthands.argument_element(1),
                    "__c",
                    [
                        ("int", call("p_int", constant_field("v"))),
                        ("long", call("p_long", constant_field("v"))),
                        ("float", call("p_float", constant_field("bits"))),
                        ("double", call("p_double", constant_field("bits"))),
                        ("string", call("p_string", constant_field("v"))),
                        ("class", call("p_class", constant_field("name"))),
                        ("mtype", call("p_method_type", constant_field("desc"))),
                        (
                            "handle",
                            call(
                                "p_handle",
                                library.make(
                                    "handle_args",
                                    entry("kind", constant_field("kind")),
                                    entry("owner", constant_field("owner")),
                                    entry("name", constant_field("name")),
                                    entry("desc", constant_field("desc")),
                                    entry("itf", constant_field("itf")),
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
        "pstate",
        entry("entries", builder.list_new(shorthands.class_file_type("ConstantPoolEntry"))),
        entry("keys", builder.map_new(shorthands.str, shorthands.int_box)),
        entry("slots", builder.list_new(shorthands.int, shorthands.n(1))),
    )


# --- helper functions: bytes, descriptors, verification types, frames ---


def helper_functions(builder, library, shorthands, top):
    verification_type_type = library.union_type("vt")

    def byte_of(value):
        return shorthands.ubyte_of(shorthands.bitwise_and(value, shorthands.n(0xFF)))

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
                byte_of(shorthands.unsigned_shift_right(shorthands.argument_element(1), shorthands.n(8))),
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
                    byte_of(shorthands.unsigned_shift_right(shorthands.argument_element(1), shorthands.n(shift))),
                )
                for shift in [24, 16, 8]
            ],
            builder.push(shorthands.argument_element(0), byte_of(shorthands.argument_element(1))),
        ),
    )
    # bytes [i, j) of a byte list
    library.define_function(
        top,
        "sub_bytes",
        builder.tuple(shorthands.bytes, shorthands.int, shorthands.int),
        shorthands.bytes,
        builder.sequence(
            builder.let("__out", builder.list_new(shorthands.ub)),
            builder.let("__k", shorthands.argument_element(1)),
            library.while_(
                "__sb",
                shorthands.lt(builder.use("__k"), shorthands.argument_element(2)),
                builder.push(builder.use("__out"), shorthands.get(shorthands.argument_element(0), builder.use("__k"))),
                builder.increment(builder.use("__k")),
            ),
            builder.return_(builder.use("__out")),
        ),
    )

    def byte_at(bytes_, index):
        return builder.call_method(shorthands.get(bytes_, index), "wrap", shorthands.int)

    def semicolon(bytes_, start):
        """The index of the `;` at or after `i`."""
        suffix = _unique_suffix()
        return library.block(
            "__sc" + suffix,
            builder.let("__j" + suffix, start),
            library.while_(
                "__scl" + suffix,
                builder.not_(builder.equal(byte_at(bytes_, builder.use("__j" + suffix)), shorthands.n(59))),
                builder.increment(builder.use("__j" + suffix)),
            ),
            builder.use("__j" + suffix),
        )

    def parsed(type_, next_index):
        return library.make("parsed", entry("t", type_), entry("next", next_index))

    def name_of(bytes_, start, end):
        return builder.call(shorthands.class_file("mutf8_decode"), library.call("sub_bytes", bytes_, start, end))

    # one field type of a descriptor's bytes at `i`: its verification type and the index after it
    library.define_function(
        top,
        "desc_type",
        builder.tuple(shorthands.bytes, shorthands.int),
        library.record_type("parsed"),
        body(
            builder,
            builder.let("__b", shorthands.argument_element(0)),
            builder.let("__i", shorthands.argument_element(1)),
            builder.let("__c", byte_at(builder.use("__b"), builder.use("__i"))),
            builder.let("__one", shorthands.add(builder.use("__i"), shorthands.n(1))),
            builder.if_only(
                builder.equal(builder.use("__c"), shorthands.n(74)),
                return_method(builder, parsed(shorthands.verification_type("long"), builder.use("__one"))),
            ),
            builder.if_only(
                builder.equal(builder.use("__c"), shorthands.n(68)),
                return_method(builder, parsed(shorthands.verification_type("double"), builder.use("__one"))),
            ),
            builder.if_only(
                builder.equal(builder.use("__c"), shorthands.n(70)),
                return_method(builder, parsed(shorthands.verification_type("float"), builder.use("__one"))),
            ),
            builder.if_only(
                builder.equal(builder.use("__c"), shorthands.n(76)),
                builder.sequence(
                    builder.let("__end", semicolon(builder.use("__b"), builder.use("__one"))),
                    return_method(
                        builder,
                        parsed(
                            shorthands.verification_type(
                                "object", name=name_of(builder.use("__b"), builder.use("__one"), builder.use("__end"))
                            ),
                            shorthands.add(builder.use("__end"), shorthands.n(1)),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("__c"), shorthands.n(91)),
                builder.sequence(
                    # an array: its whole descriptor is the type's name
                    builder.let("__j", builder.use("__i")),
                    library.while_(
                        "__dims",
                        builder.equal(byte_at(builder.use("__b"), builder.use("__j")), shorthands.n(91)),
                        builder.increment(builder.use("__j")),
                    ),
                    builder.let(
                        "__end",
                        builder.if_else(
                            builder.equal(byte_at(builder.use("__b"), builder.use("__j")), shorthands.n(76)),
                            shorthands.add(semicolon(builder.use("__b"), builder.use("__j")), shorthands.n(1)),
                            shorthands.add(builder.use("__j"), shorthands.n(1)),
                        ),
                    ),
                    return_method(
                        builder,
                        parsed(
                            shorthands.verification_type(
                                "object", name=name_of(builder.use("__b"), builder.use("__i"), builder.use("__end"))
                            ),
                            builder.use("__end"),
                        ),
                    ),
                ),
            ),
            # B C I S Z
            return_method(builder, parsed(shorthands.verification_type("int"), builder.use("__one"))),
        ),
    )
    library.define_function(
        top,
        "field_type",
        shorthands.str,
        verification_type_type,
        builder.sequence(
            builder.return_(
                builder.field(
                    library.call(
                        "desc_type",
                        builder.call(shorthands.class_file("mutf8_encode"), builder.use("arg")),
                        shorthands.n(0),
                    ),
                    "t",
                )
            )
        ),
    )
    # a method descriptor's signature, parsed once per descriptor (`sigs` the cache shared by a class's methods)
    signatures_type = builder.map_type(shorthands.str, library.record_type("sig"))
    library.define_function(
        top,
        "method_sig",
        builder.tuple(signatures_type, shorthands.str),
        library.record_type("sig"),
        body(
            builder,
            builder.if_only(
                builder.call_method(shorthands.argument_element(0), "has", shorthands.argument_element(1)),
                return_method(
                    builder, builder.call_method(shorthands.argument_element(0), "get", shorthands.argument_element(1))
                ),
            ),
            builder.let("__b", builder.call(shorthands.class_file("mutf8_encode"), shorthands.argument_element(1))),
            builder.let("__args", builder.list_new(builder.lower(verification_type_type))),
            builder.let("__i", shorthands.n(1)),
            library.while_(
                "__ms",
                builder.not_(builder.equal(byte_at(builder.use("__b"), builder.use("__i")), shorthands.n(41))),
                builder.let("__p", library.call("desc_type", builder.use("__b"), builder.use("__i"))),
                builder.push(builder.use("__args"), builder.field(builder.use("__p"), "t")),
                shorthands.set(builder.use("__i"), builder.field(builder.use("__p"), "next")),
            ),
            builder.let(
                "__sig",
                library.make(
                    "sig",
                    entry("args", builder.use("__args")),
                    entry(
                        "ret",
                        builder.if_else(
                            builder.equal(
                                byte_at(builder.use("__b"), shorthands.add(builder.use("__i"), shorthands.n(1))),
                                shorthands.n(86),
                            ),
                            library.none(builder.lower(verification_type_type)),
                            library.some(
                                builder.lower(verification_type_type),
                                builder.field(
                                    library.call(
                                        "desc_type",
                                        builder.use("__b"),
                                        shorthands.add(builder.use("__i"), shorthands.n(1)),
                                    ),
                                    "t",
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.call_method(
                shorthands.argument_element(0),
                "put",
                builder.tuple(shorthands.argument_element(1), builder.use("__sig")),
            ),
            return_method(builder, builder.use("__sig")),
        ),
    )
    # the element type of an array type (a null array yields null)
    library.define_function(
        top,
        "array_elem",
        verification_type_type,
        verification_type_type,
        builder.sequence(
            builder.return_(
                shorthands.match(
                    builder.use("arg"),
                    "__ae",
                    [
                        ("null", shorthands.verification_type("null")),
                        (
                            "object",
                            library.block(
                                "__aeb",
                                builder.let(
                                    "__b",
                                    builder.call(
                                        shorthands.class_file("mutf8_encode"),
                                        builder.field(builder.use("__ae"), "name"),
                                    ),
                                ),
                                builder.if_only(
                                    builder.not_(
                                        builder.equal(byte_at(builder.use("__b"), shorthands.n(0)), shorthands.n(91))
                                    ),
                                    library.panic(
                                        builder.string("an array element is loaded from "),
                                        builder.field(builder.use("__ae"), "name"),
                                    ),
                                ),
                                builder.field(library.call("desc_type", builder.use("__b"), shorthands.n(1)), "t"),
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
        "class_desc",
        shorthands.str,
        shorthands.str,
        builder.sequence(
            builder.return_(
                builder.if_else(
                    builder.equal(
                        byte_at(
                            builder.call(shorthands.class_file("mutf8_encode"), builder.use("arg")), shorthands.n(0)
                        ),
                        shorthands.n(91),
                    ),
                    builder.use("arg"),
                    builder.concatenate(builder.string("L"), builder.use("arg"), builder.string(";")),
                )
            )
        ),
    )
    library.define_function(
        top,
        "vt_width",
        verification_type_type,
        shorthands.int,
        builder.sequence(
            builder.return_(
                shorthands.match(
                    builder.use("arg"), "__w", [("long", shorthands.n(2)), ("double", shorthands.n(2))], shorthands.n(1)
                )
            )
        ),
    )
    library.define_function(
        top,
        "arg_slots",
        library.record_type("sig"),
        shorthands.int,
        builder.sequence(
            builder.let("__n", shorthands.n(0)),
            builder.foreach(
                shorthands.argument("args"),
                "__t",
                shorthands.set(
                    builder.use("__n"), shorthands.add(builder.use("__n"), library.call("vt_width", builder.use("__t")))
                ),
            ),
            builder.return_(builder.use("__n")),
        ),
    )
    # equality of verification types
    library.define_function(
        top,
        "vt_same",
        builder.tuple(verification_type_type, verification_type_type),
        shorthands.bool,
        builder.sequence(
            builder.return_(
                shorthands.match(
                    shorthands.argument_element(0),
                    "__x",
                    [
                        (tag, shorthands.is_variant(shorthands.argument_element(1), "vt", tag))
                        for tag in VERIFICATION_TYPE_UNITS
                    ]
                    + [
                        (
                            "uninit",
                            shorthands.match(
                                shorthands.argument_element(1),
                                "__y",
                                [
                                    (
                                        "uninit",
                                        builder.equal(
                                            builder.field(builder.use("__x"), "offset"),
                                            builder.field(builder.use("__y"), "offset"),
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
                                "__y",
                                [
                                    (
                                        "object",
                                        builder.equal(
                                            builder.field(builder.use("__x"), "name"),
                                            builder.field(builder.use("__y"), "name"),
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
    supers_type = builder.map_type(shorthands.str, shorthands.str)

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
            builder.field(library.call("desc_type", bytes_, shorthands.n(1)), "t"),
            key,
            [("object", library.some(shorthands.str, builder.field(builder.use(key), "name")))],
            library.none(shorthands.str),
        )

    # the nearest common superclass of two class names (arrays join by element)
    library.define_function(
        top,
        "join_names",
        builder.tuple(shorthands.str, shorthands.str, supers_type),
        shorthands.str,
        body(
            builder,
            builder.if_only(
                builder.equal(shorthands.argument_element(0), shorthands.argument_element(1)),
                return_method(builder, shorthands.argument_element(0)),
            ),
            builder.let("__bx", builder.call(shorthands.class_file("mutf8_encode"), shorthands.argument_element(0))),
            builder.let("__by", builder.call(shorthands.class_file("mutf8_encode"), shorthands.argument_element(1))),
            builder.let("__ax", builder.equal(byte_at(builder.use("__bx"), shorthands.n(0)), shorthands.n(91))),
            builder.let("__ay", builder.equal(byte_at(builder.use("__by"), shorthands.n(0)), shorthands.n(91))),
            builder.if_only(
                builder.if_else(builder.use("__ax"), builder.use("__ay"), library.false()),
                builder.sequence(
                    builder.let("__ex", element_name(builder.use("__bx"), "__enx")),
                    builder.let("__ey", element_name(builder.use("__by"), "__eny")),
                    builder.match_of(
                        builder.use("__ex"),
                        "__nx",
                        None,
                        entry(
                            "some",
                            builder.match_of(
                                builder.use("__ey"),
                                "__ny",
                                None,
                                entry(
                                    "some",
                                    return_method(
                                        builder,
                                        builder.concatenate(
                                            builder.string("["),
                                            library.call(
                                                "class_desc",
                                                library.call(
                                                    "join_names",
                                                    builder.use("__nx"),
                                                    builder.use("__ny"),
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
                builder.if_else(builder.use("__ax"), library.true(), builder.use("__ay")),
                return_method(builder, builder.string_constant(OBJECT)),
            ),
            # the chain of x up to java/lang/Object, then the first of y's chain in it
            builder.let("__chain", builder.list_new(shorthands.str, shorthands.argument_element(0))),
            builder.let("__c", shorthands.argument_element(0)),
            library.while_(
                "__jc",
                builder.not_(builder.equal(builder.use("__c"), builder.string_constant(OBJECT))),
                shorthands.set(builder.use("__c"), super_of(builder.use("__c"))),
                builder.push(builder.use("__chain"), builder.use("__c")),
            ),
            builder.let("__d", shorthands.argument_element(1)),
            library.while_(
                "__jd",
                library.true(),
                builder.foreach(
                    builder.use("__chain"),
                    "__cn",
                    builder.if_only(
                        builder.equal(builder.use("__cn"), builder.use("__d")),
                        return_method(builder, builder.use("__d")),
                    ),
                ),
                shorthands.set(builder.use("__d"), super_of(builder.use("__d"))),
            ),
            return_method(builder, builder.string_constant(OBJECT)),
        ),
    )
    # the join of two verification types
    library.define_function(
        top,
        "vt_merge",
        builder.tuple(verification_type_type, verification_type_type, supers_type),
        verification_type_type,
        body(
            builder,
            builder.if_only(
                library.call("vt_same", shorthands.argument_element(0), shorthands.argument_element(1)),
                return_method(builder, shorthands.argument_element(0)),
            ),
            return_method(
                builder,
                shorthands.match(
                    shorthands.argument_element(0),
                    "__x",
                    [
                        (
                            "object",
                            shorthands.match(
                                shorthands.argument_element(1),
                                "__y",
                                [
                                    (
                                        "object",
                                        shorthands.verification_type(
                                            "object",
                                            name=library.call(
                                                "join_names",
                                                builder.field(builder.use("__x"), "name"),
                                                builder.field(builder.use("__y"), "name"),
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
                                "__y",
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
            builder.let("__l", builder.list_new(builder.lower(verification_type_type))),
            builder.foreach(shorthands.argument("locals"), "__t", builder.push(builder.use("__l"), builder.use("__t"))),
            builder.let("__s", builder.list_new(builder.lower(verification_type_type))),
            library.for_range(
                "__fc",
                "__k",
                shorthands.height(builder.use("arg")),
                builder.push(builder.use("__s"), shorthands.get(shorthands.argument("stack"), builder.use("__k"))),
            ),
            builder.return_(
                library.make(
                    "frame",
                    entry("locals", builder.use("__l")),
                    entry("stack", builder.use("__s")),
                    entry(
                        "hd",
                        builder.list_new(
                            shorthands.int, shorthands.height(builder.use("arg")), shorthands.depth(builder.use("arg"))
                        ),
                    ),
                )
            ),
        ),
    )
    # merges `src` into `dst` (both frames); whether `dst` changed
    library.define_function(
        top,
        "frame_merge",
        builder.tuple(frame_type, frame_type, supers_type),
        shorthands.bool,
        builder.sequence(
            builder.let("__dst", shorthands.argument_element(0)),
            builder.let("__src", shorthands.argument_element(1)),
            builder.let("__changed", builder.list_new(shorthands.int, shorthands.n(0))),
            builder.let("__dl", builder.field(builder.use("__dst"), "locals")),
            builder.let("__sl", builder.field(builder.use("__src"), "locals")),
            library.for_range(
                "__fm",
                "__k",
                shorthands.length(builder.use("__dl")),
                builder.let(
                    "__m",
                    builder.if_else(
                        shorthands.lt(builder.use("__k"), shorthands.length(builder.use("__sl"))),
                        library.call(
                            "vt_merge",
                            shorthands.get(builder.use("__dl"), builder.use("__k")),
                            shorthands.get(builder.use("__sl"), builder.use("__k")),
                            shorthands.argument_element(2),
                        ),
                        shorthands.verification_type("top"),
                    ),
                ),
                builder.if_only(
                    builder.not_(
                        library.call(
                            "vt_same", builder.use("__m"), shorthands.get(builder.use("__dl"), builder.use("__k"))
                        )
                    ),
                    builder.sequence(
                        shorthands.set_at(builder.use("__dl"), builder.use("__k"), builder.use("__m")),
                        shorthands.set_at(builder.use("__changed"), shorthands.n(0), shorthands.n(1)),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(shorthands.height(builder.use("__dst")), shorthands.height(builder.use("__src")))
                ),
                library.panic(builder.string("stack heights differ where paths join")),
            ),
            library.for_range(
                "__fs",
                "__k",
                shorthands.height(builder.use("__dst")),
                builder.let(
                    "__m",
                    library.call(
                        "vt_merge",
                        shorthands.get(builder.field(builder.use("__dst"), "stack"), builder.use("__k")),
                        shorthands.get(builder.field(builder.use("__src"), "stack"), builder.use("__k")),
                        shorthands.argument_element(2),
                    ),
                ),
                builder.if_only(
                    builder.not_(
                        library.call(
                            "vt_same",
                            builder.use("__m"),
                            shorthands.get(builder.field(builder.use("__dst"), "stack"), builder.use("__k")),
                        )
                    ),
                    builder.sequence(
                        shorthands.set_at(
                            builder.field(builder.use("__dst"), "stack"), builder.use("__k"), builder.use("__m")
                        ),
                        shorthands.set_at(builder.use("__changed"), shorthands.n(0), shorthands.n(1)),
                    ),
                ),
            ),
            builder.return_(builder.equal(shorthands.get(builder.use("__changed"), shorthands.n(0)), shorthands.n(1))),
        ),
    )
    library.define_function(
        top,
        "st_pop",
        frame_type,
        verification_type_type,
        builder.sequence(
            builder.let("__f", builder.use("arg")),
            builder.if_only(
                builder.equal(shorthands.height(builder.use("__f")), shorthands.n(0)),
                library.panic(builder.string("the operand stack is empty")),
            ),
            shorthands.set_height(
                builder.use("__f"), shorthands.sub(shorthands.height(builder.use("__f")), shorthands.n(1))
            ),
            builder.let(
                "__v", shorthands.get(builder.field(builder.use("__f"), "stack"), shorthands.height(builder.use("__f")))
            ),
            shorthands.set_depth(
                builder.use("__f"),
                shorthands.sub(shorthands.depth(builder.use("__f")), library.call("vt_width", builder.use("__v"))),
            ),
            builder.return_(builder.use("__v")),
        ),
    )
    library.define_function(
        top,
        "st_push",
        builder.tuple(frame_type, verification_type_type, shorthands.int_list),
        None,
        builder.sequence(
            builder.let("__f", shorthands.argument_element(0)),
            builder.if_else(
                shorthands.lt(
                    shorthands.height(builder.use("__f")), shorthands.length(builder.field(builder.use("__f"), "stack"))
                ),
                shorthands.set_at(
                    builder.field(builder.use("__f"), "stack"),
                    shorthands.height(builder.use("__f")),
                    shorthands.argument_element(1),
                ),
                builder.push(builder.field(builder.use("__f"), "stack"), shorthands.argument_element(1)),
            ),
            shorthands.set_height(
                builder.use("__f"), shorthands.add(shorthands.height(builder.use("__f")), shorthands.n(1))
            ),
            shorthands.set_depth(
                builder.use("__f"),
                shorthands.add(
                    shorthands.depth(builder.use("__f")), library.call("vt_width", shorthands.argument_element(1))
                ),
            ),
            shorthands.statistic_max(shorthands.argument_element(2), 0, shorthands.depth(builder.use("__f"))),
        ),
    )

    def is_wide(value):
        return shorthands.match(
            value, "__iw" + _unique_suffix(), [("long", library.true()), ("double", library.true())], library.false()
        )

    library.define_function(
        top,
        "set_local",
        builder.tuple(frame_type, shorthands.int, verification_type_type, shorthands.int_list),
        None,
        builder.sequence(
            builder.let("__l", builder.field(shorthands.argument_element(0), "locals")),
            builder.let("__i", shorthands.argument_element(1)),
            builder.let("__v", shorthands.argument_element(2)),
            builder.let(
                "__need",
                builder.if_else(
                    is_wide(builder.use("__v")),
                    shorthands.add(builder.use("__i"), shorthands.n(2)),
                    shorthands.add(builder.use("__i"), shorthands.n(1)),
                ),
            ),
            library.while_(
                "__sl",
                shorthands.lt(shorthands.length(builder.use("__l")), builder.use("__need")),
                builder.push(builder.use("__l"), shorthands.verification_type("top")),
            ),
            # a wide value's second slot is the `top` after it: overwriting either slot of a wide value loses the
            # value, and a wide value written over a wide value's first slot loses that one's second slot too
            builder.if_only(
                builder.if_else(
                    shorthands.gt(builder.use("__i"), shorthands.n(0)),
                    is_wide(shorthands.get(builder.use("__l"), shorthands.sub(builder.use("__i"), shorthands.n(1)))),
                    library.false(),
                ),
                shorthands.set_at(
                    builder.use("__l"),
                    shorthands.sub(builder.use("__i"), shorthands.n(1)),
                    shorthands.verification_type("top"),
                ),
            ),
            builder.if_only(
                is_wide(shorthands.get(builder.use("__l"), builder.use("__i"))),
                shorthands.set_at(
                    builder.use("__l"),
                    shorthands.add(builder.use("__i"), shorthands.n(1)),
                    shorthands.verification_type("top"),
                ),
            ),
            builder.if_only(
                builder.if_else(
                    is_wide(builder.use("__v")),
                    builder.if_else(
                        shorthands.lt(
                            shorthands.add(builder.use("__i"), shorthands.n(2)), shorthands.length(builder.use("__l"))
                        ),
                        is_wide(
                            shorthands.get(builder.use("__l"), shorthands.add(builder.use("__i"), shorthands.n(1)))
                        ),
                        library.false(),
                    ),
                    library.false(),
                ),
                shorthands.set_at(
                    builder.use("__l"),
                    shorthands.add(builder.use("__i"), shorthands.n(2)),
                    shorthands.verification_type("top"),
                ),
            ),
            shorthands.set_at(builder.use("__l"), builder.use("__i"), builder.use("__v")),
            builder.if_only(
                is_wide(builder.use("__v")),
                shorthands.set_at(
                    builder.use("__l"),
                    shorthands.add(builder.use("__i"), shorthands.n(1)),
                    shorthands.verification_type("top"),
                ),
            ),
            shorthands.statistic_max(shorthands.argument_element(3), 1, shorthands.length(builder.use("__l"))),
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
        "pop_args",
        builder.tuple(frame_type, library.record_type("sig")),
        None,
        builder.foreach(
            builder.field(shorthands.argument_element(1), "args"),
            "__t",
            builder.sequence(builder.let("__x", library.call("st_pop", shorthands.argument_element(0)))),
        ),
    )
    library.define_function(
        top,
        "push_ret",
        builder.tuple(frame_type, library.record_type("sig"), shorthands.int_list),
        None,
        builder.match_of(
            builder.field(shorthands.argument_element(1), "ret"),
            "__r",
            None,
            entry(
                "some",
                library.call(
                    "st_push", shorthands.argument_element(0), builder.use("__r"), shorthands.argument_element(2)
                ),
            ),
            entry("none", builder.sequence()),
        ),
    )
    # every occurrence of the type `from` becomes `to` (an object initialized)
    library.define_function(
        top,
        "init_object",
        builder.tuple(frame_type, verification_type_type, verification_type_type),
        None,
        builder.sequence(
            builder.let("__f", shorthands.argument_element(0)),
            library.for_range(
                "__il",
                "__k",
                shorthands.length(builder.field(builder.use("__f"), "locals")),
                builder.if_only(
                    library.call(
                        "vt_same",
                        shorthands.get(builder.field(builder.use("__f"), "locals"), builder.use("__k")),
                        shorthands.argument_element(1),
                    ),
                    shorthands.set_at(
                        builder.field(builder.use("__f"), "locals"), builder.use("__k"), shorthands.argument_element(2)
                    ),
                ),
            ),
            library.for_range(
                "__is",
                "__k",
                shorthands.height(builder.use("__f")),
                builder.if_only(
                    library.call(
                        "vt_same",
                        shorthands.get(builder.field(builder.use("__f"), "stack"), builder.use("__k")),
                        shorthands.argument_element(1),
                    ),
                    shorthands.set_at(
                        builder.field(builder.use("__f"), "stack"), builder.use("__k"), shorthands.argument_element(2)
                    ),
                ),
            ),
        ),
    )


# --- the effect of one instruction on a frame ---


def effect_function(builder, library, shorthands, top):
    frame = builder.use("__f")
    statistics = shorthands.argument("stats")

    def pop():
        return library.call("st_pop", frame)

    def push(value):
        return library.call("st_push", frame, value, statistics)

    def drop():
        return builder.let("__d" + _unique_suffix(), pop())

    def pops(count):
        return builder.sequence(*[drop() for _ in range(count)])

    def dup_code(name):
        """The dup forms over operand categories (a wide type is category 2)."""

        def value_use(number):
            return builder.use("__v" + str(number))

        def is_category_2(number):
            return builder.equal(library.call("vt_width", value_use(number)), shorthands.n(2))

        def pushes(*numbers):
            return builder.sequence(*[push(value_use(number)) for number in numbers])

        if name == "dup":
            return builder.sequence(builder.let("__v1", pop()), pushes(1, 1))
        if name == "dup_x1":
            return builder.sequence(builder.let("__v1", pop()), builder.let("__v2", pop()), pushes(1, 2, 1))
        if name == "dup_x2":
            return builder.sequence(
                builder.let("__v1", pop()),
                builder.let("__v2", pop()),
                builder.if_else(
                    is_category_2(2), pushes(1, 2, 1), builder.sequence(builder.let("__v3", pop()), pushes(1, 3, 2, 1))
                ),
            )
        if name == "dup2":
            return builder.sequence(
                builder.let("__v1", pop()),
                builder.if_else(
                    is_category_2(1), pushes(1, 1), builder.sequence(builder.let("__v2", pop()), pushes(2, 1, 2, 1))
                ),
            )
        if name == "dup2_x1":
            return builder.sequence(
                builder.let("__v1", pop()),
                builder.let("__v2", pop()),
                builder.if_else(
                    is_category_2(1),
                    pushes(1, 2, 1),
                    builder.sequence(builder.let("__v3", pop()), pushes(2, 1, 3, 2, 1)),
                ),
            )
        if name == "dup2_x2":
            return builder.sequence(
                builder.let("__v1", pop()),
                builder.let("__v2", pop()),
                builder.if_else(
                    is_category_2(1),
                    builder.if_else(
                        is_category_2(2),
                        pushes(1, 2, 1),
                        builder.sequence(builder.let("__v3", pop()), pushes(1, 3, 2, 1)),
                    ),
                    builder.sequence(
                        builder.let("__v3", pop()),
                        builder.if_else(
                            is_category_2(3),
                            pushes(2, 1, 3, 2, 1),
                            builder.sequence(builder.let("__v4", pop()), pushes(2, 1, 4, 3, 2, 1)),
                        ),
                    ),
                ),
            )
        if name == "swap":
            return builder.sequence(builder.let("__v1", pop()), builder.let("__v2", pop()), pushes(1, 2))
        raise AssertionError(name)

    def no_operand(effect):
        kind = effect[0]
        if kind == "nop":
            return builder.sequence()
        if kind == "push":
            return push(shorthands.verification_type(effect[1]))
        if kind == "load_n":
            if effect[1] is None:
                return push(library.call("get_local", frame, shorthands.n(effect[2])))
            return push(shorthands.verification_type(effect[1]))
        if kind == "store_n":
            return library.call("set_local", frame, shorthands.n(effect[1]), pop(), statistics)
        if kind == "aload":
            if effect[1] is None:
                return builder.sequence(
                    drop(), builder.let("__array", pop()), push(library.call("array_elem", builder.use("__array")))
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
                builder.let("__p1", pop()),
                builder.if_only(
                    builder.equal(library.call("vt_width", builder.use("__p1")), shorthands.n(1)),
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

    opcode_cases = {opcode: no_operand(effect) for opcode, effect in asm_tables.no_operand_effects().items()}

    def payload_field(*path):
        return builder.field(builder.use("__x"), *path)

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
        OP["getstatic"]: push(library.call("field_type", payload_field("desc"))),
        OP["putstatic"]: pops(1),
        OP["getfield"]: builder.sequence(pops(1), push(library.call("field_type", payload_field("desc")))),
        OP["putfield"]: pops(2),
    }
    type_cases = {
        OP["new"]: push(
            shorthands.verification_type("uninit", offset=shorthands.argument("offset"), name=payload_field("name"))
        ),
        OP["anewarray"]: builder.sequence(
            pops(1),
            push(
                shorthands.verification_type(
                    "object",
                    name=builder.concatenate(builder.string("["), library.call("class_desc", payload_field("name"))),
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
        for code, descriptor in asm_tables.ARRAY_DESCRIPTORS.items()
    }

    def switch(cases, what):
        return builder.sequence(
            builder.let("__o", payload_field("opcode")),
            int_switch(builder, builder.use("__o"), cases, library.panic(builder.string(what))),
        )

    library.define_function(
        top,
        "effect",
        library.record_type("effect_args"),
        None,
        builder.sequence(
            builder.let("__f", shorthands.argument("f")),
            shorthands.match(
                shorthands.argument("insn"),
                "__x",
                [
                    ("op", switch(opcode_cases, "not a no-operand opcode")),
                    ("local", switch(local_cases, "ret is not supported")),
                    ("iinc", builder.sequence()),
                    ("push", push(shorthands.verification_type("int"))),
                    ("ldc", push(payload_field("ty"))),
                    ("field", switch(field_cases, "not a field opcode")),
                    (
                        "invoke",
                        builder.sequence(
                            builder.let(
                                "__sig", library.call("method_sig", shorthands.argument("sigs"), payload_field("desc"))
                            ),
                            library.call("pop_args", frame, builder.use("__sig")),
                            builder.if_only(
                                builder.not_(builder.equal(payload_field("opcode"), shorthands.n(OP["invokestatic"]))),
                                builder.sequence(
                                    builder.let("__recv", pop()),
                                    builder.if_only(
                                        builder.if_else(
                                            builder.equal(payload_field("opcode"), shorthands.n(OP["invokespecial"])),
                                            builder.equal(payload_field("name"), builder.string("<init>")),
                                            library.false(),
                                        ),
                                        library.call(
                                            "init_object",
                                            frame,
                                            builder.use("__recv"),
                                            shorthands.match(
                                                builder.use("__recv"),
                                                "__u",
                                                [
                                                    (
                                                        "uninit_this",
                                                        shorthands.verification_type(
                                                            "object", name=shorthands.argument("cls_name")
                                                        ),
                                                    ),
                                                    (
                                                        "uninit",
                                                        shorthands.verification_type(
                                                            "object", name=builder.field(builder.use("__u"), "name")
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
                            library.call("push_ret", frame, builder.use("__sig"), statistics),
                        ),
                    ),
                    ("type_op", switch(type_cases, "not a type opcode")),
                    (
                        "indy",
                        builder.sequence(
                            builder.let(
                                "__sig", library.call("method_sig", shorthands.argument("sigs"), payload_field("desc"))
                            ),
                            library.call("pop_args", frame, builder.use("__sig")),
                            library.call("push_ret", frame, builder.use("__sig"), statistics),
                        ),
                    ),
                    (
                        "newarray",
                        builder.sequence(
                            pops(1),
                            builder.let("__o", payload_field("atype")),
                            int_switch(
                                builder,
                                builder.use("__o"),
                                newarray_cases,
                                library.panic(builder.string("not an array type code")),
                            ),
                        ),
                    ),
                    (
                        "multi",
                        builder.sequence(
                            library.for_range("__md", "__k", payload_field("dims"), drop()),
                            push(shorthands.verification_type("object", name=payload_field("name"))),
                        ),
                    ),
                    ("jump", switch(jump_pops, "not a jump opcode")),
                    ("tswitch", pops(1)),
                    ("lswitch", pops(1)),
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
        return builder.field(builder.use("__x"), *path)

    def fits_byte(value):
        return builder.if_else(
            shorthands.lt(value, shorthands.n(-128)), library.false(), shorthands.le(value, shorthands.n(127))
        )

    def wide_iinc():
        return builder.if_else(
            shorthands.gt(payload_field("index"), shorthands.n(255)),
            library.true(),
            builder.not_(fits_byte(payload_field("delta"))),
        )

    library.define_function(
        top,
        "insn_size",
        builder.tuple(library.union_type("ainsn"), shorthands.int, shorthands.bool),
        shorthands.int,
        builder.sequence(
            builder.return_(
                shorthands.match(
                    shorthands.argument_element(0),
                    "__x",
                    [
                        ("op", shorthands.n(1)),
                        (
                            "local",
                            builder.if_else(
                                shorthands.gt(payload_field("index"), shorthands.n(255)),
                                shorthands.n(4),
                                shorthands.n(2),
                            ),
                        ),
                        ("iinc", builder.if_else(wide_iinc(), shorthands.n(6), shorthands.n(3))),
                        (
                            "push",
                            builder.if_else(
                                builder.equal(payload_field("opcode"), shorthands.n(OP["bipush"])),
                                shorthands.n(2),
                                shorthands.n(3),
                            ),
                        ),
                        (
                            "ldc",
                            builder.if_else(
                                payload_field("ldc2"),
                                shorthands.n(3),
                                builder.if_else(
                                    shorthands.gt(payload_field("index"), shorthands.n(255)),
                                    shorthands.n(3),
                                    shorthands.n(2),
                                ),
                            ),
                        ),
                        ("field", shorthands.n(3)),
                        (
                            "invoke",
                            builder.if_else(
                                builder.equal(payload_field("opcode"), shorthands.n(OP["invokeinterface"])),
                                shorthands.n(5),
                                shorthands.n(3),
                            ),
                        ),
                        ("type_op", shorthands.n(3)),
                        ("indy", shorthands.n(5)),
                        ("newarray", shorthands.n(2)),
                        ("multi", shorthands.n(4)),
                        (
                            "jump",
                            builder.if_else(
                                shorthands.argument_element(2),
                                builder.if_else(
                                    builder.equal(payload_field("opcode"), shorthands.n(OP["goto"])),
                                    shorthands.n(5),
                                    shorthands.n(8),
                                ),
                                shorthands.n(3),
                            ),
                        ),
                        (
                            "tswitch",
                            shorthands.add(
                                shorthands.add(
                                    shorthands.n(13),
                                    shorthands.padding(shorthands.add(shorthands.argument_element(1), shorthands.n(1))),
                                ),
                                shorthands.mul(shorthands.n(4), shorthands.length(payload_field("targets"))),
                            ),
                        ),
                        (
                            "lswitch",
                            shorthands.add(
                                shorthands.add(
                                    shorthands.n(9),
                                    shorthands.padding(shorthands.add(shorthands.argument_element(1), shorthands.n(1))),
                                ),
                                shorthands.mul(shorthands.n(8), shorthands.length(payload_field("targets"))),
                            ),
                        ),
                        ("mark", shorthands.n(0)),
                        ("line", shorthands.n(0)),
                    ],
                    None,
                )
            )
        ),
    )
    layout = builder.use("__lay")
    library.define_function(
        top,
        "layout",
        builder.tuple(builder.list_type(library.union_type("ainsn")), shorthands.int),
        library.record_type("layout"),
        builder.sequence(
            builder.let("__insns", shorthands.argument_element(0)),
            builder.let("__n", shorthands.length(builder.use("__insns"))),
            builder.let(
                "__lay",
                library.make(
                    "layout",
                    entry("offsets", builder.list_new(shorthands.int)),
                    entry("label_pos", builder.list_new(shorthands.int)),
                    entry("label_index", builder.list_new(shorthands.int)),
                    entry("wide", builder.list_new(shorthands.bool)),
                    entry("size", builder.list_new(shorthands.int, shorthands.n(0))),
                ),
            ),
            library.for_range(
                "__li",
                "__k",
                builder.use("__n"),
                builder.push(builder.field(layout, "offsets"), shorthands.n(0)),
                builder.push(builder.field(layout, "wide"), library.false()),
            ),
            library.for_range(
                "__ll",
                "__k",
                shorthands.argument_element(1),
                builder.push(builder.field(layout, "label_pos"), shorthands.n(-1)),
                builder.push(builder.field(layout, "label_index"), shorthands.n(-1)),
            ),
            builder.let("__again", builder.list_new(shorthands.int, shorthands.n(1))),
            library.while_(
                "__lw",
                builder.equal(shorthands.get(builder.use("__again"), shorthands.n(0)), shorthands.n(1)),
                shorthands.set_at(builder.use("__again"), shorthands.n(0), shorthands.n(0)),
                builder.let("__position", shorthands.n(0)),
                library.for_range(
                    "__lp",
                    "__k",
                    builder.use("__n"),
                    builder.let("__insn", shorthands.get(builder.use("__insns"), builder.use("__k"))),
                    shorthands.set_at(builder.field(layout, "offsets"), builder.use("__k"), builder.use("__position")),
                    shorthands.match(
                        builder.use("__insn"),
                        "__x",
                        [
                            (
                                "mark",
                                builder.sequence(
                                    shorthands.set_at(
                                        builder.field(layout, "label_pos"),
                                        payload_field("label"),
                                        builder.use("__position"),
                                    ),
                                    shorthands.set_at(
                                        builder.field(layout, "label_index"), payload_field("label"), builder.use("__k")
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
                                "insn_size",
                                builder.use("__insn"),
                                builder.use("__position"),
                                shorthands.get(builder.field(layout, "wide"), builder.use("__k")),
                            ),
                        ),
                    ),
                ),
                shorthands.set_at(builder.field(layout, "size"), shorthands.n(0), builder.use("__position")),
                library.for_range(
                    "__lj",
                    "__k",
                    builder.use("__n"),
                    shorthands.match(
                        shorthands.get(builder.use("__insns"), builder.use("__k")),
                        "__x",
                        [
                            (
                                "jump",
                                builder.if_only(
                                    builder.not_(shorthands.get(builder.field(layout, "wide"), builder.use("__k"))),
                                    builder.sequence(
                                        builder.let(
                                            "__delta",
                                            shorthands.sub(
                                                shorthands.get(
                                                    builder.field(layout, "label_pos"), payload_field("target")
                                                ),
                                                shorthands.get(builder.field(layout, "offsets"), builder.use("__k")),
                                            ),
                                        ),
                                        builder.if_only(
                                            builder.if_else(
                                                shorthands.lt(builder.use("__delta"), shorthands.n(-32768)),
                                                library.true(),
                                                shorthands.gt(builder.use("__delta"), shorthands.n(32767)),
                                            ),
                                            builder.sequence(
                                                shorthands.set_at(
                                                    builder.field(layout, "wide"), builder.use("__k"), library.true()
                                                ),
                                                shorthands.set_at(
                                                    builder.use("__again"), shorthands.n(0), shorthands.n(1)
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
        """Panics when `label` (an expression) has no mark (`use`: how it is used)."""
        return builder.if_only(
            shorthands.lt(shorthands.get(builder.field(layout, "label_index"), label), shorthands.n(0)),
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
        library.record_type("check_args"),
        None,
        builder.sequence(
            builder.let("__lay", shorthands.argument("lay")),
            builder.let("__size", shorthands.get(builder.field(layout, "size"), shorthands.n(0))),
            builder.let("__seen", builder.list_new(shorthands.bool)),
            library.for_range(
                "__cs", "__k", shorthands.argument("nlabels"), builder.push(builder.use("__seen"), library.false())
            ),
            builder.let("__k", shorthands.n(0)),
            builder.foreach(
                shorthands.argument("insns"),
                "__insn",
                builder.sequence(
                    shorthands.match(
                        builder.use("__insn"),
                        "__x",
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
                                            shorthands.get(builder.field(layout, "offsets"), builder.use("__k")),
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
                                        shorthands.get(builder.field(layout, "offsets"), builder.use("__k")),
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
                                "tswitch",
                                builder.sequence(
                                    marked(payload_field("default"), "switched to"),
                                    builder.foreach(
                                        payload_field("targets"), "__t", marked(builder.use("__t"), "switched to")
                                    ),
                                ),
                            ),
                            (
                                "lswitch",
                                builder.sequence(
                                    marked(payload_field("default"), "switched to"),
                                    builder.foreach(
                                        payload_field("targets"), "__t", marked(builder.use("__t"), "switched to")
                                    ),
                                ),
                            ),
                        ],
                        builder.sequence(),
                    ),
                    builder.increment(builder.use("__k")),
                ),
            ),
            builder.foreach(
                shorthands.argument("handlers"),
                "__h",
                builder.sequence(
                    marked(builder.field(builder.use("__h"), "start"), "a handler start"),
                    marked(builder.field(builder.use("__h"), "end"), "a handler end"),
                    marked(builder.field(builder.use("__h"), "handler"), "a handler"),
                    builder.if_only(
                        shorthands.greater_equal(
                            shorthands.get(
                                builder.field(layout, "label_pos"), builder.field(builder.use("__h"), "start")
                            ),
                            shorthands.get(
                                builder.field(layout, "label_pos"), builder.field(builder.use("__h"), "end")
                            ),
                        ),
                        library.panic(
                            builder.string("the handler range from label "),
                            builder.to_string(builder.field(builder.use("__h"), "start")),
                            builder.string(" to label "),
                            builder.to_string(builder.field(builder.use("__h"), "end")),
                            builder.string(" is empty"),
                        ),
                    ),
                ),
            ),
        ),
    )
    out = builder.use("__out")

    def u1(value):
        return library.call("put_u1", out, value)

    def u2(value):
        return library.call("put_u2", out, value)

    def u4(value):
        return library.call("put_u4", out, value)

    def label_position(label):
        return shorthands.get(builder.field(layout, "label_pos"), label)

    offset = builder.use("__off")
    inverse = int_switch(
        builder,
        builder.use("__o"),
        {key: shorthands.n(value) for key, value in asm_tables.INVERSE.items()},
        library.panic(builder.string("a jump with no inverse")),
    )
    library.define_function(
        top,
        "emit",
        builder.tuple(
            builder.list_type(library.union_type("ainsn")),
            library.record_type("layout"),
            builder.map_type(shorthands.str, library.record_type("sig")),
        ),
        shorthands.bytes,
        builder.sequence(
            builder.let("__out", builder.list_new(shorthands.ub)),
            builder.let("__lay", shorthands.argument_element(1)),
            builder.let("__k", shorthands.n(0)),
            builder.foreach(
                shorthands.argument_element(0),
                "__insn",
                builder.sequence(
                    builder.let("__off", shorthands.get(builder.field(layout, "offsets"), builder.use("__k"))),
                    shorthands.match(
                        builder.use("__insn"),
                        "__x",
                        [
                            ("op", u1(payload_field("opcode"))),
                            (
                                "local",
                                builder.if_else(
                                    shorthands.gt(payload_field("index"), shorthands.n(255)),
                                    builder.sequence(
                                        u1(shorthands.n(OP["wide"])),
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
                                        u1(shorthands.n(OP["wide"])),
                                        u1(shorthands.n(OP["iinc"])),
                                        u2(payload_field("index")),
                                        u2(payload_field("delta")),
                                    ),
                                    builder.sequence(
                                        u1(shorthands.n(OP["iinc"])),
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
                                        builder.equal(payload_field("opcode"), shorthands.n(OP["bipush"])),
                                        u1(payload_field("value")),
                                        u2(payload_field("value")),
                                    ),
                                ),
                            ),
                            (
                                "ldc",
                                builder.if_else(
                                    payload_field("ldc2"),
                                    builder.sequence(u1(shorthands.n(OP["ldc2_w"])), u2(payload_field("index"))),
                                    builder.if_else(
                                        shorthands.gt(payload_field("index"), shorthands.n(255)),
                                        builder.sequence(u1(shorthands.n(OP["ldc_w"])), u2(payload_field("index"))),
                                        builder.sequence(u1(shorthands.n(OP["ldc"])), u1(payload_field("index"))),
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
                                        builder.equal(payload_field("opcode"), shorthands.n(OP["invokeinterface"])),
                                        builder.sequence(
                                            u1(
                                                shorthands.add(
                                                    library.call(
                                                        "arg_slots",
                                                        library.call(
                                                            "method_sig",
                                                            shorthands.argument_element(2),
                                                            payload_field("desc"),
                                                        ),
                                                    ),
                                                    shorthands.n(1),
                                                )
                                            ),
                                            u1(shorthands.n(0)),
                                        ),
                                    ),
                                ),
                            ),
                            ("type_op", builder.sequence(u1(payload_field("opcode")), u2(payload_field("index")))),
                            (
                                "indy",
                                builder.sequence(
                                    u1(shorthands.n(OP["invokedynamic"])),
                                    u2(payload_field("index")),
                                    u2(shorthands.n(0)),
                                ),
                            ),
                            (
                                "newarray",
                                builder.sequence(u1(shorthands.n(OP["newarray"])), u1(payload_field("atype"))),
                            ),
                            (
                                "multi",
                                builder.sequence(
                                    u1(shorthands.n(OP["multianewarray"])),
                                    u2(payload_field("index")),
                                    u1(payload_field("dims")),
                                ),
                            ),
                            (
                                "jump",
                                builder.sequence(
                                    builder.let("__target", label_position(payload_field("target"))),
                                    builder.if_else(
                                        shorthands.get(builder.field(layout, "wide"), builder.use("__k")),
                                        builder.if_else(
                                            builder.equal(payload_field("opcode"), shorthands.n(OP["goto"])),
                                            builder.sequence(
                                                u1(shorthands.n(OP["goto_w"])),
                                                u4(shorthands.sub(builder.use("__target"), offset)),
                                            ),
                                            builder.sequence(
                                                # the inverted condition skips the wide goto
                                                builder.let("__o", payload_field("opcode")),
                                                u1(inverse),
                                                u2(shorthands.n(8)),
                                                u1(shorthands.n(OP["goto_w"])),
                                                u4(
                                                    shorthands.sub(
                                                        builder.use("__target"), shorthands.add(offset, shorthands.n(3))
                                                    )
                                                ),
                                            ),
                                        ),
                                        builder.sequence(
                                            u1(payload_field("opcode")),
                                            u2(shorthands.sub(builder.use("__target"), offset)),
                                        ),
                                    ),
                                ),
                            ),
                            (
                                "tswitch",
                                builder.sequence(
                                    u1(shorthands.n(OP["tableswitch"])),
                                    library.for_range(
                                        "__tableswitch_padding",
                                        "__z",
                                        shorthands.padding(shorthands.add(offset, shorthands.n(1))),
                                        u1(shorthands.n(0)),
                                    ),
                                    u4(shorthands.sub(label_position(payload_field("default")), offset)),
                                    u4(payload_field("low")),
                                    u4(payload_field("high")),
                                    builder.foreach(
                                        payload_field("targets"),
                                        "__t",
                                        u4(shorthands.sub(label_position(builder.use("__t")), offset)),
                                    ),
                                ),
                            ),
                            (
                                "lswitch",
                                builder.sequence(
                                    u1(shorthands.n(OP["lookupswitch"])),
                                    library.for_range(
                                        "__lookupswitch_padding",
                                        "__z",
                                        shorthands.padding(shorthands.add(offset, shorthands.n(1))),
                                        u1(shorthands.n(0)),
                                    ),
                                    u4(shorthands.sub(label_position(payload_field("default")), offset)),
                                    u4(shorthands.length(payload_field("targets"))),
                                    builder.let("__j", shorthands.n(0)),
                                    builder.foreach(
                                        payload_field("targets"),
                                        "__t",
                                        builder.sequence(
                                            u4(shorthands.get(payload_field("matches"), builder.use("__j"))),
                                            u4(shorthands.sub(label_position(builder.use("__t")), offset)),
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
                    builder.increment(builder.use("__k")),
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
    )


def analyze_function(builder, library, shorthands, top):
    verification_type_type = library.union_type("vt")
    frame_type = library.record_type("frame")
    flow = builder.use("__flow")
    layout = shorthands.argument("lay")

    def payload_field(*path):
        return builder.field(builder.use("__x"), *path)

    def label_index(label):
        return shorthands.get(builder.field(layout, "label_index"), label)

    def enqueue(index):
        """Appends `s` to the worklist (`__pending` holds `__pn[0]` entries)."""
        return builder.sequence(
            builder.if_else(
                shorthands.lt(
                    shorthands.get(builder.use("__pn"), shorthands.n(0)), shorthands.length(builder.use("__pending"))
                ),
                shorthands.set_at(
                    builder.use("__pending"), shorthands.get(builder.use("__pn"), shorthands.n(0)), index
                ),
                builder.push(builder.use("__pending"), index),
            ),
            shorthands.set_at(
                builder.use("__pn"),
                shorthands.n(0),
                shorthands.add(shorthands.get(builder.use("__pn"), shorthands.n(0)), shorthands.n(1)),
            ),
        )

    def merge_into(index, frame):
        """The frame `f` flows into instruction `s`."""
        suffix = _unique_suffix()
        index_use = builder.use("__s" + suffix)
        return builder.sequence(
            builder.let("__s" + suffix, index),
            builder.if_only(
                shorthands.lt(index_use, builder.use("__n")),
                builder.if_else(
                    shorthands.get(builder.field(flow, "has"), index_use),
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
                        shorthands.set_at(builder.field(flow, "has"), index_use, library.true()),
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
        library.record_type("analyze_args"),
        library.record_type("flow"),
        builder.sequence(
            builder.let("__insns", shorthands.argument("insns")),
            builder.let("__n", shorthands.length(builder.use("__insns"))),
            builder.let(
                "__flow",
                library.make(
                    "flow",
                    entry("frames", builder.list_new(builder.lower(frame_type))),
                    entry("has", builder.list_new(shorthands.bool)),
                    entry("targets", builder.list_new(shorthands.bool)),
                ),
            ),
            builder.let(
                "__empty",
                library.make(
                    "frame",
                    entry("locals", builder.list_new(builder.lower(verification_type_type))),
                    entry("stack", builder.list_new(builder.lower(verification_type_type))),
                    entry("hd", builder.list_new(shorthands.int, shorthands.n(0), shorthands.n(0))),
                ),
            ),
            library.for_range(
                "__ai",
                "__k",
                builder.use("__n"),
                builder.push(builder.field(flow, "frames"), builder.use("__empty")),
                builder.push(builder.field(flow, "has"), library.false()),
                builder.push(builder.field(flow, "targets"), library.false()),
            ),
            # the branch targets and handler starts; a widened conditional jump skips its goto_w, so the instruction
            # after it is a target too
            library.for_range(
                "__at",
                "__k",
                builder.use("__n"),
                shorthands.match(
                    shorthands.get(builder.use("__insns"), builder.use("__k")),
                    "__x",
                    [
                        (
                            "jump",
                            builder.sequence(
                                mark_targets(payload_field("target")),
                                builder.if_only(
                                    builder.if_else(
                                        shorthands.get(builder.field(layout, "wide"), builder.use("__k")),
                                        builder.not_(builder.equal(payload_field("opcode"), shorthands.n(OP["goto"]))),
                                        library.false(),
                                    ),
                                    shorthands.set_at(
                                        builder.field(flow, "targets"),
                                        shorthands.add(builder.use("__k"), shorthands.n(1)),
                                        library.true(),
                                    ),
                                ),
                            ),
                        ),
                        (
                            "tswitch",
                            builder.sequence(
                                mark_targets(payload_field("default")),
                                builder.foreach(payload_field("targets"), "__t", mark_targets(builder.use("__t"))),
                            ),
                        ),
                        (
                            "lswitch",
                            builder.sequence(
                                mark_targets(payload_field("default")),
                                builder.foreach(payload_field("targets"), "__t", mark_targets(builder.use("__t"))),
                            ),
                        ),
                    ],
                    builder.sequence(),
                ),
            ),
            builder.foreach(
                shorthands.argument("handlers"), "__h", mark_targets(builder.field(builder.use("__h"), "handler"))
            ),
            # the entry frame
            builder.let("__sig", library.call("method_sig", shorthands.argument("sigs"), shorthands.argument("desc"))),
            builder.let("__init", library.call("frame_copy", builder.use("__empty"))),
            builder.if_only(
                builder.not_(shorthands.argument("is_static")),
                library.call(
                    "set_local",
                    builder.use("__init"),
                    shorthands.n(0),
                    builder.if_else(
                        shorthands.argument("is_init"),
                        shorthands.verification_type("uninit_this"),
                        shorthands.verification_type("object", name=shorthands.argument("cls_name")),
                    ),
                    shorthands.argument("stats"),
                ),
            ),
            builder.foreach(
                builder.field(builder.use("__sig"), "args"),
                "__t",
                library.call(
                    "set_local",
                    builder.use("__init"),
                    shorthands.length(builder.field(builder.use("__init"), "locals")),
                    builder.use("__t"),
                    shorthands.argument("stats"),
                ),
            ),
            shorthands.statistic_max(
                shorthands.argument("stats"), 1, shorthands.length(builder.field(builder.use("__init"), "locals"))
            ),
            builder.let("__pending", builder.list_new(shorthands.int)),
            builder.let("__pn", builder.list_new(shorthands.int, shorthands.n(0))),
            builder.if_only(
                shorthands.gt(builder.use("__n"), shorthands.n(0)), merge_into(shorthands.n(0), builder.use("__init"))
            ),
            library.while_(
                "__wl",
                shorthands.gt(shorthands.get(builder.use("__pn"), shorthands.n(0)), shorthands.n(0)),
                shorthands.set_at(
                    builder.use("__pn"),
                    shorthands.n(0),
                    shorthands.sub(shorthands.get(builder.use("__pn"), shorthands.n(0)), shorthands.n(1)),
                ),
                builder.let(
                    "__i",
                    shorthands.get(builder.use("__pending"), shorthands.get(builder.use("__pn"), shorthands.n(0))),
                ),
                builder.let(
                    "__f", library.call("frame_copy", shorthands.get(builder.field(flow, "frames"), builder.use("__i")))
                ),
                builder.let("__insn", shorthands.get(builder.use("__insns"), builder.use("__i"))),
                # handlers covering this instruction see its locals with the exception on the stack
                builder.foreach(
                    shorthands.argument("handlers"),
                    "__h",
                    builder.if_only(
                        builder.if_else(
                            shorthands.greater_equal(
                                builder.use("__i"), label_index(builder.field(builder.use("__h"), "start"))
                            ),
                            shorthands.lt(builder.use("__i"), label_index(builder.field(builder.use("__h"), "end"))),
                            library.false(),
                        ),
                        builder.sequence(
                            builder.let("__hf", library.call("frame_copy", builder.use("__f"))),
                            shorthands.set_height(builder.use("__hf"), shorthands.n(0)),
                            shorthands.set_depth(builder.use("__hf"), shorthands.n(0)),
                            library.call(
                                "st_push",
                                builder.use("__hf"),
                                shorthands.verification_type(
                                    "object",
                                    name=builder.match_of(
                                        builder.field(builder.use("__h"), "catch"),
                                        "__c",
                                        None,
                                        entry("some", builder.use("__c")),
                                        entry("none", builder.string_constant(THROWABLE)),
                                    ),
                                ),
                                shorthands.argument("stats"),
                            ),
                            merge_into(label_index(builder.field(builder.use("__h"), "handler")), builder.use("__hf")),
                        ),
                    ),
                ),
                library.call(
                    "effect",
                    library.make(
                        "effect_args",
                        entry("f", builder.use("__f")),
                        entry("insn", builder.use("__insn")),
                        entry("offset", shorthands.get(builder.field(layout, "offsets"), builder.use("__i"))),
                        entry("cls_name", shorthands.argument("cls_name")),
                        entry("stats", shorthands.argument("stats")),
                        entry("sigs", shorthands.argument("sigs")),
                    ),
                ),
                # successors
                shorthands.match(
                    builder.use("__insn"),
                    "__x",
                    [
                        (
                            "op",
                            builder.sequence(
                                builder.let("__o", payload_field("opcode")),
                                builder.if_only(
                                    builder.not_(
                                        int_switch(
                                            builder,
                                            builder.use("__o"),
                                            {opcode: library.true() for opcode in asm_tables.TERMINAL},
                                            library.false(),
                                        )
                                    ),
                                    merge_into(shorthands.add(builder.use("__i"), shorthands.n(1)), builder.use("__f")),
                                ),
                            ),
                        ),
                        (
                            "jump",
                            builder.sequence(
                                builder.if_only(
                                    builder.not_(builder.equal(payload_field("opcode"), shorthands.n(OP["goto"]))),
                                    merge_into(shorthands.add(builder.use("__i"), shorthands.n(1)), builder.use("__f")),
                                ),
                                merge_into(label_index(payload_field("target")), builder.use("__f")),
                            ),
                        ),
                        (
                            "tswitch",
                            builder.sequence(
                                merge_into(label_index(payload_field("default")), builder.use("__f")),
                                builder.foreach(
                                    payload_field("targets"),
                                    "__t",
                                    merge_into(label_index(builder.use("__t")), builder.use("__f")),
                                ),
                            ),
                        ),
                        (
                            "lswitch",
                            builder.sequence(
                                merge_into(label_index(payload_field("default")), builder.use("__f")),
                                builder.foreach(
                                    payload_field("targets"),
                                    "__t",
                                    merge_into(label_index(builder.use("__t")), builder.use("__f")),
                                ),
                            ),
                        ),
                    ],
                    merge_into(shorthands.add(builder.use("__i"), shorthands.n(1)), builder.use("__f")),
                ),
            ),
            builder.return_(flow),
        ),
    )
    # a frame's verification types for the class file
    library.define_function(
        top,
        "vtype_of",
        builder.tuple(verification_type_type, library.record_type("pstate")),
        shorthands.class_file_signature_type("VerificationType"),
        builder.sequence(
            builder.return_(
                shorthands.match(
                    shorthands.argument_element(0),
                    "__v",
                    [
                        ("top", shorthands.construct("VerificationType", "Top", builder.tuple())),
                        ("int", shorthands.construct("VerificationType", "Integer", builder.tuple())),
                        ("float", shorthands.construct("VerificationType", "Float", builder.tuple())),
                        ("long", shorthands.construct("VerificationType", "Long", builder.tuple())),
                        ("double", shorthands.construct("VerificationType", "Double", builder.tuple())),
                        ("null", shorthands.construct("VerificationType", "Null", builder.tuple())),
                        ("uninit_this", shorthands.construct("VerificationType", "UninitializedThis", builder.tuple())),
                        (
                            "uninit",
                            shorthands.construct(
                                "VerificationType",
                                "Uninitialized",
                                shorthands.ushort_of(builder.field(builder.use("__v"), "offset")),
                            ),
                        ),
                        (
                            "object",
                            shorthands.construct(
                                "VerificationType",
                                "Object",
                                shorthands.ushort_of(
                                    library.call(
                                        "p_class",
                                        shorthands.argument_element(1),
                                        builder.field(builder.use("__v"), "name"),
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
    frames_layout = builder.use("__lay")
    library.define_function(
        top,
        "frames_of",
        builder.tuple(
            library.record_type("flow"),
            library.record_type("layout"),
            builder.list_type(library.union_type("ainsn")),
            library.record_type("pstate"),
        ),
        builder.list_type(shorthands.class_file_signature_type("Frame")),
        builder.sequence(
            builder.let("__flow", shorthands.argument_element(0)),
            builder.let("__lay", shorthands.argument_element(1)),
            builder.let("__out", builder.list_new(shorthands.class_file_type("Frame"))),
            builder.let("__prev", shorthands.n(-1)),
            builder.let("__pending", library.false()),
            library.for_range(
                "__fr",
                "__i",
                shorthands.length(builder.field(flow, "frames")),
                builder.if_only(
                    shorthands.get(builder.field(flow, "targets"), builder.use("__i")),
                    shorthands.set(builder.use("__pending"), library.true()),
                ),
                builder.if_only(
                    shorthands.match(
                        shorthands.get(shorthands.argument_element(2), builder.use("__i")),
                        "__x",
                        [("mark", library.false()), ("line", library.false())],
                        library.true(),
                    ),
                    builder.sequence(
                        builder.let(
                            "__off", shorthands.get(builder.field(frames_layout, "offsets"), builder.use("__i"))
                        ),
                        builder.if_only(
                            builder.not_(shorthands.get(builder.field(flow, "has"), builder.use("__i"))),
                            library.panic(
                                builder.string("unreachable code at offset "), builder.to_string(builder.use("__off"))
                            ),
                        ),
                        builder.if_only(
                            builder.use("__pending"),
                            builder.sequence(
                                shorthands.set(builder.use("__pending"), library.false()),
                                builder.let("__f", shorthands.get(builder.field(flow, "frames"), builder.use("__i"))),
                                builder.let(
                                    "__locals", builder.list_new(shorthands.class_file_type("VerificationType"))
                                ),
                                # locals up to the last one that is not top; a wide local's second slot is implied
                                builder.let("__last", shorthands.n(-1)),
                                library.for_range(
                                    "__fl",
                                    "__k",
                                    shorthands.length(builder.field(builder.use("__f"), "locals")),
                                    builder.if_only(
                                        builder.not_(
                                            shorthands.is_variant(
                                                shorthands.get(
                                                    builder.field(builder.use("__f"), "locals"), builder.use("__k")
                                                ),
                                                "vt",
                                                "top",
                                            )
                                        ),
                                        shorthands.set(builder.use("__last"), builder.use("__k")),
                                    ),
                                ),
                                builder.let("__k", shorthands.n(0)),
                                library.while_(
                                    "__fl2",
                                    shorthands.le(builder.use("__k"), builder.use("__last")),
                                    builder.let(
                                        "__t",
                                        shorthands.get(builder.field(builder.use("__f"), "locals"), builder.use("__k")),
                                    ),
                                    builder.push(
                                        builder.use("__locals"),
                                        library.call("vtype_of", builder.use("__t"), shorthands.argument_element(3)),
                                    ),
                                    shorthands.set(
                                        builder.use("__k"),
                                        shorthands.add(
                                            builder.use("__k"), library.call("vt_width", builder.use("__t"))
                                        ),
                                    ),
                                ),
                                builder.let(
                                    "__stack", builder.list_new(shorthands.class_file_type("VerificationType"))
                                ),
                                library.for_range(
                                    "__fs",
                                    "__k",
                                    shorthands.height(builder.use("__f")),
                                    builder.push(
                                        builder.use("__stack"),
                                        library.call(
                                            "vtype_of",
                                            shorthands.get(
                                                builder.field(builder.use("__f"), "stack"), builder.use("__k")
                                            ),
                                            shorthands.argument_element(3),
                                        ),
                                    ),
                                ),
                                builder.push(
                                    builder.use("__out"),
                                    shorthands.construct(
                                        "Frame",
                                        "full_frame",
                                        builder.module_builder.as_(
                                            builder.record(
                                                entry(
                                                    "offset_delta",
                                                    shorthands.ushort_of(
                                                        builder.if_else(
                                                            shorthands.lt(builder.use("__prev"), shorthands.n(0)),
                                                            builder.use("__off"),
                                                            shorthands.sub(
                                                                shorthands.sub(
                                                                    builder.use("__off"), builder.use("__prev")
                                                                ),
                                                                shorthands.n(1),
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
                                shorthands.set(builder.use("__prev"), builder.use("__off")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
    )


# --- the method and class builder objects ---


def _attribute(builder, library, shorthands, name, body_value):
    """An Attribute from a typed body, through the class file library (the pool holds the name: `bytes` interns the
    attribute names first); the codec's refusal becomes the assembler's error."""
    union = builder.module_builder.as_(
        builder.call(
            shorthands.class_file("attr", "bodies", name, "variant"),
            builder.module_builder.as_(
                builder.record(entry("v", body_value)), shorthands.class_file("attr", "bodies", name, "type")
            ),
        ),
        shorthands.class_file("attr", "body_type"),
    )
    return builder.module_builder.try_catch_finally(
        builder.call(
            shorthands.class_file("attr", "attr_encode"),
            builder.tuple(builder.field(builder.use("__pool"), "entries"), union),
        ),
        (
            "__ae",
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
                                builder.use("__ae"),
                            ),
                        ),
                    ),
                )
            ),
        ),
        None,
    )


def method_object(builder, library, shorthands, top):
    signatures_type = builder.map_type(shorthands.str, library.record_type("sig"))
    inner_type = builder.record(
        entry("name", shorthands.str),
        entry("desc", shorthands.str),
        entry("flags", shorthands.int),
        entry("insns", builder.list_type(library.union_type("ainsn"))),
        entry("nlabels", shorthands.int_list),
        entry("handlers", builder.list_type(library.record_type("handler"))),
        entry("throws", builder.list_type(shorthands.str)),
        entry("pool", library.record_type("pstate")),
        entry("cls_name", shorthands.str),
        entry("supers", builder.map_type(shorthands.str, shorthands.str)),
        entry("sigs", signatures_type),
        entry("bsms", builder.list_type(library.record_type("bsm_entry"))),
        entry("bsm_keys", builder.map_type(shorthands.str, shorthands.int_box)),
    )
    top.append(builder.let("ob_method", builder.define_object(builder.use("definer"), QUALIFIER + ".method")))
    top.append(builder.object_implementation(builder.use("ob_method"), inner_type))

    def method(name, argument_type, return_type, body_, exception=None):
        return_option = builder.option_type_some(return_type) if return_type is not None else builder.option_type_none()
        exception_type = (
            builder.module_builder.option_none_type()
            if exception is None
            else builder.module_builder.option_some_type(exception)
        )
        top.append(
            builder.method_implementation(
                builder.use("ob_method"), name, argument_type, return_option, exception_type, builder.stage(body_)
            )
        )

    def emit(kind, **fields):
        return builder.push(shorthands.inner("insns"), shorthands.instruction(kind, **fields))

    def pool(name, *arguments):
        return library.call("p_" + name, shorthands.inner("pool"), *arguments)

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
            builder.let("__l", shorthands.get(shorthands.inner("nlabels"), shorthands.n(0))),
            shorthands.set_at(
                shorthands.inner("nlabels"), shorthands.n(0), shorthands.add(builder.use("__l"), shorthands.n(1))
            ),
            builder.return_(builder.use("__l")),
        ),
    )
    method("mark", shorthands.int, None, emit("mark", label=shorthands.argument()))
    method("line", shorthands.int, None, emit("line", line=shorthands.argument()))
    method("throws", shorthands.str, None, builder.push(shorthands.inner("throws"), shorthands.argument()))
    method("op", shorthands.int, None, emit("op", opcode=shorthands.argument()))
    method(
        "local",
        builder.tuple(shorthands.int, shorthands.int),
        None,
        builder.sequence(
            builder.if_only(
                builder.equal(shorthands.argument_element(0), shorthands.n(OP["ret"])),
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
            shorthands.greater_equal(value, shorthands.n(low)),
            shorthands.le(value, shorthands.n(high)),
            library.false(),
        )

    method(
        "push_int",
        shorthands.int,
        None,
        builder.if_else(
            between(shorthands.argument(), -1, 5),
            emit("op", opcode=shorthands.add(shorthands.argument(), shorthands.n(3))),
            builder.if_else(
                between(shorthands.argument(), -128, 127),
                emit("push", opcode=shorthands.n(OP["bipush"]), value=shorthands.argument()),
                builder.if_else(
                    between(shorthands.argument(), -32768, 32767),
                    emit("push", opcode=shorthands.n(OP["sipush"]), value=shorthands.argument()),
                    emit(
                        "ldc",
                        index=pool("int", shorthands.argument()),
                        ldc2=library.false(),
                        ty=shorthands.verification_type("int"),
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
            ldc2=library.true(),
            ty=shorthands.verification_type("long"),
        ),
    )
    method(
        "push_float",
        shorthands.ui,
        None,
        emit(
            "ldc",
            index=pool("float", shorthands.argument()),
            ldc2=library.false(),
            ty=shorthands.verification_type("float"),
        ),
    )
    method(
        "push_double",
        shorthands.ul,
        None,
        emit(
            "ldc",
            index=pool("double", shorthands.argument()),
            ldc2=library.true(),
            ty=shorthands.verification_type("double"),
        ),
    )
    method(
        "push_string",
        shorthands.str,
        None,
        emit(
            "ldc",
            index=pool("string", shorthands.argument()),
            ldc2=library.false(),
            ty=shorthands.verification_type("object", name=builder.string("java/lang/String")),
        ),
    )
    method(
        "push_class",
        shorthands.str,
        None,
        emit(
            "ldc",
            index=pool("class", shorthands.argument()),
            ldc2=library.false(),
            ty=shorthands.verification_type("object", name=builder.string("java/lang/Class")),
        ),
    )
    method(
        "ldc",
        library.union_type("const"),
        None,
        emit(
            "ldc",
            index=pool("const", shorthands.argument()),
            ldc2=shorthands.match(
                shorthands.argument(), "__c", [("long", library.true()), ("double", library.true())], library.false()
            ),
            ty=shorthands.match(
                shorthands.argument(),
                "__c",
                [
                    ("int", shorthands.verification_type("int")),
                    ("long", shorthands.verification_type("long")),
                    ("float", shorthands.verification_type("float")),
                    ("double", shorthands.verification_type("double")),
                    ("string", shorthands.verification_type("object", name=builder.string("java/lang/String"))),
                    ("class", shorthands.verification_type("object", name=builder.string("java/lang/Class"))),
                    (
                        "mtype",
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
        builder.tuple(shorthands.int, shorthands.str, shorthands.str, shorthands.str),
        None,
        builder.sequence(
            family(
                shorthands.argument_element(0), ["getstatic", "putstatic", "getfield", "putfield"], "a field opcode"
            ),
            emit(
                "field",
                opcode=shorthands.argument_element(0),
                index=pool(
                    "field_ref",
                    shorthands.argument_element(1),
                    shorthands.argument_element(2),
                    shorthands.argument_element(3),
                ),
                desc=shorthands.argument_element(3),
            ),
        ),
    )
    method(
        "invoke",
        builder.tuple(shorthands.int, shorthands.str, shorthands.str, shorthands.str, shorthands.bool),
        None,
        builder.sequence(
            family(
                shorthands.argument_element(0),
                ["invokevirtual", "invokespecial", "invokestatic", "invokeinterface"],
                "an invoke opcode",
            ),
            builder.let(
                "__itf",
                builder.if_else(
                    builder.equal(shorthands.argument_element(0), shorthands.n(OP["invokeinterface"])),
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
                    builder.use("__itf"),
                ),
                owner=shorthands.argument_element(1),
                name=shorthands.argument_element(2),
                desc=shorthands.argument_element(3),
                itf=builder.use("__itf"),
            ),
        ),
    )
    method(
        "indy",
        library.record_type("indy_args"),
        None,
        builder.sequence(
            builder.let("arg", builder.module_builder.as_(builder.use("arg"), library.body_record_type("indy_args"))),
            builder.let("__h", pool("const", shorthands.argument("handle"))),
            builder.let("__args", builder.list_new(shorthands.int)),
            builder.let("__key", builder.concatenate(builder.string("B:"), builder.to_string(builder.use("__h")))),
            builder.foreach(
                shorthands.argument("args"),
                "__c",
                builder.sequence(
                    builder.let("__ci", pool("const", builder.use("__c"))),
                    builder.push(builder.use("__args"), builder.use("__ci")),
                    shorthands.set(
                        builder.use("__key"),
                        builder.concatenate(
                            builder.use("__key"), builder.string(","), builder.to_string(builder.use("__ci"))
                        ),
                    ),
                ),
            ),
            builder.let(
                "__bsm",
                builder.if_else(
                    builder.call_method(shorthands.inner("bsm_keys"), "has", builder.use("__key")),
                    builder.module_builder.as_(
                        builder.call_method(shorthands.inner("bsm_keys"), "get", builder.use("__key")), shorthands.int
                    ),
                    library.block(
                        "__nb",
                        builder.let("__index", shorthands.length(shorthands.inner("bsms"))),
                        builder.push(
                            shorthands.inner("bsms"),
                            library.make(
                                "bsm_entry", entry("handle", builder.use("__h")), entry("args", builder.use("__args"))
                            ),
                        ),
                        builder.call_method(
                            shorthands.inner("bsm_keys"),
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
                "indy",
                index=pool("indy", builder.use("__bsm"), shorthands.argument("name"), shorthands.argument("desc")),
                desc=shorthands.argument("desc"),
            ),
        ),
    )
    method(
        "type_op",
        builder.tuple(shorthands.int, shorthands.str),
        None,
        builder.sequence(
            family(shorthands.argument_element(0), ["new", "anewarray", "checkcast", "instanceof"], "a type opcode"),
            emit(
                "type_op",
                opcode=shorthands.argument_element(0),
                index=pool("class", shorthands.argument_element(1)),
                name=shorthands.argument_element(1),
            ),
        ),
    )
    method("newarray", shorthands.int, None, emit("newarray", atype=shorthands.argument()))
    method(
        "multianewarray",
        builder.tuple(shorthands.str, shorthands.int),
        None,
        builder.sequence(
            builder.if_only(
                builder.if_else(
                    shorthands.lt(shorthands.argument_element(1), shorthands.n(1)),
                    library.true(),
                    shorthands.gt(shorthands.argument_element(1), shorthands.n(255)),
                ),
                library.panic(
                    builder.string("multianewarray: "),
                    builder.to_string(shorthands.argument_element(1)),
                    builder.string(" dimensions (1 to 255)"),
                ),
            ),
            emit(
                "multi",
                index=pool("class", shorthands.argument_element(0)),
                name=shorthands.argument_element(0),
                dims=shorthands.argument_element(1),
            ),
        ),
    )
    method(
        "jump",
        builder.tuple(shorthands.int, shorthands.int),
        None,
        builder.sequence(
            builder.if_only(
                builder.equal(shorthands.argument_element(0), shorthands.n(OP["jsr"])),
                library.panic(builder.string("jsr is not supported")),
            ),
            family(
                shorthands.argument_element(0),
                ["goto", *[name for name, opcode, _ in opcodes.OPCODES if opcode in asm_tables.CONDITIONAL_JUMPS]],
                "a jump opcode",
            ),
            emit("jump", opcode=shorthands.argument_element(0), target=shorthands.argument_element(1)),
        ),
    )
    method(
        "tableswitch",
        library.record_type("tswitch_args"),
        None,
        builder.sequence(
            builder.let(
                "arg", builder.module_builder.as_(builder.use("arg"), library.body_record_type("tswitch_args"))
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        shorthands.length(shorthands.argument("targets")),
                        shorthands.add(
                            shorthands.sub(shorthands.argument("high"), shorthands.argument("low")), shorthands.n(1)
                        ),
                    )
                ),
                library.panic(builder.string("tableswitch: the targets must be one per value from low to high")),
            ),
            emit(
                "tswitch",
                default=shorthands.argument("default"),
                low=shorthands.argument("low"),
                high=shorthands.argument("high"),
                targets=shorthands.argument("targets"),
            ),
        ),
    )
    method(
        "lookupswitch",
        library.record_type("lswitch_args"),
        None,
        builder.sequence(
            builder.let(
                "arg", builder.module_builder.as_(builder.use("arg"), library.body_record_type("lswitch_args"))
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
                "__lm",
                "__k",
                shorthands.sub(shorthands.length(shorthands.argument("matches")), shorthands.n(1)),
                builder.if_only(
                    shorthands.greater_equal(
                        shorthands.get(shorthands.argument("matches"), builder.use("__k")),
                        shorthands.get(
                            shorthands.argument("matches"), shorthands.add(builder.use("__k"), shorthands.n(1))
                        ),
                    ),
                    library.panic(builder.string("lookupswitch: the matches must be strictly increasing")),
                ),
            ),
            emit(
                "lswitch",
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
    for name, field in [("name", "name"), ("desc", "desc")]:
        method(name, builder.tuple(), shorthands.str, builder.sequence(builder.return_(shorthands.inner(field))))
    method("flags", builder.tuple(), shorthands.int, builder.sequence(builder.return_(shorthands.inner("flags"))))
    method(
        "throws_list",
        builder.tuple(),
        builder.list_type(shorthands.str),
        builder.sequence(builder.return_(shorthands.inner("throws"))),
    )
    method(
        "insn_count",
        builder.tuple(),
        shorthands.int,
        builder.sequence(builder.return_(shorthands.length(shorthands.inner("insns")))),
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
            shorthands.gt(value, shorthands.n(maximum)),
            fail(
                builder.string(what),
                builder.string(" "),
                builder.to_string(value),
                builder.string(" exceeds "),
                builder.string(str(maximum)),
            ),
        )

    def payload_field(*path):
        return builder.field(builder.use("__x"), *path)

    # the Code attribute body: layout, bytes, frames
    layout = builder.use("__lay")
    method(
        "code",
        builder.tuple(),
        shorthands.class_file_signature_type("AttributeCode"),
        builder.sequence(
            builder.let("__pool", shorthands.inner("pool")),
            builder.if_only(
                builder.equal(shorthands.length(shorthands.inner("insns")), shorthands.n(0)),
                library.panic(builder.string("a method without instructions")),
            ),
            builder.let(
                "__lay",
                library.call(
                    "layout", shorthands.inner("insns"), shorthands.get(shorthands.inner("nlabels"), shorthands.n(0))
                ),
            ),
            library.call(
                "check_labels",
                library.make(
                    "check_args",
                    entry("insns", shorthands.inner("insns")),
                    entry("lay", builder.use("__lay")),
                    entry("handlers", shorthands.inner("handlers")),
                    entry("nlabels", shorthands.get(shorthands.inner("nlabels"), shorthands.n(0))),
                ),
            ),
            limit(shorthands.get(builder.field(layout, "size"), shorthands.n(0)), "the code length"),
            limit(shorthands.length(shorthands.inner("handlers")), "the exception table length"),
            builder.foreach(
                shorthands.inner("insns"),
                "__insn",
                shorthands.match(
                    builder.use("__insn"),
                    "__x",
                    [
                        ("local", limit(payload_field("index"), "local index")),
                        (
                            "iinc",
                            builder.sequence(
                                limit(payload_field("index"), "local index"),
                                builder.if_only(
                                    builder.if_else(
                                        shorthands.lt(payload_field("delta"), shorthands.n(-32768)),
                                        library.true(),
                                        shorthands.gt(payload_field("delta"), shorthands.n(32767)),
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
                library.call("emit", shorthands.inner("insns"), builder.use("__lay"), shorthands.inner("sigs")),
            ),
            builder.let("__stats", builder.list_new(shorthands.int, shorthands.n(0), shorthands.n(0))),
            builder.let(
                "__flow",
                library.call(
                    "analyze",
                    library.make(
                        "analyze_args",
                        entry("insns", shorthands.inner("insns")),
                        entry("lay", builder.use("__lay")),
                        entry("handlers", shorthands.inner("handlers")),
                        entry("desc", shorthands.inner("desc")),
                        entry(
                            "is_static",
                            builder.equal(
                                shorthands.bitwise_and(
                                    shorthands.inner("flags"), shorthands.n(asm_tables.ACCESS["static"])
                                ),
                                shorthands.n(8),
                            ),
                        ),
                        entry("is_init", builder.equal(shorthands.inner("name"), builder.string("<init>"))),
                        entry("cls_name", shorthands.inner("cls_name")),
                        entry("stats", builder.use("__stats")),
                        entry("supers", shorthands.inner("supers")),
                        entry("sigs", shorthands.inner("sigs")),
                    ),
                ),
            ),
            limit(shorthands.get(builder.use("__stats"), shorthands.n(0)), "max_stack"),
            limit(shorthands.get(builder.use("__stats"), shorthands.n(1)), "max_locals"),
            builder.let(
                "__frames",
                library.call(
                    "frames_of",
                    builder.use("__flow"),
                    builder.use("__lay"),
                    shorthands.inner("insns"),
                    builder.use("__pool"),
                ),
            ),
            builder.let("__attrs", builder.list_new(shorthands.class_file_type("Attribute"))),
            builder.if_only(
                shorthands.gt(shorthands.length(builder.use("__frames")), shorthands.n(0)),
                builder.push(
                    builder.use("__attrs"),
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
            builder.let("__k", shorthands.n(0)),
            builder.foreach(
                shorthands.inner("insns"),
                "__insn",
                builder.sequence(
                    shorthands.match(
                        builder.use("__insn"),
                        "__x",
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
                                                    shorthands.get(builder.field(layout, "offsets"), builder.use("__k"))
                                                ),
                                            ),
                                            entry(
                                                "line_number",
                                                shorthands.ushort_of(builder.field(builder.use("__x"), "line")),
                                            ),
                                        ),
                                        shorthands.class_file_type("LineNumber"),
                                    ),
                                ),
                            )
                        ],
                        builder.sequence(),
                    ),
                    builder.increment(builder.use("__k")),
                ),
            ),
            limit(shorthands.length(builder.use("__lines")), "the line number table length"),
            builder.if_only(
                shorthands.gt(shorthands.length(builder.use("__lines")), shorthands.n(0)),
                builder.push(
                    builder.use("__attrs"),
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
                "__h",
                builder.push(
                    builder.use("__handlers"),
                    builder.module_builder.as_(
                        builder.record(
                            entry(
                                "start_pc",
                                shorthands.ushort_of(
                                    shorthands.get(
                                        builder.field(layout, "label_pos"), builder.field(builder.use("__h"), "start")
                                    )
                                ),
                            ),
                            entry(
                                "end_pc",
                                shorthands.ushort_of(
                                    shorthands.get(
                                        builder.field(layout, "label_pos"), builder.field(builder.use("__h"), "end")
                                    )
                                ),
                            ),
                            entry(
                                "handler_pc",
                                shorthands.ushort_of(
                                    shorthands.get(
                                        builder.field(layout, "label_pos"), builder.field(builder.use("__h"), "handler")
                                    )
                                ),
                            ),
                            entry(
                                "catch_type",
                                shorthands.ushort_of(
                                    builder.match_of(
                                        builder.field(builder.use("__h"), "catch"),
                                        "__c",
                                        None,
                                        entry("some", pool("class", builder.use("__c"))),
                                        entry("none", shorthands.n(0)),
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
                            "max_stack", shorthands.ushort_of(shorthands.get(builder.use("__stats"), shorthands.n(0)))
                        ),
                        entry(
                            "max_locals", shorthands.ushort_of(shorthands.get(builder.use("__stats"), shorthands.n(1)))
                        ),
                        entry("code", builder.use("__code")),
                        entry("exception_table", builder.use("__handlers")),
                        entry("attributes", builder.use("__attrs")),
                    ),
                    shorthands.class_file_type("AttributeCode"),
                )
            ),
        ),
        library.record_type("error"),
    )


def class_object(builder, library, shorthands, top):
    method_type = builder.field(builder.use("ob_method"), "type")
    signatures_type = builder.map_type(shorthands.str, library.record_type("sig"))
    inner_type = builder.record(
        entry("name", shorthands.str),
        entry("super_name", shorthands.str),
        entry("interfaces", builder.list_type(shorthands.str)),
        entry("flags", shorthands.int),
        entry("major", shorthands.int),
        entry("supers", builder.map_type(shorthands.str, shorthands.str)),
        entry("sigs", signatures_type),
        entry("pool", library.record_type("pstate")),
        entry("fields", builder.list_type(library.record_type("fdef"))),
        entry("methods", builder.list_type(method_type)),
        entry("bsms", builder.list_type(library.record_type("bsm_entry"))),
        entry("bsm_keys", builder.map_type(shorthands.str, shorthands.int_box)),
        entry("source", builder.list_type(shorthands.str)),
        entry("permitted", builder.list_type(shorthands.str)),
    )
    top.append(builder.let("ob_cls", builder.define_object(builder.use("definer"), QUALIFIER + ".class")))
    top.append(builder.object_implementation(builder.use("ob_cls"), inner_type))

    def method(name, argument_type, return_type, body_, exception=None):
        return_option = builder.option_type_some(return_type) if return_type is not None else builder.option_type_none()
        exception_type = (
            builder.module_builder.option_none_type()
            if exception is None
            else builder.module_builder.option_some_type(exception)
        )
        top.append(
            builder.method_implementation(
                builder.use("ob_cls"), name, argument_type, return_option, exception_type, builder.stage(body_)
            )
        )

    method(
        "field",
        library.record_type("member_args"),
        None,
        builder.sequence(
            builder.let("arg", builder.module_builder.as_(builder.use("arg"), library.body_record_type("member_args"))),
            builder.push(
                shorthands.inner("fields"),
                library.make(
                    "fdef",
                    entry("name", shorthands.argument("name")),
                    entry("desc", shorthands.argument("desc")),
                    entry("flags", shorthands.argument("flags")),
                ),
            ),
        ),
    )
    method(
        "method",
        library.record_type("member_args"),
        method_type,
        builder.sequence(
            builder.let("arg", builder.module_builder.as_(builder.use("arg"), library.body_record_type("member_args"))),
            builder.let(
                "__m",
                builder.call(
                    builder.lower(builder.field(builder.use("ob_method"), "new")),
                    builder.record(
                        entry("name", shorthands.argument("name")),
                        entry("desc", shorthands.argument("desc")),
                        entry("flags", shorthands.argument("flags")),
                        entry("insns", builder.list_new(builder.lower(library.union_type("ainsn")))),
                        entry("nlabels", builder.list_new(shorthands.int, shorthands.n(0))),
                        entry("handlers", builder.list_new(library.body_record_type("handler"))),
                        entry("throws", builder.list_new(shorthands.str)),
                        entry("pool", shorthands.inner("pool")),
                        entry("cls_name", shorthands.inner("name")),
                        entry("supers", shorthands.inner("supers")),
                        entry("sigs", shorthands.inner("sigs")),
                        entry("bsms", shorthands.inner("bsms")),
                        entry("bsm_keys", shorthands.inner("bsm_keys")),
                    ),
                ),
            ),
            builder.push(shorthands.inner("methods"), builder.use("__m")),
            builder.return_(builder.use("__m")),
        ),
    )
    # the source file name: a list of at most one (the inner record's fields are set as places)
    method("source", shorthands.str, None, builder.push(shorthands.inner("source"), shorthands.argument()))
    method("permitted", shorthands.str, None, builder.push(shorthands.inner("permitted"), shorthands.argument()))
    # the slots the pool occupies (its count in the class file is one more)
    method(
        "pool_slots",
        builder.tuple(),
        shorthands.int,
        builder.sequence(
            builder.return_(
                shorthands.sub(
                    shorthands.get(builder.field(shorthands.inner("pool"), "slots"), shorthands.n(0)), shorthands.n(1)
                )
            )
        ),
    )

    def pool(name, *arguments):
        return library.call("p_" + name, builder.use("__pool"), *arguments)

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
            shorthands.gt(value, shorthands.n(maximum)),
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
                "__nm",
                builder.push(builder.use(label), shorthands.ushort_of(pool("class", builder.use("__nm")))),
            ),
        ]

    method(
        "bytes",
        builder.tuple(),
        shorthands.bytes,
        builder.sequence(
            builder.let("__pool", shorthands.inner("pool")),
            *[
                builder.let("__an" + str(index), pool("utf8", builder.string(name)))
                for index, name in enumerate(ATTRIBUTE_NAMES)
            ],
            limit(shorthands.length(shorthands.inner("methods")), "the method count"),
            limit(shorthands.length(shorthands.inner("fields")), "the field count"),
            limit(shorthands.length(shorthands.inner("interfaces")), "the interface count"),
            builder.let("__methods", builder.list_new(shorthands.class_file_type("Member"))),
            builder.foreach(
                shorthands.inner("methods"),
                "__m",
                builder.sequence(
                    builder.let("__attrs", builder.list_new(shorthands.class_file_type("Attribute"))),
                    builder.let("__mflags", builder.call_method(builder.use("__m"), "flags", builder.tuple())),
                    builder.let("__mname", builder.call_method(builder.use("__m"), "name", builder.tuple())),
                    builder.let("__mdesc", builder.call_method(builder.use("__m"), "desc", builder.tuple())),
                    builder.let(
                        "__pslots",
                        shorthands.add(
                            library.call(
                                "arg_slots",
                                library.call("method_sig", shorthands.inner("sigs"), builder.use("__mdesc")),
                            ),
                            builder.if_else(
                                builder.equal(
                                    shorthands.bitwise_and(
                                        builder.use("__mflags"), shorthands.n(asm_tables.ACCESS["static"])
                                    ),
                                    shorthands.n(0),
                                ),
                                shorthands.n(1),
                                shorthands.n(0),
                            ),
                        ),
                    ),
                    builder.if_only(
                        shorthands.gt(builder.use("__pslots"), shorthands.n(255)),
                        fail(
                            builder.string("method "),
                            builder.use("__mname"),
                            builder.string(" takes "),
                            builder.to_string(builder.use("__pslots")),
                            builder.string(" parameter slots, more than 255"),
                        ),
                    ),
                    # an abstract (or native) method has no code
                    builder.if_else(
                        builder.equal(
                            shorthands.bitwise_and(
                                builder.use("__mflags"),
                                shorthands.n(asm_tables.ACCESS["abstract"] | asm_tables.ACCESS["native"]),
                            ),
                            shorthands.n(0),
                        ),
                        builder.sequence(
                            builder.let("__code", builder.call_method(builder.use("__m"), "code", builder.tuple())),
                            builder.push(
                                builder.use("__attrs"),
                                _attribute(builder, library, shorthands, "Code", builder.use("__code")),
                            ),
                        ),
                        builder.if_only(
                            shorthands.gt(
                                builder.call_method(builder.use("__m"), "insn_count", builder.tuple()), shorthands.n(0)
                            ),
                            library.panic(
                                builder.string("the abstract or native method "),
                                builder.use("__mname"),
                                builder.string(" has instructions"),
                            ),
                        ),
                    ),
                    builder.let("__throws", builder.call_method(builder.use("__m"), "throws_list", builder.tuple())),
                    builder.if_only(
                        shorthands.gt(shorthands.length(builder.use("__throws")), shorthands.n(0)),
                        builder.sequence(
                            *class_index_list("__tl", builder.use("__throws")),
                            builder.push(
                                builder.use("__attrs"),
                                _attribute(
                                    builder,
                                    library,
                                    shorthands,
                                    "Exceptions",
                                    builder.module_builder.as_(
                                        builder.record(entry("exceptions", builder.use("__tl"))),
                                        shorthands.class_file_type("Exceptions"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.push(
                        builder.use("__methods"),
                        member(
                            builder.use("__mname"),
                            builder.use("__mdesc"),
                            builder.use("__mflags"),
                            builder.use("__attrs"),
                        ),
                    ),
                ),
            ),
            builder.let("__fields", builder.list_new(shorthands.class_file_type("Member"))),
            builder.foreach(
                shorthands.inner("fields"),
                "__fd",
                builder.push(
                    builder.use("__fields"),
                    member(
                        builder.field(builder.use("__fd"), "name"),
                        builder.field(builder.use("__fd"), "desc"),
                        builder.field(builder.use("__fd"), "flags"),
                        builder.list_new(shorthands.class_file_type("Attribute")),
                    ),
                ),
            ),
            builder.let("__cattrs", builder.list_new(shorthands.class_file_type("Attribute"))),
            builder.if_only(
                shorthands.gt(shorthands.length(shorthands.inner("bsms")), shorthands.n(0)),
                builder.sequence(
                    builder.let("__bl", builder.list_new(shorthands.class_file_type("BootstrapMethod"))),
                    builder.foreach(
                        shorthands.inner("bsms"),
                        "__b",
                        builder.sequence(
                            builder.let("__bargs", builder.list_new(shorthands.ushort)),
                            builder.foreach(
                                builder.field(builder.use("__b"), "args"),
                                "__ba",
                                builder.push(builder.use("__bargs"), shorthands.ushort_of(builder.use("__ba"))),
                            ),
                            builder.push(
                                builder.use("__bl"),
                                builder.module_builder.as_(
                                    builder.record(
                                        entry(
                                            "method_reference",
                                            shorthands.ushort_of(builder.field(builder.use("__b"), "handle")),
                                        ),
                                        entry("arguments", builder.use("__bargs")),
                                    ),
                                    shorthands.class_file_type("BootstrapMethod"),
                                ),
                            ),
                        ),
                    ),
                    builder.push(
                        builder.use("__cattrs"),
                        _attribute(
                            builder,
                            library,
                            shorthands,
                            "BootstrapMethods",
                            builder.module_builder.as_(
                                builder.record(entry("methods", builder.use("__bl"))),
                                shorthands.class_file_type("BootstrapMethods"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                shorthands.inner("source"),
                "__src",
                builder.push(
                    builder.use("__cattrs"),
                    _attribute(
                        builder,
                        library,
                        shorthands,
                        "SourceFile",
                        builder.module_builder.as_(
                            builder.record(
                                entry("sourcefile_index", shorthands.ushort_of(pool("utf8", builder.use("__src"))))
                            ),
                            shorthands.class_file_type("SourceFile"),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                shorthands.gt(shorthands.length(shorthands.inner("permitted")), shorthands.n(0)),
                builder.sequence(
                    *class_index_list("__pl", shorthands.inner("permitted")),
                    builder.push(
                        builder.use("__cattrs"),
                        _attribute(
                            builder,
                            library,
                            shorthands,
                            "PermittedSubclasses",
                            builder.module_builder.as_(
                                builder.record(entry("classes", builder.use("__pl"))),
                                shorthands.class_file_type("PermittedSubclasses"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("__this", pool("class", shorthands.inner("name"))),
            builder.let("__super", pool("class", shorthands.inner("super_name"))),
            *class_index_list("__ifaces", shorthands.inner("interfaces")),
            limit(
                shorthands.sub(
                    shorthands.get(builder.field(builder.use("__pool"), "slots"), shorthands.n(0)), shorthands.n(1)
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
                                entry("minor", shorthands.ushort_of(shorthands.n(0))),
                                entry("major", shorthands.ushort_of(shorthands.inner("major"))),
                                entry("constant_pool", builder.field(builder.use("__pool"), "entries")),
                                entry("access_flags", shorthands.ushort_of(shorthands.inner("flags"))),
                                entry("this_class", shorthands.ushort_of(builder.use("__this"))),
                                entry("super_class", shorthands.ushort_of(builder.use("__super"))),
                                entry("interfaces", builder.use("__ifaces")),
                                entry("fields", builder.use("__fields")),
                                entry("methods", builder.use("__methods")),
                                entry("attributes", builder.use("__cattrs")),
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
        library.record_type("class_args"),
        builder.field(builder.use("ob_cls"), "type"),
        builder.sequence(
            builder.if_only(
                shorthands.lt(shorthands.argument("major"), shorthands.n(50)),
                library.panic(
                    builder.string("class version "),
                    builder.to_string(shorthands.argument("major")),
                    builder.string(" is below 50 (unsupported)"),
                ),
            ),
            builder.return_(
                builder.call(
                    builder.lower(builder.field(builder.use("ob_cls"), "new")),
                    builder.record(
                        entry("name", shorthands.argument("name")),
                        entry("super_name", shorthands.argument("super_name")),
                        entry("interfaces", shorthands.argument("interfaces")),
                        entry("flags", shorthands.argument("flags")),
                        entry("major", shorthands.argument("major")),
                        entry("supers", shorthands.argument("supers")),
                        entry("sigs", builder.map_new(shorthands.str, library.body_record_type("sig"))),
                        entry("pool", pool_new(builder, library, shorthands)),
                        entry("fields", builder.list_new(library.body_record_type("fdef"))),
                        entry(
                            "methods", builder.list_new(builder.lower(builder.field(builder.use("ob_method"), "type")))
                        ),
                        entry("bsms", builder.list_new(library.body_record_type("bsm_entry"))),
                        entry("bsm_keys", builder.map_new(shorthands.str, shorthands.int_box)),
                        entry("source", builder.list_new(shorthands.str)),
                        entry("permitted", builder.list_new(shorthands.str)),
                    ),
                )
            ),
        ),
    )
    for kind, fields in CONSTANT_KINDS.items():
        if kind == "handle":
            library.define_function(
                top,
                "c_handle",
                library.record_type("handle_args"),
                library.union_type("const"),
                builder.sequence(
                    builder.return_(
                        library.union_value(
                            "const",
                            "handle",
                            library.make("c_handle", *[entry(name, shorthands.argument(name)) for name, _ in fields]),
                        )
                    )
                ),
            )
            continue
        ((field_name, field_type),) = fields
        library.define_function(
            top,
            "c_" + kind,
            shorthands.ty(field_type),
            library.union_type("const"),
            builder.sequence(
                builder.return_(
                    library.union_value("const", kind, library.make("c_" + kind, entry(field_name, builder.use("arg"))))
                )
            ),
        )


def module(builder):
    top = [
        builder.let("class_file", builder.import_local("class_file", classfile.FILE)),
        builder.let("inarybay_dynamic", builder.import_local("inarybay_dynamic", inarybay_dynamic.FILE)),
        builder.let("definer", builder.define()),
        builder.option_type_let(),
    ]
    library = Library(builder, QUALIFIER, "jvm_asm")
    shorthands = A(builder, library)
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
    constants = ["c_int", "c_long", "c_float", "c_double", "c_string", "c_class", "c_mtype", "c_handle"]
    argument_types = [
        "class_args",
        "member_args",
        "indy_args",
        "tswitch_args",
        "lswitch_args",
        "handle_args",
        "handler",
    ]
    top.append(
        builder.return_(
            builder.record(
                entry("class_new", builder.use("class_new")),
                *[entry(name, builder.use(name)) for name in constants],
                entry(
                    "ops", builder.record(*[entry(name, builder.int_of(opcode)) for name, opcode, _ in opcodes.OPCODES])
                ),
                entry(
                    "access",
                    builder.record(*[entry(key, builder.int_of(value)) for key, value in asm_tables.ACCESS.items()]),
                ),
                entry(
                    "handle_kinds",
                    builder.record(
                        *[entry(key, builder.int_of(value)) for key, value in asm_tables.HANDLE_KINDS.items()]
                    ),
                ),
                entry(
                    "array_types",
                    builder.record(
                        *[entry(key, builder.int_of(value)) for key, value in asm_tables.ARRAY_TYPES.items()]
                    ),
                ),
                entry("class_type", builder.field(builder.use("ob_cls"), "type")),
                entry("method_type", builder.field(builder.use("ob_method"), "type")),
                entry("const_type", library.union_type("const")),
                entry("error_type", library.record_type("error")),
                *[entry(name + "_type", library.record_type(name)) for name in argument_types],
            )
        )
    )
    return top
