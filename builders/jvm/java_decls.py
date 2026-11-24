"""java.atz, part three: the declared types. A function dependency (`func_declare`/`func_impl`) is a class holding
a static `call`; a static (`static_fn`, `static_field`) names a JDK member; a record (`record`, `record_declare` /
`record_impl`) is a class with a public field per key in canonical order (`f0`, `f1`, ...); a tagged union
(`tagged_declare`/`tagged_impl`, options too) a class with an `int tag` and a field per variant with a payload
(`v0`, ...), its constructors `variant{ty, key}`; an interface (`object{name}` then `members{object, methods}`) a JVM
interface, `method_ref{object, name}` its method called with the receiver first, `o.m(args)` a bound method; an
implementation (`impl{name, object, inner, methods}`) a class implementing the interface over an `inner` field, each
method a function dependency over the inner value and the arguments, made by `impl_new{ty}`; `host_class{name}` a
JDK class whose members `members` declares (`java/io/PrintStream`'s `println`). Every declared class is a unit built
when its members are given; a body using the type records the unit among its needs."""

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
from .asm_tables import ACCESS
from .java_core import (
    DEP,
    OBJECT,
    PANIC,
    SORT_REF,
    THROWN,
    append_code,
    code_of,
    cv_of_val,
    default_init,
    desc_of,
    empty_needs,
    fresh_local,
    hf,
    insts_new,
    load,
    store_into,
    unit_of,
    vv,
    vval,
    xmod,
)
from .java_types import _binop, _bool_of_jump, _java_type, bool_t, stand_in_dispatch, string_t

PUBLIC = ACCESS["public"]


def member_t(e):
    return e.rec(p("key", e.mb.types_constkey()), p("name", str_(e)), p("ty", ty(e)))


def members_t(e):
    return e.list_type(member_t(e))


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


def _ensure_local(e, j, out, mod, cv, typ):
    """Statements binding `__ol` to a local holding the value `cv` (its own local, or a fresh one it is stored into);
    the value's code is appended by the caller."""
    return [
        e.let("__ov", vv(e, cv)),
        e.let(
            "__ol",
            j.match(
                e.call_m(e.v("__ov"), "src", e.tup()),
                "__os",
                [("local", e.fld(e.v("__os"), "index"))],
                e.mb.labeled(
                    "__el",
                    e.seq(
                        e.let("__nl", fresh_local(e, mod, typ)),
                        load(e, out, cv),
                        store_into(e, out, e.v("__nl"), typ),
                        e.mb.return_to("__el", e.v("__nl")),
                    ),
                ),
            ),
        ),
    ]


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
    fields = fdep_fields(e)
    def_obj(e, x, "vfdep", "java function dependency", e.rec(*[p(f, ft) for f, ft in fields]))
    x.append(e.impl_interface(e.v("vfdep"), t(e, "vfdep_m"), *[p(f, in_(e, f)) for f, _ in fields]))
    self_type(
        e,
        x,
        "vfdep",
        e.cat(e.s("java function dependency "), in_(e, "name"), e.s(": "), ty_desc(e, in_(e, "ty"))),
        stand_in_dispatch(e, "vfdep_m", in_(e, "ty")),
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
            e.let("mod", xmod(e)),
            e.if_only(
                e.not_(e.eq(e.fld(e.call_m(in_(e, "cell"), "errs", e.tup()), "len"), e.int_of(0))),
                ret_m(e, e.eresult_errs(cve_t(e), e.call_m(in_(e, "cell"), "errs", e.tup()))),
            ),
            e.call_m(e.v("mod"), "use_cell", e.rec(p("cell", in_(e, "cell")), p("loc", loc(e)))),
            e.ret(
                cast_value(
                    e,
                    xx(e),
                    loc(e),
                    a(e, "dest_type"),
                    cv_of_val(
                        e,
                        cve_code(e, a(e, "cv")),
                        in_(e, "ty"),
                        j.src("sym", name=tm.sym_of(e, in_(e, "name"), in_(e, "id"), "$")),
                    ),
                )
            ),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "vfdep_m"),
                    e.eq(in_(e, "id"), acc(e, xx(e), a(e, "other"), "vfdep_m", "id")),
                )
            ),
        ),
    )
    tm.dep_declare_impl(
        e,
        x,
        "vfdep",
        "java",
        declare_fields=(p("cell", tm.cell_new(e, "vcell", e.v("__fid"), a(e, "name"))),),
        compile_body=lambda e, field: tm.dep_compile(
            e, DEP, field, lambda errs: e.seq(e.call_m(field("cell"), "set_errs", errs), e.seq())
        ),
    )


def static_type(e, x, j):
    """`vstatic{owner, name, ty, is_field}`: a JDK static method (its type `ty` a fn type) or static field (a place
    of type `ty`), standing in for `ty`."""
    fields = [("owner", str_(e)), ("name", str_(e)), ("ty", ty(e)), ("is_field", tm.bool_t(e))]
    def_obj(e, x, "vstatic", "java static", e.rec(*[p(f, ft) for f, ft in fields]))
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
                            j.src("smethod", owner=in_(e, "owner"), name=in_(e, "name")),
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
    """`vt_rec{id, sym, named, impl, keys, elems, unit}`: a record class; a record with exactly its keys converts to it
    field by field (a new object), `r.k` reads a field (a place)."""
    keys = in_(e, "keys")
    elems = in_(e, "elems")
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
        [asp_id(e, "field"), asp_id(e, "record")],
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
            tm.push(e, e.v("out"), j.invoke("invokespecial", in_(e, "sym"), e.s("<init>"), e.s("()V"))),
            tm.push(e, e.v("out"), j.local("astore", e.v("__rl"))),
            count_let(e, "fi"),
            tm.zip_lists(
                e,
                e.v("fvs"),
                elems,
                "fv",
                "fty",
                ty(e),
                e.seq(
                    tm.push(e, e.v("out"), j.local("aload", e.v("__rl"))),
                    load(e, e.v("out"), e.v("fv")),
                    tm.push(
                        e,
                        e.v("out"),
                        j.field(
                            "putfield",
                            in_(e, "sym"),
                            e.cat(e.s("f"), e.to_str(e.fld(e.v("fi"), "v"))),
                            desc_of(e, xx(e), e.v("fty")),
                        ),
                    ),
                    e.incr(e.fld(e.v("fi"), "v")),
                ),
            ),
            e.ret(ok_cve(e, cv_of_val(e, code_of(e, e.v("out")), outer(e), j.src("local", index=e.v("__rl")), True))),
        ),
        body(
            e,
            e.if_only(e.not_(has(e, xx(e), a(e, "other"), "vrec_m")), ret_m(e, dfalse(e))),
            e.ret(e.eq(in_(e, "id"), acc(e, xx(e), a(e, "other"), "vrec_m", "id"))),
        ),
        [("keys", keys), ("elems", elems), ("id", in_(e, "id")), ("sym", in_(e, "sym"))],
    )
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
                                                name=e.cat(e.s("f"), e.to_str(e.fld(e.v("ri"), "v"))),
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
                p("keys", e.list_type(e.mb.types_constkey())), p("elems", e.list_type(ty(e))), p("unit", t(e, "vunit"))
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
                    e.mb.set(in_(e, "unit"), e.opt_some(lt(e, "vunit"), a(e, "unit"))),
                    e.mb.set(in_(e, "impl"), e.mb.as_(e.b(True), tm.bool_t(e))),
                )
            ),
        )
    )
    accessor(e, x, "vt_rec", "sym", str_(e))
    accessor(e, x, "vt_rec", "unit", e.call(e.mb.types_option(), t(e, "vunit")))
    # `r.k`: the field, a place over the record's local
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
                    *_ensure_local(e, j, e.v("out"), e.v("mod"), e.v("v"), outer(e)),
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
                                    name=e.cat(e.s("f"), e.to_str(e.v("ix"))),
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


def record_unit(e, j, sym, descs):
    """The class unit of a record `sym` whose fields have the descriptors `descs` (a list of str)."""
    return unit_of(
        e,
        j,
        sym,
        e.mb.labeled(
            "__ru",
            e.seq(
                e.let("__fs", e.list_new(e.lower(e.v("vfield_r_t")))),
                count_let(e, "__fi"),
                e.foreach(
                    descs,
                    "__d",
                    e.seq(
                        tm.push(
                            e,
                            e.v("__fs"),
                            e.mb.as_(
                                e.rec(
                                    p("name", e.cat(e.s("f"), e.to_str(e.fld(e.v("__fi"), "v")))),
                                    p("desc", e.v("__d")),
                                    p("flags", e.int_of(PUBLIC)),
                                ),
                                e.lower(e.v("vfield_r_t")),
                            ),
                        ),
                        e.incr(e.fld(e.v("__fi"), "v")),
                    ),
                ),
                e.mb.return_to(
                    "__ru",
                    e.mb.as_(
                        e.rec(
                            p("name", sym),
                            p("super_name", e.s(OBJECT)),
                            p("interfaces", e.list_new(str_(e))),
                            p("flags", e.int_of(PUBLIC | ACCESS["super"])),
                            p("fields", e.v("__fs")),
                            p(
                                "methods",
                                e.list_new(
                                    e.lower(e.v("vmethod_r_t")),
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
                            ),
                        ),
                        e.lower(e.v("vclass_r_t")),
                    ),
                ),
            ),
        ),
        empty_needs(e),
    )


# --- tagged unions ---


def tagged_type(e, x, j):
    """`vt_tagged{id, sym, named, impl, variants, unit}`: a tagged union class (`int tag`, a payload field per variant
    with one); made by its variant constructors, converting only from itself; `match` compares the tag."""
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
    x.append(
        e.method_impl(
            e.v("vt_tagged"),
            "set_variants",
            e.rec(p("variants", variants_t(e)), p("unit", t(e, "vunit"))),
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
                    e.mb.set(in_(e, "impl"), e.mb.as_(e.b(True), tm.bool_t(e))),
                )
            ),
        )
    )
    picked = [
        e.let("b", tm.unwrap_cve_m(e, cast_value(e, xx(e), loc(e), outer(e), a(e, "base")))),
        e.let("vr", e.call_m(variants, "get", a(e, "variant_index"))),
        e.let("mod", xmod(e)),
        _use_unit(e, e.v("mod"), in_(e, "unit"), ty_desc(e, outer(e))),
        e.let("out", insts_new(e)),
        append_code(e, e.v("out"), cve_code(e, e.v("b"))),
        *_ensure_local(e, j, e.v("out"), e.v("mod"), e.v("b"), outer(e)),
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
                    tm.push(e, e.v("out"), j.field("getfield", in_(e, "sym"), e.s("tag"), e.s("I"))),
                    tm.push(e, e.v("out"), j.insn("push_int", v=a(e, "variant_index"))),
                    e.let("__lt", e.call_m(e.v("mod"), "label_fresh", e.tup())),
                    e.let("__le", e.call_m(e.v("mod"), "label_fresh", e.tup())),
                    tm.push(e, e.v("out"), j.jump("if_icmpeq", e.v("__lt"))),
                    tm.push(e, e.v("out"), j.op("iconst_0")),
                    tm.push(e, e.v("out"), j.jump("goto", e.v("__le"))),
                    tm.push(e, e.v("out"), j.mark(e.v("__lt"))),
                    tm.push(e, e.v("out"), j.op("iconst_1")),
                    tm.push(e, e.v("out"), j.mark(e.v("__le"))),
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
                    e.ret(
                        ok_cve(
                            e,
                            cv_of_val(
                                e,
                                code_of(e, e.v("out")),
                                e.fld(e.v("vr"), "ty"),
                                j.src(
                                    "field",
                                    obj=e.v("__ol"),
                                    owner=in_(e, "sym"),
                                    name=e.cat(e.s("v"), e.to_str(a(e, "variant_index"))),
                                    desc=desc_of(e, xx(e), e.fld(e.v("vr"), "ty")),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def tagged_unit(e, j, sym, descs):
    """The class unit of a tagged union `sym`: `int tag` and a field per variant whose descriptor is not `V`."""
    return unit_of(
        e,
        j,
        sym,
        e.mb.labeled(
            "__tu",
            e.seq(
                e.let(
                    "__fs",
                    e.list_new(
                        e.lower(e.v("vfield_r_t")),
                        e.mb.as_(
                            e.rec(p("name", e.s("tag")), p("desc", e.s("I")), p("flags", e.int_of(PUBLIC))),
                            e.lower(e.v("vfield_r_t")),
                        ),
                    ),
                ),
                count_let(e, "__fi"),
                e.foreach(
                    descs,
                    "__d",
                    e.seq(
                        e.if_only(
                            e.not_(e.eq(e.v("__d"), e.s("V"))),
                            tm.push(
                                e,
                                e.v("__fs"),
                                e.mb.as_(
                                    e.rec(
                                        p("name", e.cat(e.s("v"), e.to_str(e.fld(e.v("__fi"), "v")))),
                                        p("desc", e.v("__d")),
                                        p("flags", e.int_of(PUBLIC)),
                                    ),
                                    e.lower(e.v("vfield_r_t")),
                                ),
                            ),
                        ),
                        e.incr(e.fld(e.v("__fi"), "v")),
                    ),
                ),
                e.mb.return_to(
                    "__tu",
                    e.mb.as_(
                        e.rec(
                            p("name", sym),
                            p("super_name", e.s(OBJECT)),
                            p("interfaces", e.list_new(str_(e))),
                            p("flags", e.int_of(PUBLIC | ACCESS["super"])),
                            p("fields", e.v("__fs")),
                            p(
                                "methods",
                                e.list_new(
                                    e.lower(e.v("vmethod_r_t")),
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
                            ),
                        ),
                        e.lower(e.v("vclass_r_t")),
                    ),
                ),
            ),
        ),
        empty_needs(e),
    )


def variant_type(e, x, j):
    """`vt_variant{ty, key, index, payload}`: the constructor of a variant: a new object with the tag and, for a payload
    not `void`, the converted argument in its field."""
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
            _use_unit(e, e.v("mod"), e.call_m(e.v("tt"), "unit", e.tup()), ty_desc(e, in_(e, "ty"))),
            e.let("out", insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, e.v("v"))),
            e.let("__rl", fresh_local(e, e.v("mod"), in_(e, "ty"))),
            tm.push(e, e.v("out"), j.type_op("new", e.v("sym"))),
            tm.push(e, e.v("out"), j.op("dup")),
            tm.push(e, e.v("out"), j.invoke("invokespecial", e.v("sym"), e.s("<init>"), e.s("()V"))),
            tm.push(e, e.v("out"), j.local("astore", e.v("__rl"))),
            tm.push(e, e.v("out"), j.local("aload", e.v("__rl"))),
            tm.push(e, e.v("out"), j.insn("push_int", v=in_(e, "index"))),
            tm.push(e, e.v("out"), j.field("putfield", e.v("sym"), e.s("tag"), e.s("I"))),
            e.if_only(
                e.not_(has(e, xx(e), in_(e, "payload"), "vvoid_m")),
                e.seq(
                    tm.push(e, e.v("out"), j.local("aload", e.v("__rl"))),
                    load(e, e.v("out"), e.v("v")),
                    tm.push(
                        e,
                        e.v("out"),
                        j.field(
                            "putfield",
                            e.v("sym"),
                            e.cat(e.s("v"), e.to_str(in_(e, "index"))),
                            desc_of(e, xx(e), in_(e, "payload")),
                        ),
                    ),
                ),
            ),
            e.ret(
                ok_cve(e, cv_of_val(e, code_of(e, e.v("out")), in_(e, "ty"), j.src("local", index=e.v("__rl")), True))
            ),
        ),
    )


def empty_callable(e, x, obj, marker, desc, is_equal_, fields, call):
    """A callable type whose value is empty (a const function yields its lowering wrapper)."""
    self_type(
        e,
        x,
        obj,
        desc,
        e.aspect_dispatch(lv(e, marker + "_id"), asp_id(e, "function"), asp_id(e, "bind")),
        tm.no_cast_from(e),
        tm.cast_from_panic(e),
        no_cast_to(e),
        cast_to_panic(e),
        is_equal_,
    )
    x.append(e.impl_interface(e.v(obj), t(e, marker), *[p(k, v) for k, v in fields]))
    x.append(e.impl_interface(e.v(obj), e.mb.eval_aspect_bind(), p("bind", tm.bind_empty(e, "vebinding"))))
    x.append(
        e.impl_interface(
            e.v(obj), asp_iface(e, "function"), p("call", call), p("exception_type", e.option_type_lowered_none())
        )
    )


# --- interfaces, methods, implementations ---


def _member_key(e, m):
    return e.fld(m, "key")


def _member_in(e, members, key):
    return e.fld(tm.member_find(e, members, member_t(e), lambda m: _member_key(e, m), key), "value")


def object_type(e, x, j):
    """`vt_obj{id, name, host, methods, unit}`: a declared interface (`object{name}`, its unit built by `members`) or
    a JDK class (`host_class{name}`, no unit); `o.m` yields the bound method; an implementation converts to it."""
    methods = in_(e, "methods")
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
        [("id", in_(e, "id")), ("name", in_(e, "name"))],
    )
    for o, jump in [("eq", "if_acmpeq"), ("ne", "if_acmpne")]:
        _binop(e, x, j, "vt_obj", o, bool_t(e), lambda out, jump=jump: _bool_of_jump(e, j, out, jump))
    accessor(e, x, "vt_obj", "id", tm.unique_t(e))
    accessor(e, x, "vt_obj", "name", str_(e))
    accessor(e, x, "vt_obj", "host", tm.bool_t(e))
    accessor(e, x, "vt_obj", "methods", members_t(e))
    accessor(e, x, "vt_obj", "unit", e.call(e.mb.types_option(), t(e, "vunit")))
    x.append(
        e.method_impl(
            e.v("vt_obj"),
            "set_methods",
            e.rec(p("methods", members_t(e)), p("unit", e.call(e.mb.types_option(), t(e, "vunit")))),
            e.option_type_none(),
            e.mb.opt_none_type(),
            e.stage(e.seq(e.mb.set(in_(e, "methods"), a(e, "methods")), e.mb.set(in_(e, "unit"), a(e, "unit")))),
        )
    )
    # `o.m`: the method bound to its receiver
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
                                                p("itf", e.not_(in_(e, "host"))),
                                                p("unit", in_(e, "unit")),
                                                p("recv", tm.cv_of(e, code_none(e, loc(e)), cve_value(e, e.v("v")))),
                                            ),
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
                            e.cat(e.s("java: "), in_(e, "name"), e.s(" has no method "), tm.key_str(e, a(e, "key"))),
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
                    desc=desc_of(e, xx(e), e.v("__sig")),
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
            e.match_of(
                unit_opt,
                "__u",
                None,
                p("some", e.seq(e.let("__uu", e.call_m(e.v("mod"), "use_unit", e.v("__u"))))),
                p("none", e.seq()),
            ),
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
        e.not_(e.call_m(oo, "host", e.tup())),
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
            tm.push(e, e.v("out"), j.invoke("invokespecial", e.v("sym"), e.s("<init>"), e.s("()V"))),
            tm.push(e, e.v("out"), j.local("astore", e.v("__rl"))),
            tm.push(e, e.v("out"), j.local("aload", e.v("__rl"))),
            load(e, e.v("out"), e.v("v")),
            tm.push(e, e.v("out"), j.field("putfield", e.v("sym"), e.s("inner"), desc_of(e, xx(e), e.v("inner_t")))),
            e.ret(ok_cve(e, cv_of_val(e, code_of(e, e.v("out")), impl, j.src("local", index=e.v("__rl")), True))),
        ),
    )


# --- throw and panic ---


def raise_types(e, x, j):
    """`throw(v)`: the value, converted to the function's exception type, boxed into an `AtThrown`, moves along the
    exception destination (the landing's label, or `athrow` out of the function); `panic(message)` throws an `AtPanic`.
    """
    for obj, marker, desc in [("vthrow", "vthrow_m", "java throw"), ("vpanic", "vpanic_m", "java panic")]:
        self_type(
            e,
            x,
            obj,
            e.s(desc),
            e.aspect_dispatch(lv(e, marker + "_id"), asp_id(e, "function"), asp_id(e, "bind")),
            tm.no_cast_from(e),
            tm.cast_from_panic(e),
            no_cast_to(e),
            cast_to_panic(e),
            body(e, e.ret(has(e, xx(e), a(e, "other"), marker))),
        )
        x.append(e.impl_interface(e.v(obj), t(e, marker)))
        x.append(e.impl_interface(e.v(obj), e.mb.eval_aspect_bind(), p("bind", tm.bind_empty(e, "vebinding"))))
    exc = e.fld(xx(e), "current_exception_type")
    x.append(
        e.impl_interface(
            e.v("vthrow"),
            asp_iface(e, "function"),
            p(
                "call",
                body(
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
                                        e.mb.return_to(
                                            "__thv",
                                            tm.must_ok(
                                                e, cast_value(e, xx(e), loc(e), e.fld(exc, "value"), a(e, "argument"))
                                            ),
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
                    *wrap_thrown(e, j, e.v("out"), e.v("v")),
                    exc_transfer(e, j, e.v("out"), e.v("dest"), e.v("mod")),
                    e.ret(ok_cve(e, e.call(e.eval_builtin("codevalue_control_ended"), code_of(e, e.v("out"))))),
                ),
            ),
            p("exception_type", e.option_type_lowered_none()),
        )
    )
    x.append(
        e.impl_interface(
            e.v("vpanic"),
            asp_iface(e, "function"),
            p(
                "call",
                body(
                    e,
                    e.let("v", tm.unwrap_cve_m(e, cast_value(e, xx(e), loc(e), string_t(e), a(e, "argument")))),
                    e.let("out", insts_new(e)),
                    append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                    tm.push(e, e.v("out"), j.type_op("new", e.s(PANIC))),
                    tm.push(e, e.v("out"), j.op("dup")),
                    load(e, e.v("out"), e.v("v")),
                    tm.push(
                        e,
                        e.v("out"),
                        j.invoke("invokespecial", e.s(PANIC), e.s("<init>"), e.s("(Ljava/lang/String;)V")),
                    ),
                    tm.push(e, e.v("out"), j.op("athrow")),
                    e.ret(ok_cve(e, e.call(e.eval_builtin("codevalue_control_ended"), code_of(e, e.v("out"))))),
                ),
            ),
            p("exception_type", e.option_type_lowered_none()),
        )
    )


def wrap_thrown(e, j, out, cv):
    """Statements appending the construction of an `AtThrown` over the value `cv` (boxed) to `out`: the exception
    object is left on the stack."""
    return [
        tm.push(e, out, j.type_op("new", e.s(THROWN))),
        tm.push(e, out, j.op("dup")),
        load(e, out, cv),
        e.foreach(hf(e, "h_box", desc_of(e, xx(e), cve_type(e, cv))), "__bi", tm.push(e, out, e.v("__bi"))),
        tm.push(e, out, j.invoke("invokespecial", e.s(THROWN), e.s("<init>"), e.s("(L" + OBJECT + ";)V"))),
    ]


def exc_transfer(e, j, out, next_opt, mod):
    """Appends the transfer of the exception on the stack: to the landing `next_opt` (`goto` its label), or, with
    none, out of the function (`athrow`)."""
    return e.if_else(
        e.fld(next_opt, "is_some"),
        tm.push(e, out, j.jump("goto", e.call_m(mod, "label_of", e.fld(next_opt, "value")))),
        tm.push(e, out, j.op("athrow")),
    )


def unwrap_thrown(e, j, out, mod, exc_local, typ):
    """Statements binding `__ul` to a fresh local holding the exception value of type `typ` unboxed from the
    `AtThrown` in local `exc_local`."""
    return [
        e.let("__ul", fresh_local(e, mod, typ)),
        tm.push(e, out, j.local("aload", exc_local)),
        tm.push(e, out, j.field("getfield", e.s(THROWN), e.s("value"), e.s("L" + OBJECT + ";"))),
        e.foreach(hf(e, "h_unbox", desc_of(e, xx(e), typ)), "__ui", tm.push(e, out, e.v("__ui"))),
        store_into(e, out, e.v("__ul"), typ),
    ]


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
    raise_types(e, x, j)
