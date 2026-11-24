"""java.atz: the java target: an output target compiling to JVM class files through jvm-asm.atz, packed as an
executable jar (jvm-jar.atz). Structured as js-es2020.atz: every value has one JVM type, declarations are the
target's own classes, function dependencies are static methods in classes of their own, and the application
gathers the classes it reaches (docs/java-target.md).

Types: `int`, `long`, `float`, `double`, `byte`, `short`, `bool`, `string`, `void` (java_types.py);
`fn{params, ret}` and `fn_throws{params, ret, throws}` function types. Declarations (java_decls.py): `record{fields}`,
`record_declare{name}` / `record_impl{rec, fields}` (a class with a public field per key), `tagged_declare{name}` /
`tagged_impl{ty, variants}` and `variant{ty, key}` (a class with a tag and a payload field per variant: unions and
options), `object{name}` / `members{object, methods}` (an interface) and `method_ref{object, name}`, `impl{name,
object, inner, methods}` / `impl_new{ty}` (an implementation class over an inner value, each method a function
dependency), `host_class{name}` (a JDK class whose `members` declares methods: `o.m(args)` is `invokevirtual`),
`static_fn{owner, name, ty}` and `static_field{owner, name, ty}` (JDK statics), `func_declare{name, params, ty}` /
`func_impl{dep, body}` (a function dependency, a class with a static `call`), `throw` and `panic`.

`java.new(())` -> a module `m`: `m.run(staged)` compiles the body as the application's `main`; `m.app(())` gathers the
classes the body reaches (transitively through the dependencies and declared types it uses) and yields the
`builtins.app` of the jar (`AtThrown` and `AtPanic`, the runtime's two classes, included)."""

from .. import target_mb as tm
from ..core import errs, values
from ..eco_mb import p
from ..model.iby import Lib
from ..target_mb import (
    a,
    acc,
    accessor,
    bind_value_aspects,
    body,
    cast_value,
    const_eval_in,
    count_let,
    cve_code,
    cve_ended,
    cve_has,
    cve_t,
    er_cve_t,
    er_str_t,
    has,
    in_,
    loc,
    loc_t,
    lookup,
    lt,
    method,
    mk,
    mk_arg,
    ok_cve,
    outer,
    reinterpret,
    ret_m,
    str_,
    t,
    ty,
    ty_desc,
    xx,
)
from . import asm as asm_mod
from . import classfile as cf_mod
from . import jar as jar_mod
from .asm_tables import ACCESS
from .java_core import (
    DEP,
    J,
    OBJECT,
    TARGET,
    append_code,
    default_init,
    desc_of,
    empty_needs,
    needs_of,
    hf,
    hf_rec,
    host_functions,
    insts_new,
    mod_new_stmts,
    objects,
    records,
    unit_of,
    width_of,
)
from .java_decls import decls_x, record_unit, tagged_unit
from .java_hooks import target_impl
from .java_types import NUMERIC, types_x

FILE = "java.atz"
PUBLIC = ACCESS["public"]
STATIC = ACCESS["static"]
DEF_KINDS = [
    "fn",
    "fn_throws",
    "record",
    "record_declare",
    "record_impl",
    "tagged_declare",
    "tagged_impl",
    "variant",
    "object",
    "host_class",
    "members",
    "method_ref",
    "impl",
    "impl_new",
    "static_fn",
    "static_field",
]
DEP_FNS = ["func_declare", "func_impl"]
TYPE_EXPORTS = [(d, obj) for obj, d, *_ in NUMERIC] + [
    ("bool", "vt_bool"),
    ("string", "vt_string"),
    ("void", "vt_void"),
    ("unit", "vt_unit"),
]


def _staged(e, staged, fail=None):
    """The value of `staged` evaluated as a constant; its errors leave by `fail`."""
    return tm.unwrap_or(e, const_eval_in(e, xx(e), loc(e), e.stage(staged)), fail or tm.fail_ret(e))


def _ret_type(e, type_obj):
    return ret_m(e, ok_cve(e, _staged(e, e.lower(e.mb.as_(type_obj, ty(e))))))


def _ret_wrapper(e, callable_):
    return ret_m(e, ok_cve(e, _staged(e, e.lower(tm.lower_wrap(e, callable_)))))


def _canonical(e, keyed, label):
    """Statements binding `keys` (canonical order) and `elems` over the host map `keyed` (constkey -> type), and
    `descs`, the elements' descriptors."""
    return [
        e.let("__ks", e.list_new(e.mb.types_constkey())),
        e.foreach(keyed, "__en", tm.push(e, e.v("__ks"), e.fld(e.v("__en"), "key"))),
        e.let("keys", e.call(e.eval_builtin("constkeys_canonical"), e.v("__ks"))),
        e.let("elems", e.list_new(ty(e))),
        e.let("descs", e.list_new(str_(e))),
        e.foreach(
            e.v("keys"),
            "__k",
            e.seq(
                e.let("__t", e.call_m(keyed, "get", e.v("__k"))),
                e.if_only(
                    e.not_(has(e, xx(e), e.v("__t"), "vtype_m")),
                    ret_m(
                        e,
                        tm.err_cve(
                            e, loc(e), e.cat(e.s(label + ": members must be java types, not "), ty_desc(e, e.v("__t")))
                        ),
                    ),
                ),
                tm.push(e, e.v("elems"), e.v("__t")),
                tm.push(e, e.v("descs"), desc_of(e, xx(e), e.v("__t"))),
            ),
        ),
    ]


def _fn_type(e, params, ret, throws):
    """A function type value (in a body: its descriptor is computed from the types' here)."""
    return e.mb.as_(
        mk(
            e,
            "vt_fn",
            p("params", params),
            p("ret", ret),
            p("throws", throws),
            p("desc", hf_rec(e, "h_fn_desc", p("xx", xx(e)), p("params", params), p("ret", ret))),
        ),
        ty(e),
    )


def definition_fns(e, x, j):
    """`java.<kind>` for DEF_KINDS: const functions over a record of constants."""
    label = "java "

    def define(kind, spec, *stmts):
        tm.const_fn(
            e,
            x,
            kind + "_b",
            TARGET + "." + kind,
            body(
                e,
                *tm.const_arg(e, label + kind, a(e, "argument"), spec, "df"),
                *stmts,
            ),
        )

    arg = lambda f: e.fld(e.v("df"), f)  # noqa: E731
    type_members = lambda: [  # noqa: E731
        e.if_only(
            e.not_(has(e, xx(e), e.v("__pt"), "vtype_m")),
            ret_m(
                e,
                tm.err_cve(
                    e, loc(e), e.cat(e.s("java fn: parameters must be java types, not "), ty_desc(e, e.v("__pt")))
                ),
            ),
        )
    ]
    for kind, with_throws in [("fn", False), ("fn_throws", True)]:
        fields = [("params", ("tuple", "type", ty(e))), ("ret", "type")] + ([("throws", "type")] if with_throws else [])
        define(
            kind,
            ("rec", fields),
            e.foreach(arg("params"), "__pt", e.seq(*type_members())),
            e.if_only(
                e.not_(has(e, xx(e), arg("ret"), "vtype_m")),
                ret_m(
                    e,
                    tm.err_cve(e, loc(e), e.cat(e.s("java fn: ret must be a java type, not "), ty_desc(e, arg("ret")))),
                ),
            ),
            ret_m(
                e,
                ok_cve(
                    e,
                    _staged(
                        e,
                        e.lower(
                            _fn_type(
                                e,
                                arg("params"),
                                arg("ret"),
                                e.opt_some(ty(e), arg("throws")) if with_throws else e.opt_none(ty(e)),
                            )
                        ),
                    ),
                ),
            ),
        )
    # records
    define(
        "record",
        ("keyed", "type"),
        *_canonical(e, e.v("df"), "java record"),
        e.let("__id", tm.fresh_unique(e)),
        e.let("__sym", tm.sym_of(e, e.s("R"), e.v("__id"), "$")),
        _ret_type(
            e,
            mk(
                e,
                "vt_rec",
                p("id", e.v("__id")),
                p("sym", e.v("__sym")),
                p("named", e.opt_none(str_(e))),
                p("impl", e.not_(tm.dfalse(e))),
                p("keys", e.v("keys")),
                p("elems", e.v("elems")),
                p("unit", e.opt_some(lt(e, "vunit"), record_unit(e, j, e.v("__sym"), e.v("descs")))),
            ),
        ),
    )
    define(
        "record_declare",
        ("rec", [("name", "str")]),
        e.let("__id", tm.fresh_unique(e)),
        _ret_type(
            e,
            mk(
                e,
                "vt_rec",
                p("id", e.v("__id")),
                p("sym", tm.sym_of(e, arg("name"), e.v("__id"), "$")),
                p("named", e.opt_some(str_(e), arg("name"))),
                p("impl", tm.dfalse(e)),
                p("keys", e.list_new(e.mb.types_constkey())),
                p("elems", e.list_new(ty(e))),
                p("unit", e.opt_none(lt(e, "vunit"))),
            ),
        ),
    )
    define(
        "record_impl",
        ("rec", [("rec", "type"), ("fields", ("keyed", "type"))]),
        e.if_only(
            e.not_(has(e, xx(e), arg("rec"), "vrec_m")),
            ret_m(e, tm.err_cve(e, loc(e), "java record_impl: rec must be a java.record_declare type")),
        ),
        *_canonical(e, arg("fields"), "java record_impl"),
        e.let("__rt", reinterpret(e, arg("rec"), "vt_rec")),
        e.call_m(
            e.v("__rt"),
            "set_fields",
            e.rec(
                p("keys", e.v("keys")),
                p("elems", e.v("elems")),
                p("unit", record_unit(e, j, e.call_m(e.v("__rt"), "sym", e.tup()), e.v("descs"))),
            ),
        ),
        ret_m(e, ok_cve(e, tm.cv_no(e, tm.code_none(e, loc(e))))),
    )
    # tagged unions
    define(
        "tagged_declare",
        ("rec", [("name", "str")]),
        e.let("__id", tm.fresh_unique(e)),
        _ret_type(
            e,
            mk(
                e,
                "vt_tagged",
                p("id", e.v("__id")),
                p("sym", tm.sym_of(e, arg("name"), e.v("__id"), "$")),
                p("named", e.opt_some(str_(e), arg("name"))),
                p("impl", tm.dfalse(e)),
                p("variants", e.list_new(e.rec(p("key", e.mb.types_constkey()), p("ty", ty(e))))),
                p("unit", e.opt_none(lt(e, "vunit"))),
            ),
        ),
    )
    define(
        "tagged_impl",
        ("rec", [("ty", "type"), ("variants", ("keyed", "type"))]),
        e.if_only(
            e.not_(has(e, xx(e), arg("ty"), "vtagged_m")),
            ret_m(e, tm.err_cve(e, loc(e), "java tagged_impl: ty must be a java.tagged_declare type")),
        ),
        *_canonical(e, arg("variants"), "java tagged_impl"),
        e.let("__vs", e.list_new(e.rec(p("key", e.mb.types_constkey()), p("ty", ty(e))))),
        tm.zip_lists(
            e,
            e.v("keys"),
            e.v("elems"),
            "__vk",
            "__vt",
            ty(e),
            tm.push(e, e.v("__vs"), e.rec(p("key", e.v("__vk")), p("ty", e.v("__vt")))),
        ),
        e.let("__tt", reinterpret(e, arg("ty"), "vt_tagged")),
        e.call_m(
            e.v("__tt"),
            "set_variants",
            e.rec(
                p("variants", e.v("__vs")),
                p("unit", tagged_unit(e, j, e.call_m(e.v("__tt"), "sym", e.tup()), e.v("descs"))),
            ),
        ),
        ret_m(e, ok_cve(e, tm.cv_no(e, tm.code_none(e, loc(e))))),
    )
    define(
        "variant",
        ("rec", [("ty", "type"), ("key", "key")]),
        e.if_only(
            e.not_(has(e, xx(e), arg("ty"), "vtagged_m")),
            ret_m(e, tm.err_cve(e, loc(e), "java variant: ty must be a tagged union type")),
        ),
        e.let("__vs", e.call_m(reinterpret(e, arg("ty"), "vt_tagged"), "variants", e.tup())),
        e.let("__ix", e.rec(p("v", e.int_of(-1)))),
        count_let(e, "__vi"),
        e.foreach(
            e.v("__vs"),
            "__v",
            e.seq(
                e.if_only(
                    e.eq(e.fld(e.v("__v"), "key"), arg("key")),
                    e.mb.set(e.fld(e.v("__ix"), "v"), e.fld(e.v("__vi"), "v")),
                ),
                e.incr(e.fld(e.v("__vi"), "v")),
            ),
        ),
        e.if_only(
            e.mb.operator_lt(e.fld(e.v("__ix"), "v"), e.int_of(0)),
            ret_m(e, tm.err_cve(e, loc(e), e.cat(e.s("java variant: no variant "), tm.key_str(e, arg("key"))))),
        ),
        _ret_wrapper(
            e,
            mk(
                e,
                "vt_variant",
                p("ty", arg("ty")),
                p("key", arg("key")),
                p("index", e.fld(e.v("__ix"), "v")),
                p("payload", e.fld(e.call_m(e.v("__vs"), "get", e.fld(e.v("__ix"), "v")), "ty")),
            ),
        ),
    )
    # interfaces and host classes
    for kind, host in [("object", False), ("host_class", True)]:
        define(
            kind,
            ("rec", [("name", "str")]),
            _ret_type(
                e,
                mk(
                    e,
                    "vt_obj",
                    p("id", tm.fresh_unique(e)),
                    p("name", arg("name") if host else tm.sym_of(e, arg("name"), tm.fresh_unique(e), "$")),
                    p("host", e.mb.as_(e.b(host), tm.bool_t(e))),
                    p(
                        "methods",
                        e.list_new(e.rec(p("key", e.mb.types_constkey()), p("name", str_(e)), p("ty", ty(e)))),
                    ),
                    p("unit", e.opt_none(lt(e, "vunit"))),
                ),
            ),
        )
    define(
        "members",
        ("rec", [("object", "type"), ("methods", ("map", "type"))]),
        e.if_only(
            e.not_(has(e, xx(e), arg("object"), "vobj_m")),
            ret_m(e, tm.err_cve(e, loc(e), "java members: object must be a java.object or java.host_class type")),
        ),
        e.let("__oo", reinterpret(e, arg("object"), "vt_obj")),
        e.let("__ms", e.list_new(e.rec(p("key", e.mb.types_constkey()), p("name", str_(e)), p("ty", ty(e))))),
        e.let("__vms", e.list_new(e.lower(e.v("vmethod_r_t")))),
        e.foreach(
            arg("methods"),
            "__men",
            e.seq(
                e.let("__mn", e.fld(e.v("__men"), "key")),
                e.let("__mt", e.fld(e.v("__men"), "value")),
                e.if_only(
                    e.not_(has(e, xx(e), e.v("__mt"), "vfn_m")),
                    ret_m(e, tm.err_cve(e, loc(e), "java members: methods must be java.fn types")),
                ),
                tm.push(
                    e,
                    e.v("__ms"),
                    e.rec(
                        p("key", e.mb.as_(e.v("__mn"), e.mb.types_constkey())),
                        p("name", e.v("__mn")),
                        p("ty", e.v("__mt")),
                    ),
                ),
                tm.push(
                    e,
                    e.v("__vms"),
                    e.mb.as_(
                        e.rec(
                            p("name", e.v("__mn")),
                            p("desc", desc_of(e, xx(e), e.v("__mt"))),
                            p("flags", e.int_of(PUBLIC | ACCESS["abstract"])),
                            p("insns", insts_new(e)),
                        ),
                        e.lower(e.v("vmethod_r_t")),
                    ),
                ),
            ),
        ),
        e.call_m(
            e.v("__oo"),
            "set_methods",
            e.rec(
                p("methods", e.v("__ms")),
                p(
                    "unit",
                    e.if_else(
                        e.call_m(e.v("__oo"), "host", e.tup()),
                        e.opt_none(lt(e, "vunit")),
                        e.opt_some(
                            lt(e, "vunit"),
                            unit_of(
                                e,
                                j,
                                e.call_m(e.v("__oo"), "name", e.tup()),
                                e.mb.as_(
                                    e.rec(
                                        p("name", e.call_m(e.v("__oo"), "name", e.tup())),
                                        p("super_name", e.s(OBJECT)),
                                        p("interfaces", e.list_new(str_(e))),
                                        p("flags", e.int_of(PUBLIC | ACCESS["interface"] | ACCESS["abstract"])),
                                        p("fields", e.list_new(e.lower(e.v("vfield_r_t")))),
                                        p("methods", e.v("__vms")),
                                    ),
                                    e.lower(e.v("vclass_r_t")),
                                ),
                                empty_needs(e),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        ret_m(e, ok_cve(e, tm.cv_no(e, tm.code_none(e, loc(e))))),
    )
    define(
        "method_ref",
        ("rec", [("object", "type"), ("name", "str")]),
        e.if_only(
            e.not_(has(e, xx(e), arg("object"), "vobj_m")),
            ret_m(e, tm.err_cve(e, loc(e), "java method_ref: object must be a java.object type")),
        ),
        e.let("__oo", reinterpret(e, arg("object"), "vt_obj")),
        e.let("__sig", e.rec(p("v", e.opt_none(ty(e))))),
        e.foreach(
            e.call_m(e.v("__oo"), "methods", e.tup()),
            "__m",
            e.if_only(
                e.eq(e.fld(e.v("__m"), "name"), arg("name")),
                e.mb.set(e.fld(e.v("__sig"), "v"), e.opt_some(ty(e), e.fld(e.v("__m"), "ty"))),
            ),
        ),
        e.if_only(
            e.not_(e.fld(e.v("__sig"), "v", "is_some")),
            ret_m(e, tm.err_cve(e, loc(e), e.cat(e.s("java method_ref: no method "), arg("name")))),
        ),
        _ret_wrapper(
            e,
            mk(
                e,
                "vt_mref",
                p("object", arg("object")),
                p("name", arg("name")),
                p("sig", e.fld(e.v("__sig"), "v", "value")),
            ),
        ),
    )
    _impl_definition(e, x, j, define, arg)
    define(
        "impl_new",
        ("rec", [("ty", "type")]),
        e.if_only(
            e.not_(has(e, xx(e), arg("ty"), "vimpl_m")),
            ret_m(e, tm.err_cve(e, loc(e), "java impl_new: ty must be a java.impl type")),
        ),
        _ret_wrapper(e, mk(e, "vt_inew", p("ty", arg("ty")))),
    )
    for kind, is_field in [("static_fn", False), ("static_field", True)]:
        define(
            kind,
            ("rec", [("owner", "str"), ("name", "str"), ("ty", "type")]),
            _ret_wrapper(
                e,
                mk(
                    e,
                    "vstatic",
                    p("owner", arg("owner")),
                    p("name", arg("name")),
                    p("ty", arg("ty")),
                    p("is_field", e.mb.as_(e.b(is_field), tm.bool_t(e))),
                ),
            ),
        )


def _impl_definition(e, x, j, define, arg):
    """`impl{name, object, inner, methods}`: each method a function dependency over the inner value and its
    parameters, compiled now; the class delegates each interface method to it."""
    mm_spec = ("map", ("rec", [("params", ("tuple", "str", str_(e))), ("body", "expr")]))
    sm = e.v("__sm")
    define(
        "impl",
        ("rec", [("name", "str"), ("object", "type"), ("inner", "type"), ("methods", mm_spec)]),
        e.if_only(
            e.not_(has(e, xx(e), arg("object"), "vobj_m")),
            ret_m(e, tm.err_cve(e, loc(e), "java impl: object must be a java.object type")),
        ),
        e.if_only(
            e.not_(has(e, xx(e), arg("inner"), "vtype_m")),
            ret_m(e, tm.err_cve(e, loc(e), "java impl: inner must be a java type")),
        ),
        e.let("__oo", reinterpret(e, arg("object"), "vt_obj")),
        e.let("__om", e.call_m(e.v("__oo"), "methods", e.tup())),
        e.let("__id", tm.fresh_unique(e)),
        e.let("__sym", tm.sym_of(e, arg("name"), e.v("__id"), "$")),
        e.let("__idesc", desc_of(e, xx(e), arg("inner"))),
        e.let("__uses", e.list_new(lt(e, "vdepuse"))),
        e.let("__vms", e.list_new(e.lower(e.v("vmethod_r_t")))),
        tm.push(
            e,
            e.v("__vms"),
            e.mb.as_(
                e.rec(
                    p("name", e.s("<init>")),
                    p("desc", e.s("()V")),
                    p("flags", e.int_of(PUBLIC)),
                    p("insns", default_init(e, j, e.s(OBJECT))),
                ),
                e.lower(e.v("vmethod_r_t")),
            ),
        ),
        e.let("__ims", e.list_new(e.rec(p("key", e.mb.types_constkey()), p("name", str_(e)), p("ty", ty(e))))),
        e.foreach(
            e.v("__om"),
            "__sm",
            e.seq(
                e.if_only(
                    e.not_(e.call_m(arg("methods"), "has", e.fld(sm, "name"))),
                    ret_m(e, tm.err_cve(e, loc(e), e.cat(e.s("java impl misses the method "), e.fld(sm, "name")))),
                ),
                e.let("__me", e.call_m(arg("methods"), "get", e.fld(sm, "name"))),
                e.let("__mparams", acc(e, xx(e), e.fld(sm, "ty"), "vfn_m", "params")),
                e.if_only(
                    e.not_(e.eq(e.fld(e.fld(e.v("__me"), "params"), "len"), e.fld(e.v("__mparams"), "len"))),
                    ret_m(
                        e,
                        tm.err_cve(
                            e,
                            loc(e),
                            e.cat(e.s("java impl method "), e.fld(sm, "name"), e.s(" names a parameter per argument")),
                        ),
                    ),
                ),
                e.let("__mps", e.list_new(str_(e), e.s("inner"))),
                e.foreach(e.fld(e.v("__me"), "params"), "__pn", tm.push(e, e.v("__mps"), e.v("__pn"))),
                e.let("__ptys", e.list_new(ty(e), arg("inner"))),
                e.foreach(e.v("__mparams"), "__pt", tm.push(e, e.v("__ptys"), e.v("__pt"))),
                e.let("__mid", tm.fresh_unique(e)),
                e.let("__mname", e.cat(arg("name"), e.s("_"), e.fld(sm, "name"))),
                e.let("__mcell", tm.cell_new(e, "vcell", e.v("__mid"), e.v("__mname"))),
                e.let(
                    "__mty",
                    _fn_type(
                        e,
                        e.v("__ptys"),
                        acc(e, xx(e), e.fld(sm, "ty"), "vfn_m", "ret"),
                        acc(e, xx(e), e.fld(sm, "ty"), "vfn_m", "throws"),
                    ),
                ),
                # the method compiled now, into its cell (its errors are its first use's)
                *tm.dep_compile(
                    e,
                    DEP,
                    lambda f_: {
                        "id": e.v("__mid"),
                        "name": e.v("__mname"),
                        "params": e.v("__mps"),
                        "ty": e.v("__mty"),
                        "body": e.fld(e.v("__me"), "body"),
                        "cell": e.v("__mcell"),
                    }[f_],
                    lambda errs: e.seq(e.call_m(e.v("__mcell"), "set_errs", errs), e.seq()),
                ),
                tm.push(e, e.v("__uses"), mk(e, "vdepuse", p("cell", e.v("__mcell")), p("loc", loc(e)))),
                tm.push(
                    e,
                    e.v("__ims"),
                    e.rec(p("key", e.fld(sm, "key")), p("name", e.fld(sm, "name")), p("ty", e.v("__mty"))),
                ),
                # the class method: this.inner, the parameters, invokestatic the dependency, return
                e.let("__ins", insts_new(e)),
                tm.push(e, e.v("__ins"), j.local("aload", e.int_of(0))),
                tm.push(e, e.v("__ins"), j.field("getfield", e.v("__sym"), e.s("inner"), e.v("__idesc"))),
                e.let("__slot", e.rec(p("v", e.int_of(1)))),
                e.foreach(
                    e.v("__mparams"),
                    "__pt",
                    e.seq(
                        tm.push(
                            e,
                            e.v("__ins"),
                            j.insn(
                                "local",
                                opcode=hf_rec(e, "h_load_op", p("xx", xx(e)), p("ty", e.v("__pt"))),
                                index=e.fld(e.v("__slot"), "v"),
                            ),
                        ),
                        e.mb.set(
                            e.fld(e.v("__slot"), "v"),
                            e.mb.operator_add(e.fld(e.v("__slot"), "v"), width_of(e, xx(e), e.v("__pt"))),
                        ),
                    ),
                ),
                tm.push(
                    e,
                    e.v("__ins"),
                    j.invoke(
                        "invokestatic",
                        tm.sym_of(e, e.v("__mname"), e.v("__mid"), "$"),
                        e.s("call"),
                        desc_of(e, xx(e), e.v("__mty")),
                    ),
                ),
                tm.push(
                    e,
                    e.v("__ins"),
                    j.insn(
                        "op",
                        opcode=hf_rec(
                            e, "h_return_op", p("xx", xx(e)), p("ty", acc(e, xx(e), e.fld(sm, "ty"), "vfn_m", "ret"))
                        ),
                    ),
                ),
                tm.push(
                    e,
                    e.v("__vms"),
                    e.mb.as_(
                        e.rec(
                            p("name", e.fld(sm, "name")),
                            p("desc", desc_of(e, xx(e), e.fld(sm, "ty"))),
                            p("flags", e.int_of(PUBLIC)),
                            p("insns", e.v("__ins")),
                        ),
                        e.lower(e.v("vmethod_r_t")),
                    ),
                ),
            ),
        ),
        e.let(
            "__unit",
            unit_of(
                e,
                j,
                e.v("__sym"),
                e.mb.as_(
                    e.rec(
                        p("name", e.v("__sym")),
                        p("super_name", e.s(OBJECT)),
                        p("interfaces", e.list_new(str_(e), e.call_m(e.v("__oo"), "name", e.tup()))),
                        p("flags", e.int_of(PUBLIC | ACCESS["super"])),
                        p(
                            "fields",
                            e.list_new(
                                e.lower(e.v("vfield_r_t")),
                                e.mb.as_(
                                    e.rec(
                                        p("name", e.s("inner")), p("desc", e.v("__idesc")), p("flags", e.int_of(PUBLIC))
                                    ),
                                    e.lower(e.v("vfield_r_t")),
                                ),
                            ),
                        ),
                        p("methods", e.v("__vms")),
                    ),
                    e.lower(e.v("vclass_r_t")),
                ),
                needs_of(e, e.v("__uses")),
            ),
        ),
        _ret_type(
            e,
            mk(
                e,
                "vt_impl",
                p("id", e.v("__id")),
                p("sym", e.v("__sym")),
                p("name", arg("name")),
                p("object", arg("object")),
                p("inner", arg("inner")),
                p("methods", e.v("__ims")),
                p("unit", e.v("__unit")),
            ),
        ),
    )


# --- the builder's methods ---


def mod_methods(e, x, j):
    L = Lib(e, "java_mod", "java")
    accessor(e, x, "vmod", "xx", e.call(e.mb.types_option(), e.types_expr_context()))
    x.append(
        e.method_impl(
            e.v("vmod"),
            "set_xx",
            e.types_expr_context(),
            e.option_type_none(),
            e.mb.opt_none_type(),
            e.stage(e.mb.set(in_(e, "xx"), e.opt_some(e.types_expr_context(), e.v("arg")))),
        )
    )
    method(
        e,
        x,
        "vmod",
        "fresh_local",
        j.int,
        j.int,
        e.seq(
            e.let("n", in_(e, "locals")),
            e.mb.set(in_(e, "locals"), e.mb.operator_add(e.v("n"), e.v("arg"))),
            e.ret(e.v("n")),
        ),
    )
    method(
        e,
        x,
        "vmod",
        "label_fresh",
        e.tup(),
        j.int,
        e.seq(e.let("n", in_(e, "n")), e.incr(in_(e, "n")), e.ret(e.v("n"))),
    )
    method(
        e,
        x,
        "vmod",
        "label_of",
        e.types_jump_key(),
        j.int,
        body(
            e,
            e.foreach(
                in_(e, "labels"),
                "l",
                e.if_only(e.eq(e.fld(e.v("l"), "key"), e.v("arg")), ret_m(e, e.fld(e.v("l"), "label"))),
            ),
            e.let("n", in_(e, "n")),
            e.incr(in_(e, "n")),
            tm.push(
                e,
                in_(e, "labels"),
                e.mb.as_(e.rec(p("key", e.v("arg")), p("label", e.v("n"))), e.lower(e.v("vlabel_r_t"))),
            ),
            e.ret(e.v("n")),
        ),
    )
    # the local carrying a block's value into its landing (allocated at the first exit or landing naming it)
    method(
        e,
        x,
        "vmod",
        "exit_local",
        e.tup(e.types_jump_key(), j.int),
        j.int,
        body(
            e,
            e.foreach(
                in_(e, "exits"),
                "s",
                e.if_only(e.eq(e.fld(e.v("s"), "key"), L.argn(0)), ret_m(e, e.fld(e.v("s"), "index"))),
            ),
            e.let("n", in_(e, "locals")),
            e.mb.set(in_(e, "locals"), e.mb.operator_add(e.v("n"), L.argn(1))),
            tm.push(
                e,
                in_(e, "exits"),
                e.mb.as_(e.rec(p("key", L.argn(0)), p("index", e.v("n"))), e.lower(e.v("vslot_r_t"))),
            ),
            e.ret(e.v("n")),
        ),
    )
    # the local holding a landing's exception
    method(
        e,
        x,
        "vmod",
        "exc_local",
        e.types_jump_key(),
        j.int,
        body(
            e,
            e.foreach(
                in_(e, "excs"),
                "s",
                e.if_only(e.eq(e.fld(e.v("s"), "key"), e.v("arg")), ret_m(e, e.fld(e.v("s"), "index"))),
            ),
            e.let("n", in_(e, "locals")),
            e.incr(in_(e, "locals")),
            tm.push(
                e,
                in_(e, "excs"),
                e.mb.as_(e.rec(p("key", e.v("arg")), p("index", e.v("n"))), e.lower(e.v("vslot_r_t"))),
            ),
            e.ret(e.v("n")),
        ),
    )
    # a declared type's class among this builder's units, once
    method(
        e,
        x,
        "vmod",
        "use_unit",
        t(e, "vunit"),
        e.tup(),
        body(
            e,
            e.foreach(
                in_(e, "tunits"),
                "u",
                e.if_only(
                    e.eq(e.call_m(e.v("u"), "sym", e.tup()), e.call_m(e.v("arg"), "sym", e.tup())), ret_m(e, e.tup())
                ),
            ),
            tm.push(e, in_(e, "tunits"), e.v("arg")),
            e.ret(e.tup()),
        ),
    )
    tm.use_cell_method(e, x, "vmod", "vcell", "vdepuse")
    tm.builder_child(e, x, "vmod", lambda id_: mod_new_stmts(e, id_))
    method(
        e,
        x,
        "vmod",
        "needs",
        e.tup(),
        t(e, "vneeds"),
        mk(
            e,
            "vneeds",
            p("id", in_(e, "id")),
            p("funcs", in_(e, "funcs")),
            p("tunits", in_(e, "tunits")),
            p("uses", in_(e, "uses")),
        ),
    )
    params_t = e.list_type(e.v("vparam_r_t"))
    # `context({params, exc, base})`: the expression context a body compiles in: the parameters bound to the first
    # locals (from `base`: 0 for a static method), the builder as the target, the function's exception type
    method(
        e,
        x,
        "vmod",
        "context",
        e.rec(
            p("params", params_t), p("exc", e.call(e.mb.types_option(), ty(e))), p("base", j.int), p("loc", loc_t(e))
        ),
        e.call(e.mb.types_eresult(), e.types_expr_context()),
        body(
            e,
            e.let("vx", e.call(e.eval_builtin("eval_context"), e.tup())),
            e.let("tgt", e.mb.as_(mk(e, "vtarget", p("mod", outer(e))), e.mb.eval_target())),
            e.let(
                "pctx",
                e.call(
                    e.eval_builtin("expr_context"),
                    e.rec(
                        p(
                            "scope",
                            e.call(
                                e.eval_builtin("scope"),
                                e.rec(
                                    p("vx", e.v("vx")),
                                    p("entries", e.map_new(e.mb.types_constkey(), e.mb.eval_binding())),
                                ),
                            ),
                        ),
                        p("target", e.v("tgt")),
                        p("vx", e.v("vx")),
                        p("exception_type", a(e, "exc")),
                    ),
                ),
            ),
            e.let("entries", e.map_new(e.mb.types_constkey(), e.mb.eval_binding())),
            e.let("slot", e.rec(p("v", a(e, "base")))),
            tm.gather_let(e, "__pac"),
            e.foreach(
                a(e, "params"),
                "pn",
                e.mb.labeled(
                    "__pab",
                    e.seq(
                        e.let("pib", lookup(e, e.v("pctx"), e.fld(e.v("pn"), "ty"), e.mb.eval_aspect_initial_bind())),
                        e.if_only(
                            e.not_(e.fld(e.v("pib"), "is_some")),
                            tm.fail_collect(e, "__pac", e.mb.return_label("__pab"))(
                                e.cat(e.s("java: "), ty_desc(e, e.fld(e.v("pn"), "ty")), e.s(" cannot be a parameter"))
                            ),
                        ),
                        e.let("pindex", e.fld(e.v("slot"), "v")),
                        e.mb.set(
                            e.fld(e.v("slot"), "v"),
                            e.mb.operator_add(
                                e.fld(e.v("slot"), "v"), width_of(e, e.v("pctx"), e.fld(e.v("pn"), "ty"))
                            ),
                        ),
                        e.call_m(
                            e.v("entries"),
                            "put",
                            e.tup(
                                e.fld(e.v("pn"), "name"),
                                tm.unwrap_or(
                                    e,
                                    tm.bim(
                                        e,
                                        e.mb.eval_aspect_initial_bind(),
                                        "initial_bind",
                                        e.fld(e.v("pib"), "value"),
                                        e.rec(
                                            p("xx", e.v("pctx")),
                                            p("loc", a(e, "loc")),
                                            p(
                                                "slot",
                                                mk(
                                                    e,
                                                    "vbinding",
                                                    p("index", e.v("pindex")),
                                                    p("ty", e.fld(e.v("pn"), "ty")),
                                                ),
                                            ),
                                        ),
                                    ),
                                    tm.fail_collect(e, "__pac", e.mb.return_label("__pab")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            tm.fail_gathered(e, "__pac", tm.fail_er(e, e.types_expr_context(), a(e, "loc"))),
            e.mb.set(in_(e, "locals"), e.fld(e.v("slot"), "v")),
            e.let(
                "sc", e.call(e.eval_builtin("scope_nested"), e.rec(p("xx", e.v("pctx")), p("entries", e.v("entries"))))
            ),
            e.ret(
                e.eresult_ok(
                    e.types_expr_context(),
                    e.call(
                        e.eval_builtin("expr_context"),
                        e.rec(
                            p("scope", e.v("sc")),
                            p("target", e.v("tgt")),
                            p("vx", e.v("vx")),
                            p("exception_type", a(e, "exc")),
                        ),
                    ),
                )
            ),
        ),
    )
    method(
        e,
        x,
        "vmod",
        "lower",
        e.rec(
            p("params", params_t),
            p("exc", e.call(e.mb.types_option(), ty(e))),
            p("base", j.int),
            p("body", e.mb.types_expr()),
        ),
        er_cve_t(e),
        body(
            e,
            e.let(
                "ctx",
                tm.unwrap_m(
                    e,
                    e.call_m(
                        outer(e),
                        "context",
                        e.rec(
                            p("params", a(e, "params")),
                            p("exc", a(e, "exc")),
                            p("base", a(e, "base")),
                            p("loc", e.call(e.eval_builtin("expr_loc"), a(e, "body"))),
                        ),
                    ),
                    cve_t(e),
                ),
            ),
            e.let(
                "r",
                tm.unwrap_cve_m(
                    e, e.call(e.mb.eval_const_eval_function(), e.rec(p("xx", e.v("ctx")), p("staged", a(e, "body"))))
                ),
            ),
            tm.fn_result_check(
                e,
                e.v("ctx"),
                e.call(e.eval_builtin("expr_loc"), a(e, "body")),
                e.v("r"),
                lambda errs: ret_m(e, e.eresult_errs(cve_t(e), errs)),
            ),
            e.ret(ok_cve(e, e.v("r"))),
        ),
    )
    method(
        e,
        x,
        "vmod",
        "typed_params",
        e.rec(p("params", e.list_type(str_(e))), p("ty", ty(e))),
        params_t,
        e.seq(
            e.let("mxx", in_(e, "xx", "value")),
            e.let("ptys", acc(e, e.v("mxx"), a(e, "ty"), "vfn_m", "params")),
            e.let("ps", e.list_new(e.lower(e.v("vparam_r_t")))),
            e.let("pi", e.rec(p("v", e.int_of(0)))),
            e.foreach(
                a(e, "params"),
                "pn",
                e.seq(
                    tm.push(
                        e,
                        e.v("ps"),
                        e.mb.as_(
                            e.rec(p("name", e.v("pn")), p("ty", e.call_m(e.v("ptys"), "get", e.fld(e.v("pi"), "v")))),
                            e.lower(e.v("vparam_r_t")),
                        ),
                    ),
                    e.incr(e.fld(e.v("pi"), "v")),
                ),
            ),
            e.ret(e.v("ps")),
        ),
    )
    # `func_at({sym, name, params, ty, body})`: the function compiled from its staged body into the class `sym`
    # (a static `call`), a unit of this builder
    method(
        e,
        x,
        "vmod",
        "func_at",
        e.rec(
            p("sym", str_(e)),
            p("name", str_(e)),
            p("params", e.list_type(str_(e))),
            p("ty", ty(e)),
            p("body", e.mb.types_expr()),
        ),
        er_str_t(e),
        body(
            e,
            e.let("floc", e.call(e.eval_builtin("expr_loc"), a(e, "body"))),
            e.let("mxx", in_(e, "xx", "value")),
            e.let("ps", e.call_m(outer(e), "typed_params", e.rec(p("params", a(e, "params")), p("ty", a(e, "ty"))))),
            e.let(
                "r",
                tm.unwrap_m(
                    e,
                    e.call_m(
                        outer(e),
                        "lower",
                        e.rec(
                            p("params", e.v("ps")),
                            p("exc", acc(e, e.v("mxx"), a(e, "ty"), "vfn_m", "throws")),
                            p("base", e.int_of(0)),
                            p("body", a(e, "body")),
                        ),
                    ),
                    str_(e),
                ),
            ),
            e.let("ret", acc(e, e.v("mxx"), a(e, "ty"), "vfn_m", "ret")),
            e.let("out", insts_new(e)),
            e.let(
                "returns",
                tm.and_b(e, e.not_(cve_ended(e, e.v("r"))), e.not_(has(e, e.v("mxx"), e.v("ret"), "vvoid_m"))),
            ),
            e.if_only(e.not_(e.v("returns")), append_code(e, e.v("out"), cve_code(e, e.v("r")))),
            e.if_only(
                tm.and_b(e, e.not_(cve_ended(e, e.v("r"))), has(e, e.v("mxx"), e.v("ret"), "vvoid_m")),
                e.seq(
                    e.if_only(
                        cve_has(e, e.v("r")),
                        ret_m(
                            e,
                            e.eresult_err(
                                str_(e),
                                e.v("floc"),
                                e.cat(e.s("function "), a(e, "name"), e.s(" returns void but its body yields a value")),
                            ),
                        ),
                    ),
                    tm.push(e, e.v("out"), j.op("return")),
                ),
            ),
            e.if_only(
                tm.and_b(e, e.v("returns"), e.not_(cve_has(e, e.v("r")))),
                ret_m(
                    e,
                    e.eresult_err(
                        str_(e),
                        e.v("floc"),
                        e.cat(e.s("function "), a(e, "name"), e.s(" returns a value but its body yields none")),
                    ),
                ),
            ),
            e.if_only(
                e.v("returns"),
                e.match_er(
                    cast_value(e, e.v("mxx"), e.v("floc"), e.v("ret"), e.v("r")),
                    "__r",
                    e.seq(
                        append_code(e, e.v("out"), cve_code(e, e.v("__r"))),
                        e.foreach(
                            hf_rec(
                                e,
                                "h_load",
                                p("xx", e.v("mxx")),
                                p("v", reinterpret(e, tm.cve_value(e, e.v("__r")), "vval")),
                            ),
                            "__li",
                            tm.push(e, e.v("out"), e.v("__li")),
                        ),
                        tm.push(
                            e,
                            e.v("out"),
                            j.insn("op", opcode=hf_rec(e, "h_return_op", p("xx", e.v("mxx")), p("ty", e.v("ret")))),
                        ),
                    ),
                    ret_m(e, e.eresult_errs(str_(e), e.v("__r"))),
                ),
            ),
            tm.push(
                e,
                in_(e, "funcs"),
                unit_of(
                    e,
                    j,
                    a(e, "sym"),
                    e.mb.as_(
                        e.rec(
                            p("name", a(e, "sym")),
                            p("super_name", e.s(OBJECT)),
                            p("interfaces", e.list_new(str_(e))),
                            p("flags", e.int_of(PUBLIC | ACCESS["super"])),
                            p("fields", e.list_new(e.lower(e.v("vfield_r_t")))),
                            p(
                                "methods",
                                e.list_new(
                                    e.lower(e.v("vmethod_r_t")),
                                    e.mb.as_(
                                        e.rec(
                                            p("name", e.s("call")),
                                            p("desc", desc_of(e, e.v("mxx"), a(e, "ty"))),
                                            p("flags", e.int_of(PUBLIC | STATIC)),
                                            p("insns", e.v("out")),
                                        ),
                                        e.lower(e.v("vmethod_r_t")),
                                    ),
                                ),
                            ),
                        ),
                        e.lower(e.v("vclass_r_t")),
                    ),
                    e.call_m(outer(e), "needs", e.tup()),
                ),
            ),
            e.ret(e.eresult_ok(str_(e), a(e, "sym"))),
        ),
    )
    # `run(body)`: the application's `main`: the body compiled (its `args` in local 0) into the class `Main`
    x.append(
        e.method_impl(
            e.v("vmod"),
            "run",
            e.mb.types_expr(),
            e.option_type_some(er_cve_t(e)),
            e.mb.opt_none_type(),
            e.stage(
                body(
                    e,
                    e.let(
                        "r",
                        tm.unwrap_cve_m(
                            e,
                            e.call_m(
                                outer(e),
                                "lower",
                                e.rec(
                                    p("params", e.list_new(e.lower(e.v("vparam_r_t")))),
                                    p("exc", e.opt_none(ty(e))),
                                    p("base", e.int_of(1)),
                                    p("body", e.v("arg")),
                                ),
                            ),
                        ),
                    ),
                    e.let("out", insts_new(e)),
                    append_code(e, e.v("out"), cve_code(e, e.v("r"))),
                    e.if_only(e.not_(cve_ended(e, e.v("r"))), tm.push(e, e.v("out"), j.op("return"))),
                    tm.push(
                        e,
                        in_(e, "funcs"),
                        unit_of(
                            e,
                            j,
                            e.s("Main"),
                            e.mb.as_(
                                e.rec(
                                    p("name", e.s("Main")),
                                    p("super_name", e.s(OBJECT)),
                                    p("interfaces", e.list_new(str_(e))),
                                    p("flags", e.int_of(PUBLIC | ACCESS["super"])),
                                    p("fields", e.list_new(e.lower(e.v("vfield_r_t")))),
                                    p(
                                        "methods",
                                        e.list_new(
                                            e.lower(e.v("vmethod_r_t")),
                                            e.mb.as_(
                                                e.rec(
                                                    p("name", e.s("main")),
                                                    p("desc", e.s("([Ljava/lang/String;)V")),
                                                    p("flags", e.int_of(PUBLIC | STATIC)),
                                                    p("insns", e.v("out")),
                                                ),
                                                e.lower(e.v("vmethod_r_t")),
                                            ),
                                        ),
                                    ),
                                ),
                                e.lower(e.v("vclass_r_t")),
                            ),
                            e.call_m(outer(e), "needs", e.tup()),
                        ),
                    ),
                    e.ret(ok_cve(e, e.v("r"))),
                )
            ),
        )
    )
    # `app(())`: the classes reachable from this builder's units, with the runtime's, as a jar app
    app_t = e.mb.builtin("types", "app")
    method(
        e,
        x,
        "vmod",
        "app",
        e.tup(),
        e.call(e.mb.types_eresult(), app_t),
        body(
            e,
            *tm.render_gather(e, "vneeds", "vunit", app_t),
            e.let("entries", e.list_new(e.lower(e.fld(e.v("jar"), "entry_type")))),
            e.foreach(
                e.v("units"),
                "u",
                tm.push(
                    e,
                    e.v("entries"),
                    e.call(
                        e.lower(e.fld(e.v("jar"), "class_entry")),
                        e.tup(e.call_m(e.v("u"), "sym", e.tup()), e.call_m(e.v("u"), "bytes", e.tup())),
                    ),
                ),
            ),
            e.foreach(
                hf(e, "h_runtime_units", e.tup()),
                "u",
                tm.push(
                    e,
                    e.v("entries"),
                    e.call(
                        e.lower(e.fld(e.v("jar"), "class_entry")),
                        e.tup(e.call_m(e.v("u"), "sym", e.tup()), e.call_m(e.v("u"), "bytes", e.tup())),
                    ),
                ),
            ),
            e.ret(
                e.eresult_ok(
                    app_t,
                    e.mb.try_catch_finally(
                        e.call(
                            e.lower(e.fld(e.v("jar"), "app")),
                            e.mb.as_(
                                e.rec(p("main_class", e.s("Main")), p("entries", e.v("entries"))),
                                e.lower(e.fld(e.v("jar"), "args_type")),
                            ),
                        ),
                        (
                            "__err",
                            e.lower(e.fld(e.v("cf"), "error_type")),
                            e.mb.panic(
                                e.cat(
                                    e.s("java: the jar failed to encode: "),
                                    e.call(e.lower(e.fld(e.v("ibd"), "error", "text")), e.v("__err")),
                                )
                            ),
                        ),
                        None,
                    ),
                )
            ),
        ),
    )


def module(e):
    x = []
    x.append(e.let("values", e.import_local("values", values.FILE)))
    bind_value_aspects(e, x)
    x.append(e.let("errs", e.import_local("errs", errs.FILE)))
    x.append(e.let("cf", e.import_local("cf", cf_mod.FILE)))
    x.append(e.let("asm", e.import_local("asm", asm_mod.FILE)))
    x.append(e.let("jar", e.import_local("jar", jar_mod.FILE)))
    x.append(e.let("ibd", e.import_local("ibd", "inarybay-dynamic.atz")))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    L = Lib(e, "java", "java")
    j = J(e, L)
    records(e, L, j, x)
    # the record types, bound for bodies (`<name>_r_t`)
    for name in ["vfield", "vmethod", "vclass", "vslot", "vlabel", "vparam"]:
        x.append(e.let(name + "_r_t", L.T(name)))
    objects(e, L, j, x)
    x.append(e.let("target_obj_t", t(e, "vtarget")))  # the target's type, named for target_mb's shared helpers
    host_functions(e, L, j, x)
    types_x(e, x, j)
    decls_x(e, x, j)
    target_impl(e, x, j)
    mod_methods(e, x, j)
    definition_fns(e, x, j)
    x.append(e.let("java_b", e.def_func(e.v("d"), "java")))
    x.append(
        e.func_impl(
            e.v("java_b"),
            e.tup(),
            e.option_type_some(t(e, "vmod")),
            e.mb.opt_none_type(),
            e.stage(e.seq(*mod_new_stmts(e, tm.fresh_unique(e)), e.ret(e.v("m")))),
        )
    )
    x.append(e.finish(e.v("d")))
    defs = [p("new", e.fld(e.v("java_b"), "func")), p("mod_t", t(e, "vmod"))]
    for _, obj in TYPE_EXPORTS:
        defs.append(p(obj + "_new", e.fld(e.v(obj), "new")))
    for obj in ["vthrow", "vpanic"]:
        defs.append(p(obj + "_new", e.fld(e.v(obj), "new")))
    for kind in DEF_KINDS:
        defs.append(p(kind, e.fld(e.v(kind + "_b"), "func")))
    for name in DEP_FNS:
        defs.append(p("c_" + name, e.v("c_" + name)))
    x.append(e.ret(e.rec(*defs)))

    # the host-facing level: the types instantiated, the module object
    y = []
    y.append(e.let("k", e.lower(e.mb.seq(x))))
    exported = []
    for name, obj in TYPE_EXPORTS:
        exported.append(name)
        y.append(e.let(name, e.mb.as_(e.call(e.fld(e.v("k"), obj + "_new"), e.tup()), ty(e))))
    for name, obj in [("throw", "vthrow"), ("panic", "vpanic")]:
        exported.append(name)
        y.append(e.let(name, tm.lower_wrap(e, e.call(e.fld(e.v("k"), obj + "_new"), e.tup()))))
    for kind in DEF_KINDS:
        exported.append(kind)
        y.append(e.let(kind, e.fld(e.v("k"), kind)))
    for name in DEP_FNS:
        exported.append(name)
        y.append(e.let(name, e.fld(e.v("k"), "c_" + name)))
    y.append(e.let("d", e.define()))
    y.append(e.option_type_let())
    y.append(e.let("mod_o", e.def_object(e.v("d"), "java module")))
    y.append(e.object_impl(e.v("mod_o"), e.rec(p("m", e.fld(e.v("k"), "mod_t")))))
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "run",
            e.mb.types_expr(),
            e.option_type_some(er_cve_t(e)),
            e.mb.opt_none_type(),
            e.stage(e.call_m(in_(e, "m"), "run", e.v("arg"))),
        )
    )
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "app",
            e.tup(),
            e.option_type_some(e.call(e.mb.types_eresult(), e.mb.builtin("types", "app"))),
            e.mb.opt_none_type(),
            e.stage(e.call_m(in_(e, "m"), "app", e.tup())),
        )
    )
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "m",
            e.tup(),
            e.option_type_some(e.fld(e.v("k"), "mod_t")),
            e.mb.opt_none_type(),
            e.stage(in_(e, "m")),
        )
    )
    y.append(e.let("java_b", e.def_func(e.v("d"), "java")))
    y.append(
        e.func_impl(
            e.v("java_b"),
            e.tup(),
            e.option_type_some(e.fld(e.v("mod_o"), "type")),
            e.mb.opt_none_type(),
            e.stage(mk_arg(e, "mod_o", e.rec(p("m", e.call(e.fld(e.lower_v("k"), "new"), e.tup()))))),
        )
    )
    y.append(e.finish(e.v("d")))
    ydefs = [p("new", e.fld(e.v("java_b"), "func")), p("mod_t", e.fld(e.v("mod_o"), "type"))]
    for name in exported:
        ydefs.append(p(name, e.v(name)))
    y.append(e.ret(e.rec(*ydefs)))

    top = [e.let("k", e.lower(e.mb.seq(y)))]
    exports = [p(name, e.fld(e.v("k"), name)) for name in ["new", "mod_t"] + exported]
    top.append(e.ret(e.rec(*exports)))
    return top
