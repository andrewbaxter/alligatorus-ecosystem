"""webgl-uniforms.atz: std140 uniform blocks laid out in memory on the llvm target (an `alloc_dep` block of u32
cells) and declared in glsl.

`llvm_fn {mod, name, fields}` lays the block out and yields the lowering wrapper over the block type: in target code
`ub.<field> = ...` stores a scalar, vector or matrix field, `ub.<field>.<i>` is a component's place, `ub.ptr` the
block's address and `ub.size` its byte size (for `bufferData`). `glsl_fn {mod, name, fields}` declares the same
block in a shader (std140)."""

from .. import target_mb as tm
from ..core import values
from ..target_mb import (
    argument,
    aspect_call,
    and_bool,
    aspect_id,
    aspect_interface,
    interface_call,
    body,
    bool_type,
    can_cast_from_self,
    cast_from_self,
    cast_to_panic,
    code_type,
    const_eval_in,
    count_let,
    count_loop,
    code_value_no_value,
    code_value_of,
    code_value_code,
    code_value_has_value,
    code_value_type,
    error_code_value,
    function_implementation,
    function_fails,
    graft,
    has_aspect,
    host_call_record,
    inner_field,
    int_type,
    loc,
    loc_type,
    aspect_of_type,
    lowered_object_type,
    lower_use,
    construct,
    no_cast_to,
    number,
    ok_code_value,
    or_bool,
    push,
    return_method,
    self_type,
    string_type,
    object_type,
    fail_error,
    to_string,
    as_eresult,
    eval_type,
    unwrap_code_value_method,
    unwrap_method,
    xx,
    xx_type,
)

TARGET = "uniforms"

BLOCK_FUNCTIONS = ["llvm_fn", "glsl_fn"]


def _staged(builder, expr):
    return unwrap_code_value_method(builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(expr)))


def _function_definition(builder, out, name, arg_type, return_type):
    return tm.function_definition(builder, out, TARGET, name, arg_type, return_type)


def _int_code_value(builder, value):
    return _staged(builder, builder.lower(builder.module_builder.as_(value, int_type(builder))))


def _element_type(builder, kind):
    return builder.call_method(
        builder.map_new(
            string_type(builder),
            eval_type(builder),
            builder.entry("float", builder.lower_use("t_f32")),
            builder.entry("uint", builder.lower_use("t_u32")),
            builder.entry("int", builder.lower_use("t_i32")),
            builder.entry("bool", builder.lower_use("t_i32")),
        ),
        "get",
        kind,
    )


def _block_pointer(builder, self_code_value):
    """The block's address: the call of its allocation (the dependency `alloc` names, an empty value, defined in the
    module on first use), with the code of `self_cv`."""
    return builder.sequence(
        builder.let(
            "__gv",
            code_value_of(
                builder,
                code_value_code(builder, self_code_value),
                builder.call(builder.eval_builtin("value_empty"), inner_field(builder, "alloc")),
            ),
        ),
        builder.return_(_staged(builder, builder.call(graft(builder, builder.use("__gv")), builder.tuple()))),
    )


def _place(builder, self_code_value, kind, byte_offset):
    return builder.sequence(
        builder.let("__et", _element_type(builder, kind)),
        builder.let("__pt", builder.call(builder.lower_use("c_ptr"), builder.use("__et"))),
        # The block's address as the field's element pointer: the named conversion, staged over it.
        builder.let("__gv", _block_pointer(builder, self_code_value)),
        builder.let("__pc", builder.lower_use("c_ptr_cast")),
        builder.let(
            "__pv",
            unwrap_code_value_method(
                builder,
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.stage(
                        tm.convert(
                            builder,
                            builder.lower(builder.use("__pc")),
                            graft(builder, builder.use("__gv")),
                            builder.lower(builder.use("__pt")),
                        )
                    ),
                ),
            ),
        ),
        # the field's cell: element `byte_offset / 4` after the block's pointer
        builder.let(
            "__ix", _int_code_value(builder, builder.module_builder.operator_div(byte_offset, builder.int_of(4)))
        ),
        builder.return_(
            unwrap_code_value_method(
                builder,
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.stage(
                        tm.pointer_at(builder, graft(builder, builder.use("__pv")), graft(builder, builder.use("__ix")))
                    ),
                ),
            )
        ),
    )


def module(builder):
    out = []
    out.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    out.append(builder.let("glsl", builder.import_local("glsl", "glsl-es-3.00.atz")))
    out.append(builder.let("values", builder.import_local("values", values.FILE)))
    for type_name in ["f32", "i32", "u32", "void"]:
        out.append(builder.let("t_" + type_name, builder.field(builder.use("llvm"), type_name)))
    out.append(builder.let("c_ptr", builder.field(builder.use("llvm"), "h_ptr")))
    out.append(builder.let("c_ptr_cast", builder.field(builder.use("llvm"), "ptr_cast")))
    out.append(builder.let("d", builder.define()))
    out.append(builder.option_type_let())
    tm.define_interface(builder, out, "ufield_m")
    tm.define_interface(builder, out, "ublock_m", builder.entry("name", string_type(builder)))
    tm.define_interface(
        builder,
        out,
        "uvec_m",
        builder.entry("offset", int_type(builder)),
        builder.entry("kind", string_type(builder)),
        builder.entry("n", int_type(builder)),
        builder.entry("mat", bool_type(builder)),
    )
    tm.define_object(
        builder,
        out,
        "ufield",
        "std140 field",
        builder.record(
            builder.entry("key", builder.module_builder.types_constkey()),
            builder.entry("ty", eval_type(builder)),
            builder.entry("offset", int_type(builder)),
            builder.entry("kind", string_type(builder)),
            builder.entry("n", int_type(builder)),
            builder.entry("mat", bool_type(builder)),
        ),
    )
    tm.accessor(builder, out, "ufield", "key", builder.module_builder.types_constkey())
    tm.accessor(builder, out, "ufield", "kind", string_type(builder))
    for field in ["offset", "n"]:
        tm.accessor(builder, out, "ufield", field, int_type(builder))
    tm.accessor(builder, out, "ufield", "ty", eval_type(builder))
    tm.accessor(builder, out, "ufield", "mat", bool_type(builder))
    tm.marker_type(
        builder, out, "ufield", "ufield", "ufield_m", builder.aspect_dispatch(lower_use(builder, "ufield_m_id"))
    )
    out.append(builder.implement_interface(builder.use("ufield"), object_type(builder, "ufield_m")))
    tm.define_object(
        builder,
        out,
        "ut_block",
        "std140 block in memory",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("alloc", eval_type(builder)),
            builder.entry("size", int_type(builder)),
            builder.entry("fields", builder.list_type(object_type(builder, "ufield"))),
        ),
    )
    tm.define_object(
        builder,
        out,
        "ut_vec",
        "std140 vector or matrix field",
        builder.record(
            builder.entry("alloc", eval_type(builder)),
            builder.entry("offset", int_type(builder)),
            builder.entry("kind", string_type(builder)),
            builder.entry("n", int_type(builder)),
            builder.entry("mat", bool_type(builder)),
        ),
    )

    pair_type = builder.module_builder.tuple_of(builder.module_builder.types_constkey(), eval_type(builder))
    _function_definition(
        builder,
        out,
        "h_layout",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("fields", builder.list_type(pair_type))),
        builder.record(
            builder.entry("size", int_type(builder)),
            builder.entry("fields", builder.list_type(object_type(builder, "ufield"))),
        ),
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
        builder.list_type(code_value_type(builder)),
    )
    function_fails(builder, "h_elements")
    _function_definition(
        builder,
        out,
        "h_align",
        builder.record(builder.entry("v", int_type(builder)), builder.entry("a", int_type(builder))),
        int_type(builder),
    )
    function_implementation(
        builder,
        out,
        "h_align",
        body(
            builder,
            builder.return_(
                builder.module_builder.operator_mul(
                    builder.module_builder.operator_div(
                        builder.module_builder.operator_add(
                            argument(builder, "v"),
                            builder.module_builder.operator_sub(argument(builder, "a"), builder.int_of(1)),
                        ),
                        argument(builder, "a"),
                    ),
                    argument(builder, "a"),
                )
            ),
        ),
    )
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
            builder.if_only(
                builder.not_(builder.field(builder.use("tk"), "is_some")),
                fail_error(builder, loc(builder), "uniforms: fields must be a tuple of (key, type) tuples"),
            ),
            # every element's errors are the call's
            tm.gather_let(builder, "__hec"),
            builder.foreach(
                builder.field(builder.use("tk"), "value"),
                "er",
                builder.match_eresult(
                    builder.use("er"),
                    "__r",
                    push(builder, builder.use("els"), builder.use("__r")),
                    builder.foreach(
                        builder.use("__r"), "__ce", builder.push(builder.use("__hec"), builder.use("__ce"))
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.equal(builder.field(builder.use("__hec"), "len"), builder.int_of(0))),
                tm.fail_errors(builder, builder.use("__hec")),
            ),
            builder.return_(builder.use("els")),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_layout",
        body(
            builder,
            builder.let("fields", builder.list_new(lowered_object_type(builder, "ufield"))),
            builder.let("cur", builder.record(builder.entry("v", builder.int_of(0)))),
            builder.foreach(
                argument(builder, "fields"),
                "pr",
                builder.sequence(
                    builder.let("fty", builder.module_builder.field(builder.use("pr"), builder.number(1))),
                    builder.let(
                        "d",
                        builder.call(
                            builder.lower(builder.field(builder.use("glsl"), "desc")),
                            builder.record(
                                builder.entry("xx", argument(builder, "xx")), builder.entry("ty", builder.use("fty"))
                            ),
                        ),
                    ),
                    builder.let("n", builder.field(builder.use("d"), "n")),
                    builder.let(
                        "align",
                        builder.if_else(
                            or_bool(
                                builder,
                                builder.field(builder.use("d"), "mat"),
                                builder.module_builder.operator_ge(builder.use("n"), number(builder, 3)),
                            ),
                            builder.int_of(16),
                            builder.if_else(
                                builder.equal(builder.use("n"), number(builder, 2)),
                                builder.int_of(8),
                                builder.int_of(4),
                            ),
                        ),
                    ),
                    builder.let(
                        "size",
                        builder.if_else(
                            builder.field(builder.use("d"), "mat"),
                            builder.module_builder.operator_mul(builder.use("n"), builder.int_of(16)),
                            builder.module_builder.operator_mul(builder.use("n"), builder.int_of(4)),
                        ),
                    ),
                    builder.let(
                        "offset",
                        host_call_record(
                            builder,
                            "h_align",
                            builder.entry("v", builder.field(builder.use("cur"), "v")),
                            builder.entry("a", builder.use("align")),
                        ),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("cur"), "v"),
                        builder.module_builder.operator_add(builder.use("offset"), builder.use("size")),
                    ),
                    push(
                        builder,
                        builder.use("fields"),
                        construct(
                            builder,
                            "ufield",
                            builder.entry("key", builder.module_builder.field(builder.use("pr"), builder.number(0))),
                            builder.entry("ty", builder.use("fty")),
                            builder.entry("offset", builder.use("offset")),
                            builder.entry("kind", builder.field(builder.use("d"), "kind")),
                            builder.entry("n", builder.use("n")),
                            builder.entry("mat", builder.field(builder.use("d"), "mat")),
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.record(
                    builder.entry(
                        "size",
                        host_call_record(
                            builder,
                            "h_align",
                            builder.entry("v", builder.field(builder.use("cur"), "v")),
                            builder.entry("a", builder.int_of(16)),
                        ),
                    ),
                    builder.entry("fields", builder.use("fields")),
                )
            ),
        ),
    )

    self_type(
        builder,
        out,
        "ut_block",
        builder.concatenate(builder.string("std140 block "), inner_field(builder, "name")),
        builder.aspect_dispatch(lower_use(builder, "ublock_m_id"), aspect_id(builder, "field")),
        can_cast_from_self(builder),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "ublock_m"),
                    builder.equal(
                        inner_field(builder, "name"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "ublock_m", "name"),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("ut_block"),
            object_type(builder, "ublock_m"),
            builder.entry("name", inner_field(builder, "name")),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("ut_block"),
            aspect_interface(builder, "field"),
            builder.entry(
                "field",
                body(
                    builder,
                    builder.if_only(
                        tm.key_equals(builder, argument(builder, "key"), "ptr"),
                        return_method(
                            builder, ok_code_value(builder, _block_pointer(builder, argument(builder, "value")))
                        ),
                    ),
                    builder.if_only(
                        tm.key_equals(builder, argument(builder, "key"), "size"),
                        return_method(
                            builder, ok_code_value(builder, _int_code_value(builder, inner_field(builder, "size")))
                        ),
                    ),
                    builder.let(
                        "ff",
                        tm.member_find(
                            builder,
                            inner_field(builder, "fields"),
                            lowered_object_type(builder, "ufield"),
                            lambda member: builder.call_method(member, "key", builder.tuple()),
                            argument(builder, "key"),
                        ),
                    ),
                    builder.if_only(
                        builder.field(builder.use("ff"), "is_some"),
                        builder.sequence(
                            builder.let("f", builder.field(builder.use("ff"), "value", "m")),
                            builder.if_only(
                                and_bool(
                                    builder,
                                    builder.equal(
                                        builder.call_method(builder.use("f"), "n", builder.tuple()), number(builder, 1)
                                    ),
                                    builder.not_(builder.call_method(builder.use("f"), "mat", builder.tuple())),
                                ),
                                return_method(
                                    builder,
                                    ok_code_value(
                                        builder,
                                        _place(
                                            builder,
                                            argument(builder, "value"),
                                            builder.call_method(builder.use("f"), "kind", builder.tuple()),
                                            builder.call_method(builder.use("f"), "offset", builder.tuple()),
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
                                        code_value_code(builder, argument(builder, "value")),
                                        builder.call(
                                            builder.eval_builtin("value_empty"),
                                            builder.module_builder.as_(
                                                construct(
                                                    builder,
                                                    "ut_vec",
                                                    builder.entry("alloc", inner_field(builder, "alloc")),
                                                    builder.entry(
                                                        "offset",
                                                        builder.call_method(
                                                            builder.use("f"),
                                                            "offset",
                                                            builder.tuple(),
                                                        ),
                                                    ),
                                                    builder.entry(
                                                        "kind",
                                                        builder.call_method(
                                                            builder.use("f"),
                                                            "kind",
                                                            builder.tuple(),
                                                        ),
                                                    ),
                                                    builder.entry(
                                                        "n",
                                                        builder.call_method(builder.use("f"), "n", builder.tuple()),
                                                    ),
                                                    builder.entry(
                                                        "mat",
                                                        builder.call_method(builder.use("f"), "mat", builder.tuple()),
                                                    ),
                                                ),
                                                eval_type(builder),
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
                                builder.string("uniforms: block "),
                                inner_field(builder, "name"),
                                builder.string(" has no field "),
                                tm.key_string(builder, argument(builder, "key")),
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
        "ut_vec",
        builder.concatenate(
            builder.string("std140 "),
            inner_field(builder, "kind"),
            builder.string(" field at "),
            to_string(builder, inner_field(builder, "offset")),
        ),
        builder.aspect_dispatch(
            lower_use(builder, "uvec_m_id"), aspect_id(builder, "field"), aspect_id(builder, "set")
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), "uvec_m"),
                    builder.equal(
                        inner_field(builder, "offset"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "uvec_m", "offset"),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("ut_vec"),
            object_type(builder, "uvec_m"),
            builder.entry("offset", inner_field(builder, "offset")),
            builder.entry("kind", inner_field(builder, "kind")),
            builder.entry("n", inner_field(builder, "n")),
            builder.entry("mat", inner_field(builder, "mat")),
        )
    )
    element_offset = builder.if_else(
        inner_field(builder, "mat"),
        builder.module_builder.operator_add(
            inner_field(builder, "offset"),
            builder.module_builder.operator_add(
                builder.module_builder.operator_mul(
                    builder.module_builder.operator_div(builder.use("idx"), inner_field(builder, "n")),
                    builder.int_of(16),
                ),
                builder.module_builder.operator_mul(
                    builder.module_builder.operator_mod(builder.use("idx"), inner_field(builder, "n")),
                    builder.int_of(4),
                ),
            ),
        ),
        builder.module_builder.operator_add(
            inner_field(builder, "offset"), builder.module_builder.operator_mul(builder.use("idx"), builder.int_of(4))
        ),
    )
    count = builder.if_else(
        inner_field(builder, "mat"),
        builder.module_builder.operator_mul(inner_field(builder, "n"), inner_field(builder, "n")),
        inner_field(builder, "n"),
    )
    out.append(
        builder.implement_interface(
            builder.use("ut_vec"),
            aspect_interface(builder, "field"),
            builder.entry(
                "field",
                body(
                    builder,
                    builder.let(
                        "idx",
                        builder.module_builder.labeled(
                            "__ci",
                            builder.sequence(
                                builder.let("ci", builder.record(builder.entry("v", builder.int_of(0)))),
                                builder.module_builder.loop(
                                    builder.sequence(
                                        builder.if_only(
                                            builder.module_builder.operator_ge(
                                                builder.field(builder.use("ci"), "v"), count
                                            ),
                                            return_method(
                                                builder,
                                                error_code_value(
                                                    builder,
                                                    loc(builder),
                                                    builder.concatenate(
                                                        builder.string("uniforms: no component "),
                                                        tm.key_string(builder, argument(builder, "key")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        builder.if_only(
                                            builder.equal(
                                                tm.index_key(builder, builder.field(builder.use("ci"), "v")),
                                                argument(builder, "key"),
                                            ),
                                            builder.module_builder.return_to(
                                                "__ci", builder.field(builder.use("ci"), "v")
                                            ),
                                        ),
                                        builder.increment(builder.field(builder.use("ci"), "v")),
                                    )
                                ),
                            ),
                        ),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            _place(builder, argument(builder, "value"), inner_field(builder, "kind"), element_offset),
                        )
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("ut_vec"),
            builder.module_builder.eval_aspect_set(),
            builder.entry(
                "set",
                body(
                    builder,
                    builder.let(
                        "elems",
                        unwrap_method(
                            builder,
                            as_eresult(
                                builder,
                                host_call_record(
                                    builder,
                                    "h_elements",
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("cv", argument(builder, "value")),
                                ),
                                builder.list_type(code_value_type(builder)),
                            ),
                            code_value_type(builder),
                        ),
                    ),
                    count_let(builder, "ne"),
                    count_loop(builder, "ne", builder.use("elems")),
                    builder.if_only(
                        builder.not_(builder.equal(builder.field(builder.use("ne"), "v"), count)),
                        return_method(
                            builder,
                            error_code_value(
                                builder,
                                loc(builder),
                                builder.concatenate(
                                    builder.string("uniforms: field takes a tuple of "),
                                    to_string(builder, count),
                                    builder.string(" components"),
                                ),
                            ),
                        ),
                    ),
                    builder.let("out", builder.list_new(code_value_type(builder))),
                    builder.let("idxc", builder.record(builder.entry("v", builder.int_of(0)))),
                    # every component is set before any failure leaves: the errors of all of them are the set's
                    tm.gather_let(builder, "__usc"),
                    builder.foreach(
                        builder.use("elems"),
                        "ec",
                        builder.sequence(
                            builder.let("idx", builder.field(builder.use("idxc"), "v")),
                            builder.let(
                                "pl",
                                _place(
                                    builder, argument(builder, "target"), inner_field(builder, "kind"), element_offset
                                ),
                            ),
                            builder.let("et", _element_type(builder, inner_field(builder, "kind"))),
                            builder.module_builder.labeled(
                                "__usl",
                                builder.sequence(
                                    push(
                                        builder,
                                        builder.use("out"),
                                        tm.unwrap_or(
                                            builder,
                                            interface_call(
                                                builder,
                                                builder.module_builder.eval_aspect_set(),
                                                "set",
                                                aspect_of_type(
                                                    builder,
                                                    xx(builder),
                                                    builder.use("et"),
                                                    builder.module_builder.eval_aspect_set(),
                                                ),
                                                builder.record(
                                                    builder.entry("xx", xx(builder)),
                                                    builder.entry("loc", loc(builder)),
                                                    builder.entry("target", builder.use("pl")),
                                                    builder.entry("value", builder.use("ec")),
                                                ),
                                            ),
                                            tm.fail_collect(
                                                builder, "__usc", builder.module_builder.return_label("__usl")
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            builder.increment(builder.field(builder.use("idxc"), "v")),
                        ),
                    ),
                    tm.fail_gathered(builder, "__usc", tm.fail_return(builder)),
                    # the tuple's own code first (a literal's parts arrive code-free, their code hoisted into the
                    # literal's), then each component's store
                    builder.let(
                        "codes",
                        builder.list_new(code_type(builder), code_value_code(builder, argument(builder, "value"))),
                    ),
                    builder.foreach(
                        builder.use("out"),
                        "c",
                        push(builder, builder.use("codes"), code_value_code(builder, builder.use("c"))),
                    ),
                    builder.return_(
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
                                            builder.entry("entries", builder.use("codes")),
                                        ),
                                    ),
                                    code_value_type(builder),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )

    out.append(builder.finish(builder.use("d")))

    top = out
    # The block definitions as host functions over the module objects: `llvm_fn` lays the block out, allocates it
    # (`llvm.alloc_dep` over an array of u32 cells, the size a multiple of 16) and yields the lowering wrapper over
    # `ut_block` (naming the allocation's type), `glsl_fn` declares the uniform block in the shader
    # (`glsl.uniform_block_fn`, std140).
    top.append(builder.let("d", builder.define()))
    pair_type = builder.module_builder.tuple_of(builder.module_builder.types_constkey(), eval_type(builder))
    _function_definition(
        builder,
        top,
        "llvm_fn",
        builder.record(
            builder.entry("mod", builder.field(builder.use("llvm"), "mod_t")),
            builder.entry("name", string_type(builder)),
            builder.entry("fields", builder.list_type(pair_type)),
        ),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        top,
        "llvm_fn",
        body(
            builder,
            builder.let(
                "layout",
                host_call_record(
                    builder,
                    "h_layout",
                    builder.entry(
                        "xx",
                        builder.call_method(
                            builder.call_method(argument(builder, "mod"), "m", builder.tuple()), "xx", builder.tuple()
                        ),
                    ),
                    builder.entry("fields", argument(builder, "fields")),
                ),
            ),
            builder.let(
                "alloc",
                builder.call(
                    builder.lower(builder.field(builder.use("llvm"), "h_alloc_dep")),
                    builder.record(
                        builder.entry("name", argument(builder, "name")),
                        builder.entry(
                            "ty",
                            builder.call(
                                builder.lower(builder.field(builder.use("llvm"), "h_array")),
                                builder.record(
                                    builder.entry("elem", builder.lower_use("t_u32")),
                                    builder.entry(
                                        "count",
                                        builder.module_builder.operator_div(
                                            builder.field(builder.use("layout"), "size"), builder.int_of(4)
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(
                tm.lower_wrapper(
                    builder,
                    construct(
                        builder,
                        "ut_block",
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("alloc", tm.wrapper_type(builder, builder.use("alloc"))),
                        builder.entry("size", builder.field(builder.use("layout"), "size")),
                        builder.entry("fields", builder.field(builder.use("layout"), "fields")),
                    ),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        top,
        "glsl_fn",
        builder.record(
            builder.entry("mod", builder.field(builder.use("glsl"), "mod_t")),
            builder.entry("name", string_type(builder)),
            builder.entry("fields", builder.list_type(pair_type)),
        ),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        top,
        "glsl_fn",
        body(
            builder,
            builder.return_(
                builder.call(
                    builder.lower(builder.field(builder.use("glsl"), "uniform_block_fn")),
                    builder.record(
                        builder.entry("mod", argument(builder, "mod")),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("layout", builder.string("std140")),
                        builder.entry("fields", argument(builder, "fields")),
                    ),
                )
            ),
        ),
    )
    top.append(builder.finish(builder.use("d")))
    top.append(builder.return_(builder.record(*[builder.entry(kind, builder.use(kind)) for kind in BLOCK_FUNCTIONS])))
    return top
