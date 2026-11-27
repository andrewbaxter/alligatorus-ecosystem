"""themodel_llvm.atz: a model's data structures on the llvm target (llvm_ir_22.atz), over the llvm collection
libraries (vec_llvm.atz, option_llvm.atz, union_llvm.atz, map_llvm.atz, box_llvm.atz).

`build(model)` is the constant function making a finished themodel.atz model's types (`model` a constant: lowered
into the caller's code) and yielding a graph (an object, a constant the caller lowers into the code it makes). Its
failing host function `build_host({xx, loc, model})` does the same where a model is a host value: in a constant
function's body that makes the model (and what needs it, as inarybay_llvm.atz's codecs do). A
struct is a declared llvm record (`record_declare`, then `record_implementation` with its fields by name: a value is
made by casting a record literal to it, its fields are places; a field that drops is an owned field of the record), a
union a declared union (`union.declare` over its variant names, then `union.implement` with each variant's payload type,
the target's unit for a variant carrying nothing). Every type is declared before any is implemented, then each is
implemented after the types its fields and payloads hold by value. Refs map to: `i1` for bools; `i8`..`i64` and
`u8`..`u64` for ints by signedness and width; `f32`/`f64` for floats; for strings and bytes the owned byte vec
(vec_llvm.atz's `type` over `u8`, text as its UTF-8 bytes); for lists the owned vec of the element; for options
option_llvm.atz's option of the element; for maps map_llvm.atz's owned map (its key type must have values.atz's hash and
eq aspects); for named refs the declared type, or its box. Collection types are made once per ref text.

Recursion: a type reached again while it is being implemented (it holds itself by value: directly, or through other
types, options, lists or maps) is boxed, and every named ref to it (`type_of`, so every field, payload, option, list and
map element naming it) is then its box: box_llvm.atz's owned box of one value of the type (declared when the type is
first reached busy, `host_declare`, and defined once it is implemented, `host_define`), whose drop drops the value and
frees the block. Which type of a cycle is boxed follows the model's declaration order (the first type of the cycle to be
implemented is the one reached while busy): `Node{next: option(Node)}` boxes `Node`; `A{b: option(B)}`, `B{a:
option(A)}` with `A` declared first boxes `A` alone (`B` is held by value in `A`, `A` by box in `B`).
`graph.type(handle)` stays the type itself (what record literals cast to and what `box` takes); `graph.boxed(handle)`
says whether named refs to it are boxed, `graph.box(handle)` is the declared box of a boxed type (box_llvm.atz's
`box_declaration`: `type()` the box, `ref()`/`mut()` its borrows); a box's `get()` is the value's place
(`box.get().value`), as the type's memory form: the record, or a union's declared view (an owned union's under).
`box((graph, handle, value))` is the constant function moving `value` into a fresh box (owned); it is a compile error
for a type that is not boxed.

A struct with no fields is a declared record with no fields (`{}`): llvm-ir refuses a record literal cast to it (an
empty composite has no llvm value), so its value is `values.zero(g.type(handle))` (values.atz; the aggregate's
`zeroinitializer`).

On a graph `graph`:
- `graph.model(())` is the model; `graph.type(handle)` the type of a declared type; `graph.union_of(variant)` the union
  of a variant; `graph.constructor(variant)` its constructor (a lowering wrapper: lowered into a body it is callable
  over the payload, `()` for a variant carrying nothing); `graph.boxed(handle)`, `graph.box(handle)` as above;
- `graph.bytes(())` the byte vec (`vector_information`) strings and bytes are;
- `graph.type_of(ref)` the type of a ref of the model (every field's and payload's, made by `build`), `graph.list(ref)`
  the `vector_information` of a list ref (`type()` the owned vec, `own()` its adopting type, `ref()`/`mut()` its borrow
  types, `raw()` the unowned handle, `new()` the constructor), `graph.option(ref)` the `option_information` of an
  option ref (`type()`, `ref()`, `mut()`, and the constructors `some()`, `none()`, `of()`), `graph.map(ref)` the
  `map_information` of a map ref (`type()`, `own()`, `ref()`, `mut()`, `raw()`, `new()`);
- refs the model does not have (a generator's own: a list of a field's type) are made by the host functions
  `type_of({xx, loc, graph, ref})`, `list_of(...)`, `option_of(...)` and `map_of(...)` (failing: eresults), which
  make a collection type the first time a ref needs it, in the caller's context (`xx`), and keep it in the graph.

`make((graph, variant, payload))` is the constant function making a union value, as themodel_dynamic.atz's: `graph` and
`variant` constants, `payload` the payload code value (`()` for a variant carrying nothing); the result is typed by
the variant's union. `typeof(x)` is the constant function yielding the type of the value `x`, as
themodel_dynamic.atz's (for naming the type of a value where no type expression names it).

A model this target cannot express (a map whose key has no hash or eq) is a compile error of the `build` call.

Staging: a definition set function's body is host code one stage below the module (`_llvm` lowers a module binding
into it).
"""

import functools

from .. import target_builder
from ..source_builder import entry
from ..memory import box
from ..target_builder import (
    Fail,
    argument,
    body,
    const_argument,
    const_eval_in,
    const_function,
    error_code_value,
    fail_error,
    fail_errors,
    graft,
    host_call_record,
    loc,
    lowered_object_type,
    macro_fields,
    macro_result,
    must_ok,
    ok_code_value,
    return_method,
    set_function,
    object_type,
    unwrap_code_value_method,
    unwrap_method,
    xx,
)
from . import gen, themodel

FILE = "themodel_llvm.atz"
LLVM_FILE = "llvm_ir_22.atz"
LIBRARIES = [
    ("vec", "vec_llvm.atz"),
    ("option", "option_llvm.atz"),
    ("union", "union_llvm.atz"),
    ("map", "map_llvm.atz"),
]

INT_TYPES = {(True, 8): "i8", (True, 16): "i16", (True, 32): "i32", (True, 64): "i64"}
INT_TYPES.update({(False, 8): "u8", (False, 16): "u16", (False, 32): "u32", (False, 64): "u64"})
FLOAT_TYPES = {32: "f32", 64: "f64"}

FUNCTIONS = ["type_of", "list_of", "option_of", "option_of_type", "map_of", "box_of", "implement", "build_host"]

# The collection information objects: their parts, read by accessor methods (`eval_type` parts are types the library's
# constant function yields, `types_lower_empty` parts its constructors).
COLLECTION_INFORMATION_OBJECTS = {
    "vector_information": [
        ("type", "eval_type"),
        ("ref", "eval_type"),
        ("mut", "eval_type"),
        ("new", "types_lower_empty"),
    ],
    "option_information": [
        ("type", "eval_type"),
        ("ref", "eval_type"),
        ("mut", "eval_type"),
        ("some", "types_lower_empty"),
        ("none", "types_lower_empty"),
        ("of", "types_lower_empty"),
    ],
    "map_information": [
        ("type", "eval_type"),
        ("ref", "eval_type"),
        ("mut", "eval_type"),
        ("new", "types_lower_empty"),
    ],
}

# The collection host functions (`<name>_of`): the graph map keeping them by ref text, the ref variant and its payload
# fields (their types are the library's constant function's argument: one lowered, several as a tuple), the library
# (a `LIBRARIES` binding) and the information object made of the result.
COLLECTIONS = [
    ("list_of", "lists", "list", ["element"], "vec", "vector_information"),
    ("option_of", "options", "option", ["element"], "option", "option_information"),
    ("map_of", "maps", "map", ["key", "value"], "map", "map_information"),
]

# The graph's maps: name, key type, value type (builder names on `builder.module_builder`, an information object, or
# `box_declaration`: box_llvm.atz's declared box). `done` and `busy` are sets of handle ids (the host has no set type: a
# map to a constant one); `boxes` holds the boxed types' declared boxes, `box_constructors` their constructors once the
# types are implemented.
GRAPH_MAPS = [
    ("types", "types_constkey", "eval_type"),
    ("unions", "types_constkey", "eval_type"),
    ("constructors", "types_constkey", "types_lower_empty"),
    ("done", "types_constkey", "types_int_box"),
    ("busy", "types_constkey", "types_int_box"),
    ("boxes", "types_constkey", "box_declaration"),
    ("box_constructors", "types_constkey", "eval_value"),
    ("refs", "types_string", "eval_type"),
    ("lists", "types_string", "vector_information"),
    ("options", "types_string", "option_information"),
    ("maps", "types_string", "map_information"),
]


def _inner(builder, *fields):
    return builder.field(builder.use("inner"), *fields)


def _key(builder, unique):
    return builder.module_builder.as_(unique, builder.module_builder.types_constkey())


def _themodel(builder, *path):
    return builder.field(builder.use("themodel"), *path)


def _llvm(builder, name):
    """An llvm-ir binding (a type, a host form), in a body."""
    return builder.lower(builder.field(builder.use("llvm"), name))


def _llvm_type(builder, name):
    """An llvm type as a dynamic type value (so differing arms of an `if` or `match` merge), in a body."""
    return builder.module_builder.as_(_llvm(builder, name), builder.module_builder.eval_type())


def _builder_type(builder, name):
    """A builder type by its `builder.module_builder` name, an information object's type or `box_declaration` (at module
    level)."""
    if name in COLLECTION_INFORMATION_OBJECTS:
        return object_type(builder, name)
    if name == "box_declaration":
        return builder.use("box_declaration_type")
    return getattr(builder.module_builder, name)()


def _lowered_builder_type(builder, name):
    """`_builder_type` in a body."""
    if name in COLLECTION_INFORMATION_OBJECTS:
        return lowered_object_type(builder, name)
    if name == "box_declaration":
        return builder.lower(builder.use("box_declaration_type"))
    return getattr(builder.module_builder, name)()


def _method(builder, out, object_name, name, argument_type, result_type, body_):
    out.append(
        builder.method_implementation(
            builder.use(object_name),
            name,
            argument_type,
            builder.option_type_some(result_type),
            builder.module_builder.option_none_type(),
            builder.stage(body_),
        )
    )


def _host_fail(builder):
    """The `Fail` of a failing host function's body: its messages and errors leave it as its error result."""
    return Fail(
        lambda message: fail_error(builder, loc(builder), message), lambda errors: fail_errors(builder, errors), True
    )


def _key_stage(builder, name):
    """A name (a host string) as a staged constant key expression."""
    return builder.stage(builder.lower(name))


def _macro(builder, label, library_function, staged_argument, bind, fields, values_=()):
    """In a failing host function taking `{xx, loc, ...}`: binds `bind_<field>`/`bind_<value>` from the record the
    library's constant function `library_function` yields for the staged argument `staged_argument`, run in the caller's
    context.
    """
    return [
        builder.let(bind + "_code_value", must_ok(builder, macro_result(builder, library_function, staged_argument))),
        *macro_fields(builder, label, bind, fields, values_, fail=_host_fail(builder)),
    ]


# The type parts every collection information object has (`COLLECTION_INFORMATION_OBJECTS`).
COLLECTION_TYPES = ["type", "ref", "mut"]


def _collection_types_result(builder):
    """The host record `collection_types` yields: the fields of the collection library's result and its types."""
    return builder.record(
        entry(
            "fields",
            builder.map_type(builder.module_builder.types_constkey(), target_builder.eresult_code_value_type(builder)),
        ),
        *[entry(part, builder.module_builder.eval_type()) for part in COLLECTION_TYPES],
    )


def _collection_types(builder):
    """The module function `collection_types{xx, loc, collection_code_value}`: the record fields of the code value a
    collection library's constant function yields and its types `type`, `ref` and `mut` (all of them taken before their
    errors leave)."""

    def function_body():
        fail = target_builder.fail_eresult(builder, _collection_types_result(builder), loc(builder))
        return body(
            builder,
            builder.let("collection_code_value", argument(builder, "collection_code_value")),
            *macro_fields(builder, "themodel_llvm", "collection", COLLECTION_TYPES, fail=fail),
            return_method(
                builder,
                builder.eresult_ok(
                    _collection_types_result(builder),
                    builder.record(
                        entry("fields", builder.use("collection_record_fields")),
                        *[entry(part, builder.use("collection_" + part)) for part in COLLECTION_TYPES],
                    ),
                ),
            ),
        )

    return target_builder.module_function(
        builder,
        "collection_types",
        [
            *gen.context_fields(builder),
            ("collection_code_value", functools.partial(target_builder.code_value_type, builder)),
        ],
        lambda: builder.call(builder.module_builder.types_eresult(), _collection_types_result(builder)),
        function_body,
    )


def _collection_macro(builder, library_function, staged_argument, values_):
    """In a failing host function taking `{xx, loc, ...}`: binds `collection_<part>` (each type part, then each value
    part `values_`) from the record the collection library's constant function `library_function` yields for the staged
    argument `staged_argument`, run in the caller's context."""
    return [
        builder.let(
            "collection",
            must_ok(
                builder,
                target_builder.module_function_call(
                    builder,
                    _collection_types(builder),
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry(
                        "collection_code_value",
                        must_ok(builder, macro_result(builder, library_function, staged_argument)),
                    ),
                ),
            ),
        ),
        *[
            builder.let("collection_" + part, builder.field(builder.use("collection"), part))
            for part in COLLECTION_TYPES
        ],
        *[
            builder.let(
                "collection_" + part,
                target_builder.code_value_value(
                    builder,
                    target_builder.unwrap_or(
                        builder,
                        builder.call_method(
                            builder.field(builder.use("collection"), "fields"), "get", builder.string(part)
                        ),
                        _host_fail(builder),
                    ),
                ),
            )
            for part in values_
        ],
    ]


def _information_parts(information):
    """An information object's type parts and constructor parts."""
    types_ = [part for part, kind in COLLECTION_INFORMATION_OBJECTS[information] if kind == "eval_type"]
    return types_, [part for part, kind in COLLECTION_INFORMATION_OBJECTS[information] if kind == "types_lower_empty"]


def _information_new(builder, information, bind):
    """The information object `information` made of the bindings `bind_<part>` (`_macro`'s): constructors as their host
    data."""
    types_, values_ = _information_parts(information)
    return builder.call(
        builder.lower(builder.field(builder.use(information), "new")),
        builder.record(
            *[entry(part, builder.use(bind + "_" + part)) for part in types_],
            *[entry(part, target_builder.wrapper_data(builder, builder.use(bind + "_" + part))) for part in values_],
        ),
    )


def _collection_information_objects(builder, top):
    for object_name, parts in COLLECTION_INFORMATION_OBJECTS.items():
        gen.parts_object(builder, top, object_name, "themodel_llvm " + object_name, parts)


def _graph_object(builder, top):
    top.append(builder.let("graph", builder.define_object(builder.use("definer"), "themodel_llvm graph")))
    top.append(
        builder.object_implementation(
            builder.use("graph"),
            builder.record(
                entry("model", _themodel(builder, "model", "type")),
                entry("bytes", object_type(builder, "vector_information")),
                *[
                    entry(
                        map_name,
                        builder.map_type(
                            getattr(builder.module_builder, key_type)(), _builder_type(builder, value_type)
                        ),
                    )
                    for map_name, key_type, value_type in GRAPH_MAPS
                ],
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
    _method(
        builder,
        top,
        "graph",
        "bytes",
        builder.tuple(),
        object_type(builder, "vector_information"),
        builder.sequence(builder.return_(_inner(builder, "bytes"))),
    )
    # the maps, for the set's host functions (an object's fields are its own)
    for map_name, key_type, value_type in GRAPH_MAPS:
        _method(
            builder,
            top,
            "graph",
            map_name + "_map",
            builder.tuple(),
            builder.map_type(getattr(builder.module_builder, key_type)(), _builder_type(builder, value_type)),
            builder.sequence(builder.return_(_inner(builder, map_name))),
        )

    def lookup_in(map_name, key, what):
        return gen.map_lookup(
            builder,
            _inner(builder, map_name),
            key,
            builder.module_builder.panic(builder.string("themodel_llvm: " + what + " is not of this graph's model")),
        )

    for name, argument_type, map_name, result_type, what in [
        ("type", _themodel(builder, "handle", "type"), "types", builder.module_builder.eval_type(), "the type"),
        (
            "union_of",
            _themodel(builder, "variant", "type"),
            "unions",
            builder.module_builder.eval_type(),
            "the variant",
        ),
        (
            "constructor",
            _themodel(builder, "variant", "type"),
            "constructors",
            builder.module_builder.types_lower_empty(),
            "the variant",
        ),
    ]:
        _method(
            builder,
            top,
            "graph",
            name,
            argument_type,
            result_type,
            lookup_in(map_name, builder.call_method_no_argument(builder.use("arg"), "id"), what),
        )
    _method(
        builder,
        top,
        "graph",
        "box",
        _themodel(builder, "handle", "type"),
        builder.use("box_declaration_type"),
        gen.map_lookup(
            builder,
            _inner(builder, "boxes"),
            builder.call_method_no_argument(builder.use("arg"), "id"),
            builder.module_builder.panic(
                builder.concatenate(
                    builder.string("themodel_llvm: the type "),
                    builder.call_method_no_argument(builder.use("arg"), "name"),
                    builder.string(" is held by value (not boxed), or is not of this graph's model"),
                )
            ),
        ),
    )
    _method(
        builder,
        top,
        "graph",
        "boxed",
        _themodel(builder, "handle", "type"),
        builder.module_builder.types_bool(),
        builder.sequence(
            builder.return_(
                builder.call_method(
                    _inner(builder, "boxes"),
                    "has",
                    _key(builder, builder.call_method_no_argument(builder.use("arg"), "id")),
                )
            )
        ),
    )
    # the types of the model's own refs (every one made by `build`), by ref text
    for name, map_name, result_type in [
        ("type_of", "refs", builder.module_builder.eval_type()),
        ("list", "lists", object_type(builder, "vector_information")),
        ("option", "options", object_type(builder, "option_information")),
        ("map", "maps", object_type(builder, "map_information")),
    ]:
        _method(
            builder,
            top,
            "graph",
            name,
            _themodel(builder, "ref", "type"),
            result_type,
            builder.sequence(
                builder.let("__text", builder.call(builder.lower(_themodel(builder, "ref_text")), builder.use("arg"))),
                builder.if_only(
                    builder.not_(builder.call_method(_inner(builder, map_name), "has", builder.use("__text"))),
                    builder.module_builder.panic(
                        builder.concatenate(
                            builder.string("themodel_llvm: "),
                            builder.use("__text"),
                            builder.string(
                                " is no ref of this graph's model (the host function " + name + "_of makes others)"
                            ),
                        )
                    ),
                ),
                builder.return_(builder.call_method(_inner(builder, map_name), "get", builder.use("__text"))),
            ),
        )


def _graph_map(builder, graph, name):
    """The graph `graph`'s map `name` (in a host function body)."""
    return builder.call_method_no_argument(graph, name + "_map")


def _part_binding(field):
    """The binding of a collection ref's payload field's type (`element`, `key`, `value`)."""
    return {"element": "__element", "key": "__key", "value": "__value"}[field]


def _ref_arguments(builder, ref):
    return [
        entry("xx", xx(builder)),
        entry("loc", loc(builder)),
        entry("graph", argument(builder, "graph")),
        entry("ref", ref),
    ]


def _handle_arguments(builder, graph, handle):
    return [entry("xx", xx(builder)), entry("loc", loc(builder)), entry("graph", graph), entry("handle", handle)]


def _ref_functions(builder, top):
    """The failing host functions `type_of`, `list_of`, `option_of`, `map_of` (over `{xx, loc, graph, ref}`), then
    `box_of` and `implement` (over `{xx, loc, graph, handle}`)."""
    argument_type = builder.record(
        entry("xx", target_builder.xx_type(builder)),
        entry("loc", target_builder.loc_type(builder)),
        entry("graph", object_type(builder, "graph")),
        entry("ref", _themodel(builder, "ref", "type")),
    )
    graph = argument(builder, "graph")
    text = builder.call(builder.lower(_themodel(builder, "ref_text")), argument(builder, "ref"))

    def cached(map_name, compute):
        """The cached entry of the ref's text in `map_name`, else `compute` (statements binding `__new`) stored."""
        return builder.sequence(
            builder.let("__text", text),
            builder.if_only(
                builder.call_method(_graph_map(builder, graph, map_name), "has", builder.use("__text")),
                builder.return_(
                    builder.call_method(_graph_map(builder, graph, map_name), "get", builder.use("__text"))
                ),
            ),
            *compute,
            builder.call_method(
                _graph_map(builder, graph, map_name), "put", builder.tuple(builder.use("__text"), builder.use("__new"))
            ),
            builder.return_(builder.use("__new")),
        )

    def part(name, fields):
        """The ref's view as the variant `name`, its payload bound to `__payload` (any other variant is a bug of the
        caller)."""
        return builder.let(
            "__payload",
            builder.match_of(
                builder.call_method_no_argument(argument(builder, "ref"), "view"),
                "__view",
                builder.module_builder.panic(
                    builder.concatenate(builder.string("themodel_llvm: not a " + name + " ref: "), text)
                ),
                entry(
                    name,
                    builder.record(*[entry(field, builder.field(builder.use("__view"), field)) for field in fields]),
                ),
            ),
        )

    def ref_type(ref):
        """The type of the ref `ref` (a recursive call: a named ref implements its type first)."""
        return host_call_record(builder, "type_of", *_ref_arguments(builder, ref))

    # the collections: the library's type over the payload's types, kept as an information object
    for name, map_name, variant, fields, library, information in COLLECTIONS:
        _, values_ = _information_parts(information)
        lowered = [builder.lower(builder.use(_part_binding(field))) for field in fields]
        set_function(
            builder,
            top,
            "themodel_llvm",
            name,
            argument_type,
            object_type(builder, information),
            cached(
                map_name,
                [
                    part(variant, fields),
                    *[
                        builder.let(_part_binding(field), ref_type(builder.field(builder.use("__payload"), field)))
                        for field in fields
                    ],
                    *(
                        # an option is the one over its element's type (`option_of_type`)
                        [
                            builder.let(
                                "__new",
                                host_call_record(
                                    builder,
                                    "option_of_type",
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("graph", graph),
                                    entry("type", builder.use(_part_binding("element"))),
                                ),
                            )
                        ]
                        if name == "option_of"
                        else [
                            *_collection_macro(
                                builder,
                                builder.field(builder.use(library), "type"),
                                lowered[0] if len(lowered) == 1 else builder.tuple(*lowered),
                                values_,
                            ),
                            builder.let("__new", _information_new(builder, information, "collection")),
                        ]
                    ),
                ],
            ),
            fails=True,
            declare=False,
        )

    # `option_of_type({xx, loc, graph, type})`: the option over a type given directly, for a holder of a boxed type's
    # value as the type itself (inarybay_llvm's slots: the value a pass makes, boxed only when a field, payload or
    # element takes it); made per call (no ref to key a cache on: the caller keeps one per holder).
    _, option_values = _information_parts("option_information")
    set_function(
        builder,
        top,
        "themodel_llvm",
        "option_of_type",
        builder.record(
            entry("xx", target_builder.xx_type(builder)),
            entry("loc", target_builder.loc_type(builder)),
            entry("graph", object_type(builder, "graph")),
            entry("type", builder.module_builder.eval_type()),
        ),
        object_type(builder, "option_information"),
        builder.sequence(
            builder.let("__element", argument(builder, "type")),
            *_collection_macro(
                builder,
                builder.field(builder.use("option"), "type"),
                builder.lower(builder.use("__element")),
                option_values,
            ),
            builder.return_(_information_new(builder, "option_information", "collection")),
        ),
        fails=True,
        declare=False,
    )

    def int_type():
        return builder.module_builder.if_of(
            [
                (
                    target_builder.and_bool(
                        builder,
                        builder.equal(
                            builder.field(builder.use("__view"), "signed"),
                            builder.module_builder.as_(builder.boolean(signed), builder.module_builder.types_bool()),
                        ),
                        builder.equal(builder.field(builder.use("__view"), "bits"), builder.int_of(bits)),
                    ),
                    _llvm_type(builder, name),
                )
                for (signed, bits), name in INT_TYPES.items()
            ],
            builder.module_builder.panic(
                builder.string("themodel_llvm: an int ref of a width the model does not have")
            ),
        )

    def float_type():
        return builder.if_else(
            builder.equal(builder.field(builder.use("__view"), "bits"), builder.int_of(32)),
            _llvm_type(builder, "f32"),
            _llvm_type(builder, "f64"),
        )

    def named_type():
        """The named type: implemented first (so a type reached while busy is boxed), then its box when it is boxed,
        else the type itself. A block yields a value only through a return."""
        handle = builder.field(builder.use("__view"), "handle")
        handle_key = _key(builder, builder.call_method_no_argument(handle, "id"))
        return builder.module_builder.labeled(
            "named_type",
            builder.sequence(
                builder.let(
                    "__implemented", host_call_record(builder, "implement", *_handle_arguments(builder, graph, handle))
                ),
                builder.let("__handle_key", handle_key),
                builder.module_builder.return_to(
                    "named_type",
                    builder.if_else(
                        builder.call_method(_graph_map(builder, graph, "boxes"), "has", builder.use("__handle_key")),
                        builder.call_method_no_argument(
                            builder.call_method(
                                _graph_map(builder, graph, "boxes"), "get", builder.use("__handle_key")
                            ),
                            "type",
                        ),
                        builder.call_method(graph, "type", handle),
                    ),
                ),
            ),
        )

    set_function(
        builder,
        top,
        "themodel_llvm",
        "type_of",
        argument_type,
        builder.module_builder.eval_type(),
        cached(
            "refs",
            [
                builder.let(
                    "__new",
                    builder.match_of(
                        builder.call_method_no_argument(argument(builder, "ref"), "view"),
                        "__view",
                        None,
                        entry("bool", _llvm_type(builder, "i1")),
                        entry("int", int_type()),
                        entry("float", float_type()),
                        entry(
                            "string",
                            builder.call_method_no_argument(builder.call_method_no_argument(graph, "bytes"), "type"),
                        ),
                        entry(
                            "bytes",
                            builder.call_method_no_argument(builder.call_method_no_argument(graph, "bytes"), "type"),
                        ),
                        entry(
                            "list",
                            builder.call_method_no_argument(
                                host_call_record(
                                    builder, "list_of", *_ref_arguments(builder, argument(builder, "ref"))
                                ),
                                "type",
                            ),
                        ),
                        entry(
                            "option",
                            builder.call_method_no_argument(
                                host_call_record(
                                    builder, "option_of", *_ref_arguments(builder, argument(builder, "ref"))
                                ),
                                "type",
                            ),
                        ),
                        entry(
                            "map",
                            builder.call_method_no_argument(
                                host_call_record(builder, "map_of", *_ref_arguments(builder, argument(builder, "ref"))),
                                "type",
                            ),
                        ),
                        entry("named", named_type()),
                    ),
                )
            ],
        ),
        fails=True,
        declare=False,
    )
    _box_of(builder, top)
    _implement(builder, top)


def _handle_argument_type(builder):
    return builder.record(
        entry("xx", target_builder.xx_type(builder)),
        entry("loc", target_builder.loc_type(builder)),
        entry("graph", object_type(builder, "graph")),
        entry("handle", _themodel(builder, "handle", "type")),
    )


def _box_of(builder, top):
    """`box_of({xx, loc, graph, handle})`: the declared box (box_llvm.atz's `host_declare`, made once) of the type
    `handle`'s memory form (the type as declared: a record, or a union's view); `implement` defines it once the type is
    implemented (`host_define`, over its final type)."""
    graph = argument(builder, "graph")
    handle = argument(builder, "handle")
    handle_id = _key(builder, builder.call_method_no_argument(handle, "id"))
    set_function(
        builder,
        top,
        "themodel_llvm",
        "box_of",
        _handle_argument_type(builder),
        builder.use("box_declaration_type"),
        builder.sequence(
            builder.let("__handle_key", handle_id),
            builder.if_only(
                builder.call_method(_graph_map(builder, graph, "boxes"), "has", builder.use("__handle_key")),
                builder.return_(
                    builder.call_method(_graph_map(builder, graph, "boxes"), "get", builder.use("__handle_key"))
                ),
            ),
            builder.let(
                "__new",
                host_call_record(
                    builder,
                    "box_declare",
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("element", builder.call_method(graph, "type", handle)),
                ),
            ),
            builder.call_method(
                _graph_map(builder, graph, "boxes"),
                "put",
                builder.tuple(builder.use("__handle_key"), builder.use("__new")),
            ),
            builder.return_(builder.use("__new")),
        ),
        fails=True,
        declare=False,
    )


def _implement(builder, top):
    """`implement({xx, loc, graph, handle})`: implements the declared type `handle` (once) after every type its fields
    or payloads hold by value; a type reached again while it is being implemented is boxed (`box_of`): its holder
    gets the box from `type_of`. A boxed type's box is defined once the type is implemented."""
    graph = argument(builder, "graph")
    handle = argument(builder, "handle")
    handle_id = _key(builder, builder.call_method_no_argument(handle, "id"))
    true_ = builder.module_builder.as_(builder.int_of(1), builder.module_builder.types_int_box())

    def type_of(ref):
        return host_call_record(
            builder,
            "type_of",
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("graph", graph),
            entry("ref", ref),
        )

    struct_implementation = [
        builder.let(
            "__fields", builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_type())
        ),
        builder.foreach(
            builder.call_method_no_argument(handle, "fields"),
            "__field",
            builder.call_method(
                builder.use("__fields"),
                "put",
                builder.tuple(
                    _key(builder, builder.call_method_no_argument(builder.use("__field"), "name")),
                    type_of(builder.call_method_no_argument(builder.use("__field"), "type")),
                ),
            ),
        ),
        builder.call(
            _llvm(builder, "host_record_implementation"),
            builder.record(
                entry("record", builder.call_method(graph, "type", handle)), entry("fields", builder.use("__fields"))
            ),
        ),
    ]
    union_implementation = [
        builder.let(
            "__payload_entries", builder.list_new(builder.module_builder.builtin("types", "expr_record_entry"))
        ),
        builder.foreach(
            builder.call_method_no_argument(handle, "variants"),
            "__variant",
            builder.sequence(
                builder.let(
                    "__payload_type",
                    builder.match_of(
                        builder.call_method_no_argument(builder.use("__variant"), "payload"),
                        "__payload_ref",
                        None,
                        entry("some", type_of(builder.use("__payload_ref"))),
                        entry("none", _llvm_type(builder, "unit")),
                    ),
                ),
                builder.push(
                    builder.use("__payload_entries"),
                    builder.call(
                        builder.eval_builtin("expr_record_entry"),
                        builder.record(
                            entry(
                                "key",
                                _key_stage(builder, builder.call_method_no_argument(builder.use("__variant"), "name")),
                            ),
                            entry("value", builder.stage(builder.lower(builder.use("__payload_type")))),
                        ),
                    ),
                ),
            ),
        ),
        builder.let(
            "__payloads_code_value",
            must_ok(
                builder,
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.call(
                        builder.eval_builtin("expr_record"),
                        builder.record(entry("loc", loc(builder)), entry("entries", builder.use("__payload_entries"))),
                    ),
                ),
            ),
        ),
        *_macro(
            builder,
            "themodel_llvm",
            builder.field(builder.use("union"), "implement"),
            builder.record(
                entry("union", builder.lower(builder.call_method(graph, "type", handle))),
                entry("payloads", graft(builder, builder.use("__payloads_code_value"))),
            ),
            "union_implemented",
            ["type"],
        ),
        builder.let(
            "__make",
            must_ok(
                builder,
                builder.call_method(builder.use("union_implemented_record_fields"), "get", builder.string("make")),
            ),
        ),
        *const_argument(
            builder,
            "themodel_llvm",
            builder.use("__make"),
            ("keyed", "wrapper"),
            "union_implemented_make",
            "make",
            _host_fail(builder),
        ),
        # the union's type replaces its declared view (an owned union over it when a payload drops)
        builder.call_method(
            _graph_map(builder, graph, "types"), "put", builder.tuple(handle_id, builder.use("union_implemented_type"))
        ),
        builder.foreach(
            builder.call_method_no_argument(handle, "variants"),
            "__variant",
            builder.sequence(
                builder.let(
                    "__variant_key", _key(builder, builder.call_method_no_argument(builder.use("__variant"), "id"))
                ),
                builder.call_method(
                    _graph_map(builder, graph, "unions"),
                    "put",
                    builder.tuple(builder.use("__variant_key"), builder.use("union_implemented_type")),
                ),
                builder.call_method(
                    _graph_map(builder, graph, "constructors"),
                    "put",
                    builder.tuple(
                        builder.use("__variant_key"),
                        builder.call_method(
                            builder.use("union_implemented_make"),
                            "get",
                            _key(builder, builder.call_method_no_argument(builder.use("__variant"), "name")),
                        ),
                    ),
                ),
            ),
        ),
    ]
    # the box defined over the final type (its drop drops the value as that type), its constructor kept for `box`
    box_implementation = [
        builder.let(
            "__box_constructor",
            host_call_record(
                builder,
                "box_define",
                entry("xx", xx(builder)),
                entry("loc", loc(builder)),
                entry("declaration", builder.call_method(_graph_map(builder, graph, "boxes"), "get", handle_id)),
                entry("element", builder.call_method(graph, "type", handle)),
            ),
        ),
        builder.call_method(
            _graph_map(builder, graph, "box_constructors"),
            "put",
            builder.tuple(handle_id, builder.use("__box_constructor")),
        ),
    ]
    set_function(
        builder,
        top,
        "themodel_llvm",
        "implement",
        _handle_argument_type(builder),
        builder.tuple(),
        builder.sequence(
            builder.if_only(
                builder.call_method(_graph_map(builder, graph, "done"), "has", handle_id),
                return_method(builder, builder.tuple()),
            ),
            builder.if_only(
                builder.call_method(_graph_map(builder, graph, "busy"), "has", handle_id),
                builder.sequence(
                    builder.let(
                        "__box", host_call_record(builder, "box_of", *_handle_arguments(builder, graph, handle))
                    ),
                    return_method(builder, builder.tuple()),
                ),
            ),
            builder.call_method(_graph_map(builder, graph, "busy"), "put", builder.tuple(handle_id, true_)),
            builder.match_of(
                builder.call_method_no_argument(handle, "kind"),
                "__kind_case",
                None,
                entry("struct", builder.sequence(*struct_implementation)),
                entry("union", builder.sequence(*union_implementation)),
                entry(
                    "undefined",
                    builder.module_builder.panic(
                        builder.string("themodel_llvm: an undefined type in a finished model")
                    ),
                ),
            ),
            builder.call_method(_graph_map(builder, graph, "done"), "put", builder.tuple(handle_id, true_)),
            builder.if_only(
                builder.call_method(_graph_map(builder, graph, "boxes"), "has", handle_id),
                builder.sequence(*box_implementation),
            ),
            builder.return_(builder.tuple()),
        ),
        fails=True,
        declare=False,
    )


def _build(builder, top):
    """`build(model)`: the graph (every type declared, then each implemented), a constant."""
    graph = builder.use("__graph")
    set_function(
        builder,
        top,
        "themodel_llvm",
        "build_host",
        builder.record(
            entry("xx", target_builder.xx_type(builder)),
            entry("loc", target_builder.loc_type(builder)),
            entry("model", _themodel(builder, "model", "type")),
        ),
        object_type(builder, "graph"),
        builder.sequence(
            builder.if_only(
                builder.not_(builder.call_method_no_argument(argument(builder, "model"), "finished")),
                builder.module_builder.panic(builder.string("themodel_llvm: the model is not finished")),
            ),
            # the byte vec strings and bytes are
            builder.let("__u8", _llvm(builder, "u8")),
            *_collection_macro(
                builder,
                builder.field(builder.use("vec"), "type"),
                builder.lower(builder.use("__u8")),
                _information_parts("vector_information")[1],
            ),
            builder.let(
                "__graph",
                builder.call(
                    builder.lower(builder.field(builder.use("graph"), "new")),
                    builder.record(
                        entry("model", argument(builder, "model")),
                        entry("bytes", _information_new(builder, "vector_information", "collection")),
                        *[
                            entry(
                                map_name,
                                builder.map_new(
                                    getattr(builder.module_builder, key_type)(),
                                    _lowered_builder_type(builder, value_type),
                                ),
                            )
                            for map_name, key_type, value_type in GRAPH_MAPS
                        ],
                    ),
                ),
            ),
            # pass 1: every declared type gets its declaration, so fields and payloads may name any of them
            builder.foreach(
                builder.call_method_no_argument(argument(builder, "model"), "handles"),
                "handle",
                builder.sequence(
                    builder.let(
                        "__handle_key", _key(builder, builder.call_method_no_argument(builder.use("handle"), "id"))
                    ),
                    builder.match_of(
                        builder.call_method_no_argument(builder.use("handle"), "kind"),
                        "__kind_case",
                        None,
                        entry(
                            "struct",
                            builder.call_method(
                                _graph_map(builder, graph, "types"),
                                "put",
                                builder.tuple(
                                    builder.use("__handle_key"),
                                    builder.call(
                                        _llvm(builder, "host_record_declare"),
                                        builder.call_method_no_argument(builder.use("handle"), "name"),
                                    ),
                                ),
                            ),
                        ),
                        entry(
                            "union",
                            builder.sequence(
                                builder.let("__variant_names", builder.list_new(builder.module_builder.types_expr())),
                                builder.foreach(
                                    builder.call_method_no_argument(builder.use("handle"), "variants"),
                                    "__variant",
                                    builder.push(
                                        builder.use("__variant_names"),
                                        _key_stage(
                                            builder, builder.call_method_no_argument(builder.use("__variant"), "name")
                                        ),
                                    ),
                                ),
                                builder.let(
                                    "__names_code_value",
                                    must_ok(
                                        builder,
                                        const_eval_in(
                                            builder,
                                            xx(builder),
                                            loc(builder),
                                            builder.call(
                                                builder.eval_builtin("expr_tuple"),
                                                builder.record(
                                                    entry("loc", loc(builder)),
                                                    entry("elements", builder.use("__variant_names")),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                *_macro(
                                    builder,
                                    "themodel_llvm",
                                    builder.field(builder.use("union"), "declare"),
                                    graft(builder, builder.use("__names_code_value")),
                                    "union_declared",
                                    ["raw"],
                                ),
                                builder.call_method(
                                    _graph_map(builder, graph, "types"),
                                    "put",
                                    builder.tuple(builder.use("__handle_key"), builder.use("union_declared_raw")),
                                ),
                            ),
                        ),
                        entry(
                            "undefined",
                            builder.module_builder.panic(
                                builder.concatenate(
                                    builder.string("themodel_llvm: type "),
                                    builder.call_method_no_argument(builder.use("handle"), "name"),
                                    builder.string(" is not defined"),
                                )
                            ),
                        ),
                    ),
                ),
            ),
            # pass 2: each type implemented after the types it holds by value
            builder.foreach(
                builder.call_method_no_argument(argument(builder, "model"), "handles"),
                "handle",
                builder.let(
                    "__implemented",
                    host_call_record(builder, "implement", *_handle_arguments(builder, graph, builder.use("handle"))),
                ),
            ),
            builder.return_(graph),
        ),
        fails=True,
        declare=False,
    )
    const_function(
        builder,
        top,
        "build_definition",
        "themodel_llvm.build",
        body(
            builder,
            *const_argument(
                builder,
                "themodel_llvm.build",
                argument(builder, "argument"),
                ("object", builder.lower(_themodel(builder, "model", "type"))),
                "__model",
            ),
            builder.let(
                "__built_graph",
                unwrap_method(
                    builder,
                    host_call_record(
                        builder,
                        "build_host",
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("model", builder.use("__model")),
                    ),
                    builder.module_builder.types_code_value(),
                ),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    unwrap_code_value_method(
                        builder,
                        const_eval_in(
                            builder,
                            xx(builder),
                            loc(builder),
                            builder.stage(builder.lower(builder.use("__built_graph"))),
                        ),
                    ),
                )
            ),
        ),
    )


def _box(builder, top):
    """`box((graph, handle, value))`: `value` moved into a fresh box of the type (its box's `new`: box_llvm.atz), owned;
    a type that is not boxed is a compile error."""
    label = "themodel_llvm.box"
    graph = builder.use("__graph")
    const_function(
        builder,
        top,
        "box_definition",
        label,
        body(
            builder,
            *target_builder.tuple_elements(
                builder, label + ": the argument is (graph, handle, value)", argument(builder, "argument"), "__tuple", 3
            ),
            *const_argument(
                builder,
                label,
                builder.call_method(builder.use("__tuple"), "get", builder.int_of(0)),
                ("object", lowered_object_type(builder, "graph")),
                "__graph",
                "graph",
            ),
            *const_argument(
                builder,
                label,
                builder.call_method(builder.use("__tuple"), "get", builder.int_of(1)),
                ("object", builder.lower(_themodel(builder, "handle", "type"))),
                "__handle",
                "handle",
            ),
            builder.let("__value", builder.call_method(builder.use("__tuple"), "get", builder.int_of(2))),
            builder.let("__handle_key", _key(builder, builder.call_method_no_argument(builder.use("__handle"), "id"))),
            builder.if_only(
                builder.not_(
                    builder.call_method(_graph_map(builder, graph, "boxes"), "has", builder.use("__handle_key"))
                ),
                return_method(
                    builder,
                    error_code_value(
                        builder,
                        loc(builder),
                        builder.concatenate(
                            builder.string(label + ": the type "),
                            builder.call_method_no_argument(builder.use("__handle"), "name"),
                            builder.string(" is held by value, not boxed (it does not hold itself)"),
                        ),
                    ),
                ),
            ),
            builder.let(
                "__box_new",
                builder.call_method(_graph_map(builder, graph, "box_constructors"), "get", builder.use("__handle_key")),
            ),
            builder.return_(
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.stage(
                        builder.call(builder.lower(builder.use("__box_new")), graft(builder, builder.use("__value")))
                    ),
                )
            ),
        ),
    )


def _make(builder, top):
    """`make((graph, variant, payload))`: the variant's constructor called over the payload, typed by its union."""
    label = "themodel_llvm.make"
    const_function(
        builder,
        top,
        "make_definition",
        label,
        body(
            builder,
            *target_builder.tuple_elements(
                builder,
                label + ": the argument is (graph, variant, payload)",
                argument(builder, "argument"),
                "__tuple",
                3,
            ),
            *const_argument(
                builder,
                label,
                builder.call_method(builder.use("__tuple"), "get", builder.int_of(0)),
                ("object", lowered_object_type(builder, "graph")),
                "__graph",
                "graph",
            ),
            *const_argument(
                builder,
                label,
                builder.call_method(builder.use("__tuple"), "get", builder.int_of(1)),
                ("object", builder.lower(_themodel(builder, "variant", "type"))),
                "__variant",
                "variant",
            ),
            builder.let("__payload", builder.call_method(builder.use("__tuple"), "get", builder.int_of(2))),
            builder.let(
                "__constructor", builder.call_method(builder.use("__graph"), "constructor", builder.use("__variant"))
            ),
            builder.let(
                "__union_type", builder.call_method(builder.use("__graph"), "union_of", builder.use("__variant"))
            ),
            builder.return_(
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.stage(
                        builder.module_builder.as_(
                            builder.call(
                                builder.lower(builder.use("__constructor")), graft(builder, builder.use("__payload"))
                            ),
                            builder.lower(builder.use("__union_type")),
                        )
                    ),
                )
            ),
        ),
    )


def module(builder):
    top = []
    top.append(builder.let("themodel", builder.import_local("themodel", themodel.FILE)))
    top.append(builder.let("llvm", builder.import_local("llvm", LLVM_FILE)))
    for name, file_ in LIBRARIES:
        top.append(builder.let(name, builder.import_local(name, file_)))
    # the boxes: box_llvm.atz's declared boxes (the failing host functions' results are unwrapped here as the module's
    # own are)
    top.append(builder.let("box", builder.import_local("box", box.FILES[box.BOX])))
    top.append(builder.let("box_declaration_type", builder.field(builder.use("box"), "box_declaration", "type")))
    for name in ["declare", "define"]:
        top.append(builder.let("box_" + name, builder.field(builder.use("box"), "host_" + name)))
    target_builder.fails_imported(builder, "box_declare", builder.use("box_declaration_type"))
    target_builder.fails_imported(builder, "box_define", builder.module_builder.eval_value())
    gen.typeof_function(builder, top, "themodel_llvm")
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())
    _collection_information_objects(builder, top)
    _graph_object(builder, top)
    # every function is declared before any body (bodies capture the functions they lower when defined)
    for name in FUNCTIONS:
        top.append(
            builder.let(name + "_definition", builder.define_function(builder.use("definer"), "themodel_llvm." + name))
        )
        top.append(builder.let(name, builder.field(builder.use(name + "_definition"), "func")))
    _ref_functions(builder, top)
    _build(builder, top)
    _box(builder, top)
    _make(builder, top)
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(
                entry("graph", builder.record(entry("type", object_type(builder, "graph")))),
                entry("build", builder.field(builder.use("build_definition"), "func")),
                entry("build_host", builder.use("build_host")),
                entry("box", builder.field(builder.use("box_definition"), "func")),
                entry("make", builder.field(builder.use("make_definition"), "func")),
                entry("typeof", builder.field(builder.use("typeof_definition"), "func")),
                *[
                    entry(name, builder.use(name))
                    for name in ["type_of", "list_of", "option_of", "option_of_type", "map_of"]
                ],
                *[
                    entry(object_name, builder.record(entry("type", object_type(builder, object_name))))
                    for object_name in COLLECTION_INFORMATION_OBJECTS
                ],
            )
        )
    )
    return top
