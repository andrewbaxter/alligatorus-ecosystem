"""llvm-ir-22.atz: the LLVM IR target (types, values, module rendering, global data factories).

Conversions: `as` only converts losslessly and never between pointer types or between pointers and integers; a
pointer type casts from itself only. `i1` is the bool (what comparisons yield and `if` reads): it casts from itself
and from a bool constant (`true as i1`) only, never from a number, and no integer type casts from it. The unsafe
conversions are named constant functions taking `{value, to}`: `ptr_cast` (pointer to another pointer type, a retag;
an in-memory global to a pointer type: its address), `fn_to_ptr` (a function under a pointer type: a declared
function's symbol, a function dependency's, defined in the module on first use, or a function reference),
`ptr_to_fn` (a pointer value under a function type: a call of it is an indirect call), `addr_of` (the address of a
struct or array place: a binding, field or element),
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
`elementtype`)."""

from .. import target_mb as tm

from collections import namedtuple

from ..core import elem_view, errs, meta, srcmap, values
from .. import target_mb
from . import coro, exc, llvm_arch
from ..target_mb import (
    bind_value_aspects,
    drop_aspect,
    drop_aspect_id,
    element_aspect_id,
    INT_SPECS,
    IntSpec,
    eresult_string_type,
    composite_shape_implementations,
    composite_parts_implementation,
    eresult_code_value_type,
    indexed,
    reversed_codes,
    append_code,
    must_ok,
    retag_code_value,
    binary_operator_body,
    compare_body,
    set_implementation,
    binding_implementation,
    drop_reversed,
    any_element_drops,
    bind_implementation,
    composite_exits,
    if_hook,
    match_hook,
    value_aspects,
    argument,
    aspect_call,
    accessor,
    aggregate_layout_implementations,
    and_bool,
    aspect_of,
    aspect_id,
    aspect_interface,
    interface_call,
    interface_call_no_argument,
    binding_drop_body,
    body,
    bool_type,
    can_cast_from_self,
    cast_from_self,
    cast_to_panic,
    cast_value,
    code_none,
    code_type,
    const_eval_in,
    count_let,
    count_loop,
    code_value_bits,
    code_value_no_value,
    code_value_of,
    code_value_code,
    code_value_ended,
    code_value_has_value,
    cast_parts_deferred,
    code_value_type,
    deferred,
    errors_function,
    fail_if_any,
    code_value_value_type,
    code_value_value,
    define_interface,
    define_object,
    bool_false,
    error_code_value,
    function_implementation,
    function_fails,
    graft,
    has_aspect,
    has_aspect_type,
    host_call,
    host_call_record,
    host_code_value,
    lowered_interface_call_no_argument,
    inner_field,
    int_type,
    is_const,
    is_equal,
    is_target_code,
    index_key,
    key_string,
    loc,
    loc_type,
    aspect_lookup,
    aspect_of_type,
    lowered_object_type,
    lowered_type_instance,
    lower_use,
    marker_type,
    method,
    construct,
    construct_with,
    no_cast_to,
    number,
    ok_code_value,
    number_operator,
    operator,
    operator_id,
    operator_interface,
    or_bool,
    outer,
    parameter_field,
    push,
    reinterpret,
    return_method,
    retag_values,
    self_type,
    short_circuit_body,
    source_bits,
    source_type,
    string_type,
    structural_exits,
    object_type,
    target_drop_body,
    fail_error,
    to_string,
    as_eresult,
    eval_type,
    type_description,
    type_can_cast_from,
    unwrap_code_value_method,
    unwrap_method,
    xx,
    xx_type,
)

# The aspects of the numeric types `num_op` widens across: integer, float, target type.
NUM_IFACES = ("lint", "lfloat", "ltype")


def _fn_def(builder, out, name, arg_type, ret):
    return target_mb.function_definition(builder, out, "llvm", name, arg_type, ret)


RANGE_METHODS = target_mb.ITERATOR_METHODS


def _siphash_t(builder):
    """The SipHash function's type, in a body binding `sh_i64` and `sh_i32`: (i64, i64, i64) -> i32."""
    return construct(
        builder,
        "lt_fn",
        builder.entry(
            "params",
            builder.list_new(eval_type(builder), builder.use("sh_i64"), builder.use("sh_i64"), builder.use("sh_i64")),
        ),
        builder.entry("ret", builder.use("sh_i32")),
        builder.entry("varargs", builder.boolean(False)),
        builder.entry("throws", builder.option_none(eval_type(builder))),
    )


def _unwrap_s(builder, res):
    """The `ok` of `res` in a hook yielding `eresult(str)` (the function compile): its errors are the hook's result."""
    return unwrap_method(builder, res, string_type(builder))


def _lval_t(builder):
    return object_type(builder, "lval")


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


def _lmod_t(builder):
    return object_type(builder, "lmod")


def _ltail_opt_t(builder):
    return builder.call(builder.module_builder.types_option(), object_type(builder, "ltail"))


def _lmod_opt_t(builder):
    return builder.call(builder.module_builder.types_option(), object_type(builder, "lmod"))


META_EXPORTS = ["meta_t", "meta_other", "meta_new"]

# Function keys and the function pointer table dependency over them (`_fnptr_dep_fns`), for libraries' host code.
FNKEY_EXPORTS = ["fn_key", "dep_key", "key_fn", "fnptr_dep_keys", "fnkey_t"]


def render_t(builder, meta_t, *extra):
    """A render's type (`ir`, `libs`, `meta` of `meta_t`, `frames`), with the fields `extra` after them."""
    return builder.record(
        builder.entry("ir", string_type(builder)),
        builder.entry("libs", builder.list_type(string_type(builder))),
        builder.entry("meta", builder.list_type(meta_t)),
        builder.entry("frames", string_type(builder)),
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


def _is_prim(builder, xx_, ty_, prim):
    return (
        and_bool(
            builder,
            has_aspect(builder, xx_, ty_, "lfloat"),
            builder.equal(aspect_call(builder, xx_, ty_, "lfloat", "bits"), number(builder, prim.bits)),
        )
        if prim.is_float
        else and_bool(
            builder,
            has_aspect(builder, xx_, ty_, "lint"),
            and_bool(
                builder,
                builder.equal(aspect_call(builder, xx_, ty_, "lint", "bits"), number(builder, prim.bits)),
                (
                    aspect_call(builder, xx_, ty_, "lint", "signed")
                    if prim.signed
                    else builder.not_(aspect_call(builder, xx_, ty_, "lint", "signed"))
                ),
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


def _init_payloads(builder):
    return {
        "int": builder.module_builder.types_long(),
        "float": builder.types_double(),
        "ptr": builder.module_builder.eval_value(),
        "null": builder.tuple(),
        "zero": builder.tuple(),
        "bytes": builder.list_type(builder.module_builder.types_byte()),
        "ubytes": builder.list_type(builder.module_builder.builtin("types", "ubyte")),
        "ints": builder.list_type(builder.module_builder.types_long()),
        "floats": builder.list_type(builder.types_double()),
        "ptrs": builder.list_type(builder.module_builder.eval_value()),
        "agg": builder.list_type(object_type(builder, "linit_u")),
    }


def _prim(name):
    ((prim,),) = [[pr for pr in LLVM_PRIMS if pr.llvm == name]]
    return prim


def _data_defs(builder, x):
    """The data initializer union (`linit_u`, its variants `lin_<form>`), the host functions rendering an initializer
    against a type (`h_init_int`, `h_init_ref`, `h_init_ir`) and counting a list form's elements (`h_init_count`),
    and `lmod.data`, which defines the global and yields its declaration (the lowering wrapper over the `lt_global`
    naming its symbol: a constant's is a pointer to the data, a global's the data in memory).
    """
    x.append(builder.let("linit_u", builder.call_method_no_argument(builder.use("d"), "union")))
    payloads = _init_payloads(builder)
    for form in INIT_FORMS:
        x.append(
            builder.let(
                "lin_" + form,
                builder.call_method(
                    builder.use("linit_u"),
                    "variant",
                    builder.record(
                        builder.entry("tag", builder.string(form)), builder.entry("type_ref", payloads[form])
                    ),
                ),
            )
        )
    cx = argument(builder, "cx")
    # An integer initializer: `n` within the integer type's range, as text.
    _fn_def(
        builder,
        x,
        "h_init_int",
        builder.record(
            builder.entry("cx", xx_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("n", builder.module_builder.types_long()),
        ),
        string_type(builder),
    )
    function_implementation(
        builder,
        x,
        "h_init_int",
        body(
            builder,
            builder.let("d", builder.call_method(argument(builder, "n"), "to_float", builder.types_double())),
            builder.if_only(
                or_bool(
                    builder,
                    builder.module_builder.operator_lt(
                        builder.use("d"), aspect_call(builder, cx, argument(builder, "ty"), "lint", "min")
                    ),
                    builder.module_builder.operator_gt(
                        builder.use("d"), aspect_call(builder, cx, argument(builder, "ty"), "lint", "max")
                    ),
                ),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("llvm: integer initializer "),
                        to_string(builder, argument(builder, "n")),
                        builder.string(" is outside "),
                        type_description(builder, argument(builder, "ty")),
                    )
                ),
            ),
            builder.return_(to_string(builder, argument(builder, "n"))),
        ),
    )
    # A pointer initializer: the symbol of the declaration `value` (a global or function), checked against the
    # pointee it initializes.
    _fn_def(
        builder,
        x,
        "h_init_ref",
        builder.record(
            builder.entry("cx", xx_type(builder)),
            builder.entry("pointee", eval_type(builder)),
            builder.entry("value", builder.module_builder.eval_value()),
        ),
        string_type(builder),
    )
    function_implementation(
        builder,
        x,
        "h_init_ref",
        body(
            builder,
            builder.let("gt", target_mb.wrapper_type(builder, argument(builder, "value"))),
            builder.if_only(
                builder.not_(has_aspect(builder, cx, builder.use("gt"), "lgtype_m")),
                builder.module_builder.panic(
                    builder.string("llvm: a pointer initializer must be a global or function declaration")
                ),
            ),
            builder.let("base", aspect_call(builder, cx, builder.use("gt"), "lgtype_m", "base")),
            builder.let(
                "target",
                builder.if_else(
                    aspect_call(builder, cx, builder.use("gt"), "lgtype_m", "mem"),
                    builder.use("base"),
                    builder.if_else(
                        has_aspect(builder, cx, builder.use("base"), "lptr"),
                        aspect_call(builder, cx, builder.use("base"), "lptr", "pointee"),
                        builder.use("base"),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(
                    or_bool(
                        builder,
                        has_aspect(builder, cx, argument(builder, "pointee"), "lvoid"),
                        or_bool(
                            builder,
                            is_equal(builder, cx, builder.use("target"), argument(builder, "pointee")),
                            and_bool(
                                builder,
                                has_aspect(builder, cx, builder.use("target"), "larr"),
                                is_equal(
                                    builder,
                                    cx,
                                    aspect_call(builder, cx, builder.use("target"), "larr", "elem"),
                                    argument(builder, "pointee"),
                                ),
                            ),
                        ),
                    )
                ),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("llvm: pointer initializer "),
                        aspect_call(builder, cx, builder.use("gt"), "lgtype_m", "ref"),
                        builder.string(" points to "),
                        type_description(builder, builder.use("target")),
                        builder.string(", expected "),
                        type_description(builder, argument(builder, "pointee")),
                    )
                ),
            ),
            builder.return_(aspect_call(builder, cx, builder.use("gt"), "lgtype_m", "ref")),
        ),
    )
    # The initializer `init` of a global of type `ty`, as the text after the type in its definition.
    _fn_def(
        builder,
        x,
        "h_init_ir",
        builder.record(
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("init", object_type(builder, "linit_u")),
        ),
        string_type(builder),
    )
    cxv = builder.use("cx")
    tyv = argument(builder, "ty")
    s = builder.use("s")

    def need(iface, what, ty_expr):
        return builder.if_only(
            builder.not_(has_aspect(builder, cxv, ty_expr, iface)),
            builder.module_builder.panic(
                builder.concatenate(
                    builder.string("llvm: " + what + " initializer for "), type_description(builder, ty_expr)
                )
            ),
        )

    def count_check(count, n, what):
        return builder.if_only(
            builder.not_(builder.equal(count, n)),
            builder.module_builder.panic(
                builder.concatenate(
                    builder.string("llvm: " + what + " initializer has "),
                    to_string(builder, n),
                    builder.string(" elements, expected "),
                    to_string(builder, count),
                )
            ),
        )

    def elem_ir(ty_expr):
        return _ir_fn(
            builder, cxv, builder.option_some(lowered_object_type(builder, "lmod"), argument(builder, "mod")), ty_expr
        )

    def sub_ir(ty_expr, init):
        return host_call_record(
            builder,
            "h_init_ir",
            builder.entry("mod", argument(builder, "mod")),
            builder.entry("ty", ty_expr),
            builder.entry("init", init),
        )

    def list_arm(what, elem_check, item):
        """An array initializer from one host list: the type an array of as many elements, each `item(v)`."""
        return body(
            builder,
            need("larr", what, tyv),
            count_check(aspect_call(builder, cxv, tyv, "larr", "count"), builder.field(s, "len"), what),
            builder.let("elem", aspect_call(builder, cxv, tyv, "larr", "elem")),
            elem_check,
            builder.let("parts", builder.list_new(string_type(builder))),
            builder.foreach(s, "v", push(builder, builder.use("parts"), item(builder.use("v")))),
            return_method(
                builder,
                builder.concatenate(builder.string("["), builder.join(builder.use("parts"), ", "), builder.string("]")),
            ),
        )

    def byte_arm(prim_name):
        prim = _prim(prim_name)
        return list_arm(
            prim_name + " list",
            builder.if_only(
                builder.not_(_is_prim(builder, cxv, builder.use("elem"), prim)),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("llvm: " + prim_name + " list initializer for "),
                        type_description(builder, tyv),
                    )
                ),
            ),
            lambda v: builder.concatenate(builder.string("i8 "), to_string(builder, v)),
        )

    elem = builder.use("elem")
    arms = [
        builder.entry(
            "int",
            body(
                builder,
                need("lint", "integer", tyv),
                return_method(
                    builder,
                    host_call_record(
                        builder, "h_init_int", builder.entry("cx", cxv), builder.entry("ty", tyv), builder.entry("n", s)
                    ),
                ),
            ),
        ),
        builder.entry(
            "float",
            body(
                builder,
                need("lfloat", "float", tyv),
                return_method(builder, _float_lit(builder, _fmt_of(builder, cxv, tyv), s)),
            ),
        ),
        builder.entry(
            "ptr",
            body(
                builder,
                need("lptr", "pointer", tyv),
                return_method(
                    builder,
                    host_call_record(
                        builder,
                        "h_init_ref",
                        builder.entry("cx", cxv),
                        builder.entry("pointee", aspect_call(builder, cxv, tyv, "lptr", "pointee")),
                        builder.entry("value", s),
                    ),
                ),
            ),
        ),
        builder.entry(
            "null", body(builder, need("lptr", "null", tyv), return_method(builder, builder.string_constant("null")))
        ),
        builder.entry("zero", builder.string_constant("zeroinitializer")),
        builder.entry("bytes", byte_arm("i8")),
        builder.entry("ubytes", byte_arm("u8")),
        builder.entry(
            "ints",
            list_arm(
                "integer list",
                need("lint", "integer list", elem),
                lambda v: builder.concatenate(
                    elem_ir(elem),
                    builder.string(" "),
                    host_call_record(
                        builder,
                        "h_init_int",
                        builder.entry("cx", cxv),
                        builder.entry("ty", elem),
                        builder.entry("n", v),
                    ),
                ),
            ),
        ),
        builder.entry(
            "floats",
            list_arm(
                "float list",
                need("lfloat", "float list", elem),
                lambda v: builder.concatenate(
                    elem_ir(elem),
                    builder.string(" "),
                    _float_lit(builder, _fmt_of(builder, cxv, elem), v),
                ),
            ),
        ),
        builder.entry(
            "ptrs",
            list_arm(
                "pointer list",
                need("lptr", "pointer list", elem),
                lambda v: builder.concatenate(
                    builder.string("ptr "),
                    host_call_record(
                        builder,
                        "h_init_ref",
                        builder.entry("cx", cxv),
                        builder.entry("pointee", aspect_call(builder, cxv, elem, "lptr", "pointee")),
                        builder.entry("value", v),
                    ),
                ),
            ),
        ),
        builder.entry(
            "agg",
            body(
                builder,
                builder.if_only(
                    builder.not_(
                        or_bool(
                            builder, has_aspect(builder, cxv, tyv, "larr"), has_aspect(builder, cxv, tyv, "lstruct")
                        )
                    ),
                    builder.module_builder.panic(
                        builder.concatenate(
                            builder.string("llvm: aggregate initializer for "), type_description(builder, tyv)
                        )
                    ),
                ),
                builder.let("parts", builder.list_new(string_type(builder))),
                builder.if_only(
                    has_aspect(builder, cxv, tyv, "larr"),
                    builder.sequence(
                        count_check(aspect_call(builder, cxv, tyv, "larr", "count"), builder.field(s, "len"), "array"),
                        builder.let("elem", aspect_call(builder, cxv, tyv, "larr", "elem")),
                        builder.foreach(
                            s,
                            "v",
                            push(
                                builder,
                                builder.use("parts"),
                                builder.concatenate(elem_ir(elem), builder.string(" "), sub_ir(elem, builder.use("v"))),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    has_aspect(builder, cxv, tyv, "lstruct"),
                    builder.sequence(
                        builder.if_only(
                            builder.field(aspect_call(builder, cxv, tyv, "lstruct", "tail"), "is_some"),
                            builder.module_builder.panic(
                                builder.concatenate(
                                    builder.string("llvm: a struct with a tail has no constant initializer: "),
                                    type_description(builder, tyv),
                                )
                            ),
                        ),
                        builder.let("fields", aspect_call(builder, cxv, tyv, "lstruct", "fields")),
                        count_check(builder.field(builder.use("fields"), "len"), builder.field(s, "len"), "struct"),
                        *indexed(builder, s, lowered_object_type(builder, "linit_u"), "items"),
                        count_let(builder, "fi"),
                        builder.foreach(
                            builder.use("fields"),
                            "f",
                            builder.sequence(
                                builder.let("fty", builder.call_method(builder.use("f"), "ty", builder.tuple())),
                                push(
                                    builder,
                                    builder.use("parts"),
                                    builder.concatenate(
                                        elem_ir(builder.use("fty")),
                                        builder.string(" "),
                                        sub_ir(
                                            builder.use("fty"),
                                            builder.call_method(
                                                builder.use("items"),
                                                "get",
                                                to_string(builder, builder.field(builder.use("fi"), "v")),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.increment(builder.field(builder.use("fi"), "v")),
                            ),
                        ),
                    ),
                ),
                return_method(
                    builder,
                    builder.if_else(
                        has_aspect(builder, cxv, tyv, "larr"),
                        builder.concatenate(
                            builder.string("["), builder.join(builder.use("parts"), ", "), builder.string("]")
                        ),
                        builder.concatenate(
                            builder.string("{ "), builder.join(builder.use("parts"), ", "), builder.string(" }")
                        ),
                    ),
                ),
            ),
        ),
    ]
    function_implementation(
        builder,
        x,
        "h_init_ir",
        body(
            builder,
            builder.let("cx", builder.call_method(argument(builder, "mod"), "xx", builder.tuple())),
            builder.return_(builder.match_of(argument(builder, "init"), "s", None, *arms)),
        ),
    )
    # The element count a list form carries (the array type of `const_list`/`global_list` derives from it).
    _fn_def(builder, x, "h_init_count", object_type(builder, "linit_u"), int_type(builder))
    function_implementation(
        builder,
        x,
        "h_init_count",
        builder.match_of(
            builder.use("arg"),
            "s",
            None,
            *[builder.entry(form, builder.field(s, "len")) for form in INIT_LISTS],
            *[
                builder.entry(
                    form,
                    builder.module_builder.panic(
                        builder.string(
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
        builder,
        x,
        "lmod",
        "data",
        builder.record(
            builder.entry("konst", bool_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("init", object_type(builder, "linit_u")),
        ),
        builder.module_builder.eval_value(),
        builder.sequence(
            builder.let(
                "text",
                host_call_record(
                    builder,
                    "h_init_ir",
                    builder.entry("mod", outer(builder)),
                    builder.entry("ty", argument(builder, "ty")),
                    builder.entry("init", argument(builder, "init")),
                ),
            ),
            builder.let(
                "gname",
                builder.call_method(
                    outer(builder),
                    "add_global",
                    builder.record(
                        builder.entry("konst", argument(builder, "konst")),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("ty", argument(builder, "ty")),
                        builder.entry("init", builder.use("text")),
                    ),
                ),
            ),
            builder.return_(
                builder.call(
                    builder.module_builder.eval_lower_empty(),
                    builder.module_builder.as_(
                        construct(
                            builder,
                            "lt_global",
                            builder.entry("ref", builder.use("gname")),
                            builder.entry(
                                "base",
                                builder.if_else(
                                    argument(builder, "konst"),
                                    builder.module_builder.as_(
                                        construct(builder, "lt_ptr", builder.entry("pointee", argument(builder, "ty"))),
                                        eval_type(builder),
                                    ),
                                    argument(builder, "ty"),
                                ),
                            ),
                            builder.entry("mem", builder.not_(argument(builder, "konst"))),
                        ),
                        eval_type(builder),
                    ),
                )
            ),
        ),
    )


def _fold_join(builder, parts, open_, close):
    return builder.module_builder.labeled(
        "fold",
        builder.sequence(
            builder.let("accs", builder.map_new(string_type(builder), code_value_type(builder))),
            builder.call_method(
                builder.use("accs"),
                "put",
                builder.tuple(builder.string("0"), host_code_value(builder, builder.stage(builder.string(open_)))),
            ),
            builder.let("fi", builder.record(builder.entry("i", builder.int_of(0)))),
            builder.foreach(
                parts,
                "p",
                builder.sequence(
                    builder.let("k0", to_string(builder, builder.field(builder.use("fi"), "i"))),
                    builder.increment(builder.field(builder.use("fi"), "i")),
                    builder.call_method(
                        builder.use("accs"),
                        "put",
                        builder.tuple(
                            to_string(builder, builder.field(builder.use("fi"), "i")),
                            host_code_value(
                                builder,
                                builder.stage(
                                    builder.concatenate(
                                        graft(
                                            builder, builder.call_method(builder.use("accs"), "get", builder.use("k0"))
                                        ),
                                        builder.lower(
                                            builder.if_else(
                                                builder.equal(
                                                    builder.field(builder.use("fi"), "i"), number(builder, 1)
                                                ),
                                                builder.string_constant(""),
                                                builder.string_constant(", "),
                                            )
                                        ),
                                        graft(builder, builder.use("p")),
                                    )
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.module_builder.return_to(
                "fold",
                host_code_value(
                    builder,
                    builder.stage(
                        builder.concatenate(
                            graft(
                                builder,
                                builder.call_method(
                                    builder.use("accs"),
                                    "get",
                                    to_string(builder, builder.field(builder.use("fi"), "i")),
                                ),
                            ),
                            builder.string(close),
                        )
                    ),
                ),
            ),
        ),
    )


def _ir_arg_xx(builder):
    return builder.call_method(builder.use("arg"), "xx", builder.tuple())


def _ir_arg_mod(builder):
    return builder.call_method(builder.use("arg"), "mod", builder.tuple())


def _ir_fn(builder, xx_, mod_, ty_):
    return host_call_record(
        builder, "h_ir", builder.entry("xx", xx_), builder.entry("mod", mod_), builder.entry("ty", ty_)
    )


def _insts_t(builder):
    return builder.list_type(object_type(builder, "linst"))


def _mod(builder):
    return inner_field(builder, "mod")


def _xmod(builder):
    return _xmod_in(builder, builder.module_builder.types_code_value())


def _xmod_must(builder):
    """The current llvm module from `arg.xx`, in a host function that throws its errors."""
    return builder.call_method(
        must_ok(
            builder,
            builder.call(
                builder.module_builder.reinterpret(),
                builder.tuple(
                    loc(builder), builder.field(xx(builder), "target"), lowered_object_type(builder, "ltarget")
                ),
            ),
        ),
        "mod",
        builder.tuple(),
    )


def _xmod_in(builder, ret_inner):
    return builder.call_method(
        unwrap_method(
            builder,
            builder.call(
                builder.module_builder.reinterpret(),
                builder.tuple(
                    loc(builder), builder.field(xx(builder), "target"), lowered_object_type(builder, "ltarget")
                ),
            ),
            ret_inner,
        ),
        "mod",
        builder.tuple(),
    )


def _int_ty(builder, name):
    return tm.int_type_object(builder, "lt_int", name)


def _initial_bind_impl(builder, x, obj):
    """`initial_bind`: a parameter slot of this target becomes this target's binding, typed as the parameter (a type
    delegating its aspects here keeps its own identity)."""
    x.append(
        builder.implement_interface(
            builder.use(obj),
            builder.module_builder.eval_aspect_initial_bind(),
            builder.entry(
                "initial_bind",
                builder.sequence(
                    builder.let(
                        "ps",
                        builder.call(
                            builder.module_builder.must_reinterpret(),
                            builder.tuple(argument(builder, "slot"), lowered_object_type(builder, "lparam")),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            builder.module_builder.eval_binding(),
                            construct(
                                builder,
                                "lbinding",
                                builder.entry("ty", builder.call_method(builder.use("ps"), "ty", builder.tuple())),
                                builder.entry("ptr", builder.call_method(builder.use("ps"), "ptr", builder.tuple())),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _conv_methods(builder, x):
    """Lossy numeric conversions as methods on int and float values (`as` only converts losslessly): `wrap(T)` wraps an
    integer into the integer type `T` (two's complement: truncation, extension by the source's signedness, or a
    reinterpretation at the same width); `trunc(T)` truncates a float toward zero into the integer type `T`;
    `to_float(T)` rounds an integer or a float to the float type `T`. One bound method type each (`lconv_wrap`,
    `lconv_trunc`, `lconv_to_float`)."""
    to = builder.use("to")
    v = builder.use("v")
    st = builder.use("st")

    def when(cond, result):
        return builder.if_only(cond, return_method(builder, result))

    def kinds(src, dest):
        return and_bool(builder, has_aspect(builder, xx(builder), st, src), has_aspect(builder, xx(builder), to, dest))

    def conversion(op_, *stmts):
        target_mb.conversion_method(builder, x, "lconv_" + op_, "llvm", _xmod(builder), op_, stmts)

    conversion(
        "wrap",
        builder.if_only(
            kinds("lint", "lint"),
            builder.sequence(
                builder.let("sb", code_value_bits(builder, st, "lint")),
                builder.let("tb", aspect_call(builder, xx(builder), to, "lint", "bits")),
                when(
                    builder.equal(builder.use("sb"), builder.use("tb")),
                    retag_code_value(builder, v, to, _xmod(builder)),
                ),
                when(
                    builder.module_builder.operator_gt(builder.use("sb"), builder.use("tb")),
                    _conv(builder, builder.string("trunc"), v, to),
                ),
                return_method(
                    builder,
                    _conv(
                        builder,
                        builder.if_else(
                            aspect_call(builder, xx(builder), st, "lint", "signed"),
                            builder.string_constant("sext"),
                            builder.string_constant("zext"),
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
                builder,
                builder.if_else(
                    aspect_call(builder, xx(builder), to, "lint", "signed"),
                    builder.string_constant("fptosi"),
                    builder.string_constant("fptoui"),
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
                builder,
                builder.if_else(
                    aspect_call(builder, xx(builder), st, "lint", "signed"),
                    builder.string_constant("sitofp"),
                    builder.string_constant("uitofp"),
                ),
                v,
                to,
            ),
        ),
        builder.if_only(
            kinds("lfloat", "lfloat"),
            builder.sequence(
                builder.let("sb", code_value_bits(builder, st, "lfloat")),
                builder.let("tb", aspect_call(builder, xx(builder), to, "lfloat", "bits")),
                when(
                    builder.equal(builder.use("sb"), builder.use("tb")),
                    retag_code_value(builder, v, to, _xmod(builder)),
                ),
                when(
                    builder.module_builder.operator_gt(builder.use("sb"), builder.use("tb")),
                    _conv(builder, builder.string("fptrunc"), v, to),
                ),
                return_method(builder, _conv(builder, builder.string("fpext"), v, to)),
            ),
        ),
    )
    target_mb.method_fields(builder, x, "lt_int", [("wrap", "lconv_wrap"), ("to_float", "lconv_to_float")])
    target_mb.method_fields(builder, x, "lt_float", [("trunc", "lconv_trunc"), ("to_float", "lconv_to_float")])


def _int_hash_body(builder):
    """values.hash for ints: SipHashed a 64-bit word at a time from the low end, so every bit is hashed: the first
    word is the value widened (or kept, at 64 bits) to i64, or its low 64 bits; each further word (the value shifted
    down past the words hashed, its low 64 bits) is xored with the hash so far (widened to i64) before it is hashed."""
    i64 = lambda: builder.lower(builder.use("sh_i64"))  # noqa: E731

    def sip(to_i64, cv):
        return target_mb.siphash_dependency(
            builder,
            False,
            to_i64,
            builder.entry(
                "ty",
                construct(
                    builder,
                    "lt_arr",
                    builder.entry("elem", builder.use("sh_i64")),
                    builder.entry("count", builder.int_of(2)),
                ),
            ),
            _siphash_t(builder),
            _xmod_must(builder),
            [],
            builder.use("keyp"),
            code_value=cv,
            symbolic=True,
        )

    def next_word(x):
        # the hash so far first: its code (the earlier words', the value's) runs before this word reads the value
        word = builder.call(
            builder.field(builder.module_builder.operator_shr(x, builder.lower(builder.use("hw"))), "wrap"), i64()
        )
        return builder.module_builder.operator_xor(
            builder.call(builder.field(graft(builder, builder.use("hh")), "wrap"), i64()), word
        )

    return body(
        builder,
        builder.let("sh_i64", builder.module_builder.as_(_int_ty(builder, "i64"), builder.module_builder.eval_type())),
        builder.let("sh_i32", builder.module_builder.as_(_int_ty(builder, "i32"), builder.module_builder.eval_type())),
        builder.let("pi64", construct(builder, "lt_ptr", builder.entry("pointee", builder.use("sh_i64")))),
        builder.if_only(
            builder.equal(inner_field(builder, "bits"), number(builder, 64)),
            builder.return_(sip(lambda x: x, argument(builder, "cv"))),
        ),
        # the value as an SSA value (a place is loaded once): its code runs with the first word, each further word
        # reads the register
        builder.let(
            "hx",
            unwrap_code_value_method(
                builder,
                as_eresult(
                    builder,
                    target_mb.ssa(builder, xx(builder), loc(builder), _xmod(builder), argument(builder, "cv")),
                    code_value_type(builder),
                ),
            ),
        ),
        builder.let(
            "hh",
            unwrap_code_value_method(
                builder, sip(lambda x: builder.call(builder.field(x, "wrap"), i64()), builder.use("hx"))
            ),
        ),
        builder.let("hw", builder.module_builder.as_(builder.int_of(64), builder.module_builder.types_int())),
        builder.module_builder.labeled(
            "words",
            builder.module_builder.loop(
                builder.sequence(
                    builder.if_only(
                        builder.module_builder.operator_ge(builder.use("hw"), inner_field(builder, "bits")),
                        builder.module_builder.return_label("words"),
                    ),
                    builder.module_builder.set(
                        builder.use("hh"),
                        unwrap_code_value_method(
                            builder,
                            sip(
                                next_word,
                                code_value_of(
                                    builder,
                                    code_none(builder, loc(builder)),
                                    code_value_value(builder, builder.use("hx")),
                                ),
                            ),
                        ),
                    ),
                    builder.module_builder.set(
                        builder.use("hw"), builder.module_builder.operator_add(builder.use("hw"), builder.int_of(64))
                    ),
                )
            ),
        ),
        builder.return_(ok_code_value(builder, builder.use("hh"))),
    )


def _ptr_hash_body(builder):
    """values.hash for pointers: the address as i64 (`ptrtoint`, on the host: the named conversion is bound after
    the pointer type), SipHashed."""
    return body(
        builder,
        builder.let("sh_i64", builder.module_builder.as_(_int_ty(builder, "i64"), builder.module_builder.eval_type())),
        builder.let("sh_i32", builder.module_builder.as_(_int_ty(builder, "i32"), builder.module_builder.eval_type())),
        builder.let("pi64", construct(builder, "lt_ptr", builder.entry("pointee", builder.use("sh_i64")))),
        builder.let(
            "pcv",
            unwrap_code_value_method(
                builder,
                tm.loaded_as(
                    builder,
                    code_value_value_type(builder, argument(builder, "cv")),
                    argument(builder, "cv"),
                    lambda v: _conv(builder, builder.string("ptrtoint"), v, builder.use("sh_i64")),
                ),
            ),
        ),
        builder.return_(
            target_mb.siphash_dependency(
                builder,
                False,
                lambda x: x,
                builder.entry(
                    "ty",
                    construct(
                        builder,
                        "lt_arr",
                        builder.entry("elem", builder.use("sh_i64")),
                        builder.entry("count", builder.int_of(2)),
                    ),
                ),
                _siphash_t(builder),
                _xmod_must(builder),
                [],
                builder.use("keyp"),
                code_value=builder.use("pcv"),
                symbolic=True,
            )
        ),
    )


# SipHash-1-3 (the hash aspect of ints and pointers): one 64-bit word under a 128-bit key. The key lives in the
# module's zeroed `siphash_key` block (an `alloc_dep`), so an app may seed it at startup; the function itself is the
# `siphash13_u64` dependency, one per module: its cell is made by `c_sip_dep` when this module compiles and handed to
# every builder (`new(cell)`, `child`, the dependency factories); target_mb.sip_hash_dep reads it from the builder.


def _lval_of(builder, cve_tp):
    return reinterpret(builder, code_value_value(builder, cve_tp), "lval")


def _lval_new(builder, ty_, ref):
    return construct(
        builder,
        "lval",
        builder.entry("ty", ty_),
        builder.entry("source", builder.call(builder.lower_use("ls_ssa"), ref)),
    )


def _lval_mem(builder, ty_, ptr):
    return construct(
        builder,
        "lval",
        builder.entry("ty", ty_),
        builder.entry("source", builder.call(builder.lower_use("ls_mem"), ptr)),
    )


def _lval_comps(builder, ty_, parts):
    """A composite literal: its components as code values, materialized when the value is used whole."""
    return _lval_comps_at(builder, ty_, parts, builder.option_none(string_type(builder)))


def _lval_comps_at(builder, ty_, parts, place):
    """A composite of its components (code values) at `place` (an option: a composite binding's one slot, whose
    parts are places within it; none for a literal)."""
    return construct(
        builder,
        "lval",
        builder.entry("ty", ty_),
        builder.entry(
            "source",
            builder.call(
                builder.lower_use("ls_comps"),
                construct(builder, "lcomps", builder.entry("parts", parts), builder.entry("place", place)),
            ),
        ),
    )


def _lval_slot(builder, ty_, ptr):
    """A composite binding's part value already stored at its slot `ptr` (a place within the composite's slot): the
    part's binding adopts the slot (h_store_new stores nothing)."""
    return construct(
        builder,
        "lval",
        builder.entry("ty", ty_),
        builder.entry("source", builder.call(builder.lower_use("ls_slot"), ptr)),
    )


def _comps_parts(builder, comps):
    return builder.call_method(comps, "parts", builder.tuple())


def _component_cvs(builder, loc_, mod_, ty_, elems, lval):
    """Statements binding `qcs` to the components of the composite value `lval` of type `ty_` as code values: a
    literal's own (each with its code), a materialized value's extracted (one instruction each).
    """
    return [
        builder.let("qcs", builder.list_new(code_value_type(builder))),
        builder.match_of(
            builder.call_method(lval, "source", builder.tuple()),
            "s",
            builder.sequence(
                *indexed(builder, elems, eval_type(builder), "cem"),
                count_let(builder, "ci"),
                builder.foreach(
                    elems,
                    "_",
                    builder.sequence(
                        builder.let("out", _insts_new(builder)),
                        *_component_of(
                            builder,
                            loc_,
                            mod_,
                            ty_,
                            lval,
                            builder.field(builder.use("ci"), "v"),
                            builder.call_method(
                                builder.use("cem"), "get", to_string(builder, builder.field(builder.use("ci"), "v"))
                            ),
                        ),
                        push(
                            builder,
                            builder.use("qcs"),
                            code_value_of(builder, _code_of(builder, builder.use("out")), builder.use("cp")),
                        ),
                        builder.increment(builder.field(builder.use("ci"), "v")),
                    ),
                ),
            ),
            builder.entry(
                "comps",
                builder.foreach(
                    _comps_parts(builder, builder.use("s")), "pc", push(builder, builder.use("qcs"), builder.use("pc"))
                ),
            ),
        ),
    ]


def _lv_mem(builder, lval_tp):
    return builder.call_method(lval_tp, "mem", builder.tuple())


def _lv_place(builder, lval_tp):
    """option(str): the address of the value `lval_tp` when it is a place (in memory, a composite binding's use at
    its one slot, or a part stored at its place within a composite being bound)."""
    return builder.match_of(
        builder.call_method(lval_tp, "source", builder.tuple()),
        "__ps",
        builder.option_none(string_type(builder)),
        builder.entry("mem", builder.option_some(string_type(builder), builder.use("__ps"))),
        builder.entry("comps", builder.call_method(builder.use("__ps"), "place", builder.tuple())),
        builder.entry("slot", builder.option_some(string_type(builder), builder.use("__ps"))),
    )


def _lv_is_mem(builder, lval_tp):
    return builder.equal(builder.call_method(lval_tp, "is_mem", builder.tuple()), number(builder, 1))


def _operand(builder, xx_, loc_, mod_, ty_, cv):
    return host_call_record(
        builder,
        "h_operand",
        builder.entry("xx", xx_),
        builder.entry("loc", loc_),
        builder.entry("mod", mod_),
        builder.entry("ty", ty_),
        builder.entry("cv", cv),
    )


def _insts_new(builder):
    return builder.list_new(lowered_object_type(builder, "linst"))


def _loc_opt_t(builder):
    return builder.call(builder.module_builder.types_option(), loc_type(builder))


def _inst(builder, loc_, variant, *fields):
    """An instruction at `loc_`, the expression it computes: its `!dbg` names that location's frame."""
    return _inst_at(builder, builder.option_some(loc_type(builder), loc_), variant, *fields)


def _inst_bare(builder, variant, *fields):
    """A structural instruction (label, branch, dependency) with no location of its own."""
    return _inst_at(builder, builder.option_none(loc_type(builder)), variant, *fields)


def _inst_at(builder, loc_opt, variant, *fields):
    return construct(
        builder,
        "linst",
        builder.entry("k", builder.call(builder.lower_use("li_" + variant), builder.record(*fields))),
        builder.entry("loc", loc_opt),
    )


def _dep_inst(builder, variant, *fields):
    dep = construct(
        builder, "ldep", builder.entry("k", builder.call(builder.lower_use(variant), builder.record(*fields)))
    )
    meta_ = construct(
        builder,
        "lmeta",
        builder.entry("k", builder.call(builder.lower_use("lm_dep"), builder.record(builder.entry("dep", dep)))),
    )
    return _inst_bare(builder, "meta", builder.entry("meta", meta_))


def _code_of(builder, insts):
    return host_call(builder, "h_code", insts)


def _exit_slot(builder, key, ty_):
    """The slot carrying a value of `ty_` into the landing `key` (a jump key), made on first use."""
    return host_call_record(
        builder,
        "h_exit_slot",
        builder.entry("mod", _mod(builder)),
        builder.entry("label", builder.call_method(_mod(builder), "label_of", key)),
        builder.entry("ty", ty_),
    )


def _is_llvm(builder, xx_, cv):
    return host_call_record(builder, "h_is_llvm", builder.entry("xx", xx_), builder.entry("cv", cv))


def _def_variant(builder, out, tag, type_ref):
    out.append(
        builder.let(
            "li_" + tag,
            builder.call_method(
                builder.use("linst_u"),
                "variant",
                builder.record(builder.entry("tag", builder.string(tag)), builder.entry("type_ref", type_ref)),
            ),
        )
    )


def _fresh(builder, mod_):
    return builder.call_method(mod_, "fresh", builder.tuple())


def _fresh_label(builder, mod_):
    return builder.call_method(mod_, "fresh_label", builder.tuple())


def _lv_ref(builder, lval_tp):
    return builder.call_method(lval_tp, "ref", builder.tuple())


def _lv_ty(builder, lval_tp):
    return builder.call_method(lval_tp, "ty", builder.tuple())


def _store_inst(builder, loc_, val, ptr):
    return _inst(builder, loc_, "store", builder.entry("val", val), builder.entry("ptr", ptr))


def _label_inst(builder, name):
    return _inst_bare(builder, "label", builder.entry("name", name))


def _br_inst(builder, name):
    return _inst_bare(builder, "br", builder.entry("name", name))


def _inst_binop_i64(builder, loc_, res, op_, a_, b):
    return push(
        builder,
        builder.use("out"),
        _inst(
            builder,
            loc_,
            "binop",
            builder.entry("res", _lval_new(builder, builder.use("i64"), builder.use(res))),
            builder.entry("op", builder.string(op_)),
            builder.entry("a", _lval_new(builder, builder.use("i64"), a_)),
            builder.entry("b", _lval_new(builder, builder.use("i64"), b)),
        ),
    )


def _load_inst(builder, loc_, res, ty_, ptr):
    return _inst(builder, loc_, "load", builder.entry("res", _lval_new(builder, ty_, res)), builder.entry("ptr", ptr))


def _rendered_lets(builder):
    """The rendered lists and the run state: `out` the lines; `locs` and `runs` the location each line's `!dbg`
    names, run-length encoded (a run is a signed count of consecutive lines: positive, the lines at the next
    location of `locs`; negative, structural lines with none), so a location is stored once per instruction, not
    per line; `rs` the open run (`key`: the instruction index of a location run, -1 structural, -2 none yet)."""
    return [
        builder.let("out", builder.list_new(string_type(builder))),
        builder.let("locs", builder.list_new(loc_type(builder))),
        builder.let("runs", builder.list_new(int_type(builder))),
        builder.let(
            "rs", builder.record(builder.entry("key", builder.int_of(-2)), builder.entry("run", builder.int_of(0)))
        ),
    ]


def _run_flush(builder):
    """Closes the open run (`tm.run_flush`): its signed length onto `runs`."""
    return tm.run_flush(builder, builder.use("runs"), builder.use("rs"))


def _emit(builder, line, key, loc_opt):
    """The rendered `line` onto `out`, in the run keyed `key` (an instruction index, or -1 for a structural line)
    at the location `loc_opt` (`tm.run_line`); the assembler appends the `, !dbg !N` suffix."""
    return tm.run_line(
        builder, builder.use("out"), builder.use("locs"), builder.use("runs"), builder.use("rs"), line, key, loc_opt
    )


def _emit_at(builder, line):
    """`_emit` at the location of the instruction `i0` being rendered (the `ii`th; structural when it has none)."""
    loc_opt = builder.call_method(builder.use("i0"), "loc", builder.tuple())
    return _emit(
        builder,
        line,
        builder.if_else(builder.field(loc_opt, "is_some"), builder.field(builder.use("ii"), "v"), builder.int_of(-1)),
        loc_opt,
    )


def _emit_bare(builder, line):
    """`_emit` of a structural line (a label, a branch, an alloca)."""
    return _emit(builder, line, builder.int_of(-1), builder.option_none(loc_type(builder)))


def _rendered_rec(builder):
    """The rendered lists as the `_rendered_t` record (close the open run first: `_run_flush`)."""
    return builder.record(
        builder.entry("lines", builder.use("out")),
        builder.entry("locs", builder.use("locs")),
        builder.entry("runs", builder.use("runs")),
    )


def _rendered_t(builder):
    """Rendered instructions: the lines, and the location each line's `!dbg` names as `locs` + `runs`
    (`_rendered_lets`)."""
    return builder.record(
        builder.entry("lines", builder.list_type(string_type(builder))),
        builder.entry("locs", builder.list_type(loc_type(builder))),
        builder.entry("runs", builder.list_type(int_type(builder))),
    )


def _render_arm(builder, *line_parts):
    return builder.sequence(
        _emit_at(builder, builder.concatenate(*line_parts)),
        builder.module_builder.set(builder.field(builder.use("st"), "open"), builder.boolean(True)),
    )


def _count_ref(builder, name):
    return builder.call_method(
        builder.use("refs"),
        "put",
        builder.tuple(
            name,
            builder.module_builder.operator_add(
                builder.module_builder.as_(
                    builder.call_method(builder.use("refs"), "get", name), builder.module_builder.types_int()
                ),
                builder.int_of(1),
            ),
        ),
    )


def _flush_pend(builder):
    return builder.sequence(
        builder.if_only(
            builder.field(builder.field(builder.use("st"), "pend"), "is_some"),
            _emit_bare(
                builder,
                builder.concatenate(
                    builder.string("  br label %"), builder.field(builder.field(builder.use("st"), "pend"), "value")
                ),
            ),
        ),
        builder.module_builder.set(builder.field(builder.use("st"), "pend"), builder.option_none(string_type(builder))),
    )


def _strictfp(builder):
    """The ` strictfp` attribute of a call rendered in a strict function (`lmod.strict`), else nothing."""
    return builder.if_else(
        inner_field(builder, "strict"), builder.string_constant(" strictfp"), builder.string_constant("")
    )


def _render_terminator(builder, *line_parts):
    return builder.sequence(
        _emit_at(builder, builder.concatenate(*line_parts)),
        builder.module_builder.set(builder.field(builder.use("st"), "open"), builder.boolean(False)),
    )


def _ir_of(builder, ty_):
    return builder.call_method(outer(builder), "ir", ty_)


def _typed_of(builder, lval_tp):
    return builder.call_method(outer(builder), "typed", lval_tp)


def _hex_layout_t(builder):
    """A binary float layout LLVM spells in hex (`0x<prefix><digits>`, the value's bits): `exponent` bits of biased
    exponent, an `explicit` integer bit or none, `fraction` bits of fraction, after the sign bit."""
    return builder.record(
        builder.entry("prefix", string_type(builder)),
        builder.entry("exponent", int_type(builder)),
        builder.entry("explicit", bool_type(builder)),
        builder.entry("fraction", int_type(builder)),
    )


def _fmt_t(builder):
    """A float format: its value bits, its IR type, its storage size (aligned to it), the bound of the integers it
    holds exactly (an integer type whose range lies within casts to it), whether it computes only in a strict
    function, and how a constant is spelled: `hex`, the layout of a format wider than double in exponent and
    fraction (so it holds every host double exactly), or none: spelled as the double it is (`float`'s rounded to a
    float first)."""
    return builder.record(
        builder.entry("bits", int_type(builder)),
        builder.entry("ir", string_type(builder)),
        builder.entry("size", int_type(builder)),
        builder.entry("int_bound", builder.types_double()),
        builder.entry("strict", bool_type(builder)),
        builder.entry("hex", builder.call(builder.module_builder.types_option(), _hex_layout_t(builder))),
    )


def float_fmt(builder, bits, ir, size, int_bound, strict, hex_):
    """A float format record (`_fmt_t`) of constants; `hex_` None or (prefix, exponent, explicit, fraction)."""
    hex_t = _hex_layout_t(builder)
    return builder.record(
        builder.entry("bits", builder.int_of(bits)),
        builder.entry("ir", builder.string(ir)),
        builder.entry("size", builder.int_of(size)),
        builder.entry("int_bound", builder.module_builder.as_(builder.number(int_bound), builder.types_double())),
        builder.entry("strict", builder.boolean(strict)),
        builder.entry(
            "hex",
            (
                builder.option_none(hex_t)
                if hex_ is None
                else builder.option_some(
                    hex_t,
                    builder.record(
                        builder.entry("prefix", builder.string(hex_[0])),
                        builder.entry("exponent", builder.int_of(hex_[1])),
                        builder.entry("explicit", builder.boolean(hex_[2])),
                        builder.entry("fraction", builder.int_of(hex_[3])),
                    ),
                )
            ),
        ),
    )


def _fmt_of(builder, xx_, ty_):
    """The float format of the float type `ty_`."""
    return aspect_call(builder, xx_, ty_, "lfloat", "fmt")


def _float_lit(builder, fmt, d):
    """The IR literal of the constant host double `d` in the float format `fmt` (`h_float_lit`)."""
    return host_call_record(builder, "h_float_lit", builder.entry("fmt", fmt), builder.entry("d", d))


# The operands of a constrained float operation: the rounding mode is the one the program set (an x87 control
# word), and exceptions are strict (no reordering or speculation across the environment changes).
FP_ROUND = '!"round.dynamic"'
FP_EXCEPT = '!"fpexcept.strict"'


def _fp_meta(builder, *items):
    """A constrained operation's metadata operands (strings, or string expressions)."""
    return builder.list_new(string_type(builder), *[builder.string(i) if isinstance(i, str) else i for i in items])


def _fp_sfx(builder, ty_):
    """The intrinsic name suffix of an int or float type (`i32`, `f80`)."""
    return builder.if_else(
        has_aspect(builder, xx(builder), ty_, "lfloat"),
        builder.concatenate(
            builder.string("f"), to_string(builder, aspect_call(builder, xx(builder), ty_, "lfloat", "bits"))
        ),
        builder.concatenate(
            builder.string("i"), to_string(builder, aspect_call(builder, xx(builder), ty_, "lint", "bits"))
        ),
    )


def _is_strict_float(builder, ty_):
    """`ty_` is a float type whose format computes only in a strict function."""
    return and_bool(
        builder,
        has_aspect(builder, xx(builder), ty_, "lfloat"),
        builder.field(_fmt_of(builder, xx(builder), ty_), "strict"),
    )


def _mod_strict(builder):
    """The function being compiled is strict (in a host form taking `mod`)."""
    return builder.call_method(argument(builder, "mod"), "strict", builder.tuple())


def _float_strict_check(builder, ty_, op_):
    """A float format marked strict (its `strict`: results depend on a floating point environment the
    program sets, which the compiler leaves alone and need not keep anywhere else) only computes in a strict
    function."""
    return builder.if_only(
        and_bool(builder, _is_strict_float(builder, ty_), builder.not_(_mod_strict(builder))),
        fail_error(
            builder,
            loc(builder),
            builder.concatenate(
                builder.string("llvm: "),
                builder.field(_fmt_of(builder, xx(builder), ty_), "ir"),
                builder.string(" "),
                op_,
                builder.string(
                    " outside a strict function (define it with func_strict_fn, export_strict_fn or func_dep_strict)"
                ),
            ),
        ),
    )


def _fpc_inst(builder, name, ret, args, meta):
    """The constrained operation `name` yielding `ret` into the host form's fresh `r`."""
    return _inst(
        builder,
        loc(builder),
        "fpc",
        builder.entry("res", _lval_new(builder, ret, builder.use("r"))),
        builder.entry("name", name),
        builder.entry("ret", ret),
        builder.entry("args", builder.list_new(lowered_object_type(builder, "lval"), *args)),
        builder.entry("meta", meta),
    )


def _signed_op(builder, signed, unsigned):
    return builder.if_else(
        inner_field(builder, "signed"), builder.string_constant(signed), builder.string_constant(unsigned)
    )


def _conv(builder, op_, from_, to):
    return target_mb.host_operator_code_value(
        builder, "h_conv", _xmod(builder), builder.entry("op", op_), builder.entry("a", from_), builder.entry("to", to)
    )


def _literal(builder, ty_, ref):
    return host_call_record(
        builder, "h_literal", builder.entry("loc", loc(builder)), builder.entry("ty", ty_), builder.entry("ref", ref)
    )


def _if_branch_stmts(builder, cv_var, fail):
    """Statement: one arm's result `cv_var` into the arms' slot (`arms_branch`); its errors leave by `fail` (a
    `fail_collect` of the hook's arm collector, so every arm is checked)."""
    valued = and_bool(
        builder, code_value_has_value(builder, builder.use(cv_var)), _is_llvm(builder, xx(builder), builder.use(cv_var))
    )
    return builder.sequence(
        builder.if_only(
            and_bool(
                builder,
                code_value_has_value(builder, builder.use(cv_var)),
                and_bool(
                    builder,
                    builder.not_(_is_llvm(builder, xx(builder), builder.use(cv_var))),
                    builder.not_(
                        host_call_record(
                            builder,
                            "h_is_unit",
                            builder.entry("xx", xx(builder)),
                            builder.entry("cv", builder.use(cv_var)),
                        )
                    ),
                ),
            ),
            fail("if branches must yield llvm values"),
        ),
        target_mb.arms_branch(
            builder,
            cv_var,
            valued,
            [
                builder.let(
                    "bv",
                    tm.unwrap_or(
                        builder,
                        as_eresult(
                            builder,
                            target_mb.ssa(builder, xx(builder), loc(builder), builder.use("mod"), builder.use(cv_var)),
                            code_value_type(builder),
                        ),
                        fail,
                    ),
                ),
                target_mb.arms_first_valued(
                    builder,
                    code_value_value_type(builder, builder.use("bv")),
                    builder.module_builder.set(
                        builder.field(builder.use("st"), "slot"),
                        builder.call_method(
                            builder.use("mod"), "slot", code_value_value_type(builder, builder.use("bv"))
                        ),
                    ),
                ),
                append_code(builder, builder.use("out"), code_value_code(builder, builder.use("bv"))),
                push(
                    builder,
                    builder.use("out"),
                    _store_inst(
                        builder,
                        loc(builder),
                        _lval_of(builder, builder.use("bv")),
                        builder.field(builder.use("st"), "slot"),
                    ),
                ),
            ],
            [append_code(builder, builder.use("out"), code_value_code(builder, builder.use(cv_var)))],
            [push(builder, builder.use("out"), _br_inst(builder, builder.use("end")))],
        ),
    )


def _arms_body(builder, pre, branches, skip_last, prelude, else_is_some, else_prelude):
    """The target's `if` and `match`: a conditional branch per arm into its own block, every arm joining at `end`;
    a value, when the arms yield one, goes through a slot loaded at `end`. `pre` runs once `out` exists;
    `prelude(br)` binds `c0` (the condition code value) and `b` (the body code value) of branch `br`; `else_prelude`
    binds `b` for the else arm, present when `else_is_some`; when `skip_last`, the last branch is not emitted (the
    else arm stands for it). Every arm's condition and body are checked before any failure leaves: the errors of all
    of them are the hook's."""
    arm_fail = tm.fail_collect(builder, "__arc", builder.module_builder.return_label("__arl"))
    return body(
        builder,
        builder.let("mod", _mod(builder)),
        builder.let("out", _insts_new(builder)),
        builder.let("i1", _int_ty(builder, "i1")),
        builder.let("end", _fresh_label(builder, builder.use("mod"))),
        target_mb.arms_state(builder, builder.entry("slot", builder.string_constant(""))),
        *pre,
        count_let(builder, "nc"),
        count_loop(builder, "nc", branches),
        builder.let("bi", builder.record(builder.entry("v", builder.int_of(0)))),
        tm.gather_let(builder, "__arc"),
        builder.foreach(
            branches,
            "br",
            builder.sequence(
                builder.increment(builder.field(builder.use("bi"), "v")),
                builder.if_only(
                    builder.not_(
                        and_bool(
                            builder,
                            skip_last,
                            builder.equal(builder.field(builder.use("bi"), "v"), builder.field(builder.use("nc"), "v")),
                        )
                    ),
                    builder.module_builder.labeled(
                        "__arl",
                        builder.sequence(
                            *prelude("br"),
                            # a failed condition is reported with the arm's body (its branch is never emitted)
                            tm.part_option(
                                builder,
                                "__arc",
                                "c",
                                code_value_type(builder),
                                lambda c_fail: [
                                    builder.let(
                                        "c",
                                        tm.unwrap_or(
                                            builder,
                                            as_eresult(
                                                builder,
                                                _operand(
                                                    builder,
                                                    xx(builder),
                                                    loc(builder),
                                                    builder.use("mod"),
                                                    builder.use("i1"),
                                                    builder.use("c0"),
                                                ),
                                                code_value_type(builder),
                                            ),
                                            c_fail,
                                        ),
                                    )
                                ],
                            ),
                            builder.if_only(
                                builder.field(builder.use("c_o"), "is_some"),
                                append_code(
                                    builder,
                                    builder.use("out"),
                                    code_value_code(builder, builder.field(builder.use("c_o"), "value")),
                                ),
                            ),
                            builder.let("thn", _fresh_label(builder, builder.use("mod"))),
                            builder.let("nxt", _fresh_label(builder, builder.use("mod"))),
                            builder.if_only(
                                builder.field(builder.use("c_o"), "is_some"),
                                push(
                                    builder,
                                    builder.use("out"),
                                    _inst(
                                        builder,
                                        loc(builder),
                                        "condbr",
                                        builder.entry(
                                            "cond", _lval_of(builder, builder.field(builder.use("c_o"), "value"))
                                        ),
                                        builder.entry("t", builder.use("thn")),
                                        builder.entry("f", builder.use("nxt")),
                                    ),
                                ),
                            ),
                            push(builder, builder.use("out"), _label_inst(builder, builder.use("thn"))),
                            _if_branch_stmts(builder, "b", arm_fail),
                            push(builder, builder.use("out"), _label_inst(builder, builder.use("nxt"))),
                        ),
                    ),
                ),
            ),
        ),
        builder.if_only(
            else_is_some,
            builder.module_builder.labeled(
                "__are",
                builder.sequence(
                    *else_prelude(),
                    _if_branch_stmts(
                        builder, "b", tm.fail_collect(builder, "__arc", builder.module_builder.return_label("__are"))
                    ),
                ),
            ),
        ),
        tm.fail_gathered(builder, "__arc", tm.fail_return(builder)),
        builder.if_only(builder.not_(else_is_some), target_mb.arms_no_else(builder)),
        builder.if_only(
            builder.field(builder.use("st"), "ended"),
            return_method(
                builder,
                ok_code_value(
                    builder,
                    builder.call(
                        builder.eval_builtin("code_value_control_ended"),
                        _code_of(builder, builder.use("out")),
                    ),
                ),
            ),
        ),
        push(builder, builder.use("out"), _label_inst(builder, builder.use("end"))),
        *target_mb.arms_finish(builder, _code_of(builder, builder.use("out")), "if"),
        builder.let("r", _fresh(builder, builder.use("mod"))),
        push(
            builder,
            builder.use("out"),
            _load_inst(
                builder,
                loc(builder),
                builder.use("r"),
                builder.field(builder.use("st"), "ty", "value"),
                builder.field(builder.use("st"), "slot"),
            ),
        ),
        builder.return_(
            ok_code_value(
                builder,
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _lval_new(builder, builder.field(builder.use("st"), "ty", "value"), builder.use("r")),
                ),
            )
        ),
    )


def _parts_t(builder):
    """The parts of a composite literal by key: each a code value, or the errors of the expression that made it."""
    return builder.map_type(builder.module_builder.types_constkey(), eresult_code_value_type(builder))


def _held_t(builder):
    """The constants a composite type holds, by key."""
    return builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.eval_value())


def _held_new(builder):
    return builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_value())


def _composite_type(builder, elems, keys, held, named=None, impl=None):
    return tm.composite_type(builder, "lt_tuple", "ltname", elems, keys, held, named, impl)


def _field_find(builder, fields, key):
    """Host expression: an option of `{at, m}`, the position and the field of `fields` (`lfield`s) keyed `key`."""
    return target_mb.member_find(
        builder,
        fields,
        lowered_object_type(builder, "lfield"),
        lambda m: builder.call_method(m, "key", builder.tuple()),
        key,
    )


def _named_name(builder):
    """Inside a `lt_tuple` method: the declared record's name (the type is named: see `impl`)."""
    return builder.call_method(builder.field(inner_field(builder, "named"), "value"), "name", builder.tuple())


def _unimplemented_panic(builder):
    return builder.module_builder.panic(
        builder.concatenate(
            builder.string("llvm: record "),
            _named_name(builder),
            builder.string(" is declared but its fields are not implemented (record_impl)"),
        )
    )


def _part_types(builder):
    """Inside an `lt_tuple` method: the type of every part by key."""
    return host_call_record(
        builder,
        "h_part_types",
        builder.entry("keys", inner_field(builder, "keys")),
        builder.entry("elems", inner_field(builder, "elems")),
        builder.entry("held", inner_field(builder, "held")),
    )


def _int_of_spec(builder, spec):
    return construct(
        builder,
        "lt_int",
        builder.entry("bits", number(builder, spec.bits)),
        builder.entry("signed", builder.boolean(spec.signed)),
        builder.entry("min", builder.number(spec.min)),
        builder.entry("max", builder.number(spec.max)),
    )


# The host functions of the contiguous layout of union-llvm.atz and option-llvm.atz (`_union_impls`), exported under
# these names.
UNION_EXPORTS = ["union_storage", "union_store", "union_view"]

# The integer types a union's storage is an array of, by alignment (bytes): the signed one of that width.
UNION_STORAGE_INTS = [spec for spec in LLVM_INT_SPECS if spec.signed and spec.bits >= 8]


def _union_defs(builder, x):
    """The union storage host functions (`_union_impls`)."""
    _fn_def(
        builder,
        x,
        "h_union_storage",
        builder.record(
            builder.entry("xx", xx_type(builder)), builder.entry("elems", builder.list_type(eval_type(builder)))
        ),
        eval_type(builder),
    )
    _fn_def(
        builder,
        x,
        "h_union_store",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("cv", builder.call(builder.module_builder.types_option(), code_value_type(builder))),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_union_store")
    _fn_def(
        builder,
        x,
        "h_union_view",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        code_value_type(builder),
    )


def _union_impls(builder, x):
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
    size_i = builder.lower(builder.field(builder.use("values"), "size_i"))
    align_i = builder.lower(builder.field(builder.use("values"), "align_i"))

    def measured(iface, name, ty_):
        return interface_call(
            builder, iface, name, builder.field(aspect_lookup(builder, xx(builder), ty_, iface), "value"), xx(builder)
        )

    function_implementation(
        builder,
        x,
        "h_union_storage",
        body(
            builder,
            builder.let(
                "__ul",
                builder.record(builder.entry("size", builder.int_of(0)), builder.entry("align", builder.int_of(1))),
            ),
            builder.foreach(
                argument(builder, "elems"),
                "__ue",
                builder.sequence(
                    builder.let("__us", measured(size_i, "size", builder.use("__ue"))),
                    builder.let("__ua", measured(align_i, "align", builder.use("__ue"))),
                    builder.if_only(
                        builder.module_builder.operator_gt(
                            builder.use("__us"), builder.field(builder.use("__ul"), "size")
                        ),
                        builder.module_builder.set(builder.field(builder.use("__ul"), "size"), builder.use("__us")),
                    ),
                    builder.if_only(
                        builder.module_builder.operator_gt(
                            builder.use("__ua"), builder.field(builder.use("__ul"), "align")
                        ),
                        builder.module_builder.set(builder.field(builder.use("__ul"), "align"), builder.use("__ua")),
                    ),
                ),
            ),
            builder.let("__uw", builder.field(builder.use("__ul"), "align")),
            builder.return_(
                builder.module_builder.as_(
                    construct(
                        builder,
                        "lt_arr",
                        builder.entry(
                            "elem",
                            builder.module_builder.if_of(
                                [
                                    (
                                        builder.equal(builder.use("__uw"), builder.int_of(spec.bits // 8)),
                                        builder.module_builder.as_(_int_of_spec(builder, spec), eval_type(builder)),
                                    )
                                    for spec in UNION_STORAGE_INTS
                                ],
                                builder.module_builder.panic(
                                    builder.concatenate(
                                        builder.string("llvm: no integer type has the alignment "),
                                        to_string(builder, builder.use("__uw")),
                                    )
                                ),
                            ),
                        ),
                        builder.entry(
                            "count",
                            builder.module_builder.operator_div(
                                tm.round_up(builder, builder.field(builder.use("__ul"), "size"), builder.use("__uw")),
                                builder.use("__uw"),
                            ),
                        ),
                    ),
                    eval_type(builder),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_union_store",
        body(
            builder,
            builder.if_only(
                builder.not_(builder.field(argument(builder, "cv"), "is_some")),
                return_method(
                    builder,
                    code_value_of(
                        builder,
                        code_none(builder, argument(builder, "loc")),
                        _lval_new(builder, argument(builder, "ty"), builder.string("zeroinitializer")),
                    ),
                ),
            ),
            builder.let("mod", _xmod_known(builder)),
            builder.let(
                "pv",
                target_mb.ssa(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.use("mod"),
                    builder.field(argument(builder, "cv"), "value"),
                ),
            ),
            builder.let("out", _insts_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("pv"))),
            builder.let("us", builder.call_method(builder.use("mod"), "slot", argument(builder, "ty"))),
            push(
                builder,
                builder.use("out"),
                _store_inst(builder, loc(builder), _lval_of(builder, builder.use("pv")), builder.use("us")),
            ),
            builder.let("r", _fresh(builder, builder.use("mod"))),
            push(
                builder,
                builder.use("out"),
                _load_inst(builder, loc(builder), builder.use("r"), argument(builder, "ty"), builder.use("us")),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _lval_new(builder, argument(builder, "ty"), builder.use("r")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_union_view",
        body(
            builder,
            builder.let("lv", _lval_of(builder, argument(builder, "cv"))),
            builder.match_of(
                _lv_place(builder, builder.use("lv")),
                "__up",
                builder.sequence(),
                builder.entry(
                    "some",
                    return_method(
                        builder,
                        code_value_of(
                            builder,
                            code_value_code(builder, argument(builder, "cv")),
                            _lval_mem(builder, argument(builder, "ty"), builder.use("__up")),
                        ),
                    ),
                ),
            ),
            builder.let("mod", _xmod_known(builder)),
            builder.let("out", _insts_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
            builder.let(
                "us",
                builder.call_method(
                    builder.use("mod"), "slot", code_value_value_type(builder, argument(builder, "cv"))
                ),
            ),
            push(builder, builder.use("out"), _store_inst(builder, loc(builder), builder.use("lv"), builder.use("us"))),
            builder.let("r", _fresh(builder, builder.use("mod"))),
            push(
                builder,
                builder.use("out"),
                _load_inst(builder, loc(builder), builder.use("r"), argument(builder, "ty"), builder.use("us")),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _lval_new(builder, argument(builder, "ty"), builder.use("r")),
                )
            ),
        ),
    )


def _xmod_known(builder):
    """The current llvm module from `arg.xx` in a method with no error channel (the target is this one)."""
    return builder.call_method(
        builder.call(
            builder.module_builder.must_reinterpret(),
            builder.tuple(builder.field(xx(builder), "target"), lowered_object_type(builder, "ltarget")),
        ),
        "mod",
        builder.tuple(),
    )


def _take_parts(builder):
    """Inside an `lt_tuple` record method: the parts of `arg.value` by key."""
    return host_call_record(
        builder,
        "h_take_parts",
        builder.entry("loc", loc(builder)),
        builder.entry("mod", _xmod_known(builder)),
        builder.entry("ty", outer(builder)),
        builder.entry("keys", inner_field(builder, "keys")),
        builder.entry("elems", inner_field(builder, "elems")),
        builder.entry("held", inner_field(builder, "held")),
        builder.entry("value", reinterpret(builder, argument(builder, "value"), "lval")),
    )


def _same_shape(builder, xx_, a_, b_):
    return host_call_record(
        builder, "h_same_shape", builder.entry("xx", xx_), builder.entry("a", a_), builder.entry("b", b_)
    )


def _component_of(builder, loc_, mod_, ty_, lval, idx, elem_t):
    """Statements binding `cp` to the component `idx` (a host int) of the composite value `lval` of type `ty_`: a
    place (gep) for a value in memory, else an `extractvalue` register; the instruction is pushed on `out`.
    """
    i32 = _int_ty(builder, "i32")
    return [
        builder.let("cr", _fresh(builder, mod_)),
        builder.if_else(
            _lv_is_mem(builder, lval),
            push(
                builder,
                builder.use("out"),
                _inst(
                    builder,
                    loc_,
                    "gep",
                    builder.entry(
                        "res",
                        _lval_new(
                            builder, construct(builder, "lt_ptr", builder.entry("pointee", elem_t)), builder.use("cr")
                        ),
                    ),
                    builder.entry("base", ty_),
                    builder.entry("ptr", _lv_mem(builder, lval)),
                    builder.entry(
                        "idx",
                        builder.list_new(
                            lowered_object_type(builder, "lval"),
                            _lval_new(builder, i32, builder.string_constant("0")),
                            _lval_new(builder, i32, to_string(builder, idx)),
                        ),
                    ),
                ),
            ),
            push(
                builder,
                builder.use("out"),
                _inst(
                    builder,
                    loc_,
                    "extv",
                    builder.entry("res", _lval_new(builder, elem_t, builder.use("cr"))),
                    builder.entry("agg", lval),
                    builder.entry("idx", idx),
                ),
            ),
        ),
        builder.let(
            "cp",
            builder.if_else(
                _lv_is_mem(builder, lval),
                _lval_mem(builder, elem_t, builder.use("cr")),
                _lval_new(builder, elem_t, builder.use("cr")),
            ),
        ),
    ]


def _insert_chain(builder, loc_, mod_, ty_, vals):
    """Statements binding `agg` to the aggregate of type `ty_` built from the values `vals` (a list of lvals) by an
    `insertvalue` chain pushed on `out`; an empty list leaves `agg` empty."""
    return [
        builder.let("agg", builder.list_new(lowered_object_type(builder, "lval"))),
        builder.let("ai", builder.record(builder.entry("v", builder.int_of(0)))),
        builder.foreach(
            vals,
            "av",
            builder.sequence(
                builder.let("r", _fresh(builder, mod_)),
                builder.let("prev", builder.option_none(lowered_object_type(builder, "lval"))),
                builder.foreach(
                    builder.use("agg"),
                    "pa",
                    builder.module_builder.set(
                        builder.use("prev"),
                        builder.option_some(lowered_object_type(builder, "lval"), builder.use("pa")),
                    ),
                ),
                push(
                    builder,
                    builder.use("out"),
                    _inst(
                        builder,
                        loc_,
                        "insv",
                        builder.entry("res", _lval_new(builder, ty_, builder.use("r"))),
                        builder.entry("ty", ty_),
                        builder.entry("agg", builder.use("prev")),
                        builder.entry("val", builder.use("av")),
                        builder.entry("idx", builder.field(builder.use("ai"), "v")),
                    ),
                ),
                builder.module_builder.set(
                    builder.use("agg"),
                    builder.list_new(lowered_object_type(builder, "lval"), _lval_new(builder, ty_, builder.use("r"))),
                ),
                builder.increment(builder.field(builder.use("ai"), "v")),
            ),
        ),
    ]


def _field_of_components(builder):
    """Inside `h_field`, on a literal's components `s` (code values): runs their code in order and keeps the
    component at `rank`; the other components are dropped, last first (they were made for a value that is not used
    whole)."""
    return builder.sequence(
        count_let(builder, "qi"),
        builder.let("others", builder.list_new(code_value_type(builder))),
        builder.foreach(
            _comps_parts(builder, builder.use("s")),
            "q",
            builder.sequence(
                append_code(builder, builder.use("out"), code_value_code(builder, builder.use("q"))),
                builder.if_else(
                    builder.equal(builder.field(builder.use("qi"), "v"), builder.field(builder.use("rank"), "v")),
                    push(builder, builder.use("acc"), builder.use("q")),
                    push(builder, builder.use("others"), builder.use("q")),
                ),
                builder.increment(builder.field(builder.use("qi"), "v")),
            ),
        ),
        *drop_reversed(builder, argument(builder, "xx"), argument(builder, "loc"), builder.use("others")),
    )


def _composite_defs(builder, x):
    keys_t = builder.list_type(builder.module_builder.types_constkey())
    parts_t = builder.map_type(builder.module_builder.types_constkey(), eresult_code_value_type(builder))
    target_mb.composite_shape_definitions(builder, x, "llvm", _held_t(builder))
    _fn_def(
        builder,
        x,
        "h_parts_once",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("out", _insts_t(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    _fn_def(
        builder,
        x,
        "h_cast_parts",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("cv", code_value_type(builder)),
            builder.entry("parts", parts_t),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_cast_parts")
    _fn_def(
        builder,
        x,
        "h_take_parts",
        builder.record(
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("keys", keys_t),
            builder.entry("elems", builder.list_type(eval_type(builder))),
            builder.entry("held", _held_t(builder)),
            builder.entry("value", _lval_t(builder)),
        ),
        parts_t,
    )
    _fn_def(
        builder,
        x,
        "h_field",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("keys", keys_t),
            builder.entry("elems", builder.list_type(eval_type(builder))),
            builder.entry("held", _held_t(builder)),
            builder.entry("value", code_value_type(builder)),
            builder.entry("key", builder.module_builder.types_constkey()),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_field")
    _fn_def(
        builder,
        x,
        "h_compose",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("code", code_type(builder)),
            builder.entry("parts", _parts_t(builder)),
        ),
        builder.call(builder.module_builder.types_option(), code_value_type(builder)),
    )


def _composite_impls(builder, x):
    """The composite helpers: part types and parts by key, shape equality, casts from any record, and the
    composition of a literal whose parts are llvm values (an `insertvalue` chain)."""
    part_types_of = composite_shape_implementations(builder, x, "ltuple", "llvm")
    # `h_parts_once{loc, out, cv}`: the value `cv` with the code that makes it, and its parts' at every depth (a
    # composite of parts carries each part's code), appended to `out` once, and the value left code-free: a composite
    # kept as its parts past the cast that made it (h_cast_parts) may be read more than once. A constant part (no code)
    # is left as it is.
    function_implementation(
        builder,
        x,
        "h_parts_once",
        body(
            builder,
            builder.if_only(
                builder.not_(_is_llvm(builder, argument(builder, "xx"), argument(builder, "cv"))),
                return_method(builder, argument(builder, "cv")),
            ),
            builder.let("plv", _lval_of(builder, argument(builder, "cv"))),
            append_code(builder, argument(builder, "out"), code_value_code(builder, argument(builder, "cv"))),
            builder.match_of(
                builder.call_method(builder.use("plv"), "source", builder.tuple()),
                "ps",
                return_method(
                    builder,
                    code_value_of(
                        builder,
                        code_none(builder, argument(builder, "loc")),
                        code_value_value(builder, argument(builder, "cv")),
                    ),
                ),
                builder.entry(
                    "comps",
                    builder.sequence(
                        builder.let("pps", builder.list_new(code_value_type(builder))),
                        builder.foreach(
                            _comps_parts(builder, builder.use("ps")),
                            "pc",
                            push(
                                builder,
                                builder.use("pps"),
                                host_call_record(
                                    builder,
                                    "h_parts_once",
                                    builder.entry("xx", argument(builder, "xx")),
                                    builder.entry("loc", argument(builder, "loc")),
                                    builder.entry("out", argument(builder, "out")),
                                    builder.entry("cv", builder.use("pc")),
                                ),
                            ),
                        ),
                        return_method(
                            builder,
                            code_value_of(
                                builder,
                                code_none(builder, argument(builder, "loc")),
                                _lval_comps_at(
                                    builder,
                                    _lv_ty(builder, builder.use("plv")),
                                    builder.use("pps"),
                                    builder.call_method(builder.use("ps"), "place", builder.tuple()),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_cast_parts",
        body(
            builder,
            builder.let("out", _insts_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
            builder.let("own", part_types_of(argument(builder, "ty"))),
            builder.let(
                "held", aspect_call(builder, argument(builder, "xx"), argument(builder, "ty"), "ltuple", "held")
            ),
            # A literal whose every part is already a runtime value of its component type (a borrowed union's
            # parts, read in place) is the composite of those parts as they are: a place stays a place (an
            # assignment through it reaches the part), and the whole materializes only where it is used whole. The
            # parts' code (every depth of it) is the result's code, run once where the cast is, and the parts come
            # out code-free: unlike a literal (h_compose, consumed where it is made), a cast's result persists (bound,
            # a call's argument read field by field), and code inside its parts would run again at every read.
            # Only parts whose type does not drop are kept in place: a dropping part read out of a binding is
            # owned by that binding until the general path consumes it (a use of the binding moves it), and a
            # place kept as it is would be destroyed both by the binding and through the cast's result.
            builder.let(
                "__all",
                builder.record(
                    builder.entry("v", builder.module_builder.as_(builder.boolean(True), bool_type(builder)))
                ),
            ),
            # the parts' code gathered apart from `out` while the parts are checked: a part failing the check sends
            # the cast down the general path, which reads the parts' code itself
            builder.let("__lit", _insts_new(builder)),
            builder.let("__pcs", builder.list_new(code_value_type(builder))),
            builder.foreach(
                builder.use("own"),
                "en",
                builder.sequence(
                    builder.let(
                        "__pe",
                        builder.call_method(argument(builder, "parts"), "get", builder.field(builder.use("en"), "key")),
                    ),
                    builder.match_of(
                        builder.use("__pe"),
                        "__pv",
                        None,
                        builder.entry(
                            "errs",
                            builder.module_builder.set(
                                builder.field(builder.use("__all"), "v"),
                                builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
                            ),
                        ),
                        builder.entry(
                            "mixed",
                            builder.module_builder.set(
                                builder.field(builder.use("__all"), "v"),
                                builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
                            ),
                        ),
                        builder.entry(
                            "ok",
                            builder.if_else(
                                and_bool(
                                    builder,
                                    builder.not_(
                                        builder.call_method(
                                            builder.use("held"), "has", builder.field(builder.use("en"), "key")
                                        )
                                    ),
                                    and_bool(
                                        builder,
                                        builder.not_(
                                            builder.field(
                                                aspect_lookup(
                                                    builder,
                                                    argument(builder, "xx"),
                                                    builder.field(builder.use("en"), "value"),
                                                    drop_aspect(builder),
                                                ),
                                                "is_some",
                                            )
                                        ),
                                        and_bool(
                                            builder,
                                            _is_llvm(builder, argument(builder, "xx"), builder.use("__pv")),
                                            is_equal(
                                                builder,
                                                argument(builder, "xx"),
                                                builder.field(builder.use("en"), "value"),
                                                code_value_value_type(builder, builder.use("__pv")),
                                            ),
                                        ),
                                    ),
                                ),
                                push(
                                    builder,
                                    builder.use("__pcs"),
                                    host_call_record(
                                        builder,
                                        "h_parts_once",
                                        builder.entry("xx", argument(builder, "xx")),
                                        builder.entry("loc", argument(builder, "loc")),
                                        builder.entry("out", builder.use("__lit")),
                                        builder.entry("cv", builder.use("__pv")),
                                    ),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("__all"), "v"),
                                    builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.field(builder.use("__all"), "v"),
                builder.sequence(
                    builder.foreach(
                        builder.use("__lit"), "__li", push(builder, builder.use("out"), builder.use("__li"))
                    ),
                    # A place or a register of the same layout is itself, as the new type: the parts read for the
                    # check are not kept (a composite of parts read out of a place would read them again at every
                    # use of the value). A literal (a composite of parts, or a constant record of them) is the
                    # composite of its parts.
                    builder.if_only(
                        _is_llvm(builder, argument(builder, "xx"), argument(builder, "cv")),
                        builder.sequence(
                            builder.let("__slv", _lval_of(builder, argument(builder, "cv"))),
                            builder.match_of(
                                builder.call_method(builder.use("__slv"), "source", builder.tuple()),
                                "__ss",
                                return_method(
                                    builder,
                                    code_value_of(
                                        builder,
                                        _code_of(builder, builder.use("out")),
                                        construct(
                                            builder,
                                            "lval",
                                            builder.entry("ty", argument(builder, "ty")),
                                            builder.entry(
                                                "source",
                                                builder.call_method(builder.use("__slv"), "source", builder.tuple()),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.entry("comps", builder.sequence()),
                            ),
                        ),
                    ),
                    return_method(
                        builder,
                        code_value_of(
                            builder,
                            _code_of(builder, builder.use("out")),
                            _lval_comps(builder, argument(builder, "ty"), builder.use("__pcs")),
                        ),
                    ),
                ),
            ),
            builder.let("lvals", builder.list_new(lowered_object_type(builder, "lval"))),
            *cast_parts_deferred(
                builder,
                lambda ty_, cv: _operand(
                    builder, argument(builder, "xx"), argument(builder, "loc"), argument(builder, "mod"), ty_, cv
                ),
                lambda cv: push(builder, builder.use("lvals"), _lval_of(builder, cv)),
            ),
            *_insert_chain(
                builder,
                argument(builder, "loc"),
                argument(builder, "mod"),
                argument(builder, "ty"),
                builder.use("lvals"),
            ),
            builder.foreach(
                builder.use("agg"),
                "fa",
                return_method(
                    builder, code_value_of(builder, _code_of(builder, builder.use("out")), builder.use("fa"))
                ),
            ),
            fail_error(builder, argument(builder, "loc"), "an empty composite has no llvm value"),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_take_parts",
        body(
            builder,
            *_component_cvs(
                builder,
                argument(builder, "loc"),
                argument(builder, "mod"),
                argument(builder, "ty"),
                argument(builder, "elems"),
                argument(builder, "value"),
            ),
            *indexed(builder, builder.use("qcs"), code_value_type(builder), "qm"),
            builder.let(
                "res", builder.map_new(builder.module_builder.types_constkey(), eresult_code_value_type(builder))
            ),
            count_let(builder, "rank"),
            builder.foreach(
                argument(builder, "keys"),
                "k",
                builder.if_else(
                    builder.call_method(argument(builder, "held"), "has", builder.use("k")),
                    builder.call_method(
                        builder.use("res"),
                        "put",
                        builder.tuple(
                            builder.use("k"),
                            ok_code_value(
                                builder,
                                code_value_of(
                                    builder,
                                    code_none(builder, argument(builder, "loc")),
                                    builder.call_method(argument(builder, "held"), "get", builder.use("k")),
                                ),
                            ),
                        ),
                    ),
                    builder.sequence(
                        builder.call_method(
                            builder.use("res"),
                            "put",
                            builder.tuple(
                                builder.use("k"),
                                ok_code_value(
                                    builder,
                                    builder.call_method(
                                        builder.use("qm"),
                                        "get",
                                        to_string(builder, builder.field(builder.use("rank"), "v")),
                                    ),
                                ),
                            ),
                        ),
                        builder.increment(builder.field(builder.use("rank"), "v")),
                    ),
                ),
            ),
            builder.return_(builder.use("res")),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_field",
        body(
            builder,
            builder.if_only(
                builder.call_method(argument(builder, "held"), "has", argument(builder, "key")),
                return_method(
                    builder,
                    code_value_of(
                        builder,
                        code_value_code(builder, argument(builder, "value")),
                        builder.call_method(argument(builder, "held"), "get", argument(builder, "key")),
                    ),
                ),
            ),
            builder.let(
                "rank",
                builder.record(
                    builder.entry("v", builder.int_of(0)),
                    builder.entry("found", builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
                ),
            ),
            builder.foreach(
                argument(builder, "keys"),
                "k",
                builder.if_only(
                    builder.not_(builder.field(builder.use("rank"), "found")),
                    builder.if_else(
                        builder.equal(builder.use("k"), argument(builder, "key")),
                        builder.module_builder.set(
                            builder.field(builder.use("rank"), "found"),
                            builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
                        ),
                        builder.if_only(
                            builder.not_(builder.call_method(argument(builder, "held"), "has", builder.use("k"))),
                            builder.increment(builder.field(builder.use("rank"), "v")),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("rank"), "found")),
                fail_error(
                    builder,
                    argument(builder, "loc"),
                    builder.concatenate(
                        builder.string("composite has no part "), key_string(builder, argument(builder, "key"))
                    ),
                ),
            ),
            builder.let("out", _insts_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "value"))),
            builder.let("lv", _lval_of(builder, argument(builder, "value"))),
            builder.let("acc", builder.list_new(code_value_type(builder))),
            builder.match_of(
                builder.call_method(builder.use("lv"), "source", builder.tuple()),
                "s",
                builder.sequence(
                    *indexed(builder, argument(builder, "elems"), eval_type(builder), "cem"),
                    *_component_of(
                        builder,
                        argument(builder, "loc"),
                        argument(builder, "mod"),
                        argument(builder, "ty"),
                        builder.use("lv"),
                        builder.field(builder.use("rank"), "v"),
                        builder.call_method(
                            builder.use("cem"), "get", to_string(builder, builder.field(builder.use("rank"), "v"))
                        ),
                    ),
                    push(
                        builder,
                        builder.use("acc"),
                        code_value_of(builder, code_none(builder, argument(builder, "loc")), builder.use("cp")),
                    ),
                    # a register composite is a temporary: the components not read drop (last first)
                    builder.if_only(
                        builder.not_(_lv_is_mem(builder, builder.use("lv"))),
                        builder.sequence(
                            builder.let("others", builder.list_new(code_value_type(builder))),
                            count_let(builder, "oi"),
                            builder.foreach(
                                argument(builder, "elems"),
                                "oet",
                                builder.sequence(
                                    builder.if_only(
                                        builder.not_(
                                            builder.equal(
                                                builder.field(builder.use("oi"), "v"),
                                                builder.field(builder.use("rank"), "v"),
                                            )
                                        ),
                                        builder.sequence(
                                            *_component_of(
                                                builder,
                                                argument(builder, "loc"),
                                                argument(builder, "mod"),
                                                argument(builder, "ty"),
                                                builder.use("lv"),
                                                builder.field(builder.use("oi"), "v"),
                                                builder.use("oet"),
                                            ),
                                            push(
                                                builder,
                                                builder.use("others"),
                                                code_value_of(
                                                    builder,
                                                    code_none(builder, argument(builder, "loc")),
                                                    builder.use("cp"),
                                                ),
                                            ),
                                        ),
                                    ),
                                    builder.increment(builder.field(builder.use("oi"), "v")),
                                ),
                            ),
                            *drop_reversed(
                                builder, argument(builder, "xx"), argument(builder, "loc"), builder.use("others")
                            ),
                        ),
                    ),
                ),
                builder.entry("comps", _field_of_components(builder)),
            ),
            builder.foreach(
                builder.use("acc"),
                "ac",
                return_method(
                    builder,
                    code_value_of(
                        builder, _code_of(builder, builder.use("out")), code_value_value(builder, builder.use("ac"))
                    ),
                ),
            ),
            builder.module_builder.panic(builder.string("llvm: composite value has fewer components than its type")),
        ),
    )
    # A literal composes when a part is an llvm value: those parts are the components (their code run in literal
    # order, here, so a part's exception landings made while it was evaluated still follow the parts before it; the
    # aggregate is built by an `insertvalue` chain over their values), the constant parts are held in the type
    # (their code run too); a part without a value, or with errors, keeps the literal a host record.
    function_implementation(
        builder,
        x,
        "h_compose",
        body(
            builder,
            builder.let("out", _insts_new(builder)),
            append_code(builder, builder.use("out"), argument(builder, "code")),
            builder.let("names", builder.list_new(builder.module_builder.types_constkey())),
            builder.let("held", _held_new(builder)),
            builder.let("st", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))),
            builder.let("sv", builder.map_new(builder.module_builder.types_constkey(), code_value_type(builder))),
            # the llvm parts' code, in literal order: carried by the first component (every use of the components
            # runs their code in component order, so all of it runs first, once, as the literal was evaluated). A
            # consumer that reads a component more than once (an ops record's fields grafted into a body,
            # json.ops_module) runs the parts' code itself and reads them code-free.
            builder.let("lit", _insts_new(builder)),
            count_let(builder, "n"),
            builder.foreach(
                argument(builder, "parts"),
                "en",
                builder.sequence(
                    builder.let("kn", builder.field(builder.use("en"), "key")),
                    push(builder, builder.use("names"), builder.use("kn")),
                    builder.let(
                        "c",
                        builder.match_eresult(
                            builder.field(builder.use("en"), "value"),
                            "__c",
                            builder.use("__c"),
                            return_method(builder, builder.option_none(code_value_type(builder))),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(code_value_has_value(builder, builder.use("c"))),
                        return_method(builder, builder.option_none(code_value_type(builder))),
                    ),
                    builder.if_else(
                        _is_llvm(builder, argument(builder, "xx"), builder.use("c")),
                        builder.sequence(
                            builder.call_method(
                                builder.use("st"),
                                "put",
                                builder.tuple(
                                    builder.use("kn"),
                                    code_value_value_type(builder, builder.use("c")),
                                ),
                            ),
                            append_code(builder, builder.use("lit"), code_value_code(builder, builder.use("c"))),
                            builder.call_method(
                                builder.use("sv"),
                                "put",
                                builder.tuple(
                                    builder.use("kn"),
                                    code_value_of(
                                        builder,
                                        code_none(builder, argument(builder, "loc")),
                                        code_value_value(builder, builder.use("c")),
                                    ),
                                ),
                            ),
                            builder.increment(builder.field(builder.use("n"), "v")),
                        ),
                        builder.sequence(
                            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("c"))),
                            builder.call_method(
                                builder.use("held"),
                                "put",
                                builder.tuple(builder.use("kn"), code_value_value(builder, builder.use("c"))),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.field(builder.use("n"), "v"), builder.int_of(0)),
                return_method(builder, builder.option_none(code_value_type(builder))),
            ),
            builder.let(
                "order",
                builder.call(builder.eval_builtin("constkeys_canonical"), builder.use("names")),
            ),
            builder.let("elems", builder.list_new(eval_type(builder))),
            builder.let("comps", builder.list_new(code_value_type(builder))),
            builder.foreach(
                builder.use("order"),
                "k",
                builder.if_only(
                    builder.call_method(builder.use("st"), "has", builder.use("k")),
                    builder.sequence(
                        push(
                            builder,
                            builder.use("elems"),
                            builder.call_method(builder.use("st"), "get", builder.use("k")),
                        ),
                        builder.let("sc", builder.call_method(builder.use("sv"), "get", builder.use("k"))),
                        push(
                            builder,
                            builder.use("comps"),
                            builder.if_else(
                                builder.equal(builder.field(builder.use("comps"), "len"), builder.int_of(0)),
                                code_value_of(
                                    builder,
                                    _code_of(builder, builder.use("lit")),
                                    code_value_value(builder, builder.use("sc")),
                                ),
                                builder.use("sc"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "cty",
                _composite_type(builder, builder.use("elems"), builder.use("order"), builder.use("held")),
            ),
            builder.return_(
                builder.option_some(
                    code_value_type(builder),
                    code_value_of(
                        builder,
                        _code_of(builder, builder.use("out")),
                        _lval_comps(builder, builder.use("cty"), builder.use("comps")),
                    ),
                )
            ),
        ),
    )


def _tuple_type(builder, x):
    """`lt_tuple{elems, keys, held, rec}`: the target's composite, a first-class aggregate `{ T0, T1, … }`. `keys`
    names every part in order (constkeys; a tuple's are 0..n-1); a part is a component (its type in
    `elems`, in the same order) or a constant held in the type (`held`, by key). `.name`/`.0` are the parts: an
    `extractvalue` of a register value, a place (gep) of a value in memory; it binds to one slot, is passed and
    returned whole, and dropping it drops its components. A record of castable parts (a host one, the
    dynamic target's, or another composite) casts to it part by part through an `insertvalue` chain; its own
    record aspect hands the parts back, so const functions walk a runtime composite like a constant one.
    """
    no = no_cast_to(builder)
    i32 = _int_ty(builder, "i32")

    def component(self_cv, idx, elem_t):
        """The component `idx` (a host int) of the composite value `self_cv`: a place for a value in memory, else an
        `extractvalue` register."""
        return builder.sequence(
            builder.let("sl", _lval_of(builder, self_cv)),
            builder.let("out", _insts_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, self_cv)),
            builder.let("r", _fresh(builder, _xmod(builder))),
            builder.if_only(
                _lv_is_mem(builder, builder.use("sl")),
                builder.sequence(
                    push(
                        builder,
                        builder.use("out"),
                        _inst(
                            builder,
                            loc(builder),
                            "gep",
                            builder.entry(
                                "res",
                                _lval_new(
                                    builder,
                                    construct(builder, "lt_ptr", builder.entry("pointee", elem_t)),
                                    builder.use("r"),
                                ),
                            ),
                            builder.entry("base", outer(builder)),
                            builder.entry("ptr", _lv_mem(builder, builder.use("sl"))),
                            builder.entry(
                                "idx",
                                builder.list_new(
                                    lowered_object_type(builder, "lval"),
                                    _lval_new(builder, i32, builder.string_constant("0")),
                                    _lval_new(builder, i32, to_string(builder, idx)),
                                ),
                            ),
                        ),
                    ),
                    return_method(
                        builder,
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                _code_of(builder, builder.use("out")),
                                _lval_mem(builder, elem_t, builder.use("r")),
                            ),
                        ),
                    ),
                ),
            ),
            push(
                builder,
                builder.use("out"),
                _inst(
                    builder,
                    loc(builder),
                    "extv",
                    builder.entry("res", _lval_new(builder, elem_t, builder.use("r"))),
                    builder.entry("agg", builder.use("sl")),
                    builder.entry("idx", idx),
                ),
            ),
            return_method(
                builder,
                ok_code_value(
                    builder,
                    code_value_of(
                        builder, _code_of(builder, builder.use("out")), _lval_new(builder, elem_t, builder.use("r"))
                    ),
                ),
            ),
        )

    def kind_branch(name, when):
        return (
            builder.equal(argument(builder, "key"), aspect_id(builder, name)),
            builder.if_else(
                when,
                builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                builder.option_none(builder.module_builder.types_aspect()),
            ),
        )

    self_type(
        builder,
        x,
        "lt_tuple",
        body(
            builder,
            builder.if_only(
                builder.field(inner_field(builder, "named"), "is_some"), return_method(builder, _named_name(builder))
            ),
            builder.let("ds", builder.list_new(string_type(builder))),
            builder.foreach(
                _part_types(builder),
                "en",
                push(
                    builder,
                    builder.use("ds"),
                    builder.concatenate(
                        key_string(builder, builder.field(builder.use("en"), "key")),
                        builder.string(": "),
                        type_description(builder, builder.field(builder.use("en"), "value")),
                    ),
                ),
            ),
            builder.return_(
                builder.concatenate(builder.string("{"), builder.join(builder.use("ds"), ", "), builder.string("}"))
            ),
        ),
        # A composite drops (its components) only when a component does; it is a record or a tuple by its keys.
        builder.module_builder.if_of(
            [
                (
                    builder.equal(argument(builder, "key"), drop_aspect_id(builder)),
                    builder.if_else(
                        any_element_drops(builder),
                        builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                        builder.option_none(builder.module_builder.types_aspect()),
                    ),
                ),
                (
                    builder.equal(argument(builder, "key"), element_aspect_id(builder)),
                    builder.if_else(
                        any_element_drops(builder),
                        builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                        builder.option_none(builder.module_builder.types_aspect()),
                    ),
                ),
                kind_branch("record", builder.not_(bool_false(builder))),
            ],
            builder.aspect_dispatch(
                lower_use(builder, "ltype_id"),
                lower_use(builder, "ltuple_id"),
                aspect_id(builder, "reference"),
                lower_use(builder, "zero_id"),
                lower_use(builder, "size_id"),
                lower_use(builder, "align_id"),
                lower_use(builder, "view_id"),
                lower_use(builder, "parts_id"),
                aspect_id(builder, "initial_bind"),
                aspect_id(builder, "bind"),
                aspect_id(builder, "set"),
                aspect_id(builder, "field"),
            ),
        ),
        body(
            builder,
            builder.if_only(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), source_type(builder), "ltuple"),
                    _same_shape(builder, xx(builder), outer(builder), source_type(builder)),
                ),
                return_method(builder, builder.not_(bool_false(builder))),
            ),
            builder.let(
                "sk",
                host_call_record(
                    builder, "h_src_types", builder.entry("xx", xx(builder)), builder.entry("ty", source_type(builder))
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("sk"), "is_some")), return_method(builder, bool_false(builder))
            ),
            builder.return_(
                host_call_record(
                    builder,
                    "h_can_cast_parts",
                    builder.entry("xx", xx(builder)),
                    builder.entry("loc", loc(builder)),
                    builder.entry("ty", outer(builder)),
                    builder.entry("src", builder.field(builder.use("sk"), "value")),
                )
            ),
        ),
        body(
            builder,
            builder.let("st", code_value_value_type(builder, argument(builder, "cv"))),
            # A literal always converts part by part (a part's conversion is what consumes it: a borrow's
            # reservation ends there); a materialized value of this type, or of the same shape, is itself.
            builder.if_only(
                has_aspect(builder, xx(builder), builder.use("st"), "ltuple"),
                builder.sequence(
                    builder.let(
                        "lit",
                        builder.match_of(
                            builder.call_method(_lval_of(builder, argument(builder, "cv")), "source", builder.tuple()),
                            "s",
                            builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
                            builder.entry(
                                "comps", builder.module_builder.as_(builder.boolean(True), bool_type(builder))
                            ),
                        ),
                    ),
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.not_(builder.use("lit")),
                            is_equal(builder, xx(builder), outer(builder), builder.use("st")),
                        ),
                        return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
                    ),
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.not_(builder.use("lit")),
                            _same_shape(builder, xx(builder), outer(builder), builder.use("st")),
                        ),
                        return_method(
                            builder, retag_code_value(builder, argument(builder, "cv"), outer(builder), _xmod(builder))
                        ),
                    ),
                ),
            ),
            builder.return_(
                as_eresult(
                    builder,
                    host_call_record(
                        builder,
                        "h_cast_parts",
                        builder.entry("xx", xx(builder)),
                        builder.entry("loc", loc(builder)),
                        builder.entry("mod", _xmod(builder)),
                        builder.entry("ty", outer(builder)),
                        builder.entry("cv", argument(builder, "cv")),
                        builder.entry(
                            "parts",
                            host_call_record(
                                builder,
                                "h_src_parts",
                                builder.entry("xx", xx(builder)),
                                builder.entry("loc", loc(builder)),
                                builder.entry("cv", argument(builder, "cv")),
                            ),
                        ),
                    ),
                    code_value_type(builder),
                )
            ),
        ),
        no,
        cast_to_panic(builder),
        body(builder, builder.return_(_same_shape(builder, xx(builder), outer(builder), argument(builder, "other")))),
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_tuple"),
            object_type(builder, "ltype"),
            builder.entry(
                "ir",
                builder.sequence(
                    builder.let("irs", builder.list_new(string_type(builder))),
                    builder.foreach(
                        inner_field(builder, "elems"),
                        "et",
                        push(
                            builder,
                            builder.use("irs"),
                            _ir_fn(builder, _ir_arg_xx(builder), _ir_arg_mod(builder), builder.use("et")),
                        ),
                    ),
                    builder.return_(
                        builder.concatenate(
                            builder.string("{ "), builder.join(builder.use("irs"), ", "), builder.string(" }")
                        )
                    ),
                ),
            ),
            builder.entry("ssa", outer(builder)),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_tuple"),
            object_type(builder, "ltuple"),
            builder.entry(
                "elems",
                builder.sequence(
                    builder.if_only(builder.not_(inner_field(builder, "impl")), _unimplemented_panic(builder)),
                    builder.return_(inner_field(builder, "elems")),
                ),
            ),
            builder.entry(
                "keys",
                builder.sequence(
                    builder.if_only(builder.not_(inner_field(builder, "impl")), _unimplemented_panic(builder)),
                    builder.return_(inner_field(builder, "keys")),
                ),
            ),
            builder.entry(
                "held",
                builder.sequence(
                    builder.if_only(builder.not_(inner_field(builder, "impl")), _unimplemented_panic(builder)),
                    builder.return_(inner_field(builder, "held")),
                ),
            ),
            builder.entry("named", inner_field(builder, "named")),
        )
    )
    # `record_impl` gives a declared record its fields, once.
    method(
        builder,
        x,
        "lt_tuple",
        "set_fields",
        builder.record(
            builder.entry("elems", builder.list_type(eval_type(builder))),
            builder.entry("keys", builder.list_type(builder.module_builder.types_constkey())),
            builder.entry("held", _held_t(builder)),
        ),
        builder.tuple(),
        builder.sequence(
            builder.if_only(
                inner_field(builder, "impl"),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("llvm: record "),
                        _named_name(builder),
                        builder.string(" is implemented twice"),
                    )
                ),
            ),
            builder.module_builder.set(inner_field(builder, "elems"), argument(builder, "elems")),
            builder.module_builder.set(inner_field(builder, "keys"), argument(builder, "keys")),
            builder.module_builder.set(inner_field(builder, "held"), argument(builder, "held")),
            builder.module_builder.set(
                inner_field(builder, "impl"), builder.module_builder.as_(builder.boolean(True), bool_type(builder))
            ),
            builder.return_(builder.tuple()),
        ),
    )
    aggregate_layout_implementations(builder, x, "lt_tuple", inner_field(builder, "elems"))
    _zero_impl(builder, x, "lt_tuple")
    _reference_impl(builder, x, "lt_tuple")
    # A parameter whose components drop binds part by part over its component slots (h_param_slot).
    x.append(
        builder.implement_interface(
            builder.use("lt_tuple"),
            builder.module_builder.eval_aspect_initial_bind(),
            builder.entry(
                "initial_bind",
                body(
                    builder,
                    builder.let(
                        "ps",
                        builder.call(
                            builder.module_builder.must_reinterpret(),
                            builder.tuple(argument(builder, "slot"), lowered_object_type(builder, "lparam")),
                        ),
                    ),
                    builder.let("pps", builder.call_method(builder.use("ps"), "parts", builder.tuple())),
                    builder.if_only(
                        builder.equal(builder.field(builder.use("pps"), "len"), builder.int_of(0)),
                        return_method(
                            builder,
                            builder.eresult_ok(
                                builder.module_builder.eval_binding(),
                                construct(
                                    builder,
                                    "lbinding",
                                    builder.entry("ty", builder.call_method(builder.use("ps"), "ty", builder.tuple())),
                                    builder.entry(
                                        "ptr", builder.call_method(builder.use("ps"), "ptr", builder.tuple())
                                    ),
                                ),
                            ),
                        ),
                    ),
                    # a borrow of the composite (no view: a slot of the composite itself has one) binds its slots
                    # plainly, parts and all: the owner keeps its parts, reads through it borrow them
                    builder.if_only(
                        builder.not_(
                            has_aspect_type(
                                builder,
                                xx(builder),
                                builder.call_method(builder.use("ps"), "ty", builder.tuple()),
                                builder.lower(builder.field(builder.use("values"), "view_i")),
                            )
                        ),
                        return_method(
                            builder,
                            builder.eresult_ok(
                                builder.module_builder.eval_binding(),
                                host_call_record(
                                    builder,
                                    "h_param_plain",
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("slot", builder.use("ps")),
                                    builder.entry("ty", outer(builder)),
                                ),
                            ),
                        ),
                    ),
                    builder.let("ibs", builder.list_new(builder.module_builder.eval_binding())),
                    count_let(builder, "ibi"),
                    builder.foreach(
                        builder.use("pps"),
                        "ipp",
                        builder.sequence(
                            builder.let(
                                "iet",
                                builder.call_method(
                                    inner_field(builder, "elems"), "get", builder.field(builder.use("ibi"), "v")
                                ),
                            ),
                            push(
                                builder,
                                builder.use("ibs"),
                                unwrap_method(
                                    builder,
                                    interface_call(
                                        builder,
                                        builder.module_builder.eval_aspect_initial_bind(),
                                        "initial_bind",
                                        builder.field(
                                            aspect_lookup(
                                                builder,
                                                xx(builder),
                                                builder.use("iet"),
                                                builder.module_builder.eval_aspect_initial_bind(),
                                            ),
                                            "value",
                                        ),
                                        builder.record(
                                            builder.entry("xx", xx(builder)),
                                            builder.entry("loc", loc(builder)),
                                            builder.entry("slot", builder.use("ipp")),
                                        ),
                                    ),
                                    builder.module_builder.eval_binding(),
                                ),
                            ),
                            builder.increment(builder.field(builder.use("ibi"), "v")),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            builder.module_builder.eval_binding(),
                            construct(
                                builder,
                                "lcbinding",
                                builder.entry("ty", outer(builder)),
                                builder.entry("parts", builder.use("ibs")),
                                builder.entry("place", builder.call_method(builder.use("ps"), "ptr", builder.tuple())),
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
    br_t = builder.module_builder.types_bind_result()
    x.append(
        builder.implement_interface(
            builder.use("lt_tuple"),
            builder.field(builder.use("values"), "view_i"),
            builder.entry(
                "view",
                as_eresult(
                    builder,
                    host_call_record(
                        builder,
                        "h_view",
                        builder.entry("xx", xx(builder)),
                        builder.entry("loc", loc(builder)),
                        builder.entry("cv", argument(builder, "cv")),
                    ),
                    code_value_type(builder),
                ),
            ),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_tuple"),
            builder.module_builder.eval_aspect_bind(),
            builder.entry(
                "bind",
                body(
                    builder,
                    builder.if_only(
                        and_bool(
                            builder,
                            any_element_drops(builder),
                            has_aspect_type(
                                builder,
                                xx(builder),
                                code_value_value_type(builder, argument(builder, "cv")),
                                builder.lower(builder.field(builder.use("values"), "view_i")),
                            ),
                        ),
                        return_method(
                            builder,
                            as_eresult(
                                builder,
                                host_call_record(
                                    builder,
                                    "h_bind_parts",
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("mod", _xmod_in(builder, br_t)),
                                    builder.entry("ty", outer(builder)),
                                    builder.entry("cv", argument(builder, "cv")),
                                ),
                                br_t,
                            ),
                        ),
                    ),
                    builder.let(
                        "r",
                        unwrap_method(
                            builder,
                            as_eresult(
                                builder,
                                host_call_record(
                                    builder,
                                    "h_store_new",
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("mod", _xmod_in(builder, br_t)),
                                    builder.entry("cv", argument(builder, "cv")),
                                ),
                                code_value_type(builder),
                            ),
                            br_t,
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            br_t,
                            builder.call(
                                builder.module_builder.eval_bind_result(),
                                builder.record(
                                    builder.entry("code", code_value_code(builder, builder.use("r"))),
                                    builder.entry(
                                        "binding",
                                        construct(
                                            builder,
                                            "lbinding",
                                            builder.entry("ty", _lv_ty(builder, _lval_of(builder, builder.use("r")))),
                                            builder.entry("ptr", _lv_mem(builder, _lval_of(builder, builder.use("r")))),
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
        builder.implement_interface(
            builder.use("lt_tuple"),
            builder.module_builder.eval_aspect_set(),
            builder.entry(
                "set",
                body(
                    builder,
                    builder.match_of(
                        builder.call_method(_lval_of(builder, argument(builder, "target")), "source", builder.tuple()),
                        "ts",
                        builder.sequence(),
                        builder.entry(
                            "comps",
                            builder.sequence(
                                *_component_cvs(
                                    builder,
                                    loc(builder),
                                    _xmod(builder),
                                    outer(builder),
                                    inner_field(builder, "elems"),
                                    _lval_of(builder, argument(builder, "value")),
                                ),
                                builder.let(
                                    "scodes",
                                    builder.list_new(
                                        code_type(builder),
                                        code_value_code(builder, argument(builder, "target")),
                                        code_value_code(builder, argument(builder, "value")),
                                    ),
                                ),
                                count_let(builder, "sti"),
                                builder.foreach(
                                    _comps_parts(builder, builder.use("ts")),
                                    "tpc",
                                    builder.sequence(
                                        builder.let("sk", builder.field(builder.use("sti"), "v")),
                                        builder.let(
                                            "sv",
                                            unwrap_method(
                                                builder,
                                                cast_value(
                                                    builder,
                                                    xx(builder),
                                                    loc(builder),
                                                    builder.call_method(
                                                        inner_field(builder, "elems"), "get", builder.use("sk")
                                                    ),
                                                    builder.call_method(builder.use("qcs"), "get", builder.use("sk")),
                                                ),
                                                code_value_type(builder),
                                            ),
                                        ),
                                        builder.let(
                                            "sr",
                                            unwrap_method(
                                                builder,
                                                interface_call(
                                                    builder,
                                                    builder.module_builder.eval_aspect_set(),
                                                    "set",
                                                    builder.field(
                                                        aspect_lookup(
                                                            builder,
                                                            xx(builder),
                                                            code_value_value_type(builder, builder.use("tpc")),
                                                            builder.module_builder.eval_aspect_set(),
                                                        ),
                                                        "value",
                                                    ),
                                                    builder.record(
                                                        builder.entry("xx", xx(builder)),
                                                        builder.entry("loc", loc(builder)),
                                                        builder.entry("target", builder.use("tpc")),
                                                        builder.entry("value", builder.use("sv")),
                                                    ),
                                                ),
                                                code_value_type(builder),
                                            ),
                                        ),
                                        push(
                                            builder, builder.use("scodes"), code_value_code(builder, builder.use("sr"))
                                        ),
                                        builder.increment(builder.field(builder.use("sti"), "v")),
                                    ),
                                ),
                                return_method(
                                    builder,
                                    ok_code_value(
                                        builder,
                                        code_value_no_value(
                                            builder,
                                            unwrap_method(
                                                builder,
                                                interface_call(
                                                    builder,
                                                    builder.module_builder.eval_target(),
                                                    "seq",
                                                    builder.field(xx(builder), "target"),
                                                    builder.record(
                                                        builder.entry("loc", loc(builder)),
                                                        builder.entry("entries", builder.use("scodes")),
                                                    ),
                                                ),
                                                code_value_type(builder),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    *tm.composite_store_whole(builder, _xmod(builder)),
                ),
            ),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_tuple"),
            aspect_interface(builder, "field"),
            builder.entry(
                "field",
                body(
                    builder,
                    builder.if_only(
                        builder.not_(inner_field(builder, "impl")),
                        return_method(
                            builder,
                            error_code_value(
                                builder,
                                loc(builder),
                                builder.concatenate(
                                    builder.string("record "),
                                    _named_name(builder),
                                    builder.string(" is declared but its fields are not implemented (record_impl)"),
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "kn",
                        argument(builder, "key"),
                    ),
                    builder.return_(
                        as_eresult(
                            builder,
                            host_call_record(
                                builder,
                                "h_field",
                                builder.entry("xx", xx(builder)),
                                builder.entry("loc", loc(builder)),
                                builder.entry("mod", _xmod(builder)),
                                builder.entry("ty", outer(builder)),
                                builder.entry("keys", inner_field(builder, "keys")),
                                builder.entry("elems", inner_field(builder, "elems")),
                                builder.entry("held", inner_field(builder, "held")),
                                builder.entry("value", argument(builder, "value")),
                                builder.entry("key", builder.use("kn")),
                            ),
                            code_value_type(builder),
                        )
                    ),
                ),
            ),
        )
    )
    # The composite's parts, by key: a held constant is itself, a component is
    # extracted out of the value.
    x.append(
        builder.implement_interface(
            builder.use("lt_tuple"),
            aspect_interface(builder, "record"),
            builder.entry(
                "field_types",
                _part_types(builder),
            ),
            builder.entry(
                "take_fields",
                _take_parts(builder),
            ),
        )
    )
    # a tuple drop's element failures gather in `__tdc`
    drop_fail = tm.fail_collect(builder, "__tdc", builder.module_builder.return_label("__tdl"))
    x.append(
        builder.implement_interface(
            builder.use("lt_tuple"),
            builder.use("drop_i"),
            builder.entry(
                "drop",
                body(
                    builder,
                    # A composite of component code values (a literal, or a use of a composite binding) drops its
                    # components as they are: a part read through its binding drops as that part's use does.
                    *target_mb.components_drop(
                        builder, _lval_of(builder, argument(builder, "cv")), lambda comps: _comps_parts(builder, comps)
                    ),
                    builder.let("codes", builder.list_new(code_type(builder))),
                    builder.let(
                        "mv",
                        host_call_record(
                            builder,
                            "h_mat",
                            builder.entry("loc", loc(builder)),
                            builder.entry("mod", _xmod_in(builder, code_type(builder))),
                            builder.entry("cv", argument(builder, "cv")),
                        ),
                    ),
                    builder.let("mcode", code_value_code(builder, builder.use("mv"))),
                    builder.let(
                        "v",
                        code_value_of(
                            builder, code_none(builder, loc(builder)), code_value_value(builder, builder.use("mv"))
                        ),
                    ),
                    builder.let("ki", builder.record(builder.entry("v", builder.int_of(0)))),
                    # every element's drop is taken before any failure leaves
                    tm.gather_let(builder, "__tdc"),
                    builder.foreach(
                        inner_field(builder, "elems"),
                        "et",
                        builder.sequence(
                            builder.module_builder.labeled(
                                "__tdl",
                                builder.sequence(
                                    builder.let(
                                        "c",
                                        tm.unwrap_or(
                                            builder,
                                            builder.module_builder.labeled(
                                                "m",
                                                builder.sequence(
                                                    component(
                                                        builder.use("v"),
                                                        builder.field(builder.use("ki"), "v"),
                                                        builder.use("et"),
                                                    )
                                                ),
                                            ),
                                            drop_fail,
                                        ),
                                    ),
                                    push(
                                        builder,
                                        builder.use("codes"),
                                        tm.unwrap_or(
                                            builder,
                                            builder.call(
                                                builder.module_builder.eval_drop_value(),
                                                builder.record(
                                                    builder.entry("xx", xx(builder)),
                                                    builder.entry("loc", loc(builder)),
                                                    builder.entry("cv", builder.use("c")),
                                                ),
                                            ),
                                            drop_fail,
                                        ),
                                    ),
                                ),
                            ),
                            builder.increment(builder.field(builder.use("ki"), "v")),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.equal(builder.field(builder.use("__tdc"), "len"), builder.int_of(0))),
                        return_method(builder, builder.eresult_errors(code_type(builder), builder.use("__tdc"))),
                    ),
                    *reversed_codes(builder, builder.use("codes")),
                    builder.let("dcodes", builder.list_new(code_type(builder), builder.use("mcode"))),
                    builder.foreach(
                        builder.use("rcodes"), "rc", push(builder, builder.use("dcodes"), builder.use("rc"))
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            code_type(builder),
                            unwrap_method(
                                builder,
                                interface_call(
                                    builder,
                                    builder.module_builder.eval_target(),
                                    "seq",
                                    builder.field(xx(builder), "target"),
                                    builder.record(
                                        builder.entry("loc", loc(builder)),
                                        builder.entry("entries", builder.use("dcodes")),
                                    ),
                                ),
                                code_type(builder),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    composite_parts_implementation(builder, x, "lt_tuple")


def _parts_i_impl(builder, x, obj, part_types):
    """Statement: the type `obj` implements values.atz's `parts_i` with the host statements `part_types` (binding the
    map `__m`, the part types by key)."""
    x.append(
        builder.implement_interface(
            builder.use(obj),
            builder.field(builder.use("values"), "parts_i"),
            builder.entry(
                "part_types",
                body(
                    builder,
                    builder.let("__m", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))),
                    *part_types,
                    builder.return_(builder.use("__m")),
                ),
            ),
        )
    )


def _arr_layout(builder, x):
    """An array's size and alignment (values.atz's `size_i`, `align_i`): its elements back to back (an element's size
    is a multiple of its alignment), aligned as one."""
    size_i = builder.lower(builder.field(builder.use("values"), "size_i"))
    align_i = builder.lower(builder.field(builder.use("values"), "align_i"))

    def of_elem(iface, name):
        return interface_call(
            builder,
            iface,
            name,
            builder.field(aspect_lookup(builder, builder.use("arg"), inner_field(builder, "elem"), iface), "value"),
            builder.use("arg"),
        )

    x.append(
        builder.implement_interface(
            builder.use("lt_arr"),
            builder.field(builder.use("values"), "size_i"),
            builder.entry(
                "size", builder.module_builder.operator_mul(of_elem(size_i, "size"), inner_field(builder, "count"))
            ),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_arr"),
            builder.field(builder.use("values"), "align_i"),
            builder.entry("align", of_elem(align_i, "align")),
        )
    )


def _arr_parts(builder, x):
    """An array's parts (values.atz's `parts_i`): its elements, by index, each of the element type."""
    _parts_i_impl(
        builder,
        x,
        "lt_arr",
        [
            builder.let("__i", builder.record(builder.entry("v", builder.int_of(0)))),
            builder.module_builder.labeled(
                "__ap",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.module_builder.operator_ge(
                                builder.field(builder.use("__i"), "v"), inner_field(builder, "count")
                            ),
                            builder.module_builder.return_label("__ap"),
                        ),
                        builder.call_method(
                            builder.use("__m"),
                            "put",
                            builder.tuple(
                                index_key(builder, builder.field(builder.use("__i"), "v")), inner_field(builder, "elem")
                            ),
                        ),
                        builder.increment(builder.field(builder.use("__i"), "v")),
                    )
                ),
            ),
        ],
    )


def _zero_impl(builder, x, obj):
    """The aggregate type `obj`'s zero (values.atz's `zero_i`): llvm's aggregate constant, all bits zero."""
    x.append(
        builder.implement_interface(
            builder.use(obj),
            builder.field(builder.use("values"), "zero_i"),
            builder.entry(
                "zero",
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        code_none(builder, argument(builder, "loc")),
                        _lval_new(builder, outer(builder), builder.string("zeroinitializer")),
                    ),
                ),
            ),
        )
    )


def _ptr_to(builder):
    """The type `ptr(outer)`: a reference to a place of the type object being defined."""
    return builder.module_builder.as_(
        construct(builder, "lt_ptr", builder.entry("pointee", outer(builder))), eval_type(builder)
    )


def _place_ptr(builder, pty):
    """eresult(cve): the pointer `pty` to the place of the code value `arg.cv` (its code kept, nothing added): a place
    (a binding, field or element) is in memory (a composite binding's parts within its one slot); a register or a
    literal (a temporary) is the error."""
    return builder.match_of(
        _lv_place(builder, _lval_of(builder, argument(builder, "cv"))),
        "__ap",
        None,
        builder.entry(
            "none",
            error_code_value(
                builder,
                loc(builder),
                builder.concatenate(
                    builder.string("llvm: a temporary "),
                    type_description(builder, outer(builder)),
                    builder.string(" is not a place: it has no address"),
                ),
            ),
        ),
        builder.entry(
            "some",
            ok_code_value(
                builder,
                code_value_of(
                    builder,
                    code_value_code(builder, argument(builder, "cv")),
                    _lval_new(builder, pty, builder.use("__ap")),
                ),
            ),
        ),
    )


def _ref_place(builder, ret_inner):
    """The place the pointer `arg.cv` (a reference of this type) denotes, as a code value of the type `outer` in
    memory at the pointer (the pointer put in a register first, its code carried); in a method returning an eresult of
    `ret_inner`."""
    return builder.sequence(
        builder.let(
            "__rs",
            unwrap_method(
                builder,
                as_eresult(
                    builder,
                    target_mb.ssa(
                        builder, xx(builder), loc(builder), _xmod_in(builder, ret_inner), argument(builder, "cv")
                    ),
                    code_value_type(builder),
                ),
                ret_inner,
            ),
        ),
        builder.return_(
            code_value_of(
                builder,
                code_value_code(builder, builder.use("__rs")),
                _lval_mem(builder, outer(builder), _lv_ref(builder, _lval_of(builder, builder.use("__rs")))),
            )
        ),
    )


def _reference_impl(builder, x, obj):
    """The compiler's reference aspect for the type `obj`, the pointer model: a reference of either kind to an `obj`
    place is the pointer `ptr(obj)` to it (`ref_type`); `is_place` whether the value has an address (`_lv_place`);
    `make` is the place's address (`_place_ptr`: a temporary is the error); `read` the place at the pointer, as an
    `obj` value in memory; `write` the store through it (the
    place's own set, `h_set`); `materialize` the pointer as it is: every place is in memory, so a reference of any
    kind is kept, passed, returned and stored as the pointer."""
    code_t = builder.module_builder.types_code()
    x.append(
        builder.implement_interface(
            builder.use(obj),
            builder.module_builder.eval_aspect_reference(),
            builder.entry("ref_type", _ptr_to(builder)),
            builder.entry(
                "is_place", builder.field(_lv_place(builder, _lval_of(builder, argument(builder, "cv"))), "is_some")
            ),
            builder.entry("make", _place_ptr(builder, _ptr_to(builder))),
            builder.entry(
                "read",
                body(
                    builder,
                    builder.return_(ok_code_value(builder, _ref_place(builder, builder.module_builder.types_code_value()))),
                ),
            ),
            builder.entry(
                "write",
                body(
                    builder,
                    builder.let("__wp", _ref_place(builder, code_t)),
                    builder.let(
                        "__wr",
                        unwrap_method(
                            builder,
                            as_eresult(
                                builder,
                                host_call_record(
                                    builder,
                                    "h_set",
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("mod", _xmod_in(builder, code_t)),
                                    builder.entry("ty", outer(builder)),
                                    builder.entry("self", builder.use("__wp")),
                                    builder.entry("value", argument(builder, "value")),
                                ),
                                code_value_type(builder),
                            ),
                            code_t,
                        ),
                    ),
                    builder.return_(builder.eresult_ok(code_t, code_value_code(builder, builder.use("__wr")))),
                ),
            ),
            builder.entry("materialize", ok_code_value(builder, argument(builder, "cv"))),
        )
    )


def _struct_parts(builder, x):
    """A named struct's parts (values.atz's `parts_i`): its fields and its tail's views by key."""

    def put_all(fields):
        return builder.foreach(
            fields,
            "__sf",
            builder.call_method(
                builder.use("__m"),
                "put",
                builder.tuple(
                    builder.call_method(builder.use("__sf"), "key", builder.tuple()),
                    builder.call_method(builder.use("__sf"), "ty", builder.tuple()),
                ),
            ),
        )

    _parts_i_impl(
        builder,
        x,
        "lt_struct",
        [
            put_all(inner_field(builder, "fields")),
            builder.if_only(
                builder.field(inner_field(builder, "tail"), "is_some"),
                put_all(
                    builder.call_method(builder.field(inner_field(builder, "tail"), "value"), "views", builder.tuple())
                ),
            ),
        ],
    )


def _gval(builder, cv):
    """The global `cv` (an empty of this global type) as its lval: the symbol from the type, with the code of `cv`."""
    return code_value_of(
        builder,
        code_value_code(builder, cv),
        builder.if_else(
            inner_field(builder, "mem"),
            _lval_mem(builder, inner_field(builder, "base"), inner_field(builder, "ref")),
            _lval_new(builder, inner_field(builder, "base"), inner_field(builder, "ref")),
        ),
    )


# The named unsafe conversions (const functions `{value, to}`), exported beside the type factories.
CONV_NAMES = ["ptr_cast", "fn_to_ptr", "ptr_to_fn", "addr_of", "ptr_to_int", "int_to_ptr", "num_cast"]


def _def_extern_type(builder, x):
    self_type(
        builder,
        x,
        "lt_extern",
        builder.concatenate(
            builder.string("extern("),
            inner_field(builder, "name"),
            builder.string(": "),
            interface_call_no_argument(builder, eval_type(builder), "desc", inner_field(builder, "base")),
            builder.string(")"),
        ),
        builder.aspect_dispatch(
            lower_use(builder, "lextern_m_id"), aspect_id(builder, "function"), aspect_id(builder, "bind")
        ),
        can_cast_from_self(builder),
        cast_from_self(builder),
        body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")))),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.return_(error_code_value(builder, loc(builder), "llvm extern cannot be cast")),
        ),
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "other"), "lextern_m")),
                return_method(builder, bool_false(builder)),
            ),
            builder.return_(
                and_bool(
                    builder,
                    builder.equal(
                        inner_field(builder, "name"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "lextern_m", "name"),
                    ),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "base"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "lextern_m", "base"),
                    ),
                )
            ),
        ),
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_extern"),
            object_type(builder, "lextern_m"),
            builder.entry("name", inner_field(builder, "name")),
            builder.entry("base", inner_field(builder, "base")),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_extern"),
            builder.module_builder.eval_aspect_bind(),
            builder.entry("bind", target_mb.bind_empty(builder, "lebinding")),
        )
    )
    # The call of an extern function: a call of its symbol, the host boundary for borrowed arguments.
    _fn_call_impl(
        builder,
        x,
        "lt_extern",
        lowered_interface_call_no_argument(
            builder, "lfn", "params", aspect_of(builder, xx(builder), inner_field(builder, "base"), "lfn")
        ),
        lowered_interface_call_no_argument(
            builder, "lfn", "ret", aspect_of(builder, xx(builder), inner_field(builder, "base"), "lfn")
        ),
        lowered_interface_call_no_argument(
            builder, "lfn", "varargs", aspect_of(builder, xx(builder), inner_field(builder, "base"), "lfn")
        ),
        lowered_interface_call_no_argument(
            builder, "lfn", "throws", aspect_of(builder, xx(builder), inner_field(builder, "base"), "lfn")
        ),
        [
            push(
                builder,
                builder.use("out"),
                _dep_inst(
                    builder,
                    "ld_extern",
                    builder.entry("name", inner_field(builder, "name")),
                    builder.entry("ty", inner_field(builder, "base")),
                    builder.entry("attrs", inner_field(builder, "attrs")),
                    builder.entry("meta", inner_field(builder, "meta")),
                ),
            ),
            builder.foreach(
                inner_field(builder, "libs"),
                "l",
                push(
                    builder, builder.use("out"), _dep_inst(builder, "ld_lib", builder.entry("name", builder.use("l")))
                ),
            ),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "function"))),
            builder.let(
                "fnv",
                _lval_new(
                    builder,
                    inner_field(builder, "base"),
                    builder.concatenate(builder.string("@"), inner_field(builder, "name")),
                ),
            ),
        ],
        True,
    )


def _float_lit_fn(builder, x):
    """`h_float_lit{fmt, d}`: the IR literal of the host double `d` in the float format `fmt`. A format without a hex
    layout spells it as the double it is (`float`'s rounded to a float first: LLVM reads a float constant as the
    double of a float). A hex layout's spelling (`0x<prefix>`, the value's bits as hex digits: sign, biased exponent,
    the explicit integer bit when the layout has one, fraction) is exact: the layout is wider than a double in
    exponent and fraction, so the double is scaled into [1, 2) by powers of two (exact, also for subnormals, which
    such a format holds normalized) and its fraction read off a bit at a time. The host gives no NaN payload: a NaN is
    the positive quiet NaN (what fpext makes of the host's NaN)."""
    dbl = builder.types_double()
    st = builder.use("st")
    lay = builder.use("lay")

    def d(v):
        return builder.module_builder.as_(builder.number(v), dbl)

    def bit(b):
        return push(builder, builder.use("bs"), builder.int_of(b))

    def times(n, label, *stmts):
        """`stmts` run `n` times (the count cell `<label>_i`)."""
        i = builder.field(builder.use(label + "_i"), "v")
        return builder.sequence(
            builder.let(label + "_i", builder.record(builder.entry("v", builder.int_of(0)))),
            builder.module_builder.labeled(
                label,
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.module_builder.operator_ge(i, n), builder.module_builder.return_label(label)
                        ),
                        *stmts,
                        builder.increment(builder.field(builder.use(label + "_i"), "v")),
                    )
                ),
            ),
        )

    def exponent_bits(value):
        """The layout's exponent field holding `value`, most significant bit first."""
        return builder.sequence(
            builder.let("ev", builder.record(builder.entry("v", value), builder.entry("p", builder.int_of(1)))),
            times(
                builder.module_builder.operator_sub(builder.field(lay, "exponent"), builder.int_of(1)),
                "ep",
                builder.module_builder.set(
                    builder.field(builder.use("ev"), "p"),
                    builder.module_builder.operator_mul(builder.field(builder.use("ev"), "p"), builder.int_of(2)),
                ),
            ),
            times(
                builder.field(lay, "exponent"),
                "eb",
                builder.if_else(
                    builder.module_builder.operator_ge(
                        builder.field(builder.use("ev"), "v"), builder.field(builder.use("ev"), "p")
                    ),
                    builder.sequence(
                        bit(1),
                        builder.module_builder.set(
                            builder.field(builder.use("ev"), "v"),
                            builder.module_builder.operator_sub(
                                builder.field(builder.use("ev"), "v"), builder.field(builder.use("ev"), "p")
                            ),
                        ),
                    ),
                    bit(0),
                ),
                builder.module_builder.set(
                    builder.field(builder.use("ev"), "p"),
                    builder.module_builder.operator_div(builder.field(builder.use("ev"), "p"), builder.int_of(2)),
                ),
            ),
        )

    def special(fraction_first):
        """All-ones exponent (infinity, NaN): the integer bit set, the fraction's first bit `fraction_first`."""
        return builder.sequence(
            times(builder.field(lay, "exponent"), "sx", bit(1)),
            builder.if_only(builder.field(lay, "explicit"), bit(1)),
            bit(fraction_first),
            times(builder.module_builder.operator_sub(builder.field(lay, "fraction"), builder.int_of(1)), "sf", bit(0)),
        )

    def zero():
        return builder.sequence(
            times(builder.field(lay, "exponent"), "zx", bit(0)),
            builder.if_only(builder.field(lay, "explicit"), bit(0)),
            times(builder.field(lay, "fraction"), "zf", bit(0)),
        )

    scale = []
    # Down into [1, 2) from above, then up from below: the greedy steps reach any finite double (2^-1074 .. 2^1024).
    for k in [512, 256, 128, 64, 32, 16, 8, 4, 2, 1]:
        scale.append(
            builder.if_only(
                builder.module_builder.operator_ge(builder.field(st, "a"), d(float(2**k))),
                builder.sequence(
                    builder.module_builder.set(
                        builder.field(st, "a"),
                        builder.module_builder.operator_div(builder.field(st, "a"), d(float(2**k))),
                    ),
                    builder.module_builder.set(
                        builder.field(st, "ex"),
                        builder.module_builder.operator_add(builder.field(st, "ex"), builder.int_of(k)),
                    ),
                ),
            )
        )
    for k in [512, 512, 256, 128, 64, 32, 16, 8, 4, 2, 1]:
        scale.append(
            builder.if_only(
                builder.module_builder.operator_lt(
                    builder.module_builder.operator_mul(builder.field(st, "a"), d(float(2**k))), d(2.0)
                ),
                builder.sequence(
                    builder.module_builder.set(
                        builder.field(st, "a"),
                        builder.module_builder.operator_mul(builder.field(st, "a"), d(float(2**k))),
                    ),
                    builder.module_builder.set(
                        builder.field(st, "ex"),
                        builder.module_builder.operator_sub(builder.field(st, "ex"), builder.int_of(k)),
                    ),
                ),
            )
        )
    finite = builder.sequence(
        builder.let(
            "st",
            builder.record(
                builder.entry(
                    "a",
                    builder.if_else(
                        builder.use("neg"),
                        builder.module_builder.operator_neg(argument(builder, "d")),
                        argument(builder, "d"),
                    ),
                ),
                builder.entry("ex", builder.int_of(0)),
                builder.entry("f", d(0.0)),
            ),
        ),
        *scale,
        builder.module_builder.set(
            builder.field(st, "f"), builder.module_builder.operator_sub(builder.field(st, "a"), d(1.0))
        ),
        # the bias: 2^(exponent - 1) - 1
        builder.let("bias", builder.record(builder.entry("v", builder.int_of(1)))),
        times(
            builder.module_builder.operator_sub(builder.field(lay, "exponent"), builder.int_of(1)),
            "bp",
            builder.module_builder.set(
                builder.field(builder.use("bias"), "v"),
                builder.module_builder.operator_mul(builder.field(builder.use("bias"), "v"), builder.int_of(2)),
            ),
        ),
        exponent_bits(
            builder.module_builder.operator_add(
                builder.field(st, "ex"),
                builder.module_builder.operator_sub(builder.field(builder.use("bias"), "v"), builder.int_of(1)),
            )
        ),
        builder.if_only(builder.field(lay, "explicit"), bit(1)),
        times(
            builder.field(lay, "fraction"),
            "fb",
            builder.module_builder.set(
                builder.field(st, "f"), builder.module_builder.operator_mul(builder.field(st, "f"), d(2.0))
            ),
            builder.if_else(
                builder.module_builder.operator_ge(builder.field(st, "f"), d(1.0)),
                builder.sequence(
                    bit(1),
                    builder.module_builder.set(
                        builder.field(st, "f"), builder.module_builder.operator_sub(builder.field(st, "f"), d(1.0))
                    ),
                ),
                bit(0),
            ),
        ),
    )
    hexed = builder.sequence(
        builder.let(
            "hex",
            builder.map_new(
                string_type(builder),
                string_type(builder),
                *[builder.entry(str(i), builder.string("%X" % i)) for i in range(16)],
            ),
        ),
        builder.let("ds", builder.list_new(string_type(builder))),
        builder.let(
            "nib", builder.record(builder.entry("v", builder.int_of(0)), builder.entry("n", builder.int_of(0)))
        ),
        builder.foreach(
            builder.use("bs"),
            "b0",
            builder.sequence(
                builder.module_builder.set(
                    builder.field(builder.use("nib"), "v"),
                    builder.module_builder.operator_add(
                        builder.module_builder.operator_mul(builder.field(builder.use("nib"), "v"), builder.int_of(2)),
                        builder.use("b0"),
                    ),
                ),
                builder.increment(builder.field(builder.use("nib"), "n")),
                builder.if_only(
                    builder.equal(builder.field(builder.use("nib"), "n"), builder.int_of(4)),
                    builder.sequence(
                        push(
                            builder,
                            builder.use("ds"),
                            builder.call_method(
                                builder.use("hex"), "get", to_string(builder, builder.field(builder.use("nib"), "v"))
                            ),
                        ),
                        builder.module_builder.set(builder.field(builder.use("nib"), "v"), builder.int_of(0)),
                        builder.module_builder.set(builder.field(builder.use("nib"), "n"), builder.int_of(0)),
                    ),
                ),
            ),
        ),
        return_method(
            builder,
            builder.concatenate(
                builder.string("0x"), builder.field(lay, "prefix"), builder.join(builder.use("ds"), "")
            ),
        ),
    )
    _fn_def(
        builder,
        x,
        "h_float_lit",
        builder.record(builder.entry("fmt", _fmt_t(builder)), builder.entry("d", dbl)),
        string_type(builder),
    )
    function_implementation(
        builder,
        x,
        "h_float_lit",
        body(
            builder,
            builder.match_of(
                argument(builder, "fmt", "hex"),
                "lay",
                None,
                builder.entry(
                    "none",
                    return_method(
                        builder,
                        builder.if_else(
                            builder.equal(argument(builder, "fmt", "bits"), number(builder, 64)),
                            to_string(builder, argument(builder, "d")),
                            to_string(
                                builder,
                                builder.module_builder.as_(
                                    builder.call_method(argument(builder, "d"), "to_float", builder.types_float()), dbl
                                ),
                            ),
                        ),
                    ),
                ),
                builder.entry(
                    "some",
                    builder.sequence(
                        builder.let("bs", builder.list_new(int_type(builder))),
                        # The sign: -0 is told from 0 by the infinity it divides one into; a NaN is positive.
                        builder.let("nan", builder.not_(builder.equal(argument(builder, "d"), argument(builder, "d")))),
                        builder.let(
                            "neg",
                            and_bool(
                                builder,
                                builder.not_(builder.use("nan")),
                                or_bool(
                                    builder,
                                    builder.module_builder.operator_lt(argument(builder, "d"), d(0.0)),
                                    and_bool(
                                        builder,
                                        builder.equal(argument(builder, "d"), d(0.0)),
                                        builder.module_builder.operator_lt(
                                            builder.module_builder.operator_div(d(1.0), argument(builder, "d")), d(0.0)
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        builder.if_else(builder.use("neg"), bit(1), bit(0)),
                        builder.if_else(
                            builder.use("nan"),
                            special(1),
                            builder.if_else(
                                builder.equal(argument(builder, "d"), d(0.0)),
                                zero(),
                                builder.if_else(
                                    or_bool(
                                        builder,
                                        builder.equal(
                                            argument(builder, "d"), builder.module_builder.operator_div(d(1.0), d(0.0))
                                        ),
                                        builder.equal(
                                            argument(builder, "d"), builder.module_builder.operator_div(d(-1.0), d(0.0))
                                        ),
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


def _llvm_str_fn(builder, x):
    """`h_llvm_str`: the string `arg` as an LLVM string literal (quoted; `"`, `\\` and the bytes outside printable
    ASCII as `\\XX` escapes)."""
    entries = []
    for b in range(256):
        text = "\\%02X" % b if b < 32 or b >= 127 or b in (ord('"'), ord("\\")) else ""
        entries.append(builder.entry(str(b), builder.string(text)))
    _fn_def(builder, x, "h_llvm_str", string_type(builder), string_type(builder))
    function_implementation(
        builder,
        x,
        "h_llvm_str",
        body(
            builder,
            builder.let("table", builder.map_new(string_type(builder), string_type(builder), *entries)),
            builder.let("out", builder.list_new(builder.module_builder.types_byte())),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "b",
                builder.sequence(
                    builder.let(
                        "esc",
                        builder.call_method(
                            builder.use("table"),
                            "get",
                            to_string(
                                builder,
                                builder.module_builder.operator_and(
                                    builder.module_builder.as_(builder.use("b"), int_type(builder)),
                                    number(builder, 255),
                                ),
                            ),
                        ),
                    ),
                    builder.if_else(
                        builder.equal(builder.use("esc"), builder.string("")),
                        push(builder, builder.use("out"), builder.use("b")),
                        builder.foreach(
                            builder.call(builder.module_builder.eval_str_utf8(), builder.use("esc")),
                            "eb",
                            push(builder, builder.use("out"), builder.use("eb")),
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.concatenate(
                    builder.string('"'),
                    builder.match_of(
                        builder.call(builder.eval_builtin("str_from_utf8"), builder.use("out")),
                        "__s",
                        None,
                        builder.entry("some", builder.use("__s")),
                        builder.entry(
                            "none",
                            builder.module_builder.panic(builder.string("llvm: escaped string is not valid UTF-8")),
                        ),
                    ),
                    builder.string('"'),
                )
            ),
        ),
    )


def _def_asm_type(builder, x):
    """The type of an inline asm callable (`asm_fn`): its call is the `asm` instruction (`asm sideeffect "<text>",
    "<constraints>"`) taking `base`'s parameters. Each `asm_fn` mints its own type (identified by `id`). `indirect`
    are the parameter indices bound to indirect (`*m`) constraints; `base` and `indirect` are checked at the call,
    where the declaration has a context."""
    base = inner_field(builder, "base")
    self_type(
        builder,
        x,
        "lt_asm",
        builder.concatenate(
            builder.string("asm("),
            inner_field(builder, "text"),
            builder.string(": "),
            interface_call_no_argument(builder, eval_type(builder), "desc", base),
            builder.string(")"),
        ),
        builder.aspect_dispatch(
            lower_use(builder, "lasm_m_id"), aspect_id(builder, "function"), aspect_id(builder, "bind")
        ),
        can_cast_from_self(builder),
        cast_from_self(builder),
        body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")))),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.return_(error_code_value(builder, loc(builder), "llvm asm cannot be cast")),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "lasm_m"),
                    builder.equal(
                        inner_field(builder, "id"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "lasm_m", "id"),
                    ),
                )
            ),
        ),
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_asm"), object_type(builder, "lasm_m"), builder.entry("id", inner_field(builder, "id"))
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_asm"),
            builder.module_builder.eval_aspect_bind(),
            builder.entry("bind", target_mb.bind_empty(builder, "lebinding")),
        )
    )
    checks = [
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), base, "lfn")),
            return_method(
                builder,
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("llvm asm ty must be a function type, not "), type_description(builder, base)
                    ),
                ),
            ),
        ),
        builder.if_only(
            aspect_call(builder, xx(builder), base, "lfn", "varargs"),
            return_method(builder, error_code_value(builder, loc(builder), "llvm asm ty must not be varargs")),
        ),
        builder.if_only(
            builder.field(aspect_call(builder, xx(builder), base, "lfn", "throws"), "is_some"),
            return_method(builder, error_code_value(builder, loc(builder), "llvm asm ty must not throw")),
        ),
        builder.let("asm_ptys", builder.map_new(string_type(builder), eval_type(builder))),
        count_let(builder, "asm_pn"),
        builder.foreach(
            aspect_call(builder, xx(builder), base, "lfn", "params"),
            "asm_p",
            builder.sequence(
                builder.call_method(
                    builder.use("asm_ptys"),
                    "put",
                    builder.tuple(to_string(builder, builder.field(builder.use("asm_pn"), "v")), builder.use("asm_p")),
                ),
                builder.increment(builder.field(builder.use("asm_pn"), "v")),
            ),
        ),
        builder.foreach(
            inner_field(builder, "indirect"),
            "asm_ii",
            builder.sequence(
                builder.if_only(
                    or_bool(
                        builder,
                        builder.module_builder.operator_lt(builder.use("asm_ii"), number(builder, 0)),
                        builder.module_builder.operator_ge(
                            builder.use("asm_ii"), builder.field(builder.use("asm_pn"), "v")
                        ),
                    ),
                    return_method(
                        builder,
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("llvm asm indirect operand "),
                                to_string(builder, builder.use("asm_ii")),
                                builder.string(" is not a parameter index"),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.not_(
                        has_aspect(
                            builder,
                            xx(builder),
                            builder.call_method(
                                builder.use("asm_ptys"), "get", to_string(builder, builder.use("asm_ii"))
                            ),
                            "lptr",
                        )
                    ),
                    return_method(
                        builder,
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("llvm asm indirect operand "),
                                to_string(builder, builder.use("asm_ii")),
                                builder.string(" must be a pointer parameter, not "),
                                type_description(
                                    builder,
                                    builder.call_method(
                                        builder.use("asm_ptys"), "get", to_string(builder, builder.use("asm_ii"))
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    ]
    # Like an extern's, the call is a host boundary for borrowed arguments.
    ret_ty = lowered_interface_call_no_argument(builder, "lfn", "ret", aspect_of(builder, xx(builder), base, "lfn"))
    _fn_call_impl(
        builder,
        x,
        "lt_asm",
        lowered_interface_call_no_argument(builder, "lfn", "params", aspect_of(builder, xx(builder), base, "lfn")),
        ret_ty,
        bool_false(builder),
        builder.option_none(eval_type(builder)),
        checks
        + [
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "function"))),
            builder.let(
                "asm_callee",
                builder.concatenate(
                    builder.string("asm sideeffect "),
                    host_call(builder, "h_llvm_str", inner_field(builder, "text")),
                    builder.string(", "),
                    host_call(builder, "h_llvm_str", inner_field(builder, "constraints")),
                ),
            ),
        ],
        True,
        call_inst=lambda res: _inst(
            builder,
            loc(builder),
            "asm",
            builder.entry("res", res),
            builder.entry("ret", ret_ty),
            builder.entry("callee", builder.use("asm_callee")),
            builder.entry("args", builder.use("args")),
            builder.entry("indirect", inner_field(builder, "indirect")),
        ),
    )


def _lmod_meta_method(builder):
    # `meta(m)`: the metadata item `m` added to the builder's list: a dependency once (by its key: an extern's name,
    # a library's), an `other` as given (the render forwards each gathered builder's list into the module's once, so
    # an item added once appears once; an extern's own metadata is the render's, derived from its dependency).
    return builder.method_implementation(
        builder.use("lmod"),
        "meta",
        object_type(builder, "lmeta"),
        builder.option_type_none(),
        builder.module_builder.option_none_type(),
        builder.stage(
            builder.match_of(
                builder.call_method(builder.use("arg"), "k", builder.tuple()),
                "m",
                None,
                builder.entry(
                    "dep",
                    builder.sequence(
                        builder.let(
                            "key",
                            builder.match_of(
                                builder.call_method(builder.field(builder.use("m"), "dep"), "k", builder.tuple()),
                                "p",
                                None,
                                builder.entry(
                                    "extern",
                                    builder.concatenate(
                                        builder.string("extern "),
                                        parameter_field(builder, "name"),
                                        builder.string(" "),
                                        _ir_of(
                                            builder,
                                            exc.abi_of(
                                                builder,
                                                inner_field(builder, "xx", "value"),
                                                parameter_field(builder, "ty"),
                                            ),
                                        ),
                                        builder.string("("),
                                        builder.call_method(
                                            outer(builder), "params_ir", parameter_field(builder, "ty")
                                        ),
                                        builder.string(")"),
                                        parameter_field(builder, "attrs"),
                                    ),
                                ),
                                builder.entry(
                                    "lib", builder.concatenate(builder.string("lib "), parameter_field(builder, "name"))
                                ),
                            ),
                        ),
                        builder.let("dup", builder.record(builder.entry("v", builder.int_of(0)))),
                        builder.foreach(
                            inner_field(builder, "dep_keys"),
                            "k0",
                            builder.if_only(
                                builder.equal(builder.use("k0"), builder.use("key")),
                                builder.module_builder.set(builder.field(builder.use("dup"), "v"), number(builder, 1)),
                            ),
                        ),
                        builder.if_only(
                            builder.equal(builder.field(builder.use("dup"), "v"), number(builder, 0)),
                            builder.sequence(
                                push(builder, inner_field(builder, "dep_keys"), builder.use("key")),
                                push(builder, inner_field(builder, "meta"), builder.use("arg")),
                            ),
                        ),
                    ),
                ),
                builder.entry("other", push(builder, inner_field(builder, "meta"), builder.use("arg"))),
            )
        ),
    )


def _lmod_render(builder, x):
    # `lneeds.gather`: the needs closure (target_mb.needs_gather); a dependency used but never implemented fails it.
    target_mb.needs_gather(builder, x, "lneeds", "lfunc", "llvm")
    # `render`: the application assembled from this module's units and everything they need, rendered once: the
    # architecture's data layout, the structs (declared in dependency order as the types render), the
    # externs and libs, the globals and constants (each symbol once), every unit as a function under its own debug
    # subprogram, then the debug nodes. Its errors are the gather's.
    method(
        builder,
        x,
        "lmod",
        "render",
        builder.tuple(),
        builder.call(builder.module_builder.types_eresult(), render_t(builder, object_type(builder, "lmeta"))),
        body(
            builder,
            *target_mb.render_gather(
                builder, "lneeds", "lfunc", render_t(builder, lowered_object_type(builder, "lmeta"))
            ),
            # the other builders' items, merged into this module's: structs through `use_struct` (declaring the
            # nested ones first), globals and constants by symbol, externs and libs by key
            builder.let("gl", builder.list_new(lowered_object_type(builder, "lglobal"))),
            builder.let("cl", builder.list_new(lowered_object_type(builder, "lglobal"))),
            builder.let("gnames", builder.list_new(string_type(builder))),
            builder.foreach(
                builder.use("bs"),
                "b0",
                builder.sequence(
                    builder.foreach(
                        builder.call_method(builder.use("b0"), "structs", builder.tuple()),
                        "st",
                        builder.call_method(outer(builder), "use_struct", builder.use("st")),
                    ),
                    *[
                        builder.foreach(
                            builder.call_method(builder.use("b0"), part, builder.tuple()),
                            "g0",
                            builder.sequence(
                                builder.let("gn", builder.call_method(builder.use("g0"), "name", builder.tuple())),
                                builder.let("dup", builder.record(builder.entry("v", bool_false(builder)))),
                                builder.foreach(
                                    builder.use("gnames"),
                                    "n0",
                                    builder.if_only(
                                        builder.equal(builder.use("n0"), builder.use("gn")),
                                        builder.module_builder.set(
                                            builder.field(builder.use("dup"), "v"), builder.boolean(True)
                                        ),
                                    ),
                                ),
                                builder.if_only(
                                    builder.not_(builder.field(builder.use("dup"), "v")),
                                    builder.sequence(
                                        push(builder, builder.use("gnames"), builder.use("gn")),
                                        push(builder, builder.use(dest), builder.use("g0")),
                                    ),
                                ),
                            ),
                        )
                        for part, dest in [("globals", "gl"), ("constants", "cl")]
                    ],
                    builder.if_only(
                        builder.not_(
                            builder.equal(
                                builder.call_method(builder.use("b0"), "id", builder.tuple()),
                                inner_field(builder, "id"),
                            )
                        ),
                        builder.foreach(
                            builder.call_method(builder.use("b0"), "meta", builder.tuple()),
                            "m0",
                            builder.call_method(outer(builder), "meta", builder.use("m0")),
                        ),
                    ),
                ),
            ),
            # the functions: each unit's lines under its own subprogram, every line with a location given the
            # `, !dbg !N` of that location's frame (the debug nodes are numbered here)
            builder.let("fout", builder.list_new(string_type(builder))),
            builder.foreach(
                builder.use("units"),
                "u",
                builder.sequence(
                    builder.let(
                        "fsp",
                        builder.call_method(
                            outer(builder),
                            "dbg_sub",
                            builder.record(
                                builder.entry("name", builder.call_method(builder.use("u"), "name", builder.tuple())),
                                builder.entry("loc", builder.call_method(builder.use("u"), "loc", builder.tuple())),
                            ),
                        ),
                    ),
                    builder.module_builder.set(inner_field(builder, "sp"), builder.use("fsp")),
                    builder.let("lines", builder.list_new(string_type(builder))),
                    builder.let("locs", builder.call_method(builder.use("u"), "locs", builder.tuple())),
                    builder.let("runs", builder.call_method(builder.use("u"), "runs", builder.tuple())),
                    # the runs walked (`_rendered_lets`): `k` lines left in the current run, `sfx` its suffix
                    builder.let(
                        "rw",
                        builder.record(
                            builder.entry("ri", builder.int_of(0)),
                            builder.entry("li", builder.int_of(0)),
                            builder.entry("k", builder.int_of(0)),
                            builder.entry("sfx", builder.string_constant("")),
                        ),
                    ),
                    builder.foreach(
                        builder.call_method(builder.use("u"), "lines", builder.tuple()),
                        "l0",
                        builder.sequence(
                            builder.if_only(
                                builder.equal(builder.field(builder.use("rw"), "k"), builder.int_of(0)),
                                builder.sequence(
                                    builder.let(
                                        "r",
                                        builder.call_method(
                                            builder.use("runs"), "get", builder.field(builder.use("rw"), "ri")
                                        ),
                                    ),
                                    builder.increment(builder.field(builder.use("rw"), "ri")),
                                    builder.if_else(
                                        builder.module_builder.operator_gt(builder.use("r"), builder.int_of(0)),
                                        builder.sequence(
                                            builder.module_builder.set(
                                                builder.field(builder.use("rw"), "k"), builder.use("r")
                                            ),
                                            builder.module_builder.set(
                                                builder.field(builder.use("rw"), "sfx"),
                                                builder.call_method(
                                                    outer(builder),
                                                    "dbg_of",
                                                    builder.option_some(
                                                        loc_type(builder),
                                                        builder.call_method(
                                                            builder.use("locs"),
                                                            "get",
                                                            builder.field(builder.use("rw"), "li"),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                            builder.increment(builder.field(builder.use("rw"), "li")),
                                        ),
                                        builder.sequence(
                                            builder.module_builder.set(
                                                builder.field(builder.use("rw"), "k"),
                                                builder.module_builder.operator_sub(
                                                    builder.int_of(0), builder.use("r")
                                                ),
                                            ),
                                            builder.module_builder.set(
                                                builder.field(builder.use("rw"), "sfx"), builder.string_constant("")
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            push(
                                builder,
                                builder.use("lines"),
                                builder.concatenate(builder.use("l0"), builder.field(builder.use("rw"), "sfx")),
                            ),
                            builder.module_builder.set(
                                builder.field(builder.use("rw"), "k"),
                                builder.module_builder.operator_sub(
                                    builder.field(builder.use("rw"), "k"), builder.int_of(1)
                                ),
                            ),
                        ),
                    ),
                    push(
                        builder,
                        builder.use("fout"),
                        builder.concatenate(
                            builder.call_method(builder.use("u"), "head", builder.tuple()),
                            builder.string(" !dbg !"),
                            to_string(builder, builder.use("fsp")),
                            builder.string(" {\n"),
                            builder.join(builder.use("lines"), "\n"),
                            builder.string("\n}"),
                        ),
                    ),
                ),
            ),
            builder.let("out", builder.list_new(string_type(builder))),
            builder.let("libs", builder.list_new(string_type(builder))),
            # the render's metadata: the module's items (each dependency once, by key), and after an extern's
            # dependency the extern's own `other` metadata (an architecture extension's import), once with it
            builder.let("mout", builder.list_new(lowered_object_type(builder, "lmeta"))),
            push(builder, builder.use("out"), builder.string("declare void @llvm.trap()")),
            builder.foreach(
                inner_field(builder, "meta"),
                "m0",
                builder.sequence(
                    push(builder, builder.use("mout"), builder.use("m0")),
                    builder.match_of(
                        builder.call_method(builder.use("m0"), "k", builder.tuple()),
                        "m",
                        None,
                        builder.entry(
                            "dep",
                            builder.match_of(
                                builder.call_method(builder.field(builder.use("m"), "dep"), "k", builder.tuple()),
                                "p",
                                None,
                                builder.entry(
                                    "extern",
                                    builder.sequence(
                                        push(
                                            builder,
                                            builder.use("out"),
                                            builder.concatenate(
                                                builder.string("declare "),
                                                _ir_of(
                                                    builder,
                                                    exc.abi_of(
                                                        builder,
                                                        inner_field(builder, "xx", "value"),
                                                        parameter_field(builder, "ty"),
                                                    ),
                                                ),
                                                builder.string(" @"),
                                                parameter_field(builder, "name"),
                                                builder.string("("),
                                                builder.call_method(
                                                    outer(builder), "params_ir", parameter_field(builder, "ty")
                                                ),
                                                builder.string(")"),
                                                parameter_field(builder, "attrs"),
                                            ),
                                        ),
                                        builder.foreach(
                                            parameter_field(builder, "meta"),
                                            "o",
                                            push(
                                                builder,
                                                builder.use("mout"),
                                                construct(
                                                    builder,
                                                    "lmeta",
                                                    builder.entry(
                                                        "k",
                                                        builder.call(builder.lower_use("lm_other"), builder.use("o")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.entry(
                                    "lib", push(builder, builder.use("libs"), parameter_field(builder, "name"))
                                ),
                            ),
                        ),
                        builder.entry("other", builder.sequence()),
                    ),
                ),
            ),
            *[
                builder.foreach(
                    builder.use(src),
                    "g0",
                    push(
                        builder,
                        builder.use("out"),
                        builder.concatenate(
                            builder.call_method(builder.use("g0"), "name", builder.tuple()),
                            builder.string(text),
                            _ir_of(builder, builder.call_method(builder.use("g0"), "ty", builder.tuple())),
                            builder.string(" "),
                            builder.call_method(builder.use("g0"), "init", builder.tuple()),
                        ),
                    ),
                )
                for src, text in [("gl", " = internal global "), ("cl", " = private unnamed_addr constant ")]
            ],
            builder.foreach(builder.use("fout"), "f", push(builder, builder.use("out"), builder.use("f"))),
            push(builder, builder.use("out"), builder.string("!llvm.dbg.cu = !{!0}")),
            push(builder, builder.use("out"), builder.string("!llvm.module.flags = !{!1, !2}")),
            builder.let("di", builder.record(builder.entry("v", builder.int_of(0)))),
            builder.foreach(
                inner_field(builder, "dbg"),
                "d",
                builder.sequence(
                    push(
                        builder,
                        builder.use("out"),
                        builder.concatenate(
                            builder.string("!"),
                            to_string(builder, builder.field(builder.use("di"), "v")),
                            builder.string(" = "),
                            builder.use("d"),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("di"), "v")),
                ),
            ),
            # no `target datalayout` nor `target triple`: both are the triple's, named by the platform layer's build
            builder.let("all", builder.list_new(string_type(builder))),
            builder.foreach(
                inner_field(builder, "struct_lines"), "l", push(builder, builder.use("all"), builder.use("l"))
            ),
            builder.foreach(builder.use("out"), "l", push(builder, builder.use("all"), builder.use("l"))),
            builder.return_(
                builder.eresult_ok(
                    render_t(builder, lowered_object_type(builder, "lmeta")),
                    builder.record(
                        builder.entry(
                            "ir", builder.concatenate(builder.join(builder.use("all"), "\n"), builder.string("\n"))
                        ),
                        builder.entry("libs", builder.use("libs")),
                        builder.entry("meta", builder.use("mout")),
                        builder.entry(
                            "frames", builder.call_method(inner_field(builder, "frames"), "render", builder.tuple())
                        ),
                    ),
                )
            ),
        ),
    )


def _mod_new_stmts(builder, id_expr, sip):
    """Statements binding `m` to a fresh builder of identity `id_expr`: empty tables, its own context (a scope and
    an eval context of its own; module code and function bodies compile against it), the module's SipHash cell
    `sip`."""
    return [
        builder.let(
            "m",
            construct(
                builder,
                "lmod",
                builder.entry("id", id_expr),
                builder.entry("n", number(builder, 0)),
                builder.entry("xx", builder.option_none(builder.types_expr_context())),
                builder.entry("structs", builder.list_new(eval_type(builder))),
                builder.entry("struct_lines", builder.list_new(string_type(builder))),
                builder.entry("meta", builder.list_new(lowered_object_type(builder, "lmeta"))),
                builder.entry("dep_keys", builder.list_new(string_type(builder))),
                builder.entry("globals", builder.list_new(lowered_object_type(builder, "lglobal"))),
                builder.entry("constants", builder.list_new(lowered_object_type(builder, "lglobal"))),
                builder.entry("slots", builder.list_new(lowered_object_type(builder, "lalloca"))),
                builder.entry("funcs", builder.list_new(lowered_object_type(builder, "lfunc"))),
                builder.entry("uses", builder.list_new(lowered_object_type(builder, "ldepuse"))),
                builder.entry("sip_cell", sip),
                builder.entry("exc_slots", builder.map_new(string_type(builder), string_type(builder))),
                builder.entry("exit_slots", builder.map_new(string_type(builder), string_type(builder))),
                builder.entry("suspends", builder.map_new(string_type(builder), code_type(builder))),
                builder.entry("labels", builder.list_new(lowered_object_type(builder, "llabel"))),
                builder.entry(
                    "frames", builder.call(builder.lower(builder.field(builder.use("srcmap"), "new")), builder.tuple())
                ),
                builder.entry(
                    "dbg", builder.list_new(string_type(builder), *[builder.string(node) for node in DBG_HEADER])
                ),
                builder.entry(
                    "dbg_keys", builder.map_new(string_type(builder), builder.module_builder.types_int_box())
                ),
                builder.entry("sp", builder.int_of(0)),
                builder.entry("strict", builder.boolean(False)),
            ),
        ),
        builder.let(
            "tgt",
            construct(
                builder,
                "ltarget",
                builder.entry("mod", builder.use("m")),
                builder.entry("fret", builder.option_none(builder.module_builder.eval_type())),
            ),
        ),
        builder.let("vx", builder.call(builder.eval_builtin("eval_context"), builder.tuple())),
        builder.let(
            "sc",
            builder.call(
                builder.eval_builtin("scope"),
                builder.record(
                    builder.entry("vx", builder.use("vx")),
                    builder.entry(
                        "entries",
                        builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_binding()),
                    ),
                ),
            ),
        ),
        builder.let(
            "ctx",
            builder.call(
                builder.eval_builtin("expr_context"),
                builder.record(
                    builder.entry("scope", builder.use("sc")),
                    builder.entry(
                        "target", builder.module_builder.as_(builder.use("tgt"), builder.module_builder.eval_target())
                    ),
                    builder.entry("vx", builder.use("vx")),
                    builder.entry("exception_type", builder.module_builder.option_none_type()),
                ),
            ),
        ),
        builder.call_method(builder.use("m"), "set_xx", builder.use("ctx")),
    ]


def _lmod_dbg(builder, x):
    """The module's debug metadata: `dbg_sub` adds a function's subprogram node, `dbg_of` the `!dbg` suffix of an
    instruction at a location (one DILocation node per frame and subprogram)."""
    method(
        builder,
        x,
        "lmod",
        "dbg_sub",
        builder.record(builder.entry("name", string_type(builder)), builder.entry("loc", loc_type(builder))),
        int_type(builder),
        builder.sequence(
            builder.let("f", builder.call_method(inner_field(builder, "frames"), "index", argument(builder, "loc"))),
            builder.let("id", builder.field(inner_field(builder, "dbg"), "len")),
            push(
                builder,
                inner_field(builder, "dbg"),
                builder.concatenate(
                    builder.string('distinct !DISubprogram(name: "'),
                    argument(builder, "name"),
                    builder.string('", scope: !3, file: !3, line: '),
                    to_string(builder, builder.module_builder.operator_add(builder.use("f"), builder.int_of(1))),
                    builder.string(", type: !4, spFlags: DISPFlagDefinition, unit: !0)"),
                ),
            ),
            builder.return_(builder.use("id")),
        ),
    )
    method(
        builder,
        x,
        "lmod",
        "dbg_of",
        _loc_opt_t(builder),
        string_type(builder),
        builder.sequence(
            builder.if_only(
                builder.not_(builder.field(builder.use("arg"), "is_some")), builder.return_(builder.string_constant(""))
            ),
            builder.let(
                "f",
                builder.call_method(
                    inner_field(builder, "frames"), "index", builder.field(builder.use("arg"), "value")
                ),
            ),
            builder.let(
                "key",
                builder.concatenate(
                    to_string(builder, builder.use("f")),
                    builder.string(":"),
                    to_string(builder, inner_field(builder, "sp")),
                ),
            ),
            builder.if_only(
                builder.not_(builder.call_method(inner_field(builder, "dbg_keys"), "has", builder.use("key"))),
                builder.sequence(
                    builder.call_method(
                        inner_field(builder, "dbg_keys"),
                        "put",
                        builder.tuple(builder.use("key"), builder.field(inner_field(builder, "dbg"), "len")),
                    ),
                    push(
                        builder,
                        inner_field(builder, "dbg"),
                        builder.concatenate(
                            builder.string("!DILocation(line: "),
                            to_string(
                                builder, builder.module_builder.operator_add(builder.use("f"), builder.int_of(1))
                            ),
                            builder.string(", column: 0, scope: !"),
                            to_string(builder, inner_field(builder, "sp")),
                            builder.string(")"),
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.concatenate(
                    builder.string(", !dbg !"),
                    to_string(
                        builder,
                        builder.module_builder.as_(
                            builder.call_method(inner_field(builder, "dbg_keys"), "get", builder.use("key")),
                            builder.module_builder.types_int(),
                        ),
                    ),
                )
            ),
        ),
    )


def _fn_call_impl(builder, x, obj, params, ret, varargs, throws, callee, boundary, call_inst=None):
    """The `function` aspect of a callable llvm type (`target_mb.fn_call_impl`): a `call` of `fnv` over `args`, or
    the instruction `call_inst(res)` makes (inline asm). A callee that throws (`throws` some) returns its ABI
    aggregate (`exc.h_abi_ret`): the call extracts the flag and the exception into an `excheck` (resolved by
    `guarded`, or the function compile) and its value at 1."""

    if call_inst is None:

        def call_inst(res):
            return _inst(
                builder,
                loc(builder),
                "call",
                builder.entry("res", res),
                builder.entry("fn", builder.use("fnv")),
                builder.entry("args", builder.use("args")),
            )

    def extv(res, agg, idx):
        return _inst(
            builder,
            loc(builder),
            "extv",
            builder.entry("res", res),
            builder.entry("agg", agg),
            builder.entry("idx", idx),
        )

    def throwing_call(value_res):
        """Statements of a call of a throwing callee: the aggregate, its flag and exception checked; `value_res`
        (an option of a typed register) receives the value."""
        return builder.sequence(
            builder.let("abi", exc.abi_ret(builder, xx(builder), ret, throws)),
            builder.let("aggv", _lval_new(builder, builder.use("abi"), _fresh(builder, _xmod(builder)))),
            push(
                builder,
                builder.use("out"),
                call_inst(builder.option_some(lowered_object_type(builder, "lval"), builder.use("aggv"))),
            ),
            builder.let("flagv", _lval_new(builder, _int_ty(builder, "i1"), _fresh(builder, _xmod(builder)))),
            push(builder, builder.use("out"), extv(builder.use("flagv"), builder.use("aggv"), builder.int_of(0))),
            builder.let("excv", _lval_new(builder, builder.field(throws, "value"), _fresh(builder, _xmod(builder)))),
            push(
                builder,
                builder.use("out"),
                extv(
                    builder.use("excv"),
                    builder.use("aggv"),
                    builder.if_else(
                        has_aspect(builder, xx(builder), ret, "lvoid"), builder.int_of(1), builder.int_of(2)
                    ),
                ),
            ),
            push(
                builder,
                builder.use("out"),
                _inst(
                    builder,
                    loc(builder),
                    "excheck",
                    builder.entry("flag", builder.use("flagv")),
                    builder.entry("exc", builder.use("excv")),
                ),
            ),
            builder.match_of(
                value_res,
                "vr",
                None,
                builder.entry(
                    "some",
                    push(builder, builder.use("out"), extv(builder.use("vr"), builder.use("aggv"), builder.int_of(1))),
                ),
                builder.entry("none", builder.sequence()),
            ),
        )

    def call_valued():
        return [
            builder.let("rv", _lval_new(builder, ret, _fresh(builder, _xmod(builder)))),
            builder.if_else(
                builder.field(throws, "is_some"),
                throwing_call(builder.option_some(lowered_object_type(builder, "lval"), builder.use("rv"))),
                push(
                    builder,
                    builder.use("out"),
                    call_inst(builder.option_some(lowered_object_type(builder, "lval"), builder.use("rv"))),
                ),
            ),
        ], builder.use("rv")

    def call_void():
        return [
            builder.if_else(
                builder.field(throws, "is_some"),
                throwing_call(builder.option_none(lowered_object_type(builder, "lval"))),
                push(builder, builder.use("out"), call_inst(builder.option_none(lowered_object_type(builder, "lval")))),
            )
        ]

    target_mb.function_call_implementation(
        builder,
        x,
        obj,
        params,
        ret,
        callee,
        boundary,
        insts_new=lambda: _insts_new(builder),
        append_code=lambda out, code: append_code(builder, out, code),
        code_of=lambda insts: _code_of(builder, insts),
        xmod=lambda: _xmod(builder),
        val_t=lowered_object_type(builder, "lval"),
        val_of=lambda cv: _lval_of(builder, cv),
        operand=lambda xx_, loc_, mod_, ty_, cv: _operand(builder, xx_, loc_, mod_, ty_, cv),
        varargs=varargs,
        is_void=lambda ty_: has_aspect(builder, xx(builder), ty_, "lvoid"),
        call_void=call_void,
        call_valued=call_valued,
        exception_type=throws,
    )


def _kptr(builder, pointee):
    """In a body under the module-level `k`: the pointer type to `pointee`."""
    return builder.call(builder.field(builder.lower_use("k"), "h_ptr"), pointee)


def _kglobal(builder, ref, base, mem):
    """In a body under the module-level `k`: the lowering wrapper (`eval.lower_empty`) over the global type naming
    the symbol `ref` of `base` (`mem`: storage, else a constant reference): what a declaration is in host code,
    and an empty of that type once lowered into an llvm body."""
    return builder.call(
        builder.module_builder.eval_lower_empty(),
        builder.module_builder.as_(
            builder.call(
                builder.field(builder.lower_use("k"), "lt_global_new"),
                builder.record(
                    builder.entry("ref", ref), builder.entry("base", base), builder.entry("mem", builder.boolean(mem))
                ),
            ),
            eval_type(builder),
        ),
    )


def _declaration_fns(builder, y):
    """The declarations as host functions (`extern_fn`, `func_fn`, `export_fn`, `ref_fn`): each yields the lowering
    wrapper over the llvm type that names the symbol, so a declaration is a host value, and an empty of its type
    inside an llvm body."""
    mod_t = builder.field(builder.use("mod_o"), "type")
    target_mb.function_definition(
        builder,
        y,
        "llvm",
        "extern_fn",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("libs", builder.list_type(string_type(builder))),
        ),
        builder.module_builder.eval_value(),
    )
    target_mb.function_implementation(
        builder,
        y,
        "extern_fn",
        body(
            builder,
            builder.return_(
                builder.call(
                    builder.module_builder.eval_lower_empty(),
                    builder.call(
                        builder.field(builder.lower_use("k"), "h_extern_t"),
                        builder.record(
                            builder.entry("name", argument(builder, "name")),
                            builder.entry("ty", argument(builder, "ty")),
                            builder.entry("libs", argument(builder, "libs")),
                            builder.entry("attrs", builder.string_constant("")),
                            builder.entry(
                                "meta", builder.list_new(builder.field(builder.lower_use("k"), "meta_other_t"))
                            ),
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
        target_mb.function_definition(
            builder,
            y,
            "llvm",
            name,
            builder.record(
                builder.entry("mod", mod_t),
                builder.entry("name", string_type(builder)),
                builder.entry("params", builder.list_type(string_type(builder))),
                builder.entry("ty", eval_type(builder)),
                builder.entry("body", builder.module_builder.types_expr()),
                *([builder.entry("attrs", string_type(builder))] if attrs else []),
            ),
            builder.module_builder.eval_value(),
        )
        target_mb.function_module_throws(builder, name)
        target_mb.function_implementation(
            builder,
            y,
            name,
            body(
                builder,
                builder.let(
                    "sym",
                    tm.module_must(
                        builder,
                        builder.call_method(
                            builder.call_method(argument(builder, "mod"), "m", builder.tuple()),
                            "func",
                            builder.record(
                                builder.entry("name", argument(builder, "name")),
                                builder.entry("params", argument(builder, "params")),
                                builder.entry("ty", argument(builder, "ty")),
                                builder.entry("body", argument(builder, "body")),
                                builder.entry("public", builder.boolean(public)),
                                builder.entry("strict", builder.boolean(strict)),
                                builder.entry(
                                    "attrs",
                                    (
                                        builder.concatenate(builder.string(" "), argument(builder, "attrs"))
                                        if attrs
                                        else builder.string_constant("")
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.return_(_kglobal(builder, builder.use("sym"), argument(builder, "ty"), False)),
            ),
        )
    target_mb.function_definition(
        builder,
        y,
        "llvm",
        "ref_fn",
        builder.record(builder.entry("ref", string_type(builder)), builder.entry("ty", eval_type(builder))),
        builder.module_builder.eval_value(),
    )
    target_mb.function_implementation(
        builder,
        y,
        "ref_fn",
        body(builder, builder.return_(_kglobal(builder, argument(builder, "ref"), argument(builder, "ty"), False))),
    )
    target_mb.function_definition(
        builder,
        y,
        "llvm",
        "asm_fn",
        builder.record(
            builder.entry("text", string_type(builder)),
            builder.entry("constraints", string_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("indirect", builder.list_type(int_type(builder))),
        ),
        builder.module_builder.eval_value(),
    )
    target_mb.function_implementation(
        builder,
        y,
        "asm_fn",
        body(
            builder,
            builder.return_(
                builder.call(
                    builder.module_builder.eval_lower_empty(),
                    builder.module_builder.as_(
                        builder.call(
                            builder.field(builder.lower_use("k"), "lt_asm_new"),
                            builder.record(
                                builder.entry("id", target_mb.fresh_unique(builder)),
                                builder.entry("text", argument(builder, "text")),
                                builder.entry("constraints", argument(builder, "constraints")),
                                builder.entry("base", argument(builder, "ty")),
                                builder.entry("indirect", argument(builder, "indirect")),
                            ),
                        ),
                        eval_type(builder),
                    ),
                )
            ),
        ),
    )


# how llvm compiles a function dependency (`tm.dep_compile`): a unit is an `lfunc`, the function is not public and
# strict as the dependency says
_DEP = tm.DependencyCompile(
    "lfunc",
    ".",
    lambda builder, f: _mod_new_stmts(builder, f("id"), f("sip")),
    lambda builder, field: (
        builder.entry("public", builder.boolean(False)),
        builder.entry("strict", field("strict")),
        builder.entry("attrs", builder.string_constant("")),
    ),
)


def _plain_tail(builder):
    """`func_at`'s end: the function's slots as allocas, its exits lowered to the ABI (`exc.h_fn_exits`), the
    function defined; the symbol is the result. A suspension in the body is an error: only a coroutine (`coro_at`)
    suspends."""
    return [
        builder.foreach(
            builder.use("out"),
            "i0",
            builder.match_of(
                builder.call_method(builder.use("i0"), "k", builder.tuple()),
                "q",
                builder.sequence(),
                builder.entry(
                    "suspend",
                    return_method(
                        builder,
                        builder.eresult_error(
                            string_type(builder),
                            builder.use("loc"),
                            builder.string("suspend outside a coroutine: only a `coro_fn` body suspends"),
                        ),
                    ),
                ),
            ),
        ),
        builder.let(
            "fout",
            host_call_record(
                builder,
                "h_fn_exits",
                builder.entry("mod", outer(builder)),
                builder.entry("loc", builder.use("loc")),
                builder.entry("insts", builder.use("out")),
                builder.entry("abi", builder.use("abi")),
                builder.entry("throws", builder.use("throws")),
                builder.entry("is_void", builder.use("is_void")),
            ),
        ),
        builder.let("allocas", builder.list_new(lowered_object_type(builder, "lalloca"))),
        builder.let("si", builder.record(builder.entry("i", builder.int_of(0)))),
        builder.foreach(
            inner_field(builder, "slots"),
            "s0",
            builder.sequence(
                builder.if_only(
                    builder.module_builder.operator_ge(
                        builder.field(builder.use("si"), "i"), builder.field(builder.use("sstart"), "v")
                    ),
                    push(builder, builder.use("allocas"), builder.use("s0")),
                ),
                builder.increment(builder.field(builder.use("si"), "i")),
            ),
        ),
        builder.call_method(
            outer(builder),
            "define_fn",
            builder.record(
                builder.entry("name", builder.use("fname")),
                builder.entry("ret", builder.use("abi")),
                builder.entry("sig", builder.use("sig")),
                builder.entry("insts", builder.use("fout")),
                builder.entry("allocas", builder.use("allocas")),
                builder.entry("loc", builder.use("loc")),
                builder.entry("public", argument(builder, "public")),
                builder.entry("attrs", argument(builder, "attrs")),
            ),
        ),
        builder.return_(
            builder.eresult_ok(string_type(builder), builder.concatenate(builder.string("@"), builder.use("fname")))
        ),
    ]


def _define_fn_method(builder, x):
    """`lmod.define_fn{name, ret, sig, insts, allocas, loc, public, host}`: the function `name` rendered (its define
    head, exported to the host under its name when `host`, the allocas, then `render_insts` over the instructions;
    strict as this builder is) and recorded as a unit of this builder, for the assembler."""
    method(
        builder,
        x,
        "lmod",
        "define_fn",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("ret", eval_type(builder)),
            builder.entry("sig", builder.list_type(string_type(builder))),
            builder.entry("insts", builder.list_type(object_type(builder, "linst"))),
            builder.entry("allocas", builder.list_type(object_type(builder, "lalloca"))),
            builder.entry("loc", loc_type(builder)),
            builder.entry("public", bool_type(builder)),
            builder.entry("attrs", string_type(builder)),
        ),
        builder.tuple(),
        builder.sequence(
            *_rendered_lets(builder),
            builder.foreach(
                argument(builder, "allocas"),
                "s0",
                _emit_bare(
                    builder,
                    builder.concatenate(
                        builder.string("  "),
                        builder.call_method(builder.use("s0"), "name", builder.tuple()),
                        builder.string(" = alloca "),
                        _ir_of(builder, builder.call_method(builder.use("s0"), "ty", builder.tuple())),
                    ),
                ),
            ),
            _run_flush(builder),
            builder.let("r", builder.call_method(outer(builder), "render_insts", argument(builder, "insts"))),
            builder.foreach(
                builder.field(builder.use("r"), "lines"), "l0", push(builder, builder.use("out"), builder.use("l0"))
            ),
            builder.foreach(
                builder.field(builder.use("r"), "locs"), "l1", push(builder, builder.use("locs"), builder.use("l1"))
            ),
            builder.foreach(
                builder.field(builder.use("r"), "runs"), "l2", push(builder, builder.use("runs"), builder.use("l2"))
            ),
            push(
                builder,
                inner_field(builder, "funcs"),
                construct(
                    builder,
                    "lfunc",
                    builder.entry("sym", argument(builder, "name")),
                    builder.entry("name", argument(builder, "name")),
                    builder.entry("public", argument(builder, "public")),
                    builder.entry(
                        "head",
                        builder.concatenate(
                            # Only public functions are linkable symbols; nothing here unwinds.
                            builder.if_else(
                                argument(builder, "public"),
                                builder.string_constant("define "),
                                builder.string_constant("define internal "),
                            ),
                            _ir_of(builder, argument(builder, "ret")),
                            builder.string(" @"),
                            argument(builder, "name"),
                            builder.string("("),
                            builder.join(argument(builder, "sig"), ", "),
                            builder.string(") nounwind"),
                            _strictfp(builder),
                            argument(builder, "attrs"),
                        ),
                    ),
                    builder.entry("lines", builder.use("out")),
                    builder.entry("locs", builder.use("locs")),
                    builder.entry("runs", builder.use("runs")),
                    builder.entry("loc", argument(builder, "loc")),
                    builder.entry(
                        "needs",
                        target_mb.object_value(
                            builder, "lneeds", builder.call_method(outer(builder), "needs", builder.tuple())
                        ),
                    ),
                ),
            ),
            builder.return_(builder.tuple()),
        ),
    )


def _fn_method(builder, x, is_coro):
    """The function compile as an `lmod` method: `func_at` (a plain function: its symbol) or, with `is_coro`,
    `coro_at` (a coroutine: the body compiled the same way, its parameter stores kept apart, then split into the
    frame type and the `init`/`resume`/`result` functions, see `coro.split_tail`)."""
    rt = coro.result_t(builder) if is_coro else string_type(builder)

    def _unwrap_r(builder, res):
        return unwrap_method(builder, res, rt)

    def gathered_r(c):
        """The statement returning the errors gathered in the expr_err list `c`, if any."""
        return builder.if_only(
            builder.not_(builder.equal(builder.field(builder.use(c), "len"), builder.int_of(0))),
            return_method(builder, builder.eresult_errors(rt, builder.use(c))),
        )

    method(
        builder,
        x,
        "lmod",
        "coro_at" if is_coro else "func_at",
        builder.record(
            builder.entry("sym", string_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("params", builder.list_type(string_type(builder))),
            builder.entry("ty", eval_type(builder)),
            builder.entry("body", builder.module_builder.types_expr()),
            *(
                []
                if is_coro
                else [
                    builder.entry("public", bool_type(builder)),
                    builder.entry("strict", bool_type(builder)),
                    builder.entry("attrs", string_type(builder)),
                ]
            ),
        ),
        builder.call(builder.module_builder.types_eresult(), rt),
        body(
            builder,
            # A public function keeps its name, the symbol other objects link against; any other function's name
            # is a hint, minted into a module-unique symbol.
            builder.let("fname", argument(builder, "sym")),
            # A strict function (`strictfp`: the floating point environment is the program's, e.g. an x87 control
            # word loaded by inline asm) has every float operation and conversion constrained (round.dynamic,
            # fpexcept.strict) and every call strictfp; a coroutine is never strict (the builder compiles this one
            # function).
            builder.module_builder.set(
                inner_field(builder, "strict"), builder.boolean(False) if is_coro else argument(builder, "strict")
            ),
            builder.let("loc", builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body"))),
            builder.let(
                "ptypes",
                aspect_call(builder, inner_field(builder, "xx", "value"), argument(builder, "ty"), "lfn", "params"),
            ),
            builder.let(
                "fret", aspect_call(builder, inner_field(builder, "xx", "value"), argument(builder, "ty"), "lfn", "ret")
            ),
            # The exception the function throws (the body's exception type) and its ABI result.
            builder.let(
                "throws",
                aspect_call(builder, inner_field(builder, "xx", "value"), argument(builder, "ty"), "lfn", "throws"),
            ),
            builder.let(
                "abi",
                exc.abi_ret(builder, inner_field(builder, "xx", "value"), builder.use("fret"), builder.use("throws")),
            ),
            count_let(builder, "sstart"),
            count_loop(builder, "sstart", inner_field(builder, "slots")),
            builder.let("pnames", builder.map_new(string_type(builder), string_type(builder))),
            builder.let("ni", builder.record(builder.entry("i", builder.int_of(0)))),
            builder.foreach(
                argument(builder, "params"),
                "pn",
                builder.sequence(
                    builder.call_method(
                        builder.use("pnames"),
                        "put",
                        builder.tuple(to_string(builder, builder.field(builder.use("ni"), "i")), builder.use("pn")),
                    ),
                    builder.increment(builder.field(builder.use("ni"), "i")),
                ),
            ),
            builder.let("out", _insts_new(builder)),
            # The parameter stores: a plain function's body starts with them; a coroutine's `init` holds them.
            *([builder.let("pre", _insts_new(builder))] if is_coro else []),
            # The function's own context first: its parameters bind in its body scope, not the module's.
            builder.let("vx", builder.call(builder.eval_builtin("eval_context"), builder.tuple())),
            builder.let(
                "tgt",
                construct(
                    builder,
                    "ltarget",
                    builder.entry("mod", outer(builder)),
                    builder.entry("fret", builder.option_some(builder.module_builder.eval_type(), builder.use("fret"))),
                ),
            ),
            builder.let(
                "pctx",
                builder.call(
                    builder.eval_builtin("expr_context"),
                    builder.record(
                        builder.entry(
                            "scope",
                            builder.call(
                                builder.eval_builtin("scope"),
                                builder.record(
                                    builder.entry("vx", builder.use("vx")),
                                    builder.entry(
                                        "entries",
                                        builder.map_new(
                                            builder.module_builder.types_constkey(),
                                            builder.module_builder.eval_binding(),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        builder.entry(
                            "target",
                            builder.module_builder.as_(builder.use("tgt"), builder.module_builder.eval_target()),
                        ),
                        builder.entry("vx", builder.use("vx")),
                        builder.entry("exception_type", builder.use("throws")),
                    ),
                ),
            ),
            builder.let(
                "entries",
                builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_binding()),
            ),
            builder.let("pi", builder.record(builder.entry("i", builder.int_of(0)))),
            builder.let("sig", builder.list_new(string_type(builder))),
            # every parameter is bound before any failure leaves
            tm.gather_let(builder, "__fpc"),
            builder.foreach(
                builder.use("ptypes"),
                "pty",
                builder.sequence(
                    builder.let(
                        "an",
                        builder.concatenate(
                            builder.string("%a"), to_string(builder, builder.field(builder.use("pi"), "i"))
                        ),
                    ),
                    builder.let("s", builder.call_method(outer(builder), "slot", builder.use("pty"))),
                    push(
                        builder,
                        builder.use("sig"),
                        builder.concatenate(
                            _ir_of(builder, builder.use("pty")), builder.string(" "), builder.use("an")
                        ),
                    ),
                    push(
                        builder,
                        builder.use("pre" if is_coro else "out"),
                        _store_inst(
                            builder,
                            builder.use("loc"),
                            _lval_new(builder, builder.use("pty"), builder.use("an")),
                            builder.use("s"),
                        ),
                    ),
                    builder.module_builder.labeled(
                        "__fpl",
                        builder.call_method(
                            builder.use("entries"),
                            "put",
                            builder.tuple(
                                builder.call_method(
                                    builder.use("pnames"),
                                    "get",
                                    to_string(builder, builder.field(builder.use("pi"), "i")),
                                ),
                                tm.unwrap_or(
                                    builder,
                                    interface_call(
                                        builder,
                                        builder.module_builder.eval_aspect_initial_bind(),
                                        "initial_bind",
                                        aspect_of_type(
                                            builder,
                                            builder.use("pctx"),
                                            builder.use("pty"),
                                            builder.module_builder.eval_aspect_initial_bind(),
                                        ),
                                        builder.record(
                                            builder.entry("xx", builder.use("pctx")),
                                            builder.entry("loc", builder.use("loc")),
                                            builder.entry(
                                                "slot",
                                                host_call_record(
                                                    builder,
                                                    "h_param_slot",
                                                    builder.entry("xx", inner_field(builder, "xx", "value")),
                                                    builder.entry("loc", builder.use("loc")),
                                                    builder.entry("mod", outer(builder)),
                                                    builder.entry("ty", builder.use("pty")),
                                                    builder.entry("ptr", builder.use("s")),
                                                    builder.entry("out", builder.use("pre" if is_coro else "out")),
                                                ),
                                            ),
                                        ),
                                    ),
                                    tm.fail_collect(builder, "__fpc", builder.module_builder.return_label("__fpl")),
                                ),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("pi"), "i")),
                ),
            ),
            gathered_r("__fpc"),
            builder.let(
                "sc",
                builder.call(
                    builder.eval_builtin("scope_nested"),
                    builder.record(
                        builder.entry("xx", builder.use("pctx")), builder.entry("entries", builder.use("entries"))
                    ),
                ),
            ),
            builder.let(
                "ctx",
                builder.call(
                    builder.eval_builtin("expr_context"),
                    builder.record(
                        builder.entry("scope", builder.use("sc")),
                        builder.entry(
                            "target",
                            builder.module_builder.as_(builder.use("tgt"), builder.module_builder.eval_target()),
                        ),
                        builder.entry("vx", builder.use("vx")),
                        builder.entry("exception_type", builder.use("throws")),
                    ),
                ),
            ),
            # A coroutine destroyed before its first step drops its parameters: their drop glue, taken now, before
            # the body moves any. The body's suspensions put their glue on the module's `suspends`: the coroutine's
            # own map while its body compiles, the outer one restored after.
            *(
                [
                    *coro.pre_body(builder, lambda r: _unwrap_r(builder, r)),
                    builder.let("outer_suspends", inner_field(builder, "suspends")),
                    builder.module_builder.set(
                        inner_field(builder, "suspends"), builder.map_new(string_type(builder), code_type(builder))
                    ),
                ]
                if is_coro
                else []
            ),
            builder.let(
                "r",
                _unwrap_r(
                    builder,
                    builder.call(
                        builder.module_builder.eval_const_eval_function(),
                        builder.record(
                            builder.entry("xx", builder.use("ctx")), builder.entry("staged", argument(builder, "body"))
                        ),
                    ),
                ),
            ),
            builder.let("ended", code_value_ended(builder, builder.use("r"))),
            target_mb.function_result_check(
                builder,
                builder.use("ctx"),
                builder.use("loc"),
                builder.use("r"),
                lambda errs: return_method(builder, builder.eresult_errors(rt, errs)),
            ),
            builder.let("is_void", has_aspect(builder, builder.use("ctx"), builder.use("fret"), "lvoid")),
            # The body's result (its last value, or what its returns yielded) is cast to the declared result type.
            builder.if_only(
                and_bool(builder, builder.use("is_void"), _is_llvm(builder, builder.use("ctx"), builder.use("r"))),
                return_method(
                    builder,
                    builder.eresult_error(rt, builder.use("loc"), builder.string("void function body yields a value")),
                ),
            ),
            # A body that never falls through (an endless loop) has no value to return.
            builder.let(
                "need_cast",
                and_bool(
                    builder,
                    builder.not_(builder.use("is_void")),
                    or_bool(
                        builder, builder.not_(builder.use("ended")), code_value_has_value(builder, builder.use("r"))
                    ),
                ),
            ),
            # A sequence falls through without a value: a function with a result returns it (`return`).
            builder.if_only(
                and_bool(
                    builder,
                    builder.not_(builder.use("is_void")),
                    and_bool(
                        builder,
                        builder.not_(builder.use("ended")),
                        builder.not_(code_value_has_value(builder, builder.use("r"))),
                    ),
                ),
                return_method(
                    builder,
                    builder.eresult_error(
                        rt,
                        builder.use("loc"),
                        builder.concatenate(
                            builder.string("function body yields no value but the function returns "),
                            interface_call_no_argument(
                                builder, builder.module_builder.eval_type(), "desc", builder.use("fret")
                            ),
                        ),
                    ),
                ),
            ),
            # The result's cast and the scope's drop are both taken before any failure leaves.
            tm.gather_let(builder, "__frc"),
            tm.part_option(
                builder,
                "__frc",
                "v",
                code_value_type(builder),
                lambda v_fail: [
                    builder.let(
                        "v",
                        tm.unwrap_or(
                            builder,
                            builder.if_else(
                                builder.use("need_cast"),
                                as_eresult(
                                    builder,
                                    _operand(
                                        builder,
                                        builder.use("ctx"),
                                        builder.use("loc"),
                                        outer(builder),
                                        builder.use("fret"),
                                        builder.use("r"),
                                    ),
                                    code_value_type(builder),
                                ),
                                ok_code_value(builder, builder.use("r")),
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
            builder.let(
                "dc_o",
                builder.module_builder.labeled(
                    "__frd",
                    builder.sequence(
                        builder.if_only(
                            builder.use("ended"),
                            builder.module_builder.return_to("__frd", builder.option_none(code_type(builder))),
                        ),
                        builder.let(
                            "dc",
                            tm.unwrap_or(
                                builder,
                                builder.call(
                                    builder.eval_builtin("drop_scope"),
                                    builder.record(
                                        builder.entry("xx", builder.use("ctx")),
                                        builder.entry("loc", builder.use("loc")),
                                        builder.entry("fork", builder.boolean(False)),
                                    ),
                                ),
                                tm.fail_collect(
                                    builder,
                                    "__frc",
                                    builder.module_builder.return_to("__frd", builder.option_none(code_type(builder))),
                                ),
                            ),
                        ),
                        builder.module_builder.return_to(
                            "__frd", builder.option_some(code_type(builder), builder.use("dc"))
                        ),
                    ),
                ),
            ),
            gathered_r("__frc"),
            tm.part_value(builder, "v"),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
            builder.if_only(
                builder.field(builder.use("dc_o"), "is_some"),
                append_code(builder, builder.use("out"), builder.field(builder.use("dc_o"), "value")),
            ),
            builder.if_only(
                and_bool(builder, builder.not_(builder.use("ended")), builder.use("is_void")),
                push(
                    builder,
                    builder.use("out"),
                    _inst(
                        builder,
                        builder.use("loc"),
                        "ret",
                        builder.entry("val", builder.option_none(lowered_object_type(builder, "lval"))),
                    ),
                ),
            ),
            builder.if_only(
                builder.use("need_cast"),
                push(
                    builder,
                    builder.use("out"),
                    _inst(
                        builder,
                        builder.use("loc"),
                        "ret",
                        builder.entry(
                            "val",
                            builder.option_some(
                                lowered_object_type(builder, "lval"), _lval_of(builder, builder.use("v"))
                            ),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                builder.use("out"),
                "d0",
                builder.match_of(
                    builder.call_method(builder.use("d0"), "k", builder.tuple()),
                    "p",
                    builder.sequence(),
                    builder.entry(
                        "meta", builder.call_method(outer(builder), "meta", parameter_field(builder, "meta"))
                    ),
                ),
            ),
            # A call's exception check nothing guarded (no cleanup, no catch between the call and the function's
            # exit): the exception leaves the function straight away.
            builder.let(
                "out",
                host_call_record(
                    builder,
                    "h_exc_lower",
                    builder.entry("mod", outer(builder)),
                    builder.entry("insts", builder.use("out")),
                ),
            ),
            *(
                [
                    builder.let("suspends", inner_field(builder, "suspends")),
                    builder.module_builder.set(inner_field(builder, "suspends"), builder.use("outer_suspends")),
                    *coro.split_tail(builder, rt),
                ]
                if is_coro
                else _plain_tail(builder)
            ),
        ),
    )


def _fnptr_dep_fns(builder, x):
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
    define_object(builder, x, "lfkey", "llvm function key", builder.record(builder.entry("ty", eval_type(builder))))
    accessor(builder, x, "lfkey", "ty", eval_type(builder))
    _fn_def(
        builder,
        x,
        "h_fn_key",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("ty", eval_type(builder)),
        ),
        object_type(builder, "lfkey"),
    )
    function_fails(builder, "h_fn_key")
    st = argument(builder, "ty")

    def is_declared_fn(ty_):
        return and_bool(
            builder,
            has_aspect(builder, xx(builder), ty_, "lgtype_m"),
            has_aspect(builder, xx(builder), aspect_call(builder, xx(builder), ty_, "lgtype_m", "base"), "lfn"),
        )

    function_implementation(
        builder,
        x,
        "h_fn_key",
        body(
            builder,
            builder.if_only(
                builder.not_(or_bool(builder, has_aspect(builder, xx(builder), st, "lfdep_m"), is_declared_fn(st))),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("llvm: not a function dependency or declared function: "),
                        type_description(builder, st),
                    ),
                ),
            ),
            builder.return_(construct(builder, "lfkey", builder.entry("ty", st))),
        ),
    )
    _fn_def(
        builder,
        x,
        "h_dep_key",
        builder.record(builder.entry("dep", builder.module_builder.eval_value())),
        object_type(builder, "lfkey"),
    )
    function_implementation(
        builder,
        x,
        "h_dep_key",
        body(
            builder,
            builder.return_(
                construct(
                    builder, "lfkey", builder.entry("ty", target_mb.wrapper_type(builder, argument(builder, "dep")))
                )
            ),
        ),
    )
    _fn_def(
        builder,
        x,
        "h_key_fn",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("key", object_type(builder, "lfkey"))),
        eval_type(builder),
    )
    kt = builder.call_method(argument(builder, "key"), "ty", builder.tuple())
    function_implementation(
        builder,
        x,
        "h_key_fn",
        body(
            builder,
            builder.if_only(
                has_aspect(builder, xx(builder), kt, "lfdep_m"),
                builder.return_(aspect_call(builder, xx(builder), kt, "lfdep_m", "ty")),
            ),
            builder.if_only(
                is_declared_fn(kt), builder.return_(aspect_call(builder, xx(builder), kt, "lgtype_m", "base"))
            ),
            builder.module_builder.panic(
                builder.concatenate(
                    builder.string("llvm: a function key over a non-function: "), type_description(builder, kt)
                )
            ),
        ),
    )
    _fn_def(
        builder,
        x,
        "h_fnptrdep_call",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("id", target_mb.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("elem", eval_type(builder)),
            builder.entry("keys", builder.list_type(object_type(builder, "lfkey"))),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_fnptrdep_call")
    k0 = builder.call_method(builder.use("k0"), "ty", builder.tuple())
    function_implementation(
        builder,
        x,
        "h_fnptrdep_call",
        body(
            builder,
            builder.let("mod", _xmod_must(builder)),
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "elem"), "lptr")),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("llvm fnptr_dep_keys elem must be a pointer type, not "),
                        type_description(builder, argument(builder, "elem")),
                    ),
                ),
            ),
            builder.let("eir", builder.call_method(builder.use("mod"), "ir", argument(builder, "elem"))),
            builder.let("parts", builder.list_new(string_type(builder))),
            # every dependency key's body errors are the call's, all of them together
            builder.let("__fpc", builder.call(errors_function(builder, "collector"), builder.tuple())),
            builder.foreach(
                argument(builder, "keys"),
                "k0",
                builder.if_else(
                    has_aspect(builder, xx(builder), k0, "lfdep_m"),
                    builder.sequence(
                        builder.let("__fc", aspect_call(builder, xx(builder), k0, "lfdep_m", "cell")),
                        builder.foreach(
                            builder.call_method(builder.use("__fc"), "errs", builder.tuple()),
                            "__fe",
                            push(builder, builder.use("__fpc"), builder.use("__fe")),
                        ),
                        builder.call_method(
                            builder.use("mod"),
                            "use_cell",
                            builder.record(
                                builder.entry("cell", builder.use("__fc")), builder.entry("loc", loc(builder))
                            ),
                        ),
                        push(
                            builder,
                            builder.use("parts"),
                            builder.concatenate(
                                builder.use("eir"),
                                builder.string(" @"),
                                aspect_call(builder, xx(builder), k0, "lfdep_m", "sym"),
                            ),
                        ),
                    ),
                    push(
                        builder,
                        builder.use("parts"),
                        builder.concatenate(
                            builder.use("eir"),
                            builder.string(" "),
                            aspect_call(builder, xx(builder), k0, "lgtype_m", "ref"),
                        ),
                    ),
                ),
            ),
            fail_if_any(builder, builder.use("__fpc")),
            count_let(builder, "n"),
            count_loop(builder, "n", argument(builder, "keys")),
            builder.let(
                "ref",
                builder.call_method(
                    builder.use("mod"),
                    "const_once",
                    builder.record(
                        builder.entry("id", argument(builder, "id")),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry(
                            "ty",
                            construct(
                                builder,
                                "lt_arr",
                                builder.entry("elem", argument(builder, "elem")),
                                builder.entry("count", builder.field(builder.use("n"), "v")),
                            ),
                        ),
                        builder.entry(
                            "init",
                            builder.concatenate(
                                builder.string("["), builder.join(builder.use("parts"), ", "), builder.string("]")
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    code_none(builder, loc(builder)),
                    _lval_new(
                        builder,
                        construct(builder, "lt_ptr", builder.entry("pointee", argument(builder, "elem"))),
                        builder.use("ref"),
                    ),
                )
            ),
        ),
    )


def module(builder):
    x = []
    x.append(builder.let("meta", builder.import_local("meta", meta.FILE)))
    x.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, x)
    x.append(builder.let("elem_view", builder.import_local("elem_view", elem_view.FILE)))
    x.append(builder.let("errs", builder.import_local("errs", errs.FILE)))
    x.append(builder.let("srcmap", builder.import_local("srcmap", srcmap.FILE)))
    # The architecture this build of the target is for (llvm_arch.py).
    x.append(builder.let("arch", builder.import_local("arch", llvm_arch.FILE)))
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
        x.append(builder.let(vid, builder.field(builder.use("values"), vid)))
    # The SipHash key block and function are one dependency each for every program: identities minted here, once.
    x.append(builder.let("sip_key_id", target_mb.fresh_unique(builder)))
    x.append(builder.let("sip_fn_id", target_mb.fresh_unique(builder)))
    x.append(builder.let("d", builder.define()))
    x.append(builder.option_type_let())
    define_interface(
        builder,
        x,
        "lint",
        builder.entry("bits", int_type(builder)),
        builder.entry("signed", bool_type(builder)),
        builder.entry("min", builder.types_double()),
        builder.entry("max", builder.types_double()),
    )
    define_interface(
        builder, x, "lfloat", builder.entry("bits", int_type(builder)), builder.entry("fmt", _fmt_t(builder))
    )
    define_interface(
        builder,
        x,
        "lptr",
        builder.entry("pointee", eval_type(builder)),
        (
            "at_place",
            builder.record(
                builder.entry("xx", xx_type(builder)),
                builder.entry("loc", loc_type(builder)),
                builder.entry("value", code_value_type(builder)),
                builder.entry("key", code_value_type(builder)),
            ),
            builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
        ),
    )
    define_interface(
        builder, x, "larr", builder.entry("elem", eval_type(builder)), builder.entry("count", int_type(builder))
    )
    define_interface(builder, x, "lvoid")
    define_interface(builder, x, "lunit_m")
    define_interface(builder, x, "lloop_m")
    define_interface(builder, x, "ltrap_m")
    define_interface(
        builder,
        x,
        "lgtype_m",
        builder.entry("ref", string_type(builder)),
        builder.entry("base", eval_type(builder)),
        builder.entry("mem", bool_type(builder)),
    )
    # A declared record (`record_declare`) has an identity and a name, and no fields until `record_impl`; an
    # anonymous composite is its shape.
    define_object(
        builder,
        x,
        "ltname",
        "llvm composite name",
        builder.record(builder.entry("id", tm.unique_type(builder)), builder.entry("name", string_type(builder))),
    )
    define_interface(
        builder,
        x,
        "ltuple",
        builder.entry("elems", builder.list_type(eval_type(builder))),
        builder.entry("keys", builder.list_type(builder.module_builder.types_constkey())),
        builder.entry("held", _held_t(builder)),
        builder.entry("named", builder.call(builder.module_builder.types_option(), object_type(builder, "ltname"))),
    )
    accessor(builder, x, "ltname", "id", tm.unique_type(builder))
    accessor(builder, x, "ltname", "name", string_type(builder))
    x.append(builder.let("lsrc_u", builder.call_method_no_argument(builder.use("d"), "union")))
    for tag in ["ssa", "mem"]:
        x.append(
            builder.let(
                "ls_" + tag,
                builder.call_method(
                    builder.use("lsrc_u"),
                    "variant",
                    builder.record(
                        builder.entry("tag", builder.string(tag)), builder.entry("type_ref", string_type(builder))
                    ),
                ),
            )
        )
    # A composite literal is its components (code values, each with the code that makes it) until it is used
    # whole: materializing it runs them in order and builds the aggregate. A composite binding's use is its parts'
    # uses at its one slot (`place`: the parts are places within it).
    define_object(
        builder,
        x,
        "lcomps",
        "llvm composite of parts",
        builder.record(
            builder.entry("parts", builder.list_type(code_value_type(builder))),
            builder.entry("place", builder.call(builder.module_builder.types_option(), string_type(builder))),
        ),
    )
    accessor(builder, x, "lcomps", "parts", builder.list_type(code_value_type(builder)))
    accessor(builder, x, "lcomps", "place", builder.call(builder.module_builder.types_option(), string_type(builder)))
    x.append(
        builder.let(
            "ls_comps",
            builder.call_method(
                builder.use("lsrc_u"),
                "variant",
                builder.record(
                    builder.entry("tag", builder.string("comps")),
                    builder.entry("type_ref", object_type(builder, "lcomps")),
                ),
            ),
        )
    )
    # A composite binding's part being bound: stored at its slot within the composite's (`_lval_slot`).
    x.append(
        builder.let(
            "ls_slot",
            builder.call_method(
                builder.use("lsrc_u"),
                "variant",
                builder.record(
                    builder.entry("tag", builder.string("slot")), builder.entry("type_ref", string_type(builder))
                ),
            ),
        )
    )
    define_object(
        builder,
        x,
        "lval",
        "llvm value",
        builder.record(
            builder.entry("ty", eval_type(builder)), builder.entry("source", object_type(builder, "lsrc_u"))
        ),
    )
    x.append(
        builder.implement_interface(
            builder.use("lval"),
            builder.field(builder.use("values"), "retag"),
            builder.entry(
                "retag",
                construct(
                    builder,
                    "lval",
                    builder.entry("ty", builder.use("arg")),
                    builder.entry("source", inner_field(builder, "source")),
                ),
            ),
        )
    )
    define_object(
        builder,
        x,
        "lfield",
        "llvm field",
        builder.record(
            builder.entry("key", builder.module_builder.types_constkey()), builder.entry("ty", eval_type(builder))
        ),
    )
    define_object(
        builder,
        x,
        "ltail",
        "llvm struct tail",
        # `views`: the tail data viewed as each keyed type; `next`: the key reading the address past the tail (the
        # struct's end), both resolved as the struct's own fields are; `after`: the key of the field the tail
        # follows; `len`: the field key path to the tail's byte length; `align`: the tail's alignment.
        builder.record(
            builder.entry("views", builder.list_type(object_type(builder, "lfield"))),
            builder.entry("next", builder.module_builder.types_constkey()),
            builder.entry("after", builder.module_builder.types_constkey()),
            builder.entry("len", builder.list_type(builder.module_builder.types_constkey())),
            builder.entry("align", int_type(builder)),
        ),
    )
    define_interface(
        builder,
        x,
        "lstruct",
        builder.entry("name", string_type(builder)),
        builder.entry("fields", builder.list_type(object_type(builder, "lfield"))),
        builder.entry("tail", _ltail_opt_t(builder)),
    )
    define_interface(
        builder,
        x,
        "lfn",
        builder.entry("params", builder.list_type(eval_type(builder))),
        builder.entry("ret", eval_type(builder)),
        builder.entry("varargs", bool_type(builder)),
        builder.entry("throws", exc.opt_ty(builder)),
    )
    define_object(
        builder,
        x,
        "lglobal",
        "llvm global",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("init", string_type(builder)),
        ),
    )
    define_object(
        builder,
        x,
        "lalloca",
        "llvm function slot",
        builder.record(builder.entry("name", string_type(builder)), builder.entry("ty", eval_type(builder))),
    )
    define_object(
        builder,
        x,
        "llabel",
        "llvm label",
        builder.record(builder.entry("key", builder.types_jump_key()), builder.entry("name", string_type(builder))),
    )
    x.append(builder.let("linst_u", builder.call_method_no_argument(builder.use("d"), "union")))
    _def_variant(builder, x, "label", builder.record(builder.entry("name", string_type(builder))))
    _def_variant(builder, x, "br", builder.record(builder.entry("name", string_type(builder))))
    _def_variant(
        builder,
        x,
        "condbr",
        builder.record(
            builder.entry("cond", _lval_t(builder)),
            builder.entry("t", string_type(builder)),
            builder.entry("f", string_type(builder)),
        ),
    )
    _def_variant(
        builder,
        x,
        "switch",
        builder.record(
            builder.entry("val", _lval_t(builder)),
            builder.entry("default", string_type(builder)),
            builder.entry(
                "cases",
                builder.list_type(
                    builder.record(
                        builder.entry("n", string_type(builder)), builder.entry("label", string_type(builder))
                    )
                ),
            ),
        ),
    )
    _def_variant(
        builder,
        x,
        "binop",
        builder.record(
            builder.entry("res", _lval_t(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("a", _lval_t(builder)),
            builder.entry("b", _lval_t(builder)),
        ),
    )
    _def_variant(
        builder,
        x,
        "cmp",
        builder.record(
            builder.entry("res", _lval_t(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("a", _lval_t(builder)),
            builder.entry("b", _lval_t(builder)),
        ),
    )
    _def_variant(
        builder,
        x,
        "unop",
        builder.record(
            builder.entry("res", _lval_t(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("a", _lval_t(builder)),
        ),
    )
    _def_variant(
        builder,
        x,
        "conv",
        builder.record(
            builder.entry("res", _lval_t(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("a", _lval_t(builder)),
            builder.entry("to", eval_type(builder)),
        ),
    )
    _def_variant(
        builder,
        x,
        "load",
        builder.record(builder.entry("res", _lval_t(builder)), builder.entry("ptr", string_type(builder))),
    )
    _def_variant(
        builder,
        x,
        "store",
        builder.record(builder.entry("val", _lval_t(builder)), builder.entry("ptr", string_type(builder))),
    )
    _def_variant(
        builder,
        x,
        "gep",
        builder.record(
            builder.entry("res", _lval_t(builder)),
            builder.entry("base", eval_type(builder)),
            builder.entry("ptr", string_type(builder)),
            builder.entry("idx", builder.list_type(object_type(builder, "lval"))),
        ),
    )
    _def_variant(
        builder,
        x,
        "insv",
        builder.record(
            builder.entry("res", _lval_t(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("agg", builder.call(builder.module_builder.types_option(), object_type(builder, "lval"))),
            builder.entry("val", _lval_t(builder)),
            builder.entry("idx", int_type(builder)),
        ),
    )
    _def_variant(
        builder,
        x,
        "extv",
        builder.record(
            builder.entry("res", _lval_t(builder)),
            builder.entry("agg", _lval_t(builder)),
            builder.entry("idx", int_type(builder)),
        ),
    )
    _def_variant(
        builder,
        x,
        "call",
        builder.record(
            builder.entry("res", builder.call(builder.module_builder.types_option(), _lval_t(builder))),
            builder.entry("fn", _lval_t(builder)),
            builder.entry("args", builder.list_type(object_type(builder, "lval"))),
        ),
    )
    _def_variant(
        builder,
        x,
        "ret",
        builder.record(
            builder.entry("val", builder.call(builder.module_builder.types_option(), object_type(builder, "lval")))
        ),
    )
    _def_variant(builder, x, "trap", builder.tuple())
    # A coroutine body's suspension point `n` (its state number): `coro_at` splits the body there; a plain function
    # refuses it.
    _def_variant(builder, x, "suspend", builder.record(builder.entry("n", int_type(builder))))
    # Exceptions (exc.py): `throw` raises `exc` out of the function (the ABI aggregate, lowered by the function
    # compile); `excheck` follows a call of a throwing callee: `flag` set means `exc` was thrown (resolved by
    # `guarded` into a transfer to a landing, or lowered into a `throw`).
    _def_variant(builder, x, "throw", builder.record(builder.entry("exc", _lval_t(builder))))
    _def_variant(
        builder,
        x,
        "excheck",
        builder.record(builder.entry("flag", _lval_t(builder)), builder.entry("exc", _lval_t(builder))),
    )
    # A constrained float operation (only in a strict function): `@llvm.experimental.constrained.<name>` of `args`
    # and the `meta` operands (rounding, exception behavior, or a comparison's predicate), yielding `ret`.
    _def_variant(
        builder,
        x,
        "fpc",
        builder.record(
            builder.entry("res", _lval_t(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("ret", eval_type(builder)),
            builder.entry("args", builder.list_type(object_type(builder, "lval"))),
            builder.entry("meta", builder.list_type(string_type(builder))),
        ),
    )
    # A call of inline asm (`callee` its `asm sideeffect "<text>", "<constraints>"` spelling): the arguments at the
    # `indirect` positions are pointers passed with their pointee as `elementtype` (an indirect `*m` constraint).
    _def_variant(
        builder,
        x,
        "asm",
        builder.record(
            builder.entry("res", builder.call(builder.module_builder.types_option(), _lval_t(builder))),
            builder.entry("ret", eval_type(builder)),
            builder.entry("callee", string_type(builder)),
            builder.entry("args", builder.list_type(object_type(builder, "lval"))),
            builder.entry("indirect", builder.list_type(int_type(builder))),
        ),
    )
    x.append(builder.let("ldep_u", builder.call_method_no_argument(builder.use("d"), "union")))
    x.append(
        builder.let(
            "ld_extern",
            builder.call_method(
                builder.use("ldep_u"),
                "variant",
                builder.record(
                    builder.entry("tag", builder.string("extern")),
                    builder.entry(
                        "type_ref",
                        builder.record(
                            builder.entry("name", string_type(builder)),
                            builder.entry("ty", eval_type(builder)),
                            builder.entry("attrs", string_type(builder)),
                            builder.entry("meta", builder.list_type(builder.field(builder.use("meta"), "other_t"))),
                        ),
                    ),
                ),
            ),
        )
    )
    x.append(
        builder.let(
            "ld_lib",
            builder.call_method(
                builder.use("ldep_u"),
                "variant",
                builder.record(
                    builder.entry("tag", builder.string("lib")),
                    builder.entry("type_ref", builder.record(builder.entry("name", string_type(builder)))),
                ),
            ),
        )
    )
    define_object(
        builder, x, "ldep", "llvm dependency", builder.record(builder.entry("k", object_type(builder, "ldep_u")))
    )
    accessor(builder, x, "ldep", "k", object_type(builder, "ldep_u"))
    x.append(builder.let("lmeta_u", builder.call_method_no_argument(builder.use("d"), "union")))
    x.append(
        builder.let(
            "lm_dep",
            builder.call_method(
                builder.use("lmeta_u"),
                "variant",
                builder.record(
                    builder.entry("tag", builder.string("dep")),
                    builder.entry("type_ref", builder.record(builder.entry("dep", object_type(builder, "ldep")))),
                ),
            ),
        )
    )
    x.append(
        builder.let(
            "lm_other",
            builder.call_method(
                builder.use("lmeta_u"),
                "variant",
                builder.record(
                    builder.entry("tag", builder.string("other")),
                    builder.entry("type_ref", builder.field(builder.use("meta"), "other_t")),
                ),
            ),
        )
    )
    define_object(
        builder, x, "lmeta", "llvm metadata", builder.record(builder.entry("k", object_type(builder, "lmeta_u")))
    )
    accessor(builder, x, "lmeta", "k", object_type(builder, "lmeta_u"))
    _def_variant(builder, x, "meta", builder.record(builder.entry("meta", object_type(builder, "lmeta"))))
    define_object(
        builder,
        x,
        "linst",
        "llvm instruction",
        builder.record(builder.entry("k", object_type(builder, "linst_u")), builder.entry("loc", _loc_opt_t(builder))),
    )
    define_interface(builder, x, "linst_m")
    define_interface(builder, x, "lglobal_m")
    define_interface(builder, x, "lalloca_m")
    define_interface(builder, x, "lmod_m")
    define_interface(builder, x, "llabel_m")
    define_interface(builder, x, "lfield_m")
    define_object(
        builder,
        x,
        "lcode",
        "llvm code",
        builder.record(builder.entry("insts", builder.list_type(object_type(builder, "linst")))),
    )
    x.append(builder.implement_interface(builder.use("lcode"), builder.module_builder.builtin("eval", "code_dyn")))
    method(
        builder,
        x,
        "lcode",
        "insts",
        builder.tuple(),
        builder.list_type(object_type(builder, "linst")),
        inner_field(builder, "insts"),
    )
    # A function dependency's cell (its unit an `lfunc`) and a builder's use of one (target_mb).
    target_mb.dependency_cell(builder, x, "lcell", "llvm dependency cell")
    # The module's record of the function dependencies whose body failed to compile (`fails`, one per module, made
    # with the SipHash cell and given to every dependency factory with it): a dependency's errors are reported at
    # its first use, and `deps_check` reports every recorded one at once (a library's coverage, unused ones too).
    define_object(
        builder,
        x,
        "lfails",
        "llvm failed dependencies",
        builder.record(builder.entry("cells", builder.list_type(object_type(builder, "lcell")))),
    )
    method(
        builder,
        x,
        "lfails",
        "add",
        object_type(builder, "lcell"),
        builder.tuple(),
        builder.sequence(
            push(builder, inner_field(builder, "cells"), builder.use("arg")), builder.return_(builder.tuple())
        ),
    )
    method(
        builder,
        x,
        "lfails",
        "cells",
        builder.tuple(),
        builder.list_type(object_type(builder, "lcell")),
        inner_field(builder, "cells"),
    )
    tm.define_record(
        builder,
        x,
        "ldepuse",
        "llvm dependency use",
        [("cell", tm.object_type(builder, "lcell")), ("loc", tm.loc_type(builder))],
    )
    # A compiled function (a unit), rendered when it was defined (`define_fn`): `head` the define line up to its
    # `!dbg` (linkage, result, symbol, parameters, attributes), `lines` the body's text (allocas, then the
    # instructions), `locs` + `runs` the location each line's `!dbg` names, run-length encoded (`_rendered_lets`;
    # the assembler resolves the frames and numbers the debug nodes); with `needs`, the builder (an `lneeds`, as an
    # `eval.value`) it was compiled in: the structs, globals, constants, externs and dependency cells its lines refer
    # to. Text and the primitive lists export as a few artifacts, whatever the body's size.
    tm.define_record(
        builder,
        x,
        "lfunc",
        "llvm function",
        [
            ("sym", string_type(builder)),
            ("name", string_type(builder)),
            ("public", bool_type(builder)),
            ("head", string_type(builder)),
            ("lines", builder.list_type(string_type(builder))),
            ("locs", builder.list_type(loc_type(builder))),
            ("runs", builder.list_type(int_type(builder))),
            ("loc", loc_type(builder)),
            ("needs", builder.module_builder.eval_value()),
        ],
    )
    # What a unit needs, shared with the builder that compiled it (the same lists): its structs, globals and
    # constants, externs and libs, the units of its builder and the dependency cells it uses. Plain data: a
    # dependency exports it with its unit.
    define_object(
        builder,
        x,
        "lneeds",
        "llvm needs",
        builder.record(
            builder.entry("id", target_mb.unique_type(builder)),
            builder.entry("structs", builder.list_type(eval_type(builder))),
            builder.entry("globals", builder.list_type(object_type(builder, "lglobal"))),
            builder.entry("constants", builder.list_type(object_type(builder, "lglobal"))),
            builder.entry("meta", builder.list_type(object_type(builder, "lmeta"))),
            builder.entry("funcs", builder.list_type(object_type(builder, "lfunc"))),
            builder.entry("uses", builder.list_type(object_type(builder, "ldepuse"))),
        ),
    )
    for fld, fty in [
        ("id", target_mb.unique_type(builder)),
        ("structs", builder.list_type(eval_type(builder))),
        ("globals", builder.list_type(object_type(builder, "lglobal"))),
        ("constants", builder.list_type(object_type(builder, "lglobal"))),
        ("meta", builder.list_type(object_type(builder, "lmeta"))),
        ("funcs", builder.list_type(object_type(builder, "lfunc"))),
        ("uses", builder.list_type(object_type(builder, "ldepuse"))),
    ]:
        accessor(builder, x, "lneeds", fld, fty)
    # An `lmod` is a function builder (what a function body compiles into: its counters, slots, labels and the
    # items it needs) and, for the one made by `llvm.new()`, the assembler of the application: `render` collects
    # the units reachable from its `funcs` through their needs and renders them once.
    define_object(
        builder,
        x,
        "lmod",
        "llvm module",
        builder.record(
            builder.entry("id", target_mb.unique_type(builder)),
            builder.entry("n", int_type(builder)),
            builder.entry("xx", builder.call(builder.module_builder.types_option(), builder.types_expr_context())),
            builder.entry("structs", builder.list_type(eval_type(builder))),
            builder.entry("struct_lines", builder.list_type(string_type(builder))),
            builder.entry("meta", builder.list_type(object_type(builder, "lmeta"))),
            builder.entry("dep_keys", builder.list_type(string_type(builder))),
            builder.entry("globals", builder.list_type(object_type(builder, "lglobal"))),
            builder.entry("constants", builder.list_type(object_type(builder, "lglobal"))),
            builder.entry("slots", builder.list_type(object_type(builder, "lalloca"))),
            builder.entry("funcs", builder.list_type(object_type(builder, "lfunc"))),
            builder.entry("uses", builder.list_type(object_type(builder, "ldepuse"))),
            # the SipHash function's cell (identities minted once, with this module), compiled when this module did
            builder.entry("sip_cell", object_type(builder, "lcell")),
            # The slot carrying an exception into each landing, by the landing's label (exc.py), and the drop glue
            # of each coroutine suspension point, by its state number (coro.py).
            builder.entry("exc_slots", builder.map_type(string_type(builder), string_type(builder))),
            # The slot carrying a block's result into its landing, by the landing's label (`exit`/`land`).
            builder.entry("exit_slots", builder.map_type(string_type(builder), string_type(builder))),
            builder.entry("suspends", builder.map_type(string_type(builder), code_type(builder))),
            builder.entry("labels", builder.list_type(object_type(builder, "llabel"))),
            # Debug info: the frame table, the metadata nodes (`!<index> = <node>`; the first six are the compile
            # unit, flags, file and subroutine type), the DILocation node of each (frame, subprogram) pair, and the
            # subprogram node of the function whose body is being rendered.
            builder.entry("frames", builder.field(builder.use("srcmap"), "table_t")),
            builder.entry("dbg", builder.list_type(string_type(builder))),
            builder.entry("dbg_keys", builder.map_type(string_type(builder), builder.module_builder.types_int_box())),
            builder.entry("sp", int_type(builder)),
            # While a strict function's body compiles (`lmod.func_at`; `define_fn` renders it strict).
            builder.entry("strict", bool_type(builder)),
        ),
    )
    # `fret`: the declared result type of the function whose body is compiled with it (none for module code).
    define_object(
        builder,
        x,
        "ltarget",
        "llvm target",
        builder.record(
            builder.entry("mod", _lmod_t(builder)),
            builder.entry(
                "fret", builder.call(builder.module_builder.types_option(), builder.module_builder.eval_type())
            ),
        ),
    )
    # the function compile a context stands for: its builder's identity (the module's for module code)
    define_object(
        builder,
        x,
        "lirctx",
        "llvm ir rendering context",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("mod", _lmod_opt_t(builder))),
    )
    x.append(builder.let("ltype", builder.call_method_no_argument(builder.use("d"), "interface")))
    x.append(builder.interface_implementation(builder.use("ltype"), True))
    x.append(builder.let("ltype_id", builder.call_method_no_argument(builder.use("ltype"), "aspect_id")))
    x.append(
        builder.call_method(
            builder.use("ltype"),
            "func",
            builder.record(
                builder.entry("name", builder.string("ir")),
                builder.entry("arg", object_type(builder, "lirctx")),
                builder.entry("ret", builder.option_type_some(string_type(builder))),
                builder.entry("exception_type", builder.module_builder.option_none_type()),
            ),
        )
    )
    x.append(
        builder.call_method(
            builder.use("ltype"),
            "func",
            builder.record(
                builder.entry("name", builder.string("ssa")),
                builder.entry("arg", builder.tuple()),
                builder.entry("ret", builder.option_type_some(eval_type(builder))),
                builder.entry("exception_type", builder.module_builder.option_none_type()),
            ),
        )
    )
    define_object(
        builder,
        x,
        "lbinding",
        "llvm binding",
        builder.record(builder.entry("ty", eval_type(builder)), builder.entry("ptr", string_type(builder))),
    )
    target_mb.composite_binding(
        builder,
        x,
        "l",
        lambda ty_, uses, place: _lval_comps_at(builder, ty_, uses, builder.option_some(string_type(builder), place)),
        string_type(builder),
    )
    # A parameter's slot, handed to the parameter type's `initial_bind` to make the binding over it.
    # `parts`: the slots of the components of a composite whose components drop (geps into `ptr`, made in the
    # prologue), which its `initial_bind` binds part by part; empty otherwise.
    define_object(
        builder,
        x,
        "lparam",
        "llvm slot",
        builder.record(
            builder.entry("ty", eval_type(builder)),
            builder.entry("ptr", string_type(builder)),
            builder.entry("parts", builder.list_type(object_type(builder, "lparam"))),
        ),
    )
    x.append(builder.implement_interface(builder.use("lparam"), builder.module_builder.eval_binding_slot()))
    x.append(
        builder.implement_interface(
            builder.use("lparam"),
            builder.field(builder.use("values"), "retag_slot"),
            builder.entry(
                "retag_slot",
                construct(
                    builder,
                    "lparam",
                    builder.entry("ty", builder.use("arg")),
                    builder.entry("ptr", inner_field(builder, "ptr")),
                    builder.entry("parts", inner_field(builder, "parts")),
                ),
            ),
        )
    )
    define_object(builder, x, "lbinding_none", "llvm empty binding", builder.tuple())
    define_object(builder, x, "lunit", "llvm unit", builder.tuple())
    define_object(
        builder,
        x,
        "lt_int",
        "llvm int type",
        builder.record(
            builder.entry("bits", int_type(builder)),
            builder.entry("signed", bool_type(builder)),
            builder.entry("min", builder.types_double()),
            builder.entry("max", builder.types_double()),
        ),
    )
    # a float type: its format (`_fmt_t`: the target's own f32 and f64, an architecture extension's further ones)
    define_object(builder, x, "lt_float", "llvm float type", builder.record(builder.entry("fmt", _fmt_t(builder))))
    define_object(
        builder, x, "lt_ptr", "llvm pointer type", builder.record(builder.entry("pointee", eval_type(builder)))
    )
    define_object(
        builder,
        x,
        "lt_arr",
        "llvm array type",
        builder.record(builder.entry("elem", eval_type(builder)), builder.entry("count", int_type(builder))),
    )
    define_object(
        builder,
        x,
        "lt_struct",
        "llvm struct type",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("fields", builder.list_type(object_type(builder, "lfield"))),
            builder.entry("tail", _ltail_opt_t(builder)),
        ),
    )
    define_object(
        builder,
        x,
        "lt_fn",
        "llvm function type",
        builder.record(
            builder.entry("params", builder.list_type(eval_type(builder))),
            builder.entry("ret", eval_type(builder)),
            builder.entry("varargs", bool_type(builder)),
            builder.entry("throws", exc.opt_ty(builder)),
        ),
    )
    define_object(builder, x, "lt_void", "llvm void type", builder.tuple())
    define_object(
        builder,
        x,
        "lt_tuple",
        "llvm composite type",
        builder.record(
            builder.entry("elems", builder.list_type(eval_type(builder))),
            builder.entry("keys", builder.list_type(builder.module_builder.types_constkey())),
            builder.entry("held", _held_t(builder)),
            builder.entry("named", builder.call(builder.module_builder.types_option(), object_type(builder, "ltname"))),
            builder.entry("impl", bool_type(builder)),
        ),
    )
    # `range(elem)(n)`: a value iterated with foreach; its representation is the tuple (next, end, current) of
    # the element type, its methods the iterator protocol (`iter`, `step`, `get`).
    target_mb.handle_type(
        builder,
        x,
        "lrange_t",
        "lrange_m",
        "range",
        [("elem", eval_type(builder)), ("under", eval_type(builder))],
        {},
        RANGE_METHODS,
        under="under",
        from_under=True,
        description_expression=builder.concatenate(
            builder.string("range("),
            interface_call_no_argument(builder, eval_type(builder), "desc", inner_field(builder, "elem")),
            builder.string(")"),
        ),
        identity="elem",
    )
    define_object(builder, x, "lloop_t", "llvm loop type", builder.tuple())
    define_object(builder, x, "ltrap_t", "llvm trap", builder.tuple())
    define_object(
        builder,
        x,
        "lt_global",
        "llvm global type",
        builder.record(
            builder.entry("ref", string_type(builder)),
            builder.entry("base", eval_type(builder)),
            builder.entry("mem", bool_type(builder)),
        ),
    )
    define_object(
        builder,
        x,
        "lt_extern",
        "llvm extern function type",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("base", eval_type(builder)),
            builder.entry("libs", builder.list_type(string_type(builder))),
            # further IR attributes of its declaration (an architecture extension's), and the metadata (`other`) a use
            # of it adds to the module (once)
            builder.entry("attrs", string_type(builder)),
            builder.entry("meta", builder.list_type(builder.field(builder.use("meta"), "other_t"))),
        ),
    )
    define_interface(
        builder, x, "lextern_m", builder.entry("name", string_type(builder)), builder.entry("base", eval_type(builder))
    )
    define_object(
        builder,
        x,
        "lt_asm",
        "llvm inline asm type",
        builder.record(
            builder.entry("id", target_mb.unique_type(builder)),
            builder.entry("text", string_type(builder)),
            builder.entry("constraints", string_type(builder)),
            builder.entry("base", eval_type(builder)),
            builder.entry("indirect", builder.list_type(int_type(builder))),
        ),
    )
    define_interface(builder, x, "lasm_m", builder.entry("id", target_mb.unique_type(builder)))
    _fn_def(
        builder,
        x,
        "h_ir",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("mod", _lmod_opt_t(builder)),
            builder.entry("ty", eval_type(builder)),
        ),
        string_type(builder),
    )
    _fn_def(
        builder,
        x,
        "h_params_ir",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("mod", _lmod_opt_t(builder)),
            builder.entry("ty", eval_type(builder)),
        ),
        string_type(builder),
    )
    function_implementation(
        builder,
        x,
        "h_ir",
        body(
            builder,
            builder.let(
                "lk",
                aspect_lookup(builder, xx(builder), argument(builder, "ty"), lowered_object_type(builder, "ltype")),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("lk"), "is_some")),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("llvm: not an llvm type: "),
                        interface_call_no_argument(
                            builder, builder.module_builder.eval_type(), "desc", argument(builder, "ty")
                        ),
                    )
                ),
            ),
            builder.return_(
                interface_call(
                    builder,
                    lowered_object_type(builder, "ltype"),
                    "ir",
                    builder.field(builder.use("lk"), "value"),
                    construct(
                        builder,
                        "lirctx",
                        builder.entry("xx", xx(builder)),
                        builder.entry("mod", argument(builder, "mod")),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_params_ir",
        body(
            builder,
            builder.let("parts", builder.list_new(string_type(builder))),
            builder.foreach(
                lowered_interface_call_no_argument(
                    builder, "lfn", "params", aspect_of(builder, xx(builder), argument(builder, "ty"), "lfn")
                ),
                "p",
                push(
                    builder,
                    builder.use("parts"),
                    _ir_fn(builder, xx(builder), argument(builder, "mod"), builder.use("p")),
                ),
            ),
            builder.if_only(
                lowered_interface_call_no_argument(
                    builder, "lfn", "varargs", aspect_of(builder, xx(builder), argument(builder, "ty"), "lfn")
                ),
                push(builder, builder.use("parts"), builder.string("...")),
            ),
            builder.return_(builder.join(builder.use("parts"), ", ")),
        ),
    )
    _fn_def(builder, x, "h_insts", code_type(builder), _insts_t(builder))
    _fn_def(builder, x, "h_code", _insts_t(builder), code_type(builder))
    _fn_def(
        builder,
        x,
        "h_exit_slot",
        builder.record(
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("label", string_type(builder)),
            builder.entry("ty", eval_type(builder)),
        ),
        string_type(builder),
    )
    function_implementation(
        builder,
        x,
        "h_exit_slot",
        body(
            builder,
            builder.let("slots", builder.call_method(argument(builder, "mod"), "exit_slots", builder.tuple())),
            builder.if_only(
                builder.call_method(builder.use("slots"), "has", argument(builder, "label")),
                return_method(builder, builder.call_method(builder.use("slots"), "get", argument(builder, "label"))),
            ),
            builder.let("s", builder.call_method(argument(builder, "mod"), "slot", argument(builder, "ty"))),
            builder.call_method(
                builder.use("slots"), "put", builder.tuple(argument(builder, "label"), builder.use("s"))
            ),
            builder.return_(builder.use("s")),
        ),
    )
    # The exception host functions (the ABI result type the renderer and the function compile ask for).
    exc.h_defs(builder, x)
    x.append(builder.let("h_append_b", builder.define_function(builder.use("d"), "llvm.h_append")))
    x.append(builder.let("h_append", builder.field(builder.use("h_append_b"), "func")))
    builder.function_signatures["h_append"] = [
        builder.record(builder.entry("out", _insts_t(builder)), builder.entry("code", code_type(builder))),
        builder.option_type_none(),
        builder.option_type_none(),
    ]
    _fn_def(
        builder,
        x,
        "h_is_llvm",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("cv", code_value_type(builder))),
        builder.module_builder.types_bool(),
    )
    _composite_defs(builder, x)
    _union_defs(builder, x)
    _fn_def(
        builder,
        x,
        "h_ssa",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_ssa")
    _fn_def(
        builder,
        x,
        "h_mat",
        builder.record(
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    _fn_def(
        builder,
        x,
        "h_settle",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    _fn_def(
        builder,
        x,
        "h_view",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_view")
    _fn_def(
        builder,
        x,
        "h_param_plain",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("slot", object_type(builder, "lparam")),
            builder.entry("ty", eval_type(builder)),
        ),
        builder.module_builder.eval_binding(),
    )
    _fn_def(
        builder,
        x,
        "h_param_slot",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("ptr", string_type(builder)),
            builder.entry("out", builder.list_type(object_type(builder, "linst"))),
        ),
        object_type(builder, "lparam"),
    )
    function_fails(builder, "h_settle")
    _fn_def(
        builder,
        x,
        "h_operand",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_operand")
    _fn_def(
        builder,
        x,
        "h_is_unit",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("cv", code_value_type(builder))),
        builder.module_builder.types_bool(),
    )
    _fn_def(
        builder,
        x,
        "h_set",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("self", code_value_type(builder)),
            builder.entry("value", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_set")
    _fn_def(
        builder,
        x,
        "h_binop",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("a", code_value_type(builder)),
            builder.entry("b", code_value_type(builder)),
            builder.entry("res", eval_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_binop")
    _fn_def(
        builder,
        x,
        "h_cmp",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("a", code_value_type(builder)),
            builder.entry("b", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_cmp")
    _fn_def(
        builder,
        x,
        "h_unop",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("a", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_unop")
    _fn_def(
        builder,
        x,
        "h_store_new",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_store_new")
    _fn_def(
        builder,
        x,
        "h_bind_parts",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        builder.module_builder.types_bind_result(),
    )
    function_fails(builder, "h_bind_parts")
    _fn_def(
        builder,
        x,
        "h_conv",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("a", code_value_type(builder)),
            builder.entry("to", eval_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_conv")
    _fn_def(
        builder,
        x,
        "h_gep",
        builder.record(
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("base", eval_type(builder)),
            builder.entry("ptr", string_type(builder)),
            builder.entry("idx", builder.list_type(object_type(builder, "lval"))),
        ),
        code_value_type(builder),
    )
    _fn_def(
        builder,
        x,
        "h_retag",
        builder.record(
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("cv", code_value_type(builder)),
            builder.entry("ty", eval_type(builder)),
        ),
        code_value_type(builder),
    )
    _fn_def(
        builder,
        x,
        "h_literal",
        builder.record(
            builder.entry("loc", loc_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("ref", string_type(builder)),
        ),
        code_value_type(builder),
    )
    _fn_def(
        builder,
        x,
        "h_gep_field",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("st", eval_type(builder)),
            builder.entry("ptr", string_type(builder)),
            builder.entry("key", builder.module_builder.types_constkey()),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_gep_field")
    _fn_def(
        builder,
        x,
        "h_tail_view",
        builder.record(
            builder.entry("tail", object_type(builder, "ltail")),
            builder.entry("key", builder.module_builder.types_constkey()),
        ),
        builder.call(builder.module_builder.types_option(), eval_type(builder)),
    )
    _fn_def(
        builder,
        x,
        "h_gep_tail",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("st", eval_type(builder)),
            builder.entry("ptr", string_type(builder)),
            builder.entry("key", builder.module_builder.types_constkey()),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_gep_tail")
    _fn_def(
        builder,
        x,
        "h_gep_index",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _lmod_t(builder)),
            builder.entry("key", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_gep_index")
    function_implementation(
        builder,
        x,
        "h_insts",
        body(
            builder,
            builder.return_(
                builder.match_of(
                    builder.use("arg"),
                    "c",
                    None,
                    builder.entry("none", _insts_new(builder)),
                    builder.entry(
                        "target",
                        builder.match_eresult(
                            builder.call_method(builder.use("c"), "cast", lowered_object_type(builder, "lcode")),
                            "r",
                            builder.call_method(builder.use("r"), "insts", builder.tuple()),
                            builder.module_builder.panic(builder.string("llvm: codeT(e) belongs to another target")),
                        ),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_code",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct_with(builder, "lcode", builder.record(builder.entry("insts", builder.use("arg")))),
                    code_type(builder),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_append",
        body(
            builder,
            builder.foreach(
                host_call(builder, "h_insts", argument(builder, "code")),
                "i",
                push(builder, argument(builder, "out"), builder.use("i")),
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_is_llvm",
        body(
            builder,
            builder.return_(
                builder.if_else(
                    code_value_has_value(builder, argument(builder, "cv")),
                    has_aspect(builder, xx(builder), code_value_value_type(builder, argument(builder, "cv")), "ltype"),
                    builder.boolean(False),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_ssa",
        body(
            builder,
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "cv"))),
                fail_error(builder, loc(builder), "expression has no value"),
            ),
            builder.let(
                "scv",
                host_call_record(
                    builder,
                    "h_settle",
                    builder.entry("xx", xx(builder)),
                    builder.entry("loc", loc(builder)),
                    builder.entry("cv", argument(builder, "cv")),
                ),
            ),
            builder.if_only(
                has_aspect(builder, xx(builder), code_value_value_type(builder, builder.use("scv")), "lgtype_m"),
                return_method(
                    builder,
                    host_call_record(
                        builder,
                        "h_ssa",
                        builder.entry("xx", xx(builder)),
                        builder.entry("loc", loc(builder)),
                        builder.entry("mod", argument(builder, "mod")),
                        builder.entry(
                            "cv",
                            must_ok(
                                builder,
                                cast_value(
                                    builder,
                                    xx(builder),
                                    loc(builder),
                                    aspect_call(
                                        builder,
                                        xx(builder),
                                        code_value_value_type(builder, builder.use("scv")),
                                        "lgtype_m",
                                        "base",
                                    ),
                                    builder.use("scv"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "lk",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, builder.use("scv")),
                    lowered_object_type(builder, "ltype"),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("lk"), "is_some")),
                fail_error(builder, loc(builder), "not an llvm value"),
            ),
            builder.let(
                "st",
                lowered_interface_call_no_argument(builder, "ltype", "ssa", builder.field(builder.use("lk"), "value")),
            ),
            # The value viewed as its ssa type: the target's own view, not a conversion (an owned value refuses to be
            # cast to its pointer, and keeps its ownership here: it comes back typed as itself).
            builder.let("c", retag_values(builder, builder.use("scv"), builder.use("st"))),
            # The materialized value keeps the value's own type (a handle over the ssa type comes back a handle),
            # less the slot wrappers of the bindings it was read through.
            builder.let(
                "mv",
                host_call_record(
                    builder,
                    "h_mat",
                    builder.entry("loc", loc(builder)),
                    builder.entry("mod", argument(builder, "mod")),
                    builder.entry("cv", builder.use("c")),
                ),
            ),
            builder.return_(
                host_call_record(
                    builder,
                    "h_retag",
                    builder.entry("loc", loc(builder)),
                    builder.entry("mod", argument(builder, "mod")),
                    builder.entry("cv", builder.use("mv")),
                    builder.entry("ty", code_value_value_type(builder, argument(builder, "cv"))),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_is_unit",
        body(
            builder,
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "cv"))),
                return_method(builder, bool_false(builder)),
            ),
            builder.if_only(
                has_aspect(builder, xx(builder), code_value_value_type(builder, argument(builder, "cv")), "lunit_m"),
                return_method(builder, builder.not_(bool_false(builder))),
            ),
            builder.let(
                "tk", tm.tuple_types(builder, xx(builder), code_value_value_type(builder, argument(builder, "cv")))
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("tk"), "is_some")), return_method(builder, bool_false(builder))
            ),
            builder.let("n", builder.record(builder.entry("v", builder.int_of(0)))),
            builder.foreach(
                builder.field(builder.use("tk"), "value"),
                "_",
                builder.increment(builder.field(builder.use("n"), "v")),
            ),
            builder.return_(builder.equal(builder.field(builder.use("n"), "v"), number(builder, 0))),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_mat",
        body(
            builder,
            builder.let("lv", _lval_of(builder, argument(builder, "cv"))),
            builder.match_of(
                builder.call_method(builder.use("lv"), "source", builder.tuple()),
                "s",
                builder.sequence(),
                builder.entry(
                    "comps",
                    builder.sequence(
                        builder.let("out", _insts_new(builder)),
                        append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
                        builder.let("lvals", builder.list_new(lowered_object_type(builder, "lval"))),
                        builder.foreach(
                            _comps_parts(builder, builder.use("s")),
                            "pc",
                            builder.sequence(
                                builder.let(
                                    "pm",
                                    host_call_record(
                                        builder,
                                        "h_mat",
                                        builder.entry("loc", loc(builder)),
                                        builder.entry("mod", argument(builder, "mod")),
                                        builder.entry("cv", builder.use("pc")),
                                    ),
                                ),
                                append_code(builder, builder.use("out"), code_value_code(builder, builder.use("pm"))),
                                push(builder, builder.use("lvals"), _lval_of(builder, builder.use("pm"))),
                            ),
                        ),
                        *_insert_chain(
                            builder,
                            loc(builder),
                            argument(builder, "mod"),
                            _lv_ty(builder, builder.use("lv")),
                            builder.use("lvals"),
                        ),
                        builder.foreach(
                            builder.use("agg"),
                            "fa",
                            return_method(
                                builder,
                                code_value_of(builder, _code_of(builder, builder.use("out")), builder.use("fa")),
                            ),
                        ),
                        builder.module_builder.panic(builder.string("llvm: an empty composite has no value")),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(_lv_is_mem(builder, builder.use("lv"))), return_method(builder, argument(builder, "cv"))
            ),
            builder.let("out", _insts_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
            builder.let("r", _fresh(builder, argument(builder, "mod"))),
            push(
                builder,
                builder.use("out"),
                _load_inst(
                    builder,
                    loc(builder),
                    builder.use("r"),
                    _lv_ty(builder, builder.use("lv")),
                    _lv_mem(builder, builder.use("lv")),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _lval_new(builder, _lv_ty(builder, builder.use("lv")), builder.use("r")),
                )
            ),
        ),
    )
    # A composite of component code values made by a composite binding's use holds its parts as they were read (an
    # owned part's reference): settled, each is cast to its component type (an owned reference moves out of its
    # binding) and settled in turn, so the composite materializes from llvm values.
    # A parameter's slot (the stored argument at `ptr`): a composite whose components drop gets a slot per component,
    # a gep pushed on `out` (the prologue) for each, recursively.
    function_implementation(
        builder,
        x,
        "h_param_slot",
        body(
            builder,
            builder.let("pparts", builder.list_new(lowered_object_type(builder, "lparam"))),
            builder.if_only(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "ty"), "ltuple"),
                    builder.field(
                        aspect_lookup(builder, xx(builder), argument(builder, "ty"), drop_aspect(builder)), "is_some"
                    ),
                ),
                builder.sequence(
                    count_let(builder, "ppi"),
                    builder.foreach(
                        aspect_call(builder, xx(builder), argument(builder, "ty"), "ltuple", "elems"),
                        "pet",
                        builder.sequence(
                            builder.let("pr", _fresh(builder, argument(builder, "mod"))),
                            push(
                                builder,
                                argument(builder, "out"),
                                _inst(
                                    builder,
                                    loc(builder),
                                    "gep",
                                    builder.entry(
                                        "res",
                                        _lval_new(
                                            builder,
                                            construct(builder, "lt_ptr", builder.entry("pointee", builder.use("pet"))),
                                            builder.use("pr"),
                                        ),
                                    ),
                                    builder.entry("base", argument(builder, "ty")),
                                    builder.entry("ptr", argument(builder, "ptr")),
                                    builder.entry(
                                        "idx",
                                        builder.list_new(
                                            lowered_object_type(builder, "lval"),
                                            _lval_new(builder, _int_ty(builder, "i32"), builder.string_constant("0")),
                                            _lval_new(
                                                builder,
                                                _int_ty(builder, "i32"),
                                                to_string(builder, builder.field(builder.use("ppi"), "v")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            push(
                                builder,
                                builder.use("pparts"),
                                host_call_record(
                                    builder,
                                    "h_param_slot",
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("mod", argument(builder, "mod")),
                                    builder.entry("ty", builder.use("pet")),
                                    builder.entry("ptr", builder.use("pr")),
                                    builder.entry("out", argument(builder, "out")),
                                ),
                            ),
                            builder.increment(builder.field(builder.use("ppi"), "v")),
                        ),
                    ),
                ),
            ),
            builder.return_(
                construct(
                    builder,
                    "lparam",
                    builder.entry("ty", argument(builder, "ty")),
                    builder.entry("ptr", argument(builder, "ptr")),
                    builder.entry("parts", builder.use("pparts")),
                )
            ),
        ),
    )
    # `h_param_plain`: a parameter's slots bound plainly as the type `ty` (the composite, not the borrow type of the
    # slot): a leaf slot as itself, a composite's parts each so (a borrowed composite parameter: nothing of the
    # caller's is owned here).
    function_implementation(
        builder,
        x,
        "h_param_plain",
        body(
            builder,
            builder.let("pps", builder.call_method(argument(builder, "slot"), "parts", builder.tuple())),
            builder.if_only(
                builder.equal(builder.field(builder.use("pps"), "len"), builder.int_of(0)),
                builder.return_(
                    builder.module_builder.as_(
                        construct(
                            builder,
                            "lbinding",
                            builder.entry("ty", argument(builder, "ty")),
                            builder.entry(
                                "ptr", builder.call_method(argument(builder, "slot"), "ptr", builder.tuple())
                            ),
                        ),
                        builder.module_builder.eval_binding(),
                    )
                ),
            ),
            builder.let("ibs", builder.list_new(builder.module_builder.eval_binding())),
            builder.foreach(
                builder.use("pps"),
                "ipp",
                push(
                    builder,
                    builder.use("ibs"),
                    host_call_record(
                        builder,
                        "h_param_plain",
                        builder.entry("xx", xx(builder)),
                        builder.entry("slot", builder.use("ipp")),
                        builder.entry("ty", builder.call_method(builder.use("ipp"), "ty", builder.tuple())),
                    ),
                ),
            ),
            builder.return_(
                builder.module_builder.as_(
                    construct(
                        builder,
                        "lcbinding",
                        builder.entry("ty", argument(builder, "ty")),
                        builder.entry("parts", builder.use("ibs")),
                        builder.entry("place", builder.call_method(argument(builder, "slot"), "ptr", builder.tuple())),
                    ),
                    builder.module_builder.eval_binding(),
                )
            ),
        ),
    )
    # `h_view`: a composite's view (values.atz's `view_i`): its owned parts read as owner-typed values, nothing moved.
    function_implementation(
        builder,
        x,
        "h_view",
        target_mb.view_body(
            builder,
            lambda cv: _is_llvm(builder, xx(builder), cv),
            lambda cv: _lval_of(builder, cv),
            lambda v: _lv_ty(builder, v),
            lambda ty_, parts, comps: _lval_comps_at(
                builder, ty_, parts, builder.call_method(comps, "place", builder.tuple())
            ),
            lambda comps: _comps_parts(builder, comps),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_settle",
        target_mb.settle_body(
            builder,
            lambda cv: _is_llvm(builder, xx(builder), cv),
            lambda cv: _lval_of(builder, cv),
            lambda v: _lv_ty(builder, v),
            lambda ty_, parts, comps: _lval_comps_at(
                builder, ty_, parts, builder.call_method(comps, "place", builder.tuple())
            ),
            lambda comps: _comps_parts(builder, comps),
            "ltuple",
        ),
    )
    function_implementation(
        builder,
        x,
        "h_operand",
        body(
            builder,
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "cv"))),
                fail_error(builder, loc(builder), "operand has no value"),
            ),
            # The parameter type decides how the argument is taken (a borrow views it, an owner moves it) before
            # anything materializes it: the cast first, then the settled value.
            builder.let(
                "c",
                must_ok(
                    builder,
                    cast_value(builder, xx(builder), loc(builder), argument(builder, "ty"), argument(builder, "cv")),
                ),
            ),
            builder.let(
                "scv",
                host_call_record(
                    builder,
                    "h_settle",
                    builder.entry("xx", xx(builder)),
                    builder.entry("loc", loc(builder)),
                    builder.entry("cv", builder.use("c")),
                ),
            ),
            builder.return_(
                host_call_record(
                    builder,
                    "h_mat",
                    builder.entry("loc", loc(builder)),
                    builder.entry("mod", argument(builder, "mod")),
                    builder.entry("cv", builder.use("scv")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_set",
        body(
            builder,
            builder.let("sl", _lval_of(builder, argument(builder, "self"))),
            # The assigned value's errors and the target's together.
            builder.let("__ec", builder.call(errors_function(builder, "collector"), builder.tuple())),
            builder.let(
                "v__r",
                as_eresult(
                    builder,
                    _operand(
                        builder,
                        xx(builder),
                        loc(builder),
                        argument(builder, "mod"),
                        argument(builder, "ty"),
                        argument(builder, "value"),
                    ),
                    code_value_type(builder),
                ),
            ),
            builder.call(errors_function(builder, "add"), builder.tuple(builder.use("__ec"), builder.use("v__r"))),
            builder.if_only(
                builder.not_(_lv_is_mem(builder, builder.use("sl"))),
                builder.call(
                    errors_function(builder, "add"),
                    builder.tuple(
                        builder.use("__ec"),
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("value is not assignable: not a place but "),
                                builder.match_of(
                                    builder.call_method(builder.use("sl"), "source", builder.tuple()),
                                    "__ss",
                                    None,
                                    builder.entry("mem", builder.string_constant("memory")),
                                    builder.entry("ssa", builder.string_constant("a register")),
                                    builder.entry("comps", builder.string_constant("a composite of parts")),
                                    builder.entry("slot", builder.string_constant("a part being bound")),
                                ),
                                builder.string(" of "),
                                type_description(builder, _lv_ty(builder, builder.use("sl"))),
                            ),
                        ),
                    ),
                ),
            ),
            fail_if_any(builder, builder.use("__ec")),
            builder.let("v", must_ok(builder, builder.use("v__r"))),
            builder.let("out", _insts_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "self"))),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
            push(
                builder,
                builder.use("out"),
                _store_inst(
                    builder, loc(builder), _lval_of(builder, builder.use("v")), _lv_mem(builder, builder.use("sl"))
                ),
            ),
            builder.return_(code_value_no_value(builder, _code_of(builder, builder.use("out")))),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_binop",
        body(
            builder,
            builder.let("out", _insts_new(builder)),
            *deferred(
                builder,
                (
                    "a2",
                    _operand(
                        builder,
                        xx(builder),
                        loc(builder),
                        argument(builder, "mod"),
                        argument(builder, "ty"),
                        argument(builder, "a"),
                    ),
                    code_value_type(builder),
                ),
                (
                    "b2",
                    _operand(
                        builder,
                        xx(builder),
                        loc(builder),
                        argument(builder, "mod"),
                        argument(builder, "ty"),
                        argument(builder, "b"),
                    ),
                    code_value_type(builder),
                ),
            ),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("a2"))),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("b2"))),
            builder.let("r", _fresh(builder, argument(builder, "mod"))),
            builder.let("fl", has_aspect(builder, xx(builder), argument(builder, "ty"), "lfloat")),
            _float_strict_check(builder, argument(builder, "ty"), argument(builder, "op")),
            builder.if_else(
                and_bool(builder, builder.use("fl"), _mod_strict(builder)),
                push(
                    builder,
                    builder.use("out"),
                    _fpc_inst(
                        builder,
                        builder.concatenate(
                            argument(builder, "op"), builder.string("."), _fp_sfx(builder, argument(builder, "ty"))
                        ),
                        argument(builder, "res"),
                        [_lval_of(builder, builder.use("a2")), _lval_of(builder, builder.use("b2"))],
                        _fp_meta(builder, FP_ROUND, FP_EXCEPT),
                    ),
                ),
                push(
                    builder,
                    builder.use("out"),
                    _inst(
                        builder,
                        loc(builder),
                        "binop",
                        builder.entry("res", _lval_new(builder, argument(builder, "res"), builder.use("r"))),
                        builder.entry("op", argument(builder, "op")),
                        builder.entry("a", _lval_of(builder, builder.use("a2"))),
                        builder.entry("b", _lval_of(builder, builder.use("b2"))),
                    ),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _lval_new(builder, argument(builder, "res"), builder.use("r")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_cmp",
        body(
            builder,
            builder.let("out", _insts_new(builder)),
            *deferred(
                builder,
                (
                    "a2",
                    _operand(
                        builder,
                        xx(builder),
                        loc(builder),
                        argument(builder, "mod"),
                        argument(builder, "ty"),
                        argument(builder, "a"),
                    ),
                    code_value_type(builder),
                ),
                (
                    "b2",
                    _operand(
                        builder,
                        xx(builder),
                        loc(builder),
                        argument(builder, "mod"),
                        argument(builder, "ty"),
                        argument(builder, "b"),
                    ),
                    code_value_type(builder),
                ),
            ),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("a2"))),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("b2"))),
            builder.let("r", _fresh(builder, argument(builder, "mod"))),
            builder.let("fl", has_aspect(builder, xx(builder), argument(builder, "ty"), "lfloat")),
            # `op` is the predicate: of `icmp` for ints, of `fcmp` (or the constrained fcmp) for floats.
            builder.if_else(
                and_bool(builder, builder.use("fl"), _mod_strict(builder)),
                push(
                    builder,
                    builder.use("out"),
                    _fpc_inst(
                        builder,
                        builder.concatenate(builder.string("fcmp."), _fp_sfx(builder, argument(builder, "ty"))),
                        _int_ty(builder, "i1"),
                        [_lval_of(builder, builder.use("a2")), _lval_of(builder, builder.use("b2"))],
                        _fp_meta(
                            builder,
                            builder.concatenate(builder.string('!"'), argument(builder, "op"), builder.string('"')),
                            FP_EXCEPT,
                        ),
                    ),
                ),
                push(
                    builder,
                    builder.use("out"),
                    _inst(
                        builder,
                        loc(builder),
                        "cmp",
                        builder.entry("res", _lval_new(builder, _int_ty(builder, "i1"), builder.use("r"))),
                        builder.entry(
                            "op",
                            builder.concatenate(
                                builder.if_else(
                                    builder.use("fl"),
                                    builder.string_constant("fcmp "),
                                    builder.string_constant("icmp "),
                                ),
                                argument(builder, "op"),
                            ),
                        ),
                        builder.entry("a", _lval_of(builder, builder.use("a2"))),
                        builder.entry("b", _lval_of(builder, builder.use("b2"))),
                    ),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _lval_new(builder, _int_ty(builder, "i1"), builder.use("r")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_unop",
        body(
            builder,
            builder.let("out", _insts_new(builder)),
            builder.let(
                "a2",
                _operand(
                    builder,
                    xx(builder),
                    loc(builder),
                    argument(builder, "mod"),
                    argument(builder, "ty"),
                    argument(builder, "a"),
                ),
            ),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("a2"))),
            builder.let("r", _fresh(builder, argument(builder, "mod"))),
            push(
                builder,
                builder.use("out"),
                _inst(
                    builder,
                    loc(builder),
                    "unop",
                    builder.entry("res", _lval_new(builder, argument(builder, "ty"), builder.use("r"))),
                    builder.entry("op", argument(builder, "op")),
                    builder.entry("a", _lval_of(builder, builder.use("a2"))),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _lval_new(builder, argument(builder, "ty"), builder.use("r")),
                )
            ),
        ),
    )
    # `h_bind_parts`: the binding of a composite whose components drop (lt_tuple's bind): one slot (`place`, a fresh
    # one, or the slot the composite is stored at already when it is itself a part being bound), each component cast
    # to its type, stored at its place within the slot and bound there through its type's bind aspect (which adopts
    # the slot: h_store_new), so an owned component tracks its own moves and the whole has an address.
    function_implementation(
        builder,
        x,
        "h_bind_parts",
        body(
            builder,
            builder.let("blv", _lval_of(builder, argument(builder, "cv"))),
            builder.let("belems", aspect_call(builder, xx(builder), argument(builder, "ty"), "ltuple", "elems")),
            builder.let(
                "bstored",
                builder.match_of(
                    builder.call_method(builder.use("blv"), "source", builder.tuple()),
                    "__bs",
                    builder.option_none(string_type(builder)),
                    builder.entry("slot", builder.option_some(string_type(builder), builder.use("__bs"))),
                ),
            ),
            builder.let(
                "bplace",
                builder.match_of(
                    builder.use("bstored"),
                    "__bp",
                    None,
                    builder.entry(
                        "none", builder.call_method(argument(builder, "mod"), "slot", argument(builder, "ty"))
                    ),
                    builder.entry("some", builder.use("__bp")),
                ),
            ),
            builder.let("out", _insts_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
            builder.let("bqs", builder.list_new(code_value_type(builder))),
            builder.if_only(
                builder.not_(builder.field(builder.use("bstored"), "is_some")),
                builder.sequence(
                    *_component_cvs(
                        builder,
                        loc(builder),
                        argument(builder, "mod"),
                        argument(builder, "ty"),
                        builder.use("belems"),
                        builder.use("blv"),
                    ),
                    builder.foreach(builder.use("qcs"), "__bq", push(builder, builder.use("bqs"), builder.use("__bq"))),
                ),
            ),
            builder.let("bbinds", builder.list_new(builder.module_builder.eval_binding())),
            count_let(builder, "bi"),
            builder.foreach(
                builder.use("belems"),
                "bet",
                builder.sequence(
                    builder.let("bpr", _fresh(builder, argument(builder, "mod"))),
                    push(
                        builder,
                        builder.use("out"),
                        _inst(
                            builder,
                            loc(builder),
                            "gep",
                            builder.entry(
                                "res",
                                _lval_new(
                                    builder,
                                    construct(builder, "lt_ptr", builder.entry("pointee", builder.use("bet"))),
                                    builder.use("bpr"),
                                ),
                            ),
                            builder.entry("base", argument(builder, "ty")),
                            builder.entry("ptr", builder.use("bplace")),
                            builder.entry(
                                "idx",
                                builder.list_new(
                                    lowered_object_type(builder, "lval"),
                                    _lval_new(builder, _int_ty(builder, "i32"), builder.string_constant("0")),
                                    _lval_new(
                                        builder,
                                        _int_ty(builder, "i32"),
                                        to_string(builder, builder.field(builder.use("bi"), "v")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("bstored"), "is_some")),
                        builder.sequence(
                            builder.let(
                                "bsc",
                                must_ok(
                                    builder,
                                    cast_value(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        builder.use("bet"),
                                        builder.call_method(
                                            builder.use("bqs"), "get", builder.field(builder.use("bi"), "v")
                                        ),
                                    ),
                                ),
                            ),
                            # the part's place takes the converted value whole (what the conversion made it hold
                            # ends: the part binding bound over the place holds its own)
                            *target_mb.taken_whole(
                                builder, builder.use("bsc"), lambda errs: target_mb.fail_errors(builder, errs)
                            ),
                            builder.let(
                                "bsv",
                                target_mb.ssa(
                                    builder, xx(builder), loc(builder), argument(builder, "mod"), builder.use("bsc")
                                ),
                            ),
                            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("bsv"))),
                            push(
                                builder,
                                builder.use("out"),
                                _store_inst(
                                    builder, loc(builder), _lval_of(builder, builder.use("bsv")), builder.use("bpr")
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "bub",
                        aspect_lookup(
                            builder, xx(builder), builder.use("bet"), builder.module_builder.eval_aspect_bind()
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("bub"), "is_some")),
                        fail_error(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("composite component "),
                                type_description(builder, builder.use("bet")),
                                builder.string(" cannot be bound"),
                            ),
                        ),
                    ),
                    builder.let(
                        "bbr",
                        must_ok(
                            builder,
                            interface_call(
                                builder,
                                builder.module_builder.eval_aspect_bind(),
                                "bind",
                                builder.field(builder.use("bub"), "value"),
                                builder.record(
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry(
                                        "cv",
                                        code_value_of(
                                            builder,
                                            code_none(builder, loc(builder)),
                                            _lval_slot(builder, builder.use("bet"), builder.use("bpr")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    append_code(builder, builder.use("out"), builder.field(builder.use("bbr"), "code")),
                    push(builder, builder.use("bbinds"), builder.field(builder.use("bbr"), "binding")),
                    builder.increment(builder.field(builder.use("bi"), "v")),
                ),
            ),
            builder.return_(
                builder.call(
                    builder.module_builder.eval_bind_result(),
                    builder.record(
                        builder.entry("code", _code_of(builder, builder.use("out"))),
                        builder.entry(
                            "binding",
                            construct(
                                builder,
                                "lcbinding",
                                builder.entry("ty", argument(builder, "ty")),
                                builder.entry("parts", builder.use("bbinds")),
                                builder.entry("place", builder.use("bplace")),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_store_new",
        body(
            builder,
            # a composite binding's part is stored at its slot already: its binding is that slot
            builder.match_of(
                builder.call_method(_lval_of(builder, argument(builder, "cv")), "source", builder.tuple()),
                "__sn",
                builder.sequence(),
                builder.entry(
                    "slot",
                    return_method(
                        builder,
                        code_value_of(
                            builder,
                            code_value_code(builder, argument(builder, "cv")),
                            _lval_mem(
                                builder, code_value_value_type(builder, argument(builder, "cv")), builder.use("__sn")
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "v",
                target_mb.ssa(builder, xx(builder), loc(builder), argument(builder, "mod"), argument(builder, "cv")),
            ),
            builder.let("ty", code_value_value_type(builder, builder.use("v"))),
            builder.let("s", builder.call_method(argument(builder, "mod"), "slot", builder.use("ty"))),
            builder.let("out", _insts_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
            push(
                builder,
                builder.use("out"),
                _store_inst(builder, loc(builder), _lval_of(builder, builder.use("v")), builder.use("s")),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _lval_mem(builder, builder.use("ty"), builder.use("s")),
                )
            ),
        ),
    )
    _composite_impls(builder, x)
    _union_impls(builder, x)
    _float_lit_fn(builder, x)
    _llvm_str_fn(builder, x)
    function_implementation(
        builder,
        x,
        "h_conv",
        body(
            builder,
            builder.let(
                "a0",
                host_call_record(
                    builder,
                    "h_mat",
                    builder.entry("loc", loc(builder)),
                    builder.entry("mod", argument(builder, "mod")),
                    builder.entry("cv", argument(builder, "a")),
                ),
            ),
            builder.let("out", _insts_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("a0"))),
            builder.let("r", _fresh(builder, argument(builder, "mod"))),
            builder.let("from", code_value_value_type(builder, builder.use("a0"))),
            _float_strict_check(builder, builder.use("from"), argument(builder, "op")),
            _float_strict_check(builder, argument(builder, "to"), argument(builder, "op")),
            builder.if_else(
                and_bool(
                    builder,
                    or_bool(
                        builder,
                        has_aspect(builder, xx(builder), builder.use("from"), "lfloat"),
                        has_aspect(builder, xx(builder), argument(builder, "to"), "lfloat"),
                    ),
                    _mod_strict(builder),
                ),
                push(
                    builder,
                    builder.use("out"),
                    _fpc_inst(
                        builder,
                        builder.concatenate(
                            argument(builder, "op"),
                            builder.string("."),
                            _fp_sfx(builder, argument(builder, "to")),
                            builder.string("."),
                            _fp_sfx(builder, builder.use("from")),
                        ),
                        argument(builder, "to"),
                        [_lval_of(builder, builder.use("a0"))],
                        # Widening and float-to-int conversions take no rounding mode.
                        builder.if_else(
                            or_bool(
                                builder,
                                builder.equal(argument(builder, "op"), builder.string("fpext")),
                                or_bool(
                                    builder,
                                    builder.equal(argument(builder, "op"), builder.string("fptosi")),
                                    builder.equal(argument(builder, "op"), builder.string("fptoui")),
                                ),
                            ),
                            _fp_meta(builder, FP_EXCEPT),
                            _fp_meta(builder, FP_ROUND, FP_EXCEPT),
                        ),
                    ),
                ),
                push(
                    builder,
                    builder.use("out"),
                    _inst(
                        builder,
                        loc(builder),
                        "conv",
                        builder.entry("res", _lval_new(builder, argument(builder, "to"), builder.use("r"))),
                        builder.entry("op", argument(builder, "op")),
                        builder.entry("a", _lval_of(builder, builder.use("a0"))),
                        builder.entry("to", argument(builder, "to")),
                    ),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _lval_new(builder, argument(builder, "to"), builder.use("r")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_gep",
        body(
            builder,
            builder.let("out", _insts_new(builder)),
            builder.let("r", _fresh(builder, argument(builder, "mod"))),
            push(
                builder,
                builder.use("out"),
                _inst(
                    builder,
                    loc(builder),
                    "gep",
                    builder.entry(
                        "res",
                        _lval_new(
                            builder,
                            construct(builder, "lt_ptr", builder.entry("pointee", argument(builder, "base"))),
                            builder.use("r"),
                        ),
                    ),
                    builder.entry("base", argument(builder, "base")),
                    builder.entry("ptr", argument(builder, "ptr")),
                    builder.entry("idx", argument(builder, "idx")),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _lval_new(
                        builder,
                        construct(builder, "lt_ptr", builder.entry("pointee", argument(builder, "base"))),
                        builder.use("r"),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_retag",
        body(
            builder,
            builder.let(
                "m",
                host_call_record(
                    builder,
                    "h_mat",
                    builder.entry("loc", loc(builder)),
                    builder.entry("mod", argument(builder, "mod")),
                    builder.entry("cv", argument(builder, "cv")),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    code_value_code(builder, builder.use("m")),
                    _lval_new(builder, argument(builder, "ty"), _lv_ref(builder, _lval_of(builder, builder.use("m")))),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_literal",
        body(
            builder,
            builder.return_(
                code_value_of(
                    builder,
                    code_none(builder, loc(builder)),
                    _lval_new(builder, argument(builder, "ty"), argument(builder, "ref")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_gep_field",
        body(
            builder,
            builder.let(
                "ff",
                _field_find(
                    builder,
                    aspect_call(builder, xx(builder), argument(builder, "st"), "lstruct", "fields"),
                    argument(builder, "key"),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("ff"), "is_some")),
                return_method(
                    builder,
                    host_call_record(
                        builder,
                        "h_gep_tail",
                        builder.entry("xx", xx(builder)),
                        builder.entry("loc", loc(builder)),
                        builder.entry("mod", argument(builder, "mod")),
                        builder.entry("st", argument(builder, "st")),
                        builder.entry("ptr", argument(builder, "ptr")),
                        builder.entry("key", argument(builder, "key")),
                    ),
                ),
            ),
            builder.let("tailo", aspect_call(builder, xx(builder), argument(builder, "st"), "lstruct", "tail")),
            builder.if_only(
                and_bool(
                    builder,
                    builder.field(builder.use("tailo"), "is_some"),
                    or_bool(
                        builder,
                        builder.equal(
                            argument(builder, "key"),
                            builder.call_method(builder.field(builder.use("tailo"), "value"), "next", builder.tuple()),
                        ),
                        builder.field(
                            host_call_record(
                                builder,
                                "h_tail_view",
                                builder.entry("tail", builder.field(builder.use("tailo"), "value")),
                                builder.entry("key", argument(builder, "key")),
                            ),
                            "is_some",
                        ),
                    ),
                ),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("struct field "),
                        key_string(builder, argument(builder, "key")),
                        builder.string(" is ambiguous with the struct tail"),
                    ),
                ),
            ),
            builder.let("i32", _int_ty(builder, "i32")),
            builder.let(
                "g",
                host_call_record(
                    builder,
                    "h_gep",
                    builder.entry("loc", loc(builder)),
                    builder.entry("mod", argument(builder, "mod")),
                    builder.entry("base", argument(builder, "st")),
                    builder.entry("ptr", argument(builder, "ptr")),
                    builder.entry(
                        "idx",
                        builder.list_new(
                            lowered_object_type(builder, "lval"),
                            _lval_new(builder, builder.use("i32"), builder.string("0")),
                            _lval_new(
                                builder,
                                builder.use("i32"),
                                to_string(builder, builder.field(builder.use("ff"), "value", "at")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("r", _lv_ref(builder, _lval_of(builder, builder.use("g")))),
            builder.return_(
                code_value_of(
                    builder,
                    code_value_code(builder, builder.use("g")),
                    _lval_mem(
                        builder,
                        builder.call_method(builder.field(builder.use("ff"), "value", "m"), "ty", builder.tuple()),
                        builder.use("r"),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_gep_index",
        body(
            builder,
            # the key as a gep index: an integer ssa value
            builder.let("k0", must_ok(builder, target_mb.read_reference(builder, argument(builder, "key")))),
            builder.let(
                "k",
                builder.if_else(
                    _is_llvm(builder, xx(builder), builder.use("k0")),
                    target_mb.ssa(builder, xx(builder), loc(builder), argument(builder, "mod"), builder.use("k0")),
                    must_ok(
                        builder,
                        cast_value(builder, xx(builder), loc(builder), _int_ty(builder, "i32"), builder.use("k0")),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(
                    has_aspect(builder, xx(builder), code_value_value_type(builder, builder.use("k")), "lint")
                ),
                fail_error(builder, loc(builder), "index must be an integer"),
            ),
            builder.return_(builder.use("k")),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_tail_view",
        body(
            builder,
            builder.let(
                "vf",
                _field_find(
                    builder,
                    builder.call_method(argument(builder, "tail"), "views", builder.tuple()),
                    argument(builder, "key"),
                ),
            ),
            builder.if_only(
                builder.field(builder.use("vf"), "is_some"),
                return_method(
                    builder,
                    builder.option_type_lowered_some(
                        builder.call_method(builder.field(builder.use("vf"), "value", "m"), "ty", builder.tuple())
                    ),
                ),
            ),
            builder.return_(builder.option_type_lowered_none()),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_gep_tail",
        body(
            builder,
            builder.let("tailo", aspect_call(builder, xx(builder), argument(builder, "st"), "lstruct", "tail")),
            builder.if_only(
                builder.not_(builder.field(builder.use("tailo"), "is_some")),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("no struct field "), key_string(builder, argument(builder, "key"))
                    ),
                ),
            ),
            builder.let("tl", builder.field(builder.use("tailo"), "value")),
            builder.let("out", _insts_new(builder)),
            builder.let("i64", _int_ty(builder, "i64")),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        argument(builder, "key"), builder.call_method(builder.use("tl"), "next", builder.tuple())
                    )
                ),
                builder.sequence(
                    builder.let(
                        "vo",
                        host_call_record(
                            builder,
                            "h_tail_view",
                            builder.entry("tail", builder.use("tl")),
                            builder.entry("key", argument(builder, "key")),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("vo"), "is_some")),
                        fail_error(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("no struct field or tail view "),
                                key_string(builder, argument(builder, "key")),
                            ),
                        ),
                    ),
                    builder.let("rv", _fresh(builder, argument(builder, "mod"))),
                    push(
                        builder,
                        builder.use("out"),
                        _inst(
                            builder,
                            loc(builder),
                            "gep",
                            builder.entry(
                                "res",
                                _lval_new(
                                    builder,
                                    construct(
                                        builder,
                                        "lt_ptr",
                                        builder.entry("pointee", builder.field(builder.use("vo"), "value")),
                                    ),
                                    builder.use("rv"),
                                ),
                            ),
                            builder.entry("base", argument(builder, "st")),
                            builder.entry("ptr", argument(builder, "ptr")),
                            builder.entry(
                                "idx",
                                builder.list_new(
                                    lowered_object_type(builder, "lval"),
                                    _lval_new(builder, builder.use("i64"), builder.string("1")),
                                ),
                            ),
                        ),
                    ),
                    return_method(
                        builder,
                        code_value_of(
                            builder,
                            _code_of(builder, builder.use("out")),
                            _lval_new(
                                builder,
                                construct(
                                    builder,
                                    "lt_ptr",
                                    builder.entry("pointee", builder.field(builder.use("vo"), "value")),
                                ),
                                builder.use("rv"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("after", builder.call_method(builder.use("tl"), "after", builder.tuple())),
            builder.let(
                "fi",
                _field_find(
                    builder,
                    aspect_call(builder, xx(builder), argument(builder, "st"), "lstruct", "fields"),
                    builder.use("after"),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("fi"), "is_some")),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("struct tail: no field "), key_string(builder, builder.use("after"))
                    ),
                ),
            ),
            builder.let(
                "aty", builder.call_method(builder.field(builder.use("fi"), "value", "m"), "ty", builder.tuple())
            ),
            builder.let("i32", _int_ty(builder, "i32")),
            builder.let("ra", _fresh(builder, argument(builder, "mod"))),
            push(
                builder,
                builder.use("out"),
                _inst(
                    builder,
                    loc(builder),
                    "gep",
                    builder.entry(
                        "res",
                        _lval_new(
                            builder,
                            construct(builder, "lt_ptr", builder.entry("pointee", builder.use("aty"))),
                            builder.use("ra"),
                        ),
                    ),
                    builder.entry("base", argument(builder, "st")),
                    builder.entry("ptr", argument(builder, "ptr")),
                    builder.entry(
                        "idx",
                        builder.list_new(
                            lowered_object_type(builder, "lval"),
                            _lval_new(builder, builder.use("i32"), builder.string("0")),
                            _lval_new(
                                builder,
                                builder.use("i32"),
                                to_string(builder, builder.field(builder.use("fi"), "value", "at")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("re", _fresh(builder, argument(builder, "mod"))),
            push(
                builder,
                builder.use("out"),
                _inst(
                    builder,
                    loc(builder),
                    "gep",
                    builder.entry(
                        "res",
                        _lval_new(
                            builder,
                            construct(builder, "lt_ptr", builder.entry("pointee", builder.use("aty"))),
                            builder.use("re"),
                        ),
                    ),
                    builder.entry("base", builder.use("aty")),
                    builder.entry("ptr", builder.use("ra")),
                    builder.entry(
                        "idx",
                        builder.list_new(
                            lowered_object_type(builder, "lval"),
                            _lval_new(builder, builder.use("i64"), builder.string("1")),
                        ),
                    ),
                ),
            ),
            builder.let(
                "cur",
                builder.record(
                    builder.entry("ty", builder.option_type_lowered_some(argument(builder, "st"))),
                    builder.entry("ptr", argument(builder, "ptr")),
                ),
            ),
            builder.foreach(
                builder.call_method(builder.use("tl"), "len", builder.tuple()),
                "seg0",
                builder.sequence(
                    builder.let("seg", builder.use("seg0")),
                    builder.if_only(
                        builder.not_(
                            has_aspect(
                                builder, xx(builder), builder.field(builder.use("cur"), "ty", "value"), "lstruct"
                            )
                        ),
                        fail_error(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("struct tail length path: not a struct at "),
                                key_string(builder, builder.use("seg")),
                            ),
                        ),
                    ),
                    builder.let(
                        "g",
                        host_call_record(
                            builder,
                            "h_gep_field",
                            builder.entry("xx", xx(builder)),
                            builder.entry("loc", loc(builder)),
                            builder.entry("mod", argument(builder, "mod")),
                            builder.entry("st", builder.field(builder.use("cur"), "ty", "value")),
                            builder.entry("ptr", builder.field(builder.use("cur"), "ptr")),
                            builder.entry("key", builder.use("seg")),
                        ),
                    ),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("g"))),
                    builder.let("gl", _lval_of(builder, builder.use("g"))),
                    builder.module_builder.set(
                        builder.field(builder.use("cur"), "ty"),
                        builder.option_type_lowered_some(_lv_ty(builder, builder.use("gl"))),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("cur"), "ptr"), _lv_mem(builder, builder.use("gl"))
                    ),
                ),
            ),
            builder.let("lty", builder.field(builder.use("cur"), "ty", "value")),
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), builder.use("lty"), "lint")),
                fail_error(builder, loc(builder), "struct tail length must be an integer field"),
            ),
            builder.let("rl", _fresh(builder, argument(builder, "mod"))),
            push(
                builder,
                builder.use("out"),
                _load_inst(
                    builder,
                    loc(builder),
                    builder.use("rl"),
                    builder.use("lty"),
                    builder.field(builder.use("cur"), "ptr"),
                ),
            ),
            builder.let("len", builder.record(builder.entry("ref", builder.use("rl")))),
            builder.if_only(
                builder.module_builder.operator_lt(
                    aspect_call(builder, xx(builder), builder.use("lty"), "lint", "bits"), number(builder, 64)
                ),
                builder.sequence(
                    builder.let("rz", _fresh(builder, argument(builder, "mod"))),
                    push(
                        builder,
                        builder.use("out"),
                        _inst(
                            builder,
                            loc(builder),
                            "conv",
                            builder.entry("res", _lval_new(builder, builder.use("i64"), builder.use("rz"))),
                            builder.entry("op", builder.string("zext")),
                            builder.entry("a", _lval_new(builder, builder.use("lty"), builder.use("rl"))),
                            builder.entry("to", builder.use("i64")),
                        ),
                    ),
                    builder.module_builder.set(builder.field(builder.use("len"), "ref"), builder.use("rz")),
                ),
            ),
            builder.let("pi", _fresh(builder, argument(builder, "mod"))),
            push(
                builder,
                builder.use("out"),
                _inst(
                    builder,
                    loc(builder),
                    "conv",
                    builder.entry("res", _lval_new(builder, builder.use("i64"), builder.use("pi"))),
                    builder.entry("op", builder.string("ptrtoint")),
                    builder.entry(
                        "a",
                        _lval_new(
                            builder,
                            construct(builder, "lt_ptr", builder.entry("pointee", argument(builder, "st"))),
                            argument(builder, "ptr"),
                        ),
                    ),
                    builder.entry("to", builder.use("i64")),
                ),
            ),
            builder.let("ei", _fresh(builder, argument(builder, "mod"))),
            push(
                builder,
                builder.use("out"),
                _inst(
                    builder,
                    loc(builder),
                    "conv",
                    builder.entry("res", _lval_new(builder, builder.use("i64"), builder.use("ei"))),
                    builder.entry("op", builder.string("ptrtoint")),
                    builder.entry(
                        "a",
                        _lval_new(
                            builder,
                            construct(builder, "lt_ptr", builder.entry("pointee", builder.use("aty"))),
                            builder.use("re"),
                        ),
                    ),
                    builder.entry("to", builder.use("i64")),
                ),
            ),
            builder.let("align", builder.call_method(builder.use("tl"), "align", builder.tuple())),
            builder.let("off", _fresh(builder, argument(builder, "mod"))),
            _inst_binop_i64(builder, loc(builder), "off", "sub", builder.use("ei"), builder.use("pi")),
            builder.let("tot", _fresh(builder, argument(builder, "mod"))),
            _inst_binop_i64(
                builder, loc(builder), "tot", "add", builder.use("off"), builder.field(builder.use("len"), "ref")
            ),
            builder.let("up", _fresh(builder, argument(builder, "mod"))),
            _inst_binop_i64(
                builder,
                loc(builder),
                "up",
                "add",
                builder.use("tot"),
                to_string(builder, builder.module_builder.operator_sub(builder.use("align"), builder.int_of(1))),
            ),
            builder.let("al", _fresh(builder, argument(builder, "mod"))),
            _inst_binop_i64(
                builder,
                loc(builder),
                "al",
                "and",
                builder.use("up"),
                to_string(builder, builder.module_builder.operator_sub(builder.int_of(0), builder.use("align"))),
            ),
            builder.let("nx", _fresh(builder, argument(builder, "mod"))),
            push(
                builder,
                builder.use("out"),
                _inst(
                    builder,
                    loc(builder),
                    "gep",
                    builder.entry(
                        "res",
                        _lval_new(
                            builder,
                            construct(builder, "lt_ptr", builder.entry("pointee", _int_ty(builder, "i8"))),
                            builder.use("nx"),
                        ),
                    ),
                    builder.entry("base", _int_ty(builder, "i8")),
                    builder.entry("ptr", argument(builder, "ptr")),
                    builder.entry(
                        "idx",
                        builder.list_new(
                            lowered_object_type(builder, "lval"),
                            _lval_new(builder, builder.use("i64"), builder.use("al")),
                        ),
                    ),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _lval_new(
                        builder,
                        construct(builder, "lt_ptr", builder.entry("pointee", argument(builder, "st"))),
                        builder.use("nx"),
                    ),
                )
            ),
        ),
    )
    # `h_float(fmt)`: the float type of the format `fmt` (`_fmt_t`)
    _fn_def(builder, x, "c_float", _fmt_t(builder), eval_type(builder))
    function_implementation(
        builder,
        x,
        "c_float",
        body(builder, builder.return_(construct(builder, "lt_float", builder.entry("fmt", builder.use("arg"))))),
    )
    _fn_def(builder, x, "c_ptr", eval_type(builder), eval_type(builder))
    function_implementation(
        builder,
        x,
        "c_ptr",
        body(builder, builder.return_(construct(builder, "lt_ptr", builder.entry("pointee", builder.use("arg"))))),
    )
    # `h_extern_t{name, ty, libs, attrs, meta}`: the type of the extern function `name` of the function type `ty`,
    # linked with `libs`, its declaration carrying the further IR attributes `attrs` (` "key"="value"` each), a use of
    # it adding the metadata `meta` to the module (an architecture extension's import); its empty value is the callable
    # extern (`extern_fn` lowers it).
    _fn_def(
        builder,
        x,
        "c_extern_t",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("libs", builder.list_type(string_type(builder))),
            builder.entry("attrs", string_type(builder)),
            builder.entry("meta", builder.list_type(builder.field(builder.use("meta"), "other_t"))),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        x,
        "c_extern_t",
        body(
            builder,
            builder.return_(
                construct(
                    builder,
                    "lt_extern",
                    builder.entry("name", argument(builder, "name")),
                    builder.entry("base", argument(builder, "ty")),
                    builder.entry("libs", argument(builder, "libs")),
                    builder.entry("attrs", argument(builder, "attrs")),
                    builder.entry("meta", argument(builder, "meta")),
                )
            ),
        ),
    )
    _fn_def(
        builder,
        x,
        "c_array",
        builder.record(builder.entry("elem", eval_type(builder)), builder.entry("count", int_type(builder))),
        eval_type(builder),
    )
    function_implementation(
        builder,
        x,
        "c_array",
        body(
            builder,
            builder.return_(
                construct(
                    builder,
                    "lt_arr",
                    builder.entry("elem", argument(builder, "elem")),
                    builder.entry("count", argument(builder, "count")),
                )
            ),
        ),
    )
    _fn_def(
        builder,
        x,
        "c_field",
        builder.record(
            builder.entry("key", builder.module_builder.types_constkey()), builder.entry("ty", eval_type(builder))
        ),
        object_type(builder, "lfield"),
    )
    function_implementation(
        builder,
        x,
        "c_field",
        body(
            builder,
            builder.return_(
                construct(
                    builder,
                    "lfield",
                    builder.entry("key", argument(builder, "key")),
                    builder.entry("ty", argument(builder, "ty")),
                )
            ),
        ),
    )
    _fn_def(builder, x, "c_tuple", builder.list_type(eval_type(builder)), eval_type(builder))
    function_implementation(
        builder,
        x,
        "c_tuple",
        body(
            builder,
            builder.let("keys", builder.list_new(builder.module_builder.types_constkey())),
            count_let(builder, "ki"),
            builder.foreach(
                builder.use("arg"),
                "_",
                builder.sequence(
                    push(builder, builder.use("keys"), index_key(builder, builder.field(builder.use("ki"), "v"))),
                    builder.increment(builder.field(builder.use("ki"), "v")),
                ),
            ),
            builder.return_(_composite_type(builder, builder.use("arg"), builder.use("keys"), _held_new(builder))),
        ),
    )
    _fn_def(
        builder,
        x,
        "c_record",
        builder.map_type(builder.module_builder.types_constkey(), eval_type(builder)),
        eval_type(builder),
    )
    function_implementation(
        builder,
        x,
        "c_record",
        body(
            builder,
            builder.let("names", builder.list_new(builder.module_builder.types_constkey())),
            builder.let("byname", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))),
            builder.foreach(
                builder.use("arg"),
                "en",
                builder.sequence(
                    builder.let("kn", builder.field(builder.use("en"), "key")),
                    push(builder, builder.use("names"), builder.use("kn")),
                    builder.call_method(
                        builder.use("byname"),
                        "put",
                        builder.tuple(builder.use("kn"), builder.field(builder.use("en"), "value")),
                    ),
                ),
            ),
            builder.let("order", builder.call(builder.eval_builtin("constkeys_canonical"), builder.use("names"))),
            builder.let("elems", builder.list_new(eval_type(builder))),
            builder.foreach(
                builder.use("order"),
                "k",
                push(
                    builder, builder.use("elems"), builder.call_method(builder.use("byname"), "get", builder.use("k"))
                ),
            ),
            builder.return_(
                _composite_type(
                    builder,
                    builder.use("elems"),
                    builder.use("order"),
                    _held_new(builder),
                )
            ),
        ),
    )
    # `record_declare(name)`: a record type with an identity and no fields yet, so pointers to it may appear in its
    # own fields; `record_impl({rec, fields})` gives it its fields once (in canonical key order, like `record`).
    _fn_def(builder, x, "c_record_declare", string_type(builder), eval_type(builder))
    function_implementation(
        builder,
        x,
        "c_record_declare",
        body(
            builder,
            builder.return_(
                _composite_type(
                    builder,
                    builder.list_new(eval_type(builder)),
                    builder.list_new(builder.module_builder.types_constkey()),
                    _held_new(builder),
                    named=builder.option_some(
                        lowered_object_type(builder, "ltname"),
                        construct(
                            builder,
                            "ltname",
                            builder.entry("id", tm.fresh_unique(builder)),
                            builder.entry("name", builder.use("arg")),
                        ),
                    ),
                    impl=builder.boolean(False),
                )
            ),
        ),
    )
    _fn_def(
        builder,
        x,
        "c_record_impl",
        builder.record(
            builder.entry("rec", eval_type(builder)),
            builder.entry("fields", builder.map_type(builder.module_builder.types_constkey(), eval_type(builder))),
        ),
        builder.tuple(),
    )
    function_implementation(
        builder,
        x,
        "c_record_impl",
        body(
            builder,
            builder.let("names", builder.list_new(builder.module_builder.types_constkey())),
            builder.let("byname", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))),
            builder.foreach(
                argument(builder, "fields"),
                "en",
                builder.sequence(
                    builder.let("kn", builder.field(builder.use("en"), "key")),
                    push(builder, builder.use("names"), builder.use("kn")),
                    builder.call_method(
                        builder.use("byname"),
                        "put",
                        builder.tuple(builder.use("kn"), builder.field(builder.use("en"), "value")),
                    ),
                ),
            ),
            builder.let("order", builder.call(builder.eval_builtin("constkeys_canonical"), builder.use("names"))),
            builder.let("elems", builder.list_new(eval_type(builder))),
            builder.foreach(
                builder.use("order"),
                "k",
                push(
                    builder, builder.use("elems"), builder.call_method(builder.use("byname"), "get", builder.use("k"))
                ),
            ),
            builder.let(
                "d",
                builder.call(
                    builder.module_builder.must_reinterpret(),
                    builder.tuple(argument(builder, "rec"), lowered_object_type(builder, "lt_tuple")),
                ),
            ),
            builder.call_method(
                builder.use("d"),
                "set_fields",
                builder.record(
                    builder.entry("elems", builder.use("elems")),
                    builder.entry("keys", builder.use("order")),
                    builder.entry("held", _held_new(builder)),
                ),
            ),
            builder.return_(builder.tuple()),
        ),
    )
    _fn_def(
        builder,
        x,
        "c_struct",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("fields", builder.list_type(object_type(builder, "lfield"))),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        x,
        "c_struct",
        body(
            builder,
            builder.return_(
                construct(
                    builder,
                    "lt_struct",
                    builder.entry(
                        "name", target_mb.symbol_of(builder, argument(builder, "name"), target_mb.fresh_unique(builder))
                    ),
                    builder.entry("fields", argument(builder, "fields")),
                    builder.entry("tail", builder.option_none(lowered_object_type(builder, "ltail"))),
                )
            ),
        ),
    )
    _fn_def(
        builder,
        x,
        "c_tail",
        builder.record(
            builder.entry("views", builder.list_type(object_type(builder, "lfield"))),
            builder.entry("next", builder.module_builder.types_constkey()),
            builder.entry("after", builder.module_builder.types_constkey()),
            builder.entry("len", builder.list_type(builder.module_builder.types_constkey())),
            builder.entry("align", int_type(builder)),
        ),
        object_type(builder, "ltail"),
    )
    function_implementation(
        builder,
        x,
        "c_tail",
        body(
            builder,
            builder.return_(
                construct(
                    builder,
                    "ltail",
                    builder.entry("views", argument(builder, "views")),
                    builder.entry("next", argument(builder, "next")),
                    builder.entry("after", argument(builder, "after")),
                    builder.entry("len", argument(builder, "len")),
                    builder.entry("align", argument(builder, "align")),
                )
            ),
        ),
    )
    _fn_def(
        builder,
        x,
        "c_struct_tail",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("fields", builder.list_type(object_type(builder, "lfield"))),
            builder.entry("tail", object_type(builder, "ltail")),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        x,
        "c_struct_tail",
        body(
            builder,
            builder.return_(
                construct(
                    builder,
                    "lt_struct",
                    builder.entry(
                        "name", target_mb.symbol_of(builder, argument(builder, "name"), target_mb.fresh_unique(builder))
                    ),
                    builder.entry("fields", argument(builder, "fields")),
                    builder.entry(
                        "tail", builder.option_some(lowered_object_type(builder, "ltail"), argument(builder, "tail"))
                    ),
                )
            ),
        ),
    )
    for varargs in [False, True]:
        name = "c_fn_varargs" if varargs else "c_fn"
        _fn_def(
            builder,
            x,
            name,
            builder.record(
                builder.entry("params", builder.list_type(eval_type(builder))), builder.entry("ret", eval_type(builder))
            ),
            eval_type(builder),
        )
        function_implementation(
            builder,
            x,
            name,
            body(
                builder,
                builder.return_(
                    construct(
                        builder,
                        "lt_fn",
                        builder.entry("params", argument(builder, "params")),
                        builder.entry("ret", argument(builder, "ret")),
                        builder.entry("varargs", builder.boolean(varargs)),
                        builder.entry("throws", builder.option_none(eval_type(builder))),
                    )
                ),
            ),
        )
    # `fn_throws{params, ret, throws}`: a function type that throws `throws` (see exc.py).
    _fn_def(
        builder,
        x,
        "c_fn_throws",
        builder.record(
            builder.entry("params", builder.list_type(eval_type(builder))),
            builder.entry("ret", eval_type(builder)),
            builder.entry("throws", eval_type(builder)),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        x,
        "c_fn_throws",
        body(
            builder,
            builder.return_(
                construct(
                    builder,
                    "lt_fn",
                    builder.entry("params", argument(builder, "params")),
                    builder.entry("ret", argument(builder, "ret")),
                    builder.entry("varargs", builder.boolean(False)),
                    builder.entry("throws", builder.option_some(eval_type(builder), argument(builder, "throws"))),
                )
            ),
        ),
    )
    _fn_def(builder, x, "c_range", eval_type(builder), builder.module_builder.eval_value())
    _fn_def(
        builder,
        x,
        "h_range_call",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("elem", eval_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
    )
    function_implementation(
        builder,
        x,
        "h_range_call",
        body(
            builder,
            builder.let(
                "a2",
                unwrap_code_value_method(
                    builder,
                    as_eresult(
                        builder,
                        _operand(
                            builder,
                            xx(builder),
                            loc(builder),
                            _xmod(builder),
                            argument(builder, "elem"),
                            argument(builder, "cv"),
                        ),
                        code_value_type(builder),
                    ),
                ),
            ),
            builder.let(
                "under",
                builder.call(
                    builder.lower_use("c_tuple"),
                    builder.list_new(
                        eval_type(builder),
                        argument(builder, "elem"),
                        argument(builder, "elem"),
                        argument(builder, "elem"),
                    ),
                ),
            ),
            builder.let(
                "rt",
                builder.module_builder.as_(
                    construct(
                        builder,
                        "lrange_t",
                        builder.entry("elem", argument(builder, "elem")),
                        builder.entry("under", builder.use("under")),
                    ),
                    eval_type(builder),
                ),
            ),
            builder.return_(
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.stage(
                        builder.module_builder.as_(
                            builder.tuple(
                                builder.module_builder.as_(builder.number(0), builder.lower(argument(builder, "elem"))),
                                graft(builder, builder.use("a2")),
                                builder.module_builder.as_(builder.number(0), builder.lower(argument(builder, "elem"))),
                            ),
                            builder.lower(builder.use("rt")),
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
        builder,
        x,
        "h_funcdep_call",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("id", target_mb.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("sym", string_type(builder)),
            builder.entry("params", builder.list_type(string_type(builder))),
            builder.entry("ty", eval_type(builder)),
            builder.entry("strict", bool_type(builder)),
            builder.entry("cell", object_type(builder, "lcell")),
            builder.entry("sip", object_type(builder, "lcell")),
            builder.entry("argument", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_funcdep_call")
    function_implementation(
        builder,
        x,
        "h_funcdep_call",
        body(
            builder,
            builder.let("mod", _xmod_must(builder)),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.field(builder.call_method(argument(builder, "cell"), "errs", builder.tuple()), "len"),
                        builder.int_of(0),
                    )
                ),
                target_mb.fail_errors(builder, builder.call_method(argument(builder, "cell"), "errs", builder.tuple())),
            ),
            # the builder needs the dependency: its cell, once (the assembler reads the unit from it)
            builder.call_method(
                builder.use("mod"),
                "use_cell",
                builder.record(builder.entry("cell", argument(builder, "cell")), builder.entry("loc", loc(builder))),
            ),
            builder.let("fref", builder.concatenate(builder.string("@"), argument(builder, "sym"))),
            builder.let(
                "ref",
                code_value_of(
                    builder,
                    code_none(builder, loc(builder)),
                    _lval_new(builder, argument(builder, "ty"), builder.use("fref")),
                ),
            ),
            builder.return_(
                must_ok(
                    builder,
                    interface_call(
                        builder,
                        aspect_interface(builder, "function"),
                        "call",
                        aspect_of_type(
                            builder, xx(builder), argument(builder, "ty"), aspect_interface(builder, "function")
                        ),
                        builder.record(
                            builder.entry("xx", xx(builder)),
                            builder.entry("loc", loc(builder)),
                            builder.entry("function", builder.use("ref")),
                            builder.entry("argument", argument(builder, "argument")),
                        ),
                    ),
                )
            ),
        ),
    )
    _fn_def(
        builder,
        x,
        "h_allocdep_call",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("id", target_mb.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("ty", eval_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_allocdep_call")
    function_implementation(
        builder,
        x,
        "h_allocdep_call",
        body(
            builder,
            builder.let("mod", _xmod_must(builder)),
            builder.let(
                "ref",
                builder.call_method(
                    builder.use("mod"),
                    "alloc_once",
                    builder.record(
                        builder.entry("id", argument(builder, "id")),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("ty", argument(builder, "ty")),
                    ),
                ),
            ),
            builder.let("pty", construct(builder, "lt_ptr", builder.entry("pointee", argument(builder, "ty")))),
            builder.return_(
                code_value_of(
                    builder,
                    code_none(builder, loc(builder)),
                    _lval_new(builder, builder.use("pty"), builder.use("ref")),
                )
            ),
        ),
    )
    # Constant data as a dependency: `data_dep({name, elem, values})` (an array of integers of the element type)
    # defines a constant global on first use and yields its pointer.
    _fn_def(
        builder,
        x,
        "h_datadep_call",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("id", target_mb.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("elem", eval_type(builder)),
            builder.entry("values", builder.list_type(int_type(builder))),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_datadep_call")
    function_implementation(
        builder,
        x,
        "h_datadep_call",
        body(
            builder,
            builder.let("mod", _xmod_must(builder)),
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "elem"), "lint")),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("llvm data_dep elem must be an integer type, not "),
                        type_description(builder, argument(builder, "elem")),
                    ),
                ),
            ),
            builder.let("min", aspect_call(builder, xx(builder), argument(builder, "elem"), "lint", "min")),
            builder.let("max", aspect_call(builder, xx(builder), argument(builder, "elem"), "lint", "max")),
            builder.let("eir", builder.call_method(builder.use("mod"), "ir", argument(builder, "elem"))),
            builder.let("parts", builder.list_new(string_type(builder))),
            # every out-of-range value is reported
            builder.let("__dvc", builder.call(errors_function(builder, "collector"), builder.tuple())),
            builder.foreach(
                argument(builder, "values"),
                "v",
                builder.sequence(
                    builder.if_only(
                        or_bool(
                            builder,
                            builder.module_builder.operator_lt(
                                builder.module_builder.as_(builder.use("v"), builder.types_double()), builder.use("min")
                            ),
                            builder.module_builder.operator_gt(
                                builder.module_builder.as_(builder.use("v"), builder.types_double()), builder.use("max")
                            ),
                        ),
                        builder.call(
                            errors_function(builder, "add"),
                            builder.tuple(
                                builder.use("__dvc"),
                                error_code_value(
                                    builder,
                                    loc(builder),
                                    builder.concatenate(
                                        builder.string("llvm data_dep value "),
                                        to_string(builder, builder.use("v")),
                                        builder.string(" is out of range for "),
                                        type_description(builder, argument(builder, "elem")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    push(
                        builder,
                        builder.use("parts"),
                        builder.concatenate(
                            builder.use("eir"), builder.string(" "), to_string(builder, builder.use("v"))
                        ),
                    ),
                ),
            ),
            fail_if_any(builder, builder.use("__dvc")),
            count_let(builder, "n"),
            count_loop(builder, "n", argument(builder, "values")),
            builder.let(
                "ref",
                builder.call_method(
                    builder.use("mod"),
                    "const_once",
                    builder.record(
                        builder.entry("id", argument(builder, "id")),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry(
                            "ty",
                            construct(
                                builder,
                                "lt_arr",
                                builder.entry("elem", argument(builder, "elem")),
                                builder.entry("count", builder.field(builder.use("n"), "v")),
                            ),
                        ),
                        builder.entry(
                            "init",
                            builder.concatenate(
                                builder.string("["), builder.join(builder.use("parts"), ", "), builder.string("]")
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    code_none(builder, loc(builder)),
                    _lval_new(
                        builder,
                        construct(builder, "lt_ptr", builder.entry("pointee", argument(builder, "elem"))),
                        builder.use("ref"),
                    ),
                )
            ),
        ),
    )
    # `cstr_dep({name, text})` (NUL-terminated UTF-8) defines a constant global on first use and yields
    # `(ptr(u8), int)`: its pointer and the text's byte length (the terminator excluded).
    _fn_def(
        builder,
        x,
        "h_cstrdep_call",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("id", target_mb.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("text", string_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_cstrdep_call")
    function_implementation(
        builder,
        x,
        "h_cstrdep_call",
        body(
            builder,
            builder.let("mod", _xmod_must(builder)),
            builder.let("u8", _int_ty(builder, "u8")),
            builder.let("eir", builder.call_method(builder.use("mod"), "ir", builder.use("u8"))),
            builder.let("parts", builder.list_new(string_type(builder))),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), argument(builder, "text")),
                "b",
                push(
                    builder,
                    builder.use("parts"),
                    builder.concatenate(
                        builder.use("eir"),
                        builder.string(" "),
                        to_string(
                            builder,
                            builder.module_builder.operator_and(
                                builder.module_builder.as_(builder.use("b"), int_type(builder)), builder.int_of(255)
                            ),
                        ),
                    ),
                ),
            ),
            count_let(builder, "n"),
            count_loop(builder, "n", builder.use("parts")),
            push(builder, builder.use("parts"), builder.concatenate(builder.use("eir"), builder.string(" 0"))),
            builder.let(
                "ref",
                builder.call_method(
                    builder.use("mod"),
                    "const_once",
                    builder.record(
                        builder.entry("id", argument(builder, "id")),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry(
                            "ty",
                            construct(
                                builder,
                                "lt_arr",
                                builder.entry("elem", builder.use("u8")),
                                builder.entry(
                                    "count",
                                    builder.module_builder.operator_add(
                                        builder.field(builder.use("n"), "v"), builder.int_of(1)
                                    ),
                                ),
                            ),
                        ),
                        builder.entry(
                            "init",
                            builder.concatenate(
                                builder.string("["), builder.join(builder.use("parts"), ", "), builder.string("]")
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "ptr",
                code_value_of(
                    builder,
                    code_none(builder, loc(builder)),
                    _lval_new(
                        builder,
                        construct(builder, "lt_ptr", builder.entry("pointee", builder.use("u8"))),
                        builder.use("ref"),
                    ),
                ),
            ),
            builder.return_(
                must_ok(
                    builder,
                    const_eval_in(
                        builder,
                        xx(builder),
                        loc(builder),
                        builder.stage(
                            builder.tuple(
                                graft(builder, builder.use("ptr")), builder.lower(builder.field(builder.use("n"), "v"))
                            )
                        ),
                    ),
                )
            ),
        ),
    )
    # The dependencies as callable types: their function values define them in the module on first use.
    target_mb.define_empty_binding(builder, x, "lebinding", "llvm empty value binding")
    target_mb.dependency_type(
        builder,
        x,
        "lfdep",
        "llvm function dependency",
        [
            ("name", string_type(builder)),
            ("sym", string_type(builder)),
            ("params", builder.list_type(string_type(builder))),
            ("ty", eval_type(builder)),
            ("strict", bool_type(builder)),
            ("cell", object_type(builder, "lcell")),
            ("sip", object_type(builder, "lcell")),
            ("fails", object_type(builder, "lfails")),
        ],
        "h_funcdep_call",
        True,
        "lebinding",
        exception_type=lowered_interface_call_no_argument(
            builder, "lfn", "throws", aspect_of(builder, xx(builder), inner_field(builder, "ty"), "lfn")
        ),
        # the module's record of failed dependencies is for the body's compile (`func_impl`), not a call
        uncalled=("fails",),
    )
    target_mb.dependency_type(
        builder,
        x,
        "ladep",
        "llvm allocation dependency",
        [("name", string_type(builder)), ("ty", eval_type(builder))],
        "h_allocdep_call",
        False,
        "lebinding",
    )
    target_mb.dependency_type(
        builder,
        x,
        "lddep",
        "llvm data dependency",
        [
            ("name", string_type(builder)),
            ("elem", eval_type(builder)),
            ("values", builder.list_type(int_type(builder))),
        ],
        "h_datadep_call",
        False,
        "lebinding",
    )
    target_mb.dependency_type(
        builder,
        x,
        "lcdep",
        "llvm text dependency",
        [("name", string_type(builder)), ("text", string_type(builder))],
        "h_cstrdep_call",
        False,
        "lebinding",
    )
    _fnptr_dep_fns(builder, x)
    target_mb.dependency_type(
        builder,
        x,
        "lpdep",
        "llvm function pointer data dependency",
        [
            ("name", string_type(builder)),
            ("elem", eval_type(builder)),
            ("keys", builder.list_type(object_type(builder, "lfkey"))),
        ],
        "h_fnptrdep_call",
        False,
        "lebinding",
    )
    # The range constructor as a callable type: its function value makes the range of its argument.
    define_interface(builder, x, "lrng_m", builder.entry("elem", eval_type(builder)))
    define_object(
        builder, x, "lrng", "llvm range constructor", builder.record(builder.entry("elem", eval_type(builder)))
    )
    x.append(
        builder.implement_interface(
            builder.use("lrng"), object_type(builder, "lrng_m"), builder.entry("elem", inner_field(builder, "elem"))
        )
    )
    self_type(
        builder,
        x,
        "lrng",
        builder.concatenate(
            builder.string("range("),
            interface_call_no_argument(builder, eval_type(builder), "desc", inner_field(builder, "elem")),
            builder.string(") constructor"),
        ),
        builder.aspect_dispatch(aspect_id(builder, "function"), aspect_id(builder, "bind")),
        target_mb.no_cast_from(builder),
        target_mb.cast_from_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "lrng_m"),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "elem"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "lrng_m", "elem"),
                    ),
                )
            ),
        ),
    )
    x.append(
        builder.implement_interface(
            builder.use("lrng"),
            aspect_interface(builder, "function"),
            builder.entry(
                "call",
                body(
                    builder,
                    builder.return_(
                        host_call_record(
                            builder,
                            "h_range_call",
                            builder.entry("xx", xx(builder)),
                            builder.entry("loc", loc(builder)),
                            builder.entry("elem", inner_field(builder, "elem")),
                            builder.entry("cv", argument(builder, "argument")),
                        )
                    ),
                ),
            ),
            builder.entry("exception_type", builder.option_type_lowered_none()),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("lrng"),
            builder.module_builder.eval_aspect_bind(),
            builder.entry("bind", target_mb.bind_empty(builder, "lebinding")),
        )
    )
    function_implementation(
        builder,
        x,
        "c_range",
        body(
            builder,
            builder.return_(
                target_mb.lower_wrapper(builder, construct(builder, "lrng", builder.entry("elem", builder.use("arg"))))
            ),
        ),
    )
    # `func_dep` and `func_dep_strict` (the function defined strict, see `lmod.func_at`).
    for name, strict in [("c_func_dep", False), ("c_func_dep_strict", True)]:
        _fn_def(
            builder,
            x,
            name,
            builder.record(
                builder.entry("name", string_type(builder)),
                builder.entry("params", builder.list_type(string_type(builder))),
                builder.entry("ty", eval_type(builder)),
                builder.entry("body", builder.module_builder.types_expr()),
                builder.entry("sip", object_type(builder, "lcell")),
                builder.entry("fails", object_type(builder, "lfails")),
            ),
            builder.module_builder.eval_value(),
        )
        function_implementation(
            builder,
            x,
            name,
            body(
                builder,
                builder.let("fid", target_mb.fresh_unique(builder)),
                builder.let(
                    "cell", target_mb.cell_new(builder, "lcell", builder.use("fid"), argument(builder, "name"))
                ),
                *tm.dependency_compile(
                    builder,
                    _DEP,
                    lambda f_: {
                        "id": builder.use("fid"),
                        "name": argument(builder, "name"),
                        "params": argument(builder, "params"),
                        "ty": argument(builder, "ty"),
                        "body": argument(builder, "body"),
                        "strict": builder.boolean(strict),
                        "cell": builder.use("cell"),
                        "sip": argument(builder, "sip"),
                    }[f_],
                    lambda errs: builder.sequence(
                        builder.call_method(builder.use("cell"), "set_errs", errs),
                        builder.call_method(argument(builder, "fails"), "add", builder.use("cell")),
                        builder.sequence(),
                    ),
                ),
                builder.return_(
                    target_mb.lower_wrapper(
                        builder,
                        construct(
                            builder,
                            "lfdep",
                            builder.entry("id", builder.use("fid")),
                            builder.entry("name", argument(builder, "name")),
                            builder.entry(
                                "sym", target_mb.symbol_of(builder, argument(builder, "name"), builder.use("fid"))
                            ),
                            builder.entry("params", argument(builder, "params")),
                            builder.entry("ty", argument(builder, "ty")),
                            builder.entry("strict", builder.boolean(strict)),
                            builder.entry("cell", builder.use("cell")),
                            builder.entry("sip", argument(builder, "sip")),
                            builder.entry("fails", argument(builder, "fails")),
                        ),
                    )
                ),
            ),
        )
    # `func_declare{name, params, ty}` makes the dependency without its body, so bodies can refer to it (self and
    # mutual recursion); `func_impl{dep, body}` gives it its body, once, compiled then, and yields the completed
    # dependency.
    target_mb.dependency_declare_implementation(
        builder,
        x,
        "lfdep",
        "llvm",
        declare_fields=(
            builder.entry("sym", target_mb.symbol_of(builder, argument(builder, "name"), builder.use("__fid"))),
            builder.entry("strict", builder.boolean(False)),
            builder.entry(
                "cell", target_mb.cell_new(builder, "lcell", builder.use("__fid"), argument(builder, "name"))
            ),
            builder.entry("sip", argument(builder, "sip")),
            builder.entry("fails", argument(builder, "fails")),
        ),
        compile_body=lambda builder, field: tm.dependency_compile(
            builder,
            _DEP,
            field,
            lambda errs: builder.sequence(
                builder.call_method(field("cell"), "set_errs", errs),
                builder.call_method(field("fails"), "add", field("cell")),
                builder.sequence(),
            ),
        ),
        declare_args=(("sip", object_type(builder, "lcell")), ("fails", object_type(builder, "lfails"))),
    )
    _fn_def(
        builder,
        x,
        "c_data_dep",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("elem", eval_type(builder)),
            builder.entry("values", builder.list_type(int_type(builder))),
        ),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        x,
        "c_data_dep",
        body(
            builder,
            builder.return_(
                target_mb.lower_wrapper(
                    builder,
                    construct(
                        builder,
                        "lddep",
                        builder.entry("id", target_mb.fresh_unique(builder)),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("elem", argument(builder, "elem")),
                        builder.entry("values", argument(builder, "values")),
                    ),
                )
            ),
        ),
    )
    _fn_def(
        builder,
        x,
        "c_fnptr_dep_keys",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("elem", eval_type(builder)),
            builder.entry("keys", builder.list_type(object_type(builder, "lfkey"))),
        ),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        x,
        "c_fnptr_dep_keys",
        body(
            builder,
            builder.return_(
                target_mb.lower_wrapper(
                    builder,
                    construct(
                        builder,
                        "lpdep",
                        builder.entry("id", target_mb.fresh_unique(builder)),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("elem", argument(builder, "elem")),
                        builder.entry("keys", argument(builder, "keys")),
                    ),
                )
            ),
        ),
    )
    _fn_def(
        builder,
        x,
        "c_cstr_dep",
        builder.record(builder.entry("name", string_type(builder)), builder.entry("text", string_type(builder))),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        x,
        "c_cstr_dep",
        body(
            builder,
            builder.return_(
                target_mb.lower_wrapper(
                    builder,
                    construct(
                        builder,
                        "lcdep",
                        builder.entry("id", target_mb.fresh_unique(builder)),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("text", argument(builder, "text")),
                    ),
                )
            ),
        ),
    )
    _fn_def(
        builder,
        x,
        "c_alloc_dep",
        builder.record(builder.entry("name", string_type(builder)), builder.entry("ty", eval_type(builder))),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        x,
        "c_alloc_dep",
        body(
            builder,
            builder.return_(
                target_mb.lower_wrapper(
                    builder,
                    construct(
                        builder,
                        "ladep",
                        builder.entry("id", target_mb.fresh_unique(builder)),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("ty", argument(builder, "ty")),
                    ),
                )
            ),
        ),
    )
    accessor(builder, x, "lval", "ty", eval_type(builder))
    accessor(builder, x, "lval", "source", object_type(builder, "lsrc_u"))
    method(
        builder,
        x,
        "lval",
        "ref",
        builder.tuple(),
        string_type(builder),
        builder.match_of(
            inner_field(builder, "source"),
            "s",
            None,
            builder.entry("ssa", builder.use("s")),
            builder.entry(
                "mem", builder.module_builder.panic(builder.string("llvm: value in memory used as an operand"))
            ),
            builder.entry("comps", builder.module_builder.panic(builder.string("llvm: composite not materialized"))),
            builder.entry(
                "slot",
                builder.module_builder.panic(
                    builder.string("llvm: a composite part read before its binding adopts its slot")
                ),
            ),
        ),
    )
    method(
        builder,
        x,
        "lval",
        "mem",
        builder.tuple(),
        string_type(builder),
        builder.match_of(
            inner_field(builder, "source"),
            "s",
            None,
            builder.entry("mem", builder.use("s")),
            builder.entry("ssa", builder.module_builder.panic(builder.string("llvm: register value has no address"))),
            builder.entry("comps", builder.module_builder.panic(builder.string("llvm: composite not materialized"))),
            builder.entry(
                "slot",
                builder.module_builder.panic(
                    builder.string("llvm: a composite part read before its binding adopts its slot")
                ),
            ),
        ),
    )
    method(
        builder,
        x,
        "lval",
        "is_mem",
        builder.tuple(),
        builder.module_builder.types_int(),
        builder.match_of(
            inner_field(builder, "source"),
            "s",
            None,
            builder.entry("mem", builder.int_of(1)),
            builder.entry("ssa", builder.int_of(0)),
            builder.entry("comps", builder.int_of(0)),
            builder.entry("slot", builder.int_of(0)),
        ),
    )
    x.append(
        builder.implement_interface(
            builder.use("lval"),
            builder.module_builder.eval_value(),
            builder.entry("type", inner_field(builder, "ty")),
            builder.entry("artifact_exporter", tm.artifact_exporter_implementation(builder, "lval")),
        )
    )
    accessor(builder, x, "lfield", "key", builder.module_builder.types_constkey())
    accessor(builder, x, "lfield", "ty", eval_type(builder))
    accessor(builder, x, "ltail", "views", builder.list_type(object_type(builder, "lfield")))
    accessor(builder, x, "ltail", "next", builder.module_builder.types_constkey())
    accessor(builder, x, "ltail", "after", builder.module_builder.types_constkey())
    accessor(builder, x, "ltail", "len", builder.list_type(builder.module_builder.types_constkey()))
    accessor(builder, x, "ltail", "align", int_type(builder))
    accessor(builder, x, "ltarget", "mod", _lmod_t(builder))
    accessor(builder, x, "lirctx", "xx", xx_type(builder))
    accessor(builder, x, "lirctx", "mod", _lmod_opt_t(builder))
    accessor(builder, x, "linst", "k", object_type(builder, "linst_u"))
    accessor(builder, x, "linst", "loc", _loc_opt_t(builder))
    accessor(builder, x, "lmod", "id", target_mb.unique_type(builder))
    accessor(builder, x, "lmod", "structs", builder.list_type(eval_type(builder)))
    accessor(builder, x, "lmod", "globals", builder.list_type(object_type(builder, "lglobal")))
    accessor(builder, x, "lmod", "constants", builder.list_type(object_type(builder, "lglobal")))
    accessor(builder, x, "lmod", "funcs", builder.list_type(object_type(builder, "lfunc")))
    accessor(builder, x, "lmod", "uses", builder.list_type(object_type(builder, "ldepuse")))
    accessor(builder, x, "lmod", "sip_cell", object_type(builder, "lcell"))
    target_mb.use_cell_method(builder, x, "lmod", "lcell", "ldepuse")
    accessor(builder, x, "lmod", "exc_slots", builder.map_type(string_type(builder), string_type(builder)))
    accessor(builder, x, "lmod", "exit_slots", builder.map_type(string_type(builder), string_type(builder)))
    accessor(builder, x, "lmod", "suspends", builder.map_type(string_type(builder), code_type(builder)))
    accessor(builder, x, "lmod", "strict", bool_type(builder))
    for vo in ["lfield", "lglobal", "lalloca", "llabel", "linst", "lmod"]:
        marker_type(builder, x, vo, vo, vo + "_m", builder.aspect_dispatch(lower_use(builder, vo + "_m_id")))
        x.append(builder.implement_interface(builder.use(vo), object_type(builder, vo + "_m")))
    accessor(builder, x, "lglobal", "name", string_type(builder))
    accessor(builder, x, "lglobal", "ty", eval_type(builder))
    accessor(builder, x, "lglobal", "init", string_type(builder))
    accessor(builder, x, "lalloca", "name", string_type(builder))
    accessor(builder, x, "lalloca", "ty", eval_type(builder))
    accessor(builder, x, "llabel", "key", builder.types_jump_key())
    accessor(builder, x, "llabel", "name", string_type(builder))
    method(builder, x, "lmod", "xx", builder.tuple(), builder.types_expr_context(), inner_field(builder, "xx", "value"))
    x.append(
        builder.method_implementation(
            builder.use("lmod"),
            "set_xx",
            builder.types_expr_context(),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.module_builder.set(
                    inner_field(builder, "xx"), builder.option_some(builder.types_expr_context(), builder.use("arg"))
                )
            ),
        )
    )
    method(
        builder,
        x,
        "lmod",
        "fresh_n",
        builder.tuple(),
        builder.module_builder.types_int(),
        builder.sequence(
            builder.let("n", inner_field(builder, "n")),
            builder.increment(inner_field(builder, "n")),
            builder.return_(builder.use("n")),
        ),
    )
    method(
        builder,
        x,
        "lmod",
        "fresh",
        builder.tuple(),
        string_type(builder),
        builder.concatenate(
            builder.string("%t"), to_string(builder, builder.call_method(outer(builder), "fresh_n", builder.tuple()))
        ),
    )
    method(
        builder,
        x,
        "lmod",
        "fresh_label",
        builder.tuple(),
        string_type(builder),
        builder.concatenate(
            builder.string("L"), to_string(builder, builder.call_method(outer(builder), "fresh_n", builder.tuple()))
        ),
    )
    method(
        builder,
        x,
        "lmod",
        "slot",
        eval_type(builder),
        string_type(builder),
        builder.sequence(
            builder.let(
                "name",
                builder.concatenate(
                    builder.string("%s"),
                    to_string(builder, builder.call_method(outer(builder), "fresh_n", builder.tuple())),
                ),
            ),
            push(
                builder,
                inner_field(builder, "slots"),
                construct(
                    builder,
                    "lalloca",
                    builder.entry("name", builder.use("name")),
                    builder.entry("ty", builder.use("arg")),
                ),
            ),
            builder.return_(builder.use("name")),
        ),
    )
    method(
        builder,
        x,
        "lmod",
        "label_of",
        builder.types_jump_key(),
        string_type(builder),
        builder.sequence(
            builder.let(
                "st",
                builder.record(
                    builder.entry("name", builder.string_constant("")), builder.entry("hit", bool_false(builder))
                ),
            ),
            builder.foreach(
                inner_field(builder, "labels"),
                "l0",
                builder.sequence(
                    builder.let("l", builder.use("l0")),
                    builder.if_only(
                        builder.equal(
                            builder.call_method(builder.use("l"), "key", builder.tuple()), builder.use("arg")
                        ),
                        builder.sequence(
                            builder.module_builder.set(
                                builder.field(builder.use("st"), "name"),
                                builder.call_method(builder.use("l"), "name", builder.tuple()),
                            ),
                            builder.module_builder.set(builder.field(builder.use("st"), "hit"), builder.boolean(True)),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("st"), "hit")),
                builder.sequence(
                    builder.module_builder.set(
                        builder.field(builder.use("st"), "name"),
                        builder.call_method(outer(builder), "fresh_label", builder.tuple()),
                    ),
                    push(
                        builder,
                        inner_field(builder, "labels"),
                        construct(
                            builder,
                            "llabel",
                            builder.entry("key", builder.use("arg")),
                            builder.entry("name", builder.field(builder.use("st"), "name")),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.field(builder.use("st"), "name")),
        ),
    )
    method(
        builder,
        x,
        "lmod",
        "ir",
        eval_type(builder),
        string_type(builder),
        _ir_fn(
            builder,
            inner_field(builder, "xx", "value"),
            builder.option_some(lowered_object_type(builder, "lmod"), outer(builder)),
            builder.use("arg"),
        ),
    )
    method(
        builder,
        x,
        "lmod",
        "use_struct",
        eval_type(builder),
        string_type(builder),
        builder.sequence(
            builder.let(
                "name", aspect_call(builder, inner_field(builder, "xx", "value"), builder.use("arg"), "lstruct", "name")
            ),
            builder.let("st", builder.record(builder.entry("hit", bool_false(builder)))),
            builder.foreach(
                inner_field(builder, "structs"),
                "s",
                builder.if_only(
                    builder.equal(
                        aspect_call(builder, inner_field(builder, "xx", "value"), builder.use("s"), "lstruct", "name"),
                        builder.use("name"),
                    ),
                    builder.module_builder.set(builder.field(builder.use("st"), "hit"), builder.boolean(True)),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("st"), "hit")),
                builder.sequence(
                    push(builder, inner_field(builder, "structs"), builder.use("arg")),
                    builder.let("parts", builder.list_new(string_type(builder))),
                    builder.foreach(
                        aspect_call(
                            builder, inner_field(builder, "xx", "value"), builder.use("arg"), "lstruct", "fields"
                        ),
                        "f0",
                        push(
                            builder,
                            builder.use("parts"),
                            _ir_of(builder, builder.call_method(builder.use("f0"), "ty", builder.tuple())),
                        ),
                    ),
                    push(
                        builder,
                        inner_field(builder, "struct_lines"),
                        builder.concatenate(
                            builder.string("%"),
                            builder.use("name"),
                            builder.string(" = type { "),
                            builder.join(builder.use("parts"), ", "),
                            builder.string(" }"),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.concatenate(builder.string("%"), builder.use("name"))),
        ),
    )
    method(
        builder,
        x,
        "lmod",
        "typed",
        _lval_t(builder),
        string_type(builder),
        builder.concatenate(
            _ir_of(builder, _lv_ty(builder, builder.use("arg"))),
            builder.string(" "),
            _lv_ref(builder, builder.use("arg")),
        ),
    )
    method(
        builder,
        x,
        "lmod",
        "params_ir",
        eval_type(builder),
        string_type(builder),
        host_call_record(
            builder,
            "h_params_ir",
            builder.entry("xx", inner_field(builder, "xx", "value")),
            builder.entry("mod", builder.option_some(lowered_object_type(builder, "lmod"), outer(builder))),
            builder.entry("ty", builder.use("arg")),
        ),
    )
    method(
        builder,
        x,
        "lmod",
        "callsig",
        eval_type(builder),
        string_type(builder),
        builder.sequence(
            builder.return_(
                builder.if_else(
                    lowered_interface_call_no_argument(
                        builder,
                        "lfn",
                        "varargs",
                        aspect_of(builder, inner_field(builder, "xx", "value"), builder.use("arg"), "lfn"),
                    ),
                    _ir_of(builder, builder.use("arg")),
                    _ir_of(builder, exc.abi_of(builder, inner_field(builder, "xx", "value"), builder.use("arg"))),
                )
            )
        ),
    )
    method(
        builder,
        x,
        "lmod",
        "render_insts",
        builder.list_type(object_type(builder, "linst")),
        _rendered_t(builder),
        builder.sequence(
            *_rendered_lets(builder),
            count_let(builder, "ii"),
            builder.let(
                "st",
                builder.record(
                    builder.entry("open", tm.bool_true(builder)),
                    builder.entry("pend", builder.option_none(string_type(builder))),
                ),
            ),
            builder.let("refs", builder.map_new(string_type(builder), builder.module_builder.types_int_box())),
            builder.foreach(
                builder.use("arg"),
                "r0",
                builder.match_of(
                    builder.call_method(builder.use("r0"), "k", builder.tuple()),
                    "p",
                    builder.sequence(),
                    builder.entry(
                        "label",
                        builder.call_method(
                            builder.use("refs"),
                            "put",
                            builder.tuple(parameter_field(builder, "name"), number(builder, 0)),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                builder.use("arg"),
                "r1",
                builder.match_of(
                    builder.call_method(builder.use("r1"), "k", builder.tuple()),
                    "p",
                    builder.sequence(),
                    builder.entry("br", _count_ref(builder, parameter_field(builder, "name"))),
                    builder.entry(
                        "condbr",
                        builder.sequence(
                            _count_ref(builder, parameter_field(builder, "t")),
                            _count_ref(builder, parameter_field(builder, "f")),
                        ),
                    ),
                    builder.entry(
                        "switch",
                        builder.sequence(
                            _count_ref(builder, parameter_field(builder, "default")),
                            builder.foreach(
                                parameter_field(builder, "cases"),
                                "sc",
                                _count_ref(builder, builder.field(builder.use("sc"), "label")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                builder.use("arg"),
                "i0",
                builder.sequence(
                    builder.let("k", builder.call_method(builder.use("i0"), "k", builder.tuple())),
                    builder.if_only(
                        builder.equal(
                            builder.match_of(
                                builder.use("k"), "q", builder.int_of(0), builder.entry("label", builder.int_of(1))
                            ),
                            number(builder, 0),
                        ),
                        _flush_pend(builder),
                    ),
                    builder.match_of(
                        builder.use("k"),
                        "p",
                        None,
                        builder.entry("meta", builder.sequence()),
                        builder.entry(
                            "label",
                            builder.sequence(
                                builder.if_only(
                                    builder.field(builder.use("st"), "open"),
                                    _emit_bare(
                                        builder,
                                        builder.concatenate(
                                            builder.string("  br label %"), parameter_field(builder, "name")
                                        ),
                                    ),
                                ),
                                builder.if_else(
                                    and_bool(
                                        builder,
                                        and_bool(
                                            builder,
                                            builder.field(builder.field(builder.use("st"), "pend"), "is_some"),
                                            builder.equal(
                                                builder.field(builder.field(builder.use("st"), "pend"), "value"),
                                                parameter_field(builder, "name"),
                                            ),
                                        ),
                                        builder.equal(
                                            builder.module_builder.as_(
                                                builder.call_method(
                                                    builder.use("refs"), "get", parameter_field(builder, "name")
                                                ),
                                                builder.module_builder.types_int(),
                                            ),
                                            number(builder, 1),
                                        ),
                                    ),
                                    builder.module_builder.set(
                                        builder.field(builder.use("st"), "pend"),
                                        builder.option_none(string_type(builder)),
                                    ),
                                    builder.sequence(
                                        _flush_pend(builder),
                                        _emit_bare(
                                            builder,
                                            builder.concatenate(parameter_field(builder, "name"), builder.string(":")),
                                        ),
                                    ),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("st"), "open"), builder.boolean(True)
                                ),
                            ),
                        ),
                        builder.entry(
                            "br",
                            builder.sequence(
                                builder.module_builder.set(
                                    builder.field(builder.use("st"), "pend"),
                                    builder.option_some(string_type(builder), parameter_field(builder, "name")),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("st"), "open"), builder.boolean(False)
                                ),
                            ),
                        ),
                        builder.entry(
                            "condbr",
                            _render_terminator(
                                builder,
                                builder.string("  br i1 "),
                                _lv_ref(builder, parameter_field(builder, "cond")),
                                builder.string(", label %"),
                                parameter_field(builder, "t"),
                                builder.string(", label %"),
                                parameter_field(builder, "f"),
                            ),
                        ),
                        builder.entry(
                            "switch",
                            builder.sequence(
                                builder.let("sty", _ir_of(builder, _lv_ty(builder, parameter_field(builder, "val")))),
                                builder.let("cl", builder.list_new(string_type(builder))),
                                builder.foreach(
                                    parameter_field(builder, "cases"),
                                    "sc",
                                    push(
                                        builder,
                                        builder.use("cl"),
                                        builder.concatenate(
                                            builder.use("sty"),
                                            builder.string(" "),
                                            builder.field(builder.use("sc"), "n"),
                                            builder.string(", label %"),
                                            builder.field(builder.use("sc"), "label"),
                                        ),
                                    ),
                                ),
                                _render_terminator(
                                    builder,
                                    builder.string("  switch "),
                                    builder.use("sty"),
                                    builder.string(" "),
                                    _lv_ref(builder, parameter_field(builder, "val")),
                                    builder.string(", label %"),
                                    parameter_field(builder, "default"),
                                    builder.string(" [ "),
                                    builder.join(builder.use("cl"), " "),
                                    builder.string(" ]"),
                                ),
                            ),
                        ),
                        builder.entry(
                            "binop",
                            _render_arm(
                                builder,
                                builder.string("  "),
                                _lv_ref(builder, parameter_field(builder, "res")),
                                builder.string(" = "),
                                parameter_field(builder, "op"),
                                builder.string(" "),
                                _ir_of(builder, _lv_ty(builder, parameter_field(builder, "a"))),
                                builder.string(" "),
                                _lv_ref(builder, parameter_field(builder, "a")),
                                builder.string(", "),
                                _lv_ref(builder, parameter_field(builder, "b")),
                            ),
                        ),
                        builder.entry(
                            "cmp",
                            _render_arm(
                                builder,
                                builder.string("  "),
                                _lv_ref(builder, parameter_field(builder, "res")),
                                builder.string(" = "),
                                parameter_field(builder, "op"),
                                builder.string(" "),
                                _ir_of(builder, _lv_ty(builder, parameter_field(builder, "a"))),
                                builder.string(" "),
                                _lv_ref(builder, parameter_field(builder, "a")),
                                builder.string(", "),
                                _lv_ref(builder, parameter_field(builder, "b")),
                            ),
                        ),
                        builder.entry(
                            "unop",
                            _render_arm(
                                builder,
                                builder.string("  "),
                                _lv_ref(builder, parameter_field(builder, "res")),
                                builder.string(" = "),
                                parameter_field(builder, "op"),
                                builder.string(" "),
                                _typed_of(builder, parameter_field(builder, "a")),
                            ),
                        ),
                        builder.entry(
                            "conv",
                            _render_arm(
                                builder,
                                builder.string("  "),
                                _lv_ref(builder, parameter_field(builder, "res")),
                                builder.string(" = "),
                                parameter_field(builder, "op"),
                                builder.string(" "),
                                _typed_of(builder, parameter_field(builder, "a")),
                                builder.string(" to "),
                                _ir_of(builder, parameter_field(builder, "to")),
                            ),
                        ),
                        builder.entry(
                            "load",
                            _render_arm(
                                builder,
                                builder.string("  "),
                                _lv_ref(builder, parameter_field(builder, "res")),
                                builder.string(" = load "),
                                _ir_of(builder, _lv_ty(builder, parameter_field(builder, "res"))),
                                builder.string(", ptr "),
                                parameter_field(builder, "ptr"),
                            ),
                        ),
                        builder.entry(
                            "store",
                            _render_arm(
                                builder,
                                builder.string("  store "),
                                _typed_of(builder, parameter_field(builder, "val")),
                                builder.string(", ptr "),
                                parameter_field(builder, "ptr"),
                            ),
                        ),
                        builder.entry(
                            "gep",
                            builder.sequence(
                                builder.let("parts", builder.list_new(string_type(builder))),
                                builder.foreach(
                                    parameter_field(builder, "idx"),
                                    "ix",
                                    push(builder, builder.use("parts"), _typed_of(builder, builder.use("ix"))),
                                ),
                                _render_arm(
                                    builder,
                                    builder.string("  "),
                                    _lv_ref(builder, parameter_field(builder, "res")),
                                    builder.string(" = getelementptr inbounds "),
                                    _ir_of(builder, parameter_field(builder, "base")),
                                    builder.string(", ptr "),
                                    parameter_field(builder, "ptr"),
                                    builder.string(", "),
                                    builder.join(builder.use("parts"), ", "),
                                ),
                            ),
                        ),
                        builder.entry(
                            "insv",
                            _render_arm(
                                builder,
                                builder.string("  "),
                                _lv_ref(builder, parameter_field(builder, "res")),
                                builder.string(" = insertvalue "),
                                builder.if_else(
                                    builder.field(parameter_field(builder, "agg"), "is_some"),
                                    _typed_of(builder, builder.field(parameter_field(builder, "agg"), "value")),
                                    builder.concatenate(
                                        _ir_of(builder, parameter_field(builder, "ty")), builder.string(" undef")
                                    ),
                                ),
                                builder.string(", "),
                                _typed_of(builder, parameter_field(builder, "val")),
                                builder.string(", "),
                                to_string(builder, parameter_field(builder, "idx")),
                            ),
                        ),
                        builder.entry(
                            "extv",
                            _render_arm(
                                builder,
                                builder.string("  "),
                                _lv_ref(builder, parameter_field(builder, "res")),
                                builder.string(" = extractvalue "),
                                _typed_of(builder, parameter_field(builder, "agg")),
                                builder.string(", "),
                                to_string(builder, parameter_field(builder, "idx")),
                            ),
                        ),
                        builder.entry(
                            "call",
                            builder.sequence(
                                builder.let("parts", builder.list_new(string_type(builder))),
                                builder.foreach(
                                    parameter_field(builder, "args"),
                                    "ax",
                                    push(builder, builder.use("parts"), _typed_of(builder, builder.use("ax"))),
                                ),
                                _render_arm(
                                    builder,
                                    builder.string("  "),
                                    builder.if_else(
                                        builder.field(parameter_field(builder, "res"), "is_some"),
                                        builder.concatenate(
                                            _lv_ref(builder, builder.field(parameter_field(builder, "res"), "value")),
                                            builder.string(" = "),
                                        ),
                                        builder.string_constant(""),
                                    ),
                                    builder.string("call "),
                                    builder.call_method(
                                        outer(builder), "callsig", _lv_ty(builder, parameter_field(builder, "fn"))
                                    ),
                                    builder.string(" "),
                                    _lv_ref(builder, parameter_field(builder, "fn")),
                                    builder.string("("),
                                    builder.join(builder.use("parts"), ", "),
                                    builder.string(")"),
                                    _strictfp(builder),
                                ),
                            ),
                        ),
                        builder.entry(
                            "ret",
                            _render_terminator(
                                builder,
                                builder.string("  ret "),
                                builder.if_else(
                                    builder.field(parameter_field(builder, "val"), "is_some"),
                                    _typed_of(builder, builder.field(parameter_field(builder, "val"), "value")),
                                    builder.string_constant("void"),
                                ),
                            ),
                        ),
                        builder.entry(
                            "fpc",
                            builder.sequence(
                                builder.let("parts", builder.list_new(string_type(builder))),
                                builder.foreach(
                                    parameter_field(builder, "args"),
                                    "ax",
                                    push(builder, builder.use("parts"), _typed_of(builder, builder.use("ax"))),
                                ),
                                builder.foreach(
                                    parameter_field(builder, "meta"),
                                    "mx",
                                    push(
                                        builder,
                                        builder.use("parts"),
                                        builder.concatenate(builder.string("metadata "), builder.use("mx")),
                                    ),
                                ),
                                _render_arm(
                                    builder,
                                    builder.string("  "),
                                    _lv_ref(builder, parameter_field(builder, "res")),
                                    builder.string(" = call "),
                                    _ir_of(builder, parameter_field(builder, "ret")),
                                    builder.string(" @llvm.experimental.constrained."),
                                    parameter_field(builder, "name"),
                                    builder.string("("),
                                    builder.join(builder.use("parts"), ", "),
                                    builder.string(") strictfp"),
                                ),
                            ),
                        ),
                        builder.entry(
                            "asm",
                            builder.sequence(
                                builder.let("parts", builder.list_new(string_type(builder))),
                                builder.let("ai", builder.record(builder.entry("i", builder.int_of(0)))),
                                builder.foreach(
                                    parameter_field(builder, "args"),
                                    "ax",
                                    builder.sequence(
                                        builder.let("ind", builder.record(builder.entry("v", bool_false(builder)))),
                                        builder.foreach(
                                            parameter_field(builder, "indirect"),
                                            "ix",
                                            builder.if_only(
                                                builder.equal(builder.use("ix"), builder.field(builder.use("ai"), "i")),
                                                builder.module_builder.set(
                                                    builder.field(builder.use("ind"), "v"), builder.boolean(True)
                                                ),
                                            ),
                                        ),
                                        push(
                                            builder,
                                            builder.use("parts"),
                                            builder.if_else(
                                                builder.field(builder.use("ind"), "v"),
                                                builder.concatenate(
                                                    builder.string("ptr elementtype("),
                                                    _ir_of(
                                                        builder,
                                                        aspect_call(
                                                            builder,
                                                            inner_field(builder, "xx", "value"),
                                                            _lv_ty(builder, builder.use("ax")),
                                                            "lptr",
                                                            "pointee",
                                                        ),
                                                    ),
                                                    builder.string(") "),
                                                    _lv_ref(builder, builder.use("ax")),
                                                ),
                                                _typed_of(builder, builder.use("ax")),
                                            ),
                                        ),
                                        builder.increment(builder.field(builder.use("ai"), "i")),
                                    ),
                                ),
                                _render_arm(
                                    builder,
                                    builder.string("  "),
                                    builder.if_else(
                                        builder.field(parameter_field(builder, "res"), "is_some"),
                                        builder.concatenate(
                                            _lv_ref(builder, builder.field(parameter_field(builder, "res"), "value")),
                                            builder.string(" = "),
                                        ),
                                        builder.string_constant(""),
                                    ),
                                    builder.string("call "),
                                    _ir_of(builder, parameter_field(builder, "ret")),
                                    builder.string(" "),
                                    parameter_field(builder, "callee"),
                                    builder.string("("),
                                    builder.join(builder.use("parts"), ", "),
                                    builder.string(")"),
                                    _strictfp(builder),
                                ),
                            ),
                        ),
                        builder.entry(
                            "trap",
                            builder.sequence(
                                _emit_at(
                                    builder,
                                    builder.concatenate(builder.string("  call void @llvm.trap()"), _strictfp(builder)),
                                ),
                                _render_terminator(builder, builder.string("  unreachable")),
                            ),
                        ),
                        builder.entry(
                            "suspend",
                            builder.module_builder.panic(builder.string("llvm: a suspension survived to rendering")),
                        ),
                        builder.entry(
                            "throw", builder.module_builder.panic(builder.string("llvm: a throw survived to rendering"))
                        ),
                        builder.entry(
                            "excheck",
                            builder.module_builder.panic(
                                builder.string("llvm: an exception check survived to rendering")
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("ii"), "v")),
                ),
            ),
            _flush_pend(builder),
            builder.if_only(
                builder.field(builder.use("st"), "open"),
                builder.module_builder.panic(builder.string("llvm: function body does not end in a terminator")),
            ),
            _run_flush(builder),
            builder.return_(_rendered_rec(builder)),
        ),
    )
    _lmod_render(builder, x)
    _lmod_dbg(builder, x)
    x.append(_lmod_meta_method(builder))
    # `mint(hint)`: a symbol unique in this builder and across every compile: `<hint>.<this builder's identity>.<n>`
    # (the hint only makes the output readable).
    method(
        builder,
        x,
        "lmod",
        "mint",
        string_type(builder),
        string_type(builder),
        builder.concatenate(
            target_mb.symbol_of(builder, builder.use("arg"), inner_field(builder, "id")),
            builder.string("."),
            to_string(builder, builder.call_method(outer(builder), "fresh_n", builder.tuple())),
        ),
    )
    # `needs()`: this builder's items as a unit's needs (the same lists).
    method(
        builder,
        x,
        "lmod",
        "needs",
        builder.tuple(),
        object_type(builder, "lneeds"),
        construct(
            builder,
            "lneeds",
            builder.entry("id", inner_field(builder, "id")),
            builder.entry("structs", inner_field(builder, "structs")),
            builder.entry("globals", inner_field(builder, "globals")),
            builder.entry("constants", inner_field(builder, "constants")),
            builder.entry("meta", inner_field(builder, "meta")),
            builder.entry("funcs", inner_field(builder, "funcs")),
            builder.entry("uses", inner_field(builder, "uses")),
        ),
    )
    target_mb.builder_child(
        builder, x, "lmod", lambda id_: _mod_new_stmts(builder, id_, inner_field(builder, "sip_cell"))
    )
    # A zeroed global a dependency defines (named by its identity; once per builder, the assembler merges by name).
    method(
        builder,
        x,
        "lmod",
        "alloc_once",
        builder.record(
            builder.entry("id", target_mb.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("ty", eval_type(builder)),
        ),
        string_type(builder),
        builder.call_method(
            outer(builder),
            "global_at",
            builder.record(
                builder.entry("konst", builder.boolean(False)),
                builder.entry(
                    "name",
                    builder.concatenate(
                        builder.string("@"),
                        target_mb.symbol_of(builder, argument(builder, "name"), argument(builder, "id")),
                    ),
                ),
                builder.entry("ty", argument(builder, "ty")),
                builder.entry("init", builder.string("zeroinitializer")),
            ),
        ),
    )
    # A constant global a dependency defines (named by its identity; once per builder).
    method(
        builder,
        x,
        "lmod",
        "const_once",
        builder.record(
            builder.entry("id", target_mb.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("init", string_type(builder)),
        ),
        string_type(builder),
        builder.call_method(
            outer(builder),
            "global_at",
            builder.record(
                builder.entry("konst", builder.boolean(True)),
                builder.entry(
                    "name",
                    builder.concatenate(
                        builder.string("@"),
                        target_mb.symbol_of(builder, argument(builder, "name"), argument(builder, "id")),
                    ),
                ),
                builder.entry("ty", argument(builder, "ty")),
                builder.entry("init", argument(builder, "init")),
            ),
        ),
    )
    # `global_at{konst, name, ty, init}`: the global `name` (a symbol) in this builder's globals or constants, added
    # unless it is there already; the name.
    method(
        builder,
        x,
        "lmod",
        "global_at",
        builder.record(
            builder.entry("konst", bool_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("init", string_type(builder)),
        ),
        string_type(builder),
        builder.sequence(
            builder.let(
                "gs",
                builder.if_else(
                    argument(builder, "konst"), inner_field(builder, "constants"), inner_field(builder, "globals")
                ),
            ),
            builder.let("hit", builder.record(builder.entry("v", bool_false(builder)))),
            builder.foreach(
                builder.use("gs"),
                "g0",
                builder.if_only(
                    builder.equal(
                        builder.call_method(builder.use("g0"), "name", builder.tuple()), argument(builder, "name")
                    ),
                    builder.module_builder.set(builder.field(builder.use("hit"), "v"), builder.boolean(True)),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("hit"), "v")),
                push(
                    builder,
                    builder.use("gs"),
                    construct(
                        builder,
                        "lglobal",
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("ty", argument(builder, "ty")),
                        builder.entry("init", argument(builder, "init")),
                    ),
                ),
            ),
            builder.return_(argument(builder, "name")),
        ),
    )
    method(
        builder,
        x,
        "lmod",
        "add_global",
        builder.record(
            builder.entry("konst", bool_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("init", string_type(builder)),
        ),
        string_type(builder),
        builder.call_method(
            outer(builder),
            "global_at",
            builder.record(
                builder.entry("konst", argument(builder, "konst")),
                builder.entry(
                    "name",
                    builder.concatenate(
                        builder.string("@"), builder.call_method(outer(builder), "mint", argument(builder, "name"))
                    ),
                ),
                builder.entry("ty", argument(builder, "ty")),
                builder.entry("init", argument(builder, "init")),
            ),
        ),
    )
    method(
        builder,
        x,
        "lmod",
        "add_cstr",
        string_type(builder),
        string_type(builder),
        builder.sequence(
            builder.let("bytes", builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg"))),
            builder.let("parts", builder.list_new(string_type(builder))),
            builder.foreach(
                builder.use("bytes"),
                "b",
                push(
                    builder,
                    builder.use("parts"),
                    builder.concatenate(
                        builder.string("i8 "),
                        to_string(
                            builder,
                            builder.module_builder.operator_and(
                                builder.module_builder.as_(builder.use("b"), builder.module_builder.types_int()),
                                number(builder, 255),
                            ),
                        ),
                    ),
                ),
            ),
            push(builder, builder.use("parts"), builder.string("i8 0")),
            builder.let(
                "gname",
                builder.concatenate(
                    builder.string("@"), builder.call_method(outer(builder), "mint", builder.string("str"))
                ),
            ),
            push(
                builder,
                inner_field(builder, "constants"),
                construct(
                    builder,
                    "lglobal",
                    builder.entry("name", builder.use("gname")),
                    builder.entry(
                        "ty",
                        construct(
                            builder,
                            "lt_arr",
                            builder.entry("elem", _int_ty(builder, "u8")),
                            builder.entry(
                                "count",
                                builder.module_builder.operator_add(
                                    builder.field(builder.use("bytes"), "len"), builder.int_of(1)
                                ),
                            ),
                        ),
                    ),
                    builder.entry(
                        "init",
                        builder.concatenate(
                            builder.string("["), builder.join(builder.use("parts"), ", "), builder.string("]")
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("gname")),
        ),
    )
    method(
        builder,
        x,
        "lmod",
        "func",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("params", builder.list_type(string_type(builder))),
            builder.entry("ty", eval_type(builder)),
            builder.entry("body", builder.module_builder.types_expr()),
            builder.entry("public", bool_type(builder)),
            builder.entry("strict", bool_type(builder)),
            builder.entry("attrs", string_type(builder)),
        ),
        eresult_string_type(builder),
        body(
            builder,
            # A public function keeps its name and is exported under it (the name is its interface: the C entry
            # point is the platform layer's); any other function's name is a hint, its symbol minted from the
            # function's identity. The body compiles into a builder of its own; the unit joins this
            # module's.
            builder.let("fid", target_mb.fresh_unique(builder)),
            builder.let(
                "fsym",
                builder.if_else(
                    argument(builder, "public"),
                    argument(builder, "name"),
                    target_mb.symbol_of(builder, argument(builder, "name"), builder.use("fid")),
                ),
            ),
            builder.if_only(
                argument(builder, "public"),
                builder.foreach(
                    inner_field(builder, "funcs"),
                    "u0",
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.call_method(builder.use("u0"), "public", builder.tuple()),
                            builder.equal(
                                builder.call_method(builder.use("u0"), "sym", builder.tuple()), builder.use("fsym")
                            ),
                        ),
                        return_method(
                            builder,
                            builder.eresult_error(
                                string_type(builder),
                                builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body")),
                                builder.concatenate(
                                    builder.string("public function "),
                                    argument(builder, "name"),
                                    builder.string(" is defined twice"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("b", builder.call_method(outer(builder), "child", builder.use("fid"))),
            builder.let(
                "r",
                builder.call_method(
                    builder.use("b"),
                    "func_at",
                    builder.record(
                        builder.entry("sym", builder.use("fsym")),
                        *[
                            builder.entry(f, argument(builder, f))
                            for f in ["name", "params", "ty", "body", "public", "strict", "attrs"]
                        ],
                    ),
                ),
            ),
            builder.foreach(
                builder.call_method(builder.use("b"), "funcs", builder.tuple()),
                "u0",
                push(builder, inner_field(builder, "funcs"), builder.use("u0")),
            ),
            builder.return_(builder.use("r")),
        ),
    )
    # `func_at`: the function defined under the symbol `sym` (minted by `func`, or recorded before the body compiles
    # by a dependency whose body calls it).
    coro.h_defs(builder, x)
    exc.type_defs(builder, x)
    coro.type_defs(builder, x)
    _define_fn_method(builder, x)
    _fn_method(builder, x, False)
    _fn_method(builder, x, True)
    coro.dep_defs(builder, x)
    # `c_sip_dep`: the SipHash function compiled, when this module compiles, into the module's one cell (the
    # module's exported entry points give it to every builder: `new`, `func_dep`, `func_declare`).
    _fn_def(builder, x, "c_sip_dep", builder.tuple(), object_type(builder, "lcell"))
    target_mb.function_module_throws(builder, "c_sip_dep")
    function_implementation(
        builder,
        x,
        "c_sip_dep",
        body(
            builder,
            builder.let(
                "sh_i64", builder.module_builder.as_(_int_ty(builder, "i64"), builder.module_builder.eval_type())
            ),
            builder.let(
                "sh_i32", builder.module_builder.as_(_int_ty(builder, "i32"), builder.module_builder.eval_type())
            ),
            builder.let(
                "cell",
                target_mb.cell_new(
                    builder, "lcell", lower_use(builder, "sip_fn_id"), builder.string(target_mb.SIPHASH_NAME)
                ),
            ),
            *tm.dependency_compile(
                builder,
                _DEP,
                lambda f_: target_mb.siphash_fields(
                    builder, _siphash_t(builder), extra=(("strict", builder.boolean(False)),)
                )[f_],
                lambda errs: builder.module_builder.throw_(errs),
            ),
            builder.return_(builder.use("cell")),
        ),
    )
    # `c_fails_new`: the module's record of failed dependencies, empty (made with the SipHash cell). `c_deps_check`:
    # every recorded dependency's errors thrown at once, none recorded passing.
    _fn_def(builder, x, "c_fails_new", builder.tuple(), object_type(builder, "lfails"))
    function_implementation(
        builder,
        x,
        "c_fails_new",
        body(
            builder,
            builder.return_(
                construct(
                    builder, "lfails", builder.entry("cells", builder.list_new(lowered_object_type(builder, "lcell")))
                )
            ),
        ),
    )
    _fn_def(
        builder,
        x,
        "c_deps_check",
        builder.record(builder.entry("fails", object_type(builder, "lfails"))),
        builder.tuple(),
    )
    target_mb.function_module_throws(builder, "c_deps_check")
    function_implementation(
        builder,
        x,
        "c_deps_check",
        body(
            builder,
            tm.gather_let(builder, "__ec"),
            builder.foreach(
                builder.call_method(argument(builder, "fails"), "cells", builder.tuple()),
                "__c",
                builder.foreach(
                    builder.call_method(builder.use("__c"), "errs", builder.tuple()),
                    "__er",
                    push(builder, builder.use("__ec"), builder.use("__er")),
                ),
            ),
            builder.if_only(
                builder.not_(builder.equal(builder.field(builder.use("__ec"), "len"), builder.int_of(0))),
                builder.module_builder.throw_(builder.use("__ec")),
            ),
            builder.return_(builder.tuple()),
        ),
    )
    # an integer takes whole bytes in memory: an i1 is one
    value_aspects(
        builder,
        x,
        "lt_int",
        builder.module_builder.operator_div(
            builder.module_builder.operator_add(inner_field(builder, "bits"), builder.int_of(7)), builder.int_of(8)
        ),
        _int_hash_body(builder),
        builder.string("0"),
        _lval_new,
    )
    value_aspects(
        builder,
        x,
        "lt_float",
        # the format's storage size (aligned to it) and its zero
        inner_field(builder, "fmt", "size"),
        None,
        _float_lit(
            builder,
            inner_field(builder, "fmt"),
            builder.module_builder.as_(builder.number(0.0), builder.types_double()),
        ),
        _lval_new,
    )
    # a pointer is as wide as the architecture's address-sized integer
    value_aspects(
        builder,
        x,
        "lt_ptr",
        builder.module_builder.operator_div(
            builder.field(lower_use(builder, "arch"), "usize", "bits"), builder.int_of(8)
        ),
        _ptr_hash_body(builder),
        builder.string("null"),
        _lval_new,
    )
    for obj in ["lt_ptr", "lt_int", "lt_float", "lt_arr"]:
        _reference_impl(builder, x, obj)
    self_type(
        builder,
        x,
        "lt_int",
        builder.concatenate(
            builder.if_else(inner_field(builder, "signed"), builder.string_constant("i"), builder.string_constant("u")),
            to_string(builder, inner_field(builder, "bits")),
        ),
        builder.aspect_dispatch(
            lower_use(builder, "ltype_id"),
            aspect_id(builder, "initial_bind"),
            lower_use(builder, "lint_id"),
            aspect_id(builder, "reference"),
            lower_use(builder, "size_id"),
            lower_use(builder, "align_id"),
            lower_use(builder, "zero_id"),
            lower_use(builder, "hash_id"),
            lower_use(builder, "eq_id"),
            operator_id(builder, "add"),
            operator_id(builder, "sub"),
            operator_id(builder, "mul"),
            operator_id(builder, "div"),
            operator_id(builder, "mod"),
            operator_id(builder, "and"),
            operator_id(builder, "or"),
            operator_id(builder, "xor"),
            operator_id(builder, "shl"),
            operator_id(builder, "shr"),
            operator_id(builder, "ushr"),
            operator_id(builder, "eq"),
            operator_id(builder, "ne"),
            operator_id(builder, "lt"),
            operator_id(builder, "le"),
            operator_id(builder, "gt"),
            operator_id(builder, "ge"),
            operator_id(builder, "neg"),
            operator_id(builder, "bit_not"),
            aspect_id(builder, "bind"),
            aspect_id(builder, "set"),
            aspect_id(builder, "field"),
        ),
        body(builder, builder.return_(tm.int_can_cast_from(builder, "lint", "ltype"))),
        body(
            builder,
            builder.let("st", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("st")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            *tm.int_cast_from_const(builder, builder.use("st"), _lval_new),
            builder.let("sb", code_value_bits(builder, builder.use("st"), "lint")),
            # A source of this width (a type reading as this integer) is the same representation: retagged.
            builder.if_only(
                builder.equal(builder.use("sb"), inner_field(builder, "bits")),
                return_method(
                    builder, retag_code_value(builder, argument(builder, "cv"), outer(builder), _xmod(builder))
                ),
            ),
            builder.let(
                "op",
                builder.if_else(
                    aspect_call(builder, xx(builder), builder.use("st"), "lint", "signed"),
                    builder.string_constant("sext"),
                    builder.string_constant("zext"),
                ),
            ),
            builder.return_(_conv(builder, builder.use("op"), argument(builder, "cv"), outer(builder))),
        ),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "lint"),
                    and_bool(
                        builder,
                        builder.equal(
                            aspect_call(builder, xx(builder), argument(builder, "other"), "lint", "bits"),
                            inner_field(builder, "bits"),
                        ),
                        builder.equal(
                            aspect_call(builder, xx(builder), argument(builder, "other"), "lint", "signed"),
                            inner_field(builder, "signed"),
                        ),
                    ),
                )
            ),
        ),
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_int"),
            object_type(builder, "ltype"),
            builder.entry(
                "ir", builder.concatenate(builder.string("i"), to_string(builder, inner_field(builder, "bits")))
            ),
            builder.entry("ssa", outer(builder)),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_int"),
            object_type(builder, "lint"),
            builder.entry("bits", inner_field(builder, "bits")),
            builder.entry("signed", inner_field(builder, "signed")),
            builder.entry("min", inner_field(builder, "min")),
            builder.entry("max", inner_field(builder, "max")),
        )
    )
    number_operator(
        builder,
        x,
        "lt_int",
        "add",
        NUM_IFACES,
        as_eresult(
            builder, binary_operator_body(builder, builder.string("add"), _xmod(builder)), code_value_type(builder)
        ),
    )
    number_operator(
        builder,
        x,
        "lt_int",
        "sub",
        NUM_IFACES,
        as_eresult(
            builder, binary_operator_body(builder, builder.string("sub"), _xmod(builder)), code_value_type(builder)
        ),
    )
    number_operator(
        builder,
        x,
        "lt_int",
        "mul",
        NUM_IFACES,
        as_eresult(
            builder, binary_operator_body(builder, builder.string("mul"), _xmod(builder)), code_value_type(builder)
        ),
    )
    number_operator(
        builder,
        x,
        "lt_int",
        "div",
        NUM_IFACES,
        as_eresult(
            builder,
            binary_operator_body(builder, _signed_op(builder, "sdiv", "udiv"), _xmod(builder)),
            code_value_type(builder),
        ),
    )
    number_operator(
        builder,
        x,
        "lt_int",
        "mod",
        NUM_IFACES,
        as_eresult(
            builder,
            binary_operator_body(builder, _signed_op(builder, "srem", "urem"), _xmod(builder)),
            code_value_type(builder),
        ),
    )
    number_operator(
        builder,
        x,
        "lt_int",
        "and",
        NUM_IFACES,
        short_circuit_body(
            builder,
            "and",
            as_eresult(
                builder, binary_operator_body(builder, builder.string("and"), _xmod(builder)), code_value_type(builder)
            ),
        ),
    )
    number_operator(
        builder,
        x,
        "lt_int",
        "or",
        NUM_IFACES,
        short_circuit_body(
            builder,
            "or",
            as_eresult(
                builder, binary_operator_body(builder, builder.string("or"), _xmod(builder)), code_value_type(builder)
            ),
        ),
    )
    number_operator(
        builder,
        x,
        "lt_int",
        "xor",
        NUM_IFACES,
        as_eresult(
            builder, binary_operator_body(builder, builder.string("xor"), _xmod(builder)), code_value_type(builder)
        ),
    )
    operator(
        builder,
        x,
        "lt_int",
        "shl",
        as_eresult(
            builder, binary_operator_body(builder, builder.string("shl"), _xmod(builder)), code_value_type(builder)
        ),
    )
    operator(
        builder,
        x,
        "lt_int",
        "shr",
        as_eresult(
            builder,
            binary_operator_body(builder, _signed_op(builder, "ashr", "lshr"), _xmod(builder)),
            code_value_type(builder),
        ),
    )
    operator(
        builder,
        x,
        "lt_int",
        "ushr",
        as_eresult(
            builder, binary_operator_body(builder, builder.string("lshr"), _xmod(builder)), code_value_type(builder)
        ),
    )
    number_operator(
        builder,
        x,
        "lt_int",
        "eq",
        NUM_IFACES,
        as_eresult(builder, compare_body(builder, builder.string("eq"), _xmod(builder)), code_value_type(builder)),
    )
    number_operator(
        builder,
        x,
        "lt_int",
        "ne",
        NUM_IFACES,
        as_eresult(builder, compare_body(builder, builder.string("ne"), _xmod(builder)), code_value_type(builder)),
    )
    number_operator(
        builder,
        x,
        "lt_int",
        "lt",
        NUM_IFACES,
        as_eresult(
            builder, compare_body(builder, _signed_op(builder, "slt", "ult"), _xmod(builder)), code_value_type(builder)
        ),
    )
    number_operator(
        builder,
        x,
        "lt_int",
        "le",
        NUM_IFACES,
        as_eresult(
            builder, compare_body(builder, _signed_op(builder, "sle", "ule"), _xmod(builder)), code_value_type(builder)
        ),
    )
    number_operator(
        builder,
        x,
        "lt_int",
        "gt",
        NUM_IFACES,
        as_eresult(
            builder, compare_body(builder, _signed_op(builder, "sgt", "ugt"), _xmod(builder)), code_value_type(builder)
        ),
    )
    number_operator(
        builder,
        x,
        "lt_int",
        "ge",
        NUM_IFACES,
        as_eresult(
            builder, compare_body(builder, _signed_op(builder, "sge", "uge"), _xmod(builder)), code_value_type(builder)
        ),
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_int"),
            operator_interface(builder, "neg"),
            builder.entry(
                "neg",
                body(
                    builder,
                    builder.return_(
                        as_eresult(
                            builder,
                            host_call_record(
                                builder,
                                "h_binop",
                                builder.entry("xx", xx(builder)),
                                builder.entry("loc", loc(builder)),
                                builder.entry("mod", _xmod(builder)),
                                builder.entry("ty", outer(builder)),
                                builder.entry("op", builder.string("sub")),
                                builder.entry("a", _literal(builder, outer(builder), builder.string("0"))),
                                builder.entry("b", argument(builder, "base")),
                                builder.entry("res", outer(builder)),
                            ),
                            code_value_type(builder),
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_int"),
            operator_interface(builder, "bit_not"),
            builder.entry(
                "bit_not",
                body(
                    builder,
                    builder.return_(
                        as_eresult(
                            builder,
                            host_call_record(
                                builder,
                                "h_binop",
                                builder.entry("xx", xx(builder)),
                                builder.entry("loc", loc(builder)),
                                builder.entry("mod", _xmod(builder)),
                                builder.entry("ty", outer(builder)),
                                builder.entry("op", builder.string("xor")),
                                builder.entry("a", argument(builder, "base")),
                                builder.entry(
                                    "b",
                                    _literal(
                                        builder,
                                        outer(builder),
                                        builder.if_else(
                                            builder.equal(inner_field(builder, "bits"), number(builder, 1)),
                                            builder.string_constant("true"),
                                            builder.string_constant("-1"),
                                        ),
                                    ),
                                ),
                                builder.entry("res", outer(builder)),
                            ),
                            code_value_type(builder),
                        )
                    ),
                ),
            ),
        )
    )
    bind_implementation(
        builder,
        x,
        "lt_int",
        lambda rt: _xmod_in(builder, rt),
        lambda r: construct(
            builder,
            "lbinding",
            builder.entry("ty", _lv_ty(builder, _lval_of(builder, r))),
            builder.entry("ptr", _lv_mem(builder, _lval_of(builder, r))),
        ),
    )
    set_implementation(builder, x, "lt_int", _xmod(builder))
    self_type(
        builder,
        x,
        "lt_float",
        builder.concatenate(builder.string("f"), to_string(builder, inner_field(builder, "fmt", "bits"))),
        builder.aspect_dispatch(
            lower_use(builder, "ltype_id"),
            aspect_id(builder, "initial_bind"),
            lower_use(builder, "lfloat_id"),
            aspect_id(builder, "reference"),
            lower_use(builder, "size_id"),
            lower_use(builder, "align_id"),
            lower_use(builder, "zero_id"),
            lower_use(builder, "eq_id"),
            operator_id(builder, "add"),
            operator_id(builder, "sub"),
            operator_id(builder, "mul"),
            operator_id(builder, "div"),
            operator_id(builder, "mod"),
            operator_id(builder, "eq"),
            operator_id(builder, "ne"),
            operator_id(builder, "lt"),
            operator_id(builder, "le"),
            operator_id(builder, "gt"),
            operator_id(builder, "ge"),
            operator_id(builder, "neg"),
            aspect_id(builder, "bind"),
            aspect_id(builder, "set"),
            aspect_id(builder, "field"),
        ),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                    or_bool(
                        builder,
                        is_const(builder, xx(builder), source_type(builder)),
                        or_bool(
                            builder,
                            and_bool(
                                builder,
                                has_aspect(builder, xx(builder), source_type(builder), "lfloat"),
                                builder.module_builder.operator_lt(
                                    source_bits(builder, "lfloat"), inner_field(builder, "fmt", "bits")
                                ),
                            ),
                            and_bool(
                                builder,
                                has_aspect(builder, xx(builder), source_type(builder), "lint"),
                                and_bool(
                                    builder,
                                    builder.module_builder.operator_ge(
                                        aspect_call(builder, xx(builder), source_type(builder), "lint", "min"),
                                        builder.module_builder.operator_neg(inner_field(builder, "fmt", "int_bound")),
                                    ),
                                    builder.module_builder.operator_le(
                                        aspect_call(builder, xx(builder), source_type(builder), "lint", "max"),
                                        inner_field(builder, "fmt", "int_bound"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.let("st", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("st")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.if_only(
                is_const(builder, xx(builder), builder.use("st")),
                builder.sequence(
                    builder.let(
                        "d",
                        builder.call(
                            builder.eval_builtin("const_numeric_to_double"),
                            builder.record(
                                builder.entry("xx", xx(builder)),
                                builder.entry("value", code_value_value(builder, argument(builder, "cv"))),
                            ),
                        ),
                    ),
                    builder.let("s", _float_lit(builder, inner_field(builder, "fmt"), builder.use("d"))),
                    return_method(
                        builder,
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                code_value_code(builder, argument(builder, "cv")),
                                _lval_new(builder, outer(builder), builder.use("s")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                has_aspect(builder, xx(builder), builder.use("st"), "lint"),
                return_method(
                    builder,
                    _conv(
                        builder,
                        builder.if_else(
                            aspect_call(builder, xx(builder), builder.use("st"), "lint", "signed"),
                            builder.string_constant("sitofp"),
                            builder.string_constant("uitofp"),
                        ),
                        argument(builder, "cv"),
                        outer(builder),
                    ),
                ),
            ),
            builder.return_(_conv(builder, builder.string("fpext"), argument(builder, "cv"), outer(builder))),
        ),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "lfloat"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "lfloat", "bits"),
                        inner_field(builder, "fmt", "bits"),
                    ),
                )
            ),
        ),
    )
    _conv_methods(builder, x)
    x.append(
        builder.implement_interface(
            builder.use("lt_float"),
            object_type(builder, "ltype"),
            builder.entry("ir", inner_field(builder, "fmt", "ir")),
            builder.entry("ssa", outer(builder)),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_float"),
            object_type(builder, "lfloat"),
            builder.entry("bits", inner_field(builder, "fmt", "bits")),
            builder.entry("fmt", inner_field(builder, "fmt")),
        )
    )
    number_operator(
        builder,
        x,
        "lt_float",
        "add",
        NUM_IFACES,
        as_eresult(
            builder, binary_operator_body(builder, builder.string("fadd"), _xmod(builder)), code_value_type(builder)
        ),
    )
    number_operator(
        builder,
        x,
        "lt_float",
        "sub",
        NUM_IFACES,
        as_eresult(
            builder, binary_operator_body(builder, builder.string("fsub"), _xmod(builder)), code_value_type(builder)
        ),
    )
    number_operator(
        builder,
        x,
        "lt_float",
        "mul",
        NUM_IFACES,
        as_eresult(
            builder, binary_operator_body(builder, builder.string("fmul"), _xmod(builder)), code_value_type(builder)
        ),
    )
    number_operator(
        builder,
        x,
        "lt_float",
        "div",
        NUM_IFACES,
        as_eresult(
            builder, binary_operator_body(builder, builder.string("fdiv"), _xmod(builder)), code_value_type(builder)
        ),
    )
    number_operator(
        builder,
        x,
        "lt_float",
        "mod",
        NUM_IFACES,
        as_eresult(
            builder, binary_operator_body(builder, builder.string("frem"), _xmod(builder)), code_value_type(builder)
        ),
    )
    number_operator(
        builder,
        x,
        "lt_float",
        "eq",
        NUM_IFACES,
        as_eresult(builder, compare_body(builder, builder.string("oeq"), _xmod(builder)), code_value_type(builder)),
    )
    number_operator(
        builder,
        x,
        "lt_float",
        "ne",
        NUM_IFACES,
        as_eresult(builder, compare_body(builder, builder.string("une"), _xmod(builder)), code_value_type(builder)),
    )
    number_operator(
        builder,
        x,
        "lt_float",
        "lt",
        NUM_IFACES,
        as_eresult(builder, compare_body(builder, builder.string("olt"), _xmod(builder)), code_value_type(builder)),
    )
    number_operator(
        builder,
        x,
        "lt_float",
        "le",
        NUM_IFACES,
        as_eresult(builder, compare_body(builder, builder.string("ole"), _xmod(builder)), code_value_type(builder)),
    )
    number_operator(
        builder,
        x,
        "lt_float",
        "gt",
        NUM_IFACES,
        as_eresult(builder, compare_body(builder, builder.string("ogt"), _xmod(builder)), code_value_type(builder)),
    )
    number_operator(
        builder,
        x,
        "lt_float",
        "ge",
        NUM_IFACES,
        as_eresult(builder, compare_body(builder, builder.string("oge"), _xmod(builder)), code_value_type(builder)),
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_float"),
            operator_interface(builder, "neg"),
            builder.entry(
                "neg",
                body(
                    builder,
                    builder.return_(
                        as_eresult(
                            builder,
                            host_call_record(
                                builder,
                                "h_unop",
                                builder.entry("xx", xx(builder)),
                                builder.entry("loc", loc(builder)),
                                builder.entry("mod", _xmod(builder)),
                                builder.entry("ty", outer(builder)),
                                builder.entry("op", builder.string("fneg")),
                                builder.entry("a", argument(builder, "base")),
                            ),
                            code_value_type(builder),
                        )
                    ),
                ),
            ),
        )
    )
    bind_implementation(
        builder,
        x,
        "lt_float",
        lambda rt: _xmod_in(builder, rt),
        lambda r: construct(
            builder,
            "lbinding",
            builder.entry("ty", _lv_ty(builder, _lval_of(builder, r))),
            builder.entry("ptr", _lv_mem(builder, _lval_of(builder, r))),
        ),
    )
    set_implementation(builder, x, "lt_float", _xmod(builder))
    # A pointer's element place type (values.atz `deref_i`): destructor.atz follows a reference through it.
    x.append(
        builder.implement_interface(
            builder.use("lt_ptr"),
            builder.field(builder.use("values"), "deref_i"),
            builder.entry("pointee", inner_field(builder, "pointee")),
        )
    )
    self_type(
        builder,
        x,
        "lt_ptr",
        builder.concatenate(
            builder.string("ptr("),
            interface_call_no_argument(builder, eval_type(builder), "desc", inner_field(builder, "pointee")),
            builder.string(")"),
        ),
        builder.aspect_dispatch(
            lower_use(builder, "ltype_id"),
            aspect_id(builder, "initial_bind"),
            lower_use(builder, "lptr_id"),
            aspect_id(builder, "reference"),
            lower_use(builder, "size_id"),
            lower_use(builder, "deref_id"),
            lower_use(builder, "align_id"),
            lower_use(builder, "zero_id"),
            lower_use(builder, "hash_id"),
            lower_use(builder, "eq_id"),
            operator_id(builder, "eq"),
            operator_id(builder, "ne"),
            operator_id(builder, "lt"),
            operator_id(builder, "le"),
            operator_id(builder, "gt"),
            operator_id(builder, "ge"),
            operator_id(builder, "add"),
            aspect_id(builder, "bind"),
            aspect_id(builder, "set"),
            aspect_id(builder, "field"),
        ),
        body(
            builder,
            builder.return_(
                # Only itself: any other pointer, a function or an integer becomes this pointer type only through
                # the named conversions `ptr_cast`, `fn_to_ptr`, `ptr_to_int` and `int_to_ptr`.
                is_equal(builder, xx(builder), outer(builder), source_type(builder))
            ),
        ),
        body(
            builder,
            builder.let("st", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("st")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.return_(
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("llvm: no cast to a pointer from "), type_description(builder, builder.use("st"))
                    ),
                )
            ),
        ),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "lptr"),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "pointee"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "lptr", "pointee"),
                    ),
                )
            ),
        ),
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_ptr"),
            object_type(builder, "ltype"),
            builder.entry("ir", builder.string("ptr")),
            builder.entry("ssa", outer(builder)),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_ptr"),
            object_type(builder, "lptr"),
            builder.entry("pointee", inner_field(builder, "pointee")),
            builder.entry(
                "at_place",
                builder.module_builder.labeled(
                    "m",
                    builder.sequence(
                        # the pointee check, the pointer and the key are all taken before any failure leaves
                        *tm.deferred_method(
                            builder,
                            builder.module_builder.types_code_value(),
                            (
                                "s",
                                builder.if_else(
                                    has_aspect(builder, xx(builder), inner_field(builder, "pointee"), "lvoid"),
                                    error_code_value(builder, loc(builder), "cannot index a void pointer"),
                                    as_eresult(
                                        builder,
                                        target_mb.ssa(
                                            builder,
                                            xx(builder),
                                            loc(builder),
                                            _xmod(builder),
                                            argument(builder, "value"),
                                        ),
                                        code_value_type(builder),
                                    ),
                                ),
                            ),
                            (
                                "k",
                                as_eresult(
                                    builder,
                                    host_call_record(
                                        builder,
                                        "h_gep_index",
                                        builder.entry("xx", xx(builder)),
                                        builder.entry("loc", loc(builder)),
                                        builder.entry("mod", _xmod(builder)),
                                        builder.entry("key", argument(builder, "key")),
                                    ),
                                    code_value_type(builder),
                                ),
                            ),
                        ),
                        builder.let("out", _insts_new(builder)),
                        append_code(builder, builder.use("out"), code_value_code(builder, builder.use("s"))),
                        append_code(builder, builder.use("out"), code_value_code(builder, builder.use("k"))),
                        builder.let(
                            "g",
                            host_call_record(
                                builder,
                                "h_gep",
                                builder.entry("loc", loc(builder)),
                                builder.entry("mod", _xmod(builder)),
                                builder.entry("base", inner_field(builder, "pointee")),
                                builder.entry("ptr", _lv_ref(builder, _lval_of(builder, builder.use("s")))),
                                builder.entry(
                                    "idx",
                                    builder.list_new(
                                        lowered_object_type(builder, "lval"), _lval_of(builder, builder.use("k"))
                                    ),
                                ),
                            ),
                        ),
                        append_code(builder, builder.use("out"), code_value_code(builder, builder.use("g"))),
                        # the element place: in memory at the gep's address
                        return_method(
                            builder,
                            ok_code_value(
                                builder,
                                code_value_of(
                                    builder,
                                    _code_of(builder, builder.use("out")),
                                    _lval_mem(
                                        builder,
                                        inner_field(builder, "pointee"),
                                        _lv_ref(builder, _lval_of(builder, builder.use("g"))),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    operator(
        builder,
        x,
        "lt_ptr",
        "eq",
        as_eresult(builder, compare_body(builder, builder.string("eq"), _xmod(builder)), code_value_type(builder)),
    )
    operator(
        builder,
        x,
        "lt_ptr",
        "ne",
        as_eresult(builder, compare_body(builder, builder.string("ne"), _xmod(builder)), code_value_type(builder)),
    )
    operator(
        builder,
        x,
        "lt_ptr",
        "lt",
        as_eresult(builder, compare_body(builder, builder.string("ult"), _xmod(builder)), code_value_type(builder)),
    )
    operator(
        builder,
        x,
        "lt_ptr",
        "le",
        as_eresult(builder, compare_body(builder, builder.string("ule"), _xmod(builder)), code_value_type(builder)),
    )
    operator(
        builder,
        x,
        "lt_ptr",
        "gt",
        as_eresult(builder, compare_body(builder, builder.string("ugt"), _xmod(builder)), code_value_type(builder)),
    )
    operator(
        builder,
        x,
        "lt_ptr",
        "ge",
        as_eresult(builder, compare_body(builder, builder.string("uge"), _xmod(builder)), code_value_type(builder)),
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_ptr"),
            operator_interface(builder, "add"),
            builder.entry(
                "add",
                body(
                    builder,
                    # the base and the offset (with its integer check) are both taken before any failure leaves
                    *tm.deferred_method(
                        builder,
                        builder.module_builder.types_code_value(),
                        (
                            "p",
                            as_eresult(
                                builder,
                                target_mb.ssa(
                                    builder, xx(builder), loc(builder), _xmod(builder), argument(builder, "base")
                                ),
                                code_value_type(builder),
                            ),
                        ),
                        (
                            "i",
                            builder.module_builder.labeled(
                                "__pai",
                                builder.sequence(
                                    builder.let(
                                        "ir0",
                                        builder.match_eresult(
                                            target_mb.read_reference(builder, argument(builder, "reference")),
                                            "__irr",
                                            builder.use("__irr"),
                                            builder.module_builder.return_to(
                                                "__pai",
                                                builder.eresult_errors(
                                                    builder.module_builder.types_code_value(), builder.use("__irr")
                                                ),
                                            ),
                                        ),
                                    ),
                                    builder.let(
                                        "i0",
                                        builder.match_eresult(
                                            builder.if_else(
                                                _is_llvm(builder, xx(builder), builder.use("ir0")),
                                                as_eresult(
                                                    builder,
                                                    target_mb.ssa(
                                                        builder,
                                                        xx(builder),
                                                        loc(builder),
                                                        _xmod(builder),
                                                        builder.use("ir0"),
                                                    ),
                                                    code_value_type(builder),
                                                ),
                                                cast_value(
                                                    builder,
                                                    xx(builder),
                                                    loc(builder),
                                                    _int_ty(builder, "i64"),
                                                    builder.use("ir0"),
                                                ),
                                            ),
                                            "__ir",
                                            builder.use("__ir"),
                                            builder.module_builder.return_to(
                                                "__pai",
                                                builder.eresult_errors(
                                                    builder.module_builder.types_code_value(), builder.use("__ir")
                                                ),
                                            ),
                                        ),
                                    ),
                                    builder.if_only(
                                        builder.not_(
                                            has_aspect(
                                                builder,
                                                xx(builder),
                                                code_value_value_type(builder, builder.use("i0")),
                                                "lint",
                                            )
                                        ),
                                        builder.module_builder.return_to(
                                            "__pai",
                                            error_code_value(
                                                builder, loc(builder), "pointer offset must be an integer"
                                            ),
                                        ),
                                    ),
                                    builder.module_builder.return_to(
                                        "__pai", ok_code_value(builder, builder.use("i0"))
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.let("out", _insts_new(builder)),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("p"))),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("i"))),
                    builder.let(
                        "g",
                        host_call_record(
                            builder,
                            "h_gep",
                            builder.entry("loc", loc(builder)),
                            builder.entry("mod", _xmod(builder)),
                            builder.entry("base", inner_field(builder, "pointee")),
                            builder.entry("ptr", _lv_ref(builder, _lval_of(builder, builder.use("p")))),
                            builder.entry(
                                "idx",
                                builder.list_new(
                                    lowered_object_type(builder, "lval"), _lval_of(builder, builder.use("i"))
                                ),
                            ),
                        ),
                    ),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("g"))),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                _code_of(builder, builder.use("out")),
                                _lval_new(
                                    builder, outer(builder), _lv_ref(builder, _lval_of(builder, builder.use("g")))
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    bind_implementation(
        builder,
        x,
        "lt_ptr",
        lambda rt: _xmod_in(builder, rt),
        lambda r: construct(
            builder,
            "lbinding",
            builder.entry("ty", _lv_ty(builder, _lval_of(builder, r))),
            builder.entry("ptr", _lv_mem(builder, _lval_of(builder, r))),
        ),
    )
    set_implementation(builder, x, "lt_ptr", _xmod(builder))
    # `at(p, i)`: the `i`th element after `p`, a place.
    target_mb.pointer_at_method(builder, x, "lt_ptr", "lptr", "llvm")
    # an array initializer's element failures gather in `__aec`
    arr_fail = tm.fail_collect(builder, "__aec", builder.module_builder.return_label("__ael"))
    self_type(
        builder,
        x,
        "lt_arr",
        builder.concatenate(
            builder.string("array("),
            interface_call_no_argument(builder, eval_type(builder), "desc", inner_field(builder, "elem")),
            builder.string(", "),
            to_string(builder, inner_field(builder, "count")),
            builder.string(")"),
        ),
        # an array of elements with a zero has one (all bits clear)
        builder.module_builder.if_of(
            [
                (
                    builder.equal(argument(builder, "key"), lower_use(builder, "zero_id")),
                    builder.if_else(
                        has_aspect_type(
                            builder,
                            xx(builder),
                            inner_field(builder, "elem"),
                            builder.lower(builder.field(builder.use("values"), "zero_i")),
                        ),
                        builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                        builder.option_none(builder.module_builder.types_aspect()),
                    ),
                ),
            ],
            builder.aspect_dispatch(
                lower_use(builder, "ltype_id"),
                lower_use(builder, "larr_id"),
                aspect_id(builder, "reference"),
                lower_use(builder, "size_id"),
                lower_use(builder, "align_id"),
                aspect_id(builder, "field"),
                aspect_id(builder, "bind"),
                aspect_id(builder, "initial_bind"),
                aspect_id(builder, "set"),
                lower_use(builder, "parts_id"),
            ),
        ),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                    builder.field(target_mb.tuple_types(builder, xx(builder), source_type(builder)), "is_some"),
                )
            ),
        ),
        body(
            builder,
            builder.let("st", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("st")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.let("tk", target_mb.tuple_parts(builder, xx(builder), loc(builder), argument(builder, "cv"))),
            builder.if_only(
                builder.not_(builder.field(builder.use("tk"), "is_some")),
                return_method(builder, error_code_value(builder, loc(builder), "array initializer must be a tuple")),
            ),
            builder.let(
                "elems",
                builder.field(builder.use("tk"), "value"),
            ),
            builder.let("parts", builder.list_new(string_type(builder))),
            builder.let(
                "st2", builder.record(builder.entry("n", builder.int_of(0)), builder.entry("bad", builder.int_of(0)))
            ),
            # every element is converted, and the count checked, before any failure leaves
            tm.gather_let(builder, "__aec"),
            builder.foreach(
                builder.use("elems"),
                "er",
                builder.sequence(
                    builder.module_builder.labeled(
                        "__ael",
                        builder.sequence(
                            builder.let("ec", tm.unwrap_or(builder, builder.use("er"), arr_fail)),
                            builder.let(
                                "v",
                                tm.unwrap_or(
                                    builder,
                                    as_eresult(
                                        builder,
                                        _operand(
                                            builder,
                                            xx(builder),
                                            loc(builder),
                                            _xmod(builder),
                                            inner_field(builder, "elem"),
                                            builder.use("ec"),
                                        ),
                                        code_value_type(builder),
                                    ),
                                    arr_fail,
                                ),
                            ),
                            builder.if_only(
                                is_target_code(builder, code_value_code(builder, builder.use("v"))),
                                builder.module_builder.set(
                                    builder.field(builder.use("st2"), "bad"), number(builder, 1)
                                ),
                            ),
                            push(
                                builder,
                                builder.use("parts"),
                                builder.call_method(_xmod(builder), "typed", _lval_of(builder, builder.use("v"))),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("st2"), "n")),
                ),
            ),
            builder.if_only(
                builder.equal(builder.field(builder.use("st2"), "bad"), number(builder, 1)),
                tm.fail_collect(builder, "__aec", builder.sequence())("array initializer element is not a constant"),
            ),
            builder.if_only(
                builder.not_(builder.equal(builder.field(builder.use("st2"), "n"), inner_field(builder, "count"))),
                tm.fail_collect(builder, "__aec", builder.sequence())("array initializer has the wrong element count"),
            ),
            tm.fail_gathered(builder, "__aec", tm.fail_return(builder)),
            builder.return_(
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        code_none(builder, loc(builder)),
                        _lval_new(
                            builder,
                            outer(builder),
                            builder.concatenate(
                                builder.string("["), builder.join(builder.use("parts"), ", "), builder.string("]")
                            ),
                        ),
                    ),
                )
            ),
        ),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "larr"),
                    and_bool(
                        builder,
                        builder.equal(
                            aspect_call(builder, xx(builder), argument(builder, "other"), "larr", "count"),
                            inner_field(builder, "count"),
                        ),
                        is_equal(
                            builder,
                            xx(builder),
                            inner_field(builder, "elem"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), "larr", "elem"),
                        ),
                    ),
                )
            ),
        ),
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_arr"),
            object_type(builder, "ltype"),
            builder.entry(
                "ir",
                builder.concatenate(
                    builder.string("["),
                    to_string(builder, inner_field(builder, "count")),
                    builder.string(" x "),
                    _ir_fn(builder, _ir_arg_xx(builder), _ir_arg_mod(builder), inner_field(builder, "elem")),
                    builder.string("]"),
                ),
            ),
            builder.entry("ssa", outer(builder)),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_arr"),
            object_type(builder, "larr"),
            builder.entry("elem", inner_field(builder, "elem")),
            builder.entry("count", inner_field(builder, "count")),
        )
    )
    bind_implementation(
        builder,
        x,
        "lt_arr",
        lambda rt: _xmod_in(builder, rt),
        lambda r: construct(
            builder,
            "lbinding",
            builder.entry("ty", _lv_ty(builder, _lval_of(builder, r))),
            builder.entry("ptr", _lv_mem(builder, _lval_of(builder, r))),
        ),
    )
    set_implementation(builder, x, "lt_arr", _xmod(builder))
    _arr_layout(builder, x)
    _zero_impl(builder, x, "lt_arr")
    _arr_parts(builder, x)
    # `a.at(i)`: element `i` of an addressable array (a place); an array has no fields
    target_mb.method_type(
        builder, x, "lt_arr_at", "llvm array at", fields=(builder.entry("arr", eval_type(builder)),), tracked=True
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_arr_at"),
            aspect_interface(builder, "function"),
            builder.entry(
                "call",
                body(
                    builder,
                    builder.let(
                        "av",
                        code_value_of(
                            builder,
                            code_value_code(builder, argument(builder, "function")),
                            code_value_value(builder, target_mb.receiver_of(builder)),
                        ),
                    ),
                    # the array's addressability and the index are both checked before any failure leaves
                    *tm.deferred_method(
                        builder,
                        builder.module_builder.types_code_value(),
                        (
                            "addr",
                            builder.if_else(
                                _lv_is_mem(builder, _lval_of(builder, builder.use("av"))),
                                ok_code_value(builder, builder.use("av")),
                                error_code_value(builder, loc(builder), "array value is not addressable"),
                            ),
                        ),
                        (
                            "k",
                            as_eresult(
                                builder,
                                host_call_record(
                                    builder,
                                    "h_gep_index",
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("mod", _xmod(builder)),
                                    builder.entry("key", argument(builder, "argument")),
                                ),
                                code_value_type(builder),
                            ),
                        ),
                    ),
                    builder.let("p", _lv_mem(builder, _lval_of(builder, builder.use("addr")))),
                    builder.let("out", _insts_new(builder)),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("addr"))),
                    builder.let("i32", _int_ty(builder, "i32")),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("k"))),
                    builder.let(
                        "g",
                        host_call_record(
                            builder,
                            "h_gep",
                            builder.entry("loc", loc(builder)),
                            builder.entry("mod", _xmod(builder)),
                            builder.entry("base", inner_field(builder, "arr")),
                            builder.entry("ptr", builder.use("p")),
                            builder.entry(
                                "idx",
                                builder.list_new(
                                    lowered_object_type(builder, "lval"),
                                    _lval_new(builder, builder.use("i32"), builder.string("0")),
                                    _lval_of(builder, builder.use("k")),
                                ),
                            ),
                        ),
                    ),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("g"))),
                    builder.let("r", _lv_ref(builder, _lval_of(builder, builder.use("g")))),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                _code_of(builder, builder.use("out")),
                                _lval_mem(
                                    builder,
                                    aspect_call(builder, xx(builder), inner_field(builder, "arr"), "larr", "elem"),
                                    builder.use("r"),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            builder.entry("exception_type", builder.option_type_lowered_none()),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_arr_at"),
            builder.field(builder.use("values"), "mkind_i"),
            builder.entry(
                "method_kinds",
                builder.record(
                    builder.entry(
                        "self",
                        builder.call(
                            builder.lower(builder.field(builder.use("values"), "ms_inherit")), builder.record()
                        ),
                    ),
                    builder.entry(
                        "result",
                        builder.call(
                            builder.lower(builder.field(builder.use("values"), "mr_borrow")), builder.record()
                        ),
                    ),
                ),
            ),
        )
    )
    target_mb.method_fields(builder, x, "lt_arr", [("at", "lt_arr_at", [builder.entry("arr", outer(builder))])])
    # a struct initializer's field failures gather in `__sfc`
    struct_fail = tm.fail_collect(builder, "__sfc", builder.module_builder.return_label("__sfl"))
    self_type(
        builder,
        x,
        "lt_struct",
        builder.concatenate(builder.string("struct "), inner_field(builder, "name")),
        builder.aspect_dispatch(
            lower_use(builder, "ltype_id"),
            lower_use(builder, "lstruct_id"),
            aspect_id(builder, "reference"),
            lower_use(builder, "zero_id"),
            aspect_id(builder, "field"),
            aspect_id(builder, "bind"),
            aspect_id(builder, "initial_bind"),
            aspect_id(builder, "set"),
            lower_use(builder, "parts_id"),
        ),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                    has_aspect_type(builder, xx(builder), source_type(builder), aspect_interface(builder, "record")),
                )
            ),
        ),
        body(
            builder,
            builder.let("st", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("st")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.let(
                "rk", aspect_lookup(builder, xx(builder), builder.use("st"), aspect_interface(builder, "record"))
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("rk"), "is_some")),
                return_method(builder, error_code_value(builder, loc(builder), "struct initializer must be a record")),
            ),
            builder.let(
                "fields",
                interface_call(
                    builder,
                    aspect_interface(builder, "record"),
                    "take_fields",
                    builder.field(builder.use("rk"), "value"),
                    builder.record(
                        builder.entry("xx", xx(builder)),
                        builder.entry("loc", loc(builder)),
                        builder.entry("value", code_value_value(builder, argument(builder, "cv"))),
                    ),
                ),
            ),
            builder.let("parts", builder.list_new(string_type(builder))),
            builder.let("bad", builder.record(builder.entry("v", builder.int_of(0)))),
            # every field is taken and converted before any failure leaves
            tm.gather_let(builder, "__sfc"),
            builder.foreach(
                inner_field(builder, "fields"),
                "f0",
                builder.module_builder.labeled(
                    "__sfl",
                    builder.sequence(
                        builder.let("f", builder.use("f0")),
                        builder.let(
                            "ec",
                            tm.unwrap_or(
                                builder,
                                builder.call_method(
                                    builder.use("fields"),
                                    "get",
                                    builder.call_method(builder.use("f"), "key", builder.tuple()),
                                ),
                                struct_fail,
                            ),
                        ),
                        builder.let(
                            "v",
                            tm.unwrap_or(
                                builder,
                                as_eresult(
                                    builder,
                                    _operand(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        _xmod(builder),
                                        builder.call_method(builder.use("f"), "ty", builder.tuple()),
                                        builder.use("ec"),
                                    ),
                                    code_value_type(builder),
                                ),
                                struct_fail,
                            ),
                        ),
                        builder.if_only(
                            is_target_code(builder, code_value_code(builder, builder.use("v"))),
                            builder.module_builder.set(builder.field(builder.use("bad"), "v"), number(builder, 1)),
                        ),
                        push(
                            builder,
                            builder.use("parts"),
                            builder.call_method(_xmod(builder), "typed", _lval_of(builder, builder.use("v"))),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.field(builder.use("bad"), "v"), number(builder, 1)),
                tm.fail_collect(builder, "__sfc", builder.sequence())("struct initializer field is not a constant"),
            ),
            tm.fail_gathered(builder, "__sfc", tm.fail_return(builder)),
            builder.return_(
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        code_none(builder, loc(builder)),
                        _lval_new(
                            builder,
                            outer(builder),
                            builder.concatenate(
                                builder.string("{ "), builder.join(builder.use("parts"), ", "), builder.string(" }")
                            ),
                        ),
                    ),
                )
            ),
        ),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "lstruct"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "lstruct", "name"),
                        inner_field(builder, "name"),
                    ),
                )
            ),
        ),
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_struct"),
            object_type(builder, "ltype"),
            builder.entry(
                "ir",
                builder.if_else(
                    builder.field(_ir_arg_mod(builder), "is_some"),
                    builder.call_method(builder.field(_ir_arg_mod(builder), "value"), "use_struct", outer(builder)),
                    builder.concatenate(builder.string("%"), inner_field(builder, "name")),
                ),
            ),
            builder.entry("ssa", outer(builder)),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_struct"),
            object_type(builder, "lstruct"),
            builder.entry("name", inner_field(builder, "name")),
            builder.entry("fields", inner_field(builder, "fields")),
            builder.entry("tail", inner_field(builder, "tail")),
        )
    )
    bind_implementation(
        builder,
        x,
        "lt_struct",
        lambda rt: _xmod_in(builder, rt),
        lambda r: construct(
            builder,
            "lbinding",
            builder.entry("ty", _lv_ty(builder, _lval_of(builder, r))),
            builder.entry("ptr", _lv_mem(builder, _lval_of(builder, r))),
        ),
    )
    set_implementation(builder, x, "lt_struct", _xmod(builder))
    _struct_parts(builder, x)
    _zero_impl(builder, x, "lt_struct")
    _reference_impl(builder, x, "lt_struct")
    x.append(
        builder.implement_interface(
            builder.use("lt_struct"),
            aspect_interface(builder, "field"),
            builder.entry(
                "field",
                body(
                    builder,
                    builder.let("sl", _lval_of(builder, argument(builder, "value"))),
                    builder.if_only(
                        builder.not_(_lv_is_mem(builder, builder.use("sl"))),
                        return_method(
                            builder, error_code_value(builder, loc(builder), "struct value is not addressable")
                        ),
                    ),
                    builder.let("out", _insts_new(builder)),
                    append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "value"))),
                    builder.let(
                        "g",
                        unwrap_code_value_method(
                            builder,
                            as_eresult(
                                builder,
                                host_call_record(
                                    builder,
                                    "h_gep_field",
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("mod", _xmod(builder)),
                                    builder.entry("st", outer(builder)),
                                    builder.entry("ptr", _lv_mem(builder, builder.use("sl"))),
                                    builder.entry("key", argument(builder, "key")),
                                ),
                                code_value_type(builder),
                            ),
                        ),
                    ),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("g"))),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder, _code_of(builder, builder.use("out")), _lval_of(builder, builder.use("g"))
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    _tuple_type(builder, x)
    tm.composite_element(builder, x, "lt_tuple")
    self_type(
        builder,
        x,
        "lt_fn",
        builder.string("fn"),
        builder.aspect_dispatch(
            lower_use(builder, "ltype_id"), lower_use(builder, "lfn_id"), aspect_id(builder, "function")
        ),
        body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), source_type(builder)))),
        body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv")))),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "other"), "lfn")),
                return_method(builder, bool_false(builder)),
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        lowered_interface_call_no_argument(
                            builder,
                            "lfn",
                            "varargs",
                            aspect_of(builder, xx(builder), argument(builder, "other"), "lfn"),
                        ),
                        inner_field(builder, "varargs"),
                    )
                ),
                return_method(builder, bool_false(builder)),
            ),
            builder.if_only(
                builder.not_(
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "ret"),
                        lowered_interface_call_no_argument(
                            builder, "lfn", "ret", aspect_of(builder, xx(builder), argument(builder, "other"), "lfn")
                        ),
                    )
                ),
                return_method(builder, bool_false(builder)),
            ),
            builder.let(
                "ot",
                lowered_interface_call_no_argument(
                    builder, "lfn", "throws", aspect_of(builder, xx(builder), argument(builder, "other"), "lfn")
                ),
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.field(inner_field(builder, "throws"), "is_some"),
                        builder.field(builder.use("ot"), "is_some"),
                    )
                ),
                return_method(builder, bool_false(builder)),
            ),
            builder.if_only(
                builder.field(inner_field(builder, "throws"), "is_some"),
                builder.if_only(
                    builder.not_(
                        is_equal(
                            builder,
                            xx(builder),
                            builder.field(inner_field(builder, "throws"), "value"),
                            builder.field(builder.use("ot"), "value"),
                        )
                    ),
                    return_method(builder, bool_false(builder)),
                ),
            ),
            builder.let("om", builder.map_new(string_type(builder), eval_type(builder))),
            builder.let("on", builder.record(builder.entry("v", builder.int_of(0)))),
            builder.foreach(
                lowered_interface_call_no_argument(
                    builder, "lfn", "params", aspect_of(builder, xx(builder), argument(builder, "other"), "lfn")
                ),
                "p",
                builder.sequence(
                    builder.call_method(
                        builder.use("om"),
                        "put",
                        builder.tuple(to_string(builder, builder.field(builder.use("on"), "v")), builder.use("p")),
                    ),
                    builder.increment(builder.field(builder.use("on"), "v")),
                ),
            ),
            builder.let(
                "st", builder.record(builder.entry("i", builder.int_of(0)), builder.entry("same", builder.int_of(1)))
            ),
            builder.foreach(
                inner_field(builder, "params"),
                "p",
                builder.sequence(
                    builder.if_only(
                        builder.module_builder.operator_lt(
                            builder.field(builder.use("st"), "i"), builder.field(builder.use("on"), "v")
                        ),
                        builder.if_only(
                            builder.not_(
                                is_equal(
                                    builder,
                                    xx(builder),
                                    builder.use("p"),
                                    builder.call_method(
                                        builder.use("om"),
                                        "get",
                                        to_string(builder, builder.field(builder.use("st"), "i")),
                                    ),
                                )
                            ),
                            builder.module_builder.set(builder.field(builder.use("st"), "same"), number(builder, 0)),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("st"), "i")),
                ),
            ),
            builder.return_(
                and_bool(
                    builder,
                    builder.equal(builder.field(builder.use("st"), "i"), builder.field(builder.use("on"), "v")),
                    builder.equal(builder.field(builder.use("st"), "same"), number(builder, 1)),
                )
            ),
        ),
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_fn"),
            object_type(builder, "ltype"),
            builder.entry(
                "ir",
                builder.concatenate(
                    _ir_fn(
                        builder,
                        _ir_arg_xx(builder),
                        _ir_arg_mod(builder),
                        exc.abi_ret(
                            builder, _ir_arg_xx(builder), inner_field(builder, "ret"), inner_field(builder, "throws")
                        ),
                    ),
                    builder.string(" ("),
                    host_call_record(
                        builder,
                        "h_params_ir",
                        builder.entry("xx", _ir_arg_xx(builder)),
                        builder.entry("mod", _ir_arg_mod(builder)),
                        builder.entry("ty", outer(builder)),
                    ),
                    builder.string(")"),
                ),
            ),
            builder.entry("ssa", outer(builder)),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_fn"),
            object_type(builder, "lfn"),
            builder.entry("params", inner_field(builder, "params")),
            builder.entry("ret", inner_field(builder, "ret")),
            builder.entry("varargs", inner_field(builder, "varargs")),
            builder.entry("throws", inner_field(builder, "throws")),
        )
    )
    _fn_call_impl(
        builder,
        x,
        "lt_fn",
        inner_field(builder, "params"),
        inner_field(builder, "ret"),
        inner_field(builder, "varargs"),
        inner_field(builder, "throws"),
        [
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "function"))),
            builder.let("fnv", _lval_of(builder, argument(builder, "function"))),
        ],
        False,
    )
    self_type(
        builder,
        x,
        "lt_void",
        builder.string("void"),
        builder.aspect_dispatch(lower_use(builder, "ltype_id"), lower_use(builder, "lvoid_id")),
        body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), source_type(builder)))),
        body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv")))),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "lvoid"))),
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_void"),
            object_type(builder, "ltype"),
            builder.entry("ir", builder.string("void")),
            builder.entry("ssa", outer(builder)),
        )
    )
    x.append(builder.implement_interface(builder.use("lt_void"), object_type(builder, "lvoid")))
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
    ids.append(lower_use(builder, "lgtype_m_id"))
    ids.append(aspect_id(builder, "set"))
    ids.append(aspect_id(builder, "bind"))
    ids.append(aspect_id(builder, "function"))
    ids.append(aspect_id(builder, "field"))
    for op_ in bin_ops:
        ids.append(operator_id(builder, op_))
    for op_ in un_ops:
        ids.append(operator_id(builder, op_))
    self_type(
        builder,
        x,
        "lt_global",
        builder.concatenate(
            builder.if_else(inner_field(builder, "mem"), builder.string_constant("global("), builder.string("const(")),
            interface_call_no_argument(builder, eval_type(builder), "desc", inner_field(builder, "base")),
            builder.string(" "),
            inner_field(builder, "ref"),
            builder.string(")"),
        ),
        builder.aspect_dispatch(*ids),
        can_cast_from_self(builder),
        cast_from_self(builder),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                    or_bool(
                        builder,
                        is_equal(builder, xx(builder), inner_field(builder, "base"), argument(builder, "dest_type")),
                        type_can_cast_from(
                            builder,
                            xx(builder),
                            loc(builder),
                            argument(builder, "dest_type"),
                            inner_field(builder, "base"),
                        ),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.return_(
                cast_value(
                    builder,
                    xx(builder),
                    loc(builder),
                    argument(builder, "dest_type"),
                    _gval(builder, argument(builder, "cv")),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "lgtype_m"),
                    and_bool(
                        builder,
                        builder.equal(
                            inner_field(builder, "ref"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), "lgtype_m", "ref"),
                        ),
                        and_bool(
                            builder,
                            builder.equal(
                                inner_field(builder, "mem"),
                                aspect_call(builder, xx(builder), argument(builder, "other"), "lgtype_m", "mem"),
                            ),
                            is_equal(
                                builder,
                                xx(builder),
                                inner_field(builder, "base"),
                                aspect_call(builder, xx(builder), argument(builder, "other"), "lgtype_m", "base"),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_global"),
            builder.module_builder.eval_aspect_bind(),
            builder.entry("bind", target_mb.bind_empty(builder, "lebinding")),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_global"),
            object_type(builder, "lgtype_m"),
            builder.entry("ref", inner_field(builder, "ref")),
            builder.entry("base", inner_field(builder, "base")),
            builder.entry("mem", inner_field(builder, "mem")),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_global"),
            builder.module_builder.eval_aspect_set(),
            builder.entry(
                "set",
                body(
                    builder,
                    builder.if_only(
                        builder.not_(inner_field(builder, "mem")),
                        return_method(
                            builder, error_code_value(builder, loc(builder), "cannot assign to a constant global")
                        ),
                    ),
                    # a global holding a value that drops is a raw place
                    builder.if_only(
                        has_aspect_type(builder, xx(builder), inner_field(builder, "base"), drop_aspect(builder)),
                        return_method(builder, target_mb.raw_place_refused(builder, inner_field(builder, "base"))),
                    ),
                    builder.return_(
                        as_eresult(
                            builder,
                            host_call_record(
                                builder,
                                "h_set",
                                builder.entry("xx", xx(builder)),
                                builder.entry("loc", loc(builder)),
                                builder.entry("mod", _xmod(builder)),
                                builder.entry("ty", inner_field(builder, "base")),
                                builder.entry("self", _gval(builder, argument(builder, "target"))),
                                builder.entry("value", argument(builder, "value")),
                            ),
                            code_value_type(builder),
                        )
                    ),
                ),
            ),
        )
    )
    for op_ in bin_ops:
        x.append(
            builder.implement_interface(
                builder.use("lt_global"),
                operator_interface(builder, op_),
                builder.entry(
                    op_,
                    body(
                        builder,
                        builder.return_(
                            interface_call(
                                builder,
                                operator_interface(builder, op_),
                                op_,
                                aspect_of_type(
                                    builder, xx(builder), inner_field(builder, "base"), operator_interface(builder, op_)
                                ),
                                builder.record(
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("base", _gval(builder, argument(builder, "base"))),
                                    builder.entry("reference", argument(builder, "reference")),
                                ),
                            )
                        ),
                    ),
                ),
            )
        )
    for op_ in un_ops:
        x.append(
            builder.implement_interface(
                builder.use("lt_global"),
                operator_interface(builder, op_),
                builder.entry(
                    op_,
                    body(
                        builder,
                        builder.return_(
                            interface_call(
                                builder,
                                operator_interface(builder, op_),
                                op_,
                                aspect_of_type(
                                    builder, xx(builder), inner_field(builder, "base"), operator_interface(builder, op_)
                                ),
                                builder.record(
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("base", _gval(builder, argument(builder, "base"))),
                                ),
                            )
                        ),
                    ),
                ),
            )
        )
    x.append(
        builder.implement_interface(
            builder.use("lt_global"),
            aspect_interface(builder, "function"),
            builder.entry(
                "call",
                body(
                    builder,
                    builder.return_(
                        interface_call(
                            builder,
                            aspect_interface(builder, "function"),
                            "call",
                            aspect_of_type(
                                builder,
                                xx(builder),
                                inner_field(builder, "base"),
                                aspect_interface(builder, "function"),
                            ),
                            builder.record(
                                builder.entry("xx", xx(builder)),
                                builder.entry("loc", loc(builder)),
                                builder.entry("function", _gval(builder, argument(builder, "function"))),
                                builder.entry("argument", argument(builder, "argument")),
                            ),
                        )
                    ),
                ),
            ),
            # The symbol's function throws what its base type does.
            builder.entry(
                "exception_type",
                interface_call(
                    builder,
                    aspect_interface(builder, "function"),
                    "exception_type",
                    aspect_of_type(
                        builder, xx(builder), inner_field(builder, "base"), aspect_interface(builder, "function")
                    ),
                    builder.record(
                        builder.entry("xx", xx(builder)),
                        builder.entry("loc", loc(builder)),
                        builder.entry("function", _gval(builder, argument(builder, "function"))),
                    ),
                ),
            ),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("lt_global"),
            aspect_interface(builder, "field"),
            builder.entry(
                "field",
                body(
                    builder,
                    builder.return_(
                        interface_call(
                            builder,
                            aspect_interface(builder, "field"),
                            "field",
                            aspect_of_type(
                                builder, xx(builder), inner_field(builder, "base"), aspect_interface(builder, "field")
                            ),
                            builder.record(
                                builder.entry("xx", xx(builder)),
                                builder.entry("loc", loc(builder)),
                                builder.entry("value", _gval(builder, argument(builder, "value"))),
                                builder.entry("key", argument(builder, "key")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    _def_extern_type(builder, x)
    _def_asm_type(builder, x)
    accessor(builder, x, "lbinding", "ty", eval_type(builder))
    accessor(builder, x, "lbinding", "ptr", string_type(builder))
    method(
        builder,
        x,
        "lbinding",
        "val",
        builder.tuple(),
        _lval_t(builder),
        _lval_mem(builder, inner_field(builder, "ty"), inner_field(builder, "ptr")),
    )
    binding_implementation(
        builder,
        x,
        "lbinding",
        ok_code_value(
            builder,
            code_value_of(
                builder,
                argument(builder, "code"),
                _lval_mem(builder, inner_field(builder, "ty"), inner_field(builder, "ptr")),
            ),
        ),
        binding_drop_body(builder),
    )
    binding_implementation(
        builder,
        x,
        "lbinding_none",
        builder.module_builder.panic(builder.string("llvm: unit binding has no value")),
        builder.eresult_ok(builder.module_builder.types_code(), code_none(builder, loc(builder))),
    )
    marker_type(
        builder,
        x,
        "lunit",
        "unit",
        "lunit_m",
        builder.aspect_dispatch(lower_use(builder, "lunit_m_id"), aspect_id(builder, "bind")),
    )
    x.append(builder.implement_interface(builder.use("lunit"), object_type(builder, "lunit_m")))
    x.append(
        builder.implement_interface(
            builder.use("lunit"),
            builder.module_builder.eval_aspect_bind(),
            builder.entry(
                "bind",
                builder.eresult_ok(
                    builder.module_builder.types_bind_result(),
                    builder.call(
                        builder.module_builder.eval_bind_result(),
                        builder.record(
                            builder.entry("code", code_none(builder, loc(builder))),
                            builder.entry("binding", construct_with(builder, "lbinding_none", builder.tuple())),
                        ),
                    ),
                ),
            ),
        )
    )

    # The range methods: `iter` a copy of the range (a fresh iteration), `step` moves to the next element
    # (false past the end), `get` the current element.
    def range_method(name):
        tv = graft(builder, builder.use("tv"))
        if name == "iter":
            return builder.module_builder.as_(tv, builder.lower(inner_field(builder, "ht")))
        if name == "step":
            return builder.module_builder.labeled(
                "step",
                builder.sequence(
                    builder.let("i", builder.module_builder.field(tv, builder.number(0))),
                    builder.module_builder.set(
                        builder.module_builder.field(tv, builder.number(0)),
                        builder.module_builder.operator_add(builder.use("i"), builder.number(1)),
                    ),
                    builder.module_builder.set(builder.module_builder.field(tv, builder.number(2)), builder.use("i")),
                    builder.module_builder.return_to(
                        "step",
                        builder.module_builder.operator_lt(
                            builder.use("i"), builder.module_builder.field(tv, builder.number(1))
                        ),
                    ),
                ),
            )
        if name == "get":
            return builder.module_builder.field(tv, builder.number(2))
        raise AssertionError(name)

    target_mb.handle_methods(
        builder,
        x,
        "lrange_t",
        "lrange_m",
        [("elem", eval_type(builder)), ("under", eval_type(builder))],
        RANGE_METHODS,
        range_method,
        prelude=lambda: [builder.let("tv", target_mb.retag_values(builder, builder.use("recv"), builder.use("under")))],
    )
    self_type(
        builder,
        x,
        "lloop_t",
        builder.string("loop"),
        builder.aspect_dispatch(
            lower_use(builder, "lloop_m_id"), aspect_id(builder, "field"), aspect_id(builder, "bind")
        ),
        can_cast_from_self(builder),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "lloop_m"))),
    )
    x.append(builder.implement_interface(builder.use("lloop_t"), object_type(builder, "lloop_m")))
    x.append(
        builder.implement_interface(
            builder.use("lloop_t"),
            builder.module_builder.eval_aspect_bind(),
            builder.entry("bind", target_mb.bind_empty(builder, "lebinding")),
        )
    )
    self_type(
        builder,
        x,
        "ltrap_t",
        builder.string("trap"),
        builder.aspect_dispatch(
            lower_use(builder, "ltrap_m_id"), aspect_id(builder, "function"), aspect_id(builder, "bind")
        ),
        target_mb.no_cast_from(builder),
        target_mb.cast_from_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "ltrap_m"))),
    )
    x.append(builder.implement_interface(builder.use("ltrap_t"), object_type(builder, "ltrap_m")))
    x.append(
        builder.implement_interface(
            builder.use("ltrap_t"),
            builder.module_builder.eval_aspect_bind(),
            builder.entry("bind", target_mb.bind_empty(builder, "lebinding")),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("ltrap_t"),
            aspect_interface(builder, "function"),
            builder.entry(
                "call",
                body(
                    builder,
                    builder.let("out", _insts_new(builder)),
                    push(
                        builder,
                        builder.use("out"),
                        construct(
                            builder,
                            "linst",
                            builder.entry("k", builder.call(builder.lower_use("li_trap"), builder.tuple())),
                            builder.entry("loc", builder.option_some(loc_type(builder), loc(builder))),
                        ),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            builder.call(
                                builder.eval_builtin("code_value_control_ended"),
                                _code_of(builder, builder.use("out")),
                            ),
                        )
                    ),
                ),
            ),
            builder.entry("exception_type", builder.option_type_lowered_none()),
        )
    )
    # The loop's iterator protocol: it is its own iterator, always steps, and yields the unit.
    target_mb.unit_iterator_methods(
        builder,
        x,
        "lloop_t",
        "loop",
        lambda: builder.call(builder.eval_builtin("value_empty"), construct_with(builder, "lunit", builder.tuple())),
    )
    x.append(
        builder.implement_interface(
            builder.use("ltarget"),
            builder.module_builder.eval_target(),
            # The exception hooks (`initial_bind`, `cast_exception`, `exc_cleanup`, `guarded`, `try_catch_finally`).
            *exc.target_hooks(builder),
            builder.entry(
                "seq",
                body(
                    builder,
                    builder.let("out", _insts_new(builder)),
                    builder.let("st", builder.record(builder.entry("any", builder.int_of(0)))),
                    builder.foreach(
                        argument(builder, "entries"),
                        "en",
                        builder.sequence(
                            append_code(builder, builder.use("out"), builder.use("en")),
                            builder.if_only(
                                is_target_code(builder, builder.use("en")),
                                builder.module_builder.set(builder.field(builder.use("st"), "any"), number(builder, 1)),
                            ),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            code_type(builder),
                            builder.if_else(
                                builder.equal(builder.field(builder.use("st"), "any"), number(builder, 1)),
                                _code_of(builder, builder.use("out")),
                                code_none(builder, loc(builder)),
                            ),
                        )
                    ),
                ),
            ),
            builder.entry(
                "jump",
                builder.eresult_ok(
                    code_type(builder),
                    _code_of(
                        builder,
                        builder.list_new(
                            lowered_object_type(builder, "linst"),
                            _br_inst(
                                builder, builder.call_method(_mod(builder), "label_of", argument(builder, "dest"))
                            ),
                        ),
                    ),
                ),
            ),
            builder.entry(
                "land",
                body(
                    builder,
                    builder.let("out", _insts_new(builder)),
                    push(
                        builder,
                        builder.use("out"),
                        _label_inst(builder, builder.call_method(_mod(builder), "label_of", argument(builder, "dest"))),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(argument(builder, "argument"), "is_some")),
                        return_method(
                            builder,
                            builder.eresult_ok(
                                code_value_type(builder),
                                code_value_no_value(builder, _code_of(builder, builder.use("out"))),
                            ),
                        ),
                    ),
                    # the carried value, loaded from the landing's slot: a value of the block's result type
                    builder.let("ty", builder.field(argument(builder, "argument"), "value")),
                    builder.let("r", _fresh(builder, _mod(builder))),
                    push(
                        builder,
                        builder.use("out"),
                        _load_inst(
                            builder,
                            loc(builder),
                            builder.use("r"),
                            builder.use("ty"),
                            _exit_slot(builder, argument(builder, "dest"), builder.use("ty")),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            code_value_type(builder),
                            code_value_of(
                                builder,
                                _code_of(builder, builder.use("out")),
                                _lval_new(builder, builder.use("ty"), builder.use("r")),
                            ),
                        )
                    ),
                ),
            ),
            structural_exits(builder)[0],
            structural_exits(builder)[1],
            # A runtime value leaving a block is carried to its landing (stored in the landing's slot there); a
            # declaration (a global's or a function's) as the value it names.
            # A value leaving a block is read now, as an operand (a place of a binding the block drops is read before
            # the drop; a declaration's stand-in as the value it names), so the landing is typed with the base type.
            tm.exit_value_hook(
                builder,
                lambda cv: _is_llvm(builder, xx(builder), cv),
                lambda cv: unwrap_method(
                    builder,
                    as_eresult(
                        builder,
                        _operand(
                            builder,
                            xx(builder),
                            loc(builder),
                            _mod(builder),
                            builder.if_else(
                                has_aspect(builder, xx(builder), code_value_value_type(builder, cv), "lgtype_m"),
                                aspect_call(
                                    builder, xx(builder), code_value_value_type(builder, cv), "lgtype_m", "base"
                                ),
                                code_value_value_type(builder, cv),
                            ),
                            cv,
                        ),
                        code_value_type(builder),
                    ),
                    builder.module_builder.types_exit_value(),
                ),
                holds=True,
            ),
            *composite_exits(builder),
            builder.entry(
                "exit",
                body(
                    builder,
                    builder.let("out", _insts_new(builder)),
                    builder.let(
                        "br",
                        _br_inst(builder, builder.call_method(_mod(builder), "label_of", argument(builder, "dest"))),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(argument(builder, "argument"), "is_some")),
                        builder.sequence(
                            append_code(builder, builder.use("out"), argument(builder, "value", "code")),
                            push(builder, builder.use("out"), builder.use("br")),
                            return_method(
                                builder, builder.eresult_ok(code_type(builder), _code_of(builder, builder.use("out")))
                            ),
                        ),
                    ),
                    # the carried value, stored in the landing's slot
                    builder.let("ty", builder.field(argument(builder, "argument"), "value")),
                    builder.let(
                        "v",
                        unwrap_method(
                            builder,
                            as_eresult(
                                builder,
                                _operand(
                                    builder,
                                    xx(builder),
                                    loc(builder),
                                    _mod(builder),
                                    builder.use("ty"),
                                    argument(builder, "value"),
                                ),
                                code_value_type(builder),
                            ),
                            code_type(builder),
                        ),
                    ),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                    push(
                        builder,
                        builder.use("out"),
                        _store_inst(
                            builder,
                            loc(builder),
                            _lval_of(builder, builder.use("v")),
                            _exit_slot(builder, argument(builder, "dest"), builder.use("ty")),
                        ),
                    ),
                    push(builder, builder.use("out"), builder.use("br")),
                    builder.return_(builder.eresult_ok(code_type(builder), _code_of(builder, builder.use("out")))),
                ),
            ),
            # A cleanup block: land, run the cleanup, continue to the next block.
            builder.entry(
                "exit_trampoline",
                body(
                    builder,
                    builder.let("out", _insts_new(builder)),
                    push(
                        builder,
                        builder.use("out"),
                        _label_inst(builder, builder.call_method(_mod(builder), "label_of", argument(builder, "key"))),
                    ),
                    append_code(builder, builder.use("out"), argument(builder, "cleanup")),
                    # a carried value moves on to the next landing's slot
                    builder.if_only(
                        builder.field(argument(builder, "argument"), "is_some"),
                        builder.sequence(
                            builder.let("ty", builder.field(argument(builder, "argument"), "value")),
                            builder.let("r", _fresh(builder, _mod(builder))),
                            push(
                                builder,
                                builder.use("out"),
                                _load_inst(
                                    builder,
                                    loc(builder),
                                    builder.use("r"),
                                    builder.use("ty"),
                                    _exit_slot(builder, argument(builder, "key"), builder.use("ty")),
                                ),
                            ),
                            push(
                                builder,
                                builder.use("out"),
                                _store_inst(
                                    builder,
                                    loc(builder),
                                    _lval_new(builder, builder.use("ty"), builder.use("r")),
                                    _exit_slot(builder, argument(builder, "next"), builder.use("ty")),
                                ),
                            ),
                        ),
                    ),
                    push(
                        builder,
                        builder.use("out"),
                        _br_inst(builder, builder.call_method(_mod(builder), "label_of", argument(builder, "next"))),
                    ),
                    builder.return_(builder.eresult_ok(code_type(builder), _code_of(builder, builder.use("out")))),
                ),
            ),
            builder.entry("drop", target_drop_body(builder)),
            # A function-level return: the value converted to the function's declared result type now, while the
            # bindings it came from are live (an owned binding moves out); the block exit carries it to the landing.
            builder.entry(
                "return_function",
                body(
                    builder,
                    builder.if_only(
                        code_value_ended(builder, argument(builder, "cv")),
                        return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(inner_field(builder, "fret"), "is_some")),
                        builder.module_builder.panic(
                            builder.string("function-level return outside a function compile")
                        ),
                    ),
                    builder.let("ft", builder.field(inner_field(builder, "fret"), "value")),
                    builder.if_only(
                        has_aspect(builder, xx(builder), builder.use("ft"), "lvoid"),
                        builder.sequence(
                            builder.if_only(
                                _is_llvm(builder, xx(builder), argument(builder, "cv")),
                                return_method(
                                    builder, error_code_value(builder, loc(builder), "void function returns a value")
                                ),
                            ),
                            return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(code_value_has_value(builder, argument(builder, "cv"))),
                        return_method(
                            builder,
                            error_code_value(
                                builder,
                                loc(builder),
                                builder.concatenate(
                                    builder.string("return without a value but the function returns "),
                                    interface_call_no_argument(
                                        builder, builder.module_builder.eval_type(), "desc", builder.use("ft")
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            unwrap_code_value_method(
                                builder,
                                as_eresult(
                                    builder,
                                    _operand(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        _mod(builder),
                                        builder.use("ft"),
                                        argument(builder, "cv"),
                                    ),
                                    code_value_type(builder),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            builder.entry(
                "stage",
                body(
                    builder,
                    builder.foreach(
                        argument(builder, "lower_values"),
                        "__l",
                        builder.if_only(
                            or_bool(
                                builder,
                                is_target_code(builder, code_value_code(builder, builder.use("__l"))),
                                builder.not_(code_value_has_value(builder, builder.use("__l"))),
                            ),
                            return_method(
                                builder,
                                error_code_value(
                                    builder,
                                    loc(builder),
                                    "llvm target: a nested stage may lower constants only",
                                ),
                            ),
                        ),
                    ),
                    builder.foreach(
                        argument(builder, "graft_values"),
                        "__g",
                        return_method(
                            builder,
                            error_code_value(builder, loc(builder), "llvm target: a nested stage may not graft"),
                        ),
                    ),
                    builder.let("__ls", builder.list_new(builder.module_builder.eval_value())),
                    builder.foreach(
                        argument(builder, "lower_values"),
                        "__l",
                        builder.push(builder.use("__ls"), code_value_value(builder, builder.use("__l"))),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            builder.call(
                                builder.eval_builtin("stage_const"),
                                builder.record(
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("tree", argument(builder, "tree")),
                                    builder.entry("lowers", builder.use("__ls")),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            builder.entry(
                "condition",
                body(
                    builder,
                    builder.return_(
                        as_eresult(
                            builder,
                            _operand(
                                builder,
                                xx(builder),
                                loc(builder),
                                _mod(builder),
                                _int_ty(builder, "i1"),
                                argument(builder, "cv"),
                            ),
                            code_value_type(builder),
                        )
                    ),
                ),
            ),
            builder.entry("if", if_hook(builder, _arms_body)),
            builder.entry(
                "loop",
                body(
                    builder,
                    builder.let("mod", _mod(builder)),
                    builder.let("out", _insts_new(builder)),
                    builder.let("head", _fresh_label(builder, builder.use("mod"))),
                    push(builder, builder.use("out"), _br_inst(builder, builder.use("head"))),
                    push(builder, builder.use("out"), _label_inst(builder, builder.use("head"))),
                    append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "body"))),
                    builder.if_only(
                        builder.not_(code_value_ended(builder, argument(builder, "body"))),
                        push(builder, builder.use("out"), _br_inst(builder, builder.use("head"))),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            builder.call(
                                builder.eval_builtin("code_value_control_ended"),
                                _code_of(builder, builder.use("out")),
                            ),
                        )
                    ),
                ),
            ),
            builder.entry("match", match_hook(builder, _arms_body)),
        )
    )
    x.append(builder.let("llvm_b", builder.define_function(builder.use("d"), "llvm")))
    x.append(
        builder.function_implementation(
            builder.use("llvm_b"),
            object_type(builder, "lcell"),
            builder.option_type_some(object_type(builder, "lmod")),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    *_mod_new_stmts(builder, target_mb.fresh_unique(builder), builder.use("arg")),
                    builder.return_(builder.use("m")),
                )
            ),
        )
    )
    _data_defs(builder, x)
    accessor(builder, x, "lparam", "ty", eval_type(builder))
    accessor(builder, x, "lparam", "ptr", string_type(builder))
    accessor(builder, x, "lparam", "parts", builder.list_type(object_type(builder, "lparam")))
    _initial_bind_impl(builder, x, "lt_int")
    _initial_bind_impl(builder, x, "lt_float")
    _initial_bind_impl(builder, x, "lt_ptr")
    _initial_bind_impl(builder, x, "lt_arr")
    _initial_bind_impl(builder, x, "lt_struct")
    _initial_bind_impl(builder, x, "lt_fn")
    _initial_bind_impl(builder, x, "lt_void")

    # The unsafe conversions, named: a pointer to another pointer type and a function to a pointer (retags, every
    # pointer being `ptr`), a pointer to an address-sized integer (`ptrtoint`, the architecture's `isize` width) and
    # one to a pointer (`inttoptr`).
    def base_of(ty_):
        return builder.if_else(
            has_aspect(builder, xx(builder), ty_, "lgtype_m"),
            aspect_call(builder, xx(builder), ty_, "lgtype_m", "base"),
            ty_,
        )

    def lptr(ty_):
        return has_aspect(builder, xx(builder), base_of(ty_), "lptr")

    def in_memory(ty_):
        # An in-memory global (`global(T)`): its reference is a pointer to its storage.
        return and_bool(
            builder,
            has_aspect(builder, xx(builder), ty_, "lgtype_m"),
            aspect_call(builder, xx(builder), ty_, "lgtype_m", "mem"),
        )

    def ptr_src(ty_):
        return or_bool(builder, lptr(ty_), in_memory(ty_))

    def lfn(ty_):
        return has_aspect(builder, xx(builder), base_of(ty_), "lfn")

    def laddr(ty_):
        return and_bool(
            builder,
            has_aspect(builder, xx(builder), base_of(ty_), "lint"),
            builder.equal(
                aspect_call(builder, xx(builder), base_of(ty_), "lint", "bits"),
                builder.field(lower_use(builder, "arch"), "isize", "bits"),
            ),
        )

    def fn_ref(cv, to):
        # A function dependency's symbol (by identity; its unit joins the assembly) is the pointer; a declared function
        # (a global naming its symbol) is its symbol; any other function is a reference (as in a global initializer,
        # where there is no module to emit into): the same reference under the pointer type.
        st = code_value_value_type(builder, cv)

        def dep(f):
            return aspect_call(builder, xx(builder), st, "lfdep_m", f)

        return builder.module_builder.labeled(
            "fr",
            builder.sequence(
                builder.if_only(
                    has_aspect(builder, xx(builder), st, "lfdep_m"),
                    builder.sequence(
                        # the dependency's unit is compiled already (its cell); a reference records the cell in the
                        # builder's uses (the assembler takes the unit from it) and is the symbol by identity; the
                        # body's compile errors are this reference's
                        builder.let("__fc", dep("cell")),
                        builder.if_only(
                            builder.not_(
                                builder.equal(
                                    builder.field(
                                        builder.call_method(builder.use("__fc"), "errs", builder.tuple()), "len"
                                    ),
                                    builder.int_of(0),
                                )
                            ),
                            builder.module_builder.return_to(
                                "fr",
                                builder.eresult_errors(
                                    code_value_type(builder),
                                    builder.call_method(builder.use("__fc"), "errs", builder.tuple()),
                                ),
                            ),
                        ),
                        builder.call_method(
                            _xmod(builder),
                            "use_cell",
                            builder.record(
                                builder.entry("cell", builder.use("__fc")), builder.entry("loc", loc(builder))
                            ),
                        ),
                        builder.module_builder.return_to(
                            "fr",
                            ok_code_value(
                                builder,
                                code_value_of(
                                    builder,
                                    code_value_code(builder, cv),
                                    _lval_new(builder, to, builder.concatenate(builder.string("@"), dep("sym"))),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    has_aspect(builder, xx(builder), st, "lgtype_m"),
                    builder.module_builder.return_to(
                        "fr",
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                code_value_code(builder, cv),
                                _lval_new(builder, to, aspect_call(builder, xx(builder), st, "lgtype_m", "ref")),
                            ),
                        ),
                    ),
                ),
                builder.module_builder.return_to(
                    "fr",
                    ok_code_value(
                        builder,
                        code_value_of(
                            builder,
                            code_value_code(builder, cv),
                            _lval_new(builder, to, _lv_ref(builder, _lval_of(builder, cv))),
                        ),
                    ),
                ),
            ),
        )

    def loaded(cv, make):
        # The value as its base type (a global or constant reference cast to its base: a load, or the reference as
        # a plain value), then converted.
        return tm.loaded_as(builder, base_of(code_value_value_type(builder, cv)), cv, make)

    def ptr_cast(cv, to):
        # An in-memory global's address is its reference under the pointer type (no load); anything else is the
        # pointer value retagged.
        return builder.if_else(
            in_memory(code_value_value_type(builder, cv)),
            ok_code_value(
                builder,
                code_value_of(
                    builder,
                    code_value_code(builder, cv),
                    _lval_new(
                        builder,
                        to,
                        aspect_call(builder, xx(builder), code_value_value_type(builder, cv), "lgtype_m", "ref"),
                    ),
                ),
            ),
            loaded(cv, lambda v: retag_code_value(builder, v, to, _xmod(builder))),
        )

    target_mb.named_conversion(builder, x, "ptr_cast_b", "llvm.ptr_cast", ptr_src, lptr, ptr_cast)
    target_mb.named_conversion(
        builder,
        x,
        "fn_to_ptr_b",
        "llvm.fn_to_ptr",
        lambda t_: or_bool(builder, lfn(t_), has_aspect(builder, xx(builder), t_, "lfdep_m")),
        lptr,
        fn_ref,
    )

    # The address of an aggregate place (a struct or array binding, field or element: it lives in memory) under a
    # pointer type; an aggregate value not in memory (a register) has none.
    def aggregate(ty_):
        return or_bool(
            builder, has_aspect(builder, xx(builder), ty_, "lstruct"), has_aspect(builder, xx(builder), ty_, "larr")
        )

    def addr_of(cv, to):
        return builder.if_else(
            _lv_is_mem(builder, _lval_of(builder, cv)),
            ok_code_value(
                builder,
                code_value_of(
                    builder,
                    code_value_code(builder, cv),
                    _lval_new(builder, to, _lv_mem(builder, _lval_of(builder, cv))),
                ),
            ),
            error_code_value(builder, loc(builder), "llvm.addr_of: the value is not in memory"),
        )

    target_mb.named_conversion(builder, x, "addr_of_b", "llvm.addr_of", aggregate, lptr, addr_of)
    # A pointer value under a function type (a retag): calling it is an indirect call through the address.
    target_mb.named_conversion(
        builder,
        x,
        "ptr_to_fn_b",
        "llvm.ptr_to_fn",
        lptr,
        lfn,
        lambda cv, to: loaded(cv, lambda v: retag_code_value(builder, v, to, _xmod(builder))),
    )

    # `num_cast`: the C conversion between numeric types, named once at the site instead of per rule: integers wrap
    # (truncate, or extend by the source's signedness), floats truncate toward zero into integers, integers and
    # floats round into floats; a constant converts losslessly or not at all.
    def numeric(ty_):
        return or_bool(
            builder, has_aspect(builder, xx(builder), ty_, "lint"), has_aspect(builder, xx(builder), ty_, "lfloat")
        )

    def num_src(ty_):
        return or_bool(builder, is_const(builder, xx(builder), ty_), numeric(base_of(ty_)))

    def num_cast(cv, to):
        v = builder.use("__nv")
        st = builder.use("__st")

        def when(cond, result):
            return builder.if_only(cond, builder.module_builder.return_to("n", result))

        return builder.module_builder.labeled(
            "n",
            builder.sequence(
                builder.if_only(
                    is_const(builder, xx(builder), code_value_value_type(builder, cv)),
                    builder.module_builder.return_to("n", cast_value(builder, xx(builder), loc(builder), to, cv)),
                ),
                builder.let("__pty", base_of(code_value_value_type(builder, cv))),
                builder.let(
                    "__bv",
                    unwrap_code_value_method(
                        builder, cast_value(builder, xx(builder), loc(builder), builder.use("__pty"), cv)
                    ),
                ),
                # The operand as an SSA value (a place is loaded).
                builder.let(
                    "__nv",
                    unwrap_code_value_method(
                        builder,
                        as_eresult(
                            builder,
                            target_mb.ssa(builder, xx(builder), loc(builder), _xmod(builder), builder.use("__bv")),
                            code_value_type(builder),
                        ),
                    ),
                ),
                builder.let("__st", code_value_value_type(builder, v)),
                builder.if_only(
                    and_bool(
                        builder,
                        has_aspect(builder, xx(builder), st, "lint"),
                        has_aspect(builder, xx(builder), to, "lint"),
                    ),
                    builder.sequence(
                        builder.let("__sb", code_value_bits(builder, st, "lint")),
                        builder.let("__tb", aspect_call(builder, xx(builder), to, "lint", "bits")),
                        when(
                            builder.equal(builder.use("__sb"), builder.use("__tb")),
                            retag_code_value(builder, v, to, _xmod(builder)),
                        ),
                        when(
                            builder.module_builder.operator_gt(builder.use("__sb"), builder.use("__tb")),
                            _conv(builder, builder.string("trunc"), v, to),
                        ),
                        builder.module_builder.return_to(
                            "n",
                            _conv(
                                builder,
                                builder.if_else(
                                    aspect_call(builder, xx(builder), st, "lint", "signed"),
                                    builder.string_constant("sext"),
                                    builder.string_constant("zext"),
                                ),
                                v,
                                to,
                            ),
                        ),
                    ),
                ),
                when(
                    and_bool(
                        builder,
                        has_aspect(builder, xx(builder), st, "lfloat"),
                        has_aspect(builder, xx(builder), to, "lint"),
                    ),
                    _conv(
                        builder,
                        builder.if_else(
                            aspect_call(builder, xx(builder), to, "lint", "signed"),
                            builder.string_constant("fptosi"),
                            builder.string_constant("fptoui"),
                        ),
                        v,
                        to,
                    ),
                ),
                when(
                    and_bool(
                        builder,
                        has_aspect(builder, xx(builder), st, "lint"),
                        has_aspect(builder, xx(builder), to, "lfloat"),
                    ),
                    _conv(
                        builder,
                        builder.if_else(
                            aspect_call(builder, xx(builder), st, "lint", "signed"),
                            builder.string_constant("sitofp"),
                            builder.string_constant("uitofp"),
                        ),
                        v,
                        to,
                    ),
                ),
                builder.let("__fb", code_value_bits(builder, st, "lfloat")),
                builder.let("__ftb", aspect_call(builder, xx(builder), to, "lfloat", "bits")),
                when(
                    builder.equal(builder.use("__fb"), builder.use("__ftb")),
                    retag_code_value(builder, v, to, _xmod(builder)),
                ),
                when(
                    builder.module_builder.operator_gt(builder.use("__fb"), builder.use("__ftb")),
                    _conv(builder, builder.string("fptrunc"), v, to),
                ),
                builder.module_builder.return_to("n", _conv(builder, builder.string("fpext"), v, to)),
            ),
        )

    target_mb.named_conversion(builder, x, "num_cast_b", "llvm.num_cast", num_src, numeric, num_cast)
    target_mb.named_conversion(
        builder,
        x,
        "ptr_to_int_b",
        "llvm.ptr_to_int",
        lptr,
        laddr,
        lambda cv, to: loaded(cv, lambda v: _conv(builder, builder.string("ptrtoint"), v, to)),
    )
    target_mb.named_conversion(
        builder,
        x,
        "int_to_ptr_b",
        "llvm.int_to_ptr",
        laddr,
        lptr,
        lambda cv, to: _conv(builder, builder.string("inttoptr"), cv, to),
    )
    # The type and dependency factories as const functions: constants in, constants out; the host
    # functions (`h_<name>`) are for other libraries' host code.
    lfield_spec = (
        "tuple",
        ("obj", builder.lower(tm.object_type(builder, "lfield"))),
        builder.lower(tm.object_type(builder, "lfield")),
    )
    tm.const_factory(
        builder,
        x,
        "field_b",
        "llvm.field",
        builder.use("c_field"),
        ("rec", [("key", "key"), ("ty", "type")]),
        result=("obj", tm.lower_times(builder, tm.object_type(builder, "lfield"), 2)),
    )
    for name, spec in [
        ("ptr", "type"),
        ("tuple", ("tuple", "type", tm.eval_type(builder))),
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
                    ("len", ("tuple", "key", builder.module_builder.types_constkey())),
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
                    ("tail", ("obj", builder.lower(tm.object_type(builder, "ltail")))),
                ],
            ),
        ),
        ("fn", ("rec", [("params", ("tuple", "type", tm.eval_type(builder))), ("ret", "type")])),
        (
            "fn_varargs",
            ("rec", [("params", ("tuple", "type", tm.eval_type(builder))), ("ret", "type")]),
        ),
        (
            "fn_throws",
            ("rec", [("params", ("tuple", "type", tm.eval_type(builder))), ("ret", "type"), ("throws", "type")]),
        ),
    ]:
        tm.const_factory(builder, x, name + "_b", "llvm." + name, builder.use("c_" + name), spec, result="type")
    # `range(elem)`: the range constructor's lowering wrapper (its function value in a body).
    tm.const_factory(builder, x, "range_b", "llvm.range", builder.use("c_range"), "type", result="wrapper")
    tm.record_implementation_const_function(builder, x, "llvm")
    x.append(builder.finish(builder.use("d")))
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
    defs.append(builder.entry("new", builder.field(builder.use("llvm_b"), "func")))
    defs.append(builder.entry("mod_t", object_type(builder, "lmod")))
    # the SipHash key block's identity (the module object's `siphash_key`)
    defs.append(builder.entry("sip_key_id", builder.use("sip_key_id")))
    defs.append(builder.entry("c_sip_dep", builder.use("c_sip_dep")))
    defs.append(builder.entry("c_fails_new", builder.use("c_fails_new")))
    defs.append(builder.entry("c_deps_check", builder.use("c_deps_check")))
    # the type and integer interface ids, for a type delegating a chosen set of an llvm integer's aspects (enum)
    defs.append(builder.entry("type_id", builder.use("ltype_id")))
    defs.append(builder.entry("int_id", builder.use("lint_id")))
    # the float type of a format, for an architecture extension's further formats
    defs.append(builder.entry("h_float", builder.use("c_float")))
    # the extern type with attributes and metadata, for an architecture extension's imports
    defs.append(builder.entry("h_extern_t", builder.use("c_extern_t")))
    defs.append(builder.entry("meta_other_t", builder.field(builder.use("meta"), "other_t")))
    defs.append(builder.entry("arch", builder.use("arch")))
    defs.append(builder.entry("meta_t", object_type(builder, "lmeta")))
    defs.append(builder.entry("meta_other", builder.use("lm_other")))
    defs.append(builder.entry("meta_new", builder.field(builder.use("lmeta"), "new")))
    defs.append(builder.entry("field_t", object_type(builder, "lfield")))
    defs.append(builder.entry("init_t", object_type(builder, "linit_u")))
    defs.append(builder.entry("init_count", builder.use("h_init_count")))
    # function keys and the function pointer table dependency over them, for libraries' host code (vtables)
    defs.append(builder.entry("fn_key", builder.use("h_fn_key")))
    defs.append(builder.entry("dep_key", builder.use("h_dep_key")))
    defs.append(builder.entry("key_fn", builder.use("h_key_fn")))
    defs.append(builder.entry("fnptr_dep_keys", builder.use("c_fnptr_dep_keys")))
    defs.append(builder.entry("fnkey_t", object_type(builder, "lfkey")))
    for form in INIT_FORMS:
        defs.append(builder.entry("init_" + form, builder.use("lin_" + form)))
    for name in passthrough[1:]:
        # A dependency factory is a host function (its result is a declaration: a type naming its symbol, a host
        # value); a type factory stays a const function, so its result is a type for `as` in host code.
        defs.append(
            builder.entry(
                name,
                (
                    builder.use("c_" + name)
                    if name in DEP_FACTORIES
                    else builder.field(builder.use(name + "_b"), "func")
                ),
            )
        )
        defs.append(builder.entry("h_" + name, builder.use("c_" + name)))
    for name in CONV_NAMES + coro.CONST_FNS:
        defs.append(builder.entry(name, builder.field(builder.use(name + "_b"), "func")))
    for name in UNION_EXPORTS:
        defs.append(builder.entry(name, builder.use("h_" + name)))
    for obj in [
        "lt_int",
        "lt_void",
        "lloop_t",
        "ltrap_t",
        "lt_asm",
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
        "lthrow_t",
    ]:
        defs.append(builder.entry(obj + "_new", builder.field(builder.use(obj), "new")))
    x.append(builder.return_(builder.record(*defs)))

    # The type objects and hooks are made at the stage above: lowered, their constructors (callable types) are the
    # functions this host-facing level calls (`lty`, `mk_arg`); at one level a constructor is a type, not callable.
    dep_fields = [
        ("name", string_type(builder)),
        ("params", builder.list_type(string_type(builder))),
        ("ty", eval_type(builder)),
        ("body", builder.module_builder.types_expr()),
    ]
    # (name, fields, result type)
    SIP_FACTORIES = [
        ("func_dep", dep_fields, builder.module_builder.eval_value()),
        ("func_dep_strict", dep_fields, builder.module_builder.eval_value()),
        ("func_declare", dep_fields[:3], builder.module_builder.eval_value()),
        ("coro_dep", dep_fields, coro.co_result_t(builder)),
    ]
    y = []
    y.append(builder.let("k", builder.lower(builder.module_builder.sequence(x))))
    # the module's SipHash cell: its unit compiled now, once
    y.append(builder.let("sip_cell", builder.call(builder.field(builder.use("k"), "c_sip_dep"), builder.tuple())))
    # the module's record of failed dependencies, given to the factories with the SipHash cell (`deps_check`)
    y.append(builder.let("fails_reg", builder.call(builder.field(builder.use("k"), "c_fails_new"), builder.tuple())))
    exported = []
    for spec in LLVM_INT_SPECS:
        exported.append(spec.name)
        y.append(
            builder.let(
                spec.name,
                lowered_type_instance(
                    builder,
                    "lt_int",
                    builder.record(
                        builder.entry("bits", builder.int_of(spec.bits)),
                        builder.entry("signed", builder.boolean(spec.signed)),
                        builder.entry("min", builder.number(spec.min)),
                        builder.entry("max", builder.number(spec.max)),
                    ),
                ),
            )
        )
    # the architecture's parameters (llvm_arch.py: the pointer width), for libraries sizing pointers
    exported.append("arch")
    y.append(builder.let("arch", builder.field(builder.use("k"), "arch")))
    # the address-sized integers (`size_t`, `ssize_t`): the architecture's, the same types as the integers of
    # their width
    for name in ["usize", "isize"]:
        exported.append(name)
        y.append(
            builder.let(name, lowered_type_instance(builder, "lt_int", builder.field(builder.use("k"), "arch", name)))
        )
    for bits, ir, int_bound in [(32, "float", 2.0**24), (64, "double", 2.0**53)]:
        exported.append("f" + str(bits))
        fmt = float_fmt(builder, bits, ir, bits // 8, int_bound, False, None)
        y.append(builder.let("f" + str(bits), builder.call(builder.field(builder.use("k"), "h_float"), fmt)))
    exported.append("void")
    y.append(builder.let("void", lowered_type_instance(builder, "lt_void", builder.tuple())))
    exported.append("unit")
    y.append(builder.let("unit", lowered_type_instance(builder, "lunit", builder.tuple())))
    exported.append("loop")
    # `loop`: the endless loop's lowering wrapper (iterated where it arrives lowered), like `trap`.
    y.append(
        builder.let(
            "loop", target_mb.lower_wrapper(builder, lowered_type_instance(builder, "lloop_t", builder.tuple()))
        )
    )
    exported.append("trap")
    y.append(
        builder.let(
            "trap", target_mb.lower_wrapper(builder, lowered_type_instance(builder, "ltrap_t", builder.tuple()))
        )
    )
    y.append(builder.let("d", builder.define()))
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
        ]
    )
    y.append(builder.option_type_let())
    y.append(builder.let("mod_o", builder.define_object(builder.use("d"), "llvm module")))
    y.append(
        builder.object_implementation(
            builder.use("mod_o"), builder.record(builder.entry("m", builder.field(builder.use("k"), "mod_t")))
        )
    )
    y.append(
        builder.method_implementation(
            builder.use("mod_o"),
            "render",
            builder.tuple(),
            # the assembly's eresult as the builder's; module-level code, which may throw, unwraps it
            # (`target_mb.module_must`)
            builder.option_type_some(
                builder.call(
                    builder.module_builder.types_eresult(), render_t(builder, builder.field(builder.use("k"), "meta_t"))
                )
            ),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "m"), "render", builder.tuple())),
        )
    )
    y.append(
        builder.method_implementation(
            builder.use("mod_o"),
            "m",
            builder.tuple(),
            builder.option_type_some(builder.field(builder.use("k"), "mod_t")),
            builder.module_builder.option_none_type(),
            builder.stage(inner_field(builder, "m")),
        )
    )
    y.append(
        builder.method_implementation(
            builder.use("mod_o"),
            "meta",
            builder.field(builder.use("k"), "meta_t"),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "m"), "meta", builder.use("arg"))),
        )
    )
    y.append(
        builder.method_implementation(
            builder.use("mod_o"),
            "null",
            builder.tuple(),
            builder.option_type_some(builder.module_builder.eval_value()),
            builder.module_builder.option_none_type(),
            builder.stage(_kglobal(builder, builder.string("null"), _kptr(builder, builder.lower_use("void")), False)),
        )
    )
    y.append(
        builder.method_implementation(
            builder.use("mod_o"),
            "cstr",
            string_type(builder),
            builder.option_type_some(builder.module_builder.eval_value()),
            builder.module_builder.option_none_type(),
            builder.stage(
                _kglobal(
                    builder,
                    builder.call_method(inner_field(builder, "m"), "add_cstr", builder.use("arg")),
                    _kptr(builder, builder.lower_use("u8")),
                    False,
                )
            ),
        )
    )
    # The module's SipHash key block (two zeroed i64 `values.hash` reads) as the alloc dependency defining it, so
    # an app seeds the same block: dependencies are identified by id, never by name.
    y.append(
        builder.method_implementation(
            builder.use("mod_o"),
            "siphash_key",
            builder.tuple(),
            builder.option_type_some(builder.module_builder.eval_value()),
            builder.module_builder.option_none_type(),
            builder.stage(
                target_mb.lower_wrapper(
                    builder,
                    builder.call(
                        builder.field(builder.lower_use("k"), "ladep_new"),
                        builder.record(
                            builder.entry("id", builder.field(builder.lower_use("k"), "sip_key_id")),
                            builder.entry("name", builder.string("siphash_key")),
                            builder.entry(
                                "ty",
                                builder.call(
                                    builder.field(builder.lower_use("k"), "h_array"),
                                    builder.record(
                                        builder.entry("elem", builder.lower_use("i64")),
                                        builder.entry("count", builder.int_of(2)),
                                    ),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        )
    )
    mod_t = builder.field(builder.use("mod_o"), "type")
    init_t = builder.field(builder.use("k"), "init_t")
    for factory in DATA_FACTORIES:
        konst = factory.startswith("const")
        if factory.endswith("_list"):
            target_mb.function_definition(
                builder,
                y,
                "llvm",
                factory,
                builder.record(
                    builder.entry("mod", mod_t),
                    builder.entry("name", string_type(builder)),
                    builder.entry("elem", eval_type(builder)),
                    builder.entry("values", init_t),
                ),
                builder.module_builder.eval_value(),
            )
            target_mb.function_implementation(
                builder,
                y,
                factory,
                body(
                    builder,
                    builder.let(
                        "count",
                        builder.call(builder.field(builder.lower_use("k"), "init_count"), argument(builder, "values")),
                    ),
                    builder.return_(
                        builder.call_method(
                            builder.call_method(argument(builder, "mod"), "m", builder.tuple()),
                            "data",
                            builder.record(
                                builder.entry("konst", builder.boolean(konst)),
                                builder.entry("name", argument(builder, "name")),
                                builder.entry(
                                    "ty",
                                    builder.module_builder.as_(
                                        builder.call(
                                            builder.field(builder.lower_use("k"), "lt_arr_new"),
                                            builder.record(
                                                builder.entry("elem", argument(builder, "elem")),
                                                builder.entry("count", builder.use("count")),
                                            ),
                                        ),
                                        eval_type(builder),
                                    ),
                                ),
                                builder.entry("init", argument(builder, "values")),
                            ),
                        )
                    ),
                ),
            )
        else:
            target_mb.function_definition(
                builder,
                y,
                "llvm",
                factory,
                builder.record(
                    builder.entry("mod", mod_t),
                    builder.entry("name", string_type(builder)),
                    builder.entry("ty", eval_type(builder)),
                    builder.entry("init", init_t),
                ),
                builder.module_builder.eval_value(),
            )
            target_mb.function_implementation(
                builder,
                y,
                factory,
                body(
                    builder,
                    builder.return_(
                        builder.call_method(
                            builder.call_method(argument(builder, "mod"), "m", builder.tuple()),
                            "data",
                            builder.record(
                                builder.entry("konst", builder.boolean(konst)),
                                builder.entry("name", argument(builder, "name")),
                                builder.entry("ty", argument(builder, "ty")),
                                builder.entry("init", argument(builder, "init")),
                            ),
                        )
                    ),
                ),
            )
    # The dependency factories that compile a body (`func_dep`, `func_declare` whose `func_impl` does) take the
    # module's SipHash cell: these wrap the host functions over it.
    for name, fields, ret in SIP_FACTORIES:
        _fn_def(builder, y, name, builder.record(*[builder.entry(f, ft) for f, ft in fields]), ret)
        if name in MODULE_THROWING_FACTORIES:
            target_mb.function_module_throws(builder, name)
        function_implementation(
            builder,
            y,
            name,
            body(
                builder,
                builder.return_(
                    builder.call(
                        builder.field(builder.lower_use("k"), "h_" + name),
                        builder.record(
                            *[builder.entry(f, argument(builder, f)) for f, _ in fields],
                            builder.entry("sip", lower_use(builder, "sip_cell")),
                            builder.entry("fails", lower_use(builder, "fails_reg")),
                        ),
                    )
                ),
            ),
        )
    # `deps_check(())`: every function dependency of this compile whose body failed (each also fails at its first
    # use), its errors thrown at once: a library's coverage app instantiates it and calls this.
    _fn_def(builder, y, "deps_check", builder.tuple(), builder.tuple())
    target_mb.function_module_throws(builder, "deps_check")
    function_implementation(
        builder,
        y,
        "deps_check",
        body(
            builder,
            builder.return_(
                builder.call(
                    builder.field(builder.lower_use("k"), "c_deps_check"),
                    builder.record(builder.entry("fails", lower_use(builder, "fails_reg"))),
                )
            ),
        ),
    )
    _declaration_fns(builder, y)
    exc.y_defs(builder, y, exported)
    coro.y_defs(builder, y, exported, builder.field(builder.use("mod_o"), "type"))
    y.append(builder.let("llvm_b", builder.define_function(builder.use("d"), "llvm")))
    y.append(
        builder.function_implementation(
            builder.use("llvm_b"),
            builder.tuple(),
            builder.option_type_some(builder.field(builder.use("mod_o"), "type")),
            builder.module_builder.option_none_type(),
            builder.stage(
                construct_with(
                    builder,
                    "mod_o",
                    builder.record(
                        builder.entry(
                            "m",
                            builder.call(builder.field(builder.lower_use("k"), "new"), lower_use(builder, "sip_cell")),
                        )
                    ),
                )
            ),
        )
    )
    y.append(builder.finish(builder.use("d")))
    ydefs = []
    ydefs.append(builder.entry("new", builder.field(builder.use("llvm_b"), "func")))
    for factory in DATA_FACTORIES:
        ydefs.append(builder.entry(factory, builder.field(builder.use(factory + "_b"), "func")))
    ydefs.append(builder.entry("mod_t", builder.field(builder.use("mod_o"), "type")))
    for name in META_EXPORTS:
        ydefs.append(builder.entry(name, builder.field(builder.use("k"), name)))
    for name in FNKEY_EXPORTS:
        ydefs.append(builder.entry(name, builder.field(builder.use("k"), name)))
    for name in INIT_EXPORTS:
        ydefs.append(builder.entry(name, builder.field(builder.use("k"), name)))
    for name in (
        passthrough
        + ["h_" + n for n in passthrough[1:]]
        + CONV_NAMES
        + coro.CONST_FNS
        + ["type_id", "int_id", "h_float", "h_extern_t", "meta_other_t"]
        + UNION_EXPORTS
    ):
        base = name[2:] if name.startswith("h_") else name
        ydefs.append(
            builder.entry(
                name,
                (
                    builder.use(base)
                    if base in [n for n, _, _ in SIP_FACTORIES]
                    else builder.field(builder.use("k"), name)
                ),
            )
        )
    ydefs.append(builder.entry("deps_check", builder.use("deps_check")))
    for name in exported:
        ydefs.append(builder.entry(name, builder.use(name)))
    y.append(builder.return_(builder.record(*ydefs)))
    top = []
    top.append(builder.let("k", builder.lower(builder.module_builder.sequence(y))))
    exports = []
    for name in ["new", "mod_t"]:
        exports.append(builder.entry(name, builder.field(builder.use("k"), name)))
    for name in META_EXPORTS:
        exports.append(builder.entry(name, builder.field(builder.use("k"), name)))
    for name in FNKEY_EXPORTS:
        exports.append(builder.entry(name, builder.field(builder.use("k"), name)))
    for name in INIT_EXPORTS:
        exports.append(builder.entry(name, builder.field(builder.use("k"), name)))
    for factory in DATA_FACTORIES:
        exports.append(builder.entry(factory, builder.field(builder.use("k"), factory)))
    exports.append(builder.entry("deps_check", builder.field(builder.use("k"), "deps_check")))
    for name in (
        passthrough
        + ["h_" + n for n in passthrough[1:]]
        + CONV_NAMES
        + coro.CONST_FNS
        + ["type_id", "int_id", "h_float", "h_extern_t", "meta_other_t"]
        + UNION_EXPORTS
    ):
        exports.append(builder.entry(name, builder.field(builder.use("k"), name)))
    for name in exported:
        exports.append(builder.entry(name, builder.field(builder.use("k"), name)))
    top.append(builder.return_(builder.record(*exports)))
    return top
