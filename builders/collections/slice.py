"""slice-llvm.atz: bounds-checked views over a run of elements.

`slice.type(elem)` yields `{type, idx, of}` for a constant element type `elem` (which must have values.atz's `size`
aspect). A slice is the target's tuple `(ptr(elem), usize)` (the data pointer and the length: `usize`, the triple's)
viewed as its own type, so it binds, is assigned, passed and returned exactly like that tuple; `(ptr, len) as of` makes
one (`of` is the constructing type; the cast's result is the slice type), and nothing else does: a pair never coerces
into a slice. On a slice value:
`len` and `data` are its parts (places; `data`'s places are plain places of the element type, so reading an element
that drops through it is the unsafe path); `at(i)` is the element's in-place use (through its type's element aspect,
values.atz's `elem_i`: an owned type's is a mutable borrow); `sub((from, to))` is the sub-slice. Both trap
(`llvm.trap`) when the index or range is out of bounds, through the `slice_idx` and
`slice_range` dependencies (`func_dep`), which a module gets when its code first uses them; `idx` is the
`slice_idx` dependency's callable type, for other bounds-checked element access (vec's `at`). A slice never owns its
elements.
"""

from .. import target_mb as tm

from ..core import values
from ..eco_mb import entry
from ..target_mb import (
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

FILE = "slice-llvm.atz"

METHODS = ["at", "sub"]
# What a slice type carries: the element, pointer, usize and tuple types, the two checking dependencies (callable
# types) and the element size.
BASE = ["elem", "pelem", "usize", "pt", "idx", "range", "elem_size"]

# Stage depths, as in vec.py: dependency bodies are staged in the const function's host body, two below the module;
# the setup staged in the caller's context also sits two below the module.
BODY_MODULE = 2


def _tuple_argument(builder, i):
    return builder.call_method(builder.use("args"), "get", builder.int_of(i))


def _index_body(builder, target):
    """slice_idx(i, len) -> usize: `i` when i < len, else a trap."""
    module_depth = BODY_MODULE
    return builder.sequence(
        builder.if_only(
            builder.module_builder.operator_ge(builder.use("i"), builder.use("len")), target.trap(builder, module_depth)
        ),
        builder.return_(builder.use("i")),
    )


def _range_body(builder, target):
    """slice_range(from, to, len) -> usize: `to - from` when from <= to <= len, else a trap."""
    module_depth = BODY_MODULE
    return builder.sequence(
        builder.if_only(
            builder.module_builder.operator_lt(builder.use("to"), builder.use("from")),
            target.trap(builder, module_depth),
        ),
        builder.if_only(
            builder.module_builder.operator_gt(builder.use("to"), builder.use("len")),
            target.trap(builder, module_depth),
        ),
        builder.return_(builder.module_builder.operator_sub(builder.use("to"), builder.use("from"))),
    )


def _dependencies(builder, target, out):
    """In the const function's host body: the checking dependencies (constants from here on)."""
    for local_name, function_type_name, parameters, dependency_body in [
        ("idx", "idx_t", ("i", "len"), _index_body(builder, target)),
        ("range", "range_t", ("from", "to", "len"), _range_body(builder, target)),
    ]:
        out.append(
            builder.let(
                local_name,
                tm.function_dependency(
                    builder,
                    builder.lower(builder.field(builder.use("lib"), "h_func_dep")),
                    builder.string("slice_" + local_name),
                    parameters,
                    builder.lower(builder.use(function_type_name)),
                    builder.stage(dependency_body),
                ),
            )
        )


def _setup(builder):
    """Staged in the caller's context: the slice type for `elem` over the lowered dependencies and types."""
    out = []
    for name in BASE:
        out.append(builder.let(name, builder.lower(builder.use(name))))
    out.append(
        builder.return_(
            builder.record(
                entry("type", builder.lower(builder.use("sl_t"))),
                entry("idx", builder.use("idx")),
                entry("of", builder.lower(builder.use("of_t"))),
            )
        )
    )
    return builder.module_builder.sequence(out)


def _objects(builder, statements, target):
    # `idx` and `range` are dependencies: their lowering wrappers.
    fields = [
        entry(
            field_name,
            (
                int_type(builder)
                if field_name == "elem_size"
                else builder.module_builder.eval_value() if field_name in ("idx", "range") else eval_type(builder)
            ),
        )
        for field_name in BASE
    ]

    # The parts: places over the receiver cast to the tuple (a handle casts to its representation).
    places = {
        "data": lambda self_as: builder.module_builder.field(self_as("pt"), builder.number(0)),
        "len": lambda self_as: builder.module_builder.field(self_as("pt"), builder.number(1)),
    }
    handle_type(
        builder,
        statements,
        "sl",
        "sl_m",
        "slice",
        fields,
        places,
        METHODS,
        under="pt",
        from_under=False,
        description_expression=builder.concatenate(
            builder.string("slice("), type_description(builder, inner_field(builder, "elem")), builder.string(")")
        ),
        identity="elem",
    )
    # `of`: the constructing type, the one way to make a slice from a (pointer, length) pair: casting the pair to it
    # yields the slice (the cast's result has the slice type, not `of`).
    define_interface(builder, statements, "slof_m", entry("sl", eval_type(builder)))
    define_object(builder, statements, "slof", "slice constructor", builder.record(entry("sl", eval_type(builder))))
    statements.append(
        builder.implement_interface(
            builder.use("slof"), object_type(builder, "slof_m"), entry("sl", inner_field(builder, "sl"))
        )
    )
    self_type(
        builder,
        statements,
        "slof",
        builder.concatenate(builder.string("constructor of "), type_description(builder, inner_field(builder, "sl"))),
        builder.module_builder.if_of([], builder.option_none(builder.module_builder.types_aspect())),
        body(
            builder,
            builder.return_(
                type_can_cast_from(
                    builder,
                    xx(builder),
                    loc(builder),
                    aspect_call(builder, xx(builder), inner_field(builder, "sl"), "sl_m", "pt"),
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
            builder.let("pt", aspect_call(builder, xx(builder), inner_field(builder, "sl"), "sl_m", "pt")),
            builder.let(
                "tv",
                unwrap_code_value_method(
                    builder, cast_value(builder, xx(builder), loc(builder), builder.use("pt"), argument(builder, "cv"))
                ),
            ),
            builder.return_(
                ok_code_value(builder, retag_values(builder, builder.use("tv"), inner_field(builder, "sl")))
            ),
        ),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "slof_m"),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "sl"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "slof_m", "sl"),
                    ),
                )
            ),
        ),
    )

    def tuple_value():
        return graft(builder, builder.use("tv"))

    def data():
        return builder.module_builder.as_(
            builder.module_builder.field(tuple_value(), builder.number(0)), builder.lower(builder.use("pelem"))
        )

    def length():
        return builder.module_builder.field(tuple_value(), builder.number(1))

    def method_body(kind):
        if kind == "at":
            # the element's place, used through its type's element aspect (host: the code value itself)
            return unwrap_code_value_method(
                builder,
                builder.call(
                    builder.lower(builder.field(builder.use("values"), "elem_use_fn")),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry(
                            "cv",
                            staged_in(
                                builder,
                                tm.pointer_at(
                                    builder,
                                    data(),
                                    builder.call(
                                        builder.lower(builder.use("idx")),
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
                        "n",
                        builder.call(
                            builder.lower(builder.use("range")),
                            builder.tuple(builder.use("from"), builder.use("to"), length()),
                        ),
                    ),
                    builder.module_builder.return_to(
                        "sub",
                        builder.module_builder.as_(
                            builder.tuple(
                                target.elem_ptr(
                                    builder, data(), builder.use("from"), builder.lower(builder.use("pelem"))
                                ),
                                builder.use("n"),
                            ),
                            builder.lower(builder.use("slof_t")),
                        ),
                    ),
                ),
            )
        raise AssertionError(kind)

    handle_methods(
        builder,
        statements,
        "sl",
        "sl_m",
        fields,
        METHODS,
        method_body,
        host=("at",),
        prelude=lambda: [
            builder.let("tv", retag_values(builder, builder.use("recv"), builder.use("pt"))),
            builder.let(
                "slof_t",
                builder.module_builder.as_(
                    construct(builder, "slof", entry("sl", inner_field(builder, "ht"))), eval_type(builder)
                ),
            ),
            builder.let("ptr_cast", builder.lower(builder.field(builder.use("lib"), "ptr_cast"))),
        ],
        method_prelude={
            "sub": tuple_elements(
                builder,
                "slice.sub: argument must be a tuple of 2 values",
                argument(builder, "argument"),
                "args",
                2,
            )
        },
    )


def module(builder):
    target = TargetLlvm()
    statements = []
    target.imports(builder, statements)
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    statements.append(builder.let("d", builder.define()))
    statements.append(builder.option_type_let())
    statements.append(builder.let("usize", builder.field(builder.use("lib"), "usize")))
    for name, count in [("idx_t", 2), ("range_t", 3)]:
        statements.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("lib"), "fn"),
                    builder.record(
                        entry("params", builder.tuple(*[builder.use("usize") for _ in range(count)])),
                        entry("ret", builder.use("usize")),
                    ),
                ),
            )
        )
    _objects(builder, statements, target)
    parts = [
        builder.let("argv", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argv"))),
            return_method(builder, error_code_value(builder, loc(builder), "slice.type: argument has no value")),
        ),
        *const_type_argument(builder, "slice.type", builder.use("argv"), "elem"),
        *size_of(builder, "slice.type", builder.use("elem"), "elem_size"),
    ]
    _dependencies(builder, target, parts)
    parts.append(builder.let("usize", builder.lower(builder.use("usize"))))
    parts.append(
        builder.let(
            "pelem", builder.call(builder.lower(builder.field(builder.use("lib"), "h_ptr")), builder.use("elem"))
        )
    )
    parts.append(
        builder.let(
            "pt",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "h_tuple")),
                builder.list_new(builder.module_builder.eval_type(), builder.use("pelem"), builder.use("usize")),
            ),
        )
    )
    # The slice type and its constructor's function value, made here (constants) for the setup to lower.
    parts.append(
        builder.let(
            "sl_t",
            builder.module_builder.as_(
                builder.call(
                    builder.lower(builder.field(builder.use("sl"), "new")),
                    builder.record(*[entry(field_name, builder.use(field_name)) for field_name in BASE]),
                ),
                builder.module_builder.eval_type(),
            ),
        )
    )
    parts.append(
        builder.let(
            "of_t",
            builder.module_builder.as_(
                builder.call(
                    builder.lower(builder.field(builder.use("slof"), "new")),
                    builder.record(entry("sl", builder.use("sl_t"))),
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
        "slice_b",
        "slice.type",
        body(builder, *parts),
        result=("rec", [("type", "type"), ("idx", "wrapper"), ("of", "type")]),
        arg="type",
    )
    statements.append(builder.finish(builder.use("d")))
    statements.append(builder.return_(builder.record(entry("type", builder.field(builder.use("slice_b"), "func")))))

    return statements
