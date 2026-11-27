"""glsl_es_3_00.atz: GLSL ES 3.00 shader target.

Casts between scalar kinds are strict: `as` converts constants (and bound values to their base type) only. Lossy
conversions are methods on scalar values: `wrap(T)` between `int` and `uint`, `trunc(T)` from `float` to an integer
kind, `to_float(float)` from an integer kind. Vectors and matrices construct from components of their own kind (or
constants) only. `struct{name, fields}` is a user struct type, declared in the shader by the module that first
spells it (`glsl_module.ir`); a record with exactly its fields converts to it.
"""

from .. import target_builder

from ..core import errs, values
from ..target_builder import (
    bind_value_aspects,
    eresult_string_type,
    bind_fresh_implementation,
    lowered_type_instance,
    argument,
    aspect_call,
    accessor,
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
    count_let,
    count_loop,
    code_value_no_value,
    code_value_of,
    code_value_code,
    code_value_ended,
    code_value_has_value,
    code_value_type,
    code_value_value_type,
    code_value_value,
    define_interface,
    define_object,
    bool_false,
    bool_true,
    error_code_value,
    function_implementation,
    function_fails,
    has_aspect,
    has_aspect_type,
    host_call,
    host_call_record,
    lowered_interface_call_no_argument,
    inner_field,
    int_type,
    is_const,
    is_equal,
    is_target_code,
    loc,
    loc_type,
    aspect_lookup,
    aspect_of_type,
    lowered_object_type,
    lower_use,
    marker_type,
    method,
    construct,
    construct_with,
    no_cast_to,
    number,
    ok_code_value,
    operator,
    operator_id,
    operator_interface,
    or_bool,
    outer,
    push,
    reinterpret,
    return_method,
    self_type,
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
    must_ok,
    unwrap_method,
    xx,
    xx_type,
    deferred,
    deferred_method,
    errors_function,
    fail_if_any,
    eresult_code_value_type,
)

from .glsl_flow import (
    control_instruction,
    declaration_instruction,
    define_flow,
    exit_instruction,
    statement_instruction,
    statement_instruction_writes,
    instructions_lowered_type,
    instructions_new,
    instructions_type,
    land_instruction,
)

TARGET = "glsl"

KINDS = ["float", "int", "uint", "bool"]

DECLARATION_KINDS = [
    "internal_function",
    "export_function",
    "in_function",
    "out_function",
    "uniform_block_function",
    "gl_function",
    "uniform_function",
]

GL_VARIABLES = [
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


def _function_definition(builder, out, name, argument_type, return_type):
    return target_builder.function_definition(builder, out, TARGET, name, argument_type, return_type)


def _glsl_module_type(builder):
    return object_type(builder, "glsl_module")


def _render_type(builder):
    return builder.record(builder.entry("glsl", string_type(builder)))


def _description_type(builder):
    return builder.record(
        builder.entry("kind", string_type(builder)),
        builder.entry("n", int_type(builder)),
        builder.entry("mat", bool_type(builder)),
    )


def _glsl_value_new(builder, type_, expression):
    return construct(
        builder,
        "glsl_value",
        builder.entry("type", type_),
        builder.entry("expr", expression),
        builder.entry("temp", builder.boolean(False)),
    )


def _glsl_value_temporary(builder, type_, name):
    """A value held in a fresh variable of its own, which a binding reuses by name instead of copying."""
    return construct(
        builder,
        "glsl_value",
        builder.entry("type", type_),
        builder.entry("expr", name),
        builder.entry("temp", builder.boolean(True)),
    )


def _glsl_value_expression(builder, code_value):
    return builder.call_method(
        reinterpret(builder, code_value_value(builder, code_value), "glsl_value"), "expr", builder.tuple()
    )


def _append_code(builder, out, code):
    return host_call_record(builder, "host_append", builder.entry("out", out), builder.entry("code", code))


def _code_of(builder, instructions):
    return host_call(builder, "host_code", instructions)


def _fresh(builder, module_):
    return builder.call_method(module_, "fresh", builder.tuple())


def _current_module(builder, return_inner=None):
    """The current glsl module (the module function `glsl_module_current`), its errors leaving the body as an eresult
    of `return_inner` (a code value by default)."""
    return target_builder.target_module_current(
        builder, "glsl", builder.module_builder.types_code_value() if return_inner is None else return_inner
    )


def _operand(builder, xx_, loc_, type_, code_value):
    return host_call_record(
        builder,
        "host_operand",
        builder.entry("xx", xx_),
        builder.entry("loc", loc_),
        builder.entry("type", type_),
        builder.entry("cv", code_value),
    )


def _operand_eresult(builder, type_, code_value):
    return as_eresult(
        builder, _operand(builder, xx(builder), loc(builder), type_, code_value), code_value_type(builder)
    )


def _operand_unwrapped(builder, type_, code_value):
    return unwrap_code_value_method(builder, _operand_eresult(builder, type_, code_value))


def _is_glsl(builder, xx_, code_value):
    return host_call_record(builder, "host_is_glsl", builder.entry("xx", xx_), builder.entry("cv", code_value))


def _ir_of(builder, module_, type_):
    """The glsl spelling of the type `type_` in the module `module_` (glsl_module.ir: a struct is declared on first
    use)."""
    return builder.call_method(module_, "ir", type_)


def _description_of(builder, xx_, type_):
    return host_call_record(builder, "host_description", builder.entry("xx", xx_), builder.entry("type", type_))


def _type_of(builder, description):
    return host_call(builder, "host_type_of", description)


def _scalar_type(builder, kind):
    """`kind`: expr or plain string."""
    if isinstance(kind, str):
        kind = builder.string(kind)
    return construct(builder, "type_scalar", builder.entry("kind", kind))


def _vector_type(builder, kind, count):
    return construct(builder, "type_vector", builder.entry("kind", kind), builder.entry("n", count))


def _host_operator(builder, host_function, operator_text, *operands):
    """An operator's body: the host function `host_function` over the module, the operation `operator_text` and the
    `operands`."""
    return target_builder.host_operator_code_value(
        builder,
        host_function,
        _current_module(builder),
        builder.entry("operator", builder.string(operator_text)),
        *operands,
    )


def _unary(builder, operator_text):
    return _host_operator(
        builder,
        "host_unary_operator",
        operator_text,
        builder.entry("type", outer(builder)),
        builder.entry("operand", argument(builder, "base")),
    )


def _constant_string(builder, code_value):
    return host_call_record(
        builder, "host_constant_string", builder.entry("xx", xx(builder)), builder.entry("cv", code_value)
    )


def _elements(builder, code_value):
    return host_call_record(
        builder,
        "host_elements",
        builder.entry("xx", xx(builder)),
        builder.entry("loc", loc(builder)),
        builder.entry("cv", code_value),
    )


def _elements_unwrapped(builder, code_value):
    return unwrap_method(
        builder,
        as_eresult(
            builder, _elements(builder, code_value), builder.list_type(builder.module_builder.types_code_value())
        ),
        code_value_type(builder),
    )


def _define_arithmetic(builder, out):
    function_implementation(
        builder,
        out,
        "host_arithmetic",
        body(
            builder,
            builder.let("out", instructions_new(builder)),
            builder.let("left_description", _description_of(builder, xx(builder), argument(builder, "self"))),
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "right"))),
                fail_error(builder, loc(builder), "operand has no value"),
            ),
            builder.let("right_value_type", code_value_value_type(builder, argument(builder, "right"))),
            builder.let(
                "right_type",
                builder.if_else(
                    has_aspect(builder, xx(builder), builder.use("right_value_type"), "aspect_glsl_type"),
                    builder.if_else(
                        has_aspect(builder, xx(builder), builder.use("right_value_type"), "aspect_global_type"),
                        aspect_call(
                            builder, xx(builder), builder.use("right_value_type"), "aspect_global_type", "base"
                        ),
                        builder.use("right_value_type"),
                    ),
                    builder.module_builder.as_(
                        _scalar_type(builder, builder.field(builder.use("left_description"), "kind")),
                        eval_type(builder),
                    ),
                ),
            ),
            *deferred(
                builder,
                (
                    "left_value",
                    _operand(builder, xx(builder), loc(builder), argument(builder, "self"), argument(builder, "left")),
                    code_value_type(builder),
                ),
                (
                    "right_value",
                    _operand(builder, xx(builder), loc(builder), builder.use("right_type"), argument(builder, "right")),
                    code_value_type(builder),
                ),
            ),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("left_value"))),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("right_value"))),
            builder.let("right_description", _description_of(builder, xx(builder), builder.use("right_type"))),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.field(builder.use("left_description"), "kind"),
                        builder.field(builder.use("right_description"), "kind"),
                    )
                ),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("glsl: operands of "),
                        argument(builder, "operator"),
                        builder.string(" have different component types: "),
                        type_description(builder, argument(builder, "self")),
                        builder.string(" and "),
                        type_description(builder, builder.use("right_type")),
                    ),
                ),
            ),
            builder.let("left_count", builder.field(builder.use("left_description"), "n")),
            builder.let("right_count", builder.field(builder.use("right_description"), "n")),
            builder.let("left_matrix", builder.field(builder.use("left_description"), "mat")),
            builder.let("right_matrix", builder.field(builder.use("right_description"), "mat")),
            builder.let("result_type_cell", builder.record(builder.entry("value", builder.option_type_lowered_none()))),
            builder.if_only(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), argument(builder, "self"), builder.use("right_type")),
                    or_bool(
                        builder,
                        builder.equal(builder.use("right_count"), number(builder, 1)),
                        and_bool(
                            builder,
                            builder.equal(argument(builder, "operator"), builder.string("*")),
                            and_bool(
                                builder,
                                builder.equal(builder.use("left_count"), builder.use("right_count")),
                                and_bool(
                                    builder, builder.use("left_matrix"), builder.not_(builder.use("right_matrix"))
                                ),
                            ),
                        ),
                    ),
                ),
                builder.module_builder.set(
                    builder.field(builder.use("result_type_cell"), "value"),
                    builder.option_type_lowered_some(argument(builder, "self")),
                ),
            ),
            builder.if_only(
                and_bool(
                    builder,
                    builder.not_(builder.field(builder.use("result_type_cell"), "value", "is_some")),
                    or_bool(
                        builder,
                        builder.equal(builder.use("left_count"), number(builder, 1)),
                        and_bool(
                            builder,
                            builder.equal(argument(builder, "operator"), builder.string("*")),
                            and_bool(
                                builder,
                                builder.equal(builder.use("left_count"), builder.use("right_count")),
                                and_bool(
                                    builder, builder.use("right_matrix"), builder.not_(builder.use("left_matrix"))
                                ),
                            ),
                        ),
                    ),
                ),
                builder.module_builder.set(
                    builder.field(builder.use("result_type_cell"), "value"),
                    builder.option_type_lowered_some(builder.use("right_type")),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("result_type_cell"), "value", "is_some")),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("glsl: cannot apply "),
                        argument(builder, "operator"),
                        builder.string(" to "),
                        type_description(builder, argument(builder, "self")),
                        builder.string(" and "),
                        type_description(builder, builder.use("right_type")),
                    ),
                ),
            ),
            builder.let("result_type", builder.field(builder.use("result_type_cell"), "value", "value")),
            builder.return_(
                host_call_record(
                    builder,
                    "host_statement",
                    builder.entry("module", argument(builder, "module")),
                    builder.entry("out", builder.use("out")),
                    builder.entry("type", builder.use("result_type")),
                    builder.entry(
                        "expr",
                        builder.concatenate(
                            _glsl_value_expression(builder, builder.use("left_value")),
                            builder.string(" "),
                            argument(builder, "operator"),
                            builder.string(" "),
                            _glsl_value_expression(builder, builder.use("right_value")),
                        ),
                    ),
                )
            ),
        ),
    )
    # `and`/`or` of bools: the right operand's code runs only when the left one doesn't decide.
    function_implementation(
        builder,
        out,
        "host_logic",
        body(
            builder,
            builder.let("out", instructions_new(builder)),
            *deferred(
                builder,
                (
                    "left_value",
                    _operand(builder, xx(builder), loc(builder), argument(builder, "self"), argument(builder, "left")),
                    code_value_type(builder),
                ),
                (
                    "right_value",
                    _operand(builder, xx(builder), loc(builder), argument(builder, "self"), argument(builder, "right")),
                    code_value_type(builder),
                ),
            ),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("left_value"))),
            builder.if_only(
                builder.not_(is_target_code(builder, code_value_code(builder, builder.use("right_value")))),
                return_method(
                    builder,
                    host_call_record(
                        builder,
                        "host_statement",
                        builder.entry("module", argument(builder, "module")),
                        builder.entry("out", builder.use("out")),
                        builder.entry("type", argument(builder, "self")),
                        builder.entry(
                            "expr",
                            builder.concatenate(
                                _glsl_value_expression(builder, builder.use("left_value")),
                                builder.string(" "),
                                argument(builder, "operator"),
                                builder.string(" "),
                                _glsl_value_expression(builder, builder.use("right_value")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("result", _fresh(builder, argument(builder, "module"))),
            push(
                builder,
                builder.use("out"),
                declaration_instruction(
                    builder,
                    builder.string_constant("bool"),
                    builder.use("result"),
                    _glsl_value_expression(builder, builder.use("left_value")),
                ),
            ),
            push(
                builder,
                builder.use("out"),
                control_instruction(
                    builder,
                    "if",
                    builder.concatenate(
                        builder.string("if ("),
                        builder.if_else(
                            builder.equal(argument(builder, "operator"), builder.string("&&")),
                            builder.string_constant(""),
                            builder.string_constant("!"),
                        ),
                        builder.use("result"),
                        builder.string(") {"),
                    ),
                ),
            ),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("right_value"))),
            push(
                builder,
                builder.use("out"),
                statement_instruction_writes(
                    builder,
                    builder.concatenate(
                        builder.use("result"),
                        builder.string(" = "),
                        _glsl_value_expression(builder, builder.use("right_value")),
                        builder.string(";"),
                    ),
                    builder.list_new(string_type(builder), builder.use("result")),
                ),
            ),
            push(builder, builder.use("out"), control_instruction(builder, "close", "}")),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _glsl_value_temporary(builder, argument(builder, "self"), builder.use("result")),
                )
            ),
        ),
    )
    # The logical shift of an int: through uint, whose `>>` shifts zeros in.
    function_implementation(
        builder,
        out,
        "host_unsigned_shift_right",
        body(
            builder,
            builder.let("out", instructions_new(builder)),
            *deferred(
                builder,
                (
                    "left_value",
                    _operand(builder, xx(builder), loc(builder), argument(builder, "self"), argument(builder, "left")),
                    code_value_type(builder),
                ),
                (
                    "right_value",
                    _operand(builder, xx(builder), loc(builder), argument(builder, "self"), argument(builder, "right")),
                    code_value_type(builder),
                ),
            ),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("left_value"))),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("right_value"))),
            builder.return_(
                host_call_record(
                    builder,
                    "host_statement",
                    builder.entry("module", argument(builder, "module")),
                    builder.entry("out", builder.use("out")),
                    builder.entry("type", argument(builder, "self")),
                    builder.entry(
                        "expr",
                        builder.concatenate(
                            builder.string("int(uint("),
                            _glsl_value_expression(builder, builder.use("left_value")),
                            builder.string(") >> "),
                            _glsl_value_expression(builder, builder.use("right_value")),
                            builder.string(")"),
                        ),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_compare",
        body(
            builder,
            builder.let("out", instructions_new(builder)),
            *deferred(
                builder,
                (
                    "left_value",
                    _operand(builder, xx(builder), loc(builder), argument(builder, "self"), argument(builder, "left")),
                    code_value_type(builder),
                ),
                (
                    "right_value",
                    _operand(builder, xx(builder), loc(builder), argument(builder, "self"), argument(builder, "right")),
                    code_value_type(builder),
                ),
            ),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("left_value"))),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("right_value"))),
            builder.return_(
                host_call_record(
                    builder,
                    "host_statement",
                    builder.entry("module", argument(builder, "module")),
                    builder.entry("out", builder.use("out")),
                    builder.entry(
                        "type", builder.module_builder.as_(_scalar_type(builder, "bool"), eval_type(builder))
                    ),
                    builder.entry(
                        "expr",
                        builder.concatenate(
                            _glsl_value_expression(builder, builder.use("left_value")),
                            builder.string(" "),
                            argument(builder, "operator"),
                            builder.string(" "),
                            _glsl_value_expression(builder, builder.use("right_value")),
                        ),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_unary_operator",
        body(
            builder,
            builder.let("out", instructions_new(builder)),
            builder.let(
                "operand_value",
                _operand(builder, xx(builder), loc(builder), argument(builder, "type"), argument(builder, "operand")),
            ),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("operand_value"))),
            builder.return_(
                host_call_record(
                    builder,
                    "host_statement",
                    builder.entry("module", argument(builder, "module")),
                    builder.entry("out", builder.use("out")),
                    builder.entry("type", argument(builder, "type")),
                    builder.entry(
                        "expr",
                        builder.concatenate(
                            argument(builder, "operator"), _glsl_value_expression(builder, builder.use("operand_value"))
                        ),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_construct",
        body(
            builder,
            builder.let("module", argument(builder, "module")),
            builder.let("type_description", _description_of(builder, xx(builder), argument(builder, "type"))),
            builder.let("elements", _elements(builder, argument(builder, "argument"))),
            builder.let("out", instructions_new(builder)),
            # the tuple's own code first (a literal's parts arrive code-free, their code hoisted into the literal's)
            _append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "argument"))),
            builder.let("expressions", builder.list_new(string_type(builder))),
            builder.let(
                "state",
                builder.record(
                    builder.entry("count", builder.int_of(0)),
                    builder.entry("components", builder.int_of(0)),
                    builder.entry("has_matrix", builder.int_of(0)),
                ),
            ),
            builder.let("__error_collector", builder.call(errors_function(builder, "collector"), builder.tuple())),
            builder.let("__converted_results", builder.map_new(string_type(builder), eresult_code_value_type(builder))),
            builder.let("__converted_types", builder.map_new(string_type(builder), eval_type(builder))),
            builder.let("convert_index", builder.record(builder.entry("value", builder.int_of(0)))),
            # Every argument checked and converted first; its errors, and the others', thrown together.
            builder.foreach(
                builder.use("elements"),
                "element",
                builder.sequence(
                    builder.if_else(
                        builder.not_(code_value_has_value(builder, builder.use("element"))),
                        builder.call(
                            errors_function(builder, "add"),
                            builder.tuple(
                                builder.use("__error_collector"),
                                error_code_value(builder, loc(builder), "argument has no value"),
                            ),
                        ),
                        builder.sequence(
                            builder.let("element_value_type", code_value_value_type(builder, builder.use("element"))),
                            builder.let(
                                "element_type",
                                builder.if_else(
                                    has_aspect(
                                        builder, xx(builder), builder.use("element_value_type"), "aspect_glsl_type"
                                    ),
                                    builder.if_else(
                                        has_aspect(
                                            builder,
                                            xx(builder),
                                            builder.use("element_value_type"),
                                            "aspect_global_type",
                                        ),
                                        aspect_call(
                                            builder,
                                            xx(builder),
                                            builder.use("element_value_type"),
                                            "aspect_global_type",
                                            "base",
                                        ),
                                        builder.use("element_value_type"),
                                    ),
                                    builder.module_builder.as_(
                                        _scalar_type(builder, builder.field(builder.use("type_description"), "kind")),
                                        eval_type(builder),
                                    ),
                                ),
                            ),
                            builder.let(
                                "converted",
                                as_eresult(
                                    builder,
                                    _operand(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        builder.use("element_type"),
                                        builder.use("element"),
                                    ),
                                    code_value_type(builder),
                                ),
                            ),
                            builder.call(
                                errors_function(builder, "add"),
                                builder.tuple(builder.use("__error_collector"), builder.use("converted")),
                            ),
                            builder.let(
                                "element_description",
                                _description_of(builder, xx(builder), builder.use("element_type")),
                            ),
                            builder.if_only(
                                builder.not_(
                                    builder.equal(
                                        builder.field(builder.use("element_description"), "kind"),
                                        builder.field(builder.use("type_description"), "kind"),
                                    )
                                ),
                                builder.call(
                                    errors_function(builder, "add"),
                                    builder.tuple(
                                        builder.use("__error_collector"),
                                        error_code_value(
                                            builder,
                                            loc(builder),
                                            builder.concatenate(
                                                builder.string("glsl: "),
                                                type_description(builder, argument(builder, "type")),
                                                builder.string(" constructs from "),
                                                builder.field(builder.use("type_description"), "kind"),
                                                builder.string(" components, not "),
                                                type_description(builder, builder.use("element_type")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            builder.call_method(
                                builder.use("__converted_results"),
                                "put",
                                builder.tuple(
                                    to_string(builder, builder.field(builder.use("convert_index"), "value")),
                                    builder.use("converted"),
                                ),
                            ),
                            builder.call_method(
                                builder.use("__converted_types"),
                                "put",
                                builder.tuple(
                                    to_string(builder, builder.field(builder.use("convert_index"), "value")),
                                    builder.use("element_type"),
                                ),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("convert_index"), "value")),
                ),
            ),
            fail_if_any(builder, builder.use("__error_collector")),
            builder.let("gather_index", builder.record(builder.entry("value", builder.int_of(0)))),
            builder.foreach(
                builder.use("elements"),
                "_",
                builder.sequence(
                    builder.let("index_key", to_string(builder, builder.field(builder.use("gather_index"), "value"))),
                    builder.let(
                        "element_value",
                        must_ok(
                            builder,
                            builder.call_method(builder.use("__converted_results"), "get", builder.use("index_key")),
                        ),
                    ),
                    builder.let(
                        "element_type",
                        builder.call_method(builder.use("__converted_types"), "get", builder.use("index_key")),
                    ),
                    builder.let(
                        "element_description", _description_of(builder, xx(builder), builder.use("element_type"))
                    ),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("element_value"))),
                    push(
                        builder,
                        builder.use("expressions"),
                        _glsl_value_expression(builder, builder.use("element_value")),
                    ),
                    builder.if_only(
                        builder.field(builder.use("element_description"), "mat"),
                        builder.module_builder.set(
                            builder.field(builder.use("state"), "has_matrix"), builder.int_of(1)
                        ),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("state"), "components"),
                        builder.module_builder.operator_add(
                            builder.field(builder.use("state"), "components"),
                            host_call_record(
                                builder,
                                "host_components",
                                builder.entry("xx", xx(builder)),
                                builder.entry("type", builder.use("element_type")),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("state"), "count")),
                    builder.increment(builder.field(builder.use("gather_index"), "value")),
                ),
            ),
            builder.let(
                "want",
                host_call_record(
                    builder,
                    "host_components",
                    builder.entry("xx", xx(builder)),
                    builder.entry("type", argument(builder, "type")),
                ),
            ),
            builder.let("count", builder.field(builder.use("state"), "count")),
            builder.let("components", builder.field(builder.use("state"), "components")),
            builder.let(
                "ok",
                builder.if_else(
                    builder.equal(builder.use("count"), number(builder, 1)),
                    or_bool(
                        builder,
                        builder.equal(builder.use("components"), number(builder, 1)),
                        or_bool(
                            builder,
                            builder.module_builder.operator_ge(builder.use("components"), builder.use("want")),
                            builder.equal(builder.field(builder.use("state"), "has_matrix"), number(builder, 1)),
                        ),
                    ),
                    and_bool(
                        builder,
                        builder.equal(builder.use("components"), builder.use("want")),
                        builder.equal(builder.field(builder.use("state"), "has_matrix"), number(builder, 0)),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.use("ok")),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("glsl: "),
                        type_description(builder, argument(builder, "type")),
                        builder.string(" constructor needs "),
                        to_string(builder, builder.use("want")),
                        builder.string(" components but got "),
                        to_string(builder, builder.use("components")),
                    ),
                ),
            ),
            builder.return_(
                host_call_record(
                    builder,
                    "host_statement",
                    builder.entry("module", builder.use("module")),
                    builder.entry("out", builder.use("out")),
                    builder.entry("type", argument(builder, "type")),
                    builder.entry(
                        "expr",
                        builder.concatenate(
                            _ir_of(builder, builder.use("module"), argument(builder, "type")),
                            builder.string("("),
                            builder.join(builder.use("expressions"), ", "),
                            builder.string(")"),
                        ),
                    ),
                )
            ),
        ),
    )


def _bind_implementation(builder, out, object_name):
    bind_fresh_implementation(
        builder,
        out,
        object_name,
        lambda bind_result_type: unwrap_method(
            builder,
            as_eresult(
                builder,
                _operand(builder, xx(builder), loc(builder), outer(builder), argument(builder, "cv")),
                code_value_type(builder),
            ),
            bind_result_type,
        ),
        instructions_new,
        _append_code,
        _code_of,
        lambda value: reinterpret(builder, code_value_value(builder, value), "glsl_value"),
        lambda bind_result_type: _fresh(builder, _current_module(builder, bind_result_type)),
        lambda name, value, value_object: declaration_instruction(
            builder,
            _ir_of(builder, _current_module(builder, builder.module_builder.types_bind_result()), outer(builder)),
            name,
            _glsl_value_expression(builder, value),
        ),
        lambda name: construct(
            builder, "glsl_binding", builder.entry("type", outer(builder)), builder.entry("name", name)
        ),
    )


def _binary_operator(builder, host_function, operator_text):
    """A binary operator's body: the host function `host_function` (`host_arithmetic`, `host_compare`) over the
    operands, with `operator_text`."""
    return _host_operator(
        builder,
        host_function,
        operator_text,
        builder.entry("self", outer(builder)),
        builder.entry("left", argument(builder, "base")),
        builder.entry("right", argument(builder, "reference")),
    )


def _assign(builder, target, value):
    """`target = value;`, assigning the variables `target` names (its identifiers but members)."""
    return statement_instruction_writes(
        builder,
        builder.concatenate(
            _glsl_value_expression(builder, target),
            builder.string(" = "),
            _glsl_value_expression(builder, value),
            builder.string(";"),
        ),
        host_call(builder, "host_flow_identifiers", _glsl_value_expression(builder, target)),
    )


def _set_implementation(builder, out, object_name):
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_set(),
            builder.entry(
                "set",
                body(
                    builder,
                    *deferred_method(
                        builder,
                        code_value_type(builder),
                        ("target_operand", _operand_eresult(builder, outer(builder), argument(builder, "target"))),
                        ("value_operand", _operand_eresult(builder, outer(builder), argument(builder, "value"))),
                    ),
                    builder.let("out", instructions_new(builder)),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("target_operand"))),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("value_operand"))),
                    push(
                        builder,
                        builder.use("out"),
                        _assign(builder, builder.use("target_operand"), builder.use("value_operand")),
                    ),
                    builder.return_(
                        ok_code_value(builder, code_value_no_value(builder, _code_of(builder, builder.use("out"))))
                    ),
                ),
            ),
        )
    )


def _construct(builder, code_value):
    """Constructs a value of the type (`outer`) from `code_value`: a glsl value, a constant or a tuple of them."""
    return target_builder.host_operator_code_value(
        builder,
        "host_construct",
        _current_module(builder),
        builder.entry("type", outer(builder)),
        builder.entry("argument", code_value),
    )


def _constructible(builder, from_type):
    """Whether `from_type` values construct values of this type: glsl values, constants and tuples."""
    return or_bool(
        builder,
        is_const(builder, xx(builder), from_type),
        or_bool(
            builder,
            has_aspect(builder, xx(builder), from_type, "aspect_glsl_type"),
            builder.field(target_builder.tuple_types(builder, xx(builder), from_type), "is_some"),
        ),
    )


def _construct_casts(builder):
    """can_cast_from / cast_from of a vector or matrix type: a cast constructs the value."""
    return [
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                    _constructible(builder, source_type(builder)),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.return_(_construct(builder, argument(builder, "cv"))),
        ),
    ]


def _conversion_methods(builder, out):
    """The lossy conversions as methods on scalar values: `wrap(T)` between the integer kinds, `trunc(T)` from float
    to an integer kind, `to_float(float)` from any numeric kind; each a GLSL constructor call. One bound method type
    each (`conversion_wrap`, `conversion_trunc`, `conversion_to_float`).
    """
    target_type = builder.use("target_type")

    def kind_in(kind, *kinds):
        condition = builder.equal(kind, builder.string(kinds[0]))
        for other in kinds[1:]:
            condition = or_bool(builder, condition, builder.equal(kind, builder.string(other)))
        return condition

    def conversion(operation, converts):
        """The bound method type `conversion_<operation>`: its call takes the scalar target type `target_type`;
        `converts(receiver_kind, target_kind)` is whether the operation converts the receiver kind
        `receiver_kind` to the target kind `target_kind`."""
        object_name = "conversion_" + operation
        target_builder.method_type(builder, out, object_name, "glsl conversion " + operation)
        out.append(
            builder.implement_interface(
                builder.use(object_name),
                aspect_interface(builder, "function"),
                builder.entry(
                    "call",
                    body(
                        builder,
                        *target_builder.const_type_argument(
                            builder, "glsl conversion", argument(builder, "argument"), "target_type"
                        ),
                        builder.let(
                            "receiver",
                            code_value_of(
                                builder,
                                code_value_code(builder, argument(builder, "function")),
                                code_value_value(builder, target_builder.receiver_of(builder)),
                            ),
                        ),
                        builder.let("receiver_value_type", code_value_value_type(builder, builder.use("receiver"))),
                        builder.let(
                            "receiver_type",
                            builder.if_else(
                                has_aspect(
                                    builder, xx(builder), builder.use("receiver_value_type"), "aspect_global_type"
                                ),
                                aspect_call(
                                    builder,
                                    xx(builder),
                                    builder.use("receiver_value_type"),
                                    "aspect_global_type",
                                    "base",
                                ),
                                builder.use("receiver_value_type"),
                            ),
                        ),
                        builder.if_only(
                            builder.not_(has_aspect(builder, xx(builder), target_type, "aspect_scalar")),
                            return_method(
                                builder,
                                error_code_value(
                                    builder,
                                    loc(builder),
                                    builder.concatenate(
                                        builder.string("glsl: " + operation + " converts to a scalar type, not "),
                                        type_description(builder, target_type),
                                    ),
                                ),
                            ),
                        ),
                        builder.let(
                            "receiver_kind",
                            aspect_call(builder, xx(builder), builder.use("receiver_type"), "aspect_scalar", "kind"),
                        ),
                        builder.let(
                            "target_kind", aspect_call(builder, xx(builder), target_type, "aspect_scalar", "kind")
                        ),
                        builder.if_only(
                            builder.not_(converts(builder.use("receiver_kind"), builder.use("target_kind"))),
                            return_method(
                                builder,
                                error_code_value(
                                    builder,
                                    loc(builder),
                                    builder.concatenate(
                                        builder.string("glsl: no conversion " + operation + " from "),
                                        builder.use("receiver_kind"),
                                        builder.string(" to "),
                                        builder.use("target_kind"),
                                    ),
                                ),
                            ),
                        ),
                        builder.let(
                            "operand",
                            _operand_unwrapped(builder, builder.use("receiver_type"), builder.use("receiver")),
                        ),
                        builder.if_only(
                            builder.equal(builder.use("receiver_kind"), builder.use("target_kind")),
                            return_method(builder, ok_code_value(builder, builder.use("operand"))),
                        ),
                        builder.let("out", instructions_new(builder)),
                        _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("operand"))),
                        builder.return_(
                            ok_code_value(
                                builder,
                                host_call_record(
                                    builder,
                                    "host_statement",
                                    builder.entry("module", _current_module(builder)),
                                    builder.entry("out", builder.use("out")),
                                    builder.entry("type", target_type),
                                    builder.entry(
                                        "expr",
                                        builder.concatenate(
                                            _ir_of(builder, _current_module(builder), target_type),
                                            builder.string("("),
                                            _glsl_value_expression(builder, builder.use("operand")),
                                            builder.string(")"),
                                        ),
                                    ),
                                ),
                            )
                        ),
                    ),
                ),
                builder.entry("exception_type", builder.option_type_lowered_none()),
            )
        )

    conversion(
        "wrap",
        lambda receiver_kind, target_kind: and_bool(
            builder, kind_in(receiver_kind, "int", "uint"), kind_in(target_kind, "int", "uint")
        ),
    )
    conversion(
        "trunc",
        lambda receiver_kind, target_kind: and_bool(
            builder, builder.equal(receiver_kind, builder.string("float")), kind_in(target_kind, "int", "uint")
        ),
    )
    conversion(
        "to_float",
        lambda receiver_kind, target_kind: and_bool(
            builder, kind_in(receiver_kind, "int", "uint", "float"), builder.equal(target_kind, builder.string("float"))
        ),
    )

    def when(method_name):
        kind = inner_field(builder, "kind")
        if method_name == "wrap":
            return kind_in(kind, "int", "uint")
        if method_name == "trunc":
            return builder.equal(kind, builder.string("float"))
        return kind_in(kind, "int", "uint", "float")

    target_builder.method_fields(
        builder,
        out,
        "type_scalar",
        [
            ("wrap", "conversion_wrap"),
            ("trunc", "conversion_trunc"),
            ("to_float", "conversion_to_float"),
        ],
        when=when,
    )


def _vector_ir(builder, kind, count):
    return builder.concatenate(
        builder.if_else(
            builder.equal(kind, builder.string("float")),
            builder.string_constant(""),
            builder.if_else(
                builder.equal(kind, builder.string("int")),
                builder.string_constant("i"),
                builder.if_else(
                    builder.equal(kind, builder.string("uint")),
                    builder.string_constant("u"),
                    builder.string_constant("b"),
                ),
            ),
        ),
        builder.string("vec"),
        to_string(builder, count),
    )


def _swizzle_statements(builder, fail):
    """Statements binding `swizzle` to the swizzle the field key names (its letters counted in
    `state.length`), else leaving
    by `fail(message)`."""
    return [
        builder.let(
            "swizzle",
            target_builder.key_name(
                builder,
                argument(builder, "key"),
                fail,
                "glsl: a swizzle is a string of component letters",
            ),
        ),
        builder.let(
            "letter_sets",
            builder.list_new(
                string_type(builder), builder.string("xyzw"), builder.string("rgba"), builder.string("stpq")
            ),
        ),
        builder.foreach(
            builder.call(builder.module_builder.eval_str_utf8(), builder.use("swizzle")),
            "swizzle_letter",
            builder.sequence(
                builder.increment(builder.field(builder.use("state"), "length")),
                builder.let("found", builder.record(builder.entry("value", builder.int_of(0)))),
                builder.foreach(
                    builder.use("letter_sets"),
                    "letter_set",
                    builder.sequence(
                        builder.let("index", builder.record(builder.entry("value", builder.int_of(0)))),
                        builder.foreach(
                            builder.call(builder.module_builder.eval_str_utf8(), builder.use("letter_set")),
                            "set_letter",
                            builder.sequence(
                                builder.if_only(
                                    and_bool(
                                        builder,
                                        builder.equal(builder.use("set_letter"), builder.use("swizzle_letter")),
                                        builder.module_builder.operator_lt(
                                            builder.field(builder.use("index"), "value"),
                                            inner_field(builder, "n"),
                                        ),
                                    ),
                                    builder.module_builder.set(
                                        builder.field(builder.use("found"), "value"), number(builder, 1)
                                    ),
                                ),
                                builder.increment(builder.field(builder.use("index"), "value")),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.field(builder.use("found"), "value"), number(builder, 0)),
                    builder.module_builder.set(builder.field(builder.use("state"), "invalid"), builder.int_of(1)),
                ),
            ),
        ),
        builder.if_only(
            or_bool(
                builder,
                builder.equal(builder.field(builder.use("state"), "invalid"), number(builder, 1)),
                or_bool(
                    builder,
                    builder.equal(builder.field(builder.use("state"), "length"), number(builder, 0)),
                    builder.module_builder.operator_gt(
                        builder.field(builder.use("state"), "length"), number(builder, 4)
                    ),
                ),
            ),
            fail(
                builder.concatenate(
                    builder.string("glsl: invalid swizzle ."),
                    builder.use("swizzle"),
                    builder.string(" on "),
                    type_description(builder, outer(builder)),
                ),
            ),
        ),
    ]


def _define_types(builder, out):
    number_operators = [["add", "+"], ["sub", "-"], ["mul", "*"], ["div", "/"]]
    integer_operators = [
        ["mod", "%"],
        ["and", "&"],
        ["or", "|"],
        ["xor", "^"],
        ["shl", "<<"],
        ["shr", ">>"],
    ]
    compare_operators = [["lt", "<"], ["le", "<="], ["gt", ">"], ["ge", ">="]]
    equality_operators = [["eq", "=="], ["ne", "!="]]
    boolean_operators = [["and", "&&"], ["or", "||"]]

    ids = []
    ids.append(lower_use(builder, "aspect_glsl_type_id"))
    ids.append(lower_use(builder, "aspect_scalar_id"))
    for operation in number_operators:
        ids.append(operator_id(builder, operation[0]))
    for operation in integer_operators:
        ids.append(operator_id(builder, operation[0]))
    for operation in compare_operators:
        ids.append(operator_id(builder, operation[0]))
    for operation in equality_operators:
        ids.append(operator_id(builder, operation[0]))
    ids.append(operator_id(builder, "ushr"))
    ids.append(operator_id(builder, "neg"))
    ids.append(operator_id(builder, "bit_not"))
    ids.append(aspect_id(builder, "bind"))
    ids.append(aspect_id(builder, "set"))
    ids.append(aspect_id(builder, "field"))
    self_type(
        builder,
        out,
        "type_scalar",
        inner_field(builder, "kind"),
        builder.aspect_dispatch(*ids),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                    builder.if_else(
                        builder.equal(inner_field(builder, "kind"), builder.string("bool")),
                        has_aspect_type(
                            builder, xx(builder), source_type(builder), builder.eval_builtin("aspect_bool_const")
                        ),
                        is_const(builder, xx(builder), source_type(builder)),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.let("from_type", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("from_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.sequence(
                builder.if_only(
                    builder.equal(inner_field(builder, "kind"), builder.string("bool")),
                    builder.sequence(
                        builder.if_only(
                            builder.not_(
                                has_aspect_type(
                                    builder,
                                    xx(builder),
                                    builder.use("from_type"),
                                    builder.eval_builtin("aspect_bool_const"),
                                )
                            ),
                            return_method(builder, error_code_value(builder, loc(builder), "glsl: expected a boolean")),
                        ),
                        return_method(
                            builder,
                            ok_code_value(
                                builder,
                                code_value_of(
                                    builder,
                                    code_value_code(builder, argument(builder, "cv")),
                                    _glsl_value_new(
                                        builder,
                                        outer(builder),
                                        builder.if_else(
                                            interface_call(
                                                builder,
                                                builder.eval_builtin("aspect_bool_const"),
                                                "get",
                                                aspect_of_type(
                                                    builder,
                                                    xx(builder),
                                                    builder.use("from_type"),
                                                    builder.eval_builtin("aspect_bool_const"),
                                                ),
                                                code_value_value(builder, argument(builder, "cv")),
                                            ),
                                            builder.string_constant("true"),
                                            builder.string_constant("false"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.not_(is_const(builder, xx(builder), builder.use("from_type"))),
                    return_method(
                        builder,
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("glsl: no cast from "),
                                type_description(builder, builder.use("from_type")),
                                builder.string(" to "),
                                inner_field(builder, "kind"),
                                builder.string(": use wrap, trunc or to_float"),
                            ),
                        ),
                    ),
                ),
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
                builder.if_only(
                    builder.equal(inner_field(builder, "kind"), builder.string("float")),
                    return_method(
                        builder,
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                code_value_code(builder, argument(builder, "cv")),
                                _glsl_value_new(
                                    builder,
                                    outer(builder),
                                    host_call(builder, "host_float_literal", builder.use("double_value")),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.let(
                    "long_value",
                    builder.call_method(builder.use("double_value"), "trunc", builder.module_builder.types_long()),
                ),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            builder.call_method(builder.use("long_value"), "to_float", builder.types_double()),
                            builder.use("double_value"),
                        )
                    ),
                    return_method(
                        builder, error_code_value(builder, loc(builder), "glsl: integer literal is not integral")
                    ),
                ),
                builder.if_only(
                    and_bool(
                        builder,
                        builder.equal(inner_field(builder, "kind"), builder.string("uint")),
                        builder.module_builder.operator_lt(builder.use("double_value"), number(builder, 0)),
                    ),
                    return_method(builder, error_code_value(builder, loc(builder), "glsl: uint literal is negative")),
                ),
                builder.if_only(
                    or_bool(
                        builder,
                        and_bool(
                            builder,
                            builder.equal(inner_field(builder, "kind"), builder.string("uint")),
                            builder.module_builder.operator_gt(builder.use("double_value"), number(builder, 2**32 - 1)),
                        ),
                        and_bool(
                            builder,
                            builder.equal(inner_field(builder, "kind"), builder.string("int")),
                            or_bool(
                                builder,
                                builder.module_builder.operator_lt(
                                    builder.use("double_value"), number(builder, -(2**31))
                                ),
                                builder.module_builder.operator_gt(
                                    builder.use("double_value"), number(builder, 2**31 - 1)
                                ),
                            ),
                        ),
                    ),
                    return_method(
                        builder,
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("glsl: literal is out of the range of "),
                                inner_field(builder, "kind"),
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
                            code_value_code(builder, argument(builder, "cv")),
                            _glsl_value_new(
                                builder,
                                outer(builder),
                                builder.concatenate(
                                    to_string(builder, builder.use("long_value")),
                                    builder.if_else(
                                        builder.equal(inner_field(builder, "kind"), builder.string("uint")),
                                        builder.string_constant("u"),
                                        builder.string_constant(""),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_scalar"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_scalar", "kind"),
                        inner_field(builder, "kind"),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("type_scalar"),
            object_type(builder, "aspect_glsl_type"),
            builder.entry("ir", inner_field(builder, "kind")),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("type_scalar"),
            object_type(builder, "aspect_scalar"),
            builder.entry("kind", inner_field(builder, "kind")),
        )
    )
    for operation in number_operators:
        operator(
            builder,
            out,
            "type_scalar",
            operation[0],
            builder.if_else(
                builder.equal(inner_field(builder, "kind"), builder.string("bool")),
                error_code_value(builder, loc(builder), "glsl: arithmetic on bool"),
                _binary_operator(builder, "host_arithmetic", operation[1]),
            ),
        )
    for operation in integer_operators:
        text = operation[1]
        on_bool = error_code_value(builder, loc(builder), "glsl: " + text + " on bool")
        for boolean_operation in boolean_operators:
            if boolean_operation[0] == operation[0]:
                on_bool = _binary_operator(builder, "host_logic", boolean_operation[1])
        operator(
            builder,
            out,
            "type_scalar",
            operation[0],
            builder.if_else(
                builder.equal(inner_field(builder, "kind"), builder.string("bool")),
                on_bool,
                builder.if_else(
                    builder.equal(inner_field(builder, "kind"), builder.string("float")),
                    error_code_value(builder, loc(builder), "glsl: " + text + " on float"),
                    _binary_operator(builder, "host_arithmetic", text),
                ),
            ),
        )
    operator(
        builder,
        out,
        "type_scalar",
        "ushr",
        builder.if_else(
            or_bool(
                builder,
                builder.equal(inner_field(builder, "kind"), builder.string("bool")),
                builder.equal(inner_field(builder, "kind"), builder.string("float")),
            ),
            error_code_value(builder, loc(builder), "glsl: logical shift of a non-integer"),
            builder.if_else(
                builder.equal(inner_field(builder, "kind"), builder.string("uint")),
                _binary_operator(builder, "host_arithmetic", ">>"),
                as_eresult(
                    builder,
                    host_call_record(
                        builder,
                        "host_unsigned_shift_right",
                        builder.entry("xx", xx(builder)),
                        builder.entry("loc", loc(builder)),
                        builder.entry("module", _current_module(builder)),
                        builder.entry("self", outer(builder)),
                        builder.entry("left", argument(builder, "base")),
                        builder.entry("right", argument(builder, "reference")),
                    ),
                    code_value_type(builder),
                ),
            ),
        ),
    )
    for operation in compare_operators:
        operator(
            builder,
            out,
            "type_scalar",
            operation[0],
            builder.if_else(
                builder.equal(inner_field(builder, "kind"), builder.string("bool")),
                error_code_value(builder, loc(builder), "glsl: ordering comparison on bool"),
                _binary_operator(builder, "host_compare", operation[1]),
            ),
        )
    for operation in equality_operators:
        operator(builder, out, "type_scalar", operation[0], _binary_operator(builder, "host_compare", operation[1]))
    operator(
        builder,
        out,
        "type_scalar",
        "neg",
        builder.if_else(
            builder.equal(inner_field(builder, "kind"), builder.string("bool")),
            error_code_value(builder, loc(builder), "glsl: negating a bool"),
            _unary(builder, "-"),
        ),
    )
    operator(
        builder,
        out,
        "type_scalar",
        "bit_not",
        builder.if_else(
            builder.equal(inner_field(builder, "kind"), builder.string("bool")),
            _unary(builder, "!"),
            builder.if_else(
                builder.equal(inner_field(builder, "kind"), builder.string("float")),
                error_code_value(builder, loc(builder), "glsl: bitwise not on float"),
                _unary(builder, "~"),
            ),
        ),
    )
    _bind_implementation(builder, out, "type_scalar")
    _set_implementation(builder, out, "type_scalar")

    ids = []
    ids.append(lower_use(builder, "aspect_glsl_type_id"))
    ids.append(lower_use(builder, "aspect_vector_id"))
    for operation in number_operators:
        ids.append(operator_id(builder, operation[0]))
    for operation in integer_operators:
        ids.append(operator_id(builder, operation[0]))
    for operation in equality_operators:
        ids.append(operator_id(builder, operation[0]))
    ids.append(operator_id(builder, "neg"))
    ids.append(operator_id(builder, "bit_not"))
    ids.append(aspect_id(builder, "bind"))
    ids.append(aspect_id(builder, "set"))
    ids.append(aspect_id(builder, "field"))
    self_type(
        builder,
        out,
        "type_vector",
        _vector_ir(builder, inner_field(builder, "kind"), inner_field(builder, "n")),
        builder.aspect_dispatch(*ids),
        *_construct_casts(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_vector"),
                    and_bool(
                        builder,
                        builder.equal(
                            aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_vector", "kind"),
                            inner_field(builder, "kind"),
                        ),
                        builder.equal(
                            aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_vector", "n"),
                            inner_field(builder, "n"),
                        ),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("type_vector"),
            object_type(builder, "aspect_glsl_type"),
            builder.entry("ir", _vector_ir(builder, inner_field(builder, "kind"), inner_field(builder, "n"))),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("type_vector"),
            object_type(builder, "aspect_vector"),
            builder.entry("kind", inner_field(builder, "kind")),
            builder.entry("n", inner_field(builder, "n")),
        )
    )
    for operation in number_operators:
        operator(
            builder,
            out,
            "type_vector",
            operation[0],
            builder.if_else(
                builder.equal(inner_field(builder, "kind"), builder.string("bool")),
                error_code_value(builder, loc(builder), "glsl: arithmetic on bvec"),
                _binary_operator(builder, "host_arithmetic", operation[1]),
            ),
        )
    for operation in integer_operators:
        operator(
            builder,
            out,
            "type_vector",
            operation[0],
            builder.if_else(
                or_bool(
                    builder,
                    builder.equal(inner_field(builder, "kind"), builder.string("bool")),
                    builder.equal(inner_field(builder, "kind"), builder.string("float")),
                ),
                error_code_value(builder, loc(builder), "glsl: " + operation[1] + " on a non-integer vector"),
                _binary_operator(builder, "host_arithmetic", operation[1]),
            ),
        )
    for operation in equality_operators:
        operator(builder, out, "type_vector", operation[0], _binary_operator(builder, "host_compare", operation[1]))
    operator(
        builder,
        out,
        "type_vector",
        "neg",
        builder.if_else(
            builder.equal(inner_field(builder, "kind"), builder.string("bool")),
            error_code_value(builder, loc(builder), "glsl: negating a bvec"),
            _unary(builder, "-"),
        ),
    )
    operator(
        builder,
        out,
        "type_vector",
        "bit_not",
        builder.if_else(
            builder.equal(inner_field(builder, "kind"), builder.string("bool")),
            error_code_value(builder, loc(builder), "glsl: use not() on a bvec"),
            builder.if_else(
                builder.equal(inner_field(builder, "kind"), builder.string("float")),
                error_code_value(builder, loc(builder), "glsl: bitwise not on a float vector"),
                _unary(builder, "~"),
            ),
        ),
    )
    _bind_implementation(builder, out, "type_vector")
    _set_implementation(builder, out, "type_vector")
    out.append(
        builder.implement_interface(
            builder.use("type_vector"),
            aspect_interface(builder, "field"),
            builder.entry(
                "field",
                body(
                    builder,
                    target_builder.gather_let(builder, "__field_collector"),
                    target_builder.part_option(
                        builder,
                        "__field_collector",
                        "vector_value",
                        code_value_type(builder),
                        lambda fail: [
                            builder.let(
                                "vector_value",
                                target_builder.unwrap_or(
                                    builder, _operand_eresult(builder, outer(builder), argument(builder, "value")), fail
                                ),
                            )
                        ],
                    ),
                    builder.let(
                        "state",
                        builder.record(
                            builder.entry("length", builder.int_of(0)), builder.entry("invalid", builder.int_of(0))
                        ),
                    ),
                    target_builder.part_option(
                        builder,
                        "__field_collector",
                        "swizzle",
                        string_type(builder),
                        lambda fail: _swizzle_statements(builder, fail),
                    ),
                    target_builder.fail_gathered(builder, "__field_collector", target_builder.fail_return(builder)),
                    target_builder.part_value(builder, "vector_value"),
                    target_builder.part_value(builder, "swizzle"),
                    builder.let(
                        "result_type",
                        builder.if_else(
                            builder.equal(builder.field(builder.use("state"), "length"), number(builder, 1)),
                            builder.module_builder.as_(
                                _scalar_type(builder, inner_field(builder, "kind")), eval_type(builder)
                            ),
                            builder.module_builder.as_(
                                _vector_type(
                                    builder, inner_field(builder, "kind"), builder.field(builder.use("state"), "length")
                                ),
                                eval_type(builder),
                            ),
                        ),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                code_value_code(builder, builder.use("vector_value")),
                                _glsl_value_new(
                                    builder,
                                    builder.use("result_type"),
                                    builder.concatenate(
                                        _glsl_value_expression(builder, builder.use("vector_value")),
                                        builder.string("."),
                                        builder.use("swizzle"),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )

    ids = []
    ids.append(lower_use(builder, "aspect_glsl_type_id"))
    ids.append(lower_use(builder, "aspect_matrix_id"))
    for operation in number_operators:
        ids.append(operator_id(builder, operation[0]))
    for operation in equality_operators:
        ids.append(operator_id(builder, operation[0]))
    ids.append(operator_id(builder, "neg"))
    ids.append(aspect_id(builder, "bind"))
    ids.append(aspect_id(builder, "set"))
    self_type(
        builder,
        out,
        "type_matrix",
        builder.concatenate(builder.string("mat"), to_string(builder, inner_field(builder, "n"))),
        builder.aspect_dispatch(*ids),
        *_construct_casts(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_matrix"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_matrix", "n"),
                        inner_field(builder, "n"),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("type_matrix"),
            object_type(builder, "aspect_glsl_type"),
            builder.entry(
                "ir", builder.concatenate(builder.string("mat"), to_string(builder, inner_field(builder, "n")))
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("type_matrix"),
            object_type(builder, "aspect_matrix"),
            builder.entry("n", inner_field(builder, "n")),
        )
    )
    for operation in number_operators:
        operator(builder, out, "type_matrix", operation[0], _binary_operator(builder, "host_arithmetic", operation[1]))
    for operation in equality_operators:
        operator(builder, out, "type_matrix", operation[0], _binary_operator(builder, "host_compare", operation[1]))
    operator(builder, out, "type_matrix", "neg", _unary(builder, "-"))
    _bind_implementation(builder, out, "type_matrix")
    _set_implementation(builder, out, "type_matrix")

    self_type(
        builder,
        out,
        "type_void",
        builder.string("void"),
        builder.aspect_dispatch(lower_use(builder, "aspect_glsl_type_id"), lower_use(builder, "aspect_void_id")),
        body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), source_type(builder)))),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_void"))),
    )
    out.append(
        builder.implement_interface(
            builder.use("type_void"),
            object_type(builder, "aspect_glsl_type"),
            builder.entry("ir", builder.string("void")),
        )
    )
    out.append(builder.implement_interface(builder.use("type_void"), object_type(builder, "aspect_void")))

    # `sampler2D`: an opaque handle, declared only as a uniform (`uniform_function`) and passed to `texture`.
    self_type(
        builder,
        out,
        "type_sampler",
        builder.string("sampler2D"),
        builder.aspect_dispatch(lower_use(builder, "aspect_glsl_type_id"), lower_use(builder, "aspect_sampler_id")),
        body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), source_type(builder)))),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_sampler"))),
    )
    out.append(
        builder.implement_interface(
            builder.use("type_sampler"),
            object_type(builder, "aspect_glsl_type"),
            builder.entry("ir", builder.string("sampler2D")),
        )
    )
    out.append(builder.implement_interface(builder.use("type_sampler"), object_type(builder, "aspect_sampler")))


def _member_identifier(builder, keys, key):
    """The glsl name of the struct field `key` (a constkey) among `keys`: `f<index>`, synthesized (a
    field's key is any constkey; its text need not be a glsl identifier)."""
    return builder.module_builder.labeled(
        "__member_identifier",
        builder.sequence(
            builder.let("__member_index", target_builder.member_index(builder, keys, key)),
            builder.if_only(
                builder.equal(builder.use("__member_index"), builder.int_of(-1)),
                builder.module_builder.panic(builder.string("glsl: no such struct field")),
            ),
            builder.module_builder.return_to(
                "__member_identifier",
                builder.concatenate(builder.string("f"), to_string(builder, builder.use("__member_index"))),
            ),
        ),
    )


def _struct_record(builder, out):
    """`type_struct`'s record view: its field types by key, and the fields of a value (code-less reads of its
    members)."""
    keys = inner_field(builder, "keys")
    elements = inner_field(builder, "elements")
    out.append(
        builder.implement_interface(
            builder.use("type_struct"),
            aspect_interface(builder, "record"),
            builder.entry("field_types", target_builder.member_types(builder, keys, elements)),
            builder.entry(
                "take_fields",
                builder.sequence(
                    builder.let(
                        "field_results",
                        builder.map_new(
                            builder.module_builder.types_constkey(), target_builder.eresult_code_value_type(builder)
                        ),
                    ),
                    builder.let("struct_value", reinterpret(builder, argument(builder, "value"), "glsl_value")),
                    target_builder.zip_lists(
                        builder,
                        keys,
                        elements,
                        "field_key",
                        "field_type",
                        eval_type(builder),
                        builder.call_method(
                            builder.use("field_results"),
                            "put",
                            builder.tuple(
                                builder.use("field_key"),
                                builder.eresult_ok(
                                    code_value_type(builder),
                                    code_value_of(
                                        builder,
                                        code_none(builder, loc(builder)),
                                        _glsl_value_new(
                                            builder,
                                            builder.use("field_type"),
                                            builder.concatenate(
                                                builder.call_method(
                                                    builder.use("struct_value"), "expr", builder.tuple()
                                                ),
                                                builder.string("."),
                                                _member_identifier(builder, keys, builder.use("field_key")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(builder.use("field_results")),
                ),
            ),
        )
    )


def _define_struct(builder, out):
    """`struct{name, fields}`: a user struct type, nominal (its identity minted at the declaration), its fields
    in the order given. Its module declares it on first use (glsl_module.ir). A record with exactly its fields converts
    to it, each field converted to its type, as the constructor call `S(a, b)`; `s.f` reads a field (a place, so `set`
    assigns it); a struct value is bound, assigned, passed and returned like a scalar.
    """
    ids = [
        lower_use(builder, "aspect_glsl_type_id"),
        lower_use(builder, "aspect_struct_id"),
        aspect_id(builder, "bind"),
        aspect_id(builder, "set"),
        aspect_id(builder, "field"),
    ]
    self_type(
        builder,
        out,
        "type_struct",
        inner_field(builder, "name"),
        # a struct is its fields by key (its record view)
        builder.aspect_dispatch(*ids, aspect_id(builder, "record")),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                return_method(builder, bool_true(builder)),
            ),
            builder.let(
                "record_aspect",
                aspect_lookup(builder, xx(builder), source_type(builder), aspect_interface(builder, "record")),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("record_aspect"), "is_some")),
                return_method(builder, bool_false(builder)),
            ),
            count_let(builder, "record_count"),
            builder.foreach(
                interface_call_no_argument(
                    builder,
                    aspect_interface(builder, "record"),
                    "field_types",
                    builder.field(builder.use("record_aspect"), "value"),
                ),
                "entry",
                builder.sequence(
                    builder.increment(builder.field(builder.use("record_count"), "value")),
                    builder.if_only(
                        builder.not_(
                            builder.field(
                                target_builder.member_type(
                                    builder,
                                    inner_field(builder, "keys"),
                                    inner_field(builder, "elements"),
                                    builder.field(builder.use("entry"), "key"),
                                ),
                                "is_some",
                            )
                        ),
                        return_method(builder, bool_false(builder)),
                    ),
                ),
            ),
            count_let(builder, "key_count"),
            count_loop(builder, "key_count", inner_field(builder, "keys")),
            builder.return_(
                builder.equal(
                    builder.field(builder.use("record_count"), "value"),
                    builder.field(builder.use("key_count"), "value"),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.let("module", _current_module(builder)),
            builder.let(
                "record_fields",
                target_builder.composite_parts(builder, argument(builder, "cv"), "record"),
            ),
            builder.let("out", instructions_new(builder)),
            _append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
            builder.let("expressions", builder.list_new(string_type(builder))),
            # every field is converted before any failure leaves: the errors of all of them are the cast's
            *target_builder.parts_each(
                builder,
                target_builder.fail_return(builder),
                "struct_field",
                lambda part: target_builder.zip_lists(
                    builder,
                    inner_field(builder, "keys"),
                    inner_field(builder, "elements"),
                    "field_key",
                    "field_type",
                    eval_type(builder),
                    part.block(
                        builder.let(
                            "field_value",
                            target_builder.unwrap_or(
                                builder,
                                _operand_eresult(
                                    builder,
                                    builder.use("field_type"),
                                    target_builder.unwrap_or(
                                        builder,
                                        builder.call_method(
                                            builder.use("record_fields"), "get", builder.use("field_key")
                                        ),
                                        part.fail,
                                    ),
                                ),
                                part.fail,
                            ),
                        ),
                        _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("field_value"))),
                        push(
                            builder,
                            builder.use("expressions"),
                            _glsl_value_expression(builder, builder.use("field_value")),
                        ),
                    ),
                ),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    host_call_record(
                        builder,
                        "host_statement",
                        builder.entry("module", builder.use("module")),
                        builder.entry("out", builder.use("out")),
                        builder.entry("type", outer(builder)),
                        builder.entry(
                            "expr",
                            builder.concatenate(
                                _ir_of(builder, builder.use("module"), outer(builder)),
                                builder.string("("),
                                builder.join(builder.use("expressions"), ", "),
                                builder.string(")"),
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
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_struct", "id"),
                        inner_field(builder, "id"),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("type_struct"),
            object_type(builder, "aspect_glsl_type"),
            builder.entry(
                "ir",
                builder.module_builder.panic(
                    builder.string("glsl: a struct is spelled by its module (glsl_module.ir)")
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("type_struct"),
            object_type(builder, "aspect_struct"),
            builder.entry("id", inner_field(builder, "id")),
            builder.entry("name", inner_field(builder, "name")),
            builder.entry("keys", inner_field(builder, "keys")),
            builder.entry("elements", inner_field(builder, "elements")),
        )
    )
    _bind_implementation(builder, out, "type_struct")
    _set_implementation(builder, out, "type_struct")
    _struct_record(builder, out)
    out.append(
        builder.implement_interface(
            builder.use("type_struct"),
            aspect_interface(builder, "field"),
            builder.entry(
                "field",
                body(
                    builder,
                    builder.let("key", argument(builder, "key")),
                    target_builder.gather_let(builder, "__field_collector"),
                    target_builder.part_option(
                        builder,
                        "__field_collector",
                        "struct_value",
                        code_value_type(builder),
                        lambda fail: [
                            builder.let(
                                "struct_value",
                                target_builder.unwrap_or(
                                    builder, _operand_eresult(builder, outer(builder), argument(builder, "value")), fail
                                ),
                            )
                        ],
                    ),
                    target_builder.part_option(
                        builder,
                        "__field_collector",
                        "field_type",
                        eval_type(builder),
                        lambda fail: [
                            builder.let(
                                "field_type_found",
                                target_builder.member_type(
                                    builder,
                                    inner_field(builder, "keys"),
                                    inner_field(builder, "elements"),
                                    builder.use("key"),
                                ),
                            ),
                            builder.if_only(
                                builder.not_(builder.field(builder.use("field_type_found"), "is_some")),
                                fail(
                                    builder.concatenate(
                                        builder.string("glsl: "),
                                        inner_field(builder, "name"),
                                        builder.string(" has no field "),
                                        target_builder.key_string(builder, builder.use("key")),
                                    )
                                ),
                            ),
                            builder.let("field_type", builder.field(builder.use("field_type_found"), "value")),
                        ],
                    ),
                    target_builder.fail_gathered(builder, "__field_collector", target_builder.fail_return(builder)),
                    target_builder.part_value(builder, "struct_value"),
                    target_builder.part_value(builder, "field_type"),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                code_value_code(builder, builder.use("struct_value")),
                                _glsl_value_new(
                                    builder,
                                    builder.use("field_type"),
                                    builder.concatenate(
                                        _glsl_value_expression(builder, builder.use("struct_value")),
                                        builder.string("."),
                                        _member_identifier(builder, inner_field(builder, "keys"), builder.use("key")),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _define_references(builder, out):
    self_type(
        builder,
        out,
        "type_function",
        builder.string("fn"),
        builder.aspect_dispatch(
            lower_use(builder, "aspect_glsl_type_id"),
            lower_use(builder, "aspect_function_type_id"),
            aspect_id(builder, "function"),
        ),
        body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), source_type(builder)))),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_function_type")),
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
                            "aspect_function_type",
                            "return_type",
                            aspect_of(builder, xx(builder), argument(builder, "other"), "aspect_function_type"),
                        ),
                    )
                ),
                return_method(builder, bool_false(builder)),
            ),
            builder.let("other_parameters", builder.map_new(string_type(builder), eval_type(builder))),
            count_let(builder, "other_count"),
            builder.foreach(
                lowered_interface_call_no_argument(
                    builder,
                    "aspect_function_type",
                    "parameters",
                    aspect_of(builder, xx(builder), argument(builder, "other"), "aspect_function_type"),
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
                "state",
                builder.record(builder.entry("index", builder.int_of(0)), builder.entry("same", builder.int_of(1))),
            ),
            builder.foreach(
                inner_field(builder, "parameters"),
                "parameter",
                builder.sequence(
                    builder.if_only(
                        builder.module_builder.operator_lt(
                            builder.field(builder.use("state"), "index"),
                            builder.field(builder.use("other_count"), "value"),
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
                                        to_string(builder, builder.field(builder.use("state"), "index")),
                                    ),
                                )
                            ),
                            builder.module_builder.set(builder.field(builder.use("state"), "same"), number(builder, 0)),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("state"), "index")),
                ),
            ),
            builder.return_(
                and_bool(
                    builder,
                    builder.equal(
                        builder.field(builder.use("state"), "index"), builder.field(builder.use("other_count"), "value")
                    ),
                    builder.equal(builder.field(builder.use("state"), "same"), number(builder, 1)),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("type_function"),
            object_type(builder, "aspect_glsl_type"),
            builder.entry("ir", builder.module_builder.panic(builder.string("glsl: function type has no name"))),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("type_function"),
            object_type(builder, "aspect_function_type"),
            builder.entry("parameters", inner_field(builder, "parameters")),
            builder.entry("return_type", inner_field(builder, "return_type")),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("type_function"),
            aspect_interface(builder, "function"),
            builder.entry(
                "call",
                body(
                    builder,
                    builder.let("out", instructions_new(builder)),
                    # the callee, the argument count and every argument are converted before any failure
                    # leaves: the errors of all of them are the call's
                    target_builder.gather_let(builder, "__call_collector"),
                    target_builder.part_option(
                        builder,
                        "__call_collector",
                        "callee",
                        code_value_type(builder),
                        lambda fail: [
                            builder.let(
                                "callee",
                                target_builder.unwrap_or(
                                    builder,
                                    _operand_eresult(builder, outer(builder), argument(builder, "function")),
                                    fail,
                                ),
                            ),
                            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("callee"))),
                        ],
                    ),
                    builder.let("expressions", builder.list_new(string_type(builder))),
                    builder.module_builder.labeled(
                        "__call_arguments",
                        builder.sequence(
                            count_let(builder, "parameter_count"),
                            count_loop(builder, "parameter_count", inner_field(builder, "parameters")),
                            # one parameter takes the argument itself (a tuple-viewed value too); more take its
                            # elements
                            builder.let(
                                "elements",
                                builder.if_else(
                                    builder.equal(
                                        builder.field(builder.use("parameter_count"), "value"), number(builder, 1)
                                    ),
                                    builder.list_new(
                                        builder.module_builder.types_code_value(), argument(builder, "argument")
                                    ),
                                    target_builder.unwrap_or(
                                        builder,
                                        as_eresult(
                                            builder,
                                            _elements(builder, argument(builder, "argument")),
                                            builder.list_type(builder.module_builder.types_code_value()),
                                        ),
                                        target_builder.fail_collect(
                                            builder,
                                            "__call_collector",
                                            builder.module_builder.return_label("__call_arguments"),
                                        ),
                                    ),
                                ),
                            ),
                            # the tuple's own code first (a literal's parts arrive code-free, their code hoisted
                            # into the literal's);
                            # one parameter: the argument is the element, its code travels in the converted operand
                            builder.if_only(
                                builder.not_(
                                    builder.equal(
                                        builder.field(builder.use("parameter_count"), "value"), number(builder, 1)
                                    )
                                ),
                                _append_code(
                                    builder, builder.use("out"), code_value_code(builder, argument(builder, "argument"))
                                ),
                            ),
                            count_let(builder, "element_count"),
                            count_loop(builder, "element_count", builder.use("elements")),
                            builder.if_only(
                                builder.not_(
                                    builder.equal(
                                        builder.field(builder.use("element_count"), "value"),
                                        builder.field(builder.use("parameter_count"), "value"),
                                    )
                                ),
                                target_builder.fail_collect(
                                    builder, "__call_collector", builder.module_builder.return_label("__call_arguments")
                                )(
                                    builder.concatenate(
                                        builder.string("glsl: call has "),
                                        to_string(builder, builder.field(builder.use("element_count"), "value")),
                                        builder.string(" arguments but the function takes "),
                                        to_string(builder, builder.field(builder.use("parameter_count"), "value")),
                                    ),
                                ),
                            ),
                            builder.let("parameter_types", builder.map_new(string_type(builder), eval_type(builder))),
                            builder.let("parameter_index", builder.record(builder.entry("value", builder.int_of(0)))),
                            builder.foreach(
                                inner_field(builder, "parameters"),
                                "parameter",
                                builder.sequence(
                                    builder.call_method(
                                        builder.use("parameter_types"),
                                        "put",
                                        builder.tuple(
                                            to_string(builder, builder.field(builder.use("parameter_index"), "value")),
                                            builder.use("parameter"),
                                        ),
                                    ),
                                    builder.increment(builder.field(builder.use("parameter_index"), "value")),
                                ),
                            ),
                            builder.let("index", builder.record(builder.entry("value", builder.int_of(0)))),
                            builder.foreach(
                                builder.use("elements"),
                                "element",
                                builder.sequence(
                                    builder.module_builder.labeled(
                                        "__call_argument",
                                        builder.sequence(
                                            builder.let(
                                                "argument_value",
                                                target_builder.unwrap_or(
                                                    builder,
                                                    _operand_eresult(
                                                        builder,
                                                        builder.call_method(
                                                            builder.use("parameter_types"),
                                                            "get",
                                                            to_string(
                                                                builder, builder.field(builder.use("index"), "value")
                                                            ),
                                                        ),
                                                        builder.use("element"),
                                                    ),
                                                    target_builder.fail_collect(
                                                        builder,
                                                        "__call_collector",
                                                        builder.module_builder.return_label("__call_argument"),
                                                    ),
                                                ),
                                            ),
                                            _append_code(
                                                builder,
                                                builder.use("out"),
                                                code_value_code(builder, builder.use("argument_value")),
                                            ),
                                            push(
                                                builder,
                                                builder.use("expressions"),
                                                _glsl_value_expression(builder, builder.use("argument_value")),
                                            ),
                                        ),
                                    ),
                                    builder.increment(builder.field(builder.use("index"), "value")),
                                ),
                            ),
                        ),
                    ),
                    target_builder.fail_gathered(builder, "__call_collector", target_builder.fail_return(builder)),
                    target_builder.part_value(builder, "callee"),
                    builder.let(
                        "call",
                        builder.concatenate(
                            _glsl_value_expression(builder, builder.use("callee")),
                            builder.string("("),
                            builder.join(builder.use("expressions"), ", "),
                            builder.string(")"),
                        ),
                    ),
                    builder.if_only(
                        has_aspect(builder, xx(builder), inner_field(builder, "return_type"), "aspect_void"),
                        builder.sequence(
                            push(
                                builder,
                                builder.use("out"),
                                statement_instruction(
                                    builder, builder.concatenate(builder.use("call"), builder.string(";"))
                                ),
                            ),
                            return_method(
                                builder,
                                ok_code_value(
                                    builder, code_value_no_value(builder, _code_of(builder, builder.use("out")))
                                ),
                            ),
                        ),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            host_call_record(
                                builder,
                                "host_statement",
                                builder.entry("module", _current_module(builder)),
                                builder.entry("out", builder.use("out")),
                                builder.entry("type", inner_field(builder, "return_type")),
                                builder.entry("expr", builder.use("call")),
                            ),
                        )
                    ),
                ),
            ),
            builder.entry("exception_type", builder.option_type_lowered_none()),
        )
    )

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
        "eq",
        "ne",
        "lt",
        "le",
        "gt",
        "ge",
    ]
    unary_operators = ["neg", "bit_not"]
    ids = []
    ids.append(lower_use(builder, "aspect_global_type_id"))
    ids.append(aspect_id(builder, "function"))
    ids.append(aspect_id(builder, "field"))
    ids.append(aspect_id(builder, "set"))
    for operator_name in binary_operators:
        ids.append(operator_id(builder, operator_name))
    for operator_name in unary_operators:
        ids.append(operator_id(builder, operator_name))
    self_type(
        builder,
        out,
        "type_global",
        builder.concatenate(
            builder.string("global("),
            type_description(builder, inner_field(builder, "base")),
            builder.string(" "),
            inner_field(builder, "name"),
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
                    host_call_record(
                        builder,
                        "host_glsl_value",
                        builder.entry("xx", xx(builder)),
                        builder.entry("cv", argument(builder, "cv")),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_global_type"),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "base"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_global_type", "base"),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("type_global"),
            object_type(builder, "aspect_global_type"),
            builder.entry("name", inner_field(builder, "name")),
            builder.entry("base", inner_field(builder, "base")),
        )
    )

    def self_argument(receiver_field):
        """The receiver of a builtin aspect method implementation (`receiver_field` its record field) as a global
        value."""
        return host_call_record(
            builder,
            "host_glsl_value",
            builder.entry("xx", xx(builder)),
            builder.entry("cv", argument(builder, receiver_field)),
        )

    base_argument = host_call_record(
        builder, "host_glsl_value", builder.entry("xx", xx(builder)), builder.entry("cv", argument(builder, "base"))
    )
    for operator_name in binary_operators:
        out.append(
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
                                    builder.entry("base", base_argument),
                                    builder.entry("reference", argument(builder, "reference")),
                                ),
                            )
                        ),
                    ),
                ),
            )
        )
    for operator_name in unary_operators:
        out.append(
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
                                    builder.entry("base", base_argument),
                                ),
                            )
                        ),
                    ),
                ),
            )
        )
    out.append(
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
                                builder.entry("function", self_argument("function")),
                                builder.entry("argument", argument(builder, "argument")),
                            ),
                        )
                    ),
                ),
            ),
            builder.entry("exception_type", builder.option_type_lowered_none()),
        )
    )
    out.append(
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
                                builder.entry("value", self_argument("value")),
                                builder.entry("key", argument(builder, "key")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("type_global"),
            builder.module_builder.eval_aspect_set(),
            builder.entry(
                "set",
                body(
                    builder,
                    builder.return_(
                        interface_call(
                            builder,
                            builder.module_builder.eval_aspect_set(),
                            "set",
                            aspect_of_type(
                                builder,
                                xx(builder),
                                inner_field(builder, "base"),
                                builder.module_builder.eval_aspect_set(),
                            ),
                            builder.record(
                                builder.entry("xx", xx(builder)),
                                builder.entry("loc", loc(builder)),
                                builder.entry("target", self_argument("target")),
                                builder.entry("value", argument(builder, "value")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )

    self_type(
        builder,
        out,
        "type_block",
        builder.concatenate(builder.string("uniform block "), inner_field(builder, "name")),
        builder.aspect_dispatch(lower_use(builder, "aspect_block_id"), aspect_id(builder, "field")),
        can_cast_from_self(builder),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_block"),
                    builder.equal(
                        inner_field(builder, "name"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_block", "name"),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("type_block"),
            object_type(builder, "aspect_block"),
            builder.entry("fields", inner_field(builder, "fields")),
            builder.entry("name", inner_field(builder, "name")),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("type_block"),
            aspect_interface(builder, "field"),
            builder.entry(
                "field",
                body(
                    builder,
                    builder.let("key", argument(builder, "key")),
                    builder.let(
                        "found_field",
                        target_builder.member_find(
                            builder,
                            inner_field(builder, "fields"),
                            lowered_object_type(builder, "glsl_block_field"),
                            lambda member: builder.call_method(member, "key", builder.tuple()),
                            builder.use("key"),
                        ),
                    ),
                    builder.if_only(
                        builder.field(builder.use("found_field"), "is_some"),
                        return_method(
                            builder,
                            ok_code_value(
                                builder,
                                code_value_of(
                                    builder,
                                    code_value_code(builder, argument(builder, "value")),
                                    _glsl_value_new(
                                        builder,
                                        builder.call_method(
                                            builder.field(builder.use("found_field"), "value", "member"),
                                            "type",
                                            builder.tuple(),
                                        ),
                                        builder.concatenate(
                                            inner_field(builder, "reference"),
                                            builder.string(".f"),
                                            to_string(
                                                builder, builder.field(builder.use("found_field"), "value", "at")
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("glsl: block "),
                                inner_field(builder, "name"),
                                builder.string(" has no field "),
                                target_builder.key_string(builder, builder.use("key")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _define_module(builder, out):
    method(
        builder,
        out,
        "glsl_module",
        "xx",
        builder.tuple(),
        builder.types_expr_context(),
        inner_field(builder, "xx", "value"),
    )
    out.append(
        builder.method_implementation(
            builder.use("glsl_module"),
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
        out,
        "glsl_module",
        "fresh",
        builder.tuple(),
        string_type(builder),
        builder.sequence(
            builder.let("counter", inner_field(builder, "counter")),
            builder.increment(inner_field(builder, "counter")),
            builder.return_(builder.concatenate(builder.string("t"), to_string(builder, builder.use("counter")))),
        ),
    )
    method(
        builder,
        out,
        "glsl_module",
        "mint",
        string_type(builder),
        string_type(builder),
        builder.sequence(
            builder.let("counter", inner_field(builder, "counter")),
            builder.increment(inner_field(builder, "counter")),
            builder.return_(
                builder.concatenate(
                    target_builder.identifier_of(builder, builder.use("arg")),
                    builder.string("_"),
                    to_string(builder, builder.use("counter")),
                )
            ),
        ),
    )
    target_builder.module_definitions_lookup(builder, out, "glsl_module", "glsl_definition")
    # A type's glsl spelling. A struct is declared once per identity, on first use: its field types first (a
    # nested struct's declaration precedes it), then `struct <name> { .. };` under a name minted from its hint.
    context = inner_field(builder, "xx", "value")
    method(
        builder,
        out,
        "glsl_module",
        "ir",
        eval_type(builder),
        string_type(builder),
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, context, builder.use("arg"), "aspect_struct")),
                return_method(
                    builder,
                    host_call_record(
                        builder, "host_ir", builder.entry("xx", context), builder.entry("type", builder.use("arg"))
                    ),
                ),
            ),
            builder.return_(
                target_builder.define_once(
                    builder,
                    outer(builder),
                    aspect_call(builder, context, builder.use("arg"), "aspect_struct", "id"),
                    builder.sequence(
                        builder.let("parts", builder.list_new(string_type(builder))),
                        target_builder.zip_lists(
                            builder,
                            aspect_call(builder, context, builder.use("arg"), "aspect_struct", "keys"),
                            aspect_call(builder, context, builder.use("arg"), "aspect_struct", "elements"),
                            "field_key",
                            "field_type",
                            eval_type(builder),
                            builder.if_only(
                                builder.not_(
                                    or_bool(
                                        builder,
                                        or_bool(
                                            builder,
                                            has_aspect(builder, context, builder.use("field_type"), "aspect_scalar"),
                                            has_aspect(builder, context, builder.use("field_type"), "aspect_vector"),
                                        ),
                                        or_bool(
                                            builder,
                                            has_aspect(builder, context, builder.use("field_type"), "aspect_matrix"),
                                            has_aspect(builder, context, builder.use("field_type"), "aspect_struct"),
                                        ),
                                    )
                                ),
                                builder.module_builder.panic(
                                    builder.concatenate(
                                        builder.string("glsl: a struct field cannot have type "),
                                        type_description(builder, builder.use("field_type")),
                                    )
                                ),
                            ),
                            push(
                                builder,
                                builder.use("parts"),
                                builder.concatenate(
                                    builder.string("  "),
                                    builder.call_method(outer(builder), "ir", builder.use("field_type")),
                                    builder.string(" "),
                                    _member_identifier(
                                        builder,
                                        aspect_call(builder, context, builder.use("arg"), "aspect_struct", "keys"),
                                        builder.use("field_key"),
                                    ),
                                    builder.string(";"),
                                ),
                            ),
                        ),
                        builder.let(
                            "struct_name",
                            builder.call_method(
                                outer(builder),
                                "mint",
                                aspect_call(builder, context, builder.use("arg"), "aspect_struct", "name"),
                            ),
                        ),
                        push(
                            builder,
                            inner_field(builder, "declarations"),
                            builder.concatenate(
                                builder.string("struct "),
                                builder.use("struct_name"),
                                builder.string(" {\n"),
                                builder.join(builder.use("parts"), "\n"),
                                builder.string("\n};"),
                            ),
                        ),
                        builder.return_(builder.use("struct_name")),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.method_implementation(
            builder.use("glsl_module"),
            "declaration_text",
            string_type(builder),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(push(builder, inner_field(builder, "declarations"), builder.use("arg"))),
        ),
    )
    out.append(
        builder.method_implementation(
            builder.use("glsl_module"),
            "function_text",
            string_type(builder),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(push(builder, inner_field(builder, "functions"), builder.use("arg"))),
        ),
    )
    # The name of a block's jump key, minted on the first exit or landing naming it: the block's result variable.
    method(
        builder,
        out,
        "glsl_module",
        "label_of",
        builder.types_jump_key(),
        string_type(builder),
        body(
            builder,
            builder.foreach(
                inner_field(builder, "labels"),
                "label",
                builder.if_only(
                    builder.equal(
                        builder.call_method(builder.use("label"), "key", builder.tuple()), builder.use("arg")
                    ),
                    return_method(builder, builder.call_method(builder.use("label"), "name", builder.tuple())),
                ),
            ),
            builder.let("counter", inner_field(builder, "counter")),
            builder.increment(inner_field(builder, "counter")),
            builder.let("name", builder.concatenate(builder.string("l"), to_string(builder, builder.use("counter")))),
            push(
                builder,
                inner_field(builder, "labels"),
                construct(
                    builder,
                    "glsl_label",
                    builder.entry("key", builder.use("arg")),
                    builder.entry("name", builder.use("name")),
                ),
            ),
            builder.return_(builder.use("name")),
        ),
    )
    method(
        builder,
        out,
        "glsl_module",
        "declare",
        builder.record(builder.entry("text", string_type(builder)), builder.entry("name", string_type(builder))),
        string_type(builder),
        builder.sequence(
            push(builder, inner_field(builder, "declarations"), argument(builder, "text")),
            builder.return_(argument(builder, "name")),
        ),
    )
    method(
        builder,
        out,
        "glsl_module",
        "block",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("layout", string_type(builder)),
            builder.entry("fields", builder.list_type(object_type(builder, "glsl_block_field"))),
        ),
        string_type(builder),
        builder.sequence(
            builder.let("all", builder.list_new(string_type(builder))),
            count_let(builder, "field_index"),
            push(
                builder,
                builder.use("all"),
                builder.concatenate(
                    builder.string("layout("),
                    argument(builder, "layout"),
                    builder.string(") uniform "),
                    argument(builder, "name"),
                    builder.string("_block {"),
                ),
            ),
            # a member's name is synthesized (`f<index>`): a field's key is any constkey
            builder.foreach(
                argument(builder, "fields"),
                "field",
                builder.sequence(
                    push(
                        builder,
                        builder.use("all"),
                        builder.concatenate(
                            builder.string("  "),
                            _ir_of(
                                builder,
                                outer(builder),
                                builder.call_method(builder.use("field"), "type", builder.tuple()),
                            ),
                            builder.string(" f"),
                            to_string(builder, builder.field(builder.use("field_index"), "value")),
                            builder.string(";"),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("field_index"), "value")),
                ),
            ),
            push(
                builder,
                builder.use("all"),
                builder.concatenate(builder.string("} "), argument(builder, "name"), builder.string(";")),
            ),
            push(builder, inner_field(builder, "declarations"), builder.join(builder.use("all"), "\n")),
            builder.return_(argument(builder, "name")),
        ),
    )
    method(
        builder,
        out,
        "glsl_module",
        "function",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("parameters", builder.list_type(string_type(builder))),
            builder.entry("type", eval_type(builder)),
            builder.entry("body", builder.module_builder.types_expr()),
            builder.entry("public", bool_type(builder)),
        ),
        eresult_string_type(builder),
        body(
            builder,
            # A public function keeps its name (the shader's entry point); any other function's name is a hint,
            # minted into a module-unique symbol.
            builder.let(
                "function_name",
                builder.if_else(
                    argument(builder, "public"),
                    argument(builder, "name"),
                    builder.call_method(outer(builder), "mint", argument(builder, "name")),
                ),
            ),
            builder.let("loc", builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body"))),
            builder.let(
                "parameter_types",
                aspect_call(
                    builder,
                    inner_field(builder, "xx", "value"),
                    argument(builder, "type"),
                    "aspect_function_type",
                    "parameters",
                ),
            ),
            builder.let(
                "return_type",
                aspect_call(
                    builder,
                    inner_field(builder, "xx", "value"),
                    argument(builder, "type"),
                    "aspect_function_type",
                    "return_type",
                ),
            ),
            builder.let("parameter_names", builder.map_new(string_type(builder), string_type(builder))),
            builder.let("name_index", builder.record(builder.entry("i", builder.int_of(0)))),
            builder.foreach(
                argument(builder, "parameters"),
                "parameter_name",
                builder.sequence(
                    builder.call_method(
                        builder.use("parameter_names"),
                        "put",
                        builder.tuple(
                            to_string(builder, builder.field(builder.use("name_index"), "i")),
                            builder.use("parameter_name"),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("name_index"), "i")),
                ),
            ),
            builder.let(
                "entries",
                builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_binding()),
            ),
            builder.let("parameter_index", builder.record(builder.entry("i", builder.int_of(0)))),
            builder.let("signature", builder.list_new(string_type(builder))),
            builder.let("parameter_declarations", instructions_new(builder)),
            builder.foreach(
                builder.use("parameter_types"),
                "parameter_type",
                builder.sequence(
                    builder.let(
                        "parameter_symbol",
                        builder.concatenate(
                            builder.string("a"), to_string(builder, builder.field(builder.use("parameter_index"), "i"))
                        ),
                    ),
                    push(
                        builder,
                        builder.use("parameter_declarations"),
                        declaration_instruction(
                            builder,
                            _ir_of(builder, outer(builder), builder.use("parameter_type")),
                            builder.use("parameter_symbol"),
                        ),
                    ),
                    push(
                        builder,
                        builder.use("signature"),
                        builder.concatenate(
                            _ir_of(builder, outer(builder), builder.use("parameter_type")),
                            builder.string(" "),
                            builder.use("parameter_symbol"),
                        ),
                    ),
                    builder.call_method(
                        builder.use("entries"),
                        "put",
                        builder.tuple(
                            builder.call_method(
                                builder.use("parameter_names"),
                                "get",
                                to_string(builder, builder.field(builder.use("parameter_index"), "i")),
                            ),
                            construct(
                                builder,
                                "glsl_binding",
                                builder.entry("type", builder.use("parameter_type")),
                                builder.entry("name", builder.use("parameter_symbol")),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("parameter_index"), "i")),
                ),
            ),
            builder.let(
                "is_void",
                has_aspect(builder, inner_field(builder, "xx", "value"), builder.use("return_type"), "aspect_void"),
            ),
            builder.let("vx", builder.call(builder.eval_builtin("eval_context"), builder.tuple())),
            builder.let(
                "scope",
                builder.call(
                    builder.eval_builtin("scope"),
                    builder.record(
                        builder.entry("vx", builder.use("vx")), builder.entry("entries", builder.use("entries"))
                    ),
                ),
            ),
            builder.let("target", construct(builder, "glsl_target", builder.entry("module", outer(builder)))),
            builder.let(
                "context",
                builder.call(
                    builder.eval_builtin("expr_context"),
                    builder.record(
                        builder.entry("scope", builder.use("scope")),
                        builder.entry(
                            "target",
                            builder.module_builder.as_(builder.use("target"), builder.module_builder.eval_target()),
                        ),
                        builder.entry("vx", builder.use("vx")),
                        builder.entry("exception_type", builder.module_builder.option_none_type()),
                    ),
                ),
            ),
            builder.let(
                "result",
                unwrap_method(
                    builder,
                    builder.call(
                        builder.module_builder.eval_const_eval_function(),
                        builder.record(
                            builder.entry("xx", builder.use("context")),
                            builder.entry("staged", argument(builder, "body")),
                        ),
                    ),
                    string_type(builder),
                ),
            ),
            builder.let("ended", code_value_ended(builder, builder.use("result"))),
            builder.if_only(
                and_bool(
                    builder,
                    builder.not_(builder.use("ended")),
                    and_bool(
                        builder,
                        builder.use("is_void"),
                        _is_glsl(builder, builder.use("context"), builder.use("result")),
                    ),
                ),
                return_method(
                    builder,
                    builder.eresult_error(
                        string_type(builder), builder.use("loc"), builder.string("void function body yields a value")
                    ),
                ),
            ),
            builder.let(
                "need_cast", and_bool(builder, builder.not_(builder.use("ended")), builder.not_(builder.use("is_void")))
            ),
            builder.if_only(
                and_bool(
                    builder,
                    builder.use("need_cast"),
                    builder.not_(code_value_has_value(builder, builder.use("result"))),
                ),
                return_method(
                    builder,
                    builder.eresult_error(
                        string_type(builder), builder.use("loc"), builder.string("function body yields no value")
                    ),
                ),
            ),
            # The return of the body's value: the function's end, which the exits of blocks landing there run too.
            builder.let("tail", instructions_new(builder)),
            builder.if_only(
                builder.use("need_cast"),
                builder.sequence(
                    builder.let(
                        "value",
                        unwrap_method(
                            builder,
                            as_eresult(
                                builder,
                                _operand(
                                    builder,
                                    builder.use("context"),
                                    builder.use("loc"),
                                    builder.use("return_type"),
                                    code_value_of(
                                        builder,
                                        code_none(builder, builder.use("loc")),
                                        code_value_value(builder, builder.use("result")),
                                    ),
                                ),
                                code_value_type(builder),
                            ),
                            string_type(builder),
                        ),
                    ),
                    _append_code(builder, builder.use("tail"), code_value_code(builder, builder.use("value"))),
                    push(
                        builder,
                        builder.use("tail"),
                        statement_instruction(
                            builder,
                            builder.concatenate(
                                builder.string("return "),
                                _glsl_value_expression(builder, builder.use("value")),
                                builder.string(";"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "body_instructions",
                host_call(builder, "host_instructions", code_value_code(builder, builder.use("result"))),
            ),
            builder.let(
                "laid",
                host_call_record(
                    builder,
                    "host_resolve",
                    builder.entry("module", outer(builder)),
                    builder.entry("instructions", builder.use("body_instructions")),
                    builder.entry("parameters", builder.use("parameter_declarations")),
                    builder.entry(
                        "end",
                        builder.if_else(
                            builder.use("is_void"),
                            builder.option_some(
                                instructions_lowered_type(builder),
                                builder.list_new(
                                    lowered_object_type(builder, "glsl_instruction"),
                                    statement_instruction(builder, builder.string_constant("return;")),
                                ),
                            ),
                            builder.if_else(
                                builder.use("ended"),
                                builder.option_none(instructions_lowered_type(builder)),
                                builder.option_some(instructions_lowered_type(builder), builder.use("tail")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                builder.use("tail"), "instruction", push(builder, builder.use("laid"), builder.use("instruction"))
            ),
            builder.let("all", builder.list_new(string_type(builder))),
            push(
                builder,
                builder.use("all"),
                builder.concatenate(
                    _ir_of(builder, outer(builder), builder.use("return_type")),
                    builder.string(" "),
                    builder.use("function_name"),
                    builder.string("("),
                    builder.join(builder.use("signature"), ", "),
                    builder.string(") {"),
                ),
            ),
            builder.foreach(
                host_call(builder, "host_flow_render", builder.use("laid")),
                "line",
                push(builder, builder.use("all"), builder.use("line")),
            ),
            push(builder, builder.use("all"), builder.string("}")),
            push(builder, inner_field(builder, "functions"), builder.join(builder.use("all"), "\n")),
            builder.return_(builder.eresult_ok(string_type(builder), builder.use("function_name"))),
        ),
    )
    method(
        builder,
        out,
        "glsl_module",
        "render",
        builder.tuple(),
        _render_type(builder),
        builder.sequence(
            builder.let("all", builder.list_new(string_type(builder))),
            push(builder, builder.use("all"), builder.string("#version 300 es")),
            push(builder, builder.use("all"), builder.string("precision highp float;")),
            builder.foreach(
                inner_field(builder, "declarations"),
                "declaration_text",
                push(builder, builder.use("all"), builder.use("declaration_text")),
            ),
            builder.foreach(
                inner_field(builder, "functions"),
                "function_text",
                push(builder, builder.use("all"), builder.use("function_text")),
            ),
            builder.return_(
                builder.record(
                    builder.entry(
                        "glsl", builder.concatenate(builder.join(builder.use("all"), "\n"), builder.string("\n"))
                    )
                )
            ),
        ),
    )


def _if_branch_statements(builder, code_value_variable, collector, label):
    """An `if` arm's accounting over its result `code_value_variable`, a block labeled `label`: its errors are added to
    the expr_err list `collector` and leave the block."""
    fail = target_builder.fail_collect(builder, collector, builder.module_builder.return_label(label))
    valued = and_bool(
        builder,
        code_value_has_value(builder, builder.use(code_value_variable)),
        _is_glsl(builder, xx(builder), builder.use(code_value_variable)),
    )
    return builder.module_builder.labeled(
        label,
        builder.sequence(
            builder.if_only(
                and_bool(
                    builder,
                    code_value_has_value(builder, builder.use(code_value_variable)),
                    builder.not_(_is_glsl(builder, xx(builder), builder.use(code_value_variable))),
                ),
                fail("if branches must yield glsl values"),
            ),
            target_builder.arms_branch(
                builder,
                code_value_variable,
                valued,
                [
                    target_builder.arms_first_valued(
                        builder, code_value_value_type(builder, builder.use(code_value_variable))
                    ),
                    builder.let(
                        "branch_value",
                        target_builder.unwrap_or(
                            builder,
                            _operand_eresult(
                                builder,
                                builder.field(builder.use("arms_state"), "type", "value"),
                                builder.use(code_value_variable),
                            ),
                            fail,
                        ),
                    ),
                    _append_code(
                        builder, builder.use("branch_out"), code_value_code(builder, builder.use("branch_value"))
                    ),
                    push(
                        builder,
                        builder.use("branch_out"),
                        statement_instruction_writes(
                            builder,
                            builder.concatenate(
                                builder.field(builder.use("arms_state"), "result"),
                                builder.string(" = "),
                                _glsl_value_expression(builder, builder.use("branch_value")),
                                builder.string(";"),
                            ),
                            builder.list_new(string_type(builder), builder.field(builder.use("arms_state"), "result")),
                        ),
                    ),
                ],
                [
                    _append_code(
                        builder, builder.use("branch_out"), code_value_code(builder, builder.use(code_value_variable))
                    )
                ],
                [],
            ),
        ),
    )


def _push_all(builder, instructions):
    return builder.foreach(instructions, "instruction", push(builder, builder.use("out"), builder.use("instruction")))


def _define_target(builder, out):
    out.append(
        builder.implement_interface(
            builder.use("glsl_target"),
            builder.module_builder.eval_target(),
            builder.entry(
                "cast_exception",
                builder.module_builder.panic(builder.string("glsl target: exceptions are not supported")),
            ),
            builder.entry(
                "initial_bind",
                builder.eresult_error(
                    builder.module_builder.types_initial_bind_result(),
                    loc(builder),
                    builder.string("glsl target: match and catch payloads are not supported"),
                ),
            ),
            builder.entry(
                "seq",
                body(
                    builder,
                    builder.let("out", instructions_new(builder)),
                    builder.let("state", builder.record(builder.entry("any", builder.int_of(0)))),
                    builder.foreach(
                        argument(builder, "entries"),
                        "entry",
                        builder.sequence(
                            _append_code(builder, builder.use("out"), builder.use("entry")),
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
            # A jump to a block's landing (the fall-through of a valueless block with return sites) is an exit of
            # that block storing nothing, laid out by where the block lands as any exit (host_resolve: nothing where
            # control falls through anyway, `break`/`continue`/`return` or an outlined body's return otherwise).
            builder.entry(
                "jump",
                builder.eresult_ok(
                    code_type(builder),
                    _code_of(
                        builder,
                        builder.list_new(
                            lowered_object_type(builder, "glsl_instruction"),
                            exit_instruction(
                                builder,
                                builder.call_method(
                                    inner_field(builder, "module"), "label_of", argument(builder, "dest")
                                ),
                                builder.option_none(string_type(builder)),
                            ),
                        ),
                    ),
                ),
            ),
            # A valued block's result is its variable, named by its label (declared by host_resolve).
            builder.entry(
                "land",
                body(
                    builder,
                    builder.let(
                        "label",
                        builder.call_method(inner_field(builder, "module"), "label_of", argument(builder, "dest")),
                    ),
                    builder.let(
                        "code",
                        _code_of(
                            builder,
                            builder.list_new(
                                lowered_object_type(builder, "glsl_instruction"),
                                land_instruction(
                                    builder,
                                    builder.use("label"),
                                    builder.match_of(
                                        argument(builder, "argument"),
                                        "argument_type",
                                        None,
                                        builder.entry(
                                            "some",
                                            builder.option_some(
                                                string_type(builder),
                                                _ir_of(
                                                    builder,
                                                    inner_field(builder, "module"),
                                                    builder.use("argument_type"),
                                                ),
                                            ),
                                        ),
                                        builder.entry("none", builder.option_none(string_type(builder))),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(
                        builder.match_of(
                            argument(builder, "argument"),
                            "argument_type",
                            None,
                            builder.entry(
                                "some",
                                ok_code_value(
                                    builder,
                                    code_value_of(
                                        builder,
                                        builder.use("code"),
                                        _glsl_value_temporary(
                                            builder, builder.use("argument_type"), builder.use("label")
                                        ),
                                    ),
                                ),
                            ),
                            builder.entry(
                                "none", ok_code_value(builder, code_value_no_value(builder, builder.use("code")))
                            ),
                        )
                    ),
                ),
            ),
            structural_exits(builder)[0],
            structural_exits(builder)[1],
            # A glsl value is carried to the block's landing (its result variable), a global as the value it holds
            # (its held type's); a constant is the result itself.
            target_builder.exit_value_hook(
                builder,
                lambda code_value: _is_glsl(builder, xx(builder), code_value),
                lambda code_value: builder.if_else(
                    has_aspect(builder, xx(builder), code_value_value_type(builder, code_value), "aspect_global_type"),
                    unwrap_method(
                        builder,
                        as_eresult(
                            builder,
                            _operand(
                                builder,
                                xx(builder),
                                loc(builder),
                                aspect_call(
                                    builder,
                                    xx(builder),
                                    code_value_value_type(builder, code_value),
                                    "aspect_global_type",
                                    "base",
                                ),
                                code_value,
                            ),
                            code_value_type(builder),
                        ),
                        builder.module_builder.types_exit_value(),
                    ),
                    code_value,
                ),
            ),
            structural_exits(builder)[2],
            builder.entry(
                "exit",
                body(
                    builder,
                    builder.let("out", instructions_new(builder)),
                    _append_code(builder, builder.use("out"), argument(builder, "value", "code")),
                    push(
                        builder,
                        builder.use("out"),
                        exit_instruction(
                            builder,
                            builder.call_method(inner_field(builder, "module"), "label_of", argument(builder, "dest")),
                            builder.if_else(
                                builder.field(argument(builder, "argument"), "is_some"),
                                builder.option_some(
                                    string_type(builder), _glsl_value_expression(builder, argument(builder, "value"))
                                ),
                                builder.option_none(string_type(builder)),
                            ),
                        ),
                    ),
                    builder.return_(builder.eresult_ok(code_type(builder), _code_of(builder, builder.use("out")))),
                ),
            ),
            builder.entry(
                "guarded", builder.module_builder.panic(builder.string("glsl target: exceptions are not supported"))
            ),
            builder.entry(
                "exc_cleanup",
                builder.module_builder.panic(builder.string("glsl target: exceptions are not supported")),
            ),
            builder.entry(
                "exit_trampoline",
                builder.module_builder.panic(builder.string("glsl target: cleanup blocks are not supported")),
            ),
            builder.entry("drop", target_drop_body(builder)),
            # a function-level return passes through: the block exit carries the value to its landing
            builder.entry(
                "return_function", body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv"))))
            ),
            builder.entry(
                "stage",
                error_code_value(builder, loc(builder), "glsl target: nested staging is not supported"),
            ),
            # a condition is consumed as it is evaluated (before any arm): converted to glsl's `bool`
            builder.entry(
                "condition",
                body(
                    builder,
                    builder.return_(
                        _operand_eresult(
                            builder,
                            builder.module_builder.as_(_scalar_type(builder, "bool"), eval_type(builder)),
                            argument(builder, "cv"),
                        )
                    ),
                ),
            ),
            builder.entry(
                "if",
                body(
                    builder,
                    builder.let("module", _current_module(builder)),
                    builder.let("out", instructions_new(builder)),
                    target_builder.arms_state(builder, builder.entry("result", _fresh(builder, builder.use("module")))),
                    count_let(builder, "condition_count"),
                    count_loop(builder, "condition_count", argument(builder, "conditions")),
                    builder.let("condition_index", builder.record(builder.entry("value", builder.int_of(0)))),
                    # every arm's value is converted before any failure leaves: the errors of all of them are the
                    # if's (a condition arrives converted to `bool` by the `condition` hook, as it was evaluated)
                    target_builder.gather_let(builder, "__if_collector"),
                    builder.foreach(
                        argument(builder, "conditions"),
                        "branch",
                        builder.sequence(
                            builder.let("condition", builder.field(builder.use("branch"), "condition")),
                            _append_code(
                                builder, builder.use("out"), code_value_code(builder, builder.use("condition"))
                            ),
                            push(
                                builder,
                                builder.use("out"),
                                control_instruction(
                                    builder,
                                    "if",
                                    builder.concatenate(
                                        builder.string("if ("),
                                        _glsl_value_expression(builder, builder.use("condition")),
                                        builder.string(") {"),
                                    ),
                                ),
                            ),
                            builder.let("branch_out", instructions_new(builder)),
                            builder.let("branch_body", builder.field(builder.use("branch"), "body")),
                            _if_branch_statements(builder, "branch_body", "__if_collector", "__if_branch_label"),
                            _push_all(builder, builder.use("branch_out")),
                            builder.increment(builder.field(builder.use("condition_index"), "value")),
                            builder.if_else(
                                or_bool(
                                    builder,
                                    builder.module_builder.operator_lt(
                                        builder.field(builder.use("condition_index"), "value"),
                                        builder.field(builder.use("condition_count"), "value"),
                                    ),
                                    builder.field(argument(builder, "else"), "is_some"),
                                ),
                                push(builder, builder.use("out"), control_instruction(builder, "else", "} else {")),
                                push(builder, builder.use("out"), control_instruction(builder, "close", "}")),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.field(argument(builder, "else"), "is_some"),
                        builder.sequence(
                            builder.let("branch_out", instructions_new(builder)),
                            builder.let("branch_body", builder.field(argument(builder, "else"), "value")),
                            _if_branch_statements(builder, "branch_body", "__if_collector", "__if_else_label"),
                            _push_all(builder, builder.use("branch_out")),
                            push(builder, builder.use("out"), control_instruction(builder, "close", "}")),
                        ),
                    ),
                    target_builder.fail_gathered(builder, "__if_collector", target_builder.fail_return(builder)),
                    builder.if_only(
                        builder.not_(builder.field(argument(builder, "else"), "is_some")),
                        target_builder.arms_no_else(builder),
                    ),
                    builder.let(
                        "depth",
                        builder.record(
                            builder.entry(
                                "value",
                                builder.module_builder.operator_sub(
                                    builder.field(builder.use("condition_count"), "value"), number(builder, 2)
                                ),
                            )
                        ),
                    ),
                    builder.foreach(
                        argument(builder, "conditions"),
                        "_",
                        builder.if_only(
                            builder.module_builder.operator_ge(
                                builder.field(builder.use("depth"), "value"), number(builder, 0)
                            ),
                            builder.sequence(
                                push(builder, builder.use("out"), control_instruction(builder, "close", "}")),
                                builder.module_builder.set(
                                    builder.field(builder.use("depth"), "value"),
                                    builder.module_builder.operator_sub(
                                        builder.field(builder.use("depth"), "value"), number(builder, 1)
                                    ),
                                ),
                            ),
                        ),
                    ),
                    *target_builder.arms_finish(builder, _code_of(builder, builder.use("out")), "if"),
                    builder.let("all", instructions_new(builder)),
                    push(
                        builder,
                        builder.use("all"),
                        declaration_instruction(
                            builder,
                            _ir_of(
                                builder,
                                builder.use("module"),
                                builder.field(builder.use("arms_state"), "type", "value"),
                            ),
                            builder.field(builder.use("arms_state"), "result"),
                        ),
                    ),
                    builder.foreach(
                        builder.use("out"), "instruction", push(builder, builder.use("all"), builder.use("instruction"))
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                _code_of(builder, builder.use("all")),
                                _glsl_value_temporary(
                                    builder,
                                    builder.field(builder.use("arms_state"), "type", "value"),
                                    builder.field(builder.use("arms_state"), "result"),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            builder.entry(
                "loop",
                body(
                    builder,
                    builder.let("out", instructions_new(builder)),
                    push(builder, builder.use("out"), control_instruction(builder, "loop", "while (true) {")),
                    _append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "body"))),
                    push(builder, builder.use("out"), control_instruction(builder, "close", "}")),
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
            builder.entry(
                "try_catch_finally",
                error_code_value(builder, loc(builder), "glsl target: try is not supported"),
            ),
            builder.entry("match", error_code_value(builder, loc(builder), "glsl target: match is not supported")),
        )
    )


def _want_list(builder, *keys):
    items = []
    for key in keys:
        items.append(builder.string(key))
    return builder.list_new(string_type(builder), *items)


def _fail_function(builder):
    """The `fail` of a failing host function (`function_fails`): its errors leave it."""
    return target_builder.Fail(
        lambda message: fail_error(builder, loc(builder), message),
        lambda errors: target_builder.fail_errors(builder, errors),
        True,
    )


def _field_fail(builder, label):
    """The `fail` of one part of `host_fields`: its errors are added to `__fields_collector` and it leaves the block
    `label`."""
    return target_builder.fail_collect(builder, "__fields_collector", builder.module_builder.return_label(label))


def _define_hooks(builder, out):
    _function_definition(builder, out, "host_variable_code", string_type(builder), string_type(builder))
    _function_definition(
        builder,
        out,
        "host_fields",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        builder.list_type(object_type(builder, "glsl_block_field")),
    )
    function_fails(builder, "host_fields")
    function_implementation(
        builder,
        out,
        "host_variable_code",
        body(
            builder,
            builder.let(
                "state",
                builder.record(
                    builder.entry("kind", builder.list_new(builder.module_builder.types_byte())),
                    builder.entry("digits", builder.string_constant("")),
                ),
            ),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "byte",
                builder.if_else(
                    and_bool(
                        builder,
                        builder.module_builder.operator_ge(
                            builder.module_builder.as_(builder.use("byte"), int_type(builder)),
                            number(builder, ord("0")),
                        ),
                        builder.module_builder.operator_le(
                            builder.module_builder.as_(builder.use("byte"), int_type(builder)),
                            number(builder, ord("9")),
                        ),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("state"), "digits"),
                        host_call(
                            builder,
                            "host_string_from_utf8",
                            builder.list_new(builder.module_builder.types_byte(), builder.use("byte")),
                        ),
                    ),
                    push(builder, builder.field(builder.use("state"), "kind"), builder.use("byte")),
                ),
            ),
            builder.let(
                "kind", host_call(builder, "host_string_from_utf8", builder.field(builder.use("state"), "kind"))
            ),
            builder.return_(
                builder.concatenate(
                    builder.if_else(
                        builder.equal(builder.use("kind"), builder.string("float")),
                        builder.string_constant("f"),
                        builder.if_else(
                            builder.equal(builder.use("kind"), builder.string("int")),
                            builder.string_constant("i"),
                            builder.if_else(
                                builder.equal(builder.use("kind"), builder.string("uint")),
                                builder.string_constant("u"),
                                builder.if_else(
                                    builder.equal(builder.use("kind"), builder.string("sampler")),
                                    builder.string_constant("s"),
                                    builder.string_constant("b"),
                                ),
                            ),
                        ),
                    ),
                    builder.field(builder.use("state"), "digits"),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_fields",
        body(
            builder,
            builder.let("fields", builder.list_new(lowered_object_type(builder, "glsl_block_field"))),
            builder.let("pairs", _elements(builder, argument(builder, "cv"))),
            # every field is checked before any failure leaves: the errors of all of them are the block's
            target_builder.gather_let(builder, "__fields_collector"),
            builder.foreach(
                builder.use("pairs"),
                "pair_code",
                builder.module_builder.labeled(
                    "__fields_label",
                    builder.sequence(
                        builder.let(
                            "pair",
                            target_builder.unwrap_or(
                                builder,
                                as_eresult(
                                    builder,
                                    _elements(builder, builder.use("pair_code")),
                                    builder.list_type(builder.module_builder.types_code_value()),
                                ),
                                _field_fail(builder, "__fields_label"),
                            ),
                        ),
                        count_let(builder, "pair_count"),
                        count_loop(builder, "pair_count", builder.use("pair")),
                        builder.if_only(
                            builder.not_(
                                builder.equal(builder.field(builder.use("pair_count"), "value"), number(builder, 2))
                            ),
                            _field_fail(builder, "__fields_label")("glsl: a block field is a (key, type) tuple"),
                        ),
                        builder.let("i", builder.record(builder.entry("value", builder.int_of(0)))),
                        builder.let(
                            "field_key",
                            builder.record(
                                builder.entry("value", builder.option_none(builder.module_builder.types_constkey()))
                            ),
                        ),
                        builder.foreach(
                            builder.use("pair"),
                            "pair_element",
                            builder.sequence(
                                builder.if_only(
                                    builder.equal(builder.field(builder.use("i"), "value"), number(builder, 0)),
                                    builder.module_builder.labeled(
                                        "__field_key_label",
                                        builder.sequence(
                                            builder.module_builder.set(
                                                builder.field(builder.use("field_key"), "value"),
                                                builder.call(
                                                    builder.eval_builtin("constkey_extract"),
                                                    builder.record(
                                                        builder.entry("xx", xx(builder)),
                                                        builder.entry(
                                                            "value",
                                                            code_value_value(builder, builder.use("pair_element")),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                            builder.if_only(
                                                builder.not_(
                                                    builder.field(
                                                        builder.field(builder.use("field_key"), "value"), "is_some"
                                                    )
                                                ),
                                                _field_fail(builder, "__field_key_label")(
                                                    "glsl: a block field's key must be a constant key"
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.if_only(
                                    builder.equal(builder.field(builder.use("i"), "value"), number(builder, 1)),
                                    builder.module_builder.labeled(
                                        "__field_type_label",
                                        builder.sequence(
                                            builder.let("type_code_value", builder.use("pair_element")),
                                            builder.let(
                                                "type_aspect",
                                                aspect_lookup(
                                                    builder,
                                                    xx(builder),
                                                    code_value_value_type(builder, builder.use("type_code_value")),
                                                    aspect_interface(builder, "type"),
                                                ),
                                            ),
                                            builder.if_only(
                                                builder.not_(builder.field(builder.use("type_aspect"), "is_some")),
                                                _field_fail(builder, "__field_type_label")(
                                                    "glsl: block field type must be a constant type"
                                                ),
                                            ),
                                            builder.let(
                                                "field_type",
                                                interface_call(
                                                    builder,
                                                    aspect_interface(builder, "type"),
                                                    "type",
                                                    builder.field(builder.use("type_aspect"), "value"),
                                                    code_value_value(builder, builder.use("type_code_value")),
                                                ),
                                            ),
                                            builder.if_only(
                                                builder.not_(
                                                    or_bool(
                                                        builder,
                                                        has_aspect(
                                                            builder,
                                                            xx(builder),
                                                            builder.use("field_type"),
                                                            "aspect_scalar",
                                                        ),
                                                        or_bool(
                                                            builder,
                                                            has_aspect(
                                                                builder,
                                                                xx(builder),
                                                                builder.use("field_type"),
                                                                "aspect_vector",
                                                            ),
                                                            has_aspect(
                                                                builder,
                                                                xx(builder),
                                                                builder.use("field_type"),
                                                                "aspect_matrix",
                                                            ),
                                                        ),
                                                    )
                                                ),
                                                _field_fail(builder, "__field_type_label")(
                                                    builder.concatenate(
                                                        builder.string("glsl: a block field cannot have type "),
                                                        type_description(builder, builder.use("field_type")),
                                                    ),
                                                ),
                                            ),
                                            # a field whose key failed is left out (its errors leave the function)
                                            builder.if_only(
                                                builder.field(
                                                    builder.field(builder.use("field_key"), "value"), "is_some"
                                                ),
                                                push(
                                                    builder,
                                                    builder.use("fields"),
                                                    construct(
                                                        builder,
                                                        "glsl_block_field",
                                                        builder.entry(
                                                            "key",
                                                            builder.field(
                                                                builder.field(builder.use("field_key"), "value"),
                                                                "value",
                                                            ),
                                                        ),
                                                        builder.entry("type", builder.use("field_type")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.increment(builder.field(builder.use("i"), "value")),
                            ),
                        ),
                    ),
                ),
            ),
            target_builder.fail_gathered(builder, "__fields_collector", _fail_function(builder)),
            builder.return_(builder.use("fields")),
        ),
    )
    _definition_functions(builder, out)


def _definition_functions(builder, out):
    """The declarations as host functions over the module (`core_<kind>`; the host-facing `<kind>` unwraps the module
    object): each yields the lowering wrapper over the glsl type naming the symbol (`type_global` for a variable, a
    builtin variable or a function, `type_block` for a uniform block), so a declaration is a host value, and an empty
    of that type inside a glsl body. A wrong argument is a panic: this dynamic stage is the program's compile time.
    """
    pair_type = builder.module_builder.tuple_of(builder.module_builder.types_constkey(), eval_type(builder))

    def wrap(object_name, *fields):
        return target_builder.lower_wrapper(builder, construct(builder, object_name, *fields))

    def module_context():
        return builder.call_method(argument(builder, "module"), "xx", builder.tuple())

    def variable_ok(sampler):
        ok = or_bool(
            builder,
            has_aspect(builder, builder.use("context"), argument(builder, "type"), "aspect_scalar"),
            or_bool(
                builder,
                has_aspect(builder, builder.use("context"), argument(builder, "type"), "aspect_vector"),
                has_aspect(builder, builder.use("context"), argument(builder, "type"), "aspect_matrix"),
            ),
        )
        return (
            or_bool(
                builder, ok, has_aspect(builder, builder.use("context"), argument(builder, "type"), "aspect_sampler")
            )
            if sampler
            else ok
        )

    gl_vars = []
    for gl_variable in GL_VARIABLES:
        gl_vars.append(builder.entry(gl_variable[0], builder.string(gl_variable[1] + gl_variable[2])))
    _function_definition(
        builder,
        out,
        "core_gl_function",
        builder.record(builder.entry("name", string_type(builder))),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        out,
        "core_gl_function",
        body(
            builder,
            builder.let("variables", builder.map_new(string_type(builder), string_type(builder), *gl_vars)),
            builder.if_only(
                builder.not_(builder.call_method(builder.use("variables"), "has", argument(builder, "name"))),
                builder.module_builder.panic(
                    builder.concatenate(builder.string("glsl: no builtin variable "), argument(builder, "name"))
                ),
            ),
            builder.let(
                "variable_type",
                _type_of(
                    builder,
                    host_call(
                        builder,
                        "host_parse_description",
                        host_call(
                            builder,
                            "host_variable_code",
                            builder.call_method(builder.use("variables"), "get", argument(builder, "name")),
                        ),
                    ),
                ),
            ),
            builder.return_(
                wrap(
                    "type_global",
                    builder.entry("name", argument(builder, "name")),
                    builder.entry("base", builder.use("variable_type")),
                )
            ),
        ),
    )
    for kind, prefix in [
        ("in_function", "in "),
        ("out_function", "out "),
        ("uniform_function", "uniform "),
    ]:
        _function_definition(
            builder,
            out,
            "core_" + kind,
            builder.record(
                builder.entry("module", _glsl_module_type(builder)),
                builder.entry("name", string_type(builder)),
                builder.entry("type", eval_type(builder)),
            ),
            builder.module_builder.eval_value(),
        )
        function_implementation(
            builder,
            out,
            "core_" + kind,
            body(
                builder,
                builder.let("context", module_context()),
                builder.if_only(
                    builder.not_(variable_ok(kind == "uniform_function")),
                    builder.module_builder.panic(
                        builder.concatenate(
                            builder.string("glsl: a variable cannot have type "),
                            type_description(builder, argument(builder, "type")),
                        )
                    ),
                ),
                builder.call_method(
                    argument(builder, "module"),
                    "declare",
                    builder.record(
                        builder.entry(
                            "text",
                            builder.concatenate(
                                builder.string(prefix),
                                _ir_of(builder, argument(builder, "module"), argument(builder, "type")),
                                builder.string(" "),
                                argument(builder, "name"),
                                builder.string(";"),
                            ),
                        ),
                        builder.entry("name", argument(builder, "name")),
                    ),
                ),
                builder.return_(
                    wrap(
                        "type_global",
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("base", argument(builder, "type")),
                    )
                ),
            ),
        )
    _function_definition(
        builder,
        out,
        "core_uniform_block_function",
        builder.record(
            builder.entry("module", _glsl_module_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("layout", string_type(builder)),
            builder.entry("fields", builder.list_type(pair_type)),
        ),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        out,
        "core_uniform_block_function",
        body(
            builder,
            builder.let("context", module_context()),
            builder.let("block_fields", builder.list_new(lowered_object_type(builder, "glsl_block_field"))),
            builder.foreach(
                argument(builder, "fields"),
                "pair",
                builder.sequence(
                    builder.let("field_type", builder.module_builder.field(builder.use("pair"), builder.number(1))),
                    builder.if_only(
                        builder.not_(
                            or_bool(
                                builder,
                                has_aspect(builder, builder.use("context"), builder.use("field_type"), "aspect_scalar"),
                                or_bool(
                                    builder,
                                    has_aspect(
                                        builder, builder.use("context"), builder.use("field_type"), "aspect_vector"
                                    ),
                                    has_aspect(
                                        builder, builder.use("context"), builder.use("field_type"), "aspect_matrix"
                                    ),
                                ),
                            )
                        ),
                        builder.module_builder.panic(
                            builder.concatenate(
                                builder.string("glsl: a block field cannot have type "),
                                type_description(builder, builder.use("field_type")),
                            )
                        ),
                    ),
                    push(
                        builder,
                        builder.use("block_fields"),
                        construct(
                            builder,
                            "glsl_block_field",
                            builder.entry("key", builder.module_builder.field(builder.use("pair"), builder.number(0))),
                            builder.entry("type", builder.use("field_type")),
                        ),
                    ),
                ),
            ),
            builder.let(
                "ref",
                builder.call_method(
                    argument(builder, "module"),
                    "block",
                    builder.record(
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("layout", argument(builder, "layout")),
                        builder.entry("fields", builder.use("block_fields")),
                    ),
                ),
            ),
            builder.return_(
                wrap(
                    "type_block",
                    builder.entry("name", argument(builder, "name")),
                    builder.entry("reference", builder.use("ref")),
                    builder.entry("fields", builder.use("block_fields")),
                )
            ),
        ),
    )
    for kind, public in [("internal_function", False), ("export_function", True)]:
        _function_definition(
            builder,
            out,
            "core_" + kind,
            builder.record(
                builder.entry("module", _glsl_module_type(builder)),
                builder.entry("name", string_type(builder)),
                builder.entry("parameters", builder.list_type(string_type(builder))),
                builder.entry("type", eval_type(builder)),
                builder.entry("body", builder.module_builder.types_expr()),
            ),
            builder.module_builder.eval_value(),
        )
        target_builder.function_module_throws(builder, "core_" + kind)
        function_implementation(
            builder,
            out,
            "core_" + kind,
            body(
                builder,
                builder.let("context", module_context()),
                builder.if_only(
                    builder.not_(
                        has_aspect(builder, builder.use("context"), argument(builder, "type"), "aspect_function_type")
                    ),
                    builder.module_builder.panic(
                        builder.concatenate(
                            builder.string("glsl type must be a function type, not "),
                            type_description(builder, argument(builder, "type")),
                        )
                    ),
                ),
                count_let(builder, "name_count"),
                count_loop(builder, "name_count", argument(builder, "parameters")),
                count_let(builder, "type_count"),
                count_loop(
                    builder,
                    "type_count",
                    aspect_call(
                        builder, builder.use("context"), argument(builder, "type"), "aspect_function_type", "parameters"
                    ),
                ),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            builder.field(builder.use("name_count"), "value"),
                            builder.field(builder.use("type_count"), "value"),
                        )
                    ),
                    builder.module_builder.panic(
                        builder.concatenate(
                            builder.string("glsl function has "),
                            to_string(builder, builder.field(builder.use("name_count"), "value")),
                            builder.string(" parameter names but its type has "),
                            to_string(builder, builder.field(builder.use("type_count"), "value")),
                            builder.string(" parameters"),
                        )
                    ),
                ),
                builder.let(
                    "symbol",
                    target_builder.module_must(
                        builder,
                        builder.call_method(
                            argument(builder, "module"),
                            "function",
                            builder.record(
                                builder.entry("name", argument(builder, "name")),
                                builder.entry("parameters", argument(builder, "parameters")),
                                builder.entry("type", argument(builder, "type")),
                                builder.entry("body", argument(builder, "body")),
                                builder.entry("public", builder.boolean(public)),
                            ),
                        ),
                    ),
                ),
                builder.return_(
                    wrap(
                        "type_global",
                        builder.entry("name", builder.use("symbol")),
                        builder.entry("base", argument(builder, "type")),
                    )
                ),
            ),
        )


def _declaration_functions(builder, out):
    """The host-facing declarations (`DECLARATION_KINDS`): each unwraps the module object and calls its
    `core_<kind>`."""
    module_type = builder.field(builder.use("module_object"), "type")
    pair_type = builder.module_builder.tuple_of(builder.module_builder.types_constkey(), eval_type(builder))
    for kind, fields in [
        ("gl_function", [("name", string_type(builder))]),
        ("in_function", [("module", module_type), ("name", string_type(builder)), ("type", eval_type(builder))]),
        ("out_function", [("module", module_type), ("name", string_type(builder)), ("type", eval_type(builder))]),
        ("uniform_function", [("module", module_type), ("name", string_type(builder)), ("type", eval_type(builder))]),
        (
            "uniform_block_function",
            [
                ("module", module_type),
                ("name", string_type(builder)),
                ("layout", string_type(builder)),
                ("fields", builder.list_type(pair_type)),
            ],
        ),
        (
            "internal_function",
            [
                ("module", module_type),
                ("name", string_type(builder)),
                ("parameters", builder.list_type(string_type(builder))),
                ("type", eval_type(builder)),
                ("body", builder.module_builder.types_expr()),
            ],
        ),
        (
            "export_function",
            [
                ("module", module_type),
                ("name", string_type(builder)),
                ("parameters", builder.list_type(string_type(builder))),
                ("type", eval_type(builder)),
                ("body", builder.module_builder.types_expr()),
            ],
        ),
    ]:
        target_builder.function_definition(
            builder,
            out,
            "glsl",
            kind,
            builder.record(*[builder.entry(name, field_type) for name, field_type in fields]),
            builder.module_builder.eval_value(),
        )
        if kind in ("internal_function", "export_function"):
            # Their bodies compile at the call: the errors are thrown to the module's top level.
            target_builder.function_module_throws(builder, kind)
        arguments = [
            builder.entry(
                name,
                (
                    builder.call_method(argument(builder, name), "module", builder.tuple())
                    if name == "module"
                    else argument(builder, name)
                ),
            )
            for name, _ in fields
        ]
        target_builder.function_implementation(
            builder,
            out,
            kind,
            body(
                builder,
                builder.return_(
                    builder.call(
                        builder.field(builder.lower_use("type_stage"), "core_" + kind), builder.record(*arguments)
                    )
                ),
            ),
        )


def _family_part(token, index):
    if token in ("G", "V"):
        return "f" + str(index + 1)
    if token in ("GI", "IV"):
        return "i" + str(index + 1)
    if token in ("GU", "UV"):
        return "u" + str(index + 1)
    if token in ("GB", "BV"):
        return "b" + str(index + 1)
    if token == "M":
        return "m" + str(index + 1)
    if token == "F":
        return "f1"
    if token == "I":
        return "i1"
    if token == "U":
        return "u1"
    if token == "B":
        return "b1"
    if token == "F2":
        return "f2"
    if token == "F3":
        return "f3"
    if token == "F4":
        return "f4"
    if token == "S":
        return "s1"
    raise ValueError("unknown glsl family token " + token)


def _define_builtins(builder, out):
    entries = []
    for row in BUILTINS:
        signatures = []
        for i in range(1, len(row)):
            tokens = row[i].split(" ")
            any_generic = False
            any_vector = False
            for token in tokens:
                if token in ("G", "GI", "GU", "GB"):
                    any_generic = True
                elif token in ("V", "IV", "UV", "BV", "M"):
                    any_vector = True
            low = 0 if any_generic else 1
            high = 3 if any_generic or any_vector else 1
            for index in range(low, high + 1):
                parts = []
                for token in tokens:
                    parts.append(_family_part(token, index))
                signatures.append(builder.string(" ".join(parts)))
        entries.append(builder.entry(row[0], builder.list_new(string_type(builder), *signatures)))
    out.append(
        builder.let(
            "builtin_signatures",
            builder.map_new(string_type(builder), builder.list_type(string_type(builder)), *entries),
        )
    )
    _function_definition(
        builder,
        out,
        "host_description_match",
        builder.record(
            builder.entry("want", _description_type(builder)),
            builder.entry("have", object_type(builder, "argument_descriptor_union")),
        ),
        bool_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_description_match",
        body(
            builder,
            builder.let("wanted_descriptor", argument(builder, "want")),
            builder.return_(
                builder.match_of(
                    argument(builder, "have"),
                    "have_descriptor",
                    None,
                    builder.entry(
                        "typed",
                        and_bool(
                            builder,
                            builder.equal(
                                builder.field(builder.use("wanted_descriptor"), "kind"),
                                builder.field(builder.use("have_descriptor"), "kind"),
                            ),
                            and_bool(
                                builder,
                                builder.equal(
                                    builder.field(builder.use("wanted_descriptor"), "n"),
                                    builder.field(builder.use("have_descriptor"), "n"),
                                ),
                                builder.equal(
                                    builder.field(builder.use("wanted_descriptor"), "mat"),
                                    builder.field(builder.use("have_descriptor"), "mat"),
                                ),
                            ),
                        ),
                    ),
                    builder.entry(
                        "number",
                        and_bool(
                            builder,
                            builder.equal(builder.field(builder.use("wanted_descriptor"), "n"), number(builder, 1)),
                            and_bool(
                                builder,
                                builder.not_(builder.field(builder.use("wanted_descriptor"), "mat")),
                                builder.not_(
                                    builder.equal(
                                        builder.field(builder.use("wanted_descriptor"), "kind"), builder.string("bool")
                                    )
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        out,
        "host_arguments_text",
        builder.list_type(object_type(builder, "argument_descriptor_union")),
        string_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_arguments_text",
        body(
            builder,
            builder.let("texts", builder.list_new(string_type(builder))),
            builder.foreach(
                builder.use("arg"),
                "argument_descriptor",
                push(
                    builder,
                    builder.use("texts"),
                    builder.match_of(
                        builder.use("argument_descriptor"),
                        "descriptor",
                        None,
                        builder.entry(
                            "typed",
                            builder.concatenate(
                                builder.if_else(
                                    builder.field(builder.use("descriptor"), "mat"),
                                    builder.string_constant("m"),
                                    host_call(
                                        builder, "host_variable_code", builder.field(builder.use("descriptor"), "kind")
                                    ),
                                ),
                                to_string(builder, builder.field(builder.use("descriptor"), "n")),
                            ),
                        ),
                        builder.entry("number", builder.string_constant("number")),
                    ),
                ),
            ),
            builder.return_(builder.join(builder.use("texts"), ", ")),
        ),
    )
    self_type(
        builder,
        out,
        "type_builtin",
        builder.concatenate(builder.string("glsl builtin "), inner_field(builder, "name")),
        builder.aspect_dispatch(
            lower_use(builder, "aspect_builtin_id"), aspect_id(builder, "function"), aspect_id(builder, "bind")
        ),
        target_builder.no_cast_from(builder),
        target_builder.cast_from_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_builtin"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_builtin", "name"),
                        inner_field(builder, "name"),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("type_builtin"),
            object_type(builder, "aspect_builtin"),
            builder.entry("name", inner_field(builder, "name")),
        )
    )
    target_builder.define_empty_binding(builder, out, "glsl_empty_binding", "glsl empty value binding")
    out.append(
        builder.implement_interface(
            builder.use("type_builtin"),
            builder.module_builder.eval_aspect_bind(),
            builder.entry("bind", target_builder.bind_empty(builder, "glsl_empty_binding")),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("type_builtin"),
            aspect_interface(builder, "function"),
            builder.entry(
                "call",
                body(
                    builder,
                    builder.let("module", _current_module(builder)),
                    builder.let("elements", _elements_unwrapped(builder, argument(builder, "argument"))),
                    builder.let(
                        "descriptors", builder.list_new(lowered_object_type(builder, "argument_descriptor_union"))
                    ),
                    # every argument is checked before any failure leaves: the errors of all of them are the call's
                    *target_builder.parts_each(
                        builder,
                        target_builder.fail_return(builder),
                        "builtin_descriptor",
                        lambda part: builder.foreach(
                            builder.use("elements"),
                            "element",
                            part.block(
                                builder.if_only(
                                    builder.not_(code_value_has_value(builder, builder.use("element"))),
                                    part.fail("argument has no value"),
                                ),
                                builder.let("argument_type", code_value_value_type(builder, builder.use("element"))),
                                builder.if_else(
                                    or_bool(
                                        builder,
                                        has_aspect(
                                            builder, xx(builder), builder.use("argument_type"), "aspect_glsl_type"
                                        ),
                                        has_aspect(
                                            builder, xx(builder), builder.use("argument_type"), "aspect_global_type"
                                        ),
                                    ),
                                    builder.sequence(
                                        builder.let(
                                            "base_type",
                                            builder.if_else(
                                                has_aspect(
                                                    builder,
                                                    xx(builder),
                                                    builder.use("argument_type"),
                                                    "aspect_global_type",
                                                ),
                                                aspect_call(
                                                    builder,
                                                    xx(builder),
                                                    builder.use("argument_type"),
                                                    "aspect_global_type",
                                                    "base",
                                                ),
                                                builder.use("argument_type"),
                                            ),
                                        ),
                                        push(
                                            builder,
                                            builder.use("descriptors"),
                                            builder.call(
                                                builder.lower_use("argument_descriptor_typed"),
                                                _description_of(builder, xx(builder), builder.use("base_type")),
                                            ),
                                        ),
                                    ),
                                    builder.if_else(
                                        has_aspect_type(
                                            builder,
                                            xx(builder),
                                            builder.use("argument_type"),
                                            builder.eval_builtin("aspect_bool_const"),
                                        ),
                                        push(
                                            builder,
                                            builder.use("descriptors"),
                                            builder.call(
                                                builder.lower_use("argument_descriptor_typed"),
                                                builder.record(
                                                    builder.entry("kind", builder.string_constant("bool")),
                                                    builder.entry("n", builder.int_of(1)),
                                                    builder.entry("mat", bool_false(builder)),
                                                ),
                                            ),
                                        ),
                                        builder.if_else(
                                            is_const(builder, xx(builder), builder.use("argument_type")),
                                            push(
                                                builder,
                                                builder.use("descriptors"),
                                                builder.call(
                                                    builder.lower_use("argument_descriptor_number"), builder.tuple()
                                                ),
                                            ),
                                            part.fail(
                                                builder.concatenate(
                                                    builder.string("glsl: "),
                                                    type_description(builder, builder.use("argument_type")),
                                                    builder.string(" is not a glsl value"),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "signatures",
                        builder.call_method(
                            builder.lower_use("builtin_signatures"), "get", inner_field(builder, "name")
                        ),
                    ),
                    count_let(builder, "descriptor_count"),
                    count_loop(builder, "descriptor_count", builder.use("descriptors")),
                    builder.let(
                        "chosen", builder.record(builder.entry("value", builder.option_none(string_type(builder))))
                    ),
                    builder.foreach(
                        builder.use("signatures"),
                        "signature",
                        builder.sequence(
                            builder.let("parts", host_call(builder, "host_split", builder.use("signature"))),
                            count_let(builder, "part_count"),
                            count_loop(builder, "part_count", builder.use("parts")),
                            builder.if_only(
                                builder.equal(
                                    builder.field(builder.use("part_count"), "value"),
                                    builder.module_builder.operator_add(
                                        builder.field(builder.use("descriptor_count"), "value"), number(builder, 1)
                                    ),
                                ),
                                builder.sequence(
                                    builder.let("ok", builder.record(builder.entry("value", bool_true(builder)))),
                                    builder.let("i", builder.record(builder.entry("value", builder.int_of(0)))),
                                    builder.foreach(
                                        builder.use("parts"),
                                        "part_descriptor",
                                        builder.sequence(
                                            builder.if_only(
                                                builder.module_builder.operator_gt(
                                                    builder.field(builder.use("i"), "value"), number(builder, 0)
                                                ),
                                                builder.sequence(
                                                    builder.let(
                                                        "wanted_descriptor",
                                                        host_call(
                                                            builder,
                                                            "host_parse_description",
                                                            builder.use("part_descriptor"),
                                                        ),
                                                    ),
                                                    builder.let(
                                                        "j",
                                                        builder.record(builder.entry("value", builder.int_of(1))),
                                                    ),
                                                    builder.foreach(
                                                        builder.use("descriptors"),
                                                        "argument_descriptor",
                                                        builder.sequence(
                                                            builder.if_only(
                                                                and_bool(
                                                                    builder,
                                                                    builder.equal(
                                                                        builder.field(
                                                                            builder.use("j"),
                                                                            "value",
                                                                        ),
                                                                        builder.field(
                                                                            builder.use("i"),
                                                                            "value",
                                                                        ),
                                                                    ),
                                                                    builder.not_(
                                                                        host_call_record(
                                                                            builder,
                                                                            "host_description_match",
                                                                            builder.entry(
                                                                                "want",
                                                                                builder.use("wanted_descriptor"),
                                                                            ),
                                                                            builder.entry(
                                                                                "have",
                                                                                builder.use("argument_descriptor"),
                                                                            ),
                                                                        )
                                                                    ),
                                                                ),
                                                                builder.module_builder.set(
                                                                    builder.field(builder.use("ok"), "value"),
                                                                    bool_false(builder),
                                                                ),
                                                            ),
                                                            builder.increment(builder.field(builder.use("j"), "value")),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                            builder.increment(builder.field(builder.use("i"), "value")),
                                        ),
                                    ),
                                    builder.if_only(
                                        and_bool(
                                            builder,
                                            builder.field(builder.use("ok"), "value"),
                                            builder.not_(builder.field(builder.use("chosen"), "value", "is_some")),
                                        ),
                                        builder.module_builder.set(
                                            builder.field(builder.use("chosen"), "value"),
                                            builder.option_some(string_type(builder), builder.use("signature")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("chosen"), "value", "is_some")),
                        return_method(
                            builder,
                            error_code_value(
                                builder,
                                loc(builder),
                                builder.concatenate(
                                    builder.string("glsl: no overload of "),
                                    inner_field(builder, "name"),
                                    builder.string(" takes ("),
                                    host_call(builder, "host_arguments_text", builder.use("descriptors")),
                                    builder.string(")"),
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "parts",
                        host_call(builder, "host_split", builder.field(builder.use("chosen"), "value", "value")),
                    ),
                    builder.let("out", instructions_new(builder)),
                    # the tuple's own code first (a literal's parts arrive code-free, their code hoisted into the
                    # literal's)
                    _append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "argument"))),
                    builder.let("expressions", builder.list_new(string_type(builder))),
                    builder.let("i", builder.record(builder.entry("value", builder.int_of(0)))),
                    builder.let(
                        "return_type", builder.record(builder.entry("value", builder.option_type_lowered_none()))
                    ),
                    # every argument is converted before any failure leaves: the errors of all of them are the call's
                    *target_builder.parts_each(
                        builder,
                        target_builder.fail_return(builder),
                        "builtin_operand",
                        lambda part: builder.foreach(
                            builder.use("parts"),
                            "part_descriptor",
                            builder.sequence(
                                builder.let(
                                    "parameter_type",
                                    _type_of(
                                        builder,
                                        host_call(builder, "host_parse_description", builder.use("part_descriptor")),
                                    ),
                                ),
                                builder.if_only(
                                    builder.equal(builder.field(builder.use("i"), "value"), number(builder, 0)),
                                    builder.module_builder.set(
                                        builder.field(builder.use("return_type"), "value"),
                                        builder.option_type_lowered_some(builder.use("parameter_type")),
                                    ),
                                ),
                                builder.if_only(
                                    builder.module_builder.operator_gt(
                                        builder.field(builder.use("i"), "value"), number(builder, 0)
                                    ),
                                    builder.sequence(
                                        builder.let("j", builder.record(builder.entry("value", builder.int_of(1)))),
                                        builder.foreach(
                                            builder.use("elements"),
                                            "element",
                                            builder.sequence(
                                                builder.if_only(
                                                    builder.equal(
                                                        builder.field(builder.use("j"), "value"),
                                                        builder.field(builder.use("i"), "value"),
                                                    ),
                                                    part.block(
                                                        builder.let(
                                                            "element_value",
                                                            target_builder.unwrap_or(
                                                                builder,
                                                                _operand_eresult(
                                                                    builder,
                                                                    builder.use("parameter_type"),
                                                                    builder.use("element"),
                                                                ),
                                                                part.fail,
                                                            ),
                                                        ),
                                                        _append_code(
                                                            builder,
                                                            builder.use("out"),
                                                            code_value_code(builder, builder.use("element_value")),
                                                        ),
                                                        push(
                                                            builder,
                                                            builder.use("expressions"),
                                                            _glsl_value_expression(
                                                                builder, builder.use("element_value")
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                                builder.increment(builder.field(builder.use("j"), "value")),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.increment(builder.field(builder.use("i"), "value")),
                            ),
                        ),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            host_call_record(
                                builder,
                                "host_statement",
                                builder.entry("module", builder.use("module")),
                                builder.entry("out", builder.use("out")),
                                builder.entry("type", builder.field(builder.use("return_type"), "value", "value")),
                                builder.entry(
                                    "expr",
                                    builder.concatenate(
                                        inner_field(builder, "name"),
                                        builder.string("("),
                                        builder.join(builder.use("expressions"), ", "),
                                        builder.string(")"),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            builder.entry("exception_type", builder.option_type_lowered_none()),
        )
    )


# The target's layers as modules (`module(builder, part)`): "types" the type objects, hooks and host functions;
# "host" the host-facing level over them (importing the types module as `type_stage`); the target module imports the
# host module as `type_stage` and builds the exported surface.
TYPES_FILE = "glsl_es_3_00_types.atz"
HOST_FILE = "glsl_es_3_00_host.atz"


def module(builder, part="target"):
    """The target module (`part` "target"), or its layer module `part` ("types": `TYPES_FILE`, "host":
    `HOST_FILE`)."""
    core_statements = []
    core_statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, core_statements)
    core_statements.append(builder.let("errs", builder.import_local("errs", errs.FILE)))
    core_statements.append(builder.let("definer", builder.define()))
    # A builtin call argument's descriptor: a glsl type's descriptor, or a numeric constant (any non-bool scalar).
    core_statements.append(
        builder.let("argument_descriptor_union", builder.call_method_no_argument(builder.use("definer"), "union"))
    )
    for name, tag, type_ref in [
        ("argument_descriptor_typed", "typed", _description_type(builder)),
        ("argument_descriptor_number", "number", builder.tuple()),
    ]:
        core_statements.append(
            builder.let(
                name,
                builder.call_method(
                    builder.use("argument_descriptor_union"),
                    "variant",
                    builder.record(builder.entry("tag", builder.string(tag)), builder.entry("type_ref", type_ref)),
                ),
            )
        )
    core_statements.append(builder.option_type_let())
    _define_data(builder, core_statements)
    _define_helpers(builder, core_statements)
    _define_arithmetic(builder, core_statements)
    _define_types(builder, core_statements)
    _conversion_methods(builder, core_statements)
    _define_struct(builder, core_statements)
    _define_references(builder, core_statements)
    _define_module(builder, core_statements)
    _define_target(builder, core_statements)
    _define_hooks(builder, core_statements)
    _define_builtins(builder, core_statements)
    _function_definition(
        builder,
        core_statements,
        "core_function",
        builder.record(
            builder.entry("parameters", builder.list_type(eval_type(builder))),
            builder.entry("return_type", eval_type(builder)),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        core_statements,
        "core_function",
        body(
            builder,
            builder.return_(
                construct(
                    builder,
                    "type_function",
                    builder.entry("parameters", argument(builder, "parameters")),
                    builder.entry("return_type", argument(builder, "return_type")),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        core_statements,
        "core_struct",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("fields", builder.map_type(builder.module_builder.types_constkey(), eval_type(builder))),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        core_statements,
        "core_struct",
        body(
            builder,
            builder.let("names", builder.list_new(builder.module_builder.types_constkey())),
            builder.foreach(
                argument(builder, "fields"),
                "entry",
                push(builder, builder.use("names"), builder.field(builder.use("entry"), "key")),
            ),
            builder.let("keys", builder.call(builder.eval_builtin("constkeys_canonical"), builder.use("names"))),
            builder.let("elements", builder.list_new(eval_type(builder))),
            builder.foreach(
                builder.use("keys"),
                "key",
                push(
                    builder,
                    builder.use("elements"),
                    builder.call_method(argument(builder, "fields"), "get", builder.use("key")),
                ),
            ),
            builder.return_(
                construct(
                    builder,
                    "type_struct",
                    builder.entry("id", target_builder.fresh_unique(builder)),
                    builder.entry("name", argument(builder, "name")),
                    builder.entry("keys", builder.use("keys")),
                    builder.entry("elements", builder.use("elements")),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        core_statements,
        "core_description",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("type", eval_type(builder))),
        _description_type(builder),
    )
    function_implementation(
        builder,
        core_statements,
        "core_description",
        body(builder, builder.return_(_description_of(builder, xx(builder), argument(builder, "type")))),
    )
    core_statements.append(builder.let("glsl_new_definition", builder.define_function(builder.use("definer"), "glsl")))
    core_statements.append(
        builder.function_implementation(
            builder.use("glsl_new_definition"),
            builder.tuple(),
            builder.option_type_some(object_type(builder, "glsl_module")),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    builder.let(
                        "new_module",
                        construct(
                            builder,
                            "glsl_module",
                            builder.entry("counter", number(builder, 0)),
                            builder.entry("xx", builder.option_none(builder.types_expr_context())),
                            builder.entry("declarations", builder.list_new(string_type(builder))),
                            builder.entry("functions", builder.list_new(string_type(builder))),
                            builder.entry("labels", builder.list_new(lowered_object_type(builder, "glsl_label"))),
                            builder.entry("defs", builder.list_new(lowered_object_type(builder, "glsl_definition"))),
                        ),
                    ),
                    builder.let(
                        "target", construct(builder, "glsl_target", builder.entry("module", builder.use("new_module")))
                    ),
                    builder.let("vx", builder.call(builder.eval_builtin("eval_context"), builder.tuple())),
                    builder.let(
                        "scope",
                        builder.call(
                            builder.eval_builtin("scope"),
                            builder.record(
                                builder.entry("vx", builder.use("vx")),
                                builder.entry(
                                    "entries",
                                    builder.map_new(
                                        builder.module_builder.types_constkey(), builder.module_builder.eval_binding()
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "context",
                        builder.call(
                            builder.eval_builtin("expr_context"),
                            builder.record(
                                builder.entry("scope", builder.use("scope")),
                                builder.entry(
                                    "target",
                                    builder.module_builder.as_(
                                        builder.use("target"), builder.module_builder.eval_target()
                                    ),
                                ),
                                builder.entry("vx", builder.use("vx")),
                                builder.entry("exception_type", builder.module_builder.option_none_type()),
                            ),
                        ),
                    ),
                    builder.call_method(builder.use("new_module"), "set_xx", builder.use("context")),
                    builder.return_(builder.use("new_module")),
                )
            ),
        )
    )
    core_statements.append(builder.finish(builder.use("definer")))
    definitions = []
    definitions.append(builder.entry("new", builder.field(builder.use("glsl_new_definition"), "func")))
    definitions.append(builder.entry("module_type", object_type(builder, "glsl_module")))
    definitions.append(builder.entry("function", builder.use("core_function")))
    definitions.append(builder.entry("description", builder.use("core_description")))
    definitions.append(builder.entry("struct", builder.use("core_struct")))
    definitions.append(builder.entry("field_type", object_type(builder, "glsl_block_field")))
    definitions.append(builder.entry("field_new", builder.field(builder.use("glsl_block_field"), "new")))
    for object_name in [
        "type_scalar",
        "type_vector",
        "type_matrix",
        "type_void",
        "type_sampler",
        "type_global",
        "type_block",
        "type_builtin",
    ]:
        definitions.append(builder.entry(object_name + "_new", builder.field(builder.use(object_name), "new")))
    for kind in DECLARATION_KINDS:
        definitions.append(builder.entry("core_" + kind, builder.use("core_" + kind)))
    core_statements.append(builder.return_(builder.record(*definitions)))
    if part == "types":
        return core_statements

    # The type objects and hooks are made at the stage above: lowered, their constructors (callable types) are the
    # functions this host-facing level calls (`lty`, `mk_arg`); at one level a constructor is a type, not callable.
    host_statements = []
    host_statements.append(builder.let("type_stage", builder.import_local("type_stage", TYPES_FILE)))
    exported = []
    for kind in KINDS:
        exported.append(kind)
        host_statements.append(
            builder.let(
                kind,
                lowered_type_instance(
                    builder, "type_scalar", builder.record(builder.entry("kind", builder.string(kind)))
                ),
            )
        )
        for size in range(2, 5):
            name = ("" if kind == "float" else kind[0]) + "vec" + str(size)
            exported.append(name)
            host_statements.append(
                builder.let(
                    name,
                    lowered_type_instance(
                        builder,
                        "type_vector",
                        builder.record(
                            builder.entry("kind", builder.string(kind)), builder.entry("n", builder.int_of(size))
                        ),
                    ),
                )
            )
    for size in range(2, 5):
        exported.append("mat" + str(size))
        host_statements.append(
            builder.let(
                "mat" + str(size),
                lowered_type_instance(builder, "type_matrix", builder.record(builder.entry("n", builder.int_of(size)))),
            )
        )
    exported.append("void")
    host_statements.append(builder.let("void", lowered_type_instance(builder, "type_void", builder.tuple())))
    exported.append("sampler2D")
    host_statements.append(builder.let("sampler2D", lowered_type_instance(builder, "type_sampler", builder.tuple())))
    exported.extend(DECLARATION_KINDS)
    host_statements.append(builder.let("definer", builder.define()))
    builtins = []
    for row in BUILTINS:
        builtins.append(
            builder.entry(
                row[0],
                target_builder.lower_wrapper(
                    builder,
                    lowered_type_instance(
                        builder, "type_builtin", builder.record(builder.entry("name", builder.string(row[0])))
                    ),
                ),
            )
        )
    host_statements.append(builder.let("builtin_values", builder.record(*builtins)))
    host_statements.append(builder.option_type_let())
    host_statements.append(builder.let("module_object", builder.define_object(builder.use("definer"), "glsl module")))
    host_statements.append(
        builder.object_implementation(
            builder.use("module_object"),
            builder.record(builder.entry("module", builder.field(builder.use("type_stage"), "module_type"))),
        )
    )
    host_statements.append(
        builder.method_implementation(
            builder.use("module_object"),
            "render",
            builder.tuple(),
            builder.option_type_some(_render_type(builder)),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "module"), "render", builder.tuple())),
        )
    )
    host_statements.append(
        builder.method_implementation(
            builder.use("module_object"),
            "module",
            builder.tuple(),
            builder.option_type_some(builder.field(builder.use("type_stage"), "module_type")),
            builder.module_builder.option_none_type(),
            builder.stage(inner_field(builder, "module")),
        ),
    )
    host_statements.append(
        builder.method_implementation(
            builder.use("module_object"),
            "declaration_text",
            string_type(builder),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "module"), "declaration_text", builder.use("arg"))),
        )
    )
    _declaration_functions(builder, host_statements)
    host_statements.append(builder.let("glsl_new_definition", builder.define_function(builder.use("definer"), "glsl")))
    host_statements.append(
        builder.function_implementation(
            builder.use("glsl_new_definition"),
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
                            builder.call(builder.field(builder.lower_use("type_stage"), "new"), builder.tuple()),
                        )
                    ),
                )
            ),
        )
    )
    host_statements.append(builder.finish(builder.use("definer")))
    host_definitions = []
    host_definitions.append(builder.entry("new", builder.field(builder.use("glsl_new_definition"), "func")))
    host_definitions.append(builder.entry("module_type", builder.field(builder.use("module_object"), "type")))
    for name in ["function", "description", "struct", "field_type", "field_new"]:
        host_definitions.append(builder.entry(name, builder.field(builder.use("type_stage"), name)))
    for name in exported:
        host_definitions.append(builder.entry(name, builder.use(name)))
    host_definitions.append(builder.entry("builtins", builder.use("builtin_values")))
    host_statements.append(builder.return_(builder.record(*host_definitions)))
    if part == "host":
        return host_statements

    top = []
    top.append(builder.let("type_stage", builder.import_local("type_stage", HOST_FILE)))
    exports = []
    for name in [
        "new",
        "module_type",
        "function",
        "description",
        "struct",
        "field_type",
        "field_new",
        "builtins",
    ]:
        exports.append(builder.entry(name, builder.field(builder.use("type_stage"), name)))
    for name in exported:
        exports.append(builder.entry(name, builder.field(builder.use("type_stage"), name)))
    top.append(builder.return_(builder.record(*exports)))
    return top


def _define_data(builder, out):
    define_interface(builder, out, "glsl_block_field_interface")
    define_object(
        builder,
        out,
        "glsl_block_field",
        "glsl block field",
        builder.record(
            builder.entry("key", builder.module_builder.types_constkey()), builder.entry("type", eval_type(builder))
        ),
    )
    accessor(builder, out, "glsl_block_field", "key", builder.module_builder.types_constkey())
    accessor(builder, out, "glsl_block_field", "type", eval_type(builder))
    define_interface(builder, out, "aspect_glsl_type", builder.entry("ir", string_type(builder)))
    define_interface(builder, out, "aspect_scalar", builder.entry("kind", string_type(builder)))
    define_interface(
        builder,
        out,
        "aspect_vector",
        builder.entry("kind", string_type(builder)),
        builder.entry("n", int_type(builder)),
    )
    define_interface(builder, out, "aspect_matrix", builder.entry("n", int_type(builder)))
    define_interface(builder, out, "aspect_void")
    define_interface(builder, out, "aspect_sampler")
    define_interface(
        builder,
        out,
        "aspect_struct",
        builder.entry("id", target_builder.unique_type(builder)),
        builder.entry("name", string_type(builder)),
        builder.entry("keys", builder.list_type(builder.module_builder.types_constkey())),
        builder.entry("elements", builder.list_type(eval_type(builder))),
    )
    define_interface(
        builder,
        out,
        "aspect_function_type",
        builder.entry("parameters", builder.list_type(eval_type(builder))),
        builder.entry("return_type", eval_type(builder)),
    )
    define_interface(
        builder,
        out,
        "aspect_global_type",
        builder.entry("name", string_type(builder)),
        builder.entry("base", eval_type(builder)),
    )
    define_interface(
        builder,
        out,
        "aspect_block",
        builder.entry("fields", builder.list_type(object_type(builder, "glsl_block_field"))),
        builder.entry("name", string_type(builder)),
    )
    define_interface(builder, out, "aspect_builtin", builder.entry("name", string_type(builder)))
    for object_name in ["glsl_instruction", "glsl_label", "glsl_module"]:
        define_interface(builder, out, object_name + "_interface")
    option_string = builder.call(builder.module_builder.types_option(), string_type(builder))
    # A body statement (glsl_flow.py: what `label` and `value` are per `kind`).
    define_object(
        builder,
        out,
        "glsl_instruction",
        "glsl statement",
        builder.record(
            builder.entry("kind", string_type(builder)),
            builder.entry("text", string_type(builder)),
            builder.entry("label", option_string),
            builder.entry("value", option_string),
            builder.entry("writes", builder.list_type(string_type(builder))),
        ),
    )
    for field, type_ in [
        ("kind", string_type(builder)),
        ("text", string_type(builder)),
        ("label", option_string),
        ("value", option_string),
        ("writes", builder.list_type(string_type(builder))),
    ]:
        accessor(builder, out, "glsl_instruction", field, type_)
    define_object(
        builder,
        out,
        "glsl_label",
        "glsl block label",
        builder.record(builder.entry("key", builder.types_jump_key()), builder.entry("name", string_type(builder))),
    )
    accessor(builder, out, "glsl_label", "key", builder.types_jump_key())
    accessor(builder, out, "glsl_label", "name", string_type(builder))
    define_object(
        builder,
        out,
        "glsl_code",
        "glsl code",
        builder.record(builder.entry("instructions", instructions_type(builder))),
    )
    out.append(
        builder.implement_interface(builder.use("glsl_code"), builder.module_builder.builtin("eval", "code_dyn"))
    )
    method(
        builder,
        out,
        "glsl_code",
        "instructions",
        builder.tuple(),
        instructions_type(builder),
        inner_field(builder, "instructions"),
    )
    define_object(
        builder,
        out,
        "glsl_value",
        "glsl value",
        builder.record(
            builder.entry("type", eval_type(builder)),
            builder.entry("expr", string_type(builder)),
            builder.entry("temp", bool_type(builder)),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("glsl_value"),
            builder.field(builder.use("values"), "retag"),
            builder.entry(
                "retag",
                construct(
                    builder,
                    "glsl_value",
                    builder.entry("type", builder.use("arg")),
                    builder.entry("expr", inner_field(builder, "expr")),
                    builder.entry("temp", inner_field(builder, "temp")),
                ),
            ),
        )
    )
    accessor(builder, out, "glsl_value", "expr", string_type(builder))
    accessor(builder, out, "glsl_value", "type", eval_type(builder))
    accessor(builder, out, "glsl_value", "temp", bool_type(builder))
    out.append(
        builder.implement_interface(
            builder.use("glsl_value"),
            builder.module_builder.eval_value(),
            builder.entry("type", inner_field(builder, "type")),
            builder.entry("artifact_exporter", target_builder.artifact_exporter_implementation(builder, "glsl_value")),
        )
    )
    target_builder.define_record(
        builder,
        out,
        "glsl_definition",
        "glsl definition",
        [("id", target_builder.unique_type(builder)), ("ref", target_builder.string_type(builder))],
    )
    define_object(
        builder,
        out,
        "glsl_module",
        "glsl module",
        builder.record(
            builder.entry("counter", int_type(builder)),
            builder.entry("xx", builder.call(builder.module_builder.types_option(), builder.types_expr_context())),
            builder.entry("declarations", builder.list_type(string_type(builder))),
            builder.entry("functions", builder.list_type(string_type(builder))),
            builder.entry("labels", builder.list_type(object_type(builder, "glsl_label"))),
            builder.entry("defs", builder.list_type(object_type(builder, "glsl_definition"))),
        ),
    )
    define_object(
        builder, out, "glsl_target", "glsl target", builder.record(builder.entry("module", _glsl_module_type(builder)))
    )
    accessor(builder, out, "glsl_target", "module", _glsl_module_type(builder))
    define_object(
        builder,
        out,
        "glsl_binding",
        "glsl binding",
        builder.record(builder.entry("type", eval_type(builder)), builder.entry("name", string_type(builder))),
    )
    out.append(
        builder.implement_interface(
            builder.use("glsl_binding"),
            builder.module_builder.eval_binding(),
            builder.entry(
                "use",
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        argument(builder, "code"),
                        _glsl_value_new(builder, inner_field(builder, "type"), inner_field(builder, "name")),
                    ),
                ),
            ),
            builder.entry("drop", binding_drop_body(builder)),
            builder.entry("fork", outer(builder)),
            builder.entry("merge", builder.eresult_ok(builder.module_builder.eval_binding(), outer(builder))),
        )
    )
    define_object(
        builder, out, "type_scalar", "glsl scalar type", builder.record(builder.entry("kind", string_type(builder)))
    )
    define_object(
        builder,
        out,
        "type_vector",
        "glsl vector type",
        builder.record(builder.entry("kind", string_type(builder)), builder.entry("n", int_type(builder))),
    )
    define_object(
        builder, out, "type_matrix", "glsl matrix type", builder.record(builder.entry("n", int_type(builder)))
    )
    define_object(builder, out, "type_void", "glsl void type", builder.tuple())
    define_object(builder, out, "type_sampler", "glsl sampler type", builder.tuple())
    # A user struct: `id` its identity, `name` the hint its module mints the declaration's name from (glsl_module.ir).
    define_object(
        builder,
        out,
        "type_struct",
        "glsl struct type",
        builder.record(
            builder.entry("id", target_builder.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("keys", builder.list_type(builder.module_builder.types_constkey())),
            builder.entry("elements", builder.list_type(eval_type(builder))),
        ),
    )
    define_object(
        builder,
        out,
        "type_function",
        "glsl function type",
        builder.record(
            builder.entry("parameters", builder.list_type(eval_type(builder))),
            builder.entry("return_type", eval_type(builder)),
        ),
    )
    define_object(
        builder,
        out,
        "type_global",
        "glsl global type",
        builder.record(builder.entry("name", string_type(builder)), builder.entry("base", eval_type(builder))),
    )
    define_object(
        builder,
        out,
        "type_block",
        "glsl uniform block type",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("reference", string_type(builder)),
            builder.entry("fields", builder.list_type(object_type(builder, "glsl_block_field"))),
        ),
    )
    define_object(
        builder,
        out,
        "type_builtin",
        "glsl builtin function",
        builder.record(builder.entry("name", string_type(builder))),
    )
    for object_name in ["glsl_instruction", "glsl_label", "glsl_module", "glsl_block_field"]:
        marker_type(
            builder,
            out,
            object_name,
            object_name,
            object_name + "_interface",
            builder.aspect_dispatch(lower_use(builder, object_name + "_interface_id")),
        )
        out.append(
            builder.implement_interface(builder.use(object_name), object_type(builder, object_name + "_interface"))
        )


def _define_helpers(builder, out):
    _function_definition(
        builder,
        out,
        "host_string_from_utf8",
        builder.list_type(builder.module_builder.types_byte()),
        string_type(builder),
    )
    _function_definition(builder, out, "host_instructions", code_type(builder), instructions_type(builder))
    _function_definition(builder, out, "host_code", instructions_type(builder), code_type(builder))
    out.append(
        builder.let("host_append_definition", builder.define_function(builder.use("definer"), "glsl.host_append"))
    )
    out.append(builder.let("host_append", builder.field(builder.use("host_append_definition"), "func")))
    builder.function_signatures["host_append"] = [
        builder.record(builder.entry("out", instructions_type(builder)), builder.entry("code", code_type(builder))),
        builder.option_type_none(),
        builder.option_type_none(),
    ]
    _function_definition(
        builder,
        out,
        "host_is_glsl",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("cv", code_value_type(builder))),
        bool_type(builder),
    )
    _function_definition(
        builder,
        out,
        "host_ir",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("type", eval_type(builder))),
        string_type(builder),
    )
    _function_definition(
        builder,
        out,
        "host_description",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("type", eval_type(builder))),
        _description_type(builder),
    )
    _function_definition(builder, out, "host_type_of", _description_type(builder), eval_type(builder))
    _function_definition(builder, out, "host_parse_description", string_type(builder), _description_type(builder))
    _function_definition(builder, out, "host_split", string_type(builder), builder.list_type(string_type(builder)))
    _function_definition(builder, out, "host_float_literal", builder.types_double(), string_type(builder))
    _function_definition(
        builder,
        out,
        "host_operand",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_operand")
    _function_definition(
        builder,
        out,
        "host_constant_string",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("cv", code_value_type(builder))),
        string_type(builder),
    )
    _function_definition(
        builder,
        out,
        "host_statement",
        builder.record(
            builder.entry("module", _glsl_module_type(builder)),
            builder.entry("out", instructions_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("expr", string_type(builder)),
        ),
        code_value_type(builder),
    )
    _function_definition(
        builder,
        out,
        "host_arithmetic",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _glsl_module_type(builder)),
            builder.entry("operator", string_type(builder)),
            builder.entry("self", eval_type(builder)),
            builder.entry("left", code_value_type(builder)),
            builder.entry("right", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_arithmetic")
    _function_definition(
        builder,
        out,
        "host_unsigned_shift_right",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _glsl_module_type(builder)),
            builder.entry("self", eval_type(builder)),
            builder.entry("left", code_value_type(builder)),
            builder.entry("right", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_unsigned_shift_right")
    _function_definition(
        builder,
        out,
        "host_logic",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _glsl_module_type(builder)),
            builder.entry("operator", string_type(builder)),
            builder.entry("self", eval_type(builder)),
            builder.entry("left", code_value_type(builder)),
            builder.entry("right", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_logic")
    _function_definition(
        builder,
        out,
        "host_compare",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _glsl_module_type(builder)),
            builder.entry("operator", string_type(builder)),
            builder.entry("self", eval_type(builder)),
            builder.entry("left", code_value_type(builder)),
            builder.entry("right", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_compare")
    _function_definition(
        builder,
        out,
        "host_unary_operator",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _glsl_module_type(builder)),
            builder.entry("operator", string_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("operand", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_unary_operator")
    _function_definition(
        builder,
        out,
        "host_glsl_value",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("cv", code_value_type(builder))),
        code_value_type(builder),
    )
    _function_definition(
        builder,
        out,
        "host_construct",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("module", _glsl_module_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("argument", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "host_construct")
    _function_definition(
        builder,
        out,
        "host_components",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("type", eval_type(builder))),
        int_type(builder),
    )
    _function_definition(
        builder,
        out,
        "host_elements",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        builder.list_type(builder.module_builder.types_code_value()),
    )
    function_fails(builder, "host_elements")
    function_implementation(
        builder,
        out,
        "host_elements",
        body(
            builder,
            builder.let("elements", builder.list_new(builder.module_builder.types_code_value())),
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "cv"))),
                fail_error(builder, loc(builder), "argument has no value"),
            ),
            builder.let(
                "tuple_parts", target_builder.tuple_parts(builder, xx(builder), loc(builder), argument(builder, "cv"))
            ),
            builder.if_else(
                builder.field(builder.use("tuple_parts"), "is_some"),
                # every element is taken before any failure leaves: the errors of all of them are the tuple's
                builder.sequence(
                    *target_builder.parts_each(
                        builder,
                        _fail_function(builder),
                        "host_element",
                        lambda part: builder.foreach(
                            builder.field(builder.use("tuple_parts"), "value"),
                            "element_result",
                            part.block(
                                push(
                                    builder,
                                    builder.use("elements"),
                                    target_builder.unwrap_or(builder, builder.use("element_result"), part.fail),
                                )
                            ),
                        ),
                    ),
                ),
                push(builder, builder.use("elements"), argument(builder, "cv")),
            ),
            builder.return_(builder.use("elements")),
        ),
    )

    function_implementation(
        builder,
        out,
        "host_instructions",
        body(
            builder,
            builder.return_(
                builder.match_of(
                    builder.use("arg"),
                    "code",
                    None,
                    builder.entry("none", instructions_new(builder)),
                    builder.entry(
                        "target",
                        builder.match_eresult(
                            builder.call_method(builder.use("code"), "cast", lowered_object_type(builder, "glsl_code")),
                            "cast_code",
                            builder.call_method(builder.use("cast_code"), "instructions", builder.tuple()),
                            builder.module_builder.panic(builder.string("glsl: code belongs to another target")),
                        ),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_code",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct_with(
                        builder, "glsl_code", builder.record(builder.entry("instructions", builder.use("arg")))
                    ),
                    code_type(builder),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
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
        out,
        "host_is_glsl",
        body(
            builder,
            builder.return_(
                builder.if_else(
                    code_value_has_value(builder, argument(builder, "cv")),
                    has_aspect(
                        builder,
                        xx(builder),
                        code_value_value_type(builder, argument(builder, "cv")),
                        "aspect_glsl_type",
                    ),
                    builder.boolean(False),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_ir",
        body(
            builder,
            builder.let(
                "type_aspect",
                aspect_lookup(
                    builder, xx(builder), argument(builder, "type"), lowered_object_type(builder, "aspect_glsl_type")
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("type_aspect"), "is_some")),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("glsl: not a glsl type: "), type_description(builder, argument(builder, "type"))
                    )
                ),
            ),
            builder.return_(
                interface_call_no_argument(
                    builder,
                    lowered_object_type(builder, "aspect_glsl_type"),
                    "ir",
                    builder.field(builder.use("type_aspect"), "value"),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_description",
        body(
            builder,
            builder.if_only(
                has_aspect(builder, xx(builder), argument(builder, "type"), "aspect_scalar"),
                return_method(
                    builder,
                    builder.record(
                        builder.entry(
                            "kind",
                            aspect_call(builder, xx(builder), argument(builder, "type"), "aspect_scalar", "kind"),
                        ),
                        builder.entry("n", builder.int_of(1)),
                        builder.entry("mat", bool_false(builder)),
                    ),
                ),
            ),
            builder.if_only(
                has_aspect(builder, xx(builder), argument(builder, "type"), "aspect_vector"),
                return_method(
                    builder,
                    builder.record(
                        builder.entry(
                            "kind",
                            aspect_call(builder, xx(builder), argument(builder, "type"), "aspect_vector", "kind"),
                        ),
                        builder.entry(
                            "n", aspect_call(builder, xx(builder), argument(builder, "type"), "aspect_vector", "n")
                        ),
                        builder.entry("mat", bool_false(builder)),
                    ),
                ),
            ),
            builder.if_only(
                has_aspect(builder, xx(builder), argument(builder, "type"), "aspect_matrix"),
                return_method(
                    builder,
                    builder.record(
                        builder.entry("kind", builder.string_constant("float")),
                        builder.entry(
                            "n", aspect_call(builder, xx(builder), argument(builder, "type"), "aspect_matrix", "n")
                        ),
                        builder.entry("mat", builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
                    ),
                ),
            ),
            builder.if_only(
                has_aspect(builder, xx(builder), argument(builder, "type"), "aspect_sampler"),
                return_method(
                    builder,
                    builder.record(
                        builder.entry("kind", builder.string_constant("sampler")),
                        builder.entry("n", builder.int_of(1)),
                        builder.entry("mat", bool_false(builder)),
                    ),
                ),
            ),
            # A struct is one component of its own kind: no operator or constructor mixes it with numbers.
            builder.if_only(
                has_aspect(builder, xx(builder), argument(builder, "type"), "aspect_struct"),
                return_method(
                    builder,
                    builder.record(
                        builder.entry("kind", builder.string_constant("struct")),
                        builder.entry("n", builder.int_of(1)),
                        builder.entry("mat", bool_false(builder)),
                    ),
                ),
            ),
            builder.module_builder.panic(
                builder.concatenate(
                    builder.string("glsl: type has no components: "),
                    type_description(builder, argument(builder, "type")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_type_of",
        body(
            builder,
            builder.if_only(
                argument(builder, "mat"),
                return_method(
                    builder,
                    builder.module_builder.as_(
                        construct(builder, "type_matrix", builder.entry("n", argument(builder, "n"))),
                        eval_type(builder),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(argument(builder, "kind"), builder.string("sampler")),
                return_method(
                    builder,
                    builder.module_builder.as_(
                        construct_with(builder, "type_sampler", builder.tuple()), eval_type(builder)
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(argument(builder, "n"), number(builder, 1)),
                return_method(
                    builder,
                    builder.module_builder.as_(_scalar_type(builder, argument(builder, "kind")), eval_type(builder)),
                ),
            ),
            builder.return_(
                builder.module_builder.as_(
                    _vector_type(builder, argument(builder, "kind"), argument(builder, "n")), eval_type(builder)
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_parse_description",
        body(
            builder,
            builder.let(
                "state",
                builder.record(
                    builder.entry("kind", builder.string_constant("")),
                    builder.entry("n", builder.int_of(0)),
                    builder.entry("i", builder.int_of(0)),
                ),
            ),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "byte",
                builder.sequence(
                    builder.let("character", builder.module_builder.as_(builder.use("byte"), int_type(builder))),
                    builder.if_else(
                        builder.equal(builder.field(builder.use("state"), "i"), number(builder, 0)),
                        builder.module_builder.set(
                            builder.field(builder.use("state"), "kind"),
                            builder.if_else(
                                builder.equal(builder.use("character"), number(builder, ord("f"))),
                                builder.string_constant("float"),
                                builder.if_else(
                                    builder.equal(builder.use("character"), number(builder, ord("i"))),
                                    builder.string_constant("int"),
                                    builder.if_else(
                                        builder.equal(builder.use("character"), number(builder, ord("u"))),
                                        builder.string_constant("uint"),
                                        builder.if_else(
                                            builder.equal(builder.use("character"), number(builder, ord("b"))),
                                            builder.string_constant("bool"),
                                            builder.if_else(
                                                builder.equal(builder.use("character"), number(builder, ord("s"))),
                                                builder.string_constant("sampler"),
                                                builder.string_constant("mat"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("state"), "n"),
                            builder.module_builder.operator_sub(builder.use("character"), builder.int_of(ord("0"))),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("state"), "i")),
                ),
            ),
            builder.if_only(
                builder.equal(builder.field(builder.use("state"), "kind"), builder.string("mat")),
                return_method(
                    builder,
                    builder.record(
                        builder.entry("kind", builder.string_constant("float")),
                        builder.entry("n", builder.field(builder.use("state"), "n")),
                        builder.entry("mat", builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
                    ),
                ),
            ),
            builder.return_(
                builder.record(
                    builder.entry("kind", builder.field(builder.use("state"), "kind")),
                    builder.entry("n", builder.field(builder.use("state"), "n")),
                    builder.entry("mat", bool_false(builder)),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_split",
        body(
            builder,
            builder.let("out", builder.list_new(string_type(builder))),
            builder.let(
                "current", builder.record(builder.entry("bytes", builder.list_new(builder.module_builder.types_byte())))
            ),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "byte",
                builder.if_else(
                    builder.equal(
                        builder.module_builder.as_(builder.use("byte"), int_type(builder)), number(builder, ord(" "))
                    ),
                    builder.sequence(
                        push(
                            builder,
                            builder.use("out"),
                            host_call(builder, "host_string_from_utf8", builder.field(builder.use("current"), "bytes")),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("current"), "bytes"),
                            builder.list_new(builder.module_builder.types_byte()),
                        ),
                    ),
                    push(builder, builder.field(builder.use("current"), "bytes"), builder.use("byte")),
                ),
            ),
            push(
                builder,
                builder.use("out"),
                host_call(builder, "host_string_from_utf8", builder.field(builder.use("current"), "bytes")),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_float_literal",
        body(
            builder,
            builder.let("text", to_string(builder, builder.use("arg"))),
            builder.let("state", builder.record(builder.entry("fractional", builder.int_of(0)))),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("text")),
                "byte",
                builder.sequence(
                    builder.let("character", builder.module_builder.as_(builder.use("byte"), int_type(builder))),
                    builder.if_only(
                        or_bool(
                            builder,
                            builder.equal(builder.use("character"), number(builder, ord("."))),
                            or_bool(
                                builder,
                                builder.equal(builder.use("character"), number(builder, ord("e"))),
                                or_bool(
                                    builder,
                                    builder.equal(builder.use("character"), number(builder, ord("E"))),
                                    builder.equal(builder.use("character"), number(builder, ord("n"))),
                                ),
                            ),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("state"), "fractional"), builder.int_of(1)
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.if_else(
                    builder.equal(builder.field(builder.use("state"), "fractional"), number(builder, 1)),
                    builder.use("text"),
                    builder.concatenate(builder.use("text"), builder.string(".0")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_operand",
        body(
            builder,
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "cv"))),
                fail_error(builder, loc(builder), "operand has no value"),
            ),
            builder.return_(
                must_ok(
                    builder,
                    cast_value(builder, xx(builder), loc(builder), argument(builder, "type"), argument(builder, "cv")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_constant_string",
        body(
            builder,
            builder.let(
                "string_aspect",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, argument(builder, "cv")),
                    builder.module_builder.eval_aspect_string_const(),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("string_aspect"), "is_some")),
                builder.module_builder.panic(builder.string("glsl: expected a constant string")),
            ),
            builder.return_(
                interface_call(
                    builder,
                    builder.module_builder.eval_aspect_string_const(),
                    "get",
                    builder.field(builder.use("string_aspect"), "value"),
                    code_value_value(builder, argument(builder, "cv")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_statement",
        body(
            builder,
            builder.let("r", _fresh(builder, argument(builder, "module"))),
            push(
                builder,
                argument(builder, "out"),
                declaration_instruction(
                    builder,
                    _ir_of(builder, argument(builder, "module"), argument(builder, "type")),
                    builder.use("r"),
                    argument(builder, "expr"),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, argument(builder, "out")),
                    _glsl_value_temporary(builder, argument(builder, "type"), builder.use("r")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_glsl_value",
        body(
            builder,
            builder.let("global_type", code_value_value_type(builder, argument(builder, "cv"))),
            builder.return_(
                code_value_of(
                    builder,
                    code_value_code(builder, argument(builder, "cv")),
                    _glsl_value_new(
                        builder,
                        aspect_call(
                            builder, argument(builder, "xx"), builder.use("global_type"), "aspect_global_type", "base"
                        ),
                        aspect_call(
                            builder, argument(builder, "xx"), builder.use("global_type"), "aspect_global_type", "name"
                        ),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_components",
        body(
            builder,
            builder.let("descriptor", _description_of(builder, xx(builder), argument(builder, "type"))),
            builder.return_(
                builder.if_else(
                    builder.field(builder.use("descriptor"), "mat"),
                    builder.module_builder.operator_mul(
                        builder.field(builder.use("descriptor"), "n"), builder.field(builder.use("descriptor"), "n")
                    ),
                    builder.field(builder.use("descriptor"), "n"),
                )
            ),
        ),
    )
    define_flow(builder, out, _function_definition)
    function_implementation(
        builder,
        out,
        "host_string_from_utf8",
        body(
            builder,
            builder.return_(
                builder.match_of(
                    builder.call(builder.eval_builtin("str_from_utf8"), builder.use("arg")),
                    "__string",
                    None,
                    builder.entry("some", builder.use("__string")),
                    builder.entry(
                        "none", builder.module_builder.panic(builder.string("glsl: text is not valid UTF-8"))
                    ),
                )
            ),
        ),
    )
