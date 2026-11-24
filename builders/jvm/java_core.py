"""java.atz, part one: the representation the java target compiles to, shared by its types (java_types.py), its
declarations (java_decls.py), its hooks (java_hooks.py) and its module (java.py). See java.py.

Code is a list of symbolic JVM instructions (`vinsn`: opcodes with their operands, labels as ints, members by
name and descriptor), replayed into a jvm-asm.atz method builder when a class is assembled (`h_class_bytes`). Every
value lives in a local: an operation loads its operands, runs, and stores its result into a fresh local, so the
operand stack is empty between statements and control flow never crosses a non-empty stack; a `vval` names a
value's type and where it is (`vsrc`: a local, a constant, a static field, an instance field of an object in a
local). A function compiles in a `vmod`, a builder of its own (locals, labels, the landings' locals, the units and
dependency cells it uses); a compiled function is a `vunit`: a class (its bytes) holding one static method `call`,
with the builder's items as its needs (`vneeds`, gathered transitively when the application assembles)."""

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
from .asm_tables import ACCESS, OP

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
# boxing by descriptor: the box class and its unboxing method
BOXES = {
    "Z": ("java/lang/Boolean", "booleanValue"),
    "B": ("java/lang/Byte", "byteValue"),
    "S": ("java/lang/Short", "shortValue"),
    "C": ("java/lang/Character", "charValue"),
    "I": ("java/lang/Integer", "intValue"),
    "J": ("java/lang/Long", "longValue"),
    "F": ("java/lang/Float", "floatValue"),
    "D": ("java/lang/Double", "doubleValue"),
}
THROWN = "AtThrown"
PANIC = "AtPanic"
OBJECT = "java/lang/Object"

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
    "type_op": [("opcode", "int"), ("name", "str")],
    "jump": [("opcode", "int"), ("label", "int")],
    "mark": [("label", "int")],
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
    # a function value: a dependency's class (its static `call`), or a static method
    "sym": [("name", "str")],
    "smethod": [("owner", "str"), ("name", "str")],
}


class J(A):
    """Shorthands for the java target's builders: the assembler builder's (`A`: types, lists, arithmetic) plus the
    symbolic instructions and value sources."""

    def __init__(self, e, L):
        super().__init__(e, L)
        # map values are boxed
        self.int_box = e.mb.types_int_box()

    def ty(self, name):
        if name == "opt_str":
            return self.L.opt_t(self.str)
        return super().ty(name)

    def insn(self, kind, **fields):
        """A symbolic instruction value (in a body)."""
        L = self.L
        return L.uv("vinsn", kind, L.mk("vi_" + kind, *[p(k, v) for k, v in fields.items()]))

    def src(self, kind, **fields):
        L = self.L
        return L.uv("vsrc", kind, L.mk("vs_" + kind, *[p(k, v) for k, v in fields.items()]))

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
    `place`: it can be assigned to (a local binding, a field)."""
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


# --- records, unions and objects ---


def records(e, L, j, x):
    """The instruction and source unions, the class specification records, the dependency and unit records."""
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
    L.impl(x, "vmethod", p("name", j.str), p("desc", j.str), p("flags", j.int), p("insns", e.list_type(L.UT("vinsn"))))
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
    )
    L.record(x, "vslot")
    L.impl(x, "vslot", p("key", e.types_jump_key()), p("index", j.int))
    L.record(x, "vlabel")
    L.impl(x, "vlabel", p("key", e.types_jump_key()), p("label", j.int))
    L.record(x, "vparam")
    L.impl(x, "vparam", p("name", j.str), p("ty", ty(e)))


def objects(e, L, j, x):
    """`vcode`, `vval`, `vbinding`, `vcell`, `vdepuse`, `vunit`, `vneeds`, `vmod`, `vtarget`."""
    tm.def_iface(e, x, "vtype_m", p("desc", str_(e)), p("sort", int_t(e)), p("base", ty(e)))
    for m in [
        "vint_m",
        "vlong_m",
        "vfloat_m",
        "vdouble_m",
        "vbool_m",
        "vbyte_m",
        "vshort_m",
        "vstring_m",
        "vvoid_m",
        "vunitt_m",
    ]:
        tm.def_iface(e, x, m)
    tm.def_iface(
        e, x, "vfn_m", p("params", e.list_type(ty(e))), p("ret", ty(e)), p("throws", e.call(e.mb.types_option(), ty(e)))
    )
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
    tm.def_iface(e, x, "vstatic_m", p("owner", str_(e)), p("name", str_(e)), p("ty", ty(e)), p("is_field", j.bool))
    # a compiled class: its internal name, its bytes and what it needs (a `vneeds`, as an `eval.value`)
    tm.def_record(e, x, "vunit", "java unit", [("sym", str_(e)), ("bytes", j.bytes), ("needs", e.mb.eval_value())])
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
    # the function builder: counters, locals, labels, the landings' slots, the units and cells it uses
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
            p("desc", str_(e)),
        ),
    )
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
            p("methods", members_t),
            p("unit", unit_opt_t),
        ),
    )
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
        e, x, "vrec_m", p("keys", keys_t), p("elems", e.list_type(ty(e))), p("id", tm.unique_t(e)), p("sym", str_(e))
    )
    tm.def_iface(e, x, "vtagged_m", p("variants", variants_t), p("id", tm.unique_t(e)), p("sym", str_(e)))
    tm.def_iface(e, x, "vvariant_m", p("ty", ty(e)), p("key", e.mb.types_constkey()))
    tm.def_iface(e, x, "vobj_m", p("id", tm.unique_t(e)), p("name", str_(e)))
    tm.def_iface(e, x, "vmref_m", p("object", ty(e)), p("name", str_(e)))
    tm.def_iface(
        e, x, "vimpl_m", p("id", tm.unique_t(e)), p("object", ty(e)), p("inner", ty(e)), p("methods", members_t)
    )
    tm.def_iface(e, x, "vinew_m", p("ty", ty(e)))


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
    """`h_insts`, `h_code`, `h_append`, `h_is_java`, `h_width`, `h_load`, `h_store`, `h_box`, `h_unbox`,
    `h_class_bytes`, `h_runtime_units`."""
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
    tm.fn_def(e, x, TARGET, "h_box", j.str, e.list_type(e.v("vinsn_t")))
    tm.fn_def(e, x, TARGET, "h_unbox", j.str, e.list_type(e.v("vinsn_t")))
    tm.fn_def(e, x, TARGET, "h_is_prim_desc", j.str, j.bool)
    tm.fn_def(e, x, TARGET, "h_class_of_desc", j.str, j.str)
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
    tm.fn_def(e, x, TARGET, "h_class_bytes", L.T("vclass"), j.bytes)
    tm.fn_def(e, x, TARGET, "h_runtime_units", e.tup(), e.list_type(t(e, "vunit")))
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

    src = e.v("__s")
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
                            e.seq(
                                tm.push(
                                    e,
                                    e.v("__out"),
                                    j.insn(
                                        "local",
                                        opcode=hf_rec(e, "h_load_op", p("xx", a(e, "xx")), p("ty", e.v("__t"))),
                                        index=e.fld(src, "index"),
                                    ),
                                ),
                                e.ret(e.v("__out")),
                            ),
                        ),
                        (
                            "cint",
                            e.seq(tm.push(e, e.v("__out"), j.insn("push_int", v=e.fld(src, "v"))), e.ret(e.v("__out"))),
                        ),
                        (
                            "clong",
                            e.seq(
                                tm.push(e, e.v("__out"), j.insn("push_long", v=e.fld(src, "v"))), e.ret(e.v("__out"))
                            ),
                        ),
                        (
                            "cfloat",
                            e.seq(
                                tm.push(e, e.v("__out"), j.insn("push_float", bits=e.fld(src, "bits"))),
                                e.ret(e.v("__out")),
                            ),
                        ),
                        (
                            "cdouble",
                            e.seq(
                                tm.push(e, e.v("__out"), j.insn("push_double", bits=e.fld(src, "bits"))),
                                e.ret(e.v("__out")),
                            ),
                        ),
                        (
                            "cstr",
                            e.seq(tm.push(e, e.v("__out"), j.insn("push_str", v=e.fld(src, "v"))), e.ret(e.v("__out"))),
                        ),
                        ("cnull", e.seq(tm.push(e, e.v("__out"), j.op("aconst_null")), e.ret(e.v("__out")))),
                        (
                            "sfield",
                            e.seq(
                                tm.push(
                                    e,
                                    e.v("__out"),
                                    j.field("getstatic", e.fld(src, "owner"), e.fld(src, "name"), e.fld(src, "desc")),
                                ),
                                e.ret(e.v("__out")),
                            ),
                        ),
                        (
                            "field",
                            e.seq(
                                tm.push(e, e.v("__out"), j.local("aload", e.fld(src, "obj"))),
                                tm.push(
                                    e,
                                    e.v("__out"),
                                    j.field("getfield", e.fld(src, "owner"), e.fld(src, "name"), e.fld(src, "desc")),
                                ),
                                e.ret(e.v("__out")),
                            ),
                        ),
                        # a function value is a symbol: nothing to load (its call names it)
                        ("sym", e.seq(e.ret(e.v("__out")))),
                        ("smethod", e.seq(e.ret(e.v("__out")))),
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

    def desc_is(d):
        return e.eq(e.v("arg"), e.s(d))

    box_chain = e.seq()
    unbox_chain = e.seq()
    for d, (cls, meth) in reversed(list(BOXES.items())):
        box_chain = e.if_else(
            desc_is(d),
            tm.push(
                e, e.v("__out"), j.invoke("invokestatic", e.s(cls), e.s("valueOf"), e.s("(" + d + ")L" + cls + ";"))
            ),
            box_chain,
        )
        unbox_chain = e.if_else(
            desc_is(d),
            e.seq(
                tm.push(e, e.v("__out"), j.type_op("checkcast", e.s(cls))),
                tm.push(e, e.v("__out"), j.invoke("invokevirtual", e.s(cls), e.s(meth), e.s("()" + d))),
            ),
            unbox_chain,
        )
    tm.fn_impl(e, x, "h_box", body(e, e.let("__out", insts_new(e)), box_chain, e.ret(e.v("__out"))))
    # a reference unboxes by a cast to its class (the descriptor `Lname;` names it; an array descriptor is its own)
    tm.fn_impl(
        e,
        x,
        "h_unbox",
        body(
            e,
            e.let("__out", insts_new(e)),
            e.if_else(
                hf(e, "h_is_prim_desc", e.v("arg")),
                unbox_chain,
                tm.push(e, e.v("__out"), j.type_op("checkcast", hf(e, "h_class_of_desc", e.v("arg")))),
            ),
            e.ret(e.v("__out")),
        ),
    )
    prim = L.false()
    for d in BOXES:
        prim = e.if_else(desc_is(d), L.true(), prim)
    tm.fn_impl(e, x, "h_is_prim_desc", body(e, e.ret(prim)))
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
                            e.foreach(e.v("__loads"), "__l", tm.push(e, e.v("__out"), e.v("__l"))),
                            tm.push(
                                e,
                                e.v("__out"),
                                hf_rec(e, "h_store", p("index", e.fld(e.v("__s"), "index")), p("sort", e.v("__srt"))),
                            ),
                        ),
                    ),
                    (
                        "sfield",
                        e.seq(
                            e.foreach(e.v("__loads"), "__l", tm.push(e, e.v("__out"), e.v("__l"))),
                            tm.push(
                                e,
                                e.v("__out"),
                                j.field(
                                    "putstatic",
                                    e.fld(e.v("__s"), "owner"),
                                    e.fld(e.v("__s"), "name"),
                                    e.fld(e.v("__s"), "desc"),
                                ),
                            ),
                        ),
                    ),
                    (
                        "field",
                        e.seq(
                            tm.push(e, e.v("__out"), j.local("aload", e.fld(e.v("__s"), "obj"))),
                            e.foreach(e.v("__loads"), "__l", tm.push(e, e.v("__out"), e.v("__l"))),
                            tm.push(
                                e,
                                e.v("__out"),
                                j.field(
                                    "putfield",
                                    e.fld(e.v("__s"), "owner"),
                                    e.fld(e.v("__s"), "name"),
                                    e.fld(e.v("__s"), "desc"),
                                ),
                            ),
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
    _class_bytes(e, L, j, x)
    _runtime_units(e, L, j, x)


def _class_bytes(e, L, j, x):
    """`h_class_bytes(vclass)`: the class assembled by jvm-asm: each method's instructions replayed into a method
    builder, labels mapped as they are met."""
    asm_ = lambda *fs: e.lower(e.fld(e.v("asm"), *fs))  # noqa: E731
    mi = e.v("__mi")
    insn = e.v("__in")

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

    tm.fn_impl(
        e,
        x,
        "h_class_bytes",
        body(
            e,
            e.let("__spec", e.mb.as_(e.v("arg"), L.rt("vclass"))),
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
                    ),
                ),
            ),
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
                                ("type_op", e.call_m(mi, "type_op", e.tup(ix("opcode"), ix("name")))),
                                ("jump", e.call_m(mi, "jump", e.tup(ix("opcode"), lbl(ix("label"))))),
                                ("mark", e.call_m(mi, "mark", lbl(ix("label")))),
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
                    e.call_m(e.v("__c"), "bytes", e.tup()),
                    (
                        "__err",
                        e.lower(e.fld(e.v("cf"), "error_type")),
                        e.mb.panic(
                            e.cat(
                                e.s("java: a class failed to encode: "),
                                e.call(e.lower(e.fld(e.v("ibd"), "error", "text")), e.v("__err")),
                            )
                        ),
                    ),
                    None,
                )
            ),
        ),
    )


def _runtime_units(e, L, j, x):
    """`h_runtime_units(())`: the two runtime classes every application carries: `AtThrown` (a RuntimeException
    carrying a thrown value as an Object: what `throw` raises and guarded regions catch) and `AtPanic` (an Error no
    generated handler catches)."""

    def insns(*items):
        return e.list_new(e.lower(e.v("vinsn_t")), *items)

    def meth(name, desc, flags, *items):
        return L.mk(
            "vmethod", p("name", e.s(name)), p("desc", e.s(desc)), p("flags", j.n(flags)), p("insns", insns(*items))
        )

    def cls(name, super_name, fields, methods):
        return L.mk(
            "vclass",
            p("name", e.s(name)),
            p("super_name", e.s(super_name)),
            p("interfaces", e.list_new(j.str)),
            p("flags", j.n(ACCESS["public"] | ACCESS["super"])),
            p("fields", e.list_new(L.rt("vfield"), *fields)),
            p("methods", e.list_new(L.rt("vmethod"), *methods)),
        )

    pub = ACCESS["public"]
    thrown = cls(
        THROWN,
        "java/lang/RuntimeException",
        [L.mk("vfield", p("name", e.s("value")), p("desc", e.s("L" + OBJECT + ";")), p("flags", j.n(pub)))],
        [
            meth(
                "<init>",
                "(L" + OBJECT + ";)V",
                pub,
                j.local("aload", j.n(0)),
                j.invoke("invokespecial", e.s("java/lang/RuntimeException"), e.s("<init>"), e.s("()V")),
                j.local("aload", j.n(0)),
                j.local("aload", j.n(1)),
                j.field("putfield", e.s(THROWN), e.s("value"), e.s("L" + OBJECT + ";")),
                j.op("return"),
            )
        ],
    )
    panic = cls(
        PANIC,
        "java/lang/Error",
        [],
        [
            meth(
                "<init>",
                "(Ljava/lang/String;)V",
                pub,
                j.local("aload", j.n(0)),
                j.local("aload", j.n(1)),
                j.invoke("invokespecial", e.s("java/lang/Error"), e.s("<init>"), e.s("(Ljava/lang/String;)V")),
                j.op("return"),
            )
        ],
    )
    tm.fn_impl(
        e,
        x,
        "h_runtime_units",
        body(
            e,
            e.let("__out", e.list_new(lt(e, "vunit"))),
            *[
                tm.push(
                    e,
                    e.v("__out"),
                    mk(
                        e,
                        "vunit",
                        p("sym", e.s(name)),
                        p("bytes", hf(e, "h_class_bytes", spec)),
                        p(
                            "needs",
                            tm.obj_value(e, "vneeds", empty_needs(e)),
                        ),
                    ),
                )
                for name, spec in [(THROWN, thrown), (PANIC, panic)]
            ],
            e.ret(e.v("__out")),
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


def unit_of(e, j, sym, spec, needs):
    """A `vunit` of the class specification `spec` (a `vclass` value) named `sym` with the needs `needs` (a vneeds)."""
    return mk(
        e,
        "vunit",
        p("sym", sym),
        p("bytes", hf(e, "h_class_bytes", spec)),
        p("needs", tm.obj_value(e, "vneeds", needs)),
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
    needs and the used cells' units, once each (`seen` by id); the units met in `units`, each class once (by name):
    the builder's own function units, the type classes it uses (with their needs: an implementation's methods), and
    the units of the dependencies it uses. Fails with every dependency used but never implemented, or with the errors
    of a body that failed to compile (kept on its cell)."""

    def push_errs(errs):
        return e.foreach(errs, "__ce", e.push(e.v("__gc"), e.v("__ce")))

    def gather_into(needs):
        return e.match_er(e.call_m(needs, "gather", e.v("arg")), "__g", e.seq(), push_errs(e.v("__g")))

    def take_unit(u):
        """The unit `u` into `units` unless a class of its name is there."""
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
    "THROWN",
    "PANIC",
    "OBJECT",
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
    "width_of",
    "fresh_local",
    "store_into",
    "is_java",
    "to",
    "result_local",
    "value_ty",
    "default_init",
    "unit_of",
    "empty_needs",
    "needs_of",
    "asm_mod",
    "jar_mod",
]
