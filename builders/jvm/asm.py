"""jvm-asm.atz: an assembler over jvm-classfile.atz on the dynamic target: what ASM's ClassWriter does for the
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

from ..eco_mb import p
from ..model import inarybay_dynamic
from ..model.iby import Lib
from ..target_mb import body, ret_m
from . import asm_tables, classfile, opcodes
from .asm_tables import OP, int_switch

FILE = "jvm-asm.atz"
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

    def __init__(self, e, L):
        self.e = e
        self.L = L
        self.int = L.int_t()
        self.long = L.long_t()
        self.str = L.str_t()
        self.bool = L.bool_t()
        self.ub = L.ubyte_t()
        self.us = e.mb.builtin("types", "ushort")
        self.ui = e.mb.builtin("types", "uint")
        self.ul = e.mb.builtin("types", "ulong")
        self.bytes = L.ubytes_t()
        self.ints = e.list_type(self.int)
        # map values are boxed
        self.int_box = e.mb.types_int_box()

    def ty(self, name):
        """A field type by its short name (signatures, module level)."""
        if name == "vt":
            return self.L.UT("vt")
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
        return self.e.int_of(x)

    def us_of(self, x):
        return self.e.call_m(x, "wrap", self.us)

    def ub_of(self, x):
        return self.e.call_m(x, "wrap", self.ub)

    def cf(self, *fs):
        """A member of the class file library, lowered into a body."""
        return self.e.lower(self.e.fld(self.e.v("cf"), *fs))

    def cf_t(self, name):
        return self.cf("types", name)

    def cf_sig(self, name):
        """A type of the class file library in a signature (module level: not lowered)."""
        return self.e.fld(self.e.v("cf"), "types", name)

    def ctor(self, union, variant, payload):
        return self.e.call(self.cf("ctors", union + "_" + variant), payload)

    def vt(self, tag, **fields):
        """A verification type value."""
        L = self.L
        if tag in VT_UNITS:
            return L.uv("vt", tag, L.mk("vt_unit"))
        return L.uv("vt", tag, L.mk("vt_" + tag, *[p(k, v) for k, v in fields.items()]))

    def ai(self, kind, **fields):
        """An assembler instruction value."""
        L = self.L
        return L.uv("ainsn", kind, L.mk("ai_" + kind, *[p(k, v) for k, v in fields.items()]))

    def is_tag(self, value, union, tag):
        """Whether the union value `value` is the variant `tag`."""
        e, L = self.e, self.L
        return e.mb.match_of(value, e.s("__it" + _k()), [(e.s(tag), L.true())], L.false())

    def match(self, value, key, arms, fallback):
        e = self.e
        return e.mb.match_of(value, e.s(key), [(e.s(tag), expr) for tag, expr in arms], fallback)

    def get(self, list_, i):
        return self.e.call_m(list_, "get", i)

    def set_at(self, list_, i, v):
        return self.e.call_m(list_, "set", self.e.tup(i, v))

    def length(self, list_):
        return self.e.fld(list_, "len")

    def add(self, a, b):
        return self.e.mb.operator_add(a, b)

    def sub(self, a, b):
        return self.e.mb.operator_sub(a, b)

    def mul(self, a, b):
        return self.e.mb.operator_mul(a, b)

    def lt(self, a, b):
        return self.e.mb.operator_lt(a, b)

    def gt(self, a, b):
        return self.e.mb.operator_gt(a, b)

    def ge(self, a, b):
        return self.e.mb.operator_ge(a, b)

    def le(self, a, b):
        return self.e.mb.operator_le(a, b)

    def band(self, a, b):
        return self.e.mb.operator_and(a, b)

    def shr(self, a, b):
        return self.e.mb.operator_ushr(a, b)

    def rem(self, a, b):
        return self.e.mb.operator_mod(a, b)

    def set(self, place, v):
        return self.e.mb.set(place, v)

    def argn(self, i):
        return self.L.argn(i)

    def arg(self, *fs):
        return self.L.arg(*fs)

    def inner(self, *fs):
        return self.e.fld(self.e.v("inner"), *fs)

    def stat_max(self, stats, index, v):
        """`stats[index] = max(stats[index], v)` (stats: [max_stack, max_locals])."""
        return self.e.if_only(self.gt(v, self.get(stats, self.n(index))), self.set_at(stats, self.n(index), v))

    def height(self, f):
        return self.get(self.e.fld(f, "hd"), self.n(0))

    def depth(self, f):
        return self.get(self.e.fld(f, "hd"), self.n(1))

    def set_height(self, f, v):
        return self.set_at(self.e.fld(f, "hd"), self.n(0), v)

    def set_depth(self, f, v):
        return self.set_at(self.e.fld(f, "hd"), self.n(1), v)

    def pad(self, pos):
        """The padding to a 4-byte boundary at `pos`."""
        return self.rem(self.sub(self.n(4), self.rem(pos, self.n(4))), self.n(4))


# --- records and unions ---


def records(e, L, a, top):
    L.record(top, "vt_unit")
    L.impl(top, "vt_unit")
    L.record(top, "vt_uninit")
    L.impl(top, "vt_uninit", p("offset", a.int), p("name", a.str))
    L.record(top, "vt_object")
    L.impl(top, "vt_object", p("name", a.str))
    L.union(top, "vt")
    for tag in VT_UNITS:
        L.variant(top, "vt", tag, "vt_unit")
    L.variant(top, "vt", "uninit", "vt_uninit")
    L.variant(top, "vt", "object", "vt_object")
    for kind, fields in AI_KINDS.items():
        L.record(top, "ai_" + kind)
        L.impl(top, "ai_" + kind, *[p(name, a.ty(t)) for name, t in fields])
    L.union(top, "ainsn")
    for kind in AI_KINDS:
        L.variant(top, "ainsn", kind, "ai_" + kind)
    for kind, fields in CONST_KINDS.items():
        L.record(top, "c_" + kind)
        L.impl(top, "c_" + kind, *[p(name, a.ty(t)) for name, t in fields])
    L.union(top, "const")
    for kind in CONST_KINDS:
        L.variant(top, "const", kind, "c_" + kind)
    vts = e.list_type(L.UT("vt"))
    L.record(top, "frame")
    L.impl(top, "frame", p("locals", vts), p("stack", vts), p("hd", a.ints))
    L.record(top, "sig")
    L.impl(top, "sig", p("args", vts), p("ret", L.opt_t(L.UT("vt"))))
    L.record(top, "parsed")
    L.impl(top, "parsed", p("t", L.UT("vt")), p("next", a.int))
    L.record(top, "handler")
    L.impl(top, "handler", p("start", a.int), p("end", a.int), p("handler", a.int), p("catch", L.opt_t(a.str)))
    L.record(top, "fdef")
    L.impl(top, "fdef", p("name", a.str), p("desc", a.str), p("flags", a.int))
    L.record(top, "bsm_entry")
    L.impl(top, "bsm_entry", p("handle", a.int), p("args", a.ints))
    L.record(top, "error")
    L.impl(top, "error", p("message", a.str))
    L.record(top, "layout")
    L.impl(
        top,
        "layout",
        p("offsets", a.ints),
        p("label_pos", a.ints),
        p("label_index", a.ints),
        p("wide", e.list_type(a.bool)),
        p("size", a.ints),
    )
    L.record(top, "flow")
    L.impl(
        top,
        "flow",
        p("frames", e.list_type(L.T("frame"))),
        p("has", e.list_type(a.bool)),
        p("targets", e.list_type(a.bool)),
    )
    L.record(top, "pstate")
    L.impl(
        top,
        "pstate",
        p("entries", e.list_type(e.fld(e.v("cf"), "types", "CpEntry"))),
        p("keys", e.map_type(a.str, a.int_box)),
        p("slots", a.ints),
    )
    L.record(top, "class_args")
    L.impl(
        top,
        "class_args",
        p("name", a.str),
        p("super_name", a.str),
        p("interfaces", e.list_type(a.str)),
        p("flags", a.int),
        p("major", a.int),
        p("supers", e.map_type(a.str, a.str)),
    )
    L.record(top, "member_args")
    L.impl(top, "member_args", p("name", a.str), p("desc", a.str), p("flags", a.int))
    L.record(top, "indy_args")
    L.impl(
        top,
        "indy_args",
        p("name", a.str),
        p("desc", a.str),
        p("handle", L.UT("const")),
        p("args", e.list_type(L.UT("const"))),
    )
    L.record(top, "tswitch_args")
    L.impl(top, "tswitch_args", p("default", a.int), p("low", a.int), p("high", a.int), p("targets", a.ints))
    L.record(top, "lswitch_args")
    L.impl(top, "lswitch_args", p("default", a.int), p("matches", a.ints), p("targets", a.ints))
    L.record(top, "handle_args")
    L.impl(
        top,
        "handle_args",
        p("kind", a.int),
        p("owner", a.str),
        p("name", a.str),
        p("desc", a.str),
        p("itf", a.bool),
    )
    L.record(top, "analyze_args")
    L.impl(
        top,
        "analyze_args",
        p("insns", e.list_type(L.UT("ainsn"))),
        p("lay", L.T("layout")),
        p("handlers", e.list_type(L.T("handler"))),
        p("desc", a.str),
        p("is_static", a.bool),
        p("is_init", a.bool),
        p("cls_name", a.str),
        p("stats", a.ints),
        p("supers", e.map_type(a.str, a.str)),
        p("sigs", e.map_type(a.str, L.T("sig"))),
    )
    L.record(top, "effect_args")
    L.impl(
        top,
        "effect_args",
        p("f", L.T("frame")),
        p("insn", L.UT("ainsn")),
        p("offset", a.int),
        p("cls_name", a.str),
        p("stats", a.ints),
        p("sigs", e.map_type(a.str, L.T("sig"))),
    )
    L.record(top, "check_args")
    L.impl(
        top,
        "check_args",
        p("insns", e.list_type(L.UT("ainsn"))),
        p("lay", L.T("layout")),
        p("handlers", e.list_type(L.T("handler"))),
        p("nlabels", a.int),
    )


# --- the constant pool: functions over `pstate` ---


def pool_functions(e, L, a, top):
    """`pstate {entries, keys, slots: [next]}` interns constant pool entries by a canonical key; a `Long` or `Double`
    takes two slots. `p_<kind>((st, ...))` -> the entry's index."""
    pst = L.T("pstate")
    st = a.argn(0)
    L.func(
        top,
        "p_intern",
        e.tup(pst, a.str, a.cf_sig("CpEntry"), a.int),
        a.int,
        body(
            e,
            e.if_only(
                e.call_m(e.fld(st, "keys"), "has", a.argn(1)),
                ret_m(e, e.mb.as_(e.call_m(e.fld(st, "keys"), "get", a.argn(1)), a.int)),
            ),
            e.let("__index", a.get(e.fld(st, "slots"), a.n(0))),
            e.push(e.fld(st, "entries"), a.argn(2)),
            e.call_m(e.fld(st, "keys"), "put", e.tup(a.argn(1), e.mb.as_(e.v("__index"), a.int_box))),
            a.set_at(e.fld(st, "slots"), a.n(0), a.add(e.v("__index"), a.argn(3))),
            ret_m(e, e.v("__index")),
        ),
    )

    def intern(key, entry, width):
        return L.call("p_intern", st, key, entry, a.n(width))

    def call(name, *args):
        return L.call(name, st, *args)

    L.func(
        top,
        "p_utf8",
        e.tup(pst, a.str),
        a.int,
        e.seq(
            e.ret(
                intern(
                    e.cat(e.s("U:"), a.argn(1)), a.ctor("CpEntry", "Utf8", e.call(a.cf("mutf8_encode"), a.argn(1))), 1
                )
            )
        ),
    )
    for name, tag, prefix in [
        ("p_class", "Class", "C:"),
        ("p_string", "String", "S:"),
        ("p_method_type", "MethodType", "T:"),
    ]:
        L.func(
            top,
            name,
            e.tup(pst, a.str),
            a.int,
            e.seq(
                e.ret(
                    intern(e.cat(e.s(prefix), a.argn(1)), a.ctor("CpEntry", tag, a.us_of(call("p_utf8", a.argn(1)))), 1)
                )
            ),
        )
    for name, tag, prefix, t_, width in [
        ("p_int", "Integer", "I:", a.int, 1),
        ("p_long", "Long", "J:", a.long, 2),
        ("p_float", "Float", "F:", a.ui, 1),
        ("p_double", "Double", "D:", a.ul, 2),
    ]:
        L.func(
            top,
            name,
            e.tup(pst, t_),
            a.int,
            e.seq(e.ret(intern(e.cat(e.s(prefix), e.to_str(a.argn(1))), a.ctor("CpEntry", tag, a.argn(1)), width))),
        )
    L.func(
        top,
        "p_nat",
        e.tup(pst, a.str, a.str),
        a.int,
        e.seq(
            e.ret(
                intern(
                    e.cat(e.s("N:"), a.argn(1), e.s(":"), a.argn(2)),
                    a.ctor(
                        "CpEntry",
                        "NameAndType",
                        e.mb.as_(
                            e.rec(
                                p("name_index", a.us_of(call("p_utf8", a.argn(1)))),
                                p("descriptor_index", a.us_of(call("p_utf8", a.argn(2)))),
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
            e.mb.as_(
                e.rec(
                    p("class_index", a.us_of(call("p_class", a.argn(1)))),
                    p("name_and_type_index", a.us_of(call("p_nat", a.argn(2), a.argn(3)))),
                ),
                a.cf_t("MemberRef"),
            ),
        )

    L.func(
        top,
        "p_field_ref",
        e.tup(pst, a.str, a.str, a.str),
        a.int,
        e.seq(
            e.ret(
                intern(
                    e.cat(e.s("FR:"), a.argn(1), e.s("."), a.argn(2), e.s(":"), a.argn(3)), member_ref("Fieldref"), 1
                )
            )
        ),
    )
    L.func(
        top,
        "p_method_ref",
        e.tup(pst, a.str, a.str, a.str, a.bool),
        a.int,
        e.seq(
            e.ret(
                e.if_else(
                    a.argn(4),
                    intern(
                        e.cat(e.s("IMR:"), a.argn(1), e.s("."), a.argn(2), e.s(":"), a.argn(3)),
                        member_ref("InterfaceMethodref"),
                        1,
                    ),
                    intern(
                        e.cat(e.s("MR:"), a.argn(1), e.s("."), a.argn(2), e.s(":"), a.argn(3)),
                        member_ref("Methodref"),
                        1,
                    ),
                )
            )
        ),
    )

    def h(f):
        return e.fld(a.argn(1), f)

    L.func(
        top,
        "p_handle",
        e.tup(pst, L.T("handle_args")),
        a.int,
        e.seq(
            e.let(
                "__itf",
                e.if_else(e.eq(h("kind"), a.n(asm_tables.HANDLE_KINDS["invoke_interface"])), L.true(), h("itf")),
            ),
            e.ret(
                intern(
                    e.cat(
                        e.s("H:"),
                        e.to_str(h("kind")),
                        e.s(":"),
                        h("owner"),
                        e.s("."),
                        h("name"),
                        e.s(":"),
                        h("desc"),
                        e.if_else(e.v("__itf"), e.dstr(":i"), e.dstr("")),
                    ),
                    a.ctor(
                        "CpEntry",
                        "MethodHandle",
                        e.mb.as_(
                            e.rec(
                                p("reference_kind", a.ub_of(h("kind"))),
                                p(
                                    "reference_index",
                                    a.us_of(
                                        e.if_else(
                                            a.le(h("kind"), a.n(4)),
                                            call("p_field_ref", h("owner"), h("name"), h("desc")),
                                            call("p_method_ref", h("owner"), h("name"), h("desc"), e.v("__itf")),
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
    L.func(
        top,
        "p_indy",
        e.tup(pst, a.int, a.str, a.str),
        a.int,
        e.seq(
            e.ret(
                intern(
                    e.cat(e.s("ID:"), e.to_str(a.argn(1)), e.s(":"), a.argn(2), e.s(":"), a.argn(3)),
                    a.ctor(
                        "CpEntry",
                        "InvokeDynamic",
                        e.mb.as_(
                            e.rec(
                                p("bootstrap_method_attr_index", a.us_of(a.argn(1))),
                                p("name_and_type_index", a.us_of(call("p_nat", a.argn(2), a.argn(3)))),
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
        return e.fld(e.v("__c"), f)

    L.func(
        top,
        "p_const",
        e.tup(pst, L.UT("const")),
        a.int,
        e.seq(
            e.ret(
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
                                L.mk(
                                    "handle_args",
                                    p("kind", c("kind")),
                                    p("owner", c("owner")),
                                    p("name", c("name")),
                                    p("desc", c("desc")),
                                    p("itf", c("itf")),
                                ),
                            ),
                        ),
                    ],
                    None,
                )
            )
        ),
    )


def pool_new(e, L, a):
    """A new pool (slot 1 is the first entry), in a body."""
    return L.mk(
        "pstate",
        p("entries", e.list_new(a.cf_t("CpEntry"))),
        p("keys", e.map_new(a.str, a.int_box)),
        p("slots", e.list_new(a.int, a.n(1))),
    )


# --- helper functions: bytes, descriptors, verification types, frames ---


def helper_functions(e, L, a, top):
    vt_t = L.UT("vt")

    def byte_of(x):
        return a.ub_of(a.band(x, a.n(0xFF)))

    L.func(top, "put_u1", e.tup(a.bytes, a.int), None, e.push(a.argn(0), byte_of(a.argn(1))))
    L.func(
        top,
        "put_u2",
        e.tup(a.bytes, a.int),
        None,
        e.seq(e.push(a.argn(0), byte_of(a.shr(a.argn(1), a.n(8)))), e.push(a.argn(0), byte_of(a.argn(1)))),
    )
    L.func(
        top,
        "put_u4",
        e.tup(a.bytes, a.int),
        None,
        e.seq(
            *[e.push(a.argn(0), byte_of(a.shr(a.argn(1), a.n(sh)))) for sh in [24, 16, 8]],
            e.push(a.argn(0), byte_of(a.argn(1))),
        ),
    )
    # bytes [i, j) of a byte list
    L.func(
        top,
        "sub_bytes",
        e.tup(a.bytes, a.int, a.int),
        a.bytes,
        e.seq(
            e.let("__out", e.list_new(a.ub)),
            e.let("__k", a.argn(1)),
            L.while_(
                "__sb",
                a.lt(e.v("__k"), a.argn(2)),
                e.push(e.v("__out"), a.get(a.argn(0), e.v("__k"))),
                e.incr(e.v("__k")),
            ),
            e.ret(e.v("__out")),
        ),
    )

    def at(b, i):
        return e.call_m(a.get(b, i), "wrap", a.int)

    def semicolon(b, i):
        """The index of the `;` at or after `i`."""
        k = _k()
        return L.block(
            "__sc" + k,
            e.let("__j" + k, i),
            L.while_("__scl" + k, e.not_(e.eq(at(b, e.v("__j" + k)), a.n(59))), e.incr(e.v("__j" + k))),
            e.v("__j" + k),
        )

    def parsed(t, nxt):
        return L.mk("parsed", p("t", t), p("next", nxt))

    def name_of(b, i, j):
        return e.call(a.cf("mutf8_decode"), L.call("sub_bytes", b, i, j))

    # one field type of a descriptor's bytes at `i`: its verification type and the index after it
    L.func(
        top,
        "desc_type",
        e.tup(a.bytes, a.int),
        L.T("parsed"),
        body(
            e,
            e.let("__b", a.argn(0)),
            e.let("__i", a.argn(1)),
            e.let("__c", at(e.v("__b"), e.v("__i"))),
            e.let("__one", a.add(e.v("__i"), a.n(1))),
            e.if_only(e.eq(e.v("__c"), a.n(74)), ret_m(e, parsed(a.vt("long"), e.v("__one")))),
            e.if_only(e.eq(e.v("__c"), a.n(68)), ret_m(e, parsed(a.vt("double"), e.v("__one")))),
            e.if_only(e.eq(e.v("__c"), a.n(70)), ret_m(e, parsed(a.vt("float"), e.v("__one")))),
            e.if_only(
                e.eq(e.v("__c"), a.n(76)),
                e.seq(
                    e.let("__end", semicolon(e.v("__b"), e.v("__one"))),
                    ret_m(
                        e,
                        parsed(
                            a.vt("object", name=name_of(e.v("__b"), e.v("__one"), e.v("__end"))),
                            a.add(e.v("__end"), a.n(1)),
                        ),
                    ),
                ),
            ),
            e.if_only(
                e.eq(e.v("__c"), a.n(91)),
                e.seq(
                    # an array: its whole descriptor is the type's name
                    e.let("__j", e.v("__i")),
                    L.while_("__dims", e.eq(at(e.v("__b"), e.v("__j")), a.n(91)), e.incr(e.v("__j"))),
                    e.let(
                        "__end",
                        e.if_else(
                            e.eq(at(e.v("__b"), e.v("__j")), a.n(76)),
                            a.add(semicolon(e.v("__b"), e.v("__j")), a.n(1)),
                            a.add(e.v("__j"), a.n(1)),
                        ),
                    ),
                    ret_m(e, parsed(a.vt("object", name=name_of(e.v("__b"), e.v("__i"), e.v("__end"))), e.v("__end"))),
                ),
            ),
            # B C I S Z
            ret_m(e, parsed(a.vt("int"), e.v("__one"))),
        ),
    )
    L.func(
        top,
        "field_type",
        a.str,
        vt_t,
        e.seq(e.ret(e.fld(L.call("desc_type", e.call(a.cf("mutf8_encode"), e.v("arg")), a.n(0)), "t"))),
    )
    # a method descriptor's signature, parsed once per descriptor (`sigs` the cache shared by a class's methods)
    sigs_t = e.map_type(a.str, L.T("sig"))
    L.func(
        top,
        "method_sig",
        e.tup(sigs_t, a.str),
        L.T("sig"),
        body(
            e,
            e.if_only(
                e.call_m(a.argn(0), "has", a.argn(1)),
                ret_m(e, e.call_m(a.argn(0), "get", a.argn(1))),
            ),
            e.let("__b", e.call(a.cf("mutf8_encode"), a.argn(1))),
            e.let("__args", e.list_new(e.lower(vt_t))),
            e.let("__i", a.n(1)),
            L.while_(
                "__ms",
                e.not_(e.eq(at(e.v("__b"), e.v("__i")), a.n(41))),
                e.let("__p", L.call("desc_type", e.v("__b"), e.v("__i"))),
                e.push(e.v("__args"), e.fld(e.v("__p"), "t")),
                a.set(e.v("__i"), e.fld(e.v("__p"), "next")),
            ),
            e.let(
                "__sig",
                L.mk(
                    "sig",
                    p("args", e.v("__args")),
                    p(
                        "ret",
                        e.if_else(
                            e.eq(at(e.v("__b"), a.add(e.v("__i"), a.n(1))), a.n(86)),
                            L.none(e.lower(vt_t)),
                            L.some(
                                e.lower(vt_t),
                                e.fld(L.call("desc_type", e.v("__b"), a.add(e.v("__i"), a.n(1))), "t"),
                            ),
                        ),
                    ),
                ),
            ),
            e.call_m(a.argn(0), "put", e.tup(a.argn(1), e.v("__sig"))),
            ret_m(e, e.v("__sig")),
        ),
    )
    # the element type of an array type (a null array yields null)
    L.func(
        top,
        "array_elem",
        vt_t,
        vt_t,
        e.seq(
            e.ret(
                a.match(
                    e.v("arg"),
                    "__ae",
                    [
                        ("null", a.vt("null")),
                        (
                            "object",
                            L.block(
                                "__aeb",
                                e.let("__b", e.call(a.cf("mutf8_encode"), e.fld(e.v("__ae"), "name"))),
                                e.if_only(
                                    e.not_(e.eq(at(e.v("__b"), a.n(0)), a.n(91))),
                                    L.panic(e.s("an array element is loaded from "), e.fld(e.v("__ae"), "name")),
                                ),
                                e.fld(L.call("desc_type", e.v("__b"), a.n(1)), "t"),
                            ),
                        ),
                    ],
                    L.panic(e.s("an array element is loaded from a non-reference")),
                )
            )
        ),
    )
    # the descriptor of a class name (an array name is its own descriptor)
    L.func(
        top,
        "class_desc",
        a.str,
        a.str,
        e.seq(
            e.ret(
                e.if_else(
                    e.eq(at(e.call(a.cf("mutf8_encode"), e.v("arg")), a.n(0)), a.n(91)),
                    e.v("arg"),
                    e.cat(e.s("L"), e.v("arg"), e.s(";")),
                )
            )
        ),
    )
    L.func(
        top,
        "vt_width",
        vt_t,
        a.int,
        e.seq(e.ret(a.match(e.v("arg"), "__w", [("long", a.n(2)), ("double", a.n(2))], a.n(1)))),
    )
    L.func(
        top,
        "arg_slots",
        L.T("sig"),
        a.int,
        e.seq(
            e.let("__n", a.n(0)),
            e.foreach(a.arg("args"), "__t", a.set(e.v("__n"), a.add(e.v("__n"), L.call("vt_width", e.v("__t"))))),
            e.ret(e.v("__n")),
        ),
    )
    # equality of verification types
    L.func(
        top,
        "vt_same",
        e.tup(vt_t, vt_t),
        a.bool,
        e.seq(
            e.ret(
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
                                [("uninit", e.eq(e.fld(e.v("__x"), "offset"), e.fld(e.v("__y"), "offset")))],
                                L.false(),
                            ),
                        ),
                        (
                            "object",
                            a.match(
                                a.argn(1),
                                "__y",
                                [("object", e.eq(e.fld(e.v("__x"), "name"), e.fld(e.v("__y"), "name")))],
                                L.false(),
                            ),
                        ),
                    ],
                    None,
                )
            )
        ),
    )
    supers_t = e.map_type(a.str, a.str)

    def super_of(name):
        """The superclass of `name` through `supers` (`java/lang/Object` for a name it does not know)."""
        return e.if_else(e.call_m(a.argn(2), "has", name), e.call_m(a.argn(2), "get", name), e.dstr(OBJECT))

    def elem_name(bytes_, key):
        """The element of the array type `bytes_` as a class name: none for a primitive element."""
        return a.match(
            e.fld(L.call("desc_type", bytes_, a.n(1)), "t"),
            key,
            [("object", L.some(a.str, e.fld(e.v(key), "name")))],
            L.none(a.str),
        )

    # the nearest common superclass of two class names (arrays join by element)
    L.func(
        top,
        "join_names",
        e.tup(a.str, a.str, supers_t),
        a.str,
        body(
            e,
            e.if_only(e.eq(a.argn(0), a.argn(1)), ret_m(e, a.argn(0))),
            e.let("__bx", e.call(a.cf("mutf8_encode"), a.argn(0))),
            e.let("__by", e.call(a.cf("mutf8_encode"), a.argn(1))),
            e.let("__ax", e.eq(at(e.v("__bx"), a.n(0)), a.n(91))),
            e.let("__ay", e.eq(at(e.v("__by"), a.n(0)), a.n(91))),
            e.if_only(
                e.if_else(e.v("__ax"), e.v("__ay"), L.false()),
                e.seq(
                    e.let("__ex", elem_name(e.v("__bx"), "__enx")),
                    e.let("__ey", elem_name(e.v("__by"), "__eny")),
                    e.match_of(
                        e.v("__ex"),
                        "__nx",
                        None,
                        p(
                            "some",
                            e.match_of(
                                e.v("__ey"),
                                "__ny",
                                None,
                                p(
                                    "some",
                                    ret_m(
                                        e,
                                        e.cat(
                                            e.s("["),
                                            L.call(
                                                "class_desc", L.call("join_names", e.v("__nx"), e.v("__ny"), a.argn(2))
                                            ),
                                        ),
                                    ),
                                ),
                                p("none", ret_m(e, e.dstr(OBJECT))),
                            ),
                        ),
                        p("none", ret_m(e, e.dstr(OBJECT))),
                    ),
                ),
            ),
            e.if_only(e.if_else(e.v("__ax"), L.true(), e.v("__ay")), ret_m(e, e.dstr(OBJECT))),
            # the chain of x up to java/lang/Object, then the first of y's chain in it
            e.let("__chain", e.list_new(a.str, a.argn(0))),
            e.let("__c", a.argn(0)),
            L.while_(
                "__jc",
                e.not_(e.eq(e.v("__c"), e.dstr(OBJECT))),
                a.set(e.v("__c"), super_of(e.v("__c"))),
                e.push(e.v("__chain"), e.v("__c")),
            ),
            e.let("__d", a.argn(1)),
            L.while_(
                "__jd",
                L.true(),
                e.foreach(e.v("__chain"), "__cn", e.if_only(e.eq(e.v("__cn"), e.v("__d")), ret_m(e, e.v("__d")))),
                a.set(e.v("__d"), super_of(e.v("__d"))),
            ),
            ret_m(e, e.dstr(OBJECT)),
        ),
    )
    # the join of two verification types
    L.func(
        top,
        "vt_merge",
        e.tup(vt_t, vt_t, supers_t),
        vt_t,
        body(
            e,
            e.if_only(L.call("vt_same", a.argn(0), a.argn(1)), ret_m(e, a.argn(0))),
            ret_m(
                e,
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
                                                e.fld(e.v("__x"), "name"),
                                                e.fld(e.v("__y"), "name"),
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
    frame_t = L.T("frame")
    L.func(
        top,
        "frame_copy",
        frame_t,
        frame_t,
        e.seq(
            e.let("__l", e.list_new(e.lower(vt_t))),
            e.foreach(a.arg("locals"), "__t", e.push(e.v("__l"), e.v("__t"))),
            e.let("__s", e.list_new(e.lower(vt_t))),
            L.for_range("__fc", "__k", a.height(e.v("arg")), e.push(e.v("__s"), a.get(a.arg("stack"), e.v("__k")))),
            e.ret(
                L.mk(
                    "frame",
                    p("locals", e.v("__l")),
                    p("stack", e.v("__s")),
                    p("hd", e.list_new(a.int, a.height(e.v("arg")), a.depth(e.v("arg")))),
                )
            ),
        ),
    )
    # merges `src` into `dst` (both frames); whether `dst` changed
    L.func(
        top,
        "frame_merge",
        e.tup(frame_t, frame_t, supers_t),
        a.bool,
        e.seq(
            e.let("__dst", a.argn(0)),
            e.let("__src", a.argn(1)),
            e.let("__changed", e.list_new(a.int, a.n(0))),
            e.let("__dl", e.fld(e.v("__dst"), "locals")),
            e.let("__sl", e.fld(e.v("__src"), "locals")),
            L.for_range(
                "__fm",
                "__k",
                a.length(e.v("__dl")),
                e.let(
                    "__m",
                    e.if_else(
                        a.lt(e.v("__k"), a.length(e.v("__sl"))),
                        L.call("vt_merge", a.get(e.v("__dl"), e.v("__k")), a.get(e.v("__sl"), e.v("__k")), a.argn(2)),
                        a.vt("top"),
                    ),
                ),
                e.if_only(
                    e.not_(L.call("vt_same", e.v("__m"), a.get(e.v("__dl"), e.v("__k")))),
                    e.seq(a.set_at(e.v("__dl"), e.v("__k"), e.v("__m")), a.set_at(e.v("__changed"), a.n(0), a.n(1))),
                ),
            ),
            e.if_only(
                e.not_(e.eq(a.height(e.v("__dst")), a.height(e.v("__src")))),
                L.panic(e.s("stack heights differ where paths join")),
            ),
            L.for_range(
                "__fs",
                "__k",
                a.height(e.v("__dst")),
                e.let(
                    "__m",
                    L.call(
                        "vt_merge",
                        a.get(e.fld(e.v("__dst"), "stack"), e.v("__k")),
                        a.get(e.fld(e.v("__src"), "stack"), e.v("__k")),
                        a.argn(2),
                    ),
                ),
                e.if_only(
                    e.not_(L.call("vt_same", e.v("__m"), a.get(e.fld(e.v("__dst"), "stack"), e.v("__k")))),
                    e.seq(
                        a.set_at(e.fld(e.v("__dst"), "stack"), e.v("__k"), e.v("__m")),
                        a.set_at(e.v("__changed"), a.n(0), a.n(1)),
                    ),
                ),
            ),
            e.ret(e.eq(a.get(e.v("__changed"), a.n(0)), a.n(1))),
        ),
    )
    L.func(
        top,
        "st_pop",
        frame_t,
        vt_t,
        e.seq(
            e.let("__f", e.v("arg")),
            e.if_only(e.eq(a.height(e.v("__f")), a.n(0)), L.panic(e.s("the operand stack is empty"))),
            a.set_height(e.v("__f"), a.sub(a.height(e.v("__f")), a.n(1))),
            e.let("__v", a.get(e.fld(e.v("__f"), "stack"), a.height(e.v("__f")))),
            a.set_depth(e.v("__f"), a.sub(a.depth(e.v("__f")), L.call("vt_width", e.v("__v")))),
            e.ret(e.v("__v")),
        ),
    )
    L.func(
        top,
        "st_push",
        e.tup(frame_t, vt_t, a.ints),
        None,
        e.seq(
            e.let("__f", a.argn(0)),
            e.if_else(
                a.lt(a.height(e.v("__f")), a.length(e.fld(e.v("__f"), "stack"))),
                a.set_at(e.fld(e.v("__f"), "stack"), a.height(e.v("__f")), a.argn(1)),
                e.push(e.fld(e.v("__f"), "stack"), a.argn(1)),
            ),
            a.set_height(e.v("__f"), a.add(a.height(e.v("__f")), a.n(1))),
            a.set_depth(e.v("__f"), a.add(a.depth(e.v("__f")), L.call("vt_width", a.argn(1)))),
            a.stat_max(a.argn(2), 0, a.depth(e.v("__f"))),
        ),
    )

    def is_wide(v):
        return a.match(v, "__iw" + _k(), [("long", L.true()), ("double", L.true())], L.false())

    L.func(
        top,
        "set_local",
        e.tup(frame_t, a.int, vt_t, a.ints),
        None,
        e.seq(
            e.let("__l", e.fld(a.argn(0), "locals")),
            e.let("__i", a.argn(1)),
            e.let("__v", a.argn(2)),
            e.let("__need", e.if_else(is_wide(e.v("__v")), a.add(e.v("__i"), a.n(2)), a.add(e.v("__i"), a.n(1)))),
            L.while_("__sl", a.lt(a.length(e.v("__l")), e.v("__need")), e.push(e.v("__l"), a.vt("top"))),
            # a wide value's second slot is the `top` after it: overwriting either slot of a wide value loses the
            # value, and a wide value written over a wide value's first slot loses that one's second slot too
            e.if_only(
                e.if_else(a.gt(e.v("__i"), a.n(0)), is_wide(a.get(e.v("__l"), a.sub(e.v("__i"), a.n(1)))), L.false()),
                a.set_at(e.v("__l"), a.sub(e.v("__i"), a.n(1)), a.vt("top")),
            ),
            e.if_only(
                is_wide(a.get(e.v("__l"), e.v("__i"))),
                a.set_at(e.v("__l"), a.add(e.v("__i"), a.n(1)), a.vt("top")),
            ),
            e.if_only(
                e.if_else(
                    is_wide(e.v("__v")),
                    e.if_else(
                        a.lt(a.add(e.v("__i"), a.n(2)), a.length(e.v("__l"))),
                        is_wide(a.get(e.v("__l"), a.add(e.v("__i"), a.n(1)))),
                        L.false(),
                    ),
                    L.false(),
                ),
                a.set_at(e.v("__l"), a.add(e.v("__i"), a.n(2)), a.vt("top")),
            ),
            a.set_at(e.v("__l"), e.v("__i"), e.v("__v")),
            e.if_only(is_wide(e.v("__v")), a.set_at(e.v("__l"), a.add(e.v("__i"), a.n(1)), a.vt("top"))),
            a.stat_max(a.argn(3), 1, a.length(e.v("__l"))),
        ),
    )
    L.func(
        top,
        "get_local",
        e.tup(frame_t, a.int),
        vt_t,
        e.seq(
            e.if_only(
                a.ge(a.argn(1), a.length(e.fld(a.argn(0), "locals"))),
                L.panic(e.s("local "), e.to_str(a.argn(1)), e.s(" is read before it is written")),
            ),
            e.ret(a.get(e.fld(a.argn(0), "locals"), a.argn(1))),
        ),
    )
    L.func(
        top,
        "pop_args",
        e.tup(frame_t, L.T("sig")),
        None,
        e.foreach(e.fld(a.argn(1), "args"), "__t", e.seq(e.let("__x", L.call("st_pop", a.argn(0))))),
    )
    L.func(
        top,
        "push_ret",
        e.tup(frame_t, L.T("sig"), a.ints),
        None,
        e.match_of(
            e.fld(a.argn(1), "ret"),
            "__r",
            None,
            p("some", L.call("st_push", a.argn(0), e.v("__r"), a.argn(2))),
            p("none", e.seq()),
        ),
    )
    # every occurrence of the type `from` becomes `to` (an object initialized)
    L.func(
        top,
        "init_object",
        e.tup(frame_t, vt_t, vt_t),
        None,
        e.seq(
            e.let("__f", a.argn(0)),
            L.for_range(
                "__il",
                "__k",
                a.length(e.fld(e.v("__f"), "locals")),
                e.if_only(
                    L.call("vt_same", a.get(e.fld(e.v("__f"), "locals"), e.v("__k")), a.argn(1)),
                    a.set_at(e.fld(e.v("__f"), "locals"), e.v("__k"), a.argn(2)),
                ),
            ),
            L.for_range(
                "__is",
                "__k",
                a.height(e.v("__f")),
                e.if_only(
                    L.call("vt_same", a.get(e.fld(e.v("__f"), "stack"), e.v("__k")), a.argn(1)),
                    a.set_at(e.fld(e.v("__f"), "stack"), e.v("__k"), a.argn(2)),
                ),
            ),
        ),
    )


# --- the effect of one instruction on a frame ---


def effect_function(e, L, a, top):
    f = e.v("__f")
    stats = a.arg("stats")

    def pop():
        return L.call("st_pop", f)

    def push(v):
        return L.call("st_push", f, v, stats)

    def drop():
        return e.let("__d" + _k(), pop())

    def pops(n):
        return e.seq(*[drop() for _ in range(n)])

    def dup_code(name):
        """The dup forms over operand categories (a wide type is category 2)."""

        def v(k):
            return e.v("__v" + str(k))

        def cat2(k):
            return e.eq(L.call("vt_width", v(k)), a.n(2))

        def pushes(*ks):
            return e.seq(*[push(v(k)) for k in ks])

        if name == "dup":
            return e.seq(e.let("__v1", pop()), pushes(1, 1))
        if name == "dup_x1":
            return e.seq(e.let("__v1", pop()), e.let("__v2", pop()), pushes(1, 2, 1))
        if name == "dup_x2":
            return e.seq(
                e.let("__v1", pop()),
                e.let("__v2", pop()),
                e.if_else(cat2(2), pushes(1, 2, 1), e.seq(e.let("__v3", pop()), pushes(1, 3, 2, 1))),
            )
        if name == "dup2":
            return e.seq(
                e.let("__v1", pop()),
                e.if_else(cat2(1), pushes(1, 1), e.seq(e.let("__v2", pop()), pushes(2, 1, 2, 1))),
            )
        if name == "dup2_x1":
            return e.seq(
                e.let("__v1", pop()),
                e.let("__v2", pop()),
                e.if_else(cat2(1), pushes(1, 2, 1), e.seq(e.let("__v3", pop()), pushes(2, 1, 3, 2, 1))),
            )
        if name == "dup2_x2":
            return e.seq(
                e.let("__v1", pop()),
                e.let("__v2", pop()),
                e.if_else(
                    cat2(1),
                    e.if_else(cat2(2), pushes(1, 2, 1), e.seq(e.let("__v3", pop()), pushes(1, 3, 2, 1))),
                    e.seq(
                        e.let("__v3", pop()),
                        e.if_else(
                            cat2(3), pushes(2, 1, 3, 2, 1), e.seq(e.let("__v4", pop()), pushes(2, 1, 4, 3, 2, 1))
                        ),
                    ),
                ),
            )
        if name == "swap":
            return e.seq(e.let("__v1", pop()), e.let("__v2", pop()), pushes(1, 2))
        raise AssertionError(name)

    def no_operand(eff):
        kind = eff[0]
        if kind == "nop":
            return e.seq()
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
                return e.seq(drop(), e.let("__arr", pop()), push(L.call("array_elem", e.v("__arr"))))
            return e.seq(pops(2), push(a.vt(eff[1])))
        if kind == "astore":
            return pops(3)
        if kind == "bin":
            return e.seq(pops(2), push(a.vt(eff[1])))
        if kind == "un":
            return e.seq(pops(1), push(a.vt(eff[1])))
        if kind == "cmp":
            return e.seq(pops(2), push(a.vt("int")))
        if kind == "pop":
            if eff[1] == 1:
                return pops(1)
            return e.seq(e.let("__p1", pop()), e.if_only(e.eq(L.call("vt_width", e.v("__p1")), a.n(1)), e.seq(drop())))
        if kind == "dup":
            return dup_code(eff[1])
        if kind in ("return", "athrow"):
            return e.seq()
        if kind == "arraylength":
            return e.seq(pops(1), push(a.vt("int")))
        if kind == "monitor":
            return pops(1)
        raise AssertionError(eff)

    op_cases = {opcode: no_operand(eff) for opcode, eff in asm_tables.no_operand_effects().items()}

    def x(*fs):
        return e.fld(e.v("__x"), *fs)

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
        OP["getfield"]: e.seq(pops(1), push(L.call("field_type", x("desc")))),
        OP["putfield"]: pops(2),
    }
    type_cases = {
        OP["new"]: push(a.vt("uninit", offset=a.arg("offset"), name=x("name"))),
        OP["anewarray"]: e.seq(pops(1), push(a.vt("object", name=e.cat(e.s("["), L.call("class_desc", x("name")))))),
        OP["checkcast"]: e.seq(pops(1), push(a.vt("object", name=x("name")))),
        OP["instanceof"]: e.seq(pops(1), push(a.vt("int"))),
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
    jump_pops[OP["goto"]] = e.seq()
    newarray_cases = {code: push(a.vt("object", name=e.s(desc))) for code, desc in asm_tables.ARRAY_DESCS.items()}

    def switch(cases, what):
        return e.seq(e.let("__o", x("opcode")), int_switch(e, e.v("__o"), cases, L.panic(e.s(what))))

    L.func(
        top,
        "effect",
        L.T("effect_args"),
        None,
        e.seq(
            e.let("__f", a.arg("f")),
            a.match(
                a.arg("insn"),
                "__x",
                [
                    ("op", switch(op_cases, "not a no-operand opcode")),
                    ("local", switch(local_cases, "ret is not supported")),
                    ("iinc", e.seq()),
                    ("push", push(a.vt("int"))),
                    ("ldc", push(x("ty"))),
                    ("field", switch(field_cases, "not a field opcode")),
                    (
                        "invoke",
                        e.seq(
                            e.let("__sig", L.call("method_sig", a.arg("sigs"), x("desc"))),
                            L.call("pop_args", f, e.v("__sig")),
                            e.if_only(
                                e.not_(e.eq(x("opcode"), a.n(OP["invokestatic"]))),
                                e.seq(
                                    e.let("__recv", pop()),
                                    e.if_only(
                                        e.if_else(
                                            e.eq(x("opcode"), a.n(OP["invokespecial"])),
                                            e.eq(x("name"), e.s("<init>")),
                                            L.false(),
                                        ),
                                        L.call(
                                            "init_object",
                                            f,
                                            e.v("__recv"),
                                            a.match(
                                                e.v("__recv"),
                                                "__u",
                                                [
                                                    ("uninit_this", a.vt("object", name=a.arg("cls_name"))),
                                                    ("uninit", a.vt("object", name=e.fld(e.v("__u"), "name"))),
                                                ],
                                                L.panic(e.s("<init> is invoked on an initialized value")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            L.call("push_ret", f, e.v("__sig"), stats),
                        ),
                    ),
                    ("type_op", switch(type_cases, "not a type opcode")),
                    (
                        "indy",
                        e.seq(
                            e.let("__sig", L.call("method_sig", a.arg("sigs"), x("desc"))),
                            L.call("pop_args", f, e.v("__sig")),
                            L.call("push_ret", f, e.v("__sig"), stats),
                        ),
                    ),
                    (
                        "newarray",
                        e.seq(
                            pops(1),
                            e.let("__o", x("atype")),
                            int_switch(e, e.v("__o"), newarray_cases, L.panic(e.s("not an array type code"))),
                        ),
                    ),
                    (
                        "multi",
                        e.seq(L.for_range("__md", "__k", x("dims"), drop()), push(a.vt("object", name=x("name")))),
                    ),
                    ("jump", switch(jump_pops, "not a jump opcode")),
                    ("tswitch", pops(1)),
                    ("lswitch", pops(1)),
                    ("mark", e.seq()),
                    ("line", e.seq()),
                ],
                None,
            ),
        ),
    )


# --- layout, emission, analysis ---


def layout_functions(e, L, a, top):
    def x(*fs):
        return e.fld(e.v("__x"), *fs)

    def i8(v):
        return e.if_else(a.lt(v, a.n(-128)), L.false(), a.le(v, a.n(127)))

    def wide_iinc():
        return e.if_else(a.gt(x("index"), a.n(255)), L.true(), e.not_(i8(x("delta"))))

    L.func(
        top,
        "insn_size",
        e.tup(L.UT("ainsn"), a.int, a.bool),
        a.int,
        e.seq(
            e.ret(
                a.match(
                    a.argn(0),
                    "__x",
                    [
                        ("op", a.n(1)),
                        ("local", e.if_else(a.gt(x("index"), a.n(255)), a.n(4), a.n(2))),
                        ("iinc", e.if_else(wide_iinc(), a.n(6), a.n(3))),
                        ("push", e.if_else(e.eq(x("opcode"), a.n(OP["bipush"])), a.n(2), a.n(3))),
                        ("ldc", e.if_else(x("ldc2"), a.n(3), e.if_else(a.gt(x("index"), a.n(255)), a.n(3), a.n(2)))),
                        ("field", a.n(3)),
                        ("invoke", e.if_else(e.eq(x("opcode"), a.n(OP["invokeinterface"])), a.n(5), a.n(3))),
                        ("type_op", a.n(3)),
                        ("indy", a.n(5)),
                        ("newarray", a.n(2)),
                        ("multi", a.n(4)),
                        (
                            "jump",
                            e.if_else(a.argn(2), e.if_else(e.eq(x("opcode"), a.n(OP["goto"])), a.n(5), a.n(8)), a.n(3)),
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
    lay = e.v("__lay")
    L.func(
        top,
        "layout",
        e.tup(e.list_type(L.UT("ainsn")), a.int),
        L.T("layout"),
        e.seq(
            e.let("__insns", a.argn(0)),
            e.let("__n", a.length(e.v("__insns"))),
            e.let(
                "__lay",
                L.mk(
                    "layout",
                    p("offsets", e.list_new(a.int)),
                    p("label_pos", e.list_new(a.int)),
                    p("label_index", e.list_new(a.int)),
                    p("wide", e.list_new(a.bool)),
                    p("size", e.list_new(a.int, a.n(0))),
                ),
            ),
            L.for_range(
                "__li", "__k", e.v("__n"), e.push(e.fld(lay, "offsets"), a.n(0)), e.push(e.fld(lay, "wide"), L.false())
            ),
            L.for_range(
                "__ll",
                "__k",
                a.argn(1),
                e.push(e.fld(lay, "label_pos"), a.n(-1)),
                e.push(e.fld(lay, "label_index"), a.n(-1)),
            ),
            e.let("__again", e.list_new(a.int, a.n(1))),
            L.while_(
                "__lw",
                e.eq(a.get(e.v("__again"), a.n(0)), a.n(1)),
                a.set_at(e.v("__again"), a.n(0), a.n(0)),
                e.let("__pos", a.n(0)),
                L.for_range(
                    "__lp",
                    "__k",
                    e.v("__n"),
                    e.let("__insn", a.get(e.v("__insns"), e.v("__k"))),
                    a.set_at(e.fld(lay, "offsets"), e.v("__k"), e.v("__pos")),
                    a.match(
                        e.v("__insn"),
                        "__x",
                        [
                            (
                                "mark",
                                e.seq(
                                    a.set_at(e.fld(lay, "label_pos"), x("label"), e.v("__pos")),
                                    a.set_at(e.fld(lay, "label_index"), x("label"), e.v("__k")),
                                ),
                            )
                        ],
                        e.seq(),
                    ),
                    a.set(
                        e.v("__pos"),
                        a.add(
                            e.v("__pos"),
                            L.call("insn_size", e.v("__insn"), e.v("__pos"), a.get(e.fld(lay, "wide"), e.v("__k"))),
                        ),
                    ),
                ),
                a.set_at(e.fld(lay, "size"), a.n(0), e.v("__pos")),
                L.for_range(
                    "__lj",
                    "__k",
                    e.v("__n"),
                    a.match(
                        a.get(e.v("__insns"), e.v("__k")),
                        "__x",
                        [
                            (
                                "jump",
                                e.if_only(
                                    e.not_(a.get(e.fld(lay, "wide"), e.v("__k"))),
                                    e.seq(
                                        e.let(
                                            "__delta",
                                            a.sub(
                                                a.get(e.fld(lay, "label_pos"), x("target")),
                                                a.get(e.fld(lay, "offsets"), e.v("__k")),
                                            ),
                                        ),
                                        e.if_only(
                                            e.if_else(
                                                a.lt(e.v("__delta"), a.n(-32768)),
                                                L.true(),
                                                a.gt(e.v("__delta"), a.n(32767)),
                                            ),
                                            e.seq(
                                                a.set_at(e.fld(lay, "wide"), e.v("__k"), L.true()),
                                                a.set_at(e.v("__again"), a.n(0), a.n(1)),
                                            ),
                                        ),
                                    ),
                                ),
                            )
                        ],
                        e.seq(),
                    ),
                ),
            ),
            e.ret(lay),
        ),
    )

    def marked(label, use):
        """Panics when `label` (an expression) has no mark (`use`: how it is used)."""
        return e.if_only(
            a.lt(a.get(e.fld(lay, "label_index"), label), a.n(0)),
            L.panic(e.s("label "), e.to_str(label), e.s(" is "), e.s(use), e.s(" but never marked")),
        )

    # the labels' use: every label jumped to, switched to or used by a handler is marked once, before the end of the
    # code (as is every line), and a handler's range is not empty
    L.func(
        top,
        "check_labels",
        L.T("check_args"),
        None,
        e.seq(
            e.let("__lay", a.arg("lay")),
            e.let("__size", a.get(e.fld(lay, "size"), a.n(0))),
            e.let("__seen", e.list_new(a.bool)),
            L.for_range("__cs", "__k", a.arg("nlabels"), e.push(e.v("__seen"), L.false())),
            e.let("__k", a.n(0)),
            e.foreach(
                a.arg("insns"),
                "__insn",
                e.seq(
                    a.match(
                        e.v("__insn"),
                        "__x",
                        [
                            (
                                "mark",
                                e.seq(
                                    e.if_only(
                                        a.get(e.v("__seen"), x("label")),
                                        L.panic(e.s("label "), e.to_str(x("label")), e.s(" is marked twice")),
                                    ),
                                    a.set_at(e.v("__seen"), x("label"), L.true()),
                                    e.if_only(
                                        e.eq(a.get(e.fld(lay, "offsets"), e.v("__k")), e.v("__size")),
                                        L.panic(
                                            e.s("label "),
                                            e.to_str(x("label")),
                                            e.s(" is marked after the last instruction"),
                                        ),
                                    ),
                                ),
                            ),
                            (
                                "line",
                                e.if_only(
                                    e.eq(a.get(e.fld(lay, "offsets"), e.v("__k")), e.v("__size")),
                                    L.panic(e.s("line "), e.to_str(x("line")), e.s(" is after the last instruction")),
                                ),
                            ),
                            ("jump", marked(x("target"), "jumped to")),
                            (
                                "tswitch",
                                e.seq(
                                    marked(x("default"), "switched to"),
                                    e.foreach(x("targets"), "__t", marked(e.v("__t"), "switched to")),
                                ),
                            ),
                            (
                                "lswitch",
                                e.seq(
                                    marked(x("default"), "switched to"),
                                    e.foreach(x("targets"), "__t", marked(e.v("__t"), "switched to")),
                                ),
                            ),
                        ],
                        e.seq(),
                    ),
                    e.incr(e.v("__k")),
                ),
            ),
            e.foreach(
                a.arg("handlers"),
                "__h",
                e.seq(
                    marked(e.fld(e.v("__h"), "start"), "a handler start"),
                    marked(e.fld(e.v("__h"), "end"), "a handler end"),
                    marked(e.fld(e.v("__h"), "handler"), "a handler"),
                    e.if_only(
                        a.ge(
                            a.get(e.fld(lay, "label_pos"), e.fld(e.v("__h"), "start")),
                            a.get(e.fld(lay, "label_pos"), e.fld(e.v("__h"), "end")),
                        ),
                        L.panic(
                            e.s("the handler range from label "),
                            e.to_str(e.fld(e.v("__h"), "start")),
                            e.s(" to label "),
                            e.to_str(e.fld(e.v("__h"), "end")),
                            e.s(" is empty"),
                        ),
                    ),
                ),
            ),
        ),
    )
    out = e.v("__out")

    def u1(v):
        return L.call("put_u1", out, v)

    def u2(v):
        return L.call("put_u2", out, v)

    def u4(v):
        return L.call("put_u4", out, v)

    def label_pos(label):
        return a.get(e.fld(lay, "label_pos"), label)

    off = e.v("__off")
    inverse = int_switch(
        e, e.v("__o"), {k: a.n(v) for k, v in asm_tables.INVERSE.items()}, L.panic(e.s("a jump with no inverse"))
    )
    L.func(
        top,
        "emit",
        e.tup(e.list_type(L.UT("ainsn")), L.T("layout"), e.map_type(a.str, L.T("sig"))),
        a.bytes,
        e.seq(
            e.let("__out", e.list_new(a.ub)),
            e.let("__lay", a.argn(1)),
            e.let("__k", a.n(0)),
            e.foreach(
                a.argn(0),
                "__insn",
                e.seq(
                    e.let("__off", a.get(e.fld(lay, "offsets"), e.v("__k"))),
                    a.match(
                        e.v("__insn"),
                        "__x",
                        [
                            ("op", u1(x("opcode"))),
                            (
                                "local",
                                e.if_else(
                                    a.gt(x("index"), a.n(255)),
                                    e.seq(u1(a.n(OP["wide"])), u1(x("opcode")), u2(x("index"))),
                                    e.seq(u1(x("opcode")), u1(x("index"))),
                                ),
                            ),
                            (
                                "iinc",
                                e.if_else(
                                    wide_iinc(),
                                    e.seq(u1(a.n(OP["wide"])), u1(a.n(OP["iinc"])), u2(x("index")), u2(x("delta"))),
                                    e.seq(u1(a.n(OP["iinc"])), u1(x("index")), u1(x("delta"))),
                                ),
                            ),
                            (
                                "push",
                                e.seq(
                                    u1(x("opcode")),
                                    e.if_else(e.eq(x("opcode"), a.n(OP["bipush"])), u1(x("value")), u2(x("value"))),
                                ),
                            ),
                            (
                                "ldc",
                                e.if_else(
                                    x("ldc2"),
                                    e.seq(u1(a.n(OP["ldc2_w"])), u2(x("index"))),
                                    e.if_else(
                                        a.gt(x("index"), a.n(255)),
                                        e.seq(u1(a.n(OP["ldc_w"])), u2(x("index"))),
                                        e.seq(u1(a.n(OP["ldc"])), u1(x("index"))),
                                    ),
                                ),
                            ),
                            ("field", e.seq(u1(x("opcode")), u2(x("index")))),
                            (
                                "invoke",
                                e.seq(
                                    u1(x("opcode")),
                                    u2(x("index")),
                                    e.if_only(
                                        e.eq(x("opcode"), a.n(OP["invokeinterface"])),
                                        e.seq(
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
                            ("type_op", e.seq(u1(x("opcode")), u2(x("index")))),
                            ("indy", e.seq(u1(a.n(OP["invokedynamic"])), u2(x("index")), u2(a.n(0)))),
                            ("newarray", e.seq(u1(a.n(OP["newarray"])), u1(x("atype")))),
                            ("multi", e.seq(u1(a.n(OP["multianewarray"])), u2(x("index")), u1(x("dims")))),
                            (
                                "jump",
                                e.seq(
                                    e.let("__target", label_pos(x("target"))),
                                    e.if_else(
                                        a.get(e.fld(lay, "wide"), e.v("__k")),
                                        e.if_else(
                                            e.eq(x("opcode"), a.n(OP["goto"])),
                                            e.seq(u1(a.n(OP["goto_w"])), u4(a.sub(e.v("__target"), off))),
                                            e.seq(
                                                # the inverted condition skips the wide goto
                                                e.let("__o", x("opcode")),
                                                u1(inverse),
                                                u2(a.n(8)),
                                                u1(a.n(OP["goto_w"])),
                                                u4(a.sub(e.v("__target"), a.add(off, a.n(3)))),
                                            ),
                                        ),
                                        e.seq(u1(x("opcode")), u2(a.sub(e.v("__target"), off))),
                                    ),
                                ),
                            ),
                            (
                                "tswitch",
                                e.seq(
                                    u1(a.n(OP["tableswitch"])),
                                    L.for_range("__tp", "__z", a.pad(a.add(off, a.n(1))), u1(a.n(0))),
                                    u4(a.sub(label_pos(x("default")), off)),
                                    u4(x("low")),
                                    u4(x("high")),
                                    e.foreach(x("targets"), "__t", u4(a.sub(label_pos(e.v("__t")), off))),
                                ),
                            ),
                            (
                                "lswitch",
                                e.seq(
                                    u1(a.n(OP["lookupswitch"])),
                                    L.for_range("__lpd", "__z", a.pad(a.add(off, a.n(1))), u1(a.n(0))),
                                    u4(a.sub(label_pos(x("default")), off)),
                                    u4(a.length(x("targets"))),
                                    e.let("__j", a.n(0)),
                                    e.foreach(
                                        x("targets"),
                                        "__t",
                                        e.seq(
                                            u4(a.get(x("matches"), e.v("__j"))),
                                            u4(a.sub(label_pos(e.v("__t")), off)),
                                            e.incr(e.v("__j")),
                                        ),
                                    ),
                                ),
                            ),
                            ("mark", e.seq()),
                            ("line", e.seq()),
                        ],
                        None,
                    ),
                    e.incr(e.v("__k")),
                ),
            ),
            e.ret(e.v("__out")),
        ),
    )


def analyze_function(e, L, a, top):
    vt_t = L.UT("vt")
    frame_t = L.T("frame")
    flow = e.v("__flow")
    lay = a.arg("lay")

    def x(*fs):
        return e.fld(e.v("__x"), *fs)

    def label_index(label):
        return a.get(e.fld(lay, "label_index"), label)

    def enqueue(s):
        """Appends `s` to the worklist (`__pending` holds `__pn[0]` entries)."""
        return e.seq(
            e.if_else(
                a.lt(a.get(e.v("__pn"), a.n(0)), a.length(e.v("__pending"))),
                a.set_at(e.v("__pending"), a.get(e.v("__pn"), a.n(0)), s),
                e.push(e.v("__pending"), s),
            ),
            a.set_at(e.v("__pn"), a.n(0), a.add(a.get(e.v("__pn"), a.n(0)), a.n(1))),
        )

    def merge_into(s, f):
        """The frame `f` flows into instruction `s`."""
        k = _k()
        sv = e.v("__s" + k)
        return e.seq(
            e.let("__s" + k, s),
            e.if_only(
                a.lt(sv, e.v("__n")),
                e.if_else(
                    a.get(e.fld(flow, "has"), sv),
                    e.if_only(L.call("frame_merge", a.get(e.fld(flow, "frames"), sv), f, a.arg("supers")), enqueue(sv)),
                    e.seq(
                        a.set_at(e.fld(flow, "frames"), sv, L.call("frame_copy", f)),
                        a.set_at(e.fld(flow, "has"), sv, L.true()),
                        enqueue(sv),
                    ),
                ),
            ),
        )

    def mark_targets(*labels):
        return e.seq(*[a.set_at(e.fld(flow, "targets"), label_index(label), L.true()) for label in labels])

    L.func(
        top,
        "analyze",
        L.T("analyze_args"),
        L.T("flow"),
        e.seq(
            e.let("__insns", a.arg("insns")),
            e.let("__n", a.length(e.v("__insns"))),
            e.let(
                "__flow",
                L.mk(
                    "flow",
                    p("frames", e.list_new(e.lower(frame_t))),
                    p("has", e.list_new(a.bool)),
                    p("targets", e.list_new(a.bool)),
                ),
            ),
            e.let(
                "__empty",
                L.mk(
                    "frame",
                    p("locals", e.list_new(e.lower(vt_t))),
                    p("stack", e.list_new(e.lower(vt_t))),
                    p("hd", e.list_new(a.int, a.n(0), a.n(0))),
                ),
            ),
            L.for_range(
                "__ai",
                "__k",
                e.v("__n"),
                e.push(e.fld(flow, "frames"), e.v("__empty")),
                e.push(e.fld(flow, "has"), L.false()),
                e.push(e.fld(flow, "targets"), L.false()),
            ),
            # the branch targets and handler starts; a widened conditional jump skips its goto_w, so the instruction
            # after it is a target too
            L.for_range(
                "__at",
                "__k",
                e.v("__n"),
                a.match(
                    a.get(e.v("__insns"), e.v("__k")),
                    "__x",
                    [
                        (
                            "jump",
                            e.seq(
                                mark_targets(x("target")),
                                e.if_only(
                                    e.if_else(
                                        a.get(e.fld(lay, "wide"), e.v("__k")),
                                        e.not_(e.eq(x("opcode"), a.n(OP["goto"]))),
                                        L.false(),
                                    ),
                                    a.set_at(e.fld(flow, "targets"), a.add(e.v("__k"), a.n(1)), L.true()),
                                ),
                            ),
                        ),
                        (
                            "tswitch",
                            e.seq(mark_targets(x("default")), e.foreach(x("targets"), "__t", mark_targets(e.v("__t")))),
                        ),
                        (
                            "lswitch",
                            e.seq(mark_targets(x("default")), e.foreach(x("targets"), "__t", mark_targets(e.v("__t")))),
                        ),
                    ],
                    e.seq(),
                ),
            ),
            e.foreach(a.arg("handlers"), "__h", mark_targets(e.fld(e.v("__h"), "handler"))),
            # the entry frame
            e.let("__sig", L.call("method_sig", a.arg("sigs"), a.arg("desc"))),
            e.let("__init", L.call("frame_copy", e.v("__empty"))),
            e.if_only(
                e.not_(a.arg("is_static")),
                L.call(
                    "set_local",
                    e.v("__init"),
                    a.n(0),
                    e.if_else(a.arg("is_init"), a.vt("uninit_this"), a.vt("object", name=a.arg("cls_name"))),
                    a.arg("stats"),
                ),
            ),
            e.foreach(
                e.fld(e.v("__sig"), "args"),
                "__t",
                L.call(
                    "set_local", e.v("__init"), a.length(e.fld(e.v("__init"), "locals")), e.v("__t"), a.arg("stats")
                ),
            ),
            a.stat_max(a.arg("stats"), 1, a.length(e.fld(e.v("__init"), "locals"))),
            e.let("__pending", e.list_new(a.int)),
            e.let("__pn", e.list_new(a.int, a.n(0))),
            e.if_only(a.gt(e.v("__n"), a.n(0)), merge_into(a.n(0), e.v("__init"))),
            L.while_(
                "__wl",
                a.gt(a.get(e.v("__pn"), a.n(0)), a.n(0)),
                a.set_at(e.v("__pn"), a.n(0), a.sub(a.get(e.v("__pn"), a.n(0)), a.n(1))),
                e.let("__i", a.get(e.v("__pending"), a.get(e.v("__pn"), a.n(0)))),
                e.let("__f", L.call("frame_copy", a.get(e.fld(flow, "frames"), e.v("__i")))),
                e.let("__insn", a.get(e.v("__insns"), e.v("__i"))),
                # handlers covering this instruction see its locals with the exception on the stack
                e.foreach(
                    a.arg("handlers"),
                    "__h",
                    e.if_only(
                        e.if_else(
                            a.ge(e.v("__i"), label_index(e.fld(e.v("__h"), "start"))),
                            a.lt(e.v("__i"), label_index(e.fld(e.v("__h"), "end"))),
                            L.false(),
                        ),
                        e.seq(
                            e.let("__hf", L.call("frame_copy", e.v("__f"))),
                            a.set_height(e.v("__hf"), a.n(0)),
                            a.set_depth(e.v("__hf"), a.n(0)),
                            L.call(
                                "st_push",
                                e.v("__hf"),
                                a.vt(
                                    "object",
                                    name=e.match_of(
                                        e.fld(e.v("__h"), "catch"),
                                        "__c",
                                        None,
                                        p("some", e.v("__c")),
                                        p("none", e.dstr(THROWABLE)),
                                    ),
                                ),
                                a.arg("stats"),
                            ),
                            merge_into(label_index(e.fld(e.v("__h"), "handler")), e.v("__hf")),
                        ),
                    ),
                ),
                L.call(
                    "effect",
                    L.mk(
                        "effect_args",
                        p("f", e.v("__f")),
                        p("insn", e.v("__insn")),
                        p("offset", a.get(e.fld(lay, "offsets"), e.v("__i"))),
                        p("cls_name", a.arg("cls_name")),
                        p("stats", a.arg("stats")),
                        p("sigs", a.arg("sigs")),
                    ),
                ),
                # successors
                a.match(
                    e.v("__insn"),
                    "__x",
                    [
                        (
                            "op",
                            e.seq(
                                e.let("__o", x("opcode")),
                                e.if_only(
                                    e.not_(
                                        int_switch(
                                            e, e.v("__o"), {op: L.true() for op in asm_tables.TERMINAL}, L.false()
                                        )
                                    ),
                                    merge_into(a.add(e.v("__i"), a.n(1)), e.v("__f")),
                                ),
                            ),
                        ),
                        (
                            "jump",
                            e.seq(
                                e.if_only(
                                    e.not_(e.eq(x("opcode"), a.n(OP["goto"]))),
                                    merge_into(a.add(e.v("__i"), a.n(1)), e.v("__f")),
                                ),
                                merge_into(label_index(x("target")), e.v("__f")),
                            ),
                        ),
                        (
                            "tswitch",
                            e.seq(
                                merge_into(label_index(x("default")), e.v("__f")),
                                e.foreach(x("targets"), "__t", merge_into(label_index(e.v("__t")), e.v("__f"))),
                            ),
                        ),
                        (
                            "lswitch",
                            e.seq(
                                merge_into(label_index(x("default")), e.v("__f")),
                                e.foreach(x("targets"), "__t", merge_into(label_index(e.v("__t")), e.v("__f"))),
                            ),
                        ),
                    ],
                    merge_into(a.add(e.v("__i"), a.n(1)), e.v("__f")),
                ),
            ),
            e.ret(flow),
        ),
    )
    # a frame's verification types for the class file
    L.func(
        top,
        "vtype_of",
        e.tup(vt_t, L.T("pstate")),
        a.cf_sig("VerificationType"),
        e.seq(
            e.ret(
                a.match(
                    a.argn(0),
                    "__v",
                    [
                        ("top", a.ctor("VerificationType", "Top", e.tup())),
                        ("int", a.ctor("VerificationType", "Integer", e.tup())),
                        ("float", a.ctor("VerificationType", "Float", e.tup())),
                        ("long", a.ctor("VerificationType", "Long", e.tup())),
                        ("double", a.ctor("VerificationType", "Double", e.tup())),
                        ("null", a.ctor("VerificationType", "Null", e.tup())),
                        ("uninit_this", a.ctor("VerificationType", "UninitializedThis", e.tup())),
                        ("uninit", a.ctor("VerificationType", "Uninitialized", a.us_of(e.fld(e.v("__v"), "offset")))),
                        (
                            "object",
                            a.ctor(
                                "VerificationType",
                                "Object",
                                a.us_of(L.call("p_class", a.argn(1), e.fld(e.v("__v"), "name"))),
                            ),
                        ),
                    ],
                    None,
                )
            )
        ),
    )
    # the StackMapTable frames: a full frame at every target, from the first real instruction at its offset
    lay2 = e.v("__lay")
    L.func(
        top,
        "frames_of",
        e.tup(L.T("flow"), L.T("layout"), e.list_type(L.UT("ainsn")), L.T("pstate")),
        e.list_type(a.cf_sig("Frame")),
        e.seq(
            e.let("__flow", a.argn(0)),
            e.let("__lay", a.argn(1)),
            e.let("__out", e.list_new(a.cf_t("Frame"))),
            e.let("__prev", a.n(-1)),
            e.let("__pending", L.false()),
            L.for_range(
                "__fr",
                "__i",
                a.length(e.fld(flow, "frames")),
                e.if_only(a.get(e.fld(flow, "targets"), e.v("__i")), a.set(e.v("__pending"), L.true())),
                e.if_only(
                    a.match(a.get(a.argn(2), e.v("__i")), "__x", [("mark", L.false()), ("line", L.false())], L.true()),
                    e.seq(
                        e.let("__off", a.get(e.fld(lay2, "offsets"), e.v("__i"))),
                        e.if_only(
                            e.not_(a.get(e.fld(flow, "has"), e.v("__i"))),
                            L.panic(e.s("unreachable code at offset "), e.to_str(e.v("__off"))),
                        ),
                        e.if_only(
                            e.v("__pending"),
                            e.seq(
                                a.set(e.v("__pending"), L.false()),
                                e.let("__f", a.get(e.fld(flow, "frames"), e.v("__i"))),
                                e.let("__locals", e.list_new(a.cf_t("VerificationType"))),
                                # locals up to the last one that is not top; a wide local's second slot is implied
                                e.let("__last", a.n(-1)),
                                L.for_range(
                                    "__fl",
                                    "__k",
                                    a.length(e.fld(e.v("__f"), "locals")),
                                    e.if_only(
                                        e.not_(a.is_tag(a.get(e.fld(e.v("__f"), "locals"), e.v("__k")), "vt", "top")),
                                        a.set(e.v("__last"), e.v("__k")),
                                    ),
                                ),
                                e.let("__k", a.n(0)),
                                L.while_(
                                    "__fl2",
                                    a.le(e.v("__k"), e.v("__last")),
                                    e.let("__t", a.get(e.fld(e.v("__f"), "locals"), e.v("__k"))),
                                    e.push(e.v("__locals"), L.call("vtype_of", e.v("__t"), a.argn(3))),
                                    a.set(e.v("__k"), a.add(e.v("__k"), L.call("vt_width", e.v("__t")))),
                                ),
                                e.let("__stack", e.list_new(a.cf_t("VerificationType"))),
                                L.for_range(
                                    "__fs",
                                    "__k",
                                    a.height(e.v("__f")),
                                    e.push(
                                        e.v("__stack"),
                                        L.call("vtype_of", a.get(e.fld(e.v("__f"), "stack"), e.v("__k")), a.argn(3)),
                                    ),
                                ),
                                e.push(
                                    e.v("__out"),
                                    a.ctor(
                                        "Frame",
                                        "full_frame",
                                        e.mb.as_(
                                            e.rec(
                                                p(
                                                    "offset_delta",
                                                    a.us_of(
                                                        e.if_else(
                                                            a.lt(e.v("__prev"), a.n(0)),
                                                            e.v("__off"),
                                                            a.sub(a.sub(e.v("__off"), e.v("__prev")), a.n(1)),
                                                        )
                                                    ),
                                                ),
                                                p("locals", e.v("__locals")),
                                                p("stack", e.v("__stack")),
                                            ),
                                            a.cf_t("FrameFull"),
                                        ),
                                    ),
                                ),
                                a.set(e.v("__prev"), e.v("__off")),
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(e.v("__out")),
        ),
    )


# --- the method and class builder objects ---


def _attr(e, L, a, name, body_value):
    """An Attribute from a typed body, through the class file library (the pool holds the name: `bytes` interns the
    attribute names first); the codec's refusal becomes the assembler's error."""
    union = e.mb.as_(
        e.call(
            a.cf("attr", "bodies", name, "variant"),
            e.mb.as_(e.rec(p("v", body_value)), a.cf("attr", "bodies", name, "type")),
        ),
        a.cf("attr", "body_type"),
    )
    return e.mb.try_catch_finally(
        e.call(a.cf("attr", "attr_encode"), e.tup(e.fld(e.v("__pool"), "entries"), union)),
        (
            "__ae",
            a.cf("error_type"),
            e.mb.throw_(
                L.mk(
                    "error",
                    p(
                        "message",
                        e.cat(
                            e.s("attribute " + name + ": "),
                            e.call(e.lower(e.fld(e.v("ibd"), "error", "text")), e.v("__ae")),
                        ),
                    ),
                )
            ),
        ),
        None,
    )


def method_object(e, L, a, top):
    sigs_t = e.map_type(a.str, L.T("sig"))
    inner_t = e.rec(
        p("name", a.str),
        p("desc", a.str),
        p("flags", a.int),
        p("insns", e.list_type(L.UT("ainsn"))),
        p("nlabels", a.ints),
        p("handlers", e.list_type(L.T("handler"))),
        p("throws", e.list_type(a.str)),
        p("pool", L.T("pstate")),
        p("cls_name", a.str),
        p("supers", e.map_type(a.str, a.str)),
        p("sigs", sigs_t),
        p("bsms", e.list_type(L.T("bsm_entry"))),
        p("bsm_keys", e.map_type(a.str, a.int_box)),
    )
    top.append(e.let("ob_method", e.def_object(e.v("d"), QUAL + ".method")))
    top.append(e.object_impl(e.v("ob_method"), inner_t))

    def method(name, arg_t, ret_t, body_, exc=None):
        ret = e.option_type_some(ret_t) if ret_t is not None else e.option_type_none()
        exc_t = e.mb.opt_none_type() if exc is None else e.mb.opt_some_type(exc)
        top.append(e.method_impl(e.v("ob_method"), name, arg_t, ret, exc_t, e.stage(body_)))

    def emit(kind, **fields):
        return e.push(a.inner("insns"), a.ai(kind, **fields))

    def pool(name, *args):
        return L.call("p_" + name, a.inner("pool"), *args)

    def family(opcode, names, what):
        """Panics unless `opcode` is one of the mnemonics `names` (`what`: the call)."""
        return e.if_only(
            e.not_(int_switch(e, opcode, {OP[n]: L.true() for n in names}, L.false())),
            L.panic(e.s("opcode "), e.to_str(opcode), e.s(" is not "), e.s(what)),
        )

    method(
        "label",
        e.tup(),
        a.int,
        e.seq(
            e.let("__l", a.get(a.inner("nlabels"), a.n(0))),
            a.set_at(a.inner("nlabels"), a.n(0), a.add(e.v("__l"), a.n(1))),
            e.ret(e.v("__l")),
        ),
    )
    method("mark", a.int, None, emit("mark", label=a.arg()))
    method("line", a.int, None, emit("line", line=a.arg()))
    method("throws", a.str, None, e.push(a.inner("throws"), a.arg()))
    method("op", a.int, None, emit("op", opcode=a.arg()))
    method(
        "local",
        e.tup(a.int, a.int),
        None,
        e.seq(
            e.if_only(e.eq(a.argn(0), a.n(OP["ret"])), L.panic(e.s("ret is not supported"))),
            family(a.argn(0), [n for n, _ in opcodes.WIDE_OPS if n not in ("ret", "iinc")], "a local variable opcode"),
            emit("local", opcode=a.argn(0), index=a.argn(1)),
        ),
    )
    method("iinc", e.tup(a.int, a.int), None, emit("iinc", index=a.argn(0), delta=a.argn(1)))

    def between(v, lo, hi):
        return e.if_else(a.ge(v, a.n(lo)), a.le(v, a.n(hi)), L.false())

    method(
        "push_int",
        a.int,
        None,
        e.if_else(
            between(a.arg(), -1, 5),
            emit("op", opcode=a.add(a.arg(), a.n(3))),
            e.if_else(
                between(a.arg(), -128, 127),
                emit("push", opcode=a.n(OP["bipush"]), value=a.arg()),
                e.if_else(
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
        emit("ldc", index=pool("string", a.arg()), ldc2=L.false(), ty=a.vt("object", name=e.s("java/lang/String"))),
    )
    method(
        "push_class",
        a.str,
        None,
        emit("ldc", index=pool("class", a.arg()), ldc2=L.false(), ty=a.vt("object", name=e.s("java/lang/Class"))),
    )
    method(
        "ldc",
        L.UT("const"),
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
                    ("string", a.vt("object", name=e.s("java/lang/String"))),
                    ("class", a.vt("object", name=e.s("java/lang/Class"))),
                    ("mtype", a.vt("object", name=e.s("java/lang/invoke/MethodType"))),
                    ("handle", a.vt("object", name=e.s("java/lang/invoke/MethodHandle"))),
                ],
                None,
            ),
        ),
    )
    method(
        "field",
        e.tup(a.int, a.str, a.str, a.str),
        None,
        e.seq(
            family(a.argn(0), ["getstatic", "putstatic", "getfield", "putfield"], "a field opcode"),
            emit("field", opcode=a.argn(0), index=pool("field_ref", a.argn(1), a.argn(2), a.argn(3)), desc=a.argn(3)),
        ),
    )
    method(
        "invoke",
        e.tup(a.int, a.str, a.str, a.str, a.bool),
        None,
        e.seq(
            family(
                a.argn(0), ["invokevirtual", "invokespecial", "invokestatic", "invokeinterface"], "an invoke opcode"
            ),
            e.let("__itf", e.if_else(e.eq(a.argn(0), a.n(OP["invokeinterface"])), L.true(), a.argn(4))),
            emit(
                "invoke",
                opcode=a.argn(0),
                index=pool("method_ref", a.argn(1), a.argn(2), a.argn(3), e.v("__itf")),
                owner=a.argn(1),
                name=a.argn(2),
                desc=a.argn(3),
                itf=e.v("__itf"),
            ),
        ),
    )
    method(
        "indy",
        L.T("indy_args"),
        None,
        e.seq(
            e.let("arg", e.mb.as_(e.v("arg"), L.rt("indy_args"))),
            e.let("__h", pool("const", a.arg("handle"))),
            e.let("__args", e.list_new(a.int)),
            e.let("__key", e.cat(e.s("B:"), e.to_str(e.v("__h")))),
            e.foreach(
                a.arg("args"),
                "__c",
                e.seq(
                    e.let("__ci", pool("const", e.v("__c"))),
                    e.push(e.v("__args"), e.v("__ci")),
                    a.set(e.v("__key"), e.cat(e.v("__key"), e.s(","), e.to_str(e.v("__ci")))),
                ),
            ),
            e.let(
                "__bsm",
                e.if_else(
                    e.call_m(a.inner("bsm_keys"), "has", e.v("__key")),
                    e.mb.as_(e.call_m(a.inner("bsm_keys"), "get", e.v("__key")), a.int),
                    L.block(
                        "__nb",
                        e.let("__index", a.length(a.inner("bsms"))),
                        e.push(a.inner("bsms"), L.mk("bsm_entry", p("handle", e.v("__h")), p("args", e.v("__args")))),
                        e.call_m(a.inner("bsm_keys"), "put", e.tup(e.v("__key"), e.mb.as_(e.v("__index"), a.int_box))),
                        e.v("__index"),
                    ),
                ),
            ),
            emit("indy", index=pool("indy", e.v("__bsm"), a.arg("name"), a.arg("desc")), desc=a.arg("desc")),
        ),
    )
    method(
        "type_op",
        e.tup(a.int, a.str),
        None,
        e.seq(
            family(a.argn(0), ["new", "anewarray", "checkcast", "instanceof"], "a type opcode"),
            emit("type_op", opcode=a.argn(0), index=pool("class", a.argn(1)), name=a.argn(1)),
        ),
    )
    method("newarray", a.int, None, emit("newarray", atype=a.arg()))
    method(
        "multianewarray",
        e.tup(a.str, a.int),
        None,
        e.seq(
            e.if_only(
                e.if_else(a.lt(a.argn(1), a.n(1)), L.true(), a.gt(a.argn(1), a.n(255))),
                L.panic(e.s("multianewarray: "), e.to_str(a.argn(1)), e.s(" dimensions (1 to 255)")),
            ),
            emit("multi", index=pool("class", a.argn(0)), name=a.argn(0), dims=a.argn(1)),
        ),
    )
    method(
        "jump",
        e.tup(a.int, a.int),
        None,
        e.seq(
            e.if_only(e.eq(a.argn(0), a.n(OP["jsr"])), L.panic(e.s("jsr is not supported"))),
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
        L.T("tswitch_args"),
        None,
        e.seq(
            e.let("arg", e.mb.as_(e.v("arg"), L.rt("tswitch_args"))),
            e.if_only(
                e.not_(e.eq(a.length(a.arg("targets")), a.add(a.sub(a.arg("high"), a.arg("low")), a.n(1)))),
                L.panic(e.s("tableswitch: the targets must be one per value from low to high")),
            ),
            emit("tswitch", default=a.arg("default"), low=a.arg("low"), high=a.arg("high"), targets=a.arg("targets")),
        ),
    )
    method(
        "lookupswitch",
        L.T("lswitch_args"),
        None,
        e.seq(
            e.let("arg", e.mb.as_(e.v("arg"), L.rt("lswitch_args"))),
            e.if_only(
                e.not_(e.eq(a.length(a.arg("targets")), a.length(a.arg("matches")))),
                L.panic(e.s("lookupswitch: one target per match")),
            ),
            L.for_range(
                "__lm",
                "__k",
                a.sub(a.length(a.arg("matches")), a.n(1)),
                e.if_only(
                    a.ge(a.get(a.arg("matches"), e.v("__k")), a.get(a.arg("matches"), a.add(e.v("__k"), a.n(1)))),
                    L.panic(e.s("lookupswitch: the matches must be strictly increasing")),
                ),
            ),
            emit("lswitch", default=a.arg("default"), matches=a.arg("matches"), targets=a.arg("targets")),
        ),
    )
    method(
        "try_catch",
        L.T("handler"),
        None,
        e.seq(e.let("arg", e.mb.as_(e.v("arg"), L.rt("handler"))), e.push(a.inner("handlers"), e.v("arg"))),
    )
    for name, field in [("name", "name"), ("desc", "desc")]:
        method(name, e.tup(), a.str, e.seq(e.ret(a.inner(field))))
    method("flags", e.tup(), a.int, e.seq(e.ret(a.inner("flags"))))
    method("throws_list", e.tup(), e.list_type(a.str), e.seq(e.ret(a.inner("throws"))))
    method("insn_count", e.tup(), a.int, e.seq(e.ret(a.length(a.inner("insns")))))

    def fail(*parts):
        return e.mb.throw_(L.mk("error", p("message", e.cat(e.s("method "), a.inner("name"), e.s(": "), *parts))))

    def limit(v, what, max_=U16_MAX):
        return e.if_only(a.gt(v, a.n(max_)), fail(e.s(what), e.s(" "), e.to_str(v), e.s(" exceeds "), e.s(str(max_))))

    def x(*fs):
        return e.fld(e.v("__x"), *fs)

    # the Code attribute body: layout, bytes, frames
    lay = e.v("__lay")
    method(
        "code",
        e.tup(),
        a.cf_sig("AttrCode"),
        e.seq(
            e.let("__pool", a.inner("pool")),
            e.if_only(e.eq(a.length(a.inner("insns")), a.n(0)), L.panic(e.s("a method without instructions"))),
            e.let("__lay", L.call("layout", a.inner("insns"), a.get(a.inner("nlabels"), a.n(0)))),
            L.call(
                "check_labels",
                L.mk(
                    "check_args",
                    p("insns", a.inner("insns")),
                    p("lay", e.v("__lay")),
                    p("handlers", a.inner("handlers")),
                    p("nlabels", a.get(a.inner("nlabels"), a.n(0))),
                ),
            ),
            limit(a.get(e.fld(lay, "size"), a.n(0)), "the code length"),
            limit(a.length(a.inner("handlers")), "the exception table length"),
            e.foreach(
                a.inner("insns"),
                "__insn",
                a.match(
                    e.v("__insn"),
                    "__x",
                    [
                        ("local", limit(x("index"), "local index")),
                        (
                            "iinc",
                            e.seq(
                                limit(x("index"), "local index"),
                                e.if_only(
                                    e.if_else(a.lt(x("delta"), a.n(-32768)), L.true(), a.gt(x("delta"), a.n(32767))),
                                    fail(e.s("iinc delta "), e.to_str(x("delta")), e.s(" exceeds 16 bits")),
                                ),
                            ),
                        ),
                        ("line", limit(x("line"), "line number")),
                    ],
                    e.seq(),
                ),
            ),
            e.let("__code", L.call("emit", a.inner("insns"), e.v("__lay"), a.inner("sigs"))),
            e.let("__stats", e.list_new(a.int, a.n(0), a.n(0))),
            e.let(
                "__flow",
                L.call(
                    "analyze",
                    L.mk(
                        "analyze_args",
                        p("insns", a.inner("insns")),
                        p("lay", e.v("__lay")),
                        p("handlers", a.inner("handlers")),
                        p("desc", a.inner("desc")),
                        p("is_static", e.eq(a.band(a.inner("flags"), a.n(asm_tables.ACCESS["static"])), a.n(8))),
                        p("is_init", e.eq(a.inner("name"), e.s("<init>"))),
                        p("cls_name", a.inner("cls_name")),
                        p("stats", e.v("__stats")),
                        p("supers", a.inner("supers")),
                        p("sigs", a.inner("sigs")),
                    ),
                ),
            ),
            limit(a.get(e.v("__stats"), a.n(0)), "max_stack"),
            limit(a.get(e.v("__stats"), a.n(1)), "max_locals"),
            e.let("__frames", L.call("frames_of", e.v("__flow"), e.v("__lay"), a.inner("insns"), e.v("__pool"))),
            e.let("__attrs", e.list_new(a.cf_t("Attribute"))),
            e.if_only(
                a.gt(a.length(e.v("__frames")), a.n(0)),
                e.push(
                    e.v("__attrs"),
                    _attr(
                        e,
                        L,
                        a,
                        "StackMapTable",
                        e.mb.as_(e.rec(p("entries", e.v("__frames"))), a.cf_t("StackMapTable")),
                    ),
                ),
            ),
            e.let("__lines", e.list_new(a.cf_t("LineNumber"))),
            e.let("__k", a.n(0)),
            e.foreach(
                a.inner("insns"),
                "__insn",
                e.seq(
                    a.match(
                        e.v("__insn"),
                        "__x",
                        [
                            (
                                "line",
                                e.push(
                                    e.v("__lines"),
                                    e.mb.as_(
                                        e.rec(
                                            p("start_pc", a.us_of(a.get(e.fld(lay, "offsets"), e.v("__k")))),
                                            p("line_number", a.us_of(e.fld(e.v("__x"), "line"))),
                                        ),
                                        a.cf_t("LineNumber"),
                                    ),
                                ),
                            )
                        ],
                        e.seq(),
                    ),
                    e.incr(e.v("__k")),
                ),
            ),
            limit(a.length(e.v("__lines")), "the line number table length"),
            e.if_only(
                a.gt(a.length(e.v("__lines")), a.n(0)),
                e.push(
                    e.v("__attrs"),
                    _attr(
                        e,
                        L,
                        a,
                        "LineNumberTable",
                        e.mb.as_(e.rec(p("lines", e.v("__lines"))), a.cf_t("LineNumberTable")),
                    ),
                ),
            ),
            e.let("__handlers", e.list_new(a.cf_t("ExceptionEntry"))),
            e.foreach(
                a.inner("handlers"),
                "__h",
                e.push(
                    e.v("__handlers"),
                    e.mb.as_(
                        e.rec(
                            p("start_pc", a.us_of(a.get(e.fld(lay, "label_pos"), e.fld(e.v("__h"), "start")))),
                            p("end_pc", a.us_of(a.get(e.fld(lay, "label_pos"), e.fld(e.v("__h"), "end")))),
                            p("handler_pc", a.us_of(a.get(e.fld(lay, "label_pos"), e.fld(e.v("__h"), "handler")))),
                            p(
                                "catch_type",
                                a.us_of(
                                    e.match_of(
                                        e.fld(e.v("__h"), "catch"),
                                        "__c",
                                        None,
                                        p("some", pool("class", e.v("__c"))),
                                        p("none", a.n(0)),
                                    )
                                ),
                            ),
                        ),
                        a.cf_t("ExceptionEntry"),
                    ),
                ),
            ),
            e.ret(
                e.mb.as_(
                    e.rec(
                        p("max_stack", a.us_of(a.get(e.v("__stats"), a.n(0)))),
                        p("max_locals", a.us_of(a.get(e.v("__stats"), a.n(1)))),
                        p("code", e.v("__code")),
                        p("exception_table", e.v("__handlers")),
                        p("attributes", e.v("__attrs")),
                    ),
                    a.cf_t("AttrCode"),
                )
            ),
        ),
        L.T("error"),
    )


def class_object(e, L, a, top):
    method_t = e.fld(e.v("ob_method"), "type")
    sigs_t = e.map_type(a.str, L.T("sig"))
    inner_t = e.rec(
        p("name", a.str),
        p("super_name", a.str),
        p("interfaces", e.list_type(a.str)),
        p("flags", a.int),
        p("major", a.int),
        p("supers", e.map_type(a.str, a.str)),
        p("sigs", sigs_t),
        p("pool", L.T("pstate")),
        p("fields", e.list_type(L.T("fdef"))),
        p("methods", e.list_type(method_t)),
        p("bsms", e.list_type(L.T("bsm_entry"))),
        p("bsm_keys", e.map_type(a.str, a.int_box)),
        p("source", e.list_type(a.str)),
        p("permitted", e.list_type(a.str)),
    )
    top.append(e.let("ob_cls", e.def_object(e.v("d"), QUAL + ".class")))
    top.append(e.object_impl(e.v("ob_cls"), inner_t))

    def method(name, arg_t, ret_t, body_, exc=None):
        ret = e.option_type_some(ret_t) if ret_t is not None else e.option_type_none()
        exc_t = e.mb.opt_none_type() if exc is None else e.mb.opt_some_type(exc)
        top.append(e.method_impl(e.v("ob_cls"), name, arg_t, ret, exc_t, e.stage(body_)))

    method(
        "field",
        L.T("member_args"),
        None,
        e.seq(
            e.let("arg", e.mb.as_(e.v("arg"), L.rt("member_args"))),
            e.push(
                a.inner("fields"),
                L.mk("fdef", p("name", a.arg("name")), p("desc", a.arg("desc")), p("flags", a.arg("flags"))),
            ),
        ),
    )
    method(
        "method",
        L.T("member_args"),
        method_t,
        e.seq(
            e.let("arg", e.mb.as_(e.v("arg"), L.rt("member_args"))),
            e.let(
                "__m",
                e.call(
                    e.lower(e.fld(e.v("ob_method"), "new")),
                    e.rec(
                        p("name", a.arg("name")),
                        p("desc", a.arg("desc")),
                        p("flags", a.arg("flags")),
                        p("insns", e.list_new(e.lower(L.UT("ainsn")))),
                        p("nlabels", e.list_new(a.int, a.n(0))),
                        p("handlers", e.list_new(L.rt("handler"))),
                        p("throws", e.list_new(a.str)),
                        p("pool", a.inner("pool")),
                        p("cls_name", a.inner("name")),
                        p("supers", a.inner("supers")),
                        p("sigs", a.inner("sigs")),
                        p("bsms", a.inner("bsms")),
                        p("bsm_keys", a.inner("bsm_keys")),
                    ),
                ),
            ),
            e.push(a.inner("methods"), e.v("__m")),
            e.ret(e.v("__m")),
        ),
    )
    # the source file name: a list of at most one (the inner record's fields are set as places)
    method("source", a.str, None, e.push(a.inner("source"), a.arg()))
    method("permitted", a.str, None, e.push(a.inner("permitted"), a.arg()))
    # the slots the pool occupies (its count in the class file is one more)
    method("pool_slots", e.tup(), a.int, e.seq(e.ret(a.sub(a.get(e.fld(a.inner("pool"), "slots"), a.n(0)), a.n(1)))))

    def pool(name, *args):
        return L.call("p_" + name, e.v("__pool"), *args)

    def member(name, desc, flags, attrs):
        return e.mb.as_(
            e.rec(
                p("access_flags", a.us_of(flags)),
                p("name_index", a.us_of(pool("utf8", name))),
                p("descriptor_index", a.us_of(pool("utf8", desc))),
                p("attributes", attrs),
            ),
            a.cf_t("Member"),
        )

    def fail(*parts):
        return e.mb.throw_(L.mk("error", p("message", e.cat(e.s("class "), a.inner("name"), e.s(": "), *parts))))

    def limit(v, what, max_=U16_MAX):
        return e.if_only(a.gt(v, a.n(max_)), fail(e.s(what), e.s(" "), e.to_str(v), e.s(" exceeds "), e.s(str(max_))))

    def u16s(label, names):
        """A list of class pool indices (u16) of the class names `names`."""
        return [
            e.let(label, e.list_new(a.us)),
            e.foreach(names, "__nm", e.push(e.v(label), a.us_of(pool("class", e.v("__nm"))))),
        ]

    method(
        "bytes",
        e.tup(),
        a.bytes,
        e.seq(
            e.let("__pool", a.inner("pool")),
            *[e.let("__an" + str(i), pool("utf8", e.s(name))) for i, name in enumerate(ATTR_NAMES)],
            limit(a.length(a.inner("methods")), "the method count"),
            limit(a.length(a.inner("fields")), "the field count"),
            limit(a.length(a.inner("interfaces")), "the interface count"),
            e.let("__methods", e.list_new(a.cf_t("Member"))),
            e.foreach(
                a.inner("methods"),
                "__m",
                e.seq(
                    e.let("__attrs", e.list_new(a.cf_t("Attribute"))),
                    e.let("__mflags", e.call_m(e.v("__m"), "flags", e.tup())),
                    e.let("__mname", e.call_m(e.v("__m"), "name", e.tup())),
                    e.let("__mdesc", e.call_m(e.v("__m"), "desc", e.tup())),
                    e.let(
                        "__pslots",
                        a.add(
                            L.call("arg_slots", L.call("method_sig", a.inner("sigs"), e.v("__mdesc"))),
                            e.if_else(
                                e.eq(a.band(e.v("__mflags"), a.n(asm_tables.ACCESS["static"])), a.n(0)), a.n(1), a.n(0)
                            ),
                        ),
                    ),
                    e.if_only(
                        a.gt(e.v("__pslots"), a.n(255)),
                        fail(
                            e.s("method "),
                            e.v("__mname"),
                            e.s(" takes "),
                            e.to_str(e.v("__pslots")),
                            e.s(" parameter slots, more than 255"),
                        ),
                    ),
                    # an abstract (or native) method has no code
                    e.if_else(
                        e.eq(
                            a.band(e.v("__mflags"), a.n(asm_tables.ACCESS["abstract"] | asm_tables.ACCESS["native"])),
                            a.n(0),
                        ),
                        e.seq(
                            e.let("__code", e.call_m(e.v("__m"), "code", e.tup())),
                            e.push(e.v("__attrs"), _attr(e, L, a, "Code", e.v("__code"))),
                        ),
                        e.if_only(
                            a.gt(e.call_m(e.v("__m"), "insn_count", e.tup()), a.n(0)),
                            L.panic(e.s("the abstract or native method "), e.v("__mname"), e.s(" has instructions")),
                        ),
                    ),
                    e.let("__throws", e.call_m(e.v("__m"), "throws_list", e.tup())),
                    e.if_only(
                        a.gt(a.length(e.v("__throws")), a.n(0)),
                        e.seq(
                            *u16s("__tl", e.v("__throws")),
                            e.push(
                                e.v("__attrs"),
                                _attr(
                                    e,
                                    L,
                                    a,
                                    "Exceptions",
                                    e.mb.as_(e.rec(p("exceptions", e.v("__tl"))), a.cf_t("Exceptions")),
                                ),
                            ),
                        ),
                    ),
                    e.push(e.v("__methods"), member(e.v("__mname"), e.v("__mdesc"), e.v("__mflags"), e.v("__attrs"))),
                ),
            ),
            e.let("__fields", e.list_new(a.cf_t("Member"))),
            e.foreach(
                a.inner("fields"),
                "__fd",
                e.push(
                    e.v("__fields"),
                    member(
                        e.fld(e.v("__fd"), "name"),
                        e.fld(e.v("__fd"), "desc"),
                        e.fld(e.v("__fd"), "flags"),
                        e.list_new(a.cf_t("Attribute")),
                    ),
                ),
            ),
            e.let("__cattrs", e.list_new(a.cf_t("Attribute"))),
            e.if_only(
                a.gt(a.length(a.inner("bsms")), a.n(0)),
                e.seq(
                    e.let("__bl", e.list_new(a.cf_t("BootstrapMethod"))),
                    e.foreach(
                        a.inner("bsms"),
                        "__b",
                        e.seq(
                            e.let("__bargs", e.list_new(a.us)),
                            e.foreach(e.fld(e.v("__b"), "args"), "__ba", e.push(e.v("__bargs"), a.us_of(e.v("__ba")))),
                            e.push(
                                e.v("__bl"),
                                e.mb.as_(
                                    e.rec(
                                        p("method_ref", a.us_of(e.fld(e.v("__b"), "handle"))),
                                        p("arguments", e.v("__bargs")),
                                    ),
                                    a.cf_t("BootstrapMethod"),
                                ),
                            ),
                        ),
                    ),
                    e.push(
                        e.v("__cattrs"),
                        _attr(
                            e,
                            L,
                            a,
                            "BootstrapMethods",
                            e.mb.as_(e.rec(p("methods", e.v("__bl"))), a.cf_t("BootstrapMethods")),
                        ),
                    ),
                ),
            ),
            e.foreach(
                a.inner("source"),
                "__src",
                e.push(
                    e.v("__cattrs"),
                    _attr(
                        e,
                        L,
                        a,
                        "SourceFile",
                        e.mb.as_(
                            e.rec(p("sourcefile_index", a.us_of(pool("utf8", e.v("__src"))))), a.cf_t("SourceFile")
                        ),
                    ),
                ),
            ),
            e.if_only(
                a.gt(a.length(a.inner("permitted")), a.n(0)),
                e.seq(
                    *u16s("__pl", a.inner("permitted")),
                    e.push(
                        e.v("__cattrs"),
                        _attr(
                            e,
                            L,
                            a,
                            "PermittedSubclasses",
                            e.mb.as_(e.rec(p("classes", e.v("__pl"))), a.cf_t("PermittedSubclasses")),
                        ),
                    ),
                ),
            ),
            e.let("__this", pool("class", a.inner("name"))),
            e.let("__super", pool("class", a.inner("super_name"))),
            *u16s("__ifaces", a.inner("interfaces")),
            limit(
                a.sub(a.get(e.fld(e.v("__pool"), "slots"), a.n(0)), a.n(1)),
                "the constant pool slot count",
                POOL_SLOTS_MAX,
            ),
            e.ret(
                e.mb.try_catch_finally(
                    e.call(
                        a.cf("write_class"),
                        e.mb.as_(
                            e.rec(
                                p("minor", a.us_of(a.n(0))),
                                p("major", a.us_of(a.inner("major"))),
                                p("constant_pool", e.fld(e.v("__pool"), "entries")),
                                p("access_flags", a.us_of(a.inner("flags"))),
                                p("this_class", a.us_of(e.v("__this"))),
                                p("super_class", a.us_of(e.v("__super"))),
                                p("interfaces", e.v("__ifaces")),
                                p("fields", e.v("__fields")),
                                p("methods", e.v("__methods")),
                                p("attributes", e.v("__cattrs")),
                            ),
                            a.cf_t("ClassFile"),
                        ),
                    ),
                    (
                        "__ce",
                        a.cf("error_type"),
                        fail(
                            e.s("class file codec: "),
                            e.call(e.lower(e.fld(e.v("ibd"), "error", "text")), e.v("__ce")),
                        ),
                    ),
                    None,
                )
            ),
        ),
        L.T("error"),
    )


def top_functions(e, L, a, top):
    """`class_new` and the constant constructors."""
    L.func(
        top,
        "class_new",
        L.T("class_args"),
        e.fld(e.v("ob_cls"), "type"),
        e.seq(
            e.if_only(
                a.lt(a.arg("major"), a.n(50)),
                L.panic(e.s("class version "), e.to_str(a.arg("major")), e.s(" is below 50 (unsupported)")),
            ),
            e.ret(
                e.call(
                    e.lower(e.fld(e.v("ob_cls"), "new")),
                    e.rec(
                        p("name", a.arg("name")),
                        p("super_name", a.arg("super_name")),
                        p("interfaces", a.arg("interfaces")),
                        p("flags", a.arg("flags")),
                        p("major", a.arg("major")),
                        p("supers", a.arg("supers")),
                        p("sigs", e.map_new(a.str, L.rt("sig"))),
                        p("pool", pool_new(e, L, a)),
                        p("fields", e.list_new(L.rt("fdef"))),
                        p("methods", e.list_new(e.lower(e.fld(e.v("ob_method"), "type")))),
                        p("bsms", e.list_new(L.rt("bsm_entry"))),
                        p("bsm_keys", e.map_new(a.str, a.int_box)),
                        p("source", e.list_new(a.str)),
                        p("permitted", e.list_new(a.str)),
                    ),
                )
            ),
        ),
    )
    for kind, fields in CONST_KINDS.items():
        if kind == "handle":
            L.func(
                top,
                "c_handle",
                L.T("handle_args"),
                L.UT("const"),
                e.seq(e.ret(L.uv("const", "handle", L.mk("c_handle", *[p(name, a.arg(name)) for name, _ in fields])))),
            )
            continue
        ((fname, ftype),) = fields
        L.func(
            top,
            "c_" + kind,
            a.ty(ftype),
            L.UT("const"),
            e.seq(e.ret(L.uv("const", kind, L.mk("c_" + kind, p(fname, e.v("arg")))))),
        )


def module(e):
    top = [
        e.let("cf", e.import_local("cf", classfile.FILE)),
        e.let("ibd", e.import_local("ibd", inarybay_dynamic.FILE)),
        e.let("d", e.define()),
        e.option_type_let(),
    ]
    L = Lib(e, QUAL, "jvm-asm")
    a = A(e, L)
    records(e, L, a, top)
    for name in FUNCTIONS:
        L.declare(top, name)
    pool_functions(e, L, a, top)
    helper_functions(e, L, a, top)
    effect_function(e, L, a, top)
    layout_functions(e, L, a, top)
    analyze_function(e, L, a, top)
    method_object(e, L, a, top)
    class_object(e, L, a, top)
    top_functions(e, L, a, top)
    top.append(e.finish(e.v("d")))
    consts = ["c_int", "c_long", "c_float", "c_double", "c_string", "c_class", "c_mtype", "c_handle"]
    arg_types = ["class_args", "member_args", "indy_args", "tswitch_args", "lswitch_args", "handle_args", "handler"]
    top.append(
        e.ret(
            e.rec(
                p("class_new", e.v("class_new")),
                *[p(name, e.v(name)) for name in consts],
                p("ops", e.rec(*[p(name, e.int_of(op)) for name, op, _ in opcodes.OPCODES])),
                p("access", e.rec(*[p(k, e.int_of(v)) for k, v in asm_tables.ACCESS.items()])),
                p("handle_kinds", e.rec(*[p(k, e.int_of(v)) for k, v in asm_tables.HANDLE_KINDS.items()])),
                p("array_types", e.rec(*[p(k, e.int_of(v)) for k, v in asm_tables.ARRAY_TYPES.items()])),
                p("class_type", e.fld(e.v("ob_cls"), "type")),
                p("method_type", e.fld(e.v("ob_method"), "type")),
                p("const_type", L.UT("const")),
                p("error_type", L.T("error")),
                *[p(name + "_type", L.T(name)) for name in arg_types],
            )
        )
    )
    return top
