"""interface_tagged_llvm.atz: an interface over a closed set of implementations, called through the interface
(`S.m((x))`), its value holding the implementation's value itself.

`iface.declare({methods: {m: ret, ...}, implementations: {A: {self, methods: {m: f, ...}}, ...}})` declares the
interface's methods (each without arguments, `ret` its result type) and every implementation at once: `self` the
implementation's type (a struct, an owned handle, or any type with a zero, values.atz's `zero_aspect`; two
implementations' types must differ) and one function per method (a function dependency of type `fn([self], ret)`, or
`fn([ref(self)], ret)` when `self` drops: the method borrows the value the interface holds). It yields `{type,
methods}`: `type` the interface type, and `methods` a map from each name to its method reference,
`methods.get("m")((x))` calling `m` on `payload` (the flat method-reference shape: the receiver alone in a tuple).

An interface value is a union (union_llvm.atz) whose variants are the implementations in the declared order,
each holding its value, viewed as the interface type: it binds, is assigned, passed, returned and dropped exactly
like that union (one whose implementation drops is an owned union: dropping it drops the implementation's value),
but exposes no components. A value of an implementation's type converts to the interface (`a as S`, or where an
`S` is expected; a bound value that drops moves in through its reference: an owned temporary converts to nothing,
destructor.atz), and an interface value converts to the union's forms (its type, the view) and nothing else. A
method reference converts its receiver to the interface and calls the method's dispatch function (a dependency of
the caller's module, one per method), which matches the union and returns that implementation's function on its
payload: when some implementation drops, the dispatch takes the union by shared borrow (a reference to a bound
interface value or a borrow of one is taken as it is, read in place; an interface value is bound for the call,
borrowed, and dropped after it), else by value.
"""

from .. import target_builder
from ..core import values
from ..source_builder import entry
from ..memory import lifetimes
from ..memory.borrows import bind_exports, binding_type, consume_through_cell
from ..target_builder import (
    TargetLlvm,
    argument,
    aspect_call,
    and_bool,
    aspect_id,
    interface_call,
    bind_value_aspects,
    body,
    bool_type,
    call_result,
    callable_type,
    cast_value,
    codes,
    const_argument,
    const_eval_in,
    const_function,
    const_result,
    count_let,
    count_loop,
    code_value_no_value,
    code_value_of,
    code_value_code,
    code_value_has_value,
    code_value_type,
    code_value_value_type,
    code_value_value,
    define_empty_binding,
    define_interface,
    define_object,
    drop_aspect,
    error_code_value,
    fail_return,
    field,
    function_type_of,
    fresh_unique,
    graft,
    has_aspect_type,
    identifier_of,
    inner_field,
    is_equal,
    loc,
    aspect_lookup,
    lower_wrapper,
    lower_use,
    construct,
    ok_code_value,
    or_bool,
    outer,
    return_method,
    retag_values,
    self_type,
    staged_in,
    object_type,
    tuple_elements,
    eval_type,
    type_description,
    type_aspect,
    type_can_convert,
    unique_type,
    unwrap_code_value_method,
    unwrap_method,
    wrapper_data,
    xx,
)

FILE = "interface_tagged_llvm.atz"

# What an interface type carries: its identity, the implementations' names and types (in the declared order), the
# union over them (`union_type` its type, `raw` its view, `dispatch_type` what a dispatch takes: `raw`, or the shared
# borrow when an implementation drops) and the union's constructors by name.
TYPE_FIELDS = [
    ("id", unique_type),
    ("names", lambda builder: builder.list_type(builder.module_builder.types_constkey())),
    ("selves", lambda builder: builder.list_type(eval_type(builder))),
    ("union_type", eval_type),
    ("raw", eval_type),
    ("dispatch_type", eval_type),
    (
        "make",
        lambda builder: builder.map_type(
            builder.module_builder.types_constkey(), builder.module_builder.types_lower_empty()
        ),
    ),
]

DECLARE_SPEC = (
    "record",
    [
        ("methods", ("keyed", "type")),
        (
            "implementations",
            ("keyed", ("record", [("self", "type"), ("methods", ("keyed", "wrapper"))])),
        ),
    ],
)


def _objects(builder, statements):
    # each field's type bound once (the interface and the object both declare the fields)
    for field_name, field_type in TYPE_FIELDS:
        statements.append(builder.let("interface_type_" + field_name + "_type", field_type(builder)))
    fields = [entry(field_name, builder.use("interface_type_" + field_name + "_type")) for field_name, _ in TYPE_FIELDS]
    define_interface(builder, statements, "interface_type_interface", *fields)
    define_object(builder, statements, "interface_type", "interface type", builder.record(*fields))
    define_empty_binding(builder, statements, "interface_method_binding", "interface method binding")

    # ---- the method reference `interface_method` (the interface type, the method's name, its dispatch function): a
    # call converts the receiver to the interface (an implementation's value) and then to what the dispatch takes; where
    # that is a borrow (an implementation drops), an interface value is bound for the call and borrowed ----
    callable_type(
        builder,
        statements,
        "interface_method",
        builder.concatenate(
            builder.string("interface method "),
            type_description(builder, inner_field(builder, "interface")),
            builder.string("."),
            target_builder.key_string(builder, inner_field(builder, "key")),
        ),
        [
            entry("interface", eval_type(builder)),
            entry("key", builder.module_builder.types_constkey()),
            entry("function", builder.module_builder.types_lower_empty()),
        ],
        lambda other: and_bool(
            builder,
            builder.equal(
                inner_field(builder, "key"),
                aspect_call(builder, xx(builder), other, "interface_method_interface", "key"),
            ),
            is_equal(
                builder,
                xx(builder),
                inner_field(builder, "interface"),
                aspect_call(builder, xx(builder), other, "interface_method_interface", "interface"),
            ),
        ),
        "interface_method_binding",
        [
            *tuple_elements(
                builder,
                "iface: a method takes its receiver alone in a tuple: `S.m((x))`",
                argument(builder, "argument"),
                "tuple_elements",
                1,
            ),
            builder.let("receiver", builder.call_method(builder.use("tuple_elements"), "get", builder.int_of(0))),
            builder.let(
                "dispatch_type",
                aspect_call(
                    builder, xx(builder), inner_field(builder, "interface"), "interface_type_interface", "dispatch_type"
                ),
            ),
            # the call's code value, by either way to the dispatch (`interface_called`): the receiver taken as it is,
            # or an interface value bound for a borrow of it
            builder.let(
                "interface_called_value",
                builder.module_builder.labeled(
                    "interface_called",
                    builder.sequence(
                        # the receiver: converted to the interface when it is an implementation's value (an owned
                        # one moves in), else left as it is: what the dispatch takes already
                        # (a reference to a bound interface value, a borrow of one)
                        builder.let(
                            "interface_receiver",
                            builder.if_else(
                                type_can_convert(
                                    builder,
                                    xx(builder),
                                    loc(builder),
                                    code_value_value_type(builder, builder.use("receiver")),
                                    inner_field(builder, "interface"),
                                ),
                                unwrap_code_value_method(
                                    builder,
                                    cast_value(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        inner_field(builder, "interface"),
                                        builder.use("receiver"),
                                    ),
                                ),
                                builder.use("receiver"),
                            ),
                        ),
                        builder.if_only(
                            type_can_convert(
                                builder,
                                xx(builder),
                                loc(builder),
                                code_value_value_type(builder, builder.use("interface_receiver")),
                                builder.use("dispatch_type"),
                            ),
                            builder.sequence(
                                builder.let(
                                    "dispatch_receiver",
                                    unwrap_code_value_method(
                                        builder,
                                        cast_value(
                                            builder,
                                            xx(builder),
                                            loc(builder),
                                            builder.use("dispatch_type"),
                                            builder.use("interface_receiver"),
                                        ),
                                    ),
                                ),
                                builder.module_builder.return_to(
                                    "interface_called",
                                    staged_in(
                                        builder,
                                        builder.call(
                                            builder.lower(inner_field(builder, "function")),
                                            graft(builder, builder.use("dispatch_receiver")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        builder.if_only(
                            builder.not_(
                                is_equal(
                                    builder,
                                    xx(builder),
                                    code_value_value_type(builder, builder.use("interface_receiver")),
                                    inner_field(builder, "interface"),
                                )
                            ),
                            return_method(
                                builder,
                                error_code_value(
                                    builder,
                                    loc(builder),
                                    builder.concatenate(
                                        builder.string("iface: the receiver, a "),
                                        type_description(
                                            builder, code_value_value_type(builder, builder.use("interface_receiver"))
                                        ),
                                        builder.string(", is not an implementation of "),
                                        type_description(builder, inner_field(builder, "interface")),
                                    ),
                                ),
                            ),
                        ),
                        # an interface value where the dispatch takes a borrow of one: bound here (held in a cell, as an
                        # owned binding's drop holds its inner: no scope), borrowed for the call, and dropped after it
                        # (a temporary's payload is destroyed then)
                        builder.let(
                            "interface_bind_result",
                            unwrap_method(
                                builder,
                                interface_call(
                                    builder,
                                    builder.module_builder.eval_aspect_bind(),
                                    "bind",
                                    builder.field(
                                        aspect_lookup(
                                            builder,
                                            xx(builder),
                                            inner_field(builder, "interface"),
                                            builder.module_builder.eval_aspect_bind(),
                                        ),
                                        "value",
                                    ),
                                    builder.record(
                                        entry("xx", xx(builder)),
                                        entry("loc", loc(builder)),
                                        entry("cv", builder.use("interface_receiver")),
                                    ),
                                ),
                                code_value_type(builder),
                            ),
                        ),
                        builder.let(
                            "interface_cell",
                            construct(
                                builder,
                                "binding_cell",
                                entry("value", builder.field(builder.use("interface_bind_result"), "binding")),
                            ),
                        ),
                        builder.let(
                            "interface_use",
                            unwrap_code_value_method(
                                builder,
                                consume_through_cell(
                                    builder,
                                    builder.field(builder.use("interface_bind_result"), "binding"),
                                    builder.use("interface_cell"),
                                ),
                            ),
                        ),
                        builder.let(
                            "dispatch_receiver",
                            unwrap_code_value_method(
                                builder,
                                cast_value(
                                    builder,
                                    xx(builder),
                                    loc(builder),
                                    builder.use("dispatch_type"),
                                    builder.use("interface_use"),
                                ),
                            ),
                        ),
                        builder.let(
                            "interface_call",
                            staged_in(
                                builder,
                                builder.call(
                                    builder.lower(inner_field(builder, "function")),
                                    graft(builder, builder.use("dispatch_receiver")),
                                ),
                            ),
                        ),
                        builder.let(
                            "interface_drop_code",
                            unwrap_method(
                                builder,
                                interface_call(
                                    builder,
                                    binding_type(builder),
                                    "drop",
                                    builder.call_method(builder.use("interface_cell"), "get", builder.tuple()),
                                    builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
                                ),
                                code_value_type(builder),
                            ),
                        ),
                        builder.let(
                            "interface_code",
                            codes(
                                builder,
                                builder.field(builder.use("interface_bind_result"), "code"),
                                code_value_code(builder, builder.use("interface_call")),
                                builder.use("interface_drop_code"),
                            ),
                        ),
                        builder.module_builder.return_to(
                            "interface_called",
                            builder.if_else(
                                code_value_has_value(builder, builder.use("interface_call")),
                                code_value_of(
                                    builder,
                                    builder.use("interface_code"),
                                    code_value_value(builder, builder.use("interface_call")),
                                ),
                                code_value_no_value(builder, builder.use("interface_code")),
                            ),
                        ),
                    ),
                ),
            ),
            *call_result(builder, builder.use("interface_called_value")),
        ],
    )

    # ---- the interface type: the union's aspects (bind, drop, the element aspect), except that it has no
    # components and no `match` ----
    statements.append(
        builder.implement_interface(
            builder.use("interface_type"),
            object_type(builder, "interface_type_interface"),
            *[entry(field_name, inner_field(builder, field_name)) for field_name, _ in TYPE_FIELDS],
        )
    )

    # `host_to_union{xx, destination, union_type, raw}`: whether `destination` is the union itself (its type
    # `union_type` or view `raw`); not the borrow a dispatch takes when an implementation drops: a borrow comes from a
    # binding of the value (`interface_method`), never from the value itself
    target_builder.function_definition(
        builder,
        statements,
        "iface",
        "host_to_union",
        builder.record(
            entry("xx", target_builder.xx_type(builder)),
            entry("destination", eval_type(builder)),
            entry("union_type", eval_type(builder)),
            entry("raw", eval_type(builder)),
        ),
        bool_type(builder),
    )
    target_builder.function_implementation(
        builder,
        statements,
        "host_to_union",
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), argument(builder, "destination"), argument(builder, "union_type")),
                    is_equal(builder, xx(builder), argument(builder, "destination"), argument(builder, "raw")),
                )
            ),
        ),
    )

    def to_union(destination_type):
        return target_builder.host_call_record(
            builder,
            "host_to_union",
            entry("xx", xx(builder)),
            entry("destination", destination_type),
            entry("union_type", inner_field(builder, "union_type")),
            entry("raw", inner_field(builder, "raw")),
        )

    self_type(
        builder,
        statements,
        "interface_type",
        builder.concatenate(
            builder.string("iface("),
            target_builder.keys_joined(builder, inner_field(builder, "names"), "|"),
            builder.string(")"),
        ),
        builder.module_builder.if_of(
            [
                (
                    builder.equal(argument(builder, "key"), lower_use(builder, "interface_type_interface_id")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    or_bool(
                        builder,
                        builder.equal(argument(builder, "key"), aspect_id(builder, "field")),
                        builder.equal(argument(builder, "key"), aspect_id(builder, "union")),
                    ),
                    builder.option_none(builder.module_builder.types_aspect()),
                ),
            ],
            type_aspect(builder, xx(builder), inner_field(builder, "union_type"), argument(builder, "key")),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), argument(builder, "source_type")),
                return_method(builder, builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
            ),
            builder.foreach(
                inner_field(builder, "selves"),
                "__self_type",
                builder.if_only(
                    or_bool(
                        builder,
                        is_equal(builder, xx(builder), builder.use("__self_type"), argument(builder, "source_type")),
                        type_can_convert(
                            builder,
                            xx(builder),
                            loc(builder),
                            argument(builder, "source_type"),
                            builder.use("__self_type"),
                        ),
                    ),
                    return_method(builder, builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
                ),
            ),
            builder.return_(builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
        ),
        body(
            builder,
            builder.let("cv_type", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("cv_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            # an implementation's value (or what converts to one: a reference to a bound owned value moves in, a
            # borrow of a plain record copies; an implementation's own type wins over one its value converts to, as
            # two implementations may be records of one shape): the union's constructor of its variant, the result
            # viewed as the interface
            builder.let("exact_index", builder.record(entry("value", builder.int_of(-1)))),
            builder.let("convertible_index", builder.record(entry("value", builder.int_of(-1)))),
            count_let(builder, "self_index"),
            builder.foreach(
                inner_field(builder, "selves"),
                "__self_type",
                builder.sequence(
                    builder.let(
                        "self_equal",
                        is_equal(
                            builder,
                            xx(builder),
                            builder.use("__self_type"),
                            builder.use("cv_type"),
                        ),
                    ),
                    builder.let(
                        "self_converts",
                        type_can_convert(
                            builder,
                            xx(builder),
                            loc(builder),
                            builder.use("cv_type"),
                            builder.use("__self_type"),
                        ),
                    ),
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.equal(builder.field(builder.use("exact_index"), "value"), builder.int_of(-1)),
                            builder.use("self_equal"),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("exact_index"), "value"),
                            builder.field(builder.use("self_index"), "value"),
                        ),
                    ),
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.equal(builder.field(builder.use("convertible_index"), "value"), builder.int_of(-1)),
                            builder.use("self_converts"),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("convertible_index"), "value"),
                            builder.field(builder.use("self_index"), "value"),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("self_index"), "value")),
                ),
            ),
            builder.let(
                "exact",
                builder.not_(builder.equal(builder.field(builder.use("exact_index"), "value"), builder.int_of(-1))),
            ),
            builder.let(
                "variant_index",
                builder.if_else(
                    builder.use("exact"),
                    builder.field(builder.use("exact_index"), "value"),
                    builder.field(builder.use("convertible_index"), "value"),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("variant_index"), builder.int_of(-1)),
                return_method(
                    builder,
                    error_code_value(
                        builder,
                        loc(builder),
                        builder.concatenate(
                            builder.string("iface: only a value of an implementation converts to "),
                            type_description(builder, outer(builder)),
                            builder.string(", not a "),
                            type_description(builder, builder.use("cv_type")),
                        ),
                    ),
                ),
            ),
            builder.let(
                "variant_name", builder.call_method(inner_field(builder, "names"), "get", builder.use("variant_index"))
            ),
            builder.let("make_keys", builder.list_new(builder.module_builder.types_constkey())),
            builder.foreach(
                inner_field(builder, "make"),
                "__make_entry",
                builder.push(builder.use("make_keys"), builder.field(builder.use("__make_entry"), "key")),
            ),
            builder.if_only(
                builder.not_(builder.call_method(inner_field(builder, "make"), "has", builder.use("variant_name"))),
                return_method(
                    builder,
                    error_code_value(
                        builder,
                        loc(builder),
                        builder.concatenate(
                            builder.string("iface: no constructor for "),
                            target_builder.key_string(builder, builder.use("variant_name")),
                            builder.string(" among "),
                            target_builder.keys_joined(builder, builder.use("make_keys"), ","),
                        ),
                    ),
                ),
            ),
            builder.let(
                "constructor", builder.call_method(inner_field(builder, "make"), "get", builder.use("variant_name"))
            ),
            builder.let(
                "self_value",
                builder.if_else(
                    builder.use("exact"),
                    argument(builder, "cv"),
                    unwrap_code_value_method(
                        builder,
                        cast_value(
                            builder,
                            xx(builder),
                            loc(builder),
                            builder.call_method(inner_field(builder, "selves"), "get", builder.use("variant_index")),
                            argument(builder, "cv"),
                        ),
                    ),
                ),
            ),
            builder.let(
                "union_value",
                staged_in(
                    builder,
                    builder.call(builder.lower(builder.use("constructor")), graft(builder, builder.use("self_value"))),
                ),
            ),
            builder.return_(ok_code_value(builder, retag_values(builder, builder.use("union_value"), outer(builder)))),
        ),
        body(builder, builder.return_(to_union(argument(builder, "dest_type")))),
        body(
            builder,
            builder.if_only(
                to_union(argument(builder, "dest_type")),
                return_method(
                    builder,
                    ok_code_value(
                        builder, retag_values(builder, argument(builder, "cv"), argument(builder, "dest_type"))
                    ),
                ),
            ),
            builder.return_(
                error_code_value(builder, loc(builder), "iface: an interface value converts only to its union")
            ),
        ),
        body(
            builder,
            builder.let(
                "other_interface",
                aspect_lookup(
                    builder,
                    xx(builder),
                    argument(builder, "other"),
                    target_builder.lowered_object_type(builder, "interface_type_interface"),
                ),
            ),
            builder.return_(
                and_bool(
                    builder,
                    builder.field(builder.use("other_interface"), "is_some"),
                    builder.equal(
                        inner_field(builder, "id"),
                        target_builder.lowered_interface_call_no_argument(
                            builder,
                            "interface_type_interface",
                            "id",
                            builder.field(builder.use("other_interface"), "value"),
                        ),
                    ),
                )
            ),
        ),
    )


def _declare_parts(builder):
    """Host statements of `iface.declare` over `__argument` (`{methods, implementations}`), ending in its constant
    result. Every implementation's checks run, their errors (and the implementation count's) gathered in
    `declare_errors`, before they leave together."""
    fail = fail_return(builder)
    label = "iface.declare"
    expr_type = builder.module_builder.types_expr()

    def lowered_stage(value):
        return builder.stage(builder.lower(value))

    def key_stage(key):
        """A name (a string key, checked as the implementations are read) as a staged constant string."""
        return builder.stage(
            builder.lower(builder.field(builder.call(builder.eval_builtin("constkey_str"), key), "value"))
        )

    # an independent check: its error is gathered and the checks go on
    check_fail = target_builder.fail_collect(builder, "declare_errors", builder.sequence())
    # the duplicate check: one error for the implementation, leaving the scan of the earlier ones
    duplicate_fail = target_builder.fail_collect(
        builder, "declare_errors", builder.module_builder.return_label("declare_implementation")
    )
    return [
        builder.let("methods", builder.field(builder.use("__argument"), "methods")),
        builder.let("implementations", builder.field(builder.use("__argument"), "implementations")),
        builder.let("names", builder.list_new(builder.module_builder.types_constkey())),
        builder.let("selves", builder.list_new(eval_type(builder))),
        builder.let(
            "any_drops",
            builder.record(entry("value", builder.module_builder.as_(builder.boolean(False), bool_type(builder)))),
        ),
        builder.let("name_cells", builder.list_new(expr_type)),
        builder.let("payload_entries", builder.list_new(builder.module_builder.builtin("types", "expr_record_entry"))),
        count_let(builder, "method_count"),
        count_loop(builder, "method_count", builder.use("methods")),
        target_builder.gather_let(builder, "declare_errors"),
        builder.foreach(
            builder.use("implementations"),
            "implementation_entry",
            builder.sequence(
                builder.let("implementation_name", builder.field(builder.use("implementation_entry"), "key")),
                builder.if_only(
                    builder.not_(
                        builder.field(
                            builder.call(builder.eval_builtin("constkey_str"), builder.use("implementation_name")),
                            "is_some",
                        )
                    ),
                    fail("iface.declare: an implementation's name is a string"),
                ),
                builder.let(
                    "self_type", builder.field(builder.field(builder.use("implementation_entry"), "value"), "self")
                ),
                builder.let(
                    "implementation_methods",
                    builder.field(builder.field(builder.use("implementation_entry"), "value"), "methods"),
                ),
                builder.if_only(
                    builder.not_(
                        has_aspect_type(
                            builder,
                            xx(builder),
                            builder.use("self_type"),
                            builder.lower(builder.field(builder.use("values"), "zero_aspect")),
                        )
                    ),
                    check_fail(
                        builder.concatenate(
                            builder.string("iface.declare: the type of "),
                            target_builder.key_string(builder, builder.use("implementation_name")),
                            builder.string(", "),
                            type_description(builder, builder.use("self_type")),
                            builder.string(", has no zero (values.zero_aspect)"),
                        )
                    ),
                ),
                builder.module_builder.labeled(
                    "declare_implementation",
                    builder.foreach(
                        builder.use("selves"),
                        "__other_self",
                        builder.if_only(
                            is_equal(builder, xx(builder), builder.use("__other_self"), builder.use("self_type")),
                            duplicate_fail(
                                builder.concatenate(
                                    builder.string("iface.declare: two implementations are of the type "),
                                    type_description(builder, builder.use("self_type")),
                                )
                            ),
                        ),
                    ),
                ),
                count_let(builder, "function_count"),
                count_loop(builder, "function_count", builder.use("implementation_methods")),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            builder.field(builder.use("function_count"), "value"),
                            builder.field(builder.use("method_count"), "value"),
                        )
                    ),
                    check_fail(
                        builder.concatenate(
                            builder.string("iface.declare: "),
                            target_builder.key_string(builder, builder.use("implementation_name")),
                            builder.string(" must implement exactly the interface's methods"),
                        )
                    ),
                ),
                builder.foreach(
                    builder.use("methods"),
                    "__method",
                    builder.if_only(
                        builder.not_(
                            builder.call_method(
                                builder.use("implementation_methods"),
                                "has",
                                builder.field(builder.use("__method"), "key"),
                            )
                        ),
                        check_fail(
                            builder.concatenate(
                                builder.string("iface.declare: "),
                                target_builder.key_string(builder, builder.use("implementation_name")),
                                builder.string(" does not implement "),
                                target_builder.key_string(builder, builder.field(builder.use("__method"), "key")),
                            )
                        ),
                    ),
                ),
                builder.if_only(
                    has_aspect_type(builder, xx(builder), builder.use("self_type"), drop_aspect(builder)),
                    builder.module_builder.set(
                        builder.field(builder.use("any_drops"), "value"),
                        builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
                    ),
                ),
                builder.push(builder.use("names"), builder.use("implementation_name")),
                builder.push(builder.use("selves"), builder.use("self_type")),
                builder.push(builder.use("name_cells"), key_stage(builder.use("implementation_name"))),
                builder.push(
                    builder.use("payload_entries"),
                    builder.call(
                        builder.eval_builtin("expr_record_entry"),
                        builder.record(
                            entry("key", key_stage(builder.use("implementation_name"))),
                            entry("value", lowered_stage(builder.use("self_type"))),
                        ),
                    ),
                ),
            ),
        ),
        count_let(builder, "implementation_count"),
        count_loop(builder, "implementation_count", builder.use("names")),
        builder.if_only(
            builder.equal(builder.field(builder.use("implementation_count"), "value"), builder.int_of(0)),
            check_fail("iface.declare: an interface needs an implementation"),
        ),
        target_builder.fail_gathered(builder, "declare_errors", fail),
        # The union over the implementations (union.declare over the names, union.implement with each self as its
        # variant's payload: both in the caller's context, as the kits call them) and the interface type over it.
        builder.let(
            "names_code_value",
            unwrap_code_value_method(
                builder,
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.call(
                        builder.eval_builtin("expr_tuple"),
                        builder.record(entry("loc", loc(builder)), entry("elements", builder.use("name_cells"))),
                    ),
                ),
            ),
        ),
        *target_builder.macro_types(
            builder,
            label,
            builder.field(builder.use("union"), "declare"),
            graft(builder, builder.use("names_code_value")),
            "declared_union",
            ["raw"],
        ),
        builder.let(
            "payloads_code_value",
            unwrap_code_value_method(
                builder,
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.call(
                        builder.eval_builtin("expr_record"),
                        builder.record(entry("loc", loc(builder)), entry("entries", builder.use("payload_entries"))),
                    ),
                ),
            ),
        ),
        *target_builder.macro_types(
            builder,
            label,
            builder.field(builder.use("union"), "implement"),
            builder.record(
                entry("union", builder.lower(builder.use("declared_union_raw"))),
                entry("payloads", graft(builder, builder.use("payloads_code_value"))),
            ),
            "implemented_union",
            ["type", "ref"],
        ),
        builder.let(
            "implemented_union_make_value", field(builder, builder.use("implemented_union_record_fields"), "make")
        ),
        *const_argument(
            builder,
            label,
            builder.use("implemented_union_make_value"),
            ("keyed", "wrapper"),
            "implemented_union_make",
        ),
        builder.let(
            "dispatch_type",
            builder.if_else(
                builder.field(builder.use("any_drops"), "value"),
                builder.use("implemented_union_ref"),
                builder.use("declared_union_raw"),
            ),
        ),
        builder.let(
            "interface",
            builder.module_builder.as_(
                construct(
                    builder,
                    "interface_type",
                    entry("id", fresh_unique(builder)),
                    entry("names", builder.use("names")),
                    entry("selves", builder.use("selves")),
                    entry("union_type", builder.use("implemented_union_type")),
                    entry("raw", builder.use("declared_union_raw")),
                    entry("dispatch_type", builder.use("dispatch_type")),
                    entry("make", builder.use("implemented_union_make")),
                ),
                builder.module_builder.eval_type(),
            ),
        ),
        # One dispatch function per method over the union `union_value`: a match running the implementation's function
        # on the payload of the variant held.
        builder.let(
            "method_references",
            builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.types_lower_empty()),
        ),
        builder.foreach(
            builder.use("methods"),
            "method_entry",
            builder.sequence(
                builder.let("method_name", builder.field(builder.use("method_entry"), "key")),
                builder.let("cases", builder.list_new(builder.module_builder.builtin("types", "expr_match_branch"))),
                builder.foreach(
                    builder.use("names"),
                    "__name",
                    builder.sequence(
                        builder.let(
                            "function_wrapper",
                            builder.call_method(
                                builder.field(
                                    builder.call_method(builder.use("implementations"), "get", builder.use("__name")),
                                    "methods",
                                ),
                                "get",
                                builder.use("method_name"),
                            ),
                        ),
                        builder.push(
                            builder.use("cases"),
                            builder.call(
                                builder.eval_builtin("expr_match_branch"),
                                builder.record(
                                    entry("condition", key_stage(builder.use("__name"))),
                                    entry(
                                        "body",
                                        builder.stage(
                                            builder.return_(
                                                builder.call(
                                                    builder.lower(builder.use("function_wrapper")),
                                                    builder.use("payload"),
                                                )
                                            )
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.let(
                    "dispatch",
                    builder.call(
                        builder.lower(builder.field(builder.use("lib"), "host_function_dependency")),
                        builder.record(
                            entry(
                                "name",
                                # the prefix and separator are identifier bytes: one pass over the whole name
                                identifier_of(
                                    builder,
                                    builder.concatenate(
                                        builder.string("interface_"),
                                        target_builder.keys_joined(builder, builder.use("names"), "_"),
                                        builder.string("_"),
                                        target_builder.key_string(builder, builder.use("method_name")),
                                    ),
                                ),
                            ),
                            entry(
                                "parameters",
                                builder.list_new(builder.module_builder.types_string(), builder.string("union_value")),
                            ),
                            entry(
                                "type",
                                function_type_of(
                                    builder,
                                    builder.lower(builder.use("lib")),
                                    [builder.use("dispatch_type")],
                                    builder.field(builder.use("method_entry"), "value"),
                                ),
                            ),
                            entry(
                                "body",
                                builder.call(
                                    builder.eval_builtin("expr_seq"),
                                    builder.record(
                                        entry("loc", loc(builder)),
                                        entry(
                                            "exprs",
                                            builder.list_new(
                                                expr_type,
                                                builder.call(
                                                    builder.eval_builtin("expr_match"),
                                                    builder.record(
                                                        entry("loc", loc(builder)),
                                                        entry("base", builder.stage(builder.use("union_value"))),
                                                        entry("element_key", builder.stage(builder.string("payload"))),
                                                        entry("cases", builder.use("cases")),
                                                        entry("fallback", builder.option_none(expr_type)),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        entry("return_stop", builder.boolean(True)),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.call_method(
                    builder.use("method_references"),
                    "put",
                    builder.tuple(
                        builder.use("method_name"),
                        wrapper_data(
                            builder,
                            lower_wrapper(
                                builder,
                                construct(
                                    builder,
                                    "interface_method",
                                    entry("interface", builder.use("interface")),
                                    entry("key", builder.use("method_name")),
                                    entry("function", wrapper_data(builder, builder.use("dispatch"))),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        const_result(builder, ("type", builder.use("interface")), ("methods", builder.use("method_references"))),
    ]


def module(builder):
    target = TargetLlvm()
    statements = []
    target.imports(builder, statements, libraries=("union",))
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, statements)
    # the borrow machinery's cell-held bindings (lifetimes.atz, under borrows.py's names): a method call binds an
    # interface value for a borrowed dispatch
    statements.append(builder.let("lifetimes", builder.import_local("lifetimes", lifetimes.FILE_SYS)))
    bind_exports(builder, statements, builder.use("lifetimes"))
    statements.append(builder.let("definer", builder.define()))
    statements.append(builder.option_type_let())
    _objects(builder, statements)
    const_function(
        builder,
        statements,
        "declare_definition",
        "iface.declare",
        body(
            builder,
            *const_argument(builder, "iface.declare", argument(builder, "argument"), DECLARE_SPEC, "__argument"),
            *_declare_parts(builder),
        ),
        result=("record", [("type", "type"), ("methods", ("keyed", "wrapper"))]),
        argument_spec=DECLARE_SPEC,
    )
    statements.append(builder.finish(builder.use("definer")))
    statements.append(
        builder.return_(builder.record(entry("declare", builder.field(builder.use("declare_definition"), "func"))))
    )
    return statements
