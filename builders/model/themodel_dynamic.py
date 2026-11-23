"""themodel-dynamic.atz: a model's data structures on the dynamic target, the one `builtins.define` builds for, so
the model's data exists on the host at compile time.

`build(model)` (a host function over a finished themodel.atz model) yields a graph, the model with a target type per
declared type: structs are declared record types of one definition set (`d.record`, so they may refer to each
other), unions declared unions whose variants carry the payload type (an empty record for a variant carrying
nothing); the set is finished before `build` returns. On a graph `g`:
- `g.model(())` is the model; `g.type(handle)` the target type of a declared type (a struct value is made by casting
  a record literal to it, `{x: 1.5 as double, y: 2.5 as double} as T`; its fields are places; a union value is
  read with `match` over the variant names);
- `g.type_of(ref)` the target type of any ref: `bool`, `byte`..`long` and `ubyte`..`ulong` for ints by signedness
  and width, `float`/`double`, `string`, `list(ubyte)` for bytes, `list(T)`, `option(T)`, and for maps
  `map((K, V))` with K and V boxed where primitive (`types.int_box` and kin: what the dynamic target's maps hold),
  so a map's values are unboxed by `as` when read;
- `g.boxed(ref)` the boxed form of a ref's type (the type itself when it is not a primitive);
- `g.ctor(variant)` the constructor of a union variant, a value (`eval.value`) a generator calls through its
  function aspect; `g.union_of(variant)` the variant's union type.

`typeof(x)` is the constant function yielding the type of the value `x` (for naming a builtin object's type, which
no type expression names); `make((g, variant, payload))` is the constant function making a union value: `g` and
`variant` are constants (a graph and a variant handle lowered into the caller's code), `payload` the payload value (`()`
for a variant without one); the result is typed by the variant's union.
"""

from .. import target_mb
from ..eco_mb import entry
from ..target_mb import (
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

FILE = "themodel-dynamic.atz"

INT_TYPES = {(True, 8): "byte", (True, 16): "short", (True, 32): "int", (True, 64): "long"}
INT_TYPES.update({(False, 8): "ubyte", (False, 16): "ushort", (False, 32): "uint", (False, 64): "ulong"})
FLOAT_TYPES = {32: "float", 64: "double"}


def _inner(builder, *fields):
    return builder.field(builder.use("inner"), *fields)


def _builtin_type(builder, name):
    """A builtin type as a run-time type value (so differing arms of an `if` or `match` merge)."""
    return builder.module_builder.as_(builder.module_builder.builtin("types", name), builder.module_builder.eval_type())


def _key(builder, unique):
    return builder.module_builder.as_(unique, builder.module_builder.types_constkey())


def _panic(builder, *parts):
    return builder.module_builder.panic(builder.concatenate(builder.string("themodel-dynamic: "), *parts))


def _method(builder, out, object_name, name, arg_type, result_type, body_):
    return_type = builder.option_type_some(result_type) if result_type is not None else builder.option_type_none()
    out.append(
        builder.method_implementation(
            builder.use(object_name),
            name,
            arg_type,
            return_type,
            builder.module_builder.option_none_type(),
            builder.stage(body_),
        )
    )


def _function(builder, out, name, arg_type, result_type, body_, exception=None):
    """A function of the set, bound as `name` (its value) from `name_b`; `ret` is None for one yielding nothing,
    `exc` its exception type."""
    set_function(builder, out, "themodel_dynamic", name, arg_type, result_type, body_, exception)


def _themodel(builder, *path):
    return builder.field(builder.use("tm"), *path)


def _type_map_type(builder):
    return builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.eval_type())


def _value_map_type(builder):
    return builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.eval_value())


def _graph_object(builder, top):
    top.append(builder.let("graph", builder.define_object(builder.use("d"), "themodel dynamic graph")))
    top.append(
        builder.object_implementation(
            builder.use("graph"),
            builder.record(
                entry("model", _themodel(builder, "model", "type")),
                entry("types", _type_map_type(builder)),
                entry("ctors", _value_map_type(builder)),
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
        "ctor",
        _themodel(builder, "variant", "type"),
        builder.module_builder.eval_value(),
        lookup_in("ctors", builder.call_method_no_argument(builder.use("arg"), "id"), "the variant"),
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
        """Nested ifs over the payload `__r` picking the builtin type."""
        out = _panic(builder, builder.string("no " + prefix + " type has that width"))
        for (signed, bits), name in reversed(list(table.items())):
            condition = builder.module_builder.if_of(
                [
                    (
                        builder.equal(builder.field(builder.use("__r"), "bits"), builder.int_of(bits)),
                        (
                            builder.field(builder.use("__r"), "signed")
                            if signed
                            else builder.not_(builder.field(builder.use("__r"), "signed"))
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
                builder.equal(builder.field(builder.use("__r"), "bits"), builder.int_of(bits)),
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
                    "__r",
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
                            builder.list_type(type_of(builder.field(builder.use("__r"), "elem"))),
                            builder.module_builder.eval_type(),
                        ),
                    ),
                    entry(
                        "option",
                        builder.module_builder.as_(
                            builder.call(
                                builder.module_builder.types_option(),
                                type_of(builder.field(builder.use("__r"), "elem")),
                            ),
                            builder.module_builder.eval_type(),
                        ),
                    ),
                    entry(
                        "map",
                        builder.module_builder.as_(
                            builder.map_type(
                                boxed(builder.field(builder.use("__r"), "key")),
                                boxed(builder.field(builder.use("__r"), "value")),
                            ),
                            builder.module_builder.eval_type(),
                        ),
                    ),
                    entry(
                        "named",
                        builder.call_method(builder.use("outer"), "type", builder.field(builder.use("__r"), "handle")),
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
                    "__r",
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
    typeof_value = builder.lower(builder.field(builder.use("typeof_b"), "func"))

    def handles_of(kind):
        return builder.use(kind + "hs")

    def builders_of(kind):
        return builder.use(kind + "bs")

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
            builder.let("d0", builder.define()),
            builder.let(
                "rb_t",
                builder.call(
                    typeof_value,
                    builder.call_method(builder.use("d0"), "record", builder.string("themodel-dynamic probe")),
                ),
            ),
            builder.let(
                "ub_t", builder.call(typeof_value, builder.call_method_no_argument(builder.use("d0"), "union"))
            ),
            builder.let("d2", builder.define()),
            builder.let(
                "types", builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_type())
            ),
            builder.let(
                "ctors", builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_value())
            ),
            builder.let(
                "unions", builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_type())
            ),
            builder.let("rhs", builder.list_new(handle_type)),
            builder.let("rbs", builder.list_new(builder.use("rb_t"))),
            builder.let("uhs", builder.list_new(handle_type)),
            builder.let("ubs", builder.list_new(builder.use("ub_t"))),
            # pass 1: every declared type gets its target type, so fields may name any of them
            builder.foreach(
                builder.call_method_no_argument(builder.use("arg"), "handles"),
                "h",
                builder.match_of(
                    builder.call_method_no_argument(builder.use("h"), "kind"),
                    "__k",
                    None,
                    entry(
                        "struct",
                        builder.sequence(
                            builder.let(
                                "rb",
                                builder.call_method(
                                    builder.use("d2"),
                                    "record",
                                    builder.call_method_no_argument(builder.use("h"), "name"),
                                ),
                            ),
                            builder.call_method(
                                builder.use("types"),
                                "put",
                                builder.tuple(
                                    _key(builder, builder.call_method_no_argument(builder.use("h"), "id")),
                                    builder.field(builder.use("rb"), "type"),
                                ),
                            ),
                            builder.push(handles_of("r"), builder.use("h")),
                            builder.push(builders_of("r"), builder.use("rb")),
                        ),
                    ),
                    entry(
                        "union",
                        builder.sequence(
                            builder.let("ub", builder.call_method_no_argument(builder.use("d2"), "union")),
                            builder.call_method(
                                builder.use("types"),
                                "put",
                                builder.tuple(
                                    _key(builder, builder.call_method_no_argument(builder.use("h"), "id")),
                                    builder.field(builder.use("ub"), "type"),
                                ),
                            ),
                            builder.push(handles_of("u"), builder.use("h")),
                            builder.push(builders_of("u"), builder.use("ub")),
                        ),
                    ),
                    entry(
                        "undefined",
                        _panic(
                            builder,
                            builder.string("type "),
                            builder.call_method_no_argument(builder.use("h"), "name"),
                            builder.string(" is not defined"),
                        ),
                    ),
                ),
            ),
            builder.let(
                "g",
                builder.call(
                    builder.lower(builder.field(builder.use("graph"), "new")),
                    builder.record(
                        entry("model", builder.use("arg")),
                        entry("types", builder.use("types")),
                        entry("ctors", builder.use("ctors")),
                        entry("unions", builder.use("unions")),
                    ),
                ),
            ),
            # pass 2: structs get their fields, unions their variants
            builder.let("i", builder.int_of(0)),
            builder.foreach(
                handles_of("r"),
                "h",
                builder.sequence(
                    builder.let("rb", builder.call_method(builders_of("r"), "get", builder.use("i"))),
                    builder.let(
                        "fields",
                        builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_type()),
                    ),
                    builder.foreach(
                        builder.call_method_no_argument(builder.use("h"), "fields"),
                        "f",
                        builder.call_method(
                            builder.use("fields"),
                            "put",
                            builder.tuple(
                                builder.module_builder.as_(
                                    builder.call_method_no_argument(builder.use("f"), "name"),
                                    builder.module_builder.types_constkey(),
                                ),
                                builder.call_method(
                                    builder.use("g"),
                                    "type_of",
                                    builder.call_method_no_argument(builder.use("f"), "type"),
                                ),
                            ),
                        ),
                    ),
                    builder.call_method(
                        builder.use("rb"),
                        "impl",
                        builder.call(builder.module_builder.builtin("types", "record"), builder.use("fields")),
                    ),
                    builder.increment(builder.use("i")),
                ),
            ),
            builder.module_builder.set(builder.use("i"), builder.int_of(0)),
            builder.foreach(
                handles_of("u"),
                "h",
                builder.sequence(
                    builder.let("ub", builder.call_method(builders_of("u"), "get", builder.use("i"))),
                    builder.foreach(
                        builder.call_method_no_argument(builder.use("h"), "variants"),
                        "v",
                        builder.sequence(
                            builder.let(
                                "pt",
                                builder.match_of(
                                    builder.call_method_no_argument(builder.use("v"), "payload"),
                                    "__pl",
                                    None,
                                    entry(
                                        "some", builder.call_method(builder.use("g"), "type_of", builder.use("__pl"))
                                    ),
                                    entry(
                                        "none",
                                        builder.module_builder.as_(empty_fields(), builder.module_builder.eval_type()),
                                    ),
                                ),
                            ),
                            builder.let(
                                "ctor",
                                builder.call_method(
                                    builder.use("ub"),
                                    "variant",
                                    builder.record(
                                        entry(
                                            "tag",
                                            builder.module_builder.as_(
                                                builder.call_method_no_argument(builder.use("v"), "name"),
                                                builder.module_builder.types_constkey(),
                                            ),
                                        ),
                                        entry("type_ref", builder.use("pt")),
                                    ),
                                ),
                            ),
                            builder.call_method(
                                builder.use("ctors"),
                                "put",
                                builder.tuple(
                                    _key(builder, builder.call_method_no_argument(builder.use("v"), "id")),
                                    builder.use("ctor"),
                                ),
                            ),
                            builder.call_method(
                                builder.use("unions"),
                                "put",
                                builder.tuple(
                                    _key(builder, builder.call_method_no_argument(builder.use("v"), "id")),
                                    builder.field(builder.use("ub"), "type"),
                                ),
                            ),
                        ),
                    ),
                    builder.increment(builder.use("i")),
                ),
            ),
            builder.finish(builder.use("d2")),
            builder.return_(builder.use("g")),
        ),
        # a definition function (its set's `finish` throws the set's compile errors to module code)
        exception=errors_type(builder),
    )


def union_statements(builder, graph, variant, payload, bind):
    """Host statements (in a constant function, `arg` its `{xx, loc, ...}`) binding `bind` to the code value of the
    union value of the variant `variant` (a variant handle) of the graph `g` over the payload code value `payload`:
    the variant's constructor called through its function aspect, the result cast to the variant's union type."""
    return [
        builder.let(bind + "_ctor", builder.call_method(graph, "ctor", variant)),
        builder.let(
            bind + "_fa",
            aspect_lookup(
                builder,
                xx(builder),
                value_type(builder, builder.use(bind + "_ctor")),
                aspect_interface(builder, "function"),
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use(bind + "_fa"), "is_some")),
            builder.module_builder.panic(builder.string("themodel-dynamic: a variant constructor is not callable")),
        ),
        builder.let(
            bind + "_r",
            unwrap_code_value_method(
                builder,
                interface_call(
                    builder,
                    aspect_interface(builder, "function"),
                    "call",
                    builder.field(builder.use(bind + "_fa"), "value"),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry(
                            "function",
                            code_value_of(builder, code_none(builder, loc(builder)), builder.use(bind + "_ctor")),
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
                    builder.use(bind + "_r"),
                ),
            ),
        ),
    ]


def tuple_arguments(builder, label, shape, specs):
    """Host statements binding the constant function's tuple argument (`shape`: the error when it is no tuple of as
    many parts as `specs`): `specs` are (bind, spec, shown) triples, a
    spec `None` taking the code value as it is (a run-time value), else a `const_arg` spec (`shown` names the part
    in its errors). Every constant part is read before any failure leaves: the errors of all of them are the
    call's."""
    out = tuple_elements(builder, shape, argument(builder, "argument"), "__t", len(specs))
    out.append(target_mb.gather_let(builder, "__tac"))
    for i, (bind, spec, shown) in enumerate(specs):
        code_value = builder.call_method(builder.use("__t"), "get", builder.int_of(i))
        if spec is None:
            out.append(builder.let(bind, code_value))
        else:
            out.append(
                target_mb.part_option(
                    builder,
                    "__tac",
                    bind,
                    target_mb.spec_type(builder, spec),
                    lambda fail, code_value=code_value, spec=spec, bind=bind, shown=shown: const_argument(
                        builder, label, code_value, spec, bind, shown, fail
                    ),
                )
            )
    out.append(target_mb.fail_gathered(builder, "__tac", target_mb.fail_return(builder)))
    out += [target_mb.part_value(builder, bind) for bind, spec, _ in specs if spec is not None]
    return out


def _make(builder, top):
    """`make((g, variant, payload))`."""
    const_function(
        builder,
        top,
        "make_b",
        "themodel_dynamic.make",
        body(
            builder,
            *tuple_arguments(
                builder,
                "themodel_dynamic.make",
                "themodel_dynamic.make: the argument is (graph, variant, payload)",
                [
                    ("__g", ("obj", lowered_object_type(builder, "graph")), "graph"),
                    ("__v", ("obj", builder.lower(_themodel(builder, "variant", "type"))), "variant"),
                    ("__p", None, "payload"),
                ],
            ),
            *union_statements(builder, builder.use("__g"), builder.use("__v"), builder.use("__p"), "__u"),
            return_method(builder, ok_code_value(builder, builder.use("__u"))),
        ),
    )


def module(builder):
    top = []
    top.append(builder.let("tm", builder.import_local("tm", themodel.FILE)))
    top.append(builder.let("d", builder.define()))
    top.append(builder.option_type_let())
    gen.typeof_function(builder, top, "themodel_dynamic")
    _graph_object(builder, top)
    _build(builder, top)
    _make(builder, top)
    top.append(builder.finish(builder.use("d")))
    top.append(
        builder.return_(
            builder.record(
                entry("graph", builder.record(entry("type", object_type(builder, "graph")))),
                entry("build", builder.use("build")),
                entry("make", builder.field(builder.use("make_b"), "func")),
                entry("typeof", builder.field(builder.use("typeof_b"), "func")),
            )
        )
    )
    return top
