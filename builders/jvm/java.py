"""java.atz: the java target: an output target compiling to JVM class files through jvm-asm.atz, packed as an
executable jar (jvm-jar.atz). Structured as js-es2020.atz: every value has one JVM type, declarations are the
target's own classes, function dependencies are static methods in classes of their own, and the application
gathers the classes it reaches (docs/java-target.md).

Types: `byte`, `short`, `char`, `int`, `long`, `float`, `double`, `bool`, `string`, `unit`, `void` (java_types.py),
`fn{params, ret}` / `fn_throws{params, ret, throws}` (method handles), `array{elem}`. Declarations (java_decls.py):
`record{fields}`, `record_declare{name}` / `record_impl{rec, fields}` (a final class with a named public field per
key, a canonical constructor, `equals`/`hashCode`/`toString` through `ObjectMethods`), `exception_declare{name}` /
`exception_impl{exc, fields}` (the same extending `java/lang/Exception`), `tagged_declare{name}` / `tagged_impl{ty,
variants}` and `variant{ty, key}` (an abstract class with a final subclass per variant holding `value`: unions and
options), `object{name}` / `members{object, methods, fields}` (an interface) and `method_ref{object, name}`,
`impl{name, object, inner, methods}` / `impl_new{ty}` (an implementation class over an `inner` field, each method an
instance method), `host_class{name}` / `host_interface{name}` (JDK types whose `members` declares methods and
instance fields) and `host_new{cls, params}` (a JDK constructor), `static_fn{owner, name, ty}` (a static method of a
class), `static_iface_fn{owner, name, ty}` (a static method declared on an interface: its `invokestatic` and method
handle hold an `InterfaceMethodref`) and `static_field{owner, name, ty}` (JDK statics), `func_declare{name, params, ty}` / `func_impl{dep, body}` (a function dependency, a static
method packed into a holder class), `array_new`, `null_of`, `is`, `cast`, `throw` and `panic`.

`java.new(())` -> a module `m`: `m.run(staged)` compiles the body as the application's `main`; `m.app(())` gathers the
units the body reaches (transitively through the dependencies and declared types it uses), packs the function methods
into holder classes, assembles every class and yields the `builtins.app` of the jar (docs/java-target.md)."""

from .. import target_mb as tm
from ..compress import zip_read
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
    EXCEPTION,
    J,
    OBJECT,
    POOL_PACK,
    SORT_REF,
    TARGET,
    append_code,
    class_of,
    ctor_desc,
    ctor_insns,
    cv_of_val,
    desc_of,
    empty_needs,
    exc_classes,
    fn_type_of,
    hf,
    hf_rec,
    host_functions,
    insts_new,
    is_throwable,
    mdesc_of,
    mod_new_stmts,
    objects,
    records,
    ret_type,
    ret_wrapper,
    sort_of,
    staged_const,
    store_into,
    unit_of,
    vclass_rec,
    vmethod_rec,
    width_of,
)
from .java_decls import decls_x, record_unit, tagged_unit, variant_units
from .java_hooks import target_impl
from .java_jar import JAR_KINDS, fat_jar_stmts, jar_fns, jar_objects, jar_rec_t, jar_x
from .java_types import NUMERIC, array_t, string_t, types_x

FILE = "java.atz"
PUBLIC = ACCESS["public"]
STATIC = ACCESS["static"]
DEF_KINDS = [
    "fn",
    "fn_throws",
    "record",
    "record_declare",
    "record_impl",
    "exception_declare",
    "exception_impl",
    "tagged_declare",
    "tagged_impl",
    "variant",
    "object",
    "host_class",
    "host_interface",
    "host_new",
    "members",
    "method_ref",
    "impl",
    "impl_new",
    "static_fn",
    "static_iface_fn",
    "static_field",
    "array",
    "array_new",
    "null_of",
    "is",
    "cast",
]
DEP_FNS = ["func_declare", "func_impl"]
HOST_FNS = ["jar"]
# zip-read's error type and text, exported for the callers of `jar` (a malformed archive throws it)
JAR_ERROR = [("jar_error", ("error", "type")), ("jar_error_text", ("error", "text"))]
TYPE_EXPORTS = [(d, obj) for obj, d, *_ in NUMERIC] + [
    ("bool", "vt_bool"),
    ("string", "vt_string"),
    ("void", "vt_void"),
    ("unit", "vt_unit"),
]


def _canonical(e, keyed, label):
    """Statements binding `keys` (canonical order) and `elems` over the host map `keyed` (constkey -> type), `descs`,
    the elements' descriptors, `names`, the keys' field names, and `ctor`, the canonical constructor's descriptor."""
    return [
        e.let("__ks", e.list_new(e.mb.types_constkey())),
        e.foreach(keyed, "__en", tm.push(e, e.v("__ks"), e.fld(e.v("__en"), "key"))),
        e.let("keys", e.call(e.eval_builtin("constkeys_canonical"), e.v("__ks"))),
        e.let("elems", e.list_new(ty(e))),
        e.let("descs", e.list_new(str_(e))),
        e.let("names", e.list_new(str_(e))),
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
                e.if_only(
                    has(e, xx(e), e.v("__t"), "vvoid_m"),
                    ret_m(e, tm.err_cve(e, loc(e), label + ": void is not a member type")),
                ),
                tm.push(e, e.v("elems"), e.v("__t")),
                tm.push(e, e.v("descs"), desc_of(e, xx(e), e.v("__t"))),
                tm.push(e, e.v("names"), hf(e, "h_field_name", e.v("__k"))),
            ),
        ),
        e.let("ctor", ctor_desc(e, e.v("descs"))),
    ]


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
        ),
        e.if_only(
            has(e, xx(e), e.v("__pt"), "vvoid_m"),
            ret_m(e, tm.err_cve(e, loc(e), "java fn: void is not a parameter type")),
        ),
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
            *(
                [
                    e.if_only(
                        e.not_(is_throwable(e, xx(e), arg("throws"))),
                        ret_m(e, tm.err_cve(e, loc(e), "java fn_throws: throws must be a class or exception type")),
                    )
                ]
                if with_throws
                else []
            ),
            ret_m(
                e,
                ok_cve(
                    e,
                    staged_const(
                        e,
                        e.lower(
                            fn_type_of(
                                e,
                                xx(e),
                                arg("params"),
                                arg("ret"),
                                e.opt_some(ty(e), arg("throws")) if with_throws else e.opt_none(ty(e)),
                            )
                        ),
                    ),
                ),
            ),
        )
    # records and exceptions
    define(
        "record",
        ("keyed", "type"),
        *_canonical(e, e.v("df"), "java record"),
        e.let("__id", tm.fresh_unique(e)),
        e.let("__sym", tm.sym_of(e, e.s("R"), e.v("__id"), "$")),
        ret_type(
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
                p("names", e.v("names")),
                p("super_name", e.s(OBJECT)),
                p("ctor", e.v("ctor")),
                p(
                    "unit",
                    e.opt_some(
                        lt(e, "vunit"),
                        record_unit(e, j, e.v("__sym"), OBJECT, e.v("names"), e.v("elems"), e.v("descs")),
                    ),
                ),
            ),
        ),
    )
    for kind, super_name, what in [("record", OBJECT, "rec"), ("exception", EXCEPTION, "exc")]:
        define(
            kind + "_declare",
            ("rec", [("name", "str")]),
            e.let("__id", tm.fresh_unique(e)),
            ret_type(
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
                    p("names", e.list_new(str_(e))),
                    p("super_name", e.s(super_name)),
                    p("ctor", e.s("()V")),
                    p("unit", e.opt_none(lt(e, "vunit"))),
                ),
            ),
        )
        define(
            kind + "_impl",
            ("rec", [(what, "type"), ("fields", ("keyed", "type"))]),
            e.if_only(
                e.not_(
                    tm.and_b(
                        e,
                        has(e, xx(e), arg(what), "vrec_m"),
                        e.eq(acc(e, xx(e), arg(what), "vrec_m", "super_name"), e.s(super_name)),
                    )
                ),
                ret_m(
                    e,
                    tm.err_cve(
                        e, loc(e), "java " + kind + "_impl: " + what + " must be a java." + kind + "_declare type"
                    ),
                ),
            ),
            *_canonical(e, arg("fields"), "java " + kind + "_impl"),
            e.let("__rt", reinterpret(e, arg(what), "vt_rec")),
            e.call_m(
                e.v("__rt"),
                "set_fields",
                e.rec(
                    p("keys", e.v("keys")),
                    p("elems", e.v("elems")),
                    p("names", e.v("names")),
                    p("ctor", e.v("ctor")),
                    p(
                        "unit",
                        record_unit(
                            e,
                            j,
                            e.call_m(e.v("__rt"), "sym", e.tup()),
                            super_name,
                            e.v("names"),
                            e.v("elems"),
                            e.v("descs"),
                        ),
                    ),
                ),
            ),
            ret_m(e, ok_cve(e, tm.cv_no(e, tm.code_none(e, loc(e))))),
        )
    # tagged unions
    define(
        "tagged_declare",
        ("rec", [("name", "str")]),
        e.let("__id", tm.fresh_unique(e)),
        ret_type(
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
                p("vunits", e.list_new(lt(e, "vunit"))),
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
                p("unit", tagged_unit(e, j, e.call_m(e.v("__tt"), "sym", e.tup()), e.v("keys"))),
                p("vunits", variant_units(e, j, e.call_m(e.v("__tt"), "sym", e.tup()), e.v("keys"), e.v("elems"))),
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
        ret_wrapper(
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
    member_t = e.rec(p("key", e.mb.types_constkey()), p("name", str_(e)), p("ty", ty(e)))
    for kind, host, itf in [("object", False, True), ("host_class", True, False), ("host_interface", True, True)]:
        define(
            kind,
            ("rec", [("name", "str")]),
            ret_type(
                e,
                mk(
                    e,
                    "vt_obj",
                    p("id", tm.fresh_unique(e)),
                    p("name", arg("name") if host else tm.sym_of(e, arg("name"), tm.fresh_unique(e), "$")),
                    p("host", e.mb.as_(e.b(host), tm.bool_t(e))),
                    p("itf", e.mb.as_(e.b(itf), tm.bool_t(e))),
                    p("methods", e.list_new(member_t)),
                    p("fields", e.list_new(member_t)),
                    p("unit", e.opt_none(lt(e, "vunit"))),
                ),
            ),
        )
    define(
        "members",
        ("rec", [("object", "type"), ("methods", ("map", "type")), ("fields", ("map", "type"))]),
        e.if_only(
            e.not_(has(e, xx(e), arg("object"), "vobj_m")),
            ret_m(e, tm.err_cve(e, loc(e), "java members: object must be a java.object or host type")),
        ),
        e.let("__oo", reinterpret(e, arg("object"), "vt_obj")),
        e.let("__ms", e.list_new(member_t)),
        e.let("__fs", e.list_new(member_t)),
        e.foreach(
            arg("fields"),
            "__fen",
            e.seq(
                e.if_only(
                    e.not_(e.call_m(e.v("__oo"), "host", e.tup())),
                    ret_m(e, tm.err_cve(e, loc(e), "java members: a java.object interface has no fields")),
                ),
                e.if_only(
                    e.not_(has(e, xx(e), e.fld(e.v("__fen"), "value"), "vtype_m")),
                    ret_m(e, tm.err_cve(e, loc(e), "java members: fields must be java types")),
                ),
                e.if_only(
                    has(e, xx(e), e.fld(e.v("__fen"), "value"), "vvoid_m"),
                    ret_m(e, tm.err_cve(e, loc(e), "java members: void is not a field type")),
                ),
                tm.push(
                    e,
                    e.v("__fs"),
                    e.rec(
                        p("key", e.mb.as_(e.fld(e.v("__fen"), "key"), e.mb.types_constkey())),
                        p("name", e.fld(e.v("__fen"), "key")),
                        p("ty", e.fld(e.v("__fen"), "value")),
                    ),
                ),
            ),
        ),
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
                    vmethod_rec(
                        e,
                        e.v("__mn"),
                        mdesc_of(e, xx(e), e.v("__mt")),
                        e.int_of(PUBLIC | ACCESS["abstract"]),
                        insts_new(e),
                        exc_classes(e, xx(e), acc(e, xx(e), e.v("__mt"), "vfn_m", "throws")),
                    ),
                ),
            ),
        ),
        e.call_m(
            e.v("__oo"),
            "set_members",
            e.rec(
                p("methods", e.v("__ms")),
                p("fields", e.v("__fs")),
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
                                "cls",
                                vclass_rec(
                                    e,
                                    e.call_m(e.v("__oo"), "name", e.tup()),
                                    e.s(OBJECT),
                                    e.list_new(str_(e)),
                                    e.int_of(PUBLIC | ACCESS["interface"] | ACCESS["abstract"]),
                                    e.list_new(e.lower(e.v("vfield_r_t"))),
                                    e.v("__vms"),
                                ),
                                empty_needs(e),
                                loc(e),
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
        ret_wrapper(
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
        ret_wrapper(e, mk(e, "vt_inew", p("ty", arg("ty")))),
    )
    define(
        "host_new",
        ("rec", [("cls", "type"), ("params", ("tuple", "type", ty(e)))]),
        e.if_only(
            e.not_(tm.and_b(e, has(e, xx(e), arg("cls"), "vobj_m"), acc(e, xx(e), arg("cls"), "vobj_m", "host"))),
            ret_m(e, tm.err_cve(e, loc(e), "java host_new: cls must be a java.host_class type")),
        ),
        e.foreach(arg("params"), "__pt", e.seq(*type_members())),
        ret_wrapper(e, mk(e, "vt_hnew", p("cls", arg("cls")), p("params", arg("params")))),
    )
    for kind, is_field, is_iface in [
        ("static_fn", False, False),
        ("static_iface_fn", False, True),
        ("static_field", True, False),
    ]:
        define(
            kind,
            ("rec", [("owner", "str"), ("name", "str"), ("ty", "type")]),
            e.if_only(
                e.not_(has(e, xx(e), arg("ty"), "vtype_m" if is_field else "vfn_m")),
                ret_m(
                    e,
                    tm.err_cve(
                        e, loc(e), "java " + kind + ": ty must be a java" + (" type" if is_field else ".fn type")
                    ),
                ),
            ),
            ret_wrapper(
                e,
                mk(
                    e,
                    "vstatic",
                    p("owner", arg("owner")),
                    p("name", arg("name")),
                    p("ty", arg("ty")),
                    p("is_field", e.mb.as_(e.b(is_field), tm.bool_t(e))),
                    p("is_iface", e.mb.as_(e.b(is_iface), tm.bool_t(e))),
                    p("unit", e.opt_none(lt(e, "vunit"))),
                ),
            ),
        )
    # arrays, nulls, instanceof and checkcast
    elem_ok = [
        e.if_only(
            e.not_(has(e, xx(e), arg("elem"), "vtype_m")),
            ret_m(e, tm.err_cve(e, loc(e), "java array: elem must be a java type")),
        ),
        e.if_only(
            has(e, xx(e), arg("elem"), "vvoid_m"),
            ret_m(e, tm.err_cve(e, loc(e), "java array: void is not an element type")),
        ),
    ]
    define(
        "array",
        ("rec", [("elem", "type")]),
        *elem_ok,
        ret_type(e, mk(e, "vt_array", p("elem", arg("elem")), p("desc", desc_of(e, xx(e), arg("elem"))))),
    )
    define(
        "array_new",
        ("rec", [("elem", "type")]),
        *elem_ok,
        ret_wrapper(e, mk(e, "vt_array_new", p("elem", arg("elem")), p("desc", desc_of(e, xx(e), arg("elem"))))),
    )

    def ref_ok(kind):
        return [
            e.if_only(
                e.not_(
                    tm.and_b(
                        e,
                        has(e, xx(e), arg("ty"), "vtype_m"),
                        e.eq(sort_of(e, xx(e), arg("ty")), e.int_of(SORT_REF)),
                    )
                ),
                ret_m(e, tm.err_cve(e, loc(e), "java " + kind + ": ty must be a java reference type")),
            )
        ]

    define(
        "null_of",
        ("rec", [("ty", "type")]),
        *ref_ok("null_of"),
        ret_m(e, ok_cve(e, cv_of_val(e, tm.code_none(e, loc(e)), arg("ty"), j.src("cnull")))),
    )
    for kind, obj in [("is", "vt_is"), ("cast", "vt_cast")]:
        define(kind, ("rec", [("ty", "type")]), *ref_ok(kind), ret_wrapper(e, mk(e, obj, p("ty", arg("ty")))))


def _fn_return(e, j, mxx, name, floc, ret, r, out, fail_msg, fail_errs):
    """Statements appending to `out` the end of a function body whose result is `r` (the body's code value) and
    whose declared result type is `ret`: a void function's `return` (a body yielding a value is the error), a valued
    function's result converted to `ret`, loaded and returned (a body yielding none, or one that ended, is the error);
    `fail_msg(msg)` / `fail_errs(errs)` leave with the error."""
    return [
        e.let("returns", tm.and_b(e, e.not_(cve_ended(e, r)), e.not_(has(e, mxx, ret, "vvoid_m")))),
        e.if_only(e.not_(e.v("returns")), append_code(e, out, cve_code(e, r))),
        e.if_only(
            tm.and_b(e, e.not_(cve_ended(e, r)), has(e, mxx, ret, "vvoid_m")),
            e.seq(
                e.if_only(
                    cve_has(e, r),
                    fail_msg(e.cat(e.s("function "), name, e.s(" returns void but its body yields a value"))),
                ),
                tm.push(e, out, j.op("return")),
            ),
        ),
        e.if_only(
            tm.and_b(e, e.v("returns"), e.not_(cve_has(e, r))),
            fail_msg(e.cat(e.s("function "), name, e.s(" returns a value but its body yields none"))),
        ),
        e.if_only(
            e.v("returns"),
            e.match_er(
                cast_value(e, mxx, floc, ret, r),
                "__r",
                e.seq(
                    append_code(e, out, cve_code(e, e.v("__r"))),
                    e.foreach(
                        hf_rec(e, "h_load", p("xx", mxx), p("v", reinterpret(e, tm.cve_value(e, e.v("__r")), "vval"))),
                        "__li",
                        tm.push(e, out, e.v("__li")),
                    ),
                    tm.push(e, out, j.insn("op", opcode=hf_rec(e, "h_return_op", p("xx", mxx), p("ty", ret)))),
                ),
                fail_errs(e.v("__r")),
            ),
        ),
    ]


def _impl_definition(e, x, j, define, arg):
    """`impl{name, object, inner, methods}`: a class implementing the interface over an `inner` field; each method an
    instance method compiled now from its staged body in a builder of its own (`this` in local 0, the parameters from
    local 1, `inner` after them), its errors the definition's; the class unit's needs are the methods' merged."""
    mm_spec = ("map", ("rec", [("params", ("tuple", "str", str_(e))), ("body", "expr")]))
    sm = e.v("__sm")
    sig = e.fld(sm, "ty")
    define(
        "impl",
        ("rec", [("name", "str"), ("object", "type"), ("inner", "type"), ("methods", mm_spec)]),
        e.if_only(
            e.not_(
                tm.and_b(
                    e, has(e, xx(e), arg("object"), "vobj_m"), e.not_(acc(e, xx(e), arg("object"), "vobj_m", "host"))
                )
            ),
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
        e.let("__nf", e.list_new(lt(e, "vunit"))),
        e.let("__nt", e.list_new(lt(e, "vunit"))),
        e.let("__nu", e.list_new(lt(e, "vdepuse"))),
        e.let("__vms", e.list_new(e.lower(e.v("vmethod_r_t")))),
        tm.push(
            e,
            e.v("__vms"),
            vmethod_rec(
                e,
                e.s("<init>"),
                e.cat(e.s("("), e.v("__idesc"), e.s(")V")),
                e.int_of(PUBLIC),
                ctor_insns(
                    e,
                    j,
                    xx(e),
                    e.v("__sym"),
                    e.s(OBJECT),
                    e.list_new(str_(e), e.s("inner")),
                    e.list_new(ty(e), arg("inner")),
                ),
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
                e.let("__mparams", acc(e, xx(e), sig, "vfn_m", "params")),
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
                e.let("__ps", e.list_new(e.lower(e.v("vparam_r_t")))),
                e.let("__islot", e.rec(p("v", e.int_of(1)))),
                tm.zip_lists(
                    e,
                    e.fld(e.v("__me"), "params"),
                    e.v("__mparams"),
                    "__pn",
                    "__pt",
                    ty(e),
                    e.seq(
                        tm.push(
                            e,
                            e.v("__ps"),
                            e.mb.as_(e.rec(p("name", e.v("__pn")), p("ty", e.v("__pt"))), e.lower(e.v("vparam_r_t"))),
                        ),
                        e.mb.set(
                            e.fld(e.v("__islot"), "v"),
                            e.mb.operator_add(e.fld(e.v("__islot"), "v"), width_of(e, xx(e), e.v("__pt"))),
                        ),
                    ),
                ),
                tm.push(
                    e,
                    e.v("__ps"),
                    e.mb.as_(e.rec(p("name", e.s("inner")), p("ty", arg("inner"))), e.lower(e.v("vparam_r_t"))),
                ),
                e.let("__floc", e.call(e.eval_builtin("expr_loc"), e.fld(e.v("__me"), "body"))),
                *mod_new_stmts(e, tm.fresh_unique(e)),
                e.let(
                    "__r",
                    tm.unwrap_cve_m(
                        e,
                        e.call_m(
                            e.v("m"),
                            "lower",
                            e.rec(
                                p("params", e.v("__ps")),
                                p("exc", acc(e, xx(e), sig, "vfn_m", "throws")),
                                p("base", e.int_of(1)),
                                p("body", e.fld(e.v("__me"), "body")),
                            ),
                        ),
                    ),
                ),
                e.let("__ins", insts_new(e)),
                tm.push(e, e.v("__ins"), j.local("aload", e.int_of(0))),
                tm.push(e, e.v("__ins"), j.field("getfield", e.v("__sym"), e.s("inner"), e.v("__idesc"))),
                store_into(e, e.v("__ins"), e.fld(e.v("__islot"), "v"), arg("inner")),
                *_fn_return(
                    e,
                    j,
                    xx(e),
                    e.fld(sm, "name"),
                    e.v("__floc"),
                    acc(e, xx(e), sig, "vfn_m", "ret"),
                    e.v("__r"),
                    e.v("__ins"),
                    lambda msg: ret_m(e, tm.err_cve(e, e.v("__floc"), msg)),
                    lambda errs: ret_m(e, e.eresult_errs(cve_t(e), errs)),
                ),
                e.let("__n", e.call_m(e.v("m"), "needs", e.tup())),
                e.foreach(e.call_m(e.v("__n"), "funcs", e.tup()), "__u", tm.push(e, e.v("__nf"), e.v("__u"))),
                e.foreach(e.call_m(e.v("__n"), "tunits", e.tup()), "__u", tm.push(e, e.v("__nt"), e.v("__u"))),
                e.foreach(e.call_m(e.v("__n"), "uses", e.tup()), "__u", tm.push(e, e.v("__nu"), e.v("__u"))),
                tm.push(
                    e,
                    e.v("__vms"),
                    vmethod_rec(
                        e,
                        e.fld(sm, "name"),
                        mdesc_of(e, xx(e), sig),
                        e.int_of(PUBLIC),
                        e.call_m(e.v("m"), "resolve_guards", e.v("__ins")),
                        exc_classes(e, xx(e), acc(e, xx(e), sig, "vfn_m", "throws")),
                    ),
                ),
                tm.push(e, e.v("__ims"), e.rec(p("key", e.fld(sm, "key")), p("name", e.fld(sm, "name")), p("ty", sig))),
            ),
        ),
        e.let(
            "__unit",
            unit_of(
                e,
                j,
                e.v("__sym"),
                "cls",
                vclass_rec(
                    e,
                    e.v("__sym"),
                    e.s(OBJECT),
                    e.list_new(str_(e), e.call_m(e.v("__oo"), "name", e.tup())),
                    e.int_of(PUBLIC | ACCESS["final"] | ACCESS["super"]),
                    e.list_new(
                        e.lower(e.v("vfield_r_t")),
                        e.mb.as_(
                            e.rec(
                                p("name", e.s("inner")),
                                p("desc", e.v("__idesc")),
                                p("flags", e.int_of(PUBLIC | ACCESS["final"])),
                            ),
                            e.lower(e.v("vfield_r_t")),
                        ),
                    ),
                    e.v("__vms"),
                ),
                mk(
                    e,
                    "vneeds",
                    p("id", tm.fresh_unique(e)),
                    p("funcs", e.v("__nf")),
                    p("tunits", e.v("__nt")),
                    p("uses", e.v("__nu")),
                ),
                loc(e),
            ),
        ),
        ret_type(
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
    # the exception destinations transferred to (a guard, a throw, a landing's way on): a catch landing is emitted
    # only when some transfer reaches it
    method(
        e,
        x,
        "vmod",
        "dest_used",
        e.types_jump_key(),
        e.tup(),
        e.seq(tm.push(e, in_(e, "dests"), e.v("arg")), e.ret(e.tup())),
    )
    method(
        e,
        x,
        "vmod",
        "dest_is_used",
        e.types_jump_key(),
        j.bool,
        body(
            e,
            e.foreach(in_(e, "dests"), "d", e.if_only(e.eq(e.v("d"), e.v("arg")), ret_m(e, L.true()))),
            e.ret(L.false()),
        ),
    )
    # the landings' classes: `land_cls` a landing catching a class, `land_parent` a landing passing the exception on
    # to its parent landing (none: out of the function, whose exception class it is)
    method(
        e,
        x,
        "vmod",
        "land_cls",
        e.rec(p("key", e.types_jump_key()), p("cls", j.str)),
        e.tup(),
        e.seq(
            tm.push(
                e,
                in_(e, "land_cls"),
                e.mb.as_(e.rec(p("key", a(e, "key")), p("cls", a(e, "cls"))), e.lower(e.v("vland_cls_r_t"))),
            ),
            e.ret(e.tup()),
        ),
    )
    method(
        e,
        x,
        "vmod",
        "land_parent",
        e.rec(p("key", e.types_jump_key()), p("parent", e.call(e.mb.types_option(), e.types_jump_key()))),
        e.tup(),
        e.seq(
            tm.push(
                e,
                in_(e, "land_parent"),
                e.mb.as_(e.rec(p("key", a(e, "key")), p("parent", a(e, "parent"))), e.lower(e.v("vland_parent_r_t"))),
            ),
            e.ret(e.tup()),
        ),
    )
    # the class a guard to the landing `key` catches: the landing's class, or its parent's (the chain is at most as
    # long as the parent landings recorded)
    method(
        e,
        x,
        "vmod",
        "catch_of",
        e.types_jump_key(),
        j.str,
        body(
            e,
            e.let("cur", e.rec(p("v", e.v("arg")))),
            L.for_range(
                "__co",
                "__ci",
                e.mb.operator_add(e.fld(in_(e, "land_parent"), "len"), e.int_of(1)),
                e.foreach(
                    in_(e, "land_cls"),
                    "lc",
                    e.if_only(e.eq(e.fld(e.v("lc"), "key"), e.fld(e.v("cur"), "v")), ret_m(e, e.fld(e.v("lc"), "cls"))),
                ),
                e.let("nx", e.rec(p("v", e.opt_none(e.types_jump_key())), p("hit", L.false()))),
                e.foreach(
                    in_(e, "land_parent"),
                    "lp",
                    e.if_only(
                        e.eq(e.fld(e.v("lp"), "key"), e.fld(e.v("cur"), "v")),
                        e.seq(
                            e.mb.set(e.fld(e.v("nx"), "hit"), L.true()),
                            e.mb.set(e.fld(e.v("nx"), "v"), e.fld(e.v("lp"), "parent")),
                        ),
                    ),
                ),
                e.if_only(
                    e.not_(e.fld(e.v("nx"), "hit")),
                    e.mb.panic(e.s("java: an exception destination has no landing recorded")),
                ),
                e.match_of(
                    e.fld(e.v("nx"), "v"),
                    "__np",
                    None,
                    p("some", e.mb.set(e.fld(e.v("cur"), "v"), e.v("__np"))),
                    p(
                        "none",
                        e.match_of(
                            in_(e, "exc_cls"),
                            "__ec",
                            None,
                            p("some", ret_m(e, e.v("__ec"))),
                            p(
                                "none",
                                e.mb.panic(e.s("java: an exception leaves a function declaring no exception type")),
                            ),
                        ),
                    ),
                ),
            ),
            e.mb.panic(e.s("java: the landings' parents form a cycle")),
        ),
    )
    # the function's instructions with every `guard` resolved to a `try_catch` of its destination's class
    method(
        e,
        x,
        "vmod",
        "resolve_guards",
        e.list_type(e.v("vinsn_t")),
        e.list_type(e.v("vinsn_t")),
        body(
            e,
            e.let("out", insts_new(e)),
            e.foreach(
                e.v("arg"),
                "__in",
                j.match(
                    e.v("__in"),
                    "__g",
                    [
                        (
                            "guard",
                            tm.push(
                                e,
                                e.v("out"),
                                j.insn(
                                    "try_catch",
                                    start=e.fld(e.v("__g"), "start"),
                                    end=e.fld(e.v("__g"), "end"),
                                    handler=e.fld(e.v("__g"), "handler"),
                                    catch=e.opt_some(j.str, e.call_m(outer(e), "catch_of", e.fld(e.v("__g"), "dest"))),
                                ),
                            ),
                        )
                    ],
                    tm.push(e, e.v("out"), e.v("__in")),
                ),
            ),
            e.ret(e.v("out")),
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
            e.mb.set(
                in_(e, "exc_cls"),
                e.match_of(
                    a(e, "exc"),
                    "__et",
                    None,
                    p("some", e.opt_some(str_(e), class_of(e, e.v("pctx"), e.v("__et")))),
                    p("none", e.opt_none(str_(e))),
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
            *_fn_return(
                e,
                j,
                e.v("mxx"),
                a(e, "name"),
                e.v("floc"),
                e.v("ret"),
                e.v("r"),
                e.v("out"),
                lambda msg: ret_m(e, e.eresult_err(str_(e), e.v("floc"), msg)),
                lambda errs: ret_m(e, e.eresult_errs(str_(e), errs)),
            ),
            tm.push(
                e,
                in_(e, "funcs"),
                unit_of(
                    e,
                    j,
                    a(e, "sym"),
                    "fn",
                    vmethod_rec(
                        e,
                        a(e, "sym"),
                        mdesc_of(e, e.v("mxx"), a(e, "ty")),
                        e.int_of(PUBLIC | STATIC),
                        e.call_m(outer(e), "resolve_guards", e.v("out")),
                        exc_classes(e, e.v("mxx"), acc(e, e.v("mxx"), a(e, "ty"), "vfn_m", "throws")),
                    ),
                    e.call_m(outer(e), "needs", e.tup()),
                    e.v("floc"),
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
                                    p(
                                        "params",
                                        e.list_new(
                                            e.lower(e.v("vparam_r_t")),
                                            e.mb.as_(
                                                e.rec(
                                                    p("name", e.s("args")),
                                                    p("ty", array_t(e, string_t(e), e.s("Ljava/lang/String;"))),
                                                ),
                                                e.lower(e.v("vparam_r_t")),
                                            ),
                                        ),
                                    ),
                                    p("exc", e.opt_none(ty(e))),
                                    p("base", e.int_of(0)),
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
                            "cls",
                            vclass_rec(
                                e,
                                e.s("Main"),
                                e.s(OBJECT),
                                e.list_new(str_(e)),
                                e.int_of(PUBLIC | ACCESS["super"]),
                                e.list_new(e.lower(e.v("vfield_r_t"))),
                                e.list_new(
                                    e.lower(e.v("vmethod_r_t")),
                                    vmethod_rec(
                                        e,
                                        e.s("main"),
                                        e.s("([Ljava/lang/String;)V"),
                                        e.int_of(PUBLIC | STATIC),
                                        e.call_m(outer(e), "resolve_guards", e.v("out")),
                                    ),
                                ),
                            ),
                            e.call_m(outer(e), "needs", e.tup()),
                            e.call(e.eval_builtin("expr_loc"), e.v("arg")),
                        ),
                    ),
                    e.ret(ok_cve(e, e.v("r"))),
                )
            ),
        )
    )
    # `app(())`: every unit reachable from this builder's needs assembled: the function methods packed into holder
    # classes `Fn$0`, `Fn$1`, ... (each holder's pool bound under POOL_PACK), the class units as they are, every
    # class assembled with the hierarchy of the program's classes; assembly errors are compile errors at the units'
    # locations
    app_t = e.mb.builtin("types", "app")
    entry_t = e.lower(e.fld(e.v("jar"), "entry_type"))
    holder_name = lambda n: e.cat(e.s("Fn$"), e.to_str(n))  # noqa: E731

    def class_entry(sym, spec, loc_):
        """The statement assembling `spec` into a jar entry named `sym` (its errors gathered in `__apc`)."""
        return e.match_er(
            hf_rec(
                e,
                "h_class_bytes",
                p("spec", spec),
                p("holders", e.v("holders")),
                p("supers", e.v("supers")),
                p("loc", loc_),
            ),
            "__b",
            tm.push(e, e.v("entries"), e.call(e.lower(e.fld(e.v("jar"), "class_entry")), e.tup(sym, e.v("__b")))),
            e.foreach(e.v("__b"), "__ce", e.push(e.v("__apc"), e.v("__ce"))),
        )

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
            e.let("fsyms", e.list_new(j.str)),
            e.let("fmethods", e.list_new(e.lower(e.v("vmethod_r_t")))),
            e.let("flocs", e.list_new(loc_t(e))),
            e.let("cunits", e.list_new(lt(e, "vunit"))),
            e.let("jrecs", e.list_new(jar_rec_t(e))),
            e.foreach(
                e.v("units"),
                "u",
                j.match(
                    e.call_m(e.v("u"), "spec", e.tup()),
                    "__sp",
                    [
                        (
                            "fn",
                            e.seq(
                                tm.push(e, e.v("fsyms"), e.call_m(e.v("u"), "sym", e.tup())),
                                tm.push(e, e.v("fmethods"), e.fld(e.v("__sp"), "method")),
                                tm.push(e, e.v("flocs"), e.call_m(e.v("u"), "loc", e.tup())),
                            ),
                        ),
                        ("cls", tm.push(e, e.v("cunits"), e.v("u"))),
                        (
                            "jar",
                            tm.push(
                                e,
                                e.v("jrecs"),
                                e.rec(
                                    p("jar", tm.value_obj(e, "vt_jar", e.fld(e.v("__sp"), "jar"))),
                                    p("loc", e.call_m(e.v("u"), "loc", e.tup())),
                                ),
                            ),
                        ),
                    ],
                    None,
                ),
            ),
            # pack: holder index per function method
            e.let("holders", e.map_new(j.str, j.str)),
            e.let("hidx", e.list_new(j.int)),
            e.let("hs", e.rec(p("n", e.int_of(0)), p("sum", e.int_of(0)), p("count", e.int_of(0)))),
            L.for_range(
                "__pk",
                "__fi",
                e.fld(e.v("fmethods"), "len"),
                e.let("__pb", hf(e, "h_pool_bound", j.get(e.v("fmethods"), e.v("__fi")))),
                e.if_only(
                    tm.and_b(
                        e,
                        j.gt(e.fld(e.v("hs"), "count"), e.int_of(0)),
                        j.gt(e.mb.operator_add(e.fld(e.v("hs"), "sum"), e.v("__pb")), e.int_of(POOL_PACK)),
                    ),
                    e.seq(
                        e.incr(e.fld(e.v("hs"), "n")),
                        e.mb.set(e.fld(e.v("hs"), "sum"), e.int_of(0)),
                        e.mb.set(e.fld(e.v("hs"), "count"), e.int_of(0)),
                    ),
                ),
                e.call_m(
                    e.v("holders"), "put", e.tup(j.get(e.v("fsyms"), e.v("__fi")), holder_name(e.fld(e.v("hs"), "n")))
                ),
                tm.push(e, e.v("hidx"), e.fld(e.v("hs"), "n")),
                e.mb.set(e.fld(e.v("hs"), "sum"), e.mb.operator_add(e.fld(e.v("hs"), "sum"), e.v("__pb"))),
                e.incr(e.fld(e.v("hs"), "count")),
            ),
            e.let(
                "nholders",
                e.if_else(
                    e.eq(e.fld(e.v("fmethods"), "len"), e.int_of(0)),
                    e.int_of(0),
                    e.mb.operator_add(e.fld(e.v("hs"), "n"), e.int_of(1)),
                ),
            ),
            # the hierarchy: every class unit's superclass, every holder's (Object)
            e.let("supers", e.map_new(j.str, j.str)),
            e.foreach(
                e.v("cunits"),
                "u",
                j.match(
                    e.call_m(e.v("u"), "spec", e.tup()),
                    "__sp",
                    [
                        (
                            "cls",
                            e.call_m(
                                e.v("supers"),
                                "put",
                                e.tup(e.fld(e.v("__sp"), "cls", "name"), e.fld(e.v("__sp"), "cls", "super_name")),
                            ),
                        )
                    ],
                    e.seq(),
                ),
            ),
            e.foreach(
                e.v("jrecs"),
                "__jr",
                e.foreach(
                    e.call_m(e.fld(e.v("__jr"), "jar"), "supers", e.tup()),
                    "__js",
                    e.call_m(e.v("supers"), "put", e.tup(e.fld(e.v("__js"), "key"), e.fld(e.v("__js"), "value"))),
                ),
            ),
            L.for_range(
                "__hs",
                "__hi",
                e.v("nholders"),
                e.call_m(e.v("supers"), "put", e.tup(holder_name(e.v("__hi")), e.s(OBJECT))),
            ),
            tm.gather_let(e, "__apc"),
            e.let("entries", e.list_new(entry_t)),
            e.foreach(
                e.v("cunits"),
                "u",
                j.match(
                    e.call_m(e.v("u"), "spec", e.tup()),
                    "__sp",
                    [
                        (
                            "cls",
                            class_entry(
                                e.call_m(e.v("u"), "sym", e.tup()),
                                e.fld(e.v("__sp"), "cls"),
                                e.call_m(e.v("u"), "loc", e.tup()),
                            ),
                        )
                    ],
                    e.seq(),
                ),
            ),
            L.for_range(
                "__hb",
                "__hi",
                e.v("nholders"),
                e.let("__hm", e.list_new(e.lower(e.v("vmethod_r_t")))),
                e.let("__hl", e.rec(p("v", e.opt_none(loc_t(e))))),
                L.for_range(
                    "__hm_l",
                    "__fi",
                    e.fld(e.v("fmethods"), "len"),
                    e.if_only(
                        e.eq(j.get(e.v("hidx"), e.v("__fi")), e.v("__hi")),
                        e.seq(
                            tm.push(e, e.v("__hm"), j.get(e.v("fmethods"), e.v("__fi"))),
                            e.if_only(
                                e.not_(e.fld(e.v("__hl"), "v", "is_some")),
                                e.mb.set(
                                    e.fld(e.v("__hl"), "v"), e.opt_some(loc_t(e), j.get(e.v("flocs"), e.v("__fi")))
                                ),
                            ),
                        ),
                    ),
                ),
                class_entry(
                    holder_name(e.v("__hi")),
                    vclass_rec(
                        e,
                        holder_name(e.v("__hi")),
                        e.s(OBJECT),
                        e.list_new(str_(e)),
                        e.int_of(PUBLIC | ACCESS["super"]),
                        e.list_new(e.lower(e.v("vfield_r_t"))),
                        e.v("__hm"),
                    ),
                    e.fld(e.v("__hl"), "v", "value"),
                ),
            ),
            *fat_jar_stmts(e, j, e.v("jrecs"), e.v("entries"), "__apc"),
            tm.fail_gathered(e, "__apc", tm.Fail(None, lambda errs: ret_m(e, e.eresult_errs(app_t, errs)), True)),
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
    x.append(e.let("zr", e.import_local("zr", zip_read.FILE)))
    x.append(e.let("ibd", e.import_local("ibd", "inarybay-dynamic.atz")))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    L = Lib(e, "java", "java")
    j = J(e, L)
    records(e, L, j, x)
    # the record types, bound for bodies (`<name>_r_t`)
    for name in [
        "vfield",
        "vmethod",
        "vclass",
        "vslot",
        "vlabel",
        "vparam",
        "vland_cls",
        "vland_parent",
        "vus_cls",
        "vus_fn",
    ]:
        x.append(e.let(name + "_r_t", L.T(name)))
    objects(e, L, j, x)
    jar_objects(e, x, j)
    x.append(e.let("target_obj_t", t(e, "vtarget")))  # the target's type, named for target_mb's shared helpers
    host_functions(e, L, j, x)
    types_x(e, x, j)
    decls_x(e, x, j)
    jar_x(e, x, j)
    target_impl(e, x, j)
    mod_methods(e, x, j)
    definition_fns(e, x, j)
    jar_fns(e, x, j)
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
    for kind in DEF_KINDS + JAR_KINDS:
        defs.append(p(kind, e.fld(e.v(kind + "_b"), "func")))
    for name in DEP_FNS:
        defs.append(p("c_" + name, e.v("c_" + name)))
    for name in HOST_FNS:
        defs.append(p(name, e.v(name)))
    for name, path in JAR_ERROR:
        defs.append(p(name, e.fld(e.v("zr"), *path)))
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
    for kind in DEF_KINDS + JAR_KINDS:
        exported.append(kind)
        y.append(e.let(kind, e.fld(e.v("k"), kind)))
    for name in DEP_FNS:
        exported.append(name)
        y.append(e.let(name, e.fld(e.v("k"), "c_" + name)))
    for name in HOST_FNS + [name for name, _ in JAR_ERROR]:
        exported.append(name)
        y.append(e.let(name, e.fld(e.v("k"), name)))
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
