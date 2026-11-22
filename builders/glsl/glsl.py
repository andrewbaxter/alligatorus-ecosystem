"""glsl-es-3.00.atz: GLSL ES 3.00 shader target.

Casts between scalar kinds are strict: `as` converts constants (and bound values to their base type) only. Lossy
conversions are methods on scalar values: `wrap(T)` between `int` and `uint`, `trunc(T)` from `float` to an integer
kind, `to_float(float)` from an integer kind. Vectors and matrices construct from components of their own kind (or
constants) only. `struct{name, fields}` is a user struct type, declared in the shader by the module that first
spells it (`gmod.ir`); a record with exactly its fields converts to it.
"""

from .. import target_mb as tm

from ..core import errs, values
from ..target_mb import (
    bind_value_aspects,
    er_str_t,
    bind_fresh_impl,
    lty,
    a,
    acc,
    accessor,
    and_b,
    asp,
    asp_id,
    asp_iface,
    bim,
    bim0,
    binding_drop_body,
    body,
    bool_t,
    can_cast_from_self,
    cast_from_self,
    cast_to_panic,
    cast_value,
    code_none,
    code_t,
    count_let,
    count_loop,
    cv_no,
    cv_of,
    cve_code,
    cve_ended,
    cve_has,
    cve_t,
    cve_type,
    cve_value,
    def_iface,
    def_obj,
    dfalse,
    dtrue,
    err_cve,
    fn_impl,
    fn_fails,
    has,
    has_b,
    hf,
    hf_rec,
    im0,
    in_,
    int_t,
    is_const,
    is_equal,
    is_target_code,
    loc,
    loc_t,
    lookup,
    lookup_v,
    lt,
    lv,
    marker_type,
    method,
    mk,
    mk_arg,
    no_cast_to,
    num,
    ok_cve,
    op,
    op_id,
    op_iface,
    or_b,
    outer,
    push,
    reinterpret,
    ret_m,
    self_type,
    src_type,
    str_,
    structural_exits,
    t,
    target_drop_body,
    fail_err,
    to_str,
    as_er,
    ty,
    ty_desc,
    type_can_cast_from,
    unwrap_cve_m,
    must_ok,
    unwrap_m,
    xx,
    xx_t,
    deferred,
    deferred_m,
    errs_fn,
    fail_if_any,
    er_cve_t,
)

from .glsl_flow import (
    ctl_inst,
    decl_inst,
    def_flow,
    exit_inst,
    inst,
    inst_writes,
    insts_lt,
    insts_new,
    insts_t,
    land_inst,
)

TARGET = "glsl"

KINDS = ["float", "int", "uint", "bool"]

GGFN_KINDS = [
    "func_fn",
    "export_fn",
    "in_fn",
    "out_fn",
    "uniform_block_fn",
    "gl_fn",
    "uniform_fn",
]

GL_VARS = [
    ["gl_Position", "float", "4"],
    ["gl_PointSize", "float", "1"],
    ["gl_VertexID", "int", "1"],
    ["gl_InstanceID", "int", "1"],
    ["gl_FragCoord", "float", "4"],
    ["gl_FrontFacing", "bool", "1"],
    ["gl_PointCoord", "float", "2"],
    ["gl_FragDepth", "float", "1"],
]

BUILTINS = [
    ["radians", "G G"],
    ["degrees", "G G"],
    ["sin", "G G"],
    ["cos", "G G"],
    ["tan", "G G"],
    ["asin", "G G"],
    ["acos", "G G"],
    ["atan", "G G G", "G G"],
    ["sinh", "G G"],
    ["cosh", "G G"],
    ["tanh", "G G"],
    ["asinh", "G G"],
    ["acosh", "G G"],
    ["atanh", "G G"],
    ["pow", "G G G"],
    ["exp", "G G"],
    ["log", "G G"],
    ["exp2", "G G"],
    ["log2", "G G"],
    ["sqrt", "G G"],
    ["inversesqrt", "G G"],
    ["abs", "G G", "GI GI"],
    ["sign", "G G", "GI GI"],
    ["floor", "G G"],
    ["trunc", "G G"],
    ["round", "G G"],
    ["roundEven", "G G"],
    ["ceil", "G G"],
    ["fract", "G G"],
    ["mod", "G G G", "G G F"],
    ["min", "G G G", "G G F", "GI GI GI", "GI GI I", "GU GU GU", "GU GU U"],
    ["max", "G G G", "G G F", "GI GI GI", "GI GI I", "GU GU GU", "GU GU U"],
    [
        "clamp",
        "G G G G",
        "G G F F",
        "GI GI GI GI",
        "GI GI I I",
        "GU GU GU GU",
        "GU GU U U",
    ],
    ["mix", "G G G G", "G G G F", "G G G GB"],
    ["step", "G G G", "G F G"],
    ["smoothstep", "G G G G", "G F F G"],
    ["isnan", "GB G"],
    ["isinf", "GB G"],
    ["floatBitsToInt", "GI G"],
    ["floatBitsToUint", "GU G"],
    ["intBitsToFloat", "G GI"],
    ["uintBitsToFloat", "G GU"],
    ["packSnorm2x16", "U F2"],
    ["packUnorm2x16", "U F2"],
    ["packHalf2x16", "U F2"],
    ["unpackSnorm2x16", "F2 U"],
    ["unpackUnorm2x16", "F2 U"],
    ["unpackHalf2x16", "F2 U"],
    ["length", "F G"],
    ["distance", "F G G"],
    ["dot", "F G G"],
    ["cross", "F3 F3 F3"],
    ["normalize", "G G"],
    ["faceforward", "G G G G"],
    ["reflect", "G G G"],
    ["refract", "G G G F"],
    ["matrixCompMult", "M M M"],
    ["outerProduct", "M V V"],
    ["transpose", "M M"],
    ["determinant", "F M"],
    ["inverse", "M M"],
    ["lessThan", "BV V V", "BV IV IV", "BV UV UV"],
    ["lessThanEqual", "BV V V", "BV IV IV", "BV UV UV"],
    ["greaterThan", "BV V V", "BV IV IV", "BV UV UV"],
    ["greaterThanEqual", "BV V V", "BV IV IV", "BV UV UV"],
    ["equal", "BV V V", "BV IV IV", "BV UV UV", "BV BV BV"],
    ["notEqual", "BV V V", "BV IV IV", "BV UV UV", "BV BV BV"],
    ["any", "B BV"],
    ["all", "B BV"],
    ["not", "BV BV"],
    ["dFdx", "G G"],
    ["dFdy", "G G"],
    ["fwidth", "G G"],
    ["texture", "F4 S F2"],
    ["textureLod", "F4 S F2 F"],
]


def _fn_def(e, out, name, arg_type, ret):
    return tm.fn_def(e, out, TARGET, name, arg_type, ret)


def _gmod_t(e):
    return t(e, "gmod")


def _render_t(e):
    return e.rec(e.p("glsl", str_(e)))


def _desc_t(e):
    return e.rec(e.p("kind", str_(e)), e.p("n", int_t(e)), e.p("mat", bool_t(e)))


def _gval_new(e, ty_, expr):
    return mk(e, "gval", e.p("ty", ty_), e.p("expr", expr), e.p("temp", e.b(False)))


def _gval_temp(e, ty_, name):
    """A value held in a fresh variable of its own, which a binding reuses by name instead of copying."""
    return mk(e, "gval", e.p("ty", ty_), e.p("expr", name), e.p("temp", e.b(True)))


def _gv_expr(e, cve_tp):
    return e.call_m(reinterpret(e, cve_value(e, cve_tp), "gval"), "expr", e.tup())


def _append_code(e, out, code_tp):
    return hf_rec(e, "h_append", e.p("out", out), e.p("code", code_tp))


def _code_of(e, insts):
    return hf(e, "h_code", insts)


def _fresh(e, mod):
    return e.call_m(mod, "fresh", e.tup())


def _xmod(e, ret_inner=None):
    return tm.xmod_of(e, "gtarget", ret_inner)


def _operand(e, xx_, loc_, ty_, cv):
    return hf_rec(e, "h_operand", e.p("xx", xx_), e.p("loc", loc_), e.p("ty", ty_), e.p("cv", cv))


def _operand_er(e, ty_, cv):
    return as_er(e, _operand(e, xx(e), loc(e), ty_, cv), cve_t(e))


def _operand_m(e, ty_, cv):
    return unwrap_cve_m(e, _operand_er(e, ty_, cv))


def _is_glsl(e, xx_, cv):
    return hf_rec(e, "h_is_glsl", e.p("xx", xx_), e.p("cv", cv))


def _ir_of(e, mod, ty_):
    """The glsl spelling of the type `ty_` in the module `mod` (gmod.ir: a struct is declared on first use)."""
    return e.call_m(mod, "ir", ty_)


def _desc_of(e, xx_, ty_):
    return hf_rec(e, "h_desc", e.p("xx", xx_), e.p("ty", ty_))


def _type_of(e, desc):
    return hf(e, "h_type_of", desc)


def _scalar_t(e, kind):
    """`kind`: expr or plain string."""
    if isinstance(kind, str):
        kind = e.s(kind)
    return mk(e, "gt_scalar", e.p("kind", kind))


def _vec_t(e, kind, n):
    return mk(e, "gt_vec", e.p("kind", kind), e.p("n", n))


def _hostop(e, host_fn, op_, *operands):
    """An operator's body: the host function `host_fn` over the module, the operation `op_` and the `operands`."""
    return tm.host_op_cve(e, host_fn, _xmod(e), e.p("op", e.s(op_)), *operands)


def _unary(e, op_):
    return _hostop(e, "h_unop", op_, e.p("ty", outer(e)), e.p("a", a(e, "base")))


def _const_str(e, cv):
    return hf_rec(e, "h_const_str", e.p("xx", xx(e)), e.p("cv", cv))


def _elements(e, argv):
    return hf_rec(e, "h_elements", e.p("xx", xx(e)), e.p("loc", loc(e)), e.p("cv", argv))


def _elements_m(e, argv):
    return unwrap_m(e, as_er(e, _elements(e, argv), e.list_type(e.mb.types_cve())), cve_t(e))


def _def_arith(e, x):
    fn_impl(
        e,
        x,
        "h_arith",
        body(
            e,
            e.let("out", insts_new(e)),
            e.let("ad", _desc_of(e, xx(e), a(e, "self"))),
            e.if_only(
                e.not_(cve_has(e, a(e, "b"))),
                fail_err(e, loc(e), "operand has no value"),
            ),
            e.let("bt0", cve_type(e, a(e, "b"))),
            e.let(
                "bt",
                e.if_else(
                    has(e, xx(e), e.v("bt0"), "gtype"),
                    e.if_else(
                        has(e, xx(e), e.v("bt0"), "ggtype_m"),
                        acc(e, xx(e), e.v("bt0"), "ggtype_m", "base"),
                        e.v("bt0"),
                    ),
                    e.mb.as_(_scalar_t(e, e.fld(e.v("ad"), "kind")), ty(e)),
                ),
            ),
            *deferred(
                e,
                ("av", _operand(e, xx(e), loc(e), a(e, "self"), a(e, "a")), cve_t(e)),
                ("bv", _operand(e, xx(e), loc(e), e.v("bt"), a(e, "b")), cve_t(e)),
            ),
            _append_code(e, e.v("out"), cve_code(e, e.v("av"))),
            _append_code(e, e.v("out"), cve_code(e, e.v("bv"))),
            e.let("bd", _desc_of(e, xx(e), e.v("bt"))),
            e.if_only(
                e.not_(e.eq(e.fld(e.v("ad"), "kind"), e.fld(e.v("bd"), "kind"))),
                fail_err(
                    e,
                    loc(e),
                    e.cat(
                        e.s("glsl: operands of "),
                        a(e, "op"),
                        e.s(" have different component types: "),
                        ty_desc(e, a(e, "self")),
                        e.s(" and "),
                        ty_desc(e, e.v("bt")),
                    ),
                ),
            ),
            e.let("an", e.fld(e.v("ad"), "n")),
            e.let("bn", e.fld(e.v("bd"), "n")),
            e.let("am", e.fld(e.v("ad"), "mat")),
            e.let("bm", e.fld(e.v("bd"), "mat")),
            e.let("rc", e.rec(e.p("v", e.option_type_lowered_none()))),
            e.if_only(
                or_b(
                    e,
                    is_equal(e, xx(e), a(e, "self"), e.v("bt")),
                    or_b(
                        e,
                        e.eq(e.v("bn"), num(e, 1)),
                        and_b(
                            e,
                            e.eq(a(e, "op"), e.s("*")),
                            and_b(
                                e,
                                e.eq(e.v("an"), e.v("bn")),
                                and_b(e, e.v("am"), e.not_(e.v("bm"))),
                            ),
                        ),
                    ),
                ),
                e.mb.set(e.fld(e.v("rc"), "v"), e.option_type_lowered_some(a(e, "self"))),
            ),
            e.if_only(
                and_b(
                    e,
                    e.not_(e.fld(e.v("rc"), "v", "is_some")),
                    or_b(
                        e,
                        e.eq(e.v("an"), num(e, 1)),
                        and_b(
                            e,
                            e.eq(a(e, "op"), e.s("*")),
                            and_b(
                                e,
                                e.eq(e.v("an"), e.v("bn")),
                                and_b(e, e.v("bm"), e.not_(e.v("am"))),
                            ),
                        ),
                    ),
                ),
                e.mb.set(e.fld(e.v("rc"), "v"), e.option_type_lowered_some(e.v("bt"))),
            ),
            e.if_only(
                e.not_(e.fld(e.v("rc"), "v", "is_some")),
                fail_err(
                    e,
                    loc(e),
                    e.cat(
                        e.s("glsl: cannot apply "),
                        a(e, "op"),
                        e.s(" to "),
                        ty_desc(e, a(e, "self")),
                        e.s(" and "),
                        ty_desc(e, e.v("bt")),
                    ),
                ),
            ),
            e.let("res", e.fld(e.v("rc"), "v", "value")),
            e.ret(
                hf_rec(
                    e,
                    "h_stmt",
                    e.p("mod", a(e, "mod")),
                    e.p("out", e.v("out")),
                    e.p("ty", e.v("res")),
                    e.p(
                        "expr",
                        e.cat(
                            _gv_expr(e, e.v("av")),
                            e.s(" "),
                            a(e, "op"),
                            e.s(" "),
                            _gv_expr(e, e.v("bv")),
                        ),
                    ),
                )
            ),
        ),
    )
    # `and`/`or` of bools: the right operand's code runs only when the left one doesn't decide.
    fn_impl(
        e,
        x,
        "h_logic",
        body(
            e,
            e.let("out", insts_new(e)),
            *deferred(
                e,
                ("av", _operand(e, xx(e), loc(e), a(e, "self"), a(e, "a")), cve_t(e)),
                ("bv", _operand(e, xx(e), loc(e), a(e, "self"), a(e, "b")), cve_t(e)),
            ),
            _append_code(e, e.v("out"), cve_code(e, e.v("av"))),
            e.if_only(
                e.not_(is_target_code(e, cve_code(e, e.v("bv")))),
                ret_m(
                    e,
                    hf_rec(
                        e,
                        "h_stmt",
                        e.p("mod", a(e, "mod")),
                        e.p("out", e.v("out")),
                        e.p("ty", a(e, "self")),
                        e.p(
                            "expr",
                            e.cat(
                                _gv_expr(e, e.v("av")),
                                e.s(" "),
                                a(e, "op"),
                                e.s(" "),
                                _gv_expr(e, e.v("bv")),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("r", _fresh(e, a(e, "mod"))),
            push(
                e,
                e.v("out"),
                decl_inst(e, e.dstr("bool"), e.v("r"), _gv_expr(e, e.v("av"))),
            ),
            push(
                e,
                e.v("out"),
                ctl_inst(
                    e,
                    "if",
                    e.cat(
                        e.s("if ("),
                        e.if_else(e.eq(a(e, "op"), e.s("&&")), e.dstr(""), e.dstr("!")),
                        e.v("r"),
                        e.s(") {"),
                    ),
                ),
            ),
            _append_code(e, e.v("out"), cve_code(e, e.v("bv"))),
            push(
                e,
                e.v("out"),
                inst_writes(
                    e,
                    e.cat(e.v("r"), e.s(" = "), _gv_expr(e, e.v("bv")), e.s(";")),
                    e.list_new(str_(e), e.v("r")),
                ),
            ),
            push(e, e.v("out"), ctl_inst(e, "close", "}")),
            e.ret(cv_of(e, _code_of(e, e.v("out")), _gval_temp(e, a(e, "self"), e.v("r")))),
        ),
    )
    # The logical shift of an int: through uint, whose `>>` shifts zeros in.
    fn_impl(
        e,
        x,
        "h_ushr",
        body(
            e,
            e.let("out", insts_new(e)),
            *deferred(
                e,
                ("av", _operand(e, xx(e), loc(e), a(e, "self"), a(e, "a")), cve_t(e)),
                ("bv", _operand(e, xx(e), loc(e), a(e, "self"), a(e, "b")), cve_t(e)),
            ),
            _append_code(e, e.v("out"), cve_code(e, e.v("av"))),
            _append_code(e, e.v("out"), cve_code(e, e.v("bv"))),
            e.ret(
                hf_rec(
                    e,
                    "h_stmt",
                    e.p("mod", a(e, "mod")),
                    e.p("out", e.v("out")),
                    e.p("ty", a(e, "self")),
                    e.p(
                        "expr",
                        e.cat(
                            e.s("int(uint("),
                            _gv_expr(e, e.v("av")),
                            e.s(") >> "),
                            _gv_expr(e, e.v("bv")),
                            e.s(")"),
                        ),
                    ),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_cmp",
        body(
            e,
            e.let("out", insts_new(e)),
            *deferred(
                e,
                ("av", _operand(e, xx(e), loc(e), a(e, "self"), a(e, "a")), cve_t(e)),
                ("bv", _operand(e, xx(e), loc(e), a(e, "self"), a(e, "b")), cve_t(e)),
            ),
            _append_code(e, e.v("out"), cve_code(e, e.v("av"))),
            _append_code(e, e.v("out"), cve_code(e, e.v("bv"))),
            e.ret(
                hf_rec(
                    e,
                    "h_stmt",
                    e.p("mod", a(e, "mod")),
                    e.p("out", e.v("out")),
                    e.p("ty", e.mb.as_(_scalar_t(e, "bool"), ty(e))),
                    e.p(
                        "expr",
                        e.cat(
                            _gv_expr(e, e.v("av")),
                            e.s(" "),
                            a(e, "op"),
                            e.s(" "),
                            _gv_expr(e, e.v("bv")),
                        ),
                    ),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_unop",
        body(
            e,
            e.let("out", insts_new(e)),
            e.let("av", _operand(e, xx(e), loc(e), a(e, "ty"), a(e, "a"))),
            _append_code(e, e.v("out"), cve_code(e, e.v("av"))),
            e.ret(
                hf_rec(
                    e,
                    "h_stmt",
                    e.p("mod", a(e, "mod")),
                    e.p("out", e.v("out")),
                    e.p("ty", a(e, "ty")),
                    e.p("expr", e.cat(a(e, "op"), _gv_expr(e, e.v("av")))),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_construct",
        body(
            e,
            e.let("mod", a(e, "mod")),
            e.let("td", _desc_of(e, xx(e), a(e, "ty"))),
            e.let("elems", _elements(e, a(e, "argument"))),
            e.let("out", insts_new(e)),
            # the tuple's own code first (a literal's parts arrive code-free, their code hoisted into the literal's)
            _append_code(e, e.v("out"), cve_code(e, a(e, "argument"))),
            e.let("exprs", e.list_new(str_(e))),
            e.let(
                "st",
                e.rec(
                    e.p("n", e.int_of(0)),
                    e.p("comps", e.int_of(0)),
                    e.p("mat", e.int_of(0)),
                ),
            ),
            e.let("__ec", e.call(errs_fn(e, "collector"), e.tup())),
            e.let("__cr", e.map_new(str_(e), er_cve_t(e))),
            e.let("__ct", e.map_new(str_(e), ty(e))),
            e.let("ci", e.rec(e.p("v", e.int_of(0)))),
            # Every argument checked and converted first; its errors, and the others', thrown together.
            e.foreach(
                e.v("elems"),
                "ec",
                e.seq(
                    e.if_else(
                        e.not_(cve_has(e, e.v("ec"))),
                        e.call(
                            errs_fn(e, "add"),
                            e.tup(e.v("__ec"), err_cve(e, loc(e), "argument has no value")),
                        ),
                        e.seq(
                            e.let("et0", cve_type(e, e.v("ec"))),
                            e.let(
                                "et",
                                e.if_else(
                                    has(e, xx(e), e.v("et0"), "gtype"),
                                    e.if_else(
                                        has(e, xx(e), e.v("et0"), "ggtype_m"),
                                        acc(e, xx(e), e.v("et0"), "ggtype_m", "base"),
                                        e.v("et0"),
                                    ),
                                    e.mb.as_(_scalar_t(e, e.fld(e.v("td"), "kind")), ty(e)),
                                ),
                            ),
                            e.let("r", as_er(e, _operand(e, xx(e), loc(e), e.v("et"), e.v("ec")), cve_t(e))),
                            e.call(errs_fn(e, "add"), e.tup(e.v("__ec"), e.v("r"))),
                            e.let("ed", _desc_of(e, xx(e), e.v("et"))),
                            e.if_only(
                                e.not_(e.eq(e.fld(e.v("ed"), "kind"), e.fld(e.v("td"), "kind"))),
                                e.call(
                                    errs_fn(e, "add"),
                                    e.tup(
                                        e.v("__ec"),
                                        err_cve(
                                            e,
                                            loc(e),
                                            e.cat(
                                                e.s("glsl: "),
                                                ty_desc(e, a(e, "ty")),
                                                e.s(" constructs from "),
                                                e.fld(e.v("td"), "kind"),
                                                e.s(" components, not "),
                                                ty_desc(e, e.v("et")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            e.call_m(e.v("__cr"), "put", e.tup(to_str(e, e.fld(e.v("ci"), "v")), e.v("r"))),
                            e.call_m(e.v("__ct"), "put", e.tup(to_str(e, e.fld(e.v("ci"), "v")), e.v("et"))),
                        ),
                    ),
                    e.incr(e.fld(e.v("ci"), "v")),
                ),
            ),
            fail_if_any(e, e.v("__ec")),
            e.let("cj", e.rec(e.p("v", e.int_of(0)))),
            e.foreach(
                e.v("elems"),
                "_",
                e.seq(
                    e.let("ck", to_str(e, e.fld(e.v("cj"), "v"))),
                    e.let("ev", must_ok(e, e.call_m(e.v("__cr"), "get", e.v("ck")))),
                    e.let("et", e.call_m(e.v("__ct"), "get", e.v("ck"))),
                    e.let("ed", _desc_of(e, xx(e), e.v("et"))),
                    _append_code(e, e.v("out"), cve_code(e, e.v("ev"))),
                    push(e, e.v("exprs"), _gv_expr(e, e.v("ev"))),
                    e.if_only(
                        e.fld(e.v("ed"), "mat"),
                        e.mb.set(e.fld(e.v("st"), "mat"), e.int_of(1)),
                    ),
                    e.mb.set(
                        e.fld(e.v("st"), "comps"),
                        e.mb.operator_add(
                            e.fld(e.v("st"), "comps"),
                            hf_rec(
                                e,
                                "h_components",
                                e.p("xx", xx(e)),
                                e.p("ty", e.v("et")),
                            ),
                        ),
                    ),
                    e.incr(e.fld(e.v("st"), "n")),
                    e.incr(e.fld(e.v("cj"), "v")),
                ),
            ),
            e.let(
                "want",
                hf_rec(e, "h_components", e.p("xx", xx(e)), e.p("ty", a(e, "ty"))),
            ),
            e.let("n", e.fld(e.v("st"), "n")),
            e.let("comps", e.fld(e.v("st"), "comps")),
            e.let(
                "ok",
                e.if_else(
                    e.eq(e.v("n"), num(e, 1)),
                    or_b(
                        e,
                        e.eq(e.v("comps"), num(e, 1)),
                        or_b(
                            e,
                            e.mb.operator_ge(e.v("comps"), e.v("want")),
                            e.eq(e.fld(e.v("st"), "mat"), num(e, 1)),
                        ),
                    ),
                    and_b(
                        e,
                        e.eq(e.v("comps"), e.v("want")),
                        e.eq(e.fld(e.v("st"), "mat"), num(e, 0)),
                    ),
                ),
            ),
            e.if_only(
                e.not_(e.v("ok")),
                fail_err(
                    e,
                    loc(e),
                    e.cat(
                        e.s("glsl: "),
                        ty_desc(e, a(e, "ty")),
                        e.s(" constructor needs "),
                        to_str(e, e.v("want")),
                        e.s(" components but got "),
                        to_str(e, e.v("comps")),
                    ),
                ),
            ),
            e.ret(
                hf_rec(
                    e,
                    "h_stmt",
                    e.p("mod", e.v("mod")),
                    e.p("out", e.v("out")),
                    e.p("ty", a(e, "ty")),
                    e.p(
                        "expr",
                        e.cat(
                            _ir_of(e, e.v("mod"), a(e, "ty")),
                            e.s("("),
                            e.join(e.v("exprs"), ", "),
                            e.s(")"),
                        ),
                    ),
                )
            ),
        ),
    )


def _bind_impl(e, x, obj):
    bind_fresh_impl(
        e,
        x,
        obj,
        lambda br_t: unwrap_m(
            e,
            as_er(e, _operand(e, xx(e), loc(e), outer(e), a(e, "cv")), cve_t(e)),
            br_t,
        ),
        insts_new,
        _append_code,
        _code_of,
        lambda v: reinterpret(e, cve_value(e, v), "gval"),
        lambda br_t: _fresh(e, _xmod(e, br_t)),
        lambda r, v, vo: decl_inst(
            e,
            _ir_of(e, _xmod(e, e.mb.types_bind_result()), outer(e)),
            r,
            _gv_expr(e, v),
        ),
        lambda r: mk(e, "gbinding", e.p("ty", outer(e)), e.p("name", r)),
    )


def _binop(e, host_fn, op_):
    """A binary operator's body: the host function `host_fn` (`h_arith`, `h_cmp`) over the operands, with `op_`."""
    return _hostop(
        e,
        host_fn,
        op_,
        e.p("self", outer(e)),
        e.p("a", a(e, "base")),
        e.p("b", a(e, "reference")),
    )


def _assign(e, target, value):
    """`target = value;`, assigning the variables `target` names (its identifiers but members)."""
    return inst_writes(
        e,
        e.cat(_gv_expr(e, target), e.s(" = "), _gv_expr(e, value), e.s(";")),
        hf(e, "h_flow_ids", _gv_expr(e, target)),
    )


def _set_impl(e, x, obj):
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_set(),
            e.p(
                "set",
                body(
                    e,
                    *deferred_m(
                        e,
                        cve_t(e),
                        ("t", _operand_er(e, outer(e), a(e, "target"))),
                        ("v", _operand_er(e, outer(e), a(e, "value"))),
                    ),
                    e.let("out", insts_new(e)),
                    _append_code(e, e.v("out"), cve_code(e, e.v("t"))),
                    _append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                    push(e, e.v("out"), _assign(e, e.v("t"), e.v("v"))),
                    e.ret(ok_cve(e, cv_no(e, _code_of(e, e.v("out"))))),
                ),
            ),
        )
    )


def _construct(e, cv):
    """Constructs a value of the type (`outer`) from `cv`: a glsl value, a constant or a tuple of them."""
    return tm.host_op_cve(e, "h_construct", _xmod(e), e.p("ty", outer(e)), e.p("argument", cv))


def _constructible(e, src):
    """Whether `src` values construct values of this type: glsl values, constants and tuples."""
    return or_b(
        e,
        is_const(e, xx(e), src),
        or_b(
            e,
            has(e, xx(e), src, "gtype"),
            e.fld(tm.tuple_types(e, xx(e), src), "is_some"),
        ),
    )


def _construct_casts(e):
    """can_cast_from / cast_from of a vector or matrix type: a cast constructs the value."""
    return [
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), src_type(e)),
                    _constructible(e, src_type(e)),
                )
            ),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.ret(_construct(e, a(e, "cv"))),
        ),
    ]


def _conv_methods(e, x):
    """The lossy conversions as methods on scalar values: `wrap(T)` between the integer kinds, `trunc(T)` from float
    to an integer kind, `to_float(float)` from any numeric kind; each a GLSL constructor call. One bound method type
    each (`gconv_wrap`, `gconv_trunc`, `gconv_to_float`).
    """
    to = e.v("to")

    def kind_in(k, *kinds):
        c = e.eq(k, e.s(kinds[0]))
        for other in kinds[1:]:
            c = or_b(e, c, e.eq(k, e.s(other)))
        return c

    def conversion(op_, ok):
        """The bound method type `gconv_<op_>`: its call takes the scalar target type `to`; `ok(sk, tk)` is whether
        the operation converts the source kind `sk` to the target kind `tk`."""
        obj = "gconv_" + op_
        tm.method_type(e, x, obj, "glsl conversion " + op_)
        x.append(
            e.impl_interface(
                e.v(obj),
                asp_iface(e, "function"),
                e.p(
                    "call",
                    body(
                        e,
                        *tm.const_type_arg(e, "glsl conversion", a(e, "argument"), "to"),
                        e.let(
                            "rc",
                            cv_of(
                                e,
                                cve_code(e, a(e, "function")),
                                cve_value(e, tm.recv_of(e)),
                            ),
                        ),
                        e.let("st0", cve_type(e, e.v("rc"))),
                        e.let(
                            "st",
                            e.if_else(
                                has(e, xx(e), e.v("st0"), "ggtype_m"),
                                acc(e, xx(e), e.v("st0"), "ggtype_m", "base"),
                                e.v("st0"),
                            ),
                        ),
                        e.if_only(
                            e.not_(has(e, xx(e), to, "gscalar")),
                            ret_m(
                                e,
                                err_cve(
                                    e,
                                    loc(e),
                                    e.cat(
                                        e.s("glsl: " + op_ + " converts to a scalar type, not "),
                                        ty_desc(e, to),
                                    ),
                                ),
                            ),
                        ),
                        e.let("sk", acc(e, xx(e), e.v("st"), "gscalar", "kind")),
                        e.let("tk", acc(e, xx(e), to, "gscalar", "kind")),
                        e.if_only(
                            e.not_(ok(e.v("sk"), e.v("tk"))),
                            ret_m(
                                e,
                                err_cve(
                                    e,
                                    loc(e),
                                    e.cat(
                                        e.s("glsl: no conversion " + op_ + " from "),
                                        e.v("sk"),
                                        e.s(" to "),
                                        e.v("tk"),
                                    ),
                                ),
                            ),
                        ),
                        e.let("v", _operand_m(e, e.v("st"), e.v("rc"))),
                        e.if_only(e.eq(e.v("sk"), e.v("tk")), ret_m(e, ok_cve(e, e.v("v")))),
                        e.let("out", insts_new(e)),
                        _append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                        e.ret(
                            ok_cve(
                                e,
                                hf_rec(
                                    e,
                                    "h_stmt",
                                    e.p("mod", _xmod(e)),
                                    e.p("out", e.v("out")),
                                    e.p("ty", to),
                                    e.p(
                                        "expr",
                                        e.cat(
                                            _ir_of(e, _xmod(e), to),
                                            e.s("("),
                                            _gv_expr(e, e.v("v")),
                                            e.s(")"),
                                        ),
                                    ),
                                ),
                            )
                        ),
                    ),
                ),
                e.p("exception_type", e.option_type_lowered_none()),
            )
        )

    conversion(
        "wrap",
        lambda sk, tk: and_b(e, kind_in(sk, "int", "uint"), kind_in(tk, "int", "uint")),
    )
    conversion(
        "trunc",
        lambda sk, tk: and_b(e, e.eq(sk, e.s("float")), kind_in(tk, "int", "uint")),
    )
    conversion(
        "to_float",
        lambda sk, tk: and_b(e, kind_in(sk, "int", "uint", "float"), e.eq(tk, e.s("float"))),
    )

    def when(m):
        k = in_(e, "kind")
        if m == "wrap":
            return kind_in(k, "int", "uint")
        if m == "trunc":
            return e.eq(k, e.s("float"))
        return kind_in(k, "int", "uint", "float")

    tm.method_fields(
        e,
        x,
        "gt_scalar",
        [
            ("wrap", "gconv_wrap"),
            ("trunc", "gconv_trunc"),
            ("to_float", "gconv_to_float"),
        ],
        when=when,
    )


def _vec_ir(e, kind, n):
    return e.cat(
        e.if_else(
            e.eq(kind, e.s("float")),
            e.dstr(""),
            e.if_else(
                e.eq(kind, e.s("int")),
                e.dstr("i"),
                e.if_else(e.eq(kind, e.s("uint")), e.dstr("u"), e.dstr("b")),
            ),
        ),
        e.s("vec"),
        to_str(e, n),
    )


def _swizzle_stmts(e, fail):
    """Statements binding `sw` to the swizzle the field key names (its letters counted in `st.len`), else leaving
    by `fail(message)`."""
    return [
        e.let(
            "sw",
            tm.key_name(
                e,
                a(e, "key"),
                fail,
                "glsl: a swizzle is a string of component letters",
            ),
        ),
        e.let(
            "sets",
            e.list_new(str_(e), e.s("xyzw"), e.s("rgba"), e.s("stpq")),
        ),
        e.foreach(
            e.call(e.mb.eval_str_utf8(), e.v("sw")),
            "b",
            e.seq(
                e.incr(e.fld(e.v("st"), "len")),
                e.let("hit", e.rec(e.p("v", e.int_of(0)))),
                e.foreach(
                    e.v("sets"),
                    "set",
                    e.seq(
                        e.let("i", e.rec(e.p("v", e.int_of(0)))),
                        e.foreach(
                            e.call(e.mb.eval_str_utf8(), e.v("set")),
                            "c",
                            e.seq(
                                e.if_only(
                                    and_b(
                                        e,
                                        e.eq(e.v("c"), e.v("b")),
                                        e.mb.operator_lt(
                                            e.fld(e.v("i"), "v"),
                                            in_(e, "n"),
                                        ),
                                    ),
                                    e.mb.set(e.fld(e.v("hit"), "v"), num(e, 1)),
                                ),
                                e.incr(e.fld(e.v("i"), "v")),
                            ),
                        ),
                    ),
                ),
                e.if_only(
                    e.eq(e.fld(e.v("hit"), "v"), num(e, 0)),
                    e.mb.set(e.fld(e.v("st"), "bad"), e.int_of(1)),
                ),
            ),
        ),
        e.if_only(
            or_b(
                e,
                e.eq(e.fld(e.v("st"), "bad"), num(e, 1)),
                or_b(
                    e,
                    e.eq(e.fld(e.v("st"), "len"), num(e, 0)),
                    e.mb.operator_gt(e.fld(e.v("st"), "len"), num(e, 4)),
                ),
            ),
            fail(
                e.cat(
                    e.s("glsl: invalid swizzle ."),
                    e.v("sw"),
                    e.s(" on "),
                    ty_desc(e, outer(e)),
                ),
            ),
        ),
    ]


def _def_types(e, x):
    num_ops = [["add", "+"], ["sub", "-"], ["mul", "*"], ["div", "/"]]
    int_ops = [
        ["mod", "%"],
        ["and", "&"],
        ["or", "|"],
        ["xor", "^"],
        ["shl", "<<"],
        ["shr", ">>"],
    ]
    cmp_ops = [["lt", "<"], ["le", "<="], ["gt", ">"], ["ge", ">="]]
    eq_ops = [["eq", "=="], ["ne", "!="]]
    bool_ops = [["and", "&&"], ["or", "||"]]

    ids = []
    ids.append(lv(e, "gtype_id"))
    ids.append(lv(e, "gscalar_id"))
    for op_ in num_ops:
        ids.append(op_id(e, op_[0]))
    for op_ in int_ops:
        ids.append(op_id(e, op_[0]))
    for op_ in cmp_ops:
        ids.append(op_id(e, op_[0]))
    for op_ in eq_ops:
        ids.append(op_id(e, op_[0]))
    ids.append(op_id(e, "ushr"))
    ids.append(op_id(e, "neg"))
    ids.append(op_id(e, "bit_not"))
    ids.append(asp_id(e, "bind"))
    ids.append(asp_id(e, "set"))
    ids.append(asp_id(e, "field"))
    self_type(
        e,
        x,
        "gt_scalar",
        in_(e, "kind"),
        e.aspect_dispatch(*ids),
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), src_type(e)),
                    e.if_else(
                        e.eq(in_(e, "kind"), e.s("bool")),
                        has_b(e, xx(e), src_type(e), e.eval_builtin("aspect_bool_const")),
                        is_const(e, xx(e), src_type(e)),
                    ),
                )
            ),
        ),
        body(
            e,
            e.let("st", cve_type(e, a(e, "cv"))),
            e.if_only(is_equal(e, xx(e), outer(e), e.v("st")), ret_m(e, ok_cve(e, a(e, "cv")))),
            e.seq(
                e.if_only(
                    e.eq(in_(e, "kind"), e.s("bool")),
                    e.seq(
                        e.if_only(
                            e.not_(
                                has_b(
                                    e,
                                    xx(e),
                                    e.v("st"),
                                    e.eval_builtin("aspect_bool_const"),
                                )
                            ),
                            ret_m(e, err_cve(e, loc(e), "glsl: expected a boolean")),
                        ),
                        ret_m(
                            e,
                            ok_cve(
                                e,
                                cv_of(
                                    e,
                                    cve_code(e, a(e, "cv")),
                                    _gval_new(
                                        e,
                                        outer(e),
                                        e.if_else(
                                            bim(
                                                e,
                                                e.eval_builtin("aspect_bool_const"),
                                                "get",
                                                lookup_v(
                                                    e,
                                                    xx(e),
                                                    e.v("st"),
                                                    e.eval_builtin("aspect_bool_const"),
                                                ),
                                                cve_value(e, a(e, "cv")),
                                            ),
                                            e.dstr("true"),
                                            e.dstr("false"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                e.if_only(
                    e.not_(is_const(e, xx(e), e.v("st"))),
                    ret_m(
                        e,
                        err_cve(
                            e,
                            loc(e),
                            e.cat(
                                e.s("glsl: no cast from "),
                                ty_desc(e, e.v("st")),
                                e.s(" to "),
                                in_(e, "kind"),
                                e.s(": use wrap, trunc or to_float"),
                            ),
                        ),
                    ),
                ),
                e.let(
                    "d",
                    e.call(
                        e.eval_builtin("const_numeric_to_double"),
                        e.rec(e.p("xx", xx(e)), e.p("value", cve_value(e, a(e, "cv")))),
                    ),
                ),
                e.if_only(
                    e.eq(in_(e, "kind"), e.s("float")),
                    ret_m(
                        e,
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                cve_code(e, a(e, "cv")),
                                _gval_new(e, outer(e), hf(e, "h_float_lit", e.v("d"))),
                            ),
                        ),
                    ),
                ),
                e.let("l", e.call_m(e.v("d"), "trunc", e.mb.types_long())),
                e.if_only(
                    e.not_(e.eq(e.call_m(e.v("l"), "to_float", e.types_double()), e.v("d"))),
                    ret_m(e, err_cve(e, loc(e), "glsl: integer literal is not integral")),
                ),
                e.if_only(
                    and_b(
                        e,
                        e.eq(in_(e, "kind"), e.s("uint")),
                        e.mb.operator_lt(e.v("d"), num(e, 0)),
                    ),
                    ret_m(e, err_cve(e, loc(e), "glsl: uint literal is negative")),
                ),
                e.if_only(
                    or_b(
                        e,
                        and_b(
                            e,
                            e.eq(in_(e, "kind"), e.s("uint")),
                            e.mb.operator_gt(e.v("d"), num(e, 2**32 - 1)),
                        ),
                        and_b(
                            e,
                            e.eq(in_(e, "kind"), e.s("int")),
                            or_b(
                                e,
                                e.mb.operator_lt(e.v("d"), num(e, -(2**31))),
                                e.mb.operator_gt(e.v("d"), num(e, 2**31 - 1)),
                            ),
                        ),
                    ),
                    ret_m(
                        e,
                        err_cve(
                            e,
                            loc(e),
                            e.cat(
                                e.s("glsl: literal is out of the range of "),
                                in_(e, "kind"),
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
                            cve_code(e, a(e, "cv")),
                            _gval_new(
                                e,
                                outer(e),
                                e.cat(
                                    to_str(e, e.v("l")),
                                    e.if_else(
                                        e.eq(in_(e, "kind"), e.s("uint")),
                                        e.dstr("u"),
                                        e.dstr(""),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "gscalar"),
                    e.eq(acc(e, xx(e), a(e, "other"), "gscalar", "kind"), in_(e, "kind")),
                )
            ),
        ),
    )
    x.append(e.impl_interface(e.v("gt_scalar"), t(e, "gtype"), e.p("ir", in_(e, "kind"))))
    x.append(e.impl_interface(e.v("gt_scalar"), t(e, "gscalar"), e.p("kind", in_(e, "kind"))))
    for op_ in num_ops:
        op(
            e,
            x,
            "gt_scalar",
            op_[0],
            e.if_else(
                e.eq(in_(e, "kind"), e.s("bool")),
                err_cve(e, loc(e), "glsl: arithmetic on bool"),
                _binop(e, "h_arith", op_[1]),
            ),
        )
    for op_ in int_ops:
        text = op_[1]
        on_bool = err_cve(e, loc(e), "glsl: " + text + " on bool")
        for bop in bool_ops:
            if bop[0] == op_[0]:
                on_bool = _binop(e, "h_logic", bop[1])
        op(
            e,
            x,
            "gt_scalar",
            op_[0],
            e.if_else(
                e.eq(in_(e, "kind"), e.s("bool")),
                on_bool,
                e.if_else(
                    e.eq(in_(e, "kind"), e.s("float")),
                    err_cve(e, loc(e), "glsl: " + text + " on float"),
                    _binop(e, "h_arith", text),
                ),
            ),
        )
    op(
        e,
        x,
        "gt_scalar",
        "ushr",
        e.if_else(
            or_b(e, e.eq(in_(e, "kind"), e.s("bool")), e.eq(in_(e, "kind"), e.s("float"))),
            err_cve(e, loc(e), "glsl: logical shift of a non-integer"),
            e.if_else(
                e.eq(in_(e, "kind"), e.s("uint")),
                _binop(e, "h_arith", ">>"),
                as_er(
                    e,
                    hf_rec(
                        e,
                        "h_ushr",
                        e.p("xx", xx(e)),
                        e.p("loc", loc(e)),
                        e.p("mod", _xmod(e)),
                        e.p("self", outer(e)),
                        e.p("a", a(e, "base")),
                        e.p("b", a(e, "reference")),
                    ),
                    cve_t(e),
                ),
            ),
        ),
    )
    for op_ in cmp_ops:
        op(
            e,
            x,
            "gt_scalar",
            op_[0],
            e.if_else(
                e.eq(in_(e, "kind"), e.s("bool")),
                err_cve(e, loc(e), "glsl: ordering comparison on bool"),
                _binop(e, "h_cmp", op_[1]),
            ),
        )
    for op_ in eq_ops:
        op(e, x, "gt_scalar", op_[0], _binop(e, "h_cmp", op_[1]))
    op(
        e,
        x,
        "gt_scalar",
        "neg",
        e.if_else(
            e.eq(in_(e, "kind"), e.s("bool")),
            err_cve(e, loc(e), "glsl: negating a bool"),
            _unary(e, "-"),
        ),
    )
    op(
        e,
        x,
        "gt_scalar",
        "bit_not",
        e.if_else(
            e.eq(in_(e, "kind"), e.s("bool")),
            _unary(e, "!"),
            e.if_else(
                e.eq(in_(e, "kind"), e.s("float")),
                err_cve(e, loc(e), "glsl: bitwise not on float"),
                _unary(e, "~"),
            ),
        ),
    )
    _bind_impl(e, x, "gt_scalar")
    _set_impl(e, x, "gt_scalar")

    ids = []
    ids.append(lv(e, "gtype_id"))
    ids.append(lv(e, "gvec_id"))
    for op_ in num_ops:
        ids.append(op_id(e, op_[0]))
    for op_ in int_ops:
        ids.append(op_id(e, op_[0]))
    for op_ in eq_ops:
        ids.append(op_id(e, op_[0]))
    ids.append(op_id(e, "neg"))
    ids.append(op_id(e, "bit_not"))
    ids.append(asp_id(e, "bind"))
    ids.append(asp_id(e, "set"))
    ids.append(asp_id(e, "field"))
    self_type(
        e,
        x,
        "gt_vec",
        _vec_ir(e, in_(e, "kind"), in_(e, "n")),
        e.aspect_dispatch(*ids),
        *_construct_casts(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "gvec"),
                    and_b(
                        e,
                        e.eq(acc(e, xx(e), a(e, "other"), "gvec", "kind"), in_(e, "kind")),
                        e.eq(acc(e, xx(e), a(e, "other"), "gvec", "n"), in_(e, "n")),
                    ),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("gt_vec"),
            t(e, "gtype"),
            e.p("ir", _vec_ir(e, in_(e, "kind"), in_(e, "n"))),
        )
    )
    x.append(
        e.impl_interface(
            e.v("gt_vec"),
            t(e, "gvec"),
            e.p("kind", in_(e, "kind")),
            e.p("n", in_(e, "n")),
        )
    )
    for op_ in num_ops:
        op(
            e,
            x,
            "gt_vec",
            op_[0],
            e.if_else(
                e.eq(in_(e, "kind"), e.s("bool")),
                err_cve(e, loc(e), "glsl: arithmetic on bvec"),
                _binop(e, "h_arith", op_[1]),
            ),
        )
    for op_ in int_ops:
        op(
            e,
            x,
            "gt_vec",
            op_[0],
            e.if_else(
                or_b(
                    e,
                    e.eq(in_(e, "kind"), e.s("bool")),
                    e.eq(in_(e, "kind"), e.s("float")),
                ),
                err_cve(e, loc(e), "glsl: " + op_[1] + " on a non-integer vector"),
                _binop(e, "h_arith", op_[1]),
            ),
        )
    for op_ in eq_ops:
        op(e, x, "gt_vec", op_[0], _binop(e, "h_cmp", op_[1]))
    op(
        e,
        x,
        "gt_vec",
        "neg",
        e.if_else(
            e.eq(in_(e, "kind"), e.s("bool")),
            err_cve(e, loc(e), "glsl: negating a bvec"),
            _unary(e, "-"),
        ),
    )
    op(
        e,
        x,
        "gt_vec",
        "bit_not",
        e.if_else(
            e.eq(in_(e, "kind"), e.s("bool")),
            err_cve(e, loc(e), "glsl: use not() on a bvec"),
            e.if_else(
                e.eq(in_(e, "kind"), e.s("float")),
                err_cve(e, loc(e), "glsl: bitwise not on a float vector"),
                _unary(e, "~"),
            ),
        ),
    )
    _bind_impl(e, x, "gt_vec")
    _set_impl(e, x, "gt_vec")
    x.append(
        e.impl_interface(
            e.v("gt_vec"),
            asp_iface(e, "field"),
            e.p(
                "field",
                body(
                    e,
                    tm.gather_let(e, "__fc"),
                    tm.part_opt(
                        e,
                        "__fc",
                        "s",
                        cve_t(e),
                        lambda fail: [e.let("s", tm.unwrap_or(e, _operand_er(e, outer(e), a(e, "value")), fail))],
                    ),
                    e.let("st", e.rec(e.p("len", e.int_of(0)), e.p("bad", e.int_of(0)))),
                    tm.part_opt(e, "__fc", "sw", str_(e), lambda fail: _swizzle_stmts(e, fail)),
                    tm.fail_gathered(e, "__fc", tm.fail_ret(e)),
                    tm.part_value(e, "s"),
                    tm.part_value(e, "sw"),
                    e.let(
                        "rty",
                        e.if_else(
                            e.eq(e.fld(e.v("st"), "len"), num(e, 1)),
                            e.mb.as_(_scalar_t(e, in_(e, "kind")), ty(e)),
                            e.mb.as_(
                                _vec_t(e, in_(e, "kind"), e.fld(e.v("st"), "len")),
                                ty(e),
                            ),
                        ),
                    ),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                cve_code(e, e.v("s")),
                                _gval_new(
                                    e,
                                    e.v("rty"),
                                    e.cat(_gv_expr(e, e.v("s")), e.s("."), e.v("sw")),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )

    ids = []
    ids.append(lv(e, "gtype_id"))
    ids.append(lv(e, "gmat_id"))
    for op_ in num_ops:
        ids.append(op_id(e, op_[0]))
    for op_ in eq_ops:
        ids.append(op_id(e, op_[0]))
    ids.append(op_id(e, "neg"))
    ids.append(asp_id(e, "bind"))
    ids.append(asp_id(e, "set"))
    self_type(
        e,
        x,
        "gt_mat",
        e.cat(e.s("mat"), to_str(e, in_(e, "n"))),
        e.aspect_dispatch(*ids),
        *_construct_casts(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "gmat"),
                    e.eq(acc(e, xx(e), a(e, "other"), "gmat", "n"), in_(e, "n")),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("gt_mat"),
            t(e, "gtype"),
            e.p("ir", e.cat(e.s("mat"), to_str(e, in_(e, "n")))),
        )
    )
    x.append(e.impl_interface(e.v("gt_mat"), t(e, "gmat"), e.p("n", in_(e, "n"))))
    for op_ in num_ops:
        op(e, x, "gt_mat", op_[0], _binop(e, "h_arith", op_[1]))
    for op_ in eq_ops:
        op(e, x, "gt_mat", op_[0], _binop(e, "h_cmp", op_[1]))
    op(e, x, "gt_mat", "neg", _unary(e, "-"))
    _bind_impl(e, x, "gt_mat")
    _set_impl(e, x, "gt_mat")

    self_type(
        e,
        x,
        "gt_void",
        e.s("void"),
        e.aspect_dispatch(lv(e, "gtype_id"), lv(e, "gvoid_id")),
        body(e, e.ret(is_equal(e, xx(e), outer(e), src_type(e)))),
        cast_from_self(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "gvoid"))),
    )
    x.append(e.impl_interface(e.v("gt_void"), t(e, "gtype"), e.p("ir", e.s("void"))))
    x.append(e.impl_interface(e.v("gt_void"), t(e, "gvoid")))

    # `sampler2D`: an opaque handle, declared only as a uniform (`uniform_fn`) and passed to `texture`.
    self_type(
        e,
        x,
        "gt_sampler",
        e.s("sampler2D"),
        e.aspect_dispatch(lv(e, "gtype_id"), lv(e, "gsampler_id")),
        body(e, e.ret(is_equal(e, xx(e), outer(e), src_type(e)))),
        cast_from_self(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "gsampler"))),
    )
    x.append(e.impl_interface(e.v("gt_sampler"), t(e, "gtype"), e.p("ir", e.s("sampler2D"))))
    x.append(e.impl_interface(e.v("gt_sampler"), t(e, "gsampler")))


def _member_ident(e, keys, key):
    """The glsl name of the struct field `key` (a constkey) among `keys`: `f<index>`, synthesized (a
    field's key is any constkey; its text need not be a glsl identifier)."""
    return e.mb.labeled(
        "__mi",
        e.seq(
            e.let("__mix", tm.member_index(e, keys, key)),
            e.if_only(e.eq(e.v("__mix"), e.int_of(-1)), e.mb.panic(e.s("glsl: no such struct field"))),
            e.mb.return_to("__mi", e.cat(e.s("f"), to_str(e, e.v("__mix")))),
        ),
    )


def _struct_record(e, x):
    """`gt_struct`'s record view: its field types by key, and the fields of a value (code-less reads of its
    members)."""
    keys = in_(e, "keys")
    elems = in_(e, "elems")
    x.append(
        e.impl_interface(
            e.v("gt_struct"),
            asp_iface(e, "record"),
            e.p("field_types", tm.member_types(e, keys, elems)),
            e.p(
                "take_fields",
                e.seq(
                    e.let("fs", e.map_new(e.mb.types_constkey(), tm.er_cve_t(e))),
                    e.let("sv", reinterpret(e, a(e, "value"), "gval")),
                    tm.zip_lists(
                        e,
                        keys,
                        elems,
                        "pk",
                        "pt",
                        ty(e),
                        e.call_m(
                            e.v("fs"),
                            "put",
                            e.tup(
                                e.v("pk"),
                                e.eresult_ok(
                                    cve_t(e),
                                    cv_of(
                                        e,
                                        code_none(e, loc(e)),
                                        _gval_new(
                                            e,
                                            e.v("pt"),
                                            e.cat(
                                                e.call_m(e.v("sv"), "expr", e.tup()),
                                                e.s("."),
                                                _member_ident(e, keys, e.v("pk")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.ret(e.v("fs")),
                ),
            ),
        )
    )


def _def_struct(e, x):
    """`struct{name, fields}`: a user struct type, nominal (its identity minted at the declaration), its fields
    in the order given. Its module declares it on first use (gmod.ir). A record with exactly its fields converts to
    it, each field converted to its type, as the constructor call `S(a, b)`; `s.f` reads a field (a place, so `set`
    assigns it); a struct value is bound, assigned, passed and returned like a scalar.
    """
    ids = [
        lv(e, "gtype_id"),
        lv(e, "gstruct_id"),
        asp_id(e, "bind"),
        asp_id(e, "set"),
        asp_id(e, "field"),
    ]
    self_type(
        e,
        x,
        "gt_struct",
        in_(e, "name"),
        # a struct is its fields by key (its record view)
        e.aspect_dispatch(*ids, asp_id(e, "record")),
        body(
            e,
            e.if_only(is_equal(e, xx(e), outer(e), src_type(e)), ret_m(e, dtrue(e))),
            e.let("rk", lookup(e, xx(e), src_type(e), asp_iface(e, "record"))),
            e.if_only(e.not_(e.fld(e.v("rk"), "is_some")), ret_m(e, dfalse(e))),
            count_let(e, "rn"),
            e.foreach(
                bim0(e, asp_iface(e, "record"), "field_types", e.fld(e.v("rk"), "value")),
                "en",
                e.seq(
                    e.incr(e.fld(e.v("rn"), "v")),
                    e.if_only(
                        e.not_(
                            e.fld(
                                tm.member_type(e, in_(e, "keys"), in_(e, "elems"), e.fld(e.v("en"), "key")),
                                "is_some",
                            )
                        ),
                        ret_m(e, dfalse(e)),
                    ),
                ),
            ),
            count_let(e, "kn"),
            count_loop(e, "kn", in_(e, "keys")),
            e.ret(e.eq(e.fld(e.v("rn"), "v"), e.fld(e.v("kn"), "v"))),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.let("mod", _xmod(e)),
            e.let(
                "rf",
                tm.composite_parts(e, a(e, "cv"), "record"),
            ),
            e.let("out", insts_new(e)),
            _append_code(e, e.v("out"), cve_code(e, a(e, "cv"))),
            e.let("exprs", e.list_new(str_(e))),
            # every field is converted before any failure leaves: the errors of all of them are the cast's
            *tm.parts_each(
                e,
                tm.fail_ret(e),
                "sf",
                lambda part: tm.zip_lists(
                    e,
                    in_(e, "keys"),
                    in_(e, "elems"),
                    "fk",
                    "fty",
                    ty(e),
                    part.block(
                        e.let(
                            "fv",
                            tm.unwrap_or(
                                e,
                                _operand_er(
                                    e,
                                    e.v("fty"),
                                    tm.unwrap_or(e, e.call_m(e.v("rf"), "get", e.v("fk")), part.fail),
                                ),
                                part.fail,
                            ),
                        ),
                        _append_code(e, e.v("out"), cve_code(e, e.v("fv"))),
                        push(e, e.v("exprs"), _gv_expr(e, e.v("fv"))),
                    ),
                ),
            ),
            e.ret(
                ok_cve(
                    e,
                    hf_rec(
                        e,
                        "h_stmt",
                        e.p("mod", e.v("mod")),
                        e.p("out", e.v("out")),
                        e.p("ty", outer(e)),
                        e.p(
                            "expr",
                            e.cat(
                                _ir_of(e, e.v("mod"), outer(e)),
                                e.s("("),
                                e.join(e.v("exprs"), ", "),
                                e.s(")"),
                            ),
                        ),
                    ),
                )
            ),
        ),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "gstruct"),
                    e.eq(acc(e, xx(e), a(e, "other"), "gstruct", "id"), in_(e, "id")),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("gt_struct"),
            t(e, "gtype"),
            e.p(
                "ir",
                e.mb.panic(e.s("glsl: a struct is spelled by its module (gmod.ir)")),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("gt_struct"),
            t(e, "gstruct"),
            e.p("id", in_(e, "id")),
            e.p("name", in_(e, "name")),
            e.p("keys", in_(e, "keys")),
            e.p("elems", in_(e, "elems")),
        )
    )
    _bind_impl(e, x, "gt_struct")
    _set_impl(e, x, "gt_struct")
    _struct_record(e, x)
    x.append(
        e.impl_interface(
            e.v("gt_struct"),
            asp_iface(e, "field"),
            e.p(
                "field",
                body(
                    e,
                    e.let("key", a(e, "key")),
                    tm.gather_let(e, "__fc"),
                    tm.part_opt(
                        e,
                        "__fc",
                        "s",
                        cve_t(e),
                        lambda fail: [e.let("s", tm.unwrap_or(e, _operand_er(e, outer(e), a(e, "value")), fail))],
                    ),
                    tm.part_opt(
                        e,
                        "__fc",
                        "ft",
                        ty(e),
                        lambda fail: [
                            e.let("ft0", tm.member_type(e, in_(e, "keys"), in_(e, "elems"), e.v("key"))),
                            e.if_only(
                                e.not_(e.fld(e.v("ft0"), "is_some")),
                                fail(
                                    e.cat(
                                        e.s("glsl: "),
                                        in_(e, "name"),
                                        e.s(" has no field "),
                                        tm.key_str(e, e.v("key")),
                                    )
                                ),
                            ),
                            e.let("ft", e.fld(e.v("ft0"), "value")),
                        ],
                    ),
                    tm.fail_gathered(e, "__fc", tm.fail_ret(e)),
                    tm.part_value(e, "s"),
                    tm.part_value(e, "ft"),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                cve_code(e, e.v("s")),
                                _gval_new(
                                    e,
                                    e.v("ft"),
                                    e.cat(
                                        _gv_expr(e, e.v("s")),
                                        e.s("."),
                                        _member_ident(e, in_(e, "keys"), e.v("key")),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _def_refs(e, x):
    self_type(
        e,
        x,
        "gt_fn",
        e.s("fn"),
        e.aspect_dispatch(lv(e, "gtype_id"), lv(e, "gfn_id"), asp_id(e, "function")),
        body(e, e.ret(is_equal(e, xx(e), outer(e), src_type(e)))),
        cast_from_self(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.if_only(e.not_(has(e, xx(e), a(e, "other"), "gfn")), ret_m(e, dfalse(e))),
            e.if_only(
                e.not_(
                    is_equal(
                        e,
                        xx(e),
                        in_(e, "ret"),
                        im0(e, "gfn", "ret", asp(e, xx(e), a(e, "other"), "gfn")),
                    )
                ),
                ret_m(e, dfalse(e)),
            ),
            e.let("om", e.map_new(str_(e), ty(e))),
            count_let(e, "on"),
            e.foreach(
                im0(e, "gfn", "params", asp(e, xx(e), a(e, "other"), "gfn")),
                "p",
                e.seq(
                    e.call_m(
                        e.v("om"),
                        "put",
                        e.tup(to_str(e, e.fld(e.v("on"), "v")), e.v("p")),
                    ),
                    e.incr(e.fld(e.v("on"), "v")),
                ),
            ),
            e.let("st", e.rec(e.p("i", e.int_of(0)), e.p("same", e.int_of(1)))),
            e.foreach(
                in_(e, "params"),
                "p",
                e.seq(
                    e.if_only(
                        e.mb.operator_lt(e.fld(e.v("st"), "i"), e.fld(e.v("on"), "v")),
                        e.if_only(
                            e.not_(
                                is_equal(
                                    e,
                                    xx(e),
                                    e.v("p"),
                                    e.call_m(
                                        e.v("om"),
                                        "get",
                                        to_str(e, e.fld(e.v("st"), "i")),
                                    ),
                                )
                            ),
                            e.mb.set(e.fld(e.v("st"), "same"), num(e, 0)),
                        ),
                    ),
                    e.incr(e.fld(e.v("st"), "i")),
                ),
            ),
            e.ret(
                and_b(
                    e,
                    e.eq(e.fld(e.v("st"), "i"), e.fld(e.v("on"), "v")),
                    e.eq(e.fld(e.v("st"), "same"), num(e, 1)),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("gt_fn"),
            t(e, "gtype"),
            e.p("ir", e.mb.panic(e.s("glsl: function type has no name"))),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("gt_fn"),
            t(e, "gfn"),
            e.p("params", in_(e, "params")),
            e.p("ret", in_(e, "ret")),
        )
    )
    x.append(
        e.impl_interface(
            e.v("gt_fn"),
            asp_iface(e, "function"),
            e.p(
                "call",
                body(
                    e,
                    e.let("out", insts_new(e)),
                    # the callee, the argument count and every argument are converted before any failure
                    # leaves: the errors of all of them are the call's
                    tm.gather_let(e, "__gc"),
                    tm.part_opt(
                        e,
                        "__gc",
                        "f",
                        cve_t(e),
                        lambda fail: [
                            e.let("f", tm.unwrap_or(e, _operand_er(e, outer(e), a(e, "function")), fail)),
                            _append_code(e, e.v("out"), cve_code(e, e.v("f"))),
                        ],
                    ),
                    e.let("exprs", e.list_new(str_(e))),
                    e.mb.labeled(
                        "__gas",
                        e.seq(
                            count_let(e, "np"),
                            count_loop(e, "np", in_(e, "params")),
                            # one parameter takes the argument itself (a tuple-viewed value too); more take its
                            # elements
                            e.let(
                                "elems",
                                e.if_else(
                                    e.eq(e.fld(e.v("np"), "v"), num(e, 1)),
                                    e.list_new(e.mb.types_cve(), a(e, "argument")),
                                    tm.unwrap_or(
                                        e,
                                        as_er(e, _elements(e, a(e, "argument")), e.list_type(e.mb.types_cve())),
                                        tm.fail_collect(e, "__gc", e.mb.return_label("__gas")),
                                    ),
                                ),
                            ),
                            # the tuple's own code first (a literal's parts arrive code-free, their code hoisted into the literal's);
                            # one parameter: the argument is the element, its code travels in the converted operand
                            e.if_only(
                                e.not_(e.eq(e.fld(e.v("np"), "v"), num(e, 1))),
                                _append_code(e, e.v("out"), cve_code(e, a(e, "argument"))),
                            ),
                            count_let(e, "ne"),
                            count_loop(e, "ne", e.v("elems")),
                            e.if_only(
                                e.not_(e.eq(e.fld(e.v("ne"), "v"), e.fld(e.v("np"), "v"))),
                                tm.fail_collect(e, "__gc", e.mb.return_label("__gas"))(
                                    e.cat(
                                        e.s("glsl: call has "),
                                        to_str(e, e.fld(e.v("ne"), "v")),
                                        e.s(" arguments but the function takes "),
                                        to_str(e, e.fld(e.v("np"), "v")),
                                    ),
                                ),
                            ),
                            e.let("pmap", e.map_new(str_(e), ty(e))),
                            e.let("pn", e.rec(e.p("v", e.int_of(0)))),
                            e.foreach(
                                in_(e, "params"),
                                "p",
                                e.seq(
                                    e.call_m(
                                        e.v("pmap"),
                                        "put",
                                        e.tup(to_str(e, e.fld(e.v("pn"), "v")), e.v("p")),
                                    ),
                                    e.incr(e.fld(e.v("pn"), "v")),
                                ),
                            ),
                            e.let("i", e.rec(e.p("v", e.int_of(0)))),
                            e.foreach(
                                e.v("elems"),
                                "ec",
                                e.seq(
                                    e.mb.labeled(
                                        "__gal",
                                        e.seq(
                                            e.let(
                                                "v",
                                                tm.unwrap_or(
                                                    e,
                                                    _operand_er(
                                                        e,
                                                        e.call_m(
                                                            e.v("pmap"),
                                                            "get",
                                                            to_str(e, e.fld(e.v("i"), "v")),
                                                        ),
                                                        e.v("ec"),
                                                    ),
                                                    tm.fail_collect(e, "__gc", e.mb.return_label("__gal")),
                                                ),
                                            ),
                                            _append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                                            push(e, e.v("exprs"), _gv_expr(e, e.v("v"))),
                                        ),
                                    ),
                                    e.incr(e.fld(e.v("i"), "v")),
                                ),
                            ),
                        ),
                    ),
                    tm.fail_gathered(e, "__gc", tm.fail_ret(e)),
                    tm.part_value(e, "f"),
                    e.let(
                        "call",
                        e.cat(
                            _gv_expr(e, e.v("f")),
                            e.s("("),
                            e.join(e.v("exprs"), ", "),
                            e.s(")"),
                        ),
                    ),
                    e.if_only(
                        has(e, xx(e), in_(e, "ret"), "gvoid"),
                        e.seq(
                            push(e, e.v("out"), inst(e, e.cat(e.v("call"), e.s(";")))),
                            ret_m(e, ok_cve(e, cv_no(e, _code_of(e, e.v("out"))))),
                        ),
                    ),
                    e.ret(
                        ok_cve(
                            e,
                            hf_rec(
                                e,
                                "h_stmt",
                                e.p("mod", _xmod(e)),
                                e.p("out", e.v("out")),
                                e.p("ty", in_(e, "ret")),
                                e.p("expr", e.v("call")),
                            ),
                        )
                    ),
                ),
            ),
            e.p("exception_type", e.option_type_lowered_none()),
        )
    )

    bin_ops = [
        "add",
        "sub",
        "mul",
        "div",
        "mod",
        "and",
        "or",
        "xor",
        "shl",
        "shr",
        "eq",
        "ne",
        "lt",
        "le",
        "gt",
        "ge",
    ]
    un_ops = ["neg", "bit_not"]
    ids = []
    ids.append(lv(e, "ggtype_m_id"))
    ids.append(asp_id(e, "function"))
    ids.append(asp_id(e, "field"))
    ids.append(asp_id(e, "set"))
    for op_ in bin_ops:
        ids.append(op_id(e, op_))
    for op_ in un_ops:
        ids.append(op_id(e, op_))
    self_type(
        e,
        x,
        "gt_global",
        e.cat(
            e.s("global("),
            ty_desc(e, in_(e, "base")),
            e.s(" "),
            in_(e, "name"),
            e.s(")"),
        ),
        e.aspect_dispatch(*ids),
        can_cast_from_self(e),
        cast_from_self(e),
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), a(e, "dest_type")),
                    or_b(
                        e,
                        is_equal(e, xx(e), in_(e, "base"), a(e, "dest_type")),
                        type_can_cast_from(e, xx(e), loc(e), a(e, "dest_type"), in_(e, "base")),
                    ),
                )
            ),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), a(e, "dest_type")),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.ret(
                cast_value(
                    e,
                    xx(e),
                    loc(e),
                    a(e, "dest_type"),
                    hf_rec(e, "h_gval", e.p("xx", xx(e)), e.p("cv", a(e, "cv"))),
                )
            ),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "ggtype_m"),
                    is_equal(
                        e,
                        xx(e),
                        in_(e, "base"),
                        acc(e, xx(e), a(e, "other"), "ggtype_m", "base"),
                    ),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("gt_global"),
            t(e, "ggtype_m"),
            e.p("name", in_(e, "name")),
            e.p("base", in_(e, "base")),
        )
    )

    def self_arg(recv):
        """The receiver of a builtin aspect method impl (`recv` its record field) as a global value."""
        return hf_rec(e, "h_gval", e.p("xx", xx(e)), e.p("cv", a(e, recv)))

    base_arg = hf_rec(e, "h_gval", e.p("xx", xx(e)), e.p("cv", a(e, "base")))
    for op_ in bin_ops:
        x.append(
            e.impl_interface(
                e.v("gt_global"),
                op_iface(e, op_),
                e.p(
                    op_,
                    body(
                        e,
                        e.ret(
                            bim(
                                e,
                                op_iface(e, op_),
                                op_,
                                lookup_v(e, xx(e), in_(e, "base"), op_iface(e, op_)),
                                e.rec(
                                    e.p("xx", xx(e)),
                                    e.p("loc", loc(e)),
                                    e.p("base", base_arg),
                                    e.p("reference", a(e, "reference")),
                                ),
                            )
                        ),
                    ),
                ),
            )
        )
    for op_ in un_ops:
        x.append(
            e.impl_interface(
                e.v("gt_global"),
                op_iface(e, op_),
                e.p(
                    op_,
                    body(
                        e,
                        e.ret(
                            bim(
                                e,
                                op_iface(e, op_),
                                op_,
                                lookup_v(e, xx(e), in_(e, "base"), op_iface(e, op_)),
                                e.rec(
                                    e.p("xx", xx(e)),
                                    e.p("loc", loc(e)),
                                    e.p("base", base_arg),
                                ),
                            )
                        ),
                    ),
                ),
            )
        )
    x.append(
        e.impl_interface(
            e.v("gt_global"),
            asp_iface(e, "function"),
            e.p(
                "call",
                body(
                    e,
                    e.ret(
                        bim(
                            e,
                            asp_iface(e, "function"),
                            "call",
                            lookup_v(e, xx(e), in_(e, "base"), asp_iface(e, "function")),
                            e.rec(
                                e.p("xx", xx(e)),
                                e.p("loc", loc(e)),
                                e.p("function", self_arg("function")),
                                e.p("argument", a(e, "argument")),
                            ),
                        )
                    ),
                ),
            ),
            e.p("exception_type", e.option_type_lowered_none()),
        )
    )
    x.append(
        e.impl_interface(
            e.v("gt_global"),
            asp_iface(e, "field"),
            e.p(
                "field",
                body(
                    e,
                    e.ret(
                        bim(
                            e,
                            asp_iface(e, "field"),
                            "field",
                            lookup_v(e, xx(e), in_(e, "base"), asp_iface(e, "field")),
                            e.rec(
                                e.p("xx", xx(e)),
                                e.p("loc", loc(e)),
                                e.p("value", self_arg("value")),
                                e.p("key", a(e, "key")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("gt_global"),
            e.mb.eval_aspect_set(),
            e.p(
                "set",
                body(
                    e,
                    e.ret(
                        bim(
                            e,
                            e.mb.eval_aspect_set(),
                            "set",
                            lookup_v(e, xx(e), in_(e, "base"), e.mb.eval_aspect_set()),
                            e.rec(
                                e.p("xx", xx(e)),
                                e.p("loc", loc(e)),
                                e.p("target", self_arg("target")),
                                e.p("value", a(e, "value")),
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
        "gt_block",
        e.cat(e.s("uniform block "), in_(e, "name")),
        e.aspect_dispatch(lv(e, "gblock_m_id"), asp_id(e, "field")),
        can_cast_from_self(e),
        cast_from_self(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "gblock_m"),
                    e.eq(in_(e, "name"), acc(e, xx(e), a(e, "other"), "gblock_m", "name")),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("gt_block"),
            t(e, "gblock_m"),
            e.p("fields", in_(e, "fields")),
            e.p("name", in_(e, "name")),
        )
    )
    x.append(
        e.impl_interface(
            e.v("gt_block"),
            asp_iface(e, "field"),
            e.p(
                "field",
                body(
                    e,
                    e.let("key", a(e, "key")),
                    e.let(
                        "ff",
                        tm.member_find(
                            e, in_(e, "fields"), lt(e, "gfield"), lambda m: e.call_m(m, "key", e.tup()), e.v("key")
                        ),
                    ),
                    e.if_only(
                        e.fld(e.v("ff"), "is_some"),
                        ret_m(
                            e,
                            ok_cve(
                                e,
                                cv_of(
                                    e,
                                    cve_code(e, a(e, "value")),
                                    _gval_new(
                                        e,
                                        e.call_m(e.fld(e.v("ff"), "value", "m"), "ty", e.tup()),
                                        e.cat(in_(e, "ref"), e.s(".f"), to_str(e, e.fld(e.v("ff"), "value", "at"))),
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
                                e.s("glsl: block "),
                                in_(e, "name"),
                                e.s(" has no field "),
                                tm.key_str(e, e.v("key")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _def_module(e, x):
    method(e, x, "gmod", "xx", e.tup(), e.types_expr_context(), in_(e, "xx", "value"))
    x.append(
        e.method_impl(
            e.v("gmod"),
            "set_xx",
            e.types_expr_context(),
            e.option_type_none(),
            e.stage(e.mb.set(in_(e, "xx"), e.opt_some(e.types_expr_context(), e.v("arg")))),
        )
    )
    method(
        e,
        x,
        "gmod",
        "fresh",
        e.tup(),
        str_(e),
        e.seq(
            e.let("n", in_(e, "n")),
            e.incr(in_(e, "n")),
            e.ret(e.cat(e.s("t"), to_str(e, e.v("n")))),
        ),
    )
    method(
        e,
        x,
        "gmod",
        "mint",
        str_(e),
        str_(e),
        e.seq(
            e.let("n", in_(e, "n")),
            e.incr(in_(e, "n")),
            e.ret(e.cat(tm.ident_of(e, e.v("arg")), e.s("_"), to_str(e, e.v("n")))),
        ),
    )
    tm.module_defs_lookup(e, x, "gmod", "gdef")
    # A type's glsl spelling. A struct is declared once per identity, on first use: its field types first (a
    # nested struct's declaration precedes it), then `struct <name> { .. };` under a name minted from its hint.
    cx = in_(e, "xx", "value")
    method(
        e,
        x,
        "gmod",
        "ir",
        ty(e),
        str_(e),
        body(
            e,
            e.if_only(
                e.not_(has(e, cx, e.v("arg"), "gstruct")),
                ret_m(e, hf_rec(e, "h_ir", e.p("xx", cx), e.p("ty", e.v("arg")))),
            ),
            e.ret(
                tm.def_once(
                    e,
                    outer(e),
                    acc(e, cx, e.v("arg"), "gstruct", "id"),
                    e.seq(
                        e.let("parts", e.list_new(str_(e))),
                        tm.zip_lists(
                            e,
                            acc(e, cx, e.v("arg"), "gstruct", "keys"),
                            acc(e, cx, e.v("arg"), "gstruct", "elems"),
                            "fk",
                            "fty",
                            ty(e),
                            e.if_only(
                                e.not_(
                                    or_b(
                                        e,
                                        or_b(
                                            e,
                                            has(e, cx, e.v("fty"), "gscalar"),
                                            has(e, cx, e.v("fty"), "gvec"),
                                        ),
                                        or_b(
                                            e,
                                            has(e, cx, e.v("fty"), "gmat"),
                                            has(e, cx, e.v("fty"), "gstruct"),
                                        ),
                                    )
                                ),
                                e.mb.panic(
                                    e.cat(
                                        e.s("glsl: a struct field cannot have type "),
                                        ty_desc(e, e.v("fty")),
                                    )
                                ),
                            ),
                            push(
                                e,
                                e.v("parts"),
                                e.cat(
                                    e.s("  "),
                                    e.call_m(outer(e), "ir", e.v("fty")),
                                    e.s(" "),
                                    _member_ident(e, acc(e, cx, e.v("arg"), "gstruct", "keys"), e.v("fk")),
                                    e.s(";"),
                                ),
                            ),
                        ),
                        e.let(
                            "sname",
                            e.call_m(
                                outer(e),
                                "mint",
                                acc(e, cx, e.v("arg"), "gstruct", "name"),
                            ),
                        ),
                        push(
                            e,
                            in_(e, "decls"),
                            e.cat(
                                e.s("struct "),
                                e.v("sname"),
                                e.s(" {\n"),
                                e.join(e.v("parts"), "\n"),
                                e.s("\n};"),
                            ),
                        ),
                        e.ret(e.v("sname")),
                    ),
                )
            ),
        ),
    )
    x.append(
        e.method_impl(
            e.v("gmod"),
            "decl",
            str_(e),
            e.option_type_none(),
            e.stage(push(e, in_(e, "decls"), e.v("arg"))),
        ),
    )
    x.append(
        e.method_impl(
            e.v("gmod"),
            "func_text",
            str_(e),
            e.option_type_none(),
            e.stage(push(e, in_(e, "funcs"), e.v("arg"))),
        ),
    )
    # The name of a block's jump key, minted on the first exit or landing naming it: the block's result variable.
    method(
        e,
        x,
        "gmod",
        "label_of",
        e.types_jump_key(),
        str_(e),
        body(
            e,
            e.foreach(
                in_(e, "labels"),
                "l",
                e.if_only(
                    e.eq(e.call_m(e.v("l"), "key", e.tup()), e.v("arg")),
                    ret_m(e, e.call_m(e.v("l"), "name", e.tup())),
                ),
            ),
            e.let("n", in_(e, "n")),
            e.incr(in_(e, "n")),
            e.let("name", e.cat(e.s("l"), to_str(e, e.v("n")))),
            push(
                e,
                in_(e, "labels"),
                mk(e, "glabel", e.p("key", e.v("arg")), e.p("name", e.v("name"))),
            ),
            e.ret(e.v("name")),
        ),
    )
    method(
        e,
        x,
        "gmod",
        "declare",
        e.rec(e.p("text", str_(e)), e.p("name", str_(e))),
        str_(e),
        e.seq(push(e, in_(e, "decls"), a(e, "text")), e.ret(a(e, "name"))),
    )
    method(
        e,
        x,
        "gmod",
        "block",
        e.rec(
            e.p("name", str_(e)),
            e.p("layout", str_(e)),
            e.p("fields", e.list_type(t(e, "gfield"))),
        ),
        str_(e),
        e.seq(
            e.let("all", e.list_new(str_(e))),
            count_let(e, "fi"),
            push(
                e,
                e.v("all"),
                e.cat(
                    e.s("layout("),
                    a(e, "layout"),
                    e.s(") uniform "),
                    a(e, "name"),
                    e.s("_block {"),
                ),
            ),
            # a member's name is synthesized (`f<index>`): a field's key is any constkey
            e.foreach(
                a(e, "fields"),
                "f",
                e.seq(
                    push(
                        e,
                        e.v("all"),
                        e.cat(
                            e.s("  "),
                            _ir_of(e, outer(e), e.call_m(e.v("f"), "ty", e.tup())),
                            e.s(" f"),
                            to_str(e, e.fld(e.v("fi"), "v")),
                            e.s(";"),
                        ),
                    ),
                    e.incr(e.fld(e.v("fi"), "v")),
                ),
            ),
            push(e, e.v("all"), e.cat(e.s("} "), a(e, "name"), e.s(";"))),
            push(e, in_(e, "decls"), e.join(e.v("all"), "\n")),
            e.ret(a(e, "name")),
        ),
    )
    method(
        e,
        x,
        "gmod",
        "func",
        e.rec(
            e.p("name", str_(e)),
            e.p("params", e.list_type(str_(e))),
            e.p("ty", ty(e)),
            e.p("body", e.mb.types_expr()),
            e.p("public", bool_t(e)),
        ),
        er_str_t(e),
        body(
            e,
            # A public function keeps its name (the shader's entry point); any other function's name is a hint,
            # minted into a module-unique symbol.
            e.let(
                "fname",
                e.if_else(
                    a(e, "public"),
                    a(e, "name"),
                    e.call_m(outer(e), "mint", a(e, "name")),
                ),
            ),
            e.let("loc", e.call(e.eval_builtin("expr_loc"), a(e, "body"))),
            e.let("ptypes", acc(e, in_(e, "xx", "value"), a(e, "ty"), "gfn", "params")),
            e.let("fret", acc(e, in_(e, "xx", "value"), a(e, "ty"), "gfn", "ret")),
            e.let("pnames", e.map_new(str_(e), str_(e))),
            e.let("ni", e.rec(e.p("i", e.int_of(0)))),
            e.foreach(
                a(e, "params"),
                "pn",
                e.seq(
                    e.call_m(
                        e.v("pnames"),
                        "put",
                        e.tup(to_str(e, e.fld(e.v("ni"), "i")), e.v("pn")),
                    ),
                    e.incr(e.fld(e.v("ni"), "i")),
                ),
            ),
            e.let("entries", e.map_new(e.mb.types_constkey(), e.mb.eval_binding())),
            e.let("pi", e.rec(e.p("i", e.int_of(0)))),
            e.let("sig", e.list_new(str_(e))),
            e.let("pdecls", insts_new(e)),
            e.foreach(
                e.v("ptypes"),
                "pty",
                e.seq(
                    e.let("an", e.cat(e.s("a"), to_str(e, e.fld(e.v("pi"), "i")))),
                    push(
                        e,
                        e.v("pdecls"),
                        decl_inst(e, _ir_of(e, outer(e), e.v("pty")), e.v("an")),
                    ),
                    push(
                        e,
                        e.v("sig"),
                        e.cat(
                            _ir_of(e, outer(e), e.v("pty")),
                            e.s(" "),
                            e.v("an"),
                        ),
                    ),
                    e.call_m(
                        e.v("entries"),
                        "put",
                        e.tup(
                            e.call_m(e.v("pnames"), "get", to_str(e, e.fld(e.v("pi"), "i"))),
                            mk(
                                e,
                                "gbinding",
                                e.p("ty", e.v("pty")),
                                e.p("name", e.v("an")),
                            ),
                        ),
                    ),
                    e.incr(e.fld(e.v("pi"), "i")),
                ),
            ),
            e.let("is_void", has(e, in_(e, "xx", "value"), e.v("fret"), "gvoid")),
            e.let("vx", e.call(e.eval_builtin("eval_context"), e.tup())),
            e.let(
                "sc",
                e.call(
                    e.eval_builtin("scope"),
                    e.rec(e.p("vx", e.v("vx")), e.p("entries", e.v("entries"))),
                ),
            ),
            e.let("tgt", mk(e, "gtarget", e.p("mod", outer(e)))),
            e.let(
                "ctx",
                e.call(
                    e.eval_builtin("expr_context"),
                    e.rec(
                        e.p("scope", e.v("sc")),
                        e.p("target", e.mb.as_(e.v("tgt"), e.mb.eval_target())),
                        e.p("vx", e.v("vx")),
                        e.p("exception_type", e.mb.opt_none_type()),
                    ),
                ),
            ),
            e.let(
                "r",
                unwrap_m(
                    e,
                    e.call(
                        e.mb.eval_const_eval_function(),
                        e.rec(e.p("xx", e.v("ctx")), e.p("staged", a(e, "body"))),
                    ),
                    str_(e),
                ),
            ),
            e.let("ended", cve_ended(e, e.v("r"))),
            e.if_only(
                and_b(
                    e,
                    e.not_(e.v("ended")),
                    and_b(e, e.v("is_void"), _is_glsl(e, e.v("ctx"), e.v("r"))),
                ),
                ret_m(
                    e,
                    e.eresult_err(str_(e), e.v("loc"), e.s("void function body yields a value")),
                ),
            ),
            e.let("need_cast", and_b(e, e.not_(e.v("ended")), e.not_(e.v("is_void")))),
            e.if_only(
                and_b(e, e.v("need_cast"), e.not_(cve_has(e, e.v("r")))),
                ret_m(
                    e,
                    e.eresult_err(str_(e), e.v("loc"), e.s("function body yields no value")),
                ),
            ),
            # The return of the body's value: the function's end, which the exits of blocks landing there run too.
            e.let("tail", insts_new(e)),
            e.if_only(
                e.v("need_cast"),
                e.seq(
                    e.let(
                        "v",
                        unwrap_m(
                            e,
                            as_er(
                                e,
                                _operand(
                                    e,
                                    e.v("ctx"),
                                    e.v("loc"),
                                    e.v("fret"),
                                    cv_of(
                                        e,
                                        code_none(e, e.v("loc")),
                                        cve_value(e, e.v("r")),
                                    ),
                                ),
                                cve_t(e),
                            ),
                            str_(e),
                        ),
                    ),
                    _append_code(e, e.v("tail"), cve_code(e, e.v("v"))),
                    push(
                        e,
                        e.v("tail"),
                        inst(e, e.cat(e.s("return "), _gv_expr(e, e.v("v")), e.s(";"))),
                    ),
                ),
            ),
            e.let("body", hf(e, "h_insts", cve_code(e, e.v("r")))),
            e.let(
                "laid",
                hf_rec(
                    e,
                    "h_resolve",
                    e.p("mod", outer(e)),
                    e.p("insts", e.v("body")),
                    e.p("params", e.v("pdecls")),
                    e.p(
                        "end",
                        e.if_else(
                            e.v("is_void"),
                            e.opt_some(
                                insts_lt(e),
                                e.list_new(lt(e, "ginst"), inst(e, e.dstr("return;"))),
                            ),
                            e.if_else(
                                e.v("ended"),
                                e.opt_none(insts_lt(e)),
                                e.opt_some(insts_lt(e), e.v("tail")),
                            ),
                        ),
                    ),
                ),
            ),
            e.foreach(e.v("tail"), "i0", push(e, e.v("laid"), e.v("i0"))),
            e.let("all", e.list_new(str_(e))),
            push(
                e,
                e.v("all"),
                e.cat(
                    _ir_of(e, outer(e), e.v("fret")),
                    e.s(" "),
                    e.v("fname"),
                    e.s("("),
                    e.join(e.v("sig"), ", "),
                    e.s(") {"),
                ),
            ),
            e.foreach(
                hf(e, "h_flow_render", e.v("laid")),
                "l0",
                push(e, e.v("all"), e.v("l0")),
            ),
            push(e, e.v("all"), e.s("}")),
            push(e, in_(e, "funcs"), e.join(e.v("all"), "\n")),
            e.ret(e.eresult_ok(str_(e), e.v("fname"))),
        ),
    )
    method(
        e,
        x,
        "gmod",
        "render",
        e.tup(),
        _render_t(e),
        e.seq(
            e.let("all", e.list_new(str_(e))),
            push(e, e.v("all"), e.s("#version 300 es")),
            push(e, e.v("all"), e.s("precision highp float;")),
            e.foreach(in_(e, "decls"), "d", push(e, e.v("all"), e.v("d"))),
            e.foreach(in_(e, "funcs"), "f", push(e, e.v("all"), e.v("f"))),
            e.ret(e.rec(e.p("glsl", e.cat(e.join(e.v("all"), "\n"), e.s("\n"))))),
        ),
    )


def _if_branch_stmts(e, cv_var, c, label):
    """An `if` arm's accounting over its result `cv_var`, a block labeled `label`: its errors are added to the
    expr_err list `c` and leave the block."""
    fail = tm.fail_collect(e, c, e.mb.return_label(label))
    valued = and_b(e, cve_has(e, e.v(cv_var)), _is_glsl(e, xx(e), e.v(cv_var)))
    return e.mb.labeled(
        label,
        e.seq(
            e.if_only(
                and_b(e, cve_has(e, e.v(cv_var)), e.not_(_is_glsl(e, xx(e), e.v(cv_var)))),
                fail("if branches must yield glsl values"),
            ),
            tm.arms_branch(
                e,
                cv_var,
                valued,
                [
                    tm.arms_first_valued(e, cve_type(e, e.v(cv_var))),
                    e.let("bv", tm.unwrap_or(e, _operand_er(e, e.fld(e.v("st"), "ty", "value"), e.v(cv_var)), fail)),
                    _append_code(e, e.v("bo"), cve_code(e, e.v("bv"))),
                    push(
                        e,
                        e.v("bo"),
                        inst_writes(
                            e,
                            e.cat(
                                e.fld(e.v("st"), "res"),
                                e.s(" = "),
                                _gv_expr(e, e.v("bv")),
                                e.s(";"),
                            ),
                            e.list_new(str_(e), e.fld(e.v("st"), "res")),
                        ),
                    ),
                ],
                [_append_code(e, e.v("bo"), cve_code(e, e.v(cv_var)))],
                [],
            ),
        ),
    )


def _push_all(e, insts):
    return e.foreach(insts, "i0", push(e, e.v("out"), e.v("i0")))


def _def_target(e, x):
    x.append(
        e.impl_interface(
            e.v("gtarget"),
            e.mb.eval_target(),
            e.p(
                "cast_exception",
                e.mb.panic(e.s("glsl target: exceptions are not supported")),
            ),
            e.p(
                "initial_bind",
                e.eresult_err(
                    e.mb.types_initial_bind_result(),
                    loc(e),
                    e.s("glsl target: match and catch payloads are not supported"),
                ),
            ),
            e.p(
                "seq",
                body(
                    e,
                    e.let("out", insts_new(e)),
                    e.let("st", e.rec(e.p("any", e.int_of(0)))),
                    e.foreach(
                        a(e, "entries"),
                        "en",
                        e.seq(
                            _append_code(e, e.v("out"), e.v("en")),
                            e.if_only(
                                is_target_code(e, e.v("en")),
                                e.mb.set(e.fld(e.v("st"), "any"), num(e, 1)),
                            ),
                        ),
                    ),
                    e.ret(
                        e.eresult_ok(
                            code_t(e),
                            e.if_else(
                                e.eq(e.fld(e.v("st"), "any"), num(e, 1)),
                                _code_of(e, e.v("out")),
                                code_none(e, loc(e)),
                            ),
                        )
                    ),
                ),
            ),
            # A jump to a block's landing (the fall-through of a valueless block with return sites) is an exit of
            # that block storing nothing, laid out by where the block lands as any exit (h_resolve: nothing where
            # control falls through anyway, `break`/`continue`/`return` or an outlined body's return otherwise).
            e.p(
                "jump",
                e.eresult_ok(
                    code_t(e),
                    _code_of(
                        e,
                        e.list_new(
                            lt(e, "ginst"),
                            exit_inst(e, e.call_m(in_(e, "mod"), "label_of", a(e, "dest")), e.opt_none(str_(e))),
                        ),
                    ),
                ),
            ),
            # A valued block's result is its variable, named by its label (declared by h_resolve).
            e.p(
                "land",
                body(
                    e,
                    e.let("lbl", e.call_m(in_(e, "mod"), "label_of", a(e, "dest"))),
                    e.let(
                        "code",
                        _code_of(
                            e,
                            e.list_new(
                                lt(e, "ginst"),
                                land_inst(
                                    e,
                                    e.v("lbl"),
                                    e.match_of(
                                        a(e, "argument"),
                                        "at",
                                        None,
                                        e.p(
                                            "some",
                                            e.opt_some(
                                                str_(e),
                                                _ir_of(e, in_(e, "mod"), e.v("at")),
                                            ),
                                        ),
                                        e.p("none", e.opt_none(str_(e))),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.ret(
                        e.match_of(
                            a(e, "argument"),
                            "at",
                            None,
                            e.p(
                                "some",
                                ok_cve(
                                    e,
                                    cv_of(
                                        e,
                                        e.v("code"),
                                        _gval_temp(e, e.v("at"), e.v("lbl")),
                                    ),
                                ),
                            ),
                            e.p("none", ok_cve(e, cv_no(e, e.v("code")))),
                        )
                    ),
                ),
            ),
            structural_exits(e)[0],
            structural_exits(e)[1],
            # A glsl value is carried to the block's landing (its result variable), a global as the value it holds
            # (its held type's); a constant is the result itself.
            tm.exit_value_hook(
                e,
                lambda cv: _is_glsl(e, xx(e), cv),
                lambda cv: e.if_else(
                    has(e, xx(e), cve_type(e, cv), "ggtype_m"),
                    unwrap_m(
                        e,
                        as_er(
                            e,
                            _operand(e, xx(e), loc(e), acc(e, xx(e), cve_type(e, cv), "ggtype_m", "base"), cv),
                            cve_t(e),
                        ),
                        e.mb.types_exit_value(),
                    ),
                    cv,
                ),
            ),
            structural_exits(e)[2],
            e.p(
                "exit",
                body(
                    e,
                    e.let("out", insts_new(e)),
                    _append_code(e, e.v("out"), a(e, "value", "code")),
                    push(
                        e,
                        e.v("out"),
                        exit_inst(
                            e,
                            e.call_m(in_(e, "mod"), "label_of", a(e, "dest")),
                            e.if_else(
                                e.fld(a(e, "argument"), "is_some"),
                                e.opt_some(str_(e), _gv_expr(e, a(e, "value"))),
                                e.opt_none(str_(e)),
                            ),
                        ),
                    ),
                    e.ret(e.eresult_ok(code_t(e), _code_of(e, e.v("out")))),
                ),
            ),
            e.p("guarded", e.mb.panic(e.s("glsl target: exceptions are not supported"))),
            e.p(
                "exc_cleanup",
                e.mb.panic(e.s("glsl target: exceptions are not supported")),
            ),
            e.p(
                "exit_trampoline",
                e.mb.panic(e.s("glsl target: cleanup blocks are not supported")),
            ),
            e.p("drop", target_drop_body(e)),
            # a function-level return passes through: the block exit carries the value to its landing
            e.p("return_function", body(e, e.ret(ok_cve(e, a(e, "cv"))))),
            e.p(
                "stage",
                err_cve(e, loc(e), "glsl target: nested staging is not supported"),
            ),
            # a condition is consumed as it is evaluated (before any arm): converted to glsl's `bool`
            e.p(
                "condition",
                body(e, e.ret(_operand_er(e, e.mb.as_(_scalar_t(e, "bool"), ty(e)), a(e, "cv")))),
            ),
            e.p(
                "if",
                body(
                    e,
                    e.let("mod", _xmod(e)),
                    e.let("out", insts_new(e)),
                    tm.arms_state(e, e.p("res", _fresh(e, e.v("mod")))),
                    count_let(e, "nc"),
                    count_loop(e, "nc", a(e, "conditions")),
                    e.let("ci", e.rec(e.p("v", e.int_of(0)))),
                    e.let("boolt", e.mb.as_(_scalar_t(e, "bool"), ty(e))),
                    # every arm's condition and value are converted before any failure leaves: the errors of all
                    # of them are the if's
                    tm.gather_let(e, "__ic"),
                    e.foreach(
                        a(e, "conditions"),
                        "br",
                        e.seq(
                            e.mb.labeled(
                                "__icl",
                                e.seq(
                                    e.let(
                                        "c",
                                        tm.unwrap_or(
                                            e,
                                            _operand_er(e, e.v("boolt"), e.fld(e.v("br"), "condition")),
                                            tm.fail_collect(e, "__ic", e.mb.return_label("__icl")),
                                        ),
                                    ),
                                    _append_code(e, e.v("out"), cve_code(e, e.v("c"))),
                                    push(
                                        e,
                                        e.v("out"),
                                        ctl_inst(
                                            e,
                                            "if",
                                            e.cat(e.s("if ("), _gv_expr(e, e.v("c")), e.s(") {")),
                                        ),
                                    ),
                                ),
                            ),
                            e.let("bo", insts_new(e)),
                            e.let("b", e.fld(e.v("br"), "body")),
                            _if_branch_stmts(e, "b", "__ic", "__ibl"),
                            _push_all(e, e.v("bo")),
                            e.incr(e.fld(e.v("ci"), "v")),
                            e.if_else(
                                or_b(
                                    e,
                                    e.mb.operator_lt(e.fld(e.v("ci"), "v"), e.fld(e.v("nc"), "v")),
                                    e.fld(a(e, "else"), "is_some"),
                                ),
                                push(e, e.v("out"), ctl_inst(e, "else", "} else {")),
                                push(e, e.v("out"), ctl_inst(e, "close", "}")),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.fld(a(e, "else"), "is_some"),
                        e.seq(
                            e.let("bo", insts_new(e)),
                            e.let("b", e.fld(a(e, "else"), "value")),
                            _if_branch_stmts(e, "b", "__ic", "__iel"),
                            _push_all(e, e.v("bo")),
                            push(e, e.v("out"), ctl_inst(e, "close", "}")),
                        ),
                    ),
                    tm.fail_gathered(e, "__ic", tm.fail_ret(e)),
                    e.if_only(e.not_(e.fld(a(e, "else"), "is_some")), tm.arms_no_else(e)),
                    e.let(
                        "depth",
                        e.rec(e.p("v", e.mb.operator_sub(e.fld(e.v("nc"), "v"), num(e, 2)))),
                    ),
                    e.foreach(
                        a(e, "conditions"),
                        "_",
                        e.if_only(
                            e.mb.operator_ge(e.fld(e.v("depth"), "v"), num(e, 0)),
                            e.seq(
                                push(e, e.v("out"), ctl_inst(e, "close", "}")),
                                e.mb.set(
                                    e.fld(e.v("depth"), "v"),
                                    e.mb.operator_sub(e.fld(e.v("depth"), "v"), num(e, 1)),
                                ),
                            ),
                        ),
                    ),
                    *tm.arms_finish(e, _code_of(e, e.v("out")), "if"),
                    e.let("all", insts_new(e)),
                    push(
                        e,
                        e.v("all"),
                        decl_inst(
                            e,
                            _ir_of(e, e.v("mod"), e.fld(e.v("st"), "ty", "value")),
                            e.fld(e.v("st"), "res"),
                        ),
                    ),
                    e.foreach(e.v("out"), "i0", push(e, e.v("all"), e.v("i0"))),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                _code_of(e, e.v("all")),
                                _gval_temp(
                                    e,
                                    e.fld(e.v("st"), "ty", "value"),
                                    e.fld(e.v("st"), "res"),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            e.p(
                "loop",
                body(
                    e,
                    e.let("out", insts_new(e)),
                    push(e, e.v("out"), ctl_inst(e, "loop", "while (true) {")),
                    _append_code(e, e.v("out"), cve_code(e, a(e, "body"))),
                    push(e, e.v("out"), ctl_inst(e, "close", "}")),
                    e.ret(
                        ok_cve(
                            e,
                            e.call(
                                e.eval_builtin("codevalue_control_ended"),
                                _code_of(e, e.v("out")),
                            ),
                        )
                    ),
                ),
            ),
            e.p(
                "try_catch_finally",
                err_cve(e, loc(e), "glsl target: try is not supported"),
            ),
            e.p("match", err_cve(e, loc(e), "glsl target: match is not supported")),
        )
    )


def _want_list(e, *keys):
    items = []
    for k in keys:
        items.append(e.s(k))
    return e.list_new(str_(e), *items)


def _fail_fn(e):
    """The `fail` of a failing host function (`fn_fails`): its errors leave it."""
    return tm.Fail(lambda msg: fail_err(e, loc(e), msg), lambda errs: tm.fail_errs(e, errs), True)


def _field_fail(e, label):
    """The `fail` of one part of `h_fields`: its errors are added to `__hfc` and it leaves the block `label`."""
    return tm.fail_collect(e, "__hfc", e.mb.return_label(label))


def _def_hooks(e, x):
    _fn_def(e, x, "h_var_code", str_(e), str_(e))
    _fn_def(
        e,
        x,
        "h_fields",
        e.rec(e.p("xx", xx_t(e)), e.p("loc", loc_t(e)), e.p("cv", cve_t(e))),
        e.list_type(t(e, "gfield")),
    )
    fn_fails(e, "h_fields")
    fn_impl(
        e,
        x,
        "h_var_code",
        body(
            e,
            e.let(
                "st",
                e.rec(e.p("kind", e.list_new(e.mb.types_byte())), e.p("n", e.dstr(""))),
            ),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), e.v("arg")),
                "b",
                e.if_else(
                    and_b(
                        e,
                        e.mb.operator_ge(e.mb.as_(e.v("b"), int_t(e)), num(e, ord("0"))),
                        e.mb.operator_le(e.mb.as_(e.v("b"), int_t(e)), num(e, ord("9"))),
                    ),
                    e.mb.set(
                        e.fld(e.v("st"), "n"),
                        hf(e, "h_utf8", e.list_new(e.mb.types_byte(), e.v("b"))),
                    ),
                    push(e, e.fld(e.v("st"), "kind"), e.v("b")),
                ),
            ),
            e.let("kind", hf(e, "h_utf8", e.fld(e.v("st"), "kind"))),
            e.ret(
                e.cat(
                    e.if_else(
                        e.eq(e.v("kind"), e.s("float")),
                        e.dstr("f"),
                        e.if_else(
                            e.eq(e.v("kind"), e.s("int")),
                            e.dstr("i"),
                            e.if_else(
                                e.eq(e.v("kind"), e.s("uint")),
                                e.dstr("u"),
                                e.if_else(
                                    e.eq(e.v("kind"), e.s("sampler")),
                                    e.dstr("s"),
                                    e.dstr("b"),
                                ),
                            ),
                        ),
                    ),
                    e.fld(e.v("st"), "n"),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_fields",
        body(
            e,
            e.let("fields", e.list_new(lt(e, "gfield"))),
            e.let("pairs", _elements(e, a(e, "cv"))),
            # every field is checked before any failure leaves: the errors of all of them are the block's
            tm.gather_let(e, "__hfc"),
            e.foreach(
                e.v("pairs"),
                "pc",
                e.mb.labeled(
                    "__hfl",
                    e.seq(
                        e.let(
                            "pair",
                            tm.unwrap_or(
                                e,
                                as_er(e, _elements(e, e.v("pc")), e.list_type(e.mb.types_cve())),
                                _field_fail(e, "__hfl"),
                            ),
                        ),
                        count_let(e, "n2"),
                        count_loop(e, "n2", e.v("pair")),
                        e.if_only(
                            e.not_(e.eq(e.fld(e.v("n2"), "v"), num(e, 2))),
                            _field_fail(e, "__hfl")("glsl: a block field is a (key, type) tuple"),
                        ),
                        e.let("i", e.rec(e.p("v", e.int_of(0)))),
                        e.let("fkey", e.rec(e.p("v", e.opt_none(e.mb.types_constkey())))),
                        e.foreach(
                            e.v("pair"),
                            "pe",
                            e.seq(
                                e.if_only(
                                    e.eq(e.fld(e.v("i"), "v"), num(e, 0)),
                                    e.mb.labeled(
                                        "__hfk",
                                        e.seq(
                                            e.mb.set(
                                                e.fld(e.v("fkey"), "v"),
                                                e.call(
                                                    e.eval_builtin("constkey_extract"),
                                                    e.rec(e.p("xx", xx(e)), e.p("value", cve_value(e, e.v("pe")))),
                                                ),
                                            ),
                                            e.if_only(
                                                e.not_(e.fld(e.fld(e.v("fkey"), "v"), "is_some")),
                                                _field_fail(e, "__hfk")(
                                                    "glsl: a block field's key must be a constant key"
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                e.if_only(
                                    e.eq(e.fld(e.v("i"), "v"), num(e, 1)),
                                    e.mb.labeled(
                                        "__hft",
                                        e.seq(
                                            e.let("ptycv", e.v("pe")),
                                            e.let(
                                                "tk",
                                                lookup(
                                                    e,
                                                    xx(e),
                                                    cve_type(e, e.v("ptycv")),
                                                    asp_iface(e, "type"),
                                                ),
                                            ),
                                            e.if_only(
                                                e.not_(e.fld(e.v("tk"), "is_some")),
                                                _field_fail(e, "__hft")(
                                                    "glsl: block field type must be a constant type"
                                                ),
                                            ),
                                            e.let(
                                                "fty",
                                                bim(
                                                    e,
                                                    asp_iface(e, "type"),
                                                    "type",
                                                    e.fld(e.v("tk"), "value"),
                                                    cve_value(e, e.v("ptycv")),
                                                ),
                                            ),
                                            e.if_only(
                                                e.not_(
                                                    or_b(
                                                        e,
                                                        has(e, xx(e), e.v("fty"), "gscalar"),
                                                        or_b(
                                                            e,
                                                            has(e, xx(e), e.v("fty"), "gvec"),
                                                            has(e, xx(e), e.v("fty"), "gmat"),
                                                        ),
                                                    )
                                                ),
                                                _field_fail(e, "__hft")(
                                                    e.cat(
                                                        e.s("glsl: a block field cannot have type "),
                                                        ty_desc(e, e.v("fty")),
                                                    ),
                                                ),
                                            ),
                                            # a field whose key failed is left out (its errors leave the function)
                                            e.if_only(
                                                e.fld(e.fld(e.v("fkey"), "v"), "is_some"),
                                                push(
                                                    e,
                                                    e.v("fields"),
                                                    mk(
                                                        e,
                                                        "gfield",
                                                        e.p("key", e.fld(e.fld(e.v("fkey"), "v"), "value")),
                                                        e.p("ty", e.v("fty")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                e.incr(e.fld(e.v("i"), "v")),
                            ),
                        ),
                    ),
                ),
            ),
            tm.fail_gathered(e, "__hfc", _fail_fn(e)),
            e.ret(e.v("fields")),
        ),
    )
    _definition_fns(e, x)


def _definition_fns(e, x):
    """The declarations as host functions over the module (`c_<kind>`; the host-facing `<kind>` unwraps the module
    object): each yields the lowering wrapper over the glsl type naming the symbol (`gt_global` for a variable, a
    builtin variable or a function, `gt_block` for a uniform block), so a declaration is a host value, and an empty
    of that type inside a glsl body. A wrong argument is a panic: this runtime is the program's compile time.
    """
    pair_t = e.mb.tuple_of(e.mb.types_constkey(), ty(e))

    def wrap(obj, *fields):
        return tm.lower_wrap(e, mk(e, obj, *fields))

    def cx():
        return e.call_m(a(e, "mod"), "xx", e.tup())

    def variable_ok(sampler):
        ok = or_b(
            e,
            has(e, e.v("cx"), a(e, "ty"), "gscalar"),
            or_b(
                e,
                has(e, e.v("cx"), a(e, "ty"), "gvec"),
                has(e, e.v("cx"), a(e, "ty"), "gmat"),
            ),
        )
        return or_b(e, ok, has(e, e.v("cx"), a(e, "ty"), "gsampler")) if sampler else ok

    gl_vars = []
    for gv in GL_VARS:
        gl_vars.append(e.p(gv[0], e.s(gv[1] + gv[2])))
    _fn_def(e, x, "c_gl_fn", e.rec(e.p("name", str_(e))), e.mb.eval_value())
    fn_impl(
        e,
        x,
        "c_gl_fn",
        body(
            e,
            e.let("vars", e.map_new(str_(e), str_(e), *gl_vars)),
            e.if_only(
                e.not_(e.call_m(e.v("vars"), "has", a(e, "name"))),
                e.mb.panic(e.cat(e.s("glsl: no builtin variable "), a(e, "name"))),
            ),
            e.let(
                "vty",
                _type_of(
                    e,
                    hf(
                        e,
                        "h_parse_desc",
                        hf(e, "h_var_code", e.call_m(e.v("vars"), "get", a(e, "name"))),
                    ),
                ),
            ),
            e.ret(wrap("gt_global", e.p("name", a(e, "name")), e.p("base", e.v("vty")))),
        ),
    )
    for kind, prefix in [
        ("in_fn", "in "),
        ("out_fn", "out "),
        ("uniform_fn", "uniform "),
    ]:
        _fn_def(
            e,
            x,
            "c_" + kind,
            e.rec(e.p("mod", _gmod_t(e)), e.p("name", str_(e)), e.p("ty", ty(e))),
            e.mb.eval_value(),
        )
        fn_impl(
            e,
            x,
            "c_" + kind,
            body(
                e,
                e.let("cx", cx()),
                e.if_only(
                    e.not_(variable_ok(kind == "uniform_fn")),
                    e.mb.panic(
                        e.cat(
                            e.s("glsl: a variable cannot have type "),
                            ty_desc(e, a(e, "ty")),
                        )
                    ),
                ),
                e.call_m(
                    a(e, "mod"),
                    "declare",
                    e.rec(
                        e.p(
                            "text",
                            e.cat(
                                e.s(prefix),
                                _ir_of(e, a(e, "mod"), a(e, "ty")),
                                e.s(" "),
                                a(e, "name"),
                                e.s(";"),
                            ),
                        ),
                        e.p("name", a(e, "name")),
                    ),
                ),
                e.ret(wrap("gt_global", e.p("name", a(e, "name")), e.p("base", a(e, "ty")))),
            ),
        )
    _fn_def(
        e,
        x,
        "c_uniform_block_fn",
        e.rec(
            e.p("mod", _gmod_t(e)),
            e.p("name", str_(e)),
            e.p("layout", str_(e)),
            e.p("fields", e.list_type(pair_t)),
        ),
        e.mb.eval_value(),
    )
    fn_impl(
        e,
        x,
        "c_uniform_block_fn",
        body(
            e,
            e.let("cx", cx()),
            e.let("fs", e.list_new(lt(e, "gfield"))),
            e.foreach(
                a(e, "fields"),
                "pr",
                e.seq(
                    e.let("fty", e.mb.field(e.v("pr"), e.n(1))),
                    e.if_only(
                        e.not_(
                            or_b(
                                e,
                                has(e, e.v("cx"), e.v("fty"), "gscalar"),
                                or_b(
                                    e,
                                    has(e, e.v("cx"), e.v("fty"), "gvec"),
                                    has(e, e.v("cx"), e.v("fty"), "gmat"),
                                ),
                            )
                        ),
                        e.mb.panic(
                            e.cat(
                                e.s("glsl: a block field cannot have type "),
                                ty_desc(e, e.v("fty")),
                            )
                        ),
                    ),
                    push(
                        e,
                        e.v("fs"),
                        mk(
                            e,
                            "gfield",
                            e.p("key", e.mb.field(e.v("pr"), e.n(0))),
                            e.p("ty", e.v("fty")),
                        ),
                    ),
                ),
            ),
            e.let(
                "ref",
                e.call_m(
                    a(e, "mod"),
                    "block",
                    e.rec(
                        e.p("name", a(e, "name")),
                        e.p("layout", a(e, "layout")),
                        e.p("fields", e.v("fs")),
                    ),
                ),
            ),
            e.ret(
                wrap(
                    "gt_block",
                    e.p("name", a(e, "name")),
                    e.p("ref", e.v("ref")),
                    e.p("fields", e.v("fs")),
                )
            ),
        ),
    )
    for kind, public in [("func_fn", False), ("export_fn", True)]:
        _fn_def(
            e,
            x,
            "c_" + kind,
            e.rec(
                e.p("mod", _gmod_t(e)),
                e.p("name", str_(e)),
                e.p("params", e.list_type(str_(e))),
                e.p("ty", ty(e)),
                e.p("body", e.mb.types_expr()),
            ),
            e.mb.eval_value(),
        )
        tm.fn_module_throws(e, "c_" + kind)
        fn_impl(
            e,
            x,
            "c_" + kind,
            body(
                e,
                e.let("cx", cx()),
                e.if_only(
                    e.not_(has(e, e.v("cx"), a(e, "ty"), "gfn")),
                    e.mb.panic(
                        e.cat(
                            e.s("glsl ty must be a function type, not "),
                            ty_desc(e, a(e, "ty")),
                        )
                    ),
                ),
                count_let(e, "pn"),
                count_loop(e, "pn", a(e, "params")),
                count_let(e, "tn"),
                count_loop(e, "tn", acc(e, e.v("cx"), a(e, "ty"), "gfn", "params")),
                e.if_only(
                    e.not_(e.eq(e.fld(e.v("pn"), "v"), e.fld(e.v("tn"), "v"))),
                    e.mb.panic(
                        e.cat(
                            e.s("glsl function has "),
                            to_str(e, e.fld(e.v("pn"), "v")),
                            e.s(" parameter names but its type has "),
                            to_str(e, e.fld(e.v("tn"), "v")),
                            e.s(" parameters"),
                        )
                    ),
                ),
                e.let(
                    "sym",
                    tm.module_must(
                        e,
                        e.call_m(
                            a(e, "mod"),
                            "func",
                            e.rec(
                                e.p("name", a(e, "name")),
                                e.p("params", a(e, "params")),
                                e.p("ty", a(e, "ty")),
                                e.p("body", a(e, "body")),
                                e.p("public", e.b(public)),
                            ),
                        ),
                    ),
                ),
                e.ret(wrap("gt_global", e.p("name", e.v("sym")), e.p("base", a(e, "ty")))),
            ),
        )


def _declaration_fns(e, y):
    """The host-facing declarations (`GGFN_KINDS`): each unwraps the module object and calls its `c_<kind>`."""
    mod_t = e.fld(e.v("mod_o"), "type")
    pair_t = e.mb.tuple_of(e.mb.types_constkey(), ty(e))
    for kind, fields in [
        ("gl_fn", [("name", str_(e))]),
        ("in_fn", [("mod", mod_t), ("name", str_(e)), ("ty", ty(e))]),
        ("out_fn", [("mod", mod_t), ("name", str_(e)), ("ty", ty(e))]),
        ("uniform_fn", [("mod", mod_t), ("name", str_(e)), ("ty", ty(e))]),
        (
            "uniform_block_fn",
            [
                ("mod", mod_t),
                ("name", str_(e)),
                ("layout", str_(e)),
                ("fields", e.list_type(pair_t)),
            ],
        ),
        (
            "func_fn",
            [
                ("mod", mod_t),
                ("name", str_(e)),
                ("params", e.list_type(str_(e))),
                ("ty", ty(e)),
                ("body", e.mb.types_expr()),
            ],
        ),
        (
            "export_fn",
            [
                ("mod", mod_t),
                ("name", str_(e)),
                ("params", e.list_type(str_(e))),
                ("ty", ty(e)),
                ("body", e.mb.types_expr()),
            ],
        ),
    ]:
        tm.fn_def(
            e,
            y,
            "glsl",
            kind,
            e.rec(*[e.p(n, t_) for n, t_ in fields]),
            e.mb.eval_value(),
        )
        if kind in ("func_fn", "export_fn"):
            # Their bodies compile at the call: the errors are thrown to the module's top level.
            tm.fn_module_throws(e, kind)
        args = [e.p(n, e.call_m(a(e, n), "m", e.tup()) if n == "mod" else a(e, n)) for n, _ in fields]
        tm.fn_impl(
            e,
            y,
            kind,
            body(e, e.ret(e.call(e.fld(e.lower_v("k"), "c_" + kind), e.rec(*args)))),
        )


def _family_part(tok, k):
    if tok in ("G", "V"):
        return "f" + str(k + 1)
    if tok in ("GI", "IV"):
        return "i" + str(k + 1)
    if tok in ("GU", "UV"):
        return "u" + str(k + 1)
    if tok in ("GB", "BV"):
        return "b" + str(k + 1)
    if tok == "M":
        return "m" + str(k + 1)
    if tok == "F":
        return "f1"
    if tok == "I":
        return "i1"
    if tok == "U":
        return "u1"
    if tok == "B":
        return "b1"
    if tok == "F2":
        return "f2"
    if tok == "F3":
        return "f3"
    if tok == "F4":
        return "f4"
    if tok == "S":
        return "s1"
    raise ValueError("unknown glsl family token " + tok)


def _def_builtins(e, x):
    entries = []
    for row in BUILTINS:
        sigs = []
        for i in range(1, len(row)):
            toks = row[i].split(" ")
            any_g = False
            any_v = False
            for tok in toks:
                if tok in ("G", "GI", "GU", "GB"):
                    any_g = True
                elif tok in ("V", "IV", "UV", "BV", "M"):
                    any_v = True
            lo = 0 if any_g else 1
            hi = 3 if any_g or any_v else 1
            for k in range(lo, hi + 1):
                parts = []
                for tok in toks:
                    parts.append(_family_part(tok, k))
                sigs.append(e.s(" ".join(parts)))
        entries.append(e.p(row[0], e.list_new(str_(e), *sigs)))
    x.append(e.let("gsigs", e.map_new(str_(e), e.list_type(str_(e)), *entries)))
    _fn_def(
        e,
        x,
        "h_desc_match",
        e.rec(e.p("want", _desc_t(e)), e.p("have", t(e, "gargd_u"))),
        bool_t(e),
    )
    fn_impl(
        e,
        x,
        "h_desc_match",
        body(
            e,
            e.let("wd", a(e, "want")),
            e.ret(
                e.match_of(
                    a(e, "have"),
                    "hd",
                    None,
                    e.p(
                        "typed",
                        and_b(
                            e,
                            e.eq(e.fld(e.v("wd"), "kind"), e.fld(e.v("hd"), "kind")),
                            and_b(
                                e,
                                e.eq(e.fld(e.v("wd"), "n"), e.fld(e.v("hd"), "n")),
                                e.eq(e.fld(e.v("wd"), "mat"), e.fld(e.v("hd"), "mat")),
                            ),
                        ),
                    ),
                    e.p(
                        "num",
                        and_b(
                            e,
                            e.eq(e.fld(e.v("wd"), "n"), num(e, 1)),
                            and_b(
                                e,
                                e.not_(e.fld(e.v("wd"), "mat")),
                                e.not_(e.eq(e.fld(e.v("wd"), "kind"), e.s("bool"))),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    _fn_def(e, x, "h_args_text", e.list_type(t(e, "gargd_u")), str_(e))
    fn_impl(
        e,
        x,
        "h_args_text",
        body(
            e,
            e.let("texts", e.list_new(str_(e))),
            e.foreach(
                e.v("arg"),
                "ad",
                push(
                    e,
                    e.v("texts"),
                    e.match_of(
                        e.v("ad"),
                        "d",
                        None,
                        e.p(
                            "typed",
                            e.cat(
                                e.if_else(
                                    e.fld(e.v("d"), "mat"),
                                    e.dstr("m"),
                                    hf(e, "h_var_code", e.fld(e.v("d"), "kind")),
                                ),
                                to_str(e, e.fld(e.v("d"), "n")),
                            ),
                        ),
                        e.p("num", e.dstr("number")),
                    ),
                ),
            ),
            e.ret(e.join(e.v("texts"), ", ")),
        ),
    )
    self_type(
        e,
        x,
        "gbuiltin_t",
        e.cat(e.s("glsl builtin "), in_(e, "name")),
        e.aspect_dispatch(lv(e, "gbuiltin_m_id"), asp_id(e, "function"), asp_id(e, "bind")),
        tm.no_cast_from(e),
        tm.cast_from_panic(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "gbuiltin_m"),
                    e.eq(
                        acc(e, xx(e), a(e, "other"), "gbuiltin_m", "name"),
                        in_(e, "name"),
                    ),
                )
            ),
        ),
    )
    x.append(e.impl_interface(e.v("gbuiltin_t"), t(e, "gbuiltin_m"), e.p("name", in_(e, "name"))))
    tm.def_empty_binding(e, x, "gebinding", "glsl empty value binding")
    x.append(
        e.impl_interface(
            e.v("gbuiltin_t"),
            e.mb.eval_aspect_bind(),
            e.p("bind", tm.bind_empty(e, "gebinding")),
        )
    )
    x.append(
        e.impl_interface(
            e.v("gbuiltin_t"),
            asp_iface(e, "function"),
            e.p(
                "call",
                body(
                    e,
                    e.let("mod", _xmod(e)),
                    e.let("elems", _elements_m(e, a(e, "argument"))),
                    e.let("descs", e.list_new(lt(e, "gargd_u"))),
                    # every argument is checked before any failure leaves: the errors of all of them are the call's
                    *tm.parts_each(
                        e,
                        tm.fail_ret(e),
                        "bd",
                        lambda part: e.foreach(
                            e.v("elems"),
                            "ec",
                            part.block(
                                e.if_only(
                                    e.not_(cve_has(e, e.v("ec"))),
                                    part.fail("argument has no value"),
                                ),
                                e.let("et0", cve_type(e, e.v("ec"))),
                                e.if_else(
                                    or_b(
                                        e,
                                        has(e, xx(e), e.v("et0"), "gtype"),
                                        has(e, xx(e), e.v("et0"), "ggtype_m"),
                                    ),
                                    e.seq(
                                        e.let(
                                            "et",
                                            e.if_else(
                                                has(e, xx(e), e.v("et0"), "ggtype_m"),
                                                acc(e, xx(e), e.v("et0"), "ggtype_m", "base"),
                                                e.v("et0"),
                                            ),
                                        ),
                                        push(
                                            e,
                                            e.v("descs"),
                                            e.call(
                                                e.lower_v("gad_typed"),
                                                _desc_of(e, xx(e), e.v("et")),
                                            ),
                                        ),
                                    ),
                                    e.if_else(
                                        has_b(
                                            e,
                                            xx(e),
                                            e.v("et0"),
                                            e.eval_builtin("aspect_bool_const"),
                                        ),
                                        push(
                                            e,
                                            e.v("descs"),
                                            e.call(
                                                e.lower_v("gad_typed"),
                                                e.rec(
                                                    e.p("kind", e.dstr("bool")),
                                                    e.p("n", e.int_of(1)),
                                                    e.p("mat", dfalse(e)),
                                                ),
                                            ),
                                        ),
                                        e.if_else(
                                            is_const(e, xx(e), e.v("et0")),
                                            push(
                                                e,
                                                e.v("descs"),
                                                e.call(e.lower_v("gad_num"), e.tup()),
                                            ),
                                            part.fail(
                                                e.cat(
                                                    e.s("glsl: "),
                                                    ty_desc(e, e.v("et0")),
                                                    e.s(" is not a glsl value"),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.let("sigs", e.call_m(e.lower_v("gsigs"), "get", in_(e, "name"))),
                    count_let(e, "nd"),
                    count_loop(e, "nd", e.v("descs")),
                    e.let("chosen", e.rec(e.p("v", e.opt_none(str_(e))))),
                    e.foreach(
                        e.v("sigs"),
                        "sig",
                        e.seq(
                            e.let("parts", hf(e, "h_split", e.v("sig"))),
                            count_let(e, "np"),
                            count_loop(e, "np", e.v("parts")),
                            e.if_only(
                                e.eq(
                                    e.fld(e.v("np"), "v"),
                                    e.mb.operator_add(e.fld(e.v("nd"), "v"), num(e, 1)),
                                ),
                                e.seq(
                                    e.let("ok", e.rec(e.p("v", dtrue(e)))),
                                    e.let("i", e.rec(e.p("v", e.int_of(0)))),
                                    e.foreach(
                                        e.v("parts"),
                                        "pd",
                                        e.seq(
                                            e.if_only(
                                                e.mb.operator_gt(e.fld(e.v("i"), "v"), num(e, 0)),
                                                e.seq(
                                                    e.let(
                                                        "wd",
                                                        hf(e, "h_parse_desc", e.v("pd")),
                                                    ),
                                                    e.let(
                                                        "j",
                                                        e.rec(e.p("v", e.int_of(1))),
                                                    ),
                                                    e.foreach(
                                                        e.v("descs"),
                                                        "ad",
                                                        e.seq(
                                                            e.if_only(
                                                                and_b(
                                                                    e,
                                                                    e.eq(
                                                                        e.fld(
                                                                            e.v("j"),
                                                                            "v",
                                                                        ),
                                                                        e.fld(
                                                                            e.v("i"),
                                                                            "v",
                                                                        ),
                                                                    ),
                                                                    e.not_(
                                                                        hf_rec(
                                                                            e,
                                                                            "h_desc_match",
                                                                            e.p(
                                                                                "want",
                                                                                e.v("wd"),
                                                                            ),
                                                                            e.p(
                                                                                "have",
                                                                                e.v("ad"),
                                                                            ),
                                                                        )
                                                                    ),
                                                                ),
                                                                e.mb.set(
                                                                    e.fld(e.v("ok"), "v"),
                                                                    dfalse(e),
                                                                ),
                                                            ),
                                                            e.incr(e.fld(e.v("j"), "v")),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                            e.incr(e.fld(e.v("i"), "v")),
                                        ),
                                    ),
                                    e.if_only(
                                        and_b(
                                            e,
                                            e.fld(e.v("ok"), "v"),
                                            e.not_(e.fld(e.v("chosen"), "v", "is_some")),
                                        ),
                                        e.mb.set(
                                            e.fld(e.v("chosen"), "v"),
                                            e.opt_some(str_(e), e.v("sig")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.not_(e.fld(e.v("chosen"), "v", "is_some")),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                e.cat(
                                    e.s("glsl: no overload of "),
                                    in_(e, "name"),
                                    e.s(" takes ("),
                                    hf(e, "h_args_text", e.v("descs")),
                                    e.s(")"),
                                ),
                            ),
                        ),
                    ),
                    e.let("parts", hf(e, "h_split", e.fld(e.v("chosen"), "v", "value"))),
                    e.let("out", insts_new(e)),
                    # the tuple's own code first (a literal's parts arrive code-free, their code hoisted into the literal's)
                    _append_code(e, e.v("out"), cve_code(e, a(e, "argument"))),
                    e.let("exprs", e.list_new(str_(e))),
                    e.let("i", e.rec(e.p("v", e.int_of(0)))),
                    e.let("rty", e.rec(e.p("v", e.option_type_lowered_none()))),
                    # every argument is converted before any failure leaves: the errors of all of them are the call's
                    *tm.parts_each(
                        e,
                        tm.fail_ret(e),
                        "bo",
                        lambda part: e.foreach(
                            e.v("parts"),
                            "pd",
                            e.seq(
                                e.let("pty", _type_of(e, hf(e, "h_parse_desc", e.v("pd")))),
                                e.if_only(
                                    e.eq(e.fld(e.v("i"), "v"), num(e, 0)),
                                    e.mb.set(
                                        e.fld(e.v("rty"), "v"),
                                        e.option_type_lowered_some(e.v("pty")),
                                    ),
                                ),
                                e.if_only(
                                    e.mb.operator_gt(e.fld(e.v("i"), "v"), num(e, 0)),
                                    e.seq(
                                        e.let("j", e.rec(e.p("v", e.int_of(1)))),
                                        e.foreach(
                                            e.v("elems"),
                                            "ec",
                                            e.seq(
                                                e.if_only(
                                                    e.eq(
                                                        e.fld(e.v("j"), "v"),
                                                        e.fld(e.v("i"), "v"),
                                                    ),
                                                    part.block(
                                                        e.let(
                                                            "ev",
                                                            tm.unwrap_or(
                                                                e,
                                                                _operand_er(e, e.v("pty"), e.v("ec")),
                                                                part.fail,
                                                            ),
                                                        ),
                                                        _append_code(
                                                            e,
                                                            e.v("out"),
                                                            cve_code(e, e.v("ev")),
                                                        ),
                                                        push(
                                                            e,
                                                            e.v("exprs"),
                                                            _gv_expr(e, e.v("ev")),
                                                        ),
                                                    ),
                                                ),
                                                e.incr(e.fld(e.v("j"), "v")),
                                            ),
                                        ),
                                    ),
                                ),
                                e.incr(e.fld(e.v("i"), "v")),
                            ),
                        ),
                    ),
                    e.ret(
                        ok_cve(
                            e,
                            hf_rec(
                                e,
                                "h_stmt",
                                e.p("mod", e.v("mod")),
                                e.p("out", e.v("out")),
                                e.p("ty", e.fld(e.v("rty"), "v", "value")),
                                e.p(
                                    "expr",
                                    e.cat(
                                        in_(e, "name"),
                                        e.s("("),
                                        e.join(e.v("exprs"), ", "),
                                        e.s(")"),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            e.p("exception_type", e.option_type_lowered_none()),
        )
    )


def module(e):
    x = []
    x.append(e.let("values", e.import_local("values", values.FILE)))
    bind_value_aspects(e, x)
    x.append(e.let("errs", e.import_local("errs", errs.FILE)))
    x.append(e.let("d", e.define()))
    # A builtin call argument's descriptor: a glsl type's descriptor, or a numeric constant (any non-bool scalar).
    x.append(e.let("gargd_u", e.call_m0(e.v("d"), "union")))
    for name, tag, type_ref in [
        ("gad_typed", "typed", _desc_t(e)),
        ("gad_num", "num", e.tup()),
    ]:
        x.append(
            e.let(
                name,
                e.call_m(
                    e.v("gargd_u"),
                    "variant",
                    e.rec(e.p("tag", e.s(tag)), e.p("type_ref", type_ref)),
                ),
            )
        )
    x.append(e.option_type_let())
    _def_data(e, x)
    _def_helpers(e, x)
    _def_arith(e, x)
    _def_types(e, x)
    _conv_methods(e, x)
    _def_struct(e, x)
    _def_refs(e, x)
    _def_module(e, x)
    _def_target(e, x)
    _def_hooks(e, x)
    _def_builtins(e, x)
    _fn_def(e, x, "c_fn", e.rec(e.p("params", e.list_type(ty(e))), e.p("ret", ty(e))), ty(e))
    fn_impl(
        e,
        x,
        "c_fn",
        body(
            e,
            e.ret(mk(e, "gt_fn", e.p("params", a(e, "params")), e.p("ret", a(e, "ret")))),
        ),
    )
    _fn_def(
        e,
        x,
        "c_struct",
        e.rec(e.p("name", str_(e)), e.p("fields", e.map_type(e.mb.types_constkey(), ty(e)))),
        ty(e),
    )
    fn_impl(
        e,
        x,
        "c_struct",
        body(
            e,
            e.let("names", e.list_new(e.mb.types_constkey())),
            e.foreach(a(e, "fields"), "en", push(e, e.v("names"), e.fld(e.v("en"), "key"))),
            e.let("keys", e.call(e.eval_builtin("constkeys_canonical"), e.v("names"))),
            e.let("elems", e.list_new(ty(e))),
            e.foreach(e.v("keys"), "k", push(e, e.v("elems"), e.call_m(a(e, "fields"), "get", e.v("k")))),
            e.ret(
                mk(
                    e,
                    "gt_struct",
                    e.p("id", tm.fresh_unique(e)),
                    e.p("name", a(e, "name")),
                    e.p("keys", e.v("keys")),
                    e.p("elems", e.v("elems")),
                )
            ),
        ),
    )
    _fn_def(e, x, "c_desc", e.rec(e.p("xx", xx_t(e)), e.p("ty", ty(e))), _desc_t(e))
    fn_impl(e, x, "c_desc", body(e, e.ret(_desc_of(e, xx(e), a(e, "ty")))))
    x.append(e.let("glsl_b", e.def_func(e.v("d"), "glsl")))
    x.append(
        e.func_impl(
            e.v("glsl_b"),
            e.tup(),
            e.option_type_some(t(e, "gmod")),
            e.mb.opt_none_type(),
            e.stage(
                e.seq(
                    e.let(
                        "m",
                        mk(
                            e,
                            "gmod",
                            e.p("n", num(e, 0)),
                            e.p("xx", e.opt_none(e.types_expr_context())),
                            e.p("decls", e.list_new(str_(e))),
                            e.p("funcs", e.list_new(str_(e))),
                            e.p("labels", e.list_new(lt(e, "glabel"))),
                            e.p("defs", e.list_new(lt(e, "gdef"))),
                        ),
                    ),
                    e.let("tgt", mk(e, "gtarget", e.p("mod", e.v("m")))),
                    e.let("vx", e.call(e.eval_builtin("eval_context"), e.tup())),
                    e.let(
                        "sc",
                        e.call(
                            e.eval_builtin("scope"),
                            e.rec(
                                e.p("vx", e.v("vx")),
                                e.p(
                                    "entries",
                                    e.map_new(e.mb.types_constkey(), e.mb.eval_binding()),
                                ),
                            ),
                        ),
                    ),
                    e.let(
                        "ctx",
                        e.call(
                            e.eval_builtin("expr_context"),
                            e.rec(
                                e.p("scope", e.v("sc")),
                                e.p("target", e.mb.as_(e.v("tgt"), e.mb.eval_target())),
                                e.p("vx", e.v("vx")),
                                e.p("exception_type", e.mb.opt_none_type()),
                            ),
                        ),
                    ),
                    e.call_m(e.v("m"), "set_xx", e.v("ctx")),
                    e.ret(e.v("m")),
                )
            ),
        )
    )
    x.append(e.finish(e.v("d")))
    defs = []
    defs.append(e.p("new", e.fld(e.v("glsl_b"), "func")))
    defs.append(e.p("mod_t", t(e, "gmod")))
    defs.append(e.p("fn", e.v("c_fn")))
    defs.append(e.p("desc", e.v("c_desc")))
    defs.append(e.p("struct", e.v("c_struct")))
    defs.append(e.p("field_t", t(e, "gfield")))
    defs.append(e.p("field_new", e.fld(e.v("gfield"), "new")))
    for obj in [
        "gt_scalar",
        "gt_vec",
        "gt_mat",
        "gt_void",
        "gt_sampler",
        "gt_global",
        "gt_block",
        "gbuiltin_t",
    ]:
        defs.append(e.p(obj + "_new", e.fld(e.v(obj), "new")))
    for kind in GGFN_KINDS:
        defs.append(e.p("c_" + kind, e.v("c_" + kind)))
    x.append(e.ret(e.rec(*defs)))

    # The type objects and hooks are made at the stage above: lowered, their constructors (callable types) are the
    # functions this host-facing level calls (`lty`, `mk_arg`); at one level a constructor is a type, not callable.
    y = []
    y.append(e.let("k", e.lower(e.mb.seq(x))))
    exported = []
    for kind in KINDS:
        exported.append(kind)
        y.append(e.let(kind, lty(e, "gt_scalar", e.rec(e.p("kind", e.s(kind))))))
        for n in range(2, 5):
            name = ("" if kind == "float" else kind[0]) + "vec" + str(n)
            exported.append(name)
            y.append(
                e.let(
                    name,
                    lty(
                        e,
                        "gt_vec",
                        e.rec(e.p("kind", e.s(kind)), e.p("n", e.int_of(n))),
                    ),
                )
            )
    for n in range(2, 5):
        exported.append("mat" + str(n))
        y.append(e.let("mat" + str(n), lty(e, "gt_mat", e.rec(e.p("n", e.int_of(n))))))
    exported.append("void")
    y.append(e.let("void", lty(e, "gt_void", e.tup())))
    exported.append("sampler2D")
    y.append(e.let("sampler2D", lty(e, "gt_sampler", e.tup())))
    exported.extend(GGFN_KINDS)
    y.append(e.let("d", e.define()))
    builtins = []
    for row in BUILTINS:
        builtins.append(
            e.p(
                row[0],
                tm.lower_wrap(e, lty(e, "gbuiltin_t", e.rec(e.p("name", e.s(row[0]))))),
            )
        )
    y.append(e.let("gbuiltins", e.rec(*builtins)))
    y.append(e.option_type_let())
    y.append(e.let("mod_o", e.def_object(e.v("d"), "glsl module")))
    y.append(e.object_impl(e.v("mod_o"), e.rec(e.p("m", e.fld(e.v("k"), "mod_t")))))
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "render",
            e.tup(),
            e.option_type_some(_render_t(e)),
            e.stage(e.call_m(in_(e, "m"), "render", e.tup())),
        )
    )
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "m",
            e.tup(),
            e.option_type_some(e.fld(e.v("k"), "mod_t")),
            e.stage(in_(e, "m")),
        ),
    )
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "decl",
            str_(e),
            e.option_type_none(),
            e.stage(e.call_m(in_(e, "m"), "decl", e.v("arg"))),
        )
    )
    _declaration_fns(e, y)
    y.append(e.let("glsl_b", e.def_func(e.v("d"), "glsl")))
    y.append(
        e.func_impl(
            e.v("glsl_b"),
            e.tup(),
            e.option_type_some(e.fld(e.v("mod_o"), "type")),
            e.mb.opt_none_type(),
            e.stage(
                mk_arg(
                    e,
                    "mod_o",
                    e.rec(e.p("m", e.call(e.fld(e.lower_v("k"), "new"), e.tup()))),
                )
            ),
        )
    )
    y.append(e.finish(e.v("d")))
    ydefs = []
    ydefs.append(e.p("new", e.fld(e.v("glsl_b"), "func")))
    ydefs.append(e.p("mod_t", e.fld(e.v("mod_o"), "type")))
    for name in ["fn", "desc", "struct", "field_t", "field_new"]:
        ydefs.append(e.p(name, e.fld(e.v("k"), name)))
    for name in exported:
        ydefs.append(e.p(name, e.v(name)))
    ydefs.append(e.p("builtins", e.v("gbuiltins")))
    y.append(e.ret(e.rec(*ydefs)))

    top = []
    top.append(e.let("k", e.lower(e.mb.seq(y))))
    exports = []
    for name in [
        "new",
        "mod_t",
        "fn",
        "desc",
        "struct",
        "field_t",
        "field_new",
        "builtins",
    ]:
        exports.append(e.p(name, e.fld(e.v("k"), name)))
    for name in exported:
        exports.append(e.p(name, e.fld(e.v("k"), name)))
    top.append(e.ret(e.rec(*exports)))
    return top


def _def_data(e, x):
    def_iface(e, x, "gfield_m")
    def_obj(
        e,
        x,
        "gfield",
        "glsl block field",
        e.rec(e.p("key", e.mb.types_constkey()), e.p("ty", ty(e))),
    )
    accessor(e, x, "gfield", "key", e.mb.types_constkey())
    accessor(e, x, "gfield", "ty", ty(e))
    def_iface(e, x, "gtype", e.p("ir", str_(e)))
    def_iface(e, x, "gscalar", e.p("kind", str_(e)))
    def_iface(e, x, "gvec", e.p("kind", str_(e)), e.p("n", int_t(e)))
    def_iface(e, x, "gmat", e.p("n", int_t(e)))
    def_iface(e, x, "gvoid")
    def_iface(e, x, "gsampler")
    def_iface(
        e,
        x,
        "gstruct",
        e.p("id", tm.unique_t(e)),
        e.p("name", str_(e)),
        e.p("keys", e.list_type(e.mb.types_constkey())),
        e.p("elems", e.list_type(ty(e))),
    )
    def_iface(e, x, "gfn", e.p("params", e.list_type(ty(e))), e.p("ret", ty(e)))
    def_iface(e, x, "ggtype_m", e.p("name", str_(e)), e.p("base", ty(e)))
    def_iface(
        e,
        x,
        "gblock_m",
        e.p("fields", e.list_type(t(e, "gfield"))),
        e.p("name", str_(e)),
    )
    def_iface(e, x, "gbuiltin_m", e.p("name", str_(e)))
    for vo in ["ginst", "glabel", "gmod"]:
        def_iface(e, x, vo + "_m")
    opt_str = e.call(e.mb.types_option(), str_(e))
    # A body statement (glsl_flow.py: what `label` and `value` are per `kind`).
    def_obj(
        e,
        x,
        "ginst",
        "glsl statement",
        e.rec(
            e.p("kind", str_(e)),
            e.p("text", str_(e)),
            e.p("label", opt_str),
            e.p("value", opt_str),
            e.p("writes", e.list_type(str_(e))),
        ),
    )
    for field, typ in [
        ("kind", str_(e)),
        ("text", str_(e)),
        ("label", opt_str),
        ("value", opt_str),
        ("writes", e.list_type(str_(e))),
    ]:
        accessor(e, x, "ginst", field, typ)
    def_obj(
        e,
        x,
        "glabel",
        "glsl block label",
        e.rec(e.p("key", e.types_jump_key()), e.p("name", str_(e))),
    )
    accessor(e, x, "glabel", "key", e.types_jump_key())
    accessor(e, x, "glabel", "name", str_(e))
    def_obj(e, x, "gcode", "glsl code", e.rec(e.p("insts", insts_t(e))))
    x.append(e.impl_interface(e.v("gcode"), e.mb.builtin("eval", "code_dyn")))
    method(e, x, "gcode", "insts", e.tup(), insts_t(e), in_(e, "insts"))
    def_obj(
        e,
        x,
        "gval",
        "glsl value",
        e.rec(e.p("ty", ty(e)), e.p("expr", str_(e)), e.p("temp", bool_t(e))),
    )
    x.append(
        e.impl_interface(
            e.v("gval"),
            e.fld(e.v("values"), "retag"),
            e.p(
                "retag",
                mk(
                    e,
                    "gval",
                    e.p("ty", e.v("arg")),
                    e.p("expr", in_(e, "expr")),
                    e.p("temp", in_(e, "temp")),
                ),
            ),
        )
    )
    accessor(e, x, "gval", "expr", str_(e))
    accessor(e, x, "gval", "ty", ty(e))
    accessor(e, x, "gval", "temp", bool_t(e))
    x.append(
        e.impl_interface(
            e.v("gval"),
            e.mb.eval_value(),
            e.p("type", in_(e, "ty")),
            e.p("artifact_exporter", tm.artifact_exporter_impl(e, "gval")),
        )
    )
    tm.def_record(e, x, "gdef", "glsl definition", [("id", tm.unique_t(e)), ("ref", tm.str_(e))])
    def_obj(
        e,
        x,
        "gmod",
        "glsl module",
        e.rec(
            e.p("n", int_t(e)),
            e.p("xx", e.call(e.mb.types_option(), e.types_expr_context())),
            e.p("decls", e.list_type(str_(e))),
            e.p("funcs", e.list_type(str_(e))),
            e.p("labels", e.list_type(t(e, "glabel"))),
            e.p("defs", e.list_type(t(e, "gdef"))),
        ),
    )
    def_obj(e, x, "gtarget", "glsl target", e.rec(e.p("mod", _gmod_t(e))))
    accessor(e, x, "gtarget", "mod", _gmod_t(e))
    def_obj(e, x, "gbinding", "glsl binding", e.rec(e.p("ty", ty(e)), e.p("name", str_(e))))
    x.append(
        e.impl_interface(
            e.v("gbinding"),
            e.mb.eval_binding(),
            e.p(
                "use",
                ok_cve(e, cv_of(e, a(e, "code"), _gval_new(e, in_(e, "ty"), in_(e, "name")))),
            ),
            e.p("drop", binding_drop_body(e)),
            e.p("fork", outer(e)),
            e.p("merge", e.eresult_ok(e.mb.eval_binding(), outer(e))),
        )
    )
    def_obj(e, x, "gt_scalar", "glsl scalar type", e.rec(e.p("kind", str_(e))))
    def_obj(
        e,
        x,
        "gt_vec",
        "glsl vector type",
        e.rec(e.p("kind", str_(e)), e.p("n", int_t(e))),
    )
    def_obj(e, x, "gt_mat", "glsl matrix type", e.rec(e.p("n", int_t(e))))
    def_obj(e, x, "gt_void", "glsl void type", e.tup())
    def_obj(e, x, "gt_sampler", "glsl sampler type", e.tup())
    # A user struct: `id` its identity, `name` the hint its module mints the declaration's name from (gmod.ir).
    def_obj(
        e,
        x,
        "gt_struct",
        "glsl struct type",
        e.rec(
            e.p("id", tm.unique_t(e)),
            e.p("name", str_(e)),
            e.p("keys", e.list_type(e.mb.types_constkey())),
            e.p("elems", e.list_type(ty(e))),
        ),
    )
    def_obj(
        e,
        x,
        "gt_fn",
        "glsl function type",
        e.rec(e.p("params", e.list_type(ty(e))), e.p("ret", ty(e))),
    )
    def_obj(
        e,
        x,
        "gt_global",
        "glsl global type",
        e.rec(e.p("name", str_(e)), e.p("base", ty(e))),
    )
    def_obj(
        e,
        x,
        "gt_block",
        "glsl uniform block type",
        e.rec(
            e.p("name", str_(e)),
            e.p("ref", str_(e)),
            e.p("fields", e.list_type(t(e, "gfield"))),
        ),
    )
    def_obj(e, x, "gbuiltin_t", "glsl builtin function", e.rec(e.p("name", str_(e))))
    for vo in ["ginst", "glabel", "gmod", "gfield"]:
        marker_type(e, x, vo, vo, vo + "_m", e.aspect_dispatch(lv(e, vo + "_m_id")))
        x.append(e.impl_interface(e.v(vo), t(e, vo + "_m")))


def _def_helpers(e, x):
    _fn_def(e, x, "h_utf8", e.list_type(e.mb.types_byte()), str_(e))
    _fn_def(e, x, "h_insts", code_t(e), insts_t(e))
    _fn_def(e, x, "h_code", insts_t(e), code_t(e))
    x.append(e.let("h_append_b", e.def_func(e.v("d"), "glsl.h_append")))
    x.append(e.let("h_append", e.fld(e.v("h_append_b"), "func")))
    e.fn_sigs["h_append"] = [
        e.rec(e.p("out", insts_t(e)), e.p("code", code_t(e))),
        e.option_type_none(),
        e.option_type_none(),
    ]
    _fn_def(e, x, "h_is_glsl", e.rec(e.p("xx", xx_t(e)), e.p("cv", cve_t(e))), bool_t(e))
    _fn_def(e, x, "h_ir", e.rec(e.p("xx", xx_t(e)), e.p("ty", ty(e))), str_(e))
    _fn_def(e, x, "h_desc", e.rec(e.p("xx", xx_t(e)), e.p("ty", ty(e))), _desc_t(e))
    _fn_def(e, x, "h_type_of", _desc_t(e), ty(e))
    _fn_def(e, x, "h_parse_desc", str_(e), _desc_t(e))
    _fn_def(e, x, "h_split", str_(e), e.list_type(str_(e)))
    _fn_def(e, x, "h_float_lit", e.types_double(), str_(e))
    _fn_def(
        e,
        x,
        "h_operand",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("ty", ty(e)),
            e.p("cv", cve_t(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_operand")
    _fn_def(e, x, "h_const_str", e.rec(e.p("xx", xx_t(e)), e.p("cv", cve_t(e))), str_(e))
    _fn_def(
        e,
        x,
        "h_stmt",
        e.rec(
            e.p("mod", _gmod_t(e)),
            e.p("out", insts_t(e)),
            e.p("ty", ty(e)),
            e.p("expr", str_(e)),
        ),
        cve_t(e),
    )
    _fn_def(
        e,
        x,
        "h_arith",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _gmod_t(e)),
            e.p("op", str_(e)),
            e.p("self", ty(e)),
            e.p("a", cve_t(e)),
            e.p("b", cve_t(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_arith")
    _fn_def(
        e,
        x,
        "h_ushr",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _gmod_t(e)),
            e.p("self", ty(e)),
            e.p("a", cve_t(e)),
            e.p("b", cve_t(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_ushr")
    _fn_def(
        e,
        x,
        "h_logic",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _gmod_t(e)),
            e.p("op", str_(e)),
            e.p("self", ty(e)),
            e.p("a", cve_t(e)),
            e.p("b", cve_t(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_logic")
    _fn_def(
        e,
        x,
        "h_cmp",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _gmod_t(e)),
            e.p("op", str_(e)),
            e.p("self", ty(e)),
            e.p("a", cve_t(e)),
            e.p("b", cve_t(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_cmp")
    _fn_def(
        e,
        x,
        "h_unop",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _gmod_t(e)),
            e.p("op", str_(e)),
            e.p("ty", ty(e)),
            e.p("a", cve_t(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_unop")
    _fn_def(e, x, "h_gval", e.rec(e.p("xx", xx_t(e)), e.p("cv", cve_t(e))), cve_t(e))
    _fn_def(
        e,
        x,
        "h_construct",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _gmod_t(e)),
            e.p("ty", ty(e)),
            e.p("argument", cve_t(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_construct")
    _fn_def(e, x, "h_components", e.rec(e.p("xx", xx_t(e)), e.p("ty", ty(e))), int_t(e))
    _fn_def(
        e,
        x,
        "h_elements",
        e.rec(e.p("xx", xx_t(e)), e.p("loc", loc_t(e)), e.p("cv", cve_t(e))),
        e.list_type(e.mb.types_cve()),
    )
    fn_fails(e, "h_elements")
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
            e.if_else(
                e.fld(e.v("tk"), "is_some"),
                # every element is taken before any failure leaves: the errors of all of them are the tuple's
                e.seq(
                    *tm.parts_each(
                        e,
                        _fail_fn(e),
                        "he",
                        lambda part: e.foreach(
                            e.fld(e.v("tk"), "value"),
                            "er",
                            part.block(push(e, e.v("els"), tm.unwrap_or(e, e.v("er"), part.fail))),
                        ),
                    ),
                ),
                push(e, e.v("els"), a(e, "cv")),
            ),
            e.ret(e.v("els")),
        ),
    )

    fn_impl(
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
                    e.p("none", insts_new(e)),
                    e.p(
                        "target",
                        e.match_er(
                            e.call_m(e.v("c"), "cast", lt(e, "gcode")),
                            "r",
                            e.call_m(e.v("r"), "insts", e.tup()),
                            e.mb.panic(e.s("glsl: code belongs to another target")),
                        ),
                    ),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_code",
        body(
            e,
            e.ret(e.mb.as_(mk_arg(e, "gcode", e.rec(e.p("insts", e.v("arg")))), code_t(e))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_append",
        body(
            e,
            e.foreach(hf(e, "h_insts", a(e, "code")), "i", push(e, a(e, "out"), e.v("i"))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_is_glsl",
        body(
            e,
            e.ret(
                e.if_else(
                    cve_has(e, a(e, "cv")),
                    has(e, xx(e), cve_type(e, a(e, "cv")), "gtype"),
                    e.b(False),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_ir",
        body(
            e,
            e.let("lk", lookup(e, xx(e), a(e, "ty"), lt(e, "gtype"))),
            e.if_only(
                e.not_(e.fld(e.v("lk"), "is_some")),
                e.mb.panic(e.cat(e.s("glsl: not a glsl type: "), ty_desc(e, a(e, "ty")))),
            ),
            e.ret(bim0(e, lt(e, "gtype"), "ir", e.fld(e.v("lk"), "value"))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_desc",
        body(
            e,
            e.if_only(
                has(e, xx(e), a(e, "ty"), "gscalar"),
                ret_m(
                    e,
                    e.rec(
                        e.p("kind", acc(e, xx(e), a(e, "ty"), "gscalar", "kind")),
                        e.p("n", e.int_of(1)),
                        e.p("mat", dfalse(e)),
                    ),
                ),
            ),
            e.if_only(
                has(e, xx(e), a(e, "ty"), "gvec"),
                ret_m(
                    e,
                    e.rec(
                        e.p("kind", acc(e, xx(e), a(e, "ty"), "gvec", "kind")),
                        e.p("n", acc(e, xx(e), a(e, "ty"), "gvec", "n")),
                        e.p("mat", dfalse(e)),
                    ),
                ),
            ),
            e.if_only(
                has(e, xx(e), a(e, "ty"), "gmat"),
                ret_m(
                    e,
                    e.rec(
                        e.p("kind", e.dstr("float")),
                        e.p("n", acc(e, xx(e), a(e, "ty"), "gmat", "n")),
                        e.p("mat", e.mb.as_(e.b(True), bool_t(e))),
                    ),
                ),
            ),
            e.if_only(
                has(e, xx(e), a(e, "ty"), "gsampler"),
                ret_m(
                    e,
                    e.rec(
                        e.p("kind", e.dstr("sampler")),
                        e.p("n", e.int_of(1)),
                        e.p("mat", dfalse(e)),
                    ),
                ),
            ),
            # A struct is one component of its own kind: no operator or constructor mixes it with numbers.
            e.if_only(
                has(e, xx(e), a(e, "ty"), "gstruct"),
                ret_m(
                    e,
                    e.rec(
                        e.p("kind", e.dstr("struct")),
                        e.p("n", e.int_of(1)),
                        e.p("mat", dfalse(e)),
                    ),
                ),
            ),
            e.mb.panic(e.cat(e.s("glsl: type has no components: "), ty_desc(e, a(e, "ty")))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_type_of",
        body(
            e,
            e.if_only(
                a(e, "mat"),
                ret_m(e, e.mb.as_(mk(e, "gt_mat", e.p("n", a(e, "n"))), ty(e))),
            ),
            e.if_only(
                e.eq(a(e, "kind"), e.s("sampler")),
                ret_m(e, e.mb.as_(mk_arg(e, "gt_sampler", e.tup()), ty(e))),
            ),
            e.if_only(
                e.eq(a(e, "n"), num(e, 1)),
                ret_m(e, e.mb.as_(_scalar_t(e, a(e, "kind")), ty(e))),
            ),
            e.ret(e.mb.as_(_vec_t(e, a(e, "kind"), a(e, "n")), ty(e))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_parse_desc",
        body(
            e,
            e.let(
                "st",
                e.rec(
                    e.p("kind", e.dstr("")),
                    e.p("n", e.int_of(0)),
                    e.p("i", e.int_of(0)),
                ),
            ),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), e.v("arg")),
                "b",
                e.seq(
                    e.let("c", e.mb.as_(e.v("b"), int_t(e))),
                    e.if_else(
                        e.eq(e.fld(e.v("st"), "i"), num(e, 0)),
                        e.mb.set(
                            e.fld(e.v("st"), "kind"),
                            e.if_else(
                                e.eq(e.v("c"), num(e, ord("f"))),
                                e.dstr("float"),
                                e.if_else(
                                    e.eq(e.v("c"), num(e, ord("i"))),
                                    e.dstr("int"),
                                    e.if_else(
                                        e.eq(e.v("c"), num(e, ord("u"))),
                                        e.dstr("uint"),
                                        e.if_else(
                                            e.eq(e.v("c"), num(e, ord("b"))),
                                            e.dstr("bool"),
                                            e.if_else(
                                                e.eq(e.v("c"), num(e, ord("s"))),
                                                e.dstr("sampler"),
                                                e.dstr("mat"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        e.mb.set(
                            e.fld(e.v("st"), "n"),
                            e.mb.operator_sub(e.v("c"), e.int_of(ord("0"))),
                        ),
                    ),
                    e.incr(e.fld(e.v("st"), "i")),
                ),
            ),
            e.if_only(
                e.eq(e.fld(e.v("st"), "kind"), e.s("mat")),
                ret_m(
                    e,
                    e.rec(
                        e.p("kind", e.dstr("float")),
                        e.p("n", e.fld(e.v("st"), "n")),
                        e.p("mat", e.mb.as_(e.b(True), bool_t(e))),
                    ),
                ),
            ),
            e.ret(
                e.rec(
                    e.p("kind", e.fld(e.v("st"), "kind")),
                    e.p("n", e.fld(e.v("st"), "n")),
                    e.p("mat", dfalse(e)),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_split",
        body(
            e,
            e.let("out", e.list_new(str_(e))),
            e.let("cur", e.rec(e.p("b", e.list_new(e.mb.types_byte())))),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), e.v("arg")),
                "b",
                e.if_else(
                    e.eq(e.mb.as_(e.v("b"), int_t(e)), num(e, ord(" "))),
                    e.seq(
                        push(e, e.v("out"), hf(e, "h_utf8", e.fld(e.v("cur"), "b"))),
                        e.mb.set(e.fld(e.v("cur"), "b"), e.list_new(e.mb.types_byte())),
                    ),
                    push(e, e.fld(e.v("cur"), "b"), e.v("b")),
                ),
            ),
            push(e, e.v("out"), hf(e, "h_utf8", e.fld(e.v("cur"), "b"))),
            e.ret(e.v("out")),
        ),
    )
    fn_impl(
        e,
        x,
        "h_float_lit",
        body(
            e,
            e.let("s", to_str(e, e.v("arg"))),
            e.let("st", e.rec(e.p("frac", e.int_of(0)))),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), e.v("s")),
                "b",
                e.seq(
                    e.let("c", e.mb.as_(e.v("b"), int_t(e))),
                    e.if_only(
                        or_b(
                            e,
                            e.eq(e.v("c"), num(e, ord("."))),
                            or_b(
                                e,
                                e.eq(e.v("c"), num(e, ord("e"))),
                                or_b(
                                    e,
                                    e.eq(e.v("c"), num(e, ord("E"))),
                                    e.eq(e.v("c"), num(e, ord("n"))),
                                ),
                            ),
                        ),
                        e.mb.set(e.fld(e.v("st"), "frac"), e.int_of(1)),
                    ),
                ),
            ),
            e.ret(
                e.if_else(
                    e.eq(e.fld(e.v("st"), "frac"), num(e, 1)),
                    e.v("s"),
                    e.cat(e.v("s"), e.s(".0")),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_operand",
        body(
            e,
            e.if_only(
                e.not_(cve_has(e, a(e, "cv"))),
                fail_err(e, loc(e), "operand has no value"),
            ),
            e.ret(must_ok(e, cast_value(e, xx(e), loc(e), a(e, "ty"), a(e, "cv")))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_const_str",
        body(
            e,
            e.let(
                "sk",
                lookup(e, xx(e), cve_type(e, a(e, "cv")), e.mb.eval_aspect_string_const()),
            ),
            e.if_only(
                e.not_(e.fld(e.v("sk"), "is_some")),
                e.mb.panic(e.s("glsl: expected a constant string")),
            ),
            e.ret(
                bim(
                    e,
                    e.mb.eval_aspect_string_const(),
                    "get",
                    e.fld(e.v("sk"), "value"),
                    cve_value(e, a(e, "cv")),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_stmt",
        body(
            e,
            e.let("r", _fresh(e, a(e, "mod"))),
            push(
                e,
                a(e, "out"),
                decl_inst(
                    e,
                    _ir_of(e, a(e, "mod"), a(e, "ty")),
                    e.v("r"),
                    a(e, "expr"),
                ),
            ),
            e.ret(cv_of(e, _code_of(e, a(e, "out")), _gval_temp(e, a(e, "ty"), e.v("r")))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_gval",
        body(
            e,
            e.let("gt", cve_type(e, a(e, "cv"))),
            e.ret(
                cv_of(
                    e,
                    cve_code(e, a(e, "cv")),
                    _gval_new(
                        e,
                        acc(e, a(e, "xx"), e.v("gt"), "ggtype_m", "base"),
                        acc(e, a(e, "xx"), e.v("gt"), "ggtype_m", "name"),
                    ),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_components",
        body(
            e,
            e.let("d", _desc_of(e, xx(e), a(e, "ty"))),
            e.ret(
                e.if_else(
                    e.fld(e.v("d"), "mat"),
                    e.mb.operator_mul(e.fld(e.v("d"), "n"), e.fld(e.v("d"), "n")),
                    e.fld(e.v("d"), "n"),
                )
            ),
        ),
    )
    def_flow(e, x, _fn_def)
    fn_impl(
        e,
        x,
        "h_utf8",
        body(
            e,
            e.ret(
                e.match_of(
                    e.call(e.eval_builtin("str_from_utf8"), e.v("arg")),
                    "__s",
                    None,
                    e.p("some", e.v("__s")),
                    e.p("none", e.mb.panic(e.s("glsl: text is not valid UTF-8"))),
                )
            ),
        ),
    )
