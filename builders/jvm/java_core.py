"""java.atz, part one: the representation the java target compiles to, shared by its types (java_types.py), its
declarations (java_decls.py), its hooks (java_hooks.py) and its module (java.py). See java.py.

Code is a list of symbolic JVM instructions (`vinsn`: opcodes with their operands, labels as ints, members by
name and descriptor, function symbols by name), replayed into a jvm-asm.atz method builder when the application
assembles its classes (`h_class_bytes`). Every value lives in a local: an operation loads its operands, runs, and
stores its result into a fresh local, so the operand stack is empty between statements and control flow never
crosses a non-empty stack; a `vval` names a value's type and where it is (`vsrc`: a local, a constant, a static
field, an instance field of an object in a local, an element of an array in a local, a function symbol or a JDK
static method: a `MethodHandle` constant when loaded). A function compiles in a `vmod`, a builder of its own
(locals, labels, the landings' locals and classes, the units and dependency cells it uses); a compiled function is
a `vunit` whose spec is a method (`fn`), a declared type's class a `vunit` whose spec is a class (`cls`); every
unit carries the builder's items as its needs (`vneeds`, gathered transitively when the application assembles) and
the location its assembly errors are reported at."""

from .. import target_mb as tm
from ..eco_mb import p
from ..target_mb import (
    a,
    acc,
    accessor,
    body,
    code_t,
    cve_has,
    cve_t,
    cve_type,
    cve_value,
    def_obj,
    has,
    in_,
    int_t,
    loc,
    loc_t,
    lt,
    method,
    mk,
    outer,
    reinterpret,
    ret_m,
    str_,
    t,
    ty,
    xx,
    xx_t,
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

    def __init__(self, e, L):
        super().__init__(e, L)
        # map values are boxed
        self.int_box = e.mb.types_int_box()

    def ty(self, name):
        e = self.e
        if name == "opt_str":
            return self.L.opt_t(self.str)
        if name == "jump_key":
            return e.types_jump_key()
        if name == "vconst":
            return self.L.UT("vconst")
        if name == "list_vconst":
            return e.list_type(self.L.UT("vconst"))
        return super().ty(name)

    def insn(self, tag, **fields):
        """A symbolic instruction value (in a body)."""
        L = self.L
        return L.uv("vinsn", tag, L.mk("vi_" + tag, *[p(k, v) for k, v in fields.items()]))

    def src(self, tag, **fields):
        L = self.L
        return L.uv("vsrc", tag, L.mk("vs_" + tag, *[p(k, v) for k, v in fields.items()]))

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
        return self.e.s(text)


def insts_new(e):
    return e.list_new(e.lower(e.v("vinsn_t")))


def vval(e, ty_, src, temp=False, place=False):
    """A java value: its type and where it is (`src`). `temp`: a fresh local of its own (a binding reuses it);
    `place`: it can be assigned to (a local binding, a field, an array element)."""
    return tm.temp_place_value(e, "vval", ty_, "src", src, temp, place)


def vv(e, cve_tp):
    return reinterpret(e, cve_value(e, cve_tp), "vval")


def cv_of_val(e, code, ty_, src, temp=False, place=False):
    """A code value of the java value of type `ty_` at `src`."""
    return tm.cv_of(e, code, vval(e, ty_, src, temp, place))


def vv_src(e, cve_tp):
    return e.call_m(vv(e, cve_tp), "src", e.tup())


def append_code(e, out, code_tp):
    return hf_rec(e, "h_append", p("out", out), p("code", code_tp))


def hf(e, name, arg):
    return tm.hf(e, name, arg)


def hf_rec(e, name, *fields):
    return tm.hf_rec(e, name, *fields)


def code_of(e, insts):
    return hf(e, "h_code", insts)


def load(e, out, cv):
    """Appends the loads of the value `cv` to `out` (its code is appended by the caller)."""
    return e.foreach(hf_rec(e, "h_load", p("xx", xx(e)), p("v", vv(e, cv))), "__li", tm.push(e, out, e.v("__li")))


def xmod(e):
    return xmod_ret(e, e.mb.types_cve())


def xmod_ret(e, ret_inner):
    return e.call_m(
        tm.unwrap_m(
            e,
            e.call(e.mb.reinterpret(), e.tup(loc(e), e.fld(xx(e), "target"), lt(e, "vtarget"))),
            ret_inner,
        ),
        "mod",
        e.tup(),
    )


def xmod_must(e, xx_):
    return e.call_m(
        e.call(e.mb.must_reinterpret(), e.tup(e.fld(xx_, "target"), lt(e, "vtarget"))),
        "mod",
        e.tup(),
    )


def sort_of(e, xx_, typ):
    return acc(e, xx_, typ, "vtype_m", "sort")


def desc_of(e, xx_, typ):
    return acc(e, xx_, typ, "vtype_m", "desc")


def mdesc_of(e, xx_, typ):
    """The method descriptor of the function type `typ` (its values are method handles: `desc_of` is the handle's)."""
    return acc(e, xx_, typ, "vfn_m", "mdesc")


def class_of(e, xx_, typ):
    """The internal class name of the reference type `typ`."""
    return hf(e, "h_class_of_desc", desc_of(e, xx_, typ))


def width_of(e, xx_, typ):
    return hf(e, "h_width", sort_of(e, xx_, typ))


def fresh_local(e, mod, typ):
    """A fresh local of the module `mod` for a value of type `typ`."""
    return e.call_m(mod, "fresh_local", width_of(e, xx(e), typ))


def store_into(e, out, index, typ):
    """Appends the store of the stack top into local `index` (a value of type `typ`)."""
    return tm.push(e, out, hf_rec(e, "h_store", p("index", index), p("sort", sort_of(e, xx(e), typ))))


def is_java(e, xx_, cv):
    return hf_rec(e, "h_is_java", p("xx", xx_), p("cv", cv))


def to(e, ty_, cv):
    """`cv` converted to the java type `ty_` (in a body returning eresult(cve))."""
    return tm.unwrap_cve_m(e, tm.cast_value(e, xx(e), loc(e), ty_, cv))


def result_local(e, out, mod, typ, loads):
    """Appends `loads` (statements appending the operation's instructions to `out`), then stores the stack top into a
    fresh local of `mod`, bound as `__rl`; yields the value in it (a temp)."""
    return e.seq(
        e.let("__rl", fresh_local(e, mod, typ)),
        *loads,
        store_into(e, out, e.v("__rl"), typ),
    )


def value_ty(e, xx_, typ):
    """The java type holding the values of `typ`: a declaration's stand-in (a dependency, a static) is the type it
    names; any other type is itself."""
    return e.if_else(
        has(e, xx_, typ, "vfdep_m"),
        acc(e, xx_, typ, "vfdep_m", "ty"),
        e.if_else(has(e, xx_, typ, "vstatic_m"), acc(e, xx_, typ, "vstatic_m", "ty"), typ),
    )


def ensure_local(e, j, out, mod, cv, typ, bind="__ol"):
    """Statements binding `bind` to a local holding the value `cv` (its own local, or a fresh one it is stored into);
    the value's code is appended by the caller."""
    return [
        e.let(bind + "v", vv(e, cv)),
        e.let(
            bind,
            j.match(
                e.call_m(e.v(bind + "v"), "src", e.tup()),
                bind + "s",
                [("local", e.fld(e.v(bind + "s"), "index"))],
                e.mb.labeled(
                    bind + "l",
                    e.seq(
                        e.let(bind + "n", fresh_local(e, mod, typ)),
                        load(e, out, cv),
                        store_into(e, out, e.v(bind + "n"), typ),
                        e.mb.return_to(bind + "l", e.v(bind + "n")),
                    ),
                ),
            ),
        ),
    ]


def exc_classes(e, xx_, throws_opt):
    """The `Exceptions` entries of a function type's `throws` (an option of a class type): its class, or none."""
    return e.match_of(
        throws_opt,
        "__ex",
        None,
        p("some", e.list_new(str_(e), class_of(e, xx_, e.v("__ex")))),
        p("none", e.list_new(str_(e))),
    )


def vmethod_rec(e, name, desc, flags, insns, throws=None):
    """A `vmethod` value (in a body)."""
    return e.mb.as_(
        e.rec(
            p("name", name),
            p("desc", desc),
            p("flags", flags),
            p("insns", insns),
            p("throws", e.list_new(str_(e)) if throws is None else throws),
        ),
        e.lower(e.v("vmethod_r_t")),
    )


def vclass_rec(e, name, super_name, interfaces, flags, fields, methods, permitted=None):
    """A `vclass` value (in a body)."""
    return e.mb.as_(
        e.rec(
            p("name", name),
            p("super_name", super_name),
            p("interfaces", interfaces),
            p("flags", flags),
            p("fields", fields),
            p("methods", methods),
            p("permitted", e.list_new(str_(e)) if permitted is None else permitted),
        ),
        e.lower(e.v("vclass_r_t")),
    )


# --- records, unions and objects ---


def records(e, L, j, x):
    """The constant, instruction and source unions, the class specification records, the unit spec union, the
    builder's bookkeeping records."""
    for kind, fields in VCONST_KINDS.items():
        L.record(x, "vc_" + kind)
        L.impl(x, "vc_" + kind, *[p(n, j.ty(t_)) for n, t_ in fields])
    L.union(x, "vconst")
    for kind in VCONST_KINDS:
        L.variant(x, "vconst", kind, "vc_" + kind)
    x.append(e.let("vconst_t", L.UT("vconst")))
    for kind, fields in VINSN_KINDS.items():
        L.record(x, "vi_" + kind)
        L.impl(x, "vi_" + kind, *[p(n, j.ty(t_)) for n, t_ in fields])
    L.union(x, "vinsn")
    for kind in VINSN_KINDS:
        L.variant(x, "vinsn", kind, "vi_" + kind)
    x.append(e.let("vinsn_t", L.UT("vinsn")))
    for kind, fields in VSRC_KINDS.items():
        L.record(x, "vs_" + kind)
        L.impl(x, "vs_" + kind, *[p(n, j.ty(t_)) for n, t_ in fields])
    L.union(x, "vsrc")
    for kind in VSRC_KINDS:
        L.variant(x, "vsrc", kind, "vs_" + kind)
    x.append(e.let("vsrc_t", L.UT("vsrc")))
    L.record(x, "vfield")
    L.impl(x, "vfield", p("name", j.str), p("desc", j.str), p("flags", j.int))
    L.record(x, "vmethod")
    L.impl(
        x,
        "vmethod",
        p("name", j.str),
        p("desc", j.str),
        p("flags", j.int),
        p("insns", e.list_type(L.UT("vinsn"))),
        p("throws", e.list_type(j.str)),
    )
    L.record(x, "vclass")
    L.impl(
        x,
        "vclass",
        p("name", j.str),
        p("super_name", j.str),
        p("interfaces", e.list_type(j.str)),
        p("flags", j.int),
        p("fields", e.list_type(L.T("vfield"))),
        p("methods", e.list_type(L.T("vmethod"))),
        p("permitted", e.list_type(j.str)),
    )
    # a unit's spec: a class, or a function's static method (packed into a holder class by the application)
    L.record(x, "vus_cls")
    L.impl(x, "vus_cls", p("cls", L.T("vclass")))
    L.record(x, "vus_fn")
    L.impl(x, "vus_fn", p("method", L.T("vmethod")))
    # a jar dependency: the `vt_jar` object (java_jar.py) as an `eval.value` (the object type is defined after
    # the records)
    L.record(x, "vus_jar")
    L.impl(x, "vus_jar", p("jar", e.mb.eval_value()))
    L.union(x, "vunitspec")
    L.variant(x, "vunitspec", "cls", "vus_cls")
    L.variant(x, "vunitspec", "fn", "vus_fn")
    L.variant(x, "vunitspec", "jar", "vus_jar")
    L.record(x, "vslot")
    L.impl(x, "vslot", p("key", e.types_jump_key()), p("index", j.int))
    L.record(x, "vlabel")
    L.impl(x, "vlabel", p("key", e.types_jump_key()), p("label", j.int))
    L.record(x, "vparam")
    L.impl(x, "vparam", p("name", j.str), p("ty", ty(e)))
    # the landings' classes: a landing catching a class, a landing passing on to its parent (or out of the function)
    L.record(x, "vland_cls")
    L.impl(x, "vland_cls", p("key", e.types_jump_key()), p("cls", j.str))
    L.record(x, "vland_parent")
    L.impl(x, "vland_parent", p("key", e.types_jump_key()), p("parent", L.opt_t(e.types_jump_key())))


def objects(e, L, j, x):
    """`vcode`, `vval`, `vbinding`, `vcell`, `vdepuse`, `vunit`, `vneeds`, `vmod`, `vtarget`, the type objects."""
    tm.def_iface(e, x, "vtype_m", p("desc", str_(e)), p("sort", int_t(e)), p("base", ty(e)))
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
        tm.def_iface(e, x, m)
    tm.def_iface(
        e,
        x,
        "vfn_m",
        p("params", e.list_type(ty(e))),
        p("ret", ty(e)),
        p("throws", e.call(e.mb.types_option(), ty(e))),
        p("mdesc", str_(e)),
    )
    tm.def_iface(e, x, "varray_m", p("elem", ty(e)))
    tm.def_iface(e, x, "varraynew_m", p("elem", ty(e)))
    tm.def_iface(e, x, "vis_m", p("ty", ty(e)))
    tm.def_iface(e, x, "vcast_m", p("ty", ty(e)))
    tm.def_iface(e, x, "vmod_m")
    tm.def_iface(e, x, "vbinding_m")
    tm.def_iface(e, x, "vthrow_m")
    tm.def_iface(e, x, "vpanic_m")
    def_obj(e, x, "vcode", "java code", e.rec(p("insns", e.list_type(e.v("vinsn_t")))))
    x.append(e.impl_interface(e.v("vcode"), e.mb.builtin("eval", "code_dyn")))
    method(e, x, "vcode", "insns", e.tup(), e.list_type(e.v("vinsn_t")), in_(e, "insns"))
    def_obj(
        e,
        x,
        "vval",
        "java value",
        e.rec(p("ty", ty(e)), p("src", e.v("vsrc_t")), p("temp", j.bool), p("place", j.bool)),
    )
    x.append(
        e.impl_interface(
            e.v("vval"),
            e.fld(e.v("values"), "retag"),
            p("retag", vval(e, e.v("arg"), in_(e, "src"), in_(e, "temp"), in_(e, "place"))),
        )
    )
    accessor(e, x, "vval", "ty", ty(e))
    accessor(e, x, "vval", "src", e.v("vsrc_t"))
    accessor(e, x, "vval", "temp", j.bool)
    accessor(e, x, "vval", "place", j.bool)
    x.append(
        e.impl_interface(
            e.v("vval"),
            e.mb.eval_value(),
            p("type", in_(e, "ty")),
            p("artifact_exporter", tm.artifact_exporter_impl(e, "vval")),
        )
    )
    # a binding: a local of the type
    def_obj(e, x, "vbinding", "java binding", e.rec(p("index", j.int), p("ty", ty(e))))
    accessor(e, x, "vbinding", "index", j.int)
    accessor(e, x, "vbinding", "ty", ty(e))
    x.append(e.impl_interface(e.v("vbinding"), e.mb.eval_binding_slot()))
    x.append(
        e.impl_interface(
            e.v("vbinding"),
            e.fld(e.v("values"), "retag_slot"),
            p("retag_slot", mk(e, "vbinding", p("index", in_(e, "index")), p("ty", e.v("arg")))),
        )
    )
    x.append(
        e.impl_interface(
            e.v("vbinding"),
            e.mb.eval_binding(),
            p(
                "use",
                tm.ok_cve(
                    e,
                    tm.cv_of(
                        e,
                        a(e, "code"),
                        vval(e, in_(e, "ty"), j.src("local", index=in_(e, "index")), place=True),
                    ),
                ),
            ),
            p("drop", tm.binding_drop_body(e)),
            p("fork", outer(e)),
            p("merge", e.eresult_ok(e.mb.eval_binding(), outer(e))),
        )
    )
    tm.def_empty_binding(e, x, "vebinding", "java empty value binding")
    tm.dep_cell(e, x, "vcell", "java dependency cell")
    tm.def_record(e, x, "vdepuse", "java dependency use", [("cell", t(e, "vcell")), ("loc", loc_t(e))])
    tm.def_iface(
        e,
        x,
        "vfdep_m",
        p("id", tm.unique_t(e)),
        p("name", str_(e)),
        p("params", e.list_type(str_(e))),
        p("ty", ty(e)),
        p("cell", t(e, "vcell")),
    )
    tm.def_iface(
        e,
        x,
        "vstatic_m",
        p("owner", str_(e)),
        p("name", str_(e)),
        p("ty", ty(e)),
        p("is_field", j.bool),
        p("is_iface", j.bool),
    )
    # a unit: its symbol (a class name, or a function's symbol), its spec, what it needs (a `vneeds`, as an
    # `eval.value`) and where its assembly errors are reported
    tm.def_record(
        e,
        x,
        "vunit",
        "java unit",
        [("sym", str_(e)), ("spec", L.UT("vunitspec")), ("needs", e.mb.eval_value()), ("loc", loc_t(e))],
    )
    def_obj(
        e,
        x,
        "vneeds",
        "java needs",
        e.rec(
            p("id", tm.unique_t(e)),
            p("funcs", e.list_type(t(e, "vunit"))),
            p("tunits", e.list_type(t(e, "vunit"))),
            p("uses", e.list_type(t(e, "vdepuse"))),
        ),
    )
    for fld, fty in [
        ("id", tm.unique_t(e)),
        ("funcs", e.list_type(t(e, "vunit"))),
        ("tunits", e.list_type(t(e, "vunit"))),
        ("uses", e.list_type(t(e, "vdepuse"))),
    ]:
        accessor(e, x, "vneeds", fld, fty)
    _needs_gather(e, L, j, x)
    # the function builder: counters, locals, labels, the landings' slots and classes, the exception destinations
    # transferred to, the function's exception class, the units and cells it uses
    def_obj(
        e,
        x,
        "vmod",
        "java module",
        e.rec(
            p("id", tm.unique_t(e)),
            p("n", j.int),
            p("xx", e.call(e.mb.types_option(), e.types_expr_context())),
            p("locals", j.int),
            p("funcs", e.list_type(t(e, "vunit"))),
            p("tunits", e.list_type(t(e, "vunit"))),
            p("uses", e.list_type(t(e, "vdepuse"))),
            p("labels", e.list_type(L.T("vlabel"))),
            p("exits", e.list_type(L.T("vslot"))),
            p("excs", e.list_type(L.T("vslot"))),
            p("land_cls", e.list_type(L.T("vland_cls"))),
            p("land_parent", e.list_type(L.T("vland_parent"))),
            p("dests", e.list_type(e.types_jump_key())),
            p("exc_cls", e.call(e.mb.types_option(), str_(e))),
        ),
    )
    def_obj(e, x, "vtarget", "java target", e.rec(p("mod", t(e, "vmod"))))
    accessor(e, x, "vtarget", "mod", t(e, "vmod"))
    accessor(e, x, "vmod", "id", tm.unique_t(e))
    accessor(e, x, "vmod", "funcs", e.list_type(t(e, "vunit")))
    accessor(e, x, "vmod", "uses", e.list_type(t(e, "vdepuse")))
    for vo in ["vmod"]:
        tm.marker_type(e, x, vo, vo, vo + "_m", e.aspect_dispatch(tm.lv(e, vo + "_m_id")))
        x.append(e.impl_interface(e.v(vo), t(e, vo + "_m")))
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
        def_obj(e, x, obj, desc, e.tup())
    def_obj(
        e,
        x,
        "vt_fn",
        "java function type",
        e.rec(
            p("params", e.list_type(ty(e))),
            p("ret", ty(e)),
            p("throws", e.call(e.mb.types_option(), ty(e))),
            p("mdesc", str_(e)),
        ),
    )
    # an array type and its constructor carry the element's descriptor (a type answers its descriptor without a
    # context)
    def_obj(e, x, "vt_array", "java array type", e.rec(p("elem", ty(e)), p("desc", str_(e))))
    def_obj(e, x, "vt_array_new", "java array constructor", e.rec(p("elem", ty(e)), p("desc", str_(e))))
    def_obj(e, x, "vt_is", "java instanceof", e.rec(p("ty", ty(e))))
    def_obj(e, x, "vt_cast", "java checkcast", e.rec(p("ty", ty(e))))
    keys_t = e.list_type(e.mb.types_constkey())
    unit_opt_t = e.call(e.mb.types_option(), t(e, "vunit"))
    members_t = e.list_type(e.rec(p("key", e.mb.types_constkey()), p("name", str_(e)), p("ty", ty(e))))
    variants_t = e.list_type(e.rec(p("key", e.mb.types_constkey()), p("ty", ty(e))))
    def_obj(
        e,
        x,
        "vt_rec",
        "java record type",
        e.rec(
            p("id", tm.unique_t(e)),
            p("sym", str_(e)),
            p("named", e.call(e.mb.types_option(), str_(e))),
            p("impl", j.bool),
            p("keys", keys_t),
            p("elems", e.list_type(ty(e))),
            p("names", e.list_type(str_(e))),
            p("super_name", str_(e)),
            p("ctor", str_(e)),
            p("unit", unit_opt_t),
        ),
    )
    def_obj(
        e,
        x,
        "vt_tagged",
        "java tagged union type",
        e.rec(
            p("id", tm.unique_t(e)),
            p("sym", str_(e)),
            p("named", e.call(e.mb.types_option(), str_(e))),
            p("impl", j.bool),
            p("variants", variants_t),
            p("unit", unit_opt_t),
            p("vunits", e.list_type(t(e, "vunit"))),
        ),
    )
    def_obj(
        e,
        x,
        "vt_variant",
        "java variant constructor",
        e.rec(p("ty", ty(e)), p("key", e.mb.types_constkey()), p("index", j.int), p("payload", ty(e))),
    )
    def_obj(
        e,
        x,
        "vt_obj",
        "java object type",
        e.rec(
            p("id", tm.unique_t(e)),
            p("name", str_(e)),
            p("host", j.bool),
            p("itf", j.bool),
            p("methods", members_t),
            p("fields", members_t),
            p("unit", unit_opt_t),
        ),
    )
    def_obj(e, x, "vt_hnew", "java host constructor", e.rec(p("cls", ty(e)), p("params", e.list_type(ty(e)))))
    def_obj(e, x, "vt_mref", "java method reference", e.rec(p("object", ty(e)), p("name", str_(e)), p("sig", ty(e))))
    def_obj(
        e,
        x,
        "vt_impl",
        "java implementation type",
        e.rec(
            p("id", tm.unique_t(e)),
            p("sym", str_(e)),
            p("name", str_(e)),
            p("object", ty(e)),
            p("inner", ty(e)),
            p("methods", members_t),
            p("unit", t(e, "vunit")),
        ),
    )
    def_obj(e, x, "vt_inew", "java implementation constructor", e.rec(p("ty", ty(e))))
    tm.def_iface(
        e,
        x,
        "vrec_m",
        p("keys", keys_t),
        p("elems", e.list_type(ty(e))),
        p("id", tm.unique_t(e)),
        p("sym", str_(e)),
        p("super_name", str_(e)),
    )
    tm.def_iface(e, x, "vtagged_m", p("variants", variants_t), p("id", tm.unique_t(e)), p("sym", str_(e)))
    tm.def_iface(e, x, "vvariant_m", p("ty", ty(e)), p("key", e.mb.types_constkey()))
    tm.def_iface(e, x, "vobj_m", p("id", tm.unique_t(e)), p("name", str_(e)), p("host", j.bool), p("itf", j.bool))
    tm.def_iface(e, x, "vmref_m", p("object", ty(e)), p("name", str_(e)))
    tm.def_iface(
        e, x, "vimpl_m", p("id", tm.unique_t(e)), p("object", ty(e)), p("inner", ty(e)), p("methods", members_t)
    )
    tm.def_iface(e, x, "vinew_m", p("ty", ty(e)))
    tm.def_iface(e, x, "vhnew_m", p("cls", ty(e)), p("params", e.list_type(ty(e))))


def mod_new_stmts(e, id_expr):
    """Statements binding `m` to a fresh builder of identity `id_expr` with its own context."""
    return [
        e.let(
            "m",
            mk(
                e,
                "vmod",
                p("id", id_expr),
                p("n", e.int_of(0)),
                p("xx", e.opt_none(e.types_expr_context())),
                p("locals", e.int_of(0)),
                p("funcs", e.list_new(lt(e, "vunit"))),
                p("tunits", e.list_new(lt(e, "vunit"))),
                p("uses", e.list_new(lt(e, "vdepuse"))),
                p("labels", e.list_new(e.lower(e.v("vlabel_r_t")))),
                p("exits", e.list_new(e.lower(e.v("vslot_r_t")))),
                p("excs", e.list_new(e.lower(e.v("vslot_r_t")))),
                p("land_cls", e.list_new(e.lower(e.v("vland_cls_r_t")))),
                p("land_parent", e.list_new(e.lower(e.v("vland_parent_r_t")))),
                p("dests", e.list_new(e.types_jump_key())),
                p("exc_cls", e.opt_none(str_(e))),
            ),
        ),
        e.let("tgt", mk(e, "vtarget", p("mod", e.v("m")))),
        e.let("vx", e.call(e.eval_builtin("eval_context"), e.tup())),
        e.let(
            "sc",
            e.call(
                e.eval_builtin("scope"),
                e.rec(p("vx", e.v("vx")), p("entries", e.map_new(e.mb.types_constkey(), e.mb.eval_binding()))),
            ),
        ),
        e.let(
            "ctx",
            e.call(
                e.eval_builtin("expr_context"),
                e.rec(
                    p("scope", e.v("sc")),
                    p("target", e.mb.as_(e.v("tgt"), e.mb.eval_target())),
                    p("vx", e.v("vx")),
                    p("exception_type", e.mb.opt_none_type()),
                ),
            ),
        ),
        e.call_m(e.v("m"), "set_xx", e.v("ctx")),
    ]


DEP = tm.DepCompile("vunit", "$", lambda e, f: mod_new_stmts(e, f("id")), lambda e, field: ())


# --- host functions ---


def host_functions(e, L, j, x):
    """`h_insts`, `h_code`, `h_append`, `h_is_java`, `h_width`, `h_load`, `h_store`, `h_store_to`, the array element
    opcodes, `h_class_of_desc`, `h_const_str`, `h_fn_desc`, `h_pool_bound`, `h_class_bytes`."""
    tm.fn_def(e, x, TARGET, "h_insts", code_t(e), e.list_type(e.v("vinsn_t")))
    tm.fn_def(e, x, TARGET, "h_code", e.list_type(e.v("vinsn_t")), code_t(e))
    x.append(e.let("h_append_b", e.def_func(e.v("d"), TARGET + ".h_append")))
    x.append(e.let("h_append", e.fld(e.v("h_append_b"), "func")))
    e.fn_sigs["h_append"] = [
        e.rec(p("out", e.list_type(e.v("vinsn_t"))), p("code", code_t(e))),
        e.option_type_none(),
        e.option_type_none(),
    ]
    tm.fn_def(e, x, TARGET, "h_is_java", e.rec(p("xx", xx_t(e)), p("cv", cve_t(e))), e.mb.types_bool())
    tm.fn_def(e, x, TARGET, "h_width", j.int, j.int)
    for name in ["h_load_op", "h_store_op", "h_return_op"]:
        tm.fn_def(e, x, TARGET, name, e.rec(p("xx", xx_t(e)), p("ty", ty(e))), j.int)
    tm.fn_def(e, x, TARGET, "h_load", e.rec(p("xx", xx_t(e)), p("v", t(e, "vval"))), e.list_type(e.v("vinsn_t")))
    tm.fn_def(e, x, TARGET, "h_store", e.rec(p("index", j.int), p("sort", j.int)), e.v("vinsn_t"))
    for name in ["h_aload_op", "h_astore_op"]:
        tm.fn_def(e, x, TARGET, name, j.str, j.int)
    tm.fn_def(e, x, TARGET, "h_array_new", j.str, e.v("vinsn_t"))
    tm.fn_def(e, x, TARGET, "h_class_of_desc", j.str, j.str)
    tm.fn_def(e, x, TARGET, "h_field_name", e.mb.types_constkey(), j.str)
    tm.fn_def(e, x, TARGET, "h_local_index", e.v("vsrc_t"), j.int)
    tm.fn_def(
        e,
        x,
        TARGET,
        "h_store_to",
        e.rec(p("xx", xx_t(e)), p("place", t(e, "vval")), p("value", t(e, "vval"))),
        e.list_type(e.v("vinsn_t")),
    )
    tm.fn_def(e, x, TARGET, "h_const_str", e.rec(p("xx", xx_t(e)), p("cv", cve_t(e))), j.str)
    tm.fn_def(e, x, TARGET, "h_pool_bound", L.T("vmethod"), j.int)
    tm.fn_def(
        e,
        x,
        TARGET,
        "h_class_bytes",
        e.rec(
            p("spec", L.T("vclass")),
            p("holders", e.map_type(j.str, j.str)),
            p("supers", e.map_type(j.str, j.str)),
            p("loc", loc_t(e)),
        ),
        e.call(e.mb.types_eresult(), j.bytes),
    )
    # the JVM descriptor of a function type
    tm.fn_def(
        e, x, TARGET, "h_fn_desc", e.rec(p("xx", xx_t(e)), p("params", e.list_type(ty(e))), p("ret", ty(e))), j.str
    )
    tm.fn_impl(
        e,
        x,
        "h_fn_desc",
        body(
            e,
            e.let("__ds", e.list_new(j.str)),
            e.foreach(
                a(e, "params"), "__p", tm.push(e, e.v("__ds"), acc(e, a(e, "xx"), e.v("__p"), "vtype_m", "desc"))
            ),
            e.ret(
                e.cat(e.s("("), e.join(e.v("__ds"), ""), e.s(")"), acc(e, a(e, "xx"), a(e, "ret"), "vtype_m", "desc"))
            ),
        ),
    )
    tm.fn_impl(
        e,
        x,
        "h_insts",
        body(
            e,
            e.ret(
                e.match_of(
                    e.v("arg"),
                    "c",
                    None,
                    p("none", insts_new(e)),
                    p(
                        "target",
                        e.match_er(
                            e.call_m(e.v("c"), "cast", lt(e, "vcode")),
                            "r",
                            e.call_m(e.v("r"), "insns", e.tup()),
                            e.mb.panic(e.s("java: code belongs to another target")),
                        ),
                    ),
                )
            ),
        ),
    )
    tm.fn_impl(
        e, x, "h_code", body(e, e.ret(e.mb.as_(tm.mk_arg(e, "vcode", e.rec(p("insns", e.v("arg")))), code_t(e))))
    )
    tm.fn_impl(
        e, x, "h_append", body(e, e.foreach(hf(e, "h_insts", a(e, "code")), "i", tm.push(e, a(e, "out"), e.v("i"))))
    )
    tm.fn_impl(
        e,
        x,
        "h_is_java",
        body(
            e,
            e.ret(e.if_else(cve_has(e, a(e, "cv")), has(e, xx(e), cve_type(e, a(e, "cv")), "vtype_m"), e.b(False))),
        ),
    )
    tm.fn_impl(
        e,
        x,
        "h_width",
        body(
            e,
            e.ret(
                e.if_else(
                    e.if_else(e.eq(e.v("arg"), j.n(SORT_LONG)), L.true(), e.eq(e.v("arg"), j.n(SORT_DOUBLE))),
                    j.n(2),
                    j.n(1),
                )
            ),
        ),
    )

    def op_by_sort(sort_expr, table):
        out = L.panic(e.s("java: a void value is loaded"))
        for sort, opcode in reversed(sorted(table.items())):
            out = e.if_else(e.eq(sort_expr, j.n(sort)), j.n(opcode), out)
        return out

    def by_desc(desc_expr, pick, fallback):
        out = fallback
        for d, ops in reversed(list(ARRAY_OPS.items())):
            out = e.if_else(e.eq(desc_expr, e.s(d)), pick(ops), out)
        return out

    tm.fn_impl(
        e,
        x,
        "h_aload_op",
        body(e, e.ret(by_desc(e.v("arg"), lambda ops: j.n(OP[ops[0]]), j.n(OP["aaload"])))),
    )
    tm.fn_impl(
        e,
        x,
        "h_astore_op",
        body(e, e.ret(by_desc(e.v("arg"), lambda ops: j.n(OP[ops[1]]), j.n(OP["aastore"])))),
    )
    # a new array of the element descriptor `arg` (its length on the stack): a primitive's `newarray`, else
    # `anewarray` of the element's class
    tm.fn_impl(
        e,
        x,
        "h_array_new",
        body(
            e,
            e.ret(
                by_desc(
                    e.v("arg"),
                    lambda ops: j.insn("newarray", atype=j.n(ops[2])),
                    j.type_op("anewarray", hf(e, "h_class_of_desc", e.v("arg"))),
                )
            ),
        ),
    )

    src = e.v("__s")

    def ret_out(*stmts):
        return e.seq(*stmts, e.ret(e.v("__out")))

    def out_push(insn):
        return tm.push(e, e.v("__out"), insn)

    tm.fn_impl(
        e,
        x,
        "h_load",
        body(
            e,
            e.let("__out", insts_new(e)),
            e.let("__t", e.call_m(a(e, "v"), "ty", e.tup())),
            e.ret(
                j.match(
                    e.call_m(a(e, "v"), "src", e.tup()),
                    "__s",
                    [
                        (
                            "local",
                            ret_out(
                                out_push(
                                    j.insn(
                                        "local",
                                        opcode=hf_rec(e, "h_load_op", p("xx", a(e, "xx")), p("ty", e.v("__t"))),
                                        index=e.fld(src, "index"),
                                    )
                                )
                            ),
                        ),
                        ("cint", ret_out(out_push(j.insn("push_int", v=e.fld(src, "v"))))),
                        ("clong", ret_out(out_push(j.insn("push_long", v=e.fld(src, "v"))))),
                        ("cfloat", ret_out(out_push(j.insn("push_float", bits=e.fld(src, "bits"))))),
                        ("cdouble", ret_out(out_push(j.insn("push_double", bits=e.fld(src, "bits"))))),
                        ("cstr", ret_out(out_push(j.insn("push_str", v=e.fld(src, "v"))))),
                        ("cnull", ret_out(out_push(j.op("aconst_null")))),
                        (
                            "sfield",
                            ret_out(
                                out_push(
                                    j.field("getstatic", e.fld(src, "owner"), e.fld(src, "name"), e.fld(src, "desc"))
                                )
                            ),
                        ),
                        (
                            "field",
                            ret_out(
                                out_push(j.local("aload", e.fld(src, "obj"))),
                                out_push(
                                    j.field("getfield", e.fld(src, "owner"), e.fld(src, "name"), e.fld(src, "desc"))
                                ),
                            ),
                        ),
                        (
                            "elem",
                            ret_out(
                                out_push(j.local("aload", e.fld(src, "arr"))),
                                out_push(j.local("iload", e.fld(src, "index"))),
                                out_push(j.insn("op", opcode=hf(e, "h_aload_op", e.fld(src, "desc")))),
                            ),
                        ),
                        # a function value loads as a method handle constant
                        (
                            "sym",
                            ret_out(
                                out_push(
                                    j.insn("push_fn", sym=e.fld(src, "name"), desc=mdesc_of(e, a(e, "xx"), e.v("__t")))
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
                                        owner=e.fld(src, "owner"),
                                        name=e.fld(src, "name"),
                                        desc=mdesc_of(e, a(e, "xx"), e.v("__t")),
                                        itf=e.fld(src, "itf"),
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
        tm.fn_impl(
            e,
            x,
            name,
            body(e, e.let("__srt", sort_of(e, a(e, "xx"), a(e, "ty"))), e.ret(op_by_sort(e.v("__srt"), table))),
        )
    tm.fn_impl(
        e,
        x,
        "h_store",
        body(e, e.ret(j.insn("local", opcode=op_by_sort(a(e, "sort"), STORE_OPS), index=a(e, "index")))),
    )
    # the class an `L...;` descriptor names (an array descriptor is its own class name)
    tm.fn_impl(
        e,
        x,
        "h_class_of_desc",
        body(
            e,
            e.let("__b", e.call(e.lower(e.fld(e.v("cf"), "mutf8_encode")), e.v("arg"))),
            e.if_only(
                e.not_(e.eq(e.call_m(e.call_m(e.v("__b"), "get", j.n(0)), "wrap", j.int), j.n(76))),
                ret_m(e, e.v("arg")),
            ),
            e.let("__sub", e.list_new(j.ub)),
            e.let("__k", j.n(1)),
            L.while_(
                "__cd",
                j.lt(e.v("__k"), j.sub(j.length(e.v("__b")), j.n(1))),
                tm.push(e, e.v("__sub"), e.call_m(e.v("__b"), "get", e.v("__k"))),
                e.incr(e.v("__k")),
            ),
            e.ret(e.call(e.lower(e.fld(e.v("cf"), "mutf8_decode")), e.v("__sub"))),
        ),
    )
    # the field name of a member key: a str key's text when it has none of `. ; [ /` and is not empty, else `k_` and
    # the identifier of the key's canonical text (a str key's canonical text is quoted, `\` and `"` escaped)
    cb = e.v("__cb")
    cn = e.mb.as_(cb, int_t(e))
    forbidden = FIELD_NAME_FORBIDDEN[0:1]
    bad = e.eq(cn, tm.num(e, forbidden[0]))
    for c in FIELD_NAME_FORBIDDEN[1:]:
        bad = tm.or_b(e, bad, e.eq(cn, tm.num(e, c)))
    tm.fn_impl(
        e,
        x,
        "h_field_name",
        body(
            e,
            e.let("__can", e.call(e.eval_builtin("constkey_canonical"), e.v("arg"))),
            e.let("__cs", e.call(e.mb.eval_str_utf8(), e.v("__can"))),
            e.let("__ok", e.rec(p("v", j.gt(j.length(e.v("__cs")), j.n(2))))),
            e.if_only(
                e.fld(e.v("__ok"), "v"),
                e.if_only(
                    e.not_(e.eq(e.mb.as_(e.call_m(e.v("__cs"), "get", j.n(0)), int_t(e)), tm.num(e, ord('"')))),
                    e.mb.set(e.fld(e.v("__ok"), "v"), tm.dfalse(e)),
                ),
            ),
            e.let("__txt", e.list_new(e.mb.types_byte())),
            e.if_only(
                e.fld(e.v("__ok"), "v"),
                e.seq(
                    e.let("__k", j.n(1)),
                    L.while_(
                        "__fn",
                        j.lt(e.v("__k"), j.sub(j.length(e.v("__cs")), j.n(1))),
                        e.let("__cb", e.call_m(e.v("__cs"), "get", e.v("__k"))),
                        e.if_only(
                            e.eq(cn, tm.num(e, ord("\\"))),
                            e.seq(e.incr(e.v("__k")), e.mb.set(e.v("__cb"), e.call_m(e.v("__cs"), "get", e.v("__k")))),
                        ),
                        e.if_only(bad, e.mb.set(e.fld(e.v("__ok"), "v"), tm.dfalse(e))),
                        tm.push(e, e.v("__txt"), cb),
                        e.incr(e.v("__k")),
                    ),
                ),
            ),
            e.if_only(
                e.not_(e.fld(e.v("__ok"), "v")),
                ret_m(e, e.cat(e.s("k_"), tm.ident_of(e, e.v("__can")))),
            ),
            e.ret(
                e.match_of(
                    e.call(e.eval_builtin("str_from_utf8"), e.v("__txt")),
                    "__s",
                    None,
                    p("some", e.v("__s")),
                    p("none", L.panic(e.s("java: a key's text is not valid UTF-8"))),
                )
            ),
        ),
    )
    tm.fn_impl(
        e,
        x,
        "h_local_index",
        body(
            e,
            e.ret(
                j.match(
                    e.v("arg"),
                    "__s",
                    [("local", e.fld(e.v("__s"), "index"))],
                    L.panic(e.s("java: a temp is not a local")),
                )
            ),
        ),
    )
    # a store to a place: the value's loads then the store by the place's kind
    loads = e.foreach(e.v("__loads"), "__l", tm.push(e, e.v("__out"), e.v("__l")))
    tm.fn_impl(
        e,
        x,
        "h_store_to",
        body(
            e,
            e.let("__out", insts_new(e)),
            e.let("__ty", e.call_m(a(e, "place"), "ty", e.tup())),
            e.let("__srt", sort_of(e, a(e, "xx"), e.v("__ty"))),
            e.let("__loads", hf_rec(e, "h_load", p("xx", a(e, "xx")), p("v", a(e, "value")))),
            j.match(
                e.call_m(a(e, "place"), "src", e.tup()),
                "__s",
                [
                    (
                        "local",
                        e.seq(
                            loads,
                            out_push(hf_rec(e, "h_store", p("index", e.fld(src, "index")), p("sort", e.v("__srt")))),
                        ),
                    ),
                    (
                        "sfield",
                        e.seq(
                            loads,
                            out_push(j.field("putstatic", e.fld(src, "owner"), e.fld(src, "name"), e.fld(src, "desc"))),
                        ),
                    ),
                    (
                        "field",
                        e.seq(
                            out_push(j.local("aload", e.fld(src, "obj"))),
                            loads,
                            out_push(j.field("putfield", e.fld(src, "owner"), e.fld(src, "name"), e.fld(src, "desc"))),
                        ),
                    ),
                    (
                        "elem",
                        e.seq(
                            out_push(j.local("aload", e.fld(src, "arr"))),
                            out_push(j.local("iload", e.fld(src, "index"))),
                            loads,
                            out_push(j.insn("op", opcode=hf(e, "h_astore_op", e.fld(src, "desc")))),
                        ),
                    ),
                ],
                L.panic(e.s("java: this value is not a place")),
            ),
            e.ret(e.v("__out")),
        ),
    )
    tm.fn_impl(
        e,
        x,
        "h_const_str",
        body(
            e,
            e.let("sk", tm.lookup(e, a(e, "xx"), cve_type(e, a(e, "cv")), e.mb.eval_aspect_string_const())),
            e.if_only(e.not_(e.fld(e.v("sk"), "is_some")), e.mb.panic(e.s("java: expected a constant string"))),
            e.ret(
                tm.bim(e, e.mb.eval_aspect_string_const(), "get", e.fld(e.v("sk"), "value"), cve_value(e, a(e, "cv")))
            ),
        ),
    )
    _pool_bound(e, L, j, x)
    _class_bytes(e, L, j, x)


def _pool_bound(e, L, j, x):
    """`h_pool_bound(vmethod)`: an upper bound of the constant pool slots the method's instructions intern: 6 per
    instruction naming a member, class, string, function or handle, 2 per long or double constant, 1 per int constant
    outside the `sipush` range, 2 for the method's name and descriptor."""
    six = ["field", "invoke", "call_fn", "push_fn", "push_handle", "type_op", "push_str"]
    ix = e.v("__x")
    tm.fn_impl(
        e,
        x,
        "h_pool_bound",
        body(
            e,
            e.let("__n", e.rec(p("v", j.n(2)))),
            e.foreach(
                e.fld(e.v("arg"), "insns"),
                "__in",
                j.match(
                    e.v("__in"),
                    "__x",
                    [(k, e.mb.set(e.fld(e.v("__n"), "v"), j.add(e.fld(e.v("__n"), "v"), j.n(6)))) for k in six]
                    + [
                        (
                            "indy",
                            e.mb.set(
                                e.fld(e.v("__n"), "v"),
                                j.add(
                                    e.fld(e.v("__n"), "v"), j.add(j.n(6), j.mul(j.n(6), j.length(e.fld(ix, "args"))))
                                ),
                            ),
                        ),
                        ("push_long", e.mb.set(e.fld(e.v("__n"), "v"), j.add(e.fld(e.v("__n"), "v"), j.n(2)))),
                        ("push_double", e.mb.set(e.fld(e.v("__n"), "v"), j.add(e.fld(e.v("__n"), "v"), j.n(2)))),
                        (
                            "push_int",
                            e.if_only(
                                e.if_else(
                                    j.lt(e.fld(ix, "v"), j.n(-32768)), L.true(), j.gt(e.fld(ix, "v"), j.n(32767))
                                ),
                                e.mb.set(e.fld(e.v("__n"), "v"), j.add(e.fld(e.v("__n"), "v"), j.n(1))),
                            ),
                        ),
                    ],
                    e.seq(),
                ),
            ),
            e.ret(e.fld(e.v("__n"), "v")),
        ),
    )


def _class_bytes(e, L, j, x):
    """`h_class_bytes({spec, holders, supers, loc})`: the class assembled by jvm-asm with the hierarchy `supers`:
    each method's instructions replayed into a method builder, labels mapped as they are met, function symbols
    relocated into their holder classes (`holders`: symbol to class); a class file limit exceeded is a compile error
    at `loc`."""
    asm_ = lambda *fs: e.lower(e.fld(e.v("asm"), *fs))  # noqa: E731
    mi = e.v("__mi")
    insn = e.v("__in")
    bytes_t = j.bytes

    def ix(*fs):
        return e.fld(e.v("__x"), *fs)

    def lbl(label):
        """The asm label of the symbolic label `label` (allocated when first met)."""
        return L.block(
            "__lb",
            L.while_("__lbg", j.le(j.length(e.v("__labels")), label), tm.push(e, e.v("__labels"), j.n(-1))),
            e.if_only(
                j.lt(j.get(e.v("__labels"), label), j.n(0)),
                j.set_at(e.v("__labels"), label, e.call_m(mi, "label", e.tup())),
            ),
            j.get(e.v("__labels"), label),
        )

    def handle(kind, owner, name, desc, itf):
        return e.call(
            asm_("c_handle"),
            e.mb.as_(
                e.rec(p("kind", kind), p("owner", owner), p("name", name), p("desc", desc), p("itf", itf)),
                asm_("handle_args_type"),
            ),
        )

    def const_of(c):
        """The asm constant of the `vconst` `c`."""
        cc = e.v("__cc")
        return j.match(
            c,
            "__cc",
            [
                ("cls", e.call(asm_("c_class"), e.fld(cc, "name"))),
                ("str", e.call(asm_("c_string"), e.fld(cc, "v"))),
                (
                    "handle",
                    handle(
                        e.fld(cc, "kind"), e.fld(cc, "owner"), e.fld(cc, "name"), e.fld(cc, "desc"), e.fld(cc, "itf")
                    ),
                ),
            ],
            None,
        )

    holder = e.call_m(e.fld(e.v("arg"), "holders"), "get", ix("sym"))
    tm.fn_impl(
        e,
        x,
        "h_class_bytes",
        body(
            e,
            e.let("__spec", e.fld(e.v("arg"), "spec")),
            e.let(
                "__c",
                e.call(
                    asm_("class_new"),
                    e.rec(
                        p("name", e.fld(e.v("__spec"), "name")),
                        p("super_name", e.fld(e.v("__spec"), "super_name")),
                        p("interfaces", e.fld(e.v("__spec"), "interfaces")),
                        p("flags", e.fld(e.v("__spec"), "flags")),
                        p("major", j.n(MAJOR)),
                        p("supers", e.fld(e.v("arg"), "supers")),
                    ),
                ),
            ),
            e.foreach(e.fld(e.v("__spec"), "permitted"), "__pm", e.call_m(e.v("__c"), "permitted", e.v("__pm"))),
            e.foreach(
                e.fld(e.v("__spec"), "fields"),
                "__f",
                e.call_m(
                    e.v("__c"),
                    "field",
                    e.rec(
                        p("name", e.fld(e.v("__f"), "name")),
                        p("desc", e.fld(e.v("__f"), "desc")),
                        p("flags", e.fld(e.v("__f"), "flags")),
                    ),
                ),
            ),
            e.foreach(
                e.fld(e.v("__spec"), "methods"),
                "__m",
                e.seq(
                    e.let(
                        "__mi",
                        e.call_m(
                            e.v("__c"),
                            "method",
                            e.rec(
                                p("name", e.fld(e.v("__m"), "name")),
                                p("desc", e.fld(e.v("__m"), "desc")),
                                p("flags", e.fld(e.v("__m"), "flags")),
                            ),
                        ),
                    ),
                    e.foreach(e.fld(e.v("__m"), "throws"), "__th", e.call_m(mi, "throws", e.v("__th"))),
                    e.let("__labels", e.list_new(j.int)),
                    e.foreach(
                        e.fld(e.v("__m"), "insns"),
                        "__in",
                        j.match(
                            insn,
                            "__x",
                            [
                                ("op", e.call_m(mi, "op", ix("opcode"))),
                                ("local", e.call_m(mi, "local", e.tup(ix("opcode"), ix("index")))),
                                ("iinc", e.call_m(mi, "iinc", e.tup(ix("index"), ix("delta")))),
                                ("push_int", e.call_m(mi, "push_int", ix("v"))),
                                ("push_long", e.call_m(mi, "push_long", ix("v"))),
                                ("push_float", e.call_m(mi, "push_float", ix("bits"))),
                                ("push_double", e.call_m(mi, "push_double", ix("bits"))),
                                ("push_str", e.call_m(mi, "push_string", ix("v"))),
                                (
                                    "field",
                                    e.call_m(mi, "field", e.tup(ix("opcode"), ix("owner"), ix("name"), ix("desc"))),
                                ),
                                (
                                    "invoke",
                                    e.call_m(
                                        mi,
                                        "invoke",
                                        e.tup(ix("opcode"), ix("owner"), ix("name"), ix("desc"), ix("itf")),
                                    ),
                                ),
                                (
                                    "call_fn",
                                    e.call_m(
                                        mi,
                                        "invoke",
                                        e.tup(j.n(OP["invokestatic"]), holder, ix("sym"), ix("desc"), L.false()),
                                    ),
                                ),
                                (
                                    "push_fn",
                                    e.call_m(
                                        mi,
                                        "ldc",
                                        handle(
                                            j.n(HANDLE_KINDS["invoke_static"]), holder, ix("sym"), ix("desc"), L.false()
                                        ),
                                    ),
                                ),
                                (
                                    "push_handle",
                                    e.call_m(
                                        mi, "ldc", handle(ix("kind"), ix("owner"), ix("name"), ix("desc"), ix("itf"))
                                    ),
                                ),
                                (
                                    "indy",
                                    e.seq(
                                        e.let("__ia", e.list_new(asm_("const_type"))),
                                        e.foreach(ix("args"), "__ic", tm.push(e, e.v("__ia"), const_of(e.v("__ic")))),
                                        e.call_m(
                                            mi,
                                            "indy",
                                            e.mb.as_(
                                                e.rec(
                                                    p("name", ix("name")),
                                                    p("desc", ix("desc")),
                                                    p("handle", const_of(ix("handle"))),
                                                    p("args", e.v("__ia")),
                                                ),
                                                asm_("indy_args_type"),
                                            ),
                                        ),
                                    ),
                                ),
                                ("type_op", e.call_m(mi, "type_op", e.tup(ix("opcode"), ix("name")))),
                                ("newarray", e.call_m(mi, "newarray", ix("atype"))),
                                ("jump", e.call_m(mi, "jump", e.tup(ix("opcode"), lbl(ix("label"))))),
                                ("mark", e.call_m(mi, "mark", lbl(ix("label")))),
                                ("guard", L.panic(e.s("java: a guard was not resolved at the end of its function"))),
                                (
                                    "try_catch",
                                    e.call_m(
                                        mi,
                                        "try_catch",
                                        e.rec(
                                            p("start", lbl(ix("start"))),
                                            p("end", lbl(ix("end"))),
                                            p("handler", lbl(ix("handler"))),
                                            p("catch", ix("catch")),
                                        ),
                                    ),
                                ),
                                ("line", e.call_m(mi, "line", ix("n"))),
                            ],
                            None,
                        ),
                    ),
                ),
            ),
            e.ret(
                e.mb.try_catch_finally(
                    e.eresult_ok(bytes_t, e.call_m(e.v("__c"), "bytes", e.tup())),
                    (
                        "__err",
                        asm_("error_type"),
                        e.eresult_err(
                            bytes_t,
                            e.fld(e.v("arg"), "loc"),
                            e.cat(e.s("java: "), e.fld(e.v("__err"), "message")),
                        ),
                    ),
                    None,
                )
            ),
        ),
    )


def default_init(e, j, super_name):
    """The instructions of a class's `<init>()V` calling its superclass's."""
    return e.list_new(
        e.lower(e.v("vinsn_t")),
        j.local("aload", j.n(0)),
        j.invoke("invokespecial", super_name, e.s("<init>"), e.s("()V")),
        j.op("return"),
    )


def ctor_insns(e, j, xx_, sym, super_name, names, tys):
    """The instructions of a class's canonical constructor `<init>(tys...)V`: the superclass's `<init>()V`, then each
    parameter (the locals from 1, by width) stored into the field of its name."""
    return e.mb.labeled(
        "__ci",
        e.seq(
            e.let(
                "__cis",
                e.list_new(
                    e.lower(e.v("vinsn_t")),
                    j.local("aload", j.n(0)),
                    j.invoke("invokespecial", super_name, e.s("<init>"), e.s("()V")),
                ),
            ),
            e.let("__cslot", e.rec(p("v", j.n(1)))),
            tm.zip_lists(
                e,
                names,
                tys,
                "__cn",
                "__ct",
                ty(e),
                e.seq(
                    tm.push(e, e.v("__cis"), j.local("aload", j.n(0))),
                    tm.push(
                        e,
                        e.v("__cis"),
                        j.insn(
                            "local",
                            opcode=hf_rec(e, "h_load_op", p("xx", xx_), p("ty", e.v("__ct"))),
                            index=e.fld(e.v("__cslot"), "v"),
                        ),
                    ),
                    tm.push(e, e.v("__cis"), j.field("putfield", sym, e.v("__cn"), desc_of(e, xx_, e.v("__ct")))),
                    e.mb.set(
                        e.fld(e.v("__cslot"), "v"), j.add(e.fld(e.v("__cslot"), "v"), width_of(e, xx_, e.v("__ct")))
                    ),
                ),
            ),
            tm.push(e, e.v("__cis"), j.op("return")),
            e.mb.return_to("__ci", e.v("__cis")),
        ),
    )


def ctor_desc(e, descs):
    """`(descs...)V`."""
    return e.mb.labeled(
        "__cd",
        e.seq(
            e.let("__cds", e.rec(p("v", e.mb.as_(e.s("("), str_(e))))),
            e.foreach(descs, "__d", e.mb.set(e.fld(e.v("__cds"), "v"), e.cat(e.fld(e.v("__cds"), "v"), e.v("__d")))),
            e.mb.return_to("__cd", e.cat(e.fld(e.v("__cds"), "v"), e.s(")V"))),
        ),
    )


def vconst(j, tag, **fields):
    """A `vconst` value (in a body): a pool constant of an `indy` site."""
    return j.L.uv("vconst", tag, j.L.mk("vc_" + tag, *[p(k, v) for k, v in fields.items()]))


def is_throwable(e, xx_, typ):
    """Whether `typ` may be an exception type: a class type (`host_class`: the verifier checks it is a Throwable) or
    a declared exception (a record class extending `java/lang/Exception`)."""
    return tm.or_b(
        e,
        has(e, xx_, typ, "vobj_m"),
        tm.and_b(e, has(e, xx_, typ, "vrec_m"), e.eq(acc(e, xx_, typ, "vrec_m", "super_name"), e.s(EXCEPTION))),
    )


def unit_of(e, j, sym, kind, spec, needs, loc_):
    """A `vunit` named `sym` (a class name, a function's symbol, or a jar's symbol) whose spec is `spec`: a `vclass`
    value for the kind `cls`, a `vmethod` value (the function's static method) for the kind `fn`, a `vt_jar` object as
    an `eval.value` for the kind `jar`; `needs` its vneeds, its assembly errors reported at `loc_`."""
    field = {"cls": "cls", "fn": "method", "jar": "jar"}[kind]
    return mk(
        e,
        "vunit",
        p("sym", sym),
        p("spec", j.L.uv("vunitspec", kind, j.L.mk("vus_" + kind, p(field, spec)))),
        p("needs", tm.obj_value(e, "vneeds", needs)),
        p("loc", loc_),
    )


def use_unit_opt(e, mod, unit_opt):
    """The statement recording the unit `unit_opt` (an option: a host type declared by hand has none, one imported
    from a jar carries the jar's) on the builder `mod`."""
    return e.match_of(
        unit_opt,
        "__uo",
        None,
        p("some", e.seq(e.let("__uou", e.call_m(mod, "use_unit", e.v("__uo"))))),
        p("none", e.seq()),
    )


def staged_const(e, staged, fail=None):
    """The value of `staged` evaluated as a constant in the body's context; its errors leave by `fail` (the error
    result by default)."""
    return tm.unwrap_or(e, tm.const_eval_in(e, xx(e), loc(e), e.stage(staged)), fail or tm.fail_ret(e))


def ret_type(e, type_obj):
    """The statement returning the type object `type_obj` as the body's constant result."""
    return ret_m(e, tm.ok_cve(e, staged_const(e, e.lower(e.mb.as_(type_obj, ty(e))))))


def ret_wrapper(e, callable_):
    """The statement returning the lowering wrapper of the callable type object `callable_` as the body's constant
    result."""
    return ret_m(e, tm.ok_cve(e, staged_const(e, e.lower(tm.lower_wrap(e, callable_)))))


def fn_type_of(e, xx_, params, ret, throws):
    """A function type value (in a body: its descriptor is computed from the types' in the context `xx_`)."""
    return e.mb.as_(
        mk(
            e,
            "vt_fn",
            p("params", params),
            p("ret", ret),
            p("throws", throws),
            p("mdesc", hf_rec(e, "h_fn_desc", p("xx", xx_), p("params", params), p("ret", ret))),
        ),
        ty(e),
    )


def empty_needs(e):
    return needs_of(e, e.list_new(lt(e, "vdepuse")))


def needs_of(e, uses):
    """A `vneeds` with no units and the dependency uses `uses` (an implementation class: its methods)."""
    return mk(
        e,
        "vneeds",
        p("id", tm.fresh_unique(e)),
        p("funcs", e.list_new(lt(e, "vunit"))),
        p("tunits", e.list_new(lt(e, "vunit"))),
        p("uses", uses),
    )


def _needs_gather(e, L, j, x):
    """`gather{seen, ns, units}` on `vneeds`: these needs and, transitively, every needs reachable through the units'
    needs and the used cells' units, once each (`seen` by id); the units met in `units`, each once (by symbol): the
    builder's own function units, the type classes it uses (with their needs: an implementation's methods), and the
    units of the dependencies it uses. Fails with every dependency used but never implemented, or with the errors of
    a body that failed to compile (kept on its cell)."""

    def push_errs(errs):
        return e.foreach(errs, "__ce", e.push(e.v("__gc"), e.v("__ce")))

    def gather_into(needs):
        return e.match_er(e.call_m(needs, "gather", e.v("arg")), "__g", e.seq(), push_errs(e.v("__g")))

    def take_unit(u):
        """The unit `u` into `units` unless one of its symbol is there."""
        return e.seq(
            e.let("__dup", e.rec(p("v", tm.dfalse(e)))),
            e.foreach(
                a(e, "units"),
                "__u1",
                e.if_only(
                    e.eq(e.call_m(e.v("__u1"), "sym", e.tup()), e.call_m(u, "sym", e.tup())),
                    e.mb.set(e.fld(e.v("__dup"), "v"), e.b(True)),
                ),
            ),
            e.if_only(e.not_(e.fld(e.v("__dup"), "v")), tm.push(e, a(e, "units"), u)),
        )

    method(
        e,
        x,
        "vneeds",
        "gather",
        e.rec(
            p("seen", e.list_type(tm.unique_t(e))),
            p("ns", e.list_type(t(e, "vneeds"))),
            p("units", e.list_type(t(e, "vunit"))),
        ),
        tm.unit_er_t(e),
        body(
            e,
            e.let("hit", e.rec(p("v", tm.dfalse(e)))),
            e.foreach(
                a(e, "seen"),
                "s0",
                e.if_only(e.eq(e.v("s0"), in_(e, "id")), e.mb.set(e.fld(e.v("hit"), "v"), e.b(True))),
            ),
            e.if_only(e.fld(e.v("hit"), "v"), ret_m(e, e.eresult_ok(e.tup(), e.tup()))),
            tm.push(e, a(e, "seen"), in_(e, "id")),
            tm.push(e, a(e, "ns"), outer(e)),
            tm.gather_let(e, "__gc"),
            e.foreach(
                in_(e, "funcs"),
                "u0",
                e.seq(
                    e.let("un", tm.value_obj(e, "vneeds", e.call_m(e.v("u0"), "needs", e.tup()))),
                    e.if_only(e.eq(e.call_m(e.v("un"), "id", e.tup()), in_(e, "id")), take_unit(e.v("u0"))),
                    gather_into(e.v("un")),
                ),
            ),
            e.foreach(
                in_(e, "tunits"),
                "t0",
                e.seq(
                    take_unit(e.v("t0")),
                    gather_into(tm.value_obj(e, "vneeds", e.call_m(e.v("t0"), "needs", e.tup()))),
                ),
            ),
            e.foreach(
                in_(e, "uses"),
                "c0",
                e.seq(
                    e.let("cell", e.call_m(e.v("c0"), "cell", e.tup())),
                    e.match_of(
                        e.call_m(e.v("cell"), "unit", e.tup()),
                        "uv",
                        None,
                        p(
                            "none",
                            e.if_else(
                                e.eq(e.fld(e.call_m(e.v("cell"), "errs", e.tup()), "len"), e.int_of(0)),
                                tm._err_out(
                                    e,
                                    e.call_m(e.v("c0"), "loc", e.tup()),
                                    e.cat(
                                        e.s("java: function dependency "),
                                        e.call_m(e.v("cell"), "name", e.tup()),
                                        e.s(" is used but never implemented"),
                                    ),
                                    push_errs,
                                ),
                                push_errs(e.call_m(e.v("cell"), "errs", e.tup())),
                            ),
                        ),
                        p(
                            "some",
                            gather_into(
                                tm.value_obj(
                                    e, "vneeds", e.call_m(tm.value_obj(e, "vunit", e.v("uv")), "needs", e.tup())
                                )
                            ),
                        ),
                    ),
                ),
            ),
            tm.fail_gathered(e, "__gc", tm.Fail(None, lambda errs: ret_m(e, e.eresult_errs(e.tup(), errs)), True)),
            e.ret(e.eresult_ok(e.tup(), e.tup())),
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
