"""llvm_ir_22.atz: the LLVM IR target (types, values, module rendering, global data factories).

Conversions: `as` only converts losslessly and never between pointer types or between pointers and integers; a pointer
type casts from itself only. `i1` is the bool (what comparisons yield and `if` reads): it casts from itself and from a
bool constant (`true as i1`) only, never from a number, and no integer type casts from it. The unsafe conversions are
named constant functions taking `{value, to}`: `pointer_cast` (pointer to another pointer type, a retag; an in-memory
global to a pointer type: its address), `function_to_pointer` (a function under a pointer type: a declared function's
symbol, a function dependency's, defined in the module on first use, or a function reference), `pointer_to_function` (a
pointer value under a function type: a call of it is an indirect call), `address_of` (the address of a place in memory:
a binding, field or element holding a struct, an array, a number or a pointer), `pointer_to_integer` (`ptrtoint` to the
address-sized `isize`), `integer_to_pointer` (`inttoptr` from one) and `numeric_cast` (the C numeric conversion:
integers wrap, floats truncate into integers, anything rounds into a float; a constant must convert losslessly). The
lossy numeric conversions are also methods on values (`wrap`, `trunc`, `to_float`), each naming one rule. Binary
operators (not shifts) over two numeric types widen losslessly to the type holding the other (`target_builder.num_op`);
signed with unsigned and an integer too wide for the float are errors; a number constant takes the other operand's type.
A null of a given pointer type is `reference_function({ref: "null", type})`; a global's address is `pointer_cast({value:
g, to: ptr(element)})` in target code (its symbol is minted, so a reference is never spelled from the hint).
Declarations (`extern_function`, `internal_function`, `export_function`, `export_attributes_function`,
`reference_function`, the module's `null` and `c_string`, the data factories' results) are host values: the lowering
wrapper (`eval.lower_empty`) over the llvm type naming the symbol (`type_global` with its `ref`, `type_extern` with its
name), an empty of that type once lowered into an llvm body. Internal symbols are minted per module from a hint; only
externs and exported functions carry user names (the C entry point is a platform layer's export, registry.py
`PLATFORMS`). An extern's type (`host_extern_type`) may carry further IR attributes of its declaration and metadata
(`other`) the render adds to its meta once per used extern (an architecture extension's imports: llvm_wasm32.atz);
`export_attributes_function` is `export_function` with further IR function attributes. Dependencies
(`function_dependency`, `allocation_dependency`, `data_dependency`, `c_string_dependency`,
`function_pointer_dependency_keys`: a constant table of function pointers, the vtables of interface_llvm.atz and
closure_llvm.atz) are identified by the instance, never by name: two libraries naming a dependency alike define two
items. The module's SipHash key block is reached through `module.siphash_key()`.

Integers are `i1` (the bool), `i8` to `i64`, `u8` to `u64` (the register targets' shared set) and llvm's own `i128` (a
constant of it is a number literal within ±2^53, as for every integer); `usize` and `isize` are the address-sized ones
of the architecture (llvm_arch.py, imported once: the pointer width; exported as `arch`), the integers of that width.
The render names neither the target triple nor the data layout (both the triple's): the platform layer building it does.
Floats are `f32` and `f64`; a float type is made from its format, data (`float_format`: its bits, IR name, size, integer
bound, strictness and hex literal layout; `host_float(fmt)`), so an architecture extension adds its own
(llvm_x86_64.atz's `f80`). A strict function (`internal_strict_function`, `export_strict_function`,
`function_dependency_strict`) is `strictfp`: its float operations and conversions are constrained intrinsics (dynamic
rounding, strict exceptions; `fneg` stays) and its calls `strictfp`, and a strict format's arithmetic and conversions
compile only there. `asm_function({text, constraints, type, indirect})` is inline asm callable as the function type
`type`, `indirect` the parameter indices bound to `*m` constraints (their pointee as `elementtype`).
`atomic_function({kind, op, ordering, failure, type})` is an atomic instruction as a callable of the function type
`type`: `kind` `load` (`(ptr) -> T`), `store` (`(ptr, T) -> void`), `rmw` (`(ptr, T) -> T`, the old value, `op` one of
add, sub, xchg, and, or, xor), `cmpxchg` (`(ptr, T, T) -> T`, the old value: the store happened when it equals the
compared one; `failure` the failed exchange's ordering) or `fence` (`() -> void`), `T` an integer of 8 bits or more,
`ordering` one of monotonic, acquire, release, acq_rel, seq_cst."""

import functools


from collections import namedtuple

from ..core import elem_view, errs, meta, source_map, values
from .. import target_builder
from . import coroutine, exception, llvm_arch
from ..target_builder import (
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
NUMERIC_INTERFACES = ("aspect_integer", "aspect_float", "aspect_llvm_type")


def _function_definition(builder, out, name, argument_type, result_type):
    return target_builder.function_definition(builder, out, "llvm", name, argument_type, result_type)


RANGE_METHODS = target_builder.ITERATOR_METHODS


def _siphash_type(builder):
    """The SipHash function's type, in a body binding `siphash_i64` and `sh_i32`: (i64, i64, i64) -> i32."""
    return construct(
        builder,
        "type_function",
        builder.entry(
            "parameters",
            builder.list_new(
                eval_type(builder), builder.use("siphash_i64"), builder.use("siphash_i64"), builder.use("siphash_i64")
            ),
        ),
        builder.entry("return_type", builder.use("sh_i32")),
        builder.entry("variadic", builder.boolean(False)),
        builder.entry("throws", builder.option_none(eval_type(builder))),
    )


def _unwrap_string(builder, result):
    """The `ok` of `result` in a hook yielding `eresult(str)` (the function compile): its errors are the hook's
    result."""
    return unwrap_method(builder, result, string_type(builder))


def _llvm_value_type(builder):
    return object_type(builder, "llvm_value")


# The fixed debug metadata nodes !0..!5 of every module: line tables only, over the one "file" frames.json whose
# line numbers are frame indices plus one (line 0 is "no location" in DWARF).
DEBUG_HEADER = [
    'distinct !DICompileUnit(language: DW_LANG_C, file: !3, producer: "alligatorus", isOptimized: false, '
    "runtimeVersion: 0, emissionKind: LineTablesOnly)",
    '!{i32 7, !"Dwarf Version", i32 5}',
    '!{i32 2, !"Debug Info Version", i32 3}',
    '!DIFile(filename: "frames.json", directory: "")',
    "!DISubroutineType(types: !5)",
    "!{null}",
]


def _llvm_module_type(builder):
    return object_type(builder, "llvm_module")


def _struct_tail_option_type(builder):
    return builder.call(builder.module_builder.types_option(), object_type(builder, "struct_tail"))


def _llvm_module_option_type(builder):
    return builder.call(builder.module_builder.types_option(), object_type(builder, "llvm_module"))


META_EXPORTS = ["metadata_type", "metadata_other", "metadata_new"]

# Function keys and the function pointer table dependency over them (`_fnptr_dep_fns`), for libraries' host code.
FUNCTION_KEY_EXPORTS = [
    "function_key",
    "dependency_key",
    "key_function",
    "function_pointer_dependency_keys",
    "function_key_type",
]


def render_type(builder, metadata_type, *extra):
    """A render's type (`ir`, `libraries`, `meta` of `metadata_type`, `frames`), with the fields `extra` after them."""
    return builder.record(
        builder.entry("ir", string_type(builder)),
        builder.entry("libraries", builder.list_type(string_type(builder))),
        builder.entry("meta", builder.list_type(metadata_type)),
        builder.entry("frames", string_type(builder)),
        *extra,
    )


DATA_FACTORIES = ["const_list", "global_list", "constant_definition", "global_variable_definition"]

# The dependency factories whose errors are the module's (`fn_module_throws`): a coroutine's body compiles at its
# definition and yields types (its frame) the module needs at once, so there is no later use to report them at.
MODULE_THROWING_FACTORIES = ["coroutine_dependency"]

DEPENDENCY_FACTORIES = [
    "function_dependency",
    "function_dependency_strict",
    "coroutine_dependency",
    "function_declare",
    "function_implementation",
    "allocation_dependency",
    "data_dependency",
    "c_string_dependency",
]

# The integer types: the register targets' shared ones (target_builder.INT_SPECS) and llvm's own i128 (on every
# architecture: LLVM legalizes it as a pair of its 64-bit registers, on wasm32 too).
LLVM_INTEGER_SPECIFICATIONS = INT_SPECS + [IntSpec("i128", 128, True, -(2.0**127), 2.0**127 - 1)]

LlvmPrimitive = namedtuple("LlvmPrimitive", ["llvm", "ir", "host", "bits", "signed", "is_float"])

LLVM_PRIMITIVES = [
    LlvmPrimitive("i8", "i8", "byte", 8, True, False),
    LlvmPrimitive("u8", "i8", "ubyte", 8, False, False),
    LlvmPrimitive("i16", "i16", "short", 16, True, False),
    LlvmPrimitive("u16", "i16", "ushort", 16, False, False),
    LlvmPrimitive("i32", "i32", "int", 32, True, False),
    LlvmPrimitive("u32", "i32", "uint", 32, False, False),
    LlvmPrimitive("i64", "i64", "long", 64, True, False),
    LlvmPrimitive("u64", "i64", "ulong", 64, False, False),
    LlvmPrimitive("f32", "float", "float", 32, False, True),
    LlvmPrimitive("f64", "double", "double", 64, False, True),
]


def _is_primitive(builder, xx_, type_, primitive):
    return (
        and_bool(
            builder,
            has_aspect(builder, xx_, type_, "aspect_float"),
            builder.equal(aspect_call(builder, xx_, type_, "aspect_float", "bits"), number(builder, primitive.bits)),
        )
        if primitive.is_float
        else and_bool(
            builder,
            has_aspect(builder, xx_, type_, "aspect_integer"),
            and_bool(
                builder,
                builder.equal(
                    aspect_call(builder, xx_, type_, "aspect_integer", "bits"), number(builder, primitive.bits)
                ),
                (
                    aspect_call(builder, xx_, type_, "aspect_integer", "signed")
                    if primitive.signed
                    else builder.not_(aspect_call(builder, xx_, type_, "aspect_integer", "signed"))
                ),
            ),
        )
    )


# The initializer of a data global (`constant_definition`, `global_variable_definition`, `const_list`, `global_list`):
# one closed union of forms (`llvm.init_<form>`), checked against the global's llvm type when the global is defined; a
# mismatch panics (the host runtime is the program's compile time). `int`/`float`/`ptr`/`null` initialize a scalar,
# `zero` any type (`zeroinitializer`); `bytes`/`ubytes`/`ints`/`floats`/`ptrs` carry an array's elements as one host
# list (a signed or unsigned 8-bit, any integer, any float, any pointer element type); `agg` nests: an array's elements
# or a struct's fields, in order. A pointer initializer is a declaration (a global or function host value): a
# `ptr(void)` takes any, else the pointee must be the declaration's type or its array's element type.
INITIALIZER_FORMS = [
    "integer",
    "float",
    "pointer",
    "null",
    "zero",
    "bytes",
    "unsigned_bytes",
    "integers",
    "floats",
    "pointers",
    "aggregate",
]
INITIALIZER_LISTS = ["bytes", "unsigned_bytes", "integers", "floats", "pointers", "aggregate"]
INITIALIZER_EXPORTS = ["initializer_type"] + ["initializer_" + form for form in INITIALIZER_FORMS]


def _initializer_payloads(builder):
    return {
        "integer": builder.module_builder.types_long(),
        "float": builder.types_double(),
        "pointer": builder.module_builder.eval_value(),
        "null": builder.tuple(),
        "zero": builder.tuple(),
        "bytes": builder.list_type(builder.module_builder.types_byte()),
        "unsigned_bytes": builder.list_type(builder.module_builder.builtin("types", "ubyte")),
        "integers": builder.list_type(builder.module_builder.types_long()),
        "floats": builder.list_type(builder.types_double()),
        "pointers": builder.list_type(builder.module_builder.eval_value()),
        "aggregate": builder.list_type(object_type(builder, "initializer")),
    }


def _primitive(name):
    ((primitive,),) = [[candidate for candidate in LLVM_PRIMITIVES if candidate.llvm == name]]
    return primitive


def _data_definitions(builder, out):
    """The data initializer union (`initializer`, its variants `initializer_<form>`), the host functions rendering an
    initializer against a type (`host_initializer_integer`, `host_initializer_reference`, `host_initializer_ir`) and
    counting a list form's elements (`host_initializer_count`), and `llvm_module.data`, which defines the global and
    yields its declaration (the lowering wrapper over the `type_global` naming its symbol: a constant's is a pointer to
    the data, a global's the data in memory).
    """
    out.append(builder.let("initializer", builder.call_method_no_argument(builder.use("definer"), "union")))
    payloads = _initializer_payloads(builder)
    for form in INITIALIZER_FORMS:
        out.append(
            builder.let(
                "initializer_" + form,
                builder.call_method(
                    builder.use("initializer"),
                    "variant",
                    builder.record(
                        builder.entry("tag", builder.string(form)), builder.entry("type_ref", payloads[form])
                    ),
                ),
            )
        )
    context = argument(builder, "context")
    # An integer initializer: `n` within the integer type's range, as text.
    _function_definition(
        builder,
        out,
        "host_initializer_integer",
        builder.record(
            builder.entry("context", xx_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("value", builder.module_builder.types_long()),
        ),
        string_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_initializer_integer",
        body(
            builder,
            builder.let(
                "float_value", builder.call_method(argument(builder, "value"), "to_float", builder.types_double())
            ),
            builder.if_only(
                or_bool(
                    builder,
                    builder.module_builder.operator_lt(
                        builder.use("float_value"),
                        aspect_call(builder, context, argument(builder, "type"), "aspect_integer", "min"),
                    ),
                    builder.module_builder.operator_gt(
                        builder.use("float_value"),
                        aspect_call(builder, context, argument(builder, "type"), "aspect_integer", "max"),
                    ),
                ),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("llvm: integer initializer "),
                        to_string(builder, argument(builder, "value")),
                        builder.string(" is outside "),
                        type_description(builder, argument(builder, "type")),
                    )
                ),
            ),
            builder.return_(to_string(builder, argument(builder, "value"))),
        ),
    )
    # A pointer initializer: the symbol of the declaration `value` (a global or function), checked against the
    # pointee it initializes.
    _function_definition(
        builder,
        out,
        "host_initializer_reference",
        builder.record(
            builder.entry("context", xx_type(builder)),
            builder.entry("pointee", eval_type(builder)),
            builder.entry("value", builder.module_builder.eval_value()),
        ),
        string_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_initializer_reference",
        body(
            builder,
            builder.let("declaration_type", target_builder.wrapper_type(builder, argument(builder, "value"))),
            builder.if_only(
                builder.not_(has_aspect(builder, context, builder.use("declaration_type"), "aspect_global")),
                builder.module_builder.panic(
                    builder.string("llvm: a pointer initializer must be a global or function declaration")
                ),
            ),
            builder.let(
                "base", aspect_call(builder, context, builder.use("declaration_type"), "aspect_global", "base")
            ),
            builder.let(
                "target",
                builder.if_else(
                    aspect_call(builder, context, builder.use("declaration_type"), "aspect_global", "mem"),
                    builder.use("base"),
                    builder.if_else(
                        has_aspect(builder, context, builder.use("base"), "aspect_pointer"),
                        aspect_call(builder, context, builder.use("base"), "aspect_pointer", "pointee"),
                        builder.use("base"),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(
                    or_bool(
                        builder,
                        has_aspect(builder, context, argument(builder, "pointee"), "aspect_void"),
                        or_bool(
                            builder,
                            is_equal(builder, context, builder.use("target"), argument(builder, "pointee")),
                            and_bool(
                                builder,
                                has_aspect(builder, context, builder.use("target"), "aspect_array"),
                                is_equal(
                                    builder,
                                    context,
                                    aspect_call(builder, context, builder.use("target"), "aspect_array", "element"),
                                    argument(builder, "pointee"),
                                ),
                            ),
                        ),
                    )
                ),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("llvm: pointer initializer "),
                        aspect_call(builder, context, builder.use("declaration_type"), "aspect_global", "ref"),
                        builder.string(" points to "),
                        type_description(builder, builder.use("target")),
                        builder.string(", expected "),
                        type_description(builder, argument(builder, "pointee")),
                    )
                ),
            ),
            builder.return_(aspect_call(builder, context, builder.use("declaration_type"), "aspect_global", "ref")),
        ),
    )
    # The initializer `init` of a global of type `type`, as the text after the type in its definition.
    _function_definition(
        builder,
        out,
        "host_initializer_ir",
        builder.record(
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("init", object_type(builder, "initializer")),
        ),
        string_type(builder),
    )
    context_use = builder.use("context")
    type_argument = argument(builder, "type")
    payload = builder.use("payload")

    def need(interface, what, type_expression):
        return builder.if_only(
            builder.not_(has_aspect(builder, context_use, type_expression, interface)),
            builder.module_builder.panic(
                builder.concatenate(
                    builder.string("llvm: " + what + " initializer for "), type_description(builder, type_expression)
                )
            ),
        )

    def count_check(count, actual, what):
        return builder.if_only(
            builder.not_(builder.equal(count, actual)),
            builder.module_builder.panic(
                builder.concatenate(
                    builder.string("llvm: " + what + " initializer has "),
                    to_string(builder, actual),
                    builder.string(" elements, expected "),
                    to_string(builder, count),
                )
            ),
        )

    def element_ir(type_expression):
        return _host_ir_call(
            builder,
            context_use,
            builder.option_some(lowered_object_type(builder, "llvm_module"), argument(builder, "module")),
            type_expression,
        )

    def nested_ir(type_expression, initializer):
        return host_call_record(
            builder,
            "host_initializer_ir",
            builder.entry("module", argument(builder, "module")),
            builder.entry("type", type_expression),
            builder.entry("init", initializer),
        )

    def list_arm(what, element_check, item):
        """An array initializer from one host list: the type an array of as many elements, each `item(v)`."""
        return body(
            builder,
            builder.let(
                "element",
                target_builder.module_function_call(
                    builder,
                    _initializer_list_element(builder),
                    builder.entry("context", context_use),
                    builder.entry("type", type_argument),
                    builder.entry("len", builder.field(payload, "len")),
                    builder.entry("what", builder.string(what)),
                ),
            ),
            element_check,
            builder.let("parts", builder.list_new(string_type(builder))),
            builder.foreach(payload, "item", push(builder, builder.use("parts"), item(builder.use("item")))),
            return_method(
                builder,
                builder.concatenate(builder.string("["), builder.join(builder.use("parts"), ", "), builder.string("]")),
            ),
        )

    def byte_arm(primitive_name):
        primitive = _primitive(primitive_name)
        return list_arm(
            primitive_name + " list",
            builder.if_only(
                builder.not_(_is_primitive(builder, context_use, builder.use("element"), primitive)),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("llvm: " + primitive_name + " list initializer for "),
                        type_description(builder, type_argument),
                    )
                ),
            ),
            lambda value: builder.concatenate(builder.string("i8 "), to_string(builder, value)),
        )

    element = builder.use("element")
    arms = [
        builder.entry(
            "integer",
            body(
                builder,
                need("aspect_integer", "integer", type_argument),
                return_method(
                    builder,
                    host_call_record(
                        builder,
                        "host_initializer_integer",
                        builder.entry("context", context_use),
                        builder.entry("type", type_argument),
                        builder.entry("value", payload),
                    ),
                ),
            ),
        ),
        builder.entry(
            "float",
            body(
                builder,
                need("aspect_float", "float", type_argument),
                return_method(
                    builder, _float_literal(builder, _format_of(builder, context_use, type_argument), payload)
                ),
            ),
        ),
        builder.entry(
            "pointer",
            body(
                builder,
                need("aspect_pointer", "pointer", type_argument),
                return_method(
                    builder,
                    host_call_record(
                        builder,
                        "host_initializer_reference",
                        builder.entry("context", context_use),
                        builder.entry(
                            "pointee", aspect_call(builder, context_use, type_argument, "aspect_pointer", "pointee")
                        ),
                        builder.entry("value", payload),
                    ),
                ),
            ),
        ),
        builder.entry(
            "null",
            body(
                builder,
                need("aspect_pointer", "null", type_argument),
                return_method(builder, builder.string_constant("null")),
            ),
        ),
        builder.entry("zero", builder.string_constant("zeroinitializer")),
        builder.entry("bytes", byte_arm("i8")),
        builder.entry("unsigned_bytes", byte_arm("u8")),
        builder.entry(
            "integers",
            list_arm(
                "integer list",
                need("aspect_integer", "integer list", element),
                lambda value: builder.concatenate(
                    element_ir(element),
                    builder.string(" "),
                    host_call_record(
                        builder,
                        "host_initializer_integer",
                        builder.entry("context", context_use),
                        builder.entry("type", element),
                        builder.entry("value", value),
                    ),
                ),
            ),
        ),
        builder.entry(
            "floats",
            list_arm(
                "float list",
                need("aspect_float", "float list", element),
                lambda value: builder.concatenate(
                    element_ir(element),
                    builder.string(" "),
                    _float_literal(builder, _format_of(builder, context_use, element), value),
                ),
            ),
        ),
        builder.entry(
            "pointers",
            list_arm(
                "pointer list",
                need("aspect_pointer", "pointer list", element),
                lambda value: builder.concatenate(
                    builder.string("ptr "),
                    host_call_record(
                        builder,
                        "host_initializer_reference",
                        builder.entry("context", context_use),
                        builder.entry(
                            "pointee", aspect_call(builder, context_use, element, "aspect_pointer", "pointee")
                        ),
                        builder.entry("value", value),
                    ),
                ),
            ),
        ),
        builder.entry(
            "aggregate",
            body(
                builder,
                builder.if_only(
                    builder.not_(
                        or_bool(
                            builder,
                            has_aspect(builder, context_use, type_argument, "aspect_array"),
                            has_aspect(builder, context_use, type_argument, "aspect_struct"),
                        )
                    ),
                    builder.module_builder.panic(
                        builder.concatenate(
                            builder.string("llvm: aggregate initializer for "), type_description(builder, type_argument)
                        )
                    ),
                ),
                builder.let("parts", builder.list_new(string_type(builder))),
                builder.if_only(
                    has_aspect(builder, context_use, type_argument, "aspect_array"),
                    builder.sequence(
                        count_check(
                            aspect_call(builder, context_use, type_argument, "aspect_array", "count"),
                            builder.field(payload, "len"),
                            "array",
                        ),
                        builder.let(
                            "element", aspect_call(builder, context_use, type_argument, "aspect_array", "element")
                        ),
                        builder.foreach(
                            payload,
                            "element_value",
                            push(
                                builder,
                                builder.use("parts"),
                                builder.concatenate(
                                    element_ir(element),
                                    builder.string(" "),
                                    nested_ir(element, builder.use("element_value")),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    has_aspect(builder, context_use, type_argument, "aspect_struct"),
                    builder.sequence(
                        builder.if_only(
                            builder.field(
                                aspect_call(builder, context_use, type_argument, "aspect_struct", "tail"), "is_some"
                            ),
                            builder.module_builder.panic(
                                builder.concatenate(
                                    builder.string("llvm: a struct with a tail has no constant initializer: "),
                                    type_description(builder, type_argument),
                                )
                            ),
                        ),
                        builder.let(
                            "fields", aspect_call(builder, context_use, type_argument, "aspect_struct", "fields")
                        ),
                        count_check(
                            builder.field(builder.use("fields"), "len"), builder.field(payload, "len"), "struct"
                        ),
                        *indexed(builder, payload, lowered_object_type(builder, "initializer"), "initializer_items"),
                        count_let(builder, "field_index"),
                        builder.foreach(
                            builder.use("fields"),
                            "field",
                            builder.sequence(
                                builder.let(
                                    "field_type", builder.call_method(builder.use("field"), "type", builder.tuple())
                                ),
                                push(
                                    builder,
                                    builder.use("parts"),
                                    builder.concatenate(
                                        element_ir(builder.use("field_type")),
                                        builder.string(" "),
                                        nested_ir(
                                            builder.use("field_type"),
                                            builder.call_method(
                                                builder.use("initializer_items"),
                                                "get",
                                                to_string(builder, builder.field(builder.use("field_index"), "value")),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.increment(builder.field(builder.use("field_index"), "value")),
                            ),
                        ),
                    ),
                ),
                return_method(
                    builder,
                    builder.if_else(
                        has_aspect(builder, context_use, type_argument, "aspect_array"),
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
        out,
        "host_initializer_ir",
        body(
            builder,
            builder.let("context", builder.call_method(argument(builder, "module"), "xx", builder.tuple())),
            builder.return_(builder.match_of(argument(builder, "init"), "payload", None, *arms)),
        ),
    )
    # The element count a list form carries (the array type of `const_list`/`global_list` derives from it).
    _function_definition(builder, out, "host_initializer_count", object_type(builder, "initializer"), int_type(builder))
    function_implementation(
        builder,
        out,
        "host_initializer_count",
        builder.match_of(
            builder.use("arg"),
            "payload",
            None,
            *[builder.entry(form, builder.field(payload, "len")) for form in INITIALIZER_LISTS],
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
                for form in INITIALIZER_FORMS
                if form not in INITIALIZER_LISTS
            ],
        ),
    )
    method(
        builder,
        out,
        "llvm_module",
        "data",
        builder.record(
            builder.entry("constant", bool_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("init", object_type(builder, "initializer")),
        ),
        builder.module_builder.eval_value(),
        builder.sequence(
            builder.let(
                "initializer_text",
                host_call_record(
                    builder,
                    "host_initializer_ir",
                    builder.entry("module", outer(builder)),
                    builder.entry("type", argument(builder, "type")),
                    builder.entry("init", argument(builder, "init")),
                ),
            ),
            builder.let(
                "global_name",
                builder.call_method(
                    outer(builder),
                    "add_global",
                    builder.record(
                        builder.entry("constant", argument(builder, "constant")),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("type", argument(builder, "type")),
                        builder.entry("init", builder.use("initializer_text")),
                    ),
                ),
            ),
            builder.return_(
                builder.call(
                    builder.module_builder.eval_lower_empty(),
                    builder.module_builder.as_(
                        construct(
                            builder,
                            "type_global",
                            builder.entry("ref", builder.use("global_name")),
                            builder.entry(
                                "base",
                                builder.if_else(
                                    argument(builder, "constant"),
                                    builder.module_builder.as_(
                                        construct(
                                            builder, "type_pointer", builder.entry("pointee", argument(builder, "type"))
                                        ),
                                        eval_type(builder),
                                    ),
                                    argument(builder, "type"),
                                ),
                            ),
                            builder.entry("mem", builder.not_(argument(builder, "constant"))),
                        ),
                        eval_type(builder),
                    ),
                )
            ),
        ),
    )


def _fold_join(builder, parts, opening, closing):
    return builder.module_builder.labeled(
        "fold",
        builder.sequence(
            builder.let("accumulators", builder.map_new(string_type(builder), code_value_type(builder))),
            builder.call_method(
                builder.use("accumulators"),
                "put",
                builder.tuple(builder.string("0"), host_code_value(builder, builder.stage(builder.string(opening)))),
            ),
            builder.let("fold_index", builder.record(builder.entry("i", builder.int_of(0)))),
            builder.foreach(
                parts,
                "part",
                builder.sequence(
                    builder.let("previous_key", to_string(builder, builder.field(builder.use("fold_index"), "i"))),
                    builder.increment(builder.field(builder.use("fold_index"), "i")),
                    builder.call_method(
                        builder.use("accumulators"),
                        "put",
                        builder.tuple(
                            to_string(builder, builder.field(builder.use("fold_index"), "i")),
                            host_code_value(
                                builder,
                                builder.stage(
                                    builder.concatenate(
                                        graft(
                                            builder,
                                            builder.call_method(
                                                builder.use("accumulators"), "get", builder.use("previous_key")
                                            ),
                                        ),
                                        builder.lower(
                                            builder.if_else(
                                                builder.equal(
                                                    builder.field(builder.use("fold_index"), "i"), number(builder, 1)
                                                ),
                                                builder.string_constant(""),
                                                builder.string_constant(", "),
                                            )
                                        ),
                                        graft(builder, builder.use("part")),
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
                                    builder.use("accumulators"),
                                    "get",
                                    to_string(builder, builder.field(builder.use("fold_index"), "i")),
                                ),
                            ),
                            builder.string(closing),
                        )
                    ),
                ),
            ),
        ),
    )


def _ir_argument_xx(builder):
    return builder.call_method(builder.use("arg"), "xx", builder.tuple())


def _ir_argument_module(builder):
    return builder.call_method(builder.use("arg"), "module", builder.tuple())


def _host_ir_call(builder, xx_, module_, type_):
    return host_call_record(
        builder, "host_ir", builder.entry("xx", xx_), builder.entry("module", module_), builder.entry("type", type_)
    )


def _instructions_type(builder):
    return builder.list_type(object_type(builder, "instruction"))


def _inner_module(builder):
    return inner_field(builder, "module")


def _current_module(builder):
    return _current_module_in(builder, builder.module_builder.types_code_value())


def _operator_body(builder, host_function, operator_name, *extra):
    """A binary operator's body: the host function `host_function` (it reads the current module) over the operator's
    type (`type`, the self type), the operation `operator_name` and the two operands, plus the `extra` fields."""
    return host_call_record(
        builder,
        host_function,
        builder.entry("xx", xx(builder)),
        builder.entry("loc", loc(builder)),
        builder.entry("type", outer(builder)),
        builder.entry("op", operator_name),
        builder.entry("a", argument(builder, "base")),
        builder.entry("b", argument(builder, "reference")),
        *extra,
    )


def _binary_operator_body(builder, operator_name):
    return _operator_body(builder, "host_binary_operator", operator_name, builder.entry("result", outer(builder)))


def _compare_body(builder, operator_name):
    return _operator_body(builder, "host_compare", operator_name)


def _current_module_must(builder):
    """The current llvm module from `arg.xx`, in a host function that throws its errors."""
    return target_builder.target_module_current_must(builder, "llvm")


def _current_module_in(builder, result_type):
    return target_builder.target_module_current(builder, "llvm", result_type)


def _integer_type(builder, name):
    return target_builder.int_type_object(builder, "type_integer", name)


def _initial_bind_implementation(builder, out, object_name):
    """`initial_bind`: a parameter slot of this target becomes this target's binding, typed as the parameter (a type
    delegating its aspects here keeps its own identity)."""
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_initial_bind(),
            builder.entry(
                "initial_bind",
                builder.sequence(
                    builder.let(
                        "parameter",
                        builder.call(
                            builder.module_builder.must_reinterpret(),
                            builder.tuple(argument(builder, "slot"), lowered_object_type(builder, "parameter_slot")),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            builder.module_builder.eval_binding(),
                            construct(
                                builder,
                                "llvm_binding",
                                builder.entry(
                                    "type", builder.call_method(builder.use("parameter"), "type", builder.tuple())
                                ),
                                builder.entry(
                                    "ptr", builder.call_method(builder.use("parameter"), "ptr", builder.tuple())
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _conversion_methods(builder, out):
    """Lossy numeric conversions as methods on int and float values (`as` only converts losslessly): `wrap(T)` wraps an
    integer into the integer type `T` (two's complement: truncation, extension by the source's signedness, or a
    reinterpretation at the same width); `trunc(T)` truncates a float toward zero into the integer type `T`;
    `to_float(T)` rounds an integer or a float to the float type `T`. One bound method type each (`conversion_wrap`,
    `conversion_trunc`, `conversion_to_float`)."""
    target_type = builder.use("to")
    value = builder.use("value")
    source_type = builder.use("source_type")

    def when(condition, result):
        return builder.if_only(condition, return_method(builder, result))

    def kinds(source_aspect, target_aspect):
        return and_bool(
            builder,
            has_aspect(builder, xx(builder), source_type, source_aspect),
            has_aspect(builder, xx(builder), target_type, target_aspect),
        )

    def conversion(operator_, *statements):
        target_builder.conversion_method(
            builder,
            out,
            "conversion_" + operator_,
            "llvm",
            functools.partial(_ssa_read, builder),
            operator_,
            statements,
        )

    conversion(
        "wrap",
        builder.if_only(
            kinds("aspect_integer", "aspect_integer"),
            builder.sequence(
                builder.let("source_bits", code_value_bits(builder, source_type, "aspect_integer")),
                builder.let("target_bits", aspect_call(builder, xx(builder), target_type, "aspect_integer", "bits")),
                when(
                    builder.equal(builder.use("source_bits"), builder.use("target_bits")),
                    _retag(builder, value, target_type),
                ),
                when(
                    builder.module_builder.operator_gt(builder.use("source_bits"), builder.use("target_bits")),
                    _convert(builder, builder.string("trunc"), value, target_type),
                ),
                return_method(
                    builder,
                    _convert(
                        builder,
                        builder.if_else(
                            aspect_call(builder, xx(builder), source_type, "aspect_integer", "signed"),
                            builder.string_constant("sext"),
                            builder.string_constant("zext"),
                        ),
                        value,
                        target_type,
                    ),
                ),
            ),
        ),
    )
    conversion(
        "trunc",
        when(
            kinds("aspect_float", "aspect_integer"),
            _convert(
                builder,
                builder.if_else(
                    aspect_call(builder, xx(builder), target_type, "aspect_integer", "signed"),
                    builder.string_constant("fptosi"),
                    builder.string_constant("fptoui"),
                ),
                value,
                target_type,
            ),
        ),
    )
    conversion(
        "to_float",
        when(
            kinds("aspect_integer", "aspect_float"),
            _convert(
                builder,
                builder.if_else(
                    aspect_call(builder, xx(builder), source_type, "aspect_integer", "signed"),
                    builder.string_constant("sitofp"),
                    builder.string_constant("uitofp"),
                ),
                value,
                target_type,
            ),
        ),
        builder.if_only(
            kinds("aspect_float", "aspect_float"),
            builder.sequence(
                builder.let("source_bits", code_value_bits(builder, source_type, "aspect_float")),
                builder.let("target_bits", aspect_call(builder, xx(builder), target_type, "aspect_float", "bits")),
                when(
                    builder.equal(builder.use("source_bits"), builder.use("target_bits")),
                    _retag(builder, value, target_type),
                ),
                when(
                    builder.module_builder.operator_gt(builder.use("source_bits"), builder.use("target_bits")),
                    _convert(builder, builder.string("fptrunc"), value, target_type),
                ),
                return_method(builder, _convert(builder, builder.string("fpext"), value, target_type)),
            ),
        ),
    )
    target_builder.method_fields(
        builder, out, "type_integer", [("wrap", "conversion_wrap"), ("to_float", "conversion_to_float")]
    )
    target_builder.method_fields(
        builder, out, "type_float", [("trunc", "conversion_trunc"), ("to_float", "conversion_to_float")]
    )


def _integer_hash_body(builder):
    """values.hash for ints: SipHashed a 64-bit word at a time from the low end, so every bit is hashed: the first
    word is the value widened (or kept, at 64 bits) to i64, or its low 64 bits; each further word (the value shifted
    down past the words hashed, its low 64 bits) is xored with the hash so far (widened to i64) before it is hashed."""

    def i64_type():
        return builder.lower(builder.use("siphash_i64"))

    def siphash(widen, code_value):
        return target_builder.siphash_dependency(
            builder,
            False,
            widen,
            builder.entry(
                "type",
                construct(
                    builder,
                    "type_array",
                    builder.entry("element", builder.use("siphash_i64")),
                    builder.entry("count", builder.int_of(2)),
                ),
            ),
            _siphash_type(builder),
            _current_module_must(builder),
            [],
            builder.use("key_pointer"),
            code_value=code_value,
            symbolic=True,
            module_type=functools.partial(_llvm_module_type, builder),
        )

    def next_word(value):
        # the hash so far first: its code (the earlier words', the value's) runs before this word reads the value
        word = builder.call(
            builder.field(
                builder.module_builder.operator_shr(value, builder.lower(builder.use("hashed_bits"))), "wrap"
            ),
            i64_type(),
        )
        return builder.module_builder.operator_xor(
            builder.call(builder.field(graft(builder, builder.use("hash_so_far")), "wrap"), i64_type()), word
        )

    return body(
        builder,
        builder.let(
            "siphash_i64", builder.module_builder.as_(_integer_type(builder, "i64"), builder.module_builder.eval_type())
        ),
        builder.let(
            "sh_i32", builder.module_builder.as_(_integer_type(builder, "i32"), builder.module_builder.eval_type())
        ),
        builder.let(
            "pointer_i64", construct(builder, "type_pointer", builder.entry("pointee", builder.use("siphash_i64")))
        ),
        builder.if_only(
            builder.equal(inner_field(builder, "bits"), number(builder, 64)),
            builder.return_(siphash(lambda value: value, argument(builder, "cv"))),
        ),
        # the value as an SSA value (a place is loaded once): its code runs with the first word, each further word
        # reads the register
        builder.let(
            "hash_input",
            unwrap_code_value_method(
                builder,
                _ssa_current(builder, argument(builder, "cv")),
            ),
        ),
        builder.let(
            "hash_so_far",
            unwrap_code_value_method(
                builder,
                siphash(
                    lambda value: builder.call(builder.field(value, "wrap"), i64_type()), builder.use("hash_input")
                ),
            ),
        ),
        builder.let("hashed_bits", builder.module_builder.as_(builder.int_of(64), builder.module_builder.types_int())),
        builder.module_builder.labeled(
            "words",
            builder.module_builder.loop(
                builder.sequence(
                    builder.if_only(
                        builder.module_builder.operator_ge(builder.use("hashed_bits"), inner_field(builder, "bits")),
                        builder.module_builder.return_label("words"),
                    ),
                    builder.module_builder.set(
                        builder.use("hash_so_far"),
                        unwrap_code_value_method(
                            builder,
                            siphash(
                                next_word,
                                code_value_of(
                                    builder,
                                    code_none(builder, loc(builder)),
                                    code_value_value(builder, builder.use("hash_input")),
                                ),
                            ),
                        ),
                    ),
                    builder.module_builder.set(
                        builder.use("hashed_bits"),
                        builder.module_builder.operator_add(builder.use("hashed_bits"), builder.int_of(64)),
                    ),
                )
            ),
        ),
        builder.return_(ok_code_value(builder, builder.use("hash_so_far"))),
    )


def _pointer_hash_body(builder):
    """values.hash for pointers: the address as i64 (`ptrtoint`, on the host: the named conversion is bound after
    the pointer type), SipHashed."""
    return body(
        builder,
        builder.let(
            "siphash_i64", builder.module_builder.as_(_integer_type(builder, "i64"), builder.module_builder.eval_type())
        ),
        builder.let(
            "sh_i32", builder.module_builder.as_(_integer_type(builder, "i32"), builder.module_builder.eval_type())
        ),
        builder.let(
            "pointer_i64", construct(builder, "type_pointer", builder.entry("pointee", builder.use("siphash_i64")))
        ),
        builder.let(
            "pointer_code_value",
            unwrap_code_value_method(
                builder,
                target_builder.loaded_as(
                    builder,
                    code_value_value_type(builder, argument(builder, "cv")),
                    argument(builder, "cv"),
                    lambda value: _convert(builder, builder.string("ptrtoint"), value, builder.use("siphash_i64")),
                ),
            ),
        ),
        builder.return_(
            target_builder.siphash_dependency(
                builder,
                False,
                lambda value: value,
                builder.entry(
                    "type",
                    construct(
                        builder,
                        "type_array",
                        builder.entry("element", builder.use("siphash_i64")),
                        builder.entry("count", builder.int_of(2)),
                    ),
                ),
                _siphash_type(builder),
                _current_module_must(builder),
                [],
                builder.use("key_pointer"),
                code_value=builder.use("pointer_code_value"),
                symbolic=True,
                module_type=functools.partial(_llvm_module_type, builder),
            )
        ),
    )


# SipHash-1-3 (the hash aspect of ints and pointers): one 64-bit word under a 128-bit key. The key lives in the
# module's zeroed `siphash_key` block (an `allocation_dependency`), so an app may seed it at startup; the function
# itself is the `siphash13_u64` dependency, one per module: its cell is made by `host_siphash_dependency` when this
# module compiles and handed to every builder (`new(cell)`, `child`, the dependency factories);
# target_builder.siphash_dependency reads it from the builder.


def _llvm_value_of(builder, code_value):
    return reinterpret(builder, code_value_value(builder, code_value), "llvm_value")


def _llvm_value_new(builder, type_, ref):
    """The llvm value of `type_` in the register `ref` (the module function `llvm_value_ssa`)."""
    return _llvm_value_of_source(builder, "ssa", type_, ref)


def _llvm_value_memory(builder, type_, pointer):
    """The llvm value of `type_` in memory at `pointer` that is not a raw place (a binding's slot, a place a reference
    reaches): the module function `llvm_value_memory`."""
    return _llvm_value_of_source(builder, "memory", type_, pointer)


def _llvm_value_of_source(builder, tag, type_, text):
    """A call of the module function `llvm_value_<tag>`: the llvm value of `type_` whose source is `source_<tag>` of
    the text `text`, not a raw place, every such llvm value of that source made by it."""
    return target_builder.module_function_call(
        builder,
        target_builder.module_function(
            builder,
            "llvm_value_" + tag,
            [("type", functools.partial(eval_type, builder)), ("text", functools.partial(string_type, builder))],
            lambda: object_type(builder, "llvm_value"),
            lambda: body(
                builder,
                builder.return_(
                    construct(
                        builder,
                        "llvm_value",
                        builder.entry("type", argument(builder, "type")),
                        builder.entry(
                            "source", builder.call(builder.lower_use("source_" + tag), argument(builder, "text"))
                        ),
                        builder.entry("raw_place", bool_false(builder)),
                    )
                ),
            ),
        ),
        builder.entry("type", type_),
        builder.entry("text", text),
    )


def _llvm_value_memory_raw(builder, type_, pointer, raw_place):
    """A value in memory at `pointer`; `raw_place` whether it is a raw place (`host_memory_place`)."""
    return construct(
        builder,
        "llvm_value",
        builder.entry("type", type_),
        builder.entry("source", builder.call(builder.lower_use("source_memory"), pointer)),
        builder.entry("raw_place", raw_place),
    )


def _memory_place(builder, type_, pointer, within):
    """The value of type `type_` in memory at `pointer` reached through a pointer or a global (`within` true) or as a
    part of a value in memory (`within` that value's `raw_place`): `host_memory_place`."""
    return host_call_record(
        builder,
        "host_memory_place",
        builder.entry("xx", xx(builder)),
        builder.entry("type", type_),
        builder.entry("pointer", pointer),
        builder.entry("within", within),
    )


def _raw_memory_place(builder, type_, pointer):
    """The place of type `type_` at `pointer` reached through a pointer or a global (`_memory_place`)."""
    return _memory_place(builder, type_, pointer, builder.not_(bool_false(builder)))


def _llvm_value_part_place(builder, whole, type_, pointer):
    """The part of type `type_` at `pointer` of the value in memory `whole` (a field, an element, a component, a
    payload): `_memory_place` within `whole`."""
    return _memory_place(builder, type_, pointer, builder.call_method(whole, "raw_place", builder.tuple()))


def _llvm_value_components(builder, type_, parts):
    """A composite literal: its components as code values, materialized when the value is used whole."""
    return _llvm_value_components_at(builder, type_, parts, builder.option_none(string_type(builder)))


def _llvm_value_components_at(builder, type_, parts, place):
    """A composite of its components (code values) at `place` (an option: a composite binding's one slot, whose
    parts are places within it; none for a literal)."""
    return construct(
        builder,
        "llvm_value",
        builder.entry("type", type_),
        builder.entry(
            "source",
            builder.call(
                builder.lower_use("source_components"),
                construct(builder, "components", builder.entry("parts", parts), builder.entry("place", place)),
            ),
        ),
        builder.entry("raw_place", bool_false(builder)),
    )


def _llvm_value_slot(builder, type_, pointer):
    """A composite binding's part value already stored at its slot `ptr` (a place within the composite's slot): the
    part's binding adopts the slot (host_store_new stores nothing)."""
    return construct(
        builder,
        "llvm_value",
        builder.entry("type", type_),
        builder.entry("source", builder.call(builder.lower_use("source_slot"), pointer)),
        builder.entry("raw_place", bool_false(builder)),
    )


def _components_parts(builder, components):
    return builder.call_method(components, "parts", builder.tuple())


def _component_code_values(builder, loc_, module_, type_, element_types, value):
    """Statements binding `component_code_values` to the components of the composite value `llvm_value` of type `ty_` as
    code values: a literal's own (each with its code), a materialized value's extracted (one instruction each).
    """
    return [
        builder.let("component_code_values", builder.list_new(code_value_type(builder))),
        builder.match_of(
            builder.call_method(value, "source", builder.tuple()),
            "source",
            builder.sequence(
                *indexed(builder, element_types, eval_type(builder), "element_types_by_index"),
                count_let(builder, "component_index"),
                builder.foreach(
                    element_types,
                    "_",
                    builder.sequence(
                        builder.let("out", _instructions_new(builder)),
                        *_component_of(
                            builder,
                            loc_,
                            module_,
                            type_,
                            value,
                            builder.field(builder.use("component_index"), "value"),
                            builder.call_method(
                                builder.use("element_types_by_index"),
                                "get",
                                to_string(builder, builder.field(builder.use("component_index"), "value")),
                            ),
                        ),
                        push(
                            builder,
                            builder.use("component_code_values"),
                            code_value_of(builder, _code_of(builder, builder.use("out")), builder.use("component")),
                        ),
                        builder.increment(builder.field(builder.use("component_index"), "value")),
                    ),
                ),
            ),
            builder.entry(
                "comps",
                builder.foreach(
                    _components_parts(builder, builder.use("source")),
                    "part",
                    push(builder, builder.use("component_code_values"), builder.use("part")),
                ),
            ),
        ),
    ]


def _value_memory(builder, value):
    return builder.call_method(value, "memory", builder.tuple())


def _value_place(builder, value):
    """option(str): the address of the value `lval_tp` when it is a place (in memory, a composite binding's use at
    its one slot, or a part stored at its place within a composite being bound)."""
    return builder.match_of(
        builder.call_method(value, "source", builder.tuple()),
        "__source",
        builder.option_none(string_type(builder)),
        builder.entry("memory", builder.option_some(string_type(builder), builder.use("__source"))),
        builder.entry("comps", builder.call_method(builder.use("__source"), "place", builder.tuple())),
        builder.entry("slot", builder.option_some(string_type(builder), builder.use("__source"))),
    )


def _value_is_memory(builder, value):
    return builder.equal(builder.call_method(value, "is_memory", builder.tuple()), number(builder, 1))


def _holds_frame(builder, type_):
    return host_call_record(builder, "host_holds_frame", builder.entry("xx", xx(builder)), builder.entry("type", type_))


def _frame_refuse(builder, type_):
    """Statement of a failing host function over `xx` and `loc`: the compile error when the type `type_` is or holds a
    coroutine frame (`host_holds_frame`), which is never a register value (coroutine.py: a frame is a place from its
    construction). The two ways a value is put in a register, `host_ssa` (a binding storing a value, `host_store_new`,
    an assignment, a block's result) and `host_operand` (a call's argument, a return, a struct initializer's field, an
    assigned value: every conversion to a type), refuse it here, so a frame is not rebound, passed, returned, assigned,
    composed or stored by value, and a `coroutine.new(arguments)` temporary is bound or addressed; a frame made by
    `coroutine.new(arguments)` is bound by `host_store_new`'s `slot` arm, which adopts its slot without a register."""
    return builder.if_only(
        _holds_frame(builder, type_),
        fail_error(
            builder,
            loc(builder),
            builder.concatenate(
                builder.string("a coroutine frame is a place, never a register value ("),
                type_description(builder, type_),
                builder.string(
                    " is or holds one): bind co.new(args), whose binding adopts the frame's slot, or take its address"
                    " (llvm.addr_of); a frame is not rebound, passed, returned, assigned or stored by value"
                ),
            ),
        ),
    )


def _call_arguments_converted(builder):
    """The module function `llvm_call_arguments`: a call's argument converted to its parameters
    (`target_builder.call_arguments_function`; llvm has variadic and foreign calls), each operand the converted
    value's llvm value."""
    return target_builder.call_arguments_function(
        builder,
        "llvm",
        lambda: target_builder.object_type(builder, "instruction"),
        lambda: target_builder.object_type(builder, "llvm_value"),
        lambda out, code: append_code(builder, out, code),
        lambda xx_, loc_, module_, type_, code_value: _operand(builder, xx_, loc_, module_, type_, code_value),
        lambda code_value: _llvm_value_of(builder, code_value),
        True,
    )


def _operand(builder, xx_, loc_, module_, type_, code_value):
    return host_call_record(
        builder,
        "host_operand",
        builder.entry("xx", xx_),
        builder.entry("loc", loc_),
        builder.entry("module", module_),
        builder.entry("type", type_),
        builder.entry("cv", code_value),
    )


def _instructions_new(builder):
    return builder.list_new(lowered_object_type(builder, "instruction"))


def _loc_option_type(builder):
    return builder.call(builder.module_builder.types_option(), loc_type(builder))


def _instruction(builder, loc_, variant, *fields):
    """An instruction at `loc_`, the expression it computes: its `!dbg` names that location's frame."""
    return _instruction_at(builder, builder.option_some(loc_type(builder), loc_), variant, *fields)


def _instruction_bare(builder, variant, *fields):
    """A structural instruction (label, branch, dependency) with no location of its own."""
    return _instruction_at(builder, builder.option_none(loc_type(builder)), variant, *fields)


def _instruction_at(builder, loc_option, variant, *fields):
    return construct(
        builder,
        "instruction",
        builder.entry("kind", builder.call(builder.lower_use("instruction_" + variant), builder.record(*fields))),
        builder.entry("loc", loc_option),
    )


def _dependency_instruction(builder, variant, *fields):
    dependency = construct(
        builder, "dependency", builder.entry("kind", builder.call(builder.lower_use(variant), builder.record(*fields)))
    )
    metadata = construct(
        builder,
        "metadata",
        builder.entry(
            "kind",
            builder.call(
                builder.lower_use("metadata_dependency"), builder.record(builder.entry("dependency", dependency))
            ),
        ),
    )
    return _instruction_bare(builder, "metadata", builder.entry("metadata", metadata))


def _code_of(builder, instructions):
    return host_call(builder, "host_code", instructions)


def _exit_slot(builder, key, type_):
    """The slot carrying a value of `ty_` into the landing `key` (a jump key), made on first use."""
    return host_call_record(
        builder,
        "host_exit_slot",
        builder.entry("module", _inner_module(builder)),
        builder.entry("label", builder.call_method(_inner_module(builder), "label_of", key)),
        builder.entry("type", type_),
    )


def _is_llvm(builder, xx_, code_value):
    return host_call_record(builder, "host_is_llvm", builder.entry("xx", xx_), builder.entry("cv", code_value))


def _define_instruction_variant(builder, out, tag, type_ref):
    out.append(
        builder.let(
            "instruction_" + tag,
            builder.call_method(
                builder.use("instruction_kind"),
                "variant",
                builder.record(builder.entry("tag", builder.string(tag)), builder.entry("type_ref", type_ref)),
            ),
        )
    )


def _fresh(builder, module_):
    return builder.call_method(module_, "fresh", builder.tuple())


def _fresh_label(builder, module_):
    return builder.call_method(module_, "fresh_label", builder.tuple())


def _value_reference(builder, value):
    return builder.call_method(value, "reference", builder.tuple())


def _value_type_of(builder, value):
    return builder.call_method(value, "type", builder.tuple())


def _store_instruction(builder, loc_, value, pointer):
    return _instruction(builder, loc_, "store", builder.entry("value", value), builder.entry("pointer", pointer))


def _label_instruction(builder, name):
    return _instruction_bare(builder, "label", builder.entry("name", name))


def _branch_instruction(builder, name):
    return _instruction_bare(builder, "br", builder.entry("name", name))


def _instruction_binary_operator_i64(builder, loc_, result, operator_, left, right):
    return push(
        builder,
        builder.use("out"),
        _instruction(
            builder,
            loc_,
            "binary_operator",
            builder.entry("result", _llvm_value_new(builder, builder.use("i64"), builder.use(result))),
            builder.entry("operator", builder.string(operator_)),
            builder.entry("left", _llvm_value_new(builder, builder.use("i64"), left)),
            builder.entry("right", _llvm_value_new(builder, builder.use("i64"), right)),
        ),
    )


def _load_instruction(builder, loc_, result, type_, pointer):
    return _instruction(
        builder,
        loc_,
        "load",
        builder.entry("result", _llvm_value_new(builder, type_, result)),
        builder.entry("pointer", pointer),
    )


def _rendered_lets(builder):
    """The rendered lists and the run state: `out` the lines; `locs` and `runs` the location each line's `!dbg`
    names, run-length encoded (a run is a signed count of consecutive lines: positive, the lines at the next
    location of `locs`; negative, structural lines with none), so a location is stored once per instruction, not
    per line; `run_state` the open run (`key`: the instruction index of a location run, -1 structural, -2 none yet)."""
    return [
        builder.let("out", builder.list_new(string_type(builder))),
        builder.let("locs", builder.list_new(loc_type(builder))),
        builder.let("runs", builder.list_new(int_type(builder))),
        builder.let(
            "run_state",
            builder.record(builder.entry("key", builder.int_of(-2)), builder.entry("run", builder.int_of(0))),
        ),
    ]


def _run_flush(builder):
    """Closes the open run (`target_builder.run_flush`): its signed length onto `runs`."""
    return target_builder.run_flush(builder, builder.use("runs"), builder.use("run_state"))


def _emit(builder, line, key, loc_option):
    """The rendered `line` onto `out`, in the run keyed `key` (an instruction index, or -1 for a structural line)
    at the location `loc_opt` (`target_builder.run_line`); the assembler appends the `, !dbg !N` suffix."""
    return target_builder.run_line(
        builder,
        builder.use("out"),
        builder.use("locs"),
        builder.use("runs"),
        builder.use("run_state"),
        line,
        key,
        loc_option,
    )


def _emit_at(builder, line):
    """`_emit` at the location of the instruction being rendered (`current_loc`, its run `current_key`:
    `_current_location_lets`)."""
    return _emit(builder, line, builder.use("current_key"), builder.use("current_loc"))


def _current_location_lets(builder):
    """The location of the instruction `current_instruction` being rendered (the `instruction_index`th) and the key of
    its run: the index, or -1 (structural) when it has none."""
    return [
        builder.let("current_loc", builder.call_method(builder.use("current_instruction"), "loc", builder.tuple())),
        builder.let(
            "current_key",
            builder.if_else(
                builder.field(builder.use("current_loc"), "is_some"),
                builder.field(builder.use("instruction_index"), "value"),
                builder.int_of(-1),
            ),
        ),
    ]


def _emit_bare(builder, line):
    """`_emit` of a structural line (a label, a branch, an alloca)."""
    return _emit(builder, line, builder.int_of(-1), builder.option_none(loc_type(builder)))


def _rendered_record(builder):
    """The rendered lists as the `_rendered_type` record (close the open run first: `_run_flush`)."""
    return builder.record(
        builder.entry("lines", builder.use("out")),
        builder.entry("locs", builder.use("locs")),
        builder.entry("runs", builder.use("runs")),
    )


def _rendered_type(builder):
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
        builder.module_builder.set(builder.field(builder.use("state"), "open"), builder.boolean(True)),
    )


def _count_reference(builder, name):
    return builder.call_method(
        builder.use("references"),
        "put",
        builder.tuple(
            name,
            builder.module_builder.operator_add(
                builder.module_builder.as_(
                    builder.call_method(builder.use("references"), "get", name), builder.module_builder.types_int()
                ),
                builder.int_of(1),
            ),
        ),
    )


def _flush_pending(builder):
    return builder.sequence(
        builder.if_only(
            builder.field(builder.field(builder.use("state"), "pending"), "is_some"),
            _emit_bare(
                builder,
                builder.concatenate(
                    builder.string("  br label %"),
                    builder.field(builder.field(builder.use("state"), "pending"), "value"),
                ),
            ),
        ),
        builder.module_builder.set(
            builder.field(builder.use("state"), "pending"), builder.option_none(string_type(builder))
        ),
    )


def _strictfp_attribute(builder):
    """The ` strictfp` attribute of a call rendered in a strict function (`llvm_module.strict`), else nothing."""
    return builder.if_else(
        inner_field(builder, "strict"), builder.string_constant(" strictfp"), builder.string_constant("")
    )


def _render_terminator(builder, *line_parts):
    return builder.sequence(
        _emit_at(builder, builder.concatenate(*line_parts)),
        builder.module_builder.set(builder.field(builder.use("state"), "open"), builder.boolean(False)),
    )


def _ir_of(builder, type_):
    return builder.call_method(outer(builder), "ir", type_)


def _typed_of(builder, value):
    return builder.call_method(outer(builder), "typed", value)


def _hex_layout_type(builder):
    """A binary float layout LLVM spells in hex (`0x<prefix><digits>`, the value's bits): `exponent` bits of biased
    exponent, an `explicit` integer bit or none, `fraction` bits of fraction, after the sign bit."""
    return builder.record(
        builder.entry("prefix", string_type(builder)),
        builder.entry("exponent", int_type(builder)),
        builder.entry("explicit", bool_type(builder)),
        builder.entry("fraction", int_type(builder)),
    )


def _format_type(builder):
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
        builder.entry("hex", builder.call(builder.module_builder.types_option(), _hex_layout_type(builder))),
    )


def float_format(builder, bits, ir, size, int_bound, strict, hex_layout):
    """A float format record (`_format_type`) of constants; `hex_layout` None or (prefix, exponent, explicit,
    fraction)."""
    hex_type = _hex_layout_type(builder)
    return builder.record(
        builder.entry("bits", builder.int_of(bits)),
        builder.entry("ir", builder.string(ir)),
        builder.entry("size", builder.int_of(size)),
        builder.entry("int_bound", builder.module_builder.as_(builder.number(int_bound), builder.types_double())),
        builder.entry("strict", builder.boolean(strict)),
        builder.entry(
            "hex",
            (
                builder.option_none(hex_type)
                if hex_layout is None
                else builder.option_some(
                    hex_type,
                    builder.record(
                        builder.entry("prefix", builder.string(hex_layout[0])),
                        builder.entry("exponent", builder.int_of(hex_layout[1])),
                        builder.entry("explicit", builder.boolean(hex_layout[2])),
                        builder.entry("fraction", builder.int_of(hex_layout[3])),
                    ),
                )
            ),
        ),
    )


def _format_of(builder, xx_, type_):
    """The float format of the float type `ty_`."""
    return aspect_call(builder, xx_, type_, "aspect_float", "fmt")


def _float_literal(builder, format_, value):
    """The IR literal of the constant host double `value` in the float format `fmt` (`host_float_literal`)."""
    return host_call_record(
        builder, "host_float_literal", builder.entry("fmt", format_), builder.entry("number", value)
    )


# The operands of a constrained float operation: the rounding mode is the one the program set (an x87 control
# word), and exceptions are strict (no reordering or speculation across the environment changes).
FLOAT_ROUNDING = '!"round.dynamic"'
FLOAT_EXCEPTIONS = '!"fpexcept.strict"'


def _float_constrained_metadata(builder, *items):
    """A constrained operation's metadata operands (strings, or string expressions)."""
    return builder.list_new(
        string_type(builder), *[builder.string(item) if isinstance(item, str) else item for item in items]
    )


def _intrinsic_suffix(builder, type_):
    """The intrinsic name suffix of an int or float type (`i32`, `f80`)."""
    return builder.if_else(
        has_aspect(builder, xx(builder), type_, "aspect_float"),
        builder.concatenate(
            builder.string("f"), to_string(builder, aspect_call(builder, xx(builder), type_, "aspect_float", "bits"))
        ),
        builder.concatenate(
            builder.string("i"), to_string(builder, aspect_call(builder, xx(builder), type_, "aspect_integer", "bits"))
        ),
    )


def _is_strict_float(builder, type_):
    """`ty_` is a float type whose format computes only in a strict function."""
    return and_bool(
        builder,
        has_aspect(builder, xx(builder), type_, "aspect_float"),
        builder.field(_format_of(builder, xx(builder), type_), "strict"),
    )


def _module_strict(builder, module):
    """The function being compiled into the llvm module `module` is strict."""
    return builder.call_method(module, "strict", builder.tuple())


def _float_strict_check(builder, module, type_, operation):
    """A float format marked strict (its `strict`: results depend on a floating point environment the
    program sets, which the compiler leaves alone and need not keep anywhere else) only computes in a strict
    function."""
    return builder.if_only(
        and_bool(builder, _is_strict_float(builder, type_), builder.not_(_module_strict(builder, module))),
        fail_error(
            builder,
            loc(builder),
            builder.concatenate(
                builder.string("llvm: "),
                builder.field(_format_of(builder, xx(builder), type_), "ir"),
                builder.string(" "),
                operation,
                builder.string(
                    " outside a strict function (define it with func_strict_fn, export_strict_fn or func_dep_strict)"
                ),
            ),
        ),
    )


def _float_constrained_instruction(builder, name, result_type, arguments, metadata):
    """The constrained operation `name` yielding `result_type` into the host form's fresh `register`."""
    return _instruction(
        builder,
        loc(builder),
        "float_constrained",
        builder.entry("result", _llvm_value_new(builder, result_type, builder.use("register"))),
        builder.entry("name", name),
        builder.entry("return_type", result_type),
        builder.entry("arguments", builder.list_new(lowered_object_type(builder, "llvm_value"), *arguments)),
        builder.entry("metadata", metadata),
    )


def _signed_operator(builder, signed, unsigned):
    return builder.if_else(
        inner_field(builder, "signed"), builder.string_constant(signed), builder.string_constant(unsigned)
    )


def _host_current(builder, host_function, *fields):
    """The failing host function `host_function` (`host_<name>`) over `xx`, `loc`, the current module and `fields`
    ((name, type function, value) triples), as an eresult(code value): the module function `llvm_<name>_current`
    reading the module itself."""
    function = target_builder.module_function(
        builder,
        "llvm_" + host_function[len("host_") :] + "_current",
        [
            ("xx", functools.partial(xx_type, builder)),
            ("loc", functools.partial(loc_type, builder)),
            *[(name, type_function) for name, type_function, _ in fields],
        ],
        functools.partial(eresult_code_value_type, builder),
        lambda: body(
            builder,
            builder.return_(
                target_builder.host_operator_code_value(
                    builder,
                    host_function,
                    _current_module(builder),
                    *[builder.entry(name, argument(builder, name)) for name, _, _ in fields],
                )
            ),
        ),
    )
    return target_builder.module_function_call(
        builder,
        function,
        builder.entry("xx", xx(builder)),
        builder.entry("loc", loc(builder)),
        *[builder.entry(name, value) for name, _, value in fields],
    )


def _convert(builder, operator_, source, target_type):
    """The llvm conversion `operator_` of `source` to `target_type` in the current module: its code value, or the
    errors."""
    return _host_current(
        builder,
        "host_convert",
        ("op", functools.partial(string_type, builder), operator_),
        ("a", functools.partial(code_value_type, builder), source),
        ("to", functools.partial(eval_type, builder), target_type),
    )


def _ssa_current(builder, code_value):
    """`code_value` as a fresh ssa value of the current module (`host_ssa`): its code value, or the errors."""
    return _host_current(builder, "host_ssa", ("cv", functools.partial(code_value_type, builder), code_value))


def _operand_current(builder, type_, code_value):
    """`code_value` as an operand of `type_` in the current module (`host_operand`): its code value, or the errors."""
    return _host_current(
        builder,
        "host_operand",
        ("type", functools.partial(eval_type, builder), type_),
        ("cv", functools.partial(code_value_type, builder), code_value),
    )


def _ssa_in(builder, code_value):
    """`code_value` as a fresh ssa value of the module bound to `current_module` (`host_ssa`): its code value, or the
    errors."""
    return as_eresult(
        builder,
        target_builder.ssa(builder, xx(builder), loc(builder), builder.use("current_module"), code_value),
        code_value_type(builder),
    )


def _getelementptr_index_in(builder, key):
    """The index `key` of a getelementptr in the module bound to `current_module` (`host_getelementptr_index`): its
    code value, or the errors."""
    return target_builder.host_operator_code_value(
        builder, "host_getelementptr_index", builder.use("current_module"), builder.entry("key", key)
    )


def _ssa_read(builder, result_type, code_value):
    """`code_value` as a fresh ssa value of the current module, read here (a failed read leaves the function at once
    with an eresult of `result_type`, before the result is gathered): its code value, or the errors."""
    return as_eresult(
        builder,
        target_builder.ssa(builder, xx(builder), loc(builder), _current_module_in(builder, result_type), code_value),
        code_value_type(builder),
    )


def _operand_read(builder, type_, code_value):
    """`code_value` as an operand of `type_` in the current module, read here (a failed read leaves the method at
    once, before the result is gathered): its code value, or the errors."""
    return as_eresult(
        builder,
        _operand(builder, xx(builder), loc(builder), _current_module(builder), type_, code_value),
        code_value_type(builder),
    )


def _retag(builder, code_value, type_):
    """`code_value` retagged as `type_` (the same representation) in the current module (the module function
    `llvm_retag`): the code value, or the errors."""
    return target_builder.module_function_call(
        builder,
        target_builder.module_function(
            builder,
            "llvm_retag",
            [
                ("xx", functools.partial(xx_type, builder)),
                ("loc", functools.partial(loc_type, builder)),
                ("cv", functools.partial(code_value_type, builder)),
                ("type", functools.partial(eval_type, builder)),
            ],
            functools.partial(eresult_code_value_type, builder),
            lambda: body(
                builder,
                builder.return_(
                    retag_code_value(
                        builder, argument(builder, "cv"), argument(builder, "type"), _current_module(builder)
                    )
                ),
            ),
        ),
        builder.entry("xx", xx(builder)),
        builder.entry("loc", loc(builder)),
        builder.entry("cv", code_value),
        builder.entry("type", type_),
    )


def _literal(builder, type_, ref):
    return host_call_record(
        builder,
        "host_literal",
        builder.entry("loc", loc(builder)),
        builder.entry("type", type_),
        builder.entry("ref", ref),
    )


def _if_branch_statements(builder, code_value_name, fail):
    """Statement: one arm's result `code_value_name` into the arms' slot (`arms_branch`); its errors leave by `fail` (a
    `fail_collect` of the hook's arm collector, so every arm is checked)."""
    valued = and_bool(
        builder,
        code_value_has_value(builder, builder.use(code_value_name)),
        _is_llvm(builder, xx(builder), builder.use(code_value_name)),
    )
    return builder.sequence(
        builder.if_only(
            and_bool(
                builder,
                code_value_has_value(builder, builder.use(code_value_name)),
                and_bool(
                    builder,
                    builder.not_(_is_llvm(builder, xx(builder), builder.use(code_value_name))),
                    builder.not_(
                        host_call_record(
                            builder,
                            "host_is_unit",
                            builder.entry("xx", xx(builder)),
                            builder.entry("cv", builder.use(code_value_name)),
                        )
                    ),
                ),
            ),
            fail("if branches must yield llvm values"),
        ),
        target_builder.arms_branch(
            builder,
            code_value_name,
            valued,
            [
                builder.let(
                    "branch_value",
                    target_builder.unwrap_or(
                        builder,
                        as_eresult(
                            builder,
                            target_builder.ssa(
                                builder, xx(builder), loc(builder), builder.use("module"), builder.use(code_value_name)
                            ),
                            code_value_type(builder),
                        ),
                        fail,
                    ),
                ),
                target_builder.arms_first_valued(
                    builder,
                    code_value_value_type(builder, builder.use("branch_value")),
                    builder.module_builder.set(
                        builder.field(builder.use("arms_state"), "slot"),
                        builder.call_method(
                            builder.use("module"), "slot", code_value_value_type(builder, builder.use("branch_value"))
                        ),
                    ),
                ),
                append_code(builder, builder.use("out"), code_value_code(builder, builder.use("branch_value"))),
                push(
                    builder,
                    builder.use("out"),
                    _store_instruction(
                        builder,
                        loc(builder),
                        _llvm_value_of(builder, builder.use("branch_value")),
                        builder.field(builder.use("arms_state"), "slot"),
                    ),
                ),
            ],
            [append_code(builder, builder.use("out"), code_value_code(builder, builder.use(code_value_name)))],
            [push(builder, builder.use("out"), _branch_instruction(builder, builder.use("end")))],
        ),
    )


def _arms_body(builder, prologue, branches, skip_last, prelude, else_is_some, else_prelude):
    """The target's `if` and `match` (the module function `llvm_arms` over the arms and the else arm). `prologue` runs
    once `out` exists; `prelude(br)` binds `arm_condition` (the condition code value) and `arm_body` (the body code
    value) of branch `br`; `else_prelude` binds `arm_body` for the else arm, present when `else_is_some`; when
    `skip_last`, the last branch is not an arm (the else arm stands for it)."""
    return body(
        builder,
        builder.let("module", _inner_module(builder)),
        builder.let("out", _instructions_new(builder)),
        *prologue,
        builder.let("arms", builder.list_new(_arm_type(builder))),
        count_let(builder, "branch_count"),
        count_loop(builder, "branch_count", branches),
        builder.let("branch_index", builder.record(builder.entry("value", builder.int_of(0)))),
        builder.foreach(
            branches,
            "branch",
            builder.sequence(
                builder.increment(builder.field(builder.use("branch_index"), "value")),
                builder.if_only(
                    builder.not_(
                        and_bool(
                            builder,
                            skip_last,
                            builder.equal(
                                builder.field(builder.use("branch_index"), "value"),
                                builder.field(builder.use("branch_count"), "value"),
                            ),
                        )
                    ),
                    builder.sequence(
                        *prelude("branch"),
                        push(
                            builder,
                            builder.use("arms"),
                            builder.record(
                                builder.entry(
                                    "condition",
                                    builder.option_some(code_value_type(builder), builder.use("arm_condition")),
                                ),
                                builder.entry("body", builder.use("arm_body")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        builder.if_only(
            else_is_some,
            builder.sequence(
                *else_prelude(),
                push(
                    builder,
                    builder.use("arms"),
                    builder.record(
                        builder.entry("condition", builder.option_none(code_value_type(builder))),
                        builder.entry("body", builder.use("arm_body")),
                    ),
                ),
            ),
        ),
        builder.return_(
            target_builder.module_function_call(
                builder,
                _llvm_arms(builder),
                builder.entry("xx", xx(builder)),
                builder.entry("loc", loc(builder)),
                builder.entry("module", builder.use("module")),
                builder.entry("out", builder.use("out")),
                builder.entry("arms", builder.use("arms")),
                builder.entry("has_else", else_is_some),
            )
        ),
    )


def _arm_type(builder):
    """One arm of an `if`/`match`: its condition (none for the else arm, the last) and its body."""
    return builder.record(
        builder.entry("condition", builder.call(builder.module_builder.types_option(), code_value_type(builder))),
        builder.entry("body", code_value_type(builder)),
    )


def _llvm_arms(builder):
    """The module function: the arms `arms` (the else arm last, without a condition, when `has_else`) after the code in
    `out`: a conditional branch per arm into its own block, every arm joining at `end`; a value, when the arms yield
    one, goes through a slot loaded at `end`. Every arm's condition and body are checked before any failure leaves:
    the errors of all of them are the hook's."""

    def arms():
        arm_fail = target_builder.fail_collect(
            builder, "__arm_errors", builder.module_builder.return_label("__arm_leave")
        )
        return body(
            builder,
            builder.let("module", argument(builder, "module")),
            builder.let("out", argument(builder, "out")),
            builder.let("i1", _integer_type(builder, "i1")),
            builder.let("end", _fresh_label(builder, builder.use("module"))),
            target_builder.arms_state(builder, builder.entry("slot", builder.string_constant(""))),
            target_builder.gather_let(builder, "__arm_errors"),
            builder.foreach(
                argument(builder, "arms"),
                "branch",
                builder.module_builder.labeled(
                    "__arm_leave",
                    builder.sequence(
                        builder.let("arm_body", builder.field(builder.use("branch"), "body")),
                        # the label after a conditioned arm (where the next arm's test starts)
                        builder.let("next", builder.record(builder.entry("label", builder.string_constant("")))),
                        builder.if_only(
                            builder.field(builder.use("branch"), "condition", "is_some"),
                            builder.sequence(
                                builder.let(
                                    "arm_condition", builder.field(builder.use("branch"), "condition", "value")
                                ),
                                # a failed condition is reported with the arm's body (its branch is never emitted)
                                target_builder.part_option(
                                    builder,
                                    "__arm_errors",
                                    "condition",
                                    code_value_type(builder),
                                    lambda c_fail: [
                                        builder.let(
                                            "condition",
                                            target_builder.unwrap_or(
                                                builder,
                                                as_eresult(
                                                    builder,
                                                    _operand(
                                                        builder,
                                                        xx(builder),
                                                        loc(builder),
                                                        builder.use("module"),
                                                        builder.use("i1"),
                                                        builder.use("arm_condition"),
                                                    ),
                                                    code_value_type(builder),
                                                ),
                                                c_fail,
                                            ),
                                        )
                                    ],
                                ),
                                builder.if_only(
                                    builder.field(builder.use("condition_option"), "is_some"),
                                    append_code(
                                        builder,
                                        builder.use("out"),
                                        code_value_code(
                                            builder, builder.field(builder.use("condition_option"), "value")
                                        ),
                                    ),
                                ),
                                builder.let("then_label", _fresh_label(builder, builder.use("module"))),
                                builder.let("next_label", _fresh_label(builder, builder.use("module"))),
                                builder.module_builder.set(
                                    builder.field(builder.use("next"), "label"), builder.use("next_label")
                                ),
                                builder.if_only(
                                    builder.field(builder.use("condition_option"), "is_some"),
                                    push(
                                        builder,
                                        builder.use("out"),
                                        _instruction(
                                            builder,
                                            loc(builder),
                                            "br_conditional",
                                            builder.entry(
                                                "condition",
                                                _llvm_value_of(
                                                    builder, builder.field(builder.use("condition_option"), "value")
                                                ),
                                            ),
                                            builder.entry("label_true", builder.use("then_label")),
                                            builder.entry("label_false", builder.use("next_label")),
                                        ),
                                    ),
                                ),
                                push(
                                    builder, builder.use("out"), _label_instruction(builder, builder.use("then_label"))
                                ),
                            ),
                        ),
                        _if_branch_statements(builder, "arm_body", arm_fail),
                        builder.if_only(
                            builder.field(builder.use("branch"), "condition", "is_some"),
                            push(
                                builder,
                                builder.use("out"),
                                _label_instruction(builder, builder.field(builder.use("next"), "label")),
                            ),
                        ),
                    ),
                ),
            ),
            target_builder.fail_gathered(builder, "__arm_errors", target_builder.fail_return(builder)),
            builder.if_only(builder.not_(argument(builder, "has_else")), target_builder.arms_no_else(builder)),
            builder.if_only(
                builder.field(builder.use("arms_state"), "ended"),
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
            push(builder, builder.use("out"), _label_instruction(builder, builder.use("end"))),
            *target_builder.arms_finish(builder, _code_of(builder, builder.use("out")), "if"),
            builder.let("result", _fresh(builder, builder.use("module"))),
            push(
                builder,
                builder.use("out"),
                _load_instruction(
                    builder,
                    loc(builder),
                    builder.use("result"),
                    builder.field(builder.use("arms_state"), "type", "value"),
                    builder.field(builder.use("arms_state"), "slot"),
                ),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        _code_of(builder, builder.use("out")),
                        _llvm_value_new(
                            builder, builder.field(builder.use("arms_state"), "type", "value"), builder.use("result")
                        ),
                    ),
                )
            ),
        )

    return target_builder.module_function(
        builder,
        "llvm_arms",
        [
            ("xx", functools.partial(xx_type, builder)),
            ("loc", functools.partial(loc_type, builder)),
            ("module", functools.partial(_llvm_module_type, builder)),
            ("out", functools.partial(_instructions_type, builder)),
            ("arms", lambda: builder.list_type(_arm_type(builder))),
            ("has_else", functools.partial(bool_type, builder)),
        ],
        lambda: builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
        arms,
    )


def _parts_type(builder):
    """The parts of a composite literal by key: each a code value, or the errors of the expression that made it."""
    return builder.map_type(builder.module_builder.types_constkey(), eresult_code_value_type(builder))


def _held_type(builder):
    """The constants a composite type holds, by key."""
    return builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.eval_value())


def _held_new(builder):
    return builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_value())


def _composite_type(builder, elements, keys, held, named=None, implemented=None):
    return target_builder.composite_type(
        builder, "type_composite", "composite_name", elements, keys, held, named, implemented
    )


def _field_find(builder, fields, key):
    """Host expression: an option of `{at, member}`, the position and the field of `fields` (`llvm_field`s) keyed
    `key`."""
    return target_builder.member_find(
        builder,
        fields,
        lowered_object_type(builder, "llvm_field"),
        lambda member: builder.call_method(member, "key", builder.tuple()),
        key,
    )


def _named_name(builder):
    """Inside a `type_composite` method: the declared record's name (the type is named: see `impl`)."""
    return builder.call_method(builder.field(inner_field(builder, "named"), "value"), "name", builder.tuple())


def _unimplemented_panic(builder):
    return builder.module_builder.panic(
        builder.concatenate(
            builder.string("llvm: record "),
            _named_name(builder),
            builder.string(" is declared but its fields are not implemented (record_implementation)"),
        )
    )


def _part_types(builder):
    """Inside an `type_composite` method: the type of every part by key."""
    return host_call_record(
        builder,
        "host_part_types",
        builder.entry("keys", inner_field(builder, "keys")),
        builder.entry("elements", inner_field(builder, "elements")),
        builder.entry("held", inner_field(builder, "held")),
    )


def _integer_type_of_specification(builder, specification):
    return construct(
        builder,
        "type_integer",
        builder.entry("bits", number(builder, specification.bits)),
        builder.entry("signed", builder.boolean(specification.signed)),
        builder.entry("min", builder.number(specification.min)),
        builder.entry("max", builder.number(specification.max)),
    )


# The host functions of the contiguous layout of union_llvm.atz and option_llvm.atz (`_union_impls`), exported under
# these names.
UNION_EXPORTS = ["union_storage", "union_store", "union_view"]

# The integer types a union's storage is an array of, by alignment (bytes): the signed one of that width.
UNION_STORAGE_INTEGERS = [spec for spec in LLVM_INTEGER_SPECIFICATIONS if spec.signed and spec.bits >= 8]


def _union_definitions(builder, out):
    """The union storage host functions (`_union_impls`)."""
    _function_definition(
        builder,
        out,
        "host_union_storage",
        builder.record(
            builder.entry("xx", xx_type(builder)), builder.entry("elements", builder.list_type(eval_type(builder)))
        ),
        eval_type(builder),
    )
    _function_definition(
        builder,
        out,
        "host_union_store",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("cv", builder.call(builder.module_builder.types_option(), code_value_type(builder))),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_union_store")
    _function_definition(
        builder,
        out,
        "host_union_view",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        code_value_type(builder),
    )


def _union_implementations(builder, out):
    """A union laid out as C and Rust lay out a tagged union (union_llvm.atz; option_llvm.atz alike): the tag, then
    one storage holding the active variant's payload whole, as a value of its own type at the storage's start (so a
    payload, a record, a tuple or a union, is a place of its own layout within a union that is one, and borrows in
    place).
    `union_storage{xx, elements}` is the storage type for the payload types `elements`: an array of the integer as wide
    as their largest alignment, as long as the largest size takes (an aggregate of it is aligned for every payload);
    `union_store{xx, loc, type, cv}` is the storage `type` holding the payload `cv` (stored in a slot of the storage
    type, read back whole), the storage's zero for none (a variant without a payload); `union_view{xx, loc, type, cv}`
    is the payload of type `type` in the storage `cv`: a place at the storage's address when the storage is one, else
    the storage stored in a slot and the payload read out of it (a register)."""
    size_aspect = builder.lower(builder.field(builder.use("values"), "size_aspect"))
    align_aspect = builder.lower(builder.field(builder.use("values"), "alignment_aspect"))

    def measured(interface, name, type_):
        return interface_call(
            builder,
            interface,
            name,
            builder.field(aspect_lookup(builder, xx(builder), type_, interface), "value"),
            xx(builder),
        )

    function_implementation(
        builder,
        out,
        "host_union_storage",
        body(
            builder,
            builder.let(
                "__union_layout",
                builder.record(builder.entry("size", builder.int_of(0)), builder.entry("align", builder.int_of(1))),
            ),
            builder.foreach(
                argument(builder, "elements"),
                "__union_element",
                builder.sequence(
                    builder.let("__union_size", measured(size_aspect, "size", builder.use("__union_element"))),
                    builder.let("__union_align", measured(align_aspect, "alignment", builder.use("__union_element"))),
                    builder.if_only(
                        builder.module_builder.operator_gt(
                            builder.use("__union_size"), builder.field(builder.use("__union_layout"), "size")
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("__union_layout"), "size"), builder.use("__union_size")
                        ),
                    ),
                    builder.if_only(
                        builder.module_builder.operator_gt(
                            builder.use("__union_align"), builder.field(builder.use("__union_layout"), "align")
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("__union_layout"), "align"), builder.use("__union_align")
                        ),
                    ),
                ),
            ),
            builder.let("__union_width", builder.field(builder.use("__union_layout"), "align")),
            builder.return_(
                builder.module_builder.as_(
                    construct(
                        builder,
                        "type_array",
                        builder.entry(
                            "element",
                            builder.module_builder.if_of(
                                [
                                    (
                                        builder.equal(builder.use("__union_width"), builder.int_of(spec.bits // 8)),
                                        builder.module_builder.as_(
                                            _integer_type_of_specification(builder, spec), eval_type(builder)
                                        ),
                                    )
                                    for spec in UNION_STORAGE_INTEGERS
                                ],
                                builder.module_builder.panic(
                                    builder.concatenate(
                                        builder.string("llvm: no integer type has the alignment "),
                                        to_string(builder, builder.use("__union_width")),
                                    )
                                ),
                            ),
                        ),
                        builder.entry(
                            "count",
                            builder.module_builder.operator_div(
                                target_builder.round_up(
                                    builder,
                                    builder.field(builder.use("__union_layout"), "size"),
                                    builder.use("__union_width"),
                                ),
                                builder.use("__union_width"),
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
        out,
        "host_union_store",
        body(
            builder,
            builder.if_only(
                builder.not_(builder.field(argument(builder, "cv"), "is_some")),
                return_method(
                    builder,
                    code_value_of(
                        builder,
                        code_none(builder, argument(builder, "loc")),
                        _llvm_value_new(builder, argument(builder, "type"), builder.string("zeroinitializer")),
                    ),
                ),
            ),
            builder.let("module", _current_module_known(builder)),
            builder.let(
                "payload_value",
                target_builder.ssa(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.use("module"),
                    builder.field(argument(builder, "cv"), "value"),
                ),
            ),
            builder.let("out", _instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("payload_value"))),
            builder.let("union_slot", builder.call_method(builder.use("module"), "slot", argument(builder, "type"))),
            push(
                builder,
                builder.use("out"),
                _store_instruction(
                    builder,
                    loc(builder),
                    _llvm_value_of(builder, builder.use("payload_value")),
                    builder.use("union_slot"),
                ),
            ),
            builder.let("register", _fresh(builder, builder.use("module"))),
            push(
                builder,
                builder.use("out"),
                _load_instruction(
                    builder, loc(builder), builder.use("register"), argument(builder, "type"), builder.use("union_slot")
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _llvm_value_new(builder, argument(builder, "type"), builder.use("register")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_union_view",
        body(
            builder,
            builder.let("storage_value", _llvm_value_of(builder, argument(builder, "cv"))),
            builder.match_of(
                _value_place(builder, builder.use("storage_value")),
                "__union_place",
                builder.sequence(),
                builder.entry(
                    "some",
                    return_method(
                        builder,
                        code_value_of(
                            builder,
                            code_value_code(builder, argument(builder, "cv")),
                            _llvm_value_part_place(
                                builder,
                                builder.use("storage_value"),
                                argument(builder, "type"),
                                builder.use("__union_place"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("module", _current_module_known(builder)),
            builder.let("out", _instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
            builder.let(
                "union_slot",
                builder.call_method(
                    builder.use("module"), "slot", code_value_value_type(builder, argument(builder, "cv"))
                ),
            ),
            push(
                builder,
                builder.use("out"),
                _store_instruction(builder, loc(builder), builder.use("storage_value"), builder.use("union_slot")),
            ),
            builder.let("register", _fresh(builder, builder.use("module"))),
            push(
                builder,
                builder.use("out"),
                _load_instruction(
                    builder, loc(builder), builder.use("register"), argument(builder, "type"), builder.use("union_slot")
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _llvm_value_new(builder, argument(builder, "type"), builder.use("register")),
                )
            ),
        ),
    )


def _current_module_known(builder):
    """The current llvm module from `arg.xx` in a method with no error channel (the target is this one)."""
    return builder.call_method(
        builder.call(
            builder.module_builder.must_reinterpret(),
            builder.tuple(builder.field(xx(builder), "target"), lowered_object_type(builder, "llvm_target")),
        ),
        "module",
        builder.tuple(),
    )


def _take_parts(builder):
    """Inside an `type_composite` record method: the parts of `arg.value` by key."""
    return host_call_record(
        builder,
        "host_take_parts",
        builder.entry("xx", xx(builder)),
        builder.entry("loc", loc(builder)),
        builder.entry("module", _current_module_known(builder)),
        builder.entry("type", outer(builder)),
        builder.entry("keys", inner_field(builder, "keys")),
        builder.entry("elements", inner_field(builder, "elements")),
        builder.entry("held", inner_field(builder, "held")),
        builder.entry("value", reinterpret(builder, argument(builder, "value"), "llvm_value")),
    )


def _same_shape(builder, xx_, first, second):
    return host_call_record(
        builder, "host_same_shape", builder.entry("xx", xx_), builder.entry("a", first), builder.entry("b", second)
    )


def _component_of(builder, loc_, module_, type_, llvm_value, index, element_type):
    """Statements binding `component` to the component `index` (a host int) of the composite value `llvm_value` of type
    `type_`: a place (gep) for a value in memory, else an `extractvalue` register; the instruction is pushed on `out`.
    """
    i32 = _integer_type(builder, "i32")
    return [
        builder.let("component_ssa", _fresh(builder, module_)),
        builder.if_else(
            _value_is_memory(builder, llvm_value),
            push(
                builder,
                builder.use("out"),
                _instruction(
                    builder,
                    loc_,
                    "getelementptr",
                    builder.entry(
                        "result",
                        _llvm_value_new(
                            builder,
                            construct(builder, "type_pointer", builder.entry("pointee", element_type)),
                            builder.use("component_ssa"),
                        ),
                    ),
                    builder.entry("base", type_),
                    builder.entry("pointer", _value_memory(builder, llvm_value)),
                    builder.entry(
                        "indices",
                        builder.list_new(
                            lowered_object_type(builder, "llvm_value"),
                            _llvm_value_new(builder, i32, builder.string_constant("0")),
                            _llvm_value_new(builder, i32, to_string(builder, index)),
                        ),
                    ),
                ),
            ),
            push(
                builder,
                builder.use("out"),
                _instruction(
                    builder,
                    loc_,
                    "extractvalue",
                    builder.entry("result", _llvm_value_new(builder, element_type, builder.use("component_ssa"))),
                    builder.entry("aggregate", llvm_value),
                    builder.entry("index", index),
                ),
            ),
        ),
        builder.let(
            "component",
            builder.if_else(
                _value_is_memory(builder, llvm_value),
                _llvm_value_part_place(builder, llvm_value, element_type, builder.use("component_ssa")),
                _llvm_value_new(builder, element_type, builder.use("component_ssa")),
            ),
        ),
    ]


def _insert_chain(builder, loc_, module_, type_, part_values):
    """Statements binding `aggregate` to the aggregate of type `type_` built from the values `part_values` (a list of
    llvm_values) by an `insertvalue` chain pushed on `out`; an empty list leaves `aggregate` empty."""
    return [
        builder.let("aggregate", builder.list_new(lowered_object_type(builder, "llvm_value"))),
        builder.let("aggregate_index", builder.record(builder.entry("value", builder.int_of(0)))),
        builder.foreach(
            part_values,
            "part_value",
            builder.sequence(
                builder.let("register", _fresh(builder, module_)),
                builder.let("previous", builder.option_none(lowered_object_type(builder, "llvm_value"))),
                builder.foreach(
                    builder.use("aggregate"),
                    "previous_aggregate",
                    builder.module_builder.set(
                        builder.use("previous"),
                        builder.option_some(
                            lowered_object_type(builder, "llvm_value"), builder.use("previous_aggregate")
                        ),
                    ),
                ),
                push(
                    builder,
                    builder.use("out"),
                    _instruction(
                        builder,
                        loc_,
                        "insertvalue",
                        builder.entry("result", _llvm_value_new(builder, type_, builder.use("register"))),
                        builder.entry("type", type_),
                        builder.entry("aggregate", builder.use("previous")),
                        builder.entry("value", builder.use("part_value")),
                        builder.entry("index", builder.field(builder.use("aggregate_index"), "value")),
                    ),
                ),
                builder.module_builder.set(
                    builder.use("aggregate"),
                    builder.list_new(
                        lowered_object_type(builder, "llvm_value"),
                        _llvm_value_new(builder, type_, builder.use("register")),
                    ),
                ),
                builder.increment(builder.field(builder.use("aggregate_index"), "value")),
            ),
        ),
    ]


def _field_of_components(builder):
    """Inside `host_field`, on a literal's components `s` (code values): runs their code in order and keeps the
    component at `rank`; the other components are dropped, last first (they were made for a value that is not used
    whole)."""
    return builder.sequence(
        count_let(builder, "component_index"),
        builder.let("others", builder.list_new(code_value_type(builder))),
        builder.foreach(
            _components_parts(builder, builder.use("source_payload")),
            "component_value",
            builder.sequence(
                append_code(builder, builder.use("out"), code_value_code(builder, builder.use("component_value"))),
                builder.if_else(
                    builder.equal(
                        builder.field(builder.use("component_index"), "value"),
                        builder.field(builder.use("rank"), "value"),
                    ),
                    push(builder, builder.use("kept"), builder.use("component_value")),
                    push(builder, builder.use("others"), builder.use("component_value")),
                ),
                builder.increment(builder.field(builder.use("component_index"), "value")),
            ),
        ),
        *drop_reversed(builder, argument(builder, "xx"), argument(builder, "loc"), builder.use("others")),
    )


def _composite_definitions(builder, out):
    keys_type = builder.list_type(builder.module_builder.types_constkey())
    parts_type = builder.map_type(builder.module_builder.types_constkey(), eresult_code_value_type(builder))
    target_builder.composite_shape_definitions(builder, out, "llvm", _held_type(builder))
    _function_definition(
        builder,
        out,
        "host_parts_once",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("out", _instructions_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    _function_definition(
        builder,
        out,
        "host_cast_parts",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("cv", code_value_type(builder)),
            builder.entry("parts", parts_type),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_cast_parts")
    _function_definition(
        builder,
        out,
        "host_take_parts",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("keys", keys_type),
            builder.entry("elements", builder.list_type(eval_type(builder))),
            builder.entry("held", _held_type(builder)),
            builder.entry("value", _llvm_value_type(builder)),
        ),
        parts_type,
    )
    _function_definition(
        builder,
        out,
        "host_field",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("keys", keys_type),
            builder.entry("elements", builder.list_type(eval_type(builder))),
            builder.entry("held", _held_type(builder)),
            builder.entry("value", code_value_type(builder)),
            builder.entry("key", builder.module_builder.types_constkey()),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_field")
    _function_definition(
        builder,
        out,
        "host_compose",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("code", code_type(builder)),
            builder.entry("parts", _parts_type(builder)),
        ),
        builder.call(builder.module_builder.types_option(), code_value_type(builder)),
    )


def _composite_implementations(builder, out):
    """The composite helpers: part types and parts by key, shape equality, casts from any record, and the
    composition of a literal whose parts are llvm values (an `insertvalue` chain)."""
    part_types_of = composite_shape_implementations(builder, out, "aspect_composite", "llvm")
    # `host_parts_once{loc, out, cv}`: the value `cv` with the code that makes it, and its parts' at every depth (a
    # composite of parts carries each part's code), appended to `out` once, and the value left code-free: a composite
    # kept as its parts past the cast that made it (host_cast_parts) may be read more than once. A constant part (no
    # code) is left as it is.
    function_implementation(
        builder,
        out,
        "host_parts_once",
        body(
            builder,
            builder.if_only(
                builder.not_(_is_llvm(builder, argument(builder, "xx"), argument(builder, "cv"))),
                return_method(builder, argument(builder, "cv")),
            ),
            builder.let("part_value", _llvm_value_of(builder, argument(builder, "cv"))),
            append_code(builder, argument(builder, "out"), code_value_code(builder, argument(builder, "cv"))),
            builder.match_of(
                builder.call_method(builder.use("part_value"), "source", builder.tuple()),
                "part_source",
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
                        builder.let("once_parts", builder.list_new(code_value_type(builder))),
                        builder.foreach(
                            _components_parts(builder, builder.use("part_source")),
                            "inner_part",
                            push(
                                builder,
                                builder.use("once_parts"),
                                host_call_record(
                                    builder,
                                    "host_parts_once",
                                    builder.entry("xx", argument(builder, "xx")),
                                    builder.entry("loc", argument(builder, "loc")),
                                    builder.entry("out", argument(builder, "out")),
                                    builder.entry("cv", builder.use("inner_part")),
                                ),
                            ),
                        ),
                        return_method(
                            builder,
                            code_value_of(
                                builder,
                                code_none(builder, argument(builder, "loc")),
                                _llvm_value_components_at(
                                    builder,
                                    _value_type_of(builder, builder.use("part_value")),
                                    builder.use("once_parts"),
                                    builder.call_method(builder.use("part_source"), "place", builder.tuple()),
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
        out,
        "host_cast_parts",
        body(
            builder,
            builder.let("out", _instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
            builder.let("own", part_types_of(argument(builder, "type"))),
            builder.let(
                "held",
                aspect_call(builder, argument(builder, "xx"), argument(builder, "type"), "aspect_composite", "held"),
            ),
            # A literal whose every part is already a dynamic value of its component type (a borrowed union's
            # parts, read in place) is the composite of those parts as they are: a place stays a place (an
            # assignment through it reaches the part), and the whole materializes only where it is used whole. The
            # parts' code (every depth of it) is the result's code, run once where the cast is, and the parts come
            # out code-free: unlike a literal (host_compose, consumed where it is made), a cast's result persists
            # (bound, a call's argument read field by field), and code inside its parts would run again at every read.
            # Only parts whose type does not drop are kept in place: a dropping part read out of a binding is owned by
            # that binding until the general path consumes it (a use of the binding moves it), and a place kept as it is
            # would be destroyed both by the binding and through the cast's result.
            builder.let(
                "__all_kept",
                builder.record(
                    builder.entry("value", builder.module_builder.as_(builder.boolean(True), bool_type(builder)))
                ),
            ),
            # the parts' code gathered apart from `out` while the parts are checked: a part failing the check sends
            # the cast down the general path, which reads the parts' code itself
            builder.let("__literal_code", _instructions_new(builder)),
            builder.let("__part_values", builder.list_new(code_value_type(builder))),
            builder.foreach(
                builder.use("own"),
                "part_entry",
                builder.sequence(
                    builder.let(
                        "__part_entry",
                        builder.call_method(
                            argument(builder, "parts"), "get", builder.field(builder.use("part_entry"), "key")
                        ),
                    ),
                    builder.match_of(
                        builder.use("__part_entry"),
                        "__part_value",
                        None,
                        builder.entry(
                            "errs",
                            builder.module_builder.set(
                                builder.field(builder.use("__all_kept"), "value"),
                                builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
                            ),
                        ),
                        builder.entry(
                            "mixed",
                            builder.module_builder.set(
                                builder.field(builder.use("__all_kept"), "value"),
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
                                            builder.use("held"), "has", builder.field(builder.use("part_entry"), "key")
                                        )
                                    ),
                                    and_bool(
                                        builder,
                                        builder.not_(
                                            builder.field(
                                                aspect_lookup(
                                                    builder,
                                                    argument(builder, "xx"),
                                                    builder.field(builder.use("part_entry"), "value"),
                                                    drop_aspect(builder),
                                                ),
                                                "is_some",
                                            )
                                        ),
                                        and_bool(
                                            builder,
                                            _is_llvm(builder, argument(builder, "xx"), builder.use("__part_value")),
                                            is_equal(
                                                builder,
                                                argument(builder, "xx"),
                                                builder.field(builder.use("part_entry"), "value"),
                                                code_value_value_type(builder, builder.use("__part_value")),
                                            ),
                                        ),
                                    ),
                                ),
                                push(
                                    builder,
                                    builder.use("__part_values"),
                                    host_call_record(
                                        builder,
                                        "host_parts_once",
                                        builder.entry("xx", argument(builder, "xx")),
                                        builder.entry("loc", argument(builder, "loc")),
                                        builder.entry("out", builder.use("__literal_code")),
                                        builder.entry("cv", builder.use("__part_value")),
                                    ),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("__all_kept"), "value"),
                                    builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.field(builder.use("__all_kept"), "value"),
                builder.sequence(
                    builder.foreach(
                        builder.use("__literal_code"),
                        "__literal_instruction",
                        push(builder, builder.use("out"), builder.use("__literal_instruction")),
                    ),
                    # A place or a register of the same layout is itself, as the new type: the parts read for the
                    # check are not kept (a composite of parts read out of a place would read them again at every
                    # use of the value). A literal (a composite of parts, or a constant record of them) is the
                    # composite of its parts.
                    builder.if_only(
                        _is_llvm(builder, argument(builder, "xx"), argument(builder, "cv")),
                        builder.sequence(
                            builder.let("__source_value", _llvm_value_of(builder, argument(builder, "cv"))),
                            builder.match_of(
                                builder.call_method(builder.use("__source_value"), "source", builder.tuple()),
                                "__source_payload",
                                return_method(
                                    builder,
                                    code_value_of(
                                        builder,
                                        _code_of(builder, builder.use("out")),
                                        construct(
                                            builder,
                                            "llvm_value",
                                            builder.entry("type", argument(builder, "type")),
                                            builder.entry(
                                                "source",
                                                builder.call_method(
                                                    builder.use("__source_value"), "source", builder.tuple()
                                                ),
                                            ),
                                            builder.entry(
                                                "raw_place",
                                                builder.call_method(
                                                    builder.use("__source_value"), "raw_place", builder.tuple()
                                                ),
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
                            _llvm_value_components(builder, argument(builder, "type"), builder.use("__part_values")),
                        ),
                    ),
                ),
            ),
            builder.let("llvm_values", builder.list_new(lowered_object_type(builder, "llvm_value"))),
            *cast_parts_deferred(
                builder,
                lambda type_, code_value: _operand(
                    builder,
                    argument(builder, "xx"),
                    argument(builder, "loc"),
                    argument(builder, "module"),
                    type_,
                    code_value,
                ),
                lambda code_value: push(builder, builder.use("llvm_values"), _llvm_value_of(builder, code_value)),
            ),
            *_insert_chain(
                builder,
                argument(builder, "loc"),
                argument(builder, "module"),
                argument(builder, "type"),
                builder.use("llvm_values"),
            ),
            builder.foreach(
                builder.use("aggregate"),
                "aggregate_value",
                return_method(
                    builder,
                    code_value_of(builder, _code_of(builder, builder.use("out")), builder.use("aggregate_value")),
                ),
            ),
            fail_error(builder, argument(builder, "loc"), "an empty composite has no llvm value"),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_take_parts",
        body(
            builder,
            *_component_code_values(
                builder,
                argument(builder, "loc"),
                argument(builder, "module"),
                argument(builder, "type"),
                argument(builder, "elements"),
                argument(builder, "value"),
            ),
            *indexed(builder, builder.use("component_code_values"), code_value_type(builder), "component_map"),
            builder.let(
                "result", builder.map_new(builder.module_builder.types_constkey(), eresult_code_value_type(builder))
            ),
            count_let(builder, "rank"),
            builder.foreach(
                argument(builder, "keys"),
                "part_key",
                builder.if_else(
                    builder.call_method(argument(builder, "held"), "has", builder.use("part_key")),
                    builder.call_method(
                        builder.use("result"),
                        "put",
                        builder.tuple(
                            builder.use("part_key"),
                            ok_code_value(
                                builder,
                                code_value_of(
                                    builder,
                                    code_none(builder, argument(builder, "loc")),
                                    builder.call_method(argument(builder, "held"), "get", builder.use("part_key")),
                                ),
                            ),
                        ),
                    ),
                    builder.sequence(
                        builder.call_method(
                            builder.use("result"),
                            "put",
                            builder.tuple(
                                builder.use("part_key"),
                                ok_code_value(
                                    builder,
                                    builder.call_method(
                                        builder.use("component_map"),
                                        "get",
                                        to_string(builder, builder.field(builder.use("rank"), "value")),
                                    ),
                                ),
                            ),
                        ),
                        builder.increment(builder.field(builder.use("rank"), "value")),
                    ),
                ),
            ),
            builder.return_(builder.use("result")),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_field",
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
                    builder.entry("value", builder.int_of(0)),
                    builder.entry("found", builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
                ),
            ),
            builder.foreach(
                argument(builder, "keys"),
                "part_key",
                builder.if_only(
                    builder.not_(builder.field(builder.use("rank"), "found")),
                    builder.if_else(
                        builder.equal(builder.use("part_key"), argument(builder, "key")),
                        builder.module_builder.set(
                            builder.field(builder.use("rank"), "found"),
                            builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
                        ),
                        builder.if_only(
                            builder.not_(
                                builder.call_method(argument(builder, "held"), "has", builder.use("part_key"))
                            ),
                            builder.increment(builder.field(builder.use("rank"), "value")),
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
            builder.let("out", _instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "value"))),
            builder.let("composite_value", _llvm_value_of(builder, argument(builder, "value"))),
            builder.let("kept", builder.list_new(code_value_type(builder))),
            builder.match_of(
                builder.call_method(builder.use("composite_value"), "source", builder.tuple()),
                "source_payload",
                builder.sequence(
                    *indexed(builder, argument(builder, "elements"), eval_type(builder), "component_types"),
                    *_component_of(
                        builder,
                        argument(builder, "loc"),
                        argument(builder, "module"),
                        argument(builder, "type"),
                        builder.use("composite_value"),
                        builder.field(builder.use("rank"), "value"),
                        builder.call_method(
                            builder.use("component_types"),
                            "get",
                            to_string(builder, builder.field(builder.use("rank"), "value")),
                        ),
                    ),
                    push(
                        builder,
                        builder.use("kept"),
                        code_value_of(builder, code_none(builder, argument(builder, "loc")), builder.use("component")),
                    ),
                    # a register composite is a temporary: the components not read drop (last first)
                    builder.if_only(
                        builder.not_(_value_is_memory(builder, builder.use("composite_value"))),
                        builder.sequence(
                            builder.let("others", builder.list_new(code_value_type(builder))),
                            count_let(builder, "other_index"),
                            builder.foreach(
                                argument(builder, "elements"),
                                "other_element_type",
                                builder.sequence(
                                    builder.if_only(
                                        builder.not_(
                                            builder.equal(
                                                builder.field(builder.use("other_index"), "value"),
                                                builder.field(builder.use("rank"), "value"),
                                            )
                                        ),
                                        builder.sequence(
                                            *_component_of(
                                                builder,
                                                argument(builder, "loc"),
                                                argument(builder, "module"),
                                                argument(builder, "type"),
                                                builder.use("composite_value"),
                                                builder.field(builder.use("other_index"), "value"),
                                                builder.use("other_element_type"),
                                            ),
                                            push(
                                                builder,
                                                builder.use("others"),
                                                code_value_of(
                                                    builder,
                                                    code_none(builder, argument(builder, "loc")),
                                                    builder.use("component"),
                                                ),
                                            ),
                                        ),
                                    ),
                                    builder.increment(builder.field(builder.use("other_index"), "value")),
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
                builder.use("kept"),
                "kept_value",
                return_method(
                    builder,
                    code_value_of(
                        builder,
                        _code_of(builder, builder.use("out")),
                        code_value_value(builder, builder.use("kept_value")),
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
        out,
        "host_compose",
        body(
            builder,
            builder.let("out", _instructions_new(builder)),
            append_code(builder, builder.use("out"), argument(builder, "code")),
            builder.let("part_keys", builder.list_new(builder.module_builder.types_constkey())),
            builder.let("held", _held_new(builder)),
            builder.let(
                "llvm_part_types", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))
            ),
            builder.let(
                "llvm_part_values", builder.map_new(builder.module_builder.types_constkey(), code_value_type(builder))
            ),
            # the llvm parts' code, in literal order: carried by the first component (every use of the components
            # runs their code in component order, so all of it runs first, once, as the literal was evaluated). A
            # consumer that reads a component more than once (an ops record's fields grafted into a body,
            # json.ops_module) runs the parts' code itself and reads them code-free.
            builder.let("literal_code", _instructions_new(builder)),
            count_let(builder, "llvm_part_count"),
            builder.foreach(
                argument(builder, "parts"),
                "part_entry",
                builder.sequence(
                    builder.let("part_key", builder.field(builder.use("part_entry"), "key")),
                    push(builder, builder.use("part_keys"), builder.use("part_key")),
                    builder.let(
                        "part_code_value",
                        builder.match_eresult(
                            builder.field(builder.use("part_entry"), "value"),
                            "__part",
                            builder.use("__part"),
                            return_method(builder, builder.option_none(code_value_type(builder))),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(code_value_has_value(builder, builder.use("part_code_value"))),
                        return_method(builder, builder.option_none(code_value_type(builder))),
                    ),
                    builder.if_else(
                        _is_llvm(builder, argument(builder, "xx"), builder.use("part_code_value")),
                        builder.sequence(
                            builder.call_method(
                                builder.use("llvm_part_types"),
                                "put",
                                builder.tuple(
                                    builder.use("part_key"),
                                    code_value_value_type(builder, builder.use("part_code_value")),
                                ),
                            ),
                            append_code(
                                builder,
                                builder.use("literal_code"),
                                code_value_code(builder, builder.use("part_code_value")),
                            ),
                            builder.call_method(
                                builder.use("llvm_part_values"),
                                "put",
                                builder.tuple(
                                    builder.use("part_key"),
                                    code_value_of(
                                        builder,
                                        code_none(builder, argument(builder, "loc")),
                                        code_value_value(builder, builder.use("part_code_value")),
                                    ),
                                ),
                            ),
                            builder.increment(builder.field(builder.use("llvm_part_count"), "value")),
                        ),
                        builder.sequence(
                            append_code(
                                builder, builder.use("out"), code_value_code(builder, builder.use("part_code_value"))
                            ),
                            builder.call_method(
                                builder.use("held"),
                                "put",
                                builder.tuple(
                                    builder.use("part_key"), code_value_value(builder, builder.use("part_code_value"))
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.field(builder.use("llvm_part_count"), "value"), builder.int_of(0)),
                return_method(builder, builder.option_none(code_value_type(builder))),
            ),
            builder.let(
                "order",
                builder.call(builder.eval_builtin("constkeys_canonical"), builder.use("part_keys")),
            ),
            builder.let("elements", builder.list_new(eval_type(builder))),
            builder.let("component_values", builder.list_new(code_value_type(builder))),
            builder.foreach(
                builder.use("order"),
                "part_key",
                builder.if_only(
                    builder.call_method(builder.use("llvm_part_types"), "has", builder.use("part_key")),
                    builder.sequence(
                        push(
                            builder,
                            builder.use("elements"),
                            builder.call_method(builder.use("llvm_part_types"), "get", builder.use("part_key")),
                        ),
                        builder.let(
                            "component",
                            builder.call_method(builder.use("llvm_part_values"), "get", builder.use("part_key")),
                        ),
                        push(
                            builder,
                            builder.use("component_values"),
                            builder.if_else(
                                builder.equal(builder.field(builder.use("component_values"), "len"), builder.int_of(0)),
                                code_value_of(
                                    builder,
                                    _code_of(builder, builder.use("literal_code")),
                                    code_value_value(builder, builder.use("component")),
                                ),
                                builder.use("component"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "composite",
                _composite_type(builder, builder.use("elements"), builder.use("order"), builder.use("held")),
            ),
            builder.return_(
                builder.option_some(
                    code_value_type(builder),
                    code_value_of(
                        builder,
                        _code_of(builder, builder.use("out")),
                        _llvm_value_components(builder, builder.use("composite"), builder.use("component_values")),
                    ),
                )
            ),
        ),
    )


def _composite_type_object(builder, out):
    """`type_composite{elements, keys, held, record}`: the target's composite, a first-class aggregate `{ T0, T1, … }`.
    `keys` names every part in order (constkeys; a tuple's are 0..n-1); a part is a component (its type in `elements`,
    in the same order) or a constant held in the type (`held`, by key). `.name`/`.0` are the parts: an `extractvalue` of
    a register value, a place (gep) of a value in memory; it binds to one slot, is passed and returned whole, and
    dropping it drops its components. A record of castable parts (a host one, the dynamic target's, or another
    composite) casts to it part by part through an `insertvalue` chain; its own record aspect hands the parts back, so
    const functions walk a dynamic composite like a constant one.
    """
    no_cast = no_cast_to(builder)
    i32 = _integer_type(builder, "i32")

    def component(self_code_value, index, element_type):
        """The component `index` (a host int) of the composite value `self_code_value`: a place for a value in memory,
        else an `extractvalue` register."""
        return builder.sequence(
            builder.let("self_value", _llvm_value_of(builder, self_code_value)),
            builder.let("out", _instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, self_code_value)),
            builder.let("register", _fresh(builder, _current_module(builder))),
            builder.if_only(
                _value_is_memory(builder, builder.use("self_value")),
                builder.sequence(
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder,
                            loc(builder),
                            "getelementptr",
                            builder.entry(
                                "result",
                                _llvm_value_new(
                                    builder,
                                    construct(builder, "type_pointer", builder.entry("pointee", element_type)),
                                    builder.use("register"),
                                ),
                            ),
                            builder.entry("base", outer(builder)),
                            builder.entry("pointer", _value_memory(builder, builder.use("self_value"))),
                            builder.entry(
                                "indices",
                                builder.list_new(
                                    lowered_object_type(builder, "llvm_value"),
                                    _llvm_value_new(builder, i32, builder.string_constant("0")),
                                    _llvm_value_new(builder, i32, to_string(builder, index)),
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
                                _llvm_value_part_place(
                                    builder, builder.use("self_value"), element_type, builder.use("register")
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            push(
                builder,
                builder.use("out"),
                _instruction(
                    builder,
                    loc(builder),
                    "extractvalue",
                    builder.entry("result", _llvm_value_new(builder, element_type, builder.use("register"))),
                    builder.entry("aggregate", builder.use("self_value")),
                    builder.entry("index", index),
                ),
            ),
            return_method(
                builder,
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        _code_of(builder, builder.use("out")),
                        _llvm_value_new(builder, element_type, builder.use("register")),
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
        out,
        "type_composite",
        body(
            builder,
            builder.if_only(
                builder.field(inner_field(builder, "named"), "is_some"), return_method(builder, _named_name(builder))
            ),
            builder.let("descriptions", builder.list_new(string_type(builder))),
            builder.foreach(
                _part_types(builder),
                "part_entry",
                push(
                    builder,
                    builder.use("descriptions"),
                    builder.concatenate(
                        key_string(builder, builder.field(builder.use("part_entry"), "key")),
                        builder.string(": "),
                        type_description(builder, builder.field(builder.use("part_entry"), "value")),
                    ),
                ),
            ),
            builder.return_(
                builder.concatenate(
                    builder.string("{"), builder.join(builder.use("descriptions"), ", "), builder.string("}")
                )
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
                lower_use(builder, "aspect_llvm_type_id"),
                lower_use(builder, "aspect_composite_id"),
                aspect_id(builder, "reference"),
                lower_use(builder, "zero_aspect_id"),
                lower_use(builder, "size_aspect_id"),
                lower_use(builder, "alignment_aspect_id"),
                lower_use(builder, "view_aspect_id"),
                lower_use(builder, "parts_aspect_id"),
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
                    has_aspect(builder, xx(builder), source_type(builder), "aspect_composite"),
                    _same_shape(builder, xx(builder), outer(builder), source_type(builder)),
                ),
                return_method(builder, builder.not_(bool_false(builder))),
            ),
            builder.let(
                "source_types",
                host_call_record(
                    builder,
                    "host_source_types",
                    builder.entry("xx", xx(builder)),
                    builder.entry("type", source_type(builder)),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("source_types"), "is_some")),
                return_method(builder, bool_false(builder)),
            ),
            builder.return_(
                host_call_record(
                    builder,
                    "host_can_cast_parts",
                    builder.entry("xx", xx(builder)),
                    builder.entry("loc", loc(builder)),
                    builder.entry("type", outer(builder)),
                    builder.entry("src", builder.field(builder.use("source_types"), "value")),
                )
            ),
        ),
        body(
            builder,
            builder.let("source_value_type", code_value_value_type(builder, argument(builder, "cv"))),
            # A literal always converts part by part (a part's conversion is what consumes it: a borrow's
            # reservation ends there); a materialized value of this type, or of the same shape, is itself.
            builder.if_only(
                has_aspect(builder, xx(builder), builder.use("source_value_type"), "aspect_composite"),
                builder.sequence(
                    builder.let(
                        "is_literal",
                        builder.match_of(
                            builder.call_method(
                                _llvm_value_of(builder, argument(builder, "cv")), "source", builder.tuple()
                            ),
                            "source_payload",
                            builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
                            builder.entry(
                                "comps", builder.module_builder.as_(builder.boolean(True), bool_type(builder))
                            ),
                        ),
                    ),
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.not_(builder.use("is_literal")),
                            is_equal(builder, xx(builder), outer(builder), builder.use("source_value_type")),
                        ),
                        return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
                    ),
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.not_(builder.use("is_literal")),
                            _same_shape(builder, xx(builder), outer(builder), builder.use("source_value_type")),
                        ),
                        return_method(
                            builder,
                            _retag(builder, argument(builder, "cv"), outer(builder)),
                        ),
                    ),
                ),
            ),
            builder.return_(
                as_eresult(
                    builder,
                    host_call_record(
                        builder,
                        "host_cast_parts",
                        builder.entry("xx", xx(builder)),
                        builder.entry("loc", loc(builder)),
                        builder.entry("module", _current_module(builder)),
                        builder.entry("type", outer(builder)),
                        builder.entry("cv", argument(builder, "cv")),
                        builder.entry(
                            "parts",
                            host_call_record(
                                builder,
                                "host_source_parts",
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
        no_cast,
        cast_to_panic(builder),
        body(builder, builder.return_(_same_shape(builder, xx(builder), outer(builder), argument(builder, "other")))),
    )
    out.append(
        builder.implement_interface(
            builder.use("type_composite"),
            object_type(builder, "aspect_llvm_type"),
            builder.entry(
                "ir",
                builder.sequence(
                    builder.let("part_irs", builder.list_new(string_type(builder))),
                    builder.foreach(
                        inner_field(builder, "elements"),
                        "element_type",
                        push(
                            builder,
                            builder.use("part_irs"),
                            _host_ir_call(
                                builder,
                                _ir_argument_xx(builder),
                                _ir_argument_module(builder),
                                builder.use("element_type"),
                            ),
                        ),
                    ),
                    builder.return_(
                        builder.concatenate(
                            builder.string("{ "), builder.join(builder.use("part_irs"), ", "), builder.string(" }")
                        )
                    ),
                ),
            ),
            builder.entry("ssa", outer(builder)),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("type_composite"),
            object_type(builder, "aspect_composite"),
            builder.entry(
                "elements",
                builder.sequence(
                    builder.if_only(builder.not_(inner_field(builder, "impl")), _unimplemented_panic(builder)),
                    builder.return_(inner_field(builder, "elements")),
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
    # `record_implementation` gives a declared record its fields, once.
    method(
        builder,
        out,
        "type_composite",
        "set_fields",
        builder.record(
            builder.entry("elements", builder.list_type(eval_type(builder))),
            builder.entry("keys", builder.list_type(builder.module_builder.types_constkey())),
            builder.entry("held", _held_type(builder)),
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
            builder.module_builder.set(inner_field(builder, "elements"), argument(builder, "elements")),
            builder.module_builder.set(inner_field(builder, "keys"), argument(builder, "keys")),
            builder.module_builder.set(inner_field(builder, "held"), argument(builder, "held")),
            builder.module_builder.set(
                inner_field(builder, "impl"), builder.module_builder.as_(builder.boolean(True), bool_type(builder))
            ),
            builder.return_(builder.tuple()),
        ),
    )
    aggregate_layout_implementations(builder, out, "type_composite", inner_field(builder, "elements"))
    _zero_implementation(builder, out, "type_composite")
    _reference_implementation(builder, out, "type_composite")
    # A parameter whose components drop binds part by part over its component slots (host_parameter_slot).
    out.append(
        builder.implement_interface(
            builder.use("type_composite"),
            builder.module_builder.eval_aspect_initial_bind(),
            builder.entry(
                "initial_bind",
                body(
                    builder,
                    builder.let(
                        "parameter",
                        builder.call(
                            builder.module_builder.must_reinterpret(),
                            builder.tuple(argument(builder, "slot"), lowered_object_type(builder, "parameter_slot")),
                        ),
                    ),
                    builder.let("part_slots", builder.call_method(builder.use("parameter"), "parts", builder.tuple())),
                    builder.if_only(
                        builder.equal(builder.field(builder.use("part_slots"), "len"), builder.int_of(0)),
                        return_method(
                            builder,
                            builder.eresult_ok(
                                builder.module_builder.eval_binding(),
                                construct(
                                    builder,
                                    "llvm_binding",
                                    builder.entry(
                                        "type", builder.call_method(builder.use("parameter"), "type", builder.tuple())
                                    ),
                                    builder.entry(
                                        "ptr", builder.call_method(builder.use("parameter"), "ptr", builder.tuple())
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
                                builder.call_method(builder.use("parameter"), "type", builder.tuple()),
                                builder.lower(builder.field(builder.use("values"), "view_aspect")),
                            )
                        ),
                        return_method(
                            builder,
                            builder.eresult_ok(
                                builder.module_builder.eval_binding(),
                                host_call_record(
                                    builder,
                                    "host_parameter_plain",
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("slot", builder.use("parameter")),
                                    builder.entry("type", outer(builder)),
                                ),
                            ),
                        ),
                    ),
                    builder.let("part_bindings", builder.list_new(builder.module_builder.eval_binding())),
                    count_let(builder, "part_index"),
                    builder.foreach(
                        builder.use("part_slots"),
                        "part_slot",
                        builder.sequence(
                            builder.let(
                                "part_type",
                                builder.call_method(
                                    inner_field(builder, "elements"),
                                    "get",
                                    builder.field(builder.use("part_index"), "value"),
                                ),
                            ),
                            push(
                                builder,
                                builder.use("part_bindings"),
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
                                                builder.use("part_type"),
                                                builder.module_builder.eval_aspect_initial_bind(),
                                            ),
                                            "value",
                                        ),
                                        builder.record(
                                            builder.entry("xx", xx(builder)),
                                            builder.entry("loc", loc(builder)),
                                            builder.entry("slot", builder.use("part_slot")),
                                        ),
                                    ),
                                    builder.module_builder.eval_binding(),
                                ),
                            ),
                            builder.increment(builder.field(builder.use("part_index"), "value")),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            builder.module_builder.eval_binding(),
                            construct(
                                builder,
                                "llvm_composite_binding",
                                builder.entry("type", outer(builder)),
                                builder.entry("parts", builder.use("part_bindings")),
                                builder.entry(
                                    "place", builder.call_method(builder.use("parameter"), "ptr", builder.tuple())
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # A composite whose components drop binds part by part in one slot (host_bind_parts,
    # target_builder.composite_binding), so an owned component tracks its own moves and the whole is a place; any other
    # binds whole into one slot. A composite value (one with a view, values.atz's `view_aspect`: the composite itself,
    # or a slot of it) binds by parts; a borrow of an owned composite (handed down as the borrow it is, no view) binds
    # whole, the owner keeps its parts.
    bind_result_type = builder.module_builder.types_bind_result()
    out.append(
        builder.implement_interface(
            builder.use("type_composite"),
            builder.field(builder.use("values"), "view_aspect"),
            builder.entry(
                "view",
                as_eresult(
                    builder,
                    host_call_record(
                        builder,
                        "host_view",
                        builder.entry("xx", xx(builder)),
                        builder.entry("loc", loc(builder)),
                        builder.entry("cv", argument(builder, "cv")),
                    ),
                    code_value_type(builder),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("type_composite"),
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
                                builder.lower(builder.field(builder.use("values"), "view_aspect")),
                            ),
                        ),
                        return_method(
                            builder,
                            as_eresult(
                                builder,
                                host_call_record(
                                    builder,
                                    "host_bind_parts",
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("module", _current_module_in(builder, bind_result_type)),
                                    builder.entry("type", outer(builder)),
                                    builder.entry("cv", argument(builder, "cv")),
                                ),
                                bind_result_type,
                            ),
                        ),
                    ),
                    builder.let(
                        "stored",
                        unwrap_method(
                            builder,
                            as_eresult(
                                builder,
                                host_call_record(
                                    builder,
                                    "host_store_new",
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("module", _current_module_in(builder, bind_result_type)),
                                    builder.entry("cv", argument(builder, "cv")),
                                ),
                                code_value_type(builder),
                            ),
                            bind_result_type,
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            bind_result_type,
                            builder.call(
                                builder.module_builder.eval_bind_result(),
                                builder.record(
                                    builder.entry("code", code_value_code(builder, builder.use("stored"))),
                                    builder.entry(
                                        "binding",
                                        construct(
                                            builder,
                                            "llvm_binding",
                                            builder.entry(
                                                "type",
                                                _value_type_of(builder, _llvm_value_of(builder, builder.use("stored"))),
                                            ),
                                            builder.entry(
                                                "ptr",
                                                _value_memory(builder, _llvm_value_of(builder, builder.use("stored"))),
                                            ),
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
    out.append(
        builder.implement_interface(
            builder.use("type_composite"),
            builder.module_builder.eval_aspect_set(),
            builder.entry(
                "set",
                body(
                    builder,
                    builder.match_of(
                        builder.call_method(
                            _llvm_value_of(builder, argument(builder, "target")), "source", builder.tuple()
                        ),
                        "target_source",
                        builder.sequence(),
                        builder.entry(
                            "comps",
                            builder.sequence(
                                *_component_code_values(
                                    builder,
                                    loc(builder),
                                    _current_module(builder),
                                    outer(builder),
                                    inner_field(builder, "elements"),
                                    _llvm_value_of(builder, argument(builder, "value")),
                                ),
                                builder.let(
                                    "set_codes",
                                    builder.list_new(
                                        code_type(builder),
                                        code_value_code(builder, argument(builder, "target")),
                                        code_value_code(builder, argument(builder, "value")),
                                    ),
                                ),
                                count_let(builder, "part_index"),
                                builder.foreach(
                                    _components_parts(builder, builder.use("target_source")),
                                    "target_part",
                                    builder.sequence(
                                        builder.let("part_key", builder.field(builder.use("part_index"), "value")),
                                        builder.let(
                                            "part_value",
                                            unwrap_method(
                                                builder,
                                                cast_value(
                                                    builder,
                                                    xx(builder),
                                                    loc(builder),
                                                    builder.call_method(
                                                        inner_field(builder, "elements"), "get", builder.use("part_key")
                                                    ),
                                                    builder.call_method(
                                                        builder.use("component_code_values"),
                                                        "get",
                                                        builder.use("part_key"),
                                                    ),
                                                ),
                                                code_value_type(builder),
                                            ),
                                        ),
                                        builder.let(
                                            "set_result",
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
                                                            code_value_value_type(builder, builder.use("target_part")),
                                                            builder.module_builder.eval_aspect_set(),
                                                        ),
                                                        "value",
                                                    ),
                                                    builder.record(
                                                        builder.entry("xx", xx(builder)),
                                                        builder.entry("loc", loc(builder)),
                                                        builder.entry("target", builder.use("target_part")),
                                                        builder.entry("value", builder.use("part_value")),
                                                    ),
                                                ),
                                                code_value_type(builder),
                                            ),
                                        ),
                                        push(
                                            builder,
                                            builder.use("set_codes"),
                                            code_value_code(builder, builder.use("set_result")),
                                        ),
                                        builder.increment(builder.field(builder.use("part_index"), "value")),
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
                                                        builder.entry("entries", builder.use("set_codes")),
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
                    *target_builder.composite_store_whole(builder, _current_module(builder)),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("type_composite"),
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
                                    builder.string(
                                        " is declared but its fields are not implemented (record_implementation)"
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "part_key",
                        argument(builder, "key"),
                    ),
                    builder.return_(
                        as_eresult(
                            builder,
                            host_call_record(
                                builder,
                                "host_field",
                                builder.entry("xx", xx(builder)),
                                builder.entry("loc", loc(builder)),
                                builder.entry("module", _current_module(builder)),
                                builder.entry("type", outer(builder)),
                                builder.entry("keys", inner_field(builder, "keys")),
                                builder.entry("elements", inner_field(builder, "elements")),
                                builder.entry("held", inner_field(builder, "held")),
                                builder.entry("value", argument(builder, "value")),
                                builder.entry("key", builder.use("part_key")),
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
    out.append(
        builder.implement_interface(
            builder.use("type_composite"),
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
    # a tuple drop's element failures gather in `__tuple_drop_failures`
    drop_failure = target_builder.fail_collect(
        builder, "__tuple_drop_failures", builder.module_builder.return_label("__tuple_drop_label")
    )
    out.append(
        builder.implement_interface(
            builder.use("type_composite"),
            builder.use("drop_aspect"),
            builder.entry(
                "drop",
                body(
                    builder,
                    # A composite of component code values (a literal, or a use of a composite binding) drops its
                    # components as they are: a part read through its binding drops as that part's use does.
                    *target_builder.components_drop(
                        builder,
                        _llvm_value_of(builder, argument(builder, "cv")),
                        lambda comps: _components_parts(builder, comps),
                    ),
                    builder.let("codes", builder.list_new(code_type(builder))),
                    builder.let(
                        "materialized",
                        host_call_record(
                            builder,
                            "host_materialize",
                            builder.entry("loc", loc(builder)),
                            builder.entry("module", _current_module_in(builder, code_type(builder))),
                            builder.entry("cv", argument(builder, "cv")),
                        ),
                    ),
                    builder.let("materialized_code", code_value_code(builder, builder.use("materialized"))),
                    builder.let(
                        "materialized_value",
                        code_value_of(
                            builder,
                            code_none(builder, loc(builder)),
                            code_value_value(builder, builder.use("materialized")),
                        ),
                    ),
                    builder.let("element_index", builder.record(builder.entry("value", builder.int_of(0)))),
                    # every element's drop is taken before any failure leaves
                    target_builder.gather_let(builder, "__tuple_drop_failures"),
                    builder.foreach(
                        inner_field(builder, "elements"),
                        "element_type",
                        builder.sequence(
                            builder.module_builder.labeled(
                                "__tuple_drop_label",
                                builder.sequence(
                                    builder.let(
                                        "component",
                                        target_builder.unwrap_or(
                                            builder,
                                            builder.module_builder.labeled(
                                                "method",
                                                builder.sequence(
                                                    component(
                                                        builder.use("materialized_value"),
                                                        builder.field(builder.use("element_index"), "value"),
                                                        builder.use("element_type"),
                                                    )
                                                ),
                                            ),
                                            drop_failure,
                                        ),
                                    ),
                                    push(
                                        builder,
                                        builder.use("codes"),
                                        target_builder.unwrap_or(
                                            builder,
                                            builder.call(
                                                builder.module_builder.eval_drop_value(),
                                                builder.record(
                                                    builder.entry("xx", xx(builder)),
                                                    builder.entry("loc", loc(builder)),
                                                    builder.entry("cv", builder.use("component")),
                                                ),
                                            ),
                                            drop_failure,
                                        ),
                                    ),
                                ),
                            ),
                            builder.increment(builder.field(builder.use("element_index"), "value")),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(
                            builder.equal(builder.field(builder.use("__tuple_drop_failures"), "len"), builder.int_of(0))
                        ),
                        return_method(
                            builder, builder.eresult_errors(code_type(builder), builder.use("__tuple_drop_failures"))
                        ),
                    ),
                    *reversed_codes(builder, builder.use("codes")),
                    builder.let("drop_codes", builder.list_new(code_type(builder), builder.use("materialized_code"))),
                    builder.foreach(
                        builder.use("reversed_codes"),
                        "reversed_code",
                        push(builder, builder.use("drop_codes"), builder.use("reversed_code")),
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
                                        builder.entry("entries", builder.use("drop_codes")),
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
    composite_parts_implementation(builder, out, "type_composite")


def _parts_aspect_implementation(builder, out, object_name, part_types):
    """Statement: the type `object_name` implements values.atz's `parts_aspect` with the host statements `part_types`
    (binding the map `__part_types`, the part types by key)."""
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.field(builder.use("values"), "parts_aspect"),
            builder.entry(
                "part_types",
                body(
                    builder,
                    builder.let(
                        "__part_types", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))
                    ),
                    *part_types,
                    builder.return_(builder.use("__part_types")),
                ),
            ),
        )
    )


def _array_layout(builder, out):
    """An array's size and alignment (values.atz's `size_aspect`, `alignment_aspect`): its elements back to back (an
    element's size is a multiple of its alignment), aligned as one."""
    size_aspect = builder.lower(builder.field(builder.use("values"), "size_aspect"))
    align_aspect = builder.lower(builder.field(builder.use("values"), "alignment_aspect"))

    def of_element(interface, name):
        return interface_call(
            builder,
            interface,
            name,
            builder.field(
                aspect_lookup(builder, builder.use("arg"), inner_field(builder, "element"), interface), "value"
            ),
            builder.use("arg"),
        )

    out.append(
        builder.implement_interface(
            builder.use("type_array"),
            builder.field(builder.use("values"), "size_aspect"),
            builder.entry(
                "size",
                builder.module_builder.operator_mul(of_element(size_aspect, "size"), inner_field(builder, "count")),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("type_array"),
            builder.field(builder.use("values"), "alignment_aspect"),
            builder.entry("alignment", of_element(align_aspect, "alignment")),
        )
    )


def _array_parts(builder, out):
    """An array's parts (values.atz's `parts_aspect`): its elements, by index, each of the element type."""
    _parts_aspect_implementation(
        builder,
        out,
        "type_array",
        [
            builder.let("__index", builder.record(builder.entry("value", builder.int_of(0)))),
            builder.module_builder.labeled(
                "__array_parts",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.module_builder.operator_ge(
                                builder.field(builder.use("__index"), "value"), inner_field(builder, "count")
                            ),
                            builder.module_builder.return_label("__array_parts"),
                        ),
                        builder.call_method(
                            builder.use("__part_types"),
                            "put",
                            builder.tuple(
                                index_key(builder, builder.field(builder.use("__index"), "value")),
                                inner_field(builder, "element"),
                            ),
                        ),
                        builder.increment(builder.field(builder.use("__index"), "value")),
                    )
                ),
            ),
        ],
    )


def _zero_implementation(builder, out, object_name):
    """The aggregate type `object_name`'s zero (values.atz's `zero_aspect`): llvm's aggregate constant, all bits
    zero."""
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.field(builder.use("values"), "zero_aspect"),
            builder.entry(
                "zero",
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        code_none(builder, argument(builder, "loc")),
                        _llvm_value_new(builder, outer(builder), builder.string("zeroinitializer")),
                    ),
                ),
            ),
        )
    )


def _pointer_to(builder):
    """The type `ptr(outer)`: a reference to a place of the type object being defined."""
    return builder.module_builder.as_(
        construct(builder, "type_pointer", builder.entry("pointee", outer(builder))), eval_type(builder)
    )


def _place_pointer(builder, pointer_type):
    """eresult(cve): the pointer `pointer_type` to the place of the code value `arg.cv` (its code kept, nothing added):
    a place (a binding, field or element) is in memory (a composite binding's parts within its one slot); a register or
    a literal (a temporary) is the error."""
    return builder.match_of(
        _value_place(builder, _llvm_value_of(builder, argument(builder, "cv"))),
        "__address",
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
                    _llvm_value_new(builder, pointer_type, builder.use("__address")),
                ),
            ),
        ),
    )


def _reference_place(builder, return_inner):
    """The place the pointer `arg.cv` (a reference of this type) denotes, as a code value of the type `outer` in
    memory at the pointer (the pointer put in a register first, its code carried); in a method returning an eresult of
    `return_inner`."""
    return builder.sequence(
        builder.let(
            "__pointer",
            unwrap_method(
                builder,
                as_eresult(
                    builder,
                    target_builder.ssa(
                        builder,
                        xx(builder),
                        loc(builder),
                        _current_module_in(builder, return_inner),
                        argument(builder, "cv"),
                    ),
                    code_value_type(builder),
                ),
                return_inner,
            ),
        ),
        builder.return_(
            code_value_of(
                builder,
                code_value_code(builder, builder.use("__pointer")),
                _llvm_value_memory(
                    builder,
                    outer(builder),
                    _value_reference(builder, _llvm_value_of(builder, builder.use("__pointer"))),
                ),
            )
        ),
    )


def _reference_write_body(builder):
    code_type_expression = builder.module_builder.types_code()
    return body(
        builder,
        builder.let("__write_place", _reference_place(builder, code_type_expression)),
        builder.let(
            "__write_result",
            unwrap_method(
                builder,
                as_eresult(
                    builder,
                    host_call_record(
                        builder,
                        "host_set",
                        builder.entry("xx", xx(builder)),
                        builder.entry("loc", loc(builder)),
                        builder.entry("module", _current_module_in(builder, code_type_expression)),
                        builder.entry("type", outer(builder)),
                        builder.entry("self", builder.use("__write_place")),
                        builder.entry("value", argument(builder, "value")),
                    ),
                    code_value_type(builder),
                ),
                code_type_expression,
            ),
        ),
        builder.return_(
            builder.eresult_ok(code_type_expression, code_value_code(builder, builder.use("__write_result")))
        ),
    )


def _reference_implementation(builder, out, object_name):
    """The compiler's reference aspect for the type `object_name`, the pointer model: a reference of either kind to an
    `object_name` place is the pointer `ptr(object_name)` to it (`ref_type`); `is_place` whether the value has an
    address (`_value_place`); `make` is the place's address (`_place_ptr`: a temporary is the error); `read` the place
    at the pointer, as an `object_name` value in memory; `write` the store through it (the
    place's own set, `host_set`); `materialize` the pointer as it is: every place is in memory, so a reference of any
    kind is kept, passed, returned and stored as the pointer."""
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_reference(),
            builder.entry("ref_type", _pointer_to(builder)),
            builder.entry(
                "is_place",
                target_builder.method_function(
                    builder,
                    "reference_is_place",
                    ["cv"],
                    functools.partial(bool_type, builder),
                    lambda: body(
                        builder,
                        builder.return_(
                            builder.field(
                                _value_place(builder, _llvm_value_of(builder, argument(builder, "cv"))), "is_some"
                            )
                        ),
                    ),
                ),
            ),
            builder.entry(
                "make",
                target_builder.method_function(
                    builder,
                    "reference_make",
                    ["loc", "cv"],
                    functools.partial(eresult_code_value_type, builder),
                    lambda: body(builder, builder.return_(_place_pointer(builder, _pointer_to(builder)))),
                ),
            ),
            builder.entry(
                "read",
                target_builder.method_function(
                    builder,
                    "reference_read",
                    ["xx", "loc", "cv"],
                    functools.partial(eresult_code_value_type, builder),
                    lambda: body(
                        builder,
                        builder.return_(
                            ok_code_value(builder, _reference_place(builder, builder.module_builder.types_code_value()))
                        ),
                    ),
                ),
            ),
            builder.entry(
                "write",
                target_builder.method_function(
                    builder,
                    "reference_write",
                    ["xx", "loc", "cv", "value"],
                    lambda: builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code()),
                    lambda: _reference_write_body(builder),
                ),
            ),
            builder.entry("materialize", ok_code_value(builder, argument(builder, "cv"))),
        )
    )


def _struct_shape_implementations(builder, out, object_name, tail):
    """The implementations a struct-shaped type object `object_name` (`type_struct`, `type_frame`) has over its `name`
    and `fields`: the llvm type (`aspect_llvm_type`: the IR name `%<name>`, its definition registered with the module
    rendering it; its own ssa type), `aspect_struct` (name, fields and the tail expression `tail`), its binding (a slot
    holding it, `bind_implementation`) and its references (pointers to its places, `_reference_implementation`)."""
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            object_type(builder, "aspect_llvm_type"),
            builder.entry(
                "ir",
                builder.if_else(
                    builder.field(_ir_argument_module(builder), "is_some"),
                    builder.call_method(
                        builder.field(_ir_argument_module(builder), "value"), "use_struct", outer(builder)
                    ),
                    builder.concatenate(builder.string("%"), inner_field(builder, "name")),
                ),
            ),
            builder.entry("ssa", outer(builder)),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            object_type(builder, "aspect_struct"),
            builder.entry("name", inner_field(builder, "name")),
            builder.entry("fields", inner_field(builder, "fields")),
            builder.entry("tail", tail),
        )
    )
    bind_implementation(
        builder,
        out,
        object_name,
        lambda result_type: _current_module_in(builder, result_type),
        lambda code_value: construct(
            builder,
            "llvm_binding",
            builder.entry("type", _value_type_of(builder, _llvm_value_of(builder, code_value))),
            builder.entry("ptr", _value_memory(builder, _llvm_value_of(builder, code_value))),
        ),
    )
    _reference_implementation(builder, out, object_name)


def _frame_type(builder, out):
    """`type_frame{name, fields}`: a coroutine's frame type (coroutine.py `split_tail`), the struct `%<name>` (sized,
    addressed and defined like any struct: `_struct_shape_implementations`, no tail) under an identity of its own,
    marked `aspect_frame`, with the aspects of a place alone: a binding (`host_store_new`'s `slot` arm adopts the slot
    `coroutine.new(arguments)` made; any other value reaches `host_ssa`, which refuses a frame: `_frame_refuse`), a
    reference (its address, `llvm.addr_of`; a write through it converts the value to the frame type, which
    `host_operand` refuses) and `set` (the same conversion, refused). It converts from itself alone (the value kept as
    it is, for `host_operand` to refuse), to nothing, and has no field, zero, parts or parameter binding (a function
    with a frame parameter is refused at
    its definition): a frame is driven through pointers (`init`/`resume`/`destroy`/`result`), never read by value."""
    self_type(
        builder,
        out,
        "type_frame",
        builder.concatenate(builder.string("coroutine frame "), inner_field(builder, "name")),
        builder.aspect_dispatch(
            lower_use(builder, "aspect_llvm_type_id"),
            lower_use(builder, "aspect_struct_id"),
            lower_use(builder, "aspect_frame_id"),
            aspect_id(builder, "reference"),
            aspect_id(builder, "bind"),
            aspect_id(builder, "set"),
        ),
        can_cast_from_self(builder),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_frame"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_struct", "name"),
                        inner_field(builder, "name"),
                    ),
                )
            ),
        ),
    )
    out.append(builder.implement_interface(builder.use("type_frame"), object_type(builder, "aspect_frame")))
    _struct_shape_implementations(
        builder, out, "type_frame", builder.option_none(lowered_object_type(builder, "struct_tail"))
    )
    set_implementation(builder, out, "type_frame", _current_module(builder))


def _struct_parts(builder, out):
    """A named struct's parts (values.atz's `parts_i`): its fields and its tail's views by key."""

    def put_all(fields):
        return builder.foreach(
            fields,
            "__struct_field",
            builder.call_method(
                builder.use("__part_types"),
                "put",
                builder.tuple(
                    builder.call_method(builder.use("__struct_field"), "key", builder.tuple()),
                    builder.call_method(builder.use("__struct_field"), "type", builder.tuple()),
                ),
            ),
        )

    _parts_aspect_implementation(
        builder,
        out,
        "type_struct",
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


def _initializer_list_element(builder):
    """The module function `initializer_list_element`: the element type of the array type `type` initialized from a
    host list of `len` elements (`what` names the list in the panic when `type` is not an array of `len`)."""

    def context():
        return argument(builder, "context")

    def type_():
        return argument(builder, "type")

    return target_builder.module_function(
        builder,
        "initializer_list_element",
        [
            ("context", functools.partial(xx_type, builder)),
            ("type", functools.partial(eval_type, builder)),
            ("len", functools.partial(int_type, builder)),
            ("what", functools.partial(string_type, builder)),
        ],
        functools.partial(eval_type, builder),
        lambda: body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, context(), type_(), "aspect_array")),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("llvm: "),
                        argument(builder, "what"),
                        builder.string(" initializer for "),
                        type_description(builder, type_()),
                    )
                ),
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        aspect_call(builder, context(), type_(), "aspect_array", "count"), argument(builder, "len")
                    )
                ),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("llvm: "),
                        argument(builder, "what"),
                        builder.string(" initializer has "),
                        to_string(builder, argument(builder, "len")),
                        builder.string(" elements, expected "),
                        to_string(builder, aspect_call(builder, context(), type_(), "aspect_array", "count")),
                    )
                ),
            ),
            builder.return_(aspect_call(builder, context(), type_(), "aspect_array", "element")),
        ),
    )


def _global_value(builder, context, code_value):
    """The global `cv` (an empty of this global type) as its llvm_value, in the eval context `context`: the symbol from
    the type, with the code of `cv` (the module function `global_value`)."""
    return target_builder.module_function_call(
        builder,
        target_builder.module_function(
            builder,
            "global_value",
            [
                ("xx", functools.partial(xx_type, builder)),
                ("cv", functools.partial(code_value_type, builder)),
                ("inner", functools.partial(_global_inner_type, builder)),
            ],
            functools.partial(code_value_type, builder),
            functools.partial(_global_value_body, builder),
        ),
        builder.entry("xx", context),
        builder.entry("cv", code_value),
        builder.entry("inner", builder.use("inner")),
    )


def _global_inner_type(builder):
    """The data of a global type (`type_global`'s inner record)."""
    return builder.record(
        builder.entry("ref", string_type(builder)),
        builder.entry("base", eval_type(builder)),
        builder.entry("mem", bool_type(builder)),
    )


def _global_operator_argument(builder):
    """The binary operator argument `arg` of a global (its `inner`) with the global operand `base` as its llvm_value
    (`_global_value`): the argument of the operator of the global's base type (the module function
    `llvm_global_operator_argument`)."""

    def global_argument():
        method_argument = argument(builder, "arg")
        return body(
            builder,
            builder.let("inner", argument(builder, "inner")),
            builder.return_(
                builder.record(
                    builder.entry("xx", builder.field(method_argument, "xx")),
                    builder.entry("loc", builder.field(method_argument, "loc")),
                    builder.entry(
                        "base",
                        _global_value(
                            builder, builder.field(method_argument, "xx"), builder.field(method_argument, "base")
                        ),
                    ),
                    builder.entry("reference", builder.field(method_argument, "reference")),
                )
            ),
        )

    return target_builder.module_function_call(
        builder,
        target_builder.module_function(
            builder,
            "llvm_global_operator_argument",
            [
                ("arg", functools.partial(target_builder.operator_argument_type, builder)),
                ("inner", functools.partial(_global_inner_type, builder)),
            ],
            functools.partial(target_builder.operator_argument_type, builder),
            global_argument,
        ),
        builder.entry("arg", builder.use("arg")),
        builder.entry("inner", builder.use("inner")),
    )


def _global_value_body(builder):
    return body(
        builder,
        builder.return_(
            code_value_of(
                builder,
                code_value_code(builder, argument(builder, "cv")),
                builder.if_else(
                    argument(builder, "inner", "mem"),
                    _raw_memory_place(builder, argument(builder, "inner", "base"), argument(builder, "inner", "ref")),
                    _llvm_value_new(builder, argument(builder, "inner", "base"), argument(builder, "inner", "ref")),
                ),
            )
        ),
    )


# The named unsafe conversions (const functions `{value, to}`), exported beside the type factories.
CONVERSION_NAMES = [
    "pointer_cast",
    "function_to_pointer",
    "pointer_to_function",
    "address_of",
    "pointer_to_integer",
    "integer_to_pointer",
    "numeric_cast",
]
# Host functions for libraries building over coroutines (coroutine_dynamic_llvm.atz), exported under the `host_` names:
# the parts of a function type (`host_function_parts({xx, type})`), the constructor of the callable type `await`
# (`type_await.new`: over the two function types `resume` and `result`) and the boxing constructor
# `host_coroutine_box({xx, init, dependency})` (a `type_coroutine_box` over a checked `init`'s function and the
# dependency taking the frame's pointer), each a type the library lowers into bodies as a function. An entry naming
# itself is a host function of this level; another names the callable type whose `new` it is.
COROUTINE_HOST = [
    ("host_function_parts", "host_function_parts"),
    ("host_await", "type_await"),
    ("host_coroutine_box", "host_coroutine_box"),
]


def _define_extern_type(builder, statements):
    self_type(
        builder,
        statements,
        "type_extern",
        builder.concatenate(
            builder.string("extern("),
            inner_field(builder, "name"),
            builder.string(": "),
            interface_call_no_argument(builder, eval_type(builder), "desc", inner_field(builder, "base")),
            builder.string(")"),
        ),
        builder.aspect_dispatch(
            lower_use(builder, "aspect_extern_id"), aspect_id(builder, "function"), aspect_id(builder, "bind")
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
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_extern")),
                return_method(builder, bool_false(builder)),
            ),
            builder.return_(
                and_bool(
                    builder,
                    builder.equal(
                        inner_field(builder, "name"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_extern", "name"),
                    ),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "base"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_extern", "base"),
                    ),
                )
            ),
        ),
    )
    statements.append(
        builder.implement_interface(
            builder.use("type_extern"),
            object_type(builder, "aspect_extern"),
            builder.entry("name", inner_field(builder, "name")),
            builder.entry("base", inner_field(builder, "base")),
        )
    )
    statements.append(
        builder.implement_interface(
            builder.use("type_extern"),
            builder.module_builder.eval_aspect_bind(),
            builder.entry("bind", target_builder.bind_empty(builder, "binding_empty_value")),
        )
    )
    # The call of an extern function: a call of its symbol, the host boundary for borrowed arguments.
    _function_call_implementation(
        builder,
        statements,
        "type_extern",
        lowered_interface_call_no_argument(
            builder,
            "aspect_function",
            "parameters",
            aspect_of(builder, xx(builder), inner_field(builder, "base"), "aspect_function"),
        ),
        lowered_interface_call_no_argument(
            builder,
            "aspect_function",
            "return_type",
            aspect_of(builder, xx(builder), inner_field(builder, "base"), "aspect_function"),
        ),
        lowered_interface_call_no_argument(
            builder,
            "aspect_function",
            "variadic",
            aspect_of(builder, xx(builder), inner_field(builder, "base"), "aspect_function"),
        ),
        lowered_interface_call_no_argument(
            builder,
            "aspect_function",
            "throws",
            aspect_of(builder, xx(builder), inner_field(builder, "base"), "aspect_function"),
        ),
        [
            push(
                builder,
                builder.use("out"),
                _dependency_instruction(
                    builder,
                    "dependency_extern",
                    builder.entry("name", inner_field(builder, "name")),
                    builder.entry("type", inner_field(builder, "base")),
                    builder.entry("attributes", inner_field(builder, "attributes")),
                    builder.entry("meta", inner_field(builder, "meta")),
                ),
            ),
            builder.foreach(
                inner_field(builder, "libraries"),
                "library",
                push(
                    builder,
                    builder.use("out"),
                    _dependency_instruction(
                        builder, "dependency_library", builder.entry("name", builder.use("library"))
                    ),
                ),
            ),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "function"))),
            builder.let(
                "function_value",
                _llvm_value_new(
                    builder,
                    inner_field(builder, "base"),
                    builder.concatenate(builder.string("@"), inner_field(builder, "name")),
                ),
            ),
        ],
        True,
    )


def _float_literal_function(builder, statements):
    """`host_float_literal{fmt, number}`: the IR literal of the host double `number` in the float format `fmt`. A format
    without a hex layout spells it as the double it is (`float`'s rounded to a float first: LLVM reads a float constant
    as the double of a float). A hex layout's spelling (`0x<prefix>`, the value's bits as hex digits: sign, biased
    exponent, the explicit integer bit when the layout has one, fraction) is exact: the layout is wider than a double in
    exponent and fraction, so the double is scaled into [1, 2) by powers of two (exact, also for subnormals, which
    such a format holds normalized) and its fraction read off a bit at a time. The host gives no NaN payload: a NaN is
    the positive quiet NaN (what fpext makes of the host's NaN)."""
    double_type = builder.types_double()
    state = builder.use("state")
    layout = builder.use("layout")

    def double_constant(value):
        return builder.module_builder.as_(builder.number(value), double_type)

    def bit(value):
        return push(builder, builder.use("bits"), builder.int_of(value))

    def times(count, label, *statements):
        """`stmts` run `n` times (the count cell `<label>_i`)."""
        counter = builder.field(builder.use(label + "_index"), "value")
        return builder.sequence(
            builder.let(label + "_index", builder.record(builder.entry("value", builder.int_of(0)))),
            builder.module_builder.labeled(
                label,
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.module_builder.operator_ge(counter, count),
                            builder.module_builder.return_label(label),
                        ),
                        *statements,
                        builder.increment(builder.field(builder.use(label + "_index"), "value")),
                    )
                ),
            ),
        )

    def exponent_bits(value):
        """The layout's exponent field holding `value`, most significant bit first."""
        return builder.sequence(
            builder.let(
                "exponent_state",
                builder.record(builder.entry("value", value), builder.entry("power", builder.int_of(1))),
            ),
            times(
                builder.module_builder.operator_sub(builder.field(layout, "exponent"), builder.int_of(1)),
                "exponent_power",
                builder.module_builder.set(
                    builder.field(builder.use("exponent_state"), "power"),
                    builder.module_builder.operator_mul(
                        builder.field(builder.use("exponent_state"), "power"), builder.int_of(2)
                    ),
                ),
            ),
            times(
                builder.field(layout, "exponent"),
                "exponent_bit",
                builder.if_else(
                    builder.module_builder.operator_ge(
                        builder.field(builder.use("exponent_state"), "value"),
                        builder.field(builder.use("exponent_state"), "power"),
                    ),
                    builder.sequence(
                        bit(1),
                        builder.module_builder.set(
                            builder.field(builder.use("exponent_state"), "value"),
                            builder.module_builder.operator_sub(
                                builder.field(builder.use("exponent_state"), "value"),
                                builder.field(builder.use("exponent_state"), "power"),
                            ),
                        ),
                    ),
                    bit(0),
                ),
                builder.module_builder.set(
                    builder.field(builder.use("exponent_state"), "power"),
                    builder.module_builder.operator_div(
                        builder.field(builder.use("exponent_state"), "power"), builder.int_of(2)
                    ),
                ),
            ),
        )

    def special(fraction_first):
        """All-ones exponent (infinity, NaN): the integer bit set, the fraction's first bit `fraction_first`."""
        return builder.sequence(
            times(builder.field(layout, "exponent"), "special_exponent", bit(1)),
            builder.if_only(builder.field(layout, "explicit"), bit(1)),
            bit(fraction_first),
            times(
                builder.module_builder.operator_sub(builder.field(layout, "fraction"), builder.int_of(1)),
                "special_fraction",
                bit(0),
            ),
        )

    def zero():
        return builder.sequence(
            times(builder.field(layout, "exponent"), "zero_exponent", bit(0)),
            builder.if_only(builder.field(layout, "explicit"), bit(0)),
            times(builder.field(layout, "fraction"), "zero_fraction", bit(0)),
        )

    scale = []
    # Down into [1, 2) from above, then up from below: the greedy steps reach any finite double (2^-1074 .. 2^1024).
    for power in [512, 256, 128, 64, 32, 16, 8, 4, 2, 1]:
        scale.append(
            builder.if_only(
                builder.module_builder.operator_ge(builder.field(state, "magnitude"), double_constant(float(2**power))),
                builder.sequence(
                    builder.module_builder.set(
                        builder.field(state, "magnitude"),
                        builder.module_builder.operator_div(
                            builder.field(state, "magnitude"), double_constant(float(2**power))
                        ),
                    ),
                    builder.module_builder.set(
                        builder.field(state, "exponent"),
                        builder.module_builder.operator_add(builder.field(state, "exponent"), builder.int_of(power)),
                    ),
                ),
            )
        )
    for power in [512, 512, 256, 128, 64, 32, 16, 8, 4, 2, 1]:
        scale.append(
            builder.if_only(
                builder.module_builder.operator_lt(
                    builder.module_builder.operator_mul(
                        builder.field(state, "magnitude"), double_constant(float(2**power))
                    ),
                    double_constant(2.0),
                ),
                builder.sequence(
                    builder.module_builder.set(
                        builder.field(state, "magnitude"),
                        builder.module_builder.operator_mul(
                            builder.field(state, "magnitude"), double_constant(float(2**power))
                        ),
                    ),
                    builder.module_builder.set(
                        builder.field(state, "exponent"),
                        builder.module_builder.operator_sub(builder.field(state, "exponent"), builder.int_of(power)),
                    ),
                ),
            )
        )
    finite = builder.sequence(
        builder.let(
            "state",
            builder.record(
                builder.entry(
                    "magnitude",
                    builder.if_else(
                        builder.use("negative"),
                        builder.module_builder.operator_neg(argument(builder, "number")),
                        argument(builder, "number"),
                    ),
                ),
                builder.entry("exponent", builder.int_of(0)),
                builder.entry("fraction", double_constant(0.0)),
            ),
        ),
        *scale,
        builder.module_builder.set(
            builder.field(state, "fraction"),
            builder.module_builder.operator_sub(builder.field(state, "magnitude"), double_constant(1.0)),
        ),
        # the bias: 2^(exponent - 1) - 1
        builder.let("bias", builder.record(builder.entry("value", builder.int_of(1)))),
        times(
            builder.module_builder.operator_sub(builder.field(layout, "exponent"), builder.int_of(1)),
            "bias_power",
            builder.module_builder.set(
                builder.field(builder.use("bias"), "value"),
                builder.module_builder.operator_mul(builder.field(builder.use("bias"), "value"), builder.int_of(2)),
            ),
        ),
        exponent_bits(
            builder.module_builder.operator_add(
                builder.field(state, "exponent"),
                builder.module_builder.operator_sub(builder.field(builder.use("bias"), "value"), builder.int_of(1)),
            )
        ),
        builder.if_only(builder.field(layout, "explicit"), bit(1)),
        times(
            builder.field(layout, "fraction"),
            "fraction_bit",
            builder.module_builder.set(
                builder.field(state, "fraction"),
                builder.module_builder.operator_mul(builder.field(state, "fraction"), double_constant(2.0)),
            ),
            builder.if_else(
                builder.module_builder.operator_ge(builder.field(state, "fraction"), double_constant(1.0)),
                builder.sequence(
                    bit(1),
                    builder.module_builder.set(
                        builder.field(state, "fraction"),
                        builder.module_builder.operator_sub(builder.field(state, "fraction"), double_constant(1.0)),
                    ),
                ),
                bit(0),
            ),
        ),
    )
    hexed = builder.sequence(
        builder.let(
            "hex_digits",
            builder.map_new(
                string_type(builder),
                string_type(builder),
                *[builder.entry(str(i), builder.string("%X" % i)) for i in range(16)],
            ),
        ),
        builder.let("digits", builder.list_new(string_type(builder))),
        builder.let(
            "nibble",
            builder.record(builder.entry("value", builder.int_of(0)), builder.entry("count", builder.int_of(0))),
        ),
        builder.foreach(
            builder.use("bits"),
            "bit",
            builder.sequence(
                builder.module_builder.set(
                    builder.field(builder.use("nibble"), "value"),
                    builder.module_builder.operator_add(
                        builder.module_builder.operator_mul(
                            builder.field(builder.use("nibble"), "value"), builder.int_of(2)
                        ),
                        builder.use("bit"),
                    ),
                ),
                builder.increment(builder.field(builder.use("nibble"), "count")),
                builder.if_only(
                    builder.equal(builder.field(builder.use("nibble"), "count"), builder.int_of(4)),
                    builder.sequence(
                        push(
                            builder,
                            builder.use("digits"),
                            builder.call_method(
                                builder.use("hex_digits"),
                                "get",
                                to_string(builder, builder.field(builder.use("nibble"), "value")),
                            ),
                        ),
                        builder.module_builder.set(builder.field(builder.use("nibble"), "value"), builder.int_of(0)),
                        builder.module_builder.set(builder.field(builder.use("nibble"), "count"), builder.int_of(0)),
                    ),
                ),
            ),
        ),
        return_method(
            builder,
            builder.concatenate(
                builder.string("0x"), builder.field(layout, "prefix"), builder.join(builder.use("digits"), "")
            ),
        ),
    )
    _function_definition(
        builder,
        statements,
        "host_float_literal",
        builder.record(builder.entry("fmt", _format_type(builder)), builder.entry("number", double_type)),
        string_type(builder),
    )
    function_implementation(
        builder,
        statements,
        "host_float_literal",
        body(
            builder,
            builder.match_of(
                argument(builder, "fmt", "hex"),
                "layout",
                None,
                builder.entry(
                    "none",
                    return_method(
                        builder,
                        builder.if_else(
                            builder.equal(argument(builder, "fmt", "bits"), number(builder, 64)),
                            to_string(builder, argument(builder, "number")),
                            to_string(
                                builder,
                                builder.module_builder.as_(
                                    builder.call_method(argument(builder, "number"), "to_float", builder.types_float()),
                                    double_type,
                                ),
                            ),
                        ),
                    ),
                ),
                builder.entry(
                    "some",
                    builder.sequence(
                        builder.let("bits", builder.list_new(int_type(builder))),
                        # The sign: -0 is told from 0 by the infinity it divides one into; a NaN is positive.
                        builder.let(
                            "nan", builder.not_(builder.equal(argument(builder, "number"), argument(builder, "number")))
                        ),
                        builder.let(
                            "negative",
                            and_bool(
                                builder,
                                builder.not_(builder.use("nan")),
                                or_bool(
                                    builder,
                                    builder.module_builder.operator_lt(
                                        argument(builder, "number"), double_constant(0.0)
                                    ),
                                    and_bool(
                                        builder,
                                        builder.equal(argument(builder, "number"), double_constant(0.0)),
                                        builder.module_builder.operator_lt(
                                            builder.module_builder.operator_div(
                                                double_constant(1.0), argument(builder, "number")
                                            ),
                                            double_constant(0.0),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        builder.if_else(builder.use("negative"), bit(1), bit(0)),
                        builder.if_else(
                            builder.use("nan"),
                            special(1),
                            builder.if_else(
                                builder.equal(argument(builder, "number"), double_constant(0.0)),
                                zero(),
                                builder.if_else(
                                    or_bool(
                                        builder,
                                        builder.equal(
                                            argument(builder, "number"),
                                            builder.module_builder.operator_div(
                                                double_constant(1.0), double_constant(0.0)
                                            ),
                                        ),
                                        builder.equal(
                                            argument(builder, "number"),
                                            builder.module_builder.operator_div(
                                                double_constant(-1.0), double_constant(0.0)
                                            ),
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


def _llvm_string_function(builder, statements):
    """`host_llvm_string`: the string `arg` as an LLVM string literal (quoted; `"`, `\\` and the bytes outside printable
    ASCII as `\\XX` escapes)."""
    entries = []
    for byte in range(256):
        text = "\\%02X" % byte if byte < 32 or byte >= 127 or byte in (ord('"'), ord("\\")) else ""
        entries.append(builder.entry(str(byte), builder.string(text)))
    _function_definition(builder, statements, "host_llvm_string", string_type(builder), string_type(builder))
    function_implementation(
        builder,
        statements,
        "host_llvm_string",
        body(
            builder,
            builder.let("table", builder.map_new(string_type(builder), string_type(builder), *entries)),
            builder.let("out", builder.list_new(builder.module_builder.types_byte())),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "byte",
                builder.sequence(
                    builder.let(
                        "escape",
                        builder.call_method(
                            builder.use("table"),
                            "get",
                            to_string(
                                builder,
                                builder.module_builder.operator_and(
                                    builder.module_builder.as_(builder.use("byte"), int_type(builder)),
                                    number(builder, 255),
                                ),
                            ),
                        ),
                    ),
                    builder.if_else(
                        builder.equal(builder.use("escape"), builder.string("")),
                        push(builder, builder.use("out"), builder.use("byte")),
                        builder.foreach(
                            builder.call(builder.module_builder.eval_str_utf8(), builder.use("escape")),
                            "escape_byte",
                            push(builder, builder.use("out"), builder.use("escape_byte")),
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.concatenate(
                    builder.string('"'),
                    builder.match_of(
                        builder.call(builder.eval_builtin("str_from_utf8"), builder.use("out")),
                        "__string",
                        None,
                        builder.entry("some", builder.use("__string")),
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


def _define_asm_type(builder, statements):
    """The type of an inline asm callable (`asm_function`): its call is the `asm` instruction (`asm sideeffect "<text>",
    "<constraints>"`) taking `base`'s parameters. Each `asm_function` mints its own type (identified by `id`).
    `indirect` are the parameter indices bound to indirect (`*m`) constraints; `base` and `indirect` are checked at the
    call, where the declaration has a context."""
    base = inner_field(builder, "base")
    self_type(
        builder,
        statements,
        "type_asm",
        builder.concatenate(
            builder.string("asm("),
            inner_field(builder, "text"),
            builder.string(": "),
            interface_call_no_argument(builder, eval_type(builder), "desc", base),
            builder.string(")"),
        ),
        builder.aspect_dispatch(
            lower_use(builder, "aspect_asm_id"), aspect_id(builder, "function"), aspect_id(builder, "bind")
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_asm"),
                    builder.equal(
                        inner_field(builder, "id"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_asm", "id"),
                    ),
                )
            ),
        ),
    )
    statements.append(
        builder.implement_interface(
            builder.use("type_asm"), object_type(builder, "aspect_asm"), builder.entry("id", inner_field(builder, "id"))
        )
    )
    statements.append(
        builder.implement_interface(
            builder.use("type_asm"),
            builder.module_builder.eval_aspect_bind(),
            builder.entry("bind", target_builder.bind_empty(builder, "binding_empty_value")),
        )
    )
    checks = [
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), base, "aspect_function")),
            return_method(
                builder,
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("llvm asm type must be a function type, not "), type_description(builder, base)
                    ),
                ),
            ),
        ),
        builder.if_only(
            aspect_call(builder, xx(builder), base, "aspect_function", "variadic"),
            return_method(builder, error_code_value(builder, loc(builder), "llvm asm type must not be variadic")),
        ),
        builder.if_only(
            builder.field(aspect_call(builder, xx(builder), base, "aspect_function", "throws"), "is_some"),
            return_method(builder, error_code_value(builder, loc(builder), "llvm asm type must not throw")),
        ),
        builder.let("asm_parameter_types", builder.map_new(string_type(builder), eval_type(builder))),
        count_let(builder, "asm_parameter_count"),
        builder.foreach(
            aspect_call(builder, xx(builder), base, "aspect_function", "parameters"),
            "asm_parameter",
            builder.sequence(
                builder.call_method(
                    builder.use("asm_parameter_types"),
                    "put",
                    builder.tuple(
                        to_string(builder, builder.field(builder.use("asm_parameter_count"), "value")),
                        builder.use("asm_parameter"),
                    ),
                ),
                builder.increment(builder.field(builder.use("asm_parameter_count"), "value")),
            ),
        ),
        builder.foreach(
            inner_field(builder, "indirect"),
            "asm_indirect_index",
            builder.sequence(
                builder.if_only(
                    or_bool(
                        builder,
                        builder.module_builder.operator_lt(builder.use("asm_indirect_index"), number(builder, 0)),
                        builder.module_builder.operator_ge(
                            builder.use("asm_indirect_index"),
                            builder.field(builder.use("asm_parameter_count"), "value"),
                        ),
                    ),
                    return_method(
                        builder,
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("llvm asm indirect operand "),
                                to_string(builder, builder.use("asm_indirect_index")),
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
                                builder.use("asm_parameter_types"),
                                "get",
                                to_string(builder, builder.use("asm_indirect_index")),
                            ),
                            "aspect_pointer",
                        )
                    ),
                    return_method(
                        builder,
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("llvm asm indirect operand "),
                                to_string(builder, builder.use("asm_indirect_index")),
                                builder.string(" must be a pointer parameter, not "),
                                type_description(
                                    builder,
                                    builder.call_method(
                                        builder.use("asm_parameter_types"),
                                        "get",
                                        to_string(builder, builder.use("asm_indirect_index")),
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
    return_type = lowered_interface_call_no_argument(
        builder, "aspect_function", "return_type", aspect_of(builder, xx(builder), base, "aspect_function")
    )
    _function_call_implementation(
        builder,
        statements,
        "type_asm",
        lowered_interface_call_no_argument(
            builder, "aspect_function", "parameters", aspect_of(builder, xx(builder), base, "aspect_function")
        ),
        return_type,
        bool_false(builder),
        builder.option_none(eval_type(builder)),
        checks
        + [
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "function"))),
            builder.let(
                "asm_callee",
                builder.concatenate(
                    builder.string("asm sideeffect "),
                    host_call(builder, "host_llvm_string", inner_field(builder, "text")),
                    builder.string(", "),
                    host_call(builder, "host_llvm_string", inner_field(builder, "constraints")),
                ),
            ),
        ],
        True,
        call_instruction=lambda result: _instruction(
            builder,
            loc(builder),
            "asm",
            builder.entry("result", result),
            builder.entry("return_type", return_type),
            builder.entry("callee", builder.use("asm_callee")),
            builder.entry("arguments", builder.use("args")),
            builder.entry("indirect", inner_field(builder, "indirect")),
        ),
    )


# The atomic callables (`atomic_function`): their kinds, the read-modify-write operations and the memory orderings.
ATOMIC_KINDS = ["load", "store", "rmw", "cmpxchg", "fence"]
ATOMIC_RMW_OPERATIONS = ["add", "sub", "xchg", "and", "or", "xor"]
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


def _define_atomic_type(builder, statements):
    """The type of an atomic callable (`atomic_function`): its call is one atomic instruction over `base`'s parameters,
    by `kind`: `load` `(ptr) -> T`, `store` `(ptr, T) -> void`, `rmw` `(ptr, T) -> T` (the old value; `op` one of
    `ATOMIC_RMW_OPERATIONS`), `cmpxchg` `(ptr, T, T) -> T` (the old value: the exchange happened when it equals the
    compared one; `failure` the ordering of a failed exchange) and `fence` `() -> void`. `T` is an integer of 8 bits or
    more (what the hardware accesses atomically), `ordering` one of `ATOMIC_ORDERINGS`. Each `atomic_function` mints its
    own type (identified by `id`); the kind, the operation, the orderings and `base` are checked at the call, where the
    declaration has a context. Like an extern's, the call is a host boundary for borrowed arguments."""
    base = inner_field(builder, "base")

    def is_one_of(value, names):
        return functools.reduce(
            lambda condition, name: or_bool(builder, condition, builder.equal(value, builder.string(name))),
            names,
            builder.boolean(False),
        )

    def is_one_of_numbers(value, numbers):
        return functools.reduce(
            lambda condition, value_number: or_bool(
                builder, condition, builder.equal(value, number(builder, value_number))
            ),
            numbers,
            builder.boolean(False),
        )

    def fail(message):
        return return_method(builder, error_code_value(builder, loc(builder), message))

    def kind_is(kind):
        return builder.equal(inner_field(builder, "kind"), builder.string(kind))

    parameters = lowered_interface_call_no_argument(
        builder, "aspect_function", "parameters", aspect_of(builder, xx(builder), base, "aspect_function")
    )
    return_type = lowered_interface_call_no_argument(
        builder, "aspect_function", "return_type", aspect_of(builder, xx(builder), base, "aspect_function")
    )

    def parameter_at(i):
        return builder.call_method(builder.use("atomic_parameters"), "get", builder.int_of(i))

    def shape(kind, count, value_at, returns_void):
        """Statements checking the parameters of `kind`: `count` of them, the first a pointer, the value type `T`
        (parameter `value_at`, or the result when None) an integer of 8 bits or more, the result `T` or void."""
        out = [
            builder.if_only(
                builder.not_(
                    builder.equal(builder.field(builder.use("atomic_parameters"), "len"), builder.int_of(count))
                ),
                fail("llvm atomic_function " + kind + " takes " + str(count) + " parameter(s)"),
            )
        ]
        if count > 0:
            out.append(
                builder.if_only(
                    builder.not_(has_aspect(builder, xx(builder), parameter_at(0), "aspect_pointer")),
                    fail("llvm atomic_function " + kind + ": parameter 0 is a pointer"),
                )
            )
        if value_at is None and returns_void:
            out.append(
                builder.if_only(
                    builder.not_(has_aspect(builder, xx(builder), return_type, "aspect_void")),
                    fail("llvm atomic_function " + kind + " yields void"),
                )
            )
            return out
        out.append(builder.let("atomic_value", return_type if value_at is None else parameter_at(value_at)))
        value_type = builder.use("atomic_value")
        out.append(
            builder.module_builder.set(
                builder.field(builder.use("atomic_value_type"), "value"),
                builder.option_some(eval_type(builder), value_type),
            )
        )
        out.append(
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), value_type, "aspect_integer")),
                fail("llvm atomic_function " + kind + ": the value type must be an integer"),
            )
        )
        out.append(builder.let("atomic_bits", aspect_call(builder, xx(builder), value_type, "aspect_integer", "bits")))
        out.append(
            builder.if_only(
                builder.not_(is_one_of_numbers(builder.use("atomic_bits"), ATOMIC_BITS)),
                fail("llvm atomic_function " + kind + ": the value type must be an integer of 8, 16, 32 or 64 bits"),
            )
        )
        if value_at is not None:
            for i in range(value_at + 1, count):
                out.append(
                    builder.if_only(
                        builder.not_(is_equal(builder, xx(builder), value_type, parameter_at(i))),
                        fail("llvm atomic_function " + kind + ": the value parameters are one type"),
                    )
                )
            if returns_void:
                out.append(
                    builder.if_only(
                        builder.not_(has_aspect(builder, xx(builder), return_type, "aspect_void")),
                        fail("llvm atomic_function " + kind + " yields void"),
                    )
                )
            else:
                out.append(
                    builder.if_only(
                        builder.not_(is_equal(builder, xx(builder), value_type, return_type)),
                        fail("llvm atomic_function " + kind + " yields the value type"),
                    )
                )
        return out

    checks = [
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), base, "aspect_function")),
            return_method(
                builder,
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("llvm atomic_function type must be a function type, not "),
                        type_description(builder, base),
                    ),
                ),
            ),
        ),
        builder.if_only(
            aspect_call(builder, xx(builder), base, "aspect_function", "variadic"),
            fail("llvm atomic_function type must not be varargs"),
        ),
        builder.if_only(
            builder.field(aspect_call(builder, xx(builder), base, "aspect_function", "throws"), "is_some"),
            fail("llvm atomic_function type must not throw"),
        ),
        builder.if_only(
            builder.not_(is_one_of(inner_field(builder, "kind"), ATOMIC_KINDS)),
            fail("llvm atomic_function kind must be one of " + ", ".join(ATOMIC_KINDS)),
        ),
        # the orderings each kind admits (a load never releases, a store never acquires, a fence orders both ways)
        builder.module_builder.if_of(
            [
                (
                    kind_is(kind),
                    builder.if_only(
                        builder.not_(is_one_of(inner_field(builder, "ordering"), orderings)),
                        fail("llvm atomic_function " + kind + " ordering must be one of " + ", ".join(orderings)),
                    ),
                )
                for kind, orderings in ATOMIC_KIND_ORDERINGS.items()
            ],
            builder.sequence(),
        ),
        builder.if_only(
            builder.not_(
                builder.if_else(
                    kind_is("rmw"),
                    is_one_of(inner_field(builder, "op"), ATOMIC_RMW_OPERATIONS),
                    builder.equal(inner_field(builder, "op"), builder.string("")),
                )
            ),
            fail(
                "llvm atomic_function op is one of " + ", ".join(ATOMIC_RMW_OPERATIONS) + " for rmw and empty otherwise"
            ),
        ),
        builder.if_only(
            builder.not_(
                builder.if_else(
                    kind_is("cmpxchg"),
                    is_one_of(inner_field(builder, "failure"), ATOMIC_FAILURE_ORDERINGS),
                    builder.equal(inner_field(builder, "failure"), builder.string("")),
                )
            ),
            fail(
                "llvm atomic_function failure is one of "
                + ", ".join(ATOMIC_FAILURE_ORDERINGS)
                + " for cmpxchg (no release: a failed exchange writes nothing) and empty otherwise"
            ),
        ),
        builder.let("atomic_parameters", parameters),
        builder.let(
            "atomic_value_type", builder.record(builder.entry("value", builder.option_none(eval_type(builder))))
        ),
        builder.module_builder.if_of(
            [
                (kind_is("load"), builder.sequence(*shape("load", 1, None, False))),
                (kind_is("store"), builder.sequence(*shape("store", 2, 1, True))),
                (kind_is("rmw"), builder.sequence(*shape("rmw", 2, 1, False))),
                (kind_is("cmpxchg"), builder.sequence(*shape("cmpxchg", 3, 1, False))),
            ],
            builder.sequence(*shape("fence", 0, None, True)),
        ),
        builder.let(
            "atomic_alignment",
            builder.match_of(
                builder.field(builder.use("atomic_value_type"), "value"),
                "value_type",
                None,
                builder.entry(
                    "some",
                    builder.module_builder.operator_div(
                        aspect_call(builder, xx(builder), builder.use("value_type"), "aspect_integer", "bits"),
                        number(builder, 8),
                    ),
                ),
                builder.entry("none", number(builder, 0)),
            ),
        ),
        append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "function"))),
    ]

    def argument_at(i):
        return builder.call_method(builder.use("args"), "get", builder.int_of(i))

    def call_instruction(result):
        return builder.module_builder.if_of(
            [
                (
                    kind_is("load"),
                    _instruction(
                        builder,
                        loc(builder),
                        "atomic_load",
                        builder.entry("result", builder.field(result, "value")),
                        builder.entry("ptr", _value_reference(builder, argument_at(0))),
                        builder.entry("ordering", inner_field(builder, "ordering")),
                        builder.entry("align", builder.use("atomic_alignment")),
                    ),
                ),
                (
                    kind_is("store"),
                    _instruction(
                        builder,
                        loc(builder),
                        "atomic_store",
                        builder.entry("value", argument_at(1)),
                        builder.entry("ptr", _value_reference(builder, argument_at(0))),
                        builder.entry("ordering", inner_field(builder, "ordering")),
                        builder.entry("align", builder.use("atomic_alignment")),
                    ),
                ),
                (
                    kind_is("rmw"),
                    _instruction(
                        builder,
                        loc(builder),
                        "atomicrmw",
                        builder.entry("result", builder.field(result, "value")),
                        builder.entry("op", inner_field(builder, "op")),
                        builder.entry("ptr", _value_reference(builder, argument_at(0))),
                        builder.entry("value", argument_at(1)),
                        builder.entry("ordering", inner_field(builder, "ordering")),
                        builder.entry("align", builder.use("atomic_alignment")),
                    ),
                ),
                (
                    kind_is("cmpxchg"),
                    _instruction(
                        builder,
                        loc(builder),
                        "cmpxchg",
                        builder.entry("result", builder.field(result, "value")),
                        builder.entry("aggregate", _fresh(builder, builder.use("call_module"))),
                        builder.entry("ptr", _value_reference(builder, argument_at(0))),
                        builder.entry("compare", argument_at(1)),
                        builder.entry("new", argument_at(2)),
                        builder.entry("success", inner_field(builder, "ordering")),
                        builder.entry("failure", inner_field(builder, "failure")),
                        builder.entry("align", builder.use("atomic_alignment")),
                    ),
                ),
            ],
            _instruction(builder, loc(builder), "fence", builder.entry("ordering", inner_field(builder, "ordering"))),
        )

    self_type(
        builder,
        statements,
        "type_atomic",
        builder.concatenate(
            builder.string("atomic "),
            inner_field(builder, "kind"),
            builder.string(" "),
            inner_field(builder, "op"),
            builder.string(" "),
            inner_field(builder, "ordering"),
        ),
        builder.aspect_dispatch(
            lower_use(builder, "aspect_atomic_id"), aspect_id(builder, "function"), aspect_id(builder, "bind")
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
            builder.return_(error_code_value(builder, loc(builder), "llvm atomic callable cannot be cast")),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_atomic"),
                    builder.equal(
                        inner_field(builder, "id"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_atomic", "id"),
                    ),
                )
            ),
        ),
    )
    statements.append(
        builder.implement_interface(
            builder.use("type_atomic"),
            object_type(builder, "aspect_atomic"),
            builder.entry("id", inner_field(builder, "id")),
        )
    )
    statements.append(
        builder.implement_interface(
            builder.use("type_atomic"),
            builder.module_builder.eval_aspect_bind(),
            builder.entry("bind", target_builder.bind_empty(builder, "binding_empty_value")),
        )
    )
    _function_call_implementation(
        builder,
        statements,
        "type_atomic",
        parameters,
        return_type,
        bool_false(builder),
        builder.option_none(eval_type(builder)),
        checks,
        True,
        call_instruction=call_instruction,
    )


def _llvm_module_metadata_method(builder):
    # `meta(m)`: the metadata item `m` added to the builder's list: a dependency once (by its key: an extern's name,
    # a library's), an `other` as given (the render forwards each gathered builder's list into the module's once, so
    # an item added once appears once; an extern's own metadata is the render's, derived from its dependency).
    return builder.method_implementation(
        builder.use("llvm_module"),
        "meta",
        object_type(builder, "metadata"),
        builder.option_type_none(),
        builder.module_builder.option_none_type(),
        builder.stage(
            builder.match_of(
                builder.call_method(builder.use("arg"), "kind", builder.tuple()),
                "item",
                None,
                builder.entry(
                    "dependency",
                    builder.sequence(
                        builder.let(
                            "key",
                            builder.match_of(
                                builder.call_method(
                                    builder.field(builder.use("item"), "dependency"), "kind", builder.tuple()
                                ),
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
                                            exception.abi_of(
                                                builder,
                                                inner_field(builder, "xx", "value"),
                                                parameter_field(builder, "type"),
                                            ),
                                        ),
                                        builder.string("("),
                                        builder.call_method(
                                            outer(builder), "parameters_ir", parameter_field(builder, "type")
                                        ),
                                        builder.string(")"),
                                        parameter_field(builder, "attributes"),
                                    ),
                                ),
                                builder.entry(
                                    "library",
                                    builder.concatenate(builder.string("lib "), parameter_field(builder, "name")),
                                ),
                            ),
                        ),
                        builder.let("duplicate", builder.record(builder.entry("value", builder.int_of(0)))),
                        builder.foreach(
                            inner_field(builder, "dependency_keys"),
                            "dependency_key",
                            builder.if_only(
                                builder.equal(builder.use("dependency_key"), builder.use("key")),
                                builder.module_builder.set(
                                    builder.field(builder.use("duplicate"), "value"), number(builder, 1)
                                ),
                            ),
                        ),
                        builder.if_only(
                            builder.equal(builder.field(builder.use("duplicate"), "value"), number(builder, 0)),
                            builder.sequence(
                                push(builder, inner_field(builder, "dependency_keys"), builder.use("key")),
                                push(builder, inner_field(builder, "meta"), builder.use("arg")),
                            ),
                        ),
                    ),
                ),
                builder.entry("other", push(builder, inner_field(builder, "meta"), builder.use("arg"))),
            )
        ),
    )


def _llvm_module_render(builder, statements):
    # `unit_needs.gather`: the needs closure (target_builder.needs_gather); a dependency used but never implemented
    # fails it.
    target_builder.needs_gather(builder, statements, "unit_needs", "compiled_function", "llvm")
    # `render`: the application assembled from this module's units and everything they need, rendered once: the
    # architecture's data layout, the structs (declared in dependency order as the types render), the
    # externs and libraries, the globals and constants (each symbol once), every unit as a function under its own debug
    # subprogram, then the debug nodes. Its errors are the gather's.
    method(
        builder,
        statements,
        "llvm_module",
        "render",
        builder.tuple(),
        builder.call(builder.module_builder.types_eresult(), render_type(builder, object_type(builder, "metadata"))),
        body(
            builder,
            *target_builder.render_gather(
                builder,
                "unit_needs",
                "compiled_function",
                render_type(builder, lowered_object_type(builder, "metadata")),
            ),
            # the other builders' items, merged into this module's: structs through `use_struct` (declaring the
            # nested ones first), globals and constants by symbol, externs and libraries by key
            builder.let("gathered_globals", builder.list_new(lowered_object_type(builder, "global_definition"))),
            builder.let("gathered_constants", builder.list_new(lowered_object_type(builder, "global_definition"))),
            builder.let("global_names", builder.list_new(string_type(builder))),
            builder.foreach(
                builder.use("needs_met"),
                "gathered",
                builder.sequence(
                    builder.foreach(
                        builder.call_method(builder.use("gathered"), "structs", builder.tuple()),
                        "struct_type",
                        builder.call_method(outer(builder), "use_struct", builder.use("struct_type")),
                    ),
                    *[
                        builder.foreach(
                            builder.call_method(builder.use("gathered"), part, builder.tuple()),
                            "global_item",
                            builder.sequence(
                                builder.let(
                                    "global_name",
                                    builder.call_method(builder.use("global_item"), "name", builder.tuple()),
                                ),
                                builder.let("duplicate", builder.record(builder.entry("value", bool_false(builder)))),
                                builder.foreach(
                                    builder.use("global_names"),
                                    "seen_name",
                                    builder.if_only(
                                        builder.equal(builder.use("seen_name"), builder.use("global_name")),
                                        builder.module_builder.set(
                                            builder.field(builder.use("duplicate"), "value"), builder.boolean(True)
                                        ),
                                    ),
                                ),
                                builder.if_only(
                                    builder.not_(builder.field(builder.use("duplicate"), "value")),
                                    builder.sequence(
                                        push(builder, builder.use("global_names"), builder.use("global_name")),
                                        push(builder, builder.use(dest), builder.use("global_item")),
                                    ),
                                ),
                            ),
                        )
                        for part, dest in [("globals", "gathered_globals"), ("constants", "gathered_constants")]
                    ],
                    builder.if_only(
                        builder.not_(
                            builder.equal(
                                builder.call_method(builder.use("gathered"), "id", builder.tuple()),
                                inner_field(builder, "id"),
                            )
                        ),
                        builder.foreach(
                            builder.call_method(builder.use("gathered"), "meta", builder.tuple()),
                            "metadata_item",
                            builder.call_method(outer(builder), "meta", builder.use("metadata_item")),
                        ),
                    ),
                ),
            ),
            # the functions: each unit's lines under its own subprogram, every line with a location given the
            # `, !dbg !N` of that location's frame (the debug nodes are numbered here)
            builder.let("function_texts", builder.list_new(string_type(builder))),
            builder.foreach(
                builder.use("units"),
                "unit",
                builder.sequence(
                    builder.let(
                        "subprogram",
                        builder.call_method(
                            outer(builder),
                            "debug_subprogram",
                            builder.record(
                                builder.entry(
                                    "name", builder.call_method(builder.use("unit"), "name", builder.tuple())
                                ),
                                builder.entry("loc", builder.call_method(builder.use("unit"), "loc", builder.tuple())),
                            ),
                        ),
                    ),
                    builder.module_builder.set(inner_field(builder, "subprogram"), builder.use("subprogram")),
                    builder.let("lines", builder.list_new(string_type(builder))),
                    builder.let("locs", builder.call_method(builder.use("unit"), "locs", builder.tuple())),
                    builder.let("runs", builder.call_method(builder.use("unit"), "runs", builder.tuple())),
                    # the runs walked (`_rendered_lets`): `k` lines left in the current run, `sfx` its suffix
                    builder.let(
                        "run_walk",
                        builder.record(
                            builder.entry("run_index", builder.int_of(0)),
                            builder.entry("location_index", builder.int_of(0)),
                            builder.entry("left", builder.int_of(0)),
                            builder.entry("suffix", builder.string_constant("")),
                        ),
                    ),
                    builder.foreach(
                        builder.call_method(builder.use("unit"), "lines", builder.tuple()),
                        "line",
                        builder.sequence(
                            builder.if_only(
                                builder.equal(builder.field(builder.use("run_walk"), "left"), builder.int_of(0)),
                                builder.sequence(
                                    builder.let(
                                        "run",
                                        builder.call_method(
                                            builder.use("runs"),
                                            "get",
                                            builder.field(builder.use("run_walk"), "run_index"),
                                        ),
                                    ),
                                    builder.increment(builder.field(builder.use("run_walk"), "run_index")),
                                    builder.if_else(
                                        builder.module_builder.operator_gt(builder.use("run"), builder.int_of(0)),
                                        builder.sequence(
                                            builder.module_builder.set(
                                                builder.field(builder.use("run_walk"), "left"), builder.use("run")
                                            ),
                                            builder.module_builder.set(
                                                builder.field(builder.use("run_walk"), "suffix"),
                                                builder.call_method(
                                                    outer(builder),
                                                    "debug_suffix",
                                                    builder.option_some(
                                                        loc_type(builder),
                                                        builder.call_method(
                                                            builder.use("locs"),
                                                            "get",
                                                            builder.field(builder.use("run_walk"), "location_index"),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                            builder.increment(builder.field(builder.use("run_walk"), "location_index")),
                                        ),
                                        builder.sequence(
                                            builder.module_builder.set(
                                                builder.field(builder.use("run_walk"), "left"),
                                                builder.module_builder.operator_sub(
                                                    builder.int_of(0), builder.use("run")
                                                ),
                                            ),
                                            builder.module_builder.set(
                                                builder.field(builder.use("run_walk"), "suffix"),
                                                builder.string_constant(""),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            push(
                                builder,
                                builder.use("lines"),
                                builder.concatenate(
                                    builder.use("line"), builder.field(builder.use("run_walk"), "suffix")
                                ),
                            ),
                            builder.module_builder.set(
                                builder.field(builder.use("run_walk"), "left"),
                                builder.module_builder.operator_sub(
                                    builder.field(builder.use("run_walk"), "left"), builder.int_of(1)
                                ),
                            ),
                        ),
                    ),
                    push(
                        builder,
                        builder.use("function_texts"),
                        builder.concatenate(
                            builder.call_method(builder.use("unit"), "head", builder.tuple()),
                            builder.string(" !dbg !"),
                            to_string(builder, builder.use("subprogram")),
                            builder.string(" {\n"),
                            builder.join(builder.use("lines"), "\n"),
                            builder.string("\n}"),
                        ),
                    ),
                ),
            ),
            builder.let("out", builder.list_new(string_type(builder))),
            builder.let("libraries", builder.list_new(string_type(builder))),
            # the render's metadata: the module's items (each dependency once, by key), and after an extern's
            # dependency the extern's own `other` metadata (an architecture extension's import), once with it
            builder.let("rendered_metadata", builder.list_new(lowered_object_type(builder, "metadata"))),
            push(builder, builder.use("out"), builder.string("declare void @llvm.trap()")),
            builder.foreach(
                inner_field(builder, "meta"),
                "metadata_item",
                builder.sequence(
                    push(builder, builder.use("rendered_metadata"), builder.use("metadata_item")),
                    builder.match_of(
                        builder.call_method(builder.use("metadata_item"), "kind", builder.tuple()),
                        "item",
                        None,
                        builder.entry(
                            "dependency",
                            builder.match_of(
                                builder.call_method(
                                    builder.field(builder.use("item"), "dependency"), "kind", builder.tuple()
                                ),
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
                                                    exception.abi_of(
                                                        builder,
                                                        inner_field(builder, "xx", "value"),
                                                        parameter_field(builder, "type"),
                                                    ),
                                                ),
                                                builder.string(" @"),
                                                parameter_field(builder, "name"),
                                                builder.string("("),
                                                builder.call_method(
                                                    outer(builder), "parameters_ir", parameter_field(builder, "type")
                                                ),
                                                builder.string(")"),
                                                parameter_field(builder, "attributes"),
                                            ),
                                        ),
                                        builder.foreach(
                                            parameter_field(builder, "meta"),
                                            "other_metadata",
                                            push(
                                                builder,
                                                builder.use("rendered_metadata"),
                                                construct(
                                                    builder,
                                                    "metadata",
                                                    builder.entry(
                                                        "kind",
                                                        builder.call(
                                                            builder.lower_use("metadata_other"),
                                                            builder.use("other_metadata"),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.entry(
                                    "library", push(builder, builder.use("libraries"), parameter_field(builder, "name"))
                                ),
                            ),
                        ),
                        builder.entry("other", builder.sequence()),
                    ),
                ),
            ),
            *[
                builder.foreach(
                    builder.use(list_name),
                    "global_item",
                    push(
                        builder,
                        builder.use("out"),
                        builder.concatenate(
                            builder.call_method(builder.use("global_item"), "name", builder.tuple()),
                            builder.string(text),
                            _ir_of(builder, builder.call_method(builder.use("global_item"), "type", builder.tuple())),
                            builder.string(" "),
                            builder.call_method(builder.use("global_item"), "init", builder.tuple()),
                        ),
                    ),
                )
                for list_name, text in [
                    ("gathered_globals", " = internal global "),
                    ("gathered_constants", " = private unnamed_addr constant "),
                ]
            ],
            builder.foreach(
                builder.use("function_texts"),
                "function_text",
                push(builder, builder.use("out"), builder.use("function_text")),
            ),
            push(builder, builder.use("out"), builder.string("!llvm.dbg.cu = !{!0}")),
            push(builder, builder.use("out"), builder.string("!llvm.module.flags = !{!1, !2}")),
            builder.let("debug_index", builder.record(builder.entry("value", builder.int_of(0)))),
            builder.foreach(
                inner_field(builder, "debug_nodes"),
                "node",
                builder.sequence(
                    push(
                        builder,
                        builder.use("out"),
                        builder.concatenate(
                            builder.string("!"),
                            to_string(builder, builder.field(builder.use("debug_index"), "value")),
                            builder.string(" = "),
                            builder.use("node"),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("debug_index"), "value")),
                ),
            ),
            # no `target datalayout` nor `target triple`: both are the triple's, named by the platform layer's build
            builder.let("all", builder.list_new(string_type(builder))),
            builder.foreach(
                inner_field(builder, "struct_lines"), "line", push(builder, builder.use("all"), builder.use("line"))
            ),
            builder.foreach(builder.use("out"), "line", push(builder, builder.use("all"), builder.use("line"))),
            builder.return_(
                builder.eresult_ok(
                    render_type(builder, lowered_object_type(builder, "metadata")),
                    builder.record(
                        builder.entry(
                            "ir", builder.concatenate(builder.join(builder.use("all"), "\n"), builder.string("\n"))
                        ),
                        builder.entry("libraries", builder.use("libraries")),
                        builder.entry("meta", builder.use("rendered_metadata")),
                        builder.entry(
                            "frames", builder.call_method(inner_field(builder, "frames"), "render", builder.tuple())
                        ),
                    ),
                )
            ),
        ),
    )


def _llvm_module_new(builder, id_expr, sip):
    """A fresh module builder of identity `id_expr` and SipHash cell `sip` (the module function `llvm_module_new`)."""
    return target_builder.module_function_call(
        builder,
        target_builder.module_function(
            builder,
            "llvm_module_new",
            [
                ("id", functools.partial(target_builder.unique_type, builder)),
                ("siphash_cell", lambda: object_type(builder, "dependency_cell")),
            ],
            functools.partial(_llvm_module_type, builder),
            lambda: body(
                builder,
                *_llvm_module_new_statements(builder, argument(builder, "id"), argument(builder, "siphash_cell")),
                builder.return_(builder.use("new_module")),
            ),
        ),
        builder.entry("id", id_expr),
        builder.entry("siphash_cell", sip),
    )


def _llvm_module_new_statements(builder, id_expr, sip):
    """Statements binding `new_module` to a fresh builder of identity `id_expr`: empty tables, its own context (a scope
    and an eval context of its own; module code and function bodies compile against it), the module's SipHash cell
    `siphash_cell`."""
    return [
        builder.let(
            "new_module",
            construct(
                builder,
                "llvm_module",
                builder.entry("id", id_expr),
                builder.entry("n", number(builder, 0)),
                builder.entry("xx", builder.option_none(builder.types_expr_context())),
                builder.entry("structs", builder.list_new(eval_type(builder))),
                builder.entry("struct_lines", builder.list_new(string_type(builder))),
                builder.entry("meta", builder.list_new(lowered_object_type(builder, "metadata"))),
                builder.entry("dependency_keys", builder.list_new(string_type(builder))),
                builder.entry("globals", builder.list_new(lowered_object_type(builder, "global_definition"))),
                builder.entry("constants", builder.list_new(lowered_object_type(builder, "global_definition"))),
                builder.entry("slots", builder.list_new(lowered_object_type(builder, "function_slot"))),
                builder.entry("funcs", builder.list_new(lowered_object_type(builder, "compiled_function"))),
                builder.entry("uses", builder.list_new(lowered_object_type(builder, "dependency_use"))),
                builder.entry("siphash_cell", sip),
                builder.entry("exception_slots", builder.map_new(string_type(builder), string_type(builder))),
                builder.entry("exit_slots", builder.map_new(string_type(builder), string_type(builder))),
                builder.entry("suspends", builder.map_new(string_type(builder), code_type(builder))),
                builder.entry("labels", builder.list_new(lowered_object_type(builder, "llvm_label"))),
                builder.entry(
                    "frames", builder.call(builder.lower(builder.field(builder.use("srcmap"), "new")), builder.tuple())
                ),
                builder.entry(
                    "debug_nodes",
                    builder.list_new(string_type(builder), *[builder.string(node) for node in DEBUG_HEADER]),
                ),
                builder.entry(
                    "debug_keys", builder.map_new(string_type(builder), builder.module_builder.types_int_box())
                ),
                builder.entry("subprogram", builder.int_of(0)),
                builder.entry("strict", builder.boolean(False)),
            ),
        ),
        builder.let(
            "module_target",
            construct(
                builder,
                "llvm_target",
                builder.entry("module", builder.use("new_module")),
                builder.entry("function_result", builder.option_none(builder.module_builder.eval_type())),
            ),
        ),
        builder.let("evaluation_context", builder.call(builder.eval_builtin("eval_context"), builder.tuple())),
        builder.let(
            "module_scope",
            builder.call(
                builder.eval_builtin("scope"),
                builder.record(
                    builder.entry("vx", builder.use("evaluation_context")),
                    builder.entry(
                        "entries",
                        builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_binding()),
                    ),
                ),
            ),
        ),
        builder.let(
            "module_context",
            builder.call(
                builder.eval_builtin("expr_context"),
                builder.record(
                    builder.entry("scope", builder.use("module_scope")),
                    builder.entry(
                        "target",
                        builder.module_builder.as_(builder.use("module_target"), builder.module_builder.eval_target()),
                    ),
                    builder.entry("vx", builder.use("evaluation_context")),
                    builder.entry("exception_type", builder.module_builder.option_none_type()),
                ),
            ),
        ),
        builder.call_method(builder.use("new_module"), "set_xx", builder.use("module_context")),
    ]


def _llvm_module_debug_methods(builder, statements):
    """The module's debug metadata: `debug_subprogram` adds a function's subprogram node, `debug_suffix` the `!dbg`
    suffix of an instruction at a location (one DILocation node per frame and subprogram)."""
    method(
        builder,
        statements,
        "llvm_module",
        "debug_subprogram",
        builder.record(builder.entry("name", string_type(builder)), builder.entry("loc", loc_type(builder))),
        int_type(builder),
        builder.sequence(
            builder.let(
                "frame", builder.call_method(inner_field(builder, "frames"), "index", argument(builder, "loc"))
            ),
            builder.let("id", builder.field(inner_field(builder, "debug_nodes"), "len")),
            push(
                builder,
                inner_field(builder, "debug_nodes"),
                builder.concatenate(
                    builder.string('distinct !DISubprogram(name: "'),
                    argument(builder, "name"),
                    builder.string('", scope: !3, file: !3, line: '),
                    to_string(builder, builder.module_builder.operator_add(builder.use("frame"), builder.int_of(1))),
                    builder.string(", type: !4, spFlags: DISPFlagDefinition, unit: !0)"),
                ),
            ),
            builder.return_(builder.use("id")),
        ),
    )
    method(
        builder,
        statements,
        "llvm_module",
        "debug_suffix",
        _loc_option_type(builder),
        string_type(builder),
        builder.sequence(
            builder.if_only(
                builder.not_(builder.field(builder.use("arg"), "is_some")), builder.return_(builder.string_constant(""))
            ),
            builder.let(
                "frame",
                builder.call_method(
                    inner_field(builder, "frames"), "index", builder.field(builder.use("arg"), "value")
                ),
            ),
            builder.let(
                "key",
                builder.concatenate(
                    to_string(builder, builder.use("frame")),
                    builder.string(":"),
                    to_string(builder, inner_field(builder, "subprogram")),
                ),
            ),
            builder.if_only(
                builder.not_(builder.call_method(inner_field(builder, "debug_keys"), "has", builder.use("key"))),
                builder.sequence(
                    builder.call_method(
                        inner_field(builder, "debug_keys"),
                        "put",
                        builder.tuple(builder.use("key"), builder.field(inner_field(builder, "debug_nodes"), "len")),
                    ),
                    push(
                        builder,
                        inner_field(builder, "debug_nodes"),
                        builder.concatenate(
                            builder.string("!DILocation(line: "),
                            to_string(
                                builder, builder.module_builder.operator_add(builder.use("frame"), builder.int_of(1))
                            ),
                            builder.string(", column: 0, scope: !"),
                            to_string(builder, inner_field(builder, "subprogram")),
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
                            builder.call_method(inner_field(builder, "debug_keys"), "get", builder.use("key")),
                            builder.module_builder.types_int(),
                        ),
                    ),
                )
            ),
        ),
    )


def _call_exception_check(builder):
    """The module function `llvm_call_exception_check`: after the call of a throwing callee (its exception type
    `throws`), the flag and the exception extracted from the ABI aggregate `call_result` into an `exception_check`, and
    the value at 1 into `call_value_result` (when some), appended to `out`."""

    def extract_value(result, aggregate, index):
        return _instruction(
            builder,
            loc(builder),
            "extractvalue",
            builder.entry("result", result),
            builder.entry("aggregate", aggregate),
            builder.entry("index", index),
        )

    def check():
        return body(
            builder,
            builder.let("call_module", argument(builder, "module")),
            builder.let("out", argument(builder, "out")),
            builder.let("call_result", argument(builder, "call_result")),
            builder.let("call_value_result", argument(builder, "call_value_result")),
            builder.let("aggregate_value", builder.field(builder.use("call_result"), "value")),
            builder.let(
                "flag_value",
                _llvm_value_new(builder, _integer_type(builder, "i1"), _fresh(builder, builder.use("call_module"))),
            ),
            push(
                builder,
                builder.use("out"),
                extract_value(builder.use("flag_value"), builder.use("aggregate_value"), builder.int_of(0)),
            ),
            builder.let(
                "exception_value",
                _llvm_value_new(
                    builder,
                    builder.field(argument(builder, "throws"), "value"),
                    _fresh(builder, builder.use("call_module")),
                ),
            ),
            push(
                builder,
                builder.use("out"),
                extract_value(
                    builder.use("exception_value"),
                    builder.use("aggregate_value"),
                    builder.if_else(
                        builder.field(builder.use("call_value_result"), "is_some"),
                        builder.int_of(2),
                        builder.int_of(1),
                    ),
                ),
            ),
            push(
                builder,
                builder.use("out"),
                _instruction(
                    builder,
                    loc(builder),
                    "exception_check",
                    builder.entry("flag", builder.use("flag_value")),
                    builder.entry("exception", builder.use("exception_value")),
                ),
            ),
            builder.match_of(
                builder.use("call_value_result"),
                "value_register",
                None,
                builder.entry(
                    "some",
                    push(
                        builder,
                        builder.use("out"),
                        extract_value(builder.use("value_register"), builder.use("aggregate_value"), builder.int_of(1)),
                    ),
                ),
                builder.entry("none", builder.sequence()),
            ),
        )

    llvm_value_option = lambda: builder.call(  # noqa: E731
        builder.module_builder.types_option(), object_type(builder, "llvm_value")
    )
    return target_builder.module_function(
        builder,
        "llvm_call_exception_check",
        [
            ("xx", functools.partial(xx_type, builder)),
            ("loc", functools.partial(loc_type, builder)),
            ("module", functools.partial(_llvm_module_type, builder)),
            ("out", functools.partial(_instructions_type, builder)),
            ("throws", lambda: builder.call(builder.module_builder.types_option(), eval_type(builder))),
            ("call_result", llvm_value_option),
            ("call_value_result", llvm_value_option),
        ],
        lambda: None,
        check,
    )


def _option_llvm_value_type(builder):
    """The type `option(llvm_value)` at the definition level (a module function's signature)."""
    return builder.call(builder.module_builder.types_option(), object_type(builder, "llvm_value"))


def _call_value_result(builder):
    """The module function `llvm_call_value_result`: the register a call of a callee returning `return_type` yields
    its value into (fresh in `module`), none for a void callee."""
    llvm_value_type = lowered_object_type(builder, "llvm_value")
    return target_builder.module_function(
        builder,
        "llvm_call_value_result",
        [
            ("xx", functools.partial(xx_type, builder)),
            ("module", functools.partial(_llvm_module_type, builder)),
            ("return_type", functools.partial(eval_type, builder)),
        ],
        functools.partial(_option_llvm_value_type, builder),
        lambda: body(
            builder,
            builder.return_(
                builder.if_else(
                    has_aspect(builder, xx(builder), argument(builder, "return_type"), "aspect_void"),
                    builder.option_none(llvm_value_type),
                    builder.option_some(
                        llvm_value_type,
                        _llvm_value_new(
                            builder, argument(builder, "return_type"), _fresh(builder, argument(builder, "module"))
                        ),
                    ),
                )
            ),
        ),
    )


def _call_result(builder):
    """The module function `llvm_call_result`: the register the call instruction yields into: a throwing callee's
    (`throws` some) ABI aggregate, fresh in `module`, else the value's `call_value_result`."""
    llvm_value_type = lowered_object_type(builder, "llvm_value")
    return target_builder.module_function(
        builder,
        "llvm_call_result",
        [
            ("xx", functools.partial(xx_type, builder)),
            ("module", functools.partial(_llvm_module_type, builder)),
            ("return_type", functools.partial(eval_type, builder)),
            ("throws", lambda: builder.call(builder.module_builder.types_option(), eval_type(builder))),
            ("call_value_result", functools.partial(_option_llvm_value_type, builder)),
        ],
        functools.partial(_option_llvm_value_type, builder),
        lambda: body(
            builder,
            builder.return_(
                builder.if_else(
                    builder.field(argument(builder, "throws"), "is_some"),
                    builder.option_some(
                        llvm_value_type,
                        _llvm_value_new(
                            builder,
                            exception.abi_result(
                                builder, xx(builder), argument(builder, "return_type"), argument(builder, "throws")
                            ),
                            _fresh(builder, argument(builder, "module")),
                        ),
                    ),
                    argument(builder, "call_value_result"),
                )
            ),
        ),
    )


def _function_call_implementation(
    builder, statements, object_name, parameters, return_type, variadic, throws, callee, boundary, call_instruction=None
):
    """The `function` aspect of a callable llvm type (`target_builder.fn_call_impl`): a `call` of `function_value` over
    `args`, or the instruction `call_instruction(result)` makes (inline asm). A callee that throws (`throws` some)
    returns its ABI aggregate (`exc.host_abi_return`): the call extracts the flag and the exception into an `excheck`
    (resolved by `guarded`, or the function compile) and its value at 1."""

    if call_instruction is None:

        def call_instruction(result):
            return _instruction(
                builder,
                loc(builder),
                "call",
                builder.entry("result", result),
                builder.entry("function", builder.use("function_value")),
                builder.entry("arguments", builder.use("args")),
            )

    def extract_value(result, aggregate, index):
        return _instruction(
            builder,
            loc(builder),
            "extractvalue",
            builder.entry("result", result),
            builder.entry("aggregate", aggregate),
            builder.entry("index", index),
        )

    def call():
        """The call, emitted once whether it yields a value or not: `call_value_result` (an option of a typed
        register: none for a void callee) receives the value; a throwing callee's call yields the aggregate
        `call_result`, its flag and exception checked and its value extracted into `call_value_result`."""
        throwing = builder.field(throws, "is_some")
        return [
            builder.let(
                "call_value_result",
                target_builder.module_function_call(
                    builder,
                    _call_value_result(builder),
                    builder.entry("xx", xx(builder)),
                    builder.entry("module", builder.use("call_module")),
                    builder.entry("return_type", return_type),
                ),
            ),
            builder.let(
                "call_result",
                target_builder.module_function_call(
                    builder,
                    _call_result(builder),
                    builder.entry("xx", xx(builder)),
                    builder.entry("module", builder.use("call_module")),
                    builder.entry("return_type", return_type),
                    builder.entry("throws", throws),
                    builder.entry("call_value_result", builder.use("call_value_result")),
                ),
            ),
            push(builder, builder.use("out"), call_instruction(builder.use("call_result"))),
            builder.if_only(
                throwing,
                target_builder.module_function_call(
                    builder,
                    _call_exception_check(builder),
                    builder.entry("xx", xx(builder)),
                    builder.entry("loc", loc(builder)),
                    builder.entry("module", builder.use("call_module")),
                    builder.entry("out", builder.use("out")),
                    builder.entry("throws", throws),
                    builder.entry("call_result", builder.use("call_result")),
                    builder.entry("call_value_result", builder.use("call_value_result")),
                ),
            ),
        ]

    target_builder.function_call_implementation(
        builder,
        statements,
        object_name,
        parameters,
        return_type,
        callee,
        boundary,
        instructions_new=lambda: _instructions_new(builder),
        code_of=lambda instructions: _code_of(builder, instructions),
        current_module=lambda: _current_module(builder),
        call_arguments_converted=lambda: _call_arguments_converted(builder),
        operand_value_type=lowered_object_type(builder, "llvm_value"),
        variadic=variadic,
        is_void=lambda type_: has_aspect(builder, xx(builder), type_, "aspect_void"),
        # the call is emitted once every error was gathered (`call`), for a void and a valued callee alike
        call_void=lambda: [],
        call_valued=lambda: ([], builder.field(builder.use("call_value_result"), "value")),
        exception_type=throws,
        callee_bind=call(),
    )


def _lowered_pointer_type(builder, pointee):
    """In a body under the module-level `k`: the pointer type to `pointee`."""
    return builder.call(builder.field(builder.lower_use("type_stage"), "host_pointer"), pointee)


def _lowered_global_declaration(builder, ref, base, in_memory):
    """In a body under the module-level `k`: the lowering wrapper (`eval.lower_empty`) over the global type naming
    the symbol `ref` of `base` (`mem`: storage, else a constant reference): what a declaration is in host code,
    and an empty of that type once lowered into an llvm body."""
    return builder.call(
        builder.module_builder.eval_lower_empty(),
        builder.module_builder.as_(
            builder.call(
                builder.field(builder.lower_use("type_stage"), "type_global_new"),
                builder.record(
                    builder.entry("ref", ref),
                    builder.entry("base", base),
                    builder.entry("mem", builder.boolean(in_memory)),
                ),
            ),
            eval_type(builder),
        ),
    )


def _declaration_functions(builder, middle_statements):
    """The declarations as host functions (`extern_function`, `internal_function`, `export_function`,
    `reference_function`): each yields the lowering wrapper over the llvm type that names the symbol, so a declaration
    is a host value, and an empty of its type inside an llvm body."""
    module_type = builder.field(builder.use("module_object"), "type")
    target_builder.function_definition(
        builder,
        middle_statements,
        "llvm",
        "extern_function",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("libraries", builder.list_type(string_type(builder))),
        ),
        builder.module_builder.eval_value(),
    )
    target_builder.function_implementation(
        builder,
        middle_statements,
        "extern_function",
        body(
            builder,
            builder.return_(
                builder.call(
                    builder.module_builder.eval_lower_empty(),
                    builder.call(
                        builder.field(builder.lower_use("type_stage"), "host_extern_type"),
                        builder.record(
                            builder.entry("name", argument(builder, "name")),
                            builder.entry("type", argument(builder, "type")),
                            builder.entry("libraries", argument(builder, "libraries")),
                            builder.entry("attributes", builder.string_constant("")),
                            builder.entry(
                                "meta",
                                builder.list_new(builder.field(builder.lower_use("type_stage"), "metadata_other_type")),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    # `export_attributes_function` is `export_function` with further IR function attributes `attributes` (an
    # architecture extension's: a wasm export name).
    for name, public, strict, has_attributes in [
        ("internal_function", False, False, False),
        ("export_function", True, False, False),
        ("export_attributes_function", True, False, True),
        ("internal_strict_function", False, True, False),
        ("export_strict_function", True, True, False),
    ]:
        target_builder.function_definition(
            builder,
            middle_statements,
            "llvm",
            name,
            builder.record(
                builder.entry("module", module_type),
                builder.entry("name", string_type(builder)),
                builder.entry("parameters", builder.list_type(string_type(builder))),
                builder.entry("type", eval_type(builder)),
                builder.entry("body", builder.module_builder.types_expr()),
                *([builder.entry("attributes", string_type(builder))] if has_attributes else []),
            ),
            builder.module_builder.eval_value(),
        )
        target_builder.function_module_throws(builder, name)
        target_builder.function_implementation(
            builder,
            middle_statements,
            name,
            body(
                builder,
                builder.let(
                    "symbol",
                    target_builder.module_must(
                        builder,
                        builder.call_method(
                            builder.call_method(argument(builder, "module"), "module", builder.tuple()),
                            "function",
                            builder.record(
                                builder.entry("name", argument(builder, "name")),
                                builder.entry("parameters", argument(builder, "parameters")),
                                builder.entry("type", argument(builder, "type")),
                                builder.entry("body", argument(builder, "body")),
                                builder.entry("public", builder.boolean(public)),
                                builder.entry("strict", builder.boolean(strict)),
                                builder.entry(
                                    "attributes",
                                    (
                                        builder.concatenate(builder.string(" "), argument(builder, "attributes"))
                                        if has_attributes
                                        else builder.string_constant("")
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.return_(
                    _lowered_global_declaration(builder, builder.use("symbol"), argument(builder, "type"), False)
                ),
            ),
        )
    target_builder.function_definition(
        builder,
        middle_statements,
        "llvm",
        "reference_function",
        builder.record(builder.entry("ref", string_type(builder)), builder.entry("type", eval_type(builder))),
        builder.module_builder.eval_value(),
    )
    target_builder.function_implementation(
        builder,
        middle_statements,
        "reference_function",
        body(
            builder,
            builder.return_(
                _lowered_global_declaration(builder, argument(builder, "ref"), argument(builder, "type"), False)
            ),
        ),
    )
    target_builder.function_definition(
        builder,
        middle_statements,
        "llvm",
        "asm_function",
        builder.record(
            builder.entry("text", string_type(builder)),
            builder.entry("constraints", string_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("indirect", builder.list_type(int_type(builder))),
        ),
        builder.module_builder.eval_value(),
    )
    target_builder.function_implementation(
        builder,
        middle_statements,
        "asm_function",
        body(
            builder,
            builder.return_(
                builder.call(
                    builder.module_builder.eval_lower_empty(),
                    builder.module_builder.as_(
                        builder.call(
                            builder.field(builder.lower_use("type_stage"), "type_asm_new"),
                            builder.record(
                                builder.entry("id", target_builder.fresh_unique(builder)),
                                builder.entry("text", argument(builder, "text")),
                                builder.entry("constraints", argument(builder, "constraints")),
                                builder.entry("base", argument(builder, "type")),
                                builder.entry("indirect", argument(builder, "indirect")),
                            ),
                        ),
                        eval_type(builder),
                    ),
                )
            ),
        ),
    )

    target_builder.function_definition(
        builder,
        middle_statements,
        "llvm",
        "atomic_function",
        builder.record(
            builder.entry("kind", string_type(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("ordering", string_type(builder)),
            builder.entry("failure", string_type(builder)),
            builder.entry("type", eval_type(builder)),
        ),
        builder.module_builder.eval_value(),
    )
    target_builder.function_implementation(
        builder,
        middle_statements,
        "atomic_function",
        body(
            builder,
            builder.return_(
                builder.call(
                    builder.module_builder.eval_lower_empty(),
                    builder.module_builder.as_(
                        builder.call(
                            builder.field(builder.lower_use("type_stage"), "type_atomic_new"),
                            builder.record(
                                builder.entry("id", target_builder.fresh_unique(builder)),
                                builder.entry("kind", argument(builder, "kind")),
                                builder.entry("op", argument(builder, "op")),
                                builder.entry("ordering", argument(builder, "ordering")),
                                builder.entry("failure", argument(builder, "failure")),
                                builder.entry("base", argument(builder, "type")),
                            ),
                        ),
                        eval_type(builder),
                    ),
                )
            ),
        ),
    )


# how llvm compiles a function dependency (`target_builder.dependency_compile`): a unit is an `compiled_function`, the
# function is not public and strict as the dependency says
_DEPENDENCY_COMPILE = target_builder.DependencyCompile(
    "compiled_function",
    ".",
    lambda builder, field: [builder.let("new_module", _llvm_module_new(builder, field("id"), field("siphash_cell")))],
    lambda builder, field: (
        builder.entry("public", builder.boolean(False)),
        builder.entry("strict", field("strict")),
        builder.entry("attributes", builder.string_constant("")),
    ),
)


def _plain_tail(builder):
    """`function_at`'s end: the function's slots as allocas, its exits lowered to the ABI (`exc.host_function_exits`),
    the function defined; the symbol is the result. A suspension in the body is an error: only a coroutine
    (`coroutine_at`)
    suspends."""
    return [
        builder.foreach(
            builder.use("out"),
            "instruction",
            builder.match_of(
                builder.call_method(builder.use("instruction"), "kind", builder.tuple()),
                "kind",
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
            "abi_instructions",
            host_call_record(
                builder,
                "host_function_exits",
                builder.entry("module", outer(builder)),
                builder.entry("loc", builder.use("loc")),
                builder.entry("insts", builder.use("out")),
                builder.entry("abi", builder.use("abi")),
                builder.entry("throws", builder.use("throws")),
                builder.entry("is_void", builder.use("is_void")),
            ),
        ),
        builder.let("allocas", builder.list_new(lowered_object_type(builder, "function_slot"))),
        builder.let("slot_index", builder.record(builder.entry("index", builder.int_of(0)))),
        builder.foreach(
            inner_field(builder, "slots"),
            "slot",
            builder.sequence(
                builder.if_only(
                    builder.module_builder.operator_ge(
                        builder.field(builder.use("slot_index"), "index"),
                        builder.field(builder.use("slot_start"), "value"),
                    ),
                    push(builder, builder.use("allocas"), builder.use("slot")),
                ),
                builder.increment(builder.field(builder.use("slot_index"), "index")),
            ),
        ),
        builder.call_method(
            outer(builder),
            "define_function",
            builder.record(
                builder.entry("name", builder.use("function_name")),
                builder.entry("return_type", builder.use("abi")),
                builder.entry("signature", builder.use("signature")),
                builder.entry("insts", builder.use("abi_instructions")),
                builder.entry("allocas", builder.use("allocas")),
                builder.entry("loc", builder.use("loc")),
                builder.entry("public", argument(builder, "public")),
                builder.entry("attributes", argument(builder, "attributes")),
            ),
        ),
        builder.return_(
            builder.eresult_ok(
                string_type(builder), builder.concatenate(builder.string("@"), builder.use("function_name"))
            )
        ),
    ]


def _define_function_method(builder, statements):
    """`llvm_module.define_function{name, return_type, signature, insts, allocas, loc, public, host}`: the function
    `name` rendered (its define head, exported to the host under its name when `host`, the allocas, then `render_insts`
    over the instructions; strict as this builder is) and recorded as a unit of this builder, for the assembler."""
    method(
        builder,
        statements,
        "llvm_module",
        "define_function",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("return_type", eval_type(builder)),
            builder.entry("signature", builder.list_type(string_type(builder))),
            builder.entry("insts", builder.list_type(object_type(builder, "instruction"))),
            builder.entry("allocas", builder.list_type(object_type(builder, "function_slot"))),
            builder.entry("loc", loc_type(builder)),
            builder.entry("public", bool_type(builder)),
            builder.entry("attributes", string_type(builder)),
        ),
        builder.tuple(),
        builder.sequence(
            *_rendered_lets(builder),
            builder.foreach(
                argument(builder, "allocas"),
                "slot",
                _emit_bare(
                    builder,
                    builder.concatenate(
                        builder.string("  "),
                        builder.call_method(builder.use("slot"), "name", builder.tuple()),
                        builder.string(" = alloca "),
                        _ir_of(builder, builder.call_method(builder.use("slot"), "type", builder.tuple())),
                    ),
                ),
            ),
            _run_flush(builder),
            builder.let(
                "rendered", builder.call_method(outer(builder), "render_instructions", argument(builder, "insts"))
            ),
            builder.foreach(
                builder.field(builder.use("rendered"), "lines"),
                "line",
                push(builder, builder.use("out"), builder.use("line")),
            ),
            builder.foreach(
                builder.field(builder.use("rendered"), "locs"),
                "location",
                push(builder, builder.use("locs"), builder.use("location")),
            ),
            builder.foreach(
                builder.field(builder.use("rendered"), "runs"),
                "run",
                push(builder, builder.use("runs"), builder.use("run")),
            ),
            push(
                builder,
                inner_field(builder, "funcs"),
                construct(
                    builder,
                    "compiled_function",
                    builder.entry("symbol", argument(builder, "name")),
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
                            _ir_of(builder, argument(builder, "return_type")),
                            builder.string(" @"),
                            argument(builder, "name"),
                            builder.string("("),
                            builder.join(argument(builder, "signature"), ", "),
                            builder.string(") nounwind"),
                            _strictfp_attribute(builder),
                            argument(builder, "attributes"),
                        ),
                    ),
                    builder.entry("lines", builder.use("out")),
                    builder.entry("locs", builder.use("locs")),
                    builder.entry("runs", builder.use("runs")),
                    builder.entry("loc", argument(builder, "loc")),
                    builder.entry(
                        "needs",
                        target_builder.object_value(
                            builder, "unit_needs", builder.call_method(outer(builder), "needs", builder.tuple())
                        ),
                    ),
                ),
            ),
            builder.return_(builder.tuple()),
        ),
    )


def _function_method(builder, statements, is_coroutine):
    """The function compile as an `llvm_module` method: `function_at` (a plain function: its symbol) or, with
    `is_coroutine`, `coroutine_at` (a coroutine: the body compiled the same way, its parameter stores kept apart, then
    split
    into the frame type and the `init`/`resume`/`result` functions, see `coro.split_tail`)."""
    signature_result_type = coroutine.result_type(builder) if is_coroutine else string_type(builder)
    # the coroutine's result record type, bound once at the body's start
    result_type = builder.use("coroutine_result_type") if is_coroutine else signature_result_type

    def _unwrap_result(builder, result):
        return unwrap_method(builder, result, result_type)

    def return_gathered(collector):
        """The statement returning the errors gathered in the expr_err list `c`, if any."""
        return builder.if_only(
            builder.not_(builder.equal(builder.field(builder.use(collector), "len"), builder.int_of(0))),
            return_method(builder, builder.eresult_errors(result_type, builder.use(collector))),
        )

    method(
        builder,
        statements,
        "llvm_module",
        "coroutine_at" if is_coroutine else "function_at",
        builder.record(
            builder.entry("symbol", string_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("parameters", builder.list_type(string_type(builder))),
            builder.entry("type", eval_type(builder)),
            builder.entry("body", builder.module_builder.types_expr()),
            *(
                []
                if is_coroutine
                else [
                    builder.entry("public", bool_type(builder)),
                    builder.entry("strict", bool_type(builder)),
                    builder.entry("attributes", string_type(builder)),
                ]
            ),
        ),
        builder.call(builder.module_builder.types_eresult(), signature_result_type),
        body(
            builder,
            *([builder.let("coroutine_result_type", coroutine.result_type(builder))] if is_coroutine else []),
            # A public function keeps its name, the symbol other objects link against; any other function's name
            # is a hint, minted into a module-unique symbol.
            builder.let("function_name", argument(builder, "symbol")),
            # A strict function (`strictfp`: the floating point environment is the program's, e.g. an x87 control
            # word loaded by inline asm) has every float operation and conversion constrained (round.dynamic,
            # fpexcept.strict) and every call strictfp; a coroutine is never strict (the builder compiles this one
            # function).
            builder.module_builder.set(
                inner_field(builder, "strict"), builder.boolean(False) if is_coroutine else argument(builder, "strict")
            ),
            builder.let("loc", builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body"))),
            builder.let(
                "parameter_types",
                aspect_call(
                    builder,
                    inner_field(builder, "xx", "value"),
                    argument(builder, "type"),
                    "aspect_function",
                    "parameters",
                ),
            ),
            builder.let(
                "function_result_type",
                aspect_call(
                    builder,
                    inner_field(builder, "xx", "value"),
                    argument(builder, "type"),
                    "aspect_function",
                    "return_type",
                ),
            ),
            # The exception the function throws (the body's exception type) and its ABI result.
            builder.let(
                "throws",
                aspect_call(
                    builder, inner_field(builder, "xx", "value"), argument(builder, "type"), "aspect_function", "throws"
                ),
            ),
            builder.let(
                "abi",
                exception.abi_result(
                    builder,
                    inner_field(builder, "xx", "value"),
                    builder.use("function_result_type"),
                    builder.use("throws"),
                ),
            ),
            count_let(builder, "slot_start"),
            count_loop(builder, "slot_start", inner_field(builder, "slots")),
            builder.let("parameter_names", builder.map_new(string_type(builder), string_type(builder))),
            builder.let("name_index", builder.record(builder.entry("index", builder.int_of(0)))),
            builder.foreach(
                argument(builder, "parameters"),
                "parameter_name",
                builder.sequence(
                    builder.call_method(
                        builder.use("parameter_names"),
                        "put",
                        builder.tuple(
                            to_string(builder, builder.field(builder.use("name_index"), "index")),
                            builder.use("parameter_name"),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("name_index"), "index")),
                ),
            ),
            builder.let("out", _instructions_new(builder)),
            # The parameter stores: a plain function's body starts with them; a coroutine's `init` holds them.
            *([builder.let("prelude_instructions", _instructions_new(builder))] if is_coroutine else []),
            # The function's own context first: its parameters bind in its body scope, not the module's.
            builder.let("evaluation_context", builder.call(builder.eval_builtin("eval_context"), builder.tuple())),
            builder.let(
                "function_target",
                construct(
                    builder,
                    "llvm_target",
                    builder.entry("module", outer(builder)),
                    builder.entry(
                        "function_result",
                        builder.option_some(builder.module_builder.eval_type(), builder.use("function_result_type")),
                    ),
                ),
            ),
            builder.let(
                "parameter_context",
                builder.call(
                    builder.eval_builtin("expr_context"),
                    builder.record(
                        builder.entry(
                            "scope",
                            builder.call(
                                builder.eval_builtin("scope"),
                                builder.record(
                                    builder.entry("vx", builder.use("evaluation_context")),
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
                            builder.module_builder.as_(
                                builder.use("function_target"), builder.module_builder.eval_target()
                            ),
                        ),
                        builder.entry("vx", builder.use("evaluation_context")),
                        builder.entry("exception_type", builder.use("throws")),
                    ),
                ),
            ),
            builder.let(
                "entries",
                builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_binding()),
            ),
            builder.let("parameter_index", builder.record(builder.entry("index", builder.int_of(0)))),
            builder.let("signature", builder.list_new(string_type(builder))),
            # every parameter is bound before any failure leaves
            target_builder.gather_let(builder, "__parameter_failures"),
            builder.foreach(
                builder.use("parameter_types"),
                "parameter_type",
                builder.sequence(
                    builder.let(
                        "argument_register",
                        builder.concatenate(
                            builder.string("%a"),
                            to_string(builder, builder.field(builder.use("parameter_index"), "index")),
                        ),
                    ),
                    builder.let(
                        "slot_pointer", builder.call_method(outer(builder), "slot", builder.use("parameter_type"))
                    ),
                    push(
                        builder,
                        builder.use("signature"),
                        builder.concatenate(
                            _ir_of(builder, builder.use("parameter_type")),
                            builder.string(" "),
                            builder.use("argument_register"),
                        ),
                    ),
                    push(
                        builder,
                        builder.use("prelude_instructions" if is_coroutine else "out"),
                        _store_instruction(
                            builder,
                            builder.use("loc"),
                            _llvm_value_new(builder, builder.use("parameter_type"), builder.use("argument_register")),
                            builder.use("slot_pointer"),
                        ),
                    ),
                    builder.module_builder.labeled(
                        "__parameter_bind",
                        builder.call_method(
                            builder.use("entries"),
                            "put",
                            builder.tuple(
                                builder.call_method(
                                    builder.use("parameter_names"),
                                    "get",
                                    to_string(builder, builder.field(builder.use("parameter_index"), "index")),
                                ),
                                target_builder.unwrap_or(
                                    builder,
                                    interface_call(
                                        builder,
                                        builder.module_builder.eval_aspect_initial_bind(),
                                        "initial_bind",
                                        aspect_of_type(
                                            builder,
                                            builder.use("parameter_context"),
                                            builder.use("parameter_type"),
                                            builder.module_builder.eval_aspect_initial_bind(),
                                        ),
                                        builder.record(
                                            builder.entry("xx", builder.use("parameter_context")),
                                            builder.entry("loc", builder.use("loc")),
                                            builder.entry(
                                                "slot",
                                                host_call_record(
                                                    builder,
                                                    "host_parameter_slot",
                                                    builder.entry("xx", inner_field(builder, "xx", "value")),
                                                    builder.entry("loc", builder.use("loc")),
                                                    builder.entry("module", outer(builder)),
                                                    builder.entry("type", builder.use("parameter_type")),
                                                    builder.entry("ptr", builder.use("slot_pointer")),
                                                    builder.entry(
                                                        "out",
                                                        builder.use("prelude_instructions" if is_coroutine else "out"),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                    target_builder.fail_collect(
                                        builder,
                                        "__parameter_failures",
                                        builder.module_builder.return_label("__parameter_bind"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("parameter_index"), "index")),
                ),
            ),
            return_gathered("__parameter_failures"),
            builder.let(
                "body_scope",
                builder.call(
                    builder.eval_builtin("scope_nested"),
                    builder.record(
                        builder.entry("xx", builder.use("parameter_context")),
                        builder.entry("entries", builder.use("entries")),
                    ),
                ),
            ),
            builder.let(
                "body_context",
                builder.call(
                    builder.eval_builtin("expr_context"),
                    builder.record(
                        builder.entry("scope", builder.use("body_scope")),
                        builder.entry(
                            "target",
                            builder.module_builder.as_(
                                builder.use("function_target"), builder.module_builder.eval_target()
                            ),
                        ),
                        builder.entry("vx", builder.use("evaluation_context")),
                        builder.entry("exception_type", builder.use("throws")),
                    ),
                ),
            ),
            # A coroutine destroyed before its first step drops its parameters: their drop glue, taken now, before
            # the body moves any. The body's suspensions put their glue on the module's `suspends`: the coroutine's
            # own map while its body compiles, the outer one restored after.
            *(
                [
                    *coroutine.pre_body(builder, lambda result: _unwrap_result(builder, result)),
                    builder.let("outer_suspends", inner_field(builder, "suspends")),
                    builder.module_builder.set(
                        inner_field(builder, "suspends"), builder.map_new(string_type(builder), code_type(builder))
                    ),
                ]
                if is_coroutine
                else []
            ),
            builder.let(
                "body_result",
                _unwrap_result(
                    builder,
                    builder.call(
                        builder.module_builder.eval_const_eval_function(),
                        builder.record(
                            builder.entry("xx", builder.use("body_context")),
                            builder.entry("staged", argument(builder, "body")),
                        ),
                    ),
                ),
            ),
            builder.let("ended", code_value_ended(builder, builder.use("body_result"))),
            target_builder.function_result_check(
                builder,
                builder.use("body_context"),
                builder.use("loc"),
                builder.use("body_result"),
                lambda errs: return_method(builder, builder.eresult_errors(result_type, errs)),
            ),
            builder.let(
                "is_void",
                has_aspect(builder, builder.use("body_context"), builder.use("function_result_type"), "aspect_void"),
            ),
            # The body's result (its last value, or what its returns yielded) is cast to the declared result type.
            builder.if_only(
                and_bool(
                    builder,
                    builder.use("is_void"),
                    _is_llvm(builder, builder.use("body_context"), builder.use("body_result")),
                ),
                return_method(
                    builder,
                    builder.eresult_error(
                        result_type, builder.use("loc"), builder.string("void function body yields a value")
                    ),
                ),
            ),
            # A body that never falls through (an endless loop) has no value to return.
            builder.let(
                "need_cast",
                and_bool(
                    builder,
                    builder.not_(builder.use("is_void")),
                    or_bool(
                        builder,
                        builder.not_(builder.use("ended")),
                        code_value_has_value(builder, builder.use("body_result")),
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
                        builder.not_(code_value_has_value(builder, builder.use("body_result"))),
                    ),
                ),
                return_method(
                    builder,
                    builder.eresult_error(
                        result_type,
                        builder.use("loc"),
                        builder.concatenate(
                            builder.string("function body yields no value but the function returns "),
                            interface_call_no_argument(
                                builder, builder.module_builder.eval_type(), "desc", builder.use("function_result_type")
                            ),
                        ),
                    ),
                ),
            ),
            # The result's cast and the scope's drop are both taken before any failure leaves.
            target_builder.gather_let(builder, "__result_failures"),
            target_builder.part_option(
                builder,
                "__result_failures",
                "result_value",
                code_value_type(builder),
                lambda v_fail: [
                    builder.let(
                        "result_value",
                        target_builder.unwrap_or(
                            builder,
                            builder.if_else(
                                builder.use("need_cast"),
                                as_eresult(
                                    builder,
                                    _operand(
                                        builder,
                                        builder.use("body_context"),
                                        builder.use("loc"),
                                        outer(builder),
                                        builder.use("function_result_type"),
                                        builder.use("body_result"),
                                    ),
                                    code_value_type(builder),
                                ),
                                ok_code_value(builder, builder.use("body_result")),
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
                "drop_code_option",
                builder.module_builder.labeled(
                    "__result_drop",
                    builder.sequence(
                        builder.if_only(
                            builder.use("ended"),
                            builder.module_builder.return_to("__result_drop", builder.option_none(code_type(builder))),
                        ),
                        builder.let(
                            "drop_code",
                            target_builder.unwrap_or(
                                builder,
                                builder.call(
                                    builder.eval_builtin("drop_scope"),
                                    builder.record(
                                        builder.entry("xx", builder.use("body_context")),
                                        builder.entry("loc", builder.use("loc")),
                                        builder.entry("fork", builder.boolean(False)),
                                    ),
                                ),
                                target_builder.fail_collect(
                                    builder,
                                    "__result_failures",
                                    builder.module_builder.return_to(
                                        "__result_drop", builder.option_none(code_type(builder))
                                    ),
                                ),
                            ),
                        ),
                        builder.module_builder.return_to(
                            "__result_drop", builder.option_some(code_type(builder), builder.use("drop_code"))
                        ),
                    ),
                ),
            ),
            return_gathered("__result_failures"),
            target_builder.part_value(builder, "result_value"),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("result_value"))),
            builder.if_only(
                builder.field(builder.use("drop_code_option"), "is_some"),
                append_code(builder, builder.use("out"), builder.field(builder.use("drop_code_option"), "value")),
            ),
            builder.if_only(
                and_bool(builder, builder.not_(builder.use("ended")), builder.use("is_void")),
                push(
                    builder,
                    builder.use("out"),
                    _instruction(
                        builder,
                        builder.use("loc"),
                        "ret",
                        builder.entry("value", builder.option_none(lowered_object_type(builder, "llvm_value"))),
                    ),
                ),
            ),
            builder.if_only(
                builder.use("need_cast"),
                push(
                    builder,
                    builder.use("out"),
                    _instruction(
                        builder,
                        builder.use("loc"),
                        "ret",
                        builder.entry(
                            "value",
                            builder.option_some(
                                lowered_object_type(builder, "llvm_value"),
                                _llvm_value_of(builder, builder.use("result_value")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                builder.use("out"),
                "instruction",
                builder.match_of(
                    builder.call_method(builder.use("instruction"), "kind", builder.tuple()),
                    "p",
                    builder.sequence(),
                    builder.entry(
                        "metadata", builder.call_method(outer(builder), "meta", parameter_field(builder, "metadata"))
                    ),
                ),
            ),
            # A call's exception check nothing guarded (no cleanup, no catch between the call and the function's
            # exit): the exception leaves the function straight away.
            builder.let(
                "out",
                host_call_record(
                    builder,
                    "host_exceptions_expand",
                    builder.entry("module", outer(builder)),
                    builder.entry("insts", builder.use("out")),
                ),
            ),
            *(
                [
                    builder.let("suspends", inner_field(builder, "suspends")),
                    builder.module_builder.set(inner_field(builder, "suspends"), builder.use("outer_suspends")),
                    *coroutine.split_tail(builder, result_type),
                ]
                if is_coroutine
                else _plain_tail(builder)
            ),
        ),
    )


def _function_pointer_dependency_functions(builder, statements):
    """Function references by identity, for libraries' host code (vtables: interface_llvm.atz, closure_llvm.atz).
    `host_function_key{xx, loc, type}` is the key `function_key{type}` of the function of type `type` (what a lowering
    wrapper names in host code, or a body's function value's type): a function dependency or a declared function
    (`internal_function`, `export_function`); anything else is an error. `host_dependency_key{dependency}` keys a
    function dependency as host code holds it (its lowering wrapper; no context to check it: `host_key_function` panics
    on a key that is neither). `host_key_function{xx, key}` is the key's function type.
    `function_pointer_dependency_keys({name, element, keys})` is a data dependency (its lowering wrapper) whose function
    value defines, once per module that uses it, a constant array of the keys' function pointers in order and yields the
    pointer to its first element as `ptr(element)` (`element` a pointer type: an entry is read as it and converted with
    `pointer_to_function` or `pointer_cast`); a dependency key's cell is used then (its unit joins the assembly) and its
    body's compile errors are the call's, every key's together."""
    define_object(
        builder,
        statements,
        "function_key",
        "llvm function key",
        builder.record(builder.entry("type", eval_type(builder))),
    )
    accessor(builder, statements, "function_key", "type", eval_type(builder))
    _function_definition(
        builder,
        statements,
        "host_function_key",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("type", eval_type(builder)),
        ),
        object_type(builder, "function_key"),
    )
    function_fails(builder, "host_function_key")
    function_type = argument(builder, "type")

    def is_declared_function(type_):
        return and_bool(
            builder,
            has_aspect(builder, xx(builder), type_, "aspect_global"),
            has_aspect(
                builder,
                xx(builder),
                aspect_call(builder, xx(builder), type_, "aspect_global", "base"),
                "aspect_function",
            ),
        )

    function_implementation(
        builder,
        statements,
        "host_function_key",
        body(
            builder,
            builder.if_only(
                builder.not_(
                    or_bool(
                        builder,
                        has_aspect(builder, xx(builder), function_type, "type_function_dependency_interface"),
                        is_declared_function(function_type),
                    )
                ),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("llvm: not a function dependency or declared function: "),
                        type_description(builder, function_type),
                    ),
                ),
            ),
            builder.return_(construct(builder, "function_key", builder.entry("type", function_type))),
        ),
    )
    _function_definition(
        builder,
        statements,
        "host_dependency_key",
        builder.record(builder.entry("dependency", builder.module_builder.eval_value())),
        object_type(builder, "function_key"),
    )
    function_implementation(
        builder,
        statements,
        "host_dependency_key",
        body(
            builder,
            builder.return_(
                construct(
                    builder,
                    "function_key",
                    builder.entry("type", target_builder.wrapper_type(builder, argument(builder, "dependency"))),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        statements,
        "host_key_function",
        builder.record(
            builder.entry("xx", xx_type(builder)), builder.entry("key", object_type(builder, "function_key"))
        ),
        eval_type(builder),
    )
    key_function_type = builder.call_method(argument(builder, "key"), "type", builder.tuple())
    function_implementation(
        builder,
        statements,
        "host_key_function",
        body(
            builder,
            builder.if_only(
                has_aspect(builder, xx(builder), key_function_type, "type_function_dependency_interface"),
                builder.return_(
                    aspect_call(builder, xx(builder), key_function_type, "type_function_dependency_interface", "type")
                ),
            ),
            builder.if_only(
                is_declared_function(key_function_type),
                builder.return_(aspect_call(builder, xx(builder), key_function_type, "aspect_global", "base")),
            ),
            builder.module_builder.panic(
                builder.concatenate(
                    builder.string("llvm: a function key over a non-function: "),
                    type_description(builder, key_function_type),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        statements,
        "host_function_pointer_dependency_call",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("id", target_builder.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("element", eval_type(builder)),
            builder.entry("keys", builder.list_type(object_type(builder, "function_key"))),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_function_pointer_dependency_call")
    listed_key_type = builder.call_method(builder.use("listed_key"), "type", builder.tuple())
    function_implementation(
        builder,
        statements,
        "host_function_pointer_dependency_call",
        body(
            builder,
            builder.let("module", _current_module_must(builder)),
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "element"), "aspect_pointer")),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("llvm fnptr_dep_keys element must be a pointer type, not "),
                        type_description(builder, argument(builder, "element")),
                    ),
                ),
            ),
            builder.let("element_ir", builder.call_method(builder.use("module"), "ir", argument(builder, "element"))),
            builder.let("parts", builder.list_new(string_type(builder))),
            # every dependency key's body errors are the call's, all of them together
            builder.let("__key_errors", builder.call(errors_function(builder, "collector"), builder.tuple())),
            builder.foreach(
                argument(builder, "keys"),
                "listed_key",
                builder.if_else(
                    has_aspect(builder, xx(builder), listed_key_type, "type_function_dependency_interface"),
                    builder.sequence(
                        builder.let(
                            "__cell",
                            aspect_call(
                                builder, xx(builder), listed_key_type, "type_function_dependency_interface", "cell"
                            ),
                        ),
                        builder.foreach(
                            builder.call_method(builder.use("__cell"), "errs", builder.tuple()),
                            "__error",
                            push(builder, builder.use("__key_errors"), builder.use("__error")),
                        ),
                        builder.call_method(
                            builder.use("module"),
                            "use_cell",
                            builder.record(
                                builder.entry("cell", builder.use("__cell")), builder.entry("loc", loc(builder))
                            ),
                        ),
                        push(
                            builder,
                            builder.use("parts"),
                            builder.concatenate(
                                builder.use("element_ir"),
                                builder.string(" @"),
                                aspect_call(
                                    builder,
                                    xx(builder),
                                    listed_key_type,
                                    "type_function_dependency_interface",
                                    "symbol",
                                ),
                            ),
                        ),
                    ),
                    push(
                        builder,
                        builder.use("parts"),
                        builder.concatenate(
                            builder.use("element_ir"),
                            builder.string(" "),
                            aspect_call(builder, xx(builder), listed_key_type, "aspect_global", "ref"),
                        ),
                    ),
                ),
            ),
            fail_if_any(builder, builder.use("__key_errors")),
            count_let(builder, "key_count"),
            count_loop(builder, "key_count", argument(builder, "keys")),
            builder.let(
                "array_reference",
                builder.call_method(
                    builder.use("module"),
                    "constant_once",
                    builder.record(
                        builder.entry("id", argument(builder, "id")),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry(
                            "type",
                            construct(
                                builder,
                                "type_array",
                                builder.entry("element", argument(builder, "element")),
                                builder.entry("count", builder.field(builder.use("key_count"), "value")),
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
                    _llvm_value_new(
                        builder,
                        construct(builder, "type_pointer", builder.entry("pointee", argument(builder, "element"))),
                        builder.use("array_reference"),
                    ),
                )
            ),
        ),
    )


# The module of the target's types, hooks and host functions (`module(builder, "types")`): the target module imports it
# as `type_stage` and builds the exported surface over it.
TYPES_FILE = "llvm_ir_22_types.atz"


def module(builder, part="target"):
    """The target module (`part` "target", llvm_ir_22.atz), or the module of its types (`part` "types",
    `TYPES_FILE`)."""
    inner_statements = []
    inner_statements.append(builder.let("meta", builder.import_local("meta", meta.FILE)))
    inner_statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, inner_statements)
    inner_statements.append(builder.let("elem_view", builder.import_local("elem_view", elem_view.FILE)))
    inner_statements.append(builder.let("errs", builder.import_local("errs", errs.FILE)))
    inner_statements.append(builder.let("srcmap", builder.import_local("srcmap", source_map.FILE)))
    # The architecture this build of the target is for (llvm_arch.py).
    inner_statements.append(builder.let("arch", builder.import_local("arch", llvm_arch.FILE)))
    for value_id_name in [
        "size_aspect_id",
        "alignment_aspect_id",
        "hash_aspect_id",
        "equal_aspect_id",
        "zero_aspect_id",
        "dereference_aspect_id",
        "view_aspect_id",
        "parts_aspect_id",
    ]:
        inner_statements.append(builder.let(value_id_name, builder.field(builder.use("values"), value_id_name)))
    # The SipHash key block and function are one dependency each for every program: identities minted here, once.
    inner_statements.append(builder.let("siphash_key_id", target_builder.fresh_unique(builder)))
    inner_statements.append(builder.let("siphash_function_id", target_builder.fresh_unique(builder)))
    inner_statements.append(builder.let("definer", builder.define()))
    inner_statements.append(builder.option_type_let())
    define_interface(
        builder,
        inner_statements,
        "aspect_integer",
        builder.entry("bits", int_type(builder)),
        builder.entry("signed", bool_type(builder)),
        builder.entry("min", builder.types_double()),
        builder.entry("max", builder.types_double()),
    )
    define_interface(
        builder,
        inner_statements,
        "aspect_float",
        builder.entry("bits", int_type(builder)),
        builder.entry("fmt", _format_type(builder)),
    )
    define_interface(
        builder,
        inner_statements,
        "aspect_pointer",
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
        builder,
        inner_statements,
        "aspect_array",
        builder.entry("element", eval_type(builder)),
        builder.entry("count", int_type(builder)),
    )
    define_interface(builder, inner_statements, "aspect_void")
    define_interface(builder, inner_statements, "aspect_unit")
    define_interface(builder, inner_statements, "aspect_loop")
    define_interface(builder, inner_statements, "aspect_trap")
    define_interface(
        builder,
        inner_statements,
        "aspect_global",
        builder.entry("ref", string_type(builder)),
        builder.entry("base", eval_type(builder)),
        builder.entry("mem", bool_type(builder)),
    )
    # A declared record (`record_declare`) has an identity and a name, and no fields until `record_implementation`; an
    # anonymous composite is its shape.
    define_object(
        builder,
        inner_statements,
        "composite_name",
        "llvm composite name",
        builder.record(
            builder.entry("id", target_builder.unique_type(builder)), builder.entry("name", string_type(builder))
        ),
    )
    define_interface(
        builder,
        inner_statements,
        "aspect_composite",
        builder.entry("elements", builder.list_type(eval_type(builder))),
        builder.entry("keys", builder.list_type(builder.module_builder.types_constkey())),
        builder.entry("held", _held_type(builder)),
        builder.entry(
            "named", builder.call(builder.module_builder.types_option(), object_type(builder, "composite_name"))
        ),
    )
    accessor(builder, inner_statements, "composite_name", "id", target_builder.unique_type(builder))
    accessor(builder, inner_statements, "composite_name", "name", string_type(builder))
    inner_statements.append(
        builder.let("value_source", builder.call_method_no_argument(builder.use("definer"), "union"))
    )
    for tag in ["ssa", "memory"]:
        inner_statements.append(
            builder.let(
                "source_" + tag,
                builder.call_method(
                    builder.use("value_source"),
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
        inner_statements,
        "components",
        "llvm composite of parts",
        builder.record(
            builder.entry("parts", builder.list_type(code_value_type(builder))),
            builder.entry("place", builder.call(builder.module_builder.types_option(), string_type(builder))),
        ),
    )
    accessor(builder, inner_statements, "components", "parts", builder.list_type(code_value_type(builder)))
    accessor(
        builder,
        inner_statements,
        "components",
        "place",
        builder.call(builder.module_builder.types_option(), string_type(builder)),
    )
    inner_statements.append(
        builder.let(
            "source_components",
            builder.call_method(
                builder.use("value_source"),
                "variant",
                builder.record(
                    builder.entry("tag", builder.string("comps")),
                    builder.entry("type_ref", object_type(builder, "components")),
                ),
            ),
        )
    )
    # A composite binding's part being bound: stored at its slot within the composite's (`_llvm_value_slot`).
    inner_statements.append(
        builder.let(
            "source_slot",
            builder.call_method(
                builder.use("value_source"),
                "variant",
                builder.record(
                    builder.entry("tag", builder.string("slot")), builder.entry("type_ref", string_type(builder))
                ),
            ),
        )
    )
    define_object(
        builder,
        inner_statements,
        "llvm_value",
        "llvm value",
        builder.record(
            builder.entry("type", eval_type(builder)),
            builder.entry("source", object_type(builder, "value_source")),
            # memory reached through a pointer or a global (or a part of such a place) whose values drop
            # (`host_memory_place`): it refuses to be read whole
            builder.entry("raw_place", bool_type(builder)),
        ),
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("llvm_value"),
            builder.field(builder.use("values"), "retag"),
            builder.entry(
                "retag",
                construct(
                    builder,
                    "llvm_value",
                    builder.entry("type", builder.use("arg")),
                    builder.entry("source", inner_field(builder, "source")),
                    builder.entry("raw_place", inner_field(builder, "raw_place")),
                ),
            ),
        )
    )
    # Taken out of its place (values.atz's `element_take`): the same value, no longer a raw place.
    inner_statements.append(
        builder.implement_interface(
            builder.use("llvm_value"),
            builder.field(builder.use("values"), "taken"),
            builder.entry(
                "taken",
                construct(
                    builder,
                    "llvm_value",
                    builder.entry("type", inner_field(builder, "type")),
                    builder.entry("source", inner_field(builder, "source")),
                    builder.entry("raw_place", bool_false(builder)),
                ),
            ),
        )
    )
    define_object(
        builder,
        inner_statements,
        "llvm_field",
        "llvm field",
        builder.record(
            builder.entry("key", builder.module_builder.types_constkey()), builder.entry("type", eval_type(builder))
        ),
    )
    define_object(
        builder,
        inner_statements,
        "struct_tail",
        "llvm struct tail",
        # `views`: the tail data viewed as each keyed type; `next`: the key reading the address past the tail (the
        # struct's end), both resolved as the struct's own fields are; `after`: the key of the field the tail
        # follows; `len`: the field key path to the tail's byte length; `align`: the tail's alignment.
        builder.record(
            builder.entry("views", builder.list_type(object_type(builder, "llvm_field"))),
            builder.entry("next", builder.module_builder.types_constkey()),
            builder.entry("after", builder.module_builder.types_constkey()),
            builder.entry("len", builder.list_type(builder.module_builder.types_constkey())),
            builder.entry("align", int_type(builder)),
        ),
    )
    define_interface(
        builder,
        inner_statements,
        "aspect_struct",
        builder.entry("name", string_type(builder)),
        builder.entry("fields", builder.list_type(object_type(builder, "llvm_field"))),
        builder.entry("tail", _struct_tail_option_type(builder)),
    )
    # the mark of a coroutine frame type (`type_frame`, `_frame_type`): a struct-shaped type whose values are places
    # only, kept out of registers by `_frame_refuse`
    define_interface(builder, inner_statements, "aspect_frame")
    define_interface(
        builder,
        inner_statements,
        "aspect_function",
        builder.entry("parameters", builder.list_type(eval_type(builder))),
        builder.entry("return_type", eval_type(builder)),
        builder.entry("variadic", bool_type(builder)),
        builder.entry("throws", exception.optional_type(builder)),
    )
    define_object(
        builder,
        inner_statements,
        "global_definition",
        "llvm global",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("init", string_type(builder)),
        ),
    )
    define_object(
        builder,
        inner_statements,
        "function_slot",
        "llvm function slot",
        builder.record(builder.entry("name", string_type(builder)), builder.entry("type", eval_type(builder))),
    )
    define_object(
        builder,
        inner_statements,
        "llvm_label",
        "llvm label",
        builder.record(builder.entry("key", builder.types_jump_key()), builder.entry("name", string_type(builder))),
    )
    inner_statements.append(
        builder.let("instruction_kind", builder.call_method_no_argument(builder.use("definer"), "union"))
    )
    _define_instruction_variant(
        builder, inner_statements, "label", builder.record(builder.entry("name", string_type(builder)))
    )
    _define_instruction_variant(
        builder, inner_statements, "br", builder.record(builder.entry("name", string_type(builder)))
    )
    _define_instruction_variant(
        builder,
        inner_statements,
        "br_conditional",
        builder.record(
            builder.entry("condition", _llvm_value_type(builder)),
            builder.entry("label_true", string_type(builder)),
            builder.entry("label_false", string_type(builder)),
        ),
    )
    _define_instruction_variant(
        builder,
        inner_statements,
        "switch",
        builder.record(
            builder.entry("value", _llvm_value_type(builder)),
            builder.entry("default", string_type(builder)),
            builder.entry(
                "cases",
                builder.list_type(
                    builder.record(
                        builder.entry("value", string_type(builder)), builder.entry("label", string_type(builder))
                    )
                ),
            ),
        ),
    )
    _define_instruction_variant(
        builder,
        inner_statements,
        "binary_operator",
        builder.record(
            builder.entry("result", _llvm_value_type(builder)),
            builder.entry("operator", string_type(builder)),
            builder.entry("left", _llvm_value_type(builder)),
            builder.entry("right", _llvm_value_type(builder)),
        ),
    )
    _define_instruction_variant(
        builder,
        inner_statements,
        "compare",
        builder.record(
            builder.entry("result", _llvm_value_type(builder)),
            builder.entry("operator", string_type(builder)),
            builder.entry("left", _llvm_value_type(builder)),
            builder.entry("right", _llvm_value_type(builder)),
        ),
    )
    _define_instruction_variant(
        builder,
        inner_statements,
        "unary_operator",
        builder.record(
            builder.entry("result", _llvm_value_type(builder)),
            builder.entry("operator", string_type(builder)),
            builder.entry("operand", _llvm_value_type(builder)),
        ),
    )
    _define_instruction_variant(
        builder,
        inner_statements,
        "convert",
        builder.record(
            builder.entry("result", _llvm_value_type(builder)),
            builder.entry("operator", string_type(builder)),
            builder.entry("operand", _llvm_value_type(builder)),
            builder.entry("to", eval_type(builder)),
        ),
    )
    # The atomic forms (`atomic_function`): an ordering is one of `ATOMIC_ORDERINGS` (checked where the callable is
    # called), `align` the operand type's byte size (an atomic access names its alignment).
    _define_instruction_variant(
        builder,
        inner_statements,
        "atomic_load",
        builder.record(
            builder.entry("result", _llvm_value_type(builder)),
            builder.entry("ptr", string_type(builder)),
            builder.entry("ordering", string_type(builder)),
            builder.entry("align", int_type(builder)),
        ),
    )
    _define_instruction_variant(
        builder,
        inner_statements,
        "atomic_store",
        builder.record(
            builder.entry("value", _llvm_value_type(builder)),
            builder.entry("ptr", string_type(builder)),
            builder.entry("ordering", string_type(builder)),
            builder.entry("align", int_type(builder)),
        ),
    )
    _define_instruction_variant(
        builder,
        inner_statements,
        "atomicrmw",
        builder.record(
            builder.entry("result", _llvm_value_type(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("ptr", string_type(builder)),
            builder.entry("value", _llvm_value_type(builder)),
            builder.entry("ordering", string_type(builder)),
            builder.entry("align", int_type(builder)),
        ),
    )
    # `aggregate` is the register of the `{T, i1}` pair the instruction yields; `result` receives its value (the old
    # one)
    _define_instruction_variant(
        builder,
        inner_statements,
        "cmpxchg",
        builder.record(
            builder.entry("result", _llvm_value_type(builder)),
            builder.entry("aggregate", string_type(builder)),
            builder.entry("ptr", string_type(builder)),
            builder.entry("compare", _llvm_value_type(builder)),
            builder.entry("new", _llvm_value_type(builder)),
            builder.entry("success", string_type(builder)),
            builder.entry("failure", string_type(builder)),
            builder.entry("align", int_type(builder)),
        ),
    )
    _define_instruction_variant(
        builder, inner_statements, "fence", builder.record(builder.entry("ordering", string_type(builder)))
    )
    _define_instruction_variant(
        builder,
        inner_statements,
        "load",
        builder.record(
            builder.entry("result", _llvm_value_type(builder)), builder.entry("pointer", string_type(builder))
        ),
    )
    _define_instruction_variant(
        builder,
        inner_statements,
        "store",
        builder.record(
            builder.entry("value", _llvm_value_type(builder)), builder.entry("pointer", string_type(builder))
        ),
    )
    _define_instruction_variant(
        builder,
        inner_statements,
        "getelementptr",
        builder.record(
            builder.entry("result", _llvm_value_type(builder)),
            builder.entry("base", eval_type(builder)),
            builder.entry("pointer", string_type(builder)),
            builder.entry("indices", builder.list_type(object_type(builder, "llvm_value"))),
        ),
    )
    _define_instruction_variant(
        builder,
        inner_statements,
        "insertvalue",
        builder.record(
            builder.entry("result", _llvm_value_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry(
                "aggregate", builder.call(builder.module_builder.types_option(), object_type(builder, "llvm_value"))
            ),
            builder.entry("value", _llvm_value_type(builder)),
            builder.entry("index", int_type(builder)),
        ),
    )
    _define_instruction_variant(
        builder,
        inner_statements,
        "extractvalue",
        builder.record(
            builder.entry("result", _llvm_value_type(builder)),
            builder.entry("aggregate", _llvm_value_type(builder)),
            builder.entry("index", int_type(builder)),
        ),
    )
    _define_instruction_variant(
        builder,
        inner_statements,
        "call",
        builder.record(
            builder.entry("result", builder.call(builder.module_builder.types_option(), _llvm_value_type(builder))),
            builder.entry("function", _llvm_value_type(builder)),
            builder.entry("arguments", builder.list_type(object_type(builder, "llvm_value"))),
        ),
    )
    _define_instruction_variant(
        builder,
        inner_statements,
        "ret",
        builder.record(
            builder.entry(
                "value", builder.call(builder.module_builder.types_option(), object_type(builder, "llvm_value"))
            )
        ),
    )
    _define_instruction_variant(builder, inner_statements, "trap", builder.tuple())
    # A coroutine body's suspension point `state` (its state number): `coroutine_at` splits the body there; a plain
    # function refuses it.
    _define_instruction_variant(
        builder, inner_statements, "suspend", builder.record(builder.entry("state", int_type(builder)))
    )
    # Exceptions (exception.py): `throw` raises `exception` out of the function (the ABI aggregate, lowered by the
    # function compile); `exception_check` follows a call of a throwing callee: `flag` set means `exception` was thrown
    # (resolved by `guarded` into a transfer to a landing, or lowered into a `throw`).
    _define_instruction_variant(
        builder, inner_statements, "throw", builder.record(builder.entry("exception", _llvm_value_type(builder)))
    )
    _define_instruction_variant(
        builder,
        inner_statements,
        "exception_check",
        builder.record(
            builder.entry("flag", _llvm_value_type(builder)), builder.entry("exception", _llvm_value_type(builder))
        ),
    )
    # A constrained float operation (only in a strict function): `@llvm.experimental.constrained.<name>` of `arguments`
    # and the `metadata` operands (rounding, exception behavior, or a comparison's predicate), yielding `return_type`.
    _define_instruction_variant(
        builder,
        inner_statements,
        "float_constrained",
        builder.record(
            builder.entry("result", _llvm_value_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("return_type", eval_type(builder)),
            builder.entry("arguments", builder.list_type(object_type(builder, "llvm_value"))),
            builder.entry("metadata", builder.list_type(string_type(builder))),
        ),
    )
    # A call of inline asm (`callee` its `asm sideeffect "<text>", "<constraints>"` spelling): the arguments at the
    # `indirect` positions are pointers passed with their pointee as `elementtype` (an indirect `*m` constraint).
    _define_instruction_variant(
        builder,
        inner_statements,
        "asm",
        builder.record(
            builder.entry("result", builder.call(builder.module_builder.types_option(), _llvm_value_type(builder))),
            builder.entry("return_type", eval_type(builder)),
            builder.entry("callee", string_type(builder)),
            builder.entry("arguments", builder.list_type(object_type(builder, "llvm_value"))),
            builder.entry("indirect", builder.list_type(int_type(builder))),
        ),
    )
    inner_statements.append(
        builder.let("dependency_kind", builder.call_method_no_argument(builder.use("definer"), "union"))
    )
    inner_statements.append(
        builder.let(
            "dependency_extern",
            builder.call_method(
                builder.use("dependency_kind"),
                "variant",
                builder.record(
                    builder.entry("tag", builder.string("extern")),
                    builder.entry(
                        "type_ref",
                        builder.record(
                            builder.entry("name", string_type(builder)),
                            builder.entry("type", eval_type(builder)),
                            builder.entry("attributes", string_type(builder)),
                            builder.entry("meta", builder.list_type(builder.field(builder.use("meta"), "other_type"))),
                        ),
                    ),
                ),
            ),
        )
    )
    inner_statements.append(
        builder.let(
            "dependency_library",
            builder.call_method(
                builder.use("dependency_kind"),
                "variant",
                builder.record(
                    builder.entry("tag", builder.string("library")),
                    builder.entry("type_ref", builder.record(builder.entry("name", string_type(builder)))),
                ),
            ),
        )
    )
    define_object(
        builder,
        inner_statements,
        "dependency",
        "llvm dependency",
        builder.record(builder.entry("kind", object_type(builder, "dependency_kind"))),
    )
    accessor(builder, inner_statements, "dependency", "kind", object_type(builder, "dependency_kind"))
    inner_statements.append(
        builder.let("metadata_kind", builder.call_method_no_argument(builder.use("definer"), "union"))
    )
    inner_statements.append(
        builder.let(
            "metadata_dependency",
            builder.call_method(
                builder.use("metadata_kind"),
                "variant",
                builder.record(
                    builder.entry("tag", builder.string("dependency")),
                    builder.entry(
                        "type_ref", builder.record(builder.entry("dependency", object_type(builder, "dependency")))
                    ),
                ),
            ),
        )
    )
    inner_statements.append(
        builder.let(
            "metadata_other",
            builder.call_method(
                builder.use("metadata_kind"),
                "variant",
                builder.record(
                    builder.entry("tag", builder.string("other")),
                    builder.entry("type_ref", builder.field(builder.use("meta"), "other_type")),
                ),
            ),
        )
    )
    define_object(
        builder,
        inner_statements,
        "metadata",
        "llvm metadata",
        builder.record(builder.entry("kind", object_type(builder, "metadata_kind"))),
    )
    accessor(builder, inner_statements, "metadata", "kind", object_type(builder, "metadata_kind"))
    _define_instruction_variant(
        builder,
        inner_statements,
        "metadata",
        builder.record(builder.entry("metadata", object_type(builder, "metadata"))),
    )
    define_object(
        builder,
        inner_statements,
        "instruction",
        "llvm instruction",
        builder.record(
            builder.entry("kind", object_type(builder, "instruction_kind")),
            builder.entry("loc", _loc_option_type(builder)),
        ),
    )
    define_interface(builder, inner_statements, "instruction_interface")
    define_interface(builder, inner_statements, "global_definition_interface")
    define_interface(builder, inner_statements, "function_slot_interface")
    define_interface(builder, inner_statements, "llvm_module_interface")
    define_interface(builder, inner_statements, "llvm_label_interface")
    define_interface(builder, inner_statements, "llvm_field_interface")
    define_object(
        builder,
        inner_statements,
        "llvm_code",
        "llvm code",
        builder.record(builder.entry("insts", builder.list_type(object_type(builder, "instruction")))),
    )
    inner_statements.append(
        builder.implement_interface(builder.use("llvm_code"), builder.module_builder.builtin("eval", "code_dyn"))
    )
    method(
        builder,
        inner_statements,
        "llvm_code",
        "insts",
        builder.tuple(),
        builder.list_type(object_type(builder, "instruction")),
        inner_field(builder, "insts"),
    )
    # A function dependency's cell (its unit an `compiled_function`) and a builder's use of one (target_builder).
    target_builder.dependency_cell(builder, inner_statements, "dependency_cell", "llvm dependency cell")
    # The module's record of the function dependencies whose body failed to compile (`fails`, one per module, made
    # with the SipHash cell and given to every dependency factory with it): a dependency's errors are reported at
    # its first use, and `dependencies_check` reports every recorded one at once (a library's coverage, unused ones
    # too).
    define_object(
        builder,
        inner_statements,
        "failed_dependencies",
        "llvm failed dependencies",
        builder.record(builder.entry("cells", builder.list_type(object_type(builder, "dependency_cell")))),
    )
    method(
        builder,
        inner_statements,
        "failed_dependencies",
        "add",
        object_type(builder, "dependency_cell"),
        builder.tuple(),
        builder.sequence(
            push(builder, inner_field(builder, "cells"), builder.use("arg")), builder.return_(builder.tuple())
        ),
    )
    method(
        builder,
        inner_statements,
        "failed_dependencies",
        "cells",
        builder.tuple(),
        builder.list_type(object_type(builder, "dependency_cell")),
        inner_field(builder, "cells"),
    )
    target_builder.define_record(
        builder,
        inner_statements,
        "dependency_use",
        "llvm dependency use",
        [("cell", target_builder.object_type(builder, "dependency_cell")), ("loc", target_builder.loc_type(builder))],
    )
    # A compiled function (a unit), rendered when it was defined (`define_function`): `head` the define line up to its
    # `!dbg` (linkage, result, symbol, parameters, attributes), `lines` the body's text (allocas, then the
    # instructions), `locs` + `runs` the location each line's `!dbg` names, run-length encoded (`_rendered_lets`;
    # the assembler resolves the frames and numbers the debug nodes); with `needs`, the builder (an `unit_needs`, as an
    # `eval.value`) it was compiled in: the structs, globals, constants, externs and dependency cells its lines refer
    # to. Text and the primitive lists export as a few artifacts, whatever the body's size.
    target_builder.define_record(
        builder,
        inner_statements,
        "compiled_function",
        "llvm function",
        [
            ("symbol", string_type(builder)),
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
    # constants, externs and libraries, the units of its builder and the dependency cells it uses. Plain data: a
    # dependency exports it with its unit.
    define_object(
        builder,
        inner_statements,
        "unit_needs",
        "llvm needs",
        builder.record(
            builder.entry("id", target_builder.unique_type(builder)),
            builder.entry("structs", builder.list_type(eval_type(builder))),
            builder.entry("globals", builder.list_type(object_type(builder, "global_definition"))),
            builder.entry("constants", builder.list_type(object_type(builder, "global_definition"))),
            builder.entry("meta", builder.list_type(object_type(builder, "metadata"))),
            builder.entry("funcs", builder.list_type(object_type(builder, "compiled_function"))),
            builder.entry("uses", builder.list_type(object_type(builder, "dependency_use"))),
        ),
    )
    for field_name, field_type in [
        ("id", target_builder.unique_type(builder)),
        ("structs", builder.list_type(eval_type(builder))),
        ("globals", builder.list_type(object_type(builder, "global_definition"))),
        ("constants", builder.list_type(object_type(builder, "global_definition"))),
        ("meta", builder.list_type(object_type(builder, "metadata"))),
        ("funcs", builder.list_type(object_type(builder, "compiled_function"))),
        ("uses", builder.list_type(object_type(builder, "dependency_use"))),
    ]:
        accessor(builder, inner_statements, "unit_needs", field_name, field_type)
    # An `llvm_module` is a function builder (what a function body compiles into: its counters, slots, labels and the
    # items it needs) and, for the one made by `llvm.new()`, the assembler of the application: `render` collects
    # the units reachable from its `funcs` through their needs and renders them once.
    define_object(
        builder,
        inner_statements,
        "llvm_module",
        "llvm module",
        builder.record(
            builder.entry("id", target_builder.unique_type(builder)),
            builder.entry("n", int_type(builder)),
            builder.entry("xx", builder.call(builder.module_builder.types_option(), builder.types_expr_context())),
            builder.entry("structs", builder.list_type(eval_type(builder))),
            builder.entry("struct_lines", builder.list_type(string_type(builder))),
            builder.entry("meta", builder.list_type(object_type(builder, "metadata"))),
            builder.entry("dependency_keys", builder.list_type(string_type(builder))),
            builder.entry("globals", builder.list_type(object_type(builder, "global_definition"))),
            builder.entry("constants", builder.list_type(object_type(builder, "global_definition"))),
            builder.entry("slots", builder.list_type(object_type(builder, "function_slot"))),
            builder.entry("funcs", builder.list_type(object_type(builder, "compiled_function"))),
            builder.entry("uses", builder.list_type(object_type(builder, "dependency_use"))),
            # the SipHash function's cell (identities minted once, with this module), compiled when this module did
            builder.entry("siphash_cell", object_type(builder, "dependency_cell")),
            # The slot carrying an exception into each landing, by the landing's label (exception.py), and the drop glue
            # of each coroutine suspension point, by its state number (coroutine.py).
            builder.entry("exception_slots", builder.map_type(string_type(builder), string_type(builder))),
            # The slot carrying a block's result into its landing, by the landing's label (`exit`/`land`).
            builder.entry("exit_slots", builder.map_type(string_type(builder), string_type(builder))),
            builder.entry("suspends", builder.map_type(string_type(builder), code_type(builder))),
            builder.entry("labels", builder.list_type(object_type(builder, "llvm_label"))),
            # Debug info: the frame table, the metadata nodes (`!<index> = <node>`; the first six are the compile
            # unit, flags, file and subroutine type), the DILocation node of each (frame, subprogram) pair, and the
            # subprogram node of the function whose body is being rendered.
            builder.entry("frames", builder.field(builder.use("srcmap"), "table_type")),
            builder.entry("debug_nodes", builder.list_type(string_type(builder))),
            builder.entry("debug_keys", builder.map_type(string_type(builder), builder.module_builder.types_int_box())),
            builder.entry("subprogram", int_type(builder)),
            # While a strict function's body compiles (`llvm_module.function_at`; `define_function` renders it strict).
            builder.entry("strict", bool_type(builder)),
        ),
    )
    # `function_result`: the declared result type of the function whose body is compiled with it (none for module code).
    define_object(
        builder,
        inner_statements,
        "llvm_target",
        "llvm target",
        builder.record(
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry(
                "function_result",
                builder.call(builder.module_builder.types_option(), builder.module_builder.eval_type()),
            ),
        ),
    )
    # the function compile a context stands for: its builder's identity (the module's for module code)
    define_object(
        builder,
        inner_statements,
        "ir_context",
        "llvm ir rendering context",
        builder.record(
            builder.entry("xx", xx_type(builder)), builder.entry("module", _llvm_module_option_type(builder))
        ),
    )
    inner_statements.append(
        builder.let("aspect_llvm_type", builder.call_method_no_argument(builder.use("definer"), "interface"))
    )
    inner_statements.append(builder.interface_implementation(builder.use("aspect_llvm_type"), True))
    inner_statements.append(
        builder.let(
            "aspect_llvm_type_id", builder.call_method_no_argument(builder.use("aspect_llvm_type"), "aspect_id")
        )
    )
    inner_statements.append(
        builder.call_method(
            builder.use("aspect_llvm_type"),
            "func",
            builder.record(
                builder.entry("name", builder.string("ir")),
                builder.entry("arg", object_type(builder, "ir_context")),
                builder.entry("ret", builder.option_type_some(string_type(builder))),
                builder.entry("exception_type", builder.module_builder.option_none_type()),
            ),
        )
    )
    inner_statements.append(
        builder.call_method(
            builder.use("aspect_llvm_type"),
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
        inner_statements,
        "llvm_binding",
        "llvm binding",
        builder.record(builder.entry("type", eval_type(builder)), builder.entry("ptr", string_type(builder))),
    )
    target_builder.composite_binding(
        builder,
        inner_statements,
        "llvm_",
        lambda type_, uses, place: _llvm_value_components_at(
            builder, type_, uses, builder.option_some(string_type(builder), place)
        ),
        string_type(builder),
    )
    # A parameter's slot, handed to the parameter type's `initial_bind` to make the binding over it.
    # `parts`: the slots of the components of a composite whose components drop (geps into `ptr`, made in the
    # prologue), which its `initial_bind` binds part by part; empty otherwise.
    define_object(
        builder,
        inner_statements,
        "parameter_slot",
        "llvm slot",
        builder.record(
            builder.entry("type", eval_type(builder)),
            builder.entry("ptr", string_type(builder)),
            builder.entry("parts", builder.list_type(object_type(builder, "parameter_slot"))),
        ),
    )
    inner_statements.append(
        builder.implement_interface(builder.use("parameter_slot"), builder.module_builder.eval_binding_slot())
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("parameter_slot"),
            builder.field(builder.use("values"), "retag_slot"),
            builder.entry(
                "retag_slot",
                construct(
                    builder,
                    "parameter_slot",
                    builder.entry("type", builder.use("arg")),
                    builder.entry("ptr", inner_field(builder, "ptr")),
                    builder.entry("parts", inner_field(builder, "parts")),
                ),
            ),
        )
    )
    define_object(builder, inner_statements, "binding_empty", "llvm empty binding", builder.tuple())
    define_object(builder, inner_statements, "type_unit", "llvm unit", builder.tuple())
    define_object(
        builder,
        inner_statements,
        "type_integer",
        "llvm int type",
        builder.record(
            builder.entry("bits", int_type(builder)),
            builder.entry("signed", bool_type(builder)),
            builder.entry("min", builder.types_double()),
            builder.entry("max", builder.types_double()),
        ),
    )
    # a float type: its format (`_format_type`: the target's own f32 and f64, an architecture extension's further ones)
    define_object(
        builder,
        inner_statements,
        "type_float",
        "llvm float type",
        builder.record(builder.entry("fmt", _format_type(builder))),
    )
    define_object(
        builder,
        inner_statements,
        "type_pointer",
        "llvm pointer type",
        builder.record(builder.entry("pointee", eval_type(builder))),
    )
    define_object(
        builder,
        inner_statements,
        "type_array",
        "llvm array type",
        builder.record(builder.entry("element", eval_type(builder)), builder.entry("count", int_type(builder))),
    )
    define_object(
        builder,
        inner_statements,
        "type_struct",
        "llvm struct type",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("fields", builder.list_type(object_type(builder, "llvm_field"))),
            builder.entry("tail", _struct_tail_option_type(builder)),
        ),
    )
    # a coroutine's frame (coroutine.py `split_tail`): the struct `%<name>` (`aspect_struct`: its fields, no tail) under
    # a type of its own whose values are places and never registers (`_frame_type`)
    define_object(
        builder,
        inner_statements,
        "type_frame",
        "llvm coroutine frame type",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("fields", builder.list_type(object_type(builder, "llvm_field"))),
        ),
    )
    define_object(
        builder,
        inner_statements,
        "type_function",
        "llvm function type",
        builder.record(
            builder.entry("parameters", builder.list_type(eval_type(builder))),
            builder.entry("return_type", eval_type(builder)),
            builder.entry("variadic", bool_type(builder)),
            builder.entry("throws", exception.optional_type(builder)),
        ),
    )
    define_object(builder, inner_statements, "type_void", "llvm void type", builder.tuple())
    define_object(
        builder,
        inner_statements,
        "type_composite",
        "llvm composite type",
        builder.record(
            builder.entry("elements", builder.list_type(eval_type(builder))),
            builder.entry("keys", builder.list_type(builder.module_builder.types_constkey())),
            builder.entry("held", _held_type(builder)),
            builder.entry(
                "named", builder.call(builder.module_builder.types_option(), object_type(builder, "composite_name"))
            ),
            builder.entry("impl", bool_type(builder)),
        ),
    )
    # `range(element)(n)`: a value iterated with foreach; its representation is the tuple (next, end, current) of
    # the element type, its methods the iterator protocol (`iter`, `step`, `get`).
    target_builder.handle_type(
        builder,
        inner_statements,
        "type_range",
        "aspect_range",
        "range",
        [("element", eval_type(builder)), ("under", eval_type(builder))],
        {},
        RANGE_METHODS,
        under="under",
        from_under=True,
        description_expression=builder.concatenate(
            builder.string("range("),
            interface_call_no_argument(builder, eval_type(builder), "desc", inner_field(builder, "element")),
            builder.string(")"),
        ),
        identity="element",
    )
    define_object(builder, inner_statements, "type_loop", "llvm loop type", builder.tuple())
    define_object(builder, inner_statements, "type_trap", "llvm trap", builder.tuple())
    define_object(
        builder,
        inner_statements,
        "type_global",
        "llvm global type",
        _global_inner_type(builder),
    )
    define_object(
        builder,
        inner_statements,
        "type_extern",
        "llvm extern function type",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("base", eval_type(builder)),
            builder.entry("libraries", builder.list_type(string_type(builder))),
            # further IR attributes of its declaration (an architecture extension's), and the metadata (`other`) a use
            # of it adds to the module (once)
            builder.entry("attributes", string_type(builder)),
            builder.entry("meta", builder.list_type(builder.field(builder.use("meta"), "other_type"))),
        ),
    )
    define_interface(
        builder,
        inner_statements,
        "aspect_extern",
        builder.entry("name", string_type(builder)),
        builder.entry("base", eval_type(builder)),
    )
    define_object(
        builder,
        inner_statements,
        "type_asm",
        "llvm inline asm type",
        builder.record(
            builder.entry("id", target_builder.unique_type(builder)),
            builder.entry("text", string_type(builder)),
            builder.entry("constraints", string_type(builder)),
            builder.entry("base", eval_type(builder)),
            builder.entry("indirect", builder.list_type(int_type(builder))),
        ),
    )
    define_interface(builder, inner_statements, "aspect_asm", builder.entry("id", target_builder.unique_type(builder)))
    define_object(
        builder,
        inner_statements,
        "type_atomic",
        "llvm atomic type",
        builder.record(
            builder.entry("id", target_builder.unique_type(builder)),
            builder.entry("kind", string_type(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("ordering", string_type(builder)),
            builder.entry("failure", string_type(builder)),
            builder.entry("base", eval_type(builder)),
        ),
    )
    define_interface(
        builder, inner_statements, "aspect_atomic", builder.entry("id", target_builder.unique_type(builder))
    )
    _function_definition(
        builder,
        inner_statements,
        "host_ir",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("module", _llvm_module_option_type(builder)),
            builder.entry("type", eval_type(builder)),
        ),
        string_type(builder),
    )
    _function_definition(
        builder,
        inner_statements,
        "host_parameters_ir",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("module", _llvm_module_option_type(builder)),
            builder.entry("type", eval_type(builder)),
        ),
        string_type(builder),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_ir",
        body(
            builder,
            builder.let(
                "lk",
                aspect_lookup(
                    builder, xx(builder), argument(builder, "type"), lowered_object_type(builder, "aspect_llvm_type")
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("lk"), "is_some")),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("llvm: not an llvm type: "),
                        interface_call_no_argument(
                            builder, builder.module_builder.eval_type(), "desc", argument(builder, "type")
                        ),
                    )
                ),
            ),
            builder.return_(
                interface_call(
                    builder,
                    lowered_object_type(builder, "aspect_llvm_type"),
                    "ir",
                    builder.field(builder.use("lk"), "value"),
                    construct(
                        builder,
                        "ir_context",
                        builder.entry("xx", xx(builder)),
                        builder.entry("module", argument(builder, "module")),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_parameters_ir",
        body(
            builder,
            builder.let("parts", builder.list_new(string_type(builder))),
            builder.foreach(
                lowered_interface_call_no_argument(
                    builder,
                    "aspect_function",
                    "parameters",
                    aspect_of(builder, xx(builder), argument(builder, "type"), "aspect_function"),
                ),
                "p",
                push(
                    builder,
                    builder.use("parts"),
                    _host_ir_call(builder, xx(builder), argument(builder, "module"), builder.use("p")),
                ),
            ),
            builder.if_only(
                lowered_interface_call_no_argument(
                    builder,
                    "aspect_function",
                    "variadic",
                    aspect_of(builder, xx(builder), argument(builder, "type"), "aspect_function"),
                ),
                push(builder, builder.use("parts"), builder.string("...")),
            ),
            builder.return_(builder.join(builder.use("parts"), ", ")),
        ),
    )
    _function_definition(
        builder, inner_statements, "host_instructions", code_type(builder), _instructions_type(builder)
    )
    _function_definition(builder, inner_statements, "host_code", _instructions_type(builder), code_type(builder))
    _function_definition(
        builder,
        inner_statements,
        "host_exit_slot",
        builder.record(
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("label", string_type(builder)),
            builder.entry("type", eval_type(builder)),
        ),
        string_type(builder),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_exit_slot",
        body(
            builder,
            builder.let("slots", builder.call_method(argument(builder, "module"), "exit_slots", builder.tuple())),
            builder.if_only(
                builder.call_method(builder.use("slots"), "has", argument(builder, "label")),
                return_method(builder, builder.call_method(builder.use("slots"), "get", argument(builder, "label"))),
            ),
            builder.let(
                "exit_slot", builder.call_method(argument(builder, "module"), "slot", argument(builder, "type"))
            ),
            builder.call_method(
                builder.use("slots"), "put", builder.tuple(argument(builder, "label"), builder.use("exit_slot"))
            ),
            builder.return_(builder.use("exit_slot")),
        ),
    )
    # The exception host functions (the ABI result type the renderer and the function compile ask for).
    exception.host_definitions(builder, inner_statements)
    inner_statements.append(
        builder.let("host_append_definition", builder.define_function(builder.use("definer"), "llvm.host_append"))
    )
    inner_statements.append(builder.let("host_append", builder.field(builder.use("host_append_definition"), "func")))
    builder.function_signatures["host_append"] = [
        builder.record(builder.entry("out", _instructions_type(builder)), builder.entry("code", code_type(builder))),
        builder.option_type_none(),
        builder.option_type_none(),
    ]
    _function_definition(
        builder,
        inner_statements,
        "host_is_llvm",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("cv", code_value_type(builder))),
        builder.module_builder.types_bool(),
    )
    _function_definition(
        builder,
        inner_statements,
        "host_holds_frame",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("type", eval_type(builder))),
        builder.module_builder.types_bool(),
    )
    _function_definition(
        builder,
        inner_statements,
        "host_memory_place",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("pointer", string_type(builder)),
            builder.entry("within", builder.module_builder.types_bool()),
        ),
        _llvm_value_type(builder),
    )
    _composite_definitions(builder, inner_statements)
    _union_definitions(builder, inner_statements)
    _function_definition(
        builder,
        inner_statements,
        "host_ssa",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_ssa")
    _function_definition(
        builder,
        inner_statements,
        "host_materialize",
        builder.record(
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    _function_definition(
        builder,
        inner_statements,
        "host_settle",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    _function_definition(
        builder,
        inner_statements,
        "host_view",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_view")
    _function_definition(
        builder,
        inner_statements,
        "host_parameter_plain",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("slot", object_type(builder, "parameter_slot")),
            builder.entry("type", eval_type(builder)),
        ),
        builder.module_builder.eval_binding(),
    )
    _function_definition(
        builder,
        inner_statements,
        "host_parameter_slot",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("ptr", string_type(builder)),
            builder.entry("out", builder.list_type(object_type(builder, "instruction"))),
        ),
        object_type(builder, "parameter_slot"),
    )
    function_fails(builder, "host_settle")
    _function_definition(
        builder,
        inner_statements,
        "host_operand",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_operand")
    _function_definition(
        builder,
        inner_statements,
        "host_is_unit",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("cv", code_value_type(builder))),
        builder.module_builder.types_bool(),
    )
    _function_definition(
        builder,
        inner_statements,
        "host_set",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("self", code_value_type(builder)),
            builder.entry("value", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_set")
    _function_definition(
        builder,
        inner_statements,
        "host_binary_operator",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("a", code_value_type(builder)),
            builder.entry("b", code_value_type(builder)),
            builder.entry("result", eval_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_binary_operator")
    _function_definition(
        builder,
        inner_statements,
        "host_compare",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("a", code_value_type(builder)),
            builder.entry("b", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_compare")
    _function_definition(
        builder,
        inner_statements,
        "host_unary_operator",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("a", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_unary_operator")
    _function_definition(
        builder,
        inner_statements,
        "host_store_new",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_store_new")
    _function_definition(
        builder,
        inner_statements,
        "host_bind_parts",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        builder.module_builder.types_bind_result(),
    )
    function_fails(builder, "host_bind_parts")
    _function_definition(
        builder,
        inner_statements,
        "host_convert",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("a", code_value_type(builder)),
            builder.entry("to", eval_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_convert")
    _function_definition(
        builder,
        inner_statements,
        "host_getelementptr",
        builder.record(
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("base", eval_type(builder)),
            builder.entry("ptr", string_type(builder)),
            builder.entry("idx", builder.list_type(object_type(builder, "llvm_value"))),
        ),
        code_value_type(builder),
    )
    _function_definition(
        builder,
        inner_statements,
        "host_retag",
        builder.record(
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("cv", code_value_type(builder)),
            builder.entry("type", eval_type(builder)),
        ),
        code_value_type(builder),
    )
    _function_definition(
        builder,
        inner_statements,
        "host_literal",
        builder.record(
            builder.entry("loc", loc_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("ref", string_type(builder)),
        ),
        code_value_type(builder),
    )
    _function_definition(
        builder,
        inner_statements,
        "host_getelementptr_field",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("struct_type", eval_type(builder)),
            builder.entry("ptr", string_type(builder)),
            builder.entry("key", builder.module_builder.types_constkey()),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_getelementptr_field")
    _function_definition(
        builder,
        inner_statements,
        "host_tail_view",
        builder.record(
            builder.entry("tail", object_type(builder, "struct_tail")),
            builder.entry("key", builder.module_builder.types_constkey()),
        ),
        builder.call(builder.module_builder.types_option(), eval_type(builder)),
    )
    _function_definition(
        builder,
        inner_statements,
        "host_getelementptr_tail",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("struct_type", eval_type(builder)),
            builder.entry("ptr", string_type(builder)),
            builder.entry("key", builder.module_builder.types_constkey()),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_getelementptr_tail")
    _function_definition(
        builder,
        inner_statements,
        "host_getelementptr_index",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _llvm_module_type(builder)),
            builder.entry("key", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_getelementptr_index")
    function_implementation(
        builder,
        inner_statements,
        "host_instructions",
        body(
            builder,
            builder.return_(
                builder.match_of(
                    builder.use("arg"),
                    "dynamic_code",
                    None,
                    builder.entry("none", _instructions_new(builder)),
                    builder.entry(
                        "target",
                        builder.match_eresult(
                            builder.call_method(
                                builder.use("dynamic_code"), "cast", lowered_object_type(builder, "llvm_code")
                            ),
                            "llvm_code",
                            builder.call_method(builder.use("llvm_code"), "insts", builder.tuple()),
                            builder.module_builder.panic(builder.string("llvm: codeT(e) belongs to another target")),
                        ),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_code",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct_with(builder, "llvm_code", builder.record(builder.entry("insts", builder.use("arg")))),
                    code_type(builder),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_append",
        body(
            builder,
            builder.foreach(
                host_call(builder, "host_instructions", argument(builder, "code")),
                "instruction",
                push(builder, argument(builder, "out"), builder.use("instruction")),
            ),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_is_llvm",
        body(
            builder,
            builder.return_(
                builder.if_else(
                    code_value_has_value(builder, argument(builder, "cv")),
                    has_aspect(
                        builder,
                        xx(builder),
                        code_value_value_type(builder, argument(builder, "cv")),
                        "aspect_llvm_type",
                    ),
                    builder.boolean(False),
                )
            ),
        ),
    )
    # `host_holds_frame{xx, type}`: whether `type` is a coroutine frame type (`aspect_frame`) or an aggregate (a
    # struct's fields, a composite's elements, an array's element) with one somewhere inside: what `_frame_refuse` keeps
    # out of registers.
    # A place of a type whose values drop reached through a pointer or a global, or a part of one, is a raw place:
    # nothing tracks whether it holds a value, so reading it whole would move the value out while the place still holds
    # it. `host_ssa` refuses; values.atz's `element_take` (the value out, through `taken`) and `element_use` (an access
    # in place) are the operations.
    function_implementation(
        builder,
        inner_statements,
        "host_memory_place",
        body(
            builder,
            builder.return_(
                _llvm_value_memory_raw(
                    builder,
                    argument(builder, "type"),
                    argument(builder, "pointer"),
                    and_bool(
                        builder,
                        argument(builder, "within"),
                        has_aspect_type(builder, xx(builder), argument(builder, "type"), drop_aspect(builder)),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_holds_frame",
        body(
            builder,
            builder.if_only(
                has_aspect(builder, xx(builder), argument(builder, "type"), "aspect_frame"),
                return_method(builder, builder.not_(bool_false(builder))),
            ),
            builder.if_only(
                has_aspect(builder, xx(builder), argument(builder, "type"), "aspect_struct"),
                builder.foreach(
                    aspect_call(builder, xx(builder), argument(builder, "type"), "aspect_struct", "fields"),
                    "__field",
                    builder.if_only(
                        _holds_frame(builder, builder.call_method(builder.use("__field"), "type", builder.tuple())),
                        return_method(builder, builder.not_(bool_false(builder))),
                    ),
                ),
            ),
            builder.if_only(
                has_aspect(builder, xx(builder), argument(builder, "type"), "aspect_composite"),
                builder.foreach(
                    aspect_call(builder, xx(builder), argument(builder, "type"), "aspect_composite", "elements"),
                    "__element",
                    builder.if_only(
                        _holds_frame(builder, builder.use("__element")),
                        return_method(builder, builder.not_(bool_false(builder))),
                    ),
                ),
            ),
            builder.if_only(
                has_aspect(builder, xx(builder), argument(builder, "type"), "aspect_array"),
                return_method(
                    builder,
                    _holds_frame(
                        builder, aspect_call(builder, xx(builder), argument(builder, "type"), "aspect_array", "element")
                    ),
                ),
            ),
            builder.return_(bool_false(builder)),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_ssa",
        body(
            builder,
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "cv"))),
                fail_error(builder, loc(builder), "expression has no value"),
            ),
            _frame_refuse(builder, code_value_value_type(builder, argument(builder, "cv"))),
            builder.let(
                "settled",
                host_call_record(
                    builder,
                    "host_settle",
                    builder.entry("xx", xx(builder)),
                    builder.entry("loc", loc(builder)),
                    builder.entry("cv", argument(builder, "cv")),
                ),
            ),
            builder.if_only(
                has_aspect(
                    builder, xx(builder), code_value_value_type(builder, builder.use("settled")), "aspect_global"
                ),
                return_method(
                    builder,
                    host_call_record(
                        builder,
                        "host_ssa",
                        builder.entry("xx", xx(builder)),
                        builder.entry("loc", loc(builder)),
                        builder.entry("module", argument(builder, "module")),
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
                                        code_value_value_type(builder, builder.use("settled")),
                                        "aspect_global",
                                        "base",
                                    ),
                                    builder.use("settled"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "type_lookup",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, builder.use("settled")),
                    lowered_object_type(builder, "aspect_llvm_type"),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("type_lookup"), "is_some")),
                fail_error(builder, loc(builder), "not an llvm value"),
            ),
            # reading a raw place whole moves its value out while the place still holds it (`host_memory_place`)
            builder.if_only(
                builder.call_method(_llvm_value_of(builder, builder.use("settled")), "raw_place", builder.tuple()),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string(
                            "a raw place (a pointer's element, a global, a part of one) holding a value that drops"
                            " cannot be read whole (here as "
                        ),
                        type_description(builder, code_value_value_type(builder, builder.use("settled"))),
                        builder.string(
                            "): nothing tracks whether the place holds the value, so the read would move it out while"
                            " the place still holds it; use it in place with values.element_use or take it out with"
                            " values.element_take"
                        ),
                    ),
                ),
            ),
            builder.let(
                "ssa_type",
                lowered_interface_call_no_argument(
                    builder, "aspect_llvm_type", "ssa", builder.field(builder.use("type_lookup"), "value")
                ),
            ),
            # The value viewed as its ssa type: the target's own view, not a conversion (an owned value refuses to be
            # cast to its pointer, and keeps its ownership here: it comes back typed as itself).
            builder.let("viewed", retag_values(builder, builder.use("settled"), builder.use("ssa_type"))),
            # The materialized value keeps the value's own type (a handle over the ssa type comes back a handle),
            # less the slot wrappers of the bindings it was read through.
            builder.let(
                "materialized",
                host_call_record(
                    builder,
                    "host_materialize",
                    builder.entry("loc", loc(builder)),
                    builder.entry("module", argument(builder, "module")),
                    builder.entry("cv", builder.use("viewed")),
                ),
            ),
            builder.return_(
                host_call_record(
                    builder,
                    "host_retag",
                    builder.entry("loc", loc(builder)),
                    builder.entry("module", argument(builder, "module")),
                    builder.entry("cv", builder.use("materialized")),
                    builder.entry("type", code_value_value_type(builder, argument(builder, "cv"))),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_is_unit",
        body(
            builder,
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "cv"))),
                return_method(builder, bool_false(builder)),
            ),
            builder.if_only(
                has_aspect(
                    builder, xx(builder), code_value_value_type(builder, argument(builder, "cv")), "aspect_unit"
                ),
                return_method(builder, builder.not_(bool_false(builder))),
            ),
            builder.let(
                "tuple_types",
                target_builder.tuple_types(
                    builder, xx(builder), code_value_value_type(builder, argument(builder, "cv"))
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("tuple_types"), "is_some")),
                return_method(builder, bool_false(builder)),
            ),
            builder.let("count", builder.record(builder.entry("value", builder.int_of(0)))),
            builder.foreach(
                builder.field(builder.use("tuple_types"), "value"),
                "_",
                builder.increment(builder.field(builder.use("count"), "value")),
            ),
            builder.return_(builder.equal(builder.field(builder.use("count"), "value"), number(builder, 0))),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_materialize",
        body(
            builder,
            builder.let("operand_value", _llvm_value_of(builder, argument(builder, "cv"))),
            builder.match_of(
                builder.call_method(builder.use("operand_value"), "source", builder.tuple()),
                "value_origin",
                builder.sequence(),
                builder.entry(
                    "comps",
                    builder.sequence(
                        builder.let("out", _instructions_new(builder)),
                        append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
                        builder.let("part_values", builder.list_new(lowered_object_type(builder, "llvm_value"))),
                        builder.foreach(
                            _components_parts(builder, builder.use("value_origin")),
                            "part",
                            builder.sequence(
                                builder.let(
                                    "part_materialized",
                                    host_call_record(
                                        builder,
                                        "host_materialize",
                                        builder.entry("loc", loc(builder)),
                                        builder.entry("module", argument(builder, "module")),
                                        builder.entry("cv", builder.use("part")),
                                    ),
                                ),
                                append_code(
                                    builder,
                                    builder.use("out"),
                                    code_value_code(builder, builder.use("part_materialized")),
                                ),
                                push(
                                    builder,
                                    builder.use("part_values"),
                                    _llvm_value_of(builder, builder.use("part_materialized")),
                                ),
                            ),
                        ),
                        *_insert_chain(
                            builder,
                            loc(builder),
                            argument(builder, "module"),
                            _value_type_of(builder, builder.use("operand_value")),
                            builder.use("part_values"),
                        ),
                        builder.foreach(
                            builder.use("aggregate"),
                            "aggregate_value",
                            return_method(
                                builder,
                                code_value_of(
                                    builder, _code_of(builder, builder.use("out")), builder.use("aggregate_value")
                                ),
                            ),
                        ),
                        builder.module_builder.panic(builder.string("llvm: an empty composite has no value")),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(_value_is_memory(builder, builder.use("operand_value"))),
                return_method(builder, argument(builder, "cv")),
            ),
            builder.let("out", _instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
            builder.let("register", _fresh(builder, argument(builder, "module"))),
            push(
                builder,
                builder.use("out"),
                _load_instruction(
                    builder,
                    loc(builder),
                    builder.use("register"),
                    _value_type_of(builder, builder.use("operand_value")),
                    _value_memory(builder, builder.use("operand_value")),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _llvm_value_new(
                        builder, _value_type_of(builder, builder.use("operand_value")), builder.use("register")
                    ),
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
        inner_statements,
        "host_parameter_slot",
        body(
            builder,
            builder.let("part_slots", builder.list_new(lowered_object_type(builder, "parameter_slot"))),
            builder.if_only(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "type"), "aspect_composite"),
                    builder.field(
                        aspect_lookup(builder, xx(builder), argument(builder, "type"), drop_aspect(builder)), "is_some"
                    ),
                ),
                builder.sequence(
                    count_let(builder, "part_index"),
                    builder.foreach(
                        aspect_call(builder, xx(builder), argument(builder, "type"), "aspect_composite", "elements"),
                        "part_type",
                        builder.sequence(
                            builder.let("part_pointer", _fresh(builder, argument(builder, "module"))),
                            push(
                                builder,
                                argument(builder, "out"),
                                _instruction(
                                    builder,
                                    loc(builder),
                                    "getelementptr",
                                    builder.entry(
                                        "result",
                                        _llvm_value_new(
                                            builder,
                                            construct(
                                                builder,
                                                "type_pointer",
                                                builder.entry("pointee", builder.use("part_type")),
                                            ),
                                            builder.use("part_pointer"),
                                        ),
                                    ),
                                    builder.entry("base", argument(builder, "type")),
                                    builder.entry("pointer", argument(builder, "ptr")),
                                    builder.entry(
                                        "indices",
                                        builder.list_new(
                                            lowered_object_type(builder, "llvm_value"),
                                            _llvm_value_new(
                                                builder, _integer_type(builder, "i32"), builder.string_constant("0")
                                            ),
                                            _llvm_value_new(
                                                builder,
                                                _integer_type(builder, "i32"),
                                                to_string(builder, builder.field(builder.use("part_index"), "value")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            push(
                                builder,
                                builder.use("part_slots"),
                                host_call_record(
                                    builder,
                                    "host_parameter_slot",
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("module", argument(builder, "module")),
                                    builder.entry("type", builder.use("part_type")),
                                    builder.entry("ptr", builder.use("part_pointer")),
                                    builder.entry("out", argument(builder, "out")),
                                ),
                            ),
                            builder.increment(builder.field(builder.use("part_index"), "value")),
                        ),
                    ),
                ),
            ),
            builder.return_(
                construct(
                    builder,
                    "parameter_slot",
                    builder.entry("type", argument(builder, "type")),
                    builder.entry("ptr", argument(builder, "ptr")),
                    builder.entry("parts", builder.use("part_slots")),
                )
            ),
        ),
    )
    # `host_parameter_plain`: a parameter's slots bound plainly as the type `type` (the composite, not the borrow type
    # of the slot): a leaf slot as itself, a composite's parts each so (a borrowed composite parameter: nothing of the
    # caller's is owned here).
    function_implementation(
        builder,
        inner_statements,
        "host_parameter_plain",
        body(
            builder,
            builder.let("part_slots", builder.call_method(argument(builder, "slot"), "parts", builder.tuple())),
            builder.if_only(
                builder.equal(builder.field(builder.use("part_slots"), "len"), builder.int_of(0)),
                builder.return_(
                    builder.module_builder.as_(
                        construct(
                            builder,
                            "llvm_binding",
                            builder.entry("type", argument(builder, "type")),
                            builder.entry(
                                "ptr", builder.call_method(argument(builder, "slot"), "ptr", builder.tuple())
                            ),
                        ),
                        builder.module_builder.eval_binding(),
                    )
                ),
            ),
            builder.let("part_bindings", builder.list_new(builder.module_builder.eval_binding())),
            builder.foreach(
                builder.use("part_slots"),
                "part_slot",
                push(
                    builder,
                    builder.use("part_bindings"),
                    host_call_record(
                        builder,
                        "host_parameter_plain",
                        builder.entry("xx", xx(builder)),
                        builder.entry("slot", builder.use("part_slot")),
                        builder.entry("type", builder.call_method(builder.use("part_slot"), "type", builder.tuple())),
                    ),
                ),
            ),
            builder.return_(
                builder.module_builder.as_(
                    construct(
                        builder,
                        "llvm_composite_binding",
                        builder.entry("type", argument(builder, "type")),
                        builder.entry("parts", builder.use("part_bindings")),
                        builder.entry("place", builder.call_method(argument(builder, "slot"), "ptr", builder.tuple())),
                    ),
                    builder.module_builder.eval_binding(),
                )
            ),
        ),
    )
    # `host_view`: a composite's view (values.atz's `view_aspect`): its owned parts read as owner-typed values, nothing
    # moved.
    function_implementation(
        builder,
        inner_statements,
        "host_view",
        target_builder.view_body(
            builder,
            lambda code_value: _is_llvm(builder, xx(builder), code_value),
            lambda code_value: _llvm_value_of(builder, code_value),
            lambda value: _value_type_of(builder, value),
            lambda type_, parts, components: _llvm_value_components_at(
                builder, type_, parts, builder.call_method(components, "place", builder.tuple())
            ),
            lambda comps: _components_parts(builder, comps),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_settle",
        target_builder.settle_body(
            builder,
            lambda code_value: _is_llvm(builder, xx(builder), code_value),
            lambda code_value: _llvm_value_of(builder, code_value),
            lambda value: _value_type_of(builder, value),
            lambda type_, parts, components: _llvm_value_components_at(
                builder, type_, parts, builder.call_method(components, "place", builder.tuple())
            ),
            lambda comps: _components_parts(builder, comps),
            "aspect_composite",
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_operand",
        body(
            builder,
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "cv"))),
                fail_error(builder, loc(builder), "operand has no value"),
            ),
            _frame_refuse(builder, argument(builder, "type")),
            # The parameter type decides how the argument is taken (a borrow views it, an owner moves it) before
            # anything materializes it: the cast first, then the settled value.
            builder.let(
                "cast",
                must_ok(
                    builder,
                    cast_value(builder, xx(builder), loc(builder), argument(builder, "type"), argument(builder, "cv")),
                ),
            ),
            builder.let(
                "settled",
                host_call_record(
                    builder,
                    "host_settle",
                    builder.entry("xx", xx(builder)),
                    builder.entry("loc", loc(builder)),
                    builder.entry("cv", builder.use("cast")),
                ),
            ),
            builder.return_(
                host_call_record(
                    builder,
                    "host_materialize",
                    builder.entry("loc", loc(builder)),
                    builder.entry("module", argument(builder, "module")),
                    builder.entry("cv", builder.use("settled")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_set",
        body(
            builder,
            builder.let("assigned_place", _llvm_value_of(builder, argument(builder, "self"))),
            # The assigned value's errors and the target's together.
            builder.let("__errors", builder.call(errors_function(builder, "collector"), builder.tuple())),
            builder.let(
                "__value_result",
                as_eresult(
                    builder,
                    _operand(
                        builder,
                        xx(builder),
                        loc(builder),
                        argument(builder, "module"),
                        argument(builder, "type"),
                        argument(builder, "value"),
                    ),
                    code_value_type(builder),
                ),
            ),
            builder.call(
                errors_function(builder, "add"), builder.tuple(builder.use("__errors"), builder.use("__value_result"))
            ),
            builder.if_only(
                builder.not_(_value_is_memory(builder, builder.use("assigned_place"))),
                builder.call(
                    errors_function(builder, "add"),
                    builder.tuple(
                        builder.use("__errors"),
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("value is not assignable: not a place but "),
                                builder.match_of(
                                    builder.call_method(builder.use("assigned_place"), "source", builder.tuple()),
                                    "__source",
                                    None,
                                    builder.entry("memory", builder.string_constant("memory")),
                                    builder.entry("ssa", builder.string_constant("a register")),
                                    builder.entry("comps", builder.string_constant("a composite of parts")),
                                    builder.entry("slot", builder.string_constant("a part being bound")),
                                ),
                                builder.string(" of "),
                                type_description(builder, _value_type_of(builder, builder.use("assigned_place"))),
                            ),
                        ),
                    ),
                ),
            ),
            fail_if_any(builder, builder.use("__errors")),
            builder.let("operand", must_ok(builder, builder.use("__value_result"))),
            builder.let("out", _instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "self"))),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("operand"))),
            push(
                builder,
                builder.use("out"),
                _store_instruction(
                    builder,
                    loc(builder),
                    _llvm_value_of(builder, builder.use("operand")),
                    _value_memory(builder, builder.use("assigned_place")),
                ),
            ),
            builder.return_(code_value_no_value(builder, _code_of(builder, builder.use("out")))),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_binary_operator",
        body(
            builder,
            builder.let("module", _current_module_must(builder)),
            builder.let("out", _instructions_new(builder)),
            *deferred(
                builder,
                (
                    "left",
                    _operand(
                        builder,
                        xx(builder),
                        loc(builder),
                        builder.use("module"),
                        argument(builder, "type"),
                        argument(builder, "a"),
                    ),
                    code_value_type(builder),
                ),
                (
                    "right",
                    _operand(
                        builder,
                        xx(builder),
                        loc(builder),
                        builder.use("module"),
                        argument(builder, "type"),
                        argument(builder, "b"),
                    ),
                    code_value_type(builder),
                ),
            ),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("left"))),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("right"))),
            builder.let("register", _fresh(builder, builder.use("module"))),
            builder.let("is_float", has_aspect(builder, xx(builder), argument(builder, "type"), "aspect_float")),
            _float_strict_check(builder, builder.use("module"), argument(builder, "type"), argument(builder, "op")),
            builder.if_else(
                and_bool(builder, builder.use("is_float"), _module_strict(builder, builder.use("module"))),
                push(
                    builder,
                    builder.use("out"),
                    _float_constrained_instruction(
                        builder,
                        builder.concatenate(
                            argument(builder, "op"),
                            builder.string("."),
                            _intrinsic_suffix(builder, argument(builder, "type")),
                        ),
                        argument(builder, "result"),
                        [_llvm_value_of(builder, builder.use("left")), _llvm_value_of(builder, builder.use("right"))],
                        _float_constrained_metadata(builder, FLOAT_ROUNDING, FLOAT_EXCEPTIONS),
                    ),
                ),
                push(
                    builder,
                    builder.use("out"),
                    _instruction(
                        builder,
                        loc(builder),
                        "binary_operator",
                        builder.entry(
                            "result", _llvm_value_new(builder, argument(builder, "result"), builder.use("register"))
                        ),
                        builder.entry("operator", argument(builder, "op")),
                        builder.entry("left", _llvm_value_of(builder, builder.use("left"))),
                        builder.entry("right", _llvm_value_of(builder, builder.use("right"))),
                    ),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _llvm_value_new(builder, argument(builder, "result"), builder.use("register")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_compare",
        body(
            builder,
            builder.let("module", _current_module_must(builder)),
            builder.let("out", _instructions_new(builder)),
            *deferred(
                builder,
                (
                    "left",
                    _operand(
                        builder,
                        xx(builder),
                        loc(builder),
                        builder.use("module"),
                        argument(builder, "type"),
                        argument(builder, "a"),
                    ),
                    code_value_type(builder),
                ),
                (
                    "right",
                    _operand(
                        builder,
                        xx(builder),
                        loc(builder),
                        builder.use("module"),
                        argument(builder, "type"),
                        argument(builder, "b"),
                    ),
                    code_value_type(builder),
                ),
            ),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("left"))),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("right"))),
            builder.let("register", _fresh(builder, builder.use("module"))),
            builder.let("is_float", has_aspect(builder, xx(builder), argument(builder, "type"), "aspect_float")),
            # `op` is the predicate: of `icmp` for ints, of `fcmp` (or the constrained fcmp) for floats.
            builder.if_else(
                and_bool(builder, builder.use("is_float"), _module_strict(builder, builder.use("module"))),
                push(
                    builder,
                    builder.use("out"),
                    _float_constrained_instruction(
                        builder,
                        builder.concatenate(
                            builder.string("fcmp."), _intrinsic_suffix(builder, argument(builder, "type"))
                        ),
                        _integer_type(builder, "i1"),
                        [_llvm_value_of(builder, builder.use("left")), _llvm_value_of(builder, builder.use("right"))],
                        _float_constrained_metadata(
                            builder,
                            builder.concatenate(builder.string('!"'), argument(builder, "op"), builder.string('"')),
                            FLOAT_EXCEPTIONS,
                        ),
                    ),
                ),
                push(
                    builder,
                    builder.use("out"),
                    _instruction(
                        builder,
                        loc(builder),
                        "compare",
                        builder.entry(
                            "result", _llvm_value_new(builder, _integer_type(builder, "i1"), builder.use("register"))
                        ),
                        builder.entry(
                            "operator",
                            builder.concatenate(
                                builder.if_else(
                                    builder.use("is_float"),
                                    builder.string_constant("fcmp "),
                                    builder.string_constant("icmp "),
                                ),
                                argument(builder, "op"),
                            ),
                        ),
                        builder.entry("left", _llvm_value_of(builder, builder.use("left"))),
                        builder.entry("right", _llvm_value_of(builder, builder.use("right"))),
                    ),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _llvm_value_new(builder, _integer_type(builder, "i1"), builder.use("register")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_unary_operator",
        body(
            builder,
            builder.let("out", _instructions_new(builder)),
            builder.let(
                "operand",
                _operand(
                    builder,
                    xx(builder),
                    loc(builder),
                    argument(builder, "module"),
                    argument(builder, "type"),
                    argument(builder, "a"),
                ),
            ),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("operand"))),
            builder.let("register", _fresh(builder, argument(builder, "module"))),
            push(
                builder,
                builder.use("out"),
                _instruction(
                    builder,
                    loc(builder),
                    "unary_operator",
                    builder.entry(
                        "result", _llvm_value_new(builder, argument(builder, "type"), builder.use("register"))
                    ),
                    builder.entry("operator", argument(builder, "op")),
                    builder.entry("operand", _llvm_value_of(builder, builder.use("operand"))),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _llvm_value_new(builder, argument(builder, "type"), builder.use("register")),
                )
            ),
        ),
    )
    # `host_bind_parts`: the binding of a composite whose components drop (type_composite's bind): one slot (`place`, a
    # fresh one, or the slot the composite is stored at already when it is itself a part being bound), each component
    # cast to its type, stored at its place within the slot and bound there through its type's bind aspect (which adopts
    # the slot: host_store_new), so an owned component tracks its own moves and the whole has an address.
    function_implementation(
        builder,
        inner_statements,
        "host_bind_parts",
        body(
            builder,
            builder.let("composite", _llvm_value_of(builder, argument(builder, "cv"))),
            builder.let(
                "element_types",
                aspect_call(builder, xx(builder), argument(builder, "type"), "aspect_composite", "elements"),
            ),
            builder.let(
                "stored_slot",
                builder.match_of(
                    builder.call_method(builder.use("composite"), "source", builder.tuple()),
                    "__stored",
                    builder.option_none(string_type(builder)),
                    builder.entry("slot", builder.option_some(string_type(builder), builder.use("__stored"))),
                ),
            ),
            builder.let(
                "place_slot",
                builder.match_of(
                    builder.use("stored_slot"),
                    "__place",
                    None,
                    builder.entry(
                        "none", builder.call_method(argument(builder, "module"), "slot", argument(builder, "type"))
                    ),
                    builder.entry("some", builder.use("__place")),
                ),
            ),
            builder.let("out", _instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
            builder.let("components", builder.list_new(code_value_type(builder))),
            builder.if_only(
                builder.not_(builder.field(builder.use("stored_slot"), "is_some")),
                builder.sequence(
                    *_component_code_values(
                        builder,
                        loc(builder),
                        argument(builder, "module"),
                        argument(builder, "type"),
                        builder.use("element_types"),
                        builder.use("composite"),
                    ),
                    builder.foreach(
                        builder.use("component_code_values"),
                        "__component",
                        push(builder, builder.use("components"), builder.use("__component")),
                    ),
                ),
            ),
            builder.let("part_bindings", builder.list_new(builder.module_builder.eval_binding())),
            count_let(builder, "part_index"),
            builder.foreach(
                builder.use("element_types"),
                "part_type",
                builder.sequence(
                    builder.let("part_pointer", _fresh(builder, argument(builder, "module"))),
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder,
                            loc(builder),
                            "getelementptr",
                            builder.entry(
                                "result",
                                _llvm_value_new(
                                    builder,
                                    construct(
                                        builder, "type_pointer", builder.entry("pointee", builder.use("part_type"))
                                    ),
                                    builder.use("part_pointer"),
                                ),
                            ),
                            builder.entry("base", argument(builder, "type")),
                            builder.entry("pointer", builder.use("place_slot")),
                            builder.entry(
                                "indices",
                                builder.list_new(
                                    lowered_object_type(builder, "llvm_value"),
                                    _llvm_value_new(
                                        builder, _integer_type(builder, "i32"), builder.string_constant("0")
                                    ),
                                    _llvm_value_new(
                                        builder,
                                        _integer_type(builder, "i32"),
                                        to_string(builder, builder.field(builder.use("part_index"), "value")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("stored_slot"), "is_some")),
                        builder.sequence(
                            builder.let(
                                "part_cast",
                                must_ok(
                                    builder,
                                    cast_value(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        builder.use("part_type"),
                                        builder.call_method(
                                            builder.use("components"),
                                            "get",
                                            builder.field(builder.use("part_index"), "value"),
                                        ),
                                    ),
                                ),
                            ),
                            # the part's place takes the converted value whole (what the conversion made it hold
                            # ends: the part binding bound over the place holds its own)
                            *target_builder.taken_whole(
                                builder,
                                builder.use("part_cast"),
                                lambda errors: target_builder.fail_errors(builder, errors),
                            ),
                            builder.let(
                                "part_ssa",
                                target_builder.ssa(
                                    builder,
                                    xx(builder),
                                    loc(builder),
                                    argument(builder, "module"),
                                    builder.use("part_cast"),
                                ),
                            ),
                            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("part_ssa"))),
                            push(
                                builder,
                                builder.use("out"),
                                _store_instruction(
                                    builder,
                                    loc(builder),
                                    _llvm_value_of(builder, builder.use("part_ssa")),
                                    builder.use("part_pointer"),
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "bind_aspect",
                        aspect_lookup(
                            builder, xx(builder), builder.use("part_type"), builder.module_builder.eval_aspect_bind()
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("bind_aspect"), "is_some")),
                        fail_error(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("composite component "),
                                type_description(builder, builder.use("part_type")),
                                builder.string(" cannot be bound"),
                            ),
                        ),
                    ),
                    builder.let(
                        "bind_result",
                        must_ok(
                            builder,
                            interface_call(
                                builder,
                                builder.module_builder.eval_aspect_bind(),
                                "bind",
                                builder.field(builder.use("bind_aspect"), "value"),
                                builder.record(
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry(
                                        "cv",
                                        code_value_of(
                                            builder,
                                            code_none(builder, loc(builder)),
                                            _llvm_value_slot(
                                                builder, builder.use("part_type"), builder.use("part_pointer")
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    append_code(builder, builder.use("out"), builder.field(builder.use("bind_result"), "code")),
                    push(builder, builder.use("part_bindings"), builder.field(builder.use("bind_result"), "binding")),
                    builder.increment(builder.field(builder.use("part_index"), "value")),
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
                                "llvm_composite_binding",
                                builder.entry("type", argument(builder, "type")),
                                builder.entry("parts", builder.use("part_bindings")),
                                builder.entry("place", builder.use("place_slot")),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_store_new",
        body(
            builder,
            # a composite binding's part is stored at its slot already: its binding is that slot
            builder.match_of(
                builder.call_method(_llvm_value_of(builder, argument(builder, "cv")), "source", builder.tuple()),
                "__slot_address",
                builder.sequence(),
                builder.entry(
                    "slot",
                    return_method(
                        builder,
                        code_value_of(
                            builder,
                            code_value_code(builder, argument(builder, "cv")),
                            _llvm_value_memory(
                                builder,
                                code_value_value_type(builder, argument(builder, "cv")),
                                builder.use("__slot_address"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "ssa_value",
                target_builder.ssa(
                    builder, xx(builder), loc(builder), argument(builder, "module"), argument(builder, "cv")
                ),
            ),
            builder.let("type", code_value_value_type(builder, builder.use("ssa_value"))),
            builder.let("slot", builder.call_method(argument(builder, "module"), "slot", builder.use("type"))),
            builder.let("out", _instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("ssa_value"))),
            push(
                builder,
                builder.use("out"),
                _store_instruction(
                    builder, loc(builder), _llvm_value_of(builder, builder.use("ssa_value")), builder.use("slot")
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _llvm_value_memory(builder, builder.use("type"), builder.use("slot")),
                )
            ),
        ),
    )
    _composite_implementations(builder, inner_statements)
    _union_implementations(builder, inner_statements)
    _float_literal_function(builder, inner_statements)
    _llvm_string_function(builder, inner_statements)
    function_implementation(
        builder,
        inner_statements,
        "host_convert",
        body(
            builder,
            builder.let(
                "operand",
                host_call_record(
                    builder,
                    "host_materialize",
                    builder.entry("loc", loc(builder)),
                    builder.entry("module", argument(builder, "module")),
                    builder.entry("cv", argument(builder, "a")),
                ),
            ),
            builder.let("out", _instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("operand"))),
            builder.let("register", _fresh(builder, argument(builder, "module"))),
            builder.let("from", code_value_value_type(builder, builder.use("operand"))),
            _float_strict_check(builder, argument(builder, "module"), builder.use("from"), argument(builder, "op")),
            _float_strict_check(builder, argument(builder, "module"), argument(builder, "to"), argument(builder, "op")),
            builder.if_else(
                and_bool(
                    builder,
                    or_bool(
                        builder,
                        has_aspect(builder, xx(builder), builder.use("from"), "aspect_float"),
                        has_aspect(builder, xx(builder), argument(builder, "to"), "aspect_float"),
                    ),
                    _module_strict(builder, argument(builder, "module")),
                ),
                push(
                    builder,
                    builder.use("out"),
                    _float_constrained_instruction(
                        builder,
                        builder.concatenate(
                            argument(builder, "op"),
                            builder.string("."),
                            _intrinsic_suffix(builder, argument(builder, "to")),
                            builder.string("."),
                            _intrinsic_suffix(builder, builder.use("from")),
                        ),
                        argument(builder, "to"),
                        [_llvm_value_of(builder, builder.use("operand"))],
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
                            _float_constrained_metadata(builder, FLOAT_EXCEPTIONS),
                            _float_constrained_metadata(builder, FLOAT_ROUNDING, FLOAT_EXCEPTIONS),
                        ),
                    ),
                ),
                push(
                    builder,
                    builder.use("out"),
                    _instruction(
                        builder,
                        loc(builder),
                        "convert",
                        builder.entry(
                            "result", _llvm_value_new(builder, argument(builder, "to"), builder.use("register"))
                        ),
                        builder.entry("operator", argument(builder, "op")),
                        builder.entry("operand", _llvm_value_of(builder, builder.use("operand"))),
                        builder.entry("to", argument(builder, "to")),
                    ),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _llvm_value_new(builder, argument(builder, "to"), builder.use("register")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_getelementptr",
        body(
            builder,
            builder.let("out", _instructions_new(builder)),
            builder.let("register", _fresh(builder, argument(builder, "module"))),
            push(
                builder,
                builder.use("out"),
                _instruction(
                    builder,
                    loc(builder),
                    "getelementptr",
                    builder.entry(
                        "result",
                        _llvm_value_new(
                            builder,
                            construct(builder, "type_pointer", builder.entry("pointee", argument(builder, "base"))),
                            builder.use("register"),
                        ),
                    ),
                    builder.entry("base", argument(builder, "base")),
                    builder.entry("pointer", argument(builder, "ptr")),
                    builder.entry("indices", argument(builder, "idx")),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _llvm_value_new(
                        builder,
                        construct(builder, "type_pointer", builder.entry("pointee", argument(builder, "base"))),
                        builder.use("register"),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_retag",
        body(
            builder,
            builder.let(
                "materialized",
                host_call_record(
                    builder,
                    "host_materialize",
                    builder.entry("loc", loc(builder)),
                    builder.entry("module", argument(builder, "module")),
                    builder.entry("cv", argument(builder, "cv")),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    code_value_code(builder, builder.use("materialized")),
                    _llvm_value_new(
                        builder,
                        argument(builder, "type"),
                        _value_reference(builder, _llvm_value_of(builder, builder.use("materialized"))),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_literal",
        body(
            builder,
            builder.return_(
                code_value_of(
                    builder,
                    code_none(builder, loc(builder)),
                    _llvm_value_new(builder, argument(builder, "type"), argument(builder, "ref")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_getelementptr_field",
        body(
            builder,
            builder.let(
                "field_found",
                _field_find(
                    builder,
                    aspect_call(builder, xx(builder), argument(builder, "struct_type"), "aspect_struct", "fields"),
                    argument(builder, "key"),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("field_found"), "is_some")),
                return_method(
                    builder,
                    host_call_record(
                        builder,
                        "host_getelementptr_tail",
                        builder.entry("xx", xx(builder)),
                        builder.entry("loc", loc(builder)),
                        builder.entry("module", argument(builder, "module")),
                        builder.entry("struct_type", argument(builder, "struct_type")),
                        builder.entry("ptr", argument(builder, "ptr")),
                        builder.entry("key", argument(builder, "key")),
                    ),
                ),
            ),
            builder.let(
                "tail_option",
                aspect_call(builder, xx(builder), argument(builder, "struct_type"), "aspect_struct", "tail"),
            ),
            builder.if_only(
                and_bool(
                    builder,
                    builder.field(builder.use("tail_option"), "is_some"),
                    or_bool(
                        builder,
                        builder.equal(
                            argument(builder, "key"),
                            builder.call_method(
                                builder.field(builder.use("tail_option"), "value"), "next", builder.tuple()
                            ),
                        ),
                        builder.field(
                            host_call_record(
                                builder,
                                "host_tail_view",
                                builder.entry("tail", builder.field(builder.use("tail_option"), "value")),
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
            builder.let("i32", _integer_type(builder, "i32")),
            builder.let(
                "element_pointer",
                host_call_record(
                    builder,
                    "host_getelementptr",
                    builder.entry("loc", loc(builder)),
                    builder.entry("module", argument(builder, "module")),
                    builder.entry("base", argument(builder, "struct_type")),
                    builder.entry("ptr", argument(builder, "ptr")),
                    builder.entry(
                        "idx",
                        builder.list_new(
                            lowered_object_type(builder, "llvm_value"),
                            _llvm_value_new(builder, builder.use("i32"), builder.string("0")),
                            _llvm_value_new(
                                builder,
                                builder.use("i32"),
                                to_string(builder, builder.field(builder.use("field_found"), "value", "at")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("register", _value_reference(builder, _llvm_value_of(builder, builder.use("element_pointer")))),
            builder.return_(
                code_value_of(
                    builder,
                    code_value_code(builder, builder.use("element_pointer")),
                    _llvm_value_memory(
                        builder,
                        builder.call_method(
                            builder.field(builder.use("field_found"), "value", "member"), "type", builder.tuple()
                        ),
                        builder.use("register"),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_getelementptr_index",
        body(
            builder,
            # the key as a gep index: an integer ssa value
            builder.let(
                "key_value", must_ok(builder, target_builder.read_reference(builder, argument(builder, "key")))
            ),
            builder.let(
                "index",
                builder.if_else(
                    _is_llvm(builder, xx(builder), builder.use("key_value")),
                    target_builder.ssa(
                        builder, xx(builder), loc(builder), argument(builder, "module"), builder.use("key_value")
                    ),
                    must_ok(
                        builder,
                        cast_value(
                            builder, xx(builder), loc(builder), _integer_type(builder, "i32"), builder.use("key_value")
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(
                    has_aspect(
                        builder, xx(builder), code_value_value_type(builder, builder.use("index")), "aspect_integer"
                    )
                ),
                fail_error(builder, loc(builder), "index must be an integer"),
            ),
            builder.return_(builder.use("index")),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_tail_view",
        body(
            builder,
            builder.let(
                "view_found",
                _field_find(
                    builder,
                    builder.call_method(argument(builder, "tail"), "views", builder.tuple()),
                    argument(builder, "key"),
                ),
            ),
            builder.if_only(
                builder.field(builder.use("view_found"), "is_some"),
                return_method(
                    builder,
                    builder.option_type_lowered_some(
                        builder.call_method(
                            builder.field(builder.use("view_found"), "value", "member"), "type", builder.tuple()
                        )
                    ),
                ),
            ),
            builder.return_(builder.option_type_lowered_none()),
        ),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_getelementptr_tail",
        body(
            builder,
            builder.let(
                "tail_option",
                aspect_call(builder, xx(builder), argument(builder, "struct_type"), "aspect_struct", "tail"),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("tail_option"), "is_some")),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("no struct field "), key_string(builder, argument(builder, "key"))
                    ),
                ),
            ),
            builder.let("tail", builder.field(builder.use("tail_option"), "value")),
            builder.let("out", _instructions_new(builder)),
            builder.let("i64", _integer_type(builder, "i64")),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        argument(builder, "key"), builder.call_method(builder.use("tail"), "next", builder.tuple())
                    )
                ),
                builder.sequence(
                    builder.let(
                        "view_option",
                        host_call_record(
                            builder,
                            "host_tail_view",
                            builder.entry("tail", builder.use("tail")),
                            builder.entry("key", argument(builder, "key")),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("view_option"), "is_some")),
                        fail_error(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("no struct field or tail view "),
                                key_string(builder, argument(builder, "key")),
                            ),
                        ),
                    ),
                    builder.let("view_address", _fresh(builder, argument(builder, "module"))),
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder,
                            loc(builder),
                            "getelementptr",
                            builder.entry(
                                "result",
                                _llvm_value_new(
                                    builder,
                                    construct(
                                        builder,
                                        "type_pointer",
                                        builder.entry("pointee", builder.field(builder.use("view_option"), "value")),
                                    ),
                                    builder.use("view_address"),
                                ),
                            ),
                            builder.entry("base", argument(builder, "struct_type")),
                            builder.entry("pointer", argument(builder, "ptr")),
                            builder.entry(
                                "indices",
                                builder.list_new(
                                    lowered_object_type(builder, "llvm_value"),
                                    _llvm_value_new(builder, builder.use("i64"), builder.string("1")),
                                ),
                            ),
                        ),
                    ),
                    return_method(
                        builder,
                        code_value_of(
                            builder,
                            _code_of(builder, builder.use("out")),
                            _llvm_value_new(
                                builder,
                                construct(
                                    builder,
                                    "type_pointer",
                                    builder.entry("pointee", builder.field(builder.use("view_option"), "value")),
                                ),
                                builder.use("view_address"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("after", builder.call_method(builder.use("tail"), "after", builder.tuple())),
            builder.let(
                "field_found",
                _field_find(
                    builder,
                    aspect_call(builder, xx(builder), argument(builder, "struct_type"), "aspect_struct", "fields"),
                    builder.use("after"),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("field_found"), "is_some")),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("struct tail: no field "), key_string(builder, builder.use("after"))
                    ),
                ),
            ),
            builder.let(
                "after_type",
                builder.call_method(
                    builder.field(builder.use("field_found"), "value", "member"), "type", builder.tuple()
                ),
            ),
            builder.let("i32", _integer_type(builder, "i32")),
            builder.let("after_address", _fresh(builder, argument(builder, "module"))),
            push(
                builder,
                builder.use("out"),
                _instruction(
                    builder,
                    loc(builder),
                    "getelementptr",
                    builder.entry(
                        "result",
                        _llvm_value_new(
                            builder,
                            construct(builder, "type_pointer", builder.entry("pointee", builder.use("after_type"))),
                            builder.use("after_address"),
                        ),
                    ),
                    builder.entry("base", argument(builder, "struct_type")),
                    builder.entry("pointer", argument(builder, "ptr")),
                    builder.entry(
                        "indices",
                        builder.list_new(
                            lowered_object_type(builder, "llvm_value"),
                            _llvm_value_new(builder, builder.use("i32"), builder.string("0")),
                            _llvm_value_new(
                                builder,
                                builder.use("i32"),
                                to_string(builder, builder.field(builder.use("field_found"), "value", "at")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("tail_address", _fresh(builder, argument(builder, "module"))),
            push(
                builder,
                builder.use("out"),
                _instruction(
                    builder,
                    loc(builder),
                    "getelementptr",
                    builder.entry(
                        "result",
                        _llvm_value_new(
                            builder,
                            construct(builder, "type_pointer", builder.entry("pointee", builder.use("after_type"))),
                            builder.use("tail_address"),
                        ),
                    ),
                    builder.entry("base", builder.use("after_type")),
                    builder.entry("pointer", builder.use("after_address")),
                    builder.entry(
                        "indices",
                        builder.list_new(
                            lowered_object_type(builder, "llvm_value"),
                            _llvm_value_new(builder, builder.use("i64"), builder.string("1")),
                        ),
                    ),
                ),
            ),
            builder.let(
                "current",
                builder.record(
                    builder.entry("type", builder.option_type_lowered_some(argument(builder, "struct_type"))),
                    builder.entry("ptr", argument(builder, "ptr")),
                ),
            ),
            builder.foreach(
                builder.call_method(builder.use("tail"), "len", builder.tuple()),
                "segment_entry",
                builder.sequence(
                    builder.let("segment", builder.use("segment_entry")),
                    builder.if_only(
                        builder.not_(
                            has_aspect(
                                builder,
                                xx(builder),
                                builder.field(builder.use("current"), "type", "value"),
                                "aspect_struct",
                            )
                        ),
                        fail_error(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("struct tail length path: not a struct at "),
                                key_string(builder, builder.use("segment")),
                            ),
                        ),
                    ),
                    builder.let(
                        "element_pointer",
                        host_call_record(
                            builder,
                            "host_getelementptr_field",
                            builder.entry("xx", xx(builder)),
                            builder.entry("loc", loc(builder)),
                            builder.entry("module", argument(builder, "module")),
                            builder.entry("struct_type", builder.field(builder.use("current"), "type", "value")),
                            builder.entry("ptr", builder.field(builder.use("current"), "ptr")),
                            builder.entry("key", builder.use("segment")),
                        ),
                    ),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("element_pointer"))),
                    builder.let("element_value", _llvm_value_of(builder, builder.use("element_pointer"))),
                    builder.module_builder.set(
                        builder.field(builder.use("current"), "type"),
                        builder.option_type_lowered_some(_value_type_of(builder, builder.use("element_value"))),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("current"), "ptr"),
                        _value_memory(builder, builder.use("element_value")),
                    ),
                ),
            ),
            builder.let("length_type", builder.field(builder.use("current"), "type", "value")),
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), builder.use("length_type"), "aspect_integer")),
                fail_error(builder, loc(builder), "struct tail length must be an integer field"),
            ),
            builder.let("length_register", _fresh(builder, argument(builder, "module"))),
            push(
                builder,
                builder.use("out"),
                _load_instruction(
                    builder,
                    loc(builder),
                    builder.use("length_register"),
                    builder.use("length_type"),
                    builder.field(builder.use("current"), "ptr"),
                ),
            ),
            builder.let("length", builder.record(builder.entry("ref", builder.use("length_register")))),
            builder.if_only(
                builder.module_builder.operator_lt(
                    aspect_call(builder, xx(builder), builder.use("length_type"), "aspect_integer", "bits"),
                    number(builder, 64),
                ),
                builder.sequence(
                    builder.let("length_extended", _fresh(builder, argument(builder, "module"))),
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder,
                            loc(builder),
                            "convert",
                            builder.entry(
                                "result", _llvm_value_new(builder, builder.use("i64"), builder.use("length_extended"))
                            ),
                            builder.entry("operator", builder.string("zext")),
                            builder.entry(
                                "operand",
                                _llvm_value_new(builder, builder.use("length_type"), builder.use("length_register")),
                            ),
                            builder.entry("to", builder.use("i64")),
                        ),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("length"), "ref"), builder.use("length_extended")
                    ),
                ),
            ),
            builder.let("pointer_integer", _fresh(builder, argument(builder, "module"))),
            push(
                builder,
                builder.use("out"),
                _instruction(
                    builder,
                    loc(builder),
                    "convert",
                    builder.entry(
                        "result", _llvm_value_new(builder, builder.use("i64"), builder.use("pointer_integer"))
                    ),
                    builder.entry("operator", builder.string("ptrtoint")),
                    builder.entry(
                        "operand",
                        _llvm_value_new(
                            builder,
                            construct(
                                builder, "type_pointer", builder.entry("pointee", argument(builder, "struct_type"))
                            ),
                            argument(builder, "ptr"),
                        ),
                    ),
                    builder.entry("to", builder.use("i64")),
                ),
            ),
            builder.let("tail_integer", _fresh(builder, argument(builder, "module"))),
            push(
                builder,
                builder.use("out"),
                _instruction(
                    builder,
                    loc(builder),
                    "convert",
                    builder.entry("result", _llvm_value_new(builder, builder.use("i64"), builder.use("tail_integer"))),
                    builder.entry("operator", builder.string("ptrtoint")),
                    builder.entry(
                        "operand",
                        _llvm_value_new(
                            builder,
                            construct(builder, "type_pointer", builder.entry("pointee", builder.use("after_type"))),
                            builder.use("tail_address"),
                        ),
                    ),
                    builder.entry("to", builder.use("i64")),
                ),
            ),
            builder.let("align", builder.call_method(builder.use("tail"), "align", builder.tuple())),
            builder.let("offset", _fresh(builder, argument(builder, "module"))),
            _instruction_binary_operator_i64(
                builder, loc(builder), "offset", "sub", builder.use("tail_integer"), builder.use("pointer_integer")
            ),
            builder.let("total", _fresh(builder, argument(builder, "module"))),
            _instruction_binary_operator_i64(
                builder,
                loc(builder),
                "total",
                "add",
                builder.use("offset"),
                builder.field(builder.use("length"), "ref"),
            ),
            builder.let("rounded_up", _fresh(builder, argument(builder, "module"))),
            _instruction_binary_operator_i64(
                builder,
                loc(builder),
                "rounded_up",
                "add",
                builder.use("total"),
                to_string(builder, builder.module_builder.operator_sub(builder.use("align"), builder.int_of(1))),
            ),
            builder.let("aligned", _fresh(builder, argument(builder, "module"))),
            _instruction_binary_operator_i64(
                builder,
                loc(builder),
                "aligned",
                "and",
                builder.use("rounded_up"),
                to_string(builder, builder.module_builder.operator_sub(builder.int_of(0), builder.use("align"))),
            ),
            builder.let("next_address", _fresh(builder, argument(builder, "module"))),
            push(
                builder,
                builder.use("out"),
                _instruction(
                    builder,
                    loc(builder),
                    "getelementptr",
                    builder.entry(
                        "result",
                        _llvm_value_new(
                            builder,
                            construct(builder, "type_pointer", builder.entry("pointee", _integer_type(builder, "i8"))),
                            builder.use("next_address"),
                        ),
                    ),
                    builder.entry("base", _integer_type(builder, "i8")),
                    builder.entry("pointer", argument(builder, "ptr")),
                    builder.entry(
                        "indices",
                        builder.list_new(
                            lowered_object_type(builder, "llvm_value"),
                            _llvm_value_new(builder, builder.use("i64"), builder.use("aligned")),
                        ),
                    ),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _llvm_value_new(
                        builder,
                        construct(builder, "type_pointer", builder.entry("pointee", argument(builder, "struct_type"))),
                        builder.use("next_address"),
                    ),
                )
            ),
        ),
    )
    # `host_float(fmt)`: the float type of the format `fmt` (`_format_type`)
    _function_definition(builder, inner_statements, "c_float", _format_type(builder), eval_type(builder))
    function_implementation(
        builder,
        inner_statements,
        "c_float",
        body(builder, builder.return_(construct(builder, "type_float", builder.entry("fmt", builder.use("arg"))))),
    )
    _function_definition(builder, inner_statements, "c_pointer", eval_type(builder), eval_type(builder))
    function_implementation(
        builder,
        inner_statements,
        "c_pointer",
        body(
            builder, builder.return_(construct(builder, "type_pointer", builder.entry("pointee", builder.use("arg"))))
        ),
    )
    # `host_extern_type{name, type, libraries, attributes, meta}`: the type of the extern function `name` of the
    # function type `type`, linked with `libraries`, its declaration carrying the further IR attributes `attributes` (`
    # "key"="value"` each), a use of it adding the metadata `meta` to the module (an architecture extension's import);
    # its empty value is the callable extern (`extern_function` lowers it).
    _function_definition(
        builder,
        inner_statements,
        "c_extern_type",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("libraries", builder.list_type(string_type(builder))),
            builder.entry("attributes", string_type(builder)),
            builder.entry("meta", builder.list_type(builder.field(builder.use("meta"), "other_type"))),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        inner_statements,
        "c_extern_type",
        body(
            builder,
            builder.return_(
                construct(
                    builder,
                    "type_extern",
                    builder.entry("name", argument(builder, "name")),
                    builder.entry("base", argument(builder, "type")),
                    builder.entry("libraries", argument(builder, "libraries")),
                    builder.entry("attributes", argument(builder, "attributes")),
                    builder.entry("meta", argument(builder, "meta")),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        inner_statements,
        "c_array",
        builder.record(builder.entry("element", eval_type(builder)), builder.entry("count", int_type(builder))),
        eval_type(builder),
    )
    function_implementation(
        builder,
        inner_statements,
        "c_array",
        body(
            builder,
            builder.return_(
                construct(
                    builder,
                    "type_array",
                    builder.entry("element", argument(builder, "element")),
                    builder.entry("count", argument(builder, "count")),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        inner_statements,
        "c_field",
        builder.record(
            builder.entry("key", builder.module_builder.types_constkey()), builder.entry("type", eval_type(builder))
        ),
        object_type(builder, "llvm_field"),
    )
    function_implementation(
        builder,
        inner_statements,
        "c_field",
        body(
            builder,
            builder.return_(
                construct(
                    builder,
                    "llvm_field",
                    builder.entry("key", argument(builder, "key")),
                    builder.entry("type", argument(builder, "type")),
                )
            ),
        ),
    )
    _function_definition(
        builder, inner_statements, "c_tuple", builder.list_type(eval_type(builder)), eval_type(builder)
    )
    function_implementation(
        builder,
        inner_statements,
        "c_tuple",
        body(
            builder,
            builder.let("keys", builder.list_new(builder.module_builder.types_constkey())),
            count_let(builder, "key_index"),
            builder.foreach(
                builder.use("arg"),
                "_",
                builder.sequence(
                    push(
                        builder,
                        builder.use("keys"),
                        index_key(builder, builder.field(builder.use("key_index"), "value")),
                    ),
                    builder.increment(builder.field(builder.use("key_index"), "value")),
                ),
            ),
            builder.return_(_composite_type(builder, builder.use("arg"), builder.use("keys"), _held_new(builder))),
        ),
    )
    _function_definition(
        builder,
        inner_statements,
        "c_record",
        builder.map_type(builder.module_builder.types_constkey(), eval_type(builder)),
        eval_type(builder),
    )
    function_implementation(
        builder,
        inner_statements,
        "c_record",
        body(
            builder,
            builder.let("names", builder.list_new(builder.module_builder.types_constkey())),
            builder.let("byname", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))),
            builder.foreach(
                builder.use("arg"),
                "entry",
                builder.sequence(
                    builder.let("entry_key", builder.field(builder.use("entry"), "key")),
                    push(builder, builder.use("names"), builder.use("entry_key")),
                    builder.call_method(
                        builder.use("byname"),
                        "put",
                        builder.tuple(builder.use("entry_key"), builder.field(builder.use("entry"), "value")),
                    ),
                ),
            ),
            builder.let("order", builder.call(builder.eval_builtin("constkeys_canonical"), builder.use("names"))),
            builder.let("elements", builder.list_new(eval_type(builder))),
            builder.foreach(
                builder.use("order"),
                "key",
                push(
                    builder,
                    builder.use("elements"),
                    builder.call_method(builder.use("byname"), "get", builder.use("key")),
                ),
            ),
            builder.return_(
                _composite_type(
                    builder,
                    builder.use("elements"),
                    builder.use("order"),
                    _held_new(builder),
                )
            ),
        ),
    )
    # `record_declare(name)`: a record type with an identity and no fields yet, so pointers to it may appear in its
    # own fields; `record_implementation({record, fields})` gives it its fields once (in canonical key order, like
    # `record`).
    _function_definition(builder, inner_statements, "c_record_declare", string_type(builder), eval_type(builder))
    function_implementation(
        builder,
        inner_statements,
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
                        lowered_object_type(builder, "composite_name"),
                        construct(
                            builder,
                            "composite_name",
                            builder.entry("id", target_builder.fresh_unique(builder)),
                            builder.entry("name", builder.use("arg")),
                        ),
                    ),
                    implemented=builder.boolean(False),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        inner_statements,
        "c_record_implementation",
        builder.record(
            builder.entry("record", eval_type(builder)),
            builder.entry("fields", builder.map_type(builder.module_builder.types_constkey(), eval_type(builder))),
        ),
        builder.tuple(),
    )
    function_implementation(
        builder,
        inner_statements,
        "c_record_implementation",
        body(
            builder,
            builder.let("names", builder.list_new(builder.module_builder.types_constkey())),
            builder.let("byname", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))),
            builder.foreach(
                argument(builder, "fields"),
                "entry",
                builder.sequence(
                    builder.let("entry_key", builder.field(builder.use("entry"), "key")),
                    push(builder, builder.use("names"), builder.use("entry_key")),
                    builder.call_method(
                        builder.use("byname"),
                        "put",
                        builder.tuple(builder.use("entry_key"), builder.field(builder.use("entry"), "value")),
                    ),
                ),
            ),
            builder.let("order", builder.call(builder.eval_builtin("constkeys_canonical"), builder.use("names"))),
            builder.let("elements", builder.list_new(eval_type(builder))),
            builder.foreach(
                builder.use("order"),
                "key",
                push(
                    builder,
                    builder.use("elements"),
                    builder.call_method(builder.use("byname"), "get", builder.use("key")),
                ),
            ),
            builder.let(
                "declared",
                builder.call(
                    builder.module_builder.must_reinterpret(),
                    builder.tuple(argument(builder, "record"), lowered_object_type(builder, "type_composite")),
                ),
            ),
            builder.call_method(
                builder.use("declared"),
                "set_fields",
                builder.record(
                    builder.entry("elements", builder.use("elements")),
                    builder.entry("keys", builder.use("order")),
                    builder.entry("held", _held_new(builder)),
                ),
            ),
            builder.return_(builder.tuple()),
        ),
    )
    _function_definition(
        builder,
        inner_statements,
        "c_struct",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("fields", builder.list_type(object_type(builder, "llvm_field"))),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        inner_statements,
        "c_struct",
        body(
            builder,
            builder.return_(
                construct(
                    builder,
                    "type_struct",
                    builder.entry(
                        "name",
                        target_builder.symbol_of(
                            builder, argument(builder, "name"), target_builder.fresh_unique(builder)
                        ),
                    ),
                    builder.entry("fields", argument(builder, "fields")),
                    builder.entry("tail", builder.option_none(lowered_object_type(builder, "struct_tail"))),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        inner_statements,
        "c_tail",
        builder.record(
            builder.entry("views", builder.list_type(object_type(builder, "llvm_field"))),
            builder.entry("next", builder.module_builder.types_constkey()),
            builder.entry("after", builder.module_builder.types_constkey()),
            builder.entry("len", builder.list_type(builder.module_builder.types_constkey())),
            builder.entry("align", int_type(builder)),
        ),
        object_type(builder, "struct_tail"),
    )
    function_implementation(
        builder,
        inner_statements,
        "c_tail",
        body(
            builder,
            builder.return_(
                construct(
                    builder,
                    "struct_tail",
                    builder.entry("views", argument(builder, "views")),
                    builder.entry("next", argument(builder, "next")),
                    builder.entry("after", argument(builder, "after")),
                    builder.entry("len", argument(builder, "len")),
                    builder.entry("align", argument(builder, "align")),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        inner_statements,
        "c_struct_tail",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("fields", builder.list_type(object_type(builder, "llvm_field"))),
            builder.entry("tail", object_type(builder, "struct_tail")),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        inner_statements,
        "c_struct_tail",
        body(
            builder,
            builder.return_(
                construct(
                    builder,
                    "type_struct",
                    builder.entry(
                        "name",
                        target_builder.symbol_of(
                            builder, argument(builder, "name"), target_builder.fresh_unique(builder)
                        ),
                    ),
                    builder.entry("fields", argument(builder, "fields")),
                    builder.entry(
                        "tail",
                        builder.option_some(lowered_object_type(builder, "struct_tail"), argument(builder, "tail")),
                    ),
                )
            ),
        ),
    )
    for variadic in [False, True]:
        name = "c_function_variadic" if variadic else "c_function"
        _function_definition(
            builder,
            inner_statements,
            name,
            builder.record(
                builder.entry("parameters", builder.list_type(eval_type(builder))),
                builder.entry("return_type", eval_type(builder)),
            ),
            eval_type(builder),
        )
        function_implementation(
            builder,
            inner_statements,
            name,
            body(
                builder,
                builder.return_(
                    construct(
                        builder,
                        "type_function",
                        builder.entry("parameters", argument(builder, "parameters")),
                        builder.entry("return_type", argument(builder, "return_type")),
                        builder.entry("variadic", builder.boolean(variadic)),
                        builder.entry("throws", builder.option_none(eval_type(builder))),
                    )
                ),
            ),
        )
    # `function_throws{parameters, return_type, throws}`: a function type that throws `throws` (see exception.py).
    _function_definition(
        builder,
        inner_statements,
        "c_function_throws",
        builder.record(
            builder.entry("parameters", builder.list_type(eval_type(builder))),
            builder.entry("return_type", eval_type(builder)),
            builder.entry("throws", eval_type(builder)),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        inner_statements,
        "c_function_throws",
        body(
            builder,
            builder.return_(
                construct(
                    builder,
                    "type_function",
                    builder.entry("parameters", argument(builder, "parameters")),
                    builder.entry("return_type", argument(builder, "return_type")),
                    builder.entry("variadic", builder.boolean(False)),
                    builder.entry("throws", builder.option_some(eval_type(builder), argument(builder, "throws"))),
                )
            ),
        ),
    )
    _function_definition(builder, inner_statements, "c_range", eval_type(builder), builder.module_builder.eval_value())
    _function_definition(
        builder,
        inner_statements,
        "host_range_call",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("element", eval_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_range_call",
        body(
            builder,
            builder.let(
                "operand",
                unwrap_code_value_method(
                    builder,
                    _operand_current(builder, argument(builder, "element"), argument(builder, "cv")),
                ),
            ),
            builder.let(
                "under",
                builder.call(
                    builder.lower_use("c_tuple"),
                    builder.list_new(
                        eval_type(builder),
                        argument(builder, "element"),
                        argument(builder, "element"),
                        argument(builder, "element"),
                    ),
                ),
            ),
            builder.let(
                "range_type",
                builder.module_builder.as_(
                    construct(
                        builder,
                        "type_range",
                        builder.entry("element", argument(builder, "element")),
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
                                builder.module_builder.as_(
                                    builder.number(0), builder.lower(argument(builder, "element"))
                                ),
                                graft(builder, builder.use("operand")),
                                builder.module_builder.as_(
                                    builder.number(0), builder.lower(argument(builder, "element"))
                                ),
                            ),
                            builder.lower(builder.use("range_type")),
                        )
                    ),
                )
            ),
        ),
    )
    # Dependencies: a function or a zeroed global that a module gets only when code uses it. `function_dependency` and
    # `allocation_dependency` make callable const functions; a call defines the item in the current module on first use
    # (by name), then calls the function or yields the global's pointer. The definition travels in the const function.
    _function_definition(
        builder,
        inner_statements,
        "host_function_dependency_call",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("id", target_builder.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("symbol", string_type(builder)),
            builder.entry("parameters", builder.list_type(string_type(builder))),
            builder.entry("type", eval_type(builder)),
            builder.entry("strict", bool_type(builder)),
            builder.entry("cell", object_type(builder, "dependency_cell")),
            builder.entry("siphash_cell", object_type(builder, "dependency_cell")),
            builder.entry("argument", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_function_dependency_call")
    function_implementation(
        builder,
        inner_statements,
        "host_function_dependency_call",
        body(
            builder,
            builder.let("module", _current_module_must(builder)),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.field(builder.call_method(argument(builder, "cell"), "errs", builder.tuple()), "len"),
                        builder.int_of(0),
                    )
                ),
                target_builder.fail_errors(
                    builder, builder.call_method(argument(builder, "cell"), "errs", builder.tuple())
                ),
            ),
            # the builder needs the dependency: its cell, once (the assembler reads the unit from it)
            builder.call_method(
                builder.use("module"),
                "use_cell",
                builder.record(builder.entry("cell", argument(builder, "cell")), builder.entry("loc", loc(builder))),
            ),
            builder.let("function_reference", builder.concatenate(builder.string("@"), argument(builder, "symbol"))),
            builder.let(
                "ref",
                code_value_of(
                    builder,
                    code_none(builder, loc(builder)),
                    _llvm_value_new(builder, argument(builder, "type"), builder.use("function_reference")),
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
                            builder, xx(builder), argument(builder, "type"), aspect_interface(builder, "function")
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
    _function_definition(
        builder,
        inner_statements,
        "host_allocation_dependency_call",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("id", target_builder.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("type", eval_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_allocation_dependency_call")
    function_implementation(
        builder,
        inner_statements,
        "host_allocation_dependency_call",
        body(
            builder,
            builder.let("module", _current_module_must(builder)),
            builder.let(
                "ref",
                builder.call_method(
                    builder.use("module"),
                    "allocation_once",
                    builder.record(
                        builder.entry("id", argument(builder, "id")),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("type", argument(builder, "type")),
                    ),
                ),
            ),
            builder.let(
                "pointer_type", construct(builder, "type_pointer", builder.entry("pointee", argument(builder, "type")))
            ),
            builder.return_(
                code_value_of(
                    builder,
                    code_none(builder, loc(builder)),
                    _llvm_value_new(builder, builder.use("pointer_type"), builder.use("ref")),
                )
            ),
        ),
    )
    # Constant data as a dependency: `data_dependency({name, element, values})` (an array of integers of the element
    # type) defines a constant global on first use and yields its pointer.
    _function_definition(
        builder,
        inner_statements,
        "host_data_dependency_call",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("id", target_builder.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("element", eval_type(builder)),
            builder.entry("values", builder.list_type(int_type(builder))),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_data_dependency_call")
    function_implementation(
        builder,
        inner_statements,
        "host_data_dependency_call",
        body(
            builder,
            builder.let("module", _current_module_must(builder)),
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "element"), "aspect_integer")),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("llvm data_dependency element must be an integer type, not "),
                        type_description(builder, argument(builder, "element")),
                    ),
                ),
            ),
            builder.let(
                "min", aspect_call(builder, xx(builder), argument(builder, "element"), "aspect_integer", "min")
            ),
            builder.let(
                "max", aspect_call(builder, xx(builder), argument(builder, "element"), "aspect_integer", "max")
            ),
            builder.let("element_ir", builder.call_method(builder.use("module"), "ir", argument(builder, "element"))),
            builder.let("parts", builder.list_new(string_type(builder))),
            # every out-of-range value is reported
            builder.let("__value_errors", builder.call(errors_function(builder, "collector"), builder.tuple())),
            builder.foreach(
                argument(builder, "values"),
                "element_value",
                builder.sequence(
                    builder.if_only(
                        or_bool(
                            builder,
                            builder.module_builder.operator_lt(
                                builder.module_builder.as_(builder.use("element_value"), builder.types_double()),
                                builder.use("min"),
                            ),
                            builder.module_builder.operator_gt(
                                builder.module_builder.as_(builder.use("element_value"), builder.types_double()),
                                builder.use("max"),
                            ),
                        ),
                        builder.call(
                            errors_function(builder, "add"),
                            builder.tuple(
                                builder.use("__value_errors"),
                                error_code_value(
                                    builder,
                                    loc(builder),
                                    builder.concatenate(
                                        builder.string("llvm data_dependency value "),
                                        to_string(builder, builder.use("element_value")),
                                        builder.string(" is out of range for "),
                                        type_description(builder, argument(builder, "element")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    push(
                        builder,
                        builder.use("parts"),
                        builder.concatenate(
                            builder.use("element_ir"),
                            builder.string(" "),
                            to_string(builder, builder.use("element_value")),
                        ),
                    ),
                ),
            ),
            fail_if_any(builder, builder.use("__value_errors")),
            count_let(builder, "count"),
            count_loop(builder, "count", argument(builder, "values")),
            builder.let(
                "ref",
                builder.call_method(
                    builder.use("module"),
                    "constant_once",
                    builder.record(
                        builder.entry("id", argument(builder, "id")),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry(
                            "type",
                            construct(
                                builder,
                                "type_array",
                                builder.entry("element", argument(builder, "element")),
                                builder.entry("count", builder.field(builder.use("count"), "value")),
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
                    _llvm_value_new(
                        builder,
                        construct(builder, "type_pointer", builder.entry("pointee", argument(builder, "element"))),
                        builder.use("ref"),
                    ),
                )
            ),
        ),
    )
    # `c_string_dependency({name, text})` (NUL-terminated UTF-8) defines a constant global on first use and yields
    # `(ptr(u8), int)`: its pointer and the text's byte length (the terminator excluded).
    _function_definition(
        builder,
        inner_statements,
        "host_text_dependency_call",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("id", target_builder.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("text", string_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_text_dependency_call")
    function_implementation(
        builder,
        inner_statements,
        "host_text_dependency_call",
        body(
            builder,
            builder.let("module", _current_module_must(builder)),
            builder.let("u8", _integer_type(builder, "u8")),
            builder.let("element_ir", builder.call_method(builder.use("module"), "ir", builder.use("u8"))),
            builder.let("parts", builder.list_new(string_type(builder))),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), argument(builder, "text")),
                "byte",
                push(
                    builder,
                    builder.use("parts"),
                    builder.concatenate(
                        builder.use("element_ir"),
                        builder.string(" "),
                        to_string(
                            builder,
                            builder.module_builder.operator_and(
                                builder.module_builder.as_(builder.use("byte"), int_type(builder)), builder.int_of(255)
                            ),
                        ),
                    ),
                ),
            ),
            count_let(builder, "count"),
            count_loop(builder, "count", builder.use("parts")),
            push(builder, builder.use("parts"), builder.concatenate(builder.use("element_ir"), builder.string(" 0"))),
            builder.let(
                "ref",
                builder.call_method(
                    builder.use("module"),
                    "constant_once",
                    builder.record(
                        builder.entry("id", argument(builder, "id")),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry(
                            "type",
                            construct(
                                builder,
                                "type_array",
                                builder.entry("element", builder.use("u8")),
                                builder.entry(
                                    "count",
                                    builder.module_builder.operator_add(
                                        builder.field(builder.use("count"), "value"), builder.int_of(1)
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
                "pointer",
                code_value_of(
                    builder,
                    code_none(builder, loc(builder)),
                    _llvm_value_new(
                        builder,
                        construct(builder, "type_pointer", builder.entry("pointee", builder.use("u8"))),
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
                                graft(builder, builder.use("pointer")),
                                builder.lower(builder.field(builder.use("count"), "value")),
                            )
                        ),
                    ),
                )
            ),
        ),
    )
    # The dependencies as callable types: their function values define them in the module on first use.
    target_builder.define_empty_binding(builder, inner_statements, "binding_empty_value", "llvm empty value binding")
    target_builder.dependency_type(
        builder,
        inner_statements,
        "type_function_dependency",
        "llvm function dependency",
        [
            ("name", string_type(builder)),
            ("symbol", string_type(builder)),
            ("parameters", builder.list_type(string_type(builder))),
            ("type", eval_type(builder)),
            ("strict", bool_type(builder)),
            ("cell", object_type(builder, "dependency_cell")),
            ("siphash_cell", object_type(builder, "dependency_cell")),
            ("fails", object_type(builder, "failed_dependencies")),
        ],
        "host_function_dependency_call",
        True,
        "binding_empty_value",
        exception_type=lowered_interface_call_no_argument(
            builder,
            "aspect_function",
            "throws",
            aspect_of(builder, xx(builder), inner_field(builder, "type"), "aspect_function"),
        ),
        # the module's record of failed dependencies is for the body's compile (`function_implementation`), not a call
        uncalled=("fails",),
    )
    target_builder.dependency_type(
        builder,
        inner_statements,
        "type_allocation_dependency",
        "llvm allocation dependency",
        [("name", string_type(builder)), ("type", eval_type(builder))],
        "host_allocation_dependency_call",
        False,
        "binding_empty_value",
    )
    target_builder.dependency_type(
        builder,
        inner_statements,
        "type_data_dependency",
        "llvm data dependency",
        [
            ("name", string_type(builder)),
            ("element", eval_type(builder)),
            ("values", builder.list_type(int_type(builder))),
        ],
        "host_data_dependency_call",
        False,
        "binding_empty_value",
    )
    target_builder.dependency_type(
        builder,
        inner_statements,
        "type_text_dependency",
        "llvm text dependency",
        [("name", string_type(builder)), ("text", string_type(builder))],
        "host_text_dependency_call",
        False,
        "binding_empty_value",
    )
    _function_pointer_dependency_functions(builder, inner_statements)
    target_builder.dependency_type(
        builder,
        inner_statements,
        "type_function_pointer_dependency",
        "llvm function pointer data dependency",
        [
            ("name", string_type(builder)),
            ("element", eval_type(builder)),
            ("keys", builder.list_type(object_type(builder, "function_key"))),
        ],
        "host_function_pointer_dependency_call",
        False,
        "binding_empty_value",
    )
    # The range constructor as a callable type: its function value makes the range of its argument.
    define_interface(
        builder, inner_statements, "aspect_range_constructor", builder.entry("element", eval_type(builder))
    )
    define_object(
        builder,
        inner_statements,
        "range_constructor",
        "llvm range constructor",
        builder.record(builder.entry("element", eval_type(builder))),
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("range_constructor"),
            object_type(builder, "aspect_range_constructor"),
            builder.entry("element", inner_field(builder, "element")),
        )
    )
    self_type(
        builder,
        inner_statements,
        "range_constructor",
        builder.concatenate(
            builder.string("range("),
            interface_call_no_argument(builder, eval_type(builder), "desc", inner_field(builder, "element")),
            builder.string(") constructor"),
        ),
        builder.aspect_dispatch(aspect_id(builder, "function"), aspect_id(builder, "bind")),
        target_builder.no_cast_from(builder),
        target_builder.cast_from_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_range_constructor"),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "element"),
                        aspect_call(
                            builder, xx(builder), argument(builder, "other"), "aspect_range_constructor", "element"
                        ),
                    ),
                )
            ),
        ),
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("range_constructor"),
            aspect_interface(builder, "function"),
            builder.entry(
                "call",
                body(
                    builder,
                    builder.return_(
                        host_call_record(
                            builder,
                            "host_range_call",
                            builder.entry("xx", xx(builder)),
                            builder.entry("loc", loc(builder)),
                            builder.entry("element", inner_field(builder, "element")),
                            builder.entry("cv", argument(builder, "argument")),
                        )
                    ),
                ),
            ),
            builder.entry("exception_type", builder.option_type_lowered_none()),
        )
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("range_constructor"),
            builder.module_builder.eval_aspect_bind(),
            builder.entry("bind", target_builder.bind_empty(builder, "binding_empty_value")),
        )
    )
    function_implementation(
        builder,
        inner_statements,
        "c_range",
        body(
            builder,
            builder.return_(
                target_builder.lower_wrapper(
                    builder, construct(builder, "range_constructor", builder.entry("element", builder.use("arg")))
                )
            ),
        ),
    )
    # `function_dependency` and `function_dependency_strict` (the function defined strict, see
    # `llvm_module.function_at`).
    for name, strict in [("c_function_dependency", False), ("c_function_dependency_strict", True)]:
        _function_definition(
            builder,
            inner_statements,
            name,
            builder.record(
                builder.entry("name", string_type(builder)),
                builder.entry("parameters", builder.list_type(string_type(builder))),
                builder.entry("type", eval_type(builder)),
                builder.entry("body", builder.module_builder.types_expr()),
                builder.entry("siphash_cell", object_type(builder, "dependency_cell")),
                builder.entry("fails", object_type(builder, "failed_dependencies")),
            ),
            builder.module_builder.eval_value(),
        )
        function_implementation(
            builder,
            inner_statements,
            name,
            body(
                builder,
                builder.let("function_id", target_builder.fresh_unique(builder)),
                builder.let(
                    "cell",
                    target_builder.cell_new(
                        builder, "dependency_cell", builder.use("function_id"), argument(builder, "name")
                    ),
                ),
                *target_builder.dependency_compile(
                    builder,
                    _DEPENDENCY_COMPILE,
                    lambda field_name: {
                        "id": builder.use("function_id"),
                        "name": argument(builder, "name"),
                        "parameters": argument(builder, "parameters"),
                        "type": argument(builder, "type"),
                        "body": argument(builder, "body"),
                        "strict": builder.boolean(strict),
                        "cell": builder.use("cell"),
                        "siphash_cell": argument(builder, "siphash_cell"),
                    }[field_name],
                    lambda errors: builder.sequence(
                        builder.call_method(builder.use("cell"), "set_errs", errors),
                        builder.call_method(argument(builder, "fails"), "add", builder.use("cell")),
                        builder.sequence(),
                    ),
                ),
                builder.return_(
                    target_builder.lower_wrapper(
                        builder,
                        construct(
                            builder,
                            "type_function_dependency",
                            builder.entry("id", builder.use("function_id")),
                            builder.entry("name", argument(builder, "name")),
                            builder.entry(
                                "symbol",
                                target_builder.symbol_of(
                                    builder, argument(builder, "name"), builder.use("function_id")
                                ),
                            ),
                            builder.entry("parameters", argument(builder, "parameters")),
                            builder.entry("type", argument(builder, "type")),
                            builder.entry("strict", builder.boolean(strict)),
                            builder.entry("cell", builder.use("cell")),
                            builder.entry("siphash_cell", argument(builder, "siphash_cell")),
                            builder.entry("fails", argument(builder, "fails")),
                        ),
                    )
                ),
            ),
        )
    # `function_declare{name, parameters, type}` makes the dependency without its body, so bodies can refer to it (self
    # and mutual recursion); `function_implementation{dependency, body}` gives it its body, once, compiled then, and
    # yields the completed dependency.
    target_builder.dependency_declare_implementation(
        builder,
        inner_statements,
        "type_function_dependency",
        "llvm",
        declare_fields=(
            builder.entry(
                "symbol", target_builder.symbol_of(builder, argument(builder, "name"), builder.use("__function_id"))
            ),
            builder.entry("strict", builder.boolean(False)),
            builder.entry(
                "cell",
                target_builder.cell_new(
                    builder, "dependency_cell", builder.use("__function_id"), argument(builder, "name")
                ),
            ),
            builder.entry("siphash_cell", argument(builder, "siphash_cell")),
            builder.entry("fails", argument(builder, "fails")),
        ),
        compile_body=lambda builder, field: target_builder.dependency_compile(
            builder,
            _DEPENDENCY_COMPILE,
            field,
            lambda errs: builder.sequence(
                builder.call_method(field("cell"), "set_errs", errs),
                builder.call_method(field("fails"), "add", field("cell")),
                builder.sequence(),
            ),
        ),
        declare_args=(
            ("siphash_cell", object_type(builder, "dependency_cell")),
            ("fails", object_type(builder, "failed_dependencies")),
        ),
    )
    _function_definition(
        builder,
        inner_statements,
        "c_data_dependency",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("element", eval_type(builder)),
            builder.entry("values", builder.list_type(int_type(builder))),
        ),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        inner_statements,
        "c_data_dependency",
        body(
            builder,
            builder.return_(
                target_builder.lower_wrapper(
                    builder,
                    construct(
                        builder,
                        "type_data_dependency",
                        builder.entry("id", target_builder.fresh_unique(builder)),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("element", argument(builder, "element")),
                        builder.entry("values", argument(builder, "values")),
                    ),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        inner_statements,
        "c_fnptr_dep_keys",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("element", eval_type(builder)),
            builder.entry("keys", builder.list_type(object_type(builder, "function_key"))),
        ),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        inner_statements,
        "c_fnptr_dep_keys",
        body(
            builder,
            builder.return_(
                target_builder.lower_wrapper(
                    builder,
                    construct(
                        builder,
                        "type_function_pointer_dependency",
                        builder.entry("id", target_builder.fresh_unique(builder)),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("element", argument(builder, "element")),
                        builder.entry("keys", argument(builder, "keys")),
                    ),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        inner_statements,
        "c_c_string_dependency",
        builder.record(builder.entry("name", string_type(builder)), builder.entry("text", string_type(builder))),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        inner_statements,
        "c_c_string_dependency",
        body(
            builder,
            builder.return_(
                target_builder.lower_wrapper(
                    builder,
                    construct(
                        builder,
                        "type_text_dependency",
                        builder.entry("id", target_builder.fresh_unique(builder)),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("text", argument(builder, "text")),
                    ),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        inner_statements,
        "c_allocation_dependency",
        builder.record(builder.entry("name", string_type(builder)), builder.entry("type", eval_type(builder))),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        inner_statements,
        "c_allocation_dependency",
        body(
            builder,
            builder.return_(
                target_builder.lower_wrapper(
                    builder,
                    construct(
                        builder,
                        "type_allocation_dependency",
                        builder.entry("id", target_builder.fresh_unique(builder)),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("type", argument(builder, "type")),
                    ),
                )
            ),
        ),
    )
    accessor(builder, inner_statements, "llvm_value", "type", eval_type(builder))
    accessor(builder, inner_statements, "llvm_value", "source", object_type(builder, "value_source"))
    accessor(builder, inner_statements, "llvm_value", "raw_place", bool_type(builder))
    method(
        builder,
        inner_statements,
        "llvm_value",
        "reference",
        builder.tuple(),
        string_type(builder),
        builder.match_of(
            inner_field(builder, "source"),
            "payload",
            None,
            builder.entry("ssa", builder.use("payload")),
            builder.entry(
                "memory", builder.module_builder.panic(builder.string("llvm: value in memory used as an operand"))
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
        inner_statements,
        "llvm_value",
        "memory",
        builder.tuple(),
        string_type(builder),
        builder.match_of(
            inner_field(builder, "source"),
            "payload",
            None,
            builder.entry("memory", builder.use("payload")),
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
        inner_statements,
        "llvm_value",
        "is_memory",
        builder.tuple(),
        builder.module_builder.types_int(),
        builder.match_of(
            inner_field(builder, "source"),
            "payload",
            None,
            builder.entry("memory", builder.int_of(1)),
            builder.entry("ssa", builder.int_of(0)),
            builder.entry("comps", builder.int_of(0)),
            builder.entry("slot", builder.int_of(0)),
        ),
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("llvm_value"),
            builder.module_builder.eval_value(),
            builder.entry("type", inner_field(builder, "type")),
            builder.entry("artifact_exporter", target_builder.artifact_exporter_implementation(builder, "llvm_value")),
        )
    )
    accessor(builder, inner_statements, "llvm_field", "key", builder.module_builder.types_constkey())
    accessor(builder, inner_statements, "llvm_field", "type", eval_type(builder))
    accessor(builder, inner_statements, "struct_tail", "views", builder.list_type(object_type(builder, "llvm_field")))
    accessor(builder, inner_statements, "struct_tail", "next", builder.module_builder.types_constkey())
    accessor(builder, inner_statements, "struct_tail", "after", builder.module_builder.types_constkey())
    accessor(
        builder, inner_statements, "struct_tail", "len", builder.list_type(builder.module_builder.types_constkey())
    )
    accessor(builder, inner_statements, "struct_tail", "align", int_type(builder))
    accessor(builder, inner_statements, "llvm_target", "module", _llvm_module_type(builder))
    accessor(builder, inner_statements, "ir_context", "xx", xx_type(builder))
    accessor(builder, inner_statements, "ir_context", "module", _llvm_module_option_type(builder))
    accessor(builder, inner_statements, "instruction", "kind", object_type(builder, "instruction_kind"))
    accessor(builder, inner_statements, "instruction", "loc", _loc_option_type(builder))
    accessor(builder, inner_statements, "llvm_module", "id", target_builder.unique_type(builder))
    accessor(builder, inner_statements, "llvm_module", "structs", builder.list_type(eval_type(builder)))
    accessor(
        builder,
        inner_statements,
        "llvm_module",
        "globals",
        builder.list_type(object_type(builder, "global_definition")),
    )
    accessor(
        builder,
        inner_statements,
        "llvm_module",
        "constants",
        builder.list_type(object_type(builder, "global_definition")),
    )
    accessor(
        builder, inner_statements, "llvm_module", "funcs", builder.list_type(object_type(builder, "compiled_function"))
    )
    accessor(
        builder, inner_statements, "llvm_module", "uses", builder.list_type(object_type(builder, "dependency_use"))
    )
    accessor(builder, inner_statements, "llvm_module", "siphash_cell", object_type(builder, "dependency_cell"))
    target_builder.use_cell_method(builder, inner_statements, "llvm_module", "dependency_cell", "dependency_use")
    accessor(
        builder,
        inner_statements,
        "llvm_module",
        "exception_slots",
        builder.map_type(string_type(builder), string_type(builder)),
    )
    accessor(
        builder,
        inner_statements,
        "llvm_module",
        "exit_slots",
        builder.map_type(string_type(builder), string_type(builder)),
    )
    accessor(
        builder, inner_statements, "llvm_module", "suspends", builder.map_type(string_type(builder), code_type(builder))
    )
    accessor(builder, inner_statements, "llvm_module", "strict", bool_type(builder))
    for marker_object in [
        "llvm_field",
        "global_definition",
        "function_slot",
        "llvm_label",
        "instruction",
        "llvm_module",
    ]:
        marker_type(
            builder,
            inner_statements,
            marker_object,
            marker_object,
            marker_object + "_interface",
            builder.aspect_dispatch(lower_use(builder, marker_object + "_interface_id")),
        )
        inner_statements.append(
            builder.implement_interface(builder.use(marker_object), object_type(builder, marker_object + "_interface"))
        )
    accessor(builder, inner_statements, "global_definition", "name", string_type(builder))
    accessor(builder, inner_statements, "global_definition", "type", eval_type(builder))
    accessor(builder, inner_statements, "global_definition", "init", string_type(builder))
    accessor(builder, inner_statements, "function_slot", "name", string_type(builder))
    accessor(builder, inner_statements, "function_slot", "type", eval_type(builder))
    accessor(builder, inner_statements, "llvm_label", "key", builder.types_jump_key())
    accessor(builder, inner_statements, "llvm_label", "name", string_type(builder))
    method(
        builder,
        inner_statements,
        "llvm_module",
        "xx",
        builder.tuple(),
        builder.types_expr_context(),
        inner_field(builder, "xx", "value"),
    )
    inner_statements.append(
        builder.method_implementation(
            builder.use("llvm_module"),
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
        inner_statements,
        "llvm_module",
        "fresh_number",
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
        inner_statements,
        "llvm_module",
        "fresh",
        builder.tuple(),
        string_type(builder),
        builder.concatenate(
            builder.string("%t"),
            to_string(builder, builder.call_method(outer(builder), "fresh_number", builder.tuple())),
        ),
    )
    method(
        builder,
        inner_statements,
        "llvm_module",
        "fresh_label",
        builder.tuple(),
        string_type(builder),
        builder.concatenate(
            builder.string("L"),
            to_string(builder, builder.call_method(outer(builder), "fresh_number", builder.tuple())),
        ),
    )
    method(
        builder,
        inner_statements,
        "llvm_module",
        "slot",
        eval_type(builder),
        string_type(builder),
        builder.sequence(
            builder.let(
                "name",
                builder.concatenate(
                    builder.string("%s"),
                    to_string(builder, builder.call_method(outer(builder), "fresh_number", builder.tuple())),
                ),
            ),
            push(
                builder,
                inner_field(builder, "slots"),
                construct(
                    builder,
                    "function_slot",
                    builder.entry("name", builder.use("name")),
                    builder.entry("type", builder.use("arg")),
                ),
            ),
            builder.return_(builder.use("name")),
        ),
    )
    method(
        builder,
        inner_statements,
        "llvm_module",
        "label_of",
        builder.types_jump_key(),
        string_type(builder),
        builder.sequence(
            builder.let(
                "state",
                builder.record(
                    builder.entry("name", builder.string_constant("")), builder.entry("hit", bool_false(builder))
                ),
            ),
            builder.foreach(
                inner_field(builder, "labels"),
                "label_entry",
                builder.sequence(
                    builder.let("label", builder.use("label_entry")),
                    builder.if_only(
                        builder.equal(
                            builder.call_method(builder.use("label"), "key", builder.tuple()), builder.use("arg")
                        ),
                        builder.sequence(
                            builder.module_builder.set(
                                builder.field(builder.use("state"), "name"),
                                builder.call_method(builder.use("label"), "name", builder.tuple()),
                            ),
                            builder.module_builder.set(
                                builder.field(builder.use("state"), "hit"), builder.boolean(True)
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("state"), "hit")),
                builder.sequence(
                    builder.module_builder.set(
                        builder.field(builder.use("state"), "name"),
                        builder.call_method(outer(builder), "fresh_label", builder.tuple()),
                    ),
                    push(
                        builder,
                        inner_field(builder, "labels"),
                        construct(
                            builder,
                            "llvm_label",
                            builder.entry("key", builder.use("arg")),
                            builder.entry("name", builder.field(builder.use("state"), "name")),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.field(builder.use("state"), "name")),
        ),
    )
    method(
        builder,
        inner_statements,
        "llvm_module",
        "ir",
        eval_type(builder),
        string_type(builder),
        _host_ir_call(
            builder,
            inner_field(builder, "xx", "value"),
            builder.option_some(lowered_object_type(builder, "llvm_module"), outer(builder)),
            builder.use("arg"),
        ),
    )
    method(
        builder,
        inner_statements,
        "llvm_module",
        "use_struct",
        eval_type(builder),
        string_type(builder),
        builder.sequence(
            builder.let(
                "name",
                aspect_call(builder, inner_field(builder, "xx", "value"), builder.use("arg"), "aspect_struct", "name"),
            ),
            builder.let("state", builder.record(builder.entry("hit", bool_false(builder)))),
            builder.foreach(
                inner_field(builder, "structs"),
                "struct_type",
                builder.if_only(
                    builder.equal(
                        aspect_call(
                            builder,
                            inner_field(builder, "xx", "value"),
                            builder.use("struct_type"),
                            "aspect_struct",
                            "name",
                        ),
                        builder.use("name"),
                    ),
                    builder.module_builder.set(builder.field(builder.use("state"), "hit"), builder.boolean(True)),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("state"), "hit")),
                builder.sequence(
                    push(builder, inner_field(builder, "structs"), builder.use("arg")),
                    builder.let("parts", builder.list_new(string_type(builder))),
                    builder.foreach(
                        aspect_call(
                            builder, inner_field(builder, "xx", "value"), builder.use("arg"), "aspect_struct", "fields"
                        ),
                        "field",
                        push(
                            builder,
                            builder.use("parts"),
                            _ir_of(builder, builder.call_method(builder.use("field"), "type", builder.tuple())),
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
        inner_statements,
        "llvm_module",
        "typed",
        _llvm_value_type(builder),
        string_type(builder),
        builder.concatenate(
            _ir_of(builder, _value_type_of(builder, builder.use("arg"))),
            builder.string(" "),
            _value_reference(builder, builder.use("arg")),
        ),
    )
    method(
        builder,
        inner_statements,
        "llvm_module",
        "parameters_ir",
        eval_type(builder),
        string_type(builder),
        host_call_record(
            builder,
            "host_parameters_ir",
            builder.entry("xx", inner_field(builder, "xx", "value")),
            builder.entry("module", builder.option_some(lowered_object_type(builder, "llvm_module"), outer(builder))),
            builder.entry("type", builder.use("arg")),
        ),
    )
    method(
        builder,
        inner_statements,
        "llvm_module",
        "call_signature",
        eval_type(builder),
        string_type(builder),
        builder.sequence(
            builder.return_(
                builder.if_else(
                    lowered_interface_call_no_argument(
                        builder,
                        "aspect_function",
                        "variadic",
                        aspect_of(builder, inner_field(builder, "xx", "value"), builder.use("arg"), "aspect_function"),
                    ),
                    _ir_of(builder, builder.use("arg")),
                    _ir_of(builder, exception.abi_of(builder, inner_field(builder, "xx", "value"), builder.use("arg"))),
                )
            )
        ),
    )
    method(
        builder,
        inner_statements,
        "llvm_module",
        "render_instructions",
        builder.list_type(object_type(builder, "instruction")),
        _rendered_type(builder),
        builder.sequence(
            *_rendered_lets(builder),
            count_let(builder, "instruction_index"),
            builder.let(
                "state",
                builder.record(
                    builder.entry("open", target_builder.bool_true(builder)),
                    builder.entry("pending", builder.option_none(string_type(builder))),
                ),
            ),
            builder.let("references", builder.map_new(string_type(builder), builder.module_builder.types_int_box())),
            builder.foreach(
                builder.use("arg"),
                "defining_instruction",
                builder.match_of(
                    builder.call_method(builder.use("defining_instruction"), "kind", builder.tuple()),
                    "p",
                    builder.sequence(),
                    builder.entry(
                        "label",
                        builder.call_method(
                            builder.use("references"),
                            "put",
                            builder.tuple(parameter_field(builder, "name"), number(builder, 0)),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                builder.use("arg"),
                "referencing_instruction",
                builder.match_of(
                    builder.call_method(builder.use("referencing_instruction"), "kind", builder.tuple()),
                    "p",
                    builder.sequence(),
                    builder.entry("br", _count_reference(builder, parameter_field(builder, "name"))),
                    builder.entry(
                        "br_conditional",
                        builder.sequence(
                            _count_reference(builder, parameter_field(builder, "label_true")),
                            _count_reference(builder, parameter_field(builder, "label_false")),
                        ),
                    ),
                    builder.entry(
                        "switch",
                        builder.sequence(
                            _count_reference(builder, parameter_field(builder, "default")),
                            builder.foreach(
                                parameter_field(builder, "cases"),
                                "switch_case",
                                _count_reference(builder, builder.field(builder.use("switch_case"), "label")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                builder.use("arg"),
                "current_instruction",
                builder.sequence(
                    builder.let(
                        "current_kind", builder.call_method(builder.use("current_instruction"), "kind", builder.tuple())
                    ),
                    *_current_location_lets(builder),
                    builder.if_only(
                        builder.equal(
                            builder.match_of(
                                builder.use("current_kind"),
                                "other_kind",
                                builder.int_of(0),
                                builder.entry("label", builder.int_of(1)),
                            ),
                            number(builder, 0),
                        ),
                        _flush_pending(builder),
                    ),
                    builder.match_of(
                        builder.use("current_kind"),
                        "p",
                        None,
                        builder.entry("metadata", builder.sequence()),
                        builder.entry(
                            "label",
                            builder.sequence(
                                builder.if_only(
                                    builder.field(builder.use("state"), "open"),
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
                                            builder.field(builder.field(builder.use("state"), "pending"), "is_some"),
                                            builder.equal(
                                                builder.field(builder.field(builder.use("state"), "pending"), "value"),
                                                parameter_field(builder, "name"),
                                            ),
                                        ),
                                        builder.equal(
                                            builder.module_builder.as_(
                                                builder.call_method(
                                                    builder.use("references"), "get", parameter_field(builder, "name")
                                                ),
                                                builder.module_builder.types_int(),
                                            ),
                                            number(builder, 1),
                                        ),
                                    ),
                                    builder.module_builder.set(
                                        builder.field(builder.use("state"), "pending"),
                                        builder.option_none(string_type(builder)),
                                    ),
                                    builder.sequence(
                                        _flush_pending(builder),
                                        _emit_bare(
                                            builder,
                                            builder.concatenate(parameter_field(builder, "name"), builder.string(":")),
                                        ),
                                    ),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("state"), "open"), builder.boolean(True)
                                ),
                            ),
                        ),
                        builder.entry(
                            "br",
                            builder.sequence(
                                builder.module_builder.set(
                                    builder.field(builder.use("state"), "pending"),
                                    builder.option_some(string_type(builder), parameter_field(builder, "name")),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("state"), "open"), builder.boolean(False)
                                ),
                            ),
                        ),
                        builder.entry(
                            "br_conditional",
                            _render_terminator(
                                builder,
                                builder.string("  br i1 "),
                                _value_reference(builder, parameter_field(builder, "condition")),
                                builder.string(", label %"),
                                parameter_field(builder, "label_true"),
                                builder.string(", label %"),
                                parameter_field(builder, "label_false"),
                            ),
                        ),
                        builder.entry(
                            "switch",
                            builder.sequence(
                                builder.let(
                                    "switch_type",
                                    _ir_of(builder, _value_type_of(builder, parameter_field(builder, "value"))),
                                ),
                                builder.let("case_lines", builder.list_new(string_type(builder))),
                                builder.foreach(
                                    parameter_field(builder, "cases"),
                                    "switch_case",
                                    push(
                                        builder,
                                        builder.use("case_lines"),
                                        builder.concatenate(
                                            builder.use("switch_type"),
                                            builder.string(" "),
                                            builder.field(builder.use("switch_case"), "value"),
                                            builder.string(", label %"),
                                            builder.field(builder.use("switch_case"), "label"),
                                        ),
                                    ),
                                ),
                                _render_terminator(
                                    builder,
                                    builder.string("  switch "),
                                    builder.use("switch_type"),
                                    builder.string(" "),
                                    _value_reference(builder, parameter_field(builder, "value")),
                                    builder.string(", label %"),
                                    parameter_field(builder, "default"),
                                    builder.string(" [ "),
                                    builder.join(builder.use("case_lines"), " "),
                                    builder.string(" ]"),
                                ),
                            ),
                        ),
                        builder.entry(
                            "binary_operator",
                            _render_arm(
                                builder,
                                builder.string("  "),
                                _value_reference(builder, parameter_field(builder, "result")),
                                builder.string(" = "),
                                parameter_field(builder, "operator"),
                                builder.string(" "),
                                _ir_of(builder, _value_type_of(builder, parameter_field(builder, "left"))),
                                builder.string(" "),
                                _value_reference(builder, parameter_field(builder, "left")),
                                builder.string(", "),
                                _value_reference(builder, parameter_field(builder, "right")),
                            ),
                        ),
                        builder.entry(
                            "compare",
                            _render_arm(
                                builder,
                                builder.string("  "),
                                _value_reference(builder, parameter_field(builder, "result")),
                                builder.string(" = "),
                                parameter_field(builder, "operator"),
                                builder.string(" "),
                                _ir_of(builder, _value_type_of(builder, parameter_field(builder, "left"))),
                                builder.string(" "),
                                _value_reference(builder, parameter_field(builder, "left")),
                                builder.string(", "),
                                _value_reference(builder, parameter_field(builder, "right")),
                            ),
                        ),
                        builder.entry(
                            "unary_operator",
                            _render_arm(
                                builder,
                                builder.string("  "),
                                _value_reference(builder, parameter_field(builder, "result")),
                                builder.string(" = "),
                                parameter_field(builder, "operator"),
                                builder.string(" "),
                                _typed_of(builder, parameter_field(builder, "operand")),
                            ),
                        ),
                        builder.entry(
                            "convert",
                            _render_arm(
                                builder,
                                builder.string("  "),
                                _value_reference(builder, parameter_field(builder, "result")),
                                builder.string(" = "),
                                parameter_field(builder, "operator"),
                                builder.string(" "),
                                _typed_of(builder, parameter_field(builder, "operand")),
                                builder.string(" to "),
                                _ir_of(builder, parameter_field(builder, "to")),
                            ),
                        ),
                        builder.entry(
                            "load",
                            _render_arm(
                                builder,
                                builder.string("  "),
                                _value_reference(builder, parameter_field(builder, "result")),
                                builder.string(" = load "),
                                _ir_of(builder, _value_type_of(builder, parameter_field(builder, "result"))),
                                builder.string(", ptr "),
                                parameter_field(builder, "pointer"),
                            ),
                        ),
                        builder.entry(
                            "store",
                            _render_arm(
                                builder,
                                builder.string("  store "),
                                _typed_of(builder, parameter_field(builder, "value")),
                                builder.string(", ptr "),
                                parameter_field(builder, "pointer"),
                            ),
                        ),
                        builder.entry(
                            "atomic_load",
                            _render_arm(
                                builder,
                                builder.string("  "),
                                _value_reference(builder, parameter_field(builder, "result")),
                                builder.string(" = load atomic "),
                                _ir_of(builder, _value_type_of(builder, parameter_field(builder, "result"))),
                                builder.string(", ptr "),
                                parameter_field(builder, "ptr"),
                                builder.string(" "),
                                parameter_field(builder, "ordering"),
                                builder.string(", align "),
                                to_string(builder, parameter_field(builder, "align")),
                            ),
                        ),
                        builder.entry(
                            "atomic_store",
                            _render_arm(
                                builder,
                                builder.string("  store atomic "),
                                _typed_of(builder, parameter_field(builder, "value")),
                                builder.string(", ptr "),
                                parameter_field(builder, "ptr"),
                                builder.string(" "),
                                parameter_field(builder, "ordering"),
                                builder.string(", align "),
                                to_string(builder, parameter_field(builder, "align")),
                            ),
                        ),
                        builder.entry(
                            "atomicrmw",
                            _render_arm(
                                builder,
                                builder.string("  "),
                                _value_reference(builder, parameter_field(builder, "result")),
                                builder.string(" = atomicrmw "),
                                parameter_field(builder, "op"),
                                builder.string(" ptr "),
                                parameter_field(builder, "ptr"),
                                builder.string(", "),
                                _typed_of(builder, parameter_field(builder, "value")),
                                builder.string(" "),
                                parameter_field(builder, "ordering"),
                                builder.string(", align "),
                                to_string(builder, parameter_field(builder, "align")),
                            ),
                        ),
                        builder.entry(
                            "cmpxchg",
                            builder.sequence(
                                _render_arm(
                                    builder,
                                    builder.string("  "),
                                    parameter_field(builder, "aggregate"),
                                    builder.string(" = cmpxchg ptr "),
                                    parameter_field(builder, "ptr"),
                                    builder.string(", "),
                                    _typed_of(builder, parameter_field(builder, "compare")),
                                    builder.string(", "),
                                    _typed_of(builder, parameter_field(builder, "new")),
                                    builder.string(" "),
                                    parameter_field(builder, "success"),
                                    builder.string(" "),
                                    parameter_field(builder, "failure"),
                                    builder.string(", align "),
                                    to_string(builder, parameter_field(builder, "align")),
                                ),
                                _render_arm(
                                    builder,
                                    builder.string("  "),
                                    _value_reference(builder, parameter_field(builder, "result")),
                                    builder.string(" = extractvalue { "),
                                    _ir_of(builder, _value_type_of(builder, parameter_field(builder, "result"))),
                                    builder.string(", i1 } "),
                                    parameter_field(builder, "aggregate"),
                                    builder.string(", 0"),
                                ),
                            ),
                        ),
                        builder.entry(
                            "fence",
                            _render_arm(builder, builder.string("  fence "), parameter_field(builder, "ordering")),
                        ),
                        builder.entry(
                            "getelementptr",
                            builder.sequence(
                                builder.let("parts", builder.list_new(string_type(builder))),
                                builder.foreach(
                                    parameter_field(builder, "indices"),
                                    "index",
                                    push(builder, builder.use("parts"), _typed_of(builder, builder.use("index"))),
                                ),
                                _render_arm(
                                    builder,
                                    builder.string("  "),
                                    _value_reference(builder, parameter_field(builder, "result")),
                                    builder.string(" = getelementptr inbounds "),
                                    _ir_of(builder, parameter_field(builder, "base")),
                                    builder.string(", ptr "),
                                    parameter_field(builder, "pointer"),
                                    builder.string(", "),
                                    builder.join(builder.use("parts"), ", "),
                                ),
                            ),
                        ),
                        builder.entry(
                            "insertvalue",
                            _render_arm(
                                builder,
                                builder.string("  "),
                                _value_reference(builder, parameter_field(builder, "result")),
                                builder.string(" = insertvalue "),
                                builder.if_else(
                                    builder.field(parameter_field(builder, "aggregate"), "is_some"),
                                    _typed_of(builder, builder.field(parameter_field(builder, "aggregate"), "value")),
                                    builder.concatenate(
                                        _ir_of(builder, parameter_field(builder, "type")), builder.string(" undef")
                                    ),
                                ),
                                builder.string(", "),
                                _typed_of(builder, parameter_field(builder, "value")),
                                builder.string(", "),
                                to_string(builder, parameter_field(builder, "index")),
                            ),
                        ),
                        builder.entry(
                            "extractvalue",
                            _render_arm(
                                builder,
                                builder.string("  "),
                                _value_reference(builder, parameter_field(builder, "result")),
                                builder.string(" = extractvalue "),
                                _typed_of(builder, parameter_field(builder, "aggregate")),
                                builder.string(", "),
                                to_string(builder, parameter_field(builder, "index")),
                            ),
                        ),
                        builder.entry(
                            "call",
                            builder.sequence(
                                builder.let("parts", builder.list_new(string_type(builder))),
                                builder.foreach(
                                    parameter_field(builder, "arguments"),
                                    "call_argument",
                                    push(
                                        builder, builder.use("parts"), _typed_of(builder, builder.use("call_argument"))
                                    ),
                                ),
                                _render_arm(
                                    builder,
                                    builder.string("  "),
                                    builder.if_else(
                                        builder.field(parameter_field(builder, "result"), "is_some"),
                                        builder.concatenate(
                                            _value_reference(
                                                builder, builder.field(parameter_field(builder, "result"), "value")
                                            ),
                                            builder.string(" = "),
                                        ),
                                        builder.string_constant(""),
                                    ),
                                    builder.string("call "),
                                    builder.call_method(
                                        outer(builder),
                                        "call_signature",
                                        _value_type_of(builder, parameter_field(builder, "function")),
                                    ),
                                    builder.string(" "),
                                    _value_reference(builder, parameter_field(builder, "function")),
                                    builder.string("("),
                                    builder.join(builder.use("parts"), ", "),
                                    builder.string(")"),
                                    _strictfp_attribute(builder),
                                ),
                            ),
                        ),
                        builder.entry(
                            "ret",
                            _render_terminator(
                                builder,
                                builder.string("  ret "),
                                builder.if_else(
                                    builder.field(parameter_field(builder, "value"), "is_some"),
                                    _typed_of(builder, builder.field(parameter_field(builder, "value"), "value")),
                                    builder.string_constant("void"),
                                ),
                            ),
                        ),
                        builder.entry(
                            "float_constrained",
                            builder.sequence(
                                builder.let("parts", builder.list_new(string_type(builder))),
                                builder.foreach(
                                    parameter_field(builder, "arguments"),
                                    "call_argument",
                                    push(
                                        builder, builder.use("parts"), _typed_of(builder, builder.use("call_argument"))
                                    ),
                                ),
                                builder.foreach(
                                    parameter_field(builder, "metadata"),
                                    "metadata_argument",
                                    push(
                                        builder,
                                        builder.use("parts"),
                                        builder.concatenate(
                                            builder.string("metadata "), builder.use("metadata_argument")
                                        ),
                                    ),
                                ),
                                _render_arm(
                                    builder,
                                    builder.string("  "),
                                    _value_reference(builder, parameter_field(builder, "result")),
                                    builder.string(" = call "),
                                    _ir_of(builder, parameter_field(builder, "return_type")),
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
                                builder.let("argument_index", builder.record(builder.entry("i", builder.int_of(0)))),
                                builder.foreach(
                                    parameter_field(builder, "arguments"),
                                    "call_argument",
                                    builder.sequence(
                                        builder.let(
                                            "is_indirect", builder.record(builder.entry("value", bool_false(builder)))
                                        ),
                                        builder.foreach(
                                            parameter_field(builder, "indirect"),
                                            "indirect_index",
                                            builder.if_only(
                                                builder.equal(
                                                    builder.use("indirect_index"),
                                                    builder.field(builder.use("argument_index"), "i"),
                                                ),
                                                builder.module_builder.set(
                                                    builder.field(builder.use("is_indirect"), "value"),
                                                    builder.boolean(True),
                                                ),
                                            ),
                                        ),
                                        push(
                                            builder,
                                            builder.use("parts"),
                                            builder.if_else(
                                                builder.field(builder.use("is_indirect"), "value"),
                                                builder.concatenate(
                                                    builder.string("ptr elementtype("),
                                                    _ir_of(
                                                        builder,
                                                        aspect_call(
                                                            builder,
                                                            inner_field(builder, "xx", "value"),
                                                            _value_type_of(builder, builder.use("call_argument")),
                                                            "aspect_pointer",
                                                            "pointee",
                                                        ),
                                                    ),
                                                    builder.string(") "),
                                                    _value_reference(builder, builder.use("call_argument")),
                                                ),
                                                _typed_of(builder, builder.use("call_argument")),
                                            ),
                                        ),
                                        builder.increment(builder.field(builder.use("argument_index"), "i")),
                                    ),
                                ),
                                _render_arm(
                                    builder,
                                    builder.string("  "),
                                    builder.if_else(
                                        builder.field(parameter_field(builder, "result"), "is_some"),
                                        builder.concatenate(
                                            _value_reference(
                                                builder, builder.field(parameter_field(builder, "result"), "value")
                                            ),
                                            builder.string(" = "),
                                        ),
                                        builder.string_constant(""),
                                    ),
                                    builder.string("call "),
                                    _ir_of(builder, parameter_field(builder, "return_type")),
                                    builder.string(" "),
                                    parameter_field(builder, "callee"),
                                    builder.string("("),
                                    builder.join(builder.use("parts"), ", "),
                                    builder.string(")"),
                                    _strictfp_attribute(builder),
                                ),
                            ),
                        ),
                        builder.entry(
                            "trap",
                            builder.sequence(
                                _emit_at(
                                    builder,
                                    builder.concatenate(
                                        builder.string("  call void @llvm.trap()"), _strictfp_attribute(builder)
                                    ),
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
                            "exception_check",
                            builder.module_builder.panic(
                                builder.string("llvm: an exception check survived to rendering")
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("instruction_index"), "value")),
                ),
            ),
            _flush_pending(builder),
            builder.if_only(
                builder.field(builder.use("state"), "open"),
                builder.module_builder.panic(builder.string("llvm: function body does not end in a terminator")),
            ),
            _run_flush(builder),
            builder.return_(_rendered_record(builder)),
        ),
    )
    _llvm_module_render(builder, inner_statements)
    _llvm_module_debug_methods(builder, inner_statements)
    inner_statements.append(_llvm_module_metadata_method(builder))
    # `mint(hint)`: a symbol unique in this builder and across every compile: `<hint>.<this builder's identity>.<n>`
    # (the hint only makes the output readable).
    method(
        builder,
        inner_statements,
        "llvm_module",
        "mint",
        string_type(builder),
        string_type(builder),
        builder.concatenate(
            target_builder.symbol_of(builder, builder.use("arg"), inner_field(builder, "id")),
            builder.string("."),
            to_string(builder, builder.call_method(outer(builder), "fresh_number", builder.tuple())),
        ),
    )
    # `needs()`: this builder's items as a unit's needs (the same lists).
    method(
        builder,
        inner_statements,
        "llvm_module",
        "needs",
        builder.tuple(),
        object_type(builder, "unit_needs"),
        construct(
            builder,
            "unit_needs",
            builder.entry("id", inner_field(builder, "id")),
            builder.entry("structs", inner_field(builder, "structs")),
            builder.entry("globals", inner_field(builder, "globals")),
            builder.entry("constants", inner_field(builder, "constants")),
            builder.entry("meta", inner_field(builder, "meta")),
            builder.entry("funcs", inner_field(builder, "funcs")),
            builder.entry("uses", inner_field(builder, "uses")),
        ),
    )
    target_builder.builder_child(
        builder,
        inner_statements,
        "llvm_module",
        lambda id_: [builder.let("new_module", _llvm_module_new(builder, id_, inner_field(builder, "siphash_cell")))],
    )
    # A zeroed global a dependency defines (named by its identity; once per builder, the assembler merges by name).
    method(
        builder,
        inner_statements,
        "llvm_module",
        "allocation_once",
        builder.record(
            builder.entry("id", target_builder.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("type", eval_type(builder)),
        ),
        string_type(builder),
        builder.call_method(
            outer(builder),
            "global_at",
            builder.record(
                builder.entry("constant", builder.boolean(False)),
                builder.entry(
                    "name",
                    builder.concatenate(
                        builder.string("@"),
                        target_builder.symbol_of(builder, argument(builder, "name"), argument(builder, "id")),
                    ),
                ),
                builder.entry("type", argument(builder, "type")),
                builder.entry("init", builder.string("zeroinitializer")),
            ),
        ),
    )
    # A constant global a dependency defines (named by its identity; once per builder).
    method(
        builder,
        inner_statements,
        "llvm_module",
        "constant_once",
        builder.record(
            builder.entry("id", target_builder.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("init", string_type(builder)),
        ),
        string_type(builder),
        builder.call_method(
            outer(builder),
            "global_at",
            builder.record(
                builder.entry("constant", builder.boolean(True)),
                builder.entry(
                    "name",
                    builder.concatenate(
                        builder.string("@"),
                        target_builder.symbol_of(builder, argument(builder, "name"), argument(builder, "id")),
                    ),
                ),
                builder.entry("type", argument(builder, "type")),
                builder.entry("init", argument(builder, "init")),
            ),
        ),
    )
    # `global_at{constant, name, type, init}`: the global `name` (a symbol) in this builder's globals or constants,
    # added unless it is there already; the name.
    method(
        builder,
        inner_statements,
        "llvm_module",
        "global_at",
        builder.record(
            builder.entry("constant", bool_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("init", string_type(builder)),
        ),
        string_type(builder),
        builder.sequence(
            builder.let(
                "global_list",
                builder.if_else(
                    argument(builder, "constant"), inner_field(builder, "constants"), inner_field(builder, "globals")
                ),
            ),
            builder.let("present", builder.record(builder.entry("value", bool_false(builder)))),
            builder.foreach(
                builder.use("global_list"),
                "existing_global",
                builder.if_only(
                    builder.equal(
                        builder.call_method(builder.use("existing_global"), "name", builder.tuple()),
                        argument(builder, "name"),
                    ),
                    builder.module_builder.set(builder.field(builder.use("present"), "value"), builder.boolean(True)),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("present"), "value")),
                push(
                    builder,
                    builder.use("global_list"),
                    construct(
                        builder,
                        "global_definition",
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("type", argument(builder, "type")),
                        builder.entry("init", argument(builder, "init")),
                    ),
                ),
            ),
            builder.return_(argument(builder, "name")),
        ),
    )
    method(
        builder,
        inner_statements,
        "llvm_module",
        "add_global",
        builder.record(
            builder.entry("constant", bool_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("init", string_type(builder)),
        ),
        string_type(builder),
        builder.call_method(
            outer(builder),
            "global_at",
            builder.record(
                builder.entry("constant", argument(builder, "constant")),
                builder.entry(
                    "name",
                    builder.concatenate(
                        builder.string("@"), builder.call_method(outer(builder), "mint", argument(builder, "name"))
                    ),
                ),
                builder.entry("type", argument(builder, "type")),
                builder.entry("init", argument(builder, "init")),
            ),
        ),
    )
    method(
        builder,
        inner_statements,
        "llvm_module",
        "add_c_string",
        string_type(builder),
        string_type(builder),
        builder.sequence(
            builder.let("bytes", builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg"))),
            builder.let("parts", builder.list_new(string_type(builder))),
            builder.foreach(
                builder.use("bytes"),
                "byte",
                push(
                    builder,
                    builder.use("parts"),
                    builder.concatenate(
                        builder.string("i8 "),
                        to_string(
                            builder,
                            builder.module_builder.operator_and(
                                builder.module_builder.as_(builder.use("byte"), builder.module_builder.types_int()),
                                number(builder, 255),
                            ),
                        ),
                    ),
                ),
            ),
            push(builder, builder.use("parts"), builder.string("i8 0")),
            builder.let(
                "global_name",
                builder.concatenate(
                    builder.string("@"), builder.call_method(outer(builder), "mint", builder.string("str"))
                ),
            ),
            push(
                builder,
                inner_field(builder, "constants"),
                construct(
                    builder,
                    "global_definition",
                    builder.entry("name", builder.use("global_name")),
                    builder.entry(
                        "type",
                        construct(
                            builder,
                            "type_array",
                            builder.entry("element", _integer_type(builder, "u8")),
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
            builder.return_(builder.use("global_name")),
        ),
    )
    method(
        builder,
        inner_statements,
        "llvm_module",
        "function",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("parameters", builder.list_type(string_type(builder))),
            builder.entry("type", eval_type(builder)),
            builder.entry("body", builder.module_builder.types_expr()),
            builder.entry("public", bool_type(builder)),
            builder.entry("strict", bool_type(builder)),
            builder.entry("attributes", string_type(builder)),
        ),
        eresult_string_type(builder),
        body(
            builder,
            # A public function keeps its name and is exported under it (the name is its interface: the C entry
            # point is the platform layer's); any other function's name is a hint, its symbol minted from the
            # function's identity. The body compiles into a builder of its own; the unit joins this
            # module's.
            builder.let("function_identity", target_builder.fresh_unique(builder)),
            builder.let(
                "function_symbol",
                builder.if_else(
                    argument(builder, "public"),
                    argument(builder, "name"),
                    target_builder.symbol_of(builder, argument(builder, "name"), builder.use("function_identity")),
                ),
            ),
            builder.if_only(
                argument(builder, "public"),
                builder.foreach(
                    inner_field(builder, "funcs"),
                    "compiled_unit",
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.call_method(builder.use("compiled_unit"), "public", builder.tuple()),
                            builder.equal(
                                builder.call_method(builder.use("compiled_unit"), "symbol", builder.tuple()),
                                builder.use("function_symbol"),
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
            builder.let(
                "child_builder", builder.call_method(outer(builder), "child", builder.use("function_identity"))
            ),
            builder.let(
                "result",
                builder.call_method(
                    builder.use("child_builder"),
                    "function_at",
                    builder.record(
                        builder.entry("symbol", builder.use("function_symbol")),
                        *[
                            builder.entry(field_name, argument(builder, field_name))
                            for field_name in ["name", "parameters", "type", "body", "public", "strict", "attributes"]
                        ],
                    ),
                ),
            ),
            builder.foreach(
                builder.call_method(builder.use("child_builder"), "funcs", builder.tuple()),
                "compiled_unit",
                push(builder, inner_field(builder, "funcs"), builder.use("compiled_unit")),
            ),
            builder.return_(builder.use("result")),
        ),
    )
    # `function_at`: the function defined under the symbol `symbol` (minted by `func`, or recorded before the body
    # compiles by a dependency whose body calls it).
    coroutine.host_definitions(builder, inner_statements)
    exception.type_definitions(builder, inner_statements)
    coroutine.type_definitions(builder, inner_statements)
    _define_function_method(builder, inner_statements)
    _function_method(builder, inner_statements, False)
    _function_method(builder, inner_statements, True)
    coroutine.dependency_definitions(builder, inner_statements)
    # `host_siphash_dependency`: the SipHash function compiled, when this module compiles, into the module's one cell
    # (the module's exported entry points give it to every builder: `new`, `function_dependency`, `function_declare`).
    _function_definition(
        builder, inner_statements, "host_siphash_dependency", builder.tuple(), object_type(builder, "dependency_cell")
    )
    target_builder.function_module_throws(builder, "host_siphash_dependency")
    function_implementation(
        builder,
        inner_statements,
        "host_siphash_dependency",
        body(
            builder,
            builder.let(
                "siphash_i64",
                builder.module_builder.as_(_integer_type(builder, "i64"), builder.module_builder.eval_type()),
            ),
            builder.let(
                "sh_i32", builder.module_builder.as_(_integer_type(builder, "i32"), builder.module_builder.eval_type())
            ),
            builder.let(
                "cell",
                target_builder.cell_new(
                    builder,
                    "dependency_cell",
                    lower_use(builder, "siphash_function_id"),
                    builder.string(target_builder.SIPHASH_NAME),
                ),
            ),
            *target_builder.dependency_compile(
                builder,
                _DEPENDENCY_COMPILE,
                lambda field_name: target_builder.siphash_fields(
                    builder, _siphash_type(builder), extra=(("strict", builder.boolean(False)),)
                )[field_name],
                lambda errors: builder.module_builder.throw_(errors),
            ),
            builder.return_(builder.use("cell")),
        ),
    )
    # `host_failed_dependencies_new`: the module's record of failed dependencies, empty (made with the SipHash cell).
    # `host_dependencies_check`: every recorded dependency's errors thrown at once, none recorded passing.
    _function_definition(
        builder,
        inner_statements,
        "host_failed_dependencies_new",
        builder.tuple(),
        object_type(builder, "failed_dependencies"),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_failed_dependencies_new",
        body(
            builder,
            builder.return_(
                construct(
                    builder,
                    "failed_dependencies",
                    builder.entry("cells", builder.list_new(lowered_object_type(builder, "dependency_cell"))),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        inner_statements,
        "host_dependencies_check",
        builder.record(builder.entry("fails", object_type(builder, "failed_dependencies"))),
        builder.tuple(),
    )
    target_builder.function_module_throws(builder, "host_dependencies_check")
    function_implementation(
        builder,
        inner_statements,
        "host_dependencies_check",
        body(
            builder,
            target_builder.gather_let(builder, "__errors"),
            builder.foreach(
                builder.call_method(argument(builder, "fails"), "cells", builder.tuple()),
                "__cell",
                builder.foreach(
                    builder.call_method(builder.use("__cell"), "errs", builder.tuple()),
                    "__error",
                    push(builder, builder.use("__errors"), builder.use("__error")),
                ),
            ),
            builder.if_only(
                builder.not_(builder.equal(builder.field(builder.use("__errors"), "len"), builder.int_of(0))),
                builder.module_builder.throw_(builder.use("__errors")),
            ),
            builder.return_(builder.tuple()),
        ),
    )
    # an integer takes whole bytes in memory: an i1 is one
    value_aspects(
        builder,
        inner_statements,
        "type_integer",
        builder.module_builder.operator_div(
            builder.module_builder.operator_add(inner_field(builder, "bits"), builder.int_of(7)), builder.int_of(8)
        ),
        _integer_hash_body(builder),
        builder.string("0"),
        _llvm_value_new,
    )
    value_aspects(
        builder,
        inner_statements,
        "type_float",
        # the format's storage size (aligned to it) and its zero
        inner_field(builder, "fmt", "size"),
        None,
        _float_literal(
            builder,
            inner_field(builder, "fmt"),
            builder.module_builder.as_(builder.number(0.0), builder.types_double()),
        ),
        _llvm_value_new,
    )
    # a pointer is as wide as the architecture's address-sized integer
    value_aspects(
        builder,
        inner_statements,
        "type_pointer",
        builder.module_builder.operator_div(
            builder.field(lower_use(builder, "arch"), "usize", "bits"), builder.int_of(8)
        ),
        _pointer_hash_body(builder),
        builder.string("null"),
        _llvm_value_new,
    )
    for object_name in ["type_pointer", "type_integer", "type_float", "type_array"]:
        _reference_implementation(builder, inner_statements, object_name)
    # the thread aspects (values.atz): numbers and function values go anywhere; a raw pointer is tied to no binding
    # (it detaches) but may alias anything, so it neither moves to another thread nor is shared between them
    for object_name in ["type_integer", "type_float", "type_function"]:
        target_builder.thread_aspects(builder, inner_statements, object_name)
    target_builder.thread_aspects(
        builder,
        inner_statements,
        "type_pointer",
        send=builder.string("a raw pointer may alias anything, so it does not move to another thread"),
        sync=builder.string("a raw pointer may alias anything, so it is not shared between threads"),
    )
    self_type(
        builder,
        inner_statements,
        "type_integer",
        builder.concatenate(
            builder.if_else(inner_field(builder, "signed"), builder.string_constant("i"), builder.string_constant("u")),
            to_string(builder, inner_field(builder, "bits")),
        ),
        builder.aspect_dispatch(
            lower_use(builder, "aspect_llvm_type_id"),
            aspect_id(builder, "initial_bind"),
            lower_use(builder, "aspect_integer_id"),
            aspect_id(builder, "reference"),
            lower_use(builder, "size_aspect_id"),
            *target_builder.thread_ids(builder),
            lower_use(builder, "alignment_aspect_id"),
            lower_use(builder, "zero_aspect_id"),
            lower_use(builder, "hash_aspect_id"),
            lower_use(builder, "equal_aspect_id"),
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
        body(builder, builder.return_(target_builder.int_can_cast_from(builder, "aspect_integer", "aspect_llvm_type"))),
        body(
            builder,
            builder.let("source_type", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("source_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            *target_builder.int_cast_from_const(builder, builder.use("source_type"), _llvm_value_new),
            builder.let("source_bits", code_value_bits(builder, builder.use("source_type"), "aspect_integer")),
            # A source of this width (a type reading as this integer) is the same representation: retagged.
            builder.if_only(
                builder.equal(builder.use("source_bits"), inner_field(builder, "bits")),
                return_method(
                    builder,
                    _retag(builder, argument(builder, "cv"), outer(builder)),
                ),
            ),
            builder.let(
                "operator",
                builder.if_else(
                    aspect_call(builder, xx(builder), builder.use("source_type"), "aspect_integer", "signed"),
                    builder.string_constant("sext"),
                    builder.string_constant("zext"),
                ),
            ),
            builder.return_(_convert(builder, builder.use("operator"), argument(builder, "cv"), outer(builder))),
        ),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_integer"),
                    and_bool(
                        builder,
                        builder.equal(
                            aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_integer", "bits"),
                            inner_field(builder, "bits"),
                        ),
                        builder.equal(
                            aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_integer", "signed"),
                            inner_field(builder, "signed"),
                        ),
                    ),
                )
            ),
        ),
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_integer"),
            object_type(builder, "aspect_llvm_type"),
            builder.entry(
                "ir", builder.concatenate(builder.string("i"), to_string(builder, inner_field(builder, "bits")))
            ),
            builder.entry("ssa", outer(builder)),
        )
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_integer"),
            object_type(builder, "aspect_integer"),
            builder.entry("bits", inner_field(builder, "bits")),
            builder.entry("signed", inner_field(builder, "signed")),
            builder.entry("min", inner_field(builder, "min")),
            builder.entry("max", inner_field(builder, "max")),
        )
    )
    number_operator(
        builder,
        inner_statements,
        "type_integer",
        "add",
        NUMERIC_INTERFACES,
        as_eresult(
            builder,
            _binary_operator_body(builder, builder.string("add")),
            code_value_type(builder),
        ),
    )
    number_operator(
        builder,
        inner_statements,
        "type_integer",
        "sub",
        NUMERIC_INTERFACES,
        as_eresult(
            builder,
            _binary_operator_body(builder, builder.string("sub")),
            code_value_type(builder),
        ),
    )
    number_operator(
        builder,
        inner_statements,
        "type_integer",
        "mul",
        NUMERIC_INTERFACES,
        as_eresult(
            builder,
            _binary_operator_body(builder, builder.string("mul")),
            code_value_type(builder),
        ),
    )
    number_operator(
        builder,
        inner_statements,
        "type_integer",
        "div",
        NUMERIC_INTERFACES,
        as_eresult(
            builder,
            _binary_operator_body(builder, _signed_operator(builder, "sdiv", "udiv")),
            code_value_type(builder),
        ),
    )
    number_operator(
        builder,
        inner_statements,
        "type_integer",
        "mod",
        NUMERIC_INTERFACES,
        as_eresult(
            builder,
            _binary_operator_body(builder, _signed_operator(builder, "srem", "urem")),
            code_value_type(builder),
        ),
    )
    number_operator(
        builder,
        inner_statements,
        "type_integer",
        "and",
        NUMERIC_INTERFACES,
        short_circuit_body(
            builder,
            "and",
            as_eresult(
                builder,
                _binary_operator_body(builder, builder.string("and")),
                code_value_type(builder),
            ),
        ),
    )
    number_operator(
        builder,
        inner_statements,
        "type_integer",
        "or",
        NUMERIC_INTERFACES,
        short_circuit_body(
            builder,
            "or",
            as_eresult(
                builder,
                _binary_operator_body(builder, builder.string("or")),
                code_value_type(builder),
            ),
        ),
    )
    number_operator(
        builder,
        inner_statements,
        "type_integer",
        "xor",
        NUMERIC_INTERFACES,
        as_eresult(
            builder,
            _binary_operator_body(builder, builder.string("xor")),
            code_value_type(builder),
        ),
    )
    operator(
        builder,
        inner_statements,
        "type_integer",
        "shl",
        as_eresult(
            builder,
            _binary_operator_body(builder, builder.string("shl")),
            code_value_type(builder),
        ),
    )
    operator(
        builder,
        inner_statements,
        "type_integer",
        "shr",
        as_eresult(
            builder,
            _binary_operator_body(builder, _signed_operator(builder, "ashr", "lshr")),
            code_value_type(builder),
        ),
    )
    operator(
        builder,
        inner_statements,
        "type_integer",
        "ushr",
        as_eresult(
            builder,
            _binary_operator_body(builder, builder.string("lshr")),
            code_value_type(builder),
        ),
    )
    number_operator(
        builder,
        inner_statements,
        "type_integer",
        "eq",
        NUMERIC_INTERFACES,
        as_eresult(builder, _compare_body(builder, builder.string("eq")), code_value_type(builder)),
    )
    number_operator(
        builder,
        inner_statements,
        "type_integer",
        "ne",
        NUMERIC_INTERFACES,
        as_eresult(builder, _compare_body(builder, builder.string("ne")), code_value_type(builder)),
    )
    number_operator(
        builder,
        inner_statements,
        "type_integer",
        "lt",
        NUMERIC_INTERFACES,
        as_eresult(
            builder,
            _compare_body(builder, _signed_operator(builder, "slt", "ult")),
            code_value_type(builder),
        ),
    )
    number_operator(
        builder,
        inner_statements,
        "type_integer",
        "le",
        NUMERIC_INTERFACES,
        as_eresult(
            builder,
            _compare_body(builder, _signed_operator(builder, "sle", "ule")),
            code_value_type(builder),
        ),
    )
    number_operator(
        builder,
        inner_statements,
        "type_integer",
        "gt",
        NUMERIC_INTERFACES,
        as_eresult(
            builder,
            _compare_body(builder, _signed_operator(builder, "sgt", "ugt")),
            code_value_type(builder),
        ),
    )
    number_operator(
        builder,
        inner_statements,
        "type_integer",
        "ge",
        NUMERIC_INTERFACES,
        as_eresult(
            builder,
            _compare_body(builder, _signed_operator(builder, "sge", "uge")),
            code_value_type(builder),
        ),
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_integer"),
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
                                "host_binary_operator",
                                builder.entry("xx", xx(builder)),
                                builder.entry("loc", loc(builder)),
                                builder.entry("type", outer(builder)),
                                builder.entry("op", builder.string("sub")),
                                builder.entry("a", _literal(builder, outer(builder), builder.string("0"))),
                                builder.entry("b", argument(builder, "base")),
                                builder.entry("result", outer(builder)),
                            ),
                            code_value_type(builder),
                        )
                    ),
                ),
            ),
        )
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_integer"),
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
                                "host_binary_operator",
                                builder.entry("xx", xx(builder)),
                                builder.entry("loc", loc(builder)),
                                builder.entry("type", outer(builder)),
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
                                builder.entry("result", outer(builder)),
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
        inner_statements,
        "type_integer",
        lambda result_type: _current_module_in(builder, result_type),
        lambda code_value: construct(
            builder,
            "llvm_binding",
            builder.entry("type", _value_type_of(builder, _llvm_value_of(builder, code_value))),
            builder.entry("ptr", _value_memory(builder, _llvm_value_of(builder, code_value))),
        ),
    )
    set_implementation(builder, inner_statements, "type_integer", _current_module(builder))
    self_type(
        builder,
        inner_statements,
        "type_float",
        builder.concatenate(builder.string("f"), to_string(builder, inner_field(builder, "fmt", "bits"))),
        builder.aspect_dispatch(
            lower_use(builder, "aspect_llvm_type_id"),
            aspect_id(builder, "initial_bind"),
            lower_use(builder, "aspect_float_id"),
            aspect_id(builder, "reference"),
            lower_use(builder, "size_aspect_id"),
            *target_builder.thread_ids(builder),
            lower_use(builder, "alignment_aspect_id"),
            lower_use(builder, "zero_aspect_id"),
            lower_use(builder, "equal_aspect_id"),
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
                                has_aspect(builder, xx(builder), source_type(builder), "aspect_float"),
                                builder.module_builder.operator_lt(
                                    source_bits(builder, "aspect_float"), inner_field(builder, "fmt", "bits")
                                ),
                            ),
                            and_bool(
                                builder,
                                has_aspect(builder, xx(builder), source_type(builder), "aspect_integer"),
                                and_bool(
                                    builder,
                                    builder.module_builder.operator_ge(
                                        aspect_call(
                                            builder, xx(builder), source_type(builder), "aspect_integer", "min"
                                        ),
                                        builder.module_builder.operator_neg(inner_field(builder, "fmt", "int_bound")),
                                    ),
                                    builder.module_builder.operator_le(
                                        aspect_call(
                                            builder, xx(builder), source_type(builder), "aspect_integer", "max"
                                        ),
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
            builder.let("source_type", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("source_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.if_only(
                is_const(builder, xx(builder), builder.use("source_type")),
                builder.sequence(
                    builder.let(
                        "double_value",
                        builder.call(
                            builder.eval_builtin("const_numeric_to_double"),
                            builder.record(
                                builder.entry("xx", xx(builder)),
                                builder.entry("value", code_value_value(builder, argument(builder, "cv"))),
                            ),
                        ),
                    ),
                    builder.let(
                        "literal", _float_literal(builder, inner_field(builder, "fmt"), builder.use("double_value"))
                    ),
                    return_method(
                        builder,
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                code_value_code(builder, argument(builder, "cv")),
                                _llvm_value_new(builder, outer(builder), builder.use("literal")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                has_aspect(builder, xx(builder), builder.use("source_type"), "aspect_integer"),
                return_method(
                    builder,
                    _convert(
                        builder,
                        builder.if_else(
                            aspect_call(builder, xx(builder), builder.use("source_type"), "aspect_integer", "signed"),
                            builder.string_constant("sitofp"),
                            builder.string_constant("uitofp"),
                        ),
                        argument(builder, "cv"),
                        outer(builder),
                    ),
                ),
            ),
            builder.return_(_convert(builder, builder.string("fpext"), argument(builder, "cv"), outer(builder))),
        ),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_float"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_float", "bits"),
                        inner_field(builder, "fmt", "bits"),
                    ),
                )
            ),
        ),
    )
    _conversion_methods(builder, inner_statements)
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_float"),
            object_type(builder, "aspect_llvm_type"),
            builder.entry("ir", inner_field(builder, "fmt", "ir")),
            builder.entry("ssa", outer(builder)),
        )
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_float"),
            object_type(builder, "aspect_float"),
            builder.entry("bits", inner_field(builder, "fmt", "bits")),
            builder.entry("fmt", inner_field(builder, "fmt")),
        )
    )
    number_operator(
        builder,
        inner_statements,
        "type_float",
        "add",
        NUMERIC_INTERFACES,
        as_eresult(
            builder,
            _binary_operator_body(builder, builder.string("fadd")),
            code_value_type(builder),
        ),
    )
    number_operator(
        builder,
        inner_statements,
        "type_float",
        "sub",
        NUMERIC_INTERFACES,
        as_eresult(
            builder,
            _binary_operator_body(builder, builder.string("fsub")),
            code_value_type(builder),
        ),
    )
    number_operator(
        builder,
        inner_statements,
        "type_float",
        "mul",
        NUMERIC_INTERFACES,
        as_eresult(
            builder,
            _binary_operator_body(builder, builder.string("fmul")),
            code_value_type(builder),
        ),
    )
    number_operator(
        builder,
        inner_statements,
        "type_float",
        "div",
        NUMERIC_INTERFACES,
        as_eresult(
            builder,
            _binary_operator_body(builder, builder.string("fdiv")),
            code_value_type(builder),
        ),
    )
    number_operator(
        builder,
        inner_statements,
        "type_float",
        "mod",
        NUMERIC_INTERFACES,
        as_eresult(
            builder,
            _binary_operator_body(builder, builder.string("frem")),
            code_value_type(builder),
        ),
    )
    number_operator(
        builder,
        inner_statements,
        "type_float",
        "eq",
        NUMERIC_INTERFACES,
        as_eresult(builder, _compare_body(builder, builder.string("oeq")), code_value_type(builder)),
    )
    number_operator(
        builder,
        inner_statements,
        "type_float",
        "ne",
        NUMERIC_INTERFACES,
        as_eresult(builder, _compare_body(builder, builder.string("une")), code_value_type(builder)),
    )
    number_operator(
        builder,
        inner_statements,
        "type_float",
        "lt",
        NUMERIC_INTERFACES,
        as_eresult(builder, _compare_body(builder, builder.string("olt")), code_value_type(builder)),
    )
    number_operator(
        builder,
        inner_statements,
        "type_float",
        "le",
        NUMERIC_INTERFACES,
        as_eresult(builder, _compare_body(builder, builder.string("ole")), code_value_type(builder)),
    )
    number_operator(
        builder,
        inner_statements,
        "type_float",
        "gt",
        NUMERIC_INTERFACES,
        as_eresult(builder, _compare_body(builder, builder.string("ogt")), code_value_type(builder)),
    )
    number_operator(
        builder,
        inner_statements,
        "type_float",
        "ge",
        NUMERIC_INTERFACES,
        as_eresult(builder, _compare_body(builder, builder.string("oge")), code_value_type(builder)),
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_float"),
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
                                "host_unary_operator",
                                builder.entry("xx", xx(builder)),
                                builder.entry("loc", loc(builder)),
                                builder.entry("module", _current_module(builder)),
                                builder.entry("type", outer(builder)),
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
        inner_statements,
        "type_float",
        lambda result_type: _current_module_in(builder, result_type),
        lambda code_value: construct(
            builder,
            "llvm_binding",
            builder.entry("type", _value_type_of(builder, _llvm_value_of(builder, code_value))),
            builder.entry("ptr", _value_memory(builder, _llvm_value_of(builder, code_value))),
        ),
    )
    set_implementation(builder, inner_statements, "type_float", _current_module(builder))
    # A pointer's element place type (values.atz `dereference_aspect`): destructor.atz follows a reference through it.
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_pointer"),
            builder.field(builder.use("values"), "dereference_aspect"),
            builder.entry("pointee", inner_field(builder, "pointee")),
        )
    )
    self_type(
        builder,
        inner_statements,
        "type_pointer",
        builder.concatenate(
            builder.string("ptr("),
            interface_call_no_argument(builder, eval_type(builder), "desc", inner_field(builder, "pointee")),
            builder.string(")"),
        ),
        builder.aspect_dispatch(
            lower_use(builder, "aspect_llvm_type_id"),
            aspect_id(builder, "initial_bind"),
            lower_use(builder, "aspect_pointer_id"),
            aspect_id(builder, "reference"),
            lower_use(builder, "size_aspect_id"),
            *target_builder.thread_ids(builder),
            lower_use(builder, "dereference_aspect_id"),
            lower_use(builder, "alignment_aspect_id"),
            lower_use(builder, "zero_aspect_id"),
            lower_use(builder, "hash_aspect_id"),
            lower_use(builder, "equal_aspect_id"),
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
                # the named conversions `pointer_cast`, `function_to_pointer`, `pointer_to_integer` and
                # `integer_to_pointer`.
                is_equal(builder, xx(builder), outer(builder), source_type(builder))
            ),
        ),
        body(
            builder,
            builder.let("source_type", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("source_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.return_(
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("llvm: no cast to a pointer from "),
                        type_description(builder, builder.use("source_type")),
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_pointer"),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "pointee"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_pointer", "pointee"),
                    ),
                )
            ),
        ),
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_pointer"),
            object_type(builder, "aspect_llvm_type"),
            builder.entry("ir", builder.string("ptr")),
            builder.entry("ssa", outer(builder)),
        )
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_pointer"),
            object_type(builder, "aspect_pointer"),
            builder.entry("pointee", inner_field(builder, "pointee")),
            builder.entry(
                "at_place",
                builder.module_builder.labeled(
                    "method",
                    builder.sequence(
                        # the module is read first (a failed read leaves alone); the pointee check, the pointer and
                        # the key are all taken before any other failure leaves
                        builder.let("current_module", _current_module(builder)),
                        *target_builder.deferred_method(
                            builder,
                            builder.module_builder.types_code_value(),
                            (
                                "pointee_check",
                                builder.if_else(
                                    has_aspect(builder, xx(builder), inner_field(builder, "pointee"), "aspect_void"),
                                    error_code_value(builder, loc(builder), "cannot index a void pointer"),
                                    _ssa_in(builder, argument(builder, "value")),
                                ),
                            ),
                            (
                                "index_value",
                                _getelementptr_index_in(builder, argument(builder, "key")),
                            ),
                        ),
                        builder.let("out", _instructions_new(builder)),
                        append_code(
                            builder, builder.use("out"), code_value_code(builder, builder.use("pointee_check"))
                        ),
                        append_code(builder, builder.use("out"), code_value_code(builder, builder.use("index_value"))),
                        builder.let(
                            "element_pointer",
                            host_call_record(
                                builder,
                                "host_getelementptr",
                                builder.entry("loc", loc(builder)),
                                builder.entry("module", builder.use("current_module")),
                                builder.entry("base", inner_field(builder, "pointee")),
                                builder.entry(
                                    "ptr",
                                    _value_reference(builder, _llvm_value_of(builder, builder.use("pointee_check"))),
                                ),
                                builder.entry(
                                    "idx",
                                    builder.list_new(
                                        lowered_object_type(builder, "llvm_value"),
                                        _llvm_value_of(builder, builder.use("index_value")),
                                    ),
                                ),
                            ),
                        ),
                        append_code(
                            builder, builder.use("out"), code_value_code(builder, builder.use("element_pointer"))
                        ),
                        # the element place: in memory at the gep's address, a raw place when its values drop
                        return_method(
                            builder,
                            ok_code_value(
                                builder,
                                code_value_of(
                                    builder,
                                    _code_of(builder, builder.use("out")),
                                    _raw_memory_place(
                                        builder,
                                        inner_field(builder, "pointee"),
                                        _value_reference(
                                            builder, _llvm_value_of(builder, builder.use("element_pointer"))
                                        ),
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
        inner_statements,
        "type_pointer",
        "eq",
        as_eresult(builder, _compare_body(builder, builder.string("eq")), code_value_type(builder)),
    )
    operator(
        builder,
        inner_statements,
        "type_pointer",
        "ne",
        as_eresult(builder, _compare_body(builder, builder.string("ne")), code_value_type(builder)),
    )
    operator(
        builder,
        inner_statements,
        "type_pointer",
        "lt",
        as_eresult(builder, _compare_body(builder, builder.string("ult")), code_value_type(builder)),
    )
    operator(
        builder,
        inner_statements,
        "type_pointer",
        "le",
        as_eresult(builder, _compare_body(builder, builder.string("ule")), code_value_type(builder)),
    )
    operator(
        builder,
        inner_statements,
        "type_pointer",
        "gt",
        as_eresult(builder, _compare_body(builder, builder.string("ugt")), code_value_type(builder)),
    )
    operator(
        builder,
        inner_statements,
        "type_pointer",
        "ge",
        as_eresult(builder, _compare_body(builder, builder.string("uge")), code_value_type(builder)),
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_pointer"),
            operator_interface(builder, "add"),
            builder.entry(
                "add",
                body(
                    builder,
                    # the module is read first (a failed read leaves alone); the base and the offset (with its
                    # integer check) are both taken before any other failure leaves
                    builder.let("current_module", _current_module(builder)),
                    *target_builder.deferred_method(
                        builder,
                        builder.module_builder.types_code_value(),
                        (
                            "base_pointer",
                            _ssa_in(builder, argument(builder, "base")),
                        ),
                        (
                            "offset",
                            builder.module_builder.labeled(
                                "__pointer_offset",
                                builder.sequence(
                                    builder.let(
                                        "offset_reference",
                                        builder.match_eresult(
                                            target_builder.read_reference(builder, argument(builder, "reference")),
                                            "__reference_result",
                                            builder.use("__reference_result"),
                                            builder.module_builder.return_to(
                                                "__pointer_offset",
                                                builder.eresult_errors(
                                                    builder.module_builder.types_code_value(),
                                                    builder.use("__reference_result"),
                                                ),
                                            ),
                                        ),
                                    ),
                                    builder.let(
                                        "offset_value",
                                        builder.match_eresult(
                                            builder.if_else(
                                                _is_llvm(builder, xx(builder), builder.use("offset_reference")),
                                                _ssa_in(builder, builder.use("offset_reference")),
                                                cast_value(
                                                    builder,
                                                    xx(builder),
                                                    loc(builder),
                                                    _integer_type(builder, "i64"),
                                                    builder.use("offset_reference"),
                                                ),
                                            ),
                                            "__offset_result",
                                            builder.use("__offset_result"),
                                            builder.module_builder.return_to(
                                                "__pointer_offset",
                                                builder.eresult_errors(
                                                    builder.module_builder.types_code_value(),
                                                    builder.use("__offset_result"),
                                                ),
                                            ),
                                        ),
                                    ),
                                    builder.if_only(
                                        builder.not_(
                                            has_aspect(
                                                builder,
                                                xx(builder),
                                                code_value_value_type(builder, builder.use("offset_value")),
                                                "aspect_integer",
                                            )
                                        ),
                                        builder.module_builder.return_to(
                                            "__pointer_offset",
                                            error_code_value(
                                                builder, loc(builder), "pointer offset must be an integer"
                                            ),
                                        ),
                                    ),
                                    builder.module_builder.return_to(
                                        "__pointer_offset", ok_code_value(builder, builder.use("offset_value"))
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.let("out", _instructions_new(builder)),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("base_pointer"))),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("offset"))),
                    builder.let(
                        "element_pointer",
                        host_call_record(
                            builder,
                            "host_getelementptr",
                            builder.entry("loc", loc(builder)),
                            builder.entry("module", _current_module(builder)),
                            builder.entry("base", inner_field(builder, "pointee")),
                            builder.entry(
                                "ptr", _value_reference(builder, _llvm_value_of(builder, builder.use("base_pointer")))
                            ),
                            builder.entry(
                                "idx",
                                builder.list_new(
                                    lowered_object_type(builder, "llvm_value"),
                                    _llvm_value_of(builder, builder.use("offset")),
                                ),
                            ),
                        ),
                    ),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("element_pointer"))),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                _code_of(builder, builder.use("out")),
                                _llvm_value_new(
                                    builder,
                                    outer(builder),
                                    _value_reference(builder, _llvm_value_of(builder, builder.use("element_pointer"))),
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
        inner_statements,
        "type_pointer",
        lambda result_type: _current_module_in(builder, result_type),
        lambda code_value: construct(
            builder,
            "llvm_binding",
            builder.entry("type", _value_type_of(builder, _llvm_value_of(builder, code_value))),
            builder.entry("ptr", _value_memory(builder, _llvm_value_of(builder, code_value))),
        ),
    )
    set_implementation(builder, inner_statements, "type_pointer", _current_module(builder))
    # `at(p, i)`: the `i`th element after `p`, a place.
    target_builder.pointer_at_method(builder, inner_statements, "type_pointer", "aspect_pointer", "llvm")
    # an array initializer's element failures gather in `__array_errors`
    array_failures = target_builder.fail_collect(
        builder, "__array_errors", builder.module_builder.return_label("__array_errors_leave")
    )
    self_type(
        builder,
        inner_statements,
        "type_array",
        builder.concatenate(
            builder.string("array("),
            interface_call_no_argument(builder, eval_type(builder), "desc", inner_field(builder, "element")),
            builder.string(", "),
            to_string(builder, inner_field(builder, "count")),
            builder.string(")"),
        ),
        # an array of elements with a zero has one (all bits clear)
        builder.module_builder.if_of(
            [
                (
                    builder.equal(argument(builder, "key"), lower_use(builder, "zero_aspect_id")),
                    builder.if_else(
                        has_aspect_type(
                            builder,
                            xx(builder),
                            inner_field(builder, "element"),
                            builder.lower(builder.field(builder.use("values"), "zero_aspect")),
                        ),
                        builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                        builder.option_none(builder.module_builder.types_aspect()),
                    ),
                ),
            ],
            builder.aspect_dispatch(
                lower_use(builder, "aspect_llvm_type_id"),
                lower_use(builder, "aspect_array_id"),
                aspect_id(builder, "reference"),
                lower_use(builder, "size_aspect_id"),
                lower_use(builder, "alignment_aspect_id"),
                aspect_id(builder, "field"),
                aspect_id(builder, "bind"),
                aspect_id(builder, "initial_bind"),
                aspect_id(builder, "set"),
                lower_use(builder, "parts_aspect_id"),
            ),
        ),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                    builder.field(target_builder.tuple_types(builder, xx(builder), source_type(builder)), "is_some"),
                )
            ),
        ),
        body(
            builder,
            builder.let("source_type", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("source_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.let(
                "tuple_parts", target_builder.tuple_parts(builder, xx(builder), loc(builder), argument(builder, "cv"))
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("tuple_parts"), "is_some")),
                return_method(builder, error_code_value(builder, loc(builder), "array initializer must be a tuple")),
            ),
            builder.let(
                "elements",
                builder.field(builder.use("tuple_parts"), "value"),
            ),
            builder.let("parts", builder.list_new(string_type(builder))),
            builder.let(
                "element_state",
                builder.record(builder.entry("n", builder.int_of(0)), builder.entry("failed", builder.int_of(0))),
            ),
            # every element is converted, and the count checked, before any failure leaves
            target_builder.gather_let(builder, "__array_errors"),
            builder.foreach(
                builder.use("elements"),
                "element_result",
                builder.sequence(
                    builder.module_builder.labeled(
                        "__array_errors_leave",
                        builder.sequence(
                            builder.let(
                                "element_code",
                                target_builder.unwrap_or(builder, builder.use("element_result"), array_failures),
                            ),
                            builder.let(
                                "element_value",
                                target_builder.unwrap_or(
                                    builder,
                                    _operand_read(
                                        builder, inner_field(builder, "element"), builder.use("element_code")
                                    ),
                                    array_failures,
                                ),
                            ),
                            builder.if_only(
                                is_target_code(builder, code_value_code(builder, builder.use("element_value"))),
                                builder.module_builder.set(
                                    builder.field(builder.use("element_state"), "failed"), number(builder, 1)
                                ),
                            ),
                            push(
                                builder,
                                builder.use("parts"),
                                builder.call_method(
                                    _current_module(builder),
                                    "typed",
                                    _llvm_value_of(builder, builder.use("element_value")),
                                ),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("element_state"), "n")),
                ),
            ),
            builder.if_only(
                builder.equal(builder.field(builder.use("element_state"), "failed"), number(builder, 1)),
                target_builder.fail_collect(builder, "__array_errors", builder.sequence())(
                    "array initializer element is not a constant"
                ),
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(builder.field(builder.use("element_state"), "n"), inner_field(builder, "count"))
                ),
                target_builder.fail_collect(builder, "__array_errors", builder.sequence())(
                    "array initializer has the wrong element count"
                ),
            ),
            target_builder.fail_gathered(builder, "__array_errors", target_builder.fail_return(builder)),
            builder.return_(
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        code_none(builder, loc(builder)),
                        _llvm_value_new(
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_array"),
                    and_bool(
                        builder,
                        builder.equal(
                            aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_array", "count"),
                            inner_field(builder, "count"),
                        ),
                        is_equal(
                            builder,
                            xx(builder),
                            inner_field(builder, "element"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_array", "element"),
                        ),
                    ),
                )
            ),
        ),
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_array"),
            object_type(builder, "aspect_llvm_type"),
            builder.entry(
                "ir",
                builder.concatenate(
                    builder.string("["),
                    to_string(builder, inner_field(builder, "count")),
                    builder.string(" x "),
                    _host_ir_call(
                        builder, _ir_argument_xx(builder), _ir_argument_module(builder), inner_field(builder, "element")
                    ),
                    builder.string("]"),
                ),
            ),
            builder.entry("ssa", outer(builder)),
        )
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_array"),
            object_type(builder, "aspect_array"),
            builder.entry("element", inner_field(builder, "element")),
            builder.entry("count", inner_field(builder, "count")),
        )
    )
    bind_implementation(
        builder,
        inner_statements,
        "type_array",
        lambda result_type: _current_module_in(builder, result_type),
        lambda code_value: construct(
            builder,
            "llvm_binding",
            builder.entry("type", _value_type_of(builder, _llvm_value_of(builder, code_value))),
            builder.entry("ptr", _value_memory(builder, _llvm_value_of(builder, code_value))),
        ),
    )
    set_implementation(builder, inner_statements, "type_array", _current_module(builder))
    _array_layout(builder, inner_statements)
    _zero_implementation(builder, inner_statements, "type_array")
    _array_parts(builder, inner_statements)
    # `a.at(i)`: element `i` of an addressable array (a place); an array has no fields
    target_builder.method_type(
        builder,
        inner_statements,
        "type_array_at",
        "llvm array at",
        fields=(builder.entry("array", eval_type(builder)),),
        tracked=True,
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_array_at"),
            aspect_interface(builder, "function"),
            builder.entry(
                "call",
                body(
                    builder,
                    builder.let(
                        "array_value",
                        code_value_of(
                            builder,
                            code_value_code(builder, argument(builder, "function")),
                            code_value_value(builder, target_builder.receiver_of(builder)),
                        ),
                    ),
                    # the module is read first (a failed read leaves alone); the array's addressability and the
                    # index are both checked before any other failure leaves
                    builder.let("current_module", _current_module(builder)),
                    *target_builder.deferred_method(
                        builder,
                        builder.module_builder.types_code_value(),
                        (
                            "addressable",
                            builder.if_else(
                                _value_is_memory(builder, _llvm_value_of(builder, builder.use("array_value"))),
                                ok_code_value(builder, builder.use("array_value")),
                                error_code_value(builder, loc(builder), "array value is not addressable"),
                            ),
                        ),
                        (
                            "index",
                            _getelementptr_index_in(builder, argument(builder, "argument")),
                        ),
                    ),
                    builder.let("pointer", _value_memory(builder, _llvm_value_of(builder, builder.use("addressable")))),
                    builder.let("out", _instructions_new(builder)),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("addressable"))),
                    builder.let("i32", _integer_type(builder, "i32")),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("index"))),
                    builder.let(
                        "element",
                        host_call_record(
                            builder,
                            "host_getelementptr",
                            builder.entry("loc", loc(builder)),
                            builder.entry("module", _current_module(builder)),
                            builder.entry("base", inner_field(builder, "array")),
                            builder.entry("ptr", builder.use("pointer")),
                            builder.entry(
                                "idx",
                                builder.list_new(
                                    lowered_object_type(builder, "llvm_value"),
                                    _llvm_value_new(builder, builder.use("i32"), builder.string("0")),
                                    _llvm_value_of(builder, builder.use("index")),
                                ),
                            ),
                        ),
                    ),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("element"))),
                    builder.let(
                        "element_reference", _value_reference(builder, _llvm_value_of(builder, builder.use("element")))
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                _code_of(builder, builder.use("out")),
                                _llvm_value_part_place(
                                    builder,
                                    _llvm_value_of(builder, builder.use("addressable")),
                                    aspect_call(
                                        builder, xx(builder), inner_field(builder, "array"), "aspect_array", "element"
                                    ),
                                    builder.use("element_reference"),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            builder.entry("exception_type", builder.option_type_lowered_none()),
        )
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_array_at"),
            builder.field(builder.use("values"), "method_kind_aspect"),
            builder.entry(
                "method_kinds",
                builder.record(
                    builder.entry(
                        "self",
                        builder.call(
                            builder.lower(builder.field(builder.use("values"), "method_self_inherit")), builder.record()
                        ),
                    ),
                    builder.entry(
                        "result",
                        builder.call(
                            builder.lower(builder.field(builder.use("values"), "method_result_borrow")),
                            builder.record(),
                        ),
                    ),
                ),
            ),
        )
    )
    target_builder.method_fields(
        builder, inner_statements, "type_array", [("at", "type_array_at", [builder.entry("array", outer(builder))])]
    )
    # a struct initializer's field failures gather in `__sfc`
    struct_failures = target_builder.fail_collect(
        builder, "__struct_failures", builder.module_builder.return_label("__struct_field")
    )
    self_type(
        builder,
        inner_statements,
        "type_struct",
        builder.concatenate(builder.string("struct "), inner_field(builder, "name")),
        builder.aspect_dispatch(
            lower_use(builder, "aspect_llvm_type_id"),
            lower_use(builder, "aspect_struct_id"),
            aspect_id(builder, "reference"),
            lower_use(builder, "zero_aspect_id"),
            aspect_id(builder, "field"),
            aspect_id(builder, "bind"),
            aspect_id(builder, "initial_bind"),
            aspect_id(builder, "set"),
            lower_use(builder, "parts_aspect_id"),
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
            builder.let("value_type", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("value_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.let(
                "record_aspect",
                aspect_lookup(builder, xx(builder), builder.use("value_type"), aspect_interface(builder, "record")),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("record_aspect"), "is_some")),
                return_method(builder, error_code_value(builder, loc(builder), "struct initializer must be a record")),
            ),
            builder.let(
                "fields",
                interface_call(
                    builder,
                    aspect_interface(builder, "record"),
                    "take_fields",
                    builder.field(builder.use("record_aspect"), "value"),
                    builder.record(
                        builder.entry("xx", xx(builder)),
                        builder.entry("loc", loc(builder)),
                        builder.entry("value", code_value_value(builder, argument(builder, "cv"))),
                    ),
                ),
            ),
            builder.let("parts", builder.list_new(string_type(builder))),
            builder.let("not_constant", builder.record(builder.entry("value", builder.int_of(0)))),
            # every field is taken and converted before any failure leaves
            target_builder.gather_let(builder, "__struct_failures"),
            builder.foreach(
                inner_field(builder, "fields"),
                "field_item",
                builder.module_builder.labeled(
                    "__struct_field",
                    builder.sequence(
                        builder.let("struct_field", builder.use("field_item")),
                        builder.let(
                            "field_code_value",
                            target_builder.unwrap_or(
                                builder,
                                builder.call_method(
                                    builder.use("fields"),
                                    "get",
                                    builder.call_method(builder.use("struct_field"), "key", builder.tuple()),
                                ),
                                struct_failures,
                            ),
                        ),
                        builder.let(
                            "operand",
                            target_builder.unwrap_or(
                                builder,
                                _operand_read(
                                    builder,
                                    builder.call_method(builder.use("struct_field"), "type", builder.tuple()),
                                    builder.use("field_code_value"),
                                ),
                                struct_failures,
                            ),
                        ),
                        builder.if_only(
                            is_target_code(builder, code_value_code(builder, builder.use("operand"))),
                            builder.module_builder.set(
                                builder.field(builder.use("not_constant"), "value"), number(builder, 1)
                            ),
                        ),
                        push(
                            builder,
                            builder.use("parts"),
                            builder.call_method(
                                _current_module(builder), "typed", _llvm_value_of(builder, builder.use("operand"))
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.field(builder.use("not_constant"), "value"), number(builder, 1)),
                target_builder.fail_collect(builder, "__struct_failures", builder.sequence())(
                    "struct initializer field is not a constant"
                ),
            ),
            target_builder.fail_gathered(builder, "__struct_failures", target_builder.fail_return(builder)),
            builder.return_(
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        code_none(builder, loc(builder)),
                        _llvm_value_new(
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_struct"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_struct", "name"),
                        inner_field(builder, "name"),
                    ),
                )
            ),
        ),
    )
    _struct_shape_implementations(builder, inner_statements, "type_struct", inner_field(builder, "tail"))
    set_implementation(builder, inner_statements, "type_struct", _current_module(builder))
    _struct_parts(builder, inner_statements)
    _zero_implementation(builder, inner_statements, "type_struct")
    _frame_type(builder, inner_statements)
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_struct"),
            aspect_interface(builder, "field"),
            builder.entry(
                "field",
                body(
                    builder,
                    builder.let("struct_value", _llvm_value_of(builder, argument(builder, "value"))),
                    builder.if_only(
                        builder.not_(_value_is_memory(builder, builder.use("struct_value"))),
                        return_method(
                            builder, error_code_value(builder, loc(builder), "struct value is not addressable")
                        ),
                    ),
                    builder.let("out", _instructions_new(builder)),
                    append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "value"))),
                    builder.let(
                        "field_pointer",
                        unwrap_code_value_method(
                            builder,
                            as_eresult(
                                builder,
                                host_call_record(
                                    builder,
                                    "host_getelementptr_field",
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("module", _current_module(builder)),
                                    builder.entry("struct_type", outer(builder)),
                                    builder.entry("ptr", _value_memory(builder, builder.use("struct_value"))),
                                    builder.entry("key", argument(builder, "key")),
                                ),
                                code_value_type(builder),
                            ),
                        ),
                    ),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("field_pointer"))),
                    builder.let("field_value", _llvm_value_of(builder, builder.use("field_pointer"))),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                _code_of(builder, builder.use("out")),
                                # a field place (a tail's view is not one) is a part of the struct's place
                                builder.if_else(
                                    _value_is_memory(builder, builder.use("field_value")),
                                    _llvm_value_part_place(
                                        builder,
                                        builder.use("struct_value"),
                                        _value_type_of(builder, builder.use("field_value")),
                                        _value_memory(builder, builder.use("field_value")),
                                    ),
                                    builder.use("field_value"),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    _composite_type_object(builder, inner_statements)
    target_builder.composite_element(builder, inner_statements, "type_composite")
    self_type(
        builder,
        inner_statements,
        "type_function",
        builder.string("fn"),
        builder.aspect_dispatch(
            lower_use(builder, "aspect_llvm_type_id"),
            lower_use(builder, "aspect_function_id"),
            aspect_id(builder, "function"),
            *target_builder.thread_ids(builder),
        ),
        body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), source_type(builder)))),
        body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv")))),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_function")),
                return_method(builder, bool_false(builder)),
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        lowered_interface_call_no_argument(
                            builder,
                            "aspect_function",
                            "variadic",
                            aspect_of(builder, xx(builder), argument(builder, "other"), "aspect_function"),
                        ),
                        inner_field(builder, "variadic"),
                    )
                ),
                return_method(builder, bool_false(builder)),
            ),
            builder.if_only(
                builder.not_(
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "return_type"),
                        lowered_interface_call_no_argument(
                            builder,
                            "aspect_function",
                            "return_type",
                            aspect_of(builder, xx(builder), argument(builder, "other"), "aspect_function"),
                        ),
                    )
                ),
                return_method(builder, bool_false(builder)),
            ),
            builder.let(
                "other_throws",
                lowered_interface_call_no_argument(
                    builder,
                    "aspect_function",
                    "throws",
                    aspect_of(builder, xx(builder), argument(builder, "other"), "aspect_function"),
                ),
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.field(inner_field(builder, "throws"), "is_some"),
                        builder.field(builder.use("other_throws"), "is_some"),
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
                            builder.field(builder.use("other_throws"), "value"),
                        )
                    ),
                    return_method(builder, bool_false(builder)),
                ),
            ),
            builder.let("other_parameters", builder.map_new(string_type(builder), eval_type(builder))),
            builder.let("other_count", builder.record(builder.entry("value", builder.int_of(0)))),
            builder.foreach(
                lowered_interface_call_no_argument(
                    builder,
                    "aspect_function",
                    "parameters",
                    aspect_of(builder, xx(builder), argument(builder, "other"), "aspect_function"),
                ),
                "parameter",
                builder.sequence(
                    builder.call_method(
                        builder.use("other_parameters"),
                        "put",
                        builder.tuple(
                            to_string(builder, builder.field(builder.use("other_count"), "value")),
                            builder.use("parameter"),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("other_count"), "value")),
                ),
            ),
            builder.let(
                "state", builder.record(builder.entry("i", builder.int_of(0)), builder.entry("same", builder.int_of(1)))
            ),
            builder.foreach(
                inner_field(builder, "parameters"),
                "parameter",
                builder.sequence(
                    builder.if_only(
                        builder.module_builder.operator_lt(
                            builder.field(builder.use("state"), "i"), builder.field(builder.use("other_count"), "value")
                        ),
                        builder.if_only(
                            builder.not_(
                                is_equal(
                                    builder,
                                    xx(builder),
                                    builder.use("parameter"),
                                    builder.call_method(
                                        builder.use("other_parameters"),
                                        "get",
                                        to_string(builder, builder.field(builder.use("state"), "i")),
                                    ),
                                )
                            ),
                            builder.module_builder.set(builder.field(builder.use("state"), "same"), number(builder, 0)),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("state"), "i")),
                ),
            ),
            builder.return_(
                and_bool(
                    builder,
                    builder.equal(
                        builder.field(builder.use("state"), "i"), builder.field(builder.use("other_count"), "value")
                    ),
                    builder.equal(builder.field(builder.use("state"), "same"), number(builder, 1)),
                )
            ),
        ),
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_function"),
            object_type(builder, "aspect_llvm_type"),
            builder.entry(
                "ir",
                builder.concatenate(
                    _host_ir_call(
                        builder,
                        _ir_argument_xx(builder),
                        _ir_argument_module(builder),
                        exception.abi_result(
                            builder,
                            _ir_argument_xx(builder),
                            inner_field(builder, "return_type"),
                            inner_field(builder, "throws"),
                        ),
                    ),
                    builder.string(" ("),
                    host_call_record(
                        builder,
                        "host_parameters_ir",
                        builder.entry("xx", _ir_argument_xx(builder)),
                        builder.entry("module", _ir_argument_module(builder)),
                        builder.entry("type", outer(builder)),
                    ),
                    builder.string(")"),
                ),
            ),
            builder.entry("ssa", outer(builder)),
        )
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_function"),
            object_type(builder, "aspect_function"),
            builder.entry("parameters", inner_field(builder, "parameters")),
            builder.entry("return_type", inner_field(builder, "return_type")),
            builder.entry("variadic", inner_field(builder, "variadic")),
            builder.entry("throws", inner_field(builder, "throws")),
        )
    )
    _function_call_implementation(
        builder,
        inner_statements,
        "type_function",
        inner_field(builder, "parameters"),
        inner_field(builder, "return_type"),
        inner_field(builder, "variadic"),
        inner_field(builder, "throws"),
        [
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "function"))),
            builder.let("function_value", _llvm_value_of(builder, argument(builder, "function"))),
        ],
        False,
    )
    self_type(
        builder,
        inner_statements,
        "type_void",
        builder.string("void"),
        builder.aspect_dispatch(lower_use(builder, "aspect_llvm_type_id"), lower_use(builder, "aspect_void_id")),
        body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), source_type(builder)))),
        body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv")))),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_void"))),
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_void"),
            object_type(builder, "aspect_llvm_type"),
            builder.entry("ir", builder.string("void")),
            builder.entry("ssa", outer(builder)),
        )
    )
    inner_statements.append(builder.implement_interface(builder.use("type_void"), object_type(builder, "aspect_void")))
    binary_operators = [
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
    unary_operators = ["neg", "bit_not"]
    ids = []
    ids.append(lower_use(builder, "aspect_global_id"))
    ids.append(aspect_id(builder, "set"))
    ids.append(aspect_id(builder, "bind"))
    ids.append(aspect_id(builder, "function"))
    ids.append(aspect_id(builder, "field"))
    for operator_name in binary_operators:
        ids.append(operator_id(builder, operator_name))
    for operator_name in unary_operators:
        ids.append(operator_id(builder, operator_name))
    self_type(
        builder,
        inner_statements,
        "type_global",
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
                    _global_value(builder, xx(builder), argument(builder, "cv")),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_global"),
                    and_bool(
                        builder,
                        builder.equal(
                            inner_field(builder, "ref"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_global", "ref"),
                        ),
                        and_bool(
                            builder,
                            builder.equal(
                                inner_field(builder, "mem"),
                                aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_global", "mem"),
                            ),
                            is_equal(
                                builder,
                                xx(builder),
                                inner_field(builder, "base"),
                                aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_global", "base"),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_global"),
            builder.module_builder.eval_aspect_bind(),
            builder.entry("bind", target_builder.bind_empty(builder, "binding_empty_value")),
        )
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_global"),
            object_type(builder, "aspect_global"),
            builder.entry("ref", inner_field(builder, "ref")),
            builder.entry("base", inner_field(builder, "base")),
            builder.entry("mem", inner_field(builder, "mem")),
        )
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_global"),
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
                        return_method(builder, target_builder.raw_place_refused(builder, inner_field(builder, "base"))),
                    ),
                    builder.return_(
                        as_eresult(
                            builder,
                            host_call_record(
                                builder,
                                "host_set",
                                builder.entry("xx", xx(builder)),
                                builder.entry("loc", loc(builder)),
                                builder.entry("module", _current_module(builder)),
                                builder.entry("type", inner_field(builder, "base")),
                                builder.entry("self", _global_value(builder, xx(builder), argument(builder, "target"))),
                                builder.entry("value", argument(builder, "value")),
                            ),
                            code_value_type(builder),
                        )
                    ),
                ),
            ),
        )
    )
    for operator_name in binary_operators:
        inner_statements.append(
            builder.implement_interface(
                builder.use("type_global"),
                operator_interface(builder, operator_name),
                builder.entry(
                    operator_name,
                    body(
                        builder,
                        builder.return_(
                            interface_call(
                                builder,
                                operator_interface(builder, operator_name),
                                operator_name,
                                aspect_of_type(
                                    builder,
                                    xx(builder),
                                    inner_field(builder, "base"),
                                    operator_interface(builder, operator_name),
                                ),
                                _global_operator_argument(builder),
                            )
                        ),
                    ),
                ),
            )
        )
    for operator_name in unary_operators:
        inner_statements.append(
            builder.implement_interface(
                builder.use("type_global"),
                operator_interface(builder, operator_name),
                builder.entry(
                    operator_name,
                    body(
                        builder,
                        builder.return_(
                            interface_call(
                                builder,
                                operator_interface(builder, operator_name),
                                operator_name,
                                aspect_of_type(
                                    builder,
                                    xx(builder),
                                    inner_field(builder, "base"),
                                    operator_interface(builder, operator_name),
                                ),
                                builder.record(
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry(
                                        "base", _global_value(builder, xx(builder), argument(builder, "base"))
                                    ),
                                ),
                            )
                        ),
                    ),
                ),
            )
        )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_global"),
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
                                builder.entry(
                                    "function", _global_value(builder, xx(builder), argument(builder, "function"))
                                ),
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
                        builder.entry("function", _global_value(builder, xx(builder), argument(builder, "function"))),
                    ),
                ),
            ),
        )
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_global"),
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
                                builder.entry("value", _global_value(builder, xx(builder), argument(builder, "value"))),
                                builder.entry("key", argument(builder, "key")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    _define_extern_type(builder, inner_statements)
    _define_asm_type(builder, inner_statements)
    _define_atomic_type(builder, inner_statements)
    accessor(builder, inner_statements, "llvm_binding", "type", eval_type(builder))
    accessor(builder, inner_statements, "llvm_binding", "ptr", string_type(builder))
    method(
        builder,
        inner_statements,
        "llvm_binding",
        "val",
        builder.tuple(),
        _llvm_value_type(builder),
        _llvm_value_memory(builder, inner_field(builder, "type"), inner_field(builder, "ptr")),
    )
    binding_implementation(
        builder,
        inner_statements,
        "llvm_binding",
        ok_code_value(
            builder,
            code_value_of(
                builder,
                argument(builder, "code"),
                _llvm_value_memory(builder, inner_field(builder, "type"), inner_field(builder, "ptr")),
            ),
        ),
        binding_drop_body(builder),
    )
    binding_implementation(
        builder,
        inner_statements,
        "binding_empty",
        builder.module_builder.panic(builder.string("llvm: unit binding has no value")),
        builder.eresult_ok(builder.module_builder.types_code(), code_none(builder, loc(builder))),
    )
    marker_type(
        builder,
        inner_statements,
        "type_unit",
        "unit",
        "aspect_unit",
        builder.aspect_dispatch(lower_use(builder, "aspect_unit_id"), aspect_id(builder, "bind")),
    )
    inner_statements.append(builder.implement_interface(builder.use("type_unit"), object_type(builder, "aspect_unit")))
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_unit"),
            builder.module_builder.eval_aspect_bind(),
            builder.entry(
                "bind",
                builder.eresult_ok(
                    builder.module_builder.types_bind_result(),
                    builder.call(
                        builder.module_builder.eval_bind_result(),
                        builder.record(
                            builder.entry("code", code_none(builder, loc(builder))),
                            builder.entry("binding", construct_with(builder, "binding_empty", builder.tuple())),
                        ),
                    ),
                ),
            ),
        )
    )

    # The range methods: `iter` a copy of the range (a fresh iteration), `step` moves to the next element
    # (false past the end), `get` the current element.
    def range_method(name):
        range_values = graft(builder, builder.use("range_values"))
        if name == "iter":
            return builder.module_builder.as_(range_values, builder.lower(inner_field(builder, "handle_type")))
        if name == "step":
            return builder.module_builder.labeled(
                "step",
                builder.sequence(
                    builder.let("i", builder.module_builder.field(range_values, builder.number(0))),
                    builder.module_builder.set(
                        builder.module_builder.field(range_values, builder.number(0)),
                        builder.module_builder.operator_add(builder.use("i"), builder.number(1)),
                    ),
                    builder.module_builder.set(
                        builder.module_builder.field(range_values, builder.number(2)), builder.use("i")
                    ),
                    builder.module_builder.return_to(
                        "step",
                        builder.module_builder.operator_lt(
                            builder.use("i"), builder.module_builder.field(range_values, builder.number(1))
                        ),
                    ),
                ),
            )
        if name == "get":
            return builder.module_builder.field(range_values, builder.number(2))
        raise AssertionError(name)

    target_builder.handle_methods(
        builder,
        inner_statements,
        "type_range",
        "aspect_range",
        [("element", eval_type(builder)), ("under", eval_type(builder))],
        RANGE_METHODS,
        range_method,
        prelude=lambda: [
            builder.let(
                "range_values", target_builder.retag_values(builder, builder.use("receiver"), builder.use("under"))
            )
        ],
    )
    self_type(
        builder,
        inner_statements,
        "type_loop",
        builder.string("loop"),
        builder.aspect_dispatch(
            lower_use(builder, "aspect_loop_id"), aspect_id(builder, "field"), aspect_id(builder, "bind")
        ),
        can_cast_from_self(builder),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_loop"))),
    )
    inner_statements.append(builder.implement_interface(builder.use("type_loop"), object_type(builder, "aspect_loop")))
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_loop"),
            builder.module_builder.eval_aspect_bind(),
            builder.entry("bind", target_builder.bind_empty(builder, "binding_empty_value")),
        )
    )
    self_type(
        builder,
        inner_statements,
        "type_trap",
        builder.string("trap"),
        builder.aspect_dispatch(
            lower_use(builder, "aspect_trap_id"), aspect_id(builder, "function"), aspect_id(builder, "bind")
        ),
        target_builder.no_cast_from(builder),
        target_builder.cast_from_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_trap"))),
    )
    inner_statements.append(builder.implement_interface(builder.use("type_trap"), object_type(builder, "aspect_trap")))
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_trap"),
            builder.module_builder.eval_aspect_bind(),
            builder.entry("bind", target_builder.bind_empty(builder, "binding_empty_value")),
        )
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("type_trap"),
            aspect_interface(builder, "function"),
            builder.entry(
                "call",
                body(
                    builder,
                    builder.let("out", _instructions_new(builder)),
                    push(
                        builder,
                        builder.use("out"),
                        construct(
                            builder,
                            "instruction",
                            builder.entry("kind", builder.call(builder.lower_use("instruction_trap"), builder.tuple())),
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
    target_builder.unit_iterator_methods(
        builder,
        inner_statements,
        "type_loop",
        "loop",
        lambda: builder.call(
            builder.eval_builtin("value_empty"), construct_with(builder, "type_unit", builder.tuple())
        ),
    )
    inner_statements.append(
        builder.implement_interface(
            builder.use("llvm_target"),
            builder.module_builder.eval_target(),
            # The exception hooks (`initial_bind`, `cast_exception`, `exc_cleanup`, `guarded`, `try_catch_finally`).
            *exception.target_hooks(builder),
            builder.entry(
                "seq",
                body(
                    builder,
                    builder.let("out", _instructions_new(builder)),
                    builder.let("state", builder.record(builder.entry("any", builder.int_of(0)))),
                    builder.foreach(
                        argument(builder, "entries"),
                        "entry",
                        builder.sequence(
                            append_code(builder, builder.use("out"), builder.use("entry")),
                            builder.if_only(
                                is_target_code(builder, builder.use("entry")),
                                builder.module_builder.set(
                                    builder.field(builder.use("state"), "any"), number(builder, 1)
                                ),
                            ),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            code_type(builder),
                            builder.if_else(
                                builder.equal(builder.field(builder.use("state"), "any"), number(builder, 1)),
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
                            lowered_object_type(builder, "instruction"),
                            _branch_instruction(
                                builder,
                                builder.call_method(_inner_module(builder), "label_of", argument(builder, "dest")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.entry(
                "land",
                body(
                    builder,
                    builder.let("out", _instructions_new(builder)),
                    push(
                        builder,
                        builder.use("out"),
                        _label_instruction(
                            builder, builder.call_method(_inner_module(builder), "label_of", argument(builder, "dest"))
                        ),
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
                    builder.let("type", builder.field(argument(builder, "argument"), "value")),
                    builder.let("register", _fresh(builder, _inner_module(builder))),
                    push(
                        builder,
                        builder.use("out"),
                        _load_instruction(
                            builder,
                            loc(builder),
                            builder.use("register"),
                            builder.use("type"),
                            _exit_slot(builder, argument(builder, "dest"), builder.use("type")),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            code_value_type(builder),
                            code_value_of(
                                builder,
                                _code_of(builder, builder.use("out")),
                                _llvm_value_new(builder, builder.use("type"), builder.use("register")),
                            ),
                        )
                    ),
                ),
            ),
            structural_exits(builder)[0],
            structural_exits(builder)[1],
            # A dynamic value leaving a block is carried to its landing (stored in the landing's slot there); a
            # declaration (a global's or a function's) as the value it names.
            # A value leaving a block is read now, as an operand (a place of a binding the block drops is read before
            # the drop; a declaration's stand-in as the value it names), so the landing is typed with the base type.
            target_builder.exit_value_hook(
                builder,
                lambda code_value: _is_llvm(builder, xx(builder), code_value),
                lambda code_value: unwrap_method(
                    builder,
                    as_eresult(
                        builder,
                        _operand(
                            builder,
                            xx(builder),
                            loc(builder),
                            _inner_module(builder),
                            builder.if_else(
                                has_aspect(
                                    builder, xx(builder), code_value_value_type(builder, code_value), "aspect_global"
                                ),
                                aspect_call(
                                    builder,
                                    xx(builder),
                                    code_value_value_type(builder, code_value),
                                    "aspect_global",
                                    "base",
                                ),
                                code_value_value_type(builder, code_value),
                            ),
                            code_value,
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
                    builder.let("out", _instructions_new(builder)),
                    builder.let(
                        "branch",
                        _branch_instruction(
                            builder, builder.call_method(_inner_module(builder), "label_of", argument(builder, "dest"))
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(argument(builder, "argument"), "is_some")),
                        builder.sequence(
                            append_code(builder, builder.use("out"), argument(builder, "value", "code")),
                            push(builder, builder.use("out"), builder.use("branch")),
                            return_method(
                                builder, builder.eresult_ok(code_type(builder), _code_of(builder, builder.use("out")))
                            ),
                        ),
                    ),
                    # the carried value, stored in the landing's slot
                    builder.let("type", builder.field(argument(builder, "argument"), "value")),
                    builder.let(
                        "operand",
                        unwrap_method(
                            builder,
                            as_eresult(
                                builder,
                                _operand(
                                    builder,
                                    xx(builder),
                                    loc(builder),
                                    _inner_module(builder),
                                    builder.use("type"),
                                    argument(builder, "value"),
                                ),
                                code_value_type(builder),
                            ),
                            code_type(builder),
                        ),
                    ),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("operand"))),
                    push(
                        builder,
                        builder.use("out"),
                        _store_instruction(
                            builder,
                            loc(builder),
                            _llvm_value_of(builder, builder.use("operand")),
                            _exit_slot(builder, argument(builder, "dest"), builder.use("type")),
                        ),
                    ),
                    push(builder, builder.use("out"), builder.use("branch")),
                    builder.return_(builder.eresult_ok(code_type(builder), _code_of(builder, builder.use("out")))),
                ),
            ),
            # A cleanup block: land, run the cleanup, continue to the next block.
            builder.entry(
                "exit_trampoline",
                body(
                    builder,
                    builder.let("out", _instructions_new(builder)),
                    push(
                        builder,
                        builder.use("out"),
                        _label_instruction(
                            builder, builder.call_method(_inner_module(builder), "label_of", argument(builder, "key"))
                        ),
                    ),
                    append_code(builder, builder.use("out"), argument(builder, "cleanup")),
                    # a carried value moves on to the next landing's slot
                    builder.if_only(
                        builder.field(argument(builder, "argument"), "is_some"),
                        builder.sequence(
                            builder.let("type", builder.field(argument(builder, "argument"), "value")),
                            builder.let("register", _fresh(builder, _inner_module(builder))),
                            push(
                                builder,
                                builder.use("out"),
                                _load_instruction(
                                    builder,
                                    loc(builder),
                                    builder.use("register"),
                                    builder.use("type"),
                                    _exit_slot(builder, argument(builder, "key"), builder.use("type")),
                                ),
                            ),
                            push(
                                builder,
                                builder.use("out"),
                                _store_instruction(
                                    builder,
                                    loc(builder),
                                    _llvm_value_new(builder, builder.use("type"), builder.use("register")),
                                    _exit_slot(builder, argument(builder, "next"), builder.use("type")),
                                ),
                            ),
                        ),
                    ),
                    push(
                        builder,
                        builder.use("out"),
                        _branch_instruction(
                            builder, builder.call_method(_inner_module(builder), "label_of", argument(builder, "next"))
                        ),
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
                        builder.not_(builder.field(inner_field(builder, "function_result"), "is_some")),
                        builder.module_builder.panic(
                            builder.string("function-level return outside a function compile")
                        ),
                    ),
                    builder.let("result_type", builder.field(inner_field(builder, "function_result"), "value")),
                    builder.if_only(
                        has_aspect(builder, xx(builder), builder.use("result_type"), "aspect_void"),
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
                                        builder, builder.module_builder.eval_type(), "desc", builder.use("result_type")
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
                                        _inner_module(builder),
                                        builder.use("result_type"),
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
                        "__lower_value",
                        builder.if_only(
                            or_bool(
                                builder,
                                is_target_code(builder, code_value_code(builder, builder.use("__lower_value"))),
                                builder.not_(code_value_has_value(builder, builder.use("__lower_value"))),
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
                        "__graft_value",
                        return_method(
                            builder,
                            error_code_value(builder, loc(builder), "llvm target: a nested stage may not graft"),
                        ),
                    ),
                    builder.let("__lower_values", builder.list_new(builder.module_builder.eval_value())),
                    builder.foreach(
                        argument(builder, "lower_values"),
                        "__lower_value",
                        builder.push(
                            builder.use("__lower_values"), code_value_value(builder, builder.use("__lower_value"))
                        ),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            builder.call(
                                builder.eval_builtin("stage_const"),
                                builder.record(
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("tree", argument(builder, "tree")),
                                    builder.entry("lowers", builder.use("__lower_values")),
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
                                _inner_module(builder),
                                _integer_type(builder, "i1"),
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
                    builder.let("module", _inner_module(builder)),
                    builder.let("out", _instructions_new(builder)),
                    builder.let("head", _fresh_label(builder, builder.use("module"))),
                    push(builder, builder.use("out"), _branch_instruction(builder, builder.use("head"))),
                    push(builder, builder.use("out"), _label_instruction(builder, builder.use("head"))),
                    append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "body"))),
                    builder.if_only(
                        builder.not_(code_value_ended(builder, argument(builder, "body"))),
                        push(builder, builder.use("out"), _branch_instruction(builder, builder.use("head"))),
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
    inner_statements.append(builder.let("llvm_definition", builder.define_function(builder.use("definer"), "llvm")))
    inner_statements.append(
        builder.function_implementation(
            builder.use("llvm_definition"),
            object_type(builder, "dependency_cell"),
            builder.option_type_some(object_type(builder, "llvm_module")),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    builder.return_(
                        _llvm_module_new(builder, target_builder.fresh_unique(builder), builder.use("arg"))
                    ),
                )
            ),
        )
    )
    _data_definitions(builder, inner_statements)
    accessor(builder, inner_statements, "parameter_slot", "type", eval_type(builder))
    accessor(builder, inner_statements, "parameter_slot", "ptr", string_type(builder))
    accessor(
        builder, inner_statements, "parameter_slot", "parts", builder.list_type(object_type(builder, "parameter_slot"))
    )
    _initial_bind_implementation(builder, inner_statements, "type_integer")
    _initial_bind_implementation(builder, inner_statements, "type_float")
    _initial_bind_implementation(builder, inner_statements, "type_pointer")
    _initial_bind_implementation(builder, inner_statements, "type_array")
    _initial_bind_implementation(builder, inner_statements, "type_struct")
    _initial_bind_implementation(builder, inner_statements, "type_function")
    _initial_bind_implementation(builder, inner_statements, "type_void")

    # The unsafe conversions, named: a pointer to another pointer type and a function to a pointer (retags, every
    # pointer being `ptr`), a pointer to an address-sized integer (`ptrtoint`, the architecture's `isize` width) and
    # one to a pointer (`inttoptr`).
    def base_of(type_):
        return builder.if_else(
            has_aspect(builder, xx(builder), type_, "aspect_global"),
            aspect_call(builder, xx(builder), type_, "aspect_global", "base"),
            type_,
        )

    def is_pointer(type_):
        return has_aspect(builder, xx(builder), base_of(type_), "aspect_pointer")

    def in_memory(type_):
        # An in-memory global (`global(T)`): its reference is a pointer to its storage.
        return and_bool(
            builder,
            has_aspect(builder, xx(builder), type_, "aspect_global"),
            aspect_call(builder, xx(builder), type_, "aspect_global", "mem"),
        )

    def is_pointer_source(type_):
        return or_bool(builder, is_pointer(type_), in_memory(type_))

    def is_function(type_):
        return has_aspect(builder, xx(builder), base_of(type_), "aspect_function")

    def is_address_integer(type_):
        return and_bool(
            builder,
            has_aspect(builder, xx(builder), base_of(type_), "aspect_integer"),
            builder.equal(
                aspect_call(builder, xx(builder), base_of(type_), "aspect_integer", "bits"),
                builder.field(lower_use(builder, "arch"), "isize", "bits"),
            ),
        )

    def function_reference(code_value, to):
        # A function dependency's symbol (by identity; its unit joins the assembly) is the pointer; a declared function
        # (a global naming its symbol) is its symbol; any other function is a reference (as in a global initializer,
        # where there is no module to emit into): the same reference under the pointer type.
        value_type = code_value_value_type(builder, code_value)

        def dependency_field(field_name):
            return aspect_call(builder, xx(builder), value_type, "type_function_dependency_interface", field_name)

        return builder.module_builder.labeled(
            "function_reference",
            builder.sequence(
                builder.if_only(
                    has_aspect(builder, xx(builder), value_type, "type_function_dependency_interface"),
                    builder.sequence(
                        # the dependency's unit is compiled already (its cell); a reference records the cell in the
                        # builder's uses (the assembler takes the unit from it) and is the symbol by identity; the
                        # body's compile errors are this reference's
                        builder.let("__function_cell", dependency_field("cell")),
                        builder.if_only(
                            builder.not_(
                                builder.equal(
                                    builder.field(
                                        builder.call_method(builder.use("__function_cell"), "errs", builder.tuple()),
                                        "len",
                                    ),
                                    builder.int_of(0),
                                )
                            ),
                            builder.module_builder.return_to(
                                "function_reference",
                                builder.eresult_errors(
                                    code_value_type(builder),
                                    builder.call_method(builder.use("__function_cell"), "errs", builder.tuple()),
                                ),
                            ),
                        ),
                        builder.call_method(
                            _current_module(builder),
                            "use_cell",
                            builder.record(
                                builder.entry("cell", builder.use("__function_cell")),
                                builder.entry("loc", loc(builder)),
                            ),
                        ),
                        builder.module_builder.return_to(
                            "function_reference",
                            ok_code_value(
                                builder,
                                code_value_of(
                                    builder,
                                    code_value_code(builder, code_value),
                                    _llvm_value_new(
                                        builder,
                                        to,
                                        builder.concatenate(builder.string("@"), dependency_field("symbol")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    has_aspect(builder, xx(builder), value_type, "aspect_global"),
                    builder.module_builder.return_to(
                        "function_reference",
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                code_value_code(builder, code_value),
                                _llvm_value_new(
                                    builder, to, aspect_call(builder, xx(builder), value_type, "aspect_global", "ref")
                                ),
                            ),
                        ),
                    ),
                ),
                builder.module_builder.return_to(
                    "function_reference",
                    ok_code_value(
                        builder,
                        code_value_of(
                            builder,
                            code_value_code(builder, code_value),
                            _llvm_value_new(
                                builder, to, _value_reference(builder, _llvm_value_of(builder, code_value))
                            ),
                        ),
                    ),
                ),
            ),
        )

    def loaded(code_value, make):
        # The value as its base type (a global or constant reference cast to its base: a load, or the reference as
        # a plain value), then converted.
        return target_builder.loaded_as(builder, base_of(code_value_value_type(builder, code_value)), code_value, make)

    def pointer_cast(code_value, to):
        # An in-memory global's address is its reference under the pointer type (no load); anything else is the
        # pointer value retagged.
        return builder.if_else(
            in_memory(code_value_value_type(builder, code_value)),
            ok_code_value(
                builder,
                code_value_of(
                    builder,
                    code_value_code(builder, code_value),
                    _llvm_value_new(
                        builder,
                        to,
                        aspect_call(
                            builder, xx(builder), code_value_value_type(builder, code_value), "aspect_global", "ref"
                        ),
                    ),
                ),
            ),
            loaded(code_value, lambda value: _retag(builder, value, to)),
        )

    target_builder.named_conversion(
        builder,
        inner_statements,
        "pointer_cast_definition",
        "llvm.pointer_cast",
        is_pointer_source,
        is_pointer,
        pointer_cast,
    )
    target_builder.named_conversion(
        builder,
        inner_statements,
        "function_to_pointer_definition",
        "llvm.function_to_pointer",
        lambda type_: or_bool(
            builder, is_function(type_), has_aspect(builder, xx(builder), type_, "type_function_dependency_interface")
        ),
        is_pointer,
        function_reference,
    )

    # The address of a place in memory (a struct, array, number or pointer binding, field or element, a composite at
    # its one slot, a slot not yet bound such as a coroutine frame `new` made: `_lv_place`) under a pointer type; a
    # value not in memory (a register, a literal) has none.
    def aggregate(type_):
        return functools.reduce(
            lambda condition, kind: or_bool(builder, condition, has_aspect(builder, xx(builder), type_, kind)),
            ["aspect_array", "aspect_integer", "aspect_float", "aspect_pointer"],
            has_aspect(builder, xx(builder), type_, "aspect_struct"),
        )

    def address_of(code_value, to):
        return builder.match_of(
            _value_place(builder, _llvm_value_of(builder, code_value)),
            "__place",
            None,
            builder.entry(
                "some",
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        code_value_code(builder, code_value),
                        _llvm_value_new(builder, to, builder.use("__place")),
                    ),
                ),
            ),
            builder.entry("none", error_code_value(builder, loc(builder), "llvm.addr_of: the value is not in memory")),
        )

    target_builder.named_conversion(
        builder, inner_statements, "address_of_definition", "llvm.address_of", aggregate, is_pointer, address_of
    )
    # A pointer value under a function type (a retag): calling it is an indirect call through the address.
    target_builder.named_conversion(
        builder,
        inner_statements,
        "pointer_to_function_definition",
        "llvm.pointer_to_function",
        is_pointer,
        is_function,
        lambda code_value, to: loaded(code_value, lambda value: _retag(builder, value, to)),
    )

    # `numeric_cast`: the C conversion between numeric types, named once at the site instead of per rule: integers wrap
    # (truncate, or extend by the source's signedness), floats truncate toward zero into integers, integers and
    # floats round into floats; a constant converts losslessly or not at all.
    def numeric(type_):
        return or_bool(
            builder,
            has_aspect(builder, xx(builder), type_, "aspect_integer"),
            has_aspect(builder, xx(builder), type_, "aspect_float"),
        )

    def is_numeric_source(type_):
        return or_bool(builder, is_const(builder, xx(builder), type_), numeric(base_of(type_)))

    def numeric_cast(code_value, to):
        value = builder.use("__operand")
        value_type = builder.use("__source_type")

        def when(condition, result):
            return builder.if_only(condition, builder.module_builder.return_to("numeric_cast", result))

        return builder.module_builder.labeled(
            "numeric_cast",
            builder.sequence(
                builder.if_only(
                    is_const(builder, xx(builder), code_value_value_type(builder, code_value)),
                    builder.module_builder.return_to(
                        "numeric_cast", cast_value(builder, xx(builder), loc(builder), to, code_value)
                    ),
                ),
                builder.let("__base_type", base_of(code_value_value_type(builder, code_value))),
                builder.let(
                    "__base_value",
                    unwrap_code_value_method(
                        builder, cast_value(builder, xx(builder), loc(builder), builder.use("__base_type"), code_value)
                    ),
                ),
                # The operand as an SSA value (a place is loaded).
                builder.let(
                    "__operand",
                    unwrap_code_value_method(
                        builder,
                        _ssa_current(builder, builder.use("__base_value")),
                    ),
                ),
                builder.let("__source_type", code_value_value_type(builder, value)),
                builder.if_only(
                    and_bool(
                        builder,
                        has_aspect(builder, xx(builder), value_type, "aspect_integer"),
                        has_aspect(builder, xx(builder), to, "aspect_integer"),
                    ),
                    builder.sequence(
                        builder.let("__source_bits", code_value_bits(builder, value_type, "aspect_integer")),
                        builder.let("__target_bits", aspect_call(builder, xx(builder), to, "aspect_integer", "bits")),
                        when(
                            builder.equal(builder.use("__source_bits"), builder.use("__target_bits")),
                            _retag(builder, value, to),
                        ),
                        when(
                            builder.module_builder.operator_gt(
                                builder.use("__source_bits"), builder.use("__target_bits")
                            ),
                            _convert(builder, builder.string("trunc"), value, to),
                        ),
                        builder.module_builder.return_to(
                            "numeric_cast",
                            _convert(
                                builder,
                                builder.if_else(
                                    aspect_call(builder, xx(builder), value_type, "aspect_integer", "signed"),
                                    builder.string_constant("sext"),
                                    builder.string_constant("zext"),
                                ),
                                value,
                                to,
                            ),
                        ),
                    ),
                ),
                when(
                    and_bool(
                        builder,
                        has_aspect(builder, xx(builder), value_type, "aspect_float"),
                        has_aspect(builder, xx(builder), to, "aspect_integer"),
                    ),
                    _convert(
                        builder,
                        builder.if_else(
                            aspect_call(builder, xx(builder), to, "aspect_integer", "signed"),
                            builder.string_constant("fptosi"),
                            builder.string_constant("fptoui"),
                        ),
                        value,
                        to,
                    ),
                ),
                when(
                    and_bool(
                        builder,
                        has_aspect(builder, xx(builder), value_type, "aspect_integer"),
                        has_aspect(builder, xx(builder), to, "aspect_float"),
                    ),
                    _convert(
                        builder,
                        builder.if_else(
                            aspect_call(builder, xx(builder), value_type, "aspect_integer", "signed"),
                            builder.string_constant("sitofp"),
                            builder.string_constant("uitofp"),
                        ),
                        value,
                        to,
                    ),
                ),
                builder.let("__source_float_bits", code_value_bits(builder, value_type, "aspect_float")),
                builder.let("__target_float_bits", aspect_call(builder, xx(builder), to, "aspect_float", "bits")),
                when(
                    builder.equal(builder.use("__source_float_bits"), builder.use("__target_float_bits")),
                    _retag(builder, value, to),
                ),
                when(
                    builder.module_builder.operator_gt(
                        builder.use("__source_float_bits"), builder.use("__target_float_bits")
                    ),
                    _convert(builder, builder.string("fptrunc"), value, to),
                ),
                builder.module_builder.return_to("numeric_cast", _convert(builder, builder.string("fpext"), value, to)),
            ),
        )

    target_builder.named_conversion(
        builder,
        inner_statements,
        "numeric_cast_definition",
        "llvm.numeric_cast",
        is_numeric_source,
        numeric,
        numeric_cast,
    )
    target_builder.named_conversion(
        builder,
        inner_statements,
        "pointer_to_integer_definition",
        "llvm.pointer_to_integer",
        is_pointer,
        is_address_integer,
        lambda code_value, to: loaded(
            code_value, lambda value: _convert(builder, builder.string("ptrtoint"), value, to)
        ),
    )
    target_builder.named_conversion(
        builder,
        inner_statements,
        "integer_to_pointer_definition",
        "llvm.integer_to_pointer",
        is_address_integer,
        is_pointer,
        lambda code_value, to: _convert(builder, builder.string("inttoptr"), code_value, to),
    )
    # The type and dependency factories as const functions: constants in, constants out; the host
    # functions (`h_<name>`) are for other libraries' host code.
    field_specification = (
        "tuple",
        ("object", builder.lower(target_builder.object_type(builder, "llvm_field"))),
        builder.lower(target_builder.object_type(builder, "llvm_field")),
    )
    target_builder.const_factory(
        builder,
        inner_statements,
        "field_definition",
        "llvm.field",
        builder.use("c_field"),
        ("record", [("key", "key"), ("type", "type")]),
        result=("object", target_builder.lowered_object_type(builder, "llvm_field")),
    )
    for name, specification in [
        ("pointer", "type"),
        ("tuple", ("tuple", "type", target_builder.eval_type(builder))),
        ("record", ("keyed", "type")),
        ("record_declare", "string"),
        ("array", ("record", [("element", "type"), ("count", "int")])),
        ("struct", ("record", [("name", "string"), ("fields", field_specification)])),
        (
            "tail",
            (
                "record",
                [
                    ("views", field_specification),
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
                "record",
                [
                    ("name", "string"),
                    ("fields", field_specification),
                    ("tail", ("object", builder.lower(target_builder.object_type(builder, "struct_tail")))),
                ],
            ),
        ),
        (
            "function",
            ("record", [("parameters", ("tuple", "type", target_builder.eval_type(builder))), ("return_type", "type")]),
        ),
        (
            "function_variadic",
            ("record", [("parameters", ("tuple", "type", target_builder.eval_type(builder))), ("return_type", "type")]),
        ),
        (
            "function_throws",
            (
                "record",
                [
                    ("parameters", ("tuple", "type", target_builder.eval_type(builder))),
                    ("return_type", "type"),
                    ("throws", "type"),
                ],
            ),
        ),
    ]:
        target_builder.const_factory(
            builder,
            inner_statements,
            name + "_definition",
            "llvm." + name,
            builder.use("c_" + name),
            specification,
            # `tail` yields a struct tail (an object), every other factory a type
            result=(
                ("object", target_builder.lowered_object_type(builder, "struct_tail")) if name == "tail" else "type"
            ),
            yields_type=name != "tail",
        )
    # `range(element)`: the range constructor's lowering wrapper (its function value in a body).
    target_builder.const_factory(
        builder, inner_statements, "range_definition", "llvm.range", builder.use("c_range"), "type", result="wrapper"
    )
    target_builder.record_implementation_const_function(builder, inner_statements, "llvm")
    # `host_function_parts({xx, type})`: the parts of a function type for libraries' host code (a coroutine's declared
    # type taken apart: coroutine_dynamic_llvm.atz): its parameter types, result type and exception type; none when
    # `type` is not a function type.
    function_parts_type = builder.record(
        builder.entry("parameters", builder.list_type(eval_type(builder))),
        builder.entry("return_type", eval_type(builder)),
        builder.entry("throws", exception.optional_type(builder)),
    )
    _function_definition(
        builder,
        inner_statements,
        "host_function_parts",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("type", eval_type(builder))),
        builder.call(builder.module_builder.types_option(), function_parts_type),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_function_parts",
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "type"), "aspect_function")),
                builder.return_(builder.option_none(function_parts_type)),
            ),
            builder.let(
                "function_aspect", aspect_of(builder, xx(builder), argument(builder, "type"), "aspect_function")
            ),
            builder.return_(
                builder.option_some(
                    function_parts_type,
                    builder.record(
                        builder.entry(
                            "parameters",
                            lowered_interface_call_no_argument(
                                builder, "aspect_function", "parameters", builder.use("function_aspect")
                            ),
                        ),
                        builder.entry(
                            "return_type",
                            lowered_interface_call_no_argument(
                                builder, "aspect_function", "return_type", builder.use("function_aspect")
                            ),
                        ),
                        builder.entry(
                            "throws",
                            lowered_interface_call_no_argument(
                                builder, "aspect_function", "throws", builder.use("function_aspect")
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    # `host_coroutine_box({xx, init, dependency})`: the boxing constructor of a coroutine (coroutine_dynamic_llvm.atz):
    # a `type_coroutine_box` over the function the checked `init` (`type_coroutine_in`) holds and the dependency
    # `dependency` taking the frame's pointer; none when `init` is not a coroutine's checked init.
    _function_definition(
        builder,
        inner_statements,
        "host_coroutine_box",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("init", eval_type(builder)),
            builder.entry("dependency", eval_type(builder)),
        ),
        builder.call(builder.module_builder.types_option(), eval_type(builder)),
    )
    function_implementation(
        builder,
        inner_statements,
        "host_coroutine_box",
        body(
            builder,
            builder.if_only(
                builder.not_(
                    has_aspect(builder, xx(builder), argument(builder, "init"), "type_coroutine_in_interface")
                ),
                builder.return_(builder.option_none(eval_type(builder))),
            ),
            builder.return_(
                builder.option_some(
                    eval_type(builder),
                    construct(
                        builder,
                        "type_coroutine_box",
                        builder.entry(
                            "function",
                            aspect_call(
                                builder,
                                xx(builder),
                                argument(builder, "init"),
                                "type_coroutine_in_interface",
                                "function",
                            ),
                        ),
                        builder.entry("dependency", argument(builder, "dependency")),
                    ),
                )
            ),
        ),
    )
    inner_statements.append(builder.finish(builder.use("definer")))
    passthrough = [
        "field_type",
        "pointer",
        "array",
        "field",
        "struct",
        "struct_tail",
        "tail",
        "function",
        "function_variadic",
        "function_throws",
        "tuple",
        "record",
        "record_declare",
        "record_implementation",
        "range",
        "function_dependency",
        "function_dependency_strict",
        "coroutine_dependency",
        "function_declare",
        "function_implementation",
        "allocation_dependency",
        "data_dependency",
        "c_string_dependency",
    ]
    definitions = []
    definitions.append(builder.entry("new", builder.field(builder.use("llvm_definition"), "func")))
    definitions.append(builder.entry("module_type", object_type(builder, "llvm_module")))
    # the SipHash key block's identity (the module object's `siphash_key`)
    definitions.append(builder.entry("siphash_key_id", builder.use("siphash_key_id")))
    definitions.append(builder.entry("host_siphash_dependency", builder.use("host_siphash_dependency")))
    definitions.append(builder.entry("host_failed_dependencies_new", builder.use("host_failed_dependencies_new")))
    definitions.append(builder.entry("host_dependencies_check", builder.use("host_dependencies_check")))
    # the type and integer interface ids, for a type delegating a chosen set of an llvm integer's aspects (enum)
    definitions.append(builder.entry("type_id", builder.use("aspect_llvm_type_id")))
    definitions.append(builder.entry("integer_id", builder.use("aspect_integer_id")))
    # the float type of a format, for an architecture extension's further formats
    definitions.append(builder.entry("host_float", builder.use("c_float")))
    # the extern type with attributes and metadata, for an architecture extension's imports
    definitions.append(builder.entry("host_extern_type", builder.use("c_extern_type")))
    definitions.append(builder.entry("metadata_other_type", builder.field(builder.use("meta"), "other_type")))
    definitions.append(builder.entry("arch", builder.use("arch")))
    definitions.append(builder.entry("metadata_type", object_type(builder, "metadata")))
    definitions.append(builder.entry("metadata_other", builder.use("metadata_other")))
    definitions.append(builder.entry("metadata_new", builder.field(builder.use("metadata"), "new")))
    definitions.append(builder.entry("field_type", object_type(builder, "llvm_field")))
    definitions.append(builder.entry("initializer_type", object_type(builder, "initializer")))
    definitions.append(builder.entry("init_count", builder.use("host_initializer_count")))
    # function keys and the function pointer table dependency over them, for libraries' host code (vtables)
    definitions.append(builder.entry("function_key", builder.use("host_function_key")))
    definitions.append(builder.entry("dependency_key", builder.use("host_dependency_key")))
    definitions.append(builder.entry("key_function", builder.use("host_key_function")))
    definitions.append(builder.entry("function_pointer_dependency_keys", builder.use("c_fnptr_dep_keys")))
    definitions.append(builder.entry("function_key_type", object_type(builder, "function_key")))
    for form in INITIALIZER_FORMS:
        definitions.append(builder.entry("initializer_" + form, builder.use("initializer_" + form)))
    for name in passthrough[1:]:
        # A dependency factory is a host function (its result is a declaration: a type naming its symbol, a host
        # value); a type factory stays a const function, so its result is a type for `as` in host code.
        definitions.append(
            builder.entry(
                name,
                (
                    builder.use("c_" + name)
                    if name in DEPENDENCY_FACTORIES
                    else builder.field(builder.use(name + "_definition"), "func")
                ),
            )
        )
        definitions.append(builder.entry("host_" + name, builder.use("c_" + name)))
    for name in CONVERSION_NAMES + coroutine.CONST_FUNCTIONS:
        definitions.append(builder.entry(name, builder.field(builder.use(name + "_definition"), "func")))
    for name in UNION_EXPORTS:
        definitions.append(builder.entry(name, builder.use("host_" + name)))
    for object_name in [
        "type_integer",
        "type_void",
        "type_loop",
        "type_trap",
        "type_asm",
        "type_atomic",
        "type_pointer",
        "type_global",
        "type_array",
        "type_unit",
        "type_composite",
        "type_allocation_dependency",
        "type_suspend",
        "type_await",
        "type_call",
        "type_coroutine_in",
        "type_coroutine_new",
        "type_coroutine_box",
        "type_throw",
    ]:
        definitions.append(builder.entry(object_name + "_new", builder.field(builder.use(object_name), "new")))
    for name, inner in COROUTINE_HOST:
        definitions.append(
            builder.entry(name, builder.use(inner) if inner == name else builder.field(builder.use(inner), "new"))
        )
    inner_statements.append(builder.return_(builder.record(*definitions)))
    if part == "types":
        return inner_statements

    # The type objects and hooks are made at the stage above: lowered, their constructors (callable types) are the
    # functions this host-facing level calls (`lty`, `mk_arg`); at one level a constructor is a type, not callable.
    dependency_fields = [
        ("name", string_type(builder)),
        ("parameters", builder.list_type(string_type(builder))),
        ("type", eval_type(builder)),
        ("body", builder.module_builder.types_expr()),
    ]
    # (name, fields, result type)
    siphash_factories = [
        ("function_dependency", dependency_fields, builder.module_builder.eval_value()),
        ("function_dependency_strict", dependency_fields, builder.module_builder.eval_value()),
        ("function_declare", dependency_fields[:3], builder.module_builder.eval_value()),
        ("coroutine_dependency", dependency_fields, coroutine.coroutine_result_type(builder)),
    ]
    middle_statements = []
    middle_statements.append(builder.let("type_stage", builder.import_local("type_stage", TYPES_FILE)))
    # the module's SipHash cell: its unit compiled now, once
    middle_statements.append(
        builder.let(
            "siphash_cell",
            builder.call(builder.field(builder.use("type_stage"), "host_siphash_dependency"), builder.tuple()),
        )
    )
    # the module's record of failed dependencies, given to the factories with the SipHash cell (`dependencies_check`)
    middle_statements.append(
        builder.let(
            "failed_dependencies_record",
            builder.call(builder.field(builder.use("type_stage"), "host_failed_dependencies_new"), builder.tuple()),
        )
    )
    exported = []
    for specification in LLVM_INTEGER_SPECIFICATIONS:
        exported.append(specification.name)
        middle_statements.append(
            builder.let(
                specification.name,
                lowered_type_instance(
                    builder,
                    "type_integer",
                    builder.record(
                        builder.entry("bits", builder.int_of(specification.bits)),
                        builder.entry("signed", builder.boolean(specification.signed)),
                        builder.entry("min", builder.number(specification.min)),
                        builder.entry("max", builder.number(specification.max)),
                    ),
                ),
            )
        )
    # the architecture's parameters (llvm_arch.py: the pointer width), for libraries sizing pointers
    exported.append("arch")
    middle_statements.append(builder.let("arch", builder.field(builder.use("type_stage"), "arch")))
    # the address-sized integers (`size_t`, `ssize_t`): the architecture's, the same types as the integers of
    # their width
    for name in ["usize", "isize"]:
        exported.append(name)
        middle_statements.append(
            builder.let(
                name,
                lowered_type_instance(builder, "type_integer", builder.field(builder.use("type_stage"), "arch", name)),
            )
        )
    for bits, ir, int_bound in [(32, "float", 2.0**24), (64, "double", 2.0**53)]:
        exported.append("f" + str(bits))
        float_format_record = float_format(builder, bits, ir, bits // 8, int_bound, False, None)
        middle_statements.append(
            builder.let(
                "f" + str(bits),
                builder.call(builder.field(builder.use("type_stage"), "host_float"), float_format_record),
            )
        )
    exported.append("void")
    middle_statements.append(builder.let("void", lowered_type_instance(builder, "type_void", builder.tuple())))
    exported.append("unit")
    middle_statements.append(builder.let("unit", lowered_type_instance(builder, "type_unit", builder.tuple())))
    exported.append("loop")
    # `loop`: the endless loop's lowering wrapper (iterated where it arrives lowered), like `trap`.
    middle_statements.append(
        builder.let(
            "loop", target_builder.lower_wrapper(builder, lowered_type_instance(builder, "type_loop", builder.tuple()))
        )
    )
    exported.append("trap")
    middle_statements.append(
        builder.let(
            "trap", target_builder.lower_wrapper(builder, lowered_type_instance(builder, "type_trap", builder.tuple()))
        )
    )
    middle_statements.append(builder.let("definer", builder.define()))
    exported.extend(
        [
            "extern_function",
            "internal_function",
            "export_function",
            "export_attributes_function",
            "reference_function",
            "internal_strict_function",
            "export_strict_function",
            "asm_function",
            "atomic_function",
        ]
    )
    middle_statements.append(builder.option_type_let())
    middle_statements.append(builder.let("module_object", builder.define_object(builder.use("definer"), "llvm module")))
    middle_statements.append(
        builder.object_implementation(
            builder.use("module_object"),
            builder.record(builder.entry("module", builder.field(builder.use("type_stage"), "module_type"))),
        )
    )
    middle_statements.append(
        builder.method_implementation(
            builder.use("module_object"),
            "render",
            builder.tuple(),
            # the assembly's eresult as the builder's; module-level code, which may throw, unwraps it
            # (`target_builder.module_must`)
            builder.option_type_some(
                builder.call(
                    builder.module_builder.types_eresult(),
                    render_type(builder, builder.field(builder.use("type_stage"), "metadata_type")),
                )
            ),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "module"), "render", builder.tuple())),
        )
    )
    middle_statements.append(
        builder.method_implementation(
            builder.use("module_object"),
            "module",
            builder.tuple(),
            builder.option_type_some(builder.field(builder.use("type_stage"), "module_type")),
            builder.module_builder.option_none_type(),
            builder.stage(inner_field(builder, "module")),
        )
    )
    middle_statements.append(
        builder.method_implementation(
            builder.use("module_object"),
            "meta",
            builder.field(builder.use("type_stage"), "metadata_type"),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "module"), "meta", builder.use("arg"))),
        )
    )
    middle_statements.append(
        builder.method_implementation(
            builder.use("module_object"),
            "null",
            builder.tuple(),
            builder.option_type_some(builder.module_builder.eval_value()),
            builder.module_builder.option_none_type(),
            builder.stage(
                _lowered_global_declaration(
                    builder, builder.string("null"), _lowered_pointer_type(builder, builder.lower_use("void")), False
                )
            ),
        )
    )
    middle_statements.append(
        builder.method_implementation(
            builder.use("module_object"),
            "c_string",
            string_type(builder),
            builder.option_type_some(builder.module_builder.eval_value()),
            builder.module_builder.option_none_type(),
            builder.stage(
                _lowered_global_declaration(
                    builder,
                    builder.call_method(inner_field(builder, "module"), "add_c_string", builder.use("arg")),
                    _lowered_pointer_type(builder, builder.lower_use("u8")),
                    False,
                )
            ),
        )
    )
    # The module's SipHash key block (two zeroed i64 `values.hash` reads) as the alloc dependency defining it, so
    # an app seeds the same block: dependencies are identified by id, never by name.
    middle_statements.append(
        builder.method_implementation(
            builder.use("module_object"),
            "siphash_key",
            builder.tuple(),
            builder.option_type_some(builder.module_builder.eval_value()),
            builder.module_builder.option_none_type(),
            builder.stage(
                target_builder.lower_wrapper(
                    builder,
                    builder.call(
                        builder.field(builder.lower_use("type_stage"), "type_allocation_dependency_new"),
                        builder.record(
                            builder.entry("id", builder.field(builder.lower_use("type_stage"), "siphash_key_id")),
                            builder.entry("name", builder.string("siphash_key")),
                            builder.entry(
                                "type",
                                builder.call(
                                    builder.field(builder.lower_use("type_stage"), "host_array"),
                                    builder.record(
                                        builder.entry("element", builder.lower_use("i64")),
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
    module_type = builder.field(builder.use("module_object"), "type")
    initializer_type = builder.field(builder.use("type_stage"), "initializer_type")
    for factory in DATA_FACTORIES:
        is_constant = factory.startswith("const")
        if factory.endswith("_list"):
            target_builder.function_definition(
                builder,
                middle_statements,
                "llvm",
                factory,
                builder.record(
                    builder.entry("module", module_type),
                    builder.entry("name", string_type(builder)),
                    builder.entry("element", eval_type(builder)),
                    builder.entry("values", initializer_type),
                ),
                builder.module_builder.eval_value(),
            )
            target_builder.function_implementation(
                builder,
                middle_statements,
                factory,
                body(
                    builder,
                    builder.let(
                        "count",
                        builder.call(
                            builder.field(builder.lower_use("type_stage"), "init_count"), argument(builder, "values")
                        ),
                    ),
                    builder.return_(
                        builder.call_method(
                            builder.call_method(argument(builder, "module"), "module", builder.tuple()),
                            "data",
                            builder.record(
                                builder.entry("constant", builder.boolean(is_constant)),
                                builder.entry("name", argument(builder, "name")),
                                builder.entry(
                                    "type",
                                    builder.module_builder.as_(
                                        builder.call(
                                            builder.field(builder.lower_use("type_stage"), "type_array_new"),
                                            builder.record(
                                                builder.entry("element", argument(builder, "element")),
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
            target_builder.function_definition(
                builder,
                middle_statements,
                "llvm",
                factory,
                builder.record(
                    builder.entry("module", module_type),
                    builder.entry("name", string_type(builder)),
                    builder.entry("type", eval_type(builder)),
                    builder.entry("init", initializer_type),
                ),
                builder.module_builder.eval_value(),
            )
            target_builder.function_implementation(
                builder,
                middle_statements,
                factory,
                body(
                    builder,
                    builder.return_(
                        builder.call_method(
                            builder.call_method(argument(builder, "module"), "module", builder.tuple()),
                            "data",
                            builder.record(
                                builder.entry("constant", builder.boolean(is_constant)),
                                builder.entry("name", argument(builder, "name")),
                                builder.entry("type", argument(builder, "type")),
                                builder.entry("init", argument(builder, "init")),
                            ),
                        )
                    ),
                ),
            )
    # The dependency factories that compile a body (`function_dependency`, `function_declare` whose
    # `function_implementation` does) take the module's SipHash cell: these wrap the host functions over it.
    for name, fields, result_type in siphash_factories:
        _function_definition(
            builder,
            middle_statements,
            name,
            builder.record(*[builder.entry(field_name, field_type) for field_name, field_type in fields]),
            result_type,
        )
        if name in MODULE_THROWING_FACTORIES:
            target_builder.function_module_throws(builder, name)
        function_implementation(
            builder,
            middle_statements,
            name,
            body(
                builder,
                builder.return_(
                    builder.call(
                        builder.field(builder.lower_use("type_stage"), "host_" + name),
                        builder.record(
                            *[builder.entry(field_name, argument(builder, field_name)) for field_name, _ in fields],
                            builder.entry("siphash_cell", lower_use(builder, "siphash_cell")),
                            builder.entry("fails", lower_use(builder, "failed_dependencies_record")),
                        ),
                    )
                ),
            ),
        )
    # `dependencies_check(())`: every function dependency of this compile whose body failed (each also fails at its
    # first use), its errors thrown at once: a library's coverage app instantiates it and calls this.
    _function_definition(builder, middle_statements, "dependencies_check", builder.tuple(), builder.tuple())
    target_builder.function_module_throws(builder, "dependencies_check")
    function_implementation(
        builder,
        middle_statements,
        "dependencies_check",
        body(
            builder,
            builder.return_(
                builder.call(
                    builder.field(builder.lower_use("type_stage"), "host_dependencies_check"),
                    builder.record(builder.entry("fails", lower_use(builder, "failed_dependencies_record"))),
                )
            ),
        ),
    )
    _declaration_functions(builder, middle_statements)
    exception.host_level_definitions(builder, middle_statements, exported)
    coroutine.outer_stage_definitions(
        builder, middle_statements, exported, builder.field(builder.use("module_object"), "type")
    )
    middle_statements.append(builder.let("llvm_definition", builder.define_function(builder.use("definer"), "llvm")))
    middle_statements.append(
        builder.function_implementation(
            builder.use("llvm_definition"),
            builder.tuple(),
            builder.option_type_some(builder.field(builder.use("module_object"), "type")),
            builder.module_builder.option_none_type(),
            builder.stage(
                construct_with(
                    builder,
                    "module_object",
                    builder.record(
                        builder.entry(
                            "module",
                            builder.call(
                                builder.field(builder.lower_use("type_stage"), "new"),
                                lower_use(builder, "siphash_cell"),
                            ),
                        )
                    ),
                )
            ),
        )
    )
    middle_statements.append(builder.finish(builder.use("definer")))
    middle_definitions = []
    middle_definitions.append(builder.entry("new", builder.field(builder.use("llvm_definition"), "func")))
    for factory in DATA_FACTORIES:
        middle_definitions.append(builder.entry(factory, builder.field(builder.use(factory + "_definition"), "func")))
    middle_definitions.append(builder.entry("module_type", builder.field(builder.use("module_object"), "type")))
    for name in META_EXPORTS:
        middle_definitions.append(builder.entry(name, builder.field(builder.use("type_stage"), name)))
    for name in FUNCTION_KEY_EXPORTS:
        middle_definitions.append(builder.entry(name, builder.field(builder.use("type_stage"), name)))
    for name in INITIALIZER_EXPORTS:
        middle_definitions.append(builder.entry(name, builder.field(builder.use("type_stage"), name)))
    for name in (
        passthrough
        + ["host_" + passthrough_name for passthrough_name in passthrough[1:]]
        + CONVERSION_NAMES
        + coroutine.CONST_FUNCTIONS
        + ["type_id", "integer_id", "host_float", "host_extern_type", "metadata_other_type"]
        + UNION_EXPORTS
    ):
        base = name[len("host_") :] if name.startswith("host_") else name
        middle_definitions.append(
            builder.entry(
                name,
                (
                    builder.use(base)
                    if base in [factory_name for factory_name, _, _ in siphash_factories]
                    else builder.field(builder.use("type_stage"), name)
                ),
            )
        )
    middle_definitions.append(builder.entry("dependencies_check", builder.use("dependencies_check")))
    for name, _ in COROUTINE_HOST:
        middle_definitions.append(builder.entry(name, builder.field(builder.use("type_stage"), name)))
    for name in exported:
        middle_definitions.append(builder.entry(name, builder.use(name)))
    middle_statements.append(builder.return_(builder.record(*middle_definitions)))
    top_statements = []
    top_statements.append(builder.let("type_stage", builder.lower(builder.module_builder.sequence(middle_statements))))
    exports = []
    for name in ["new", "module_type"]:
        exports.append(builder.entry(name, builder.field(builder.use("type_stage"), name)))
    for name in META_EXPORTS:
        exports.append(builder.entry(name, builder.field(builder.use("type_stage"), name)))
    for name in FUNCTION_KEY_EXPORTS:
        exports.append(builder.entry(name, builder.field(builder.use("type_stage"), name)))
    for name in INITIALIZER_EXPORTS:
        exports.append(builder.entry(name, builder.field(builder.use("type_stage"), name)))
    for factory in DATA_FACTORIES:
        exports.append(builder.entry(factory, builder.field(builder.use("type_stage"), factory)))
    exports.append(builder.entry("dependencies_check", builder.field(builder.use("type_stage"), "dependencies_check")))
    for name, _ in COROUTINE_HOST:
        exports.append(builder.entry(name, builder.field(builder.use("type_stage"), name)))
    for name in (
        passthrough
        + ["host_" + passthrough_name for passthrough_name in passthrough[1:]]
        + CONVERSION_NAMES
        + coroutine.CONST_FUNCTIONS
        + ["type_id", "integer_id", "host_float", "host_extern_type", "metadata_other_type"]
        + UNION_EXPORTS
    ):
        exports.append(builder.entry(name, builder.field(builder.use("type_stage"), name)))
    for name in exported:
        exports.append(builder.entry(name, builder.field(builder.use("type_stage"), name)))
    top_statements.append(builder.return_(builder.record(*exports)))
    return top_statements
