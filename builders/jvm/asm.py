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
QUAL = "jvm_asm"

VT_UNITS = ["top", "int", "float", "long", "double", "null", "uninit_this"]
AI_KINDS = {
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
CONST_KINDS = {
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
ATTR_NAMES = [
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

POOL_FNS = [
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
    "p_method_ref",
    "p_handle",
    "p_indy",
    "p_const",
]
FUNCTIONS = [
    *POOL_FNS,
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

_counter = iter(range(1, 1000000))


def _k():
    return str(next(_counter))


class A:
    """Shorthands over the builder for this module: types, the union values and the imported class file library."""

    def __init__(self, builder, L):
        self.builder = builder
        self.L = L
        self.int = L.int_type()
        self.long = L.long_type()
        self.str = L.string_type()
        self.bool = L.bool_type()
        self.ub = L.ubyte_type()
        self.us = builder.module_builder.builtin("types", "ushort")
        self.ui = builder.module_builder.builtin("types", "uint")
        self.ul = builder.module_builder.builtin("types", "ulong")
        self.bytes = L.ubytes_type()
        self.ints = builder.list_type(self.int)
        # map values are boxed
        self.int_box = builder.module_builder.types_int_box()

    def ty(self, name):
        """A field type by its short name (signatures, module level)."""
        if name == "vt":
            return self.L.union_type("vt")
        if name == "ints":
            return self.ints
        return {
            "int": self.int,
            "long": self.long,
            "str": self.str,
            "bool": self.bool,
            "uint": self.ui,
            "ulong": self.ul,
        }[name]

    def n(self, x):
        return self.builder.int_of(x)

    def us_of(self, x):
        return self.builder.call_method(x, "wrap", self.us)

    def ub_of(self, x):
        return self.builder.call_method(x, "wrap", self.ub)

    def cf(self, *fs):
        """A member of the class file library, lowered into a body."""
        return self.builder.lower(self.builder.field(self.builder.use("cf"), *fs))

    def cf_t(self, name):
        return self.cf("types", name)

    def cf_sig(self, name):
        """A type of the class file library in a signature (module level: not lowered)."""
        return self.builder.field(self.builder.use("cf"), "types", name)

    def ctor(self, union, variant, payload):
        return self.builder.call(self.cf("constructors", union + "_" + variant), payload)

    def vt(self, tag, **fields):
        """A verification type value."""
        L = self.L
        if tag in VT_UNITS:
            return L.union_value("vt", tag, L.make("vt_unit"))
        return L.union_value("vt", tag, L.make("vt_" + tag, *[entry(k, v) for k, v in fields.items()]))

    def ai(self, kind, **fields):
        """An assembler instruction value."""
        L = self.L
        return L.union_value("ainsn", kind, L.make("ai_" + kind, *[entry(k, v) for k, v in fields.items()]))

    def is_tag(self, value, union, tag):
        """Whether the union value `value` is the variant `tag`."""
        builder, L = self.builder, self.L
        return builder.module_builder.match_of(
            value, builder.string("__it" + _k()), [(builder.string(tag), L.true())], L.false()
        )

    def match(self, value, key, arms, fallback):
        builder = self.builder
        return builder.module_builder.match_of(
            value, builder.string(key), [(builder.string(tag), expr) for tag, expr in arms], fallback
        )

    def get(self, list_, i):
        return self.builder.call_method(list_, "get", i)

    def set_at(self, list_, i, v):
        return self.builder.call_method(list_, "set", self.builder.tuple(i, v))

    def length(self, list_):
        return self.builder.field(list_, "len")

    def add(self, a, b):
        return self.builder.module_builder.operator_add(a, b)

    def sub(self, a, b):
        return self.builder.module_builder.operator_sub(a, b)

    def mul(self, a, b):
        return self.builder.module_builder.operator_mul(a, b)

    def lt(self, a, b):
        return self.builder.module_builder.operator_lt(a, b)

    def gt(self, a, b):
        return self.builder.module_builder.operator_gt(a, b)

    def ge(self, a, b):
        return self.builder.module_builder.operator_ge(a, b)

    def le(self, a, b):
        return self.builder.module_builder.operator_le(a, b)

    def band(self, a, b):
        return self.builder.module_builder.operator_and(a, b)

    def shr(self, a, b):
        return self.builder.module_builder.operator_ushr(a, b)

    def rem(self, a, b):
        return self.builder.module_builder.operator_mod(a, b)

    def set(self, place, v):
        return self.builder.module_builder.set(place, v)

    def argn(self, i):
        return self.L.argument_element(i)

    def arg(self, *fs):
        return self.L.argument(*fs)

    def inner(self, *fs):
        return self.builder.field(self.builder.use("inner"), *fs)

    def stat_max(self, stats, index, v):
        """`stats[index] = max(stats[index], v)` (stats: [max_stack, max_locals])."""
        return self.builder.if_only(self.gt(v, self.get(stats, self.n(index))), self.set_at(stats, self.n(index), v))

    def height(self, f):
        return self.get(self.builder.field(f, "hd"), self.n(0))

    def depth(self, f):
        return self.get(self.builder.field(f, "hd"), self.n(1))

    def set_height(self, f, v):
        return self.set_at(self.builder.field(f, "hd"), self.n(0), v)

    def set_depth(self, f, v):
        return self.set_at(self.builder.field(f, "hd"), self.n(1), v)

    def pad(self, pos):
        """The padding to a 4-byte boundary at `pos`."""
        return self.rem(self.sub(self.n(4), self.rem(pos, self.n(4))), self.n(4))


# --- records and unions ---


def records(builder, L, a, top):
    L.record(top, "vt_unit")
    L.implement(top, "vt_unit")
    L.record(top, "vt_uninit")
    L.implement(top, "vt_uninit", entry("offset", a.int), entry("name", a.str))
    L.record(top, "vt_object")
    L.implement(top, "vt_object", entry("name", a.str))
    L.union(top, "vt")
    for tag in VT_UNITS:
        L.variant(top, "vt", tag, "vt_unit")
    L.variant(top, "vt", "uninit", "vt_uninit")
    L.variant(top, "vt", "object", "vt_object")
    for kind, fields in AI_KINDS.items():
        L.record(top, "ai_" + kind)
        L.implement(top, "ai_" + kind, *[entry(name, a.ty(t)) for name, t in fields])
    L.union(top, "ainsn")
    for kind in AI_KINDS:
        L.variant(top, "ainsn", kind, "ai_" + kind)
    for kind, fields in CONST_KINDS.items():
        L.record(top, "c_" + kind)
        L.implement(top, "c_" + kind, *[entry(name, a.ty(t)) for name, t in fields])
    L.union(top, "const")
    for kind in CONST_KINDS:
        L.variant(top, "const", kind, "c_" + kind)
    vts = builder.list_type(L.union_type("vt"))
    L.record(top, "frame")
    L.implement(top, "frame", entry("locals", vts), entry("stack", vts), entry("hd", a.ints))
    L.record(top, "sig")
    L.implement(top, "sig", entry("args", vts), entry("ret", L.option_type(L.union_type("vt"))))
    L.record(top, "parsed")
    L.implement(top, "parsed", entry("t", L.union_type("vt")), entry("next", a.int))
    L.record(top, "handler")
    L.implement(
        top,
        "handler",
        entry("start", a.int),
        entry("end", a.int),
        entry("handler", a.int),
        entry("catch", L.option_type(a.str)),
    )
    L.record(top, "fdef")
    L.implement(top, "fdef", entry("name", a.str), entry("desc", a.str), entry("flags", a.int))
    L.record(top, "bsm_entry")
    L.implement(top, "bsm_entry", entry("handle", a.int), entry("args", a.ints))
    L.record(top, "error")
    L.implement(top, "error", entry("message", a.str))
    L.record(top, "layout")
    L.implement(
        top,
        "layout",
        entry("offsets", a.ints),
        entry("label_pos", a.ints),
        entry("label_index", a.ints),
        entry("wide", builder.list_type(a.bool)),
        entry("size", a.ints),
    )
    L.record(top, "flow")
    L.implement(
        top,
        "flow",
        entry("frames", builder.list_type(L.record_type("frame"))),
        entry("has", builder.list_type(a.bool)),
        entry("targets", builder.list_type(a.bool)),
    )
    L.record(top, "pstate")
    L.implement(
        top,
        "pstate",
        entry("entries", builder.list_type(builder.field(builder.use("cf"), "types", "CpEntry"))),
        entry("keys", builder.map_type(a.str, a.int_box)),
        entry("slots", a.ints),
    )
    L.record(top, "class_args")
    L.implement(
        top,
        "class_args",
        entry("name", a.str),
        entry("super_name", a.str),
        entry("interfaces", builder.list_type(a.str)),
        entry("flags", a.int),
        entry("major", a.int),
        entry("supers", builder.map_type(a.str, a.str)),
    )
    L.record(top, "member_args")
    L.implement(top, "member_args", entry("name", a.str), entry("desc", a.str), entry("flags", a.int))
    L.record(top, "indy_args")
    L.implement(
        top,
        "indy_args",
        entry("name", a.str),
        entry("desc", a.str),
        entry("handle", L.union_type("const")),
        entry("args", builder.list_type(L.union_type("const"))),
    )
    L.record(top, "tswitch_args")
    L.implement(
        top,
        "tswitch_args",
        entry("default", a.int),
        entry("low", a.int),
        entry("high", a.int),
        entry("targets", a.ints),
    )
    L.record(top, "lswitch_args")
    L.implement(top, "lswitch_args", entry("default", a.int), entry("matches", a.ints), entry("targets", a.ints))
    L.record(top, "handle_args")
    L.implement(
        top,
        "handle_args",
        entry("kind", a.int),
        entry("owner", a.str),
        entry("name", a.str),
        entry("desc", a.str),
        entry("itf", a.bool),
    )
    L.record(top, "analyze_args")
    L.implement(
        top,
        "analyze_args",
        entry("insns", builder.list_type(L.union_type("ainsn"))),
        entry("lay", L.record_type("layout")),
        entry("handlers", builder.list_type(L.record_type("handler"))),
        entry("desc", a.str),
        entry("is_static", a.bool),
        entry("is_init", a.bool),
        entry("cls_name", a.str),
        entry("stats", a.ints),
        entry("supers", builder.map_type(a.str, a.str)),
        entry("sigs", builder.map_type(a.str, L.record_type("sig"))),
    )
    L.record(top, "effect_args")
    L.implement(
        top,
        "effect_args",
        entry("f", L.record_type("frame")),
        entry("insn", L.union_type("ainsn")),
        entry("offset", a.int),
        entry("cls_name", a.str),
        entry("stats", a.ints),
        entry("sigs", builder.map_type(a.str, L.record_type("sig"))),
    )
    L.record(top, "check_args")
    L.implement(
        top,
        "check_args",
        entry("insns", builder.list_type(L.union_type("ainsn"))),
        entry("lay", L.record_type("layout")),
        entry("handlers", builder.list_type(L.record_type("handler"))),
        entry("nlabels", a.int),
    )


# --- the constant pool: functions over `pstate` ---


def pool_functions(builder, L, a, top):
    """`pstate {entries, keys, slots: [next]}` interns constant pool entries by a canonical key; a `Long` or `Double`
    takes two slots. `p_<kind>((st, ...))` -> the entry's index."""
    pst = L.record_type("pstate")
    st = a.argn(0)
    L.define_function(
        top,
        "p_intern",
        builder.tuple(pst, a.str, a.cf_sig("CpEntry"), a.int),
        a.int,
        body(
            builder,
            builder.if_only(
                builder.call_method(builder.field(st, "keys"), "has", a.argn(1)),
                return_method(
                    builder,
                    builder.module_builder.as_(builder.call_method(builder.field(st, "keys"), "get", a.argn(1)), a.int),
                ),
            ),
            builder.let("__index", a.get(builder.field(st, "slots"), a.n(0))),
            builder.push(builder.field(st, "entries"), a.argn(2)),
            builder.call_method(
                builder.field(st, "keys"),
                "put",
                builder.tuple(a.argn(1), builder.module_builder.as_(builder.use("__index"), a.int_box)),
            ),
            a.set_at(builder.field(st, "slots"), a.n(0), a.add(builder.use("__index"), a.argn(3))),
            return_method(builder, builder.use("__index")),
        ),
    )

    def intern(key, entry, width):
        return L.call("p_intern", st, key, entry, a.n(width))

    def call(name, *args):
        return L.call(name, st, *args)

    L.define_function(
        top,
        "p_utf8",
        builder.tuple(pst, a.str),
        a.int,
        builder.sequence(
            builder.return_(
                intern(
                    builder.concatenate(builder.string("U:"), a.argn(1)),
                    a.ctor("CpEntry", "Utf8", builder.call(a.cf("mutf8_encode"), a.argn(1))),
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
        L.define_function(
            top,
            name,
            builder.tuple(pst, a.str),
            a.int,
            builder.sequence(
                builder.return_(
                    intern(
                        builder.concatenate(builder.string(prefix), a.argn(1)),
                        a.ctor("CpEntry", tag, a.us_of(call("p_utf8", a.argn(1)))),
                        1,
                    )
                )
            ),
        )
    for name, tag, prefix, t_, width in [
        ("p_int", "Integer", "I:", a.int, 1),
        ("p_long", "Long", "J:", a.long, 2),
        ("p_float", "Float", "F:", a.ui, 1),
        ("p_double", "Double", "D:", a.ul, 2),
    ]:
        L.define_function(
            top,
            name,
            builder.tuple(pst, t_),
            a.int,
            builder.sequence(
                builder.return_(
                    intern(
                        builder.concatenate(builder.string(prefix), builder.to_string(a.argn(1))),
                        a.ctor("CpEntry", tag, a.argn(1)),
                        width,
                    )
                )
            ),
        )
    L.define_function(
        top,
        "p_nat",
        builder.tuple(pst, a.str, a.str),
        a.int,
        builder.sequence(
            builder.return_(
                intern(
                    builder.concatenate(builder.string("N:"), a.argn(1), builder.string(":"), a.argn(2)),
                    a.ctor(
                        "CpEntry",
                        "NameAndType",
                        builder.module_builder.as_(
                            builder.record(
                                entry("name_index", a.us_of(call("p_utf8", a.argn(1)))),
                                entry("descriptor_index", a.us_of(call("p_utf8", a.argn(2)))),
                            ),
                            a.cf_t("NameAndType"),
                        ),
                    ),
                    1,
                )
            )
        ),
    )

    def member_ref(tag):
        return a.ctor(
            "CpEntry",
            tag,
            builder.module_builder.as_(
                builder.record(
                    entry("class_index", a.us_of(call("p_class", a.argn(1)))),
                    entry("name_and_type_index", a.us_of(call("p_nat", a.argn(2), a.argn(3)))),
                ),
                a.cf_t("MemberRef"),
            ),
        )

    L.define_function(
        top,
        "p_field_ref",
        builder.tuple(pst, a.str, a.str, a.str),
        a.int,
        builder.sequence(
            builder.return_(
                intern(
                    builder.concatenate(
                        builder.string("FR:"), a.argn(1), builder.string("."), a.argn(2), builder.string(":"), a.argn(3)
                    ),
                    member_ref("Fieldref"),
                    1,
                )
            )
        ),
    )
    L.define_function(
        top,
        "p_method_ref",
        builder.tuple(pst, a.str, a.str, a.str, a.bool),
        a.int,
        builder.sequence(
            builder.return_(
                builder.if_else(
                    a.argn(4),
                    intern(
                        builder.concatenate(
                            builder.string("IMR:"),
                            a.argn(1),
                            builder.string("."),
                            a.argn(2),
                            builder.string(":"),
                            a.argn(3),
                        ),
                        member_ref("InterfaceMethodref"),
                        1,
                    ),
                    intern(
                        builder.concatenate(
                            builder.string("MR:"),
                            a.argn(1),
                            builder.string("."),
                            a.argn(2),
                            builder.string(":"),
                            a.argn(3),
                        ),
                        member_ref("Methodref"),
                        1,
                    ),
                )
            )
        ),
    )

    def h(f):
        return builder.field(a.argn(1), f)

    L.define_function(
        top,
        "p_handle",
        builder.tuple(pst, L.record_type("handle_args")),
        a.int,
        builder.sequence(
            builder.let(
                "__itf",
                builder.if_else(
                    builder.equal(h("kind"), a.n(asm_tables.HANDLE_KINDS["invoke_interface"])), L.true(), h("itf")
                ),
            ),
            builder.return_(
                intern(
                    builder.concatenate(
                        builder.string("H:"),
                        builder.to_string(h("kind")),
                        builder.string(":"),
                        h("owner"),
                        builder.string("."),
                        h("name"),
                        builder.string(":"),
                        h("desc"),
                        builder.if_else(
                            builder.use("__itf"), builder.string_constant(":i"), builder.string_constant("")
                        ),
                    ),
                    a.ctor(
                        "CpEntry",
                        "MethodHandle",
                        builder.module_builder.as_(
                            builder.record(
                                entry("reference_kind", a.ub_of(h("kind"))),
                                entry(
                                    "reference_index",
                                    a.us_of(
                                        builder.if_else(
                                            a.le(h("kind"), a.n(4)),
                                            call("p_field_ref", h("owner"), h("name"), h("desc")),
                                            call(
                                                "p_method_ref", h("owner"), h("name"), h("desc"), builder.use("__itf")
                                            ),
                                        )
                                    ),
                                ),
                            ),
                            a.cf_t("MethodHandle"),
                        ),
                    ),
                    1,
                )
            ),
        ),
    )
    L.define_function(
        top,
        "p_indy",
        builder.tuple(pst, a.int, a.str, a.str),
        a.int,
        builder.sequence(
            builder.return_(
                intern(
                    builder.concatenate(
                        builder.string("ID:"),
                        builder.to_string(a.argn(1)),
                        builder.string(":"),
                        a.argn(2),
                        builder.string(":"),
                        a.argn(3),
                    ),
                    a.ctor(
                        "CpEntry",
                        "InvokeDynamic",
                        builder.module_builder.as_(
                            builder.record(
                                entry("bootstrap_method_attr_index", a.us_of(a.argn(1))),
                                entry("name_and_type_index", a.us_of(call("p_nat", a.argn(2), a.argn(3)))),
                            ),
                            a.cf_t("DynamicRef"),
                        ),
                    ),
                    1,
                )
            )
        ),
    )

    def c(f):
        return builder.field(builder.use("__c"), f)

    L.define_function(
        top,
        "p_const",
        builder.tuple(pst, L.union_type("const")),
        a.int,
        builder.sequence(
            builder.return_(
                a.match(
                    a.argn(1),
                    "__c",
                    [
                        ("int", call("p_int", c("v"))),
                        ("long", call("p_long", c("v"))),
                        ("float", call("p_float", c("bits"))),
                        ("double", call("p_double", c("bits"))),
                        ("string", call("p_string", c("v"))),
                        ("class", call("p_class", c("name"))),
                        ("mtype", call("p_method_type", c("desc"))),
                        (
                            "handle",
                            call(
                                "p_handle",
                                L.make(
                                    "handle_args",
                                    entry("kind", c("kind")),
                                    entry("owner", c("owner")),
                                    entry("name", c("name")),
                                    entry("desc", c("desc")),
                                    entry("itf", c("itf")),
                                ),
                            ),
                        ),
                    ],
                    None,
                )
            )
        ),
    )


def pool_new(builder, L, a):
    """A new pool (slot 1 is the first entry), in a body."""
    return L.make(
        "pstate",
        entry("entries", builder.list_new(a.cf_t("CpEntry"))),
        entry("keys", builder.map_new(a.str, a.int_box)),
        entry("slots", builder.list_new(a.int, a.n(1))),
    )


# --- helper functions: bytes, descriptors, verification types, frames ---


def helper_functions(builder, L, a, top):
    vt_t = L.union_type("vt")

    def byte_of(x):
        return a.ub_of(a.band(x, a.n(0xFF)))

    L.define_function(top, "put_u1", builder.tuple(a.bytes, a.int), None, builder.push(a.argn(0), byte_of(a.argn(1))))
    L.define_function(
        top,
        "put_u2",
        builder.tuple(a.bytes, a.int),
        None,
        builder.sequence(
            builder.push(a.argn(0), byte_of(a.shr(a.argn(1), a.n(8)))), builder.push(a.argn(0), byte_of(a.argn(1)))
        ),
    )
    L.define_function(
        top,
        "put_u4",
        builder.tuple(a.bytes, a.int),
        None,
        builder.sequence(
            *[builder.push(a.argn(0), byte_of(a.shr(a.argn(1), a.n(sh)))) for sh in [24, 16, 8]],
            builder.push(a.argn(0), byte_of(a.argn(1))),
        ),
    )
    # bytes [i, j) of a byte list
    L.define_function(
        top,
        "sub_bytes",
        builder.tuple(a.bytes, a.int, a.int),
        a.bytes,
        builder.sequence(
            builder.let("__out", builder.list_new(a.ub)),
            builder.let("__k", a.argn(1)),
            L.while_(
                "__sb",
                a.lt(builder.use("__k"), a.argn(2)),
                builder.push(builder.use("__out"), a.get(a.argn(0), builder.use("__k"))),
                builder.increment(builder.use("__k")),
            ),
            builder.return_(builder.use("__out")),
        ),
    )

    def at(b, i):
        return builder.call_method(a.get(b, i), "wrap", a.int)

    def semicolon(b, i):
        """The index of the `;` at or after `i`."""
        k = _k()
        return L.block(
            "__sc" + k,
            builder.let("__j" + k, i),
            L.while_(
                "__scl" + k,
                builder.not_(builder.equal(at(b, builder.use("__j" + k)), a.n(59))),
                builder.increment(builder.use("__j" + k)),
            ),
            builder.use("__j" + k),
        )

    def parsed(t, nxt):
        return L.make("parsed", entry("t", t), entry("next", nxt))

    def name_of(b, i, j):
        return builder.call(a.cf("mutf8_decode"), L.call("sub_bytes", b, i, j))

    # one field type of a descriptor's bytes at `i`: its verification type and the index after it
    L.define_function(
        top,
        "desc_type",
        builder.tuple(a.bytes, a.int),
        L.record_type("parsed"),
        body(
            builder,
            builder.let("__b", a.argn(0)),
            builder.let("__i", a.argn(1)),
            builder.let("__c", at(builder.use("__b"), builder.use("__i"))),
            builder.let("__one", a.add(builder.use("__i"), a.n(1))),
            builder.if_only(
                builder.equal(builder.use("__c"), a.n(74)),
                return_method(builder, parsed(a.vt("long"), builder.use("__one"))),
            ),
            builder.if_only(
                builder.equal(builder.use("__c"), a.n(68)),
                return_method(builder, parsed(a.vt("double"), builder.use("__one"))),
            ),
            builder.if_only(
                builder.equal(builder.use("__c"), a.n(70)),
                return_method(builder, parsed(a.vt("float"), builder.use("__one"))),
            ),
            builder.if_only(
                builder.equal(builder.use("__c"), a.n(76)),
                builder.sequence(
                    builder.let("__end", semicolon(builder.use("__b"), builder.use("__one"))),
                    return_method(
                        builder,
                        parsed(
                            a.vt(
                                "object", name=name_of(builder.use("__b"), builder.use("__one"), builder.use("__end"))
                            ),
                            a.add(builder.use("__end"), a.n(1)),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("__c"), a.n(91)),
                builder.sequence(
                    # an array: its whole descriptor is the type's name
                    builder.let("__j", builder.use("__i")),
                    L.while_(
                        "__dims",
                        builder.equal(at(builder.use("__b"), builder.use("__j")), a.n(91)),
                        builder.increment(builder.use("__j")),
                    ),
                    builder.let(
                        "__end",
                        builder.if_else(
                            builder.equal(at(builder.use("__b"), builder.use("__j")), a.n(76)),
                            a.add(semicolon(builder.use("__b"), builder.use("__j")), a.n(1)),
                            a.add(builder.use("__j"), a.n(1)),
                        ),
                    ),
                    return_method(
                        builder,
                        parsed(
                            a.vt("object", name=name_of(builder.use("__b"), builder.use("__i"), builder.use("__end"))),
                            builder.use("__end"),
                        ),
                    ),
                ),
            ),
            # B C I S Z
            return_method(builder, parsed(a.vt("int"), builder.use("__one"))),
        ),
    )
    L.define_function(
        top,
        "field_type",
        a.str,
        vt_t,
        builder.sequence(
            builder.return_(
                builder.field(L.call("desc_type", builder.call(a.cf("mutf8_encode"), builder.use("arg")), a.n(0)), "t")
            )
        ),
    )
    # a method descriptor's signature, parsed once per descriptor (`sigs` the cache shared by a class's methods)
    sigs_t = builder.map_type(a.str, L.record_type("sig"))
    L.define_function(
        top,
        "method_sig",
        builder.tuple(sigs_t, a.str),
        L.record_type("sig"),
        body(
            builder,
            builder.if_only(
                builder.call_method(a.argn(0), "has", a.argn(1)),
                return_method(builder, builder.call_method(a.argn(0), "get", a.argn(1))),
            ),
            builder.let("__b", builder.call(a.cf("mutf8_encode"), a.argn(1))),
            builder.let("__args", builder.list_new(builder.lower(vt_t))),
            builder.let("__i", a.n(1)),
            L.while_(
                "__ms",
                builder.not_(builder.equal(at(builder.use("__b"), builder.use("__i")), a.n(41))),
                builder.let("__p", L.call("desc_type", builder.use("__b"), builder.use("__i"))),
                builder.push(builder.use("__args"), builder.field(builder.use("__p"), "t")),
                a.set(builder.use("__i"), builder.field(builder.use("__p"), "next")),
            ),
            builder.let(
                "__sig",
                L.make(
                    "sig",
                    entry("args", builder.use("__args")),
                    entry(
                        "ret",
                        builder.if_else(
                            builder.equal(at(builder.use("__b"), a.add(builder.use("__i"), a.n(1))), a.n(86)),
                            L.none(builder.lower(vt_t)),
                            L.some(
                                builder.lower(vt_t),
                                builder.field(
                                    L.call("desc_type", builder.use("__b"), a.add(builder.use("__i"), a.n(1))), "t"
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.call_method(a.argn(0), "put", builder.tuple(a.argn(1), builder.use("__sig"))),
            return_method(builder, builder.use("__sig")),
        ),
    )
    # the element type of an array type (a null array yields null)
    L.define_function(
        top,
        "array_elem",
        vt_t,
        vt_t,
        builder.sequence(
            builder.return_(
                a.match(
                    builder.use("arg"),
                    "__ae",
                    [
                        ("null", a.vt("null")),
                        (
                            "object",
                            L.block(
                                "__aeb",
                                builder.let(
                                    "__b",
                                    builder.call(a.cf("mutf8_encode"), builder.field(builder.use("__ae"), "name")),
                                ),
                                builder.if_only(
                                    builder.not_(builder.equal(at(builder.use("__b"), a.n(0)), a.n(91))),
                                    L.panic(
                                        builder.string("an array element is loaded from "),
                                        builder.field(builder.use("__ae"), "name"),
                                    ),
                                ),
                                builder.field(L.call("desc_type", builder.use("__b"), a.n(1)), "t"),
                            ),
                        ),
                    ],
                    L.panic(builder.string("an array element is loaded from a non-reference")),
                )
            )
        ),
    )
    # the descriptor of a class name (an array name is its own descriptor)
    L.define_function(
        top,
        "class_desc",
        a.str,
        a.str,
        builder.sequence(
            builder.return_(
                builder.if_else(
                    builder.equal(at(builder.call(a.cf("mutf8_encode"), builder.use("arg")), a.n(0)), a.n(91)),
                    builder.use("arg"),
                    builder.concatenate(builder.string("L"), builder.use("arg"), builder.string(";")),
                )
            )
        ),
    )
    L.define_function(
        top,
        "vt_width",
        vt_t,
        a.int,
        builder.sequence(
            builder.return_(a.match(builder.use("arg"), "__w", [("long", a.n(2)), ("double", a.n(2))], a.n(1)))
        ),
    )
    L.define_function(
        top,
        "arg_slots",
        L.record_type("sig"),
        a.int,
        builder.sequence(
            builder.let("__n", a.n(0)),
            builder.foreach(
                a.arg("args"),
                "__t",
                a.set(builder.use("__n"), a.add(builder.use("__n"), L.call("vt_width", builder.use("__t")))),
            ),
            builder.return_(builder.use("__n")),
        ),
    )
    # equality of verification types
    L.define_function(
        top,
        "vt_same",
        builder.tuple(vt_t, vt_t),
        a.bool,
        builder.sequence(
            builder.return_(
                a.match(
                    a.argn(0),
                    "__x",
                    [(tag, a.is_tag(a.argn(1), "vt", tag)) for tag in VT_UNITS]
                    + [
                        (
                            "uninit",
                            a.match(
                                a.argn(1),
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
                                L.false(),
                            ),
                        ),
                        (
                            "object",
                            a.match(
                                a.argn(1),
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
                                L.false(),
                            ),
                        ),
                    ],
                    None,
                )
            )
        ),
    )
    supers_t = builder.map_type(a.str, a.str)

    def super_of(name):
        """The superclass of `name` through `supers` (`java/lang/Object` for a name it does not know)."""
        return builder.if_else(
            builder.call_method(a.argn(2), "has", name),
            builder.call_method(a.argn(2), "get", name),
            builder.string_constant(OBJECT),
        )

    def elem_name(bytes_, key):
        """The element of the array type `bytes_` as a class name: none for a primitive element."""
        return a.match(
            builder.field(L.call("desc_type", bytes_, a.n(1)), "t"),
            key,
            [("object", L.some(a.str, builder.field(builder.use(key), "name")))],
            L.none(a.str),
        )

    # the nearest common superclass of two class names (arrays join by element)
    L.define_function(
        top,
        "join_names",
        builder.tuple(a.str, a.str, supers_t),
        a.str,
        body(
            builder,
            builder.if_only(builder.equal(a.argn(0), a.argn(1)), return_method(builder, a.argn(0))),
            builder.let("__bx", builder.call(a.cf("mutf8_encode"), a.argn(0))),
            builder.let("__by", builder.call(a.cf("mutf8_encode"), a.argn(1))),
            builder.let("__ax", builder.equal(at(builder.use("__bx"), a.n(0)), a.n(91))),
            builder.let("__ay", builder.equal(at(builder.use("__by"), a.n(0)), a.n(91))),
            builder.if_only(
                builder.if_else(builder.use("__ax"), builder.use("__ay"), L.false()),
                builder.sequence(
                    builder.let("__ex", elem_name(builder.use("__bx"), "__enx")),
                    builder.let("__ey", elem_name(builder.use("__by"), "__eny")),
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
                                            L.call(
                                                "class_desc",
                                                L.call(
                                                    "join_names", builder.use("__nx"), builder.use("__ny"), a.argn(2)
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
                builder.if_else(builder.use("__ax"), L.true(), builder.use("__ay")),
                return_method(builder, builder.string_constant(OBJECT)),
            ),
            # the chain of x up to java/lang/Object, then the first of y's chain in it
            builder.let("__chain", builder.list_new(a.str, a.argn(0))),
            builder.let("__c", a.argn(0)),
            L.while_(
                "__jc",
                builder.not_(builder.equal(builder.use("__c"), builder.string_constant(OBJECT))),
                a.set(builder.use("__c"), super_of(builder.use("__c"))),
                builder.push(builder.use("__chain"), builder.use("__c")),
            ),
            builder.let("__d", a.argn(1)),
            L.while_(
                "__jd",
                L.true(),
                builder.foreach(
                    builder.use("__chain"),
                    "__cn",
                    builder.if_only(
                        builder.equal(builder.use("__cn"), builder.use("__d")),
                        return_method(builder, builder.use("__d")),
                    ),
                ),
                a.set(builder.use("__d"), super_of(builder.use("__d"))),
            ),
            return_method(builder, builder.string_constant(OBJECT)),
        ),
    )
    # the join of two verification types
    L.define_function(
        top,
        "vt_merge",
        builder.tuple(vt_t, vt_t, supers_t),
        vt_t,
        body(
            builder,
            builder.if_only(L.call("vt_same", a.argn(0), a.argn(1)), return_method(builder, a.argn(0))),
            return_method(
                builder,
                a.match(
                    a.argn(0),
                    "__x",
                    [
                        (
                            "object",
                            a.match(
                                a.argn(1),
                                "__y",
                                [
                                    (
                                        "object",
                                        a.vt(
                                            "object",
                                            name=L.call(
                                                "join_names",
                                                builder.field(builder.use("__x"), "name"),
                                                builder.field(builder.use("__y"), "name"),
                                                a.argn(2),
                                            ),
                                        ),
                                    ),
                                    ("null", a.argn(0)),
                                ],
                                a.vt("top"),
                            ),
                        ),
                        ("null", a.match(a.argn(1), "__y", [("object", a.argn(1))], a.vt("top"))),
                    ],
                    a.vt("top"),
                ),
            ),
        ),
    )
    frame_t = L.record_type("frame")
    L.define_function(
        top,
        "frame_copy",
        frame_t,
        frame_t,
        builder.sequence(
            builder.let("__l", builder.list_new(builder.lower(vt_t))),
            builder.foreach(a.arg("locals"), "__t", builder.push(builder.use("__l"), builder.use("__t"))),
            builder.let("__s", builder.list_new(builder.lower(vt_t))),
            L.for_range(
                "__fc",
                "__k",
                a.height(builder.use("arg")),
                builder.push(builder.use("__s"), a.get(a.arg("stack"), builder.use("__k"))),
            ),
            builder.return_(
                L.make(
                    "frame",
                    entry("locals", builder.use("__l")),
                    entry("stack", builder.use("__s")),
                    entry("hd", builder.list_new(a.int, a.height(builder.use("arg")), a.depth(builder.use("arg")))),
                )
            ),
        ),
    )
    # merges `src` into `dst` (both frames); whether `dst` changed
    L.define_function(
        top,
        "frame_merge",
        builder.tuple(frame_t, frame_t, supers_t),
        a.bool,
        builder.sequence(
            builder.let("__dst", a.argn(0)),
            builder.let("__src", a.argn(1)),
            builder.let("__changed", builder.list_new(a.int, a.n(0))),
            builder.let("__dl", builder.field(builder.use("__dst"), "locals")),
            builder.let("__sl", builder.field(builder.use("__src"), "locals")),
            L.for_range(
                "__fm",
                "__k",
                a.length(builder.use("__dl")),
                builder.let(
                    "__m",
                    builder.if_else(
                        a.lt(builder.use("__k"), a.length(builder.use("__sl"))),
                        L.call(
                            "vt_merge",
                            a.get(builder.use("__dl"), builder.use("__k")),
                            a.get(builder.use("__sl"), builder.use("__k")),
                            a.argn(2),
                        ),
                        a.vt("top"),
                    ),
                ),
                builder.if_only(
                    builder.not_(L.call("vt_same", builder.use("__m"), a.get(builder.use("__dl"), builder.use("__k")))),
                    builder.sequence(
                        a.set_at(builder.use("__dl"), builder.use("__k"), builder.use("__m")),
                        a.set_at(builder.use("__changed"), a.n(0), a.n(1)),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.equal(a.height(builder.use("__dst")), a.height(builder.use("__src")))),
                L.panic(builder.string("stack heights differ where paths join")),
            ),
            L.for_range(
                "__fs",
                "__k",
                a.height(builder.use("__dst")),
                builder.let(
                    "__m",
                    L.call(
                        "vt_merge",
                        a.get(builder.field(builder.use("__dst"), "stack"), builder.use("__k")),
                        a.get(builder.field(builder.use("__src"), "stack"), builder.use("__k")),
                        a.argn(2),
                    ),
                ),
                builder.if_only(
                    builder.not_(
                        L.call(
                            "vt_same",
                            builder.use("__m"),
                            a.get(builder.field(builder.use("__dst"), "stack"), builder.use("__k")),
                        )
                    ),
                    builder.sequence(
                        a.set_at(builder.field(builder.use("__dst"), "stack"), builder.use("__k"), builder.use("__m")),
                        a.set_at(builder.use("__changed"), a.n(0), a.n(1)),
                    ),
                ),
            ),
            builder.return_(builder.equal(a.get(builder.use("__changed"), a.n(0)), a.n(1))),
        ),
    )
    L.define_function(
        top,
        "st_pop",
        frame_t,
        vt_t,
        builder.sequence(
            builder.let("__f", builder.use("arg")),
            builder.if_only(
                builder.equal(a.height(builder.use("__f")), a.n(0)),
                L.panic(builder.string("the operand stack is empty")),
            ),
            a.set_height(builder.use("__f"), a.sub(a.height(builder.use("__f")), a.n(1))),
            builder.let("__v", a.get(builder.field(builder.use("__f"), "stack"), a.height(builder.use("__f")))),
            a.set_depth(builder.use("__f"), a.sub(a.depth(builder.use("__f")), L.call("vt_width", builder.use("__v")))),
            builder.return_(builder.use("__v")),
        ),
    )
    L.define_function(
        top,
        "st_push",
        builder.tuple(frame_t, vt_t, a.ints),
        None,
        builder.sequence(
            builder.let("__f", a.argn(0)),
            builder.if_else(
                a.lt(a.height(builder.use("__f")), a.length(builder.field(builder.use("__f"), "stack"))),
                a.set_at(builder.field(builder.use("__f"), "stack"), a.height(builder.use("__f")), a.argn(1)),
                builder.push(builder.field(builder.use("__f"), "stack"), a.argn(1)),
            ),
            a.set_height(builder.use("__f"), a.add(a.height(builder.use("__f")), a.n(1))),
            a.set_depth(builder.use("__f"), a.add(a.depth(builder.use("__f")), L.call("vt_width", a.argn(1)))),
            a.stat_max(a.argn(2), 0, a.depth(builder.use("__f"))),
        ),
    )

    def is_wide(v):
        return a.match(v, "__iw" + _k(), [("long", L.true()), ("double", L.true())], L.false())

    L.define_function(
        top,
        "set_local",
        builder.tuple(frame_t, a.int, vt_t, a.ints),
        None,
        builder.sequence(
            builder.let("__l", builder.field(a.argn(0), "locals")),
            builder.let("__i", a.argn(1)),
            builder.let("__v", a.argn(2)),
            builder.let(
                "__need",
                builder.if_else(
                    is_wide(builder.use("__v")), a.add(builder.use("__i"), a.n(2)), a.add(builder.use("__i"), a.n(1))
                ),
            ),
            L.while_(
                "__sl",
                a.lt(a.length(builder.use("__l")), builder.use("__need")),
                builder.push(builder.use("__l"), a.vt("top")),
            ),
            # a wide value's second slot is the `top` after it: overwriting either slot of a wide value loses the
            # value, and a wide value written over a wide value's first slot loses that one's second slot too
            builder.if_only(
                builder.if_else(
                    a.gt(builder.use("__i"), a.n(0)),
                    is_wide(a.get(builder.use("__l"), a.sub(builder.use("__i"), a.n(1)))),
                    L.false(),
                ),
                a.set_at(builder.use("__l"), a.sub(builder.use("__i"), a.n(1)), a.vt("top")),
            ),
            builder.if_only(
                is_wide(a.get(builder.use("__l"), builder.use("__i"))),
                a.set_at(builder.use("__l"), a.add(builder.use("__i"), a.n(1)), a.vt("top")),
            ),
            builder.if_only(
                builder.if_else(
                    is_wide(builder.use("__v")),
                    builder.if_else(
                        a.lt(a.add(builder.use("__i"), a.n(2)), a.length(builder.use("__l"))),
                        is_wide(a.get(builder.use("__l"), a.add(builder.use("__i"), a.n(1)))),
                        L.false(),
                    ),
                    L.false(),
                ),
                a.set_at(builder.use("__l"), a.add(builder.use("__i"), a.n(2)), a.vt("top")),
            ),
            a.set_at(builder.use("__l"), builder.use("__i"), builder.use("__v")),
            builder.if_only(
                is_wide(builder.use("__v")),
                a.set_at(builder.use("__l"), a.add(builder.use("__i"), a.n(1)), a.vt("top")),
            ),
            a.stat_max(a.argn(3), 1, a.length(builder.use("__l"))),
        ),
    )
    L.define_function(
        top,
        "get_local",
        builder.tuple(frame_t, a.int),
        vt_t,
        builder.sequence(
            builder.if_only(
                a.ge(a.argn(1), a.length(builder.field(a.argn(0), "locals"))),
                L.panic(
                    builder.string("local "),
                    builder.to_string(a.argn(1)),
                    builder.string(" is read before it is written"),
                ),
            ),
            builder.return_(a.get(builder.field(a.argn(0), "locals"), a.argn(1))),
        ),
    )
    L.define_function(
        top,
        "pop_args",
        builder.tuple(frame_t, L.record_type("sig")),
        None,
        builder.foreach(
            builder.field(a.argn(1), "args"), "__t", builder.sequence(builder.let("__x", L.call("st_pop", a.argn(0))))
        ),
    )
    L.define_function(
        top,
        "push_ret",
        builder.tuple(frame_t, L.record_type("sig"), a.ints),
        None,
        builder.match_of(
            builder.field(a.argn(1), "ret"),
            "__r",
            None,
            entry("some", L.call("st_push", a.argn(0), builder.use("__r"), a.argn(2))),
            entry("none", builder.sequence()),
        ),
    )
    # every occurrence of the type `from` becomes `to` (an object initialized)
    L.define_function(
        top,
        "init_object",
        builder.tuple(frame_t, vt_t, vt_t),
        None,
        builder.sequence(
            builder.let("__f", a.argn(0)),
            L.for_range(
                "__il",
                "__k",
                a.length(builder.field(builder.use("__f"), "locals")),
                builder.if_only(
                    L.call(
                        "vt_same", a.get(builder.field(builder.use("__f"), "locals"), builder.use("__k")), a.argn(1)
                    ),
                    a.set_at(builder.field(builder.use("__f"), "locals"), builder.use("__k"), a.argn(2)),
                ),
            ),
            L.for_range(
                "__is",
                "__k",
                a.height(builder.use("__f")),
                builder.if_only(
                    L.call("vt_same", a.get(builder.field(builder.use("__f"), "stack"), builder.use("__k")), a.argn(1)),
                    a.set_at(builder.field(builder.use("__f"), "stack"), builder.use("__k"), a.argn(2)),
                ),
            ),
        ),
    )


# --- the effect of one instruction on a frame ---


def effect_function(builder, L, a, top):
    f = builder.use("__f")
    stats = a.arg("stats")

    def pop():
        return L.call("st_pop", f)

    def push(v):
        return L.call("st_push", f, v, stats)

    def drop():
        return builder.let("__d" + _k(), pop())

    def pops(n):
        return builder.sequence(*[drop() for _ in range(n)])

    def dup_code(name):
        """The dup forms over operand categories (a wide type is category 2)."""

        def v(k):
            return builder.use("__v" + str(k))

        def cat2(k):
            return builder.equal(L.call("vt_width", v(k)), a.n(2))

        def pushes(*ks):
            return builder.sequence(*[push(v(k)) for k in ks])

        if name == "dup":
            return builder.sequence(builder.let("__v1", pop()), pushes(1, 1))
        if name == "dup_x1":
            return builder.sequence(builder.let("__v1", pop()), builder.let("__v2", pop()), pushes(1, 2, 1))
        if name == "dup_x2":
            return builder.sequence(
                builder.let("__v1", pop()),
                builder.let("__v2", pop()),
                builder.if_else(
                    cat2(2), pushes(1, 2, 1), builder.sequence(builder.let("__v3", pop()), pushes(1, 3, 2, 1))
                ),
            )
        if name == "dup2":
            return builder.sequence(
                builder.let("__v1", pop()),
                builder.if_else(
                    cat2(1), pushes(1, 1), builder.sequence(builder.let("__v2", pop()), pushes(2, 1, 2, 1))
                ),
            )
        if name == "dup2_x1":
            return builder.sequence(
                builder.let("__v1", pop()),
                builder.let("__v2", pop()),
                builder.if_else(
                    cat2(1), pushes(1, 2, 1), builder.sequence(builder.let("__v3", pop()), pushes(2, 1, 3, 2, 1))
                ),
            )
        if name == "dup2_x2":
            return builder.sequence(
                builder.let("__v1", pop()),
                builder.let("__v2", pop()),
                builder.if_else(
                    cat2(1),
                    builder.if_else(
                        cat2(2), pushes(1, 2, 1), builder.sequence(builder.let("__v3", pop()), pushes(1, 3, 2, 1))
                    ),
                    builder.sequence(
                        builder.let("__v3", pop()),
                        builder.if_else(
                            cat2(3),
                            pushes(2, 1, 3, 2, 1),
                            builder.sequence(builder.let("__v4", pop()), pushes(2, 1, 4, 3, 2, 1)),
                        ),
                    ),
                ),
            )
        if name == "swap":
            return builder.sequence(builder.let("__v1", pop()), builder.let("__v2", pop()), pushes(1, 2))
        raise AssertionError(name)

    def no_operand(eff):
        kind = eff[0]
        if kind == "nop":
            return builder.sequence()
        if kind == "push":
            return push(a.vt(eff[1]))
        if kind == "load_n":
            if eff[1] is None:
                return push(L.call("get_local", f, a.n(eff[2])))
            return push(a.vt(eff[1]))
        if kind == "store_n":
            return L.call("set_local", f, a.n(eff[1]), pop(), stats)
        if kind == "aload":
            if eff[1] is None:
                return builder.sequence(
                    drop(), builder.let("__array", pop()), push(L.call("array_elem", builder.use("__array")))
                )
            return builder.sequence(pops(2), push(a.vt(eff[1])))
        if kind == "astore":
            return pops(3)
        if kind == "bin":
            return builder.sequence(pops(2), push(a.vt(eff[1])))
        if kind == "un":
            return builder.sequence(pops(1), push(a.vt(eff[1])))
        if kind == "cmp":
            return builder.sequence(pops(2), push(a.vt("int")))
        if kind == "pop":
            if eff[1] == 1:
                return pops(1)
            return builder.sequence(
                builder.let("__p1", pop()),
                builder.if_only(
                    builder.equal(L.call("vt_width", builder.use("__p1")), a.n(1)), builder.sequence(drop())
                ),
            )
        if kind == "dup":
            return dup_code(eff[1])
        if kind in ("return", "athrow"):
            return builder.sequence()
        if kind == "arraylength":
            return builder.sequence(pops(1), push(a.vt("int")))
        if kind == "monitor":
            return pops(1)
        raise AssertionError(eff)

    op_cases = {opcode: no_operand(eff) for opcode, eff in asm_tables.no_operand_effects().items()}

    def x(*fs):
        return builder.field(builder.use("__x"), *fs)

    local_cases = {
        OP["iload"]: push(a.vt("int")),
        OP["lload"]: push(a.vt("long")),
        OP["fload"]: push(a.vt("float")),
        OP["dload"]: push(a.vt("double")),
        OP["aload"]: push(L.call("get_local", f, x("index"))),
    }
    for name in ["istore", "lstore", "fstore", "dstore", "astore"]:
        local_cases[OP[name]] = L.call("set_local", f, x("index"), pop(), stats)
    field_cases = {
        OP["getstatic"]: push(L.call("field_type", x("desc"))),
        OP["putstatic"]: pops(1),
        OP["getfield"]: builder.sequence(pops(1), push(L.call("field_type", x("desc")))),
        OP["putfield"]: pops(2),
    }
    type_cases = {
        OP["new"]: push(a.vt("uninit", offset=a.arg("offset"), name=x("name"))),
        OP["anewarray"]: builder.sequence(
            pops(1),
            push(a.vt("object", name=builder.concatenate(builder.string("["), L.call("class_desc", x("name"))))),
        ),
        OP["checkcast"]: builder.sequence(pops(1), push(a.vt("object", name=x("name")))),
        OP["instanceof"]: builder.sequence(pops(1), push(a.vt("int"))),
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
        code: push(a.vt("object", name=builder.string(desc))) for code, desc in asm_tables.ARRAY_DESCS.items()
    }

    def switch(cases, what):
        return builder.sequence(
            builder.let("__o", x("opcode")),
            int_switch(builder, builder.use("__o"), cases, L.panic(builder.string(what))),
        )

    L.define_function(
        top,
        "effect",
        L.record_type("effect_args"),
        None,
        builder.sequence(
            builder.let("__f", a.arg("f")),
            a.match(
                a.arg("insn"),
                "__x",
                [
                    ("op", switch(op_cases, "not a no-operand opcode")),
                    ("local", switch(local_cases, "ret is not supported")),
                    ("iinc", builder.sequence()),
                    ("push", push(a.vt("int"))),
                    ("ldc", push(x("ty"))),
                    ("field", switch(field_cases, "not a field opcode")),
                    (
                        "invoke",
                        builder.sequence(
                            builder.let("__sig", L.call("method_sig", a.arg("sigs"), x("desc"))),
                            L.call("pop_args", f, builder.use("__sig")),
                            builder.if_only(
                                builder.not_(builder.equal(x("opcode"), a.n(OP["invokestatic"]))),
                                builder.sequence(
                                    builder.let("__recv", pop()),
                                    builder.if_only(
                                        builder.if_else(
                                            builder.equal(x("opcode"), a.n(OP["invokespecial"])),
                                            builder.equal(x("name"), builder.string("<init>")),
                                            L.false(),
                                        ),
                                        L.call(
                                            "init_object",
                                            f,
                                            builder.use("__recv"),
                                            a.match(
                                                builder.use("__recv"),
                                                "__u",
                                                [
                                                    ("uninit_this", a.vt("object", name=a.arg("cls_name"))),
                                                    (
                                                        "uninit",
                                                        a.vt("object", name=builder.field(builder.use("__u"), "name")),
                                                    ),
                                                ],
                                                L.panic(builder.string("<init> is invoked on an initialized value")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            L.call("push_ret", f, builder.use("__sig"), stats),
                        ),
                    ),
                    ("type_op", switch(type_cases, "not a type opcode")),
                    (
                        "indy",
                        builder.sequence(
                            builder.let("__sig", L.call("method_sig", a.arg("sigs"), x("desc"))),
                            L.call("pop_args", f, builder.use("__sig")),
                            L.call("push_ret", f, builder.use("__sig"), stats),
                        ),
                    ),
                    (
                        "newarray",
                        builder.sequence(
                            pops(1),
                            builder.let("__o", x("atype")),
                            int_switch(
                                builder,
                                builder.use("__o"),
                                newarray_cases,
                                L.panic(builder.string("not an array type code")),
                            ),
                        ),
                    ),
                    (
                        "multi",
                        builder.sequence(
                            L.for_range("__md", "__k", x("dims"), drop()), push(a.vt("object", name=x("name")))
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


def layout_functions(builder, L, a, top):
    def x(*fs):
        return builder.field(builder.use("__x"), *fs)

    def i8(v):
        return builder.if_else(a.lt(v, a.n(-128)), L.false(), a.le(v, a.n(127)))

    def wide_iinc():
        return builder.if_else(a.gt(x("index"), a.n(255)), L.true(), builder.not_(i8(x("delta"))))

    L.define_function(
        top,
        "insn_size",
        builder.tuple(L.union_type("ainsn"), a.int, a.bool),
        a.int,
        builder.sequence(
            builder.return_(
                a.match(
                    a.argn(0),
                    "__x",
                    [
                        ("op", a.n(1)),
                        ("local", builder.if_else(a.gt(x("index"), a.n(255)), a.n(4), a.n(2))),
                        ("iinc", builder.if_else(wide_iinc(), a.n(6), a.n(3))),
                        ("push", builder.if_else(builder.equal(x("opcode"), a.n(OP["bipush"])), a.n(2), a.n(3))),
                        (
                            "ldc",
                            builder.if_else(
                                x("ldc2"), a.n(3), builder.if_else(a.gt(x("index"), a.n(255)), a.n(3), a.n(2))
                            ),
                        ),
                        ("field", a.n(3)),
                        (
                            "invoke",
                            builder.if_else(builder.equal(x("opcode"), a.n(OP["invokeinterface"])), a.n(5), a.n(3)),
                        ),
                        ("type_op", a.n(3)),
                        ("indy", a.n(5)),
                        ("newarray", a.n(2)),
                        ("multi", a.n(4)),
                        (
                            "jump",
                            builder.if_else(
                                a.argn(2),
                                builder.if_else(builder.equal(x("opcode"), a.n(OP["goto"])), a.n(5), a.n(8)),
                                a.n(3),
                            ),
                        ),
                        (
                            "tswitch",
                            a.add(
                                a.add(a.n(13), a.pad(a.add(a.argn(1), a.n(1)))), a.mul(a.n(4), a.length(x("targets")))
                            ),
                        ),
                        (
                            "lswitch",
                            a.add(
                                a.add(a.n(9), a.pad(a.add(a.argn(1), a.n(1)))), a.mul(a.n(8), a.length(x("targets")))
                            ),
                        ),
                        ("mark", a.n(0)),
                        ("line", a.n(0)),
                    ],
                    None,
                )
            )
        ),
    )
    lay = builder.use("__lay")
    L.define_function(
        top,
        "layout",
        builder.tuple(builder.list_type(L.union_type("ainsn")), a.int),
        L.record_type("layout"),
        builder.sequence(
            builder.let("__insns", a.argn(0)),
            builder.let("__n", a.length(builder.use("__insns"))),
            builder.let(
                "__lay",
                L.make(
                    "layout",
                    entry("offsets", builder.list_new(a.int)),
                    entry("label_pos", builder.list_new(a.int)),
                    entry("label_index", builder.list_new(a.int)),
                    entry("wide", builder.list_new(a.bool)),
                    entry("size", builder.list_new(a.int, a.n(0))),
                ),
            ),
            L.for_range(
                "__li",
                "__k",
                builder.use("__n"),
                builder.push(builder.field(lay, "offsets"), a.n(0)),
                builder.push(builder.field(lay, "wide"), L.false()),
            ),
            L.for_range(
                "__ll",
                "__k",
                a.argn(1),
                builder.push(builder.field(lay, "label_pos"), a.n(-1)),
                builder.push(builder.field(lay, "label_index"), a.n(-1)),
            ),
            builder.let("__again", builder.list_new(a.int, a.n(1))),
            L.while_(
                "__lw",
                builder.equal(a.get(builder.use("__again"), a.n(0)), a.n(1)),
                a.set_at(builder.use("__again"), a.n(0), a.n(0)),
                builder.let("__position", a.n(0)),
                L.for_range(
                    "__lp",
                    "__k",
                    builder.use("__n"),
                    builder.let("__insn", a.get(builder.use("__insns"), builder.use("__k"))),
                    a.set_at(builder.field(lay, "offsets"), builder.use("__k"), builder.use("__position")),
                    a.match(
                        builder.use("__insn"),
                        "__x",
                        [
                            (
                                "mark",
                                builder.sequence(
                                    a.set_at(builder.field(lay, "label_pos"), x("label"), builder.use("__position")),
                                    a.set_at(builder.field(lay, "label_index"), x("label"), builder.use("__k")),
                                ),
                            )
                        ],
                        builder.sequence(),
                    ),
                    a.set(
                        builder.use("__position"),
                        a.add(
                            builder.use("__position"),
                            L.call(
                                "insn_size",
                                builder.use("__insn"),
                                builder.use("__position"),
                                a.get(builder.field(lay, "wide"), builder.use("__k")),
                            ),
                        ),
                    ),
                ),
                a.set_at(builder.field(lay, "size"), a.n(0), builder.use("__position")),
                L.for_range(
                    "__lj",
                    "__k",
                    builder.use("__n"),
                    a.match(
                        a.get(builder.use("__insns"), builder.use("__k")),
                        "__x",
                        [
                            (
                                "jump",
                                builder.if_only(
                                    builder.not_(a.get(builder.field(lay, "wide"), builder.use("__k"))),
                                    builder.sequence(
                                        builder.let(
                                            "__delta",
                                            a.sub(
                                                a.get(builder.field(lay, "label_pos"), x("target")),
                                                a.get(builder.field(lay, "offsets"), builder.use("__k")),
                                            ),
                                        ),
                                        builder.if_only(
                                            builder.if_else(
                                                a.lt(builder.use("__delta"), a.n(-32768)),
                                                L.true(),
                                                a.gt(builder.use("__delta"), a.n(32767)),
                                            ),
                                            builder.sequence(
                                                a.set_at(builder.field(lay, "wide"), builder.use("__k"), L.true()),
                                                a.set_at(builder.use("__again"), a.n(0), a.n(1)),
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
            builder.return_(lay),
        ),
    )

    def marked(label, use):
        """Panics when `label` (an expression) has no mark (`use`: how it is used)."""
        return builder.if_only(
            a.lt(a.get(builder.field(lay, "label_index"), label), a.n(0)),
            L.panic(
                builder.string("label "),
                builder.to_string(label),
                builder.string(" is "),
                builder.string(use),
                builder.string(" but never marked"),
            ),
        )

    # the labels' use: every label jumped to, switched to or used by a handler is marked once, before the end of the
    # code (as is every line), and a handler's range is not empty
    L.define_function(
        top,
        "check_labels",
        L.record_type("check_args"),
        None,
        builder.sequence(
            builder.let("__lay", a.arg("lay")),
            builder.let("__size", a.get(builder.field(lay, "size"), a.n(0))),
            builder.let("__seen", builder.list_new(a.bool)),
            L.for_range("__cs", "__k", a.arg("nlabels"), builder.push(builder.use("__seen"), L.false())),
            builder.let("__k", a.n(0)),
            builder.foreach(
                a.arg("insns"),
                "__insn",
                builder.sequence(
                    a.match(
                        builder.use("__insn"),
                        "__x",
                        [
                            (
                                "mark",
                                builder.sequence(
                                    builder.if_only(
                                        a.get(builder.use("__seen"), x("label")),
                                        L.panic(
                                            builder.string("label "),
                                            builder.to_string(x("label")),
                                            builder.string(" is marked twice"),
                                        ),
                                    ),
                                    a.set_at(builder.use("__seen"), x("label"), L.true()),
                                    builder.if_only(
                                        builder.equal(
                                            a.get(builder.field(lay, "offsets"), builder.use("__k")),
                                            builder.use("__size"),
                                        ),
                                        L.panic(
                                            builder.string("label "),
                                            builder.to_string(x("label")),
                                            builder.string(" is marked after the last instruction"),
                                        ),
                                    ),
                                ),
                            ),
                            (
                                "line",
                                builder.if_only(
                                    builder.equal(
                                        a.get(builder.field(lay, "offsets"), builder.use("__k")), builder.use("__size")
                                    ),
                                    L.panic(
                                        builder.string("line "),
                                        builder.to_string(x("line")),
                                        builder.string(" is after the last instruction"),
                                    ),
                                ),
                            ),
                            ("jump", marked(x("target"), "jumped to")),
                            (
                                "tswitch",
                                builder.sequence(
                                    marked(x("default"), "switched to"),
                                    builder.foreach(x("targets"), "__t", marked(builder.use("__t"), "switched to")),
                                ),
                            ),
                            (
                                "lswitch",
                                builder.sequence(
                                    marked(x("default"), "switched to"),
                                    builder.foreach(x("targets"), "__t", marked(builder.use("__t"), "switched to")),
                                ),
                            ),
                        ],
                        builder.sequence(),
                    ),
                    builder.increment(builder.use("__k")),
                ),
            ),
            builder.foreach(
                a.arg("handlers"),
                "__h",
                builder.sequence(
                    marked(builder.field(builder.use("__h"), "start"), "a handler start"),
                    marked(builder.field(builder.use("__h"), "end"), "a handler end"),
                    marked(builder.field(builder.use("__h"), "handler"), "a handler"),
                    builder.if_only(
                        a.ge(
                            a.get(builder.field(lay, "label_pos"), builder.field(builder.use("__h"), "start")),
                            a.get(builder.field(lay, "label_pos"), builder.field(builder.use("__h"), "end")),
                        ),
                        L.panic(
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

    def u1(v):
        return L.call("put_u1", out, v)

    def u2(v):
        return L.call("put_u2", out, v)

    def u4(v):
        return L.call("put_u4", out, v)

    def label_pos(label):
        return a.get(builder.field(lay, "label_pos"), label)

    off = builder.use("__off")
    inverse = int_switch(
        builder,
        builder.use("__o"),
        {k: a.n(v) for k, v in asm_tables.INVERSE.items()},
        L.panic(builder.string("a jump with no inverse")),
    )
    L.define_function(
        top,
        "emit",
        builder.tuple(
            builder.list_type(L.union_type("ainsn")),
            L.record_type("layout"),
            builder.map_type(a.str, L.record_type("sig")),
        ),
        a.bytes,
        builder.sequence(
            builder.let("__out", builder.list_new(a.ub)),
            builder.let("__lay", a.argn(1)),
            builder.let("__k", a.n(0)),
            builder.foreach(
                a.argn(0),
                "__insn",
                builder.sequence(
                    builder.let("__off", a.get(builder.field(lay, "offsets"), builder.use("__k"))),
                    a.match(
                        builder.use("__insn"),
                        "__x",
                        [
                            ("op", u1(x("opcode"))),
                            (
                                "local",
                                builder.if_else(
                                    a.gt(x("index"), a.n(255)),
                                    builder.sequence(u1(a.n(OP["wide"])), u1(x("opcode")), u2(x("index"))),
                                    builder.sequence(u1(x("opcode")), u1(x("index"))),
                                ),
                            ),
                            (
                                "iinc",
                                builder.if_else(
                                    wide_iinc(),
                                    builder.sequence(
                                        u1(a.n(OP["wide"])), u1(a.n(OP["iinc"])), u2(x("index")), u2(x("delta"))
                                    ),
                                    builder.sequence(u1(a.n(OP["iinc"])), u1(x("index")), u1(x("delta"))),
                                ),
                            ),
                            (
                                "push",
                                builder.sequence(
                                    u1(x("opcode")),
                                    builder.if_else(
                                        builder.equal(x("opcode"), a.n(OP["bipush"])), u1(x("value")), u2(x("value"))
                                    ),
                                ),
                            ),
                            (
                                "ldc",
                                builder.if_else(
                                    x("ldc2"),
                                    builder.sequence(u1(a.n(OP["ldc2_w"])), u2(x("index"))),
                                    builder.if_else(
                                        a.gt(x("index"), a.n(255)),
                                        builder.sequence(u1(a.n(OP["ldc_w"])), u2(x("index"))),
                                        builder.sequence(u1(a.n(OP["ldc"])), u1(x("index"))),
                                    ),
                                ),
                            ),
                            ("field", builder.sequence(u1(x("opcode")), u2(x("index")))),
                            (
                                "invoke",
                                builder.sequence(
                                    u1(x("opcode")),
                                    u2(x("index")),
                                    builder.if_only(
                                        builder.equal(x("opcode"), a.n(OP["invokeinterface"])),
                                        builder.sequence(
                                            u1(
                                                a.add(
                                                    L.call("arg_slots", L.call("method_sig", a.argn(2), x("desc"))),
                                                    a.n(1),
                                                )
                                            ),
                                            u1(a.n(0)),
                                        ),
                                    ),
                                ),
                            ),
                            ("type_op", builder.sequence(u1(x("opcode")), u2(x("index")))),
                            ("indy", builder.sequence(u1(a.n(OP["invokedynamic"])), u2(x("index")), u2(a.n(0)))),
                            ("newarray", builder.sequence(u1(a.n(OP["newarray"])), u1(x("atype")))),
                            ("multi", builder.sequence(u1(a.n(OP["multianewarray"])), u2(x("index")), u1(x("dims")))),
                            (
                                "jump",
                                builder.sequence(
                                    builder.let("__target", label_pos(x("target"))),
                                    builder.if_else(
                                        a.get(builder.field(lay, "wide"), builder.use("__k")),
                                        builder.if_else(
                                            builder.equal(x("opcode"), a.n(OP["goto"])),
                                            builder.sequence(
                                                u1(a.n(OP["goto_w"])), u4(a.sub(builder.use("__target"), off))
                                            ),
                                            builder.sequence(
                                                # the inverted condition skips the wide goto
                                                builder.let("__o", x("opcode")),
                                                u1(inverse),
                                                u2(a.n(8)),
                                                u1(a.n(OP["goto_w"])),
                                                u4(a.sub(builder.use("__target"), a.add(off, a.n(3)))),
                                            ),
                                        ),
                                        builder.sequence(u1(x("opcode")), u2(a.sub(builder.use("__target"), off))),
                                    ),
                                ),
                            ),
                            (
                                "tswitch",
                                builder.sequence(
                                    u1(a.n(OP["tableswitch"])),
                                    L.for_range("__tuple_parts", "__z", a.pad(a.add(off, a.n(1))), u1(a.n(0))),
                                    u4(a.sub(label_pos(x("default")), off)),
                                    u4(x("low")),
                                    u4(x("high")),
                                    builder.foreach(x("targets"), "__t", u4(a.sub(label_pos(builder.use("__t")), off))),
                                ),
                            ),
                            (
                                "lswitch",
                                builder.sequence(
                                    u1(a.n(OP["lookupswitch"])),
                                    L.for_range("__lpd", "__z", a.pad(a.add(off, a.n(1))), u1(a.n(0))),
                                    u4(a.sub(label_pos(x("default")), off)),
                                    u4(a.length(x("targets"))),
                                    builder.let("__j", a.n(0)),
                                    builder.foreach(
                                        x("targets"),
                                        "__t",
                                        builder.sequence(
                                            u4(a.get(x("matches"), builder.use("__j"))),
                                            u4(a.sub(label_pos(builder.use("__t")), off)),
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


def analyze_function(builder, L, a, top):
    vt_t = L.union_type("vt")
    frame_t = L.record_type("frame")
    flow = builder.use("__flow")
    lay = a.arg("lay")

    def x(*fs):
        return builder.field(builder.use("__x"), *fs)

    def label_index(label):
        return a.get(builder.field(lay, "label_index"), label)

    def enqueue(s):
        """Appends `s` to the worklist (`__pending` holds `__pn[0]` entries)."""
        return builder.sequence(
            builder.if_else(
                a.lt(a.get(builder.use("__pn"), a.n(0)), a.length(builder.use("__pending"))),
                a.set_at(builder.use("__pending"), a.get(builder.use("__pn"), a.n(0)), s),
                builder.push(builder.use("__pending"), s),
            ),
            a.set_at(builder.use("__pn"), a.n(0), a.add(a.get(builder.use("__pn"), a.n(0)), a.n(1))),
        )

    def merge_into(s, f):
        """The frame `f` flows into instruction `s`."""
        k = _k()
        sv = builder.use("__s" + k)
        return builder.sequence(
            builder.let("__s" + k, s),
            builder.if_only(
                a.lt(sv, builder.use("__n")),
                builder.if_else(
                    a.get(builder.field(flow, "has"), sv),
                    builder.if_only(
                        L.call("frame_merge", a.get(builder.field(flow, "frames"), sv), f, a.arg("supers")), enqueue(sv)
                    ),
                    builder.sequence(
                        a.set_at(builder.field(flow, "frames"), sv, L.call("frame_copy", f)),
                        a.set_at(builder.field(flow, "has"), sv, L.true()),
                        enqueue(sv),
                    ),
                ),
            ),
        )

    def mark_targets(*labels):
        return builder.sequence(
            *[a.set_at(builder.field(flow, "targets"), label_index(label), L.true()) for label in labels]
        )

    L.define_function(
        top,
        "analyze",
        L.record_type("analyze_args"),
        L.record_type("flow"),
        builder.sequence(
            builder.let("__insns", a.arg("insns")),
            builder.let("__n", a.length(builder.use("__insns"))),
            builder.let(
                "__flow",
                L.make(
                    "flow",
                    entry("frames", builder.list_new(builder.lower(frame_t))),
                    entry("has", builder.list_new(a.bool)),
                    entry("targets", builder.list_new(a.bool)),
                ),
            ),
            builder.let(
                "__empty",
                L.make(
                    "frame",
                    entry("locals", builder.list_new(builder.lower(vt_t))),
                    entry("stack", builder.list_new(builder.lower(vt_t))),
                    entry("hd", builder.list_new(a.int, a.n(0), a.n(0))),
                ),
            ),
            L.for_range(
                "__ai",
                "__k",
                builder.use("__n"),
                builder.push(builder.field(flow, "frames"), builder.use("__empty")),
                builder.push(builder.field(flow, "has"), L.false()),
                builder.push(builder.field(flow, "targets"), L.false()),
            ),
            # the branch targets and handler starts; a widened conditional jump skips its goto_w, so the instruction
            # after it is a target too
            L.for_range(
                "__at",
                "__k",
                builder.use("__n"),
                a.match(
                    a.get(builder.use("__insns"), builder.use("__k")),
                    "__x",
                    [
                        (
                            "jump",
                            builder.sequence(
                                mark_targets(x("target")),
                                builder.if_only(
                                    builder.if_else(
                                        a.get(builder.field(lay, "wide"), builder.use("__k")),
                                        builder.not_(builder.equal(x("opcode"), a.n(OP["goto"]))),
                                        L.false(),
                                    ),
                                    a.set_at(
                                        builder.field(flow, "targets"), a.add(builder.use("__k"), a.n(1)), L.true()
                                    ),
                                ),
                            ),
                        ),
                        (
                            "tswitch",
                            builder.sequence(
                                mark_targets(x("default")),
                                builder.foreach(x("targets"), "__t", mark_targets(builder.use("__t"))),
                            ),
                        ),
                        (
                            "lswitch",
                            builder.sequence(
                                mark_targets(x("default")),
                                builder.foreach(x("targets"), "__t", mark_targets(builder.use("__t"))),
                            ),
                        ),
                    ],
                    builder.sequence(),
                ),
            ),
            builder.foreach(a.arg("handlers"), "__h", mark_targets(builder.field(builder.use("__h"), "handler"))),
            # the entry frame
            builder.let("__sig", L.call("method_sig", a.arg("sigs"), a.arg("desc"))),
            builder.let("__init", L.call("frame_copy", builder.use("__empty"))),
            builder.if_only(
                builder.not_(a.arg("is_static")),
                L.call(
                    "set_local",
                    builder.use("__init"),
                    a.n(0),
                    builder.if_else(a.arg("is_init"), a.vt("uninit_this"), a.vt("object", name=a.arg("cls_name"))),
                    a.arg("stats"),
                ),
            ),
            builder.foreach(
                builder.field(builder.use("__sig"), "args"),
                "__t",
                L.call(
                    "set_local",
                    builder.use("__init"),
                    a.length(builder.field(builder.use("__init"), "locals")),
                    builder.use("__t"),
                    a.arg("stats"),
                ),
            ),
            a.stat_max(a.arg("stats"), 1, a.length(builder.field(builder.use("__init"), "locals"))),
            builder.let("__pending", builder.list_new(a.int)),
            builder.let("__pn", builder.list_new(a.int, a.n(0))),
            builder.if_only(a.gt(builder.use("__n"), a.n(0)), merge_into(a.n(0), builder.use("__init"))),
            L.while_(
                "__wl",
                a.gt(a.get(builder.use("__pn"), a.n(0)), a.n(0)),
                a.set_at(builder.use("__pn"), a.n(0), a.sub(a.get(builder.use("__pn"), a.n(0)), a.n(1))),
                builder.let("__i", a.get(builder.use("__pending"), a.get(builder.use("__pn"), a.n(0)))),
                builder.let("__f", L.call("frame_copy", a.get(builder.field(flow, "frames"), builder.use("__i")))),
                builder.let("__insn", a.get(builder.use("__insns"), builder.use("__i"))),
                # handlers covering this instruction see its locals with the exception on the stack
                builder.foreach(
                    a.arg("handlers"),
                    "__h",
                    builder.if_only(
                        builder.if_else(
                            a.ge(builder.use("__i"), label_index(builder.field(builder.use("__h"), "start"))),
                            a.lt(builder.use("__i"), label_index(builder.field(builder.use("__h"), "end"))),
                            L.false(),
                        ),
                        builder.sequence(
                            builder.let("__hf", L.call("frame_copy", builder.use("__f"))),
                            a.set_height(builder.use("__hf"), a.n(0)),
                            a.set_depth(builder.use("__hf"), a.n(0)),
                            L.call(
                                "st_push",
                                builder.use("__hf"),
                                a.vt(
                                    "object",
                                    name=builder.match_of(
                                        builder.field(builder.use("__h"), "catch"),
                                        "__c",
                                        None,
                                        entry("some", builder.use("__c")),
                                        entry("none", builder.string_constant(THROWABLE)),
                                    ),
                                ),
                                a.arg("stats"),
                            ),
                            merge_into(label_index(builder.field(builder.use("__h"), "handler")), builder.use("__hf")),
                        ),
                    ),
                ),
                L.call(
                    "effect",
                    L.make(
                        "effect_args",
                        entry("f", builder.use("__f")),
                        entry("insn", builder.use("__insn")),
                        entry("offset", a.get(builder.field(lay, "offsets"), builder.use("__i"))),
                        entry("cls_name", a.arg("cls_name")),
                        entry("stats", a.arg("stats")),
                        entry("sigs", a.arg("sigs")),
                    ),
                ),
                # successors
                a.match(
                    builder.use("__insn"),
                    "__x",
                    [
                        (
                            "op",
                            builder.sequence(
                                builder.let("__o", x("opcode")),
                                builder.if_only(
                                    builder.not_(
                                        int_switch(
                                            builder,
                                            builder.use("__o"),
                                            {op: L.true() for op in asm_tables.TERMINAL},
                                            L.false(),
                                        )
                                    ),
                                    merge_into(a.add(builder.use("__i"), a.n(1)), builder.use("__f")),
                                ),
                            ),
                        ),
                        (
                            "jump",
                            builder.sequence(
                                builder.if_only(
                                    builder.not_(builder.equal(x("opcode"), a.n(OP["goto"]))),
                                    merge_into(a.add(builder.use("__i"), a.n(1)), builder.use("__f")),
                                ),
                                merge_into(label_index(x("target")), builder.use("__f")),
                            ),
                        ),
                        (
                            "tswitch",
                            builder.sequence(
                                merge_into(label_index(x("default")), builder.use("__f")),
                                builder.foreach(
                                    x("targets"), "__t", merge_into(label_index(builder.use("__t")), builder.use("__f"))
                                ),
                            ),
                        ),
                        (
                            "lswitch",
                            builder.sequence(
                                merge_into(label_index(x("default")), builder.use("__f")),
                                builder.foreach(
                                    x("targets"), "__t", merge_into(label_index(builder.use("__t")), builder.use("__f"))
                                ),
                            ),
                        ),
                    ],
                    merge_into(a.add(builder.use("__i"), a.n(1)), builder.use("__f")),
                ),
            ),
            builder.return_(flow),
        ),
    )
    # a frame's verification types for the class file
    L.define_function(
        top,
        "vtype_of",
        builder.tuple(vt_t, L.record_type("pstate")),
        a.cf_sig("VerificationType"),
        builder.sequence(
            builder.return_(
                a.match(
                    a.argn(0),
                    "__v",
                    [
                        ("top", a.ctor("VerificationType", "Top", builder.tuple())),
                        ("int", a.ctor("VerificationType", "Integer", builder.tuple())),
                        ("float", a.ctor("VerificationType", "Float", builder.tuple())),
                        ("long", a.ctor("VerificationType", "Long", builder.tuple())),
                        ("double", a.ctor("VerificationType", "Double", builder.tuple())),
                        ("null", a.ctor("VerificationType", "Null", builder.tuple())),
                        ("uninit_this", a.ctor("VerificationType", "UninitializedThis", builder.tuple())),
                        (
                            "uninit",
                            a.ctor(
                                "VerificationType",
                                "Uninitialized",
                                a.us_of(builder.field(builder.use("__v"), "offset")),
                            ),
                        ),
                        (
                            "object",
                            a.ctor(
                                "VerificationType",
                                "Object",
                                a.us_of(L.call("p_class", a.argn(1), builder.field(builder.use("__v"), "name"))),
                            ),
                        ),
                    ],
                    None,
                )
            )
        ),
    )
    # the StackMapTable frames: a full frame at every target, from the first real instruction at its offset
    lay2 = builder.use("__lay")
    L.define_function(
        top,
        "frames_of",
        builder.tuple(
            L.record_type("flow"),
            L.record_type("layout"),
            builder.list_type(L.union_type("ainsn")),
            L.record_type("pstate"),
        ),
        builder.list_type(a.cf_sig("Frame")),
        builder.sequence(
            builder.let("__flow", a.argn(0)),
            builder.let("__lay", a.argn(1)),
            builder.let("__out", builder.list_new(a.cf_t("Frame"))),
            builder.let("__prev", a.n(-1)),
            builder.let("__pending", L.false()),
            L.for_range(
                "__fr",
                "__i",
                a.length(builder.field(flow, "frames")),
                builder.if_only(
                    a.get(builder.field(flow, "targets"), builder.use("__i")), a.set(builder.use("__pending"), L.true())
                ),
                builder.if_only(
                    a.match(
                        a.get(a.argn(2), builder.use("__i")),
                        "__x",
                        [("mark", L.false()), ("line", L.false())],
                        L.true(),
                    ),
                    builder.sequence(
                        builder.let("__off", a.get(builder.field(lay2, "offsets"), builder.use("__i"))),
                        builder.if_only(
                            builder.not_(a.get(builder.field(flow, "has"), builder.use("__i"))),
                            L.panic(
                                builder.string("unreachable code at offset "), builder.to_string(builder.use("__off"))
                            ),
                        ),
                        builder.if_only(
                            builder.use("__pending"),
                            builder.sequence(
                                a.set(builder.use("__pending"), L.false()),
                                builder.let("__f", a.get(builder.field(flow, "frames"), builder.use("__i"))),
                                builder.let("__locals", builder.list_new(a.cf_t("VerificationType"))),
                                # locals up to the last one that is not top; a wide local's second slot is implied
                                builder.let("__last", a.n(-1)),
                                L.for_range(
                                    "__fl",
                                    "__k",
                                    a.length(builder.field(builder.use("__f"), "locals")),
                                    builder.if_only(
                                        builder.not_(
                                            a.is_tag(
                                                a.get(builder.field(builder.use("__f"), "locals"), builder.use("__k")),
                                                "vt",
                                                "top",
                                            )
                                        ),
                                        a.set(builder.use("__last"), builder.use("__k")),
                                    ),
                                ),
                                builder.let("__k", a.n(0)),
                                L.while_(
                                    "__fl2",
                                    a.le(builder.use("__k"), builder.use("__last")),
                                    builder.let(
                                        "__t", a.get(builder.field(builder.use("__f"), "locals"), builder.use("__k"))
                                    ),
                                    builder.push(
                                        builder.use("__locals"), L.call("vtype_of", builder.use("__t"), a.argn(3))
                                    ),
                                    a.set(
                                        builder.use("__k"),
                                        a.add(builder.use("__k"), L.call("vt_width", builder.use("__t"))),
                                    ),
                                ),
                                builder.let("__stack", builder.list_new(a.cf_t("VerificationType"))),
                                L.for_range(
                                    "__fs",
                                    "__k",
                                    a.height(builder.use("__f")),
                                    builder.push(
                                        builder.use("__stack"),
                                        L.call(
                                            "vtype_of",
                                            a.get(builder.field(builder.use("__f"), "stack"), builder.use("__k")),
                                            a.argn(3),
                                        ),
                                    ),
                                ),
                                builder.push(
                                    builder.use("__out"),
                                    a.ctor(
                                        "Frame",
                                        "full_frame",
                                        builder.module_builder.as_(
                                            builder.record(
                                                entry(
                                                    "offset_delta",
                                                    a.us_of(
                                                        builder.if_else(
                                                            a.lt(builder.use("__prev"), a.n(0)),
                                                            builder.use("__off"),
                                                            a.sub(
                                                                a.sub(builder.use("__off"), builder.use("__prev")),
                                                                a.n(1),
                                                            ),
                                                        )
                                                    ),
                                                ),
                                                entry("locals", builder.use("__locals")),
                                                entry("stack", builder.use("__stack")),
                                            ),
                                            a.cf_t("FrameFull"),
                                        ),
                                    ),
                                ),
                                a.set(builder.use("__prev"), builder.use("__off")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("__out")),
        ),
    )


# --- the method and class builder objects ---


def _attr(builder, L, a, name, body_value):
    """An Attribute from a typed body, through the class file library (the pool holds the name: `bytes` interns the
    attribute names first); the codec's refusal becomes the assembler's error."""
    union = builder.module_builder.as_(
        builder.call(
            a.cf("attr", "bodies", name, "variant"),
            builder.module_builder.as_(builder.record(entry("v", body_value)), a.cf("attr", "bodies", name, "type")),
        ),
        a.cf("attr", "body_type"),
    )
    return builder.module_builder.try_catch_finally(
        builder.call(
            a.cf("attr", "attr_encode"), builder.tuple(builder.field(builder.use("__pool"), "entries"), union)
        ),
        (
            "__ae",
            a.cf("error_type"),
            builder.module_builder.throw_(
                L.make(
                    "error",
                    entry(
                        "message",
                        builder.concatenate(
                            builder.string("attribute " + name + ": "),
                            builder.call(
                                builder.lower(builder.field(builder.use("ibd"), "error", "text")), builder.use("__ae")
                            ),
                        ),
                    ),
                )
            ),
        ),
        None,
    )


def method_object(builder, L, a, top):
    sigs_t = builder.map_type(a.str, L.record_type("sig"))
    inner_t = builder.record(
        entry("name", a.str),
        entry("desc", a.str),
        entry("flags", a.int),
        entry("insns", builder.list_type(L.union_type("ainsn"))),
        entry("nlabels", a.ints),
        entry("handlers", builder.list_type(L.record_type("handler"))),
        entry("throws", builder.list_type(a.str)),
        entry("pool", L.record_type("pstate")),
        entry("cls_name", a.str),
        entry("supers", builder.map_type(a.str, a.str)),
        entry("sigs", sigs_t),
        entry("bsms", builder.list_type(L.record_type("bsm_entry"))),
        entry("bsm_keys", builder.map_type(a.str, a.int_box)),
    )
    top.append(builder.let("ob_method", builder.define_object(builder.use("d"), QUAL + ".method")))
    top.append(builder.object_implementation(builder.use("ob_method"), inner_t))

    def method(name, arg_t, ret_t, body_, exc=None):
        ret = builder.option_type_some(ret_t) if ret_t is not None else builder.option_type_none()
        exc_t = (
            builder.module_builder.option_none_type() if exc is None else builder.module_builder.option_some_type(exc)
        )
        top.append(
            builder.method_implementation(builder.use("ob_method"), name, arg_t, ret, exc_t, builder.stage(body_))
        )

    def emit(kind, **fields):
        return builder.push(a.inner("insns"), a.ai(kind, **fields))

    def pool(name, *args):
        return L.call("p_" + name, a.inner("pool"), *args)

    def family(opcode, names, what):
        """Panics unless `opcode` is one of the mnemonics `names` (`what`: the call)."""
        return builder.if_only(
            builder.not_(int_switch(builder, opcode, {OP[n]: L.true() for n in names}, L.false())),
            L.panic(
                builder.string("opcode "), builder.to_string(opcode), builder.string(" is not "), builder.string(what)
            ),
        )

    method(
        "label",
        builder.tuple(),
        a.int,
        builder.sequence(
            builder.let("__l", a.get(a.inner("nlabels"), a.n(0))),
            a.set_at(a.inner("nlabels"), a.n(0), a.add(builder.use("__l"), a.n(1))),
            builder.return_(builder.use("__l")),
        ),
    )
    method("mark", a.int, None, emit("mark", label=a.arg()))
    method("line", a.int, None, emit("line", line=a.arg()))
    method("throws", a.str, None, builder.push(a.inner("throws"), a.arg()))
    method("op", a.int, None, emit("op", opcode=a.arg()))
    method(
        "local",
        builder.tuple(a.int, a.int),
        None,
        builder.sequence(
            builder.if_only(builder.equal(a.argn(0), a.n(OP["ret"])), L.panic(builder.string("ret is not supported"))),
            family(a.argn(0), [n for n, _ in opcodes.WIDE_OPS if n not in ("ret", "iinc")], "a local variable opcode"),
            emit("local", opcode=a.argn(0), index=a.argn(1)),
        ),
    )
    method("iinc", builder.tuple(a.int, a.int), None, emit("iinc", index=a.argn(0), delta=a.argn(1)))

    def between(v, lo, hi):
        return builder.if_else(a.ge(v, a.n(lo)), a.le(v, a.n(hi)), L.false())

    method(
        "push_int",
        a.int,
        None,
        builder.if_else(
            between(a.arg(), -1, 5),
            emit("op", opcode=a.add(a.arg(), a.n(3))),
            builder.if_else(
                between(a.arg(), -128, 127),
                emit("push", opcode=a.n(OP["bipush"]), value=a.arg()),
                builder.if_else(
                    between(a.arg(), -32768, 32767),
                    emit("push", opcode=a.n(OP["sipush"]), value=a.arg()),
                    emit("ldc", index=pool("int", a.arg()), ldc2=L.false(), ty=a.vt("int")),
                ),
            ),
        ),
    )
    method("push_long", a.long, None, emit("ldc", index=pool("long", a.arg()), ldc2=L.true(), ty=a.vt("long")))
    method("push_float", a.ui, None, emit("ldc", index=pool("float", a.arg()), ldc2=L.false(), ty=a.vt("float")))
    method("push_double", a.ul, None, emit("ldc", index=pool("double", a.arg()), ldc2=L.true(), ty=a.vt("double")))
    method(
        "push_string",
        a.str,
        None,
        emit(
            "ldc",
            index=pool("string", a.arg()),
            ldc2=L.false(),
            ty=a.vt("object", name=builder.string("java/lang/String")),
        ),
    )
    method(
        "push_class",
        a.str,
        None,
        emit(
            "ldc",
            index=pool("class", a.arg()),
            ldc2=L.false(),
            ty=a.vt("object", name=builder.string("java/lang/Class")),
        ),
    )
    method(
        "ldc",
        L.union_type("const"),
        None,
        emit(
            "ldc",
            index=pool("const", a.arg()),
            ldc2=a.match(a.arg(), "__c", [("long", L.true()), ("double", L.true())], L.false()),
            ty=a.match(
                a.arg(),
                "__c",
                [
                    ("int", a.vt("int")),
                    ("long", a.vt("long")),
                    ("float", a.vt("float")),
                    ("double", a.vt("double")),
                    ("string", a.vt("object", name=builder.string("java/lang/String"))),
                    ("class", a.vt("object", name=builder.string("java/lang/Class"))),
                    ("mtype", a.vt("object", name=builder.string("java/lang/invoke/MethodType"))),
                    ("handle", a.vt("object", name=builder.string("java/lang/invoke/MethodHandle"))),
                ],
                None,
            ),
        ),
    )
    method(
        "field",
        builder.tuple(a.int, a.str, a.str, a.str),
        None,
        builder.sequence(
            family(a.argn(0), ["getstatic", "putstatic", "getfield", "putfield"], "a field opcode"),
            emit("field", opcode=a.argn(0), index=pool("field_ref", a.argn(1), a.argn(2), a.argn(3)), desc=a.argn(3)),
        ),
    )
    method(
        "invoke",
        builder.tuple(a.int, a.str, a.str, a.str, a.bool),
        None,
        builder.sequence(
            family(
                a.argn(0), ["invokevirtual", "invokespecial", "invokestatic", "invokeinterface"], "an invoke opcode"
            ),
            builder.let(
                "__itf", builder.if_else(builder.equal(a.argn(0), a.n(OP["invokeinterface"])), L.true(), a.argn(4))
            ),
            emit(
                "invoke",
                opcode=a.argn(0),
                index=pool("method_reference", a.argn(1), a.argn(2), a.argn(3), builder.use("__itf")),
                owner=a.argn(1),
                name=a.argn(2),
                desc=a.argn(3),
                itf=builder.use("__itf"),
            ),
        ),
    )
    method(
        "indy",
        L.record_type("indy_args"),
        None,
        builder.sequence(
            builder.let("arg", builder.module_builder.as_(builder.use("arg"), L.body_record_type("indy_args"))),
            builder.let("__h", pool("const", a.arg("handle"))),
            builder.let("__args", builder.list_new(a.int)),
            builder.let("__key", builder.concatenate(builder.string("B:"), builder.to_string(builder.use("__h")))),
            builder.foreach(
                a.arg("args"),
                "__c",
                builder.sequence(
                    builder.let("__ci", pool("const", builder.use("__c"))),
                    builder.push(builder.use("__args"), builder.use("__ci")),
                    a.set(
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
                    builder.call_method(a.inner("bsm_keys"), "has", builder.use("__key")),
                    builder.module_builder.as_(
                        builder.call_method(a.inner("bsm_keys"), "get", builder.use("__key")), a.int
                    ),
                    L.block(
                        "__nb",
                        builder.let("__index", a.length(a.inner("bsms"))),
                        builder.push(
                            a.inner("bsms"),
                            L.make(
                                "bsm_entry", entry("handle", builder.use("__h")), entry("args", builder.use("__args"))
                            ),
                        ),
                        builder.call_method(
                            a.inner("bsm_keys"),
                            "put",
                            builder.tuple(
                                builder.use("__key"), builder.module_builder.as_(builder.use("__index"), a.int_box)
                            ),
                        ),
                        builder.use("__index"),
                    ),
                ),
            ),
            emit("indy", index=pool("indy", builder.use("__bsm"), a.arg("name"), a.arg("desc")), desc=a.arg("desc")),
        ),
    )
    method(
        "type_op",
        builder.tuple(a.int, a.str),
        None,
        builder.sequence(
            family(a.argn(0), ["new", "anewarray", "checkcast", "instanceof"], "a type opcode"),
            emit("type_op", opcode=a.argn(0), index=pool("class", a.argn(1)), name=a.argn(1)),
        ),
    )
    method("newarray", a.int, None, emit("newarray", atype=a.arg()))
    method(
        "multianewarray",
        builder.tuple(a.str, a.int),
        None,
        builder.sequence(
            builder.if_only(
                builder.if_else(a.lt(a.argn(1), a.n(1)), L.true(), a.gt(a.argn(1), a.n(255))),
                L.panic(
                    builder.string("multianewarray: "),
                    builder.to_string(a.argn(1)),
                    builder.string(" dimensions (1 to 255)"),
                ),
            ),
            emit("multi", index=pool("class", a.argn(0)), name=a.argn(0), dims=a.argn(1)),
        ),
    )
    method(
        "jump",
        builder.tuple(a.int, a.int),
        None,
        builder.sequence(
            builder.if_only(builder.equal(a.argn(0), a.n(OP["jsr"])), L.panic(builder.string("jsr is not supported"))),
            family(
                a.argn(0),
                ["goto", *[n for n, op, _ in opcodes.OPCODES if op in asm_tables.COND_JUMPS]],
                "a jump opcode",
            ),
            emit("jump", opcode=a.argn(0), target=a.argn(1)),
        ),
    )
    method(
        "tableswitch",
        L.record_type("tswitch_args"),
        None,
        builder.sequence(
            builder.let("arg", builder.module_builder.as_(builder.use("arg"), L.body_record_type("tswitch_args"))),
            builder.if_only(
                builder.not_(
                    builder.equal(a.length(a.arg("targets")), a.add(a.sub(a.arg("high"), a.arg("low")), a.n(1)))
                ),
                L.panic(builder.string("tableswitch: the targets must be one per value from low to high")),
            ),
            emit("tswitch", default=a.arg("default"), low=a.arg("low"), high=a.arg("high"), targets=a.arg("targets")),
        ),
    )
    method(
        "lookupswitch",
        L.record_type("lswitch_args"),
        None,
        builder.sequence(
            builder.let("arg", builder.module_builder.as_(builder.use("arg"), L.body_record_type("lswitch_args"))),
            builder.if_only(
                builder.not_(builder.equal(a.length(a.arg("targets")), a.length(a.arg("matches")))),
                L.panic(builder.string("lookupswitch: one target per match")),
            ),
            L.for_range(
                "__lm",
                "__k",
                a.sub(a.length(a.arg("matches")), a.n(1)),
                builder.if_only(
                    a.ge(
                        a.get(a.arg("matches"), builder.use("__k")),
                        a.get(a.arg("matches"), a.add(builder.use("__k"), a.n(1))),
                    ),
                    L.panic(builder.string("lookupswitch: the matches must be strictly increasing")),
                ),
            ),
            emit("lswitch", default=a.arg("default"), matches=a.arg("matches"), targets=a.arg("targets")),
        ),
    )
    method(
        "try_catch",
        L.record_type("handler"),
        None,
        builder.sequence(
            builder.let("arg", builder.module_builder.as_(builder.use("arg"), L.body_record_type("handler"))),
            builder.push(a.inner("handlers"), builder.use("arg")),
        ),
    )
    for name, field in [("name", "name"), ("desc", "desc")]:
        method(name, builder.tuple(), a.str, builder.sequence(builder.return_(a.inner(field))))
    method("flags", builder.tuple(), a.int, builder.sequence(builder.return_(a.inner("flags"))))
    method(
        "throws_list", builder.tuple(), builder.list_type(a.str), builder.sequence(builder.return_(a.inner("throws")))
    )
    method("insn_count", builder.tuple(), a.int, builder.sequence(builder.return_(a.length(a.inner("insns")))))

    def fail(*parts):
        return builder.module_builder.throw_(
            L.make(
                "error",
                entry(
                    "message",
                    builder.concatenate(builder.string("method "), a.inner("name"), builder.string(": "), *parts),
                ),
            )
        )

    def limit(v, what, max_=U16_MAX):
        return builder.if_only(
            a.gt(v, a.n(max_)),
            fail(
                builder.string(what),
                builder.string(" "),
                builder.to_string(v),
                builder.string(" exceeds "),
                builder.string(str(max_)),
            ),
        )

    def x(*fs):
        return builder.field(builder.use("__x"), *fs)

    # the Code attribute body: layout, bytes, frames
    lay = builder.use("__lay")
    method(
        "code",
        builder.tuple(),
        a.cf_sig("AttrCode"),
        builder.sequence(
            builder.let("__pool", a.inner("pool")),
            builder.if_only(
                builder.equal(a.length(a.inner("insns")), a.n(0)),
                L.panic(builder.string("a method without instructions")),
            ),
            builder.let("__lay", L.call("layout", a.inner("insns"), a.get(a.inner("nlabels"), a.n(0)))),
            L.call(
                "check_labels",
                L.make(
                    "check_args",
                    entry("insns", a.inner("insns")),
                    entry("lay", builder.use("__lay")),
                    entry("handlers", a.inner("handlers")),
                    entry("nlabels", a.get(a.inner("nlabels"), a.n(0))),
                ),
            ),
            limit(a.get(builder.field(lay, "size"), a.n(0)), "the code length"),
            limit(a.length(a.inner("handlers")), "the exception table length"),
            builder.foreach(
                a.inner("insns"),
                "__insn",
                a.match(
                    builder.use("__insn"),
                    "__x",
                    [
                        ("local", limit(x("index"), "local index")),
                        (
                            "iinc",
                            builder.sequence(
                                limit(x("index"), "local index"),
                                builder.if_only(
                                    builder.if_else(
                                        a.lt(x("delta"), a.n(-32768)), L.true(), a.gt(x("delta"), a.n(32767))
                                    ),
                                    fail(
                                        builder.string("iinc delta "),
                                        builder.to_string(x("delta")),
                                        builder.string(" exceeds 16 bits"),
                                    ),
                                ),
                            ),
                        ),
                        ("line", limit(x("line"), "line number")),
                    ],
                    builder.sequence(),
                ),
            ),
            builder.let("__code", L.call("emit", a.inner("insns"), builder.use("__lay"), a.inner("sigs"))),
            builder.let("__stats", builder.list_new(a.int, a.n(0), a.n(0))),
            builder.let(
                "__flow",
                L.call(
                    "analyze",
                    L.make(
                        "analyze_args",
                        entry("insns", a.inner("insns")),
                        entry("lay", builder.use("__lay")),
                        entry("handlers", a.inner("handlers")),
                        entry("desc", a.inner("desc")),
                        entry(
                            "is_static",
                            builder.equal(a.band(a.inner("flags"), a.n(asm_tables.ACCESS["static"])), a.n(8)),
                        ),
                        entry("is_init", builder.equal(a.inner("name"), builder.string("<init>"))),
                        entry("cls_name", a.inner("cls_name")),
                        entry("stats", builder.use("__stats")),
                        entry("supers", a.inner("supers")),
                        entry("sigs", a.inner("sigs")),
                    ),
                ),
            ),
            limit(a.get(builder.use("__stats"), a.n(0)), "max_stack"),
            limit(a.get(builder.use("__stats"), a.n(1)), "max_locals"),
            builder.let(
                "__frames",
                L.call(
                    "frames_of", builder.use("__flow"), builder.use("__lay"), a.inner("insns"), builder.use("__pool")
                ),
            ),
            builder.let("__attrs", builder.list_new(a.cf_t("Attribute"))),
            builder.if_only(
                a.gt(a.length(builder.use("__frames")), a.n(0)),
                builder.push(
                    builder.use("__attrs"),
                    _attr(
                        builder,
                        L,
                        a,
                        "StackMapTable",
                        builder.module_builder.as_(
                            builder.record(entry("entries", builder.use("__frames"))), a.cf_t("StackMapTable")
                        ),
                    ),
                ),
            ),
            builder.let("__lines", builder.list_new(a.cf_t("LineNumber"))),
            builder.let("__k", a.n(0)),
            builder.foreach(
                a.inner("insns"),
                "__insn",
                builder.sequence(
                    a.match(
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
                                                a.us_of(a.get(builder.field(lay, "offsets"), builder.use("__k"))),
                                            ),
                                            entry("line_number", a.us_of(builder.field(builder.use("__x"), "line"))),
                                        ),
                                        a.cf_t("LineNumber"),
                                    ),
                                ),
                            )
                        ],
                        builder.sequence(),
                    ),
                    builder.increment(builder.use("__k")),
                ),
            ),
            limit(a.length(builder.use("__lines")), "the line number table length"),
            builder.if_only(
                a.gt(a.length(builder.use("__lines")), a.n(0)),
                builder.push(
                    builder.use("__attrs"),
                    _attr(
                        builder,
                        L,
                        a,
                        "LineNumberTable",
                        builder.module_builder.as_(
                            builder.record(entry("lines", builder.use("__lines"))), a.cf_t("LineNumberTable")
                        ),
                    ),
                ),
            ),
            builder.let("__handlers", builder.list_new(a.cf_t("ExceptionEntry"))),
            builder.foreach(
                a.inner("handlers"),
                "__h",
                builder.push(
                    builder.use("__handlers"),
                    builder.module_builder.as_(
                        builder.record(
                            entry(
                                "start_pc",
                                a.us_of(
                                    a.get(builder.field(lay, "label_pos"), builder.field(builder.use("__h"), "start"))
                                ),
                            ),
                            entry(
                                "end_pc",
                                a.us_of(
                                    a.get(builder.field(lay, "label_pos"), builder.field(builder.use("__h"), "end"))
                                ),
                            ),
                            entry(
                                "handler_pc",
                                a.us_of(
                                    a.get(builder.field(lay, "label_pos"), builder.field(builder.use("__h"), "handler"))
                                ),
                            ),
                            entry(
                                "catch_type",
                                a.us_of(
                                    builder.match_of(
                                        builder.field(builder.use("__h"), "catch"),
                                        "__c",
                                        None,
                                        entry("some", pool("class", builder.use("__c"))),
                                        entry("none", a.n(0)),
                                    )
                                ),
                            ),
                        ),
                        a.cf_t("ExceptionEntry"),
                    ),
                ),
            ),
            builder.return_(
                builder.module_builder.as_(
                    builder.record(
                        entry("max_stack", a.us_of(a.get(builder.use("__stats"), a.n(0)))),
                        entry("max_locals", a.us_of(a.get(builder.use("__stats"), a.n(1)))),
                        entry("code", builder.use("__code")),
                        entry("exception_table", builder.use("__handlers")),
                        entry("attributes", builder.use("__attrs")),
                    ),
                    a.cf_t("AttrCode"),
                )
            ),
        ),
        L.record_type("error"),
    )


def class_object(builder, L, a, top):
    method_t = builder.field(builder.use("ob_method"), "type")
    sigs_t = builder.map_type(a.str, L.record_type("sig"))
    inner_t = builder.record(
        entry("name", a.str),
        entry("super_name", a.str),
        entry("interfaces", builder.list_type(a.str)),
        entry("flags", a.int),
        entry("major", a.int),
        entry("supers", builder.map_type(a.str, a.str)),
        entry("sigs", sigs_t),
        entry("pool", L.record_type("pstate")),
        entry("fields", builder.list_type(L.record_type("fdef"))),
        entry("methods", builder.list_type(method_t)),
        entry("bsms", builder.list_type(L.record_type("bsm_entry"))),
        entry("bsm_keys", builder.map_type(a.str, a.int_box)),
        entry("source", builder.list_type(a.str)),
        entry("permitted", builder.list_type(a.str)),
    )
    top.append(builder.let("ob_cls", builder.define_object(builder.use("d"), QUAL + ".class")))
    top.append(builder.object_implementation(builder.use("ob_cls"), inner_t))

    def method(name, arg_t, ret_t, body_, exc=None):
        ret = builder.option_type_some(ret_t) if ret_t is not None else builder.option_type_none()
        exc_t = (
            builder.module_builder.option_none_type() if exc is None else builder.module_builder.option_some_type(exc)
        )
        top.append(builder.method_implementation(builder.use("ob_cls"), name, arg_t, ret, exc_t, builder.stage(body_)))

    method(
        "field",
        L.record_type("member_args"),
        None,
        builder.sequence(
            builder.let("arg", builder.module_builder.as_(builder.use("arg"), L.body_record_type("member_args"))),
            builder.push(
                a.inner("fields"),
                L.make(
                    "fdef", entry("name", a.arg("name")), entry("desc", a.arg("desc")), entry("flags", a.arg("flags"))
                ),
            ),
        ),
    )
    method(
        "method",
        L.record_type("member_args"),
        method_t,
        builder.sequence(
            builder.let("arg", builder.module_builder.as_(builder.use("arg"), L.body_record_type("member_args"))),
            builder.let(
                "__m",
                builder.call(
                    builder.lower(builder.field(builder.use("ob_method"), "new")),
                    builder.record(
                        entry("name", a.arg("name")),
                        entry("desc", a.arg("desc")),
                        entry("flags", a.arg("flags")),
                        entry("insns", builder.list_new(builder.lower(L.union_type("ainsn")))),
                        entry("nlabels", builder.list_new(a.int, a.n(0))),
                        entry("handlers", builder.list_new(L.body_record_type("handler"))),
                        entry("throws", builder.list_new(a.str)),
                        entry("pool", a.inner("pool")),
                        entry("cls_name", a.inner("name")),
                        entry("supers", a.inner("supers")),
                        entry("sigs", a.inner("sigs")),
                        entry("bsms", a.inner("bsms")),
                        entry("bsm_keys", a.inner("bsm_keys")),
                    ),
                ),
            ),
            builder.push(a.inner("methods"), builder.use("__m")),
            builder.return_(builder.use("__m")),
        ),
    )
    # the source file name: a list of at most one (the inner record's fields are set as places)
    method("source", a.str, None, builder.push(a.inner("source"), a.arg()))
    method("permitted", a.str, None, builder.push(a.inner("permitted"), a.arg()))
    # the slots the pool occupies (its count in the class file is one more)
    method(
        "pool_slots",
        builder.tuple(),
        a.int,
        builder.sequence(builder.return_(a.sub(a.get(builder.field(a.inner("pool"), "slots"), a.n(0)), a.n(1)))),
    )

    def pool(name, *args):
        return L.call("p_" + name, builder.use("__pool"), *args)

    def member(name, desc, flags, attrs):
        return builder.module_builder.as_(
            builder.record(
                entry("access_flags", a.us_of(flags)),
                entry("name_index", a.us_of(pool("utf8", name))),
                entry("descriptor_index", a.us_of(pool("utf8", desc))),
                entry("attributes", attrs),
            ),
            a.cf_t("Member"),
        )

    def fail(*parts):
        return builder.module_builder.throw_(
            L.make(
                "error",
                entry(
                    "message",
                    builder.concatenate(builder.string("class "), a.inner("name"), builder.string(": "), *parts),
                ),
            )
        )

    def limit(v, what, max_=U16_MAX):
        return builder.if_only(
            a.gt(v, a.n(max_)),
            fail(
                builder.string(what),
                builder.string(" "),
                builder.to_string(v),
                builder.string(" exceeds "),
                builder.string(str(max_)),
            ),
        )

    def u16s(label, names):
        """A list of class pool indices (u16) of the class names `names`."""
        return [
            builder.let(label, builder.list_new(a.us)),
            builder.foreach(
                names, "__nm", builder.push(builder.use(label), a.us_of(pool("class", builder.use("__nm"))))
            ),
        ]

    method(
        "bytes",
        builder.tuple(),
        a.bytes,
        builder.sequence(
            builder.let("__pool", a.inner("pool")),
            *[builder.let("__an" + str(i), pool("utf8", builder.string(name))) for i, name in enumerate(ATTR_NAMES)],
            limit(a.length(a.inner("methods")), "the method count"),
            limit(a.length(a.inner("fields")), "the field count"),
            limit(a.length(a.inner("interfaces")), "the interface count"),
            builder.let("__methods", builder.list_new(a.cf_t("Member"))),
            builder.foreach(
                a.inner("methods"),
                "__m",
                builder.sequence(
                    builder.let("__attrs", builder.list_new(a.cf_t("Attribute"))),
                    builder.let("__mflags", builder.call_method(builder.use("__m"), "flags", builder.tuple())),
                    builder.let("__mname", builder.call_method(builder.use("__m"), "name", builder.tuple())),
                    builder.let("__mdesc", builder.call_method(builder.use("__m"), "desc", builder.tuple())),
                    builder.let(
                        "__pslots",
                        a.add(
                            L.call("arg_slots", L.call("method_sig", a.inner("sigs"), builder.use("__mdesc"))),
                            builder.if_else(
                                builder.equal(
                                    a.band(builder.use("__mflags"), a.n(asm_tables.ACCESS["static"])), a.n(0)
                                ),
                                a.n(1),
                                a.n(0),
                            ),
                        ),
                    ),
                    builder.if_only(
                        a.gt(builder.use("__pslots"), a.n(255)),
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
                            a.band(
                                builder.use("__mflags"),
                                a.n(asm_tables.ACCESS["abstract"] | asm_tables.ACCESS["native"]),
                            ),
                            a.n(0),
                        ),
                        builder.sequence(
                            builder.let("__code", builder.call_method(builder.use("__m"), "code", builder.tuple())),
                            builder.push(builder.use("__attrs"), _attr(builder, L, a, "Code", builder.use("__code"))),
                        ),
                        builder.if_only(
                            a.gt(builder.call_method(builder.use("__m"), "insn_count", builder.tuple()), a.n(0)),
                            L.panic(
                                builder.string("the abstract or native method "),
                                builder.use("__mname"),
                                builder.string(" has instructions"),
                            ),
                        ),
                    ),
                    builder.let("__throws", builder.call_method(builder.use("__m"), "throws_list", builder.tuple())),
                    builder.if_only(
                        a.gt(a.length(builder.use("__throws")), a.n(0)),
                        builder.sequence(
                            *u16s("__tl", builder.use("__throws")),
                            builder.push(
                                builder.use("__attrs"),
                                _attr(
                                    builder,
                                    L,
                                    a,
                                    "Exceptions",
                                    builder.module_builder.as_(
                                        builder.record(entry("exceptions", builder.use("__tl"))), a.cf_t("Exceptions")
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
            builder.let("__fields", builder.list_new(a.cf_t("Member"))),
            builder.foreach(
                a.inner("fields"),
                "__fd",
                builder.push(
                    builder.use("__fields"),
                    member(
                        builder.field(builder.use("__fd"), "name"),
                        builder.field(builder.use("__fd"), "desc"),
                        builder.field(builder.use("__fd"), "flags"),
                        builder.list_new(a.cf_t("Attribute")),
                    ),
                ),
            ),
            builder.let("__cattrs", builder.list_new(a.cf_t("Attribute"))),
            builder.if_only(
                a.gt(a.length(a.inner("bsms")), a.n(0)),
                builder.sequence(
                    builder.let("__bl", builder.list_new(a.cf_t("BootstrapMethod"))),
                    builder.foreach(
                        a.inner("bsms"),
                        "__b",
                        builder.sequence(
                            builder.let("__bargs", builder.list_new(a.us)),
                            builder.foreach(
                                builder.field(builder.use("__b"), "args"),
                                "__ba",
                                builder.push(builder.use("__bargs"), a.us_of(builder.use("__ba"))),
                            ),
                            builder.push(
                                builder.use("__bl"),
                                builder.module_builder.as_(
                                    builder.record(
                                        entry("method_reference", a.us_of(builder.field(builder.use("__b"), "handle"))),
                                        entry("arguments", builder.use("__bargs")),
                                    ),
                                    a.cf_t("BootstrapMethod"),
                                ),
                            ),
                        ),
                    ),
                    builder.push(
                        builder.use("__cattrs"),
                        _attr(
                            builder,
                            L,
                            a,
                            "BootstrapMethods",
                            builder.module_builder.as_(
                                builder.record(entry("methods", builder.use("__bl"))), a.cf_t("BootstrapMethods")
                            ),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                a.inner("source"),
                "__src",
                builder.push(
                    builder.use("__cattrs"),
                    _attr(
                        builder,
                        L,
                        a,
                        "SourceFile",
                        builder.module_builder.as_(
                            builder.record(entry("sourcefile_index", a.us_of(pool("utf8", builder.use("__src"))))),
                            a.cf_t("SourceFile"),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                a.gt(a.length(a.inner("permitted")), a.n(0)),
                builder.sequence(
                    *u16s("__pl", a.inner("permitted")),
                    builder.push(
                        builder.use("__cattrs"),
                        _attr(
                            builder,
                            L,
                            a,
                            "PermittedSubclasses",
                            builder.module_builder.as_(
                                builder.record(entry("classes", builder.use("__pl"))), a.cf_t("PermittedSubclasses")
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("__this", pool("class", a.inner("name"))),
            builder.let("__super", pool("class", a.inner("super_name"))),
            *u16s("__ifaces", a.inner("interfaces")),
            limit(
                a.sub(a.get(builder.field(builder.use("__pool"), "slots"), a.n(0)), a.n(1)),
                "the constant pool slot count",
                POOL_SLOTS_MAX,
            ),
            builder.return_(
                builder.module_builder.try_catch_finally(
                    builder.call(
                        a.cf("write_class"),
                        builder.module_builder.as_(
                            builder.record(
                                entry("minor", a.us_of(a.n(0))),
                                entry("major", a.us_of(a.inner("major"))),
                                entry("constant_pool", builder.field(builder.use("__pool"), "entries")),
                                entry("access_flags", a.us_of(a.inner("flags"))),
                                entry("this_class", a.us_of(builder.use("__this"))),
                                entry("super_class", a.us_of(builder.use("__super"))),
                                entry("interfaces", builder.use("__ifaces")),
                                entry("fields", builder.use("__fields")),
                                entry("methods", builder.use("__methods")),
                                entry("attributes", builder.use("__cattrs")),
                            ),
                            a.cf_t("ClassFile"),
                        ),
                    ),
                    (
                        "__ce",
                        a.cf("error_type"),
                        fail(
                            builder.string("class file codec: "),
                            builder.call(
                                builder.lower(builder.field(builder.use("ibd"), "error", "text")),
                                builder.use("__error"),
                            ),
                        ),
                    ),
                    None,
                )
            ),
        ),
        L.record_type("error"),
    )


def top_functions(builder, L, a, top):
    """`class_new` and the constant constructors."""
    L.define_function(
        top,
        "class_new",
        L.record_type("class_args"),
        builder.field(builder.use("ob_cls"), "type"),
        builder.sequence(
            builder.if_only(
                a.lt(a.arg("major"), a.n(50)),
                L.panic(
                    builder.string("class version "),
                    builder.to_string(a.arg("major")),
                    builder.string(" is below 50 (unsupported)"),
                ),
            ),
            builder.return_(
                builder.call(
                    builder.lower(builder.field(builder.use("ob_cls"), "new")),
                    builder.record(
                        entry("name", a.arg("name")),
                        entry("super_name", a.arg("super_name")),
                        entry("interfaces", a.arg("interfaces")),
                        entry("flags", a.arg("flags")),
                        entry("major", a.arg("major")),
                        entry("supers", a.arg("supers")),
                        entry("sigs", builder.map_new(a.str, L.body_record_type("sig"))),
                        entry("pool", pool_new(builder, L, a)),
                        entry("fields", builder.list_new(L.body_record_type("fdef"))),
                        entry(
                            "methods", builder.list_new(builder.lower(builder.field(builder.use("ob_method"), "type")))
                        ),
                        entry("bsms", builder.list_new(L.body_record_type("bsm_entry"))),
                        entry("bsm_keys", builder.map_new(a.str, a.int_box)),
                        entry("source", builder.list_new(a.str)),
                        entry("permitted", builder.list_new(a.str)),
                    ),
                )
            ),
        ),
    )
    for kind, fields in CONST_KINDS.items():
        if kind == "handle":
            L.define_function(
                top,
                "c_handle",
                L.record_type("handle_args"),
                L.union_type("const"),
                builder.sequence(
                    builder.return_(
                        L.union_value(
                            "const", "handle", L.make("c_handle", *[entry(name, a.arg(name)) for name, _ in fields])
                        )
                    )
                ),
            )
            continue
        ((fname, ftype),) = fields
        L.define_function(
            top,
            "c_" + kind,
            a.ty(ftype),
            L.union_type("const"),
            builder.sequence(
                builder.return_(L.union_value("const", kind, L.make("c_" + kind, entry(fname, builder.use("arg")))))
            ),
        )


def module(builder):
    top = [
        builder.let("cf", builder.import_local("cf", classfile.FILE)),
        builder.let("ibd", builder.import_local("ibd", inarybay_dynamic.FILE)),
        builder.let("d", builder.define()),
        builder.option_type_let(),
    ]
    L = Library(builder, QUAL, "jvm_asm")
    a = A(builder, L)
    records(builder, L, a, top)
    for name in FUNCTIONS:
        L.declare(top, name)
    pool_functions(builder, L, a, top)
    helper_functions(builder, L, a, top)
    effect_function(builder, L, a, top)
    layout_functions(builder, L, a, top)
    analyze_function(builder, L, a, top)
    method_object(builder, L, a, top)
    class_object(builder, L, a, top)
    top_functions(builder, L, a, top)
    top.append(builder.finish(builder.use("d")))
    consts = ["c_int", "c_long", "c_float", "c_double", "c_string", "c_class", "c_mtype", "c_handle"]
    arg_types = ["class_args", "member_args", "indy_args", "tswitch_args", "lswitch_args", "handle_args", "handler"]
    top.append(
        builder.return_(
            builder.record(
                entry("class_new", builder.use("class_new")),
                *[entry(name, builder.use(name)) for name in consts],
                entry("ops", builder.record(*[entry(name, builder.int_of(op)) for name, op, _ in opcodes.OPCODES])),
                entry("access", builder.record(*[entry(k, builder.int_of(v)) for k, v in asm_tables.ACCESS.items()])),
                entry(
                    "handle_kinds",
                    builder.record(*[entry(k, builder.int_of(v)) for k, v in asm_tables.HANDLE_KINDS.items()]),
                ),
                entry(
                    "array_types",
                    builder.record(*[entry(k, builder.int_of(v)) for k, v in asm_tables.ARRAY_TYPES.items()]),
                ),
                entry("class_type", builder.field(builder.use("ob_cls"), "type")),
                entry("method_type", builder.field(builder.use("ob_method"), "type")),
                entry("const_type", L.union_type("const")),
                entry("error_type", L.record_type("error")),
                *[entry(name + "_type", L.record_type(name)) for name in arg_types],
            )
        )
    )
    return top
