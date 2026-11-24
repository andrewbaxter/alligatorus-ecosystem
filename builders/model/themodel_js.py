"""themodel-js.atz: a model's data structures on the js target (js-es2020.atz).

`build(model)` (a host function over a finished themodel.atz model) yields a graph, the model with a js type per
declared type, made with js.atz's host type forms: a struct is a declared js object type (`js.object` named as the
type, its fields the struct's, by name: a value is a plain js object `{x: 1.5, y: 2.5}`, made by converting a record
literal to it, its fields places), a union a declared tagged union (`js.tagged_declare` then `js.tagged_implementation`,
the variants keyed by name; a variant without a payload carries `undefined`), so structs and unions may contain each
other and themselves. On a graph `graph`:
- `graph.model(())` is the model; `graph.type(handle)` the js type of a declared type;
- `graph.type_of(ref)` the js type of any ref: `bool`; `number` for ints of up to 32 bits and floats, `bigint` for
  64-bit ints (js's two numbers); `string`; `bytes`, js.atz's `uint8array`; `js.array` of the element for lists; the
  tagged union of `some` and `none` (`undefined`) for options; and for maps a js `Map` (`graph.map(ref)`);
- `graph.map(ref)` the map of a map ref: `type()`, `entry()`, `new()`, `entries()` (an object), `type` a declared `Map`
  object type (one per map ref text: `map.size`, `map.get(key)` the untagged union of `some` (the value) and `none`
  (`undefined`), `map.set((key, value))`, `map.has(key)`, `map.delete(key)`), `new` its constructor (`new Map()`, a
  declaration value),
  `entries` the function `Array.from` over it (its entries as an array of `entry`, a record of the key at 0 and the
  value at 1: the js pair `[key, value]`); map keys must be bools, ints, floats or strings (a js Map compares any other
  key by identity, not by value: such a model is refused);
- `graph.constructor(variant)` the constructor of a union variant (a declaration value: lowered into a body it is
  callable over the payload, `()` for a variant without one), `graph.variant_type(variant)` its callable type,
  `graph.union_of(variant)` the variant's union type.

`make((graph, variant, payload))` is the constant function making a union value, as themodel-dynamic.atz's: `graph` and
`variant` constants, `payload` the payload code value; the result is typed by the variant's union.

A model this target cannot express (a map keyed by anything but a bool, int, float or string) panics in `build`, as
the model's own misuse does.
"""

from ..source_builder import entry
from ..target_builder import (
    argument,
    aspect_interface,
    interface_call,
    body,
    code_none,
    const_argument,
    const_function,
    code_value_of,
    aspect_lookup,
    loc,
    lowered_object_type,
    return_method,
    set_function,
    object_type,
    tuple_elements,
    xx,
)
from . import gen, themodel

FILE = "themodel-js.atz"
JS_FILE = "js-es2020.atz"


def _inner(builder, *fields):
    return builder.field(builder.use("inner"), *fields)


def _key(builder, unique):
    return builder.module_builder.as_(unique, builder.module_builder.types_constkey())


def _panic(builder, *parts):
    return builder.module_builder.panic(builder.concatenate(builder.string("themodel-js: "), *parts))


def _js(builder, name):
    """A js.atz binding (a type or a host function), in a body."""
    return builder.lower(builder.field(builder.use("js"), name))


def _js_type(builder, name):
    """A js.atz type as a dynamic type value (so differing arms of an `if` or `match` merge), in a body."""
    return builder.module_builder.as_(_js(builder, name), builder.module_builder.eval_type())


def _js_call(builder, name, *fields):
    """A call of js.atz's host function `name` over a record of `fields`, in a body."""
    return builder.call(_js(builder, name), builder.record(*fields))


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


def _function(builder, out, name, argument_type, result_type, body_):
    set_function(builder, out, "themodel_js", name, argument_type, result_type, body_)


def _themodel(builder, *path):
    return builder.field(builder.use("themodel"), *path)


def _type_map_type(builder):
    return builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.eval_type())


def _entry(builder, key, type_):
    """A `{key, type}` entry of js.atz's host forms."""
    return builder.record(
        entry("key", builder.module_builder.as_(key, builder.module_builder.types_constkey())), entry("type", type_)
    )


def _member(builder, name, type_):
    return builder.record(entry("name", builder.string(name)), entry("type", type_))


def _js_function_type(builder, parameters, result_type):
    """A js function type over host types, in a body."""
    return _js_call(
        builder,
        "host_function",
        entry("parameters", builder.list_new(builder.module_builder.eval_type(), *parameters)),
        entry("return_type", result_type),
        entry("throws", builder.option_none(builder.module_builder.eval_type())),
    )


MAP_PARTS = [("type", "eval_type"), ("entry", "eval_type"), ("new", "eval_value"), ("entries", "eval_value")]


def _map_object(builder, top):
    """The map information: an object (so it lifts into the code a generator makes), its parts read by accessor
    methods."""
    gen.parts_object(builder, top, "map_information", "themodel-js map", MAP_PARTS)


def _new_map(builder, key_type, value_type):
    """Host statements binding `__map_information` to a new map information over the js types `key_type` and
    `value_type`."""
    undefined = _js(builder, "undefined")
    return [
        builder.let("__map_type", _js_call(builder, "host_object", entry("name", builder.string("Map")))),
        builder.let(
            "__map_entry", _js_call(builder, "host_record_declare", entry("name", builder.string("Map entry")))
        ),
        _js_call(
            builder,
            "host_record_implementation",
            entry("record", builder.use("__map_entry")),
            entry(
                "fields",
                builder.list_new(
                    _entry_type(builder),
                    _entry(builder, builder.number(0), key_type),
                    _entry(builder, builder.number(1), value_type),
                ),
            ),
        ),
        builder.let(
            "__get_result",
            _js_call(
                builder,
                "host_union",
                entry(
                    "variants",
                    builder.list_new(
                        _entry_type(builder),
                        _entry(builder, builder.string("some"), value_type),
                        _entry(builder, builder.string("none"), undefined),
                    ),
                ),
            ),
        ),
        _js_call(
            builder,
            "host_members",
            entry("object", builder.use("__map_type")),
            entry("fields", builder.list_new(_member_type(builder), _member(builder, "size", _js(builder, "number")))),
            entry(
                "methods",
                builder.list_new(
                    _member_type(builder),
                    _member(builder, "get", _js_function_type(builder, [key_type], builder.use("__get_result"))),
                    _member(
                        builder, "set", _js_function_type(builder, [key_type, value_type], builder.use("__map_type"))
                    ),
                    _member(builder, "has", _js_function_type(builder, [key_type], _js(builder, "bool"))),
                    _member(builder, "delete", _js_function_type(builder, [key_type], _js(builder, "bool"))),
                ),
            ),
        ),
        builder.let(
            "__map_information",
            builder.call(
                builder.lower(builder.field(builder.use("map_information"), "new")),
                builder.record(
                    entry("type", builder.use("__map_type")),
                    entry("entry", builder.use("__map_entry")),
                    entry(
                        "new",
                        _js_call(
                            builder,
                            "global_function",
                            entry("name", builder.string("Map")),
                            entry(
                                "type",
                                _js_call(
                                    builder,
                                    "host_constructor",
                                    entry("parameters", builder.list_new(builder.module_builder.eval_type())),
                                    entry("return_type", builder.use("__map_type")),
                                    entry("throws", builder.option_none(builder.module_builder.eval_type())),
                                ),
                            ),
                        ),
                    ),
                    entry(
                        "entries",
                        _js_call(
                            builder,
                            "global_function",
                            entry("name", builder.string("Array.from")),
                            entry(
                                "type",
                                _js_function_type(
                                    builder,
                                    [builder.use("__map_type")],
                                    _js_call(builder, "host_array", entry("element", builder.use("__map_entry"))),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    ]


def _entry_type(builder):
    return builder.record(
        entry("key", builder.module_builder.types_constkey()), entry("type", builder.module_builder.eval_type())
    )


def _member_type(builder):
    return builder.record(
        entry("name", builder.module_builder.types_string()), entry("type", builder.module_builder.eval_type())
    )


def _graph_object(builder, top):
    top.append(builder.let("graph", builder.define_object(builder.use("definer"), "themodel js graph")))
    top.append(
        builder.object_implementation(
            builder.use("graph"),
            builder.record(
                entry("model", _themodel(builder, "model", "type")),
                entry("types", _type_map_type(builder)),
                entry("variants", _type_map_type(builder)),
                entry("unions", _type_map_type(builder)),
                entry(
                    "maps",
                    builder.map_type(builder.module_builder.types_string(), object_type(builder, "map_information")),
                ),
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

    for name, argument_name, map_name, what in [
        ("type", _themodel(builder, "handle", "type"), "types", "the type"),
        ("variant_type", _themodel(builder, "variant", "type"), "variants", "the variant"),
        ("union_of", _themodel(builder, "variant", "type"), "unions", "the variant"),
    ]:
        _method(
            builder,
            top,
            "graph",
            name,
            argument_name,
            builder.module_builder.eval_type(),
            lookup_in(map_name, builder.call_method_no_argument(builder.use("arg"), "id"), what),
        )
    _method(
        builder,
        top,
        "graph",
        "constructor",
        _themodel(builder, "variant", "type"),
        builder.module_builder.eval_value(),
        builder.sequence(
            builder.return_(
                builder.call(
                    builder.module_builder.eval_lower_empty(),
                    builder.call_method(builder.use("outer"), "variant_type", builder.use("arg")),
                ),
            )
        ),
    )

    def type_of(ref):
        return builder.call_method(builder.use("outer"), "type_of", ref)

    def int_type():
        return builder.if_else(
            builder.equal(builder.field(builder.use("__view"), "bits"), builder.int_of(64)),
            _js_type(builder, "bigint"),
            _js_type(builder, "number"),
        )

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
                    entry("bool", _js_type(builder, "bool")),
                    entry("int", int_type()),
                    entry("float", _js_type(builder, "number")),
                    entry("string", _js_type(builder, "string")),
                    entry(
                        "bytes",
                        builder.module_builder.as_(
                            builder.lower(builder.use("uint8array_type")), builder.module_builder.eval_type()
                        ),
                    ),
                    entry(
                        "list",
                        _js_call(
                            builder,
                            "host_array",
                            entry("element", type_of(builder.field(builder.use("__view"), "element"))),
                        ),
                    ),
                    entry(
                        "option",
                        _js_call(
                            builder,
                            "host_tagged",
                            entry(
                                "variants",
                                builder.list_new(
                                    _entry_type(builder),
                                    _entry(
                                        builder,
                                        builder.string("some"),
                                        type_of(builder.field(builder.use("__view"), "element")),
                                    ),
                                    _entry(builder, builder.string("none"), _js(builder, "undefined")),
                                ),
                            ),
                        ),
                    ),
                    entry(
                        "map",
                        builder.call_method_no_argument(
                            builder.call_method(builder.use("outer"), "map", builder.use("arg")), "type"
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
    key_allowed = builder.match_of(
        builder.call_method_no_argument(builder.use("__key_ref"), "view"),
        "__key_view",
        builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()),
        *[
            entry(tag, builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()))
            for tag in ["bool", "int", "float", "string"]
        ],
    )
    _method(
        builder,
        top,
        "graph",
        "map",
        _themodel(builder, "ref", "type"),
        object_type(builder, "map_information"),
        builder.sequence(
            builder.let("__text", builder.call(builder.lower(_themodel(builder, "ref_text")), builder.use("arg"))),
            builder.if_only(
                builder.call_method(_inner(builder, "maps"), "has", builder.use("__text")),
                builder.return_(builder.call_method(_inner(builder, "maps"), "get", builder.use("__text"))),
            ),
            builder.return_(builder.call_method(builder.use("outer"), "map_new", builder.use("arg"))),
        ),
    )

    def part(name):
        """The map ref's key or value ref (`name`)."""
        return builder.match_of(
            builder.call_method_no_argument(builder.use("arg"), "view"),
            "__view",
            _panic(builder, builder.string("not a map: "), builder.use("__text")),
            entry("map", builder.field(builder.use("__view"), name)),
        )

    _method(
        builder,
        top,
        "graph",
        "map_new",
        _themodel(builder, "ref", "type"),
        object_type(builder, "map_information"),
        builder.sequence(
            builder.let("__text", builder.call(builder.lower(_themodel(builder, "ref_text")), builder.use("arg"))),
            builder.let("__key_ref", part("key")),
            builder.let("__value_ref", part("value")),
            builder.if_only(
                builder.not_(key_allowed),
                _panic(
                    builder,
                    builder.string("a js Map compares keys that are not bools, ints, floats or strings by identity: "),
                    builder.use("__text"),
                ),
            ),
            *_new_map(builder, type_of(builder.use("__key_ref")), type_of(builder.use("__value_ref"))),
            builder.call_method(
                _inner(builder, "maps"), "put", builder.tuple(builder.use("__text"), builder.use("__map_information"))
            ),
            builder.return_(builder.use("__map_information")),
        ),
    )


def _build(builder, top):
    handle_type = builder.lower(_themodel(builder, "handle", "type"))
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
            builder.let(
                "types", builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_type())
            ),
            builder.let("struct_handles", builder.list_new(handle_type)),
            builder.let("union_handles", builder.list_new(handle_type)),
            # pass 1: every declared type gets its js type, so fields and variants may name any of them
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
                            builder.call_method(
                                builder.use("types"),
                                "put",
                                builder.tuple(
                                    _key(builder, builder.call_method_no_argument(builder.use("handle"), "id")),
                                    _js_call(
                                        builder,
                                        "host_object",
                                        entry("name", builder.call_method_no_argument(builder.use("handle"), "name")),
                                    ),
                                ),
                            ),
                            builder.push(builder.use("struct_handles"), builder.use("handle")),
                        ),
                    ),
                    entry(
                        "union",
                        builder.sequence(
                            builder.call_method(
                                builder.use("types"),
                                "put",
                                builder.tuple(
                                    _key(builder, builder.call_method_no_argument(builder.use("handle"), "id")),
                                    _js_call(
                                        builder,
                                        "host_tagged_declare",
                                        entry("name", builder.call_method_no_argument(builder.use("handle"), "name")),
                                    ),
                                ),
                            ),
                            builder.push(builder.use("union_handles"), builder.use("handle")),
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
                        entry(
                            "variants",
                            builder.map_new(
                                builder.module_builder.types_constkey(), builder.module_builder.eval_type()
                            ),
                        ),
                        entry(
                            "unions",
                            builder.map_new(
                                builder.module_builder.types_constkey(), builder.module_builder.eval_type()
                            ),
                        ),
                        entry(
                            "maps",
                            builder.map_new(
                                builder.module_builder.types_string(), lowered_object_type(builder, "map_information")
                            ),
                        ),
                    ),
                ),
            ),
            # pass 2: structs get their fields, unions their variants (and then their constructors)
            builder.foreach(
                builder.use("struct_handles"),
                "handle",
                builder.sequence(
                    builder.let("fields", builder.list_new(_member_type(builder))),
                    builder.foreach(
                        builder.call_method_no_argument(builder.use("handle"), "fields"),
                        "field",
                        builder.push(
                            builder.use("fields"),
                            builder.record(
                                entry("name", builder.call_method_no_argument(builder.use("field"), "name")),
                                entry(
                                    "type",
                                    builder.call_method(
                                        builder.use("built_graph"),
                                        "type_of",
                                        builder.call_method_no_argument(builder.use("field"), "type"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    _js_call(
                        builder,
                        "host_members",
                        entry("object", builder.call_method(builder.use("built_graph"), "type", builder.use("handle"))),
                        entry("fields", builder.use("fields")),
                        entry("methods", builder.list_new(_member_type(builder))),
                    ),
                ),
            ),
            builder.foreach(
                builder.use("union_handles"),
                "handle",
                builder.sequence(
                    builder.let(
                        "union_type", builder.call_method(builder.use("built_graph"), "type", builder.use("handle"))
                    ),
                    builder.let("variant_entries", builder.list_new(_entry_type(builder))),
                    builder.foreach(
                        builder.call_method_no_argument(builder.use("handle"), "variants"),
                        "variant",
                        builder.push(
                            builder.use("variant_entries"),
                            _entry(
                                builder,
                                builder.call_method_no_argument(builder.use("variant"), "name"),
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
                                    entry("none", _js_type(builder, "undefined")),
                                ),
                            ),
                        ),
                    ),
                    _js_call(
                        builder,
                        "host_tagged_implementation",
                        entry("type", builder.use("union_type")),
                        entry("variants", builder.use("variant_entries")),
                    ),
                    builder.foreach(
                        builder.call_method_no_argument(builder.use("handle"), "variants"),
                        "variant",
                        builder.sequence(
                            builder.let(
                                "variant_key",
                                _key(builder, builder.call_method_no_argument(builder.use("variant"), "id")),
                            ),
                            builder.call_method(
                                _graph_map(builder, "variants"),
                                "put",
                                builder.tuple(
                                    builder.use("variant_key"),
                                    _js_call(
                                        builder,
                                        "host_variant",
                                        entry("type", builder.use("union_type")),
                                        entry(
                                            "key",
                                            builder.module_builder.as_(
                                                builder.call_method_no_argument(builder.use("variant"), "name"),
                                                builder.module_builder.types_constkey(),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            builder.call_method(
                                _graph_map(builder, "unions"),
                                "put",
                                builder.tuple(builder.use("variant_key"), builder.use("union_type")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.use("built_graph")),
        ),
    )


def _graph_map(builder, name):
    """The graph `built_graph`'s map `name`, read through its accessor."""
    return builder.call_method_no_argument(builder.use("built_graph"), name + "_map")


def _accessors(builder, top):
    """Accessors of the graph's maps, for `build` (which fills them once the graph exists)."""
    for name in ["variants", "unions"]:
        _method(
            builder,
            top,
            "graph",
            name + "_map",
            builder.tuple(),
            _type_map_type(builder),
            builder.sequence(builder.return_(_inner(builder, name))),
        )


def _make(builder, top):
    """`make((graph, variant, payload))`: the variant's constructor type called through its function aspect over an
    empty value of it."""
    const_function(
        builder,
        top,
        "make_definition",
        "themodel_js.make",
        body(
            builder,
            *tuple_elements(
                builder,
                "themodel_js.make: the argument is (graph, variant, payload)",
                argument(builder, "argument"),
                "__tuple",
                3,
            ),
            *const_argument(
                builder,
                "themodel_js.make",
                builder.call_method(builder.use("__tuple"), "get", builder.int_of(0)),
                ("object", lowered_object_type(builder, "graph")),
                "__graph",
                "graph",
            ),
            *const_argument(
                builder,
                "themodel_js.make",
                builder.call_method(builder.use("__tuple"), "get", builder.int_of(1)),
                ("object", builder.lower(_themodel(builder, "variant", "type"))),
                "__variant",
                "variant",
            ),
            builder.let(
                "__variant_type", builder.call_method(builder.use("__graph"), "variant_type", builder.use("__variant"))
            ),
            builder.let(
                "__function_aspect",
                aspect_lookup(
                    builder, xx(builder), builder.use("__variant_type"), aspect_interface(builder, "function")
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("__function_aspect"), "is_some")),
                builder.module_builder.panic(builder.string("themodel-js: a variant constructor is not callable")),
            ),
            return_method(
                builder,
                interface_call(
                    builder,
                    aspect_interface(builder, "function"),
                    "call",
                    builder.field(builder.use("__function_aspect"), "value"),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry(
                            "function",
                            code_value_of(
                                builder,
                                code_none(builder, loc(builder)),
                                builder.call(builder.eval_builtin("value_empty"), builder.use("__variant_type")),
                            ),
                        ),
                        entry("argument", builder.call_method(builder.use("__tuple"), "get", builder.int_of(2))),
                    ),
                ),
            ),
        ),
    )


def module(builder):
    top = []
    top.append(builder.let("themodel", builder.import_local("themodel", themodel.FILE)))
    top.append(builder.let("js", builder.import_local("js", JS_FILE)))
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())
    top.append(builder.let("uint8array_type", builder.field(builder.use("js"), "uint8array", "type")))
    _map_object(builder, top)
    _graph_object(builder, top)
    _accessors(builder, top)
    _build(builder, top)
    _make(builder, top)
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(
                entry("graph", builder.record(entry("type", object_type(builder, "graph")))),
                entry("build", builder.use("build")),
                entry("make", builder.field(builder.use("make_definition"), "func")),
            )
        )
    )
    return top
