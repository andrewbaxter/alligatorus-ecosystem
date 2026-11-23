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
    "func_fn",
    "export_fn",
    "in_fn",
    "out_fn",
    "uniform_block_fn",
    "gl_fn",
    "uniform_fn",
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
    return tm.function_definition(builder, out, TARGET, name, argument_type, return_type)


def _glsl_module_type(builder):
    return object_type(builder, "gmod")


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
        "gval",
        builder.entry("ty", type_),
        builder.entry("expr", expression),
        builder.entry("temp", builder.boolean(False)),
    )


def _glsl_value_temporary(builder, type_, name):
    """A value held in a fresh variable of its own, which a binding reuses by name instead of copying."""
    return construct(
        builder,
        "gval",
        builder.entry("ty", type_),
        builder.entry("expr", name),
        builder.entry("temp", builder.boolean(True)),
    )


def _glsl_value_expression(builder, code_value):
    return builder.call_method(
        reinterpret(builder, code_value_value(builder, code_value), "gval"), "expr", builder.tuple()
    )


def _append_code(builder, out, code):
    return host_call_record(builder, "h_append", builder.entry("out", out), builder.entry("code", code))


def _code_of(builder, instructions):
    return host_call(builder, "h_code", instructions)


def _fresh(builder, module_):
    return builder.call_method(module_, "fresh", builder.tuple())


def _current_module(builder, return_inner=None):
    return tm.current_module_of(builder, "gtarget", return_inner)


def _operand(builder, xx_, loc_, type_, code_value):
    return host_call_record(
        builder,
        "h_operand",
        builder.entry("xx", xx_),
        builder.entry("loc", loc_),
        builder.entry("ty", type_),
        builder.entry("cv", code_value),
    )


def _operand_eresult(builder, type_, code_value):
    return as_eresult(
        builder, _operand(builder, xx(builder), loc(builder), type_, code_value), code_value_type(builder)
    )


def _operand_unwrapped(builder, type_, code_value):
    return unwrap_code_value_method(builder, _operand_eresult(builder, type_, code_value))


def _is_glsl(builder, xx_, code_value):
    return host_call_record(builder, "h_is_glsl", builder.entry("xx", xx_), builder.entry("cv", code_value))


def _ir_of(builder, module_, type_):
    """The glsl spelling of the type `ty_` in the module `mod` (gmod.ir: a struct is declared on first use)."""
    return builder.call_method(module_, "ir", type_)


def _description_of(builder, xx_, type_):
    return host_call_record(builder, "h_desc", builder.entry("xx", xx_), builder.entry("ty", type_))


def _type_of(builder, description):
    return host_call(builder, "h_type_of", description)


def _scalar_type(builder, kind):
    """`kind`: expr or plain string."""
    if isinstance(kind, str):
        kind = builder.string(kind)
    return construct(builder, "gt_scalar", builder.entry("kind", kind))


def _vector_type(builder, kind, count):
    return construct(builder, "gt_vec", builder.entry("kind", kind), builder.entry("n", count))


def _host_operator(builder, host_function, operator_text, *operands):
    """An operator's body: the host function `host_function` over the module, the operation `operator_text` and the
    `operands`."""
    return tm.host_operator_code_value(
        builder, host_function, _current_module(builder), builder.entry("op", builder.string(operator_text)), *operands
    )


def _unary(builder, operator_text):
    return _host_operator(
        builder,
        "h_unop",
        operator_text,
        builder.entry("ty", outer(builder)),
        builder.entry("a", argument(builder, "base")),
    )


def _constant_string(builder, code_value):
    return host_call_record(builder, "h_const_str", builder.entry("xx", xx(builder)), builder.entry("cv", code_value))


def _elements(builder, code_value):
    return host_call_record(
        builder,
        "h_elements",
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
        "h_arith",
        body(
            builder,
            builder.let("out", instructions_new(builder)),
            builder.let("ad", _description_of(builder, xx(builder), argument(builder, "self"))),
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "b"))),
                fail_error(builder, loc(builder), "operand has no value"),
            ),
            builder.let("bt0", code_value_value_type(builder, argument(builder, "b"))),
            builder.let(
                "bt",
                builder.if_else(
                    has_aspect(builder, xx(builder), builder.use("bt0"), "gtype"),
                    builder.if_else(
                        has_aspect(builder, xx(builder), builder.use("bt0"), "ggtype_m"),
                        aspect_call(builder, xx(builder), builder.use("bt0"), "ggtype_m", "base"),
                        builder.use("bt0"),
                    ),
                    builder.module_builder.as_(
                        _scalar_type(builder, builder.field(builder.use("ad"), "kind")), eval_type(builder)
                    ),
                ),
            ),
            *deferred(
                builder,
                (
                    "av",
                    _operand(builder, xx(builder), loc(builder), argument(builder, "self"), argument(builder, "a")),
                    code_value_type(builder),
                ),
                (
                    "bv",
                    _operand(builder, xx(builder), loc(builder), builder.use("bt"), argument(builder, "b")),
                    code_value_type(builder),
                ),
            ),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("av"))),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("bv"))),
            builder.let("bd", _description_of(builder, xx(builder), builder.use("bt"))),
            builder.if_only(
                builder.not_(
                    builder.equal(builder.field(builder.use("ad"), "kind"), builder.field(builder.use("bd"), "kind"))
                ),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("glsl: operands of "),
                        argument(builder, "op"),
                        builder.string(" have different component types: "),
                        type_description(builder, argument(builder, "self")),
                        builder.string(" and "),
                        type_description(builder, builder.use("bt")),
                    ),
                ),
            ),
            builder.let("an", builder.field(builder.use("ad"), "n")),
            builder.let("bn", builder.field(builder.use("bd"), "n")),
            builder.let("am", builder.field(builder.use("ad"), "mat")),
            builder.let("bm", builder.field(builder.use("bd"), "mat")),
            builder.let("rc", builder.record(builder.entry("v", builder.option_type_lowered_none()))),
            builder.if_only(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), argument(builder, "self"), builder.use("bt")),
                    or_bool(
                        builder,
                        builder.equal(builder.use("bn"), number(builder, 1)),
                        and_bool(
                            builder,
                            builder.equal(argument(builder, "op"), builder.string("*")),
                            and_bool(
                                builder,
                                builder.equal(builder.use("an"), builder.use("bn")),
                                and_bool(builder, builder.use("am"), builder.not_(builder.use("bm"))),
                            ),
                        ),
                    ),
                ),
                builder.module_builder.set(
                    builder.field(builder.use("rc"), "v"), builder.option_type_lowered_some(argument(builder, "self"))
                ),
            ),
            builder.if_only(
                and_bool(
                    builder,
                    builder.not_(builder.field(builder.use("rc"), "v", "is_some")),
                    or_bool(
                        builder,
                        builder.equal(builder.use("an"), number(builder, 1)),
                        and_bool(
                            builder,
                            builder.equal(argument(builder, "op"), builder.string("*")),
                            and_bool(
                                builder,
                                builder.equal(builder.use("an"), builder.use("bn")),
                                and_bool(builder, builder.use("bm"), builder.not_(builder.use("am"))),
                            ),
                        ),
                    ),
                ),
                builder.module_builder.set(
                    builder.field(builder.use("rc"), "v"), builder.option_type_lowered_some(builder.use("bt"))
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("rc"), "v", "is_some")),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("glsl: cannot apply "),
                        argument(builder, "op"),
                        builder.string(" to "),
                        type_description(builder, argument(builder, "self")),
                        builder.string(" and "),
                        type_description(builder, builder.use("bt")),
                    ),
                ),
            ),
            builder.let("res", builder.field(builder.use("rc"), "v", "value")),
            builder.return_(
                host_call_record(
                    builder,
                    "h_stmt",
                    builder.entry("mod", argument(builder, "mod")),
                    builder.entry("out", builder.use("out")),
                    builder.entry("ty", builder.use("res")),
                    builder.entry(
                        "expr",
                        builder.concatenate(
                            _glsl_value_expression(builder, builder.use("av")),
                            builder.string(" "),
                            argument(builder, "op"),
                            builder.string(" "),
                            _glsl_value_expression(builder, builder.use("bv")),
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
        "h_logic",
        body(
            builder,
            builder.let("out", instructions_new(builder)),
            *deferred(
                builder,
                (
                    "av",
                    _operand(builder, xx(builder), loc(builder), argument(builder, "self"), argument(builder, "a")),
                    code_value_type(builder),
                ),
                (
                    "bv",
                    _operand(builder, xx(builder), loc(builder), argument(builder, "self"), argument(builder, "b")),
                    code_value_type(builder),
                ),
            ),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("av"))),
            builder.if_only(
                builder.not_(is_target_code(builder, code_value_code(builder, builder.use("bv")))),
                return_method(
                    builder,
                    host_call_record(
                        builder,
                        "h_stmt",
                        builder.entry("mod", argument(builder, "mod")),
                        builder.entry("out", builder.use("out")),
                        builder.entry("ty", argument(builder, "self")),
                        builder.entry(
                            "expr",
                            builder.concatenate(
                                _glsl_value_expression(builder, builder.use("av")),
                                builder.string(" "),
                                argument(builder, "op"),
                                builder.string(" "),
                                _glsl_value_expression(builder, builder.use("bv")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("r", _fresh(builder, argument(builder, "mod"))),
            push(
                builder,
                builder.use("out"),
                declaration_instruction(
                    builder,
                    builder.string_constant("bool"),
                    builder.use("r"),
                    _glsl_value_expression(builder, builder.use("av")),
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
                            builder.equal(argument(builder, "op"), builder.string("&&")),
                            builder.string_constant(""),
                            builder.string_constant("!"),
                        ),
                        builder.use("r"),
                        builder.string(") {"),
                    ),
                ),
            ),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("bv"))),
            push(
                builder,
                builder.use("out"),
                statement_instruction_writes(
                    builder,
                    builder.concatenate(
                        builder.use("r"),
                        builder.string(" = "),
                        _glsl_value_expression(builder, builder.use("bv")),
                        builder.string(";"),
                    ),
                    builder.list_new(string_type(builder), builder.use("r")),
                ),
            ),
            push(builder, builder.use("out"), control_instruction(builder, "close", "}")),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _glsl_value_temporary(builder, argument(builder, "self"), builder.use("r")),
                )
            ),
        ),
    )
    # The logical shift of an int: through uint, whose `>>` shifts zeros in.
    function_implementation(
        builder,
        out,
        "h_ushr",
        body(
            builder,
            builder.let("out", instructions_new(builder)),
            *deferred(
                builder,
                (
                    "av",
                    _operand(builder, xx(builder), loc(builder), argument(builder, "self"), argument(builder, "a")),
                    code_value_type(builder),
                ),
                (
                    "bv",
                    _operand(builder, xx(builder), loc(builder), argument(builder, "self"), argument(builder, "b")),
                    code_value_type(builder),
                ),
            ),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("av"))),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("bv"))),
            builder.return_(
                host_call_record(
                    builder,
                    "h_stmt",
                    builder.entry("mod", argument(builder, "mod")),
                    builder.entry("out", builder.use("out")),
                    builder.entry("ty", argument(builder, "self")),
                    builder.entry(
                        "expr",
                        builder.concatenate(
                            builder.string("int(uint("),
                            _glsl_value_expression(builder, builder.use("av")),
                            builder.string(") >> "),
                            _glsl_value_expression(builder, builder.use("bv")),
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
        "h_cmp",
        body(
            builder,
            builder.let("out", instructions_new(builder)),
            *deferred(
                builder,
                (
                    "av",
                    _operand(builder, xx(builder), loc(builder), argument(builder, "self"), argument(builder, "a")),
                    code_value_type(builder),
                ),
                (
                    "bv",
                    _operand(builder, xx(builder), loc(builder), argument(builder, "self"), argument(builder, "b")),
                    code_value_type(builder),
                ),
            ),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("av"))),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("bv"))),
            builder.return_(
                host_call_record(
                    builder,
                    "h_stmt",
                    builder.entry("mod", argument(builder, "mod")),
                    builder.entry("out", builder.use("out")),
                    builder.entry("ty", builder.module_builder.as_(_scalar_type(builder, "bool"), eval_type(builder))),
                    builder.entry(
                        "expr",
                        builder.concatenate(
                            _glsl_value_expression(builder, builder.use("av")),
                            builder.string(" "),
                            argument(builder, "op"),
                            builder.string(" "),
                            _glsl_value_expression(builder, builder.use("bv")),
                        ),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_unop",
        body(
            builder,
            builder.let("out", instructions_new(builder)),
            builder.let(
                "av", _operand(builder, xx(builder), loc(builder), argument(builder, "ty"), argument(builder, "a"))
            ),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("av"))),
            builder.return_(
                host_call_record(
                    builder,
                    "h_stmt",
                    builder.entry("mod", argument(builder, "mod")),
                    builder.entry("out", builder.use("out")),
                    builder.entry("ty", argument(builder, "ty")),
                    builder.entry(
                        "expr",
                        builder.concatenate(
                            argument(builder, "op"), _glsl_value_expression(builder, builder.use("av"))
                        ),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_construct",
        body(
            builder,
            builder.let("mod", argument(builder, "mod")),
            builder.let("td", _description_of(builder, xx(builder), argument(builder, "ty"))),
            builder.let("elems", _elements(builder, argument(builder, "argument"))),
            builder.let("out", instructions_new(builder)),
            # the tuple's own code first (a literal's parts arrive code-free, their code hoisted into the literal's)
            _append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "argument"))),
            builder.let("exprs", builder.list_new(string_type(builder))),
            builder.let(
                "st",
                builder.record(
                    builder.entry("n", builder.int_of(0)),
                    builder.entry("comps", builder.int_of(0)),
                    builder.entry("mat", builder.int_of(0)),
                ),
            ),
            builder.let("__ec", builder.call(errors_function(builder, "collector"), builder.tuple())),
            builder.let("__cr", builder.map_new(string_type(builder), eresult_code_value_type(builder))),
            builder.let("__ct", builder.map_new(string_type(builder), eval_type(builder))),
            builder.let("ci", builder.record(builder.entry("v", builder.int_of(0)))),
            # Every argument checked and converted first; its errors, and the others', thrown together.
            builder.foreach(
                builder.use("elems"),
                "ec",
                builder.sequence(
                    builder.if_else(
                        builder.not_(code_value_has_value(builder, builder.use("ec"))),
                        builder.call(
                            errors_function(builder, "add"),
                            builder.tuple(
                                builder.use("__ec"), error_code_value(builder, loc(builder), "argument has no value")
                            ),
                        ),
                        builder.sequence(
                            builder.let("et0", code_value_value_type(builder, builder.use("ec"))),
                            builder.let(
                                "et",
                                builder.if_else(
                                    has_aspect(builder, xx(builder), builder.use("et0"), "gtype"),
                                    builder.if_else(
                                        has_aspect(builder, xx(builder), builder.use("et0"), "ggtype_m"),
                                        aspect_call(builder, xx(builder), builder.use("et0"), "ggtype_m", "base"),
                                        builder.use("et0"),
                                    ),
                                    builder.module_builder.as_(
                                        _scalar_type(builder, builder.field(builder.use("td"), "kind")),
                                        eval_type(builder),
                                    ),
                                ),
                            ),
                            builder.let(
                                "r",
                                as_eresult(
                                    builder,
                                    _operand(builder, xx(builder), loc(builder), builder.use("et"), builder.use("ec")),
                                    code_value_type(builder),
                                ),
                            ),
                            builder.call(
                                errors_function(builder, "add"), builder.tuple(builder.use("__ec"), builder.use("r"))
                            ),
                            builder.let("ed", _description_of(builder, xx(builder), builder.use("et"))),
                            builder.if_only(
                                builder.not_(
                                    builder.equal(
                                        builder.field(builder.use("ed"), "kind"),
                                        builder.field(builder.use("td"), "kind"),
                                    )
                                ),
                                builder.call(
                                    errors_function(builder, "add"),
                                    builder.tuple(
                                        builder.use("__ec"),
                                        error_code_value(
                                            builder,
                                            loc(builder),
                                            builder.concatenate(
                                                builder.string("glsl: "),
                                                type_description(builder, argument(builder, "ty")),
                                                builder.string(" constructs from "),
                                                builder.field(builder.use("td"), "kind"),
                                                builder.string(" components, not "),
                                                type_description(builder, builder.use("et")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            builder.call_method(
                                builder.use("__cr"),
                                "put",
                                builder.tuple(
                                    to_string(builder, builder.field(builder.use("ci"), "v")), builder.use("r")
                                ),
                            ),
                            builder.call_method(
                                builder.use("__ct"),
                                "put",
                                builder.tuple(
                                    to_string(builder, builder.field(builder.use("ci"), "v")), builder.use("et")
                                ),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("ci"), "v")),
                ),
            ),
            fail_if_any(builder, builder.use("__ec")),
            builder.let("cj", builder.record(builder.entry("v", builder.int_of(0)))),
            builder.foreach(
                builder.use("elems"),
                "_",
                builder.sequence(
                    builder.let("ck", to_string(builder, builder.field(builder.use("cj"), "v"))),
                    builder.let(
                        "ev", must_ok(builder, builder.call_method(builder.use("__cr"), "get", builder.use("ck")))
                    ),
                    builder.let("et", builder.call_method(builder.use("__ct"), "get", builder.use("ck"))),
                    builder.let("ed", _description_of(builder, xx(builder), builder.use("et"))),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("ev"))),
                    push(builder, builder.use("exprs"), _glsl_value_expression(builder, builder.use("ev"))),
                    builder.if_only(
                        builder.field(builder.use("ed"), "mat"),
                        builder.module_builder.set(builder.field(builder.use("st"), "mat"), builder.int_of(1)),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("st"), "comps"),
                        builder.module_builder.operator_add(
                            builder.field(builder.use("st"), "comps"),
                            host_call_record(
                                builder,
                                "h_components",
                                builder.entry("xx", xx(builder)),
                                builder.entry("ty", builder.use("et")),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("st"), "n")),
                    builder.increment(builder.field(builder.use("cj"), "v")),
                ),
            ),
            builder.let(
                "want",
                host_call_record(
                    builder,
                    "h_components",
                    builder.entry("xx", xx(builder)),
                    builder.entry("ty", argument(builder, "ty")),
                ),
            ),
            builder.let("n", builder.field(builder.use("st"), "n")),
            builder.let("comps", builder.field(builder.use("st"), "comps")),
            builder.let(
                "ok",
                builder.if_else(
                    builder.equal(builder.use("n"), number(builder, 1)),
                    or_bool(
                        builder,
                        builder.equal(builder.use("comps"), number(builder, 1)),
                        or_bool(
                            builder,
                            builder.module_builder.operator_ge(builder.use("comps"), builder.use("want")),
                            builder.equal(builder.field(builder.use("st"), "mat"), number(builder, 1)),
                        ),
                    ),
                    and_bool(
                        builder,
                        builder.equal(builder.use("comps"), builder.use("want")),
                        builder.equal(builder.field(builder.use("st"), "mat"), number(builder, 0)),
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
                        type_description(builder, argument(builder, "ty")),
                        builder.string(" constructor needs "),
                        to_string(builder, builder.use("want")),
                        builder.string(" components but got "),
                        to_string(builder, builder.use("comps")),
                    ),
                ),
            ),
            builder.return_(
                host_call_record(
                    builder,
                    "h_stmt",
                    builder.entry("mod", builder.use("mod")),
                    builder.entry("out", builder.use("out")),
                    builder.entry("ty", argument(builder, "ty")),
                    builder.entry(
                        "expr",
                        builder.concatenate(
                            _ir_of(builder, builder.use("mod"), argument(builder, "ty")),
                            builder.string("("),
                            builder.join(builder.use("exprs"), ", "),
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
        lambda value: reinterpret(builder, code_value_value(builder, value), "gval"),
        lambda bind_result_type: _fresh(builder, _current_module(builder, bind_result_type)),
        lambda name, value, value_object: declaration_instruction(
            builder,
            _ir_of(builder, _current_module(builder, builder.module_builder.types_bind_result()), outer(builder)),
            name,
            _glsl_value_expression(builder, value),
        ),
        lambda name: construct(builder, "gbinding", builder.entry("ty", outer(builder)), builder.entry("name", name)),
    )


def _binary_operator(builder, host_function, operator_text):
    """A binary operator's body: the host function `host_function` (`host_arithmetic`, `host_compare`) over the
    operands, with `operator_text`."""
    return _host_operator(
        builder,
        host_function,
        operator_text,
        builder.entry("self", outer(builder)),
        builder.entry("a", argument(builder, "base")),
        builder.entry("b", argument(builder, "reference")),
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
        host_call(builder, "h_flow_ids", _glsl_value_expression(builder, target)),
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
                        ("t", _operand_eresult(builder, outer(builder), argument(builder, "target"))),
                        ("v", _operand_eresult(builder, outer(builder), argument(builder, "value"))),
                    ),
                    builder.let("out", instructions_new(builder)),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("t"))),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                    push(builder, builder.use("out"), _assign(builder, builder.use("t"), builder.use("v"))),
                    builder.return_(
                        ok_code_value(builder, code_value_no_value(builder, _code_of(builder, builder.use("out"))))
                    ),
                ),
            ),
        )
    )


def _construct(builder, code_value):
    """Constructs a value of the type (`outer`) from `cv`: a glsl value, a constant or a tuple of them."""
    return tm.host_operator_code_value(
        builder,
        "h_construct",
        _current_module(builder),
        builder.entry("ty", outer(builder)),
        builder.entry("argument", code_value),
    )


def _constructible(builder, from_type):
    """Whether `src` values construct values of this type: glsl values, constants and tuples."""
    return or_bool(
        builder,
        is_const(builder, xx(builder), from_type),
        or_bool(
            builder,
            has_aspect(builder, xx(builder), from_type, "gtype"),
            builder.field(tm.tuple_types(builder, xx(builder), from_type), "is_some"),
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
    each (`gconv_wrap`, `gconv_trunc`, `gconv_to_float`).
    """
    target_type = builder.use("to")

    def kind_in(kind, *kinds):
        condition = builder.equal(kind, builder.string(kinds[0]))
        for other in kinds[1:]:
            condition = or_bool(builder, condition, builder.equal(kind, builder.string(other)))
        return condition

    def conversion(operation, converts):
        """The bound method type `conversion_<operation>`: its call takes the scalar target type `target_type`;
        `converts(receiver_kind, target_kind)` is whether the operation converts the receiver kind
        `receiver_kind` to the target kind `target_kind`."""
        object_name = "gconv_" + operation
        tm.method_type(builder, out, object_name, "glsl conversion " + operation)
        out.append(
            builder.implement_interface(
                builder.use(object_name),
                aspect_interface(builder, "function"),
                builder.entry(
                    "call",
                    body(
                        builder,
                        *tm.const_type_argument(builder, "glsl conversion", argument(builder, "argument"), "to"),
                        builder.let(
                            "rc",
                            code_value_of(
                                builder,
                                code_value_code(builder, argument(builder, "function")),
                                code_value_value(builder, tm.receiver_of(builder)),
                            ),
                        ),
                        builder.let("st0", code_value_value_type(builder, builder.use("rc"))),
                        builder.let(
                            "st",
                            builder.if_else(
                                has_aspect(builder, xx(builder), builder.use("st0"), "ggtype_m"),
                                aspect_call(builder, xx(builder), builder.use("st0"), "ggtype_m", "base"),
                                builder.use("st0"),
                            ),
                        ),
                        builder.if_only(
                            builder.not_(has_aspect(builder, xx(builder), target_type, "gscalar")),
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
                        builder.let("sk", aspect_call(builder, xx(builder), builder.use("st"), "gscalar", "kind")),
                        builder.let("tk", aspect_call(builder, xx(builder), target_type, "gscalar", "kind")),
                        builder.if_only(
                            builder.not_(converts(builder.use("sk"), builder.use("tk"))),
                            return_method(
                                builder,
                                error_code_value(
                                    builder,
                                    loc(builder),
                                    builder.concatenate(
                                        builder.string("glsl: no conversion " + operation + " from "),
                                        builder.use("sk"),
                                        builder.string(" to "),
                                        builder.use("tk"),
                                    ),
                                ),
                            ),
                        ),
                        builder.let("v", _operand_unwrapped(builder, builder.use("st"), builder.use("rc"))),
                        builder.if_only(
                            builder.equal(builder.use("sk"), builder.use("tk")),
                            return_method(builder, ok_code_value(builder, builder.use("v"))),
                        ),
                        builder.let("out", instructions_new(builder)),
                        _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                        builder.return_(
                            ok_code_value(
                                builder,
                                host_call_record(
                                    builder,
                                    "h_stmt",
                                    builder.entry("mod", _current_module(builder)),
                                    builder.entry("out", builder.use("out")),
                                    builder.entry("ty", target_type),
                                    builder.entry(
                                        "expr",
                                        builder.concatenate(
                                            _ir_of(builder, _current_module(builder), target_type),
                                            builder.string("("),
                                            _glsl_value_expression(builder, builder.use("v")),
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

    tm.method_fields(
        builder,
        out,
        "gt_scalar",
        [
            ("wrap", "gconv_wrap"),
            ("trunc", "gconv_trunc"),
            ("to_float", "gconv_to_float"),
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
            "sw",
            tm.key_name(
                builder,
                argument(builder, "key"),
                fail,
                "glsl: a swizzle is a string of component letters",
            ),
        ),
        builder.let(
            "sets",
            builder.list_new(
                string_type(builder), builder.string("xyzw"), builder.string("rgba"), builder.string("stpq")
            ),
        ),
        builder.foreach(
            builder.call(builder.module_builder.eval_str_utf8(), builder.use("sw")),
            "b",
            builder.sequence(
                builder.increment(builder.field(builder.use("st"), "len")),
                builder.let("hit", builder.record(builder.entry("v", builder.int_of(0)))),
                builder.foreach(
                    builder.use("sets"),
                    "set",
                    builder.sequence(
                        builder.let("i", builder.record(builder.entry("v", builder.int_of(0)))),
                        builder.foreach(
                            builder.call(builder.module_builder.eval_str_utf8(), builder.use("set")),
                            "c",
                            builder.sequence(
                                builder.if_only(
                                    and_bool(
                                        builder,
                                        builder.equal(builder.use("c"), builder.use("b")),
                                        builder.module_builder.operator_lt(
                                            builder.field(builder.use("i"), "v"),
                                            inner_field(builder, "n"),
                                        ),
                                    ),
                                    builder.module_builder.set(
                                        builder.field(builder.use("hit"), "v"), number(builder, 1)
                                    ),
                                ),
                                builder.increment(builder.field(builder.use("i"), "v")),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.field(builder.use("hit"), "v"), number(builder, 0)),
                    builder.module_builder.set(builder.field(builder.use("st"), "bad"), builder.int_of(1)),
                ),
            ),
        ),
        builder.if_only(
            or_bool(
                builder,
                builder.equal(builder.field(builder.use("st"), "bad"), number(builder, 1)),
                or_bool(
                    builder,
                    builder.equal(builder.field(builder.use("st"), "len"), number(builder, 0)),
                    builder.module_builder.operator_gt(builder.field(builder.use("st"), "len"), number(builder, 4)),
                ),
            ),
            fail(
                builder.concatenate(
                    builder.string("glsl: invalid swizzle ."),
                    builder.use("sw"),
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
    ids.append(lower_use(builder, "gtype_id"))
    ids.append(lower_use(builder, "gscalar_id"))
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
        "gt_scalar",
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
            builder.let("st", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("st")),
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
                                    builder.use("st"),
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
                                                    builder.use("st"),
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
                    builder.not_(is_const(builder, xx(builder), builder.use("st"))),
                    return_method(
                        builder,
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("glsl: no cast from "),
                                type_description(builder, builder.use("st")),
                                builder.string(" to "),
                                inner_field(builder, "kind"),
                                builder.string(": use wrap, trunc or to_float"),
                            ),
                        ),
                    ),
                ),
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
                                    builder, outer(builder), host_call(builder, "h_float_lit", builder.use("d"))
                                ),
                            ),
                        ),
                    ),
                ),
                builder.let("l", builder.call_method(builder.use("d"), "trunc", builder.module_builder.types_long())),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            builder.call_method(builder.use("l"), "to_float", builder.types_double()), builder.use("d")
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
                        builder.module_builder.operator_lt(builder.use("d"), number(builder, 0)),
                    ),
                    return_method(builder, error_code_value(builder, loc(builder), "glsl: uint literal is negative")),
                ),
                builder.if_only(
                    or_bool(
                        builder,
                        and_bool(
                            builder,
                            builder.equal(inner_field(builder, "kind"), builder.string("uint")),
                            builder.module_builder.operator_gt(builder.use("d"), number(builder, 2**32 - 1)),
                        ),
                        and_bool(
                            builder,
                            builder.equal(inner_field(builder, "kind"), builder.string("int")),
                            or_bool(
                                builder,
                                builder.module_builder.operator_lt(builder.use("d"), number(builder, -(2**31))),
                                builder.module_builder.operator_gt(builder.use("d"), number(builder, 2**31 - 1)),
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
                                    to_string(builder, builder.use("l")),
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), "gscalar"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "gscalar", "kind"),
                        inner_field(builder, "kind"),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("gt_scalar"), object_type(builder, "gtype"), builder.entry("ir", inner_field(builder, "kind"))
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("gt_scalar"),
            object_type(builder, "gscalar"),
            builder.entry("kind", inner_field(builder, "kind")),
        )
    )
    for operation in number_operators:
        operator(
            builder,
            out,
            "gt_scalar",
            operation[0],
            builder.if_else(
                builder.equal(inner_field(builder, "kind"), builder.string("bool")),
                error_code_value(builder, loc(builder), "glsl: arithmetic on bool"),
                _binary_operator(builder, "h_arith", operation[1]),
            ),
        )
    for operation in integer_operators:
        text = operation[1]
        on_bool = error_code_value(builder, loc(builder), "glsl: " + text + " on bool")
        for boolean_operation in boolean_operators:
            if boolean_operation[0] == operation[0]:
                on_bool = _binary_operator(builder, "h_logic", boolean_operation[1])
        operator(
            builder,
            out,
            "gt_scalar",
            operation[0],
            builder.if_else(
                builder.equal(inner_field(builder, "kind"), builder.string("bool")),
                on_bool,
                builder.if_else(
                    builder.equal(inner_field(builder, "kind"), builder.string("float")),
                    error_code_value(builder, loc(builder), "glsl: " + text + " on float"),
                    _binary_operator(builder, "h_arith", text),
                ),
            ),
        )
    operator(
        builder,
        out,
        "gt_scalar",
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
                _binary_operator(builder, "h_arith", ">>"),
                as_eresult(
                    builder,
                    host_call_record(
                        builder,
                        "h_ushr",
                        builder.entry("xx", xx(builder)),
                        builder.entry("loc", loc(builder)),
                        builder.entry("mod", _current_module(builder)),
                        builder.entry("self", outer(builder)),
                        builder.entry("a", argument(builder, "base")),
                        builder.entry("b", argument(builder, "reference")),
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
            "gt_scalar",
            operation[0],
            builder.if_else(
                builder.equal(inner_field(builder, "kind"), builder.string("bool")),
                error_code_value(builder, loc(builder), "glsl: ordering comparison on bool"),
                _binary_operator(builder, "h_cmp", operation[1]),
            ),
        )
    for operation in equality_operators:
        operator(builder, out, "gt_scalar", operation[0], _binary_operator(builder, "h_cmp", operation[1]))
    operator(
        builder,
        out,
        "gt_scalar",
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
        "gt_scalar",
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
    _bind_implementation(builder, out, "gt_scalar")
    _set_implementation(builder, out, "gt_scalar")

    ids = []
    ids.append(lower_use(builder, "gtype_id"))
    ids.append(lower_use(builder, "gvec_id"))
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
        "gt_vec",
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), "gvec"),
                    and_bool(
                        builder,
                        builder.equal(
                            aspect_call(builder, xx(builder), argument(builder, "other"), "gvec", "kind"),
                            inner_field(builder, "kind"),
                        ),
                        builder.equal(
                            aspect_call(builder, xx(builder), argument(builder, "other"), "gvec", "n"),
                            inner_field(builder, "n"),
                        ),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("gt_vec"),
            object_type(builder, "gtype"),
            builder.entry("ir", _vector_ir(builder, inner_field(builder, "kind"), inner_field(builder, "n"))),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("gt_vec"),
            object_type(builder, "gvec"),
            builder.entry("kind", inner_field(builder, "kind")),
            builder.entry("n", inner_field(builder, "n")),
        )
    )
    for operation in number_operators:
        operator(
            builder,
            out,
            "gt_vec",
            operation[0],
            builder.if_else(
                builder.equal(inner_field(builder, "kind"), builder.string("bool")),
                error_code_value(builder, loc(builder), "glsl: arithmetic on bvec"),
                _binary_operator(builder, "h_arith", operation[1]),
            ),
        )
    for operation in integer_operators:
        operator(
            builder,
            out,
            "gt_vec",
            operation[0],
            builder.if_else(
                or_bool(
                    builder,
                    builder.equal(inner_field(builder, "kind"), builder.string("bool")),
                    builder.equal(inner_field(builder, "kind"), builder.string("float")),
                ),
                error_code_value(builder, loc(builder), "glsl: " + operation[1] + " on a non-integer vector"),
                _binary_operator(builder, "h_arith", operation[1]),
            ),
        )
    for operation in equality_operators:
        operator(builder, out, "gt_vec", operation[0], _binary_operator(builder, "h_cmp", operation[1]))
    operator(
        builder,
        out,
        "gt_vec",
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
        "gt_vec",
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
    _bind_implementation(builder, out, "gt_vec")
    _set_implementation(builder, out, "gt_vec")
    out.append(
        builder.implement_interface(
            builder.use("gt_vec"),
            aspect_interface(builder, "field"),
            builder.entry(
                "field",
                body(
                    builder,
                    tm.gather_let(builder, "__fc"),
                    tm.part_option(
                        builder,
                        "__fc",
                        "s",
                        code_value_type(builder),
                        lambda fail: [
                            builder.let(
                                "s",
                                tm.unwrap_or(
                                    builder, _operand_eresult(builder, outer(builder), argument(builder, "value")), fail
                                ),
                            )
                        ],
                    ),
                    builder.let(
                        "st",
                        builder.record(
                            builder.entry("len", builder.int_of(0)), builder.entry("bad", builder.int_of(0))
                        ),
                    ),
                    tm.part_option(
                        builder, "__fc", "sw", string_type(builder), lambda fail: _swizzle_statements(builder, fail)
                    ),
                    tm.fail_gathered(builder, "__fc", tm.fail_return(builder)),
                    tm.part_value(builder, "s"),
                    tm.part_value(builder, "sw"),
                    builder.let(
                        "rty",
                        builder.if_else(
                            builder.equal(builder.field(builder.use("st"), "len"), number(builder, 1)),
                            builder.module_builder.as_(
                                _scalar_type(builder, inner_field(builder, "kind")), eval_type(builder)
                            ),
                            builder.module_builder.as_(
                                _vector_type(
                                    builder, inner_field(builder, "kind"), builder.field(builder.use("st"), "len")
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
                                code_value_code(builder, builder.use("s")),
                                _glsl_value_new(
                                    builder,
                                    builder.use("rty"),
                                    builder.concatenate(
                                        _glsl_value_expression(builder, builder.use("s")),
                                        builder.string("."),
                                        builder.use("sw"),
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
    ids.append(lower_use(builder, "gtype_id"))
    ids.append(lower_use(builder, "gmat_id"))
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
        "gt_mat",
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), "gmat"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "gmat", "n"),
                        inner_field(builder, "n"),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("gt_mat"),
            object_type(builder, "gtype"),
            builder.entry(
                "ir", builder.concatenate(builder.string("mat"), to_string(builder, inner_field(builder, "n")))
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("gt_mat"), object_type(builder, "gmat"), builder.entry("n", inner_field(builder, "n"))
        )
    )
    for operation in number_operators:
        operator(builder, out, "gt_mat", operation[0], _binary_operator(builder, "h_arith", operation[1]))
    for operation in equality_operators:
        operator(builder, out, "gt_mat", operation[0], _binary_operator(builder, "h_cmp", operation[1]))
    operator(builder, out, "gt_mat", "neg", _unary(builder, "-"))
    _bind_implementation(builder, out, "gt_mat")
    _set_implementation(builder, out, "gt_mat")

    self_type(
        builder,
        out,
        "gt_void",
        builder.string("void"),
        builder.aspect_dispatch(lower_use(builder, "gtype_id"), lower_use(builder, "gvoid_id")),
        body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), source_type(builder)))),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "gvoid"))),
    )
    out.append(
        builder.implement_interface(
            builder.use("gt_void"), object_type(builder, "gtype"), builder.entry("ir", builder.string("void"))
        )
    )
    out.append(builder.implement_interface(builder.use("gt_void"), object_type(builder, "gvoid")))

    # `sampler2D`: an opaque handle, declared only as a uniform (`uniform_fn`) and passed to `texture`.
    self_type(
        builder,
        out,
        "gt_sampler",
        builder.string("sampler2D"),
        builder.aspect_dispatch(lower_use(builder, "gtype_id"), lower_use(builder, "gsampler_id")),
        body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), source_type(builder)))),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "gsampler"))),
    )
    out.append(
        builder.implement_interface(
            builder.use("gt_sampler"), object_type(builder, "gtype"), builder.entry("ir", builder.string("sampler2D"))
        )
    )
    out.append(builder.implement_interface(builder.use("gt_sampler"), object_type(builder, "gsampler")))


def _member_identifier(builder, keys, key):
    """The glsl name of the struct field `key` (a constkey) among `keys`: `f<index>`, synthesized (a
    field's key is any constkey; its text need not be a glsl identifier)."""
    return builder.module_builder.labeled(
        "__mi",
        builder.sequence(
            builder.let("__mix", tm.member_index(builder, keys, key)),
            builder.if_only(
                builder.equal(builder.use("__mix"), builder.int_of(-1)),
                builder.module_builder.panic(builder.string("glsl: no such struct field")),
            ),
            builder.module_builder.return_to(
                "__mi", builder.concatenate(builder.string("f"), to_string(builder, builder.use("__mix")))
            ),
        ),
    )


def _struct_record(builder, out):
    """`gt_struct`'s record view: its field types by key, and the fields of a value (code-less reads of its
    members)."""
    keys = inner_field(builder, "keys")
    elements = inner_field(builder, "elems")
    out.append(
        builder.implement_interface(
            builder.use("gt_struct"),
            aspect_interface(builder, "record"),
            builder.entry("field_types", tm.member_types(builder, keys, elements)),
            builder.entry(
                "take_fields",
                builder.sequence(
                    builder.let(
                        "fs",
                        builder.map_new(builder.module_builder.types_constkey(), tm.eresult_code_value_type(builder)),
                    ),
                    builder.let("sv", reinterpret(builder, argument(builder, "value"), "gval")),
                    tm.zip_lists(
                        builder,
                        keys,
                        elements,
                        "pk",
                        "pt",
                        eval_type(builder),
                        builder.call_method(
                            builder.use("fs"),
                            "put",
                            builder.tuple(
                                builder.use("pk"),
                                builder.eresult_ok(
                                    code_value_type(builder),
                                    code_value_of(
                                        builder,
                                        code_none(builder, loc(builder)),
                                        _glsl_value_new(
                                            builder,
                                            builder.use("pt"),
                                            builder.concatenate(
                                                builder.call_method(builder.use("sv"), "expr", builder.tuple()),
                                                builder.string("."),
                                                _member_identifier(builder, keys, builder.use("pk")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(builder.use("fs")),
                ),
            ),
        )
    )


def _define_struct(builder, out):
    """`struct{name, fields}`: a user struct type, nominal (its identity minted at the declaration), its fields
    in the order given. Its module declares it on first use (gmod.ir). A record with exactly its fields converts to
    it, each field converted to its type, as the constructor call `S(a, b)`; `s.f` reads a field (a place, so `set`
    assigns it); a struct value is bound, assigned, passed and returned like a scalar.
    """
    ids = [
        lower_use(builder, "gtype_id"),
        lower_use(builder, "gstruct_id"),
        aspect_id(builder, "bind"),
        aspect_id(builder, "set"),
        aspect_id(builder, "field"),
    ]
    self_type(
        builder,
        out,
        "gt_struct",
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
                "rk", aspect_lookup(builder, xx(builder), source_type(builder), aspect_interface(builder, "record"))
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("rk"), "is_some")), return_method(builder, bool_false(builder))
            ),
            count_let(builder, "rn"),
            builder.foreach(
                interface_call_no_argument(
                    builder,
                    aspect_interface(builder, "record"),
                    "field_types",
                    builder.field(builder.use("rk"), "value"),
                ),
                "en",
                builder.sequence(
                    builder.increment(builder.field(builder.use("rn"), "v")),
                    builder.if_only(
                        builder.not_(
                            builder.field(
                                tm.member_type(
                                    builder,
                                    inner_field(builder, "keys"),
                                    inner_field(builder, "elems"),
                                    builder.field(builder.use("en"), "key"),
                                ),
                                "is_some",
                            )
                        ),
                        return_method(builder, bool_false(builder)),
                    ),
                ),
            ),
            count_let(builder, "kn"),
            count_loop(builder, "kn", inner_field(builder, "keys")),
            builder.return_(
                builder.equal(builder.field(builder.use("rn"), "v"), builder.field(builder.use("kn"), "v"))
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.let("mod", _current_module(builder)),
            builder.let(
                "rf",
                tm.composite_parts(builder, argument(builder, "cv"), "record"),
            ),
            builder.let("out", instructions_new(builder)),
            _append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
            builder.let("exprs", builder.list_new(string_type(builder))),
            # every field is converted before any failure leaves: the errors of all of them are the cast's
            *tm.parts_each(
                builder,
                tm.fail_return(builder),
                "sf",
                lambda part: tm.zip_lists(
                    builder,
                    inner_field(builder, "keys"),
                    inner_field(builder, "elems"),
                    "fk",
                    "fty",
                    eval_type(builder),
                    part.block(
                        builder.let(
                            "fv",
                            tm.unwrap_or(
                                builder,
                                _operand_eresult(
                                    builder,
                                    builder.use("fty"),
                                    tm.unwrap_or(
                                        builder,
                                        builder.call_method(builder.use("rf"), "get", builder.use("fk")),
                                        part.fail,
                                    ),
                                ),
                                part.fail,
                            ),
                        ),
                        _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("fv"))),
                        push(builder, builder.use("exprs"), _glsl_value_expression(builder, builder.use("fv"))),
                    ),
                ),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    host_call_record(
                        builder,
                        "h_stmt",
                        builder.entry("mod", builder.use("mod")),
                        builder.entry("out", builder.use("out")),
                        builder.entry("ty", outer(builder)),
                        builder.entry(
                            "expr",
                            builder.concatenate(
                                _ir_of(builder, builder.use("mod"), outer(builder)),
                                builder.string("("),
                                builder.join(builder.use("exprs"), ", "),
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), "gstruct"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "gstruct", "id"),
                        inner_field(builder, "id"),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("gt_struct"),
            object_type(builder, "gtype"),
            builder.entry(
                "ir",
                builder.module_builder.panic(builder.string("glsl: a struct is spelled by its module (gmod.ir)")),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("gt_struct"),
            object_type(builder, "gstruct"),
            builder.entry("id", inner_field(builder, "id")),
            builder.entry("name", inner_field(builder, "name")),
            builder.entry("keys", inner_field(builder, "keys")),
            builder.entry("elems", inner_field(builder, "elems")),
        )
    )
    _bind_implementation(builder, out, "gt_struct")
    _set_implementation(builder, out, "gt_struct")
    _struct_record(builder, out)
    out.append(
        builder.implement_interface(
            builder.use("gt_struct"),
            aspect_interface(builder, "field"),
            builder.entry(
                "field",
                body(
                    builder,
                    builder.let("key", argument(builder, "key")),
                    tm.gather_let(builder, "__fc"),
                    tm.part_option(
                        builder,
                        "__fc",
                        "s",
                        code_value_type(builder),
                        lambda fail: [
                            builder.let(
                                "s",
                                tm.unwrap_or(
                                    builder, _operand_eresult(builder, outer(builder), argument(builder, "value")), fail
                                ),
                            )
                        ],
                    ),
                    tm.part_option(
                        builder,
                        "__fc",
                        "ft",
                        eval_type(builder),
                        lambda fail: [
                            builder.let(
                                "ft0",
                                tm.member_type(
                                    builder,
                                    inner_field(builder, "keys"),
                                    inner_field(builder, "elems"),
                                    builder.use("key"),
                                ),
                            ),
                            builder.if_only(
                                builder.not_(builder.field(builder.use("ft0"), "is_some")),
                                fail(
                                    builder.concatenate(
                                        builder.string("glsl: "),
                                        inner_field(builder, "name"),
                                        builder.string(" has no field "),
                                        tm.key_string(builder, builder.use("key")),
                                    )
                                ),
                            ),
                            builder.let("ft", builder.field(builder.use("ft0"), "value")),
                        ],
                    ),
                    tm.fail_gathered(builder, "__fc", tm.fail_return(builder)),
                    tm.part_value(builder, "s"),
                    tm.part_value(builder, "ft"),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                code_value_code(builder, builder.use("s")),
                                _glsl_value_new(
                                    builder,
                                    builder.use("ft"),
                                    builder.concatenate(
                                        _glsl_value_expression(builder, builder.use("s")),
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
        "gt_fn",
        builder.string("fn"),
        builder.aspect_dispatch(
            lower_use(builder, "gtype_id"), lower_use(builder, "gfn_id"), aspect_id(builder, "function")
        ),
        body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), source_type(builder)))),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "other"), "gfn")),
                return_method(builder, bool_false(builder)),
            ),
            builder.if_only(
                builder.not_(
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "ret"),
                        lowered_interface_call_no_argument(
                            builder, "gfn", "ret", aspect_of(builder, xx(builder), argument(builder, "other"), "gfn")
                        ),
                    )
                ),
                return_method(builder, bool_false(builder)),
            ),
            builder.let("om", builder.map_new(string_type(builder), eval_type(builder))),
            count_let(builder, "on"),
            builder.foreach(
                lowered_interface_call_no_argument(
                    builder, "gfn", "params", aspect_of(builder, xx(builder), argument(builder, "other"), "gfn")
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
    out.append(
        builder.implement_interface(
            builder.use("gt_fn"),
            object_type(builder, "gtype"),
            builder.entry("ir", builder.module_builder.panic(builder.string("glsl: function type has no name"))),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("gt_fn"),
            object_type(builder, "gfn"),
            builder.entry("params", inner_field(builder, "params")),
            builder.entry("ret", inner_field(builder, "ret")),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("gt_fn"),
            aspect_interface(builder, "function"),
            builder.entry(
                "call",
                body(
                    builder,
                    builder.let("out", instructions_new(builder)),
                    # the callee, the argument count and every argument are converted before any failure
                    # leaves: the errors of all of them are the call's
                    tm.gather_let(builder, "__gc"),
                    tm.part_option(
                        builder,
                        "__gc",
                        "f",
                        code_value_type(builder),
                        lambda fail: [
                            builder.let(
                                "f",
                                tm.unwrap_or(
                                    builder,
                                    _operand_eresult(builder, outer(builder), argument(builder, "function")),
                                    fail,
                                ),
                            ),
                            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("f"))),
                        ],
                    ),
                    builder.let("exprs", builder.list_new(string_type(builder))),
                    builder.module_builder.labeled(
                        "__gas",
                        builder.sequence(
                            count_let(builder, "np"),
                            count_loop(builder, "np", inner_field(builder, "params")),
                            # one parameter takes the argument itself (a tuple-viewed value too); more take its
                            # elements
                            builder.let(
                                "elems",
                                builder.if_else(
                                    builder.equal(builder.field(builder.use("np"), "v"), number(builder, 1)),
                                    builder.list_new(
                                        builder.module_builder.types_code_value(), argument(builder, "argument")
                                    ),
                                    tm.unwrap_or(
                                        builder,
                                        as_eresult(
                                            builder,
                                            _elements(builder, argument(builder, "argument")),
                                            builder.list_type(builder.module_builder.types_code_value()),
                                        ),
                                        tm.fail_collect(builder, "__gc", builder.module_builder.return_label("__gas")),
                                    ),
                                ),
                            ),
                            # the tuple's own code first (a literal's parts arrive code-free, their code hoisted into
                            # the literal's); one parameter: the argument is the element, its code travels in the
                            # converted operand
                            builder.if_only(
                                builder.not_(builder.equal(builder.field(builder.use("np"), "v"), number(builder, 1))),
                                _append_code(
                                    builder, builder.use("out"), code_value_code(builder, argument(builder, "argument"))
                                ),
                            ),
                            count_let(builder, "ne"),
                            count_loop(builder, "ne", builder.use("elems")),
                            builder.if_only(
                                builder.not_(
                                    builder.equal(
                                        builder.field(builder.use("ne"), "v"), builder.field(builder.use("np"), "v")
                                    )
                                ),
                                tm.fail_collect(builder, "__gc", builder.module_builder.return_label("__gas"))(
                                    builder.concatenate(
                                        builder.string("glsl: call has "),
                                        to_string(builder, builder.field(builder.use("ne"), "v")),
                                        builder.string(" arguments but the function takes "),
                                        to_string(builder, builder.field(builder.use("np"), "v")),
                                    ),
                                ),
                            ),
                            builder.let("pmap", builder.map_new(string_type(builder), eval_type(builder))),
                            builder.let("pn", builder.record(builder.entry("v", builder.int_of(0)))),
                            builder.foreach(
                                inner_field(builder, "params"),
                                "p",
                                builder.sequence(
                                    builder.call_method(
                                        builder.use("pmap"),
                                        "put",
                                        builder.tuple(
                                            to_string(builder, builder.field(builder.use("pn"), "v")), builder.use("p")
                                        ),
                                    ),
                                    builder.increment(builder.field(builder.use("pn"), "v")),
                                ),
                            ),
                            builder.let("i", builder.record(builder.entry("v", builder.int_of(0)))),
                            builder.foreach(
                                builder.use("elems"),
                                "ec",
                                builder.sequence(
                                    builder.module_builder.labeled(
                                        "__gal",
                                        builder.sequence(
                                            builder.let(
                                                "v",
                                                tm.unwrap_or(
                                                    builder,
                                                    _operand_eresult(
                                                        builder,
                                                        builder.call_method(
                                                            builder.use("pmap"),
                                                            "get",
                                                            to_string(builder, builder.field(builder.use("i"), "v")),
                                                        ),
                                                        builder.use("ec"),
                                                    ),
                                                    tm.fail_collect(
                                                        builder, "__gc", builder.module_builder.return_label("__gal")
                                                    ),
                                                ),
                                            ),
                                            _append_code(
                                                builder, builder.use("out"), code_value_code(builder, builder.use("v"))
                                            ),
                                            push(
                                                builder,
                                                builder.use("exprs"),
                                                _glsl_value_expression(builder, builder.use("v")),
                                            ),
                                        ),
                                    ),
                                    builder.increment(builder.field(builder.use("i"), "v")),
                                ),
                            ),
                        ),
                    ),
                    tm.fail_gathered(builder, "__gc", tm.fail_return(builder)),
                    tm.part_value(builder, "f"),
                    builder.let(
                        "call",
                        builder.concatenate(
                            _glsl_value_expression(builder, builder.use("f")),
                            builder.string("("),
                            builder.join(builder.use("exprs"), ", "),
                            builder.string(")"),
                        ),
                    ),
                    builder.if_only(
                        has_aspect(builder, xx(builder), inner_field(builder, "ret"), "gvoid"),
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
                                "h_stmt",
                                builder.entry("mod", _current_module(builder)),
                                builder.entry("out", builder.use("out")),
                                builder.entry("ty", inner_field(builder, "ret")),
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
    ids.append(lower_use(builder, "ggtype_m_id"))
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
        "gt_global",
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
                        "h_gval",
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), "ggtype_m"),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "base"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "ggtype_m", "base"),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("gt_global"),
            object_type(builder, "ggtype_m"),
            builder.entry("name", inner_field(builder, "name")),
            builder.entry("base", inner_field(builder, "base")),
        )
    )

    def self_argument(receiver_field):
        """The receiver of a builtin aspect method implementation (`receiver_field` its record field) as a global
        value."""
        return host_call_record(
            builder, "h_gval", builder.entry("xx", xx(builder)), builder.entry("cv", argument(builder, receiver_field))
        )

    base_argument = host_call_record(
        builder, "h_gval", builder.entry("xx", xx(builder)), builder.entry("cv", argument(builder, "base"))
    )
    for operator_name in binary_operators:
        out.append(
            builder.implement_interface(
                builder.use("gt_global"),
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
                builder.use("gt_global"),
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
            builder.use("gt_global"),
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
            builder.use("gt_global"),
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
            builder.use("gt_global"),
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
        "gt_block",
        builder.concatenate(builder.string("uniform block "), inner_field(builder, "name")),
        builder.aspect_dispatch(lower_use(builder, "gblock_m_id"), aspect_id(builder, "field")),
        can_cast_from_self(builder),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "gblock_m"),
                    builder.equal(
                        inner_field(builder, "name"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "gblock_m", "name"),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("gt_block"),
            object_type(builder, "gblock_m"),
            builder.entry("fields", inner_field(builder, "fields")),
            builder.entry("name", inner_field(builder, "name")),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("gt_block"),
            aspect_interface(builder, "field"),
            builder.entry(
                "field",
                body(
                    builder,
                    builder.let("key", argument(builder, "key")),
                    builder.let(
                        "ff",
                        tm.member_find(
                            builder,
                            inner_field(builder, "fields"),
                            lowered_object_type(builder, "gfield"),
                            lambda member: builder.call_method(member, "key", builder.tuple()),
                            builder.use("key"),
                        ),
                    ),
                    builder.if_only(
                        builder.field(builder.use("ff"), "is_some"),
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
                                            builder.field(builder.use("ff"), "value", "m"), "ty", builder.tuple()
                                        ),
                                        builder.concatenate(
                                            inner_field(builder, "ref"),
                                            builder.string(".f"),
                                            to_string(builder, builder.field(builder.use("ff"), "value", "at")),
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
                                tm.key_string(builder, builder.use("key")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _define_module(builder, out):
    method(
        builder, out, "gmod", "xx", builder.tuple(), builder.types_expr_context(), inner_field(builder, "xx", "value")
    )
    out.append(
        builder.method_implementation(
            builder.use("gmod"),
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
        "gmod",
        "fresh",
        builder.tuple(),
        string_type(builder),
        builder.sequence(
            builder.let("n", inner_field(builder, "n")),
            builder.increment(inner_field(builder, "n")),
            builder.return_(builder.concatenate(builder.string("t"), to_string(builder, builder.use("n")))),
        ),
    )
    method(
        builder,
        out,
        "gmod",
        "mint",
        string_type(builder),
        string_type(builder),
        builder.sequence(
            builder.let("n", inner_field(builder, "n")),
            builder.increment(inner_field(builder, "n")),
            builder.return_(
                builder.concatenate(
                    tm.identifier_of(builder, builder.use("arg")),
                    builder.string("_"),
                    to_string(builder, builder.use("n")),
                )
            ),
        ),
    )
    tm.module_definitions_lookup(builder, out, "gmod", "gdef")
    # A type's glsl spelling. A struct is declared once per identity, on first use: its field types first (a
    # nested struct's declaration precedes it), then `struct <name> { .. };` under a name minted from its hint.
    context = inner_field(builder, "xx", "value")
    method(
        builder,
        out,
        "gmod",
        "ir",
        eval_type(builder),
        string_type(builder),
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, context, builder.use("arg"), "gstruct")),
                return_method(
                    builder,
                    host_call_record(
                        builder, "h_ir", builder.entry("xx", context), builder.entry("ty", builder.use("arg"))
                    ),
                ),
            ),
            builder.return_(
                tm.define_once(
                    builder,
                    outer(builder),
                    aspect_call(builder, context, builder.use("arg"), "gstruct", "id"),
                    builder.sequence(
                        builder.let("parts", builder.list_new(string_type(builder))),
                        tm.zip_lists(
                            builder,
                            aspect_call(builder, context, builder.use("arg"), "gstruct", "keys"),
                            aspect_call(builder, context, builder.use("arg"), "gstruct", "elems"),
                            "fk",
                            "fty",
                            eval_type(builder),
                            builder.if_only(
                                builder.not_(
                                    or_bool(
                                        builder,
                                        or_bool(
                                            builder,
                                            has_aspect(builder, context, builder.use("fty"), "gscalar"),
                                            has_aspect(builder, context, builder.use("fty"), "gvec"),
                                        ),
                                        or_bool(
                                            builder,
                                            has_aspect(builder, context, builder.use("fty"), "gmat"),
                                            has_aspect(builder, context, builder.use("fty"), "gstruct"),
                                        ),
                                    )
                                ),
                                builder.module_builder.panic(
                                    builder.concatenate(
                                        builder.string("glsl: a struct field cannot have type "),
                                        type_description(builder, builder.use("fty")),
                                    )
                                ),
                            ),
                            push(
                                builder,
                                builder.use("parts"),
                                builder.concatenate(
                                    builder.string("  "),
                                    builder.call_method(outer(builder), "ir", builder.use("fty")),
                                    builder.string(" "),
                                    _member_identifier(
                                        builder,
                                        aspect_call(builder, context, builder.use("arg"), "gstruct", "keys"),
                                        builder.use("fk"),
                                    ),
                                    builder.string(";"),
                                ),
                            ),
                        ),
                        builder.let(
                            "sname",
                            builder.call_method(
                                outer(builder),
                                "mint",
                                aspect_call(builder, context, builder.use("arg"), "gstruct", "name"),
                            ),
                        ),
                        push(
                            builder,
                            inner_field(builder, "decls"),
                            builder.concatenate(
                                builder.string("struct "),
                                builder.use("sname"),
                                builder.string(" {\n"),
                                builder.join(builder.use("parts"), "\n"),
                                builder.string("\n};"),
                            ),
                        ),
                        builder.return_(builder.use("sname")),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.method_implementation(
            builder.use("gmod"),
            "decl",
            string_type(builder),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(push(builder, inner_field(builder, "decls"), builder.use("arg"))),
        ),
    )
    out.append(
        builder.method_implementation(
            builder.use("gmod"),
            "func_text",
            string_type(builder),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(push(builder, inner_field(builder, "funcs"), builder.use("arg"))),
        ),
    )
    # The name of a block's jump key, minted on the first exit or landing naming it: the block's result variable.
    method(
        builder,
        out,
        "gmod",
        "label_of",
        builder.types_jump_key(),
        string_type(builder),
        body(
            builder,
            builder.foreach(
                inner_field(builder, "labels"),
                "l",
                builder.if_only(
                    builder.equal(builder.call_method(builder.use("l"), "key", builder.tuple()), builder.use("arg")),
                    return_method(builder, builder.call_method(builder.use("l"), "name", builder.tuple())),
                ),
            ),
            builder.let("n", inner_field(builder, "n")),
            builder.increment(inner_field(builder, "n")),
            builder.let("name", builder.concatenate(builder.string("l"), to_string(builder, builder.use("n")))),
            push(
                builder,
                inner_field(builder, "labels"),
                construct(
                    builder,
                    "glabel",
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
        "gmod",
        "declare",
        builder.record(builder.entry("text", string_type(builder)), builder.entry("name", string_type(builder))),
        string_type(builder),
        builder.sequence(
            push(builder, inner_field(builder, "decls"), argument(builder, "text")),
            builder.return_(argument(builder, "name")),
        ),
    )
    method(
        builder,
        out,
        "gmod",
        "block",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("layout", string_type(builder)),
            builder.entry("fields", builder.list_type(object_type(builder, "gfield"))),
        ),
        string_type(builder),
        builder.sequence(
            builder.let("all", builder.list_new(string_type(builder))),
            count_let(builder, "fi"),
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
                "f",
                builder.sequence(
                    push(
                        builder,
                        builder.use("all"),
                        builder.concatenate(
                            builder.string("  "),
                            _ir_of(
                                builder, outer(builder), builder.call_method(builder.use("f"), "ty", builder.tuple())
                            ),
                            builder.string(" f"),
                            to_string(builder, builder.field(builder.use("fi"), "v")),
                            builder.string(";"),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("fi"), "v")),
                ),
            ),
            push(
                builder,
                builder.use("all"),
                builder.concatenate(builder.string("} "), argument(builder, "name"), builder.string(";")),
            ),
            push(builder, inner_field(builder, "decls"), builder.join(builder.use("all"), "\n")),
            builder.return_(argument(builder, "name")),
        ),
    )
    method(
        builder,
        out,
        "gmod",
        "func",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("params", builder.list_type(string_type(builder))),
            builder.entry("ty", eval_type(builder)),
            builder.entry("body", builder.module_builder.types_expr()),
            builder.entry("public", bool_type(builder)),
        ),
        eresult_string_type(builder),
        body(
            builder,
            # A public function keeps its name (the shader's entry point); any other function's name is a hint,
            # minted into a module-unique symbol.
            builder.let(
                "fname",
                builder.if_else(
                    argument(builder, "public"),
                    argument(builder, "name"),
                    builder.call_method(outer(builder), "mint", argument(builder, "name")),
                ),
            ),
            builder.let("loc", builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body"))),
            builder.let(
                "ptypes",
                aspect_call(builder, inner_field(builder, "xx", "value"), argument(builder, "ty"), "gfn", "params"),
            ),
            builder.let(
                "fret", aspect_call(builder, inner_field(builder, "xx", "value"), argument(builder, "ty"), "gfn", "ret")
            ),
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
            builder.let(
                "entries",
                builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_binding()),
            ),
            builder.let("pi", builder.record(builder.entry("i", builder.int_of(0)))),
            builder.let("sig", builder.list_new(string_type(builder))),
            builder.let("pdecls", instructions_new(builder)),
            builder.foreach(
                builder.use("ptypes"),
                "pty",
                builder.sequence(
                    builder.let(
                        "an",
                        builder.concatenate(
                            builder.string("a"), to_string(builder, builder.field(builder.use("pi"), "i"))
                        ),
                    ),
                    push(
                        builder,
                        builder.use("pdecls"),
                        declaration_instruction(
                            builder, _ir_of(builder, outer(builder), builder.use("pty")), builder.use("an")
                        ),
                    ),
                    push(
                        builder,
                        builder.use("sig"),
                        builder.concatenate(
                            _ir_of(builder, outer(builder), builder.use("pty")),
                            builder.string(" "),
                            builder.use("an"),
                        ),
                    ),
                    builder.call_method(
                        builder.use("entries"),
                        "put",
                        builder.tuple(
                            builder.call_method(
                                builder.use("pnames"), "get", to_string(builder, builder.field(builder.use("pi"), "i"))
                            ),
                            construct(
                                builder,
                                "gbinding",
                                builder.entry("ty", builder.use("pty")),
                                builder.entry("name", builder.use("an")),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("pi"), "i")),
                ),
            ),
            builder.let(
                "is_void", has_aspect(builder, inner_field(builder, "xx", "value"), builder.use("fret"), "gvoid")
            ),
            builder.let("vx", builder.call(builder.eval_builtin("eval_context"), builder.tuple())),
            builder.let(
                "sc",
                builder.call(
                    builder.eval_builtin("scope"),
                    builder.record(
                        builder.entry("vx", builder.use("vx")), builder.entry("entries", builder.use("entries"))
                    ),
                ),
            ),
            builder.let("tgt", construct(builder, "gtarget", builder.entry("mod", outer(builder)))),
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
                        builder.entry("exception_type", builder.module_builder.option_none_type()),
                    ),
                ),
            ),
            builder.let(
                "r",
                unwrap_method(
                    builder,
                    builder.call(
                        builder.module_builder.eval_const_eval_function(),
                        builder.record(
                            builder.entry("xx", builder.use("ctx")), builder.entry("staged", argument(builder, "body"))
                        ),
                    ),
                    string_type(builder),
                ),
            ),
            builder.let("ended", code_value_ended(builder, builder.use("r"))),
            builder.if_only(
                and_bool(
                    builder,
                    builder.not_(builder.use("ended")),
                    and_bool(builder, builder.use("is_void"), _is_glsl(builder, builder.use("ctx"), builder.use("r"))),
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
                    builder, builder.use("need_cast"), builder.not_(code_value_has_value(builder, builder.use("r")))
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
                        "v",
                        unwrap_method(
                            builder,
                            as_eresult(
                                builder,
                                _operand(
                                    builder,
                                    builder.use("ctx"),
                                    builder.use("loc"),
                                    builder.use("fret"),
                                    code_value_of(
                                        builder,
                                        code_none(builder, builder.use("loc")),
                                        code_value_value(builder, builder.use("r")),
                                    ),
                                ),
                                code_value_type(builder),
                            ),
                            string_type(builder),
                        ),
                    ),
                    _append_code(builder, builder.use("tail"), code_value_code(builder, builder.use("v"))),
                    push(
                        builder,
                        builder.use("tail"),
                        statement_instruction(
                            builder,
                            builder.concatenate(
                                builder.string("return "),
                                _glsl_value_expression(builder, builder.use("v")),
                                builder.string(";"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("body", host_call(builder, "h_insts", code_value_code(builder, builder.use("r")))),
            builder.let(
                "laid",
                host_call_record(
                    builder,
                    "h_resolve",
                    builder.entry("mod", outer(builder)),
                    builder.entry("insts", builder.use("body")),
                    builder.entry("params", builder.use("pdecls")),
                    builder.entry(
                        "end",
                        builder.if_else(
                            builder.use("is_void"),
                            builder.option_some(
                                instructions_lowered_type(builder),
                                builder.list_new(
                                    lowered_object_type(builder, "ginst"),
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
            builder.foreach(builder.use("tail"), "i0", push(builder, builder.use("laid"), builder.use("i0"))),
            builder.let("all", builder.list_new(string_type(builder))),
            push(
                builder,
                builder.use("all"),
                builder.concatenate(
                    _ir_of(builder, outer(builder), builder.use("fret")),
                    builder.string(" "),
                    builder.use("fname"),
                    builder.string("("),
                    builder.join(builder.use("sig"), ", "),
                    builder.string(") {"),
                ),
            ),
            builder.foreach(
                host_call(builder, "h_flow_render", builder.use("laid")),
                "l0",
                push(builder, builder.use("all"), builder.use("l0")),
            ),
            push(builder, builder.use("all"), builder.string("}")),
            push(builder, inner_field(builder, "funcs"), builder.join(builder.use("all"), "\n")),
            builder.return_(builder.eresult_ok(string_type(builder), builder.use("fname"))),
        ),
    )
    method(
        builder,
        out,
        "gmod",
        "render",
        builder.tuple(),
        _render_type(builder),
        builder.sequence(
            builder.let("all", builder.list_new(string_type(builder))),
            push(builder, builder.use("all"), builder.string("#version 300 es")),
            push(builder, builder.use("all"), builder.string("precision highp float;")),
            builder.foreach(inner_field(builder, "decls"), "d", push(builder, builder.use("all"), builder.use("d"))),
            builder.foreach(inner_field(builder, "funcs"), "f", push(builder, builder.use("all"), builder.use("f"))),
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
    """An `if` arm's accounting over its result `cv_var`, a block labeled `label`: its errors are added to the
    expr_err list `c` and leave the block."""
    fail = tm.fail_collect(builder, collector, builder.module_builder.return_label(label))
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
            tm.arms_branch(
                builder,
                code_value_variable,
                valued,
                [
                    tm.arms_first_valued(builder, code_value_value_type(builder, builder.use(code_value_variable))),
                    builder.let(
                        "bv",
                        tm.unwrap_or(
                            builder,
                            _operand_eresult(
                                builder,
                                builder.field(builder.use("st"), "ty", "value"),
                                builder.use(code_value_variable),
                            ),
                            fail,
                        ),
                    ),
                    _append_code(builder, builder.use("bo"), code_value_code(builder, builder.use("bv"))),
                    push(
                        builder,
                        builder.use("bo"),
                        statement_instruction_writes(
                            builder,
                            builder.concatenate(
                                builder.field(builder.use("st"), "res"),
                                builder.string(" = "),
                                _glsl_value_expression(builder, builder.use("bv")),
                                builder.string(";"),
                            ),
                            builder.list_new(string_type(builder), builder.field(builder.use("st"), "res")),
                        ),
                    ),
                ],
                [_append_code(builder, builder.use("bo"), code_value_code(builder, builder.use(code_value_variable)))],
                [],
            ),
        ),
    )


def _push_all(builder, instructions):
    return builder.foreach(instructions, "i0", push(builder, builder.use("out"), builder.use("i0")))


def _define_target(builder, out):
    out.append(
        builder.implement_interface(
            builder.use("gtarget"),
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
                    builder.let("st", builder.record(builder.entry("any", builder.int_of(0)))),
                    builder.foreach(
                        argument(builder, "entries"),
                        "en",
                        builder.sequence(
                            _append_code(builder, builder.use("out"), builder.use("en")),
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
            # A jump to a block's landing (the fall-through of a valueless block with return sites) is an exit of
            # that block storing nothing, laid out by where the block lands as any exit (h_resolve: nothing where
            # control falls through anyway, `break`/`continue`/`return` or an outlined body's return otherwise).
            builder.entry(
                "jump",
                builder.eresult_ok(
                    code_type(builder),
                    _code_of(
                        builder,
                        builder.list_new(
                            lowered_object_type(builder, "ginst"),
                            exit_instruction(
                                builder,
                                builder.call_method(inner_field(builder, "mod"), "label_of", argument(builder, "dest")),
                                builder.option_none(string_type(builder)),
                            ),
                        ),
                    ),
                ),
            ),
            # A valued block's result is its variable, named by its label (declared by h_resolve).
            builder.entry(
                "land",
                body(
                    builder,
                    builder.let(
                        "lbl", builder.call_method(inner_field(builder, "mod"), "label_of", argument(builder, "dest"))
                    ),
                    builder.let(
                        "code",
                        _code_of(
                            builder,
                            builder.list_new(
                                lowered_object_type(builder, "ginst"),
                                land_instruction(
                                    builder,
                                    builder.use("lbl"),
                                    builder.match_of(
                                        argument(builder, "argument"),
                                        "at",
                                        None,
                                        builder.entry(
                                            "some",
                                            builder.option_some(
                                                string_type(builder),
                                                _ir_of(builder, inner_field(builder, "mod"), builder.use("at")),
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
                            "at",
                            None,
                            builder.entry(
                                "some",
                                ok_code_value(
                                    builder,
                                    code_value_of(
                                        builder,
                                        builder.use("code"),
                                        _glsl_value_temporary(builder, builder.use("at"), builder.use("lbl")),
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
            tm.exit_value_hook(
                builder,
                lambda code_value: _is_glsl(builder, xx(builder), code_value),
                lambda code_value: builder.if_else(
                    has_aspect(builder, xx(builder), code_value_value_type(builder, code_value), "ggtype_m"),
                    unwrap_method(
                        builder,
                        as_eresult(
                            builder,
                            _operand(
                                builder,
                                xx(builder),
                                loc(builder),
                                aspect_call(
                                    builder, xx(builder), code_value_value_type(builder, code_value), "ggtype_m", "base"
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
                            builder.call_method(inner_field(builder, "mod"), "label_of", argument(builder, "dest")),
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
                    builder.let("mod", _current_module(builder)),
                    builder.let("out", instructions_new(builder)),
                    tm.arms_state(builder, builder.entry("res", _fresh(builder, builder.use("mod")))),
                    count_let(builder, "nc"),
                    count_loop(builder, "nc", argument(builder, "conditions")),
                    builder.let("ci", builder.record(builder.entry("v", builder.int_of(0)))),
                    # every arm's value is converted before any failure leaves: the errors of all of them are the
                    # if's (a condition arrives converted to `bool` by the `condition` hook, as it was evaluated)
                    tm.gather_let(builder, "__ic"),
                    builder.foreach(
                        argument(builder, "conditions"),
                        "br",
                        builder.sequence(
                            builder.let("c", builder.field(builder.use("br"), "condition")),
                            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("c"))),
                            push(
                                builder,
                                builder.use("out"),
                                control_instruction(
                                    builder,
                                    "if",
                                    builder.concatenate(
                                        builder.string("if ("),
                                        _glsl_value_expression(builder, builder.use("c")),
                                        builder.string(") {"),
                                    ),
                                ),
                            ),
                            builder.let("bo", instructions_new(builder)),
                            builder.let("b", builder.field(builder.use("br"), "body")),
                            _if_branch_statements(builder, "b", "__ic", "__ibl"),
                            _push_all(builder, builder.use("bo")),
                            builder.increment(builder.field(builder.use("ci"), "v")),
                            builder.if_else(
                                or_bool(
                                    builder,
                                    builder.module_builder.operator_lt(
                                        builder.field(builder.use("ci"), "v"), builder.field(builder.use("nc"), "v")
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
                            builder.let("bo", instructions_new(builder)),
                            builder.let("b", builder.field(argument(builder, "else"), "value")),
                            _if_branch_statements(builder, "b", "__ic", "__iel"),
                            _push_all(builder, builder.use("bo")),
                            push(builder, builder.use("out"), control_instruction(builder, "close", "}")),
                        ),
                    ),
                    tm.fail_gathered(builder, "__ic", tm.fail_return(builder)),
                    builder.if_only(
                        builder.not_(builder.field(argument(builder, "else"), "is_some")), tm.arms_no_else(builder)
                    ),
                    builder.let(
                        "depth",
                        builder.record(
                            builder.entry(
                                "v",
                                builder.module_builder.operator_sub(
                                    builder.field(builder.use("nc"), "v"), number(builder, 2)
                                ),
                            )
                        ),
                    ),
                    builder.foreach(
                        argument(builder, "conditions"),
                        "_",
                        builder.if_only(
                            builder.module_builder.operator_ge(
                                builder.field(builder.use("depth"), "v"), number(builder, 0)
                            ),
                            builder.sequence(
                                push(builder, builder.use("out"), control_instruction(builder, "close", "}")),
                                builder.module_builder.set(
                                    builder.field(builder.use("depth"), "v"),
                                    builder.module_builder.operator_sub(
                                        builder.field(builder.use("depth"), "v"), number(builder, 1)
                                    ),
                                ),
                            ),
                        ),
                    ),
                    *tm.arms_finish(builder, _code_of(builder, builder.use("out")), "if"),
                    builder.let("all", instructions_new(builder)),
                    push(
                        builder,
                        builder.use("all"),
                        declaration_instruction(
                            builder,
                            _ir_of(builder, builder.use("mod"), builder.field(builder.use("st"), "ty", "value")),
                            builder.field(builder.use("st"), "res"),
                        ),
                    ),
                    builder.foreach(builder.use("out"), "i0", push(builder, builder.use("all"), builder.use("i0"))),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                _code_of(builder, builder.use("all")),
                                _glsl_value_temporary(
                                    builder,
                                    builder.field(builder.use("st"), "ty", "value"),
                                    builder.field(builder.use("st"), "res"),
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
    """The `fail` of a failing host function (`fn_fails`): its errors leave it."""
    return tm.Fail(
        lambda message: fail_error(builder, loc(builder), message), lambda errors: tm.fail_errors(builder, errors), True
    )


def _field_fail(builder, label):
    """The `fail` of one part of `h_fields`: its errors are added to `__hfc` and it leaves the block `label`."""
    return tm.fail_collect(builder, "__hfc", builder.module_builder.return_label(label))


def _define_hooks(builder, out):
    _function_definition(builder, out, "h_var_code", string_type(builder), string_type(builder))
    _function_definition(
        builder,
        out,
        "h_fields",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        builder.list_type(object_type(builder, "gfield")),
    )
    function_fails(builder, "h_fields")
    function_implementation(
        builder,
        out,
        "h_var_code",
        body(
            builder,
            builder.let(
                "st",
                builder.record(
                    builder.entry("kind", builder.list_new(builder.module_builder.types_byte())),
                    builder.entry("n", builder.string_constant("")),
                ),
            ),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "b",
                builder.if_else(
                    and_bool(
                        builder,
                        builder.module_builder.operator_ge(
                            builder.module_builder.as_(builder.use("b"), int_type(builder)), number(builder, ord("0"))
                        ),
                        builder.module_builder.operator_le(
                            builder.module_builder.as_(builder.use("b"), int_type(builder)), number(builder, ord("9"))
                        ),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("st"), "n"),
                        host_call(
                            builder, "h_utf8", builder.list_new(builder.module_builder.types_byte(), builder.use("b"))
                        ),
                    ),
                    push(builder, builder.field(builder.use("st"), "kind"), builder.use("b")),
                ),
            ),
            builder.let("kind", host_call(builder, "h_utf8", builder.field(builder.use("st"), "kind"))),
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
                    builder.field(builder.use("st"), "n"),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_fields",
        body(
            builder,
            builder.let("fields", builder.list_new(lowered_object_type(builder, "gfield"))),
            builder.let("pairs", _elements(builder, argument(builder, "cv"))),
            # every field is checked before any failure leaves: the errors of all of them are the block's
            tm.gather_let(builder, "__hfc"),
            builder.foreach(
                builder.use("pairs"),
                "pc",
                builder.module_builder.labeled(
                    "__hfl",
                    builder.sequence(
                        builder.let(
                            "pair",
                            tm.unwrap_or(
                                builder,
                                as_eresult(
                                    builder,
                                    _elements(builder, builder.use("pc")),
                                    builder.list_type(builder.module_builder.types_code_value()),
                                ),
                                _field_fail(builder, "__hfl"),
                            ),
                        ),
                        count_let(builder, "n2"),
                        count_loop(builder, "n2", builder.use("pair")),
                        builder.if_only(
                            builder.not_(builder.equal(builder.field(builder.use("n2"), "v"), number(builder, 2))),
                            _field_fail(builder, "__hfl")("glsl: a block field is a (key, type) tuple"),
                        ),
                        builder.let("i", builder.record(builder.entry("v", builder.int_of(0)))),
                        builder.let(
                            "fkey",
                            builder.record(
                                builder.entry("v", builder.option_none(builder.module_builder.types_constkey()))
                            ),
                        ),
                        builder.foreach(
                            builder.use("pair"),
                            "pe",
                            builder.sequence(
                                builder.if_only(
                                    builder.equal(builder.field(builder.use("i"), "v"), number(builder, 0)),
                                    builder.module_builder.labeled(
                                        "__hfk",
                                        builder.sequence(
                                            builder.module_builder.set(
                                                builder.field(builder.use("fkey"), "v"),
                                                builder.call(
                                                    builder.eval_builtin("constkey_extract"),
                                                    builder.record(
                                                        builder.entry("xx", xx(builder)),
                                                        builder.entry(
                                                            "value", code_value_value(builder, builder.use("pe"))
                                                        ),
                                                    ),
                                                ),
                                            ),
                                            builder.if_only(
                                                builder.not_(
                                                    builder.field(builder.field(builder.use("fkey"), "v"), "is_some")
                                                ),
                                                _field_fail(builder, "__hfk")(
                                                    "glsl: a block field's key must be a constant key"
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.if_only(
                                    builder.equal(builder.field(builder.use("i"), "v"), number(builder, 1)),
                                    builder.module_builder.labeled(
                                        "__hft",
                                        builder.sequence(
                                            builder.let("ptycv", builder.use("pe")),
                                            builder.let(
                                                "tk",
                                                aspect_lookup(
                                                    builder,
                                                    xx(builder),
                                                    code_value_value_type(builder, builder.use("ptycv")),
                                                    aspect_interface(builder, "type"),
                                                ),
                                            ),
                                            builder.if_only(
                                                builder.not_(builder.field(builder.use("tk"), "is_some")),
                                                _field_fail(builder, "__hft")(
                                                    "glsl: block field type must be a constant type"
                                                ),
                                            ),
                                            builder.let(
                                                "fty",
                                                interface_call(
                                                    builder,
                                                    aspect_interface(builder, "type"),
                                                    "type",
                                                    builder.field(builder.use("tk"), "value"),
                                                    code_value_value(builder, builder.use("ptycv")),
                                                ),
                                            ),
                                            builder.if_only(
                                                builder.not_(
                                                    or_bool(
                                                        builder,
                                                        has_aspect(builder, xx(builder), builder.use("fty"), "gscalar"),
                                                        or_bool(
                                                            builder,
                                                            has_aspect(
                                                                builder, xx(builder), builder.use("fty"), "gvec"
                                                            ),
                                                            has_aspect(
                                                                builder, xx(builder), builder.use("fty"), "gmat"
                                                            ),
                                                        ),
                                                    )
                                                ),
                                                _field_fail(builder, "__hft")(
                                                    builder.concatenate(
                                                        builder.string("glsl: a block field cannot have type "),
                                                        type_description(builder, builder.use("fty")),
                                                    ),
                                                ),
                                            ),
                                            # a field whose key failed is left out (its errors leave the function)
                                            builder.if_only(
                                                builder.field(builder.field(builder.use("fkey"), "v"), "is_some"),
                                                push(
                                                    builder,
                                                    builder.use("fields"),
                                                    construct(
                                                        builder,
                                                        "gfield",
                                                        builder.entry(
                                                            "key",
                                                            builder.field(
                                                                builder.field(builder.use("fkey"), "v"), "value"
                                                            ),
                                                        ),
                                                        builder.entry("ty", builder.use("fty")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.increment(builder.field(builder.use("i"), "v")),
                            ),
                        ),
                    ),
                ),
            ),
            tm.fail_gathered(builder, "__hfc", _fail_function(builder)),
            builder.return_(builder.use("fields")),
        ),
    )
    _definition_functions(builder, out)


def _definition_functions(builder, out):
    """The declarations as host functions over the module (`c_<kind>`; the host-facing `<kind>` unwraps the module
    object): each yields the lowering wrapper over the glsl type naming the symbol (`gt_global` for a variable, a
    builtin variable or a function, `gt_block` for a uniform block), so a declaration is a host value, and an empty
    of that type inside a glsl body. A wrong argument is a panic: this runtime is the program's compile time.
    """
    pair_type = builder.module_builder.tuple_of(builder.module_builder.types_constkey(), eval_type(builder))

    def wrap(object_name, *fields):
        return tm.lower_wrapper(builder, construct(builder, object_name, *fields))

    def module_context():
        return builder.call_method(argument(builder, "mod"), "xx", builder.tuple())

    def variable_ok(sampler):
        ok = or_bool(
            builder,
            has_aspect(builder, builder.use("cx"), argument(builder, "ty"), "gscalar"),
            or_bool(
                builder,
                has_aspect(builder, builder.use("cx"), argument(builder, "ty"), "gvec"),
                has_aspect(builder, builder.use("cx"), argument(builder, "ty"), "gmat"),
            ),
        )
        return (
            or_bool(builder, ok, has_aspect(builder, builder.use("cx"), argument(builder, "ty"), "gsampler"))
            if sampler
            else ok
        )

    gl_vars = []
    for gl_variable in GL_VARIABLES:
        gl_vars.append(builder.entry(gl_variable[0], builder.string(gl_variable[1] + gl_variable[2])))
    _function_definition(
        builder,
        out,
        "c_gl_fn",
        builder.record(builder.entry("name", string_type(builder))),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        out,
        "c_gl_fn",
        body(
            builder,
            builder.let("vars", builder.map_new(string_type(builder), string_type(builder), *gl_vars)),
            builder.if_only(
                builder.not_(builder.call_method(builder.use("vars"), "has", argument(builder, "name"))),
                builder.module_builder.panic(
                    builder.concatenate(builder.string("glsl: no builtin variable "), argument(builder, "name"))
                ),
            ),
            builder.let(
                "vty",
                _type_of(
                    builder,
                    host_call(
                        builder,
                        "h_parse_desc",
                        host_call(
                            builder,
                            "h_var_code",
                            builder.call_method(builder.use("vars"), "get", argument(builder, "name")),
                        ),
                    ),
                ),
            ),
            builder.return_(
                wrap(
                    "gt_global",
                    builder.entry("name", argument(builder, "name")),
                    builder.entry("base", builder.use("vty")),
                )
            ),
        ),
    )
    for kind, prefix in [
        ("in_fn", "in "),
        ("out_fn", "out "),
        ("uniform_fn", "uniform "),
    ]:
        _function_definition(
            builder,
            out,
            "c_" + kind,
            builder.record(
                builder.entry("mod", _glsl_module_type(builder)),
                builder.entry("name", string_type(builder)),
                builder.entry("ty", eval_type(builder)),
            ),
            builder.module_builder.eval_value(),
        )
        function_implementation(
            builder,
            out,
            "c_" + kind,
            body(
                builder,
                builder.let("cx", module_context()),
                builder.if_only(
                    builder.not_(variable_ok(kind == "uniform_fn")),
                    builder.module_builder.panic(
                        builder.concatenate(
                            builder.string("glsl: a variable cannot have type "),
                            type_description(builder, argument(builder, "ty")),
                        )
                    ),
                ),
                builder.call_method(
                    argument(builder, "mod"),
                    "declare",
                    builder.record(
                        builder.entry(
                            "text",
                            builder.concatenate(
                                builder.string(prefix),
                                _ir_of(builder, argument(builder, "mod"), argument(builder, "ty")),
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
                        "gt_global",
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("base", argument(builder, "ty")),
                    )
                ),
            ),
        )
    _function_definition(
        builder,
        out,
        "c_uniform_block_fn",
        builder.record(
            builder.entry("mod", _glsl_module_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("layout", string_type(builder)),
            builder.entry("fields", builder.list_type(pair_type)),
        ),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        out,
        "c_uniform_block_fn",
        body(
            builder,
            builder.let("cx", module_context()),
            builder.let("fs", builder.list_new(lowered_object_type(builder, "gfield"))),
            builder.foreach(
                argument(builder, "fields"),
                "pr",
                builder.sequence(
                    builder.let("fty", builder.module_builder.field(builder.use("pr"), builder.number(1))),
                    builder.if_only(
                        builder.not_(
                            or_bool(
                                builder,
                                has_aspect(builder, builder.use("cx"), builder.use("fty"), "gscalar"),
                                or_bool(
                                    builder,
                                    has_aspect(builder, builder.use("cx"), builder.use("fty"), "gvec"),
                                    has_aspect(builder, builder.use("cx"), builder.use("fty"), "gmat"),
                                ),
                            )
                        ),
                        builder.module_builder.panic(
                            builder.concatenate(
                                builder.string("glsl: a block field cannot have type "),
                                type_description(builder, builder.use("fty")),
                            )
                        ),
                    ),
                    push(
                        builder,
                        builder.use("fs"),
                        construct(
                            builder,
                            "gfield",
                            builder.entry("key", builder.module_builder.field(builder.use("pr"), builder.number(0))),
                            builder.entry("ty", builder.use("fty")),
                        ),
                    ),
                ),
            ),
            builder.let(
                "ref",
                builder.call_method(
                    argument(builder, "mod"),
                    "block",
                    builder.record(
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("layout", argument(builder, "layout")),
                        builder.entry("fields", builder.use("fs")),
                    ),
                ),
            ),
            builder.return_(
                wrap(
                    "gt_block",
                    builder.entry("name", argument(builder, "name")),
                    builder.entry("ref", builder.use("ref")),
                    builder.entry("fields", builder.use("fs")),
                )
            ),
        ),
    )
    for kind, public in [("func_fn", False), ("export_fn", True)]:
        _function_definition(
            builder,
            out,
            "c_" + kind,
            builder.record(
                builder.entry("mod", _glsl_module_type(builder)),
                builder.entry("name", string_type(builder)),
                builder.entry("params", builder.list_type(string_type(builder))),
                builder.entry("ty", eval_type(builder)),
                builder.entry("body", builder.module_builder.types_expr()),
            ),
            builder.module_builder.eval_value(),
        )
        tm.function_module_throws(builder, "c_" + kind)
        function_implementation(
            builder,
            out,
            "c_" + kind,
            body(
                builder,
                builder.let("cx", module_context()),
                builder.if_only(
                    builder.not_(has_aspect(builder, builder.use("cx"), argument(builder, "ty"), "gfn")),
                    builder.module_builder.panic(
                        builder.concatenate(
                            builder.string("glsl ty must be a function type, not "),
                            type_description(builder, argument(builder, "ty")),
                        )
                    ),
                ),
                count_let(builder, "pn"),
                count_loop(builder, "pn", argument(builder, "params")),
                count_let(builder, "tn"),
                count_loop(
                    builder, "tn", aspect_call(builder, builder.use("cx"), argument(builder, "ty"), "gfn", "params")
                ),
                builder.if_only(
                    builder.not_(
                        builder.equal(builder.field(builder.use("pn"), "v"), builder.field(builder.use("tn"), "v"))
                    ),
                    builder.module_builder.panic(
                        builder.concatenate(
                            builder.string("glsl function has "),
                            to_string(builder, builder.field(builder.use("pn"), "v")),
                            builder.string(" parameter names but its type has "),
                            to_string(builder, builder.field(builder.use("tn"), "v")),
                            builder.string(" parameters"),
                        )
                    ),
                ),
                builder.let(
                    "sym",
                    tm.module_must(
                        builder,
                        builder.call_method(
                            argument(builder, "mod"),
                            "func",
                            builder.record(
                                builder.entry("name", argument(builder, "name")),
                                builder.entry("params", argument(builder, "params")),
                                builder.entry("ty", argument(builder, "ty")),
                                builder.entry("body", argument(builder, "body")),
                                builder.entry("public", builder.boolean(public)),
                            ),
                        ),
                    ),
                ),
                builder.return_(
                    wrap(
                        "gt_global",
                        builder.entry("name", builder.use("sym")),
                        builder.entry("base", argument(builder, "ty")),
                    )
                ),
            ),
        )


def _declaration_functions(builder, out):
    """The host-facing declarations (`GGFN_KINDS`): each unwraps the module object and calls its `c_<kind>`."""
    module_type = builder.field(builder.use("mod_o"), "type")
    pair_type = builder.module_builder.tuple_of(builder.module_builder.types_constkey(), eval_type(builder))
    for kind, fields in [
        ("gl_fn", [("name", string_type(builder))]),
        ("in_fn", [("mod", module_type), ("name", string_type(builder)), ("ty", eval_type(builder))]),
        ("out_fn", [("mod", module_type), ("name", string_type(builder)), ("ty", eval_type(builder))]),
        ("uniform_fn", [("mod", module_type), ("name", string_type(builder)), ("ty", eval_type(builder))]),
        (
            "uniform_block_fn",
            [
                ("mod", module_type),
                ("name", string_type(builder)),
                ("layout", string_type(builder)),
                ("fields", builder.list_type(pair_type)),
            ],
        ),
        (
            "func_fn",
            [
                ("mod", module_type),
                ("name", string_type(builder)),
                ("params", builder.list_type(string_type(builder))),
                ("ty", eval_type(builder)),
                ("body", builder.module_builder.types_expr()),
            ],
        ),
        (
            "export_fn",
            [
                ("mod", module_type),
                ("name", string_type(builder)),
                ("params", builder.list_type(string_type(builder))),
                ("ty", eval_type(builder)),
                ("body", builder.module_builder.types_expr()),
            ],
        ),
    ]:
        tm.function_definition(
            builder,
            out,
            "glsl",
            kind,
            builder.record(*[builder.entry(name, field_type) for name, field_type in fields]),
            builder.module_builder.eval_value(),
        )
        if kind in ("func_fn", "export_fn"):
            # Their bodies compile at the call: the errors are thrown to the module's top level.
            tm.function_module_throws(builder, kind)
        arguments = [
            builder.entry(
                name,
                (
                    builder.call_method(argument(builder, name), "m", builder.tuple())
                    if name == "mod"
                    else argument(builder, name)
                ),
            )
            for name, _ in fields
        ]
        tm.function_implementation(
            builder,
            out,
            kind,
            body(
                builder,
                builder.return_(
                    builder.call(builder.field(builder.lower_use("k"), "c_" + kind), builder.record(*arguments))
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
        builder.let("gsigs", builder.map_new(string_type(builder), builder.list_type(string_type(builder)), *entries))
    )
    _function_definition(
        builder,
        out,
        "h_desc_match",
        builder.record(
            builder.entry("want", _description_type(builder)), builder.entry("have", object_type(builder, "gargd_u"))
        ),
        bool_type(builder),
    )
    function_implementation(
        builder,
        out,
        "h_desc_match",
        body(
            builder,
            builder.let("wd", argument(builder, "want")),
            builder.return_(
                builder.match_of(
                    argument(builder, "have"),
                    "hd",
                    None,
                    builder.entry(
                        "typed",
                        and_bool(
                            builder,
                            builder.equal(
                                builder.field(builder.use("wd"), "kind"), builder.field(builder.use("hd"), "kind")
                            ),
                            and_bool(
                                builder,
                                builder.equal(
                                    builder.field(builder.use("wd"), "n"), builder.field(builder.use("hd"), "n")
                                ),
                                builder.equal(
                                    builder.field(builder.use("wd"), "mat"), builder.field(builder.use("hd"), "mat")
                                ),
                            ),
                        ),
                    ),
                    builder.entry(
                        "num",
                        and_bool(
                            builder,
                            builder.equal(builder.field(builder.use("wd"), "n"), number(builder, 1)),
                            and_bool(
                                builder,
                                builder.not_(builder.field(builder.use("wd"), "mat")),
                                builder.not_(
                                    builder.equal(builder.field(builder.use("wd"), "kind"), builder.string("bool"))
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    _function_definition(
        builder, out, "h_args_text", builder.list_type(object_type(builder, "gargd_u")), string_type(builder)
    )
    function_implementation(
        builder,
        out,
        "h_args_text",
        body(
            builder,
            builder.let("texts", builder.list_new(string_type(builder))),
            builder.foreach(
                builder.use("arg"),
                "ad",
                push(
                    builder,
                    builder.use("texts"),
                    builder.match_of(
                        builder.use("ad"),
                        "d",
                        None,
                        builder.entry(
                            "typed",
                            builder.concatenate(
                                builder.if_else(
                                    builder.field(builder.use("d"), "mat"),
                                    builder.string_constant("m"),
                                    host_call(builder, "h_var_code", builder.field(builder.use("d"), "kind")),
                                ),
                                to_string(builder, builder.field(builder.use("d"), "n")),
                            ),
                        ),
                        builder.entry("num", builder.string_constant("number")),
                    ),
                ),
            ),
            builder.return_(builder.join(builder.use("texts"), ", ")),
        ),
    )
    self_type(
        builder,
        out,
        "gbuiltin_t",
        builder.concatenate(builder.string("glsl builtin "), inner_field(builder, "name")),
        builder.aspect_dispatch(
            lower_use(builder, "gbuiltin_m_id"), aspect_id(builder, "function"), aspect_id(builder, "bind")
        ),
        tm.no_cast_from(builder),
        tm.cast_from_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "gbuiltin_m"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "gbuiltin_m", "name"),
                        inner_field(builder, "name"),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("gbuiltin_t"),
            object_type(builder, "gbuiltin_m"),
            builder.entry("name", inner_field(builder, "name")),
        )
    )
    tm.define_empty_binding(builder, out, "gebinding", "glsl empty value binding")
    out.append(
        builder.implement_interface(
            builder.use("gbuiltin_t"),
            builder.module_builder.eval_aspect_bind(),
            builder.entry("bind", tm.bind_empty(builder, "gebinding")),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("gbuiltin_t"),
            aspect_interface(builder, "function"),
            builder.entry(
                "call",
                body(
                    builder,
                    builder.let("mod", _current_module(builder)),
                    builder.let("elems", _elements_unwrapped(builder, argument(builder, "argument"))),
                    builder.let("descs", builder.list_new(lowered_object_type(builder, "gargd_u"))),
                    # every argument is checked before any failure leaves: the errors of all of them are the call's
                    *tm.parts_each(
                        builder,
                        tm.fail_return(builder),
                        "bd",
                        lambda part: builder.foreach(
                            builder.use("elems"),
                            "ec",
                            part.block(
                                builder.if_only(
                                    builder.not_(code_value_has_value(builder, builder.use("ec"))),
                                    part.fail("argument has no value"),
                                ),
                                builder.let("et0", code_value_value_type(builder, builder.use("ec"))),
                                builder.if_else(
                                    or_bool(
                                        builder,
                                        has_aspect(builder, xx(builder), builder.use("et0"), "gtype"),
                                        has_aspect(builder, xx(builder), builder.use("et0"), "ggtype_m"),
                                    ),
                                    builder.sequence(
                                        builder.let(
                                            "et",
                                            builder.if_else(
                                                has_aspect(builder, xx(builder), builder.use("et0"), "ggtype_m"),
                                                aspect_call(
                                                    builder, xx(builder), builder.use("et0"), "ggtype_m", "base"
                                                ),
                                                builder.use("et0"),
                                            ),
                                        ),
                                        push(
                                            builder,
                                            builder.use("descs"),
                                            builder.call(
                                                builder.lower_use("gad_typed"),
                                                _description_of(builder, xx(builder), builder.use("et")),
                                            ),
                                        ),
                                    ),
                                    builder.if_else(
                                        has_aspect_type(
                                            builder,
                                            xx(builder),
                                            builder.use("et0"),
                                            builder.eval_builtin("aspect_bool_const"),
                                        ),
                                        push(
                                            builder,
                                            builder.use("descs"),
                                            builder.call(
                                                builder.lower_use("gad_typed"),
                                                builder.record(
                                                    builder.entry("kind", builder.string_constant("bool")),
                                                    builder.entry("n", builder.int_of(1)),
                                                    builder.entry("mat", bool_false(builder)),
                                                ),
                                            ),
                                        ),
                                        builder.if_else(
                                            is_const(builder, xx(builder), builder.use("et0")),
                                            push(
                                                builder,
                                                builder.use("descs"),
                                                builder.call(builder.lower_use("gad_num"), builder.tuple()),
                                            ),
                                            part.fail(
                                                builder.concatenate(
                                                    builder.string("glsl: "),
                                                    type_description(builder, builder.use("et0")),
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
                        "sigs", builder.call_method(builder.lower_use("gsigs"), "get", inner_field(builder, "name"))
                    ),
                    count_let(builder, "nd"),
                    count_loop(builder, "nd", builder.use("descs")),
                    builder.let(
                        "chosen", builder.record(builder.entry("v", builder.option_none(string_type(builder))))
                    ),
                    builder.foreach(
                        builder.use("sigs"),
                        "sig",
                        builder.sequence(
                            builder.let("parts", host_call(builder, "h_split", builder.use("sig"))),
                            count_let(builder, "np"),
                            count_loop(builder, "np", builder.use("parts")),
                            builder.if_only(
                                builder.equal(
                                    builder.field(builder.use("np"), "v"),
                                    builder.module_builder.operator_add(
                                        builder.field(builder.use("nd"), "v"), number(builder, 1)
                                    ),
                                ),
                                builder.sequence(
                                    builder.let("ok", builder.record(builder.entry("v", bool_true(builder)))),
                                    builder.let("i", builder.record(builder.entry("v", builder.int_of(0)))),
                                    builder.foreach(
                                        builder.use("parts"),
                                        "pd",
                                        builder.sequence(
                                            builder.if_only(
                                                builder.module_builder.operator_gt(
                                                    builder.field(builder.use("i"), "v"), number(builder, 0)
                                                ),
                                                builder.sequence(
                                                    builder.let(
                                                        "wd",
                                                        host_call(builder, "h_parse_desc", builder.use("pd")),
                                                    ),
                                                    builder.let(
                                                        "j",
                                                        builder.record(builder.entry("v", builder.int_of(1))),
                                                    ),
                                                    builder.foreach(
                                                        builder.use("descs"),
                                                        "ad",
                                                        builder.sequence(
                                                            builder.if_only(
                                                                and_bool(
                                                                    builder,
                                                                    builder.equal(
                                                                        builder.field(
                                                                            builder.use("j"),
                                                                            "v",
                                                                        ),
                                                                        builder.field(
                                                                            builder.use("i"),
                                                                            "v",
                                                                        ),
                                                                    ),
                                                                    builder.not_(
                                                                        host_call_record(
                                                                            builder,
                                                                            "h_desc_match",
                                                                            builder.entry(
                                                                                "want",
                                                                                builder.use("wd"),
                                                                            ),
                                                                            builder.entry(
                                                                                "have",
                                                                                builder.use("ad"),
                                                                            ),
                                                                        )
                                                                    ),
                                                                ),
                                                                builder.module_builder.set(
                                                                    builder.field(builder.use("ok"), "v"),
                                                                    bool_false(builder),
                                                                ),
                                                            ),
                                                            builder.increment(builder.field(builder.use("j"), "v")),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                            builder.increment(builder.field(builder.use("i"), "v")),
                                        ),
                                    ),
                                    builder.if_only(
                                        and_bool(
                                            builder,
                                            builder.field(builder.use("ok"), "v"),
                                            builder.not_(builder.field(builder.use("chosen"), "v", "is_some")),
                                        ),
                                        builder.module_builder.set(
                                            builder.field(builder.use("chosen"), "v"),
                                            builder.option_some(string_type(builder), builder.use("sig")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("chosen"), "v", "is_some")),
                        return_method(
                            builder,
                            error_code_value(
                                builder,
                                loc(builder),
                                builder.concatenate(
                                    builder.string("glsl: no overload of "),
                                    inner_field(builder, "name"),
                                    builder.string(" takes ("),
                                    host_call(builder, "h_args_text", builder.use("descs")),
                                    builder.string(")"),
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "parts", host_call(builder, "h_split", builder.field(builder.use("chosen"), "v", "value"))
                    ),
                    builder.let("out", instructions_new(builder)),
                    # the tuple's own code first (a literal's parts arrive code-free, their code hoisted into the
                    # literal's)
                    _append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "argument"))),
                    builder.let("exprs", builder.list_new(string_type(builder))),
                    builder.let("i", builder.record(builder.entry("v", builder.int_of(0)))),
                    builder.let("rty", builder.record(builder.entry("v", builder.option_type_lowered_none()))),
                    # every argument is converted before any failure leaves: the errors of all of them are the call's
                    *tm.parts_each(
                        builder,
                        tm.fail_return(builder),
                        "bo",
                        lambda part: builder.foreach(
                            builder.use("parts"),
                            "pd",
                            builder.sequence(
                                builder.let(
                                    "pty", _type_of(builder, host_call(builder, "h_parse_desc", builder.use("pd")))
                                ),
                                builder.if_only(
                                    builder.equal(builder.field(builder.use("i"), "v"), number(builder, 0)),
                                    builder.module_builder.set(
                                        builder.field(builder.use("rty"), "v"),
                                        builder.option_type_lowered_some(builder.use("pty")),
                                    ),
                                ),
                                builder.if_only(
                                    builder.module_builder.operator_gt(
                                        builder.field(builder.use("i"), "v"), number(builder, 0)
                                    ),
                                    builder.sequence(
                                        builder.let("j", builder.record(builder.entry("v", builder.int_of(1)))),
                                        builder.foreach(
                                            builder.use("elems"),
                                            "ec",
                                            builder.sequence(
                                                builder.if_only(
                                                    builder.equal(
                                                        builder.field(builder.use("j"), "v"),
                                                        builder.field(builder.use("i"), "v"),
                                                    ),
                                                    part.block(
                                                        builder.let(
                                                            "ev",
                                                            tm.unwrap_or(
                                                                builder,
                                                                _operand_eresult(
                                                                    builder, builder.use("pty"), builder.use("ec")
                                                                ),
                                                                part.fail,
                                                            ),
                                                        ),
                                                        _append_code(
                                                            builder,
                                                            builder.use("out"),
                                                            code_value_code(builder, builder.use("ev")),
                                                        ),
                                                        push(
                                                            builder,
                                                            builder.use("exprs"),
                                                            _glsl_value_expression(builder, builder.use("ev")),
                                                        ),
                                                    ),
                                                ),
                                                builder.increment(builder.field(builder.use("j"), "v")),
                                            ),
                                        ),
                                    ),
                                ),
                                builder.increment(builder.field(builder.use("i"), "v")),
                            ),
                        ),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            host_call_record(
                                builder,
                                "h_stmt",
                                builder.entry("mod", builder.use("mod")),
                                builder.entry("out", builder.use("out")),
                                builder.entry("ty", builder.field(builder.use("rty"), "v", "value")),
                                builder.entry(
                                    "expr",
                                    builder.concatenate(
                                        inner_field(builder, "name"),
                                        builder.string("("),
                                        builder.join(builder.use("exprs"), ", "),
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


def module(builder):
    core_statements = []
    core_statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, core_statements)
    core_statements.append(builder.let("errs", builder.import_local("errs", errs.FILE)))
    core_statements.append(builder.let("d", builder.define()))
    # A builtin call argument's descriptor: a glsl type's descriptor, or a numeric constant (any non-bool scalar).
    core_statements.append(builder.let("gargd_u", builder.call_method_no_argument(builder.use("d"), "union")))
    for name, tag, type_ref in [
        ("gad_typed", "typed", _description_type(builder)),
        ("gad_num", "num", builder.tuple()),
    ]:
        core_statements.append(
            builder.let(
                name,
                builder.call_method(
                    builder.use("gargd_u"),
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
        "c_fn",
        builder.record(
            builder.entry("params", builder.list_type(eval_type(builder))), builder.entry("ret", eval_type(builder))
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        core_statements,
        "c_fn",
        body(
            builder,
            builder.return_(
                construct(
                    builder,
                    "gt_fn",
                    builder.entry("params", argument(builder, "params")),
                    builder.entry("ret", argument(builder, "ret")),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        core_statements,
        "c_struct",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("fields", builder.map_type(builder.module_builder.types_constkey(), eval_type(builder))),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        core_statements,
        "c_struct",
        body(
            builder,
            builder.let("names", builder.list_new(builder.module_builder.types_constkey())),
            builder.foreach(
                argument(builder, "fields"),
                "en",
                push(builder, builder.use("names"), builder.field(builder.use("en"), "key")),
            ),
            builder.let("keys", builder.call(builder.eval_builtin("constkeys_canonical"), builder.use("names"))),
            builder.let("elems", builder.list_new(eval_type(builder))),
            builder.foreach(
                builder.use("keys"),
                "k",
                push(
                    builder,
                    builder.use("elems"),
                    builder.call_method(argument(builder, "fields"), "get", builder.use("k")),
                ),
            ),
            builder.return_(
                construct(
                    builder,
                    "gt_struct",
                    builder.entry("id", tm.fresh_unique(builder)),
                    builder.entry("name", argument(builder, "name")),
                    builder.entry("keys", builder.use("keys")),
                    builder.entry("elems", builder.use("elems")),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        core_statements,
        "c_desc",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("ty", eval_type(builder))),
        _description_type(builder),
    )
    function_implementation(
        builder,
        core_statements,
        "c_desc",
        body(builder, builder.return_(_description_of(builder, xx(builder), argument(builder, "ty")))),
    )
    core_statements.append(builder.let("glsl_b", builder.define_function(builder.use("d"), "glsl")))
    core_statements.append(
        builder.function_implementation(
            builder.use("glsl_b"),
            builder.tuple(),
            builder.option_type_some(object_type(builder, "gmod")),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    builder.let(
                        "m",
                        construct(
                            builder,
                            "gmod",
                            builder.entry("n", number(builder, 0)),
                            builder.entry("xx", builder.option_none(builder.types_expr_context())),
                            builder.entry("decls", builder.list_new(string_type(builder))),
                            builder.entry("funcs", builder.list_new(string_type(builder))),
                            builder.entry("labels", builder.list_new(lowered_object_type(builder, "glabel"))),
                            builder.entry("defs", builder.list_new(lowered_object_type(builder, "gdef"))),
                        ),
                    ),
                    builder.let("tgt", construct(builder, "gtarget", builder.entry("mod", builder.use("m")))),
                    builder.let("vx", builder.call(builder.eval_builtin("eval_context"), builder.tuple())),
                    builder.let(
                        "sc",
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
                        "ctx",
                        builder.call(
                            builder.eval_builtin("expr_context"),
                            builder.record(
                                builder.entry("scope", builder.use("sc")),
                                builder.entry(
                                    "target",
                                    builder.module_builder.as_(
                                        builder.use("tgt"), builder.module_builder.eval_target()
                                    ),
                                ),
                                builder.entry("vx", builder.use("vx")),
                                builder.entry("exception_type", builder.module_builder.option_none_type()),
                            ),
                        ),
                    ),
                    builder.call_method(builder.use("m"), "set_xx", builder.use("ctx")),
                    builder.return_(builder.use("m")),
                )
            ),
        )
    )
    core_statements.append(builder.finish(builder.use("d")))
    definitions = []
    definitions.append(builder.entry("new", builder.field(builder.use("glsl_b"), "func")))
    definitions.append(builder.entry("mod_t", object_type(builder, "gmod")))
    definitions.append(builder.entry("fn", builder.use("c_fn")))
    definitions.append(builder.entry("desc", builder.use("c_desc")))
    definitions.append(builder.entry("struct", builder.use("c_struct")))
    definitions.append(builder.entry("field_t", object_type(builder, "gfield")))
    definitions.append(builder.entry("field_new", builder.field(builder.use("gfield"), "new")))
    for object_name in [
        "gt_scalar",
        "gt_vec",
        "gt_mat",
        "gt_void",
        "gt_sampler",
        "gt_global",
        "gt_block",
        "gbuiltin_t",
    ]:
        definitions.append(builder.entry(object_name + "_new", builder.field(builder.use(object_name), "new")))
    for kind in DECLARATION_KINDS:
        definitions.append(builder.entry("c_" + kind, builder.use("c_" + kind)))
    core_statements.append(builder.return_(builder.record(*definitions)))

    # The type objects and hooks are made at the stage above: lowered, their constructors (callable types) are the
    # functions this host-facing level calls (`lty`, `mk_arg`); at one level a constructor is a type, not callable.
    host_statements = []
    host_statements.append(builder.let("k", builder.lower(builder.module_builder.sequence(core_statements))))
    exported = []
    for kind in KINDS:
        exported.append(kind)
        host_statements.append(
            builder.let(
                kind,
                lowered_type_instance(
                    builder, "gt_scalar", builder.record(builder.entry("kind", builder.string(kind)))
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
                        "gt_vec",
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
                lowered_type_instance(builder, "gt_mat", builder.record(builder.entry("n", builder.int_of(size)))),
            )
        )
    exported.append("void")
    host_statements.append(builder.let("void", lowered_type_instance(builder, "gt_void", builder.tuple())))
    exported.append("sampler2D")
    host_statements.append(builder.let("sampler2D", lowered_type_instance(builder, "gt_sampler", builder.tuple())))
    exported.extend(DECLARATION_KINDS)
    host_statements.append(builder.let("d", builder.define()))
    builtins = []
    for row in BUILTINS:
        builtins.append(
            builder.entry(
                row[0],
                tm.lower_wrapper(
                    builder,
                    lowered_type_instance(
                        builder, "gbuiltin_t", builder.record(builder.entry("name", builder.string(row[0])))
                    ),
                ),
            )
        )
    host_statements.append(builder.let("gbuiltins", builder.record(*builtins)))
    host_statements.append(builder.option_type_let())
    host_statements.append(builder.let("mod_o", builder.define_object(builder.use("d"), "glsl module")))
    host_statements.append(
        builder.object_implementation(
            builder.use("mod_o"), builder.record(builder.entry("m", builder.field(builder.use("k"), "mod_t")))
        )
    )
    host_statements.append(
        builder.method_implementation(
            builder.use("mod_o"),
            "render",
            builder.tuple(),
            builder.option_type_some(_render_type(builder)),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "m"), "render", builder.tuple())),
        )
    )
    host_statements.append(
        builder.method_implementation(
            builder.use("mod_o"),
            "m",
            builder.tuple(),
            builder.option_type_some(builder.field(builder.use("k"), "mod_t")),
            builder.module_builder.option_none_type(),
            builder.stage(inner_field(builder, "m")),
        ),
    )
    host_statements.append(
        builder.method_implementation(
            builder.use("mod_o"),
            "decl",
            string_type(builder),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "m"), "decl", builder.use("arg"))),
        )
    )
    _declaration_functions(builder, host_statements)
    host_statements.append(builder.let("glsl_b", builder.define_function(builder.use("d"), "glsl")))
    host_statements.append(
        builder.function_implementation(
            builder.use("glsl_b"),
            builder.tuple(),
            builder.option_type_some(builder.field(builder.use("mod_o"), "type")),
            builder.module_builder.option_none_type(),
            builder.stage(
                construct_with(
                    builder,
                    "mod_o",
                    builder.record(
                        builder.entry("m", builder.call(builder.field(builder.lower_use("k"), "new"), builder.tuple()))
                    ),
                )
            ),
        )
    )
    host_statements.append(builder.finish(builder.use("d")))
    host_definitions = []
    host_definitions.append(builder.entry("new", builder.field(builder.use("glsl_b"), "func")))
    host_definitions.append(builder.entry("mod_t", builder.field(builder.use("mod_o"), "type")))
    for name in ["fn", "desc", "struct", "field_t", "field_new"]:
        host_definitions.append(builder.entry(name, builder.field(builder.use("k"), name)))
    for name in exported:
        host_definitions.append(builder.entry(name, builder.use(name)))
    host_definitions.append(builder.entry("builtins", builder.use("gbuiltins")))
    host_statements.append(builder.return_(builder.record(*host_definitions)))

    top = []
    top.append(builder.let("k", builder.lower(builder.module_builder.sequence(host_statements))))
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
        exports.append(builder.entry(name, builder.field(builder.use("k"), name)))
    for name in exported:
        exports.append(builder.entry(name, builder.field(builder.use("k"), name)))
    top.append(builder.return_(builder.record(*exports)))
    return top


def _define_data(builder, out):
    define_interface(builder, out, "gfield_m")
    define_object(
        builder,
        out,
        "gfield",
        "glsl block field",
        builder.record(
            builder.entry("key", builder.module_builder.types_constkey()), builder.entry("ty", eval_type(builder))
        ),
    )
    accessor(builder, out, "gfield", "key", builder.module_builder.types_constkey())
    accessor(builder, out, "gfield", "ty", eval_type(builder))
    define_interface(builder, out, "gtype", builder.entry("ir", string_type(builder)))
    define_interface(builder, out, "gscalar", builder.entry("kind", string_type(builder)))
    define_interface(
        builder, out, "gvec", builder.entry("kind", string_type(builder)), builder.entry("n", int_type(builder))
    )
    define_interface(builder, out, "gmat", builder.entry("n", int_type(builder)))
    define_interface(builder, out, "gvoid")
    define_interface(builder, out, "gsampler")
    define_interface(
        builder,
        out,
        "gstruct",
        builder.entry("id", tm.unique_type(builder)),
        builder.entry("name", string_type(builder)),
        builder.entry("keys", builder.list_type(builder.module_builder.types_constkey())),
        builder.entry("elems", builder.list_type(eval_type(builder))),
    )
    define_interface(
        builder,
        out,
        "gfn",
        builder.entry("params", builder.list_type(eval_type(builder))),
        builder.entry("ret", eval_type(builder)),
    )
    define_interface(
        builder, out, "ggtype_m", builder.entry("name", string_type(builder)), builder.entry("base", eval_type(builder))
    )
    define_interface(
        builder,
        out,
        "gblock_m",
        builder.entry("fields", builder.list_type(object_type(builder, "gfield"))),
        builder.entry("name", string_type(builder)),
    )
    define_interface(builder, out, "gbuiltin_m", builder.entry("name", string_type(builder)))
    for object_name in ["ginst", "glabel", "gmod"]:
        define_interface(builder, out, object_name + "_m")
    option_string = builder.call(builder.module_builder.types_option(), string_type(builder))
    # A body statement (glsl_flow.py: what `label` and `value` are per `kind`).
    define_object(
        builder,
        out,
        "ginst",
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
        accessor(builder, out, "ginst", field, type_)
    define_object(
        builder,
        out,
        "glabel",
        "glsl block label",
        builder.record(builder.entry("key", builder.types_jump_key()), builder.entry("name", string_type(builder))),
    )
    accessor(builder, out, "glabel", "key", builder.types_jump_key())
    accessor(builder, out, "glabel", "name", string_type(builder))
    define_object(
        builder, out, "gcode", "glsl code", builder.record(builder.entry("insts", instructions_type(builder)))
    )
    out.append(builder.implement_interface(builder.use("gcode"), builder.module_builder.builtin("eval", "code_dyn")))
    method(builder, out, "gcode", "insts", builder.tuple(), instructions_type(builder), inner_field(builder, "insts"))
    define_object(
        builder,
        out,
        "gval",
        "glsl value",
        builder.record(
            builder.entry("ty", eval_type(builder)),
            builder.entry("expr", string_type(builder)),
            builder.entry("temp", bool_type(builder)),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("gval"),
            builder.field(builder.use("values"), "retag"),
            builder.entry(
                "retag",
                construct(
                    builder,
                    "gval",
                    builder.entry("ty", builder.use("arg")),
                    builder.entry("expr", inner_field(builder, "expr")),
                    builder.entry("temp", inner_field(builder, "temp")),
                ),
            ),
        )
    )
    accessor(builder, out, "gval", "expr", string_type(builder))
    accessor(builder, out, "gval", "ty", eval_type(builder))
    accessor(builder, out, "gval", "temp", bool_type(builder))
    out.append(
        builder.implement_interface(
            builder.use("gval"),
            builder.module_builder.eval_value(),
            builder.entry("type", inner_field(builder, "ty")),
            builder.entry("artifact_exporter", tm.artifact_exporter_implementation(builder, "gval")),
        )
    )
    tm.define_record(
        builder, out, "gdef", "glsl definition", [("id", tm.unique_type(builder)), ("ref", tm.string_type(builder))]
    )
    define_object(
        builder,
        out,
        "gmod",
        "glsl module",
        builder.record(
            builder.entry("n", int_type(builder)),
            builder.entry("xx", builder.call(builder.module_builder.types_option(), builder.types_expr_context())),
            builder.entry("decls", builder.list_type(string_type(builder))),
            builder.entry("funcs", builder.list_type(string_type(builder))),
            builder.entry("labels", builder.list_type(object_type(builder, "glabel"))),
            builder.entry("defs", builder.list_type(object_type(builder, "gdef"))),
        ),
    )
    define_object(
        builder, out, "gtarget", "glsl target", builder.record(builder.entry("mod", _glsl_module_type(builder)))
    )
    accessor(builder, out, "gtarget", "mod", _glsl_module_type(builder))
    define_object(
        builder,
        out,
        "gbinding",
        "glsl binding",
        builder.record(builder.entry("ty", eval_type(builder)), builder.entry("name", string_type(builder))),
    )
    out.append(
        builder.implement_interface(
            builder.use("gbinding"),
            builder.module_builder.eval_binding(),
            builder.entry(
                "use",
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        argument(builder, "code"),
                        _glsl_value_new(builder, inner_field(builder, "ty"), inner_field(builder, "name")),
                    ),
                ),
            ),
            builder.entry("drop", binding_drop_body(builder)),
            builder.entry("fork", outer(builder)),
            builder.entry("merge", builder.eresult_ok(builder.module_builder.eval_binding(), outer(builder))),
        )
    )
    define_object(
        builder, out, "gt_scalar", "glsl scalar type", builder.record(builder.entry("kind", string_type(builder)))
    )
    define_object(
        builder,
        out,
        "gt_vec",
        "glsl vector type",
        builder.record(builder.entry("kind", string_type(builder)), builder.entry("n", int_type(builder))),
    )
    define_object(builder, out, "gt_mat", "glsl matrix type", builder.record(builder.entry("n", int_type(builder))))
    define_object(builder, out, "gt_void", "glsl void type", builder.tuple())
    define_object(builder, out, "gt_sampler", "glsl sampler type", builder.tuple())
    # A user struct: `id` its identity, `name` the hint its module mints the declaration's name from (gmod.ir).
    define_object(
        builder,
        out,
        "gt_struct",
        "glsl struct type",
        builder.record(
            builder.entry("id", tm.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("keys", builder.list_type(builder.module_builder.types_constkey())),
            builder.entry("elems", builder.list_type(eval_type(builder))),
        ),
    )
    define_object(
        builder,
        out,
        "gt_fn",
        "glsl function type",
        builder.record(
            builder.entry("params", builder.list_type(eval_type(builder))), builder.entry("ret", eval_type(builder))
        ),
    )
    define_object(
        builder,
        out,
        "gt_global",
        "glsl global type",
        builder.record(builder.entry("name", string_type(builder)), builder.entry("base", eval_type(builder))),
    )
    define_object(
        builder,
        out,
        "gt_block",
        "glsl uniform block type",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("ref", string_type(builder)),
            builder.entry("fields", builder.list_type(object_type(builder, "gfield"))),
        ),
    )
    define_object(
        builder, out, "gbuiltin_t", "glsl builtin function", builder.record(builder.entry("name", string_type(builder)))
    )
    for object_name in ["ginst", "glabel", "gmod", "gfield"]:
        marker_type(
            builder,
            out,
            object_name,
            object_name,
            object_name + "_m",
            builder.aspect_dispatch(lower_use(builder, object_name + "_m_id")),
        )
        out.append(builder.implement_interface(builder.use(object_name), object_type(builder, object_name + "_m")))


def _define_helpers(builder, out):
    _function_definition(
        builder, out, "h_utf8", builder.list_type(builder.module_builder.types_byte()), string_type(builder)
    )
    _function_definition(builder, out, "h_insts", code_type(builder), instructions_type(builder))
    _function_definition(builder, out, "h_code", instructions_type(builder), code_type(builder))
    out.append(builder.let("h_append_b", builder.define_function(builder.use("d"), "glsl.h_append")))
    out.append(builder.let("h_append", builder.field(builder.use("h_append_b"), "func")))
    builder.function_signatures["h_append"] = [
        builder.record(builder.entry("out", instructions_type(builder)), builder.entry("code", code_type(builder))),
        builder.option_type_none(),
        builder.option_type_none(),
    ]
    _function_definition(
        builder,
        out,
        "h_is_glsl",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("cv", code_value_type(builder))),
        bool_type(builder),
    )
    _function_definition(
        builder,
        out,
        "h_ir",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("ty", eval_type(builder))),
        string_type(builder),
    )
    _function_definition(
        builder,
        out,
        "h_desc",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("ty", eval_type(builder))),
        _description_type(builder),
    )
    _function_definition(builder, out, "h_type_of", _description_type(builder), eval_type(builder))
    _function_definition(builder, out, "h_parse_desc", string_type(builder), _description_type(builder))
    _function_definition(builder, out, "h_split", string_type(builder), builder.list_type(string_type(builder)))
    _function_definition(builder, out, "h_float_lit", builder.types_double(), string_type(builder))
    _function_definition(
        builder,
        out,
        "h_operand",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_operand")
    _function_definition(
        builder,
        out,
        "h_const_str",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("cv", code_value_type(builder))),
        string_type(builder),
    )
    _function_definition(
        builder,
        out,
        "h_stmt",
        builder.record(
            builder.entry("mod", _glsl_module_type(builder)),
            builder.entry("out", instructions_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("expr", string_type(builder)),
        ),
        code_value_type(builder),
    )
    _function_definition(
        builder,
        out,
        "h_arith",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _glsl_module_type(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("self", eval_type(builder)),
            builder.entry("a", code_value_type(builder)),
            builder.entry("b", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_arith")
    _function_definition(
        builder,
        out,
        "h_ushr",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _glsl_module_type(builder)),
            builder.entry("self", eval_type(builder)),
            builder.entry("a", code_value_type(builder)),
            builder.entry("b", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_ushr")
    _function_definition(
        builder,
        out,
        "h_logic",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _glsl_module_type(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("self", eval_type(builder)),
            builder.entry("a", code_value_type(builder)),
            builder.entry("b", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_logic")
    _function_definition(
        builder,
        out,
        "h_cmp",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _glsl_module_type(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("self", eval_type(builder)),
            builder.entry("a", code_value_type(builder)),
            builder.entry("b", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_cmp")
    _function_definition(
        builder,
        out,
        "h_unop",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _glsl_module_type(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("a", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_unop")
    _function_definition(
        builder,
        out,
        "h_gval",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("cv", code_value_type(builder))),
        code_value_type(builder),
    )
    _function_definition(
        builder,
        out,
        "h_construct",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _glsl_module_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("argument", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_construct")
    _function_definition(
        builder,
        out,
        "h_components",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("ty", eval_type(builder))),
        int_type(builder),
    )
    _function_definition(
        builder,
        out,
        "h_elements",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        builder.list_type(builder.module_builder.types_code_value()),
    )
    function_fails(builder, "h_elements")
    function_implementation(
        builder,
        out,
        "h_elements",
        body(
            builder,
            builder.let("els", builder.list_new(builder.module_builder.types_code_value())),
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "cv"))),
                fail_error(builder, loc(builder), "argument has no value"),
            ),
            builder.let("tk", tm.tuple_parts(builder, xx(builder), loc(builder), argument(builder, "cv"))),
            builder.if_else(
                builder.field(builder.use("tk"), "is_some"),
                # every element is taken before any failure leaves: the errors of all of them are the tuple's
                builder.sequence(
                    *tm.parts_each(
                        builder,
                        _fail_function(builder),
                        "he",
                        lambda part: builder.foreach(
                            builder.field(builder.use("tk"), "value"),
                            "er",
                            part.block(
                                push(builder, builder.use("els"), tm.unwrap_or(builder, builder.use("er"), part.fail))
                            ),
                        ),
                    ),
                ),
                push(builder, builder.use("els"), argument(builder, "cv")),
            ),
            builder.return_(builder.use("els")),
        ),
    )

    function_implementation(
        builder,
        out,
        "h_insts",
        body(
            builder,
            builder.return_(
                builder.match_of(
                    builder.use("arg"),
                    "c",
                    None,
                    builder.entry("none", instructions_new(builder)),
                    builder.entry(
                        "target",
                        builder.match_eresult(
                            builder.call_method(builder.use("c"), "cast", lowered_object_type(builder, "gcode")),
                            "r",
                            builder.call_method(builder.use("r"), "insts", builder.tuple()),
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
        "h_code",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct_with(builder, "gcode", builder.record(builder.entry("insts", builder.use("arg")))),
                    code_type(builder),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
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
        out,
        "h_is_glsl",
        body(
            builder,
            builder.return_(
                builder.if_else(
                    code_value_has_value(builder, argument(builder, "cv")),
                    has_aspect(builder, xx(builder), code_value_value_type(builder, argument(builder, "cv")), "gtype"),
                    builder.boolean(False),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_ir",
        body(
            builder,
            builder.let(
                "lk",
                aspect_lookup(builder, xx(builder), argument(builder, "ty"), lowered_object_type(builder, "gtype")),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("lk"), "is_some")),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("glsl: not a glsl type: "), type_description(builder, argument(builder, "ty"))
                    )
                ),
            ),
            builder.return_(
                interface_call_no_argument(
                    builder, lowered_object_type(builder, "gtype"), "ir", builder.field(builder.use("lk"), "value")
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_desc",
        body(
            builder,
            builder.if_only(
                has_aspect(builder, xx(builder), argument(builder, "ty"), "gscalar"),
                return_method(
                    builder,
                    builder.record(
                        builder.entry(
                            "kind", aspect_call(builder, xx(builder), argument(builder, "ty"), "gscalar", "kind")
                        ),
                        builder.entry("n", builder.int_of(1)),
                        builder.entry("mat", bool_false(builder)),
                    ),
                ),
            ),
            builder.if_only(
                has_aspect(builder, xx(builder), argument(builder, "ty"), "gvec"),
                return_method(
                    builder,
                    builder.record(
                        builder.entry(
                            "kind", aspect_call(builder, xx(builder), argument(builder, "ty"), "gvec", "kind")
                        ),
                        builder.entry("n", aspect_call(builder, xx(builder), argument(builder, "ty"), "gvec", "n")),
                        builder.entry("mat", bool_false(builder)),
                    ),
                ),
            ),
            builder.if_only(
                has_aspect(builder, xx(builder), argument(builder, "ty"), "gmat"),
                return_method(
                    builder,
                    builder.record(
                        builder.entry("kind", builder.string_constant("float")),
                        builder.entry("n", aspect_call(builder, xx(builder), argument(builder, "ty"), "gmat", "n")),
                        builder.entry("mat", builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
                    ),
                ),
            ),
            builder.if_only(
                has_aspect(builder, xx(builder), argument(builder, "ty"), "gsampler"),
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
                has_aspect(builder, xx(builder), argument(builder, "ty"), "gstruct"),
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
                    builder.string("glsl: type has no components: "), type_description(builder, argument(builder, "ty"))
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_type_of",
        body(
            builder,
            builder.if_only(
                argument(builder, "mat"),
                return_method(
                    builder,
                    builder.module_builder.as_(
                        construct(builder, "gt_mat", builder.entry("n", argument(builder, "n"))), eval_type(builder)
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(argument(builder, "kind"), builder.string("sampler")),
                return_method(
                    builder,
                    builder.module_builder.as_(
                        construct_with(builder, "gt_sampler", builder.tuple()), eval_type(builder)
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
        "h_parse_desc",
        body(
            builder,
            builder.let(
                "st",
                builder.record(
                    builder.entry("kind", builder.string_constant("")),
                    builder.entry("n", builder.int_of(0)),
                    builder.entry("i", builder.int_of(0)),
                ),
            ),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "b",
                builder.sequence(
                    builder.let("c", builder.module_builder.as_(builder.use("b"), int_type(builder))),
                    builder.if_else(
                        builder.equal(builder.field(builder.use("st"), "i"), number(builder, 0)),
                        builder.module_builder.set(
                            builder.field(builder.use("st"), "kind"),
                            builder.if_else(
                                builder.equal(builder.use("c"), number(builder, ord("f"))),
                                builder.string_constant("float"),
                                builder.if_else(
                                    builder.equal(builder.use("c"), number(builder, ord("i"))),
                                    builder.string_constant("int"),
                                    builder.if_else(
                                        builder.equal(builder.use("c"), number(builder, ord("u"))),
                                        builder.string_constant("uint"),
                                        builder.if_else(
                                            builder.equal(builder.use("c"), number(builder, ord("b"))),
                                            builder.string_constant("bool"),
                                            builder.if_else(
                                                builder.equal(builder.use("c"), number(builder, ord("s"))),
                                                builder.string_constant("sampler"),
                                                builder.string_constant("mat"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("st"), "n"),
                            builder.module_builder.operator_sub(builder.use("c"), builder.int_of(ord("0"))),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("st"), "i")),
                ),
            ),
            builder.if_only(
                builder.equal(builder.field(builder.use("st"), "kind"), builder.string("mat")),
                return_method(
                    builder,
                    builder.record(
                        builder.entry("kind", builder.string_constant("float")),
                        builder.entry("n", builder.field(builder.use("st"), "n")),
                        builder.entry("mat", builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
                    ),
                ),
            ),
            builder.return_(
                builder.record(
                    builder.entry("kind", builder.field(builder.use("st"), "kind")),
                    builder.entry("n", builder.field(builder.use("st"), "n")),
                    builder.entry("mat", bool_false(builder)),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_split",
        body(
            builder,
            builder.let("out", builder.list_new(string_type(builder))),
            builder.let(
                "cur", builder.record(builder.entry("b", builder.list_new(builder.module_builder.types_byte())))
            ),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "b",
                builder.if_else(
                    builder.equal(
                        builder.module_builder.as_(builder.use("b"), int_type(builder)), number(builder, ord(" "))
                    ),
                    builder.sequence(
                        push(
                            builder,
                            builder.use("out"),
                            host_call(builder, "h_utf8", builder.field(builder.use("cur"), "b")),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("cur"), "b"),
                            builder.list_new(builder.module_builder.types_byte()),
                        ),
                    ),
                    push(builder, builder.field(builder.use("cur"), "b"), builder.use("b")),
                ),
            ),
            push(builder, builder.use("out"), host_call(builder, "h_utf8", builder.field(builder.use("cur"), "b"))),
            builder.return_(builder.use("out")),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_float_lit",
        body(
            builder,
            builder.let("s", to_string(builder, builder.use("arg"))),
            builder.let("st", builder.record(builder.entry("frac", builder.int_of(0)))),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("s")),
                "b",
                builder.sequence(
                    builder.let("c", builder.module_builder.as_(builder.use("b"), int_type(builder))),
                    builder.if_only(
                        or_bool(
                            builder,
                            builder.equal(builder.use("c"), number(builder, ord("."))),
                            or_bool(
                                builder,
                                builder.equal(builder.use("c"), number(builder, ord("e"))),
                                or_bool(
                                    builder,
                                    builder.equal(builder.use("c"), number(builder, ord("E"))),
                                    builder.equal(builder.use("c"), number(builder, ord("n"))),
                                ),
                            ),
                        ),
                        builder.module_builder.set(builder.field(builder.use("st"), "frac"), builder.int_of(1)),
                    ),
                ),
            ),
            builder.return_(
                builder.if_else(
                    builder.equal(builder.field(builder.use("st"), "frac"), number(builder, 1)),
                    builder.use("s"),
                    builder.concatenate(builder.use("s"), builder.string(".0")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_operand",
        body(
            builder,
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "cv"))),
                fail_error(builder, loc(builder), "operand has no value"),
            ),
            builder.return_(
                must_ok(
                    builder,
                    cast_value(builder, xx(builder), loc(builder), argument(builder, "ty"), argument(builder, "cv")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_const_str",
        body(
            builder,
            builder.let(
                "sk",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, argument(builder, "cv")),
                    builder.module_builder.eval_aspect_string_const(),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("sk"), "is_some")),
                builder.module_builder.panic(builder.string("glsl: expected a constant string")),
            ),
            builder.return_(
                interface_call(
                    builder,
                    builder.module_builder.eval_aspect_string_const(),
                    "get",
                    builder.field(builder.use("sk"), "value"),
                    code_value_value(builder, argument(builder, "cv")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_stmt",
        body(
            builder,
            builder.let("r", _fresh(builder, argument(builder, "mod"))),
            push(
                builder,
                argument(builder, "out"),
                declaration_instruction(
                    builder,
                    _ir_of(builder, argument(builder, "mod"), argument(builder, "ty")),
                    builder.use("r"),
                    argument(builder, "expr"),
                ),
            ),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, argument(builder, "out")),
                    _glsl_value_temporary(builder, argument(builder, "ty"), builder.use("r")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_gval",
        body(
            builder,
            builder.let("gt", code_value_value_type(builder, argument(builder, "cv"))),
            builder.return_(
                code_value_of(
                    builder,
                    code_value_code(builder, argument(builder, "cv")),
                    _glsl_value_new(
                        builder,
                        aspect_call(builder, argument(builder, "xx"), builder.use("gt"), "ggtype_m", "base"),
                        aspect_call(builder, argument(builder, "xx"), builder.use("gt"), "ggtype_m", "name"),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_components",
        body(
            builder,
            builder.let("d", _description_of(builder, xx(builder), argument(builder, "ty"))),
            builder.return_(
                builder.if_else(
                    builder.field(builder.use("d"), "mat"),
                    builder.module_builder.operator_mul(
                        builder.field(builder.use("d"), "n"), builder.field(builder.use("d"), "n")
                    ),
                    builder.field(builder.use("d"), "n"),
                )
            ),
        ),
    )
    define_flow(builder, out, _function_definition)
    function_implementation(
        builder,
        out,
        "h_utf8",
        body(
            builder,
            builder.return_(
                builder.match_of(
                    builder.call(builder.eval_builtin("str_from_utf8"), builder.use("arg")),
                    "__s",
                    None,
                    builder.entry("some", builder.use("__s")),
                    builder.entry(
                        "none", builder.module_builder.panic(builder.string("glsl: text is not valid UTF-8"))
                    ),
                )
            ),
        ),
    )
