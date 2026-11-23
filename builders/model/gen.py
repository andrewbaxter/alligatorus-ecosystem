"""Pieces shared by the model generators (themodel-dynamic, themodel-js, themodel-llvm, model-json, inarybay-dynamic,
inarybay-llvm)."""

from ..eco_mb import entry
from ..target_mb import (
    argument,
    body,
    cast_value,
    const_eval_in,
    const_function,
    code_value_value_type,
    loc,
    ok_code_value,
    record_target,
    return_method,
    unwrap_code_value_method,
    xx,
)


def map_lookup(builder, map_, key, missing):
    """Statements returning `map_`'s entry for `key` (cast to a constant key); `missing` (a panic) when it has none."""
    return codec_lookup(
        builder, map_, builder.module_builder.as_(key, builder.module_builder.types_constkey()), missing
    )


def gen_body(builder, name, piece, *extra):
    """A generated function's body: a stage calling the constant function bound from `name_b` over the codec `c`,
    the model piece `piece` (lowered: a constant or a key) and the parameters `extra` (the code is made when the
    body compiles)."""
    return builder.stage(
        builder.call(
            builder.lower(builder.lower(builder.field(builder.use(name + "_b"), "func"))),
            builder.tuple(builder.lower(builder.use("c")), piece, *extra),
        )
    )


def cf_impl(builder, out, name, body_):
    """The implementation of the declared constant function `name` (bound as `<name>_b`)."""
    out.append(
        builder.call_method(
            builder.use(name + "_b"),
            "impl",
            builder.record(
                entry("impl_body", builder.stage(body_)),
                entry("exception_type", builder.module_builder.option_none_type()),
                entry("description", builder.option_none(builder.module_builder.types_string())),
            ),
        )
    )


def parts_object(builder, top, object_name, description, parts):
    """An object `object_name` (described `description`) of the definition set `d` holding `parts` ((name,
    `builder.module_builder` type builder method name) pairs), each read by an accessor method taking `()`: an object,
    so it lifts into the code a generator makes."""
    top.append(builder.let(object_name, builder.define_object(builder.use("d"), description)))
    top.append(
        builder.object_implementation(
            builder.use(object_name),
            builder.record(
                *[entry(part, getattr(builder.module_builder, type_builder)()) for part, type_builder in parts]
            ),
        )
    )
    for part, type_builder in parts:
        top.append(
            builder.method_implementation(
                builder.use(object_name),
                part,
                builder.tuple(),
                builder.option_type_some(getattr(builder.module_builder, type_builder)()),
                builder.module_builder.option_none_type(),
                builder.stage(builder.sequence(builder.return_(builder.field(builder.use("inner"), part)))),
            )
        )


CONSTANT_VALUE_KINDS = ["int", "bool", "str", "bytes"]


def by_constant_value(builder, constant_value, build, block=None):
    """Host: `build(kind)` for the kind of the inarybay constv `constant_value`, its value bound as `tvv`; with
    `block(label, *statements)` (a valued block: an arm's sequence ending in a value yields nothing) the match yields
    `build`'s value."""

    def arm(kind):
        bind = builder.let("tvv", builder.field(builder.use("__tv"), "v"))
        if block is None:
            return builder.sequence(bind, build(kind))
        return block("__cb", bind, build(kind))

    return builder.match_of(constant_value, "__tv", None, *[entry(kind, arm(kind)) for kind in CONSTANT_VALUE_KINDS])


def codec_lookup(builder, map_, key_expr, missing):
    """Host statements of a codec method: the entry of `map_` at `key_expr` returned, `missing` (a panic) when it
    has none."""
    return builder.sequence(
        builder.let("__k", key_expr),
        builder.if_only(builder.not_(builder.call_method(map_, "has", builder.use("__k"))), missing),
        builder.return_(builder.call_method(map_, "get", builder.use("__k"))),
    )


def object_lets(builder, graph, type_handle, field_value, empty):
    """Host lets of an inarybay object node's reading (`node` bound): `rec`, the code value of its struct, made from
    each field's value (`field_value()`: the code value of the field port bound as `fp`) and cast to the graph's type
    of `type_handle`; a struct without fields is `empty()`'s code value when the target gives one (llvm: a record
    literal with no fields has no value there, the type's zero is the value), else the cast of the empty record."""
    constkey_type = builder.module_builder.types_constkey()
    cast = unwrap_code_value_method(
        builder,
        cast_value(
            builder,
            xx(builder),
            loc(builder),
            builder.call_method(graph, "type", type_handle),
            record_target(builder, builder.use("fields")),
        ),
    )
    made = (
        cast
        if empty is None
        else builder.if_else(
            builder.equal(builder.field(builder.field(builder.use("node"), "fields"), "len"), builder.int_of(0)),
            empty(),
            cast,
        )
    )
    return [
        builder.let(
            "fields",
            builder.map_new(
                constkey_type,
                builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value()),
            ),
        ),
        builder.foreach(
            builder.field(builder.use("node"), "fields"),
            "f",
            builder.sequence(
                builder.let("fp", builder.field(builder.use("f"), "port")),
                builder.call_method(
                    builder.use("fields"),
                    "put",
                    builder.tuple(
                        builder.module_builder.as_(
                            builder.call_method_no_argument(builder.field(builder.use("f"), "field"), "name"),
                            constkey_type,
                        ),
                        builder.eresult_ok(builder.module_builder.types_code_value(), field_value()),
                    ),
                ),
            ),
        ),
        builder.let("rec", made),
    ]


def typeof_function(builder, top, qualifier):
    """`typeof(x)` of the module `qualifier` (`<qualifier>.typeof`, bound as `typeof_b`): the type of the value `x` as
    a constant, for naming the type of a value where no type expression names it. In a set of its own (`dt`), finished
    first: a constant function is callable only once its set is finished."""
    top.append(builder.let("dt", builder.define()))
    const_function(
        builder,
        top,
        "typeof_b",
        qualifier + ".typeof",
        body(
            builder,
            return_method(
                builder,
                ok_code_value(
                    builder,
                    unwrap_code_value_method(
                        builder,
                        const_eval_in(
                            builder,
                            xx(builder),
                            loc(builder),
                            builder.stage(builder.lower(code_value_value_type(builder, argument(builder, "argument")))),
                        ),
                    ),
                ),
            ),
        ),
        definer_name="dt",
    )
    top.append(builder.finish(builder.use("dt")))
