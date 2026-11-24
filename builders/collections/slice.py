"""slice_llvm.atz: bounds-checked views over a run of elements.

`slice.type(element)` yields `{type, index, of}` for a constant element type `element` (which must have values.atz's
`size` aspect). A slice is the target's tuple `(ptr(element), usize)` (the data pointer and the length: `usize`, the
triple's) viewed as its own type, so it binds, is assigned, passed and returned exactly like that tuple; `(ptr, len) as
of` makes one (`of` is the constructing type; the cast's result is the slice type), and nothing else does: a pair never
coerces into a slice. On a slice value:
`len` and `data` are its parts (places; `data`'s places are plain places of the element type, so reading an element
that drops through it is the unsafe path); `at(i)` is the element's in-place use (through its type's element aspect,
values.atz's `element_aspect`: an owned type's is a mutable borrow); `sub((from, to))` is the sub-slice. Both trap
(`llvm.trap`) when the index or range is out of bounds, through the `slice_index` and
`slice_range` dependencies (`function_dependency`), which a module gets when its code first uses them; `index` is the
`slice_index` dependency's callable type, for other bounds-checked element access (vec's `at`). A slice never owns its
elements.
"""

from .. import target_builder

from ..core import values
from ..source_builder import entry
from ..target_builder import (
    TargetLlvm,
    tuple_elements,
    argument,
    aspect_call,
    and_bool,
    body,
    cast_to_panic,
    cast_value,
    const_eval_in,
    const_function,
    const_type_argument,
    code_value_has_value,
    define_interface,
    define_object,
    error_code_value,
    graft,
    handle_methods,
    handle_type,
    has_aspect,
    inner_field,
    int_type,
    is_equal,
    loc,
    construct,
    no_cast_to,
    ok_code_value,
    return_method,
    retag_values,
    self_type,
    staged_in,
    object_type,
    eval_type,
    type_description,
    type_can_cast_from,
    unwrap_code_value_method,
    xx,
)
from .vec import size_of

FILE = "slice_llvm.atz"

METHODS = ["at", "sub"]
# What a slice type carries: the element, pointer, usize and tuple types, the two checking dependencies (callable
# types) and the element size.
BASE = ["element", "pointer_element", "usize", "tuple_type", "index", "range", "element_size"]

# Stage depths, as in vec.py: dependency bodies are staged in the const function's host body, two below the module;
# the setup staged in the caller's context also sits two below the module.
BODY_MODULE = 2


def _tuple_argument(builder, i):
    return builder.call_method(builder.use("sub_arguments"), "get", builder.int_of(i))


def _index_body(builder, target):
    """slice_index(index, length) -> usize: `index` when index < length, else a trap."""
    module_depth = BODY_MODULE
    return builder.sequence(
        builder.if_only(
            builder.module_builder.operator_ge(builder.use("index"), builder.use("length")),
            target.trap(builder, module_depth),
        ),
        builder.return_(builder.use("index")),
    )


def _range_body(builder, target):
    """slice_range(from, to, length) -> usize: `to - from` when from <= to <= length, else a trap."""
    module_depth = BODY_MODULE
    return builder.sequence(
        builder.if_only(
            builder.module_builder.operator_lt(builder.use("to"), builder.use("from")),
            target.trap(builder, module_depth),
        ),
        builder.if_only(
            builder.module_builder.operator_gt(builder.use("to"), builder.use("length")),
            target.trap(builder, module_depth),
        ),
        builder.return_(builder.module_builder.operator_sub(builder.use("to"), builder.use("from"))),
    )


def _dependencies(builder, target, out):
    """In the const function's host body: the checking dependencies (constants from here on)."""
    for local_name, function_type_name, parameters, dependency_body in [
        ("index", "index_type", ("index", "length"), _index_body(builder, target)),
        ("range", "range_type", ("from", "to", "length"), _range_body(builder, target)),
    ]:
        out.append(
            builder.let(
                local_name,
                target_builder.function_dependency(
                    builder,
                    builder.lower(builder.field(builder.use("lib"), "host_function_dependency")),
                    builder.string("slice_" + local_name),
                    parameters,
                    builder.lower(builder.use(function_type_name)),
                    builder.stage(dependency_body),
                ),
            )
        )


def _setup(builder):
    """Staged in the caller's context: the slice type for `element` over the lowered dependencies and types."""
    out = []
    for name in BASE:
        out.append(builder.let(name, builder.lower(builder.use(name))))
    out.append(
        builder.return_(
            builder.record(
                entry("type", builder.lower(builder.use("slice_type"))),
                entry("index", builder.use("index")),
                entry("of", builder.lower(builder.use("of_type"))),
            )
        )
    )
    return builder.module_builder.sequence(out)


def _objects(builder, statements, target):
    # `index` and `range` are dependencies: their lowering wrappers.
    fields = [
        entry(
            field_name,
            (
                int_type(builder)
                if field_name == "element_size"
                else builder.module_builder.eval_value() if field_name in ("index", "range") else eval_type(builder)
            ),
        )
        for field_name in BASE
    ]

    # The parts: places over the receiver cast to the tuple (a handle casts to its representation).
    places = {
        "data": lambda self_as: builder.module_builder.field(self_as("tuple_type"), builder.number(0)),
        "len": lambda self_as: builder.module_builder.field(self_as("tuple_type"), builder.number(1)),
    }
    handle_type(
        builder,
        statements,
        "slice_handle",
        "slice_handle_interface",
        "slice",
        fields,
        places,
        METHODS,
        under="tuple_type",
        from_under=False,
        description_expression=builder.concatenate(
            builder.string("slice("), type_description(builder, inner_field(builder, "element")), builder.string(")")
        ),
        identity="element",
    )
    # `of`: the constructing type, the one way to make a slice from a (pointer, length) pair: casting the pair to it
    # yields the slice (the cast's result has the slice type, not `of`).
    define_interface(builder, statements, "slice_constructor_interface", entry("slice", eval_type(builder)))
    define_object(
        builder,
        statements,
        "slice_constructor",
        "slice constructor",
        builder.record(entry("slice", eval_type(builder))),
    )
    statements.append(
        builder.implement_interface(
            builder.use("slice_constructor"),
            object_type(builder, "slice_constructor_interface"),
            entry("slice", inner_field(builder, "slice")),
        )
    )
    self_type(
        builder,
        statements,
        "slice_constructor",
        builder.concatenate(
            builder.string("constructor of "), type_description(builder, inner_field(builder, "slice"))
        ),
        builder.module_builder.if_of([], builder.option_none(builder.module_builder.types_aspect())),
        body(
            builder,
            builder.return_(
                type_can_cast_from(
                    builder,
                    xx(builder),
                    loc(builder),
                    aspect_call(
                        builder, xx(builder), inner_field(builder, "slice"), "slice_handle_interface", "tuple_type"
                    ),
                    argument(builder, "source_type"),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "cv"))),
                return_method(builder, error_code_value(builder, loc(builder), "slice.of: the pair is missing")),
            ),
            builder.let(
                "tuple_type",
                aspect_call(
                    builder, xx(builder), inner_field(builder, "slice"), "slice_handle_interface", "tuple_type"
                ),
            ),
            builder.let(
                "tuple_value",
                unwrap_code_value_method(
                    builder,
                    cast_value(builder, xx(builder), loc(builder), builder.use("tuple_type"), argument(builder, "cv")),
                ),
            ),
            builder.return_(
                ok_code_value(builder, retag_values(builder, builder.use("tuple_value"), inner_field(builder, "slice")))
            ),
        ),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "slice_constructor_interface"),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "slice"),
                        aspect_call(
                            builder, xx(builder), argument(builder, "other"), "slice_constructor_interface", "slice"
                        ),
                    ),
                )
            ),
        ),
    )

    def tuple_value():
        return graft(builder, builder.use("tuple_value"))

    def data():
        return builder.module_builder.as_(
            builder.module_builder.field(tuple_value(), builder.number(0)),
            builder.lower(builder.use("pointer_element")),
        )

    def length():
        return builder.module_builder.field(tuple_value(), builder.number(1))

    def method_body(kind):
        if kind == "at":
            # the element's place, used through its type's element aspect (host: the code value itself)
            return unwrap_code_value_method(
                builder,
                builder.call(
                    builder.lower(builder.field(builder.use("values"), "element_use_function")),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry(
                            "cv",
                            staged_in(
                                builder,
                                target_builder.pointer_at(
                                    builder,
                                    data(),
                                    builder.call(
                                        builder.lower(builder.use("index")),
                                        builder.tuple(graft(builder, argument(builder, "argument")), length()),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            )
        if kind == "sub":
            # sub((from, to)): the arguments run once each; the range check traps before the pointer moves.
            return builder.module_builder.labeled(
                "sub",
                builder.sequence(
                    builder.let("from", graft(builder, _tuple_argument(builder, 0))),
                    builder.let("to", graft(builder, _tuple_argument(builder, 1))),
                    builder.let(
                        "count",
                        builder.call(
                            builder.lower(builder.use("range")),
                            builder.tuple(builder.use("from"), builder.use("to"), length()),
                        ),
                    ),
                    builder.module_builder.return_to(
                        "sub",
                        builder.module_builder.as_(
                            builder.tuple(
                                target.element_pointer(
                                    builder, data(), builder.use("from"), builder.lower(builder.use("pointer_element"))
                                ),
                                builder.use("count"),
                            ),
                            builder.lower(builder.use("constructor_type")),
                        ),
                    ),
                ),
            )
        raise AssertionError(kind)

    handle_methods(
        builder,
        statements,
        "slice_handle",
        "slice_handle_interface",
        fields,
        METHODS,
        method_body,
        host=("at",),
        prelude=lambda: [
            builder.let("tuple_value", retag_values(builder, builder.use("receiver"), builder.use("tuple_type"))),
            builder.let(
                "constructor_type",
                builder.module_builder.as_(
                    construct(builder, "slice_constructor", entry("slice", inner_field(builder, "handle_type"))),
                    eval_type(builder),
                ),
            ),
            builder.let("pointer_cast", builder.lower(builder.field(builder.use("lib"), "pointer_cast"))),
        ],
        method_prelude={
            "sub": tuple_elements(
                builder,
                "slice.sub: argument must be a tuple of 2 values",
                argument(builder, "argument"),
                "sub_arguments",
                2,
            )
        },
    )


def module(builder):
    target = TargetLlvm()
    statements = []
    target.imports(builder, statements)
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    statements.append(builder.let("definer", builder.define()))
    statements.append(builder.option_type_let())
    statements.append(builder.let("usize", builder.field(builder.use("lib"), "usize")))
    for name, count in [("index_type", 2), ("range_type", 3)]:
        statements.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("lib"), "function"),
                    builder.record(
                        entry("parameters", builder.tuple(*[builder.use("usize") for _ in range(count)])),
                        entry("return_type", builder.use("usize")),
                    ),
                ),
            )
        )
    _objects(builder, statements, target)
    parts = [
        builder.let("argument_value", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argument_value"))),
            return_method(builder, error_code_value(builder, loc(builder), "slice.type: argument has no value")),
        ),
        *const_type_argument(builder, "slice.type", builder.use("argument_value"), "element"),
        *size_of(builder, "slice.type", builder.use("element"), "element_size"),
    ]
    _dependencies(builder, target, parts)
    parts.append(builder.let("usize", builder.lower(builder.use("usize"))))
    parts.append(
        builder.let(
            "pointer_element",
            builder.call(builder.lower(builder.field(builder.use("lib"), "host_pointer")), builder.use("element")),
        )
    )
    parts.append(
        builder.let(
            "tuple_type",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "host_tuple")),
                builder.list_new(
                    builder.module_builder.eval_type(), builder.use("pointer_element"), builder.use("usize")
                ),
            ),
        )
    )
    # The slice type and its constructor's function value, made here (constants) for the setup to lower.
    parts.append(
        builder.let(
            "slice_type",
            builder.module_builder.as_(
                builder.call(
                    builder.lower(builder.field(builder.use("slice_handle"), "new")),
                    builder.record(*[entry(field_name, builder.use(field_name)) for field_name in BASE]),
                ),
                builder.module_builder.eval_type(),
            ),
        )
    )
    parts.append(
        builder.let(
            "of_type",
            builder.module_builder.as_(
                builder.call(
                    builder.lower(builder.field(builder.use("slice_constructor"), "new")),
                    builder.record(entry("slice", builder.use("slice_type"))),
                ),
                builder.module_builder.eval_type(),
            ),
        )
    )
    parts.append(
        builder.return_(
            builder.eresult_ok(
                builder.module_builder.types_code_value(),
                unwrap_code_value_method(
                    builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(_setup(builder)))
                ),
            )
        )
    )
    const_function(
        builder,
        statements,
        "slice_function",
        "slice.type",
        body(builder, *parts),
        result=("record", [("type", "type"), ("index", "wrapper"), ("of", "type")]),
        argument_spec="type",
    )
    statements.append(builder.finish(builder.use("definer")))
    statements.append(
        builder.return_(builder.record(entry("type", builder.field(builder.use("slice_function"), "func"))))
    )

    return statements
