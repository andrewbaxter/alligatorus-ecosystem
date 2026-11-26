"""interface_llvm.atz: interface values: a value whose concrete type is unknown where it is used, dispatching its
methods at runtime.

`iface.declare({methods: {name: {arg, ret}, ...}})` yields `{type, ref, mut}`: `type` the owned interface value type
(destructor.atz) and its borrow types; interface values are made by `upcast` only. An interface value is the pair
`(object: ptr(void), vtable)` (a target tuple): the vtable holds a reference to each method's function in declaration
order, then to the implementation's destroy; an entry is the function's pointer (the vtable a `ptr(ptr(void))`).
`value.name(arg)` calls through the vtable with the object pointer first; dropping an owned interface value destroys the
object through the vtable's last entry. A method's `arg` is one target type (`void` for none) and `ret` one target type
(`void` for none).

`iface.implement({iface, self, methods: {name: fn, ...}})` for the type `self` and one function per declared method (a
function dependency, given as its type, or any function value the table takes) of type `fn([under, arg], ret)`
(`fn([under], ret)` for a `void` arg), `under` what `self` reads as (an owner type's under, lifetimes'
`owner_interface`; else `self` itself) yields `{upcast}`: `upcast(object)` (a function dependency) is the owned
interface value over the `self` value `object`. A `self` that drops (values.atz's `drop_aspect`; an owned handle,
destructor.atz) is taken by move (`upcast(binding)` moves an owned binding `binding`; a temporary is taken as it is):
its object passes to the interface value, which drops it when dropped (the vtable's destroy takes the object as a `self`
value, which its parameter drops). A `self` that does not drop (a pointer, `pointer_cast` to the object pointer, or a
value that casts to one) makes interface values that own nothing: their drop does nothing, and the object must outlive
them (a stateless implementation's self is the null pointer). The vtable is one constant table per implementation and
module (`function_pointer_dependency_keys`).

Method arguments and results are scalars (an i32 handle, a pointer, a number); tuples are not taken.

`interface_value_interface` is the interface value types' interface (fields `id`, `methods`, `pair_type`,
`pointer_void`, `vtable_pointer_type`: the pair, object pointer and vtable pointer types), for libraries building on
interface values (closure_llvm.atz).
"""

from .. import target_builder

from ..source_builder import entry
from ..core import values
from ..memory import destructor
from ..target_builder import (
    bind_value_aspects,
    drop_aspect,
    argument_fields,
    field,
    record_fields,
    function_type_of,
    lower_times,
    argument,
    aspect_call,
    accessor,
    aspect_interface,
    interface_call,
    interface_call_no_argument,
    body,
    call_result,
    code_none,
    const_eval_in,
    const_function,
    const_type_argument,
    convert,
    code_value_of,
    code_value_code,
    code_value_value_type,
    code_value_value,
    define_object,
    error_code_value,
    fresh_unique,
    graft,
    handle_type,
    has_aspect,
    has_aspect_type,
    inner_field,
    int_type,
    is_equal,
    loc,
    aspect_lookup,
    aspect_of_type,
    or_bool,
    lowered_object_type,
    construct,
    ok_code_value,
    outer,
    receiver_of,
    return_method,
    staged_in,
    object_type,
    eval_type,
    type_description,
    unique_type,
    xx,
)

FILE = "interface_llvm.atz"

# Stage depths (as vec.py): a dependency body made in a const function's host body is two stages below the module
# and one below the host locals.
BODY_MODULE = 2
BODY_HOST = 1


def vtable_pointer_type(builder):
    """Module-level: the vtable's pointer type (its entries: function pointers)."""
    return builder.call(builder.field(builder.use("lib"), "pointer"), builder.use("pointer_void"))


def vtable(builder, name, entry_type, keys):
    """Host expression: the vtable data dependency `name` over the function keys `keys` (in order), `entry_type` the
    host's `ptr(void)` (the entry type)."""
    return builder.call(
        builder.lower(builder.field(builder.use("lib"), "function_pointer_dependency_keys")),
        builder.record(entry("name", builder.string(name)), entry("element", entry_type), entry("keys", keys)),
    )


def entry_function(builder, vtable_value, index, function_type):
    """Staged in a body (two stages below the module): the vtable `vtable_value`'s entry `index`, a function pointer, as
    the callable of the function type `function_type` (`pointer_to_function`: an indirect call); called where it stands
    (a function value does not bind)."""
    return convert(
        builder,
        lower_times(builder, builder.field(builder.use("lib"), "pointer_to_function"), BODY_MODULE),
        target_builder.pointer_at(builder, vtable_value, index),
        function_type,
    )


def object_pointer(builder, value, pointer_type):
    """Staged in a dependency body: `value` (the implementation's under) as the object pointer `pointer_type` (the
    pointer retag, `pointer_cast`)."""
    return convert(
        builder,
        lower_times(builder, builder.field(builder.use("lib"), "pointer_cast"), BODY_MODULE),
        value,
        pointer_type,
    )


def _interface_type(builder, statements):
    """The interface value type `interface_value`: a handle over the pair tuple, whose fields are the declared
    methods."""
    fields = [
        entry("id", unique_type(builder)),
        entry("methods", builder.list_type(object_type(builder, "interface_method"))),
        entry("pair_type", eval_type(builder)),
        entry("pointer_void", eval_type(builder)),
        entry("vtable_pointer_type", eval_type(builder)),
    ]

    def method_value():
        return code_value_of(
            builder,
            code_value_code(builder, argument(builder, "value")),
            builder.call(
                builder.eval_builtin("value_empty"),
                construct(
                    builder,
                    "interface_bound_method",
                    entry("handle_type", outer(builder)),
                    entry(
                        "self",
                        builder.call_method(
                            builder.field(builder.use("found_method"), "value", "member"), "self", builder.tuple()
                        ),
                    ),
                    entry("index", builder.field(builder.use("found_method"), "value", "at")),
                    entry("method", builder.field(builder.use("found_method"), "value", "member")),
                    entry(
                        "receiver",
                        code_value_of(
                            builder,
                            code_none(builder, loc(builder)),
                            code_value_value(builder, argument(builder, "value")),
                        ),
                    ),
                ),
            ),
        )

    field_body = body(
        builder,
        builder.let(
            "found_method",
            target_builder.member_find(
                builder,
                inner_field(builder, "methods"),
                lowered_object_type(builder, "interface_method"),
                lambda method: builder.call_method(method, "key", builder.tuple()),
                argument(builder, "key"),
            ),
        ),
        builder.if_only(
            builder.field(builder.use("found_method"), "is_some"),
            return_method(builder, ok_code_value(builder, method_value())),
        ),
        builder.return_(
            error_code_value(
                builder,
                loc(builder),
                builder.concatenate(
                    builder.string("interface has no method "),
                    target_builder.key_string(builder, argument(builder, "key")),
                ),
            )
        ),
    )
    # The bound method type: the declared method (`method`, at `index` in the vtable, declared with `self`) bound to
    # a receiver; a call runs through the vtable (below), so one type serves every declared method.
    target_builder.method_type(
        builder,
        statements,
        "interface_bound_method",
        "interface method",
        fields=[
            entry("handle_type", eval_type(builder)),
            entry("self", builder.field(builder.use("values"), "method_self_type")),
            entry("index", int_type(builder)),
            entry("method", object_type(builder, "interface_method")),
        ],
        description_expression=builder.concatenate(
            builder.string("interface."),
            target_builder.key_string(
                builder, builder.call_method(inner_field(builder, "method"), "key", builder.tuple())
            ),
        ),
        tracked=True,
    )
    handle_type(
        builder,
        statements,
        "interface_value",
        "interface_value_interface",
        "interface",
        fields,
        {},
        [],
        under="pair_type",
        from_under=True,
        description_expression=builder.string("interface"),
        identity="id",
        identity_equal=lambda builder_, xx_, mine, theirs: builder_.equal(mine, theirs),
        field=field_body,
        extra_dispatch=[
            (builder.lower(builder.use("size_aspect_id")), outer(builder)),
            (builder.lower(builder.use("alignment_aspect_id")), outer(builder)),
        ],
    )
    # An interface value's size (values.atz): the pair's two pointers, so records and vecs can hold one.
    statements.append(
        builder.implement_interface(
            builder.use("interface_value"),
            builder.field(builder.use("values"), "size_aspect"),
            entry(
                "size",
                builder.module_builder.operator_mul(builder.lower(builder.use("pointer_bytes")), builder.int_of(2)),
            ),
        )
    )
    statements.append(
        builder.implement_interface(
            builder.use("interface_value"),
            builder.field(builder.use("values"), "alignment_aspect"),
            entry("alignment", builder.lower(builder.use("pointer_bytes"))),
        )
    )
    # How a bound method borrows its receiver: as the method was declared; its result is a value.
    statements.append(
        builder.implement_interface(
            builder.use("interface_bound_method"),
            builder.field(builder.use("values"), "method_kind_aspect"),
            entry(
                "method_kinds",
                builder.record(
                    entry("self", inner_field(builder, "self")),
                    entry(
                        "result",
                        builder.call(
                            builder.lower(builder.field(builder.use("values"), "method_result_value")), builder.record()
                        ),
                    ),
                ),
            ),
        )
    )

    def callee():
        return entry_function(
            builder,
            builder.use("__vtable"),
            builder.lower(builder.use("method_index")),
            builder.lower(builder.use("function_type")),
        )

    # The bound method's call: its function type over the object pointer, and the staged call through the vtable at
    # the method's index (in the caller's code).
    statements.append(
        builder.implement_interface(
            builder.use("interface_bound_method"),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    builder.let("receiver", receiver_of(builder)),
                    builder.let("handle_type", inner_field(builder, "handle_type")),
                    builder.let("method", inner_field(builder, "method")),
                    builder.let(
                        "method_argument_type", builder.call_method(builder.use("method"), "arg", builder.tuple())
                    ),
                    builder.let(
                        "method_result_type", builder.call_method(builder.use("method"), "ret", builder.tuple())
                    ),
                    builder.let(
                        "pointer_void",
                        aspect_call(
                            builder,
                            xx(builder),
                            builder.use("handle_type"),
                            "interface_value_interface",
                            "pointer_void",
                        ),
                    ),
                    builder.let(
                        "pair_type",
                        aspect_call(
                            builder, xx(builder), builder.use("handle_type"), "interface_value_interface", "pair_type"
                        ),
                    ),
                    builder.let(
                        "no_argument",
                        is_equal(
                            builder,
                            xx(builder),
                            builder.use("method_argument_type"),
                            builder.lower(builder.use("void")),
                        ),
                    ),
                    builder.let(
                        "function_type",
                        builder.if_else(
                            builder.use("no_argument"),
                            function_type_of(
                                builder,
                                builder.lower(builder.use("lib")),
                                [builder.use("pointer_void")],
                                builder.use("method_result_type"),
                            ),
                            function_type_of(
                                builder,
                                builder.lower(builder.use("lib")),
                                [builder.use("pointer_void"), builder.use("method_argument_type")],
                                builder.use("method_result_type"),
                            ),
                        ),
                    ),
                    builder.let("method_index", inner_field(builder, "index")),
                    *call_result(
                        builder,
                        staged_in(
                            builder,
                            builder.module_builder.labeled(
                                "call",
                                builder.sequence(
                                    builder.let(
                                        "__pair",
                                        builder.module_builder.as_(
                                            graft(builder, builder.use("receiver")),
                                            builder.lower(builder.use("pair_type")),
                                        ),
                                    ),
                                    builder.let(
                                        "__object",
                                        builder.module_builder.field(builder.use("__pair"), builder.number(0)),
                                    ),
                                    builder.let(
                                        "__vtable",
                                        builder.module_builder.field(builder.use("__pair"), builder.number(1)),
                                    ),
                                    builder.module_builder.return_to(
                                        "call",
                                        builder.if_else(
                                            builder.lower(builder.use("no_argument")),
                                            builder.call(callee(), builder.use("__object")),
                                            builder.call(
                                                callee(),
                                                builder.tuple(
                                                    builder.use("__object"),
                                                    graft(builder, argument(builder, "argument")),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )


def _declare(builder, statements):
    """`iface.declare`: the method list from the record, the pair type, the destroy dependency, the owned type."""
    parts = []
    parts += argument_fields(builder, "iface.declare", "fields")
    parts.append(builder.let("methods_code_value", field(builder, builder.use("fields"), "methods")))
    parts += record_fields(builder, "iface.declare", builder.use("methods_code_value"), "method_fields")
    parts.append(builder.let("methods", builder.list_new(lowered_object_type(builder, "interface_method"))))

    def signature_get(name, fail):
        return target_builder.unwrap_or(
            builder, builder.call_method(builder.use("signature"), "get", builder.string(name)), fail
        )

    def self_statements(fail):
        self_message = 'iface.declare: a method\'s self must be "shared" or "mut"'
        return [
            builder.let("self_code_value", signature_get("self", fail)),
            builder.if_only(
                builder.not_(
                    has_aspect_type(
                        builder,
                        xx(builder),
                        code_value_value_type(builder, builder.use("self_code_value")),
                        builder.module_builder.eval_aspect_string_const(),
                    )
                ),
                fail(self_message),
            ),
            builder.let(
                "method_self",
                interface_call(
                    builder,
                    builder.module_builder.eval_aspect_string_const(),
                    "get",
                    aspect_of_type(
                        builder,
                        xx(builder),
                        code_value_value_type(builder, builder.use("self_code_value")),
                        builder.module_builder.eval_aspect_string_const(),
                    ),
                    code_value_value(builder, builder.use("self_code_value")),
                ),
            ),
            builder.if_only(
                builder.not_(
                    or_bool(
                        builder,
                        builder.equal(builder.use("method_self"), builder.string("shared")),
                        builder.equal(builder.use("method_self"), builder.string("mut")),
                    )
                ),
                fail(self_message),
            ),
        ]

    # every method is checked before any failure leaves; within one, its arg, ret and self together (their errors
    # go to the methods' collector `__methods_ec`, and a failed one leaves the method's block `__methods_pl`)
    def method_part(part):
        return part.block(
            builder.let("method_name", builder.field(builder.use("method_entry"), "key")),
            builder.let(
                "signature_code_value",
                target_builder.unwrap_or(builder, builder.field(builder.use("method_entry"), "value"), part.fail),
            ),
            *target_builder.record_fields(
                builder, "iface.declare", builder.use("signature_code_value"), "signature", part.fail
            ),
            target_builder.part_option(
                builder,
                "__methods_part_errors",
                "method_argument_type",
                eval_type(builder),
                lambda fail: const_type_argument(
                    builder, "iface.declare", signature_get("arg", fail), "method_argument_type", fail
                ),
            ),
            target_builder.part_option(
                builder,
                "__methods_part_errors",
                "method_result_type",
                eval_type(builder),
                lambda fail: const_type_argument(
                    builder, "iface.declare", signature_get("ret", fail), "method_result_type", fail
                ),
            ),
            target_builder.part_option(
                builder, "__methods_part_errors", "method_self", target_builder.string_type(builder), self_statements
            ),
            builder.if_only(
                builder.not_(
                    target_builder.and_bool(
                        builder,
                        builder.field(builder.use("method_argument_type_option"), "is_some"),
                        target_builder.and_bool(
                            builder,
                            builder.field(builder.use("method_result_type_option"), "is_some"),
                            builder.field(builder.use("method_self_option"), "is_some"),
                        ),
                    )
                ),
                builder.module_builder.return_label("__methods_part"),
            ),
            *[
                target_builder.part_value(builder, name)
                for name in ["method_argument_type", "method_result_type", "method_self"]
            ],
            builder.push(
                builder.use("methods"),
                construct(
                    builder,
                    "interface_method",
                    entry("key", builder.use("method_name")),
                    entry("arg", builder.use("method_argument_type")),
                    entry("ret", builder.use("method_result_type")),
                    entry(
                        "self",
                        builder.if_else(
                            builder.equal(builder.use("method_self"), builder.string("mut")),
                            builder.call(
                                builder.lower(builder.field(builder.use("values"), "method_self_mut")), builder.record()
                            ),
                            builder.call(
                                builder.lower(builder.field(builder.use("values"), "method_self_shared")),
                                builder.record(),
                            ),
                        ),
                    ),
                ),
            ),
        )

    parts += target_builder.parts_each(
        builder,
        target_builder.fail_return(builder),
        "__methods",
        lambda part: builder.foreach(builder.use("method_fields"), "method_entry", method_part(part)),
    )
    parts.append(builder.let("method_count", builder.record(entry("value", builder.int_of(0)))))
    parts.append(
        builder.foreach(
            builder.use("methods"), "_", builder.increment(builder.field(builder.use("method_count"), "value"))
        )
    )
    parts.append(builder.let("pointer_void", builder.lower(builder.use("pointer_void"))))
    parts.append(builder.let("vtable_pointer_type", builder.lower(builder.use("vtable_pointer_type"))))
    parts.append(builder.let("pair_type", builder.lower(builder.use("pair_type"))))
    parts.append(
        builder.let(
            "destroy_type",
            function_type_of(
                builder,
                builder.lower(builder.use("lib")),
                [builder.use("pair_type")],
                builder.lower(builder.use("void")),
            ),
        )
    )
    parts.append(
        builder.let(
            "destroy_reference_type",
            function_type_of(
                builder,
                builder.lower(builder.use("lib")),
                [builder.use("pointer_void")],
                builder.lower(builder.use("void")),
            ),
        )
    )
    parts.append(builder.let("destroy_index", builder.field(builder.use("method_count"), "value")))
    # destroy(v): the vtable's entry after the methods, called with the object pointer
    parts.append(
        builder.let(
            "destroy",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "host_function_dependency")),
                builder.record(
                    entry("name", builder.string("interface_destroy")),
                    entry(
                        "parameters", builder.list_new(builder.module_builder.types_string(), builder.string("pair"))
                    ),
                    entry("type", builder.use("destroy_type")),
                    entry(
                        "body",
                        builder.stage(
                            builder.sequence(
                                builder.let(
                                    "__vtable", builder.module_builder.field(builder.use("pair"), builder.number(1))
                                ),
                                builder.call(
                                    entry_function(
                                        builder,
                                        builder.use("__vtable"),
                                        lower_times(builder, builder.use("destroy_index"), BODY_HOST),
                                        lower_times(builder, builder.use("destroy_reference_type"), BODY_HOST),
                                    ),
                                    builder.module_builder.field(builder.use("pair"), builder.number(0)),
                                ),
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    parts.append(
        builder.let(
            "__raw",
            builder.module_builder.as_(
                builder.call(
                    builder.lower(builder.field(builder.use("interface_value"), "new")),
                    builder.record(
                        entry("id", fresh_unique(builder)),
                        entry("methods", builder.use("methods")),
                        entry("pair_type", builder.use("pair_type")),
                        entry("pointer_void", builder.use("pointer_void")),
                        entry("vtable_pointer_type", builder.use("vtable_pointer_type")),
                    ),
                ),
                builder.module_builder.eval_type(),
            ),
        )
    )
    parts.append(
        builder.let(
            "__owned",
            builder.call(
                builder.lower(builder.field(builder.use("destructor"), "host_type")),
                builder.record(
                    entry("under", builder.use("__raw")),
                    entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("destroy")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    parts.append(
        target_builder.const_result(
            builder,
            *[(field_name, builder.field(builder.use("__owned"), field_name)) for field_name in ["type", "ref", "mut"]],
        )
    )
    const_function(
        builder,
        statements,
        "declare_definition",
        "iface.declare",
        body(builder, *parts),
        result=target_builder.owner_result(),
        argument_spec=(
            "record",
            [
                (
                    "methods",
                    (
                        "map",
                        ("record", [("arg", "type"), ("ret", "type"), ("self", "string")]),
                    ),
                )
            ],
        ),
    )


def _implement(builder, statements):
    """`iface.implement`: checks the implementation's functions against the declaration, makes the vtable segment and
    the upcast dependency (`upcast(under)` yields the OWNED interface value, like every constructor).
    """
    parts = []
    parts += argument_fields(builder, "iface.implement", "fields")
    parts.append(
        builder.let("owned_interface", builder.lower(builder.field(builder.use("destructor"), "owned_interface")))
    )

    # the interface and self types: the errors of both together
    parts.append(target_builder.gather_let(builder, "__implementation_errors"))
    parts.append(
        target_builder.part_option(
            builder,
            "__implementation_errors",
            "interface_type",
            eval_type(builder),
            lambda fail: [
                *const_type_argument(
                    builder,
                    "iface.implement",
                    target_builder.unwrap_or(
                        builder, builder.call_method(builder.use("fields"), "get", builder.string("iface")), fail
                    ),
                    "interface_type",
                    fail,
                ),
                # the interface is given as its owned type (iface.declare's `type`); `raw` is its under, `own` its
                # adopting type
                builder.if_only(
                    builder.not_(
                        has_aspect_type(
                            builder, xx(builder), builder.use("interface_type"), builder.use("owned_interface")
                        )
                    ),
                    fail(
                        builder.concatenate(
                            builder.string("iface.implement: iface must be the owned interface type, not "),
                            type_description(builder, builder.use("interface_type")),
                        )
                    ),
                ),
            ],
        )
    )
    parts.append(
        target_builder.part_option(
            builder,
            "__implementation_errors",
            "self_type",
            eval_type(builder),
            lambda fail: const_type_argument(
                builder,
                "iface.implement",
                target_builder.unwrap_or(
                    builder, builder.call_method(builder.use("fields"), "get", builder.string("self")), fail
                ),
                "self_type",
                fail,
            ),
        )
    )
    parts.append(target_builder.fail_gathered(builder, "__implementation_errors", target_builder.fail_return(builder)))
    parts.append(target_builder.part_value(builder, "interface_type"))
    parts.append(target_builder.part_value(builder, "self_type"))
    parts.append(
        builder.let(
            "raw",
            interface_call_no_argument(
                builder,
                builder.use("owned_interface"),
                "under",
                builder.field(
                    aspect_lookup(builder, xx(builder), builder.use("interface_type"), builder.use("owned_interface")),
                    "value",
                ),
            ),
        )
    )
    parts.append(
        builder.let(
            "own",
            builder.call(
                builder.lower(builder.field(builder.use("destructor"), "adopt")), builder.use("interface_type")
            ),
        )
    )
    parts.append(
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), builder.use("raw"), "interface_value_interface")),
            return_method(
                builder,
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("iface.implement: iface is not an interface: "),
                        type_description(builder, builder.use("raw")),
                    ),
                ),
            ),
        )
    )
    # `self` drops (the interface value owns the object: the vtable's destroy takes it as a `self` value, which its
    # parameter drops) or does not (the interface value owns nothing: its destroy takes the value and does nothing,
    # and the object must outlive it); it reads as `under`: an owner type's under (lifetimes' `owner_interface`), else
    # itself
    parts.append(
        builder.let(
            "plain", builder.not_(has_aspect_type(builder, xx(builder), builder.use("self_type"), drop_aspect(builder)))
        )
    )
    parts.append(
        builder.let("owner_interface", builder.lower(builder.field(builder.use("lifetimes"), "owner_interface")))
    )
    parts.append(
        builder.let(
            "under",
            builder.if_else(
                has_aspect_type(builder, xx(builder), builder.use("self_type"), builder.use("owner_interface")),
                interface_call_no_argument(
                    builder,
                    builder.use("owner_interface"),
                    "under",
                    builder.field(
                        aspect_lookup(builder, xx(builder), builder.use("self_type"), builder.use("owner_interface")),
                        "value",
                    ),
                ),
                builder.use("self_type"),
            ),
        )
    )
    # the destroy function: a dependency taking the object as a `self` value (the same target type as the
    # object pointer the vtable call passes), whose empty body leaves the parameter to drop
    parts.append(
        builder.let(
            "destroy_dependency",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "host_function_dependency")),
                builder.record(
                    entry("name", builder.string("implementation_destroy")),
                    entry(
                        "parameters", builder.list_new(builder.module_builder.types_string(), builder.string("self"))
                    ),
                    entry(
                        "type",
                        function_type_of(
                            builder,
                            builder.lower(builder.use("lib")),
                            [builder.use("self_type")],
                            builder.lower(builder.use("void")),
                        ),
                    ),
                    entry(
                        "body",
                        builder.module_builder.as_(
                            builder.stage(builder.sequence()), builder.module_builder.types_expr()
                        ),
                    ),
                ),
            ),
        )
    )
    parts.append(builder.let("methods_code_value", field(builder, builder.use("fields"), "methods")))
    parts += record_fields(builder, "iface.implement", builder.use("methods_code_value"), "method_fields")
    parts.append(
        builder.let("keys", builder.list_new(builder.lower(builder.field(builder.use("lib"), "function_key_type"))))
    )
    parts.append(
        builder.let(
            "pointer_void",
            aspect_call(builder, xx(builder), builder.use("raw"), "interface_value_interface", "pointer_void"),
        )
    )
    parts.append(
        builder.let(
            "pair_type", aspect_call(builder, xx(builder), builder.use("raw"), "interface_value_interface", "pair_type")
        )
    )

    def function_key(wrapper):
        """The key of the function `wrapper` (a lowering wrapper: the method as the implementation's host code holds
        it)."""
        return target_builder.library_call_method(
            builder, "lib", "function_key", entry("type", target_builder.wrapper_type(builder, wrapper))
        )

    def key_function(key):
        return builder.call(
            builder.lower(builder.field(builder.use("lib"), "key_function")),
            builder.record(entry("xx", xx(builder)), entry("key", key)),
        )

    def check_function(key, expected, what, fail):
        return builder.if_only(
            builder.not_(is_equal(builder, xx(builder), key_function(key), expected)),
            fail(
                builder.concatenate(
                    builder.string("iface.implement: "),
                    what,
                    builder.string(" has type "),
                    type_description(builder, key_function(key)),
                    builder.string(", not "),
                    type_description(builder, expected),
                )
            ),
        )

    # every method is checked before any failure leaves
    parts += target_builder.parts_each(
        builder,
        target_builder.fail_return(builder),
        "__implementation_methods",
        lambda part: builder.foreach(
            aspect_call(builder, xx(builder), builder.use("raw"), "interface_value_interface", "methods"),
            "method",
            part.block(
                builder.let("method_name", builder.call_method(builder.use("method"), "key", builder.tuple())),
                builder.let("method_argument_type", builder.call_method(builder.use("method"), "arg", builder.tuple())),
                builder.let(
                    "expected",
                    builder.if_else(
                        is_equal(
                            builder,
                            xx(builder),
                            builder.use("method_argument_type"),
                            builder.lower(builder.use("void")),
                        ),
                        function_type_of(
                            builder,
                            builder.lower(builder.use("lib")),
                            [builder.use("under")],
                            builder.call_method(builder.use("method"), "ret", builder.tuple()),
                        ),
                        function_type_of(
                            builder,
                            builder.lower(builder.use("lib")),
                            [builder.use("under"), builder.use("method_argument_type")],
                            builder.call_method(builder.use("method"), "ret", builder.tuple()),
                        ),
                    ),
                ),
                builder.let(
                    "function_code_value",
                    target_builder.unwrap_or(
                        builder,
                        builder.call_method(builder.use("method_fields"), "get", builder.use("method_name")),
                        part.fail,
                    ),
                ),
                *target_builder.const_argument(
                    builder,
                    "iface.implement",
                    builder.use("function_code_value"),
                    "wrapper",
                    "function_wrapper",
                    "method",
                    part.fail,
                ),
                builder.let("key", function_key(builder.use("function_wrapper"))),
                check_function(
                    builder.use("key"),
                    builder.use("expected"),
                    builder.concatenate(
                        builder.string("method "), target_builder.key_string(builder, builder.use("method_name"))
                    ),
                    part.fail,
                ),
                builder.push(builder.use("keys"), builder.use("key")),
            ),
        ),
    )
    parts.append(
        builder.let(
            "destroy_key",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "dependency_key")),
                builder.record(entry("dependency", builder.use("destroy_dependency"))),
            ),
        )
    )
    parts.append(builder.push(builder.use("keys"), builder.use("destroy_key")))
    parts.append(builder.let("vtable", vtable(builder, "vtable", builder.use("pointer_void"), builder.use("keys"))))
    parts.append(
        builder.let(
            "upcast_type",
            function_type_of(
                builder, builder.lower(builder.use("lib")), [builder.use("self_type")], builder.use("interface_type")
            ),
        )
    )

    def upcast_body(object_value):
        """The staged upcast body over `obj` (the object as `under`): the pair of the object pointer and the
        vtable's address, as the interface, owned (a `types.expr`: both bodies are of the one type)."""
        return builder.module_builder.as_(
            builder.stage(
                builder.sequence(
                    builder.return_(
                        builder.module_builder.as_(
                            builder.module_builder.as_(
                                builder.module_builder.as_(
                                    builder.tuple(
                                        object_pointer(
                                            builder,
                                            object_value,
                                            lower_times(builder, builder.use("pointer_void"), BODY_HOST),
                                        ),
                                        builder.module_builder.as_(
                                            builder.call(
                                                lower_times(builder, builder.use("vtable"), BODY_HOST), builder.tuple()
                                            ),
                                            lower_times(builder, builder.use("vtable_pointer_type"), BODY_MODULE),
                                        ),
                                    ),
                                    lower_times(builder, builder.use("pair_type"), BODY_HOST),
                                ),
                                lower_times(builder, builder.use("raw"), BODY_HOST),
                            ),
                            lower_times(builder, builder.use("own"), BODY_HOST),
                        )
                    )
                )
            ),
            builder.module_builder.types_expr(),
        )

    # upcast(object): `object` a `self` value, taken by move when it drops (its ownership passes to the interface value:
    # the parameter's binding gives up its under, the object the vtable's destroy drops), else read as it is
    parts.append(
        builder.let(
            "upcast",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "host_function_dependency")),
                builder.record(
                    entry("name", builder.string("upcast")),
                    entry(
                        "parameters", builder.list_new(builder.module_builder.types_string(), builder.string("object"))
                    ),
                    entry("type", builder.use("upcast_type")),
                    entry(
                        "body",
                        builder.if_else(
                            builder.use("plain"),
                            upcast_body(builder.use("object")),
                            upcast_body(
                                target_builder.sys_forget(
                                    builder,
                                    builder.use("object"),
                                    lower_times(
                                        builder, builder.field(builder.use("destructor"), "forget_key"), BODY_MODULE
                                    ),
                                )
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    parts.append(
        builder.return_(
            const_eval_in(
                builder,
                xx(builder),
                loc(builder),
                builder.stage(builder.record(entry("upcast", builder.lower(builder.use("upcast"))))),
            )
        )
    )
    const_function(
        builder,
        statements,
        "implement_definition",
        "iface.implement",
        body(builder, *parts),
        result=("record", [("upcast", "wrapper")]),
        argument_spec=(
            "record",
            [("iface", "type"), ("self", "type"), ("methods", ("map", "wrapper"))],
        ),
    )


def _method_self_type(builder):
    return builder.field(builder.use("values"), "method_self_type")


def module(builder):
    statements = []
    target_builder.TargetLlvm().imports(builder, statements)
    statements.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    statements.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes_sys.atz")))
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, statements)
    statements.append(builder.let("size_aspect_id", builder.field(builder.use("values"), "size_aspect_id")))
    statements.append(builder.let("alignment_aspect_id", builder.field(builder.use("values"), "alignment_aspect_id")))
    statements.append(builder.let("definer", builder.define()))
    statements.append(builder.option_type_let())
    statements.append(builder.let("void", builder.field(builder.use("lib"), "void")))
    statements.append(builder.let("i32", builder.field(builder.use("lib"), "i32")))
    statements.append(
        builder.let("pointer_void", builder.call(builder.field(builder.use("lib"), "pointer"), builder.use("void")))
    )
    statements.append(builder.let("vtable_pointer_type", vtable_pointer_type(builder)))
    statements.append(
        builder.let(
            "pair_type",
            builder.call(
                builder.field(builder.use("lib"), "tuple"),
                builder.tuple(builder.use("pointer_void"), builder.use("vtable_pointer_type")),
            ),
        )
    )
    statements.append(builder.let("pointer_bytes", target_builder.pointer_bytes(builder)))
    define_object(
        builder,
        statements,
        "interface_method",
        "interface method",
        builder.record(
            entry("key", builder.module_builder.types_constkey()),
            entry("arg", eval_type(builder)),
            entry("ret", eval_type(builder)),
            entry("self", _method_self_type(builder)),
        ),
    )
    for field_name, field_type in [
        ("key", builder.module_builder.types_constkey()),
        ("arg", eval_type(builder)),
        ("ret", eval_type(builder)),
        ("self", _method_self_type(builder)),
    ]:
        accessor(builder, statements, "interface_method", field_name, field_type)
    _interface_type(builder, statements)
    _declare(builder, statements)
    _implement(builder, statements)
    statements.append(builder.finish(builder.use("definer")))
    statements.append(
        builder.return_(
            builder.record(
                entry("declare", builder.field(builder.use("declare_definition"), "func")),
                entry("implement", builder.field(builder.use("implement_definition"), "func")),
                entry("interface_value_interface", object_type(builder, "interface_value_interface")),
            )
        )
    )

    return statements
