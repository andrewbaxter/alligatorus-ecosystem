"""java.atz, part one: the representation the java target compiles to, shared by its types (java_types.py), its
declarations (java_decls.py), its hooks (java_hooks.py) and its module (java.py). See java.py.

Code is a list of symbolic JVM instructions (`vinsn`: opcodes with their operands, labels as ints, members by
name and descriptor, function symbols by name), replayed into a jvm_asm.atz method builder when the application
assembles its classes (`h_class_bytes`). Every value lives in a local: an operation loads its operands, runs, and
stores its result into a fresh local, so the operand stack is empty between statements and control flow never
crosses a non-empty stack; a `vval` names a value's type and where it is (`vsrc`: a local, a constant, a static
field, an instance field of an object in a local, an element of an array in a local, a function symbol or a JDK
static method: a `MethodHandle` constant when loaded). A function compiles in a `vmod`, a builder of its own
(locals, labels, the landings' locals and classes, the units and dependency cells it uses); a compiled function is
a `vunit` whose spec is a method (`fn`), a declared type's class a `vunit` whose spec is a class (`cls`); every
unit carries the builder's items as its needs (`vneeds`, gathered transitively when the application assembles) and
the location its assembly errors are reported at."""

from .. import target_builder as tm
from ..source_builder import entry
from ..target_builder import (
    argument,
    aspect_call,
    accessor,
    body,
    code_type,
    code_value_has_value,
    code_value_type,
    code_value_value_type,
    code_value_value,
    define_object,
    has_aspect,
    inner_field,
    int_type,
    loc,
    loc_type,
    lowered_object_type,
    method,
    construct,
    outer,
    reinterpret,
    return_method,
    string_type,
    object_type,
    eval_type,
    xx,
    xx_type,
)
from . import asm as asm_mod
from . import jar as jar_mod
from .asm import A
from .asm_tables import ARRAY_TYPES, HANDLE_KINDS, OP

TARGET = "java"
MAJOR = 65  # Java 21

# the JVM sorts of a type's values: how they load, store, return and how many local slots they take
SORT_INT, SORT_LONG, SORT_FLOAT, SORT_DOUBLE, SORT_REF, SORT_VOID = range(6)
LOAD_OPS = {
    SORT_INT: OP["iload"],
    SORT_LONG: OP["lload"],
    SORT_FLOAT: OP["fload"],
    SORT_DOUBLE: OP["dload"],
    SORT_REF: OP["aload"],
}
STORE_OPS = {
    SORT_INT: OP["istore"],
    SORT_LONG: OP["lstore"],
    SORT_FLOAT: OP["fstore"],
    SORT_DOUBLE: OP["dstore"],
    SORT_REF: OP["astore"],
}
RETURN_OPS = {
    SORT_INT: OP["ireturn"],
    SORT_LONG: OP["lreturn"],
    SORT_FLOAT: OP["freturn"],
    SORT_DOUBLE: OP["dreturn"],
    SORT_REF: OP["areturn"],
    SORT_VOID: OP["return"],
}
# array element access by the element's descriptor: (load, store, newarray code)
ARRAY_OPS = {
    "I": ("iaload", "iastore", ARRAY_TYPES["int"]),
    "J": ("laload", "lastore", ARRAY_TYPES["long"]),
    "F": ("faload", "fastore", ARRAY_TYPES["float"]),
    "D": ("daload", "dastore", ARRAY_TYPES["double"]),
    "B": ("baload", "bastore", ARRAY_TYPES["byte"]),
    "Z": ("baload", "bastore", ARRAY_TYPES["boolean"]),
    "S": ("saload", "sastore", ARRAY_TYPES["short"]),
    "C": ("caload", "castore", ARRAY_TYPES["char"]),
}
OBJECT = "java/lang/Object"
METHOD_HANDLE = "java/lang/invoke/MethodHandle"
HANDLE_DESC = "L" + METHOD_HANDLE + ";"
ERROR = "java/lang/Error"
EXCEPTION = "java/lang/Exception"
THROWABLE = "java/lang/Throwable"
OBJECT_METHODS = "java/lang/runtime/ObjectMethods"
OBJECT_METHODS_DESC = (
    "(Ljava/lang/invoke/MethodHandles$Lookup;Ljava/lang/String;Ljava/lang/invoke/TypeDescriptor;Ljava/lang/Class;"
    "Ljava/lang/String;[Ljava/lang/invoke/MethodHandle;)Ljava/lang/Object;"
)
# the bytes a str key's text may not hold to be a field name as it is
FIELD_NAME_FORBIDDEN = [ord(c) for c in ".;[/"]
# the constant pool slots a holder class packs function methods up to (the limit is 65534)
POOL_PACK = 60000

# pool constants of an invokedynamic site
VCONST_KINDS = {
    "cls": [("name", "str")],
    "str": [("v", "str")],
    "handle": [("kind", "int"), ("owner", "str"), ("name", "str"), ("desc", "str"), ("itf", "bool")],
}
# the symbolic instructions
VINSN_KINDS = {
    "op": [("opcode", "int")],
    "local": [("opcode", "int"), ("index", "int")],
    "iinc": [("index", "int"), ("delta", "int")],
    "push_int": [("v", "int")],
    "push_long": [("v", "long")],
    "push_float": [("bits", "uint")],
    "push_double": [("bits", "ulong")],
    "push_str": [("v", "str")],
    "field": [("opcode", "int"), ("owner", "str"), ("name", "str"), ("desc", "str")],
    "invoke": [("opcode", "int"), ("owner", "str"), ("name", "str"), ("desc", "str"), ("itf", "bool")],
    # a function symbol's static method (relocated into its holder class at assembly): the call, the handle
    "call_fn": [("sym", "str"), ("desc", "str")],
    "push_fn": [("sym", "str"), ("desc", "str")],
    # a method handle constant of a JDK member
    "push_handle": [("kind", "int"), ("owner", "str"), ("name", "str"), ("desc", "str"), ("itf", "bool")],
    "indy": [("name", "str"), ("desc", "str"), ("handle", "vconst"), ("args", "list_vconst")],
    "type_op": [("opcode", "int"), ("name", "str")],
    "newarray": [("atype", "int")],
    "jump": [("opcode", "int"), ("label", "int")],
    "mark": [("label", "int")],
    # a guarded region whose catch class is the class of the landing `dest`, resolved at the end of the function
    "guard": [("start", "int"), ("end", "int"), ("handler", "int"), ("dest", "jump_key")],
    "try_catch": [("start", "int"), ("end", "int"), ("handler", "int"), ("catch", "opt_str")],
    "line": [("n", "int")],
}
# where a value is
VSRC_KINDS = {
    "local": [("index", "int")],
    "cint": [("v", "int")],
    "clong": [("v", "long")],
    "cfloat": [("bits", "uint")],
    "cdouble": [("bits", "ulong")],
    "cstr": [("v", "str")],
    "cnull": [],
    "sfield": [("owner", "str"), ("name", "str"), ("desc", "str")],
    "field": [("obj", "int"), ("owner", "str"), ("name", "str"), ("desc", "str")],
    # an element of the array in local `arr` at the index in local `index` (`desc`: the element's)
    "elem": [("arr", "int"), ("index", "int"), ("desc", "str")],
    # a function value: a function's symbol, or a JDK static method (`itf`: declared on an interface)
    "sym": [("name", "str")],
    "smethod": [("owner", "str"), ("name", "str"), ("itf", "bool")],
}


class J(A):
    """Shorthands for the java target's builders: the assembler builder's (`A`: types, lists, arithmetic) plus the
    symbolic instructions and value sources."""

    def __init__(self, builder, L):
        super().__init__(builder, L)
        # map values are boxed
        self.int_box = builder.module_builder.types_int_box()

    def ty(self, name):
        builder = self.builder
        if name == "opt_str":
            return self.L.option_type(self.str)
        if name == "jump_key":
            return builder.types_jump_key()
        if name == "vconst":
            return self.L.union_type("vconst")
        if name == "list_vconst":
            return builder.list_type(self.L.union_type("vconst"))
        return super().ty(name)

    def insn(self, tag, **fields):
        """A symbolic instruction value (in a body)."""
        L = self.L
        return L.union_value("vinsn", tag, L.make("vi_" + tag, *[entry(k, v) for k, v in fields.items()]))

    def src(self, tag, **fields):
        L = self.L
        return L.union_value("vsrc", tag, L.make("vs_" + tag, *[entry(k, v) for k, v in fields.items()]))

    def op(self, name):
        return self.insn("op", opcode=self.n(OP[name]))

    def local(self, name, index):
        return self.insn("local", opcode=self.n(OP[name]), index=index)

    def jump(self, name, label):
        return self.insn("jump", opcode=self.n(OP[name]), label=label)

    def mark(self, label):
        return self.insn("mark", label=label)

    def field(self, name, owner, fname, desc):
        return self.insn("field", opcode=self.n(OP[name]), owner=owner, name=fname, desc=desc)

    def invoke(self, name, owner, mname, desc, itf=None):
        itf_ = self.L.false() if itf is None else itf
        return self.insn("invoke", opcode=self.n(OP[name]), owner=owner, name=mname, desc=desc, itf=itf_)

    def type_op(self, name, cls):
        return self.insn("type_op", opcode=self.n(OP[name]), name=cls)

    def s(self, text):
        return self.builder.string(text)


def insts_new(builder):
    return builder.list_new(builder.lower(builder.use("vinsn_t")))


def vval(builder, ty_, src, temp=False, place=False):
    """A java value: its type and where it is (`src`). `temp`: a fresh local of its own (a binding reuses it);
    `place`: it can be assigned to (a local binding, a field, an array element)."""
    return tm.temp_place_value(builder, "vval", ty_, "src", src, temp, place)


def vv(builder, cve_tp):
    return reinterpret(builder, code_value_value(builder, cve_tp), "vval")


def cv_of_val(builder, code, ty_, src, temp=False, place=False):
    """A code value of the java value of type `ty_` at `src`."""
    return tm.code_value_of(builder, code, vval(builder, ty_, src, temp, place))


def vv_src(builder, cve_tp):
    return builder.call_method(vv(builder, cve_tp), "src", builder.tuple())


def append_code(builder, out, code_tp):
    return hf_rec(builder, "h_append", entry("out", out), entry("code", code_tp))


def hf(builder, name, arg):
    return tm.host_call(builder, name, arg)


def hf_rec(builder, name, *fields):
    return tm.host_call_record(builder, name, *fields)


def code_of(builder, insts):
    return hf(builder, "host_code", insts)


def load(builder, out, cv):
    """Appends the loads of the value `cv` to `out` (its code is appended by the caller)."""
    return builder.foreach(
        hf_rec(builder, "h_load", entry("xx", xx(builder)), entry("v", vv(builder, cv))),
        "__li",
        tm.push(builder, out, builder.use("__li")),
    )


def xmod(builder):
    return xmod_ret(builder, builder.module_builder.types_code_value())


def xmod_ret(builder, ret_inner):
    return builder.call_method(
        tm.unwrap_method(
            builder,
            builder.call(
                builder.module_builder.reinterpret(),
                builder.tuple(
                    loc(builder), builder.field(xx(builder), "target"), lowered_object_type(builder, "vtarget")
                ),
            ),
            ret_inner,
        ),
        "mod",
        builder.tuple(),
    )


def xmod_must(builder, xx_):
    return builder.call_method(
        builder.call(
            builder.module_builder.must_reinterpret(),
            builder.tuple(builder.field(xx_, "target"), lowered_object_type(builder, "vtarget")),
        ),
        "mod",
        builder.tuple(),
    )


def sort_of(builder, xx_, typ):
    return aspect_call(builder, xx_, typ, "vtype_m", "sort")


def desc_of(builder, xx_, typ):
    return aspect_call(builder, xx_, typ, "vtype_m", "desc")


def mdesc_of(builder, xx_, typ):
    """The method descriptor of the function type `typ` (its values are method handles: `desc_of` is the handle's)."""
    return aspect_call(builder, xx_, typ, "vfn_m", "mdesc")


def class_of(builder, xx_, typ):
    """The internal class name of the reference type `typ`."""
    return hf(builder, "h_class_of_desc", desc_of(builder, xx_, typ))


def width_of(builder, xx_, typ):
    return hf(builder, "h_width", sort_of(builder, xx_, typ))


def fresh_local(builder, mod, typ):
    """A fresh local of the module `mod` for a value of type `typ`."""
    return builder.call_method(mod, "fresh_local", width_of(builder, xx(builder), typ))


def store_into(builder, out, index, typ):
    """Appends the store of the stack top into local `index` (a value of type `typ`)."""
    return tm.push(
        builder,
        out,
        hf_rec(builder, "h_store", entry("index", index), entry("sort", sort_of(builder, xx(builder), typ))),
    )


def is_java(builder, xx_, cv):
    return hf_rec(builder, "h_is_java", entry("xx", xx_), entry("cv", cv))


def to(builder, ty_, cv):
    """`cv` converted to the java type `ty_` (in a body returning eresult(cve))."""
    return tm.unwrap_code_value_method(builder, tm.cast_value(builder, xx(builder), loc(builder), ty_, cv))


def result_local(builder, out, mod, typ, loads):
    """Appends `loads` (statements appending the operation's instructions to `out`), then stores the stack top into a
    fresh local of `mod`, bound as `__rl`; yields the value in it (a temp)."""
    return builder.sequence(
        builder.let("__rl", fresh_local(builder, mod, typ)),
        *loads,
        store_into(builder, out, builder.use("__rl"), typ),
    )


def value_ty(builder, xx_, typ):
    """The java type holding the values of `typ`: a declaration's stand-in (a dependency, a static) is the type it
    names; any other type is itself."""
    return builder.if_else(
        has_aspect(builder, xx_, typ, "vfdep_m"),
        aspect_call(builder, xx_, typ, "vfdep_m", "ty"),
        builder.if_else(
            has_aspect(builder, xx_, typ, "vstatic_m"), aspect_call(builder, xx_, typ, "vstatic_m", "ty"), typ
        ),
    )


def ensure_local(builder, j, out, mod, cv, typ, bind="__ol"):
    """Statements binding `bind` to a local holding the value `cv` (its own local, or a fresh one it is stored into);
    the value's code is appended by the caller."""
    return [
        builder.let(bind + "v", vv(builder, cv)),
        builder.let(
            bind,
            j.match(
                builder.call_method(builder.use(bind + "v"), "src", builder.tuple()),
                bind + "s",
                [("local", builder.field(builder.use(bind + "s"), "index"))],
                builder.module_builder.labeled(
                    bind + "l",
                    builder.sequence(
                        builder.let(bind + "n", fresh_local(builder, mod, typ)),
                        load(builder, out, cv),
                        store_into(builder, out, builder.use(bind + "n"), typ),
                        builder.module_builder.return_to(bind + "l", builder.use(bind + "n")),
                    ),
                ),
            ),
        ),
    ]


def exc_classes(builder, xx_, throws_opt):
    """The `Exceptions` entries of a function type's `throws` (an option of a class type): its class, or none."""
    return builder.match_of(
        throws_opt,
        "__ex",
        None,
        entry("some", builder.list_new(string_type(builder), class_of(builder, xx_, builder.use("__ex")))),
        entry("none", builder.list_new(string_type(builder))),
    )


def vmethod_rec(builder, name, desc, flags, insns, throws=None):
    """A `vmethod` value (in a body)."""
    return builder.module_builder.as_(
        builder.record(
            entry("name", name),
            entry("desc", desc),
            entry("flags", flags),
            entry("insns", insns),
            entry("throws", builder.list_new(string_type(builder)) if throws is None else throws),
        ),
        builder.lower(builder.use("vmethod_r_t")),
    )


def vclass_rec(builder, name, super_name, interfaces, flags, fields, methods, permitted=None):
    """A `vclass` value (in a body)."""
    return builder.module_builder.as_(
        builder.record(
            entry("name", name),
            entry("super_name", super_name),
            entry("interfaces", interfaces),
            entry("flags", flags),
            entry("fields", fields),
            entry("methods", methods),
            entry("permitted", builder.list_new(string_type(builder)) if permitted is None else permitted),
        ),
        builder.lower(builder.use("vclass_r_t")),
    )


# --- records, unions and objects ---


def records(builder, L, j, x):
    """The constant, instruction and source unions, the class specification records, the unit spec union, the
    builder's bookkeeping records."""
    for kind, fields in VCONST_KINDS.items():
        L.record(x, "vc_" + kind)
        L.implement(x, "vc_" + kind, *[entry(n, j.ty(t_)) for n, t_ in fields])
    L.union(x, "vconst")
    for kind in VCONST_KINDS:
        L.variant(x, "vconst", kind, "vc_" + kind)
    x.append(builder.let("vconst_t", L.union_type("vconst")))
    for kind, fields in VINSN_KINDS.items():
        L.record(x, "vi_" + kind)
        L.implement(x, "vi_" + kind, *[entry(n, j.ty(t_)) for n, t_ in fields])
    L.union(x, "vinsn")
    for kind in VINSN_KINDS:
        L.variant(x, "vinsn", kind, "vi_" + kind)
    x.append(builder.let("vinsn_t", L.union_type("vinsn")))
    for kind, fields in VSRC_KINDS.items():
        L.record(x, "vs_" + kind)
        L.implement(x, "vs_" + kind, *[entry(n, j.ty(t_)) for n, t_ in fields])
    L.union(x, "vsrc")
    for kind in VSRC_KINDS:
        L.variant(x, "vsrc", kind, "vs_" + kind)
    x.append(builder.let("vsrc_t", L.union_type("vsrc")))
    L.record(x, "vfield")
    L.implement(x, "vfield", entry("name", j.str), entry("desc", j.str), entry("flags", j.int))
    L.record(x, "vmethod")
    L.implement(
        x,
        "vmethod",
        entry("name", j.str),
        entry("desc", j.str),
        entry("flags", j.int),
        entry("insns", builder.list_type(L.union_type("vinsn"))),
        entry("throws", builder.list_type(j.str)),
    )
    L.record(x, "vclass")
    L.implement(
        x,
        "vclass",
        entry("name", j.str),
        entry("super_name", j.str),
        entry("interfaces", builder.list_type(j.str)),
        entry("flags", j.int),
        entry("fields", builder.list_type(L.record_type("vfield"))),
        entry("methods", builder.list_type(L.record_type("vmethod"))),
        entry("permitted", builder.list_type(j.str)),
    )
    # a unit's spec: a class, or a function's static method (packed into a holder class by the application)
    L.record(x, "vus_cls")
    L.implement(x, "vus_cls", entry("cls", L.record_type("vclass")))
    L.record(x, "vus_fn")
    L.implement(x, "vus_fn", entry("method", L.record_type("vmethod")))
    # a jar dependency: the `vt_jar` object (java_jar.py) as an `eval.value` (the object type is defined after
    # the records)
    L.record(x, "vus_jar")
    L.implement(x, "vus_jar", entry("jar", builder.module_builder.eval_value()))
    L.union(x, "vunitspec")
    L.variant(x, "vunitspec", "cls", "vus_cls")
    L.variant(x, "vunitspec", "fn", "vus_fn")
    L.variant(x, "vunitspec", "jar", "vus_jar")
    L.record(x, "vslot")
    L.implement(x, "vslot", entry("key", builder.types_jump_key()), entry("index", j.int))
    L.record(x, "vlabel")
    L.implement(x, "vlabel", entry("key", builder.types_jump_key()), entry("label", j.int))
    L.record(x, "vparam")
    L.implement(x, "vparam", entry("name", j.str), entry("ty", eval_type(builder)))
    # the landings' classes: a landing catching a class, a landing passing on to its parent (or out of the function)
    L.record(x, "vland_cls")
    L.implement(x, "vland_cls", entry("key", builder.types_jump_key()), entry("cls", j.str))
    L.record(x, "vland_parent")
    L.implement(
        x,
        "vland_parent",
        entry("key", builder.types_jump_key()),
        entry("parent", L.option_type(builder.types_jump_key())),
    )


def objects(builder, L, j, x):
    """`vcode`, `vval`, `vbinding`, `vcell`, `vdepuse`, `vunit`, `vneeds`, `vmod`, `vtarget`, the type objects."""
    tm.define_interface(
        builder,
        x,
        "vtype_m",
        entry("desc", string_type(builder)),
        entry("sort", int_type(builder)),
        entry("base", eval_type(builder)),
    )
    for m in [
        "vint_m",
        "vlong_m",
        "vfloat_m",
        "vdouble_m",
        "vbool_m",
        "vbyte_m",
        "vshort_m",
        "vchar_m",
        "vstring_m",
        "vvoid_m",
        "vunitt_m",
    ]:
        tm.define_interface(builder, x, m)
    tm.define_interface(
        builder,
        x,
        "vfn_m",
        entry("parameters", builder.list_type(eval_type(builder))),
        entry("ret", eval_type(builder)),
        entry("throws", builder.call(builder.module_builder.types_option(), eval_type(builder))),
        entry("mdesc", string_type(builder)),
    )
    tm.define_interface(builder, x, "varray_m", entry("element", eval_type(builder)))
    tm.define_interface(builder, x, "varraynew_m", entry("element", eval_type(builder)))
    tm.define_interface(builder, x, "vis_m", entry("ty", eval_type(builder)))
    tm.define_interface(builder, x, "vcast_m", entry("ty", eval_type(builder)))
    tm.define_interface(builder, x, "vmod_m")
    tm.define_interface(builder, x, "vbinding_m")
    tm.define_interface(builder, x, "vthrow_m")
    tm.define_interface(builder, x, "vpanic_m")
    define_object(
        builder, x, "vcode", "java code", builder.record(entry("insns", builder.list_type(builder.use("vinsn_t"))))
    )
    x.append(builder.implement_interface(builder.use("vcode"), builder.module_builder.builtin("eval", "code_dyn")))
    method(
        builder,
        x,
        "vcode",
        "insns",
        builder.tuple(),
        builder.list_type(builder.use("vinsn_t")),
        inner_field(builder, "insns"),
    )
    define_object(
        builder,
        x,
        "vval",
        "java value",
        builder.record(
            entry("ty", eval_type(builder)),
            entry("src", builder.use("vsrc_t")),
            entry("temp", j.bool),
            entry("place", j.bool),
        ),
    )
    x.append(
        builder.implement_interface(
            builder.use("vval"),
            builder.field(builder.use("values"), "retag"),
            entry(
                "retag",
                vval(
                    builder,
                    builder.use("arg"),
                    inner_field(builder, "src"),
                    inner_field(builder, "temp"),
                    inner_field(builder, "place"),
                ),
            ),
        )
    )
    accessor(builder, x, "vval", "ty", eval_type(builder))
    accessor(builder, x, "vval", "src", builder.use("vsrc_t"))
    accessor(builder, x, "vval", "temp", j.bool)
    accessor(builder, x, "vval", "place", j.bool)
    x.append(
        builder.implement_interface(
            builder.use("vval"),
            builder.module_builder.eval_value(),
            entry("type", inner_field(builder, "ty")),
            entry("artifact_exporter", tm.artifact_exporter_implementation(builder, "vval")),
        )
    )
    # a binding: a local of the type
    define_object(
        builder, x, "vbinding", "java binding", builder.record(entry("index", j.int), entry("ty", eval_type(builder)))
    )
    accessor(builder, x, "vbinding", "index", j.int)
    accessor(builder, x, "vbinding", "ty", eval_type(builder))
    x.append(builder.implement_interface(builder.use("vbinding"), builder.module_builder.eval_binding_slot()))
    x.append(
        builder.implement_interface(
            builder.use("vbinding"),
            builder.field(builder.use("values"), "retag_slot"),
            entry(
                "retag_slot",
                construct(
                    builder, "vbinding", entry("index", inner_field(builder, "index")), entry("ty", builder.use("arg"))
                ),
            ),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("vbinding"),
            builder.module_builder.eval_binding(),
            entry(
                "use",
                tm.ok_code_value(
                    builder,
                    tm.code_value_of(
                        builder,
                        argument(builder, "code"),
                        vval(
                            builder,
                            inner_field(builder, "ty"),
                            j.src("local", index=inner_field(builder, "index")),
                            place=True,
                        ),
                    ),
                ),
            ),
            entry("drop", tm.binding_drop_body(builder)),
            entry("fork", outer(builder)),
            entry("merge", builder.eresult_ok(builder.module_builder.eval_binding(), outer(builder))),
        )
    )
    tm.define_empty_binding(builder, x, "vebinding", "java empty value binding")
    tm.dependency_cell(builder, x, "vcell", "java dependency cell")
    tm.define_record(
        builder,
        x,
        "vdepuse",
        "java dependency use",
        [("cell", object_type(builder, "vcell")), ("loc", loc_type(builder))],
    )
    tm.define_interface(
        builder,
        x,
        "vfdep_m",
        entry("id", tm.unique_type(builder)),
        entry("name", string_type(builder)),
        entry("parameters", builder.list_type(string_type(builder))),
        entry("ty", eval_type(builder)),
        entry("cell", object_type(builder, "vcell")),
    )
    tm.define_interface(
        builder,
        x,
        "vstatic_m",
        entry("owner", string_type(builder)),
        entry("name", string_type(builder)),
        entry("ty", eval_type(builder)),
        entry("is_field", j.bool),
        entry("is_iface", j.bool),
    )
    # a unit: its symbol (a class name, or a function's symbol), its spec, what it needs (a `vneeds`, as an
    # `eval.value`) and where its assembly errors are reported
    tm.define_record(
        builder,
        x,
        "vunit",
        "java unit",
        [
            ("sym", string_type(builder)),
            ("spec", L.union_type("vunitspec")),
            ("needs", builder.module_builder.eval_value()),
            ("loc", loc_type(builder)),
        ],
    )
    define_object(
        builder,
        x,
        "vneeds",
        "java needs",
        builder.record(
            entry("id", tm.unique_type(builder)),
            entry("funcs", builder.list_type(object_type(builder, "vunit"))),
            entry("tunits", builder.list_type(object_type(builder, "vunit"))),
            entry("uses", builder.list_type(object_type(builder, "vdepuse"))),
        ),
    )
    for fld, fty in [
        ("id", tm.unique_type(builder)),
        ("funcs", builder.list_type(object_type(builder, "vunit"))),
        ("tunits", builder.list_type(object_type(builder, "vunit"))),
        ("uses", builder.list_type(object_type(builder, "vdepuse"))),
    ]:
        accessor(builder, x, "vneeds", fld, fty)
    _needs_gather(builder, L, j, x)
    # the function builder: counters, locals, labels, the landings' slots and classes, the exception destinations
    # transferred to, the function's exception class, the units and cells it uses
    define_object(
        builder,
        x,
        "vmod",
        "java module",
        builder.record(
            entry("id", tm.unique_type(builder)),
            entry("n", j.int),
            entry("xx", builder.call(builder.module_builder.types_option(), builder.types_expr_context())),
            entry("locals", j.int),
            entry("funcs", builder.list_type(object_type(builder, "vunit"))),
            entry("tunits", builder.list_type(object_type(builder, "vunit"))),
            entry("uses", builder.list_type(object_type(builder, "vdepuse"))),
            entry("labels", builder.list_type(L.record_type("vlabel"))),
            entry("exits", builder.list_type(L.record_type("vslot"))),
            entry("excs", builder.list_type(L.record_type("vslot"))),
            entry("land_cls", builder.list_type(L.record_type("vland_cls"))),
            entry("land_parent", builder.list_type(L.record_type("vland_parent"))),
            entry("dests", builder.list_type(builder.types_jump_key())),
            entry("exc_cls", builder.call(builder.module_builder.types_option(), string_type(builder))),
        ),
    )
    define_object(builder, x, "vtarget", "java target", builder.record(entry("mod", object_type(builder, "vmod"))))
    accessor(builder, x, "vtarget", "mod", object_type(builder, "vmod"))
    accessor(builder, x, "vmod", "id", tm.unique_type(builder))
    accessor(builder, x, "vmod", "funcs", builder.list_type(object_type(builder, "vunit")))
    accessor(builder, x, "vmod", "uses", builder.list_type(object_type(builder, "vdepuse")))
    for vo in ["vmod"]:
        tm.marker_type(builder, x, vo, vo, vo + "_m", builder.aspect_dispatch(tm.lower_use(builder, vo + "_m_id")))
        x.append(builder.implement_interface(builder.use(vo), object_type(builder, vo + "_m")))
    # the type objects (implemented by java_types.py and java_decls.py) and their identity markers
    for obj, desc in [
        ("vt_int", "java int type"),
        ("vt_long", "java long type"),
        ("vt_float", "java float type"),
        ("vt_double", "java double type"),
        ("vt_byte", "java byte type"),
        ("vt_short", "java short type"),
        ("vt_char", "java char type"),
        ("vt_bool", "java bool type"),
        ("vt_string", "java string type"),
        ("vt_void", "java void type"),
        ("vt_unit", "java unit type"),
        ("vthrow", "java throw"),
        ("vpanic", "java panic"),
    ]:
        define_object(builder, x, obj, desc, builder.tuple())
    define_object(
        builder,
        x,
        "vt_fn",
        "java function type",
        builder.record(
            entry("parameters", builder.list_type(eval_type(builder))),
            entry("ret", eval_type(builder)),
            entry("throws", builder.call(builder.module_builder.types_option(), eval_type(builder))),
            entry("mdesc", string_type(builder)),
        ),
    )
    # an array type and its constructor carry the element's descriptor (a type answers its descriptor without a
    # context)
    define_object(
        builder,
        x,
        "vt_array",
        "java array type",
        builder.record(entry("element", eval_type(builder)), entry("desc", string_type(builder))),
    )
    define_object(
        builder,
        x,
        "vt_array_new",
        "java array constructor",
        builder.record(entry("element", eval_type(builder)), entry("desc", string_type(builder))),
    )
    define_object(builder, x, "vt_is", "java instanceof", builder.record(entry("ty", eval_type(builder))))
    define_object(builder, x, "vt_cast", "java checkcast", builder.record(entry("ty", eval_type(builder))))
    keys_t = builder.list_type(builder.module_builder.types_constkey())
    unit_opt_t = builder.call(builder.module_builder.types_option(), object_type(builder, "vunit"))
    members_t = builder.list_type(
        builder.record(
            entry("key", builder.module_builder.types_constkey()),
            entry("name", string_type(builder)),
            entry("ty", eval_type(builder)),
        )
    )
    variants_t = builder.list_type(
        builder.record(entry("key", builder.module_builder.types_constkey()), entry("ty", eval_type(builder)))
    )
    define_object(
        builder,
        x,
        "vt_rec",
        "java record type",
        builder.record(
            entry("id", tm.unique_type(builder)),
            entry("sym", string_type(builder)),
            entry("named", builder.call(builder.module_builder.types_option(), string_type(builder))),
            entry("impl", j.bool),
            entry("keys", keys_t),
            entry("elems", builder.list_type(eval_type(builder))),
            entry("names", builder.list_type(string_type(builder))),
            entry("super_name", string_type(builder)),
            entry("ctor", string_type(builder)),
            entry("unit", unit_opt_t),
        ),
    )
    define_object(
        builder,
        x,
        "vt_tagged",
        "java tagged union type",
        builder.record(
            entry("id", tm.unique_type(builder)),
            entry("sym", string_type(builder)),
            entry("named", builder.call(builder.module_builder.types_option(), string_type(builder))),
            entry("impl", j.bool),
            entry("variants", variants_t),
            entry("unit", unit_opt_t),
            entry("vunits", builder.list_type(object_type(builder, "vunit"))),
        ),
    )
    define_object(
        builder,
        x,
        "vt_variant",
        "java variant constructor",
        builder.record(
            entry("ty", eval_type(builder)),
            entry("key", builder.module_builder.types_constkey()),
            entry("index", j.int),
            entry("payload", eval_type(builder)),
        ),
    )
    define_object(
        builder,
        x,
        "vt_obj",
        "java object type",
        builder.record(
            entry("id", tm.unique_type(builder)),
            entry("name", string_type(builder)),
            entry("host", j.bool),
            entry("itf", j.bool),
            entry("methods", members_t),
            entry("fields", members_t),
            entry("unit", unit_opt_t),
        ),
    )
    define_object(
        builder,
        x,
        "vt_hnew",
        "java host constructor",
        builder.record(entry("cls", eval_type(builder)), entry("parameters", builder.list_type(eval_type(builder)))),
    )
    define_object(
        builder,
        x,
        "vt_mref",
        "java method reference",
        builder.record(
            entry("object", eval_type(builder)), entry("name", string_type(builder)), entry("sig", eval_type(builder))
        ),
    )
    define_object(
        builder,
        x,
        "vt_impl",
        "java implementation type",
        builder.record(
            entry("id", tm.unique_type(builder)),
            entry("sym", string_type(builder)),
            entry("name", string_type(builder)),
            entry("object", eval_type(builder)),
            entry("inner", eval_type(builder)),
            entry("methods", members_t),
            entry("unit", object_type(builder, "vunit")),
        ),
    )
    define_object(
        builder, x, "vt_inew", "java implementation constructor", builder.record(entry("ty", eval_type(builder)))
    )
    tm.define_interface(
        builder,
        x,
        "vrec_m",
        entry("keys", keys_t),
        entry("elems", builder.list_type(eval_type(builder))),
        entry("id", tm.unique_type(builder)),
        entry("sym", string_type(builder)),
        entry("super_name", string_type(builder)),
    )
    tm.define_interface(
        builder,
        x,
        "vtagged_m",
        entry("variants", variants_t),
        entry("id", tm.unique_type(builder)),
        entry("sym", string_type(builder)),
    )
    tm.define_interface(
        builder, x, "vvariant_m", entry("ty", eval_type(builder)), entry("key", builder.module_builder.types_constkey())
    )
    tm.define_interface(
        builder,
        x,
        "vobj_m",
        entry("id", tm.unique_type(builder)),
        entry("name", string_type(builder)),
        entry("host", j.bool),
        entry("itf", j.bool),
    )
    tm.define_interface(builder, x, "vmref_m", entry("object", eval_type(builder)), entry("name", string_type(builder)))
    tm.define_interface(
        builder,
        x,
        "vimpl_m",
        entry("id", tm.unique_type(builder)),
        entry("object", eval_type(builder)),
        entry("inner", eval_type(builder)),
        entry("methods", members_t),
    )
    tm.define_interface(builder, x, "vinew_m", entry("ty", eval_type(builder)))
    tm.define_interface(
        builder,
        x,
        "vhnew_m",
        entry("cls", eval_type(builder)),
        entry("parameters", builder.list_type(eval_type(builder))),
    )


def mod_new_stmts(builder, id_expr):
    """Statements binding `m` to a fresh builder of identity `id_expr` with its own context."""
    return [
        builder.let(
            "m",
            construct(
                builder,
                "vmod",
                entry("id", id_expr),
                entry("n", builder.int_of(0)),
                entry("xx", builder.option_none(builder.types_expr_context())),
                entry("locals", builder.int_of(0)),
                entry("funcs", builder.list_new(lowered_object_type(builder, "vunit"))),
                entry("tunits", builder.list_new(lowered_object_type(builder, "vunit"))),
                entry("uses", builder.list_new(lowered_object_type(builder, "vdepuse"))),
                entry("labels", builder.list_new(builder.lower(builder.use("vlabel_r_t")))),
                entry("exits", builder.list_new(builder.lower(builder.use("vslot_r_t")))),
                entry("excs", builder.list_new(builder.lower(builder.use("vslot_r_t")))),
                entry("land_cls", builder.list_new(builder.lower(builder.use("vland_cls_r_t")))),
                entry("land_parent", builder.list_new(builder.lower(builder.use("vland_parent_r_t")))),
                entry("dests", builder.list_new(builder.types_jump_key())),
                entry("exc_cls", builder.option_none(string_type(builder))),
            ),
        ),
        builder.let("tgt", construct(builder, "vtarget", entry("mod", builder.use("m")))),
        builder.let("vx", builder.call(builder.eval_builtin("eval_context"), builder.tuple())),
        builder.let(
            "sc",
            builder.call(
                builder.eval_builtin("scope"),
                builder.record(
                    entry("vx", builder.use("vx")),
                    entry(
                        "entries",
                        builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_binding()),
                    ),
                ),
            ),
        ),
        builder.let(
            "ctx",
            builder.call(
                builder.eval_builtin("expr_context"),
                builder.record(
                    entry("scope", builder.use("sc")),
                    entry(
                        "target", builder.module_builder.as_(builder.use("tgt"), builder.module_builder.eval_target())
                    ),
                    entry("vx", builder.use("vx")),
                    entry("exception_type", builder.module_builder.option_none_type()),
                ),
            ),
        ),
        builder.call_method(builder.use("m"), "set_xx", builder.use("ctx")),
    ]


DEP = tm.DependencyCompile("vunit", "$", lambda builder, f: mod_new_stmts(builder, f("id")), lambda builder, field: ())


# --- host functions ---


def host_functions(builder, L, j, x):
    """`h_insts`, `h_code`, `h_append`, `h_is_java`, `h_width`, `h_load`, `h_store`, `h_store_to`, the array element
    opcodes, `h_class_of_desc`, `h_const_str`, `h_fn_desc`, `h_pool_bound`, `h_class_bytes`."""
    tm.function_definition(
        builder, x, TARGET, "host_instructions", code_type(builder), builder.list_type(builder.use("vinsn_t"))
    )
    tm.function_definition(
        builder, x, TARGET, "host_code", builder.list_type(builder.use("vinsn_t")), code_type(builder)
    )
    x.append(builder.let("host_append_definition", builder.define_function(builder.use("d"), TARGET + ".h_append")))
    x.append(builder.let("h_append", builder.field(builder.use("host_append_definition"), "func")))
    builder.function_signatures["h_append"] = [
        builder.record(entry("out", builder.list_type(builder.use("vinsn_t"))), entry("code", code_type(builder))),
        builder.option_type_none(),
        builder.option_type_none(),
    ]
    tm.function_definition(
        builder,
        x,
        TARGET,
        "h_is_java",
        builder.record(entry("xx", xx_type(builder)), entry("cv", code_value_type(builder))),
        builder.module_builder.types_bool(),
    )
    tm.function_definition(builder, x, TARGET, "h_width", j.int, j.int)
    for name in ["h_load_op", "h_store_op", "h_return_op"]:
        tm.function_definition(
            builder,
            x,
            TARGET,
            name,
            builder.record(entry("xx", xx_type(builder)), entry("ty", eval_type(builder))),
            j.int,
        )
    tm.function_definition(
        builder,
        x,
        TARGET,
        "h_load",
        builder.record(entry("xx", xx_type(builder)), entry("v", object_type(builder, "vval"))),
        builder.list_type(builder.use("vinsn_t")),
    )
    tm.function_definition(
        builder,
        x,
        TARGET,
        "h_store",
        builder.record(entry("index", j.int), entry("sort", j.int)),
        builder.use("vinsn_t"),
    )
    for name in ["h_aload_op", "h_astore_op"]:
        tm.function_definition(builder, x, TARGET, name, j.str, j.int)
    tm.function_definition(builder, x, TARGET, "h_array_new", j.str, builder.use("vinsn_t"))
    tm.function_definition(builder, x, TARGET, "h_class_of_desc", j.str, j.str)
    tm.function_definition(builder, x, TARGET, "h_field_name", builder.module_builder.types_constkey(), j.str)
    tm.function_definition(builder, x, TARGET, "h_local_index", builder.use("vsrc_t"), j.int)
    tm.function_definition(
        builder,
        x,
        TARGET,
        "h_store_to",
        builder.record(
            entry("xx", xx_type(builder)),
            entry("place", object_type(builder, "vval")),
            entry("value", object_type(builder, "vval")),
        ),
        builder.list_type(builder.use("vinsn_t")),
    )
    tm.function_definition(
        builder,
        x,
        TARGET,
        "host_constant_string",
        builder.record(entry("xx", xx_type(builder)), entry("cv", code_value_type(builder))),
        j.str,
    )
    tm.function_definition(builder, x, TARGET, "h_pool_bound", L.record_type("vmethod"), j.int)
    tm.function_definition(
        builder,
        x,
        TARGET,
        "h_class_bytes",
        builder.record(
            entry("spec", L.record_type("vclass")),
            entry("holders", builder.map_type(j.str, j.str)),
            entry("supers", builder.map_type(j.str, j.str)),
            entry("loc", loc_type(builder)),
        ),
        builder.call(builder.module_builder.types_eresult(), j.bytes),
    )
    # the JVM descriptor of a function type
    tm.function_definition(
        builder,
        x,
        TARGET,
        "h_fn_desc",
        builder.record(
            entry("xx", xx_type(builder)),
            entry("parameters", builder.list_type(eval_type(builder))),
            entry("ret", eval_type(builder)),
        ),
        j.str,
    )
    tm.function_implementation(
        builder,
        x,
        "h_fn_desc",
        body(
            builder,
            builder.let("__ds", builder.list_new(j.str)),
            builder.foreach(
                argument(builder, "parameters"),
                "__p",
                tm.push(
                    builder,
                    builder.use("__ds"),
                    aspect_call(builder, argument(builder, "xx"), builder.use("__p"), "vtype_m", "desc"),
                ),
            ),
            builder.return_(
                builder.concatenate(
                    builder.string("("),
                    builder.join(builder.use("__ds"), ""),
                    builder.string(")"),
                    aspect_call(builder, argument(builder, "xx"), argument(builder, "ret"), "vtype_m", "desc"),
                )
            ),
        ),
    )
    tm.function_implementation(
        builder,
        x,
        "host_instructions",
        body(
            builder,
            builder.return_(
                builder.match_of(
                    builder.use("arg"),
                    "c",
                    None,
                    entry("none", insts_new(builder)),
                    entry(
                        "target",
                        builder.match_eresult(
                            builder.call_method(builder.use("c"), "cast", lowered_object_type(builder, "vcode")),
                            "r",
                            builder.call_method(builder.use("r"), "insns", builder.tuple()),
                            builder.module_builder.panic(builder.string("java: code belongs to another target")),
                        ),
                    ),
                )
            ),
        ),
    )
    tm.function_implementation(
        builder,
        x,
        "host_code",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    tm.construct_with(builder, "vcode", builder.record(entry("insns", builder.use("arg")))),
                    code_type(builder),
                )
            ),
        ),
    )
    tm.function_implementation(
        builder,
        x,
        "h_append",
        body(
            builder,
            builder.foreach(
                hf(builder, "host_instructions", argument(builder, "code")),
                "i",
                tm.push(builder, argument(builder, "out"), builder.use("i")),
            ),
        ),
    )
    tm.function_implementation(
        builder,
        x,
        "h_is_java",
        body(
            builder,
            builder.return_(
                builder.if_else(
                    code_value_has_value(builder, argument(builder, "cv")),
                    has_aspect(
                        builder, xx(builder), code_value_value_type(builder, argument(builder, "cv")), "vtype_m"
                    ),
                    builder.boolean(False),
                )
            ),
        ),
    )
    tm.function_implementation(
        builder,
        x,
        "h_width",
        body(
            builder,
            builder.return_(
                builder.if_else(
                    builder.if_else(
                        builder.equal(builder.use("arg"), j.n(SORT_LONG)),
                        L.true(),
                        builder.equal(builder.use("arg"), j.n(SORT_DOUBLE)),
                    ),
                    j.n(2),
                    j.n(1),
                )
            ),
        ),
    )

    def op_by_sort(sort_expr, table):
        out = L.panic(builder.string("java: a void value is loaded"))
        for sort, opcode in reversed(sorted(table.items())):
            out = builder.if_else(builder.equal(sort_expr, j.n(sort)), j.n(opcode), out)
        return out

    def by_desc(desc_expr, pick, fallback):
        out = fallback
        for d, ops in reversed(list(ARRAY_OPS.items())):
            out = builder.if_else(builder.equal(desc_expr, builder.string(d)), pick(ops), out)
        return out

    tm.function_implementation(
        builder,
        x,
        "h_aload_op",
        body(builder, builder.return_(by_desc(builder.use("arg"), lambda ops: j.n(OP[ops[0]]), j.n(OP["aaload"])))),
    )
    tm.function_implementation(
        builder,
        x,
        "h_astore_op",
        body(builder, builder.return_(by_desc(builder.use("arg"), lambda ops: j.n(OP[ops[1]]), j.n(OP["aastore"])))),
    )
    # a new array of the element descriptor `arg` (its length on the stack): a primitive's `newarray`, else
    # `anewarray` of the element's class
    tm.function_implementation(
        builder,
        x,
        "h_array_new",
        body(
            builder,
            builder.return_(
                by_desc(
                    builder.use("arg"),
                    lambda ops: j.insn("newarray", atype=j.n(ops[2])),
                    j.type_op("anewarray", hf(builder, "h_class_of_desc", builder.use("arg"))),
                )
            ),
        ),
    )

    src = builder.use("__s")

    def ret_out(*stmts):
        return builder.sequence(*stmts, builder.return_(builder.use("__out")))

    def out_push(insn):
        return tm.push(builder, builder.use("__out"), insn)

    tm.function_implementation(
        builder,
        x,
        "h_load",
        body(
            builder,
            builder.let("__out", insts_new(builder)),
            builder.let("__t", builder.call_method(argument(builder, "v"), "ty", builder.tuple())),
            builder.return_(
                j.match(
                    builder.call_method(argument(builder, "v"), "src", builder.tuple()),
                    "__s",
                    [
                        (
                            "local",
                            ret_out(
                                out_push(
                                    j.insn(
                                        "local",
                                        opcode=hf_rec(
                                            builder,
                                            "h_load_op",
                                            entry("xx", argument(builder, "xx")),
                                            entry("ty", builder.use("__t")),
                                        ),
                                        index=builder.field(src, "index"),
                                    )
                                )
                            ),
                        ),
                        ("cint", ret_out(out_push(j.insn("push_int", v=builder.field(src, "v"))))),
                        ("clong", ret_out(out_push(j.insn("push_long", v=builder.field(src, "v"))))),
                        ("cfloat", ret_out(out_push(j.insn("push_float", bits=builder.field(src, "bits"))))),
                        ("cdouble", ret_out(out_push(j.insn("push_double", bits=builder.field(src, "bits"))))),
                        ("cstr", ret_out(out_push(j.insn("push_str", v=builder.field(src, "v"))))),
                        ("cnull", ret_out(out_push(j.op("aconst_null")))),
                        (
                            "sfield",
                            ret_out(
                                out_push(
                                    j.field(
                                        "getstatic",
                                        builder.field(src, "owner"),
                                        builder.field(src, "name"),
                                        builder.field(src, "desc"),
                                    )
                                )
                            ),
                        ),
                        (
                            "field",
                            ret_out(
                                out_push(j.local("aload", builder.field(src, "obj"))),
                                out_push(
                                    j.field(
                                        "getfield",
                                        builder.field(src, "owner"),
                                        builder.field(src, "name"),
                                        builder.field(src, "desc"),
                                    )
                                ),
                            ),
                        ),
                        (
                            "elem",
                            ret_out(
                                out_push(j.local("aload", builder.field(src, "arr"))),
                                out_push(j.local("iload", builder.field(src, "index"))),
                                out_push(j.insn("op", opcode=hf(builder, "h_aload_op", builder.field(src, "desc")))),
                            ),
                        ),
                        # a function value loads as a method handle constant
                        (
                            "sym",
                            ret_out(
                                out_push(
                                    j.insn(
                                        "push_fn",
                                        sym=builder.field(src, "name"),
                                        desc=mdesc_of(builder, argument(builder, "xx"), builder.use("__t")),
                                    )
                                )
                            ),
                        ),
                        (
                            "smethod",
                            ret_out(
                                out_push(
                                    j.insn(
                                        "push_handle",
                                        kind=j.n(HANDLE_KINDS["invoke_static"]),
                                        owner=builder.field(src, "owner"),
                                        name=builder.field(src, "name"),
                                        desc=mdesc_of(builder, argument(builder, "xx"), builder.use("__t")),
                                        itf=builder.field(src, "itf"),
                                    )
                                )
                            ),
                        ),
                    ],
                    None,
                )
            ),
        ),
    )
    # the load/store/return opcodes of a type, by its sort (read off the type's `vtype_m` in the caller's context)
    for name, table in [("h_load_op", LOAD_OPS), ("h_store_op", STORE_OPS), ("h_return_op", RETURN_OPS)]:
        tm.function_implementation(
            builder,
            x,
            name,
            body(
                builder,
                builder.let("__srt", sort_of(builder, argument(builder, "xx"), argument(builder, "ty"))),
                builder.return_(op_by_sort(builder.use("__srt"), table)),
            ),
        )
    tm.function_implementation(
        builder,
        x,
        "h_store",
        body(
            builder,
            builder.return_(
                j.insn(
                    "local", opcode=op_by_sort(argument(builder, "sort"), STORE_OPS), index=argument(builder, "index")
                )
            ),
        ),
    )
    # the class an `L...;` descriptor names (an array descriptor is its own class name)
    tm.function_implementation(
        builder,
        x,
        "h_class_of_desc",
        body(
            builder,
            builder.let(
                "__b", builder.call(builder.lower(builder.field(builder.use("cf"), "mutf8_encode")), builder.use("arg"))
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.call_method(builder.call_method(builder.use("__b"), "get", j.n(0)), "wrap", j.int),
                        j.n(76),
                    )
                ),
                return_method(builder, builder.use("arg")),
            ),
            builder.let("__sub", builder.list_new(j.ub)),
            builder.let("__k", j.n(1)),
            L.while_(
                "__cd",
                j.lt(builder.use("__k"), j.sub(j.length(builder.use("__b")), j.n(1))),
                tm.push(
                    builder, builder.use("__sub"), builder.call_method(builder.use("__b"), "get", builder.use("__k"))
                ),
                builder.increment(builder.use("__k")),
            ),
            builder.return_(
                builder.call(builder.lower(builder.field(builder.use("cf"), "mutf8_decode")), builder.use("__sub"))
            ),
        ),
    )
    # the field name of a member key: a str key's text when it has none of `. ; [ /` and is not empty, else `k_` and
    # the identifier of the key's canonical text (a str key's canonical text is quoted, `\` and `"` escaped)
    cb = builder.use("__cb")
    cn = builder.module_builder.as_(cb, int_type(builder))
    forbidden = FIELD_NAME_FORBIDDEN[0:1]
    bad = builder.equal(cn, tm.number(builder, forbidden[0]))
    for c in FIELD_NAME_FORBIDDEN[1:]:
        bad = tm.or_bool(builder, bad, builder.equal(cn, tm.number(builder, c)))
    tm.function_implementation(
        builder,
        x,
        "h_field_name",
        body(
            builder,
            builder.let("__can", builder.call(builder.eval_builtin("constkey_canonical"), builder.use("arg"))),
            builder.let("__cs", builder.call(builder.module_builder.eval_str_utf8(), builder.use("__can"))),
            builder.let("__ok", builder.record(entry("v", j.gt(j.length(builder.use("__cs")), j.n(2))))),
            builder.if_only(
                builder.field(builder.use("__ok"), "v"),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            builder.module_builder.as_(
                                builder.call_method(builder.use("__cs"), "get", j.n(0)), int_type(builder)
                            ),
                            tm.number(builder, ord('"')),
                        )
                    ),
                    builder.module_builder.set(builder.field(builder.use("__ok"), "v"), tm.bool_false(builder)),
                ),
            ),
            builder.let("__txt", builder.list_new(builder.module_builder.types_byte())),
            builder.if_only(
                builder.field(builder.use("__ok"), "v"),
                builder.sequence(
                    builder.let("__k", j.n(1)),
                    L.while_(
                        "__fn",
                        j.lt(builder.use("__k"), j.sub(j.length(builder.use("__cs")), j.n(1))),
                        builder.let("__cb", builder.call_method(builder.use("__cs"), "get", builder.use("__k"))),
                        builder.if_only(
                            builder.equal(cn, tm.number(builder, ord("\\"))),
                            builder.sequence(
                                builder.increment(builder.use("__k")),
                                builder.module_builder.set(
                                    builder.use("__cb"),
                                    builder.call_method(builder.use("__cs"), "get", builder.use("__k")),
                                ),
                            ),
                        ),
                        builder.if_only(
                            bad,
                            builder.module_builder.set(builder.field(builder.use("__ok"), "v"), tm.bool_false(builder)),
                        ),
                        tm.push(builder, builder.use("__txt"), cb),
                        builder.increment(builder.use("__k")),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("__ok"), "v")),
                return_method(
                    builder, builder.concatenate(builder.string("k_"), tm.identifier_of(builder, builder.use("__can")))
                ),
            ),
            builder.return_(
                builder.match_of(
                    builder.call(builder.eval_builtin("str_from_utf8"), builder.use("__txt")),
                    "__s",
                    None,
                    entry("some", builder.use("__s")),
                    entry("none", L.panic(builder.string("java: a key's text is not valid UTF-8"))),
                )
            ),
        ),
    )
    tm.function_implementation(
        builder,
        x,
        "h_local_index",
        body(
            builder,
            builder.return_(
                j.match(
                    builder.use("arg"),
                    "__s",
                    [("local", builder.field(builder.use("__s"), "index"))],
                    L.panic(builder.string("java: a temp is not a local")),
                )
            ),
        ),
    )
    # a store to a place: the value's loads then the store by the place's kind
    loads = builder.foreach(builder.use("__loads"), "__l", tm.push(builder, builder.use("__out"), builder.use("__l")))
    tm.function_implementation(
        builder,
        x,
        "h_store_to",
        body(
            builder,
            builder.let("__out", insts_new(builder)),
            builder.let("__ty", builder.call_method(argument(builder, "place"), "ty", builder.tuple())),
            builder.let("__srt", sort_of(builder, argument(builder, "xx"), builder.use("__ty"))),
            builder.let(
                "__loads",
                hf_rec(builder, "h_load", entry("xx", argument(builder, "xx")), entry("v", argument(builder, "value"))),
            ),
            j.match(
                builder.call_method(argument(builder, "place"), "src", builder.tuple()),
                "__s",
                [
                    (
                        "local",
                        builder.sequence(
                            loads,
                            out_push(
                                hf_rec(
                                    builder,
                                    "h_store",
                                    entry("index", builder.field(src, "index")),
                                    entry("sort", builder.use("__srt")),
                                )
                            ),
                        ),
                    ),
                    (
                        "sfield",
                        builder.sequence(
                            loads,
                            out_push(
                                j.field(
                                    "putstatic",
                                    builder.field(src, "owner"),
                                    builder.field(src, "name"),
                                    builder.field(src, "desc"),
                                )
                            ),
                        ),
                    ),
                    (
                        "field",
                        builder.sequence(
                            out_push(j.local("aload", builder.field(src, "obj"))),
                            loads,
                            out_push(
                                j.field(
                                    "putfield",
                                    builder.field(src, "owner"),
                                    builder.field(src, "name"),
                                    builder.field(src, "desc"),
                                )
                            ),
                        ),
                    ),
                    (
                        "elem",
                        builder.sequence(
                            out_push(j.local("aload", builder.field(src, "arr"))),
                            out_push(j.local("iload", builder.field(src, "index"))),
                            loads,
                            out_push(j.insn("op", opcode=hf(builder, "h_astore_op", builder.field(src, "desc")))),
                        ),
                    ),
                ],
                L.panic(builder.string("java: this value is not a place")),
            ),
            builder.return_(builder.use("__out")),
        ),
    )
    tm.function_implementation(
        builder,
        x,
        "host_constant_string",
        body(
            builder,
            builder.let(
                "sk",
                tm.aspect_lookup(
                    builder,
                    argument(builder, "xx"),
                    code_value_value_type(builder, argument(builder, "cv")),
                    builder.module_builder.eval_aspect_string_const(),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("sk"), "is_some")),
                builder.module_builder.panic(builder.string("java: expected a constant string")),
            ),
            builder.return_(
                tm.interface_call(
                    builder,
                    builder.module_builder.eval_aspect_string_const(),
                    "get",
                    builder.field(builder.use("sk"), "value"),
                    code_value_value(builder, argument(builder, "cv")),
                )
            ),
        ),
    )
    _pool_bound(builder, L, j, x)
    _class_bytes(builder, L, j, x)


def _pool_bound(builder, L, j, x):
    """`h_pool_bound(vmethod)`: an upper bound of the constant pool slots the method's instructions intern: 6 per
    instruction naming a member, class, string, function or handle, 2 per long or double constant, 1 per int constant
    outside the `sipush` range, 2 for the method's name and descriptor."""
    six = ["field", "invoke", "call_fn", "push_fn", "push_handle", "type_op", "push_str"]
    ix = builder.use("__x")
    tm.function_implementation(
        builder,
        x,
        "h_pool_bound",
        body(
            builder,
            builder.let("__n", builder.record(entry("v", j.n(2)))),
            builder.foreach(
                builder.field(builder.use("arg"), "insns"),
                "__in",
                j.match(
                    builder.use("__in"),
                    "__x",
                    [
                        (
                            k,
                            builder.module_builder.set(
                                builder.field(builder.use("__n"), "v"),
                                j.add(builder.field(builder.use("__n"), "v"), j.n(6)),
                            ),
                        )
                        for k in six
                    ]
                    + [
                        (
                            "indy",
                            builder.module_builder.set(
                                builder.field(builder.use("__n"), "v"),
                                j.add(
                                    builder.field(builder.use("__n"), "v"),
                                    j.add(j.n(6), j.mul(j.n(6), j.length(builder.field(ix, "args")))),
                                ),
                            ),
                        ),
                        (
                            "push_long",
                            builder.module_builder.set(
                                builder.field(builder.use("__n"), "v"),
                                j.add(builder.field(builder.use("__n"), "v"), j.n(2)),
                            ),
                        ),
                        (
                            "push_double",
                            builder.module_builder.set(
                                builder.field(builder.use("__n"), "v"),
                                j.add(builder.field(builder.use("__n"), "v"), j.n(2)),
                            ),
                        ),
                        (
                            "push_int",
                            builder.if_only(
                                builder.if_else(
                                    j.lt(builder.field(ix, "v"), j.n(-32768)),
                                    L.true(),
                                    j.gt(builder.field(ix, "v"), j.n(32767)),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("__n"), "v"),
                                    j.add(builder.field(builder.use("__n"), "v"), j.n(1)),
                                ),
                            ),
                        ),
                    ],
                    builder.sequence(),
                ),
            ),
            builder.return_(builder.field(builder.use("__n"), "v")),
        ),
    )


def _class_bytes(builder, L, j, x):
    """`h_class_bytes({spec, holders, supers, loc})`: the class assembled by jvm_asm with the hierarchy `supers`:
    each method's instructions replayed into a method builder, labels mapped as they are met, function symbols
    relocated into their holder classes (`holders`: symbol to class); a class file limit exceeded is a compile error
    at `loc`."""
    asm_ = lambda *fs: builder.lower(builder.field(builder.use("asm"), *fs))  # noqa: E731
    mi = builder.use("__mi")
    insn = builder.use("__in")
    bytes_t = j.bytes

    def ix(*fs):
        return builder.field(builder.use("__x"), *fs)

    def lbl(label):
        """The asm label of the symbolic label `label` (allocated when first met)."""
        return L.block(
            "__lb",
            L.while_(
                "__lbg",
                j.le(j.length(builder.use("__labels")), label),
                tm.push(builder, builder.use("__labels"), j.n(-1)),
            ),
            builder.if_only(
                j.lt(j.get(builder.use("__labels"), label), j.n(0)),
                j.set_at(builder.use("__labels"), label, builder.call_method(mi, "label", builder.tuple())),
            ),
            j.get(builder.use("__labels"), label),
        )

    def handle(kind, owner, name, desc, itf):
        return builder.call(
            asm_("c_handle"),
            builder.module_builder.as_(
                builder.record(
                    entry("kind", kind),
                    entry("owner", owner),
                    entry("name", name),
                    entry("desc", desc),
                    entry("itf", itf),
                ),
                asm_("handle_args_type"),
            ),
        )

    def const_of(c):
        """The asm constant of the `vconst` `c`."""
        cc = builder.use("__cc")
        return j.match(
            c,
            "__cc",
            [
                ("cls", builder.call(asm_("c_class"), builder.field(cc, "name"))),
                ("str", builder.call(asm_("c_string"), builder.field(cc, "v"))),
                (
                    "handle",
                    handle(
                        builder.field(cc, "kind"),
                        builder.field(cc, "owner"),
                        builder.field(cc, "name"),
                        builder.field(cc, "desc"),
                        builder.field(cc, "itf"),
                    ),
                ),
            ],
            None,
        )

    holder = builder.call_method(builder.field(builder.use("arg"), "holders"), "get", ix("sym"))
    tm.function_implementation(
        builder,
        x,
        "h_class_bytes",
        body(
            builder,
            builder.let("__spec", builder.field(builder.use("arg"), "spec")),
            builder.let(
                "__c",
                builder.call(
                    asm_("class_new"),
                    builder.record(
                        entry("name", builder.field(builder.use("__spec"), "name")),
                        entry("super_name", builder.field(builder.use("__spec"), "super_name")),
                        entry("interfaces", builder.field(builder.use("__spec"), "interfaces")),
                        entry("flags", builder.field(builder.use("__spec"), "flags")),
                        entry("major", j.n(MAJOR)),
                        entry("supers", builder.field(builder.use("arg"), "supers")),
                    ),
                ),
            ),
            builder.foreach(
                builder.field(builder.use("__spec"), "permitted"),
                "__pm",
                builder.call_method(builder.use("__c"), "permitted", builder.use("__pm")),
            ),
            builder.foreach(
                builder.field(builder.use("__spec"), "fields"),
                "__f",
                builder.call_method(
                    builder.use("__c"),
                    "field",
                    builder.record(
                        entry("name", builder.field(builder.use("__f"), "name")),
                        entry("desc", builder.field(builder.use("__f"), "desc")),
                        entry("flags", builder.field(builder.use("__f"), "flags")),
                    ),
                ),
            ),
            builder.foreach(
                builder.field(builder.use("__spec"), "methods"),
                "__m",
                builder.sequence(
                    builder.let(
                        "__mi",
                        builder.call_method(
                            builder.use("__c"),
                            "method",
                            builder.record(
                                entry("name", builder.field(builder.use("__m"), "name")),
                                entry("desc", builder.field(builder.use("__m"), "desc")),
                                entry("flags", builder.field(builder.use("__m"), "flags")),
                            ),
                        ),
                    ),
                    builder.foreach(
                        builder.field(builder.use("__m"), "throws"),
                        "__th",
                        builder.call_method(mi, "throws", builder.use("__th")),
                    ),
                    builder.let("__labels", builder.list_new(j.int)),
                    builder.foreach(
                        builder.field(builder.use("__m"), "insns"),
                        "__in",
                        j.match(
                            insn,
                            "__x",
                            [
                                ("op", builder.call_method(mi, "op", ix("opcode"))),
                                ("local", builder.call_method(mi, "local", builder.tuple(ix("opcode"), ix("index")))),
                                ("iinc", builder.call_method(mi, "iinc", builder.tuple(ix("index"), ix("delta")))),
                                ("push_int", builder.call_method(mi, "push_int", ix("v"))),
                                ("push_long", builder.call_method(mi, "push_long", ix("v"))),
                                ("push_float", builder.call_method(mi, "push_float", ix("bits"))),
                                ("push_double", builder.call_method(mi, "push_double", ix("bits"))),
                                ("push_str", builder.call_method(mi, "push_string", ix("v"))),
                                (
                                    "field",
                                    builder.call_method(
                                        mi, "field", builder.tuple(ix("opcode"), ix("owner"), ix("name"), ix("desc"))
                                    ),
                                ),
                                (
                                    "invoke",
                                    builder.call_method(
                                        mi,
                                        "invoke",
                                        builder.tuple(ix("opcode"), ix("owner"), ix("name"), ix("desc"), ix("itf")),
                                    ),
                                ),
                                (
                                    "call_fn",
                                    builder.call_method(
                                        mi,
                                        "invoke",
                                        builder.tuple(
                                            j.n(OP["invokestatic"]), holder, ix("sym"), ix("desc"), L.false()
                                        ),
                                    ),
                                ),
                                (
                                    "push_fn",
                                    builder.call_method(
                                        mi,
                                        "ldc",
                                        handle(
                                            j.n(HANDLE_KINDS["invoke_static"]), holder, ix("sym"), ix("desc"), L.false()
                                        ),
                                    ),
                                ),
                                (
                                    "push_handle",
                                    builder.call_method(
                                        mi, "ldc", handle(ix("kind"), ix("owner"), ix("name"), ix("desc"), ix("itf"))
                                    ),
                                ),
                                (
                                    "indy",
                                    builder.sequence(
                                        builder.let("__ia", builder.list_new(asm_("const_type"))),
                                        builder.foreach(
                                            ix("args"),
                                            "__ic",
                                            tm.push(builder, builder.use("__ia"), const_of(builder.use("__ic"))),
                                        ),
                                        builder.call_method(
                                            mi,
                                            "indy",
                                            builder.module_builder.as_(
                                                builder.record(
                                                    entry("name", ix("name")),
                                                    entry("desc", ix("desc")),
                                                    entry("handle", const_of(ix("handle"))),
                                                    entry("args", builder.use("__ia")),
                                                ),
                                                asm_("indy_args_type"),
                                            ),
                                        ),
                                    ),
                                ),
                                (
                                    "type_op",
                                    builder.call_method(mi, "type_op", builder.tuple(ix("opcode"), ix("name"))),
                                ),
                                ("newarray", builder.call_method(mi, "newarray", ix("atype"))),
                                (
                                    "jump",
                                    builder.call_method(mi, "jump", builder.tuple(ix("opcode"), lbl(ix("label")))),
                                ),
                                ("mark", builder.call_method(mi, "mark", lbl(ix("label")))),
                                (
                                    "guard",
                                    L.panic(
                                        builder.string("java: a guard was not resolved at the end of its function")
                                    ),
                                ),
                                (
                                    "try_catch",
                                    builder.call_method(
                                        mi,
                                        "try_catch",
                                        builder.record(
                                            entry("start", lbl(ix("start"))),
                                            entry("end", lbl(ix("end"))),
                                            entry("handler", lbl(ix("handler"))),
                                            entry("catch", ix("catch")),
                                        ),
                                    ),
                                ),
                                ("line", builder.call_method(mi, "line", ix("n"))),
                            ],
                            None,
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.module_builder.try_catch_finally(
                    builder.eresult_ok(bytes_t, builder.call_method(builder.use("__c"), "bytes", builder.tuple())),
                    (
                        "__err",
                        asm_("error_type"),
                        builder.eresult_error(
                            bytes_t,
                            builder.field(builder.use("arg"), "loc"),
                            builder.concatenate(
                                builder.string("java: "), builder.field(builder.use("__error"), "message")
                            ),
                        ),
                    ),
                    None,
                )
            ),
        ),
    )


def default_init(builder, j, super_name):
    """The instructions of a class's `<init>()V` calling its superclass's."""
    return builder.list_new(
        builder.lower(builder.use("vinsn_t")),
        j.local("aload", j.n(0)),
        j.invoke("invokespecial", super_name, builder.string("<init>"), builder.string("()V")),
        j.op("return"),
    )


def ctor_insns(builder, j, xx_, sym, super_name, names, tys):
    """The instructions of a class's canonical constructor `<init>(tys...)V`: the superclass's `<init>()V`, then each
    parameter (the locals from 1, by width) stored into the field of its name."""
    return builder.module_builder.labeled(
        "__ci",
        builder.sequence(
            builder.let(
                "__cis",
                builder.list_new(
                    builder.lower(builder.use("vinsn_t")),
                    j.local("aload", j.n(0)),
                    j.invoke("invokespecial", super_name, builder.string("<init>"), builder.string("()V")),
                ),
            ),
            builder.let("__cslot", builder.record(entry("v", j.n(1)))),
            tm.zip_lists(
                builder,
                names,
                tys,
                "__cn",
                "__ct",
                eval_type(builder),
                builder.sequence(
                    tm.push(builder, builder.use("__cis"), j.local("aload", j.n(0))),
                    tm.push(
                        builder,
                        builder.use("__cis"),
                        j.insn(
                            "local",
                            opcode=hf_rec(builder, "h_load_op", entry("xx", xx_), entry("ty", builder.use("__ct"))),
                            index=builder.field(builder.use("__cslot"), "v"),
                        ),
                    ),
                    tm.push(
                        builder,
                        builder.use("__cis"),
                        j.field("putfield", sym, builder.use("__cn"), desc_of(builder, xx_, builder.use("__ct"))),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("__cslot"), "v"),
                        j.add(builder.field(builder.use("__cslot"), "v"), width_of(builder, xx_, builder.use("__ct"))),
                    ),
                ),
            ),
            tm.push(builder, builder.use("__cis"), j.op("return")),
            builder.module_builder.return_to("__ci", builder.use("__cis")),
        ),
    )


def ctor_desc(builder, descs):
    """`(descs...)V`."""
    return builder.module_builder.labeled(
        "__cd",
        builder.sequence(
            builder.let(
                "__cds",
                builder.record(entry("v", builder.module_builder.as_(builder.string("("), string_type(builder)))),
            ),
            builder.foreach(
                descs,
                "__d",
                builder.module_builder.set(
                    builder.field(builder.use("__cds"), "v"),
                    builder.concatenate(builder.field(builder.use("__cds"), "v"), builder.use("__d")),
                ),
            ),
            builder.module_builder.return_to(
                "__cd", builder.concatenate(builder.field(builder.use("__cds"), "v"), builder.string(")V"))
            ),
        ),
    )


def vconst(j, tag, **fields):
    """A `vconst` value (in a body): a pool constant of an `indy` site."""
    return j.L.union_value("vconst", tag, j.L.make("vc_" + tag, *[entry(k, v) for k, v in fields.items()]))


def is_throwable(builder, xx_, typ):
    """Whether `typ` may be an exception type: a class type (`host_class`: the verifier checks it is a Throwable) or
    a declared exception (a record class extending `java/lang/Exception`)."""
    return tm.or_bool(
        builder,
        has_aspect(builder, xx_, typ, "vobj_m"),
        tm.and_bool(
            builder,
            has_aspect(builder, xx_, typ, "vrec_m"),
            builder.equal(aspect_call(builder, xx_, typ, "vrec_m", "super_name"), builder.string(EXCEPTION)),
        ),
    )


def unit_of(builder, j, sym, kind, spec, needs, loc_):
    """A `vunit` named `sym` (a class name, a function's symbol, or a jar's symbol) whose spec is `spec`: a `vclass`
    value for the kind `cls`, a `vmethod` value (the function's static method) for the kind `fn`, a `vt_jar` object as
    an `eval.value` for the kind `jar`; `needs` its vneeds, its assembly errors reported at `loc_`."""
    field = {"cls": "cls", "fn": "method", "jar": "jar"}[kind]
    return construct(
        builder,
        "vunit",
        entry("sym", sym),
        entry("spec", j.L.union_value("vunitspec", kind, j.L.make("vus_" + kind, entry(field, spec)))),
        entry("needs", tm.object_value(builder, "vneeds", needs)),
        entry("loc", loc_),
    )


def use_unit_opt(builder, mod, unit_opt):
    """The statement recording the unit `unit_opt` (an option: a host type declared by hand has none, one imported
    from a jar carries the jar's) on the builder `mod`."""
    return builder.match_of(
        unit_opt,
        "__uo",
        None,
        entry(
            "some", builder.sequence(builder.let("__uou", builder.call_method(mod, "use_unit", builder.use("__uo"))))
        ),
        entry("none", builder.sequence()),
    )


def staged_const(builder, staged, fail=None):
    """The value of `staged` evaluated as a constant in the body's context; its errors leave by `fail` (the error
    result by default)."""
    return tm.unwrap_or(
        builder,
        tm.const_eval_in(builder, xx(builder), loc(builder), builder.stage(staged)),
        fail or tm.fail_return(builder),
    )


def ret_type(builder, type_obj):
    """The statement returning the type object `type_obj` as the body's constant result."""
    return return_method(
        builder,
        tm.ok_code_value(
            builder, staged_const(builder, builder.lower(builder.module_builder.as_(type_obj, eval_type(builder))))
        ),
    )


def ret_wrapper(builder, callable_):
    """The statement returning the lowering wrapper of the callable type object `callable_` as the body's constant
    result."""
    return return_method(
        builder, tm.ok_code_value(builder, staged_const(builder, builder.lower(tm.lower_wrapper(builder, callable_))))
    )


def fn_type_of(builder, xx_, params, ret, throws):
    """A function type value (in a body: its descriptor is computed from the types' in the context `xx_`)."""
    return builder.module_builder.as_(
        construct(
            builder,
            "vt_fn",
            entry("parameters", params),
            entry("ret", ret),
            entry("throws", throws),
            entry(
                "mdesc", hf_rec(builder, "h_fn_desc", entry("xx", xx_), entry("parameters", params), entry("ret", ret))
            ),
        ),
        eval_type(builder),
    )


def empty_needs(builder):
    return needs_of(builder, builder.list_new(lowered_object_type(builder, "vdepuse")))


def needs_of(builder, uses):
    """A `vneeds` with no units and the dependency uses `uses` (an implementation class: its methods)."""
    return construct(
        builder,
        "vneeds",
        entry("id", tm.fresh_unique(builder)),
        entry("funcs", builder.list_new(lowered_object_type(builder, "vunit"))),
        entry("tunits", builder.list_new(lowered_object_type(builder, "vunit"))),
        entry("uses", uses),
    )


def _needs_gather(builder, L, j, x):
    """`gather{seen, ns, units}` on `vneeds`: these needs and, transitively, every needs reachable through the units'
    needs and the used cells' units, once each (`seen` by id); the units met in `units`, each once (by symbol): the
    builder's own function units, the type classes it uses (with their needs: an implementation's methods), and the
    units of the dependencies it uses. Fails with every dependency used but never implemented, or with the errors of
    a body that failed to compile (kept on its cell)."""

    def push_errs(errs):
        return builder.foreach(errs, "__error", builder.push(builder.use("__gc"), builder.use("__error")))

    def gather_into(needs):
        return builder.match_eresult(
            builder.call_method(needs, "gather", builder.use("arg")),
            "__g",
            builder.sequence(),
            push_errs(builder.use("__g")),
        )

    def take_unit(u):
        """The unit `u` into `units` unless one of its symbol is there."""
        return builder.sequence(
            builder.let("__duplicate", builder.record(entry("v", tm.bool_false(builder)))),
            builder.foreach(
                argument(builder, "units"),
                "__u1",
                builder.if_only(
                    builder.equal(
                        builder.call_method(builder.use("__u1"), "sym", builder.tuple()),
                        builder.call_method(u, "sym", builder.tuple()),
                    ),
                    builder.module_builder.set(builder.field(builder.use("__duplicate"), "v"), builder.boolean(True)),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("__duplicate"), "v")),
                tm.push(builder, argument(builder, "units"), u),
            ),
        )

    method(
        builder,
        x,
        "vneeds",
        "gather",
        builder.record(
            entry("seen", builder.list_type(tm.unique_type(builder))),
            entry("ns", builder.list_type(object_type(builder, "vneeds"))),
            entry("units", builder.list_type(object_type(builder, "vunit"))),
        ),
        tm.empty_eresult_type(builder),
        body(
            builder,
            builder.let("hit", builder.record(entry("v", tm.bool_false(builder)))),
            builder.foreach(
                argument(builder, "seen"),
                "s0",
                builder.if_only(
                    builder.equal(builder.use("s0"), inner_field(builder, "id")),
                    builder.module_builder.set(builder.field(builder.use("hit"), "v"), builder.boolean(True)),
                ),
            ),
            builder.if_only(
                builder.field(builder.use("hit"), "v"),
                return_method(builder, builder.eresult_ok(builder.tuple(), builder.tuple())),
            ),
            tm.push(builder, argument(builder, "seen"), inner_field(builder, "id")),
            tm.push(builder, argument(builder, "ns"), outer(builder)),
            tm.gather_let(builder, "__gc"),
            builder.foreach(
                inner_field(builder, "funcs"),
                "u0",
                builder.sequence(
                    builder.let(
                        "un",
                        tm.value_object(
                            builder, "vneeds", builder.call_method(builder.use("u0"), "needs", builder.tuple())
                        ),
                    ),
                    builder.if_only(
                        builder.equal(
                            builder.call_method(builder.use("un"), "id", builder.tuple()), inner_field(builder, "id")
                        ),
                        take_unit(builder.use("u0")),
                    ),
                    gather_into(builder.use("un")),
                ),
            ),
            builder.foreach(
                inner_field(builder, "tunits"),
                "t0",
                builder.sequence(
                    take_unit(builder.use("t0")),
                    gather_into(
                        tm.value_object(
                            builder, "vneeds", builder.call_method(builder.use("t0"), "needs", builder.tuple())
                        )
                    ),
                ),
            ),
            builder.foreach(
                inner_field(builder, "uses"),
                "c0",
                builder.sequence(
                    builder.let("cell", builder.call_method(builder.use("c0"), "cell", builder.tuple())),
                    builder.match_of(
                        builder.call_method(builder.use("cell"), "unit", builder.tuple()),
                        "uv",
                        None,
                        entry(
                            "none",
                            builder.if_else(
                                builder.equal(
                                    builder.field(
                                        builder.call_method(builder.use("cell"), "errs", builder.tuple()), "len"
                                    ),
                                    builder.int_of(0),
                                ),
                                tm._error_out(
                                    builder,
                                    builder.call_method(builder.use("c0"), "loc", builder.tuple()),
                                    builder.concatenate(
                                        builder.string("java: function dependency "),
                                        builder.call_method(builder.use("cell"), "name", builder.tuple()),
                                        builder.string(" is used but never implemented"),
                                    ),
                                    push_errs,
                                ),
                                push_errs(builder.call_method(builder.use("cell"), "errs", builder.tuple())),
                            ),
                        ),
                        entry(
                            "some",
                            gather_into(
                                tm.value_object(
                                    builder,
                                    "vneeds",
                                    builder.call_method(
                                        tm.value_object(builder, "vunit", builder.use("uv")), "needs", builder.tuple()
                                    ),
                                )
                            ),
                        ),
                    ),
                ),
            ),
            tm.fail_gathered(
                builder,
                "__gc",
                tm.Fail(None, lambda errs: return_method(builder, builder.eresult_errors(builder.tuple(), errs)), True),
            ),
            builder.return_(builder.eresult_ok(builder.tuple(), builder.tuple())),
        ),
    )


__all__ = [
    "J",
    "TARGET",
    "MAJOR",
    "SORT_INT",
    "SORT_LONG",
    "SORT_FLOAT",
    "SORT_DOUBLE",
    "SORT_REF",
    "SORT_VOID",
    "OBJECT",
    "METHOD_HANDLE",
    "HANDLE_DESC",
    "ERROR",
    "POOL_PACK",
    "DEP",
    "records",
    "objects",
    "host_functions",
    "mod_new_stmts",
    "insts_new",
    "vval",
    "vv",
    "cv_of_val",
    "vv_src",
    "append_code",
    "hf",
    "hf_rec",
    "code_of",
    "load",
    "xmod",
    "xmod_ret",
    "xmod_must",
    "sort_of",
    "desc_of",
    "mdesc_of",
    "class_of",
    "width_of",
    "fresh_local",
    "store_into",
    "is_java",
    "to",
    "result_local",
    "value_ty",
    "ensure_local",
    "exc_classes",
    "vmethod_rec",
    "vclass_rec",
    "default_init",
    "unit_of",
    "use_unit_opt",
    "staged_const",
    "ret_type",
    "ret_wrapper",
    "fn_type_of",
    "empty_needs",
    "needs_of",
    "asm_mod",
    "jar_mod",
]
