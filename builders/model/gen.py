"""Pieces shared by the model generators (themodel_dynamic, themodel_js, themodel_llvm, model_json, inarybay_dynamic,
inarybay_llvm)."""

import functools

from ..source_builder import entry
from ..target_builder import (
    argument,
    body,
    cast_value,
    const_argument,
    const_eval_in,
    const_function,
    code_value_type,
    code_value_value_type,
    count_let,
    count_loop,
    fail_eresult,
    fail_return,
    loc,
    loc_type,
    module_function,
    module_function_call,
    or_bool,
    ok_code_value,
    record_target,
    return_method,
    string_type,
    tuple_elements_any,
    unwrap_code_value_method,
    unwrap_or,
    xx,
    xx_type,
)


def map_lookup(builder, map_, key, missing):
    """Statements returning `map_`'s entry for `key` (cast to a constant key); `missing` (a panic) when it has none."""
    return codec_lookup(
        builder, map_, builder.module_builder.as_(key, builder.module_builder.types_constkey()), missing
    )


def gen_body(builder, name, piece, *extra):
    """A generated function's body: a stage calling the constant function bound from `name_definition` over the codec
    `built_codec`, the model piece `piece` (lowered: a constant or a key) and the parameters `extra` (the code is made
    when the body compiles)."""
    return builder.stage(
        builder.call(
            builder.lower(builder.lower(builder.field(builder.use(name + "_definition"), "func"))),
            builder.tuple(builder.lower(builder.use("built_codec")), piece, *extra),
        )
    )


def constant_function_implementation(builder, out, name, body_):
    """The implementation of the declared constant function `name` (bound as `<name>_definition`)."""
    out.append(
        builder.call_method(
            builder.use(name + "_definition"),
            "impl",
            builder.record(
                entry("impl_body", builder.stage(body_)),
                entry("exception_type", builder.module_builder.option_none_type()),
                entry("description", builder.option_none(builder.module_builder.types_string())),
            ),
        )
    )


def host_function(builder, top, name, fields, result_type, body_):
    """Appends the host function `name` of the definition set `definer` (finished before the module calls it) to
    `top`, bound as `name`: over a record argument of `fields` ((name, type expression) pairs), returning a
    `result_type` (None: nothing) from the body `body_` (one stage below: it lowers the module's bindings)."""
    top.append(builder.let(name + "_definition", builder.define_function(builder.use("definer"), "module." + name)))
    top.append(
        builder.function_implementation(
            builder.use(name + "_definition"),
            builder.record(*[entry(field_name, field_type) for field_name, field_type in fields]),
            builder.option_type_none() if result_type is None else builder.option_type_some(result_type),
            builder.option_type_none(),
            builder.stage(body_),
        )
    )
    top.append(builder.let(name, builder.field(builder.use(name + "_definition"), "func")))


def parts_object(builder, top, object_name, description, parts):
    """An object `object_name` (described `description`) of the definition set `definer` holding `parts` ((name,
    `builder.module_builder` type builder method name) pairs), each read by an accessor method taking `()`: an object,
    so it lifts into the code a generator makes."""
    top.append(builder.let(object_name, builder.define_object(builder.use("definer"), description)))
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


# The kinds of constant value held as a literal (text and bytes).
CONSTANT_LITERAL_KINDS = ["str", "bytes"]


def by_constant_value(builder, constant_value, build, block=None, literals_alike=False):
    """Host: `build(kind)` for the kind of the inarybay constv `constant_value`, its value bound as `constant_payload`;
    with `block(label, *statements)` (a valued block: an arm's sequence ending in a value yields nothing) the match
    yields `build`'s value. `literals_alike`: `build` makes the same code for both literal kinds, not reading the
    payload: one arm, the match's other arm, takes both."""

    def arm(kind, *statements):
        if block is None:
            return builder.sequence(*statements, build(kind))
        return block("__constant_block", *statements, build(kind))

    def payload_arm(kind):
        return arm(kind, builder.let("constant_payload", builder.field(builder.use("__constant_value"), "value")))

    kinds = [kind for kind in CONSTANT_VALUE_KINDS if not literals_alike or kind not in CONSTANT_LITERAL_KINDS]
    return builder.match_of(
        constant_value,
        "__constant_value",
        arm(CONSTANT_LITERAL_KINDS[0]) if literals_alike else None,
        *[entry(kind, payload_arm(kind)) for kind in kinds],
    )


def codec_lookup(builder, map_, key_expr, missing):
    """Host statements of a codec method: the entry of `map_` at `key_expr` returned, `missing` (a panic) when it
    has none."""
    return builder.sequence(
        builder.let("__key", key_expr),
        builder.if_only(builder.not_(builder.call_method(map_, "has", builder.use("__key"))), missing),
        builder.return_(builder.call_method(map_, "get", builder.use("__key"))),
    )


def object_lets(builder, graph, type_handle, field_value, empty):
    """Host lets of an inarybay object node's reading (`node` bound): `struct_code_value`, the code value of its struct,
    made from each field's value (`field_value()`: the code value of the field port bound as `field_port`) and cast to
    the graph's type of `type_handle`; a struct without fields is `empty()`'s code value when the target gives one
    (llvm: a record literal with no fields has no value there, the type's zero is the value), else the cast of the empty
    record."""
    constkey_type = builder.module_builder.types_constkey()
    cast = unwrap_code_value_method(
        builder,
        cast_value(
            builder,
            xx(builder),
            loc(builder),
            builder.call_method(graph, "type", type_handle),
            record_target(builder, builder.use("field_code_values")),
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
            "field_code_values",
            builder.map_new(
                constkey_type,
                builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value()),
            ),
        ),
        builder.foreach(
            builder.field(builder.use("node"), "fields"),
            "node_field",
            builder.sequence(
                builder.let("field_port", builder.field(builder.use("node_field"), "port")),
                builder.call_method(
                    builder.use("field_code_values"),
                    "put",
                    builder.tuple(
                        builder.module_builder.as_(
                            builder.call_method_no_argument(builder.field(builder.use("node_field"), "field"), "name"),
                            constkey_type,
                        ),
                        builder.eresult_ok(builder.module_builder.types_code_value(), field_value()),
                    ),
                ),
            ),
        ),
        builder.let("struct_code_value", made),
    ]


def typeof_function(builder, top, qualifier):
    """`typeof(x)` of the module `qualifier` (`<qualifier>.typeof`, bound as `typeof_definition`): the type of the value
    `x` as a constant, for naming the type of a value where no type expression names it. In a set of its own
    (`typeof_definitions`), finished first: a constant function is callable only once its set is finished."""
    top.append(builder.let("typeof_definitions", builder.define()))
    const_function(
        builder,
        top,
        "typeof_definition",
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
        definer_name="typeof_definitions",
    )
    top.append(builder.finish(builder.use("typeof_definitions")))


def _code_values_type(builder):
    return builder.list_type(code_value_type(builder))


def context_fields(builder):
    """The fields `xx` and `loc` of a module function a constant function's host body calls."""
    return [("xx", functools.partial(xx_type, builder)), ("loc", functools.partial(loc_type, builder))]


def _context_entries(builder):
    return [entry("xx", xx(builder)), entry("loc", loc(builder))]


def _arguments_tuple(builder):
    """The module function `arguments_tuple{xx, loc, argument, count, label}`: the element code values of the tuple
    code value `argument` of exactly `count` elements, else the error `label`."""

    def function_body():
        fail = fail_eresult(builder, _code_values_type(builder), loc(builder))
        return body(
            builder,
            *tuple_elements_any(builder, argument(builder, "label"), argument(builder, "argument"), "__tuple", fail),
            count_let(builder, "__tuple_count"),
            count_loop(builder, "__tuple_count", builder.use("__tuple")),
            builder.if_only(
                builder.not_(
                    builder.equal(builder.field(builder.use("__tuple_count"), "value"), argument(builder, "count"))
                ),
                fail(argument(builder, "label")),
            ),
            return_method(builder, builder.eresult_ok(_code_values_type(builder), builder.use("__tuple"))),
        )

    return module_function(
        builder,
        "arguments_tuple",
        [
            *context_fields(builder),
            ("argument", functools.partial(code_value_type, builder)),
            ("count", builder.module_builder.types_int),
            ("label", functools.partial(string_type, builder)),
        ],
        lambda: builder.call(builder.module_builder.types_eresult(), _code_values_type(builder)),
        function_body,
    )


def arguments_of(builder, label, count):
    """Host statement binding `__tuple` to the element code values of the constant function's tuple argument of
    `count` elements (`arguments_tuple`), else leaving with the error `label` (a string or a string expression)."""
    return builder.let(
        "__tuple",
        unwrap_or(
            builder,
            module_function_call(
                builder,
                _arguments_tuple(builder),
                *_context_entries(builder),
                entry("argument", argument(builder, "argument")),
                entry("count", builder.int_of(count)),
                entry("label", builder.string(label) if isinstance(label, str) else label),
            ),
            fail_return(builder),
        ),
    )


# The host types of the scalar `const_argument` specs `argument_let` takes (an eresult holds no unboxed primitive:
# `bool` and `int` arguments stay `const_argument` statements).
_SCALAR_TYPES = {
    "string": string_type,
    "key": lambda builder: builder.module_builder.types_constkey(),
}


def _argument_of(builder, kind, shown, host_type):
    """The module function `argument_<kind>_<shown>{xx, loc, argument, label}`: the host value of the constant code
    value `argument` as the `const_argument` spec `kind` (a scalar spec, or "object": a constant object of the host
    type `host_type()`, unlowered) takes it, its errors naming it `shown` after `label`."""

    def value_type():
        return builder.lower(host_type()) if kind == "object" else host_type()

    def function_body():
        fail = fail_eresult(builder, value_type(), loc(builder))
        return body(
            builder,
            *const_argument(
                builder,
                argument(builder, "label"),
                argument(builder, "argument"),
                ("object", value_type()) if kind == "object" else kind,
                shown,
                shown,
                fail,
            ),
            return_method(builder, builder.eresult_ok(value_type(), builder.use(shown))),
        )

    return module_function(
        builder,
        "argument_" + kind + "_" + shown,
        [
            *context_fields(builder),
            ("argument", functools.partial(code_value_type, builder)),
            ("label", functools.partial(string_type, builder)),
        ],
        lambda: builder.call(builder.module_builder.types_eresult(), host_type()),
        function_body,
    )


def argument_let(builder, label, bind, shown, kind, code_value, host_type=None):
    """Host statement binding `bind` to the host value of the constant function argument `code_value` as the
    `const_argument` spec `kind` takes it (`argument_<kind>_<shown>`; `host_type()` the unlowered host type of an
    "object"), else leaving with its error (after `label`)."""
    return builder.let(
        bind,
        unwrap_or(
            builder,
            module_function_call(
                builder,
                _argument_of(
                    builder,
                    kind,
                    shown,
                    host_type if kind == "object" else functools.partial(_SCALAR_TYPES[kind], builder),
                ),
                *_context_entries(builder),
                entry("argument", code_value),
                entry("label", builder.string(label)),
            ),
            fail_return(builder),
        ),
    )


def modes_any(builder, modes, *mode_names):
    """Host: whether the host local `mode` is one of `mode_names` (numbered by the map `modes`)."""
    test = builder.equal(builder.use("mode"), builder.int_of(modes[mode_names[-1]]))
    for mode_name in reversed(mode_names[:-1]):
        test = or_bool(builder, builder.equal(builder.use("mode"), builder.int_of(modes[mode_name])), test)
    return test
