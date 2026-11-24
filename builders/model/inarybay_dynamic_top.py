"""inarybay-dynamic.atz, part five: the generated functions (top level scopes' readers and writers, procedures'),
`build` and the `read`/`write` constant functions. See inarybay_dynamic.py."""

from ..source_builder import entry
from ..target_builder import body, code_none, code_type, code_value_of, errors_type, graft, loc, object_type
from .inarybay_dynamic_code import _new_writer, _offset
from .inarybay_dynamic_codec import cell_set, codec_spec
from .gen import constant_function_implementation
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
    return_code,
    sequence_codes,
    up,
)


def _root_lets(builder, library):
    """Host lets: the scope's root port `root_port`, its slot key `root_key` and value type `root_type` (a root held
    in a serial range has no variable: a schema error, as in the crate)."""
    return [
        builder.let("root_port", inarybay_call(builder, "root_port", builder.use("scope"))),
        builder.let("root_net", inarybay_call(builder, "net_of", builder.use("root_port"))),
        builder.match_of(
            builder.field(builder.use("root_net"), "store"),
            "__root_store",
            library.panic(
                builder.string("the root of "),
                builder.field(builder.use("scope"), "id"),
                builder.string(" is connected to a serial range directly and has no variable"),
            ),
            entry("var", builder.sequence()),
        ),
        builder.let(
            "root_key", library.call("slot_key", builder.string("net"), builder.field(builder.use("root_net"), "uid"))
        ),
        builder.let("root_type", library.call("net_type", builder.use("codec"), builder.use("root_net"))),
        builder.let(
            "initial_state",
            snippet(
                builder,
                constant_call(builder, "generate_init", lower_use(builder, "codec"), lower_key(builder, "scope")),
            ),
        ),
    ]


def tops(builder, library, top):
    def set_root(state, value):
        return cell_set(builder, state, lower_use(builder, "root_key"), value)

    state = builder.use("__state")
    constant_function_implementation(
        builder,
        top,
        "generate_read_top",
        body(
            builder,
            *arguments(
                builder,
                "generate_read_top",
                [("codec", codec_spec(builder)), ("scope", "scope"), ("reader_code", None)],
            ),
            *_root_lets(builder, library),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.module_builder.labeled(
                        "__top",
                        builder.sequence(
                            builder.let("__state", graft(builder, builder.use("initial_state"))),
                            constant_call(
                                builder,
                                "generate_scope",
                                lower_use(builder, "codec"),
                                lower_key(builder, "scope"),
                                graft(builder, builder.use("reader_code")),
                                state,
                                builder.boolean(False),
                            ),
                            builder.module_builder.return_to(
                                "__top",
                                constant_call(
                                    builder,
                                    "generate_value",
                                    lower_use(builder, "codec"),
                                    lower_key(builder, "scope"),
                                    lower_key(builder, "root_port"),
                                    state,
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    # the message is written into a buffer of its own (regions positioned in it are placed after the rest), then
    # to the writer
    constant_function_implementation(
        builder,
        top,
        "generate_write_top",
        body(
            builder,
            *arguments(
                builder,
                "generate_write_top",
                [("codec", codec_spec(builder)), ("scope", "scope"), ("writer_code", None), ("value_code", None)],
            ),
            *_root_lets(builder, library),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.sequence(
                        builder.let("__state", graft(builder, builder.use("initial_state"))),
                        set_root(state, graft(builder, builder.use("value_code"))),
                        builder.let("__nested_writer", _new_writer(builder, library)),
                        constant_call(
                            builder,
                            "generate_scope",
                            lower_use(builder, "codec"),
                            lower_key(builder, "scope"),
                            builder.use("__nested_writer"),
                            state,
                            builder.boolean(True),
                        ),
                        builder.call_method(
                            graft(builder, builder.use("writer_code")),
                            "write",
                            builder.call_method_no_argument(builder.use("__nested_writer"), "bytes"),
                        ),
                    ),
                ),
            ),
        ),
    )
    # generate_parameters((codec, scope, state, argument_code)): the procedure's parameters taken from its argument
    # record
    argument_record = graft(builder, builder.use("argument_code"))
    constant_function_implementation(
        builder,
        top,
        "generate_parameters",
        body(
            builder,
            *arguments(
                builder,
                "generate_parameters",
                [("codec", codec_spec(builder)), ("scope", "scope"), ("state", None), ("argument_code", None)],
            ),
            builder.let("codes", library.new_list(code_type(builder))),
            builder.foreach(
                builder.field(builder.use("scope"), "parameters"),
                "parameter",
                builder.sequence(
                    builder.let(
                        "parameter_net",
                        inarybay_call(builder, "net_of", builder.field(builder.use("parameter"), "port")),
                    ),
                    builder.let(
                        "parameter_key",
                        library.call(
                            "slot_key", builder.string("net"), builder.field(builder.use("parameter_net"), "uid")
                        ),
                    ),
                    builder.let(
                        "parameter_type", library.call("net_type", builder.use("codec"), builder.use("parameter_net"))
                    ),
                    builder.let("parameter_name", key(builder, builder.field(builder.use("parameter"), "name"))),
                    push_code(
                        builder,
                        "codes",
                        snippet(
                            builder,
                            cell_set(
                                builder,
                                graft(builder, builder.use("state")),
                                lower_use(builder, "parameter_key"),
                                builder.module_builder.field(argument_record, lower_use(builder, "parameter_name")),
                            ),
                        ),
                    ),
                ),
            ),
            return_code(builder, sequence_codes(builder, builder.use("codes"))),
        ),
    )
    constant_function_implementation(
        builder,
        top,
        "generate_procedure_read",
        body(
            builder,
            *arguments(
                builder,
                "generate_procedure_read",
                [("codec", codec_spec(builder)), ("scope", "scope"), ("argument_code", None)],
            ),
            *_root_lets(builder, library),
            builder.let(
                "return_type", library.call("procedure_return_type", builder.use("codec"), builder.use("scope"))
            ),
            # the argument record is cast to its type to be bound (an argument record is not a value)
            builder.let(
                "arguments_type",
                library.call("procedure_arguments_type", builder.use("codec"), builder.use("scope"), library.true()),
            ),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.module_builder.labeled(
                        "__top",
                        builder.sequence(
                            builder.let(
                                "__arguments",
                                builder.module_builder.as_(argument_record, lower_use(builder, "arguments_type")),
                            ),
                            builder.let("__state", graft(builder, builder.use("initial_state"))),
                            builder.module_builder.set(
                                _offset(builder, state),
                                builder.module_builder.field(builder.use("__arguments"), builder.string("offset")),
                            ),
                            builder.module_builder.set(
                                builder.module_builder.field(state, builder.string("start")),
                                builder.module_builder.field(builder.use("__arguments"), builder.string("offset")),
                            ),
                            constant_call(
                                builder,
                                "generate_parameters",
                                lower_use(builder, "codec"),
                                lower_key(builder, "scope"),
                                state,
                                builder.use("__arguments"),
                            ),
                            constant_call(
                                builder,
                                "generate_scope",
                                lower_use(builder, "codec"),
                                lower_key(builder, "scope"),
                                builder.module_builder.field(builder.use("__arguments"), builder.string("reader")),
                                state,
                                builder.boolean(False),
                            ),
                            builder.module_builder.return_to(
                                "__top",
                                builder.module_builder.as_(
                                    builder.record(
                                        entry(
                                            "value",
                                            constant_call(
                                                builder,
                                                "generate_value",
                                                lower_use(builder, "codec"),
                                                lower_key(builder, "scope"),
                                                lower_key(builder, "root_port"),
                                                state,
                                            ),
                                        ),
                                        entry("offset", _offset(builder, state)),
                                    ),
                                    lower_use(builder, "return_type"),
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
        "generate_procedure_write",
        body(
            builder,
            *arguments(
                builder,
                "generate_procedure_write",
                [("codec", codec_spec(builder)), ("scope", "scope"), ("argument_code", None)],
            ),
            *_root_lets(builder, library),
            builder.let(
                "arguments_type",
                library.call("procedure_arguments_type", builder.use("codec"), builder.use("scope"), library.false()),
            ),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.sequence(
                        builder.let(
                            "__arguments",
                            builder.module_builder.as_(argument_record, lower_use(builder, "arguments_type")),
                        ),
                        builder.let("__state", graft(builder, builder.use("initial_state"))),
                        constant_call(
                            builder,
                            "generate_parameters",
                            lower_use(builder, "codec"),
                            lower_key(builder, "scope"),
                            state,
                            builder.use("__arguments"),
                        ),
                        set_root(
                            state, builder.module_builder.field(builder.use("__arguments"), builder.string("value"))
                        ),
                        constant_call(
                            builder,
                            "generate_scope",
                            lower_use(builder, "codec"),
                            lower_key(builder, "scope"),
                            builder.module_builder.field(builder.use("__arguments"), builder.string("writer")),
                            state,
                            builder.boolean(True),
                        ),
                    ),
                ),
            ),
        ),
    )


def build(builder, library, top):
    """`collect((codec, scope, order))`: the scope and those nested in it registered (scopes, nodes, ports, nets) in
    `order`, parents first; `procedure_return_type((codec, procedure))` a procedure reader's result type {value,
    offset}; `build({schema, graph})` the codec."""

    def inarybay_type(type_name):
        return inarybay_field(builder, "types", type_name)

    constkey_type = builder.module_builder.types_constkey()

    def put(map_, key_, value):
        return builder.call_method(map_, "put", builder.tuple(key(builder, key_), value))

    codec = library.argument_element(0)
    library.define_function(
        top,
        "collect",
        builder.tuple(object_type(builder, "codec"), inarybay_type("scope"), builder.list_type(inarybay_type("scope"))),
        None,
        builder.sequence(
            put(
                builder.call_method_no_argument(codec, "scopes"),
                builder.field(library.argument_element(1), "uid"),
                library.argument_element(1),
            ),
            builder.push(library.argument_element(2), library.argument_element(1)),
            builder.foreach(
                builder.field(library.argument_element(1), "nodes"),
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
                        library.call("collect", codec, builder.use("__nested_scope"), library.argument_element(2)),
                    ),
                ),
            ),
        ),
    )
    library.define_function(
        top,
        "procedure_return_type",
        builder.tuple(object_type(builder, "codec"), inarybay_type("scope")),
        builder.module_builder.eval_type(),
        builder.sequence(
            builder.let("__field_types", builder.map_new(constkey_type, builder.module_builder.eval_type())),
            builder.call_method(
                builder.use("__field_types"),
                "put",
                builder.tuple(
                    key(builder, builder.string("value")),
                    library.call(
                        "net_type",
                        codec,
                        inarybay_call(
                            builder, "net_of", inarybay_call(builder, "root_port", library.argument_element(1))
                        ),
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
            builder.return_(
                builder.call(builder.module_builder.builtin("types", "record"), builder.use("__field_types"))
            ),
        ),
    )
    typeof = builder.lower(builder.field(builder.use("themodel_dynamic"), "typeof"))
    value_map = builder.call_method(
        builder.map_type(constkey_type, builder.module_builder.eval_value()), "new", builder.record()
    )
    slot_type = builder.lower(builder.field(builder.use("slot_record"), "type"))
    error_type = builder.lower(builder.field(builder.use("error_record"), "type"))

    def generated_body(name, *extra):
        return builder.stage(
            builder.call(
                builder.lower(builder.lower(builder.field(builder.use(name + "_definition"), "func"))),
                builder.tuple(builder.lower(builder.use("built_codec")), lower_key(builder, "schema_scope"), *extra),
            )
        )

    def slot(key_, type_):
        return builder.module_builder.as_(builder.record(entry("key", key_), entry("type", type_)), slot_type)

    def slots_of(scope):
        return builder.call_method(
            builder.call_method_no_argument(builder.use("built_codec"), "slots"),
            "get",
            key(builder, builder.field(scope, "uid")),
        )

    def all_tops(body_):
        return builder.sequence(
            builder.foreach(builder.field(library.argument("schema"), "tops"), "schema_scope", body_),
            builder.foreach(builder.field(library.argument("schema"), "procedures"), "schema_scope", body_),
        )

    def is_custom(node):
        return builder.match_of(
            builder.field(node, "kind"),
            "__node_kind",
            library.false(),
            entry("custom", library.true()),
            entry("serial_custom", library.true()),
            entry("computed", library.true()),
        )

    def implementation(argument_type, return_type, body_):
        return builder.record(
            entry("arg", argument_type),
            entry("ret", return_type),
            entry("impl_body", body_),
            entry("exception_type", builder.module_builder.option_some_type(error_type)),
            entry("description", builder.option_none(library.string_type())),
        )

    library.define_function(
        top,
        "build",
        builder.record(
            entry("schema", inarybay_type("schema")),
            entry("graph", builder.field(builder.use("themodel_dynamic"), "graph", "type")),
        ),
        object_type(builder, "codec"),
        builder.sequence(
            inarybay_call(builder, "validate_schema", library.argument("schema")),
            builder.let("probe_definitions", builder.define()),
            builder.let(
                "probe_function_type",
                builder.call(
                    typeof,
                    builder.call_method(builder.use("probe_definitions"), "func", builder.string("inarybay probe")),
                ),
            ),
            builder.let("codec_definitions", builder.define()),
            builder.let(
                "built_codec",
                builder.call(
                    builder.lower(builder.field(builder.use("codec"), "new")),
                    builder.record(
                        entry("schema", library.argument("schema")),
                        entry("graph", library.argument("graph")),
                        entry(
                            "states",
                            builder.call_method(
                                builder.map_type(constkey_type, builder.module_builder.eval_type()),
                                "new",
                                builder.record(),
                            ),
                        ),
                        entry(
                            "slots",
                            builder.call_method(
                                builder.map_type(constkey_type, builder.list_type(slot_type)), "new", builder.record()
                            ),
                        ),
                        entry(
                            "nets",
                            builder.call_method(
                                builder.map_type(constkey_type, builder.lower(inarybay_type("net"))),
                                "new",
                                builder.record(),
                            ),
                        ),
                        entry(
                            "scopes",
                            builder.call_method(
                                builder.map_type(constkey_type, builder.lower(inarybay_type("scope"))),
                                "new",
                                builder.record(),
                            ),
                        ),
                        entry(
                            "nodes",
                            builder.call_method(
                                builder.map_type(constkey_type, builder.lower(inarybay_type("node"))),
                                "new",
                                builder.record(),
                            ),
                        ),
                        entry(
                            "ports",
                            builder.call_method(
                                builder.map_type(constkey_type, builder.lower(inarybay_type("port"))),
                                "new",
                                builder.record(),
                            ),
                        ),
                        entry("readers", value_map),
                        entry("writers", value_map),
                        entry("procedure_reads", value_map),
                        entry("procedure_writes", value_map),
                    ),
                ),
            ),
            builder.let("order", builder.list_new(builder.lower(inarybay_type("scope")))),
            all_tops(
                library.call("collect", builder.use("built_codec"), builder.use("schema_scope"), builder.use("order"))
            ),
            # the slots: each net held in a variable by the scope owning it, each serial node's segment, each
            # custom-like node's write result when it has several inputs
            builder.foreach(
                builder.use("order"),
                "schema_scope",
                put(
                    builder.call_method_no_argument(builder.use("built_codec"), "slots"),
                    builder.field(builder.use("schema_scope"), "uid"),
                    builder.list_new(slot_type),
                ),
            ),
            all_tops(
                builder.foreach(
                    inarybay_call(builder, "all_nets", builder.use("schema_scope")),
                    "net",
                    builder.match_of(
                        builder.field(builder.use("net"), "store"),
                        "__store",
                        builder.sequence(),
                        entry(
                            "var",
                            builder.if_only(
                                library.nonempty(builder.field(builder.use("net"), "type")),
                                builder.push(
                                    slots_of(inarybay_call(builder, "owner", builder.use("net"))),
                                    slot(
                                        library.call(
                                            "slot_key", builder.string("net"), builder.field(builder.use("net"), "uid")
                                        ),
                                        library.call("net_type", builder.use("built_codec"), builder.use("net")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                builder.use("order"),
                "schema_scope",
                builder.sequence(
                    builder.foreach(
                        builder.field(builder.use("schema_scope"), "serial_nodes"),
                        "scope_node",
                        builder.push(
                            slots_of(builder.use("schema_scope")),
                            slot(
                                library.call(
                                    "slot_key",
                                    builder.string("segment"),
                                    builder.field(builder.use("scope_node"), "uid"),
                                ),
                                builder.module_builder.as_(library.ubytes_type(), builder.module_builder.eval_type()),
                            ),
                        ),
                    ),
                    builder.foreach(
                        builder.field(builder.use("schema_scope"), "nodes"),
                        "scope_node",
                        builder.if_only(
                            library.and_(
                                is_custom(builder.use("scope_node")),
                                builder.module_builder.operator_gt(
                                    library.length(inarybay_call(builder, "inputs_of", builder.use("scope_node"))),
                                    builder.int_of(1),
                                ),
                            ),
                            builder.sequence(
                                builder.let(
                                    "result_fields", builder.map_new(constkey_type, builder.module_builder.eval_type())
                                ),
                                builder.let("input_index", builder.record(entry("value", builder.int_of(0)))),
                                builder.foreach(
                                    inarybay_call(builder, "inputs_of", builder.use("scope_node")),
                                    "input_port",
                                    builder.sequence(
                                        builder.call_method(
                                            builder.use("result_fields"),
                                            "put",
                                            builder.tuple(
                                                builder.call(
                                                    builder.eval_builtin("constkey_int"),
                                                    builder.call_method(
                                                        builder.field(builder.use("input_index"), "value"),
                                                        "wrap",
                                                        library.long_type(),
                                                    ),
                                                ),
                                                library.call(
                                                    "net_type",
                                                    builder.use("built_codec"),
                                                    inarybay_call(builder, "net_of", builder.use("input_port")),
                                                ),
                                            ),
                                        ),
                                        builder.increment(builder.field(builder.use("input_index"), "value")),
                                    ),
                                ),
                                builder.push(
                                    slots_of(builder.use("schema_scope")),
                                    slot(
                                        library.call(
                                            "slot_key",
                                            builder.string("result"),
                                            builder.field(builder.use("scope_node"), "uid"),
                                        ),
                                        builder.call(
                                            builder.module_builder.builtin("types", "record"),
                                            builder.use("result_fields"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            # the state records, parents first
            builder.foreach(
                builder.use("order"),
                "schema_scope",
                builder.sequence(
                    builder.let("state_fields", builder.map_new(constkey_type, builder.module_builder.eval_type())),
                    builder.call_method(
                        builder.use("state_fields"),
                        "put",
                        builder.tuple(
                            key(builder, builder.string("offset")),
                            builder.module_builder.as_(library.int_type(), builder.module_builder.eval_type()),
                        ),
                    ),
                    builder.call_method(
                        builder.use("state_fields"),
                        "put",
                        builder.tuple(
                            key(builder, builder.string("start")),
                            builder.module_builder.as_(library.int_type(), builder.module_builder.eval_type()),
                        ),
                    ),
                    builder.foreach(
                        builder.field(builder.use("schema_scope"), "parent"),
                        "__parent",
                        builder.call_method(
                            builder.use("state_fields"),
                            "put",
                            builder.tuple(
                                key(builder, builder.string("parent")),
                                builder.module_builder.as_(
                                    builder.list_type(
                                        builder.call_method(
                                            builder.use("built_codec"),
                                            "state",
                                            builder.field(builder.use("__parent"), "scope"),
                                        )
                                    ),
                                    builder.module_builder.eval_type(),
                                ),
                            ),
                        ),
                    ),
                    builder.if_only(
                        library.and_(
                            inarybay_call(builder, "is_stream_root", builder.use("schema_scope")),
                            inarybay_call(builder, "needs_seek", builder.use("schema_scope")),
                        ),
                        builder.call_method(
                            builder.use("state_fields"),
                            "put",
                            builder.tuple(
                                key(builder, builder.string("fixups")),
                                builder.module_builder.as_(
                                    builder.list_type(
                                        builder.lower(builder.field(builder.use("fixup_record"), "type"))
                                    ),
                                    builder.module_builder.eval_type(),
                                ),
                            ),
                        ),
                    ),
                    builder.foreach(
                        slots_of(builder.use("schema_scope")),
                        "scope_slot",
                        builder.call_method(
                            builder.use("state_fields"),
                            "put",
                            builder.tuple(
                                builder.field(builder.use("scope_slot"), "key"),
                                builder.module_builder.as_(
                                    builder.list_type(builder.field(builder.use("scope_slot"), "type")),
                                    builder.module_builder.eval_type(),
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "state_record",
                        builder.call_method(
                            builder.use("codec_definitions"),
                            "record",
                            builder.concatenate(
                                builder.field(builder.use("schema_scope"), "id"), builder.string(" state")
                            ),
                        ),
                    ),
                    builder.call_method(
                        builder.use("state_record"),
                        "impl",
                        builder.call(builder.module_builder.builtin("types", "record"), builder.use("state_fields")),
                    ),
                    put(
                        builder.call_method_no_argument(builder.use("built_codec"), "states"),
                        builder.field(builder.use("schema_scope"), "uid"),
                        builder.field(builder.use("state_record"), "type"),
                    ),
                ),
            ),
            # the functions, every one declared before any body (procedures call each other and themselves)
            builder.let("function_declarations", builder.list_new(builder.use("probe_function_type"))),
            builder.let("function_scopes", builder.list_new(builder.lower(inarybay_type("scope")))),
            builder.let("function_kinds", builder.list_new(library.int_type())),
            builder.foreach(
                builder.field(library.argument("schema"), "tops"),
                "schema_scope",
                builder.sequence(
                    builder.let(
                        "configuration",
                        library.unwrap(
                            builder.field(builder.use("schema_scope"), "configuration"),
                            builder.string("a top level scope without a configuration"),
                        ),
                    ),
                    builder.if_only(
                        builder.field(builder.use("configuration"), "read"),
                        builder.sequence(
                            builder.let(
                                "function_declaration",
                                builder.call_method(
                                    builder.use("codec_definitions"),
                                    "func",
                                    builder.concatenate(
                                        builder.string("read_"), builder.field(builder.use("configuration"), "prefix")
                                    ),
                                ),
                            ),
                            put(
                                builder.call_method_no_argument(builder.use("built_codec"), "readers"),
                                builder.field(builder.use("configuration"), "prefix"),
                                builder.field(builder.use("function_declaration"), "func"),
                            ),
                            builder.push(builder.use("function_declarations"), builder.use("function_declaration")),
                            builder.push(builder.use("function_scopes"), builder.use("schema_scope")),
                            builder.push(builder.use("function_kinds"), builder.int_of(0)),
                        ),
                    ),
                    builder.if_only(
                        builder.field(builder.use("configuration"), "write"),
                        builder.sequence(
                            builder.let(
                                "function_declaration",
                                builder.call_method(
                                    builder.use("codec_definitions"),
                                    "func",
                                    builder.concatenate(
                                        builder.string("write_"), builder.field(builder.use("configuration"), "prefix")
                                    ),
                                ),
                            ),
                            put(
                                builder.call_method_no_argument(builder.use("built_codec"), "writers"),
                                builder.field(builder.use("configuration"), "prefix"),
                                builder.field(builder.use("function_declaration"), "func"),
                            ),
                            builder.push(builder.use("function_declarations"), builder.use("function_declaration")),
                            builder.push(builder.use("function_scopes"), builder.use("schema_scope")),
                            builder.push(builder.use("function_kinds"), builder.int_of(1)),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                builder.field(library.argument("schema"), "procedures"),
                "schema_scope",
                builder.sequence(
                    builder.let(
                        "function_declaration",
                        builder.call_method(
                            builder.use("codec_definitions"),
                            "func",
                            builder.concatenate(
                                builder.string("procedure_read_"), builder.field(builder.use("schema_scope"), "id")
                            ),
                        ),
                    ),
                    put(
                        builder.call_method_no_argument(builder.use("built_codec"), "procedure_reads"),
                        builder.field(builder.use("schema_scope"), "uid"),
                        builder.field(builder.use("function_declaration"), "func"),
                    ),
                    builder.push(builder.use("function_declarations"), builder.use("function_declaration")),
                    builder.push(builder.use("function_scopes"), builder.use("schema_scope")),
                    builder.push(builder.use("function_kinds"), builder.int_of(2)),
                    builder.let(
                        "write_function_declaration",
                        builder.call_method(
                            builder.use("codec_definitions"),
                            "func",
                            builder.concatenate(
                                builder.string("procedure_write_"), builder.field(builder.use("schema_scope"), "id")
                            ),
                        ),
                    ),
                    put(
                        builder.call_method_no_argument(builder.use("built_codec"), "procedure_writes"),
                        builder.field(builder.use("schema_scope"), "uid"),
                        builder.field(builder.use("write_function_declaration"), "func"),
                    ),
                    builder.push(builder.use("function_declarations"), builder.use("write_function_declaration")),
                    builder.push(builder.use("function_scopes"), builder.use("schema_scope")),
                    builder.push(builder.use("function_kinds"), builder.int_of(3)),
                ),
            ),
            library.for_range(
                "__function_loop",
                "i",
                library.length(builder.use("function_declarations")),
                builder.let(
                    "function_declaration", library.get(builder.use("function_declarations"), builder.use("i"))
                ),
                builder.let("schema_scope", library.get(builder.use("function_scopes"), builder.use("i"))),
                builder.let("function_kind", library.get(builder.use("function_kinds"), builder.use("i"))),
                builder.let(
                    "root_type",
                    library.call(
                        "net_type",
                        builder.use("built_codec"),
                        inarybay_call(
                            builder, "net_of", inarybay_call(builder, "root_port", builder.use("schema_scope"))
                        ),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.use("function_kind"), builder.int_of(0)),
                    builder.call_method(
                        builder.use("function_declaration"),
                        "impl",
                        implementation(
                            builder.lower(object_type(builder, "reader")),
                            builder.option_type_lowered_some(builder.use("root_type")),
                            generated_body("generate_read_top", builder.use("arg")),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.use("function_kind"), builder.int_of(1)),
                    builder.call_method(
                        builder.use("function_declaration"),
                        "impl",
                        implementation(
                            builder.tuple(builder.lower(object_type(builder, "writer")), builder.use("root_type")),
                            builder.option_type_lowered_none(),
                            generated_body(
                                "generate_write_top",
                                builder.module_builder.field(builder.use("arg"), builder.number(0)),
                                builder.module_builder.field(builder.use("arg"), builder.number(1)),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.use("function_kind"), builder.int_of(2)),
                    builder.call_method(
                        builder.use("function_declaration"),
                        "impl",
                        implementation(
                            library.call(
                                "procedure_arguments_type",
                                builder.use("built_codec"),
                                builder.use("schema_scope"),
                                library.true(),
                            ),
                            builder.option_type_lowered_some(
                                library.call(
                                    "procedure_return_type", builder.use("built_codec"), builder.use("schema_scope")
                                )
                            ),
                            generated_body("generate_procedure_read", builder.use("arg")),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.use("function_kind"), builder.int_of(3)),
                    builder.call_method(
                        builder.use("function_declaration"),
                        "impl",
                        implementation(
                            library.call(
                                "procedure_arguments_type",
                                builder.use("built_codec"),
                                builder.use("schema_scope"),
                                library.false(),
                            ),
                            builder.option_type_lowered_none(),
                            generated_body("generate_procedure_write", builder.use("arg")),
                        ),
                    ),
                ),
            ),
            builder.finish(builder.use("codec_definitions")),
            builder.return_(builder.use("built_codec")),
        ),
        # a definition function: module code calls it, and its set's errors are thrown there
        exception=errors_type(builder),
    )


def read_write(builder, library, top):
    """`read((codec, prefix, bytes))` -> the value and `write((codec, prefix, value))` -> the bytes."""
    constant_function_implementation(
        builder,
        top,
        "read",
        body(
            builder,
            *arguments(
                builder,
                "inarybay_dynamic.read",
                [("codec", codec_spec(builder)), ("prefix", "string"), ("bytes", None)],
            ),
            builder.let(
                "reader_function",
                code_value_of(
                    builder,
                    code_none(builder, loc(builder)),
                    builder.call_method(builder.use("codec"), "reader", builder.use("prefix")),
                ),
            ),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.call(
                        graft(builder, builder.use("reader_function")),
                        builder.call(
                            up(builder, builder.field(builder.use("reader"), "new")),
                            builder.record(
                                entry("bytes", graft(builder, builder.use("bytes"))),
                                entry("position", builder.int_of(0)),
                                entry("end_tail", builder.int_of(0)),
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
        "write",
        body(
            builder,
            *arguments(
                builder,
                "inarybay_dynamic.write",
                [("codec", codec_spec(builder)), ("prefix", "string"), ("value_code", None)],
            ),
            builder.let(
                "writer_function",
                code_value_of(
                    builder,
                    code_none(builder, loc(builder)),
                    builder.call_method(builder.use("codec"), "writer", builder.use("prefix")),
                ),
            ),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.module_builder.labeled(
                        "__write",
                        builder.sequence(
                            builder.let("__writer", _new_writer(builder, library)),
                            builder.call(
                                graft(builder, builder.use("writer_function")),
                                builder.tuple(builder.use("__writer"), graft(builder, builder.use("value_code"))),
                            ),
                            builder.module_builder.return_to(
                                "__write", builder.call_method_no_argument(builder.use("__writer"), "bytes")
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
