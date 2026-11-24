"""webgl_uniforms.atz: std140 uniform blocks laid out in memory on the llvm target (an `allocation_dependency` block of
u32 cells) and declared in glsl.

`llvm_block {module, name, fields}` lays the block out and yields the lowering wrapper over the block type: in target
code `block.<field> = ...` stores a scalar, vector or matrix field, `block.<field>.<i>` is a component's place,
`block.pointer` the block's address and `block.size` its byte size (for `bufferData`). `glsl_block {module, name,
fields}` declares the same block in a shader (std140)."""

from .. import target_builder
from ..core import values
from ..target_builder import (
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

BLOCK_FUNCTIONS = ["llvm_block", "glsl_block"]


def _staged(builder, expr):
    return unwrap_code_value_method(builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(expr)))


def _function_definition(builder, out, name, arg_type, return_type):
    return target_builder.function_definition(builder, out, TARGET, name, arg_type, return_type)


def _int_code_value(builder, value):
    return _staged(builder, builder.lower(builder.module_builder.as_(value, int_type(builder))))


def _element_type(builder, kind):
    return builder.call_method(
        builder.map_new(
            string_type(builder),
            eval_type(builder),
            builder.entry("float", builder.lower_use("type_f32")),
            builder.entry("uint", builder.lower_use("type_u32")),
            builder.entry("int", builder.lower_use("type_i32")),
            builder.entry("bool", builder.lower_use("type_i32")),
        ),
        "get",
        kind,
    )


def _block_pointer(builder, self_code_value):
    """The block's address: the call of its allocation (the dependency `allocation` names, an empty value, defined in
    the module on first use), with the code of `self_code_value`."""
    return builder.sequence(
        builder.let(
            "__global_value",
            code_value_of(
                builder,
                code_value_code(builder, self_code_value),
                builder.call(builder.eval_builtin("value_empty"), inner_field(builder, "allocation")),
            ),
        ),
        builder.return_(_staged(builder, builder.call(graft(builder, builder.use("__global_value")), builder.tuple()))),
    )


def _place(builder, self_code_value, kind, byte_offset):
    return builder.sequence(
        builder.let("__element_type", _element_type(builder, kind)),
        builder.let("__pointer_type", builder.call(builder.lower_use("llvm_pointer"), builder.use("__element_type"))),
        # The block's address as the field's element pointer: the named conversion, staged over it.
        builder.let("__global_value", _block_pointer(builder, self_code_value)),
        builder.let("__pointer_cast", builder.lower_use("llvm_pointer_cast")),
        builder.let(
            "__pointer_value",
            unwrap_code_value_method(
                builder,
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.stage(
                        target_builder.convert(
                            builder,
                            builder.lower(builder.use("__pointer_cast")),
                            graft(builder, builder.use("__global_value")),
                            builder.lower(builder.use("__pointer_type")),
                        )
                    ),
                ),
            ),
        ),
        # the field's cell: element `byte_offset / 4` after the block's pointer
        builder.let(
            "__index", _int_code_value(builder, builder.module_builder.operator_div(byte_offset, builder.int_of(4)))
        ),
        builder.return_(
            unwrap_code_value_method(
                builder,
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.stage(
                        target_builder.pointer_at(
                            builder,
                            graft(builder, builder.use("__pointer_value")),
                            graft(builder, builder.use("__index")),
                        )
                    ),
                ),
            )
        ),
    )


def module(builder):
    out = []
    out.append(builder.let("llvm", builder.import_local("llvm", "llvm_ir_22.atz")))
    out.append(builder.let("glsl", builder.import_local("glsl", "glsl_es_3_00.atz")))
    out.append(builder.let("values", builder.import_local("values", values.FILE)))
    for type_name in ["f32", "i32", "u32", "void"]:
        out.append(builder.let("type_" + type_name, builder.field(builder.use("llvm"), type_name)))
    out.append(builder.let("llvm_pointer", builder.field(builder.use("llvm"), "host_pointer")))
    out.append(builder.let("llvm_pointer_cast", builder.field(builder.use("llvm"), "pointer_cast")))
    out.append(builder.let("definer", builder.define()))
    out.append(builder.option_type_let())
    target_builder.define_interface(builder, out, "aspect_uniform_field")
    target_builder.define_interface(builder, out, "aspect_uniform_block", builder.entry("name", string_type(builder)))
    target_builder.define_interface(
        builder,
        out,
        "aspect_uniform_vector",
        builder.entry("offset", int_type(builder)),
        builder.entry("kind", string_type(builder)),
        builder.entry("dimension", int_type(builder)),
        builder.entry("matrix", bool_type(builder)),
    )
    target_builder.define_object(
        builder,
        out,
        "uniform_field",
        "std140 field",
        builder.record(
            builder.entry("key", builder.module_builder.types_constkey()),
            builder.entry("type", eval_type(builder)),
            builder.entry("offset", int_type(builder)),
            builder.entry("kind", string_type(builder)),
            builder.entry("dimension", int_type(builder)),
            builder.entry("matrix", bool_type(builder)),
        ),
    )
    target_builder.accessor(builder, out, "uniform_field", "key", builder.module_builder.types_constkey())
    target_builder.accessor(builder, out, "uniform_field", "kind", string_type(builder))
    for field in ["offset", "dimension"]:
        target_builder.accessor(builder, out, "uniform_field", field, int_type(builder))
    target_builder.accessor(builder, out, "uniform_field", "type", eval_type(builder))
    target_builder.accessor(builder, out, "uniform_field", "matrix", bool_type(builder))
    target_builder.marker_type(
        builder,
        out,
        "uniform_field",
        "uniform_field",
        "aspect_uniform_field",
        builder.aspect_dispatch(lower_use(builder, "aspect_uniform_field_id")),
    )
    out.append(builder.implement_interface(builder.use("uniform_field"), object_type(builder, "aspect_uniform_field")))
    target_builder.define_object(
        builder,
        out,
        "type_uniform_block",
        "std140 block in memory",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("allocation", eval_type(builder)),
            builder.entry("size", int_type(builder)),
            builder.entry("fields", builder.list_type(object_type(builder, "uniform_field"))),
        ),
    )
    target_builder.define_object(
        builder,
        out,
        "type_uniform_vector",
        "std140 vector or matrix field",
        builder.record(
            builder.entry("allocation", eval_type(builder)),
            builder.entry("offset", int_type(builder)),
            builder.entry("kind", string_type(builder)),
            builder.entry("dimension", int_type(builder)),
            builder.entry("matrix", bool_type(builder)),
        ),
    )

    pair_type = builder.module_builder.tuple_of(builder.module_builder.types_constkey(), eval_type(builder))
    _function_definition(
        builder,
        out,
        "host_layout",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("fields", builder.list_type(pair_type))),
        builder.record(
            builder.entry("size", int_type(builder)),
            builder.entry("fields", builder.list_type(object_type(builder, "uniform_field"))),
        ),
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
        builder.list_type(code_value_type(builder)),
    )
    function_fails(builder, "host_elements")
    _function_definition(
        builder,
        out,
        "host_align",
        builder.record(builder.entry("value", int_type(builder)), builder.entry("alignment", int_type(builder))),
        int_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_align",
        body(
            builder,
            builder.return_(
                builder.module_builder.operator_mul(
                    builder.module_builder.operator_div(
                        builder.module_builder.operator_add(
                            argument(builder, "value"),
                            builder.module_builder.operator_sub(argument(builder, "alignment"), builder.int_of(1)),
                        ),
                        argument(builder, "alignment"),
                    ),
                    argument(builder, "alignment"),
                )
            ),
        ),
    )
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
            builder.if_only(
                builder.not_(builder.field(builder.use("tuple_parts"), "is_some")),
                fail_error(builder, loc(builder), "uniforms: fields must be a tuple of (key, type) tuples"),
            ),
            # every element's errors are the call's
            target_builder.gather_let(builder, "__element_errors"),
            builder.foreach(
                builder.field(builder.use("tuple_parts"), "value"),
                "element_result",
                builder.match_eresult(
                    builder.use("element_result"),
                    "__result",
                    push(builder, builder.use("elements"), builder.use("__result")),
                    builder.foreach(
                        builder.use("__result"),
                        "__error",
                        builder.push(builder.use("__element_errors"), builder.use("__error")),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.equal(builder.field(builder.use("__element_errors"), "len"), builder.int_of(0))),
                target_builder.fail_errors(builder, builder.use("__element_errors")),
            ),
            builder.return_(builder.use("elements")),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_layout",
        body(
            builder,
            builder.let("fields", builder.list_new(lowered_object_type(builder, "uniform_field"))),
            builder.let("cursor", builder.record(builder.entry("value", builder.int_of(0)))),
            builder.foreach(
                argument(builder, "fields"),
                "pair",
                builder.sequence(
                    builder.let("field_type", builder.module_builder.field(builder.use("pair"), builder.number(1))),
                    builder.let(
                        "description",
                        builder.call(
                            builder.lower(builder.field(builder.use("glsl"), "description")),
                            builder.record(
                                builder.entry("xx", argument(builder, "xx")),
                                builder.entry("type", builder.use("field_type")),
                            ),
                        ),
                    ),
                    builder.let("dimension", builder.field(builder.use("description"), "n")),
                    builder.let(
                        "alignment",
                        builder.if_else(
                            or_bool(
                                builder,
                                builder.field(builder.use("description"), "mat"),
                                builder.module_builder.operator_ge(builder.use("dimension"), number(builder, 3)),
                            ),
                            builder.int_of(16),
                            builder.if_else(
                                builder.equal(builder.use("dimension"), number(builder, 2)),
                                builder.int_of(8),
                                builder.int_of(4),
                            ),
                        ),
                    ),
                    builder.let(
                        "size",
                        builder.if_else(
                            builder.field(builder.use("description"), "mat"),
                            builder.module_builder.operator_mul(builder.use("dimension"), builder.int_of(16)),
                            builder.module_builder.operator_mul(builder.use("dimension"), builder.int_of(4)),
                        ),
                    ),
                    builder.let(
                        "offset",
                        host_call_record(
                            builder,
                            "host_align",
                            builder.entry("value", builder.field(builder.use("cursor"), "value")),
                            builder.entry("alignment", builder.use("alignment")),
                        ),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("cursor"), "value"),
                        builder.module_builder.operator_add(builder.use("offset"), builder.use("size")),
                    ),
                    push(
                        builder,
                        builder.use("fields"),
                        construct(
                            builder,
                            "uniform_field",
                            builder.entry("key", builder.module_builder.field(builder.use("pair"), builder.number(0))),
                            builder.entry("type", builder.use("field_type")),
                            builder.entry("offset", builder.use("offset")),
                            builder.entry("kind", builder.field(builder.use("description"), "kind")),
                            builder.entry("dimension", builder.use("dimension")),
                            builder.entry("matrix", builder.field(builder.use("description"), "mat")),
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
                            "host_align",
                            builder.entry("value", builder.field(builder.use("cursor"), "value")),
                            builder.entry("alignment", builder.int_of(16)),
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
        "type_uniform_block",
        builder.concatenate(builder.string("std140 block "), inner_field(builder, "name")),
        builder.aspect_dispatch(lower_use(builder, "aspect_uniform_block_id"), aspect_id(builder, "field")),
        can_cast_from_self(builder),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_uniform_block"),
                    builder.equal(
                        inner_field(builder, "name"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_uniform_block", "name"),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("type_uniform_block"),
            object_type(builder, "aspect_uniform_block"),
            builder.entry("name", inner_field(builder, "name")),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("type_uniform_block"),
            aspect_interface(builder, "field"),
            builder.entry(
                "field",
                body(
                    builder,
                    builder.if_only(
                        target_builder.key_equals(builder, argument(builder, "key"), "pointer"),
                        return_method(
                            builder, ok_code_value(builder, _block_pointer(builder, argument(builder, "value")))
                        ),
                    ),
                    builder.if_only(
                        target_builder.key_equals(builder, argument(builder, "key"), "size"),
                        return_method(
                            builder, ok_code_value(builder, _int_code_value(builder, inner_field(builder, "size")))
                        ),
                    ),
                    builder.let(
                        "found_field",
                        target_builder.member_find(
                            builder,
                            inner_field(builder, "fields"),
                            lowered_object_type(builder, "uniform_field"),
                            lambda member: builder.call_method(member, "key", builder.tuple()),
                            argument(builder, "key"),
                        ),
                    ),
                    builder.if_only(
                        builder.field(builder.use("found_field"), "is_some"),
                        builder.sequence(
                            builder.let("member", builder.field(builder.use("found_field"), "value", "member")),
                            builder.if_only(
                                and_bool(
                                    builder,
                                    builder.equal(
                                        builder.call_method(builder.use("member"), "dimension", builder.tuple()),
                                        number(builder, 1),
                                    ),
                                    builder.not_(builder.call_method(builder.use("member"), "matrix", builder.tuple())),
                                ),
                                return_method(
                                    builder,
                                    ok_code_value(
                                        builder,
                                        _place(
                                            builder,
                                            argument(builder, "value"),
                                            builder.call_method(builder.use("member"), "kind", builder.tuple()),
                                            builder.call_method(builder.use("member"), "offset", builder.tuple()),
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
                                                    "type_uniform_vector",
                                                    builder.entry("allocation", inner_field(builder, "allocation")),
                                                    builder.entry(
                                                        "offset",
                                                        builder.call_method(
                                                            builder.use("member"),
                                                            "offset",
                                                            builder.tuple(),
                                                        ),
                                                    ),
                                                    builder.entry(
                                                        "kind",
                                                        builder.call_method(
                                                            builder.use("member"),
                                                            "kind",
                                                            builder.tuple(),
                                                        ),
                                                    ),
                                                    builder.entry(
                                                        "dimension",
                                                        builder.call_method(
                                                            builder.use("member"), "dimension", builder.tuple()
                                                        ),
                                                    ),
                                                    builder.entry(
                                                        "matrix",
                                                        builder.call_method(
                                                            builder.use("member"), "matrix", builder.tuple()
                                                        ),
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
                                target_builder.key_string(builder, argument(builder, "key")),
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
        "type_uniform_vector",
        builder.concatenate(
            builder.string("std140 "),
            inner_field(builder, "kind"),
            builder.string(" field at "),
            to_string(builder, inner_field(builder, "offset")),
        ),
        builder.aspect_dispatch(
            lower_use(builder, "aspect_uniform_vector_id"), aspect_id(builder, "field"), aspect_id(builder, "set")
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_uniform_vector"),
                    builder.equal(
                        inner_field(builder, "offset"),
                        aspect_call(
                            builder, xx(builder), argument(builder, "other"), "aspect_uniform_vector", "offset"
                        ),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("type_uniform_vector"),
            object_type(builder, "aspect_uniform_vector"),
            builder.entry("offset", inner_field(builder, "offset")),
            builder.entry("kind", inner_field(builder, "kind")),
            builder.entry("dimension", inner_field(builder, "dimension")),
            builder.entry("matrix", inner_field(builder, "matrix")),
        )
    )
    element_offset = builder.if_else(
        inner_field(builder, "matrix"),
        builder.module_builder.operator_add(
            inner_field(builder, "offset"),
            builder.module_builder.operator_add(
                builder.module_builder.operator_mul(
                    builder.module_builder.operator_div(builder.use("index"), inner_field(builder, "dimension")),
                    builder.int_of(16),
                ),
                builder.module_builder.operator_mul(
                    builder.module_builder.operator_mod(builder.use("index"), inner_field(builder, "dimension")),
                    builder.int_of(4),
                ),
            ),
        ),
        builder.module_builder.operator_add(
            inner_field(builder, "offset"), builder.module_builder.operator_mul(builder.use("index"), builder.int_of(4))
        ),
    )
    count = builder.if_else(
        inner_field(builder, "matrix"),
        builder.module_builder.operator_mul(inner_field(builder, "dimension"), inner_field(builder, "dimension")),
        inner_field(builder, "dimension"),
    )
    out.append(
        builder.implement_interface(
            builder.use("type_uniform_vector"),
            aspect_interface(builder, "field"),
            builder.entry(
                "field",
                body(
                    builder,
                    builder.let(
                        "index",
                        builder.module_builder.labeled(
                            "__component_index",
                            builder.sequence(
                                builder.let(
                                    "component_counter", builder.record(builder.entry("value", builder.int_of(0)))
                                ),
                                builder.module_builder.loop(
                                    builder.sequence(
                                        builder.if_only(
                                            builder.module_builder.operator_ge(
                                                builder.field(builder.use("component_counter"), "value"), count
                                            ),
                                            return_method(
                                                builder,
                                                error_code_value(
                                                    builder,
                                                    loc(builder),
                                                    builder.concatenate(
                                                        builder.string("uniforms: no component "),
                                                        target_builder.key_string(builder, argument(builder, "key")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        builder.if_only(
                                            builder.equal(
                                                target_builder.index_key(
                                                    builder, builder.field(builder.use("component_counter"), "value")
                                                ),
                                                argument(builder, "key"),
                                            ),
                                            builder.module_builder.return_to(
                                                "__component_index",
                                                builder.field(builder.use("component_counter"), "value"),
                                            ),
                                        ),
                                        builder.increment(builder.field(builder.use("component_counter"), "value")),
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
            builder.use("type_uniform_vector"),
            builder.module_builder.eval_aspect_set(),
            builder.entry(
                "set",
                body(
                    builder,
                    builder.let(
                        "elements",
                        unwrap_method(
                            builder,
                            as_eresult(
                                builder,
                                host_call_record(
                                    builder,
                                    "host_elements",
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("cv", argument(builder, "value")),
                                ),
                                builder.list_type(code_value_type(builder)),
                            ),
                            code_value_type(builder),
                        ),
                    ),
                    count_let(builder, "element_count"),
                    count_loop(builder, "element_count", builder.use("elements")),
                    builder.if_only(
                        builder.not_(builder.equal(builder.field(builder.use("element_count"), "value"), count)),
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
                    builder.let("index_counter", builder.record(builder.entry("value", builder.int_of(0)))),
                    # every component is set before any failure leaves: the errors of all of them are the set's
                    target_builder.gather_let(builder, "__set_errors"),
                    builder.foreach(
                        builder.use("elements"),
                        "component",
                        builder.sequence(
                            builder.let("index", builder.field(builder.use("index_counter"), "value")),
                            builder.let(
                                "place",
                                _place(
                                    builder, argument(builder, "target"), inner_field(builder, "kind"), element_offset
                                ),
                            ),
                            builder.let("element_type", _element_type(builder, inner_field(builder, "kind"))),
                            builder.module_builder.labeled(
                                "__set_component",
                                builder.sequence(
                                    push(
                                        builder,
                                        builder.use("out"),
                                        target_builder.unwrap_or(
                                            builder,
                                            interface_call(
                                                builder,
                                                builder.module_builder.eval_aspect_set(),
                                                "set",
                                                aspect_of_type(
                                                    builder,
                                                    xx(builder),
                                                    builder.use("element_type"),
                                                    builder.module_builder.eval_aspect_set(),
                                                ),
                                                builder.record(
                                                    builder.entry("xx", xx(builder)),
                                                    builder.entry("loc", loc(builder)),
                                                    builder.entry("target", builder.use("place")),
                                                    builder.entry("value", builder.use("component")),
                                                ),
                                            ),
                                            target_builder.fail_collect(
                                                builder,
                                                "__set_errors",
                                                builder.module_builder.return_label("__set_component"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            builder.increment(builder.field(builder.use("index_counter"), "value")),
                        ),
                    ),
                    target_builder.fail_gathered(builder, "__set_errors", target_builder.fail_return(builder)),
                    # the tuple's own code first (a literal's parts arrive code-free, their code hoisted into the
                    # literal's), then each component's store
                    builder.let(
                        "codes",
                        builder.list_new(code_type(builder), code_value_code(builder, argument(builder, "value"))),
                    ),
                    builder.foreach(
                        builder.use("out"),
                        "store",
                        push(builder, builder.use("codes"), code_value_code(builder, builder.use("store"))),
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

    out.append(builder.finish(builder.use("definer")))

    top = out
    # The block definitions as host functions over the module objects: `llvm_block` lays the block out, allocates it
    # (`llvm.allocation_dependency` over an array of u32 cells, the size a multiple of 16) and yields the lowering
    # wrapper over `type_uniform_block` (naming the allocation's type), `glsl_block` declares the uniform block in the
    # shader (`glsl.uniform_block_function`, std140).
    top.append(builder.let("definer", builder.define()))
    pair_type = builder.module_builder.tuple_of(builder.module_builder.types_constkey(), eval_type(builder))
    _function_definition(
        builder,
        top,
        "llvm_block",
        builder.record(
            builder.entry("module", builder.field(builder.use("llvm"), "module_type")),
            builder.entry("name", string_type(builder)),
            builder.entry("fields", builder.list_type(pair_type)),
        ),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        top,
        "llvm_block",
        body(
            builder,
            builder.let(
                "layout",
                host_call_record(
                    builder,
                    "host_layout",
                    builder.entry(
                        "xx",
                        builder.call_method(
                            builder.call_method(argument(builder, "module"), "module", builder.tuple()),
                            "xx",
                            builder.tuple(),
                        ),
                    ),
                    builder.entry("fields", argument(builder, "fields")),
                ),
            ),
            builder.let(
                "allocation",
                builder.call(
                    builder.lower(builder.field(builder.use("llvm"), "host_allocation_dependency")),
                    builder.record(
                        builder.entry("name", argument(builder, "name")),
                        builder.entry(
                            "type",
                            builder.call(
                                builder.lower(builder.field(builder.use("llvm"), "host_array")),
                                builder.record(
                                    builder.entry("element", builder.lower_use("type_u32")),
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
                target_builder.lower_wrapper(
                    builder,
                    construct(
                        builder,
                        "type_uniform_block",
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("allocation", target_builder.wrapper_type(builder, builder.use("allocation"))),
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
        "glsl_block",
        builder.record(
            builder.entry("module", builder.field(builder.use("glsl"), "module_type")),
            builder.entry("name", string_type(builder)),
            builder.entry("fields", builder.list_type(pair_type)),
        ),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        top,
        "glsl_block",
        body(
            builder,
            builder.return_(
                builder.call(
                    builder.lower(builder.field(builder.use("glsl"), "uniform_block_function")),
                    builder.record(
                        builder.entry("module", argument(builder, "module")),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("layout", builder.string("std140")),
                        builder.entry("fields", argument(builder, "fields")),
                    ),
                )
            ),
        ),
    )
    top.append(builder.finish(builder.use("definer")))
    top.append(builder.return_(builder.record(*[builder.entry(kind, builder.use(kind)) for kind in BLOCK_FUNCTIONS])))
    return top
