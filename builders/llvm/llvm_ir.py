"""llvm-ir-22.atz: the LLVM IR target (types, values, module rendering, global data factories).

Conversions: `as` only converts losslessly and never between pointer types or between pointers and integers; a
pointer type casts from itself only. `i1` is the bool (what comparisons yield and `if` reads): it casts from itself
and from a bool constant (`true as i1`) only, never from a number, and no integer type casts from it. The unsafe
conversions are named constant functions taking `{value, to}`: `ptr_cast` (pointer to another pointer type, a retag;
an in-memory global to a pointer type: its address), `fn_to_ptr` (a function under a pointer type: a declared
function's symbol, a function dependency's, defined in the module on first use, or a function reference),
`ptr_to_fn` (a pointer value under a function type: a call of it is an indirect call), `addr_of` (the address of a
place in memory: a binding, field or element holding a struct, an array, a number or a pointer),
`ptr_to_int` (`ptrtoint` to the address-sized `isize`), `int_to_ptr` (`inttoptr` from one) and `num_cast` (the C numeric
conversion: integers wrap, floats truncate into integers, anything rounds into a float; a constant must convert
losslessly). The lossy numeric conversions are also methods on values (`wrap`, `trunc`, `to_float`), each naming one
rule. Binary operators (not shifts) over two numeric types widen losslessly to the type holding the other
(`target_mb.num_op`); signed with unsigned and an integer too wide for the float are errors; a number constant takes
the other operand's type. A null of a given pointer type is `ref_fn({ref: "null", ty})`; a global's address is
`ptr_cast({value: g, to: ptr(elem)})` in target code (its symbol is minted, so a reference is never spelled from the
hint). Declarations (`extern_fn`, `func_fn`, `export_fn`, `export_attrs_fn`, `ref_fn`, the module's
`null` and `cstr`, the data factories' results) are host values: the lowering wrapper (`eval.lower_empty`) over the
llvm type naming the symbol (`lt_global` with its `ref`, `lt_extern` with its name), an empty of that type once
lowered into an llvm body.
Internal symbols are minted per module from a hint; only externs and exported functions carry user names (the C
entry point is a platform layer's export, registry.py `PLATFORMS`). An extern's type (`h_extern_t`) may carry
further IR attributes of its declaration and metadata (`other`) the render adds to its meta once per used extern (an
architecture extension's imports: llvm-wasm32.atz); `export_attrs_fn` is `export_fn` with further IR function
attributes. Dependencies (`func_dep`, `alloc_dep`, `data_dep`, `cstr_dep`, `fnptr_dep_keys`: a constant table of
function pointers, the vtables of iface-llvm.atz and closure-llvm.atz) are identified by the instance, never by name:
two libraries naming a dependency alike define two items. The module's SipHash key block is reached through
`mod.siphash_key()`.

Integers are `i1` (the bool), `i8` to `i64`, `u8` to `u64` (the register targets' shared set) and llvm's own `i128`
(a constant of it is a number literal within ±2^53, as for every integer); `usize` and `isize` are the address-sized
ones of the architecture (llvm_arch.py, imported once: the pointer width; exported as `arch`), the integers of
that width. The render names neither the target triple nor the data layout (both the triple's): the platform layer
building it does. Floats are `f32`
and `f64`; a float type is made from its format, data (`float_fmt`: its bits, IR name, size, integer bound,
strictness and hex literal layout; `h_float(fmt)`), so an architecture extension adds its own (llvm-x86_64.atz's `f80`).
A strict function (`func_strict_fn`, `export_strict_fn`, `func_dep_strict`) is `strictfp`: its float operations and
conversions are constrained intrinsics (dynamic rounding, strict exceptions; `fneg` stays) and its calls `strictfp`, and
a strict format's arithmetic and conversions compile only there. `asm_fn({text, constraints, ty, indirect})` is inline
asm callable as the function type `ty`, `indirect` the parameter indices bound to `*m` constraints (their pointee as
`elementtype`). `atomic_fn({kind, op, ordering, failure, ty})` is an atomic instruction as a callable of the function
type `ty`: `kind` `load` (`(ptr) -> T`), `store` (`(ptr, T) -> void`), `rmw` (`(ptr, T) -> T`, the old value, `op` one
of add, sub, xchg, and, or, xor), `cmpxchg` (`(ptr, T, T) -> T`, the old value: the store happened when it equals the
compared one; `failure` the failed exchange's ordering) or `fence` (`() -> void`), `T` an integer of 8 bits or more,
`ordering` one of monotonic, acquire, release, acq_rel, seq_cst."""

import functools

from .. import target_mb as tm

from collections import namedtuple

from ..core import elem_view, errs, meta, srcmap, values
from .. import target_mb
from . import coro, exc, llvm_arch
from ..target_mb import (
    bind_value_aspects,
    drop_i,
    drop_id,
    elem_id,
    INT_SPECS,
    IntSpec,
    er_str_t,
    composite_shape_impls,
    composite_parts_impl,
    er_cve_t,
    indexed,
    reversed_codes,
    append_code,
    must_ok,
    retag_cv,
    binop_body,
    cmp_body,
    set_impl,
    binding_impl,
    drop_reversed,
    any_elem_drops,
    bind_impl,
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
    fail_if_any,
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
    host_cve,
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
    p_,
    push,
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
    xx,
    xx_t,
)

# The aspects of the numeric types `num_op` widens across: integer, float, target type.
NUM_IFACES = ("lint", "lfloat", "ltype")


def _fn_def(e, out, name, arg_type, ret):
    return target_mb.fn_def(e, out, "llvm", name, arg_type, ret)


RANGE_METHODS = target_mb.ITERATOR_METHODS


def _siphash_t(e):
    """The SipHash function's type, in a body binding `sh_i64` and `sh_i32`: (i64, i64, i64) -> i32."""
    return mk(
        e,
        "lt_fn",
        e.p("params", e.list_new(ty(e), e.v("sh_i64"), e.v("sh_i64"), e.v("sh_i64"))),
        e.p("ret", e.v("sh_i32")),
        e.p("varargs", e.b(False)),
        e.p("throws", e.opt_none(ty(e))),
    )


def _unwrap_s(e, res):
    """The `ok` of `res` in a hook yielding `eresult(str)` (the function compile): its errors are the hook's result."""
    return unwrap_m(e, res, str_(e))


def _lval_t(e):
    return t(e, "lval")


# The fixed debug metadata nodes !0..!5 of every module: line tables only, over the one "file" frames.json whose
# line numbers are frame indices plus one (line 0 is "no location" in DWARF).
DBG_HEADER = [
    'distinct !DICompileUnit(language: DW_LANG_C, file: !3, producer: "alligatorus", isOptimized: false, '
    "runtimeVersion: 0, emissionKind: LineTablesOnly)",
    '!{i32 7, !"Dwarf Version", i32 5}',
    '!{i32 2, !"Debug Info Version", i32 3}',
    '!DIFile(filename: "frames.json", directory: "")',
    "!DISubroutineType(types: !5)",
    "!{null}",
]


def _lmod_t(e):
    return t(e, "lmod")


def _ltail_opt_t(e):
    return e.call(e.mb.types_option(), t(e, "ltail"))


def _lmod_opt_t(e):
    return e.call(e.mb.types_option(), t(e, "lmod"))


META_EXPORTS = ["meta_t", "meta_other", "meta_new"]

# Function keys and the function pointer table dependency over them (`_fnptr_dep_fns`), for libraries' host code.
FNKEY_EXPORTS = ["fn_key", "dep_key", "key_fn", "fnptr_dep_keys", "fnkey_t"]


def render_t(e, meta_t, *extra):
    """A render's type (`ir`, `libs`, `meta` of `meta_t`, `frames`), with the fields `extra` after them."""
    return e.rec(
        e.p("ir", str_(e)),
        e.p("libs", e.list_type(str_(e))),
        e.p("meta", e.list_type(meta_t)),
        e.p("frames", str_(e)),
        *extra,
    )


DATA_FACTORIES = ["const_list", "global_list", "const_def", "global_def"]

# The dependency factories whose errors are the module's (`fn_module_throws`): a coroutine's body compiles at its
# definition and yields types (its frame) the module needs at once, so there is no later use to report them at.
MODULE_THROWING_FACTORIES = ["coro_dep"]

DEP_FACTORIES = [
    "func_dep",
    "func_dep_strict",
    "coro_dep",
    "func_declare",
    "func_impl",
    "alloc_dep",
    "data_dep",
    "cstr_dep",
]

# The integer types: the register targets' shared ones (target_mb.INT_SPECS) and llvm's own i128 (on every
# architecture: LLVM legalizes it as a pair of its 64-bit registers, on wasm32 too).
LLVM_INT_SPECS = INT_SPECS + [IntSpec("i128", 128, True, -(2.0**127), 2.0**127 - 1)]

LlvmPrim = namedtuple("LlvmPrim", ["llvm", "ir", "host", "bits", "signed", "is_float"])

LLVM_PRIMS = [
    LlvmPrim("i8", "i8", "byte", 8, True, False),
    LlvmPrim("u8", "i8", "ubyte", 8, False, False),
    LlvmPrim("i16", "i16", "short", 16, True, False),
    LlvmPrim("u16", "i16", "ushort", 16, False, False),
    LlvmPrim("i32", "i32", "int", 32, True, False),
    LlvmPrim("u32", "i32", "uint", 32, False, False),
    LlvmPrim("i64", "i64", "long", 64, True, False),
    LlvmPrim("u64", "i64", "ulong", 64, False, False),
    LlvmPrim("f32", "float", "float", 32, False, True),
    LlvmPrim("f64", "double", "double", 64, False, True),
]


def _is_prim(e, xx_, ty_, prim):
    return (
        and_b(
            e,
            has(e, xx_, ty_, "lfloat"),
            e.eq(acc(e, xx_, ty_, "lfloat", "bits"), num(e, prim.bits)),
        )
        if prim.is_float
        else and_b(
            e,
            has(e, xx_, ty_, "lint"),
            and_b(
                e,
                e.eq(acc(e, xx_, ty_, "lint", "bits"), num(e, prim.bits)),
                (acc(e, xx_, ty_, "lint", "signed") if prim.signed else e.not_(acc(e, xx_, ty_, "lint", "signed"))),
            ),
        )
    )


# The initializer of a data global (`const_def`, `global_def`, `const_list`, `global_list`): one closed union of
# forms (`llvm.init_<form>`), checked against the global's llvm type when the global is defined; a mismatch panics
# (the host runtime is the program's compile time). `int`/`float`/`ptr`/`null` initialize a scalar, `zero` any type
# (`zeroinitializer`); `bytes`/`ubytes`/`ints`/`floats`/`ptrs` carry an array's elements as one host list (a signed
# or unsigned 8-bit, any integer, any float, any pointer element type); `agg` nests: an array's elements or a struct's
# fields, in order. A pointer initializer is a declaration (a global or function host value): a `ptr(void)` takes
# any, else the pointee must be the declaration's type or its array's element type.
INIT_FORMS = [
    "int",
    "float",
    "ptr",
    "null",
    "zero",
    "bytes",
    "ubytes",
    "ints",
    "floats",
    "ptrs",
    "agg",
]
INIT_LISTS = ["bytes", "ubytes", "ints", "floats", "ptrs", "agg"]
INIT_EXPORTS = ["init_t"] + ["init_" + form for form in INIT_FORMS]


def _init_payloads(e):
    return {
        "int": e.mb.types_long(),
        "float": e.types_double(),
        "ptr": e.mb.eval_value(),
        "null": e.tup(),
        "zero": e.tup(),
        "bytes": e.list_type(e.mb.types_byte()),
        "ubytes": e.list_type(e.mb.builtin("types", "ubyte")),
        "ints": e.list_type(e.mb.types_long()),
        "floats": e.list_type(e.types_double()),
        "ptrs": e.list_type(e.mb.eval_value()),
        "agg": e.list_type(t(e, "linit_u")),
    }


def _prim(name):
    ((prim,),) = [[pr for pr in LLVM_PRIMS if pr.llvm == name]]
    return prim


def _data_defs(e, x):
    """The data initializer union (`linit_u`, its variants `lin_<form>`), the host functions rendering an initializer
    against a type (`h_init_int`, `h_init_ref`, `h_init_ir`) and counting a list form's elements (`h_init_count`),
    and `lmod.data`, which defines the global and yields its declaration (the lowering wrapper over the `lt_global`
    naming its symbol: a constant's is a pointer to the data, a global's the data in memory).
    """
    x.append(e.let("linit_u", e.call_m0(e.v("d"), "union")))
    payloads = _init_payloads(e)
    for form in INIT_FORMS:
        x.append(
            e.let(
                "lin_" + form,
                e.call_m(
                    e.v("linit_u"),
                    "variant",
                    e.rec(e.p("tag", e.s(form)), e.p("type_ref", payloads[form])),
                ),
            )
        )
    cx = a(e, "cx")
    # An integer initializer: `n` within the integer type's range, as text.
    _fn_def(
        e,
        x,
        "h_init_int",
        e.rec(e.p("cx", xx_t(e)), e.p("ty", ty(e)), e.p("n", e.mb.types_long())),
        str_(e),
    )
    fn_impl(
        e,
        x,
        "h_init_int",
        body(
            e,
            e.let("d", e.call_m(a(e, "n"), "to_float", e.types_double())),
            e.if_only(
                or_b(
                    e,
                    e.mb.operator_lt(e.v("d"), acc(e, cx, a(e, "ty"), "lint", "min")),
                    e.mb.operator_gt(e.v("d"), acc(e, cx, a(e, "ty"), "lint", "max")),
                ),
                e.mb.panic(
                    e.cat(
                        e.s("llvm: integer initializer "),
                        to_str(e, a(e, "n")),
                        e.s(" is outside "),
                        ty_desc(e, a(e, "ty")),
                    )
                ),
            ),
            e.ret(to_str(e, a(e, "n"))),
        ),
    )
    # A pointer initializer: the symbol of the declaration `value` (a global or function), checked against the
    # pointee it initializes.
    _fn_def(
        e,
        x,
        "h_init_ref",
        e.rec(e.p("cx", xx_t(e)), e.p("pointee", ty(e)), e.p("value", e.mb.eval_value())),
        str_(e),
    )
    fn_impl(
        e,
        x,
        "h_init_ref",
        body(
            e,
            e.let("gt", target_mb.wrap_type(e, a(e, "value"))),
            e.if_only(
                e.not_(has(e, cx, e.v("gt"), "lgtype_m")),
                e.mb.panic(e.s("llvm: a pointer initializer must be a global or function declaration")),
            ),
            e.let("base", acc(e, cx, e.v("gt"), "lgtype_m", "base")),
            e.let(
                "target",
                e.if_else(
                    acc(e, cx, e.v("gt"), "lgtype_m", "mem"),
                    e.v("base"),
                    e.if_else(
                        has(e, cx, e.v("base"), "lptr"),
                        acc(e, cx, e.v("base"), "lptr", "pointee"),
                        e.v("base"),
                    ),
                ),
            ),
            e.if_only(
                e.not_(
                    or_b(
                        e,
                        has(e, cx, a(e, "pointee"), "lvoid"),
                        or_b(
                            e,
                            is_equal(e, cx, e.v("target"), a(e, "pointee")),
                            and_b(
                                e,
                                has(e, cx, e.v("target"), "larr"),
                                is_equal(
                                    e,
                                    cx,
                                    acc(e, cx, e.v("target"), "larr", "elem"),
                                    a(e, "pointee"),
                                ),
                            ),
                        ),
                    )
                ),
                e.mb.panic(
                    e.cat(
                        e.s("llvm: pointer initializer "),
                        acc(e, cx, e.v("gt"), "lgtype_m", "ref"),
                        e.s(" points to "),
                        ty_desc(e, e.v("target")),
                        e.s(", expected "),
                        ty_desc(e, a(e, "pointee")),
                    )
                ),
            ),
            e.ret(acc(e, cx, e.v("gt"), "lgtype_m", "ref")),
        ),
    )
    # The initializer `init` of a global of type `ty`, as the text after the type in its definition.
    _fn_def(
        e,
        x,
        "h_init_ir",
        e.rec(e.p("mod", _lmod_t(e)), e.p("ty", ty(e)), e.p("init", t(e, "linit_u"))),
        str_(e),
    )
    cxv = e.v("cx")
    tyv = a(e, "ty")
    s = e.v("s")

    def need(iface, what, ty_expr):
        return e.if_only(
            e.not_(has(e, cxv, ty_expr, iface)),
            e.mb.panic(e.cat(e.s("llvm: " + what + " initializer for "), ty_desc(e, ty_expr))),
        )

    def count_check(count, n, what):
        return e.if_only(
            e.not_(e.eq(count, n)),
            e.mb.panic(
                e.cat(
                    e.s("llvm: " + what + " initializer has "),
                    to_str(e, n),
                    e.s(" elements, expected "),
                    to_str(e, count),
                )
            ),
        )

    def elem_ir(ty_expr):
        return _ir_fn(e, cxv, e.opt_some(lt(e, "lmod"), a(e, "mod")), ty_expr)

    def sub_ir(ty_expr, init):
        return hf_rec(
            e,
            "h_init_ir",
            e.p("mod", a(e, "mod")),
            e.p("ty", ty_expr),
            e.p("init", init),
        )

    def list_arm(what, elem_check, item):
        """An array initializer from one host list: the type an array of as many elements, each `item(v)`."""
        return body(
            e,
            need("larr", what, tyv),
            count_check(acc(e, cxv, tyv, "larr", "count"), e.fld(s, "len"), what),
            e.let("elem", acc(e, cxv, tyv, "larr", "elem")),
            elem_check,
            e.let("parts", e.list_new(str_(e))),
            e.foreach(s, "v", push(e, e.v("parts"), item(e.v("v")))),
            ret_m(e, e.cat(e.s("["), e.join(e.v("parts"), ", "), e.s("]"))),
        )

    def byte_arm(prim_name):
        prim = _prim(prim_name)
        return list_arm(
            prim_name + " list",
            e.if_only(
                e.not_(_is_prim(e, cxv, e.v("elem"), prim)),
                e.mb.panic(
                    e.cat(
                        e.s("llvm: " + prim_name + " list initializer for "),
                        ty_desc(e, tyv),
                    )
                ),
            ),
            lambda v: e.cat(e.s("i8 "), to_str(e, v)),
        )

    elem = e.v("elem")
    arms = [
        e.p(
            "int",
            body(
                e,
                need("lint", "integer", tyv),
                ret_m(
                    e,
                    hf_rec(e, "h_init_int", e.p("cx", cxv), e.p("ty", tyv), e.p("n", s)),
                ),
            ),
        ),
        e.p(
            "float",
            body(
                e,
                need("lfloat", "float", tyv),
                ret_m(e, _float_lit(e, _fmt_of(e, cxv, tyv), s)),
            ),
        ),
        e.p(
            "ptr",
            body(
                e,
                need("lptr", "pointer", tyv),
                ret_m(
                    e,
                    hf_rec(
                        e,
                        "h_init_ref",
                        e.p("cx", cxv),
                        e.p("pointee", acc(e, cxv, tyv, "lptr", "pointee")),
                        e.p("value", s),
                    ),
                ),
            ),
        ),
        e.p("null", body(e, need("lptr", "null", tyv), ret_m(e, e.dstr("null")))),
        e.p("zero", e.dstr("zeroinitializer")),
        e.p("bytes", byte_arm("i8")),
        e.p("ubytes", byte_arm("u8")),
        e.p(
            "ints",
            list_arm(
                "integer list",
                need("lint", "integer list", elem),
                lambda v: e.cat(
                    elem_ir(elem),
                    e.s(" "),
                    hf_rec(e, "h_init_int", e.p("cx", cxv), e.p("ty", elem), e.p("n", v)),
                ),
            ),
        ),
        e.p(
            "floats",
            list_arm(
                "float list",
                need("lfloat", "float list", elem),
                lambda v: e.cat(
                    elem_ir(elem),
                    e.s(" "),
                    _float_lit(e, _fmt_of(e, cxv, elem), v),
                ),
            ),
        ),
        e.p(
            "ptrs",
            list_arm(
                "pointer list",
                need("lptr", "pointer list", elem),
                lambda v: e.cat(
                    e.s("ptr "),
                    hf_rec(
                        e,
                        "h_init_ref",
                        e.p("cx", cxv),
                        e.p("pointee", acc(e, cxv, elem, "lptr", "pointee")),
                        e.p("value", v),
                    ),
                ),
            ),
        ),
        e.p(
            "agg",
            body(
                e,
                e.if_only(
                    e.not_(or_b(e, has(e, cxv, tyv, "larr"), has(e, cxv, tyv, "lstruct"))),
                    e.mb.panic(e.cat(e.s("llvm: aggregate initializer for "), ty_desc(e, tyv))),
                ),
                e.let("parts", e.list_new(str_(e))),
                e.if_only(
                    has(e, cxv, tyv, "larr"),
                    e.seq(
                        count_check(acc(e, cxv, tyv, "larr", "count"), e.fld(s, "len"), "array"),
                        e.let("elem", acc(e, cxv, tyv, "larr", "elem")),
                        e.foreach(
                            s,
                            "v",
                            push(
                                e,
                                e.v("parts"),
                                e.cat(elem_ir(elem), e.s(" "), sub_ir(elem, e.v("v"))),
                            ),
                        ),
                    ),
                ),
                e.if_only(
                    has(e, cxv, tyv, "lstruct"),
                    e.seq(
                        e.if_only(
                            e.fld(acc(e, cxv, tyv, "lstruct", "tail"), "is_some"),
                            e.mb.panic(
                                e.cat(
                                    e.s("llvm: a struct with a tail has no constant initializer: "),
                                    ty_desc(e, tyv),
                                )
                            ),
                        ),
                        e.let("fields", acc(e, cxv, tyv, "lstruct", "fields")),
                        count_check(e.fld(e.v("fields"), "len"), e.fld(s, "len"), "struct"),
                        *indexed(e, s, lt(e, "linit_u"), "items"),
                        count_let(e, "fi"),
                        e.foreach(
                            e.v("fields"),
                            "f",
                            e.seq(
                                e.let("fty", e.call_m(e.v("f"), "ty", e.tup())),
                                push(
                                    e,
                                    e.v("parts"),
                                    e.cat(
                                        elem_ir(e.v("fty")),
                                        e.s(" "),
                                        sub_ir(
                                            e.v("fty"),
                                            e.call_m(
                                                e.v("items"),
                                                "get",
                                                to_str(e, e.fld(e.v("fi"), "v")),
                                            ),
                                        ),
                                    ),
                                ),
                                e.incr(e.fld(e.v("fi"), "v")),
                            ),
                        ),
                    ),
                ),
                ret_m(
                    e,
                    e.if_else(
                        has(e, cxv, tyv, "larr"),
                        e.cat(e.s("["), e.join(e.v("parts"), ", "), e.s("]")),
                        e.cat(e.s("{ "), e.join(e.v("parts"), ", "), e.s(" }")),
                    ),
                ),
            ),
        ),
    ]
    fn_impl(
        e,
        x,
        "h_init_ir",
        body(
            e,
            e.let("cx", e.call_m(a(e, "mod"), "xx", e.tup())),
            e.ret(e.match_of(a(e, "init"), "s", None, *arms)),
        ),
    )
    # The element count a list form carries (the array type of `const_list`/`global_list` derives from it).
    _fn_def(e, x, "h_init_count", t(e, "linit_u"), int_t(e))
    fn_impl(
        e,
        x,
        "h_init_count",
        e.match_of(
            e.v("arg"),
            "s",
            None,
            *[e.p(form, e.fld(s, "len")) for form in INIT_LISTS],
            *[
                e.p(
                    form,
                    e.mb.panic(
                        e.s(
                            "llvm: a list global takes a list initializer (bytes, ubytes, ints, floats, ptrs or "
                            "agg), not " + form
                        )
                    ),
                )
                for form in INIT_FORMS
                if form not in INIT_LISTS
            ],
        ),
    )
    method(
        e,
        x,
        "lmod",
        "data",
        e.rec(
            e.p("konst", bool_t(e)),
            e.p("name", str_(e)),
            e.p("ty", ty(e)),
            e.p("init", t(e, "linit_u")),
        ),
        e.mb.eval_value(),
        e.seq(
            e.let(
                "text",
                hf_rec(
                    e,
                    "h_init_ir",
                    e.p("mod", outer(e)),
                    e.p("ty", a(e, "ty")),
                    e.p("init", a(e, "init")),
                ),
            ),
            e.let(
                "gname",
                e.call_m(
                    outer(e),
                    "add_global",
                    e.rec(
                        e.p("konst", a(e, "konst")),
                        e.p("name", a(e, "name")),
                        e.p("ty", a(e, "ty")),
                        e.p("init", e.v("text")),
                    ),
                ),
            ),
            e.ret(
                e.call(
                    e.mb.eval_lower_empty(),
                    e.mb.as_(
                        mk(
                            e,
                            "lt_global",
                            e.p("ref", e.v("gname")),
                            e.p(
                                "base",
                                e.if_else(
                                    a(e, "konst"),
                                    e.mb.as_(
                                        mk(e, "lt_ptr", e.p("pointee", a(e, "ty"))),
                                        ty(e),
                                    ),
                                    a(e, "ty"),
                                ),
                            ),
                            e.p("mem", e.not_(a(e, "konst"))),
                        ),
                        ty(e),
                    ),
                )
            ),
        ),
    )


def _fold_join(e, parts, open_, close):
    return e.mb.labeled(
        "fold",
        e.seq(
            e.let("accs", e.map_new(str_(e), cve_t(e))),
            e.call_m(e.v("accs"), "put", e.tup(e.s("0"), host_cve(e, e.stage(e.s(open_))))),
            e.let("fi", e.rec(e.p("i", e.int_of(0)))),
            e.foreach(
                parts,
                "p",
                e.seq(
                    e.let("k0", to_str(e, e.fld(e.v("fi"), "i"))),
                    e.incr(e.fld(e.v("fi"), "i")),
                    e.call_m(
                        e.v("accs"),
                        "put",
                        e.tup(
                            to_str(e, e.fld(e.v("fi"), "i")),
                            host_cve(
                                e,
                                e.stage(
                                    e.cat(
                                        graft(e, e.call_m(e.v("accs"), "get", e.v("k0"))),
                                        e.lower(
                                            e.if_else(
                                                e.eq(e.fld(e.v("fi"), "i"), num(e, 1)),
                                                e.dstr(""),
                                                e.dstr(", "),
                                            )
                                        ),
                                        graft(e, e.v("p")),
                                    )
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.mb.return_to(
                "fold",
                host_cve(
                    e,
                    e.stage(
                        e.cat(
                            graft(
                                e,
                                e.call_m(e.v("accs"), "get", to_str(e, e.fld(e.v("fi"), "i"))),
                            ),
                            e.s(close),
                        )
                    ),
                ),
            ),
        ),
    )


def _ir_arg_xx(e):
    return e.call_m(e.v("arg"), "xx", e.tup())


def _ir_arg_mod(e):
    return e.call_m(e.v("arg"), "mod", e.tup())


def _ir_fn(e, xx_, mod_, ty_):
    return hf_rec(e, "h_ir", e.p("xx", xx_), e.p("mod", mod_), e.p("ty", ty_))


def _insts_t(e):
    return e.list_type(t(e, "linst"))


def _mod(e):
    return in_(e, "mod")


def _xmod(e):
    return _xmod_in(e, e.mb.types_cve())


def _xmod_must(e):
    """The current llvm module from `arg.xx`, in a host function that throws its errors."""
    return e.call_m(
        must_ok(
            e,
            e.call(
                e.mb.reinterpret(),
                e.tup(loc(e), e.fld(xx(e), "target"), lt(e, "ltarget")),
            ),
        ),
        "mod",
        e.tup(),
    )


def _xmod_in(e, ret_inner):
    return e.call_m(
        unwrap_m(
            e,
            e.call(
                e.mb.reinterpret(),
                e.tup(loc(e), e.fld(xx(e), "target"), lt(e, "ltarget")),
            ),
            ret_inner,
        ),
        "mod",
        e.tup(),
    )


def _int_ty(e, name):
    return tm.int_ty(e, "lt_int", name)


def _initial_bind_impl(e, x, obj):
    """`initial_bind`: a parameter slot of this target becomes this target's binding, typed as the parameter (a type
    delegating its aspects here keeps its own identity)."""
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_initial_bind(),
            e.p(
                "initial_bind",
                e.seq(
                    e.let(
                        "ps",
                        e.call(
                            e.mb.must_reinterpret(),
                            e.tup(a(e, "slot"), lt(e, "lparam")),
                        ),
                    ),
                    e.ret(
                        e.eresult_ok(
                            e.mb.eval_binding(),
                            mk(
                                e,
                                "lbinding",
                                e.p("ty", e.call_m(e.v("ps"), "ty", e.tup())),
                                e.p("ptr", e.call_m(e.v("ps"), "ptr", e.tup())),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _conv_methods(e, x):
    """Lossy numeric conversions as methods on int and float values (`as` only converts losslessly): `wrap(T)` wraps an
    integer into the integer type `T` (two's complement: truncation, extension by the source's signedness, or a
    reinterpretation at the same width); `trunc(T)` truncates a float toward zero into the integer type `T`;
    `to_float(T)` rounds an integer or a float to the float type `T`. One bound method type each (`lconv_wrap`,
    `lconv_trunc`, `lconv_to_float`)."""
    to = e.v("to")
    v = e.v("v")
    st = e.v("st")

    def when(cond, result):
        return e.if_only(cond, ret_m(e, result))

    def kinds(src, dest):
        return and_b(e, has(e, xx(e), st, src), has(e, xx(e), to, dest))

    def conversion(op_, *stmts):
        target_mb.conversion_method(e, x, "lconv_" + op_, "llvm", _xmod(e), op_, stmts)

    conversion(
        "wrap",
        e.if_only(
            kinds("lint", "lint"),
            e.seq(
                e.let("sb", cv_bits(e, st, "lint")),
                e.let("tb", acc(e, xx(e), to, "lint", "bits")),
                when(e.eq(e.v("sb"), e.v("tb")), retag_cv(e, v, to, _xmod(e))),
                when(
                    e.mb.operator_gt(e.v("sb"), e.v("tb")),
                    _conv(e, e.s("trunc"), v, to),
                ),
                ret_m(
                    e,
                    _conv(
                        e,
                        e.if_else(
                            acc(e, xx(e), st, "lint", "signed"),
                            e.dstr("sext"),
                            e.dstr("zext"),
                        ),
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
            kinds("lfloat", "lint"),
            _conv(
                e,
                e.if_else(
                    acc(e, xx(e), to, "lint", "signed"),
                    e.dstr("fptosi"),
                    e.dstr("fptoui"),
                ),
                v,
                to,
            ),
        ),
    )
    conversion(
        "to_float",
        when(
            kinds("lint", "lfloat"),
            _conv(
                e,
                e.if_else(
                    acc(e, xx(e), st, "lint", "signed"),
                    e.dstr("sitofp"),
                    e.dstr("uitofp"),
                ),
                v,
                to,
            ),
        ),
        e.if_only(
            kinds("lfloat", "lfloat"),
            e.seq(
                e.let("sb", cv_bits(e, st, "lfloat")),
                e.let("tb", acc(e, xx(e), to, "lfloat", "bits")),
                when(e.eq(e.v("sb"), e.v("tb")), retag_cv(e, v, to, _xmod(e))),
                when(
                    e.mb.operator_gt(e.v("sb"), e.v("tb")),
                    _conv(e, e.s("fptrunc"), v, to),
                ),
                ret_m(e, _conv(e, e.s("fpext"), v, to)),
            ),
        ),
    )
    target_mb.method_fields(e, x, "lt_int", [("wrap", "lconv_wrap"), ("to_float", "lconv_to_float")])
    target_mb.method_fields(e, x, "lt_float", [("trunc", "lconv_trunc"), ("to_float", "lconv_to_float")])


def _int_hash_body(e):
    """values.hash for ints: SipHashed a 64-bit word at a time from the low end, so every bit is hashed: the first
    word is the value widened (or kept, at 64 bits) to i64, or its low 64 bits; each further word (the value shifted
    down past the words hashed, its low 64 bits) is xored with the hash so far (widened to i64) before it is hashed."""
    i64 = lambda: e.lower(e.v("sh_i64"))  # noqa: E731

    def sip(to_i64, cv):
        return target_mb.sip_hash_dep(
            e,
            False,
            to_i64,
            e.p("ty", mk(e, "lt_arr", e.p("elem", e.v("sh_i64")), e.p("count", e.int_of(2)))),
            _siphash_t(e),
            _xmod_must(e),
            [],
            e.v("keyp"),
            cv=cv,
            symbolic=True,
        )

    def next_word(x):
        # the hash so far first: its code (the earlier words', the value's) runs before this word reads the value
        word = e.call(e.fld(e.mb.operator_shr(x, e.lower(e.v("hw"))), "wrap"), i64())
        return e.mb.operator_xor(e.call(e.fld(graft(e, e.v("hh")), "wrap"), i64()), word)

    return body(
        e,
        e.let("sh_i64", e.mb.as_(_int_ty(e, "i64"), e.mb.eval_type())),
        e.let("sh_i32", e.mb.as_(_int_ty(e, "i32"), e.mb.eval_type())),
        e.let("pi64", mk(e, "lt_ptr", e.p("pointee", e.v("sh_i64")))),
        e.if_only(e.eq(in_(e, "bits"), num(e, 64)), e.ret(sip(lambda x: x, a(e, "cv")))),
        # the value as an SSA value (a place is loaded once): its code runs with the first word, each further word
        # reads the register
        e.let(
            "hx",
            unwrap_cve_m(e, as_er(e, target_mb.ssa(e, xx(e), loc(e), _xmod(e), a(e, "cv")), cve_t(e))),
        ),
        e.let("hh", unwrap_cve_m(e, sip(lambda x: e.call(e.fld(x, "wrap"), i64()), e.v("hx")))),
        e.let("hw", e.mb.as_(e.int_of(64), e.mb.types_int())),
        e.mb.labeled(
            "words",
            e.mb.loop(
                e.seq(
                    e.if_only(e.mb.operator_ge(e.v("hw"), in_(e, "bits")), e.mb.return_label("words")),
                    e.mb.set(
                        e.v("hh"),
                        unwrap_cve_m(e, sip(next_word, cv_of(e, code_none(e, loc(e)), cve_value(e, e.v("hx"))))),
                    ),
                    e.mb.set(e.v("hw"), e.mb.operator_add(e.v("hw"), e.int_of(64))),
                )
            ),
        ),
        e.ret(ok_cve(e, e.v("hh"))),
    )


def _ptr_hash_body(e):
    """values.hash for pointers: the address as i64 (`ptrtoint`, on the host: the named conversion is bound after
    the pointer type), SipHashed."""
    return body(
        e,
        e.let("sh_i64", e.mb.as_(_int_ty(e, "i64"), e.mb.eval_type())),
        e.let("sh_i32", e.mb.as_(_int_ty(e, "i32"), e.mb.eval_type())),
        e.let("pi64", mk(e, "lt_ptr", e.p("pointee", e.v("sh_i64")))),
        e.let(
            "pcv",
            unwrap_cve_m(
                e,
                tm.loaded_as(
                    e,
                    cve_type(e, a(e, "cv")),
                    a(e, "cv"),
                    lambda v: _conv(e, e.s("ptrtoint"), v, e.v("sh_i64")),
                ),
            ),
        ),
        e.ret(
            target_mb.sip_hash_dep(
                e,
                False,
                lambda x: x,
                e.p(
                    "ty",
                    mk(
                        e,
                        "lt_arr",
                        e.p("elem", e.v("sh_i64")),
                        e.p("count", e.int_of(2)),
                    ),
                ),
                _siphash_t(e),
                _xmod_must(e),
                [],
                e.v("keyp"),
                cv=e.v("pcv"),
                symbolic=True,
            )
        ),
    )


# SipHash-1-3 (the hash aspect of ints and pointers): one 64-bit word under a 128-bit key. The key lives in the
# module's zeroed `siphash_key` block (an `alloc_dep`), so an app may seed it at startup; the function itself is the
# `siphash13_u64` dependency, one per module: its cell is made by `c_sip_dep` when this module compiles and handed to
# every builder (`new(cell)`, `child`, the dependency factories); target_mb.sip_hash_dep reads it from the builder.


def _lval_of(e, cve_tp):
    return reinterpret(e, cve_value(e, cve_tp), "lval")


def _lval_new(e, ty_, ref):
    return mk(e, "lval", e.p("ty", ty_), e.p("source", e.call(e.lower_v("ls_ssa"), ref)))


def _lval_mem(e, ty_, ptr):
    return mk(e, "lval", e.p("ty", ty_), e.p("source", e.call(e.lower_v("ls_mem"), ptr)))


def _lval_comps(e, ty_, parts):
    """A composite literal: its components as code values, materialized when the value is used whole."""
    return _lval_comps_at(e, ty_, parts, e.opt_none(str_(e)))


def _lval_comps_at(e, ty_, parts, place):
    """A composite of its components (code values) at `place` (an option: a composite binding's one slot, whose
    parts are places within it; none for a literal)."""
    return mk(
        e,
        "lval",
        e.p("ty", ty_),
        e.p("source", e.call(e.lower_v("ls_comps"), mk(e, "lcomps", e.p("parts", parts), e.p("place", place)))),
    )


def _lval_slot(e, ty_, ptr):
    """A composite binding's part value already stored at its slot `ptr` (a place within the composite's slot): the
    part's binding adopts the slot (h_store_new stores nothing)."""
    return mk(e, "lval", e.p("ty", ty_), e.p("source", e.call(e.lower_v("ls_slot"), ptr)))


def _comps_parts(e, comps):
    return e.call_m(comps, "parts", e.tup())


def _component_cvs(e, loc_, mod_, ty_, elems, lval):
    """Statements binding `qcs` to the components of the composite value `lval` of type `ty_` as code values: a
    literal's own (each with its code), a materialized value's extracted (one instruction each).
    """
    return [
        e.let("qcs", e.list_new(cve_t(e))),
        e.match_of(
            e.call_m(lval, "source", e.tup()),
            "s",
            e.seq(
                *indexed(e, elems, ty(e), "cem"),
                count_let(e, "ci"),
                e.foreach(
                    elems,
                    "_",
                    e.seq(
                        e.let("out", _insts_new(e)),
                        *_component_of(
                            e,
                            loc_,
                            mod_,
                            ty_,
                            lval,
                            e.fld(e.v("ci"), "v"),
                            e.call_m(e.v("cem"), "get", to_str(e, e.fld(e.v("ci"), "v"))),
                        ),
                        push(e, e.v("qcs"), cv_of(e, _code_of(e, e.v("out")), e.v("cp"))),
                        e.incr(e.fld(e.v("ci"), "v")),
                    ),
                ),
            ),
            e.p("comps", e.foreach(_comps_parts(e, e.v("s")), "pc", push(e, e.v("qcs"), e.v("pc")))),
        ),
    ]


def _lv_mem(e, lval_tp):
    return e.call_m(lval_tp, "mem", e.tup())


def _lv_place(e, lval_tp):
    """option(str): the address of the value `lval_tp` when it is a place (in memory, a composite binding's use at
    its one slot, or a part stored at its place within a composite being bound)."""
    return e.match_of(
        e.call_m(lval_tp, "source", e.tup()),
        "__ps",
        e.opt_none(str_(e)),
        e.p("mem", e.opt_some(str_(e), e.v("__ps"))),
        e.p("comps", e.call_m(e.v("__ps"), "place", e.tup())),
        e.p("slot", e.opt_some(str_(e), e.v("__ps"))),
    )


def _lv_is_mem(e, lval_tp):
    return e.eq(e.call_m(lval_tp, "is_mem", e.tup()), num(e, 1))


def _holds_frame(e, ty_):
    return hf_rec(e, "h_holds_frame", e.p("xx", xx(e)), e.p("ty", ty_))


def _frame_refuse(e, ty_):
    """Statement of a failing host function over `xx` and `loc`: the compile error when the type `ty_` is or holds a
    coroutine frame (`h_holds_frame`), which is never a register value (coro.py: a frame is a place from its
    construction). The two ways a value is put in a register, `h_ssa` (a binding storing a value, `h_store_new`, an
    assignment, a block's result) and `h_operand` (a call's argument, a return, a struct initializer's field, an
    assigned value: every conversion to a type), refuse it here, so a frame is not rebound, passed, returned,
    assigned, composed or stored by value, and a `co.new(args)` temporary is bound or addressed; a frame made by
    `co.new(args)` is bound by `h_store_new`'s `slot` arm, which adopts its slot without a register."""
    return e.if_only(
        _holds_frame(e, ty_),
        fail_err(
            e,
            loc(e),
            e.cat(
                e.s("a coroutine frame is a place, never a register value ("),
                ty_desc(e, ty_),
                e.s(
                    " is or holds one): bind co.new(args), whose binding adopts the frame's slot, or take its address"
                    " (llvm.addr_of); a frame is not rebound, passed, returned, assigned or stored by value"
                ),
            ),
        ),
    )


def _operand(e, xx_, loc_, mod_, ty_, cv):
    return hf_rec(
        e,
        "h_operand",
        e.p("xx", xx_),
        e.p("loc", loc_),
        e.p("mod", mod_),
        e.p("ty", ty_),
        e.p("cv", cv),
    )


def _insts_new(e):
    return e.list_new(lt(e, "linst"))


def _loc_opt_t(e):
    return e.call(e.mb.types_option(), loc_t(e))


def _inst(e, loc_, variant, *fields):
    """An instruction at `loc_`, the expression it computes: its `!dbg` names that location's frame."""
    return _inst_at(e, e.opt_some(loc_t(e), loc_), variant, *fields)


def _inst_bare(e, variant, *fields):
    """A structural instruction (label, branch, dependency) with no location of its own."""
    return _inst_at(e, e.opt_none(loc_t(e)), variant, *fields)


def _inst_at(e, loc_opt, variant, *fields):
    return mk(
        e,
        "linst",
        e.p("k", e.call(e.lower_v("li_" + variant), e.rec(*fields))),
        e.p("loc", loc_opt),
    )


def _dep_inst(e, variant, *fields):
    dep = mk(e, "ldep", e.p("k", e.call(e.lower_v(variant), e.rec(*fields))))
    meta_ = mk(e, "lmeta", e.p("k", e.call(e.lower_v("lm_dep"), e.rec(e.p("dep", dep)))))
    return _inst_bare(e, "meta", e.p("meta", meta_))


def _code_of(e, insts):
    return hf(e, "h_code", insts)


def _exit_slot(e, key, ty_):
    """The slot carrying a value of `ty_` into the landing `key` (a jump key), made on first use."""
    return hf_rec(
        e, "h_exit_slot", e.p("mod", _mod(e)), e.p("label", e.call_m(_mod(e), "label_of", key)), e.p("ty", ty_)
    )


def _is_llvm(e, xx_, cv):
    return hf_rec(e, "h_is_llvm", e.p("xx", xx_), e.p("cv", cv))


def _def_variant(e, out, tag, type_ref):
    out.append(
        e.let(
            "li_" + tag,
            e.call_m(
                e.v("linst_u"),
                "variant",
                e.rec(e.p("tag", e.s(tag)), e.p("type_ref", type_ref)),
            ),
        )
    )


def _fresh(e, mod_):
    return e.call_m(mod_, "fresh", e.tup())


def _fresh_label(e, mod_):
    return e.call_m(mod_, "fresh_label", e.tup())


def _lv_ref(e, lval_tp):
    return e.call_m(lval_tp, "ref", e.tup())


def _lv_ty(e, lval_tp):
    return e.call_m(lval_tp, "ty", e.tup())


def _store_inst(e, loc_, val, ptr):
    return _inst(e, loc_, "store", e.p("val", val), e.p("ptr", ptr))


def _label_inst(e, name):
    return _inst_bare(e, "label", e.p("name", name))


def _br_inst(e, name):
    return _inst_bare(e, "br", e.p("name", name))


def _inst_binop_i64(e, loc_, res, op_, a_, b):
    return push(
        e,
        e.v("out"),
        _inst(
            e,
            loc_,
            "binop",
            e.p("res", _lval_new(e, e.v("i64"), e.v(res))),
            e.p("op", e.s(op_)),
            e.p("a", _lval_new(e, e.v("i64"), a_)),
            e.p("b", _lval_new(e, e.v("i64"), b)),
        ),
    )


def _load_inst(e, loc_, res, ty_, ptr):
    return _inst(e, loc_, "load", e.p("res", _lval_new(e, ty_, res)), e.p("ptr", ptr))


def _rendered_lets(e):
    """The rendered lists and the run state: `out` the lines; `locs` and `runs` the location each line's `!dbg`
    names, run-length encoded (a run is a signed count of consecutive lines: positive, the lines at the next
    location of `locs`; negative, structural lines with none), so a location is stored once per instruction, not
    per line; `rs` the open run (`key`: the instruction index of a location run, -1 structural, -2 none yet)."""
    return [
        e.let("out", e.list_new(str_(e))),
        e.let("locs", e.list_new(loc_t(e))),
        e.let("runs", e.list_new(int_t(e))),
        e.let("rs", e.rec(e.p("key", e.int_of(-2)), e.p("run", e.int_of(0)))),
    ]


def _run_flush(e):
    """Closes the open run (`tm.run_flush`): its signed length onto `runs`."""
    return tm.run_flush(e, e.v("runs"), e.v("rs"))


def _emit(e, line, key, loc_opt):
    """The rendered `line` onto `out`, in the run keyed `key` (an instruction index, or -1 for a structural line)
    at the location `loc_opt` (`tm.run_line`); the assembler appends the `, !dbg !N` suffix."""
    return tm.run_line(e, e.v("out"), e.v("locs"), e.v("runs"), e.v("rs"), line, key, loc_opt)


def _emit_at(e, line):
    """`_emit` at the location of the instruction `i0` being rendered (the `ii`th; structural when it has none)."""
    loc_opt = e.call_m(e.v("i0"), "loc", e.tup())
    return _emit(e, line, e.if_else(e.fld(loc_opt, "is_some"), e.fld(e.v("ii"), "v"), e.int_of(-1)), loc_opt)


def _emit_bare(e, line):
    """`_emit` of a structural line (a label, a branch, an alloca)."""
    return _emit(e, line, e.int_of(-1), e.opt_none(loc_t(e)))


def _rendered_rec(e):
    """The rendered lists as the `_rendered_t` record (close the open run first: `_run_flush`)."""
    return e.rec(e.p("lines", e.v("out")), e.p("locs", e.v("locs")), e.p("runs", e.v("runs")))


def _rendered_t(e):
    """Rendered instructions: the lines, and the location each line's `!dbg` names as `locs` + `runs`
    (`_rendered_lets`)."""
    return e.rec(
        e.p("lines", e.list_type(str_(e))),
        e.p("locs", e.list_type(loc_t(e))),
        e.p("runs", e.list_type(int_t(e))),
    )


def _render_arm(e, *line_parts):
    return e.seq(
        _emit_at(e, e.cat(*line_parts)),
        e.mb.set(e.fld(e.v("st"), "open"), e.b(True)),
    )


def _count_ref(e, name):
    return e.call_m(
        e.v("refs"),
        "put",
        e.tup(
            name,
            e.mb.operator_add(
                e.mb.as_(e.call_m(e.v("refs"), "get", name), e.mb.types_int()),
                e.int_of(1),
            ),
        ),
    )


def _flush_pend(e):
    return e.seq(
        e.if_only(
            e.fld(e.fld(e.v("st"), "pend"), "is_some"),
            _emit_bare(e, e.cat(e.s("  br label %"), e.fld(e.fld(e.v("st"), "pend"), "value"))),
        ),
        e.mb.set(e.fld(e.v("st"), "pend"), e.opt_none(str_(e))),
    )


def _strictfp(e):
    """The ` strictfp` attribute of a call rendered in a strict function (`lmod.strict`), else nothing."""
    return e.if_else(in_(e, "strict"), e.dstr(" strictfp"), e.dstr(""))


def _render_terminator(e, *line_parts):
    return e.seq(
        _emit_at(e, e.cat(*line_parts)),
        e.mb.set(e.fld(e.v("st"), "open"), e.b(False)),
    )


def _ir_of(e, ty_):
    return e.call_m(outer(e), "ir", ty_)


def _typed_of(e, lval_tp):
    return e.call_m(outer(e), "typed", lval_tp)


def _hex_layout_t(e):
    """A binary float layout LLVM spells in hex (`0x<prefix><digits>`, the value's bits): `exponent` bits of biased
    exponent, an `explicit` integer bit or none, `fraction` bits of fraction, after the sign bit."""
    return e.rec(
        e.p("prefix", str_(e)),
        e.p("exponent", int_t(e)),
        e.p("explicit", bool_t(e)),
        e.p("fraction", int_t(e)),
    )


def _fmt_t(e):
    """A float format: its value bits, its IR type, its storage size (aligned to it), the bound of the integers it
    holds exactly (an integer type whose range lies within casts to it), whether it computes only in a strict
    function, and how a constant is spelled: `hex`, the layout of a format wider than double in exponent and
    fraction (so it holds every host double exactly), or none: spelled as the double it is (`float`'s rounded to a
    float first)."""
    return e.rec(
        e.p("bits", int_t(e)),
        e.p("ir", str_(e)),
        e.p("size", int_t(e)),
        e.p("int_bound", e.types_double()),
        e.p("strict", bool_t(e)),
        e.p("hex", e.call(e.mb.types_option(), _hex_layout_t(e))),
    )


def float_fmt(e, bits, ir, size, int_bound, strict, hex_):
    """A float format record (`_fmt_t`) of constants; `hex_` None or (prefix, exponent, explicit, fraction)."""
    hex_t = _hex_layout_t(e)
    return e.rec(
        e.p("bits", e.int_of(bits)),
        e.p("ir", e.s(ir)),
        e.p("size", e.int_of(size)),
        e.p("int_bound", e.mb.as_(e.n(int_bound), e.types_double())),
        e.p("strict", e.b(strict)),
        e.p(
            "hex",
            (
                e.opt_none(hex_t)
                if hex_ is None
                else e.opt_some(
                    hex_t,
                    e.rec(
                        e.p("prefix", e.s(hex_[0])),
                        e.p("exponent", e.int_of(hex_[1])),
                        e.p("explicit", e.b(hex_[2])),
                        e.p("fraction", e.int_of(hex_[3])),
                    ),
                )
            ),
        ),
    )


def _fmt_of(e, xx_, ty_):
    """The float format of the float type `ty_`."""
    return acc(e, xx_, ty_, "lfloat", "fmt")


def _float_lit(e, fmt, d):
    """The IR literal of the constant host double `d` in the float format `fmt` (`h_float_lit`)."""
    return hf_rec(e, "h_float_lit", e.p("fmt", fmt), e.p("d", d))


# The operands of a constrained float operation: the rounding mode is the one the program set (an x87 control
# word), and exceptions are strict (no reordering or speculation across the environment changes).
FP_ROUND = '!"round.dynamic"'
FP_EXCEPT = '!"fpexcept.strict"'


def _fp_meta(e, *items):
    """A constrained operation's metadata operands (strings, or string expressions)."""
    return e.list_new(str_(e), *[e.s(i) if isinstance(i, str) else i for i in items])


def _fp_sfx(e, ty_):
    """The intrinsic name suffix of an int or float type (`i32`, `f80`)."""
    return e.if_else(
        has(e, xx(e), ty_, "lfloat"),
        e.cat(e.s("f"), to_str(e, acc(e, xx(e), ty_, "lfloat", "bits"))),
        e.cat(e.s("i"), to_str(e, acc(e, xx(e), ty_, "lint", "bits"))),
    )


def _is_strict_float(e, ty_):
    """`ty_` is a float type whose format computes only in a strict function."""
    return and_b(e, has(e, xx(e), ty_, "lfloat"), e.fld(_fmt_of(e, xx(e), ty_), "strict"))


def _mod_strict(e):
    """The function being compiled is strict (in a host form taking `mod`)."""
    return e.call_m(a(e, "mod"), "strict", e.tup())


def _float_strict_check(e, ty_, op_):
    """A float format marked strict (its `strict`: results depend on a floating point environment the
    program sets, which the compiler leaves alone and need not keep anywhere else) only computes in a strict
    function."""
    return e.if_only(
        and_b(e, _is_strict_float(e, ty_), e.not_(_mod_strict(e))),
        fail_err(
            e,
            loc(e),
            e.cat(
                e.s("llvm: "),
                e.fld(_fmt_of(e, xx(e), ty_), "ir"),
                e.s(" "),
                op_,
                e.s(" outside a strict function (define it with func_strict_fn, export_strict_fn or func_dep_strict)"),
            ),
        ),
    )


def _fpc_inst(e, name, ret, args, meta):
    """The constrained operation `name` yielding `ret` into the host form's fresh `r`."""
    return _inst(
        e,
        loc(e),
        "fpc",
        e.p("res", _lval_new(e, ret, e.v("r"))),
        e.p("name", name),
        e.p("ret", ret),
        e.p("args", e.list_new(lt(e, "lval"), *args)),
        e.p("meta", meta),
    )


def _signed_op(e, signed, unsigned):
    return e.if_else(in_(e, "signed"), e.dstr(signed), e.dstr(unsigned))


def _conv(e, op_, from_, to):
    return target_mb.host_op_cve(e, "h_conv", _xmod(e), e.p("op", op_), e.p("a", from_), e.p("to", to))


def _literal(e, ty_, ref):
    return hf_rec(e, "h_literal", e.p("loc", loc(e)), e.p("ty", ty_), e.p("ref", ref))


def _if_branch_stmts(e, cv_var, fail):
    """Statement: one arm's result `cv_var` into the arms' slot (`arms_branch`); its errors leave by `fail` (a
    `fail_collect` of the hook's arm collector, so every arm is checked)."""
    valued = and_b(e, cve_has(e, e.v(cv_var)), _is_llvm(e, xx(e), e.v(cv_var)))
    return e.seq(
        e.if_only(
            and_b(
                e,
                cve_has(e, e.v(cv_var)),
                and_b(
                    e,
                    e.not_(_is_llvm(e, xx(e), e.v(cv_var))),
                    e.not_(hf_rec(e, "h_is_unit", e.p("xx", xx(e)), e.p("cv", e.v(cv_var)))),
                ),
            ),
            fail("if branches must yield llvm values"),
        ),
        target_mb.arms_branch(
            e,
            cv_var,
            valued,
            [
                e.let(
                    "bv",
                    tm.unwrap_or(
                        e,
                        as_er(
                            e,
                            target_mb.ssa(e, xx(e), loc(e), e.v("mod"), e.v(cv_var)),
                            cve_t(e),
                        ),
                        fail,
                    ),
                ),
                target_mb.arms_first_valued(
                    e,
                    cve_type(e, e.v("bv")),
                    e.mb.set(
                        e.fld(e.v("st"), "slot"),
                        e.call_m(e.v("mod"), "slot", cve_type(e, e.v("bv"))),
                    ),
                ),
                append_code(e, e.v("out"), cve_code(e, e.v("bv"))),
                push(
                    e,
                    e.v("out"),
                    _store_inst(e, loc(e), _lval_of(e, e.v("bv")), e.fld(e.v("st"), "slot")),
                ),
            ],
            [append_code(e, e.v("out"), cve_code(e, e.v(cv_var)))],
            [push(e, e.v("out"), _br_inst(e, e.v("end")))],
        ),
    )


def _arms_body(e, pre, branches, skip_last, prelude, else_is_some, else_prelude):
    """The target's `if` and `match`: a conditional branch per arm into its own block, every arm joining at `end`;
    a value, when the arms yield one, goes through a slot loaded at `end`. `pre` runs once `out` exists;
    `prelude(br)` binds `c0` (the condition code value) and `b` (the body code value) of branch `br`; `else_prelude`
    binds `b` for the else arm, present when `else_is_some`; when `skip_last`, the last branch is not emitted (the
    else arm stands for it). Every arm's condition and body are checked before any failure leaves: the errors of all
    of them are the hook's."""
    arm_fail = tm.fail_collect(e, "__arc", e.mb.return_label("__arl"))
    return body(
        e,
        e.let("mod", _mod(e)),
        e.let("out", _insts_new(e)),
        e.let("i1", _int_ty(e, "i1")),
        e.let("end", _fresh_label(e, e.v("mod"))),
        target_mb.arms_state(e, e.p("slot", e.dstr(""))),
        *pre,
        count_let(e, "nc"),
        count_loop(e, "nc", branches),
        e.let("bi", e.rec(e.p("v", e.int_of(0)))),
        tm.gather_let(e, "__arc"),
        e.foreach(
            branches,
            "br",
            e.seq(
                e.incr(e.fld(e.v("bi"), "v")),
                e.if_only(
                    e.not_(
                        and_b(
                            e,
                            skip_last,
                            e.eq(e.fld(e.v("bi"), "v"), e.fld(e.v("nc"), "v")),
                        )
                    ),
                    e.mb.labeled(
                        "__arl",
                        e.seq(
                            *prelude("br"),
                            # a failed condition is reported with the arm's body (its branch is never emitted)
                            tm.part_opt(
                                e,
                                "__arc",
                                "c",
                                cve_t(e),
                                lambda c_fail: [
                                    e.let(
                                        "c",
                                        tm.unwrap_or(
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
                                            c_fail,
                                        ),
                                    )
                                ],
                            ),
                            e.if_only(
                                e.fld(e.v("c_o"), "is_some"),
                                append_code(e, e.v("out"), cve_code(e, e.fld(e.v("c_o"), "value"))),
                            ),
                            e.let("thn", _fresh_label(e, e.v("mod"))),
                            e.let("nxt", _fresh_label(e, e.v("mod"))),
                            e.if_only(
                                e.fld(e.v("c_o"), "is_some"),
                                push(
                                    e,
                                    e.v("out"),
                                    _inst(
                                        e,
                                        loc(e),
                                        "condbr",
                                        e.p("cond", _lval_of(e, e.fld(e.v("c_o"), "value"))),
                                        e.p("t", e.v("thn")),
                                        e.p("f", e.v("nxt")),
                                    ),
                                ),
                            ),
                            push(e, e.v("out"), _label_inst(e, e.v("thn"))),
                            _if_branch_stmts(e, "b", arm_fail),
                            push(e, e.v("out"), _label_inst(e, e.v("nxt"))),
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
                    *else_prelude(),
                    _if_branch_stmts(e, "b", tm.fail_collect(e, "__arc", e.mb.return_label("__are"))),
                ),
            ),
        ),
        tm.fail_gathered(e, "__arc", tm.fail_ret(e)),
        e.if_only(e.not_(else_is_some), target_mb.arms_no_else(e)),
        e.if_only(
            e.fld(e.v("st"), "ended"),
            ret_m(
                e,
                ok_cve(
                    e,
                    e.call(
                        e.eval_builtin("codevalue_control_ended"),
                        _code_of(e, e.v("out")),
                    ),
                ),
            ),
        ),
        push(e, e.v("out"), _label_inst(e, e.v("end"))),
        *target_mb.arms_finish(e, _code_of(e, e.v("out")), "if"),
        e.let("r", _fresh(e, e.v("mod"))),
        push(
            e,
            e.v("out"),
            _load_inst(
                e,
                loc(e),
                e.v("r"),
                e.fld(e.v("st"), "ty", "value"),
                e.fld(e.v("st"), "slot"),
            ),
        ),
        e.ret(
            ok_cve(
                e,
                cv_of(
                    e,
                    _code_of(e, e.v("out")),
                    _lval_new(e, e.fld(e.v("st"), "ty", "value"), e.v("r")),
                ),
            )
        ),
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
    return tm.composite_type(e, "lt_tuple", "ltname", elems, keys, held, named, impl)


def _field_find(e, fields, key):
    """Host expression: an option of `{at, m}`, the position and the field of `fields` (`lfield`s) keyed `key`."""
    return target_mb.member_find(e, fields, lt(e, "lfield"), lambda m: e.call_m(m, "key", e.tup()), key)


def _named_name(e):
    """Inside a `lt_tuple` method: the declared record's name (the type is named: see `impl`)."""
    return e.call_m(e.fld(in_(e, "named"), "value"), "name", e.tup())


def _unimplemented_panic(e):
    return e.mb.panic(
        e.cat(
            e.s("llvm: record "),
            _named_name(e),
            e.s(" is declared but its fields are not implemented (record_impl)"),
        )
    )


def _part_types(e):
    """Inside an `lt_tuple` method: the type of every part by key."""
    return hf_rec(
        e,
        "h_part_types",
        e.p("keys", in_(e, "keys")),
        e.p("elems", in_(e, "elems")),
        e.p("held", in_(e, "held")),
    )


def _int_of_spec(e, spec):
    return mk(
        e,
        "lt_int",
        e.p("bits", num(e, spec.bits)),
        e.p("signed", e.b(spec.signed)),
        e.p("min", e.n(spec.min)),
        e.p("max", e.n(spec.max)),
    )


# The host functions of the contiguous layout of union-llvm.atz and option-llvm.atz (`_union_impls`), exported under
# these names.
UNION_EXPORTS = ["union_storage", "union_store", "union_view"]

# The integer types a union's storage is an array of, by alignment (bytes): the signed one of that width.
UNION_STORAGE_INTS = [spec for spec in LLVM_INT_SPECS if spec.signed and spec.bits >= 8]


def _union_defs(e, x):
    """The union storage host functions (`_union_impls`)."""
    _fn_def(e, x, "h_union_storage", e.rec(e.p("xx", xx_t(e)), e.p("elems", e.list_type(ty(e)))), ty(e))
    _fn_def(
        e,
        x,
        "h_union_store",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("ty", ty(e)),
            e.p("cv", e.call(e.mb.types_option(), cve_t(e))),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_union_store")
    _fn_def(
        e,
        x,
        "h_union_view",
        e.rec(e.p("xx", xx_t(e)), e.p("loc", loc_t(e)), e.p("ty", ty(e)), e.p("cv", cve_t(e))),
        cve_t(e),
    )


def _union_impls(e, x):
    """A union laid out as C and Rust lay out a tagged union (union-llvm.atz; option-llvm.atz alike): the tag, then
    one storage holding the active variant's payload whole, as a value of its own type at the storage's start (so a
    payload, a record, a tuple or a union, is a place of its own layout within a union that is one, and borrows in
    place).
    `union_storage{xx, elems}` is the storage type for the payload types `elems`: an array of the integer as wide as
    their largest alignment, as long as the largest size takes (an aggregate of it is aligned for every payload);
    `union_store{xx, loc, ty, cv}` is the storage `ty` holding the payload `cv` (stored in a slot of the storage type,
    read back whole), the storage's zero for none (a variant without a payload); `union_view{xx, loc, ty, cv}` is the
    payload of type `ty` in the storage `cv`: a place at the storage's address when the storage is one, else the
    storage stored in a slot and the payload read out of it (a register)."""
    size_i = e.lower(e.fld(e.v("values"), "size_i"))
    align_i = e.lower(e.fld(e.v("values"), "align_i"))

    def measured(iface, name, ty_):
        return bim(e, iface, name, e.fld(lookup(e, xx(e), ty_, iface), "value"), xx(e))

    fn_impl(
        e,
        x,
        "h_union_storage",
        body(
            e,
            e.let("__ul", e.rec(e.p("size", e.int_of(0)), e.p("align", e.int_of(1)))),
            e.foreach(
                a(e, "elems"),
                "__ue",
                e.seq(
                    e.let("__us", measured(size_i, "size", e.v("__ue"))),
                    e.let("__ua", measured(align_i, "align", e.v("__ue"))),
                    e.if_only(
                        e.mb.operator_gt(e.v("__us"), e.fld(e.v("__ul"), "size")),
                        e.mb.set(e.fld(e.v("__ul"), "size"), e.v("__us")),
                    ),
                    e.if_only(
                        e.mb.operator_gt(e.v("__ua"), e.fld(e.v("__ul"), "align")),
                        e.mb.set(e.fld(e.v("__ul"), "align"), e.v("__ua")),
                    ),
                ),
            ),
            e.let("__uw", e.fld(e.v("__ul"), "align")),
            e.ret(
                e.mb.as_(
                    mk(
                        e,
                        "lt_arr",
                        e.p(
                            "elem",
                            e.mb.if_of(
                                [
                                    (
                                        e.eq(e.v("__uw"), e.int_of(spec.bits // 8)),
                                        e.mb.as_(_int_of_spec(e, spec), ty(e)),
                                    )
                                    for spec in UNION_STORAGE_INTS
                                ],
                                e.mb.panic(
                                    e.cat(e.s("llvm: no integer type has the alignment "), to_str(e, e.v("__uw")))
                                ),
                            ),
                        ),
                        e.p(
                            "count",
                            e.mb.operator_div(tm.round_up(e, e.fld(e.v("__ul"), "size"), e.v("__uw")), e.v("__uw")),
                        ),
                    ),
                    ty(e),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_union_store",
        body(
            e,
            e.if_only(
                e.not_(e.fld(a(e, "cv"), "is_some")),
                ret_m(e, cv_of(e, code_none(e, a(e, "loc")), _lval_new(e, a(e, "ty"), e.s("zeroinitializer")))),
            ),
            e.let("mod", _xmod_known(e)),
            e.let("pv", target_mb.ssa(e, xx(e), loc(e), e.v("mod"), e.fld(a(e, "cv"), "value"))),
            e.let("out", _insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, e.v("pv"))),
            e.let("us", e.call_m(e.v("mod"), "slot", a(e, "ty"))),
            push(e, e.v("out"), _store_inst(e, loc(e), _lval_of(e, e.v("pv")), e.v("us"))),
            e.let("r", _fresh(e, e.v("mod"))),
            push(e, e.v("out"), _load_inst(e, loc(e), e.v("r"), a(e, "ty"), e.v("us"))),
            e.ret(cv_of(e, _code_of(e, e.v("out")), _lval_new(e, a(e, "ty"), e.v("r")))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_union_view",
        body(
            e,
            e.let("lv", _lval_of(e, a(e, "cv"))),
            e.match_of(
                _lv_place(e, e.v("lv")),
                "__up",
                e.seq(),
                e.p("some", ret_m(e, cv_of(e, cve_code(e, a(e, "cv")), _lval_mem(e, a(e, "ty"), e.v("__up"))))),
            ),
            e.let("mod", _xmod_known(e)),
            e.let("out", _insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, a(e, "cv"))),
            e.let("us", e.call_m(e.v("mod"), "slot", cve_type(e, a(e, "cv")))),
            push(e, e.v("out"), _store_inst(e, loc(e), e.v("lv"), e.v("us"))),
            e.let("r", _fresh(e, e.v("mod"))),
            push(e, e.v("out"), _load_inst(e, loc(e), e.v("r"), a(e, "ty"), e.v("us"))),
            e.ret(cv_of(e, _code_of(e, e.v("out")), _lval_new(e, a(e, "ty"), e.v("r")))),
        ),
    )


def _xmod_known(e):
    """The current llvm module from `arg.xx` in a method with no error channel (the target is this one)."""
    return e.call_m(
        e.call(e.mb.must_reinterpret(), e.tup(e.fld(xx(e), "target"), lt(e, "ltarget"))),
        "mod",
        e.tup(),
    )


def _take_parts(e):
    """Inside an `lt_tuple` record method: the parts of `arg.value` by key."""
    return hf_rec(
        e,
        "h_take_parts",
        e.p("loc", loc(e)),
        e.p("mod", _xmod_known(e)),
        e.p("ty", outer(e)),
        e.p("keys", in_(e, "keys")),
        e.p("elems", in_(e, "elems")),
        e.p("held", in_(e, "held")),
        e.p("value", reinterpret(e, a(e, "value"), "lval")),
    )


def _same_shape(e, xx_, a_, b_):
    return hf_rec(e, "h_same_shape", e.p("xx", xx_), e.p("a", a_), e.p("b", b_))


def _component_of(e, loc_, mod_, ty_, lval, idx, elem_t):
    """Statements binding `cp` to the component `idx` (a host int) of the composite value `lval` of type `ty_`: a
    place (gep) for a value in memory, else an `extractvalue` register; the instruction is pushed on `out`.
    """
    i32 = _int_ty(e, "i32")
    return [
        e.let("cr", _fresh(e, mod_)),
        e.if_else(
            _lv_is_mem(e, lval),
            push(
                e,
                e.v("out"),
                _inst(
                    e,
                    loc_,
                    "gep",
                    e.p("res", _lval_new(e, mk(e, "lt_ptr", e.p("pointee", elem_t)), e.v("cr"))),
                    e.p("base", ty_),
                    e.p("ptr", _lv_mem(e, lval)),
                    e.p(
                        "idx",
                        e.list_new(
                            lt(e, "lval"),
                            _lval_new(e, i32, e.dstr("0")),
                            _lval_new(e, i32, to_str(e, idx)),
                        ),
                    ),
                ),
            ),
            push(
                e,
                e.v("out"),
                _inst(
                    e,
                    loc_,
                    "extv",
                    e.p("res", _lval_new(e, elem_t, e.v("cr"))),
                    e.p("agg", lval),
                    e.p("idx", idx),
                ),
            ),
        ),
        e.let(
            "cp",
            e.if_else(
                _lv_is_mem(e, lval),
                _lval_mem(e, elem_t, e.v("cr")),
                _lval_new(e, elem_t, e.v("cr")),
            ),
        ),
    ]


def _insert_chain(e, loc_, mod_, ty_, vals):
    """Statements binding `agg` to the aggregate of type `ty_` built from the values `vals` (a list of lvals) by an
    `insertvalue` chain pushed on `out`; an empty list leaves `agg` empty."""
    return [
        e.let("agg", e.list_new(lt(e, "lval"))),
        e.let("ai", e.rec(e.p("v", e.int_of(0)))),
        e.foreach(
            vals,
            "av",
            e.seq(
                e.let("r", _fresh(e, mod_)),
                e.let("prev", e.opt_none(lt(e, "lval"))),
                e.foreach(
                    e.v("agg"),
                    "pa",
                    e.mb.set(e.v("prev"), e.opt_some(lt(e, "lval"), e.v("pa"))),
                ),
                push(
                    e,
                    e.v("out"),
                    _inst(
                        e,
                        loc_,
                        "insv",
                        e.p("res", _lval_new(e, ty_, e.v("r"))),
                        e.p("ty", ty_),
                        e.p("agg", e.v("prev")),
                        e.p("val", e.v("av")),
                        e.p("idx", e.fld(e.v("ai"), "v")),
                    ),
                ),
                e.mb.set(e.v("agg"), e.list_new(lt(e, "lval"), _lval_new(e, ty_, e.v("r")))),
                e.incr(e.fld(e.v("ai"), "v")),
            ),
        ),
    ]


def _field_of_components(e):
    """Inside `h_field`, on a literal's components `s` (code values): runs their code in order and keeps the
    component at `rank`; the other components are dropped, last first (they were made for a value that is not used
    whole)."""
    return e.seq(
        count_let(e, "qi"),
        e.let("others", e.list_new(cve_t(e))),
        e.foreach(
            _comps_parts(e, e.v("s")),
            "q",
            e.seq(
                append_code(e, e.v("out"), cve_code(e, e.v("q"))),
                e.if_else(
                    e.eq(e.fld(e.v("qi"), "v"), e.fld(e.v("rank"), "v")),
                    push(e, e.v("acc"), e.v("q")),
                    push(e, e.v("others"), e.v("q")),
                ),
                e.incr(e.fld(e.v("qi"), "v")),
            ),
        ),
        *drop_reversed(e, a(e, "xx"), a(e, "loc"), e.v("others")),
    )


def _composite_defs(e, x):
    keys_t = e.list_type(e.mb.types_constkey())
    parts_t = e.map_type(e.mb.types_constkey(), er_cve_t(e))
    target_mb.composite_shape_defs(e, x, "llvm", _held_t(e))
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
            e.p("mod", _lmod_t(e)),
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
        "h_take_parts",
        e.rec(
            e.p("loc", loc_t(e)),
            e.p("mod", _lmod_t(e)),
            e.p("ty", ty(e)),
            e.p("keys", keys_t),
            e.p("elems", e.list_type(ty(e))),
            e.p("held", _held_t(e)),
            e.p("value", _lval_t(e)),
        ),
        parts_t,
    )
    _fn_def(
        e,
        x,
        "h_field",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _lmod_t(e)),
            e.p("ty", ty(e)),
            e.p("keys", keys_t),
            e.p("elems", e.list_type(ty(e))),
            e.p("held", _held_t(e)),
            e.p("value", cve_t(e)),
            e.p("key", e.mb.types_constkey()),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_field")
    _fn_def(
        e,
        x,
        "h_compose",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _lmod_t(e)),
            e.p("code", code_t(e)),
            e.p("parts", _parts_t(e)),
        ),
        e.call(e.mb.types_option(), cve_t(e)),
    )


def _composite_impls(e, x):
    """The composite helpers: part types and parts by key, shape equality, casts from any record, and the
    composition of a literal whose parts are llvm values (an `insertvalue` chain)."""
    part_types_of = composite_shape_impls(e, x, "ltuple", "llvm")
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
            e.if_only(e.not_(_is_llvm(e, a(e, "xx"), a(e, "cv"))), ret_m(e, a(e, "cv"))),
            e.let("plv", _lval_of(e, a(e, "cv"))),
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
                            _comps_parts(e, e.v("ps")),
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
                            e,
                            cv_of(
                                e,
                                code_none(e, a(e, "loc")),
                                _lval_comps_at(
                                    e, _lv_ty(e, e.v("plv")), e.v("pps"), e.call_m(e.v("ps"), "place", e.tup())
                                ),
                            ),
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
            e.let("held", acc(e, a(e, "xx"), a(e, "ty"), "ltuple", "held")),
            # A literal whose every part is already a runtime value of its component type (a borrowed union's
            # parts, read in place) is the composite of those parts as they are: a place stays a place (an
            # assignment through it reaches the part), and the whole materializes only where it is used whole. The
            # parts' code (every depth of it) is the result's code, run once where the cast is, and the parts come
            # out code-free: unlike a literal (h_compose, consumed where it is made), a cast's result persists (bound,
            # a call's argument read field by field), and code inside its parts would run again at every read.
            # Only parts whose type does not drop are kept in place: a dropping part read out of a binding is
            # owned by that binding until the general path consumes it (a use of the binding moves it), and a
            # place kept as it is would be destroyed both by the binding and through the cast's result.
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
                                        e.not_(
                                            e.fld(
                                                lookup(e, a(e, "xx"), e.fld(e.v("en"), "value"), drop_i(e)),
                                                "is_some",
                                            )
                                        ),
                                        and_b(
                                            e,
                                            _is_llvm(e, a(e, "xx"), e.v("__pv")),
                                            is_equal(
                                                e, a(e, "xx"), e.fld(e.v("en"), "value"), cve_type(e, e.v("__pv"))
                                            ),
                                        ),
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
                        _is_llvm(e, a(e, "xx"), a(e, "cv")),
                        e.seq(
                            e.let("__slv", _lval_of(e, a(e, "cv"))),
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
                                            "lval",
                                            e.p("ty", a(e, "ty")),
                                            e.p("source", e.call_m(e.v("__slv"), "source", e.tup())),
                                        ),
                                    ),
                                ),
                                e.p("comps", e.seq()),
                            ),
                        ),
                    ),
                    ret_m(e, cv_of(e, _code_of(e, e.v("out")), _lval_comps(e, a(e, "ty"), e.v("__pcs")))),
                ),
            ),
            e.let("lvals", e.list_new(lt(e, "lval"))),
            *cast_parts_deferred(
                e,
                lambda ty_, cv: _operand(e, a(e, "xx"), a(e, "loc"), a(e, "mod"), ty_, cv),
                lambda cv: push(e, e.v("lvals"), _lval_of(e, cv)),
            ),
            *_insert_chain(e, a(e, "loc"), a(e, "mod"), a(e, "ty"), e.v("lvals")),
            e.foreach(e.v("agg"), "fa", ret_m(e, cv_of(e, _code_of(e, e.v("out")), e.v("fa")))),
            fail_err(e, a(e, "loc"), "an empty composite has no llvm value"),
        ),
    )
    fn_impl(
        e,
        x,
        "h_take_parts",
        body(
            e,
            *_component_cvs(e, a(e, "loc"), a(e, "mod"), a(e, "ty"), a(e, "elems"), a(e, "value")),
            *indexed(e, e.v("qcs"), cve_t(e), "qm"),
            e.let("res", e.map_new(e.mb.types_constkey(), er_cve_t(e))),
            count_let(e, "rank"),
            e.foreach(
                a(e, "keys"),
                "k",
                e.if_else(
                    e.call_m(a(e, "held"), "has", e.v("k")),
                    e.call_m(
                        e.v("res"),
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
                            e.v("res"),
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
            e.ret(e.v("res")),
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
            e.let("lv", _lval_of(e, a(e, "value"))),
            e.let("acc", e.list_new(cve_t(e))),
            e.match_of(
                e.call_m(e.v("lv"), "source", e.tup()),
                "s",
                e.seq(
                    *indexed(e, a(e, "elems"), ty(e), "cem"),
                    *_component_of(
                        e,
                        a(e, "loc"),
                        a(e, "mod"),
                        a(e, "ty"),
                        e.v("lv"),
                        e.fld(e.v("rank"), "v"),
                        e.call_m(e.v("cem"), "get", to_str(e, e.fld(e.v("rank"), "v"))),
                    ),
                    push(e, e.v("acc"), cv_of(e, code_none(e, a(e, "loc")), e.v("cp"))),
                    # a register composite is a temporary: the components not read drop (last first)
                    e.if_only(
                        e.not_(_lv_is_mem(e, e.v("lv"))),
                        e.seq(
                            e.let("others", e.list_new(cve_t(e))),
                            count_let(e, "oi"),
                            e.foreach(
                                a(e, "elems"),
                                "oet",
                                e.seq(
                                    e.if_only(
                                        e.not_(e.eq(e.fld(e.v("oi"), "v"), e.fld(e.v("rank"), "v"))),
                                        e.seq(
                                            *_component_of(
                                                e,
                                                a(e, "loc"),
                                                a(e, "mod"),
                                                a(e, "ty"),
                                                e.v("lv"),
                                                e.fld(e.v("oi"), "v"),
                                                e.v("oet"),
                                            ),
                                            push(e, e.v("others"), cv_of(e, code_none(e, a(e, "loc")), e.v("cp"))),
                                        ),
                                    ),
                                    e.incr(e.fld(e.v("oi"), "v")),
                                ),
                            ),
                            *drop_reversed(e, a(e, "xx"), a(e, "loc"), e.v("others")),
                        ),
                    ),
                ),
                e.p("comps", _field_of_components(e)),
            ),
            e.foreach(
                e.v("acc"),
                "ac",
                ret_m(e, cv_of(e, _code_of(e, e.v("out")), cve_value(e, e.v("ac")))),
            ),
            e.mb.panic(e.s("llvm: composite value has fewer components than its type")),
        ),
    )
    # A literal composes when a part is an llvm value: those parts are the components (their code run in literal
    # order, here, so a part's exception landings made while it was evaluated still follow the parts before it; the
    # aggregate is built by an `insertvalue` chain over their values), the constant parts are held in the type
    # (their code run too); a part without a value, or with errors, keeps the literal a host record.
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
            # the llvm parts' code, in literal order: carried by the first component (every use of the components
            # runs their code in component order, so all of it runs first, once, as the literal was evaluated). A
            # consumer that reads a component more than once (an ops record's fields grafted into a body,
            # json.ops_module) runs the parts' code itself and reads them code-free.
            e.let("lit", _insts_new(e)),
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
                        _is_llvm(e, a(e, "xx"), e.v("c")),
                        e.seq(
                            e.call_m(
                                e.v("st"),
                                "put",
                                e.tup(
                                    e.v("kn"),
                                    cve_type(e, e.v("c")),
                                ),
                            ),
                            append_code(e, e.v("lit"), cve_code(e, e.v("c"))),
                            e.call_m(
                                e.v("sv"),
                                "put",
                                e.tup(e.v("kn"), cv_of(e, code_none(e, a(e, "loc")), cve_value(e, e.v("c")))),
                            ),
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
                        e.let("sc", e.call_m(e.v("sv"), "get", e.v("k"))),
                        push(
                            e,
                            e.v("comps"),
                            e.if_else(
                                e.eq(e.fld(e.v("comps"), "len"), e.int_of(0)),
                                cv_of(e, _code_of(e, e.v("lit")), cve_value(e, e.v("sc"))),
                                e.v("sc"),
                            ),
                        ),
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
                        _lval_comps(e, e.v("cty"), e.v("comps")),
                    ),
                )
            ),
        ),
    )


def _tuple_type(e, x):
    """`lt_tuple{elems, keys, held, rec}`: the target's composite, a first-class aggregate `{ T0, T1, … }`. `keys`
    names every part in order (constkeys; a tuple's are 0..n-1); a part is a component (its type in
    `elems`, in the same order) or a constant held in the type (`held`, by key). `.name`/`.0` are the parts: an
    `extractvalue` of a register value, a place (gep) of a value in memory; it binds to one slot, is passed and
    returned whole, and dropping it drops its components. A record of castable parts (a host one, the
    dynamic target's, or another composite) casts to it part by part through an `insertvalue` chain; its own
    record aspect hands the parts back, so const functions walk a runtime composite like a constant one.
    """
    no = no_cast_to(e)
    i32 = _int_ty(e, "i32")

    def component(self_cv, idx, elem_t):
        """The component `idx` (a host int) of the composite value `self_cv`: a place for a value in memory, else an
        `extractvalue` register."""
        return e.seq(
            e.let("sl", _lval_of(e, self_cv)),
            e.let("out", _insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, self_cv)),
            e.let("r", _fresh(e, _xmod(e))),
            e.if_only(
                _lv_is_mem(e, e.v("sl")),
                e.seq(
                    push(
                        e,
                        e.v("out"),
                        _inst(
                            e,
                            loc(e),
                            "gep",
                            e.p("res", _lval_new(e, mk(e, "lt_ptr", e.p("pointee", elem_t)), e.v("r"))),
                            e.p("base", outer(e)),
                            e.p("ptr", _lv_mem(e, e.v("sl"))),
                            e.p(
                                "idx",
                                e.list_new(
                                    lt(e, "lval"),
                                    _lval_new(e, i32, e.dstr("0")),
                                    _lval_new(e, i32, to_str(e, idx)),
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
                                _code_of(e, e.v("out")),
                                _lval_mem(e, elem_t, e.v("r")),
                            ),
                        ),
                    ),
                ),
            ),
            push(
                e,
                e.v("out"),
                _inst(
                    e,
                    loc(e),
                    "extv",
                    e.p("res", _lval_new(e, elem_t, e.v("r"))),
                    e.p("agg", e.v("sl")),
                    e.p("idx", idx),
                ),
            ),
            ret_m(
                e,
                ok_cve(e, cv_of(e, _code_of(e, e.v("out")), _lval_new(e, elem_t, e.v("r")))),
            ),
        )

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
        "lt_tuple",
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
                lv(e, "ltype_id"),
                lv(e, "ltuple_id"),
                asp_id(e, "reference"),
                lv(e, "zero_id"),
                lv(e, "size_id"),
                lv(e, "align_id"),
                lv(e, "view_id"),
                lv(e, "parts_id"),
                asp_id(e, "initial_bind"),
                asp_id(e, "bind"),
                asp_id(e, "set"),
                asp_id(e, "field"),
            ),
        ),
        body(
            e,
            e.if_only(
                and_b(
                    e,
                    has(e, xx(e), src_type(e), "ltuple"),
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
                has(e, xx(e), e.v("st"), "ltuple"),
                e.seq(
                    e.let(
                        "lit",
                        e.match_of(
                            e.call_m(_lval_of(e, a(e, "cv")), "source", e.tup()),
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
            e.v("lt_tuple"),
            t(e, "ltype"),
            e.p(
                "ir",
                e.seq(
                    e.let("irs", e.list_new(str_(e))),
                    e.foreach(
                        in_(e, "elems"),
                        "et",
                        push(
                            e,
                            e.v("irs"),
                            _ir_fn(e, _ir_arg_xx(e), _ir_arg_mod(e), e.v("et")),
                        ),
                    ),
                    e.ret(e.cat(e.s("{ "), e.join(e.v("irs"), ", "), e.s(" }"))),
                ),
            ),
            e.p("ssa", outer(e)),
        )
    )
    x.append(
        e.impl_interface(
            e.v("lt_tuple"),
            t(e, "ltuple"),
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
    method(
        e,
        x,
        "lt_tuple",
        "set_fields",
        e.rec(
            e.p("elems", e.list_type(ty(e))),
            e.p("keys", e.list_type(e.mb.types_constkey())),
            e.p("held", _held_t(e)),
        ),
        e.tup(),
        e.seq(
            e.if_only(
                in_(e, "impl"),
                e.mb.panic(
                    e.cat(
                        e.s("llvm: record "),
                        _named_name(e),
                        e.s(" is implemented twice"),
                    )
                ),
            ),
            e.mb.set(in_(e, "elems"), a(e, "elems")),
            e.mb.set(in_(e, "keys"), a(e, "keys")),
            e.mb.set(in_(e, "held"), a(e, "held")),
            e.mb.set(in_(e, "impl"), e.mb.as_(e.b(True), bool_t(e))),
            e.ret(e.tup()),
        ),
    )
    aggregate_layout_impls(e, x, "lt_tuple", in_(e, "elems"))
    _zero_impl(e, x, "lt_tuple")
    _reference_impl(e, x, "lt_tuple")
    # A parameter whose components drop binds part by part over its component slots (h_param_slot).
    x.append(
        e.impl_interface(
            e.v("lt_tuple"),
            e.mb.eval_aspect_initial_bind(),
            e.p(
                "initial_bind",
                body(
                    e,
                    e.let("ps", e.call(e.mb.must_reinterpret(), e.tup(a(e, "slot"), lt(e, "lparam")))),
                    e.let("pps", e.call_m(e.v("ps"), "parts", e.tup())),
                    e.if_only(
                        e.eq(e.fld(e.v("pps"), "len"), e.int_of(0)),
                        ret_m(
                            e,
                            e.eresult_ok(
                                e.mb.eval_binding(),
                                mk(
                                    e,
                                    "lbinding",
                                    e.p("ty", e.call_m(e.v("ps"), "ty", e.tup())),
                                    e.p("ptr", e.call_m(e.v("ps"), "ptr", e.tup())),
                                ),
                            ),
                        ),
                    ),
                    # a borrow of the composite (no view: a slot of the composite itself has one) binds its slots
                    # plainly, parts and all: the owner keeps its parts, reads through it borrow them
                    e.if_only(
                        e.not_(
                            has_b(e, xx(e), e.call_m(e.v("ps"), "ty", e.tup()), e.lower(e.fld(e.v("values"), "view_i")))
                        ),
                        ret_m(
                            e,
                            e.eresult_ok(
                                e.mb.eval_binding(),
                                hf_rec(
                                    e, "h_param_plain", e.p("xx", xx(e)), e.p("slot", e.v("ps")), e.p("ty", outer(e))
                                ),
                            ),
                        ),
                    ),
                    e.let("ibs", e.list_new(e.mb.eval_binding())),
                    count_let(e, "ibi"),
                    e.foreach(
                        e.v("pps"),
                        "ipp",
                        e.seq(
                            e.let("iet", e.call_m(in_(e, "elems"), "get", e.fld(e.v("ibi"), "v"))),
                            push(
                                e,
                                e.v("ibs"),
                                unwrap_m(
                                    e,
                                    bim(
                                        e,
                                        e.mb.eval_aspect_initial_bind(),
                                        "initial_bind",
                                        e.fld(lookup(e, xx(e), e.v("iet"), e.mb.eval_aspect_initial_bind()), "value"),
                                        e.rec(e.p("xx", xx(e)), e.p("loc", loc(e)), e.p("slot", e.v("ipp"))),
                                    ),
                                    e.mb.eval_binding(),
                                ),
                            ),
                            e.incr(e.fld(e.v("ibi"), "v")),
                        ),
                    ),
                    e.ret(
                        e.eresult_ok(
                            e.mb.eval_binding(),
                            mk(
                                e,
                                "lcbinding",
                                e.p("ty", outer(e)),
                                e.p("parts", e.v("ibs")),
                                e.p("place", e.call_m(e.v("ps"), "ptr", e.tup())),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # A composite whose components drop binds part by part in one slot (h_bind_parts, target_mb.composite_binding), so
    # an owned component tracks its own moves and the whole is a place; any other binds whole into one slot. A composite
    # value (one with a view, values.atz's `view_i`: the composite itself, or a slot of it) binds by parts; a borrow of
    # an owned composite (handed down as the borrow it is, no view) binds whole, the owner keeps its parts.
    br_t = e.mb.types_bind_result()
    x.append(
        e.impl_interface(
            e.v("lt_tuple"),
            e.fld(e.v("values"), "view_i"),
            e.p(
                "view",
                as_er(e, hf_rec(e, "h_view", e.p("xx", xx(e)), e.p("loc", loc(e)), e.p("cv", a(e, "cv"))), cve_t(e)),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("lt_tuple"),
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
                        ret_m(
                            e,
                            as_er(
                                e,
                                hf_rec(
                                    e,
                                    "h_bind_parts",
                                    e.p("xx", xx(e)),
                                    e.p("loc", loc(e)),
                                    e.p("mod", _xmod_in(e, br_t)),
                                    e.p("ty", outer(e)),
                                    e.p("cv", a(e, "cv")),
                                ),
                                br_t,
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
                                    e.p("mod", _xmod_in(e, br_t)),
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
                                            "lbinding",
                                            e.p("ty", _lv_ty(e, _lval_of(e, e.v("r")))),
                                            e.p("ptr", _lv_mem(e, _lval_of(e, e.v("r")))),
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
            e.v("lt_tuple"),
            e.mb.eval_aspect_set(),
            e.p(
                "set",
                body(
                    e,
                    e.match_of(
                        e.call_m(_lval_of(e, a(e, "target")), "source", e.tup()),
                        "ts",
                        e.seq(),
                        e.p(
                            "comps",
                            e.seq(
                                *_component_cvs(
                                    e, loc(e), _xmod(e), outer(e), in_(e, "elems"), _lval_of(e, a(e, "value"))
                                ),
                                e.let(
                                    "scodes",
                                    e.list_new(code_t(e), cve_code(e, a(e, "target")), cve_code(e, a(e, "value"))),
                                ),
                                count_let(e, "sti"),
                                e.foreach(
                                    _comps_parts(e, e.v("ts")),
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
            e.v("lt_tuple"),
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
                                e.p("mod", _xmod(e)),
                                e.p("ty", outer(e)),
                                e.p("keys", in_(e, "keys")),
                                e.p("elems", in_(e, "elems")),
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
    # extracted out of the value.
    x.append(
        e.impl_interface(
            e.v("lt_tuple"),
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
    # a tuple drop's element failures gather in `__tdc`
    drop_fail = tm.fail_collect(e, "__tdc", e.mb.return_label("__tdl"))
    x.append(
        e.impl_interface(
            e.v("lt_tuple"),
            e.v("drop_i"),
            e.p(
                "drop",
                body(
                    e,
                    # A composite of component code values (a literal, or a use of a composite binding) drops its
                    # components as they are: a part read through its binding drops as that part's use does.
                    *target_mb.comps_drop(e, _lval_of(e, a(e, "cv")), lambda comps: _comps_parts(e, comps)),
                    e.let("codes", e.list_new(code_t(e))),
                    e.let(
                        "mv",
                        hf_rec(
                            e,
                            "h_mat",
                            e.p("loc", loc(e)),
                            e.p("mod", _xmod_in(e, code_t(e))),
                            e.p("cv", a(e, "cv")),
                        ),
                    ),
                    e.let("mcode", cve_code(e, e.v("mv"))),
                    e.let("v", cv_of(e, code_none(e, loc(e)), cve_value(e, e.v("mv")))),
                    e.let("ki", e.rec(e.p("v", e.int_of(0)))),
                    # every element's drop is taken before any failure leaves
                    tm.gather_let(e, "__tdc"),
                    e.foreach(
                        in_(e, "elems"),
                        "et",
                        e.seq(
                            e.mb.labeled(
                                "__tdl",
                                e.seq(
                                    e.let(
                                        "c",
                                        tm.unwrap_or(
                                            e,
                                            e.mb.labeled(
                                                "m",
                                                e.seq(
                                                    component(
                                                        e.v("v"),
                                                        e.fld(e.v("ki"), "v"),
                                                        e.v("et"),
                                                    )
                                                ),
                                            ),
                                            drop_fail,
                                        ),
                                    ),
                                    push(
                                        e,
                                        e.v("codes"),
                                        tm.unwrap_or(
                                            e,
                                            e.call(
                                                e.mb.eval_drop_value(),
                                                e.rec(
                                                    e.p("xx", xx(e)),
                                                    e.p("loc", loc(e)),
                                                    e.p("cv", e.v("c")),
                                                ),
                                            ),
                                            drop_fail,
                                        ),
                                    ),
                                ),
                            ),
                            e.incr(e.fld(e.v("ki"), "v")),
                        ),
                    ),
                    e.if_only(
                        e.not_(e.eq(e.fld(e.v("__tdc"), "len"), e.int_of(0))),
                        ret_m(e, e.eresult_errs(code_t(e), e.v("__tdc"))),
                    ),
                    *reversed_codes(e, e.v("codes")),
                    e.let("dcodes", e.list_new(code_t(e), e.v("mcode"))),
                    e.foreach(e.v("rcodes"), "rc", push(e, e.v("dcodes"), e.v("rc"))),
                    e.ret(
                        e.eresult_ok(
                            code_t(e),
                            unwrap_m(
                                e,
                                bim(
                                    e,
                                    e.mb.eval_target(),
                                    "seq",
                                    e.fld(xx(e), "target"),
                                    e.rec(
                                        e.p("loc", loc(e)),
                                        e.p("entries", e.v("dcodes")),
                                    ),
                                ),
                                code_t(e),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    composite_parts_impl(e, x, "lt_tuple")


def _parts_i_impl(e, x, obj, part_types):
    """Statement: the type `obj` implements values.atz's `parts_i` with the host statements `part_types` (binding the
    map `__m`, the part types by key)."""
    x.append(
        e.impl_interface(
            e.v(obj),
            e.fld(e.v("values"), "parts_i"),
            e.p(
                "part_types",
                body(e, e.let("__m", e.map_new(e.mb.types_constkey(), ty(e))), *part_types, e.ret(e.v("__m"))),
            ),
        )
    )


def _arr_layout(e, x):
    """An array's size and alignment (values.atz's `size_i`, `align_i`): its elements back to back (an element's size
    is a multiple of its alignment), aligned as one."""
    size_i = e.lower(e.fld(e.v("values"), "size_i"))
    align_i = e.lower(e.fld(e.v("values"), "align_i"))

    def of_elem(iface, name):
        return bim(e, iface, name, e.fld(lookup(e, e.v("arg"), in_(e, "elem"), iface), "value"), e.v("arg"))

    x.append(
        e.impl_interface(
            e.v("lt_arr"),
            e.fld(e.v("values"), "size_i"),
            e.p("size", e.mb.operator_mul(of_elem(size_i, "size"), in_(e, "count"))),
        )
    )
    x.append(e.impl_interface(e.v("lt_arr"), e.fld(e.v("values"), "align_i"), e.p("align", of_elem(align_i, "align"))))


def _arr_parts(e, x):
    """An array's parts (values.atz's `parts_i`): its elements, by index, each of the element type."""
    _parts_i_impl(
        e,
        x,
        "lt_arr",
        [
            e.let("__i", e.rec(e.p("v", e.int_of(0)))),
            e.mb.labeled(
                "__ap",
                e.mb.loop(
                    e.seq(
                        e.if_only(
                            e.mb.operator_ge(e.fld(e.v("__i"), "v"), in_(e, "count")),
                            e.mb.return_label("__ap"),
                        ),
                        e.call_m(e.v("__m"), "put", e.tup(index_key(e, e.fld(e.v("__i"), "v")), in_(e, "elem"))),
                        e.incr(e.fld(e.v("__i"), "v")),
                    )
                ),
            ),
        ],
    )


def _zero_impl(e, x, obj):
    """The aggregate type `obj`'s zero (values.atz's `zero_i`): llvm's aggregate constant, all bits zero."""
    x.append(
        e.impl_interface(
            e.v(obj),
            e.fld(e.v("values"), "zero_i"),
            e.p(
                "zero",
                ok_cve(
                    e,
                    cv_of(
                        e,
                        code_none(e, a(e, "loc")),
                        _lval_new(e, outer(e), e.s("zeroinitializer")),
                    ),
                ),
            ),
        )
    )


def _ptr_to(e):
    """The type `ptr(outer)`: a reference to a place of the type object being defined."""
    return e.mb.as_(mk(e, "lt_ptr", e.p("pointee", outer(e))), ty(e))


def _place_ptr(e, pty):
    """eresult(cve): the pointer `pty` to the place of the code value `arg.cv` (its code kept, nothing added): a place
    (a binding, field or element) is in memory (a composite binding's parts within its one slot); a register or a
    literal (a temporary) is the error."""
    return e.match_of(
        _lv_place(e, _lval_of(e, a(e, "cv"))),
        "__ap",
        None,
        e.p(
            "none",
            err_cve(
                e,
                loc(e),
                e.cat(
                    e.s("llvm: a temporary "),
                    ty_desc(e, outer(e)),
                    e.s(" is not a place: it has no address"),
                ),
            ),
        ),
        e.p("some", ok_cve(e, cv_of(e, cve_code(e, a(e, "cv")), _lval_new(e, pty, e.v("__ap"))))),
    )


def _ref_place(e, ret_inner):
    """The place the pointer `arg.cv` (a reference of this type) denotes, as a code value of the type `outer` in
    memory at the pointer (the pointer put in a register first, its code carried); in a method returning an eresult of
    `ret_inner`."""
    return e.seq(
        e.let(
            "__rs",
            unwrap_m(
                e,
                as_er(e, target_mb.ssa(e, xx(e), loc(e), _xmod_in(e, ret_inner), a(e, "cv")), cve_t(e)),
                ret_inner,
            ),
        ),
        e.ret(cv_of(e, cve_code(e, e.v("__rs")), _lval_mem(e, outer(e), _lv_ref(e, _lval_of(e, e.v("__rs")))))),
    )


def _reference_impl(e, x, obj):
    """The compiler's reference aspect for the type `obj`, the pointer model: a reference of either kind to an `obj`
    place is the pointer `ptr(obj)` to it (`ref_type`); `is_place` whether the value has an address (`_lv_place`);
    `make` is the place's address (`_place_ptr`: a temporary is the error); `read` the place at the pointer, as an
    `obj` value in memory; `write` the store through it (the
    place's own set, `h_set`); `materialize` the pointer as it is: every place is in memory, so a reference of any
    kind is kept, passed, returned and stored as the pointer."""
    code_t = e.mb.types_code()
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_reference(),
            e.p("ref_type", _ptr_to(e)),
            e.p("is_place", e.fld(_lv_place(e, _lval_of(e, a(e, "cv"))), "is_some")),
            e.p("make", _place_ptr(e, _ptr_to(e))),
            e.p("read", body(e, e.ret(ok_cve(e, _ref_place(e, e.mb.types_cve()))))),
            e.p(
                "write",
                body(
                    e,
                    e.let("__wp", _ref_place(e, code_t)),
                    e.let(
                        "__wr",
                        unwrap_m(
                            e,
                            as_er(
                                e,
                                hf_rec(
                                    e,
                                    "h_set",
                                    e.p("xx", xx(e)),
                                    e.p("loc", loc(e)),
                                    e.p("mod", _xmod_in(e, code_t)),
                                    e.p("ty", outer(e)),
                                    e.p("self", e.v("__wp")),
                                    e.p("value", a(e, "value")),
                                ),
                                cve_t(e),
                            ),
                            code_t,
                        ),
                    ),
                    e.ret(e.eresult_ok(code_t, cve_code(e, e.v("__wr")))),
                ),
            ),
            e.p("materialize", ok_cve(e, a(e, "cv"))),
        )
    )


def _struct_shape_impls(e, x, obj, tail):
    """The impls a struct-shaped type object `obj` (`lt_struct`, `lt_frame`) has over its `name` and `fields`: the
    llvm type (`ltype`: the IR name `%<name>`, its definition registered with the module rendering it; its own ssa
    type), `lstruct` (name, fields and the tail expression `tail`), its binding (a slot holding it, `bind_impl`) and
    its references (pointers to its places, `_reference_impl`)."""
    x.append(
        e.impl_interface(
            e.v(obj),
            t(e, "ltype"),
            e.p(
                "ir",
                e.if_else(
                    e.fld(_ir_arg_mod(e), "is_some"),
                    e.call_m(e.fld(_ir_arg_mod(e), "value"), "use_struct", outer(e)),
                    e.cat(e.s("%"), in_(e, "name")),
                ),
            ),
            e.p("ssa", outer(e)),
        )
    )
    x.append(
        e.impl_interface(
            e.v(obj),
            t(e, "lstruct"),
            e.p("name", in_(e, "name")),
            e.p("fields", in_(e, "fields")),
            e.p("tail", tail),
        )
    )
    bind_impl(
        e,
        x,
        obj,
        lambda rt: _xmod_in(e, rt),
        lambda r: mk(
            e,
            "lbinding",
            e.p("ty", _lv_ty(e, _lval_of(e, r))),
            e.p("ptr", _lv_mem(e, _lval_of(e, r))),
        ),
    )
    _reference_impl(e, x, obj)


def _frame_type(e, x):
    """`lt_frame{name, fields}`: a coroutine's frame type (coro.py `split_tail`), the struct `%<name>` (sized,
    addressed and defined like any struct: `_struct_shape_impls`, no tail) under an identity of its own, marked
    `lframe`, with the aspects of a place alone: a binding (`h_store_new`'s `slot` arm adopts the slot `co.new(args)`
    made; any other value reaches `h_ssa`, which refuses a frame: `_frame_refuse`), a reference (its address,
    `llvm.addr_of`; a write through it converts the value to the frame type, which `h_operand` refuses) and `set`
    (the same conversion, refused). It converts from itself alone (the value kept as it is, for `h_operand` to refuse),
    to nothing, and has no field, zero, parts or parameter binding (a function with a frame parameter is refused at
    its definition): a frame is driven through pointers (`init`/`resume`/`destroy`/`result`), never read by value."""
    self_type(
        e,
        x,
        "lt_frame",
        e.cat(e.s("coroutine frame "), in_(e, "name")),
        e.aspect_dispatch(
            lv(e, "ltype_id"),
            lv(e, "lstruct_id"),
            lv(e, "lframe_id"),
            asp_id(e, "reference"),
            asp_id(e, "bind"),
            asp_id(e, "set"),
        ),
        can_cast_from_self(e),
        cast_from_self(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "lframe"),
                    e.eq(acc(e, xx(e), a(e, "other"), "lstruct", "name"), in_(e, "name")),
                )
            ),
        ),
    )
    x.append(e.impl_interface(e.v("lt_frame"), t(e, "lframe")))
    _struct_shape_impls(e, x, "lt_frame", e.opt_none(lt(e, "ltail")))
    set_impl(e, x, "lt_frame", _xmod(e))


def _struct_parts(e, x):
    """A named struct's parts (values.atz's `parts_i`): its fields and its tail's views by key."""

    def put_all(fields):
        return e.foreach(
            fields,
            "__sf",
            e.call_m(
                e.v("__m"),
                "put",
                e.tup(e.call_m(e.v("__sf"), "key", e.tup()), e.call_m(e.v("__sf"), "ty", e.tup())),
            ),
        )

    _parts_i_impl(
        e,
        x,
        "lt_struct",
        [
            put_all(in_(e, "fields")),
            e.if_only(
                e.fld(in_(e, "tail"), "is_some"), put_all(e.call_m(e.fld(in_(e, "tail"), "value"), "views", e.tup()))
            ),
        ],
    )


def _gval(e, cv):
    """The global `cv` (an empty of this global type) as its lval: the symbol from the type, with the code of `cv`."""
    return cv_of(
        e,
        cve_code(e, cv),
        e.if_else(
            in_(e, "mem"),
            _lval_mem(e, in_(e, "base"), in_(e, "ref")),
            _lval_new(e, in_(e, "base"), in_(e, "ref")),
        ),
    )


# The named unsafe conversions (const functions `{value, to}`), exported beside the type factories.
CONV_NAMES = ["ptr_cast", "fn_to_ptr", "ptr_to_fn", "addr_of", "ptr_to_int", "int_to_ptr", "num_cast"]
# Host functions for libraries building over coroutines (coro-dyn-llvm.atz), exported under the `h_` names: the parts
# of a function type (`h_fn_parts({xx, ty})`), the constructor of the callable type `await` (`lawait_t.new`: over the
# two function types `resume` and `result`) and the boxing constructor `h_coro_box({xx, init, dep})` (an `lbox_t` over
# a checked `init`'s function and the dependency taking the frame's pointer), each a type the library lowers into
# bodies as a function. An entry naming itself is a host function of this level; another names the callable type
# whose `new` it is.
CORO_HOST = [("h_fn_parts", "h_fn_parts"), ("h_await", "lawait_t"), ("h_coro_box", "h_coro_box")]


def _def_extern_type(e, x):
    self_type(
        e,
        x,
        "lt_extern",
        e.cat(
            e.s("extern("),
            in_(e, "name"),
            e.s(": "),
            bim0(e, ty(e), "desc", in_(e, "base")),
            e.s(")"),
        ),
        e.aspect_dispatch(lv(e, "lextern_m_id"), asp_id(e, "function"), asp_id(e, "bind")),
        can_cast_from_self(e),
        cast_from_self(e),
        body(e, e.ret(is_equal(e, xx(e), outer(e), a(e, "dest_type")))),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), a(e, "dest_type")),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.ret(err_cve(e, loc(e), "llvm extern cannot be cast")),
        ),
        body(
            e,
            e.if_only(e.not_(has(e, xx(e), a(e, "other"), "lextern_m")), ret_m(e, dfalse(e))),
            e.ret(
                and_b(
                    e,
                    e.eq(
                        in_(e, "name"),
                        acc(e, xx(e), a(e, "other"), "lextern_m", "name"),
                    ),
                    is_equal(
                        e,
                        xx(e),
                        in_(e, "base"),
                        acc(e, xx(e), a(e, "other"), "lextern_m", "base"),
                    ),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("lt_extern"),
            t(e, "lextern_m"),
            e.p("name", in_(e, "name")),
            e.p("base", in_(e, "base")),
        )
    )
    x.append(
        e.impl_interface(e.v("lt_extern"), e.mb.eval_aspect_bind(), e.p("bind", target_mb.bind_empty(e, "lebinding")))
    )
    # The call of an extern function: a call of its symbol, the host boundary for borrowed arguments.
    _fn_call_impl(
        e,
        x,
        "lt_extern",
        im0(e, "lfn", "params", asp(e, xx(e), in_(e, "base"), "lfn")),
        im0(e, "lfn", "ret", asp(e, xx(e), in_(e, "base"), "lfn")),
        im0(e, "lfn", "varargs", asp(e, xx(e), in_(e, "base"), "lfn")),
        im0(e, "lfn", "throws", asp(e, xx(e), in_(e, "base"), "lfn")),
        [
            push(
                e,
                e.v("out"),
                _dep_inst(
                    e,
                    "ld_extern",
                    e.p("name", in_(e, "name")),
                    e.p("ty", in_(e, "base")),
                    e.p("attrs", in_(e, "attrs")),
                    e.p("meta", in_(e, "meta")),
                ),
            ),
            e.foreach(
                in_(e, "libs"),
                "l",
                push(e, e.v("out"), _dep_inst(e, "ld_lib", e.p("name", e.v("l")))),
            ),
            append_code(e, e.v("out"), cve_code(e, a(e, "function"))),
            e.let("fnv", _lval_new(e, in_(e, "base"), e.cat(e.s("@"), in_(e, "name")))),
        ],
        True,
    )


def _float_lit_fn(e, x):
    """`h_float_lit{fmt, d}`: the IR literal of the host double `d` in the float format `fmt`. A format without a hex
    layout spells it as the double it is (`float`'s rounded to a float first: LLVM reads a float constant as the
    double of a float). A hex layout's spelling (`0x<prefix>`, the value's bits as hex digits: sign, biased exponent,
    the explicit integer bit when the layout has one, fraction) is exact: the layout is wider than a double in
    exponent and fraction, so the double is scaled into [1, 2) by powers of two (exact, also for subnormals, which
    such a format holds normalized) and its fraction read off a bit at a time. The host gives no NaN payload: a NaN is
    the positive quiet NaN (what fpext makes of the host's NaN)."""
    dbl = e.types_double()
    st = e.v("st")
    lay = e.v("lay")

    def d(v):
        return e.mb.as_(e.n(v), dbl)

    def bit(b):
        return push(e, e.v("bs"), e.int_of(b))

    def times(n, label, *stmts):
        """`stmts` run `n` times (the count cell `<label>_i`)."""
        i = e.fld(e.v(label + "_i"), "v")
        return e.seq(
            e.let(label + "_i", e.rec(e.p("v", e.int_of(0)))),
            e.mb.labeled(
                label,
                e.mb.loop(
                    e.seq(
                        e.if_only(e.mb.operator_ge(i, n), e.mb.return_label(label)),
                        *stmts,
                        e.incr(e.fld(e.v(label + "_i"), "v")),
                    )
                ),
            ),
        )

    def exponent_bits(value):
        """The layout's exponent field holding `value`, most significant bit first."""
        return e.seq(
            e.let("ev", e.rec(e.p("v", value), e.p("p", e.int_of(1)))),
            times(
                e.mb.operator_sub(e.fld(lay, "exponent"), e.int_of(1)),
                "ep",
                e.mb.set(e.fld(e.v("ev"), "p"), e.mb.operator_mul(e.fld(e.v("ev"), "p"), e.int_of(2))),
            ),
            times(
                e.fld(lay, "exponent"),
                "eb",
                e.if_else(
                    e.mb.operator_ge(e.fld(e.v("ev"), "v"), e.fld(e.v("ev"), "p")),
                    e.seq(
                        bit(1),
                        e.mb.set(
                            e.fld(e.v("ev"), "v"), e.mb.operator_sub(e.fld(e.v("ev"), "v"), e.fld(e.v("ev"), "p"))
                        ),
                    ),
                    bit(0),
                ),
                e.mb.set(e.fld(e.v("ev"), "p"), e.mb.operator_div(e.fld(e.v("ev"), "p"), e.int_of(2))),
            ),
        )

    def special(fraction_first):
        """All-ones exponent (infinity, NaN): the integer bit set, the fraction's first bit `fraction_first`."""
        return e.seq(
            times(e.fld(lay, "exponent"), "sx", bit(1)),
            e.if_only(e.fld(lay, "explicit"), bit(1)),
            bit(fraction_first),
            times(e.mb.operator_sub(e.fld(lay, "fraction"), e.int_of(1)), "sf", bit(0)),
        )

    def zero():
        return e.seq(
            times(e.fld(lay, "exponent"), "zx", bit(0)),
            e.if_only(e.fld(lay, "explicit"), bit(0)),
            times(e.fld(lay, "fraction"), "zf", bit(0)),
        )

    scale = []
    # Down into [1, 2) from above, then up from below: the greedy steps reach any finite double (2^-1074 .. 2^1024).
    for k in [512, 256, 128, 64, 32, 16, 8, 4, 2, 1]:
        scale.append(
            e.if_only(
                e.mb.operator_ge(e.fld(st, "a"), d(float(2**k))),
                e.seq(
                    e.mb.set(e.fld(st, "a"), e.mb.operator_div(e.fld(st, "a"), d(float(2**k)))),
                    e.mb.set(e.fld(st, "ex"), e.mb.operator_add(e.fld(st, "ex"), e.int_of(k))),
                ),
            )
        )
    for k in [512, 512, 256, 128, 64, 32, 16, 8, 4, 2, 1]:
        scale.append(
            e.if_only(
                e.mb.operator_lt(e.mb.operator_mul(e.fld(st, "a"), d(float(2**k))), d(2.0)),
                e.seq(
                    e.mb.set(e.fld(st, "a"), e.mb.operator_mul(e.fld(st, "a"), d(float(2**k)))),
                    e.mb.set(e.fld(st, "ex"), e.mb.operator_sub(e.fld(st, "ex"), e.int_of(k))),
                ),
            )
        )
    finite = e.seq(
        e.let(
            "st",
            e.rec(
                e.p("a", e.if_else(e.v("neg"), e.mb.operator_neg(a(e, "d")), a(e, "d"))),
                e.p("ex", e.int_of(0)),
                e.p("f", d(0.0)),
            ),
        ),
        *scale,
        e.mb.set(e.fld(st, "f"), e.mb.operator_sub(e.fld(st, "a"), d(1.0))),
        # the bias: 2^(exponent - 1) - 1
        e.let("bias", e.rec(e.p("v", e.int_of(1)))),
        times(
            e.mb.operator_sub(e.fld(lay, "exponent"), e.int_of(1)),
            "bp",
            e.mb.set(e.fld(e.v("bias"), "v"), e.mb.operator_mul(e.fld(e.v("bias"), "v"), e.int_of(2))),
        ),
        exponent_bits(e.mb.operator_add(e.fld(st, "ex"), e.mb.operator_sub(e.fld(e.v("bias"), "v"), e.int_of(1)))),
        e.if_only(e.fld(lay, "explicit"), bit(1)),
        times(
            e.fld(lay, "fraction"),
            "fb",
            e.mb.set(e.fld(st, "f"), e.mb.operator_mul(e.fld(st, "f"), d(2.0))),
            e.if_else(
                e.mb.operator_ge(e.fld(st, "f"), d(1.0)),
                e.seq(bit(1), e.mb.set(e.fld(st, "f"), e.mb.operator_sub(e.fld(st, "f"), d(1.0)))),
                bit(0),
            ),
        ),
    )
    hexed = e.seq(
        e.let("hex", e.map_new(str_(e), str_(e), *[e.p(str(i), e.s("%X" % i)) for i in range(16)])),
        e.let("ds", e.list_new(str_(e))),
        e.let("nib", e.rec(e.p("v", e.int_of(0)), e.p("n", e.int_of(0)))),
        e.foreach(
            e.v("bs"),
            "b0",
            e.seq(
                e.mb.set(
                    e.fld(e.v("nib"), "v"),
                    e.mb.operator_add(e.mb.operator_mul(e.fld(e.v("nib"), "v"), e.int_of(2)), e.v("b0")),
                ),
                e.incr(e.fld(e.v("nib"), "n")),
                e.if_only(
                    e.eq(e.fld(e.v("nib"), "n"), e.int_of(4)),
                    e.seq(
                        push(e, e.v("ds"), e.call_m(e.v("hex"), "get", to_str(e, e.fld(e.v("nib"), "v")))),
                        e.mb.set(e.fld(e.v("nib"), "v"), e.int_of(0)),
                        e.mb.set(e.fld(e.v("nib"), "n"), e.int_of(0)),
                    ),
                ),
            ),
        ),
        ret_m(e, e.cat(e.s("0x"), e.fld(lay, "prefix"), e.join(e.v("ds"), ""))),
    )
    _fn_def(e, x, "h_float_lit", e.rec(e.p("fmt", _fmt_t(e)), e.p("d", dbl)), str_(e))
    fn_impl(
        e,
        x,
        "h_float_lit",
        body(
            e,
            e.match_of(
                a(e, "fmt", "hex"),
                "lay",
                None,
                e.p(
                    "none",
                    ret_m(
                        e,
                        e.if_else(
                            e.eq(a(e, "fmt", "bits"), num(e, 64)),
                            to_str(e, a(e, "d")),
                            to_str(e, e.mb.as_(e.call_m(a(e, "d"), "to_float", e.types_float()), dbl)),
                        ),
                    ),
                ),
                e.p(
                    "some",
                    e.seq(
                        e.let("bs", e.list_new(int_t(e))),
                        # The sign: -0 is told from 0 by the infinity it divides one into; a NaN is positive.
                        e.let("nan", e.not_(e.eq(a(e, "d"), a(e, "d")))),
                        e.let(
                            "neg",
                            and_b(
                                e,
                                e.not_(e.v("nan")),
                                or_b(
                                    e,
                                    e.mb.operator_lt(a(e, "d"), d(0.0)),
                                    and_b(
                                        e,
                                        e.eq(a(e, "d"), d(0.0)),
                                        e.mb.operator_lt(e.mb.operator_div(d(1.0), a(e, "d")), d(0.0)),
                                    ),
                                ),
                            ),
                        ),
                        e.if_else(e.v("neg"), bit(1), bit(0)),
                        e.if_else(
                            e.v("nan"),
                            special(1),
                            e.if_else(
                                e.eq(a(e, "d"), d(0.0)),
                                zero(),
                                e.if_else(
                                    or_b(
                                        e,
                                        e.eq(a(e, "d"), e.mb.operator_div(d(1.0), d(0.0))),
                                        e.eq(a(e, "d"), e.mb.operator_div(d(-1.0), d(0.0))),
                                    ),
                                    special(0),
                                    finite,
                                ),
                            ),
                        ),
                        hexed,
                    ),
                ),
            ),
        ),
    )


def _llvm_str_fn(e, x):
    """`h_llvm_str`: the string `arg` as an LLVM string literal (quoted; `"`, `\\` and the bytes outside printable
    ASCII as `\\XX` escapes)."""
    entries = []
    for b in range(256):
        text = "\\%02X" % b if b < 32 or b >= 127 or b in (ord('"'), ord("\\")) else ""
        entries.append(e.p(str(b), e.s(text)))
    _fn_def(e, x, "h_llvm_str", str_(e), str_(e))
    fn_impl(
        e,
        x,
        "h_llvm_str",
        body(
            e,
            e.let("table", e.map_new(str_(e), str_(e), *entries)),
            e.let("out", e.list_new(e.mb.types_byte())),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), e.v("arg")),
                "b",
                e.seq(
                    e.let(
                        "esc",
                        e.call_m(
                            e.v("table"),
                            "get",
                            to_str(e, e.mb.operator_and(e.mb.as_(e.v("b"), int_t(e)), num(e, 255))),
                        ),
                    ),
                    e.if_else(
                        e.eq(e.v("esc"), e.s("")),
                        push(e, e.v("out"), e.v("b")),
                        e.foreach(e.call(e.mb.eval_str_utf8(), e.v("esc")), "eb", push(e, e.v("out"), e.v("eb"))),
                    ),
                ),
            ),
            e.ret(
                e.cat(
                    e.s('"'),
                    e.match_of(
                        e.call(e.eval_builtin("str_from_utf8"), e.v("out")),
                        "__s",
                        None,
                        e.p("some", e.v("__s")),
                        e.p("none", e.mb.panic(e.s("llvm: escaped string is not valid UTF-8"))),
                    ),
                    e.s('"'),
                )
            ),
        ),
    )


def _def_asm_type(e, x):
    """The type of an inline asm callable (`asm_fn`): its call is the `asm` instruction (`asm sideeffect "<text>",
    "<constraints>"`) taking `base`'s parameters. Each `asm_fn` mints its own type (identified by `id`). `indirect`
    are the parameter indices bound to indirect (`*m`) constraints; `base` and `indirect` are checked at the call,
    where the declaration has a context."""
    base = in_(e, "base")
    self_type(
        e,
        x,
        "lt_asm",
        e.cat(e.s("asm("), in_(e, "text"), e.s(": "), bim0(e, ty(e), "desc", base), e.s(")")),
        e.aspect_dispatch(lv(e, "lasm_m_id"), asp_id(e, "function"), asp_id(e, "bind")),
        can_cast_from_self(e),
        cast_from_self(e),
        body(e, e.ret(is_equal(e, xx(e), outer(e), a(e, "dest_type")))),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), a(e, "dest_type")),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.ret(err_cve(e, loc(e), "llvm asm cannot be cast")),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "lasm_m"),
                    e.eq(in_(e, "id"), acc(e, xx(e), a(e, "other"), "lasm_m", "id")),
                )
            ),
        ),
    )
    x.append(e.impl_interface(e.v("lt_asm"), t(e, "lasm_m"), e.p("id", in_(e, "id"))))
    x.append(
        e.impl_interface(e.v("lt_asm"), e.mb.eval_aspect_bind(), e.p("bind", target_mb.bind_empty(e, "lebinding")))
    )
    checks = [
        e.if_only(
            e.not_(has(e, xx(e), base, "lfn")),
            ret_m(
                e,
                err_cve(e, loc(e), e.cat(e.s("llvm asm ty must be a function type, not "), ty_desc(e, base))),
            ),
        ),
        e.if_only(
            acc(e, xx(e), base, "lfn", "varargs"),
            ret_m(e, err_cve(e, loc(e), "llvm asm ty must not be varargs")),
        ),
        e.if_only(
            e.fld(acc(e, xx(e), base, "lfn", "throws"), "is_some"),
            ret_m(e, err_cve(e, loc(e), "llvm asm ty must not throw")),
        ),
        e.let("asm_ptys", e.map_new(str_(e), ty(e))),
        count_let(e, "asm_pn"),
        e.foreach(
            acc(e, xx(e), base, "lfn", "params"),
            "asm_p",
            e.seq(
                e.call_m(e.v("asm_ptys"), "put", e.tup(to_str(e, e.fld(e.v("asm_pn"), "v")), e.v("asm_p"))),
                e.incr(e.fld(e.v("asm_pn"), "v")),
            ),
        ),
        e.foreach(
            in_(e, "indirect"),
            "asm_ii",
            e.seq(
                e.if_only(
                    or_b(
                        e,
                        e.mb.operator_lt(e.v("asm_ii"), num(e, 0)),
                        e.mb.operator_ge(e.v("asm_ii"), e.fld(e.v("asm_pn"), "v")),
                    ),
                    ret_m(
                        e,
                        err_cve(
                            e,
                            loc(e),
                            e.cat(
                                e.s("llvm asm indirect operand "),
                                to_str(e, e.v("asm_ii")),
                                e.s(" is not a parameter index"),
                            ),
                        ),
                    ),
                ),
                e.if_only(
                    e.not_(has(e, xx(e), e.call_m(e.v("asm_ptys"), "get", to_str(e, e.v("asm_ii"))), "lptr")),
                    ret_m(
                        e,
                        err_cve(
                            e,
                            loc(e),
                            e.cat(
                                e.s("llvm asm indirect operand "),
                                to_str(e, e.v("asm_ii")),
                                e.s(" must be a pointer parameter, not "),
                                ty_desc(e, e.call_m(e.v("asm_ptys"), "get", to_str(e, e.v("asm_ii")))),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    ]
    # Like an extern's, the call is a host boundary for borrowed arguments.
    ret_ty = im0(e, "lfn", "ret", asp(e, xx(e), base, "lfn"))
    _fn_call_impl(
        e,
        x,
        "lt_asm",
        im0(e, "lfn", "params", asp(e, xx(e), base, "lfn")),
        ret_ty,
        dfalse(e),
        e.opt_none(ty(e)),
        checks
        + [
            append_code(e, e.v("out"), cve_code(e, a(e, "function"))),
            e.let(
                "asm_callee",
                e.cat(
                    e.s("asm sideeffect "),
                    hf(e, "h_llvm_str", in_(e, "text")),
                    e.s(", "),
                    hf(e, "h_llvm_str", in_(e, "constraints")),
                ),
            ),
        ],
        True,
        call_inst=lambda res: _inst(
            e,
            loc(e),
            "asm",
            e.p("res", res),
            e.p("ret", ret_ty),
            e.p("callee", e.v("asm_callee")),
            e.p("args", e.v("args")),
            e.p("indirect", in_(e, "indirect")),
        ),
    )


# The atomic callables (`atomic_fn`): their kinds, the read-modify-write operations and the memory orderings.
ATOMIC_KINDS = ["load", "store", "rmw", "cmpxchg", "fence"]
ATOMIC_RMW_OPS = ["add", "sub", "xchg", "and", "or", "xor"]
ATOMIC_ORDERINGS = ["monotonic", "acquire", "release", "acq_rel", "seq_cst"]
# what each kind admits: a load never releases, a store never acquires, a fence orders both ways or one
ATOMIC_KIND_ORDERINGS = {
    "load": ["monotonic", "acquire", "seq_cst"],
    "store": ["monotonic", "release", "seq_cst"],
    "rmw": ATOMIC_ORDERINGS,
    "cmpxchg": ATOMIC_ORDERINGS,
    "fence": ["acquire", "release", "acq_rel", "seq_cst"],
}
# a failed exchange writes nothing, so its ordering never releases
ATOMIC_FAILURE_ORDERINGS = ["monotonic", "acquire", "seq_cst"]
# the integer widths the hardware accesses atomically
ATOMIC_BITS = [8, 16, 32, 64]


def _def_atomic_type(e, x):
    """The type of an atomic callable (`atomic_fn`): its call is one atomic instruction over `base`'s parameters, by
    `kind`: `load` `(ptr) -> T`, `store` `(ptr, T) -> void`, `rmw` `(ptr, T) -> T` (the old value; `op` one of
    `ATOMIC_RMW_OPS`), `cmpxchg` `(ptr, T, T) -> T` (the old value: the exchange happened when it equals the compared
    one; `failure` the ordering of a failed exchange) and `fence` `() -> void`. `T` is an integer of 8 bits or more
    (what the hardware accesses atomically), `ordering` one of `ATOMIC_ORDERINGS`. Each `atomic_fn` mints its own type
    (identified by `id`); the kind, the operation, the orderings and `base` are checked at the call, where the
    declaration has a context. Like an extern's, the call is a host boundary for borrowed arguments."""
    base = in_(e, "base")

    def is_one_of(value, names):
        return functools.reduce(lambda acc, n: or_b(e, acc, e.eq(value, e.s(n))), names, e.b(False))

    def is_one_of_n(value, numbers):
        return functools.reduce(lambda acc, n: or_b(e, acc, e.eq(value, num(e, n))), numbers, e.b(False))

    def fail(msg):
        return ret_m(e, err_cve(e, loc(e), msg))

    def kind_is(kind):
        return e.eq(in_(e, "kind"), e.s(kind))

    params = im0(e, "lfn", "params", asp(e, xx(e), base, "lfn"))
    ret_ty = im0(e, "lfn", "ret", asp(e, xx(e), base, "lfn"))

    def param(i):
        return e.call_m(e.v("at_params"), "get", e.int_of(i))

    def shape(kind, count, value_at, void_ret):
        """Statements checking the parameters of `kind`: `count` of them, the first a pointer, the value type `T`
        (parameter `value_at`, or the result when None) an integer of 8 bits or more, the result `T` or void."""
        out = [
            e.if_only(
                e.not_(e.eq(e.fld(e.v("at_params"), "len"), e.int_of(count))),
                fail("llvm atomic_fn " + kind + " takes " + str(count) + " parameter(s)"),
            )
        ]
        if count > 0:
            out.append(
                e.if_only(
                    e.not_(has(e, xx(e), param(0), "lptr")),
                    fail("llvm atomic_fn " + kind + ": parameter 0 is a pointer"),
                )
            )
        if value_at is None and void_ret:
            out.append(
                e.if_only(e.not_(has(e, xx(e), ret_ty, "lvoid")), fail("llvm atomic_fn " + kind + " yields void"))
            )
            return out
        value_t = ret_ty if value_at is None else param(value_at)
        out.append(e.mb.set(e.fld(e.v("at_value_t"), "v"), e.opt_some(ty(e), value_t)))
        out.append(
            e.if_only(
                e.not_(has(e, xx(e), value_t, "lint")),
                fail("llvm atomic_fn " + kind + ": the value type must be an integer"),
            )
        )
        out.append(
            e.if_only(
                e.not_(is_one_of_n(acc(e, xx(e), value_t, "lint", "bits"), ATOMIC_BITS)),
                fail("llvm atomic_fn " + kind + ": the value type must be an integer of 8, 16, 32 or 64 bits"),
            )
        )
        if value_at is not None:
            for i in range(value_at + 1, count):
                out.append(
                    e.if_only(
                        e.not_(is_equal(e, xx(e), value_t, param(i))),
                        fail("llvm atomic_fn " + kind + ": the value parameters are one type"),
                    )
                )
            if void_ret:
                out.append(
                    e.if_only(e.not_(has(e, xx(e), ret_ty, "lvoid")), fail("llvm atomic_fn " + kind + " yields void"))
                )
            else:
                out.append(
                    e.if_only(
                        e.not_(is_equal(e, xx(e), value_t, ret_ty)),
                        fail("llvm atomic_fn " + kind + " yields the value type"),
                    )
                )
        return out

    checks = [
        e.if_only(
            e.not_(has(e, xx(e), base, "lfn")),
            ret_m(
                e,
                err_cve(e, loc(e), e.cat(e.s("llvm atomic_fn ty must be a function type, not "), ty_desc(e, base))),
            ),
        ),
        e.if_only(acc(e, xx(e), base, "lfn", "varargs"), fail("llvm atomic_fn ty must not be varargs")),
        e.if_only(e.fld(acc(e, xx(e), base, "lfn", "throws"), "is_some"), fail("llvm atomic_fn ty must not throw")),
        e.if_only(
            e.not_(is_one_of(in_(e, "kind"), ATOMIC_KINDS)),
            fail("llvm atomic_fn kind must be one of " + ", ".join(ATOMIC_KINDS)),
        ),
        # the orderings each kind admits (a load never releases, a store never acquires, a fence orders both ways)
        e.mb.if_of(
            [
                (
                    kind_is(kind),
                    e.if_only(
                        e.not_(is_one_of(in_(e, "ordering"), orderings)),
                        fail("llvm atomic_fn " + kind + " ordering must be one of " + ", ".join(orderings)),
                    ),
                )
                for kind, orderings in ATOMIC_KIND_ORDERINGS.items()
            ],
            e.seq(),
        ),
        e.if_only(
            e.not_(e.if_else(kind_is("rmw"), is_one_of(in_(e, "op"), ATOMIC_RMW_OPS), e.eq(in_(e, "op"), e.s("")))),
            fail("llvm atomic_fn op is one of " + ", ".join(ATOMIC_RMW_OPS) + " for rmw and empty otherwise"),
        ),
        e.if_only(
            e.not_(
                e.if_else(
                    kind_is("cmpxchg"),
                    is_one_of(in_(e, "failure"), ATOMIC_FAILURE_ORDERINGS),
                    e.eq(in_(e, "failure"), e.s("")),
                )
            ),
            fail(
                "llvm atomic_fn failure is one of "
                + ", ".join(ATOMIC_FAILURE_ORDERINGS)
                + " for cmpxchg (no release: a failed exchange writes nothing) and empty otherwise"
            ),
        ),
        e.let("at_params", params),
        e.let("at_value_t", e.rec(e.p("v", e.opt_none(ty(e))))),
        e.mb.if_of(
            [
                (kind_is("load"), e.seq(*shape("load", 1, None, False))),
                (kind_is("store"), e.seq(*shape("store", 2, 1, True))),
                (kind_is("rmw"), e.seq(*shape("rmw", 2, 1, False))),
                (kind_is("cmpxchg"), e.seq(*shape("cmpxchg", 3, 1, False))),
            ],
            e.seq(*shape("fence", 0, None, True)),
        ),
        e.let(
            "at_align",
            e.match_of(
                e.fld(e.v("at_value_t"), "v"),
                "vt",
                None,
                e.p("some", e.mb.operator_div(acc(e, xx(e), e.v("vt"), "lint", "bits"), num(e, 8))),
                e.p("none", num(e, 0)),
            ),
        ),
        append_code(e, e.v("out"), cve_code(e, a(e, "function"))),
    ]

    def arg(i):
        return e.call_m(e.v("args"), "get", e.int_of(i))

    def call_inst(res):
        return e.mb.if_of(
            [
                (
                    kind_is("load"),
                    _inst(
                        e,
                        loc(e),
                        "atomic_load",
                        e.p("res", e.fld(res, "value")),
                        e.p("ptr", _lv_ref(e, arg(0))),
                        e.p("ordering", in_(e, "ordering")),
                        e.p("align", e.v("at_align")),
                    ),
                ),
                (
                    kind_is("store"),
                    _inst(
                        e,
                        loc(e),
                        "atomic_store",
                        e.p("val", arg(1)),
                        e.p("ptr", _lv_ref(e, arg(0))),
                        e.p("ordering", in_(e, "ordering")),
                        e.p("align", e.v("at_align")),
                    ),
                ),
                (
                    kind_is("rmw"),
                    _inst(
                        e,
                        loc(e),
                        "atomicrmw",
                        e.p("res", e.fld(res, "value")),
                        e.p("op", in_(e, "op")),
                        e.p("ptr", _lv_ref(e, arg(0))),
                        e.p("val", arg(1)),
                        e.p("ordering", in_(e, "ordering")),
                        e.p("align", e.v("at_align")),
                    ),
                ),
                (
                    kind_is("cmpxchg"),
                    _inst(
                        e,
                        loc(e),
                        "cmpxchg",
                        e.p("res", e.fld(res, "value")),
                        e.p("agg", _fresh(e, _xmod(e))),
                        e.p("ptr", _lv_ref(e, arg(0))),
                        e.p("cmp", arg(1)),
                        e.p("new", arg(2)),
                        e.p("success", in_(e, "ordering")),
                        e.p("failure", in_(e, "failure")),
                        e.p("align", e.v("at_align")),
                    ),
                ),
            ],
            _inst(e, loc(e), "fence", e.p("ordering", in_(e, "ordering"))),
        )

    self_type(
        e,
        x,
        "lt_atomic",
        e.cat(e.s("atomic "), in_(e, "kind"), e.s(" "), in_(e, "op"), e.s(" "), in_(e, "ordering")),
        e.aspect_dispatch(lv(e, "latomic_m_id"), asp_id(e, "function"), asp_id(e, "bind")),
        can_cast_from_self(e),
        cast_from_self(e),
        body(e, e.ret(is_equal(e, xx(e), outer(e), a(e, "dest_type")))),
        body(
            e,
            e.if_only(is_equal(e, xx(e), outer(e), a(e, "dest_type")), ret_m(e, ok_cve(e, a(e, "cv")))),
            e.ret(err_cve(e, loc(e), "llvm atomic callable cannot be cast")),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "latomic_m"),
                    e.eq(in_(e, "id"), acc(e, xx(e), a(e, "other"), "latomic_m", "id")),
                )
            ),
        ),
    )
    x.append(e.impl_interface(e.v("lt_atomic"), t(e, "latomic_m"), e.p("id", in_(e, "id"))))
    x.append(
        e.impl_interface(e.v("lt_atomic"), e.mb.eval_aspect_bind(), e.p("bind", target_mb.bind_empty(e, "lebinding")))
    )
    _fn_call_impl(e, x, "lt_atomic", params, ret_ty, dfalse(e), e.opt_none(ty(e)), checks, True, call_inst=call_inst)


def _lmod_meta_method(e):
    # `meta(m)`: the metadata item `m` added to the builder's list: a dependency once (by its key: an extern's name,
    # a library's), an `other` as given (the render forwards each gathered builder's list into the module's once, so
    # an item added once appears once; an extern's own metadata is the render's, derived from its dependency).
    return e.method_impl(
        e.v("lmod"),
        "meta",
        t(e, "lmeta"),
        e.option_type_none(),
        e.mb.opt_none_type(),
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
                                    "extern",
                                    e.cat(
                                        e.s("extern "),
                                        p_(e, "name"),
                                        e.s(" "),
                                        _ir_of(e, exc.abi_of(e, in_(e, "xx", "value"), p_(e, "ty"))),
                                        e.s("("),
                                        e.call_m(outer(e), "params_ir", p_(e, "ty")),
                                        e.s(")"),
                                        p_(e, "attrs"),
                                    ),
                                ),
                                e.p("lib", e.cat(e.s("lib "), p_(e, "name"))),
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
                            e.seq(push(e, in_(e, "dep_keys"), e.v("key")), push(e, in_(e, "meta"), e.v("arg"))),
                        ),
                    ),
                ),
                e.p("other", push(e, in_(e, "meta"), e.v("arg"))),
            )
        ),
    )


def _lmod_render(e, x):
    # `lneeds.gather`: the needs closure (target_mb.needs_gather); a dependency used but never implemented fails it.
    target_mb.needs_gather(e, x, "lneeds", "lfunc", "llvm")
    # `render`: the application assembled from this module's units and everything they need, rendered once: the
    # architecture's data layout, the structs (declared in dependency order as the types render), the
    # externs and libs, the globals and constants (each symbol once), every unit as a function under its own debug
    # subprogram, then the debug nodes. Its errors are the gather's.
    method(
        e,
        x,
        "lmod",
        "render",
        e.tup(),
        e.call(e.mb.types_eresult(), render_t(e, t(e, "lmeta"))),
        body(
            e,
            *target_mb.render_gather(e, "lneeds", "lfunc", render_t(e, lt(e, "lmeta"))),
            # the other builders' items, merged into this module's: structs through `use_struct` (declaring the
            # nested ones first), globals and constants by symbol, externs and libs by key
            e.let("gl", e.list_new(lt(e, "lglobal"))),
            e.let("cl", e.list_new(lt(e, "lglobal"))),
            e.let("gnames", e.list_new(str_(e))),
            e.foreach(
                e.v("bs"),
                "b0",
                e.seq(
                    e.foreach(
                        e.call_m(e.v("b0"), "structs", e.tup()), "st", e.call_m(outer(e), "use_struct", e.v("st"))
                    ),
                    *[
                        e.foreach(
                            e.call_m(e.v("b0"), part, e.tup()),
                            "g0",
                            e.seq(
                                e.let("gn", e.call_m(e.v("g0"), "name", e.tup())),
                                e.let("dup", e.rec(e.p("v", dfalse(e)))),
                                e.foreach(
                                    e.v("gnames"),
                                    "n0",
                                    e.if_only(e.eq(e.v("n0"), e.v("gn")), e.mb.set(e.fld(e.v("dup"), "v"), e.b(True))),
                                ),
                                e.if_only(
                                    e.not_(e.fld(e.v("dup"), "v")),
                                    e.seq(push(e, e.v("gnames"), e.v("gn")), push(e, e.v(dest), e.v("g0"))),
                                ),
                            ),
                        )
                        for part, dest in [("globals", "gl"), ("constants", "cl")]
                    ],
                    e.if_only(
                        e.not_(e.eq(e.call_m(e.v("b0"), "id", e.tup()), in_(e, "id"))),
                        e.foreach(e.call_m(e.v("b0"), "meta", e.tup()), "m0", e.call_m(outer(e), "meta", e.v("m0"))),
                    ),
                ),
            ),
            # the functions: each unit's lines under its own subprogram, every line with a location given the
            # `, !dbg !N` of that location's frame (the debug nodes are numbered here)
            e.let("fout", e.list_new(str_(e))),
            e.foreach(
                e.v("units"),
                "u",
                e.seq(
                    e.let(
                        "fsp",
                        e.call_m(
                            outer(e),
                            "dbg_sub",
                            e.rec(
                                e.p("name", e.call_m(e.v("u"), "name", e.tup())),
                                e.p("loc", e.call_m(e.v("u"), "loc", e.tup())),
                            ),
                        ),
                    ),
                    e.mb.set(in_(e, "sp"), e.v("fsp")),
                    e.let("lines", e.list_new(str_(e))),
                    e.let("locs", e.call_m(e.v("u"), "locs", e.tup())),
                    e.let("runs", e.call_m(e.v("u"), "runs", e.tup())),
                    # the runs walked (`_rendered_lets`): `k` lines left in the current run, `sfx` its suffix
                    e.let(
                        "rw",
                        e.rec(
                            e.p("ri", e.int_of(0)),
                            e.p("li", e.int_of(0)),
                            e.p("k", e.int_of(0)),
                            e.p("sfx", e.dstr("")),
                        ),
                    ),
                    e.foreach(
                        e.call_m(e.v("u"), "lines", e.tup()),
                        "l0",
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
                                                e.fld(e.v("rw"), "sfx"),
                                                e.call_m(
                                                    outer(e),
                                                    "dbg_of",
                                                    e.opt_some(
                                                        loc_t(e), e.call_m(e.v("locs"), "get", e.fld(e.v("rw"), "li"))
                                                    ),
                                                ),
                                            ),
                                            e.incr(e.fld(e.v("rw"), "li")),
                                        ),
                                        e.seq(
                                            e.mb.set(e.fld(e.v("rw"), "k"), e.mb.operator_sub(e.int_of(0), e.v("r"))),
                                            e.mb.set(e.fld(e.v("rw"), "sfx"), e.dstr("")),
                                        ),
                                    ),
                                ),
                            ),
                            push(e, e.v("lines"), e.cat(e.v("l0"), e.fld(e.v("rw"), "sfx"))),
                            e.mb.set(e.fld(e.v("rw"), "k"), e.mb.operator_sub(e.fld(e.v("rw"), "k"), e.int_of(1))),
                        ),
                    ),
                    push(
                        e,
                        e.v("fout"),
                        e.cat(
                            e.call_m(e.v("u"), "head", e.tup()),
                            e.s(" !dbg !"),
                            to_str(e, e.v("fsp")),
                            e.s(" {\n"),
                            e.join(e.v("lines"), "\n"),
                            e.s("\n}"),
                        ),
                    ),
                ),
            ),
            e.let("out", e.list_new(str_(e))),
            e.let("libs", e.list_new(str_(e))),
            # the render's metadata: the module's items (each dependency once, by key), and after an extern's
            # dependency the extern's own `other` metadata (an architecture extension's import), once with it
            e.let("mout", e.list_new(lt(e, "lmeta"))),
            push(e, e.v("out"), e.s("declare void @llvm.trap()")),
            e.foreach(
                in_(e, "meta"),
                "m0",
                e.seq(
                    push(e, e.v("mout"), e.v("m0")),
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
                                    "extern",
                                    e.seq(
                                        push(
                                            e,
                                            e.v("out"),
                                            e.cat(
                                                e.s("declare "),
                                                _ir_of(e, exc.abi_of(e, in_(e, "xx", "value"), p_(e, "ty"))),
                                                e.s(" @"),
                                                p_(e, "name"),
                                                e.s("("),
                                                e.call_m(outer(e), "params_ir", p_(e, "ty")),
                                                e.s(")"),
                                                p_(e, "attrs"),
                                            ),
                                        ),
                                        e.foreach(
                                            p_(e, "meta"),
                                            "o",
                                            push(
                                                e,
                                                e.v("mout"),
                                                mk(e, "lmeta", e.p("k", e.call(e.lower_v("lm_other"), e.v("o")))),
                                            ),
                                        ),
                                    ),
                                ),
                                e.p("lib", push(e, e.v("libs"), p_(e, "name"))),
                            ),
                        ),
                        e.p("other", e.seq()),
                    ),
                ),
            ),
            *[
                e.foreach(
                    e.v(src),
                    "g0",
                    push(
                        e,
                        e.v("out"),
                        e.cat(
                            e.call_m(e.v("g0"), "name", e.tup()),
                            e.s(text),
                            _ir_of(e, e.call_m(e.v("g0"), "ty", e.tup())),
                            e.s(" "),
                            e.call_m(e.v("g0"), "init", e.tup()),
                        ),
                    ),
                )
                for src, text in [("gl", " = internal global "), ("cl", " = private unnamed_addr constant ")]
            ],
            e.foreach(e.v("fout"), "f", push(e, e.v("out"), e.v("f"))),
            push(e, e.v("out"), e.s("!llvm.dbg.cu = !{!0}")),
            push(e, e.v("out"), e.s("!llvm.module.flags = !{!1, !2}")),
            e.let("di", e.rec(e.p("v", e.int_of(0)))),
            e.foreach(
                in_(e, "dbg"),
                "d",
                e.seq(
                    push(
                        e,
                        e.v("out"),
                        e.cat(e.s("!"), to_str(e, e.fld(e.v("di"), "v")), e.s(" = "), e.v("d")),
                    ),
                    e.incr(e.fld(e.v("di"), "v")),
                ),
            ),
            # no `target datalayout` nor `target triple`: both are the triple's, named by the platform layer's build
            e.let("all", e.list_new(str_(e))),
            e.foreach(in_(e, "struct_lines"), "l", push(e, e.v("all"), e.v("l"))),
            e.foreach(e.v("out"), "l", push(e, e.v("all"), e.v("l"))),
            e.ret(
                e.eresult_ok(
                    render_t(e, lt(e, "lmeta")),
                    e.rec(
                        e.p("ir", e.cat(e.join(e.v("all"), "\n"), e.s("\n"))),
                        e.p("libs", e.v("libs")),
                        e.p("meta", e.v("mout")),
                        e.p("frames", e.call_m(in_(e, "frames"), "render", e.tup())),
                    ),
                )
            ),
        ),
    )


def _mod_new_stmts(e, id_expr, sip):
    """Statements binding `m` to a fresh builder of identity `id_expr`: empty tables, its own context (a scope and
    an eval context of its own; module code and function bodies compile against it), the module's SipHash cell
    `sip`."""
    return [
        e.let(
            "m",
            mk(
                e,
                "lmod",
                e.p("id", id_expr),
                e.p("n", num(e, 0)),
                e.p("xx", e.opt_none(e.types_expr_context())),
                e.p("structs", e.list_new(ty(e))),
                e.p("struct_lines", e.list_new(str_(e))),
                e.p("meta", e.list_new(lt(e, "lmeta"))),
                e.p("dep_keys", e.list_new(str_(e))),
                e.p("globals", e.list_new(lt(e, "lglobal"))),
                e.p("constants", e.list_new(lt(e, "lglobal"))),
                e.p("slots", e.list_new(lt(e, "lalloca"))),
                e.p("funcs", e.list_new(lt(e, "lfunc"))),
                e.p("uses", e.list_new(lt(e, "ldepuse"))),
                e.p("sip_cell", sip),
                e.p("exc_slots", e.map_new(str_(e), str_(e))),
                e.p("exit_slots", e.map_new(str_(e), str_(e))),
                e.p("suspends", e.map_new(str_(e), code_t(e))),
                e.p("labels", e.list_new(lt(e, "llabel"))),
                e.p("frames", e.call(e.lower(e.fld(e.v("srcmap"), "new")), e.tup())),
                e.p("dbg", e.list_new(str_(e), *[e.s(node) for node in DBG_HEADER])),
                e.p("dbg_keys", e.map_new(str_(e), e.mb.types_int_box())),
                e.p("sp", e.int_of(0)),
                e.p("strict", e.b(False)),
            ),
        ),
        e.let("tgt", mk(e, "ltarget", e.p("mod", e.v("m")), e.p("fret", e.opt_none(e.mb.eval_type())))),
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


def _lmod_dbg(e, x):
    """The module's debug metadata: `dbg_sub` adds a function's subprogram node, `dbg_of` the `!dbg` suffix of an
    instruction at a location (one DILocation node per frame and subprogram)."""
    method(
        e,
        x,
        "lmod",
        "dbg_sub",
        e.rec(e.p("name", str_(e)), e.p("loc", loc_t(e))),
        int_t(e),
        e.seq(
            e.let("f", e.call_m(in_(e, "frames"), "index", a(e, "loc"))),
            e.let("id", e.fld(in_(e, "dbg"), "len")),
            push(
                e,
                in_(e, "dbg"),
                e.cat(
                    e.s('distinct !DISubprogram(name: "'),
                    a(e, "name"),
                    e.s('", scope: !3, file: !3, line: '),
                    to_str(e, e.mb.operator_add(e.v("f"), e.int_of(1))),
                    e.s(", type: !4, spFlags: DISPFlagDefinition, unit: !0)"),
                ),
            ),
            e.ret(e.v("id")),
        ),
    )
    method(
        e,
        x,
        "lmod",
        "dbg_of",
        _loc_opt_t(e),
        str_(e),
        e.seq(
            e.if_only(e.not_(e.fld(e.v("arg"), "is_some")), e.ret(e.dstr(""))),
            e.let("f", e.call_m(in_(e, "frames"), "index", e.fld(e.v("arg"), "value"))),
            e.let("key", e.cat(to_str(e, e.v("f")), e.s(":"), to_str(e, in_(e, "sp")))),
            e.if_only(
                e.not_(e.call_m(in_(e, "dbg_keys"), "has", e.v("key"))),
                e.seq(
                    e.call_m(
                        in_(e, "dbg_keys"),
                        "put",
                        e.tup(e.v("key"), e.fld(in_(e, "dbg"), "len")),
                    ),
                    push(
                        e,
                        in_(e, "dbg"),
                        e.cat(
                            e.s("!DILocation(line: "),
                            to_str(e, e.mb.operator_add(e.v("f"), e.int_of(1))),
                            e.s(", column: 0, scope: !"),
                            to_str(e, in_(e, "sp")),
                            e.s(")"),
                        ),
                    ),
                ),
            ),
            e.ret(
                e.cat(
                    e.s(", !dbg !"),
                    to_str(
                        e,
                        e.mb.as_(
                            e.call_m(in_(e, "dbg_keys"), "get", e.v("key")),
                            e.mb.types_int(),
                        ),
                    ),
                )
            ),
        ),
    )


def _fn_call_impl(e, x, obj, params, ret, varargs, throws, callee, boundary, call_inst=None):
    """The `function` aspect of a callable llvm type (`target_mb.fn_call_impl`): a `call` of `fnv` over `args`, or
    the instruction `call_inst(res)` makes (inline asm). A callee that throws (`throws` some) returns its ABI
    aggregate (`exc.h_abi_ret`): the call extracts the flag and the exception into an `excheck` (resolved by
    `guarded`, or the function compile) and its value at 1."""

    if call_inst is None:

        def call_inst(res):
            return _inst(
                e,
                loc(e),
                "call",
                e.p("res", res),
                e.p("fn", e.v("fnv")),
                e.p("args", e.v("args")),
            )

    def extv(res, agg, idx):
        return _inst(e, loc(e), "extv", e.p("res", res), e.p("agg", agg), e.p("idx", idx))

    def throwing_call(value_res):
        """Statements of a call of a throwing callee: the aggregate, its flag and exception checked; `value_res`
        (an option of a typed register) receives the value."""
        return e.seq(
            e.let("abi", exc.abi_ret(e, xx(e), ret, throws)),
            e.let("aggv", _lval_new(e, e.v("abi"), _fresh(e, _xmod(e)))),
            push(e, e.v("out"), call_inst(e.opt_some(lt(e, "lval"), e.v("aggv")))),
            e.let("flagv", _lval_new(e, _int_ty(e, "i1"), _fresh(e, _xmod(e)))),
            push(e, e.v("out"), extv(e.v("flagv"), e.v("aggv"), e.int_of(0))),
            e.let("excv", _lval_new(e, e.fld(throws, "value"), _fresh(e, _xmod(e)))),
            push(
                e,
                e.v("out"),
                extv(e.v("excv"), e.v("aggv"), e.if_else(has(e, xx(e), ret, "lvoid"), e.int_of(1), e.int_of(2))),
            ),
            push(
                e,
                e.v("out"),
                _inst(e, loc(e), "excheck", e.p("flag", e.v("flagv")), e.p("exc", e.v("excv"))),
            ),
            e.match_of(
                value_res,
                "vr",
                None,
                e.p("some", push(e, e.v("out"), extv(e.v("vr"), e.v("aggv"), e.int_of(1)))),
                e.p("none", e.seq()),
            ),
        )

    def call_valued():
        return [
            e.let("rv", _lval_new(e, ret, _fresh(e, _xmod(e)))),
            e.if_else(
                e.fld(throws, "is_some"),
                throwing_call(e.opt_some(lt(e, "lval"), e.v("rv"))),
                push(e, e.v("out"), call_inst(e.opt_some(lt(e, "lval"), e.v("rv")))),
            ),
        ], e.v("rv")

    def call_void():
        return [
            e.if_else(
                e.fld(throws, "is_some"),
                throwing_call(e.opt_none(lt(e, "lval"))),
                push(e, e.v("out"), call_inst(e.opt_none(lt(e, "lval")))),
            )
        ]

    target_mb.fn_call_impl(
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
        val_t=lt(e, "lval"),
        val_of=lambda cv: _lval_of(e, cv),
        operand=lambda xx_, loc_, mod_, ty_, cv: _operand(e, xx_, loc_, mod_, ty_, cv),
        varargs=varargs,
        is_void=lambda ty_: has(e, xx(e), ty_, "lvoid"),
        call_void=call_void,
        call_valued=call_valued,
        exception_type=throws,
    )


def _kptr(e, pointee):
    """In a body under the module-level `k`: the pointer type to `pointee`."""
    return e.call(e.fld(e.lower_v("k"), "h_ptr"), pointee)


def _kglobal(e, ref, base, mem):
    """In a body under the module-level `k`: the lowering wrapper (`eval.lower_empty`) over the global type naming
    the symbol `ref` of `base` (`mem`: storage, else a constant reference): what a declaration is in host code,
    and an empty of that type once lowered into an llvm body."""
    return e.call(
        e.mb.eval_lower_empty(),
        e.mb.as_(
            e.call(
                e.fld(e.lower_v("k"), "lt_global_new"),
                e.rec(e.p("ref", ref), e.p("base", base), e.p("mem", e.b(mem))),
            ),
            ty(e),
        ),
    )


def _declaration_fns(e, y):
    """The declarations as host functions (`extern_fn`, `func_fn`, `export_fn`, `ref_fn`): each yields the lowering
    wrapper over the llvm type that names the symbol, so a declaration is a host value, and an empty of its type
    inside an llvm body."""
    mod_t = e.fld(e.v("mod_o"), "type")
    target_mb.fn_def(
        e,
        y,
        "llvm",
        "extern_fn",
        e.rec(e.p("name", str_(e)), e.p("ty", ty(e)), e.p("libs", e.list_type(str_(e)))),
        e.mb.eval_value(),
    )
    target_mb.fn_impl(
        e,
        y,
        "extern_fn",
        body(
            e,
            e.ret(
                e.call(
                    e.mb.eval_lower_empty(),
                    e.call(
                        e.fld(e.lower_v("k"), "h_extern_t"),
                        e.rec(
                            e.p("name", a(e, "name")),
                            e.p("ty", a(e, "ty")),
                            e.p("libs", a(e, "libs")),
                            e.p("attrs", e.dstr("")),
                            e.p("meta", e.list_new(e.fld(e.lower_v("k"), "meta_other_t"))),
                        ),
                    ),
                )
            ),
        ),
    )
    # `export_attrs_fn` is `export_fn` with further IR function attributes `attrs` (an architecture extension's: a wasm
    # export name).
    for name, public, strict, attrs in [
        ("func_fn", False, False, False),
        ("export_fn", True, False, False),
        ("export_attrs_fn", True, False, True),
        ("func_strict_fn", False, True, False),
        ("export_strict_fn", True, True, False),
    ]:
        target_mb.fn_def(
            e,
            y,
            "llvm",
            name,
            e.rec(
                e.p("mod", mod_t),
                e.p("name", str_(e)),
                e.p("params", e.list_type(str_(e))),
                e.p("ty", ty(e)),
                e.p("body", e.mb.types_expr()),
                *([e.p("attrs", str_(e))] if attrs else []),
            ),
            e.mb.eval_value(),
        )
        target_mb.fn_module_throws(e, name)
        target_mb.fn_impl(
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
                            e.call_m(a(e, "mod"), "m", e.tup()),
                            "func",
                            e.rec(
                                e.p("name", a(e, "name")),
                                e.p("params", a(e, "params")),
                                e.p("ty", a(e, "ty")),
                                e.p("body", a(e, "body")),
                                e.p("public", e.b(public)),
                                e.p("strict", e.b(strict)),
                                e.p("attrs", e.cat(e.s(" "), a(e, "attrs")) if attrs else e.dstr("")),
                            ),
                        ),
                    ),
                ),
                e.ret(_kglobal(e, e.v("sym"), a(e, "ty"), False)),
            ),
        )
    target_mb.fn_def(
        e,
        y,
        "llvm",
        "ref_fn",
        e.rec(e.p("ref", str_(e)), e.p("ty", ty(e))),
        e.mb.eval_value(),
    )
    target_mb.fn_impl(e, y, "ref_fn", body(e, e.ret(_kglobal(e, a(e, "ref"), a(e, "ty"), False))))
    target_mb.fn_def(
        e,
        y,
        "llvm",
        "asm_fn",
        e.rec(
            e.p("text", str_(e)),
            e.p("constraints", str_(e)),
            e.p("ty", ty(e)),
            e.p("indirect", e.list_type(int_t(e))),
        ),
        e.mb.eval_value(),
    )
    target_mb.fn_impl(
        e,
        y,
        "asm_fn",
        body(
            e,
            e.ret(
                e.call(
                    e.mb.eval_lower_empty(),
                    e.mb.as_(
                        e.call(
                            e.fld(e.lower_v("k"), "lt_asm_new"),
                            e.rec(
                                e.p("id", target_mb.fresh_unique(e)),
                                e.p("text", a(e, "text")),
                                e.p("constraints", a(e, "constraints")),
                                e.p("base", a(e, "ty")),
                                e.p("indirect", a(e, "indirect")),
                            ),
                        ),
                        ty(e),
                    ),
                )
            ),
        ),
    )

    target_mb.fn_def(
        e,
        y,
        "llvm",
        "atomic_fn",
        e.rec(
            e.p("kind", str_(e)),
            e.p("op", str_(e)),
            e.p("ordering", str_(e)),
            e.p("failure", str_(e)),
            e.p("ty", ty(e)),
        ),
        e.mb.eval_value(),
    )
    target_mb.fn_impl(
        e,
        y,
        "atomic_fn",
        body(
            e,
            e.ret(
                e.call(
                    e.mb.eval_lower_empty(),
                    e.mb.as_(
                        e.call(
                            e.fld(e.lower_v("k"), "lt_atomic_new"),
                            e.rec(
                                e.p("id", target_mb.fresh_unique(e)),
                                e.p("kind", a(e, "kind")),
                                e.p("op", a(e, "op")),
                                e.p("ordering", a(e, "ordering")),
                                e.p("failure", a(e, "failure")),
                                e.p("base", a(e, "ty")),
                            ),
                        ),
                        ty(e),
                    ),
                )
            ),
        ),
    )


# how llvm compiles a function dependency (`tm.dep_compile`): a unit is an `lfunc`, the function is not public and
# strict as the dependency says
_DEP = tm.DepCompile(
    "lfunc",
    ".",
    lambda e, f: _mod_new_stmts(e, f("id"), f("sip")),
    lambda e, field: (e.p("public", e.b(False)), e.p("strict", field("strict")), e.p("attrs", e.dstr(""))),
)


def _plain_tail(e):
    """`func_at`'s end: the function's slots as allocas, its exits lowered to the ABI (`exc.h_fn_exits`), the
    function defined; the symbol is the result. A suspension in the body is an error: only a coroutine (`coro_at`)
    suspends."""
    return [
        e.foreach(
            e.v("out"),
            "i0",
            e.match_of(
                e.call_m(e.v("i0"), "k", e.tup()),
                "q",
                e.seq(),
                e.p(
                    "suspend",
                    ret_m(
                        e,
                        e.eresult_err(
                            str_(e), e.v("loc"), e.s("suspend outside a coroutine: only a `coro_fn` body suspends")
                        ),
                    ),
                ),
            ),
        ),
        e.let(
            "fout",
            hf_rec(
                e,
                "h_fn_exits",
                e.p("mod", outer(e)),
                e.p("loc", e.v("loc")),
                e.p("insts", e.v("out")),
                e.p("abi", e.v("abi")),
                e.p("throws", e.v("throws")),
                e.p("is_void", e.v("is_void")),
            ),
        ),
        e.let("allocas", e.list_new(lt(e, "lalloca"))),
        e.let("si", e.rec(e.p("i", e.int_of(0)))),
        e.foreach(
            in_(e, "slots"),
            "s0",
            e.seq(
                e.if_only(
                    e.mb.operator_ge(e.fld(e.v("si"), "i"), e.fld(e.v("sstart"), "v")),
                    push(e, e.v("allocas"), e.v("s0")),
                ),
                e.incr(e.fld(e.v("si"), "i")),
            ),
        ),
        e.call_m(
            outer(e),
            "define_fn",
            e.rec(
                e.p("name", e.v("fname")),
                e.p("ret", e.v("abi")),
                e.p("sig", e.v("sig")),
                e.p("insts", e.v("fout")),
                e.p("allocas", e.v("allocas")),
                e.p("loc", e.v("loc")),
                e.p("public", a(e, "public")),
                e.p("attrs", a(e, "attrs")),
            ),
        ),
        e.ret(e.eresult_ok(str_(e), e.cat(e.s("@"), e.v("fname")))),
    ]


def _define_fn_method(e, x):
    """`lmod.define_fn{name, ret, sig, insts, allocas, loc, public, host}`: the function `name` rendered (its define
    head, exported to the host under its name when `host`, the allocas, then `render_insts` over the instructions;
    strict as this builder is) and recorded as a unit of this builder, for the assembler."""
    method(
        e,
        x,
        "lmod",
        "define_fn",
        e.rec(
            e.p("name", str_(e)),
            e.p("ret", ty(e)),
            e.p("sig", e.list_type(str_(e))),
            e.p("insts", e.list_type(t(e, "linst"))),
            e.p("allocas", e.list_type(t(e, "lalloca"))),
            e.p("loc", loc_t(e)),
            e.p("public", bool_t(e)),
            e.p("attrs", str_(e)),
        ),
        e.tup(),
        e.seq(
            *_rendered_lets(e),
            e.foreach(
                a(e, "allocas"),
                "s0",
                _emit_bare(
                    e,
                    e.cat(
                        e.s("  "),
                        e.call_m(e.v("s0"), "name", e.tup()),
                        e.s(" = alloca "),
                        _ir_of(e, e.call_m(e.v("s0"), "ty", e.tup())),
                    ),
                ),
            ),
            _run_flush(e),
            e.let("r", e.call_m(outer(e), "render_insts", a(e, "insts"))),
            e.foreach(e.fld(e.v("r"), "lines"), "l0", push(e, e.v("out"), e.v("l0"))),
            e.foreach(e.fld(e.v("r"), "locs"), "l1", push(e, e.v("locs"), e.v("l1"))),
            e.foreach(e.fld(e.v("r"), "runs"), "l2", push(e, e.v("runs"), e.v("l2"))),
            push(
                e,
                in_(e, "funcs"),
                mk(
                    e,
                    "lfunc",
                    e.p("sym", a(e, "name")),
                    e.p("name", a(e, "name")),
                    e.p("public", a(e, "public")),
                    e.p(
                        "head",
                        e.cat(
                            # Only public functions are linkable symbols; nothing here unwinds.
                            e.if_else(a(e, "public"), e.dstr("define "), e.dstr("define internal ")),
                            _ir_of(e, a(e, "ret")),
                            e.s(" @"),
                            a(e, "name"),
                            e.s("("),
                            e.join(a(e, "sig"), ", "),
                            e.s(") nounwind"),
                            _strictfp(e),
                            a(e, "attrs"),
                        ),
                    ),
                    e.p("lines", e.v("out")),
                    e.p("locs", e.v("locs")),
                    e.p("runs", e.v("runs")),
                    e.p("loc", a(e, "loc")),
                    e.p("needs", target_mb.obj_value(e, "lneeds", e.call_m(outer(e), "needs", e.tup()))),
                ),
            ),
            e.ret(e.tup()),
        ),
    )


def _fn_method(e, x, is_coro):
    """The function compile as an `lmod` method: `func_at` (a plain function: its symbol) or, with `is_coro`,
    `coro_at` (a coroutine: the body compiled the same way, its parameter stores kept apart, then split into the
    frame type and the `init`/`resume`/`result` functions, see `coro.split_tail`)."""
    rt = coro.result_t(e) if is_coro else str_(e)

    def _unwrap_r(e, res):
        return unwrap_m(e, res, rt)

    def gathered_r(c):
        """The statement returning the errors gathered in the expr_err list `c`, if any."""
        return e.if_only(e.not_(e.eq(e.fld(e.v(c), "len"), e.int_of(0))), ret_m(e, e.eresult_errs(rt, e.v(c))))

    method(
        e,
        x,
        "lmod",
        "coro_at" if is_coro else "func_at",
        e.rec(
            e.p("sym", str_(e)),
            e.p("name", str_(e)),
            e.p("params", e.list_type(str_(e))),
            e.p("ty", ty(e)),
            e.p("body", e.mb.types_expr()),
            *([] if is_coro else [e.p("public", bool_t(e)), e.p("strict", bool_t(e)), e.p("attrs", str_(e))]),
        ),
        e.call(e.mb.types_eresult(), rt),
        body(
            e,
            # A public function keeps its name, the symbol other objects link against; any other function's name
            # is a hint, minted into a module-unique symbol.
            e.let("fname", a(e, "sym")),
            # A strict function (`strictfp`: the floating point environment is the program's, e.g. an x87 control
            # word loaded by inline asm) has every float operation and conversion constrained (round.dynamic,
            # fpexcept.strict) and every call strictfp; a coroutine is never strict (the builder compiles this one
            # function).
            e.mb.set(in_(e, "strict"), e.b(False) if is_coro else a(e, "strict")),
            e.let("loc", e.call(e.eval_builtin("expr_loc"), a(e, "body"))),
            e.let("ptypes", acc(e, in_(e, "xx", "value"), a(e, "ty"), "lfn", "params")),
            e.let("fret", acc(e, in_(e, "xx", "value"), a(e, "ty"), "lfn", "ret")),
            # The exception the function throws (the body's exception type) and its ABI result.
            e.let("throws", acc(e, in_(e, "xx", "value"), a(e, "ty"), "lfn", "throws")),
            e.let("abi", exc.abi_ret(e, in_(e, "xx", "value"), e.v("fret"), e.v("throws"))),
            count_let(e, "sstart"),
            count_loop(e, "sstart", in_(e, "slots")),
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
            # The parameter stores: a plain function's body starts with them; a coroutine's `init` holds them.
            *([e.let("pre", _insts_new(e))] if is_coro else []),
            # The function's own context first: its parameters bind in its body scope, not the module's.
            e.let("vx", e.call(e.eval_builtin("eval_context"), e.tup())),
            e.let(
                "tgt",
                mk(e, "ltarget", e.p("mod", outer(e)), e.p("fret", e.opt_some(e.mb.eval_type(), e.v("fret")))),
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
                        e.p("exception_type", e.v("throws")),
                    ),
                ),
            ),
            e.let("entries", e.map_new(e.mb.types_constkey(), e.mb.eval_binding())),
            e.let("pi", e.rec(e.p("i", e.int_of(0)))),
            e.let("sig", e.list_new(str_(e))),
            # every parameter is bound before any failure leaves
            tm.gather_let(e, "__fpc"),
            e.foreach(
                e.v("ptypes"),
                "pty",
                e.seq(
                    e.let("an", e.cat(e.s("%a"), to_str(e, e.fld(e.v("pi"), "i")))),
                    e.let("s", e.call_m(outer(e), "slot", e.v("pty"))),
                    push(e, e.v("sig"), e.cat(_ir_of(e, e.v("pty")), e.s(" "), e.v("an"))),
                    push(
                        e,
                        e.v("pre" if is_coro else "out"),
                        _store_inst(e, e.v("loc"), _lval_new(e, e.v("pty"), e.v("an")), e.v("s")),
                    ),
                    e.mb.labeled(
                        "__fpl",
                        e.call_m(
                            e.v("entries"),
                            "put",
                            e.tup(
                                e.call_m(e.v("pnames"), "get", to_str(e, e.fld(e.v("pi"), "i"))),
                                tm.unwrap_or(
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
                                                hf_rec(
                                                    e,
                                                    "h_param_slot",
                                                    e.p("xx", in_(e, "xx", "value")),
                                                    e.p("loc", e.v("loc")),
                                                    e.p("mod", outer(e)),
                                                    e.p("ty", e.v("pty")),
                                                    e.p("ptr", e.v("s")),
                                                    e.p("out", e.v("pre" if is_coro else "out")),
                                                ),
                                            ),
                                        ),
                                    ),
                                    tm.fail_collect(e, "__fpc", e.mb.return_label("__fpl")),
                                ),
                            ),
                        ),
                    ),
                    e.incr(e.fld(e.v("pi"), "i")),
                ),
            ),
            gathered_r("__fpc"),
            e.let(
                "sc",
                e.call(
                    e.eval_builtin("scope_nested"),
                    e.rec(e.p("xx", e.v("pctx")), e.p("entries", e.v("entries"))),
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
                        e.p("exception_type", e.v("throws")),
                    ),
                ),
            ),
            # A coroutine destroyed before its first step drops its parameters: their drop glue, taken now, before
            # the body moves any. The body's suspensions put their glue on the module's `suspends`: the coroutine's
            # own map while its body compiles, the outer one restored after.
            *(
                [
                    *coro.pre_body(e, lambda r: _unwrap_r(e, r)),
                    e.let("outer_suspends", in_(e, "suspends")),
                    e.mb.set(in_(e, "suspends"), e.map_new(str_(e), code_t(e))),
                ]
                if is_coro
                else []
            ),
            e.let(
                "r",
                _unwrap_r(
                    e,
                    e.call(
                        e.mb.eval_const_eval_function(),
                        e.rec(e.p("xx", e.v("ctx")), e.p("staged", a(e, "body"))),
                    ),
                ),
            ),
            e.let("ended", cve_ended(e, e.v("r"))),
            target_mb.fn_result_check(
                e,
                e.v("ctx"),
                e.v("loc"),
                e.v("r"),
                lambda errs: ret_m(e, e.eresult_errs(rt, errs)),
            ),
            e.let("is_void", has(e, e.v("ctx"), e.v("fret"), "lvoid")),
            # The body's result (its last value, or what its returns yielded) is cast to the declared result type.
            e.if_only(
                and_b(e, e.v("is_void"), _is_llvm(e, e.v("ctx"), e.v("r"))),
                ret_m(
                    e,
                    e.eresult_err(rt, e.v("loc"), e.s("void function body yields a value")),
                ),
            ),
            # A body that never falls through (an endless loop) has no value to return.
            e.let(
                "need_cast",
                and_b(e, e.not_(e.v("is_void")), or_b(e, e.not_(e.v("ended")), cve_has(e, e.v("r")))),
            ),
            # A sequence falls through without a value: a function with a result returns it (`return`).
            e.if_only(
                and_b(e, e.not_(e.v("is_void")), and_b(e, e.not_(e.v("ended")), e.not_(cve_has(e, e.v("r"))))),
                ret_m(
                    e,
                    e.eresult_err(
                        rt,
                        e.v("loc"),
                        e.cat(
                            e.s("function body yields no value but the function returns "),
                            bim0(e, e.mb.eval_type(), "desc", e.v("fret")),
                        ),
                    ),
                ),
            ),
            # The result's cast and the scope's drop are both taken before any failure leaves.
            tm.gather_let(e, "__frc"),
            tm.part_opt(
                e,
                "__frc",
                "v",
                cve_t(e),
                lambda v_fail: [
                    e.let(
                        "v",
                        tm.unwrap_or(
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
                            v_fail,
                        ),
                    )
                ],
            ),
            # The callee owns its parameters: when the body falls through, drop what the scope holds (the bindings as
            # they stand after the body: a parameter's setter may have replaced its binding, so an owned parameter
            # moved out is dropped as moved), last first; an exit inside the body dropped them through its cleanup
            # chain. None when the body ended.
            e.let(
                "dc_o",
                e.mb.labeled(
                    "__frd",
                    e.seq(
                        e.if_only(e.v("ended"), e.mb.return_to("__frd", e.opt_none(code_t(e)))),
                        e.let(
                            "dc",
                            tm.unwrap_or(
                                e,
                                e.call(
                                    e.eval_builtin("drop_scope"),
                                    e.rec(e.p("xx", e.v("ctx")), e.p("loc", e.v("loc")), e.p("fork", e.b(False))),
                                ),
                                tm.fail_collect(e, "__frc", e.mb.return_to("__frd", e.opt_none(code_t(e)))),
                            ),
                        ),
                        e.mb.return_to("__frd", e.opt_some(code_t(e), e.v("dc"))),
                    ),
                ),
            ),
            gathered_r("__frc"),
            tm.part_value(e, "v"),
            append_code(e, e.v("out"), cve_code(e, e.v("v"))),
            e.if_only(e.fld(e.v("dc_o"), "is_some"), append_code(e, e.v("out"), e.fld(e.v("dc_o"), "value"))),
            e.if_only(
                and_b(e, e.not_(e.v("ended")), e.v("is_void")),
                push(
                    e,
                    e.v("out"),
                    _inst(e, e.v("loc"), "ret", e.p("val", e.opt_none(lt(e, "lval")))),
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
                        e.p("val", e.opt_some(lt(e, "lval"), _lval_of(e, e.v("v")))),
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
                    e.p("meta", e.call_m(outer(e), "meta", p_(e, "meta"))),
                ),
            ),
            # A call's exception check nothing guarded (no cleanup, no catch between the call and the function's
            # exit): the exception leaves the function straight away.
            e.let("out", hf_rec(e, "h_exc_lower", e.p("mod", outer(e)), e.p("insts", e.v("out")))),
            *(
                [
                    e.let("suspends", in_(e, "suspends")),
                    e.mb.set(in_(e, "suspends"), e.v("outer_suspends")),
                    *coro.split_tail(e, rt),
                ]
                if is_coro
                else _plain_tail(e)
            ),
        ),
    )


def _fnptr_dep_fns(e, x):
    """Function references by identity, for libraries' host code (vtables: iface-llvm.atz, closure-llvm.atz).
    `h_fn_key{xx, loc, ty}` is the key `lfkey{ty}` of the function of type `ty` (what a lowering wrapper names in
    host code, or a body's function value's type): a function dependency or a declared function (`func_fn`,
    `export_fn`); anything else is an error. `h_dep_key{dep}` keys a function dependency as host code holds it (its
    lowering wrapper; no context to check it: `h_key_fn` panics on a key that is neither). `h_key_fn{xx, key}` is
    the key's function type. `fnptr_dep_keys({name, elem, keys})` is a data dependency (its lowering wrapper) whose
    function value defines, once per module that uses it, a constant array of the keys' function pointers in order
    and yields the pointer to its first element as `ptr(elem)` (`elem` a pointer type: an entry is read as it and
    converted with `ptr_to_fn` or `ptr_cast`); a dependency key's cell is used then (its unit joins the assembly)
    and its body's compile errors are the call's, every key's together."""
    def_obj(e, x, "lfkey", "llvm function key", e.rec(e.p("ty", ty(e))))
    accessor(e, x, "lfkey", "ty", ty(e))
    _fn_def(e, x, "h_fn_key", e.rec(e.p("xx", xx_t(e)), e.p("loc", loc_t(e)), e.p("ty", ty(e))), t(e, "lfkey"))
    fn_fails(e, "h_fn_key")
    st = a(e, "ty")

    def is_declared_fn(ty_):
        return and_b(
            e,
            has(e, xx(e), ty_, "lgtype_m"),
            has(e, xx(e), acc(e, xx(e), ty_, "lgtype_m", "base"), "lfn"),
        )

    fn_impl(
        e,
        x,
        "h_fn_key",
        body(
            e,
            e.if_only(
                e.not_(or_b(e, has(e, xx(e), st, "lfdep_m"), is_declared_fn(st))),
                fail_err(
                    e,
                    loc(e),
                    e.cat(e.s("llvm: not a function dependency or declared function: "), ty_desc(e, st)),
                ),
            ),
            e.ret(mk(e, "lfkey", e.p("ty", st))),
        ),
    )
    _fn_def(e, x, "h_dep_key", e.rec(e.p("dep", e.mb.eval_value())), t(e, "lfkey"))
    fn_impl(
        e,
        x,
        "h_dep_key",
        body(e, e.ret(mk(e, "lfkey", e.p("ty", target_mb.wrap_type(e, a(e, "dep")))))),
    )
    _fn_def(e, x, "h_key_fn", e.rec(e.p("xx", xx_t(e)), e.p("key", t(e, "lfkey"))), ty(e))
    kt = e.call_m(a(e, "key"), "ty", e.tup())
    fn_impl(
        e,
        x,
        "h_key_fn",
        body(
            e,
            e.if_only(has(e, xx(e), kt, "lfdep_m"), e.ret(acc(e, xx(e), kt, "lfdep_m", "ty"))),
            e.if_only(is_declared_fn(kt), e.ret(acc(e, xx(e), kt, "lgtype_m", "base"))),
            e.mb.panic(e.cat(e.s("llvm: a function key over a non-function: "), ty_desc(e, kt))),
        ),
    )
    _fn_def(
        e,
        x,
        "h_fnptrdep_call",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("id", target_mb.unique_t(e)),
            e.p("name", str_(e)),
            e.p("elem", ty(e)),
            e.p("keys", e.list_type(t(e, "lfkey"))),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_fnptrdep_call")
    k0 = e.call_m(e.v("k0"), "ty", e.tup())
    fn_impl(
        e,
        x,
        "h_fnptrdep_call",
        body(
            e,
            e.let("mod", _xmod_must(e)),
            e.if_only(
                e.not_(has(e, xx(e), a(e, "elem"), "lptr")),
                fail_err(
                    e,
                    loc(e),
                    e.cat(e.s("llvm fnptr_dep_keys elem must be a pointer type, not "), ty_desc(e, a(e, "elem"))),
                ),
            ),
            e.let("eir", e.call_m(e.v("mod"), "ir", a(e, "elem"))),
            e.let("parts", e.list_new(str_(e))),
            # every dependency key's body errors are the call's, all of them together
            e.let("__fpc", e.call(errs_fn(e, "collector"), e.tup())),
            e.foreach(
                a(e, "keys"),
                "k0",
                e.if_else(
                    has(e, xx(e), k0, "lfdep_m"),
                    e.seq(
                        e.let("__fc", acc(e, xx(e), k0, "lfdep_m", "cell")),
                        e.foreach(e.call_m(e.v("__fc"), "errs", e.tup()), "__fe", push(e, e.v("__fpc"), e.v("__fe"))),
                        e.call_m(e.v("mod"), "use_cell", e.rec(e.p("cell", e.v("__fc")), e.p("loc", loc(e)))),
                        push(
                            e,
                            e.v("parts"),
                            e.cat(e.v("eir"), e.s(" @"), acc(e, xx(e), k0, "lfdep_m", "sym")),
                        ),
                    ),
                    push(
                        e,
                        e.v("parts"),
                        e.cat(e.v("eir"), e.s(" "), acc(e, xx(e), k0, "lgtype_m", "ref")),
                    ),
                ),
            ),
            fail_if_any(e, e.v("__fpc")),
            count_let(e, "n"),
            count_loop(e, "n", a(e, "keys")),
            e.let(
                "ref",
                e.call_m(
                    e.v("mod"),
                    "const_once",
                    e.rec(
                        e.p("id", a(e, "id")),
                        e.p("name", a(e, "name")),
                        e.p(
                            "ty",
                            mk(e, "lt_arr", e.p("elem", a(e, "elem")), e.p("count", e.fld(e.v("n"), "v"))),
                        ),
                        e.p("init", e.cat(e.s("["), e.join(e.v("parts"), ", "), e.s("]"))),
                    ),
                ),
            ),
            e.ret(
                cv_of(
                    e,
                    code_none(e, loc(e)),
                    _lval_new(e, mk(e, "lt_ptr", e.p("pointee", a(e, "elem"))), e.v("ref")),
                )
            ),
        ),
    )


def module(e):
    x = []
    x.append(e.let("meta", e.import_local("meta", meta.FILE)))
    x.append(e.let("values", e.import_local("values", values.FILE)))
    bind_value_aspects(e, x)
    x.append(e.let("elem_view", e.import_local("elem_view", elem_view.FILE)))
    x.append(e.let("errs", e.import_local("errs", errs.FILE)))
    x.append(e.let("srcmap", e.import_local("srcmap", srcmap.FILE)))
    # The architecture this build of the target is for (llvm_arch.py).
    x.append(e.let("arch", e.import_local("arch", llvm_arch.FILE)))
    for vid in [
        "size_id",
        "align_id",
        "hash_id",
        "eq_id",
        "zero_id",
        "deref_id",
        "view_id",
        "parts_id",
    ]:
        x.append(e.let(vid, e.fld(e.v("values"), vid)))
    # The SipHash key block and function are one dependency each for every program: identities minted here, once.
    x.append(e.let("sip_key_id", target_mb.fresh_unique(e)))
    x.append(e.let("sip_fn_id", target_mb.fresh_unique(e)))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    def_iface(
        e,
        x,
        "lint",
        e.p("bits", int_t(e)),
        e.p("signed", bool_t(e)),
        e.p("min", e.types_double()),
        e.p("max", e.types_double()),
    )
    def_iface(e, x, "lfloat", e.p("bits", int_t(e)), e.p("fmt", _fmt_t(e)))
    def_iface(
        e,
        x,
        "lptr",
        e.p("pointee", ty(e)),
        (
            "at_place",
            e.rec(e.p("xx", xx_t(e)), e.p("loc", loc_t(e)), e.p("value", cve_t(e)), e.p("key", cve_t(e))),
            e.call(e.mb.types_eresult(), cve_t(e)),
        ),
    )
    def_iface(e, x, "larr", e.p("elem", ty(e)), e.p("count", int_t(e)))
    def_iface(e, x, "lvoid")
    def_iface(e, x, "lunit_m")
    def_iface(e, x, "lloop_m")
    def_iface(e, x, "ltrap_m")
    def_iface(e, x, "lgtype_m", e.p("ref", str_(e)), e.p("base", ty(e)), e.p("mem", bool_t(e)))
    # A declared record (`record_declare`) has an identity and a name, and no fields until `record_impl`; an
    # anonymous composite is its shape.
    def_obj(
        e,
        x,
        "ltname",
        "llvm composite name",
        e.rec(e.p("id", tm.unique_t(e)), e.p("name", str_(e))),
    )
    def_iface(
        e,
        x,
        "ltuple",
        e.p("elems", e.list_type(ty(e))),
        e.p("keys", e.list_type(e.mb.types_constkey())),
        e.p("held", _held_t(e)),
        e.p("named", e.call(e.mb.types_option(), t(e, "ltname"))),
    )
    accessor(e, x, "ltname", "id", tm.unique_t(e))
    accessor(e, x, "ltname", "name", str_(e))
    x.append(e.let("lsrc_u", e.call_m0(e.v("d"), "union")))
    for tag in ["ssa", "mem"]:
        x.append(
            e.let(
                "ls_" + tag,
                e.call_m(
                    e.v("lsrc_u"),
                    "variant",
                    e.rec(e.p("tag", e.s(tag)), e.p("type_ref", str_(e))),
                ),
            )
        )
    # A composite literal is its components (code values, each with the code that makes it) until it is used
    # whole: materializing it runs them in order and builds the aggregate. A composite binding's use is its parts'
    # uses at its one slot (`place`: the parts are places within it).
    def_obj(
        e,
        x,
        "lcomps",
        "llvm composite of parts",
        e.rec(e.p("parts", e.list_type(cve_t(e))), e.p("place", e.call(e.mb.types_option(), str_(e)))),
    )
    accessor(e, x, "lcomps", "parts", e.list_type(cve_t(e)))
    accessor(e, x, "lcomps", "place", e.call(e.mb.types_option(), str_(e)))
    x.append(
        e.let(
            "ls_comps",
            e.call_m(
                e.v("lsrc_u"),
                "variant",
                e.rec(e.p("tag", e.s("comps")), e.p("type_ref", t(e, "lcomps"))),
            ),
        )
    )
    # A composite binding's part being bound: stored at its slot within the composite's (`_lval_slot`).
    x.append(
        e.let(
            "ls_slot",
            e.call_m(
                e.v("lsrc_u"),
                "variant",
                e.rec(e.p("tag", e.s("slot")), e.p("type_ref", str_(e))),
            ),
        )
    )
    def_obj(
        e,
        x,
        "lval",
        "llvm value",
        e.rec(e.p("ty", ty(e)), e.p("source", t(e, "lsrc_u"))),
    )
    x.append(
        e.impl_interface(
            e.v("lval"),
            e.fld(e.v("values"), "retag"),
            e.p(
                "retag",
                mk(e, "lval", e.p("ty", e.v("arg")), e.p("source", in_(e, "source"))),
            ),
        )
    )
    def_obj(e, x, "lfield", "llvm field", e.rec(e.p("key", e.mb.types_constkey()), e.p("ty", ty(e))))
    def_obj(
        e,
        x,
        "ltail",
        "llvm struct tail",
        # `views`: the tail data viewed as each keyed type; `next`: the key reading the address past the tail (the
        # struct's end), both resolved as the struct's own fields are; `after`: the key of the field the tail
        # follows; `len`: the field key path to the tail's byte length; `align`: the tail's alignment.
        e.rec(
            e.p("views", e.list_type(t(e, "lfield"))),
            e.p("next", e.mb.types_constkey()),
            e.p("after", e.mb.types_constkey()),
            e.p("len", e.list_type(e.mb.types_constkey())),
            e.p("align", int_t(e)),
        ),
    )
    def_iface(
        e,
        x,
        "lstruct",
        e.p("name", str_(e)),
        e.p("fields", e.list_type(t(e, "lfield"))),
        e.p("tail", _ltail_opt_t(e)),
    )
    # the mark of a coroutine frame type (`lt_frame`, `_frame_type`): a struct-shaped type whose values are places
    # only, kept out of registers by `_frame_refuse`
    def_iface(e, x, "lframe")
    def_iface(
        e,
        x,
        "lfn",
        e.p("params", e.list_type(ty(e))),
        e.p("ret", ty(e)),
        e.p("varargs", bool_t(e)),
        e.p("throws", exc.opt_ty(e)),
    )
    def_obj(
        e,
        x,
        "lglobal",
        "llvm global",
        e.rec(e.p("name", str_(e)), e.p("ty", ty(e)), e.p("init", str_(e))),
    )
    def_obj(
        e,
        x,
        "lalloca",
        "llvm function slot",
        e.rec(e.p("name", str_(e)), e.p("ty", ty(e))),
    )
    def_obj(
        e,
        x,
        "llabel",
        "llvm label",
        e.rec(e.p("key", e.types_jump_key()), e.p("name", str_(e))),
    )
    x.append(e.let("linst_u", e.call_m0(e.v("d"), "union")))
    _def_variant(e, x, "label", e.rec(e.p("name", str_(e))))
    _def_variant(e, x, "br", e.rec(e.p("name", str_(e))))
    _def_variant(
        e,
        x,
        "condbr",
        e.rec(e.p("cond", _lval_t(e)), e.p("t", str_(e)), e.p("f", str_(e))),
    )
    _def_variant(
        e,
        x,
        "switch",
        e.rec(
            e.p("val", _lval_t(e)),
            e.p("default", str_(e)),
            e.p("cases", e.list_type(e.rec(e.p("n", str_(e)), e.p("label", str_(e))))),
        ),
    )
    _def_variant(
        e,
        x,
        "binop",
        e.rec(
            e.p("res", _lval_t(e)),
            e.p("op", str_(e)),
            e.p("a", _lval_t(e)),
            e.p("b", _lval_t(e)),
        ),
    )
    _def_variant(
        e,
        x,
        "cmp",
        e.rec(
            e.p("res", _lval_t(e)),
            e.p("op", str_(e)),
            e.p("a", _lval_t(e)),
            e.p("b", _lval_t(e)),
        ),
    )
    _def_variant(
        e,
        x,
        "unop",
        e.rec(e.p("res", _lval_t(e)), e.p("op", str_(e)), e.p("a", _lval_t(e))),
    )
    _def_variant(
        e,
        x,
        "conv",
        e.rec(
            e.p("res", _lval_t(e)),
            e.p("op", str_(e)),
            e.p("a", _lval_t(e)),
            e.p("to", ty(e)),
        ),
    )
    _def_variant(e, x, "load", e.rec(e.p("res", _lval_t(e)), e.p("ptr", str_(e))))
    _def_variant(e, x, "store", e.rec(e.p("val", _lval_t(e)), e.p("ptr", str_(e))))
    # The atomic forms (`atomic_fn`): an ordering is one of `ATOMIC_ORDERINGS` (checked where the callable is
    # called), `align` the operand type's byte size (an atomic access names its alignment).
    _def_variant(
        e,
        x,
        "atomic_load",
        e.rec(e.p("res", _lval_t(e)), e.p("ptr", str_(e)), e.p("ordering", str_(e)), e.p("align", int_t(e))),
    )
    _def_variant(
        e,
        x,
        "atomic_store",
        e.rec(e.p("val", _lval_t(e)), e.p("ptr", str_(e)), e.p("ordering", str_(e)), e.p("align", int_t(e))),
    )
    _def_variant(
        e,
        x,
        "atomicrmw",
        e.rec(
            e.p("res", _lval_t(e)),
            e.p("op", str_(e)),
            e.p("ptr", str_(e)),
            e.p("val", _lval_t(e)),
            e.p("ordering", str_(e)),
            e.p("align", int_t(e)),
        ),
    )
    # `agg` is the register of the `{T, i1}` pair the instruction yields; `res` receives its value (the old one)
    _def_variant(
        e,
        x,
        "cmpxchg",
        e.rec(
            e.p("res", _lval_t(e)),
            e.p("agg", str_(e)),
            e.p("ptr", str_(e)),
            e.p("cmp", _lval_t(e)),
            e.p("new", _lval_t(e)),
            e.p("success", str_(e)),
            e.p("failure", str_(e)),
            e.p("align", int_t(e)),
        ),
    )
    _def_variant(e, x, "fence", e.rec(e.p("ordering", str_(e))))
    _def_variant(
        e,
        x,
        "gep",
        e.rec(
            e.p("res", _lval_t(e)),
            e.p("base", ty(e)),
            e.p("ptr", str_(e)),
            e.p("idx", e.list_type(t(e, "lval"))),
        ),
    )
    _def_variant(
        e,
        x,
        "insv",
        e.rec(
            e.p("res", _lval_t(e)),
            e.p("ty", ty(e)),
            e.p("agg", e.call(e.mb.types_option(), t(e, "lval"))),
            e.p("val", _lval_t(e)),
            e.p("idx", int_t(e)),
        ),
    )
    _def_variant(
        e,
        x,
        "extv",
        e.rec(e.p("res", _lval_t(e)), e.p("agg", _lval_t(e)), e.p("idx", int_t(e))),
    )
    _def_variant(
        e,
        x,
        "call",
        e.rec(
            e.p("res", e.call(e.mb.types_option(), _lval_t(e))),
            e.p("fn", _lval_t(e)),
            e.p("args", e.list_type(t(e, "lval"))),
        ),
    )
    _def_variant(e, x, "ret", e.rec(e.p("val", e.call(e.mb.types_option(), t(e, "lval")))))
    _def_variant(e, x, "trap", e.tup())
    # A coroutine body's suspension point `n` (its state number): `coro_at` splits the body there; a plain function
    # refuses it.
    _def_variant(e, x, "suspend", e.rec(e.p("n", int_t(e))))
    # Exceptions (exc.py): `throw` raises `exc` out of the function (the ABI aggregate, lowered by the function
    # compile); `excheck` follows a call of a throwing callee: `flag` set means `exc` was thrown (resolved by
    # `guarded` into a transfer to a landing, or lowered into a `throw`).
    _def_variant(e, x, "throw", e.rec(e.p("exc", _lval_t(e))))
    _def_variant(e, x, "excheck", e.rec(e.p("flag", _lval_t(e)), e.p("exc", _lval_t(e))))
    # A constrained float operation (only in a strict function): `@llvm.experimental.constrained.<name>` of `args`
    # and the `meta` operands (rounding, exception behavior, or a comparison's predicate), yielding `ret`.
    _def_variant(
        e,
        x,
        "fpc",
        e.rec(
            e.p("res", _lval_t(e)),
            e.p("name", str_(e)),
            e.p("ret", ty(e)),
            e.p("args", e.list_type(t(e, "lval"))),
            e.p("meta", e.list_type(str_(e))),
        ),
    )
    # A call of inline asm (`callee` its `asm sideeffect "<text>", "<constraints>"` spelling): the arguments at the
    # `indirect` positions are pointers passed with their pointee as `elementtype` (an indirect `*m` constraint).
    _def_variant(
        e,
        x,
        "asm",
        e.rec(
            e.p("res", e.call(e.mb.types_option(), _lval_t(e))),
            e.p("ret", ty(e)),
            e.p("callee", str_(e)),
            e.p("args", e.list_type(t(e, "lval"))),
            e.p("indirect", e.list_type(int_t(e))),
        ),
    )
    x.append(e.let("ldep_u", e.call_m0(e.v("d"), "union")))
    x.append(
        e.let(
            "ld_extern",
            e.call_m(
                e.v("ldep_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("extern")),
                    e.p(
                        "type_ref",
                        e.rec(
                            e.p("name", str_(e)),
                            e.p("ty", ty(e)),
                            e.p("attrs", str_(e)),
                            e.p("meta", e.list_type(e.fld(e.v("meta"), "other_t"))),
                        ),
                    ),
                ),
            ),
        )
    )
    x.append(
        e.let(
            "ld_lib",
            e.call_m(
                e.v("ldep_u"),
                "variant",
                e.rec(e.p("tag", e.s("lib")), e.p("type_ref", e.rec(e.p("name", str_(e))))),
            ),
        )
    )
    def_obj(e, x, "ldep", "llvm dependency", e.rec(e.p("k", t(e, "ldep_u"))))
    accessor(e, x, "ldep", "k", t(e, "ldep_u"))
    x.append(e.let("lmeta_u", e.call_m0(e.v("d"), "union")))
    x.append(
        e.let(
            "lm_dep",
            e.call_m(
                e.v("lmeta_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("dep")),
                    e.p("type_ref", e.rec(e.p("dep", t(e, "ldep")))),
                ),
            ),
        )
    )
    x.append(
        e.let(
            "lm_other",
            e.call_m(
                e.v("lmeta_u"),
                "variant",
                e.rec(
                    e.p("tag", e.s("other")),
                    e.p("type_ref", e.fld(e.v("meta"), "other_t")),
                ),
            ),
        )
    )
    def_obj(e, x, "lmeta", "llvm metadata", e.rec(e.p("k", t(e, "lmeta_u"))))
    accessor(e, x, "lmeta", "k", t(e, "lmeta_u"))
    _def_variant(e, x, "meta", e.rec(e.p("meta", t(e, "lmeta"))))
    def_obj(
        e,
        x,
        "linst",
        "llvm instruction",
        e.rec(e.p("k", t(e, "linst_u")), e.p("loc", _loc_opt_t(e))),
    )
    def_iface(e, x, "linst_m")
    def_iface(e, x, "lglobal_m")
    def_iface(e, x, "lalloca_m")
    def_iface(e, x, "lmod_m")
    def_iface(e, x, "llabel_m")
    def_iface(e, x, "lfield_m")
    def_obj(e, x, "lcode", "llvm code", e.rec(e.p("insts", e.list_type(t(e, "linst")))))
    x.append(e.impl_interface(e.v("lcode"), e.mb.builtin("eval", "code_dyn")))
    method(e, x, "lcode", "insts", e.tup(), e.list_type(t(e, "linst")), in_(e, "insts"))
    # A function dependency's cell (its unit an `lfunc`) and a builder's use of one (target_mb).
    target_mb.dep_cell(e, x, "lcell", "llvm dependency cell")
    # The module's record of the function dependencies whose body failed to compile (`fails`, one per module, made
    # with the SipHash cell and given to every dependency factory with it): a dependency's errors are reported at
    # its first use, and `deps_check` reports every recorded one at once (a library's coverage, unused ones too).
    def_obj(e, x, "lfails", "llvm failed dependencies", e.rec(e.p("cells", e.list_type(t(e, "lcell")))))
    method(e, x, "lfails", "add", t(e, "lcell"), e.tup(), e.seq(push(e, in_(e, "cells"), e.v("arg")), e.ret(e.tup())))
    method(e, x, "lfails", "cells", e.tup(), e.list_type(t(e, "lcell")), in_(e, "cells"))
    tm.def_record(e, x, "ldepuse", "llvm dependency use", [("cell", tm.t(e, "lcell")), ("loc", tm.loc_t(e))])
    # A compiled function (a unit), rendered when it was defined (`define_fn`): `head` the define line up to its
    # `!dbg` (linkage, result, symbol, parameters, attributes), `lines` the body's text (allocas, then the
    # instructions), `locs` + `runs` the location each line's `!dbg` names, run-length encoded (`_rendered_lets`;
    # the assembler resolves the frames and numbers the debug nodes); with `needs`, the builder (an `lneeds`, as an
    # `eval.value`) it was compiled in: the structs, globals, constants, externs and dependency cells its lines refer
    # to. Text and the primitive lists export as a few artifacts, whatever the body's size.
    tm.def_record(
        e,
        x,
        "lfunc",
        "llvm function",
        [
            ("sym", str_(e)),
            ("name", str_(e)),
            ("public", bool_t(e)),
            ("head", str_(e)),
            ("lines", e.list_type(str_(e))),
            ("locs", e.list_type(loc_t(e))),
            ("runs", e.list_type(int_t(e))),
            ("loc", loc_t(e)),
            ("needs", e.mb.eval_value()),
        ],
    )
    # What a unit needs, shared with the builder that compiled it (the same lists): its structs, globals and
    # constants, externs and libs, the units of its builder and the dependency cells it uses. Plain data: a
    # dependency exports it with its unit.
    def_obj(
        e,
        x,
        "lneeds",
        "llvm needs",
        e.rec(
            e.p("id", target_mb.unique_t(e)),
            e.p("structs", e.list_type(ty(e))),
            e.p("globals", e.list_type(t(e, "lglobal"))),
            e.p("constants", e.list_type(t(e, "lglobal"))),
            e.p("meta", e.list_type(t(e, "lmeta"))),
            e.p("funcs", e.list_type(t(e, "lfunc"))),
            e.p("uses", e.list_type(t(e, "ldepuse"))),
        ),
    )
    for fld, fty in [
        ("id", target_mb.unique_t(e)),
        ("structs", e.list_type(ty(e))),
        ("globals", e.list_type(t(e, "lglobal"))),
        ("constants", e.list_type(t(e, "lglobal"))),
        ("meta", e.list_type(t(e, "lmeta"))),
        ("funcs", e.list_type(t(e, "lfunc"))),
        ("uses", e.list_type(t(e, "ldepuse"))),
    ]:
        accessor(e, x, "lneeds", fld, fty)
    # An `lmod` is a function builder (what a function body compiles into: its counters, slots, labels and the
    # items it needs) and, for the one made by `llvm.new()`, the assembler of the application: `render` collects
    # the units reachable from its `funcs` through their needs and renders them once.
    def_obj(
        e,
        x,
        "lmod",
        "llvm module",
        e.rec(
            e.p("id", target_mb.unique_t(e)),
            e.p("n", int_t(e)),
            e.p("xx", e.call(e.mb.types_option(), e.types_expr_context())),
            e.p("structs", e.list_type(ty(e))),
            e.p("struct_lines", e.list_type(str_(e))),
            e.p("meta", e.list_type(t(e, "lmeta"))),
            e.p("dep_keys", e.list_type(str_(e))),
            e.p("globals", e.list_type(t(e, "lglobal"))),
            e.p("constants", e.list_type(t(e, "lglobal"))),
            e.p("slots", e.list_type(t(e, "lalloca"))),
            e.p("funcs", e.list_type(t(e, "lfunc"))),
            e.p("uses", e.list_type(t(e, "ldepuse"))),
            # the SipHash function's cell (identities minted once, with this module), compiled when this module did
            e.p("sip_cell", t(e, "lcell")),
            # The slot carrying an exception into each landing, by the landing's label (exc.py), and the drop glue
            # of each coroutine suspension point, by its state number (coro.py).
            e.p("exc_slots", e.map_type(str_(e), str_(e))),
            # The slot carrying a block's result into its landing, by the landing's label (`exit`/`land`).
            e.p("exit_slots", e.map_type(str_(e), str_(e))),
            e.p("suspends", e.map_type(str_(e), code_t(e))),
            e.p("labels", e.list_type(t(e, "llabel"))),
            # Debug info: the frame table, the metadata nodes (`!<index> = <node>`; the first six are the compile
            # unit, flags, file and subroutine type), the DILocation node of each (frame, subprogram) pair, and the
            # subprogram node of the function whose body is being rendered.
            e.p("frames", e.fld(e.v("srcmap"), "table_t")),
            e.p("dbg", e.list_type(str_(e))),
            e.p("dbg_keys", e.map_type(str_(e), e.mb.types_int_box())),
            e.p("sp", int_t(e)),
            # While a strict function's body compiles (`lmod.func_at`; `define_fn` renders it strict).
            e.p("strict", bool_t(e)),
        ),
    )
    # `fret`: the declared result type of the function whose body is compiled with it (none for module code).
    def_obj(
        e,
        x,
        "ltarget",
        "llvm target",
        e.rec(e.p("mod", _lmod_t(e)), e.p("fret", e.call(e.mb.types_option(), e.mb.eval_type()))),
    )
    # the function compile a context stands for: its builder's identity (the module's for module code)
    def_obj(
        e,
        x,
        "lirctx",
        "llvm ir rendering context",
        e.rec(e.p("xx", xx_t(e)), e.p("mod", _lmod_opt_t(e))),
    )
    x.append(e.let("ltype", e.call_m0(e.v("d"), "interface")))
    x.append(e.interface_impl(e.v("ltype"), True))
    x.append(e.let("ltype_id", e.call_m0(e.v("ltype"), "aspect_id")))
    x.append(
        e.call_m(
            e.v("ltype"),
            "func",
            e.rec(
                e.p("name", e.s("ir")),
                e.p("arg", t(e, "lirctx")),
                e.p("ret", e.option_type_some(str_(e))),
                e.p("exception_type", e.mb.opt_none_type()),
            ),
        )
    )
    x.append(
        e.call_m(
            e.v("ltype"),
            "func",
            e.rec(
                e.p("name", e.s("ssa")),
                e.p("arg", e.tup()),
                e.p("ret", e.option_type_some(ty(e))),
                e.p("exception_type", e.mb.opt_none_type()),
            ),
        )
    )
    def_obj(e, x, "lbinding", "llvm binding", e.rec(e.p("ty", ty(e)), e.p("ptr", str_(e))))
    target_mb.composite_binding(
        e, x, "l", lambda ty_, uses, place: _lval_comps_at(e, ty_, uses, e.opt_some(str_(e), place)), str_(e)
    )
    # A parameter's slot, handed to the parameter type's `initial_bind` to make the binding over it.
    # `parts`: the slots of the components of a composite whose components drop (geps into `ptr`, made in the
    # prologue), which its `initial_bind` binds part by part; empty otherwise.
    def_obj(
        e,
        x,
        "lparam",
        "llvm slot",
        e.rec(e.p("ty", ty(e)), e.p("ptr", str_(e)), e.p("parts", e.list_type(t(e, "lparam")))),
    )
    x.append(e.impl_interface(e.v("lparam"), e.mb.eval_binding_slot()))
    x.append(
        e.impl_interface(
            e.v("lparam"),
            e.fld(e.v("values"), "retag_slot"),
            e.p(
                "retag_slot",
                mk(e, "lparam", e.p("ty", e.v("arg")), e.p("ptr", in_(e, "ptr")), e.p("parts", in_(e, "parts"))),
            ),
        )
    )
    def_obj(e, x, "lbinding_none", "llvm empty binding", e.tup())
    def_obj(e, x, "lunit", "llvm unit", e.tup())
    def_obj(
        e,
        x,
        "lt_int",
        "llvm int type",
        e.rec(
            e.p("bits", int_t(e)),
            e.p("signed", bool_t(e)),
            e.p("min", e.types_double()),
            e.p("max", e.types_double()),
        ),
    )
    # a float type: its format (`_fmt_t`: the target's own f32 and f64, an architecture extension's further ones)
    def_obj(e, x, "lt_float", "llvm float type", e.rec(e.p("fmt", _fmt_t(e))))
    def_obj(e, x, "lt_ptr", "llvm pointer type", e.rec(e.p("pointee", ty(e))))
    def_obj(
        e,
        x,
        "lt_arr",
        "llvm array type",
        e.rec(e.p("elem", ty(e)), e.p("count", int_t(e))),
    )
    def_obj(
        e,
        x,
        "lt_struct",
        "llvm struct type",
        e.rec(
            e.p("name", str_(e)),
            e.p("fields", e.list_type(t(e, "lfield"))),
            e.p("tail", _ltail_opt_t(e)),
        ),
    )
    # a coroutine's frame (coro.py `split_tail`): the struct `%<name>` (`lstruct`: its fields, no tail) under a type of
    # its own whose values are places and never registers (`_frame_type`)
    def_obj(
        e,
        x,
        "lt_frame",
        "llvm coroutine frame type",
        e.rec(e.p("name", str_(e)), e.p("fields", e.list_type(t(e, "lfield")))),
    )
    def_obj(
        e,
        x,
        "lt_fn",
        "llvm function type",
        e.rec(
            e.p("params", e.list_type(ty(e))),
            e.p("ret", ty(e)),
            e.p("varargs", bool_t(e)),
            e.p("throws", exc.opt_ty(e)),
        ),
    )
    def_obj(e, x, "lt_void", "llvm void type", e.tup())
    def_obj(
        e,
        x,
        "lt_tuple",
        "llvm composite type",
        e.rec(
            e.p("elems", e.list_type(ty(e))),
            e.p("keys", e.list_type(e.mb.types_constkey())),
            e.p("held", _held_t(e)),
            e.p("named", e.call(e.mb.types_option(), t(e, "ltname"))),
            e.p("impl", bool_t(e)),
        ),
    )
    # `range(elem)(n)`: a value iterated with foreach; its representation is the tuple (next, end, current) of
    # the element type, its methods the iterator protocol (`iter`, `step`, `get`).
    target_mb.handle_type(
        e,
        x,
        "lrange_t",
        "lrange_m",
        "range",
        [("elem", ty(e)), ("under", ty(e))],
        {},
        RANGE_METHODS,
        under="under",
        from_under=True,
        desc_expr=e.cat(e.s("range("), bim0(e, ty(e), "desc", in_(e, "elem")), e.s(")")),
        identity="elem",
    )
    def_obj(e, x, "lloop_t", "llvm loop type", e.tup())
    def_obj(e, x, "ltrap_t", "llvm trap", e.tup())
    def_obj(
        e,
        x,
        "lt_global",
        "llvm global type",
        e.rec(e.p("ref", str_(e)), e.p("base", ty(e)), e.p("mem", bool_t(e))),
    )
    def_obj(
        e,
        x,
        "lt_extern",
        "llvm extern function type",
        e.rec(
            e.p("name", str_(e)),
            e.p("base", ty(e)),
            e.p("libs", e.list_type(str_(e))),
            # further IR attributes of its declaration (an architecture extension's), and the metadata (`other`) a use
            # of it adds to the module (once)
            e.p("attrs", str_(e)),
            e.p("meta", e.list_type(e.fld(e.v("meta"), "other_t"))),
        ),
    )
    def_iface(e, x, "lextern_m", e.p("name", str_(e)), e.p("base", ty(e)))
    def_obj(
        e,
        x,
        "lt_asm",
        "llvm inline asm type",
        e.rec(
            e.p("id", target_mb.unique_t(e)),
            e.p("text", str_(e)),
            e.p("constraints", str_(e)),
            e.p("base", ty(e)),
            e.p("indirect", e.list_type(int_t(e))),
        ),
    )
    def_iface(e, x, "lasm_m", e.p("id", target_mb.unique_t(e)))
    def_obj(
        e,
        x,
        "lt_atomic",
        "llvm atomic type",
        e.rec(
            e.p("id", target_mb.unique_t(e)),
            e.p("kind", str_(e)),
            e.p("op", str_(e)),
            e.p("ordering", str_(e)),
            e.p("failure", str_(e)),
            e.p("base", ty(e)),
        ),
    )
    def_iface(e, x, "latomic_m", e.p("id", target_mb.unique_t(e)))
    _fn_def(
        e,
        x,
        "h_ir",
        e.rec(e.p("xx", xx_t(e)), e.p("mod", _lmod_opt_t(e)), e.p("ty", ty(e))),
        str_(e),
    )
    _fn_def(
        e,
        x,
        "h_params_ir",
        e.rec(e.p("xx", xx_t(e)), e.p("mod", _lmod_opt_t(e)), e.p("ty", ty(e))),
        str_(e),
    )
    fn_impl(
        e,
        x,
        "h_ir",
        body(
            e,
            e.let("lk", lookup(e, xx(e), a(e, "ty"), lt(e, "ltype"))),
            e.if_only(
                e.not_(e.fld(e.v("lk"), "is_some")),
                e.mb.panic(
                    e.cat(
                        e.s("llvm: not an llvm type: "),
                        bim0(e, e.mb.eval_type(), "desc", a(e, "ty")),
                    )
                ),
            ),
            e.ret(
                bim(
                    e,
                    lt(e, "ltype"),
                    "ir",
                    e.fld(e.v("lk"), "value"),
                    mk(e, "lirctx", e.p("xx", xx(e)), e.p("mod", a(e, "mod"))),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_params_ir",
        body(
            e,
            e.let("parts", e.list_new(str_(e))),
            e.foreach(
                im0(e, "lfn", "params", asp(e, xx(e), a(e, "ty"), "lfn")),
                "p",
                push(e, e.v("parts"), _ir_fn(e, xx(e), a(e, "mod"), e.v("p"))),
            ),
            e.if_only(
                im0(e, "lfn", "varargs", asp(e, xx(e), a(e, "ty"), "lfn")),
                push(e, e.v("parts"), e.s("...")),
            ),
            e.ret(e.join(e.v("parts"), ", ")),
        ),
    )
    _fn_def(e, x, "h_insts", code_t(e), _insts_t(e))
    _fn_def(e, x, "h_code", _insts_t(e), code_t(e))
    _fn_def(e, x, "h_exit_slot", e.rec(e.p("mod", _lmod_t(e)), e.p("label", str_(e)), e.p("ty", ty(e))), str_(e))
    fn_impl(
        e,
        x,
        "h_exit_slot",
        body(
            e,
            e.let("slots", e.call_m(a(e, "mod"), "exit_slots", e.tup())),
            e.if_only(
                e.call_m(e.v("slots"), "has", a(e, "label")), ret_m(e, e.call_m(e.v("slots"), "get", a(e, "label")))
            ),
            e.let("s", e.call_m(a(e, "mod"), "slot", a(e, "ty"))),
            e.call_m(e.v("slots"), "put", e.tup(a(e, "label"), e.v("s"))),
            e.ret(e.v("s")),
        ),
    )
    # The exception host functions (the ABI result type the renderer and the function compile ask for).
    exc.h_defs(e, x)
    x.append(e.let("h_append_b", e.def_func(e.v("d"), "llvm.h_append")))
    x.append(e.let("h_append", e.fld(e.v("h_append_b"), "func")))
    e.fn_sigs["h_append"] = [
        e.rec(e.p("out", _insts_t(e)), e.p("code", code_t(e))),
        e.option_type_none(),
        e.option_type_none(),
    ]
    _fn_def(
        e,
        x,
        "h_is_llvm",
        e.rec(e.p("xx", xx_t(e)), e.p("cv", cve_t(e))),
        e.mb.types_bool(),
    )
    _fn_def(e, x, "h_holds_frame", e.rec(e.p("xx", xx_t(e)), e.p("ty", ty(e))), e.mb.types_bool())
    _composite_defs(e, x)
    _union_defs(e, x)
    _fn_def(
        e,
        x,
        "h_ssa",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _lmod_t(e)),
            e.p("cv", cve_t(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_ssa")
    _fn_def(
        e,
        x,
        "h_mat",
        e.rec(e.p("loc", loc_t(e)), e.p("mod", _lmod_t(e)), e.p("cv", cve_t(e))),
        cve_t(e),
    )
    _fn_def(e, x, "h_settle", e.rec(e.p("xx", xx_t(e)), e.p("loc", loc_t(e)), e.p("cv", cve_t(e))), cve_t(e))
    _fn_def(e, x, "h_view", e.rec(e.p("xx", xx_t(e)), e.p("loc", loc_t(e)), e.p("cv", cve_t(e))), cve_t(e))
    fn_fails(e, "h_view")
    _fn_def(
        e,
        x,
        "h_param_plain",
        e.rec(e.p("xx", xx_t(e)), e.p("slot", t(e, "lparam")), e.p("ty", ty(e))),
        e.mb.eval_binding(),
    )
    _fn_def(
        e,
        x,
        "h_param_slot",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _lmod_t(e)),
            e.p("ty", ty(e)),
            e.p("ptr", str_(e)),
            e.p("out", e.list_type(t(e, "linst"))),
        ),
        t(e, "lparam"),
    )
    fn_fails(e, "h_settle")
    _fn_def(
        e,
        x,
        "h_operand",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _lmod_t(e)),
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
            e.p("mod", _lmod_t(e)),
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
            e.p("mod", _lmod_t(e)),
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
            e.p("mod", _lmod_t(e)),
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
            e.p("mod", _lmod_t(e)),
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
            e.p("mod", _lmod_t(e)),
            e.p("cv", cve_t(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_store_new")
    _fn_def(
        e,
        x,
        "h_bind_parts",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _lmod_t(e)),
            e.p("ty", ty(e)),
            e.p("cv", cve_t(e)),
        ),
        e.mb.types_bind_result(),
    )
    fn_fails(e, "h_bind_parts")
    _fn_def(
        e,
        x,
        "h_conv",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _lmod_t(e)),
            e.p("op", str_(e)),
            e.p("a", cve_t(e)),
            e.p("to", ty(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_conv")
    _fn_def(
        e,
        x,
        "h_gep",
        e.rec(
            e.p("loc", loc_t(e)),
            e.p("mod", _lmod_t(e)),
            e.p("base", ty(e)),
            e.p("ptr", str_(e)),
            e.p("idx", e.list_type(t(e, "lval"))),
        ),
        cve_t(e),
    )
    _fn_def(
        e,
        x,
        "h_retag",
        e.rec(
            e.p("loc", loc_t(e)),
            e.p("mod", _lmod_t(e)),
            e.p("cv", cve_t(e)),
            e.p("ty", ty(e)),
        ),
        cve_t(e),
    )
    _fn_def(
        e,
        x,
        "h_literal",
        e.rec(e.p("loc", loc_t(e)), e.p("ty", ty(e)), e.p("ref", str_(e))),
        cve_t(e),
    )
    _fn_def(
        e,
        x,
        "h_gep_field",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _lmod_t(e)),
            e.p("st", ty(e)),
            e.p("ptr", str_(e)),
            e.p("key", e.mb.types_constkey()),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_gep_field")
    _fn_def(
        e,
        x,
        "h_tail_view",
        e.rec(e.p("tail", t(e, "ltail")), e.p("key", e.mb.types_constkey())),
        e.call(e.mb.types_option(), ty(e)),
    )
    _fn_def(
        e,
        x,
        "h_gep_tail",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _lmod_t(e)),
            e.p("st", ty(e)),
            e.p("ptr", str_(e)),
            e.p("key", e.mb.types_constkey()),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_gep_tail")
    _fn_def(
        e,
        x,
        "h_gep_index",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("mod", _lmod_t(e)),
            e.p("key", cve_t(e)),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_gep_index")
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
                            e.call_m(e.v("c"), "cast", lt(e, "lcode")),
                            "r",
                            e.call_m(e.v("r"), "insts", e.tup()),
                            e.mb.panic(e.s("llvm: codeT(e) belongs to another target")),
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
            e.ret(e.mb.as_(mk_arg(e, "lcode", e.rec(e.p("insts", e.v("arg")))), code_t(e))),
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
        "h_is_llvm",
        body(
            e,
            e.ret(
                e.if_else(
                    cve_has(e, a(e, "cv")),
                    has(e, xx(e), cve_type(e, a(e, "cv")), "ltype"),
                    e.b(False),
                )
            ),
        ),
    )
    # `h_holds_frame{xx, ty}`: whether `ty` is a coroutine frame type (`lframe`) or an aggregate (a struct's fields, a
    # composite's elements, an array's element) with one somewhere inside: what `_frame_refuse` keeps out of registers.
    fn_impl(
        e,
        x,
        "h_holds_frame",
        body(
            e,
            e.if_only(has(e, xx(e), a(e, "ty"), "lframe"), ret_m(e, e.not_(dfalse(e)))),
            e.if_only(
                has(e, xx(e), a(e, "ty"), "lstruct"),
                e.foreach(
                    acc(e, xx(e), a(e, "ty"), "lstruct", "fields"),
                    "__hf",
                    e.if_only(_holds_frame(e, e.call_m(e.v("__hf"), "ty", e.tup())), ret_m(e, e.not_(dfalse(e)))),
                ),
            ),
            e.if_only(
                has(e, xx(e), a(e, "ty"), "ltuple"),
                e.foreach(
                    acc(e, xx(e), a(e, "ty"), "ltuple", "elems"),
                    "__he",
                    e.if_only(_holds_frame(e, e.v("__he")), ret_m(e, e.not_(dfalse(e)))),
                ),
            ),
            e.if_only(
                has(e, xx(e), a(e, "ty"), "larr"),
                ret_m(e, _holds_frame(e, acc(e, xx(e), a(e, "ty"), "larr", "elem"))),
            ),
            e.ret(dfalse(e)),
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
            _frame_refuse(e, cve_type(e, a(e, "cv"))),
            e.let(
                "scv",
                hf_rec(e, "h_settle", e.p("xx", xx(e)), e.p("loc", loc(e)), e.p("cv", a(e, "cv"))),
            ),
            e.if_only(
                has(e, xx(e), cve_type(e, e.v("scv")), "lgtype_m"),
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
                                        "lgtype_m",
                                        "base",
                                    ),
                                    e.v("scv"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("lk", lookup(e, xx(e), cve_type(e, e.v("scv")), lt(e, "ltype"))),
            e.if_only(
                e.not_(e.fld(e.v("lk"), "is_some")),
                fail_err(e, loc(e), "not an llvm value"),
            ),
            e.let("st", im0(e, "ltype", "ssa", e.fld(e.v("lk"), "value"))),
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
                hf_rec(
                    e,
                    "h_retag",
                    e.p("loc", loc(e)),
                    e.p("mod", a(e, "mod")),
                    e.p("cv", e.v("mv")),
                    e.p("ty", cve_type(e, a(e, "cv"))),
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
                has(e, xx(e), cve_type(e, a(e, "cv")), "lunit_m"),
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
            e.let("lv", _lval_of(e, a(e, "cv"))),
            e.match_of(
                e.call_m(e.v("lv"), "source", e.tup()),
                "s",
                e.seq(),
                e.p(
                    "comps",
                    e.seq(
                        e.let("out", _insts_new(e)),
                        append_code(e, e.v("out"), cve_code(e, a(e, "cv"))),
                        e.let("lvals", e.list_new(lt(e, "lval"))),
                        e.foreach(
                            _comps_parts(e, e.v("s")),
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
                                push(e, e.v("lvals"), _lval_of(e, e.v("pm"))),
                            ),
                        ),
                        *_insert_chain(e, loc(e), a(e, "mod"), _lv_ty(e, e.v("lv")), e.v("lvals")),
                        e.foreach(
                            e.v("agg"),
                            "fa",
                            ret_m(e, cv_of(e, _code_of(e, e.v("out")), e.v("fa"))),
                        ),
                        e.mb.panic(e.s("llvm: an empty composite has no value")),
                    ),
                ),
            ),
            e.if_only(e.not_(_lv_is_mem(e, e.v("lv"))), ret_m(e, a(e, "cv"))),
            e.let("out", _insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, a(e, "cv"))),
            e.let("r", _fresh(e, a(e, "mod"))),
            push(
                e,
                e.v("out"),
                _load_inst(e, loc(e), e.v("r"), _lv_ty(e, e.v("lv")), _lv_mem(e, e.v("lv"))),
            ),
            e.ret(
                cv_of(
                    e,
                    _code_of(e, e.v("out")),
                    _lval_new(e, _lv_ty(e, e.v("lv")), e.v("r")),
                )
            ),
        ),
    )
    # A composite of component code values made by a composite binding's use holds its parts as they were read (an
    # owned part's reference): settled, each is cast to its component type (an owned reference moves out of its
    # binding) and settled in turn, so the composite materializes from llvm values.
    # A parameter's slot (the stored argument at `ptr`): a composite whose components drop gets a slot per component,
    # a gep pushed on `out` (the prologue) for each, recursively.
    fn_impl(
        e,
        x,
        "h_param_slot",
        body(
            e,
            e.let("pparts", e.list_new(lt(e, "lparam"))),
            e.if_only(
                and_b(
                    e,
                    has(e, xx(e), a(e, "ty"), "ltuple"),
                    e.fld(lookup(e, xx(e), a(e, "ty"), drop_i(e)), "is_some"),
                ),
                e.seq(
                    count_let(e, "ppi"),
                    e.foreach(
                        acc(e, xx(e), a(e, "ty"), "ltuple", "elems"),
                        "pet",
                        e.seq(
                            e.let("pr", _fresh(e, a(e, "mod"))),
                            push(
                                e,
                                a(e, "out"),
                                _inst(
                                    e,
                                    loc(e),
                                    "gep",
                                    e.p("res", _lval_new(e, mk(e, "lt_ptr", e.p("pointee", e.v("pet"))), e.v("pr"))),
                                    e.p("base", a(e, "ty")),
                                    e.p("ptr", a(e, "ptr")),
                                    e.p(
                                        "idx",
                                        e.list_new(
                                            lt(e, "lval"),
                                            _lval_new(e, _int_ty(e, "i32"), e.dstr("0")),
                                            _lval_new(e, _int_ty(e, "i32"), to_str(e, e.fld(e.v("ppi"), "v"))),
                                        ),
                                    ),
                                ),
                            ),
                            push(
                                e,
                                e.v("pparts"),
                                hf_rec(
                                    e,
                                    "h_param_slot",
                                    e.p("xx", xx(e)),
                                    e.p("loc", loc(e)),
                                    e.p("mod", a(e, "mod")),
                                    e.p("ty", e.v("pet")),
                                    e.p("ptr", e.v("pr")),
                                    e.p("out", a(e, "out")),
                                ),
                            ),
                            e.incr(e.fld(e.v("ppi"), "v")),
                        ),
                    ),
                ),
            ),
            e.ret(mk(e, "lparam", e.p("ty", a(e, "ty")), e.p("ptr", a(e, "ptr")), e.p("parts", e.v("pparts")))),
        ),
    )
    # `h_param_plain`: a parameter's slots bound plainly as the type `ty` (the composite, not the borrow type of the
    # slot): a leaf slot as itself, a composite's parts each so (a borrowed composite parameter: nothing of the
    # caller's is owned here).
    fn_impl(
        e,
        x,
        "h_param_plain",
        body(
            e,
            e.let("pps", e.call_m(a(e, "slot"), "parts", e.tup())),
            e.if_only(
                e.eq(e.fld(e.v("pps"), "len"), e.int_of(0)),
                e.ret(
                    e.mb.as_(
                        mk(
                            e,
                            "lbinding",
                            e.p("ty", a(e, "ty")),
                            e.p("ptr", e.call_m(a(e, "slot"), "ptr", e.tup())),
                        ),
                        e.mb.eval_binding(),
                    )
                ),
            ),
            e.let("ibs", e.list_new(e.mb.eval_binding())),
            e.foreach(
                e.v("pps"),
                "ipp",
                push(
                    e,
                    e.v("ibs"),
                    hf_rec(
                        e,
                        "h_param_plain",
                        e.p("xx", xx(e)),
                        e.p("slot", e.v("ipp")),
                        e.p("ty", e.call_m(e.v("ipp"), "ty", e.tup())),
                    ),
                ),
            ),
            e.ret(
                e.mb.as_(
                    mk(
                        e,
                        "lcbinding",
                        e.p("ty", a(e, "ty")),
                        e.p("parts", e.v("ibs")),
                        e.p("place", e.call_m(a(e, "slot"), "ptr", e.tup())),
                    ),
                    e.mb.eval_binding(),
                )
            ),
        ),
    )
    # `h_view`: a composite's view (values.atz's `view_i`): its owned parts read as owner-typed values, nothing moved.
    fn_impl(
        e,
        x,
        "h_view",
        target_mb.view_body(
            e,
            lambda cv: _is_llvm(e, xx(e), cv),
            lambda cv: _lval_of(e, cv),
            lambda v: _lv_ty(e, v),
            lambda ty_, parts, comps: _lval_comps_at(e, ty_, parts, e.call_m(comps, "place", e.tup())),
            lambda comps: _comps_parts(e, comps),
        ),
    )
    fn_impl(
        e,
        x,
        "h_settle",
        target_mb.settle_body(
            e,
            lambda cv: _is_llvm(e, xx(e), cv),
            lambda cv: _lval_of(e, cv),
            lambda v: _lv_ty(e, v),
            lambda ty_, parts, comps: _lval_comps_at(e, ty_, parts, e.call_m(comps, "place", e.tup())),
            lambda comps: _comps_parts(e, comps),
            "ltuple",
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
            _frame_refuse(e, a(e, "ty")),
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
            e.let("sl", _lval_of(e, a(e, "self"))),
            # The assigned value's errors and the target's together.
            e.let("__ec", e.call(errs_fn(e, "collector"), e.tup())),
            e.let("v__r", as_er(e, _operand(e, xx(e), loc(e), a(e, "mod"), a(e, "ty"), a(e, "value")), cve_t(e))),
            e.call(errs_fn(e, "add"), e.tup(e.v("__ec"), e.v("v__r"))),
            e.if_only(
                e.not_(_lv_is_mem(e, e.v("sl"))),
                e.call(
                    errs_fn(e, "add"),
                    e.tup(
                        e.v("__ec"),
                        err_cve(
                            e,
                            loc(e),
                            e.cat(
                                e.s("value is not assignable: not a place but "),
                                e.match_of(
                                    e.call_m(e.v("sl"), "source", e.tup()),
                                    "__ss",
                                    None,
                                    e.p("mem", e.dstr("memory")),
                                    e.p("ssa", e.dstr("a register")),
                                    e.p("comps", e.dstr("a composite of parts")),
                                    e.p("slot", e.dstr("a part being bound")),
                                ),
                                e.s(" of "),
                                ty_desc(e, _lv_ty(e, e.v("sl"))),
                            ),
                        ),
                    ),
                ),
            ),
            fail_if_any(e, e.v("__ec")),
            e.let("v", must_ok(e, e.v("v__r"))),
            e.let("out", _insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, a(e, "self"))),
            append_code(e, e.v("out"), cve_code(e, e.v("v"))),
            push(
                e,
                e.v("out"),
                _store_inst(e, loc(e), _lval_of(e, e.v("v")), _lv_mem(e, e.v("sl"))),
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
            e.let("r", _fresh(e, a(e, "mod"))),
            e.let("fl", has(e, xx(e), a(e, "ty"), "lfloat")),
            _float_strict_check(e, a(e, "ty"), a(e, "op")),
            e.if_else(
                and_b(e, e.v("fl"), _mod_strict(e)),
                push(
                    e,
                    e.v("out"),
                    _fpc_inst(
                        e,
                        e.cat(a(e, "op"), e.s("."), _fp_sfx(e, a(e, "ty"))),
                        a(e, "res"),
                        [_lval_of(e, e.v("a2")), _lval_of(e, e.v("b2"))],
                        _fp_meta(e, FP_ROUND, FP_EXCEPT),
                    ),
                ),
                push(
                    e,
                    e.v("out"),
                    _inst(
                        e,
                        loc(e),
                        "binop",
                        e.p("res", _lval_new(e, a(e, "res"), e.v("r"))),
                        e.p("op", a(e, "op")),
                        e.p("a", _lval_of(e, e.v("a2"))),
                        e.p("b", _lval_of(e, e.v("b2"))),
                    ),
                ),
            ),
            e.ret(cv_of(e, _code_of(e, e.v("out")), _lval_new(e, a(e, "res"), e.v("r")))),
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
            e.let("r", _fresh(e, a(e, "mod"))),
            e.let("fl", has(e, xx(e), a(e, "ty"), "lfloat")),
            # `op` is the predicate: of `icmp` for ints, of `fcmp` (or the constrained fcmp) for floats.
            e.if_else(
                and_b(e, e.v("fl"), _mod_strict(e)),
                push(
                    e,
                    e.v("out"),
                    _fpc_inst(
                        e,
                        e.cat(e.s("fcmp."), _fp_sfx(e, a(e, "ty"))),
                        _int_ty(e, "i1"),
                        [_lval_of(e, e.v("a2")), _lval_of(e, e.v("b2"))],
                        _fp_meta(e, e.cat(e.s('!"'), a(e, "op"), e.s('"')), FP_EXCEPT),
                    ),
                ),
                push(
                    e,
                    e.v("out"),
                    _inst(
                        e,
                        loc(e),
                        "cmp",
                        e.p("res", _lval_new(e, _int_ty(e, "i1"), e.v("r"))),
                        e.p("op", e.cat(e.if_else(e.v("fl"), e.dstr("fcmp "), e.dstr("icmp ")), a(e, "op"))),
                        e.p("a", _lval_of(e, e.v("a2"))),
                        e.p("b", _lval_of(e, e.v("b2"))),
                    ),
                ),
            ),
            e.ret(cv_of(e, _code_of(e, e.v("out")), _lval_new(e, _int_ty(e, "i1"), e.v("r")))),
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
            e.let("r", _fresh(e, a(e, "mod"))),
            push(
                e,
                e.v("out"),
                _inst(
                    e,
                    loc(e),
                    "unop",
                    e.p("res", _lval_new(e, a(e, "ty"), e.v("r"))),
                    e.p("op", a(e, "op")),
                    e.p("a", _lval_of(e, e.v("a2"))),
                ),
            ),
            e.ret(cv_of(e, _code_of(e, e.v("out")), _lval_new(e, a(e, "ty"), e.v("r")))),
        ),
    )
    # `h_bind_parts`: the binding of a composite whose components drop (lt_tuple's bind): one slot (`place`, a fresh
    # one, or the slot the composite is stored at already when it is itself a part being bound), each component cast
    # to its type, stored at its place within the slot and bound there through its type's bind aspect (which adopts
    # the slot: h_store_new), so an owned component tracks its own moves and the whole has an address.
    fn_impl(
        e,
        x,
        "h_bind_parts",
        body(
            e,
            e.let("blv", _lval_of(e, a(e, "cv"))),
            e.let("belems", acc(e, xx(e), a(e, "ty"), "ltuple", "elems")),
            e.let(
                "bstored",
                e.match_of(
                    e.call_m(e.v("blv"), "source", e.tup()),
                    "__bs",
                    e.opt_none(str_(e)),
                    e.p("slot", e.opt_some(str_(e), e.v("__bs"))),
                ),
            ),
            e.let(
                "bplace",
                e.match_of(
                    e.v("bstored"),
                    "__bp",
                    None,
                    e.p("none", e.call_m(a(e, "mod"), "slot", a(e, "ty"))),
                    e.p("some", e.v("__bp")),
                ),
            ),
            e.let("out", _insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, a(e, "cv"))),
            e.let("bqs", e.list_new(cve_t(e))),
            e.if_only(
                e.not_(e.fld(e.v("bstored"), "is_some")),
                e.seq(
                    *_component_cvs(e, loc(e), a(e, "mod"), a(e, "ty"), e.v("belems"), e.v("blv")),
                    e.foreach(e.v("qcs"), "__bq", push(e, e.v("bqs"), e.v("__bq"))),
                ),
            ),
            e.let("bbinds", e.list_new(e.mb.eval_binding())),
            count_let(e, "bi"),
            e.foreach(
                e.v("belems"),
                "bet",
                e.seq(
                    e.let("bpr", _fresh(e, a(e, "mod"))),
                    push(
                        e,
                        e.v("out"),
                        _inst(
                            e,
                            loc(e),
                            "gep",
                            e.p("res", _lval_new(e, mk(e, "lt_ptr", e.p("pointee", e.v("bet"))), e.v("bpr"))),
                            e.p("base", a(e, "ty")),
                            e.p("ptr", e.v("bplace")),
                            e.p(
                                "idx",
                                e.list_new(
                                    lt(e, "lval"),
                                    _lval_new(e, _int_ty(e, "i32"), e.dstr("0")),
                                    _lval_new(e, _int_ty(e, "i32"), to_str(e, e.fld(e.v("bi"), "v"))),
                                ),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.not_(e.fld(e.v("bstored"), "is_some")),
                        e.seq(
                            e.let(
                                "bsc",
                                must_ok(
                                    e,
                                    cast_value(
                                        e,
                                        xx(e),
                                        loc(e),
                                        e.v("bet"),
                                        e.call_m(e.v("bqs"), "get", e.fld(e.v("bi"), "v")),
                                    ),
                                ),
                            ),
                            # the part's place takes the converted value whole (what the conversion made it hold
                            # ends: the part binding bound over the place holds its own)
                            *target_mb.taken_whole(e, e.v("bsc"), lambda errs: target_mb.fail_errs(e, errs)),
                            e.let("bsv", target_mb.ssa(e, xx(e), loc(e), a(e, "mod"), e.v("bsc"))),
                            append_code(e, e.v("out"), cve_code(e, e.v("bsv"))),
                            push(e, e.v("out"), _store_inst(e, loc(e), _lval_of(e, e.v("bsv")), e.v("bpr"))),
                        ),
                    ),
                    e.let("bub", lookup(e, xx(e), e.v("bet"), e.mb.eval_aspect_bind())),
                    e.if_only(
                        e.not_(e.fld(e.v("bub"), "is_some")),
                        fail_err(
                            e,
                            loc(e),
                            e.cat(e.s("composite component "), ty_desc(e, e.v("bet")), e.s(" cannot be bound")),
                        ),
                    ),
                    e.let(
                        "bbr",
                        must_ok(
                            e,
                            bim(
                                e,
                                e.mb.eval_aspect_bind(),
                                "bind",
                                e.fld(e.v("bub"), "value"),
                                e.rec(
                                    e.p("xx", xx(e)),
                                    e.p("loc", loc(e)),
                                    e.p("cv", cv_of(e, code_none(e, loc(e)), _lval_slot(e, e.v("bet"), e.v("bpr")))),
                                ),
                            ),
                        ),
                    ),
                    append_code(e, e.v("out"), e.fld(e.v("bbr"), "code")),
                    push(e, e.v("bbinds"), e.fld(e.v("bbr"), "binding")),
                    e.incr(e.fld(e.v("bi"), "v")),
                ),
            ),
            e.ret(
                e.call(
                    e.mb.eval_bind_result(),
                    e.rec(
                        e.p("code", _code_of(e, e.v("out"))),
                        e.p(
                            "binding",
                            mk(
                                e,
                                "lcbinding",
                                e.p("ty", a(e, "ty")),
                                e.p("parts", e.v("bbinds")),
                                e.p("place", e.v("bplace")),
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
        "h_store_new",
        body(
            e,
            # a composite binding's part is stored at its slot already: its binding is that slot
            e.match_of(
                e.call_m(_lval_of(e, a(e, "cv")), "source", e.tup()),
                "__sn",
                e.seq(),
                e.p(
                    "slot",
                    ret_m(e, cv_of(e, cve_code(e, a(e, "cv")), _lval_mem(e, cve_type(e, a(e, "cv")), e.v("__sn")))),
                ),
            ),
            e.let("v", target_mb.ssa(e, xx(e), loc(e), a(e, "mod"), a(e, "cv"))),
            e.let("ty", cve_type(e, e.v("v"))),
            e.let("s", e.call_m(a(e, "mod"), "slot", e.v("ty"))),
            e.let("out", _insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, e.v("v"))),
            push(e, e.v("out"), _store_inst(e, loc(e), _lval_of(e, e.v("v")), e.v("s"))),
            e.ret(cv_of(e, _code_of(e, e.v("out")), _lval_mem(e, e.v("ty"), e.v("s")))),
        ),
    )
    _composite_impls(e, x)
    _union_impls(e, x)
    _float_lit_fn(e, x)
    _llvm_str_fn(e, x)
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
            e.let("r", _fresh(e, a(e, "mod"))),
            e.let("from", cve_type(e, e.v("a0"))),
            _float_strict_check(e, e.v("from"), a(e, "op")),
            _float_strict_check(e, a(e, "to"), a(e, "op")),
            e.if_else(
                and_b(
                    e,
                    or_b(e, has(e, xx(e), e.v("from"), "lfloat"), has(e, xx(e), a(e, "to"), "lfloat")),
                    _mod_strict(e),
                ),
                push(
                    e,
                    e.v("out"),
                    _fpc_inst(
                        e,
                        e.cat(a(e, "op"), e.s("."), _fp_sfx(e, a(e, "to")), e.s("."), _fp_sfx(e, e.v("from"))),
                        a(e, "to"),
                        [_lval_of(e, e.v("a0"))],
                        # Widening and float-to-int conversions take no rounding mode.
                        e.if_else(
                            or_b(
                                e,
                                e.eq(a(e, "op"), e.s("fpext")),
                                or_b(e, e.eq(a(e, "op"), e.s("fptosi")), e.eq(a(e, "op"), e.s("fptoui"))),
                            ),
                            _fp_meta(e, FP_EXCEPT),
                            _fp_meta(e, FP_ROUND, FP_EXCEPT),
                        ),
                    ),
                ),
                push(
                    e,
                    e.v("out"),
                    _inst(
                        e,
                        loc(e),
                        "conv",
                        e.p("res", _lval_new(e, a(e, "to"), e.v("r"))),
                        e.p("op", a(e, "op")),
                        e.p("a", _lval_of(e, e.v("a0"))),
                        e.p("to", a(e, "to")),
                    ),
                ),
            ),
            e.ret(cv_of(e, _code_of(e, e.v("out")), _lval_new(e, a(e, "to"), e.v("r")))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_gep",
        body(
            e,
            e.let("out", _insts_new(e)),
            e.let("r", _fresh(e, a(e, "mod"))),
            push(
                e,
                e.v("out"),
                _inst(
                    e,
                    loc(e),
                    "gep",
                    e.p("res", _lval_new(e, mk(e, "lt_ptr", e.p("pointee", a(e, "base"))), e.v("r"))),
                    e.p("base", a(e, "base")),
                    e.p("ptr", a(e, "ptr")),
                    e.p("idx", a(e, "idx")),
                ),
            ),
            e.ret(
                cv_of(
                    e,
                    _code_of(e, e.v("out")),
                    _lval_new(e, mk(e, "lt_ptr", e.p("pointee", a(e, "base"))), e.v("r")),
                )
            ),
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
                    _lval_new(e, a(e, "ty"), _lv_ref(e, _lval_of(e, e.v("m")))),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_literal",
        body(
            e,
            e.ret(cv_of(e, code_none(e, loc(e)), _lval_new(e, a(e, "ty"), a(e, "ref")))),
        ),
    )
    fn_impl(
        e,
        x,
        "h_gep_field",
        body(
            e,
            e.let("ff", _field_find(e, acc(e, xx(e), a(e, "st"), "lstruct", "fields"), a(e, "key"))),
            e.if_only(
                e.not_(e.fld(e.v("ff"), "is_some")),
                ret_m(
                    e,
                    hf_rec(
                        e,
                        "h_gep_tail",
                        e.p("xx", xx(e)),
                        e.p("loc", loc(e)),
                        e.p("mod", a(e, "mod")),
                        e.p("st", a(e, "st")),
                        e.p("ptr", a(e, "ptr")),
                        e.p("key", a(e, "key")),
                    ),
                ),
            ),
            e.let("tailo", acc(e, xx(e), a(e, "st"), "lstruct", "tail")),
            e.if_only(
                and_b(
                    e,
                    e.fld(e.v("tailo"), "is_some"),
                    or_b(
                        e,
                        e.eq(
                            a(e, "key"),
                            e.call_m(e.fld(e.v("tailo"), "value"), "next", e.tup()),
                        ),
                        e.fld(
                            hf_rec(
                                e,
                                "h_tail_view",
                                e.p("tail", e.fld(e.v("tailo"), "value")),
                                e.p("key", a(e, "key")),
                            ),
                            "is_some",
                        ),
                    ),
                ),
                fail_err(
                    e,
                    loc(e),
                    e.cat(
                        e.s("struct field "),
                        key_str(e, a(e, "key")),
                        e.s(" is ambiguous with the struct tail"),
                    ),
                ),
            ),
            e.let("i32", _int_ty(e, "i32")),
            e.let(
                "g",
                hf_rec(
                    e,
                    "h_gep",
                    e.p("loc", loc(e)),
                    e.p("mod", a(e, "mod")),
                    e.p("base", a(e, "st")),
                    e.p("ptr", a(e, "ptr")),
                    e.p(
                        "idx",
                        e.list_new(
                            lt(e, "lval"),
                            _lval_new(e, e.v("i32"), e.s("0")),
                            _lval_new(e, e.v("i32"), to_str(e, e.fld(e.v("ff"), "value", "at"))),
                        ),
                    ),
                ),
            ),
            e.let("r", _lv_ref(e, _lval_of(e, e.v("g")))),
            e.ret(
                cv_of(
                    e,
                    cve_code(e, e.v("g")),
                    _lval_mem(e, e.call_m(e.fld(e.v("ff"), "value", "m"), "ty", e.tup()), e.v("r")),
                )
            ),
        ),
    )
    fn_impl(
        e,
        x,
        "h_gep_index",
        body(
            e,
            # the key as a gep index: an integer ssa value
            e.let("k0", must_ok(e, target_mb.read_ref(e, a(e, "key")))),
            e.let(
                "k",
                e.if_else(
                    _is_llvm(e, xx(e), e.v("k0")),
                    target_mb.ssa(e, xx(e), loc(e), a(e, "mod"), e.v("k0")),
                    must_ok(e, cast_value(e, xx(e), loc(e), _int_ty(e, "i32"), e.v("k0"))),
                ),
            ),
            e.if_only(
                e.not_(has(e, xx(e), cve_type(e, e.v("k")), "lint")),
                fail_err(e, loc(e), "index must be an integer"),
            ),
            e.ret(e.v("k")),
        ),
    )
    fn_impl(
        e,
        x,
        "h_tail_view",
        body(
            e,
            e.let("vf", _field_find(e, e.call_m(a(e, "tail"), "views", e.tup()), a(e, "key"))),
            e.if_only(
                e.fld(e.v("vf"), "is_some"),
                ret_m(e, e.option_type_lowered_some(e.call_m(e.fld(e.v("vf"), "value", "m"), "ty", e.tup()))),
            ),
            e.ret(e.option_type_lowered_none()),
        ),
    )
    fn_impl(
        e,
        x,
        "h_gep_tail",
        body(
            e,
            e.let("tailo", acc(e, xx(e), a(e, "st"), "lstruct", "tail")),
            e.if_only(
                e.not_(e.fld(e.v("tailo"), "is_some")),
                fail_err(e, loc(e), e.cat(e.s("no struct field "), key_str(e, a(e, "key")))),
            ),
            e.let("tl", e.fld(e.v("tailo"), "value")),
            e.let("out", _insts_new(e)),
            e.let("i64", _int_ty(e, "i64")),
            e.if_only(
                e.not_(e.eq(a(e, "key"), e.call_m(e.v("tl"), "next", e.tup()))),
                e.seq(
                    e.let(
                        "vo",
                        hf_rec(
                            e,
                            "h_tail_view",
                            e.p("tail", e.v("tl")),
                            e.p("key", a(e, "key")),
                        ),
                    ),
                    e.if_only(
                        e.not_(e.fld(e.v("vo"), "is_some")),
                        fail_err(
                            e,
                            loc(e),
                            e.cat(e.s("no struct field or tail view "), key_str(e, a(e, "key"))),
                        ),
                    ),
                    e.let("rv", _fresh(e, a(e, "mod"))),
                    push(
                        e,
                        e.v("out"),
                        _inst(
                            e,
                            loc(e),
                            "gep",
                            e.p(
                                "res",
                                _lval_new(e, mk(e, "lt_ptr", e.p("pointee", e.fld(e.v("vo"), "value"))), e.v("rv")),
                            ),
                            e.p("base", a(e, "st")),
                            e.p("ptr", a(e, "ptr")),
                            e.p(
                                "idx",
                                e.list_new(lt(e, "lval"), _lval_new(e, e.v("i64"), e.s("1"))),
                            ),
                        ),
                    ),
                    ret_m(
                        e,
                        cv_of(
                            e,
                            _code_of(e, e.v("out")),
                            _lval_new(
                                e,
                                mk(
                                    e,
                                    "lt_ptr",
                                    e.p("pointee", e.fld(e.v("vo"), "value")),
                                ),
                                e.v("rv"),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("after", e.call_m(e.v("tl"), "after", e.tup())),
            e.let("fi", _field_find(e, acc(e, xx(e), a(e, "st"), "lstruct", "fields"), e.v("after"))),
            e.if_only(
                e.not_(e.fld(e.v("fi"), "is_some")),
                fail_err(e, loc(e), e.cat(e.s("struct tail: no field "), key_str(e, e.v("after")))),
            ),
            e.let("aty", e.call_m(e.fld(e.v("fi"), "value", "m"), "ty", e.tup())),
            e.let("i32", _int_ty(e, "i32")),
            e.let("ra", _fresh(e, a(e, "mod"))),
            push(
                e,
                e.v("out"),
                _inst(
                    e,
                    loc(e),
                    "gep",
                    e.p("res", _lval_new(e, mk(e, "lt_ptr", e.p("pointee", e.v("aty"))), e.v("ra"))),
                    e.p("base", a(e, "st")),
                    e.p("ptr", a(e, "ptr")),
                    e.p(
                        "idx",
                        e.list_new(
                            lt(e, "lval"),
                            _lval_new(e, e.v("i32"), e.s("0")),
                            _lval_new(e, e.v("i32"), to_str(e, e.fld(e.v("fi"), "value", "at"))),
                        ),
                    ),
                ),
            ),
            e.let("re", _fresh(e, a(e, "mod"))),
            push(
                e,
                e.v("out"),
                _inst(
                    e,
                    loc(e),
                    "gep",
                    e.p("res", _lval_new(e, mk(e, "lt_ptr", e.p("pointee", e.v("aty"))), e.v("re"))),
                    e.p("base", e.v("aty")),
                    e.p("ptr", e.v("ra")),
                    e.p(
                        "idx",
                        e.list_new(lt(e, "lval"), _lval_new(e, e.v("i64"), e.s("1"))),
                    ),
                ),
            ),
            e.let(
                "cur",
                e.rec(
                    e.p("ty", e.option_type_lowered_some(a(e, "st"))),
                    e.p("ptr", a(e, "ptr")),
                ),
            ),
            e.foreach(
                e.call_m(e.v("tl"), "len", e.tup()),
                "seg0",
                e.seq(
                    e.let("seg", e.v("seg0")),
                    e.if_only(
                        e.not_(has(e, xx(e), e.fld(e.v("cur"), "ty", "value"), "lstruct")),
                        fail_err(
                            e,
                            loc(e),
                            e.cat(
                                e.s("struct tail length path: not a struct at "),
                                key_str(e, e.v("seg")),
                            ),
                        ),
                    ),
                    e.let(
                        "g",
                        hf_rec(
                            e,
                            "h_gep_field",
                            e.p("xx", xx(e)),
                            e.p("loc", loc(e)),
                            e.p("mod", a(e, "mod")),
                            e.p("st", e.fld(e.v("cur"), "ty", "value")),
                            e.p("ptr", e.fld(e.v("cur"), "ptr")),
                            e.p("key", e.v("seg")),
                        ),
                    ),
                    append_code(e, e.v("out"), cve_code(e, e.v("g"))),
                    e.let("gl", _lval_of(e, e.v("g"))),
                    e.mb.set(
                        e.fld(e.v("cur"), "ty"),
                        e.option_type_lowered_some(_lv_ty(e, e.v("gl"))),
                    ),
                    e.mb.set(e.fld(e.v("cur"), "ptr"), _lv_mem(e, e.v("gl"))),
                ),
            ),
            e.let("lty", e.fld(e.v("cur"), "ty", "value")),
            e.if_only(
                e.not_(has(e, xx(e), e.v("lty"), "lint")),
                fail_err(e, loc(e), "struct tail length must be an integer field"),
            ),
            e.let("rl", _fresh(e, a(e, "mod"))),
            push(
                e,
                e.v("out"),
                _load_inst(e, loc(e), e.v("rl"), e.v("lty"), e.fld(e.v("cur"), "ptr")),
            ),
            e.let("len", e.rec(e.p("ref", e.v("rl")))),
            e.if_only(
                e.mb.operator_lt(acc(e, xx(e), e.v("lty"), "lint", "bits"), num(e, 64)),
                e.seq(
                    e.let("rz", _fresh(e, a(e, "mod"))),
                    push(
                        e,
                        e.v("out"),
                        _inst(
                            e,
                            loc(e),
                            "conv",
                            e.p("res", _lval_new(e, e.v("i64"), e.v("rz"))),
                            e.p("op", e.s("zext")),
                            e.p("a", _lval_new(e, e.v("lty"), e.v("rl"))),
                            e.p("to", e.v("i64")),
                        ),
                    ),
                    e.mb.set(e.fld(e.v("len"), "ref"), e.v("rz")),
                ),
            ),
            e.let("pi", _fresh(e, a(e, "mod"))),
            push(
                e,
                e.v("out"),
                _inst(
                    e,
                    loc(e),
                    "conv",
                    e.p("res", _lval_new(e, e.v("i64"), e.v("pi"))),
                    e.p("op", e.s("ptrtoint")),
                    e.p(
                        "a",
                        _lval_new(e, mk(e, "lt_ptr", e.p("pointee", a(e, "st"))), a(e, "ptr")),
                    ),
                    e.p("to", e.v("i64")),
                ),
            ),
            e.let("ei", _fresh(e, a(e, "mod"))),
            push(
                e,
                e.v("out"),
                _inst(
                    e,
                    loc(e),
                    "conv",
                    e.p("res", _lval_new(e, e.v("i64"), e.v("ei"))),
                    e.p("op", e.s("ptrtoint")),
                    e.p(
                        "a",
                        _lval_new(e, mk(e, "lt_ptr", e.p("pointee", e.v("aty"))), e.v("re")),
                    ),
                    e.p("to", e.v("i64")),
                ),
            ),
            e.let("align", e.call_m(e.v("tl"), "align", e.tup())),
            e.let("off", _fresh(e, a(e, "mod"))),
            _inst_binop_i64(e, loc(e), "off", "sub", e.v("ei"), e.v("pi")),
            e.let("tot", _fresh(e, a(e, "mod"))),
            _inst_binop_i64(e, loc(e), "tot", "add", e.v("off"), e.fld(e.v("len"), "ref")),
            e.let("up", _fresh(e, a(e, "mod"))),
            _inst_binop_i64(
                e,
                loc(e),
                "up",
                "add",
                e.v("tot"),
                to_str(e, e.mb.operator_sub(e.v("align"), e.int_of(1))),
            ),
            e.let("al", _fresh(e, a(e, "mod"))),
            _inst_binop_i64(
                e,
                loc(e),
                "al",
                "and",
                e.v("up"),
                to_str(e, e.mb.operator_sub(e.int_of(0), e.v("align"))),
            ),
            e.let("nx", _fresh(e, a(e, "mod"))),
            push(
                e,
                e.v("out"),
                _inst(
                    e,
                    loc(e),
                    "gep",
                    e.p("res", _lval_new(e, mk(e, "lt_ptr", e.p("pointee", _int_ty(e, "i8"))), e.v("nx"))),
                    e.p("base", _int_ty(e, "i8")),
                    e.p("ptr", a(e, "ptr")),
                    e.p(
                        "idx",
                        e.list_new(lt(e, "lval"), _lval_new(e, e.v("i64"), e.v("al"))),
                    ),
                ),
            ),
            e.ret(
                cv_of(
                    e,
                    _code_of(e, e.v("out")),
                    _lval_new(e, mk(e, "lt_ptr", e.p("pointee", a(e, "st"))), e.v("nx")),
                )
            ),
        ),
    )
    # `h_float(fmt)`: the float type of the format `fmt` (`_fmt_t`)
    _fn_def(e, x, "c_float", _fmt_t(e), ty(e))
    fn_impl(e, x, "c_float", body(e, e.ret(mk(e, "lt_float", e.p("fmt", e.v("arg"))))))
    _fn_def(e, x, "c_ptr", ty(e), ty(e))
    fn_impl(e, x, "c_ptr", body(e, e.ret(mk(e, "lt_ptr", e.p("pointee", e.v("arg"))))))
    # `h_extern_t{name, ty, libs, attrs, meta}`: the type of the extern function `name` of the function type `ty`,
    # linked with `libs`, its declaration carrying the further IR attributes `attrs` (` "key"="value"` each), a use of
    # it adding the metadata `meta` to the module (an architecture extension's import); its empty value is the callable
    # extern (`extern_fn` lowers it).
    _fn_def(
        e,
        x,
        "c_extern_t",
        e.rec(
            e.p("name", str_(e)),
            e.p("ty", ty(e)),
            e.p("libs", e.list_type(str_(e))),
            e.p("attrs", str_(e)),
            e.p("meta", e.list_type(e.fld(e.v("meta"), "other_t"))),
        ),
        ty(e),
    )
    fn_impl(
        e,
        x,
        "c_extern_t",
        body(
            e,
            e.ret(
                mk(
                    e,
                    "lt_extern",
                    e.p("name", a(e, "name")),
                    e.p("base", a(e, "ty")),
                    e.p("libs", a(e, "libs")),
                    e.p("attrs", a(e, "attrs")),
                    e.p("meta", a(e, "meta")),
                )
            ),
        ),
    )
    _fn_def(e, x, "c_array", e.rec(e.p("elem", ty(e)), e.p("count", int_t(e))), ty(e))
    fn_impl(
        e,
        x,
        "c_array",
        body(
            e,
            e.ret(mk(e, "lt_arr", e.p("elem", a(e, "elem")), e.p("count", a(e, "count")))),
        ),
    )
    _fn_def(e, x, "c_field", e.rec(e.p("key", e.mb.types_constkey()), e.p("ty", ty(e))), t(e, "lfield"))
    fn_impl(
        e,
        x,
        "c_field",
        body(e, e.ret(mk(e, "lfield", e.p("key", a(e, "key")), e.p("ty", a(e, "ty"))))),
    )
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
                        lt(e, "ltname"),
                        mk(
                            e,
                            "ltname",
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
                e.call(e.mb.must_reinterpret(), e.tup(a(e, "rec"), lt(e, "lt_tuple"))),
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
    _fn_def(
        e,
        x,
        "c_struct",
        e.rec(e.p("name", str_(e)), e.p("fields", e.list_type(t(e, "lfield")))),
        ty(e),
    )
    fn_impl(
        e,
        x,
        "c_struct",
        body(
            e,
            e.ret(
                mk(
                    e,
                    "lt_struct",
                    e.p("name", target_mb.sym_of(e, a(e, "name"), target_mb.fresh_unique(e))),
                    e.p("fields", a(e, "fields")),
                    e.p("tail", e.opt_none(lt(e, "ltail"))),
                )
            ),
        ),
    )
    _fn_def(
        e,
        x,
        "c_tail",
        e.rec(
            e.p("views", e.list_type(t(e, "lfield"))),
            e.p("next", e.mb.types_constkey()),
            e.p("after", e.mb.types_constkey()),
            e.p("len", e.list_type(e.mb.types_constkey())),
            e.p("align", int_t(e)),
        ),
        t(e, "ltail"),
    )
    fn_impl(
        e,
        x,
        "c_tail",
        body(
            e,
            e.ret(
                mk(
                    e,
                    "ltail",
                    e.p("views", a(e, "views")),
                    e.p("next", a(e, "next")),
                    e.p("after", a(e, "after")),
                    e.p("len", a(e, "len")),
                    e.p("align", a(e, "align")),
                )
            ),
        ),
    )
    _fn_def(
        e,
        x,
        "c_struct_tail",
        e.rec(
            e.p("name", str_(e)),
            e.p("fields", e.list_type(t(e, "lfield"))),
            e.p("tail", t(e, "ltail")),
        ),
        ty(e),
    )
    fn_impl(
        e,
        x,
        "c_struct_tail",
        body(
            e,
            e.ret(
                mk(
                    e,
                    "lt_struct",
                    e.p("name", target_mb.sym_of(e, a(e, "name"), target_mb.fresh_unique(e))),
                    e.p("fields", a(e, "fields")),
                    e.p("tail", e.opt_some(lt(e, "ltail"), a(e, "tail"))),
                )
            ),
        ),
    )
    for varargs in [False, True]:
        name = "c_fn_varargs" if varargs else "c_fn"
        _fn_def(
            e,
            x,
            name,
            e.rec(e.p("params", e.list_type(ty(e))), e.p("ret", ty(e))),
            ty(e),
        )
        fn_impl(
            e,
            x,
            name,
            body(
                e,
                e.ret(
                    mk(
                        e,
                        "lt_fn",
                        e.p("params", a(e, "params")),
                        e.p("ret", a(e, "ret")),
                        e.p("varargs", e.b(varargs)),
                        e.p("throws", e.opt_none(ty(e))),
                    )
                ),
            ),
        )
    # `fn_throws{params, ret, throws}`: a function type that throws `throws` (see exc.py).
    _fn_def(
        e,
        x,
        "c_fn_throws",
        e.rec(e.p("params", e.list_type(ty(e))), e.p("ret", ty(e)), e.p("throws", ty(e))),
        ty(e),
    )
    fn_impl(
        e,
        x,
        "c_fn_throws",
        body(
            e,
            e.ret(
                mk(
                    e,
                    "lt_fn",
                    e.p("params", a(e, "params")),
                    e.p("ret", a(e, "ret")),
                    e.p("varargs", e.b(False)),
                    e.p("throws", e.opt_some(ty(e), a(e, "throws"))),
                )
            ),
        ),
    )
    _fn_def(e, x, "c_range", ty(e), e.mb.eval_value())
    _fn_def(
        e,
        x,
        "h_range_call",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("elem", ty(e)),
            e.p("cv", cve_t(e)),
        ),
        e.call(e.mb.types_eresult(), cve_t(e)),
    )
    fn_impl(
        e,
        x,
        "h_range_call",
        body(
            e,
            e.let(
                "a2",
                unwrap_cve_m(
                    e,
                    as_er(
                        e,
                        _operand(e, xx(e), loc(e), _xmod(e), a(e, "elem"), a(e, "cv")),
                        cve_t(e),
                    ),
                ),
            ),
            e.let(
                "under",
                e.call(e.lower_v("c_tuple"), e.list_new(ty(e), a(e, "elem"), a(e, "elem"), a(e, "elem"))),
            ),
            e.let(
                "rt",
                e.mb.as_(mk(e, "lrange_t", e.p("elem", a(e, "elem")), e.p("under", e.v("under"))), ty(e)),
            ),
            e.ret(
                const_eval_in(
                    e,
                    xx(e),
                    loc(e),
                    e.stage(
                        e.mb.as_(
                            e.tup(
                                e.mb.as_(e.n(0), e.lower(a(e, "elem"))),
                                graft(e, e.v("a2")),
                                e.mb.as_(e.n(0), e.lower(a(e, "elem"))),
                            ),
                            e.lower(e.v("rt")),
                        )
                    ),
                )
            ),
        ),
    )
    # Dependencies: a function or a zeroed global that a module gets only when code uses it. `func_dep` and
    # `alloc_dep` make callable const functions; a call defines the item in the current module on first use (by
    # name), then calls the function or yields the global's pointer. The definition travels in the const function.
    _fn_def(
        e,
        x,
        "h_funcdep_call",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("id", target_mb.unique_t(e)),
            e.p("name", str_(e)),
            e.p("sym", str_(e)),
            e.p("params", e.list_type(str_(e))),
            e.p("ty", ty(e)),
            e.p("strict", bool_t(e)),
            e.p("cell", t(e, "lcell")),
            e.p("sip", t(e, "lcell")),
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
                target_mb.fail_errs(e, e.call_m(a(e, "cell"), "errs", e.tup())),
            ),
            # the builder needs the dependency: its cell, once (the assembler reads the unit from it)
            e.call_m(e.v("mod"), "use_cell", e.rec(e.p("cell", a(e, "cell")), e.p("loc", loc(e)))),
            e.let("fref", e.cat(e.s("@"), a(e, "sym"))),
            e.let(
                "ref",
                cv_of(e, code_none(e, loc(e)), _lval_new(e, a(e, "ty"), e.v("fref"))),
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
            e.p("id", target_mb.unique_t(e)),
            e.p("name", str_(e)),
            e.p("ty", ty(e)),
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
                        e.p("ty", a(e, "ty")),
                    ),
                ),
            ),
            e.let("pty", mk(e, "lt_ptr", e.p("pointee", a(e, "ty")))),
            e.ret(cv_of(e, code_none(e, loc(e)), _lval_new(e, e.v("pty"), e.v("ref")))),
        ),
    )
    # Constant data as a dependency: `data_dep({name, elem, values})` (an array of integers of the element type)
    # defines a constant global on first use and yields its pointer.
    _fn_def(
        e,
        x,
        "h_datadep_call",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("id", target_mb.unique_t(e)),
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
            e.if_only(
                e.not_(has(e, xx(e), a(e, "elem"), "lint")),
                fail_err(
                    e,
                    loc(e),
                    e.cat(
                        e.s("llvm data_dep elem must be an integer type, not "),
                        ty_desc(e, a(e, "elem")),
                    ),
                ),
            ),
            e.let("min", acc(e, xx(e), a(e, "elem"), "lint", "min")),
            e.let("max", acc(e, xx(e), a(e, "elem"), "lint", "max")),
            e.let("eir", e.call_m(e.v("mod"), "ir", a(e, "elem"))),
            e.let("parts", e.list_new(str_(e))),
            # every out-of-range value is reported
            e.let("__dvc", e.call(errs_fn(e, "collector"), e.tup())),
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
                        e.call(
                            errs_fn(e, "add"),
                            e.tup(
                                e.v("__dvc"),
                                err_cve(
                                    e,
                                    loc(e),
                                    e.cat(
                                        e.s("llvm data_dep value "),
                                        to_str(e, e.v("v")),
                                        e.s(" is out of range for "),
                                        ty_desc(e, a(e, "elem")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    push(
                        e,
                        e.v("parts"),
                        e.cat(e.v("eir"), e.s(" "), to_str(e, e.v("v"))),
                    ),
                ),
            ),
            fail_if_any(e, e.v("__dvc")),
            count_let(e, "n"),
            count_loop(e, "n", a(e, "values")),
            e.let(
                "ref",
                e.call_m(
                    e.v("mod"),
                    "const_once",
                    e.rec(
                        e.p("id", a(e, "id")),
                        e.p("name", a(e, "name")),
                        e.p(
                            "ty",
                            mk(
                                e,
                                "lt_arr",
                                e.p("elem", a(e, "elem")),
                                e.p("count", e.fld(e.v("n"), "v")),
                            ),
                        ),
                        e.p(
                            "init",
                            e.cat(e.s("["), e.join(e.v("parts"), ", "), e.s("]")),
                        ),
                    ),
                ),
            ),
            e.ret(
                cv_of(
                    e,
                    code_none(e, loc(e)),
                    _lval_new(e, mk(e, "lt_ptr", e.p("pointee", a(e, "elem"))), e.v("ref")),
                )
            ),
        ),
    )
    # `cstr_dep({name, text})` (NUL-terminated UTF-8) defines a constant global on first use and yields
    # `(ptr(u8), int)`: its pointer and the text's byte length (the terminator excluded).
    _fn_def(
        e,
        x,
        "h_cstrdep_call",
        e.rec(
            e.p("xx", xx_t(e)),
            e.p("loc", loc_t(e)),
            e.p("id", target_mb.unique_t(e)),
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
            e.let("u8", _int_ty(e, "u8")),
            e.let("eir", e.call_m(e.v("mod"), "ir", e.v("u8"))),
            e.let("parts", e.list_new(str_(e))),
            e.foreach(
                e.call(e.mb.eval_str_utf8(), a(e, "text")),
                "b",
                push(
                    e,
                    e.v("parts"),
                    e.cat(
                        e.v("eir"),
                        e.s(" "),
                        to_str(
                            e,
                            e.mb.operator_and(e.mb.as_(e.v("b"), int_t(e)), e.int_of(255)),
                        ),
                    ),
                ),
            ),
            count_let(e, "n"),
            count_loop(e, "n", e.v("parts")),
            push(e, e.v("parts"), e.cat(e.v("eir"), e.s(" 0"))),
            e.let(
                "ref",
                e.call_m(
                    e.v("mod"),
                    "const_once",
                    e.rec(
                        e.p("id", a(e, "id")),
                        e.p("name", a(e, "name")),
                        e.p(
                            "ty",
                            mk(
                                e,
                                "lt_arr",
                                e.p("elem", e.v("u8")),
                                e.p(
                                    "count",
                                    e.mb.operator_add(e.fld(e.v("n"), "v"), e.int_of(1)),
                                ),
                            ),
                        ),
                        e.p(
                            "init",
                            e.cat(e.s("["), e.join(e.v("parts"), ", "), e.s("]")),
                        ),
                    ),
                ),
            ),
            e.let(
                "ptr",
                cv_of(
                    e,
                    code_none(e, loc(e)),
                    _lval_new(e, mk(e, "lt_ptr", e.p("pointee", e.v("u8"))), e.v("ref")),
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
    # The dependencies as callable types: their function values define them in the module on first use.
    target_mb.def_empty_binding(e, x, "lebinding", "llvm empty value binding")
    target_mb.dep_type(
        e,
        x,
        "lfdep",
        "llvm function dependency",
        [
            ("name", str_(e)),
            ("sym", str_(e)),
            ("params", e.list_type(str_(e))),
            ("ty", ty(e)),
            ("strict", bool_t(e)),
            ("cell", t(e, "lcell")),
            ("sip", t(e, "lcell")),
            ("fails", t(e, "lfails")),
        ],
        "h_funcdep_call",
        True,
        "lebinding",
        exception_type=im0(e, "lfn", "throws", asp(e, xx(e), in_(e, "ty"), "lfn")),
        # the module's record of failed dependencies is for the body's compile (`func_impl`), not a call
        uncalled=("fails",),
    )
    target_mb.dep_type(
        e,
        x,
        "ladep",
        "llvm allocation dependency",
        [("name", str_(e)), ("ty", ty(e))],
        "h_allocdep_call",
        False,
        "lebinding",
    )
    target_mb.dep_type(
        e,
        x,
        "lddep",
        "llvm data dependency",
        [("name", str_(e)), ("elem", ty(e)), ("values", e.list_type(int_t(e)))],
        "h_datadep_call",
        False,
        "lebinding",
    )
    target_mb.dep_type(
        e,
        x,
        "lcdep",
        "llvm text dependency",
        [("name", str_(e)), ("text", str_(e))],
        "h_cstrdep_call",
        False,
        "lebinding",
    )
    _fnptr_dep_fns(e, x)
    target_mb.dep_type(
        e,
        x,
        "lpdep",
        "llvm function pointer data dependency",
        [("name", str_(e)), ("elem", ty(e)), ("keys", e.list_type(t(e, "lfkey")))],
        "h_fnptrdep_call",
        False,
        "lebinding",
    )
    # The range constructor as a callable type: its function value makes the range of its argument.
    def_iface(e, x, "lrng_m", e.p("elem", ty(e)))
    def_obj(e, x, "lrng", "llvm range constructor", e.rec(e.p("elem", ty(e))))
    x.append(e.impl_interface(e.v("lrng"), t(e, "lrng_m"), e.p("elem", in_(e, "elem"))))
    self_type(
        e,
        x,
        "lrng",
        e.cat(e.s("range("), bim0(e, ty(e), "desc", in_(e, "elem")), e.s(") constructor")),
        e.aspect_dispatch(asp_id(e, "function"), asp_id(e, "bind")),
        target_mb.no_cast_from(e),
        target_mb.cast_from_panic(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "lrng_m"),
                    is_equal(
                        e,
                        xx(e),
                        in_(e, "elem"),
                        acc(e, xx(e), a(e, "other"), "lrng_m", "elem"),
                    ),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("lrng"),
            asp_iface(e, "function"),
            e.p(
                "call",
                body(
                    e,
                    e.ret(
                        hf_rec(
                            e,
                            "h_range_call",
                            e.p("xx", xx(e)),
                            e.p("loc", loc(e)),
                            e.p("elem", in_(e, "elem")),
                            e.p("cv", a(e, "argument")),
                        )
                    ),
                ),
            ),
            e.p("exception_type", e.option_type_lowered_none()),
        )
    )
    x.append(
        e.impl_interface(
            e.v("lrng"),
            e.mb.eval_aspect_bind(),
            e.p("bind", target_mb.bind_empty(e, "lebinding")),
        )
    )
    fn_impl(
        e,
        x,
        "c_range",
        body(e, e.ret(target_mb.lower_wrap(e, mk(e, "lrng", e.p("elem", e.v("arg")))))),
    )
    # `func_dep` and `func_dep_strict` (the function defined strict, see `lmod.func_at`).
    for name, strict in [("c_func_dep", False), ("c_func_dep_strict", True)]:
        _fn_def(
            e,
            x,
            name,
            e.rec(
                e.p("name", str_(e)),
                e.p("params", e.list_type(str_(e))),
                e.p("ty", ty(e)),
                e.p("body", e.mb.types_expr()),
                e.p("sip", t(e, "lcell")),
                e.p("fails", t(e, "lfails")),
            ),
            e.mb.eval_value(),
        )
        fn_impl(
            e,
            x,
            name,
            body(
                e,
                e.let("fid", target_mb.fresh_unique(e)),
                e.let("cell", target_mb.cell_new(e, "lcell", e.v("fid"), a(e, "name"))),
                *tm.dep_compile(
                    e,
                    _DEP,
                    lambda f_: {
                        "id": e.v("fid"),
                        "name": a(e, "name"),
                        "params": a(e, "params"),
                        "ty": a(e, "ty"),
                        "body": a(e, "body"),
                        "strict": e.b(strict),
                        "cell": e.v("cell"),
                        "sip": a(e, "sip"),
                    }[f_],
                    lambda errs: e.seq(
                        e.call_m(e.v("cell"), "set_errs", errs), e.call_m(a(e, "fails"), "add", e.v("cell")), e.seq()
                    ),
                ),
                e.ret(
                    target_mb.lower_wrap(
                        e,
                        mk(
                            e,
                            "lfdep",
                            e.p("id", e.v("fid")),
                            e.p("name", a(e, "name")),
                            e.p("sym", target_mb.sym_of(e, a(e, "name"), e.v("fid"))),
                            e.p("params", a(e, "params")),
                            e.p("ty", a(e, "ty")),
                            e.p("strict", e.b(strict)),
                            e.p("cell", e.v("cell")),
                            e.p("sip", a(e, "sip")),
                            e.p("fails", a(e, "fails")),
                        ),
                    )
                ),
            ),
        )
    # `func_declare{name, params, ty}` makes the dependency without its body, so bodies can refer to it (self and
    # mutual recursion); `func_impl{dep, body}` gives it its body, once, compiled then, and yields the completed
    # dependency.
    target_mb.dep_declare_impl(
        e,
        x,
        "lfdep",
        "llvm",
        declare_fields=(
            e.p("sym", target_mb.sym_of(e, a(e, "name"), e.v("__fid"))),
            e.p("strict", e.b(False)),
            e.p("cell", target_mb.cell_new(e, "lcell", e.v("__fid"), a(e, "name"))),
            e.p("sip", a(e, "sip")),
            e.p("fails", a(e, "fails")),
        ),
        compile_body=lambda e, field: tm.dep_compile(
            e,
            _DEP,
            field,
            lambda errs: e.seq(
                e.call_m(field("cell"), "set_errs", errs), e.call_m(field("fails"), "add", field("cell")), e.seq()
            ),
        ),
        declare_args=(("sip", t(e, "lcell")), ("fails", t(e, "lfails"))),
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
                target_mb.lower_wrap(
                    e,
                    mk(
                        e,
                        "lddep",
                        e.p("id", target_mb.fresh_unique(e)),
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
        "c_fnptr_dep_keys",
        e.rec(e.p("name", str_(e)), e.p("elem", ty(e)), e.p("keys", e.list_type(t(e, "lfkey")))),
        e.mb.eval_value(),
    )
    fn_impl(
        e,
        x,
        "c_fnptr_dep_keys",
        body(
            e,
            e.ret(
                target_mb.lower_wrap(
                    e,
                    mk(
                        e,
                        "lpdep",
                        e.p("id", target_mb.fresh_unique(e)),
                        e.p("name", a(e, "name")),
                        e.p("elem", a(e, "elem")),
                        e.p("keys", a(e, "keys")),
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
                target_mb.lower_wrap(
                    e,
                    mk(
                        e,
                        "lcdep",
                        e.p("id", target_mb.fresh_unique(e)),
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
        e.rec(e.p("name", str_(e)), e.p("ty", ty(e))),
        e.mb.eval_value(),
    )
    fn_impl(
        e,
        x,
        "c_alloc_dep",
        body(
            e,
            e.ret(
                target_mb.lower_wrap(
                    e,
                    mk(
                        e,
                        "ladep",
                        e.p("id", target_mb.fresh_unique(e)),
                        e.p("name", a(e, "name")),
                        e.p("ty", a(e, "ty")),
                    ),
                )
            ),
        ),
    )
    accessor(e, x, "lval", "ty", ty(e))
    accessor(e, x, "lval", "source", t(e, "lsrc_u"))
    method(
        e,
        x,
        "lval",
        "ref",
        e.tup(),
        str_(e),
        e.match_of(
            in_(e, "source"),
            "s",
            None,
            e.p("ssa", e.v("s")),
            e.p("mem", e.mb.panic(e.s("llvm: value in memory used as an operand"))),
            e.p("comps", e.mb.panic(e.s("llvm: composite not materialized"))),
            e.p("slot", e.mb.panic(e.s("llvm: a composite part read before its binding adopts its slot"))),
        ),
    )
    method(
        e,
        x,
        "lval",
        "mem",
        e.tup(),
        str_(e),
        e.match_of(
            in_(e, "source"),
            "s",
            None,
            e.p("mem", e.v("s")),
            e.p("ssa", e.mb.panic(e.s("llvm: register value has no address"))),
            e.p("comps", e.mb.panic(e.s("llvm: composite not materialized"))),
            e.p("slot", e.mb.panic(e.s("llvm: a composite part read before its binding adopts its slot"))),
        ),
    )
    method(
        e,
        x,
        "lval",
        "is_mem",
        e.tup(),
        e.mb.types_int(),
        e.match_of(
            in_(e, "source"),
            "s",
            None,
            e.p("mem", e.int_of(1)),
            e.p("ssa", e.int_of(0)),
            e.p("comps", e.int_of(0)),
            e.p("slot", e.int_of(0)),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("lval"),
            e.mb.eval_value(),
            e.p("type", in_(e, "ty")),
            e.p("artifact_exporter", tm.artifact_exporter_impl(e, "lval")),
        )
    )
    accessor(e, x, "lfield", "key", e.mb.types_constkey())
    accessor(e, x, "lfield", "ty", ty(e))
    accessor(e, x, "ltail", "views", e.list_type(t(e, "lfield")))
    accessor(e, x, "ltail", "next", e.mb.types_constkey())
    accessor(e, x, "ltail", "after", e.mb.types_constkey())
    accessor(e, x, "ltail", "len", e.list_type(e.mb.types_constkey()))
    accessor(e, x, "ltail", "align", int_t(e))
    accessor(e, x, "ltarget", "mod", _lmod_t(e))
    accessor(e, x, "lirctx", "xx", xx_t(e))
    accessor(e, x, "lirctx", "mod", _lmod_opt_t(e))
    accessor(e, x, "linst", "k", t(e, "linst_u"))
    accessor(e, x, "linst", "loc", _loc_opt_t(e))
    accessor(e, x, "lmod", "id", target_mb.unique_t(e))
    accessor(e, x, "lmod", "structs", e.list_type(ty(e)))
    accessor(e, x, "lmod", "globals", e.list_type(t(e, "lglobal")))
    accessor(e, x, "lmod", "constants", e.list_type(t(e, "lglobal")))
    accessor(e, x, "lmod", "funcs", e.list_type(t(e, "lfunc")))
    accessor(e, x, "lmod", "uses", e.list_type(t(e, "ldepuse")))
    accessor(e, x, "lmod", "sip_cell", t(e, "lcell"))
    target_mb.use_cell_method(e, x, "lmod", "lcell", "ldepuse")
    accessor(e, x, "lmod", "exc_slots", e.map_type(str_(e), str_(e)))
    accessor(e, x, "lmod", "exit_slots", e.map_type(str_(e), str_(e)))
    accessor(e, x, "lmod", "suspends", e.map_type(str_(e), code_t(e)))
    accessor(e, x, "lmod", "strict", bool_t(e))
    for vo in ["lfield", "lglobal", "lalloca", "llabel", "linst", "lmod"]:
        marker_type(e, x, vo, vo, vo + "_m", e.aspect_dispatch(lv(e, vo + "_m_id")))
        x.append(e.impl_interface(e.v(vo), t(e, vo + "_m")))
    accessor(e, x, "lglobal", "name", str_(e))
    accessor(e, x, "lglobal", "ty", ty(e))
    accessor(e, x, "lglobal", "init", str_(e))
    accessor(e, x, "lalloca", "name", str_(e))
    accessor(e, x, "lalloca", "ty", ty(e))
    accessor(e, x, "llabel", "key", e.types_jump_key())
    accessor(e, x, "llabel", "name", str_(e))
    method(e, x, "lmod", "xx", e.tup(), e.types_expr_context(), in_(e, "xx", "value"))
    x.append(
        e.method_impl(
            e.v("lmod"),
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
        "lmod",
        "fresh_n",
        e.tup(),
        e.mb.types_int(),
        e.seq(e.let("n", in_(e, "n")), e.incr(in_(e, "n")), e.ret(e.v("n"))),
    )
    method(
        e,
        x,
        "lmod",
        "fresh",
        e.tup(),
        str_(e),
        e.cat(e.s("%t"), to_str(e, e.call_m(outer(e), "fresh_n", e.tup()))),
    )
    method(
        e,
        x,
        "lmod",
        "fresh_label",
        e.tup(),
        str_(e),
        e.cat(e.s("L"), to_str(e, e.call_m(outer(e), "fresh_n", e.tup()))),
    )
    method(
        e,
        x,
        "lmod",
        "slot",
        ty(e),
        str_(e),
        e.seq(
            e.let(
                "name",
                e.cat(e.s("%s"), to_str(e, e.call_m(outer(e), "fresh_n", e.tup()))),
            ),
            push(
                e,
                in_(e, "slots"),
                mk(e, "lalloca", e.p("name", e.v("name")), e.p("ty", e.v("arg"))),
            ),
            e.ret(e.v("name")),
        ),
    )
    method(
        e,
        x,
        "lmod",
        "label_of",
        e.types_jump_key(),
        str_(e),
        e.seq(
            e.let("st", e.rec(e.p("name", e.dstr("")), e.p("hit", dfalse(e)))),
            e.foreach(
                in_(e, "labels"),
                "l0",
                e.seq(
                    e.let("l", e.v("l0")),
                    e.if_only(
                        e.eq(e.call_m(e.v("l"), "key", e.tup()), e.v("arg")),
                        e.seq(
                            e.mb.set(
                                e.fld(e.v("st"), "name"),
                                e.call_m(e.v("l"), "name", e.tup()),
                            ),
                            e.mb.set(e.fld(e.v("st"), "hit"), e.b(True)),
                        ),
                    ),
                ),
            ),
            e.if_only(
                e.not_(e.fld(e.v("st"), "hit")),
                e.seq(
                    e.mb.set(
                        e.fld(e.v("st"), "name"),
                        e.call_m(outer(e), "fresh_label", e.tup()),
                    ),
                    push(
                        e,
                        in_(e, "labels"),
                        mk(
                            e,
                            "llabel",
                            e.p("key", e.v("arg")),
                            e.p("name", e.fld(e.v("st"), "name")),
                        ),
                    ),
                ),
            ),
            e.ret(e.fld(e.v("st"), "name")),
        ),
    )
    method(
        e,
        x,
        "lmod",
        "ir",
        ty(e),
        str_(e),
        _ir_fn(e, in_(e, "xx", "value"), e.opt_some(lt(e, "lmod"), outer(e)), e.v("arg")),
    )
    method(
        e,
        x,
        "lmod",
        "use_struct",
        ty(e),
        str_(e),
        e.seq(
            e.let("name", acc(e, in_(e, "xx", "value"), e.v("arg"), "lstruct", "name")),
            e.let("st", e.rec(e.p("hit", dfalse(e)))),
            e.foreach(
                in_(e, "structs"),
                "s",
                e.if_only(
                    e.eq(
                        acc(e, in_(e, "xx", "value"), e.v("s"), "lstruct", "name"),
                        e.v("name"),
                    ),
                    e.mb.set(e.fld(e.v("st"), "hit"), e.b(True)),
                ),
            ),
            e.if_only(
                e.not_(e.fld(e.v("st"), "hit")),
                e.seq(
                    push(e, in_(e, "structs"), e.v("arg")),
                    e.let("parts", e.list_new(str_(e))),
                    e.foreach(
                        acc(e, in_(e, "xx", "value"), e.v("arg"), "lstruct", "fields"),
                        "f0",
                        push(
                            e,
                            e.v("parts"),
                            _ir_of(e, e.call_m(e.v("f0"), "ty", e.tup())),
                        ),
                    ),
                    push(
                        e,
                        in_(e, "struct_lines"),
                        e.cat(
                            e.s("%"),
                            e.v("name"),
                            e.s(" = type { "),
                            e.join(e.v("parts"), ", "),
                            e.s(" }"),
                        ),
                    ),
                ),
            ),
            e.ret(e.cat(e.s("%"), e.v("name"))),
        ),
    )
    method(
        e,
        x,
        "lmod",
        "typed",
        _lval_t(e),
        str_(e),
        e.cat(_ir_of(e, _lv_ty(e, e.v("arg"))), e.s(" "), _lv_ref(e, e.v("arg"))),
    )
    method(
        e,
        x,
        "lmod",
        "params_ir",
        ty(e),
        str_(e),
        hf_rec(
            e,
            "h_params_ir",
            e.p("xx", in_(e, "xx", "value")),
            e.p("mod", e.opt_some(lt(e, "lmod"), outer(e))),
            e.p("ty", e.v("arg")),
        ),
    )
    method(
        e,
        x,
        "lmod",
        "callsig",
        ty(e),
        str_(e),
        e.seq(
            e.ret(
                e.if_else(
                    im0(
                        e,
                        "lfn",
                        "varargs",
                        asp(e, in_(e, "xx", "value"), e.v("arg"), "lfn"),
                    ),
                    _ir_of(e, e.v("arg")),
                    _ir_of(e, exc.abi_of(e, in_(e, "xx", "value"), e.v("arg"))),
                )
            )
        ),
    )
    method(
        e,
        x,
        "lmod",
        "render_insts",
        e.list_type(t(e, "linst")),
        _rendered_t(e),
        e.seq(
            *_rendered_lets(e),
            count_let(e, "ii"),
            e.let("st", e.rec(e.p("open", tm.dtrue(e)), e.p("pend", e.opt_none(str_(e))))),
            e.let("refs", e.map_new(str_(e), e.mb.types_int_box())),
            e.foreach(
                e.v("arg"),
                "r0",
                e.match_of(
                    e.call_m(e.v("r0"), "k", e.tup()),
                    "p",
                    e.seq(),
                    e.p(
                        "label",
                        e.call_m(e.v("refs"), "put", e.tup(p_(e, "name"), num(e, 0))),
                    ),
                ),
            ),
            e.foreach(
                e.v("arg"),
                "r1",
                e.match_of(
                    e.call_m(e.v("r1"), "k", e.tup()),
                    "p",
                    e.seq(),
                    e.p("br", _count_ref(e, p_(e, "name"))),
                    e.p(
                        "condbr",
                        e.seq(_count_ref(e, p_(e, "t")), _count_ref(e, p_(e, "f"))),
                    ),
                    e.p(
                        "switch",
                        e.seq(
                            _count_ref(e, p_(e, "default")),
                            e.foreach(p_(e, "cases"), "sc", _count_ref(e, e.fld(e.v("sc"), "label"))),
                        ),
                    ),
                ),
            ),
            e.foreach(
                e.v("arg"),
                "i0",
                e.seq(
                    e.let("k", e.call_m(e.v("i0"), "k", e.tup())),
                    e.if_only(
                        e.eq(
                            e.match_of(e.v("k"), "q", e.int_of(0), e.p("label", e.int_of(1))),
                            num(e, 0),
                        ),
                        _flush_pend(e),
                    ),
                    e.match_of(
                        e.v("k"),
                        "p",
                        None,
                        e.p("meta", e.seq()),
                        e.p(
                            "label",
                            e.seq(
                                e.if_only(
                                    e.fld(e.v("st"), "open"),
                                    _emit_bare(e, e.cat(e.s("  br label %"), p_(e, "name"))),
                                ),
                                e.if_else(
                                    and_b(
                                        e,
                                        and_b(
                                            e,
                                            e.fld(e.fld(e.v("st"), "pend"), "is_some"),
                                            e.eq(
                                                e.fld(e.fld(e.v("st"), "pend"), "value"),
                                                p_(e, "name"),
                                            ),
                                        ),
                                        e.eq(
                                            e.mb.as_(
                                                e.call_m(e.v("refs"), "get", p_(e, "name")),
                                                e.mb.types_int(),
                                            ),
                                            num(e, 1),
                                        ),
                                    ),
                                    e.mb.set(e.fld(e.v("st"), "pend"), e.opt_none(str_(e))),
                                    e.seq(
                                        _flush_pend(e),
                                        _emit_bare(e, e.cat(p_(e, "name"), e.s(":"))),
                                    ),
                                ),
                                e.mb.set(e.fld(e.v("st"), "open"), e.b(True)),
                            ),
                        ),
                        e.p(
                            "br",
                            e.seq(
                                e.mb.set(
                                    e.fld(e.v("st"), "pend"),
                                    e.opt_some(str_(e), p_(e, "name")),
                                ),
                                e.mb.set(e.fld(e.v("st"), "open"), e.b(False)),
                            ),
                        ),
                        e.p(
                            "condbr",
                            _render_terminator(
                                e,
                                e.s("  br i1 "),
                                _lv_ref(e, p_(e, "cond")),
                                e.s(", label %"),
                                p_(e, "t"),
                                e.s(", label %"),
                                p_(e, "f"),
                            ),
                        ),
                        e.p(
                            "switch",
                            e.seq(
                                e.let("sty", _ir_of(e, _lv_ty(e, p_(e, "val")))),
                                e.let("cl", e.list_new(str_(e))),
                                e.foreach(
                                    p_(e, "cases"),
                                    "sc",
                                    push(
                                        e,
                                        e.v("cl"),
                                        e.cat(
                                            e.v("sty"),
                                            e.s(" "),
                                            e.fld(e.v("sc"), "n"),
                                            e.s(", label %"),
                                            e.fld(e.v("sc"), "label"),
                                        ),
                                    ),
                                ),
                                _render_terminator(
                                    e,
                                    e.s("  switch "),
                                    e.v("sty"),
                                    e.s(" "),
                                    _lv_ref(e, p_(e, "val")),
                                    e.s(", label %"),
                                    p_(e, "default"),
                                    e.s(" [ "),
                                    e.join(e.v("cl"), " "),
                                    e.s(" ]"),
                                ),
                            ),
                        ),
                        e.p(
                            "binop",
                            _render_arm(
                                e,
                                e.s("  "),
                                _lv_ref(e, p_(e, "res")),
                                e.s(" = "),
                                p_(e, "op"),
                                e.s(" "),
                                _ir_of(e, _lv_ty(e, p_(e, "a"))),
                                e.s(" "),
                                _lv_ref(e, p_(e, "a")),
                                e.s(", "),
                                _lv_ref(e, p_(e, "b")),
                            ),
                        ),
                        e.p(
                            "cmp",
                            _render_arm(
                                e,
                                e.s("  "),
                                _lv_ref(e, p_(e, "res")),
                                e.s(" = "),
                                p_(e, "op"),
                                e.s(" "),
                                _ir_of(e, _lv_ty(e, p_(e, "a"))),
                                e.s(" "),
                                _lv_ref(e, p_(e, "a")),
                                e.s(", "),
                                _lv_ref(e, p_(e, "b")),
                            ),
                        ),
                        e.p(
                            "unop",
                            _render_arm(
                                e,
                                e.s("  "),
                                _lv_ref(e, p_(e, "res")),
                                e.s(" = "),
                                p_(e, "op"),
                                e.s(" "),
                                _typed_of(e, p_(e, "a")),
                            ),
                        ),
                        e.p(
                            "conv",
                            _render_arm(
                                e,
                                e.s("  "),
                                _lv_ref(e, p_(e, "res")),
                                e.s(" = "),
                                p_(e, "op"),
                                e.s(" "),
                                _typed_of(e, p_(e, "a")),
                                e.s(" to "),
                                _ir_of(e, p_(e, "to")),
                            ),
                        ),
                        e.p(
                            "load",
                            _render_arm(
                                e,
                                e.s("  "),
                                _lv_ref(e, p_(e, "res")),
                                e.s(" = load "),
                                _ir_of(e, _lv_ty(e, p_(e, "res"))),
                                e.s(", ptr "),
                                p_(e, "ptr"),
                            ),
                        ),
                        e.p(
                            "store",
                            _render_arm(
                                e,
                                e.s("  store "),
                                _typed_of(e, p_(e, "val")),
                                e.s(", ptr "),
                                p_(e, "ptr"),
                            ),
                        ),
                        e.p(
                            "atomic_load",
                            _render_arm(
                                e,
                                e.s("  "),
                                _lv_ref(e, p_(e, "res")),
                                e.s(" = load atomic "),
                                _ir_of(e, _lv_ty(e, p_(e, "res"))),
                                e.s(", ptr "),
                                p_(e, "ptr"),
                                e.s(" "),
                                p_(e, "ordering"),
                                e.s(", align "),
                                to_str(e, p_(e, "align")),
                            ),
                        ),
                        e.p(
                            "atomic_store",
                            _render_arm(
                                e,
                                e.s("  store atomic "),
                                _typed_of(e, p_(e, "val")),
                                e.s(", ptr "),
                                p_(e, "ptr"),
                                e.s(" "),
                                p_(e, "ordering"),
                                e.s(", align "),
                                to_str(e, p_(e, "align")),
                            ),
                        ),
                        e.p(
                            "atomicrmw",
                            _render_arm(
                                e,
                                e.s("  "),
                                _lv_ref(e, p_(e, "res")),
                                e.s(" = atomicrmw "),
                                p_(e, "op"),
                                e.s(" ptr "),
                                p_(e, "ptr"),
                                e.s(", "),
                                _typed_of(e, p_(e, "val")),
                                e.s(" "),
                                p_(e, "ordering"),
                                e.s(", align "),
                                to_str(e, p_(e, "align")),
                            ),
                        ),
                        e.p(
                            "cmpxchg",
                            e.seq(
                                _render_arm(
                                    e,
                                    e.s("  "),
                                    p_(e, "agg"),
                                    e.s(" = cmpxchg ptr "),
                                    p_(e, "ptr"),
                                    e.s(", "),
                                    _typed_of(e, p_(e, "cmp")),
                                    e.s(", "),
                                    _typed_of(e, p_(e, "new")),
                                    e.s(" "),
                                    p_(e, "success"),
                                    e.s(" "),
                                    p_(e, "failure"),
                                    e.s(", align "),
                                    to_str(e, p_(e, "align")),
                                ),
                                _render_arm(
                                    e,
                                    e.s("  "),
                                    _lv_ref(e, p_(e, "res")),
                                    e.s(" = extractvalue { "),
                                    _ir_of(e, _lv_ty(e, p_(e, "res"))),
                                    e.s(", i1 } "),
                                    p_(e, "agg"),
                                    e.s(", 0"),
                                ),
                            ),
                        ),
                        e.p("fence", _render_arm(e, e.s("  fence "), p_(e, "ordering"))),
                        e.p(
                            "gep",
                            e.seq(
                                e.let("parts", e.list_new(str_(e))),
                                e.foreach(
                                    p_(e, "idx"),
                                    "ix",
                                    push(e, e.v("parts"), _typed_of(e, e.v("ix"))),
                                ),
                                _render_arm(
                                    e,
                                    e.s("  "),
                                    _lv_ref(e, p_(e, "res")),
                                    e.s(" = getelementptr inbounds "),
                                    _ir_of(e, p_(e, "base")),
                                    e.s(", ptr "),
                                    p_(e, "ptr"),
                                    e.s(", "),
                                    e.join(e.v("parts"), ", "),
                                ),
                            ),
                        ),
                        e.p(
                            "insv",
                            _render_arm(
                                e,
                                e.s("  "),
                                _lv_ref(e, p_(e, "res")),
                                e.s(" = insertvalue "),
                                e.if_else(
                                    e.fld(p_(e, "agg"), "is_some"),
                                    _typed_of(e, e.fld(p_(e, "agg"), "value")),
                                    e.cat(_ir_of(e, p_(e, "ty")), e.s(" undef")),
                                ),
                                e.s(", "),
                                _typed_of(e, p_(e, "val")),
                                e.s(", "),
                                to_str(e, p_(e, "idx")),
                            ),
                        ),
                        e.p(
                            "extv",
                            _render_arm(
                                e,
                                e.s("  "),
                                _lv_ref(e, p_(e, "res")),
                                e.s(" = extractvalue "),
                                _typed_of(e, p_(e, "agg")),
                                e.s(", "),
                                to_str(e, p_(e, "idx")),
                            ),
                        ),
                        e.p(
                            "call",
                            e.seq(
                                e.let("parts", e.list_new(str_(e))),
                                e.foreach(
                                    p_(e, "args"),
                                    "ax",
                                    push(e, e.v("parts"), _typed_of(e, e.v("ax"))),
                                ),
                                _render_arm(
                                    e,
                                    e.s("  "),
                                    e.if_else(
                                        e.fld(p_(e, "res"), "is_some"),
                                        e.cat(_lv_ref(e, e.fld(p_(e, "res"), "value")), e.s(" = ")),
                                        e.dstr(""),
                                    ),
                                    e.s("call "),
                                    e.call_m(outer(e), "callsig", _lv_ty(e, p_(e, "fn"))),
                                    e.s(" "),
                                    _lv_ref(e, p_(e, "fn")),
                                    e.s("("),
                                    e.join(e.v("parts"), ", "),
                                    e.s(")"),
                                    _strictfp(e),
                                ),
                            ),
                        ),
                        e.p(
                            "ret",
                            _render_terminator(
                                e,
                                e.s("  ret "),
                                e.if_else(
                                    e.fld(p_(e, "val"), "is_some"),
                                    _typed_of(e, e.fld(p_(e, "val"), "value")),
                                    e.dstr("void"),
                                ),
                            ),
                        ),
                        e.p(
                            "fpc",
                            e.seq(
                                e.let("parts", e.list_new(str_(e))),
                                e.foreach(p_(e, "args"), "ax", push(e, e.v("parts"), _typed_of(e, e.v("ax")))),
                                e.foreach(
                                    p_(e, "meta"), "mx", push(e, e.v("parts"), e.cat(e.s("metadata "), e.v("mx")))
                                ),
                                _render_arm(
                                    e,
                                    e.s("  "),
                                    _lv_ref(e, p_(e, "res")),
                                    e.s(" = call "),
                                    _ir_of(e, p_(e, "ret")),
                                    e.s(" @llvm.experimental.constrained."),
                                    p_(e, "name"),
                                    e.s("("),
                                    e.join(e.v("parts"), ", "),
                                    e.s(") strictfp"),
                                ),
                            ),
                        ),
                        e.p(
                            "asm",
                            e.seq(
                                e.let("parts", e.list_new(str_(e))),
                                e.let("ai", e.rec(e.p("i", e.int_of(0)))),
                                e.foreach(
                                    p_(e, "args"),
                                    "ax",
                                    e.seq(
                                        e.let("ind", e.rec(e.p("v", dfalse(e)))),
                                        e.foreach(
                                            p_(e, "indirect"),
                                            "ix",
                                            e.if_only(
                                                e.eq(e.v("ix"), e.fld(e.v("ai"), "i")),
                                                e.mb.set(e.fld(e.v("ind"), "v"), e.b(True)),
                                            ),
                                        ),
                                        push(
                                            e,
                                            e.v("parts"),
                                            e.if_else(
                                                e.fld(e.v("ind"), "v"),
                                                e.cat(
                                                    e.s("ptr elementtype("),
                                                    _ir_of(
                                                        e,
                                                        acc(
                                                            e,
                                                            in_(e, "xx", "value"),
                                                            _lv_ty(e, e.v("ax")),
                                                            "lptr",
                                                            "pointee",
                                                        ),
                                                    ),
                                                    e.s(") "),
                                                    _lv_ref(e, e.v("ax")),
                                                ),
                                                _typed_of(e, e.v("ax")),
                                            ),
                                        ),
                                        e.incr(e.fld(e.v("ai"), "i")),
                                    ),
                                ),
                                _render_arm(
                                    e,
                                    e.s("  "),
                                    e.if_else(
                                        e.fld(p_(e, "res"), "is_some"),
                                        e.cat(_lv_ref(e, e.fld(p_(e, "res"), "value")), e.s(" = ")),
                                        e.dstr(""),
                                    ),
                                    e.s("call "),
                                    _ir_of(e, p_(e, "ret")),
                                    e.s(" "),
                                    p_(e, "callee"),
                                    e.s("("),
                                    e.join(e.v("parts"), ", "),
                                    e.s(")"),
                                    _strictfp(e),
                                ),
                            ),
                        ),
                        e.p(
                            "trap",
                            e.seq(
                                _emit_at(e, e.cat(e.s("  call void @llvm.trap()"), _strictfp(e))),
                                _render_terminator(e, e.s("  unreachable")),
                            ),
                        ),
                        e.p("suspend", e.mb.panic(e.s("llvm: a suspension survived to rendering"))),
                        e.p("throw", e.mb.panic(e.s("llvm: a throw survived to rendering"))),
                        e.p("excheck", e.mb.panic(e.s("llvm: an exception check survived to rendering"))),
                    ),
                    e.incr(e.fld(e.v("ii"), "v")),
                ),
            ),
            _flush_pend(e),
            e.if_only(
                e.fld(e.v("st"), "open"),
                e.mb.panic(e.s("llvm: function body does not end in a terminator")),
            ),
            _run_flush(e),
            e.ret(_rendered_rec(e)),
        ),
    )
    _lmod_render(e, x)
    _lmod_dbg(e, x)
    x.append(_lmod_meta_method(e))
    # `mint(hint)`: a symbol unique in this builder and across every compile: `<hint>.<this builder's identity>.<n>`
    # (the hint only makes the output readable).
    method(
        e,
        x,
        "lmod",
        "mint",
        str_(e),
        str_(e),
        e.cat(
            target_mb.sym_of(e, e.v("arg"), in_(e, "id")),
            e.s("."),
            to_str(e, e.call_m(outer(e), "fresh_n", e.tup())),
        ),
    )
    # `needs()`: this builder's items as a unit's needs (the same lists).
    method(
        e,
        x,
        "lmod",
        "needs",
        e.tup(),
        t(e, "lneeds"),
        mk(
            e,
            "lneeds",
            e.p("id", in_(e, "id")),
            e.p("structs", in_(e, "structs")),
            e.p("globals", in_(e, "globals")),
            e.p("constants", in_(e, "constants")),
            e.p("meta", in_(e, "meta")),
            e.p("funcs", in_(e, "funcs")),
            e.p("uses", in_(e, "uses")),
        ),
    )
    target_mb.builder_child(e, x, "lmod", lambda id_: _mod_new_stmts(e, id_, in_(e, "sip_cell")))
    # A zeroed global a dependency defines (named by its identity; once per builder, the assembler merges by name).
    method(
        e,
        x,
        "lmod",
        "alloc_once",
        e.rec(e.p("id", target_mb.unique_t(e)), e.p("name", str_(e)), e.p("ty", ty(e))),
        str_(e),
        e.call_m(
            outer(e),
            "global_at",
            e.rec(
                e.p("konst", e.b(False)),
                e.p("name", e.cat(e.s("@"), target_mb.sym_of(e, a(e, "name"), a(e, "id")))),
                e.p("ty", a(e, "ty")),
                e.p("init", e.s("zeroinitializer")),
            ),
        ),
    )
    # A constant global a dependency defines (named by its identity; once per builder).
    method(
        e,
        x,
        "lmod",
        "const_once",
        e.rec(
            e.p("id", target_mb.unique_t(e)),
            e.p("name", str_(e)),
            e.p("ty", ty(e)),
            e.p("init", str_(e)),
        ),
        str_(e),
        e.call_m(
            outer(e),
            "global_at",
            e.rec(
                e.p("konst", e.b(True)),
                e.p("name", e.cat(e.s("@"), target_mb.sym_of(e, a(e, "name"), a(e, "id")))),
                e.p("ty", a(e, "ty")),
                e.p("init", a(e, "init")),
            ),
        ),
    )
    # `global_at{konst, name, ty, init}`: the global `name` (a symbol) in this builder's globals or constants, added
    # unless it is there already; the name.
    method(
        e,
        x,
        "lmod",
        "global_at",
        e.rec(
            e.p("konst", bool_t(e)),
            e.p("name", str_(e)),
            e.p("ty", ty(e)),
            e.p("init", str_(e)),
        ),
        str_(e),
        e.seq(
            e.let("gs", e.if_else(a(e, "konst"), in_(e, "constants"), in_(e, "globals"))),
            e.let("hit", e.rec(e.p("v", dfalse(e)))),
            e.foreach(
                e.v("gs"),
                "g0",
                e.if_only(
                    e.eq(e.call_m(e.v("g0"), "name", e.tup()), a(e, "name")),
                    e.mb.set(e.fld(e.v("hit"), "v"), e.b(True)),
                ),
            ),
            e.if_only(
                e.not_(e.fld(e.v("hit"), "v")),
                push(
                    e,
                    e.v("gs"),
                    mk(e, "lglobal", e.p("name", a(e, "name")), e.p("ty", a(e, "ty")), e.p("init", a(e, "init"))),
                ),
            ),
            e.ret(a(e, "name")),
        ),
    )
    method(
        e,
        x,
        "lmod",
        "add_global",
        e.rec(
            e.p("konst", bool_t(e)),
            e.p("name", str_(e)),
            e.p("ty", ty(e)),
            e.p("init", str_(e)),
        ),
        str_(e),
        e.call_m(
            outer(e),
            "global_at",
            e.rec(
                e.p("konst", a(e, "konst")),
                e.p("name", e.cat(e.s("@"), e.call_m(outer(e), "mint", a(e, "name")))),
                e.p("ty", a(e, "ty")),
                e.p("init", a(e, "init")),
            ),
        ),
    )
    method(
        e,
        x,
        "lmod",
        "add_cstr",
        str_(e),
        str_(e),
        e.seq(
            e.let("bytes", e.call(e.mb.eval_str_utf8(), e.v("arg"))),
            e.let("parts", e.list_new(str_(e))),
            e.foreach(
                e.v("bytes"),
                "b",
                push(
                    e,
                    e.v("parts"),
                    e.cat(
                        e.s("i8 "),
                        to_str(
                            e,
                            e.mb.operator_and(e.mb.as_(e.v("b"), e.mb.types_int()), num(e, 255)),
                        ),
                    ),
                ),
            ),
            push(e, e.v("parts"), e.s("i8 0")),
            e.let("gname", e.cat(e.s("@"), e.call_m(outer(e), "mint", e.s("str")))),
            push(
                e,
                in_(e, "constants"),
                mk(
                    e,
                    "lglobal",
                    e.p("name", e.v("gname")),
                    e.p(
                        "ty",
                        mk(
                            e,
                            "lt_arr",
                            e.p("elem", _int_ty(e, "u8")),
                            e.p(
                                "count",
                                e.mb.operator_add(e.fld(e.v("bytes"), "len"), e.int_of(1)),
                            ),
                        ),
                    ),
                    e.p("init", e.cat(e.s("["), e.join(e.v("parts"), ", "), e.s("]"))),
                ),
            ),
            e.ret(e.v("gname")),
        ),
    )
    method(
        e,
        x,
        "lmod",
        "func",
        e.rec(
            e.p("name", str_(e)),
            e.p("params", e.list_type(str_(e))),
            e.p("ty", ty(e)),
            e.p("body", e.mb.types_expr()),
            e.p("public", bool_t(e)),
            e.p("strict", bool_t(e)),
            e.p("attrs", str_(e)),
        ),
        er_str_t(e),
        body(
            e,
            # A public function keeps its name and is exported under it (the name is its interface: the C entry
            # point is the platform layer's); any other function's name is a hint, its symbol minted from the
            # function's identity. The body compiles into a builder of its own; the unit joins this
            # module's.
            e.let("fid", target_mb.fresh_unique(e)),
            e.let(
                "fsym",
                e.if_else(a(e, "public"), a(e, "name"), target_mb.sym_of(e, a(e, "name"), e.v("fid"))),
            ),
            e.if_only(
                a(e, "public"),
                e.foreach(
                    in_(e, "funcs"),
                    "u0",
                    e.if_only(
                        and_b(
                            e,
                            e.call_m(e.v("u0"), "public", e.tup()),
                            e.eq(e.call_m(e.v("u0"), "sym", e.tup()), e.v("fsym")),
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
            e.let("b", e.call_m(outer(e), "child", e.v("fid"))),
            e.let(
                "r",
                e.call_m(
                    e.v("b"),
                    "func_at",
                    e.rec(
                        e.p("sym", e.v("fsym")),
                        *[e.p(f, a(e, f)) for f in ["name", "params", "ty", "body", "public", "strict", "attrs"]],
                    ),
                ),
            ),
            e.foreach(e.call_m(e.v("b"), "funcs", e.tup()), "u0", push(e, in_(e, "funcs"), e.v("u0"))),
            e.ret(e.v("r")),
        ),
    )
    # `func_at`: the function defined under the symbol `sym` (minted by `func`, or recorded before the body compiles
    # by a dependency whose body calls it).
    coro.h_defs(e, x)
    exc.type_defs(e, x)
    coro.type_defs(e, x)
    _define_fn_method(e, x)
    _fn_method(e, x, False)
    _fn_method(e, x, True)
    coro.dep_defs(e, x)
    # `c_sip_dep`: the SipHash function compiled, when this module compiles, into the module's one cell (the
    # module's exported entry points give it to every builder: `new`, `func_dep`, `func_declare`).
    _fn_def(e, x, "c_sip_dep", e.tup(), t(e, "lcell"))
    target_mb.fn_module_throws(e, "c_sip_dep")
    fn_impl(
        e,
        x,
        "c_sip_dep",
        body(
            e,
            e.let("sh_i64", e.mb.as_(_int_ty(e, "i64"), e.mb.eval_type())),
            e.let("sh_i32", e.mb.as_(_int_ty(e, "i32"), e.mb.eval_type())),
            e.let("cell", target_mb.cell_new(e, "lcell", lv(e, "sip_fn_id"), e.s(target_mb.SIP_NAME))),
            *tm.dep_compile(
                e,
                _DEP,
                lambda f_: target_mb.sip_fields(e, _siphash_t(e), extra=(("strict", e.b(False)),))[f_],
                lambda errs: e.mb.throw_(errs),
            ),
            e.ret(e.v("cell")),
        ),
    )
    # `c_fails_new`: the module's record of failed dependencies, empty (made with the SipHash cell). `c_deps_check`:
    # every recorded dependency's errors thrown at once, none recorded passing.
    _fn_def(e, x, "c_fails_new", e.tup(), t(e, "lfails"))
    fn_impl(e, x, "c_fails_new", body(e, e.ret(mk(e, "lfails", e.p("cells", e.list_new(lt(e, "lcell")))))))
    _fn_def(e, x, "c_deps_check", e.rec(e.p("fails", t(e, "lfails"))), e.tup())
    target_mb.fn_module_throws(e, "c_deps_check")
    fn_impl(
        e,
        x,
        "c_deps_check",
        body(
            e,
            tm.gather_let(e, "__ec"),
            e.foreach(
                e.call_m(a(e, "fails"), "cells", e.tup()),
                "__c",
                e.foreach(e.call_m(e.v("__c"), "errs", e.tup()), "__er", push(e, e.v("__ec"), e.v("__er"))),
            ),
            e.if_only(e.not_(e.eq(e.fld(e.v("__ec"), "len"), e.int_of(0))), e.mb.throw_(e.v("__ec"))),
            e.ret(e.tup()),
        ),
    )
    # an integer takes whole bytes in memory: an i1 is one
    value_aspects(
        e,
        x,
        "lt_int",
        e.mb.operator_div(e.mb.operator_add(in_(e, "bits"), e.int_of(7)), e.int_of(8)),
        _int_hash_body(e),
        e.s("0"),
        _lval_new,
    )
    value_aspects(
        e,
        x,
        "lt_float",
        # the format's storage size (aligned to it) and its zero
        in_(e, "fmt", "size"),
        None,
        _float_lit(e, in_(e, "fmt"), e.mb.as_(e.n(0.0), e.types_double())),
        _lval_new,
    )
    # a pointer is as wide as the architecture's address-sized integer
    value_aspects(
        e,
        x,
        "lt_ptr",
        e.mb.operator_div(e.fld(lv(e, "arch"), "usize", "bits"), e.int_of(8)),
        _ptr_hash_body(e),
        e.s("null"),
        _lval_new,
    )
    for obj in ["lt_ptr", "lt_int", "lt_float", "lt_arr"]:
        _reference_impl(e, x, obj)
    # the thread aspects (values.atz): numbers and function values go anywhere; a raw pointer is tied to no binding
    # (it detaches) but may alias anything, so it neither moves to another thread nor is shared between them
    for obj in ["lt_int", "lt_float", "lt_fn"]:
        tm.thread_aspects(e, x, obj)
    tm.thread_aspects(
        e,
        x,
        "lt_ptr",
        send=e.s("a raw pointer may alias anything, so it does not move to another thread"),
        sync=e.s("a raw pointer may alias anything, so it is not shared between threads"),
    )
    self_type(
        e,
        x,
        "lt_int",
        e.cat(
            e.if_else(in_(e, "signed"), e.dstr("i"), e.dstr("u")),
            to_str(e, in_(e, "bits")),
        ),
        e.aspect_dispatch(
            lv(e, "ltype_id"),
            asp_id(e, "initial_bind"),
            lv(e, "lint_id"),
            asp_id(e, "reference"),
            lv(e, "size_id"),
            *tm.thread_ids(e),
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
        body(e, e.ret(tm.int_can_cast_from(e, "lint", "ltype"))),
        body(
            e,
            e.let("st", cve_type(e, a(e, "cv"))),
            e.if_only(is_equal(e, xx(e), outer(e), e.v("st")), ret_m(e, ok_cve(e, a(e, "cv")))),
            *tm.int_cast_from_const(e, e.v("st"), _lval_new),
            e.let("sb", cv_bits(e, e.v("st"), "lint")),
            # A source of this width (a type reading as this integer) is the same representation: retagged.
            e.if_only(
                e.eq(e.v("sb"), in_(e, "bits")),
                ret_m(e, retag_cv(e, a(e, "cv"), outer(e), _xmod(e))),
            ),
            e.let(
                "op",
                e.if_else(
                    acc(e, xx(e), e.v("st"), "lint", "signed"),
                    e.dstr("sext"),
                    e.dstr("zext"),
                ),
            ),
            e.ret(_conv(e, e.v("op"), a(e, "cv"), outer(e))),
        ),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "lint"),
                    and_b(
                        e,
                        e.eq(acc(e, xx(e), a(e, "other"), "lint", "bits"), in_(e, "bits")),
                        e.eq(
                            acc(e, xx(e), a(e, "other"), "lint", "signed"),
                            in_(e, "signed"),
                        ),
                    ),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("lt_int"),
            t(e, "ltype"),
            e.p("ir", e.cat(e.s("i"), to_str(e, in_(e, "bits")))),
            e.p("ssa", outer(e)),
        )
    )
    x.append(
        e.impl_interface(
            e.v("lt_int"),
            t(e, "lint"),
            e.p("bits", in_(e, "bits")),
            e.p("signed", in_(e, "signed")),
            e.p("min", in_(e, "min")),
            e.p("max", in_(e, "max")),
        )
    )
    num_op(
        e,
        x,
        "lt_int",
        "add",
        NUM_IFACES,
        as_er(e, binop_body(e, e.s("add"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_int",
        "sub",
        NUM_IFACES,
        as_er(e, binop_body(e, e.s("sub"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_int",
        "mul",
        NUM_IFACES,
        as_er(e, binop_body(e, e.s("mul"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_int",
        "div",
        NUM_IFACES,
        as_er(e, binop_body(e, _signed_op(e, "sdiv", "udiv"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_int",
        "mod",
        NUM_IFACES,
        as_er(e, binop_body(e, _signed_op(e, "srem", "urem"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_int",
        "and",
        NUM_IFACES,
        short_circuit_body(e, "and", as_er(e, binop_body(e, e.s("and"), _xmod(e)), cve_t(e))),
    )
    num_op(
        e,
        x,
        "lt_int",
        "or",
        NUM_IFACES,
        short_circuit_body(e, "or", as_er(e, binop_body(e, e.s("or"), _xmod(e)), cve_t(e))),
    )
    num_op(
        e,
        x,
        "lt_int",
        "xor",
        NUM_IFACES,
        as_er(e, binop_body(e, e.s("xor"), _xmod(e)), cve_t(e)),
    )
    op(e, x, "lt_int", "shl", as_er(e, binop_body(e, e.s("shl"), _xmod(e)), cve_t(e)))
    op(
        e,
        x,
        "lt_int",
        "shr",
        as_er(e, binop_body(e, _signed_op(e, "ashr", "lshr"), _xmod(e)), cve_t(e)),
    )
    op(
        e,
        x,
        "lt_int",
        "ushr",
        as_er(e, binop_body(e, e.s("lshr"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_int",
        "eq",
        NUM_IFACES,
        as_er(e, cmp_body(e, e.s("eq"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_int",
        "ne",
        NUM_IFACES,
        as_er(e, cmp_body(e, e.s("ne"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_int",
        "lt",
        NUM_IFACES,
        as_er(e, cmp_body(e, _signed_op(e, "slt", "ult"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_int",
        "le",
        NUM_IFACES,
        as_er(e, cmp_body(e, _signed_op(e, "sle", "ule"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_int",
        "gt",
        NUM_IFACES,
        as_er(e, cmp_body(e, _signed_op(e, "sgt", "ugt"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_int",
        "ge",
        NUM_IFACES,
        as_er(e, cmp_body(e, _signed_op(e, "sge", "uge"), _xmod(e)), cve_t(e)),
    )
    x.append(
        e.impl_interface(
            e.v("lt_int"),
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
            e.v("lt_int"),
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
                                            e.dstr("true"),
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
        "lt_int",
        lambda rt: _xmod_in(e, rt),
        lambda r: mk(
            e,
            "lbinding",
            e.p("ty", _lv_ty(e, _lval_of(e, r))),
            e.p("ptr", _lv_mem(e, _lval_of(e, r))),
        ),
    )
    set_impl(e, x, "lt_int", _xmod(e))
    self_type(
        e,
        x,
        "lt_float",
        e.cat(e.s("f"), to_str(e, in_(e, "fmt", "bits"))),
        e.aspect_dispatch(
            lv(e, "ltype_id"),
            asp_id(e, "initial_bind"),
            lv(e, "lfloat_id"),
            asp_id(e, "reference"),
            lv(e, "size_id"),
            *tm.thread_ids(e),
            lv(e, "align_id"),
            lv(e, "zero_id"),
            lv(e, "eq_id"),
            op_id(e, "add"),
            op_id(e, "sub"),
            op_id(e, "mul"),
            op_id(e, "div"),
            op_id(e, "mod"),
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
                                has(e, xx(e), src_type(e), "lfloat"),
                                e.mb.operator_lt(src_bits(e, "lfloat"), in_(e, "fmt", "bits")),
                            ),
                            and_b(
                                e,
                                has(e, xx(e), src_type(e), "lint"),
                                and_b(
                                    e,
                                    e.mb.operator_ge(
                                        acc(e, xx(e), src_type(e), "lint", "min"),
                                        e.mb.operator_neg(in_(e, "fmt", "int_bound")),
                                    ),
                                    e.mb.operator_le(
                                        acc(e, xx(e), src_type(e), "lint", "max"),
                                        in_(e, "fmt", "int_bound"),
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
                    e.let("s", _float_lit(e, in_(e, "fmt"), e.v("d"))),
                    ret_m(
                        e,
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                cve_code(e, a(e, "cv")),
                                _lval_new(e, outer(e), e.v("s")),
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                has(e, xx(e), e.v("st"), "lint"),
                ret_m(
                    e,
                    _conv(
                        e,
                        e.if_else(
                            acc(e, xx(e), e.v("st"), "lint", "signed"),
                            e.dstr("sitofp"),
                            e.dstr("uitofp"),
                        ),
                        a(e, "cv"),
                        outer(e),
                    ),
                ),
            ),
            e.ret(_conv(e, e.s("fpext"), a(e, "cv"), outer(e))),
        ),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "lfloat"),
                    e.eq(acc(e, xx(e), a(e, "other"), "lfloat", "bits"), in_(e, "fmt", "bits")),
                )
            ),
        ),
    )
    _conv_methods(e, x)
    x.append(
        e.impl_interface(
            e.v("lt_float"),
            t(e, "ltype"),
            e.p("ir", in_(e, "fmt", "ir")),
            e.p("ssa", outer(e)),
        )
    )
    x.append(
        e.impl_interface(
            e.v("lt_float"),
            t(e, "lfloat"),
            e.p("bits", in_(e, "fmt", "bits")),
            e.p("fmt", in_(e, "fmt")),
        )
    )
    num_op(
        e,
        x,
        "lt_float",
        "add",
        NUM_IFACES,
        as_er(e, binop_body(e, e.s("fadd"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_float",
        "sub",
        NUM_IFACES,
        as_er(e, binop_body(e, e.s("fsub"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_float",
        "mul",
        NUM_IFACES,
        as_er(e, binop_body(e, e.s("fmul"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_float",
        "div",
        NUM_IFACES,
        as_er(e, binop_body(e, e.s("fdiv"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_float",
        "mod",
        NUM_IFACES,
        as_er(e, binop_body(e, e.s("frem"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_float",
        "eq",
        NUM_IFACES,
        as_er(e, cmp_body(e, e.s("oeq"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_float",
        "ne",
        NUM_IFACES,
        as_er(e, cmp_body(e, e.s("une"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_float",
        "lt",
        NUM_IFACES,
        as_er(e, cmp_body(e, e.s("olt"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_float",
        "le",
        NUM_IFACES,
        as_er(e, cmp_body(e, e.s("ole"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_float",
        "gt",
        NUM_IFACES,
        as_er(e, cmp_body(e, e.s("ogt"), _xmod(e)), cve_t(e)),
    )
    num_op(
        e,
        x,
        "lt_float",
        "ge",
        NUM_IFACES,
        as_er(e, cmp_body(e, e.s("oge"), _xmod(e)), cve_t(e)),
    )
    x.append(
        e.impl_interface(
            e.v("lt_float"),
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
                                e.p("op", e.s("fneg")),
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
        "lt_float",
        lambda rt: _xmod_in(e, rt),
        lambda r: mk(
            e,
            "lbinding",
            e.p("ty", _lv_ty(e, _lval_of(e, r))),
            e.p("ptr", _lv_mem(e, _lval_of(e, r))),
        ),
    )
    set_impl(e, x, "lt_float", _xmod(e))
    # A pointer's element place type (values.atz `deref_i`): destructor.atz follows a reference through it.
    x.append(
        e.impl_interface(
            e.v("lt_ptr"),
            e.fld(e.v("values"), "deref_i"),
            e.p("pointee", in_(e, "pointee")),
        )
    )
    self_type(
        e,
        x,
        "lt_ptr",
        e.cat(e.s("ptr("), bim0(e, ty(e), "desc", in_(e, "pointee")), e.s(")")),
        e.aspect_dispatch(
            lv(e, "ltype_id"),
            asp_id(e, "initial_bind"),
            lv(e, "lptr_id"),
            asp_id(e, "reference"),
            lv(e, "size_id"),
            *tm.thread_ids(e),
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
            asp_id(e, "bind"),
            asp_id(e, "set"),
            asp_id(e, "field"),
        ),
        body(
            e,
            e.ret(
                # Only itself: any other pointer, a function or an integer becomes this pointer type only through
                # the named conversions `ptr_cast`, `fn_to_ptr`, `ptr_to_int` and `int_to_ptr`.
                is_equal(e, xx(e), outer(e), src_type(e))
            ),
        ),
        body(
            e,
            e.let("st", cve_type(e, a(e, "cv"))),
            e.if_only(is_equal(e, xx(e), outer(e), e.v("st")), ret_m(e, ok_cve(e, a(e, "cv")))),
            e.ret(
                err_cve(
                    e,
                    loc(e),
                    e.cat(e.s("llvm: no cast to a pointer from "), ty_desc(e, e.v("st"))),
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
                    has(e, xx(e), a(e, "other"), "lptr"),
                    is_equal(
                        e,
                        xx(e),
                        in_(e, "pointee"),
                        acc(e, xx(e), a(e, "other"), "lptr", "pointee"),
                    ),
                )
            ),
        ),
    )
    x.append(e.impl_interface(e.v("lt_ptr"), t(e, "ltype"), e.p("ir", e.s("ptr")), e.p("ssa", outer(e))))
    x.append(
        e.impl_interface(
            e.v("lt_ptr"),
            t(e, "lptr"),
            e.p("pointee", in_(e, "pointee")),
            e.p(
                "at_place",
                e.mb.labeled(
                    "m",
                    e.seq(
                        # the pointee check, the pointer and the key are all taken before any failure leaves
                        *tm.deferred_m(
                            e,
                            e.mb.types_cve(),
                            (
                                "s",
                                e.if_else(
                                    has(e, xx(e), in_(e, "pointee"), "lvoid"),
                                    err_cve(e, loc(e), "cannot index a void pointer"),
                                    as_er(
                                        e,
                                        target_mb.ssa(e, xx(e), loc(e), _xmod(e), a(e, "value")),
                                        cve_t(e),
                                    ),
                                ),
                            ),
                            (
                                "k",
                                as_er(
                                    e,
                                    hf_rec(
                                        e,
                                        "h_gep_index",
                                        e.p("xx", xx(e)),
                                        e.p("loc", loc(e)),
                                        e.p("mod", _xmod(e)),
                                        e.p("key", a(e, "key")),
                                    ),
                                    cve_t(e),
                                ),
                            ),
                        ),
                        e.let("out", _insts_new(e)),
                        append_code(e, e.v("out"), cve_code(e, e.v("s"))),
                        append_code(e, e.v("out"), cve_code(e, e.v("k"))),
                        e.let(
                            "g",
                            hf_rec(
                                e,
                                "h_gep",
                                e.p("loc", loc(e)),
                                e.p("mod", _xmod(e)),
                                e.p("base", in_(e, "pointee")),
                                e.p("ptr", _lv_ref(e, _lval_of(e, e.v("s")))),
                                e.p("idx", e.list_new(lt(e, "lval"), _lval_of(e, e.v("k")))),
                            ),
                        ),
                        append_code(e, e.v("out"), cve_code(e, e.v("g"))),
                        # the element place: in memory at the gep's address
                        ret_m(
                            e,
                            ok_cve(
                                e,
                                cv_of(
                                    e,
                                    _code_of(e, e.v("out")),
                                    _lval_mem(e, in_(e, "pointee"), _lv_ref(e, _lval_of(e, e.v("g")))),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    op(e, x, "lt_ptr", "eq", as_er(e, cmp_body(e, e.s("eq"), _xmod(e)), cve_t(e)))
    op(e, x, "lt_ptr", "ne", as_er(e, cmp_body(e, e.s("ne"), _xmod(e)), cve_t(e)))
    op(
        e,
        x,
        "lt_ptr",
        "lt",
        as_er(e, cmp_body(e, e.s("ult"), _xmod(e)), cve_t(e)),
    )
    op(
        e,
        x,
        "lt_ptr",
        "le",
        as_er(e, cmp_body(e, e.s("ule"), _xmod(e)), cve_t(e)),
    )
    op(
        e,
        x,
        "lt_ptr",
        "gt",
        as_er(e, cmp_body(e, e.s("ugt"), _xmod(e)), cve_t(e)),
    )
    op(
        e,
        x,
        "lt_ptr",
        "ge",
        as_er(e, cmp_body(e, e.s("uge"), _xmod(e)), cve_t(e)),
    )
    x.append(
        e.impl_interface(
            e.v("lt_ptr"),
            op_iface(e, "add"),
            e.p(
                "add",
                body(
                    e,
                    # the base and the offset (with its integer check) are both taken before any failure leaves
                    *tm.deferred_m(
                        e,
                        e.mb.types_cve(),
                        (
                            "p",
                            as_er(
                                e,
                                target_mb.ssa(e, xx(e), loc(e), _xmod(e), a(e, "base")),
                                cve_t(e),
                            ),
                        ),
                        (
                            "i",
                            e.mb.labeled(
                                "__pai",
                                e.seq(
                                    e.let(
                                        "ir0",
                                        e.match_er(
                                            target_mb.read_ref(e, a(e, "reference")),
                                            "__irr",
                                            e.v("__irr"),
                                            e.mb.return_to("__pai", e.eresult_errs(e.mb.types_cve(), e.v("__irr"))),
                                        ),
                                    ),
                                    e.let(
                                        "i0",
                                        e.match_er(
                                            e.if_else(
                                                _is_llvm(e, xx(e), e.v("ir0")),
                                                as_er(
                                                    e,
                                                    target_mb.ssa(e, xx(e), loc(e), _xmod(e), e.v("ir0")),
                                                    cve_t(e),
                                                ),
                                                cast_value(
                                                    e,
                                                    xx(e),
                                                    loc(e),
                                                    _int_ty(e, "i64"),
                                                    e.v("ir0"),
                                                ),
                                            ),
                                            "__ir",
                                            e.v("__ir"),
                                            e.mb.return_to("__pai", e.eresult_errs(e.mb.types_cve(), e.v("__ir"))),
                                        ),
                                    ),
                                    e.if_only(
                                        e.not_(has(e, xx(e), cve_type(e, e.v("i0")), "lint")),
                                        e.mb.return_to(
                                            "__pai", err_cve(e, loc(e), "pointer offset must be an integer")
                                        ),
                                    ),
                                    e.mb.return_to("__pai", ok_cve(e, e.v("i0"))),
                                ),
                            ),
                        ),
                    ),
                    e.let("out", _insts_new(e)),
                    append_code(e, e.v("out"), cve_code(e, e.v("p"))),
                    append_code(e, e.v("out"), cve_code(e, e.v("i"))),
                    e.let(
                        "g",
                        hf_rec(
                            e,
                            "h_gep",
                            e.p("loc", loc(e)),
                            e.p("mod", _xmod(e)),
                            e.p("base", in_(e, "pointee")),
                            e.p("ptr", _lv_ref(e, _lval_of(e, e.v("p")))),
                            e.p("idx", e.list_new(lt(e, "lval"), _lval_of(e, e.v("i")))),
                        ),
                    ),
                    append_code(e, e.v("out"), cve_code(e, e.v("g"))),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                _code_of(e, e.v("out")),
                                _lval_new(e, outer(e), _lv_ref(e, _lval_of(e, e.v("g")))),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    bind_impl(
        e,
        x,
        "lt_ptr",
        lambda rt: _xmod_in(e, rt),
        lambda r: mk(
            e,
            "lbinding",
            e.p("ty", _lv_ty(e, _lval_of(e, r))),
            e.p("ptr", _lv_mem(e, _lval_of(e, r))),
        ),
    )
    set_impl(e, x, "lt_ptr", _xmod(e))
    # `at(p, i)`: the `i`th element after `p`, a place.
    target_mb.ptr_at_method(e, x, "lt_ptr", "lptr", "llvm")
    # an array initializer's element failures gather in `__aec`
    arr_fail = tm.fail_collect(e, "__aec", e.mb.return_label("__ael"))
    self_type(
        e,
        x,
        "lt_arr",
        e.cat(
            e.s("array("),
            bim0(e, ty(e), "desc", in_(e, "elem")),
            e.s(", "),
            to_str(e, in_(e, "count")),
            e.s(")"),
        ),
        # an array of elements with a zero has one (all bits clear)
        e.mb.if_of(
            [
                (
                    e.eq(a(e, "key"), lv(e, "zero_id")),
                    e.if_else(
                        has_b(e, xx(e), in_(e, "elem"), e.lower(e.fld(e.v("values"), "zero_i"))),
                        e.opt_some(e.mb.types_aspect(), outer(e)),
                        e.opt_none(e.mb.types_aspect()),
                    ),
                ),
            ],
            e.aspect_dispatch(
                lv(e, "ltype_id"),
                lv(e, "larr_id"),
                asp_id(e, "reference"),
                lv(e, "size_id"),
                lv(e, "align_id"),
                asp_id(e, "field"),
                asp_id(e, "bind"),
                asp_id(e, "initial_bind"),
                asp_id(e, "set"),
                lv(e, "parts_id"),
            ),
        ),
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), src_type(e)),
                    e.fld(target_mb.tuple_types(e, xx(e), src_type(e)), "is_some"),
                )
            ),
        ),
        body(
            e,
            e.let("st", cve_type(e, a(e, "cv"))),
            e.if_only(is_equal(e, xx(e), outer(e), e.v("st")), ret_m(e, ok_cve(e, a(e, "cv")))),
            e.let("tk", target_mb.tuple_parts(e, xx(e), loc(e), a(e, "cv"))),
            e.if_only(
                e.not_(e.fld(e.v("tk"), "is_some")),
                ret_m(e, err_cve(e, loc(e), "array initializer must be a tuple")),
            ),
            e.let(
                "elems",
                e.fld(e.v("tk"), "value"),
            ),
            e.let("parts", e.list_new(str_(e))),
            e.let("st2", e.rec(e.p("n", e.int_of(0)), e.p("bad", e.int_of(0)))),
            # every element is converted, and the count checked, before any failure leaves
            tm.gather_let(e, "__aec"),
            e.foreach(
                e.v("elems"),
                "er",
                e.seq(
                    e.mb.labeled(
                        "__ael",
                        e.seq(
                            e.let("ec", tm.unwrap_or(e, e.v("er"), arr_fail)),
                            e.let(
                                "v",
                                tm.unwrap_or(
                                    e,
                                    as_er(
                                        e,
                                        _operand(
                                            e,
                                            xx(e),
                                            loc(e),
                                            _xmod(e),
                                            in_(e, "elem"),
                                            e.v("ec"),
                                        ),
                                        cve_t(e),
                                    ),
                                    arr_fail,
                                ),
                            ),
                            e.if_only(
                                is_target_code(e, cve_code(e, e.v("v"))),
                                e.mb.set(e.fld(e.v("st2"), "bad"), num(e, 1)),
                            ),
                            push(
                                e,
                                e.v("parts"),
                                e.call_m(_xmod(e), "typed", _lval_of(e, e.v("v"))),
                            ),
                        ),
                    ),
                    e.incr(e.fld(e.v("st2"), "n")),
                ),
            ),
            e.if_only(
                e.eq(e.fld(e.v("st2"), "bad"), num(e, 1)),
                tm.fail_collect(e, "__aec", e.seq())("array initializer element is not a constant"),
            ),
            e.if_only(
                e.not_(e.eq(e.fld(e.v("st2"), "n"), in_(e, "count"))),
                tm.fail_collect(e, "__aec", e.seq())("array initializer has the wrong element count"),
            ),
            tm.fail_gathered(e, "__aec", tm.fail_ret(e)),
            e.ret(
                ok_cve(
                    e,
                    cv_of(
                        e,
                        code_none(e, loc(e)),
                        _lval_new(
                            e,
                            outer(e),
                            e.cat(e.s("["), e.join(e.v("parts"), ", "), e.s("]")),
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
                    has(e, xx(e), a(e, "other"), "larr"),
                    and_b(
                        e,
                        e.eq(
                            acc(e, xx(e), a(e, "other"), "larr", "count"),
                            in_(e, "count"),
                        ),
                        is_equal(
                            e,
                            xx(e),
                            in_(e, "elem"),
                            acc(e, xx(e), a(e, "other"), "larr", "elem"),
                        ),
                    ),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("lt_arr"),
            t(e, "ltype"),
            e.p(
                "ir",
                e.cat(
                    e.s("["),
                    to_str(e, in_(e, "count")),
                    e.s(" x "),
                    _ir_fn(e, _ir_arg_xx(e), _ir_arg_mod(e), in_(e, "elem")),
                    e.s("]"),
                ),
            ),
            e.p("ssa", outer(e)),
        )
    )
    x.append(
        e.impl_interface(
            e.v("lt_arr"),
            t(e, "larr"),
            e.p("elem", in_(e, "elem")),
            e.p("count", in_(e, "count")),
        )
    )
    bind_impl(
        e,
        x,
        "lt_arr",
        lambda rt: _xmod_in(e, rt),
        lambda r: mk(
            e,
            "lbinding",
            e.p("ty", _lv_ty(e, _lval_of(e, r))),
            e.p("ptr", _lv_mem(e, _lval_of(e, r))),
        ),
    )
    set_impl(e, x, "lt_arr", _xmod(e))
    _arr_layout(e, x)
    _zero_impl(e, x, "lt_arr")
    _arr_parts(e, x)
    # `a.at(i)`: element `i` of an addressable array (a place); an array has no fields
    target_mb.method_type(e, x, "lt_arr_at", "llvm array at", fields=(e.p("arr", ty(e)),), tracked=True)
    x.append(
        e.impl_interface(
            e.v("lt_arr_at"),
            asp_iface(e, "function"),
            e.p(
                "call",
                body(
                    e,
                    e.let("av", cv_of(e, cve_code(e, a(e, "function")), cve_value(e, target_mb.recv_of(e)))),
                    # the array's addressability and the index are both checked before any failure leaves
                    *tm.deferred_m(
                        e,
                        e.mb.types_cve(),
                        (
                            "addr",
                            e.if_else(
                                _lv_is_mem(e, _lval_of(e, e.v("av"))),
                                ok_cve(e, e.v("av")),
                                err_cve(e, loc(e), "array value is not addressable"),
                            ),
                        ),
                        (
                            "k",
                            as_er(
                                e,
                                hf_rec(
                                    e,
                                    "h_gep_index",
                                    e.p("xx", xx(e)),
                                    e.p("loc", loc(e)),
                                    e.p("mod", _xmod(e)),
                                    e.p("key", a(e, "argument")),
                                ),
                                cve_t(e),
                            ),
                        ),
                    ),
                    e.let("p", _lv_mem(e, _lval_of(e, e.v("addr")))),
                    e.let("out", _insts_new(e)),
                    append_code(e, e.v("out"), cve_code(e, e.v("addr"))),
                    e.let("i32", _int_ty(e, "i32")),
                    append_code(e, e.v("out"), cve_code(e, e.v("k"))),
                    e.let(
                        "g",
                        hf_rec(
                            e,
                            "h_gep",
                            e.p("loc", loc(e)),
                            e.p("mod", _xmod(e)),
                            e.p("base", in_(e, "arr")),
                            e.p("ptr", e.v("p")),
                            e.p(
                                "idx",
                                e.list_new(
                                    lt(e, "lval"),
                                    _lval_new(e, e.v("i32"), e.s("0")),
                                    _lval_of(e, e.v("k")),
                                ),
                            ),
                        ),
                    ),
                    append_code(e, e.v("out"), cve_code(e, e.v("g"))),
                    e.let("r", _lv_ref(e, _lval_of(e, e.v("g")))),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of(
                                e,
                                _code_of(e, e.v("out")),
                                _lval_mem(e, acc(e, xx(e), in_(e, "arr"), "larr", "elem"), e.v("r")),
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
            e.v("lt_arr_at"),
            e.fld(e.v("values"), "mkind_i"),
            e.p(
                "method_kinds",
                e.rec(
                    e.p("self", e.call(e.lower(e.fld(e.v("values"), "ms_inherit")), e.rec())),
                    e.p("result", e.call(e.lower(e.fld(e.v("values"), "mr_borrow")), e.rec())),
                ),
            ),
        )
    )
    target_mb.method_fields(e, x, "lt_arr", [("at", "lt_arr_at", [e.p("arr", outer(e))])])
    # a struct initializer's field failures gather in `__sfc`
    struct_fail = tm.fail_collect(e, "__sfc", e.mb.return_label("__sfl"))
    self_type(
        e,
        x,
        "lt_struct",
        e.cat(e.s("struct "), in_(e, "name")),
        e.aspect_dispatch(
            lv(e, "ltype_id"),
            lv(e, "lstruct_id"),
            asp_id(e, "reference"),
            lv(e, "zero_id"),
            asp_id(e, "field"),
            asp_id(e, "bind"),
            asp_id(e, "initial_bind"),
            asp_id(e, "set"),
            lv(e, "parts_id"),
        ),
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), src_type(e)),
                    has_b(e, xx(e), src_type(e), asp_iface(e, "record")),
                )
            ),
        ),
        body(
            e,
            e.let("st", cve_type(e, a(e, "cv"))),
            e.if_only(is_equal(e, xx(e), outer(e), e.v("st")), ret_m(e, ok_cve(e, a(e, "cv")))),
            e.let("rk", lookup(e, xx(e), e.v("st"), asp_iface(e, "record"))),
            e.if_only(
                e.not_(e.fld(e.v("rk"), "is_some")),
                ret_m(e, err_cve(e, loc(e), "struct initializer must be a record")),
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
                        e.p("value", cve_value(e, a(e, "cv"))),
                    ),
                ),
            ),
            e.let("parts", e.list_new(str_(e))),
            e.let("bad", e.rec(e.p("v", e.int_of(0)))),
            # every field is taken and converted before any failure leaves
            tm.gather_let(e, "__sfc"),
            e.foreach(
                in_(e, "fields"),
                "f0",
                e.mb.labeled(
                    "__sfl",
                    e.seq(
                        e.let("f", e.v("f0")),
                        e.let(
                            "ec",
                            tm.unwrap_or(
                                e,
                                e.call_m(
                                    e.v("fields"),
                                    "get",
                                    e.call_m(e.v("f"), "key", e.tup()),
                                ),
                                struct_fail,
                            ),
                        ),
                        e.let(
                            "v",
                            tm.unwrap_or(
                                e,
                                as_er(
                                    e,
                                    _operand(
                                        e,
                                        xx(e),
                                        loc(e),
                                        _xmod(e),
                                        e.call_m(e.v("f"), "ty", e.tup()),
                                        e.v("ec"),
                                    ),
                                    cve_t(e),
                                ),
                                struct_fail,
                            ),
                        ),
                        e.if_only(
                            is_target_code(e, cve_code(e, e.v("v"))),
                            e.mb.set(e.fld(e.v("bad"), "v"), num(e, 1)),
                        ),
                        push(
                            e,
                            e.v("parts"),
                            e.call_m(_xmod(e), "typed", _lval_of(e, e.v("v"))),
                        ),
                    ),
                ),
            ),
            e.if_only(
                e.eq(e.fld(e.v("bad"), "v"), num(e, 1)),
                tm.fail_collect(e, "__sfc", e.seq())("struct initializer field is not a constant"),
            ),
            tm.fail_gathered(e, "__sfc", tm.fail_ret(e)),
            e.ret(
                ok_cve(
                    e,
                    cv_of(
                        e,
                        code_none(e, loc(e)),
                        _lval_new(
                            e,
                            outer(e),
                            e.cat(e.s("{ "), e.join(e.v("parts"), ", "), e.s(" }")),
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
                    has(e, xx(e), a(e, "other"), "lstruct"),
                    e.eq(acc(e, xx(e), a(e, "other"), "lstruct", "name"), in_(e, "name")),
                )
            ),
        ),
    )
    _struct_shape_impls(e, x, "lt_struct", in_(e, "tail"))
    set_impl(e, x, "lt_struct", _xmod(e))
    _struct_parts(e, x)
    _zero_impl(e, x, "lt_struct")
    _frame_type(e, x)
    x.append(
        e.impl_interface(
            e.v("lt_struct"),
            asp_iface(e, "field"),
            e.p(
                "field",
                body(
                    e,
                    e.let("sl", _lval_of(e, a(e, "value"))),
                    e.if_only(
                        e.not_(_lv_is_mem(e, e.v("sl"))),
                        ret_m(e, err_cve(e, loc(e), "struct value is not addressable")),
                    ),
                    e.let("out", _insts_new(e)),
                    append_code(e, e.v("out"), cve_code(e, a(e, "value"))),
                    e.let(
                        "g",
                        unwrap_cve_m(
                            e,
                            as_er(
                                e,
                                hf_rec(
                                    e,
                                    "h_gep_field",
                                    e.p("xx", xx(e)),
                                    e.p("loc", loc(e)),
                                    e.p("mod", _xmod(e)),
                                    e.p("st", outer(e)),
                                    e.p("ptr", _lv_mem(e, e.v("sl"))),
                                    e.p("key", a(e, "key")),
                                ),
                                cve_t(e),
                            ),
                        ),
                    ),
                    append_code(e, e.v("out"), cve_code(e, e.v("g"))),
                    e.ret(ok_cve(e, cv_of(e, _code_of(e, e.v("out")), _lval_of(e, e.v("g"))))),
                ),
            ),
        )
    )
    _tuple_type(e, x)
    tm.composite_elem(e, x, "lt_tuple")
    self_type(
        e,
        x,
        "lt_fn",
        e.s("fn"),
        e.aspect_dispatch(lv(e, "ltype_id"), lv(e, "lfn_id"), asp_id(e, "function"), *tm.thread_ids(e)),
        body(e, e.ret(is_equal(e, xx(e), outer(e), src_type(e)))),
        body(e, e.ret(ok_cve(e, a(e, "cv")))),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.if_only(e.not_(has(e, xx(e), a(e, "other"), "lfn")), ret_m(e, dfalse(e))),
            e.if_only(
                e.not_(
                    e.eq(
                        im0(e, "lfn", "varargs", asp(e, xx(e), a(e, "other"), "lfn")),
                        in_(e, "varargs"),
                    )
                ),
                ret_m(e, dfalse(e)),
            ),
            e.if_only(
                e.not_(
                    is_equal(
                        e,
                        xx(e),
                        in_(e, "ret"),
                        im0(e, "lfn", "ret", asp(e, xx(e), a(e, "other"), "lfn")),
                    )
                ),
                ret_m(e, dfalse(e)),
            ),
            e.let("ot", im0(e, "lfn", "throws", asp(e, xx(e), a(e, "other"), "lfn"))),
            e.if_only(
                e.not_(e.eq(e.fld(in_(e, "throws"), "is_some"), e.fld(e.v("ot"), "is_some"))),
                ret_m(e, dfalse(e)),
            ),
            e.if_only(
                e.fld(in_(e, "throws"), "is_some"),
                e.if_only(
                    e.not_(is_equal(e, xx(e), e.fld(in_(e, "throws"), "value"), e.fld(e.v("ot"), "value"))),
                    ret_m(e, dfalse(e)),
                ),
            ),
            e.let("om", e.map_new(str_(e), ty(e))),
            e.let("on", e.rec(e.p("v", e.int_of(0)))),
            e.foreach(
                im0(e, "lfn", "params", asp(e, xx(e), a(e, "other"), "lfn")),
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
            e.v("lt_fn"),
            t(e, "ltype"),
            e.p(
                "ir",
                e.cat(
                    _ir_fn(
                        e, _ir_arg_xx(e), _ir_arg_mod(e), exc.abi_ret(e, _ir_arg_xx(e), in_(e, "ret"), in_(e, "throws"))
                    ),
                    e.s(" ("),
                    hf_rec(
                        e,
                        "h_params_ir",
                        e.p("xx", _ir_arg_xx(e)),
                        e.p("mod", _ir_arg_mod(e)),
                        e.p("ty", outer(e)),
                    ),
                    e.s(")"),
                ),
            ),
            e.p("ssa", outer(e)),
        )
    )
    x.append(
        e.impl_interface(
            e.v("lt_fn"),
            t(e, "lfn"),
            e.p("params", in_(e, "params")),
            e.p("ret", in_(e, "ret")),
            e.p("varargs", in_(e, "varargs")),
            e.p("throws", in_(e, "throws")),
        )
    )
    _fn_call_impl(
        e,
        x,
        "lt_fn",
        in_(e, "params"),
        in_(e, "ret"),
        in_(e, "varargs"),
        in_(e, "throws"),
        [
            append_code(e, e.v("out"), cve_code(e, a(e, "function"))),
            e.let("fnv", _lval_of(e, a(e, "function"))),
        ],
        False,
    )
    self_type(
        e,
        x,
        "lt_void",
        e.s("void"),
        e.aspect_dispatch(lv(e, "ltype_id"), lv(e, "lvoid_id")),
        body(e, e.ret(is_equal(e, xx(e), outer(e), src_type(e)))),
        body(e, e.ret(ok_cve(e, a(e, "cv")))),
        no_cast_to(e),
        cast_to_panic(e),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "lvoid"))),
    )
    x.append(e.impl_interface(e.v("lt_void"), t(e, "ltype"), e.p("ir", e.s("void")), e.p("ssa", outer(e))))
    x.append(e.impl_interface(e.v("lt_void"), t(e, "lvoid")))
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
    ids.append(lv(e, "lgtype_m_id"))
    ids.append(asp_id(e, "set"))
    ids.append(asp_id(e, "bind"))
    ids.append(asp_id(e, "function"))
    ids.append(asp_id(e, "field"))
    for op_ in bin_ops:
        ids.append(op_id(e, op_))
    for op_ in un_ops:
        ids.append(op_id(e, op_))
    self_type(
        e,
        x,
        "lt_global",
        e.cat(
            e.if_else(in_(e, "mem"), e.dstr("global("), e.s("const(")),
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
            e.ret(cast_value(e, xx(e), loc(e), a(e, "dest_type"), _gval(e, a(e, "cv")))),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "lgtype_m"),
                    and_b(
                        e,
                        e.eq(
                            in_(e, "ref"),
                            acc(e, xx(e), a(e, "other"), "lgtype_m", "ref"),
                        ),
                        and_b(
                            e,
                            e.eq(
                                in_(e, "mem"),
                                acc(e, xx(e), a(e, "other"), "lgtype_m", "mem"),
                            ),
                            is_equal(
                                e,
                                xx(e),
                                in_(e, "base"),
                                acc(e, xx(e), a(e, "other"), "lgtype_m", "base"),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    x.append(
        e.impl_interface(e.v("lt_global"), e.mb.eval_aspect_bind(), e.p("bind", target_mb.bind_empty(e, "lebinding")))
    )
    x.append(
        e.impl_interface(
            e.v("lt_global"),
            t(e, "lgtype_m"),
            e.p("ref", in_(e, "ref")),
            e.p("base", in_(e, "base")),
            e.p("mem", in_(e, "mem")),
        )
    )
    x.append(
        e.impl_interface(
            e.v("lt_global"),
            e.mb.eval_aspect_set(),
            e.p(
                "set",
                body(
                    e,
                    e.if_only(
                        e.not_(in_(e, "mem")),
                        ret_m(e, err_cve(e, loc(e), "cannot assign to a constant global")),
                    ),
                    # a global holding a value that drops is a raw place
                    e.if_only(
                        has_b(e, xx(e), in_(e, "base"), drop_i(e)),
                        ret_m(e, target_mb.raw_place_refused(e, in_(e, "base"))),
                    ),
                    e.ret(
                        as_er(
                            e,
                            hf_rec(
                                e,
                                "h_set",
                                e.p("xx", xx(e)),
                                e.p("loc", loc(e)),
                                e.p("mod", _xmod(e)),
                                e.p("ty", in_(e, "base")),
                                e.p("self", _gval(e, a(e, "target"))),
                                e.p("value", a(e, "value")),
                            ),
                            cve_t(e),
                        )
                    ),
                ),
            ),
        )
    )
    for op_ in bin_ops:
        x.append(
            e.impl_interface(
                e.v("lt_global"),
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
                                    e.p("base", _gval(e, a(e, "base"))),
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
                e.v("lt_global"),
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
                                    e.p("base", _gval(e, a(e, "base"))),
                                ),
                            )
                        ),
                    ),
                ),
            )
        )
    x.append(
        e.impl_interface(
            e.v("lt_global"),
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
                                e.p("function", _gval(e, a(e, "function"))),
                                e.p("argument", a(e, "argument")),
                            ),
                        )
                    ),
                ),
            ),
            # The symbol's function throws what its base type does.
            e.p(
                "exception_type",
                bim(
                    e,
                    asp_iface(e, "function"),
                    "exception_type",
                    lookup_v(e, xx(e), in_(e, "base"), asp_iface(e, "function")),
                    e.rec(e.p("xx", xx(e)), e.p("loc", loc(e)), e.p("function", _gval(e, a(e, "function")))),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("lt_global"),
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
                                e.p("value", _gval(e, a(e, "value"))),
                                e.p("key", a(e, "key")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    _def_extern_type(e, x)
    _def_asm_type(e, x)
    _def_atomic_type(e, x)
    accessor(e, x, "lbinding", "ty", ty(e))
    accessor(e, x, "lbinding", "ptr", str_(e))
    method(
        e,
        x,
        "lbinding",
        "val",
        e.tup(),
        _lval_t(e),
        _lval_mem(e, in_(e, "ty"), in_(e, "ptr")),
    )
    binding_impl(
        e,
        x,
        "lbinding",
        ok_cve(e, cv_of(e, a(e, "code"), _lval_mem(e, in_(e, "ty"), in_(e, "ptr")))),
        binding_drop_body(e),
    )
    binding_impl(
        e,
        x,
        "lbinding_none",
        e.mb.panic(e.s("llvm: unit binding has no value")),
        e.eresult_ok(e.mb.types_code(), code_none(e, loc(e))),
    )
    marker_type(
        e,
        x,
        "lunit",
        "unit",
        "lunit_m",
        e.aspect_dispatch(lv(e, "lunit_m_id"), asp_id(e, "bind")),
    )
    x.append(e.impl_interface(e.v("lunit"), t(e, "lunit_m")))
    x.append(
        e.impl_interface(
            e.v("lunit"),
            e.mb.eval_aspect_bind(),
            e.p(
                "bind",
                e.eresult_ok(
                    e.mb.types_bind_result(),
                    e.call(
                        e.mb.eval_bind_result(),
                        e.rec(
                            e.p("code", code_none(e, loc(e))),
                            e.p("binding", mk_arg(e, "lbinding_none", e.tup())),
                        ),
                    ),
                ),
            ),
        )
    )

    # The range methods: `iter` a copy of the range (a fresh iteration), `step` moves to the next element
    # (false past the end), `get` the current element.
    def range_method(name):
        tv = graft(e, e.v("tv"))
        if name == "iter":
            return e.mb.as_(tv, e.lower(in_(e, "ht")))
        if name == "step":
            return e.mb.labeled(
                "step",
                e.seq(
                    e.let("i", e.mb.field(tv, e.n(0))),
                    e.mb.set(e.mb.field(tv, e.n(0)), e.mb.operator_add(e.v("i"), e.n(1))),
                    e.mb.set(e.mb.field(tv, e.n(2)), e.v("i")),
                    e.mb.return_to("step", e.mb.operator_lt(e.v("i"), e.mb.field(tv, e.n(1)))),
                ),
            )
        if name == "get":
            return e.mb.field(tv, e.n(2))
        raise AssertionError(name)

    target_mb.handle_methods(
        e,
        x,
        "lrange_t",
        "lrange_m",
        [("elem", ty(e)), ("under", ty(e))],
        RANGE_METHODS,
        range_method,
        prelude=lambda: [e.let("tv", target_mb.retag_values(e, e.v("recv"), e.v("under")))],
    )
    self_type(
        e,
        x,
        "lloop_t",
        e.s("loop"),
        e.aspect_dispatch(lv(e, "lloop_m_id"), asp_id(e, "field"), asp_id(e, "bind")),
        can_cast_from_self(e),
        cast_from_self(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "lloop_m"))),
    )
    x.append(e.impl_interface(e.v("lloop_t"), t(e, "lloop_m")))
    x.append(
        e.impl_interface(
            e.v("lloop_t"),
            e.mb.eval_aspect_bind(),
            e.p("bind", target_mb.bind_empty(e, "lebinding")),
        )
    )
    self_type(
        e,
        x,
        "ltrap_t",
        e.s("trap"),
        e.aspect_dispatch(lv(e, "ltrap_m_id"), asp_id(e, "function"), asp_id(e, "bind")),
        target_mb.no_cast_from(e),
        target_mb.cast_from_panic(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "ltrap_m"))),
    )
    x.append(e.impl_interface(e.v("ltrap_t"), t(e, "ltrap_m")))
    x.append(
        e.impl_interface(
            e.v("ltrap_t"),
            e.mb.eval_aspect_bind(),
            e.p("bind", target_mb.bind_empty(e, "lebinding")),
        )
    )
    x.append(
        e.impl_interface(
            e.v("ltrap_t"),
            asp_iface(e, "function"),
            e.p(
                "call",
                body(
                    e,
                    e.let("out", _insts_new(e)),
                    push(
                        e,
                        e.v("out"),
                        mk(
                            e,
                            "linst",
                            e.p("k", e.call(e.lower_v("li_trap"), e.tup())),
                            e.p("loc", e.opt_some(loc_t(e), loc(e))),
                        ),
                    ),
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
    # The loop's iterator protocol: it is its own iterator, always steps, and yields the unit.
    target_mb.unit_iterator_methods(
        e,
        x,
        "lloop_t",
        "loop",
        lambda: e.call(e.eval_builtin("value_empty"), mk_arg(e, "lunit", e.tup())),
    )
    x.append(
        e.impl_interface(
            e.v("ltarget"),
            e.mb.eval_target(),
            # The exception hooks (`initial_bind`, `cast_exception`, `exc_cleanup`, `guarded`, `try_catch_finally`).
            *exc.target_hooks(e),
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
                            lt(e, "linst"),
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
                    push(e, e.v("out"), _label_inst(e, e.call_m(_mod(e), "label_of", a(e, "dest")))),
                    e.if_only(
                        e.not_(e.fld(a(e, "argument"), "is_some")),
                        ret_m(e, e.eresult_ok(cve_t(e), cv_no(e, _code_of(e, e.v("out"))))),
                    ),
                    # the carried value, loaded from the landing's slot: a value of the block's result type
                    e.let("ty", e.fld(a(e, "argument"), "value")),
                    e.let("r", _fresh(e, _mod(e))),
                    push(
                        e,
                        e.v("out"),
                        _load_inst(e, loc(e), e.v("r"), e.v("ty"), _exit_slot(e, a(e, "dest"), e.v("ty"))),
                    ),
                    e.ret(e.eresult_ok(cve_t(e), cv_of(e, _code_of(e, e.v("out")), _lval_new(e, e.v("ty"), e.v("r"))))),
                ),
            ),
            structural_exits(e)[0],
            structural_exits(e)[1],
            # A runtime value leaving a block is carried to its landing (stored in the landing's slot there); a
            # declaration (a global's or a function's) as the value it names.
            # A value leaving a block is read now, as an operand (a place of a binding the block drops is read before
            # the drop; a declaration's stand-in as the value it names), so the landing is typed with the base type.
            tm.exit_value_hook(
                e,
                lambda cv: _is_llvm(e, xx(e), cv),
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
                                has(e, xx(e), cve_type(e, cv), "lgtype_m"),
                                acc(e, xx(e), cve_type(e, cv), "lgtype_m", "base"),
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
                    # the carried value, stored in the landing's slot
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
                    push(
                        e,
                        e.v("out"),
                        _store_inst(e, loc(e), _lval_of(e, e.v("v")), _exit_slot(e, a(e, "dest"), e.v("ty"))),
                    ),
                    push(e, e.v("out"), e.v("br")),
                    e.ret(e.eresult_ok(code_t(e), _code_of(e, e.v("out")))),
                ),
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
                        _label_inst(e, e.call_m(_mod(e), "label_of", a(e, "key"))),
                    ),
                    append_code(e, e.v("out"), a(e, "cleanup")),
                    # a carried value moves on to the next landing's slot
                    e.if_only(
                        e.fld(a(e, "argument"), "is_some"),
                        e.seq(
                            e.let("ty", e.fld(a(e, "argument"), "value")),
                            e.let("r", _fresh(e, _mod(e))),
                            push(
                                e,
                                e.v("out"),
                                _load_inst(e, loc(e), e.v("r"), e.v("ty"), _exit_slot(e, a(e, "key"), e.v("ty"))),
                            ),
                            push(
                                e,
                                e.v("out"),
                                _store_inst(
                                    e, loc(e), _lval_new(e, e.v("ty"), e.v("r")), _exit_slot(e, a(e, "next"), e.v("ty"))
                                ),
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
                        has(e, xx(e), e.v("ft"), "lvoid"),
                        e.seq(
                            e.if_only(
                                _is_llvm(e, xx(e), a(e, "cv")),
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
                    e.foreach(
                        a(e, "lower_values"),
                        "__l",
                        e.if_only(
                            or_b(
                                e,
                                is_target_code(e, cve_code(e, e.v("__l"))),
                                e.not_(cve_has(e, e.v("__l"))),
                            ),
                            ret_m(
                                e,
                                err_cve(
                                    e,
                                    loc(e),
                                    "llvm target: a nested stage may lower constants only",
                                ),
                            ),
                        ),
                    ),
                    e.foreach(
                        a(e, "graft_values"),
                        "__g",
                        ret_m(
                            e,
                            err_cve(e, loc(e), "llvm target: a nested stage may not graft"),
                        ),
                    ),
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
            e.p(
                "condition",
                body(
                    e,
                    e.ret(
                        as_er(
                            e,
                            _operand(e, xx(e), loc(e), _mod(e), _int_ty(e, "i1"), a(e, "cv")),
                            cve_t(e),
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
                    e.let("head", _fresh_label(e, e.v("mod"))),
                    push(e, e.v("out"), _br_inst(e, e.v("head"))),
                    push(e, e.v("out"), _label_inst(e, e.v("head"))),
                    append_code(e, e.v("out"), cve_code(e, a(e, "body"))),
                    e.if_only(
                        e.not_(cve_ended(e, a(e, "body"))),
                        push(e, e.v("out"), _br_inst(e, e.v("head"))),
                    ),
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
            e.p("match", match_hook(e, _arms_body)),
        )
    )
    x.append(e.let("llvm_b", e.def_func(e.v("d"), "llvm")))
    x.append(
        e.func_impl(
            e.v("llvm_b"),
            t(e, "lcell"),
            e.option_type_some(t(e, "lmod")),
            e.mb.opt_none_type(),
            e.stage(e.seq(*_mod_new_stmts(e, target_mb.fresh_unique(e), e.v("arg")), e.ret(e.v("m")))),
        )
    )
    _data_defs(e, x)
    accessor(e, x, "lparam", "ty", ty(e))
    accessor(e, x, "lparam", "ptr", str_(e))
    accessor(e, x, "lparam", "parts", e.list_type(t(e, "lparam")))
    _initial_bind_impl(e, x, "lt_int")
    _initial_bind_impl(e, x, "lt_float")
    _initial_bind_impl(e, x, "lt_ptr")
    _initial_bind_impl(e, x, "lt_arr")
    _initial_bind_impl(e, x, "lt_struct")
    _initial_bind_impl(e, x, "lt_fn")
    _initial_bind_impl(e, x, "lt_void")

    # The unsafe conversions, named: a pointer to another pointer type and a function to a pointer (retags, every
    # pointer being `ptr`), a pointer to an address-sized integer (`ptrtoint`, the architecture's `isize` width) and
    # one to a pointer (`inttoptr`).
    def base_of(ty_):
        return e.if_else(has(e, xx(e), ty_, "lgtype_m"), acc(e, xx(e), ty_, "lgtype_m", "base"), ty_)

    def lptr(ty_):
        return has(e, xx(e), base_of(ty_), "lptr")

    def in_memory(ty_):
        # An in-memory global (`global(T)`): its reference is a pointer to its storage.
        return and_b(e, has(e, xx(e), ty_, "lgtype_m"), acc(e, xx(e), ty_, "lgtype_m", "mem"))

    def ptr_src(ty_):
        return or_b(e, lptr(ty_), in_memory(ty_))

    def lfn(ty_):
        return has(e, xx(e), base_of(ty_), "lfn")

    def laddr(ty_):
        return and_b(
            e,
            has(e, xx(e), base_of(ty_), "lint"),
            e.eq(acc(e, xx(e), base_of(ty_), "lint", "bits"), e.fld(lv(e, "arch"), "isize", "bits")),
        )

    def fn_ref(cv, to):
        # A function dependency's symbol (by identity; its unit joins the assembly) is the pointer; a declared function
        # (a global naming its symbol) is its symbol; any other function is a reference (as in a global initializer,
        # where there is no module to emit into): the same reference under the pointer type.
        st = cve_type(e, cv)

        def dep(f):
            return acc(e, xx(e), st, "lfdep_m", f)

        return e.mb.labeled(
            "fr",
            e.seq(
                e.if_only(
                    has(e, xx(e), st, "lfdep_m"),
                    e.seq(
                        # the dependency's unit is compiled already (its cell); a reference records the cell in the
                        # builder's uses (the assembler takes the unit from it) and is the symbol by identity; the
                        # body's compile errors are this reference's
                        e.let("__fc", dep("cell")),
                        e.if_only(
                            e.not_(e.eq(e.fld(e.call_m(e.v("__fc"), "errs", e.tup()), "len"), e.int_of(0))),
                            e.mb.return_to("fr", e.eresult_errs(cve_t(e), e.call_m(e.v("__fc"), "errs", e.tup()))),
                        ),
                        e.call_m(_xmod(e), "use_cell", e.rec(e.p("cell", e.v("__fc")), e.p("loc", loc(e)))),
                        e.mb.return_to(
                            "fr",
                            ok_cve(
                                e,
                                cv_of(
                                    e,
                                    cve_code(e, cv),
                                    _lval_new(e, to, e.cat(e.s("@"), dep("sym"))),
                                ),
                            ),
                        ),
                    ),
                ),
                e.if_only(
                    has(e, xx(e), st, "lgtype_m"),
                    e.mb.return_to(
                        "fr",
                        ok_cve(e, cv_of(e, cve_code(e, cv), _lval_new(e, to, acc(e, xx(e), st, "lgtype_m", "ref")))),
                    ),
                ),
                e.mb.return_to(
                    "fr", ok_cve(e, cv_of(e, cve_code(e, cv), _lval_new(e, to, _lv_ref(e, _lval_of(e, cv)))))
                ),
            ),
        )

    def loaded(cv, make):
        # The value as its base type (a global or constant reference cast to its base: a load, or the reference as
        # a plain value), then converted.
        return tm.loaded_as(e, base_of(cve_type(e, cv)), cv, make)

    def ptr_cast(cv, to):
        # An in-memory global's address is its reference under the pointer type (no load); anything else is the
        # pointer value retagged.
        return e.if_else(
            in_memory(cve_type(e, cv)),
            ok_cve(
                e,
                cv_of(
                    e,
                    cve_code(e, cv),
                    _lval_new(e, to, acc(e, xx(e), cve_type(e, cv), "lgtype_m", "ref")),
                ),
            ),
            loaded(cv, lambda v: retag_cv(e, v, to, _xmod(e))),
        )

    target_mb.named_conv(e, x, "ptr_cast_b", "llvm.ptr_cast", ptr_src, lptr, ptr_cast)
    target_mb.named_conv(
        e, x, "fn_to_ptr_b", "llvm.fn_to_ptr", lambda t_: or_b(e, lfn(t_), has(e, xx(e), t_, "lfdep_m")), lptr, fn_ref
    )

    # The address of a place in memory (a struct, array, number or pointer binding, field or element, a composite at
    # its one slot, a slot not yet bound such as a coroutine frame `new` made: `_lv_place`) under a pointer type; a
    # value not in memory (a register, a literal) has none.
    def aggregate(ty_):
        return functools.reduce(
            lambda acc, kind: or_b(e, acc, has(e, xx(e), ty_, kind)),
            ["larr", "lint", "lfloat", "lptr"],
            has(e, xx(e), ty_, "lstruct"),
        )

    def addr_of(cv, to):
        return e.match_of(
            _lv_place(e, _lval_of(e, cv)),
            "__ap",
            None,
            e.p("some", ok_cve(e, cv_of(e, cve_code(e, cv), _lval_new(e, to, e.v("__ap"))))),
            e.p("none", err_cve(e, loc(e), "llvm.addr_of: the value is not in memory")),
        )

    target_mb.named_conv(e, x, "addr_of_b", "llvm.addr_of", aggregate, lptr, addr_of)
    # A pointer value under a function type (a retag): calling it is an indirect call through the address.
    target_mb.named_conv(
        e,
        x,
        "ptr_to_fn_b",
        "llvm.ptr_to_fn",
        lptr,
        lfn,
        lambda cv, to: loaded(cv, lambda v: retag_cv(e, v, to, _xmod(e))),
    )

    # `num_cast`: the C conversion between numeric types, named once at the site instead of per rule: integers wrap
    # (truncate, or extend by the source's signedness), floats truncate toward zero into integers, integers and
    # floats round into floats; a constant converts losslessly or not at all.
    def numeric(ty_):
        return or_b(e, has(e, xx(e), ty_, "lint"), has(e, xx(e), ty_, "lfloat"))

    def num_src(ty_):
        return or_b(e, is_const(e, xx(e), ty_), numeric(base_of(ty_)))

    def num_cast(cv, to):
        v = e.v("__nv")
        st = e.v("__st")

        def when(cond, result):
            return e.if_only(cond, e.mb.return_to("n", result))

        return e.mb.labeled(
            "n",
            e.seq(
                e.if_only(
                    is_const(e, xx(e), cve_type(e, cv)),
                    e.mb.return_to("n", cast_value(e, xx(e), loc(e), to, cv)),
                ),
                e.let("__pty", base_of(cve_type(e, cv))),
                e.let(
                    "__bv",
                    unwrap_cve_m(e, cast_value(e, xx(e), loc(e), e.v("__pty"), cv)),
                ),
                # The operand as an SSA value (a place is loaded).
                e.let(
                    "__nv",
                    unwrap_cve_m(
                        e,
                        as_er(
                            e,
                            target_mb.ssa(e, xx(e), loc(e), _xmod(e), e.v("__bv")),
                            cve_t(e),
                        ),
                    ),
                ),
                e.let("__st", cve_type(e, v)),
                e.if_only(
                    and_b(e, has(e, xx(e), st, "lint"), has(e, xx(e), to, "lint")),
                    e.seq(
                        e.let("__sb", cv_bits(e, st, "lint")),
                        e.let("__tb", acc(e, xx(e), to, "lint", "bits")),
                        when(e.eq(e.v("__sb"), e.v("__tb")), retag_cv(e, v, to, _xmod(e))),
                        when(
                            e.mb.operator_gt(e.v("__sb"), e.v("__tb")),
                            _conv(e, e.s("trunc"), v, to),
                        ),
                        e.mb.return_to(
                            "n",
                            _conv(
                                e,
                                e.if_else(
                                    acc(e, xx(e), st, "lint", "signed"),
                                    e.dstr("sext"),
                                    e.dstr("zext"),
                                ),
                                v,
                                to,
                            ),
                        ),
                    ),
                ),
                when(
                    and_b(e, has(e, xx(e), st, "lfloat"), has(e, xx(e), to, "lint")),
                    _conv(
                        e,
                        e.if_else(
                            acc(e, xx(e), to, "lint", "signed"),
                            e.dstr("fptosi"),
                            e.dstr("fptoui"),
                        ),
                        v,
                        to,
                    ),
                ),
                when(
                    and_b(e, has(e, xx(e), st, "lint"), has(e, xx(e), to, "lfloat")),
                    _conv(
                        e,
                        e.if_else(
                            acc(e, xx(e), st, "lint", "signed"),
                            e.dstr("sitofp"),
                            e.dstr("uitofp"),
                        ),
                        v,
                        to,
                    ),
                ),
                e.let("__fb", cv_bits(e, st, "lfloat")),
                e.let("__ftb", acc(e, xx(e), to, "lfloat", "bits")),
                when(e.eq(e.v("__fb"), e.v("__ftb")), retag_cv(e, v, to, _xmod(e))),
                when(
                    e.mb.operator_gt(e.v("__fb"), e.v("__ftb")),
                    _conv(e, e.s("fptrunc"), v, to),
                ),
                e.mb.return_to("n", _conv(e, e.s("fpext"), v, to)),
            ),
        )

    target_mb.named_conv(e, x, "num_cast_b", "llvm.num_cast", num_src, numeric, num_cast)
    target_mb.named_conv(
        e,
        x,
        "ptr_to_int_b",
        "llvm.ptr_to_int",
        lptr,
        laddr,
        lambda cv, to: loaded(cv, lambda v: _conv(e, e.s("ptrtoint"), v, to)),
    )
    target_mb.named_conv(
        e,
        x,
        "int_to_ptr_b",
        "llvm.int_to_ptr",
        laddr,
        lptr,
        lambda cv, to: _conv(e, e.s("inttoptr"), cv, to),
    )
    # The type and dependency factories as const functions: constants in, constants out; the host
    # functions (`h_<name>`) are for other libraries' host code.
    lfield_spec = (
        "tuple",
        ("obj", e.lower(tm.t(e, "lfield"))),
        e.lower(tm.t(e, "lfield")),
    )
    tm.const_factory(
        e,
        x,
        "field_b",
        "llvm.field",
        e.v("c_field"),
        ("rec", [("key", "key"), ("ty", "type")]),
        result=("obj", tm.up(e, tm.t(e, "lfield"), 2)),
    )
    for name, spec in [
        ("ptr", "type"),
        ("tuple", ("tuple", "type", tm.ty(e))),
        ("record", ("keyed", "type")),
        ("record_declare", "str"),
        ("array", ("rec", [("elem", "type"), ("count", "int")])),
        ("struct", ("rec", [("name", "str"), ("fields", lfield_spec)])),
        (
            "tail",
            (
                "rec",
                [
                    ("views", lfield_spec),
                    ("next", "key"),
                    ("after", "key"),
                    ("len", ("tuple", "key", e.mb.types_constkey())),
                    ("align", "int"),
                ],
            ),
        ),
        (
            "struct_tail",
            (
                "rec",
                [
                    ("name", "str"),
                    ("fields", lfield_spec),
                    ("tail", ("obj", e.lower(tm.t(e, "ltail")))),
                ],
            ),
        ),
        ("fn", ("rec", [("params", ("tuple", "type", tm.ty(e))), ("ret", "type")])),
        (
            "fn_varargs",
            ("rec", [("params", ("tuple", "type", tm.ty(e))), ("ret", "type")]),
        ),
        (
            "fn_throws",
            ("rec", [("params", ("tuple", "type", tm.ty(e))), ("ret", "type"), ("throws", "type")]),
        ),
    ]:
        tm.const_factory(e, x, name + "_b", "llvm." + name, e.v("c_" + name), spec, result="type")
    # `range(elem)`: the range constructor's lowering wrapper (its function value in a body).
    tm.const_factory(e, x, "range_b", "llvm.range", e.v("c_range"), "type", result="wrapper")
    tm.record_impl_const_fn(e, x, "llvm")
    # `h_fn_parts({xx, ty})`: the parts of a function type for libraries' host code (a coroutine's declared type
    # taken apart: coro-dyn-llvm.atz): its parameter types, result type and exception type; none when `ty` is not a
    # function type.
    fn_parts_t = e.rec(e.p("params", e.list_type(ty(e))), e.p("ret", ty(e)), e.p("throws", exc.opt_ty(e)))
    _fn_def(
        e,
        x,
        "h_fn_parts",
        e.rec(e.p("xx", xx_t(e)), e.p("ty", ty(e))),
        e.call(e.mb.types_option(), fn_parts_t),
    )
    fn_impl(
        e,
        x,
        "h_fn_parts",
        body(
            e,
            e.if_only(e.not_(has(e, xx(e), a(e, "ty"), "lfn")), e.ret(e.opt_none(fn_parts_t))),
            e.let("lf", asp(e, xx(e), a(e, "ty"), "lfn")),
            e.ret(
                e.opt_some(
                    fn_parts_t,
                    e.rec(
                        e.p("params", im0(e, "lfn", "params", e.v("lf"))),
                        e.p("ret", im0(e, "lfn", "ret", e.v("lf"))),
                        e.p("throws", im0(e, "lfn", "throws", e.v("lf"))),
                    ),
                )
            ),
        ),
    )
    # `h_coro_box({xx, init, dep})`: the boxing constructor of a coroutine (coro-dyn-llvm.atz): an `lbox_t` over the
    # function the checked `init` (`lco_in_t`) holds and the dependency `dep` taking the frame's pointer; none when
    # `init` is not a coroutine's checked init.
    _fn_def(
        e,
        x,
        "h_coro_box",
        e.rec(e.p("xx", xx_t(e)), e.p("init", ty(e)), e.p("dep", ty(e))),
        e.call(e.mb.types_option(), ty(e)),
    )
    fn_impl(
        e,
        x,
        "h_coro_box",
        body(
            e,
            e.if_only(e.not_(has(e, xx(e), a(e, "init"), "lco_in_t_m")), e.ret(e.opt_none(ty(e)))),
            e.ret(
                e.opt_some(
                    ty(e),
                    mk(
                        e,
                        "lbox_t",
                        e.p("fn", acc(e, xx(e), a(e, "init"), "lco_in_t_m", "fn")),
                        e.p("dep", a(e, "dep")),
                    ),
                )
            ),
        ),
    )
    x.append(e.finish(e.v("d")))
    passthrough = [
        "field_t",
        "ptr",
        "array",
        "field",
        "struct",
        "struct_tail",
        "tail",
        "fn",
        "fn_varargs",
        "fn_throws",
        "tuple",
        "record",
        "record_declare",
        "record_impl",
        "range",
        "func_dep",
        "func_dep_strict",
        "coro_dep",
        "func_declare",
        "func_impl",
        "alloc_dep",
        "data_dep",
        "cstr_dep",
    ]
    defs = []
    defs.append(e.p("new", e.fld(e.v("llvm_b"), "func")))
    defs.append(e.p("mod_t", t(e, "lmod")))
    # the SipHash key block's identity (the module object's `siphash_key`)
    defs.append(e.p("sip_key_id", e.v("sip_key_id")))
    defs.append(e.p("c_sip_dep", e.v("c_sip_dep")))
    defs.append(e.p("c_fails_new", e.v("c_fails_new")))
    defs.append(e.p("c_deps_check", e.v("c_deps_check")))
    # the type and integer interface ids, for a type delegating a chosen set of an llvm integer's aspects (enum)
    defs.append(e.p("type_id", e.v("ltype_id")))
    defs.append(e.p("int_id", e.v("lint_id")))
    # the float type of a format, for an architecture extension's further formats
    defs.append(e.p("h_float", e.v("c_float")))
    # the extern type with attributes and metadata, for an architecture extension's imports
    defs.append(e.p("h_extern_t", e.v("c_extern_t")))
    defs.append(e.p("meta_other_t", e.fld(e.v("meta"), "other_t")))
    defs.append(e.p("arch", e.v("arch")))
    defs.append(e.p("meta_t", t(e, "lmeta")))
    defs.append(e.p("meta_other", e.v("lm_other")))
    defs.append(e.p("meta_new", e.fld(e.v("lmeta"), "new")))
    defs.append(e.p("field_t", t(e, "lfield")))
    defs.append(e.p("init_t", t(e, "linit_u")))
    defs.append(e.p("init_count", e.v("h_init_count")))
    # function keys and the function pointer table dependency over them, for libraries' host code (vtables)
    defs.append(e.p("fn_key", e.v("h_fn_key")))
    defs.append(e.p("dep_key", e.v("h_dep_key")))
    defs.append(e.p("key_fn", e.v("h_key_fn")))
    defs.append(e.p("fnptr_dep_keys", e.v("c_fnptr_dep_keys")))
    defs.append(e.p("fnkey_t", t(e, "lfkey")))
    for form in INIT_FORMS:
        defs.append(e.p("init_" + form, e.v("lin_" + form)))
    for name in passthrough[1:]:
        # A dependency factory is a host function (its result is a declaration: a type naming its symbol, a host
        # value); a type factory stays a const function, so its result is a type for `as` in host code.
        defs.append(
            e.p(
                name,
                (e.v("c_" + name) if name in DEP_FACTORIES else e.fld(e.v(name + "_b"), "func")),
            )
        )
        defs.append(e.p("h_" + name, e.v("c_" + name)))
    for name in CONV_NAMES + coro.CONST_FNS:
        defs.append(e.p(name, e.fld(e.v(name + "_b"), "func")))
    for name in UNION_EXPORTS:
        defs.append(e.p(name, e.v("h_" + name)))
    for obj in [
        "lt_int",
        "lt_void",
        "lloop_t",
        "ltrap_t",
        "lt_asm",
        "lt_atomic",
        "lt_ptr",
        "lt_global",
        "lt_arr",
        "lunit",
        "lt_tuple",
        "ladep",
        "lsuspend_t",
        "lawait_t",
        "lcall_t",
        "lco_in_t",
        "lco_new_t",
        "lbox_t",
        "lthrow_t",
    ]:
        defs.append(e.p(obj + "_new", e.fld(e.v(obj), "new")))
    for name, inner in CORO_HOST:
        defs.append(e.p(name, e.v(inner) if inner == name else e.fld(e.v(inner), "new")))
    x.append(e.ret(e.rec(*defs)))

    # The type objects and hooks are made at the stage above: lowered, their constructors (callable types) are the
    # functions this host-facing level calls (`lty`, `mk_arg`); at one level a constructor is a type, not callable.
    dep_fields = [("name", str_(e)), ("params", e.list_type(str_(e))), ("ty", ty(e)), ("body", e.mb.types_expr())]
    # (name, fields, result type)
    SIP_FACTORIES = [
        ("func_dep", dep_fields, e.mb.eval_value()),
        ("func_dep_strict", dep_fields, e.mb.eval_value()),
        ("func_declare", dep_fields[:3], e.mb.eval_value()),
        ("coro_dep", dep_fields, coro.co_result_t(e)),
    ]
    y = []
    y.append(e.let("k", e.lower(e.mb.seq(x))))
    # the module's SipHash cell: its unit compiled now, once
    y.append(e.let("sip_cell", e.call(e.fld(e.v("k"), "c_sip_dep"), e.tup())))
    # the module's record of failed dependencies, given to the factories with the SipHash cell (`deps_check`)
    y.append(e.let("fails_reg", e.call(e.fld(e.v("k"), "c_fails_new"), e.tup())))
    exported = []
    for spec in LLVM_INT_SPECS:
        exported.append(spec.name)
        y.append(
            e.let(
                spec.name,
                lty(
                    e,
                    "lt_int",
                    e.rec(
                        e.p("bits", e.int_of(spec.bits)),
                        e.p("signed", e.b(spec.signed)),
                        e.p("min", e.n(spec.min)),
                        e.p("max", e.n(spec.max)),
                    ),
                ),
            )
        )
    # the architecture's parameters (llvm_arch.py: the pointer width), for libraries sizing pointers
    exported.append("arch")
    y.append(e.let("arch", e.fld(e.v("k"), "arch")))
    # the address-sized integers (`size_t`, `ssize_t`): the architecture's, the same types as the integers of
    # their width
    for name in ["usize", "isize"]:
        exported.append(name)
        y.append(e.let(name, lty(e, "lt_int", e.fld(e.v("k"), "arch", name))))
    for bits, ir, int_bound in [(32, "float", 2.0**24), (64, "double", 2.0**53)]:
        exported.append("f" + str(bits))
        fmt = float_fmt(e, bits, ir, bits // 8, int_bound, False, None)
        y.append(e.let("f" + str(bits), e.call(e.fld(e.v("k"), "h_float"), fmt)))
    exported.append("void")
    y.append(e.let("void", lty(e, "lt_void", e.tup())))
    exported.append("unit")
    y.append(e.let("unit", lty(e, "lunit", e.tup())))
    exported.append("loop")
    # `loop`: the endless loop's lowering wrapper (iterated where it arrives lowered), like `trap`.
    y.append(e.let("loop", target_mb.lower_wrap(e, lty(e, "lloop_t", e.tup()))))
    exported.append("trap")
    y.append(e.let("trap", target_mb.lower_wrap(e, lty(e, "ltrap_t", e.tup()))))
    y.append(e.let("d", e.define()))
    exported.extend(
        [
            "extern_fn",
            "func_fn",
            "export_fn",
            "export_attrs_fn",
            "ref_fn",
            "func_strict_fn",
            "export_strict_fn",
            "asm_fn",
            "atomic_fn",
        ]
    )
    y.append(e.option_type_let())
    y.append(e.let("mod_o", e.def_object(e.v("d"), "llvm module")))
    y.append(e.object_impl(e.v("mod_o"), e.rec(e.p("m", e.fld(e.v("k"), "mod_t")))))
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "render",
            e.tup(),
            # the assembly's eresult as the builder's; module-level code, which may throw, unwraps it
            # (`target_mb.module_must`)
            e.option_type_some(e.call(e.mb.types_eresult(), render_t(e, e.fld(e.v("k"), "meta_t")))),
            e.mb.opt_none_type(),
            e.stage(e.call_m(in_(e, "m"), "render", e.tup())),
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
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "meta",
            e.fld(e.v("k"), "meta_t"),
            e.option_type_none(),
            e.mb.opt_none_type(),
            e.stage(e.call_m(in_(e, "m"), "meta", e.v("arg"))),
        )
    )
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "null",
            e.tup(),
            e.option_type_some(e.mb.eval_value()),
            e.mb.opt_none_type(),
            e.stage(_kglobal(e, e.s("null"), _kptr(e, e.lower_v("void")), False)),
        )
    )
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "cstr",
            str_(e),
            e.option_type_some(e.mb.eval_value()),
            e.mb.opt_none_type(),
            e.stage(
                _kglobal(
                    e,
                    e.call_m(in_(e, "m"), "add_cstr", e.v("arg")),
                    _kptr(e, e.lower_v("u8")),
                    False,
                )
            ),
        )
    )
    # The module's SipHash key block (two zeroed i64 `values.hash` reads) as the alloc dependency defining it, so
    # an app seeds the same block: dependencies are identified by id, never by name.
    y.append(
        e.method_impl(
            e.v("mod_o"),
            "siphash_key",
            e.tup(),
            e.option_type_some(e.mb.eval_value()),
            e.mb.opt_none_type(),
            e.stage(
                target_mb.lower_wrap(
                    e,
                    e.call(
                        e.fld(e.lower_v("k"), "ladep_new"),
                        e.rec(
                            e.p("id", e.fld(e.lower_v("k"), "sip_key_id")),
                            e.p("name", e.s("siphash_key")),
                            e.p(
                                "ty",
                                e.call(
                                    e.fld(e.lower_v("k"), "h_array"),
                                    e.rec(
                                        e.p("elem", e.lower_v("i64")),
                                        e.p("count", e.int_of(2)),
                                    ),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        )
    )
    mod_t = e.fld(e.v("mod_o"), "type")
    init_t = e.fld(e.v("k"), "init_t")
    for factory in DATA_FACTORIES:
        konst = factory.startswith("const")
        if factory.endswith("_list"):
            target_mb.fn_def(
                e,
                y,
                "llvm",
                factory,
                e.rec(
                    e.p("mod", mod_t),
                    e.p("name", str_(e)),
                    e.p("elem", ty(e)),
                    e.p("values", init_t),
                ),
                e.mb.eval_value(),
            )
            target_mb.fn_impl(
                e,
                y,
                factory,
                body(
                    e,
                    e.let(
                        "count",
                        e.call(e.fld(e.lower_v("k"), "init_count"), a(e, "values")),
                    ),
                    e.ret(
                        e.call_m(
                            e.call_m(a(e, "mod"), "m", e.tup()),
                            "data",
                            e.rec(
                                e.p("konst", e.b(konst)),
                                e.p("name", a(e, "name")),
                                e.p(
                                    "ty",
                                    e.mb.as_(
                                        e.call(
                                            e.fld(e.lower_v("k"), "lt_arr_new"),
                                            e.rec(
                                                e.p("elem", a(e, "elem")),
                                                e.p("count", e.v("count")),
                                            ),
                                        ),
                                        ty(e),
                                    ),
                                ),
                                e.p("init", a(e, "values")),
                            ),
                        )
                    ),
                ),
            )
        else:
            target_mb.fn_def(
                e,
                y,
                "llvm",
                factory,
                e.rec(
                    e.p("mod", mod_t),
                    e.p("name", str_(e)),
                    e.p("ty", ty(e)),
                    e.p("init", init_t),
                ),
                e.mb.eval_value(),
            )
            target_mb.fn_impl(
                e,
                y,
                factory,
                body(
                    e,
                    e.ret(
                        e.call_m(
                            e.call_m(a(e, "mod"), "m", e.tup()),
                            "data",
                            e.rec(
                                e.p("konst", e.b(konst)),
                                e.p("name", a(e, "name")),
                                e.p("ty", a(e, "ty")),
                                e.p("init", a(e, "init")),
                            ),
                        )
                    ),
                ),
            )
    # The dependency factories that compile a body (`func_dep`, `func_declare` whose `func_impl` does) take the
    # module's SipHash cell: these wrap the host functions over it.
    for name, fields, ret in SIP_FACTORIES:
        _fn_def(e, y, name, e.rec(*[e.p(f, ft) for f, ft in fields]), ret)
        if name in MODULE_THROWING_FACTORIES:
            target_mb.fn_module_throws(e, name)
        fn_impl(
            e,
            y,
            name,
            body(
                e,
                e.ret(
                    e.call(
                        e.fld(e.lower_v("k"), "h_" + name),
                        e.rec(
                            *[e.p(f, a(e, f)) for f, _ in fields],
                            e.p("sip", lv(e, "sip_cell")),
                            e.p("fails", lv(e, "fails_reg")),
                        ),
                    )
                ),
            ),
        )
    # `deps_check(())`: every function dependency of this compile whose body failed (each also fails at its first
    # use), its errors thrown at once: a library's coverage app instantiates it and calls this.
    _fn_def(e, y, "deps_check", e.tup(), e.tup())
    target_mb.fn_module_throws(e, "deps_check")
    fn_impl(
        e,
        y,
        "deps_check",
        body(e, e.ret(e.call(e.fld(e.lower_v("k"), "c_deps_check"), e.rec(e.p("fails", lv(e, "fails_reg")))))),
    )
    _declaration_fns(e, y)
    exc.y_defs(e, y, exported)
    coro.y_defs(e, y, exported, e.fld(e.v("mod_o"), "type"))
    y.append(e.let("llvm_b", e.def_func(e.v("d"), "llvm")))
    y.append(
        e.func_impl(
            e.v("llvm_b"),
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
    y.append(e.finish(e.v("d")))
    ydefs = []
    ydefs.append(e.p("new", e.fld(e.v("llvm_b"), "func")))
    for factory in DATA_FACTORIES:
        ydefs.append(e.p(factory, e.fld(e.v(factory + "_b"), "func")))
    ydefs.append(e.p("mod_t", e.fld(e.v("mod_o"), "type")))
    for name in META_EXPORTS:
        ydefs.append(e.p(name, e.fld(e.v("k"), name)))
    for name in FNKEY_EXPORTS:
        ydefs.append(e.p(name, e.fld(e.v("k"), name)))
    for name in INIT_EXPORTS:
        ydefs.append(e.p(name, e.fld(e.v("k"), name)))
    for name in (
        passthrough
        + ["h_" + n for n in passthrough[1:]]
        + CONV_NAMES
        + coro.CONST_FNS
        + ["type_id", "int_id", "h_float", "h_extern_t", "meta_other_t"]
        + UNION_EXPORTS
    ):
        base = name[2:] if name.startswith("h_") else name
        ydefs.append(e.p(name, e.v(base) if base in [n for n, _, _ in SIP_FACTORIES] else e.fld(e.v("k"), name)))
    ydefs.append(e.p("deps_check", e.v("deps_check")))
    for name, _ in CORO_HOST:
        ydefs.append(e.p(name, e.fld(e.v("k"), name)))
    for name in exported:
        ydefs.append(e.p(name, e.v(name)))
    y.append(e.ret(e.rec(*ydefs)))
    top = []
    top.append(e.let("k", e.lower(e.mb.seq(y))))
    exports = []
    for name in ["new", "mod_t"]:
        exports.append(e.p(name, e.fld(e.v("k"), name)))
    for name in META_EXPORTS:
        exports.append(e.p(name, e.fld(e.v("k"), name)))
    for name in FNKEY_EXPORTS:
        exports.append(e.p(name, e.fld(e.v("k"), name)))
    for name in INIT_EXPORTS:
        exports.append(e.p(name, e.fld(e.v("k"), name)))
    for factory in DATA_FACTORIES:
        exports.append(e.p(factory, e.fld(e.v("k"), factory)))
    exports.append(e.p("deps_check", e.fld(e.v("k"), "deps_check")))
    for name, _ in CORO_HOST:
        exports.append(e.p(name, e.fld(e.v("k"), name)))
    for name in (
        passthrough
        + ["h_" + n for n in passthrough[1:]]
        + CONV_NAMES
        + coro.CONST_FNS
        + ["type_id", "int_id", "h_float", "h_extern_t", "meta_other_t"]
        + UNION_EXPORTS
    ):
        exports.append(e.p(name, e.fld(e.v("k"), name)))
    for name in exported:
        exports.append(e.p(name, e.fld(e.v("k"), name)))
    top.append(e.ret(e.rec(*exports)))
    return top
