"""java.atz, part three: the declared types. A function dependency (`func_declare`/`func_impl`) is a static method
(a `fn` unit); a static (`static_fn`, `static_field`) names a JDK member; a record (`record`, `record_declare` /
`record_impl`) is a final class with a named public field per key, a canonical constructor and `equals`/`hashCode`/
`toString` bootstrapped by `ObjectMethods`; an exception (`exception_declare`/`exception_impl`) the same extending
`java/lang/Exception`; a tagged union (`tagged_declare`/`tagged_impl`, options too) an abstract class with a final
subclass per variant holding `value`, its constructors `variant{ty, key}`; an interface (`object{name}` then
`members{object, methods, fields}`) a JVM interface, `method_ref{object, name}` its method called with the receiver
first, `o.m(args)` a bound method; an implementation (`impl{name, object, inner, methods}`) a final class implementing
the interface over an `inner` field, each method an instance method, made by `impl_new{ty}`; `host_class{name}` /
`host_interface{name}` a JDK type whose members `members` declares (`o.f` an instance field place), `host_new{cls,
params}` its constructor. Every declared class is a unit built when its members are given; a body using the type
records the unit among its needs."""

import functools

from .. import target_builder
from ..source_builder import entry
from ..target_builder import (
    argument,
    aspect_call,
    lowered_object_type,
    accessor,
    and_bool,
    aspect_id,
    aspect_interface,
    body,
    cast_to_panic,
    cast_value,
    code_none,
    count_let,
    code_value_code,
    code_value_type,
    code_value_value_type,
    code_value_value,
    define_object,
    bool_false,
    error_code_value,
    has_aspect,
    inner_field,
    is_equal,
    loc,
    aspect_lookup,
    lower_use,
    construct,
    no_cast_to,
    ok_code_value,
    operator_id,
    or_bool,
    outer,
    reinterpret,
    return_method,
    self_type,
    source_type,
    string_type,
    object_type,
    eval_type,
    type_description,
    type_can_cast_from,
    xx,
)
from .assembler_tables import ACCESS, HANDLE_KINDS
from .java_core import (
    push_opcode,
    DEPENDENCY,
    ERROR,
    OBJECT,
    OBJECT_METHODS,
    OBJECT_METHODS_DESCRIPTOR,
    SORT_REFERENCE,
    append_code,
    class_of,
    code_of,
    constructor_descriptor,
    constructor_instructions,
    java_code_value,
    default_constructor,
    descriptor_of,
    empty_needs,
    ensure_local,
    fresh_local,
    host_call,
    instructions_new,
    is_throwable,
    load,
    method_descriptor_of,
    store_into,
    unit_of,
    use_unit_option,
    java_class_record,
    pool_constant,
    java_method_record,
    java_value_of,
    java_value,
    current_module,
)
from .java_types import (
    _binary_operator,
    _java_type,
    java_bool_type,
    empty_callable,
    stand_in_dispatch,
    java_string_type,
)

PUBLIC = ACCESS["public"]


def member_type(builder):
    """A member of a declared class: its key, name and type (the module constant `type_java_member`)."""
    return builder.module_builder.constant(
        "type_java_member",
        lambda: builder.record(
            entry("key", builder.module_builder.types_constkey()),
            entry("name", string_type(builder)),
            entry("type", eval_type(builder)),
        ),
    )


def members_type(builder):
    return builder.list_type(member_type(builder))


def named_hint(builder, key, member_lists):
    """The tail of a "no member" error: when `key` is a string key, the qualified keys of the members of
    `member_lists` (lists of records with `name` and `key`) named by it ("; the members named X are keyed a, b"),
    empty when none."""
    return builder.module_builder.labeled(
        "__named_hint",
        builder.sequence(
            builder.match_of(
                builder.call(builder.eval_builtin("constkey_str"), key),
                "__name_key",
                None,
                entry(
                    "some",
                    builder.sequence(
                        builder.let("__name_keys", builder.list_new(builder.module_builder.types_constkey())),
                        *[
                            builder.foreach(
                                members,
                                "__member",
                                builder.if_only(
                                    builder.equal(
                                        builder.field(builder.use("__member"), "name"), builder.use("__name_key")
                                    ),
                                    target_builder.push(
                                        builder,
                                        builder.use("__name_keys"),
                                        builder.field(builder.use("__member"), "key"),
                                    ),
                                ),
                            )
                            for members in member_lists
                        ],
                        builder.if_only(
                            builder.module_builder.operator_gt(
                                builder.field(builder.use("__name_keys"), "len"), builder.int_of(0)
                            ),
                            builder.module_builder.return_to(
                                "__named_hint",
                                builder.concatenate(
                                    builder.string("; the members named "),
                                    builder.use("__name_key"),
                                    builder.string(" are keyed "),
                                    target_builder.keys_joined(builder, builder.use("__name_keys"), ", "),
                                ),
                            ),
                        ),
                    ),
                ),
                entry("none", builder.sequence()),
            ),
            builder.module_builder.return_to(
                "__named_hint", builder.module_builder.as_(builder.string(""), string_type(builder))
            ),
        ),
    )


def variant_entry_type(builder):
    return builder.record(entry("key", builder.module_builder.types_constkey()), entry("type", eval_type(builder)))


def variant_entries_type(builder):
    return builder.list_type(variant_entry_type(builder))


def _use_unit(builder, module, unit_option, what):
    """The module records the declared type's unit (its class); a type without one yet (declared, not given its
    members) is the error."""
    return builder.match_of(
        unit_option,
        "__unit",
        None,
        entry(
            "some",
            builder.sequence(builder.let("__used", builder.call_method(module, "use_unit", builder.use("__unit")))),
        ),
        entry(
            "none",
            return_method(
                builder,
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("java: "), what, builder.string(" is used before its members are given")
                    ),
                ),
            ),
        ),
    )


# --- function dependencies and statics ---


def function_dependency_fields(builder):
    return [
        ("id", target_builder.unique_type(builder)),
        ("name", string_type(builder)),
        ("parameters", builder.list_type(string_type(builder))),
        ("type", eval_type(builder)),
        ("cell", object_type(builder, "java_dependency_cell")),
    ]


def function_dependency_type(builder, statements, shorthands):
    """`vfdep{id, name, params, ty, cell}`: a function dependency (`tm.fdep_type`); its value is its class's symbol."""
    target_builder.function_dependency_type(
        builder,
        statements,
        "java_function_dependency",
        "java",
        "java_function_dependency_interface",
        "java_dependency_cell",
        function_dependency_fields(builder),
        stand_in_dispatch(builder, "java_function_dependency_interface", inner_field(builder, "type")),
        DEPENDENCY,
        lambda type_, symbol: java_value(builder, type_, shorthands.operand("symbol", name=symbol)),
        "$",
    )


def static_type(builder, statements, shorthands):
    """`java_static{owner, name, ty, is_field, is_interface}`: a JDK static method (its type `ty` a fn type) or static
    field (a place of type `ty`), standing in for `ty`; `is_interface`: the method is declared on an interface (its
    `invokestatic` and method handle refer to it through an `InterfaceMethodref`)."""
    fields = [
        ("owner", string_type(builder)),
        ("name", string_type(builder)),
        ("type", eval_type(builder)),
        ("is_field", target_builder.bool_type(builder)),
        ("is_interface", target_builder.bool_type(builder)),
    ]
    unit = entry("unit", builder.call(builder.module_builder.types_option(), object_type(builder, "java_unit")))
    define_object(
        builder,
        statements,
        "java_static",
        "java static",
        builder.record(*[entry(field_name, field_type) for field_name, field_type in fields], unit),
    )
    statements.append(
        builder.implement_interface(
            builder.use("java_static"),
            object_type(builder, "aspect_static"),
            *[entry(field_name, inner_field(builder, field_name)) for field_name, _ in fields],
        )
    )
    self_type(
        builder,
        statements,
        "java_static",
        builder.concatenate(
            builder.string("java static "),
            inner_field(builder, "owner"),
            builder.string("."),
            inner_field(builder, "name"),
        ),
        stand_in_dispatch(builder, "aspect_static", inner_field(builder, "type")),
        target_builder.can_cast_from_self(builder),
        target_builder.cast_from_self(builder),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                    type_can_cast_from(
                        builder, xx(builder), loc(builder), argument(builder, "dest_type"), inner_field(builder, "type")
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
            use_unit_option(builder, current_module(builder), inner_field(builder, "unit")),
            builder.return_(
                cast_value(
                    builder,
                    xx(builder),
                    loc(builder),
                    argument(builder, "dest_type"),
                    builder.if_else(
                        inner_field(builder, "is_field"),
                        java_code_value(
                            builder,
                            code_value_code(builder, argument(builder, "cv")),
                            inner_field(builder, "type"),
                            shorthands.operand(
                                "static_field",
                                owner=inner_field(builder, "owner"),
                                name=inner_field(builder, "name"),
                                descriptor=descriptor_of(builder, xx(builder), inner_field(builder, "type")),
                            ),
                            False,
                            True,
                        ),
                        java_code_value(
                            builder,
                            code_value_code(builder, argument(builder, "cv")),
                            inner_field(builder, "type"),
                            shorthands.operand(
                                "static_method",
                                owner=inner_field(builder, "owner"),
                                name=inner_field(builder, "name"),
                                interface=inner_field(builder, "is_interface"),
                            ),
                        ),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_static"),
                    and_bool(
                        builder,
                        builder.equal(
                            inner_field(builder, "owner"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_static", "owner"),
                        ),
                        builder.equal(
                            inner_field(builder, "name"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_static", "name"),
                        ),
                    ),
                )
            ),
        ),
    )


# --- records ---


def record_type(builder, statements, shorthands):
    """`type_record{id, symbol, named, impl, keys, elements, names, super_name, ctor, unit}`: a record class (an
    exception class when `super_name` is `java/lang/Exception`); a record with exactly its keys converts to it field by
    field (a new object through the canonical constructor), `r.k` reads the named field (a place), `==`/`!=` are
    `equals`."""
    keys = inner_field(builder, "keys")
    elements = inner_field(builder, "elements")
    names = inner_field(builder, "names")
    _java_type(
        builder,
        statements,
        shorthands,
        "type_record",
        builder.match_of(
            inner_field(builder, "named"),
            "__name",
            None,
            entry("some", builder.use("__name")),
            entry("none", builder.concatenate(builder.string("java.record "), inner_field(builder, "symbol"))),
        ),
        "aspect_record",
        SORT_REFERENCE,
        builder.concatenate(builder.string("L"), inner_field(builder, "symbol"), builder.string(";")),
        [
            aspect_id(builder, "field"),
            aspect_id(builder, "record"),
            operator_id(builder, "eq"),
            operator_id(builder, "ne"),
        ],
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                return_method(builder, builder.not_(bool_false(builder))),
            ),
            builder.let(
                "record_aspect",
                aspect_lookup(builder, xx(builder), source_type(builder), aspect_interface(builder, "record")),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("record_aspect"), "is_some")),
                return_method(builder, bool_false(builder)),
            ),
            count_let(builder, "record_counter"),
            builder.foreach(
                target_builder.interface_call_no_argument(
                    builder,
                    aspect_interface(builder, "record"),
                    "field_types",
                    builder.field(builder.use("record_aspect"), "value"),
                ),
                "member_entry",
                builder.sequence(
                    builder.increment(builder.field(builder.use("record_counter"), "value")),
                    builder.let(
                        "member_type",
                        target_builder.member_type(
                            builder, keys, elements, builder.field(builder.use("member_entry"), "key")
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("member_type"), "is_some")),
                        return_method(builder, bool_false(builder)),
                    ),
                    builder.if_only(
                        builder.not_(
                            type_can_cast_from(
                                builder,
                                xx(builder),
                                loc(builder),
                                builder.field(builder.use("member_type"), "value"),
                                builder.field(builder.use("member_entry"), "value"),
                            )
                        ),
                        return_method(builder, bool_false(builder)),
                    ),
                ),
            ),
            count_let(builder, "key_counter"),
            target_builder.count_loop(builder, "key_counter", keys),
            builder.return_(
                builder.equal(
                    builder.field(builder.use("record_counter"), "value"),
                    builder.field(builder.use("key_counter"), "value"),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.let("module", current_module(builder)),
            _use_unit(
                builder, builder.use("module"), inner_field(builder, "unit"), type_description(builder, outer(builder))
            ),
            builder.let("record_parts", target_builder.composite_parts(builder, argument(builder, "cv"), "record")),
            builder.let("out", instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
            builder.let("field_values", builder.list_new(code_value_type(builder))),
            *target_builder.parts_each(
                builder,
                target_builder.fail_return(builder),
                "record_fail",
                lambda part: target_builder.zip_lists(
                    builder,
                    keys,
                    elements,
                    "field_key",
                    "field_type",
                    eval_type(builder),
                    part.block(
                        builder.let(
                            "field_value",
                            target_builder.unwrap_or(
                                builder,
                                cast_value(
                                    builder,
                                    xx(builder),
                                    loc(builder),
                                    builder.use("field_type"),
                                    target_builder.unwrap_or(
                                        builder,
                                        builder.call_method(
                                            builder.use("record_parts"), "get", builder.use("field_key")
                                        ),
                                        part.fail,
                                    ),
                                ),
                                part.fail,
                            ),
                        ),
                        append_code(builder, builder.use("out"), code_value_code(builder, builder.use("field_value"))),
                        target_builder.push(builder, builder.use("field_values"), builder.use("field_value")),
                    ),
                ),
            ),
            builder.let("__result_local", fresh_local(builder, builder.use("module"), outer(builder))),
            target_builder.push(
                builder, builder.use("out"), shorthands.type_instruction("new", inner_field(builder, "symbol"))
            ),
            push_opcode(builder, shorthands, builder.use("out"), "dup"),
            builder.foreach(
                builder.use("field_values"),
                "field_value",
                load(builder, builder.use("out"), builder.use("field_value")),
            ),
            target_builder.push(
                builder,
                builder.use("out"),
                shorthands.invoke(
                    "invokespecial",
                    inner_field(builder, "symbol"),
                    builder.string("<init>"),
                    inner_field(builder, "constructor_descriptor"),
                ),
            ),
            target_builder.push(builder, builder.use("out"), shorthands.local("astore", builder.use("__result_local"))),
            builder.return_(
                ok_code_value(
                    builder,
                    java_code_value(
                        builder,
                        code_of(builder, builder.use("out")),
                        outer(builder),
                        shorthands.operand("local", index=builder.use("__result_local")),
                        True,
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_record")),
                return_method(builder, bool_false(builder)),
            ),
            builder.return_(
                builder.equal(
                    inner_field(builder, "id"),
                    aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_record", "id"),
                )
            ),
        ),
        [
            ("keys", keys),
            ("elements", elements),
            ("id", inner_field(builder, "id")),
            ("symbol", inner_field(builder, "symbol")),
            ("super_name", inner_field(builder, "super_name")),
        ],
    )

    def equals(out):
        return [
            target_builder.push(
                builder,
                out,
                shorthands.invoke(
                    "invokevirtual",
                    inner_field(builder, "symbol"),
                    builder.string("equals"),
                    builder.string("(Ljava/lang/Object;)Z"),
                ),
            )
        ]

    _binary_operator(builder, statements, shorthands, "type_record", "eq", java_bool_type(builder), equals)
    _binary_operator(
        builder,
        statements,
        shorthands,
        "type_record",
        "ne",
        java_bool_type(builder),
        lambda out: equals(out) + [push_bool_negation(builder, shorthands, out)],
    )
    statements.append(
        builder.implement_interface(
            builder.use("type_record"),
            aspect_interface(builder, "record"),
            entry(
                "field_types",
                builder.sequence(
                    builder.let(
                        "field_types_by_key",
                        builder.map_new(builder.module_builder.types_constkey(), eval_type(builder)),
                    ),
                    target_builder.zip_lists(
                        builder,
                        keys,
                        elements,
                        "field_key",
                        "field_type",
                        eval_type(builder),
                        builder.call_method(
                            builder.use("field_types_by_key"),
                            "put",
                            builder.tuple(builder.use("field_key"), builder.use("field_type")),
                        ),
                    ),
                    builder.return_(builder.use("field_types_by_key")),
                ),
            ),
            entry(
                "take_fields",
                builder.sequence(
                    builder.let(
                        "field_results",
                        builder.map_new(
                            builder.module_builder.types_constkey(), target_builder.eresult_code_value_type(builder)
                        ),
                    ),
                    builder.let("record_value", reinterpret(builder, argument(builder, "value"), "java_value")),
                    builder.let(
                        "object_local",
                        host_call(
                            builder,
                            "host_local_index",
                            builder.call_method(builder.use("record_value"), "src", builder.tuple()),
                        ),
                    ),
                    count_let(builder, "record_index"),
                    target_builder.zip_lists(
                        builder,
                        keys,
                        elements,
                        "member_key",
                        "member_type",
                        eval_type(builder),
                        builder.sequence(
                            builder.call_method(
                                builder.use("field_results"),
                                "put",
                                builder.tuple(
                                    builder.use("member_key"),
                                    builder.eresult_ok(
                                        code_value_type(builder),
                                        java_code_value(
                                            builder,
                                            code_none(builder, loc(builder)),
                                            builder.use("member_type"),
                                            shorthands.operand(
                                                "field",
                                                object_local=builder.use("object_local"),
                                                owner=inner_field(builder, "symbol"),
                                                name=builder.call_method(
                                                    names, "get", builder.field(builder.use("record_index"), "value")
                                                ),
                                                descriptor=descriptor_of(
                                                    builder, xx(builder), builder.use("member_type")
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            builder.increment(builder.field(builder.use("record_index"), "value")),
                        ),
                    ),
                    builder.return_(builder.use("field_results")),
                ),
            ),
        )
    )
    statements.append(
        builder.method_implementation(
            builder.use("type_record"),
            "set_fields",
            builder.record(
                entry("keys", builder.list_type(builder.module_builder.types_constkey())),
                entry("elements", builder.list_type(eval_type(builder))),
                entry("names", builder.list_type(string_type(builder))),
                entry("constructor_descriptor", string_type(builder)),
                entry("unit", object_type(builder, "java_unit")),
            ),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    builder.if_only(
                        inner_field(builder, "implemented"),
                        builder.module_builder.panic(
                            builder.concatenate(
                                builder.string("java: record "),
                                inner_field(builder, "symbol"),
                                builder.string(" is implemented twice"),
                            )
                        ),
                    ),
                    builder.module_builder.set(inner_field(builder, "keys"), argument(builder, "keys")),
                    builder.module_builder.set(inner_field(builder, "elements"), argument(builder, "elements")),
                    builder.module_builder.set(inner_field(builder, "names"), argument(builder, "names")),
                    builder.module_builder.set(
                        inner_field(builder, "constructor_descriptor"), argument(builder, "constructor_descriptor")
                    ),
                    builder.module_builder.set(
                        inner_field(builder, "unit"),
                        builder.option_some(lowered_object_type(builder, "java_unit"), argument(builder, "unit")),
                    ),
                    builder.module_builder.set(
                        inner_field(builder, "implemented"),
                        builder.module_builder.as_(builder.boolean(True), target_builder.bool_type(builder)),
                    ),
                )
            ),
        )
    )
    accessor(builder, statements, "type_record", "symbol", string_type(builder))
    accessor(
        builder,
        statements,
        "type_record",
        "unit",
        builder.call(builder.module_builder.types_option(), object_type(builder, "java_unit")),
    )
    # `r.k`: the named field, a place over the record's local
    statements.append(
        builder.implement_interface(
            builder.use("type_record"),
            aspect_interface(builder, "field"),
            entry(
                "field",
                body(
                    builder,
                    builder.let(
                        "code_value",
                        target_builder.unwrap_code_value_method(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "value")),
                        ),
                    ),
                    builder.let("key", argument(builder, "key")),
                    builder.let("member_index", target_builder.member_index(builder, keys, builder.use("key"))),
                    builder.let("member_type", target_builder.member_type(builder, keys, elements, builder.use("key"))),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("member_type"), "is_some")),
                        return_method(
                            builder,
                            error_code_value(
                                builder,
                                loc(builder),
                                builder.concatenate(
                                    builder.string("java: the record has no field "),
                                    target_builder.key_string(builder, builder.use("key")),
                                ),
                            ),
                        ),
                    ),
                    builder.let("module", current_module(builder)),
                    _use_unit(
                        builder,
                        builder.use("module"),
                        inner_field(builder, "unit"),
                        type_description(builder, outer(builder)),
                    ),
                    builder.let("out", instructions_new(builder)),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("code_value"))),
                    *ensure_local(
                        builder,
                        shorthands,
                        builder.use("out"),
                        builder.use("module"),
                        builder.use("code_value"),
                        outer(builder),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            java_code_value(
                                builder,
                                code_of(builder, builder.use("out")),
                                builder.field(builder.use("member_type"), "value"),
                                shorthands.operand(
                                    "field",
                                    object_local=builder.use("__local"),
                                    owner=inner_field(builder, "symbol"),
                                    name=builder.call_method(names, "get", builder.use("member_index")),
                                    descriptor=descriptor_of(
                                        builder, xx(builder), builder.field(builder.use("member_type"), "value")
                                    ),
                                ),
                                False,
                                True,
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def push_bool_negation(builder, shorthands, out):
    """The instruction negating the bool (an int 0/1) on the stack, pushed to `out`: `iconst_1; ixor` as two pushes
    would be; one statement."""
    return builder.sequence(
        push_opcode(builder, shorthands, out, "iconst_1"),
        push_opcode(builder, shorthands, out, "ixor"),
    )


def record_unit(builder, shorthands, symbol, super_name, names, elements, descriptors):
    """The class unit of a record `symbol` extending `super_name` (a class name): a public field per member (`names`,
    the descriptors `descriptors`), the canonical constructor `<init>(descriptors)V`, and `equals`/`hashCode`/`toString`
    bootstrapped by `java/lang/runtime/ObjectMethods` over the fields' getter handles (the module function
    `java_record_unit`)."""
    string_list = lambda: builder.list_type(string_type(builder))  # noqa: E731
    return target_builder.module_function_call(
        builder,
        target_builder.module_function(
            builder,
            "java_record_unit",
            [
                ("xx", functools.partial(target_builder.xx_type, builder)),
                ("loc", functools.partial(target_builder.loc_type, builder)),
                ("symbol", functools.partial(string_type, builder)),
                ("super_name", functools.partial(string_type, builder)),
                ("names", string_list),
                ("elements", lambda: builder.list_type(eval_type(builder))),
                ("descriptors", string_list),
            ],
            lambda: target_builder.object_type(builder, "java_unit"),
            lambda: body(builder, builder.return_(_record_unit_value(builder, shorthands))),
        ),
        entry("xx", xx(builder)),
        entry("loc", loc(builder)),
        entry("symbol", symbol),
        entry("super_name", builder.string(super_name) if isinstance(super_name, str) else super_name),
        entry("names", names),
        entry("elements", elements),
        entry("descriptors", descriptors),
    )


def _record_unit_value(builder, shorthands):
    """The module function `java_record_unit`'s result."""
    symbol = argument(builder, "symbol")
    super_name = argument(builder, "super_name")
    names = argument(builder, "names")
    elements = argument(builder, "elements")
    descriptors = argument(builder, "descriptors")
    self_descriptor = builder.use("__self_descriptor")
    bootstrap_method = builder.use("__bootstrap_method")
    bootstrap_method_value = pool_constant(
        shorthands,
        "handle",
        kind=shorthands.int_of(HANDLE_KINDS["invoke_static"]),
        owner=builder.string(OBJECT_METHODS),
        name=builder.string("bootstrap"),
        descriptor=builder.string(OBJECT_METHODS_DESCRIPTOR),
        interface=shorthands.library.false(),
    )

    def indy_method(name, arguments_descriptor, return_descriptor, loads, return_opcode):
        return java_method_record(
            builder,
            builder.string(name),
            builder.string("(" + arguments_descriptor + ")" + return_descriptor),
            builder.int_of(PUBLIC),
            builder.list_new(
                builder.lower(builder.use("java_instruction_type")),
                *[shorthands.local("aload", shorthands.int_of(i)) for i in range(loads)],
                shorthands.symbolic_instruction(
                    "invokedynamic",
                    name=builder.string(name),
                    descriptor=builder.concatenate(
                        builder.string("("),
                        self_descriptor,
                        builder.string(arguments_descriptor + ")" + return_descriptor),
                    ),
                    handle=bootstrap_method,
                    arguments=builder.use("__bootstrap_arguments"),
                ),
                shorthands.opcode(return_opcode),
            ),
        )

    return unit_of(
        builder,
        shorthands,
        symbol,
        "class",
        builder.module_builder.labeled(
            "__record_unit",
            builder.sequence(
                builder.let("__fields", builder.list_new(builder.lower(builder.use("java_field_record_type")))),
                builder.let(
                    "__bootstrap_names",
                    builder.record(
                        entry("value", builder.module_builder.as_(builder.string(""), string_type(builder)))
                    ),
                ),
                builder.let("__getters", builder.list_new(builder.lower(builder.use("java_pool_constant_type")))),
                count_let(builder, "__field_index"),
                target_builder.zip_lists(
                    builder,
                    names,
                    descriptors,
                    "__name",
                    "__descriptor",
                    string_type(builder),
                    builder.sequence(
                        target_builder.push(
                            builder,
                            builder.use("__fields"),
                            builder.module_builder.as_(
                                builder.record(
                                    entry("name", builder.use("__name")),
                                    entry("descriptor", builder.use("__descriptor")),
                                    entry("flags", builder.int_of(PUBLIC)),
                                ),
                                builder.lower(builder.use("java_field_record_type")),
                            ),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("__bootstrap_names"), "value"),
                            builder.concatenate(
                                builder.field(builder.use("__bootstrap_names"), "value"),
                                builder.if_else(
                                    builder.equal(
                                        builder.field(builder.use("__field_index"), "value"), builder.int_of(0)
                                    ),
                                    builder.module_builder.as_(builder.string(""), string_type(builder)),
                                    builder.module_builder.as_(builder.string(";"), string_type(builder)),
                                ),
                                builder.use("__name"),
                            ),
                        ),
                        target_builder.push(
                            builder,
                            builder.use("__getters"),
                            pool_constant(
                                shorthands,
                                "handle",
                                kind=shorthands.int_of(HANDLE_KINDS["get_field"]),
                                owner=symbol,
                                name=builder.use("__name"),
                                descriptor=builder.use("__descriptor"),
                                interface=shorthands.library.false(),
                            ),
                        ),
                        builder.increment(builder.field(builder.use("__field_index"), "value")),
                    ),
                ),
                builder.let("__self_descriptor", builder.concatenate(builder.string("L"), symbol, builder.string(";"))),
                builder.let("__bootstrap_method", bootstrap_method_value),
                builder.let(
                    "__bootstrap_arguments",
                    builder.list_new(
                        builder.lower(builder.use("java_pool_constant_type")),
                        pool_constant(shorthands, "class", name=symbol),
                        pool_constant(
                            shorthands, "string", value=builder.field(builder.use("__bootstrap_names"), "value")
                        ),
                    ),
                ),
                builder.foreach(
                    builder.use("__getters"),
                    "__getter",
                    target_builder.push(builder, builder.use("__bootstrap_arguments"), builder.use("__getter")),
                ),
                builder.module_builder.return_to(
                    "__record_unit",
                    java_class_record(
                        builder,
                        symbol,
                        super_name,
                        builder.list_new(string_type(builder)),
                        builder.int_of(PUBLIC | ACCESS["final"] | ACCESS["super"]),
                        builder.use("__fields"),
                        builder.list_new(
                            builder.lower(builder.use("java_method_record_type")),
                            java_method_record(
                                builder,
                                builder.string("<init>"),
                                constructor_descriptor(builder, descriptors),
                                builder.int_of(PUBLIC),
                                constructor_instructions(
                                    builder,
                                    shorthands,
                                    xx(builder),
                                    symbol,
                                    super_name,
                                    names,
                                    elements,
                                ),
                            ),
                            indy_method("equals", "Ljava/lang/Object;", "Z", 2, "ireturn"),
                            indy_method("hashCode", "", "I", 1, "ireturn"),
                            indy_method("toString", "", "Ljava/lang/String;", 1, "areturn"),
                        ),
                    ),
                ),
            ),
        ),
        empty_needs(builder),
        loc(builder),
    )


# --- tagged unions ---


def variant_class(builder, symbol, key):
    """The class name of the variant `key` of the union class `symbol`: `symbol$<field name of key>`."""
    return builder.concatenate(symbol, builder.string("$"), host_call(builder, "host_field_name", key))


def is_unit(builder, type_):
    return has_aspect(builder, xx(builder), type_, "aspect_unit")


def tagged_type(builder, statements, shorthands):
    """`type_tagged{id, symbol, named, impl, variants, unit, java_units}`: a tagged union: an abstract class whose
    permitted subclasses are one final class per variant holding the payload in `value`; made by its variant
    constructors, converting only from itself; `match` tests with `instanceof` and extracts with `checkcast; getfield
    value`."""
    variants = inner_field(builder, "variants")
    _java_type(
        builder,
        statements,
        shorthands,
        "type_tagged",
        builder.match_of(
            inner_field(builder, "named"),
            "__name",
            None,
            entry("some", builder.use("__name")),
            entry("none", builder.concatenate(builder.string("java.tagged "), inner_field(builder, "symbol"))),
        ),
        "aspect_tagged",
        SORT_REFERENCE,
        builder.concatenate(builder.string("L"), inner_field(builder, "symbol"), builder.string(";")),
        [builder.eval_builtin("aspect_union_id")],
        target_builder.can_cast_from_self(builder),
        target_builder.cast_from_self(builder),
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_tagged")),
                return_method(builder, bool_false(builder)),
            ),
            builder.return_(
                builder.equal(
                    inner_field(builder, "id"),
                    aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_tagged", "id"),
                )
            ),
        ),
        [("variants", variants), ("id", inner_field(builder, "id")), ("symbol", inner_field(builder, "symbol"))],
    )
    accessor(builder, statements, "type_tagged", "variants", variant_entries_type(builder))
    accessor(builder, statements, "type_tagged", "symbol", string_type(builder))
    accessor(
        builder,
        statements,
        "type_tagged",
        "unit",
        builder.call(builder.module_builder.types_option(), object_type(builder, "java_unit")),
    )
    accessor(builder, statements, "type_tagged", "java_units", builder.list_type(object_type(builder, "java_unit")))
    statements.append(
        builder.method_implementation(
            builder.use("type_tagged"),
            "set_variants",
            builder.record(
                entry("variants", variant_entries_type(builder)),
                entry("unit", object_type(builder, "java_unit")),
                entry("java_units", builder.list_type(object_type(builder, "java_unit"))),
            ),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    builder.if_only(
                        inner_field(builder, "implemented"),
                        builder.module_builder.panic(
                            builder.concatenate(
                                builder.string("java: tagged union "),
                                inner_field(builder, "symbol"),
                                builder.string(" is implemented twice"),
                            )
                        ),
                    ),
                    builder.module_builder.set(inner_field(builder, "variants"), argument(builder, "variants")),
                    builder.module_builder.set(
                        inner_field(builder, "unit"),
                        builder.option_some(lowered_object_type(builder, "java_unit"), argument(builder, "unit")),
                    ),
                    builder.module_builder.set(inner_field(builder, "java_units"), argument(builder, "java_units")),
                    builder.module_builder.set(
                        inner_field(builder, "implemented"),
                        builder.module_builder.as_(builder.boolean(True), target_builder.bool_type(builder)),
                    ),
                )
            ),
        )
    )
    picked = [
        builder.let(
            "base_code_value",
            target_builder.unwrap_code_value_method(
                builder, cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "base"))
            ),
        ),
        builder.let("variant_record", builder.call_method(variants, "get", argument(builder, "variant_index"))),
        builder.let(
            "variant_class",
            variant_class(builder, inner_field(builder, "symbol"), builder.field(builder.use("variant_record"), "key")),
        ),
        builder.let("module", current_module(builder)),
        *use_units(
            builder,
            builder.use("module"),
            inner_field(builder, "unit"),
            inner_field(builder, "java_units"),
            type_description(builder, outer(builder)),
        ),
        builder.let("out", instructions_new(builder)),
        append_code(builder, builder.use("out"), code_value_code(builder, builder.use("base_code_value"))),
        *ensure_local(
            builder,
            shorthands,
            builder.use("out"),
            builder.use("module"),
            builder.use("base_code_value"),
            outer(builder),
        ),
    ]
    statements.append(
        builder.implement_interface(
            builder.use("type_tagged"),
            builder.eval_builtin("aspect_union"),
            entry(
                "variants",
                builder.sequence(
                    builder.let(
                        "__variants", builder.list_new(builder.module_builder.builtin("types", "aspect_union_variant"))
                    ),
                    builder.foreach(
                        variants,
                        "__variant",
                        target_builder.push(
                            builder,
                            builder.use("__variants"),
                            builder.call(
                                builder.eval_builtin("aspect_union_variant"),
                                builder.record(
                                    entry("key", builder.field(builder.use("__variant"), "key")),
                                    entry("type", builder.field(builder.use("__variant"), "type")),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(builder.use("__variants")),
                ),
            ),
            entry(
                "test",
                body(
                    builder,
                    *picked,
                    builder.let("bool_type", java_bool_type(builder)),
                    builder.let(
                        "__result_local", fresh_local(builder, builder.use("module"), builder.use("bool_type"))
                    ),
                    target_builder.push(builder, builder.use("out"), shorthands.local("aload", builder.use("__local"))),
                    target_builder.push(
                        builder,
                        builder.use("out"),
                        shorthands.type_instruction("instanceof", builder.use("variant_class")),
                    ),
                    store_into(builder, builder.use("out"), builder.use("__result_local"), builder.use("bool_type")),
                    builder.return_(
                        ok_code_value(
                            builder,
                            java_code_value(
                                builder,
                                code_of(builder, builder.use("out")),
                                builder.use("bool_type"),
                                shorthands.operand("local", index=builder.use("__result_local")),
                                True,
                            ),
                        )
                    ),
                ),
            ),
            entry(
                "extract",
                body(
                    builder,
                    *picked,
                    builder.let("payload_type", builder.field(builder.use("variant_record"), "type")),
                    builder.if_only(
                        is_unit(builder, builder.use("payload_type")),
                        return_method(
                            builder,
                            ok_code_value(
                                builder,
                                java_code_value(
                                    builder,
                                    code_of(builder, builder.use("out")),
                                    builder.use("payload_type"),
                                    shorthands.operand("constant_int", value=builder.int_of(0)),
                                ),
                            ),
                        ),
                    ),
                    builder.let("__result_local", fresh_local(builder, builder.use("module"), outer(builder))),
                    target_builder.push(builder, builder.use("out"), shorthands.local("aload", builder.use("__local"))),
                    target_builder.push(
                        builder,
                        builder.use("out"),
                        shorthands.type_instruction("checkcast", builder.use("variant_class")),
                    ),
                    target_builder.push(
                        builder, builder.use("out"), shorthands.local("astore", builder.use("__result_local"))
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            java_code_value(
                                builder,
                                code_of(builder, builder.use("out")),
                                builder.use("payload_type"),
                                shorthands.operand(
                                    "field",
                                    object_local=builder.use("__result_local"),
                                    owner=builder.use("variant_class"),
                                    name=builder.string("value"),
                                    descriptor=descriptor_of(builder, xx(builder), builder.use("payload_type")),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def use_units(builder, module, unit_option, units, what):
    """Statements recording a union's units on the module: the base class (`_use_unit`: given, or the error) and every
    variant class."""
    return [
        _use_unit(builder, module, unit_option, what),
        builder.foreach(
            units,
            "__unit",
            builder.sequence(builder.let("__used", builder.call_method(module, "use_unit", builder.use("__unit")))),
        ),
    ]


def tagged_unit(builder, shorthands, symbol, keys):
    """The base class unit of a tagged union `symbol`: public abstract, its permitted subclasses the variant classes."""
    return unit_of(
        builder,
        shorthands,
        symbol,
        "class",
        builder.module_builder.labeled(
            "__tagged_unit",
            builder.sequence(
                builder.let("__permitted", builder.list_new(string_type(builder))),
                builder.foreach(
                    keys,
                    "__key",
                    target_builder.push(
                        builder, builder.use("__permitted"), variant_class(builder, symbol, builder.use("__key"))
                    ),
                ),
                builder.module_builder.return_to(
                    "__tagged_unit",
                    java_class_record(
                        builder,
                        symbol,
                        builder.string(OBJECT),
                        builder.list_new(string_type(builder)),
                        builder.int_of(PUBLIC | ACCESS["abstract"] | ACCESS["super"]),
                        builder.list_new(builder.lower(builder.use("java_field_record_type"))),
                        builder.list_new(
                            builder.lower(builder.use("java_method_record_type")),
                            java_method_record(
                                builder,
                                builder.string("<init>"),
                                builder.string("()V"),
                                builder.int_of(PUBLIC),
                                default_constructor(builder, shorthands, builder.string(OBJECT)),
                            ),
                        ),
                        builder.use("__permitted"),
                    ),
                ),
            ),
        ),
        empty_needs(builder),
        loc(builder),
    )


def variant_units(builder, shorthands, symbol, keys, elements):
    """The variant class units of the tagged union `symbol`: `public final class symbol$<variant> extends symbol`, a
    `public final value` field of the payload type (none for `unit`) and the constructor `(payload)V` or `()V`."""
    return builder.module_builder.labeled(
        "__variant_units",
        builder.sequence(
            builder.let("__variant_units", builder.list_new(lowered_object_type(builder, "java_unit"))),
            target_builder.zip_lists(
                builder,
                keys,
                elements,
                "__key",
                "__type",
                eval_type(builder),
                builder.sequence(
                    builder.let("__variant_class", variant_class(builder, symbol, builder.use("__key"))),
                    builder.let("__payload_names", builder.list_new(string_type(builder))),
                    builder.let("__payload_types", builder.list_new(eval_type(builder))),
                    builder.let("__parameter_descriptors", builder.list_new(string_type(builder))),
                    builder.let(
                        "__payload_fields", builder.list_new(builder.lower(builder.use("java_field_record_type")))
                    ),
                    builder.if_only(
                        builder.not_(is_unit(builder, builder.use("__type"))),
                        builder.sequence(
                            target_builder.push(builder, builder.use("__payload_names"), builder.string("value")),
                            target_builder.push(builder, builder.use("__payload_types"), builder.use("__type")),
                            target_builder.push(
                                builder,
                                builder.use("__parameter_descriptors"),
                                descriptor_of(builder, xx(builder), builder.use("__type")),
                            ),
                            target_builder.push(
                                builder,
                                builder.use("__payload_fields"),
                                builder.module_builder.as_(
                                    builder.record(
                                        entry("name", builder.string("value")),
                                        entry("descriptor", descriptor_of(builder, xx(builder), builder.use("__type"))),
                                        entry("flags", builder.int_of(PUBLIC | ACCESS["final"])),
                                    ),
                                    builder.lower(builder.use("java_field_record_type")),
                                ),
                            ),
                        ),
                    ),
                    target_builder.push(
                        builder,
                        builder.use("__variant_units"),
                        unit_of(
                            builder,
                            shorthands,
                            builder.use("__variant_class"),
                            "class",
                            java_class_record(
                                builder,
                                builder.use("__variant_class"),
                                symbol,
                                builder.list_new(string_type(builder)),
                                builder.int_of(PUBLIC | ACCESS["final"] | ACCESS["super"]),
                                builder.use("__payload_fields"),
                                builder.list_new(
                                    builder.lower(builder.use("java_method_record_type")),
                                    java_method_record(
                                        builder,
                                        builder.string("<init>"),
                                        constructor_descriptor(builder, builder.use("__parameter_descriptors")),
                                        builder.int_of(PUBLIC),
                                        constructor_instructions(
                                            builder,
                                            shorthands,
                                            xx(builder),
                                            builder.use("__variant_class"),
                                            symbol,
                                            builder.use("__payload_names"),
                                            builder.use("__payload_types"),
                                        ),
                                    ),
                                ),
                            ),
                            empty_needs(builder),
                            loc(builder),
                        ),
                    ),
                ),
            ),
            builder.module_builder.return_to("__variant_units", builder.use("__variant_units")),
        ),
    )


def variant_type(builder, statements, shorthands):
    """`type_variant{ty, key, index, payload}`: the constructor of a variant: a new object of the variant's class over
    the converted argument (none for a `unit` payload)."""
    marker = "aspect_variant"
    empty_callable(
        builder,
        statements,
        "type_variant",
        marker,
        builder.concatenate(
            builder.string("java variant "),
            target_builder.key_string(builder, inner_field(builder, "key")),
            builder.string(" of "),
            type_description(builder, inner_field(builder, "type")),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), marker),
                    and_bool(
                        builder,
                        builder.equal(
                            inner_field(builder, "key"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), marker, "key"),
                        ),
                        is_equal(
                            builder,
                            xx(builder),
                            inner_field(builder, "type"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), marker, "type"),
                        ),
                    ),
                )
            ),
        ),
        [("type", inner_field(builder, "type")), ("key", inner_field(builder, "key"))],
        body(
            builder,
            builder.let(
                "code_value",
                target_builder.unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder,
                        xx(builder),
                        loc(builder),
                        inner_field(builder, "payload"),
                        argument(builder, "argument"),
                    ),
                ),
            ),
            builder.let("module", current_module(builder)),
            builder.let("tagged_type", reinterpret(builder, inner_field(builder, "type"), "type_tagged")),
            builder.let("symbol", builder.call_method(builder.use("tagged_type"), "symbol", builder.tuple())),
            builder.let("variant_class", variant_class(builder, builder.use("symbol"), inner_field(builder, "key"))),
            *use_units(
                builder,
                builder.use("module"),
                builder.call_method(builder.use("tagged_type"), "unit", builder.tuple()),
                builder.call_method(builder.use("tagged_type"), "java_units", builder.tuple()),
                type_description(builder, inner_field(builder, "type")),
            ),
            builder.let("out", instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("code_value"))),
            builder.let("__result_local", fresh_local(builder, builder.use("module"), inner_field(builder, "type"))),
            target_builder.push(
                builder, builder.use("out"), shorthands.type_instruction("new", builder.use("variant_class"))
            ),
            push_opcode(builder, shorthands, builder.use("out"), "dup"),
            builder.if_else(
                is_unit(builder, inner_field(builder, "payload")),
                target_builder.push(
                    builder,
                    builder.use("out"),
                    shorthands.invoke(
                        "invokespecial", builder.use("variant_class"), builder.string("<init>"), builder.string("()V")
                    ),
                ),
                builder.sequence(
                    load(builder, builder.use("out"), builder.use("code_value")),
                    target_builder.push(
                        builder,
                        builder.use("out"),
                        shorthands.invoke(
                            "invokespecial",
                            builder.use("variant_class"),
                            builder.string("<init>"),
                            builder.concatenate(
                                builder.string("("),
                                descriptor_of(builder, xx(builder), inner_field(builder, "payload")),
                                builder.string(")V"),
                            ),
                        ),
                    ),
                ),
            ),
            target_builder.push(builder, builder.use("out"), shorthands.local("astore", builder.use("__result_local"))),
            builder.return_(
                ok_code_value(
                    builder,
                    java_code_value(
                        builder,
                        code_of(builder, builder.use("out")),
                        inner_field(builder, "type"),
                        shorthands.operand("local", index=builder.use("__result_local")),
                        True,
                    ),
                )
            ),
        ),
    )


def _member_key(builder, member):
    return builder.field(member, "key")


def _member_in(builder, members, key):
    return builder.field(
        target_builder.member_find(
            builder, members, member_type(builder), lambda member: _member_key(builder, member), key
        ),
        "value",
    )


def declared_object_type(builder, statements, shorthands):
    """`type_object{id, name, host, interface, methods, fields, unit}`: a declared interface (`object{name}`, its unit
    built by `members`), a JDK class (`host_class{name}`) or a JDK interface (`host_interface{name}`); `o.m` yields the
    bound method, `o.f` a declared instance field (a place); an implementation converts to it."""
    methods = inner_field(builder, "methods")
    fields = inner_field(builder, "fields")
    _java_type(
        builder,
        statements,
        shorthands,
        "type_object",
        inner_field(builder, "name"),
        "aspect_object",
        SORT_REFERENCE,
        builder.concatenate(builder.string("L"), inner_field(builder, "name"), builder.string(";")),
        [aspect_id(builder, "field"), operator_id(builder, "eq"), operator_id(builder, "ne")],
        target_builder.can_cast_from_self(builder),
        target_builder.cast_from_self(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_object"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_object", "id"),
                        inner_field(builder, "id"),
                    ),
                )
            ),
        ),
        [
            ("id", inner_field(builder, "id")),
            ("name", inner_field(builder, "name")),
            ("host", inner_field(builder, "host")),
            ("interface", inner_field(builder, "interface")),
        ],
    )
    for operator_name, jump in [("eq", "if_acmpeq"), ("ne", "if_acmpne")]:
        _binary_operator(
            builder,
            statements,
            shorthands,
            "type_object",
            operator_name,
            java_bool_type(builder),
            lambda out: [],
            jump=jump,
        )
    accessor(builder, statements, "type_object", "id", target_builder.unique_type(builder))
    accessor(builder, statements, "type_object", "name", string_type(builder))
    accessor(builder, statements, "type_object", "host", target_builder.bool_type(builder))
    accessor(builder, statements, "type_object", "interface", target_builder.bool_type(builder))
    accessor(builder, statements, "type_object", "methods", members_type(builder))
    accessor(
        builder,
        statements,
        "type_object",
        "unit",
        builder.call(builder.module_builder.types_option(), object_type(builder, "java_unit")),
    )
    statements.append(
        builder.method_implementation(
            builder.use("type_object"),
            "set_members",
            builder.record(
                entry("methods", members_type(builder)),
                entry("fields", members_type(builder)),
                entry("unit", builder.call(builder.module_builder.types_option(), object_type(builder, "java_unit"))),
            ),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    builder.module_builder.set(inner_field(builder, "methods"), argument(builder, "methods")),
                    builder.module_builder.set(inner_field(builder, "fields"), argument(builder, "fields")),
                    builder.module_builder.set(inner_field(builder, "unit"), argument(builder, "unit")),
                )
            ),
        )
    )
    # `o.m`: the method bound to its receiver; `o.f`: the instance field, a place over the object's local
    statements.append(
        builder.implement_interface(
            builder.use("type_object"),
            aspect_interface(builder, "field"),
            entry(
                "field",
                body(
                    builder,
                    builder.let(
                        "code_value",
                        target_builder.unwrap_code_value_method(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "value")),
                        ),
                    ),
                    builder.foreach(
                        methods,
                        "method_member",
                        builder.if_only(
                            builder.equal(_member_key(builder, builder.use("method_member")), argument(builder, "key")),
                            return_method(
                                builder,
                                ok_code_value(
                                    builder,
                                    target_builder.code_value_of(
                                        builder,
                                        code_value_code(builder, builder.use("code_value")),
                                        builder.call(
                                            builder.eval_builtin("value_empty"),
                                            construct(
                                                builder,
                                                "type_method",
                                                entry("owner", inner_field(builder, "name")),
                                                entry("name", builder.field(builder.use("method_member"), "name")),
                                                entry("sig", builder.field(builder.use("method_member"), "type")),
                                                entry("interface", inner_field(builder, "interface")),
                                                entry("unit", inner_field(builder, "unit")),
                                                entry(
                                                    "receiver",
                                                    target_builder.code_value_of(
                                                        builder,
                                                        code_none(builder, loc(builder)),
                                                        code_value_value(builder, builder.use("code_value")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.foreach(
                        fields,
                        "declared_field",
                        builder.if_only(
                            builder.equal(
                                _member_key(builder, builder.use("declared_field")), argument(builder, "key")
                            ),
                            builder.sequence(
                                builder.let("module", current_module(builder)),
                                use_unit_option(builder, builder.use("module"), inner_field(builder, "unit")),
                                builder.let("out", instructions_new(builder)),
                                append_code(
                                    builder, builder.use("out"), code_value_code(builder, builder.use("code_value"))
                                ),
                                *ensure_local(
                                    builder,
                                    shorthands,
                                    builder.use("out"),
                                    builder.use("module"),
                                    builder.use("code_value"),
                                    outer(builder),
                                ),
                                return_method(
                                    builder,
                                    ok_code_value(
                                        builder,
                                        java_code_value(
                                            builder,
                                            code_of(builder, builder.use("out")),
                                            builder.field(builder.use("declared_field"), "type"),
                                            shorthands.operand(
                                                "field",
                                                object_local=builder.use("__local"),
                                                owner=inner_field(builder, "name"),
                                                name=builder.field(builder.use("declared_field"), "name"),
                                                descriptor=descriptor_of(
                                                    builder,
                                                    xx(builder),
                                                    builder.field(builder.use("declared_field"), "type"),
                                                ),
                                            ),
                                            False,
                                            True,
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
                                builder.string("java: "),
                                inner_field(builder, "name"),
                                builder.string(" has no member "),
                                target_builder.key_string(builder, argument(builder, "key")),
                                named_hint(builder, argument(builder, "key"), [methods, fields]),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _method_call(
    builder,
    statements,
    shorthands,
    object_name,
    parameters,
    return_type,
    owner,
    name,
    is_interface,
    unit_option,
    receiver_parameters,
):
    """The `function` aspect of a bound method or a method reference: the receiver (bound, or the first argument)
    then the arguments loaded, `invokeinterface`/`invokevirtual`, the result in a fresh local."""

    def call_insns():
        return builder.sequence(
            builder.foreach(
                builder.use("args"), "__argument", load(builder, builder.use("out"), builder.use("__argument"))
            ),
            target_builder.push(
                builder,
                builder.use("out"),
                shorthands.symbolic_instruction(
                    "invoke",
                    opcode=builder.if_else(is_interface, shorthands.int_of(185), shorthands.int_of(182)),
                    owner=owner,
                    name=name,
                    descriptor=method_descriptor_of(builder, xx(builder), builder.use("__signature")),
                    interface=is_interface,
                ),
            ),
        )

    target_builder.function_call_implementation(
        builder,
        statements,
        object_name,
        parameters,
        return_type,
        [
            builder.let("__signature", inner_field(builder, "sig")),
            builder.let("module", current_module(builder)),
            use_unit_option(builder, builder.use("module"), unit_option),
        ]
        + (
            [
                builder.let("__parameters", builder.list_new(eval_type(builder), inner_field(builder, "object"))),
                builder.foreach(
                    aspect_call(builder, xx(builder), inner_field(builder, "sig"), "aspect_function", "parameters"),
                    "__parameter",
                    target_builder.push(builder, builder.use("__parameters"), builder.use("__parameter")),
                ),
            ]
            if receiver_parameters
            else [
                append_code(builder, builder.use("out"), code_value_code(builder, target_builder.receiver_of(builder)))
            ]
        ),
        False,
        instructions_new=lambda: instructions_new(builder),
        append_code=lambda out, code: append_code(builder, out, code),
        code_of=lambda instructions: code_of(builder, instructions),
        current_module=lambda: current_module(builder),
        operand_value_type=code_value_type(builder),
        operand_value_of=lambda code_value: code_value,
        operand=lambda xx_, loc_, module, type_, code_value: target_builder.must_ok(
            builder, cast_value(builder, xx_, loc_, type_, code_value)
        ),
        variadic=None,
        is_void=lambda type_: has_aspect(builder, xx(builder), type_, "aspect_void"),
        call_void=lambda: (
            [] if receiver_parameters else [load(builder, builder.use("out"), target_builder.receiver_of(builder))]
        )
        + [call_insns()],
        call_valued=lambda: (
            ([] if receiver_parameters else [load(builder, builder.use("out"), target_builder.receiver_of(builder))])
            + [
                builder.let("__result_local", fresh_local(builder, current_module(builder), return_type)),
                call_insns(),
                store_into(builder, builder.use("out"), builder.use("__result_local"), return_type),
            ],
            java_value(builder, return_type, shorthands.operand("local", index=builder.use("__result_local")), True),
        ),
        exception_type=aspect_call(builder, xx(builder), inner_field(builder, "sig"), "aspect_function", "throws"),
        receiver=receiver_parameters,
    )


def method_type(builder, statements, shorthands):
    """`type_method{owner, name, sig, interface, unit, recv}`: a method bound to its receiver."""
    target_builder.method_type(
        builder,
        statements,
        "type_method",
        "java method",
        fields=(
            entry("owner", string_type(builder)),
            entry("name", string_type(builder)),
            entry("sig", eval_type(builder)),
            entry("interface", target_builder.bool_type(builder)),
            entry("unit", builder.call(builder.module_builder.types_option(), object_type(builder, "java_unit"))),
        ),
        description_expression=builder.concatenate(
            builder.string("java method "),
            inner_field(builder, "owner"),
            builder.string("."),
            inner_field(builder, "name"),
        ),
    )
    _method_call(
        builder,
        statements,
        shorthands,
        "type_method",
        aspect_call(builder, xx(builder), inner_field(builder, "sig"), "aspect_function", "parameters"),
        aspect_call(builder, xx(builder), inner_field(builder, "sig"), "aspect_function", "return_type"),
        inner_field(builder, "owner"),
        inner_field(builder, "name"),
        inner_field(builder, "interface"),
        inner_field(builder, "unit"),
        False,
    )


def method_reference_type(builder, statements, shorthands):
    """`type_method_reference{object, name, sig}`: `S.m((x, a, ...))` is `x.m(a, ...)`: the receiver converts to the
    object type."""
    marker = "aspect_method_reference"
    self_type(
        builder,
        statements,
        "type_method_reference",
        builder.concatenate(
            builder.string("java method reference "),
            type_description(builder, inner_field(builder, "object")),
            builder.string("."),
            inner_field(builder, "name"),
        ),
        builder.aspect_dispatch(
            lower_use(builder, marker + "_id"), aspect_id(builder, "function"), aspect_id(builder, "bind")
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), marker),
                    and_bool(
                        builder,
                        builder.equal(
                            inner_field(builder, "name"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), marker, "name"),
                        ),
                        is_equal(
                            builder,
                            xx(builder),
                            inner_field(builder, "object"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), marker, "object"),
                        ),
                    ),
                )
            ),
        ),
    )
    statements.append(
        builder.implement_interface(
            builder.use("type_method_reference"),
            object_type(builder, marker),
            entry("object", inner_field(builder, "object")),
            entry("name", inner_field(builder, "name")),
        )
    )
    statements.append(
        builder.implement_interface(
            builder.use("type_method_reference"),
            builder.module_builder.eval_aspect_bind(),
            entry("bind", target_builder.bind_empty(builder, "java_empty_binding")),
        )
    )
    object_type_value = reinterpret(builder, inner_field(builder, "object"), "type_object")
    _method_call(
        builder,
        statements,
        shorthands,
        "type_method_reference",
        builder.use("__parameters"),
        aspect_call(builder, xx(builder), inner_field(builder, "sig"), "aspect_function", "return_type"),
        builder.call_method(object_type_value, "name", builder.tuple()),
        inner_field(builder, "name"),
        builder.call_method(object_type_value, "interface", builder.tuple()),
        builder.call_method(object_type_value, "unit", builder.tuple()),
        True,
    )


def implementation_type(builder, statements, shorthands):
    """`type_implementation{id, symbol, name, object, inner, methods, unit}`: an implementation class; converts to its
    interface."""
    _java_type(
        builder,
        statements,
        shorthands,
        "type_implementation",
        inner_field(builder, "name"),
        "aspect_implementation",
        SORT_REFERENCE,
        builder.concatenate(builder.string("L"), inner_field(builder, "symbol"), builder.string(";")),
        [],
        target_builder.can_cast_from_self(builder),
        target_builder.cast_from_self(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_implementation"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_implementation", "id"),
                        inner_field(builder, "id"),
                    ),
                )
            ),
        ),
        [
            ("id", inner_field(builder, "id")),
            ("object", inner_field(builder, "object")),
            ("inner", inner_field(builder, "inner")),
            ("methods", inner_field(builder, "methods")),
        ],
        cast_to=(
            body(
                builder,
                builder.return_(
                    is_equal(builder, xx(builder), inner_field(builder, "object"), argument(builder, "dest_type"))
                ),
            ),
            body(
                builder,
                builder.let(
                    "code_value",
                    target_builder.unwrap_code_value_method(
                        builder, cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "cv"))
                    ),
                ),
                builder.return_(
                    ok_code_value(
                        builder,
                        java_code_value(
                            builder,
                            code_value_code(builder, builder.use("code_value")),
                            inner_field(builder, "object"),
                            builder.call_method(
                                java_value_of(builder, builder.use("code_value")), "src", builder.tuple()
                            ),
                            builder.call_method(
                                java_value_of(builder, builder.use("code_value")), "temp", builder.tuple()
                            ),
                        ),
                    )
                ),
            ),
        ),
    )
    accessor(builder, statements, "type_implementation", "symbol", string_type(builder))
    accessor(builder, statements, "type_implementation", "inner", eval_type(builder))
    accessor(builder, statements, "type_implementation", "unit", object_type(builder, "java_unit"))


def implementation_new_type(builder, statements, shorthands):
    """`type_implementation_new{ty}`: the constructor of the implementation `ty`: a new object with the inner value in
    its field."""
    implementation = inner_field(builder, "type")
    empty_callable(
        builder,
        statements,
        "type_implementation_new",
        "aspect_implementation_new",
        builder.concatenate(builder.string("java constructor of "), type_description(builder, implementation)),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_implementation_new"),
                    is_equal(
                        builder,
                        xx(builder),
                        implementation,
                        aspect_call(
                            builder, xx(builder), argument(builder, "other"), "aspect_implementation_new", "type"
                        ),
                    ),
                )
            ),
        ),
        [("type", implementation)],
        body(
            builder,
            builder.let("implementation_object", reinterpret(builder, implementation, "type_implementation")),
            builder.let(
                "inner_type", builder.call_method(builder.use("implementation_object"), "inner", builder.tuple())
            ),
            builder.let(
                "code_value",
                target_builder.unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder, xx(builder), loc(builder), builder.use("inner_type"), argument(builder, "argument")
                    ),
                ),
            ),
            builder.let("module", current_module(builder)),
            builder.call_method(
                builder.use("module"),
                "use_unit",
                builder.call_method(builder.use("implementation_object"), "unit", builder.tuple()),
            ),
            builder.let("symbol", builder.call_method(builder.use("implementation_object"), "symbol", builder.tuple())),
            builder.let("out", instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("code_value"))),
            builder.let("__result_local", fresh_local(builder, builder.use("module"), implementation)),
            target_builder.push(builder, builder.use("out"), shorthands.type_instruction("new", builder.use("symbol"))),
            push_opcode(builder, shorthands, builder.use("out"), "dup"),
            load(builder, builder.use("out"), builder.use("code_value")),
            target_builder.push(
                builder,
                builder.use("out"),
                shorthands.invoke(
                    "invokespecial",
                    builder.use("symbol"),
                    builder.string("<init>"),
                    builder.concatenate(
                        builder.string("("),
                        descriptor_of(builder, xx(builder), builder.use("inner_type")),
                        builder.string(")V"),
                    ),
                ),
            ),
            target_builder.push(builder, builder.use("out"), shorthands.local("astore", builder.use("__result_local"))),
            builder.return_(
                ok_code_value(
                    builder,
                    java_code_value(
                        builder,
                        code_of(builder, builder.use("out")),
                        implementation,
                        shorthands.operand("local", index=builder.use("__result_local")),
                        True,
                    ),
                )
            ),
        ),
    )


# --- throw and panic ---


def raise_types(builder, statements, shorthands):
    """`throw(v)`: the value, converted to the function's exception type (a class type), moves along the exception
    destination (the landing's label, or `athrow` out of the function); `panic(message)` throws a `java/lang/Error`
    (`tm.raise_types`)."""
    exception = builder.field(xx(builder), "current_exception_type")
    throw_call = body(
        builder,
        *target_builder.deferred_method(
            builder,
            code_value_type(builder),
            (
                "code_value",
                target_builder.as_eresult(
                    builder,
                    builder.module_builder.labeled(
                        "__throw_value",
                        builder.sequence(
                            builder.if_only(
                                builder.not_(builder.field(exception, "is_some")),
                                target_builder.fail_error(
                                    builder,
                                    loc(builder),
                                    "java throw: the enclosing function declares no exception type",
                                ),
                            ),
                            builder.if_only(
                                builder.not_(is_throwable(builder, xx(builder), builder.field(exception, "value"))),
                                target_builder.fail_error(
                                    builder,
                                    loc(builder),
                                    "java throw: the exception type must be a class or exception type",
                                ),
                            ),
                            builder.module_builder.return_to(
                                "__throw_value",
                                target_builder.must_ok(
                                    builder,
                                    cast_value(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        builder.field(exception, "value"),
                                        argument(builder, "argument"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    code_value_type(builder),
                ),
            ),
            (
                "dest",
                builder.call(
                    builder.eval_builtin("exc_dest"),
                    builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
                ),
            ),
        ),
        builder.let("module", current_module(builder)),
        builder.let("out", instructions_new(builder)),
        append_code(builder, builder.use("out"), code_value_code(builder, builder.use("code_value"))),
        load(builder, builder.use("out"), builder.use("code_value")),
        exception_transfer(builder, shorthands, builder.use("out"), builder.use("dest"), builder.use("module")),
        builder.return_(
            ok_code_value(
                builder,
                builder.call(builder.eval_builtin("code_value_control_ended"), code_of(builder, builder.use("out"))),
            )
        ),
    )
    panic_call = body(
        builder,
        builder.let(
            "code_value",
            target_builder.unwrap_code_value_method(
                builder,
                cast_value(
                    builder, xx(builder), loc(builder), java_string_type(builder), argument(builder, "argument")
                ),
            ),
        ),
        builder.let("out", instructions_new(builder)),
        append_code(builder, builder.use("out"), code_value_code(builder, builder.use("code_value"))),
        target_builder.push(builder, builder.use("out"), shorthands.type_instruction("new", builder.string(ERROR))),
        push_opcode(builder, shorthands, builder.use("out"), "dup"),
        load(builder, builder.use("out"), builder.use("code_value")),
        target_builder.push(
            builder,
            builder.use("out"),
            shorthands.invoke(
                "invokespecial",
                builder.string(ERROR),
                builder.string("<init>"),
                builder.string("(Ljava/lang/String;)V"),
            ),
        ),
        push_opcode(builder, shorthands, builder.use("out"), "athrow"),
        builder.return_(
            ok_code_value(
                builder,
                builder.call(builder.eval_builtin("code_value_control_ended"), code_of(builder, builder.use("out"))),
            )
        ),
    )
    target_builder.raise_types(builder, statements, "java", "java_", "java_empty_binding", throw_call, panic_call)


def exception_transfer(builder, shorthands, out, next_option, module):
    """Appends the transfer of the exception on the stack: to the landing `next_opt` (`goto` its label, the
    destination recorded on the builder), or, with none, out of the function (`athrow`)."""
    return builder.if_else(
        builder.field(next_option, "is_some"),
        builder.sequence(
            builder.call_method(module, "dest_used", builder.field(next_option, "value")),
            target_builder.push(
                builder,
                out,
                shorthands.jump("goto", builder.call_method(module, "label_of", builder.field(next_option, "value"))),
            ),
        ),
        push_opcode(builder, shorthands, out, "athrow"),
    )


def host_new_type(builder, statements, shorthands):
    """`type_host_new{cls, params}`: a JDK class's constructor: the arguments converted to `params`, then `new; dup;
    loads; invokespecial <init>`, the object in a fresh local."""
    marker = "aspect_host_new"
    class_name = inner_field(builder, "class")
    self_type(
        builder,
        statements,
        "type_host_new",
        builder.concatenate(builder.string("java constructor of "), type_description(builder, class_name)),
        builder.aspect_dispatch(
            lower_use(builder, marker + "_id"), aspect_id(builder, "function"), aspect_id(builder, "bind")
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), marker),
                    is_equal(
                        builder,
                        xx(builder),
                        class_name,
                        aspect_call(builder, xx(builder), argument(builder, "other"), marker, "class"),
                    ),
                )
            ),
        ),
    )
    statements.append(
        builder.implement_interface(
            builder.use("type_host_new"),
            object_type(builder, marker),
            entry("class", class_name),
            entry("parameters", inner_field(builder, "parameters")),
        )
    )
    statements.append(
        builder.implement_interface(
            builder.use("type_host_new"),
            builder.module_builder.eval_aspect_bind(),
            entry("bind", target_builder.bind_empty(builder, "java_empty_binding")),
        )
    )
    target_builder.function_call_implementation(
        builder,
        statements,
        "type_host_new",
        inner_field(builder, "parameters"),
        class_name,
        [
            builder.let("module", current_module(builder)),
            use_unit_option(
                builder,
                builder.use("module"),
                builder.call_method(reinterpret(builder, class_name, "type_object"), "unit", builder.tuple()),
            ),
            builder.let("__class_name", class_of(builder, xx(builder), class_name)),
        ],
        False,
        instructions_new=lambda: instructions_new(builder),
        append_code=lambda out, code: append_code(builder, out, code),
        code_of=lambda instructions: code_of(builder, instructions),
        current_module=lambda: current_module(builder),
        operand_value_type=code_value_type(builder),
        operand_value_of=lambda code_value: code_value,
        operand=lambda xx_, loc_, module, type_, code_value: target_builder.must_ok(
            builder, cast_value(builder, xx_, loc_, type_, code_value)
        ),
        variadic=None,
        is_void=lambda type_: bool_false(builder),
        call_void=lambda: [],
        call_valued=lambda: (
            [
                builder.let("__result_local", fresh_local(builder, current_module(builder), class_name)),
                target_builder.push(
                    builder, builder.use("out"), shorthands.type_instruction("new", builder.use("__class_name"))
                ),
                push_opcode(builder, shorthands, builder.use("out"), "dup"),
                builder.foreach(
                    builder.use("args"), "__argument", load(builder, builder.use("out"), builder.use("__argument"))
                ),
                builder.let("__parameter_descriptors", builder.list_new(string_type(builder))),
                builder.foreach(
                    inner_field(builder, "parameters"),
                    "__parameter_type",
                    target_builder.push(
                        builder,
                        builder.use("__parameter_descriptors"),
                        descriptor_of(builder, xx(builder), builder.use("__parameter_type")),
                    ),
                ),
                target_builder.push(
                    builder,
                    builder.use("out"),
                    shorthands.invoke(
                        "invokespecial",
                        builder.use("__class_name"),
                        builder.string("<init>"),
                        constructor_descriptor(builder, builder.use("__parameter_descriptors")),
                    ),
                ),
                target_builder.push(
                    builder, builder.use("out"), shorthands.local("astore", builder.use("__result_local"))
                ),
            ],
            java_value(builder, class_name, shorthands.operand("local", index=builder.use("__result_local")), True),
        ),
    )


def define_declarations(builder, statements, shorthands):
    function_dependency_type(builder, statements, shorthands)
    static_type(builder, statements, shorthands)
    record_type(builder, statements, shorthands)
    tagged_type(builder, statements, shorthands)
    variant_type(builder, statements, shorthands)
    method_type(builder, statements, shorthands)
    declared_object_type(builder, statements, shorthands)
    method_reference_type(builder, statements, shorthands)
    implementation_type(builder, statements, shorthands)
    implementation_new_type(builder, statements, shorthands)
    host_new_type(builder, statements, shorthands)
    raise_types(builder, statements, shorthands)
