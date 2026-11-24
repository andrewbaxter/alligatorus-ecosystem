"""handle_llvm.atz: a newtype, a target value viewed as its own type.

`handle.type(under)` yields `{type, of, raw}` for a constant target integer type `under`: the handle type (`type`),
`of(x)`, a function value making the handle of an `under` value, and `raw(h)`, the `under` value of a handle. A
handle is `under`'s value viewed as its own type: it binds, is assigned (only a handle of the type), compares with
`==` (the same), passes to and returns
from functions and is stored (values.atz `size`, `zero`, `hash`) exactly like `under`, but nothing else converts
into it or out of it, and `under`'s arithmetic, ordering and bit operations are not its: an index that names a
thing (a store's section) is told apart from every other integer, and from the handles of other `handle.type`
results (each call mints an identity)."""

from ..core import values
from ..source_builder import entry
from ..target_builder import (
    TargetLlvm,
    lower_wrapper,
    retag_values,
    argument,
    aspect_call,
    and_bool,
    aspect_id,
    bind_empty,
    define_empty_binding,
    interface_call,
    body,
    no_cast_from,
    cast_from_panic,
    cast_to_panic,
    cast_value,
    code_sequence,
    const_eval_in,
    code_value_type,
    const_function,
    code_value_of,
    code_value_code,
    code_value_has_value,
    code_value_value,
    define_interface,
    define_object,
    error_code_value,
    fresh_unique,
    has_aspect,
    inner_field,
    is_equal,
    loc,
    aspect_of_type,
    lower_use,
    construct,
    no_cast_to,
    ok_code_value,
    operator,
    operator_interface,
    operator_id,
    or_bool,
    outer,
    return_method,
    self_type,
    string_type,
    object_type,
    as_eresult,
    eval_type,
    type_description,
    type_aspect,
    unique_type,
    unwrap_code_value_method,
    unwrap_method,
    xx,
)
from .vec import const_type_argument

FILE = "handle_llvm.atz"

# The conversions, by name: the types they convert from and to (`of`: the under value to the handle, `raw`: back).
CONVERSIONS = {"of": ("under", "handle_type"), "raw": ("handle_type", "under")}
KINDS = list(CONVERSIONS)
# What a handle type carries: its identity and its representation.
FIELDS = [("id", unique_type), ("under", eval_type)]
# A conversion function carries its name and the types it converts from and to.
FUNCTION_FIELDS = [("name", string_type), ("from", eval_type), ("to", eval_type)]


def _delegated(builder, key):
    """Whether the aspect `key` is one a handle takes from its under type: its target type, storage, size and
    alignment, hashing, equality and assignment (never the target's integer aspect: that is what lets a numeric
    literal convert and what `wrap`/`trunc` read)."""
    ids = [builder.lower(builder.field(builder.use("lib"), "type_id"))]
    ids += [
        builder.lower(builder.field(builder.use("values"), aspect_name))
        for aspect_name in [
            "size_aspect_id",
            "alignment_aspect_id",
            "zero_aspect_id",
            "hash_aspect_id",
            "equal_aspect_id",
        ]
    ]
    ids += [aspect_id(builder, aspect_name) for aspect_name in ["initial_bind", "bind", "reference"]]
    test = builder.equal(key, ids[0])
    for identifier in ids[1:]:
        test = or_bool(builder, test, builder.equal(key, identifier))
    return test


def _conversion_function(builder, statements):
    """`conversion{name, from, to}`: `of` and `raw`, the callables converting a value of `from` to one of `to` (the
    under value to the handle, or back)."""
    fields = [entry(field_name, field_type(builder)) for field_name, field_type in FUNCTION_FIELDS]
    define_empty_binding(builder, statements, "conversion_binding", "handle conversion binding")
    define_interface(builder, statements, "conversion_interface", *fields)
    define_object(builder, statements, "conversion", "handle conversion", builder.record(*fields))
    statements.append(
        builder.implement_interface(
            builder.use("conversion"),
            object_type(builder, "conversion_interface"),
            *[entry(field_name, inner_field(builder, field_name)) for field_name, _ in FUNCTION_FIELDS]
        )
    )
    self_type(
        builder,
        statements,
        "conversion",
        builder.concatenate(
            builder.string("handle."),
            inner_field(builder, "name"),
            builder.string("("),
            type_description(builder, inner_field(builder, "from")),
            builder.string(")"),
        ),
        builder.aspect_dispatch(aspect_id(builder, "function"), aspect_id(builder, "bind")),
        no_cast_from(builder),
        cast_from_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "conversion_interface"),
                    and_bool(
                        builder,
                        is_equal(
                            builder,
                            xx(builder),
                            inner_field(builder, "from"),
                            aspect_call(
                                builder, xx(builder), argument(builder, "other"), "conversion_interface", "from"
                            ),
                        ),
                        is_equal(
                            builder,
                            xx(builder),
                            inner_field(builder, "to"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), "conversion_interface", "to"),
                        ),
                    ),
                )
            ),
        ),
    )
    statements.append(
        builder.implement_interface(
            builder.use("conversion"),
            builder.module_builder.eval_aspect_bind(),
            entry("bind", bind_empty(builder, "conversion_binding")),
        )
    )

    def convert(from_, to):
        """Statements ending the call: the argument as `from_`, viewed as `to`, after the callee's own code."""
        return [
            builder.let(
                "cast",
                unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder, xx(builder), loc(builder), inner_field(builder, from_), argument(builder, "argument")
                    ),
                ),
            ),
            builder.let("retagged", retag_values(builder, builder.use("cast"), inner_field(builder, to))),
            return_method(
                builder,
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        unwrap_method(
                            builder,
                            code_sequence(
                                builder,
                                code_value_code(builder, argument(builder, "function")),
                                code_value_code(builder, builder.use("retagged")),
                            ),
                            builder.module_builder.types_code_value(),
                        ),
                        code_value_value(builder, builder.use("retagged")),
                    ),
                ),
            ),
        ]

    statements.append(
        builder.implement_interface(
            builder.use("conversion"),
            builder.eval_builtin("aspect_function"),
            entry("call", body(builder, *convert("from", "to"))),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )


def _objects(builder, statements):
    _conversion_function(builder, statements)
    fields = [entry(field_name, field_type(builder)) for field_name, field_type in FIELDS]
    define_interface(builder, statements, "handle_interface", *fields)
    define_object(builder, statements, "handle", "handle type", builder.record(*fields))
    statements.append(
        builder.implement_interface(
            builder.use("handle"),
            object_type(builder, "handle_interface"),
            *[entry(field_name, inner_field(builder, field_name)) for field_name, _ in FIELDS]
        )
    )
    # ---- the type: the under type's storage aspects; only itself converts into it, it converts to nothing ----
    self_type(
        builder,
        statements,
        "handle",
        builder.concatenate(
            builder.string("handle("), type_description(builder, inner_field(builder, "under")), builder.string(")")
        ),
        builder.module_builder.if_of(
            [
                (
                    builder.equal(argument(builder, "key"), lower_use(builder, "handle_interface_id")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), operator_id(builder, "eq")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), operator_id(builder, "ne")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "set")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
            ],
            builder.if_else(
                _delegated(builder, argument(builder, "key")),
                type_aspect(builder, xx(builder), inner_field(builder, "under"), argument(builder, "key")),
                builder.option_none(builder.module_builder.types_aspect()),
            ),
        ),
        body(
            builder, builder.return_(is_equal(builder, xx(builder), outer(builder), argument(builder, "source_type")))
        ),
        body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv")))),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "handle_interface"),
                    builder.equal(
                        inner_field(builder, "id"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "handle_interface", "id"),
                    ),
                )
            ),
        ),
    )
    # Assignment: the under's store of the value (only a handle of the type), viewed as the under. A delegated `set`
    # would convert the value to the under type itself, which a handle refuses.
    statements.append(
        builder.implement_interface(
            builder.use("handle"),
            builder.module_builder.eval_aspect_set(),
            entry(
                "set",
                body(
                    builder,
                    builder.let(
                        "handle_value",
                        unwrap_code_value_method(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "value")),
                        ),
                    ),
                    builder.return_(
                        interface_call(
                            builder,
                            builder.module_builder.eval_aspect_set(),
                            "set",
                            aspect_of_type(
                                builder,
                                xx(builder),
                                inner_field(builder, "under"),
                                builder.module_builder.eval_aspect_set(),
                            ),
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("target", argument(builder, "target")),
                                entry(
                                    "value",
                                    retag_values(builder, builder.use("handle_value"), inner_field(builder, "under")),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # `==` and `!=`: only another handle of the type compares (the under's comparison of the two under values).
    for operator_name in ["eq", "ne"]:
        operator(
            builder,
            statements,
            "handle",
            operator_name,
            as_eresult(
                builder,
                builder.sequence(
                    builder.let(
                        "reference_cast",
                        unwrap_code_value_method(
                            builder,
                            cast_value(
                                builder, xx(builder), loc(builder), outer(builder), argument(builder, "reference")
                            ),
                        ),
                    ),
                    builder.return_(
                        unwrap_code_value_method(
                            builder,
                            interface_call(
                                builder,
                                operator_interface(builder, operator_name),
                                operator_name,
                                aspect_of_type(
                                    builder,
                                    xx(builder),
                                    inner_field(builder, "under"),
                                    operator_interface(builder, operator_name),
                                ),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry(
                                        "base",
                                        retag_values(builder, argument(builder, "base"), inner_field(builder, "under")),
                                    ),
                                    entry(
                                        "reference",
                                        retag_values(
                                            builder, builder.use("reference_cast"), inner_field(builder, "under")
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
                code_value_type(builder),
            ),
        )


def _setup(builder):
    """Staged in the caller's context: the handle type and the conversion functions (made in the host body,
    constants here)."""
    out = [builder.let("type", builder.lower(builder.use("handle_object")))]
    for kind in KINDS:
        out.append(builder.let(kind, builder.lower(builder.use(kind + "_wrapper"))))
    out.append(
        builder.return_(
            builder.record(entry("type", builder.use("type")), *[entry(kind, builder.use(kind)) for kind in KINDS])
        )
    )
    return builder.module_builder.sequence(out)


def module(builder):
    target = TargetLlvm()
    statements = []
    target.imports(builder, statements)
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    statements.append(builder.let("definer", builder.define()))
    statements.append(builder.option_type_let())
    _objects(builder, statements)
    parts = [
        builder.let("argument_value", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argument_value"))),
            return_method(builder, error_code_value(builder, loc(builder), "handle.type: argument has no value")),
        ),
        *const_type_argument(builder, "handle.type", builder.use("argument_value"), "under"),
        builder.let(
            "handle_object",
            construct(builder, "handle", entry("id", fresh_unique(builder)), entry("under", builder.use("under"))),
        ),
        builder.let(
            "handle_type", builder.module_builder.as_(builder.use("handle_object"), builder.module_builder.eval_type())
        ),
        *[
            builder.let(
                kind + "_conversion",
                construct(
                    builder,
                    "conversion",
                    entry("name", builder.string(kind)),
                    entry("from", builder.use(from_)),
                    entry("to", builder.use(to)),
                ),
            )
            for kind, (from_, to) in CONVERSIONS.items()
        ],
        # The conversions' lowering wrappers, made here (host code) and lowered into the result.
        *[builder.let(kind + "_wrapper", lower_wrapper(builder, builder.use(kind + "_conversion"))) for kind in KINDS],
        builder.return_(
            builder.eresult_ok(
                builder.module_builder.types_code_value(),
                unwrap_code_value_method(
                    builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(_setup(builder)))
                ),
            )
        ),
    ]
    const_function(
        builder,
        statements,
        "handle_function",
        "handle.type",
        body(builder, *parts),
        result=("record", [("type", "type")] + [(kind, "wrapper") for kind in KINDS]),
        argument_spec="type",
    )
    statements.append(builder.finish(builder.use("definer")))
    statements.append(
        builder.return_(builder.record(entry("type", builder.field(builder.use("handle_function"), "func"))))
    )

    return statements
