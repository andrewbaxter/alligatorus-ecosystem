"""wat-2.0.atz: WebAssembly text target.

Conversions: `as` only converts losslessly and never between pointer types or between pointers and integers; a
pointer type casts from itself and from constant literals. `i1` is the bool (what comparisons yield and `if` reads):
it casts from itself and from a bool constant (`true as i1`) only, never from a number, and no integer type casts
from it. The unsafe conversions are named constant functions taking `{value, to}`: `ptr_cast` (pointer to another
pointer type), `ptr_to_int` (pointer to i32) and `int_to_ptr` (i32 to a pointer type). Binary operators (not shifts)
over two numeric types widen losslessly to the type holding the other (`target_mb.num_op`); signed with unsigned and
an integer too wide for the float are errors; a number constant takes the other operand's type. Internal symbols are
minted per module from a hint; only exports and imports carry user names. Dependencies (`func_dep`, `alloc_dep`,
`data_dep`, `cstr_dep`) are identified by the instance, never by name: two apps or libraries naming a dependency
alike define two items. The module's SipHash key block is reached through `mod.siphash_key()`.
"""

from .. import target_mb as tm

from ..core import elem_view, errs, meta, srcmap, values
from ..target_mb import (
    bind_value_aspects,
    drop_id,
    elem_id,
    INT_SPECS,
    er_str_t,
    composite_shape_impls,
    composite_parts_impl,
    er_cve_t,
    indexed,
    zip_lists,
    reversed_codes,
    append_code,
    must_ok,
    retag_cv,
    binop_body,
    cmp_body,
    set_impl,
    bind_impl,
    binding_impl,
    any_elem_drops,
    composite_exits,
    if_hook,
    match_hook,
    value_aspects,
    a,
    acc,
    accessor,
    aggregate_layout_impls,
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
    const_eval_in,
    count_let,
    count_loop,
    cv_bits,
    cv_no,
    cv_of,
    cve_code,
    cve_ended,
    cve_has,
    cast_parts_deferred,
    cve_t,
    deferred,
    errs_fn,
    cve_type,
    cve_value,
    def_iface,
    def_obj,
    dfalse,
    err_cve,
    fn_impl,
    fn_fails,
    graft,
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
    index_key,
    key_str,
    loc,
    loc_t,
    lookup,
    lookup_v,
    lt,
    lty,
    lv,
    marker_type,
    method,
    mk,
    mk_arg,
    no_cast_to,
    num,
    ok_cve,
    num_op,
    op,
    op_id,
    op_iface,
    or_b,
    outer,
    push,
    recv_of,
    reinterpret,
    ret_m,
    retag_values,
    self_type,
    short_circuit_body,
    src_bits,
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
    unwrap_m,
    unwrap_or,
    gather_let,
    fail_collect,
    fail_gathered,
    fail_ret,
    fail_if_any,
    xx,
    xx_t,
)

# The aspects of the numeric types `num_op` widens across: integer, float, target type.
NUM_IFACES = ("wint", "wfloat", "wtype")

TARGET = "wasm"
# The shadow stack: the region of linear memory holding every function's frame (its bound composites, each a struct
# at an offset in the frame). `$__sp` (a mutable global) is the stack pointer, growing down from the region's end;
# a function with a frame moves it on entry and restores it at every return.
STACK_SIZE = 1 << 20


def _fn_def(e, out, name, arg_type, ret):
    return tm.fn_def(e, out, TARGET, name, arg_type, ret)


def _retag_wval(e, value, type_):
    """The wasm value `value` (a `wval`) viewed as the type `type_`: values.atz's `retag`, implemented by `wval`."""
    return bim(e, e.lower(e.fld(e.v("values"), "retag")), "retag", value, type_)


def _unwrap_s(e, res):
    """The `ok` of `res` in a hook yielding `eresult(str)` (the function compile): its errors are the hook's result."""
    return unwrap_m(e, res, str_(e))


def _fail_er(e, result_type, loc_):
    """The `fail` of a method yielding `eresult(result_type)`: its error result (a message at `loc_`)."""
    return tm.Fail(
        lambda msg: ret_m(e, e.eresult_err(result_type, loc_, e.s(msg) if isinstance(msg, str) else msg)),
        lambda errs: ret_m(e, e.eresult_errs(result_type, errs)),
        True,
    )


def _wval_t(e):
    return t(e, "wval")


def _wmod_t(e):
    return t(e, "wmod")


META_EXPORTS = ["meta_t", "meta_other", "meta_new"]


def _render_t(e, meta_t):
    return e.rec(e.p("wat", str_(e)), e.p("meta", e.list_type(meta_t)), e.p("frames", str_(e)))


def _insts_t(e):
    return e.list_type(t(e, "winst"))


def _int_ty(e, name):
    return tm.int_ty(e, "wt_int", name)


def _initial_bind_impl(e, x, obj):
    """`initial_bind`: a parameter slot of this target (one local for a scalar) becomes this target's binding, typed
    as the parameter (a type delegating its aspects here keeps its own identity)."""
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_initial_bind(),
            e.p(
                "initial_bind",
                body(
                    e,
                    e.let(
                        "ps",
                        e.call(
                            e.mb.must_reinterpret(),
                            e.tup(a(e, "slot"), lt(e, "wparam")),
                        ),
                    ),
                    e.let("pty", e.call_m(e.v("ps"), "ty", e.tup())),
                    e.foreach(
                        e.call_m(e.v("ps"), "slots", e.tup()),
                        "s0",
                        ret_m(
                            e,
                            e.eresult_ok(
                                e.mb.eval_binding(),
                                mk(
                                    e,
                                    "wbinding",
                                    e.p("ty", e.v("pty")),
                                    e.p("slot", _wval_slot(e, e.v("pty"), e.v("s0"))),
                                ),
                            ),
                        ),
                    ),
                    e.mb.panic(e.s("wasm: parameter without a slot")),
                ),
            ),
        )
    )


def _conv_methods(e, x):
    """Lossy numeric conversions as methods on int and float values (`as` only converts losslessly): `wrap(T)` wraps an
    integer into the integer type `T` (two's complement: narrowing, extension by the source's signedness, or a
    reinterpretation at the same width); `trunc(T)` truncates a float toward zero into the integer type `T` (trapping
    when out of range); `to_float(T)` rounds an integer or a float to the float type `T`. One bound method type each
    (`wconv_wrap`, `wconv_trunc`, `wconv_to_float`).
    """
    to = e.v("to")
    v = e.v("v")
    st = e.v("st")

    def when(cond, result):
        return e.if_only(cond, ret_m(e, result))

    def conv_via(op_, signed):
        return hf_rec(
            e,
            "h_conv",
            e.p("loc", loc(e)),
            e.p("mod", _xmod(e)),
            e.p("op", _conv_name(e, to, op_, st, signed)),
            e.p("a", v),
            e.p("to", to),
        )

    def kinds(src, dest):
        return and_b(e, has(e, xx(e), st, src), has(e, xx(e), to, dest))

    def conversion(op_, *stmts):
        tm.conversion_method(e, x, "wconv_" + op_, "wasm", _xmod(e), op_, stmts)

    conversion(
        "wrap",
        when(
            kinds("wint", "wint"),
            e.if_else(
                e.eq(_wide(e, xx(e), st), _wide(e, xx(e), to)),
                e.if_else(
                    e.mb.operator_lt(acc(e, xx(e), to, "wint", "bits"), cv_bits(e, st, "wint")),
                    _narrow(e, v, to),
                    retag_cv(e, v, to, _xmod(e)),
                ),
                e.if_else(
                    _wide(e, xx(e), st),
                    _narrow(e, conv_via("wrap", None), to),
                    _conv(
                        e,
                        _conv_name(e, to, "extend", st, acc(e, xx(e), st, "wint", "signed")),
                        v,
                        to,
                    ),
                ),
            ),
        ),
    )
    conversion(
        "trunc",
        when(
            kinds("wfloat", "wint"),
            _narrow(e, conv_via("trunc", acc(e, xx(e), to, "wint", "signed")), to),
        ),
    )
    conversion(
        "to_float",
        when(
            kinds("wint", "wfloat"),
            _conv(
                e,
                _conv_name(e, to, "convert", st, acc(e, xx(e), st, "wint", "signed")),
                v,
                to,
            ),
        ),
        e.if_only(
            kinds("wfloat", "wfloat"),
            e.seq(
                e.let("sb", cv_bits(e, st, "wfloat")),
                e.let("tb", acc(e, xx(e), to, "wfloat", "bits")),
                when(e.eq(e.v("sb"), e.v("tb")), retag_cv(e, v, to, _xmod(e))),
                when(
                    e.mb.operator_gt(e.v("sb"), e.v("tb")),
                    _conv(e, _conv_name(e, to, "demote", st, None), v, to),
                ),
                ret_m(e, _conv(e, _conv_name(e, to, "promote", st, None), v, to)),
            ),
        ),
    )
    tm.method_fields(e, x, "wt_int", [("wrap", "wconv_wrap"), ("to_float", "wconv_to_float")])


FMATH_UNARY = ["sqrt", "abs", "floor", "ceil", "nearest"]
FMATH_BINARY = ["min", "max", "copysign"]


def _fmath_methods(e, x):
    """Float math as methods on float values, each one wasm instruction of the value's type: `sqrt()`, `abs()`,
    `floor()`, `ceil()` and `nearest()` (round to nearest, ties to even) take `()` (`wfunary`); `min(o)`, `max(o)` and
    `copysign(o)` take a value of the receiver's type (`wfbinary`)."""
    v = e.v("v")
    st = e.v("st")
    unary = [
        e.if_only(
            e.not_(is_equal(e, xx(e), tm.unit_t(e), cve_type(e, a(e, "argument")))),
            ret_m(
                e,
                err_cve(e, loc(e), e.cat(e.s("wasm: "), in_(e, "op"), e.s(" takes ()"))),
            ),
        ),
        ret_m(
            e,
            as_er(
                e,
                hf_rec(
                    e,
                    "h_unop",
                    e.p("xx", xx(e)),
                    e.p("loc", loc(e)),
                    e.p("mod", _xmod(e)),
                    e.p("ty", st),
                    e.p("op", in_(e, "op")),
                    e.p("a", v),
                ),
                cve_t(e),
            ),
        ),
    ]
    binary = [
        e.ret(
            as_er(
                e,
                hf_rec(
                    e,
                    "h_binop",
                    e.p("xx", xx(e)),
                    e.p("loc", loc(e)),
                    e.p("mod", _xmod(e)),
                    e.p("ty", st),
                    e.p("op", in_(e, "op")),
                    e.p("a", v),
                    e.p("b", a(e, "argument")),
                    e.p("res", st),
                ),
                cve_t(e),
            )
        ),
    ]
    for obj, desc, tail in [
        ("wfunary", "wasm float math (unary)", unary),
        ("wfbinary", "wasm float math (binary)", binary),
    ]:
        # `op` is the instruction's name, the method's name too.
        tm.method_type(
            e,
            x,
            obj,
            desc,
            fields=[e.p("op", str_(e))],
            desc_expr=e.cat(e.s(desc + " "), in_(e, "op")),
        )
        x.append(
            e.impl_interface(
                e.v(obj),
                asp_iface(e, "function"),
                e.p(
                    "call",
                    body(
                        e,
                        e.let(
                            "v",
                            unwrap_cve_m(
                                e,
                                as_er(
                                    e,
                                    tm.ssa(
                                        e,
                                        xx(e),
                                        loc(e),
                                        _xmod(e),
                                        cv_of(
                                            e,
                                            cve_code(e, a(e, "function")),
                                            cve_value(e, recv_of(e)),
                                        ),
                                    ),
                                    cve_t(e),
                                ),
                            ),
                        ),
                        e.let("st", cve_type(e, v)),
                        *tail,
                    ),
                ),
                e.p("exception_type", e.option_type_lowered_none()),
            )
        )
    tm.method_fields(
        e,
        x,
        "wt_float",
        [
            ("trunc", "wconv_trunc"),
            ("to_float", "wconv_to_float"),
            *[(m, "wfunary", [e.p("op", e.s(m))]) for m in FMATH_UNARY],
            *[(m, "wfbinary", [e.p("op", e.s(m))]) for m in FMATH_BINARY],
        ],
    )


def _int_hash_body(e):
    """values.hash for ints: widened (or kept, at 64 bits) to i64 and SipHashed."""
    return e.seq(
        e.let("sh_i64", e.mb.as_(_int_ty(e, "i64"), e.mb.eval_type())),
        e.let("sh_i32", e.mb.as_(_int_ty(e, "i32"), e.mb.eval_type())),
        e.let("pi64", mk(e, "wt_ptr", e.p("pointee", e.v("sh_i64")))),
        e.if_else(
            e.eq(in_(e, "bits"), num(e, 64)),
            e.ret(
                tm.sip_hash_dep(
                    e,
                    None,
                    lambda x: x,
                    e.p("size", e.n(16)),
                    _siphash_t(e),
                    _xmod_must(e),
                    [
                        e.let(
                            "keyv",
                            must_ok(
                                e,
                                as_er(
                                    e,
                                    _operand(
                                        e,
                                        a(e, "xx"),
                                        a(e, "loc"),
                                        _xmod_must(e),
                                        mk(
                                            e,
                                            "wt_ptr",
                                            e.p("pointee", mk_arg(e, "wt_void", e.tup())),
                                        ),
                                        e.v("keyp"),
                                    ),
                                    cve_t(e),
                                ),
                            ),
                        )
                    ],
                    e.v("keyv"),
                )
            ),
            e.ret(
                tm.sip_hash_dep(
                    e,
                    None,
                    lambda x: e.call(e.fld(x, "wrap"), e.lower(e.v("sh_i64"))),
                    e.p("size", e.n(16)),
                    _siphash_t(e),
                    _xmod_must(e),
                    [
                        e.let(
                            "keyv",
                            must_ok(
                                e,
                                as_er(
                                    e,
                                    _operand(
                                        e,
                                        a(e, "xx"),
                                        a(e, "loc"),
                                        _xmod_must(e),
                                        mk(
                                            e,
                                            "wt_ptr",
                                            e.p("pointee", mk_arg(e, "wt_void", e.tup())),
                                        ),
                                        e.v("keyp"),
                                    ),
                                    cve_t(e),
                                ),
                            ),
                        )
                    ],
                    e.v("keyv"),
                )
            ),
        ),
    )


def _ptr_hash_body(e):
    """values.hash for pointers: the address (an i32, retagged on the host: the named conversion `ptr_to_int` is
    bound after the pointer type) widened to i64, SipHashed."""
    return body(
        e,
        e.let("sh_i64", e.mb.as_(_int_ty(e, "i64"), e.mb.eval_type())),
        e.let("sh_i32", e.mb.as_(_int_ty(e, "i32"), e.mb.eval_type())),
        e.let("pi64", mk(e, "wt_ptr", e.p("pointee", e.v("sh_i64")))),
        e.let(
            "pcv",
            unwrap_cve_m(
                e,
                tm.loaded_as(
                    e,
                    cve_type(e, a(e, "cv")),
                    a(e, "cv"),
                    lambda pv: tm.retag_cv(e, pv, e.v("sh_i32"), _xmod(e)),
                ),
            ),
        ),
        e.ret(
            tm.sip_hash_dep(
                e,
                None,
                lambda x: e.call(e.fld(x, "wrap"), e.lower(e.v("sh_i64"))),
                e.p("size", e.n(16)),
                _siphash_t(e),
                _xmod_must(e),
                [
                    e.let(
                        "keyv",
                        must_ok(
                            e,
                            as_er(
                                e,
                                _operand(
                                    e,
                                    a(e, "xx"),
                                    a(e, "loc"),
                                    _xmod_must(e),
                                    mk(
                                        e,
                                        "wt_ptr",
                                        e.p("pointee", mk_arg(e, "wt_void", e.tup())),
                                    ),
                                    e.v("keyp"),
                                ),
                                cve_t(e),
                            ),
                        ),
                    )
                ],
                e.v("keyv"),
                cv=e.v("pcv"),
            )
        ),
    )


# SipHash-1-3 (the hash aspect of ints and pointers): one 64-bit word under a 128-bit key. The key lives in the
# module's zeroed `siphash_key` block (an `alloc_dep`), so an app may seed it at startup; the function itself is the
# `siphash13_u64` dependency, one per module: its cell is made by `c_sip_dep` when this module compiles and handed to
# every builder (`new(cell)`, `child`, the dependency factories); tm.sip_hash_dep reads it from the builder.


def _wval_of(e, cve_tp):
    return reinterpret(e, cve_value(e, cve_tp), "wval")


def _wval_new(e, ty_, source_tag, ref):
    return mk(
        e,
        "wval",
        e.p("ty", ty_),
        e.p("source", e.call(e.lower_v("ws_" + source_tag), ref)),
    )


def _wval_local(e, ty_, name):
    return _wval_new(e, ty_, "local", name)


def _wval_konst(e, ty_, text):
    return _wval_new(e, ty_, "konst", text)


def _wval_slot(e, ty_, name):
    return _wval_new(e, ty_, "slot", name)


def _wval_multi(e, ty_, parts):
    """A tuple value: its components, in order, as one value (wasm multi-value)."""
    return _wval_new(e, ty_, "multi", parts)


def _wval_comps(e, ty_, parts):
    """A composite literal: its components as code values, materialized when the value is used whole."""
    return _wval_new(e, ty_, "comps", parts)


def _wv_flat(e, wval_tp):
    return e.call_m(wval_tp, "flat", e.tup())


def _fresh_val(e, mod, ty_):
    return hf_rec(e, "h_fresh_val", e.p("mod", mod), e.p("ty", ty_))


def _slot_val(e, mod, ty_):
    return hf_rec(e, "h_slot_val", e.p("mod", mod), e.p("ty", ty_))


def _store_to(e, loc_, out, val, target):
    return hf_rec(
        e,
        "h_store_to",
        e.p("loc", loc_),
        e.p("out", out),
        e.p("val", val),
        e.p("target", target),
    )


def _setl_val(e, loc_, out, target):
    return hf_rec(e, "h_setl_val", e.p("loc", loc_), e.p("out", out), e.p("target", target))


def _names_of(e, val):
    return hf(e, "h_names", val)


def _reversed_names(e, names, var, *body_):
    """Runs `body_` with `var` bound to each of `names` (list<str>), last first."""
    return e.seq(
        e.let("rm", e.map_new(str_(e), str_(e))),
        count_let(e, "rn"),
        e.foreach(
            names,
            "rx",
            e.seq(
                e.call_m(e.v("rm"), "put", e.tup(to_str(e, e.fld(e.v("rn"), "v")), e.v("rx"))),
                e.incr(e.fld(e.v("rn"), "v")),
            ),
        ),
        e.let("ri", e.rec(e.p("v", e.int_of(0)))),
        e.foreach(
            names,
            "_",
            e.seq(
                e.let(
                    var,
                    e.call_m(
                        e.v("rm"),
                        "get",
                        to_str(
                            e,
                            e.mb.operator_sub(
                                e.mb.operator_sub(e.fld(e.v("rn"), "v"), e.int_of(1)),
                                e.fld(e.v("ri"), "v"),
                            ),
                        ),
                    ),
                ),
                *body_,
                e.incr(e.fld(e.v("ri"), "v")),
            ),
        ),
    )


def _mem_op(e, method_, what):
    """In a `wmod` method: the memory instruction (`wtype`'s `method_`: `load` or `store`) the type `arg` answers
    with; a type with no wasm type (a tuple, void, a function type answer with a panic of their own) is `what`.
    """
    return e.seq(
        e.let("lk", lookup(e, in_(e, "xx", "value"), e.v("arg"), lt(e, "wtype"))),
        e.if_only(
            e.not_(e.fld(e.v("lk"), "is_some")),
            e.mb.panic(e.cat(e.s("wasm: no memory " + what + " for "), ty_desc(e, e.v("arg")))),
        ),
        e.ret(
            bim(
                e,
                lt(e, "wtype"),
                method_,
                e.fld(e.v("lk"), "value"),
                mk(e, "wirctx", e.p("xx", in_(e, "xx", "value"))),
            )
        ),
    )


def _ptr_arith_body(e, op_):
    """`ptr + n` / `ptr - n` (`op_`: `add`/`sub`): the address `n` elements on, `n` (an integer, converted to i32 as
    an operand) scaled by the pointee's width; the result is the pointer's own type. The address arithmetic is i32
    arithmetic over the pointer viewed as its address (the view, not a conversion: the pointer type is the i32).
    """

    def binop(op_text, a_, b_):
        return unwrap_cve_m(
            e,
            as_er(
                e,
                hf_rec(
                    e,
                    "h_binop",
                    e.p("xx", xx(e)),
                    e.p("loc", loc(e)),
                    e.p("mod", _xmod(e)),
                    e.p("ty", e.v("i32")),
                    e.p("op", e.s(op_text)),
                    e.p("a", a_),
                    e.p("b", b_),
                    e.p("res", e.v("i32")),
                ),
                cve_t(e),
            ),
        )

    return body(
        e,
        e.let("i32", _int_ty(e, "i32")),
        e.let("w", e.call_m(_xmod(e), "width", in_(e, "pointee"))),
        e.let(
            "off",
            e.if_else(
                e.eq(e.v("w"), e.int_of(1)),
                a(e, "reference"),
                binop(
                    "mul",
                    a(e, "reference"),
                    _literal(e, e.v("i32"), to_str(e, e.v("w"))),
                ),
            ),
        ),
        e.let("sum", binop(op_, retag_values(e, a(e, "base"), e.v("i32")), e.v("off"))),
        e.ret(ok_cve(e, retag_values(e, e.v("sum"), outer(e)))),
    )


def _wtype_mem(e, load, store):
    """The `load`/`store` impls of a `wtype` impl: the instruction names (exprs)."""
    return [e.p("load", load), e.p("store", store)]


def _int_mem(e, mem):
    """A `wt_int`'s memory instruction (`mem`: `load` or `store`): by its width, a narrow load by its sign."""
    sx = e.if_else(in_(e, "signed"), e.dstr("_s"), e.dstr("_u")) if mem == "load" else e.s("")
    return e.seq(
        e.if_only(e.eq(in_(e, "bits"), num(e, 64)), e.ret(e.dstr("i64." + mem))),
        e.if_only(e.eq(in_(e, "bits"), num(e, 32)), e.ret(e.dstr("i32." + mem))),
        e.if_only(
            e.eq(in_(e, "bits"), num(e, 16)),
            e.ret(e.cat(e.s("i32." + mem + "16"), sx)),
        ),
        e.ret(e.cat(e.s("i32." + mem + "8"), sx)),
    )


def _wtype_mem_none(e, desc):
    """The `load`/`store` impls of a wasm type with no memory representation."""
    return _wtype_mem(
        e,
        e.mb.panic(e.s("wasm: no memory load for " + desc)),
        e.mb.panic(e.s("wasm: no memory store for " + desc)),
    )


def _layout_of(e, iface, method_, typ):
    """In a `wmod` method: the size or alignment (values.atz's `size_i`/`align_i`, `method_`) the type `typ` answers
    with, in the method's context."""
    iface_t = e.lower(e.fld(e.v("values"), iface))
    return bim(
        e,
        iface_t,
        method_,
        lookup_v(e, in_(e, "xx", "value"), typ, iface_t),
        in_(e, "xx", "value"),
    )


def _mem_val(e, mod, ty_, addr, offset):
    """The memory place of `ty_` at the local `addr` plus `offset`: a tuple's is its components' places."""
    return hf_rec(
        e,
        "h_mem_val",
        e.p("mod", mod),
        e.p("ty", ty_),
        e.p("addr", addr),
        e.p("offset", offset),
    )


def _wv_mem(e, wval_tp):
    return e.call_m(wval_tp, "mem", e.tup())


def _wv_is_mem(e, wval_tp):
    return e.eq(e.call_m(wval_tp, "is_mem", e.tup()), num(e, 1))


def _wv_is_addr(e, wval_tp):
    return e.eq(e.call_m(wval_tp, "is_addr", e.tup()), num(e, 1))


def _wv_ty(e, wval_tp):
    return e.call_m(wval_tp, "ty", e.tup())


def _operand(e, xx_, loc_, mod, ty_, cv):
    return hf_rec(
        e,
        "h_operand",
        e.p("xx", xx_),
        e.p("loc", loc_),
        e.p("mod", mod),
        e.p("ty", ty_),
        e.p("cv", cv),
    )


def _insts_new(e):
    return e.list_new(lt(e, "winst"))


def _loc_opt_t(e):
    return e.call(e.mb.types_option(), loc_t(e))


def _opt_str_t(e):
    return e.call(e.mb.types_option(), str_(e))


def _opt_int_t(e):
    return e.call(e.mb.types_option(), int_t(e))


def _inst(e, loc_, variant, *fields):
    """An instruction at `loc_`, the expression it computes: its `;;@` annotation names that location's frame."""
    return _inst_at(e, e.opt_some(loc_t(e), loc_), variant, e.rec(*fields))


def _inst0(e, loc_, variant):
    return _inst_at(e, e.opt_some(loc_t(e), loc_), variant, e.tup())


def _inst_bare(e, variant, *fields):
    """A structural instruction (label, branch, block delimiter, dependency) with no location of its own."""
    return _inst_at(e, e.opt_none(loc_t(e)), variant, e.rec(*fields))


def _inst0_bare(e, variant):
    return _inst_at(e, e.opt_none(loc_t(e)), variant, e.tup())


def _inst_at(e, loc_opt, variant, arg):
    return mk(
        e,
        "winst",
        e.p("k", e.call(e.lower_v("wi_" + variant), arg)),
        e.p("loc", loc_opt),
    )


def _code_of(e, insts):
    return hf(e, "h_code", insts)


def _is_wasm(e, xx_, cv):
    return hf_rec(e, "h_is_wasm", e.p("xx", xx_), e.p("cv", cv))


def _mod(e):
    return in_(e, "mod")


def _xmod(e, ret_inner=None):
    return tm.xmod_of(e, "wtarget", ret_inner)


def _xmod_must(e):
    """The current wasm module from `arg.xx`, in a host function that throws its errors."""
    return e.call_m(
        must_ok(
            e,
            e.call(
                e.mb.reinterpret(),
                e.tup(loc(e), e.fld(xx(e), "target"), lt(e, "wtarget")),
            ),
        ),
        "mod",
        e.tup(),
    )


def _xmod_known(e):
    """The current wasm module from `arg.xx` in a host function with no error channel (the target is this one)."""
    return e.call_m(
        e.call(e.mb.must_reinterpret(), e.tup(e.fld(xx(e), "target"), lt(e, "wtarget"))),
        "mod",
        e.tup(),
    )


def _fresh(e, mod, ty_):
    return e.call_m(mod, "fresh", ty_)


def _store_inst(e, loc_, val, name):
    return _inst(e, loc_, "store", e.p("val", val), e.p("name", name))


def _load_inst(e, loc_, res, ty_, name):
    return _inst(e, loc_, "load", e.p("res", res), e.p("ty", ty_), e.p("name", name))


def _br_inst(e, name):
    return _inst_bare(e, "br", e.p("name", name))


def _ir_of(e, ty_):
    return e.call_m(outer(e), "ir", ty_)


def _p(e, key):
    return e.fld(e.v("p"), key)


def _ir_arg_xx(e):
    return e.call_m(e.v("arg"), "xx", e.tup())


def _ir_fn(e, xx_, ty_):
    return hf_rec(e, "h_ir", e.p("xx", xx_), e.p("ty", ty_))


def _signed_op(e, signed, unsigned):
    return e.if_else(in_(e, "signed"), e.dstr(signed), e.dstr(unsigned))


def _conv(e, op_, from_, to):
    return ok_cve(
        e,
        hf_rec(
            e,
            "h_conv",
            e.p("loc", loc(e)),
            e.p("mod", _xmod(e)),
            e.p("op", op_),
            e.p("a", from_),
            e.p("to", to),
        ),
    )


def _narrow(e, cv, ty_):
    return ok_cve(
        e,
        hf_rec(
            e,
            "h_narrow",
            e.p("xx", xx(e)),
            e.p("loc", loc(e)),
            e.p("mod", _xmod(e)),
            e.p("cv", cv),
            e.p("to", ty_),
        ),
    )


def _literal(e, ty_, text):
    return hf_rec(e, "h_literal", e.p("loc", loc(e)), e.p("ty", ty_), e.p("text", text))


def _conv_name(e, to, op_, from_, signed):
    """`signed`: expr or None."""
    parts = []
    parts.append(e.call_m(_xmod(e), "ir", to))
    parts.append(e.s("." + op_ + "_"))
    parts.append(e.call_m(_xmod(e), "ir", from_))
    if signed is not None:
        parts.append(e.if_else(signed, e.dstr("_s"), e.dstr("_u")))
    return e.cat(*parts)


def _wide(e, xx_, typ):
    return e.eq(acc(e, xx_, typ, "wint", "bits"), num(e, 64))


def _if_branch_stmts(e, cv_var, fail):
    """One arm's body `cv_var` emitted into `bo`; its errors leave the arm by `fail`."""
    valued = and_b(e, cve_has(e, e.v(cv_var)), _is_wasm(e, xx(e), e.v(cv_var)))
    return e.seq(
        e.if_only(
            and_b(
                e,
                cve_has(e, e.v(cv_var)),
                and_b(
                    e,
                    e.not_(_is_wasm(e, xx(e), e.v(cv_var))),
                    e.not_(hf_rec(e, "h_is_unit", e.p("xx", xx(e)), e.p("cv", e.v(cv_var)))),
                ),
            ),
            fail("if branches must yield wasm values"),
        ),
        tm.arms_branch(
            e,
            cv_var,
            valued,
            [
                e.let(
                    "bv",
                    unwrap_or(
                        e,
                        as_er(
                            e,
                            tm.ssa(e, xx(e), loc(e), e.v("mod"), e.v(cv_var)),
                            cve_t(e),
                        ),
                        fail,
                    ),
                ),
                tm.arms_first_valued(e, cve_type(e, e.v("bv"))),
                append_code(e, e.v("bo"), cve_code(e, e.v("bv"))),
                push(
                    e,
                    e.v("bo"),
                    _inst(e, loc(e), "push", e.p("val", _wval_of(e, e.v("bv")))),
                ),
            ],
            [append_code(e, e.v("bo"), cve_code(e, e.v(cv_var)))],
            [],
        ),
    )


def _arms_body(e, pre, branches, skip_last, prelude, else_is_some, else_prelude):
    """The target's `if` and `match`: one wasm `if … else … end` per branch, nested in the preceding branch's
    `else`; a value, when the arms yield one, is left in a fresh local. `pre` runs once `out` exists; `prelude(br)`
    binds `c0` (the condition code value) and `b` (the body code value) of branch `br`; `else_prelude` binds `b` for
    the else arm, present when `else_is_some`; when `skip_last`, the last branch is not emitted (the else arm stands
    for it)."""

    def not_skipped(counter):
        return e.not_(and_b(e, skip_last, e.eq(e.fld(e.v(counter), "v"), e.fld(e.v("nc"), "v"))))

    return body(
        e,
        e.let("mod", _mod(e)),
        e.let("out", _insts_new(e)),
        e.let("i1", _int_ty(e, "i1")),
        tm.arms_state(e),
        *pre,
        count_let(e, "nc"),
        count_loop(e, "nc", branches),
        e.let("bi", e.rec(e.p("v", e.int_of(0)))),
        # every arm's condition and body is converted before any failure leaves: the errors of all of them are the
        # hook's
        gather_let(e, "__arc"),
        e.foreach(
            branches,
            "br",
            e.seq(
                e.incr(e.fld(e.v("bi"), "v")),
                e.if_only(
                    not_skipped("bi"),
                    e.mb.labeled(
                        "__arl",
                        e.seq(
                            *prelude("br"),
                            e.let(
                                "c_o",
                                e.mb.labeled(
                                    "__acl",
                                    e.seq(
                                        e.let(
                                            "c",
                                            unwrap_or(
                                                e,
                                                as_er(
                                                    e,
                                                    _operand(
                                                        e,
                                                        xx(e),
                                                        loc(e),
                                                        e.v("mod"),
                                                        e.v("i1"),
                                                        e.v("c0"),
                                                    ),
                                                    cve_t(e),
                                                ),
                                                fail_collect(e, "__arc", e.mb.return_to("__acl", e.opt_none(cve_t(e)))),
                                            ),
                                        ),
                                        e.mb.return_to("__acl", e.opt_some(cve_t(e), e.v("c"))),
                                    ),
                                ),
                            ),
                            e.let("bo", _insts_new(e)),
                            _if_branch_stmts(e, "b", fail_collect(e, "__arc", e.mb.return_label("__arl"))),
                            e.if_only(e.not_(e.fld(e.v("c_o"), "is_some")), e.mb.return_label("__arl")),
                            e.let("c", e.fld(e.v("c_o"), "value")),
                            append_code(e, e.v("out"), cve_code(e, e.v("c"))),
                            push(
                                e,
                                e.v("out"),
                                _inst(
                                    e,
                                    loc(e),
                                    "if",
                                    e.p("cond", _wval_of(e, e.v("c"))),
                                    e.p("ty", e.fld(e.v("st"), "ty")),
                                ),
                            ),
                            e.foreach(e.v("bo"), "i", push(e, e.v("out"), e.v("i"))),
                            e.if_only(
                                or_b(
                                    e,
                                    e.mb.operator_lt(e.fld(e.v("bi"), "v"), e.fld(e.v("nc"), "v")),
                                    else_is_some,
                                ),
                                push(e, e.v("out"), _inst0_bare(e, "else")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        e.if_only(
            else_is_some,
            e.mb.labeled(
                "__are",
                e.seq(
                    e.let("bo", _insts_new(e)),
                    *else_prelude(),
                    _if_branch_stmts(e, "b", fail_collect(e, "__arc", e.mb.return_label("__are"))),
                    e.foreach(e.v("bo"), "i", push(e, e.v("out"), e.v("i"))),
                ),
            ),
        ),
        fail_gathered(e, "__arc", fail_ret(e)),
        e.if_only(e.not_(else_is_some), tm.arms_no_else(e)),
        e.let("ei", e.rec(e.p("v", e.int_of(0)))),
        e.foreach(
            branches,
            "_",
            e.seq(
                e.incr(e.fld(e.v("ei"), "v")),
                e.if_only(not_skipped("ei"), push(e, e.v("out"), _inst0_bare(e, "end"))),
            ),
        ),
        # every arm ended: control never reaches past the `end`s, which wasm's validator doesn't see (an `if` falls
        # through by its type), so `unreachable` makes the stack after them polymorphic, as any value position needs
        e.if_only(e.fld(e.v("st"), "ended"), push(e, e.v("out"), _inst0(e, loc(e), "trap"))),
        *tm.arms_finish(e, _code_of(e, e.v("out")), "if"),
        e.let("rv", _fresh_val(e, e.v("mod"), e.fld(e.v("st"), "ty", "value"))),
        _setl_val(e, loc(e), e.v("out"), e.v("rv")),
        e.ret(ok_cve(e, cv_of(e, _code_of(e, e.v("out")), e.v("rv")))),
    )


def _parts_t(e):
    """The parts of a composite literal by key: each a code value, or the errors of the expression that made it."""
    return e.map_type(e.mb.types_constkey(), er_cve_t(e))


def _held_t(e):
    """The constants a composite type holds, by key."""
    return e.map_type(e.mb.types_constkey(), e.mb.eval_value())


def _held_new(e):
    return e.map_new(e.mb.types_constkey(), e.mb.eval_value())


def _composite_type(e, elems, keys, held, named=None, impl=None):
    return tm.composite_type(e, "wt_tuple", "wtname", elems, keys, held, named, impl)


def _ptr_at_method(e, x, obj, iface, label):
    tm.ptr_at_method(e, x, obj, iface, label)


def _named_name(e):
    """Inside a `wt_tuple` method: the declared record's name (the type is named: see `impl`)."""
    return e.call_m(e.fld(in_(e, "named"), "value"), "name", e.tup())


def _unimplemented_panic(e):
    return e.mb.panic(
        e.cat(
            e.s("wasm: record "),
            _named_name(e),
            e.s(" is declared but its fields are not implemented (record_impl)"),
        )
    )


def _part_types(e):
    """Inside a `wt_tuple` method: the type of every part by key."""
    return hf_rec(
        e,
        "h_part_types",
        e.p("keys", in_(e, "keys")),
        e.p("elems", in_(e, "elems")),
        e.p("held", in_(e, "held")),
    )


def _take_parts(e):
    """Inside a `wt_tuple` record method: the parts of `arg.value` by key."""
    return hf_rec(
        e,
        "h_take_parts",
        e.p("loc", loc(e)),
        e.p("keys", in_(e, "keys")),
        e.p("held", in_(e, "held")),
        e.p("value", reinterpret(e, a(e, "value"), "wval")),
    )


def _same_shape(e, xx_, a_, b_):
    return hf_rec(e, "h_same_shape", e.p("xx", xx_), e.p("a", a_), e.p("b", b_))


def _component_cvs(e, loc_, wval_tp):
    """The components of the composite value `wval_tp` as code values: a literal's own (each with its code), a
    materialized value's projected (code-less); a composite value has no other source."""
    return e.match_of(
        e.call_m(wval_tp, "source", e.tup()),
        "s",
        e.mb.panic(e.s("wasm: a composite value that is neither a literal nor a multi-value")),
        e.p("comps", e.v("s")),
        e.p(
            "multi",
            e.seq(
                e.let("qcs", e.list_new(cve_t(e))),
                e.foreach(
                    e.v("s"),
                    "q",
                    push(e, e.v("qcs"), cv_of(e, code_none(e, loc_), e.v("q"))),
                ),
                e.ret(e.v("qcs")),
            ),
        ),
    )


def _multi_parts(e, wval_tp):
    """The components of the composite value `wval_tp` (a `multi` source)."""
    return e.match_of(
        e.call_m(wval_tp, "source", e.tup()),
        "s",
        e.list_new(lt(e, "wval")),
        e.p("multi", e.v("s")),
    )


def _tuple_type(e, x):
    """`wt_tuple{elems, keys, held, rec}`: the target's composite, wasm multi-value. `keys` names every part in
    order (constkeys; a tuple's are 0..n-1); a part is a component (its type in `elems`, in the same
    order) or a constant held in the type (`held`, by key). A value is its components in order (`ws_multi`), so it
    is pushed as several operands, bound to one local per component, passed as several parameters and returned as
    several results. `.name`/`.0` are the parts; dropping drops the components. A record of castable
    parts (a host one, the dynamic target's, or another composite) casts to it part by part; its own record
    aspect hands the parts back, so const functions walk a runtime composite like a constant one.
    """
    no = no_cast_to(e)

    def kind_branch(name, when):
        return (
            e.eq(a(e, "key"), asp_id(e, name)),
            e.if_else(
                when,
                e.opt_some(e.mb.types_aspect(), outer(e)),
                e.opt_none(e.mb.types_aspect()),
            ),
        )

    self_type(
        e,
        x,
        "wt_tuple",
        body(
            e,
            e.if_only(e.fld(in_(e, "named"), "is_some"), ret_m(e, _named_name(e))),
            e.let("ds", e.list_new(str_(e))),
            e.foreach(
                _part_types(e),
                "en",
                push(
                    e,
                    e.v("ds"),
                    e.cat(
                        key_str(e, e.fld(e.v("en"), "key")),
                        e.s(": "),
                        ty_desc(e, e.fld(e.v("en"), "value")),
                    ),
                ),
            ),
            e.ret(e.cat(e.s("{"), e.join(e.v("ds"), ", "), e.s("}"))),
        ),
        # A composite drops (its components) only when a component does; it is a record or a tuple by its keys.
        e.mb.if_of(
            [
                (
                    e.eq(a(e, "key"), drop_id(e)),
                    e.if_else(
                        any_elem_drops(e),
                        e.opt_some(e.mb.types_aspect(), outer(e)),
                        e.opt_none(e.mb.types_aspect()),
                    ),
                ),
                (
                    e.eq(a(e, "key"), elem_id(e)),
                    e.if_else(
                        any_elem_drops(e),
                        e.opt_some(e.mb.types_aspect(), outer(e)),
                        e.opt_none(e.mb.types_aspect()),
                    ),
                ),
                kind_branch("record", e.not_(dfalse(e))),
            ],
            e.aspect_dispatch(
                lv(e, "wtype_id"),
                asp_id(e, "initial_bind"),
                asp_id(e, "bind"),
                asp_id(e, "set"),
                asp_id(e, "field"),
                lv(e, "wtuple_id"),
                lv(e, "zero_id"),
                lv(e, "size_id"),
                lv(e, "align_id"),
                lv(e, "view_id"),
                lv(e, "parts_id"),
            ),
        ),
        body(
            e,
            e.if_only(
                and_b(
                    e,
                    has(e, xx(e), src_type(e), "wtuple"),
                    _same_shape(e, xx(e), outer(e), src_type(e)),
                ),
                ret_m(e, e.not_(dfalse(e))),
            ),
            e.let("sk", hf_rec(e, "h_src_types", e.p("xx", xx(e)), e.p("ty", src_type(e)))),
            e.if_only(e.not_(e.fld(e.v("sk"), "is_some")), ret_m(e, dfalse(e))),
            e.ret(
                hf_rec(
                    e,
                    "h_can_cast_parts",
                    e.p("xx", xx(e)),
                    e.p("loc", loc(e)),
                    e.p("ty", outer(e)),
                    e.p("src", e.fld(e.v("sk"), "value")),
                )
            ),
        ),
        body(
            e,
            e.let("st", cve_type(e, a(e, "cv"))),
            # A literal always converts part by part (a part's conversion is what consumes it: a borrow's
            # reservation ends there); a materialized value of this type, or of the same shape, is itself.
            e.if_only(
                has(e, xx(e), e.v("st"), "wtuple"),
                e.seq(
                    e.let(
                        "lit",
                        e.match_of(
                            e.call_m(_wval_of(e, a(e, "cv")), "source", e.tup()),
                            "s",
                            e.mb.as_(e.b(False), bool_t(e)),
                            e.p("comps", e.mb.as_(e.b(True), bool_t(e))),
                        ),
                    ),
                    e.if_only(
                        and_b(
                            e,
                            e.not_(e.v("lit")),
                            is_equal(e, xx(e), outer(e), e.v("st")),
                        ),
                        ret_m(e, ok_cve(e, a(e, "cv"))),
                    ),
                    e.if_only(
                        and_b(
                            e,
                            e.not_(e.v("lit")),
                            _same_shape(e, xx(e), outer(e), e.v("st")),
                        ),
                        ret_m(e, retag_cv(e, a(e, "cv"), outer(e), _xmod(e))),
                    ),
                ),
            ),
            e.ret(
                as_er(
                    e,
                    hf_rec(
                        e,
                        "h_cast_parts",
                        e.p("xx", xx(e)),
                        e.p("loc", loc(e)),
                        e.p("mod", _xmod(e)),
                        e.p("ty", outer(e)),
                        e.p("cv", a(e, "cv")),
                        e.p(
                            "parts",
                            hf_rec(
                                e,
                                "h_src_parts",
                                e.p("xx", xx(e)),
                                e.p("loc", loc(e)),
                                e.p("cv", a(e, "cv")),
                            ),
                        ),
                    ),
                    cve_t(e),
                )
            ),
        ),
        no,
        cast_to_panic(e),
        body(e, e.ret(_same_shape(e, xx(e), outer(e), a(e, "other")))),
    )
    x.append(
        e.impl_interface(
            e.v("wt_tuple"),
            t(e, "wtype"),
            e.p(
                "ir",
                e.seq(
                    e.let("irs", e.list_new(str_(e))),
                    e.foreach(
                        in_(e, "elems"),
                        "et",
                        push(e, e.v("irs"), _ir_fn(e, _ir_arg_xx(e), e.v("et"))),
                    ),
                    e.ret(e.join(e.v("irs"), " ")),
                ),
            ),
            e.p("ssa", outer(e)),
            *_wtype_mem_none(e, "a tuple"),
        )
    )
    x.append(
        e.impl_interface(
            e.v("wt_tuple"),
            t(e, "wtuple"),
            e.p(
                "elems",
                e.seq(
                    e.if_only(e.not_(in_(e, "impl")), _unimplemented_panic(e)),
                    e.ret(in_(e, "elems")),
                ),
            ),
            e.p(
                "keys",
                e.seq(
                    e.if_only(e.not_(in_(e, "impl")), _unimplemented_panic(e)),
                    e.ret(in_(e, "keys")),
                ),
            ),
            e.p(
                "held",
                e.seq(
                    e.if_only(e.not_(in_(e, "impl")), _unimplemented_panic(e)),
                    e.ret(in_(e, "held")),
                ),
            ),
            e.p("named", in_(e, "named")),
        )
    )
    # `record_impl` gives a declared record its fields, once.
    _vmethod(
        e,
        x,
        "wt_tuple",
        "set_fields",
        e.rec(
            e.p("elems", e.list_type(ty(e))),
            e.p("keys", e.list_type(e.mb.types_constkey())),
            e.p("held", _held_t(e)),
        ),
        e.seq(
            e.if_only(
                in_(e, "impl"),
                e.mb.panic(
                    e.cat(
                        e.s("wasm: record "),
                        _named_name(e),
                        e.s(" is implemented twice"),
                    )
                ),
            ),
            e.mb.set(in_(e, "elems"), a(e, "elems")),
            e.mb.set(in_(e, "keys"), a(e, "keys")),
            e.mb.set(in_(e, "held"), a(e, "held")),
            e.mb.set(in_(e, "impl"), e.mb.as_(e.b(True), bool_t(e))),
        ),
    )
    aggregate_layout_impls(e, x, "wt_tuple", in_(e, "elems"))
    # The zero tuple: its components' zeros (every component type must have one).
    zero_fail = fail_collect(e, "__zc", e.mb.return_label("__zl"))
    x.append(
        e.impl_interface(
            e.v("wt_tuple"),
            e.fld(e.v("values"), "zero_i"),
            e.p(
                "zero",
                body(
                    e,
                    e.let("parts", e.list_new(lt(e, "wval"))),
                    # every component's zero is made before any failure leaves: the errors of all of them are the
                    # tuple's
                    gather_let(e, "__zc"),
                    e.foreach(
                        in_(e, "elems"),
                        "et",
                        e.mb.labeled(
                            "__zl",
                            e.seq(
                                e.let(
                                    "zk",
                                    lookup(
                                        e,
                                        a(e, "xx"),
                                        e.v("et"),
                                        e.lower(e.fld(e.v("values"), "zero_i")),
                                    ),
                                ),
                                e.if_only(
                                    e.not_(e.fld(e.v("zk"), "is_some")),
                                    zero_fail(
                                        e.cat(
                                            e.s("tuple component "),
                                            bim0(e, ty(e), "desc", e.v("et")),
                                            e.s(" has no zero"),
                                        ),
                                    ),
                                ),
                                push(
                                    e,
                                    e.v("parts"),
                                    _wval_of(
                                        e,
                                        unwrap_or(
                                            e,
                                            bim(
                                                e,
                                                e.lower(e.fld(e.v("values"), "zero_i")),
                                                "zero",
                                                e.fld(e.v("zk"), "value"),
                                                e.rec(
                                                    e.p("xx", a(e, "xx")),
                                                    e.p("loc", a(e, "loc")),
                                                ),
                                            ),
                                            zero_fail,
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    fail_gathered(e, "__zc", fail_ret(e)),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                code_none(e, a(e, "loc")),
                                _wval_multi(e, outer(e), e.v("parts")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # A parameter: the flat slots, shaped by the parameter's type; a composite whose components drop binds part by
    # part, each component over its own run of the slots (target_mb.composite_binding).
    x.append(
        e.impl_interface(
            e.v("wt_tuple"),
            e.mb.eval_aspect_initial_bind(),
            e.p(
                "initial_bind",
                body(
                    e,
                    e.let(
                        "ps",
                        e.call(
                            e.mb.must_reinterpret(),
                            e.tup(a(e, "slot"), lt(e, "wparam")),
                        ),
                    ),
                    e.let("pty", e.call_m(e.v("ps"), "ty", e.tup())),
                    # the binding's type: the slot's (a type over this composite delegating its aspects keeps its
                    # own), or this composite's for a borrow of it (no view), which binds its slots whole: the owner
                    # keeps its parts
                    e.let("pvw", has_b(e, xx(e), e.v("pty"), e.lower(e.fld(e.v("values"), "view_i")))),
                    e.let("wty", e.if_else(e.v("pvw"), e.v("pty"), outer(e))),
                    e.if_only(
                        and_b(e, any_elem_drops(e), e.v("pvw")),
                        e.seq(
                            e.let("pslots", e.call_m(e.v("ps"), "slots", e.tup())),
                            e.let("ibs", e.list_new(e.mb.eval_binding())),
                            count_let(e, "isn"),
                            e.foreach(
                                in_(e, "elems"),
                                "iet",
                                e.seq(
                                    e.let("isub", e.list_new(str_(e))),
                                    e.foreach(
                                        hf_rec(e, "h_flat_types", e.p("xx", xx(e)), e.p("ty", e.v("iet"))),
                                        "_",
                                        e.seq(
                                            push(
                                                e, e.v("isub"), e.call_m(e.v("pslots"), "get", e.fld(e.v("isn"), "v"))
                                            ),
                                            e.incr(e.fld(e.v("isn"), "v")),
                                        ),
                                    ),
                                    push(
                                        e,
                                        e.v("ibs"),
                                        unwrap_m(
                                            e,
                                            bim(
                                                e,
                                                e.mb.eval_aspect_initial_bind(),
                                                "initial_bind",
                                                e.fld(
                                                    lookup(e, xx(e), e.v("iet"), e.mb.eval_aspect_initial_bind()),
                                                    "value",
                                                ),
                                                e.rec(
                                                    e.p("xx", xx(e)),
                                                    e.p("loc", loc(e)),
                                                    e.p(
                                                        "slot",
                                                        mk(
                                                            e,
                                                            "wparam",
                                                            e.p("ty", e.v("iet")),
                                                            e.p("slots", e.v("isub")),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                            e.mb.eval_binding(),
                                        ),
                                    ),
                                ),
                            ),
                            ret_m(
                                e,
                                e.eresult_ok(
                                    e.mb.eval_binding(),
                                    mk(e, "wcbinding", e.p("ty", outer(e)), e.p("parts", e.v("ibs"))),
                                ),
                            ),
                        ),
                    ),
                    e.ret(
                        e.eresult_ok(
                            e.mb.eval_binding(),
                            mk(
                                e,
                                "wbinding",
                                e.p("ty", e.v("wty")),
                                e.p(
                                    "slot",
                                    hf_rec(
                                        e,
                                        "h_slots_val",
                                        e.p("xx", xx(e)),
                                        e.p("ty", e.v("wty")),
                                        e.p(
                                            "slots",
                                            e.call_m(e.v("ps"), "slots", e.tup()),
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # A composite whose components drop binds part by part (target_mb.composite_binding), so an owned component tracks
    # its own moves; any other binds whole into its slots.
    br_t = e.mb.types_bind_result()
    x.append(
        e.impl_interface(
            e.v("wt_tuple"),
            e.fld(e.v("values"), "view_i"),
            e.p(
                "view",
                as_er(e, hf_rec(e, "h_view", e.p("xx", xx(e)), e.p("loc", loc(e)), e.p("cv", a(e, "cv"))), cve_t(e)),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("wt_tuple"),
            e.mb.eval_aspect_bind(),
            e.p(
                "bind",
                body(
                    e,
                    e.if_only(
                        and_b(
                            e,
                            any_elem_drops(e),
                            has_b(e, xx(e), cve_type(e, a(e, "cv")), e.lower(e.fld(e.v("values"), "view_i"))),
                        ),
                        e.seq(
                            e.let(
                                "cvm",
                                e.if_else(
                                    _wv_is_mem(e, _wval_of(e, a(e, "cv"))),
                                    hf_rec(
                                        e,
                                        "h_mat",
                                        e.p("loc", loc(e)),
                                        e.p("mod", _xmod(e, br_t)),
                                        e.p("cv", a(e, "cv")),
                                    ),
                                    a(e, "cv"),
                                ),
                            ),
                            e.let("qcs", _component_cvs(e, loc(e), _wval_of(e, e.v("cvm")))),
                            *tm.composite_part_bind(e, br_t, e.v("qcs"), in_(e, "elems")),
                            e.let("pall", e.list_new(code_t(e), cve_code(e, e.v("cvm")))),
                            e.foreach(e.v("pcodes"), "pc", push(e, e.v("pall"), e.v("pc"))),
                            ret_m(
                                e,
                                e.eresult_ok(
                                    br_t,
                                    e.call(
                                        e.mb.eval_bind_result(),
                                        e.rec(
                                            e.p(
                                                "code",
                                                unwrap_m(
                                                    e,
                                                    bim(
                                                        e,
                                                        e.mb.eval_target(),
                                                        "seq",
                                                        e.fld(xx(e), "target"),
                                                        e.rec(e.p("loc", loc(e)), e.p("entries", e.v("pall"))),
                                                    ),
                                                    br_t,
                                                ),
                                            ),
                                            e.p(
                                                "binding",
                                                mk(e, "wcbinding", e.p("ty", outer(e)), e.p("parts", e.v("pbinds"))),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.let(
                        "r",
                        unwrap_m(
                            e,
                            as_er(
                                e,
                                hf_rec(
                                    e,
                                    "h_store_new",
                                    e.p("xx", xx(e)),
                                    e.p("loc", loc(e)),
                                    e.p("mod", _xmod(e, br_t)),
                                    e.p("cv", a(e, "cv")),
                                ),
                                cve_t(e),
                            ),
                            br_t,
                        ),
                    ),
                    e.ret(
                        e.eresult_ok(
                            br_t,
                            e.call(
                                e.mb.eval_bind_result(),
                                e.rec(
                                    e.p("code", cve_code(e, e.v("r"))),
                                    e.p(
                                        "binding",
                                        mk(
                                            e,
                                            "wbinding",
                                            e.p("ty", _wv_ty(e, _wval_of(e, e.v("r")))),
                                            e.p("slot", _wval_of(e, e.v("r"))),
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # Assigning a composite: to a composite binding's use (component code values: the parts' own places), part by
    # part through each part's set aspect (an owned part destroys its old value); else stored whole.
    x.append(
        e.impl_interface(
            e.v("wt_tuple"),
            e.mb.eval_aspect_set(),
            e.p(
                "set",
                body(
                    e,
                    e.match_of(
                        e.call_m(_wval_of(e, a(e, "target")), "source", e.tup()),
                        "ts",
                        e.seq(),
                        e.p(
                            "comps",
                            e.seq(
                                e.let(
                                    "cvm",
                                    e.if_else(
                                        _wv_is_mem(e, _wval_of(e, a(e, "value"))),
                                        hf_rec(
                                            e,
                                            "h_mat",
                                            e.p("loc", loc(e)),
                                            e.p("mod", _xmod(e, cve_t(e))),
                                            e.p("cv", a(e, "value")),
                                        ),
                                        a(e, "value"),
                                    ),
                                ),
                                e.let("qcs", _component_cvs(e, loc(e), _wval_of(e, e.v("cvm")))),
                                e.let(
                                    "scodes",
                                    e.list_new(code_t(e), cve_code(e, a(e, "target")), cve_code(e, e.v("cvm"))),
                                ),
                                count_let(e, "sti"),
                                e.foreach(
                                    e.v("ts"),
                                    "tpc",
                                    e.seq(
                                        e.let("sk", e.fld(e.v("sti"), "v")),
                                        e.let(
                                            "sv",
                                            unwrap_m(
                                                e,
                                                cast_value(
                                                    e,
                                                    xx(e),
                                                    loc(e),
                                                    e.call_m(in_(e, "elems"), "get", e.v("sk")),
                                                    e.call_m(e.v("qcs"), "get", e.v("sk")),
                                                ),
                                                cve_t(e),
                                            ),
                                        ),
                                        e.let(
                                            "sr",
                                            unwrap_m(
                                                e,
                                                bim(
                                                    e,
                                                    e.mb.eval_aspect_set(),
                                                    "set",
                                                    e.fld(
                                                        lookup(
                                                            e, xx(e), cve_type(e, e.v("tpc")), e.mb.eval_aspect_set()
                                                        ),
                                                        "value",
                                                    ),
                                                    e.rec(
                                                        e.p("xx", xx(e)),
                                                        e.p("loc", loc(e)),
                                                        e.p("target", e.v("tpc")),
                                                        e.p("value", e.v("sv")),
                                                    ),
                                                ),
                                                cve_t(e),
                                            ),
                                        ),
                                        push(e, e.v("scodes"), cve_code(e, e.v("sr"))),
                                        e.incr(e.fld(e.v("sti"), "v")),
                                    ),
                                ),
                                ret_m(
                                    e,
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
                                                    e.rec(e.p("loc", loc(e)), e.p("entries", e.v("scodes"))),
                                                ),
                                                cve_t(e),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    *tm.composite_store_whole(e, _xmod(e)),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("wt_tuple"),
            asp_iface(e, "field"),
            e.p(
                "field",
                body(
                    e,
                    e.if_only(
                        e.not_(in_(e, "impl")),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                e.cat(
                                    e.s("record "),
                                    _named_name(e),
                                    e.s(" is declared but its fields are not implemented (record_impl)"),
                                ),
                            ),
                        ),
                    ),
                    e.let(
                        "kn",
                        a(e, "key"),
                    ),
                    e.ret(
                        as_er(
                            e,
                            hf_rec(
                                e,
                                "h_field",
                                e.p("xx", xx(e)),
                                e.p("loc", loc(e)),
                                e.p("keys", in_(e, "keys")),
                                e.p("held", in_(e, "held")),
                                e.p("value", a(e, "value")),
                                e.p("key", e.v("kn")),
                            ),
                            cve_t(e),
                        )
                    ),
                ),
            ),
        )
    )
    # The composite's parts, by key: a held constant is itself, a component is
    # projected out of the value.
    x.append(
        e.impl_interface(
            e.v("wt_tuple"),
            asp_iface(e, "record"),
            e.p(
                "field_types",
                _part_types(e),
            ),
            e.p(
                "take_fields",
                _take_parts(e),
            ),
        )
    )
    # Dropping a composite drops its components, last first (a later component may borrow an earlier one).
    x.append(
        e.impl_interface(
            e.v("wt_tuple"),
            e.v("drop_i"),
            e.p(
                "drop",
                body(
                    e,
                    # A composite of component code values (a literal, or a use of a composite binding) drops its
                    # components as they are: a part read through its binding drops as that part's use does.
                    *tm.comps_drop(e, _wval_of(e, a(e, "cv")), lambda comps: comps),
                    e.let("codes", e.list_new(code_t(e))),
                    e.let(
                        "mv",
                        hf_rec(
                            e,
                            "h_mat",
                            e.p("loc", loc(e)),
                            e.p("mod", _xmod(e, code_t(e))),
                            e.p("cv", a(e, "cv")),
                        ),
                    ),
                    e.let("mcode", cve_code(e, e.v("mv"))),
                    # every component is dropped before any failure leaves: the errors of all of them are the drop's
                    gather_let(e, "__tdc"),
                    e.foreach(
                        e.match_of(
                            e.call_m(_wval_of(e, e.v("mv")), "source", e.tup()),
                            "s",
                            e.list_new(lt(e, "wval")),
                            e.p("multi", e.v("s")),
                        ),
                        "q",
                        e.mb.labeled(
                            "__tdl",
                            push(
                                e,
                                e.v("codes"),
                                unwrap_or(
                                    e,
                                    e.call(
                                        e.mb.eval_drop_value(),
                                        e.rec(
                                            e.p("xx", xx(e)),
                                            e.p("loc", loc(e)),
                                            e.p(
                                                "cv",
                                                cv_of(e, code_none(e, loc(e)), e.v("q")),
                                            ),
                                        ),
                                    ),
                                    fail_collect(e, "__tdc", e.mb.return_label("__tdl")),
                                ),
                            ),
                        ),
                    ),
                    fail_gathered(
                        e,
                        "__tdc",
                        _fail_er(e, code_t(e), loc(e)),
                    ),
                    *reversed_codes(e, e.v("codes")),
                    e.let("dcodes", e.list_new(code_t(e), e.v("mcode"))),
                    e.foreach(e.v("rcodes"), "rc", push(e, e.v("dcodes"), e.v("rc"))),
                    e.ret(
                        e.eresult_ok(
                            code_t(e),
                            unwrap_m(e, _codes_seq(e, e.v("dcodes")), code_t(e)),
                        )
                    ),
                ),
            ),
        )
    )
    composite_parts_impl(e, x, "wt_tuple")


def _codes_seq(e, codes_list):
    """The target's sequence of a host list of codes (an eresult(code))."""
    return bim(
        e,
        e.mb.eval_target(),
        "seq",
        e.fld(xx(e), "target"),
        e.rec(e.p("loc", loc(e)), e.p("entries", codes_list)),
    )


def _composite_defs(e, x):
    keys_t = e.list_type(e.mb.types_constkey())
    parts_t = e.map_type(e.mb.types_constkey(), er_cve_t(e))
    tm.composite_shape_defs(e, x, TARGET, _held_t(e))
    _fn_def(
        e,
        x,
        "h_parts_once",
        e.rec(e.p("xx", xx_t(e)), e.p("loc", loc_t(e)), e.p("out", _insts_t(e)), e.p("cv", cve_t(e))),
        cve_t(e),
    )
    _fn_def(
        e,
        x,
        "h_cast_parts",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _wmod_t(e)),
            e.p("ty", ty(e)),
            e.p("cv", cve_t(e)),
            e.p("parts", parts_t),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_cast_parts")
    _fn_def(
        e,
        x,
        "h_field",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("keys", keys_t),
            e.p("held", _held_t(e)),
            e.p("value", cve_t(e)),
            e.p("key", e.mb.types_constkey()),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_field")
    # h_mem_place(v): whether the runtime value `v` (a wasm value) is a memory place (a tuple's is its components'
    # places, `_mem_val`).
    _fn_def(e, x, "h_mem_place", e.mb.eval_value(), bool_t(e))
    _fn_def(
        e,
        x,
        "h_take_parts",
        e.rec(
            e.p("loc", loc_t(e)),
            e.p("keys", keys_t),
            e.p("held", _held_t(e)),
            e.p("value", _wval_t(e)),
        ),
        parts_t,
    )
    _fn_def(
        e,
        x,
        "h_compose",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _wmod_t(e)),
            e.p("code", code_t(e)),
            e.p("parts", _parts_t(e)),
        ),
        e.call(e.mb.types_option(), cve_t(e)),
    )


def _composite_impls(e, x):
    """The composite helpers: part types and parts by key, shape equality, casts from any record, field
    access, and the composition of a literal whose parts are wasm values."""
    part_types_of = composite_shape_impls(e, x, "wtuple", "wasm")
    # `h_parts_once{loc, out, cv}`: the value `cv` with the code that makes it, and its parts' at every depth (a
    # composite of parts carries each part's code), appended to `out` once, and the value left code-free: a composite
    # kept as its parts past the cast that made it (h_cast_parts) may be read more than once. A constant part (no code)
    # is left as it is.
    fn_impl(
        e,
        x,
        "h_parts_once",
        body(
            e,
            e.if_only(e.not_(_is_wasm(e, a(e, "xx"), a(e, "cv"))), ret_m(e, a(e, "cv"))),
            e.let("plv", _wval_of(e, a(e, "cv"))),
            append_code(e, a(e, "out"), cve_code(e, a(e, "cv"))),
            e.match_of(
                e.call_m(e.v("plv"), "source", e.tup()),
                "ps",
                ret_m(e, cv_of(e, code_none(e, a(e, "loc")), cve_value(e, a(e, "cv")))),
                e.p(
                    "comps",
                    e.seq(
                        e.let("pps", e.list_new(cve_t(e))),
                        e.foreach(
                            e.v("ps"),
                            "pc",
                            push(
                                e,
                                e.v("pps"),
                                hf_rec(
                                    e,
                                    "h_parts_once",
                                    e.p("xx", a(e, "xx")),
                                    e.p("loc", a(e, "loc")),
                                    e.p("out", a(e, "out")),
                                    e.p("cv", e.v("pc")),
                                ),
                            ),
                        ),
                        ret_m(
                            e, cv_of(e, code_none(e, a(e, "loc")), _wval_comps(e, _wv_ty(e, e.v("plv")), e.v("pps")))
                        ),
                    ),
                ),
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_cast_parts",
        body(
            e,
            e.let("out", _insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, a(e, "cv"))),
            e.let("own", part_types_of(a(e, "ty"))),
            e.let("held", acc(e, a(e, "xx"), a(e, "ty"), "wtuple", "held")),
            # A literal whose every part is already a runtime value of its component type (a borrowed union's
            # parts, read in place) is the composite of those parts as they are: a place stays a place (an
            # assignment through it reaches the part), and the whole materializes only where it is used whole. The
            # parts' code (every depth of it) is the result's code, run once where the cast is, and the parts come
            # out code-free: unlike a literal (h_compose, consumed where it is made), a cast's result persists (bound,
            # a call's argument read field by field), and code inside its parts would run again at every read.
            e.let("__all", e.rec(e.p("v", e.mb.as_(e.b(True), bool_t(e))))),
            # the parts' code gathered apart from `out` while the parts are checked: a part failing the check sends
            # the cast down the general path, which reads the parts' code itself
            e.let("__lit", _insts_new(e)),
            e.let("__pcs", e.list_new(cve_t(e))),
            e.foreach(
                e.v("own"),
                "en",
                e.seq(
                    e.let("__pe", e.call_m(a(e, "parts"), "get", e.fld(e.v("en"), "key"))),
                    e.match_of(
                        e.v("__pe"),
                        "__pv",
                        None,
                        e.p("errs", e.mb.set(e.fld(e.v("__all"), "v"), e.mb.as_(e.b(False), bool_t(e)))),
                        e.p("mixed", e.mb.set(e.fld(e.v("__all"), "v"), e.mb.as_(e.b(False), bool_t(e)))),
                        e.p(
                            "ok",
                            e.if_else(
                                and_b(
                                    e,
                                    e.not_(e.call_m(e.v("held"), "has", e.fld(e.v("en"), "key"))),
                                    and_b(
                                        e,
                                        _is_wasm(e, a(e, "xx"), e.v("__pv")),
                                        is_equal(e, a(e, "xx"), e.fld(e.v("en"), "value"), cve_type(e, e.v("__pv"))),
                                    ),
                                ),
                                push(
                                    e,
                                    e.v("__pcs"),
                                    hf_rec(
                                        e,
                                        "h_parts_once",
                                        e.p("xx", a(e, "xx")),
                                        e.p("loc", a(e, "loc")),
                                        e.p("out", e.v("__lit")),
                                        e.p("cv", e.v("__pv")),
                                    ),
                                ),
                                e.mb.set(e.fld(e.v("__all"), "v"), e.mb.as_(e.b(False), bool_t(e))),
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                e.fld(e.v("__all"), "v"),
                e.seq(
                    e.foreach(e.v("__lit"), "__li", push(e, e.v("out"), e.v("__li"))),
                    # A place or a register of the same layout is itself, as the new type: the parts read for the
                    # check are not kept (a composite of parts read out of a place would read them again at every
                    # use of the value). A literal (a composite of parts, or a constant record of them) is the
                    # composite of its parts.
                    e.if_only(
                        _is_wasm(e, a(e, "xx"), a(e, "cv")),
                        e.seq(
                            e.let("__slv", _wval_of(e, a(e, "cv"))),
                            e.match_of(
                                e.call_m(e.v("__slv"), "source", e.tup()),
                                "__ss",
                                ret_m(
                                    e,
                                    cv_of(
                                        e,
                                        _code_of(e, e.v("out")),
                                        mk(
                                            e,
                                            "wval",
                                            e.p("ty", a(e, "ty")),
                                            e.p("source", e.call_m(e.v("__slv"), "source", e.tup())),
                                        ),
                                    ),
                                ),
                                e.p("comps", e.seq()),
                            ),
                        ),
                    ),
                    ret_m(e, cv_of(e, _code_of(e, e.v("out")), _wval_comps(e, a(e, "ty"), e.v("__pcs")))),
                ),
            ),
            e.let("wvals", e.list_new(lt(e, "wval"))),
            *cast_parts_deferred(
                e,
                lambda ty_, cv: _operand(e, a(e, "xx"), a(e, "loc"), a(e, "mod"), ty_, cv),
                lambda cv: push(e, e.v("wvals"), _wval_of(e, cv)),
            ),
            e.ret(cv_of(e, _code_of(e, e.v("out")), _wval_multi(e, a(e, "ty"), e.v("wvals")))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_mem_place",
        body(
            e,
            e.ret(
                e.match_of(
                    e.call_m(reinterpret(e, e.v("arg"), "wval"), "source", e.tup()),
                    "s",
                    e.mb.as_(e.b(False), bool_t(e)),
                    e.p("mem", e.mb.as_(e.b(True), bool_t(e))),
                    e.p(
                        "multi",
                        e.mb.labeled(
                            "mp",
                            e.seq(
                                e.foreach(
                                    e.v("s"),
                                    "q",
                                    e.if_only(
                                        e.call(e.lower_v("h_mem_place"), e.mb.as_(e.v("q"), e.mb.eval_value())),
                                        e.mb.return_to("mp", e.mb.as_(e.b(True), bool_t(e))),
                                    ),
                                ),
                                e.mb.return_to("mp", e.mb.as_(e.b(False), bool_t(e))),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_field",
        body(
            e,
            e.if_only(
                e.call_m(a(e, "held"), "has", a(e, "key")),
                ret_m(
                    e,
                    cv_of(
                        e,
                        cve_code(e, a(e, "value")),
                        e.call_m(a(e, "held"), "get", a(e, "key")),
                    ),
                ),
            ),
            e.let(
                "rank",
                e.rec(e.p("v", e.int_of(0)), e.p("found", e.mb.as_(e.b(False), bool_t(e)))),
            ),
            e.foreach(
                a(e, "keys"),
                "k",
                e.if_only(
                    e.not_(e.fld(e.v("rank"), "found")),
                    e.if_else(
                        e.eq(e.v("k"), a(e, "key")),
                        e.mb.set(e.fld(e.v("rank"), "found"), e.mb.as_(e.b(True), bool_t(e))),
                        e.if_only(
                            e.not_(e.call_m(a(e, "held"), "has", e.v("k"))),
                            e.incr(e.fld(e.v("rank"), "v")),
                        ),
                    ),
                ),
            ),
            e.if_only(
                e.not_(e.fld(e.v("rank"), "found")),
                fail_err(e, a(e, "loc"), e.cat(e.s("composite has no part "), key_str(e, a(e, "key")))),
            ),
            e.let("out", _insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, a(e, "value"))),
            e.let("acc", e.list_new(cve_t(e))),
            e.let("others", e.list_new(cve_t(e))),
            e.let(
                "lit",
                e.match_of(
                    e.call_m(_wval_of(e, a(e, "value")), "source", e.tup()),
                    "s",
                    e.mb.as_(e.b(False), bool_t(e)),
                    e.p("comps", e.mb.as_(e.b(True), bool_t(e))),
                    # a register composite is a temporary (a binding of a composite whose components drop binds
                    # them part by part): the components not read drop too; a memory place (its components'
                    # places) is not
                    e.p("multi", e.not_(e.call(e.lower_v("h_mem_place"), cve_value(e, a(e, "value"))))),
                ),
            ),
            count_let(e, "qi"),
            e.foreach(
                _component_cvs(e, a(e, "loc"), _wval_of(e, a(e, "value"))),
                "q",
                e.seq(
                    append_code(e, e.v("out"), cve_code(e, e.v("q"))),
                    e.if_else(
                        e.eq(e.fld(e.v("qi"), "v"), e.fld(e.v("rank"), "v")),
                        push(e, e.v("acc"), e.v("q")),
                        e.if_only(e.v("lit"), push(e, e.v("others"), e.v("q"))),
                    ),
                    e.incr(e.fld(e.v("qi"), "v")),
                ),
            ),
            *tm.drop_reversed(e, a(e, "xx"), a(e, "loc"), e.v("others")),
            e.foreach(
                e.v("acc"),
                "ac",
                ret_m(e, cv_of(e, _code_of(e, e.v("out")), cve_value(e, e.v("ac")))),
            ),
            e.mb.panic(e.s("wasm: composite value has fewer components than its type")),
        ),
    )
    fn_impl(
        e,
        x,
        "h_take_parts",
        body(
            e,
            *indexed(e, _component_cvs(e, a(e, "loc"), a(e, "value")), cve_t(e), "qm"),
            e.let("out", e.map_new(e.mb.types_constkey(), er_cve_t(e))),
            count_let(e, "rank"),
            e.foreach(
                a(e, "keys"),
                "k",
                e.if_else(
                    e.call_m(a(e, "held"), "has", e.v("k")),
                    e.call_m(
                        e.v("out"),
                        "put",
                        e.tup(
                            e.v("k"),
                            ok_cve(
                                e,
                                cv_of(
                                    e,
                                    code_none(e, a(e, "loc")),
                                    e.call_m(a(e, "held"), "get", e.v("k")),
                                ),
                            ),
                        ),
                    ),
                    e.seq(
                        e.call_m(
                            e.v("out"),
                            "put",
                            e.tup(
                                e.v("k"),
                                ok_cve(
                                    e,
                                    e.call_m(
                                        e.v("qm"),
                                        "get",
                                        to_str(e, e.fld(e.v("rank"), "v")),
                                    ),
                                ),
                            ),
                        ),
                        e.incr(e.fld(e.v("rank"), "v")),
                    ),
                ),
            ),
            e.ret(e.v("out")),
        ),
    )
    # A literal composes when a part is a wasm value: those parts are the components (their code run in literal
    # order), the constant parts are held in the type (their code run too); a part without a value, or with
    # errors, keeps the literal a host record (its errors surface when it is used).
    fn_impl(
        e,
        x,
        "h_compose",
        body(
            e,
            e.let("out", _insts_new(e)),
            append_code(e, e.v("out"), a(e, "code")),
            e.let("names", e.list_new(e.mb.types_constkey())),
            e.let("held", _held_new(e)),
            e.let("st", e.map_new(e.mb.types_constkey(), ty(e))),
            e.let("sv", e.map_new(e.mb.types_constkey(), cve_t(e))),
            count_let(e, "n"),
            e.foreach(
                a(e, "parts"),
                "en",
                e.seq(
                    e.let("kn", e.fld(e.v("en"), "key")),
                    push(e, e.v("names"), e.v("kn")),
                    e.let(
                        "c",
                        e.match_er(
                            e.fld(e.v("en"), "value"),
                            "__c",
                            e.v("__c"),
                            ret_m(e, e.opt_none(cve_t(e))),
                        ),
                    ),
                    e.if_only(e.not_(cve_has(e, e.v("c"))), ret_m(e, e.opt_none(cve_t(e)))),
                    e.if_else(
                        _is_wasm(e, a(e, "xx"), e.v("c")),
                        e.seq(
                            e.call_m(
                                e.v("st"),
                                "put",
                                e.tup(
                                    e.v("kn"),
                                    cve_type(e, e.v("c")),
                                ),
                            ),
                            e.call_m(e.v("sv"), "put", e.tup(e.v("kn"), e.v("c"))),
                            e.incr(e.fld(e.v("n"), "v")),
                        ),
                        e.seq(
                            append_code(e, e.v("out"), cve_code(e, e.v("c"))),
                            e.call_m(
                                e.v("held"),
                                "put",
                                e.tup(e.v("kn"), cve_value(e, e.v("c"))),
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(e.eq(e.fld(e.v("n"), "v"), e.int_of(0)), ret_m(e, e.opt_none(cve_t(e)))),
            e.let(
                "order",
                e.call(e.eval_builtin("constkeys_canonical"), e.v("names")),
            ),
            e.let("elems", e.list_new(ty(e))),
            e.let("comps", e.list_new(cve_t(e))),
            e.foreach(
                e.v("order"),
                "k",
                e.if_only(
                    e.call_m(e.v("st"), "has", e.v("k")),
                    e.seq(
                        push(e, e.v("elems"), e.call_m(e.v("st"), "get", e.v("k"))),
                        push(e, e.v("comps"), e.call_m(e.v("sv"), "get", e.v("k"))),
                    ),
                ),
            ),
            e.let(
                "cty",
                _composite_type(e, e.v("elems"), e.v("order"), e.v("held")),
            ),
            e.ret(
                e.opt_some(
                    cve_t(e),
                    cv_of(
                        e,
                        _code_of(e, e.v("out")),
                        _wval_comps(e, e.v("cty"), e.v("comps")),
                    ),
                )
            ),
        ),
    )


# The scalar slot types a flattened leaf travels as (`flat_slots`, union-wasm.atz's shared-slot layout), by the
# leaf's wasm value type: i32, i64, f32 and f64 travel as that integer or float type, any other leaf as itself; a
# composite is built as a multi-value of its components.
FLAT_SCALARS = [("i32", lambda e: _int_ty(e, "i32")), ("i64", lambda e: _int_ty(e, "i64"))] + [
    ("f" + str(bits), lambda e, bits=bits: mk(e, "wt_float", e.p("bits", num(e, bits)))) for bits in [32, 64]
]


def _flat_comps(e, st, wval_tp):
    """Statements binding `qcs` to the components of the composite value `wval_tp` (`_component_cvs`)."""
    return [e.let("qcs", _component_cvs(e, loc(e), wval_tp))]


FLAT = tm.FlatTarget(
    fn_def=_fn_def,
    val="wval",
    inst="winst",
    tuple="wtuple",
    comps=_flat_comps,
    part_t=lambda e: lt(e, "wval"),
    part_of=lambda e, v: v,
    whole=_wval_multi,
    # a place (a frame slot or memory) is read with its type's width (an i8 field's `load8_s`): a leaf is materialized
    # (a value in no place comes back as it is) before its view as a slot type (an i32)
    leaf=lambda e, cv: hf_rec(e, "h_mat", e.p("loc", loc(e)), e.p("mod", _xmod_known(e)), e.p("cv", cv)),
    scalars=FLAT_SCALARS,
    # void is a wasm type with no value type
    ir_named=lambda e, ty_: tm.and_b(e, has(e, xx(e), ty_, "wtype"), e.not_(has(e, xx(e), ty_, "wvoid"))),
    ir_of=lambda e, ty_: _ir_fn(e, xx(e), ty_),
)


def _val_shape_impls(e, x):
    """The multi-value helpers: fresh locals or slots shaped like a type (a tuple gets one per component, nested),
    the flattened component types of a type, the flattened local names of a value, and stores into a shaped target
    (component-wise, `setl` last first since the components sit on the stack in order).
    """
    # A tuple's fresh value is one fresh local per component (nested); a tuple's slot is a struct in the function's
    # frame (its components' memory places, laid out as `h_mem_val` lays them out).
    fn_impl(
        e,
        x,
        "h_fresh_val",
        body(
            e,
            e.let("xq", e.call_m(a(e, "mod"), "xx", e.tup())),
            e.if_only(
                has(e, e.v("xq"), a(e, "ty"), "wtuple"),
                e.seq(
                    e.let("parts", e.list_new(lt(e, "wval"))),
                    e.foreach(
                        acc(e, e.v("xq"), a(e, "ty"), "wtuple", "elems"),
                        "et",
                        push(
                            e,
                            e.v("parts"),
                            hf_rec(
                                e,
                                "h_fresh_val",
                                e.p("mod", a(e, "mod")),
                                e.p("ty", e.v("et")),
                            ),
                        ),
                    ),
                    ret_m(e, _wval_multi(e, a(e, "ty"), e.v("parts"))),
                ),
            ),
            e.ret(_wval_local(e, a(e, "ty"), e.call_m(a(e, "mod"), "fresh", a(e, "ty")))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_slot_val",
        body(
            e,
            e.let("xq", e.call_m(a(e, "mod"), "xx", e.tup())),
            e.if_only(
                has(e, e.v("xq"), a(e, "ty"), "wtuple"),
                e.seq(
                    e.let(
                        "off",
                        e.call_m(
                            a(e, "mod"),
                            "frame_alloc",
                            e.rec(
                                e.p("size", e.call_m(a(e, "mod"), "width", a(e, "ty"))),
                                e.p("align", e.call_m(a(e, "mod"), "align", a(e, "ty"))),
                            ),
                        ),
                    ),
                    ret_m(
                        e,
                        _mem_val(
                            e,
                            a(e, "mod"),
                            a(e, "ty"),
                            e.fld(e.call_m(a(e, "mod"), "fp", e.tup()), "value"),
                            e.v("off"),
                        ),
                    ),
                ),
            ),
            e.ret(_wval_slot(e, a(e, "ty"), e.call_m(a(e, "mod"), "slot", a(e, "ty")))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_flat_types",
        body(
            e,
            e.let("fl", e.list_new(ty(e))),
            e.if_only(
                has(e, a(e, "xx"), a(e, "ty"), "wtuple"),
                e.seq(
                    e.foreach(
                        acc(e, a(e, "xx"), a(e, "ty"), "wtuple", "elems"),
                        "et",
                        e.foreach(
                            hf_rec(
                                e,
                                "h_flat_types",
                                e.p("xx", a(e, "xx")),
                                e.p("ty", e.v("et")),
                            ),
                            "ft",
                            push(e, e.v("fl"), e.v("ft")),
                        ),
                    ),
                    ret_m(e, e.v("fl")),
                ),
            ),
            push(e, e.v("fl"), a(e, "ty")),
            e.ret(e.v("fl")),
        ),
    )
    tm.flat_impls(e, x, FLAT)
    fn_impl(
        e,
        x,
        "h_names",
        body(
            e,
            e.let("ns", e.list_new(str_(e))),
            e.foreach(
                _wv_flat(e, e.v("arg")),
                "q",
                push(
                    e,
                    e.v("ns"),
                    e.match_of(
                        e.call_m(e.v("q"), "source", e.tup()),
                        "s",
                        e.mb.panic(e.s("wasm: value without a local name")),
                        e.p("local", e.v("s")),
                        e.p("slot", e.v("s")),
                    ),
                ),
            ),
            e.ret(e.v("ns")),
        ),
    )
    fn_impl(
        e,
        x,
        "h_slots_val",
        body(
            e,
            # The flat slot names are consumed in order; a tuple component takes as many as its flattened types.
            e.let("sm", e.map_new(str_(e), str_(e))),
            count_let(e, "sn"),
            e.foreach(
                a(e, "slots"),
                "sx",
                e.seq(
                    e.call_m(
                        e.v("sm"),
                        "put",
                        e.tup(to_str(e, e.fld(e.v("sn"), "v")), e.v("sx")),
                    ),
                    e.incr(e.fld(e.v("sn"), "v")),
                ),
            ),
            e.if_only(
                has(e, a(e, "xx"), a(e, "ty"), "wtuple"),
                e.seq(
                    e.let("parts", e.list_new(lt(e, "wval"))),
                    e.let("si", e.rec(e.p("v", e.int_of(0)))),
                    e.foreach(
                        acc(e, a(e, "xx"), a(e, "ty"), "wtuple", "elems"),
                        "et",
                        e.seq(
                            e.let("sub", e.list_new(str_(e))),
                            e.foreach(
                                hf_rec(
                                    e,
                                    "h_flat_types",
                                    e.p("xx", a(e, "xx")),
                                    e.p("ty", e.v("et")),
                                ),
                                "_",
                                e.seq(
                                    push(
                                        e,
                                        e.v("sub"),
                                        e.call_m(
                                            e.v("sm"),
                                            "get",
                                            to_str(e, e.fld(e.v("si"), "v")),
                                        ),
                                    ),
                                    e.incr(e.fld(e.v("si"), "v")),
                                ),
                            ),
                            push(
                                e,
                                e.v("parts"),
                                hf_rec(
                                    e,
                                    "h_slots_val",
                                    e.p("xx", a(e, "xx")),
                                    e.p("ty", e.v("et")),
                                    e.p("slots", e.v("sub")),
                                ),
                            ),
                        ),
                    ),
                    ret_m(e, _wval_multi(e, a(e, "ty"), e.v("parts"))),
                ),
            ),
            e.foreach(a(e, "slots"), "s0", ret_m(e, _wval_slot(e, a(e, "ty"), e.v("s0")))),
            e.mb.panic(e.s("wasm: no slot for a value")),
        ),
    )
    fn_impl(
        e,
        x,
        "h_store_to",
        zip_lists(
            e,
            _wv_flat(e, a(e, "val")),
            _wv_flat(e, a(e, "target")),
            "vq",
            "tq",
            lt(e, "wval"),
            e.if_else(
                _wv_is_addr(e, e.v("tq")),
                e.seq(
                    e.let("tplace", e.call_m(e.v("tq"), "addr", e.tup())),
                    push(
                        e,
                        a(e, "out"),
                        _inst(
                            e,
                            loc(e),
                            "mstore",
                            e.p("val", e.v("vq")),
                            e.p("ty", _wv_ty(e, e.v("tq"))),
                            e.p("addr", e.fld(e.v("tplace"), "addr")),
                            e.p("offset", e.fld(e.v("tplace"), "offset")),
                        ),
                    ),
                ),
                push(
                    e,
                    a(e, "out"),
                    _store_inst(e, loc(e), e.v("vq"), _wv_mem(e, e.v("tq"))),
                ),
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_setl_val",
        _reversed_names(
            e,
            _names_of(e, a(e, "target")),
            "sn",
            push(e, a(e, "out"), _inst(e, loc(e), "setl", e.p("name", e.v("sn")))),
        ),
    )


# The named unsafe conversions (const functions `{value, to}`), exported beside the type factories.
CONV_NAMES = ["ptr_cast", "ptr_to_int", "int_to_ptr", "fnref_to_int", "int_to_fnref"]
# The kinds of a function key (`wfkey.kind`): a module symbol, an import, a function dependency.


def _rs(e, method_, arg):
    return e.call_m(e.v("r"), method_, arg)


def _rendered_fields(e):
    """A rendered function body, as primitive lists: `lines` the text (the locals' declarations, then the
    instructions, unindented); `locs` + `runs` the location each line is annotated with, run-length encoded (a run
    is a signed count of consecutive lines: positive, the lines at the next location of `locs`; negative,
    structural lines with none), so a location is stored once per instruction, not per line; `rel_at`/`rel_kind`/
    `rel_sym` (parallel) the lines whose immediate awaits a relocation (`"addr"` of a data item, `"table"` index of
    a function, by its symbol): the assembler, which lays the data out and fills the table, appends the number.
    Text and primitive lists export as a few artifacts, whatever the body's size."""
    return [
        ("lines", e.list_type(str_(e))),
        ("locs", e.list_type(loc_t(e))),
        ("runs", e.list_type(int_t(e))),
        ("rel_at", e.list_type(int_t(e))),
        ("rel_kind", e.list_type(str_(e))),
        ("rel_sym", e.list_type(str_(e))),
    ]


def _rendered_t(e, *more):
    return e.rec(*[e.p(n, t_) for n, t_ in _rendered_fields(e)], *more)


def _run_flush(e):
    """Closes the open run `__rs` (`tm.run_flush`): its signed length onto `runs`."""
    return tm.run_flush(e, e.v("runs"), e.v("__rs"))


def _fin_key(e, text, key, loc_opt):
    """The line `text` onto `lines`, in the run keyed `key` (an instruction's location index, or -1 for a structural
    line) at the location `loc_opt` (`tm.run_line`)."""
    return tm.run_line(e, e.v("lines"), e.v("locs"), e.v("runs"), e.v("__rs"), text, key, loc_opt)


def _fin_bare(e, text):
    """A structural line (no location, no relocation) onto the rendered lists."""
    return _fin_key(e, text, e.int_of(-1), e.opt_none(loc_t(e)))


def _rendered_lets(e):
    """The rendered lists (`_rendered_fields`: `ra`/`rk`/`rs` the relocations) and the open run `__rs` (`key`: the
    location index of a location run, -1 structural, -2 none yet)."""
    return [
        e.let("lines", e.list_new(str_(e))),
        e.let("locs", e.list_new(loc_t(e))),
        e.let("runs", e.list_new(int_t(e))),
        e.let("ra", e.list_new(int_t(e))),
        e.let("rk", e.list_new(str_(e))),
        e.let("rs", e.list_new(str_(e))),
        e.let("__rs", e.rec(e.p("key", e.int_of(-2)), e.p("run", e.int_of(0)))),
    ]


def _rendered_rec(e, *more):
    """The rendered lists as the `_rendered_t` record (close the open run first: `_run_flush`)."""
    return e.rec(
        e.p("lines", e.v("lines")),
        e.p("locs", e.v("locs")),
        e.p("runs", e.v("runs")),
        e.p("rel_at", e.v("ra")),
        e.p("rel_kind", e.v("rk")),
        e.p("rel_sym", e.v("rs")),
        *more,
    )


def _rendered_append(e, from_):
    """The rendered lists of `from_` (a `_rendered_t`) appended to this render's (the open run closed first; the
    relocations' line indices shifted past the lines so far)."""
    return [
        _run_flush(e),
        e.let("__off", e.fld(e.v("lines"), "len")),
        e.foreach(e.fld(from_, "lines"), "__l0", push(e, e.v("lines"), e.v("__l0"))),
        e.foreach(e.fld(from_, "locs"), "__l1", push(e, e.v("locs"), e.v("__l1"))),
        e.foreach(e.fld(from_, "runs"), "__l2", push(e, e.v("runs"), e.v("__l2"))),
        e.foreach(e.fld(from_, "rel_at"), "__l3", push(e, e.v("ra"), e.mb.operator_add(e.v("__l3"), e.v("__off")))),
        e.foreach(e.fld(from_, "rel_kind"), "__l4", push(e, e.v("rk"), e.v("__l4"))),
        e.foreach(e.fld(from_, "rel_sym"), "__l5", push(e, e.v("rs"), e.v("__l5"))),
    ]


def _annotation(e, frame):
    """binaryen's source location annotation for `frame`: line = frame + 1 (the map's zero-based line is the frame)."""
    return e.cat(
        e.s(";;@ frames.json:"),
        to_str(e, e.mb.operator_add(frame, e.int_of(1))),
        e.s(":0"),
    )


def _rs0(e, method_):
    return e.call_m(e.v("r"), method_, e.tup())


def _rs_line(e, delta, *parts):
    return _rs(e, "line", e.rec(e.p("delta", e.int_of(delta)), e.p("text", e.cat(*parts))))


def _rs_ops(e, *ops):
    return _rs(e, "ops", e.list_new(lt(e, "wval"), *ops))


def _frame_lines(e, fp, *texts):
    """Renderer statements emitting the control lines `texts` (each `(delta, text)`, over the frame pointer local's
    name `__fp`) when the function has a frame (`fp`, the option of that local)."""
    return [
        e.if_only(
            e.fld(fp, "is_some"),
            e.seq(
                e.let("__fp", e.fld(fp, "value")),
                *[
                    _rs(
                        e,
                        "control",
                        e.rec(e.p("delta", e.int_of(d)), e.p("text", t_())),
                    )
                    for d, t_ in texts
                ],
            ),
        )
    ]


def _frame_enter(e, size, fp):
    """The function prologue: the stack pointer moved down by the frame, the local `fp` the frame's base."""
    return _frame_lines(
        e,
        fp,
        (1, lambda: e.s("global.get $__sp")),
        (1, lambda: e.cat(e.s("i32.const "), to_str(e, size))),
        (-1, lambda: e.s("i32.sub")),
        (0, lambda: e.cat(e.s("local.tee "), e.v("__fp"))),
        (-1, lambda: e.s("global.set $__sp")),
    )


def _frame_leave(e, size, fp):
    """The function epilogue (at every return and at the end): the stack pointer restored from the local `fp`."""
    return _frame_lines(
        e,
        fp,
        (1, lambda: e.cat(e.s("local.get "), e.v("__fp"))),
        (1, lambda: e.cat(e.s("i32.const "), to_str(e, size))),
        (-1, lambda: e.s("i32.add")),
        (-1, lambda: e.s("global.set $__sp")),
    )


def _vmethod(e, x, obj, name, arg_type, body_):
    x.append(e.method_impl(e.v(obj), name, arg_type, e.option_type_none(), e.stage(body_)))


def _pos_beyond(e, bound, pos, op):
    """Whether `pos` is beyond the position `bound` (an option) by `op`, or there is no bound yet."""
    return e.if_else(e.fld(bound, "is_some"), op(pos, e.fld(bound, "value")), tm.dtrue(e))


def _pend_active(e, pend_tp):
    return e.call_m(pend_tp, "active", e.tup())


def _pend_pos(e, pend_tp):
    return e.call_m(pend_tp, "pos", e.tup())


def _region_of(e, depth):
    return e.call_m(outer(e), "region_of", depth)


def _mod_new_stmts(e, id_expr, sip):
    """Statements binding `m` to a fresh builder of identity `id_expr`: empty tables, its own context (a scope and
    an eval context of its own; module code and function bodies compile against it), the module's SipHash cell
    `sip`."""
    return [
        e.let(
            "m",
            mk(
                e,
                "wmod",
                e.p("id", id_expr),
                e.p("n", num(e, 0)),
                e.p("xx", e.opt_none(e.types_expr_context())),
                e.p("meta", e.list_new(lt(e, "wmeta"))),
                e.p("dep_keys", e.list_new(str_(e))),
                e.p("data", e.list_new(lt(e, "wdata"))),
                e.p("funcs", e.list_new(lt(e, "wfunc"))),
                e.p("uses", e.list_new(lt(e, "wdepuse"))),
                e.p("sip_cell", sip),
                e.p("uses_stack", e.b(False)),
                e.p("addrs", e.map_new(str_(e), e.mb.types_int_box())),
                e.p("data_end", e.int_of(8)),
                e.p("table", e.list_new(str_(e))),
                e.p("labels", e.list_new(lt(e, "wlabel"))),
                e.p("exit_slots", e.map_new(str_(e), lt(e, "wval"))),
                e.p("locals", e.list_new(lt(e, "wlocal"))),
                e.p("frames", e.call(e.lower(e.fld(e.v("srcmap"), "new")), e.tup())),
                e.p("frame", e.int_of(0)),
                e.p("fp", e.opt_none(str_(e))),
                e.p("stack", e.opt_none(int_t(e))),
            ),
        ),
        e.let(
            "tgt",
            mk(
                e,
                "wtarget",
                e.p("mod", e.v("m")),
                e.p("fret", e.opt_none(e.mb.eval_type())),
            ),
        ),
        e.let("vx", e.call(e.eval_builtin("eval_context"), e.tup())),
        e.let(
            "sc",
            e.call(
                e.eval_builtin("scope"),
                e.rec(e.p("vx", e.v("vx")), e.p("entries", e.map_new(e.mb.types_constkey(), e.mb.eval_binding()))),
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
    ]


# how wasm compiles a function dependency (`tm.dep_compile`): a unit is a `wfunc`, the function is not public
_DEP = tm.DepCompile(
    "wfunc", ".", lambda e, f: _mod_new_stmts(e, f("id"), f("sip")), lambda e, field: (e.p("public", e.b(False)),)
)


def _siphash_t(e):
    """The SipHash function's type, in a body binding `sh_i64` and `sh_i32`: (i64, i64, i64) -> i32."""
    return mk(
        e,
        "wt_fn",
        e.p("params", e.list_new(ty(e), e.v("sh_i64"), e.v("sh_i64"), e.v("sh_i64"))),
        e.p("ret", e.v("sh_i32")),
    )


def _pend_above(e):
    """Statements counting in `pk` the pending values at the top of the stack (above the top value not pending: a
    call's results are set last first, so the earlier pending ones sit above it)."""
    return [
        count_let(e, "pk"),
        e.mb.labeled(
            "scan",
            e.foreach(
                in_(e, "pn"),
                "_",
                e.seq(
                    count_let(e, "hit"),
                    e.foreach(
                        in_(e, "pn"),
                        "q",
                        e.if_only(
                            and_b(
                                e,
                                _pend_active(e, e.v("q")),
                                e.eq(
                                    _pend_pos(e, e.v("q")),
                                    e.mb.operator_sub(
                                        e.mb.operator_sub(in_(e, "h"), num(e, 1)),
                                        e.fld(e.v("pk"), "v"),
                                    ),
                                ),
                            ),
                            e.incr(e.fld(e.v("hit"), "v")),
                        ),
                    ),
                    e.if_only(
                        e.eq(e.fld(e.v("hit"), "v"), num(e, 0)),
                        e.mb.return_label("scan"),
                    ),
                    e.incr(e.fld(e.v("pk"), "v")),
                ),
            ),
        ),
    ]


def _def_render_state(e, x):
    def_obj(
        e,
        x,
        "wuse",
        "wasm local use count",
        e.rec(e.p("name", str_(e)), e.p("n", int_t(e))),
    )
    def_obj(
        e,
        x,
        "wpend",
        "wasm deferred local.set",
        e.rec(
            e.p("name", str_(e)),
            e.p("pos", int_t(e)),
            e.p("at", int_t(e)),
            e.p("active", bool_t(e)),
        ),
    )
    def_obj(
        e,
        x,
        "wregion",
        "wasm structured region",
        e.rec(
            e.p("depth", int_t(e)),
            e.p("start", int_t(e)),
            e.p("results", int_t(e)),
            e.p("closed", bool_t(e)),
        ),
    )
    def_obj(
        e,
        x,
        "wrs",
        "wasm render state",
        e.rec(
            e.p("mod", _wmod_t(e)),
            e.p("out", e.list_type(str_(e))),
            # parallel to `out`: each line's location (`okey`: an index into `ilocs`, the instructions' locations
            # in order, or -1); the lines awaiting a relocation (`rat` the `out` index, `rkind`, `rsym`)
            e.p("okey", e.list_type(int_t(e))),
            e.p("ilocs", e.list_type(loc_t(e))),
            e.p("rat", e.list_type(int_t(e))),
            e.p("rkind", e.list_type(str_(e))),
            e.p("rsym", e.list_type(str_(e))),
            e.p("used", e.list_type(str_(e))),
            # by local name
            e.p("uses", e.map_type(str_(e), t(e, "wuse"))),
            e.p("pn", e.list_type(t(e, "wpend"))),
            e.p("sets", e.list_type(t(e, "wblock"))),
            e.p("blocks", e.list_type(t(e, "wblock"))),
            e.p("regions", e.list_type(t(e, "wregion"))),
            e.p("n", int_t(e)),
            e.p("h", int_t(e)),
            e.p("depth", int_t(e)),
            # The location of the instruction being rendered, as its index in `ilocs` (-1 none): every line it emits
            # carries it (the assembler annotates the line with its frame).
            e.p("ckey", int_t(e)),
        ),
    )
    for vo in ["wuse", "wpend", "wregion", "wrs"]:
        def_iface(e, x, vo + "_m")
        marker_type(e, x, vo, vo, vo + "_m", e.aspect_dispatch(lv(e, vo + "_m_id")))
        x.append(e.impl_interface(e.v(vo), t(e, vo + "_m")))
    accessor(e, x, "wuse", "name", str_(e))
    accessor(e, x, "wuse", "n", int_t(e))
    _vmethod(e, x, "wuse", "inc", e.tup(), e.incr(in_(e, "n")))
    _vmethod(
        e,
        x,
        "wrs",
        "at",
        _loc_opt_t(e),
        e.if_else(
            e.fld(e.v("arg"), "is_some"),
            e.seq(
                push(e, in_(e, "ilocs"), e.fld(e.v("arg"), "value")),
                e.mb.set(in_(e, "ckey"), e.mb.operator_sub(e.fld(in_(e, "ilocs"), "len"), e.int_of(1))),
            ),
            e.mb.set(in_(e, "ckey"), e.int_of(-1)),
        ),
    )
    accessor(e, x, "wpend", "name", str_(e))
    accessor(e, x, "wpend", "pos", int_t(e))
    accessor(e, x, "wpend", "at", int_t(e))
    accessor(e, x, "wpend", "active", bool_t(e))
    _vmethod(e, x, "wpend", "set_pos", int_t(e), e.mb.set(in_(e, "pos"), e.v("arg")))
    _vmethod(e, x, "wpend", "set_active", bool_t(e), e.mb.set(in_(e, "active"), e.v("arg")))
    accessor(e, x, "wregion", "depth", int_t(e))
    accessor(e, x, "wregion", "start", int_t(e))
    accessor(e, x, "wregion", "results", int_t(e))
    accessor(e, x, "wregion", "closed", bool_t(e))
    _vmethod(e, x, "wregion", "set_start", int_t(e), e.mb.set(in_(e, "start"), e.v("arg")))
    _vmethod(e, x, "wregion", "set_closed", e.tup(), e.mb.set(in_(e, "closed"), e.b(True)))
    _vmethod(
        e,
        x,
        "wrs",
        "add_use",
        str_(e),
        e.call_m(
            in_(e, "uses"),
            "put",
            e.tup(e.v("arg"), mk(e, "wuse", e.p("name", e.v("arg")), e.p("n", e.int_of(0)))),
        ),
    )
    method(
        e,
        x,
        "wrs",
        "use_of",
        str_(e),
        t(e, "wuse"),
        e.seq(
            e.if_only(
                e.not_(e.call_m(in_(e, "uses"), "has", e.v("arg"))),
                e.mb.panic(e.cat(e.s("wasm: no wuse entry for "), e.v("arg"))),
            ),
            e.ret(e.call_m(in_(e, "uses"), "get", e.v("arg"))),
        ),
    )
    # The deferred local.sets still pending: a set done is dropped, so the scans over them (each instruction's)
    # stay as long as the values pending on the stack, not the function's sets so far.
    _vmethod(
        e,
        x,
        "wrs",
        "pend_compact",
        e.tup(),
        e.seq(
            e.let("live", e.list_new(lt(e, "wpend"))),
            e.foreach(in_(e, "pn"), "q", e.if_only(_pend_active(e, e.v("q")), push(e, e.v("live"), e.v("q")))),
            e.mb.set(in_(e, "pn"), e.v("live")),
        ),
    )
    method(
        e,
        x,
        "wrs",
        "region_of",
        int_t(e),
        t(e, "wregion"),
        e.seq(
            e.let("hit", e.list_new(lt(e, "wregion"))),
            e.foreach(
                in_(e, "regions"),
                "q",
                e.if_only(
                    and_b(
                        e,
                        e.eq(e.call_m(e.v("q"), "depth", e.tup()), e.v("arg")),
                        e.not_(e.call_m(e.v("q"), "closed", e.tup())),
                    ),
                    push(e, e.v("hit"), e.v("q")),
                ),
            ),
            e.foreach(e.v("hit"), "q", e.ret(e.v("q"))),
            e.mb.panic(e.cat(e.s("wasm: no open region at depth "), to_str(e, e.v("arg")))),
        ),
    )
    # `line{delta, text}`: an instruction line at the current location, moving the stack height by `delta`;
    # `line_rel` the same with the relocation its immediate awaits (`_rendered_fields`).
    _vmethod(
        e,
        x,
        "wrs",
        "line",
        e.rec(e.p("delta", int_t(e)), e.p("text", str_(e))),
        e.call_m(
            outer(e),
            "line_rel",
            e.rec(
                e.p("delta", a(e, "delta")),
                e.p("text", a(e, "text")),
                e.p("kind", e.s("")),
                e.p("sym", e.s("")),
            ),
        ),
    )
    _vmethod(
        e,
        x,
        "wrs",
        "line_rel",
        e.rec(e.p("delta", int_t(e)), e.p("text", str_(e)), e.p("kind", str_(e)), e.p("sym", str_(e))),
        e.seq(
            push(e, in_(e, "out"), a(e, "text")),
            push(e, in_(e, "okey"), in_(e, "ckey")),
            e.if_only(
                e.not_(e.eq(a(e, "kind"), e.s(""))),
                e.seq(
                    push(e, in_(e, "rat"), in_(e, "n")),
                    push(e, in_(e, "rkind"), a(e, "kind")),
                    push(e, in_(e, "rsym"), a(e, "sym")),
                ),
            ),
            e.incr(in_(e, "n")),
            e.mb.set(in_(e, "h"), e.mb.operator_add(in_(e, "h"), a(e, "delta"))),
        ),
    )
    _vmethod(
        e,
        x,
        "wrs",
        "flush_one",
        t(e, "wpend"),
        e.seq(
            e.let("fpos", _pend_pos(e, e.v("arg"))),
            # The pending values above this one are set first (each set pops the top of the stack).
            e.foreach(
                in_(e, "pn"),
                "q0",
                e.if_only(
                    and_b(
                        e,
                        _pend_active(e, e.v("q0")),
                        e.mb.operator_gt(_pend_pos(e, e.v("q0")), e.v("fpos")),
                    ),
                    e.call_m(outer(e), "flush_one", e.v("q0")),
                ),
            ),
            e.if_only(
                _pend_active(e, e.v("arg")),
                e.seq(
                    push(
                        e,
                        in_(e, "sets"),
                        mk(
                            e,
                            "wblock",
                            e.p("at", e.call_m(e.v("arg"), "at", e.tup())),
                            e.p(
                                "name",
                                e.cat(
                                    e.s("local.set "),
                                    e.call_m(e.v("arg"), "name", e.tup()),
                                ),
                            ),
                        ),
                    ),
                    push(e, in_(e, "used"), e.call_m(e.v("arg"), "name", e.tup())),
                    e.call_m(e.v("arg"), "set_active", e.b(False)),
                    e.foreach(
                        in_(e, "pn"),
                        "q",
                        e.if_only(
                            and_b(
                                e,
                                _pend_active(e, e.v("q")),
                                e.mb.operator_gt(_pend_pos(e, e.v("q")), e.v("fpos")),
                            ),
                            e.call_m(
                                e.v("q"),
                                "set_pos",
                                e.mb.operator_sub(_pend_pos(e, e.v("q")), e.int_of(1)),
                            ),
                        ),
                    ),
                    e.mb.set(in_(e, "h"), e.mb.operator_sub(in_(e, "h"), e.int_of(1))),
                ),
            ),
        ),
    )
    _vmethod(
        e,
        x,
        "wrs",
        "flush_all",
        e.tup(),
        e.seq(
            e.call_m(outer(e), "pend_compact", e.tup()),
            e.foreach(
                in_(e, "pn"),
                "q0",
                e.if_only(_pend_active(e, e.v("q0")), e.call_m(outer(e), "flush_one", e.v("q0"))),
            ),
        ),
    )
    _vmethod(
        e,
        x,
        "wrs",
        "control",
        e.rec(e.p("delta", int_t(e)), e.p("text", str_(e))),
        e.seq(
            e.call_m(outer(e), "flush_all", e.tup()),
            e.call_m(outer(e), "line", e.v("arg")),
        ),
    )
    _vmethod(
        e,
        x,
        "wrs",
        "flush_named",
        str_(e),
        e.seq(
            e.call_m(outer(e), "pend_compact", e.tup()),
            e.foreach(
                in_(e, "pn"),
                "q",
                e.if_only(
                    and_b(
                        e,
                        _pend_active(e, e.v("q")),
                        e.eq(e.call_m(e.v("q"), "name", e.tup()), e.v("arg")),
                    ),
                    e.call_m(outer(e), "flush_one", e.v("q")),
                ),
            ),
        ),
    )
    _vmethod(
        e,
        x,
        "wrs",
        "set_local",
        str_(e),
        e.seq(
            e.let(
                "nuses",
                e.call_m(e.call_m(outer(e), "use_of", e.v("arg")), "n", e.tup()),
            ),
            e.call_m(outer(e), "flush_named", e.v("arg")),
            e.call_m(outer(e), "pend_compact", e.tup()),
            # An unused value is dropped: the pending values above it are set first, so it is the top of the stack.
            e.if_only(
                e.eq(e.v("nuses"), num(e, 0)),
                e.seq(
                    *_pend_above(e),
                    e.let("dpos", e.mb.operator_sub(e.mb.operator_sub(in_(e, "h"), num(e, 1)), e.fld(e.v("pk"), "v"))),
                    e.foreach(
                        in_(e, "pn"),
                        "q",
                        e.if_only(
                            and_b(e, _pend_active(e, e.v("q")), e.mb.operator_gt(_pend_pos(e, e.v("q")), e.v("dpos"))),
                            e.call_m(outer(e), "flush_one", e.v("q")),
                        ),
                    ),
                    e.call_m(
                        outer(e),
                        "line",
                        e.rec(e.p("delta", e.int_of(-1)), e.p("text", e.s("drop"))),
                    ),
                ),
            ),
            # A deferred set: the value stays on the stack, at the top value not already pending.
            e.if_only(
                e.eq(e.v("nuses"), num(e, 1)),
                e.seq(
                    *_pend_above(e),
                    push(
                        e,
                        in_(e, "pn"),
                        mk(
                            e,
                            "wpend",
                            e.p("name", e.v("arg")),
                            e.p(
                                "pos",
                                e.mb.operator_sub(
                                    e.mb.operator_sub(in_(e, "h"), e.int_of(1)),
                                    e.fld(e.v("pk"), "v"),
                                ),
                            ),
                            e.p("at", in_(e, "n")),
                            e.p("active", e.b(True)),
                        ),
                    ),
                ),
            ),
            e.if_only(
                e.mb.operator_gt(e.v("nuses"), num(e, 1)),
                e.seq(
                    e.call_m(
                        outer(e),
                        "line",
                        e.rec(
                            e.p("delta", e.int_of(-1)),
                            e.p("text", e.cat(e.s("local.set "), e.v("arg"))),
                        ),
                    ),
                    push(e, in_(e, "used"), e.v("arg")),
                ),
            ),
        ),
    )
    _vmethod(
        e,
        x,
        "wrs",
        "get_local",
        str_(e),
        e.seq(
            e.call_m(outer(e), "flush_named", e.v("arg")),
            e.call_m(
                outer(e),
                "line",
                e.rec(
                    e.p("delta", e.int_of(1)),
                    e.p("text", e.cat(e.s("local.get "), e.v("arg"))),
                ),
            ),
            push(e, in_(e, "used"), e.v("arg")),
        ),
    )
    _vmethod(
        e,
        x,
        "wrs",
        "ops",
        e.list_type(t(e, "wval")),
        e.seq(
            e.call_m(outer(e), "pend_compact", e.tup()),
            e.let("flat", e.list_new(lt(e, "wval"))),
            e.foreach(
                e.v("arg"),
                "o0",
                e.foreach(_wv_flat(e, e.v("o0")), "o1", push(e, e.v("flat"), e.v("o1"))),
            ),
            e.let("onames", e.list_new(str_(e))),
            count_let(e, "no"),
            e.foreach(
                e.v("flat"),
                "o",
                e.seq(
                    push(
                        e,
                        e.v("onames"),
                        e.match_of(
                            e.call_m(e.v("o"), "source", e.tup()),
                            "s",
                            e.dstr(""),
                            e.p("local", e.v("s")),
                        ),
                    ),
                    e.incr(e.fld(e.v("no"), "v")),
                ),
            ),
            # The active pending values in stack order (by position, which is distinct per active one), not in the
            # order they were deferred: a call's results are deferred last first.
            e.let("act", e.list_new(lt(e, "wpend"))),
            count_let(e, "na"),
            e.foreach(
                in_(e, "pn"),
                "q",
                e.if_only(_pend_active(e, e.v("q")), e.incr(e.fld(e.v("na"), "v"))),
            ),
            e.let("last", e.rec(e.p("v", e.opt_none(int_t(e))))),
            e.foreach(
                in_(e, "pn"),
                "_",
                e.seq(
                    e.let("best", e.rec(e.p("v", e.opt_none(int_t(e))))),
                    e.foreach(
                        in_(e, "pn"),
                        "q",
                        e.if_only(
                            and_b(
                                e,
                                _pend_active(e, e.v("q")),
                                and_b(
                                    e,
                                    _pos_beyond(
                                        e,
                                        e.fld(e.v("last"), "v"),
                                        _pend_pos(e, e.v("q")),
                                        e.mb.operator_gt,
                                    ),
                                    _pos_beyond(
                                        e,
                                        e.fld(e.v("best"), "v"),
                                        _pend_pos(e, e.v("q")),
                                        e.mb.operator_lt,
                                    ),
                                ),
                            ),
                            e.mb.set(
                                e.fld(e.v("best"), "v"),
                                e.opt_some(int_t(e), _pend_pos(e, e.v("q"))),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.fld(e.fld(e.v("best"), "v"), "is_some"),
                        e.seq(
                            e.foreach(
                                in_(e, "pn"),
                                "q",
                                e.if_only(
                                    and_b(
                                        e,
                                        _pend_active(e, e.v("q")),
                                        e.eq(
                                            _pend_pos(e, e.v("q")),
                                            e.fld(e.fld(e.v("best"), "v"), "value"),
                                        ),
                                    ),
                                    push(e, e.v("act"), e.v("q")),
                                ),
                            ),
                            e.mb.set(e.fld(e.v("last"), "v"), e.fld(e.v("best"), "v")),
                        ),
                    ),
                ),
            ),
            e.let("jj", e.rec(e.p("v", e.int_of(0)))),
            e.let(
                "j",
                e.rec(
                    e.p(
                        "v",
                        e.if_else(
                            e.mb.operator_lt(e.fld(e.v("no"), "v"), e.fld(e.v("na"), "v")),
                            e.fld(e.v("no"), "v"),
                            e.fld(e.v("na"), "v"),
                        ),
                    )
                ),
            ),
            e.foreach(
                e.v("flat"),
                "_",
                e.if_only(
                    and_b(
                        e,
                        e.eq(e.fld(e.v("jj"), "v"), num(e, 0)),
                        e.mb.operator_gt(e.fld(e.v("j"), "v"), num(e, 0)),
                    ),
                    e.seq(
                        e.let(
                            "base",
                            e.mb.operator_sub(e.fld(e.v("na"), "v"), e.fld(e.v("j"), "v")),
                        ),
                        e.let("ok", e.rec(e.p("v", e.int_of(1)))),
                        e.let("ai", e.rec(e.p("v", e.int_of(0)))),
                        e.foreach(
                            e.v("act"),
                            "q",
                            e.seq(
                                e.if_only(
                                    e.mb.operator_ge(e.fld(e.v("ai"), "v"), e.v("base")),
                                    e.seq(
                                        e.let(
                                            "oi",
                                            e.mb.operator_sub(e.fld(e.v("ai"), "v"), e.v("base")),
                                        ),
                                        e.if_only(
                                            and_b(
                                                e,
                                                e.eq(e.v("oi"), num(e, 0)),
                                                e.not_(
                                                    e.eq(
                                                        in_(e, "h"),
                                                        e.mb.operator_add(
                                                            _pend_pos(e, e.v("q")),
                                                            e.fld(e.v("j"), "v"),
                                                        ),
                                                    )
                                                ),
                                            ),
                                            e.mb.set(e.fld(e.v("ok"), "v"), num(e, 0)),
                                        ),
                                        e.let("k", e.rec(e.p("v", e.int_of(0)))),
                                        e.foreach(
                                            e.v("onames"),
                                            "on",
                                            e.seq(
                                                e.if_only(
                                                    and_b(
                                                        e,
                                                        e.eq(
                                                            e.fld(e.v("k"), "v"),
                                                            e.v("oi"),
                                                        ),
                                                        e.not_(
                                                            e.eq(
                                                                e.v("on"),
                                                                e.call_m(
                                                                    e.v("q"),
                                                                    "name",
                                                                    e.tup(),
                                                                ),
                                                            )
                                                        ),
                                                    ),
                                                    e.mb.set(e.fld(e.v("ok"), "v"), num(e, 0)),
                                                ),
                                                e.incr(e.fld(e.v("k"), "v")),
                                            ),
                                        ),
                                    ),
                                ),
                                e.incr(e.fld(e.v("ai"), "v")),
                            ),
                        ),
                        e.if_only(
                            e.eq(e.fld(e.v("ok"), "v"), num(e, 1)),
                            e.mb.set(e.fld(e.v("jj"), "v"), e.fld(e.v("j"), "v")),
                        ),
                        e.mb.set(
                            e.fld(e.v("j"), "v"),
                            e.mb.operator_sub(e.fld(e.v("j"), "v"), e.int_of(1)),
                        ),
                    ),
                ),
            ),
            e.let("base", e.mb.operator_sub(e.fld(e.v("na"), "v"), e.fld(e.v("jj"), "v"))),
            e.let("ai", e.rec(e.p("v", e.int_of(0)))),
            e.foreach(
                e.v("act"),
                "q",
                e.seq(
                    e.if_only(
                        e.mb.operator_ge(e.fld(e.v("ai"), "v"), e.v("base")),
                        e.call_m(e.v("q"), "set_active", e.b(False)),
                    ),
                    e.incr(e.fld(e.v("ai"), "v")),
                ),
            ),
            e.let("k", e.rec(e.p("v", e.int_of(0)))),
            e.foreach(
                e.v("flat"),
                "o",
                e.seq(
                    e.if_only(
                        e.mb.operator_ge(e.fld(e.v("k"), "v"), e.fld(e.v("jj"), "v")),
                        e.match_of(
                            e.call_m(e.v("o"), "source", e.tup()),
                            "s",
                            None,
                            e.p("local", e.call_m(outer(e), "get_local", e.v("s"))),
                            e.p(
                                "konst",
                                e.call_m(
                                    outer(e),
                                    "line",
                                    e.rec(
                                        e.p("delta", e.int_of(1)),
                                        e.p(
                                            "text",
                                            e.cat(
                                                e.call_m(
                                                    in_(e, "mod"),
                                                    "ir",
                                                    _wv_ty(e, e.v("o")),
                                                ),
                                                e.s(".const "),
                                                e.v("s"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            e.p(
                                "slot",
                                e.mb.panic(e.s("wasm: slot pushed without a load")),
                            ),
                            e.p(
                                "mem",
                                e.mb.panic(e.s("wasm: memory place pushed without a load")),
                            ),
                            e.p(
                                "func",
                                e.mb.panic(e.s("wasm: function pushed as a value")),
                            ),
                            # a data item's address and a function's table index are the assembler's: the line
                            # awaits its relocation
                            *[
                                e.p(
                                    tag,
                                    e.call_m(
                                        outer(e),
                                        "line_rel",
                                        e.rec(
                                            e.p("delta", e.int_of(1)),
                                            e.p("text", e.s("i32.const ")),
                                            e.p("kind", e.s(kind)),
                                            e.p("sym", e.v("s")),
                                        ),
                                    ),
                                )
                                for tag, kind in [("addr", "addr"), ("tbl", "table")]
                            ],
                            e.p("multi", e.mb.panic(e.s("wasm: tuple not flattened"))),
                            e.p(
                                "comps",
                                e.mb.panic(e.s("wasm: composite not materialized")),
                            ),
                        ),
                    ),
                    e.incr(e.fld(e.v("k"), "v")),
                ),
            ),
        ),
    )
    _vmethod(
        e,
        x,
        "wrs",
        "region_start",
        e.tup(),
        e.seq(
            e.call_m(_region_of(e, in_(e, "depth")), "set_start", in_(e, "n")),
            e.mb.set(in_(e, "h"), e.int_of(0)),
        ),
    )
    _vmethod(
        e,
        x,
        "wrs",
        "label",
        str_(e),
        e.seq(
            e.call_m(outer(e), "flush_all", e.tup()),
            push(
                e,
                in_(e, "blocks"),
                mk(
                    e,
                    "wblock",
                    e.p("at", e.call_m(_region_of(e, in_(e, "depth")), "start", e.tup())),
                    e.p("name", e.cat(e.s("block "), e.v("arg"))),
                ),
            ),
            e.call_m(
                outer(e),
                "line",
                e.rec(e.p("delta", e.int_of(0)), e.p("text", e.s("end"))),
            ),
            e.mb.set(in_(e, "h"), e.int_of(0)),
        ),
    )
    _vmethod(
        e,
        x,
        "wrs",
        "open_if",
        e.rec(e.p("text", str_(e)), e.p("results", int_t(e))),
        e.seq(
            e.call_m(
                outer(e),
                "control",
                e.rec(e.p("delta", e.int_of(-1)), e.p("text", a(e, "text"))),
            ),
            e.incr(in_(e, "depth")),
            push(
                e,
                in_(e, "regions"),
                mk(
                    e,
                    "wregion",
                    e.p("depth", in_(e, "depth")),
                    e.p("start", in_(e, "n")),
                    e.p("results", a(e, "results")),
                    e.p("closed", e.b(False)),
                ),
            ),
            e.mb.set(in_(e, "h"), e.int_of(0)),
        ),
    )
    _vmethod(
        e,
        x,
        "wrs",
        "open_loop",
        str_(e),
        e.seq(
            e.call_m(
                outer(e),
                "control",
                e.rec(
                    e.p("delta", e.int_of(0)),
                    e.p("text", e.cat(e.s("loop "), e.v("arg"))),
                ),
            ),
            e.incr(in_(e, "depth")),
            push(
                e,
                in_(e, "regions"),
                mk(
                    e,
                    "wregion",
                    e.p("depth", in_(e, "depth")),
                    e.p("start", in_(e, "n")),
                    e.p("results", e.int_of(0)),
                    e.p("closed", e.b(False)),
                ),
            ),
            e.mb.set(in_(e, "h"), e.int_of(0)),
        ),
    )
    _vmethod(
        e,
        x,
        "wrs",
        "else_",
        e.tup(),
        e.seq(
            e.call_m(
                outer(e),
                "control",
                e.rec(e.p("delta", e.int_of(0)), e.p("text", e.s("else"))),
            ),
            e.call_m(outer(e), "region_start", e.tup()),
        ),
    )
    _vmethod(
        e,
        x,
        "wrs",
        "end_if",
        e.tup(),
        e.seq(
            e.call_m(
                outer(e),
                "control",
                e.rec(e.p("delta", e.int_of(0)), e.p("text", e.s("end"))),
            ),
            e.let("reg", _region_of(e, in_(e, "depth"))),
            e.call_m(e.v("reg"), "set_closed", e.tup()),
            # The block's results (the flat values of its type) are on the stack after `end`.
            e.mb.set(in_(e, "h"), e.call_m(e.v("reg"), "results", e.tup())),
            e.mb.set(in_(e, "depth"), e.mb.operator_sub(in_(e, "depth"), e.int_of(1))),
        ),
    )
    _vmethod(
        e,
        x,
        "wrs",
        "call_indirect",
        e.rec(
            e.p("sig", str_(e)),
            e.p("nargs", int_t(e)),
            e.p("res", e.list_type(str_(e))),
        ),
        e.seq(
            e.call_m(
                outer(e),
                "line",
                e.rec(
                    e.p("delta", e.mb.operator_sub(e.int_of(0), a(e, "nargs"))),
                    e.p("text", e.cat(e.s("call_indirect"), a(e, "sig"))),
                ),
            ),
            e.foreach(a(e, "res"), "_", e.incr(in_(e, "h"))),
            _reversed_names(e, a(e, "res"), "rname", e.call_m(outer(e), "set_local", e.v("rname"))),
        ),
    )
    _vmethod(
        e,
        x,
        "wrs",
        "call",
        e.rec(e.p("fn", str_(e)), e.p("nargs", int_t(e)), e.p("res", e.list_type(str_(e)))),
        e.seq(
            e.call_m(
                outer(e),
                "line",
                e.rec(
                    e.p("delta", e.mb.operator_sub(e.int_of(0), a(e, "nargs"))),
                    e.p("text", e.cat(e.s("call "), a(e, "fn"))),
                ),
            ),
            # The results are on the stack in order: they are set last first.
            e.foreach(a(e, "res"), "_", e.incr(in_(e, "h"))),
            _reversed_names(e, a(e, "res"), "rname", e.call_m(outer(e), "set_local", e.v("rname"))),
        ),
    )
    method(
        e,
        x,
        "wrs",
        "finish",
        e.tup(),
        _rendered_t(e, e.p("used", e.list_type(str_(e)))),
        e.seq(
            e.call_m(outer(e), "flush_all", e.tup()),
            e.if_only(
                e.not_(e.eq(in_(e, "depth"), num(e, 0))),
                e.mb.panic(e.s("wasm: unbalanced structured instructions")),
            ),
            # The sets and the block openings by the index of the line they go before, in the order they were made.
            *[
                stmt
                for name, src in [("sets_at", "sets"), ("blocks_at", "blocks")]
                for stmt in [
                    e.let(name, e.map_new(str_(e), e.list_type(str_(e)))),
                    e.foreach(
                        in_(e, src),
                        "bx",
                        e.seq(
                            e.let("bk", to_str(e, e.call_m(e.v("bx"), "at", e.tup()))),
                            e.if_only(
                                e.not_(e.call_m(e.v(name), "has", e.v("bk"))),
                                e.call_m(e.v(name), "put", e.tup(e.v("bk"), e.list_new(str_(e)))),
                            ),
                            push(e, e.call_m(e.v(name), "get", e.v("bk")), e.call_m(e.v("bx"), "name", e.tup())),
                        ),
                    ),
                ]
            ],
            *_rendered_lets(e),
            e.let("k", e.rec(e.p("i", e.int_of(0)))),
            # the relocations met so far (`rat` is in `out` order)
            e.let("rj", e.rec(e.p("v", e.int_of(0)))),
            e.foreach(
                in_(e, "out"),
                "line",
                e.seq(
                    e.let("ki", to_str(e, e.fld(e.v("k"), "i"))),
                    e.if_only(
                        e.call_m(e.v("sets_at"), "has", e.v("ki")),
                        e.foreach(e.call_m(e.v("sets_at"), "get", e.v("ki")), "sx", _fin_bare(e, e.v("sx"))),
                    ),
                    e.let("opens", e.list_new(str_(e))),
                    e.if_only(
                        e.call_m(e.v("blocks_at"), "has", e.v("ki")),
                        e.foreach(e.call_m(e.v("blocks_at"), "get", e.v("ki")), "bx", push(e, e.v("opens"), e.v("bx"))),
                    ),
                    e.let("rev", e.list_new(str_(e))),
                    e.let("on", e.rec(e.p("v", e.int_of(0)))),
                    e.foreach(e.v("opens"), "_", e.incr(e.fld(e.v("on"), "v"))),
                    e.foreach(
                        e.v("opens"),
                        "_",
                        e.seq(
                            e.let(
                                "want",
                                e.mb.operator_sub(e.fld(e.v("on"), "v"), e.int_of(1)),
                            ),
                            e.let("j", e.rec(e.p("v", e.int_of(0)))),
                            e.foreach(
                                e.v("opens"),
                                "o",
                                e.seq(
                                    e.if_only(
                                        e.eq(e.fld(e.v("j"), "v"), e.v("want")),
                                        push(e, e.v("rev"), e.v("o")),
                                    ),
                                    e.incr(e.fld(e.v("j"), "v")),
                                ),
                            ),
                            e.mb.set(e.fld(e.v("on"), "v"), e.v("want")),
                        ),
                    ),
                    e.foreach(e.v("rev"), "o", _fin_bare(e, e.v("o"))),
                    e.if_only(
                        e.mb.operator_lt(e.fld(e.v("rj"), "v"), e.fld(in_(e, "rat"), "len")),
                        e.if_only(
                            e.eq(e.call_m(in_(e, "rat"), "get", e.fld(e.v("rj"), "v")), e.fld(e.v("k"), "i")),
                            e.seq(
                                push(e, e.v("ra"), e.fld(e.v("lines"), "len")),
                                push(e, e.v("rk"), e.call_m(in_(e, "rkind"), "get", e.fld(e.v("rj"), "v"))),
                                push(e, e.v("rs"), e.call_m(in_(e, "rsym"), "get", e.fld(e.v("rj"), "v"))),
                                e.incr(e.fld(e.v("rj"), "v")),
                            ),
                        ),
                    ),
                    e.let("lkey", e.call_m(in_(e, "okey"), "get", e.fld(e.v("k"), "i"))),
                    _fin_key(
                        e,
                        e.v("line"),
                        e.v("lkey"),
                        e.if_else(
                            e.mb.operator_ge(e.v("lkey"), e.int_of(0)),
                            e.opt_some(loc_t(e), e.call_m(in_(e, "ilocs"), "get", e.v("lkey"))),
                            e.opt_none(loc_t(e)),
                        ),
                    ),
                    e.incr(e.fld(e.v("k"), "i")),
                ),
            ),
            e.let("kn", to_str(e, e.fld(e.v("k"), "i"))),
            e.if_only(
                e.call_m(e.v("sets_at"), "has", e.v("kn")),
                e.foreach(e.call_m(e.v("sets_at"), "get", e.v("kn")), "sx", _fin_bare(e, e.v("sx"))),
            ),
            _run_flush(e),
            e.ret(_rendered_rec(e, e.p("used", in_(e, "used")))),
        ),
    )


def _count_use(e, wval_tp):
    return e.foreach(
        _wv_flat(e, wval_tp),
        "pw",
        e.match_of(
            e.call_m(e.v("pw"), "source", e.tup()),
            "s",
            e.seq(),
            e.p("local", _count_name(e, e.v("s"))),
        ),
    )


def _count_name(e, name):
    return e.call_m(e.call_m(e.v("r"), "use_of", name), "inc", e.tup())


def _callee_symbol(e):
    """`_fn_call_impl` callee statements for a callee that is a symbol (`function` is the value holding it)."""
    return [
        append_code(e, e.v("out"), cve_code(e, a(e, "function"))),
        e.let("fnv", _wval_of(e, a(e, "function"))),
    ]


def _fn_call_impl(e, x, obj, params, ret, make_inst, callee, boundary, callee_bind=()):
    """The `function` aspect of a callable wasm type (`target_mb.fn_call_impl`): `make_inst(res)` is the call
    instruction with the result locals `res`, over the callee `fnv` and the arguments `args`.
    """

    def call_valued():
        return [
            e.let("rv", _fresh_val(e, _xmod(e), ret)),
            push(e, e.v("out"), make_inst(_names_of(e, e.v("rv")))),
        ], e.v("rv")

    tm.fn_call_impl(
        e,
        x,
        obj,
        params,
        ret,
        callee,
        boundary,
        insts_new=lambda: _insts_new(e),
        append_code=lambda out, code: append_code(e, out, code),
        code_of=lambda insts: _code_of(e, insts),
        xmod=lambda: _xmod(e),
        val_t=lt(e, "wval"),
        val_of=lambda cv: _wval_of(e, cv),
        operand=lambda xx_, loc_, mod, ty_, cv: _operand(e, xx_, loc_, mod, ty_, cv),
        varargs=dfalse(e),
        is_void=lambda ty_: has(e, xx(e), ty_, "wvoid"),
        call_void=lambda: [push(e, e.v("out"), make_inst(e.list_new(str_(e))))],
        call_valued=call_valued,
        callee_bind=callee_bind,
    )


def _fnref_type(e, x):
    """`wt_fnref{fn}`: a reference to a function of type `fn`, an i32 (its index in the module's table) that binds and
    stores like one and is called with `call_indirect`. Made by `wasm.fn_ref`; converts to and from an i32 only
    through `fnref_to_int` and `int_to_fnref`."""
    self_type(
        e,
        x,
        "wt_fnref",
        e.cat(e.s("fnref("), bim0(e, ty(e), "desc", in_(e, "fn")), e.s(")")),
        e.aspect_dispatch(
            lv(e, "wtype_id"),
            asp_id(e, "initial_bind"),
            lv(e, "wfnref_id"),
            lv(e, "size_id"),
            lv(e, "align_id"),
            lv(e, "eq_id"),
            op_id(e, "eq"),
            op_id(e, "ne"),
            asp_id(e, "bind"),
            asp_id(e, "set"),
            asp_id(e, "function"),
        ),
        body(e, e.ret(is_equal(e, xx(e), outer(e), src_type(e)))),
        body(e, e.ret(ok_cve(e, a(e, "cv")))),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "wfnref"),
                    is_equal(
                        e,
                        xx(e),
                        in_(e, "fn"),
                        acc(e, xx(e), a(e, "other"), "wfnref", "fn"),
                    ),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("wt_fnref"),
            t(e, "wtype"),
            e.p("ir", e.s("i32")),
            e.p("ssa", outer(e)),
            *_wtype_mem(e, e.s("i32.load"), e.s("i32.store")),
        )
    )
    x.append(e.impl_interface(e.v("wt_fnref"), t(e, "wfnref"), e.p("fn", in_(e, "fn"))))
    op(e, x, "wt_fnref", "eq", as_er(e, cmp_body(e, e.s("eq"), _xmod(e)), cve_t(e)))
    op(e, x, "wt_fnref", "ne", as_er(e, cmp_body(e, e.s("ne"), _xmod(e)), cve_t(e)))
    bind_impl(
        e,
        x,
        "wt_fnref",
        lambda rt: _xmod(e, rt),
        lambda r: mk(
            e,
            "wbinding",
            e.p("ty", _wv_ty(e, _wval_of(e, r))),
            e.p("slot", _wval_of(e, r)),
        ),
    )
    set_impl(e, x, "wt_fnref", _xmod(e))
    _fn_call_impl(
        e,
        x,
        "wt_fnref",
        im0(e, "wfn", "params", asp(e, xx(e), in_(e, "fn"), "wfn")),
        im0(e, "wfn", "ret", asp(e, xx(e), in_(e, "fn"), "wfn")),
        lambda res: _inst(
            e,
            loc(e),
            "call_indirect",
            e.p("res", res),
            e.p("sig", e.call_m(_xmod(e), "sig_ir", in_(e, "fn"))),
            e.p("index", e.v("fnv")),
            e.p("args", e.v("args")),
        ),
        [
            # the callee's errors join the arguments' (`fn_call_impl`'s `__aec`)
            tm.part_opt(
                e,
                "__aec",
                "fcv",
                cve_t(e),
                lambda fail: [
                    e.let(
                        "fcv",
                        unwrap_or(
                            e,
                            as_er(
                                e,
                                _operand(e, xx(e), loc(e), _xmod(e), outer(e), a(e, "function")),
                                cve_t(e),
                            ),
                            fail,
                        ),
                    ),
                    append_code(e, e.v("out"), cve_code(e, e.v("fcv"))),
                ],
            ),
        ],
        False,
        [tm.part_value(e, "fcv"), e.let("fnv", _wval_of(e, e.v("fcv")))],
    )


def _fn_index_fn(e, x):
    """Function references by identity. `h_fn_key{xx, loc, ty}` is the key of the function of type `ty` (a body's
    function value's type, or the type a lowering wrapper names in host code): a function value
    (`func_fn`/`export_fn`), an import or a function dependency (`h_dep_key{dep}` keys the dependency as host code
    holds it, its lowering wrapper, needing no context), as `wfkey{k}`, `k` one of `sym{sym, fn}`,
    `import{sym, fn, module, name}` and `dep{dep}` (a dependency key's function type is read from the dependency, by
    `h_key_fn{xx, key}`). `h_key_index{xx, loc, key}`
    is the key's index in the current module's table, registered when new: an import is declared in the module, a
    dependency's cell recorded in the builder's uses (`use_cell`, as a call records it). `h_fn_index{xx, loc, cv}` is
    both: `{index, fn}`. All throw their errors."""
    # The key: a symbol (a defined function, as its symbol and type), an import (declared in the module on use), or
    # a function dependency (defined in the module on use).
    x.append(e.let("wfkey_u", e.call_m0(e.v("d"), "union")))
    for name, tag, fields in [
        ("wk_sym", "sym", [("sym", str_(e)), ("fn", ty(e))]),
        (
            "wk_import",
            "import",
            [("sym", str_(e)), ("fn", ty(e)), ("module", str_(e)), ("name", str_(e))],
        ),
        ("wk_dep", "dep", [("dep", ty(e))]),
    ]:
        x.append(
            e.let(
                name,
                e.call_m(
                    e.v("wfkey_u"),
                    "variant",
                    e.rec(
                        e.p("tag", e.s(tag)),
                        e.p("type_ref", e.rec(*[e.p(f, ft) for f, ft in fields])),
                    ),
                ),
            )
        )
    def_obj(e, x, "wfkey", "wasm function key", e.rec(e.p("k", t(e, "wfkey_u"))))
    accessor(e, x, "wfkey", "k", t(e, "wfkey_u"))
    _fn_def(
        e,
        x,
        "h_fn_key",
        e.rec(e.p("xx", xx_t(e)), e.p("loc", loc_t(e)), e.p("ty", ty(e))),
        t(e, "wfkey"),
    )
    fn_fails(e, "h_fn_key")
    _fn_def(
        e,
        x,
        "h_key_index",
        e.rec(e.p("xx", xx_t(e)), e.p("loc", loc_t(e)), e.p("key", t(e, "wfkey"))),
        str_(e),
    )
    fn_fails(e, "h_key_index")
    _fn_def(e, x, "h_key_fn", e.rec(e.p("xx", xx_t(e)), e.p("key", t(e, "wfkey"))), ty(e))
    rec_t = e.rec(e.p("sym", str_(e)), e.p("fn", ty(e)))
    _fn_def(
        e,
        x,
        "h_fn_index",
        e.rec(e.p("xx", xx_t(e)), e.p("loc", loc_t(e)), e.p("cv", cve_t(e))),
        rec_t,
    )
    fn_fails(e, "h_fn_index")

    def key(variant, **fields):
        return ret_m(
            e,
            mk(
                e,
                "wfkey",
                e.p(
                    "k",
                    e.call(
                        e.lower_v(variant),
                        e.rec(*[e.p(f, v) for f, v in fields.items()]),
                    ),
                ),
            ),
        )

    st = e.v("st")
    # `h_dep_key{dep}`: the key of a function dependency as host code holds it (its lowering wrapper; fnref segments
    # over dependencies, closure).
    _fn_def(e, x, "h_dep_key", e.rec(e.p("dep", e.mb.eval_value())), t(e, "wfkey"))
    fn_impl(
        e,
        x,
        "h_dep_key",
        body(
            e,
            # (A wrapper over another type is a misuse the key's reader panics on: no context here to check it.)
            key("wk_dep", dep=tm.wrap_type(e, a(e, "dep"))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_fn_key",
        body(
            e,
            e.let("st", a(e, "ty")),
            e.if_only(
                has(e, xx(e), st, "wgtype_m"),
                e.if_only(
                    has(e, xx(e), acc(e, xx(e), st, "wgtype_m", "base"), "wfn"),
                    key(
                        "wk_sym",
                        sym=acc(e, xx(e), st, "wgtype_m", "ref"),
                        fn=acc(e, xx(e), st, "wgtype_m", "base"),
                    ),
                ),
            ),
            e.if_only(
                has(e, xx(e), st, "wimport_m"),
                key(
                    "wk_import",
                    sym=e.cat(e.s("$"), acc(e, xx(e), st, "wimport_m", "name")),
                    fn=acc(e, xx(e), st, "wimport_m", "base"),
                    module=acc(e, xx(e), st, "wimport_m", "module"),
                    name=acc(e, xx(e), st, "wimport_m", "name"),
                ),
            ),
            # A function dependency's function value (its empty, in a body).
            e.if_only(has(e, xx(e), st, "wfdep_m"), key("wk_dep", dep=st)),
            fail_err(
                e,
                loc(e),
                e.cat(
                    e.s("wasm: not a function, import or function dependency: "),
                    ty_desc(e, st),
                ),
            ),
        ),
    )
    k = e.v("key")

    def kv():
        return e.call_m(k, "k", e.tup())

    v = e.v("v")
    fn_impl(
        e,
        x,
        "h_key_fn",
        body(
            e,
            e.let("key", a(e, "key")),
            e.ret(
                e.match_of(
                    kv(),
                    "v",
                    None,
                    e.p("sym", e.fld(v, "fn")),
                    e.p("import", e.fld(v, "fn")),
                    e.p("dep", acc(e, xx(e), e.fld(v, "dep"), "wfdep_m", "ty")),
                )
            ),
        ),
    )
    key_fn = hf_rec(e, "h_key_fn", e.p("xx", xx(e)), e.p("key", k))
    import_dep = mk(
        e,
        "wdep",
        e.p(
            "k",
            e.call(
                e.lower_v("wd_import"),
                e.rec(
                    e.p("module", e.fld(v, "module")),
                    e.p("name", e.fld(v, "name")),
                    e.p("ty", key_fn),
                ),
            ),
        ),
    )
    import_meta = mk(e, "wmeta", e.p("k", e.call(e.lower_v("wm_dep"), e.rec(e.p("dep", import_dep)))))
    fn_impl(
        e,
        x,
        "h_key_index",
        body(
            e,
            e.let("key", a(e, "key")),
            e.let("mod", _xmod_must(e)),
            e.let(
                "sym",
                e.match_of(
                    kv(),
                    "v",
                    None,
                    e.p("sym", e.fld(v, "sym")),
                    e.p(
                        "import",
                        e.mb.labeled(
                            "i",
                            e.seq(
                                e.call_m(e.v("mod"), "meta", import_meta),
                                e.mb.return_to("i", e.fld(v, "sym")),
                            ),
                        ),
                    ),
                    # a dependency: its symbol by identity; the builder uses its cell (the assembler reads the unit
                    # from it), its body's compile errors are this reference's
                    e.p(
                        "dep",
                        e.mb.labeled(
                            "dp",
                            e.seq(
                                e.let("dcell", acc(e, xx(e), e.fld(v, "dep"), "wfdep_m", "cell")),
                                e.if_only(
                                    e.not_(e.eq(e.fld(e.call_m(e.v("dcell"), "errs", e.tup()), "len"), e.int_of(0))),
                                    tm.fail_errs(e, e.call_m(e.v("dcell"), "errs", e.tup())),
                                ),
                                e.call_m(e.v("mod"), "use_cell", e.rec(e.p("cell", e.v("dcell")), e.p("loc", loc(e)))),
                                e.mb.return_to(
                                    "dp",
                                    e.cat(
                                        e.s("$"),
                                        tm.sym_of(
                                            e,
                                            acc(e, xx(e), e.fld(v, "dep"), "wfdep_m", "name"),
                                            acc(e, xx(e), e.fld(v, "dep"), "wfdep_m", "id"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(e.v("sym")),
        ),
    )
    fn_impl(
        e,
        x,
        "h_fn_index",
        body(
            e,
            e.if_only(
                e.not_(cve_has(e, a(e, "cv"))),
                fail_err(e, loc(e), "wasm: function reference of no value"),
            ),
            e.let(
                "key",
                hf_rec(
                    e,
                    "h_fn_key",
                    e.p("xx", xx(e)),
                    e.p("loc", loc(e)),
                    e.p("ty", cve_type(e, a(e, "cv"))),
                ),
            ),
            e.ret(
                e.rec(
                    e.p(
                        "sym",
                        hf_rec(
                            e,
                            "h_key_index",
                            e.p("xx", xx(e)),
                            e.p("loc", loc(e)),
                            e.p("key", e.v("key")),
                        ),
                    ),
                    e.p("fn", key_fn),
                )
            ),
        ),
    )
    return rec_t


def _fn_ref_fn(e, x):
    """`wasm.fn_ref(f)`: the reference to the function `f` (`h_fn_key`'s cases), an `fnref` constant (its table index
    is the assembler's: a `tbl` source over the symbol)."""
    rec_t = _fn_index_fn(e, x)
    tm.const_fn(
        e,
        x,
        "fn_ref_b",
        "wasm.fn_ref",
        body(
            e,
            e.let("argv", a(e, "argument")),
            e.let(
                "r",
                unwrap_cve_m(
                    e,
                    as_er(
                        e,
                        hf_rec(
                            e,
                            "h_fn_index",
                            e.p("xx", xx(e)),
                            e.p("loc", loc(e)),
                            e.p("cv", e.v("argv")),
                        ),
                        rec_t,
                    ),
                ),
            ),
            e.let("fr", mk(e, "wt_fnref", e.p("fn", e.fld(e.v("r"), "fn")))),
            e.ret(
                ok_cve(
                    e,
                    cv_of(
                        e,
                        cve_code(e, e.v("argv")),
                        _wval_new(e, e.v("fr"), "tbl", e.fld(e.v("r"), "sym")),
                    ),
                )
            ),
        ),
    )
    # `wasm.fnref_dep({name, fns})`: a data dependency (its lowering wrapper) holding the references of the functions
    # `fns` (a tuple) as i32s in order, resolved in each module that uses it; its function value yields
    # `global(ptr(i32))`.
    _fn_def(
        e,
        x,
        "h_fnrefdep_call",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("id", tm.unique_t(e)),
            e.p("name", str_(e)),
            e.p("keys", e.list_type(t(e, "wfkey"))),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_fnrefdep_call")
    fn_impl(
        e,
        x,
        "h_fnrefdep_call",
        body(
            e,
            e.let("mod", _xmod_must(e)),
            e.let("bytes", e.list_new(int_t(e))),
            e.let("relocs", e.list_new(lt(e, "wreloc"))),
            # every key is resolved before any failure leaves: the errors of all of them are the call's
            e.let("__fkc", e.call(errs_fn(e, "collector"), e.tup())),
            e.foreach(
                a(e, "keys"),
                "k0",
                e.seq(
                    # the key's bytes (zeros, a table relocation over the symbol) pushed in a result boundary
                    e.let(
                        "ix__r",
                        as_er(
                            e,
                            e.mb.labeled(
                                "__kb",
                                e.seq(
                                    e.let(
                                        "ix",
                                        hf_rec(
                                            e,
                                            "h_key_index",
                                            e.p("xx", xx(e)),
                                            e.p("loc", loc(e)),
                                            e.p("key", e.v("k0")),
                                        ),
                                    ),
                                    push(
                                        e,
                                        e.v("relocs"),
                                        mk(
                                            e,
                                            "wreloc",
                                            e.p("at", e.fld(e.v("bytes"), "len")),
                                            e.p("kind", e.s("table")),
                                            e.p("sym", e.v("ix")),
                                        ),
                                    ),
                                    *[push(e, e.v("bytes"), e.int_of(0)) for _ in range(4)],
                                    e.mb.return_to("__kb", e.s("pushed")),
                                ),
                            ),
                            str_(e),
                        ),
                    ),
                    e.call(errs_fn(e, "add"), e.tup(e.v("__fkc"), e.v("ix__r"))),
                ),
            ),
            fail_if_any(e, e.v("__fkc")),
            e.let(
                "ref",
                e.call_m(
                    e.v("mod"),
                    "data_once",
                    e.rec(
                        e.p("id", a(e, "id")),
                        e.p("name", a(e, "name")),
                        e.p("bytes", e.v("bytes")),
                        e.p("relocs", e.v("relocs")),
                    ),
                ),
            ),
            e.ret(
                cv_of(
                    e,
                    code_none(e, loc(e)),
                    e.call(
                        e.eval_builtin("value_empty"),
                        _wglobal_t(
                            e,
                            e.v("ref"),
                            mk(e, "wt_ptr", e.p("pointee", _int_ty(e, "i32"))),
                        ),
                    ),
                )
            ),
        ),
    )
    tm.dep_type(
        e,
        x,
        "wrdep",
        "wasm function reference data dependency",
        [("name", str_(e)), ("keys", e.list_type(t(e, "wfkey")))],
        "h_fnrefdep_call",
        False,
        "webinding",
    )
    # For libraries' host code: the segment from keys made with `fn_key`/`dep_key` (all exported).
    _fn_def(
        e,
        x,
        "c_import_t",
        e.rec(e.p("module", str_(e)), e.p("name", str_(e)), e.p("ty", ty(e))),
        ty(e),
    )
    fn_impl(
        e,
        x,
        "c_import_t",
        body(
            e,
            e.ret(
                mk(
                    e,
                    "wt_import",
                    e.p("module", a(e, "module")),
                    e.p("name", a(e, "name")),
                    e.p("base", a(e, "ty")),
                )
            ),
        ),
    )
    _fn_def(
        e,
        x,
        "c_fnref_dep_keys",
        e.rec(e.p("name", str_(e)), e.p("keys", e.list_type(t(e, "wfkey")))),
        e.mb.eval_value(),
    )
    fn_impl(
        e,
        x,
        "c_fnref_dep_keys",
        body(
            e,
            e.ret(
                tm.lower_wrap(
                    e,
                    mk(
                        e,
                        "wrdep",
                        e.p("id", tm.fresh_unique(e)),
                        e.p("name", a(e, "name")),
                        e.p("keys", a(e, "keys")),
                    ),
                )
            ),
        ),
    )
    name_fail = fail_collect(e, "__fdc", e.mb.return_to("__fdn", e.opt_none(str_(e))))
    fns_fail = fail_collect(e, "__fdc", e.mb.return_label("__fdf"))
    elem_fail = fail_collect(e, "__fdc", e.mb.return_label("__fde"))
    tm.const_fn(
        e,
        x,
        "fnref_dep_b",
        "wasm.fnref_dep",
        result="wrapper",
        arg=(
            "rec",
            [("name", "str"), ("fns", ("tuple", "wrapper", e.mb.eval_value()))],
        ),
        body_=body(
            e,
            e.let("argv", a(e, "argument")),
            e.if_only(
                e.not_(cve_has(e, e.v("argv"))),
                ret_m(e, err_cve(e, loc(e), "wasm.fnref_dep: argument has no value")),
            ),
            e.let("rk", lookup(e, xx(e), cve_type(e, e.v("argv")), asp_iface(e, "record"))),
            e.if_only(
                e.not_(e.fld(e.v("rk"), "is_some")),
                ret_m(
                    e,
                    err_cve(e, loc(e), "wasm.fnref_dep: argument must be {name, fns}"),
                ),
            ),
            e.let(
                "fields",
                bim(
                    e,
                    asp_iface(e, "record"),
                    "take_fields",
                    e.fld(e.v("rk"), "value"),
                    e.rec(
                        e.p("xx", xx(e)),
                        e.p("loc", loc(e)),
                        e.p("value", cve_value(e, e.v("argv"))),
                    ),
                ),
            ),
            # the name and every function of `fns` are taken before any failure leaves: the errors of all of them
            # are the call's
            gather_let(e, "__fdc"),
            e.let(
                "name_o",
                e.mb.labeled(
                    "__fdn",
                    e.seq(
                        e.let(
                            "namecv",
                            unwrap_or(e, e.call_m(e.v("fields"), "get", e.s("name")), name_fail),
                        ),
                        e.let(
                            "nsk",
                            lookup(
                                e,
                                xx(e),
                                cve_type(e, e.v("namecv")),
                                e.mb.eval_aspect_string_const(),
                            ),
                        ),
                        e.if_only(
                            e.not_(e.fld(e.v("nsk"), "is_some")),
                            name_fail("wasm.fnref_dep: name must be a constant string"),
                        ),
                        e.mb.return_to(
                            "__fdn",
                            e.opt_some(
                                str_(e),
                                bim(
                                    e,
                                    e.mb.eval_aspect_string_const(),
                                    "get",
                                    e.fld(e.v("nsk"), "value"),
                                    cve_value(e, e.v("namecv")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("keys", e.list_new(lt(e, "wfkey"))),
            e.mb.labeled(
                "__fdf",
                e.seq(
                    e.let("fnscv", unwrap_or(e, e.call_m(e.v("fields"), "get", e.s("fns")), fns_fail)),
                    e.let("tk", tm.tuple_parts(e, xx(e), loc(e), e.v("fnscv"))),
                    e.if_only(
                        e.not_(e.fld(e.v("tk"), "is_some")),
                        fns_fail("wasm.fnref_dep: fns must be a tuple of functions (declarations)"),
                    ),
                    e.foreach(
                        e.fld(e.v("tk"), "value"),
                        "er",
                        e.mb.labeled(
                            "__fde",
                            e.seq(
                                e.let("fcv", unwrap_or(e, e.v("er"), elem_fail)),
                                e.if_only(
                                    e.not_(tm.is_wrapper(e, xx(e), cve_value(e, e.v("fcv")))),
                                    elem_fail("wasm.fnref_dep: fns must be a tuple of functions (declarations)"),
                                ),
                                push(
                                    e,
                                    e.v("keys"),
                                    unwrap_or(
                                        e,
                                        as_er(
                                            e,
                                            hf_rec(
                                                e,
                                                "h_fn_key",
                                                e.p("xx", xx(e)),
                                                e.p("loc", loc(e)),
                                                e.p("ty", tm.wrap_type(e, cve_value(e, e.v("fcv")))),
                                            ),
                                            lt(e, "wfkey"),
                                        ),
                                        elem_fail,
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            fail_gathered(e, "__fdc", fail_ret(e)),
            e.let("name", e.fld(e.v("name_o"), "value")),
            e.let(
                "dep",
                tm.lower_wrap(
                    e,
                    e.call(
                        e.lower(e.fld(e.v("wrdep"), "new")),
                        e.rec(
                            e.p("id", tm.fresh_unique(e)),
                            e.p("name", e.v("name")),
                            e.p("keys", e.v("keys")),
                        ),
                    ),
                ),
            ),
            # Lowered into the caller's stage: the wrapper in host code, the function value in a body.
            e.ret(
                ok_cve(
                    e,
                    unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), e.stage(e.lower(e.v("dep"))))),
                )
            ),
        ),
    )


def bind_types(e, out, target="wasm"):
    """The primitive types of the target bound as `target` (the wat target, or any with the same names: llvm's) as
    `t_<name>`, and the pointers `t_pv`, `t_pu8`, `t_pu32` and `t_pu64`."""
    for prim in ["i1", "i8", "i32", "i64", "u8", "u32", "u64", "f32", "f64", "void"]:
        out.append(e.let("t_" + prim, e.fld(e.v(target), prim)))
    for prim in ["void", "u8", "u32", "u64"]:
        out.append(
            e.let(
                "t_p" + ("v" if prim == "void" else prim),
                e.call(e.fld(e.v(target), "ptr"), e.v("t_" + prim)),
            )
        )


DEP_FACTORIES = [
    "func_dep",
    "func_declare",
    "func_impl",
    "alloc_dep",
    "data_dep",
    "cstr_dep",
]

DECLARATION_FNS = [
    "import_fn",
    "func_fn",
    "export_fn",
    "data_fn",
    "alloc_fn",
    "loop_fn",
    "memory_grow_fn",
    "memory_copy_fn",
    "memory_size_fn",
    "memory_fill_fn",
]


def _wglobal_t(e, ref, base):
    return mk(e, "wt_global", e.p("ref", ref), e.p("base", base))


def _gval(e, cv):
    """The global `cv` (an empty of this global type) as its wval: the symbol from the type (a function, or a data
    item whose address the assembler resolves), with the code of `cv`."""
    return cv_of(
        e,
        cve_code(e, cv),
        e.if_else(
            has(e, e.call_m(_xmod(e), "xx", e.tup()), in_(e, "base"), "wfn"),
            _wval_new(e, in_(e, "base"), "func", in_(e, "ref")),
            _wval_new(e, in_(e, "base"), "addr", in_(e, "ref")),
        ),
    )


def _khas(e, cx, typ, iface):
    """In a body under the module-level `k`: whether `typ` implements the interface `iface` (`k.<iface>_i`)."""
    return e.fld(lookup(e, cx, typ, e.fld(e.lower_v("k"), iface + "_i")), "is_some")


def _kacc(e, cx, typ, iface, method):
    """In a body under the module-level `k`: `typ`'s `iface` aspect's zero-argument `method`."""
    return e.pipe(
        e.fld(lookup(e, cx, typ, e.fld(e.lower_v("k"), iface + "_i")), "value"),
        e.fld(e.fld(e.lower_v("k"), iface + "_i"), method),
        e.tup(),
    )


def _kptr(e, pointee):
    """In a body under the module-level `k`: the pointer type to `pointee`."""
    return e.call(e.fld(e.lower_v("k"), "h_ptr"), pointee)


def _kglobal(e, ref, base):
    return tm.lower_wrap(
        e,
        e.call(
            e.fld(e.lower_v("k"), "wt_global_new"),
            e.rec(e.p("ref", ref), e.p("base", base)),
        ),
    )


def _declaration_fns(e, y):
    """The declarations as host functions (`DECLARATION_FNS`): each yields the lowering wrapper over the wasm type
    that names the symbol (or the intrinsic's type), so a declaration is a host value, and an empty of its type
    inside a wasm body."""
    mod_t = e.fld(e.v("mod_o"), "type")
    m = e.call_m(a(e, "mod"), "m", e.tup())
    tm.fn_def(
        e,
        y,
        "wasm",
        "import_fn",
        e.rec(e.p("module", str_(e)), e.p("name", str_(e)), e.p("ty", ty(e))),
        e.mb.eval_value(),
    )
    tm.fn_impl(
        e,
        y,
        "import_fn",
        body(
            e,
            e.ret(
                tm.lower_wrap(
                    e,
                    e.call(
                        e.fld(e.lower_v("k"), "wt_import_new"),
                        e.rec(
                            e.p("module", a(e, "module")),
                            e.p("name", a(e, "name")),
                            e.p("base", a(e, "ty")),
                        ),
                    ),
                )
            ),
        ),
    )
    for name, public in [("func_fn", False), ("export_fn", True)]:
        tm.fn_def(
            e,
            y,
            "wasm",
            name,
            e.rec(
                e.p("mod", mod_t),
                e.p("name", str_(e)),
                e.p("params", e.list_type(str_(e))),
                e.p("ty", ty(e)),
                e.p("body", e.mb.types_expr()),
            ),
            e.mb.eval_value(),
        )
        tm.fn_module_throws(e, name)
        tm.fn_impl(
            e,
            y,
            name,
            body(
                e,
                e.let(
                    "sym",
                    tm.module_must(
                        e,
                        e.call_m(
                            m,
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
                e.ret(_kglobal(e, e.v("sym"), a(e, "ty"))),
            ),
        )
    # `data_fn {mod, name, elem, values, relocs}`: a data segment of `elem`-sized integers (`elem` an integer or
    # pointer type), yielding its declaration; each of `relocs` makes the element at `index` the address of the data
    # declaration `decl` (`data_fn`, `alloc_fn`, `cstr`), resolved when the application is assembled.
    tm.fn_def(
        e,
        y,
        "wasm",
        "data_fn",
        e.rec(
            e.p("mod", mod_t),
            e.p("name", str_(e)),
            e.p("elem", ty(e)),
            e.p("values", e.list_type(int_t(e))),
            e.p("relocs", e.list_type(e.rec(e.p("index", int_t(e)), e.p("decl", e.mb.eval_value())))),
        ),
        e.mb.eval_value(),
    )
    cx = e.v("cx")
    tm.fn_impl(
        e,
        y,
        "data_fn",
        body(
            e,
            e.let("m", m),
            e.let("cx", e.call_m(e.v("m"), "xx", e.tup())),
            e.let("is_ptr", _khas(e, cx, a(e, "elem"), "wptr")),
            e.if_only(
                e.not_(or_b(e, e.v("is_ptr"), _khas(e, cx, a(e, "elem"), "wint"))),
                e.mb.panic(
                    e.cat(
                        e.s("wasm data elem must be an integer or pointer type, not "),
                        ty_desc(e, a(e, "elem")),
                    )
                ),
            ),
            e.let(
                "width",
                e.if_else(
                    e.v("is_ptr"),
                    e.int_of(4),
                    e.mb.operator_div(
                        e.mb.operator_add(_kacc(e, cx, a(e, "elem"), "wint", "bits"), e.int_of(7)),
                        e.int_of(8),
                    ),
                ),
            ),
            e.let(
                "min",
                e.if_else(
                    e.v("is_ptr"),
                    e.mb.as_(e.n(0), e.types_double()),
                    _kacc(e, cx, a(e, "elem"), "wint", "min"),
                ),
            ),
            e.let(
                "max",
                e.if_else(
                    e.v("is_ptr"),
                    e.mb.as_(e.n(4294967295.0), e.types_double()),
                    _kacc(e, cx, a(e, "elem"), "wint", "max"),
                ),
            ),
            e.let("acc", e.rec(e.p("bytes", e.list_new(int_t(e))))),
            e.foreach(
                a(e, "values"),
                "v",
                e.seq(
                    e.let("value", e.mb.as_(e.v("v"), e.types_double())),
                    e.mb.set(
                        e.fld(e.v("acc"), "bytes"),
                        e.call_m(
                            e.v("m"),
                            "data_push",
                            e.rec(
                                e.p("bytes", e.fld(e.v("acc"), "bytes")),
                                e.p("width", e.v("width")),
                                e.p("min", e.v("min")),
                                e.p("max", e.v("max")),
                                e.p("value", e.v("value")),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("rl", e.list_new(e.fld(e.lower_v("k"), "wreloc_t"))),
            e.foreach(
                a(e, "relocs"),
                "r0",
                e.seq(
                    e.if_only(
                        e.not_(e.eq(e.v("width"), e.int_of(4))),
                        e.mb.panic(e.s("wasm data relocation: the element type must be 4 bytes wide (an address)")),
                    ),
                    e.let("dt", tm.wrap_type(e, e.fld(e.v("r0"), "decl"))),
                    e.if_only(
                        e.not_(
                            and_b(
                                e,
                                _khas(e, cx, e.v("dt"), "wgtype_m"),
                                _khas(e, cx, _kacc(e, cx, e.v("dt"), "wgtype_m", "base"), "wptr"),
                            )
                        ),
                        e.mb.panic(e.s("wasm data relocation: decl must be a data declaration")),
                    ),
                    push(
                        e,
                        e.v("rl"),
                        e.call(
                            e.fld(e.lower_v("k"), "wreloc_new"),
                            e.rec(
                                e.p("at", e.mb.operator_mul(e.fld(e.v("r0"), "index"), e.int_of(4))),
                                e.p("kind", e.s("addr")),
                                e.p("sym", _kacc(e, cx, e.v("dt"), "wgtype_m", "ref")),
                            ),
                        ),
                    ),
                ),
            ),
            e.let(
                "ref",
                e.call_m(
                    e.v("m"),
                    "data",
                    e.rec(
                        e.p("name", a(e, "name")),
                        e.p("bytes", e.fld(e.v("acc"), "bytes")),
                        e.p("relocs", e.v("rl")),
                    ),
                ),
            ),
            e.ret(_kglobal(e, e.v("ref"), _kptr(e, a(e, "elem")))),
        ),
    )
    tm.fn_def(
        e,
        y,
        "wasm",
        "alloc_fn",
        e.rec(e.p("mod", mod_t), e.p("name", str_(e)), e.p("size", int_t(e))),
        e.mb.eval_value(),
    )
    tm.fn_impl(
        e,
        y,
        "alloc_fn",
        body(
            e,
            e.if_only(
                e.mb.operator_lt(a(e, "size"), num(e, 0)),
                e.mb.panic(e.s("wasm alloc size must be non-negative")),
            ),
            e.let(
                "ref",
                e.call_m(
                    m,
                    "alloc",
                    e.rec(e.p("name", a(e, "name")), e.p("size", a(e, "size"))),
                ),
            ),
            e.ret(_kglobal(e, e.v("ref"), _kptr(e, e.lower_v("void")))),
        ),
    )
    # The intrinsics (`loop_fn {}`, `memory_*_fn {}`): the wrapper over the intrinsic's own type, so a body iterates
    # the loop and calls the instructions through their function values.
    for name, obj in [
        ("loop_fn", "wloop_t"),
        ("memory_grow_fn", "wmem_grow"),
        ("memory_copy_fn", "wmem_copy"),
        ("memory_size_fn", "wmem_size"),
        ("memory_fill_fn", "wmem_fill"),
    ]:
        tm.fn_def(e, y, "wasm", name, e.rec(), e.mb.eval_value())
        tm.fn_impl(
            e,
            y,
            name,
            body(
                e,
                e.ret(tm.lower_wrap(e, e.call(e.fld(e.lower_v("k"), obj + "_new"), e.tup()))),
            ),
        )


def module(e):
    entries = []
    for b in range(256):
        text = chr(b) if 32 <= b < 127 and b != ord('"') and b != ord("\\") else "\\%02x" % b
        entries.append(e.p(str(b), e.s(text)))
    printable_bytes_map = e.map_new(str_(e), str_(e), *entries)
    x = []
    x.append(e.let("meta", e.import_local("meta", meta.FILE)))
    x.append(e.let("values", e.import_local("values", values.FILE)))
    # The SipHash key block and function are one dependency each for every program: identities minted here, once.
    x.append(e.let("sip_key_id", tm.fresh_unique(e)))
    x.append(e.let("sip_fn_id", tm.fresh_unique(e)))
    bind_value_aspects(e, x)
    x.append(e.let("elem_view", e.import_local("elem_view", elem_view.FILE)))
    x.append(e.let("errs", e.import_local("errs", errs.FILE)))
    x.append(e.let("srcmap", e.import_local("srcmap", srcmap.FILE)))
    for vid in ["size_id", "align_id", "hash_id", "eq_id", "zero_id", "deref_id", "view_id", "parts_id"]:
        x.append(e.let(vid, e.fld(e.v("values"), vid)))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    def_iface(
        e,
        x,
        "wint",
        e.p("bits", int_t(e)),
        e.p("signed", bool_t(e)),
        e.p("min", e.types_double()),
        e.p("max", e.types_double()),
    )
    def_iface(e, x, "wfloat", e.p("bits", int_t(e)))
    def_iface(
        e,
        x,
        "wptr",
        e.p("pointee", ty(e)),
        (
            "at_place",
            e.rec(e.p("xx", xx_t(e)), e.p("loc", loc_t(e)), e.p("value", cve_t(e)), e.p("key", cve_t(e))),
            e.call(e.mb.types_eresult(), cve_t(e)),
        ),
    )
    def_iface(e, x, "wvoid")
    def_iface(e, x, "wunit_m")
    def_iface(e, x, "wloop_m")
    def_iface(e, x, "wmem_grow_m")
    def_iface(e, x, "wmem_copy_m")
    def_iface(e, x, "wmem_size_m")
    def_iface(e, x, "wmem_fill_m")
    def_iface(e, x, "wtrap_m")
    def_iface(e, x, "wgtype_m", e.p("ref", str_(e)), e.p("base", ty(e)))
    def_iface(e, x, "wfn", e.p("params", e.list_type(ty(e))), e.p("ret", ty(e)))
    def_iface(e, x, "wfnref", e.p("fn", ty(e)))
    # A declared record (`record_declare`) has an identity and a name, and no fields until `record_impl`; an
    # anonymous composite is its shape.
    def_obj(
        e,
        x,
        "wtname",
        "wasm composite name",
        e.rec(e.p("id", tm.unique_t(e)), e.p("name", str_(e))),
    )
    def_iface(
        e,
        x,
        "wtuple",
        e.p("elems", e.list_type(ty(e))),
        e.p("keys", e.list_type(e.mb.types_constkey())),
        e.p("held", _held_t(e)),
        e.p("named", e.call(e.mb.types_option(), t(e, "wtname"))),
    )
    accessor(e, x, "wtname", "id", tm.unique_t(e))
    accessor(e, x, "wtname", "name", str_(e))

    x.append(e.let("wsrc_u", e.call_m0(e.v("d"), "union")))
    for tag in ["local", "slot", "konst", "func", "addr", "tbl"]:
        x.append(
            e.let(
                "ws_" + tag,
                e.call_m(
                    e.v("wsrc_u"),
                    "variant",
                    e.rec(e.p("tag", e.s(tag)), e.p("type_ref", str_(e))),
                ),
            )
        )
    x.append(
        e.let(
            "ws_mem",
            e.call_m(
                e.v("wsrc_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("mem")),
                    e.p("type_ref", e.rec(e.p("addr", str_(e)), e.p("offset", int_t(e)))),
                ),
            ),
        )
    )
    def_obj(
        e,
        x,
        "wval",
        "wasm value",
        e.rec(e.p("ty", ty(e)), e.p("source", t(e, "wsrc_u"))),
    )
    # A tuple value is its components in order (wasm multi-value); each component is itself a value.
    x.append(
        e.let(
            "ws_multi",
            e.call_m(
                e.v("wsrc_u"),
                "variant",
                e.rec(e.p("tag", e.s("multi")), e.p("type_ref", e.list_type(t(e, "wval")))),
            ),
        )
    )
    # A composite literal is its components (code values, each with the code that makes it) until it is used
    # whole: materializing it runs them in order and yields the multi-value.
    x.append(
        e.let(
            "ws_comps",
            e.call_m(
                e.v("wsrc_u"),
                "variant",
                e.rec(e.p("tag", e.s("comps")), e.p("type_ref", e.list_type(cve_t(e)))),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("wval"),
            e.fld(e.v("values"), "retag"),
            e.p(
                "retag",
                mk(e, "wval", e.p("ty", e.v("arg")), e.p("source", in_(e, "source"))),
            ),
        )
    )
    # A relocation in a data item: the 4 bytes at `at` take the address of the data item `sym` (`addr`) or the
    # table index of the function symbol `sym` (`table`) when the application is assembled.
    def_obj(
        e,
        x,
        "wreloc",
        "wasm relocation",
        e.rec(e.p("at", int_t(e)), e.p("kind", str_(e)), e.p("sym", str_(e))),
    )
    for fld, fty in [("at", int_t(e)), ("kind", str_(e)), ("sym", str_(e))]:
        accessor(e, x, "wreloc", fld, fty)
    # A data item: a segment (its bytes) or a zeroed block (no bytes, a size), placed at assembly (`align`).
    def_obj(
        e,
        x,
        "wdata",
        "wasm data segment",
        e.rec(
            e.p("name", str_(e)),
            e.p("bytes", e.list_type(int_t(e))),
            e.p("size", int_t(e)),
            e.p("align", int_t(e)),
            e.p("relocs", e.list_type(t(e, "wreloc"))),
        ),
    )
    def_obj(
        e,
        x,
        "wlocal",
        "wasm function local",
        e.rec(e.p("name", str_(e)), e.p("ty", ty(e)), e.p("param", bool_t(e))),
    )
    def_obj(
        e,
        x,
        "wlabel",
        "wasm label",
        e.rec(e.p("key", e.types_jump_key()), e.p("name", str_(e))),
    )
    def_obj(
        e,
        x,
        "wblock",
        "wasm block opening",
        e.rec(e.p("at", int_t(e)), e.p("name", str_(e))),
    )

    x.append(e.let("wdep_u", e.call_m0(e.v("d"), "union")))
    x.append(
        e.let(
            "wd_import",
            e.call_m(
                e.v("wdep_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("import")),
                    e.p(
                        "type_ref",
                        e.rec(
                            e.p("module", str_(e)),
                            e.p("name", str_(e)),
                            e.p("ty", ty(e)),
                        ),
                    ),
                ),
            ),
        )
    )
    def_obj(e, x, "wdep", "wasm dependency", e.rec(e.p("k", t(e, "wdep_u"))))
    x.append(e.let("wmeta_u", e.call_m0(e.v("d"), "union")))
    x.append(
        e.let(
            "wm_dep",
            e.call_m(
                e.v("wmeta_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("dep")),
                    e.p("type_ref", e.rec(e.p("dep", t(e, "wdep")))),
                ),
            ),
        )
    )
    x.append(
        e.let(
            "wm_other",
            e.call_m(
                e.v("wmeta_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("other")),
                    e.p("type_ref", e.fld(e.v("meta"), "other_t")),
                ),
            ),
        )
    )
    def_obj(e, x, "wmeta", "wasm metadata", e.rec(e.p("k", t(e, "wmeta_u"))))

    x.append(e.let("winst_u", e.call_m0(e.v("d"), "union")))
    for v in [["label", "name"], ["br", "name"], ["loop", "name"]]:
        x.append(
            e.let(
                "wi_" + v[0],
                e.call_m(
                    e.v("winst_u"),
                    "variant",
                    e.rec(
                        e.p("tag", e.s(v[0])),
                        e.p("type_ref", e.rec(e.p(v[1], str_(e)))),
                    ),
                ),
            )
        )
    x.append(
        e.let(
            "wi_if",
            e.call_m(
                e.v("winst_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("if")),
                    e.p(
                        "type_ref",
                        e.rec(
                            e.p("cond", _wval_t(e)),
                            e.p("ty", e.call(e.mb.types_option(), ty(e))),
                        ),
                    ),
                ),
            ),
        )
    )
    x.append(
        e.let(
            "wi_push",
            e.call_m(
                e.v("winst_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("push")),
                    e.p("type_ref", e.rec(e.p("val", _wval_t(e)))),
                ),
            ),
        )
    )
    x.append(
        e.let(
            "wi_setl",
            e.call_m(
                e.v("winst_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("setl")),
                    e.p("type_ref", e.rec(e.p("name", str_(e)))),
                ),
            ),
        )
    )
    x.append(
        e.let(
            "wi_meta",
            e.call_m(
                e.v("winst_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("meta")),
                    e.p("type_ref", e.rec(e.p("meta", t(e, "wmeta")))),
                ),
            ),
        )
    )
    for tag in ["else", "end", "trap"]:
        x.append(
            e.let(
                "wi_" + tag,
                e.call_m(
                    e.v("winst_u"),
                    "variant",
                    e.rec(e.p("tag", e.s(tag)), e.p("type_ref", e.tup())),
                ),
            )
        )
    for tag in ["binop", "cmp"]:
        x.append(
            e.let(
                "wi_" + tag,
                e.call_m(
                    e.v("winst_u"),
                    "variant",
                    e.rec(
                        e.p("tag", e.s(tag)),
                        e.p(
                            "type_ref",
                            e.rec(
                                e.p("res", str_(e)),
                                e.p("op", str_(e)),
                                e.p("a", _wval_t(e)),
                                e.p("b", _wval_t(e)),
                            ),
                        ),
                    ),
                ),
            )
        )
    for tag in ["unop", "conv"]:
        x.append(
            e.let(
                "wi_" + tag,
                e.call_m(
                    e.v("winst_u"),
                    "variant",
                    e.rec(
                        e.p("tag", e.s(tag)),
                        e.p(
                            "type_ref",
                            e.rec(
                                e.p("res", str_(e)),
                                e.p("op", str_(e)),
                                e.p("a", _wval_t(e)),
                            ),
                        ),
                    ),
                ),
            )
        )
    x.append(
        e.let(
            "wi_mgrow",
            e.call_m(
                e.v("winst_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("mgrow")),
                    e.p("type_ref", e.rec(e.p("res", str_(e)), e.p("a", _wval_t(e)))),
                ),
            ),
        )
    )
    x.append(
        e.let(
            "wi_msize",
            e.call_m(
                e.v("winst_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("msize")),
                    e.p("type_ref", e.rec(e.p("res", str_(e)))),
                ),
            ),
        )
    )
    x.append(
        e.let(
            "wi_mcopy",
            e.call_m(
                e.v("winst_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("mcopy")),
                    e.p(
                        "type_ref",
                        e.rec(
                            e.p("dst", _wval_t(e)),
                            e.p("src", _wval_t(e)),
                            e.p("n", _wval_t(e)),
                        ),
                    ),
                ),
            ),
        )
    )
    x.append(
        e.let(
            "wi_mfill",
            e.call_m(
                e.v("winst_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("mfill")),
                    e.p(
                        "type_ref",
                        e.rec(
                            e.p("dst", _wval_t(e)),
                            e.p("val", _wval_t(e)),
                            e.p("n", _wval_t(e)),
                        ),
                    ),
                ),
            ),
        )
    )
    x.append(
        e.let(
            "wi_load",
            e.call_m(
                e.v("winst_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("load")),
                    e.p(
                        "type_ref",
                        e.rec(e.p("res", str_(e)), e.p("ty", ty(e)), e.p("name", str_(e))),
                    ),
                ),
            ),
        )
    )
    x.append(
        e.let(
            "wi_mload",
            e.call_m(
                e.v("winst_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("mload")),
                    e.p(
                        "type_ref",
                        e.rec(
                            e.p("res", str_(e)),
                            e.p("ty", ty(e)),
                            e.p("addr", _wval_t(e)),
                            e.p("offset", int_t(e)),
                        ),
                    ),
                ),
            ),
        )
    )
    x.append(
        e.let(
            "wi_store",
            e.call_m(
                e.v("winst_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("store")),
                    e.p("type_ref", e.rec(e.p("val", _wval_t(e)), e.p("name", str_(e)))),
                ),
            ),
        )
    )
    x.append(
        e.let(
            "wi_mstore",
            e.call_m(
                e.v("winst_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("mstore")),
                    e.p(
                        "type_ref",
                        e.rec(
                            e.p("val", _wval_t(e)),
                            e.p("ty", ty(e)),
                            e.p("addr", str_(e)),
                            e.p("offset", int_t(e)),
                        ),
                    ),
                ),
            ),
        )
    )
    x.append(
        e.let(
            "wi_call",
            e.call_m(
                e.v("winst_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("call")),
                    e.p(
                        "type_ref",
                        e.rec(
                            e.p("res", e.list_type(str_(e))),
                            e.p("fn", _wval_t(e)),
                            e.p("args", e.list_type(_wval_t(e))),
                        ),
                    ),
                ),
            ),
        )
    )
    x.append(
        e.let(
            "wi_call_indirect",
            e.call_m(
                e.v("winst_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("call_indirect")),
                    e.p(
                        "type_ref",
                        e.rec(
                            e.p("res", e.list_type(str_(e))),
                            e.p("sig", str_(e)),
                            e.p("index", _wval_t(e)),
                            e.p("args", e.list_type(_wval_t(e))),
                        ),
                    ),
                ),
            ),
        )
    )
    x.append(
        e.let(
            "wi_ret",
            e.call_m(
                e.v("winst_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("ret")),
                    e.p(
                        "type_ref",
                        e.rec(e.p("val", e.call(e.mb.types_option(), _wval_t(e)))),
                    ),
                ),
            ),
        )
    )

    def_obj(
        e,
        x,
        "winst",
        "wasm instruction",
        e.rec(e.p("k", t(e, "winst_u")), e.p("loc", _loc_opt_t(e))),
    )
    def_iface(e, x, "winst_m")
    def_iface(e, x, "wmod_m")
    def_iface(e, x, "wlabel_m")
    def_iface(e, x, "wlocal_m")
    def_iface(e, x, "wdata_m")
    def_iface(e, x, "wblock_m")
    def_obj(e, x, "wcode", "wasm code", e.rec(e.p("insts", _insts_t(e))))
    x.append(e.impl_interface(e.v("wcode"), e.mb.builtin("eval", "code_dyn")))
    method(e, x, "wcode", "insts", e.tup(), _insts_t(e), in_(e, "insts"))

    # A function dependency's cell: made when the dependency is declared, holding its unit (a `wfunc`, as an
    # `eval.value`) once its body is compiled, or the body's compile errors; a body calling the dependency records
    # the cell, so a dependency declared before it is implemented (mutual recursion) is found by the assembler.
    tm.dep_cell(e, x, "wcell", "wasm dependency cell")
    tm.def_record(e, x, "wdepuse", "wasm dependency use", [("cell", tm.t(e, "wcell")), ("loc", tm.loc_t(e))])
    # A compiled function (a unit): its signature text, instruction records, its own locals, frame size and frame
    # pointer, with `needs` (a `wneeds`, as an `eval.value`) from the builder it was compiled in.
    tm.def_record(
        e,
        x,
        "wfunc",
        "wasm function",
        [
            ("sym", str_(e)),
            ("name", str_(e)),
            ("public", bool_t(e)),
            ("sig", e.list_type(str_(e))),
            *_rendered_fields(e),
            ("loc", loc_t(e)),
            ("needs", e.mb.eval_value()),
        ],
    )
    # What a unit needs, shared with its builder's lists: data items, imports, the builder's units, the dependency
    # cells it uses, and whether it uses the shadow stack. Plain data: a dependency exports it with its unit.
    def_obj(
        e,
        x,
        "wneeds",
        "wasm needs",
        e.rec(
            e.p("id", tm.unique_t(e)),
            e.p("data", e.list_type(t(e, "wdata"))),
            e.p("meta", e.list_type(t(e, "wmeta"))),
            e.p("funcs", e.list_type(t(e, "wfunc"))),
            e.p("uses", e.list_type(t(e, "wdepuse"))),
            e.p("stack", bool_t(e)),
        ),
    )
    for fld, fty in [
        ("id", tm.unique_t(e)),
        ("data", e.list_type(t(e, "wdata"))),
        ("meta", e.list_type(t(e, "wmeta"))),
        ("funcs", e.list_type(t(e, "wfunc"))),
        ("uses", e.list_type(t(e, "wdepuse"))),
        ("stack", bool_t(e)),
    ]:
        accessor(e, x, "wneeds", fld, fty)
    # `wneeds.gather`: the needs closure (tm.needs_gather); a dependency used but never implemented fails it.
    tm.needs_gather(e, x, "wneeds", "wfunc", "wasm")
    # A `wmod` is a function builder (what a function body compiles into: its counters, locals, labels, frame, and
    # the items it needs) and, for the one made by `wasm.new()`, the assembler of the application: `render` collects
    # the units reachable from its `funcs` through their needs, lays the data out once and renders them.
    def_obj(
        e,
        x,
        "wmod",
        "wasm module",
        e.rec(
            e.p("id", tm.unique_t(e)),
            e.p("n", int_t(e)),
            e.p("xx", e.call(e.mb.types_option(), e.types_expr_context())),
            e.p("meta", e.list_type(t(e, "wmeta"))),
            e.p("dep_keys", e.list_type(str_(e))),
            e.p("data", e.list_type(t(e, "wdata"))),
            e.p("funcs", e.list_type(t(e, "wfunc"))),
            e.p("uses", e.list_type(t(e, "wdepuse"))),
            # the SipHash function's cell (identities minted once, with this module), compiled when this module did
            e.p("sip_cell", t(e, "wcell")),
            # Whether a frame in this builder needs the shadow stack.
            e.p("uses_stack", bool_t(e)),
            # The assembler's: the data layout (`addrs` by item name, `data_end` past it), the function table (a
            # symbol's index is its position: `tbl` sources and relocations), the shadow stack region's address.
            e.p("addrs", e.map_type(str_(e), e.mb.types_int_box())),
            e.p("data_end", int_t(e)),
            e.p("table", e.list_type(str_(e))),
            e.p("labels", e.list_type(t(e, "wlabel"))),
            # The locals carrying a block's result into its landing, by the landing's label (`exit`/`land`).
            e.p("exit_slots", e.map_type(str_(e), _wval_t(e))),
            e.p("locals", e.list_type(t(e, "wlocal"))),
            # The frame table behind the `;;@ frames.json:<frame + 1>:0` annotations of the rendered text.
            e.p("frames", e.fld(e.v("srcmap"), "table_t")),
            # The size of the function being compiled's stack frame so far, the local holding its frame pointer (none
            # until a frame first needs it) and the shadow stack region's address (none until a frame first needs it).
            e.p("frame", int_t(e)),
            e.p("fp", _opt_str_t(e)),
            e.p("stack", _opt_int_t(e)),
        ),
    )
    # `fret`: the declared result type of the function whose body is compiled with it (none for module code).
    def_obj(
        e,
        x,
        "wtarget",
        "wasm target",
        e.rec(
            e.p("mod", _wmod_t(e)),
            e.p("fret", e.call(e.mb.types_option(), e.mb.eval_type())),
        ),
    )
    def_obj(e, x, "wirctx", "wasm type rendering context", e.rec(e.p("xx", xx_t(e))))
    x.append(e.let("wtype", e.call_m0(e.v("d"), "interface")))
    x.append(e.interface_impl(e.v("wtype"), True))
    x.append(e.let("wtype_id", e.call_m0(e.v("wtype"), "aspect_id")))
    x.append(
        e.call_m(
            e.v("wtype"),
            "func",
            e.rec(
                e.p("name", e.s("ir")),
                e.p("arg", t(e, "wirctx")),
                e.p("ret", e.option_type_some(str_(e))),
            ),
        )
    )
    x.append(
        e.call_m(
            e.v("wtype"),
            "func",
            e.rec(
                e.p("name", e.s("ssa")),
                e.p("arg", e.tup()),
                e.p("ret", e.option_type_some(ty(e))),
            ),
        )
    )
    # The memory instructions reading and writing a value of the type (a wint by its width and sign, a wfloat by its
    # width, a pointer and a function reference as i32; a type with no memory representation panics).
    for mem in ["load", "store"]:
        x.append(
            e.call_m(
                e.v("wtype"),
                "func",
                e.rec(
                    e.p("name", e.s(mem)),
                    e.p("arg", t(e, "wirctx")),
                    e.p("ret", e.option_type_some(str_(e))),
                ),
            )
        )
    def_obj(
        e,
        x,
        "wbinding",
        "wasm binding",
        e.rec(e.p("ty", ty(e)), e.p("slot", _wval_t(e))),
    )
    tm.composite_binding(e, x, "w", lambda ty_, uses: _wval_comps(e, ty_, uses))
    # A parameter's slot, handed to the parameter type's `initial_bind` to make the binding over it.
    def_obj(
        e,
        x,
        "wparam",
        "wasm slot",
        e.rec(e.p("ty", ty(e)), e.p("slots", e.list_type(str_(e)))),
    )
    x.append(
        e.impl_interface(
            e.v("wparam"),
            e.fld(e.v("values"), "retag_slot"),
            e.p(
                "retag_slot",
                mk(e, "wparam", e.p("ty", e.v("arg")), e.p("slots", in_(e, "slots"))),
            ),
        )
    )
    x.append(e.impl_interface(e.v("wparam"), e.mb.eval_binding_slot()))
    def_obj(e, x, "wbinding_none", "wasm empty binding", e.tup())
    def_obj(e, x, "wunit", "wasm unit", e.tup())
    def_obj(e, x, "wloop_t", "wasm loop", e.tup())
    def_obj(e, x, "wmem_grow", "wasm memory.grow", e.tup())
    def_obj(e, x, "wmem_copy", "wasm memory.copy", e.tup())
    def_obj(e, x, "wmem_size", "wasm memory.size", e.tup())
    def_obj(e, x, "wmem_fill", "wasm memory.fill", e.tup())
    def_obj(e, x, "wtrap", "wasm unreachable", e.tup())
    def_obj(
        e,
        x,
        "wt_int",
        "wasm int type",
        e.rec(
            e.p("bits", int_t(e)),
            e.p("signed", bool_t(e)),
            e.p("min", e.types_double()),
            e.p("max", e.types_double()),
        ),
    )
    def_obj(e, x, "wt_float", "wasm float type", e.rec(e.p("bits", int_t(e))))
    def_obj(e, x, "wt_ptr", "wasm pointer type", e.rec(e.p("pointee", ty(e))))
    def_obj(
        e,
        x,
        "wt_fn",
        "wasm function type",
        e.rec(e.p("params", e.list_type(ty(e))), e.p("ret", ty(e))),
    )
    def_obj(e, x, "wt_fnref", "wasm function reference type", e.rec(e.p("fn", ty(e))))
    def_obj(e, x, "wt_void", "wasm void type", e.tup())
    def_obj(
        e,
        x,
        "wt_tuple",
        "wasm composite type",
        e.rec(
            e.p("elems", e.list_type(ty(e))),
            e.p("keys", e.list_type(e.mb.types_constkey())),
            e.p("held", _held_t(e)),
            e.p("named", e.call(e.mb.types_option(), t(e, "wtname"))),
            e.p("impl", bool_t(e)),
        ),
    )
    def_obj(
        e,
        x,
        "wt_global",
        "wasm global type",
        e.rec(e.p("ref", str_(e)), e.p("base", ty(e))),
    )
    def_obj(
        e,
        x,
        "wt_import",
        "wasm import type",
        e.rec(e.p("module", str_(e)), e.p("name", str_(e)), e.p("base", ty(e))),
    )
    def_iface(
        e,
        x,
        "wimport_m",
        e.p("module", str_(e)),
        e.p("name", str_(e)),
        e.p("base", ty(e)),
    )

    _fn_def(e, x, "h_ir", e.rec(e.p("xx", xx_t(e)), e.p("ty", ty(e))), str_(e))
    fn_impl(
        e,
        x,
        "h_ir",
        body(
            e,
            e.let("lk", lookup(e, xx(e), a(e, "ty"), lt(e, "wtype"))),
            e.if_only(
                e.not_(e.fld(e.v("lk"), "is_some")),
                e.mb.panic(
                    e.cat(
                        e.s("wasm: not a wasm type: "),
                        bim0(e, e.mb.eval_type(), "desc", a(e, "ty")),
                    )
                ),
            ),
            e.ret(
                bim(
                    e,
                    lt(e, "wtype"),
                    "ir",
                    e.fld(e.v("lk"), "value"),
                    mk(e, "wirctx", e.p("xx", xx(e))),
                )
            ),
        ),
    )
    _fn_def(e, x, "h_insts", code_t(e), _insts_t(e))
    _fn_def(e, x, "h_code", _insts_t(e), code_t(e))
    x.append(e.let("h_append_b", e.def_func(e.v("d"), "wasm.h_append")))
    x.append(e.let("h_append", e.fld(e.v("h_append_b"), "func")))
    e.fn_sigs["h_append"] = [
        e.rec(e.p("out", _insts_t(e)), e.p("code", code_t(e))),
        e.option_type_none(),
        e.option_type_none(),
    ]
    _fn_def(
        e,
        x,
        "h_is_wasm",
        e.rec(e.p("xx", xx_t(e)), e.p("cv", cve_t(e))),
        e.mb.types_bool(),
    )
    _fn_def(
        e,
        x,
        "h_ssa",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _wmod_t(e)),
            e.p("cv", cve_t(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_ssa")
    _fn_def(
        e,
        x,
        "h_mat",
        e.rec(e.p("loc", loc_t(e)), e.p("mod", _wmod_t(e)), e.p("cv", cve_t(e))),
        cve_t(e),
    )
    _fn_def(e, x, "h_settle", e.rec(e.p("xx", xx_t(e)), e.p("loc", loc_t(e)), e.p("cv", cve_t(e))), cve_t(e))
    _fn_def(e, x, "h_view", e.rec(e.p("xx", xx_t(e)), e.p("loc", loc_t(e)), e.p("cv", cve_t(e))), cve_t(e))
    fn_fails(e, "h_view")
    fn_fails(e, "h_settle")
    _fn_def(
        e,
        x,
        "h_operand",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _wmod_t(e)),
            e.p("ty", ty(e)),
            e.p("cv", cve_t(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_operand")
    _fn_def(
        e,
        x,
        "h_is_unit",
        e.rec(e.p("xx", xx_t(e)), e.p("cv", cve_t(e))),
        e.mb.types_bool(),
    )
    _fn_def(
        e,
        x,
        "h_set",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _wmod_t(e)),
            e.p("ty", ty(e)),
            e.p("self", cve_t(e)),
            e.p("value", cve_t(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_set")
    _fn_def(
        e,
        x,
        "h_binop",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _wmod_t(e)),
            e.p("ty", ty(e)),
            e.p("op", str_(e)),
            e.p("a", cve_t(e)),
            e.p("b", cve_t(e)),
            e.p("res", ty(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_binop")
    _fn_def(
        e,
        x,
        "h_cmp",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _wmod_t(e)),
            e.p("ty", ty(e)),
            e.p("op", str_(e)),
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
            e.p("mod", _wmod_t(e)),
            e.p("ty", ty(e)),
            e.p("op", str_(e)),
            e.p("a", cve_t(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_unop")
    _fn_def(
        e,
        x,
        "h_store_new",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _wmod_t(e)),
            e.p("cv", cve_t(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_store_new")
    _fn_def(e, x, "h_fresh_val", e.rec(e.p("mod", _wmod_t(e)), e.p("ty", ty(e))), _wval_t(e))
    _fn_def(
        e,
        x,
        "h_mem_val",
        e.rec(
            e.p("mod", _wmod_t(e)),
            e.p("ty", ty(e)),
            e.p("addr", str_(e)),
            e.p("offset", int_t(e)),
        ),
        _wval_t(e),
    )
    fn_impl(
        e,
        x,
        "h_mem_val",
        body(
            e,
            e.ret(
                e.if_else(
                    has(e, e.call_m(a(e, "mod"), "xx", e.tup()), a(e, "ty"), "wtuple"),
                    e.seq(
                        e.let("parts", e.list_new(lt(e, "wval"))),
                        e.let("off", e.rec(e.p("v", a(e, "offset")))),
                        e.foreach(
                            acc(
                                e,
                                e.call_m(a(e, "mod"), "xx", e.tup()),
                                a(e, "ty"),
                                "wtuple",
                                "elems",
                            ),
                            "et",
                            e.seq(
                                e.mb.set(
                                    e.fld(e.v("off"), "v"),
                                    tm.round_up(
                                        e,
                                        e.fld(e.v("off"), "v"),
                                        e.call_m(a(e, "mod"), "align", e.v("et")),
                                    ),
                                ),
                                push(
                                    e,
                                    e.v("parts"),
                                    _mem_val(
                                        e,
                                        a(e, "mod"),
                                        e.v("et"),
                                        a(e, "addr"),
                                        e.fld(e.v("off"), "v"),
                                    ),
                                ),
                                e.mb.set(
                                    e.fld(e.v("off"), "v"),
                                    e.mb.operator_add(
                                        e.fld(e.v("off"), "v"),
                                        e.call_m(a(e, "mod"), "width", e.v("et")),
                                    ),
                                ),
                            ),
                        ),
                        e.ret(_wval_multi(e, a(e, "ty"), e.v("parts"))),
                    ),
                    mk(
                        e,
                        "wval",
                        e.p("ty", a(e, "ty")),
                        e.p(
                            "source",
                            e.call(
                                e.lower_v("ws_mem"),
                                e.rec(
                                    e.p("addr", a(e, "addr")),
                                    e.p("offset", a(e, "offset")),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    _fn_def(e, x, "h_slot_val", e.rec(e.p("mod", _wmod_t(e)), e.p("ty", ty(e))), _wval_t(e))
    _composite_defs(e, x)
    _fn_def(
        e,
        x,
        "h_flat_types",
        e.rec(e.p("xx", xx_t(e)), e.p("ty", ty(e))),
        e.list_type(ty(e)),
    )
    _fn_def(e, x, "h_names", _wval_t(e), e.list_type(str_(e)))
    tm.flat_defs(e, x, FLAT)
    _fn_def(
        e,
        x,
        "h_slots_val",
        e.rec(e.p("xx", xx_t(e)), e.p("ty", ty(e)), e.p("slots", e.list_type(str_(e)))),
        _wval_t(e),
    )
    x.append(e.let("h_store_to_b", e.def_func(e.v("d"), "wasm.h_store_to")))
    x.append(e.let("h_store_to", e.fld(e.v("h_store_to_b"), "func")))
    e.fn_sigs["h_store_to"] = [
        e.rec(
            e.p("loc", loc_t(e)),
            e.p("out", _insts_t(e)),
            e.p("val", _wval_t(e)),
            e.p("target", _wval_t(e)),
        ),
        e.option_type_none(),
        e.option_type_none(),
    ]
    x.append(e.let("h_setl_val_b", e.def_func(e.v("d"), "wasm.h_setl_val")))
    x.append(e.let("h_setl_val", e.fld(e.v("h_setl_val_b"), "func")))
    e.fn_sigs["h_setl_val"] = [
        e.rec(e.p("loc", loc_t(e)), e.p("out", _insts_t(e)), e.p("target", _wval_t(e))),
        e.option_type_none(),
        e.option_type_none(),
    ]
    _fn_def(
        e,
        x,
        "h_conv",
        e.rec(
            e.p("loc", loc_t(e)),
            e.p("mod", _wmod_t(e)),
            e.p("op", str_(e)),
            e.p("a", cve_t(e)),
            e.p("to", ty(e)),
        ),
        cve_t(e),
    )
    _fn_def(
        e,
        x,
        "h_retag",
        e.rec(
            e.p("loc", loc_t(e)),
            e.p("mod", _wmod_t(e)),
            e.p("cv", cve_t(e)),
            e.p("ty", ty(e)),
        ),
        cve_t(e),
    )
    _fn_def(
        e,
        x,
        "h_narrow",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _wmod_t(e)),
            e.p("cv", cve_t(e)),
            e.p("to", ty(e)),
        ),
        cve_t(e),
    )
    _fn_def(
        e,
        x,
        "h_literal",
        e.rec(e.p("loc", loc_t(e)), e.p("ty", ty(e)), e.p("text", str_(e))),
        cve_t(e),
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
                    e.p("none", _insts_new(e)),
                    e.p(
                        "target",
                        e.match_er(
                            e.call_m(e.v("c"), "cast", lt(e, "wcode")),
                            "r",
                            e.call_m(e.v("r"), "insts", e.tup()),
                            e.mb.panic(e.s("wasm: code belongs to another target")),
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
            e.ret(e.mb.as_(mk_arg(e, "wcode", e.rec(e.p("insts", e.v("arg")))), code_t(e))),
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
        "h_is_wasm",
        body(
            e,
            e.ret(
                e.if_else(
                    cve_has(e, a(e, "cv")),
                    has(e, xx(e), cve_type(e, a(e, "cv")), "wtype"),
                    e.b(False),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_ssa",
        body(
            e,
            e.if_only(
                e.not_(cve_has(e, a(e, "cv"))),
                fail_err(e, loc(e), "expression has no value"),
            ),
            e.let(
                "scv",
                hf_rec(e, "h_settle", e.p("xx", xx(e)), e.p("loc", loc(e)), e.p("cv", a(e, "cv"))),
            ),
            e.if_only(
                has(e, xx(e), cve_type(e, e.v("scv")), "wgtype_m"),
                ret_m(
                    e,
                    hf_rec(
                        e,
                        "h_ssa",
                        e.p("xx", xx(e)),
                        e.p("loc", loc(e)),
                        e.p("mod", a(e, "mod")),
                        e.p(
                            "cv",
                            must_ok(
                                e,
                                cast_value(
                                    e,
                                    xx(e),
                                    loc(e),
                                    acc(
                                        e,
                                        xx(e),
                                        cve_type(e, e.v("scv")),
                                        "wgtype_m",
                                        "base",
                                    ),
                                    e.v("scv"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("lk", lookup(e, xx(e), cve_type(e, e.v("scv")), lt(e, "wtype"))),
            e.if_only(
                e.not_(e.fld(e.v("lk"), "is_some")),
                fail_err(e, loc(e), "not a wasm value"),
            ),
            e.let("st", im0(e, "wtype", "ssa", e.fld(e.v("lk"), "value"))),
            # The value viewed as its ssa type: the target's own view, not a conversion (an owned value refuses to be
            # cast to its pointer, and keeps its ownership here: it comes back typed as itself).
            e.let("c", retag_values(e, e.v("scv"), e.v("st"))),
            # The materialized value keeps the value's own type (a handle over the ssa type comes back a handle),
            # less the slot wrappers of the bindings it was read through.
            e.let(
                "mv",
                hf_rec(
                    e,
                    "h_mat",
                    e.p("loc", loc(e)),
                    e.p("mod", a(e, "mod")),
                    e.p("cv", e.v("c")),
                ),
            ),
            e.ret(
                retag_values(
                    e,
                    e.v("mv"),
                    cve_type(e, a(e, "cv")),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_is_unit",
        body(
            e,
            e.if_only(e.not_(cve_has(e, a(e, "cv"))), ret_m(e, dfalse(e))),
            e.if_only(
                has(e, xx(e), cve_type(e, a(e, "cv")), "wunit_m"),
                ret_m(e, e.not_(dfalse(e))),
            ),
            e.let("tk", tm.tuple_types(e, xx(e), cve_type(e, a(e, "cv")))),
            e.if_only(e.not_(e.fld(e.v("tk"), "is_some")), ret_m(e, dfalse(e))),
            e.let("n", e.rec(e.p("v", e.int_of(0)))),
            e.foreach(
                e.fld(e.v("tk"), "value"),
                "_",
                e.incr(e.fld(e.v("n"), "v")),
            ),
            e.ret(e.eq(e.fld(e.v("n"), "v"), num(e, 0))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_mat",
        body(
            e,
            e.let("lv", _wval_of(e, a(e, "cv"))),
            # A composite literal: its components materialized in order (their code first), then the multi-value.
            e.match_of(
                e.call_m(e.v("lv"), "source", e.tup()),
                "s",
                e.seq(),
                e.p(
                    "comps",
                    e.seq(
                        e.let("out", _insts_new(e)),
                        append_code(e, e.v("out"), cve_code(e, a(e, "cv"))),
                        e.let("parts", e.list_new(lt(e, "wval"))),
                        e.foreach(
                            e.v("s"),
                            "pc",
                            e.seq(
                                e.let(
                                    "pm",
                                    hf_rec(
                                        e,
                                        "h_mat",
                                        e.p("loc", loc(e)),
                                        e.p("mod", a(e, "mod")),
                                        e.p("cv", e.v("pc")),
                                    ),
                                ),
                                append_code(e, e.v("out"), cve_code(e, e.v("pm"))),
                                push(e, e.v("parts"), _wval_of(e, e.v("pm"))),
                            ),
                        ),
                        ret_m(
                            e,
                            cv_of(
                                e,
                                _code_of(e, e.v("out")),
                                _wval_multi(e, _wv_ty(e, e.v("lv")), e.v("parts")),
                            ),
                        ),
                    ),
                ),
            ),
            # A tuple is materialized component by component.
            e.match_of(
                e.call_m(e.v("lv"), "source", e.tup()),
                "s",
                e.seq(),
                e.p(
                    "multi",
                    e.seq(
                        e.let("out", _insts_new(e)),
                        append_code(e, e.v("out"), cve_code(e, a(e, "cv"))),
                        e.let("parts", e.list_new(lt(e, "wval"))),
                        e.foreach(
                            e.v("s"),
                            "q",
                            e.seq(
                                e.let(
                                    "qm",
                                    hf_rec(
                                        e,
                                        "h_mat",
                                        e.p("loc", loc(e)),
                                        e.p("mod", a(e, "mod")),
                                        e.p(
                                            "cv",
                                            cv_of(e, _code_of(e, _insts_new(e)), e.v("q")),
                                        ),
                                    ),
                                ),
                                append_code(e, e.v("out"), cve_code(e, e.v("qm"))),
                                push(e, e.v("parts"), _wval_of(e, e.v("qm"))),
                            ),
                        ),
                        ret_m(
                            e,
                            cv_of(
                                e,
                                _code_of(e, e.v("out")),
                                _wval_multi(e, _wv_ty(e, e.v("lv")), e.v("parts")),
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                _wv_is_addr(e, e.v("lv")),
                e.seq(
                    e.let("out", _insts_new(e)),
                    append_code(e, e.v("out"), cve_code(e, a(e, "cv"))),
                    e.let("r", _fresh(e, a(e, "mod"), _wv_ty(e, e.v("lv")))),
                    e.let("place", e.call_m(e.v("lv"), "addr", e.tup())),
                    push(
                        e,
                        e.v("out"),
                        _inst(
                            e,
                            loc(e),
                            "mload",
                            e.p("res", e.v("r")),
                            e.p("ty", _wv_ty(e, e.v("lv"))),
                            e.p(
                                "addr",
                                _wval_local(e, _int_ty(e, "i32"), e.fld(e.v("place"), "addr")),
                            ),
                            e.p("offset", e.fld(e.v("place"), "offset")),
                        ),
                    ),
                    ret_m(
                        e,
                        cv_of(
                            e,
                            _code_of(e, e.v("out")),
                            _wval_local(e, _wv_ty(e, e.v("lv")), e.v("r")),
                        ),
                    ),
                ),
            ),
            e.if_only(e.not_(_wv_is_mem(e, e.v("lv"))), ret_m(e, a(e, "cv"))),
            e.let("out", _insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, a(e, "cv"))),
            e.let("r", _fresh(e, a(e, "mod"), _wv_ty(e, e.v("lv")))),
            push(
                e,
                e.v("out"),
                _load_inst(e, loc(e), e.v("r"), _wv_ty(e, e.v("lv")), _wv_mem(e, e.v("lv"))),
            ),
            e.ret(
                cv_of(
                    e,
                    _code_of(e, e.v("out")),
                    _wval_local(e, _wv_ty(e, e.v("lv")), e.v("r")),
                )
            ),
        ),
    )
    # `h_view`: a composite's view (values.atz's `view_i`): its owned parts read as owner-typed values, nothing moved.
    fn_impl(
        e,
        x,
        "h_view",
        tm.view_body(
            e,
            lambda cv: _is_wasm(e, xx(e), cv),
            lambda cv: _wval_of(e, cv),
            lambda v: _wv_ty(e, v),
            lambda ty_, parts, _comps: _wval_comps(e, ty_, parts),
            lambda comps: comps,
        ),
    )
    fn_impl(
        e,
        x,
        "h_settle",
        tm.settle_body(
            e,
            lambda cv: _is_wasm(e, xx(e), cv),
            lambda cv: _wval_of(e, cv),
            lambda v: _wv_ty(e, v),
            lambda ty_, parts, _comps: _wval_comps(e, ty_, parts),
            lambda comps: comps,
            "wtuple",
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
            # The parameter type decides how the argument is taken (a borrow views it, an owner moves it) before
            # anything materializes it: the cast first, then the settled value.
            e.let(
                "c",
                must_ok(e, cast_value(e, xx(e), loc(e), a(e, "ty"), a(e, "cv"))),
            ),
            e.let(
                "scv",
                hf_rec(e, "h_settle", e.p("xx", xx(e)), e.p("loc", loc(e)), e.p("cv", e.v("c"))),
            ),
            e.ret(
                hf_rec(
                    e,
                    "h_mat",
                    e.p("loc", loc(e)),
                    e.p("mod", a(e, "mod")),
                    e.p("cv", e.v("scv")),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_set",
        body(
            e,
            e.let("sl", _wval_of(e, a(e, "self"))),
            e.if_only(
                _wv_is_addr(e, e.v("sl")),
                e.seq(
                    e.let(
                        "v",
                        _operand(e, xx(e), loc(e), a(e, "mod"), a(e, "ty"), a(e, "value")),
                    ),
                    e.let("out", _insts_new(e)),
                    append_code(e, e.v("out"), cve_code(e, a(e, "self"))),
                    append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                    e.let("place", e.call_m(e.v("sl"), "addr", e.tup())),
                    push(
                        e,
                        e.v("out"),
                        _inst(
                            e,
                            loc(e),
                            "mstore",
                            e.p("val", _wval_of(e, e.v("v"))),
                            e.p("ty", _wv_ty(e, e.v("sl"))),
                            e.p("addr", e.fld(e.v("place"), "addr")),
                            e.p("offset", e.fld(e.v("place"), "offset")),
                        ),
                    ),
                    ret_m(e, cv_no(e, _code_of(e, e.v("out")))),
                ),
            ),
            e.match_of(
                e.call_m(e.v("sl"), "source", e.tup()),
                "s",
                e.seq(),
                e.p(
                    "multi",
                    e.seq(
                        e.let(
                            "v",
                            _operand(e, xx(e), loc(e), a(e, "mod"), a(e, "ty"), a(e, "value")),
                        ),
                        e.let("out", _insts_new(e)),
                        append_code(e, e.v("out"), cve_code(e, a(e, "self"))),
                        append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                        _store_to(e, loc(e), e.v("out"), _wval_of(e, e.v("v")), e.v("sl")),
                        ret_m(e, cv_no(e, _code_of(e, e.v("out")))),
                    ),
                ),
            ),
            # the place and the value are checked before any failure leaves: the errors of both are the set's
            gather_let(e, "__hsc"),
            e.if_only(
                e.not_(_wv_is_mem(e, e.v("sl"))),
                e.seq(
                    *tm.err_push(
                        e,
                        "__hsc",
                        e.cat(
                            e.s("value is not assignable: not a slot but "),
                            e.match_of(
                                e.call_m(e.v("sl"), "source", e.tup()),
                                "__ss",
                                None,
                                e.p("slot", e.dstr("a slot")),
                                e.p("local", e.dstr("a local")),
                                e.p("konst", e.dstr("a constant")),
                                e.p("func", e.dstr("a function")),
                                e.p("addr", e.dstr("an address")),
                                e.p("tbl", e.dstr("a table entry")),
                                e.p("mem", e.dstr("memory")),
                                e.p("multi", e.dstr("a multi-value")),
                                e.p("comps", e.dstr("a composite of parts")),
                            ),
                            e.s(" of "),
                            ty_desc(e, _wv_ty(e, e.v("sl"))),
                        ),
                    )
                ),
            ),
            e.let("v__r", as_er(e, _operand(e, xx(e), loc(e), a(e, "mod"), a(e, "ty"), a(e, "value")), cve_t(e))),
            e.call(errs_fn(e, "add"), e.tup(e.v("__hsc"), e.v("v__r"))),
            fail_if_any(e, e.v("__hsc")),
            e.let("v", must_ok(e, e.v("v__r"))),
            e.let("out", _insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, a(e, "self"))),
            append_code(e, e.v("out"), cve_code(e, e.v("v"))),
            push(
                e,
                e.v("out"),
                _store_inst(e, loc(e), _wval_of(e, e.v("v")), _wv_mem(e, e.v("sl"))),
            ),
            e.ret(cv_no(e, _code_of(e, e.v("out")))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_binop",
        body(
            e,
            e.let("out", _insts_new(e)),
            *deferred(
                e,
                ("a2", _operand(e, xx(e), loc(e), a(e, "mod"), a(e, "ty"), a(e, "a")), cve_t(e)),
                ("b2", _operand(e, xx(e), loc(e), a(e, "mod"), a(e, "ty"), a(e, "b")), cve_t(e)),
            ),
            append_code(e, e.v("out"), cve_code(e, e.v("a2"))),
            append_code(e, e.v("out"), cve_code(e, e.v("b2"))),
            e.let("r", _fresh(e, a(e, "mod"), a(e, "res"))),
            push(
                e,
                e.v("out"),
                _inst(
                    e,
                    loc(e),
                    "binop",
                    e.p("res", e.v("r")),
                    e.p("op", a(e, "op")),
                    e.p("a", _wval_of(e, e.v("a2"))),
                    e.p("b", _wval_of(e, e.v("b2"))),
                ),
            ),
            e.ret(cv_of(e, _code_of(e, e.v("out")), _wval_local(e, a(e, "res"), e.v("r")))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_cmp",
        body(
            e,
            e.let("out", _insts_new(e)),
            *deferred(
                e,
                ("a2", _operand(e, xx(e), loc(e), a(e, "mod"), a(e, "ty"), a(e, "a")), cve_t(e)),
                ("b2", _operand(e, xx(e), loc(e), a(e, "mod"), a(e, "ty"), a(e, "b")), cve_t(e)),
            ),
            append_code(e, e.v("out"), cve_code(e, e.v("a2"))),
            append_code(e, e.v("out"), cve_code(e, e.v("b2"))),
            e.let("i1", _int_ty(e, "i1")),
            e.let("r", _fresh(e, a(e, "mod"), e.v("i1"))),
            push(
                e,
                e.v("out"),
                _inst(
                    e,
                    loc(e),
                    "cmp",
                    e.p("res", e.v("r")),
                    e.p("op", a(e, "op")),
                    e.p("a", _wval_of(e, e.v("a2"))),
                    e.p("b", _wval_of(e, e.v("b2"))),
                ),
            ),
            e.ret(cv_of(e, _code_of(e, e.v("out")), _wval_local(e, e.v("i1"), e.v("r")))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_unop",
        body(
            e,
            e.let("out", _insts_new(e)),
            e.let("a2", _operand(e, xx(e), loc(e), a(e, "mod"), a(e, "ty"), a(e, "a"))),
            append_code(e, e.v("out"), cve_code(e, e.v("a2"))),
            e.let("r", _fresh(e, a(e, "mod"), a(e, "ty"))),
            push(
                e,
                e.v("out"),
                _inst(
                    e,
                    loc(e),
                    "unop",
                    e.p("res", e.v("r")),
                    e.p("op", a(e, "op")),
                    e.p("a", _wval_of(e, e.v("a2"))),
                ),
            ),
            e.ret(cv_of(e, _code_of(e, e.v("out")), _wval_local(e, a(e, "ty"), e.v("r")))),
        ),
    )
    _val_shape_impls(e, x)
    _composite_impls(e, x)
    fn_impl(
        e,
        x,
        "h_store_new",
        body(
            e,
            e.let("v", tm.ssa(e, xx(e), loc(e), a(e, "mod"), a(e, "cv"))),
            e.let("ty", cve_type(e, e.v("v"))),
            e.let("sv", _slot_val(e, a(e, "mod"), e.v("ty"))),
            e.let("out", _insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, e.v("v"))),
            _store_to(e, loc(e), e.v("out"), _wval_of(e, e.v("v")), e.v("sv")),
            e.ret(cv_of(e, _code_of(e, e.v("out")), e.v("sv"))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_conv",
        body(
            e,
            e.let(
                "a0",
                hf_rec(
                    e,
                    "h_mat",
                    e.p("loc", loc(e)),
                    e.p("mod", a(e, "mod")),
                    e.p("cv", a(e, "a")),
                ),
            ),
            e.let("out", _insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, e.v("a0"))),
            e.let("r", _fresh(e, a(e, "mod"), a(e, "to"))),
            push(
                e,
                e.v("out"),
                _inst(
                    e,
                    loc(e),
                    "conv",
                    e.p("res", e.v("r")),
                    e.p("op", a(e, "op")),
                    e.p("a", _wval_of(e, e.v("a0"))),
                ),
            ),
            e.ret(cv_of(e, _code_of(e, e.v("out")), _wval_local(e, a(e, "to"), e.v("r")))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_retag",
        body(
            e,
            e.let(
                "m",
                hf_rec(
                    e,
                    "h_mat",
                    e.p("loc", loc(e)),
                    e.p("mod", a(e, "mod")),
                    e.p("cv", a(e, "cv")),
                ),
            ),
            e.ret(
                cv_of(
                    e,
                    cve_code(e, e.v("m")),
                    mk(
                        e,
                        "wval",
                        e.p("ty", a(e, "ty")),
                        e.p("source", e.call_m(_wval_of(e, e.v("m")), "source", e.tup())),
                    ),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_narrow",
        body(
            e,
            e.let("bits", acc(e, xx(e), a(e, "to"), "wint", "bits")),
            e.if_only(
                e.mb.operator_ge(e.v("bits"), num(e, 32)),
                ret_m(
                    e,
                    hf_rec(
                        e,
                        "h_retag",
                        e.p("loc", loc(e)),
                        e.p("mod", a(e, "mod")),
                        e.p("cv", a(e, "cv")),
                        e.p("ty", a(e, "to")),
                    ),
                ),
            ),
            e.let(
                "m",
                hf_rec(
                    e,
                    "h_mat",
                    e.p("loc", loc(e)),
                    e.p("mod", a(e, "mod")),
                    e.p("cv", a(e, "cv")),
                ),
            ),
            e.let("out", _insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, e.v("m"))),
            e.let("r", _fresh(e, a(e, "mod"), a(e, "to"))),
            e.let("signed", acc(e, xx(e), a(e, "to"), "wint", "signed")),
            e.if_only(
                and_b(e, e.v("signed"), e.mb.operator_gt(e.v("bits"), num(e, 1))),
                push(
                    e,
                    e.v("out"),
                    _inst(
                        e,
                        loc(e),
                        "unop",
                        e.p("res", e.v("r")),
                        e.p(
                            "op",
                            e.cat(e.s("extend"), to_str(e, e.v("bits")), e.s("_s")),
                        ),
                        e.p("a", _wval_of(e, e.v("m"))),
                    ),
                ),
            ),
            e.if_only(
                e.not_(and_b(e, e.v("signed"), e.mb.operator_gt(e.v("bits"), num(e, 1)))),
                push(
                    e,
                    e.v("out"),
                    _inst(
                        e,
                        loc(e),
                        "binop",
                        e.p("res", e.v("r")),
                        e.p("op", e.s("and")),
                        e.p("a", _wval_of(e, e.v("m"))),
                        e.p(
                            "b",
                            _wval_konst(
                                e,
                                _wv_ty(e, _wval_of(e, e.v("m"))),
                                e.if_else(
                                    e.eq(e.v("bits"), num(e, 1)),
                                    e.dstr("1"),
                                    e.if_else(
                                        e.eq(e.v("bits"), num(e, 8)),
                                        e.dstr("255"),
                                        e.dstr("65535"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(cv_of(e, _code_of(e, e.v("out")), _wval_local(e, a(e, "to"), e.v("r")))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_literal",
        body(
            e,
            e.ret(cv_of(e, code_none(e, loc(e)), _wval_konst(e, a(e, "ty"), a(e, "text")))),
        ),
    )
    _fn_def(e, x, "c_ptr", ty(e), ty(e))
    fn_impl(e, x, "c_ptr", body(e, e.ret(mk(e, "wt_ptr", e.p("pointee", e.v("arg"))))))
    _fn_def(e, x, "c_tuple", e.list_type(ty(e)), ty(e))
    fn_impl(
        e,
        x,
        "c_tuple",
        body(
            e,
            e.let("keys", e.list_new(e.mb.types_constkey())),
            count_let(e, "ki"),
            e.foreach(
                e.v("arg"),
                "_",
                e.seq(
                    push(e, e.v("keys"), index_key(e, e.fld(e.v("ki"), "v"))),
                    e.incr(e.fld(e.v("ki"), "v")),
                ),
            ),
            e.ret(_composite_type(e, e.v("arg"), e.v("keys"), _held_new(e))),
        ),
    )
    _fn_def(e, x, "c_record", e.map_type(e.mb.types_constkey(), ty(e)), ty(e))
    fn_impl(
        e,
        x,
        "c_record",
        body(
            e,
            e.let("names", e.list_new(e.mb.types_constkey())),
            e.let("byname", e.map_new(e.mb.types_constkey(), ty(e))),
            e.foreach(
                e.v("arg"),
                "en",
                e.seq(
                    e.let("kn", e.fld(e.v("en"), "key")),
                    push(e, e.v("names"), e.v("kn")),
                    e.call_m(e.v("byname"), "put", e.tup(e.v("kn"), e.fld(e.v("en"), "value"))),
                ),
            ),
            e.let("order", e.call(e.eval_builtin("constkeys_canonical"), e.v("names"))),
            e.let("elems", e.list_new(ty(e))),
            e.foreach(
                e.v("order"),
                "k",
                push(e, e.v("elems"), e.call_m(e.v("byname"), "get", e.v("k"))),
            ),
            e.ret(
                _composite_type(
                    e,
                    e.v("elems"),
                    e.v("order"),
                    _held_new(e),
                )
            ),
        ),
    )
    # `record_declare(name)`: a record type with an identity and no fields yet, so pointers to it may appear in its
    # own fields; `record_impl({rec, fields})` gives it its fields once (in canonical key order, like `record`).
    _fn_def(e, x, "c_record_declare", str_(e), ty(e))
    fn_impl(
        e,
        x,
        "c_record_declare",
        body(
            e,
            e.ret(
                _composite_type(
                    e,
                    e.list_new(ty(e)),
                    e.list_new(e.mb.types_constkey()),
                    _held_new(e),
                    named=e.opt_some(
                        lt(e, "wtname"),
                        mk(
                            e,
                            "wtname",
                            e.p("id", tm.fresh_unique(e)),
                            e.p("name", e.v("arg")),
                        ),
                    ),
                    impl=e.b(False),
                )
            ),
        ),
    )
    _fn_def(
        e,
        x,
        "c_record_impl",
        e.rec(e.p("rec", ty(e)), e.p("fields", e.map_type(e.mb.types_constkey(), ty(e)))),
        e.tup(),
    )
    fn_impl(
        e,
        x,
        "c_record_impl",
        body(
            e,
            e.let("names", e.list_new(e.mb.types_constkey())),
            e.let("byname", e.map_new(e.mb.types_constkey(), ty(e))),
            e.foreach(
                a(e, "fields"),
                "en",
                e.seq(
                    e.let("kn", e.fld(e.v("en"), "key")),
                    push(e, e.v("names"), e.v("kn")),
                    e.call_m(e.v("byname"), "put", e.tup(e.v("kn"), e.fld(e.v("en"), "value"))),
                ),
            ),
            e.let("order", e.call(e.eval_builtin("constkeys_canonical"), e.v("names"))),
            e.let("elems", e.list_new(ty(e))),
            e.foreach(
                e.v("order"),
                "k",
                push(e, e.v("elems"), e.call_m(e.v("byname"), "get", e.v("k"))),
            ),
            e.let(
                "d",
                e.call(e.mb.must_reinterpret(), e.tup(a(e, "rec"), lt(e, "wt_tuple"))),
            ),
            e.call_m(
                e.v("d"),
                "set_fields",
                e.rec(
                    e.p("elems", e.v("elems")),
                    e.p("keys", e.v("order")),
                    e.p("held", _held_new(e)),
                ),
            ),
            e.ret(e.tup()),
        ),
    )
    _fn_def(e, x, "c_fn", e.rec(e.p("params", e.list_type(ty(e))), e.p("ret", ty(e))), ty(e))
    fn_impl(
        e,
        x,
        "c_fn",
        body(
            e,
            e.ret(mk(e, "wt_fn", e.p("params", a(e, "params")), e.p("ret", a(e, "ret")))),
        ),
    )
    _fn_def(e, x, "c_fnref", ty(e), ty(e))
    fn_impl(e, x, "c_fnref", body(e, e.ret(mk(e, "wt_fnref", e.p("fn", e.v("arg"))))))
    # Dependencies: a function or a zeroed block that a module gets only when code uses it. `func_dep` and
    # `alloc_dep` make callable types; a call of the function value defines the item in the current module on first
    # use (by identity), then calls the function or yields the block's pointer. The definition travels in the type.
    # `h_funcdep_call`: the dependency's unit was compiled when its body was given (`c_func_dep`, `c_func_impl`:
    # `tm.dep_compile`); a call records the cell in the builder's uses (the assembler reads the unit from it) and
    # calls the symbol by identity. The body's compile errors are the first use's.
    _fn_def(
        e,
        x,
        "h_funcdep_call",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("id", tm.unique_t(e)),
            e.p("name", str_(e)),
            e.p("params", e.list_type(str_(e))),
            e.p("ty", ty(e)),
            e.p("cell", t(e, "wcell")),
            e.p("sip", t(e, "wcell")),
            e.p("argument", cve_t(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_funcdep_call")
    fn_impl(
        e,
        x,
        "h_funcdep_call",
        body(
            e,
            e.let("mod", _xmod_must(e)),
            e.if_only(
                e.not_(e.eq(e.fld(e.call_m(a(e, "cell"), "errs", e.tup()), "len"), e.int_of(0))),
                tm.fail_errs(e, e.call_m(a(e, "cell"), "errs", e.tup())),
            ),
            e.call_m(e.v("mod"), "use_cell", e.rec(e.p("cell", a(e, "cell")), e.p("loc", loc(e)))),
            e.let("fref", e.cat(e.s("$"), tm.sym_of(e, a(e, "name"), a(e, "id")))),
            e.let(
                "ref",
                cv_of(
                    e,
                    code_none(e, loc(e)),
                    _wval_new(e, a(e, "ty"), "func", e.v("fref")),
                ),
            ),
            e.ret(
                must_ok(
                    e,
                    bim(
                        e,
                        asp_iface(e, "function"),
                        "call",
                        lookup_v(e, xx(e), a(e, "ty"), asp_iface(e, "function")),
                        e.rec(
                            e.p("xx", xx(e)),
                            e.p("loc", loc(e)),
                            e.p("function", e.v("ref")),
                            e.p("argument", a(e, "argument")),
                        ),
                    ),
                )
            ),
        ),
    )
    _fn_def(
        e,
        x,
        "h_allocdep_call",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("id", tm.unique_t(e)),
            e.p("name", str_(e)),
            e.p("size", int_t(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_allocdep_call")
    fn_impl(
        e,
        x,
        "h_allocdep_call",
        body(
            e,
            e.let("mod", _xmod_must(e)),
            e.let(
                "ref",
                e.call_m(
                    e.v("mod"),
                    "alloc_once",
                    e.rec(
                        e.p("id", a(e, "id")),
                        e.p("name", a(e, "name")),
                        e.p("size", a(e, "size")),
                    ),
                ),
            ),
            e.ret(
                cv_of(
                    e,
                    code_none(e, loc(e)),
                    e.call(
                        e.eval_builtin("value_empty"),
                        _wglobal_t(
                            e,
                            e.v("ref"),
                            mk(
                                e,
                                "wt_ptr",
                                e.p("pointee", mk_arg(e, "wt_void", e.tup())),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    # Constant data as a dependency: `data_dep({name, elem, values})` (little-endian integers of the element type)
    # defines a data segment on first use and yields its pointer.
    _fn_def(
        e,
        x,
        "h_datadep_call",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("id", tm.unique_t(e)),
            e.p("name", str_(e)),
            e.p("elem", ty(e)),
            e.p("values", e.list_type(int_t(e))),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_datadep_call")
    fn_impl(
        e,
        x,
        "h_datadep_call",
        body(
            e,
            e.let("mod", _xmod_must(e)),
            e.let("relocs", e.list_new(lt(e, "wreloc"))),
            e.if_only(
                e.not_(has(e, xx(e), a(e, "elem"), "wint")),
                fail_err(
                    e,
                    loc(e),
                    e.cat(
                        e.s("wasm data_dep elem must be an integer type, not "),
                        ty_desc(e, a(e, "elem")),
                    ),
                ),
            ),
            e.let("bits", acc(e, xx(e), a(e, "elem"), "wint", "bits")),
            e.let(
                "width",
                e.mb.operator_div(e.mb.operator_add(e.v("bits"), e.int_of(7)), e.int_of(8)),
            ),
            e.let("min", acc(e, xx(e), a(e, "elem"), "wint", "min")),
            e.let("max", acc(e, xx(e), a(e, "elem"), "wint", "max")),
            e.let("bytes", e.list_new(int_t(e))),
            # every value is checked before any failure leaves: the errors of all of them are the call's
            gather_let(e, "__ddc"),
            e.foreach(
                a(e, "values"),
                "v",
                e.seq(
                    e.if_only(
                        or_b(
                            e,
                            e.mb.operator_lt(e.mb.as_(e.v("v"), e.types_double()), e.v("min")),
                            e.mb.operator_gt(e.mb.as_(e.v("v"), e.types_double()), e.v("max")),
                        ),
                        e.seq(
                            *tm.err_push(
                                e,
                                "__ddc",
                                e.cat(
                                    e.s("wasm data_dep value "),
                                    to_str(e, e.v("v")),
                                    e.s(" is out of range for "),
                                    ty_desc(e, a(e, "elem")),
                                ),
                            )
                        ),
                    ),
                    e.if_only(
                        e.eq(e.v("width"), e.int_of(1)),
                        e.seq(
                            push(
                                e,
                                e.v("bytes"),
                                e.mb.operator_and(
                                    e.mb.operator_shr(e.v("v"), e.int_of(0)),
                                    e.int_of(255),
                                ),
                            )
                        ),
                    ),
                    e.if_only(
                        e.eq(e.v("width"), e.int_of(2)),
                        e.seq(
                            push(
                                e,
                                e.v("bytes"),
                                e.mb.operator_and(
                                    e.mb.operator_shr(e.v("v"), e.int_of(0)),
                                    e.int_of(255),
                                ),
                            ),
                            push(
                                e,
                                e.v("bytes"),
                                e.mb.operator_and(
                                    e.mb.operator_shr(e.v("v"), e.int_of(8)),
                                    e.int_of(255),
                                ),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.eq(e.v("width"), e.int_of(4)),
                        e.seq(
                            push(
                                e,
                                e.v("bytes"),
                                e.mb.operator_and(
                                    e.mb.operator_shr(e.v("v"), e.int_of(0)),
                                    e.int_of(255),
                                ),
                            ),
                            push(
                                e,
                                e.v("bytes"),
                                e.mb.operator_and(
                                    e.mb.operator_shr(e.v("v"), e.int_of(8)),
                                    e.int_of(255),
                                ),
                            ),
                            push(
                                e,
                                e.v("bytes"),
                                e.mb.operator_and(
                                    e.mb.operator_shr(e.v("v"), e.int_of(16)),
                                    e.int_of(255),
                                ),
                            ),
                            push(
                                e,
                                e.v("bytes"),
                                e.mb.operator_and(
                                    e.mb.operator_shr(e.v("v"), e.int_of(24)),
                                    e.int_of(255),
                                ),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.eq(e.v("width"), e.int_of(8)),
                        e.seq(
                            push(
                                e,
                                e.v("bytes"),
                                e.mb.operator_and(
                                    e.mb.operator_shr(e.v("v"), e.int_of(0)),
                                    e.int_of(255),
                                ),
                            ),
                            push(
                                e,
                                e.v("bytes"),
                                e.mb.operator_and(
                                    e.mb.operator_shr(e.v("v"), e.int_of(8)),
                                    e.int_of(255),
                                ),
                            ),
                            push(
                                e,
                                e.v("bytes"),
                                e.mb.operator_and(
                                    e.mb.operator_shr(e.v("v"), e.int_of(16)),
                                    e.int_of(255),
                                ),
                            ),
                            push(
                                e,
                                e.v("bytes"),
                                e.mb.operator_and(
                                    e.mb.operator_shr(e.v("v"), e.int_of(24)),
                                    e.int_of(255),
                                ),
                            ),
                            push(
                                e,
                                e.v("bytes"),
                                e.mb.operator_and(
                                    e.mb.operator_shr(e.v("v"), e.int_of(32)),
                                    e.int_of(255),
                                ),
                            ),
                            push(
                                e,
                                e.v("bytes"),
                                e.mb.operator_and(
                                    e.mb.operator_shr(e.v("v"), e.int_of(40)),
                                    e.int_of(255),
                                ),
                            ),
                            push(
                                e,
                                e.v("bytes"),
                                e.mb.operator_and(
                                    e.mb.operator_shr(e.v("v"), e.int_of(48)),
                                    e.int_of(255),
                                ),
                            ),
                            push(
                                e,
                                e.v("bytes"),
                                e.mb.operator_and(
                                    e.mb.operator_shr(e.v("v"), e.int_of(56)),
                                    e.int_of(255),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            fail_if_any(e, e.v("__ddc")),
            e.let(
                "ref",
                e.call_m(
                    e.v("mod"),
                    "data_once",
                    e.rec(
                        e.p("id", a(e, "id")),
                        e.p("name", a(e, "name")),
                        e.p("bytes", e.v("bytes")),
                        e.p("relocs", e.v("relocs")),
                    ),
                ),
            ),
            e.ret(
                cv_of(
                    e,
                    code_none(e, loc(e)),
                    e.call(
                        e.eval_builtin("value_empty"),
                        _wglobal_t(e, e.v("ref"), mk(e, "wt_ptr", e.p("pointee", a(e, "elem")))),
                    ),
                )
            ),
        ),
    )
    # `cstr_dep({name, text})` (NUL-terminated UTF-8) defines a data segment on first use and yields the constant
    # `(global(ptr(u8)), int)`: its pointer and the text's byte length (the terminator excluded).
    _fn_def(
        e,
        x,
        "h_cstrdep_call",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("id", tm.unique_t(e)),
            e.p("name", str_(e)),
            e.p("text", str_(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_cstrdep_call")
    fn_impl(
        e,
        x,
        "h_cstrdep_call",
        body(
            e,
            e.let("mod", _xmod_must(e)),
            e.let("relocs", e.list_new(lt(e, "wreloc"))),
            e.let("bytes", e.list_new(int_t(e))),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), a(e, "text")),
                "b",
                push(
                    e,
                    e.v("bytes"),
                    e.mb.operator_and(e.mb.as_(e.v("b"), int_t(e)), e.int_of(255)),
                ),
            ),
            count_let(e, "n"),
            count_loop(e, "n", e.v("bytes")),
            push(e, e.v("bytes"), e.int_of(0)),
            e.let(
                "ref",
                e.call_m(
                    e.v("mod"),
                    "data_once",
                    e.rec(
                        e.p("id", a(e, "id")),
                        e.p("name", a(e, "name")),
                        e.p("bytes", e.v("bytes")),
                        e.p("relocs", e.v("relocs")),
                    ),
                ),
            ),
            e.let(
                "ptr",
                cv_of(
                    e,
                    code_none(e, loc(e)),
                    e.call(
                        e.eval_builtin("value_empty"),
                        _wglobal_t(
                            e,
                            e.v("ref"),
                            mk(e, "wt_ptr", e.p("pointee", _int_ty(e, "u8"))),
                        ),
                    ),
                ),
            ),
            e.ret(
                must_ok(
                    e,
                    const_eval_in(
                        e,
                        xx(e),
                        loc(e),
                        e.stage(e.tup(graft(e, e.v("ptr")), e.lower(e.fld(e.v("n"), "v")))),
                    ),
                )
            ),
        ),
    )
    # The dependencies as callable types (their factories yield the lowering wrapper, a host value; lowered into a
    # body it is the function value): a function dependency is compiled when its body is given, into its cell; a
    # call records the cell on the builder.
    tm.def_empty_binding(e, x, "webinding", "wasm empty value binding")
    tm.dep_type(
        e,
        x,
        "wfdep",
        "wasm function dependency",
        [
            ("name", str_(e)),
            ("params", e.list_type(str_(e))),
            ("ty", ty(e)),
            ("cell", t(e, "wcell")),
            ("sip", t(e, "wcell")),
        ],
        "h_funcdep_call",
        True,
        "webinding",
    )
    tm.dep_type(
        e,
        x,
        "wadep",
        "wasm allocation dependency",
        [("name", str_(e)), ("size", int_t(e))],
        "h_allocdep_call",
        False,
        "webinding",
    )
    tm.dep_type(
        e,
        x,
        "wddep",
        "wasm data dependency",
        [("name", str_(e)), ("elem", ty(e)), ("values", e.list_type(int_t(e)))],
        "h_datadep_call",
        False,
        "webinding",
    )
    tm.dep_type(
        e,
        x,
        "wcdep",
        "wasm text dependency",
        [("name", str_(e)), ("text", str_(e))],
        "h_cstrdep_call",
        False,
        "webinding",
    )
    _fn_def(
        e,
        x,
        "c_func_dep",
        e.rec(
            e.p("name", str_(e)),
            e.p("params", e.list_type(str_(e))),
            e.p("ty", ty(e)),
            e.p("body", e.mb.types_expr()),
            e.p("sip", t(e, "wcell")),
        ),
        e.mb.eval_value(),
    )
    fn_impl(
        e,
        x,
        "c_func_dep",
        body(
            e,
            e.let("fid", tm.fresh_unique(e)),
            e.let("cell", tm.cell_new(e, "wcell", e.v("fid"), a(e, "name"))),
            *tm.dep_compile(
                e,
                _DEP,
                lambda f_: {
                    "id": e.v("fid"),
                    "name": a(e, "name"),
                    "params": a(e, "params"),
                    "ty": a(e, "ty"),
                    "body": a(e, "body"),
                    "cell": e.v("cell"),
                    "sip": a(e, "sip"),
                }[f_],
                lambda errs: e.seq(e.call_m(e.v("cell"), "set_errs", errs), e.seq()),
            ),
            e.ret(
                tm.lower_wrap(
                    e,
                    mk(
                        e,
                        "wfdep",
                        e.p("id", e.v("fid")),
                        e.p("name", a(e, "name")),
                        e.p("params", a(e, "params")),
                        e.p("ty", a(e, "ty")),
                        e.p("cell", e.v("cell")),
                        e.p("sip", a(e, "sip")),
                    ),
                )
            ),
        ),
    )
    # `func_declare{name, params, ty}` makes the dependency without its body, so bodies can refer to it (self and
    # mutual recursion); `func_impl{dep, body}` gives it its body, once, compiled then, and yields the completed
    # dependency.
    tm.dep_declare_impl(
        e,
        x,
        "wfdep",
        "wasm",
        declare_fields=(
            e.p("cell", tm.cell_new(e, "wcell", e.v("__fid"), a(e, "name"))),
            e.p("sip", a(e, "sip")),
        ),
        compile_body=lambda e, field: tm.dep_compile(
            e, _DEP, field, lambda errs: e.seq(e.call_m(field("cell"), "set_errs", errs), e.seq())
        ),
        declare_args=(("sip", t(e, "wcell")),),
    )
    _fn_def(
        e,
        x,
        "c_data_dep",
        e.rec(
            e.p("name", str_(e)),
            e.p("elem", ty(e)),
            e.p("values", e.list_type(int_t(e))),
        ),
        e.mb.eval_value(),
    )
    fn_impl(
        e,
        x,
        "c_data_dep",
        body(
            e,
            e.ret(
                tm.lower_wrap(
                    e,
                    mk(
                        e,
                        "wddep",
                        e.p("id", tm.fresh_unique(e)),
                        e.p("name", a(e, "name")),
                        e.p("elem", a(e, "elem")),
                        e.p("values", a(e, "values")),
                    ),
                )
            ),
        ),
    )
    _fn_def(
        e,
        x,
        "c_cstr_dep",
        e.rec(e.p("name", str_(e)), e.p("text", str_(e))),
        e.mb.eval_value(),
    )
    fn_impl(
        e,
        x,
        "c_cstr_dep",
        body(
            e,
            e.ret(
                tm.lower_wrap(
                    e,
                    mk(
                        e,
                        "wcdep",
                        e.p("id", tm.fresh_unique(e)),
                        e.p("name", a(e, "name")),
                        e.p("text", a(e, "text")),
                    ),
                )
            ),
        ),
    )
    _fn_def(
        e,
        x,
        "c_alloc_dep",
        e.rec(e.p("name", str_(e)), e.p("size", int_t(e))),
        e.mb.eval_value(),
    )
    fn_impl(
        e,
        x,
        "c_alloc_dep",
        body(
            e,
            e.ret(
                tm.lower_wrap(
                    e,
                    mk(
                        e,
                        "wadep",
                        e.p("id", tm.fresh_unique(e)),
                        e.p("name", a(e, "name")),
                        e.p("size", a(e, "size")),
                    ),
                )
            ),
        ),
    )

    accessor(e, x, "wval", "ty", ty(e))
    accessor(e, x, "wval", "source", t(e, "wsrc_u"))
    method(
        e,
        x,
        "wval",
        "ref",
        e.tup(),
        str_(e),
        e.match_of(
            in_(e, "source"),
            "s",
            None,
            e.p("local", e.v("s")),
            e.p("konst", e.v("s")),
            e.p("func", e.v("s")),
            e.p("addr", e.mb.panic(e.s("wasm: a data address is resolved at render"))),
            e.p("tbl", e.mb.panic(e.s("wasm: a function reference is resolved at render"))),
            e.p("slot", e.mb.panic(e.s("wasm: value in a slot used as an operand"))),
            e.p("mem", e.mb.panic(e.s("wasm: memory place used as an operand"))),
            e.p("multi", e.mb.panic(e.s("wasm: tuple used as a single operand"))),
            e.p("comps", e.mb.panic(e.s("wasm: composite not materialized"))),
        ),
    )
    method(
        e,
        x,
        "wval",
        "flat",
        e.tup(),
        e.list_type(t(e, "wval")),
        e.seq(
            e.let("fl", e.list_new(lt(e, "wval"))),
            e.match_of(
                in_(e, "source"),
                "s",
                push(e, e.v("fl"), outer(e)),
                e.p(
                    "multi",
                    e.foreach(
                        e.v("s"),
                        "q",
                        e.foreach(
                            e.call_m(e.v("q"), "flat", e.tup()),
                            "q1",
                            push(e, e.v("fl"), e.v("q1")),
                        ),
                    ),
                ),
            ),
            e.ret(e.v("fl")),
        ),
    )
    method(
        e,
        x,
        "wval",
        "mem",
        e.tup(),
        str_(e),
        e.match_of(
            in_(e, "source"),
            "s",
            None,
            e.p("slot", e.v("s")),
            e.p("local", e.mb.panic(e.s("wasm: temporary has no slot"))),
            e.p("konst", e.mb.panic(e.s("wasm: constant has no slot"))),
            e.p("func", e.mb.panic(e.s("wasm: function has no slot"))),
            e.p("addr", e.mb.panic(e.s("wasm: data address has no slot"))),
            e.p("tbl", e.mb.panic(e.s("wasm: function reference has no slot"))),
            e.p("mem", e.mb.panic(e.s("wasm: memory place has no slot"))),
            e.p("multi", e.mb.panic(e.s("wasm: tuple has no single slot"))),
            e.p("comps", e.mb.panic(e.s("wasm: composite not materialized"))),
        ),
    )
    method(
        e,
        x,
        "wval",
        "is_mem",
        e.tup(),
        e.mb.types_int(),
        e.match_of(in_(e, "source"), "s", e.int_of(0), e.p("slot", e.int_of(1))),
    )
    method(
        e,
        x,
        "wval",
        "is_addr",
        e.tup(),
        e.mb.types_int(),
        e.match_of(in_(e, "source"), "s", e.int_of(0), e.p("mem", e.int_of(1))),
    )
    method(
        e,
        x,
        "wval",
        "addr",
        e.tup(),
        e.rec(e.p("addr", str_(e)), e.p("offset", int_t(e))),
        e.match_of(
            in_(e, "source"),
            "s",
            e.mb.panic(e.s("wasm: value is not a memory place")),
            e.p(
                "mem",
                e.rec(
                    e.p("addr", e.fld(e.v("s"), "addr")),
                    e.p("offset", e.fld(e.v("s"), "offset")),
                ),
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("wval"),
            e.mb.eval_value(),
            e.p("type", in_(e, "ty")),
            e.p("artifact_exporter", tm.artifact_exporter_impl(e, "wval")),
        )
    )
    accessor(e, x, "wtarget", "mod", _wmod_t(e))
    accessor(e, x, "wirctx", "xx", xx_t(e))
    accessor(e, x, "winst", "k", t(e, "winst_u"))
    accessor(e, x, "winst", "loc", _loc_opt_t(e))
    accessor(e, x, "wdep", "k", t(e, "wdep_u"))
    accessor(e, x, "wmeta", "k", t(e, "wmeta_u"))
    accessor(e, x, "wmod", "fp", _opt_str_t(e))
    accessor(e, x, "wmod", "id", tm.unique_t(e))
    accessor(e, x, "wmod", "funcs", e.list_type(t(e, "wfunc")))
    accessor(e, x, "wmod", "uses", e.list_type(t(e, "wdepuse")))
    accessor(e, x, "wmod", "sip_cell", t(e, "wcell"))
    # `mint(hint)`: a symbol unique in this builder and across every compile: `<hint>.<this builder's identity>.<n>`
    # (the hint only makes the output readable).
    method(
        e,
        x,
        "wmod",
        "mint",
        str_(e),
        str_(e),
        e.cat(tm.sym_of(e, e.v("arg"), in_(e, "id")), e.s("."), to_str(e, e.call_m(outer(e), "fresh_n", e.tup()))),
    )
    tm.use_cell_method(e, x, "wmod", "wcell", "wdepuse")
    # The assembler's, at render: `addr_of(name)` the address the layout gave the data item; `table_index(sym)` the
    # function's index in the table (added on first reference).
    method(
        e,
        x,
        "wmod",
        "addr_of",
        str_(e),
        int_t(e),
        e.seq(
            e.if_only(
                e.not_(e.call_m(in_(e, "addrs"), "has", e.v("arg"))),
                e.mb.panic(e.cat(e.s("wasm: data item not laid out: "), e.v("arg"))),
            ),
            e.ret(e.mb.as_(e.call_m(in_(e, "addrs"), "get", e.v("arg")), int_t(e))),
        ),
    )
    method(
        e,
        x,
        "wmod",
        "table_index",
        str_(e),
        int_t(e),
        e.seq(
            e.let("hit", e.rec(e.p("v", e.opt_none(int_t(e))))),
            e.let("ti", e.rec(e.p("i", e.int_of(0)))),
            e.foreach(
                in_(e, "table"),
                "t0",
                e.seq(
                    e.if_only(
                        e.eq(e.v("t0"), e.v("arg")),
                        e.mb.set(e.fld(e.v("hit"), "v"), e.opt_some(int_t(e), e.fld(e.v("ti"), "i"))),
                    ),
                    e.incr(e.fld(e.v("ti"), "i")),
                ),
            ),
            e.if_only(e.fld(e.fld(e.v("hit"), "v"), "is_some"), e.ret(e.fld(e.fld(e.v("hit"), "v"), "value"))),
            push(e, in_(e, "table"), e.v("arg")),
            e.ret(e.fld(e.v("ti"), "i")),
        ),
    )
    tm.builder_child(e, x, "wmod", lambda id_: _mod_new_stmts(e, id_, in_(e, "sip_cell")))
    # `needs()`: this builder's items as a unit's needs (the same lists).
    method(
        e,
        x,
        "wmod",
        "needs",
        e.tup(),
        t(e, "wneeds"),
        mk(
            e,
            "wneeds",
            e.p("id", in_(e, "id")),
            e.p("data", in_(e, "data")),
            e.p("meta", in_(e, "meta")),
            e.p("funcs", in_(e, "funcs")),
            e.p("uses", in_(e, "uses")),
            e.p("stack", in_(e, "uses_stack")),
        ),
    )
    for vo in ["wlocal", "wlabel", "winst", "wmod", "wdata", "wblock"]:
        marker_type(e, x, vo, vo, vo + "_m", e.aspect_dispatch(lv(e, vo + "_m_id")))
        x.append(e.impl_interface(e.v(vo), t(e, vo + "_m")))
    accessor(e, x, "wlocal", "name", str_(e))
    accessor(e, x, "wlocal", "ty", ty(e))
    accessor(e, x, "wlocal", "param", bool_t(e))
    accessor(e, x, "wlabel", "key", e.types_jump_key())
    accessor(e, x, "wlabel", "name", str_(e))
    accessor(e, x, "wdata", "name", str_(e))
    accessor(e, x, "wdata", "bytes", e.list_type(int_t(e)))
    accessor(e, x, "wdata", "size", int_t(e))
    accessor(e, x, "wdata", "align", int_t(e))
    accessor(e, x, "wdata", "relocs", e.list_type(t(e, "wreloc")))
    accessor(e, x, "wblock", "at", int_t(e))
    accessor(e, x, "wblock", "name", str_(e))

    method(e, x, "wmod", "xx", e.tup(), e.types_expr_context(), in_(e, "xx", "value"))
    x.append(
        e.method_impl(
            e.v("wmod"),
            "set_xx",
            e.types_expr_context(),
            e.option_type_none(),
            e.stage(e.mb.set(in_(e, "xx"), e.opt_some(e.types_expr_context(), e.v("arg")))),
        )
    )
    # exit_slot({key, ty}): the locals carrying a value of `ty` into the landing `key` (a jump key), made on first use.
    method(
        e,
        x,
        "wmod",
        "exit_slot",
        e.rec(e.p("key", e.types_jump_key()), e.p("ty", ty(e))),
        _wval_t(e),
        e.seq(
            e.let("lbl", e.call_m(outer(e), "label_of", a(e, "key"))),
            e.if_only(
                e.call_m(in_(e, "exit_slots"), "has", e.v("lbl")),
                e.ret(e.call_m(in_(e, "exit_slots"), "get", e.v("lbl"))),
            ),
            e.let("sv", _slot_val(e, outer(e), a(e, "ty"))),
            e.call_m(in_(e, "exit_slots"), "put", e.tup(e.v("lbl"), e.v("sv"))),
            e.ret(e.v("sv")),
        ),
    )
    method(
        e,
        x,
        "wmod",
        "fresh_n",
        e.tup(),
        e.mb.types_int(),
        e.seq(e.let("n", in_(e, "n")), e.incr(in_(e, "n")), e.ret(e.v("n"))),
    )
    for kind in [["fresh", "$t"], ["slot", "$s"]]:
        method(
            e,
            x,
            "wmod",
            kind[0],
            ty(e),
            str_(e),
            e.seq(
                e.let(
                    "name",
                    e.cat(e.s(kind[1]), to_str(e, e.call_m(outer(e), "fresh_n", e.tup()))),
                ),
                push(
                    e,
                    in_(e, "locals"),
                    mk(
                        e,
                        "wlocal",
                        e.p("name", e.v("name")),
                        e.p("ty", e.v("arg")),
                        e.p("param", e.b(False)),
                    ),
                ),
                e.ret(e.v("name")),
            ),
        )
    method(
        e,
        x,
        "wmod",
        "fresh_label",
        e.tup(),
        str_(e),
        e.cat(e.s("$L"), to_str(e, e.call_m(outer(e), "fresh_n", e.tup()))),
    )
    method(
        e,
        x,
        "wmod",
        "label_of",
        e.types_jump_key(),
        str_(e),
        body(
            e,
            e.let("found", e.rec(e.p("v", e.opt_none(str_(e))))),
            e.foreach(
                in_(e, "labels"),
                "l0",
                e.seq(
                    e.let("l", e.v("l0")),
                    e.if_only(
                        e.eq(e.call_m(e.v("l"), "key", e.tup()), e.v("arg")),
                        e.mb.set(
                            e.fld(e.v("found"), "v"),
                            e.opt_some(str_(e), e.call_m(e.v("l"), "name", e.tup())),
                        ),
                    ),
                ),
            ),
            e.if_only(
                e.fld(e.fld(e.v("found"), "v"), "is_some"),
                ret_m(e, e.fld(e.fld(e.v("found"), "v"), "value")),
            ),
            e.let("fresh", e.call_m(outer(e), "fresh_label", e.tup())),
            push(
                e,
                in_(e, "labels"),
                mk(e, "wlabel", e.p("key", e.v("arg")), e.p("name", e.v("fresh"))),
            ),
            e.ret(e.v("fresh")),
        ),
    )
    method(e, x, "wmod", "ir", ty(e), str_(e), _ir_fn(e, in_(e, "xx", "value"), e.v("arg")))
    # A tuple in memory: its components in order, each at a multiple of its own alignment (a scalar's width, a
    # tuple's largest), the whole rounded up to its alignment.
    method(
        e,
        x,
        "wmod",
        "align",
        ty(e),
        int_t(e),
        e.seq(
            e.if_only(
                has(e, in_(e, "xx", "value"), e.v("arg"), "wtuple"),
                e.ret(_layout_of(e, "align_i", "align", e.v("arg"))),
            ),
            e.ret(e.call_m(outer(e), "width", e.v("arg"))),
        ),
    )
    method(
        e,
        x,
        "wmod",
        "width",
        ty(e),
        int_t(e),
        e.seq(
            # a tuple's layout is the one its type answers values.atz's size_i with (aggregate_layout_impls)
            e.if_only(
                has(e, in_(e, "xx", "value"), e.v("arg"), "wtuple"),
                e.ret(_layout_of(e, "size_i", "size", e.v("arg"))),
            ),
            e.if_only(
                has(e, in_(e, "xx", "value"), e.v("arg"), "wint"),
                e.ret(
                    e.mb.operator_div(
                        e.mb.operator_add(
                            acc(e, in_(e, "xx", "value"), e.v("arg"), "wint", "bits"),
                            e.int_of(7),
                        ),
                        e.int_of(8),
                    )
                ),
            ),
            e.if_only(has(e, in_(e, "xx", "value"), e.v("arg"), "wptr"), e.ret(e.int_of(4))),
            e.if_only(
                has(e, in_(e, "xx", "value"), e.v("arg"), "wfloat"),
                e.ret(
                    e.mb.operator_div(
                        acc(e, in_(e, "xx", "value"), e.v("arg"), "wfloat", "bits"),
                        e.int_of(8),
                    )
                ),
            ),
            # a type viewing a scalar as its own (handle-wasm.atz) answers values.atz's size for it
            e.if_only(
                has_b(
                    e,
                    in_(e, "xx", "value"),
                    e.v("arg"),
                    e.lower(e.fld(e.v("values"), "size_i")),
                ),
                e.ret(_layout_of(e, "size_i", "size", e.v("arg"))),
            ),
            e.mb.panic(e.cat(e.s("wasm: no memory width for "), ty_desc(e, e.v("arg")))),
        ),
    )
    method(e, x, "wmod", "load_op", ty(e), str_(e), _mem_op(e, "load", "load"))
    method(e, x, "wmod", "store_op", ty(e), str_(e), _mem_op(e, "store", "store"))
    method(
        e,
        x,
        "wmod",
        "alloc",
        e.rec(e.p("name", str_(e)), e.p("size", int_t(e))),
        str_(e),
        e.call_m(
            outer(e),
            "data_at",
            e.rec(
                e.p("name", e.call_m(outer(e), "mint", a(e, "name"))),
                e.p("bytes", e.list_new(int_t(e))),
                e.p("size", a(e, "size")),
                e.p("align", e.int_of(16)),
                e.p("relocs", e.list_new(lt(e, "wreloc"))),
            ),
        ),
    )
    # `data_at{name, bytes, size, align, relocs}`: the data item `name` (a symbol) in this builder's items, added
    # unless it is there already (a dependency's, named by its identity, defines it from every use); the name.
    method(
        e,
        x,
        "wmod",
        "data_at",
        e.rec(
            e.p("name", str_(e)),
            e.p("bytes", e.list_type(int_t(e))),
            e.p("size", int_t(e)),
            e.p("align", int_t(e)),
            e.p("relocs", e.list_type(t(e, "wreloc"))),
        ),
        str_(e),
        e.seq(
            e.let("hit", e.rec(e.p("v", dfalse(e)))),
            e.foreach(
                in_(e, "data"),
                "d0",
                e.if_only(
                    e.eq(e.call_m(e.v("d0"), "name", e.tup()), a(e, "name")),
                    e.mb.set(e.fld(e.v("hit"), "v"), e.b(True)),
                ),
            ),
            e.if_only(
                e.not_(e.fld(e.v("hit"), "v")),
                push(
                    e,
                    in_(e, "data"),
                    mk(
                        e,
                        "wdata",
                        e.p("name", a(e, "name")),
                        e.p("bytes", a(e, "bytes")),
                        e.p("size", a(e, "size")),
                        e.p("align", a(e, "align")),
                        e.p("relocs", a(e, "relocs")),
                    ),
                ),
            ),
            e.ret(a(e, "name")),
        ),
    )
    # A struct's place in the current function's frame: its offset (aligned), the frame grown by its size. The first
    # frame of the module reserves the shadow stack region; the first of the function declares its frame pointer
    # local (named per function: the module's local list is shared, and a function compiled inside another's body
    # leaves its locals in the outer function's range).
    method(
        e,
        x,
        "wmod",
        "frame_alloc",
        e.rec(e.p("size", int_t(e)), e.p("align", int_t(e))),
        int_t(e),
        e.seq(
            e.mb.set(in_(e, "uses_stack"), e.b(True)),
            e.if_only(
                e.not_(e.fld(in_(e, "fp"), "is_some")),
                e.seq(
                    e.let(
                        "fpn",
                        e.cat(
                            e.s("$fp"),
                            to_str(e, e.call_m(outer(e), "fresh_n", e.tup())),
                        ),
                    ),
                    e.mb.set(in_(e, "fp"), e.opt_some(str_(e), e.v("fpn"))),
                    push(
                        e,
                        in_(e, "locals"),
                        mk(
                            e,
                            "wlocal",
                            e.p("name", e.v("fpn")),
                            e.p("ty", _int_ty(e, "i32")),
                            e.p("param", e.b(False)),
                        ),
                    ),
                ),
            ),
            e.let("off", tm.round_up(e, in_(e, "frame"), a(e, "align"))),
            e.mb.set(in_(e, "frame"), e.mb.operator_add(e.v("off"), a(e, "size"))),
            e.ret(e.v("off")),
        ),
    )
    method(
        e,
        x,
        "wmod",
        "data_once",
        e.rec(
            e.p("id", tm.unique_t(e)),
            e.p("name", str_(e)),
            e.p("bytes", e.list_type(int_t(e))),
            e.p("relocs", e.list_type(t(e, "wreloc"))),
        ),
        str_(e),
        e.call_m(
            outer(e),
            "data_at",
            e.rec(
                e.p("name", tm.sym_of(e, a(e, "name"), a(e, "id"))),
                e.p("bytes", a(e, "bytes")),
                e.p("size", e.fld(a(e, "bytes"), "len")),
                e.p("align", e.int_of(4)),
                e.p("relocs", a(e, "relocs")),
            ),
        ),
    )
    method(
        e,
        x,
        "wmod",
        "alloc_once",
        e.rec(e.p("id", tm.unique_t(e)), e.p("name", str_(e)), e.p("size", int_t(e))),
        str_(e),
        e.call_m(
            outer(e),
            "data_at",
            e.rec(
                e.p("name", tm.sym_of(e, a(e, "name"), a(e, "id"))),
                e.p("bytes", e.list_new(int_t(e))),
                e.p("size", a(e, "size")),
                e.p("align", e.int_of(16)),
                e.p("relocs", e.list_new(lt(e, "wreloc"))),
            ),
        ),
    )
    method(
        e,
        x,
        "wmod",
        "sig_ir",
        ty(e),
        str_(e),
        e.seq(
            e.let("parts", e.list_new(str_(e))),
            e.foreach(
                im0(e, "wfn", "params", asp(e, in_(e, "xx", "value"), e.v("arg"), "wfn")),
                "p",
                push(
                    e,
                    e.v("parts"),
                    e.cat(e.s(" (param "), _ir_of(e, e.v("p")), e.s(")")),
                ),
            ),
            e.let(
                "ret",
                im0(e, "wfn", "ret", asp(e, in_(e, "xx", "value"), e.v("arg"), "wfn")),
            ),
            e.if_only(
                e.not_(has(e, in_(e, "xx", "value"), e.v("ret"), "wvoid")),
                push(
                    e,
                    e.v("parts"),
                    e.cat(e.s(" (result "), _ir_of(e, e.v("ret")), e.s(")")),
                ),
            ),
            e.ret(e.join(e.v("parts"), "")),
        ),
    )
    method(
        e,
        x,
        "wmod",
        "data",
        e.rec(
            e.p("name", str_(e)),
            e.p("bytes", e.list_type(int_t(e))),
            e.p("relocs", e.list_type(t(e, "wreloc"))),
        ),
        str_(e),
        e.seq(
            e.let(
                "dname",
                e.call_m(
                    outer(e),
                    "data_at",
                    e.rec(
                        e.p("name", e.call_m(outer(e), "mint", a(e, "name"))),
                        e.p("bytes", a(e, "bytes")),
                        e.p("size", e.fld(a(e, "bytes"), "len")),
                        e.p("align", e.int_of(4)),
                        e.p("relocs", a(e, "relocs")),
                    ),
                ),
            ),
            e.ret(e.v("dname")),
        ),
    )
    method(
        e,
        x,
        "wmod",
        "data_push",
        e.rec(
            e.p("bytes", e.list_type(int_t(e))),
            e.p("width", int_t(e)),
            e.p("min", e.types_double()),
            e.p("max", e.types_double()),
            e.p("value", e.types_double()),
        ),
        e.list_type(int_t(e)),
        e.seq(
            e.let("d", a(e, "value")),
            e.if_only(
                e.not_(
                    e.eq(
                        e.call_m(
                            e.call_m(e.v("d"), "trunc", e.mb.types_long()),
                            "to_float",
                            e.types_double(),
                        ),
                        e.v("d"),
                    )
                ),
                e.mb.panic(
                    e.cat(
                        e.s("wasm: data element "),
                        to_str(e, e.v("d")),
                        e.s(" is not integral"),
                    )
                ),
            ),
            e.if_only(
                or_b(
                    e,
                    e.mb.operator_lt(e.v("d"), a(e, "min")),
                    e.mb.operator_gt(e.v("d"), a(e, "max")),
                ),
                e.mb.panic(
                    e.cat(
                        e.s("wasm: data element "),
                        to_str(e, e.v("d")),
                        e.s(" is out of range"),
                    )
                ),
            ),
            e.let("lv", e.rec(e.p("v", e.call_m(e.v("d"), "trunc", e.mb.types_long())))),
            e.let("k", e.rec(e.p("i", e.int_of(0)))),
            e.foreach(
                e.list_new(
                    int_t(e),
                    e.int_of(0),
                    e.int_of(1),
                    e.int_of(2),
                    e.int_of(3),
                    e.int_of(4),
                    e.int_of(5),
                    e.int_of(6),
                    e.int_of(7),
                ),
                "_",
                e.if_only(
                    e.mb.operator_lt(e.fld(e.v("k"), "i"), a(e, "width")),
                    e.seq(
                        push(
                            e,
                            a(e, "bytes"),
                            e.call_m(
                                e.mb.operator_and(
                                    e.fld(e.v("lv"), "v"),
                                    e.mb.as_(num(e, 255), e.mb.types_long()),
                                ),
                                "wrap",
                                int_t(e),
                            ),
                        ),
                        e.mb.set(
                            e.fld(e.v("lv"), "v"),
                            e.mb.operator_ushr(e.fld(e.v("lv"), "v"), e.mb.as_(num(e, 8), int_t(e))),
                        ),
                        e.incr(e.fld(e.v("k"), "i")),
                    ),
                ),
            ),
            e.ret(a(e, "bytes")),
        ),
    )
    method(
        e,
        x,
        "wmod",
        "cstr",
        str_(e),
        str_(e),
        e.seq(
            e.let("bytes", e.list_new(int_t(e))),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), e.v("arg")),
                "b",
                push(
                    e,
                    e.v("bytes"),
                    e.mb.operator_and(e.mb.as_(e.v("b"), e.mb.types_int()), num(e, 255)),
                ),
            ),
            push(e, e.v("bytes"), e.int_of(0)),
            e.ret(
                e.call_m(
                    outer(e),
                    "data",
                    e.rec(
                        e.p("name", e.s("str")),
                        e.p("bytes", e.v("bytes")),
                        e.p("relocs", e.list_new(lt(e, "wreloc"))),
                    ),
                )
            ),
        ),
    )
    x.append(
        e.method_impl(
            e.v("wmod"),
            "meta",
            t(e, "wmeta"),
            e.option_type_none(),
            e.stage(
                e.match_of(
                    e.call_m(e.v("arg"), "k", e.tup()),
                    "m",
                    None,
                    e.p(
                        "dep",
                        e.seq(
                            e.let(
                                "key",
                                e.match_of(
                                    e.call_m(e.fld(e.v("m"), "dep"), "k", e.tup()),
                                    "p",
                                    None,
                                    e.p(
                                        "import",
                                        e.cat(
                                            e.s("import "),
                                            _p(e, "module"),
                                            e.s(" "),
                                            _p(e, "name"),
                                            e.call_m(outer(e), "sig_ir", _p(e, "ty")),
                                        ),
                                    ),
                                ),
                            ),
                            e.let("dup", e.rec(e.p("v", e.int_of(0)))),
                            e.foreach(
                                in_(e, "dep_keys"),
                                "k0",
                                e.if_only(
                                    e.eq(e.v("k0"), e.v("key")),
                                    e.mb.set(e.fld(e.v("dup"), "v"), num(e, 1)),
                                ),
                            ),
                            e.if_only(
                                e.eq(e.fld(e.v("dup"), "v"), num(e, 0)),
                                e.seq(
                                    push(e, in_(e, "dep_keys"), e.v("key")),
                                    push(e, in_(e, "meta"), e.v("arg")),
                                ),
                            ),
                        ),
                    ),
                    e.p("other", push(e, in_(e, "meta"), e.v("arg"))),
                )
            ),
        )
    )
    _def_render_state(e, x)
    method(
        e,
        x,
        "wmod",
        "frame",
        loc_t(e),
        int_t(e),
        e.call_m(in_(e, "frames"), "index", e.v("arg")),
    )
    method(
        e,
        x,
        "wmod",
        "render_insts",
        e.rec(
            e.p("insts", _insts_t(e)),
            e.p("locals", e.list_type(t(e, "wlocal"))),
            e.p("frame", int_t(e)),
            e.p("fp", _opt_str_t(e)),
        ),
        _rendered_t(e),
        e.seq(
            e.let(
                "r",
                mk(
                    e,
                    "wrs",
                    e.p("mod", outer(e)),
                    e.p("out", e.list_new(str_(e))),
                    e.p("okey", e.list_new(int_t(e))),
                    e.p("ilocs", e.list_new(loc_t(e))),
                    e.p("rat", e.list_new(int_t(e))),
                    e.p("rkind", e.list_new(str_(e))),
                    e.p("rsym", e.list_new(str_(e))),
                    e.p("used", e.list_new(str_(e))),
                    e.p("uses", e.map_new(str_(e), lt(e, "wuse"))),
                    e.p("pn", e.list_new(lt(e, "wpend"))),
                    e.p("sets", e.list_new(lt(e, "wblock"))),
                    e.p("blocks", e.list_new(lt(e, "wblock"))),
                    e.p(
                        "regions",
                        e.list_new(
                            lt(e, "wregion"),
                            mk(
                                e,
                                "wregion",
                                e.p("depth", e.int_of(0)),
                                e.p("start", e.int_of(0)),
                                e.p("results", e.int_of(0)),
                                e.p("closed", e.b(False)),
                            ),
                        ),
                    ),
                    e.p("n", e.int_of(0)),
                    e.p("h", e.int_of(0)),
                    e.p("depth", e.int_of(0)),
                    e.p("ckey", e.int_of(-1)),
                ),
            ),
            e.foreach(a(e, "locals"), "l", _rs(e, "add_use", e.call_m(e.v("l"), "name", e.tup()))),
            e.if_only(
                e.fld(a(e, "fp"), "is_some"),
                e.seq(
                    _count_name(e, e.fld(a(e, "fp"), "value")),
                    _count_name(e, e.fld(a(e, "fp"), "value")),
                ),
            ),
            e.foreach(
                a(e, "insts"),
                "c0",
                e.match_of(
                    e.call_m(e.v("c0"), "k", e.tup()),
                    "p",
                    e.seq(),
                    e.p("if", _count_use(e, _p(e, "cond"))),
                    e.p(
                        "binop",
                        e.seq(_count_use(e, _p(e, "a")), _count_use(e, _p(e, "b"))),
                    ),
                    e.p(
                        "cmp",
                        e.seq(_count_use(e, _p(e, "a")), _count_use(e, _p(e, "b"))),
                    ),
                    e.p("unop", _count_use(e, _p(e, "a"))),
                    e.p("conv", _count_use(e, _p(e, "a"))),
                    e.p("load", _count_name(e, _p(e, "name"))),
                    e.p("mload", _count_use(e, _p(e, "addr"))),
                    e.p("store", _count_use(e, _p(e, "val"))),
                    e.p(
                        "mstore",
                        e.seq(_count_name(e, _p(e, "addr")), _count_use(e, _p(e, "val"))),
                    ),
                    e.p("mgrow", _count_use(e, _p(e, "a"))),
                    e.p("msize", e.seq()),
                    e.p("trap", e.seq()),
                    e.p(
                        "mcopy",
                        e.seq(
                            _count_use(e, _p(e, "dst")),
                            _count_use(e, _p(e, "src")),
                            _count_use(e, _p(e, "n")),
                        ),
                    ),
                    e.p(
                        "mfill",
                        e.seq(
                            _count_use(e, _p(e, "dst")),
                            _count_use(e, _p(e, "val")),
                            _count_use(e, _p(e, "n")),
                        ),
                    ),
                    e.p("push", _count_use(e, _p(e, "val"))),
                    e.p("call", e.foreach(_p(e, "args"), "ax", _count_use(e, e.v("ax")))),
                    e.p(
                        "call_indirect",
                        e.seq(
                            e.foreach(_p(e, "args"), "ax", _count_use(e, e.v("ax"))),
                            _count_use(e, _p(e, "index")),
                        ),
                    ),
                    e.p(
                        "ret",
                        e.if_only(
                            e.fld(_p(e, "val"), "is_some"),
                            _count_use(e, e.fld(_p(e, "val"), "value")),
                        ),
                    ),
                ),
            ),
            *_frame_enter(e, a(e, "frame"), a(e, "fp")),
            e.foreach(
                a(e, "insts"),
                "i0",
                e.seq(
                    _rs(e, "at", e.call_m(e.v("i0"), "loc", e.tup())),
                    e.match_of(
                        e.call_m(e.v("i0"), "k", e.tup()),
                        "p",
                        None,
                        e.p("label", _rs(e, "label", _p(e, "name"))),
                        e.p(
                            "br",
                            _rs(
                                e,
                                "control",
                                e.rec(
                                    e.p("delta", e.int_of(0)),
                                    e.p("text", e.cat(e.s("br "), _p(e, "name"))),
                                ),
                            ),
                        ),
                        e.p(
                            "if",
                            e.seq(
                                _rs_ops(e, _p(e, "cond")),
                                count_let(e, "nres"),
                                e.if_only(
                                    e.fld(_p(e, "ty"), "is_some"),
                                    e.foreach(
                                        hf_rec(
                                            e,
                                            "h_flat_types",
                                            e.p("xx", e.call_m(outer(e), "xx", e.tup())),
                                            e.p("ty", e.fld(_p(e, "ty"), "value")),
                                        ),
                                        "_",
                                        e.incr(e.fld(e.v("nres"), "v")),
                                    ),
                                ),
                                _rs(
                                    e,
                                    "open_if",
                                    e.rec(
                                        e.p(
                                            "text",
                                            e.if_else(
                                                e.fld(_p(e, "ty"), "is_some"),
                                                e.cat(
                                                    e.s("if (result "),
                                                    _ir_of(e, e.fld(_p(e, "ty"), "value")),
                                                    e.s(")"),
                                                ),
                                                e.dstr("if"),
                                            ),
                                        ),
                                        e.p("results", e.fld(e.v("nres"), "v")),
                                    ),
                                ),
                            ),
                        ),
                        e.p("loop", _rs(e, "open_loop", _p(e, "name"))),
                        e.p("else", _rs0(e, "else_")),
                        e.p("end", _rs0(e, "end_if")),
                        e.p(
                            "mgrow",
                            e.seq(
                                _rs_ops(e, _p(e, "a")),
                                _rs_line(e, 0, e.s("memory.grow")),
                                _rs(e, "set_local", _p(e, "res")),
                            ),
                        ),
                        e.p(
                            "msize",
                            e.seq(
                                _rs_line(e, 1, e.s("memory.size")),
                                _rs(e, "set_local", _p(e, "res")),
                            ),
                        ),
                        e.p("trap", _rs_line(e, 0, e.s("unreachable"))),
                        e.p(
                            "mfill",
                            e.seq(
                                _rs_ops(e, _p(e, "dst"), _p(e, "val"), _p(e, "n")),
                                _rs_line(e, -3, e.s("memory.fill")),
                            ),
                        ),
                        e.p(
                            "mcopy",
                            e.seq(
                                _rs_ops(e, _p(e, "dst"), _p(e, "src"), _p(e, "n")),
                                _rs_line(e, -3, e.s("memory.copy")),
                            ),
                        ),
                        e.p(
                            "binop",
                            e.seq(
                                _rs_ops(e, _p(e, "a"), _p(e, "b")),
                                _rs_line(
                                    e,
                                    -1,
                                    _ir_of(e, _wv_ty(e, _p(e, "a"))),
                                    e.s("."),
                                    _p(e, "op"),
                                ),
                                _rs(e, "set_local", _p(e, "res")),
                            ),
                        ),
                        e.p(
                            "cmp",
                            e.seq(
                                _rs_ops(e, _p(e, "a"), _p(e, "b")),
                                _rs_line(
                                    e,
                                    -1,
                                    _ir_of(e, _wv_ty(e, _p(e, "a"))),
                                    e.s("."),
                                    _p(e, "op"),
                                ),
                                _rs(e, "set_local", _p(e, "res")),
                            ),
                        ),
                        e.p(
                            "unop",
                            e.seq(
                                _rs_ops(e, _p(e, "a")),
                                _rs_line(
                                    e,
                                    0,
                                    _ir_of(e, _wv_ty(e, _p(e, "a"))),
                                    e.s("."),
                                    _p(e, "op"),
                                ),
                                _rs(e, "set_local", _p(e, "res")),
                            ),
                        ),
                        e.p(
                            "conv",
                            e.seq(
                                _rs_ops(e, _p(e, "a")),
                                _rs_line(e, 0, _p(e, "op")),
                                _rs(e, "set_local", _p(e, "res")),
                            ),
                        ),
                        e.p(
                            "load",
                            e.seq(
                                _rs_ops(e, _wval_local(e, _p(e, "ty"), _p(e, "name"))),
                                _rs(e, "set_local", _p(e, "res")),
                            ),
                        ),
                        e.p(
                            "mload",
                            e.seq(
                                _rs_ops(e, _p(e, "addr")),
                                _rs_line(
                                    e,
                                    0,
                                    e.call_m(outer(e), "load_op", _p(e, "ty")),
                                    e.s(" offset="),
                                    to_str(e, _p(e, "offset")),
                                ),
                                _rs(e, "set_local", _p(e, "res")),
                            ),
                        ),
                        e.p(
                            "store",
                            e.seq(
                                _rs_ops(e, _p(e, "val")),
                                _rs(e, "set_local", _p(e, "name")),
                            ),
                        ),
                        e.p(
                            "mstore",
                            e.seq(
                                _rs_ops(
                                    e,
                                    _wval_local(e, _int_ty(e, "i32"), _p(e, "addr")),
                                    _p(e, "val"),
                                ),
                                _rs_line(
                                    e,
                                    -2,
                                    e.call_m(outer(e), "store_op", _p(e, "ty")),
                                    e.s(" offset="),
                                    to_str(e, _p(e, "offset")),
                                ),
                            ),
                        ),
                        e.p("push", _rs_ops(e, _p(e, "val"))),
                        e.p("setl", _rs(e, "set_local", _p(e, "name"))),
                        e.p("meta", e.seq()),
                        e.p(
                            "call",
                            e.seq(
                                count_let(e, "na"),
                                e.foreach(
                                    _p(e, "args"),
                                    "ax",
                                    e.foreach(
                                        _wv_flat(e, e.v("ax")),
                                        "_",
                                        e.incr(e.fld(e.v("na"), "v")),
                                    ),
                                ),
                                _rs(e, "ops", _p(e, "args")),
                                _rs(
                                    e,
                                    "call",
                                    e.rec(
                                        e.p("fn", e.call_m(_p(e, "fn"), "ref", e.tup())),
                                        e.p("nargs", e.fld(e.v("na"), "v")),
                                        e.p("res", _p(e, "res")),
                                    ),
                                ),
                            ),
                        ),
                        e.p(
                            "call_indirect",
                            e.seq(
                                count_let(e, "na"),
                                e.foreach(
                                    _p(e, "args"),
                                    "ax",
                                    e.foreach(
                                        _wv_flat(e, e.v("ax")),
                                        "_",
                                        e.incr(e.fld(e.v("na"), "v")),
                                    ),
                                ),
                                _rs(e, "ops", _p(e, "args")),
                                _rs_ops(e, _p(e, "index")),
                                _rs(
                                    e,
                                    "call_indirect",
                                    e.rec(
                                        e.p("sig", _p(e, "sig")),
                                        e.p(
                                            "nargs",
                                            e.mb.operator_add(e.fld(e.v("na"), "v"), e.int_of(1)),
                                        ),
                                        e.p("res", _p(e, "res")),
                                    ),
                                ),
                            ),
                        ),
                        e.p(
                            "ret",
                            e.seq(
                                e.if_only(
                                    e.fld(_p(e, "val"), "is_some"),
                                    _rs_ops(e, e.fld(_p(e, "val"), "value")),
                                ),
                                *_frame_leave(e, a(e, "frame"), a(e, "fp")),
                                _rs(
                                    e,
                                    "control",
                                    e.rec(
                                        e.p("delta", e.int_of(0)),
                                        e.p("text", e.s("return")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            *_frame_leave(e, a(e, "frame"), a(e, "fp")),
            e.let("fin", _rs0(e, "finish")),
            # the locals the lines use, declared first (a parameter is declared by the signature)
            *_rendered_lets(e),
            e.foreach(
                a(e, "locals"),
                "l",
                e.if_only(
                    e.not_(e.call_m(e.v("l"), "param", e.tup())),
                    e.seq(
                        e.let("hit", e.rec(e.p("v", e.int_of(0)))),
                        e.foreach(
                            e.fld(e.v("fin"), "used"),
                            "u0",
                            e.if_only(
                                e.eq(e.v("u0"), e.call_m(e.v("l"), "name", e.tup())),
                                e.mb.set(e.fld(e.v("hit"), "v"), num(e, 1)),
                            ),
                        ),
                        e.if_only(
                            e.eq(e.fld(e.v("hit"), "v"), num(e, 1)),
                            _fin_bare(
                                e,
                                e.cat(
                                    e.s("(local "),
                                    e.call_m(e.v("l"), "name", e.tup()),
                                    e.s(" "),
                                    _ir_of(e, e.call_m(e.v("l"), "ty", e.tup())),
                                    e.s(")"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            *_rendered_append(e, e.v("fin")),
            _run_flush(e),
            e.ret(_rendered_rec(e)),
        ),
    )
    method(
        e,
        x,
        "wmod",
        "render",
        e.tup(),
        e.call(e.mb.types_eresult(), _render_t(e, t(e, "wmeta"))),
        body(
            e,
            # the layout state is this render's
            e.mb.set(in_(e, "addrs"), e.map_new(str_(e), e.mb.types_int_box())),
            e.mb.set(in_(e, "data_end"), e.int_of(8)),
            e.mb.set(in_(e, "table"), e.list_new(str_(e))),
            e.mb.set(in_(e, "stack"), e.opt_none(int_t(e))),
            # the units and needs to assemble; the gather's errors (a dependency never implemented) are the render's
            *tm.render_gather(e, "wneeds", "wfunc", _render_t(e, lt(e, "wmeta"))),
            # the other builders' imports, merged by key; the data layout: every item once (by name, the order
            # met), each at its alignment; the shadow stack region after the data when any frame uses it
            e.let("items", e.list_new(lt(e, "wdata"))),
            e.let("use_stack", e.rec(e.p("v", dfalse(e)))),
            e.foreach(
                e.v("bs"),
                "b0",
                e.seq(
                    e.if_only(
                        e.not_(e.eq(e.call_m(e.v("b0"), "id", e.tup()), in_(e, "id"))),
                        e.foreach(e.call_m(e.v("b0"), "meta", e.tup()), "m0", e.call_m(outer(e), "meta", e.v("m0"))),
                    ),
                    e.foreach(
                        e.call_m(e.v("b0"), "data", e.tup()),
                        "d0",
                        e.seq(
                            e.let("dn", e.call_m(e.v("d0"), "name", e.tup())),
                            e.if_only(
                                e.not_(e.call_m(in_(e, "addrs"), "has", e.v("dn"))),
                                e.seq(
                                    e.let(
                                        "da", tm.round_up(e, in_(e, "data_end"), e.call_m(e.v("d0"), "align", e.tup()))
                                    ),
                                    e.call_m(in_(e, "addrs"), "put", e.tup(e.v("dn"), e.v("da"))),
                                    e.mb.set(
                                        in_(e, "data_end"),
                                        e.mb.operator_add(e.v("da"), e.call_m(e.v("d0"), "size", e.tup())),
                                    ),
                                    push(e, e.v("items"), e.v("d0")),
                                ),
                            ),
                        ),
                    ),
                    e.if_only(e.call_m(e.v("b0"), "stack", e.tup()), e.mb.set(e.fld(e.v("use_stack"), "v"), e.b(True))),
                ),
            ),
            e.if_only(
                e.fld(e.v("use_stack"), "v"),
                e.seq(
                    e.let("base", tm.round_up(e, in_(e, "data_end"), e.int_of(16))),
                    e.mb.set(in_(e, "stack"), e.opt_some(int_t(e), e.v("base"))),
                    e.mb.set(in_(e, "data_end"), e.mb.operator_add(e.v("base"), e.int_of(STACK_SIZE))),
                ),
            ),
            # the units: each under its frame annotation, every line with a location annotated with that location's
            # frame (a line of its own: binaryen reads `;;@ file:line:col` before an instruction), every line awaiting
            # a relocation given its immediate (the table grows as references render)
            e.let("fout", e.list_new(str_(e))),
            e.foreach(
                e.v("units"),
                "u",
                e.seq(
                    e.let("all", e.list_new(str_(e))),
                    e.let("locs", e.call_m(e.v("u"), "locs", e.tup())),
                    e.let("runs", e.call_m(e.v("u"), "runs", e.tup())),
                    e.let("ra", e.call_m(e.v("u"), "rel_at", e.tup())),
                    e.let("rk", e.call_m(e.v("u"), "rel_kind", e.tup())),
                    e.let("rs", e.call_m(e.v("u"), "rel_sym", e.tup())),
                    # the runs walked (`_rendered_fields`): `k` lines left in the current run, `ann` its annotation
                    # line (empty for a structural run); `rj` the relocations met so far
                    e.let(
                        "rw",
                        e.rec(
                            e.p("i", e.int_of(0)),
                            e.p("ri", e.int_of(0)),
                            e.p("li", e.int_of(0)),
                            e.p("k", e.int_of(0)),
                            e.p("ann", e.dstr("")),
                            e.p("rj", e.int_of(0)),
                        ),
                    ),
                    e.foreach(
                        e.call_m(e.v("u"), "lines", e.tup()),
                        "l",
                        e.seq(
                            e.if_only(
                                e.eq(e.fld(e.v("rw"), "k"), e.int_of(0)),
                                e.seq(
                                    e.let("r", e.call_m(e.v("runs"), "get", e.fld(e.v("rw"), "ri"))),
                                    e.incr(e.fld(e.v("rw"), "ri")),
                                    e.if_else(
                                        e.mb.operator_gt(e.v("r"), e.int_of(0)),
                                        e.seq(
                                            e.mb.set(e.fld(e.v("rw"), "k"), e.v("r")),
                                            e.mb.set(
                                                e.fld(e.v("rw"), "ann"),
                                                e.cat(
                                                    e.s("    "),
                                                    _annotation(
                                                        e,
                                                        e.call_m(
                                                            outer(e),
                                                            "frame",
                                                            e.call_m(e.v("locs"), "get", e.fld(e.v("rw"), "li")),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                            e.incr(e.fld(e.v("rw"), "li")),
                                        ),
                                        e.seq(
                                            e.mb.set(e.fld(e.v("rw"), "k"), e.mb.operator_sub(e.int_of(0), e.v("r"))),
                                            e.mb.set(e.fld(e.v("rw"), "ann"), e.dstr("")),
                                        ),
                                    ),
                                ),
                            ),
                            e.if_only(
                                e.not_(e.eq(e.fld(e.v("rw"), "ann"), e.s(""))),
                                push(e, e.v("all"), e.fld(e.v("rw"), "ann")),
                            ),
                            e.let("imm", e.rec(e.p("v", e.dstr("")))),
                            e.if_only(
                                e.mb.operator_lt(e.fld(e.v("rw"), "rj"), e.fld(e.v("ra"), "len")),
                                e.if_only(
                                    e.eq(e.call_m(e.v("ra"), "get", e.fld(e.v("rw"), "rj")), e.fld(e.v("rw"), "i")),
                                    e.seq(
                                        e.let("rsym", e.call_m(e.v("rs"), "get", e.fld(e.v("rw"), "rj"))),
                                        e.mb.set(
                                            e.fld(e.v("imm"), "v"),
                                            to_str(
                                                e,
                                                e.if_else(
                                                    e.eq(
                                                        e.call_m(e.v("rk"), "get", e.fld(e.v("rw"), "rj")), e.s("table")
                                                    ),
                                                    e.call_m(outer(e), "table_index", e.v("rsym")),
                                                    e.call_m(outer(e), "addr_of", e.v("rsym")),
                                                ),
                                            ),
                                        ),
                                        e.incr(e.fld(e.v("rw"), "rj")),
                                    ),
                                ),
                            ),
                            push(e, e.v("all"), e.cat(e.s("    "), e.v("l"), e.fld(e.v("imm"), "v"))),
                            e.mb.set(e.fld(e.v("rw"), "k"), e.mb.operator_sub(e.fld(e.v("rw"), "k"), e.int_of(1))),
                            e.incr(e.fld(e.v("rw"), "i")),
                        ),
                    ),
                    push(
                        e,
                        e.v("fout"),
                        e.cat(
                            e.s("  "),
                            _annotation(e, e.call_m(outer(e), "frame", e.call_m(e.v("u"), "loc", e.tup()))),
                            e.s("\n  (func $"),
                            e.call_m(e.v("u"), "sym", e.tup()),
                            e.join(e.call_m(e.v("u"), "sig", e.tup()), ""),
                            e.s("\n"),
                            e.join(e.v("all"), "\n"),
                            e.s("\n  )"),
                        ),
                    ),
                ),
            ),
            # the data segments, relocations patched: a table relocation is the symbol's index, an address one the
            # item's address (little-endian i32s)
            e.let("printable", printable_bytes_map),
            e.let("dout", e.list_new(str_(e))),
            e.foreach(
                e.v("items"),
                "d0",
                e.seq(
                    e.let("parts", e.list_new(str_(e))),
                    e.let("bi", e.rec(e.p("i", e.int_of(0)))),
                    e.foreach(
                        e.call_m(e.v("d0"), "bytes", e.tup()),
                        "b",
                        e.seq(
                            e.let("bv", e.rec(e.p("v", e.v("b")))),
                            e.foreach(
                                e.call_m(e.v("d0"), "relocs", e.tup()),
                                "r0",
                                e.seq(
                                    e.let("rat", e.call_m(e.v("r0"), "at", e.tup())),
                                    e.if_only(
                                        and_b(
                                            e,
                                            e.mb.operator_ge(e.fld(e.v("bi"), "i"), e.v("rat")),
                                            e.mb.operator_lt(
                                                e.fld(e.v("bi"), "i"), e.mb.operator_add(e.v("rat"), e.int_of(4))
                                            ),
                                        ),
                                        e.seq(
                                            e.let(
                                                "rv",
                                                e.if_else(
                                                    e.eq(e.call_m(e.v("r0"), "kind", e.tup()), e.s("table")),
                                                    e.call_m(
                                                        outer(e), "table_index", e.call_m(e.v("r0"), "sym", e.tup())
                                                    ),
                                                    e.call_m(outer(e), "addr_of", e.call_m(e.v("r0"), "sym", e.tup())),
                                                ),
                                            ),
                                            e.mb.set(
                                                e.fld(e.v("bv"), "v"),
                                                e.mb.operator_and(
                                                    e.mb.operator_shr(
                                                        e.v("rv"),
                                                        e.mb.operator_mul(
                                                            e.int_of(8),
                                                            e.mb.operator_sub(e.fld(e.v("bi"), "i"), e.v("rat")),
                                                        ),
                                                    ),
                                                    e.int_of(255),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            push(e, e.v("parts"), e.call_m(e.v("printable"), "get", to_str(e, e.fld(e.v("bv"), "v")))),
                            e.incr(e.fld(e.v("bi"), "i")),
                        ),
                    ),
                    e.if_only(
                        e.mb.operator_gt(e.fld(e.v("parts"), "len"), e.int_of(0)),
                        push(
                            e,
                            e.v("dout"),
                            e.cat(
                                e.s("  (data (i32.const "),
                                to_str(e, e.call_m(outer(e), "addr_of", e.call_m(e.v("d0"), "name", e.tup()))),
                                e.s(') "'),
                                e.join(e.v("parts"), ""),
                                e.s('")'),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("out", e.list_new(str_(e))),
            push(e, e.v("out"), e.s("(module")),
            e.foreach(
                in_(e, "meta"),
                "m0",
                e.match_of(
                    e.call_m(e.v("m0"), "k", e.tup()),
                    "m",
                    None,
                    e.p(
                        "dep",
                        e.match_of(
                            e.call_m(e.fld(e.v("m"), "dep"), "k", e.tup()),
                            "p",
                            None,
                            e.p(
                                "import",
                                push(
                                    e,
                                    e.v("out"),
                                    e.cat(
                                        e.s('  (import "'),
                                        _p(e, "module"),
                                        e.s('" "'),
                                        _p(e, "name"),
                                        e.s('" (func $'),
                                        _p(e, "name"),
                                        e.call_m(outer(e), "sig_ir", _p(e, "ty")),
                                        e.s("))"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.p("other", e.seq()),
                ),
            ),
            push(
                e,
                e.v("out"),
                e.cat(
                    e.s('  (memory (export "memory") '),
                    to_str(
                        e,
                        e.mb.operator_add(
                            e.mb.operator_div(in_(e, "data_end"), e.int_of(65536)),
                            e.int_of(1),
                        ),
                    ),
                    e.s(")"),
                ),
            ),
            e.if_only(
                e.fld(in_(e, "stack"), "is_some"),
                push(
                    e,
                    e.v("out"),
                    e.cat(
                        e.s("  (global $__sp (mut i32) (i32.const "),
                        to_str(
                            e,
                            e.mb.operator_add(e.fld(in_(e, "stack"), "value"), e.int_of(STACK_SIZE)),
                        ),
                        e.s("))"),
                    ),
                ),
            ),
            e.foreach(e.v("dout"), "l", push(e, e.v("out"), e.v("l"))),
            e.if_only(
                e.mb.operator_gt(e.fld(in_(e, "table"), "len"), e.int_of(0)),
                e.seq(
                    push(
                        e,
                        e.v("out"),
                        e.cat(
                            e.s('  (table (export "table") '),
                            to_str(e, e.fld(in_(e, "table"), "len")),
                            e.s(" funcref)"),
                        ),
                    ),
                    push(
                        e,
                        e.v("out"),
                        e.cat(
                            e.s("  (elem (i32.const 0) "),
                            e.join(in_(e, "table"), " "),
                            e.s(")"),
                        ),
                    ),
                ),
            ),
            e.foreach(e.v("fout"), "f", push(e, e.v("out"), e.v("f"))),
            e.foreach(
                e.v("units"),
                "u",
                e.if_only(
                    e.call_m(e.v("u"), "public", e.tup()),
                    push(
                        e,
                        e.v("out"),
                        e.cat(
                            e.s('  (export "'),
                            e.call_m(e.v("u"), "name", e.tup()),
                            e.s('" (func $'),
                            e.call_m(e.v("u"), "sym", e.tup()),
                            e.s("))"),
                        ),
                    ),
                ),
            ),
            push(e, e.v("out"), e.s(")")),
            e.ret(
                e.eresult_ok(
                    _render_t(e, lt(e, "wmeta")),
                    e.rec(
                        e.p("wat", e.cat(e.join(e.v("out"), "\n"), e.s("\n"))),
                        e.p("meta", in_(e, "meta")),
                        e.p("frames", e.call_m(in_(e, "frames"), "render", e.tup())),
                    ),
                )
            ),
        ),
    )
    # `func`: the function compiled into a builder of its own (its needs are the unit's), its unit taken into this
    # builder's. A public function keeps its name and is exported under it (the name is its interface); any other
    # function's name is a hint, minted into a unique symbol.
    method(
        e,
        x,
        "wmod",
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
            e.if_only(
                a(e, "public"),
                e.foreach(
                    in_(e, "funcs"),
                    "u0",
                    e.if_only(
                        and_b(
                            e,
                            e.call_m(e.v("u0"), "public", e.tup()),
                            e.eq(e.call_m(e.v("u0"), "sym", e.tup()), a(e, "name")),
                        ),
                        ret_m(
                            e,
                            e.eresult_err(
                                str_(e),
                                e.call(e.eval_builtin("expr_loc"), a(e, "body")),
                                e.cat(e.s("public function "), a(e, "name"), e.s(" is defined twice")),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("c", e.call_m(outer(e), "child", tm.fresh_unique(e))),
            e.let(
                "r",
                e.call_m(
                    e.v("c"),
                    "func_at",
                    e.rec(
                        e.p(
                            "sym",
                            e.if_else(
                                a(e, "public"),
                                a(e, "name"),
                                e.call_m(outer(e), "mint", a(e, "name")),
                            ),
                        ),
                        *[e.p(f, a(e, f)) for f in ["name", "params", "ty", "body", "public"]],
                    ),
                ),
            ),
            e.foreach(e.call_m(e.v("c"), "funcs", e.tup()), "u0", push(e, in_(e, "funcs"), e.v("u0"))),
            e.ret(e.v("r")),
        ),
    )
    # `func_at`: the function defined under the symbol `sym` (minted by `func`; a dependency's by its identity),
    # compiled in this builder (one function per builder: `func` and `tm.dep_compile` make one) and recorded as a unit
    # on `funcs`.
    method(
        e,
        x,
        "wmod",
        "func_at",
        e.rec(
            e.p("sym", str_(e)),
            e.p("name", str_(e)),
            e.p("params", e.list_type(str_(e))),
            e.p("ty", ty(e)),
            e.p("body", e.mb.types_expr()),
            e.p("public", bool_t(e)),
        ),
        er_str_t(e),
        body(
            e,
            e.let("fname", a(e, "sym")),
            e.let("loc", e.call(e.eval_builtin("expr_loc"), a(e, "body"))),
            e.let("ptypes", acc(e, in_(e, "xx", "value"), a(e, "ty"), "wfn", "params")),
            e.let("fret", acc(e, in_(e, "xx", "value"), a(e, "ty"), "wfn", "ret")),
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
            e.let("out", _insts_new(e)),
            # The function's own context first: its parameters bind in its body (`eval.scope_body`), not the module's.
            e.let("vx", e.call(e.eval_builtin("eval_context"), e.tup())),
            e.let(
                "tgt",
                mk(e, "wtarget", e.p("mod", outer(e)), e.p("fret", e.opt_some(e.mb.eval_type(), e.v("fret")))),
            ),
            e.let(
                "pctx",
                e.call(
                    e.eval_builtin("expr_context"),
                    e.rec(
                        e.p(
                            "scope",
                            e.call(
                                e.eval_builtin("scope"),
                                e.rec(
                                    e.p("vx", e.v("vx")),
                                    e.p("entries", e.map_new(e.mb.types_constkey(), e.mb.eval_binding())),
                                ),
                            ),
                        ),
                        e.p("target", e.mb.as_(e.v("tgt"), e.mb.eval_target())),
                        e.p("vx", e.v("vx")),
                        e.p("exception_type", e.mb.opt_none_type()),
                    ),
                ),
            ),
            e.let("entries", e.map_new(e.mb.types_constkey(), e.mb.eval_binding())),
            e.let("pi", e.rec(e.p("i", e.int_of(0)))),
            e.let("sig", e.list_new(str_(e))),
            e.let("ak", e.rec(e.p("i", e.int_of(0)))),
            # every parameter is bound, then the body's result cast and every parameter dropped, before any failure
            # leaves: the errors of all of them are the compile's
            gather_let(e, "__fac"),
            e.foreach(
                e.v("ptypes"),
                "pty",
                e.seq(
                    # A tuple parameter is one wasm parameter per flattened component.
                    e.let("slots", e.list_new(str_(e))),
                    e.foreach(
                        hf_rec(
                            e,
                            "h_flat_types",
                            e.p("xx", in_(e, "xx", "value")),
                            e.p("ty", e.v("pty")),
                        ),
                        "fty",
                        e.seq(
                            e.let("an", e.cat(e.s("$a"), to_str(e, e.fld(e.v("ak"), "i")))),
                            e.incr(e.fld(e.v("ak"), "i")),
                            push(e, e.v("slots"), e.v("an")),
                            push(
                                e,
                                e.v("sig"),
                                e.cat(
                                    e.s(" (param "),
                                    e.v("an"),
                                    e.s(" "),
                                    _ir_of(e, e.v("fty")),
                                    e.s(")"),
                                ),
                            ),
                            push(
                                e,
                                in_(e, "locals"),
                                mk(
                                    e,
                                    "wlocal",
                                    e.p("name", e.v("an")),
                                    e.p("ty", e.v("fty")),
                                    e.p("param", e.b(True)),
                                ),
                            ),
                        ),
                    ),
                    e.mb.labeled(
                        "__fab",
                        e.call_m(
                            e.v("entries"),
                            "put",
                            e.tup(
                                e.call_m(e.v("pnames"), "get", to_str(e, e.fld(e.v("pi"), "i"))),
                                unwrap_or(
                                    e,
                                    bim(
                                        e,
                                        e.mb.eval_aspect_initial_bind(),
                                        "initial_bind",
                                        lookup_v(
                                            e,
                                            e.v("pctx"),
                                            e.v("pty"),
                                            e.mb.eval_aspect_initial_bind(),
                                        ),
                                        e.rec(
                                            e.p("xx", e.v("pctx")),
                                            e.p("loc", e.v("loc")),
                                            e.p(
                                                "slot",
                                                mk(
                                                    e,
                                                    "wparam",
                                                    e.p("ty", e.v("pty")),
                                                    e.p("slots", e.v("slots")),
                                                ),
                                            ),
                                        ),
                                    ),
                                    fail_collect(e, "__fac", e.mb.return_label("__fab")),
                                ),
                            ),
                        ),
                    ),
                    e.incr(e.fld(e.v("pi"), "i")),
                ),
            ),
            fail_gathered(e, "__fac", _fail_er(e, str_(e), e.v("loc"))),
            e.let("is_void", has(e, in_(e, "xx", "value"), e.v("fret"), "wvoid")),
            e.if_only(
                e.not_(e.v("is_void")),
                push(
                    e,
                    e.v("sig"),
                    e.cat(e.s(" (result "), _ir_of(e, e.v("fret")), e.s(")")),
                ),
            ),
            e.let("vx", e.call(e.eval_builtin("eval_context"), e.tup())),
            e.let(
                "sc",
                e.call(
                    e.eval_builtin("scope_nested"),
                    e.rec(e.p("xx", e.v("pctx")), e.p("entries", e.v("entries"))),
                ),
            ),
            e.let(
                "tgt",
                mk(
                    e,
                    "wtarget",
                    e.p("mod", outer(e)),
                    e.p("fret", e.opt_some(e.mb.eval_type(), e.v("fret"))),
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
            e.let(
                "r",
                _unwrap_s(
                    e,
                    e.call(
                        e.mb.eval_const_eval_function(),
                        e.rec(e.p("xx", e.v("ctx")), e.p("staged", a(e, "body"))),
                    ),
                ),
            ),
            e.let("ended", cve_ended(e, e.v("r"))),
            tm.fn_result_check(
                e,
                in_(e, "xx", "value"),
                e.v("loc"),
                e.v("r"),
                lambda errs: ret_m(e, e.eresult_errs(str_(e), errs)),
            ),
            # The body's result (its last value, or what its returns yielded) is cast to the declared result type.
            e.if_only(
                and_b(e, e.v("is_void"), _is_wasm(e, e.v("ctx"), e.v("r"))),
                ret_m(
                    e,
                    e.eresult_err(str_(e), e.v("loc"), e.s("void function body yields a value")),
                ),
            ),
            # An ended body (every path returned or trapped) needs no fall-through value: what its returns yielded
            # is cast; one that falls through without a value does not return.
            e.let(
                "need_cast",
                and_b(
                    e,
                    e.not_(e.v("is_void")),
                    or_b(e, e.not_(e.v("ended")), cve_has(e, e.v("r"))),
                ),
            ),
            e.if_only(
                and_b(
                    e,
                    e.not_(e.v("is_void")),
                    and_b(e, e.not_(e.v("ended")), e.not_(cve_has(e, e.v("r")))),
                ),
                ret_m(
                    e,
                    e.eresult_err(
                        str_(e),
                        e.v("loc"),
                        e.cat(
                            e.s("function "),
                            e.v("fname"),
                            e.s(": body yields no value but the function returns "),
                            bim0(e, e.mb.eval_type(), "desc", e.v("fret")),
                            e.s(" (ended: "),
                            to_str(e, e.if_else(e.v("ended"), e.int_of(1), e.int_of(0))),
                            e.s(")"),
                        ),
                    ),
                ),
            ),
            e.let(
                "v_o",
                e.mb.labeled(
                    "__fav",
                    e.seq(
                        e.let(
                            "v",
                            unwrap_or(
                                e,
                                e.if_else(
                                    e.v("need_cast"),
                                    as_er(
                                        e,
                                        _operand(
                                            e,
                                            e.v("ctx"),
                                            e.v("loc"),
                                            outer(e),
                                            e.v("fret"),
                                            e.v("r"),
                                        ),
                                        cve_t(e),
                                    ),
                                    ok_cve(e, e.v("r")),
                                ),
                                fail_collect(e, "__fac", e.mb.return_to("__fav", e.opt_none(cve_t(e)))),
                            ),
                        ),
                        e.mb.return_to("__fav", e.opt_some(cve_t(e), e.v("v"))),
                    ),
                ),
            ),
            # The callee owns its parameters: when the body falls through, drop them, last first (an exit inside the
            # body dropped them through its cleanup chain). The drops are collected by position and emitted in reverse
            # (after the result's code).
            e.let("drops", e.map_new(str_(e), code_t(e))),
            count_let(e, "pn"),
            count_loop(e, "pn", e.v("entries")),
            e.if_only(
                e.not_(e.v("ended")),
                e.seq(
                    # The bindings as they stand after the body (a parameter's setter may have replaced its
                    # binding: an owned parameter moved out is dropped as moved), read off the scope's levels by
                    # the parameters' names.
                    e.let("cur", e.map_new(e.mb.types_constkey(), e.mb.eval_binding())),
                    e.foreach(
                        e.fld(e.v("sc"), "levels"),
                        "lv",
                        e.match_of(
                            e.v("lv"),
                            "l",
                            e.seq(),
                            e.p(
                                "entry",
                                e.if_only(
                                    e.fld(e.fld(e.v("l"), "name"), "is_some"),
                                    e.call_m(
                                        e.v("cur"),
                                        "put",
                                        e.tup(
                                            e.fld(e.fld(e.v("l"), "name"), "value"),
                                            e.fld(e.v("l"), "binding"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.let("di", e.rec(e.p("v", e.int_of(0)))),
                    e.foreach(
                        e.v("entries"),
                        "en",
                        e.seq(
                            e.mb.labeled(
                                "__fad",
                                e.call_m(
                                    e.v("drops"),
                                    "put",
                                    e.tup(
                                        to_str(e, e.fld(e.v("di"), "v")),
                                        unwrap_or(
                                            e,
                                            bim(
                                                e,
                                                e.mb.eval_binding(),
                                                "drop",
                                                e.call_m(
                                                    e.v("cur"),
                                                    "get",
                                                    e.fld(e.v("en"), "key"),
                                                ),
                                                e.rec(
                                                    e.p("xx", e.v("ctx")),
                                                    e.p("loc", e.v("loc")),
                                                ),
                                            ),
                                            fail_collect(e, "__fac", e.mb.return_label("__fad")),
                                        ),
                                    ),
                                ),
                            ),
                            e.incr(e.fld(e.v("di"), "v")),
                        ),
                    ),
                ),
            ),
            fail_gathered(e, "__fac", _fail_er(e, str_(e), e.v("loc"))),
            e.let("v", e.fld(e.v("v_o"), "value")),
            append_code(e, e.v("out"), cve_code(e, e.v("v"))),
            e.if_only(
                e.not_(e.v("ended")),
                e.seq(
                    e.let("dj", e.rec(e.p("v", e.int_of(0)))),
                    e.foreach(
                        e.v("entries"),
                        "_",
                        e.seq(
                            append_code(
                                e,
                                e.v("out"),
                                e.call_m(
                                    e.v("drops"),
                                    "get",
                                    to_str(
                                        e,
                                        e.mb.operator_sub(
                                            e.mb.operator_sub(e.fld(e.v("pn"), "v"), e.int_of(1)),
                                            e.fld(e.v("dj"), "v"),
                                        ),
                                    ),
                                ),
                            ),
                            e.incr(e.fld(e.v("dj"), "v")),
                        ),
                    ),
                ),
            ),
            e.if_only(
                e.v("need_cast"),
                push(
                    e,
                    e.v("out"),
                    _inst(
                        e,
                        e.v("loc"),
                        "ret",
                        e.p("val", e.opt_some(lt(e, "wval"), _wval_of(e, e.v("v")))),
                    ),
                ),
            ),
            e.foreach(
                e.v("out"),
                "d0",
                e.match_of(
                    e.call_m(e.v("d0"), "k", e.tup()),
                    "p",
                    e.seq(),
                    e.p("meta", e.call_m(outer(e), "meta", _p(e, "meta"))),
                ),
            ),
            # rendered now, in the builder that compiled it; the assembler resolves its frames and relocations
            e.let(
                "rr",
                e.call_m(
                    outer(e),
                    "render_insts",
                    e.rec(
                        e.p("insts", e.v("out")),
                        e.p("locals", in_(e, "locals")),
                        e.p("frame", tm.round_up(e, in_(e, "frame"), e.int_of(16))),
                        e.p("fp", in_(e, "fp")),
                    ),
                ),
            ),
            push(
                e,
                in_(e, "funcs"),
                mk(
                    e,
                    "wfunc",
                    e.p("sym", e.v("fname")),
                    e.p("name", a(e, "name")),
                    e.p("public", a(e, "public")),
                    e.p("sig", e.v("sig")),
                    *[e.p(n, e.fld(e.v("rr"), n)) for n, _ in _rendered_fields(e)],
                    e.p("loc", e.v("loc")),
                    e.p("needs", tm.obj_value(e, "wneeds", e.call_m(outer(e), "needs", e.tup()))),
                ),
            ),
            e.ret(e.eresult_ok(str_(e), e.cat(e.s("$"), e.v("fname")))),
        ),
    )

    # `c_sip_dep`: the SipHash function compiled, when this module compiles, into the module's one cell (the
    # module's exported entry points give it to every builder: `new`, `func_dep`, `func_declare`).
    _fn_def(e, x, "c_sip_dep", e.tup(), t(e, "wcell"))
    tm.fn_module_throws(e, "c_sip_dep")
    fn_impl(
        e,
        x,
        "c_sip_dep",
        body(
            e,
            e.let("sh_i64", e.mb.as_(_int_ty(e, "i64"), e.mb.eval_type())),
            e.let("sh_i32", e.mb.as_(_int_ty(e, "i32"), e.mb.eval_type())),
            e.let("cell", tm.cell_new(e, "wcell", lv(e, "sip_fn_id"), e.s(tm.SIP_NAME))),
            *tm.dep_compile(e, _DEP, lambda f_: tm.sip_fields(e, _siphash_t(e))[f_], lambda errs: e.mb.throw_(errs)),
            e.ret(e.v("cell")),
        ),
    )
    # an integer's bytes in memory: its bits rounded up (an i1 is a byte: `load8`/`store8`)
    value_aspects(
        e,
        x,
        "wt_int",
        e.mb.operator_div(e.mb.operator_add(in_(e, "bits"), e.int_of(7)), e.int_of(8)),
        _int_hash_body(e),
        e.s("0"),
        _wval_konst,
    )
    value_aspects(
        e,
        x,
        "wt_float",
        e.mb.operator_div(in_(e, "bits"), e.int_of(8)),
        None,
        e.s("0"),
        _wval_konst,
    )
    value_aspects(e, x, "wt_ptr", num(e, 4), _ptr_hash_body(e), e.s("0"), _wval_konst)
    value_aspects(e, x, "wt_fnref", num(e, 4), None, None, _wval_konst)
    self_type(
        e,
        x,
        "wt_int",
        e.cat(
            e.if_else(in_(e, "signed"), e.dstr("i"), e.dstr("u")),
            to_str(e, in_(e, "bits")),
        ),
        e.aspect_dispatch(
            lv(e, "wtype_id"),
            asp_id(e, "initial_bind"),
            lv(e, "wint_id"),
            lv(e, "size_id"),
            lv(e, "align_id"),
            lv(e, "zero_id"),
            lv(e, "hash_id"),
            lv(e, "eq_id"),
            op_id(e, "add"),
            op_id(e, "sub"),
            op_id(e, "mul"),
            op_id(e, "div"),
            op_id(e, "mod"),
            op_id(e, "and"),
            op_id(e, "or"),
            op_id(e, "xor"),
            op_id(e, "shl"),
            op_id(e, "shr"),
            op_id(e, "ushr"),
            op_id(e, "eq"),
            op_id(e, "ne"),
            op_id(e, "lt"),
            op_id(e, "le"),
            op_id(e, "gt"),
            op_id(e, "ge"),
            op_id(e, "neg"),
            op_id(e, "bit_not"),
            asp_id(e, "bind"),
            asp_id(e, "set"),
            asp_id(e, "field"),
        ),
        body(e, e.ret(tm.int_can_cast_from(e, "wint", "wtype"))),
        body(
            e,
            e.let("st", cve_type(e, a(e, "cv"))),
            e.if_only(is_equal(e, xx(e), outer(e), e.v("st")), ret_m(e, ok_cve(e, a(e, "cv")))),
            *tm.int_cast_from_const(e, e.v("st"), _wval_konst),
            e.if_only(
                e.eq(_wide(e, xx(e), e.v("st")), _wide(e, xx(e), outer(e))),
                ret_m(e, retag_cv(e, a(e, "cv"), outer(e), _xmod(e))),
            ),
            e.ret(
                _conv(
                    e,
                    _conv_name(
                        e,
                        outer(e),
                        "extend",
                        e.v("st"),
                        acc(e, xx(e), e.v("st"), "wint", "signed"),
                    ),
                    a(e, "cv"),
                    outer(e),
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
                    has(e, xx(e), a(e, "other"), "wint"),
                    and_b(
                        e,
                        e.eq(acc(e, xx(e), a(e, "other"), "wint", "bits"), in_(e, "bits")),
                        e.eq(
                            acc(e, xx(e), a(e, "other"), "wint", "signed"),
                            in_(e, "signed"),
                        ),
                    ),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("wt_int"),
            t(e, "wtype"),
            e.p(
                "ir",
                e.if_else(e.eq(in_(e, "bits"), num(e, 64)), e.dstr("i64"), e.dstr("i32")),
            ),
            e.p("ssa", outer(e)),
            *_wtype_mem(e, _int_mem(e, "load"), _int_mem(e, "store")),
        )
    )
    x.append(
        e.impl_interface(
            e.v("wt_int"),
            t(e, "wint"),
            e.p("bits", in_(e, "bits")),
            e.p("signed", in_(e, "signed")),
            e.p("min", in_(e, "min")),
            e.p("max", in_(e, "max")),
        )
    )
    num_op(
        e,
        x,
        "wt_int",
        "add",
        NUM_IFACES,
        as_er(e, binop_body(e, e.s("add"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_int",
        "sub",
        NUM_IFACES,
        as_er(e, binop_body(e, e.s("sub"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_int",
        "mul",
        NUM_IFACES,
        as_er(e, binop_body(e, e.s("mul"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_int",
        "div",
        NUM_IFACES,
        as_er(e, binop_body(e, _signed_op(e, "div_s", "div_u"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_int",
        "mod",
        NUM_IFACES,
        as_er(e, binop_body(e, _signed_op(e, "rem_s", "rem_u"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_int",
        "and",
        NUM_IFACES,
        short_circuit_body(e, "and", as_er(e, binop_body(e, e.s("and"), _xmod(e)), cve_t(e))),
    )
    num_op(
        e,
        x,
        "wt_int",
        "or",
        NUM_IFACES,
        short_circuit_body(e, "or", as_er(e, binop_body(e, e.s("or"), _xmod(e)), cve_t(e))),
    )
    num_op(
        e,
        x,
        "wt_int",
        "xor",
        NUM_IFACES,
        as_er(e, binop_body(e, e.s("xor"), _xmod(e)), cve_t(e)),
    )
    op(e, x, "wt_int", "shl", as_er(e, binop_body(e, e.s("shl"), _xmod(e)), cve_t(e)))
    op(
        e,
        x,
        "wt_int",
        "shr",
        as_er(e, binop_body(e, _signed_op(e, "shr_s", "shr_u"), _xmod(e)), cve_t(e)),
    )
    op(
        e,
        x,
        "wt_int",
        "ushr",
        as_er(e, binop_body(e, e.s("shr_u"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_int",
        "eq",
        NUM_IFACES,
        as_er(e, cmp_body(e, e.s("eq"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_int",
        "ne",
        NUM_IFACES,
        as_er(e, cmp_body(e, e.s("ne"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_int",
        "lt",
        NUM_IFACES,
        as_er(e, cmp_body(e, _signed_op(e, "lt_s", "lt_u"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_int",
        "le",
        NUM_IFACES,
        as_er(e, cmp_body(e, _signed_op(e, "le_s", "le_u"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_int",
        "gt",
        NUM_IFACES,
        as_er(e, cmp_body(e, _signed_op(e, "gt_s", "gt_u"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_int",
        "ge",
        NUM_IFACES,
        as_er(e, cmp_body(e, _signed_op(e, "ge_s", "ge_u"), _xmod(e)), cve_t(e)),
    )
    x.append(
        e.impl_interface(
            e.v("wt_int"),
            op_iface(e, "neg"),
            e.p(
                "neg",
                body(
                    e,
                    e.ret(
                        as_er(
                            e,
                            hf_rec(
                                e,
                                "h_binop",
                                e.p("xx", xx(e)),
                                e.p("loc", loc(e)),
                                e.p("mod", _xmod(e)),
                                e.p("ty", outer(e)),
                                e.p("op", e.s("sub")),
                                e.p("a", _literal(e, outer(e), e.s("0"))),
                                e.p("b", a(e, "base")),
                                e.p("res", outer(e)),
                            ),
                            cve_t(e),
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("wt_int"),
            op_iface(e, "bit_not"),
            e.p(
                "bit_not",
                body(
                    e,
                    e.ret(
                        as_er(
                            e,
                            hf_rec(
                                e,
                                "h_binop",
                                e.p("xx", xx(e)),
                                e.p("loc", loc(e)),
                                e.p("mod", _xmod(e)),
                                e.p("ty", outer(e)),
                                e.p("op", e.s("xor")),
                                e.p("a", a(e, "base")),
                                e.p(
                                    "b",
                                    _literal(
                                        e,
                                        outer(e),
                                        e.if_else(
                                            e.eq(in_(e, "bits"), num(e, 1)),
                                            e.dstr("1"),
                                            e.dstr("-1"),
                                        ),
                                    ),
                                ),
                                e.p("res", outer(e)),
                            ),
                            cve_t(e),
                        )
                    ),
                ),
            ),
        )
    )
    bind_impl(
        e,
        x,
        "wt_int",
        lambda rt: _xmod(e, rt),
        lambda r: mk(
            e,
            "wbinding",
            e.p("ty", _wv_ty(e, _wval_of(e, r))),
            e.p("slot", _wval_of(e, r)),
        ),
    )
    set_impl(e, x, "wt_int", _xmod(e))

    self_type(
        e,
        x,
        "wt_float",
        e.cat(e.s("f"), to_str(e, in_(e, "bits"))),
        e.aspect_dispatch(
            lv(e, "wtype_id"),
            asp_id(e, "initial_bind"),
            lv(e, "wfloat_id"),
            lv(e, "size_id"),
            lv(e, "align_id"),
            lv(e, "zero_id"),
            lv(e, "eq_id"),
            op_id(e, "add"),
            op_id(e, "sub"),
            op_id(e, "mul"),
            op_id(e, "div"),
            op_id(e, "eq"),
            op_id(e, "ne"),
            op_id(e, "lt"),
            op_id(e, "le"),
            op_id(e, "gt"),
            op_id(e, "ge"),
            op_id(e, "neg"),
            asp_id(e, "bind"),
            asp_id(e, "set"),
            asp_id(e, "field"),
        ),
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), src_type(e)),
                    or_b(
                        e,
                        is_const(e, xx(e), src_type(e)),
                        or_b(
                            e,
                            and_b(
                                e,
                                has(e, xx(e), src_type(e), "wfloat"),
                                e.mb.operator_lt(src_bits(e, "wfloat"), in_(e, "bits")),
                            ),
                            and_b(
                                e,
                                has(e, xx(e), src_type(e), "wint"),
                                and_b(
                                    e,
                                    e.mb.operator_ge(
                                        acc(e, xx(e), src_type(e), "wint", "min"),
                                        e.if_else(
                                            e.eq(in_(e, "bits"), num(e, 64)),
                                            e.mb.as_(
                                                num(e, -9007199254740992.0),
                                                e.types_double(),
                                            ),
                                            e.mb.as_(num(e, -16777216.0), e.types_double()),
                                        ),
                                    ),
                                    e.mb.operator_le(
                                        acc(e, xx(e), src_type(e), "wint", "max"),
                                        e.if_else(
                                            e.eq(in_(e, "bits"), num(e, 64)),
                                            e.mb.as_(
                                                num(e, 9007199254740992.0),
                                                e.types_double(),
                                            ),
                                            e.mb.as_(num(e, 16777216.0), e.types_double()),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ),
        body(
            e,
            e.let("st", cve_type(e, a(e, "cv"))),
            e.if_only(is_equal(e, xx(e), outer(e), e.v("st")), ret_m(e, ok_cve(e, a(e, "cv")))),
            e.if_only(
                is_const(e, xx(e), e.v("st")),
                e.seq(
                    e.let(
                        "d",
                        e.call(
                            e.eval_builtin("const_numeric_to_double"),
                            e.rec(e.p("xx", xx(e)), e.p("value", cve_value(e, a(e, "cv")))),
                        ),
                    ),
                    e.let(
                        "s",
                        e.if_else(
                            e.eq(in_(e, "bits"), num(e, 64)),
                            to_str(e, e.v("d")),
                            to_str(
                                e,
                                e.mb.as_(
                                    e.call_m(e.v("d"), "to_float", e.types_float()),
                                    e.types_double(),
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
                                _wval_konst(e, outer(e), e.v("s")),
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                has(e, xx(e), e.v("st"), "wint"),
                ret_m(
                    e,
                    _conv(
                        e,
                        _conv_name(
                            e,
                            outer(e),
                            "convert",
                            e.v("st"),
                            acc(e, xx(e), e.v("st"), "wint", "signed"),
                        ),
                        a(e, "cv"),
                        outer(e),
                    ),
                ),
            ),
            e.ret(
                _conv(
                    e,
                    _conv_name(e, outer(e), "promote", e.v("st"), None),
                    a(e, "cv"),
                    outer(e),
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
                    has(e, xx(e), a(e, "other"), "wfloat"),
                    e.eq(acc(e, xx(e), a(e, "other"), "wfloat", "bits"), in_(e, "bits")),
                )
            ),
        ),
    )
    _conv_methods(e, x)
    _fmath_methods(e, x)
    x.append(
        e.impl_interface(
            e.v("wt_float"),
            t(e, "wtype"),
            e.p(
                "ir",
                e.if_else(e.eq(in_(e, "bits"), num(e, 32)), e.dstr("f32"), e.dstr("f64")),
            ),
            e.p("ssa", outer(e)),
            *_wtype_mem(
                e,
                e.if_else(
                    e.eq(in_(e, "bits"), num(e, 32)),
                    e.dstr("f32.load"),
                    e.dstr("f64.load"),
                ),
                e.if_else(
                    e.eq(in_(e, "bits"), num(e, 32)),
                    e.dstr("f32.store"),
                    e.dstr("f64.store"),
                ),
            ),
        )
    )
    x.append(e.impl_interface(e.v("wt_float"), t(e, "wfloat"), e.p("bits", in_(e, "bits"))))
    num_op(
        e,
        x,
        "wt_float",
        "add",
        NUM_IFACES,
        as_er(e, binop_body(e, e.s("add"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_float",
        "sub",
        NUM_IFACES,
        as_er(e, binop_body(e, e.s("sub"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_float",
        "mul",
        NUM_IFACES,
        as_er(e, binop_body(e, e.s("mul"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_float",
        "div",
        NUM_IFACES,
        as_er(e, binop_body(e, e.s("div"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_float",
        "eq",
        NUM_IFACES,
        as_er(e, cmp_body(e, e.s("eq"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_float",
        "ne",
        NUM_IFACES,
        as_er(e, cmp_body(e, e.s("ne"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_float",
        "lt",
        NUM_IFACES,
        as_er(e, cmp_body(e, e.s("lt"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_float",
        "le",
        NUM_IFACES,
        as_er(e, cmp_body(e, e.s("le"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_float",
        "gt",
        NUM_IFACES,
        as_er(e, cmp_body(e, e.s("gt"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "wt_float",
        "ge",
        NUM_IFACES,
        as_er(e, cmp_body(e, e.s("ge"), _xmod(e)), cve_t(e)),
    )
    x.append(
        e.impl_interface(
            e.v("wt_float"),
            op_iface(e, "neg"),
            e.p(
                "neg",
                body(
                    e,
                    e.ret(
                        as_er(
                            e,
                            hf_rec(
                                e,
                                "h_unop",
                                e.p("xx", xx(e)),
                                e.p("loc", loc(e)),
                                e.p("mod", _xmod(e)),
                                e.p("ty", outer(e)),
                                e.p("op", e.s("neg")),
                                e.p("a", a(e, "base")),
                            ),
                            cve_t(e),
                        )
                    ),
                ),
            ),
        )
    )
    bind_impl(
        e,
        x,
        "wt_float",
        lambda rt: _xmod(e, rt),
        lambda r: mk(
            e,
            "wbinding",
            e.p("ty", _wv_ty(e, _wval_of(e, r))),
            e.p("slot", _wval_of(e, r)),
        ),
    )
    set_impl(e, x, "wt_float", _xmod(e))

    # A pointer's element place type (values.atz `deref_i`): destructor.atz follows a reference through it.
    x.append(
        e.impl_interface(
            e.v("wt_ptr"),
            e.fld(e.v("values"), "deref_i"),
            e.p("pointee", in_(e, "pointee")),
        )
    )
    self_type(
        e,
        x,
        "wt_ptr",
        e.cat(e.s("ptr("), bim0(e, ty(e), "desc", in_(e, "pointee")), e.s(")")),
        e.aspect_dispatch(
            lv(e, "wtype_id"),
            asp_id(e, "initial_bind"),
            lv(e, "wptr_id"),
            lv(e, "size_id"),
            lv(e, "deref_id"),
            lv(e, "align_id"),
            lv(e, "zero_id"),
            lv(e, "hash_id"),
            lv(e, "eq_id"),
            op_id(e, "eq"),
            op_id(e, "ne"),
            op_id(e, "lt"),
            op_id(e, "le"),
            op_id(e, "gt"),
            op_id(e, "ge"),
            op_id(e, "add"),
            op_id(e, "sub"),
            asp_id(e, "bind"),
            asp_id(e, "set"),
            asp_id(e, "field"),
        ),
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), src_type(e)),
                    # A pointer literal (a constant address); any other pointer or an integer only through the
                    # named conversions `ptr_cast`, `ptr_to_int` and `int_to_ptr`.
                    is_const(e, xx(e), src_type(e)),
                )
            ),
        ),
        body(
            e,
            e.let("st", cve_type(e, a(e, "cv"))),
            e.if_only(is_equal(e, xx(e), outer(e), e.v("st")), ret_m(e, ok_cve(e, a(e, "cv")))),
            e.if_only(
                is_const(e, xx(e), e.v("st")),
                e.seq(
                    e.let(
                        "d",
                        e.call(
                            e.eval_builtin("const_numeric_to_double"),
                            e.rec(e.p("xx", xx(e)), e.p("value", cve_value(e, a(e, "cv")))),
                        ),
                    ),
                    e.let("l", e.call_m(e.v("d"), "trunc", e.mb.types_long())),
                    e.if_only(
                        or_b(
                            e,
                            e.not_(
                                e.eq(
                                    e.call_m(e.v("l"), "to_float", e.types_double()),
                                    e.v("d"),
                                )
                            ),
                            or_b(
                                e,
                                e.mb.operator_lt(e.v("d"), num(e, 0)),
                                e.mb.operator_gt(e.v("d"), num(e, 4294967295.0)),
                            ),
                        ),
                        ret_m(
                            e,
                            err_cve(e, loc(e), "pointer literal is not a 32 bit address"),
                        ),
                    ),
                    ret_m(
                        e,
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                cve_code(e, a(e, "cv")),
                                _wval_konst(e, outer(e), to_str(e, e.v("l"))),
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(
                err_cve(
                    e,
                    loc(e),
                    e.cat(e.s("wasm: no cast to a pointer from "), ty_desc(e, e.v("st"))),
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
                    has(e, xx(e), a(e, "other"), "wptr"),
                    is_equal(
                        e,
                        xx(e),
                        in_(e, "pointee"),
                        acc(e, xx(e), a(e, "other"), "wptr", "pointee"),
                    ),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("wt_ptr"),
            t(e, "wtype"),
            e.p("ir", e.s("i32")),
            e.p("ssa", outer(e)),
            *_wtype_mem(e, e.s("i32.load"), e.s("i32.store")),
        )
    )
    x.append(
        e.impl_interface(
            e.v("wt_ptr"),
            t(e, "wptr"),
            e.p("pointee", in_(e, "pointee")),
            e.p(
                "at_place",
                e.mb.labeled(
                    "m",
                    e.seq(
                        # the pointer and the index are converted before any failure leaves: the errors of both are
                        # the access's
                        gather_let(e, "__apc"),
                        e.let(
                            "pv_o",
                            e.mb.labeled(
                                "__apv",
                                e.seq(
                                    e.let(
                                        "pv",
                                        unwrap_or(
                                            e,
                                            as_er(
                                                e,
                                                _operand(e, xx(e), loc(e), _xmod(e), outer(e), a(e, "value")),
                                                cve_t(e),
                                            ),
                                            fail_collect(e, "__apc", e.mb.return_to("__apv", e.opt_none(cve_t(e)))),
                                        ),
                                    ),
                                    e.mb.return_to("__apv", e.opt_some(cve_t(e), e.v("pv"))),
                                ),
                            ),
                        ),
                        e.let("i32", _int_ty(e, "i32")),
                        e.let("w", e.call_m(_xmod(e), "width", in_(e, "pointee"))),
                        # A constant index folds into the access's `offset=`: the place is the pointer itself.
                        e.if_only(
                            is_const(e, xx(e), cve_type(e, a(e, "key"))),
                            e.seq(
                                e.let(
                                    "ki",
                                    e.call(
                                        e.eval_builtin("const_numeric_to_double"),
                                        e.rec(
                                            e.p("xx", xx(e)),
                                            e.p("value", cve_value(e, a(e, "key"))),
                                        ),
                                    ),
                                ),
                                e.if_only(
                                    or_b(
                                        e,
                                        e.not_(
                                            e.eq(
                                                e.mb.as_(
                                                    e.call_m(e.v("ki"), "trunc", int_t(e)),
                                                    e.types_double(),
                                                ),
                                                e.v("ki"),
                                            )
                                        ),
                                        e.mb.operator_lt(e.v("ki"), num(e, 0)),
                                    ),
                                    e.seq(*tm.err_push(e, "__apc", "pointer index must be a non-negative integer")),
                                ),
                                fail_gathered(e, "__apc", fail_ret(e)),
                                e.let("pv", e.fld(e.v("pv_o"), "value")),
                                e.let(
                                    "pi",
                                    unwrap_cve_m(e, retag_cv(e, e.v("pv"), e.v("i32"), _xmod(e))),
                                ),
                                # A place's address is a local: the pointer is set into a fresh one (folded back onto
                                # the stack when used once).
                                e.let("out", _insts_new(e)),
                                append_code(e, e.v("out"), cve_code(e, e.v("pi"))),
                                e.let("r", _fresh(e, _xmod(e), e.v("i32"))),
                                push(
                                    e,
                                    e.v("out"),
                                    _store_inst(e, loc(e), _wval_of(e, e.v("pi")), e.v("r")),
                                ),
                                ret_m(
                                    e,
                                    ok_cve(
                                        e,
                                        cv_of(
                                            e,
                                            _code_of(e, e.v("out")),
                                            _mem_val(
                                                e,
                                                _xmod(e),
                                                in_(e, "pointee"),
                                                e.v("r"),
                                                e.call_m(
                                                    e.mb.operator_mul(e.v("ki"), e.v("w")),
                                                    "trunc",
                                                    int_t(e),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        e.let(
                            "iv_o",
                            e.mb.labeled(
                                "__aiv",
                                e.seq(
                                    e.let(
                                        "iv",
                                        unwrap_or(
                                            e,
                                            as_er(
                                                e,
                                                _operand(e, xx(e), loc(e), _xmod(e), e.v("i32"), a(e, "key")),
                                                cve_t(e),
                                            ),
                                            fail_collect(e, "__apc", e.mb.return_to("__aiv", e.opt_none(cve_t(e)))),
                                        ),
                                    ),
                                    e.mb.return_to("__aiv", e.opt_some(cve_t(e), e.v("iv"))),
                                ),
                            ),
                        ),
                        fail_gathered(e, "__apc", fail_ret(e)),
                        e.let("pv", e.fld(e.v("pv_o"), "value")),
                        e.let("iv", e.fld(e.v("iv_o"), "value")),
                        e.let(
                            "scaled",
                            unwrap_cve_m(
                                e,
                                as_er(
                                    e,
                                    hf_rec(
                                        e,
                                        "h_binop",
                                        e.p("xx", xx(e)),
                                        e.p("loc", loc(e)),
                                        e.p("mod", _xmod(e)),
                                        e.p("ty", e.v("i32")),
                                        e.p("op", e.s("mul")),
                                        e.p("a", e.v("iv")),
                                        e.p(
                                            "b",
                                            cv_of(
                                                e,
                                                code_none(e, loc(e)),
                                                _wval_konst(e, e.v("i32"), to_str(e, e.v("w"))),
                                            ),
                                        ),
                                        e.p("res", e.v("i32")),
                                    ),
                                    cve_t(e),
                                ),
                            ),
                        ),
                        e.let(
                            "addr",
                            unwrap_cve_m(
                                e,
                                as_er(
                                    e,
                                    hf_rec(
                                        e,
                                        "h_binop",
                                        e.p("xx", xx(e)),
                                        e.p("loc", loc(e)),
                                        e.p("mod", _xmod(e)),
                                        e.p("ty", e.v("i32")),
                                        e.p("op", e.s("add")),
                                        e.p(
                                            "a",
                                            unwrap_cve_m(
                                                e,
                                                retag_cv(e, e.v("pv"), e.v("i32"), _xmod(e)),
                                            ),
                                        ),
                                        e.p("b", e.v("scaled")),
                                        e.p("res", e.v("i32")),
                                    ),
                                    cve_t(e),
                                ),
                            ),
                        ),
                        ret_m(
                            e,
                            ok_cve(
                                e,
                                cv_of(
                                    e,
                                    cve_code(e, e.v("addr")),
                                    _mem_val(
                                        e,
                                        _xmod(e),
                                        in_(e, "pointee"),
                                        e.call_m(_wval_of(e, e.v("addr")), "ref", e.tup()),
                                        e.int_of(0),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    op(e, x, "wt_ptr", "eq", as_er(e, cmp_body(e, e.s("eq"), _xmod(e)), cve_t(e)))
    op(e, x, "wt_ptr", "ne", as_er(e, cmp_body(e, e.s("ne"), _xmod(e)), cve_t(e)))
    for op_ in ["add", "sub"]:
        x.append(e.impl_interface(e.v("wt_ptr"), op_iface(e, op_), e.p(op_, _ptr_arith_body(e, op_))))
    op(e, x, "wt_ptr", "lt", as_er(e, cmp_body(e, e.s("lt_u"), _xmod(e)), cve_t(e)))
    op(e, x, "wt_ptr", "le", as_er(e, cmp_body(e, e.s("le_u"), _xmod(e)), cve_t(e)))
    op(e, x, "wt_ptr", "gt", as_er(e, cmp_body(e, e.s("gt_u"), _xmod(e)), cve_t(e)))
    op(e, x, "wt_ptr", "ge", as_er(e, cmp_body(e, e.s("ge_u"), _xmod(e)), cve_t(e)))
    bind_impl(
        e,
        x,
        "wt_ptr",
        lambda rt: _xmod(e, rt),
        lambda r: mk(
            e,
            "wbinding",
            e.p("ty", _wv_ty(e, _wval_of(e, r))),
            e.p("slot", _wval_of(e, r)),
        ),
    )
    set_impl(e, x, "wt_ptr", _xmod(e))
    # `at(p, i)`: the `i`th element after `p`, a place (a constant index folds into the access's offset).
    _ptr_at_method(e, x, "wt_ptr", "wptr", "wasm")

    self_type(
        e,
        x,
        "wt_fn",
        e.s("fn"),
        e.aspect_dispatch(lv(e, "wtype_id"), lv(e, "wfn_id"), asp_id(e, "function")),
        body(e, e.ret(is_equal(e, xx(e), outer(e), src_type(e)))),
        body(e, e.ret(ok_cve(e, a(e, "cv")))),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.if_only(e.not_(has(e, xx(e), a(e, "other"), "wfn")), ret_m(e, dfalse(e))),
            e.if_only(
                e.not_(
                    is_equal(
                        e,
                        xx(e),
                        in_(e, "ret"),
                        im0(e, "wfn", "ret", asp(e, xx(e), a(e, "other"), "wfn")),
                    )
                ),
                ret_m(e, dfalse(e)),
            ),
            e.let("om", e.map_new(str_(e), ty(e))),
            e.let("on", e.rec(e.p("v", e.int_of(0)))),
            e.foreach(
                im0(e, "wfn", "params", asp(e, xx(e), a(e, "other"), "wfn")),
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
            e.v("wt_fn"),
            t(e, "wtype"),
            e.p(
                "ir",
                e.seq(
                    e.let("parts", e.list_new(str_(e))),
                    e.foreach(
                        in_(e, "params"),
                        "p",
                        push(
                            e,
                            e.v("parts"),
                            e.cat(
                                e.s(" (param "),
                                _ir_fn(e, _ir_arg_xx(e), e.v("p")),
                                e.s(")"),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.not_(has(e, _ir_arg_xx(e), in_(e, "ret"), "wvoid")),
                        push(
                            e,
                            e.v("parts"),
                            e.cat(
                                e.s(" (result "),
                                _ir_fn(e, _ir_arg_xx(e), in_(e, "ret")),
                                e.s(")"),
                            ),
                        ),
                    ),
                    e.ret(e.cat(e.s("(func"), e.join(e.v("parts"), ""), e.s(")"))),
                ),
            ),
            e.p("ssa", outer(e)),
            *_wtype_mem_none(e, "a function type"),
        )
    )
    x.append(
        e.impl_interface(
            e.v("wt_fn"),
            t(e, "wfn"),
            e.p("params", in_(e, "params")),
            e.p("ret", in_(e, "ret")),
        )
    )
    _fn_call_impl(
        e,
        x,
        "wt_fn",
        in_(e, "params"),
        in_(e, "ret"),
        lambda res: _inst(
            e,
            loc(e),
            "call",
            e.p("res", res),
            e.p("fn", e.v("fnv")),
            e.p("args", e.v("args")),
        ),
        _callee_symbol(e),
        False,
    )
    _fnref_type(e, x)

    _tuple_type(e, x)
    tm.composite_elem(e, x, "wt_tuple")
    self_type(
        e,
        x,
        "wt_void",
        e.s("void"),
        e.aspect_dispatch(lv(e, "wtype_id"), lv(e, "wvoid_id")),
        body(e, e.ret(is_equal(e, xx(e), outer(e), src_type(e)))),
        body(e, e.ret(ok_cve(e, a(e, "cv")))),
        no_cast_to(e),
        cast_to_panic(e),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "wvoid"))),
    )
    x.append(
        e.impl_interface(
            e.v("wt_void"),
            t(e, "wtype"),
            e.p("ir", e.mb.panic(e.s("wasm: void has no value type"))),
            e.p("ssa", outer(e)),
            *_wtype_mem_none(e, "void"),
        )
    )
    x.append(e.impl_interface(e.v("wt_void"), t(e, "wvoid")))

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
        "ushr",
        "eq",
        "ne",
        "lt",
        "le",
        "gt",
        "ge",
    ]
    un_ops = ["neg", "bit_not"]
    ids = []
    ids.append(lv(e, "wgtype_m_id"))
    ids.append(asp_id(e, "function"))
    ids.append(asp_id(e, "field"))
    ids.append(asp_id(e, "bind"))
    for op_ in bin_ops:
        ids.append(op_id(e, op_))
    for op_ in un_ops:
        ids.append(op_id(e, op_))
    self_type(
        e,
        x,
        "wt_global",
        e.cat(
            e.s("global("),
            bim0(e, ty(e), "desc", in_(e, "base")),
            e.s(" "),
            in_(e, "ref"),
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
                    _gval(e, a(e, "cv")),
                )
            ),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "wgtype_m"),
                    and_b(
                        e,
                        e.eq(
                            in_(e, "ref"),
                            acc(e, xx(e), a(e, "other"), "wgtype_m", "ref"),
                        ),
                        is_equal(
                            e,
                            xx(e),
                            in_(e, "base"),
                            acc(e, xx(e), a(e, "other"), "wgtype_m", "base"),
                        ),
                    ),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("wt_global"),
            t(e, "wgtype_m"),
            e.p("ref", in_(e, "ref")),
            e.p("base", in_(e, "base")),
        )
    )
    # A global's value (an empty) binds as an empty: a dependency's result bound in a body.
    x.append(
        e.impl_interface(
            e.v("wt_global"),
            e.mb.eval_aspect_bind(),
            e.p("bind", tm.bind_empty(e, "webinding")),
        )
    )
    for op_ in bin_ops:
        x.append(
            e.impl_interface(
                e.v("wt_global"),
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
                                    e.p(
                                        "base",
                                        _gval(e, a(e, "base")),
                                    ),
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
                e.v("wt_global"),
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
                                    e.p(
                                        "base",
                                        _gval(e, a(e, "base")),
                                    ),
                                ),
                            )
                        ),
                    ),
                ),
            )
        )
    x.append(
        e.impl_interface(
            e.v("wt_global"),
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
                                e.p(
                                    "function",
                                    _gval(e, a(e, "function")),
                                ),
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
            e.v("wt_global"),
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
                                e.p(
                                    "value",
                                    _gval(e, a(e, "value")),
                                ),
                                e.p("key", a(e, "key")),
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
        "wt_import",
        e.cat(
            e.s("import("),
            in_(e, "module"),
            e.s("."),
            in_(e, "name"),
            e.s(": "),
            bim0(e, ty(e), "desc", in_(e, "base")),
            e.s(")"),
        ),
        e.aspect_dispatch(lv(e, "wimport_m_id"), asp_id(e, "function"), asp_id(e, "bind")),
        can_cast_from_self(e),
        cast_from_self(e),
        body(e, e.ret(is_equal(e, xx(e), outer(e), a(e, "dest_type")))),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), a(e, "dest_type")),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.ret(err_cve(e, loc(e), "wasm import cannot be cast")),
        ),
        body(
            e,
            e.if_only(e.not_(has(e, xx(e), a(e, "other"), "wimport_m")), ret_m(e, dfalse(e))),
            e.ret(
                and_b(
                    e,
                    e.eq(
                        in_(e, "module"),
                        acc(e, xx(e), a(e, "other"), "wimport_m", "module"),
                    ),
                    and_b(
                        e,
                        e.eq(
                            in_(e, "name"),
                            acc(e, xx(e), a(e, "other"), "wimport_m", "name"),
                        ),
                        is_equal(
                            e,
                            xx(e),
                            in_(e, "base"),
                            acc(e, xx(e), a(e, "other"), "wimport_m", "base"),
                        ),
                    ),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("wt_import"),
            t(e, "wimport_m"),
            e.p("module", in_(e, "module")),
            e.p("name", in_(e, "name")),
            e.p("base", in_(e, "base")),
        )
    )
    # An import's value (an empty) binds as an empty: a declaration bound in a body.
    x.append(
        e.impl_interface(
            e.v("wt_import"),
            e.mb.eval_aspect_bind(),
            e.p("bind", tm.bind_empty(e, "webinding")),
        )
    )
    import_dep = mk(
        e,
        "wdep",
        e.p(
            "k",
            e.call(
                e.lower_v("wd_import"),
                e.rec(
                    e.p("module", in_(e, "module")),
                    e.p("name", in_(e, "name")),
                    e.p("ty", in_(e, "base")),
                ),
            ),
        ),
    )
    import_meta = _inst_bare(
        e,
        "meta",
        e.p(
            "meta",
            mk(
                e,
                "wmeta",
                e.p("k", e.call(e.lower_v("wm_dep"), e.rec(e.p("dep", import_dep)))),
            ),
        ),
    )
    # The call of an import: a direct call to its symbol, the host boundary for borrowed arguments.
    _fn_call_impl(
        e,
        x,
        "wt_import",
        im0(e, "wfn", "params", asp(e, xx(e), in_(e, "base"), "wfn")),
        im0(e, "wfn", "ret", asp(e, xx(e), in_(e, "base"), "wfn")),
        lambda res: _inst(
            e,
            loc(e),
            "call",
            e.p("res", res),
            e.p("fn", e.v("fnv")),
            e.p("args", e.v("args")),
        ),
        [
            push(e, e.v("out"), import_meta),
            append_code(e, e.v("out"), cve_code(e, a(e, "function"))),
            e.let(
                "fnv",
                _wval_new(e, in_(e, "base"), "func", e.cat(e.s("$"), in_(e, "name"))),
            ),
        ],
        True,
    )

    accessor(e, x, "wbinding", "ty", ty(e))
    accessor(e, x, "wbinding", "slot", _wval_t(e))
    binding_impl(e, x, "wbinding", ok_cve(e, cv_of(e, a(e, "code"), in_(e, "slot"))), binding_drop_body(e))
    binding_impl(
        e,
        x,
        "wbinding_none",
        e.mb.panic(e.s("wasm: unit binding has no value")),
        e.eresult_ok(e.mb.types_code(), code_none(e, loc(e))),
    )

    marker_type(
        e,
        x,
        "wunit",
        "unit",
        "wunit_m",
        e.aspect_dispatch(lv(e, "wunit_m_id"), asp_id(e, "bind")),
    )
    x.append(e.impl_interface(e.v("wunit"), t(e, "wunit_m")))
    x.append(
        e.impl_interface(
            e.v("wunit"),
            e.mb.eval_aspect_bind(),
            e.p(
                "bind",
                e.eresult_ok(
                    e.mb.types_bind_result(),
                    e.call(
                        e.mb.eval_bind_result(),
                        e.rec(
                            e.p("code", code_none(e, loc(e))),
                            e.p("binding", mk_arg(e, "wbinding_none", e.tup())),
                        ),
                    ),
                ),
            ),
        )
    )

    # `loop`: iterated with foreach, it runs its body until a `return` to an enclosing label leaves it,
    # as the llvm target's loop does.
    self_type(
        e,
        x,
        "wloop_t",
        e.s("loop"),
        e.aspect_dispatch(lv(e, "wloop_m_id"), asp_id(e, "field"), asp_id(e, "bind")),
        can_cast_from_self(e),
        cast_from_self(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "wloop_m"))),
    )
    x.append(e.impl_interface(e.v("wloop_t"), t(e, "wloop_m")))
    x.append(
        e.impl_interface(
            e.v("wloop_t"),
            e.mb.eval_aspect_bind(),
            e.p("bind", tm.bind_empty(e, "webinding")),
        )
    )
    # The loop's iterator protocol: it is its own iterator, always steps, and yields the unit.
    tm.unit_iterator_methods(
        e,
        x,
        "wloop_t",
        "loop",
        lambda: e.call(e.eval_builtin("value_empty"), mk_arg(e, "wunit", e.tup())),
    )

    # `memory_grow(pages) -> i32` and `memory_copy((dst, src, n))`: the bulk memory instructions as callables.
    # Their operands are retagged to i32, so pointers pass as they are.
    for obj, marker in [
        ["wmem_grow", "wmem_grow_m"],
        ["wmem_copy", "wmem_copy_m"],
        ["wmem_size", "wmem_size_m"],
        ["wmem_fill", "wmem_fill_m"],
    ]:
        self_type(
            e,
            x,
            obj,
            e.s(obj),
            e.aspect_dispatch(lv(e, marker + "_id"), asp_id(e, "function")),
            can_cast_from_self(e),
            cast_from_self(e),
            no_cast_to(e),
            cast_to_panic(e),
            body(e, e.ret(has(e, xx(e), a(e, "other"), marker))),
        )
        x.append(e.impl_interface(e.v(obj), t(e, marker)))

    # The trap as a callable type: its function value (its empty) emits `unreachable`.
    self_type(
        e,
        x,
        "wtrap",
        e.s("trap"),
        e.aspect_dispatch(lv(e, "wtrap_m_id"), asp_id(e, "function"), asp_id(e, "bind")),
        tm.no_cast_from(e),
        tm.cast_from_panic(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "wtrap_m"))),
    )
    x.append(e.impl_interface(e.v("wtrap"), t(e, "wtrap_m")))
    x.append(
        e.impl_interface(
            e.v("wtrap"),
            e.mb.eval_aspect_bind(),
            e.p("bind", tm.bind_empty(e, "webinding")),
        )
    )

    mem_arg_fail = fail_collect(e, "__moc", e.mb.return_label("__mol"))

    def _i32_operand(cv, fail):
        """The operand `cv` as an i32 wasm value, its code appended to `out`; its errors leave by `fail`."""
        return e.seq(
            e.let("cty", cve_type(e, cv)),
            e.let(
                "oty",
                e.if_else(
                    is_const(e, xx(e), e.v("cty")),
                    e.mb.as_(_int_ty(e, "i32"), ty(e)),
                    e.if_else(
                        has(e, xx(e), e.v("cty"), "wgtype_m"),
                        acc(e, xx(e), e.v("cty"), "wgtype_m", "base"),
                        e.v("cty"),
                    ),
                ),
            ),
            e.let(
                "v",
                unwrap_or(
                    e,
                    as_er(
                        e,
                        _operand(e, xx(e), loc(e), e.v("mod"), e.v("oty"), cv),
                        cve_t(e),
                    ),
                    fail,
                ),
            ),
            e.let("w", unwrap_or(e, retag_cv(e, e.v("v"), _int_ty(e, "i32"), _xmod(e)), fail)),
            append_code(e, e.v("out"), cve_code(e, e.v("w"))),
            e.ret(_wval_of(e, e.v("w"))),
        )

    x.append(
        e.impl_interface(
            e.v("wmem_grow"),
            asp_iface(e, "function"),
            e.p(
                "call",
                body(
                    e,
                    e.let("mod", _xmod(e)),
                    e.let("out", _insts_new(e)),
                    e.let("pages", _i32_operand(a(e, "argument"), fail_ret(e))),
                    e.let("r", _fresh(e, e.v("mod"), _int_ty(e, "i32"))),
                    push(
                        e,
                        e.v("out"),
                        _inst(
                            e,
                            loc(e),
                            "mgrow",
                            e.p("res", e.v("r")),
                            e.p("a", e.v("pages")),
                        ),
                    ),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                _code_of(e, e.v("out")),
                                _wval_local(e, _int_ty(e, "i32"), e.v("r")),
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
            e.v("wmem_size"),
            asp_iface(e, "function"),
            e.p(
                "call",
                body(
                    e,
                    e.let("mod", _xmod(e)),
                    e.let("out", _insts_new(e)),
                    e.let("r", _fresh(e, e.v("mod"), _int_ty(e, "i32"))),
                    push(e, e.v("out"), _inst(e, loc(e), "msize", e.p("res", e.v("r")))),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                _code_of(e, e.v("out")),
                                _wval_local(e, _int_ty(e, "i32"), e.v("r")),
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
            e.v("wtrap"),
            asp_iface(e, "function"),
            e.p(
                "call",
                body(
                    e,
                    e.let("out", _insts_new(e)),
                    push(e, e.v("out"), _inst0(e, loc(e), "trap")),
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
            e.p("exception_type", e.option_type_lowered_none()),
        )
    )
    x.append(
        e.impl_interface(
            e.v("wmem_copy"),
            asp_iface(e, "function"),
            e.p(
                "call",
                body(
                    e,
                    e.let("mod", _xmod(e)),
                    e.let("out", _insts_new(e)),
                    e.let("argv", a(e, "argument")),
                    e.if_only(
                        e.not_(cve_has(e, e.v("argv"))),
                        ret_m(e, err_cve(e, loc(e), "memory.copy arguments have no value")),
                    ),
                    e.let(
                        "tk",
                        tm.tuple_parts(e, xx(e), loc(e), e.v("argv")),
                    ),
                    e.if_only(
                        e.not_(e.fld(e.v("tk"), "is_some")),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                "memory.copy takes a tuple of destination, source and length",
                            ),
                        ),
                    ),
                    e.let("st", e.rec(e.p("i", e.int_of(0)))),
                    e.let("ops", e.map_new(str_(e), lt(e, "wval"))),
                    # every argument is converted before any failure leaves: the errors of all of them, and of
                    # their count, are the call's
                    gather_let(e, "__moc"),
                    e.foreach(
                        e.fld(e.v("tk"), "value"),
                        "er",
                        e.seq(
                            e.mb.labeled(
                                "__mol",
                                e.seq(
                                    e.let("ec", unwrap_or(e, e.v("er"), mem_arg_fail)),
                                    e.call_m(
                                        e.v("ops"),
                                        "put",
                                        e.tup(
                                            to_str(e, e.fld(e.v("st"), "i")),
                                            _i32_operand(e.v("ec"), mem_arg_fail),
                                        ),
                                    ),
                                ),
                            ),
                            e.incr(e.fld(e.v("st"), "i")),
                        ),
                    ),
                    e.if_only(
                        e.not_(e.eq(e.fld(e.v("st"), "i"), num(e, 3))),
                        e.seq(*tm.err_push(e, "__moc", "memory.copy takes a tuple of destination, source and length")),
                    ),
                    fail_gathered(e, "__moc", fail_ret(e)),
                    push(
                        e,
                        e.v("out"),
                        _inst(
                            e,
                            loc(e),
                            "mcopy",
                            e.p("dst", e.call_m(e.v("ops"), "get", e.s("0"))),
                            e.p("src", e.call_m(e.v("ops"), "get", e.s("1"))),
                            e.p("n", e.call_m(e.v("ops"), "get", e.s("2"))),
                        ),
                    ),
                    e.ret(ok_cve(e, cv_no(e, _code_of(e, e.v("out"))))),
                ),
            ),
            e.p("exception_type", e.option_type_lowered_none()),
        )
    )

    x.append(
        e.impl_interface(
            e.v("wmem_fill"),
            asp_iface(e, "function"),
            e.p(
                "call",
                body(
                    e,
                    e.let("mod", _xmod(e)),
                    e.let("out", _insts_new(e)),
                    e.let("argv", a(e, "argument")),
                    e.if_only(
                        e.not_(cve_has(e, e.v("argv"))),
                        ret_m(e, err_cve(e, loc(e), "memory.copy arguments have no value")),
                    ),
                    e.let(
                        "tk",
                        tm.tuple_parts(e, xx(e), loc(e), e.v("argv")),
                    ),
                    e.if_only(
                        e.not_(e.fld(e.v("tk"), "is_some")),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                "memory.copy takes a tuple of destination, source and length",
                            ),
                        ),
                    ),
                    e.let("st", e.rec(e.p("i", e.int_of(0)))),
                    e.let("ops", e.map_new(str_(e), lt(e, "wval"))),
                    # every argument is converted before any failure leaves: the errors of all of them, and of
                    # their count, are the call's
                    gather_let(e, "__moc"),
                    e.foreach(
                        e.fld(e.v("tk"), "value"),
                        "er",
                        e.seq(
                            e.mb.labeled(
                                "__mol",
                                e.seq(
                                    e.let("ec", unwrap_or(e, e.v("er"), mem_arg_fail)),
                                    e.call_m(
                                        e.v("ops"),
                                        "put",
                                        e.tup(
                                            to_str(e, e.fld(e.v("st"), "i")),
                                            _i32_operand(e.v("ec"), mem_arg_fail),
                                        ),
                                    ),
                                ),
                            ),
                            e.incr(e.fld(e.v("st"), "i")),
                        ),
                    ),
                    e.if_only(
                        e.not_(e.eq(e.fld(e.v("st"), "i"), num(e, 3))),
                        e.seq(*tm.err_push(e, "__moc", "memory.copy takes a tuple of destination, source and length")),
                    ),
                    fail_gathered(e, "__moc", fail_ret(e)),
                    push(
                        e,
                        e.v("out"),
                        _inst(
                            e,
                            loc(e),
                            "mfill",
                            e.p("dst", e.call_m(e.v("ops"), "get", e.s("0"))),
                            e.p("val", e.call_m(e.v("ops"), "get", e.s("1"))),
                            e.p("n", e.call_m(e.v("ops"), "get", e.s("2"))),
                        ),
                    ),
                    e.ret(ok_cve(e, cv_no(e, _code_of(e, e.v("out"))))),
                ),
            ),
            e.p("exception_type", e.option_type_lowered_none()),
        )
    )

    x.append(
        e.impl_interface(
            e.v("wtarget"),
            e.mb.eval_target(),
            e.p(
                "cast_exception",
                e.mb.panic(e.s("wasm target: exceptions are not supported")),
            ),
            e.p(
                "initial_bind",
                e.eresult_err(
                    e.mb.types_initial_bind_result(),
                    loc(e),
                    e.s("wasm target: exceptions are not supported"),
                ),
            ),
            e.p(
                "seq",
                body(
                    e,
                    e.let("out", _insts_new(e)),
                    e.let("st", e.rec(e.p("any", e.int_of(0)))),
                    e.foreach(
                        a(e, "entries"),
                        "en",
                        e.seq(
                            append_code(e, e.v("out"), e.v("en")),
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
            e.p(
                "jump",
                e.eresult_ok(
                    code_t(e),
                    _code_of(
                        e,
                        e.list_new(
                            lt(e, "winst"),
                            _br_inst(e, e.call_m(_mod(e), "label_of", a(e, "dest"))),
                        ),
                    ),
                ),
            ),
            e.p(
                "land",
                body(
                    e,
                    e.let("out", _insts_new(e)),
                    push(
                        e,
                        e.v("out"),
                        _inst_bare(e, "label", e.p("name", e.call_m(_mod(e), "label_of", a(e, "dest")))),
                    ),
                    e.if_only(
                        e.not_(e.fld(a(e, "argument"), "is_some")),
                        ret_m(e, e.eresult_ok(cve_t(e), cv_no(e, _code_of(e, e.v("out"))))),
                    ),
                    # the carried value: the landing's locals, loaded as the block's result type
                    e.let("ty", e.fld(a(e, "argument"), "value")),
                    e.ret(
                        e.eresult_ok(
                            cve_t(e),
                            hf_rec(
                                e,
                                "h_mat",
                                e.p("loc", loc(e)),
                                e.p("mod", _mod(e)),
                                e.p(
                                    "cv",
                                    cv_of(
                                        e,
                                        _code_of(e, e.v("out")),
                                        _retag_wval(
                                            e,
                                            e.call_m(
                                                _mod(e),
                                                "exit_slot",
                                                e.rec(e.p("key", a(e, "dest")), e.p("ty", e.v("ty"))),
                                            ),
                                            e.v("ty"),
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            structural_exits(e)[0],
            structural_exits(e)[1],
            # A runtime value leaving a block is read now, as an operand (a place of a binding the block drops is read
            # before the drop; a declaration, a global's or a function's, as the value it names), and carried to its
            # landing (stored in the landing's locals there).
            tm.exit_value_hook(
                e,
                lambda cv: _is_wasm(e, xx(e), cv),
                lambda cv: unwrap_m(
                    e,
                    as_er(
                        e,
                        _operand(
                            e,
                            xx(e),
                            loc(e),
                            _mod(e),
                            e.if_else(
                                has(e, xx(e), cve_type(e, cv), "wgtype_m"),
                                acc(e, xx(e), cve_type(e, cv), "wgtype_m", "base"),
                                cve_type(e, cv),
                            ),
                            cv,
                        ),
                        cve_t(e),
                    ),
                    e.mb.types_exit_value(),
                ),
                holds=True,
            ),
            *composite_exits(e),
            e.p(
                "exit",
                body(
                    e,
                    e.let("out", _insts_new(e)),
                    e.let("br", _br_inst(e, e.call_m(_mod(e), "label_of", a(e, "dest")))),
                    e.if_only(
                        e.not_(e.fld(a(e, "argument"), "is_some")),
                        e.seq(
                            append_code(e, e.v("out"), a(e, "value", "code")),
                            push(e, e.v("out"), e.v("br")),
                            ret_m(e, e.eresult_ok(code_t(e), _code_of(e, e.v("out")))),
                        ),
                    ),
                    # the carried value, stored in the landing's locals
                    e.let("ty", e.fld(a(e, "argument"), "value")),
                    e.let(
                        "v",
                        unwrap_m(
                            e,
                            as_er(e, _operand(e, xx(e), loc(e), _mod(e), e.v("ty"), a(e, "value")), cve_t(e)),
                            code_t(e),
                        ),
                    ),
                    append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                    _store_to(
                        e,
                        loc(e),
                        e.v("out"),
                        _wval_of(e, e.v("v")),
                        e.call_m(_mod(e), "exit_slot", e.rec(e.p("key", a(e, "dest")), e.p("ty", e.v("ty")))),
                    ),
                    push(e, e.v("out"), e.v("br")),
                    e.ret(e.eresult_ok(code_t(e), _code_of(e, e.v("out")))),
                ),
            ),
            e.p("guarded", e.mb.panic(e.s("wasm target: exceptions are not supported"))),
            e.p(
                "exc_cleanup",
                e.mb.panic(e.s("wasm target: exceptions are not supported")),
            ),
            # A cleanup block: land, run the cleanup, continue to the next block.
            e.p(
                "exit_trampoline",
                body(
                    e,
                    e.let("out", _insts_new(e)),
                    push(
                        e,
                        e.v("out"),
                        _inst_bare(
                            e,
                            "label",
                            e.p("name", e.call_m(_mod(e), "label_of", a(e, "key"))),
                        ),
                    ),
                    append_code(e, e.v("out"), a(e, "cleanup")),
                    # a carried value moves on to the next landing's locals
                    e.if_only(
                        e.fld(a(e, "argument"), "is_some"),
                        e.seq(
                            e.let("ty", e.fld(a(e, "argument"), "value")),
                            e.let(
                                "kv",
                                hf_rec(
                                    e,
                                    "h_mat",
                                    e.p("loc", loc(e)),
                                    e.p("mod", _mod(e)),
                                    e.p(
                                        "cv",
                                        cv_of(
                                            e,
                                            code_none(e, loc(e)),
                                            _retag_wval(
                                                e,
                                                e.call_m(
                                                    _mod(e),
                                                    "exit_slot",
                                                    e.rec(e.p("key", a(e, "key")), e.p("ty", e.v("ty"))),
                                                ),
                                                e.v("ty"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            append_code(e, e.v("out"), cve_code(e, e.v("kv"))),
                            _store_to(
                                e,
                                loc(e),
                                e.v("out"),
                                _wval_of(e, e.v("kv")),
                                e.call_m(_mod(e), "exit_slot", e.rec(e.p("key", a(e, "next")), e.p("ty", e.v("ty")))),
                            ),
                        ),
                    ),
                    push(
                        e,
                        e.v("out"),
                        _br_inst(e, e.call_m(_mod(e), "label_of", a(e, "next"))),
                    ),
                    e.ret(e.eresult_ok(code_t(e), _code_of(e, e.v("out")))),
                ),
            ),
            e.p("drop", target_drop_body(e)),
            # A function-level return: the value converted to the function's declared result type now, while the
            # bindings it came from are live (an owned binding moves out); the block exit carries it to the landing.
            e.p(
                "return_function",
                body(
                    e,
                    e.if_only(cve_ended(e, a(e, "cv")), ret_m(e, ok_cve(e, a(e, "cv")))),
                    e.if_only(
                        e.not_(e.fld(in_(e, "fret"), "is_some")),
                        e.mb.panic(e.s("function-level return outside a function compile")),
                    ),
                    e.let("ft", e.fld(in_(e, "fret"), "value")),
                    e.if_only(
                        has(e, xx(e), e.v("ft"), "wvoid"),
                        e.seq(
                            e.if_only(
                                _is_wasm(e, xx(e), a(e, "cv")),
                                ret_m(e, err_cve(e, loc(e), "void function returns a value")),
                            ),
                            ret_m(e, ok_cve(e, a(e, "cv"))),
                        ),
                    ),
                    e.if_only(
                        e.not_(cve_has(e, a(e, "cv"))),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                e.cat(
                                    e.s("return without a value but the function returns "),
                                    bim0(e, e.mb.eval_type(), "desc", e.v("ft")),
                                ),
                            ),
                        ),
                    ),
                    e.ret(
                        ok_cve(
                            e,
                            unwrap_cve_m(
                                e,
                                as_er(e, _operand(e, xx(e), loc(e), _mod(e), e.v("ft"), a(e, "cv")), cve_t(e)),
                            ),
                        )
                    ),
                ),
            ),
            e.p(
                "stage",
                body(
                    e,
                    # every lowered and grafted value is checked before any failure leaves: the errors of all of
                    # them are the stage's
                    gather_let(e, "__sgc"),
                    e.foreach(
                        a(e, "lower_values"),
                        "__l",
                        e.if_only(
                            or_b(
                                e,
                                is_target_code(e, cve_code(e, e.v("__l"))),
                                e.not_(cve_has(e, e.v("__l"))),
                            ),
                            e.seq(*tm.err_push(e, "__sgc", "wasm target: a nested stage may lower constants only")),
                        ),
                    ),
                    e.foreach(
                        a(e, "graft_values"),
                        "__g",
                        e.seq(*tm.err_push(e, "__sgc", "wasm target: a nested stage may not graft")),
                    ),
                    fail_gathered(e, "__sgc", fail_ret(e)),
                    e.let("__ls", e.list_new(e.mb.eval_value())),
                    e.foreach(
                        a(e, "lower_values"),
                        "__l",
                        e.push(e.v("__ls"), cve_value(e, e.v("__l"))),
                    ),
                    e.ret(
                        ok_cve(
                            e,
                            e.call(
                                e.eval_builtin("stage_const"),
                                e.rec(
                                    e.p("loc", loc(e)),
                                    e.p("tree", a(e, "tree")),
                                    e.p("lowers", e.v("__ls")),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            e.p("if", if_hook(e, _arms_body)),
            e.p(
                "loop",
                body(
                    e,
                    e.let("mod", _mod(e)),
                    e.let("out", _insts_new(e)),
                    e.let("head", e.call_m(e.v("mod"), "fresh_label", e.tup())),
                    push(e, e.v("out"), _inst_bare(e, "loop", e.p("name", e.v("head")))),
                    append_code(e, e.v("out"), cve_code(e, a(e, "body"))),
                    e.if_only(
                        e.not_(cve_ended(e, a(e, "body"))),
                        push(e, e.v("out"), _br_inst(e, e.v("head"))),
                    ),
                    push(e, e.v("out"), _inst0_bare(e, "end")),
                    # a loop is left only by a branch out of it: past its `end` (which wasm's validator takes to fall
                    # through) the stack is made polymorphic, as any value position needs
                    push(e, e.v("out"), _inst0(e, loc(e), "trap")),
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
                err_cve(e, loc(e), "wasm target: try/catch/finally is not supported"),
            ),
            e.p("match", match_hook(e, _arms_body)),
        )
    )
    x.append(e.let("wasm_b", e.def_func(e.v("d"), "wasm")))
    x.append(
        e.func_impl(
            e.v("wasm_b"),
            t(e, "wcell"),
            e.option_type_some(t(e, "wmod")),
            e.mb.opt_none_type(),
            e.stage(e.seq(*_mod_new_stmts(e, tm.fresh_unique(e), e.v("arg")), e.ret(e.v("m")))),
        )
    )
    accessor(e, x, "wparam", "ty", ty(e))
    accessor(e, x, "wparam", "slots", e.list_type(str_(e)))
    _initial_bind_impl(e, x, "wt_int")
    _initial_bind_impl(e, x, "wt_float")
    _initial_bind_impl(e, x, "wt_ptr")
    _initial_bind_impl(e, x, "wt_fn")
    _initial_bind_impl(e, x, "wt_fnref")
    _initial_bind_impl(e, x, "wt_void")

    # The unsafe conversions, named: a pointer to another pointer type, a pointer to a 32-bit integer, a 32-bit
    # integer to a pointer. All are retags (every pointer is an i32).
    def base_of(ty_):
        return e.if_else(has(e, xx(e), ty_, "wgtype_m"), acc(e, xx(e), ty_, "wgtype_m", "base"), ty_)

    def wptr(ty_):
        return has(e, xx(e), base_of(ty_), "wptr")

    def wint32(ty_):
        return and_b(
            e,
            has(e, xx(e), base_of(ty_), "wint"),
            e.eq(acc(e, xx(e), base_of(ty_), "wint", "bits"), num(e, 32)),
        )

    def loaded_retag(cv, to):
        # The value as its base type (a global cast to its base, which loads its address), retagged.
        return tm.loaded_as(e, base_of(cve_type(e, cv)), cv, lambda pv: retag_cv(e, pv, to, _xmod(e)))

    tm.named_conv(e, x, "ptr_cast_b", "wasm.ptr_cast", wptr, wptr, loaded_retag)
    tm.named_conv(e, x, "ptr_to_int_b", "wasm.ptr_to_int", wptr, wint32, loaded_retag)
    tm.named_conv(e, x, "int_to_ptr_b", "wasm.int_to_ptr", wint32, wptr, loaded_retag)

    def wfnref(ty_):
        return has(e, xx(e), base_of(ty_), "wfnref")

    tm.named_conv(e, x, "fnref_to_int_b", "wasm.fnref_to_int", wfnref, wint32, loaded_retag)
    tm.named_conv(e, x, "int_to_fnref_b", "wasm.int_to_fnref", wint32, wfnref, loaded_retag)
    _fn_ref_fn(e, x)
    # The type factories as const functions: constants in, constants out, like the builtin factories; the host
    # functions (`h_<name>`) are for other libraries' host code. The dependency factories are host functions
    # (`DEP_FACTORIES`): their results are lowering wrappers, host values.
    for name, spec in [
        ("ptr", "type"),
        ("fnref", "type"),
        ("tuple", ("tuple", "type", ty(e))),
        ("record", ("keyed", "type")),
        ("record_declare", "str"),
        ("fn", ("rec", [("params", ("tuple", "type", ty(e))), ("ret", "type")])),
        ("import_t", ("rec", [("module", "str"), ("name", "str"), ("ty", "type")])),
    ]:
        tm.const_factory(e, x, name + "_b", "wasm." + name, e.v("c_" + name), spec, result="type")
    tm.record_impl_const_fn(e, x, "wasm")
    x.append(e.finish(e.v("d")))
    passthrough = [
        "ptr",
        "fn",
        "fnref",
        "tuple",
        "record",
        "record_declare",
        "record_impl",
        "import_t",
        "func_dep",
        "func_declare",
        "func_impl",
        "alloc_dep",
        "data_dep",
        "cstr_dep",
    ]
    defs = []
    defs.append(e.p("new", e.fld(e.v("wasm_b"), "func")))
    defs.append(e.p("mod_t", t(e, "wmod")))
    # the SipHash key block's identity (the module object's `siphash_key`)
    defs.append(e.p("sip_key_id", e.v("sip_key_id")))
    defs.append(e.p("c_sip_dep", e.v("c_sip_dep")))
    # the type and integer interface ids, for a type delegating a chosen set of a wasm integer's aspects (enum)
    defs.append(e.p("type_id", e.v("wtype_id")))
    defs.append(e.p("int_id", e.v("wint_id")))
    # the integer and pointer interfaces, for the module-level declarations' type checks
    defs.append(e.p("wint_i", t(e, "wint")))
    defs.append(e.p("wptr_i", t(e, "wptr")))
    defs.append(e.p("wgtype_m_i", t(e, "wgtype_m")))
    defs.append(e.p("meta_t", t(e, "wmeta")))
    defs.append(e.p("meta_other", e.v("wm_other")))
    defs.append(e.p("meta_new", e.fld(e.v("wmeta"), "new")))
    for name in passthrough:
        # A dependency factory is a host function (its result is the dependency's lowering wrapper, a host value); a
        # type factory is a const function, so its result is a type for `as` in host code.
        defs.append(
            e.p(
                name,
                (e.v("c_" + name) if name in DEP_FACTORIES else e.fld(e.v(name + "_b"), "func")),
            )
        )
        defs.append(e.p("h_" + name, e.v("c_" + name)))
    for name in CONV_NAMES + ["fn_ref", "fnref_dep"]:
        defs.append(e.p(name, e.fld(e.v(name + "_b"), "func")))
    defs.append(e.p("fn_key", e.v("h_fn_key")))
    defs.append(e.p("dep_key", e.v("h_dep_key")))
    defs.append(e.p("key_fn", e.v("h_key_fn")))
    defs.append(e.p("fnref_dep_keys", e.v("c_fnref_dep_keys")))
    defs.append(e.p("fnkey_t", t(e, "wfkey")))
    for name in tm.FLAT_EXPORTS:
        defs.append(e.p(name, e.v("h_" + name)))
    for obj in [
        "wt_int",
        "wt_float",
        "wt_void",
        "wt_import",
        "wt_ptr",
        "wt_global",
        "wloop_t",
        "wmem_grow",
        "wmem_copy",
        "wmem_size",
        "wmem_fill",
        "wtrap",
        "wunit",
        "wt_tuple",
        "wadep",
        "wreloc",
    ]:
        defs.append(e.p(obj + "_new", e.fld(e.v(obj), "new")))
    defs.append(e.p("wreloc_t", t(e, "wreloc")))
    x.append(e.ret(e.rec(*defs)))

    # The type objects and hooks are made at the stage above: lowered, their constructors (callable types) are the
    # functions this host-facing level calls (`lty`, `mk_arg`); at one level a constructor is a type, not callable.
    SIP_FACTORIES = [
        ("func_dep", [("name", str_(e)), ("params", e.list_type(str_(e))), ("ty", ty(e)), ("body", e.mb.types_expr())]),
        ("func_declare", [("name", str_(e)), ("params", e.list_type(str_(e))), ("ty", ty(e))]),
    ]
    y = []
    y.append(e.let("k", e.lower(e.mb.seq(x))))
    # the module's SipHash cell: its unit compiled now, once
    y.append(e.let("sip_cell", e.call(e.fld(e.v("k"), "c_sip_dep"), e.tup())))
    exported = []
    for spec in INT_SPECS:
        exported.append(spec.name)
        y.append(
            e.let(
                spec.name,
                lty(
                    e,
                    "wt_int",
                    e.rec(
                        e.p("bits", e.int_of(spec.bits)),
                        e.p("signed", e.b(spec.signed)),
                        e.p("min", e.n(spec.min)),
                        e.p("max", e.n(spec.max)),
                    ),
                ),
            )
        )
    for bits in [32, 64]:
        exported.append("f" + str(bits))
        y.append(e.let("f" + str(bits), lty(e, "wt_float", e.rec(e.p("bits", e.int_of(bits))))))
    exported.append("void")
    y.append(e.let("void", lty(e, "wt_void", e.tup())))
    exported.append("unit")
    y.append(e.let("unit", lty(e, "wunit", e.tup())))
    # The trap and the intrinsics (`loop_fn {}`, `memory_*_fn {}`) are lowering wrappers over their types: lowered
    # into a body, the function values that emit the instruction (iterating the loop).
    exported.append("trap")
    y.append(e.let("trap", tm.lower_wrap(e, lty(e, "wtrap", e.tup()))))
    y.append(e.let("d", e.define()))
    exported.extend(DECLARATION_FNS)
    y.append(e.option_type_let())
    y.append(e.let("mod_o", e.def_object(e.v("d"), "wasm module")))
    y.append(e.object_impl(e.v("mod_o"), e.rec(e.p("m", e.fld(e.v("k"), "mod_t")))))
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "render",
            e.tup(),
            # the assembly's eresult as the builder's: a method has no exception channel, so module-level code, which
            # may throw, unwraps it (`target_mb.module_must`)
            e.option_type_some(e.call(e.mb.types_eresult(), _render_t(e, e.fld(e.v("k"), "meta_t")))),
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
        )
    )
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "meta",
            e.fld(e.v("k"), "meta_t"),
            e.option_type_none(),
            e.stage(e.call_m(in_(e, "m"), "meta", e.v("arg"))),
        )
    )
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "cstr",
            str_(e),
            e.option_type_some(e.mb.eval_value()),
            e.stage(
                _kglobal(
                    e,
                    e.call_m(in_(e, "m"), "cstr", e.v("arg")),
                    _kptr(e, e.lower_v("u8")),
                )
            ),
        )
    )
    # The module's SipHash key block (16 zeroed bytes `values.hash` reads) as the alloc dependency defining it, so
    # an app seeds the same block: dependencies are identified by id, never by name.
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "siphash_key",
            e.tup(),
            e.option_type_some(e.mb.eval_value()),
            e.stage(
                tm.lower_wrap(
                    e,
                    e.call(
                        e.fld(e.lower_v("k"), "wadep_new"),
                        e.rec(
                            e.p("id", e.fld(e.lower_v("k"), "sip_key_id")),
                            e.p("name", e.s("siphash_key")),
                            e.p("size", e.n(16)),
                        ),
                    ),
                )
            ),
        )
    )
    # The dependency factories that compile a body (`func_dep`, `func_declare` whose `func_impl` does) take the
    # module's SipHash cell: these wrap the host functions over it.
    for name, fields in SIP_FACTORIES:
        _fn_def(
            e,
            y,
            name,
            e.rec(*[e.p(f, ft) for f, ft in fields]),
            e.mb.eval_value(),
        )
        fn_impl(
            e,
            y,
            name,
            body(
                e,
                e.ret(
                    e.call(
                        e.fld(e.lower_v("k"), "h_" + name),
                        e.rec(*[e.p(f, a(e, f)) for f, _ in fields], e.p("sip", lv(e, "sip_cell"))),
                    )
                ),
            ),
        )
    _declaration_fns(e, y)
    y.append(e.let("wasm_b", e.def_func(e.v("d"), "wasm")))
    y.append(
        e.func_impl(
            e.v("wasm_b"),
            e.tup(),
            e.option_type_some(e.fld(e.v("mod_o"), "type")),
            e.mb.opt_none_type(),
            e.stage(
                mk_arg(
                    e,
                    "mod_o",
                    e.rec(e.p("m", e.call(e.fld(e.lower_v("k"), "new"), lv(e, "sip_cell")))),
                )
            ),
        )
    )
    y.append(e.let("build_b", e.def_func(e.v("d"), "build")))
    y.append(
        e.func_impl(
            e.v("build_b"),
            _render_t(e, e.fld(e.v("k"), "meta_t")),
            e.option_type_some(e.mb.builtin("types", "app")),
            e.mb.opt_none_type(),
            e.stage(
                e.call(
                    e.mb.builtin("app"),
                    e.rec(
                        e.p("executor", e.opt_some(str_(e), e.s("wasmtime"))),
                        e.p("bytes", e.call(e.mb.eval_str_utf8(), a(e, "wat"))),
                    ),
                )
            ),
        )
    )
    y.append(e.finish(e.v("d")))
    ydefs = []
    ydefs.append(e.p("new", e.fld(e.v("wasm_b"), "func")))
    ydefs.append(e.p("build", e.fld(e.v("build_b"), "func")))
    ydefs.append(e.p("mod_t", e.fld(e.v("mod_o"), "type")))
    for name in META_EXPORTS:
        ydefs.append(e.p(name, e.fld(e.v("k"), name)))
    for name in (
        passthrough
        + ["h_" + n for n in passthrough]
        + CONV_NAMES
        + [
            "fn_ref",
            "fnref_dep",
            "fn_key",
            "dep_key",
            "key_fn",
            "fnref_dep_keys",
            "fnkey_t",
            "type_id",
            "int_id",
        ]
        + tm.FLAT_EXPORTS
    ):
        base = name[2:] if name.startswith("h_") else name
        ydefs.append(e.p(name, e.v(base) if base in dict(SIP_FACTORIES) else e.fld(e.v("k"), name)))
    for name in exported:
        ydefs.append(e.p(name, e.v(name)))
    y.append(e.ret(e.rec(*ydefs)))

    top = []
    top.append(e.let("k", e.lower(e.mb.seq(y))))
    exports = []
    for name in ["new", "build", "mod_t"]:
        exports.append(e.p(name, e.fld(e.v("k"), name)))
    for name in META_EXPORTS:
        exports.append(e.p(name, e.fld(e.v("k"), name)))
    for name in (
        passthrough
        + ["h_" + n for n in passthrough]
        + CONV_NAMES
        + [
            "fn_ref",
            "fnref_dep",
            "fn_key",
            "dep_key",
            "key_fn",
            "fnref_dep_keys",
            "fnkey_t",
            "type_id",
            "int_id",
        ]
        + tm.FLAT_EXPORTS
    ):
        exports.append(e.p(name, e.fld(e.v("k"), name)))
    for name in exported:
        exports.append(e.p(name, e.fld(e.v("k"), name)))
    top.append(e.ret(e.rec(*exports)))
    return top
