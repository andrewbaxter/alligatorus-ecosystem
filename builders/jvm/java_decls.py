"""java.atz, part three: the declared types. A function dependency (`func_declare`/`func_impl`) is a static method
(a `fn` unit); a static (`static_fn`, `static_field`) names a JDK member; a record (`record`, `record_declare` /
`record_impl`) is a final class with a named public field per key, a canonical constructor and `equals`/`hashCode`/
`toString` bootstrapped by `ObjectMethods`; an exception (`exception_declare`/`exception_impl`) the same extending
`java/lang/Exception`; a tagged union (`tagged_declare`/`tagged_impl`, options too) an abstract class with a final
subclass per variant holding `value`, its constructors `variant{ty, key}`; an interface (`object{name}` then
`members{object, methods, fields}`) a JVM interface, `method_ref{object, name}` its method called with the receiver
first, `o.m(args)` a bound method; an implementation (`impl{name, object, inner, methods}`) a final class implementing
the interface over an `inner` field, each method an instance method, made by `impl_new{ty}`; `host_class{name}` /
`host_interface{name}` a JDK type whose members `members` declares (`o.f` an instance field place), `host_new{cls,
params}` its constructor. Every declared class is a unit built when its members are given; a body using the type
records the unit among its needs."""

from .. import target_mb as tm
from ..eco_mb import p
from ..target_mb import (
    a,
    acc,
    lt,
    accessor,
    and_b,
    asp_id,
    asp_iface,
    body,
    cast_to_panic,
    cast_value,
    code_none,
    count_let,
    cve_code,
    cve_t,
    cve_type,
    cve_value,
    def_obj,
    dfalse,
    err_cve,
    has,
    in_,
    is_equal,
    loc,
    lookup,
    lv,
    mk,
    no_cast_to,
    ok_cve,
    op_id,
    or_b,
    outer,
    reinterpret,
    ret_m,
    self_type,
    src_type,
    str_,
    t,
    ty,
    ty_desc,
    type_can_cast_from,
    xx,
)
from .asm_tables import ACCESS, HANDLE_KINDS
from .java_core import (
    DEP,
    ERROR,
    OBJECT,
    OBJECT_METHODS,
    OBJECT_METHODS_DESC,
    SORT_REF,
    append_code,
    class_of,
    code_of,
    ctor_desc,
    ctor_insns,
    cv_of_val,
    default_init,
    desc_of,
    empty_needs,
    ensure_local,
    fresh_local,
    hf,
    insts_new,
    is_throwable,
    load,
    mdesc_of,
    store_into,
    unit_of,
    use_unit_opt,
    vclass_rec,
    vconst,
    vmethod_rec,
    vv,
    vval,
    xmod,
)
from .java_types import _binop, _bool_of_jump, _java_type, bool_t, empty_callable, stand_in_dispatch, string_t

PUBLIC = ACCESS["public"]


def member_t(e):
    return e.rec(p("key", e.mb.types_constkey()), p("name", str_(e)), p("ty", ty(e)))


def members_t(e):
    return e.list_type(member_t(e))


def named_hint(e, key, member_lists):
    """The tail of a "no member" error: when `key` is a string key, the qualified keys of the members of
    `member_lists` (lists of records with `name` and `key`) named by it ("; the members named X are keyed a, b"),
    empty when none."""
    return e.mb.labeled(
        "__nh",
        e.seq(
            e.match_of(
                e.call(e.eval_builtin("constkey_str"), key),
                "__nk",
                None,
                p(
                    "some",
                    e.seq(
                        e.let("__nks", e.list_new(e.mb.types_constkey())),
                        *[
                            e.foreach(
                                members,
                                "__nm",
                                e.if_only(
                                    e.eq(e.fld(e.v("__nm"), "name"), e.v("__nk")),
                                    tm.push(e, e.v("__nks"), e.fld(e.v("__nm"), "key")),
                                ),
                            )
                            for members in member_lists
                        ],
                        e.if_only(
                            e.mb.operator_gt(e.fld(e.v("__nks"), "len"), e.int_of(0)),
                            e.mb.return_to(
                                "__nh",
                                e.cat(
                                    e.s("; the members named "),
                                    e.v("__nk"),
                                    e.s(" are keyed "),
                                    tm.keys_joined(e, e.v("__nks"), ", "),
                                ),
                            ),
                        ),
                    ),
                ),
                p("none", e.seq()),
            ),
            e.mb.return_to("__nh", e.mb.as_(e.s(""), str_(e))),
        ),
    )


def variant_t(e):
    return e.rec(p("key", e.mb.types_constkey()), p("ty", ty(e)))


def variants_t(e):
    return e.list_type(variant_t(e))


def _use_unit(e, mod, unit_opt, what):
    """The module records the declared type's unit (its class); a type without one yet (declared, not given its
    members) is the error."""
    return e.match_of(
        unit_opt,
        "__u",
        None,
        p("some", e.seq(e.let("__uu", e.call_m(mod, "use_unit", e.v("__u"))))),
        p(
            "none",
            ret_m(e, err_cve(e, loc(e), e.cat(e.s("java: "), what, e.s(" is used before its members are given")))),
        ),
    )


# --- function dependencies and statics ---


def fdep_fields(e):
    return [
        ("id", tm.unique_t(e)),
        ("name", str_(e)),
        ("params", e.list_type(str_(e))),
        ("ty", ty(e)),
        ("cell", t(e, "vcell")),
    ]


def fdep_type(e, x, j):
    """`vfdep{id, name, params, ty, cell}`: a function dependency (`tm.fdep_type`); its value is its class's symbol."""
    tm.fdep_type(
        e,
        x,
        "vfdep",
        "java",
        "vfdep_m",
        "vcell",
        fdep_fields(e),
        stand_in_dispatch(e, "vfdep_m", in_(e, "ty")),
        DEP,
        lambda ty_, sym: vval(e, ty_, j.src("sym", name=sym)),
        "$",
    )


def static_type(e, x, j):
    """`vstatic{owner, name, ty, is_field, is_iface}`: a JDK static method (its type `ty` a fn type) or static field (a
    place of type `ty`), standing in for `ty`; `is_iface`: the method is declared on an interface (its `invokestatic`
    and method handle refer to it through an `InterfaceMethodref`)."""
    fields = [
        ("owner", str_(e)),
        ("name", str_(e)),
        ("ty", ty(e)),
        ("is_field", tm.bool_t(e)),
        ("is_iface", tm.bool_t(e)),
    ]
    unit = p("unit", e.call(e.mb.types_option(), t(e, "vunit")))
    def_obj(e, x, "vstatic", "java static", e.rec(*[p(f, ft) for f, ft in fields], unit))
    x.append(e.impl_interface(e.v("vstatic"), t(e, "vstatic_m"), *[p(f, in_(e, f)) for f, _ in fields]))
    self_type(
        e,
        x,
        "vstatic",
        e.cat(e.s("java static "), in_(e, "owner"), e.s("."), in_(e, "name")),
        stand_in_dispatch(e, "vstatic_m", in_(e, "ty")),
        tm.can_cast_from_self(e),
        tm.cast_from_self(e),
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), a(e, "dest_type")),
                    type_can_cast_from(e, xx(e), loc(e), a(e, "dest_type"), in_(e, "ty")),
                )
            ),
        ),
        body(
            e,
            e.if_only(is_equal(e, xx(e), outer(e), a(e, "dest_type")), ret_m(e, ok_cve(e, a(e, "cv")))),
            use_unit_opt(e, xmod(e), in_(e, "unit")),
            e.ret(
                cast_value(
                    e,
                    xx(e),
                    loc(e),
                    a(e, "dest_type"),
                    e.if_else(
                        in_(e, "is_field"),
                        cv_of_val(
                            e,
                            cve_code(e, a(e, "cv")),
                            in_(e, "ty"),
                            j.src(
                                "sfield",
                                owner=in_(e, "owner"),
                                name=in_(e, "name"),
                                desc=desc_of(e, xx(e), in_(e, "ty")),
                            ),
                            False,
                            True,
                        ),
                        cv_of_val(
                            e,
                            cve_code(e, a(e, "cv")),
                            in_(e, "ty"),
                            j.src("smethod", owner=in_(e, "owner"), name=in_(e, "name"), itf=in_(e, "is_iface")),
                        ),
                    ),
                )
            ),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "vstatic_m"),
                    and_b(
                        e,
                        e.eq(in_(e, "owner"), acc(e, xx(e), a(e, "other"), "vstatic_m", "owner")),
                        e.eq(in_(e, "name"), acc(e, xx(e), a(e, "other"), "vstatic_m", "name")),
                    ),
                )
            ),
        ),
    )


# --- records ---


def record_type(e, x, j):
    """`vt_rec{id, sym, named, impl, keys, elems, names, super_name, ctor, unit}`: a record class (an exception class when
    `super_name` is `java/lang/Exception`); a record with exactly its keys converts to it field by field (a new object
    through the canonical constructor), `r.k` reads the named field (a place), `==`/`!=` are `equals`."""
    keys = in_(e, "keys")
    elems = in_(e, "elems")
    names = in_(e, "names")
    _java_type(
        e,
        x,
        j,
        "vt_rec",
        e.match_of(
            in_(e, "named"), "__n", None, p("some", e.v("__n")), p("none", e.cat(e.s("java.record "), in_(e, "sym")))
        ),
        "vrec_m",
        SORT_REF,
        e.cat(e.s("L"), in_(e, "sym"), e.s(";")),
        [asp_id(e, "field"), asp_id(e, "record"), op_id(e, "eq"), op_id(e, "ne")],
        body(
            e,
            e.if_only(is_equal(e, xx(e), outer(e), src_type(e)), ret_m(e, e.not_(dfalse(e)))),
            e.let("rk", lookup(e, xx(e), src_type(e), asp_iface(e, "record"))),
            e.if_only(e.not_(e.fld(e.v("rk"), "is_some")), ret_m(e, dfalse(e))),
            count_let(e, "rn"),
            e.foreach(
                tm.bim0(e, asp_iface(e, "record"), "field_types", e.fld(e.v("rk"), "value")),
                "en",
                e.seq(
                    e.incr(e.fld(e.v("rn"), "v")),
                    e.let("pt", tm.member_type(e, keys, elems, e.fld(e.v("en"), "key"))),
                    e.if_only(e.not_(e.fld(e.v("pt"), "is_some")), ret_m(e, dfalse(e))),
                    e.if_only(
                        e.not_(
                            type_can_cast_from(e, xx(e), loc(e), e.fld(e.v("pt"), "value"), e.fld(e.v("en"), "value"))
                        ),
                        ret_m(e, dfalse(e)),
                    ),
                ),
            ),
            count_let(e, "kn"),
            tm.count_loop(e, "kn", keys),
            e.ret(e.eq(e.fld(e.v("rn"), "v"), e.fld(e.v("kn"), "v"))),
        ),
        body(
            e,
            e.if_only(is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))), ret_m(e, ok_cve(e, a(e, "cv")))),
            e.let("mod", xmod(e)),
            _use_unit(e, e.v("mod"), in_(e, "unit"), ty_desc(e, outer(e))),
            e.let("rf", tm.composite_parts(e, a(e, "cv"), "record")),
            e.let("out", insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, a(e, "cv"))),
            e.let("fvs", e.list_new(cve_t(e))),
            *tm.parts_each(
                e,
                tm.fail_ret(e),
                "rcf",
                lambda part: tm.zip_lists(
                    e,
                    keys,
                    elems,
                    "fk",
                    "fty",
                    ty(e),
                    part.block(
                        e.let(
                            "fv",
                            tm.unwrap_or(
                                e,
                                cast_value(
                                    e,
                                    xx(e),
                                    loc(e),
                                    e.v("fty"),
                                    tm.unwrap_or(e, e.call_m(e.v("rf"), "get", e.v("fk")), part.fail),
                                ),
                                part.fail,
                            ),
                        ),
                        append_code(e, e.v("out"), cve_code(e, e.v("fv"))),
                        tm.push(e, e.v("fvs"), e.v("fv")),
                    ),
                ),
            ),
            e.let("__rl", fresh_local(e, e.v("mod"), outer(e))),
            tm.push(e, e.v("out"), j.type_op("new", in_(e, "sym"))),
            tm.push(e, e.v("out"), j.op("dup")),
            e.foreach(e.v("fvs"), "fv", load(e, e.v("out"), e.v("fv"))),
            tm.push(e, e.v("out"), j.invoke("invokespecial", in_(e, "sym"), e.s("<init>"), in_(e, "ctor"))),
            tm.push(e, e.v("out"), j.local("astore", e.v("__rl"))),
            e.ret(ok_cve(e, cv_of_val(e, code_of(e, e.v("out")), outer(e), j.src("local", index=e.v("__rl")), True))),
        ),
        body(
            e,
            e.if_only(e.not_(has(e, xx(e), a(e, "other"), "vrec_m")), ret_m(e, dfalse(e))),
            e.ret(e.eq(in_(e, "id"), acc(e, xx(e), a(e, "other"), "vrec_m", "id"))),
        ),
        [
            ("keys", keys),
            ("elems", elems),
            ("id", in_(e, "id")),
            ("sym", in_(e, "sym")),
            ("super_name", in_(e, "super_name")),
        ],
    )
    equals = lambda out: [  # noqa: E731
        tm.push(e, out, j.invoke("invokevirtual", in_(e, "sym"), e.s("equals"), e.s("(Ljava/lang/Object;)Z")))
    ]
    _binop(e, x, j, "vt_rec", "eq", bool_t(e), equals)
    _binop(e, x, j, "vt_rec", "ne", bool_t(e), lambda out: equals(out) + [push_ixor1(e, j, out)])
    x.append(
        e.impl_interface(
            e.v("vt_rec"),
            asp_iface(e, "record"),
            p(
                "field_types",
                e.seq(
                    e.let("ft", e.map_new(e.mb.types_constkey(), ty(e))),
                    tm.zip_lists(
                        e, keys, elems, "fk", "fty", ty(e), e.call_m(e.v("ft"), "put", e.tup(e.v("fk"), e.v("fty")))
                    ),
                    e.ret(e.v("ft")),
                ),
            ),
            p(
                "take_fields",
                e.seq(
                    e.let("fs", e.map_new(e.mb.types_constkey(), tm.er_cve_t(e))),
                    e.let("rv", reinterpret(e, a(e, "value"), "vval")),
                    e.let("ol", hf(e, "h_local_index", e.call_m(e.v("rv"), "src", e.tup()))),
                    count_let(e, "ri"),
                    tm.zip_lists(
                        e,
                        keys,
                        elems,
                        "pk",
                        "pt",
                        ty(e),
                        e.seq(
                            e.call_m(
                                e.v("fs"),
                                "put",
                                e.tup(
                                    e.v("pk"),
                                    e.eresult_ok(
                                        cve_t(e),
                                        cv_of_val(
                                            e,
                                            code_none(e, loc(e)),
                                            e.v("pt"),
                                            j.src(
                                                "field",
                                                obj=e.v("ol"),
                                                owner=in_(e, "sym"),
                                                name=e.call_m(names, "get", e.fld(e.v("ri"), "v")),
                                                desc=desc_of(e, xx(e), e.v("pt")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            e.incr(e.fld(e.v("ri"), "v")),
                        ),
                    ),
                    e.ret(e.v("fs")),
                ),
            ),
        )
    )
    x.append(
        e.method_impl(
            e.v("vt_rec"),
            "set_fields",
            e.rec(
                p("keys", e.list_type(e.mb.types_constkey())),
                p("elems", e.list_type(ty(e))),
                p("names", e.list_type(str_(e))),
                p("ctor", str_(e)),
                p("unit", t(e, "vunit")),
            ),
            e.option_type_none(),
            e.mb.opt_none_type(),
            e.stage(
                e.seq(
                    e.if_only(
                        in_(e, "impl"),
                        e.mb.panic(e.cat(e.s("java: record "), in_(e, "sym"), e.s(" is implemented twice"))),
                    ),
                    e.mb.set(in_(e, "keys"), a(e, "keys")),
                    e.mb.set(in_(e, "elems"), a(e, "elems")),
                    e.mb.set(in_(e, "names"), a(e, "names")),
                    e.mb.set(in_(e, "ctor"), a(e, "ctor")),
                    e.mb.set(in_(e, "unit"), e.opt_some(lt(e, "vunit"), a(e, "unit"))),
                    e.mb.set(in_(e, "impl"), e.mb.as_(e.b(True), tm.bool_t(e))),
                )
            ),
        )
    )
    accessor(e, x, "vt_rec", "sym", str_(e))
    accessor(e, x, "vt_rec", "unit", e.call(e.mb.types_option(), t(e, "vunit")))
    # `r.k`: the named field, a place over the record's local
    x.append(
        e.impl_interface(
            e.v("vt_rec"),
            asp_iface(e, "field"),
            p(
                "field",
                body(
                    e,
                    e.let("v", tm.unwrap_cve_m(e, cast_value(e, xx(e), loc(e), outer(e), a(e, "value")))),
                    e.let("key", a(e, "key")),
                    e.let("ix", tm.member_index(e, keys, e.v("key"))),
                    e.let("pt", tm.member_type(e, keys, elems, e.v("key"))),
                    e.if_only(
                        e.not_(e.fld(e.v("pt"), "is_some")),
                        ret_m(
                            e,
                            err_cve(e, loc(e), e.cat(e.s("java: the record has no field "), tm.key_str(e, e.v("key")))),
                        ),
                    ),
                    e.let("mod", xmod(e)),
                    _use_unit(e, e.v("mod"), in_(e, "unit"), ty_desc(e, outer(e))),
                    e.let("out", insts_new(e)),
                    append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                    *ensure_local(e, j, e.v("out"), e.v("mod"), e.v("v"), outer(e)),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of_val(
                                e,
                                code_of(e, e.v("out")),
                                e.fld(e.v("pt"), "value"),
                                j.src(
                                    "field",
                                    obj=e.v("__ol"),
                                    owner=in_(e, "sym"),
                                    name=e.call_m(names, "get", e.v("ix")),
                                    desc=desc_of(e, xx(e), e.fld(e.v("pt"), "value")),
                                ),
                                False,
                                True,
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def push_ixor1(e, j, out):
    """The instruction negating the bool (an int 0/1) on the stack, pushed to `out`: `iconst_1; ixor` as two pushes
    would be; one statement."""
    return e.seq(tm.push(e, out, j.op("iconst_1")), tm.push(e, out, j.op("ixor")))


def record_unit(e, j, sym, super_name, names, elems, descs):
    """The class unit of a record `sym` extending `super_name`: a public field per member (`names`, the descriptors
    `descs`), the canonical constructor `<init>(descs)V`, and `equals`/`hashCode`/`toString` bootstrapped by
    `java/lang/runtime/ObjectMethods` over the fields' getter handles."""
    self_desc = e.cat(e.s("L"), sym, e.s(";"))
    bsm = vconst(
        j,
        "handle",
        kind=j.n(HANDLE_KINDS["invoke_static"]),
        owner=e.s(OBJECT_METHODS),
        name=e.s("bootstrap"),
        desc=e.s(OBJECT_METHODS_DESC),
        itf=j.L.false(),
    )

    def indy_method(name, args_desc, ret_desc, loads, ret_op):
        return vmethod_rec(
            e,
            e.s(name),
            e.s("(" + args_desc + ")" + ret_desc),
            e.int_of(PUBLIC),
            e.list_new(
                e.lower(e.v("vinsn_t")),
                *[j.local("aload", j.n(i)) for i in range(loads)],
                j.insn(
                    "indy",
                    name=e.s(name),
                    desc=e.cat(e.s("("), self_desc, e.s(args_desc + ")" + ret_desc)),
                    handle=bsm,
                    args=e.v("__bargs"),
                ),
                j.op(ret_op),
            ),
        )

    return unit_of(
        e,
        j,
        sym,
        "cls",
        e.mb.labeled(
            "__ru",
            e.seq(
                e.let("__fs", e.list_new(e.lower(e.v("vfield_r_t")))),
                e.let("__bnames", e.rec(p("v", e.mb.as_(e.s(""), str_(e))))),
                e.let("__getters", e.list_new(e.lower(e.v("vconst_t")))),
                count_let(e, "__fi"),
                tm.zip_lists(
                    e,
                    names,
                    descs,
                    "__n",
                    "__d",
                    str_(e),
                    e.seq(
                        tm.push(
                            e,
                            e.v("__fs"),
                            e.mb.as_(
                                e.rec(p("name", e.v("__n")), p("desc", e.v("__d")), p("flags", e.int_of(PUBLIC))),
                                e.lower(e.v("vfield_r_t")),
                            ),
                        ),
                        e.mb.set(
                            e.fld(e.v("__bnames"), "v"),
                            e.cat(
                                e.fld(e.v("__bnames"), "v"),
                                e.if_else(
                                    e.eq(e.fld(e.v("__fi"), "v"), e.int_of(0)),
                                    e.mb.as_(e.s(""), str_(e)),
                                    e.mb.as_(e.s(";"), str_(e)),
                                ),
                                e.v("__n"),
                            ),
                        ),
                        tm.push(
                            e,
                            e.v("__getters"),
                            vconst(
                                j,
                                "handle",
                                kind=j.n(HANDLE_KINDS["get_field"]),
                                owner=sym,
                                name=e.v("__n"),
                                desc=e.v("__d"),
                                itf=j.L.false(),
                            ),
                        ),
                        e.incr(e.fld(e.v("__fi"), "v")),
                    ),
                ),
                e.let(
                    "__bargs",
                    e.list_new(
                        e.lower(e.v("vconst_t")),
                        vconst(j, "cls", name=sym),
                        vconst(j, "str", v=e.fld(e.v("__bnames"), "v")),
                    ),
                ),
                e.foreach(e.v("__getters"), "__g", tm.push(e, e.v("__bargs"), e.v("__g"))),
                e.mb.return_to(
                    "__ru",
                    vclass_rec(
                        e,
                        sym,
                        e.s(super_name) if isinstance(super_name, str) else super_name,
                        e.list_new(str_(e)),
                        e.int_of(PUBLIC | ACCESS["final"] | ACCESS["super"]),
                        e.v("__fs"),
                        e.list_new(
                            e.lower(e.v("vmethod_r_t")),
                            vmethod_rec(
                                e,
                                e.s("<init>"),
                                ctor_desc(e, descs),
                                e.int_of(PUBLIC),
                                ctor_insns(
                                    e,
                                    j,
                                    xx(e),
                                    sym,
                                    e.s(super_name) if isinstance(super_name, str) else super_name,
                                    names,
                                    elems,
                                ),
                            ),
                            indy_method("equals", "Ljava/lang/Object;", "Z", 2, "ireturn"),
                            indy_method("hashCode", "", "I", 1, "ireturn"),
                            indy_method("toString", "", "Ljava/lang/String;", 1, "areturn"),
                        ),
                    ),
                ),
            ),
        ),
        empty_needs(e),
        loc(e),
    )


# --- tagged unions ---


def variant_cls(e, sym, key):
    """The class name of the variant `key` of the union class `sym`: `sym$<field name of key>`."""
    return e.cat(sym, e.s("$"), hf(e, "h_field_name", key))


def is_unit(e, typ):
    return has(e, xx(e), typ, "vunitt_m")


def tagged_type(e, x, j):
    """`vt_tagged{id, sym, named, impl, variants, unit, vunits}`: a tagged union: an abstract class whose permitted
    subclasses are one final class per variant holding the payload in `value`; made by its variant constructors,
    converting only from itself; `match` tests with `instanceof` and extracts with `checkcast; getfield value`."""
    variants = in_(e, "variants")
    _java_type(
        e,
        x,
        j,
        "vt_tagged",
        e.match_of(
            in_(e, "named"), "__n", None, p("some", e.v("__n")), p("none", e.cat(e.s("java.tagged "), in_(e, "sym")))
        ),
        "vtagged_m",
        SORT_REF,
        e.cat(e.s("L"), in_(e, "sym"), e.s(";")),
        [e.eval_builtin("aspect_union_id")],
        tm.can_cast_from_self(e),
        tm.cast_from_self(e),
        body(
            e,
            e.if_only(e.not_(has(e, xx(e), a(e, "other"), "vtagged_m")), ret_m(e, dfalse(e))),
            e.ret(e.eq(in_(e, "id"), acc(e, xx(e), a(e, "other"), "vtagged_m", "id"))),
        ),
        [("variants", variants), ("id", in_(e, "id")), ("sym", in_(e, "sym"))],
    )
    accessor(e, x, "vt_tagged", "variants", variants_t(e))
    accessor(e, x, "vt_tagged", "sym", str_(e))
    accessor(e, x, "vt_tagged", "unit", e.call(e.mb.types_option(), t(e, "vunit")))
    accessor(e, x, "vt_tagged", "vunits", e.list_type(t(e, "vunit")))
    x.append(
        e.method_impl(
            e.v("vt_tagged"),
            "set_variants",
            e.rec(p("variants", variants_t(e)), p("unit", t(e, "vunit")), p("vunits", e.list_type(t(e, "vunit")))),
            e.option_type_none(),
            e.mb.opt_none_type(),
            e.stage(
                e.seq(
                    e.if_only(
                        in_(e, "impl"),
                        e.mb.panic(e.cat(e.s("java: tagged union "), in_(e, "sym"), e.s(" is implemented twice"))),
                    ),
                    e.mb.set(in_(e, "variants"), a(e, "variants")),
                    e.mb.set(in_(e, "unit"), e.opt_some(lt(e, "vunit"), a(e, "unit"))),
                    e.mb.set(in_(e, "vunits"), a(e, "vunits")),
                    e.mb.set(in_(e, "impl"), e.mb.as_(e.b(True), tm.bool_t(e))),
                )
            ),
        )
    )
    picked = [
        e.let("b", tm.unwrap_cve_m(e, cast_value(e, xx(e), loc(e), outer(e), a(e, "base")))),
        e.let("vr", e.call_m(variants, "get", a(e, "variant_index"))),
        e.let("vcls", variant_cls(e, in_(e, "sym"), e.fld(e.v("vr"), "key"))),
        e.let("mod", xmod(e)),
        *use_units(e, e.v("mod"), in_(e, "unit"), in_(e, "vunits"), ty_desc(e, outer(e))),
        e.let("out", insts_new(e)),
        append_code(e, e.v("out"), cve_code(e, e.v("b"))),
        *ensure_local(e, j, e.v("out"), e.v("mod"), e.v("b"), outer(e)),
    ]
    x.append(
        e.impl_interface(
            e.v("vt_tagged"),
            e.eval_builtin("aspect_union"),
            p(
                "variants",
                e.seq(
                    e.let("__vs", e.list_new(e.mb.builtin("types", "aspect_union_variant"))),
                    e.foreach(
                        variants,
                        "__v",
                        tm.push(
                            e,
                            e.v("__vs"),
                            e.call(
                                e.eval_builtin("aspect_union_variant"),
                                e.rec(p("key", e.fld(e.v("__v"), "key")), p("type", e.fld(e.v("__v"), "ty"))),
                            ),
                        ),
                    ),
                    e.ret(e.v("__vs")),
                ),
            ),
            p(
                "test",
                body(
                    e,
                    *picked,
                    e.let("bt", bool_t(e)),
                    e.let("__rl", fresh_local(e, e.v("mod"), e.v("bt"))),
                    tm.push(e, e.v("out"), j.local("aload", e.v("__ol"))),
                    tm.push(e, e.v("out"), j.type_op("instanceof", e.v("vcls"))),
                    store_into(e, e.v("out"), e.v("__rl"), e.v("bt")),
                    e.ret(
                        ok_cve(
                            e, cv_of_val(e, code_of(e, e.v("out")), e.v("bt"), j.src("local", index=e.v("__rl")), True)
                        )
                    ),
                ),
            ),
            p(
                "extract",
                body(
                    e,
                    *picked,
                    e.let("pt", e.fld(e.v("vr"), "ty")),
                    e.if_only(
                        is_unit(e, e.v("pt")),
                        ret_m(
                            e,
                            ok_cve(e, cv_of_val(e, code_of(e, e.v("out")), e.v("pt"), j.src("cint", v=e.int_of(0)))),
                        ),
                    ),
                    e.let("__rl", fresh_local(e, e.v("mod"), outer(e))),
                    tm.push(e, e.v("out"), j.local("aload", e.v("__ol"))),
                    tm.push(e, e.v("out"), j.type_op("checkcast", e.v("vcls"))),
                    tm.push(e, e.v("out"), j.local("astore", e.v("__rl"))),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of_val(
                                e,
                                code_of(e, e.v("out")),
                                e.v("pt"),
                                j.src(
                                    "field",
                                    obj=e.v("__rl"),
                                    owner=e.v("vcls"),
                                    name=e.s("value"),
                                    desc=desc_of(e, xx(e), e.v("pt")),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def use_units(e, mod, unit_opt, vunits, what):
    """Statements recording a union's units on the module: the base class (`_use_unit`: given, or the error) and every
    variant class."""
    return [
        _use_unit(e, mod, unit_opt, what),
        e.foreach(vunits, "__vu", e.seq(e.let("__vuu", e.call_m(mod, "use_unit", e.v("__vu"))))),
    ]


def tagged_unit(e, j, sym, keys):
    """The base class unit of a tagged union `sym`: public abstract, its permitted subclasses the variant classes."""
    return unit_of(
        e,
        j,
        sym,
        "cls",
        e.mb.labeled(
            "__tu",
            e.seq(
                e.let("__pm", e.list_new(str_(e))),
                e.foreach(keys, "__k", tm.push(e, e.v("__pm"), variant_cls(e, sym, e.v("__k")))),
                e.mb.return_to(
                    "__tu",
                    vclass_rec(
                        e,
                        sym,
                        e.s(OBJECT),
                        e.list_new(str_(e)),
                        e.int_of(PUBLIC | ACCESS["abstract"] | ACCESS["super"]),
                        e.list_new(e.lower(e.v("vfield_r_t"))),
                        e.list_new(
                            e.lower(e.v("vmethod_r_t")),
                            vmethod_rec(
                                e, e.s("<init>"), e.s("()V"), e.int_of(PUBLIC), default_init(e, j, e.s(OBJECT))
                            ),
                        ),
                        e.v("__pm"),
                    ),
                ),
            ),
        ),
        empty_needs(e),
        loc(e),
    )


def variant_units(e, j, sym, keys, elems):
    """The variant class units of the tagged union `sym`: `public final class sym$<variant> extends sym`, a
    `public final value` field of the payload type (none for `unit`) and the constructor `(payload)V` or `()V`."""
    return e.mb.labeled(
        "__vus",
        e.seq(
            e.let("__vus", e.list_new(lt(e, "vunit"))),
            tm.zip_lists(
                e,
                keys,
                elems,
                "__k",
                "__t",
                ty(e),
                e.seq(
                    e.let("__vc", variant_cls(e, sym, e.v("__k"))),
                    e.let("__pn", e.list_new(str_(e))),
                    e.let("__pt", e.list_new(ty(e))),
                    e.let("__pd", e.list_new(str_(e))),
                    e.let("__pf", e.list_new(e.lower(e.v("vfield_r_t")))),
                    e.if_only(
                        e.not_(is_unit(e, e.v("__t"))),
                        e.seq(
                            tm.push(e, e.v("__pn"), e.s("value")),
                            tm.push(e, e.v("__pt"), e.v("__t")),
                            tm.push(e, e.v("__pd"), desc_of(e, xx(e), e.v("__t"))),
                            tm.push(
                                e,
                                e.v("__pf"),
                                e.mb.as_(
                                    e.rec(
                                        p("name", e.s("value")),
                                        p("desc", desc_of(e, xx(e), e.v("__t"))),
                                        p("flags", e.int_of(PUBLIC | ACCESS["final"])),
                                    ),
                                    e.lower(e.v("vfield_r_t")),
                                ),
                            ),
                        ),
                    ),
                    tm.push(
                        e,
                        e.v("__vus"),
                        unit_of(
                            e,
                            j,
                            e.v("__vc"),
                            "cls",
                            vclass_rec(
                                e,
                                e.v("__vc"),
                                sym,
                                e.list_new(str_(e)),
                                e.int_of(PUBLIC | ACCESS["final"] | ACCESS["super"]),
                                e.v("__pf"),
                                e.list_new(
                                    e.lower(e.v("vmethod_r_t")),
                                    vmethod_rec(
                                        e,
                                        e.s("<init>"),
                                        ctor_desc(e, e.v("__pd")),
                                        e.int_of(PUBLIC),
                                        ctor_insns(e, j, xx(e), e.v("__vc"), sym, e.v("__pn"), e.v("__pt")),
                                    ),
                                ),
                            ),
                            empty_needs(e),
                            loc(e),
                        ),
                    ),
                ),
            ),
            e.mb.return_to("__vus", e.v("__vus")),
        ),
    )


def variant_type(e, x, j):
    """`vt_variant{ty, key, index, payload}`: the constructor of a variant: a new object of the variant's class over
    the converted argument (none for a `unit` payload)."""
    marker = "vvariant_m"
    empty_callable(
        e,
        x,
        "vt_variant",
        marker,
        e.cat(e.s("java variant "), tm.key_str(e, in_(e, "key")), e.s(" of "), ty_desc(e, in_(e, "ty"))),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), marker),
                    and_b(
                        e,
                        e.eq(in_(e, "key"), acc(e, xx(e), a(e, "other"), marker, "key")),
                        is_equal(e, xx(e), in_(e, "ty"), acc(e, xx(e), a(e, "other"), marker, "ty")),
                    ),
                )
            ),
        ),
        [("ty", in_(e, "ty")), ("key", in_(e, "key"))],
        body(
            e,
            e.let("v", tm.unwrap_cve_m(e, cast_value(e, xx(e), loc(e), in_(e, "payload"), a(e, "argument")))),
            e.let("mod", xmod(e)),
            e.let("tt", reinterpret(e, in_(e, "ty"), "vt_tagged")),
            e.let("sym", e.call_m(e.v("tt"), "sym", e.tup())),
            e.let("vcls", variant_cls(e, e.v("sym"), in_(e, "key"))),
            *use_units(
                e,
                e.v("mod"),
                e.call_m(e.v("tt"), "unit", e.tup()),
                e.call_m(e.v("tt"), "vunits", e.tup()),
                ty_desc(e, in_(e, "ty")),
            ),
            e.let("out", insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, e.v("v"))),
            e.let("__rl", fresh_local(e, e.v("mod"), in_(e, "ty"))),
            tm.push(e, e.v("out"), j.type_op("new", e.v("vcls"))),
            tm.push(e, e.v("out"), j.op("dup")),
            e.if_else(
                is_unit(e, in_(e, "payload")),
                tm.push(e, e.v("out"), j.invoke("invokespecial", e.v("vcls"), e.s("<init>"), e.s("()V"))),
                e.seq(
                    load(e, e.v("out"), e.v("v")),
                    tm.push(
                        e,
                        e.v("out"),
                        j.invoke(
                            "invokespecial",
                            e.v("vcls"),
                            e.s("<init>"),
                            e.cat(e.s("("), desc_of(e, xx(e), in_(e, "payload")), e.s(")V")),
                        ),
                    ),
                ),
            ),
            tm.push(e, e.v("out"), j.local("astore", e.v("__rl"))),
            e.ret(
                ok_cve(e, cv_of_val(e, code_of(e, e.v("out")), in_(e, "ty"), j.src("local", index=e.v("__rl")), True))
            ),
        ),
    )


def _member_key(e, m):
    return e.fld(m, "key")


def _member_in(e, members, key):
    return e.fld(tm.member_find(e, members, member_t(e), lambda m: _member_key(e, m), key), "value")


def object_type(e, x, j):
    """`vt_obj{id, name, host, itf, methods, fields, unit}`: a declared interface (`object{name}`, its unit built by
    `members`), a JDK class (`host_class{name}`) or a JDK interface (`host_interface{name}`); `o.m` yields the bound
    method, `o.f` a declared instance field (a place); an implementation converts to it."""
    methods = in_(e, "methods")
    fields = in_(e, "fields")
    _java_type(
        e,
        x,
        j,
        "vt_obj",
        in_(e, "name"),
        "vobj_m",
        SORT_REF,
        e.cat(e.s("L"), in_(e, "name"), e.s(";")),
        [asp_id(e, "field"), op_id(e, "eq"), op_id(e, "ne")],
        tm.can_cast_from_self(e),
        tm.cast_from_self(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "vobj_m"),
                    e.eq(acc(e, xx(e), a(e, "other"), "vobj_m", "id"), in_(e, "id")),
                )
            ),
        ),
        [("id", in_(e, "id")), ("name", in_(e, "name")), ("host", in_(e, "host")), ("itf", in_(e, "itf"))],
    )
    for o, jump in [("eq", "if_acmpeq"), ("ne", "if_acmpne")]:
        _binop(e, x, j, "vt_obj", o, bool_t(e), lambda out, jump=jump: _bool_of_jump(e, j, out, jump))
    accessor(e, x, "vt_obj", "id", tm.unique_t(e))
    accessor(e, x, "vt_obj", "name", str_(e))
    accessor(e, x, "vt_obj", "host", tm.bool_t(e))
    accessor(e, x, "vt_obj", "itf", tm.bool_t(e))
    accessor(e, x, "vt_obj", "methods", members_t(e))
    accessor(e, x, "vt_obj", "unit", e.call(e.mb.types_option(), t(e, "vunit")))
    x.append(
        e.method_impl(
            e.v("vt_obj"),
            "set_members",
            e.rec(
                p("methods", members_t(e)),
                p("fields", members_t(e)),
                p("unit", e.call(e.mb.types_option(), t(e, "vunit"))),
            ),
            e.option_type_none(),
            e.mb.opt_none_type(),
            e.stage(
                e.seq(
                    e.mb.set(in_(e, "methods"), a(e, "methods")),
                    e.mb.set(in_(e, "fields"), a(e, "fields")),
                    e.mb.set(in_(e, "unit"), a(e, "unit")),
                )
            ),
        )
    )
    # `o.m`: the method bound to its receiver; `o.f`: the instance field, a place over the object's local
    x.append(
        e.impl_interface(
            e.v("vt_obj"),
            asp_iface(e, "field"),
            p(
                "field",
                body(
                    e,
                    e.let("v", tm.unwrap_cve_m(e, cast_value(e, xx(e), loc(e), outer(e), a(e, "value")))),
                    e.foreach(
                        methods,
                        "mm",
                        e.if_only(
                            e.eq(_member_key(e, e.v("mm")), a(e, "key")),
                            ret_m(
                                e,
                                ok_cve(
                                    e,
                                    tm.cv_of(
                                        e,
                                        cve_code(e, e.v("v")),
                                        e.call(
                                            e.eval_builtin("value_empty"),
                                            mk(
                                                e,
                                                "vt_method",
                                                p("owner", in_(e, "name")),
                                                p("name", e.fld(e.v("mm"), "name")),
                                                p("sig", e.fld(e.v("mm"), "ty")),
                                                p("itf", in_(e, "itf")),
                                                p("unit", in_(e, "unit")),
                                                p("recv", tm.cv_of(e, code_none(e, loc(e)), cve_value(e, e.v("v")))),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.foreach(
                        fields,
                        "ff",
                        e.if_only(
                            e.eq(_member_key(e, e.v("ff")), a(e, "key")),
                            e.seq(
                                e.let("mod", xmod(e)),
                                use_unit_opt(e, e.v("mod"), in_(e, "unit")),
                                e.let("out", insts_new(e)),
                                append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                                *ensure_local(e, j, e.v("out"), e.v("mod"), e.v("v"), outer(e)),
                                ret_m(
                                    e,
                                    ok_cve(
                                        e,
                                        cv_of_val(
                                            e,
                                            code_of(e, e.v("out")),
                                            e.fld(e.v("ff"), "ty"),
                                            j.src(
                                                "field",
                                                obj=e.v("__ol"),
                                                owner=in_(e, "name"),
                                                name=e.fld(e.v("ff"), "name"),
                                                desc=desc_of(e, xx(e), e.fld(e.v("ff"), "ty")),
                                            ),
                                            False,
                                            True,
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.ret(
                        err_cve(
                            e,
                            loc(e),
                            e.cat(
                                e.s("java: "),
                                in_(e, "name"),
                                e.s(" has no member "),
                                tm.key_str(e, a(e, "key")),
                                named_hint(e, a(e, "key"), [methods, fields]),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _method_call(e, x, j, obj, params, ret, owner, name, itf, unit_opt, receiver_params):
    """The `function` aspect of a bound method or a method reference: the receiver (bound, or the first argument)
    then the arguments loaded, `invokeinterface`/`invokevirtual`, the result in a fresh local."""

    def call_insns():
        return e.seq(
            e.foreach(e.v("args"), "__ac", load(e, e.v("out"), e.v("__ac"))),
            tm.push(
                e,
                e.v("out"),
                j.insn(
                    "invoke",
                    opcode=e.if_else(itf, j.n(185), j.n(182)),
                    owner=owner,
                    name=name,
                    desc=mdesc_of(e, xx(e), e.v("__sig")),
                    itf=itf,
                ),
            ),
        )

    tm.fn_call_impl(
        e,
        x,
        obj,
        params,
        ret,
        [
            e.let("__sig", in_(e, "sig")),
            e.let("mod", xmod(e)),
            use_unit_opt(e, e.v("mod"), unit_opt),
        ]
        + (
            [
                e.let("__ps", e.list_new(ty(e), in_(e, "object"))),
                e.foreach(acc(e, xx(e), in_(e, "sig"), "vfn_m", "params"), "__p", tm.push(e, e.v("__ps"), e.v("__p"))),
            ]
            if receiver_params
            else [append_code(e, e.v("out"), cve_code(e, tm.recv_of(e)))]
        ),
        False,
        insts_new=lambda: insts_new(e),
        append_code=lambda out, code: append_code(e, out, code),
        code_of=lambda insts: code_of(e, insts),
        xmod=lambda: xmod(e),
        val_t=cve_t(e),
        val_of=lambda cv: cv,
        operand=lambda xx_, loc_, mod_, ty_, cv: tm.must_ok(e, cast_value(e, xx_, loc_, ty_, cv)),
        varargs=None,
        is_void=lambda ty_: has(e, xx(e), ty_, "vvoid_m"),
        call_void=lambda: ([] if receiver_params else [load(e, e.v("out"), tm.recv_of(e))]) + [call_insns()],
        call_valued=lambda: (
            ([] if receiver_params else [load(e, e.v("out"), tm.recv_of(e))])
            + [e.let("__rl", fresh_local(e, xmod(e), ret)), call_insns(), store_into(e, e.v("out"), e.v("__rl"), ret)],
            vval(e, ret, j.src("local", index=e.v("__rl")), True),
        ),
        exception_type=acc(e, xx(e), in_(e, "sig"), "vfn_m", "throws"),
        receiver=receiver_params,
    )


def method_type(e, x, j):
    """`vt_method{owner, name, sig, itf, unit, recv}`: a method bound to its receiver."""
    tm.method_type(
        e,
        x,
        "vt_method",
        "java method",
        fields=(
            p("owner", str_(e)),
            p("name", str_(e)),
            p("sig", ty(e)),
            p("itf", tm.bool_t(e)),
            p("unit", e.call(e.mb.types_option(), t(e, "vunit"))),
        ),
        desc_expr=e.cat(e.s("java method "), in_(e, "owner"), e.s("."), in_(e, "name")),
    )
    _method_call(
        e,
        x,
        j,
        "vt_method",
        acc(e, xx(e), in_(e, "sig"), "vfn_m", "params"),
        acc(e, xx(e), in_(e, "sig"), "vfn_m", "ret"),
        in_(e, "owner"),
        in_(e, "name"),
        in_(e, "itf"),
        in_(e, "unit"),
        False,
    )


def mref_type(e, x, j):
    """`vt_mref{object, name, sig}`: `S.m((x, a, ...))` is `x.m(a, ...)`: the receiver converts to the object type."""
    marker = "vmref_m"
    self_type(
        e,
        x,
        "vt_mref",
        e.cat(e.s("java method reference "), ty_desc(e, in_(e, "object")), e.s("."), in_(e, "name")),
        e.aspect_dispatch(lv(e, marker + "_id"), asp_id(e, "function"), asp_id(e, "bind")),
        tm.no_cast_from(e),
        tm.cast_from_panic(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), marker),
                    and_b(
                        e,
                        e.eq(in_(e, "name"), acc(e, xx(e), a(e, "other"), marker, "name")),
                        is_equal(e, xx(e), in_(e, "object"), acc(e, xx(e), a(e, "other"), marker, "object")),
                    ),
                )
            ),
        ),
    )
    x.append(e.impl_interface(e.v("vt_mref"), t(e, marker), p("object", in_(e, "object")), p("name", in_(e, "name"))))
    x.append(e.impl_interface(e.v("vt_mref"), e.mb.eval_aspect_bind(), p("bind", tm.bind_empty(e, "vebinding"))))
    oo = reinterpret(e, in_(e, "object"), "vt_obj")
    _method_call(
        e,
        x,
        j,
        "vt_mref",
        e.v("__ps"),
        acc(e, xx(e), in_(e, "sig"), "vfn_m", "ret"),
        e.call_m(oo, "name", e.tup()),
        in_(e, "name"),
        e.call_m(oo, "itf", e.tup()),
        e.call_m(oo, "unit", e.tup()),
        True,
    )


def impl_type(e, x, j):
    """`vt_impl{id, sym, name, object, inner, methods, unit}`: an implementation class; converts to its interface."""
    _java_type(
        e,
        x,
        j,
        "vt_impl",
        in_(e, "name"),
        "vimpl_m",
        SORT_REF,
        e.cat(e.s("L"), in_(e, "sym"), e.s(";")),
        [],
        tm.can_cast_from_self(e),
        tm.cast_from_self(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "vimpl_m"),
                    e.eq(acc(e, xx(e), a(e, "other"), "vimpl_m", "id"), in_(e, "id")),
                )
            ),
        ),
        [
            ("id", in_(e, "id")),
            ("object", in_(e, "object")),
            ("inner", in_(e, "inner")),
            ("methods", in_(e, "methods")),
        ],
        cast_to=(
            body(e, e.ret(is_equal(e, xx(e), in_(e, "object"), a(e, "dest_type")))),
            body(
                e,
                e.let("v", tm.unwrap_cve_m(e, cast_value(e, xx(e), loc(e), outer(e), a(e, "cv")))),
                e.ret(
                    ok_cve(
                        e,
                        cv_of_val(
                            e,
                            cve_code(e, e.v("v")),
                            in_(e, "object"),
                            e.call_m(vv(e, e.v("v")), "src", e.tup()),
                            e.call_m(vv(e, e.v("v")), "temp", e.tup()),
                        ),
                    )
                ),
            ),
        ),
    )
    accessor(e, x, "vt_impl", "sym", str_(e))
    accessor(e, x, "vt_impl", "inner", ty(e))
    accessor(e, x, "vt_impl", "unit", t(e, "vunit"))


def inew_type(e, x, j):
    """`vt_inew{ty}`: the constructor of the implementation `ty`: a new object with the inner value in its field."""
    impl = in_(e, "ty")
    empty_callable(
        e,
        x,
        "vt_inew",
        "vinew_m",
        e.cat(e.s("java constructor of "), ty_desc(e, impl)),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "vinew_m"),
                    is_equal(e, xx(e), impl, acc(e, xx(e), a(e, "other"), "vinew_m", "ty")),
                )
            ),
        ),
        [("ty", impl)],
        body(
            e,
            e.let("io", reinterpret(e, impl, "vt_impl")),
            e.let("inner_t", e.call_m(e.v("io"), "inner", e.tup())),
            e.let("v", tm.unwrap_cve_m(e, cast_value(e, xx(e), loc(e), e.v("inner_t"), a(e, "argument")))),
            e.let("mod", xmod(e)),
            e.call_m(e.v("mod"), "use_unit", e.call_m(e.v("io"), "unit", e.tup())),
            e.let("sym", e.call_m(e.v("io"), "sym", e.tup())),
            e.let("out", insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, e.v("v"))),
            e.let("__rl", fresh_local(e, e.v("mod"), impl)),
            tm.push(e, e.v("out"), j.type_op("new", e.v("sym"))),
            tm.push(e, e.v("out"), j.op("dup")),
            load(e, e.v("out"), e.v("v")),
            tm.push(
                e,
                e.v("out"),
                j.invoke(
                    "invokespecial",
                    e.v("sym"),
                    e.s("<init>"),
                    e.cat(e.s("("), desc_of(e, xx(e), e.v("inner_t")), e.s(")V")),
                ),
            ),
            tm.push(e, e.v("out"), j.local("astore", e.v("__rl"))),
            e.ret(ok_cve(e, cv_of_val(e, code_of(e, e.v("out")), impl, j.src("local", index=e.v("__rl")), True))),
        ),
    )


# --- throw and panic ---


def raise_types(e, x, j):
    """`throw(v)`: the value, converted to the function's exception type (a class type), moves along the exception
    destination (the landing's label, or `athrow` out of the function); `panic(message)` throws a `java/lang/Error`
    (`tm.raise_types`)."""
    exc = e.fld(xx(e), "current_exception_type")
    throw_call = body(
        e,
        *tm.deferred_m(
            e,
            cve_t(e),
            (
                "v",
                tm.as_er(
                    e,
                    e.mb.labeled(
                        "__thv",
                        e.seq(
                            e.if_only(
                                e.not_(e.fld(exc, "is_some")),
                                tm.fail_err(
                                    e,
                                    loc(e),
                                    "java throw: the enclosing function declares no exception type",
                                ),
                            ),
                            e.if_only(
                                e.not_(is_throwable(e, xx(e), e.fld(exc, "value"))),
                                tm.fail_err(
                                    e, loc(e), "java throw: the exception type must be a class or exception type"
                                ),
                            ),
                            e.mb.return_to(
                                "__thv",
                                tm.must_ok(e, cast_value(e, xx(e), loc(e), e.fld(exc, "value"), a(e, "argument"))),
                            ),
                        ),
                    ),
                    cve_t(e),
                ),
            ),
            ("dest", e.call(e.eval_builtin("exc_dest"), e.rec(p("xx", xx(e)), p("loc", loc(e))))),
        ),
        e.let("mod", xmod(e)),
        e.let("out", insts_new(e)),
        append_code(e, e.v("out"), cve_code(e, e.v("v"))),
        load(e, e.v("out"), e.v("v")),
        exc_transfer(e, j, e.v("out"), e.v("dest"), e.v("mod")),
        e.ret(ok_cve(e, e.call(e.eval_builtin("codevalue_control_ended"), code_of(e, e.v("out"))))),
    )
    panic_call = body(
        e,
        e.let("v", tm.unwrap_cve_m(e, cast_value(e, xx(e), loc(e), string_t(e), a(e, "argument")))),
        e.let("out", insts_new(e)),
        append_code(e, e.v("out"), cve_code(e, e.v("v"))),
        tm.push(e, e.v("out"), j.type_op("new", e.s(ERROR))),
        tm.push(e, e.v("out"), j.op("dup")),
        load(e, e.v("out"), e.v("v")),
        tm.push(
            e,
            e.v("out"),
            j.invoke("invokespecial", e.s(ERROR), e.s("<init>"), e.s("(Ljava/lang/String;)V")),
        ),
        tm.push(e, e.v("out"), j.op("athrow")),
        e.ret(ok_cve(e, e.call(e.eval_builtin("codevalue_control_ended"), code_of(e, e.v("out"))))),
    )
    tm.raise_types(e, x, "java", "v", "vebinding", throw_call, panic_call)


def exc_transfer(e, j, out, next_opt, mod):
    """Appends the transfer of the exception on the stack: to the landing `next_opt` (`goto` its label, the
    destination recorded on the builder), or, with none, out of the function (`athrow`)."""
    return e.if_else(
        e.fld(next_opt, "is_some"),
        e.seq(
            e.call_m(mod, "dest_used", e.fld(next_opt, "value")),
            tm.push(e, out, j.jump("goto", e.call_m(mod, "label_of", e.fld(next_opt, "value")))),
        ),
        tm.push(e, out, j.op("athrow")),
    )


def hnew_type(e, x, j):
    """`vt_hnew{cls, params}`: a JDK class's constructor: the arguments converted to `params`, then `new; dup; loads;
    invokespecial <init>`, the object in a fresh local."""
    marker = "vhnew_m"
    cls = in_(e, "cls")
    self_type(
        e,
        x,
        "vt_hnew",
        e.cat(e.s("java constructor of "), ty_desc(e, cls)),
        e.aspect_dispatch(lv(e, marker + "_id"), asp_id(e, "function"), asp_id(e, "bind")),
        tm.no_cast_from(e),
        tm.cast_from_panic(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), marker),
                    is_equal(e, xx(e), cls, acc(e, xx(e), a(e, "other"), marker, "cls")),
                )
            ),
        ),
    )
    x.append(e.impl_interface(e.v("vt_hnew"), t(e, marker), p("cls", cls), p("params", in_(e, "params"))))
    x.append(e.impl_interface(e.v("vt_hnew"), e.mb.eval_aspect_bind(), p("bind", tm.bind_empty(e, "vebinding"))))
    tm.fn_call_impl(
        e,
        x,
        "vt_hnew",
        in_(e, "params"),
        cls,
        [
            e.let("mod", xmod(e)),
            use_unit_opt(e, e.v("mod"), e.call_m(reinterpret(e, cls, "vt_obj"), "unit", e.tup())),
            e.let("__cn", class_of(e, xx(e), cls)),
        ],
        False,
        insts_new=lambda: insts_new(e),
        append_code=lambda out, code: append_code(e, out, code),
        code_of=lambda insts: code_of(e, insts),
        xmod=lambda: xmod(e),
        val_t=cve_t(e),
        val_of=lambda cv: cv,
        operand=lambda xx_, loc_, mod_, ty_, cv: tm.must_ok(e, cast_value(e, xx_, loc_, ty_, cv)),
        varargs=None,
        is_void=lambda ty_: dfalse(e),
        call_void=lambda: [],
        call_valued=lambda: (
            [
                e.let("__rl", fresh_local(e, xmod(e), cls)),
                tm.push(e, e.v("out"), j.type_op("new", e.v("__cn"))),
                tm.push(e, e.v("out"), j.op("dup")),
                e.foreach(e.v("args"), "__ac", load(e, e.v("out"), e.v("__ac"))),
                e.let("__pds", e.list_new(str_(e))),
                e.foreach(in_(e, "params"), "__pt", tm.push(e, e.v("__pds"), desc_of(e, xx(e), e.v("__pt")))),
                tm.push(
                    e, e.v("out"), j.invoke("invokespecial", e.v("__cn"), e.s("<init>"), ctor_desc(e, e.v("__pds")))
                ),
                tm.push(e, e.v("out"), j.local("astore", e.v("__rl"))),
            ],
            vval(e, cls, j.src("local", index=e.v("__rl")), True),
        ),
    )


def decls_x(e, x, j):
    fdep_type(e, x, j)
    static_type(e, x, j)
    record_type(e, x, j)
    tagged_type(e, x, j)
    variant_type(e, x, j)
    method_type(e, x, j)
    object_type(e, x, j)
    mref_type(e, x, j)
    impl_type(e, x, j)
    inew_type(e, x, j)
    hnew_type(e, x, j)
    raise_types(e, x, j)
