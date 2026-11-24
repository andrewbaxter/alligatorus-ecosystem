"""inarybay-dynamic.atz, part two: the codec, the per-scope states and the constant functions composing the code of
values and their assignment (see inarybay_dynamic.py for the module's description).

Generated code keeps one state per scope run: a declared record of the codec's set with an `offset` (reading: the
byte offset in the stream, carried into nested scopes and back; writing: the offset in the scope's own output),
a `start` (the scope's start offset, for alignment), the `parent` state (nested scopes; outer values are reached
through it), `fixups` (a stream root that seeks: regions placed after everything else) and an option field per
value: one per net the scope owns (`net` + the net's uid), one per serial node's segment (`segment` + the node's
uid), one per custom-like node's write result (`result` + the node's uid, when it has several inputs).
"""

from ..source_builder import entry
from ..target_builder import (
    body,
    const_eval_in,
    fail_return,
    graft,
    loc,
    lowered_object_type,
    object_type,
    xx,
)
from .gen import constant_function_implementation, codec_lookup
from .inarybay_snippets import (
    constant_call,
    snippet,
    arguments,
    inarybay_field,
    inarybay_call,
    key,
    lower_use,
    lower_key,
    return_code,
    up,
)

CONSTANT_FUNCTIONS = [
    "generate_init",
    "generate_scope",
    "generate_value",
    "generate_assign",
    "generate_equal",
    "generate_read_node",
    "generate_write_node",
    "generate_stream_node",
    "generate_arguments",
    "generate_results",
    "generate_parameters",
    "generate_read_top",
    "generate_write_top",
    "generate_procedure_read",
    "generate_procedure_write",
    "read",
    "write",
]

# Host functions of the set (run at compile time by the constant functions and `build`).
HOST_FUNCTIONS = [
    "net_type",
    "chain",
    "procedure_arguments_type",
    "procedure_return_type",
    "slot_key",
    "collect",
    "build",
]


def dynamic_call(builder, name, *call_arguments):
    """In a snippet: a call of the dynamic helper function `name` (inarybay_dynamic_helpers.py)."""
    if not call_arguments:
        return builder.call(up(builder, builder.use(name)), builder.tuple())
    return builder.call(
        up(builder, builder.use(name)),
        call_arguments[0] if len(call_arguments) == 1 else builder.tuple(*call_arguments),
    )


def host_staged(builder, expr):
    """`staged_in` for a host helper yielding a plain code value: `expr` reads the generator's own state layout, so
    a compile error is a bug of the generator (a panic), never the module's."""
    return builder.match_eresult(
        const_eval_in(builder, xx(builder), loc(builder), builder.stage(expr)),
        "__staged",
        builder.use("__staged"),
        builder.module_builder.panic(builder.string("inarybay-dynamic: reading the generated state layout failed")),
    )


def throw(builder, library, kind, fields=(), offset=None):
    """In a snippet: throws the codec's error of the kind `kind` (its payload `fields`, (name, expression) pairs) at
    the node bound as `node_id` (`offset` an int expression, none for a write error)."""
    offset_option = (
        library.none(builder.module_builder.types_int())
        if offset is None
        else builder.call_method(
            builder.call(builder.module_builder.types_option(), builder.module_builder.types_int()), "some", offset
        )
    )
    payload = builder.module_builder.as_(
        builder.record(*[entry(name, expression) for name, expression in fields]),
        up(builder, builder.field(builder.use("error_kind_" + kind + "_record"), "type")),
    )
    kind_value = builder.module_builder.as_(
        builder.call(up(builder, builder.use("error_kind_variant_" + kind)), payload),
        up(builder, builder.use("error_kind_union_type")),
    )
    return builder.module_builder.throw_(
        builder.module_builder.as_(
            builder.record(
                entry("kind", kind_value), entry("node", lower_use(builder, "node_id")), entry("offset", offset_option)
            ),
            up(builder, builder.field(builder.use("error_record"), "type")),
        )
    )


def codec_spec(builder):
    return ("object", lowered_object_type(builder, "codec"))


def codec_object(builder, library, top):
    """The codec: the schema, the graph, the state types and slots per scope, the graph values by key and the
    generated functions."""
    constkey_type = builder.module_builder.types_constkey()
    value_map_type = builder.map_type(constkey_type, builder.module_builder.eval_value())
    type_map_type = builder.map_type(constkey_type, builder.module_builder.eval_type())

    def inarybay_type(type_name):
        return inarybay_field(builder, "types", type_name)

    fields = [
        ("schema", inarybay_type("schema")),
        ("graph", builder.field(builder.use("themodel_dynamic"), "graph", "type")),
        ("states", type_map_type),
        (
            "slots",
            builder.map_type(constkey_type, builder.list_type(builder.field(builder.use("slot_record"), "type"))),
        ),
        ("nets", builder.map_type(constkey_type, inarybay_type("net"))),
        ("scopes", builder.map_type(constkey_type, inarybay_type("scope"))),
        ("nodes", builder.map_type(constkey_type, inarybay_type("node"))),
        ("ports", builder.map_type(constkey_type, inarybay_type("port"))),
        ("readers", value_map_type),
        ("writers", value_map_type),
        ("procedure_reads", value_map_type),
        ("procedure_writes", value_map_type),
    ]
    top.append(builder.let("codec", builder.define_object(builder.use("definer"), "inarybay codec")))
    top.append(
        builder.object_implementation(
            builder.use("codec"), builder.record(*[entry(field_name, type_) for field_name, type_ in fields])
        )
    )

    def inner(*keys):
        return builder.field(builder.use("inner"), *keys)

    def method(name, argument_type, return_type, body_):
        top.append(
            builder.method_implementation(
                builder.use("codec"),
                name,
                argument_type,
                builder.option_type_some(return_type),
                builder.module_builder.option_none_type(),
                builder.stage(body_),
            )
        )

    for field_name, type_ in fields:
        method(field_name, builder.tuple(), type_, builder.sequence(builder.return_(inner(field_name))))

    def lookup(map_name, key_expression, what):
        return codec_lookup(
            builder,
            inner(map_name),
            key(builder, key_expression),
            library.panic(builder.string(what + " is not of this codec")),
        )

    for name, map_name, type_ in [
        ("scope_by", "scopes", inarybay_type("scope")),
        ("node_by", "nodes", inarybay_type("node")),
        ("port_by", "ports", inarybay_type("port")),
    ]:
        method(name, constkey_type, type_, lookup(map_name, builder.use("arg"), "the " + name[:-3]))
    method(
        "state",
        inarybay_type("scope"),
        builder.module_builder.eval_type(),
        lookup("states", builder.field(builder.use("arg"), "uid"), "the scope"),
    )
    method("net_by", constkey_type, inarybay_type("net"), lookup("nets", builder.use("arg"), "the net"))
    method(
        "slots_list",
        inarybay_type("scope"),
        builder.list_type(builder.field(builder.use("slot_record"), "type")),
        lookup("slots", builder.field(builder.use("arg"), "uid"), "the scope"),
    )
    # slot_type((scope, key)): the type of a scope's slot
    method(
        "slot_type",
        builder.tuple(inarybay_type("scope"), constkey_type),
        builder.module_builder.eval_type(),
        builder.module_builder.labeled(
            "__search",
            builder.sequence(
                builder.foreach(
                    builder.call_method(
                        inner("slots"), "get", key(builder, builder.field(library.argument_element(0), "uid"))
                    ),
                    "__slot",
                    builder.if_only(
                        builder.equal(builder.field(builder.use("__slot"), "key"), library.argument_element(1)),
                        builder.module_builder.return_to("__search", builder.field(builder.use("__slot"), "type")),
                    ),
                ),
                library.panic(builder.string("no such slot")),
            ),
        ),
    )
    method(
        "reader",
        library.string_type(),
        builder.module_builder.eval_value(),
        lookup("readers", builder.use("arg"), "the prefix"),
    )
    method(
        "writer",
        library.string_type(),
        builder.module_builder.eval_value(),
        lookup("writers", builder.use("arg"), "the prefix"),
    )
    method(
        "procedure_read",
        inarybay_type("scope"),
        builder.module_builder.eval_value(),
        lookup("procedure_reads", builder.field(builder.use("arg"), "uid"), "the procedure"),
    )
    method(
        "procedure_write",
        inarybay_type("scope"),
        builder.module_builder.eval_value(),
        lookup("procedure_writes", builder.field(builder.use("arg"), "uid"), "the procedure"),
    )


def host(builder, library, top):
    """Host helpers: a net's value type, the state chain from a scope to an ancestor, a slot's key."""

    def inarybay_type(type_name):
        return inarybay_field(builder, "types", type_name)

    graph = builder.call_method_no_argument(library.argument_element(0), "graph")

    def type_of(ref):
        return builder.call_method(graph, "type_of", ref)

    # net_type((codec, net)): the type of the net's value: fixed bytes a byte list, a bit field the unsigned int
    # carrying it, data its ref's type
    library.define_function(
        top,
        "net_type",
        builder.tuple(object_type(builder, "codec"), inarybay_type("net")),
        builder.module_builder.eval_type(),
        builder.sequence(
            builder.let("__port_type", library.first(builder.field(library.argument_element(1), "type"))),
            builder.return_(type_of(inarybay_call(builder, "port_type_ref", builder.use("__port_type")))),
        ),
    )
    # slot_key((kind, uid)): a state field's key: "net" a net, "segment" a segment, "result" a write result, + the uid
    library.define_function(
        top,
        "slot_key",
        builder.tuple(library.string_type(), library.unique_type()),
        builder.module_builder.types_constkey(),
        builder.sequence(
            builder.return_(
                key(
                    builder,
                    builder.concatenate(
                        library.argument_element(0),
                        builder.call(
                            builder.eval_builtin("constkey_canonical"), key(builder, library.argument_element(1))
                        ),
                    ),
                )
            )
        ),
    )
    # chain({xx, loc, from, to, state}): the code value of the state of `to` (an ancestor of `from`, or `from`), reached
    # from `from`'s state `state` through `parent`
    code_value_type = builder.module_builder.types_code_value()
    argument = library.argument
    library.define_function(
        top,
        "chain",
        builder.record(
            entry("xx", builder.module_builder.builtin("types", "expr_context")),
            entry("loc", builder.module_builder.builtin("types", "qexpr_id")),
            entry("from", inarybay_type("scope")),
            entry("to", inarybay_type("scope")),
            entry("state", code_value_type),
        ),
        code_value_type,
        builder.sequence(
            builder.let("__code_values", library.new_list(code_value_type, argument("state"))),
            builder.let("__at", builder.record(entry("scope", argument("from")))),
            library.while_(
                "__up",
                builder.not_(library.same(builder.field(builder.use("__at"), "scope"), argument("to"))),
                builder.if_only(
                    library.empty(builder.field(builder.use("__at"), "scope", "parent")),
                    library.panic(
                        builder.string("the scope "),
                        argument("to", "id"),
                        builder.string(" is not around "),
                        argument("from", "id"),
                    ),
                ),
                library.set_at(
                    builder.use("__code_values"),
                    builder.int_of(0),
                    host_staged(
                        builder,
                        builder.call_method(
                            builder.module_builder.field(
                                graft(builder, library.first(builder.use("__code_values"))), builder.string("parent")
                            ),
                            "get",
                            builder.int_of(0),
                        ),
                    ),
                ),
                builder.module_builder.set(
                    builder.field(builder.use("__at"), "scope"),
                    builder.field(library.first(builder.field(builder.use("__at"), "scope", "parent")), "scope"),
                ),
            ),
            builder.return_(library.first(builder.use("__code_values"))),
        ),
    )
    # procedure_arguments_type((codec, procedure, read)): a procedure function's argument type: {reader, offset} (or
    # {writer, value}) and a field per parameter
    field_types = builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_type())
    library.define_function(
        top,
        "procedure_arguments_type",
        builder.tuple(object_type(builder, "codec"), inarybay_type("scope"), library.bool_type()),
        builder.module_builder.eval_type(),
        builder.sequence(
            builder.let("__field_types", field_types),
            builder.if_else(
                library.argument_element(2),
                builder.sequence(
                    builder.call_method(
                        builder.use("__field_types"),
                        "put",
                        builder.tuple(
                            key(builder, builder.string("reader")),
                            builder.module_builder.as_(
                                lowered_object_type(builder, "reader"), builder.module_builder.eval_type()
                            ),
                        ),
                    ),
                    builder.call_method(
                        builder.use("__field_types"),
                        "put",
                        builder.tuple(
                            key(builder, builder.string("offset")),
                            builder.module_builder.as_(library.int_type(), builder.module_builder.eval_type()),
                        ),
                    ),
                ),
                builder.sequence(
                    builder.call_method(
                        builder.use("__field_types"),
                        "put",
                        builder.tuple(
                            key(builder, builder.string("writer")),
                            builder.module_builder.as_(
                                lowered_object_type(builder, "writer"), builder.module_builder.eval_type()
                            ),
                        ),
                    ),
                    builder.call_method(
                        builder.use("__field_types"),
                        "put",
                        builder.tuple(
                            key(builder, builder.string("value")),
                            library.call(
                                "net_type",
                                library.argument_element(0),
                                inarybay_call(
                                    builder, "net_of", inarybay_call(builder, "root_port", library.argument_element(1))
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                builder.field(library.argument_element(1), "parameters"),
                "__parameter",
                builder.call_method(
                    builder.use("__field_types"),
                    "put",
                    builder.tuple(
                        key(builder, builder.field(builder.use("__parameter"), "name")),
                        library.call(
                            "net_type",
                            library.argument_element(0),
                            inarybay_call(builder, "net_of", builder.field(builder.use("__parameter"), "port")),
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.call(builder.module_builder.builtin("types", "record"), builder.use("__field_types"))
            ),
        ),
    )


def _state_of(builder, library, from_variable, to_expression, state_variable):
    """Host: the code value of the state of the scope `to_expression` from the scope bound as `from_variable` with
    state code value `state_variable`."""
    return library.call(
        "chain",
        builder.record(
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("from", builder.use(from_variable)),
            entry("to", to_expression),
            entry("state", builder.use(state_variable)),
        ),
    )


def cell_get(builder, state, key_expression):
    """In a snippet: the value in a state's slot (a cell: a list of zero or one element, shared by the state's
    copies, so a nested scope's write reaches the scope owning the value). The traversal order produces every value
    before it is read (an empty cell would be a bug of it, failing the read)."""
    return builder.call_method(builder.module_builder.field(state, key_expression), "get", builder.int_of(0))


def cell_set(builder, state, key_expression, value):
    """In a snippet: a state's slot set to `value` (evaluated once)."""
    return builder.sequence(
        builder.let("__cell", builder.module_builder.field(state, key_expression)),
        builder.if_else(
            builder.equal(builder.field(builder.use("__cell"), "len"), builder.int_of(0)),
            builder.push(builder.use("__cell"), value),
            builder.call_method(builder.use("__cell"), "set", builder.tuple(builder.int_of(0), value)),
        ),
    )


def _unwrap_slot(builder, library, state, key_expression):
    return cell_get(builder, state, key_expression)


def values(builder, library, top):
    """`generate_value((codec, scope, port, state))`: the code of a port's value in the scope with state `state`;
    `generate_assign((codec, scope, port, state, value, write))`: the code storing `value` (a binding: it may be
    evaluated zero or one time) as the port's value when the port produces it in the pass (nothing when a higher
    priority producer wins, a check of the stored value for a derived producer that lost);
    `generate_equal((codec, net, left, right))` the code comparing two values of the net's type."""
    graph = builder.call_method_no_argument(builder.use("codec"), "graph")
    store_of = builder.field(builder.use("net"), "store")
    prelude = [
        builder.let("net", inarybay_call(builder, "net_of", builder.use("port"))),
        builder.let("port_name", inarybay_call(builder, "port_full_name", builder.use("port"))),
        builder.let("node_id", builder.field(builder.use("port"), "node", "id")),
        builder.let("value_type", library.call("net_type", builder.use("codec"), builder.use("net"))),
    ]

    def slot(kind, uid):
        return library.call("slot_key", builder.string(kind), uid)

    def value_body():
        """Host statements returning the value's code value of `port` (bound with `scope`, `state`)."""
        return builder.match_of(
            store_of,
            "__store",
            None,
            entry(
                "var",
                builder.sequence(
                    builder.let(
                        "owner_state",
                        _state_of(
                            builder, library, "scope", inarybay_call(builder, "owner", builder.use("net")), "state"
                        ),
                    ),
                    builder.let("cell_key", slot("net", builder.field(builder.use("net"), "uid"))),
                    return_code(
                        builder,
                        snippet(
                            builder,
                            _unwrap_slot(
                                builder,
                                library,
                                graft(builder, builder.use("owner_state")),
                                lower_use(builder, "cell_key"),
                            ),
                        ),
                    ),
                ),
            ),
            entry(
                "slice",
                builder.sequence(
                    builder.let(
                        "owner_state",
                        _state_of(
                            builder,
                            library,
                            "scope",
                            builder.field(builder.use("__store"), "segment", "scope"),
                            "state",
                        ),
                    ),
                    builder.let("cell_key", slot("segment", builder.field(builder.use("__store"), "segment", "uid"))),
                    builder.let("start", builder.field(builder.use("__store"), "start")),
                    builder.let("length", builder.field(builder.use("__store"), "length")),
                    builder.if_else(
                        library.and_(
                            builder.equal(builder.use("start"), builder.int_of(0)),
                            builder.equal(
                                builder.use("length"), builder.field(builder.use("__store"), "segment_length")
                            ),
                        ),
                        return_code(
                            builder,
                            snippet(
                                builder,
                                _unwrap_slot(
                                    builder,
                                    library,
                                    graft(builder, builder.use("owner_state")),
                                    lower_use(builder, "cell_key"),
                                ),
                            ),
                        ),
                        return_code(
                            builder,
                            snippet(
                                builder,
                                dynamic_call(
                                    builder,
                                    "sublist",
                                    _unwrap_slot(
                                        builder,
                                        library,
                                        graft(builder, builder.use("owner_state")),
                                        lower_use(builder, "cell_key"),
                                    ),
                                    lower_use(builder, "start"),
                                    lower_use(builder, "length"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            entry(
                "bits",
                builder.sequence(
                    builder.let(
                        "owner_state",
                        _state_of(
                            builder,
                            library,
                            "scope",
                            builder.field(builder.use("__store"), "segment", "scope"),
                            "state",
                        ),
                    ),
                    builder.let("cell_key", slot("segment", builder.field(builder.use("__store"), "segment", "uid"))),
                    builder.let("start_bit", builder.field(builder.use("__store"), "start_bit")),
                    builder.let("bit_count", builder.field(builder.use("__store"), "bits")),
                    builder.let(
                        "most_significant_bit_first",
                        builder.field(builder.use("__store"), "most_significant_bit_first"),
                    ),
                    return_code(
                        builder,
                        snippet(
                            builder,
                            builder.call_method(
                                dynamic_call(
                                    builder,
                                    "bits_get",
                                    _unwrap_slot(
                                        builder,
                                        library,
                                        graft(builder, builder.use("owner_state")),
                                        lower_use(builder, "cell_key"),
                                    ),
                                    lower_use(builder, "start_bit"),
                                    lower_use(builder, "bit_count"),
                                    lower_use(builder, "most_significant_bit_first"),
                                ),
                                "wrap",
                                lower_use(builder, "value_type"),
                            ),
                        ),
                    ),
                ),
            ),
        )

    constant_function_implementation(
        builder,
        top,
        "generate_value",
        body(
            builder,
            *arguments(
                builder,
                "generate_value",
                [("codec", codec_spec(builder)), ("scope", "scope"), ("port", "port"), ("state", None)],
            ),
            *prelude,
            value_body(),
        ),
    )
    state = graft(builder, builder.use("state"))
    value = graft(builder, builder.use("value"))
    assign = builder.match_of(
        store_of,
        "__store",
        None,
        entry(
            "var",
            builder.sequence(
                builder.let(
                    "owner_state",
                    _state_of(builder, library, "scope", inarybay_call(builder, "owner", builder.use("net")), "state"),
                ),
                builder.let("cell_key", slot("net", builder.field(builder.use("net"), "uid"))),
                return_code(
                    builder,
                    snippet(
                        builder,
                        cell_set(
                            builder, graft(builder, builder.use("owner_state")), lower_use(builder, "cell_key"), value
                        ),
                    ),
                ),
            ),
        ),
        entry(
            "slice",
            builder.sequence(
                builder.let(
                    "owner_state",
                    _state_of(
                        builder, library, "scope", builder.field(builder.use("__store"), "segment", "scope"), "state"
                    ),
                ),
                builder.let("cell_key", slot("segment", builder.field(builder.use("__store"), "segment", "uid"))),
                builder.let("start", builder.field(builder.use("__store"), "start")),
                builder.let("length", builder.field(builder.use("__store"), "length")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.if_only(
                                builder.not_(builder.equal(builder.field(value, "len"), lower_use(builder, "length"))),
                                throw(
                                    builder,
                                    library,
                                    "length",
                                    [
                                        ("length", builder.field(value, "len")),
                                        ("expected", lower_use(builder, "length")),
                                    ],
                                ),
                            ),
                            dynamic_call(
                                builder,
                                "copy_into",
                                _unwrap_slot(
                                    builder,
                                    library,
                                    graft(builder, builder.use("owner_state")),
                                    lower_use(builder, "cell_key"),
                                ),
                                lower_use(builder, "start"),
                                value,
                            ),
                        ),
                    ),
                ),
            ),
        ),
        entry(
            "bits",
            builder.sequence(
                builder.let(
                    "owner_state",
                    _state_of(
                        builder, library, "scope", builder.field(builder.use("__store"), "segment", "scope"), "state"
                    ),
                ),
                builder.let("cell_key", slot("segment", builder.field(builder.use("__store"), "segment", "uid"))),
                builder.let("start_bit", builder.field(builder.use("__store"), "start_bit")),
                builder.let("bit_count", builder.field(builder.use("__store"), "bits")),
                builder.let(
                    "most_significant_bit_first", builder.field(builder.use("__store"), "most_significant_bit_first")
                ),
                return_code(
                    builder,
                    snippet(
                        builder,
                        dynamic_call(
                            builder,
                            "bits_set",
                            _unwrap_slot(
                                builder,
                                library,
                                graft(builder, builder.use("owner_state")),
                                lower_use(builder, "cell_key"),
                            ),
                            lower_use(builder, "start_bit"),
                            lower_use(builder, "bit_count"),
                            lower_use(builder, "most_significant_bit_first"),
                            builder.call_method(value, "wrap", builder.module_builder.types_long()),
                        ),
                    ),
                ),
            ),
        ),
    )
    constant_function_implementation(
        builder,
        top,
        "generate_assign",
        body(
            builder,
            *arguments(
                builder,
                "generate_assign",
                [
                    ("codec", codec_spec(builder)),
                    ("scope", "scope"),
                    ("port", "port"),
                    ("state", None),
                    ("value", None),
                    ("write", "bool"),
                ],
            ),
            *prelude,
            builder.let("mode", inarybay_call(builder, "assign_mode", builder.use("port"), builder.use("write"))),
            builder.if_only(
                builder.equal(builder.use("mode"), builder.int_of(0)),
                return_code(builder, snippet(builder, builder.sequence())),
            ),
            builder.if_only(builder.equal(builder.use("mode"), builder.int_of(1)), assign),
            # a derived producer that lost: its value must agree with the stored one
            builder.let(
                "current",
                snippet(
                    builder,
                    constant_call(
                        builder,
                        "generate_value",
                        lower_use(builder, "codec"),
                        lower_key(builder, "scope"),
                        lower_key(builder, "port"),
                        state,
                    ),
                ),
            ),
            builder.let(
                "equal",
                snippet(
                    builder,
                    constant_call(
                        builder,
                        "generate_equal",
                        lower_use(builder, "codec"),
                        builder.lower(key(builder, builder.field(builder.use("net"), "uid"))),
                        graft(builder, builder.use("current")),
                        value,
                    ),
                ),
            ),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.if_only(
                        builder.not_(graft(builder, builder.use("equal"))),
                        throw(builder, library, "inconsistent"),
                    ),
                ),
            ),
        ),
    )
    # generate_equal((codec, net, left, right)): byte lists element-wise, scalars by `==`; other values can't be
    # compared (the schema's error: the constant function's)
    del graph
    constant_function_implementation(
        builder,
        top,
        "generate_equal",
        body(
            builder,
            *arguments(
                builder,
                "generate_equal",
                [("codec", codec_spec(builder)), ("net_key", "key"), ("left", None), ("right", None)],
            ),
            builder.let("net", builder.call_method(builder.use("codec"), "net_by", builder.use("net_key"))),
            builder.let(
                "ref", inarybay_call(builder, "port_type_ref", library.first(builder.field(builder.use("net"), "type")))
            ),
            builder.match_of(
                builder.call_method_no_argument(builder.use("ref"), "view"),
                "__ref_view",
                fail_return(builder)(
                    builder.concatenate(
                        builder.string("inarybay-dynamic: values of "),
                        builder.call(
                            builder.lower(builder.field(builder.use("themodel"), "ref_text")), builder.use("ref")
                        ),
                        builder.string(" can't be compared (net "),
                        inarybay_call(builder, "net_describe", builder.use("net")),
                        builder.string(")"),
                    )
                ),
                entry(
                    "bytes",
                    return_code(
                        builder,
                        snippet(
                            builder,
                            dynamic_call(
                                builder,
                                "bytes_equal",
                                graft(builder, builder.use("left")),
                                graft(builder, builder.use("right")),
                            ),
                        ),
                    ),
                ),
                *[
                    entry(
                        tag,
                        return_code(
                            builder,
                            snippet(
                                builder,
                                builder.equal(
                                    graft(builder, builder.use("left")), graft(builder, builder.use("right"))
                                ),
                            ),
                        ),
                    )
                    for tag in ["int", "bool", "float", "string"]
                ],
            ),
        ),
    )
