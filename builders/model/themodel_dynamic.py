"""themodel_dynamic.atz: a model's data structures on the dynamic target, the one `builtins.define` builds for, so
the model's data exists on the host at compile time.

`build(model)` (a host function over a finished themodel.atz model) yields a graph, the model with a target type per
declared type: structs are declared record types of one definition set (`definer.record`, so they may refer to each
other), unions declared unions whose variants carry the payload type (an empty record for a variant carrying
nothing); the set is finished before `build` returns. On a graph `graph`:
- `graph.model(())` is the model; `graph.type(handle)` the target type of a declared type (a struct value is made by
  casting a record literal to it, `{x: 1.5 as double, y: 2.5 as double} as T`; its fields are places; a union value is
  read with `match` over the variant names);
- `graph.type_of(ref)` the target type of any ref: `bool`, `byte`..`long` and `ubyte`..`ulong` for ints by signedness
  and width, `float`/`double`, `string`, `list(ubyte)` for bytes, `list(T)`, `option(T)`, and for maps
  `map((K, V))` with K and V boxed where primitive (`types.int_box` and kin: what the dynamic target's maps hold),
  so a map's values are unboxed by `as` when read;
- `graph.boxed(ref)` the boxed form of a ref's type (the type itself when it is not a primitive);
- `graph.constructor(variant)` the constructor of a union variant, a value (`eval.value`) a generator calls through its
  function aspect; `graph.union_of(variant)` the variant's union type.

`typeof(x)` is the constant function yielding the type of the value `x` (for naming a builtin object's type, which
no type expression names); `make((graph, variant, payload))` is the constant function making a union value: `graph` and
`variant` are constants (a graph and a variant handle lowered into the caller's code), `payload` the payload value (`()`
for a variant without one); the result is typed by the variant's union.
"""

from .. import target_builder
from ..source_builder import entry
from ..target_builder import (
    errors_type,
    argument,
    aspect_interface,
    interface_call,
    body,
    cast_value,
    code_none,
    const_argument,
    const_function,
    code_value_of,
    loc,
    aspect_lookup,
    lowered_object_type,
    ok_code_value,
    return_method,
    set_function,
    object_type,
    tuple_elements,
    unwrap_code_value_method,
    value_type,
    xx,
)
from . import gen, themodel

FILE = "themodel_dynamic.atz"

INT_TYPES = {(True, 8): "byte", (True, 16): "short", (True, 32): "int", (True, 64): "long"}
INT_TYPES.update({(False, 8): "ubyte", (False, 16): "ushort", (False, 32): "uint", (False, 64): "ulong"})
FLOAT_TYPES = {32: "float", 64: "double"}


def _inner(builder, *fields):
    return builder.field(builder.use("inner"), *fields)


def _builtin_type(builder, name):
    """A builtin type as a dynamic type value (so differing arms of an `if` or `match` merge)."""
    return builder.module_builder.as_(builder.module_builder.builtin("types", name), builder.module_builder.eval_type())


def _key(builder, unique):
    return builder.module_builder.as_(unique, builder.module_builder.types_constkey())


def _panic(builder, *parts):
    return builder.module_builder.panic(builder.concatenate(builder.string("themodel_dynamic: "), *parts))


def _method(builder, out, object_name, name, argument_type, result_type, body_):
    return_type = builder.option_type_some(result_type) if result_type is not None else builder.option_type_none()
    out.append(
        builder.method_implementation(
            builder.use(object_name),
            name,
            argument_type,
            return_type,
            builder.module_builder.option_none_type(),
            builder.stage(body_),
        )
    )


def _function(builder, out, name, argument_type, result_type, body_, exception=None):
    """A function of the set, bound as `name` (its value) from `name_definition`; `result_type` is None for one yielding
    nothing, `exception` its exception type."""
    set_function(builder, out, "themodel_dynamic", name, argument_type, result_type, body_, exception)


def _themodel(builder, *path):
    return builder.field(builder.use("themodel"), *path)


def _type_map_type(builder):
    return builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.eval_type())


def _value_map_type(builder):
    return builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.eval_value())


def _graph_object(builder, top):
    top.append(builder.let("graph", builder.define_object(builder.use("definer"), "themodel dynamic graph")))
    top.append(
        builder.object_implementation(
            builder.use("graph"),
            builder.record(
                entry("model", _themodel(builder, "model", "type")),
                entry("types", _type_map_type(builder)),
                entry("constructors", _value_map_type(builder)),
                entry("unions", _type_map_type(builder)),
            ),
        )
    )
    _method(
        builder,
        top,
        "graph",
        "model",
        builder.tuple(),
        _themodel(builder, "model", "type"),
        builder.sequence(builder.return_(_inner(builder, "model"))),
    )

    def lookup_in(map_name, key, what):
        return gen.map_lookup(
            builder,
            _inner(builder, map_name),
            key,
            _panic(builder, builder.string(what + " is not of this graph's model")),
        )

    _method(
        builder,
        top,
        "graph",
        "type",
        _themodel(builder, "handle", "type"),
        builder.module_builder.eval_type(),
        lookup_in("types", builder.call_method_no_argument(builder.use("arg"), "id"), "the type"),
    )
    _method(
        builder,
        top,
        "graph",
        "constructor",
        _themodel(builder, "variant", "type"),
        builder.module_builder.eval_value(),
        lookup_in("constructors", builder.call_method_no_argument(builder.use("arg"), "id"), "the variant"),
    )
    _method(
        builder,
        top,
        "graph",
        "union_of",
        _themodel(builder, "variant", "type"),
        builder.module_builder.eval_type(),
        lookup_in("unions", builder.call_method_no_argument(builder.use("arg"), "id"), "the variant"),
    )

    def type_of(ref):
        return builder.call_method(builder.use("outer"), "type_of", ref)

    def boxed(ref):
        return builder.call_method(builder.use("outer"), "boxed", ref)

    def int_type(table, prefix):
        """Nested ifs over the payload `__view` picking the builtin type."""
        out = _panic(builder, builder.string("no " + prefix + " type has that width"))
        for (signed, bits), name in reversed(list(table.items())):
            condition = builder.module_builder.if_of(
                [
                    (
                        builder.equal(builder.field(builder.use("__view"), "bits"), builder.int_of(bits)),
                        (
                            builder.field(builder.use("__view"), "signed")
                            if signed
                            else builder.not_(builder.field(builder.use("__view"), "signed"))
                        ),
                    )
                ],
                builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()),
            )
            out = builder.if_else(condition, _builtin_type(builder, name + prefix), out)
        return out

    def float_type(suffix):
        out = _panic(builder, builder.string("no float type has that width"))
        for bits, name in reversed(list(FLOAT_TYPES.items())):
            out = builder.if_else(
                builder.equal(builder.field(builder.use("__view"), "bits"), builder.int_of(bits)),
                _builtin_type(builder, name + suffix),
                out,
            )
        return out

    _method(
        builder,
        top,
        "graph",
        "type_of",
        _themodel(builder, "ref", "type"),
        builder.module_builder.eval_type(),
        builder.sequence(
            builder.return_(
                builder.match_of(
                    builder.call_method_no_argument(builder.use("arg"), "view"),
                    "__view",
                    None,
                    entry("bool", _builtin_type(builder, "bool")),
                    entry("int", int_type(INT_TYPES, "")),
                    entry("float", float_type("")),
                    entry("string", _builtin_type(builder, "string")),
                    entry(
                        "bytes",
                        builder.module_builder.as_(
                            builder.list_type(builder.module_builder.builtin("types", "ubyte")),
                            builder.module_builder.eval_type(),
                        ),
                    ),
                    entry(
                        "list",
                        builder.module_builder.as_(
                            builder.list_type(type_of(builder.field(builder.use("__view"), "element"))),
                            builder.module_builder.eval_type(),
                        ),
                    ),
                    entry(
                        "option",
                        builder.module_builder.as_(
                            builder.call(
                                builder.module_builder.types_option(),
                                type_of(builder.field(builder.use("__view"), "element")),
                            ),
                            builder.module_builder.eval_type(),
                        ),
                    ),
                    entry(
                        "map",
                        builder.module_builder.as_(
                            builder.map_type(
                                boxed(builder.field(builder.use("__view"), "key")),
                                boxed(builder.field(builder.use("__view"), "value")),
                            ),
                            builder.module_builder.eval_type(),
                        ),
                    ),
                    entry(
                        "named",
                        builder.call_method(
                            builder.use("outer"), "type", builder.field(builder.use("__view"), "handle")
                        ),
                    ),
                )
            )
        ),
    )
    _method(
        builder,
        top,
        "graph",
        "boxed",
        _themodel(builder, "ref", "type"),
        builder.module_builder.eval_type(),
        builder.sequence(
            builder.return_(
                builder.match_of(
                    builder.call_method_no_argument(builder.use("arg"), "view"),
                    "__view",
                    type_of(builder.use("arg")),
                    entry("bool", _builtin_type(builder, "bool_box")),
                    entry("int", int_type(INT_TYPES, "_box")),
                    entry("float", float_type("_box")),
                )
            )
        ),
    )


def _build(builder, top):
    handle_type = builder.lower(_themodel(builder, "handle", "type"))
    typeof_value = builder.lower(builder.field(builder.use("typeof_definition"), "func"))

    def handles_of(kind):
        return builder.use(kind + "_handles")

    def builders_of(kind):
        return builder.use(kind + "_builders")

    def empty_fields():
        return builder.call(
            builder.module_builder.builtin("types", "record"),
            builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_type()),
        )

    _function(
        builder,
        top,
        "build",
        _themodel(builder, "model", "type"),
        object_type(builder, "graph"),
        builder.sequence(
            builder.if_only(
                builder.not_(builder.call_method_no_argument(builder.use("arg"), "finished")),
                _panic(builder, builder.string("the model is not finished")),
            ),
            # the builders' types, from a throwaway set: lists of builders need them
            builder.let("probe_definitions", builder.define()),
            builder.let(
                "record_builder_type",
                builder.call(
                    typeof_value,
                    builder.call_method(
                        builder.use("probe_definitions"), "record", builder.string("themodel_dynamic probe")
                    ),
                ),
            ),
            builder.let(
                "union_builder_type",
                builder.call(typeof_value, builder.call_method_no_argument(builder.use("probe_definitions"), "union")),
            ),
            builder.let("graph_definitions", builder.define()),
            builder.let(
                "types", builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_type())
            ),
            builder.let(
                "constructors",
                builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_value()),
            ),
            builder.let(
                "unions", builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_type())
            ),
            builder.let("struct_handles", builder.list_new(handle_type)),
            builder.let("struct_builders", builder.list_new(builder.use("record_builder_type"))),
            builder.let("union_handles", builder.list_new(handle_type)),
            builder.let("union_builders", builder.list_new(builder.use("union_builder_type"))),
            # pass 1: every declared type gets its target type, so fields may name any of them
            builder.foreach(
                builder.call_method_no_argument(builder.use("arg"), "handles"),
                "handle",
                builder.match_of(
                    builder.call_method_no_argument(builder.use("handle"), "kind"),
                    "__kind_case",
                    None,
                    entry(
                        "struct",
                        builder.sequence(
                            builder.let(
                                "record_builder",
                                builder.call_method(
                                    builder.use("graph_definitions"),
                                    "record",
                                    builder.call_method_no_argument(builder.use("handle"), "name"),
                                ),
                            ),
                            builder.call_method(
                                builder.use("types"),
                                "put",
                                builder.tuple(
                                    _key(builder, builder.call_method_no_argument(builder.use("handle"), "id")),
                                    builder.field(builder.use("record_builder"), "type"),
                                ),
                            ),
                            builder.push(handles_of("struct"), builder.use("handle")),
                            builder.push(builders_of("struct"), builder.use("record_builder")),
                        ),
                    ),
                    entry(
                        "union",
                        builder.sequence(
                            builder.let(
                                "union_builder",
                                builder.call_method_no_argument(builder.use("graph_definitions"), "union"),
                            ),
                            builder.call_method(
                                builder.use("types"),
                                "put",
                                builder.tuple(
                                    _key(builder, builder.call_method_no_argument(builder.use("handle"), "id")),
                                    builder.field(builder.use("union_builder"), "type"),
                                ),
                            ),
                            builder.push(handles_of("union"), builder.use("handle")),
                            builder.push(builders_of("union"), builder.use("union_builder")),
                        ),
                    ),
                    entry(
                        "undefined",
                        _panic(
                            builder,
                            builder.string("type "),
                            builder.call_method_no_argument(builder.use("handle"), "name"),
                            builder.string(" is not defined"),
                        ),
                    ),
                ),
            ),
            builder.let(
                "built_graph",
                builder.call(
                    builder.lower(builder.field(builder.use("graph"), "new")),
                    builder.record(
                        entry("model", builder.use("arg")),
                        entry("types", builder.use("types")),
                        entry("constructors", builder.use("constructors")),
                        entry("unions", builder.use("unions")),
                    ),
                ),
            ),
            # pass 2: structs get their fields, unions their variants
            builder.let("i", builder.int_of(0)),
            builder.foreach(
                handles_of("struct"),
                "handle",
                builder.sequence(
                    builder.let("record_builder", builder.call_method(builders_of("struct"), "get", builder.use("i"))),
                    builder.let(
                        "fields",
                        builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_type()),
                    ),
                    builder.foreach(
                        builder.call_method_no_argument(builder.use("handle"), "fields"),
                        "field",
                        builder.call_method(
                            builder.use("fields"),
                            "put",
                            builder.tuple(
                                builder.module_builder.as_(
                                    builder.call_method_no_argument(builder.use("field"), "name"),
                                    builder.module_builder.types_constkey(),
                                ),
                                builder.call_method(
                                    builder.use("built_graph"),
                                    "type_of",
                                    builder.call_method_no_argument(builder.use("field"), "type"),
                                ),
                            ),
                        ),
                    ),
                    builder.call_method(
                        builder.use("record_builder"),
                        "impl",
                        builder.call(builder.module_builder.builtin("types", "record"), builder.use("fields")),
                    ),
                    builder.increment(builder.use("i")),
                ),
            ),
            builder.module_builder.set(builder.use("i"), builder.int_of(0)),
            builder.foreach(
                handles_of("union"),
                "handle",
                builder.sequence(
                    builder.let("union_builder", builder.call_method(builders_of("union"), "get", builder.use("i"))),
                    builder.foreach(
                        builder.call_method_no_argument(builder.use("handle"), "variants"),
                        "variant",
                        builder.sequence(
                            builder.let(
                                "payload_type",
                                builder.match_of(
                                    builder.call_method_no_argument(builder.use("variant"), "payload"),
                                    "__payload",
                                    None,
                                    entry(
                                        "some",
                                        builder.call_method(
                                            builder.use("built_graph"), "type_of", builder.use("__payload")
                                        ),
                                    ),
                                    entry(
                                        "none",
                                        builder.module_builder.as_(empty_fields(), builder.module_builder.eval_type()),
                                    ),
                                ),
                            ),
                            builder.let(
                                "constructor",
                                builder.call_method(
                                    builder.use("union_builder"),
                                    "variant",
                                    builder.record(
                                        entry(
                                            "tag",
                                            builder.module_builder.as_(
                                                builder.call_method_no_argument(builder.use("variant"), "name"),
                                                builder.module_builder.types_constkey(),
                                            ),
                                        ),
                                        entry("type_ref", builder.use("payload_type")),
                                    ),
                                ),
                            ),
                            builder.call_method(
                                builder.use("constructors"),
                                "put",
                                builder.tuple(
                                    _key(builder, builder.call_method_no_argument(builder.use("variant"), "id")),
                                    builder.use("constructor"),
                                ),
                            ),
                            builder.call_method(
                                builder.use("unions"),
                                "put",
                                builder.tuple(
                                    _key(builder, builder.call_method_no_argument(builder.use("variant"), "id")),
                                    builder.field(builder.use("union_builder"), "type"),
                                ),
                            ),
                        ),
                    ),
                    builder.increment(builder.use("i")),
                ),
            ),
            builder.finish(builder.use("graph_definitions")),
            builder.return_(builder.use("built_graph")),
        ),
        # a definition function (its set's `finish` throws the set's compile errors to module code)
        exception=errors_type(builder),
    )


def union_statements(builder, graph, variant, payload, bind):
    """Host statements (in a constant function, `arg` its `{xx, loc, ...}`) binding `bind` to the code value of the
    union value of the variant `variant` (a variant handle) of the graph `graph` over the payload code value `payload`:
    the variant's constructor called through its function aspect, the result cast to the variant's union type."""
    return [
        builder.let(bind + "_constructor", builder.call_method(graph, "constructor", variant)),
        builder.let(
            bind + "_function_aspect",
            aspect_lookup(
                builder,
                xx(builder),
                value_type(builder, builder.use(bind + "_constructor")),
                aspect_interface(builder, "function"),
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use(bind + "_function_aspect"), "is_some")),
            builder.module_builder.panic(builder.string("themodel_dynamic: a variant constructor is not callable")),
        ),
        builder.let(
            bind + "_result",
            unwrap_code_value_method(
                builder,
                interface_call(
                    builder,
                    aspect_interface(builder, "function"),
                    "call",
                    builder.field(builder.use(bind + "_function_aspect"), "value"),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry(
                            "function",
                            code_value_of(
                                builder, code_none(builder, loc(builder)), builder.use(bind + "_constructor")
                            ),
                        ),
                        entry("argument", payload),
                    ),
                ),
            ),
        ),
        builder.let(
            bind,
            unwrap_code_value_method(
                builder,
                cast_value(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.call_method(graph, "union_of", variant),
                    builder.use(bind + "_result"),
                ),
            ),
        ),
    ]


def tuple_arguments(builder, label, shape, specs):
    """Host statements binding the constant function's tuple argument (`shape`: the error when it is no tuple of as
    many parts as `specs`): `specs` are (bind, spec, shown) triples, a
    spec `None` taking the code value as it is (a dynamic value), else a `const_argument` spec (`shown` names the part
    in its errors). Every constant part is read before any failure leaves: the errors of all of them are the
    call's."""
    out = tuple_elements(builder, shape, argument(builder, "argument"), "__tuple", len(specs))
    out.append(target_builder.gather_let(builder, "__tuple_collector"))
    for i, (bind, spec, shown) in enumerate(specs):
        code_value = builder.call_method(builder.use("__tuple"), "get", builder.int_of(i))
        if spec is None:
            out.append(builder.let(bind, code_value))
        else:
            out.append(
                target_builder.part_option(
                    builder,
                    "__tuple_collector",
                    bind,
                    target_builder.spec_type(builder, spec),
                    lambda fail, code_value=code_value, spec=spec, bind=bind, shown=shown: const_argument(
                        builder, label, code_value, spec, bind, shown, fail
                    ),
                )
            )
    out.append(target_builder.fail_gathered(builder, "__tuple_collector", target_builder.fail_return(builder)))
    out += [target_builder.part_value(builder, bind) for bind, spec, _ in specs if spec is not None]
    return out


def _make(builder, top):
    """`make((graph, variant, payload))`."""
    const_function(
        builder,
        top,
        "make_definition",
        "themodel_dynamic.make",
        body(
            builder,
            *tuple_arguments(
                builder,
                "themodel_dynamic.make",
                "themodel_dynamic.make: the argument is (graph, variant, payload)",
                [
                    ("__graph", ("object", lowered_object_type(builder, "graph")), "graph"),
                    ("__variant", ("object", builder.lower(_themodel(builder, "variant", "type"))), "variant"),
                    ("__payload_code", None, "payload"),
                ],
            ),
            *union_statements(
                builder, builder.use("__graph"), builder.use("__variant"), builder.use("__payload_code"), "__union"
            ),
            return_method(builder, ok_code_value(builder, builder.use("__union"))),
        ),
    )


def module(builder):
    top = []
    top.append(builder.let("themodel", builder.import_local("themodel", themodel.FILE)))
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())
    gen.typeof_function(builder, top, "themodel_dynamic")
    _graph_object(builder, top)
    _build(builder, top)
    _make(builder, top)
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(
                entry("graph", builder.record(entry("type", object_type(builder, "graph")))),
                entry("build", builder.use("build")),
                entry("make", builder.field(builder.use("make_definition"), "func")),
                entry("typeof", builder.field(builder.use("typeof_definition"), "func")),
            )
        )
    )
    return top
