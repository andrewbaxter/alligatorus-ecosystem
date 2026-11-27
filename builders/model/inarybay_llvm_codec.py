"""inarybay_llvm.atz, part two: the codec, `build`, the scopes' states and the constant functions composing the code
of values (see inarybay_llvm.py for the module's description).

Generated code keeps one state per scope run, a local record binding named by the scope's key (`codec.state_key`):
an option per net the scope owns (the net's value; none until produced), a `usize` per fixed range (reading: where
its bytes start in the input) and an option of bytes per serial node (writing: its segment). A node's code reaches
the state of its own scope and of every scope around it by name, as the blocks nest. Reading, the input is the
byte pointer `__data` and the end `__end` of the current region (a sized region shadows it), the position `__position`
and `__start` (the scope's start, for alignment); writing, the output is the byte vec `__output` of the current scope
(a nested scope's is a buffer of its own, its block's value), and a value whose net a structure yields (a scope's
root, an object's field) is not stored but read through what yields it.
"""

from .. import target_builder
from ..source_builder import entry
from ..target_builder import (
    argument,
    body,
    errors_type,
    fail_errors,
    fail_return,
    graft,
    host_call_record,
    loc,
    must_ok,
    record_target,
    unwrap_code_value_method,
    unwrap_method,
    xx,
)
from .gen import constant_function_implementation, codec_lookup, gen_body, parts_object
from .inarybay_snippets import (
    constant_call,
    snippet,
    arguments,
    inarybay_field,
    inarybay_call,
    key,
    lower_use,
    lower_key,
    push_code,
    code_snippet,
    return_code,
    sequence_codes,
    up,
)
from .inarybay_llvm_helpers import ERROR_KINDS

# Passes: reading, writing's value phase, writing's stream phase.
READ, WRITE, STREAM = 0, 1, 2

CONSTANT_FUNCTIONS = [
    "generate_init",
    "generate_scope",
    "generate_scope_stop",
    "generate_scope_tag",
    "generate_nodes",
    "generate_count",
    "generate_value",
    "generate_named",
    "generate_take",
    "generate_assign",
    "generate_equal",
    "generate_node_read",
    "generate_node_write",
    "generate_node",
    "generate_arguments",
    "generate_results",
    "generate_spread",
    "generate_read_top",
    "generate_write_top",
    "generate_procedure_read",
    "read",
    "write",
]


def module_binding(builder, name):
    """A module binding (a type, a dependency, a constructor) in a snippet."""
    return up(builder, builder.use(name))


def llvm_binding(builder, name):
    """An llvm-ir binding in a snippet."""
    return up(builder, builder.field(builder.use("lib"), name))


def i32(builder, value):
    """`value` as an i32 (a bit width)."""
    return builder.module_builder.as_(value, module_binding(builder, "type_i32"))


def usize(builder, value):
    """`value` as a usize (a position, a length, a byte count)."""
    return builder.module_builder.as_(value, module_binding(builder, "type_usize"))


def wrap(builder, value, type_expr):
    return builder.call(builder.field(value, "wrap"), type_expr)


def dynamic_call(builder, name, *arguments):
    """In a snippet: a call of the runtime function `name`."""
    return builder.call(
        module_binding(builder, name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
    )


def trap(builder):
    return builder.call(llvm_binding(builder, "trap"), builder.tuple())


def state(builder, key_binding="state_key"):
    """In a snippet: the state binding whose key is the host local `key_binding`."""
    return builder.module_builder.scope_use_key(lower_use(builder, key_binding))


def field(builder, base, key_binding):
    return builder.module_builder.field(base, lower_use(builder, key_binding))


def throw(builder, kind, fields=(), offset=None):
    """In a snippet: throws the codec's error of `kind` (its payload `fields`, (name, expression) pairs) at the node
    whose id the host local `node_id` holds (a C string dependency), `offset` a usize expression, the input position
    (None: a write error, its offset `none`)."""
    payload = (
        builder.module_builder.as_(
            builder.record(*[entry(name, value) for name, value in fields]),
            module_binding(builder, "error_kind_payload_" + kind),
        )
        if ERROR_KINDS[kind]
        else builder.tuple()
    )
    error = builder.module_builder.as_(
        builder.record(
            entry("kind", builder.call(module_binding(builder, "error_kind_" + kind), payload)),
            entry(
                "node",
                builder.module_builder.field(
                    builder.call(lower_use(builder, "node_id"), builder.tuple()), builder.number(0)
                ),
            ),
            entry("offset", position(builder, offset)),
        ),
        module_binding(builder, "type_error"),
    )
    return builder.call(llvm_binding(builder, "throw"), error)


def position(builder, offset):
    """In a snippet: the input position `offset` (a usize expression) as the error's and a node function's
    `offset`: `some` of it, `none` for None (writing: a writer has no input position)."""
    if offset is None:
        return builder.call(module_binding(builder, "option_usize_none"), builder.tuple())
    return builder.call(module_binding(builder, "option_usize_some"), offset)


def bytes_new(builder):
    """In a snippet: an empty owned byte vec of the codec's graph (`new_bytes`, a host local)."""
    return builder.call(lower_use(builder, "new_bytes"), builder.tuple())


def copy_bytes(builder, bind, pointer_expr, length_expr):
    """Snippet statements binding `bind` to a new owned byte vec holding the `length_expr` bytes at `pointer_expr`."""
    return [
        builder.let(bind + "_length", length_expr),
        builder.let(bind, bytes_new(builder)),
        builder.call(builder.field(builder.use(bind), "zeroed"), builder.use(bind + "_length")),
        dynamic_call(
            builder,
            "inarybay_copy",
            builder.module_builder.field(builder.use(bind), module_binding(builder, "vec_data_key")),
            pointer_expr,
            builder.use(bind + "_length"),
        ),
    ]


# --- the codec ---

NET_PARTS = [
    ("type", "eval_type"),
    ("slot_option", "eval_type"),
    ("ref", "eval_type"),
    ("some", "types_lower_empty"),
    ("none", "types_lower_empty"),
    ("lent", "eval_type"),
]


def codec_object(builder, top):
    """The codec: the schema, the graph, the graph values by uid key, each net's types (`net_information`), each scope's
    state type and key, each node's id (a C string dependency), each literal's data (a data dependency, by the
    literal's key: inarybay_llvm_nodes.literal_lets), the generated functions by prefix (readers, writers) and by
    procedure uid; the byte vec the graph's bytes are; `taken`, the nets whose value reading code has moved out of
    its slot so far (a later read of one is a generation error)."""
    parts_object(builder, top, "net_information", "inarybay_llvm net", NET_PARTS)
    constkey_type = builder.module_builder.types_constkey()

    def inarybay_type(name):
        return inarybay_field(builder, "types", name)

    host_value_type = builder.module_builder.eval_value()  # a dependency (a host value)
    fields = [
        ("schema", inarybay_type("schema")),
        ("graph", builder.field(builder.use("themodel_llvm"), "graph", "type")),
        ("bytes", builder.field(builder.use("themodel_llvm"), "vector_information", "type")),
        ("nets", builder.map_type(constkey_type, inarybay_type("net"))),
        ("scopes", builder.map_type(constkey_type, inarybay_type("scope"))),
        ("nodes", builder.map_type(constkey_type, inarybay_type("node"))),
        ("ports", builder.map_type(constkey_type, inarybay_type("port"))),
        ("net_information_map", builder.map_type(constkey_type, builder.field(builder.use("net_information"), "type"))),
        ("states", builder.map_type(constkey_type, builder.module_builder.eval_type())),
        ("write_states", builder.map_type(constkey_type, builder.module_builder.eval_type())),
        ("results", builder.map_type(constkey_type, builder.module_builder.eval_type())),
        ("ids", builder.map_type(constkey_type, host_value_type)),
        ("readers", builder.map_type(builder.module_builder.types_string(), host_value_type)),
        ("writers", builder.map_type(builder.module_builder.types_string(), host_value_type)),
        ("write_values", builder.map_type(builder.module_builder.types_string(), builder.module_builder.eval_type())),
        ("root_origins", builder.map_type(constkey_type, builder.list_type(constkey_type))),
        ("element_origins", builder.map_type(constkey_type, builder.list_type(constkey_type))),
        ("procedure_reads", builder.map_type(constkey_type, host_value_type)),
        ("procedure_writes", builder.map_type(constkey_type, host_value_type)),
        ("literals", builder.map_type(constkey_type, host_value_type)),
        ("taken", builder.map_type(constkey_type, builder.module_builder.types_int_box())),
        ("boxes", builder.map_type(constkey_type, builder.field(builder.use("themodel"), "handle", "type"))),
    ]
    top.append(builder.let("codec", builder.define_object(builder.use("definer"), "inarybay_llvm codec")))
    top.append(
        builder.object_implementation(
            builder.use("codec"), builder.record(*[entry(name, type_) for name, type_ in fields])
        )
    )

    def inner(*keys):
        return builder.field(builder.use("inner"), *keys)

    def method(name, argument_type, result_type, body_):
        top.append(
            builder.method_implementation(
                builder.use("codec"),
                name,
                argument_type,
                builder.option_type_some(result_type),
                builder.module_builder.option_none_type(),
                builder.stage(body_),
            )
        )

    for field_name, type_ in fields:
        method(field_name, builder.tuple(), type_, builder.sequence(builder.return_(inner(field_name))))

    def lookup(map_name, lookup_key, what):
        """`what`: text, or an expression naming the missing thing."""
        what = builder.string(what) if isinstance(what, str) else what
        return codec_lookup(
            builder,
            inner(map_name),
            lookup_key,
            builder.module_builder.panic(
                builder.concatenate(builder.string("inarybay_llvm: "), what, builder.string(" is not of this codec"))
            ),
        )

    for name, map_name, type_ in [
        ("scope_by", "scopes", inarybay_type("scope")),
        ("node_by", "nodes", inarybay_type("node")),
        ("port_by", "ports", inarybay_type("port")),
        ("net_by", "nets", inarybay_type("net")),
        ("information_by", "net_information_map", builder.field(builder.use("net_information"), "type")),
        ("id_by", "ids", host_value_type),
    ]:
        method(name, constkey_type, type_, lookup(map_name, builder.use("arg"), "the " + name[:-3]))
    method(
        "state",
        inarybay_type("scope"),
        builder.module_builder.eval_type(),
        lookup("states", key(builder, builder.field(builder.use("arg"), "uid")), "the scope"),
    )
    method(
        "write_state",
        inarybay_type("scope"),
        builder.module_builder.eval_type(),
        lookup("write_states", key(builder, builder.field(builder.use("arg"), "uid")), "the scope"),
    )
    method(
        "result",
        inarybay_type("scope"),
        builder.module_builder.eval_type(),
        lookup("results", key(builder, builder.field(builder.use("arg"), "uid")), "the scope"),
    )
    method(
        "information",
        inarybay_type("net"),
        builder.field(builder.use("net_information"), "type"),
        lookup("net_information_map", key(builder, builder.field(builder.use("arg"), "uid")), "the net"),
    )
    method(
        "reader",
        builder.module_builder.types_string(),
        host_value_type,
        lookup("readers", builder.use("arg"), "the prefix"),
    )
    method(
        "writer",
        builder.module_builder.types_string(),
        host_value_type,
        lookup("writers", builder.use("arg"), "the prefix"),
    )
    method(
        "write_value",
        builder.module_builder.types_string(),
        builder.module_builder.eval_type(),
        lookup("write_values", builder.use("arg"), "the prefix"),
    )
    procedure_text = builder.concatenate(builder.string("the procedure "), builder.field(builder.use("arg"), "id"))
    method(
        "procedure_read",
        inarybay_type("scope"),
        host_value_type,
        lookup("procedure_reads", key(builder, builder.field(builder.use("arg"), "uid")), procedure_text),
    )
    method(
        "procedure_write",
        inarybay_type("scope"),
        host_value_type,
        lookup("procedure_writes", key(builder, builder.field(builder.use("arg"), "uid")), procedure_text),
    )


def _key_name(builder, prefix, uid):
    """`prefix` then the canonical text of the key `uid`, in a host body: the module function
    `key_name{prefix, uid}`."""

    def function_body():
        return body(
            builder,
            target_builder.return_method(
                builder,
                builder.concatenate(
                    argument(builder, "prefix"),
                    builder.call(builder.eval_builtin("constkey_canonical"), argument(builder, "uid")),
                ),
            ),
        )

    function = target_builder.module_function(
        builder,
        "key_name",
        [("prefix", builder.module_builder.types_string), ("uid", builder.module_builder.types_constkey)],
        builder.module_builder.types_string,
        function_body,
    )
    return target_builder.module_function_call(
        builder, function, entry("prefix", builder.string(prefix)), entry("uid", key(builder, uid))
    )


def slot_key(builder, kind, uid):
    """A state field's key, in a host body: "n" a net's value, "p" a fixed range's position, "s" a segment, "r" a
    custom node's write result, then the uid's canonical text."""
    return key(builder, _key_name(builder, kind, uid))


def state_key(builder, uid):
    """The state binding's name for a scope (by its uid), in a host body."""
    return key(builder, _key_name(builder, "__inarybay_state", uid))


def root_name(builder, uid):
    """The name of the binding a structure yields a net's value through (writing: a scope's root; a procedure's
    parameter, also reading), by the net's uid, in a host body: a string (a function's parameter name)."""
    return _key_name(builder, "__inarybay_root", uid)


def root_key(builder, uid):
    return key(builder, root_name(builder, uid))


def slots_object(builder, top):
    """A scope's slots: the uids (keys) of the nets it owns (held in variables), of its fixed ranges and of its
    serial nodes."""
    constkey_type = builder.module_builder.types_constkey()
    parts = [
        ("nets", builder.list_type(constkey_type)),
        ("ranges", builder.list_type(constkey_type)),
        ("segments", builder.list_type(constkey_type)),
    ]
    top.append(builder.let("slots", builder.define_object(builder.use("definer"), "inarybay_llvm slots")))
    top.append(
        builder.object_implementation(
            builder.use("slots"), builder.record(*[entry(name, type_) for name, type_ in parts])
        )
    )
    for name, type_ in parts:
        top.append(
            builder.method_implementation(
                builder.use("slots"),
                name,
                builder.tuple(),
                builder.option_type_some(type_),
                builder.module_builder.option_none_type(),
                builder.stage(builder.sequence(builder.return_(builder.field(builder.use("inner"), name)))),
            )
        )


def collect(builder, top):
    """`collect((codec, scope))`: the scope and those nested in it (not entering procedures) registered: scopes,
    nodes, ports, nets by uid key; `slots_of((codec, scope))` the scope's slots."""

    def inarybay_type(name):
        return inarybay_field(builder, "types", name)

    codec = builder.module_builder.field(builder.use("arg"), builder.number(0))
    scope = builder.module_builder.field(builder.use("arg"), builder.number(1))

    def put(map_, uid, value):
        return builder.call_method(map_, "put", builder.tuple(key(builder, uid), value))

    target_builder.set_function(
        builder,
        top,
        "inarybay_llvm",
        "collect",
        builder.tuple(builder.field(builder.use("codec"), "type"), inarybay_type("scope")),
        None,
        builder.sequence(
            put(builder.call_method_no_argument(codec, "scopes"), builder.field(scope, "uid"), scope),
            builder.foreach(
                builder.field(scope, "nodes"),
                "__node",
                builder.sequence(
                    put(
                        builder.call_method_no_argument(codec, "nodes"),
                        builder.field(builder.use("__node"), "uid"),
                        builder.use("__node"),
                    ),
                    builder.foreach(
                        builder.field(builder.use("__node"), "ports"),
                        "__port",
                        builder.sequence(
                            put(
                                builder.call_method_no_argument(codec, "ports"),
                                builder.field(builder.use("__port"), "uid"),
                                builder.use("__port"),
                            ),
                            builder.let("__net", inarybay_call(builder, "net_of", builder.use("__port"))),
                            put(
                                builder.call_method_no_argument(codec, "nets"),
                                builder.field(builder.use("__net"), "uid"),
                                builder.use("__net"),
                            ),
                        ),
                    ),
                    builder.foreach(
                        inarybay_call(builder, "nested", builder.use("__node")),
                        "__nested_scope",
                        builder.call(
                            builder.lower(builder.use("collect")), builder.tuple(codec, builder.use("__nested_scope"))
                        ),
                    ),
                ),
            ),
        ),
        declare=False,
    )
    constkey_type = builder.module_builder.types_constkey()
    target_builder.set_function(
        builder,
        top,
        "inarybay_llvm",
        "slots_of",
        inarybay_type("scope"),
        builder.field(builder.use("slots"), "type"),
        builder.sequence(
            builder.let("__nets", builder.list_new(constkey_type)),
            builder.foreach(
                inarybay_call(builder, "all_nets", builder.use("arg")),
                "__net",
                builder.if_only(
                    builder.equal(
                        builder.field(inarybay_call(builder, "owner", builder.use("__net")), "uid"),
                        builder.field(builder.use("arg"), "uid"),
                    ),
                    builder.match_of(
                        builder.field(builder.use("__net"), "store"),
                        "__store",
                        builder.sequence(),
                        entry(
                            "var",
                            builder.if_only(
                                builder.not_(
                                    builder.equal(
                                        builder.field(builder.field(builder.use("__net"), "type"), "len"),
                                        builder.int_of(0),
                                    )
                                ),
                                builder.push(
                                    builder.use("__nets"), key(builder, builder.field(builder.use("__net"), "uid"))
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("__ranges", builder.list_new(constkey_type)),
            builder.let("__segments", builder.list_new(constkey_type)),
            builder.foreach(
                builder.field(builder.use("arg"), "serial_nodes"),
                "__serial_node",
                builder.sequence(
                    builder.push(
                        builder.use("__segments"), key(builder, builder.field(builder.use("__serial_node"), "uid"))
                    ),
                    builder.match_of(
                        builder.field(builder.use("__serial_node"), "kind"),
                        "__kind_payload",
                        builder.sequence(),
                        entry(
                            "fixed_range",
                            builder.push(
                                builder.use("__ranges"),
                                key(builder, builder.field(builder.use("__serial_node"), "uid")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.call(
                    builder.lower(builder.field(builder.use("slots"), "new")),
                    builder.record(
                        entry("nets", builder.use("__nets")),
                        entry("ranges", builder.use("__ranges")),
                        entry("segments", builder.use("__segments")),
                    ),
                )
            ),
        ),
        declare=False,
    )


def themodel_llvm_call(builder, name, *fields):
    """A themodel_llvm failing host function's result in a constant function's body (its errors leave it)."""
    return unwrap_method(
        builder,
        builder.call(builder.lower(builder.field(builder.use("themodel_llvm"), name)), builder.record(*fields)),
        builder.module_builder.types_code_value(),
    )


def _themodel_llvm_must_ok(builder, name, *fields):
    """A themodel_llvm failing host function's result in a failing host function's body (its errors leave it)."""
    return must_ok(
        builder, builder.call(builder.lower(builder.field(builder.use("themodel_llvm"), name)), builder.record(*fields))
    )


def themodel_ref(builder, name, *arguments):
    """themodel's `ref.<name>(args)` (a ref constructor) in a host body."""
    ref_object = builder.lower(builder.field(builder.use("themodel"), "ref"))
    return builder.call(builder.field(ref_object, name), builder.tuple() if not arguments else arguments[0])


def _generate_body(builder, name, *extra):
    """A generated function's body (gen.gen_body over the scope `schema_scope` by its key)."""
    return gen_body(builder, name, lower_key(builder, "schema_scope"), *extra)


def build(builder, top):
    """`build_host({xx, loc, schema, graph})` (a failing host function): the codec (a host object: the constant
    functions of a caller lower it into the code they make), the schema validated, every type made in the context
    `xx`, the generated functions declared (dependencies: a module gets each when its code first uses it). A
    schema is a record (no constant), so a caller builds it where it calls this: in a constant function's body."""

    def inarybay_type(name):
        return inarybay_field(builder, "types", name)

    constkey_type = builder.module_builder.types_constkey()
    host_value_type = builder.module_builder.eval_value()
    graph = argument(builder, "graph")
    codec = builder.use("built_codec")
    xx_loc = [entry("xx", xx(builder)), entry("loc", loc(builder))]

    def llvm_member(name):
        return builder.lower(builder.field(builder.use("lib"), name))

    def information_of(ref):
        """Host statements binding `__net_information` to the net information of a value of the ref `ref`: its type, its
        option's types and constructors, and `lent`, the one type a value of the net is lent as (`lend_of`; a borrow
        type made once here: types compare by identity, so every lending site shares it)."""
        handle_type = builder.lower(builder.field(builder.use("themodel"), "handle", "type"))
        return [
            builder.let(
                "__type_initial",
                _themodel_llvm_must_ok(builder, "type_of", *xx_loc, entry("graph", graph), entry("ref", ref)),
            ),
            # a net of a named type the graph boxes (themodel_llvm: a type holding itself) carries the type itself:
            # `type_of` is the box, what a holder (a field, a payload, an element) stores; the holder boxes the value
            # it takes and reads its own through the box (inarybay_llvm_nodes `_box_*`, generate_value); its slot is an
            # option over the type itself (`option_of_type`)
            builder.let(
                "__boxed_handle",
                builder.match_of(
                    builder.call_method_no_argument(ref, "view"),
                    "__root_net",
                    builder.option_none(handle_type),
                    entry(
                        "named",
                        builder.if_else(
                            builder.call_method(graph, "boxed", builder.field(builder.use("__root_net"), "handle")),
                            builder.option_some(handle_type, builder.field(builder.use("__root_net"), "handle")),
                            builder.option_none(handle_type),
                        ),
                    ),
                ),
            ),
            builder.let(
                "__type",
                builder.if_else(
                    builder.field(builder.use("__boxed_handle"), "is_some"),
                    builder.call_method(graph, "type", builder.field(builder.use("__boxed_handle"), "value")),
                    builder.use("__type_initial"),
                ),
            ),
            builder.let(
                "__option_information",
                builder.if_else(
                    builder.field(builder.use("__boxed_handle"), "is_some"),
                    _themodel_llvm_must_ok(
                        builder, "option_of_type", *xx_loc, entry("graph", graph), entry("type", builder.use("__type"))
                    ),
                    _themodel_llvm_must_ok(
                        builder,
                        "option_of",
                        *xx_loc,
                        entry("graph", graph),
                        entry("ref", themodel_ref(builder, "option", ref)),
                    ),
                ),
            ),
            builder.let(
                "__lent_type",
                lend_of(
                    builder,
                    ref,
                    builder.use("__type"),
                    builder.call_method_no_argument(graph, "bytes"),
                    lambda name, information_ref: _themodel_llvm_must_ok(
                        builder, name, *xx_loc, entry("graph", graph), entry("ref", information_ref)
                    ),
                ),
            ),
            builder.let(
                "__net_information",
                builder.call(
                    builder.lower(builder.field(builder.use("net_information"), "new")),
                    builder.record(
                        entry("type", builder.use("__type")),
                        entry(
                            "slot_option", builder.call_method_no_argument(builder.use("__option_information"), "type")
                        ),
                        entry("ref", builder.call_method_no_argument(builder.use("__option_information"), "ref")),
                        entry("some", builder.call_method_no_argument(builder.use("__option_information"), "some")),
                        entry("none", builder.call_method_no_argument(builder.use("__option_information"), "none")),
                        entry("lent", builder.use("__lent_type")),
                    ),
                ),
            ),
        ]

    def function_throws_list(parameters, result_type):
        return builder.call(
            llvm_member("host_function_throws"),
            builder.record(
                entry("parameters", parameters),
                entry("return_type", result_type),
                entry("throws", builder.lower(builder.use("type_error"))),
            ),
        )

    def function_throws(parameters, result_type):
        return function_throws_list(builder.list_new(builder.module_builder.eval_type(), *parameters), result_type)

    def lend(net):
        """The type a value of the net is lent to a procedure as (the net's `lent`)."""
        return builder.call_method_no_argument(builder.call_method(codec, "information", net), "lent")

    def root_type(scope):
        return builder.call_method_no_argument(
            builder.call_method(
                codec, "information", inarybay_call(builder, "net_of", inarybay_call(builder, "root_port", scope))
            ),
            "type",
        )

    def result_fields(value_type):
        """Statements binding `__result_fields`, the result record's fields."""
        fields_map = builder.map_new(constkey_type, builder.module_builder.eval_type())
        return [
            builder.let("__result_fields", fields_map),
            builder.call_method(
                builder.use("__result_fields"), "put", builder.tuple(key(builder, builder.string("value")), value_type)
            ),
            builder.call_method(
                builder.use("__result_fields"),
                "put",
                builder.tuple(
                    key(builder, builder.string("position")),
                    builder.module_builder.as_(llvm_member("usize"), builder.module_builder.eval_type()),
                ),
            ),
        ]

    body_ = builder.sequence(
        builder.let("schema", argument(builder, "schema")),
        inarybay_call(builder, "validate_schema", builder.use("schema")),
        builder.let(
            "built_codec",
            builder.call(
                builder.lower(builder.field(builder.use("codec"), "new")),
                builder.record(
                    entry("schema", builder.use("schema")),
                    entry("graph", graph),
                    entry("bytes", builder.call_method_no_argument(graph, "bytes")),
                    *[
                        entry(name, builder.map_new(constkey_type, type_))
                        for name, type_ in [
                            ("nets", builder.lower(inarybay_type("net"))),
                            ("scopes", builder.lower(inarybay_type("scope"))),
                            ("nodes", builder.lower(inarybay_type("node"))),
                            ("ports", builder.lower(inarybay_type("port"))),
                            (
                                "net_information_map",
                                builder.lower(builder.field(builder.use("net_information"), "type")),
                            ),
                            ("states", builder.module_builder.eval_type()),
                            ("write_states", builder.module_builder.eval_type()),
                            ("results", builder.module_builder.eval_type()),
                            ("ids", host_value_type),
                            ("procedure_reads", host_value_type),
                            ("procedure_writes", host_value_type),
                            ("literals", host_value_type),
                        ]
                    ],
                    entry("taken", builder.map_new(constkey_type, builder.module_builder.types_int_box())),
                    entry(
                        "boxes",
                        builder.map_new(
                            constkey_type, builder.lower(builder.field(builder.use("themodel"), "handle", "type"))
                        ),
                    ),
                    entry("readers", builder.map_new(builder.module_builder.types_string(), host_value_type)),
                    entry("writers", builder.map_new(builder.module_builder.types_string(), host_value_type)),
                    entry(
                        "write_values",
                        builder.map_new(builder.module_builder.types_string(), builder.module_builder.eval_type()),
                    ),
                    entry("root_origins", builder.map_new(constkey_type, builder.list_type(constkey_type))),
                    entry("element_origins", builder.map_new(constkey_type, builder.list_type(constkey_type))),
                ),
            ),
        ),
        builder.foreach(
            builder.field(builder.use("schema"), "tops"),
            "schema_scope",
            builder.call(builder.lower(builder.use("collect")), builder.tuple(codec, builder.use("schema_scope"))),
        ),
        builder.foreach(
            builder.field(builder.use("schema"), "procedures"),
            "schema_scope",
            builder.call(builder.lower(builder.use("collect")), builder.tuple(codec, builder.use("schema_scope"))),
        ),
        # each net's types (a serial range's bytes or bits are its ref's type, as `port_type_ref` maps them)
        builder.foreach(
            builder.call_method_no_argument(codec, "nets"),
            "__net_entry",
            builder.sequence(
                builder.let("__net", builder.field(builder.use("__net_entry"), "value")),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            builder.field(builder.field(builder.use("__net"), "type"), "len"), builder.int_of(0)
                        )
                    ),
                    builder.sequence(
                        builder.let(
                            "__reference",
                            inarybay_call(
                                builder,
                                "port_type_ref",
                                builder.call_method(
                                    builder.field(builder.use("__net"), "type"), "get", builder.int_of(0)
                                ),
                            ),
                        ),
                        *information_of(builder.use("__reference")),
                        builder.call_method(
                            builder.call_method_no_argument(codec, "net_information_map"),
                            "put",
                            builder.tuple(
                                builder.field(builder.use("__net_entry"), "key"), builder.use("__net_information")
                            ),
                        ),
                        # a net of a named type the graph boxes (themodel_llvm: a type holding itself): its value is
                        # held as the box (`type_of` is the owned pointer); the handle, to box what the pass makes
                        builder.match_of(
                            builder.call_method_no_argument(builder.use("__reference"), "view"),
                            "__root_net",
                            builder.sequence(),
                            entry(
                                "named",
                                builder.if_only(
                                    builder.call_method(
                                        graph, "boxed", builder.field(builder.use("__root_net"), "handle")
                                    ),
                                    builder.call_method(
                                        builder.call_method_no_argument(codec, "boxes"),
                                        "put",
                                        builder.tuple(
                                            builder.field(builder.use("__net_entry"), "key"),
                                            builder.field(builder.use("__root_net"), "handle"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        # each scope's state records: reading, the nets' values and the fixed ranges' positions; writing, the nets'
        # values and the serial nodes' segments (owned byte vecs, there from the start: a node appends to its own)
        builder.let(
            "__bytes_type", builder.call_method_no_argument(builder.call_method_no_argument(graph, "bytes"), "type")
        ),
        builder.foreach(
            builder.call_method_no_argument(codec, "scopes"),
            "__scope_entry",
            builder.sequence(
                builder.let(
                    "__slots",
                    builder.call(
                        builder.lower(builder.use("slots_of")), builder.field(builder.use("__scope_entry"), "value")
                    ),
                ),
                builder.let("__field_map", builder.map_new(constkey_type, builder.module_builder.eval_type())),
                builder.let("__write_map", builder.map_new(constkey_type, builder.module_builder.eval_type())),
                builder.foreach(
                    builder.call_method_no_argument(builder.use("__slots"), "nets"),
                    "__net_key",
                    builder.call_method(
                        builder.use("__field_map"),
                        "put",
                        builder.tuple(
                            slot_key(builder, "net", builder.use("__net_key")),
                            builder.call_method_no_argument(
                                builder.call_method(codec, "information_by", builder.use("__net_key")), "slot_option"
                            ),
                        ),
                    ),
                ),
                builder.foreach(
                    builder.call_method_no_argument(builder.use("__slots"), "nets"),
                    "__net_key",
                    builder.call_method(
                        builder.use("__write_map"),
                        "put",
                        builder.tuple(
                            slot_key(builder, "net", builder.use("__net_key")),
                            builder.call_method_no_argument(
                                builder.call_method(codec, "information_by", builder.use("__net_key")), "slot_option"
                            ),
                        ),
                    ),
                ),
                builder.foreach(
                    builder.call_method_no_argument(builder.use("__slots"), "ranges"),
                    "__range_key",
                    builder.call_method(
                        builder.use("__field_map"),
                        "put",
                        builder.tuple(
                            slot_key(builder, "position", builder.use("__range_key")),
                            builder.module_builder.as_(llvm_member("usize"), builder.module_builder.eval_type()),
                        ),
                    ),
                ),
                builder.foreach(
                    builder.call_method_no_argument(builder.use("__slots"), "segments"),
                    "__segment_key",
                    builder.call_method(
                        builder.use("__write_map"),
                        "put",
                        builder.tuple(
                            slot_key(builder, "segment", builder.use("__segment_key")), builder.use("__bytes_type")
                        ),
                    ),
                ),
                builder.call_method(
                    builder.call_method_no_argument(codec, "states"),
                    "put",
                    builder.tuple(
                        builder.field(builder.use("__scope_entry"), "key"),
                        builder.call(llvm_member("host_record"), builder.use("__field_map")),
                    ),
                ),
                builder.call_method(
                    builder.call_method_no_argument(codec, "write_states"),
                    "put",
                    builder.tuple(
                        builder.field(builder.use("__scope_entry"), "key"),
                        builder.call(llvm_member("host_record"), builder.use("__write_map")),
                    ),
                ),
            ),
        ),
        # each node's id, a C string (what an error names)
        builder.foreach(
            builder.call_method_no_argument(codec, "nodes"),
            "__node_entry",
            builder.call_method(
                builder.call_method_no_argument(codec, "ids"),
                "put",
                builder.tuple(
                    builder.field(builder.use("__node_entry"), "key"),
                    builder.call(
                        llvm_member("c_string_dependency"),
                        builder.record(
                            entry(
                                "name",
                                builder.concatenate(
                                    builder.string("inarybay_node_"),
                                    builder.field(builder.field(builder.use("__node_entry"), "value"), "id"),
                                ),
                            ),
                            entry("text", builder.field(builder.field(builder.use("__node_entry"), "value"), "id")),
                        ),
                    ),
                ),
            ),
        ),
        builder.let(
            "bytes_type", builder.call_method_no_argument(builder.call_method_no_argument(codec, "bytes"), "type")
        ),
        # a procedure's reader `{value, position}` from the input (`__data`, `__end`) at `__position_start` and writer
        # appending its value to `__out0`, each taking the parameters after those (by name, a borrow of each value). A
        # dependency with a body compiles it at once, and a procedure's body calls procedures (itself included), so
        # every procedure is declared first (`host_function_declare`, the codec holding the dependency; declaring cannot
        # fail) and given its body after (`host_function_implementation`, whose misuse is caught below).
        builder.sequence(
            builder.foreach(
                builder.field(builder.use("schema"), "procedures"),
                "schema_scope",
                builder.sequence(
                    builder.let("root_type", root_type(builder.use("schema_scope"))),
                    *result_fields(builder.use("root_type")),
                    builder.let(
                        "type_result", builder.call(llvm_member("host_record"), builder.use("__result_fields"))
                    ),
                    builder.call_method(
                        builder.call_method_no_argument(codec, "results"),
                        "put",
                        builder.tuple(
                            key(builder, builder.field(builder.use("schema_scope"), "uid")), builder.use("type_result")
                        ),
                    ),
                    builder.let("parameter_names", builder.list_new(builder.module_builder.types_string())),
                    builder.let("parameter_types", builder.list_new(builder.module_builder.eval_type())),
                    builder.foreach(
                        builder.field(builder.use("schema_scope"), "parameters"),
                        "parameter_port",
                        builder.sequence(
                            builder.let(
                                "parameter_net",
                                inarybay_call(builder, "net_of", builder.field(builder.use("parameter_port"), "port")),
                            ),
                            builder.push(
                                builder.use("parameter_names"),
                                root_name(builder, builder.field(builder.use("parameter_net"), "uid")),
                            ),
                            builder.push(builder.use("parameter_types"), lend(builder.use("parameter_net"))),
                        ),
                    ),
                    builder.let(
                        "reader_parameter_names",
                        builder.list_new(
                            builder.module_builder.types_string(),
                            builder.string("__data"),
                            builder.string("__end"),
                            builder.string("__position_start"),
                        ),
                    ),
                    builder.let(
                        "reader_parameter_types",
                        builder.list_new(
                            builder.module_builder.eval_type(),
                            builder.call(llvm_member("pointer"), llvm_member("u8")),
                            llvm_member("usize"),
                            llvm_member("usize"),
                        ),
                    ),
                    builder.let(
                        "writer_parameter_names",
                        builder.list_new(builder.module_builder.types_string(), builder.string("__inarybay_value")),
                    ),
                    builder.let(
                        "writer_parameter_types",
                        builder.list_new(
                            builder.module_builder.eval_type(),
                            lend(
                                inarybay_call(
                                    builder, "net_of", inarybay_call(builder, "root_port", builder.use("schema_scope"))
                                )
                            ),
                        ),
                    ),
                    builder.foreach(
                        builder.use("parameter_names"),
                        "__parameter_name",
                        builder.sequence(
                            builder.push(builder.use("reader_parameter_names"), builder.use("__parameter_name")),
                            builder.push(builder.use("writer_parameter_names"), builder.use("__parameter_name")),
                        ),
                    ),
                    builder.foreach(
                        builder.use("parameter_types"),
                        "__parameter_type",
                        builder.sequence(
                            builder.push(builder.use("reader_parameter_types"), builder.use("__parameter_type")),
                            builder.push(builder.use("writer_parameter_types"), builder.use("__parameter_type")),
                        ),
                    ),
                    builder.call_method(
                        builder.call_method_no_argument(codec, "procedure_reads"),
                        "put",
                        builder.tuple(
                            key(builder, builder.field(builder.use("schema_scope"), "uid")),
                            builder.call(
                                llvm_member("host_function_declare"),
                                builder.record(
                                    entry(
                                        "name",
                                        builder.concatenate(
                                            builder.string("inarybay_procedure_read_"),
                                            builder.field(builder.use("schema_scope"), "id"),
                                        ),
                                    ),
                                    entry("parameters", builder.use("reader_parameter_names")),
                                    entry(
                                        "type",
                                        function_throws_list(
                                            builder.use("reader_parameter_types"), builder.use("type_result")
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.call_method(
                        builder.call_method_no_argument(codec, "procedure_writes"),
                        "put",
                        builder.tuple(
                            key(builder, builder.field(builder.use("schema_scope"), "uid")),
                            builder.call(
                                llvm_member("host_function_declare"),
                                builder.record(
                                    entry(
                                        "name",
                                        builder.concatenate(
                                            builder.string("inarybay_procedure_write_"),
                                            builder.field(builder.use("schema_scope"), "id"),
                                        ),
                                    ),
                                    entry("parameters", builder.use("writer_parameter_names")),
                                    entry(
                                        "type",
                                        function_throws_list(
                                            builder.use("writer_parameter_types"), builder.use("bytes_type")
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            )
        ),
        # the functions: a top level scope's reader `{value, position}` from a borrowed byte slice and writer appending
        # the value to a byte vec; a procedure's reader and writer (parameters after those)
        builder.foreach(
            builder.field(builder.use("schema"), "tops"),
            "schema_scope",
            builder.sequence(
                builder.let("root_type", root_type(builder.use("schema_scope"))),
                *result_fields(builder.use("root_type")),
                builder.let("type_result", builder.call(llvm_member("host_record"), builder.use("__result_fields"))),
                builder.call_method(
                    builder.call_method_no_argument(codec, "results"),
                    "put",
                    builder.tuple(
                        key(builder, builder.field(builder.use("schema_scope"), "uid")), builder.use("type_result")
                    ),
                ),
                # the writer borrows the root (its type lent, as a procedure's root is): the value stays the caller's
                builder.let(
                    "writer_root_lent",
                    lend(
                        inarybay_call(
                            builder, "net_of", inarybay_call(builder, "root_port", builder.use("schema_scope"))
                        )
                    ),
                ),
                builder.match_of(
                    builder.field(builder.use("schema_scope"), "configuration"),
                    "configuration",
                    builder.module_builder.panic(
                        builder.string("inarybay_llvm: a top level scope without a configuration")
                    ),
                    entry(
                        "some",
                        builder.sequence(
                            builder.if_only(
                                builder.field(builder.use("configuration"), "read"),
                                builder.call_method(
                                    builder.call_method_no_argument(codec, "readers"),
                                    "put",
                                    builder.tuple(
                                        builder.field(builder.use("configuration"), "prefix"),
                                        target_builder.function_dependency(
                                            builder,
                                            llvm_member("host_function_dependency"),
                                            builder.concatenate(
                                                builder.string("inarybay_read_"),
                                                builder.field(builder.use("configuration"), "prefix"),
                                            ),
                                            ["__inarybay_input"],
                                            function_throws(
                                                [builder.lower(builder.use("type_input"))], builder.use("type_result")
                                            ),
                                            _generate_body(
                                                builder, "generate_read_top", builder.use("__inarybay_input")
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            builder.if_only(
                                builder.field(builder.use("configuration"), "write"),
                                builder.call_method(
                                    builder.call_method_no_argument(codec, "write_values"),
                                    "put",
                                    builder.tuple(
                                        builder.field(builder.use("configuration"), "prefix"),
                                        builder.use("writer_root_lent"),
                                    ),
                                ),
                            ),
                            builder.if_only(
                                builder.field(builder.use("configuration"), "write"),
                                builder.call_method(
                                    builder.call_method_no_argument(codec, "writers"),
                                    "put",
                                    builder.tuple(
                                        builder.field(builder.use("configuration"), "prefix"),
                                        target_builder.function_dependency(
                                            builder,
                                            llvm_member("host_function_dependency"),
                                            builder.concatenate(
                                                builder.string("inarybay_write_"),
                                                builder.field(builder.use("configuration"), "prefix"),
                                            ),
                                            ["__inarybay_value"],
                                            function_throws(
                                                [builder.use("writer_root_lent")], builder.use("bytes_type")
                                            ),
                                            _generate_body(
                                                builder, "generate_write_top", builder.use("__inarybay_value")
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        builder.module_builder.try_catch_finally(
            builder.sequence(
                builder.foreach(
                    builder.field(builder.use("schema"), "procedures"),
                    "schema_scope",
                    builder.sequence(
                        builder.call(
                            llvm_member("host_function_implementation"),
                            builder.record(
                                entry(
                                    "dependency",
                                    builder.call_method(codec, "procedure_read", builder.use("schema_scope")),
                                ),
                                entry("body", _generate_body(builder, "generate_procedure_read")),
                            ),
                        ),
                        builder.call(
                            llvm_member("host_function_implementation"),
                            builder.record(
                                entry(
                                    "dependency",
                                    builder.call_method(codec, "procedure_write", builder.use("schema_scope")),
                                ),
                                entry(
                                    "body",
                                    _generate_body(builder, "generate_write_top", builder.use("__inarybay_value")),
                                ),
                            ),
                        ),
                    ),
                )
            ),
            ("__failure_errors", errors_type(builder), fail_errors(builder, builder.use("__failure_errors"))),
            None,
        ),
        builder.return_(codec),
    )
    target_builder.set_function(
        builder,
        top,
        "inarybay_llvm",
        "build_host",
        builder.record(
            entry("xx", target_builder.xx_type(builder)),
            entry("loc", target_builder.loc_type(builder)),
            entry("schema", inarybay_type("schema")),
            entry("graph", builder.field(builder.use("themodel_llvm"), "graph", "type")),
        ),
        builder.field(builder.use("codec"), "type"),
        body_,
        declare=False,
        fails=True,
    )


def scopes(builder, top):
    """`generate_init((codec, scope, write))`: the scope's fresh state (every option none, positions 0; writing, a fixed
    range's segment its zeroed buffer, there from the start: a nested scope's node may write into it first);
    `generate_scope((codec, scope, pass))`: the scope's block: its state bound, its nodes' code, and its value (reading:
    the root, taken out of its slot; writing: the scope's output buffer, both phases run into it)."""
    constkey_type = builder.module_builder.types_constkey()

    def ok_code(code_value):
        return builder.eresult_ok(builder.module_builder.types_code_value(), code_value)

    def put(field_key, code_value):
        return builder.call_method(
            builder.use("field_code_values"), "put", builder.tuple(field_key, ok_code(code_value))
        )

    constant_function_implementation(
        builder,
        top,
        "generate_init",
        body(
            builder,
            *arguments(builder, "generate_init", [("codec", "codec"), ("scope", "scope"), ("write", "bool")]),
            builder.let(
                "field_code_values",
                builder.map_new(
                    constkey_type,
                    builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value()),
                ),
            ),
            builder.let("scope_slots", builder.call(builder.lower(builder.use("slots_of")), builder.use("scope"))),
            builder.foreach(
                builder.call_method_no_argument(builder.use("scope_slots"), "nets"),
                "__net_key",
                builder.sequence(
                    builder.let(
                        "none",
                        builder.call_method_no_argument(
                            builder.call_method(builder.use("codec"), "information_by", builder.use("__net_key")),
                            "none",
                        ),
                    ),
                    put(
                        slot_key(builder, "net", builder.use("__net_key")),
                        snippet(builder, builder.call(lower_use(builder, "none"), builder.tuple())),
                    ),
                ),
            ),
            *bytes_lets(builder),
            builder.if_else(
                builder.use("write"),
                builder.foreach(
                    builder.call_method_no_argument(builder.use("scope_slots"), "segments"),
                    "__segment_key",
                    builder.sequence(
                        builder.let(
                            "__segment_node",
                            builder.call_method(builder.use("codec"), "node_by", builder.use("__segment_key")),
                        ),
                        builder.let("__length_box", builder.record(entry("value", builder.int_of(0)))),
                        builder.match_of(
                            builder.field(builder.use("__segment_node"), "kind"),
                            "__node_kind",
                            builder.sequence(),
                            entry(
                                "fixed_range",
                                builder.module_builder.set(
                                    builder.field(builder.use("__length_box"), "value"),
                                    builder.field(builder.use("__node_kind"), "length"),
                                ),
                            ),
                        ),
                        builder.let("length", builder.field(builder.use("__length_box"), "value")),
                        put(
                            slot_key(builder, "segment", builder.use("__segment_key")),
                            snippet(
                                builder,
                                _zeroed_bytes(builder, usize(builder, lower_use(builder, "length"))),
                            ),
                        ),
                    ),
                ),
                builder.foreach(
                    builder.call_method_no_argument(builder.use("scope_slots"), "ranges"),
                    "__range_key",
                    put(
                        slot_key(builder, "position", builder.use("__range_key")),
                        snippet(builder, usize(builder, builder.number(0))),
                    ),
                ),
            ),
            return_code(
                builder,
                unwrap_code_value_method(
                    builder,
                    target_builder.cast_value(
                        builder,
                        xx(builder),
                        loc(builder),
                        builder.if_else(
                            builder.use("write"),
                            builder.call_method(builder.use("codec"), "write_state", builder.use("scope")),
                            builder.call_method(builder.use("codec"), "state", builder.use("scope")),
                        ),
                        record_target(builder, builder.use("field_code_values")),
                    ),
                ),
            ),
        ),
    )
    _scope_functions(builder, top)
    # generate_nodes((codec, scope, pass)): the scope's nodes' code in the pass's order (the stream phase: the serial
    # nodes in stream order)
    constant_function_implementation(
        builder,
        top,
        "generate_nodes",
        body(
            builder,
            *arguments(builder, "generate_nodes", [("codec", "codec"), ("scope", "scope"), ("pass", "int")]),
            builder.let("codes", builder.list_new(target_builder.code_type(builder))),
            builder.let(
                "ordered_nodes",
                builder.if_else(
                    builder.equal(builder.use("pass"), builder.int_of(STREAM)),
                    builder.field(builder.use("scope"), "serial_nodes"),
                    inarybay_call(
                        builder,
                        "order",
                        builder.use("scope"),
                        builder.equal(builder.use("pass"), builder.int_of(WRITE)),
                    ),
                ),
            ),
            builder.foreach(
                builder.use("ordered_nodes"),
                "ordered_node",
                push_code(
                    builder,
                    "codes",
                    snippet(
                        builder,
                        constant_call(
                            builder,
                            "generate_node",
                            lower_use(builder, "codec"),
                            lower_key(builder, "scope"),
                            lower_key(builder, "ordered_node"),
                            lower_use(builder, "pass"),
                        ),
                    ),
                ),
            ),
            return_code(builder, sequence_codes(builder, builder.use("codes"))),
        ),
    )


def _scope_functions(builder, top):
    """`generate_scope((codec, scope, write))`; `generate_scope_stop((codec, scope, port))`, reading: after the nodes,
    the value of `port` (an array element's `stop`) set to the binding the caller made (`stop_key`);
    `generate_scope_tag((codec, scope, port, outer, tag))`, writing: after the value phase, the value of `port` (a
    default variant's tag) assigned to the enum's `tag` port of the scope `outer` (an owned copy of bytes or text)."""
    seeks = inarybay_call(builder, "needs_seek", builder.use("scope"))
    lets = [
        builder.let("state_key", state_key(builder, builder.field(builder.use("scope"), "uid"))),
        *bytes_lets(builder),
        builder.let("fixups", and_(builder, inarybay_call(builder, "is_stream_root", builder.use("scope")), seeks)),
    ]

    def init(write):
        return builder.let(
            "initial_state",
            snippet(
                builder,
                constant_call(
                    builder,
                    "generate_init",
                    lower_use(builder, "codec"),
                    lower_key(builder, "scope"),
                    builder.boolean(write),
                ),
            ),
        )

    def read_code(tail):
        return [
            init(False),
            builder.let("root_port", inarybay_call(builder, "root_port", builder.use("scope"))),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.module_builder.labeled(
                        "__scope_code",
                        builder.sequence(
                            builder.let("__start", builder.use("__position")),
                            builder.module_builder.bind_key(
                                lower_use(builder, "state_key"), graft(builder, builder.use("initial_state"))
                            ),
                            constant_call(
                                builder,
                                "generate_nodes",
                                lower_use(builder, "codec"),
                                lower_key(builder, "scope"),
                                builder.number(READ),
                            ),
                            *tail,
                            builder.module_builder.return_to(
                                "__scope_code",
                                constant_call(
                                    builder,
                                    "generate_take",
                                    lower_use(builder, "codec"),
                                    lower_key(builder, "scope"),
                                    lower_key(builder, "root_port"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ]

    def write_code(tail, fixups, root_assign):
        fixup_buffer = [builder.let("__fixups", bytes_new(builder))] if fixups else []
        apply = []
        if fixups:
            apply = [
                builder.let(
                    "__fixups_length",
                    dynamic_call(
                        builder,
                        "inarybay_fixups_length",
                        builder.module_builder.field(builder.use("__fixups"), module_binding(builder, "vec_data_key")),
                        builder.field(builder.use("__fixups"), "len"),
                        builder.field(builder.use("__output"), "len"),
                    ),
                ),
                builder.call(builder.field(builder.use("__output"), "zeroed"), builder.use("__fixups_length")),
                dynamic_call(
                    builder,
                    "inarybay_fixups_apply",
                    builder.module_builder.field(builder.use("__output"), module_binding(builder, "vec_data_key")),
                    builder.use("__fixups_length"),
                    builder.module_builder.field(builder.use("__fixups"), module_binding(builder, "vec_data_key")),
                    builder.field(builder.use("__fixups"), "len"),
                ),
            ]
        return return_code(
            builder,
            snippet(
                builder,
                builder.module_builder.labeled(
                    "__scope_code",
                    builder.sequence(
                        builder.let("__output", bytes_new(builder)),
                        *fixup_buffer,
                        builder.module_builder.bind_key(
                            lower_use(builder, "state_key"), graft(builder, builder.use("initial_state"))
                        ),
                        *root_assign,
                        constant_call(
                            builder,
                            "generate_nodes",
                            lower_use(builder, "codec"),
                            lower_key(builder, "scope"),
                            builder.number(WRITE),
                        ),
                        *tail,
                        constant_call(
                            builder,
                            "generate_nodes",
                            lower_use(builder, "codec"),
                            lower_key(builder, "scope"),
                            builder.number(STREAM),
                        ),
                        *apply,
                        builder.module_builder.return_to(
                            "__scope_code", taken(builder, builder.use("__output"), "bytes_type")
                        ),
                    ),
                ),
            ),
        )

    def writing(tail):
        # A root held in a range (a fixed range's bytes or bits as the scope's root) is not a binding the nodes
        # read: its value (`generate_named`) is assigned into the range before the nodes write.
        root_assign = [
            constant_call(
                builder,
                "generate_assign",
                lower_use(builder, "codec"),
                lower_key(builder, "scope"),
                lower_key(builder, "root_port"),
                constant_call(
                    builder,
                    "generate_named",
                    lower_use(builder, "codec"),
                    lower_key(builder, "scope"),
                    lower_key(builder, "root_port"),
                ),
                builder.boolean(True),
            )
        ]

        def code(assignments):
            return builder.if_else(
                builder.use("fixups"), write_code(tail, True, assignments), write_code(tail, False, assignments)
            )

        return builder.sequence(
            init(True),
            builder.let("root_port", inarybay_call(builder, "root_port", builder.use("scope"))),
            # a range-held root (`slice`, `bits`) is assigned before the nodes write
            builder.let(
                "__root_ranged",
                builder.match_of(
                    builder.field(inarybay_call(builder, "net_of", builder.use("root_port")), "store"),
                    "__root_store",
                    None,
                    entry(
                        "var", builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool())
                    ),
                    entry(
                        "slice", builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool())
                    ),
                    entry(
                        "bits", builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool())
                    ),
                ),
            ),
            builder.if_else(builder.use("__root_ranged"), code(root_assign), code([])),
        )

    constant_function_implementation(
        builder,
        top,
        "generate_scope",
        body(
            builder,
            *arguments(builder, "generate_scope", [("codec", "codec"), ("scope", "scope"), ("write", "bool")]),
            *lets,
            builder.if_else(builder.use("write"), writing([]), builder.sequence(*read_code([]))),
        ),
    )
    constant_function_implementation(
        builder,
        top,
        "generate_scope_stop",
        body(
            builder,
            *arguments(builder, "generate_scope_stop", [("codec", "codec"), ("scope", "scope"), ("port", "port")]),
            *lets,
            builder.let("stop_key", stop_key(builder, builder.field(builder.use("port"), "uid"))),
            *read_code(
                [
                    builder.module_builder.set(
                        builder.module_builder.scope_use_key(lower_use(builder, "stop_key")),
                        constant_call(
                            builder,
                            "generate_value",
                            lower_use(builder, "codec"),
                            lower_key(builder, "scope"),
                            lower_key(builder, "port"),
                            builder.boolean(False),
                        ),
                    )
                ]
            ),
        ),
    )
    tag_value = constant_call(
        builder,
        "generate_value",
        lower_use(builder, "codec"),
        lower_key(builder, "scope"),
        lower_key(builder, "port"),
        builder.boolean(True),
    )

    def assign(value):
        return constant_call(
            builder,
            "generate_assign",
            lower_use(builder, "codec"),
            lower_key(builder, "outer"),
            lower_key(builder, "tag"),
            value,
            builder.boolean(True),
        )

    constant_function_implementation(
        builder,
        top,
        "generate_scope_tag",
        body(
            builder,
            *arguments(
                builder,
                "generate_scope_tag",
                [
                    ("codec", "codec"),
                    ("scope", "scope"),
                    ("port", "port"),
                    ("outer", "scope"),
                    ("tag", "port"),
                ],
            ),
            *lets,
            builder.let("net", inarybay_call(builder, "net_of", builder.use("port"))),
            builder.if_else(
                is_byte_vec(builder, builder.use("net")),
                writing(
                    [
                        *copy_bytes(
                            builder,
                            "__tag_value",
                            builder.module_builder.field(tag_value, module_binding(builder, "vec_data_key")),
                            builder.field(tag_value, "len"),
                        ),
                        assign(builder.use("__tag_value")),
                    ]
                ),
                writing([builder.let("__tag_value", tag_value), assign(builder.use("__tag_value"))]),
            ),
        ),
    )


def stop_key(builder, uid):
    """The name of the binding an array's loop reads an element's `stop` from, by the port's uid, in a host body."""
    return key(
        builder,
        builder.concatenate(
            builder.string("__inarybay_stop"),
            builder.call(builder.eval_builtin("constkey_canonical"), key(builder, uid)),
        ),
    )


def is_byte_vec(builder, net):
    """Host: whether the net's values are bytes or text (byte vecs: an owned copy is made where one is stored)."""
    return builder.match_of(
        builder.call_method_no_argument(
            inarybay_call(
                builder, "port_type_ref", builder.call_method(builder.field(net, "type"), "get", builder.int_of(0))
            ),
            "view",
        ),
        "__boxed_view",
        builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()),
        entry("bytes", builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool())),
        entry("string", builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool())),
    )


def lend_of(builder, ref_expr, type_expr, bytes_information, information_call):
    """Host: the type a value of the ref `ref_expr` (its type `type_expr`) is lent as, where code binds or passes it
    without taking it: bytes and text, lists, options and maps as their borrow types (`bytes_information` the graph's
    byte vec information, `information_call(name, ref)` themodel_llvm's `list_of`/`option_of`/`map_of` information); a
    struct or union holding owned values (it drops) as lifetimes.atz's shared borrow of it (`lifetimes.ref`: fields and
    payloads read through it); any other value as itself (a copy)."""

    def lent(value):
        return builder.module_builder.return_to("__lend", value)

    return builder.module_builder.labeled(
        "__lend",
        builder.sequence(
            builder.match_of(
                builder.call_method_no_argument(ref_expr, "view"),
                "__lent_view",
                builder.sequence(),
                entry("bytes", lent(builder.call_method_no_argument(bytes_information, "ref"))),
                entry("string", lent(builder.call_method_no_argument(bytes_information, "ref"))),
                *[
                    entry(kind, lent(builder.call_method_no_argument(information_call(kind + "_of", ref_expr), "ref")))
                    for kind in ["list", "option", "map"]
                ],
            ),
            builder.if_only(
                builder.field(
                    builder.call(
                        builder.module_builder.eval_aspect_lookup(),
                        builder.tuple(type_expr, builder.lower(builder.use("drop_aspect")), xx(builder)),
                    ),
                    "is_some",
                ),
                lent(
                    host_call_record(
                        builder,
                        "lifetimes_ref",
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("type", type_expr),
                    )
                ),
            ),
            lent(type_expr),
        ),
    )


def assign_does(builder, port_binding, write):
    """Host lets binding `assignment_happens`: whether `generate_assign` of the port in the pass makes any code (a
    store, or a check of the stored value), so a caller evaluates the value only then: a reference evaluated and never
    consumed keeps a reservation on its root."""
    return [
        builder.let("net", inarybay_call(builder, "net_of", builder.use(port_binding))),
        builder.let(
            "assignment_mode",
            inarybay_call(
                builder,
                "assign_mode",
                builder.use(port_binding),
                builder.module_builder.as_(builder.boolean(write), builder.module_builder.types_bool()),
            ),
        ),
        *_structural(builder, write),
        builder.let(
            "assignment_variable",
            builder.match_of(
                builder.field(builder.use("net"), "store"),
                "__assigned",
                builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()),
                entry("var", builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool())),
            ),
        ),
        builder.let(
            "assignment_happens",
            builder.if_else(
                builder.equal(builder.use("assignment_mode"), builder.int_of(2)),
                builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()),
                and_(
                    builder,
                    builder.equal(builder.use("assignment_mode"), builder.int_of(1)),
                    builder.if_else(
                        builder.use("assignment_variable"),
                        builder.equal(builder.use("writer_kind"), builder.int_of(0)),
                        builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()),
                    ),
                ),
            ),
        ),
    ]


def and_(builder, left, right):
    return builder.if_else(
        left, right, builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool())
    )


def bytes_lets(builder):
    """Host lets in a constant function (`codec` bound): the byte vec's constructor `new_bytes`, its type
    `bytes_type`."""
    return [
        builder.let(
            "new_bytes",
            builder.call_method_no_argument(builder.call_method_no_argument(builder.use("codec"), "bytes"), "new"),
        ),
        builder.let(
            "bytes_type",
            builder.call_method_no_argument(builder.call_method_no_argument(builder.use("codec"), "bytes"), "type"),
        ),
    ]


def taken(builder, value, type_binding):
    """In a snippet: `value` (a binding) taken as the type bound as `type_binding`: an owned binding moves out (a
    labeled block's or match arm's value is not taken by itself: the binding would drop as the block or arm ends); a
    plain value is itself."""
    return builder.module_builder.as_(value, lower_use(builder, type_binding))


def _zeroed_bytes(builder, length_expr):
    """In a snippet: a new owned byte vec of `length_expr` zero bytes (none: empty)."""
    return builder.module_builder.labeled(
        "__zeroed_bytes",
        builder.sequence(
            builder.let("__bytes", bytes_new(builder)),
            builder.call(builder.field(builder.use("__bytes"), "zeroed"), length_expr),
            builder.module_builder.return_to(
                "__zeroed_bytes", builder.call(builder.field(builder.use("__bytes"), "move"), builder.tuple())
            ),
        ),
    )


def _structural(builder, write):
    """Host: whether the pass yields the value of `net` through a structure rather than storing it (`writer_kind`: 0 no,
    1 a binding named by the net, `root_key`, 2 an object's field): writing, its winning producer is a scope's root
    or a procedure's parameter (1) or an object's field (2, the field of the object's value); reading, a procedure's
    parameter (1). Binds `writer` to that producer."""
    arms = [
        entry(
            "param",
            builder.module_builder.set(builder.field(builder.use("writer_kind_box"), "value"), builder.int_of(1)),
        )
    ]
    if write:
        arms += [
            entry(
                "root",
                builder.module_builder.set(builder.field(builder.use("writer_kind_box"), "value"), builder.int_of(1)),
            ),
            entry(
                "object",
                builder.module_builder.set(builder.field(builder.use("writer_kind_box"), "value"), builder.int_of(2)),
            ),
        ]
    return [
        builder.let(
            "writers",
            inarybay_call(
                builder,
                "writers",
                builder.use("net"),
                builder.module_builder.as_(builder.boolean(write), builder.module_builder.types_bool()),
            ),
        ),
        builder.let("writer_kind_box", builder.record(entry("value", builder.int_of(0)))),
        builder.if_only(
            builder.not_(builder.equal(builder.field(builder.use("writers"), "len"), builder.int_of(0))),
            builder.sequence(
                builder.let("writer", builder.call_method(builder.use("writers"), "get", builder.int_of(0))),
                builder.match_of(
                    builder.field(builder.field(builder.use("writer"), "node"), "kind"),
                    "__writer_kind",
                    builder.sequence(),
                    *arms,
                ),
            ),
        ),
        builder.let("writer_kind", builder.field(builder.use("writer_kind_box"), "value")),
    ]


def values(builder, top):
    """`generate_value((codec, scope, port, write))`: a port's value, read where the code is (a borrow of a stored
    value: the value stays in its slot; a fixed range's bytes copied, its bits as the int carrying them);
    `generate_named((codec, scope, port))`, writing: the port's value where a binding yields it (a nested scope's root
    through its parent's port or array element, else the binding named by the net: the writer's value, a match's
    payload, a procedure's parameter); `generate_take((codec,
    scope, port))`: reading, the value moved out of its slot (what holds it: an object's field, a scope's root, a
    variant's payload, a list's element); `generate_assign((codec, scope, port, value, write))`: `value` stored as the
    port's value when the port produces it in the pass (nothing when a higher priority producer wins or a structure
    yields it, a check of the stored value for a derived producer that lost); `generate_equal((codec, net, a, b))` the
    comparison of two values of the net's type. Taking a procedure's parameter, comparing values of a type with no
    comparison and reading a net after its value was taken are the schema's errors (the constant function's)."""
    prelude = [
        builder.let("net", inarybay_call(builder, "net_of", builder.use("port"))),
        builder.let(
            "node_id",
            builder.call_method(
                builder.use("codec"),
                "id_by",
                key(builder, builder.field(builder.field(builder.use("port"), "node"), "uid")),
            ),
        ),
        builder.let("owner", inarybay_call(builder, "owner", builder.use("net"))),
        builder.let("state_key", state_key(builder, builder.field(builder.use("owner"), "uid"))),
        builder.let("net_slot_key", slot_key(builder, "net", builder.field(builder.use("net"), "uid"))),
        # whether a holder of the net's value stores it as a box (the graph boxes its named type): writing, the value
        # read out of its holder (a field of the parent's value, an element of the array's) is read through the box
        builder.let(
            "boxed",
            builder.call_method(
                builder.call_method_no_argument(builder.use("codec"), "boxes"),
                "has",
                key(builder, builder.field(builder.use("net"), "uid")),
            ),
        ),
    ]

    def segment_lets(store_payload):
        """Host lets for a range-held net (`store_payload` its store's payload): the segment's state key
        `segment_state_key`, its position key `position_slot_key` and segment key `segment_slot_key`."""
        return [
            builder.let("segment", builder.field(store_payload, "segment")),
            builder.let(
                "segment_state_key",
                state_key(builder, builder.field(builder.field(builder.use("segment"), "scope"), "uid")),
            ),
            builder.let(
                "position_slot_key", slot_key(builder, "position", builder.field(builder.use("segment"), "uid"))
            ),
            builder.let("segment_slot_key", slot_key(builder, "segment", builder.field(builder.use("segment"), "uid"))),
        ]

    def at_segment(write, use):
        """In a snippet: `use(ptr)` (a snippet expression over the pointer to the segment's first byte: reading, in
        the input; writing, its buffer, a field of the writing state)."""
        if write:
            return use(
                builder.module_builder.field(
                    field(builder, state(builder, "segment_state_key"), "segment_slot_key"),
                    module_binding(builder, "vec_data_key"),
                )
            )
        return use(
            builder.module_builder.operator_add(
                builder.use("__data"), field(builder, state(builder, "segment_state_key"), "position_slot_key")
            )
        )

    def held(place, raw):
        """In a snippet: the payload of the option at `place` (a state's slot) left in it: a plain value copied; a
        value that drops (`raw`) matched through the option's borrow (`ref`, a borrow of the slot): the payload comes
        out as a reference derived from the borrow, in place (its leaves the slot's places, collections/tagged.py's
        `payload_of` through the borrow's union aspect), so a union payload is matched and a struct's fields are read
        through it, nothing moving. Each slot is assigned once, before every read of it, the state outliving the
        reads: a net read after a structure took its value is the schema's error (`variable_value`)."""
        if not raw:
            return builder.match_of(
                place, "__boxed_value", None, entry("some", builder.use("__boxed_value")), entry("none", trap(builder))
            )
        return builder.match_of(
            builder.module_builder.as_(place, lower_use(builder, "ref")),
            "__holder",
            None,
            entry("some", builder.use("__holder")),
            entry("none", trap(builder)),
        )

    information = [
        builder.let(
            "net_information_value", builder.call_method(builder.use("codec"), "information", builder.use("net"))
        ),
        builder.let("ref", builder.call_method_no_argument(builder.use("net_information_value"), "ref")),
        builder.let("value_type", builder.call_method_no_argument(builder.use("net_information_value"), "type")),
        builder.let("some", builder.call_method_no_argument(builder.use("net_information_value"), "some")),
        builder.let("lent", builder.call_method_no_argument(builder.use("net_information_value"), "lent")),
        *bytes_lets(builder),
    ]

    def slice_value(write):
        return [
            builder.let("start", builder.field(builder.use("__store"), "start")),
            builder.let("length", builder.field(builder.use("__store"), "length")),
            return_code(
                builder,
                snippet(
                    builder,
                    at_segment(
                        write,
                        lambda pointer: builder.module_builder.labeled(
                            "__segment_value",
                            builder.sequence(
                                *copy_bytes(
                                    builder,
                                    "__segment_bytes",
                                    builder.module_builder.operator_add(pointer, lower_use(builder, "start")),
                                    usize(builder, lower_use(builder, "length")),
                                ),
                                builder.module_builder.return_to(
                                    "__segment_value", taken(builder, builder.use("__segment_bytes"), "bytes_type")
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ]

    def bits_value(write):
        return [
            builder.let("start_bit", builder.field(builder.use("__store"), "start_bit")),
            builder.let("bit_count", builder.field(builder.use("__store"), "bits")),
            builder.let("most_significant_first", builder.field(builder.use("__store"), "most_significant_bit_first")),
            return_code(
                builder,
                snippet(
                    builder,
                    at_segment(
                        write,
                        lambda pointer: wrap(
                            builder,
                            dynamic_call(
                                builder,
                                "inarybay_bits_get",
                                pointer,
                                usize(builder, lower_use(builder, "start_bit")),
                                usize(builder, lower_use(builder, "bit_count")),
                                builder.module_builder.as_(
                                    lower_use(builder, "most_significant_first"), module_binding(builder, "type_i1")
                                ),
                            ),
                            lower_use(builder, "value_type"),
                        ),
                    ),
                ),
            ),
        ]

    def through_box(make):
        """The value `make()` (a snippet, made once per use), read out of its holder, as the result: a boxed net's
        through its box (the box's one element, in place: a borrow of the box reads as a borrow of the value)."""
        return builder.sequence(
            builder.if_only(
                builder.use("boxed"),
                code_snippet(builder, builder.call(builder.field(make(), "get"), builder.tuple())),
            ),
            code_snippet(builder, make()),
        )

    def named_value():
        """Host statements, writing: the value of `net` where a binding yields it: a nested scope's root is its
        parent's port value (a sized, captured, positioned or scanned region's) or an element of an array's value
        (`element_origins`: its scope, port and the index's binding name); else a binding by name (`root_key`: the
        writer's value, a match's payload, a procedure's parameter)."""

        def codec_map_get(map_name):
            return builder.call_method(
                builder.call_method_no_argument(builder.use("codec"), map_name), "get", builder.use("net_lookup_key")
            )

        return [
            builder.let("net_lookup_key", key(builder, builder.field(builder.use("net"), "uid"))),
            builder.let("root_key", root_key(builder, builder.field(builder.use("net"), "uid"))),
            builder.if_only(
                builder.call_method(
                    builder.call_method_no_argument(builder.use("codec"), "root_origins"),
                    "has",
                    builder.use("net_lookup_key"),
                ),
                builder.sequence(
                    builder.let("origin", codec_map_get("root_origins")),
                    builder.let("origin_scope", builder.call_method(builder.use("origin"), "get", builder.int_of(0))),
                    builder.let("origin_port", builder.call_method(builder.use("origin"), "get", builder.int_of(1))),
                    return_code(
                        builder,
                        snippet(
                            builder,
                            constant_call(
                                builder,
                                "generate_value",
                                lower_use(builder, "codec"),
                                lower_use(builder, "origin_scope"),
                                lower_use(builder, "origin_port"),
                                builder.boolean(True),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.call_method(
                    builder.call_method_no_argument(builder.use("codec"), "element_origins"),
                    "has",
                    builder.use("net_lookup_key"),
                ),
                builder.sequence(
                    builder.let("origin", codec_map_get("element_origins")),
                    builder.let("origin_scope", builder.call_method(builder.use("origin"), "get", builder.int_of(0))),
                    builder.let("origin_port", builder.call_method(builder.use("origin"), "get", builder.int_of(1))),
                    builder.let(
                        "origin_array_index", builder.call_method(builder.use("origin"), "get", builder.int_of(2))
                    ),
                    through_box(
                        lambda: builder.call(
                            builder.field(
                                constant_call(
                                    builder,
                                    "generate_value",
                                    lower_use(builder, "codec"),
                                    lower_use(builder, "origin_scope"),
                                    lower_use(builder, "origin_port"),
                                    builder.boolean(True),
                                ),
                                "at",
                            ),
                            builder.module_builder.scope_use_key(lower_use(builder, "origin_array_index")),
                        )
                    ),
                ),
            ),
            return_code(
                builder, snippet(builder, builder.module_builder.scope_use_key(lower_use(builder, "root_key")))
            ),
        ]

    def variable_value(write):
        stored = builder.if_else(
            builder.field(
                builder.call(
                    builder.module_builder.eval_aspect_lookup(),
                    builder.tuple(builder.use("value_type"), builder.lower(builder.use("drop_aspect")), xx(builder)),
                ),
                "is_some",
            ),
            code_snippet(builder, held(field(builder, state(builder), "net_slot_key"), True)),
            code_snippet(builder, held(field(builder, state(builder), "net_slot_key"), False)),
        )
        if not write:
            return builder.sequence(
                builder.if_only(
                    builder.call_method(
                        builder.call_method_no_argument(builder.use("codec"), "taken"),
                        "has",
                        key(builder, builder.field(builder.use("net"), "uid")),
                    ),
                    fail_return(builder)(
                        builder.concatenate(
                            builder.string("inarybay_llvm: the value of net "),
                            inarybay_call(builder, "net_describe", builder.use("net")),
                            builder.string(" is read after a structure took it"),
                        )
                    ),
                ),
                *_structural(builder, False),
                builder.if_only(
                    builder.equal(builder.use("writer_kind"), builder.int_of(1)),
                    return_code(
                        builder, snippet(builder, builder.module_builder.scope_use_key(lower_use(builder, "root_key")))
                    ),
                ),
                stored,
            )
        return builder.sequence(
            *_structural(builder, True),
            # a binding yields the value (`generate_named`)
            builder.if_only(
                builder.equal(builder.use("writer_kind"), builder.int_of(1)),
                return_code(
                    builder,
                    snippet(
                        builder,
                        constant_call(
                            builder,
                            "generate_named",
                            lower_use(builder, "codec"),
                            lower_key(builder, "scope"),
                            lower_key(builder, "port"),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("writer_kind"), builder.int_of(2)),
                builder.sequence(
                    # the object's field: its value is the object's value's field
                    builder.let("writer", builder.call_method(builder.use("writers"), "get", builder.int_of(0))),
                    builder.let(
                        "object_field_port",
                        inarybay_call(
                            builder,
                            "port_named",
                            builder.field(builder.use("writer"), "node"),
                            builder.string("output"),
                        ),
                    ),
                    builder.let(
                        "field_name",
                        builder.record(
                            entry(
                                "value",
                                builder.module_builder.as_(builder.string(""), builder.module_builder.types_string()),
                            )
                        ),
                    ),
                    builder.foreach(
                        builder.field(builder.field(builder.use("writer"), "node"), "fields"),
                        "__object_field",
                        builder.if_only(
                            builder.equal(
                                builder.field(builder.field(builder.use("__object_field"), "port"), "uid"),
                                builder.field(builder.use("writer"), "uid"),
                            ),
                            builder.module_builder.set(
                                builder.field(builder.use("field_name"), "value"),
                                builder.call_method_no_argument(
                                    builder.field(builder.use("__object_field"), "field"), "name"
                                ),
                            ),
                        ),
                    ),
                    builder.let("field_key", key(builder, builder.field(builder.use("field_name"), "value"))),
                    through_box(
                        lambda: builder.module_builder.field(
                            constant_call(
                                builder,
                                "generate_value",
                                lower_use(builder, "codec"),
                                lower_key(builder, "scope"),
                                lower_key(builder, "object_field_port"),
                                builder.boolean(True),
                            ),
                            lower_use(builder, "field_key"),
                        )
                    ),
                ),
            ),
            stored,
        )

    def value_body(write):
        return builder.match_of(
            builder.field(builder.use("net"), "store"),
            "__store",
            None,
            entry(
                "var",
                builder.sequence(
                    builder.let("root_key", root_key(builder, builder.field(builder.use("net"), "uid"))),
                    variable_value(write),
                ),
            ),
            entry("slice", builder.sequence(*segment_lets(builder.use("__store")), *slice_value(write))),
            entry("bits", builder.sequence(*segment_lets(builder.use("__store")), *bits_value(write))),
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
                [("codec", "codec"), ("scope", "scope"), ("port", "port"), ("write", "bool")],
            ),
            *prelude,
            *information,
            builder.if_else(builder.use("write"), value_body(True), value_body(False)),
        ),
    )
    constant_function_implementation(
        builder,
        top,
        "generate_named",
        body(
            builder,
            *arguments(builder, "generate_named", [("codec", "codec"), ("scope", "scope"), ("port", "port")]),
            *prelude,
            *named_value(),
        ),
    )
    constant_function_implementation(
        builder,
        top,
        "generate_take",
        body(
            builder,
            *arguments(builder, "generate_take", [("codec", "codec"), ("scope", "scope"), ("port", "port")]),
            *prelude,
            *information,
            builder.match_of(
                builder.field(builder.use("net"), "store"),
                "__store",
                None,
                entry(
                    "var",
                    builder.sequence(
                        *_structural(builder, False),
                        builder.if_only(
                            builder.equal(builder.use("writer_kind"), builder.int_of(1)),
                            fail_return(builder)(
                                builder.concatenate(
                                    builder.string(
                                        "inarybay_llvm: a procedure's parameter can't be taken into a structure (net "
                                    ),
                                    inarybay_call(builder, "net_describe", builder.use("net")),
                                    builder.string(")"),
                                ),
                            ),
                        ),
                        builder.call_method(
                            builder.call_method_no_argument(builder.use("codec"), "taken"),
                            "put",
                            builder.tuple(
                                key(builder, builder.field(builder.use("net"), "uid")),
                                builder.module_builder.as_(builder.int_of(1), builder.module_builder.types_int_box()),
                            ),
                        ),
                        # a value that drops moves out of its slot (the slot's `move()`: the field moves out of
                        # the state, the match then moves the payload out); a plain one is copied
                        builder.if_else(
                            builder.field(
                                builder.call(
                                    builder.module_builder.eval_aspect_lookup(),
                                    builder.tuple(
                                        builder.use("value_type"),
                                        builder.lower(builder.use("drop_aspect")),
                                        xx(builder),
                                    ),
                                ),
                                "is_some",
                            ),
                            return_code(
                                builder,
                                snippet(
                                    builder,
                                    builder.match_of(
                                        builder.call(
                                            builder.field(field(builder, state(builder), "net_slot_key"), "move"),
                                            builder.tuple(),
                                        ),
                                        "__taken",
                                        None,
                                        entry("some", taken(builder, builder.use("__taken"), "value_type")),
                                        entry("none", trap(builder)),
                                    ),
                                ),
                            ),
                            return_code(
                                builder,
                                snippet(
                                    builder,
                                    builder.match_of(
                                        field(builder, state(builder), "net_slot_key"),
                                        "__taken",
                                        None,
                                        entry("some", taken(builder, builder.use("__taken"), "value_type")),
                                        entry("none", trap(builder)),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                entry("slice", builder.sequence(*segment_lets(builder.use("__store")), *slice_value(False))),
                entry("bits", builder.sequence(*segment_lets(builder.use("__store")), *bits_value(False))),
            ),
        ),
    )
    value = graft(builder, builder.use("value"))

    def store_variable(write):
        stored = return_code(
            builder,
            snippet(
                builder,
                builder.module_builder.set(
                    field(builder, state(builder), "net_slot_key"), builder.call(lower_use(builder, "some"), value)
                ),
            ),
        )
        return builder.sequence(
            *_structural(builder, write),
            builder.if_only(
                builder.not_(builder.equal(builder.use("writer_kind"), builder.int_of(0))),
                code_snippet(builder, builder.sequence()),
            ),
            stored,
        )

    def assign(write):
        return builder.match_of(
            builder.field(builder.use("net"), "store"),
            "__store",
            None,
            entry("var", store_variable(write)),
            entry(
                "slice",
                builder.sequence(
                    *segment_lets(builder.use("__store")),
                    builder.let("start", builder.field(builder.use("__store"), "start")),
                    builder.let("length", builder.field(builder.use("__store"), "length")),
                    # writing into the segment's buffer; reading, the range's bytes are where they are
                    (
                        return_code(
                            builder,
                            snippet(
                                builder,
                                builder.sequence(
                                    # the value's code runs once: lent (bound as the net's borrow type, held where it
                                    # is: an owned field stays in place), then read through the binding
                                    builder.let(
                                        "__segment_value", builder.module_builder.as_(value, lower_use(builder, "lent"))
                                    ),
                                    builder.if_only(
                                        builder.not_(
                                            builder.equal(
                                                builder.field(builder.use("__segment_value"), "len"),
                                                lower_use(builder, "length"),
                                            )
                                        ),
                                        throw(
                                            builder,
                                            "length",
                                            [
                                                ("length", builder.field(builder.use("__segment_value"), "len")),
                                                ("expected", usize(builder, lower_use(builder, "length"))),
                                            ],
                                        ),
                                    ),
                                    at_segment(
                                        True,
                                        lambda pointer: dynamic_call(
                                            builder,
                                            "inarybay_copy",
                                            builder.module_builder.operator_add(pointer, lower_use(builder, "start")),
                                            builder.module_builder.field(
                                                builder.use("__segment_value"), module_binding(builder, "vec_data_key")
                                            ),
                                            usize(builder, lower_use(builder, "length")),
                                        ),
                                    ),
                                ),
                            ),
                        )
                        if write
                        else code_snippet(builder, builder.sequence())
                    ),
                ),
            ),
            entry(
                "bits",
                builder.sequence(
                    *segment_lets(builder.use("__store")),
                    builder.let("start_bit", builder.field(builder.use("__store"), "start_bit")),
                    builder.let("bit_count", builder.field(builder.use("__store"), "bits")),
                    builder.let(
                        "most_significant_first", builder.field(builder.use("__store"), "most_significant_bit_first")
                    ),
                    (
                        return_code(
                            builder,
                            snippet(
                                builder,
                                builder.sequence(
                                    builder.let(
                                        "__assigned_value", wrap(builder, value, module_binding(builder, "type_u64"))
                                    ),
                                    builder.if_only(
                                        builder.not_(
                                            dynamic_call(
                                                builder,
                                                "inarybay_fits",
                                                wrap(
                                                    builder,
                                                    builder.use("__assigned_value"),
                                                    module_binding(builder, "type_i64"),
                                                ),
                                                i32(builder, lower_use(builder, "bit_count")),
                                                builder.module_builder.as_(
                                                    builder.boolean(False), module_binding(builder, "type_i1")
                                                ),
                                            )
                                        ),
                                        throw(
                                            builder,
                                            "range",
                                            [
                                                (
                                                    "value",
                                                    wrap(
                                                        builder,
                                                        builder.use("__assigned_value"),
                                                        module_binding(builder, "type_i64"),
                                                    ),
                                                ),
                                                ("bits", i32(builder, lower_use(builder, "bit_count"))),
                                            ],
                                        ),
                                    ),
                                    at_segment(
                                        True,
                                        lambda pointer: dynamic_call(
                                            builder,
                                            "inarybay_bits_set",
                                            pointer,
                                            usize(builder, lower_use(builder, "start_bit")),
                                            usize(builder, lower_use(builder, "bit_count")),
                                            builder.module_builder.as_(
                                                lower_use(builder, "most_significant_first"),
                                                module_binding(builder, "type_i1"),
                                            ),
                                            builder.use("__assigned_value"),
                                        ),
                                    ),
                                ),
                            ),
                        )
                        if write
                        else code_snippet(builder, builder.sequence())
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
                    ("codec", "codec"),
                    ("scope", "scope"),
                    ("port", "port"),
                    ("value", None),
                    ("write", "bool"),
                ],
            ),
            *prelude,
            *information,
            builder.let("mode", inarybay_call(builder, "assign_mode", builder.use("port"), builder.use("write"))),
            builder.if_only(
                builder.equal(builder.use("mode"), builder.int_of(0)),
                code_snippet(builder, builder.sequence()),
            ),
            builder.if_only(
                builder.equal(builder.use("mode"), builder.int_of(1)),
                builder.if_else(builder.use("write"), assign(True), assign(False)),
            ),
            # a derived producer that lost: its value must agree with the stored one
            builder.let("net_key_value", key(builder, builder.field(builder.use("net"), "uid"))),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.if_only(
                        builder.not_(
                            constant_call(
                                builder,
                                "generate_equal",
                                lower_use(builder, "codec"),
                                lower_use(builder, "net_key_value"),
                                constant_call(
                                    builder,
                                    "generate_value",
                                    lower_use(builder, "codec"),
                                    lower_key(builder, "scope"),
                                    lower_key(builder, "port"),
                                    lower_use(builder, "write"),
                                ),
                                value,
                            )
                        ),
                        throw(builder, "inconsistent"),
                    ),
                ),
            ),
        ),
    )
    constant_function_implementation(
        builder,
        top,
        "generate_equal",
        body(
            builder,
            *arguments(
                builder,
                "generate_equal",
                [("codec", "codec"), ("net", "net"), ("left", None), ("right", None)],
            ),
            builder.let(
                "ref",
                inarybay_call(
                    builder,
                    "port_type_ref",
                    builder.call_method(builder.field(builder.use("net"), "type"), "get", builder.int_of(0)),
                ),
            ),
            builder.match_of(
                builder.call_method_no_argument(builder.use("ref"), "view"),
                "__ref_view",
                fail_return(builder)(
                    builder.concatenate(
                        builder.string("inarybay_llvm: values of "),
                        builder.call(
                            builder.lower(builder.field(builder.use("themodel"), "ref_text")), builder.use("ref")
                        ),
                        builder.string(" can't be compared (net "),
                        inarybay_call(builder, "net_describe", builder.use("net")),
                        builder.string(")"),
                    ),
                ),
                *[
                    entry(
                        tag,
                        return_code(
                            builder,
                            snippet(
                                builder,
                                dynamic_call(
                                    builder,
                                    "inarybay_bytes_equal",
                                    builder.module_builder.field(
                                        graft(builder, builder.use("left")), module_binding(builder, "vec_data_key")
                                    ),
                                    builder.field(graft(builder, builder.use("left")), "len"),
                                    builder.module_builder.field(
                                        graft(builder, builder.use("right")), module_binding(builder, "vec_data_key")
                                    ),
                                    builder.field(graft(builder, builder.use("right")), "len"),
                                ),
                            ),
                        ),
                    )
                    for tag in ["bytes", "string"]
                ],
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
                    for tag in ["int", "bool", "float"]
                ],
            ),
        ),
    )


def tops(builder, top):
    """`generate_read_top((codec, scope, input))`: a top level scope's reader body: the input the bytes the borrowed
    byte slice `input` views (read in place), the scope read from its start, `{value, position}` its value and where it
    ended; `generate_write_top((codec, scope, written_value))`: its writer's body (a procedure's too): the value
    `written_value` (the root lent: a borrow, the caller's value untouched) the root's binding, the scope written into
    its buffer, which is the result (a new owned byte vec); `generate_procedure_read((codec,
    scope))` a procedure reader's body: the input its parameters `__data`, `__end` and `__position_start` (where it
    starts), its parameters bound by name (`root_name`)."""
    constant_function_implementation(
        builder,
        top,
        "generate_procedure_read",
        body(
            builder,
            *arguments(builder, "generate_procedure_read", [("codec", "codec"), ("scope", "scope")]),
            builder.let("type_result", builder.call_method(builder.use("codec"), "result", builder.use("scope"))),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.module_builder.labeled(
                        "__top_scope",
                        builder.sequence(
                            builder.let("__position", builder.use("__position_start")),
                            builder.let(
                                "__scope_value",
                                constant_call(
                                    builder,
                                    "generate_scope",
                                    lower_use(builder, "codec"),
                                    lower_key(builder, "scope"),
                                    builder.boolean(False),
                                ),
                            ),
                            builder.module_builder.return_to(
                                "__top_scope",
                                builder.module_builder.as_(
                                    builder.record(
                                        entry("value", builder.use("__scope_value")),
                                        entry("position", builder.use("__position")),
                                    ),
                                    lower_use(builder, "type_result"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    constant_function_implementation(
        builder,
        top,
        "generate_read_top",
        body(
            builder,
            *arguments(builder, "generate_read_top", [("codec", "codec"), ("scope", "scope"), ("input", None)]),
            builder.let("type_result", builder.call_method(builder.use("codec"), "result", builder.use("scope"))),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.module_builder.labeled(
                        "__top_scope",
                        builder.sequence(
                            # the slice's parts: its data pointer and length (the slice is a view: nothing is
                            # copied, and the values read copy what they keep)
                            builder.let("__input_bytes", graft(builder, builder.use("input"))),
                            builder.let("__data", builder.field(builder.use("__input_bytes"), "data")),
                            builder.let("__end", usize(builder, builder.field(builder.use("__input_bytes"), "len"))),
                            builder.let("__position", usize(builder, builder.number(0))),
                            builder.let("__root_base", builder.use("__position")),
                            builder.let(
                                "__scope_value",
                                constant_call(
                                    builder,
                                    "generate_scope",
                                    lower_use(builder, "codec"),
                                    lower_key(builder, "scope"),
                                    builder.boolean(False),
                                ),
                            ),
                            builder.module_builder.return_to(
                                "__top_scope",
                                builder.module_builder.as_(
                                    builder.record(
                                        entry("value", builder.use("__scope_value")),
                                        entry("position", builder.use("__position")),
                                    ),
                                    lower_use(builder, "type_result"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    constant_function_implementation(
        builder,
        top,
        "generate_write_top",
        body(
            builder,
            *arguments(
                builder,
                "generate_write_top",
                [("codec", "codec"), ("scope", "scope"), ("written_value", None)],
            ),
            builder.let(
                "root_key",
                root_key(
                    builder,
                    builder.field(
                        inarybay_call(builder, "net_of", inarybay_call(builder, "root_port", builder.use("scope"))),
                        "uid",
                    ),
                ),
            ),
            *bytes_lets(builder),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.module_builder.labeled(
                        "__write_top",
                        builder.sequence(
                            builder.module_builder.bind_key(
                                lower_use(builder, "root_key"), graft(builder, builder.use("written_value"))
                            ),
                            builder.let(
                                "__buffer",
                                constant_call(
                                    builder,
                                    "generate_scope",
                                    lower_use(builder, "codec"),
                                    lower_key(builder, "scope"),
                                    builder.boolean(True),
                                ),
                            ),
                            builder.module_builder.return_to(
                                "__write_top", taken(builder, builder.use("__buffer"), "bytes_type")
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def sugar(builder, top):
    """`read((codec, prefix, input))`: the top level scope `prefix` read from the byte slice `input` (slice_llvm.atz's
    slice of u8, a view: a byte vec's `slice()`, or `(ptr, len) as of` over any bytes) from its start: the result
    `{value, position}` (it throws the codec's error); `write((codec, prefix, written_value))`: the value
    `written_value` (taken) written: a new owned byte vec."""
    constant_function_implementation(
        builder,
        top,
        "read",
        body(
            builder,
            *arguments(builder, "inarybay_llvm.read", [("codec", "codec"), ("prefix", "string"), ("input", None)]),
            builder.let("function", builder.call_method(builder.use("codec"), "reader", builder.use("prefix"))),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.call(
                        lower_use(builder, "function"),
                        builder.module_builder.as_(
                            graft(builder, builder.use("input")), module_binding(builder, "type_input")
                        ),
                    ),
                ),
            ),
        ),
    )
    constant_function_implementation(
        builder,
        top,
        "write",
        body(
            builder,
            *arguments(
                builder,
                "inarybay_llvm.write",
                [("codec", "codec"), ("prefix", "string"), ("written_value", None)],
            ),
            builder.let("function", builder.call_method(builder.use("codec"), "writer", builder.use("prefix"))),
            builder.let(
                "value_type_written", builder.call_method(builder.use("codec"), "write_value", builder.use("prefix"))
            ),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.call(
                        lower_use(builder, "function"),
                        builder.module_builder.as_(
                            graft(builder, builder.use("written_value")), lower_use(builder, "value_type_written")
                        ),
                    ),
                ),
            ),
        ),
    )
