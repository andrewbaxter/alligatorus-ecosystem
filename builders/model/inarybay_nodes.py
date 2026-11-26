"""inarybay.atz, part two: the schema-building functions (the crate's `Schema`, `Scope`, `Serial`, `Range` and node
constructors). See inarybay.py for the module's description."""

from ..source_builder import entry
from .inarybay_graph import ROLE_NONE, ROLE_READER, ROLE_WRITER, constraint, kind, port_type_value, ref_of, store

EXPORTED = [
    "schema",
    "scope",
    "procedure",
    "param",
    "fixed_range",
    "range_port",
    "range_msb_first",
    "range_sub",
    "range_sub_at",
    "align",
    "dynamic_bytes",
    "delimited_bytes",
    "remaining_bytes",
    "varint",
    "dynamic_array",
    "fixed_array",
    "remaining_array",
    "array_until",
    "captured",
    "at",
    "at_end",
    "scan_back",
    "enum_",
    "variant",
    "variant_unit",
    "default",
    "option",
    "sized",
    "call",
    "call_param",
    "serial_custom",
    "custom",
    "derive",
    "check",
    "computed",
    "input",
    "input_typed",
    "context",
    "assert_eq",
    "int",
    "bool",
    "float",
    "string_utf8",
    "const_",
    "object",
    "field",
    "root",
    "connect",
    "tag_int",
    "tag_bool",
    "tag_string",
    "tag_bytes",
]

FUNCTIONS = EXPORTED[:] + ["sub_port", "add_element", "make_range", "element_scope", "check_variant"]
FUNCTIONS.remove("connect")


def _new_node(builder, library, scope, id_, serial, kind_expr, internal=False):
    return library.call(
        "new_node",
        builder.record(
            entry("scope", scope),
            entry("id", id_),
            entry("serial", library.true() if serial else library.false()),
            entry("kind", kind_expr),
            entry("internal", library.true() if internal else library.false()),
        ),
    )


def _new_port(
    builder, library, node, name, input_, constraint_expr, type_=None, store_expr=None, role=ROLE_NONE, derived=False
):
    return library.call(
        "new_port",
        builder.record(
            entry("node", node),
            entry("name", builder.string(name) if isinstance(name, str) else name),
            entry("input", library.true() if input_ else library.false()),
            entry("constraint", constraint_expr),
            entry(
                "type",
                (
                    library.new_list(library.body_union_type("port_type"))
                    if type_ is None
                    else library.new_list(library.body_union_type("port_type"), type_)
                ),
            ),
            entry("store", store(builder, library, "var") if store_expr is None else store_expr),
            entry("role", builder.int_of(role)),
            entry("derived", library.true() if derived else library.false()),
        ),
    )


def _any_constraint(builder, library):
    return constraint(builder, library, "any")


def _data_type(builder, library, ref):
    return port_type_value(builder, library, "data", entry("ref", ref))


def functions(builder, library, top):
    scope_type = library.record_type("scope")
    node_type = library.record_type("node")
    port_type = library.record_type("port")
    ref_type = builder.field(builder.use("themodel"), "ref", "type")
    handle_type = builder.field(builder.use("themodel"), "handle", "type")
    argument = library.argument

    def record_type(*fields):
        return builder.record(*fields)

    scope_id_type = record_type(entry("scope", scope_type), entry("id", library.string_type()))

    def return_record(*fields):
        return builder.return_(builder.record(*fields))

    # --- schema, scopes, procedures ---
    library.define_function(
        top,
        "schema",
        builder.tuple(),
        library.record_type("schema"),
        builder.sequence(
            builder.return_(
                library.make(
                    "schema",
                    entry("uid", library.fresh_unique()),
                    entry("sequence", library.new_list(library.int_type(), builder.int_of(0))),
                    entry("tops", library.new_list(library.body_record_type("scope"))),
                    entry("procedures", library.new_list(library.body_record_type("scope"))),
                )
            )
        ),
    )
    library.define_function(
        top,
        "scope",
        record_type(
            entry("schema", library.record_type("schema")),
            entry("id", library.string_type()),
            entry("prefix", library.string_type()),
            entry("read", library.bool_type()),
            entry("write", library.bool_type()),
        ),
        scope_type,
        builder.sequence(
            builder.foreach(
                argument("schema", "tops"),
                "__existing",
                builder.match_of(
                    builder.field(builder.use("__existing"), "configuration"),
                    "__configuration",
                    None,
                    entry(
                        "some",
                        builder.if_only(
                            builder.equal(builder.field(builder.use("__configuration"), "prefix"), argument("prefix")),
                            library.panic(
                                builder.string("the prefix for top level scope "),
                                argument("id"),
                                builder.string(" is not unique"),
                            ),
                        ),
                    ),
                    entry("none", builder.sequence()),
                ),
            ),
            builder.let(
                "__scope",
                library.call(
                    "new_scope",
                    argument("schema"),
                    argument("id"),
                    library.some(
                        library.body_record_type("configuration"),
                        library.make(
                            "configuration",
                            entry("prefix", argument("prefix")),
                            entry("read", argument("read")),
                            entry("write", argument("write")),
                        ),
                    ),
                    argument("schema", "sequence"),
                ),
            ),
            builder.push(argument("schema", "tops"), builder.use("__scope")),
            builder.return_(builder.use("__scope")),
        ),
    )
    library.define_function(
        top,
        "procedure",
        record_type(entry("schema", library.record_type("schema")), entry("id", library.string_type())),
        scope_type,
        builder.sequence(
            builder.foreach(
                argument("schema", "procedures"),
                "__existing",
                builder.if_only(
                    builder.equal(builder.field(builder.use("__existing"), "id"), argument("id")),
                    library.panic(builder.string("procedure id "), argument("id"), builder.string(" is not unique")),
                ),
            ),
            builder.let(
                "__scope",
                library.call(
                    "new_scope",
                    argument("schema"),
                    argument("id"),
                    library.none(library.body_record_type("configuration")),
                    argument("schema", "sequence"),
                ),
            ),
            builder.module_builder.set(builder.field(builder.use("__scope"), "procedure"), library.true()),
            builder.push(argument("schema", "procedures"), builder.use("__scope")),
            builder.return_(builder.use("__scope")),
        ),
    )
    library.define_function(
        top,
        "param",
        record_type(entry("scope", scope_type), entry("name", library.string_type()), entry("type", ref_type)),
        port_type,
        builder.sequence(
            builder.if_only(
                builder.not_(argument("scope", "procedure")),
                library.panic(
                    builder.string("parameters can only be declared on procedures, but "),
                    argument("scope", "id"),
                    builder.string(" isn't one"),
                ),
            ),
            builder.foreach(
                argument("scope", "parameters"),
                "__parameter",
                builder.if_only(
                    builder.equal(builder.field(builder.use("__parameter"), "name"), argument("name")),
                    library.panic(
                        builder.string("procedure "),
                        argument("scope", "id"),
                        builder.string(" already has a parameter named "),
                        argument("name"),
                    ),
                ),
            ),
            builder.let(
                "__node",
                _new_node(
                    builder,
                    library,
                    argument("scope"),
                    builder.concatenate(builder.string("param__"), argument("name")),
                    False,
                    kind(builder, library, "param", entry("name", argument("name"))),
                    True,
                ),
            ),
            builder.let(
                "__port",
                _new_port(
                    builder,
                    library,
                    builder.use("__node"),
                    "output",
                    False,
                    _any_constraint(builder, library),
                    _data_type(builder, library, argument("type")),
                    role=ROLE_WRITER,
                    derived=True,
                ),
            ),
            builder.push(
                argument("scope", "parameters"),
                library.make("param", entry("name", argument("name")), entry("port", builder.use("__port"))),
            ),
            builder.return_(builder.use("__port")),
        ),
    )

    # --- fixed ranges ---
    range_type = library.record_type("range")
    library.define_function(
        top,
        "make_range",
        record_type(
            entry("node", node_type),
            entry("cursor", library.int_type()),
            entry("most_significant_bit_first", library.bool_type()),
        ),
        range_type,
        builder.sequence(
            builder.return_(
                library.make(
                    "range",
                    entry("node", argument("node")),
                    entry("cursor", library.new_list(library.int_type(), argument("cursor"))),
                    entry("most_significant_bit_first", argument("most_significant_bit_first")),
                )
            )
        ),
    )
    library.define_function(
        top,
        "fixed_range",
        record_type(entry("scope", scope_type), entry("id", library.string_type()), entry("bytes", library.int_type())),
        range_type,
        builder.sequence(
            builder.let(
                "__node",
                _new_node(
                    builder,
                    library,
                    argument("scope"),
                    argument("id"),
                    True,
                    kind(builder, library, "fixed_range", entry("length", argument("bytes"))),
                ),
            ),
            builder.return_(
                library.call(
                    "make_range",
                    builder.record(
                        entry("node", builder.use("__node")),
                        entry("cursor", builder.int_of(0)),
                        entry("most_significant_bit_first", library.false()),
                    ),
                )
            ),
        ),
    )
    # sub_port({range, start, bytes, bits}): a port onto the range's bits from `start` (bits from the range's
    # start), `bytes` bytes and `bits` bits long: a fixed byte array when byte-aligned whole bytes, else a bit field
    segment_length = builder.field(builder.use("__fixed_range"), "length")
    library.define_function(
        top,
        "sub_port",
        record_type(
            entry("range", range_type),
            entry("start", library.int_type()),
            entry("bytes", library.int_type()),
            entry("bits", library.int_type()),
        ),
        port_type,
        builder.sequence(
            builder.let("__node", argument("range", "node")),
            builder.let(
                "__fixed_range",
                builder.match_of(
                    builder.field(builder.use("__node"), "kind"),
                    "__kind",
                    library.panic(builder.string("not a fixed range")),
                    entry("fixed_range", builder.use("__kind")),
                ),
            ),
            builder.let(
                "__length",
                builder.module_builder.operator_add(
                    builder.module_builder.operator_mul(argument("bytes"), builder.int_of(8)), argument("bits")
                ),
            ),
            builder.let("__start_byte", builder.module_builder.operator_div(argument("start"), builder.int_of(8))),
            builder.let("__start_bit", builder.module_builder.operator_mod(argument("start"), builder.int_of(8))),
            builder.if_only(
                builder.module_builder.operator_gt(
                    builder.module_builder.operator_add(argument("start"), builder.use("__length")),
                    builder.module_builder.operator_mul(segment_length, builder.int_of(8)),
                ),
                library.panic(
                    builder.string("range "),
                    builder.field(builder.use("__node"), "id"),
                    builder.string(" is "),
                    builder.to_string(segment_length),
                    builder.string(" bytes but a sub-range extends to bit "),
                    builder.to_string(builder.module_builder.operator_add(argument("start"), builder.use("__length"))),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("__length"), builder.int_of(0)),
                library.panic(
                    builder.string("sub-range of "),
                    builder.field(builder.use("__node"), "id"),
                    builder.string(" is empty"),
                ),
            ),
            builder.let(
                "__name",
                builder.concatenate(
                    builder.string("b"),
                    builder.to_string(builder.use("__start_byte")),
                    builder.string("_"),
                    builder.to_string(builder.use("__start_bit")),
                    builder.string("_l"),
                    builder.to_string(argument("bytes")),
                    builder.string("_"),
                    builder.to_string(argument("bits")),
                ),
            ),
            builder.let(
                "__port",
                builder.if_else(
                    library.and_(
                        builder.equal(argument("bits"), builder.int_of(0)),
                        builder.equal(builder.use("__start_bit"), builder.int_of(0)),
                    ),
                    library.block(
                        "__bytes_block",
                        builder.let(
                            "__port_type", port_type_value(builder, library, "bytes", entry("count", argument("bytes")))
                        ),
                        _new_port(
                            builder,
                            library,
                            builder.use("__node"),
                            builder.use("__name"),
                            False,
                            constraint(builder, library, "exact", entry("port_type", builder.use("__port_type"))),
                            builder.use("__port_type"),
                            store(
                                builder,
                                library,
                                "slice",
                                entry("segment", builder.use("__node")),
                                entry("segment_length", segment_length),
                                entry("start", builder.use("__start_byte")),
                                entry("length", argument("bytes")),
                            ),
                        ),
                    ),
                    library.block(
                        "__bits_block",
                        builder.if_only(
                            builder.module_builder.operator_gt(builder.use("__length"), builder.int_of(64)),
                            library.panic(
                                builder.string("bit field of "),
                                builder.field(builder.use("__node"), "id"),
                                builder.string(" is "),
                                builder.to_string(builder.use("__length")),
                                builder.string(" bits but at most 64 are supported"),
                            ),
                        ),
                        builder.let(
                            "__port_type",
                            port_type_value(builder, library, "bits", entry("count", builder.use("__length"))),
                        ),
                        _new_port(
                            builder,
                            library,
                            builder.use("__node"),
                            builder.use("__name"),
                            False,
                            constraint(builder, library, "exact", entry("port_type", builder.use("__port_type"))),
                            builder.use("__port_type"),
                            store(
                                builder,
                                library,
                                "bits",
                                entry("segment", builder.use("__node")),
                                entry("start_bit", argument("start")),
                                entry("bits", builder.use("__length")),
                                entry("most_significant_bit_first", argument("range", "most_significant_bit_first")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.push(
                builder.field(builder.use("__node"), "sub_ranges"),
                library.make(
                    "sub_range",
                    entry("start", argument("start")),
                    entry("length", builder.use("__length")),
                    entry("port", builder.use("__port")),
                ),
            ),
            builder.return_(builder.use("__port")),
        ),
    )
    library.define_function(
        top,
        "range_port",
        range_type,
        port_type,
        builder.sequence(
            builder.let(
                "__length",
                builder.match_of(
                    builder.field(builder.use("arg"), "node", "kind"),
                    "__kind",
                    library.panic(builder.string("not a fixed range")),
                    entry("fixed_range", builder.field(builder.use("__kind"), "length")),
                ),
            ),
            builder.return_(
                library.call(
                    "sub_port",
                    builder.record(
                        entry(
                            "range",
                            library.call(
                                "make_range",
                                builder.record(
                                    entry("node", builder.field(builder.use("arg"), "node")),
                                    entry("cursor", builder.int_of(0)),
                                    entry("most_significant_bit_first", library.false()),
                                ),
                            ),
                        ),
                        entry("start", builder.int_of(0)),
                        entry("bytes", builder.use("__length")),
                        entry("bits", builder.int_of(0)),
                    ),
                )
            ),
        ),
    )
    library.define_function(
        top,
        "range_msb_first",
        range_type,
        range_type,
        builder.sequence(
            builder.return_(
                library.call(
                    "make_range",
                    builder.record(
                        entry("node", builder.field(builder.use("arg"), "node")),
                        entry("cursor", library.first(builder.field(builder.use("arg"), "cursor"))),
                        entry("most_significant_bit_first", library.true()),
                    ),
                )
            )
        ),
    )
    library.define_function(
        top,
        "range_sub",
        record_type(entry("range", range_type), entry("bytes", library.int_type()), entry("bits", library.int_type())),
        port_type,
        builder.sequence(
            builder.let("__start", library.first(argument("range", "cursor"))),
            builder.let(
                "__port",
                library.call(
                    "sub_port",
                    builder.record(
                        entry("range", argument("range")),
                        entry("start", builder.use("__start")),
                        entry("bytes", argument("bytes")),
                        entry("bits", argument("bits")),
                    ),
                ),
            ),
            library.set_at(
                argument("range", "cursor"),
                builder.int_of(0),
                builder.module_builder.operator_add(
                    builder.use("__start"),
                    builder.module_builder.operator_add(
                        builder.module_builder.operator_mul(argument("bytes"), builder.int_of(8)), argument("bits")
                    ),
                ),
            ),
            builder.return_(builder.use("__port")),
        ),
    )
    library.define_function(
        top,
        "range_sub_at",
        record_type(
            entry("range", range_type),
            entry("start_bytes", library.int_type()),
            entry("start_bits", library.int_type()),
            entry("bytes", library.int_type()),
            entry("bits", library.int_type()),
        ),
        port_type,
        builder.sequence(
            builder.return_(
                library.call(
                    "sub_port",
                    builder.record(
                        entry("range", argument("range")),
                        entry(
                            "start",
                            builder.module_builder.operator_add(
                                builder.module_builder.operator_mul(argument("start_bytes"), builder.int_of(8)),
                                argument("start_bits"),
                            ),
                        ),
                        entry("bytes", argument("bytes")),
                        entry("bits", argument("bits")),
                    ),
                )
            )
        ),
    )

    # --- other serial nodes ---
    library.define_function(
        top,
        "align",
        record_type(
            entry("scope", scope_type),
            entry("id", library.string_type()),
            entry("shift", library.int_type()),
            entry("alignment", library.int_type()),
        ),
        None,
        builder.sequence(
            builder.if_only(
                builder.module_builder.operator_lt(argument("alignment"), builder.int_of(1)),
                library.panic(builder.string("alignment must be at least 1")),
            ),
            _new_node(
                builder,
                library,
                argument("scope"),
                argument("id"),
                True,
                kind(
                    builder,
                    library,
                    "align",
                    entry("shift", argument("shift")),
                    entry("alignment", argument("alignment")),
                ),
            ),
        ),
    )

    def bytes_out(node):
        return _new_port(
            builder,
            library,
            node,
            "output",
            False,
            _any_constraint(builder, library),
            _data_type(builder, library, ref_of(builder, library, "bytes")),
        )

    library.define_function(
        top,
        "dynamic_bytes",
        scope_id_type,
        record_type(entry("len", port_type), entry("output", port_type)),
        builder.sequence(
            builder.let(
                "__node",
                _new_node(
                    builder, library, argument("scope"), argument("id"), True, kind(builder, library, "dynamic_bytes")
                ),
            ),
            builder.let(
                "__length",
                _new_port(
                    builder,
                    library,
                    builder.use("__node"),
                    "len",
                    True,
                    constraint(builder, library, "any_int"),
                    derived=True,
                ),
            ),
            return_record(entry("len", builder.use("__length")), entry("output", bytes_out(builder.use("__node")))),
        ),
    )
    library.define_function(
        top,
        "delimited_bytes",
        record_type(
            entry("scope", scope_type), entry("id", library.string_type()), entry("delimiter", library.ubytes_type())
        ),
        record_type(entry("output", port_type)),
        builder.sequence(
            builder.if_only(
                library.empty(argument("delimiter")),
                library.panic(builder.string("delimiter for "), argument("id"), builder.string(" must not be empty")),
            ),
            builder.let(
                "__node",
                _new_node(
                    builder,
                    library,
                    argument("scope"),
                    argument("id"),
                    True,
                    kind(builder, library, "delimited_bytes", entry("delimiter", argument("delimiter"))),
                ),
            ),
            return_record(entry("output", bytes_out(builder.use("__node")))),
        ),
    )
    library.define_function(
        top,
        "remaining_bytes",
        scope_id_type,
        record_type(entry("output", port_type)),
        builder.sequence(
            builder.let(
                "__node",
                _new_node(
                    builder, library, argument("scope"), argument("id"), True, kind(builder, library, "remaining_bytes")
                ),
            ),
            return_record(entry("output", bytes_out(builder.use("__node")))),
        ),
    )
    library.define_function(
        top,
        "varint",
        record_type(
            entry("scope", scope_type), entry("id", library.string_type()), entry("zigzag", library.bool_type())
        ),
        record_type(entry("output", port_type)),
        builder.sequence(
            builder.let(
                "__node",
                _new_node(
                    builder,
                    library,
                    argument("scope"),
                    argument("id"),
                    True,
                    kind(builder, library, "varint", entry("zigzag", argument("zigzag"))),
                ),
            ),
            return_record(
                entry(
                    "output",
                    _new_port(
                        builder,
                        library,
                        builder.use("__node"),
                        "output",
                        False,
                        _any_constraint(builder, library),
                        _data_type(
                            builder,
                            library,
                            ref_of(
                                builder,
                                library,
                                "int",
                                builder.record(entry("signed", argument("zigzag")), entry("bits", builder.int_of(64))),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    # element_scope((scope, id)): a nesting node's element scope, before the node (`add_element` attaches it)
    library.define_function(
        top,
        "element_scope",
        builder.tuple(scope_type, library.string_type()),
        scope_type,
        builder.sequence(
            builder.return_(
                library.call(
                    "new_scope",
                    builder.field(library.argument_element(0), "schema"),
                    builder.concatenate(library.argument_element(1), builder.string("__scope")),
                    library.none(library.body_record_type("configuration")),
                    builder.field(library.argument_element(0), "sequence"),
                )
            )
        ),
    )
    # add_element({node, element, escapable, isolated, take}): the element scope nested in the node's scope
    library.define_function(
        top,
        "add_element",
        record_type(
            entry("node", node_type),
            entry("element", scope_type),
            entry("escapable", library.bool_type()),
            entry("isolated", library.bool_type()),
            entry("take", library.bool_type()),
        ),
        None,
        builder.sequence(
            builder.push(
                argument("element", "parent"),
                library.make(
                    "parent",
                    entry("scope", argument("node", "scope")),
                    entry("node", argument("node")),
                    entry("escapable", argument("escapable")),
                    entry("isolated", argument("isolated")),
                ),
            ),
            builder.push(argument("node", "element"), argument("element")),
            builder.if_only(
                argument("take"), library.call("take_id", argument("node", "scope"), argument("element", "id"))
            ),
        ),
    )

    def attach(escapable, isolated, take):
        return library.call(
            "add_element",
            builder.record(
                entry("node", builder.use("__node")),
                entry("element", builder.use("__element")),
                entry("escapable", library.true() if escapable else library.false()),
                entry("isolated", library.true() if isolated else library.false()),
                entry("take", library.true() if take else library.false()),
            ),
        )

    def output_port():
        return _new_port(builder, library, builder.use("__node"), "output", False, _any_constraint(builder, library))

    for name, mode, extra_argument in [
        ("dynamic_array", 0, None),
        ("fixed_array", 1, ("count", library.int_type())),
        ("remaining_array", 2, None),
        ("array_until", 3, None),
    ]:
        argument_fields = [entry("scope", scope_type), entry("id", library.string_type())] + (
            [entry(*extra_argument)] if extra_argument else []
        )
        result_fields = [entry("node", node_type)]
        if mode == 0:
            result_fields.append(entry("len", port_type))
        result_fields += [entry("output", port_type), entry("element", scope_type)]
        if mode == 3:
            result_fields.append(entry("stop", port_type))
        statements = [builder.let("__element", library.call("element_scope", argument("scope"), argument("id")))]
        if mode == 3:
            statements += [
                builder.let(
                    "__stop_node",
                    _new_node(
                        builder,
                        library,
                        builder.use("__element"),
                        builder.concatenate(argument("id"), builder.string("__stop")),
                        False,
                        kind(builder, library, "stop"),
                        True,
                    ),
                ),
                builder.let(
                    "__stop",
                    _new_port(
                        builder,
                        library,
                        builder.use("__stop_node"),
                        "stop",
                        True,
                        constraint(
                            builder,
                            library,
                            "exact",
                            entry("port_type", _data_type(builder, library, ref_of(builder, library, "bool"))),
                        ),
                        role=ROLE_READER,
                    ),
                ),
            ]
        count = argument("count") if mode == 1 else builder.int_of(0)
        statements += [
            builder.let(
                "__node",
                _new_node(
                    builder,
                    library,
                    argument("scope"),
                    argument("id"),
                    True,
                    kind(builder, library, "array", entry("mode", builder.int_of(mode)), entry("count", count)),
                ),
            ),
            attach(False, False, False),
        ]
        results = [entry("node", builder.use("__node"))]
        if mode == 0:
            statements.append(
                builder.let(
                    "__length",
                    _new_port(
                        builder,
                        library,
                        builder.use("__node"),
                        "len",
                        True,
                        constraint(builder, library, "any_int"),
                        derived=True,
                    ),
                )
            )
            results.append(entry("len", builder.use("__length")))
        statements.append(builder.let("__output", output_port()))
        results += [entry("output", builder.use("__output")), entry("element", builder.use("__element"))]
        if mode == 3:
            results.append(entry("stop", builder.use("__stop")))
        library.define_function(
            top,
            name,
            record_type(*argument_fields),
            record_type(*result_fields),
            builder.sequence(*statements, return_record(*results)),
        )
    library.define_function(
        top,
        "captured",
        scope_id_type,
        record_type(entry("bytes", port_type), entry("output", port_type), entry("element", scope_type)),
        builder.sequence(
            builder.let("__element", library.call("element_scope", argument("scope"), argument("id"))),
            builder.let(
                "__node",
                _new_node(
                    builder, library, argument("scope"), argument("id"), True, kind(builder, library, "captured")
                ),
            ),
            attach(True, False, True),
            builder.let(
                "__bytes",
                _new_port(
                    builder,
                    library,
                    builder.use("__node"),
                    "bytes",
                    False,
                    _any_constraint(builder, library),
                    _data_type(builder, library, ref_of(builder, library, "bytes")),
                    role=ROLE_WRITER,
                    derived=True,
                ),
            ),
            builder.let("__output", output_port()),
            return_record(
                entry("bytes", builder.use("__bytes")),
                entry("output", builder.use("__output")),
                entry("element", builder.use("__element")),
            ),
        ),
    )
    for name, end in [("at", False), ("at_end", True)]:
        library.define_function(
            top,
            name,
            scope_id_type,
            record_type(entry("pos", port_type), entry("output", port_type), entry("element", scope_type)),
            builder.sequence(
                builder.let("__element", library.call("element_scope", argument("scope"), argument("id"))),
                builder.let(
                    "__node",
                    _new_node(
                        builder,
                        library,
                        argument("scope"),
                        argument("id"),
                        True,
                        kind(builder, library, "at", entry("end", library.true() if end else library.false())),
                    ),
                ),
                attach(True, False, True),
                builder.let(
                    "__position",
                    _new_port(
                        builder,
                        library,
                        builder.use("__node"),
                        "pos",
                        True,
                        constraint(builder, library, "any_int"),
                        role=ROLE_READER,
                    ),
                ),
                builder.let("__output", output_port()),
                return_record(
                    entry("pos", builder.use("__position")),
                    entry("output", builder.use("__output")),
                    entry("element", builder.use("__element")),
                ),
            ),
        )
    library.define_function(
        top,
        "scan_back",
        record_type(
            entry("scope", scope_type),
            entry("id", library.string_type()),
            entry("signature", library.ubytes_type()),
            entry("max_distance", library.long_type()),
        ),
        record_type(entry("output", port_type), entry("element", scope_type)),
        builder.sequence(
            builder.if_only(
                library.empty(argument("signature")),
                library.panic(builder.string("scan_back "), argument("id"), builder.string(" has an empty signature")),
            ),
            builder.let("__element", library.call("element_scope", argument("scope"), argument("id"))),
            builder.let(
                "__node",
                _new_node(
                    builder,
                    library,
                    argument("scope"),
                    argument("id"),
                    True,
                    kind(
                        builder,
                        library,
                        "scan_back",
                        entry("signature", argument("signature")),
                        entry("max_distance", argument("max_distance")),
                    ),
                ),
            ),
            attach(True, True, True),
            builder.let("__output", output_port()),
            return_record(entry("output", builder.use("__output")), entry("element", builder.use("__element"))),
        ),
    )
    library.define_function(
        top,
        "option",
        scope_id_type,
        record_type(entry("present", port_type), entry("output", port_type), entry("element", scope_type)),
        builder.sequence(
            builder.let("__element", library.call("element_scope", argument("scope"), argument("id"))),
            builder.let(
                "__node",
                _new_node(builder, library, argument("scope"), argument("id"), True, kind(builder, library, "option")),
            ),
            attach(True, False, True),
            builder.let(
                "__present",
                _new_port(
                    builder,
                    library,
                    builder.use("__node"),
                    "present",
                    True,
                    constraint(
                        builder,
                        library,
                        "exact",
                        entry("port_type", _data_type(builder, library, ref_of(builder, library, "bool"))),
                    ),
                    derived=True,
                ),
            ),
            builder.let("__output", output_port()),
            return_record(
                entry("present", builder.use("__present")),
                entry("output", builder.use("__output")),
                entry("element", builder.use("__element")),
            ),
        ),
    )
    library.define_function(
        top,
        "sized",
        scope_id_type,
        record_type(entry("len", port_type), entry("output", port_type), entry("element", scope_type)),
        builder.sequence(
            builder.let("__element", library.call("element_scope", argument("scope"), argument("id"))),
            builder.let(
                "__node",
                _new_node(builder, library, argument("scope"), argument("id"), True, kind(builder, library, "sized")),
            ),
            attach(True, True, True),
            builder.let(
                "__length",
                _new_port(
                    builder,
                    library,
                    builder.use("__node"),
                    "len",
                    True,
                    constraint(builder, library, "any_int"),
                    derived=True,
                ),
            ),
            builder.let("__output", output_port()),
            return_record(
                entry("len", builder.use("__length")),
                entry("output", builder.use("__output")),
                entry("element", builder.use("__element")),
            ),
        ),
    )

    # --- enums ---
    library.define_function(
        top,
        "enum_",
        record_type(entry("scope", scope_type), entry("id", library.string_type()), entry("type", handle_type)),
        record_type(entry("node", node_type), entry("tag", port_type), entry("output", port_type)),
        builder.sequence(
            builder.match_of(
                builder.call_method_no_argument(argument("type"), "kind"),
                "__type_kind",
                library.panic(
                    builder.string("enum "),
                    argument("id"),
                    builder.string(": the type "),
                    builder.call_method_no_argument(argument("type"), "name"),
                    builder.string(" is not a union"),
                ),
                entry("union", builder.sequence()),
            ),
            builder.let(
                "__node",
                _new_node(
                    builder,
                    library,
                    argument("scope"),
                    argument("id"),
                    True,
                    kind(builder, library, "enum_", entry("type", argument("type"))),
                ),
            ),
            builder.let(
                "__tag",
                _new_port(
                    builder,
                    library,
                    builder.use("__node"),
                    "tag",
                    True,
                    _any_constraint(builder, library),
                    derived=True,
                ),
            ),
            builder.let(
                "__output",
                _new_port(
                    builder,
                    library,
                    builder.use("__node"),
                    "output",
                    False,
                    _any_constraint(builder, library),
                    _data_type(builder, library, ref_of(builder, library, "named", argument("type"))),
                ),
            ),
            return_record(
                entry("node", builder.use("__node")),
                entry("tag", builder.use("__tag")),
                entry("output", builder.use("__output")),
            ),
        ),
    )
    enum_type = builder.match_of(
        library.argument("enum_", "kind"),
        "__enum_kind",
        library.panic(builder.string("not an enum node")),
        entry("enum_", builder.field(builder.use("__enum_kind"), "type")),
    )
    # check_variant((enum node, variant handle)): the variant is the enum type's and not taken yet
    library.define_function(
        top,
        "check_variant",
        builder.tuple(node_type, builder.field(builder.use("themodel"), "variant", "type")),
        None,
        builder.sequence(
            builder.let(
                "__union",
                builder.match_of(
                    builder.field(library.argument_element(0), "kind"),
                    "__enum_kind",
                    library.panic(builder.string("not an enum node")),
                    entry("enum_", builder.field(builder.use("__enum_kind"), "type")),
                ),
            ),
            *library.any_(
                "__in_union",
                builder.call_method_no_argument(builder.use("__union"), "variants"),
                "__union_variant",
                builder.equal(
                    builder.call_method_no_argument(builder.use("__union_variant"), "id"),
                    builder.call_method_no_argument(library.argument_element(1), "id"),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("__in_union"), "value")),
                library.panic(
                    builder.string("the variant "),
                    builder.call_method_no_argument(library.argument_element(1), "name"),
                    builder.string(" is not of the union "),
                    builder.call_method_no_argument(builder.use("__union"), "name"),
                ),
            ),
            *library.any_(
                "__duplicate",
                builder.field(library.argument_element(0), "variants"),
                "__existing",
                builder.equal(
                    builder.call_method_no_argument(builder.field(builder.use("__existing"), "variant"), "id"),
                    builder.call_method_no_argument(library.argument_element(1), "id"),
                ),
            ),
            builder.foreach(
                builder.field(library.argument_element(0), "default"),
                "__default",
                builder.if_only(
                    builder.equal(
                        builder.call_method_no_argument(builder.field(builder.use("__default"), "variant"), "id"),
                        builder.call_method_no_argument(library.argument_element(1), "id"),
                    ),
                    builder.module_builder.set(builder.field(builder.use("__duplicate"), "value"), library.true()),
                ),
            ),
            builder.if_only(
                builder.field(builder.use("__duplicate"), "value"),
                library.panic(
                    builder.string("enum "),
                    builder.field(library.argument_element(0), "id"),
                    builder.string(" already has a variant named "),
                    builder.call_method_no_argument(library.argument_element(1), "name"),
                ),
            ),
        ),
    )
    del enum_type
    variant_type = builder.field(builder.use("themodel"), "variant", "type")
    library.define_function(
        top,
        "variant",
        record_type(
            entry("enum_", node_type),
            entry("id", library.string_type()),
            entry("variant", variant_type),
            entry("tag", library.union_type("constant_value")),
        ),
        scope_type,
        builder.sequence(
            library.call("check_variant", argument("enum_"), argument("variant")),
            builder.let(
                "__scope",
                library.call(
                    "sub_scope",
                    builder.record(
                        entry("scope", argument("enum_", "scope")),
                        entry("id", argument("id")),
                        entry("node", argument("enum_")),
                        entry("escapable", library.true()),
                        entry("isolated", library.false()),
                        entry("take", library.true()),
                    ),
                ),
            ),
            builder.push(
                argument("enum_", "variants"),
                library.make(
                    "variant",
                    entry("variant", argument("variant")),
                    entry("tag", argument("tag")),
                    entry("element", library.new_list(library.body_record_type("scope"), builder.use("__scope"))),
                ),
            ),
            builder.return_(builder.use("__scope")),
        ),
    )
    library.define_function(
        top,
        "variant_unit",
        record_type(
            entry("enum_", node_type),
            entry("variant", variant_type),
            entry("tag", library.union_type("constant_value")),
        ),
        None,
        builder.sequence(
            library.call("check_variant", argument("enum_"), argument("variant")),
            builder.push(
                argument("enum_", "variants"),
                library.make(
                    "variant",
                    entry("variant", argument("variant")),
                    entry("tag", argument("tag")),
                    entry("element", library.new_list(library.body_record_type("scope"))),
                ),
            ),
        ),
    )
    library.define_function(
        top,
        "default",
        record_type(entry("enum_", node_type), entry("id", library.string_type()), entry("variant", variant_type)),
        record_type(entry("scope", scope_type), entry("tag", port_type)),
        builder.sequence(
            library.call("check_variant", argument("enum_"), argument("variant")),
            builder.if_only(
                library.nonempty(argument("enum_", "default")),
                library.panic(builder.string("default variant already set for enum "), argument("enum_", "id")),
            ),
            builder.let(
                "__tag_type",
                library.call("port_type", library.call("port_named", argument("enum_"), builder.string("tag"))),
            ),
            builder.if_only(
                library.empty(builder.use("__tag_type")),
                library.panic(
                    builder.string("connect the tag of enum "),
                    argument("enum_", "id"),
                    builder.string(" before defining the default variant"),
                ),
            ),
            builder.let(
                "__scope",
                library.call(
                    "sub_scope",
                    builder.record(
                        entry("scope", argument("enum_", "scope")),
                        entry("id", argument("id")),
                        entry("node", argument("enum_")),
                        entry("escapable", library.true()),
                        entry("isolated", library.false()),
                        entry("take", library.true()),
                    ),
                ),
            ),
            builder.let(
                "__dummy",
                _new_node(
                    builder,
                    library,
                    builder.use("__scope"),
                    builder.concatenate(argument("id"), builder.string("__tag")),
                    False,
                    kind(builder, library, "enum_tag"),
                    True,
                ),
            ),
            builder.let(
                "__tag_port",
                _new_port(
                    builder,
                    library,
                    builder.use("__dummy"),
                    "output",
                    False,
                    _any_constraint(builder, library),
                    library.first(builder.use("__tag_type")),
                ),
            ),
            builder.push(
                argument("enum_", "default"),
                library.make(
                    "default",
                    entry("variant", argument("variant")),
                    entry("dummy", builder.use("__dummy")),
                    entry("element", builder.use("__scope")),
                ),
            ),
            return_record(entry("scope", builder.use("__scope")), entry("tag", builder.use("__tag_port"))),
        ),
    )

    # --- procedures ---
    library.define_function(
        top,
        "call",
        record_type(entry("scope", scope_type), entry("id", library.string_type()), entry("procedure", scope_type)),
        record_type(entry("node", node_type), entry("output", port_type)),
        builder.sequence(
            builder.if_only(
                builder.not_(argument("procedure", "procedure")),
                library.panic(
                    builder.string("call "),
                    argument("id"),
                    builder.string(" targets scope "),
                    argument("procedure", "id"),
                    builder.string(" which isn't a procedure"),
                ),
            ),
            builder.let(
                "__node",
                _new_node(
                    builder,
                    library,
                    argument("scope"),
                    argument("id"),
                    True,
                    kind(builder, library, "call", entry("procedure", argument("procedure"))),
                ),
            ),
            return_record(entry("node", builder.use("__node")), entry("output", output_port())),
        ),
    )
    library.define_function(
        top,
        "call_param",
        record_type(entry("call", node_type), entry("name", library.string_type())),
        port_type,
        builder.sequence(
            builder.let(
                "__procedure",
                builder.match_of(
                    argument("call", "kind"),
                    "__call_kind",
                    library.panic(builder.string("not a call node")),
                    entry("call", builder.field(builder.use("__call_kind"), "procedure")),
                ),
            ),
            builder.let(
                "__parameter_ports", builder.record(entry("value", library.new_list(library.body_record_type("port"))))
            ),
            builder.foreach(
                builder.field(builder.use("__procedure"), "parameters"),
                "__parameter",
                builder.if_only(
                    builder.equal(builder.field(builder.use("__parameter"), "name"), argument("name")),
                    builder.push(
                        builder.field(builder.use("__parameter_ports"), "value"),
                        builder.field(builder.use("__parameter"), "port"),
                    ),
                ),
            ),
            builder.if_only(
                library.empty(builder.field(builder.use("__parameter_ports"), "value")),
                library.panic(
                    builder.string("procedure "),
                    builder.field(builder.use("__procedure"), "id"),
                    builder.string(" has no parameter "),
                    argument("name"),
                ),
            ),
            builder.foreach(
                argument("call", "ports"),
                "__port",
                builder.if_only(
                    builder.equal(builder.field(builder.use("__port"), "name"), argument("name")),
                    library.panic(
                        builder.string("call "),
                        argument("call", "id"),
                        builder.string(" already has parameter "),
                        argument("name"),
                        builder.string(" connected"),
                    ),
                ),
            ),
            builder.return_(
                _new_port(
                    builder,
                    library,
                    argument("call"),
                    argument("name"),
                    True,
                    constraint(
                        builder,
                        library,
                        "exact",
                        entry(
                            "port_type",
                            library.call(
                                "resolved_type", library.first(builder.field(builder.use("__parameter_ports"), "value"))
                            ),
                        ),
                    ),
                    role=ROLE_READER,
                )
            ),
        ),
    )

    # --- custom nodes ---
    value_type = builder.module_builder.eval_value()
    for name, kind_tag, serial in [("serial_custom", "serial_custom", True), ("custom", "custom", False)]:
        library.define_function(
            top,
            name,
            record_type(
                entry("scope", scope_type),
                entry("id", library.string_type()),
                entry("type", ref_type),
                entry("read", value_type),
                entry("write", value_type),
            ),
            record_type(entry("node", node_type), entry("output", port_type)),
            builder.sequence(
                builder.let(
                    "__node",
                    _new_node(
                        builder,
                        library,
                        argument("scope"),
                        argument("id"),
                        serial,
                        kind(
                            builder,
                            library,
                            kind_tag,
                            entry("read", argument("read")),
                            entry("write", argument("write")),
                        ),
                    ),
                ),
                return_record(
                    entry("node", builder.use("__node")),
                    entry(
                        "output",
                        _new_port(
                            builder,
                            library,
                            builder.use("__node"),
                            "output",
                            False,
                            _any_constraint(builder, library),
                            _data_type(builder, library, argument("type")),
                        ),
                    ),
                ),
            ),
        )
    library.define_function(
        top,
        "derive",
        record_type(
            entry("scope", scope_type),
            entry("id", library.string_type()),
            entry("type", ref_type),
            entry("code", value_type),
        ),
        record_type(entry("node", node_type), entry("output", port_type)),
        builder.sequence(
            builder.let(
                "__node",
                _new_node(
                    builder,
                    library,
                    argument("scope"),
                    argument("id"),
                    False,
                    kind(builder, library, "derive", entry("code", argument("code"))),
                ),
            ),
            return_record(
                entry("node", builder.use("__node")),
                entry(
                    "output",
                    _new_port(
                        builder,
                        library,
                        builder.use("__node"),
                        "output",
                        False,
                        _any_constraint(builder, library),
                        _data_type(builder, library, argument("type")),
                        role=ROLE_WRITER,
                        derived=True,
                    ),
                ),
            ),
        ),
    )
    library.define_function(
        top,
        "check",
        record_type(entry("scope", scope_type), entry("id", library.string_type()), entry("code", value_type)),
        record_type(entry("node", node_type)),
        builder.sequence(
            builder.let(
                "__node",
                _new_node(
                    builder,
                    library,
                    argument("scope"),
                    argument("id"),
                    False,
                    kind(builder, library, "check", entry("code", argument("code"))),
                ),
            ),
            return_record(entry("node", builder.use("__node"))),
        ),
    )
    library.define_function(
        top,
        "computed",
        record_type(
            entry("scope", scope_type),
            entry("id", library.string_type()),
            entry("check", value_type),
            entry("compute", value_type),
        ),
        record_type(entry("node", node_type)),
        builder.sequence(
            builder.let(
                "__node",
                _new_node(
                    builder,
                    library,
                    argument("scope"),
                    argument("id"),
                    False,
                    kind(
                        builder,
                        library,
                        "computed",
                        entry("check", argument("check")),
                        entry("compute", argument("compute")),
                    ),
                ),
            ),
            return_record(entry("node", builder.use("__node"))),
        ),
    )
    # input/input_typed/context({node, name[, type]}): a new input port of a custom, serial custom, derive, check or
    # computed node (passed to its functions in creation order); a derive's and a check's inputs are context
    # inputs, a computed node's are derived
    unique_name = builder.foreach(
        argument("node", "ports"),
        "__port",
        builder.if_only(
            builder.equal(builder.field(builder.use("__port"), "name"), argument("name")),
            library.panic(
                builder.string("custom node "),
                argument("node", "id"),
                builder.string(" already has a port named "),
                argument("name"),
            ),
        ),
    )

    def input_port(constraint_expr, context):
        context_role = builder.int_of(ROLE_READER)
        role = builder.match_of(
            argument("node", "kind"),
            "__node_kind",
            library.panic(builder.string("node "), argument("node", "id"), builder.string(" takes no inputs")),
            entry("custom", context_role if context else builder.int_of(ROLE_NONE)),
            entry("serial_custom", context_role if context else builder.int_of(ROLE_NONE)),
            entry("computed", context_role if context else builder.int_of(ROLE_NONE)),
            entry("derive", context_role),
            entry("check", context_role),
        )
        derived = builder.match_of(
            argument("node", "kind"),
            "__node_kind",
            library.false(),
            entry("computed", library.false() if context else library.true()),
        )
        return builder.sequence(
            unique_name,
            builder.return_(
                library.call(
                    "new_port",
                    builder.record(
                        entry("node", argument("node")),
                        entry("name", argument("name")),
                        entry("input", library.true()),
                        entry("constraint", constraint_expr),
                        entry("type", library.new_list(library.body_union_type("port_type"))),
                        entry("store", store(builder, library, "var")),
                        entry("role", role),
                        entry("derived", derived),
                    ),
                )
            ),
        )

    library.define_function(
        top,
        "input",
        record_type(entry("node", node_type), entry("name", library.string_type())),
        port_type,
        input_port(_any_constraint(builder, library), False),
    )
    library.define_function(
        top,
        "input_typed",
        record_type(entry("node", node_type), entry("name", library.string_type()), entry("type", ref_type)),
        port_type,
        input_port(
            constraint(builder, library, "exact", entry("port_type", _data_type(builder, library, argument("type")))),
            False,
        ),
    )
    library.define_function(
        top,
        "context",
        record_type(entry("node", node_type), entry("name", library.string_type())),
        port_type,
        input_port(_any_constraint(builder, library), True),
    )
    library.define_function(
        top,
        "assert_eq",
        record_type(
            entry("scope", scope_type), entry("id", library.string_type()), entry("a", port_type), entry("b", port_type)
        ),
        record_type(entry("node", node_type)),
        builder.sequence(
            builder.let(
                "__node",
                _new_node(
                    builder, library, argument("scope"), argument("id"), False, kind(builder, library, "assert_eq")
                ),
            ),
            builder.let(
                "__left_port",
                _new_port(
                    builder,
                    library,
                    builder.use("__node"),
                    "a",
                    True,
                    _any_constraint(builder, library),
                    role=ROLE_READER,
                ),
            ),
            builder.let(
                "__right_port",
                _new_port(
                    builder,
                    library,
                    builder.use("__node"),
                    "b",
                    True,
                    _any_constraint(builder, library),
                    role=ROLE_READER,
                ),
            ),
            library.call("connect", argument("a"), builder.use("__left_port")),
            library.call("connect", argument("b"), builder.use("__right_port")),
            return_record(entry("node", builder.use("__node"))),
        ),
    )

    # --- transformation nodes ---
    library.define_function(
        top,
        "int",
        record_type(
            entry("scope", scope_type),
            entry("id", library.string_type()),
            entry("big", library.bool_type()),
            entry("signed", library.bool_type()),
        ),
        record_type(entry("input", port_type), entry("output", port_type)),
        builder.sequence(
            builder.let(
                "__node",
                _new_node(
                    builder,
                    library,
                    argument("scope"),
                    argument("id"),
                    False,
                    kind(builder, library, "int", entry("big", argument("big")), entry("signed", argument("signed"))),
                ),
            ),
            builder.let(
                "__input",
                _new_port(
                    builder,
                    library,
                    builder.use("__node"),
                    "input",
                    True,
                    constraint(builder, library, "bytes_or_bits"),
                ),
            ),
            builder.let(
                "__output",
                _new_port(
                    builder, library, builder.use("__node"), "output", False, constraint(builder, library, "any_int")
                ),
            ),
            return_record(entry("input", builder.use("__input")), entry("output", builder.use("__output"))),
        ),
    )
    serial_input_type = record_type(
        entry("scope", scope_type), entry("id", library.string_type()), entry("serial", port_type)
    )
    for name, kind_tag, input_name, output_ref in [
        ("bool", "bool_", "int", lambda: ref_of(builder, library, "bool")),
        ("string_utf8", "string_utf8", "bytes", lambda: ref_of(builder, library, "string")),
    ]:
        library.define_function(
            top,
            name,
            serial_input_type,
            record_type(entry("output", port_type)),
            builder.sequence(
                builder.let(
                    "__node",
                    _new_node(
                        builder, library, argument("scope"), argument("id"), False, kind(builder, library, kind_tag)
                    ),
                ),
                builder.let(
                    "__output",
                    _new_port(
                        builder,
                        library,
                        builder.use("__node"),
                        "output",
                        False,
                        _any_constraint(builder, library),
                        _data_type(builder, library, output_ref()),
                    ),
                ),
                builder.let(
                    "__input",
                    _new_port(
                        builder, library, builder.use("__node"), input_name, True, _any_constraint(builder, library)
                    ),
                ),
                library.call("connect", argument("serial"), builder.use("__input")),
                return_record(entry("output", builder.use("__output"))),
            ),
        )
    library.define_function(
        top,
        "float",
        record_type(
            entry("scope", scope_type),
            entry("id", library.string_type()),
            entry("serial", port_type),
            entry("big", library.bool_type()),
        ),
        record_type(entry("output", port_type)),
        builder.sequence(
            builder.let("__serial_type", library.call("port_type", argument("serial"))),
            builder.if_only(
                library.empty(builder.use("__serial_type")),
                library.panic(
                    builder.string("float input port "),
                    library.call("port_full_name", argument("serial")),
                    builder.string(" has no type yet"),
                ),
            ),
            builder.let(
                "__bits",
                builder.match_of(
                    library.first(builder.use("__serial_type")),
                    "__port_type",
                    builder.int_of(0),
                    entry(
                        "bytes",
                        builder.if_else(
                            builder.equal(builder.field(builder.use("__port_type"), "count"), builder.int_of(4)),
                            builder.int_of(32),
                            builder.if_else(
                                builder.equal(builder.field(builder.use("__port_type"), "count"), builder.int_of(8)),
                                builder.int_of(64),
                                builder.int_of(0),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("__bits"), builder.int_of(0)),
                library.panic(
                    builder.string("unsupported float input type "),
                    library.call("port_type_text", library.first(builder.use("__serial_type"))),
                    builder.string(", must be 4 or 8 bytes"),
                ),
            ),
            builder.let(
                "__node",
                _new_node(
                    builder,
                    library,
                    argument("scope"),
                    argument("id"),
                    False,
                    kind(builder, library, "float_", entry("big", argument("big"))),
                ),
            ),
            builder.let(
                "__output",
                _new_port(
                    builder,
                    library,
                    builder.use("__node"),
                    "output",
                    False,
                    _any_constraint(builder, library),
                    _data_type(
                        builder,
                        library,
                        ref_of(builder, library, "float", builder.record(entry("bits", builder.use("__bits")))),
                    ),
                ),
            ),
            builder.let(
                "__input",
                _new_port(builder, library, builder.use("__node"), "bytes", True, _any_constraint(builder, library)),
            ),
            library.call("connect", argument("serial"), builder.use("__input")),
            return_record(entry("output", builder.use("__output"))),
        ),
    )
    library.define_function(
        top,
        "const_",
        record_type(
            entry("scope", scope_type),
            entry("id", library.string_type()),
            entry("serial", port_type),
            entry("value", library.union_type("constant_value")),
        ),
        record_type(entry("node", node_type)),
        builder.sequence(
            builder.let(
                "__node",
                _new_node(
                    builder,
                    library,
                    argument("scope"),
                    argument("id"),
                    False,
                    kind(builder, library, "const_", entry("value", argument("value"))),
                ),
            ),
            builder.let(
                "__input",
                _new_port(builder, library, builder.use("__node"), "input", True, _any_constraint(builder, library)),
            ),
            library.call("connect", argument("serial"), builder.use("__input")),
            return_record(entry("node", builder.use("__node"))),
        ),
    )
    library.define_function(
        top,
        "object",
        record_type(entry("scope", scope_type), entry("id", library.string_type()), entry("type", handle_type)),
        record_type(entry("node", node_type), entry("output", port_type)),
        builder.sequence(
            builder.match_of(
                builder.call_method_no_argument(argument("type"), "kind"),
                "__type_kind",
                library.panic(
                    builder.string("object "),
                    argument("id"),
                    builder.string(": the type "),
                    builder.call_method_no_argument(argument("type"), "name"),
                    builder.string(" is not a struct"),
                ),
                entry("struct", builder.sequence()),
            ),
            builder.let(
                "__node",
                _new_node(
                    builder,
                    library,
                    argument("scope"),
                    argument("id"),
                    False,
                    kind(builder, library, "object", entry("type", argument("type"))),
                ),
            ),
            builder.let(
                "__output",
                _new_port(
                    builder,
                    library,
                    builder.use("__node"),
                    "output",
                    False,
                    _any_constraint(builder, library),
                    _data_type(builder, library, ref_of(builder, library, "named", argument("type"))),
                ),
            ),
            return_record(entry("node", builder.use("__node")), entry("output", builder.use("__output"))),
        ),
    )
    field_type = builder.field(builder.use("themodel"), "field", "type")
    object_type = builder.match_of(
        argument("obj", "kind"),
        "__object_kind",
        library.panic(builder.string("not an object node")),
        entry("object", builder.field(builder.use("__object_kind"), "type")),
    )
    library.define_function(
        top,
        "field",
        record_type(entry("obj", node_type), entry("field", field_type)),
        port_type,
        builder.sequence(
            builder.let("__struct", object_type),
            *library.any_(
                "__in_struct",
                builder.call_method_no_argument(builder.use("__struct"), "fields"),
                "__struct_field",
                builder.equal(
                    builder.call_method_no_argument(builder.use("__struct_field"), "id"),
                    builder.call_method_no_argument(argument("field"), "id"),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("__in_struct"), "value")),
                library.panic(
                    builder.string("the field "),
                    builder.call_method_no_argument(argument("field"), "name"),
                    builder.string(" is not of the struct "),
                    builder.call_method_no_argument(builder.use("__struct"), "name"),
                ),
            ),
            builder.foreach(
                argument("obj", "fields"),
                "__object_field",
                builder.if_only(
                    builder.equal(
                        builder.call_method_no_argument(builder.field(builder.use("__object_field"), "field"), "id"),
                        builder.call_method_no_argument(argument("field"), "id"),
                    ),
                    library.panic(
                        builder.string("object "),
                        argument("obj", "id"),
                        builder.string(" already has a field named "),
                        builder.call_method_no_argument(argument("field"), "name"),
                    ),
                ),
            ),
            builder.let(
                "__port",
                _new_port(
                    builder,
                    library,
                    argument("obj"),
                    builder.call_method_no_argument(argument("field"), "name"),
                    True,
                    _any_constraint(builder, library),
                    _data_type(builder, library, builder.call_method_no_argument(argument("field"), "type")),
                ),
            ),
            builder.push(
                argument("obj", "fields"),
                library.make("object_field", entry("field", argument("field")), entry("port", builder.use("__port"))),
            ),
            builder.return_(builder.use("__port")),
        ),
    )
    library.define_function(
        top,
        "root",
        record_type(entry("scope", scope_type), entry("port", port_type)),
        None,
        builder.sequence(
            builder.if_only(
                library.nonempty(argument("scope", "root")),
                library.panic(
                    builder.string("a rust root has already been defined for this scope: "),
                    library.call("port_full_name", library.first(argument("scope", "root"))),
                ),
            ),
            builder.let(
                "__node",
                _new_node(
                    builder,
                    library,
                    argument("scope"),
                    builder.concatenate(argument("scope", "id"), builder.string("__rust_root")),
                    False,
                    kind(builder, library, "root"),
                    True,
                ),
            ),
            builder.let(
                "__input",
                _new_port(builder, library, builder.use("__node"), "input", True, _any_constraint(builder, library)),
            ),
            library.call("connect", argument("port"), builder.use("__input")),
            builder.push(argument("scope", "root"), builder.use("__input")),
        ),
    )
    # tag values (enum tags and const values): ints, bools, text, bytes
    for name, tag, tag_type in [
        ("tag_int", "int", library.long_type()),
        ("tag_bool", "bool", library.bool_type()),
        ("tag_string", "str", library.string_type()),
    ]:
        library.define_function(
            top,
            name,
            tag_type,
            library.union_type("constant_value"),
            builder.sequence(
                builder.return_(
                    library.union_value(
                        "constant_value", tag, library.make("constant_value_" + tag, entry("value", builder.use("arg")))
                    )
                )
            ),
        )
    library.define_function(
        top,
        "tag_bytes",
        library.ubytes_type(),
        library.union_type("constant_value"),
        builder.sequence(
            builder.return_(
                library.union_value(
                    "constant_value", "bytes", library.make("constant_value_bytes", entry("value", builder.use("arg")))
                )
            )
        ),
    )
