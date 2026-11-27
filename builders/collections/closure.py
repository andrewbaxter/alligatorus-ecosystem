"""closure_llvm.atz: closures, as sugar over an object and a method: a heap record of
explicit captures (record_llvm.atz's machinery) behind a one-method interface (interface_llvm.atz).

`closure.callable({arg, ret})` declares the interface of callables taking `arg` and returning `ret` (one method,
`call`): `iface.declare`'s `{type, ref, mut}`. A module declares it once per signature, so every closure of that
signature is a value of the same type.

`closure.new({callable, capture: {name: type, ...}, body: stage(...)})` yields `{make}`: `make` is a constant
callable whose call `make({name: value, ...})` allocates the record (libc) holding the captures and yields
the owned callable value over it (`callable` is the owned callable type). `body` is the `call` method's body: it sees
`self`, the record as a handle whose fields are the captures (`self.name` reads and assigns the capture's place; a
capture whose type drops is held through its type's element aspect (values.atz's `element_aspect`, as record_llvm.atz
holds its fields): `make` moves it in (a temporary, or a binding: the default move), `self.name` is its in-place use (an
owned type's is a mutable borrow) and the closure's destroy drops it), and `arg` (absent for a `void` argument). The
body cannot see the enclosing function's locals: a capture is a value copied (or moved) into the record. Dropping the
owned callable value runs the closure's destroy: the dropping captures' drops, then the record's `free`. A closure
without captures has no record (a null object pointer).

`closure.of({callable, function})` yields `{make}` for a plain function `function` (a dependency, given as its type) of
type `fn([ptr(void), arg], ret)` (`fn([ptr(void)], ret)` for a `void` arg): `make(())` is an owned callable value over a
null object pointer with a no-op destroy; its receiver parameter is the null pointer.

`closure.callback_of(callable)`, for an owned callable value `callable` taken by move (a temporary: a binding is moved
out, `callback_of(binding.move())`; a reference or a borrow is refused: a callback outlives the scope that lends), is
the owned callback a WebIDL callback hook takes by move as its one argument (`hook(closure.callback_of(callable))`,
webidl_llvm.atz): an owned value over the target tuple `(call, object, destroy)` of the reference to its `call` function
(the vtable's first entry: the pointer to that function type, `ptr(fn([ptr(void), arg], ret))`, a table index on
wasm32), its object pointer (`ptr(void)`) and the reference to its destroy (the vtable's last entry,
`ptr(fn([ptr(void)], void))`). Dropping it unhooked destroys the closure; the hook moves it into the callback's handle,
whose release destroys it. The hook checks the reference's function type against the callback's signature.
"""

from .. import target_builder

from ..source_builder import entry
from ..target_builder import (
    function_dependency,
    argument_fields,
    code_value_has_value,
    argument,
    interface_call_no_argument,
    body,
    const_eval_in,
    const_function,
    convert,
    code_value_value_type,
    code_value_value,
    error_code_value,
    function_type_of,
    graft,
    has_aspect_type,
    inner_field,
    is_equal,
    loc,
    aspect_lookup,
    aspect_of_type,
    ok_code_value,
    return_method,
    staged_in,
    eval_type,
    type_description,
    lower_times,
    xx,
)
from . import interface, record
from .record import BODY_MODULE, allocate, type_argument

FILE = "closure_llvm.atz"


def _closure_constructors(builder, statements, target):
    """The callable constructor type `closure_constructor`, of the kinds `make` (the record, then the pair of its
    pointer and the vtable's address, as the callable type `raw`) and `of` (the pair over a null pointer).
    """

    def pair():
        return builder.module_builder.as_(
            builder.module_builder.as_(
                builder.tuple(
                    builder.module_builder.as_(
                        builder.use("__pointer"), builder.lower(inner_field(builder, "pointer_void"))
                    ),
                    builder.module_builder.as_(
                        builder.call(builder.lower(inner_field(builder, "vtable")), builder.tuple()),
                        builder.lower(inner_field(builder, "vtable_pointer_type")),
                    ),
                ),
                builder.lower(inner_field(builder, "pair_type")),
            ),
            builder.lower(inner_field(builder, "raw")),
        )

    make_statements = [
        *record.call_result_of(
            builder,
            "closure_call_result",
            staged_in(
                builder,
                builder.module_builder.labeled(
                    "method",
                    builder.sequence(
                        builder.let(
                            "__pointer", allocate(builder, target, builder.lower(inner_field(builder, "size")))
                        ),
                        builder.call(
                            builder.lower(inner_field(builder, "store")),
                            builder.tuple(builder.use("__pointer"), graft(builder, argument(builder, "argument"))),
                        ),
                        builder.module_builder.return_to("method", pair()),
                    ),
                ),
            ),
        )
    ]
    of_statements = [
        *record.call_result_of(
            builder,
            "closure_call_result",
            staged_in(
                builder,
                builder.module_builder.labeled(
                    "method",
                    builder.sequence(
                        builder.let("__pointer", target.null(builder, BODY_MODULE)),
                        builder.module_builder.return_to("method", pair()),
                    ),
                ),
            ),
        )
    ]
    # `vtable` (the vtable segment dependency) and `store` (the layout's constructor) are lowering wrappers.
    extra_fields = [
        ("raw", eval_type(builder)),
        ("vtable", builder.module_builder.eval_value()),
        ("vtable_pointer_type", eval_type(builder)),
        ("pair_type", eval_type(builder)),
        ("store", builder.module_builder.eval_value()),
    ]
    record.constructor_type(
        builder,
        statements,
        "closure_constructor",
        [("make", "closure constructor make"), ("of", "closure constructor of")],
        extra_fields,
        record.kind_dispatch(builder, [("make", make_statements)], of_statements),
    )


LAYOUT_FIELDS = ["raw", "store", "destroy"]
CALLABLE_TYPES = ["owned_callable_type", "raw", "method_argument_type", "method_result_type", "pair_type"]


def _callable_lets(builder):
    """Host statements binding the target types the constructors take and the owned and interface aspects
    (`owned_interface`, `interface_value_interface`) `_callable_part` reads."""
    return [
        *record.host_lets(builder),
        builder.let("vtable_pointer_type", builder.lower(builder.use("vtable_pointer_type"))),
        builder.let("owned_interface", builder.lower(builder.field(builder.use("destructor"), "owned_interface"))),
        builder.let(
            "interface_value_interface", builder.lower(builder.field(builder.use("iface"), "interface_value_interface"))
        ),
    ]


def _callable_function(builder, statements):
    """The host function `closure_callable_types({xx, loc, label, callable})`: the record of `CALLABLE_TYPES` of the
    code value `callable` (a const function's `callable` field): `owned_callable_type` (the owned callable type it
    holds), `raw` (its callable interface type), the method's `method_argument_type` and `method_result_type`, and
    `pair_type`; else an error (prefixed by `label`, the const function's name)."""
    statements.append(
        builder.let(
            "closure_callable_types_type",
            builder.record(*[entry(name, eval_type(builder)) for name in CALLABLE_TYPES]),
        )
    )
    result_inner = builder.lower(builder.use("closure_callable_types_type"))
    target_builder.function_definition(
        builder,
        statements,
        "closure",
        "closure_callable_types",
        builder.record(
            entry("xx", target_builder.xx_type(builder)),
            entry("loc", target_builder.loc_type(builder)),
            entry("label", builder.module_builder.types_string()),
            entry("callable", target_builder.code_value_type(builder)),
        ),
        builder.call(builder.module_builder.types_eresult(), builder.use("closure_callable_types_type")),
    )

    def callable_statements(label, fail):
        return [
            *type_argument(
                builder,
                label,
                argument(builder, "callable"),
                "owned_callable_type",
                fail,
            ),
            builder.if_only(
                builder.not_(
                    has_aspect_type(
                        builder, xx(builder), builder.use("owned_callable_type"), builder.use("owned_interface")
                    )
                ),
                fail(
                    builder.concatenate(
                        builder.string(label + ": callable must be the owned callable type, not "),
                        type_description(builder, builder.use("owned_callable_type")),
                    )
                ),
            ),
            builder.let(
                "raw",
                interface_call_no_argument(
                    builder,
                    builder.use("owned_interface"),
                    "under",
                    builder.field(
                        aspect_lookup(
                            builder, xx(builder), builder.use("owned_callable_type"), builder.use("owned_interface")
                        ),
                        "value",
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(
                    has_aspect_type(builder, xx(builder), builder.use("raw"), builder.use("interface_value_interface"))
                ),
                fail(
                    builder.concatenate(
                        builder.string(label + ": callable is not an interface: "),
                        type_description(builder, builder.use("raw")),
                    )
                ),
            ),
            builder.let(
                "methods",
                interface_call_no_argument(
                    builder,
                    builder.use("interface_value_interface"),
                    "methods",
                    aspect_of_type(builder, xx(builder), builder.use("raw"), builder.use("interface_value_interface")),
                ),
            ),
            builder.let("method_count", builder.record(entry("value", builder.int_of(0)))),
            builder.foreach(
                builder.use("methods"), "_", builder.increment(builder.field(builder.use("method_count"), "value"))
            ),
            builder.if_only(
                builder.not_(builder.equal(builder.field(builder.use("method_count"), "value"), builder.int_of(1))),
                fail(label + ": callable must have exactly one method, call"),
            ),
            builder.let("method", builder.call_method(builder.use("methods"), "get", builder.int_of(0))),
            builder.if_only(
                builder.not_(
                    target_builder.key_equals(
                        builder, builder.call_method(builder.use("method"), "key", builder.tuple()), "call"
                    )
                ),
                fail(label + ": callable's method must be call"),
            ),
            builder.let(
                "callable_types",
                builder.record(
                    entry("owned_callable_type", builder.use("owned_callable_type")),
                    entry("raw", builder.use("raw")),
                    entry("method_argument_type", builder.call_method(builder.use("method"), "arg", builder.tuple())),
                    entry("method_result_type", builder.call_method(builder.use("method"), "ret", builder.tuple())),
                    entry(
                        "pair_type",
                        interface_call_no_argument(
                            builder,
                            builder.use("interface_value_interface"),
                            "pair_type",
                            aspect_of_type(
                                builder, xx(builder), builder.use("raw"), builder.use("interface_value_interface")
                            ),
                        ),
                    ),
                ),
            ),
        ]

    target_builder.function_implementation(
        builder,
        statements,
        "closure_callable_types",
        body(
            builder,
            builder.let("owned_interface", builder.lower(builder.field(builder.use("destructor"), "owned_interface"))),
            builder.let(
                "interface_value_interface",
                builder.lower(builder.field(builder.use("iface"), "interface_value_interface")),
            ),
            *callable_statements("", record.labeled_fail(builder, result_inner)),
            builder.return_(builder.eresult_ok(result_inner, builder.use("callable_types"))),
        ),
    )


def _callable_part(builder, label, collector):
    """The statement binding `callable_types_option` to an option (none when it failed, its errors added to the
    expr_err list `collector`) of the record of `CALLABLE_TYPES` of the argument's `callable`
    (`closure_callable_types`).
    """
    return target_builder.part_option(
        builder,
        collector,
        "callable_types",
        builder.lower(builder.use("closure_callable_types_type")),
        lambda fail: [
            builder.let(
                "callable_code_value",
                target_builder.unwrap_or(
                    builder, builder.call_method(builder.use("fields"), "get", builder.string("callable")), fail
                ),
            ),
            builder.let(
                "callable_types",
                target_builder.unwrap_or(
                    builder,
                    builder.call(
                        builder.lower(builder.use("closure_callable_types")),
                        builder.record(
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry("label", builder.string(label)),
                            entry("callable", builder.use("callable_code_value")),
                        ),
                    ),
                    fail,
                ),
            ),
        ],
    )


def _callable_bind(builder):
    """Host statements after `_callable_part` passed: `CALLABLE_TYPES` bound, `adopting_type` (the callable's adopting
    type) and `no_argument`."""
    return [
        *[
            builder.let(name, builder.field(builder.field(builder.use("callable_types_option"), "value"), name))
            for name in CALLABLE_TYPES
        ],
        builder.let(
            "adopting_type",
            builder.call(
                builder.lower(builder.field(builder.use("destructor"), "adopt")), builder.use("owned_callable_type")
            ),
        ),
        builder.let(
            "no_argument",
            is_equal(builder, xx(builder), builder.use("method_argument_type"), builder.lower(builder.use("void"))),
        ),
    ]


def _owning_constructor(builder, constructor, call_dependency, destroy_dependency):
    """Host expression: the owning constructor type (destructor.owning_of over the callable's adopting type) of the
    constructor `constructor` (`make` or `of`) over the vtable of the two dependency types (the call first, the destroy
    last) and the host's record and callable types."""
    keys = [
        builder.call(
            builder.lower(builder.field(builder.use("lib"), "dependency_key")),
            builder.record(entry("dependency", dependency)),
        )
        for dependency in [call_dependency, destroy_dependency]
    ]
    vtable = interface.vtable(
        builder,
        "closure_vtable",
        builder.use("pointer_void"),
        builder.list_new(builder.lower(builder.field(builder.use("lib"), "function_key_type")), *keys),
    )
    # The constructor as host code holds it: its lowering wrapper.
    inner = target_builder.lower_wrapper(
        builder,
        builder.call(
            builder.lower(builder.field(builder.use("closure_constructor"), "new")),
            builder.record(
                record.kind_entry(builder, constructor),
                entry("size", builder.use("size")),
                entry("record_handle", builder.use("record_handle_type")),
                *[
                    entry(field_name, builder.use(field_name))
                    for field_name in ["pointer_void", "vtable_pointer_type", "raw", "pair_type", "store"]
                ],
                entry("vtable", vtable),
            ),
        ),
    )
    return builder.call(
        builder.lower(builder.field(builder.use("destructor"), "owning_of")),
        builder.record(entry("own", builder.use("adopting_type")), entry("new", inner)),
    )


def _destroy_dependency(builder, name, body_expression):
    """Host expression: the destroy dependency over the record handle type `record_handle_type` running the staged body
    `body_expression` (a `types.expr` host value)."""
    return function_dependency(
        builder,
        builder.lower(builder.field(builder.use("lib"), "host_function_dependency")),
        builder.string(name),
        ["self"],
        function_type_of(
            builder,
            builder.lower(builder.use("lib")),
            [builder.use("record_handle_type")],
            builder.lower(builder.use("void")),
        ),
        body_expression,
    )


def _layout_macro(builder, label, fields_expression, fail):
    """Host statements laying out the captures' record `fields_expression` (a staged record of types) as the struct
    `llvm.record(fields)` through `record.over` (record_llvm.atz), its errors leaving by `fail`: bind `layout_raw` (the
    handle type), `layout_store` (the store constructor) and `layout_destroy` (the record's staged destroy body)."""
    return [
        builder.let(
            "layout_code_value",
            target_builder.unwrap_or(
                builder,
                target_builder.macro_result(
                    builder,
                    builder.field(builder.use("record"), "over"),
                    builder.call(
                        lower_times(builder, builder.field(builder.use("lib"), "record"), BODY_MODULE),
                        fields_expression,
                    ),
                ),
                fail,
            ),
        ),
        builder.let(
            "layout_fields",
            target_builder.unwrap_or(
                builder,
                builder.call(
                    builder.lower(builder.use("closure_layout_fields")),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("label", builder.string(label)),
                        entry("layout", builder.use("layout_code_value")),
                    ),
                ),
                fail,
            ),
        ),
        *[builder.let("layout_" + name, builder.field(builder.use("layout_fields"), name)) for name in LAYOUT_FIELDS],
    ]


def _layout_function(builder, statements):
    """The host function `closure_layout_fields({xx, loc, label, layout})`: the fields of `record.over`'s result, the
    code value `layout`: `raw` (the handle type), `store` (the store constructor) and `destroy` (the record's staged
    destroy body), as a `closure_layout_type`; else an error (prefixed by `label`, the const function's name)."""
    statements.append(
        builder.let(
            "closure_layout_type",
            builder.record(
                entry("raw", eval_type(builder)),
                entry("store", builder.module_builder.eval_value()),
                entry("destroy", builder.module_builder.eval_value()),
            ),
        )
    )
    result_inner = builder.lower(builder.use("closure_layout_type"))
    target_builder.function_definition(
        builder,
        statements,
        "closure",
        "closure_layout_fields",
        builder.record(
            entry("xx", target_builder.xx_type(builder)),
            entry("loc", target_builder.loc_type(builder)),
            entry("label", builder.module_builder.types_string()),
            entry("layout", target_builder.code_value_type(builder)),
        ),
        builder.call(builder.module_builder.types_eresult(), builder.use("closure_layout_type")),
    )
    target_builder.function_implementation(
        builder,
        statements,
        "closure_layout_fields",
        body(
            builder,
            builder.let("layout_code_value", argument(builder, "layout")),
            *target_builder.macro_fields(
                builder, "", "layout", ["raw"], ["store", "destroy"], record.labeled_fail(builder, result_inner)
            ),
            builder.return_(
                builder.eresult_ok(
                    result_inner,
                    builder.record(*[entry(name, builder.use("layout_" + name)) for name in LAYOUT_FIELDS]),
                )
            ),
        ),
    )


def _layout_rest(builder):
    """Host statements over `_layout_macro`'s bindings: `record_handle_type` (the handle type), `size`, `store` and
    `destroy_body` (a `types.expr`)."""
    return [
        builder.let("record_handle_type", builder.use("layout_raw")),
        builder.let("store", builder.use("layout_store")),
        builder.let("record_handle_interface", builder.lower(builder.use("handle_interface"))),
        builder.let(
            "size",
            interface_call_no_argument(
                builder,
                builder.use("record_handle_interface"),
                "size",
                aspect_of_type(
                    builder, xx(builder), builder.use("record_handle_type"), builder.use("record_handle_interface")
                ),
            ),
        ),
        builder.let("destroy_body", builder.call(builder.eval_builtin("expr_cell"), builder.use("layout_destroy"))),
    ]


def _callable(builder, statements):
    """`closure.callable`: `iface.declare` of the one method `call`."""
    parts = []
    parts += argument_fields(builder, "closure.callable", "fields")
    # the argument and result types: the errors of both together
    parts.append(target_builder.gather_let(builder, "__callable_errors"))
    for name, bind in [("arg", "argument_type"), ("ret", "result_type")]:
        parts.append(
            target_builder.part_option(
                builder,
                "__callable_errors",
                bind,
                eval_type(builder),
                lambda fail, name=name, bind=bind: type_argument(
                    builder,
                    "closure.callable",
                    target_builder.unwrap_or(
                        builder, builder.call_method(builder.use("fields"), "get", builder.string(name)), fail
                    ),
                    bind,
                    fail,
                ),
            )
        )
    parts.append(target_builder.fail_gathered(builder, "__callable_errors", target_builder.fail_return(builder)))
    parts += [target_builder.part_value(builder, "argument_type"), target_builder.part_value(builder, "result_type")]
    parts.append(
        builder.return_(
            const_eval_in(
                builder,
                xx(builder),
                loc(builder),
                builder.stage(
                    builder.call(
                        lower_times(builder, builder.field(builder.use("iface"), "declare"), BODY_MODULE),
                        builder.record(
                            entry(
                                "methods",
                                builder.record(
                                    entry(
                                        "call",
                                        builder.record(
                                            entry("arg", builder.lower(builder.use("argument_type"))),
                                            entry("ret", builder.lower(builder.use("result_type"))),
                                            entry("self", builder.string("mut")),
                                        ),
                                    )
                                ),
                            )
                        ),
                    )
                ),
            )
        )
    )
    const_function(
        builder,
        statements,
        "callable_definition",
        "closure.callable",
        body(builder, *parts),
        result=target_builder.owner_result(),
        argument_spec=("record", [("arg", "type"), ("ret", "type")]),
    )


def _new(builder, statements):
    """`closure.new`: the captures' record, the destroy dependency, and (in the staged result, where the body's
    stage is a value) the call dependency over the body, the vtable and the `make` constructor.
    """
    parts = []
    parts += argument_fields(builder, "closure.new", "fields")
    parts += _callable_lets(builder)
    # the callable, the captures' layout and the body: the errors of all of them together
    parts.append(target_builder.gather_let(builder, "__new_errors"))
    parts.append(_callable_part(builder, "closure.new", "__new_errors"))
    parts.append(
        target_builder.part_option(
            builder,
            "__new_errors",
            "layout",
            builder.lower(builder.use("closure_layout_type")),
            lambda fail: [
                builder.let(
                    "capture_code_value",
                    target_builder.unwrap_or(
                        builder, builder.call_method(builder.use("fields"), "get", builder.string("capture")), fail
                    ),
                ),
                *_layout_macro(builder, "closure.new", graft(builder, builder.use("capture_code_value")), fail),
                builder.let("layout", builder.use("layout_fields")),
            ],
        )
    )
    parts.append(
        target_builder.part_option(
            builder,
            "__new_errors",
            "body_code_value",
            target_builder.code_value_type(builder),
            lambda fail: [
                builder.let(
                    "body_code_value",
                    target_builder.unwrap_or(
                        builder, builder.call_method(builder.use("fields"), "get", builder.string("body")), fail
                    ),
                ),
                builder.if_only(
                    builder.not_(
                        target_builder.type_can_cast_from(
                            builder,
                            xx(builder),
                            loc(builder),
                            builder.module_builder.types_expr(),
                            code_value_value_type(builder, builder.use("body_code_value")),
                        )
                    ),
                    fail("closure.new: body must be a staged body"),
                ),
            ],
        )
    )
    parts.append(target_builder.fail_gathered(builder, "__new_errors", target_builder.fail_return(builder)))
    parts += _callable_bind(builder)
    parts += [
        builder.let(
            "layout_" + field_name, builder.field(builder.field(builder.use("layout_option"), "value"), field_name)
        )
        for field_name in ["raw", "store", "destroy"]
    ]
    parts += _layout_rest(builder)
    parts.append(target_builder.part_value(builder, "body_code_value"))
    parts.append(
        builder.let(
            "call_type",
            builder.if_else(
                builder.use("no_argument"),
                function_type_of(
                    builder,
                    builder.lower(builder.use("lib")),
                    [builder.use("record_handle_type")],
                    builder.use("method_result_type"),
                ),
                function_type_of(
                    builder,
                    builder.lower(builder.use("lib")),
                    [builder.use("record_handle_type"), builder.use("method_argument_type")],
                    builder.use("method_result_type"),
                ),
            ),
        )
    )
    parts.append(builder.let("destroy", _destroy_dependency(builder, "closure_destroy", builder.use("destroy_body"))))
    parts.append(
        builder.let(
            "__call_dependency",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "host_function_dependency")),
                builder.record(
                    entry("name", builder.string("closure_call")),
                    entry(
                        "parameters",
                        builder.if_else(
                            builder.use("no_argument"),
                            builder.list_new(builder.module_builder.types_string(), builder.string("self")),
                            builder.list_new(
                                builder.module_builder.types_string(), builder.string("self"), builder.string("arg")
                            ),
                        ),
                    ),
                    entry("type", builder.use("call_type")),
                    entry(
                        "body",
                        builder.call(
                            builder.eval_builtin("expr_cell"), code_value_value(builder, builder.use("body_code_value"))
                        ),
                    ),
                ),
            ),
        )
    )
    parts.append(
        target_builder.const_result(
            builder,
            ("make", _owning_constructor(builder, "make", builder.use("__call_dependency"), builder.use("destroy"))),
        )
    )
    const_function(
        builder,
        statements,
        "new_definition",
        "closure.new",
        body(builder, *parts),
        result=("record", [("make", "wrapper")]),
        argument_spec=(
            "record",
            [("callable", "type"), ("capture", ("keyed", "type")), ("body", "expr")],
        ),
    )


def _of(builder, statements):
    """`closure.of`: a vtable over the plain function (checked against the callable's signature) and a no-op
    destroy; `make(())` yields the value."""
    parts = []
    parts += argument_fields(builder, "closure.of", "fields")
    parts += _callable_lets(builder)
    # the callable and the function: the errors of both together
    parts.append(target_builder.gather_let(builder, "__of_errors"))
    parts.append(_callable_part(builder, "closure.of", "__of_errors"))
    parts.append(
        target_builder.part_option(
            builder,
            "__of_errors",
            "function_wrapper",
            builder.module_builder.eval_value(),
            lambda fail: [
                builder.let(
                    "function_code_value",
                    target_builder.unwrap_or(
                        builder, builder.call_method(builder.use("fields"), "get", builder.string("function")), fail
                    ),
                ),
                *target_builder.const_argument(
                    builder, "closure.of", builder.use("function_code_value"), "wrapper", "function_wrapper", fail=fail
                ),
            ],
        )
    )
    parts.append(target_builder.fail_gathered(builder, "__of_errors", target_builder.fail_return(builder)))
    parts += _callable_bind(builder)
    parts.append(target_builder.part_value(builder, "function_wrapper"))
    parts.append(
        builder.let(
            "function_key",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "dependency_key")),
                builder.record(entry("dependency", builder.use("function_wrapper"))),
            ),
        )
    )
    parts.append(
        builder.let(
            "key_function_type",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "key_function")),
                builder.record(entry("xx", xx(builder)), entry("key", builder.use("function_key"))),
            ),
        )
    )
    parts.append(
        builder.let(
            "expected",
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
        )
    )
    parts.append(
        builder.if_only(
            builder.not_(is_equal(builder, xx(builder), builder.use("key_function_type"), builder.use("expected"))),
            return_method(
                builder,
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("closure.of: fn has type "),
                        type_description(builder, builder.use("key_function_type")),
                        builder.string(", not "),
                        type_description(builder, builder.use("expected")),
                    ),
                ),
            ),
        )
    )
    # the static function's record type: no fields, no storage
    parts += _layout_macro(builder, "closure.of", builder.record(), target_builder.fail_return(builder))
    parts += _layout_rest(builder)
    parts.append(
        builder.let(
            "noop_type",
            function_type_of(
                builder,
                builder.lower(builder.use("lib")),
                [builder.use("pointer_void")],
                builder.lower(builder.use("void")),
            ),
        )
    )
    parts.append(
        builder.let(
            "__destroy_dependency",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "host_function_dependency")),
                builder.record(
                    entry("name", builder.string("closure_noop")),
                    entry(
                        "parameters", builder.list_new(builder.module_builder.types_string(), builder.string("object"))
                    ),
                    entry("type", builder.use("noop_type")),
                    entry("body", builder.stage(builder.sequence())),
                ),
            ),
        )
    )
    parts.append(
        target_builder.const_result(
            builder,
            (
                "make",
                _owning_constructor(
                    builder, "of", builder.use("function_wrapper"), builder.use("__destroy_dependency")
                ),
            ),
        )
    )
    const_function(
        builder,
        statements,
        "of_definition",
        "closure.of",
        body(builder, *parts),
        result=("record", [("make", "wrapper")]),
        argument_spec=("record", [("callable", "type"), ("function", "wrapper")]),
    )


def _callback_of(builder, statements):
    """`closure.callback_of`: the owned callable temporary taken by move (its pair), as the owned
    callback over the triple of the reference to its `call` function (its vtable's first entry, a retag of the
    function pointer to the pointer to the call's function type), its object pointer and the reference to its destroy
    (the vtable's last entry); dropping it destroys the object."""
    parts = []
    parts.append(builder.let("argument_value", argument(builder, "argument")))
    parts.append(
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argument_value"))),
            return_method(
                builder, error_code_value(builder, loc(builder), "closure.callback_of: argument has no value")
            ),
        )
    )
    parts.append(builder.let("owned_callable_type", code_value_value_type(builder, builder.use("argument_value"))))
    parts.append(
        builder.let(
            "interface_value_interface", builder.lower(builder.field(builder.use("iface"), "interface_value_interface"))
        )
    )
    parts.append(
        builder.let("owned_interface", builder.lower(builder.field(builder.use("destructor"), "owned_interface")))
    )

    def not_callable():
        return return_method(
            builder,
            error_code_value(
                builder,
                loc(builder),
                builder.concatenate(
                    builder.string("closure.callback_of: not an owned callable: "),
                    type_description(builder, builder.use("owned_callable_type")),
                ),
            ),
        )

    parts.append(
        builder.if_only(
            builder.not_(
                has_aspect_type(
                    builder, xx(builder), builder.use("owned_callable_type"), builder.use("owned_interface")
                )
            ),
            not_callable(),
        )
    )
    # the callable's interface type: what the owned value is over
    parts.append(
        builder.let(
            "raw",
            interface_call_no_argument(
                builder,
                builder.use("owned_interface"),
                "under",
                aspect_of_type(
                    builder, xx(builder), builder.use("owned_callable_type"), builder.use("owned_interface")
                ),
            ),
        ),
    )
    parts.append(
        builder.if_only(
            builder.not_(
                has_aspect_type(builder, xx(builder), builder.use("raw"), builder.use("interface_value_interface"))
            ),
            not_callable(),
        )
    )
    for name in ["pair_type", "pointer_void", "methods"]:
        parts.append(
            builder.let(
                name,
                interface_call_no_argument(
                    builder,
                    builder.use("interface_value_interface"),
                    name,
                    aspect_of_type(builder, xx(builder), builder.use("raw"), builder.use("interface_value_interface")),
                ),
            )
        )
    parts.append(builder.let("method", builder.call_method(builder.use("methods"), "get", builder.int_of(0))))
    parts.append(
        builder.let("method_argument_type", builder.call_method(builder.use("method"), "arg", builder.tuple()))
    )
    parts.append(builder.let("method_result_type", builder.call_method(builder.use("method"), "ret", builder.tuple())))
    parts.append(
        builder.let(
            "call_type",
            builder.if_else(
                is_equal(builder, xx(builder), builder.use("method_argument_type"), builder.lower(builder.use("void"))),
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
        )
    )
    parts.append(
        builder.let(
            "call_reference_type",
            builder.call(builder.lower(builder.field(builder.use("lib"), "host_pointer")), builder.use("call_type")),
        )
    )
    parts.append(
        builder.let(
            "destroy_function_type",
            function_type_of(
                builder,
                builder.lower(builder.use("lib")),
                [builder.use("pointer_void")],
                builder.lower(builder.use("void")),
            ),
        )
    )
    parts.append(
        builder.let(
            "destroy_reference_type",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "host_pointer")), builder.use("destroy_function_type")
            ),
        )
    )
    parts.append(
        builder.let(
            "triple_type",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "host_tuple")),
                builder.list_new(
                    builder.module_builder.eval_type(),
                    builder.use("call_reference_type"),
                    builder.use("pointer_void"),
                    builder.use("destroy_reference_type"),
                ),
            ),
        )
    )

    def cast(name, value, to):
        return convert(builder, lower_times(builder, builder.field(builder.use("lib"), name), BODY_MODULE), value, to)

    # the owned callback: its destroy calls the closure's destroy on the object
    parts.append(
        builder.let(
            "owned_callback",
            builder.call(
                builder.lower(builder.field(builder.use("destructor"), "owned_of")),
                builder.record(
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("elements", builder.list_new(eval_type(builder))),
                    entry("under", builder.use("triple_type")),
                    entry(
                        "destroy",
                        builder.stage(
                            builder.call(
                                cast(
                                    "pointer_to_function",
                                    cast(
                                        "pointer_cast",
                                        builder.module_builder.field(builder.use("self"), builder.number(2)),
                                        builder.lower(builder.use("pointer_void")),
                                    ),
                                    builder.lower(builder.use("destroy_function_type")),
                                ),
                                builder.module_builder.field(builder.use("self"), builder.number(1)),
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    # the destroy's vtable entry: after the methods'
    parts.append(target_builder.count_let(builder, "method_count"))
    parts.append(target_builder.count_loop(builder, "method_count", builder.use("methods")))
    parts.append(
        builder.return_(
            ok_code_value(
                builder,
                staged_in(
                    builder,
                    builder.module_builder.labeled(
                        "callback",
                        builder.sequence(
                            builder.let("__owned", graft(builder, builder.use("argument_value"))),
                            builder.let(
                                "__forgotten",
                                builder.module_builder.as_(
                                    target_builder.sys_forget(
                                        builder,
                                        builder.use("__owned"),
                                        lower_times(
                                            builder, builder.field(builder.use("destructor"), "forget_key"), BODY_MODULE
                                        ),
                                    ),
                                    builder.lower(builder.use("pair_type")),
                                ),
                            ),
                            builder.module_builder.return_to(
                                "callback",
                                builder.module_builder.as_(
                                    builder.module_builder.as_(
                                        builder.tuple(
                                            cast(
                                                "pointer_cast",
                                                target_builder.pointer_at(
                                                    builder,
                                                    builder.module_builder.field(
                                                        builder.use("__forgotten"), builder.number(1)
                                                    ),
                                                    builder.number(0),
                                                ),
                                                builder.lower(builder.use("call_reference_type")),
                                            ),
                                            builder.module_builder.field(builder.use("__forgotten"), builder.number(0)),
                                            cast(
                                                "pointer_cast",
                                                target_builder.pointer_at(
                                                    builder,
                                                    builder.module_builder.field(
                                                        builder.use("__forgotten"), builder.number(1)
                                                    ),
                                                    builder.lower(builder.field(builder.use("method_count"), "value")),
                                                ),
                                                builder.lower(builder.use("destroy_reference_type")),
                                            ),
                                        ),
                                        builder.lower(builder.use("triple_type")),
                                    ),
                                    builder.lower(builder.field(builder.use("owned_callback"), "own")),
                                ),
                            ),
                        ),
                    ),
                ),
            )
        )
    )
    const_function(builder, statements, "callback_of_definition", "closure.callback_of", body(builder, *parts))


def module(builder):
    target = target_builder.TargetLlvm()
    statements = []
    record.module_lets(builder, statements, target)
    statements.append(builder.let("iface", builder.import_local("iface", interface.FILE)))
    statements.append(builder.let("record", builder.import_local("record", record.FILE)))
    statements.append(builder.let("handle_interface", builder.field(builder.use("record"), "handle_interface")))
    statements.append(builder.let("vtable_pointer_type", interface.vtable_pointer_type(builder)))
    statements.append(
        builder.let(
            "pair_type",
            builder.call(
                builder.field(builder.use("lib"), "tuple"),
                builder.tuple(builder.use("pointer_void"), builder.use("vtable_pointer_type")),
            ),
        )
    )
    record.call_result_function(builder, statements, "closure", "closure_call_result")
    _closure_constructors(builder, statements, target)
    _callable_function(builder, statements)
    _layout_function(builder, statements)
    _callable(builder, statements)
    _new(builder, statements)
    _of(builder, statements)
    _callback_of(builder, statements)
    statements.append(builder.finish(builder.use("definer")))
    names = ["callable", "new", "of", "callback_of"]
    statements.append(
        builder.return_(
            builder.record(*[entry(name, builder.field(builder.use(name + "_definition"), "func")) for name in names])
        )
    )

    return statements
