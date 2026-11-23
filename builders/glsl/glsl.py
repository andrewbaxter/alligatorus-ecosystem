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


def _fn_def(builder, out, name, arg_type, ret):
    return tm.function_definition(builder, out, TARGET, name, arg_type, ret)


def _gmod_t(builder):
    return object_type(builder, "gmod")


def _render_t(builder):
    return builder.record(builder.entry("glsl", string_type(builder)))


def _desc_t(builder):
    return builder.record(
        builder.entry("kind", string_type(builder)),
        builder.entry("n", int_type(builder)),
        builder.entry("mat", bool_type(builder)),
    )


def _gval_new(builder, ty_, expr):
    return construct(
        builder,
        "gval",
        builder.entry("ty", ty_),
        builder.entry("expr", expr),
        builder.entry("temp", builder.boolean(False)),
    )


def _gval_temp(builder, ty_, name):
    """A value held in a fresh variable of its own, which a binding reuses by name instead of copying."""
    return construct(
        builder,
        "gval",
        builder.entry("ty", ty_),
        builder.entry("expr", name),
        builder.entry("temp", builder.boolean(True)),
    )


def _gv_expr(builder, cve_tp):
    return builder.call_method(reinterpret(builder, code_value_value(builder, cve_tp), "gval"), "expr", builder.tuple())


def _append_code(builder, out, code_tp):
    return host_call_record(builder, "h_append", builder.entry("out", out), builder.entry("code", code_tp))


def _code_of(builder, insts):
    return host_call(builder, "h_code", insts)


def _fresh(builder, mod):
    return builder.call_method(mod, "fresh", builder.tuple())


def _xmod(builder, ret_inner=None):
    return tm.current_module_of(builder, "gtarget", ret_inner)


def _operand(builder, xx_, loc_, ty_, cv):
    return host_call_record(
        builder,
        "h_operand",
        builder.entry("xx", xx_),
        builder.entry("loc", loc_),
        builder.entry("ty", ty_),
        builder.entry("cv", cv),
    )


def _operand_er(builder, ty_, cv):
    return as_eresult(builder, _operand(builder, xx(builder), loc(builder), ty_, cv), code_value_type(builder))


def _operand_m(builder, ty_, cv):
    return unwrap_code_value_method(builder, _operand_er(builder, ty_, cv))


def _is_glsl(builder, xx_, cv):
    return host_call_record(builder, "h_is_glsl", builder.entry("xx", xx_), builder.entry("cv", cv))


def _ir_of(builder, mod, ty_):
    """The glsl spelling of the type `ty_` in the module `mod` (gmod.ir: a struct is declared on first use)."""
    return builder.call_method(mod, "ir", ty_)


def _desc_of(builder, xx_, ty_):
    return host_call_record(builder, "h_desc", builder.entry("xx", xx_), builder.entry("ty", ty_))


def _type_of(builder, desc):
    return host_call(builder, "h_type_of", desc)


def _scalar_t(builder, kind):
    """`kind`: expr or plain string."""
    if isinstance(kind, str):
        kind = builder.string(kind)
    return construct(builder, "gt_scalar", builder.entry("kind", kind))


def _vec_t(builder, kind, n):
    return construct(builder, "gt_vec", builder.entry("kind", kind), builder.entry("n", n))


def _hostop(builder, host_fn, op_, *operands):
    """An operator's body: the host function `host_fn` over the module, the operation `op_` and the `operands`."""
    return tm.host_operator_code_value(
        builder, host_fn, _xmod(builder), builder.entry("op", builder.string(op_)), *operands
    )


def _unary(builder, op_):
    return _hostop(
        builder, "h_unop", op_, builder.entry("ty", outer(builder)), builder.entry("a", argument(builder, "base"))
    )


def _const_str(builder, cv):
    return host_call_record(builder, "h_const_str", builder.entry("xx", xx(builder)), builder.entry("cv", cv))


def _elements(builder, argv):
    return host_call_record(
        builder,
        "h_elements",
        builder.entry("xx", xx(builder)),
        builder.entry("loc", loc(builder)),
        builder.entry("cv", argv),
    )


def _elements_m(builder, argv):
    return unwrap_method(
        builder,
        as_eresult(builder, _elements(builder, argv), builder.list_type(builder.module_builder.types_code_value())),
        code_value_type(builder),
    )


def _def_arith(builder, x):
    function_implementation(
        builder,
        x,
        "h_arith",
        body(
            builder,
            builder.let("out", insts_new(builder)),
            builder.let("ad", _desc_of(builder, xx(builder), argument(builder, "self"))),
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
                        _scalar_t(builder, builder.field(builder.use("ad"), "kind")), eval_type(builder)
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
            builder.let("bd", _desc_of(builder, xx(builder), builder.use("bt"))),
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
                            _gv_expr(builder, builder.use("av")),
                            builder.string(" "),
                            argument(builder, "op"),
                            builder.string(" "),
                            _gv_expr(builder, builder.use("bv")),
                        ),
                    ),
                )
            ),
        ),
    )
    # `and`/`or` of bools: the right operand's code runs only when the left one doesn't decide.
    function_implementation(
        builder,
        x,
        "h_logic",
        body(
            builder,
            builder.let("out", insts_new(builder)),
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
                                _gv_expr(builder, builder.use("av")),
                                builder.string(" "),
                                argument(builder, "op"),
                                builder.string(" "),
                                _gv_expr(builder, builder.use("bv")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("r", _fresh(builder, argument(builder, "mod"))),
            push(
                builder,
                builder.use("out"),
                decl_inst(
                    builder, builder.string_constant("bool"), builder.use("r"), _gv_expr(builder, builder.use("av"))
                ),
            ),
            push(
                builder,
                builder.use("out"),
                ctl_inst(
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
                inst_writes(
                    builder,
                    builder.concatenate(
                        builder.use("r"),
                        builder.string(" = "),
                        _gv_expr(builder, builder.use("bv")),
                        builder.string(";"),
                    ),
                    builder.list_new(string_type(builder), builder.use("r")),
                ),
            ),
            push(builder, builder.use("out"), ctl_inst(builder, "close", "}")),
            builder.return_(
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _gval_temp(builder, argument(builder, "self"), builder.use("r")),
                )
            ),
        ),
    )
    # The logical shift of an int: through uint, whose `>>` shifts zeros in.
    function_implementation(
        builder,
        x,
        "h_ushr",
        body(
            builder,
            builder.let("out", insts_new(builder)),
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
                            _gv_expr(builder, builder.use("av")),
                            builder.string(") >> "),
                            _gv_expr(builder, builder.use("bv")),
                            builder.string(")"),
                        ),
                    ),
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
            builder.let("out", insts_new(builder)),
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
                    builder.entry("ty", builder.module_builder.as_(_scalar_t(builder, "bool"), eval_type(builder))),
                    builder.entry(
                        "expr",
                        builder.concatenate(
                            _gv_expr(builder, builder.use("av")),
                            builder.string(" "),
                            argument(builder, "op"),
                            builder.string(" "),
                            _gv_expr(builder, builder.use("bv")),
                        ),
                    ),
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
            builder.let("out", insts_new(builder)),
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
                        "expr", builder.concatenate(argument(builder, "op"), _gv_expr(builder, builder.use("av")))
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_construct",
        body(
            builder,
            builder.let("mod", argument(builder, "mod")),
            builder.let("td", _desc_of(builder, xx(builder), argument(builder, "ty"))),
            builder.let("elems", _elements(builder, argument(builder, "argument"))),
            builder.let("out", insts_new(builder)),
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
                                        _scalar_t(builder, builder.field(builder.use("td"), "kind")), eval_type(builder)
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
                            builder.let("ed", _desc_of(builder, xx(builder), builder.use("et"))),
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
                    builder.let("ed", _desc_of(builder, xx(builder), builder.use("et"))),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("ev"))),
                    push(builder, builder.use("exprs"), _gv_expr(builder, builder.use("ev"))),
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


def _bind_impl(builder, x, obj):
    bind_fresh_implementation(
        builder,
        x,
        obj,
        lambda br_t: unwrap_method(
            builder,
            as_eresult(
                builder,
                _operand(builder, xx(builder), loc(builder), outer(builder), argument(builder, "cv")),
                code_value_type(builder),
            ),
            br_t,
        ),
        insts_new,
        _append_code,
        _code_of,
        lambda v: reinterpret(builder, code_value_value(builder, v), "gval"),
        lambda br_t: _fresh(builder, _xmod(builder, br_t)),
        lambda r, v, vo: decl_inst(
            builder,
            _ir_of(builder, _xmod(builder, builder.module_builder.types_bind_result()), outer(builder)),
            r,
            _gv_expr(builder, v),
        ),
        lambda r: construct(builder, "gbinding", builder.entry("ty", outer(builder)), builder.entry("name", r)),
    )


def _binop(builder, host_fn, op_):
    """A binary operator's body: the host function `host_fn` (`h_arith`, `h_cmp`) over the operands, with `op_`."""
    return _hostop(
        builder,
        host_fn,
        op_,
        builder.entry("self", outer(builder)),
        builder.entry("a", argument(builder, "base")),
        builder.entry("b", argument(builder, "reference")),
    )


def _assign(builder, target, value):
    """`target = value;`, assigning the variables `target` names (its identifiers but members)."""
    return inst_writes(
        builder,
        builder.concatenate(
            _gv_expr(builder, target), builder.string(" = "), _gv_expr(builder, value), builder.string(";")
        ),
        host_call(builder, "h_flow_ids", _gv_expr(builder, target)),
    )


def _set_impl(builder, x, obj):
    x.append(
        builder.implement_interface(
            builder.use(obj),
            builder.module_builder.eval_aspect_set(),
            builder.entry(
                "set",
                body(
                    builder,
                    *deferred_method(
                        builder,
                        code_value_type(builder),
                        ("t", _operand_er(builder, outer(builder), argument(builder, "target"))),
                        ("v", _operand_er(builder, outer(builder), argument(builder, "value"))),
                    ),
                    builder.let("out", insts_new(builder)),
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


def _construct(builder, cv):
    """Constructs a value of the type (`outer`) from `cv`: a glsl value, a constant or a tuple of them."""
    return tm.host_operator_code_value(
        builder, "h_construct", _xmod(builder), builder.entry("ty", outer(builder)), builder.entry("argument", cv)
    )


def _constructible(builder, src):
    """Whether `src` values construct values of this type: glsl values, constants and tuples."""
    return or_bool(
        builder,
        is_const(builder, xx(builder), src),
        or_bool(
            builder,
            has_aspect(builder, xx(builder), src, "gtype"),
            builder.field(tm.tuple_types(builder, xx(builder), src), "is_some"),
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


def _conv_methods(builder, x):
    """The lossy conversions as methods on scalar values: `wrap(T)` between the integer kinds, `trunc(T)` from float
    to an integer kind, `to_float(float)` from any numeric kind; each a GLSL constructor call. One bound method type
    each (`gconv_wrap`, `gconv_trunc`, `gconv_to_float`).
    """
    to = builder.use("to")

    def kind_in(k, *kinds):
        c = builder.equal(k, builder.string(kinds[0]))
        for other in kinds[1:]:
            c = or_bool(builder, c, builder.equal(k, builder.string(other)))
        return c

    def conversion(op_, ok):
        """The bound method type `gconv_<op_>`: its call takes the scalar target type `to`; `ok(sk, tk)` is whether
        the operation converts the source kind `sk` to the target kind `tk`."""
        obj = "gconv_" + op_
        tm.method_type(builder, x, obj, "glsl conversion " + op_)
        x.append(
            builder.implement_interface(
                builder.use(obj),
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
                            builder.not_(has_aspect(builder, xx(builder), to, "gscalar")),
                            return_method(
                                builder,
                                error_code_value(
                                    builder,
                                    loc(builder),
                                    builder.concatenate(
                                        builder.string("glsl: " + op_ + " converts to a scalar type, not "),
                                        type_description(builder, to),
                                    ),
                                ),
                            ),
                        ),
                        builder.let("sk", aspect_call(builder, xx(builder), builder.use("st"), "gscalar", "kind")),
                        builder.let("tk", aspect_call(builder, xx(builder), to, "gscalar", "kind")),
                        builder.if_only(
                            builder.not_(ok(builder.use("sk"), builder.use("tk"))),
                            return_method(
                                builder,
                                error_code_value(
                                    builder,
                                    loc(builder),
                                    builder.concatenate(
                                        builder.string("glsl: no conversion " + op_ + " from "),
                                        builder.use("sk"),
                                        builder.string(" to "),
                                        builder.use("tk"),
                                    ),
                                ),
                            ),
                        ),
                        builder.let("v", _operand_m(builder, builder.use("st"), builder.use("rc"))),
                        builder.if_only(
                            builder.equal(builder.use("sk"), builder.use("tk")),
                            return_method(builder, ok_code_value(builder, builder.use("v"))),
                        ),
                        builder.let("out", insts_new(builder)),
                        _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                        builder.return_(
                            ok_code_value(
                                builder,
                                host_call_record(
                                    builder,
                                    "h_stmt",
                                    builder.entry("mod", _xmod(builder)),
                                    builder.entry("out", builder.use("out")),
                                    builder.entry("ty", to),
                                    builder.entry(
                                        "expr",
                                        builder.concatenate(
                                            _ir_of(builder, _xmod(builder), to),
                                            builder.string("("),
                                            _gv_expr(builder, builder.use("v")),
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
        lambda sk, tk: and_bool(builder, kind_in(sk, "int", "uint"), kind_in(tk, "int", "uint")),
    )
    conversion(
        "trunc",
        lambda sk, tk: and_bool(builder, builder.equal(sk, builder.string("float")), kind_in(tk, "int", "uint")),
    )
    conversion(
        "to_float",
        lambda sk, tk: and_bool(
            builder, kind_in(sk, "int", "uint", "float"), builder.equal(tk, builder.string("float"))
        ),
    )

    def when(m):
        k = inner_field(builder, "kind")
        if m == "wrap":
            return kind_in(k, "int", "uint")
        if m == "trunc":
            return builder.equal(k, builder.string("float"))
        return kind_in(k, "int", "uint", "float")

    tm.method_fields(
        builder,
        x,
        "gt_scalar",
        [
            ("wrap", "gconv_wrap"),
            ("trunc", "gconv_trunc"),
            ("to_float", "gconv_to_float"),
        ],
        when=when,
    )


def _vec_ir(builder, kind, n):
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
        to_string(builder, n),
    )


def _swizzle_stmts(builder, fail):
    """Statements binding `sw` to the swizzle the field key names (its letters counted in `st.len`), else leaving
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


def _def_types(builder, x):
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
    ids.append(lower_use(builder, "gtype_id"))
    ids.append(lower_use(builder, "gscalar_id"))
    for op_ in num_ops:
        ids.append(operator_id(builder, op_[0]))
    for op_ in int_ops:
        ids.append(operator_id(builder, op_[0]))
    for op_ in cmp_ops:
        ids.append(operator_id(builder, op_[0]))
    for op_ in eq_ops:
        ids.append(operator_id(builder, op_[0]))
    ids.append(operator_id(builder, "ushr"))
    ids.append(operator_id(builder, "neg"))
    ids.append(operator_id(builder, "bit_not"))
    ids.append(aspect_id(builder, "bind"))
    ids.append(aspect_id(builder, "set"))
    ids.append(aspect_id(builder, "field"))
    self_type(
        builder,
        x,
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
                                    _gval_new(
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
                                _gval_new(builder, outer(builder), host_call(builder, "h_float_lit", builder.use("d"))),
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
                            _gval_new(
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
    x.append(
        builder.implement_interface(
            builder.use("gt_scalar"), object_type(builder, "gtype"), builder.entry("ir", inner_field(builder, "kind"))
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("gt_scalar"),
            object_type(builder, "gscalar"),
            builder.entry("kind", inner_field(builder, "kind")),
        )
    )
    for op_ in num_ops:
        operator(
            builder,
            x,
            "gt_scalar",
            op_[0],
            builder.if_else(
                builder.equal(inner_field(builder, "kind"), builder.string("bool")),
                error_code_value(builder, loc(builder), "glsl: arithmetic on bool"),
                _binop(builder, "h_arith", op_[1]),
            ),
        )
    for op_ in int_ops:
        text = op_[1]
        on_bool = error_code_value(builder, loc(builder), "glsl: " + text + " on bool")
        for bop in bool_ops:
            if bop[0] == op_[0]:
                on_bool = _binop(builder, "h_logic", bop[1])
        operator(
            builder,
            x,
            "gt_scalar",
            op_[0],
            builder.if_else(
                builder.equal(inner_field(builder, "kind"), builder.string("bool")),
                on_bool,
                builder.if_else(
                    builder.equal(inner_field(builder, "kind"), builder.string("float")),
                    error_code_value(builder, loc(builder), "glsl: " + text + " on float"),
                    _binop(builder, "h_arith", text),
                ),
            ),
        )
    operator(
        builder,
        x,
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
                _binop(builder, "h_arith", ">>"),
                as_eresult(
                    builder,
                    host_call_record(
                        builder,
                        "h_ushr",
                        builder.entry("xx", xx(builder)),
                        builder.entry("loc", loc(builder)),
                        builder.entry("mod", _xmod(builder)),
                        builder.entry("self", outer(builder)),
                        builder.entry("a", argument(builder, "base")),
                        builder.entry("b", argument(builder, "reference")),
                    ),
                    code_value_type(builder),
                ),
            ),
        ),
    )
    for op_ in cmp_ops:
        operator(
            builder,
            x,
            "gt_scalar",
            op_[0],
            builder.if_else(
                builder.equal(inner_field(builder, "kind"), builder.string("bool")),
                error_code_value(builder, loc(builder), "glsl: ordering comparison on bool"),
                _binop(builder, "h_cmp", op_[1]),
            ),
        )
    for op_ in eq_ops:
        operator(builder, x, "gt_scalar", op_[0], _binop(builder, "h_cmp", op_[1]))
    operator(
        builder,
        x,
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
        x,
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
    _bind_impl(builder, x, "gt_scalar")
    _set_impl(builder, x, "gt_scalar")

    ids = []
    ids.append(lower_use(builder, "gtype_id"))
    ids.append(lower_use(builder, "gvec_id"))
    for op_ in num_ops:
        ids.append(operator_id(builder, op_[0]))
    for op_ in int_ops:
        ids.append(operator_id(builder, op_[0]))
    for op_ in eq_ops:
        ids.append(operator_id(builder, op_[0]))
    ids.append(operator_id(builder, "neg"))
    ids.append(operator_id(builder, "bit_not"))
    ids.append(aspect_id(builder, "bind"))
    ids.append(aspect_id(builder, "set"))
    ids.append(aspect_id(builder, "field"))
    self_type(
        builder,
        x,
        "gt_vec",
        _vec_ir(builder, inner_field(builder, "kind"), inner_field(builder, "n")),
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
    x.append(
        builder.implement_interface(
            builder.use("gt_vec"),
            object_type(builder, "gtype"),
            builder.entry("ir", _vec_ir(builder, inner_field(builder, "kind"), inner_field(builder, "n"))),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("gt_vec"),
            object_type(builder, "gvec"),
            builder.entry("kind", inner_field(builder, "kind")),
            builder.entry("n", inner_field(builder, "n")),
        )
    )
    for op_ in num_ops:
        operator(
            builder,
            x,
            "gt_vec",
            op_[0],
            builder.if_else(
                builder.equal(inner_field(builder, "kind"), builder.string("bool")),
                error_code_value(builder, loc(builder), "glsl: arithmetic on bvec"),
                _binop(builder, "h_arith", op_[1]),
            ),
        )
    for op_ in int_ops:
        operator(
            builder,
            x,
            "gt_vec",
            op_[0],
            builder.if_else(
                or_bool(
                    builder,
                    builder.equal(inner_field(builder, "kind"), builder.string("bool")),
                    builder.equal(inner_field(builder, "kind"), builder.string("float")),
                ),
                error_code_value(builder, loc(builder), "glsl: " + op_[1] + " on a non-integer vector"),
                _binop(builder, "h_arith", op_[1]),
            ),
        )
    for op_ in eq_ops:
        operator(builder, x, "gt_vec", op_[0], _binop(builder, "h_cmp", op_[1]))
    operator(
        builder,
        x,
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
        x,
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
    _bind_impl(builder, x, "gt_vec")
    _set_impl(builder, x, "gt_vec")
    x.append(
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
                                    builder, _operand_er(builder, outer(builder), argument(builder, "value")), fail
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
                        builder, "__fc", "sw", string_type(builder), lambda fail: _swizzle_stmts(builder, fail)
                    ),
                    tm.fail_gathered(builder, "__fc", tm.fail_return(builder)),
                    tm.part_value(builder, "s"),
                    tm.part_value(builder, "sw"),
                    builder.let(
                        "rty",
                        builder.if_else(
                            builder.equal(builder.field(builder.use("st"), "len"), number(builder, 1)),
                            builder.module_builder.as_(
                                _scalar_t(builder, inner_field(builder, "kind")), eval_type(builder)
                            ),
                            builder.module_builder.as_(
                                _vec_t(builder, inner_field(builder, "kind"), builder.field(builder.use("st"), "len")),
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
                                _gval_new(
                                    builder,
                                    builder.use("rty"),
                                    builder.concatenate(
                                        _gv_expr(builder, builder.use("s")), builder.string("."), builder.use("sw")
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
    for op_ in num_ops:
        ids.append(operator_id(builder, op_[0]))
    for op_ in eq_ops:
        ids.append(operator_id(builder, op_[0]))
    ids.append(operator_id(builder, "neg"))
    ids.append(aspect_id(builder, "bind"))
    ids.append(aspect_id(builder, "set"))
    self_type(
        builder,
        x,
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
    x.append(
        builder.implement_interface(
            builder.use("gt_mat"),
            object_type(builder, "gtype"),
            builder.entry(
                "ir", builder.concatenate(builder.string("mat"), to_string(builder, inner_field(builder, "n")))
            ),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("gt_mat"), object_type(builder, "gmat"), builder.entry("n", inner_field(builder, "n"))
        )
    )
    for op_ in num_ops:
        operator(builder, x, "gt_mat", op_[0], _binop(builder, "h_arith", op_[1]))
    for op_ in eq_ops:
        operator(builder, x, "gt_mat", op_[0], _binop(builder, "h_cmp", op_[1]))
    operator(builder, x, "gt_mat", "neg", _unary(builder, "-"))
    _bind_impl(builder, x, "gt_mat")
    _set_impl(builder, x, "gt_mat")

    self_type(
        builder,
        x,
        "gt_void",
        builder.string("void"),
        builder.aspect_dispatch(lower_use(builder, "gtype_id"), lower_use(builder, "gvoid_id")),
        body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), source_type(builder)))),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "gvoid"))),
    )
    x.append(
        builder.implement_interface(
            builder.use("gt_void"), object_type(builder, "gtype"), builder.entry("ir", builder.string("void"))
        )
    )
    x.append(builder.implement_interface(builder.use("gt_void"), object_type(builder, "gvoid")))

    # `sampler2D`: an opaque handle, declared only as a uniform (`uniform_fn`) and passed to `texture`.
    self_type(
        builder,
        x,
        "gt_sampler",
        builder.string("sampler2D"),
        builder.aspect_dispatch(lower_use(builder, "gtype_id"), lower_use(builder, "gsampler_id")),
        body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), source_type(builder)))),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "gsampler"))),
    )
    x.append(
        builder.implement_interface(
            builder.use("gt_sampler"), object_type(builder, "gtype"), builder.entry("ir", builder.string("sampler2D"))
        )
    )
    x.append(builder.implement_interface(builder.use("gt_sampler"), object_type(builder, "gsampler")))


def _member_ident(builder, keys, key):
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


def _struct_record(builder, x):
    """`gt_struct`'s record view: its field types by key, and the fields of a value (code-less reads of its
    members)."""
    keys = inner_field(builder, "keys")
    elems = inner_field(builder, "elems")
    x.append(
        builder.implement_interface(
            builder.use("gt_struct"),
            aspect_interface(builder, "record"),
            builder.entry("field_types", tm.member_types(builder, keys, elems)),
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
                        elems,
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
                                        _gval_new(
                                            builder,
                                            builder.use("pt"),
                                            builder.concatenate(
                                                builder.call_method(builder.use("sv"), "expr", builder.tuple()),
                                                builder.string("."),
                                                _member_ident(builder, keys, builder.use("pk")),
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


def _def_struct(builder, x):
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
        x,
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
            builder.let("mod", _xmod(builder)),
            builder.let(
                "rf",
                tm.composite_parts(builder, argument(builder, "cv"), "record"),
            ),
            builder.let("out", insts_new(builder)),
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
                                _operand_er(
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
                        push(builder, builder.use("exprs"), _gv_expr(builder, builder.use("fv"))),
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
    x.append(
        builder.implement_interface(
            builder.use("gt_struct"),
            object_type(builder, "gtype"),
            builder.entry(
                "ir",
                builder.module_builder.panic(builder.string("glsl: a struct is spelled by its module (gmod.ir)")),
            ),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("gt_struct"),
            object_type(builder, "gstruct"),
            builder.entry("id", inner_field(builder, "id")),
            builder.entry("name", inner_field(builder, "name")),
            builder.entry("keys", inner_field(builder, "keys")),
            builder.entry("elems", inner_field(builder, "elems")),
        )
    )
    _bind_impl(builder, x, "gt_struct")
    _set_impl(builder, x, "gt_struct")
    _struct_record(builder, x)
    x.append(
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
                                    builder, _operand_er(builder, outer(builder), argument(builder, "value")), fail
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
                                _gval_new(
                                    builder,
                                    builder.use("ft"),
                                    builder.concatenate(
                                        _gv_expr(builder, builder.use("s")),
                                        builder.string("."),
                                        _member_ident(builder, inner_field(builder, "keys"), builder.use("key")),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _def_refs(builder, x):
    self_type(
        builder,
        x,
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
    x.append(
        builder.implement_interface(
            builder.use("gt_fn"),
            object_type(builder, "gtype"),
            builder.entry("ir", builder.module_builder.panic(builder.string("glsl: function type has no name"))),
        ),
    )
    x.append(
        builder.implement_interface(
            builder.use("gt_fn"),
            object_type(builder, "gfn"),
            builder.entry("params", inner_field(builder, "params")),
            builder.entry("ret", inner_field(builder, "ret")),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("gt_fn"),
            aspect_interface(builder, "function"),
            builder.entry(
                "call",
                body(
                    builder,
                    builder.let("out", insts_new(builder)),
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
                                    builder, _operand_er(builder, outer(builder), argument(builder, "function")), fail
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
                                    builder.list_new(builder.module_builder.types_code_value(), argument(builder, "argument")),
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
                            # the tuple's own code first (a literal's parts arrive code-free, their code hoisted into the literal's);
                            # one parameter: the argument is the element, its code travels in the converted operand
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
                                                    _operand_er(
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
                                            push(builder, builder.use("exprs"), _gv_expr(builder, builder.use("v"))),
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
                            _gv_expr(builder, builder.use("f")),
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
                                inst(builder, builder.concatenate(builder.use("call"), builder.string(";"))),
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
                                builder.entry("mod", _xmod(builder)),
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
    ids.append(lower_use(builder, "ggtype_m_id"))
    ids.append(aspect_id(builder, "function"))
    ids.append(aspect_id(builder, "field"))
    ids.append(aspect_id(builder, "set"))
    for op_ in bin_ops:
        ids.append(operator_id(builder, op_))
    for op_ in un_ops:
        ids.append(operator_id(builder, op_))
    self_type(
        builder,
        x,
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
    x.append(
        builder.implement_interface(
            builder.use("gt_global"),
            object_type(builder, "ggtype_m"),
            builder.entry("name", inner_field(builder, "name")),
            builder.entry("base", inner_field(builder, "base")),
        )
    )

    def self_arg(recv):
        """The receiver of a builtin aspect method impl (`recv` its record field) as a global value."""
        return host_call_record(
            builder, "h_gval", builder.entry("xx", xx(builder)), builder.entry("cv", argument(builder, recv))
        )

    base_arg = host_call_record(
        builder, "h_gval", builder.entry("xx", xx(builder)), builder.entry("cv", argument(builder, "base"))
    )
    for op_ in bin_ops:
        x.append(
            builder.implement_interface(
                builder.use("gt_global"),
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
                                    builder.entry("base", base_arg),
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
                builder.use("gt_global"),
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
                                    builder.entry("base", base_arg),
                                ),
                            )
                        ),
                    ),
                ),
            )
        )
    x.append(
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
                                builder.entry("function", self_arg("function")),
                                builder.entry("argument", argument(builder, "argument")),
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
                                builder.entry("value", self_arg("value")),
                                builder.entry("key", argument(builder, "key")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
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
                                builder.entry("target", self_arg("target")),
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
        x,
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
    x.append(
        builder.implement_interface(
            builder.use("gt_block"),
            object_type(builder, "gblock_m"),
            builder.entry("fields", inner_field(builder, "fields")),
            builder.entry("name", inner_field(builder, "name")),
        )
    )
    x.append(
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
                            lambda m: builder.call_method(m, "key", builder.tuple()),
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
                                    _gval_new(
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


def _def_module(builder, x):
    method(builder, x, "gmod", "xx", builder.tuple(), builder.types_expr_context(), inner_field(builder, "xx", "value"))
    x.append(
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
        x,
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
        x,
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
    tm.module_definitions_lookup(builder, x, "gmod", "gdef")
    # A type's glsl spelling. A struct is declared once per identity, on first use: its field types first (a
    # nested struct's declaration precedes it), then `struct <name> { .. };` under a name minted from its hint.
    cx = inner_field(builder, "xx", "value")
    method(
        builder,
        x,
        "gmod",
        "ir",
        eval_type(builder),
        string_type(builder),
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, cx, builder.use("arg"), "gstruct")),
                return_method(
                    builder,
                    host_call_record(builder, "h_ir", builder.entry("xx", cx), builder.entry("ty", builder.use("arg"))),
                ),
            ),
            builder.return_(
                tm.define_once(
                    builder,
                    outer(builder),
                    aspect_call(builder, cx, builder.use("arg"), "gstruct", "id"),
                    builder.sequence(
                        builder.let("parts", builder.list_new(string_type(builder))),
                        tm.zip_lists(
                            builder,
                            aspect_call(builder, cx, builder.use("arg"), "gstruct", "keys"),
                            aspect_call(builder, cx, builder.use("arg"), "gstruct", "elems"),
                            "fk",
                            "fty",
                            eval_type(builder),
                            builder.if_only(
                                builder.not_(
                                    or_bool(
                                        builder,
                                        or_bool(
                                            builder,
                                            has_aspect(builder, cx, builder.use("fty"), "gscalar"),
                                            has_aspect(builder, cx, builder.use("fty"), "gvec"),
                                        ),
                                        or_bool(
                                            builder,
                                            has_aspect(builder, cx, builder.use("fty"), "gmat"),
                                            has_aspect(builder, cx, builder.use("fty"), "gstruct"),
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
                                    _member_ident(
                                        builder,
                                        aspect_call(builder, cx, builder.use("arg"), "gstruct", "keys"),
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
                                aspect_call(builder, cx, builder.use("arg"), "gstruct", "name"),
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
    x.append(
        builder.method_implementation(
            builder.use("gmod"),
            "decl",
            string_type(builder),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(push(builder, inner_field(builder, "decls"), builder.use("arg"))),
        ),
    )
    x.append(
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
        x,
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
        x,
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
        x,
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
        x,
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
            builder.let("pdecls", insts_new(builder)),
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
                        decl_inst(builder, _ir_of(builder, outer(builder), builder.use("pty")), builder.use("an")),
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
            builder.let("tail", insts_new(builder)),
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
                        inst(
                            builder,
                            builder.concatenate(
                                builder.string("return "), _gv_expr(builder, builder.use("v")), builder.string(";")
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
                                insts_lt(builder),
                                builder.list_new(
                                    lowered_object_type(builder, "ginst"),
                                    inst(builder, builder.string_constant("return;")),
                                ),
                            ),
                            builder.if_else(
                                builder.use("ended"),
                                builder.option_none(insts_lt(builder)),
                                builder.option_some(insts_lt(builder), builder.use("tail")),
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
        x,
        "gmod",
        "render",
        builder.tuple(),
        _render_t(builder),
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


def _if_branch_stmts(builder, cv_var, c, label):
    """An `if` arm's accounting over its result `cv_var`, a block labeled `label`: its errors are added to the
    expr_err list `c` and leave the block."""
    fail = tm.fail_collect(builder, c, builder.module_builder.return_label(label))
    valued = and_bool(
        builder, code_value_has_value(builder, builder.use(cv_var)), _is_glsl(builder, xx(builder), builder.use(cv_var))
    )
    return builder.module_builder.labeled(
        label,
        builder.sequence(
            builder.if_only(
                and_bool(
                    builder,
                    code_value_has_value(builder, builder.use(cv_var)),
                    builder.not_(_is_glsl(builder, xx(builder), builder.use(cv_var))),
                ),
                fail("if branches must yield glsl values"),
            ),
            tm.arms_branch(
                builder,
                cv_var,
                valued,
                [
                    tm.arms_first_valued(builder, code_value_value_type(builder, builder.use(cv_var))),
                    builder.let(
                        "bv",
                        tm.unwrap_or(
                            builder,
                            _operand_er(builder, builder.field(builder.use("st"), "ty", "value"), builder.use(cv_var)),
                            fail,
                        ),
                    ),
                    _append_code(builder, builder.use("bo"), code_value_code(builder, builder.use("bv"))),
                    push(
                        builder,
                        builder.use("bo"),
                        inst_writes(
                            builder,
                            builder.concatenate(
                                builder.field(builder.use("st"), "res"),
                                builder.string(" = "),
                                _gv_expr(builder, builder.use("bv")),
                                builder.string(";"),
                            ),
                            builder.list_new(string_type(builder), builder.field(builder.use("st"), "res")),
                        ),
                    ),
                ],
                [_append_code(builder, builder.use("bo"), code_value_code(builder, builder.use(cv_var)))],
                [],
            ),
        ),
    )


def _push_all(builder, insts):
    return builder.foreach(insts, "i0", push(builder, builder.use("out"), builder.use("i0")))


def _def_target(builder, x):
    x.append(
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
                    builder.let("out", insts_new(builder)),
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
                            exit_inst(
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
                                land_inst(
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
                                        _gval_temp(builder, builder.use("at"), builder.use("lbl")),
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
                lambda cv: _is_glsl(builder, xx(builder), cv),
                lambda cv: builder.if_else(
                    has_aspect(builder, xx(builder), code_value_value_type(builder, cv), "ggtype_m"),
                    unwrap_method(
                        builder,
                        as_eresult(
                            builder,
                            _operand(
                                builder,
                                xx(builder),
                                loc(builder),
                                aspect_call(
                                    builder, xx(builder), code_value_value_type(builder, cv), "ggtype_m", "base"
                                ),
                                cv,
                            ),
                            code_value_type(builder),
                        ),
                        builder.module_builder.types_exit_value(),
                    ),
                    cv,
                ),
            ),
            structural_exits(builder)[2],
            builder.entry(
                "exit",
                body(
                    builder,
                    builder.let("out", insts_new(builder)),
                    _append_code(builder, builder.use("out"), argument(builder, "value", "code")),
                    push(
                        builder,
                        builder.use("out"),
                        exit_inst(
                            builder,
                            builder.call_method(inner_field(builder, "mod"), "label_of", argument(builder, "dest")),
                            builder.if_else(
                                builder.field(argument(builder, "argument"), "is_some"),
                                builder.option_some(
                                    string_type(builder), _gv_expr(builder, argument(builder, "value"))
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
                        _operand_er(
                            builder,
                            builder.module_builder.as_(_scalar_t(builder, "bool"), eval_type(builder)),
                            argument(builder, "cv"),
                        )
                    ),
                ),
            ),
            builder.entry(
                "if",
                body(
                    builder,
                    builder.let("mod", _xmod(builder)),
                    builder.let("out", insts_new(builder)),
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
                                ctl_inst(
                                    builder,
                                    "if",
                                    builder.concatenate(
                                        builder.string("if ("),
                                        _gv_expr(builder, builder.use("c")),
                                        builder.string(") {"),
                                    ),
                                ),
                            ),
                            builder.let("bo", insts_new(builder)),
                            builder.let("b", builder.field(builder.use("br"), "body")),
                            _if_branch_stmts(builder, "b", "__ic", "__ibl"),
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
                                push(builder, builder.use("out"), ctl_inst(builder, "else", "} else {")),
                                push(builder, builder.use("out"), ctl_inst(builder, "close", "}")),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.field(argument(builder, "else"), "is_some"),
                        builder.sequence(
                            builder.let("bo", insts_new(builder)),
                            builder.let("b", builder.field(argument(builder, "else"), "value")),
                            _if_branch_stmts(builder, "b", "__ic", "__iel"),
                            _push_all(builder, builder.use("bo")),
                            push(builder, builder.use("out"), ctl_inst(builder, "close", "}")),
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
                                push(builder, builder.use("out"), ctl_inst(builder, "close", "}")),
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
                    builder.let("all", insts_new(builder)),
                    push(
                        builder,
                        builder.use("all"),
                        decl_inst(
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
                                _gval_temp(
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
                    builder.let("out", insts_new(builder)),
                    push(builder, builder.use("out"), ctl_inst(builder, "loop", "while (true) {")),
                    _append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "body"))),
                    push(builder, builder.use("out"), ctl_inst(builder, "close", "}")),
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
    for k in keys:
        items.append(builder.string(k))
    return builder.list_new(string_type(builder), *items)


def _fail_fn(builder):
    """The `fail` of a failing host function (`fn_fails`): its errors leave it."""
    return tm.Fail(lambda msg: fail_error(builder, loc(builder), msg), lambda errs: tm.fail_errors(builder, errs), True)


def _field_fail(builder, label):
    """The `fail` of one part of `h_fields`: its errors are added to `__hfc` and it leaves the block `label`."""
    return tm.fail_collect(builder, "__hfc", builder.module_builder.return_label(label))


def _def_hooks(builder, x):
    _fn_def(builder, x, "h_var_code", string_type(builder), string_type(builder))
    _fn_def(
        builder,
        x,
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
        x,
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
        x,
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
            tm.fail_gathered(builder, "__hfc", _fail_fn(builder)),
            builder.return_(builder.use("fields")),
        ),
    )
    _definition_fns(builder, x)


def _definition_fns(builder, x):
    """The declarations as host functions over the module (`c_<kind>`; the host-facing `<kind>` unwraps the module
    object): each yields the lowering wrapper over the glsl type naming the symbol (`gt_global` for a variable, a
    builtin variable or a function, `gt_block` for a uniform block), so a declaration is a host value, and an empty
    of that type inside a glsl body. A wrong argument is a panic: this runtime is the program's compile time.
    """
    pair_t = builder.module_builder.tuple_of(builder.module_builder.types_constkey(), eval_type(builder))

    def wrap(obj, *fields):
        return tm.lower_wrapper(builder, construct(builder, obj, *fields))

    def cx():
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
    for gv in GL_VARS:
        gl_vars.append(builder.entry(gv[0], builder.string(gv[1] + gv[2])))
    _fn_def(
        builder,
        x,
        "c_gl_fn",
        builder.record(builder.entry("name", string_type(builder))),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        x,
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
        _fn_def(
            builder,
            x,
            "c_" + kind,
            builder.record(
                builder.entry("mod", _gmod_t(builder)),
                builder.entry("name", string_type(builder)),
                builder.entry("ty", eval_type(builder)),
            ),
            builder.module_builder.eval_value(),
        )
        function_implementation(
            builder,
            x,
            "c_" + kind,
            body(
                builder,
                builder.let("cx", cx()),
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
    _fn_def(
        builder,
        x,
        "c_uniform_block_fn",
        builder.record(
            builder.entry("mod", _gmod_t(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("layout", string_type(builder)),
            builder.entry("fields", builder.list_type(pair_t)),
        ),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        x,
        "c_uniform_block_fn",
        body(
            builder,
            builder.let("cx", cx()),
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
        _fn_def(
            builder,
            x,
            "c_" + kind,
            builder.record(
                builder.entry("mod", _gmod_t(builder)),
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
            x,
            "c_" + kind,
            body(
                builder,
                builder.let("cx", cx()),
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


def _declaration_fns(builder, y):
    """The host-facing declarations (`GGFN_KINDS`): each unwraps the module object and calls its `c_<kind>`."""
    mod_t = builder.field(builder.use("mod_o"), "type")
    pair_t = builder.module_builder.tuple_of(builder.module_builder.types_constkey(), eval_type(builder))
    for kind, fields in [
        ("gl_fn", [("name", string_type(builder))]),
        ("in_fn", [("mod", mod_t), ("name", string_type(builder)), ("ty", eval_type(builder))]),
        ("out_fn", [("mod", mod_t), ("name", string_type(builder)), ("ty", eval_type(builder))]),
        ("uniform_fn", [("mod", mod_t), ("name", string_type(builder)), ("ty", eval_type(builder))]),
        (
            "uniform_block_fn",
            [
                ("mod", mod_t),
                ("name", string_type(builder)),
                ("layout", string_type(builder)),
                ("fields", builder.list_type(pair_t)),
            ],
        ),
        (
            "func_fn",
            [
                ("mod", mod_t),
                ("name", string_type(builder)),
                ("params", builder.list_type(string_type(builder))),
                ("ty", eval_type(builder)),
                ("body", builder.module_builder.types_expr()),
            ],
        ),
        (
            "export_fn",
            [
                ("mod", mod_t),
                ("name", string_type(builder)),
                ("params", builder.list_type(string_type(builder))),
                ("ty", eval_type(builder)),
                ("body", builder.module_builder.types_expr()),
            ],
        ),
    ]:
        tm.function_definition(
            builder,
            y,
            "glsl",
            kind,
            builder.record(*[builder.entry(n, t_) for n, t_ in fields]),
            builder.module_builder.eval_value(),
        )
        if kind in ("func_fn", "export_fn"):
            # Their bodies compile at the call: the errors are thrown to the module's top level.
            tm.function_module_throws(builder, kind)
        args = [
            builder.entry(
                n,
                builder.call_method(argument(builder, n), "m", builder.tuple()) if n == "mod" else argument(builder, n),
            )
            for n, _ in fields
        ]
        tm.function_implementation(
            builder,
            y,
            kind,
            body(
                builder,
                builder.return_(
                    builder.call(builder.field(builder.lower_use("k"), "c_" + kind), builder.record(*args))
                ),
            ),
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


def _def_builtins(builder, x):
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
                sigs.append(builder.string(" ".join(parts)))
        entries.append(builder.entry(row[0], builder.list_new(string_type(builder), *sigs)))
    x.append(
        builder.let("gsigs", builder.map_new(string_type(builder), builder.list_type(string_type(builder)), *entries))
    )
    _fn_def(
        builder,
        x,
        "h_desc_match",
        builder.record(builder.entry("want", _desc_t(builder)), builder.entry("have", object_type(builder, "gargd_u"))),
        bool_type(builder),
    )
    function_implementation(
        builder,
        x,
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
    _fn_def(builder, x, "h_args_text", builder.list_type(object_type(builder, "gargd_u")), string_type(builder))
    function_implementation(
        builder,
        x,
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
        x,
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
    x.append(
        builder.implement_interface(
            builder.use("gbuiltin_t"),
            object_type(builder, "gbuiltin_m"),
            builder.entry("name", inner_field(builder, "name")),
        )
    )
    tm.define_empty_binding(builder, x, "gebinding", "glsl empty value binding")
    x.append(
        builder.implement_interface(
            builder.use("gbuiltin_t"),
            builder.module_builder.eval_aspect_bind(),
            builder.entry("bind", tm.bind_empty(builder, "gebinding")),
        )
    )
    x.append(
        builder.implement_interface(
            builder.use("gbuiltin_t"),
            aspect_interface(builder, "function"),
            builder.entry(
                "call",
                body(
                    builder,
                    builder.let("mod", _xmod(builder)),
                    builder.let("elems", _elements_m(builder, argument(builder, "argument"))),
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
                                                _desc_of(builder, xx(builder), builder.use("et")),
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
                    builder.let("out", insts_new(builder)),
                    # the tuple's own code first (a literal's parts arrive code-free, their code hoisted into the literal's)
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
                                                                _operand_er(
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
                                                            _gv_expr(builder, builder.use("ev")),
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
    x = []
    x.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, x)
    x.append(builder.let("errs", builder.import_local("errs", errs.FILE)))
    x.append(builder.let("d", builder.define()))
    # A builtin call argument's descriptor: a glsl type's descriptor, or a numeric constant (any non-bool scalar).
    x.append(builder.let("gargd_u", builder.call_method_no_argument(builder.use("d"), "union")))
    for name, tag, type_ref in [
        ("gad_typed", "typed", _desc_t(builder)),
        ("gad_num", "num", builder.tuple()),
    ]:
        x.append(
            builder.let(
                name,
                builder.call_method(
                    builder.use("gargd_u"),
                    "variant",
                    builder.record(builder.entry("tag", builder.string(tag)), builder.entry("type_ref", type_ref)),
                ),
            )
        )
    x.append(builder.option_type_let())
    _def_data(builder, x)
    _def_helpers(builder, x)
    _def_arith(builder, x)
    _def_types(builder, x)
    _conv_methods(builder, x)
    _def_struct(builder, x)
    _def_refs(builder, x)
    _def_module(builder, x)
    _def_target(builder, x)
    _def_hooks(builder, x)
    _def_builtins(builder, x)
    _fn_def(
        builder,
        x,
        "c_fn",
        builder.record(
            builder.entry("params", builder.list_type(eval_type(builder))), builder.entry("ret", eval_type(builder))
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        x,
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
    _fn_def(
        builder,
        x,
        "c_struct",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("fields", builder.map_type(builder.module_builder.types_constkey(), eval_type(builder))),
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        x,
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
    _fn_def(
        builder,
        x,
        "c_desc",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("ty", eval_type(builder))),
        _desc_t(builder),
    )
    function_implementation(
        builder, x, "c_desc", body(builder, builder.return_(_desc_of(builder, xx(builder), argument(builder, "ty"))))
    )
    x.append(builder.let("glsl_b", builder.define_function(builder.use("d"), "glsl")))
    x.append(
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
    x.append(builder.finish(builder.use("d")))
    defs = []
    defs.append(builder.entry("new", builder.field(builder.use("glsl_b"), "func")))
    defs.append(builder.entry("mod_t", object_type(builder, "gmod")))
    defs.append(builder.entry("fn", builder.use("c_fn")))
    defs.append(builder.entry("desc", builder.use("c_desc")))
    defs.append(builder.entry("struct", builder.use("c_struct")))
    defs.append(builder.entry("field_t", object_type(builder, "gfield")))
    defs.append(builder.entry("field_new", builder.field(builder.use("gfield"), "new")))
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
        defs.append(builder.entry(obj + "_new", builder.field(builder.use(obj), "new")))
    for kind in GGFN_KINDS:
        defs.append(builder.entry("c_" + kind, builder.use("c_" + kind)))
    x.append(builder.return_(builder.record(*defs)))

    # The type objects and hooks are made at the stage above: lowered, their constructors (callable types) are the
    # functions this host-facing level calls (`lty`, `mk_arg`); at one level a constructor is a type, not callable.
    y = []
    y.append(builder.let("k", builder.lower(builder.module_builder.sequence(x))))
    exported = []
    for kind in KINDS:
        exported.append(kind)
        y.append(
            builder.let(
                kind,
                lowered_type_instance(
                    builder, "gt_scalar", builder.record(builder.entry("kind", builder.string(kind)))
                ),
            )
        )
        for n in range(2, 5):
            name = ("" if kind == "float" else kind[0]) + "vec" + str(n)
            exported.append(name)
            y.append(
                builder.let(
                    name,
                    lowered_type_instance(
                        builder,
                        "gt_vec",
                        builder.record(
                            builder.entry("kind", builder.string(kind)), builder.entry("n", builder.int_of(n))
                        ),
                    ),
                )
            )
    for n in range(2, 5):
        exported.append("mat" + str(n))
        y.append(
            builder.let(
                "mat" + str(n),
                lowered_type_instance(builder, "gt_mat", builder.record(builder.entry("n", builder.int_of(n)))),
            )
        )
    exported.append("void")
    y.append(builder.let("void", lowered_type_instance(builder, "gt_void", builder.tuple())))
    exported.append("sampler2D")
    y.append(builder.let("sampler2D", lowered_type_instance(builder, "gt_sampler", builder.tuple())))
    exported.extend(GGFN_KINDS)
    y.append(builder.let("d", builder.define()))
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
    y.append(builder.let("gbuiltins", builder.record(*builtins)))
    y.append(builder.option_type_let())
    y.append(builder.let("mod_o", builder.define_object(builder.use("d"), "glsl module")))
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
            builder.option_type_some(_render_t(builder)),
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
        ),
    )
    y.append(
        builder.method_implementation(
            builder.use("mod_o"),
            "decl",
            string_type(builder),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "m"), "decl", builder.use("arg"))),
        )
    )
    _declaration_fns(builder, y)
    y.append(builder.let("glsl_b", builder.define_function(builder.use("d"), "glsl")))
    y.append(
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
    y.append(builder.finish(builder.use("d")))
    ydefs = []
    ydefs.append(builder.entry("new", builder.field(builder.use("glsl_b"), "func")))
    ydefs.append(builder.entry("mod_t", builder.field(builder.use("mod_o"), "type")))
    for name in ["fn", "desc", "struct", "field_t", "field_new"]:
        ydefs.append(builder.entry(name, builder.field(builder.use("k"), name)))
    for name in exported:
        ydefs.append(builder.entry(name, builder.use(name)))
    ydefs.append(builder.entry("builtins", builder.use("gbuiltins")))
    y.append(builder.return_(builder.record(*ydefs)))

    top = []
    top.append(builder.let("k", builder.lower(builder.module_builder.sequence(y))))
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


def _def_data(builder, x):
    define_interface(builder, x, "gfield_m")
    define_object(
        builder,
        x,
        "gfield",
        "glsl block field",
        builder.record(
            builder.entry("key", builder.module_builder.types_constkey()), builder.entry("ty", eval_type(builder))
        ),
    )
    accessor(builder, x, "gfield", "key", builder.module_builder.types_constkey())
    accessor(builder, x, "gfield", "ty", eval_type(builder))
    define_interface(builder, x, "gtype", builder.entry("ir", string_type(builder)))
    define_interface(builder, x, "gscalar", builder.entry("kind", string_type(builder)))
    define_interface(
        builder, x, "gvec", builder.entry("kind", string_type(builder)), builder.entry("n", int_type(builder))
    )
    define_interface(builder, x, "gmat", builder.entry("n", int_type(builder)))
    define_interface(builder, x, "gvoid")
    define_interface(builder, x, "gsampler")
    define_interface(
        builder,
        x,
        "gstruct",
        builder.entry("id", tm.unique_type(builder)),
        builder.entry("name", string_type(builder)),
        builder.entry("keys", builder.list_type(builder.module_builder.types_constkey())),
        builder.entry("elems", builder.list_type(eval_type(builder))),
    )
    define_interface(
        builder,
        x,
        "gfn",
        builder.entry("params", builder.list_type(eval_type(builder))),
        builder.entry("ret", eval_type(builder)),
    )
    define_interface(
        builder, x, "ggtype_m", builder.entry("name", string_type(builder)), builder.entry("base", eval_type(builder))
    )
    define_interface(
        builder,
        x,
        "gblock_m",
        builder.entry("fields", builder.list_type(object_type(builder, "gfield"))),
        builder.entry("name", string_type(builder)),
    )
    define_interface(builder, x, "gbuiltin_m", builder.entry("name", string_type(builder)))
    for vo in ["ginst", "glabel", "gmod"]:
        define_interface(builder, x, vo + "_m")
    opt_str = builder.call(builder.module_builder.types_option(), string_type(builder))
    # A body statement (glsl_flow.py: what `label` and `value` are per `kind`).
    define_object(
        builder,
        x,
        "ginst",
        "glsl statement",
        builder.record(
            builder.entry("kind", string_type(builder)),
            builder.entry("text", string_type(builder)),
            builder.entry("label", opt_str),
            builder.entry("value", opt_str),
            builder.entry("writes", builder.list_type(string_type(builder))),
        ),
    )
    for field, typ in [
        ("kind", string_type(builder)),
        ("text", string_type(builder)),
        ("label", opt_str),
        ("value", opt_str),
        ("writes", builder.list_type(string_type(builder))),
    ]:
        accessor(builder, x, "ginst", field, typ)
    define_object(
        builder,
        x,
        "glabel",
        "glsl block label",
        builder.record(builder.entry("key", builder.types_jump_key()), builder.entry("name", string_type(builder))),
    )
    accessor(builder, x, "glabel", "key", builder.types_jump_key())
    accessor(builder, x, "glabel", "name", string_type(builder))
    define_object(builder, x, "gcode", "glsl code", builder.record(builder.entry("insts", insts_t(builder))))
    x.append(builder.implement_interface(builder.use("gcode"), builder.module_builder.builtin("eval", "code_dyn")))
    method(builder, x, "gcode", "insts", builder.tuple(), insts_t(builder), inner_field(builder, "insts"))
    define_object(
        builder,
        x,
        "gval",
        "glsl value",
        builder.record(
            builder.entry("ty", eval_type(builder)),
            builder.entry("expr", string_type(builder)),
            builder.entry("temp", bool_type(builder)),
        ),
    )
    x.append(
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
    accessor(builder, x, "gval", "expr", string_type(builder))
    accessor(builder, x, "gval", "ty", eval_type(builder))
    accessor(builder, x, "gval", "temp", bool_type(builder))
    x.append(
        builder.implement_interface(
            builder.use("gval"),
            builder.module_builder.eval_value(),
            builder.entry("type", inner_field(builder, "ty")),
            builder.entry("artifact_exporter", tm.artifact_exporter_implementation(builder, "gval")),
        )
    )
    tm.define_record(
        builder, x, "gdef", "glsl definition", [("id", tm.unique_type(builder)), ("ref", tm.string_type(builder))]
    )
    define_object(
        builder,
        x,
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
    define_object(builder, x, "gtarget", "glsl target", builder.record(builder.entry("mod", _gmod_t(builder))))
    accessor(builder, x, "gtarget", "mod", _gmod_t(builder))
    define_object(
        builder,
        x,
        "gbinding",
        "glsl binding",
        builder.record(builder.entry("ty", eval_type(builder)), builder.entry("name", string_type(builder))),
    )
    x.append(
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
                        _gval_new(builder, inner_field(builder, "ty"), inner_field(builder, "name")),
                    ),
                ),
            ),
            builder.entry("drop", binding_drop_body(builder)),
            builder.entry("fork", outer(builder)),
            builder.entry("merge", builder.eresult_ok(builder.module_builder.eval_binding(), outer(builder))),
        )
    )
    define_object(
        builder, x, "gt_scalar", "glsl scalar type", builder.record(builder.entry("kind", string_type(builder)))
    )
    define_object(
        builder,
        x,
        "gt_vec",
        "glsl vector type",
        builder.record(builder.entry("kind", string_type(builder)), builder.entry("n", int_type(builder))),
    )
    define_object(builder, x, "gt_mat", "glsl matrix type", builder.record(builder.entry("n", int_type(builder))))
    define_object(builder, x, "gt_void", "glsl void type", builder.tuple())
    define_object(builder, x, "gt_sampler", "glsl sampler type", builder.tuple())
    # A user struct: `id` its identity, `name` the hint its module mints the declaration's name from (gmod.ir).
    define_object(
        builder,
        x,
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
        x,
        "gt_fn",
        "glsl function type",
        builder.record(
            builder.entry("params", builder.list_type(eval_type(builder))), builder.entry("ret", eval_type(builder))
        ),
    )
    define_object(
        builder,
        x,
        "gt_global",
        "glsl global type",
        builder.record(builder.entry("name", string_type(builder)), builder.entry("base", eval_type(builder))),
    )
    define_object(
        builder,
        x,
        "gt_block",
        "glsl uniform block type",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("ref", string_type(builder)),
            builder.entry("fields", builder.list_type(object_type(builder, "gfield"))),
        ),
    )
    define_object(
        builder, x, "gbuiltin_t", "glsl builtin function", builder.record(builder.entry("name", string_type(builder)))
    )
    for vo in ["ginst", "glabel", "gmod", "gfield"]:
        marker_type(builder, x, vo, vo, vo + "_m", builder.aspect_dispatch(lower_use(builder, vo + "_m_id")))
        x.append(builder.implement_interface(builder.use(vo), object_type(builder, vo + "_m")))


def _def_helpers(builder, x):
    _fn_def(builder, x, "h_utf8", builder.list_type(builder.module_builder.types_byte()), string_type(builder))
    _fn_def(builder, x, "h_insts", code_type(builder), insts_t(builder))
    _fn_def(builder, x, "h_code", insts_t(builder), code_type(builder))
    x.append(builder.let("h_append_b", builder.define_function(builder.use("d"), "glsl.h_append")))
    x.append(builder.let("h_append", builder.field(builder.use("h_append_b"), "func")))
    builder.function_signatures["h_append"] = [
        builder.record(builder.entry("out", insts_t(builder)), builder.entry("code", code_type(builder))),
        builder.option_type_none(),
        builder.option_type_none(),
    ]
    _fn_def(
        builder,
        x,
        "h_is_glsl",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("cv", code_value_type(builder))),
        bool_type(builder),
    )
    _fn_def(
        builder,
        x,
        "h_ir",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("ty", eval_type(builder))),
        string_type(builder),
    )
    _fn_def(
        builder,
        x,
        "h_desc",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("ty", eval_type(builder))),
        _desc_t(builder),
    )
    _fn_def(builder, x, "h_type_of", _desc_t(builder), eval_type(builder))
    _fn_def(builder, x, "h_parse_desc", string_type(builder), _desc_t(builder))
    _fn_def(builder, x, "h_split", string_type(builder), builder.list_type(string_type(builder)))
    _fn_def(builder, x, "h_float_lit", builder.types_double(), string_type(builder))
    _fn_def(
        builder,
        x,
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
    _fn_def(
        builder,
        x,
        "h_const_str",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("cv", code_value_type(builder))),
        string_type(builder),
    )
    _fn_def(
        builder,
        x,
        "h_stmt",
        builder.record(
            builder.entry("mod", _gmod_t(builder)),
            builder.entry("out", insts_t(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("expr", string_type(builder)),
        ),
        code_value_type(builder),
    )
    _fn_def(
        builder,
        x,
        "h_arith",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _gmod_t(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("self", eval_type(builder)),
            builder.entry("a", code_value_type(builder)),
            builder.entry("b", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_arith")
    _fn_def(
        builder,
        x,
        "h_ushr",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _gmod_t(builder)),
            builder.entry("self", eval_type(builder)),
            builder.entry("a", code_value_type(builder)),
            builder.entry("b", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_ushr")
    _fn_def(
        builder,
        x,
        "h_logic",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _gmod_t(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("self", eval_type(builder)),
            builder.entry("a", code_value_type(builder)),
            builder.entry("b", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_logic")
    _fn_def(
        builder,
        x,
        "h_cmp",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _gmod_t(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("self", eval_type(builder)),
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
            builder.entry("mod", _gmod_t(builder)),
            builder.entry("op", string_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("a", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_unop")
    _fn_def(
        builder,
        x,
        "h_gval",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("cv", code_value_type(builder))),
        code_value_type(builder),
    )
    _fn_def(
        builder,
        x,
        "h_construct",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("mod", _gmod_t(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("argument", code_value_type(builder)),
        ),
        code_value_type(builder),
    )
    function_fails(builder, "h_construct")
    _fn_def(
        builder,
        x,
        "h_components",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("ty", eval_type(builder))),
        int_type(builder),
    )
    _fn_def(
        builder,
        x,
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
        x,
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
                        _fail_fn(builder),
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
        x,
        "h_insts",
        body(
            builder,
            builder.return_(
                builder.match_of(
                    builder.use("arg"),
                    "c",
                    None,
                    builder.entry("none", insts_new(builder)),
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
        x,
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
        x,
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
        x,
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
        x,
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
                    builder.module_builder.as_(_scalar_t(builder, argument(builder, "kind")), eval_type(builder)),
                ),
            ),
            builder.return_(
                builder.module_builder.as_(
                    _vec_t(builder, argument(builder, "kind"), argument(builder, "n")), eval_type(builder)
                )
            ),
        ),
    )
    function_implementation(
        builder,
        x,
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
        x,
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
        x,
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
        x,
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
        x,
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
        x,
        "h_stmt",
        body(
            builder,
            builder.let("r", _fresh(builder, argument(builder, "mod"))),
            push(
                builder,
                argument(builder, "out"),
                decl_inst(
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
                    _gval_temp(builder, argument(builder, "ty"), builder.use("r")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        x,
        "h_gval",
        body(
            builder,
            builder.let("gt", code_value_value_type(builder, argument(builder, "cv"))),
            builder.return_(
                code_value_of(
                    builder,
                    code_value_code(builder, argument(builder, "cv")),
                    _gval_new(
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
        x,
        "h_components",
        body(
            builder,
            builder.let("d", _desc_of(builder, xx(builder), argument(builder, "ty"))),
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
    def_flow(builder, x, _fn_def)
    function_implementation(
        builder,
        x,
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
