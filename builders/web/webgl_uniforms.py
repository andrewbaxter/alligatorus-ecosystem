"""webgl-uniforms.atz: std140 uniform blocks laid out in memory on the llvm target (an `alloc_dep` block of u32
cells) and declared in glsl.

`llvm_fn {mod, name, fields}` lays the block out and yields the lowering wrapper over the block type: in target code
`ub.<field> = ...` stores a scalar, vector or matrix field, `ub.<field>.<i>` is a component's place, `ub.ptr` the
block's address and `ub.size` its byte size (for `bufferData`). `glsl_fn {mod, name, fields}` declares the same
block in a shader (std140)."""

from .. import target_mb as tm
from ..core import values
from ..target_mb import (
    a,
    acc,
    and_b,
    asp_id,
    asp_iface,
    bim,
    body,
    bool_t,
    can_cast_from_self,
    cast_from_self,
    cast_to_panic,
    code_t,
    const_eval_in,
    count_let,
    count_loop,
    cv_no,
    cv_of,
    cve_code,
    cve_has,
    cve_t,
    err_cve,
    fn_impl,
    fn_fails,
    graft,
    has,
    hf_rec,
    in_,
    int_t,
    loc,
    loc_t,
    lookup_v,
    lt,
    lv,
    mk,
    no_cast_to,
    num,
    ok_cve,
    or_b,
    push,
    ret_m,
    self_type,
    str_,
    t,
    fail_err,
    to_str,
    as_er,
    ty,
    unwrap_cve_m,
    unwrap_m,
    xx,
    xx_t,
)

TARGET = "uniforms"

UGFN_KINDS = ["llvm_fn", "glsl_fn"]


def _staged(e, expr):
    return unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), e.stage(expr)))


def _fn_def(e, out, name, arg_type, ret):
    return tm.fn_def(e, out, TARGET, name, arg_type, ret)


def _int_cve(e, value):
    return _staged(e, e.lower(e.mb.as_(value, int_t(e))))


def _elem_type(e, kind):
    return e.call_m(
        e.map_new(
            str_(e),
            ty(e),
            e.p("float", e.lower_v("t_f32")),
            e.p("uint", e.lower_v("t_u32")),
            e.p("int", e.lower_v("t_i32")),
            e.p("bool", e.lower_v("t_i32")),
        ),
        "get",
        kind,
    )


def _block_ptr(e, self_cv):
    """The block's address: the call of its allocation (the dependency `alloc` names, an empty value, defined in the
    module on first use), with the code of `self_cv`."""
    return e.seq(
        e.let(
            "__gv",
            cv_of(
                e,
                cve_code(e, self_cv),
                e.call(e.eval_builtin("value_empty"), in_(e, "alloc")),
            ),
        ),
        e.ret(_staged(e, e.call(graft(e, e.v("__gv")), e.tup()))),
    )


def _place(e, self_cv, kind, byte_offset):
    return e.seq(
        e.let("__et", _elem_type(e, kind)),
        e.let("__pt", e.call(e.lower_v("c_ptr"), e.v("__et"))),
        # The block's address as the field's element pointer: the named conversion, staged over it.
        e.let("__gv", _block_ptr(e, self_cv)),
        e.let("__pc", e.lower_v("c_ptr_cast")),
        e.let(
            "__pv",
            unwrap_cve_m(
                e,
                const_eval_in(
                    e,
                    xx(e),
                    loc(e),
                    e.stage(
                        tm.conv(
                            e,
                            e.lower(e.v("__pc")),
                            graft(e, e.v("__gv")),
                            e.lower(e.v("__pt")),
                        )
                    ),
                ),
            ),
        ),
        # the field's cell: element `byte_offset / 4` after the block's pointer
        e.let("__ix", _int_cve(e, e.mb.operator_div(byte_offset, e.int_of(4)))),
        e.ret(
            unwrap_cve_m(
                e,
                const_eval_in(
                    e,
                    xx(e),
                    loc(e),
                    e.stage(tm.ptr_at(e, graft(e, e.v("__pv")), graft(e, e.v("__ix")))),
                ),
            )
        ),
    )


def module(e):
    x = []
    x.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
    x.append(e.let("glsl", e.import_local("glsl", "glsl-es-3.00.atz")))
    x.append(e.let("values", e.import_local("values", values.FILE)))
    for t_ in ["f32", "i32", "u32", "void"]:
        x.append(e.let("t_" + t_, e.fld(e.v("llvm"), t_)))
    x.append(e.let("c_ptr", e.fld(e.v("llvm"), "h_ptr")))
    x.append(e.let("c_ptr_cast", e.fld(e.v("llvm"), "ptr_cast")))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    tm.def_iface(e, x, "ufield_m")
    tm.def_iface(e, x, "ublock_m", e.p("name", str_(e)))
    tm.def_iface(
        e,
        x,
        "uvec_m",
        e.p("offset", int_t(e)),
        e.p("kind", str_(e)),
        e.p("n", int_t(e)),
        e.p("mat", bool_t(e)),
    )
    tm.def_obj(
        e,
        x,
        "ufield",
        "std140 field",
        e.rec(
            e.p("key", e.mb.types_constkey()),
            e.p("ty", ty(e)),
            e.p("offset", int_t(e)),
            e.p("kind", str_(e)),
            e.p("n", int_t(e)),
            e.p("mat", bool_t(e)),
        ),
    )
    tm.accessor(e, x, "ufield", "key", e.mb.types_constkey())
    tm.accessor(e, x, "ufield", "kind", str_(e))
    for f in ["offset", "n"]:
        tm.accessor(e, x, "ufield", f, int_t(e))
    tm.accessor(e, x, "ufield", "ty", ty(e))
    tm.accessor(e, x, "ufield", "mat", bool_t(e))
    tm.marker_type(e, x, "ufield", "ufield", "ufield_m", e.aspect_dispatch(lv(e, "ufield_m_id")))
    x.append(e.impl_interface(e.v("ufield"), t(e, "ufield_m")))
    tm.def_obj(
        e,
        x,
        "ut_block",
        "std140 block in memory",
        e.rec(
            e.p("name", str_(e)),
            e.p("alloc", ty(e)),
            e.p("size", int_t(e)),
            e.p("fields", e.list_type(t(e, "ufield"))),
        ),
    )
    tm.def_obj(
        e,
        x,
        "ut_vec",
        "std140 vector or matrix field",
        e.rec(
            e.p("alloc", ty(e)),
            e.p("offset", int_t(e)),
            e.p("kind", str_(e)),
            e.p("n", int_t(e)),
            e.p("mat", bool_t(e)),
        ),
    )

    pair_t = e.mb.tuple_of(e.mb.types_constkey(), ty(e))
    _fn_def(
        e,
        x,
        "h_layout",
        e.rec(e.p("xx", xx_t(e)), e.p("fields", e.list_type(pair_t))),
        e.rec(e.p("size", int_t(e)), e.p("fields", e.list_type(t(e, "ufield")))),
    )
    _fn_def(
        e,
        x,
        "h_elements",
        e.rec(e.p("xx", xx_t(e)), e.p("loc", loc_t(e)), e.p("cv", cve_t(e))),
        e.list_type(cve_t(e)),
    )
    fn_fails(e, "h_elements")
    _fn_def(e, x, "h_align", e.rec(e.p("v", int_t(e)), e.p("a", int_t(e))), int_t(e))
    fn_impl(
        e,
        x,
        "h_align",
        body(
            e,
            e.ret(
                e.mb.operator_mul(
                    e.mb.operator_div(
                        e.mb.operator_add(a(e, "v"), e.mb.operator_sub(a(e, "a"), e.int_of(1))),
                        a(e, "a"),
                    ),
                    a(e, "a"),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_elements",
        body(
            e,
            e.let("els", e.list_new(e.mb.types_cve())),
            e.if_only(
                e.not_(cve_has(e, a(e, "cv"))),
                fail_err(e, loc(e), "argument has no value"),
            ),
            e.let("tk", tm.tuple_parts(e, xx(e), loc(e), a(e, "cv"))),
            e.if_only(
                e.not_(e.fld(e.v("tk"), "is_some")),
                fail_err(e, loc(e), "uniforms: fields must be a tuple of (key, type) tuples"),
            ),
            # every element's errors are the call's
            tm.gather_let(e, "__hec"),
            e.foreach(
                e.fld(e.v("tk"), "value"),
                "er",
                e.match_er(
                    e.v("er"),
                    "__r",
                    push(e, e.v("els"), e.v("__r")),
                    e.foreach(e.v("__r"), "__ce", e.push(e.v("__hec"), e.v("__ce"))),
                ),
            ),
            e.if_only(e.not_(e.eq(e.fld(e.v("__hec"), "len"), e.int_of(0))), tm.fail_errs(e, e.v("__hec"))),
            e.ret(e.v("els")),
        ),
    )
    fn_impl(
        e,
        x,
        "h_layout",
        body(
            e,
            e.let("fields", e.list_new(lt(e, "ufield"))),
            e.let("cur", e.rec(e.p("v", e.int_of(0)))),
            e.foreach(
                a(e, "fields"),
                "pr",
                e.seq(
                    e.let("fty", e.mb.field(e.v("pr"), e.n(1))),
                    e.let(
                        "d",
                        e.call(
                            e.lower(e.fld(e.v("glsl"), "desc")),
                            e.rec(e.p("xx", a(e, "xx")), e.p("ty", e.v("fty"))),
                        ),
                    ),
                    e.let("n", e.fld(e.v("d"), "n")),
                    e.let(
                        "align",
                        e.if_else(
                            or_b(
                                e,
                                e.fld(e.v("d"), "mat"),
                                e.mb.operator_ge(e.v("n"), num(e, 3)),
                            ),
                            e.int_of(16),
                            e.if_else(e.eq(e.v("n"), num(e, 2)), e.int_of(8), e.int_of(4)),
                        ),
                    ),
                    e.let(
                        "size",
                        e.if_else(
                            e.fld(e.v("d"), "mat"),
                            e.mb.operator_mul(e.v("n"), e.int_of(16)),
                            e.mb.operator_mul(e.v("n"), e.int_of(4)),
                        ),
                    ),
                    e.let(
                        "offset",
                        hf_rec(
                            e,
                            "h_align",
                            e.p("v", e.fld(e.v("cur"), "v")),
                            e.p("a", e.v("align")),
                        ),
                    ),
                    e.mb.set(
                        e.fld(e.v("cur"), "v"),
                        e.mb.operator_add(e.v("offset"), e.v("size")),
                    ),
                    push(
                        e,
                        e.v("fields"),
                        mk(
                            e,
                            "ufield",
                            e.p("key", e.mb.field(e.v("pr"), e.n(0))),
                            e.p("ty", e.v("fty")),
                            e.p("offset", e.v("offset")),
                            e.p("kind", e.fld(e.v("d"), "kind")),
                            e.p("n", e.v("n")),
                            e.p("mat", e.fld(e.v("d"), "mat")),
                        ),
                    ),
                ),
            ),
            e.ret(
                e.rec(
                    e.p(
                        "size",
                        hf_rec(
                            e,
                            "h_align",
                            e.p("v", e.fld(e.v("cur"), "v")),
                            e.p("a", e.int_of(16)),
                        ),
                    ),
                    e.p("fields", e.v("fields")),
                )
            ),
        ),
    )

    self_type(
        e,
        x,
        "ut_block",
        e.cat(e.s("std140 block "), in_(e, "name")),
        e.aspect_dispatch(lv(e, "ublock_m_id"), asp_id(e, "field")),
        can_cast_from_self(e),
        cast_from_self(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "ublock_m"),
                    e.eq(in_(e, "name"), acc(e, xx(e), a(e, "other"), "ublock_m", "name")),
                )
            ),
        ),
    )
    x.append(e.impl_interface(e.v("ut_block"), t(e, "ublock_m"), e.p("name", in_(e, "name"))))
    x.append(
        e.impl_interface(
            e.v("ut_block"),
            asp_iface(e, "field"),
            e.p(
                "field",
                body(
                    e,
                    e.if_only(
                        tm.key_eq(e, a(e, "key"), "ptr"),
                        ret_m(e, ok_cve(e, _block_ptr(e, a(e, "value")))),
                    ),
                    e.if_only(
                        tm.key_eq(e, a(e, "key"), "size"),
                        ret_m(e, ok_cve(e, _int_cve(e, in_(e, "size")))),
                    ),
                    e.let(
                        "ff",
                        tm.member_find(
                            e, in_(e, "fields"), lt(e, "ufield"), lambda m: e.call_m(m, "key", e.tup()), a(e, "key")
                        ),
                    ),
                    e.if_only(
                        e.fld(e.v("ff"), "is_some"),
                        e.seq(
                            e.let("f", e.fld(e.v("ff"), "value", "m")),
                            e.if_only(
                                and_b(
                                    e,
                                    e.eq(e.call_m(e.v("f"), "n", e.tup()), num(e, 1)),
                                    e.not_(e.call_m(e.v("f"), "mat", e.tup())),
                                ),
                                ret_m(
                                    e,
                                    ok_cve(
                                        e,
                                        _place(
                                            e,
                                            a(e, "value"),
                                            e.call_m(e.v("f"), "kind", e.tup()),
                                            e.call_m(e.v("f"), "offset", e.tup()),
                                        ),
                                    ),
                                ),
                            ),
                            ret_m(
                                e,
                                ok_cve(
                                    e,
                                    cv_of(
                                        e,
                                        cve_code(e, a(e, "value")),
                                        e.call(
                                            e.eval_builtin("value_empty"),
                                            e.mb.as_(
                                                mk(
                                                    e,
                                                    "ut_vec",
                                                    e.p("alloc", in_(e, "alloc")),
                                                    e.p(
                                                        "offset",
                                                        e.call_m(
                                                            e.v("f"),
                                                            "offset",
                                                            e.tup(),
                                                        ),
                                                    ),
                                                    e.p(
                                                        "kind",
                                                        e.call_m(
                                                            e.v("f"),
                                                            "kind",
                                                            e.tup(),
                                                        ),
                                                    ),
                                                    e.p(
                                                        "n",
                                                        e.call_m(e.v("f"), "n", e.tup()),
                                                    ),
                                                    e.p(
                                                        "mat",
                                                        e.call_m(e.v("f"), "mat", e.tup()),
                                                    ),
                                                ),
                                                ty(e),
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
                            e.cat(
                                e.s("uniforms: block "),
                                in_(e, "name"),
                                e.s(" has no field "),
                                tm.key_str(e, a(e, "key")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )

    self_type(
        e,
        x,
        "ut_vec",
        e.cat(
            e.s("std140 "),
            in_(e, "kind"),
            e.s(" field at "),
            to_str(e, in_(e, "offset")),
        ),
        e.aspect_dispatch(lv(e, "uvec_m_id"), asp_id(e, "field"), asp_id(e, "set")),
        can_cast_from_self(e),
        cast_from_self(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "uvec_m"),
                    e.eq(
                        in_(e, "offset"),
                        acc(e, xx(e), a(e, "other"), "uvec_m", "offset"),
                    ),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("ut_vec"),
            t(e, "uvec_m"),
            e.p("offset", in_(e, "offset")),
            e.p("kind", in_(e, "kind")),
            e.p("n", in_(e, "n")),
            e.p("mat", in_(e, "mat")),
        )
    )
    elem_offset = e.if_else(
        in_(e, "mat"),
        e.mb.operator_add(
            in_(e, "offset"),
            e.mb.operator_add(
                e.mb.operator_mul(e.mb.operator_div(e.v("idx"), in_(e, "n")), e.int_of(16)),
                e.mb.operator_mul(e.mb.operator_mod(e.v("idx"), in_(e, "n")), e.int_of(4)),
            ),
        ),
        e.mb.operator_add(in_(e, "offset"), e.mb.operator_mul(e.v("idx"), e.int_of(4))),
    )
    count = e.if_else(in_(e, "mat"), e.mb.operator_mul(in_(e, "n"), in_(e, "n")), in_(e, "n"))
    x.append(
        e.impl_interface(
            e.v("ut_vec"),
            asp_iface(e, "field"),
            e.p(
                "field",
                body(
                    e,
                    e.let(
                        "idx",
                        e.mb.labeled(
                            "__ci",
                            e.seq(
                                e.let("ci", e.rec(e.p("v", e.int_of(0)))),
                                e.mb.loop(
                                    e.seq(
                                        e.if_only(
                                            e.mb.operator_ge(e.fld(e.v("ci"), "v"), count),
                                            ret_m(
                                                e,
                                                err_cve(
                                                    e,
                                                    loc(e),
                                                    e.cat(e.s("uniforms: no component "), tm.key_str(e, a(e, "key"))),
                                                ),
                                            ),
                                        ),
                                        e.if_only(
                                            e.eq(tm.index_key(e, e.fld(e.v("ci"), "v")), a(e, "key")),
                                            e.mb.return_to("__ci", e.fld(e.v("ci"), "v")),
                                        ),
                                        e.incr(e.fld(e.v("ci"), "v")),
                                    )
                                ),
                            ),
                        ),
                    ),
                    e.ret(ok_cve(e, _place(e, a(e, "value"), in_(e, "kind"), elem_offset))),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("ut_vec"),
            e.mb.eval_aspect_set(),
            e.p(
                "set",
                body(
                    e,
                    e.let(
                        "elems",
                        unwrap_m(
                            e,
                            as_er(
                                e,
                                hf_rec(
                                    e,
                                    "h_elements",
                                    e.p("xx", xx(e)),
                                    e.p("loc", loc(e)),
                                    e.p("cv", a(e, "value")),
                                ),
                                e.list_type(cve_t(e)),
                            ),
                            cve_t(e),
                        ),
                    ),
                    count_let(e, "ne"),
                    count_loop(e, "ne", e.v("elems")),
                    e.if_only(
                        e.not_(e.eq(e.fld(e.v("ne"), "v"), count)),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                e.cat(
                                    e.s("uniforms: field takes a tuple of "),
                                    to_str(e, count),
                                    e.s(" components"),
                                ),
                            ),
                        ),
                    ),
                    e.let("out", e.list_new(cve_t(e))),
                    e.let("idxc", e.rec(e.p("v", e.int_of(0)))),
                    # every component is set before any failure leaves: the errors of all of them are the set's
                    tm.gather_let(e, "__usc"),
                    e.foreach(
                        e.v("elems"),
                        "ec",
                        e.seq(
                            e.let("idx", e.fld(e.v("idxc"), "v")),
                            e.let(
                                "pl",
                                _place(e, a(e, "target"), in_(e, "kind"), elem_offset),
                            ),
                            e.let("et", _elem_type(e, in_(e, "kind"))),
                            e.mb.labeled(
                                "__usl",
                                e.seq(
                                    push(
                                        e,
                                        e.v("out"),
                                        tm.unwrap_or(
                                            e,
                                            bim(
                                                e,
                                                e.mb.eval_aspect_set(),
                                                "set",
                                                lookup_v(e, xx(e), e.v("et"), e.mb.eval_aspect_set()),
                                                e.rec(
                                                    e.p("xx", xx(e)),
                                                    e.p("loc", loc(e)),
                                                    e.p("target", e.v("pl")),
                                                    e.p("value", e.v("ec")),
                                                ),
                                            ),
                                            tm.fail_collect(e, "__usc", e.mb.return_label("__usl")),
                                        ),
                                    ),
                                ),
                            ),
                            e.incr(e.fld(e.v("idxc"), "v")),
                        ),
                    ),
                    tm.fail_gathered(e, "__usc", tm.fail_ret(e)),
                    # the tuple's own code first (a literal's parts arrive code-free, their code hoisted into the
                    # literal's), then each component's store
                    e.let("codes", e.list_new(code_t(e), cve_code(e, a(e, "value")))),
                    e.foreach(e.v("out"), "c", push(e, e.v("codes"), cve_code(e, e.v("c")))),
                    e.ret(
                        ok_cve(
                            e,
                            cv_no(
                                e,
                                unwrap_m(
                                    e,
                                    bim(
                                        e,
                                        e.mb.eval_target(),
                                        "seq",
                                        e.fld(xx(e), "target"),
                                        e.rec(
                                            e.p("loc", loc(e)),
                                            e.p("entries", e.v("codes")),
                                        ),
                                    ),
                                    cve_t(e),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )

    x.append(e.finish(e.v("d")))

    top = x
    # The block definitions as host functions over the module objects: `llvm_fn` lays the block out, allocates it
    # (`llvm.alloc_dep` over an array of u32 cells, the size a multiple of 16) and yields the lowering wrapper over
    # `ut_block` (naming the allocation's type), `glsl_fn` declares the uniform block in the shader
    # (`glsl.uniform_block_fn`, std140).
    top.append(e.let("d", e.define()))
    pair_t = e.mb.tuple_of(e.mb.types_constkey(), ty(e))
    _fn_def(
        e,
        top,
        "llvm_fn",
        e.rec(
            e.p("mod", e.fld(e.v("llvm"), "mod_t")),
            e.p("name", str_(e)),
            e.p("fields", e.list_type(pair_t)),
        ),
        e.mb.eval_value(),
    )
    fn_impl(
        e,
        top,
        "llvm_fn",
        body(
            e,
            e.let(
                "layout",
                hf_rec(
                    e,
                    "h_layout",
                    e.p("xx", e.call_m(e.call_m(a(e, "mod"), "m", e.tup()), "xx", e.tup())),
                    e.p("fields", a(e, "fields")),
                ),
            ),
            e.let(
                "alloc",
                e.call(
                    e.lower(e.fld(e.v("llvm"), "h_alloc_dep")),
                    e.rec(
                        e.p("name", a(e, "name")),
                        e.p(
                            "ty",
                            e.call(
                                e.lower(e.fld(e.v("llvm"), "h_array")),
                                e.rec(
                                    e.p("elem", e.lower_v("t_u32")),
                                    e.p("count", e.mb.operator_div(e.fld(e.v("layout"), "size"), e.int_of(4))),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(
                tm.lower_wrap(
                    e,
                    mk(
                        e,
                        "ut_block",
                        e.p("name", a(e, "name")),
                        e.p("alloc", tm.wrap_type(e, e.v("alloc"))),
                        e.p("size", e.fld(e.v("layout"), "size")),
                        e.p("fields", e.fld(e.v("layout"), "fields")),
                    ),
                )
            ),
        ),
    )
    _fn_def(
        e,
        top,
        "glsl_fn",
        e.rec(
            e.p("mod", e.fld(e.v("glsl"), "mod_t")),
            e.p("name", str_(e)),
            e.p("fields", e.list_type(pair_t)),
        ),
        e.mb.eval_value(),
    )
    fn_impl(
        e,
        top,
        "glsl_fn",
        body(
            e,
            e.ret(
                e.call(
                    e.lower(e.fld(e.v("glsl"), "uniform_block_fn")),
                    e.rec(
                        e.p("mod", a(e, "mod")),
                        e.p("name", a(e, "name")),
                        e.p("layout", e.s("std140")),
                        e.p("fields", a(e, "fields")),
                    ),
                )
            ),
        ),
    )
    top.append(e.finish(e.v("d")))
    top.append(e.ret(e.rec(*[e.p(kind, e.v(kind)) for kind in UGFN_KINDS])))
    return top
